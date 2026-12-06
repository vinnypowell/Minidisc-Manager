"""A Discogs link for each album on a disc, next to the Wikipedia link (wiki_link.py).

Discogs no longer lets a program search its database without an account. With the user's own access token (Discogs tab, "Discogs account…")
the album is searched on Discogs itself; without one, or when that finds nothing, the link is found through MusicBrainz, which lists the Discogs
page of most albums. The best matching album is taken (artist and title must match), and its Discogs 'master' page is the link: the album as
a whole, not one of its hundreds of pressings. If MusicBrainz has no Discogs page for it, the link is a Discogs search for the album, so the
user is still in the right neighbourhood. Links are kept on this PC (discogs.json) and, on a Hi-MD disc, in /WIKI.JSN ('discogs') beside the Wikipedia links.
Only the album and artist names are sent. DiscogsMixin is mixed into himd_app.Api; it uses the helpers of wiki_link.WikiMixin.
"""
import json
import os
import re
import time
import urllib.parse
import urllib.request
import webbrowser

from mdm_paths import USER_DIR
from wiki_link import UA, bare, find_entry, norm

LINK_FILE = os.path.join(USER_DIR, 'discogs.json')            # [{artist, album, url, search?, own?}]; url '' = the user removed it, so it is not looked up again
MB = 'https://musicbrainz.org/ws/2/'
LINK = re.compile(r'https://(www\.)?discogs\.com/(master|release|search|[a-z\-]+/(master|release))[/?][^\s<>"\'\\]*')
GOOD_TYPES = ('album', 'ep', 'single')


def link_ok(url):
    """A link that may be opened: a Discogs page. Links also come from files on discs, which may be anyone's."""
    url = str(url or '').strip()
    return url if len(url) <= 400 and LINK.fullmatch(url) else ''


def search_url(artist, album):
    """Discogs' own search for the album: the fallback when no exact page is known."""
    words = ('%s %s' % (artist or '', bare(artist, album)[1])).strip()
    return 'https://www.discogs.com/search/?' + urllib.parse.urlencode({'q': words, 'type': 'master'})


def clean(data):
    """The usable entries of a Discogs file (from this PC or from a disc)."""
    out = []
    for e in data if isinstance(data, list) else []:
        if isinstance(e, dict) and isinstance(e.get('album'), str) and e['album'].strip():
            item = {'artist': str(e.get('artist') or '')[:200], 'album': e['album'][:200], 'url': link_ok(e.get('url'))}
            if e.get('search'):
                item['search'] = True
            if e.get('own'):
                item['own'] = True
            out.append(item)
    return out[:500]


def _get(path, tries=3):
    """MusicBrainz's answer (parsed JSON). It wants about one request a second and sometimes says it is busy. Raises OSError."""
    last = None
    for n in range(tries):
        try:
            req = urllib.request.Request(MB + path + ('&' if '?' in path else '?') + 'fmt=json', headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read(3000000).decode('utf-8'))
            if isinstance(data, dict) and data.get('error') and 'busy' in str(data['error']):
                raise OSError('MusicBrainz is busy')
            return data
        except (OSError, ValueError) as exc:
            last = exc
            if getattr(exc, 'code', 0) not in (0, 429, 500, 502, 503, 504):
                break
            time.sleep(3 + 2 * n)
    raise OSError(str(last))


def candidates(artist, album):
    """MusicBrainz albums that clearly are this one, best first: [{id, score}]."""
    artist, name = bare(artist, album)
    query = 'releasegroup:"%s"' % name.replace('"', ' ')
    if artist:
        query += ' AND artist:"%s"' % artist.replace('"', ' ')
    data = _get('release-group/?' + urllib.parse.urlencode({'query': query, 'limit': 10}))
    want, who = norm(name), norm(artist)
    out = []
    for g in data.get('release-groups') or []:
        title = norm(g.get('title'))
        if title != want and title != norm(bare(artist, g.get('title'))[1]):
            continue
        credit = norm(' '.join('%s %s' % (c.get('name', ''), (c.get('artist') or {}).get('name', '')) for c in g.get('artist-credit') or []))
        if who and who not in credit:
            continue
        kind = str(g.get('primary-type') or '').casefold()
        rank = int(g.get('score') or 0) + (30 if kind in GOOD_TYPES else 0) - (15 if g.get('secondary-types') else 0)
        out.append({'id': g.get('id'), 'score': rank})
    return sorted(out, key=lambda c: -c['score'])[:3]


def api_find(artist, album):
    """The Discogs master page of the album from Discogs' own search (needs the user's token), or ''. Never raises: any trouble means 'not found'."""
    import discogs
    if not discogs.token():
        return ''
    artist, name = bare(artist, album)
    try:
        params = {'type': 'master', 'per_page': '10', 'release_title': name}
        if artist:
            params['artist'] = artist
        data = discogs._get('https://api.discogs.com/database/search?' + urllib.parse.urlencode(params)) or {}
    except Exception:
        return ''
    want, who = norm(name), norm(artist)
    for r in data.get('results') or []:
        who_name, _, title = str(r.get('title') or '').partition(' - ')
        if norm(title) != want or (who and who not in norm(who_name)):
            continue
        mid = r.get('master_id') or r.get('id')
        if str(mid).isdigit():
            return link_ok('https://www.discogs.com/master/%s' % mid)
    return ''


def find(artist, album):
    """(url, is_search): the Discogs page of the album, else Discogs' search for it. Raises OSError when MusicBrainz cannot be reached."""
    direct = api_find(artist, album)
    if direct:
        return direct, False
    for n, c in enumerate(candidates(artist, album)):
        time.sleep(1.1)
        data = _get('release-group/%s?inc=url-rels' % urllib.parse.quote(str(c['id'])))
        links = [link_ok((r.get('url') or {}).get('resource')) for r in data.get('relations') or [] if 'discogs.com' in str((r.get('url') or {}).get('resource'))]
        links = [u for u in links if u]
        best = next((u for u in links if '/master/' in u), None)
        if best:
            return best, False
    return search_url(artist, album), True


class DiscogsMixin:
    _dg_disc = ()                                             # the 'discogs' entries of /WIKI.JSN on the Hi-MD disc last loaded

    def _dg_read(self):
        try:
            with open(LINK_FILE, 'r', encoding='utf-8') as f:
                return clean(json.load(f))
        except (OSError, ValueError):
            return []

    def _dg_remember(self, artist, album, url, search=False, own=False):
        items = [e for e in self._dg_read() if (norm(e['artist']), norm(e['album'])) != (norm(artist), norm(album))]
        item = {'artist': artist, 'album': album, 'url': url}
        if search:
            item['search'] = True
        if own:
            item['own'] = True
        items.append(item)
        with open(LINK_FILE + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(items, f, ensure_ascii=False)
        os.replace(LINK_FILE + '.tmp', LINK_FILE)

    def _dg_entry(self, index, artist, album):
        """This PC's entry wins (it holds the user's own choice), else the disc's."""
        e = find_entry(self._dg_read(), artist, album)
        return e if e is not None else (None if self._is_netmd(index) else find_entry(list(self._dg_disc), artist, album))

    def _dg_wanted(self, index):
        """The Discogs entries to store on the disc: those of the albums on it."""
        out = []
        for artist, name in self._wiki_all('album'):
            e = self._dg_entry(index, artist, name)
            if e and e['url']:
                item = {'artist': artist, 'album': name, 'url': e['url']}
                item.update((k, e[k]) for k in ('search', 'own') if k in e)
                out.append(item)
        return out

    # -- called by the page ------------------------------------------------------------------------
    def discogs_for(self, index, number):
        """{'name', 'artist', 'url', 'search', 'onDisc'} for the album of a track; {} when it has no album name."""
        key = self._wiki_key(number, 'album')
        if not key:
            return {}
        artist, name = key
        e = self._dg_entry(index, artist, name)
        on = None if self._is_netmd(index) else find_entry(list(self._dg_disc), artist, name)
        url = e['url'] if e else ''
        return {'artist': artist, 'name': name, 'url': url, 'search': bool(e and e.get('search')), 'onDisc': bool(url and on and on['url'] == url)}

    def discogs_albums(self, index):
        """The albums on the disc that have a Discogs link, with their track numbers (the link under the album art). Reads nothing from the recorder."""
        out = []
        for artist, name in self._wiki_all('album'):
            e = self._dg_entry(index, artist, name)
            if e and e['url']:
                out.append({'name': name, 'url': e['url'], 'search': bool(e.get('search')),
                            'numbers': [t['number'] for t in self._tracks if norm(t.get('album')) == norm(name)]})
        return out

    def _dg_look(self, index, jobs):
        """Looks up [(artist, album)] one after the other, telling the page. Returns (found, trouble text)."""
        found, trouble = 0, ''
        for n, (artist, name) in enumerate(jobs):
            if n:
                time.sleep(1.1)
            if self._wiki_stop:
                break
            self._wiki_tell(i=n, total=len(jobs), name=name, field='album')
            try:
                url, is_search = find(artist, name)
            except OSError as exc:
                self.log('discogs search failed: %s' % exc)
                trouble = 'MusicBrainz (which knows the Discogs pages) could not be reached. Check the internet connection and try again.'
                break
            self._dg_remember(artist, name, url, search=is_search)
            found += 1
        return found, trouble

    def _dg_todo(self, index):
        return [a for a in self._wiki_all('album') if self._dg_entry(index, *a) is None]

    def discogs_find_all(self, index):
        """Every album without a Discogs link, then ONE write to a Hi-MD disc. Returns {found, saved, stopped, error?, saveError?}."""
        self._wiki_stop = False
        found, trouble = self._dg_look(index, self._dg_todo(index))
        if not self._is_netmd(index):
            self._wiki_tell(saving=True)
        res = self._wiki_save(index)
        out = {'found': found, 'saved': bool(res.get('saved')), 'stopped': self._wiki_stop}
        if res.get('error'):
            out['saveError'] = res['error']
        if trouble:
            out['error'] = trouble
        return out

    def discogs_find(self, index, number=None):
        """Looks up the albums that have no Discogs link yet, or that of one track's album when asked for, then stores the links on a Hi-MD disc."""
        if number is None:
            todo = self._dg_todo(index)
        else:
            key = self._wiki_key(number, 'album')
            if not key:
                return {'error': 'This track has no album name, so there is nothing to look up.'}
            todo = [key]
        self._wiki_stop = False
        found, trouble = self._dg_look(index, todo)
        out = dict(self._wiki_save(index), found=found)
        if trouble and not found:
            out['error'] = trouble
        return out

    def discogs_set(self, index, number, url):
        """The user's own Discogs link for the album of a track ('' removes it)."""
        key = self._wiki_key(number, 'album')
        if not key:
            return {'error': 'This track has no album name, so it cannot be given a link.'}
        if str(url or '').strip() and not link_ok(url):
            return {'error': 'That is not a Discogs address. It starts like https://www.discogs.com/master/'}
        link = link_ok(url)
        e = self._dg_entry(index, *key)
        if link and e and e['url'] == link:
            self._dg_remember(key[0], key[1], link, e.get('search', False), e.get('own', False))      # "Save to disc": keeps it as it was
        else:
            self._dg_remember(key[0], key[1], link, own=bool(link))
        return self._wiki_save(index)

    def discogs_open(self, url):
        """Shows the Discogs page in the same small window as the Wikipedia articles; the browser if that fails."""
        link = link_ok(url)
        if not link:
            return {'error': 'That is not a Discogs address.'}
        try:
            self._wiki_window(link, 'Discogs')
            return {'ok': True}
        except Exception as exc:
            self.log('discogs window failed: %r' % (exc,))
            webbrowser.open(link)
            return {'ok': True, 'popupError': '%s: %s' % (type(exc).__name__, exc)}

    def discogs_account(self):
        """{'linked': bool, 'user': name} - whether a Discogs access token is kept on this PC (the token itself never goes to the page)."""
        import discogs
        return {'linked': bool(discogs.token()), 'user': self._dg_user}

    _dg_user = ''

    def discogs_set_token(self, text):
        """Checks the access token with Discogs and keeps it on this PC ('' removes it). Returns {'linked', 'user'} or {'error'}."""
        import discogs
        text = str(text or '').strip()
        if not text:
            try:
                os.remove(discogs.TOKEN_FILE)
            except OSError:
                pass
            self._dg_user = ''
            return {'linked': False, 'user': ''}
        if not re.fullmatch(r'[A-Za-z0-9]{20,100}', text):
            return {'error': 'That does not look like a Discogs access token. It is one long string of letters and numbers, with no spaces.'}
        try:
            who = discogs._get('https://api.discogs.com/oauth/identity', tries=1, key=text) or {}
        except Exception:
            return {'error': 'Discogs did not accept that token (or could not be reached). Check it and the internet connection.'}
        if not who.get('username'):
            return {'error': 'Discogs did not accept that token.'}
        with open(discogs.TOKEN_FILE, 'w', encoding='ascii') as f:
            f.write(text)
        self._dg_user = str(who['username'])[:60]
        return {'linked': True, 'user': self._dg_user}

    def discogs_token_page(self):
        """Opens the page of the user's Discogs settings where an access token is made."""
        webbrowser.open('https://www.discogs.com/settings/developers')
        return {'ok': True}

    def discogs_search_page(self, artist, album):
        """Opens Discogs' own search in the browser, for the user to find the page."""
        webbrowser.open(search_url(artist, album))
        return {'ok': True}
