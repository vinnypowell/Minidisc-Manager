"""EXPERIMENTAL: a MiniDisc deck behind a Sony PCLK-MN10 / MN10A box (MDS-PC3). PcLinkMixin is mixed into himd_app.Api; ui/pclink.js is its window.

The box passes short messages to the deck (USB 054C:0034, bulk) and is also an ordinary sound card feeding the deck's digital input.
Proven on a real MDS-PC3 (2026-12-17): device name, disc and track names (48, writing 97 and 98), play, stop, pause, resume and recording (07).
NOT yet confirmed: the track mark made by pausing between two recorded files.
Recording uses the Windows sound system, so it is Windows only.
There is no way here to erase, delete, move, combine, divide, eject or power off: send() refuses every message that is not in allowed().

Everything is logged: every message both ways with the time, every button pressed, every decision, every error."""
import collections
import ctypes
import datetime
import json
import os
import platform
import subprocess
import sys
import threading
import time
import traceback

from mdm_paths import HERE, USER_DIR

TITLE = 'PC Link (experimental)'
VID, PID = 0x054C, 0x0034
LOG_FILE = os.path.join(USER_DIR, 'pclink-log.txt')
HELLO = bytes([0x00, 0x60, 0x00])
SIMPLE = {'play': 0x00, 'stop': 0x01, 'pause': 0x02, 'resume': 0x03, 'recpause': 0x07, 'next': 0x08, 'previous': 0x09}
STATES = {0x10: 'stopped', 0x11: 'playing', 0x12: 'paused', 0x13: 'ejected or no disc', 0x14: 'reading the disc', 0x15: 'recording', 0x16: 'record paused'}          # 15 and 16 seen on an MDS-PC3
PART = 16
NOWIN = 0x08000000 if sys.platform == 'win32' else 0


def frame(*body):
    """A message to the MiniDisc part of the deck: length (not counting itself), 00, 60, b0, then the command."""
    return bytes([len(body) + 3, 0x00, 0x60, 0xB0, *body])


def q_name(track, part):
    return frame(0x48, 0, 0, track, 0, part)


def q_room(track):
    return frame(0x97, 0, 0, track, 0)


def play_track(track):
    return frame(0x50, 0, 0, track, 0)


def name_messages(track, text):
    return [frame(0x98, 0, 0, track, 0, n + 1, *text[n * PART:(n + 1) * PART].ljust(PART, b'\0')) for n in range(len(text) // PART + 1)]


QUERIES = [frame(0x6A), frame(0x54, 0x00, 0x01), frame(0x0F), frame(0x22)]


def allowed(msg):
    if msg == HELLO or msg in QUERIES or msg in [frame(c) for c in SIMPLE.values()]:
        return True
    if len(msg) < 9 or msg[0] != len(msg) - 1 or msg[1:4] != b'\x00\x60\xb0' or msg[5:7] != b'\0\0':
        return False
    cmd = msg[4]
    if cmd in (0x97, 0x50):
        return len(msg) == 9 and msg[8] == 0
    if cmd == 0x48:
        return len(msg) == 10 and msg[8] == 0
    return cmd == 0x98 and len(msg) == 26 and msg[8] == 0 and 1 <= msg[9] <= 8


def clean_name(text):
    """A name the deck will take: its own characters only (no [ \\ ] ^ { | } ~), plain letters for accented ones."""
    import unicodedata
    swap = {'[': '(', ']': ')', '{': '(', '}': ')', '|': '/', '\\': '/', '~': '-', '^': '', '’': "'", '–': '-', '—': '-', '“': '"', '”': '"'}
    out = []
    for ch in str(text or ''):
        ch = swap.get(ch, ch)
        for c in unicodedata.normalize('NFKD', ch):
            if ' ' <= c <= 'Z' or '_' <= c <= 'z':
                out.append(c)
    return ''.join(out).strip()[:96]


class Log:
    lock = threading.Lock()

    def __init__(self):
        self.t0 = time.time()

    def __call__(self, text):
        line = '%s +%8.3f  %s' % (datetime.datetime.now().strftime('%m-%d %H:%M:%S.%f')[:-3], time.time() - self.t0, text)
        with self.lock:
            try:
                os.makedirs(USER_DIR, exist_ok=True)
                if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > 8 * 1024 * 1024:
                    os.replace(LOG_FILE, LOG_FILE + '.old')
                with open(LOG_FILE, 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
            except OSError:
                pass


class Link:
    """The open box: a reader thread collects everything the deck says; send() writes one allowed message and can wait for its reply."""

    def __init__(self, write, read, close, log):
        self._write, self._read, self._close, self.log = write, read, close, log
        self.messages = collections.deque(maxlen=400)
        self.seq, self.cond, self.alive = 0, threading.Condition(), True
        self.status = {'track': 0, 'state': None, 'raw': '', 'display': '', 'name': '', 'last': 0}
        self.wlock = threading.Lock()
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self):
        fails = 0
        while self.alive:
            try:
                data = bytes(self._read())
                fails = 0
            except Exception as exc:
                fails += 1
                self.log('USB read error %d: %s: %s' % (fails, type(exc).__name__, exc))
                if fails >= 8:
                    self.alive = False
                    self.log('USB: giving up reading; the box was probably unplugged')
                time.sleep(0.5)
                continue
            if not data:
                time.sleep(0.01)
                continue
            text = ''.join(chr(b) if 32 <= b < 127 else '.' for b in data)
            self.log('  < %-78s %s' % (data.hex(' '), text))
            if len(data) > 9 and data[4] == 0x70:
                self.status.update(track=data[7], state=data[9], raw=data[5:data[0] + 1].hex(' '))
            elif len(data) > 9 and data[4] == 0x71:          # table of contents: first track, last track, time on the disc
                self.status['last'] = data[9] if 0 < data[9] <= 254 and data[8] != 0xFF else 0
            elif len(data) > 9 and data[4] == 0xC1:
                shown = ''.join(chr(b) for b in data[9:] if 32 <= b < 127).strip()
                if shown:
                    self.status['display'] = shown
            with self.cond:
                self.seq += 1
                self.messages.append((self.seq, data))
                self.cond.notify_all()

    def send(self, msg, reply=None, timeout=1.5, why=''):
        """Writes `msg`. With `reply` (a command code) waits for that reply or an error; returns the message or None."""
        if not allowed(msg):
            self.log('REFUSED to send %s (not in the allowed list)' % msg.hex(' '))
            raise ValueError('that message is not allowed')
        with self.wlock:
            start = self.seq
            self.log('  > %-78s %s' % (msg.hex(' '), why))
            self._write(msg)
            if reply is None:
                return None
            end = time.time() + timeout
            with self.cond:
                while True:
                    for seq, data in self.messages:
                        if seq > start and len(data) > 4:
                            if data[4] == reply:
                                return data
                            if data[4] in (0x0E, 0x0F) and len(data) > 5 and len(msg) > 4 and data[5] == msg[4]:
                                self.log('deck answered with error %02x to command %02x' % (data[4], msg[4]))
                                return data
                    left = end - time.time()
                    if left <= 0:
                        self.log('no reply to command %02x within %.1fs' % (msg[4] if len(msg) > 4 else 0, timeout))
                        return None
                    self.cond.wait(left)

    def ask_status(self):
        self.send(frame(0x0F), reply=0x70, why='status')
        self.log('status now: track %s, state %s (%s), raw %s' % (self.status['track'], self.status['state'], STATES.get(self.status['state'], 'unknown'), self.status['raw']))
        return self.status

    def close(self):
        self.alive = False
        try:
            self.thread.join(1)
            self._close()
        except Exception as exc:
            self.log('close: %s' % exc)


def open_usb(log):
    """(write, read, close) for the box, or raises RuntimeError with a message for the person."""
    import libusb_package
    import usb.core
    import usb.util
    log('open: loading USB support')
    backend = libusb_package.get_libusb1_backend()
    log('open: looking for the box')
    dev = usb.core.find(idVendor=VID, idProduct=PID, backend=backend)
    log('open: %s' % ('found' if dev is not None else 'not found'))
    if dev is None:
        raise RuntimeError('The PC Link box (054C:0034) was not found. Check its USB cable.')
    for cfg in dev:
        for intf in cfg:
            log('box interface %d class %02x endpoints %s' % (intf.bInterfaceNumber, intf.bInterfaceClass, ' '.join('%02x' % e.bEndpointAddress for e in intf)))
    try:
        log('open: setting it up')
        dev.set_configuration()
        log('open: claiming it')
        usb.util.claim_interface(dev, 0)
        log('open: ready')
    except Exception as exc:
        hint = 'Its driver needs to be WinUSB (see Setting up below), and no' if sys.platform == 'win32' else 'No'
        raise RuntimeError('The box was found but could not be opened (%s). %s other PC Link program may be running.' % (exc, hint))

    def read():
        try:
            return bytes(dev.read(0x82, 64, timeout=200))
        except usb.core.USBTimeoutError:
            return b''

    return (lambda data: dev.write(0x01, data, timeout=1500)), read, (lambda: usb.util.dispose_resources(dev))


# ---- sound: PCM straight to a chosen Windows output (the box's own sound card), so it never goes to the speakers by mistake ------------
class _WaveFormat(ctypes.Structure):
    _fields_ = [('tag', ctypes.c_ushort), ('ch', ctypes.c_ushort), ('rate', ctypes.c_uint), ('bytes', ctypes.c_uint), ('align', ctypes.c_ushort),
                ('bits', ctypes.c_ushort), ('extra', ctypes.c_ushort)]


class _WaveHdr(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('length', ctypes.c_uint), ('recorded', ctypes.c_uint), ('user', ctypes.c_void_p), ('flags', ctypes.c_uint),
                ('loops', ctypes.c_uint), ('next', ctypes.c_void_p), ('reserved', ctypes.c_void_p)]


class _Caps(ctypes.Structure):
    _fields_ = [('mid', ctypes.c_ushort), ('pid', ctypes.c_ushort), ('ver', ctypes.c_uint), ('name', ctypes.c_wchar * 32), ('formats', ctypes.c_uint),
                ('ch', ctypes.c_ushort), ('res', ctypes.c_ushort), ('support', ctypes.c_uint)]


def outputs():
    if sys.platform != 'win32':
        return []
    mm, out = ctypes.windll.winmm, []
    for i in range(mm.waveOutGetNumDevs()):
        caps = _Caps()
        if mm.waveOutGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            out.append({'id': i, 'name': caps.name})
    return out


def play_file(path, device, stop, progress, log):
    """Decodes `path` with the bundled ffmpeg and plays it on output `device`. Returns the seconds played. Raises on a problem."""
    ffmpeg = os.path.join(HERE, 'runtime', 'ffmpeg.exe')
    proc = subprocess.Popen([ffmpeg, '-v', 'error', '-i', path, '-vn', '-f', 's16le', '-ac', '2', '-ar', '44100', '-'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NOWIN)
    mm, handle = ctypes.windll.winmm, ctypes.c_void_p()
    fmt = _WaveFormat(1, 2, 44100, 176400, 4, 16, 0)
    rc = mm.waveOutOpen(ctypes.byref(handle), device, ctypes.byref(fmt), 0, 0, 0)
    if rc:
        proc.kill()
        raise RuntimeError('Windows could not open the sound output (error %d).' % rc)
    queued, sent, t0 = collections.deque(), 0, time.time()

    def drain(limit):
        while len(queued) > limit and not stop.is_set():
            hdr, _buf = queued[0]
            if hdr.flags & 1:
                mm.waveOutUnprepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                queued.popleft()
            else:
                time.sleep(0.02)
    try:
        while not stop.is_set():
            chunk = proc.stdout.read(17640)                  # a tenth of a second
            if not chunk:
                break
            buf = ctypes.create_string_buffer(chunk, len(chunk))
            hdr = _WaveHdr(ctypes.cast(buf, ctypes.c_void_p), len(chunk), 0, None, 0, 0, None, None)
            mm.waveOutPrepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            rc = mm.waveOutWrite(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            if rc:
                raise RuntimeError('The sound output stopped taking audio (error %d).' % rc)
            queued.append((hdr, buf))
            sent += len(chunk)
            progress(sent / 176400)
            drain(8)
        drain(0)
        err = proc.stderr.read().decode('utf-8', 'replace').strip() if not stop.is_set() else ''
        if err:
            log('ffmpeg said: %s' % err[-600:])
        if not sent:
            raise RuntimeError('No sound could be read from that file.')
    finally:
        mm.waveOutReset(handle)
        for hdr, _buf in queued:
            mm.waveOutUnprepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
        mm.waveOutClose(handle)
        if proc.poll() is None:
            proc.kill()
    log('played %.1fs of audio in %.1fs' % (sent / 176400, time.time() - t0))
    return sent / 176400


class PcLinkMixin:
    _pl = None                  # the Link while connected
    _pl_log = None
    _pl_job = None              # {'thread', 'stop', 'text', 'done', 'result'}
    _pl_open = staticmethod(open_usb)
    _pl_play = staticmethod(play_file)
    _pl_wait = 1.0              # multiplier for the pauses given to the deck (the tests set it to 0)

    def _plog(self, text):
        if self._pl_log is None:
            self._pl_log = Log()
            self._pl_log('==== %s ==== %s %s %s, Python %s' % (TITLE, platform.system(), platform.release(), platform.version(), platform.python_version()))
        self._pl_log(text)

    def _pl_sleep(self, seconds):
        time.sleep(seconds * self._pl_wait)

    def _pl_guard(self, what, fn):
        """Every call from the window goes through here: logged, and an error never escapes unrecorded."""
        self._plog('UI: %s' % what)
        try:
            out = fn()
            self._plog('UI: %s -> %s' % (what, json.dumps(out, ensure_ascii=False)[:600]))
            return out
        except Exception as exc:
            self._plog('ERROR in %s: %s: %s\n%s' % (what, type(exc).__name__, exc, traceback.format_exc()))
            return {'error': str(exc) or type(exc).__name__}

    def _pl_need(self):
        if self._pl is None or not self._pl.alive:
            raise RuntimeError('Press Connect first.')
        return self._pl

    def _pl_idle(self):
        if self._pl_job and not self._pl_job['done']:
            raise RuntimeError('Wait for the recording to finish, or press Stop recording.')

    def _pl_processes(self):
        """For the log when the box cannot be had: the programs running now that could be holding it."""
        if sys.platform != 'win32':
            return
        try:
            out = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, timeout=10, creationflags=NOWIN).stdout
            names = [l.split('","')[0].strip('"') + ' (' + l.split('","')[1] + ')' for l in out.splitlines() if '","' in l]
            hits = [n for n in names if any(x in n.lower() for x in ('minidisc', 'node.exe', 'my-kit', 'm-crew', 'mcrew'))]
            self._plog('programs that may use the box: %s; this program is process %d' % (', '.join(hits) or 'none seen', os.getpid()))
        except Exception as exc:
            self._plog('could not list the running programs: %s' % exc)

    def _pl_open_limited(self):
        """Opens the box, but never waits more than 20 seconds for it."""
        got = {}

        def work():
            try:
                got['box'] = self._pl_open(self._plog)
            except Exception as exc:
                got['error'] = exc
        t = threading.Thread(target=work, daemon=True)
        t.start()
        t.join(20)
        if 'box' in got:
            return got['box']
        self._pl_processes()
        if 'error' in got:
            raise got['error']
        self._plog('open: did not finish within 20 seconds')
        raise RuntimeError('Opening the box did not finish. Restart the computer, then press Connect again. Please send a report if it happens again.')

    def pclink_present(self):
        """Is the box plugged in? The window's button is only shown then. Looks at the USB list; opens nothing."""
        try:
            import libusb_package
            import usb.core
            present = usb.core.find(idVendor=VID, idProduct=PID, backend=libusb_package.get_libusb1_backend()) is not None
        except Exception:
            present = False
        return {'present': present, 'canRecord': sys.platform == 'win32'}

    def pclink_connect(self):
        def go():
            self._pl_idle()
            if self._pl is not None:
                self._pl.close()
                self._pl = None
            write, read, close = self._pl_open_limited()
            self._pl = Link(write, read, close, self._plog)
            self._pl.send(HELLO, why='hello')
            self._pl_sleep(1.5)
            found = outputs()
            self._plog('sound outputs: %s' % ', '.join('%d=%s' % (d['id'], d['name']) for d in found))
            r = self._pl.send(QUERIES[0], reply=0x6A, why='what are you')
            deck = r[5:r[0] + 1].split(b'\0')[0].decode('latin-1') if r else ''
            for q in QUERIES[1:]:
                self._pl.send(q, reply={0x0F: 0x70, 0x22: 0x61}.get(q[4], q[4]), why='disc and status')
            return {'ok': True, 'deck': deck, 'outputs': found}
        return self._pl_guard('connect', go)

    def _pl_name(self, track):
        """The name of a track (0: the disc) as text, or None when the deck did not answer."""
        link, text = self._pl_need(), b''
        for part in range(1, 9):
            r = link.send(q_name(track, part), reply=0x48, why='name of %d, part %d' % (track, part))
            if not r or len(r) < 11 or r[7] != track or r[9] != part:
                return None if part == 1 else text.decode('latin-1')
            piece = r[10:r[0] + 1]
            text += piece.split(b'\0')[0]
            if b'\0' in piece:
                break
        return text.decode('latin-1')

    def _pl_count(self):
        """How many tracks the disc has, or 0 when it cannot be told. The deck says so when it reads a disc (message 71); otherwise: stopped, "previous"
        selects the last track (seen on an MDS-PC3), and stop puts it back."""
        link = self._pl_need()
        if link.status['last']:
            return link.status['last']
        st = link.ask_status()
        if st['state'] != 0x10:
            return 0
        link.send(frame(SIMPLE['stop']), why='count the tracks: stop')
        self._pl_sleep(0.5)
        link.send(frame(SIMPLE['previous']), why='count the tracks: previous selects the last one')
        self._pl_sleep(1.5)
        last = link.ask_status()['track']
        link.send(frame(SIMPLE['stop']), why='count the tracks: stop again')
        self._pl_sleep(0.5)
        self._plog('the disc has %d tracks (by selecting the last one)' % last)
        return last

    def pclink_read(self, count=0):
        def go():
            self._pl_idle()
            link = self._pl_need()
            st = link.ask_status()
            disc = self._pl_name(0)
            count_given, tracks, empty = int(count or 0) or self._pl_count(), [], 0
            self._plog('reading %s track names' % (count_given or 'up to 60'))
            for n in range(1, (count_given or 60) + 1):
                name = self._pl_name(n)
                if name is None:
                    break
                tracks.append({'number': n, 'name': name})
                empty = empty + 1 if not name else 0
                if not count_given and empty >= 3:
                    break
            if not count_given:
                while tracks and not tracks[-1]['name']:
                    tracks.pop()
            return {'ok': True, 'disc': disc or '', 'tracks': tracks, 'state': STATES.get(st['state'], 'unknown')}
        return self._pl_guard('read the disc (track count %s)' % count, go)

    def _pl_write_name(self, track, name):
        link = self._pl_need()
        data = name.encode('ascii')
        r = link.send(q_room(track), reply=0x97, why='room for the name')
        self._plog('room reply: %s' % (r.hex(' ') if r else 'none'))
        for msg in name_messages(track, data):
            r = link.send(msg, reply=0x98, timeout=3, why='write name')
            if r is None or r[4] != 0x98:
                raise RuntimeError('The deck did not accept the name. Is the disc write-protected?')
        self._pl_sleep(0.3)
        back = self._pl_name(track)
        self._plog('name of %d written "%s", read back "%s"' % (track, name, back))
        if back != name:
            raise RuntimeError('The name read back as "%s" instead of "%s".' % (back, name))

    def pclink_rename(self, track, name):
        def go():
            self._pl_idle()
            wanted = clean_name(name)
            if not wanted:
                raise RuntimeError('Type a name using ordinary letters and numbers.')
            self._pl_write_name(int(track), wanted)
            return {'ok': True, 'name': wanted}
        return self._pl_guard('rename %s to "%s"' % (track, name), go)

    def pclink_button(self, which, track=0):
        def go():
            self._pl_idle()
            link = self._pl_need()
            msg = play_track(int(track)) if which == 'track' else frame(SIMPLE[which])
            if which == 'recpause':
                raise RuntimeError('Use the Record button.')
            before = link.ask_status().copy()
            link.send(msg, why=which)
            self._pl_sleep(1.5)
            st = link.ask_status()
            return {'ok': True, 'state': STATES.get(st['state'], 'unknown %s' % st['state']), 'track': st['track'], 'before': before['track']}
        return self._pl_guard('button %s %s' % (which, track or ''), go)

    def pclink_status(self):
        link, job = self._pl, self._pl_job
        out = {'connected': bool(link and link.alive)}
        if link:
            out.update(state=STATES.get(link.status['state'], ''), track=link.status['track'], display=link.status['display'])
        if job:
            out['job'] = {'text': job['text'], 'done': job['done'], 'result': job['result']}
        return out

    def pclink_pick(self):
        def go():
            import webview
            got = self._window.create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True,
                                                  file_types=('Audio files (*.mp3;*.flac;*.wav;*.m4a;*.aac;*.ogg;*.opus;*.wma;*.aif;*.aiff)', 'All files (*.*)'))
            return {'files': [{'path': p, 'name': clean_name(os.path.splitext(os.path.basename(p))[0]) or 'Track'} for p in got or []]}
        return self._pl_guard('choose files', go)

    def pclink_record(self, files, device, first_track=0):
        """WRITES TO THE DISC: records the files one after another, a track each, then names the new tracks."""
        def go():
            self._pl_idle()
            link = self._pl_need()
            if sys.platform != 'win32':
                raise RuntimeError('Recording through PC Link works on Windows only.')
            if not files:
                raise RuntimeError('Choose some files first.')
            found = outputs()
            if found and int(device) not in [d['id'] for d in found]:
                raise RuntimeError('Choose the sound output of the PC Link box.')
            for f in files:
                if not os.path.isfile(f['path']):
                    raise RuntimeError('That file is no longer there: %s' % f['path'])
            job = {'stop': threading.Event(), 'text': 'Starting…', 'done': False, 'result': None}
            job['thread'] = threading.Thread(target=self._pl_record_job, args=(link, job, list(files), int(device), int(first_track or 0)), daemon=True)
            self._pl_job = job
            job['thread'].start()
            return {'ok': True}
        return self._pl_guard('record %d files to output %s, first track %s: %s' % (len(files or []), device, first_track, [os.path.basename(f['path']) for f in files or []]), go)

    def pclink_record_stop(self):
        def go():
            if self._pl_job:
                self._pl_job['stop'].set()
            return {'ok': True}
        return self._pl_guard('stop recording', go)

    def _pl_record_job(self, link, job, files, device, first):
        made, problem = [], ''

        def say(text):
            job['text'] = text
            self._plog('record: %s' % text)
        try:
            say('Stopping the deck')
            link.send(frame(SIMPLE['stop']), why='stop before recording')
            self._pl_sleep(2)
            link.ask_status()
            say('Putting the deck into record-pause')
            r = link.send(frame(SIMPLE['recpause']), reply=0x0F if False else 0x70, timeout=4, why='record pause')
            self._pl_sleep(2)
            st = link.ask_status()
            if (r is not None and r[4] in (0x0E, 0x0F)) or st['state'] in (0x10, 0x13, None):
                raise RuntimeError('The deck did not go into record-pause (it says: %s). Check the disc is not write-protected. Nothing was recorded.' % STATES.get(st['state'], st['state']))
            for i, f in enumerate(files):
                if job['stop'].is_set():
                    break
                before = st['state']
                say('Track %d of %d: starting the deck' % (i + 1, len(files)))
                link.send(frame(SIMPLE['play']), why='start recording')
                self._pl_sleep(1.2)
                st = link.ask_status()
                if st['state'] == before:
                    self._plog('record: state did not change after play, trying resume (03)')
                    link.send(frame(SIMPLE['resume']), why='start recording, second way')
                    self._pl_sleep(1.2)
                    st = link.ask_status()
                number = first + i if first else st['track']
                self._plog('record: file %d goes to track %d (status says %d, state %02x)' % (i + 1, number, st['track'], st['state'] or 0))
                name = f.get('name') or ''

                def progress(secs, i=i, name=name):
                    job['text'] = 'Recording %d of %d: %s  %d:%02d' % (i + 1, len(files), name, secs // 60, secs % 60)
                self._pl_play(f['path'], device, job['stop'], progress, self._plog)
                made.append((number, name))                     # also when stopped part way: what was recorded gets its name
                if job['stop'].is_set():
                    break
                self._pl_sleep(0.8)                            # let the last of the sound reach the disc
                if i < len(files) - 1:
                    say('Ending track %d' % (i + 1))
                    link.send(frame(SIMPLE['pause']), why='pause between tracks (makes the track mark)')
                    self._pl_sleep(1.5)
                    st = link.ask_status()
        except Exception as exc:
            problem = str(exc)
            self._plog('ERROR while recording: %s: %s\n%s' % (type(exc).__name__, exc, traceback.format_exc()))
        finally:
            try:
                link.send(frame(SIMPLE['stop']), why='stop recording')
                self._pl_sleep(5)
                link.ask_status()
            except Exception as exc:
                self._plog('ERROR stopping: %s' % exc)
        named, skipped = 0, []
        if made and not problem:
            for number, name in made:
                try:
                    say('Naming track %d' % number)
                    current = self._pl_name(number) if number else None
                    if not number or current is None:
                        skipped.append('%s: its track number could not be read' % name)
                    elif current:                                # never overwrite a name that is already there
                        skipped.append('%s: track %d already has the name "%s", so it was left alone' % (name, number, current))
                    elif clean_name(name):
                        self._pl_write_name(number, clean_name(name))
                        named += 1
                except Exception as exc:
                    skipped.append('%s: %s' % (name, exc))
                    self._plog('ERROR naming: %s\n%s' % (exc, traceback.format_exc()))
        lines = ['%d of %d files were played to the deck; %d tracks were named.' % (len(made), len(files), named)] + skipped
        if problem:
            lines.insert(0, problem)
        if job['stop'].is_set():
            lines.insert(0, 'Stopped before the end.')
        lines.append('Now press EJECT on the deck so it saves the disc, put the disc back, and check what was recorded. Then press “Save report”.')
        job.update(result=lines, done=True, text='Finished')
        self._plog('record: result %s' % lines)

    def pclink_report(self, note=''):
        def go():
            self._plog('NOTE FROM THE PERSON: %s' % (note or '(none)'))
            folder = os.path.join(os.path.expanduser('~'), 'Documents')
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, 'pclink-report-%s.txt' % datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
            with open(path, 'w', encoding='utf-8') as out:
                for name in (LOG_FILE + '.old', LOG_FILE):
                    if os.path.exists(name):
                        with open(name, encoding='utf-8', errors='replace') as f:
                            out.write(f.read())
            if sys.platform == 'win32':
                subprocess.Popen(['explorer', '/select,', path])
            return {'ok': True, 'path': path}
        return self._pl_guard('save report', go)
