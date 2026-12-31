"""Recording: turn driver blocks into files, start on needle drop, stop at end of side."""
import ctypes
import json
import shutil
import threading
import time
import uuid
import wave
from collections import deque
from pathlib import Path

import numpy as np

import analysis
import asio

FPS = analysis.FPS
DSF_BLOCK = 4096
FORMATS = {
    "pcm44_16": (asio.PCM, 44100), "pcm48_16": (asio.PCM, 48000),     # captured in 24-bit, saved in 16
    "pcm44": (asio.PCM, 44100), "pcm48": (asio.PCM, 48000), "pcm88": (asio.PCM, 88200),
    "pcm96": (asio.PCM, 96000), "pcm176": (asio.PCM, 176400), "pcm192": (asio.PCM, 192000),
    "dsd64": (asio.DSD, 2822400), "dsd128": (asio.DSD, 5644800),
}
_REVERSE = np.array([int(f"{b:08b}"[::-1], 2) for b in range(256)], np.uint8)


class Converter:
    """Driver blocks -> (bytes to store, low-rate stereo float preview)."""

    def __init__(self, fmt, rate):
        self.fmt, self.rate = fmt, rate
        if fmt == asio.PCM:
            self.q = max(1, rate // (44100 if rate % 44100 == 0 else 48000))
            self.prate = rate // self.q
            self.carry = np.zeros((0, 2), np.float32)
        else:
            self.prate = 44100
            self.d = rate // 8 // self.prate          # bytes per preview sample
            k = self.d * 8                            # FIR length in bytes
            n = np.arange(k * 8) - (k * 8 - 1) / 2
            taps = np.sinc(2 * 20000 / rate * n) * np.kaiser(k * 8, 9)
            taps /= taps.sum()
            bits = (np.arange(256)[:, None] >> np.arange(8)) & 1
            self.table = (taps.reshape(k, 8) @ (bits * 2 - 1).T).astype(np.float32)
            self.k = k
            self.hist = np.full((2, k - self.d), 0x69, np.uint8)
            self.pending = [bytearray(), bytearray()]

    def feed(self, left, right, sample_type=asio.INT32):
        if self.fmt == asio.PCM:
            width = 3 if sample_type == asio.INT24 else 4
            a = np.stack([np.frombuffer(x, np.uint8).reshape(-1, width)[:, -3:]
                          for x in (left, right)], axis=1)         # (n, 2, 3)
            ints = (a[..., 0].astype(np.int32) << 8 | a[..., 1].astype(np.int32) << 16
                    | a[..., 2].astype(np.int32) << 24)
            x = np.concatenate([self.carry, (ints / 2147483648.0).astype(np.float32)])
            n = len(x) // self.q
            self.carry = x[n * self.q:]
            return a.tobytes(), x[:n * self.q].reshape(n, self.q, 2).mean(1)

        preview = []
        out = bytearray()
        for ch, raw in enumerate((left, right)):
            b = np.frombuffer(raw, np.uint8)
            if sample_type == asio.DSD_MSB:
                b = _REVERSE[b]                       # DSF wants the first sample in bit 0
            self.pending[ch] += b.tobytes()
            x = np.concatenate([self.hist[ch], b])
            win = np.lib.stride_tricks.sliding_window_view(x, self.k)[::self.d]
            preview.append(self.table[np.arange(self.k), win].sum(1) * 2.0)
            self.hist[ch] = x[len(win) * self.d:][-(self.k - self.d):]
        while len(self.pending[0]) >= DSF_BLOCK:
            for p in self.pending:
                out += p[:DSF_BLOCK]
                del p[:DSF_BLOCK]
        return bytes(out), np.stack(preview, axis=1)


class Envelope:
    """50 ms frames of level, with rumble below about 50 Hz removed."""

    def __init__(self, prate):
        self.hop = prate // FPS
        self.w = prate // 100
        self.tail = np.zeros(self.w, np.float32)
        self.buf = np.zeros(0, np.float32)
        self.pk = np.zeros((0, 2), np.float32)

    def feed(self, stereo):
        mono = stereo.mean(1)
        x = np.concatenate([self.tail, mono])
        c = np.cumsum(x, dtype=np.float64)
        high = mono - (c[self.w:] - c[:-self.w]) / self.w
        self.tail = x[-self.w:]
        self.buf = np.concatenate([self.buf, high.astype(np.float32)])
        self.pk = np.concatenate([self.pk, np.abs(stereo)])
        frames = []
        while len(self.buf) >= self.hop:
            rms = np.sqrt(np.mean(self.buf[:self.hop] ** 2))
            left, right = np.minimum(1.0, self.pk[:self.hop].max(0)).tolist()
            frames.append((float(20 * np.log10(rms + 1e-7)), max(left, right), left, right))
            self.buf, self.pk = self.buf[self.hop:], self.pk[self.hop:]
        return frames


class Side:
    """One captured side on disk: audio.raw, preview.wav, meta.json."""

    def __init__(self, root, sid):
        self.id = sid
        self.dir = Path(root) / sid
        self.meta = {}

    @classmethod
    def create(cls, root, fmt_key, prate):
        s = cls(root, time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4])
        s.dir.mkdir(parents=True)
        fmt, rate = FORMATS[fmt_key]
        s.meta = {"format": fmt_key, "rate": rate, "dsd": fmt == asio.DSD, "prate": prate,
                  "bytes_per_channel": 0, "start": 0.0, "end": 0.0, "cuts": [], "names": [],
                  "env": [], "peak": [], "left": [], "right": []}
        s.raw = open(s.dir / "audio.raw", "wb")
        s.wav = wave.open(str(s.dir / "preview.wav"), "wb")
        s.wav.setnchannels(2)
        s.wav.setsampwidth(2)
        s.wav.setframerate(prate)
        return s

    @classmethod
    def load(cls, root, sid):
        s = cls(root, sid)
        s.meta = json.loads((s.dir / "meta.json").read_text("utf-8"))
        return s

    def write(self, store, preview, frames):
        self.raw.write(store)
        self.wav.writeframes((np.clip(preview, -1, 1) * 32767).astype("<i2").tobytes())
        for db, pk, left, right in frames:
            self.meta["left"].append(round(left, 3))
            self.meta["right"].append(round(right, 3))
            self.meta["env"].append(round(db, 1))
            self.meta["peak"].append(round(pk, 3))

    def finish(self, tail_bytes=(b"", b"")):
        if tail_bytes[0]:                              # last partial DSF block, zero padded
            for t in tail_bytes:
                self.raw.write(bytes(t).ljust(DSF_BLOCK, b"\0"))
        size = self.raw.tell()
        self.raw.close()
        self.wav.close()
        per = size // 2
        if tail_bytes[0]:
            per -= DSF_BLOCK - len(tail_bytes[0])
        self.meta["bytes_per_channel"] = per
        self.save()

    @property
    def seconds(self):
        per_second = self.meta["rate"] / 8 if self.meta["dsd"] else self.meta["rate"] * 3
        return self.meta["bytes_per_channel"] / per_second

    def save(self):
        tmp = self.dir / "meta.tmp"
        tmp.write_text(json.dumps(self.meta), "utf-8")
        tmp.replace(self.dir / "meta.json")

    def detect(self, durations=None, min_gap=1.2):
        start, end, cuts = analysis.find_tracks(self.meta["env"], durations, min_gap)
        total = self.seconds
        self.meta.update(start=min(start, total), end=min(end, total),
                         cuts=[c for c in cuts if c < total], off=[])
        self.save()

    def delete(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Recorder:
    """idle -> waiting (for the needle) -> recording -> idle (or waiting for the next side)."""

    PREROLL = 15 * FPS                 # kept from before the music is noticed, so that a quiet opening is all there
    ONSET_WINDOW = int(1.2 * FPS)      # sound must fill half of this: a knock or a bump is over too soon

    LONG_QUIET = 90                    # s of run-out needed while the listing says there is more to come

    def __init__(self, root, on_side, source=asio.Capture, expect=None):
        self.root, self.on_side, self.source = Path(root), on_side, source
        self.expect = expect           # () -> (listed seconds or 0, listed tracks or 0) of the side now playing
        self.lock = threading.RLock()
        self.state = "idle"
        self.message = ""
        self.capture = None
        self.side = None
        self.level = (-99.0, 0.0, 0.0, 0.0)
        self.clipped = False
        self.auto_stop = 30

    # ---- control -------------------------------------------------------
    def arm(self, fmt_key, auto_stop=30, need_quiet=False):
        if self.state != "idle":
            return
        self._close()                # a finished session may not be closed yet
        with self.lock:
            if self.state != "idle":
                return
            fmt, rate = FORMATS[fmt_key]
            self.root.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.root).free < 4 * 1024 ** 3:
                raise RuntimeError("Less than 4 GB free on the drive that holds the recordings.")
            self.fmt_key, self.auto_stop = fmt_key, auto_stop
            self.conv = Converter(fmt, rate)
            self.env = Envelope(self.conv.prate)
            self.clipped = False
            self._reset_waiting(need_quiet)
            self.settle = FPS            # ignore the first second after opening
            self.last_block = time.time()
            self.state = "waiting"
        try:
            self.capture = self.source(fmt, rate, self._block)
        except Exception:
            self.state = "idle"
            raise
        threading.Thread(target=self._watchdog, args=(self.capture,), daemon=True).start()
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)

    def start_now(self):
        with self.lock:
            if self.state == "waiting":
                self._begin()

    def stop(self, finish=False):
        """While recording: this side is finished, and the next one is waited for if there is one.
        While waiting: finished altogether."""
        with self.lock:
            if self.state == "waiting":
                self.state = "idle"
                self.message = "Stopped."
            elif self.state == "recording":
                self._end(rearm=not finish)
            if finish:
                self.state = "idle"
            if self.state == "waiting":
                return                     # still listening, for the next side
        self._close()

    def status(self):
        with self.lock:
            secs = len(self.side.meta["env"]) / FPS if self.state == "recording" else 0
            return {"state": self.state, "message": self.message, "seconds": secs,
                    "db": self.level[0], "peak": self.level[1], "clipped": self.clipped,
                    "left": self.level[2], "right": self.level[3]}

    def take(self, since=0):
        """A copy of the side being recorded: (id, envelope, left peaks, right peaks from since)."""
        with self.lock:
            if self.state != "recording" or not self.side:
                return None
            m = self.side.meta
            return self.side.id, list(m["env"]), m["left"][since:], m["right"][since:]

    # ---- internals -----------------------------------------------------
    def _close(self, only=None):
        with self.lock:
            if only is not None and self.capture is not only:
                return
            cap, self.capture = self.capture, None
        if cap:
            cap.close()

    def _watchdog(self, capture):
        while self.capture is capture and self.state != "idle":
            time.sleep(1)
            if time.time() - self.last_block > 5 or capture.reset_requested:
                with self.lock:
                    if self.capture is capture:
                        if self.state == "recording":
                            self._end(rearm=False)
                        self.state = "idle"
                        self.message = "The turntable stopped sending audio. Check the USB cable."
                        break
        self._close(capture)

    def _reset_waiting(self, need_quiet):
        self.pre = deque()
        self.pre_frames = 0
        self.history = deque(maxlen=10 * FPS)
        self.heard = deque(maxlen=self.ONSET_WINDOW)          # which of the latest frames were above the trigger
        self.quiet_for = 0
        self.need_quiet = need_quiet
        self.message = ("Side saved. Flip the record, then lower the needle."
                        if need_quiet else "Ready. Lower the needle when you like.")

    def _floor(self):
        return float(np.percentile(self.history, 20)) if self.history else -72.0

    def _block(self, left, right, sample_type):
        try:
            self._process(left, right, sample_type)
        except Exception as e:           # e.g. the disk filled up
            with self.lock:
                self.state, self.side = "idle", None
                self.message = f"Recording stopped: {e}"

    def _process(self, left, right, sample_type):
        with self.lock:
            self.last_block = time.time()
            if self.state == "idle":
                return
            store, preview = self.conv.feed(left, right, sample_type)
            frames = self.env.feed(preview)
            if frames:
                self.level = tuple(max(f[i] for f in frames) for i in range(4))
                if self.level[1] >= 0.999:
                    self.clipped = True
            if self.state == "waiting":
                self._waiting(store, preview, frames)
            else:
                self.side.write(store, preview, frames)
                if frames:
                    self._check_end()

    def _waiting(self, store, preview, frames):
        self.pre.append((store, preview, frames))
        self.pre_frames += len(frames)
        while self.pre_frames - len(self.pre[0][2]) > self.PREROLL:
            self.pre_frames -= len(self.pre.popleft()[2])
        for db, *_ in frames:
            if self.settle:
                self.settle -= 1
                continue
            trigger = min(max(self._floor() + 12, -60.0), -45.0)
            self.history.append(db)
            self.heard.append(db >= trigger)
            if db < trigger:
                self.quiet_for += 1
                if self.need_quiet and self.quiet_for >= 3 * FPS:
                    self.need_quiet = False
                    self.heard.clear()
            else:
                self.quiet_for = 0
                if not self.need_quiet and sum(self.heard) >= self.ONSET_WINDOW // 2:
                    self._begin()
                    return

    def _begin(self):
        self.idle_floor = min(self._floor(), -60.0)
        self.side = Side.create(self.root, self.fmt_key, self.conv.prate)
        for store, preview, frames in self.pre:
            self.side.write(store, preview, frames)
        self.pre.clear()
        self.state = "recording"
        self.message = "Recording…"
        self.checked = 0

    def _check_end(self):
        env = self.side.meta["env"]
        if len(env) - self.checked < FPS:
            return
        self.checked = len(env)
        a = np.asarray(env, np.float32)
        music = a > max(-48.0, self.idle_floor + 15)
        heard = np.count_nonzero(music) >= 5 * FPS
        lifted = a.size >= 6 * FPS and a[-6 * FPS:].max() < self.idle_floor + 5
        if not heard:
            # handling noise or a needle put down and lifted again
            if a.size > 60 * FPS and a[-10 * FPS:].max() < self.idle_floor + 8:
                self.side.finish()
                self.side.delete()
                self.state = "waiting"
                self._reset_waiting(False)
            return
        ran_out = False
        if self.auto_stop and a.size > self.auto_stop * FPS:
            quiet = float(np.percentile(a[music], 80)) - 28
            ran_out = self._ran_out(a, quiet, self.auto_stop)
            # a long fade and a quiet opening can pass for run-out: ask the listing before believing it
            if ran_out and self._more_to_come(a, quiet):
                ran_out = self._ran_out(a, quiet, max(self.LONG_QUIET, self.auto_stop))
        if lifted or ran_out or a.size > 60 * 60 * FPS:
            self._end(rearm=True)

    def _ran_out(self, a, quiet, seconds):
        n = seconds * FPS
        if a.size <= n:
            return False
        # a noisy pressing's run-out can sit above the quiet line: judge it a second at a time too, so
        # clicks don't count, against a line still well under the music
        secs = np.median(a[-n:].reshape(-1, FPS), axis=1)
        return bool(np.mean(a[-n:] > quiet) < 0.08 or np.mean(secs > quiet + 6) < 0.08)

    def _more_to_come(self, a, quiet):
        """Has much less been heard than the listing has for this side?"""
        listed, tracks = self.expect() if self.expect else (0, 0)
        if not listed and tracks < 2:
            return False
        secs = np.median(a[:a.size // FPS * FPS].reshape(-1, FPS), axis=1)
        loud = np.flatnonzero(secs > quiet + 12)     # well up into the music: not the noise around it
        if not loud.size:
            return False
        first, last = int(loud[0]), int(loud[-1]) + 1
        if listed:                         # listed times are often a little out
            return last - first < 0.85 * listed
        gaps = [c for c in analysis.silences(a, first * FPS, last * FPS)      # real gaps, not quiet passages
                if analysis.solid_gap(a, first * FPS, c)]
        return len(gaps) + 1 < tracks

    def _end(self, rearm):
        side, self.side = self.side, None
        tail = self.conv.pending if self.conv.fmt == asio.DSD else (b"", b"")
        side.finish(tail)
        heard = side.seconds > 2
        more = False
        if heard:
            more = self.on_side(side)
        else:
            side.delete()
        if rearm and more:
            fmt, _ = FORMATS[self.fmt_key]
            self.conv = Converter(fmt, self.conv.rate)
            self.env = Envelope(self.conv.prate)
            self.state = "waiting"
            self._reset_waiting(True)
        else:
            self.state = "idle"
            self.message = "Side saved." if heard else "Nothing recorded."
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
