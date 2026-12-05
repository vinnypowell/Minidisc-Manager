"""Everything the program keeps on this computer that takes up room, in one list: what it is, where it is, how big, and Keep / Remove for
each item. SavedDataMixin is mixed into himd_app.Api. Only touches files on this computer, never a disc.

Keep: a kept item is skipped by the program's own clean-ups (the "delete saved copies" question and button, a new album video replacing the
old one, the next extraction from a video file, deleting a track that has a saved copy) and cannot be ticked for removal until un-kept."""
import json
import os
import shutil
import tempfile
import time

from mdm_paths import (_APPDATA, ASR_DIR, BACKUP_DIR, CAST_DIR, CLONE_DIR, CONVERT_DIR, COPIES_DIR, LPSP_DIR, MKV_WORK, RESCUE_DIR,
                       SPATIAL_DIR, SPLIT_DIR)

UPDATE_DIR = os.path.join(tempfile.gettempdir(), 'MiniDiscManager-update')
KEEP_FILE = os.path.join(_APPDATA, 'keep.json')              # ['cast:<item>', 'copy:<id>', 'video:<folder>']
LABEL_FILE = os.path.join(_APPDATA, 'cast-labels.json')      # {cast item: what it is}; the files themselves only have code names


def _read(path, empty):
    try:
        with open(path, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, type(empty)) else empty
    except (OSError, ValueError):
        return empty


def _write(path, data):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(path + '.tmp', path)
    except OSError:
        pass


def kept():
    return set(_read(KEEP_FILE, []))


def cast_item(name):
    """The item a file in the casting folder belongs to: a spatial track and what was made from it, or an album video with its sound."""
    if name.startswith(('album-', 'albumviz-')):
        return 'album-' + name.split('-', 1)[1].split('.')[0]
    parts = name.split('.')
    return '.'.join(parts[:2])


def unkept(names):
    """The casting files that are not part of a kept item."""
    keep = kept()
    return [n for n in names if 'cast:' + cast_item(n) not in keep]


def label_cast(names, label):
    labels = _read(LABEL_FILE, {})
    for n in names:
        labels[cast_item(n)] = label
    _write(LABEL_FILE, labels)


def _size(path):
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    total = 0
    for here, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(here, f))
            except OSError:
                pass
    return total


def _date(path):
    try:
        return time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(path)))
    except OSError:
        return ''


def _list(folder):
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _item(iid, name, paths, detail='', keepable=False, warn='', removable=True):
    return {'id': iid, 'name': name, 'detail': detail, 'size': sum(_size(p) for p in paths), 'date': _date(paths[0]),
            'keepable': keepable, 'keep': keepable and iid in kept(), 'warn': warn, 'removable': removable, '_paths': paths}


class SavedDataMixin:
    def _saved_sections(self):
        out = []

        def section(title, note, folder, items):
            if items:
                out.append({'title': title, 'note': note, 'folder': folder, 'items': items, 'size': sum(i['size'] for i in items)})

        # standard-disc track copies
        here = {(t['title'], t['seconds']) for t in (getattr(self, '_tracks', None) or [])}
        items = []
        for c in self._copy_index():
            p = os.path.join(COPIES_DIR, c['id'] + '.flac')
            if os.path.isfile(p):
                on = any(t == c['title'] and abs(s - c['seconds']) <= 1 for t, s in here)
                items.append(_item('copy:' + c['id'], c['title'] or '(no title)', [p], '%d:%02d' % divmod(int(c['seconds']), 60) +
                                   (' · on the disc in the recorder now' if on else ''), keepable=True))
        section('Copies of standard-disc tracks', 'Kept so those tracks can be played, identified, split and combined without reading them back.', COPIES_DIR, items)

        # what was read or made for casting, one section for each disc
        index = _read(os.path.join(CAST_DIR, 'index.json'), {})
        disc_of = {cast_item(n): key for key, names in index.items() for n in names}
        labels = _read(LABEL_FILE, {})
        for t in (getattr(self, '_tracks', None) or []):                       # files made before names were noted: the loaded disc's can still be told apart
            if t.get('spatial'):
                try:
                    name, text = os.path.basename(self._sp_pull_path(t)), ' - '.join(x for x in (t.get('artist'), t.get('title')) if x)
                except Exception:
                    continue
                if name not in labels and os.path.isfile(os.path.join(CAST_DIR, name)):
                    labels[name] = text
                    label_cast([name], text)             # remembered for when another disc is loaded
        groups = {}
        for f in _list(CAST_DIR):
            p = os.path.join(CAST_DIR, f)
            if f != 'index.json' and os.path.isfile(p):
                groups.setdefault(cast_item(f), []).append(p)
        discs = {}
        for name, paths in groups.items():
            album = name.startswith('album-')
            discs.setdefault(disc_of.get(name, ''), []).append(
                _item('cast:' + name, labels.get(name) or ('Album video' if album else 'Spatial track (' + name.split('-')[-1][:8] + ')'), paths,
                      'album video for a TV' if album else 'spatial audio read from the disc', keepable=True))
        catalogue = self._catalogue_read()
        for key, its in sorted(discs.items()):
            title = (catalogue.get(key) or {}).get('title') or ('Unknown disc' if not key else 'Disc ' + key[-8:])
            section('Casting: ' + title, 'Read or made for casting, so the next play starts quickly. Made again if removed.', CAST_DIR,
                    sorted(its, key=lambda i: i['date']))

        # audio taken out of video files
        items = []
        for d in _list(MKV_WORK):
            p = os.path.join(MKV_WORK, d)
            files = [f for _h, _d, fs in os.walk(p) for f in fs]
            if files:
                first = os.path.splitext(sorted(files)[0])[0]
                items.append(_item('video:' + d, first + (' and %d more' % (len(files) - 1) if len(files) > 1 else ''), [p], '%d audio files' % len(files), keepable=True))
        section('Audio taken out of video files', 'Temporary files. Unless kept, they are cleared at the next extraction (Windows or a restart may clear them too).', MKV_WORK, items)

        # working copies: some can be the only copy there is
        only = 'This can be the only copy of these tracks. Remove it only if you are sure you no longer need it.'
        for tag, folder, name, note in (('clone', CLONE_DIR, 'Copy of a disc being cloned', 'Needed to finish a clone that has not been written yet.'),
                                        ('convert', CONVERT_DIR, 'Copy of a disc being converted to Hi-MD', only),
                                        ('lpsp', LPSP_DIR, 'LP tracks waiting to be written as SP', only),
                                        ('split', SPLIT_DIR, 'Split tracks waiting to be written', only),
                                        ('rescue', RESCUE_DIR, 'Rescued parts of a split that failed', only)):
            if _size(folder):
                section(name, note, folder, [_item(tag + ':', name, [folder], warn=note if note == only else '')])

        section('Left over from adding spatial tracks', 'Working files that stayed behind. Safe to remove when nothing is being added.', SPATIAL_DIR,
                [_item('spatial:' + d, 'Working folder ' + d, [os.path.join(SPATIAL_DIR, d)]) for d in _list(SPATIAL_DIR)
                 if d not in {os.path.basename(s['folder']) for s in getattr(self, '_sp_staged', {}).values()} and _size(os.path.join(SPATIAL_DIR, d))])

        for tag, folder, name, note in (('whisper', ASR_DIR, 'Speech recogniser for timed lyrics', 'Downloaded again if you use it.'),
                                        ('update', UPDATE_DIR, 'Downloaded program updates', 'Not needed once the update is installed.')):
            if _size(folder):
                section(name, note, folder, [_item(tag + ':', name, [folder])])

        if _size(BACKUP_DIR):
            section('Safety backups of disc indexes', 'Made before the program changes a disc, and used by Undo. Not removed from here.', BACKUP_DIR,
                    [_item('backup:', 'Backups', [BACKUP_DIR], removable=False)])
        return out

    def saved_list(self):
        sections = self._saved_sections()
        for s in sections:
            for i in s['items']:
                del i['_paths']
        return {'sections': sections, 'bytes': sum(s['size'] for s in sections)}

    def saved_keep(self, iid, on):
        keep = kept()
        (keep.add if on else keep.discard)(str(iid))
        _write(KEEP_FILE, sorted(keep))
        return self.saved_list()

    def saved_remove(self, ids):
        """Removes the chosen items. Only items that are in the list now, removable and not kept can go."""
        want = {str(i) for i in (ids or [])}
        copies, failed = [], 0
        for s in self._saved_sections():
            for i in s['items']:
                if i['id'] not in want or not i['removable'] or i['keep']:
                    continue
                if i['id'].startswith('copy:'):
                    copies.append(i['id'][5:])
                    continue
                for p in i['_paths']:
                    try:
                        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
                    except OSError:
                        failed += 1                          # in use (being played or written)
        if copies:
            self.copies_remove(copies)
        r = self.saved_list()
        r['failed'] = failed
        return r

    def saved_open(self, folder):
        """Shows one of the listed folders in Explorer / Finder."""
        if any(s['folder'] == folder for s in self._saved_sections()):
            self.open_folder(folder)
        return {'ok': True}
