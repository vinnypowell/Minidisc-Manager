"""Spatial (multichannel) audio on STANDARD MiniDiscs. SpatialNetMdMixin goes before spatial_disc.SpatialMixin in himd_app.Api and takes over for a standard disc.

A standard disc has no file system, so the spatial files travel inside one extra LP2 track called "Spatial data". An LP2 frame is two 192-byte sound units;
a unit that starts A0 00 00 00 tells the ATRAC3 decoder "no coefficients", so it plays as digital silence whatever the other 188 bytes hold (checked with
ffmpeg and on real Sony recorders, 2026-12-16). NEVER put data behind any other header: it decodes as very loud noise.

Those 188-byte payloads, joined, are:  "MDSPAT01", manifest length (uint32 LE), manifest (JSON: {files: [{title, seconds, bytes, sha256, ...}]}), then the
ordinary spatial files (spatial.py) back to back. Reading the track back needs a recorder that can send audio (the download patch, or an MZ-RH1).
The data track is hidden from the track list while it is the last track on the disc."""
import hashlib
import json
import os
import re
import shutil
import struct
import threading
import uuid

import spatial
import spatial_disc
from mdm_paths import COPIES_DIR, NETMD_HELPER, PLAY_DIR, SPATIAL_DIR, USER_DIR

TITLE = 'Spatial data'
MAGIC = b'MDSPAT01'
FRAME, UNIT = 384, 192
HEAD = b'\xa0\x00\x00\x00'
ROOM = UNIT - len(HEAD)
BYTES_PER_SECOND = 2 * ROOM * 44100 / 1024          # payload bytes per second of LP2
UNITS_PER_SECOND = 512                              # the recorder's measure of space: units per second of SP
CACHE_FILE = os.path.join(USER_DIR, 'netmd-spatial.json')


def is_data_track(t):
    return t.get('codec') == 'LP2' and str(t.get('title') or '').startswith(TITLE)


def data_title(files):
    """The data track's name, with the surround layout when all its files share one ("Spatial data 7.1"): the track list can then say so before anything is read."""
    lays = {e.get('layout') or '' for e, _ in files}
    lay = lays.pop() if len(lays) == 1 else ''
    return TITLE + (' ' + lay if re.fullmatch(r'[0-9]+(\.[0-9]+){1,2}', lay) else '')


def build_payload(files):
    """files: [(entry dict with title and seconds, bytes of the spatial file)]."""
    entries = []
    for entry, data in files:
        e = {k: entry[k] for k in ('title', 'seconds', 'codec', 'channels', 'layout', 'quality') if entry.get(k) not in (None, '')}
        e.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        entries.append(e)
    man = json.dumps({'files': entries}, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return MAGIC + struct.pack('<I', len(man)) + man + b''.join(d for _, d in files)


def to_frames(payload):
    frames = -(-len(payload) // (2 * ROOM))
    out = bytearray(frames * FRAME)
    for i in range(frames * 2):
        out[i * UNIT:i * UNIT + 4] = HEAD
        chunk = payload[i * ROOM:(i + 1) * ROOM]
        out[i * UNIT + 4:i * UNIT + 4 + len(chunk)] = chunk
    return bytes(out)


def lp2_wav(frames):
    fmt = struct.pack('<HHIIHHH', 0x270, 2, 44100, 16537, FRAME, 0, 14) + struct.pack('<HIHHHH', 1, 4096, 0, 0, 1, 0)
    body = b'WAVE' + b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(frames)) + frames
    return b'RIFF' + struct.pack('<I', len(body)) + body


def parse_readback(wav):
    """The spatial files in a data track read off a disc (.atrac3.wav bytes): [(manifest entry, bytes)]. Raises ValueError."""
    if wav[:4] != b'RIFF' or wav[8:12] != b'WAVE':
        raise ValueError('what came back from the recorder is not LP2 audio')
    pos, data = 12, None
    while pos + 8 <= len(wav):
        size = struct.unpack_from('<I', wav, pos + 4)[0]
        if wav[pos:pos + 4] == b'data':
            data = wav[pos + 8:pos + 8 + size]
            break
        pos += 8 + size + (size & 1)
    if not data:
        raise ValueError('the track came back empty')
    p = b''.join(data[i + 4:i + UNIT] for i in range(0, len(data) - UNIT + 1, UNIT))
    if p[:8] != MAGIC:
        raise ValueError('this track does not hold spatial audio made by this program')
    n = struct.unpack_from('<I', p, 8)[0]
    man = json.loads(p[12:12 + n].decode('utf-8'))
    out, at = [], 12 + n
    for e in man['files']:
        b = p[at:at + int(e['bytes'])]
        at += int(e['bytes'])
        if hashlib.sha256(b).hexdigest() != e['sha256']:
            raise ValueError('the spatial version of "%s" did not come back intact' % e.get('title'))
        info, _ = spatial.unpack(b)
        e = dict(e, codec=info['codec'], channels=info['channels'], layout=info.get('layout') or e.get('layout', ''), quality=info.get('quality', ''),
                 seconds=e.get('seconds') or int(round(info['seconds'])))
        out.append((e, b))
    return out


def same_song(a, b):
    """Whether two entries are the same song: the same title and length. (match() is looser, for finding a renamed track on the disc.)"""
    return a.get('title') == b.get('title') and abs(int(a.get('seconds') or 0) - int(b.get('seconds') or 0)) <= 2


def match(entry, tracks):
    """The track on the disc this spatial file belongs to: same title and length, or the only track of that length."""
    def near(t):
        return abs(t['seconds'] - int(entry.get('seconds') or -99)) <= 2
    named = [t for t in tracks if t['title'] == entry.get('title') and (near(t) or not entry.get('seconds'))]
    if named:
        return named[0]
    same = [t for t in tracks if near(t)]
    return same[0] if len(same) == 1 else None


class SpatialNetMdMixin:
    _spn = None                          # the data track of the standard disc now showing: {'index', 'seconds', 'exploit', 'ok'}
    _spn_lock = threading.Lock()
    _spn_room = 0                        # payload bytes that still fit on the disc, set when the Add window is opened
    _spn_sig = None                      # tells one disc's data track from another's, so a TV album made for the last disc is not reused
    _spn_stale = None                    # (bus, address) of a recorder that has erased a data track and not been reconnected since: a patch read then can freeze

    @staticmethod
    def _spn_cache_read():
        try:
            with open(CACHE_FILE, encoding='utf-8') as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _spn_cache_write(self, seconds, entries):
        d = self._spn_cache_read()
        d[str(int(seconds))] = entries
        os.makedirs(USER_DIR, exist_ok=True)
        with open(CACHE_FILE + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(CACHE_FILE + '.tmp', CACHE_FILE)

    def _spn_on_load(self, tracks, capable, exploit):
        """Called with the tracks of a standard disc as it loads. Hides the data track (when it is last) and marks the tracks that have a spatial version.
        Returns what the page is told about it, or None."""
        self._spn = None
        for t in tracks:
            t['spatial'] = None
        data = next((t for t in reversed(tracks) if is_data_track(t)), None)
        if data is None:
            return None
        self._spn = {'index': data['number'] - 1, 'seconds': data['seconds'], 'exploit': exploit, 'ok': capable}
        sig = (data['seconds'], tuple((t['title'], t['seconds']) for t in tracks))
        if sig != self._spn_sig:
            self._spn_sig, self._album = sig, None
        hidden = data is tracks[-1]
        if hidden:
            tracks.pop()
        music = [t for t in tracks if not is_data_track(t)]
        known = self._spn_cache_read().get(str(int(data['seconds'])))
        if capable:
            if known:
                pairs = [(match(e, music), e) for e in known]
            else:                                                  # not read on this computer yet: the tracks before it are offered, the first play reads the list
                m = re.match(r'([0-9]+(?:\.[0-9]+){1,2})$', data['title'][len(TITLE):].strip())
                pairs = [(t, {'layout': m.group(1) if m else ''}) for t in music if t['number'] < data['number'] and t['codec'].startswith('SP')]
            for t, e in pairs:
                if t is not None:
                    self._spn_mark(t, e)
        return {'seconds': data['seconds'], 'hidden': hidden, 'readable': bool(capable), 'tracks': sum(1 for t in music if t['spatial'])}

    def _spn_mark(self, t, e):
        ident = uuid.uuid5(uuid.NAMESPACE_URL, '%s|%s|%s|%s' % (self._spn['seconds'], t['title'], t['seconds'], e.get('sha256', ''))).hex[:16]
        t['spatial'] = {'file': 'MD' + ident, 'netmd': True, 'codec': e.get('codec') or 'opus', 'channels': e.get('channels', 0), 'layout': e.get('layout', ''),
                        'quality': e.get('quality', ''), 'bytes': int(e.get('bytes') or 0)}

    def _sp_pull_path(self, track):
        sp = track['spatial']
        if not sp.get('netmd'):
            return super()._sp_pull_path(track)
        ident = uuid.uuid5(uuid.NAMESPACE_URL, '%s|%s|%s' % ((self._spn or {}).get('seconds'), track['title'], track['seconds'])).hex[:16]
        return os.path.join(self._cast_dir(), 'spatial-md-%s.hms' % ident)

    def _spn_read(self, index, exploit, on_event=None):
        """Reads a data track off the disc. Returns ([(entry, bytes)], '') or (None, why not). Reads only."""
        if self._spn_stale is not None:
            if any((getattr(d, 'bus', None), getattr(d, 'address', None)) == self._spn_stale for d in self._devices):
                return None, 'The recorder needs a moment with the disc first: unplug the USB cable, take the disc out and put it back in, then plug it in again and press rescan.'
            self._spn_stale = None
        os.makedirs(PLAY_DIR, exist_ok=True)
        base = os.path.join(PLAY_DIR, 'spdata-' + uuid.uuid4().hex[:8])
        try:
            with self._lock:
                res = self._run_helper('fetch', {'index': int(index), 'out': base, 'exploit': bool(exploit), 'raw': True}, on_event, helper=NETMD_HELPER)
            if 'error' in res:
                return None, res['error']
            with open(res['result']['file'], 'rb') as f:
                return parse_readback(f.read()), ''
        except (OSError, ValueError, KeyError, spatial.SpatialError) as exc:
            return None, 'The spatial audio could not be read from the disc: %s' % exc
        finally:
            for ext in ('.atrac3.wav', '.aea'):
                self._rm(base + ext)

    def _spn_keep(self, files):
        """Puts spatial files that were just read (or written) where the player looks for them."""
        for e, data in files:
            t = match(e, self._tracks or [])
            if t is None:
                continue
            self._spn_mark(t, e)
            path = self._sp_pull_path(t)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + '.part', 'wb') as f:
                f.write(data)
            os.replace(path + '.part', path)

    def _spatial_pull_inner(self, track, raw=False):
        sp = track['spatial']
        if not sp.get('netmd'):
            return super()._spatial_pull_inner(track, raw)

        def have():
            p = self._sp_pull_path(track)
            return p if os.path.exists(p) and os.path.getsize(p) > 24 and (not sp['bytes'] or os.path.getsize(p) == sp['bytes']) else ''
        if have():
            return have(), ''
        if raw or not self._spn or not self._spn['ok']:
            return '', 'busy' if raw else 'This recorder cannot read the spatial audio back.'
        with self._spn_lock:
            if have():
                return have(), ''
            self._sp_say(phase='read', name=track['title'], done=0, total=0)
            files, err = self._spn_read(self._spn['index'], self._spn['exploit'],
                                        lambda m: self._sp_say(phase='read', name=track['title'], done=m.get('done'), total=m.get('total')) if m.get('event') == 'progress' else None)
            if err:
                return '', err
            self._spn_cache_write(self._spn['seconds'], [e for e, _ in files])
            self._spn_keep(files)
            mine = next((e for e, _ in files if match(e, [track])), None)
            if mine is None:
                return '', 'There is no spatial version of this track on the disc.'
            sp['bytes'] = int(mine['bytes'])
            return (have(), '') if have() else ('', 'The spatial file could not be saved on this computer.')

    # -- Add spatial audio to this disc --------------------------------------------------------------------------------
    def disc_spatial_list(self, index):
        if not self._is_netmd(index):
            return super().disc_spatial_list(index)
        self._sp_state()
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.'}
        if not (res.get('canExploit') or res.get('canFetch')):
            return {'error': 'On a standard MiniDisc this needs a recorder that can send audio back to the computer (one the download patch works on, or an MZ-RH1).'}
        if res['disc'].get('writeProtected'):
            return {'error': 'The disc is write-protected.'}
        tracks = [t for t in res['disc']['tracks'] if not is_data_track(t)]
        fit = [{'number': t['number'], 'key': '', 'title': t['title'], 'seconds': t['seconds'], 'codec': t['codec'], 'kbps': t.get('kbps')}
               for t in tracks if not t['spatial'] and t['codec'] == 'SP']
        already = self._spn['seconds'] * BYTES_PER_SECOND if self._spn else 0           # what is there now is written again, together with the new files
        room = max(0, int((res['disc']['free'] / UNITS_PER_SECOND - 15) * 2 * BYTES_PER_SECOND * 0.98 - already))
        self._spn_room = room
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        return {'tracks': fit, 'have': sum(1 for t in tracks if t['spatial']), 'low': sum(1 for t in tracks if not t['spatial'] and t['codec'] != 'SP'),
                'free': room, 'pcFree': shutil.disk_usage(SPATIAL_DIR).free, 'rates': self.spatial_rates()['rates'], 'netmd': True}

    def disc_spatial_make(self, index, number, key, mode, codec, quality, method, k=0, count=1):
        if not self._is_netmd(index):
            return super().disc_spatial_make(index, number, key, mode, codec, quality, method, k, count)
        self._sp_state()
        job = self._sp_disc_job
        if not job:
            return {'error': 'The job was not started.'}
        if mode not in spatial.UPMIX_MODES:
            return {'error': 'Choose 5.1 or 7.1.'}
        codec = codec if codec in ('opus', 'lossless') else 'opus'
        quality = quality if quality in ('low', 'medium', 'high') else 'medium'
        track = next((t for t in (self._tracks or []) if t['number'] == int(number)), None)
        if not track or track.get('spatial') or track['codec'] != 'SP':
            return {'error': 'The disc has changed since the list was shown. Nothing was written.'}
        folder = os.path.join(job['folder'], 'work-%02d' % k)
        os.makedirs(folder, exist_ok=True)
        gate = spatial_disc._Gate(self._sp_cancel, self._sp_wait, self._sp_say)
        name = track['title']

        def reading(m):
            if self._sp_cancel.is_set():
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
            src = os.path.join(folder, 'source.wav')
            self._sp_say(phase='read', file=k, count=count, name=name, done=0, total=0)
            exploit = self._spn_exploit(index)
            with self._lock:
                res = self._run_helper('fetch', {'index': int(number) - 1, 'out': src, 'exploit': exploit}, reading, helper=NETMD_HELPER)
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
            if job['bytes'] + r['bytes'] > self._spn_room:
                return {'full': True, 'error': 'There is not enough room left on the disc for the next spatial file.'}
            kept = os.path.join(job['folder'], '%02d.hms' % k)
            shutil.move(hms, kept)
            job['bytes'] += r['bytes']
            job['parts'].append({'hms': kept, 'title': track['title'], 'seconds': track['seconds']})
            return {'ok': True, 'bytes': r['bytes']}
        except Exception as exc:
            if gate.is_set():
                return {'cancelled': True}
            self._sp_log('ERROR spatial from the standard disc: %s: %s' % (type(exc).__name__, exc))
            return {'error': str(exc) if isinstance(exc, spatial.SpatialError) else 'The spatial version could not be made: %s' % exc}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    # -- Add tracks from PC and create a spatial version, in one go ----------------------------------------------------
    def _spn_stale_msg(self):
        if self._spn_stale is not None and any((getattr(d, 'bus', None), getattr(d, 'address', None)) == self._spn_stale for d in self._devices):
            return 'The recorder needs a moment with the disc first: unplug the USB cable, take the disc out and put it back in, then plug it in again and press rescan.'
        return ''

    def spn_add_list(self, index, paths):
        """Read-only: what "Add tracks from PC and create a Spatial version" would do with these files on the standard disc that is showing."""
        self._sp_state()
        if not self._is_netmd(index):
            return {'error': 'This is for a standard MiniDisc.'}
        if self._spn_stale_msg():
            return {'error': self._spn_stale_msg()}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.'}
        if not (res.get('canExploit') or res.get('canFetch')):
            return {'error': 'On a standard MiniDisc this needs a recorder that can send audio back to the computer (one the download patch works on, or an MZ-RH1).'}
        if res['disc'].get('writeProtected'):
            return {'error': 'The disc is write-protected.'}
        with self._lock:
            plan = self._run_helper('plan', {'files': list(paths)}, helper=NETMD_HELPER)
        if 'error' in plan:
            return {'error': plan['error']}
        files, bad = [], []
        for f in plan['result']['files']:
            name = os.path.basename(str(f.get('path') or ''))
            if f.get('error'):
                bad.append('%s: %s' % (name, f['error']))
                continue
            info = spatial.probe(f['path'])
            if 'error' not in info and (info.get('channels') or 2) > 2:
                bad.append('%s: this is already a surround file; choose an ordinary stereo file.' % name)
                continue
            files.append({'path': f['path'], 'title': f.get('title') or os.path.splitext(name)[0], 'seconds': int(f.get('seconds') or 0)})
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        return {'files': files, 'bad': bad, 'freeSeconds': res['disc']['free'] / UNITS_PER_SECOND, 'bps': BYTES_PER_SECOND,
                'already': int(self._spn['seconds'] * BYTES_PER_SECOND) if self._spn else 0,
                'pcFree': shutil.disk_usage(SPATIAL_DIR).free, 'rates': self.spatial_rates()['rates']}

    def spn_add_make(self, path, title, mode, codec, quality, method, k=0, count=1):
        """Makes the surround version of one file from the PC, from the file itself. WRITES NOTHING TO THE DISC."""
        self._sp_state()
        job = self._sp_disc_job
        if not job:
            return {'error': 'The job was not started.'}
        if mode not in spatial.UPMIX_MODES:
            return {'error': 'Choose 5.1 or 7.1.'}
        codec = codec if codec in ('opus', 'lossless') else 'opus'
        quality = quality if quality in ('low', 'medium', 'high') else 'medium'
        folder = os.path.join(job['folder'], 'work-%02d' % k)
        os.makedirs(folder, exist_ok=True)
        gate = spatial_disc._Gate(self._sp_cancel, self._sp_wait, self._sp_say)
        try:
            if gate.is_set():
                return {'cancelled': True}
            up, hms = os.path.join(folder, 'up.wav'), os.path.join(folder, 'new.hms')
            self._sp_say(phase='prepare', file=k, count=count, step='stereo', name=title, build=mode)
            if method == 'smart':
                self._smart_run(path, up, mode, lambda st, fr: (self._sp_say(phase='prepare', file=k, count=count, step='smart', detail=st, frac=fr, name=title), gate.is_set()), gate)
            else:
                spatial.upmix(path, up, mode, 'auto')
            if gate.is_set():
                return {'cancelled': True}
            self._sp_say(phase='prepare', file=k, count=count, step='spatial', name=title)
            r = spatial.encode(up, hms, codec, quality, mode, title, cancel=gate)
            if gate.is_set():
                return {'cancelled': True}
            kept = os.path.join(job['folder'], '%02d.hms' % k)
            shutil.move(hms, kept)
            job['bytes'] += r['bytes']
            job['parts'].append({'hms': kept, 'path': path, 'title': title, 'seconds': int(round(r['seconds']))})
            return {'ok': True, 'bytes': r['bytes']}
        except Exception as exc:
            if gate.is_set():
                return {'cancelled': True}
            self._sp_log('ERROR spatial for a file going to a standard disc: %s: %s' % (type(exc).__name__, exc))
            return {'error': str(exc) if isinstance(exc, spatial.SpatialError) else 'The spatial version could not be made: %s' % exc}
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def spn_add_write(self, index):
        """WRITES TO THE DISC. Adds the job's files as SP tracks, then stores their spatial versions in the data track. Returns {ok, added, stored, reinsert} or {error, added, stored}."""
        self._sp_state()
        job = self._sp_disc_job
        if not job or not job['parts']:
            return {'error': 'There is nothing to add.', 'added': 0, 'stored': 0}
        added = 0
        try:
            if self._spn_stale_msg():
                return {'error': self._spn_stale_msg(), 'added': 0, 'stored': 0}
            res = self.load(index)
            if 'error' in res or not res.get('disc'):
                return {'error': res.get('error') or 'Could not read the disc.', 'added': 0, 'stored': 0}
            already = self._spn['seconds'] * BYTES_PER_SECOND if self._spn else 0
            need = sum(p['seconds'] for p in job['parts']) + (job['bytes'] + already) / (2 * BYTES_PER_SECOND * 0.98) + 15
            free = res['disc']['free'] / UNITS_PER_SECOND
            if need > free:
                return {'error': 'These songs and their spatial versions need about %d minutes of SP space and the disc has %d free. Nothing was written. Try fewer songs, 5.1, or a lower quality.' % (-(-need // 60), free // 60), 'added': 0, 'stored': 0}
            count = len(job['parts'])
            for n, p in enumerate(job['parts']):
                title = p['title']
                self._sp_say(phase='spadd', n=n, count=count, name=title, done=0, total=0)

                def progress(m, n=n, title=title):
                    if m.get('event') == 'progress':
                        self._sp_say(phase='spadd', n=n, count=count, name=title, done=m.get('done', 0), total=m.get('total', 0))
                with self._lock:
                    self._drop_cache()
                    up = self._run_helper('upload', {'files': [{'path': p['path'], 'title': title}], 'copyDir': COPIES_DIR, 'format': 'sp'}, progress, helper=NETMD_HELPER)
                    ls = self._run_helper('list', {}, helper=NETMD_HELPER) if 'error' not in up else None
                if 'error' in up:
                    return {'error': '"%s" could not be written: %s%s' % (title, up['error'], ' The songs before it are on the disc; "Add spatial audio to this disc" can give them their spatial versions.' if added else ''), 'added': added, 'stored': 0}
                added += 1
                try:
                    self._save_copies((up.get('result') or {}).get('copies'), 'sp')
                except OSError:
                    pass
                if 'error' in ls:
                    return {'error': 'The song was written, but the disc could not be read afterwards: %s' % ls['error'], 'added': added, 'stored': 0}
                last = max((t for g in ls['result']['groups'] for t in g['tracks']), key=lambda t: t['index'])
                p['title'], p['seconds'] = last['title'] or title, last['seconds']          # as the disc has it: that is what the spatial version is linked by
            try:
                out = self._spn_store(index, job)
            except Exception as exc:
                self._sp_log('ERROR storing spatial on a standard disc: %s: %s' % (type(exc).__name__, exc))
                out = {'error': 'The spatial audio could not be stored: %s' % exc, 'stored': 0}
            if out.get('error') and not out.get('stored'):
                out['error'] += ' The songs themselves are on the disc.'
            out['added'] = added
            return out
        finally:
            self.disc_spatial_discard()

    def spn_skip_check(self, on):
        """For the job that has just been started: do not read the new data track back before the old one is erased (the tick box in the window)."""
        if self._sp_disc_job:
            self._sp_disc_job['skipCheck'] = bool(on)
        return {'ok': True}

    def _spn_exploit(self, index):
        from himd_app import FETCH_PIDS
        return self._devices[int(index)].idProduct not in FETCH_PIDS

    def disc_spatial_store(self, index):
        if not self._is_netmd(index):
            return super().disc_spatial_store(index)
        self._sp_state()
        job = self._sp_disc_job
        if not job:
            return {'error': 'There is nothing to store.', 'stored': 0}
        try:
            return self._spn_store(index, job)
        except Exception as exc:
            self._sp_log('ERROR storing spatial on a standard disc: %s: %s' % (type(exc).__name__, exc))
            return {'error': 'The spatial audio could not be stored: %s' % exc, 'stored': 0}
        finally:
            self.disc_spatial_discard()

    def _spn_store(self, index, job):
        parts = list(job['parts'])
        count = len(parts)

        def tell(step, done, total, name):
            self._sp_say(phase='store', step=step, n=count - 1, count=count, name=name, done=done, total=total)

        def events(step, name):
            def cb(m):
                if m.get('event') == 'progress':
                    tell(step, m.get('done', 0), m.get('total', 0), name)
            return cb
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.', 'stored': 0}
        exploit = self._spn_exploit(index)
        music = [t for t in res['disc']['tracks'] if not is_data_track(t)]
        for p in parts:
            if match(p, music) is None:
                return {'error': 'The disc has changed since the list was shown. Nothing was written.', 'stored': 0}
        old = dict(self._spn) if self._spn else None
        files = []
        if old:
            have, err = self._spn_read(old['index'], exploit, events('read', 'the spatial audio already on the disc'))
            if err:
                return {'error': err + ' Nothing was written.', 'stored': 0}
            files = [(e, b) for e, b in have if not any(same_song(e, p) for p in parts)]
        for p in parts:
            with open(p['hms'], 'rb') as f:
                data = f.read()
            info, _ = spatial.unpack(data)
            files.append(({'title': p['title'], 'seconds': p['seconds'], 'codec': info['codec'], 'channels': info['channels'], 'layout': info.get('layout', ''),
                           'quality': info.get('quality', '')}, data))
        payload = build_payload(files)
        frames = to_frames(payload)
        seconds = int(round(len(frames) / FRAME * 1024 / 44100))
        src = os.path.join(job['folder'], 'data.atrac3.wav')
        with open(src, 'wb') as f:
            f.write(lp2_wav(frames))
        name = 'the spatial audio'
        with self._lock:
            before = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in before:
            return {'error': before['error'], 'stored': 0}
        n = before['result']['trackCount']
        tell('write', 0, len(frames), name)
        with self._lock:
            up = self._run_helper('upload_clone', {'append': True, 'tracks': [{'title': data_title(files), 'codec': 'LP2', 'file': src, 'kind': 'atrac3wav', 'seconds': seconds}]},
                                  events('write', name), helper=NETMD_HELPER)
        if 'error' in up:
            return {'error': 'The spatial audio could not be written: %s' % up['error'] + (' The spatial audio that was already on the disc is untouched.' if old else ''), 'stored': 0}
        with self._lock:
            after = self._run_helper('list', {}, helper=NETMD_HELPER)
        last = None
        if 'result' in after:
            flat = sorted((t for g in after['result']['groups'] for t in g['tracks']), key=lambda t: t['index'])
            if len(flat) == n + 1 and flat[-1]['codec'] == 'LP2' and flat[-1]['title'] == data_title(files):
                last = flat[-1]
        if last is None:
            return {'error': 'The data track was sent, but the disc does not show it where it should be, so nothing else was changed. Press rescan and have a look at the track list.', 'stored': 0}
        # Always read back when an older data track is about to be erased; otherwise the usual setting decides.
        if not job.get('skipCheck') and (old or not self._app_setting('skipWriteCheck')):
            tell('verify', 0, len(frames), name)
            back, err = self._spn_read(last['index'], exploit, events('verify', name))
            if err or [e['sha256'] for e, _ in back] != [hashlib.sha256(b).hexdigest() for _, b in files]:
                return {'error': 'The new data track did not read back correctly%s. %s' % (' (%s)' % err if err else '',
                        'The older one has been kept, so the spatial audio that was on the disc is safe.' if old else 'Delete the track called "%s" and try again.' % TITLE), 'stored': 0}
        if old:
            with self._lock:
                gone = self._run_helper('delete', {'indexes': [old['index']]}, helper=NETMD_HELPER)
            if 'error' in gone:
                return {'error': 'The new spatial audio is on the disc and checked, but the older "%s" track could not be erased (%s). You can delete it yourself.' % (TITLE, gone['error']), 'stored': count}
            dev = self._devices[int(index)]
            self._spn_stale = (getattr(dev, 'bus', None), getattr(dev, 'address', None))
        entries = [dict(e, bytes=len(b), sha256=hashlib.sha256(b).hexdigest()) for e, b in files]
        with self._lock:
            fin = self._run_helper('list', {}, helper=NETMD_HELPER)
        secs = seconds
        if 'result' in fin:
            d = next((t for g in fin['result']['groups'] for t in g['tracks'] if is_data_track(t)), None)
            if d:
                secs = d['seconds']
        self._spn_cache_write(secs, entries)
        res = self.load(index)
        if res.get('disc'):
            self._spn_keep(files)
        self._sp_log('spatial on a standard disc: %d stored, %d in the data track, %.1f MB' % (count, len(files), len(payload) / 1e6))
        return {'ok': True, 'stored': count, 'reinsert': bool(old)}
