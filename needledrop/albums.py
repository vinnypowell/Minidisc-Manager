"""Album look-up: MusicBrainz for sides and track lengths, Cover Art Archive for sleeves."""
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

import discogs

AGENT = "Needledrop/1.0 (vinyl recording app)"
MB = "https://musicbrainz.org/ws/2/"


_resolve = socket.getaddrinfo


def _ipv4_first(host, *args, **kwargs):
    """MusicBrainz over IPv6 can fail or hang on some connections, so its ordinary address is tried first."""
    found = _resolve(host, *args, **kwargs)
    return sorted(found, key=lambda a: a[0] != socket.AF_INET) if host == "musicbrainz.org" else found


socket.getaddrinfo = _ipv4_first


def _get(url, tries=2, timeout=20):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 or attempt == tries - 1:
                raise
        except OSError:
            if attempt == tries - 1:
                raise
        time.sleep(1.5 * (attempt + 1))


def _artist(credit):
    return "".join(c.get("name", "") + c.get("joinphrase", "") for c in credit or [])


def _search_musicbrainz(text, size="", **patience):
    words = re.sub(r'[+\-&|!(){}\[\]^"~*?:\\/]', " ", text).strip()
    if not words:
        return []
    terms = " AND ".join(f"(release:{w} OR artist:{w})" for w in words.split())
    barcode = bool(re.fullmatch(r"\d{8,14}", words))
    if barcode:
        terms = f"barcode:{words}"
    vinyl = 'format:("12\\" Vinyl" OR "7\\" Vinyl" OR "10\\" Vinyl" OR "Vinyl")'
    if size in ("7", "10", "12") and not barcode:
        vinyl = f'format:"{size}\\" Vinyl"'
    elif size == "lp" and not barcode:
        vinyl = 'format:("12\\" Vinyl" OR "Vinyl") AND primarytype:album'
    # vinyl only: CD and download editions often carry different versions and running times
    url = MB + "release?" + urllib.parse.urlencode(
        {"query": f"{terms} AND {vinyl}", "fmt": "json", "limit": 40})
    return rank([{"id": r["id"], "source": "MusicBrainz", "title": r.get("title", ""),
                  "artist": _artist(r.get("artist-credit")), "year": (r.get("date") or "")[:4],
                  "country": r.get("country", ""), "tracks": r.get("track-count", 0),
                  "type": (r.get("release-group") or {}).get("primary-type", ""),
                  "format": ", ".join(dict.fromkeys(m.get("format") or "?" for m in r.get("media", [])))}
                 for r in json.loads(_get(url, **patience)).get("releases", [])])


def rank(results):
    """Albums before singles."""
    return sorted(results, key=lambda r: r["type"] != "Album")


def _release_musicbrainz(mbid, **patience):
    mbid = re.sub(r"[^0-9a-f\-]", "", mbid)
    r = json.loads(_get(f"{MB}release/{mbid}?inc=recordings+artist-credits+labels&fmt=json", **patience))
    return parse_release(r)


def parse_release(r):
    """Group tracks into sides: by the letter in 'A1', 'B2', else one side per disc."""
    sides = {}
    for m in r.get("media", []):
        if m.get("format") and "Vinyl" not in m["format"]:
            continue                          # e.g. the CD that came with a box set
        for t in m.get("tracks", []):
            letter = re.match(r"\s*([A-Za-z]{1,2})", t.get("number", ""))
            key = letter.group(1).upper() if letter else f'Disc {m.get("position", 1)}'
            length = t.get("length") or (t.get("recording") or {}).get("length")
            sides.setdefault(key, []).append(
                {"title": t.get("title", ""), "length": length / 1000 if length else None})
    flat = all(k.startswith("Disc ") for k in sides)        # CD or download: no A and B sides
    if flat:
        sides = {"All": [t for v in sides.values() for t in v]}
    labels = r.get("label-info") or []
    facts = {"Label": ", ".join(dict.fromkeys((l.get("label") or {}).get("name", "") for l in labels)),
             "Catalogue no.": ", ".join(dict.fromkeys(l.get("catalog-number") or "" for l in labels)),
             "Released": r.get("date") or "", "Country": r.get("country") or "",
             "Barcode": r.get("barcode") or "",
             "Size": next((m["format"].split()[0] for m in r.get("media", [])
                           if (m.get("format") or "").startswith(('7"', '10"', '12"'))), "")}
    return {"info": {k: v for k, v in facts.items() if v.strip(", ")}, "id": r.get("id"), "flat": flat, "title": r.get("title", ""),
            "artist": _artist(r.get("artist-credit")), "year": (r.get("date") or "")[:4],
            "sides": [{"name": k, "tracks": v} for k, v in sides.items()]}


def search(text, source, size=""):
    """One source at a time ("discogs" or "musicbrainz"), so the quick one is shown without waiting for the slow one."""
    try:
        return rank((discogs.search if source == "discogs" else _search_musicbrainz)(text, size))
    except (OSError, ValueError) as e:
        raise RuntimeError(f"The album look-up could not be reached ({e}).")


def release(rid):
    """The chosen pressing. A Discogs listing may lack track lengths: borrow_lengths fills those in later."""
    return discogs.release(rid) if rid.startswith("d:") else _release_musicbrainz(rid)


def _key(title):
    return re.sub(r"\W+", "", re.sub(r"\(.*?\)|\[.*?\]", "", title)).casefold()


def borrow_lengths(info, others=None):
    """Fill missing track lengths from another vinyl edition with the same number of tracks."""
    if others is None:
        patient = {"tries": 3, "timeout": 25}             # in the background, so there is time to try again
        matches = _search_musicbrainz(f'{info["artist"]} {info["title"]}', **patient)
        others = (_release_musicbrainz(m["id"], **patient) for m in matches[:3])
    missing = [t for s in info["sides"] for t in s["tracks"] if t["length"] is None]
    count = sum(len(s["tracks"]) for s in info["sides"])
    for other in others:
        if sum(len(s["tracks"]) for s in other["sides"]) != count:
            continue
        lengths = {_key(t["title"]): t["length"] for s in other["sides"] for t in s["tracks"] if t["length"]}
        for t in missing:
            t["length"] = t["length"] or lengths.get(_key(t["title"]))
        if all(t["length"] for t in missing):
            return


def cover(info):
    if info.get("source") == "discogs":
        return discogs.cover(info["image"]) if info.get("image") else None
    mbid = re.sub(r"[^0-9a-f\-]", "", info["id"])
    try:
        return _get(f"https://coverartarchive.org/release/{mbid}/front-500", tries=2)
    except OSError:
        return None
