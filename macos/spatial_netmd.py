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
import sys
import threading
import time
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
SONG_FORMATS = {'sp': 1, 'lp2': 2, 'lp4': 4}        # how a new song can be recorded, and how much less room than SP it takes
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
                pairs = [(t, {'layout': m.group(1) if m else ''}) for t in music if t['number'] < data['number'] and t['codec'].startswith(('SP', 'LP'))]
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

    # -- play as it arrives: one background read of the data track; each song's spatial file is released the moment it is complete ----------
    _spn_job = None                      # {'sig', 'cond', 'thread', 'proc', 'finished', 'error', 'got', 'ends'}
    _spn_tls = threading.local()

    def _cancel_extract(self):
        """Anything else that needs the recorder stops the background read first (between sectors). Starting to play another surround track does not."""
        job = self._spn_job
        if job is not None and not job['finished'] and threading.current_thread() is not job['thread'] and not getattr(self._spn_tls, 'keep', False):
            job['stop'] = True
            t0 = time.time()
            while not job['finished'] and time.time() - t0 < 40:
                proc = job['proc']
                if proc is not None:
                    try:
                        proc.stdin.write('stop\n')
                        proc.stdin.flush()
                    except (OSError, ValueError, AttributeError):
                        pass
                with job['cond']:
                    job['cond'].wait(0.5)
            if not job['finished'] and job['proc'] is not None:
                try:
                    job['proc'].terminate()
                except OSError:
                    pass
        return super()._cancel_extract()

    def play_spatial(self, index, number, on_pulled=None):
        was = getattr(self._spn_tls, 'keep', False)
        self._spn_tls.keep = True
        try:
            return super().play_spatial(index, number, on_pulled)
        finally:
            self._spn_tls.keep = was

    @staticmethod
    def _spn_scan(path, state):
        """Looks at what has arrived of a data track so far. state keeps the place; returns [(manifest entry, bytes)] of the songs that have become complete.
        Raises ValueError when what arrived is not what was written."""
        try:
            size = os.path.getsize(path)
        except OSError:
            return []
        with open(path, 'rb') as f:
            if state.get('at') is None:
                head = f.read(512)
                k = head.find(b'data')
                if k < 0 or len(head) < k + 8:
                    if size > 4096:
                        raise ValueError('what came back from the recorder is not LP2 audio')
                    return []
                state['at'], state['payload'] = k + 8, bytearray()
            f.seek(state['at'])
            raw = f.read()
        n = len(raw) // UNIT
        p = state['payload']
        for i in range(n):
            p += raw[i * UNIT + 4:(i + 1) * UNIT]
        state['at'] += n * UNIT
        if 'files' not in state:
            if len(p) < 12:
                return []
            if bytes(p[:8]) != MAGIC:
                raise ValueError('this track does not hold spatial audio made by this program')
            ml = struct.unpack_from('<I', p, 8)[0]
            if len(p) < 12 + ml:
                return []
            state['files'] = json.loads(bytes(p[12:12 + ml]).decode('utf-8'))['files']
            state['next'], state['off'], state['entries'] = 0, 12 + ml, []
        out = []
        while state['next'] < len(state['files']):
            e = state['files'][state['next']]
            end = state['off'] + int(e['bytes'])
            if len(p) < end:
                break
            b = bytes(p[state['off']:end])
            if hashlib.sha256(b).hexdigest() != e['sha256']:
                raise ValueError('the spatial version of "%s" did not come back intact' % e.get('title'))
            info, _ = spatial.unpack(b)
            e = dict(e, codec=info['codec'], channels=info['channels'], layout=info.get('layout') or e.get('layout', ''), quality=info.get('quality', ''),
                     seconds=e.get('seconds') or int(round(info['seconds'])))
            state['entries'].append(e)
            out.append((e, b))
            state['off'], state['next'] = end, state['next'] + 1
        return out

    def _spn_start(self):
        spn = dict(self._spn)
        job = {'sig': self._spn_sig, 'cond': threading.Condition(), 'proc': None, 'finished': False, 'stop': False, 'error': '', 'got': 0, 'ends': {}}

        def on_event(m):
            if job['proc'] is None:
                job['proc'] = self._proc
            if m.get('event') == 'progress':
                job['got'] = m.get('done') or job['got']

        def work():
            os.makedirs(PLAY_DIR, exist_ok=True)
            out = os.path.join(PLAY_DIR, 'spstream-%s.atrac3.wav' % uuid.uuid4().hex[:8])
            box, state = {}, {}

            def read():
                try:
                    with self._lock:
                        box['res'] = {'error': 'stopped'} if job['stop'] else self._run_helper('fetch_raw_stream', {'index': int(spn['index']), 'out': out}, on_event, helper=NETMD_HELPER)
                except Exception as exc:
                    box['res'] = {'error': str(exc)}

            reader = threading.Thread(target=read, daemon=True)
            job['thread'] = reader
            reader.start()
            bad = ''
            t0 = time.time()
            try:
                while True:
                    alive = reader.is_alive()
                    if not bad:
                        try:
                            ready = self._spn_scan(out, state)
                        except (ValueError, KeyError, struct.error, spatial.SpatialError) as exc:
                            bad, ready = str(exc), []
                            job['stop'] = True
                            if job['proc'] is not None:
                                try:
                                    job['proc'].stdin.write('stop\n')
                                    job['proc'].stdin.flush()
                                except (OSError, ValueError, AttributeError):
                                    pass
                        if ready:
                            self._spn_keep(ready)
                            self.log('spatial: %s ready to play %.0f s into the read' % (', '.join(e['title'] for e, _ in ready), time.time() - t0))
                        if 'files' in state and not job['ends']:
                            at = 12
                            for e in state['files']:
                                at += int(e['bytes'])
                                job['ends'][e['title']] = at * FRAME // (2 * ROOM)
                        with job['cond']:
                            job['cond'].notify_all()
                    if not alive:
                        break
                    reader.join(0.5)
                res = box.get('res') or {'error': 'the read ended without an answer'}
                complete = 'files' in state and state.get('next') == len(state['files']) and not bad
                if complete:
                    self._spn_cache_write(spn['seconds'], state['entries'])
                elif bad:
                    job['error'] = 'bad: ' + bad
                else:
                    job['error'] = res.get('error') or 'bad: the data track ended before all of it had arrived'
            except Exception as exc:
                job['error'] = 'bad: %s' % exc
            finally:
                reader.join(60)
                self._rm(out)
                with job['cond']:
                    job['finished'] = True
                    job['cond'].notify_all()

        job['thread'] = threading.Thread(target=work, daemon=True)
        self._spn_job = job
        job['thread'].start()
        return job

    def _spn_pull_streamed(self, track, have):
        """Waits until this song's spatial file has arrived. Returns (path, ''), ('', why not), or None to fall back to reading the whole data track first."""
        with self._spn_lock:
            job = self._spn_job
            if job is None or job['finished'] or job['sig'] != self._spn_sig:
                if have():
                    return have(), ''
                job = self._spn_start()
        while True:
            p = have()
            if p:
                return p, ''
            if job['finished']:
                err = job['error']
                if not err:
                    return '', 'There is no spatial version of this track on the disc.'
                if err.startswith('bad: ') or 'Unknown command' in err:
                    self.log('spatial: reading as it arrives did not work (%s); reading the whole track first instead' % err)
                    return None
                return '', err
            total = job['ends'].get(track['title']) or 0
            self._sp_say(phase='read', name=track['title'], done=min(job['got'], total) if total else 0, total=total)
            with job['cond']:
                job['cond'].wait(1.0)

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
        if sys.platform == 'win32':                                    # the Mac's background service does not run the streaming read
            got = self._spn_pull_streamed(track, have)
            if got is not None:
                if got[0]:
                    sp['bytes'] = os.path.getsize(got[0])
                return got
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
        self._spn_free = res['disc']['free'] / UNITS_PER_SECOND
        room = max(0, int((self._spn_free + (self._spn['seconds'] / 2 if self._spn else 0) - 15) * 2 * BYTES_PER_SECOND * 0.98 - already))      # counting the space the old data track can give up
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
        self._spn_free = res['disc']['free'] / UNITS_PER_SECOND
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

    def spn_add_write(self, index, fmt='sp'):
        """WRITES TO THE DISC. Adds the job's files as tracks in `fmt` (sp, lp2 or lp4), then stores their spatial versions in the data track. Returns {ok, added, stored, reinsert} or {error, added, stored}."""
        self._sp_state()
        fmt = fmt if fmt in SONG_FORMATS else 'sp'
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
            need = sum(p['seconds'] for p in job['parts']) / SONG_FORMATS[fmt] + (job['bytes'] + already) / (2 * BYTES_PER_SECOND * 0.98) + 15
            free = res['disc']['free'] / UNITS_PER_SECOND + (self._spn['seconds'] / 2 if self._spn and job.get('makeRoom') else 0)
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
                    up = self._run_helper('upload', {'files': [{'path': p['path'], 'title': title}], 'copyDir': COPIES_DIR, 'format': fmt}, progress, helper=NETMD_HELPER)
                    ls = self._run_helper('list', {}, helper=NETMD_HELPER) if 'error' not in up else None
                if 'error' in up:
                    return {'error': '"%s" could not be written: %s%s' % (title, up['error'], ' The songs before it are on the disc; "Add spatial audio to this disc" can give them their spatial versions.' if added else ''), 'added': added, 'stored': 0}
                added += 1
                try:
                    self._save_copies((up.get('result') or {}).get('copies'), fmt)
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

    # -- will it fit, and writing into the space of the old data track when it only fits that way ------------------------
    _spn_free = 0.0                      # seconds of SP free on the standard disc now showing

    def spn_fit(self, mode, quality, seconds, new_songs=False, fmt='sp'):
        """Asked by the page BEFORE any surround is made (and as the choices change). seconds: the lengths of the songs that get a spatial version;
        new_songs: those songs are also still to be written in SP. Returns {ok, makeRoom, text}. Reads nothing."""
        ch = {'5.1': 6, '7.1': 8}.get(mode, 8)
        kbps = spatial.OPUS_KBPS.get(quality, spatial.OPUS_KBPS['high']) * ch / 12
        music = sum(float(x) for x in seconds)
        songs = music / SONG_FORMATS.get(fmt, 1) if new_songs else 0
        old = self._spn['seconds'] * BYTES_PER_SECOND if self._spn else 0
        data = (old + music * kbps * 125 * 1.06) / (2 * BYTES_PER_SECOND * 0.98)          # seconds of SP the new data track takes, with a margin
        free = self._spn_free
        need = songs + data + 15
        freed = self._spn['seconds'] / 2 if self._spn else 0
        mins = lambda s: int(-(-s // 60))
        if need <= free:
            return {'ok': True, 'makeRoom': False, 'text': 'It fits: about %d minutes of the disc are needed while it works, and %d are free.' % (mins(need), int(free // 60))}
        if old and need <= free + freed and songs + 15 <= free:
            return {'ok': True, 'makeRoom': True, 'text': 'It fits if the program makes room first: there is not space for a second copy of the surround already on the disc, so it will be kept on this computer while the new track is written. You will be asked before it starts.'}
        over = need - (free + freed)
        if songs + 15 > free:
            return {'ok': False, 'makeRoom': False, 'text': 'These songs do not fit on the disc even without their surround: in %s they need about %d minutes of it and %d are free. Untick a song%s.' % (fmt.upper(), mins(songs + 15), int(free // 60), '' if fmt == 'lp4' else ' or choose a longer-playing format')}
        return {'ok': False, 'makeRoom': False, 'text': 'This does not fit on the disc: it is about %d %s too much. Untick a song, choose 5.1, or choose a lower quality.' % (max(1, mins(over)), 'minute' if mins(over) <= 1 else 'minutes')}

    def spn_make_room(self, on):
        """For the job that has just been started: the user agreed that the old data track may be erased before the new one is written."""
        if self._sp_disc_job:
            self._sp_disc_job['makeRoom'] = bool(on)
        return {'ok': True}

    @staticmethod
    def _spn_rescue_paths():
        d = os.path.join(USER_DIR, 'spatial-rescue')
        return d, os.path.join(d, 'data.atrac3.wav'), os.path.join(d, 'info.json')

    def spn_rescue_status(self):
        """Whether surround audio is waiting on this computer because a make-room write did not finish: {waiting, songs, when}."""
        _d, wav, info = self._spn_rescue_paths()
        if not (os.path.isfile(wav) and os.path.isfile(info)):
            return {'waiting': False}
        try:
            with open(info, encoding='utf-8') as f:
                m = json.load(f)
            return {'waiting': True, 'songs': [e['title'] for e in m['files']], 'when': m.get('when', '')}
        except (OSError, ValueError, KeyError):
            return {'waiting': False}

    def spn_rescue_discard(self):
        shutil.rmtree(self._spn_rescue_paths()[0], ignore_errors=True)
        return {'ok': True}

    def _spn_rescue_save(self, files):
        d, wav, info = self._spn_rescue_paths()
        os.makedirs(d, exist_ok=True)
        with open(wav + '.part', 'wb') as f:
            f.write(lp2_wav(to_frames(build_payload(files))))
            f.flush()
            os.fsync(f.fileno())
        os.replace(wav + '.part', wav)
        with open(wav, 'rb') as f:                                     # read it back before anything is erased on the strength of it
            if [e['title'] for e, _ in parse_readback(f.read())] != [e['title'] for e, _ in files]:
                raise ValueError('the safety copy on this computer did not read back')
        with open(info + '.part', 'w', encoding='utf-8') as f:
            json.dump({'when': time.strftime('%d %B, %H:%M'), 'files': [{'title': e['title'], 'seconds': e['seconds']} for e, _ in files]}, f, ensure_ascii=False)
        os.replace(info + '.part', info)

    def _spn_write_checked(self, index, files, tell, events, check):
        """WRITES TO THE DISC. Appends `files` as a new data track and, when check is set, reads it back. Returns (seconds of the track as the disc has it, '') or (None, why not)."""
        frames = to_frames(build_payload(files))
        seconds = int(round(len(frames) / FRAME * 1024 / 44100))
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        src = os.path.join(SPATIAL_DIR, 'data-%s.atrac3.wav' % uuid.uuid4().hex[:8])
        name = 'the spatial audio'
        try:
            with open(src, 'wb') as f:
                f.write(lp2_wav(frames))
            with self._lock:
                before = self._run_helper('list', {}, helper=NETMD_HELPER)
            if 'error' in before:
                return None, before['error']
            n = before['result']['trackCount']
            tell('write', 0, len(frames), name)
            with self._lock:
                up = self._run_helper('upload_clone', {'append': True, 'tracks': [{'title': data_title(files), 'codec': 'LP2', 'file': src, 'kind': 'atrac3wav', 'seconds': seconds}]},
                                      events('write', name), helper=NETMD_HELPER)
            if 'error' in up:
                return None, 'The spatial audio could not be written: %s' % up['error']
            with self._lock:
                after = self._run_helper('list', {}, helper=NETMD_HELPER)
            last = None
            if 'result' in after:
                flat = sorted((t for g in after['result']['groups'] for t in g['tracks']), key=lambda t: t['index'])
                if len(flat) == n + 1 and is_data_track(flat[-1]):
                    last = flat[-1]
            if last is None:
                return None, 'The data track was sent, but the disc does not show it where it should be.'
            if check:
                tell('verify', 0, len(frames), name)
                back, err = self._spn_read(last['index'], self._spn_exploit(index), events('verify', name))
                if err or [e['sha256'] for e, _ in back] != [hashlib.sha256(b).hexdigest() for _, b in files]:
                    return None, 'The new data track did not read back correctly%s.' % (' (%s)' % err if err else '')
            return last['seconds'], ''
        finally:
            self._rm(src)

    def _spn_store_make_room(self, index, old, files, count, tell, events):
        """WRITES TO THE DISC, erasing first. Only reached when the user agreed. The surround (old and new) is saved on this computer and checked there before the
        old data track is erased, and that copy is deleted only after the new data track has read back identical."""
        safe = ' Your surround audio is safe on this computer: open “Add spatial audio to this disc” and press “Put it back on the disc”.'
        try:
            self._spn_rescue_save(files)
        except (OSError, ValueError) as exc:
            return {'error': 'A safety copy could not be made on this computer (%s), so nothing was erased or changed.' % exc, 'stored': 0}
        with self._lock:
            gone = self._run_helper('delete', {'indexes': [old['index']]}, helper=NETMD_HELPER)
        if 'error' in gone:
            self.spn_rescue_discard()
            return {'error': 'Room could not be made on the disc (%s), so nothing was changed.' % gone['error'], 'stored': 0}
        secs, err = self._spn_write_checked(index, files, tell, events, True)
        if err:
            return {'error': err + safe, 'stored': 0}
        self.spn_rescue_discard()
        self._spn_cache_write(secs, [dict(e, bytes=len(b), sha256=hashlib.sha256(b).hexdigest()) for e, b in files])
        res = self.load(index)
        if res.get('disc'):
            self._spn_keep(files)
        self._sp_log('spatial on a standard disc (room made first): %d stored, %d in the data track' % (count, len(files)))
        return {'ok': True, 'stored': count}

    def spn_rescue_restore(self, index):
        """WRITES TO THE DISC: puts back the surround audio that is waiting on this computer after a make-room write did not finish."""
        self._sp_state()
        st = self.spn_rescue_status()
        if not st['waiting']:
            return {'error': 'There is nothing waiting to be put back.'}
        if not self._is_netmd(index):
            return {'error': 'Put the standard MiniDisc it belongs to in the recorder first.'}
        if self._spn_stale_msg():
            return {'error': self._spn_stale_msg()}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.'}
        titles = {t['title'] for t in res['disc']['tracks']}
        if not titles & set(st['songs']):
            return {'error': 'This does not look like the disc it came from: none of its songs are here (%s). Put that disc in and try again.' % ', '.join(st['songs'][:4])}
        with open(self._spn_rescue_paths()[1], 'rb') as f:
            files = parse_readback(f.read())
        if self._spn:                                                  # a data track is here already: the one that failed, or a good one
            there, _err = self._spn_read(self._spn['index'], self._spn_exploit(index))
            if there is not None:
                if [e['sha256'] for e, _ in there] == [hashlib.sha256(b).hexdigest() for _, b in files]:
                    self.spn_rescue_discard()
                    return {'ok': True, 'songs': len(files)}           # it did get written after all
                return {'error': 'This disc already has surround on it that reads back fine, and it is not the same as the copy on this computer, so nothing was changed. Is it the right disc?'}
            if 'did not come back intact' not in _err and 'does not hold spatial audio' not in _err and 'came back empty' not in _err:
                return {'error': _err + ' Nothing was changed. Try again after reconnecting the recorder.'}
            with self._lock:                                           # it read, and what is in it is damaged: that is the failed write
                gone = self._run_helper('delete', {'indexes': [self._spn['index']]}, helper=NETMD_HELPER)
            if 'error' in gone:
                return {'error': 'The damaged track from the failed write could not be cleared (%s). Nothing else was changed.' % gone['error']}
        noop = lambda *a: None
        secs, err = self._spn_write_checked(index, files, noop, lambda step, name: (lambda m: None), True)
        if err:
            return {'error': err + ' The copy on this computer has been kept.'}
        self.spn_rescue_discard()
        self._spn_cache_write(secs, [dict(e, bytes=len(b), sha256=hashlib.sha256(b).hexdigest()) for e, b in files])
        res = self.load(index)
        if res.get('disc'):
            self._spn_keep(files)
        return {'ok': True, 'songs': len(files)}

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
        if job.get('makeRoom') and self.spn_rescue_status()['waiting']:
            return {'error': 'Surround from an earlier job is still waiting on this computer to be put back. Deal with that first. Nothing was erased.', 'stored': 0}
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
        if old and job.get('makeRoom'):
            with self._lock:
                ls = self._run_helper('list', {}, helper=NETMD_HELPER)
            if 'error' in ls:
                return {'error': ls['error'] + ' Nothing was erased.', 'stored': 0}
            free = ls['result']['left'] / UNITS_PER_SECOND
            if seconds / 2 + 15 > free:                                # there is no room beside the old one: this is what the user agreed to
                if seconds / 2 + 10 > free + old['seconds'] / 2:
                    return {'error': 'Even with the old surround out of the way this would not fit, so nothing was erased or changed. Try 5.1 or a lower quality.', 'stored': 0}
                return self._spn_store_make_room(index, old, files, count, tell, events)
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
