"""The quick album services (Deezer, then iTunes) for the disc lookup, and a way to stop a lookup that is taking too long.

The services answer in well under a second, so they are asked before MusicBrainz and Discogs (disc_lookup.find_release). Only the artist and album
words are sent.

Stopping: a Job holds a Skip flag and a time limit. step() runs one online part of the lookup in its own thread and gives up on it at once when the
job is skipped or out of time; the abandoned thread stops itself before its next request (check() / pause(), called by the services' own GETs).
Code that runs with no job (every other lookup in the program) is not affected."""
import re
import threading
import time
import urllib.parse

_local = threading.local()
_EDITION = re.compile(r'\s*[(\[][^)\]]*\b(?:edition|expanded|deluxe|remaster(?:ed)?|anniversary|version|bonus)\b[^)\]]*[)\]]\s*$|\s+-\s+(?:single|ep)\s*$', re.I)


class Stopped(BaseException):
    """The lookup was skipped or ran out of time. A BaseException, so the lookup's own "try the next one" handling does not swallow it."""
    def __init__(self, why):
        super().__init__(why)
        self.why = why                      # 'skip' or 'time'


class Job:
    def __init__(self, seconds, busy=None):
        self.ends = time.time() + seconds
        self.cancel = threading.Event()
        self.on_busy = busy                 # called with a service's name when it is busy or slow and is being tried again

    def why(self):
        return 'skip' if self.cancel.is_set() else 'time' if time.time() >= self.ends else ''


def check():
    job = getattr(_local, 'job', None)
    if job and job.why():
        raise Stopped(job.why())


def pause(seconds, service=None):
    """time.sleep for the services' retry pauses: ends at once when the lookup is stopped."""
    job = getattr(_local, 'job', None)
    if not job:
        time.sleep(seconds)
        return
    if service and job.on_busy and not job.why():
        job.on_busy(service)
    job.cancel.wait(max(0, min(seconds, job.ends - time.time())))
    check()


def step(job, fn, *args):
    """fn(*args), given up on (Stopped) as soon as the job is skipped or out of time. With no job it is simply called."""
    if job is None:
        return fn(*args)
    if job.why():
        raise Stopped(job.why())
    done, out = threading.Event(), {}

    def work():
        _local.job = job
        try:
            out['value'] = fn(*args)
        except BaseException as exc:
            out['error'] = exc
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    while not done.wait(0.1):
        if job.why():
            raise Stopped(job.why())
    if 'error' in out:
        raise out['error']
    return out['value']


def _get(url):
    check()
    import cover_search             # here, not at the top: cover_search and cdrip use this module
    data = cover_search._http(url, timeout=8)
    return data if isinstance(data, dict) else {}


def _album_name(name):
    """The album's plain name: a shop's "(Expanded Edition)" or "- Single" would otherwise end up in the track details."""
    return _EDITION.sub('', name or '').strip() or (name or '').strip()


def _deezer_ids(artist, album):
    data = _get('https://api.deezer.com/search/album?limit=10&q=' + urllib.parse.quote(' '.join(x for x in (artist, album) if x)))
    return [(str(r['id']), r.get('nb_tracks') or 0, r.get('title') or '', r) for r in data.get('data') or [] if r.get('id')]


def _deezer_release(rid, row):
    data = _get('https://api.deezer.com/album/%s/tracks?limit=200' % rid)
    tracks = [{'title': t.get('title') or '', 'artist': (t.get('artist') or {}).get('name') or '', 'seconds': t.get('duration') or 0}
              for t in data.get('data') or []]
    return {'id': 'deezer:' + rid, 'source': 'deezer', 'title': _album_name(row.get('title')), 'artist': (row.get('artist') or {}).get('name') or '',
            'date': '', 'country': '', 'image': row.get('cover_xl') or row.get('cover_big') or '', 'tracks': tracks}


def _itunes_ids(artist, album):
    term = urllib.parse.quote(' '.join(x for x in (artist, album) if x))
    for country in ('us', 'gb'):                    # each shop lists different albums
        data = _get('https://itunes.apple.com/search?term=%s&entity=album&limit=10&country=%s' % (term, country))
        rows = [(str(r['collectionId']), r.get('trackCount') or 0, r.get('collectionName') or '', dict(r, _country=country))
                for r in data.get('results') or [] if r.get('collectionId')]
        if rows:
            return rows
    return []


def _itunes_release(rid, row):
    data = _get('https://itunes.apple.com/lookup?id=%s&entity=song&limit=200&country=%s' % (rid, row['_country']))
    tracks = [{'title': t.get('trackName') or '', 'artist': t.get('artistName') or '', 'seconds': (t.get('trackTimeMillis') or 0) / 1000.0}
              for t in data.get('results') or [] if t.get('wrapperType') == 'track']
    art = row.get('artworkUrl100') or ''
    return {'id': 'itunes:' + rid, 'source': 'itunes', 'title': _album_name(row.get('collectionName')), 'artist': row.get('artistName') or '',
            'date': (row.get('releaseDate') or '')[:10], 'country': '', 'image': art.replace('100x100', '1000x1000'), 'tracks': tracks}


def fast_find(tracks, queries, score):
    """The best release on Deezer, then iTunes, for [(artist, album)] queries: (release, matched, {number: release track}) or (None, 0, {}).
    `score` is disc_lookup._score. Stops at a release matching 9 tracks in 10; at most a few albums are opened per service."""
    n, best = len(tracks), (None, 0, {})
    for ids, release in ((_deezer_ids, _deezer_release), (_itunes_ids, _itunes_release)):
        seen = set()
        for artist, album in queries[:3]:
            found_ids = ids(artist, album)
            # the albums with the disc's number of tracks first, then those without an "Expanded" or similar tail
            found_ids.sort(key=lambda r: (r[1] != n, r[1] < n, bool(_EDITION.search(r[2]))))
            for rid, _count, _name, row in found_ids:
                if rid in seen or len(seen) >= 5:
                    continue
                seen.add(rid)
                rel = release(rid, row)
                for t, r in enumerate(rel['tracks']):
                    r['n'], r['label'] = t + 1, str(t + 1)
                got, found = score(tracks, rel)
                if got > best[1]:
                    best = (rel, got, found)
                if got >= 0.9 * n:
                    return best
            if best[1] >= 0.8 * n:
                return best
    return best
