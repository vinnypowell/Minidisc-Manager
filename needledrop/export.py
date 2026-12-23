"""Cut a captured side into tagged track files."""
import base64
import math
import re
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
import soundfile as sf
from mutagen.dsf import DSF
from mutagen.flac import FLAC, Picture
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TPOS, TRCK
from mutagen.wave import WAVE

import spatial
from engine import DSF_BLOCK

CHUNK = 1 << 16


def safe(name, fallback="Untitled"):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip(" .")[:110].rstrip(" .")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name):
        name = "_" + name
    return name or fallback


def replace_older(paths):
    """After a save: earlier files with the same track number and type in the same folder are removed, and a new file
    that had to be called "name (2)" takes the plain name. The recordings are not touched. Returns the new paths."""
    new, out = {Path(p) for p in paths}, []
    for path in map(Path, paths):
        number = path.name.split(" ", 1)[0]
        for old in path.parent.glob(f"{number} *{path.suffix}"):
            if old not in new:
                try:
                    old.unlink()
                except OSError:                 # open in another program: it stays
                    pass
        plain = path.with_name(re.sub(r" \(\d+\)$", "", path.stem) + path.suffix)
        if plain != path and not plain.exists():
            path = path.rename(plain)
        out.append(path)
    return out


CEILING = -1.0          # dB below full scale that the loudest point is raised to


def music(m):
    """(from, to) seconds of a side to measure. A needle click can fall just inside the trimmed side: a spike near
    either end, louder than anything in the body of the side, with quiet all round it, is left out."""
    start, end, fps, edge = m["start"], m["end"], 20, 8 * 20                  # the levels are kept 20 a second
    v = [max(pair) for pair in zip(m.get("left") or [], m.get("right") or [])]
    a, b = int(start * fps), min(int(end * fps) + 1, len(v))
    if b - a <= 3 * edge:
        return start, end
    body = max(v[a + edge:b - edge])
    click = lambda i: v[i] > body and sorted(v[max(a, i - fps):i + fps + 1])[len(v[max(a, i - fps):i + fps + 1]) // 2] < v[i] / 4
    lo = max([(i + 3) / fps for i in range(a, a + edge) if click(i)], default=start)
    hi = min([(i - 3) / fps for i in range(b - edge, b) if click(i)], default=end)
    return lo, hi


def peak(side):
    """The loudest point of a side's music, 0..1 of full scale (the needle drop and lift are not music)."""
    m = side.meta
    key = [m["start"], m["end"]]
    if m.get("music_peak", [None])[:2] == key:
        return m["music_peak"][2]
    start, end = music(m)
    top = 0.0
    if m["dsd"]:       # from the listening copy, which is 6 dB above what DSD decodes to
        with wave.open(str(side.dir / "preview.wav"), "rb") as w:
            rate = w.getframerate()
            w.setpos(min(int(start * rate), w.getnframes()))
            left = int((end - start) * rate)
            while left > 0:
                x = np.frombuffer(w.readframes(min(left, CHUNK)), "<i2")
                if not len(x):
                    break
                left -= len(x) // 2
                top = max(top, float(np.abs(x.astype(np.int32)).max()) / 32768 / 2)
    else:
        rate = m["rate"]
        for x in _pcm_chunks(side, int(start * rate), min(int(end * rate), m["bytes_per_channel"] // 3)):
            top = max(top, float(np.abs(x.astype(np.int64)).max()) / 2147483648)
    m["music_peak"] = key + [top]
    return top


def suggest(sides):
    """One gain for the whole album, so quiet and loud tracks keep their balance, and what each side could take on
    its own. None if there is nothing to measure."""
    tops = [peak(s) for s in sides]
    if max(tops, default=0.0) <= 0:
        return None

    def one(top):
        db = 20 * math.log10(top) if top > 0 else -99.0
        return {"peak": round(db, 1), "gain": max(0.0, math.floor((CEILING - db) * 10) / 10) if top > 0 else 0.0}
    return {**one(max(tops)), "sides": [{**one(top), "click": music(s.meta) != (s.meta["start"], s.meta["end"])}
                                        for s, top in zip(sides, tops)]}


def _pcm_chunks(side, a, b):
    with open(side.dir / "audio.raw", "rb") as f:
        f.seek(a * 6)
        left = b - a
        while left > 0:
            d = f.read(min(left, CHUNK) * 6)
            if not d:
                break
            x = np.frombuffer(d, np.uint8).reshape(-1, 3).astype(np.int32)
            left -= len(x) // 2
            yield (x[:, 0] << 8 | x[:, 1] << 16 | x[:, 2] << 24).reshape(-1, 2)


def _write_dsf(side, a, b, path):
    """a, b are byte offsets per channel; the audio bits are copied untouched."""
    rate = side.meta["rate"]
    n = b - a
    blocks = (n + DSF_BLOCK - 1) // DSF_BLOCK
    data = blocks * DSF_BLOCK * 2
    with open(side.dir / "audio.raw", "rb") as src, open(path, "wb") as out:
        out.write(struct.pack("<4sQQQ", b"DSD ", 28, 92 + data, 0))
        out.write(struct.pack("<4sQIIIIIIQII", b"fmt ", 52, 1, 0, 2, 2, rate, 1, n * 8, DSF_BLOCK, 0))
        out.write(struct.pack("<4sQ", b"data", 12 + data))

        def block(ch, index):
            src.seek((index * 2 + ch) * DSF_BLOCK)
            return src.read(DSF_BLOCK).ljust(DSF_BLOCK, b"\0")

        first, shift = divmod(a, DSF_BLOCK)
        for i in range(blocks):
            for ch in (0, 1):
                d = (block(ch, first + i) + block(ch, first + i + 1))[shift:shift + DSF_BLOCK]
                keep = min(DSF_BLOCK, n - i * DSF_BLOCK)
                out.write(d[:keep].ljust(DSF_BLOCK, b"\0"))


def _id3_frames(tags, t, cover):
    tags.add(TIT2(encoding=3, text=t["title"]))
    tags.add(TPE1(encoding=3, text=t["artist"]))
    tags.add(TPE2(encoding=3, text=t["artist"]))
    tags.add(TALB(encoding=3, text=t["album"]))
    tags.add(TRCK(encoding=3, text=f'{t["number"]}/{t["total"]}'))
    if t.get("year"):
        tags.add(TDRC(encoding=3, text=str(t["year"])))
    if cover:
        tags.add(APIC(encoding=3, mime=_mime(cover), type=3, desc="Cover", data=cover))


def _mime(cover):
    return "image/png" if cover.startswith(b"\x89PNG") else "image/jpeg"


def _tag(path, kind, t, cover):
    if kind == "flac":
        f = FLAC(path)
        f.update({"title": t["title"], "artist": t["artist"], "albumartist": t["artist"],
                  "album": t["album"], "tracknumber": str(t["number"]),
                  "tracktotal": str(t["total"]), "date": str(t.get("year") or "")})
        if cover:
            p = Picture()
            p.data, p.type, p.mime = cover, 3, _mime(cover)
            f.add_picture(p)
        f.save()
    elif kind == "mp3":
        tags = ID3()
        _id3_frames(tags, t, cover)
        tags.save(path, v2_version=3)
    else:
        f = DSF(path) if kind == "dsf" else WAVE(path)
        if f.tags is None:
            f.add_tags()
        _id3_frames(f.tags, t, cover)
        f.save()


def export_track(side, start, end, folder, kind, tags, cover=None, gain=0.0):
    """start/end in seconds. kind: flac, wav or mp3 for PCM captures; DSD always gives dsf."""
    folder.mkdir(parents=True, exist_ok=True)
    if side.meta["dsd"]:
        kind = "dsf"
    stem = f'{tags["number"]:02d} {safe(tags["title"])}'
    path = folder / f"{stem}.{kind}"
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}).{kind}"
        n += 1
    rate = side.meta["rate"]
    if kind == "dsf":
        per = rate / 8
        a, b = int(start * per), min(int(end * per), side.meta["bytes_per_channel"])
        _write_dsf(side, a, b, path)
    else:
        a = int(start * rate)
        b = min(int(end * rate), side.meta["bytes_per_channel"] // 3)
        options = {"format": kind.upper(), "subtype": "PCM_24"}
        out_rate, q = rate, 1
        if kind == "mp3":
            # MP3 tops out at 48 kHz
            q = max(1, rate // (44100 if rate % 44100 == 0 else 48000))
            out_rate = rate // q
            options = {"format": "MP3", "subtype": "MPEG_LAYER_III",
                       "bitrate_mode": "CONSTANT", "compression_level": 0.0}
        with sf.SoundFile(path, "w", out_rate, 2, **options) as f:
            for x in _pcm_chunks(side, a, b):
                if gain:
                    x = np.clip(np.rint(x * 10 ** (gain / 20) / 256), -8388608, 8388607).astype(np.int32) * 256
                if kind == "mp3":
                    y = x.astype(np.float64) / 2147483648.0
                    if q > 1:
                        y = _decimate(y, q)
                    f.write(y)
                else:
                    f.write(x)
    _tag(path, kind, tags, cover)
    return path


QUALITY_16 = {"pcm44_16": 44100, "pcm48_16": 48000}      # Quality choices that save 16-bit


def export_16(side, start, end, folder, kind, rate, tags, cover=None, gain=0.0):
    """export_track for a 16-bit Quality choice: converted from the capture, whatever it was recorded at (DSD too)."""
    folder.mkdir(parents=True, exist_ok=True)
    kind = kind if kind in ("wav", "mp3") else "flac"
    stem = f'{tags["number"]:02d} {safe(tags["title"])}'
    path = folder / f"{stem}.{kind}"
    n = 2
    while path.exists():
        path = folder / f"{stem} ({n}).{kind}"
        n += 1
    with tempfile.TemporaryDirectory(prefix="needledrop-") as tmp:
        source = export_track(side, start, end, Path(tmp), "flac", tags, gain=gain)
        louder = f"volume={gain}dB," if gain and side.meta["dsd"] else ""      # PCM already has it
        out = Path(tmp) / f'16.{"wav" if kind == "wav" else "flac"}'
        r = subprocess.run([spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source), "-vn",
                            "-map_metadata", "-1",
                            "-af", f"{louder}aresample={rate}:filter_size=128:cutoff=0.97:osf=s16:dither_method=triangular",
                            "-sample_fmt", "s16", "-c:a", "pcm_s16le" if kind == "wav" else "flac", str(out)],
                           capture_output=True, creationflags=spatial.NOWIN)
        if r.returncode:
            raise RuntimeError("Could not write the 16-bit file: " + r.stderr.decode("utf-8", "replace")[-200:])
        if kind == "mp3":
            data, _ = sf.read(out)
            sf.write(path, data, rate, format="MP3", subtype="MPEG_LAYER_III", bitrate_mode="CONSTANT", compression_level=0.0)
        else:
            shutil.move(out, path)
    _tag(path, kind, tags, cover)
    return path


def _decimate(y, q):
    n = np.arange(63) - 31
    taps = np.sinc(n / q) / q * np.kaiser(63, 8)
    return np.stack([np.convolve(y[:, c], taps, "same")[::q] for c in (0, 1)], axis=1)
