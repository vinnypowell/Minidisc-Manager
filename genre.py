"""A genre for each disc, shown as a badge beside "Disc Information".

It is kept on this PC (genres.json, per disc) and, on a Hi-MD disc, also as one small file, /GENRE.JSN in the root folder, so it travels with the disc.
The recorder ignores the file and no titles are changed. GenreMixin is mixed into himd_app.Api.
"""
import json
import os
import shutil
import tempfile

from mdm_paths import BACKUP_DIR, USER_DIR

GENRE_FILE = os.path.join(USER_DIR, 'genres.json')            # {'discs': {disc key: {'genre', 'title'}}, 'custom': [names the user added]}
DISC_NAME = 'GENRE.JSN'
MAX_NAME = 30

GENRES = ('Acoustic', 'Alternative', 'Ambient', 'Audiobook', 'Blues', 'Children\u2019s', 'Christmas', 'Classical', 'Comedy', 'Compilation', 'Country',
          'Dance', 'Disco', 'Drum & Bass', 'Easy Listening', 'Electronic', 'Folk', 'Funk', 'Gospel', 'Grunge', 'Hip-Hop', 'House', 'Indie', 'Industrial',
          'Jazz', 'K-Pop', 'Latin', 'Metal', 'Mixtape', 'New Age', 'New Wave', 'Opera', 'Podcast', 'Pop', 'Prog Rock', 'Punk', 'R&B', 'Radio', 'Reggae',
          'Rock', 'Ska', 'Soul', 'Soundtrack', 'Spoken Word', 'Synth-Pop', 'Techno', 'Trance', 'Trip-Hop', 'World')


def clean(name):
    return ' '.join(str(name or '').split())[:MAX_NAME]


class GenreMixin:
    _genre_key, _genre_title, _genre_on_disc = '', '', False
    _genre_now = {'genre': '', 'groups': {}}                      # for the disc loaded: its own genre and {group name: genre}

    def _genre_read(self):
        try:
            with open(GENRE_FILE, 'r', encoding='utf-8') as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        return {'discs': d.get('discs') if isinstance(d.get('discs'), dict) else {}, 'custom': [c for c in d.get('custom') or [] if isinstance(c, str)]}

    def _genre_write(self, d):
        os.makedirs(USER_DIR, exist_ok=True)
        tmp = GENRE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, GENRE_FILE)

    @staticmethod
    def _genre_entry(d):
        """{'genre', 'groups'} out of a stored entry or the disc's file, whatever shape it is in."""
        d = d if isinstance(d, dict) else {}
        groups = d.get('groups') if isinstance(d.get('groups'), dict) else {}
        return {'genre': clean(d.get('genre')), 'groups': {str(k): clean(v) for k, v in groups.items() if clean(v)}}

    def _genre_state(self, **more):
        custom = self._genre_read()['custom']
        return dict({'genre': self._genre_now['genre'], 'groups': dict(self._genre_now['groups']), 'onDisc': self._genre_on_disc,
                     'list': sorted(set(GENRES) | set(custom), key=str.lower), 'custom': custom}, **more)

    def _genre_on_load(self, key, title, fs=None):
        """For the disc just loaded. `fs` is given for a Hi-MD disc: its own GENRE.JSN wins over what this PC remembers."""
        self._genre_key, self._genre_title, self._genre_on_disc = key or '', (title or '').strip(), False
        found = None
        if fs is not None:
            try:
                ent = next((e for e in fs.listdir('/') if not e['dir'] and e['short'].upper() == DISC_NAME), None)
                if ent and 0 < ent['size'] <= 20000:
                    found = self._genre_entry(json.loads(bytes(fs.read_file('/' + DISC_NAME)).decode('utf-8-sig')))
                    self._genre_on_disc = True
            except Exception:
                found = None
        if found is None:
            discs = self._genre_read()['discs']
            mine = discs.get(self._genre_key)
            if mine is None and fs is None and self._genre_title:  # a standard disc is recognised by its track lengths, which change as tracks are added
                mine = next((v for v in discs.values() if v.get('title') == self._genre_title), None)
                if mine and self._genre_key:
                    self._genre_now = self._genre_entry(mine)
                    self._genre_remember()
            found = self._genre_entry(mine)
        self._genre_now = found
        return self._genre_state()

    def _genre_remember(self):
        if not self._genre_key:
            return
        d, now = self._genre_read(), self._genre_now
        if now['genre'] or now['groups']:
            d['discs'][self._genre_key] = dict(now, title=self._genre_title)
        else:                                                     # also forget older entries under the same title, or it would come back from one
            d['discs'] = {k: v for k, v in d['discs'].items()
                          if k != self._genre_key and not (self._genre_key.startswith('md-') and self._genre_title and v.get('title') == self._genre_title)}
        self._genre_write(d)

    def _genre_store(self, index):
        """Keeps what _genre_now holds. ON A HI-MD DISC THIS WRITES /GENRE.JSN (or removes it)."""
        self._genre_remember()
        if self._is_netmd(index):
            return self._genre_state()
        now = self._genre_now
        some = bool(now['genre'] or now['groups'])
        if not some and not self._genre_on_disc:
            return self._genre_state()
        args = {'backupDir': os.path.join(BACKUP_DIR, 'genre_latest')}
        folder = tempfile.mkdtemp(prefix='mdm-genre-')
        try:
            if some:
                args['file'] = os.path.join(folder, DISC_NAME)
                with open(args['file'], 'w', encoding='utf-8', newline='\n') as f:
                    json.dump(dict(now, app='MiniDiscManager', version=1), f, ensure_ascii=False)
            with self._lock:
                res = self._run_helper('genre_set' if some else 'genre_remove', args)
            if 'error' in res:
                self.log('genre on disc failed: %s' % res['error'])
                self._genre_on_disc = False
                return self._genre_state(error='Kept on this PC, but it could not be written to the disc: %s' % res['error'])
            self._genre_on_disc = some
            return self._genre_state()
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def genre_set(self, index, name, group=''):
        """Gives the loaded disc, or its group `group`, a genre ('' takes it away)."""
        name, group = clean(name), str(group or '').strip()
        d = self._genre_read()
        known = {g.lower(): g for g in list(GENRES) + d['custom']}
        if name and name.lower() in known:
            name = known[name.lower()]
        elif name:
            d['custom'].append(name)
            self._genre_write(d)
        if not self._genre_key:
            return self._genre_state(error='This disc has nothing on it to recognise it by yet. Add a track first.')
        groups = dict(self._genre_now['groups'])
        if not group:
            self._genre_now = {'genre': name, 'groups': groups}
        else:
            if name:
                groups[group] = name
            else:
                groups.pop(group, None)
            self._genre_now = {'genre': self._genre_now['genre'], 'groups': groups}
        return self._genre_store(index)

    def genre_rename(self, index, old, new):
        """A group was renamed: its genre follows the new name."""
        old, new = str(old or '').strip(), str(new or '').strip()
        groups = dict(self._genre_now['groups'])
        if old not in groups or old == new:
            return self._genre_state()
        name = groups.pop(old)
        if new:
            groups[new] = name
        self._genre_now = {'genre': self._genre_now['genre'], 'groups': groups}
        return self._genre_store(index)

    def genre_forget(self, name):
        """Takes one of the user's own genres out of the list (discs that have it keep it)."""
        d = self._genre_read()
        d['custom'] = [c for c in d['custom'] if c != name]
        self._genre_write(d)
        return {'ok': True}
