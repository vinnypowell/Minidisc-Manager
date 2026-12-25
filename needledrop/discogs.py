"""Discogs look-up, using the user's own access token, kept in the file MiniDisc Manager uses too.

Discogs lists vinyl pressings with their A and B sides. Track lengths are often missing there.
"""
import json
import os
import re
import urllib.parse
import urllib.request

API = "https://api.discogs.com/"
AGENT = "Needledrop/1.0 (vinyl recording app)"


def _token_file():
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), "MiniDiscManager", "discogs-token.txt")


def token():
    try:
        with open(_token_file(), encoding="ascii") as f:
            text = f.read(200).strip()
    except (OSError, ValueError):
        return ""
    return text if re.fullmatch(r"[A-Za-z0-9]{20,100}", text) else ""


def set_token(text):
    """Checks a token with Discogs and keeps it on this PC ("" removes it). Returns the Discogs user name."""
    text = str(text or "").strip()
    if not text:
        try:
            os.remove(_token_file())
        except FileNotFoundError:
            pass
        return ""
    if not re.fullmatch(r"[A-Za-z0-9]{20,100}", text):
        raise RuntimeError("That does not look like a Discogs access token. It is one long string of letters and "
                           "numbers, with no spaces.")
    try:
        name = str(json.loads(_get(API + "oauth/identity", text)).get("username") or "")[:60]
    except (OSError, ValueError):
        name = ""
    if not name:
        raise RuntimeError("Discogs did not accept that token, or could not be reached. Check it and the internet "
                           "connection.")
    os.makedirs(os.path.dirname(_token_file()), exist_ok=True)
    with open(_token_file(), "w", encoding="ascii") as f:
        f.write(text)
    return name


def _get(url, key=""):
    headers = {"User-Agent": AGENT}
    if url.startswith(API):              # the token goes to Discogs' API and nowhere else
        headers["Authorization"] = "Discogs token=" + (key or token())
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=25) as r:
        return r.read(8_000_000)


def _name(text):
    return re.sub(r"\s*\(\d+\)$", "", (text or "").strip())      # "Name (2)" -> "Name"


SIZES = {"lp": "LP", "12": '12"', "10": '10"', "7": '7"'}      # Discogs' own names


def search(text, size=""):
    if not token() or not text.strip():
        return []
    key = "barcode" if re.fullmatch(r"\d{8,14}", text.strip()) else "q"
    url = API + "database/search?" + urllib.parse.urlencode({key: text.strip(), "type": "release",
                                                    "format": "Vinyl" if key == "barcode" else SIZES.get(size, "Vinyl"),
                                                    "per_page": 40})
    out = []
    for r in json.loads(_get(url)).get("results", []):
        artist, _, album = (r.get("title") or "").partition(" - ")
        formats = r.get("format") or []
        if "Vinyl" not in formats:
            continue
        kind = ("Album" if {"LP", "Album"} & set(formats)
                else "Single" if {"Single", "EP", "Maxi-Single", '12"', '7"'} & set(formats) else "")
        out.append({"id": f'd:{r["id"]}', "source": "Discogs", "title": (album or artist).strip(),
                    "artist": _name(artist) if album else "", "year": str(r.get("year") or ""),
                    "country": r.get("country") or "", "tracks": 0, "type": kind,
                    "format": ", ".join(dict.fromkeys(formats[:4]))})
    return out


def release(rid):
    rid = re.sub(r"\D", "", rid)
    return parse_release(json.loads(_get(API + "releases/" + rid)))


def _seconds(text):
    m = re.fullmatch(r"\s*(?:(\d+):)?(\d{1,3}):(\d{2})\s*", text or "")
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


def details(data):
    """The facts about this pressing worth showing."""
    join = lambda values: ", ".join(dict.fromkeys(v for v in values if v))
    formats = data.get("formats") or []
    community = data.get("community") or {}
    rating = community.get("rating") or {}
    facts = {
        "Label": join(_name(l.get("name")) for l in data.get("labels") or []),
        "Catalogue no.": join(l.get("catno") for l in data.get("labels") or []),
        "Released": data.get("released_formatted") or data.get("released") or str(data.get("year") or ""),
        "Country": data.get("country") or "",
        "Pressing": join(v for f in formats if f.get("name") == "Vinyl"
                         for v in [*(f.get("descriptions") or []), f.get("text")]),
        "Genre": join(data.get("genres") or []),
        "Style": join(data.get("styles") or []),
        "Barcode": next((i.get("value") for i in data.get("identifiers") or []
                         if i.get("type") == "Barcode"), ""),
        "Discogs rating": (f'{rating.get("average")} / 5 from {rating.get("count")}'
                           if rating.get("count") else ""),
        "Collectors": (f'{community.get("have", 0):,} have it, {community.get("want", 0):,} want it'
                       if community.get("have") or community.get("want") else ""),
    }
    return {k: v for k, v in facts.items() if v}


def parse_release(data):
    lettered, everything = {}, []
    for t in data.get("tracklist") or []:
        if t.get("type_") == "heading" or not (t.get("title") or "").strip():
            continue
        track = {"title": t["title"].strip(), "length": _seconds(t.get("duration"))}
        everything.append(track)
        side = re.fullmatch(r"\s*([A-Z])\1?[\s.\-]?\d*[a-z]?\s*", t.get("position") or "")
        if side:
            lettered.setdefault(side.group(1), []).append(track)
    sides = lettered or {"All": everything}
    if not everything:
        raise RuntimeError("That Discogs release has no track list.")
    images = data.get("images") or []
    image = next((i for i in images if i.get("type") == "primary"), images[0] if images else {})
    artist = ""
    for a in data.get("artists") or []:
        join = a.get("join") or ""
        artist += _name(a.get("name")) + (", " if join == "," else f" {join} " if join else "")
    return {"id": f'd:{data.get("id")}', "source": "discogs", "flat": not lettered,
            "title": (data.get("title") or "").strip(), "artist": artist.strip(" ,"),
            "year": str(data.get("year") or ""), "image": image.get("uri") or "", "info": details(data),
            "sides": [{"name": k, "tracks": v} for k, v in sides.items()]}


def cover(url):
    try:
        return _get(url)
    except OSError:
        return None
