"""The Discogs and Wikipedia pages of the looked-up album, matched as MiniDisc Manager matches them.

Discogs: the very pressing when the album was chosen from a Discogs listing, else the album's 'master' page, else
Discogs' own search. Wikipedia: only an article that is clearly this album. Only album and artist names are sent.
"""
import json
import re
import unicodedata
import urllib.parse
import urllib.request

import discogs

AGENT = "Needledrop/1.0 (vinyl recording app)"
# the only pages ever opened: links are kept in files that could have been edited
LINK = re.compile(r'https://(www\.discogs\.com/(release/|master/|search/\?)|en\.wikipedia\.org/(wiki/|w/index\.php\?))'
                  r'[^\s<>"\'\\]+')
ALBUM_WORDS = re.compile(r"\b(album|albums|ep|soundtrack|compilation|mixtape)\b")
SONG_WORDS = re.compile(r"\b(song|single)\b")


def ok(url):
    return url if len(url or "") <= 400 and LINK.fullmatch(url or "") else ""


def key(album):
    """What the stored links were found for: a change to any of it means looking again."""
    return "|".join(str(album.get(k, "")).strip() for k in ("artist", "title", "release"))


def plain(text):
    """'Violator (2006 Remaster)' -> 'Violator'."""
    text = str(text or "").strip()
    short = re.sub(r"\s*[\(\[][^\)\]]*(remaster|edition|deluxe|expanded|anniversary|version|mix)[^\)\]]*[\)\]]", "",
                   text, flags=re.I)
    return short.strip() or text


def norm(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold().replace("&", " and ")
    words = re.sub(r"[^\w]+", " ", "".join(c for c in text if not unicodedata.combining(c))).split()
    return " ".join(words[1:] if words[:1] == ["the"] else words)


def pick(pages, artist, title):
    """The article among Wikipedia's search answers that is clearly this album, or ''."""
    want, who = norm(plain(title)), norm(artist)
    for p in sorted(pages, key=lambda p: p.get("index", 99)):
        name = str(p.get("title") or "")
        if want not in (norm(name), norm(re.sub(r"\s*\([^()]*\)$", "", name))):
            continue
        intro = str(p.get("extract") or "")
        kind = (str(p.get("description") or "") or re.split(r"(?<=[a-z\)]{2}\.)\s", intro)[0]).casefold()
        hint = re.search(r"\(([^()]*)\)$", name)
        kind += " " + (hint.group(1).casefold() if hint else "")
        if not ALBUM_WORDS.search(kind) or SONG_WORDS.search(kind):
            continue
        if who and who not in norm(" ".join((name, str(p.get("description") or ""), intro))):
            continue
        return ok(p.get("fullurl"))
    return ""


def wikipedia(artist, title):
    """(url, is_search). Raises OSError when Wikipedia cannot be reached."""
    words = f"{plain(title)} {artist}".strip()
    query = urllib.parse.urlencode({"action": "query", "format": "json", "formatversion": 2, "generator": "search",
                                    "gsrlimit": 8, "gsrsearch": words, "prop": "description|extracts|info",
                                    "exintro": 1, "explaintext": 1, "exlimit": 8, "inprop": "url"})
    request = urllib.request.Request("https://en.wikipedia.org/w/api.php?" + query, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=20) as r:
        data = json.loads(r.read(2_000_000))
    found = pick((data.get("query") or {}).get("pages") or [], artist, title)
    if found:
        return found, False
    return "https://en.wikipedia.org/w/index.php?" + urllib.parse.urlencode({"search": words}), True


def discogs_page(artist, title, release):
    """(url, "pressing" | "album" | "search")."""
    number = release[2:] if release.startswith("d:") else ""
    if number.isdigit():
        return "https://www.discogs.com/release/" + number, "pressing"
    name, who = plain(title), norm(artist)
    if discogs.token():
        query = {"type": "master", "per_page": 10, "release_title": name}
        if artist:
            query["artist"] = artist
        try:
            results = json.loads(discogs._get(discogs.API + "database/search?" + urllib.parse.urlencode(query)))
        except (OSError, ValueError):
            results = {}
        for r in results.get("results", []):
            theirs, _, album = str(r.get("title") or "").partition(" - ")
            number = str(r.get("master_id") or r.get("id"))
            if norm(album) == norm(name) and who in norm(theirs) and number.isdigit():
                return "https://www.discogs.com/master/" + number, "album"
    return ("https://www.discogs.com/search/?"
            + urllib.parse.urlencode({"q": f"{artist} {name}".strip(), "type": "all"})), "search"


def find(album):
    """The links to keep with the album. 'wiki' is left out when Wikipedia could not be asked, to try another time."""
    artist, title = album.get("artist", "").strip(), album.get("title", "").strip()
    url, kind = discogs_page(artist, title, str(album.get("release", "")))
    out = {"for": key(album), "discogs": ok(url), "discogs_kind": kind}
    try:
        url, searching = wikipedia(artist, title)
        out.update(wiki=ok(url), wiki_kind="search" if searching else "article")
    except (OSError, ValueError):
        pass
    return out
