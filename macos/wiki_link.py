"""A Wikipedia link for each album, and one for each song that has an article of its own.

A link is looked up from the album and artist names, remembered on this PC (wiki.json) and, on a Hi-MD disc, stored as one tiny file,
/WIKI.JSN in the root folder ('albums' and 'songs'), so it travels with the disc. The recorder ignores the file. A standard disc cannot hold it, so there the link
is on this PC only. Only an article that is clearly this album is used; otherwise there is no link until the user pastes one.
WikiMixin is mixed into himd_app.Api.
"""
import json
import os
import re
import shutil
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import popout
from mdm_paths import BACKUP_DIR, USER_DIR

LINK_FILE = os.path.join(USER_DIR, 'wiki.json')               # [{artist, album, url}]; url '' = the user removed it, so it is not looked up again
SONG_FILE = os.path.join(USER_DIR, 'wiki_songs.json')         # the same for songs: [{artist, song, url}]
DISC_NAME = 'WIKI.JSN'
WINDOW_FILE = os.path.join(USER_DIR, 'wiki-window.json')      # where the article window was and how big, when last closed
UA = 'MiniDiscManager/1.0 (personal use)'
GAP = 2.5                                                     # seconds between two requests to Wikipedia (it answers "too many requests" to a faster pace)
_last = [0.0]


def fetch(req):
    """The answer of one Wikipedia request, at most one every GAP seconds. When Wikipedia asks for a pause (429) it waits as long as it asks
    (at most a minute) and tries again, twice, before giving up (then the error is raised as before)."""
    for attempt in range(3):
        wait = _last[0] + GAP - time.time()
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time()
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read(2000000).decode('utf-8'))
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 2:
                raise
            try:
                pause = float(exc.headers.get('Retry-After') or 0)
            except (TypeError, ValueError):
                pause = 0
            time.sleep(min(60.0, max(10.0 * (attempt + 1), pause)))
            _last[0] = time.time()
LANGS = ('en', 'fr', 'de', 'nl', 'es')
LINK = re.compile(r'https://[a-z][a-z\-]{1,11}(\.m)?\.wikipedia\.org/wiki/[^\s<>"\'\\]+')
ALBUM_WORDS = re.compile(r'\b(album|albums|[aá]lbum|ep|soundtrack|compilation|mixtape|studioalbum|livealbum|kompilation|soundtrackalbum|verzamelalbum|recopilatorio)\b|album\b')
SONG_WORDS = re.compile(r'\b(song|single|chanson|lied|canci[oó]n|sencillo|nummer van)\b')


def link_ok(url):
    """A link that may be opened: a Wikipedia article. Links also come from files on discs, which may be anyone's."""
    url = str(url or '').strip()
    return url if len(url) <= 400 and LINK.fullmatch(url) else ''


def plain(text):
    """Album name without edition notes: 'Violator (2006 Remaster)' -> 'Violator'."""
    text = str(text or '').strip()
    short = re.sub(r'\s*[\(\[][^\)\]]*(remaster|edition|deluxe|expanded|anniversary|version|atmos|5\.1|7\.1|surround|mix|disc|cd)[^\)\]]*[\)\]]', '', text, flags=re.I)
    short = re.sub(r'\s+-\s+[^-]*(remaster|edition|deluxe)[^-]*$', '', short, flags=re.I)
    return short.strip() or text


def bare(artist, album):
    """(artist, album name to search for): 'ABC - How to Be a Zillionaire (Remastered)' -> 'How to Be a Zillionaire'."""
    head, dash, rest = str(album or '').partition(' - ')
    if dash and rest.strip() and (norm(head) == norm(artist) if artist else False):
        album = rest
    return artist, plain(album)


def norm(text):
    text = unicodedata.normalize('NFKD', str(text or '')).casefold().replace('&', ' and ')
    text = ''.join(c for c in text if not unicodedata.combining(c))
    words = re.sub(r'[^\w]+', ' ', text).split()
    if words[:1] == ['the']:
        words = words[1:]
    return ' '.join(words)


def pick(pages, artist, album, song=False):
    """The article among Wikipedia's search answers that is clearly this album (or, with song, this song), or ''."""
    artist, album = bare(artist, album)
    if song and not artist:                                   # a song title alone says too little
        return ''
    want, who = norm(album), norm(artist)
    for p in sorted(pages, key=lambda p: p.get('index', 99)):
        title = str(p.get('title') or '')
        if want not in (norm(title), norm(re.sub(r'\s*\([^()]*\)$', '', title))):
            continue
        intro = str(p.get('extract') or '')
        kind = (str(p.get('description') or '') or re.split(r'(?<=[a-z\)]{2}\.)\s', intro)[0]).casefold()
        hint = re.search(r'\(([^()]*)\)$', title)
        kind += ' ' + (hint.group(1).casefold() if hint else '')
        if not SONG_WORDS.search(kind) if song else (not ALBUM_WORDS.search(kind) or SONG_WORDS.search(kind)):
            continue
        if who and who not in norm(' '.join((title, str(p.get('description') or ''), intro))):
            continue
        return link_ok(p.get('fullurl'))
    return ''


def search(artist, album, lang, song=False):
    """The Wikipedia article for an album (or song) ('' = none found), in the program's language first, then English. Raises OSError when offline."""
    artist, name = bare(artist, album)
    for code in dict.fromkeys((lang if lang in LANGS else 'en', 'en')):
        query = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'formatversion': 2, 'generator': 'search', 'gsrlimit': 8,
                                        'gsrsearch': ('%s %s' % (name, artist)).strip(), 'prop': 'description|extracts|info',
                                        'exintro': 1, 'explaintext': 1, 'exlimit': 8, 'inprop': 'url'})
        req = urllib.request.Request('https://%s.wikipedia.org/w/api.php?%s' % (code, query), headers={'User-Agent': UA})
        data = fetch(req)
        url = pick((data.get('query') or {}).get('pages') or [], artist, album, song)
        if url:
            return url
    return ''


def versions(url):
    """{language: link} of an article in the program's languages (the article itself and Wikipedia's own links to the others). Raises OSError when offline."""
    m = re.match(r'https://([a-z\-]+)(?:\.m)?\.wikipedia\.org/wiki/([^#?]+)', url)
    if not m:
        return {}
    code, title = m.group(1), urllib.parse.unquote(m.group(2))
    out = {code: url} if code in LANGS else {}
    query = urllib.parse.urlencode({'action': 'query', 'format': 'json', 'formatversion': 2, 'titles': title, 'redirects': 1,
                                    'prop': 'langlinks', 'lllimit': 500, 'llprop': 'url'})
    req = urllib.request.Request('https://%s.wikipedia.org/w/api.php?%s' % (code, query), headers={'User-Agent': UA})
    data = fetch(req)
    for p in (data.get('query') or {}).get('pages') or []:
        for link in p.get('langlinks') or []:
            if link.get('lang') in LANGS and link_ok(link.get('url')):
                out.setdefault(link['lang'], link_ok(link['url']))
    return out


def link_for(entry, lang):
    """The link of an entry in this language, else in English, else as it was found or pasted."""
    langs = entry.get('langs') or {}
    return langs.get(lang) or langs.get('en') or entry.get('url') or ''


def albums_of(tracks):
    """[(artist, album)] on the disc. The artist is '' for a compilation (no artist has most of the album's tracks)."""
    by = {}
    for t in tracks:
        name = (t.get('album') or '').strip()
        if name:
            by.setdefault(norm(name), (name, []))[1].append((t.get('artist') or '').strip())
    out = []
    for name, artists in by.values():
        top = max(set(artists), key=artists.count)
        out.append((top if artists.count(top) * 10 >= len(artists) * 6 else '', name))
    return out


def song_of(track):
    """(artist, song title) of a track, or None. A standard disc has titles only, often written 'Artist - Title'."""
    artist, title = str(track.get('artist') or '').strip(), str(track.get('title') or '').strip()
    if title == '(untitled)':
        return None
    head, dash, rest = title.partition(' - ')
    if dash and rest.strip() and (not artist or norm(head) == norm(artist)):
        artist, title = artist or head.strip(), rest.strip()
    return (artist, title) if title else None


def find_entry(items, artist, album, field='album'):
    same = [e for e in items if norm(e.get(field)) == norm(album)]
    if field == 'song':                                       # two artists' songs of the same name are different songs
        return next((e for e in same if norm(e.get('artist')) == norm(artist)), None)
    return next((e for e in same if norm(e.get('artist')) == norm(artist)), None) or next((e for e in same if not e.get('artist')), None)


def clean(data, field='album'):
    """The usable entries of a wiki file (from this PC or from a disc)."""
    out = []
    for e in data if isinstance(data, list) else []:
        if isinstance(e, dict) and isinstance(e.get(field), str) and e[field].strip():
            item = {'artist': str(e.get('artist') or '')[:200], field: e[field][:200], 'url': link_ok(e.get('url'))}
            if isinstance(e.get('langs'), dict):                  # the same article in the program's languages
                item['langs'] = {c: link_ok(e['langs'][c]) for c in LANGS if link_ok(e['langs'].get(c))}
            if e.get('own'):                                      # pasted by the user: used whatever the language
                item['own'] = True
            out.append(item)
    return out[:500]


class WikiMixin:
    _wiki_disc = ()                                           # the entries of /WIKI.JSN on the Hi-MD disc last loaded

    _wiki_disc_songs = ()
    _wiki_missed = frozenset()                                # songs looked up without success since the app started

    def _wiki_read(self, field='album'):
        try:
            with open(SONG_FILE if field == 'song' else LINK_FILE, 'r', encoding='utf-8') as f:
                return clean(json.load(f), field)
        except (OSError, ValueError):
            return []

    def _wiki_remember(self, artist, album, url, field='album', langs=None, own=False):
        items = [e for e in self._wiki_read(field) if (norm(e['artist']), norm(e[field])) != (norm(artist), norm(album))]
        item = {'artist': artist, field: album, 'url': url}
        if langs is not None:
            item['langs'] = langs
        if own:
            item['own'] = True
        items.append(item)
        path = SONG_FILE if field == 'song' else LINK_FILE
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)

    def _wiki_on_load(self, fs):
        self._wiki_disc, self._wiki_disc_songs, self._dg_disc, self._dgs_disc = [], [], [], []
        try:
            ent = next((e for e in fs.listdir('/') if not e['dir'] and e['short'].upper() == DISC_NAME), None)
            if ent and 0 < ent['size'] <= 1500000:
                data = json.loads(bytes(fs.read_file('/' + DISC_NAME)).decode('utf-8'))
                self._wiki_disc, self._wiki_disc_songs = clean(data.get('albums')), clean(data.get('songs'), 'song')
                import discogs_link                                              # (imported here: it uses this module's helpers)
                self._dg_disc = discogs_link.clean(data.get('discogs'))          # the albums' Discogs links share the file
                self._dgs_disc = discogs_link.clean_songs(data.get('discogsSongs'))   # so do the Discogs links of single tracks
        except Exception as exc:
            self.log('wiki links on the disc could not be read: %s' % exc)

    def _wiki_on_disc(self, field):
        return self._wiki_disc_songs if field == 'song' else self._wiki_disc

    def _wiki_entry(self, index, artist, album, field='album'):
        """This PC's entry wins (it holds the user's own choice), else the disc's."""
        e = find_entry(self._wiki_read(field), artist, album, field)
        return e if e is not None else (None if self._is_netmd(index) else find_entry(self._wiki_on_disc(field), artist, album, field))

    def _wiki_key(self, number, field):
        if field != 'song':
            return self._wiki_album(number)
        t = next((x for x in self._tracks if x['number'] == int(number)), None)
        return song_of(t) if t else None

    def _wiki_all(self, field):
        """Every (artist, name) on the disc that can have a link."""
        if field != 'song':
            return albums_of(self._tracks)
        return list(dict.fromkeys(k for k in (song_of(t) for t in self._tracks) if k))

    def _wiki_album(self, number):
        """(artist, album) of a track, as the album is known across the disc."""
        t = next((x for x in self._tracks if x['number'] == int(number)), None)
        if not t or not (t.get('album') or '').strip():
            return None
        return next((a for a in albums_of(self._tracks) if norm(a[1]) == norm(t['album'])), None)

    def _wiki_save(self, index):
        """WRITES A FILE TO THE DISC when the links of the albums on it differ from its /WIKI.JSN. Returns {'saved': bool} or {'error'}."""
        if self._is_netmd(index):
            return {'saved': False}
        wanted = {'album': [], 'song': []}
        for field in wanted:
            for artist, name in self._wiki_all(field):
                e = self._wiki_entry(index, artist, name, field)
                if e and e['url']:
                    item = {'artist': artist, field: name, 'url': e['url']}
                    item.update((k, e[k]) for k in ('langs', 'own') if k in e)
                    wanted[field].append(item)
        albums, songs, discogs, dsongs = wanted['album'], wanted['song'], self._dg_wanted(index), self._dgs_wanted(index)
        if albums == list(self._wiki_disc) and songs == list(self._wiki_disc_songs) and discogs == list(self._dg_disc) and dsongs == list(self._dgs_disc):
            return {'saved': False}
        folder = tempfile.mkdtemp(prefix='mdm-wiki-')
        try:
            args = {'backupDir': os.path.join(BACKUP_DIR, 'wiki_latest')}
            if albums or songs or discogs or dsongs:
                args['file'] = os.path.join(folder, DISC_NAME)
                with open(args['file'], 'w', encoding='utf-8', newline='\n') as f:
                    json.dump({'app': 'MiniDiscManager', 'version': 1, 'albums': albums, 'songs': songs, 'discogs': discogs, 'discogsSongs': dsongs}, f, ensure_ascii=False)
            res = {'error': 'not tried'}
            for attempt in range(3):                          # a recorder can stay busy for a few seconds after a write
                with self._lock:
                    res = self._run_helper('wiki_set' if albums or songs or discogs or dsongs else 'wiki_remove', args)
                if 'error' not in res:
                    self._wiki_disc, self._wiki_disc_songs, self._dg_disc, self._dgs_disc = albums, songs, discogs, dsongs
                    return {'saved': True}
                time.sleep(2.5)
            self.log('wiki save failed: %s' % res['error'])
            return {'error': res['error']}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # -- called by the page ------------------------------------------------------------------------
    def wiki_for(self, index, number, field='album', lang='en'):
        """What is known about the album (or song) of a track: {'name', 'artist', 'url', 'onDisc'}; {} when it has no name."""
        key = self._wiki_key(number, field)
        if not key:
            return {}
        artist, name = key
        e = self._wiki_entry(index, artist, name, field)
        url = link_for(e, lang) if e else ''
        on = None if self._is_netmd(index) else find_entry(self._wiki_on_disc(field), artist, name, field)
        return {'artist': artist, 'name': name, 'url': url, 'onDisc': bool(url and on and link_for(on, lang) == url)}

    def wiki_albums(self, index, lang='en'):
        """The albums on the disc that have a link, with their track numbers (the link under the album art). Reads nothing from the recorder."""
        out = []
        for artist, name in self._wiki_all('album'):
            e = self._wiki_entry(index, artist, name)
            if e and e['url']:
                out.append({'name': name, 'url': link_for(e, lang), 'numbers': [t['number'] for t in self._tracks if norm(t.get('album')) == norm(name)]})
        return out

    def wiki_marks(self, index, lang='en'):
        """{track number: link} for the tracks whose song has a link (the W button in the track list). Reads nothing from the recorder."""
        out = {}
        for t in self._tracks:
            key = song_of(t)
            e = self._wiki_entry(index, *key, field='song') if key else None
            if e and e['url']:
                out[str(t['number'])] = link_for(e, lang)
        return out

    _wiki_stop = False

    def _wiki_tell(self, **kw):
        w = getattr(self, '_window', None)
        if w:
            try:
                w.evaluate_js('window.onWikiProgress && window.onWikiProgress(%s)' % json.dumps(kw))
            except Exception:
                pass

    def wiki_cancel(self):
        self._wiki_stop = True
        return {'ok': True}

    def _wiki_todo(self, index, field):
        """The albums (or songs) on the disc that still have to be looked up, or whose link lacks its other languages."""
        out = []
        for a in self._wiki_all(field):
            e = self._wiki_entry(index, *a, field=field)
            if e is None:
                if not (field == 'song' and (not a[0] or a in self._wiki_missed)):
                    out.append(a)
            elif e['url'] and 'langs' not in e and not e.get('own'):
                out.append(a)
        return out

    def _wiki_look(self, index, jobs, lang):
        """Looks up [(field, artist, name)] one after the other, telling the page. Returns (found, names not found, trouble text)."""
        found, missing, trouble = 0, [], ''
        for n, (field, artist, name) in enumerate(jobs):
            if self._wiki_stop:
                break
            self._wiki_tell(i=n, total=len(jobs), name=name, field=field)
            e = self._wiki_entry(index, artist, name, field)
            url, new = (e['url'] if e else ''), False
            try:
                if not url:
                    url, new = search(artist, name, lang, field == 'song'), True
                if url:
                    if new:                                   # kept even if asking for the other languages fails
                        self._wiki_remember(artist, name, url, field)
                        found += 1
                    self._wiki_remember(artist, name, url, field, langs=versions(url))
            except (OSError, ValueError) as exc:              # keep, and store, what was found before this
                self.log('wiki search failed: %s' % exc)
                trouble = ('Wikipedia is asking for a short pause. Try again in a few minutes.' if getattr(exc, 'code', 0) == 429
                           else 'Wikipedia could not be reached. Check the internet connection.')
                break
            if not url:
                missing.append(name)
                if field == 'song':
                    self._wiki_missed = self._wiki_missed | {(artist, name)}
        return found, missing, trouble

    def wiki_find_all(self, index, lang='en'):
        """Every album and song without a link, then ONE write to a Hi-MD disc. Returns {found, saved, stopped, error?, saveError?}."""
        self._wiki_stop = False
        jobs = [(field,) + a for field in ('album', 'song') for a in self._wiki_todo(index, field)]
        found, _, trouble = self._wiki_look(index, jobs, lang)
        if not self._is_netmd(index):
            self._wiki_tell(saving=True)
        res = self._wiki_save(index)                          # also stores links found earlier that are not on the disc yet
        out = {'found': found, 'saved': bool(res.get('saved')), 'stopped': self._wiki_stop}
        if res.get('error'):
            out['saveError'] = res['error']
        if trouble:
            out['error'] = trouble
        return out

    def wiki_find(self, index, lang='en', number=None, field='album'):
        """Looks up the albums (or songs) that have no link yet, or that of one track when asked for, then stores the links on a Hi-MD disc."""
        if number is None:
            todo = self._wiki_todo(index, field)
        else:
            key = self._wiki_key(number, field)
            if not key:
                return {'error': 'This track has no %s name, so there is nothing to look up.' % ('song' if field == 'song' else 'album')}
            e = self._wiki_entry(index, *key, field=field)
            todo = [] if e and e['url'] and ('langs' in e or e.get('own')) else [key]
        self._wiki_stop = False
        found, missing, trouble = self._wiki_look(index, [(field,) + tuple(a) for a in todo], lang)
        out = dict(self._wiki_save(index), found=found, missing=missing)
        if trouble and not found:
            out['error'] = trouble
        return out

    def wiki_set(self, index, number, url, field='album'):
        """The user's own link for the album (or song) of a track ('' removes it)."""
        key = self._wiki_key(number, field)
        if not key:
            return {'error': 'This track has no %s name, so it cannot be given a link.' % ('song' if field == 'song' else 'album')}
        if str(url or '').strip() and not link_ok(url):
            return {'error': 'That is not a Wikipedia article address. It starts like https://en.wikipedia.org/wiki/'}
        link = link_ok(url)
        e = self._wiki_entry(index, *key, field=field)
        if link and e and link in [e['url']] + list((e.get('langs') or {}).values()):
            self._wiki_remember(key[0], key[1], e['url'], field, e.get('langs'), e.get('own'))     # "Save to disc": keeps every language
        else:
            self._wiki_remember(key[0], key[1], link, field, own=bool(link))
        return self._wiki_save(index)

    _wiki_win = None

    def wiki_open(self, url):
        """Shows the article in a small window of its own (movable and resizable, the next link uses the same one); the browser if that fails."""
        link = link_ok(url)
        if not link:
            return {'error': 'That is not a Wikipedia address.'}
        try:
            self._wiki_window(link)
            return {'ok': True}
        except Exception as exc:
            self.log('wiki window failed: %r' % (exc,))
            webbrowser.open(link)
            return {'ok': True, 'popupError': '%s: %s' % (type(exc).__name__, exc)}

    def _wiki_window(self, link, title='Wikipedia'):
        import webview
        if self._wiki_win is not None:
            try:
                self._wiki_win.load_url(link)
                try:
                    self._wiki_win.set_title(title)
                except Exception:
                    pass
                self._wiki_win.restore()
                self._wiki_win.show()
                return
            except Exception:
                self._wiki_win = None
        try:
            with open(WINDOW_FILE, encoding='utf-8') as f:
                geom = {k: int(v) for k, v in json.load(f).items() if k in ('x', 'y', 'w', 'h')}
        except (OSError, ValueError, TypeError, AttributeError):
            geom = {}
        w, h = max(360, min(geom.get('w', 560), 4000)), max(320, min(geom.get('h', 680), 3000))
        pos = {}
        if 'x' in geom and 'y' in geom and popout._on_screen(geom['x'], geom['y'], w, h):
            pos = {'x': geom['x'], 'y': geom['y']}
        win = webview.create_window(title, link, width=w, height=h, min_size=(360, 320), text_select=True, zoomable=True, **pos)

        def resized(*a):
            if len(a) >= 2 and a[0] >= 360 and a[1] >= 320:     # a minimised window reports a tiny size: not kept
                geom['w'], geom['h'] = int(a[0]), int(a[1])

        def moved(*a):
            if len(a) >= 2 and a[0] > -20000 and a[1] > -20000:
                geom['x'], geom['y'] = int(a[0]), int(a[1])

        def closing(*_a):                                        # read while the window still exists (a window never moved or resized reports nothing)
            try:
                if win.width >= 360 and win.height >= 320 and win.x > -20000:
                    geom.update(w=int(win.width), h=int(win.height), x=int(win.x), y=int(win.y))
            except Exception:
                pass                                            # returns None: False would stop the window closing

        def closed(*_a):
            self._wiki_win = None
            try:
                with open(WINDOW_FILE, 'w', encoding='utf-8') as f:
                    json.dump(geom, f)
            except OSError:
                pass
        win.events.resized += resized
        win.events.moved += moved
        win.events.closing += closing
        win.events.closed += closed
        self._wiki_win = win

    def wiki_window_close(self):
        win, self._wiki_win = self._wiki_win, None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        return {'ok': True}

    def wiki_search_page(self, artist, album, lang='en'):
        """Opens Wikipedia's own search in the browser, for the user to find the article."""
        webbrowser.open('https://%s.wikipedia.org/w/index.php?%s' % (lang if lang in LANGS else 'en',
                        urllib.parse.urlencode({'title': 'Special:Search', 'fulltext': 1, 'search': ('%s %s' % (bare(artist, album)[1], artist or '')).strip()})))
        return {'ok': True}
