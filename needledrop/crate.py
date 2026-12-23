"""What the record crate shows: a sleeve for every saved album, and the turntable picture its record plays on."""
import base64
import io

import mutagen
from PIL import Image

import deck_photo
import player
from deck_common import record_size, vinyl_colour


def _url(img, kind, **options):
    out = io.BytesIO()
    img.save(out, kind, **options)
    return f"data:image/{kind.lower()};base64," + base64.b64encode(out.getvalue()).decode()


def _art(album):
    """The sleeve saved with the tracks, or None."""
    for name in ("cover.jpg", "cover.png"):
        try:
            return Image.open(album / name).convert("RGB")
        except (OSError, ValueError):
            pass
    return None


def sleeve(entry, album, counts, facts):
    """entry: from player.library; counts: tracks on each side; facts: release details."""
    files = player.track_files(album)
    version = "Stereo"
    if not files:                                      # only surround copies were kept
        version = entry["versions"][0]
        files = player.track_files(player.version_dir(album, version))
    lengths = [mutagen.File(f).info.length for f in files]
    if sum(counts) != len(files):
        counts = [len(files)]
    art = _art(album)
    if art:
        art.thumbnail((600, 600), Image.LANCZOS)
    colour = vinyl_colour(facts)
    return {"folder": entry["folder"], "artist": entry["artist"], "album": entry["album"], "versions": entry["versions"],
            "titles": [f.stem.split(" ", 1)[-1] for f in files], "marks": [sum(lengths[:i]) for i in range(len(files))],
            "total": sum(lengths), "counts": counts,
            "info": " · ".join(str(facts[k]) for k in ("Released", "Label", "Pressing")
                               if str(facts.get(k) or "").strip().lower() not in ("", "none")),
            "vinyl": "#%02x%02x%02x" % colour if colour else "#141414",
            "cover": _url(art, "JPEG", quality=88) if art else ""}


def turntable(album, facts, name):
    """One turn of the record on the chosen deck, and the arm at each step across the side."""
    if not deck_photo.has(name):
        name = "flamingo"
    inches, rpm = record_size(facts)
    deck = deck_photo.Photo(name, _art(album), inches, rpm, vinyl_colour(facts))
    return {"frames": [_url(f, "JPEG", quality=86) for f in deck.frames],
            "arms": [{"src": _url(arm, "PNG"), "x": at[0], "y": at[1]} for arm, at in deck.arms]}
