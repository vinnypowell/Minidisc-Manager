"""5.1 / 7.1 FLAC copies of saved tracks, made by MiniDisc Manager's Smart surround engine."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import export
import smart_engine
import spatial

_bundled = smart_engine._model_dirs


def _model_dirs():
    yield from _bundled()
    # running from source: MiniDisc Manager's copy of the models
    yield os.path.join(os.environ.get("LOCALAPPDATA", ""), "MiniDiscManager", "smart", "spleeter")


smart_engine._model_dirs = _model_dirs
Cancelled = smart_engine.Cancelled
STEPS = {"reading": "reading", "analysing": "analysing", "separating": "separating voice, drums and bass",
         "backing": "finding backing vocals", "placing": "placing the sound", "writing": "writing"}


def make(stereo, folder, mode, tags, cover, progress, cancel):
    """Write folder/<mode>/<same name>.flac from the stereo track file."""
    target = Path(folder) / mode
    target.mkdir(parents=True, exist_ok=True)
    out = target / (Path(stereo).stem + ".flac")
    with tempfile.TemporaryDirectory(prefix="needledrop-") as tmp:
        wav = os.path.join(tmp, "surround.wav")
        smart_engine.make(str(stereo), wav, mode, lambda s, f: progress(STEPS.get(s, s), f), cancel)
        part = os.path.join(tmp, "surround.flac")
        r = subprocess.run([spatial.FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", wav,
                            "-c:a", "flac", part], capture_output=True, creationflags=spatial.NOWIN)
        if r.returncode:
            raise RuntimeError("Could not write the surround file: "
                               + r.stderr.decode("utf-8", "replace")[-200:])
        export._tag(part, "flac", dict(tags, album=f'{tags["album"]} ({mode})'), cover)
        shutil.move(part, out)
    return out
