"""Play saved albums on a Google TV / Chromecast or a Sonos room.

The chosen album is joined into one temporary stream (so tracks that run together stay
together), served to the device over the home network, and deleted when playback ends.
Device control and the media server are MiniDisc Manager's modules.
"""
import _winapi
import io
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

import mutagen

import atmos
import chromecast
import mediaserver
import sonos
import spatial
import tvscreen

AUDIO = (".flac", ".wav", ".mp3", ".dsf")
NAMES_71 = ["FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"]
PORTS = (8790, 18790, 28790, 38790, 48790, 0)


def library(root):
    """Saved albums under root/Artist/Album, newest first."""
    root = Path(root)
    found = []
    for album in root.glob("*/*") if root.is_dir() else []:
        if not album.is_dir():
            continue
        versions = [v for v, d in (("Stereo", album), ("7.1", album / "7.1"), ("5.1", album / "5.1"))
                    if d.is_dir() and track_files(d)]
        if versions:
            found.append({"folder": f"{album.parent.name}/{album.name}", "artist": album.parent.name,
                          "album": album.name, "versions": versions,
                          "when": album.stat().st_mtime,
                          "tracks": {v: [p.stem for p in track_files(version_dir(album, v))]
                                     for v in versions}})
    return sorted(found, key=lambda a: -a["when"])


def version_dir(album, version):
    return Path(album) if version == "Stereo" else Path(album) / version


def track_files(folder):
    """One file per track number, in order; lossless preferred if saved more than once."""
    best = {}
    for p in sorted(Path(folder).iterdir()):
        m = re.match(r"(\d+) ", p.name)
        if p.is_file() and m and p.suffix.lower() in AUDIO:
            rank = (AUDIO.index(p.suffix.lower()), -p.stat().st_mtime)
            number = int(m.group(1))
            if number not in best or rank < best[number][0]:
                best[number] = (rank, p)
    return [best[n][1] for n in sorted(best)]


def join(files, version, out_dir, cancel, progress=lambda fraction: None):
    """One file holding every track. Returns (path, mime, track start times, total seconds)."""
    marks, total = [], 0.0
    for f in files:
        marks.append(total)
        total += mutagen.File(f).info.length
    ffmpeg = [spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if version == "7.1":                       # Dolby Atmos, as MiniDisc Manager sends it
        out = Path(out_dir) / "album71.mp4"
        _atmos(files, out, total, cancel, progress)
        return out, "audio/mp4", marks, total
    inputs = [x for f in files for x in ("-i", str(f))]
    layout = "stereo" if version == "Stereo" else "5.1"
    chain = "".join(f"[{i}:a]aresample=48000,aformat=sample_fmts=s32:channel_layouts={layout}[a{i}];"
                    for i in range(len(files)))
    chain += "".join(f"[a{i}]" for i in range(len(files))) + f"concat=n={len(files)}:v=0:a=1[out]"
    if version == "Stereo":                    # 48 kHz / 24-bit plays on both
        out, mime = Path(out_dir) / "album.flac", "audio/flac"
        codec = ["-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
    else:
        out, mime = Path(out_dir) / "album51.mp4", "audio/mp4"
        codec = ["-c:a", "eac3", "-b:a", "640k", "-movflags", "+faststart"]
    with open(Path(out_dir) / "ffmpeg.log", "w+b") as errors:
        job = subprocess.Popen(ffmpeg + inputs + ["-filter_complex", chain, "-map", "[out]", *codec,
                                                  "-progress", "pipe:1", "-nostats", str(out)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                               creationflags=spatial.NOWIN)
        for line in job.stdout:
            if cancel.is_set():
                job.kill()
                break
            key, _, value = line.decode("ascii", "replace").strip().partition("=")
            if key == "out_time_us" and value.isdigit():
                progress(min(0.99, int(value) / 1e6 / total))
        job.wait()
        if cancel.is_set():
            raise InterruptedError
        if job.returncode:
            errors.seek(0)
            raise RuntimeError("Could not prepare the album: " + errors.read().decode("utf-8", "replace")[-300:])
    return out, mime, marks, total


def _atmos(files, out, total, cancel, progress):
    """atmos.build, with a count of how far it has got."""
    raw = out.with_suffix(".ec3")
    stream = atmos.Stream(spatial.FFMPEG, spatial.NOWIN, logging.info)
    done = 0
    try:
        with open(raw, "wb") as o:
            for f in files:
                for rows in atmos.decode_rows(spatial.FFMPEG, str(f), len(NAMES_71), spatial.NOWIN):
                    if cancel.is_set():
                        raise InterruptedError
                    stream.add(rows, NAMES_71)
                    for frame in stream.frames():
                        o.write(frame)
                    done += len(rows)
                    progress(min(0.98, done / (total * 48000)))
            for frame in stream.finish():
                o.write(frame)
        r = subprocess.run([spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw),
                            "-c:a", "copy", "-f", "mp4", "-movflags", "+faststart", str(out)],
                           capture_output=True, creationflags=spatial.NOWIN)
        if r.returncode:
            raise RuntimeError("The surround sound could not be packed.")
    finally:
        stream.kill()
        raw.unlink(missing_ok=True)


def _length(path):
    return mutagen.File(path).info.length


def pc_piece(files, at, seconds=30.0, rate=48000):
    """A stretch of the album as if it were one long track, so joins play without a gap.

    Returns (WAV bytes, track start times, total seconds).
    """
    lengths = [_length(f) for f in files]
    marks = [sum(lengths[:i]) for i in range(len(files))]
    total = sum(lengths)
    at = max(0.0, min(float(at), total))
    end = min(total, at + seconds)
    pcm = bytearray()
    for f, start, length in zip(files, marks, lengths):
        a, b = max(at, start), min(end, start + length)
        if b - a <= 0.001:
            continue
        r = subprocess.run([spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{a - start:.4f}",
                            "-t", f"{b - a:.4f}", "-i", str(f), "-vn", "-ac", "2", "-ar", str(rate),
                            "-f", "s16le", "pipe:1"], capture_output=True, creationflags=spatial.NOWIN)
        if r.returncode:
            raise RuntimeError("That track could not be read.")
        pcm += r.stdout
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(pcm))
    return out.getvalue(), marks, total


def patiently(action, tries=4):
    """Windows on this kind of network sometimes refuses a connection once and allows it the next time."""
    for attempt in range(tries):
        try:
            return action()
        except (sonos.SonosError, chromecast.CastError, OSError):
            if attempt == tries - 1:
                raise
            time.sleep(0.7 * (attempt + 1))


HEAD_START = 18.0          # seconds of sound made before the TV is told to play


class HlsJob:
    """An album being turned into a growing stream (the shape mediaserver expects)."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="needledrop-play-")
        self.proc = None
        self.stopped = False
        self.error = ""
        self.seconds = 0.0                       # how much has been made so far
        self.go = threading.Event()              # set once the TV is playing

    def hold(self):
        """Make only the first few seconds until the TV is playing. A TV that finds minutes
        already waiting starts near the newest part, and the time it reports is then wrong."""
        while self.seconds >= HEAD_START and not (self.stopped or self.go.wait(0.2)):
            pass

    def segments(self):
        try:
            with open(os.path.join(self.dir, "index.m3u8"), encoding="utf-8") as f:
                return f.read().count("#EXTINF")
        except OSError:
            return 0

    def stop(self):
        self.stopped = True
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
                self.proc.wait(5)
        except (OSError, subprocess.SubprocessError):
            pass
        shutil.rmtree(self.dir, ignore_errors=True)


class VideoPipe:
    """A Windows named pipe that feeds the TV pictures to ffmpeg, whose ordinary input is carrying the sound."""

    def __init__(self, job, screen, start, total):
        self.name = rf"\\.\pipe\needledrop-{os.getpid()}-{id(job)}"
        self.handle = _winapi.CreateNamedPipe(self.name, 2, 0, 1, 1 << 22, 0, 0, 0)     # outbound, bytes, one reader
        self.job, self.screen, self.start, self.total = job, screen, start, total
        self.connected = False
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            _winapi.ConnectNamedPipe(self.handle)
        except OSError as e:
            if e.winerror != 535:                 # "already connected" is fine
                return self._close()
        self.connected = True
        try:
            for n in range(int(self.total * tvscreen.FPS) + 1):
                if self.job.stopped:
                    break
                data = memoryview(self.screen.frame(self.start + n / tvscreen.FPS, n).tobytes())
                while data:
                    data = data[_winapi.WriteFile(self.handle, data)[0]:]
        except OSError:
            pass                                  # ffmpeg has gone
        except Exception:
            logging.exception("the TV picture stopped")
        finally:
            self._close()

    def _close(self):
        handle, self.handle = self.handle, None
        if handle:
            _winapi.CloseHandle(handle)

    def release(self):
        """If ffmpeg never opened the pipe, open it once so that the waiting thread can end."""
        if not self.connected:
            try:
                open(self.name, "rb").close()
            except OSError:
                pass


def make_stream(job, files, version, cover, total, cancel, screen=None, start=0.0, skip=0.0):
    """Fill job.dir with an HLS stream of the files, one encoder for all of them so joins are exact.

    A TV only takes a growing stream with a picture, so the sleeve is sent with the sound.
    skip: seconds to leave off the start of the first file, when carrying on from part way through a track.
    """
    surround71 = version == "7.1"
    channels = 2 if version == "Stereo" else 6
    picture = (["-loop", "1", "-framerate", "5", "-t", f"{total:.2f}", "-i", str(cover)] if cover else
               ["-f", "lavfi", "-t", f"{total:.2f}", "-i", "color=c=0x17151a:s=1280x720:r=5"])
    video = None
    if screen:                                   # the turntable picture instead of the still sleeve
        video = VideoPipe(job, screen, start, total)
        picture = ["-thread_queue_size", "8", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{tvscreen.W}x{tvscreen.H}",
                   "-framerate", str(tvscreen.FPS), "-i", video.name]
    fps = tvscreen.FPS if screen else 5
    shape = [] if screen else ["-vf", "scale=720:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:0x17151a"]
    sound_in = (["-f", "eac3", "-i", "pipe:0"] if surround71 else
                ["-f", "f32le", "-ar", "48000", "-ch_layout", "stereo" if channels == 2 else "5.1", "-i", "pipe:0"])
    sound_out = (["-c:a", "copy"] if surround71 else
                 ["-c:a", "aac", "-b:a", "320k"] if channels == 2 else ["-c:a", "eac3", "-b:a", "640k"])
    command = [spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *sound_in, *picture,
               "-map", "1:v", "-map", "0:a",
               *shape, "-pix_fmt", "yuv420p", "-c:v", "libopenh264", "-r", str(fps), "-b:v", "1600k" if screen else "600k", "-g", str(fps * 4),
               "-bf", "0", "-allow_skip_frames", "0", *sound_out,
               "-f", "hls", "-hls_time", "4", "-hls_list_size", "0", "-hls_playlist_type", "event",
               "-hls_segment_filename", "seg%05d.ts", "index.m3u8"]
    with open(os.path.join(job.dir, "ffmpeg.log"), "wb") as errors:
        job.proc = subprocess.Popen(command, cwd=job.dir, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=errors, creationflags=spatial.NOWIN)
    atmos_stream = None
    try:
        if surround71:
            atmos_stream = atmos.Stream(spatial.FFMPEG, spatial.NOWIN, logging.info)
        for number, f in enumerate(files):
            if job.stopped or cancel.is_set():
                return
            left = skip if number == 0 else 0.0
            if surround71:
                drop = int(left * 48000)
                for rows in atmos.decode_rows(spatial.FFMPEG, str(f), len(NAMES_71), spatial.NOWIN):
                    if job.stopped or cancel.is_set():
                        return
                    if drop:
                        cut = min(drop, len(rows))
                        rows, drop = rows[cut:], drop - cut
                        if not len(rows):
                            continue
                    atmos_stream.add(rows, NAMES_71)
                    for frame in atmos_stream.frames():
                        job.proc.stdin.write(frame)
                    job.seconds += len(rows) / 48000
                    job.hold()
            else:
                decoder = subprocess.Popen([spatial.FFMPEG, "-hide_banner", "-loglevel", "error",
                                            *(["-ss", f"{left:.3f}"] if left else []), "-i", str(f),
                                            "-ar", "48000", "-ac", str(channels), "-f", "f32le", "pipe:1"],
                                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                           stdin=subprocess.DEVNULL, creationflags=spatial.NOWIN)
                try:
                    while not (job.stopped or cancel.is_set()):
                        chunk = decoder.stdout.read(1 << 18)
                        if not chunk:
                            break
                        job.proc.stdin.write(chunk)
                        job.seconds += len(chunk) / (48000 * channels * 4)
                        job.hold()
                finally:
                    decoder.kill()
        if atmos_stream:
            for frame in atmos_stream.finish():
                job.proc.stdin.write(frame)
        job.proc.stdin.close()
        job.proc.wait(120)
    except (OSError, ValueError, subprocess.SubprocessError, atmos.AtmosError) as e:
        if not job.stopped:
            job.error = str(e)
            logging.exception("the album stream stopped")
    finally:
        if atmos_stream:
            atmos_stream.kill()
        if video:
            video.release()


def is_soundbar(ip):
    def ask():
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://{ip}:1400/xml/device_description.xml", timeout=4) as f:
            return f.read(65536).decode("utf-8", "replace")

    try:
        m = re.search(r"<modelName>([^<]*)</modelName>", patiently(ask))
    except (OSError, ValueError):
        return True                      # cannot tell: let the speaker decide
    return bool(m and re.search(r"\b(Arc|Beam|Ray|Playbar|Playbase|Amp)\b", m.group(1), re.I))


def known_sonos(saved):
    """Speaker addresses seen before, by Needledrop or by MiniDisc Manager."""
    ips = [d["id"].split(":", 1)[1] for d in saved if d["id"].startswith("sonos:")]
    try:
        path = Path(os.environ.get("LOCALAPPDATA", "")) / "MiniDiscManager" / "sonos.json"
        ips += [ip for ip in json.loads(path.read_text("utf-8")) if isinstance(ip, str)]
    except (OSError, ValueError, TypeError):
        pass
    return list(dict.fromkeys(ips))


def find_rooms(saved):
    """Ask speakers we already know first, then search the network a few times."""
    known = known_sonos(saved)
    for attempt in range(4):
        try:
            rooms = sonos.rooms(known) if known and attempt < 2 else sonos.rooms(sonos.discover())
        except (sonos.SonosError, OSError):
            rooms = []
        if rooms:
            return rooms
        time.sleep(0.5)
    return []


class Player:
    facts = {}                                   # release details of that album, for the TV picture
    sides = []                                   # tracks on each side of the album being played, when known

    def __init__(self, memory=None):
        self.memory = Path(memory) if memory else None     # speakers found before
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.found = []
        self.server = None
        self._token = secrets.token_urlsafe(12)     # names used by mediaserver
        self._streams = {}
        self.now = None              # what is on a device
        self.job = 0
        self.soundbar = lambda: ""   # name of the Sonos soundbar behind the TV, if any
        self.made = {}               # albums already prepared this session (temporary files)
        self._lv = None              # the growing stream, if one is playing
        self.asked = None

    # ---- finding speakers ----------------------------------------------
    def _remembered(self):
        try:
            return [d for d in json.loads(self.memory.read_text("utf-8")) if d.get("id") and d.get("name")]
        except (AttributeError, OSError, ValueError, TypeError):
            return []

    def devices(self, refresh=False):
        saved = self.found or self._remembered()
        if saved and not refresh:
            self.found = saved
            return saved
        results = {"tv": [], "sonos": []}

        def tvs():
            results["tv"] = [{"id": f"cast:{ip}", "name": name if name.startswith("Cast device") else f"{name} (Cast)"}
                             for ip, name in chromecast.discover().items()]

        def rooms():
            results["sonos"] = [{"id": f"sonos:{r['ip']}", "name": r["name"]} for r in find_rooms(saved)]

        threads = [threading.Thread(target=f, daemon=True) for f in (tvs, rooms)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(40)
        # a search that comes back empty never wipes what was known
        sonos_list = results["sonos"] or [d for d in saved if d["id"].startswith("sonos:")]
        tv_list = results["tv"] or [d for d in saved if d["id"].startswith("cast:")]
        sonos_ips = {d["id"].split(":")[1] for d in sonos_list}
        self.found = sonos_list + [d for d in tv_list if d["id"].split(":")[1] not in sonos_ips]
        if self.memory and self.found:
            self.memory.write_text(json.dumps(self.found), "utf-8")
        return self.found

    def _volume(self, kind, dev):
        """A TV with a soundbar ignores (or lags on) its own volume: talk to the soundbar, as MiniDisc Manager does."""
        if kind == "cast":
            name = self.soundbar().strip().lower()
            for d in self.found:
                if name and d["id"].startswith("sonos:") and d["name"].lower() == name:
                    return sonos.Speaker(d["id"].split(":", 1)[1])
        return dev

    # ---- playing --------------------------------------------------------
    def _device(self, ident):
        kind, ip = ident.split(":", 1)
        if not any(d["id"] == ident for d in self.found):
            raise RuntimeError("That speaker is no longer listed. Press Find again.")
        return kind, ip, (chromecast.Device(ip) if kind == "cast" else sonos.Speaker(ip))

    def play(self, album_dir, version, device, track=0, sides=None, facts=None, deck=None, at=0.0, paused=False):
        self.deck = deck or getattr(self, "deck", "flamingo")
        if sides is not None:
            self.sides, self.facts = sides, facts or {}
        kind, ip, dev = self._device(device)
        files = track_files(version_dir(album_dir, version))
        if not files:
            raise RuntimeError("There are no saved tracks to play.")
        asked = (str(album_dir), version, device, int(track))
        if not at and self.now and self.now["state"] == "preparing" and asked == self.asked:
            return                                   # pressed again: carry on with the one in hand
        self.stop()
        self.asked = asked
        with self.lock:
            self.job += 1
            job = self.job
            self.cancel = threading.Event()
            self.now = {"state": "preparing", "text": "Preparing the album…", "device": device,
                        "version": version, "titles": [f.stem for f in files], "index": int(track),
                        "seconds": 0, "total": 0, "marks": [], "volume": None,
                        "fraction": 0.0, "left": None, "at": at, "paused_at_switch": paused}
        threading.Thread(target=self._start, daemon=True,
                         args=(job, kind, ip, dev, album_dir, files, version, int(track), at, paused)).start()

    def set_deck(self, deck):
        """Change the turntable shown on the TV. A cast that is running starts again from the same spot."""
        if deck == getattr(self, "deck", "flamingo"):
            return
        self.deck = deck
        now = self.now
        if not now or now["state"] not in ("preparing", "playing", "paused"):
            return
        if not (now.get("streaming") or (now["state"] == "preparing" and now["device"].startswith("cast:"))):
            return                                   # no turntable on this speaker
        album_dir, version, device, _ = self.asked
        preparing = now["state"] == "preparing"
        at = now["at"] if preparing else now["seconds"]
        paused = now["paused_at_switch"] if preparing else now["state"] == "paused"
        self.stop()
        self.play(Path(album_dir), version, device, now["index"], at=at, paused=paused)

    def _start(self, job, kind, ip, dev, album_dir, files, version, track, at=0.0, paused=False):
        temp = None
        try:
            if version != "Stereo" and kind == "sonos" and not is_soundbar(ip):
                raise RuntimeError("That Sonos room has no soundbar, so it can only play Stereo.")
            if version != "Stereo" and kind == "sonos":
                return self._queue(job, ip, dev, album_dir, files, version, track)
            if kind == "cast":                       # stereo too: the TV picture travels with the sound
                return self._stream(job, ip, dev, album_dir, files, version, track, at, paused)
            key = (str(album_dir), version, tuple((f.name, f.stat().st_mtime) for f in files))
            if key not in self.made:
                temp = tempfile.mkdtemp(prefix="needledrop-play-")
                began = time.time()

                def progress(fraction):
                    if job == self.job and self.now:
                        spent = time.time() - began
                        left = spent / fraction - spent if fraction > 0.03 else None
                        self.now.update(fraction=fraction, left=left)

                self.made[key] = join(files, version, temp, self.cancel, progress)
            path, mime, marks, total = self.made[key]
            if job != self.job:
                raise InterruptedError
            lan = sonos.local_ip_towards(ip)
            self._serve(lan)
            self._streams.clear()
            self._streams[path.name] = {"path": str(path), "total": path.stat().st_size, "mime": mime,
                                        "done": True, "failed": False}
            url = f"http://{lan}:{self.server.server_port}/{self._token}/{path.name}"
            album, artist = Path(album_dir).name, Path(album_dir).parent.name
            self.now.update(marks=marks, total=total, text="Starting…")
            patiently(lambda: dev.play_url(url, f"{artist} - {album}", mime))
            if track:
                time.sleep(1.5)
                dev.seek(marks[track])
            self.now.update(state="playing", text="")
            self._watch(job, dev)
        except InterruptedError:
            if temp and not any(str(m[0]).startswith(temp) for m in self.made.values()):
                shutil.rmtree(temp, ignore_errors=True)
        except Exception as e:
            logging.exception("playback failed")
            if temp and not any(str(m[0]).startswith(temp) for m in self.made.values()):
                shutil.rmtree(temp, ignore_errors=True)
            if job == self.job:
                self.now.update(state="error", text=str(e) or type(e).__name__)

    # ---- surround on Sonos: one track at a time, so it starts in seconds -----
    def _prepare(self, job, path, version, show):
        """The stream for one track, made once per session."""
        key = (str(path), version, path.stat().st_mtime)
        if key not in self.made:
            temp = tempfile.mkdtemp(prefix="needledrop-play-")
            began = time.time()

            def progress(fraction):
                if show and job == self.job and self.now:
                    spent = time.time() - began
                    left = spent / fraction - spent if fraction > 0.1 else None
                    self.now.update(fraction=fraction, left=left)

            try:
                self.made[key] = join([path], version, temp, self.cancel, progress)
            except BaseException:
                shutil.rmtree(temp, ignore_errors=True)
                raise
        return self.made[key]

    def _queue(self, job, ip, dev, album_dir, files, version, first):
        lengths = [mutagen.File(f).info.length for f in files]
        marks = [sum(lengths[:i]) for i in range(len(files))]
        album, artist = Path(album_dir).name, Path(album_dir).parent.name
        lan = sonos.local_ip_towards(ip)
        self._serve(lan)
        self._streams.clear()
        self.now.update(marks=marks, total=sum(lengths), queued=True)

        def address(i, show=False):
            path, mime, *_ = self._prepare(job, files[i], version, show)
            if job != self.job:
                raise InterruptedError
            name = f"{version.replace('.', '')}-{i}-{job}.mp4"
            self._streams[name] = {"path": str(path), "total": path.stat().st_size, "mime": mime,
                                   "done": True, "failed": False}
            return f"http://{lan}:{self.server.server_port}/{self._token}/{name}", mime

        current, waiting = first, None          # waiting = (index, address) lined up next
        url, mime = address(current, show=True)
        title = lambda i: f"{artist} - {files[i].stem}"
        self.now.update(text="Starting…")
        patiently(lambda: dev.play_url(url, title(current), mime))
        self.now.update(state="playing", text="", index=current)
        errors, idle = 0, 0
        while job == self.job:
            try:
                if waiting is None and current + 1 < len(files):
                    nxt, nxt_mime = address(current + 1)
                    dev.set_next(nxt, title(current + 1), nxt_mime)
                    waiting = (current + 1, nxt)
                status = dev.status()
                if waiting and dev.current_uri() == waiting[1]:
                    current, waiting = waiting[0], None
                errors = 0
                if job != self.job:
                    return
                if status["state"] == "ready":
                    idle += 1
                    if waiting and idle >= 2:          # it did not move on by itself
                        current, url = waiting
                        waiting = None
                        dev.play_url(url, title(current), mime)
                        idle = 0
                    elif not waiting and idle >= 2:
                        self.now.update(state="stopped", text="Finished.")
                        return
                else:
                    idle = 0
                    self.now.update(state=status["state"], seconds=marks[current] + status["seconds"],
                                    index=current)
                if self.now["volume"] is None:
                    self.now["volume"] = dev.volume()
            except (sonos.SonosError, OSError) as e:
                errors += 1
                if errors > 4:
                    self.now.update(state="error", text=f"Lost contact with the speaker ({e}).")
                    return
            time.sleep(1)
        raise InterruptedError

    # ---- surround on a TV: a growing stream, so it starts after a few seconds -----
    def _stream(self, job, ip, dev, album_dir, files, version, first, at=0.0, paused=False):
        lengths = [mutagen.File(f).info.length for f in files]
        marks = [sum(lengths[:i]) for i in range(len(files))]
        total = sum(lengths)
        if at:                                       # carrying on from part way through
            at = min(at, max(0.0, total - 2))
            first = max(0, sum(m <= at for m in marks) - 1)
        else:
            at = marks[first]
        album_dir = Path(album_dir)
        places = (album_dir, album_dir.parent) if version != "Stereo" else (album_dir,)
        cover = next((p / "cover.jpg" for p in places if (p / "cover.jpg").is_file()), None)
        lan = sonos.local_ip_towards(ip)
        self._serve(lan)
        self._drop_stream()
        stream = HlsJob()
        ident = str(job)
        self._lv = {"id": ident, "job": stream}
        self.now.update(marks=marks, total=total, origin=at, streaming=True, index=first, seconds=at)
        screen = None
        try:
            sound = {"7.1": "7.1  DOLBY ATMOS", "5.1": "5.1 SURROUND"}.get(version, "STEREO")
            screen = tvscreen.Screen(album_dir.parent.name, album_dir.name, [re.sub(r"^\d+ ", "", f.stem) for f in files],
                                     lengths, self.sides, cover, sound, self.facts, self.deck)
        except Exception:
            logging.exception("no turntable picture: showing the sleeve")
        threading.Thread(target=make_stream, daemon=True,
                         args=(stream, files[first:], version, cover, total - at, self.cancel, screen, at,
                               at - marks[first])).start()
        deadline = time.time() + 90
        while stream.segments() < 3 and time.time() < deadline:
            if job != self.job:
                raise InterruptedError
            if stream.error or (stream.proc and stream.proc.poll() not in (None, 0)):
                raise RuntimeError("The stream for the TV could not be made.")
            self.now.update(fraction=min(0.95, stream.segments() / 3))
            if stream.segments() and stream.proc.poll() == 0:
                break                                    # a very short album is already complete
            time.sleep(0.5)
        if not stream.segments():
            raise RuntimeError("The stream for the TV did not start.")
        url = f"http://{lan}:{self.server.server_port}/{self._token}/lv/{ident}/index.m3u8"
        logging.info("stream ready, telling the TV (%d segments)", stream.segments())
        self.now.update(text="Starting…")
        try:
            patiently(lambda: dev.play_url(url, album_dir.name, "application/x-mpegurl", album_dir.parent.name,
                                           album_dir.name, video=True))
        finally:
            stream.go.set()
        self.now.update(state="playing", text="", index=first)
        if paused:                                   # it was paused when the picture was changed
            time.sleep(1.5)
            dev.control("pause")
        self._watch(job, dev, offset=at)

    def _drop_stream(self):
        old, self._lv = getattr(self, "_lv", None), None
        if old:
            old["job"].stop()

    def _serve(self, lan):
        if self.server and self.server.server_address[0] == lan:
            return
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        failed = None
        for port in PORTS:
            try:
                self.server = ThreadingHTTPServer((lan, port), mediaserver.media_handler(self))
                break
            except OSError as e:
                failed = e
        else:
            raise failed
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def _watch(self, job, dev, offset=0.0):
        """Follow the device so the track shown matches what is heard."""
        errors = 0
        seen, noted = None, 0.0
        while job == self.job:
            try:
                s = dev.status()
                if s["state"] != seen or time.time() - noted > 20:
                    seen, noted = s["state"], time.time()
                    logging.info("speaker: %s at %s s", s["state"], s["seconds"])
                errors = 0
                if job != self.job:
                    return
                if s["state"] == "ready":
                    self.now.update(state="stopped", text="Finished.")
                    return
                seconds = offset + s["seconds"]
                self.now.update(state=s["state"], seconds=seconds,
                                index=max(0, sum(m <= seconds + 0.5 for m in self.now["marks"]) - 1))
                if self.now["volume"] is None:
                    kind = self.now["device"].split(":", 1)[0]
                    self.now["volume"] = self._volume(kind, dev).volume()
            except (chromecast.CastError, sonos.SonosError, OSError) as e:
                errors += 1
                if errors > 4:
                    self.now.update(state="error", text=f"Lost contact with the speaker ({e}).")
                    return
            time.sleep(2)

    def control(self, action, value=0):
        now = self.now
        if not now:
            return
        if action == "stop":
            return self.stop()
        kind, ip, dev = self._device(now["device"])
        if action in ("pause", "resume"):
            method = "play" if action == "resume" else "pause"
            dev.control(method) if kind == "cast" else getattr(dev, method)()
            now["state"] = "playing" if action == "resume" else "paused"
        elif action in ("track", "next", "previous") and now["marks"]:
            i = int(value) if action == "track" else now["index"] + (1 if action == "next" else -1)
            i = max(0, min(len(now["marks"]) - 1, i))
            if now.get("queued"):                     # tracks are separate files: start that one
                album_dir, version, device, _ = self.asked
                return self.play(Path(album_dir), version, device, i)
            at = now["marks"][i] + (0.3 if i else 0)
            if now.get("streaming"):
                origin = now.get("origin", 0)
                made = origin + (self._lv["job"].seconds if self._lv else 0)
                if now["marks"][i] < origin - 0.5 or at > made - 20:          # not in the stream: start a new one there
                    album_dir, version, device, _ = self.asked
                    return self.play(Path(album_dir), version, device, i)
                at = max(0.0, at - origin)
            dev.control("seek", at) if kind == "cast" else dev.seek(at + 0.7)
            now.update(index=i, seconds=now["marks"][i])
        elif action == "volume":
            target = self._volume(kind, dev)
            patiently(lambda: target.set_volume(int(value)))
            logging.info("volume %s sent to %s", int(value), "the soundbar" if target is not dev else "the speaker")
            now["volume"] = int(value)

    def status(self):
        return dict(self.now) if self.now else None

    def stop(self):
        with self.lock:
            self.job += 1
            self.cancel.set()
            now, self.now = self.now, None
            self._drop_stream()
        if now and now["state"] in ("playing", "paused"):
            try:
                kind, ip, dev = self._device(now["device"])
                dev.control("stop") if kind == "cast" else dev.stop()
            except Exception:
                logging.exception("could not stop the speaker")

    def close(self):
        self.stop()
        for path, *_ in self.made.values():
            shutil.rmtree(Path(path).parent, ignore_errors=True)
        self.made = {}
