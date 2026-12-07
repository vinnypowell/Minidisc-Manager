"""A folder dropped on the window: the audio files inside it (sub-folders too), in album order. Only reads; nothing is written anywhere."""
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor

from presplit import FFMPEG

EXTS = ('.oma', '.mp3', '.wav', '.flac', '.m4a', '.mp4', '.aac', '.ogg', '.oga', '.opus', '.wma', '.aif', '.aiff',
        '.dts', '.dtshd', '.ac3', '.eac3', '.thd', '.mlp', '.mka', '.mkv', '.m2ts')          # the same list as the helper accepts
LIMIT = 254                                                                                  # the most tracks a standard disc can hold


def _natural(name):
    """'2 b' before '10 a'."""
    return [(0, int(x), '') if x.isdigit() else (1, 0, x.casefold()) for x in re.split(r'(\d+)', name) if x]


def _numbers(path):
    """(disc, track) from the file's tags; track is 0 when there is none."""
    try:
        err = subprocess.run([FFMPEG, '-hide_banner', '-i', path], capture_output=True, timeout=20,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stderr.decode('utf-8', 'replace')
    except (OSError, subprocess.SubprocessError):
        return (0, 0)

    def tag(name, default):
        m = re.search(r'^\s+%s\s*:\s*(\d+)' % name, err, re.M | re.I)
        return int(m.group(1)) if m else default
    return (tag('disc', 1), tag('track', 0))


def _inside(root):
    """The audio files under `root`: each folder's own files by tag number when they all have one, else by name; then its sub-folders."""
    out = []
    for here, dirs, files in os.walk(root):
        dirs[:] = sorted((d for d in dirs if not d.startswith('.')), key=_natural)
        audio = sorted((f for f in files if not f.startswith('.') and f.lower().endswith(EXTS)), key=_natural)
        full = [os.path.join(here, f) for f in audio]
        if len(out) + len(full) > LIMIT:
            raise ValueError('That folder holds more than 254 audio files. Drop one album folder at a time.')
        numbers = {}
        if len(full) > 1:
            with ThreadPoolExecutor(max_workers=4) as pool:
                numbers = dict(zip(full, pool.map(_numbers, full)))
        if numbers and all(n[1] for n in numbers.values()):
            full.sort(key=numbers.get)
        out += full
    return out


def expand(paths):
    """{paths, folder}: folders replaced by the audio files in them. `folder` is the folder's name when exactly one folder (and nothing
    else) was given, for the group name. {error} when there is nothing to add or far too much."""
    paths = list(paths or [])
    folders = [p for p in paths if os.path.isdir(p)]
    if not folders:
        return {'paths': paths, 'folder': ''}
    out = []
    try:
        for p in paths:
            out += _inside(p) if os.path.isdir(p) else [p]
    except ValueError as exc:
        return {'error': str(exc)}
    if not out:
        return {'error': 'No audio files were found in that folder.'}
    name = os.path.basename(os.path.normpath(folders[0])) if len(paths) == 1 else ''
    return {'paths': out, 'folder': name[:120]}
