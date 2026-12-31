"""Spatial (multichannel) audio on Hi-MD discs: preparing the files while tracks are added, writing them to the disc and linking them to their
tracks afterwards, showing them, playing them (rendered for headphones) and removing them. SpatialMixin is mixed into himd_app.Api.

On the disc each spatial track is an ordinary stereo track (the recorder plays it) plus a hidden root file SPnnnnnn.HMS (see spatial.py). A small
index file SPATIAL.JSN in the root folder says which file belongs to which track: the track's own key (the random 8 bytes in its index entry)
plus the title and length as a second check. Standard discs have no file system, so they cannot hold these files."""
import json
import base64
import os
import re
import shutil
import threading
import time
import uuid

import spatial
from mdm_paths import BACKUP_DIR, PLAY_DIR, SPATIAL_DIR

INDEX_NAME = 'SPATIAL.JSN'
NAME_RE = re.compile(r'^SP[0-9A-Z]{1,6}\.HMS$')


class _Gate:
    """What the surround work asks "stop now?". While the user has paused, the question is simply not answered, so the work waits at its next safe point."""
    def __init__(self, cancel, pause, tell):
        self.cancel, self.pause, self.tell = cancel, pause, tell

    def is_set(self):
        told = False
        while self.pause.is_set() and not self.cancel.is_set():
            if not told:
                told = True
                self.tell(phase='prepare', step='paused')
            time.sleep(0.2)
        return self.cancel.is_set()


class SpatialMixin:
    _sp_staged = None                    # token -> {'folder', 'items': [{'hms', 'seconds', 'title', 'bytes'}]}
    _sp_entries = ()                     # the index of the disc now showing: dicts {key, title, seconds, file, codec, channels, layout, quality, bytes}
    _sp_sizes = None                     # root file name -> size, for every spatial file on the disc now showing
    _sp_cancel = None
    _sp_wait = None                      # set while the user has paused the making of the spatial files
    _sp_cache = None                     # (disc key, file, size) -> rendered WAV path
    _sp_disc_job = None                  # Add spatial audio to this disc: {'folder', 'parts': [files made, waiting to be stored], 'bytes'}

    def _sp_state(self):
        if self._sp_staged is None:
            self._sp_staged, self._sp_cancel, self._sp_cache, self._sp_sizes = {}, threading.Event(), {}, {}
            self._sp_wait = threading.Event()

    def _sp_say(self, **msg):
        if getattr(self, '_window', None):
            try:
                self._window.evaluate_js('window.onSpatialProgress && window.onSpatialProgress(%s)' % json.dumps(msg))
            except Exception:
                pass

    # -- looking at the source files ---------------------------------------------------------------
    def spatial_probe(self, paths):
        """Read-only: which of these files are multichannel (6 or more channels), with the layout guessed and the size of the spatial copy for each setting."""
        self._sp_state()
        out = []
        for p in paths:
            info = spatial.probe(p)
            if 'error' not in info and info.get('spatial'):
                s, n = info['seconds'], info['channels']
                info['est'] = {'lossless': spatial.estimate_bytes(s, n, 'lossless'), 'low': spatial.estimate_bytes(s, n, 'opus', 'low'),
                               'medium': spatial.estimate_bytes(s, n, 'opus', 'medium'), 'high': spatial.estimate_bytes(s, n, 'opus', 'high')}
            elif 'error' not in info and info.get('channels') == 2:
                s = info['seconds']                                     # a stereo file: can be given a pseudo 5.1 / 7.1 version
                info['upmix'] = {m: {'lossless': spatial.estimate_bytes(s, n, 'lossless'), 'low': spatial.estimate_bytes(s, n, 'opus', 'low'),
                                     'medium': spatial.estimate_bytes(s, n, 'opus', 'medium'), 'high': spatial.estimate_bytes(s, n, 'opus', 'high')}
                                 for m, n in spatial.UPMIX_MODES.items()}
            info['path'] = p
            out.append(info)
        return {'files': out}

    def spatial_rates(self):
        """The size of 600 seconds of pseudo surround for each mode and setting, for a window that knows only track lengths (Rip a CD)."""
        return {'rates': {m: {'lossless': spatial.estimate_bytes(600, n, 'lossless'), 'low': spatial.estimate_bytes(600, n, 'opus', 'low'),
                              'medium': spatial.estimate_bytes(600, n, 'opus', 'medium'), 'high': spatial.estimate_bytes(600, n, 'opus', 'high')}
                          for m, n in spatial.UPMIX_MODES.items()}}

    # -- making the files, before the tracks are written -------------------------------------------
    def spatial_prepare(self, items, codec, quality):
        """items: [{path, layout, title}] in upload order. Writes, for each, the stereo version (a WAV the normal upload takes in place of the original)
        and the spatial file, into a working folder. Returns {token, files: [{path (the stereo WAV), seconds, bytes}]}. Nothing touches the disc."""
        self._sp_state()
        self._sp_cancel.clear()
        self._sp_wait.clear()
        gate = _Gate(self._sp_cancel, self._sp_wait, self._sp_say)
        token = uuid.uuid4().hex[:12]
        folder = os.path.join(SPATIAL_DIR, token)
        os.makedirs(folder, exist_ok=True)
        done = []
        try:
            for i, it in enumerate(items):
                if gate.is_set():
                    raise spatial.SpatialError('Cancelled.')
                down, hms = os.path.join(folder, '%02d-stereo.wav' % i), os.path.join(folder, '%02d.hms' % i)
                info = spatial.probe(it['path'])
                if 'error' in info:
                    raise spatial.SpatialError(info['error'])
                fake = it.get('upmix') if it.get('upmix') in spatial.UPMIX_MODES and info.get('channels') == 2 else ''
                src, layout, upinfo = it['path'], it.get('layout') or info['layout'], None
                premade = it.get('premade') or ''                             # a surround file already made for this stereo track (Rip LP)
                if premade:
                    made = spatial.probe(premade)
                    if 'error' in made or not made.get('spatial'):
                        raise spatial.SpatialError(made.get('error') or 'The surround file of this track has no surround channels.')
                self._sp_say(phase='prepare', file=i, count=len(items), name=os.path.basename(it['path']), step='stereo', build=fake)
                if premade:                                               # the recorder gets the stereo track, the disc keeps the ready-made surround
                    spatial.stereo_copy(it['path'], down)
                    src, layout = premade, it.get('layout') or made['layout']
                elif fake:                                                  # pseudo surround: the recorder keeps the original stereo, the spatial copy is the upmix
                    spatial.stereo_copy(it['path'], down)
                    src, layout = os.path.join(folder, '%02d-up.wav' % i), fake
                    self._sp_say(phase='prepare', file=i, count=len(items), name=os.path.basename(it['path']), step='spatial')
                    if it.get('method') == 'smart':                         # separate the track and place the parts (a few minutes; smart_worker.py)
                        nm = os.path.basename(it['path'])
                        self._smart_run(it['path'], src, fake, lambda st, fr: (self._sp_say(phase='prepare', file=i, count=len(items), name=nm, step='smart', detail=st, frac=fr), gate.is_set()), gate)
                        upinfo = {'smart': True, 'rear_db': 0.0, 'gap_db': 0.0}
                        self._sp_log('smart %s: %s' % (fake, nm))
                    else:
                        upinfo = spatial.upmix(it['path'], src, fake, it.get('rear_db', 'auto'))
                    if not upinfo.get('smart'):
                        self._sp_log('pseudo %s: %s -> rear channels %+.1f dB%s' % (fake, os.path.basename(it['path']), upinfo['rear_db'],
                                 '' if upinfo.get('gap_db') is None else ' (they came out %.1f dB below the front pair)' % upinfo['gap_db']))
                else:
                    spatial.downmix(it['path'], down, layout)
                if gate.is_set():
                    raise spatial.SpatialError('Cancelled.')
                self._sp_say(phase='prepare', file=i, count=len(items), name=os.path.basename(it['path']), step='spatial')
                try:
                    r = spatial.encode(src, hms, codec, quality, layout, it.get('title') or '', cancel=gate)
                finally:
                    if fake:
                        self._rm(src)                                       # the multichannel WAV is not kept
                done.append({'path': down, 'hms': hms, 'seconds': r['seconds'], 'bytes': r['bytes'], 'layout': layout, 'channels': r['channels'],
                             'title': it.get('title') or '', 'codec': codec, 'quality': quality, 'upmix': upinfo})
        except Exception as exc:
            self._sp_log('ERROR preparing the spatial audio: %s: %s' % (type(exc).__name__, exc))
            shutil.rmtree(folder, ignore_errors=True)
            return {'error': str(exc) if isinstance(exc, spatial.SpatialError) else 'Could not prepare the spatial audio: %s' % exc}
        self._sp_staged[token] = {'folder': folder, 'items': done}
        return {'token': token, 'files': [{'path': d['path'], 'seconds': d['seconds'], 'bytes': d['bytes'], 'upmix': d.get('upmix')} for d in done]}

    def _sp_log(self, text):
        try:
            self.log(text)
        except Exception:
            pass

    def spatial_cancel(self):
        self._sp_state()
        self._sp_cancel.set()
        self._sp_wait.clear()
        return {'ok': True}

    def spatial_pause(self, on):
        """Pause (or carry on with) the making of the spatial files. Nothing is being written to the disc at that stage."""
        self._sp_state()
        (self._sp_wait.set if on else self._sp_wait.clear)()
        self._sp_log('spatial preparation %s' % ('paused' if on else 'carried on'))
        return {'ok': True}

    def spatial_discard(self, token):
        self._sp_state()
        st = self._sp_staged.pop(token, None)
        if st:
            shutil.rmtree(st['folder'], ignore_errors=True)
        return {'ok': True}

    # -- writing them to the disc, after the tracks are there -------------------------------------
    @staticmethod
    def _sp_next_name(taken):
        taken = {n.upper() for n in taken}
        for n in range(1, 999999):
            name = 'SP%06d.HMS' % n
            if name not in taken:
                return name
        raise spatial.SpatialError('No free file name for the spatial audio.')

    def _sp_put(self, name, path, label='', n=0, count=1, tell=None, may_skip=False):
        """WRITES A FILE TO THE DISC (the helper checks the volume before and after). Retries a few times: a recorder can stay busy after a write.
        A big file reports its progress (writing, then reading back to check): to the Add window as phase 'store', or through `tell` (Clone / Split) as 'writing'."""
        size = os.path.getsize(path)
        verify = not (may_skip and self._app_setting('skipWriteCheck'))        # Settings: skip reading the file back (the volume itself is still checked)

        def progress(m):
            if m.get('event') != 'progress':
                return
            write = m.get('phase') == 'write'
            if tell:
                tell(phase='writing', n=n, count=count, name=label + (' (spatial audio)' if write else ' (spatial audio, checking)'), done=m.get('done', 0), total=m.get('total', size))
            else:
                self._sp_say(phase='store', step='write' if write else 'verify', n=n, count=count, name=label, done=m.get('done', 0), total=m.get('total', size))
        res = {'error': 'not tried'}
        for _ in range(3):
            with self._lock:
                res = self._run_helper('spatial_put', {'name': name, 'file': path, 'backupDir': os.path.join(BACKUP_DIR, 'spatial_latest'), 'verify': verify}, progress)
            if 'error' not in res:
                return res
            time.sleep(2.5)
        return res

    def _sp_keep(self, tracks):
        """The index lines to carry over when it is rewritten: those a track is using (tracks as just loaded), and those of a track with its own key."""
        used = {(t.get('spatial') or {}).get('file') for t in tracks}
        keys = {t['key'] for t in tracks if str(t['key']).strip('0')}
        return [dict(e) for e in self._sp_entries if str(e.get('file', '')).upper() in used or e.get('key') in keys]

    def _sp_write_index(self, entries):
        folder = os.path.join(SPATIAL_DIR, 'index-' + uuid.uuid4().hex[:6])
        os.makedirs(folder, exist_ok=True)
        try:
            tmp = os.path.join(folder, INDEX_NAME)
            with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
                json.dump({'app': 'MiniDiscManager', 'version': 1, 'tracks': list(entries)}, f, ensure_ascii=False)
            return self._sp_put(INDEX_NAME, tmp)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def spatial_commit(self, token, index, total=None, positions=None):
        """WRITES FILES TO THE DISC. The tracks of the upload are now on the disc (the last `total` ones in the list): stores each spatial file and links it to
        its track in SPATIAL.JSN. `positions`: for each spatial file, which of the `total` new tracks it belongs to (0-based; default: the last ones, in order).
        Returns {ok, stored} or an error (the stereo tracks stay on the disc either way)."""
        self._sp_state()
        st = self._sp_staged.get(token)
        if not st:
            return {'error': 'The spatial files for this upload are no longer available.'}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc to link the spatial files.'}
        tracks = res['disc']['tracks']
        items = st['items']
        total = int(total or len(items))
        positions = [int(x) for x in positions] if positions else list(range(total - len(items), total))
        if len(positions) != len(items) or len(tracks) < total or any(not 0 <= x < total for x in positions):
            return {'error': 'The disc has fewer tracks than were just added.'}
        added = tracks[-total:]
        new = [added[x] for x in positions]
        for t, it in zip(new, items):
            if abs(t['seconds'] - it['seconds']) > 4:
                return {'error': 'The new tracks on the disc do not match the files that were added (lengths differ), so no spatial files were stored.'}
        entries = self._sp_keep(tracks)
        names = set(self._sp_sizes or {})
        stored = 0
        for k, (t, it) in enumerate(zip(new, items)):
            name = self._sp_next_name(names)
            self._sp_say(phase='store', step='write', n=k, count=len(items), name=t['title'], done=0, total=it['bytes'])
            r = self._sp_put(name, it['hms'], t['title'], k, len(items), may_skip=True)
            if 'error' in r:
                return {'error': 'The tracks were added, but a spatial file could not be stored: %s' % r['error'], 'stored': stored}
            names.add(name)
            entries.append({'key': t['key'], 'title': t['title'], 'seconds': t['seconds'], 'file': name, 'codec': it['codec'], 'channels': it['channels'],
                            'layout': it['layout'], 'quality': it['quality'], 'bytes': it['bytes']})
            r = self._sp_write_index(entries)
            if 'error' in r:
                return {'error': 'A spatial file was stored but its index could not be written: %s' % r['error'], 'stored': stored}
            stored += 1
        self.spatial_discard(token)
        return {'ok': True, 'stored': stored}

    def _sp_attach(self, index, parts, tell=None, may_skip=False):
        """WRITES FILES TO THE DISC. Stores ready-made spatial files and links each to a track that is now on the disc (used by Clone and Split).
        parts: [{'number': the track's number on the disc now, 'hms': path, 'seconds', 'codec', 'channels', 'layout', 'quality', 'bytes'}].
        Reads the disc again first and checks each file arrived with the right size. Returns {'ok', 'stored'} or {'error', 'stored'}."""
        self._sp_state()
        parts = [p for p in parts if p]
        if not parts:
            return {'ok': True, 'stored': 0}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc to link the spatial files.', 'stored': 0}
        tracks = res['disc']['tracks']
        by_number = {t['number']: t for t in tracks}
        entries = self._sp_keep(tracks)
        names, stored, sizes = set(self._sp_sizes or {}), 0, {}
        for k, p in enumerate(parts):
            t = by_number.get(int(p['number']))
            if t is None:
                return {'error': 'Track %s is not on the disc, so its spatial file was not stored.' % p['number'], 'stored': stored}
            name = self._sp_next_name(names)
            r = self._sp_put(name, p['hms'], t['title'], k, len(parts), tell, may_skip=may_skip)
            if 'error' in r:
                return {'error': 'A spatial file could not be stored: %s' % r['error'], 'stored': stored}
            names.add(name)
            sizes[t['number']] = os.path.getsize(p['hms'])
            entries.append({'key': t['key'], 'number': t['number'], 'title': t['title'], 'seconds': t['seconds'], 'file': name, 'codec': p.get('codec', ''), 'channels': p.get('channels', 0),
                            'layout': p.get('layout', ''), 'quality': p.get('quality', ''), 'bytes': sizes[t['number']]})
            r = self._sp_write_index(entries)
            if 'error' in r:
                return {'error': 'A spatial file was stored but its index could not be written: %s' % r['error'], 'stored': stored}
            stored += 1
        res = self.load(index)                                     # check: every file is there, linked to its track, and the size is the one that was sent
        if 'error' in res or not res.get('disc'):
            return {'error': 'The spatial files were stored but the disc could not be read back to check them.', 'stored': stored}
        back = {t['number']: t for t in res['disc']['tracks']}
        bad = [n for n, size in sizes.items() if not (back.get(n) or {}).get('spatial') or back[n]['spatial']['bytes'] != size]
        if bad:
            return {'error': 'The spatial file of track %s is not on the disc as it was sent.' % ', '.join(map(str, bad)), 'stored': stored}
        return {'ok': True, 'stored': stored}

    def _sp_cut_for_split(self, track, spans, folder, titles, tell=None):
        """Pulls the track's spatial file off the disc and cuts it into one file per kept part. spans: [(start, duration or None)], titles: one per part.
        Reads the disc only. Returns the parts [{'hms', 'seconds', 'codec', 'channels', 'layout', 'quality', 'bytes'}] (same order) or raises SpatialError."""
        if tell:
            tell(phase='spatialread', n=0, count=1, name=track.get('title') or '', done=0, total=0)
        pulled, err = self._spatial_pull(track)
        if err:
            raise spatial.SpatialError(err)
        parts = []
        for i, ((start, dur), title) in enumerate(zip(spans, titles)):
            self._sp_say(phase='prepare', file=i, count=len(spans), name=title, step='spatial')
            if tell:
                tell(phase='spatialcut', n=i, count=len(spans), name=title, done=0, total=0)
            out = os.path.join(folder, 'sp-part%02d.hms' % (i + 1))
            r = spatial.cut(pulled, out, start, dur, title)
            parts.append(dict(r, hms=out))
        return parts

    # -- reading them when a disc is loaded --------------------------------------------------------
    def _spatial_on_load(self, fs, tracks):
        """Marks every track that has a spatial version. Returns (bytes used by spatial files, number of orphan files with no track)."""
        self._sp_state()
        for t in tracks:
            t['spatial'] = None
        sizes, entries = {}, []
        try:
            for e in fs.listdir('/'):
                if e['dir']:
                    continue
                short = e['short'].upper()
                if NAME_RE.match(short) or short == INDEX_NAME:
                    sizes[short] = e['size']
            if INDEX_NAME in sizes and 0 < sizes[INDEX_NAME] <= 2000000:
                data = json.loads(bytes(fs.read_file('/' + INDEX_NAME)).decode('utf-8-sig'))
                entries = [x for x in data.get('tracks', []) if isinstance(x, dict) and NAME_RE.match(str(x.get('file', '')).upper()) and str(x['file']).upper() in sizes]
        except Exception:
            entries = []
        self._sp_sizes, self._sp_entries = sizes, entries
        used, linked = sum(sizes.values()), set()
        # A track's own key identifies it, except that MP3 tracks all carry the same blank one: those are matched by title and length, and a renamed one
        # by length alone when only one track and one file of that length are left over.
        def own(x):
            return bool(str(x.get('key') or '').strip('0'))
        def near(t, e):
            return abs(t['seconds'] - int(e.get('seconds') or -99)) <= 1
        def link(t, e):
            t['spatial'] = {'file': e['file'].upper(), 'codec': e.get('codec', ''), 'channels': e.get('channels', 0), 'layout': e.get('layout', ''), 'quality': e.get('quality', ''), 'bytes': sizes[e['file'].upper()]}
            linked.add(e['file'].upper())
        def waiting():
            return [e for e in entries if e['file'].upper() not in linked]
        for test in (lambda t, e: own(t) and t['key'] == e.get('key'),
                     lambda t, e: t['title'] == e.get('title') and near(t, e)):
            for e in waiting():
                fits = [t for t in tracks if not t['spatial'] and test(t, e)]
                t = next((t for t in fits if t.get('number') == e.get('number')), fits[0] if fits else None)
                if t is not None:
                    link(t, e)
        for e in waiting():
            same = [t for t in tracks if not t['spatial'] and not own(t) and near(t, e)]
            if not own(e) and len(same) == 1 and sum(1 for x in waiting() if not own(x) and near(same[0], x)) == 1:
                link(same[0], e)
        orphans = [n for n in sizes if n != INDEX_NAME and n not in linked]
        return used, len(orphans)

    # -- spatial versions for tracks already on the disc, made from the disc's own audio ------------
    @staticmethod
    def _sp_disc_source(t):
        """Good enough to make surround from: PCM, ATRAC3plus from Hi-SP (256 kbps) up, and MP3."""
        return t.get('codec') in ('PCM', 'MP3') or (t.get('codec') == 'A3+' and (t.get('kbps') or 0) >= 256)

    def disc_spatial_list(self, index):
        """Read-only: the tracks of the Hi-MD disc that could be given a spatial version, the room on the disc and on this PC."""
        self._sp_state()
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial files.'}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.'}
        tracks = res['disc']['tracks']
        fit = [{'number': t['number'], 'key': t['key'], 'title': t['title'], 'seconds': t['seconds'], 'codec': t['codec'], 'kbps': t.get('kbps')}
               for t in tracks if not t['spatial'] and self._sp_disc_source(t)]
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        return {'tracks': fit, 'have': sum(1 for t in tracks if t['spatial']), 'low': sum(1 for t in tracks if not t['spatial'] and not self._sp_disc_source(t)),
                'free': self._disc_free, 'pcFree': shutil.disk_usage(SPATIAL_DIR).free, 'rates': self.spatial_rates()['rates']}

    def disc_spatial_begin(self):
        self._sp_state()
        self._sp_cancel.clear()
        self._sp_wait.clear()
        self.disc_spatial_discard()
        folder = os.path.join(SPATIAL_DIR, 'discjob-' + uuid.uuid4().hex[:8])
        os.makedirs(folder, exist_ok=True)
        self._sp_disc_job = {'folder': folder, 'parts': [], 'bytes': 0}
        return {'ok': True}

    def disc_spatial_discard(self):
        """Throws away the surround files made so far for the disc (nothing has been written to the disc by then)."""
        job, self._sp_disc_job = self._sp_disc_job, None
        if job:
            shutil.rmtree(job['folder'], ignore_errors=True)
        return {'ok': True}

    def disc_spatial_make(self, index, number, key, mode, codec, quality, method, k=0, count=1):
        """Reads the track from the disc to a working folder on this PC and makes its surround version there. WRITES NOTHING TO THE DISC: the finished
        file waits in the job's folder until disc_spatial_store puts them all on the disc (the same order as an Add: make them all, then store). Returns {ok, bytes},
        {cancelled}, {full} or {error}."""
        self._sp_state()
        job = self._sp_disc_job
        if not job:
            return {'error': 'The job was not started.'}
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial files.'}
        if mode not in spatial.UPMIX_MODES:
            return {'error': 'Choose 5.1 or 7.1.'}
        codec = codec if codec in ('opus', 'lossless') else 'opus'
        quality = quality if quality in ('low', 'medium', 'high') else 'medium'
        track = next((t for t in (self._tracks or []) if t['number'] == int(number) and t['key'] == key), None)
        if not track or track.get('spatial') or not self._sp_disc_source(track):
            return {'error': 'The disc has changed since the list was shown. Nothing was written.'}
        folder = os.path.join(job['folder'], 'work-%02d' % k)
        os.makedirs(folder, exist_ok=True)
        gate = _Gate(self._sp_cancel, self._sp_wait, self._sp_say)
        name = track['title']

        def reading(m):
            if self._sp_cancel.is_set():                             # ask the helper to stop between two blocks
                try:
                    self._proc.stdin.write('stop\n')
                    self._proc.stdin.flush()
                except (OSError, ValueError, AttributeError):
                    pass
            if m.get('event') == 'progress':
                self._sp_say(phase='read', file=k, count=count, name=name, done=m.get('done', 0), total=m.get('total', 0))
        try:
            if gate.is_set():
                return {'cancelled': True}
            src = os.path.join(folder, 'source.mp3' if track['codec'] == 'MP3' else 'source.wav')
            self._sp_say(phase='read', file=k, count=count, name=name, done=0, total=0)
            with self._lock:
                res = self._run_helper('dump', {'index': int(number) - 1, 'out': src, 'exact': True}, reading)
            if gate.is_set():
                return {'cancelled': True}
            if 'error' in res:
                return {'error': 'The track could not be read from the disc: %s' % res['error']}
            info = spatial.probe(src)
            if 'error' in info or info.get('channels') != 2:
                return {'error': info.get('error') or 'This is not a stereo track, so no surround version can be made.'}
            up, hms = os.path.join(folder, 'up.wav'), os.path.join(folder, 'new.hms')
            self._sp_say(phase='prepare', file=k, count=count, step='stereo', name=name, build=mode)
            if method == 'smart':
                self._smart_run(src, up, mode, lambda st, fr: (self._sp_say(phase='prepare', file=k, count=count, step='smart', detail=st, frac=fr, name=name), gate.is_set()), gate)
            else:
                spatial.upmix(src, up, mode, 'auto')
            if gate.is_set():
                return {'cancelled': True}
            self._sp_say(phase='prepare', file=k, count=count, step='spatial', name=name)
            r = spatial.encode(up, hms, codec, quality, mode, name, cancel=gate)
            if gate.is_set():
                return {'cancelled': True}
            need = job['bytes'] + r['bytes'] + 4 * 32768              # this file, the ones already made, and a little for the index
            if self._disc_free is not None and need > self._disc_free:
                return {'full': True, 'error': 'There is not enough room left on the disc for the next spatial file.'}
            kept = os.path.join(job['folder'], '%02d.hms' % k)
            shutil.move(hms, kept)
            job['bytes'] += r['bytes']
            job['parts'].append({'number': int(number), 'hms': kept, 'codec': codec, 'channels': r['channels'], 'layout': mode,
                                 'quality': quality if codec == 'opus' else ''})
            return {'ok': True, 'bytes': r['bytes']}
        except Exception as exc:
            if gate.is_set():
                return {'cancelled': True}
            self._sp_log('ERROR spatial from the disc: %s: %s' % (type(exc).__name__, exc))
            return {'error': str(exc) if isinstance(exc, spatial.SpatialError) else 'The spatial version could not be made: %s' % exc}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def disc_spatial_store(self, index):
        """WRITES TO THE DISC: every surround file made by disc_spatial_make, each linked to its track, then the disc is read again and checked.
        Returns {ok, stored} or {error, stored}. The job's folder is removed either way."""
        self._sp_state()
        job = self._sp_disc_job
        if not job:
            return {'error': 'There is nothing to store.', 'stored': 0}
        try:
            r = self._sp_attach(index, list(job['parts']), may_skip=True)
            self._sp_log('spatial from the disc: stored %s of %d files' % (r.get('stored', 0), len(job['parts'])))
            return r
        finally:
            self.disc_spatial_discard()

    # -- playing ----------------------------------------------------------------------------------
    _sp_spk_tls = threading.local()          # set only while the page asks for surround speakers; casting and the visualizer keep the headphone mix
    _sp_spk_made = {}                        # cache key -> channels of a multichannel file already made

    def play_spatial_speakers(self, index, number, channels):
        """Like play_spatial, but for surround speakers on this computer (an amp on HDMI): `channels` is how many the sound output takes (6 or 8)."""
        self._sp_spk_tls.n = 8 if int(channels) >= 8 else 6
        try:
            return self.play_spatial(index, number)
        finally:
            self._sp_spk_tls.n = 0

    def play_spatial(self, index, number, on_pulled=None):
        """Reads a track's spatial file from the disc, renders it for headphones and returns a URL like play_prepare does (or an error, in which case the page
        plays the stereo track instead). Reads only.
        on_pulled: called (no arguments) as soon as the file has been read from the disc and before the headphone picture is rendered, so a caller can start
        its own work on the file at the same time (the TV's surround files)."""
        self._sp_state()
        self._play_seq += 1
        mine = self._play_seq
        with self._play_mutex:
            if mine != self._play_seq:
                return {'superseded': True}
            try:
                return self._play_spatial_locked(index, int(number), mine, on_pulled)
            except spatial.SpatialError as exc:
                return {'error': str(exc)}
            except OSError as exc:
                return {'error': 'Could not play the spatial version: %s' % exc}

    def _play_spatial_locked(self, index, number, mine, on_pulled=None):
        track = next((t for t in self._tracks if t['number'] == number), None)
        if not track or not track.get('spatial'):
            return {'error': 'This track has no spatial version.'}
        sp = track['spatial']
        pf = self._sp_pf
        if pf is not None and pf['file'] == sp['file']:        # this very track is being read ahead right now: wait for it instead of starting again
            pf['ev'].wait(300)
        if self._active is not None:
            self._active['announced'] = False
        self._cancel_extract()
        key, name, path = self._sp_render_target(track)
        speakers = getattr(self._sp_spk_tls, 'n', 0)
        if speakers:
            key += '|spk%d' % speakers
            name = name[:-4] + '-spk%d.wav' % speakers
            path = os.path.join(self._play_dir, name)
        os.makedirs(self._play_dir, exist_ok=True)
        self._ensure_server()
        if not (os.path.exists(path) and self._sp_cache.get(key) == path):
            self._play_mutex.release()                             # a newer request may replace this one while the file is read
            try:
                pulled, err = self._spatial_pull(track)
            finally:
                self._play_mutex.acquire()
            if mine != self._play_seq:
                return {'superseded': True}
            if err:
                return {'error': err}
            if on_pulled:
                try:
                    on_pulled()
                except Exception as exc:
                    self.log('spatial: early start failed: %s' % exc)
            try:
                self._sp_say(phase='render', name=track['title'], done=0, total=track['seconds'])
                tmp = path + '.part'
                if speakers:
                    made = spatial.render_speakers(pulled, tmp, speakers)
                    self._sp_spk_made[key] = made['channels']
                    self.log('spatial: %s made for the speakers on this computer (%d channels offered)' % (made['mode'], speakers))
                else:
                    spatial.render_binaural(pulled, tmp, progress=lambda s: self._sp_say(phase='render', name=track['title'], done=s, total=track['seconds']))
                os.replace(tmp, path)
            finally:
                self._rm(path + '.part')
            self._sp_cache[key] = path
        if mine != self._play_seq:
            return {'superseded': True}
        st = {'key': 'spatial-' + name, 'name': name, 'format': 'wav', 'path': path, 'total': os.path.getsize(path), 'mime': 'audio/wav', 'done': True,
              'failed': False, 'cancelled': False, 'announced': True, 'error': ''}
        self._streams[name] = st
        self._active = None
        reply = self._play_reply(st)
        if speakers:
            reply['channels'] = self._sp_spk_made.get(key, 6)
        return reply

    def set_channel_gains(self, gains):
        """The Channels window: {channel name: dB}. Changes the headphone mix and the sound sent to a Google TV from the next time a track is made (a track that plays
        now is restarted by the page). Returns {'changed': bool}."""
        try:
            changed = spatial.set_channel_gains(gains)
        except Exception as exc:
            return {'error': str(exc)}
        if changed:
            self.log('channels: gains now %s' % (spatial.CHANNEL_GAINS or 'all 0 dB'))
            try:
                if self._album:                                      # an album already made for the TV has the old balance in it: the next time a track is cast it is made again; the stream that plays now is left alone
                    self._album['stale'] = True
            except Exception:
                pass
        return {'changed': bool(changed)}

    def _sp_pull_path(self, track):
        """Where the track's spatial file is kept on this PC once it has been read from the disc (the file may not be there yet)."""
        sp = track['spatial']
        key = '%s|%s|%d' % (self._disc_key, sp['file'], sp['bytes'])
        return os.path.join(self._cast_dir(), 'spatial-%s.hms' % uuid.uuid5(uuid.NAMESPACE_URL, key).hex[:16])

    _sp_lv_cache = None
    _sp_lv_lock = None

    _sp_disp = None

    def _sp_display_pull(self, track):
        """The Surround channels display needs a track's spatial file, but a room or TV plays the stereo version, so nothing has read the spatial file. It is
        read only when the display asks for it (not for every spatial track that is cast): it waits until the track's own read from the disc is over, then
        copies the file (it gives way to anything else that needs the recorder). The copy lives only until the program closes."""
        path = self._sp_pull_path(track)
        if self._sp_disp == path:
            return                                                       # already on its way
        self._sp_disp = path
        mine = getattr(self, '_cast_seq', 0)
        tr = dict(track)

        def work():
            try:
                deadline = time.time() + 1500
                while time.time() < deadline and mine == getattr(self, '_cast_seq', 0) and getattr(self, '_cast_last', None):
                    th = self._thread
                    if th is None or not th.is_alive():
                        _, err = self._spatial_pull(tr, raw=True)
                        if err != 'busy':
                            if err and err != 'stopped':
                                self.log('channel display: spatial file not read (%s)' % err)
                            return
                    time.sleep(2)
            except Exception as exc:
                self.log('channel display: spatial file not read (%s)' % exc)
            finally:
                if self._sp_disp == path:
                    self._sp_disp = None
        threading.Thread(target=work, daemon=True).start()

    def spatial_levels(self, number):
        """For the "Surround channels" display: how loud each channel of a track's spatial version is, 20 times a second. Reads nothing from the disc: it works on the
        copy that playing the track has already pulled (until then it answers {'pending': True} and the page asks again). Returns {names, hz, frames, data (base64)},
        {'none': True} for a track without a spatial version, or {'error'}."""
        self._sp_state()
        track = next((t for t in (self._tracks or []) if t['number'] == int(number)), None)
        if not track or not track.get('spatial'):
            return {'none': True}
        path = self._sp_pull_path(track)
        want = track['spatial']['bytes']                                  # 0: a standard disc whose data track has not been listed yet
        if not (os.path.exists(path) and (os.path.getsize(path) == want or (track['spatial'].get('netmd') and not want))):
            if getattr(self, '_cast_last', None):                         # playing to a room or TV: nothing has read the spatial file, so read it now that the display asks for it
                self._sp_display_pull(track)
            return {'pending': True}
        if self._sp_lv_lock is None:
            self._sp_lv_lock = threading.Lock()
            self._sp_lv_cache = {}
        with self._sp_lv_lock:
            hit = self._sp_lv_cache.get(path)
            if hit is None:
                try:
                    hit = spatial.levels(path)
                except (spatial.SpatialError, OSError) as exc:
                    return {'error': str(exc)}
                if len(self._sp_lv_cache) >= 4:
                    self._sp_lv_cache.pop(next(iter(self._sp_lv_cache)))
                self._sp_lv_cache[path] = hit
        return {'names': hit['names'], 'hz': hit['hz'], 'frames': hit['frames'], 'seconds': hit['seconds'], 'data': base64.b64encode(hit['data']).decode('ascii')}

    def _spatial_pull(self, track, raw=False):
        """_spatial_pull_inner, then the file is noted as one of this disc's saved copies (see cast_copies.py)."""
        path, err = self._spatial_pull_inner(track, raw)
        if path:
            self._cast_note(path, label=' - '.join(x for x in (track.get('artist'), track.get('title')) if x))
        return path, err

    def _spatial_pull_inner(self, track, raw=False):
        """Copies the track's spatial file from the disc into PLAY_DIR (kept for the next play of the same track). Returns (path, error text or '').
        raw: used by the read-ahead of the next track: takes the USB lock without the gate (so it does not cancel itself), gives up at once when the
        recorder is busy, and can be stopped between blocks by anything else that needs the recorder."""
        sp = track['spatial']
        path = self._sp_pull_path(track)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) == sp['bytes']:
            return path, ''
        part = path + '.part' + uuid.uuid4().hex[:6]         # its own temporary name: two reads of the same file at once (the album stream and a track change) must not rename or delete each other's copy
        if not raw:
            self._sp_say(phase='read', name=track['title'], done=0, total=sp['bytes'])
        progress = (lambda m: None) if raw else (lambda m: self._sp_say(phase='read', name=track['title'], done=m.get('done'), total=m.get('total')) if m.get('event') == 'progress' else None)
        if raw:
            if not self._lock.raw.acquire(False):
                return '', 'busy'
            try:
                res = self._run_helper('spatial_get', {'name': sp['file'], 'out': part}, progress)
            finally:
                self._lock.raw.release()
                self._drive_touched()
        else:
            with self._lock:
                res = self._run_helper('spatial_get', {'name': sp['file'], 'out': part}, progress)
        got = res.get('result') or {}
        if 'error' in res or not got.get('found') or got.get('stopped'):
            self._rm(part)
            if os.path.exists(path) and os.path.getsize(path) == sp['bytes']:        # another read of the same file finished meanwhile
                return path, ''
            return '', 'stopped' if got.get('stopped') else (res.get('error') or 'The spatial file is not on the disc any more.')
        ms = got.get('ms')
        if ms:
            self.log('spatial file read: %.1f MB; opening the disc %.1fs, listing files %.1fs, copying %.1fs (%.2f MB/s)' % (
                sp['bytes'] / 1e6, ms['open'] / 1000, ms['files'] / 1000, ms['read'] / 1000, sp['bytes'] / 1e6 / max(ms['read'] / 1000, 0.001)))
        try:
            os.replace(part, path)
        except OSError:
            self._rm(part)
            if not (os.path.exists(path) and os.path.getsize(path) == sp['bytes']):
                return '', 'The spatial file could not be saved on this PC.'
        return path, ''

    # -- reading the next track ahead while a 5.1 track plays on a TV ----------------------------------------------------
    _sp_pf = None                         # {'file', 'ev'} while a read-ahead (read + headphone picture + TV files) of one spatial track is running

    def _sp_render_target(self, track):
        """(cache key, file name, path) of the rendered headphone / visualizer picture of a track's spatial version."""
        sp = track['spatial']
        key = '%s|%s|%d%s' % (self._disc_key, sp['file'], sp['bytes'], spatial.gain_sig())          # the Channels window's settings are part of the picture
        name = 'spatial-%s.wav' % uuid.uuid5(uuid.NAMESPACE_URL, key).hex[:16]
        return key, name, os.path.join(self._play_dir, name)

    def _sp_prefetch_next(self, number, mine):
        """A 5.1 track has just started on a TV. If the next track also has a spatial version, its file is read from the disc and everything the TV needs
        is made while this one plays, so moving on takes seconds instead of a minute. Reads only; it gives way (stops between blocks) the moment anything
        else needs the recorder, exactly like the read-ahead of standard discs, and it does nothing when the recorder is busy."""
        try:
            self._sp_state()
            if getattr(self, '_loaded_netmd', False) or not self._app_setting('spatialTvSurround') or mine != self._cast_seq:
                return
            track = next((t for t in (self._tracks or []) if t['number'] == int(number) + 1), None)
            if not track or not track.get('spatial') or self._sp_pf is not None:
                return
            if self._thread is not None and self._thread.is_alive():
                return                                         # a playback read is still running
            st = {'name': 'sp-prefetch-%d' % track['number'], 'cancelled': False, 'announced': False, 'done': False, 'failed': False, 'ahead': True,
                  'number': track['number'], 'error': ''}
            t = threading.Thread(target=self._sp_prefetch_run, args=(dict(track), st, mine), daemon=True)
            with self._ra_lock:
                self._thread, self._active = t, st
            self._sp_pf = {'file': track['spatial']['file'], 'ev': threading.Event()}
            t.start()
        except Exception as exc:
            self.log('spatial read-ahead not started: %s' % exc)

    def _sp_prefetch_run(self, track, st, mine):
        pf = self._sp_pf
        t0 = time.time()
        try:
            self._sp_tl.for_cast = True
            try:
                pulled, err = self._spatial_pull(track, raw=True)
            finally:
                self._sp_tl.for_cast = False
            with self._ra_lock:                                # the disc part is over: nothing may wait for this thread any more
                if self._active is st:
                    self._active = None
                if self._thread is threading.current_thread():
                    self._thread = None
            st['done'] = True
            if err:
                self.log('spatial read-ahead of track %d: %s' % (track['number'], err))
                return
            if st['cancelled'] or mine != self._cast_seq:
                return
            key, name, wav = self._sp_render_target(track)     # the picture the window's visualizer uses
            if not (os.path.exists(wav) and self._sp_cache.get(key) == wav):
                tmp = wav + '.part'
                spatial.render_binaural(pulled, tmp)
                os.replace(tmp, wav)
                self._sp_cache[key] = wav
            if mine != self._cast_seq:
                return
            sound = self._surround_audio(track)                # the 5.1 sound, the still picture and the video that joins them
            pic = self._surround_splash(track)
            if sound and pic:
                self._surround_video(sound, pic)
            if sound:
                self._surround_lyric_video(sound, track)       # the lyric screen version (only made when the track has timed lyrics and the setting is on)
            self.log('spatial read-ahead: track %d ready after %.1f s' % (track['number'], time.time() - t0))
        except Exception as exc:
            self.log('spatial read-ahead of track %d failed: %s' % (track['number'], exc))
        finally:
            with self._ra_lock:
                if self._active is st:
                    self._active = None
                if self._thread is threading.current_thread():
                    self._thread = None
            if pf is not None:
                pf['ev'].set()
            if self._sp_pf is pf:
                self._sp_pf = None

    _sp_tl = threading.local()            # .for_cast: the helper started on this thread reads for a TV, and Stop may end it
    _sp_cast_procs = frozenset()

    def _stop_cast_reads(self):
        """Stop was pressed: a spatial file still being copied for the TV is no longer wanted, so its read ends between blocks and the recorder is free."""
        for proc in list(self._sp_cast_procs):
            try:
                proc.stdin.write('stop\n')
                proc.stdin.flush()
            except (OSError, ValueError, AttributeError):
                pass                                      # it has just finished

    def spatial_surround_source(self, track):
        """For a TV: the track's spatial audio as a plain file plus the ffmpeg filter that mixes it down to 5.1 (heights folded into the floor channels; the TV's
        soundbar gets Dolby Digital Plus 5.1). Uses the file play_spatial already pulled. Returns {'path', 'filter', 'mode'} or None."""
        sp = track.get('spatial')
        if not sp:
            return None
        self._sp_tl.for_cast = True
        try:
            pulled, err = self._spatial_pull(track)
        finally:
            self._sp_tl.for_cast = False
        if err:
            self.log('spatial surround: %s' % err)
            return None
        info = spatial.peek(pulled)
        flt, used, n = spatial.surround_filter(info['names'], '5.1', gains=True)          # gains: the Channels window
        audio = pulled + ('.opus' if info['codec'] == 'opus' else '.wv')
        if not os.path.exists(audio):
            spatial.unpack_audio(pulled, audio)
        return {'path': audio, 'filter': flt, 'mode': used, 'names': list(info['names']), 'gvec': spatial.gain_vector(info['names']), 'gsig': spatial.gain_sig()}

    @staticmethod
    def _rm(path):
        try:
            os.remove(path)
        except OSError:
            pass

    # -- saving the spatial version as an ordinary file, for other equipment --------------------------
    SAVE_FORMATS = ('flac', 'eac3', 'native')

    def spatial_save(self, index, numbers, folder, fmt='flac'):
        """Reads the spatial version of each of these tracks from the disc and writes it to `folder` as a normal multichannel file that other players
        understand: 'flac' (lossless 5.1 or 7.1; heights are folded into the floor channels because FLAC holds 8 channels at most), 'eac3' (Dolby Digital
        Plus 5.1 in an MP4, for TVs, soundbars and media boxes) or 'native' (every channel, as stored: .opus or .wv). Reads the disc only.
        Returns {saved: [{number, file}], failed: [{number, title, error}], cancelled, folder}."""
        self._sp_state()
        fmt = fmt if fmt in self.SAVE_FORMATS else 'flac'
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial versions.'}
        if not folder or not os.path.isdir(folder):
            return {'error': 'Choose a folder to save into.'}
        wanted = {int(n) for n in numbers}
        tracks = [t for t in (self._tracks or []) if t['number'] in wanted and t.get('spatial')]
        if not tracks:
            return {'error': 'None of these tracks has a spatial version.'}
        self._save_cancel = False
        self._sp_cancel.clear()
        saved, failed = [], []
        for n, t in enumerate(tracks):
            if self._save_cancel:
                break
            label = t['title'] if t['title'] != '(untitled)' else 'Track %d' % t['number']
            self._sp_say(phase='save', n=n, count=len(tracks), name=label, step='reading')
            try:
                pulled, err = self._spatial_pull(t)
                if err:
                    raise RuntimeError(err)
                if self._save_cancel:
                    break
                self._sp_say(phase='save', n=n, count=len(tracks), name=label, step='writing')
                info = spatial.peek(pulled)
                names = info['names']
                tags = []
                for key, val in (('title', t['title'] if t['title'] != '(untitled)' else ''), ('artist', t.get('artist')), ('album', t.get('album'))):
                    if val:
                        tags += ['-metadata', '%s=%s' % (key, val)]
                tags += ['-metadata', 'track=%d' % t['number']]
                audio = pulled + ('.opus' if info['codec'] == 'opus' else '.wv')
                if not os.path.exists(audio):
                    spatial.unpack_audio(pulled, audio)
                stem = self._file_stem(t['number'], t['title']) + ' (surround)'
                if fmt == 'flac':
                    both = {'SL', 'SR'} <= set(names) and {'BL', 'BR'} <= set(names)
                    flt, used, _n = spatial.surround_filter(names, '7.1' if both else '5.1')
                    dest = self._unique(os.path.join(folder, stem + '.flac'))
                    bits = ['-sample_fmt', 's16'] if info['codec'] == 'opus' else ['-sample_fmt', 's32', '-bits_per_raw_sample', '24']       # Opus has no real 24-bit detail: 16 bits keeps the file small
                    codec = ['-af', flt, '-c:a', 'flac', '-compression_level', '8'] + bits
                elif fmt == 'eac3':
                    flt, used, _n = spatial.surround_filter(names, '5.1')
                    dest = self._unique(os.path.join(folder, stem + '.mp4'))
                    codec = ['-af', flt, '-c:a', 'eac3', '-b:a', '640k', '-ar', '48000', '-f', 'mp4', '-movflags', '+faststart']
                else:
                    dest = self._unique(os.path.join(folder, stem + ('.opus' if info['codec'] == 'opus' else '.wv')))
                    codec = ['-c:a', 'copy']
                r = spatial._run(['-y', '-loglevel', 'error', '-i', audio, '-vn', '-map_metadata', '-1'] + tags + codec + [dest], timeout=3600)
                if r.returncode or not os.path.exists(dest):
                    raise RuntimeError('Could not write the file: %s' % (r.stderr or b'').decode('utf-8', 'replace').strip()[-200:])
                saved.append({'number': t['number'], 'file': dest})
            except (RuntimeError, OSError, spatial.SpatialError) as exc:
                if self._save_cancel:
                    break
                failed.append({'number': t['number'], 'title': label, 'error': str(exc)})
        return {'saved': saved, 'failed': failed, 'cancelled': bool(self._save_cancel), 'folder': folder}

    # -- taking them off the disc ------------------------------------------------------------------
    def spatial_pick_file(self):
        """Asks for a surround audio file and returns spatial_probe's answer for it ({'files': [info]}), or {'cancelled': True}."""
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        paths = self._window.create_file_dialog(kind, allow_multiple=False, file_types=('Surround audio files (*.wav;*.flac;*.mka;*.mkv;*.ac3;*.eac3;*.thd;*.dts;*.dtshd;*.m2ts;*.opus;*.mp4;*.m4a)', 'All files (*.*)'))
        if not paths:
            return {'cancelled': True}
        return self.spatial_probe([list(paths)[0]])

    def spatial_pick_stereo(self):
        """Asks for an ordinary stereo audio file (to be made into the track's surround version) and returns spatial_probe's answer, or {'cancelled': True}."""
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        paths = self._window.create_file_dialog(kind, allow_multiple=False, file_types=('Audio files (*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.opus;*.aac;*.wma)', 'All files (*.*)'))
        if not paths:
            return {'cancelled': True}
        return self.spatial_probe([list(paths)[0]])

    def spatial_make_replace(self, index, number, path, mode='7.1', codec='opus', quality='high'):
        """WRITES TO THE DISC. Makes the Smart surround version (mode '5.1' or '7.1') of the stereo file `path` (the same recording as the track) with the current
        encoder, then gives the track that as its spatial version in place of the old one, exactly as spatial_replace does (the new file is written next to
        the old one first; the stereo track is not touched). Returns what spatial_replace returns."""
        self._sp_state()
        self._sp_cancel.clear()
        self._sp_wait.clear()
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial files.'}
        if mode not in spatial.UPMIX_MODES:
            return {'error': 'Choose 5.1 or 7.1.'}
        track = next((t for t in (self._tracks or []) if t['number'] == int(number)), None)
        if not track:
            return {'error': 'That track is no longer on the disc. Reload it.'}
        info = spatial.probe(path)
        if 'error' in info:
            return {'error': info['error']}
        if info.get('channels') != 2:
            return {'error': 'This file has %s channels. Choose the ordinary stereo file of the track.' % info.get('channels')}
        if abs(info['seconds'] - track['seconds']) > 4:
            return {'error': 'That file is %d:%02d long but the track on the disc is %d:%02d. It has to be the same recording as the track.' % (
                info['seconds'] // 60, info['seconds'] % 60, track['seconds'] // 60, track['seconds'] % 60)}
        folder = os.path.join(SPATIAL_DIR, 'make-' + uuid.uuid4().hex[:8])
        os.makedirs(folder, exist_ok=True)
        gate = _Gate(self._sp_cancel, self._sp_wait, self._sp_say)
        try:
            up = os.path.join(folder, 'up.wav')
            nm = track['title']
            self._sp_say(phase='prepare', file=0, count=1, name=nm, step='stereo', build=mode)
            try:
                self._smart_run(path, up, mode, lambda st, fr: (self._sp_say(phase='prepare', file=0, count=1, name=nm, step='smart', detail=st, frac=fr), gate.is_set()), gate)
            except Exception as exc:
                if gate.is_set():
                    return {'error': 'Cancelled. Nothing was changed on the disc.'}
                return {'error': 'The surround version could not be made: %s' % exc}
            if gate.is_set():
                return {'error': 'Cancelled. Nothing was changed on the disc.'}
            self._sp_log('smart %s (replace): %s' % (mode, os.path.basename(path)))
            return self.spatial_replace(index, number, up, '', codec, quality)
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def spatial_replace(self, index, number, path, layout='', codec='opus', quality='high'):
        """WRITES TO THE DISC. Gives one track a new spatial version made from `path` (a surround file of the same recording): replaces the track's old one, or adds
        one to a track that has none. The new file is written NEXT TO the old one and linked in the index first, and only then is the old file removed, so a
        failure leaves the old version working. Returns {ok, bytes, replaced} or {error}."""
        self._sp_state()
        self._sp_cancel.clear()
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial files.'}
        codec = codec if codec in ('opus', 'lossless') else 'opus'
        quality = quality if quality in ('low', 'medium', 'high') else 'high'
        track = next((t for t in (self._tracks or []) if t['number'] == int(number)), None)
        if not track:
            return {'error': 'That track is no longer on the disc. Reload it.'}
        info = spatial.probe(path)
        if 'error' in info:
            return {'error': info['error']}
        if not info.get('spatial'):
            return {'error': 'This file has %s channels. A spatial version needs a surround file (6 to 16 channels).' % info.get('channels')}
        layout = layout if layout in info.get('choices', []) else info['layout']
        if abs(info['seconds'] - track['seconds']) > 4:
            return {'error': 'That file is %d:%02d long but the track on the disc is %d:%02d. A spatial version has to be the same recording as the track.' % (
                info['seconds'] // 60, info['seconds'] % 60, track['seconds'] // 60, track['seconds'] % 60)}
        folder = os.path.join(SPATIAL_DIR, 'replace-' + uuid.uuid4().hex[:8])
        os.makedirs(folder, exist_ok=True)
        try:
            hms = os.path.join(folder, 'new.hms')
            self._sp_say(phase='prepare', file=0, count=1, name=track['title'], step='spatial')
            try:
                r = spatial.encode(path, hms, codec, quality, layout, track['title'], cancel=self._sp_cancel)
            except spatial.SpatialError as exc:
                return {'error': str(exc)}
            res = self.load(index)
            if 'error' in res or not res.get('disc'):
                return {'error': res.get('error') or 'Could not read the disc.'}
            tracks = res['disc']['tracks']
            t = next((x for x in tracks if x['number'] == track['number'] and x['key'] == track['key']), None)
            if t is None:
                return {'error': 'The track on the disc has changed since the list was shown. Nothing was written.'}
            entries = self._sp_keep(tracks)
            mine = str((t.get('spatial') or {}).get('file') or '')
            old = [e for e in entries if str(e.get('file', '')).upper() == mine]
            name = self._sp_next_name(set(self._sp_sizes or {}))
            put = self._sp_put(name, hms, t['title'], 0, 1)
            if 'error' in put:
                msg = str(put['error'])
                extra = ' There may not be room for the new file next to the old one: remove the old spatial version first (click its HMSA label), then add the new one.' if re.search(r'space|room|full', msg, re.I) and old else ''
                return {'error': 'The new spatial file could not be written: %s. The old version was not changed.%s' % (msg, extra)}
            entries = [e for e in entries if e not in old]
            entries.append({'key': t['key'], 'title': t['title'], 'seconds': t['seconds'], 'file': name, 'codec': codec, 'channels': r['channels'], 'layout': layout,
                            'quality': quality if codec == 'opus' else '', 'bytes': r['bytes']})
            w = self._sp_write_index(entries)
            if 'error' in w:
                return {'error': 'The new spatial file was written but the index could not be updated (%s). The old version is still linked; use TIDY to remove the unused new file.' % w['error']}
            left = 0
            for e in old:
                fname = str(e.get('file', '')).upper()
                if fname and fname != name:
                    with self._lock:
                        rm = self._run_helper('spatial_remove', {'name': fname, 'backupDir': os.path.join(BACKUP_DIR, 'spatial_latest')})
                    if 'error' in rm:
                        left += 1
            res = self.load(index)
            back = {x['number']: x for x in (res.get('disc') or {}).get('tracks', [])} if 'error' not in res else {}
            sp = (back.get(track['number']) or {}).get('spatial')
            if back and (not sp or sp['file'] != name or sp['bytes'] != r['bytes']):
                return {'error': 'The new spatial file is not on the disc as it was written. Please check the track.'}
            return {'ok': True, 'bytes': r['bytes'], 'replaced': bool(old), 'oldLeft': left}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def spatial_remove(self, index, number=None):
        """WRITES TO THE DISC. Removes the spatial file of one track (number), or every spatial file that no track uses any more (number None)."""
        self._sp_state()
        if self._is_netmd(index):
            return {'error': 'Only Hi-MD discs hold spatial files.'}
        entries = [dict(e) for e in self._sp_entries]
        if number is None:
            linked = {t['spatial']['file'] for t in self._tracks if t.get('spatial')}
            victims = [n for n in (self._sp_sizes or {}) if n != INDEX_NAME and n not in linked]
        else:
            t = next((t for t in self._tracks if t['number'] == int(number)), None)
            if not t or not t.get('spatial'):
                return {'error': 'This track has no spatial version.'}
            victims = [t['spatial']['file']]
        if not victims:
            return {'ok': True, 'removed': 0}
        return self._sp_remove_names(victims)

    def _sp_remove_names(self, victims):
        """WRITES TO THE DISC. Removes these spatial files and their lines in SPATIAL.JSN (the index read when the disc was loaded). Used by spatial_remove and by deleting tracks."""
        self._sp_state()
        entries = [dict(e) for e in self._sp_entries]
        for name in victims:
            with self._lock:
                res = self._run_helper('spatial_remove', {'name': name, 'backupDir': os.path.join(BACKUP_DIR, 'spatial_latest')})
            if 'error' in res:
                return res
        entries = [e for e in entries if str(e.get('file', '')).upper() not in victims]
        if entries:
            r = self._sp_write_index(entries)
            if 'error' in r:
                return r
        elif INDEX_NAME in (self._sp_sizes or {}):
            with self._lock:
                res = self._run_helper('spatial_remove', {'name': INDEX_NAME, 'backupDir': os.path.join(BACKUP_DIR, 'spatial_latest')})
            if 'error' in res:
                return res
        return {'ok': True, 'removed': len(victims)}
