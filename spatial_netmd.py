"""Spatial (multichannel) audio on STANDARD MiniDiscs. SpatialNetMdMixin goes before spatial_disc.SpatialMixin in himd_app.Api and takes over for a standard disc.

A standard disc has no file system, so each song's spatial file travels inside an extra LP2 track of its own, called "Spatial data 5.1 245s 3f9a" (layout, the
song's length, part of the file's hash). Discs written by 0.70.x have one "Spatial data" track holding all the songs: the format is the same, so those are still
read, and are split into one per song the first time they have to be rewritten. An LP2 frame is two 192-byte sound units;
a unit that starts A0 00 00 00 tells the ATRAC3 decoder "no coefficients", so it plays as digital silence whatever the other 188 bytes hold (checked with
ffmpeg and on real Sony recorders, 2026-12-16). NEVER put data behind any other header: it decodes as very loud noise.

Those 188-byte payloads, joined, are:  "MDSPAT01", manifest length (uint32 LE), manifest (JSON: {files: [{title, seconds, bytes, sha256, ...}]}), then the
ordinary spatial files (spatial.py) back to back. Reading the track back needs a recorder that can send audio (the download patch, or an MZ-RH1).
Data tracks are hidden from the track list while they are the last tracks on the disc."""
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
    """The data track's name, with the surround layout when all its files share one. A track for one song also carries that song's length and a few characters
    of the file's hash: enough to say which song it belongs to before anything is read."""
    lays = {e.get('layout') or '' for e, _ in files}
    lay = lays.pop() if len(lays) == 1 else ''
    name = TITLE + (' ' + lay if re.fullmatch(r'[0-9]+(\.[0-9]+){1,2}', lay) else '')
    if len(files) == 1:
        name += ' %ds %s' % (int(files[0][0]['seconds']), hashlib.sha256(files[0][1]).hexdigest()[:4])
    return name


def title_facts(title):
    """(layout, song length) from a data track's name; the length is None for a track that may hold several songs."""
    m = re.match(r'(?: ([0-9]+(?:\.[0-9]+){1,2}))?(?: ([0-9]+)s [0-9a-f]{4})?$', str(title)[len(TITLE):])
    return (m.group(1) or '', int(m.group(2)) if m.group(2) else None) if m else ('', None)


def cache_key(d):
    """What this computer remembers a data track's contents under. A single-song name is particular to its contents; the older kind only has its length."""
    return '%d|%s' % (int(d['seconds']), d['title']) if title_facts(d['title'])[1] is not None else str(int(d['seconds']))


FROM_DISC = ('SP', 'LP2')                           # the recording modes whose tracks can be given a spatial version afterwards (stereo only)
NOT_THERE = 'There is no spatial version of this track on the disc.'
DAMAGED = ('did not come back intact', 'does not hold spatial audio', 'came back empty')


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


def match_originals(tracks, files):
    """{track number: path}: which chosen file is which track. Lengths must agree within 3 s and the titles be alike; a file whose title says
    nothing is taken only when it is the one file and the one track of that length (within 1 s)."""
    import disc_lookup

    def alike(a, b):
        return disc_lookup._same(disc_lookup._clean_track(a), disc_lookup._clean_track(b))

    pairs = []
    for t in tracks:
        for i, f in enumerate(files):
            off = abs(f['seconds'] - t['seconds'])
            if off > 3:
                continue
            score = alike(t['title'], f['title'])
            only = off <= 1 and sum(abs(x['seconds'] - t['seconds']) <= 1 for x in tracks) == 1 and sum(abs(x['seconds'] - t['seconds']) <= 1 for x in files) == 1
            if score >= 0.7 or only:
                pairs.append((-score, off, t['number'], i))
    out, used = {}, set()
    for _score, _off, number, i in sorted(pairs):
        if number not in out and i not in used:
            out[number] = files[i]['path']
            used.add(i)
    return out


def spatial_wanted(entry, tracks, gone):
    """Whether a spatial version still has a song once the tracks numbered in `gone` are deleted. Cautious about renames: a version with no title match
    is kept while a surviving track has its length."""
    left = [t for t in tracks if t['number'] not in gone]
    if any(same_song(entry, t) for t in left):
        return True
    owner = match(entry, tracks)
    if owner is not None:
        return owner['number'] not in gone
    return any(abs(t['seconds'] - int(entry.get('seconds') or -99)) <= 2 for t in left)


class SpatialNetMdMixin:
    _spn = None                          # the data tracks of the standard disc now showing: {'tracks': [{'index', 'number', 'title', 'seconds'}], 'seconds' (all), 'exploit', 'ok'}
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

    def _spn_cache_write(self, key, entries):
        d = self._spn_cache_read()
        d[str(key)] = entries
        os.makedirs(USER_DIR, exist_ok=True)
        with open(CACHE_FILE + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(CACHE_FILE + '.tmp', CACHE_FILE)

    def _spn_on_load(self, tracks, capable, exploit):
        """Called with the tracks of a standard disc as it loads. Hides the data tracks (those at the end) and marks the tracks that have a spatial version.
        Returns what the page is told about them, or None."""
        self._spn = None
        for t in tracks:
            t['spatial'] = None
        data = [{'index': t['number'] - 1, 'number': t['number'], 'title': t['title'], 'seconds': t['seconds']} for t in tracks if is_data_track(t)]
        if not data:
            return None
        self._spn = {'tracks': data, 'seconds': sum(d['seconds'] for d in data), 'exploit': exploit, 'ok': capable}
        sig = (tuple((d['title'], d['seconds']) for d in data), tuple((t['title'], t['seconds']) for t in tracks))
        if sig != self._spn_sig:
            self._spn_sig, self._album = sig, None
        hidden = 0
        while tracks and is_data_track(tracks[-1]):
            hidden += tracks.pop()['seconds']
        music = [t for t in tracks if not is_data_track(t)]
        if capable:
            cache, unknown = self._spn_cache_read(), []
            for d in data:
                known = cache.get(cache_key(d))
                if not known:
                    unknown.append(d)
                    continue
                for e in known:
                    t = match(e, music)
                    if t is not None:
                        self._spn_mark(t, e, d)
            for d in unknown:                                      # not read on this computer yet: offered by what the name says; the first play reads it
                layout, length = title_facts(d['title'])
                if length is None:
                    for t in music:
                        if not t['spatial'] and t['number'] < d['number'] and t['codec'].startswith(('SP', 'LP')):
                            self._spn_mark(t, {'layout': layout}, d)
                    continue
                t = next((t for t in music if not t['spatial'] and abs(t['seconds'] - length) <= 2), None)
                if t is not None:
                    self._spn_mark(t, {'layout': layout}, d)
        return {'seconds': self._spn['seconds'], 'hiddenSeconds': hidden, 'hidden': bool(hidden), 'readable': bool(capable), 'tracks': sum(1 for t in music if t['spatial'])}

    def _spn_mark(self, t, e, d):
        key = cache_key(d)
        ident = uuid.uuid5(uuid.NAMESPACE_URL, '%s|%s|%s|%s' % (key, t['title'], t['seconds'], e.get('sha256', ''))).hex[:16]
        t['spatial'] = {'file': 'MD' + ident, 'netmd': True, 'data': key, 'codec': e.get('codec') or 'opus', 'channels': e.get('channels', 0), 'layout': e.get('layout', ''),
                        'quality': e.get('quality', ''), 'bytes': int(e.get('bytes') or 0), 'sha': e.get('sha256', ''),
                        # seconds of LP2 its data takes on the disc, for the disc picture: its own track, or its share of an older track holding several songs
                        'room': d['seconds'] if title_facts(d['title'])[1] is not None else int(e.get('bytes') or 0) / BYTES_PER_SECOND}

    def _sp_pull_path(self, track):
        sp = track['spatial']
        if not sp.get('netmd'):
            return super()._sp_pull_path(track)
        ident = uuid.uuid5(uuid.NAMESPACE_URL, '%s|%s|%s' % (sp.get('data'), track['title'], track['seconds'])).hex[:16]
        return os.path.join(self._cast_dir(), 'spatial-md-%s.hms' % ident)

    def _spn_adopt_copy(self, track):
        """A copy of this spatial file is named after the song's title, so a rename would hide it and the disc would be read again. A copy with
        exactly the same content is given the new name instead."""
        sp, path = track['spatial'], self._sp_pull_path(track)
        if not sp.get('sha') or not sp.get('bytes') or os.path.exists(path):
            return
        try:
            folder = os.path.dirname(path)
            for name in os.listdir(folder):
                old = os.path.join(folder, name)
                if not (name.startswith('spatial-md-') and name.endswith('.hms')) or os.path.getsize(old) != sp['bytes']:
                    continue
                with open(old, 'rb') as f:
                    same = hashlib.sha256(f.read()).hexdigest() == sp['sha']
                if same:
                    os.replace(old, path)
                    return
        except OSError:
            pass                                                    # the disc is read instead

    def _spn_read(self, index, exploit, on_event=None):
        """Reads a data track off the disc. Returns ([(entry, bytes)], '') or (None, why not). Reads only."""
        if self._spn_stale is not None:
            if any((getattr(d, 'bus', None), getattr(d, 'address', None)) == self._spn_stale for d in self._devices):
                return None, 'The recorder needs a moment with the disc first: unplug the USB cable, take the disc out and put it back in, then plug it in again and press rescan.'
            self._spn_stale = None
        os.makedirs(self._play_dir, exist_ok=True)
        base = os.path.join(self._play_dir, 'spdata-' + uuid.uuid4().hex[:8])
        try:
            with self._lock:
                res = self._run_helper('fetch', {'index': int(index), 'out': base, 'exploit': bool(exploit), 'raw': True}, on_event, helper=NETMD_HELPER)
            if 'error' in res:
                return None, res['error']
            with open(res['result']['file'], 'rb') as f:
                got = f.read()
            try:
                return parse_readback(got), ''
            except (ValueError, KeyError, spatial.SpatialError) as exc:
                self._spn_evidence('readback.atrac3.wav', got)
                raise ValueError(str(exc))
        except (OSError, ValueError, KeyError, spatial.SpatialError) as exc:
            return None, 'The spatial audio could not be read from the disc: %s' % exc
        finally:
            for ext in ('.atrac3.wav', '.aea'):
                self._rm(base + ext)

    def _spn_evidence(self, name, data):
        """Keeps the two sides of a failed check in the program's folder (spatial-failed), the newest only."""
        try:
            os.makedirs(os.path.join(USER_DIR, 'spatial-failed'), exist_ok=True)
            with open(os.path.join(USER_DIR, 'spatial-failed', name), 'wb') as f:
                f.write(data)
        except OSError:
            pass

    def _spn_keep(self, files, d):
        """Puts spatial files that were just read from (or written to) the data track `d` where the player looks for them."""
        for e, data in files:
            t = match(e, self._tracks or [])
            if t is None:
                continue
            self._spn_mark(t, e, d)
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

    def _spn_start(self, spn):
        job = {'sig': (self._spn_sig, spn['index']), 'cond': threading.Condition(), 'proc': None, 'finished': False, 'stop': False, 'error': '', 'got': 0, 'ends': {}}

        def on_event(m):
            if job['proc'] is None:
                job['proc'] = self._proc
            if m.get('event') == 'progress':
                job['got'] = m.get('done') or job['got']

        def work():
            os.makedirs(self._play_dir, exist_ok=True)
            out = os.path.join(self._play_dir, 'spstream-%s.atrac3.wav' % uuid.uuid4().hex[:8])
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
                            self._spn_keep(ready, spn)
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
                    self._spn_cache_write(cache_key(spn), state['entries'])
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

    def _spn_pull_streamed(self, track, have, d):
        """Waits until this song's spatial file has arrived. Returns (path, ''), ('', why not), or None to fall back to reading the whole data track first."""
        with self._spn_lock:
            job = self._spn_job
            if job is None or job['finished'] or job['sig'] != (self._spn_sig, d['index']):
                if have():
                    return have(), ''
                if job is not None and not job['finished']:            # a read for another song is still going: stop it rather than wait behind it
                    job['stop'] = True
                    try:
                        job['proc'].stdin.write('stop\n')
                        job['proc'].stdin.flush()
                    except (OSError, ValueError, AttributeError):
                        pass
                job = self._spn_start(d)
        while True:
            p = have()
            if p:
                return p, ''
            if job['finished']:
                err = job['error']
                if not err:
                    return '', NOT_THERE
                if err.startswith('bad: ') or 'Unknown command' in err:
                    self.log('spatial: reading as it arrives did not work (%s); reading the whole track first instead' % err)
                    return None
                return '', err
            total = job['ends'].get(track['title']) or 0
            self._sp_say(phase='read', name=track['title'], done=min(job['got'], total) if total else 0, total=total)
            with job['cond']:
                job['cond'].wait(1.0)

    def _spn_candidates(self, track):
        """The data tracks that may hold this song's spatial file, the likeliest first."""
        data = (self._spn or {}).get('tracks') or []
        first = [d for d in data if cache_key(d) == track['spatial'].get('data')]
        same = [d for d in data if d not in first and title_facts(d['title'])[1] is not None and abs(title_facts(d['title'])[1] - track['seconds']) <= 2]
        return first + same

    def _spatial_pull_inner(self, track, raw=False):
        if not track['spatial'].get('netmd'):
            return super()._spatial_pull_inner(track, raw)

        def have():
            sp = track['spatial']
            p = self._sp_pull_path(track)
            return p if os.path.exists(p) and os.path.getsize(p) > 24 and (not sp['bytes'] or os.path.getsize(p) == sp['bytes']) else ''
        self._spn_adopt_copy(track)
        if have():
            return have(), ''
        if raw or not self._spn or not self._spn['ok']:
            return '', 'busy' if raw else 'This recorder cannot read the spatial audio back.'
        for d in self._spn_candidates(track):
            # The read-as-it-arrives goes through the download patch. A recorder that sends tracks back by itself (MZ-RH1) takes the whole read below.
            if sys.platform == 'win32' and self._spn['exploit']:       # the Mac's background service does not run the streaming read
                got = self._spn_pull_streamed(track, have, d)
                if got is not None:
                    if got[0]:
                        track['spatial']['bytes'] = os.path.getsize(got[0])
                    if got[1] == NOT_THERE:
                        continue                                       # another song of the same length: try the next
                    return got
            with self._spn_lock:
                if have():
                    return have(), ''
                self._sp_say(phase='read', name=track['title'], done=0, total=0)
                for attempt in (1, 2):                          # a read can come back with small gaps that a second one does not have
                    files, err = self._spn_read(d['index'], self._spn['exploit'],
                                                lambda m: self._sp_say(phase='read', name=track['title'], done=m.get('done'), total=m.get('total')) if m.get('event') == 'progress' else None)
                    if not (err and 'did not come back intact' in err):
                        break
                    self.log('spatial: read %d from the disc was damaged (%s)' % (attempt, err))
                if err:
                    return '', err
                self._spn_cache_write(cache_key(d), [e for e, _ in files])
                self._spn_keep(files, d)
                mine = next((e for e, _ in files if match(e, [track])), None)
                if mine is None:
                    continue
                track['spatial']['bytes'] = int(mine['bytes'])
                return (have(), '') if have() else ('', 'The spatial file could not be saved on this computer.')
        return '', NOT_THERE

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
               for t in tracks if not t['spatial'] and t['codec'] in FROM_DISC]
        self._spn_originals = {}                             # track number -> the original file chosen for it
        self._spn_free = res['disc']['free'] / UNITS_PER_SECOND
        room = max(0, int((self._spn_free - 15) * 2 * BYTES_PER_SECOND * 0.98))          # each song gets a track of its own: what is there stays where it is
        self._spn_room = room
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        return {'tracks': fit, 'have': sum(1 for t in tracks if t['spatial']), 'low': sum(1 for t in tracks if not t['spatial'] and t['codec'] not in FROM_DISC),
                'free': room, 'pcFree': shutil.disk_usage(SPATIAL_DIR).free, 'rates': self.spatial_rates()['rates'], 'netmd': True, 'hasData': False}

    def spn_originals_pick(self):
        """Read-only: asks for the original files of tracks on the standard disc and matches them to the tracks by title and length, so the spatial
        versions are made from them instead of from the disc's sound. Returns {files: {track number: file name}, unused} or {cancelled}."""
        import webview
        kind = getattr(getattr(webview, 'FileDialog', None), 'OPEN', None) or webview.OPEN_DIALOG
        paths = self._window.create_file_dialog(kind, allow_multiple=True, file_types=('Audio files (*.wav;*.flac;*.mp3;*.m4a;*.ogg;*.opus;*.aac;*.wma)', 'All files (*.*)'))
        if not paths:
            return {'cancelled': True}
        with self._lock:
            plan = self._run_helper('plan', {'files': list(paths)}, helper=NETMD_HELPER)
        if 'error' in plan:
            return {'error': plan['error']}
        files = []
        for f in plan['result']['files']:
            if f.get('error'):
                continue
            info = spatial.probe(f['path'])
            if 'error' in info or info.get('channels') != 2:
                continue
            files.append({'path': f['path'], 'title': f.get('title') or os.path.splitext(os.path.basename(f['path']))[0], 'seconds': float(f.get('seconds') or 0)})
        tracks = [t for t in (self._tracks or []) if not t.get('spatial') and t['codec'] in FROM_DISC]
        self._spn_originals = match_originals(tracks, files)
        return {'files': {n: os.path.basename(p) for n, p in self._spn_originals.items()}, 'unused': len(paths) - len(self._spn_originals)}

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
        if not track or track.get('spatial') or track['codec'] not in FROM_DISC:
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
            src = self._spn_originals.get(int(number))
            if src and not os.path.isfile(src):
                return {'error': 'The original file chosen for this track is no longer there: %s' % src}
            if not src:                                   # no original file chosen: the track is read back from the disc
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
                'already': 0,
                'pcFree': shutil.disk_usage(SPATIAL_DIR).free, 'rates': self.spatial_rates()['rates']}

    def spn_add_make(self, path, title, mode, codec, quality, method, k=0, count=1, premade=''):
        """Makes the surround version of one file from the PC, from the file itself. WRITES NOTHING TO THE DISC.
        `premade`: a surround file already made for this stereo file (Rip LP), stored as it is instead of making one."""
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
            layout = mode
            if premade:
                made = spatial.probe(premade)
                if 'error' in made or not made.get('spatial'):
                    return {'error': made.get('error') or 'The surround file of this track has no surround channels.'}
                up, layout = premade, made['layout']
            elif method == 'smart':
                self._smart_run(path, up, mode, lambda st, fr: (self._sp_say(phase='prepare', file=k, count=count, step='smart', detail=st, frac=fr, name=title), gate.is_set()), gate)
            else:
                spatial.upmix(path, up, mode, 'auto')
            if gate.is_set():
                return {'cancelled': True}
            self._sp_say(phase='prepare', file=k, count=count, step='spatial', name=title)
            r = spatial.encode(up, hms, codec, quality, layout, title, cancel=gate)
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
            res = self.load(index)
            if 'error' in res or not res.get('disc'):
                return {'error': res.get('error') or 'Could not read the disc.', 'added': 0, 'stored': 0}
            need = sum(p['seconds'] for p in job['parts']) / SONG_FORMATS[fmt] + job['bytes'] / (2 * BYTES_PER_SECOND * 0.98) + 2 * len(job['parts']) + 15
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
        new_songs: those songs are also still to be written. Returns {ok, makeRoom, text}. Reads nothing."""
        ch = {'5.1': 6, '7.1': 8}.get(mode, 8)
        kbps = spatial.OPUS_KBPS.get(quality, spatial.OPUS_KBPS['high']) * ch / 12
        music = sum(float(x) for x in seconds)
        songs = music / SONG_FORMATS.get(fmt, 1) if new_songs else 0
        data = music * kbps * 125 * 1.06 / (2 * BYTES_PER_SECOND * 0.98) + 2 * len(seconds)          # seconds of SP the new data tracks take, with a margin
        free = self._spn_free
        need = songs + data + 15
        mins = lambda s: int(-(-s // 60))
        if need <= free:
            return {'ok': True, 'makeRoom': False, 'text': 'It fits: about %d minutes of the disc are needed, and %d are free.' % (mins(need), int(free // 60))}
        if songs + 15 > free:
            return {'ok': False, 'makeRoom': False, 'text': 'These songs do not fit on the disc even without their surround: in %s they need about %d minutes of it and %d are free. Untick a song%s.' % (fmt.upper(), mins(songs + 15), int(free // 60), '' if fmt == 'lp4' else ' or choose a longer-playing format')}
        over = need - free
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

    def _spn_list(self):
        """The disc's tracks as they are now, in order, and the free units: (tracks, left, '') or (None, 0, why not)."""
        with self._lock:
            ls = self._run_helper('list', {}, helper=NETMD_HELPER)
        if 'error' in ls:
            return None, 0, ls['error']
        return sorted((t for g in ls['result']['groups'] for t in g['tracks']), key=lambda t: t['index']), ls['result'].get('left', 0), ''

    def _spn_erase(self, indexes):
        with self._lock:
            self._drop_cache()
            return self._run_helper('delete', {'indexes': sorted(indexes)}, helper=NETMD_HELPER)

    def _spn_erased(self, index):
        dev = self._devices[int(index)]
        self._spn_stale = (getattr(dev, 'bus', None), getattr(dev, 'address', None))

    def _spn_order(self, index):
        """WRITES TO THE DISC (order only). Songs that landed after the data tracks are moved in front of them, so the data stays at the end. Not essential:
        a move that cannot be made (track groups after that point) leaves the order as it is."""
        tracks, _left, err = self._spn_list()
        if err:
            return
        first = next((t['index'] for t in tracks if is_data_track(t)), None)
        if first is None:
            return
        for k, t in enumerate([t for t in tracks if t['index'] > first and not is_data_track(t)]):
            with self._lock:
                self._drop_cache()
                res = self._run_helper('move', {'from': t['index'], 'to': first + k}, helper=NETMD_HELPER)
            if 'error' in res:
                self._sp_log('spatial: "%s" stays after the data tracks: %s' % (t.get('title'), res['error']))
                return

    def _spn_write_songs(self, index, files, tell, events, check):
        """WRITES TO THE DISC. Appends one data track for each of `files` and, when check is set, reads each back. A track that reads back wrong is erased
        again (it is only the one just written). Returns (the entries that are safely on the disc, as [(file, data track)], '' or why some are not)."""
        os.makedirs(SPATIAL_DIR, exist_ok=True)
        specs, sources, total = [], [], 0
        try:
            for f in files:
                frames = to_frames(build_payload([f]))
                src = os.path.join(SPATIAL_DIR, 'data-%s.atrac3.wav' % uuid.uuid4().hex[:8])
                sources.append(src)
                with open(src, 'wb') as out:
                    out.write(lp2_wav(frames))
                total += len(frames)
                specs.append({'title': data_title([f]), 'codec': 'LP2', 'file': src, 'kind': 'atrac3wav', 'seconds': int(round(len(frames) / FRAME * 1024 / 44100))})
            before, _left, err = self._spn_list()
            if err:
                return [], err
            n, count = len(before), len(files)

            def progress(step):                                    # one bar for all the tracks of a step
                def cb(m):
                    if m.get('event') == 'progress' and m.get('total'):
                        tell(step, int(1000 * (m.get('file', 0) + m['done'] / m['total']) / count), 1000, 'the spatial audio')
                return cb
            tell('write', 0, total, 'the spatial audio')
            with self._lock:
                up = self._run_helper('upload_clone', {'append': True, 'tracks': specs}, progress('write'), helper=NETMD_HELPER)
            after, _left, err = self._spn_list()
            if err:
                return [], 'The disc could not be read after writing: %s' % err
            landed = []
            for k, t in enumerate(after[n:n + count]):
                if is_data_track(t) and t['title'] == specs[k]['title']:
                    landed.append((files[k], {'index': t['index'], 'title': t['title'], 'seconds': t['seconds']}))
            why = ''
            if 'error' in up:
                why = 'The spatial audio could not all be written: %s' % up['error']
            elif len(landed) < count:
                why = 'The disc does not show all the data tracks where they should be. Press rescan and have a look at the track list.'
            good, bad = [], []
            for k, (f, d) in enumerate(landed):
                if check:
                    def verifying(m, k=k):
                        if m.get('event') == 'progress' and m.get('total'):
                            tell('verify', int(1000 * (k + m['done'] / m['total']) / len(landed)), 1000, 'the spatial audio')
                    tell('verify', int(1000 * k / len(landed)), 1000, 'the spatial audio')
                    want = [hashlib.sha256(f[1]).hexdigest()]
                    for attempt in (1, 2):                             # a second read tells a bad read from a bad write
                        back, err = self._spn_read(d['index'], self._spn_exploit(index), verifying)
                        if not err and [e['sha256'] for e, _ in back] == want:
                            if attempt == 2:
                                self._sp_log('spatial check: "%s" read correctly the second time' % f[0]['title'])
                            break
                        self._sp_log('ERROR spatial check, read %d of "%s" (track %d, %ds): %s' % (attempt, f[0]['title'], d['index'] + 1, d['seconds'], err or 'read, but not the file that was sent'))
                        if err and not any(x in err for x in DAMAGED):
                            break
                    if err and not any(x in err for x in DAMAGED):     # could not be checked: that says nothing against the track, so it stays
                        why = why or '%s The data track for "%s" is on the disc but has not been checked.' % (err, f[0]['title'])
                        continue
                    if err or [e['sha256'] for e, _ in back] != want:
                        self._spn_evidence('sent.atrac3.wav', lp2_wav(to_frames(build_payload([f]))))
                        bad.append(d)
                        why = why or 'The data track for "%s" did not read back correctly, so it has been erased again.' % f[0]['title']
                        continue
                good.append((f, d))
            if bad:
                gone = self._spn_erase([d['index'] for d in bad])
                if 'error' in gone:
                    why = 'A data track did not read back correctly and could not be erased (%s). Delete it from the track list.' % gone['error']
                else:
                    self._spn_erased(index)
                    for _f, d in good:                             # the tracks after an erased one move up
                        d['index'] -= sum(1 for b in bad if b['index'] < d['index'])
            for f, d in good:
                self._spn_cache_write(cache_key(d), [dict(f[0], bytes=len(f[1]), sha256=hashlib.sha256(f[1]).hexdigest())])
            return good, why
        finally:
            for src in sources:
                self._rm(src)

    def _spn_show(self, index, written):
        """Reads the disc again and puts the files just written where the player looks for them."""
        if self.load(index).get('disc'):
            for f, d in written:
                self._spn_keep([f], d)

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
        there, damaged = set(), []
        for d in (self._spn or {}).get('tracks') or []:                  # what did get written before it stopped
            have, err = self._spn_read(d['index'], self._spn_exploit(index))
            if have is not None:
                there.update(e['sha256'] for e, _ in have)
            elif any(x in err for x in DAMAGED):
                damaged.append(d['index'])
            else:
                return {'error': err + ' Nothing was changed. Try again after reconnecting the recorder.'}
        missing = [f for f in files if hashlib.sha256(f[1]).hexdigest() not in there]
        if damaged:
            gone = self._spn_erase(damaged)
            if 'error' in gone:
                return {'error': 'The damaged track from the failed write could not be cleared (%s). Nothing else was changed.' % gone['error']}
        if missing:
            written, why = self._spn_write_songs(index, missing, lambda *a: None, None, True)
            if why or len(written) != len(missing):
                return {'error': (why or 'Not everything was written.') + ' The copy on this computer has been kept.'}
            self._spn_show(index, written)
        self.spn_rescue_discard()
        return {'ok': True, 'songs': len(files)}

    # -- taking a deleted song's spatial audio off the disc ---------------------------------------------------------------
    def spn_delete_info(self, numbers=()):
        """Changes nothing. For the delete window: {has, removing, keeping, orphans, rewrite, mayNeedRoom} for these 1-based track numbers. rewrite: an older
        data track that holds several songs has to be read and written again."""
        if not self._spn or not self._spn.get('ok'):
            return {'has': False}
        gone = {int(n) for n in numbers}
        tracks = self._tracks or []
        _list, left, _err = self._spn_list()
        removing = sum(1 for t in tracks if t.get('spatial') and t['number'] in gone)
        keeping = sum(1 for t in tracks if t.get('spatial') and t['number'] not in gone)
        cache, orphans, several = self._spn_cache_read(), 0, []
        for d in self._spn['tracks']:
            length = title_facts(d['title'])[1]
            if length is None:
                several.append(d)
                orphans += sum(1 for e in cache.get(cache_key(d)) or [] if not spatial_wanted(e, tracks, set()))
            elif not any(abs(t['seconds'] - length) <= 2 for t in tracks):
                orphans += 1
        rewrite = bool(several and removing and keeping)
        estimate = sum(d['seconds'] for d in several) * keeping / max(1, keeping + removing)
        return {'has': True, 'removing': removing, 'keeping': keeping, 'orphans': orphans, 'rewrite': rewrite,
                'mayNeedRoom': rewrite and estimate / 2 + 30 > left / UNITS_PER_SECOND}

    def spn_tidy(self, index, numbers=(), make_room=False):
        """WRITES TO THE DISC. Deletes the songs numbered (1-based; none: tidy only) together with their spatial audio. A song's own data track is simply
        erased with it. An older track holding several songs is read, and those staying are written (one track each) and checked BEFORE anything is erased;
        only with make_room (the user agreed) is it erased first, behind a copy on this computer. Returns {ok, deleted, removed, kept, reinsert} or {error}."""
        self._sp_state()
        try:
            return self._spn_tidy(index, {int(n) for n in numbers}, bool(make_room))
        except Exception as exc:
            self._sp_log('ERROR tidying spatial on a standard disc: %s: %s' % (type(exc).__name__, exc))
            return {'error': 'The spatial audio could not be tidied: %s' % exc}

    def _spn_tidy(self, index, gone, make_room):
        if not self._is_netmd(index):
            return {'error': 'This is for a standard MiniDisc.'}
        if self.spn_rescue_status()['waiting']:
            return {'error': 'Spatial audio from an earlier job is still waiting on this computer to be put back. Deal with that first. Nothing was changed.'}
        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.'}
        if res['disc'].get('writeProtected'):
            return {'error': 'The disc is write-protected.'}
        if not self._spn or not self._spn.get('ok'):
            return {'error': 'There is no spatial audio on this disc that this recorder can read. Nothing was changed.'}
        data = list(self._spn['tracks'])
        music = [t for t in res['disc']['tracks'] if not is_data_track(t)]
        victims = [t for t in music if t['number'] in gone]
        if len(victims) != len(gone):
            return {'error': 'The disc has changed since the list was shown. Nothing was changed.'}
        left = [t for t in music if t['number'] not in gone]

        def tell(step, done, total, name):
            self._sp_say(phase='store', step=step, n=0, count=1, name=name, done=done, total=total)

        def events(step, name):
            def cb(m):
                if m.get('event') == 'progress':
                    tell(step, m.get('done', 0), m.get('total', 0), name)
            return cb

        cache = self._spn_cache_read()
        old, rewrite, removed, kept = [], [], 0, 0                     # data tracks to erase, files to write again, versions dropped and left
        for d in data:
            length = title_facts(d['title'])[1]
            known = cache.get(cache_key(d))
            if length is not None:
                if not any(abs(t['seconds'] - length) <= 2 for t in left):
                    old.append(d)                                      # no song of that length stays: nothing can want it
                    removed += 1
                    continue
                if not any(abs(t['seconds'] - length) <= 2 for t in victims):
                    kept += 1
                    continue
                entries, files = known, None
            else:                                                      # the older kind is only remembered by its length: trusted only when every song in it is going
                entries = known if known and victims and all(any(same_song(e, t) for t in victims) and not spatial_wanted(e, music, gone) for e in known) else None
                files = None
            if entries is None:
                files, err = self._spn_read(d['index'], self._spn_exploit(index), events('read', 'the spatial audio'))
                if err:
                    return {'error': err + ' Nothing was changed.'}
                entries = [e for e, _ in files]
            wanted = [e for e in entries if spatial_wanted(e, music, gone)]
            if len(wanted) == len(entries):
                kept += len(entries)
                continue
            old.append(d)
            removed += len(entries) - len(wanted)
            if wanted:                                                 # only an older track can be in two minds, and it was read above
                rewrite += [(e, b) for e, b in files if spatial_wanted(e, music, gone)]

        songs = [t['number'] - 1 for t in victims]
        indexes = songs + [d['index'] for d in old]

        def drop_copies():
            for t in victims:
                try:
                    self._drop_copy(t['title'], t['seconds'])
                except OSError:
                    pass

        def finish(written):
            drop_copies()
            if old:
                self._spn_erased(index)
            self._spn_show(index, written)
            self._sp_log('spatial tidy on a standard disc: %d songs deleted, %d spatial removed, %d kept, %d rewritten' % (len(victims), removed, kept + len(rewrite), len(written)))
            return {'ok': True, 'deleted': len(victims), 'removed': removed, 'kept': kept + len(rewrite), 'reinsert': bool(old)}

        if not rewrite:
            if indexes:
                done = self._spn_erase(indexes)
                if 'error' in done:
                    return {'error': 'The songs could not be deleted: %s' % done['error']}
            return finish([])

        seconds = sum(len(to_frames(build_payload([f]))) / FRAME * 1024 / 44100 for f in rewrite)
        _list, units, err = self._spn_list()
        if err:
            return {'error': err + ' Nothing was changed.'}
        free = units / UNITS_PER_SECOND
        spare = 2 * len(rewrite) + 15
        if seconds / 2 + spare <= free:                                # beside the old one: nothing is erased until the new ones have read back identical
            written, why = self._spn_write_songs(index, rewrite, tell, events, True)
            if why or len(written) != len(rewrite):
                if written:
                    undo = self._spn_erase([d['index'] for _f, d in written])
                    if 'error' not in undo:
                        self._spn_erased(index)
                return {'error': (why or 'Not everything was written.') + ' Nothing was deleted: your songs and the spatial audio that was on the disc are as they were.'}
            done = self._spn_erase(indexes)
            if 'error' in done:
                return {'error': 'The new spatial audio is on the disc and checked, but the songs and the older “Spatial data” track could not be erased (%s).' % done['error']}
            for _f, d in written:
                d['index'] -= sum(1 for i in indexes if i < d['index'])
            return finish(written)

        freed = sum(d['seconds'] for d in old) / 2 + sum(t['seconds'] / SONG_FORMATS.get(t['codec'].split()[0].lower(), 1) for t in victims)
        if not make_room:
            return {'error': 'There is not room for the old and new spatial audio side by side, so nothing was changed.', 'needRoom': True}
        if seconds / 2 + spare > free + freed:
            return {'error': 'Even with the old spatial audio out of the way this would not fit, so nothing was changed.'}
        try:
            self._spn_rescue_save(rewrite)
        except (OSError, ValueError) as exc:
            return {'error': 'A safety copy could not be made on this computer (%s), so nothing was erased or changed.' % exc}
        done = self._spn_erase(indexes)
        if 'error' in done:
            self.spn_rescue_discard()
            return {'error': 'Room could not be made on the disc (%s), so nothing was changed.' % done['error']}
        written, why = self._spn_write_songs(index, rewrite, tell, events, True)
        if why or len(written) != len(rewrite):
            return {'error': (why or 'Not everything was written.') + ' Your spatial audio is safe on this computer: open “Add spatial audio to this disc” and press “Put it back on the disc”.'}
        self.spn_rescue_discard()
        return finish(written)

    def spn_collect(self, index, folder, cancelled=lambda: False):
        """READS ONLY. Puts every spatial version on this standard disc into `folder`, for Convert to Hi-MD: from the copies this computer already holds
        where they match byte for byte, otherwise off the disc. Returns (items, '' or why not all of them could be had, whether the patch was used).
        items: {number (of the track on this disc), file, bytes, sha256, codec, channels, layout, quality}."""
        self._sp_state()
        if not self._spn:
            return [], '', False
        music = [t for t in self._tracks if not is_data_track(t)]
        data, cache = list(self._spn['tracks']), self._spn_cache_read()
        items, used = {}, False
        os.makedirs(folder, exist_ok=True)
        for k, d in enumerate(data):
            if cancelled():
                break
            key, got = cache_key(d), []
            for e in cache.get(key) or []:
                t = match(e, music)
                if t is None:
                    continue                                       # left behind by a deleted song: not carried across
                path = self._sp_pull_path(dict(t, spatial={'netmd': True, 'data': key}))
                try:
                    with open(path, 'rb') as f:
                        b = f.read()
                except OSError:
                    b = b''
                if hashlib.sha256(b).hexdigest() != e.get('sha256'):
                    got = None
                    break
                got.append((e, b))
            if got is None or not cache.get(key):
                if not self._spn.get('ok'):
                    return [], 'This recorder cannot read the spatial audio back from a standard disc.', used
                exploit = self._spn_exploit(index)
                got, err = self._spn_read(d['index'], exploit, lambda m, k=k: self._sp_say(phase='convert', n=k, count=len(data), done=m.get('done', 0), total=m.get('total', 0))
                                          if m.get('event') == 'progress' else None)
                if err:
                    return [], err, used
                used = used or exploit
                self._spn_cache_write(key, [e for e, _ in got])
                self._spn_keep(got, d)
            for e, b in got:
                t = match(e, music)
                if t is None or t['number'] in items:
                    continue
                name = 'sp%03d.hms' % t['number']
                with open(os.path.join(folder, name), 'wb') as f:
                    f.write(b)
                info, _ = spatial.unpack(b)
                items[t['number']] = {'number': t['number'], 'file': name, 'bytes': len(b), 'sha256': hashlib.sha256(b).hexdigest(), 'codec': info['codec'],
                                      'channels': info['channels'], 'layout': info.get('layout') or e.get('layout', ''), 'quality': info.get('quality', '')}
        return [items[n] for n in sorted(items)], '', used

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

        res = self.load(index)
        if 'error' in res or not res.get('disc'):
            return {'error': res.get('error') or 'Could not read the disc.', 'stored': 0}
        music = [t for t in res['disc']['tracks'] if not is_data_track(t)]
        for p in parts:
            if match(p, music) is None:
                return {'error': 'The disc has changed since the list was shown. Nothing was written.', 'stored': 0}
        self._spn_order(index)
        files = []
        for p in parts:
            with open(p['hms'], 'rb') as f:
                data = f.read()
            info, _ = spatial.unpack(data)
            files.append(({'title': p['title'], 'seconds': p['seconds'], 'codec': info['codec'], 'channels': info['channels'], 'layout': info.get('layout', ''),
                           'quality': info.get('quality', '')}, data))
        check = not job.get('skipCheck')                              # the window's tick box decides; it starts as the setting says
        stale = bool(self._spn_stale_msg())
        unchecked = check and stale                                   # after an erase, a read can freeze the recorder until the disc is put back in: write, do not read back
        check = check and not unchecked
        written, why = self._spn_write_songs(index, files, tell, None, check)
        self._spn_show(index, written)
        self._sp_log('spatial on a standard disc: %d of %d data tracks written' % (len(written), count))
        more = dict({'reinsert': True}, **({'unchecked': True} if unchecked else {})) if stale and written else {}
        if why:
            return dict({'error': why, 'stored': len(written)}, **more)
        return dict({'ok': True, 'stored': len(written)}, **more)
