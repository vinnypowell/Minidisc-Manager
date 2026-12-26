"""Saved copies for casting (0.50.0). CastCopiesMixin is mixed into himd_app.Api.

Reading a spatial track from the disc takes about half a minute, and the album video made for a Google TV takes longer. With the setting
"Keep copies of what is read for casting" (on by default) those files are kept in CAST_DIR between runs, so the next play of the same disc starts
quickly. The user is reminded that they use disk space: when playback is stopped the page asks whether to keep or delete this disc's copy
(cast_copies_info / cast_copies_clear), and Settings shows the total with a Delete button. With the setting off the files go in PLAY_DIR as before
(deleted on exit). A copy is used only while the disc, the file name and the file size still match (the names are made from them)."""
import json
import os
import threading

import saved_data
from mdm_paths import CAST_DIR, PLAY_DIR

LIMIT = 5 * 1024 ** 3                         # above this the page mentions the size (the question itself respects "do not ask again")
_INDEX = os.path.join(CAST_DIR, 'index.json')
_lock = threading.Lock()


def _load():
    try:
        with open(_INDEX, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(idx):
    try:
        os.makedirs(CAST_DIR, exist_ok=True)
        with open(_INDEX + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(idx, f)
        os.replace(_INDEX + '.tmp', _INDEX)
    except OSError:
        pass


def _files_of(names):
    """The files in CAST_DIR that belong to the noted names (a name and anything made from it: name.opus, name.wv, name.part...)."""
    try:
        have = os.listdir(CAST_DIR)
    except OSError:
        return []
    return [f for f in have if f != 'index.json' and any(f == n or f.startswith(n + '.') for n in names)]


def _size(files):
    t = 0
    for f in files:
        try:
            t += os.path.getsize(os.path.join(CAST_DIR, f))
        except OSError:
            pass
    return t


def _remove(files):
    free = set(saved_data.unkept(files))
    for f in files:
        if f not in free and '.part' not in f:
            continue                               # the user ticked Keep
        try:
            os.remove(os.path.join(CAST_DIR, f))
        except OSError:
            pass                                   # still being served: it goes at the next clean-up


class CastCopiesMixin:
    def _cast_dir(self):
        """Where files read or made for casting go: the saved-copies folder, or the temporary one when the setting is off."""
        return CAST_DIR if self._app_setting('keepCastCopies') is not False else self._play_dir

    def _cast_note(self, *paths, label=''):
        """Remembers that these files (in CAST_DIR) belong to the disc that is loaded. A new album video replaces the disc's older ones."""
        names = [os.path.basename(p) for p in paths if p and os.path.dirname(os.path.abspath(p)) == os.path.abspath(CAST_DIR)]
        if not names:
            return
        if label:
            saved_data.label_cast(names, label)
        with _lock:
            idx = _load()
            key = self._disc_key or ''
            cur = idx.setdefault(key, [])
            if any(n.startswith('album-') for n in names):
                old = [n for n in cur if n.startswith(('album-', 'albumviz-')) and n not in names]
                _remove(_files_of(old))
                gone = set(saved_data.unkept(old))
                cur[:] = [n for n in cur if n not in gone]
            for n in names:
                if n not in cur:
                    cur.append(n)
            _save(idx)

    def cast_copies_info(self):
        """{on, ask, disc, total, limit, over}: sizes in bytes of this disc's saved copies and of all of them."""
        with _lock:
            idx = _load()
            try:
                allf = [f for f in os.listdir(CAST_DIR) if f != 'index.json']
            except OSError:
                allf = []
            free = saved_data.unkept(allf)                                      # kept files are never offered for deletion
            total, disc = _size(free), _size([f for f in _files_of(idx.get(self._disc_key or '', [])) if f in free])
        return {'on': self._app_setting('keepCastCopies') is not False, 'ask': self._app_setting('castCopiesAsk'), 'disc': disc, 'total': total,
                'limit': LIMIT, 'over': total > LIMIT}

    def cast_copies_clear(self, scope='disc'):
        """Deletes this disc's saved copies (scope 'disc') or every saved copy (scope 'all'). Returns the new sizes."""
        with _lock:
            idx = _load()
            if scope == 'all':
                try:
                    _remove([f for f in os.listdir(CAST_DIR) if f != 'index.json'])
                except OSError:
                    pass
                idx = {k: [n for n in v if n not in saved_data.unkept(v)] for k, v in idx.items()}
                idx = {k: v for k, v in idx.items() if v}
            else:
                key = self._disc_key or ''
                _remove(_files_of(idx.get(key, [])))
                names = idx.get(key, [])
                idx[key] = [n for n in names if n not in saved_data.unkept(names)]
                if not idx[key]:
                    idx.pop(key)
            _save(idx)
        return self.cast_copies_info()

    def _cast_copies_tidy(self):
        """At start: half-written files from a run that was cut short go; notes of files that are gone are forgotten."""
        with _lock:
            try:
                _remove([f for f in os.listdir(CAST_DIR) if '.part' in f])
            except OSError:
                return
            idx = _load()
            for key in list(idx):
                idx[key] = [n for n in idx[key] if _files_of([n])]
                if not idx[key]:
                    del idx[key]
            _save(idx)
