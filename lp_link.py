"""Rip LP (Windows only): opens Needledrop, the LP recorder, as it is in a
window of its own, and takes over an album it sends for the disc. The two programs talk through two small files in Needledrop's data folder:
mdm-host.json (kept fresh here, so Needledrop knows to offer MiniDisc) and to-md.json (written by Needledrop: the album to add).
LpRipMixin is mixed into himd_app.Api."""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time

from mdm_paths import HERE

AUDIO = ('.flac', '.wav', '.mp3', '.dsf')


def data_dir():
    return os.environ.get('NEEDLEDROP_DATA') or os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Needledrop')


def program():
    for path in (os.path.join(HERE, 'needledrop', 'Needledrop.exe'),
                 os.path.join(os.environ.get('LOCALAPPDATA', ''), 'Programs', 'Needledrop', 'Needledrop.exe')):
        if os.path.isfile(path):
            return path
    return ''


def usable(request):
    """The request with only files that are really there, or None."""
    def audio(p):
        return isinstance(p, str) and p.lower().endswith(AUDIO) and os.path.isfile(p)
    if not isinstance(request, dict):
        return None
    tracks = [{'path': t['path'], 'surround': t['surround'] if audio(t.get('surround')) else ''}
              for t in request.get('tracks') or [] if isinstance(t, dict) and audio(t.get('path'))]
    if not tracks:
        return None
    cover = request.get('cover')
    pages = request.get('links') if isinstance(request.get('links'), dict) else {}
    return {'links': {k: str(v) for k, v in pages.items() if k in ('discogs', 'wiki') and str(v).startswith('https://')},
            'temporary': str(request.get('temporary') or ''), 'artist': str(request.get('artist') or '')[:120], 'album': str(request.get('album') or '')[:120], 'tracks': tracks,
            'cover': cover if isinstance(cover, str) and cover.lower().endswith(('.jpg', '.png')) and os.path.isfile(cover) else ''}


def open_window():
    """Needledrop's main window, or 0. The title alone is not enough: an Explorer tab on a folder called Needledrop has it too."""
    user32, kernel32 = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32')
    user32.FindWindowExW.restype = kernel32.OpenProcess.restype = ctypes.c_void_p
    user32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_void_p]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    window = None
    while True:
        window = user32.FindWindowExW(None, window, None, 'Needledrop')
        if not window:
            return 0
        pid, path, size = ctypes.c_uint32(), ctypes.create_unicode_buffer(600), ctypes.c_uint32(600)
        user32.GetWindowThreadProcessId(window, ctypes.byref(pid))
        process = kernel32.OpenProcess(0x1000, False, pid.value)          # (only its name is asked for)
        if not process:
            continue
        named = kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
        kernel32.CloseHandle(process)
        if named and os.path.basename(path.value).lower() == 'needledrop.exe':
            return window


class LpRipMixin:
    def lp_available(self):
        return {'ok': sys.platform == 'win32' and bool(program())}

    def lp_open(self, language=''):
        """Needledrop in its own window: brought to the front if it is already open."""
        path = program()
        if not path:
            return {'error': 'Needledrop is not installed on this computer.'}
        self._lp_beat(language)
        user32 = ctypes.windll.user32
        window = open_window()
        if window:
            if user32.IsIconic(window):
                user32.ShowWindow(window, 9)
            user32.SetForegroundWindow(window)
        else:                                                        # (it is a program of its own, not a part of this one)
            subprocess.Popen([path, '--new'], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'), close_fds=True)
            self.log('Rip LP: opened %s' % path)
        return {'ok': True}

    def _lp_beat(self, language=''):
        beat = {'time': time.time()}
        if language:                                          # Needledrop takes up the language this program is in
            beat['language'] = str(language)[:5]
        try:                                                  # so Needledrop can bring this window forward
            beat['window'] = self._window.native.Handle.ToInt64()
        except Exception:
            pass
        try:
            os.makedirs(data_dir(), exist_ok=True)
            with open(os.path.join(data_dir(), 'mdm-host.json'), 'w', encoding='utf-8') as f:
                json.dump(beat, f)
        except OSError:
            pass

    def lp_poll(self, busy=False, language=''):
        """Called by the page every second or so. Returns {request} when Needledrop has sent an album and the page can take it."""
        self._lp_beat(language)
        path = os.path.join(data_dir(), 'to-md.json')
        if busy or not os.path.isfile(path):
            return {}
        try:
            with open(path, encoding='utf-8') as f:
                sent = json.load(f)
        except (OSError, ValueError):
            sent = None
        try:
            os.remove(path)
        except OSError:
            return {}
        if not isinstance(sent, dict) or time.time() - float(sent.get('time') or 0) > 600:      # left over from another day
            return {}
        request = usable(sent)
        if not request:
            return {}
        self._lp_cover = os.path.abspath(request['cover']) if request['cover'] else None
        self._lp_temp = request['temporary']
        self.log('Rip LP: %d tracks of %s - %s received' % (len(request['tracks']), request['artist'], request['album']))
        try:                                                          # to the front (Needledrop has allowed it)
            handle = self._window.native.Handle.ToInt64()
            if ctypes.windll.user32.IsIconic(handle):
                ctypes.windll.user32.ShowWindow(handle, 9)
            ctypes.windll.user32.SetForegroundWindow(handle)
        except Exception:
            pass
        return {'request': request}

    def lp_done(self):
        """The album is on the disc: removes the temporary files of "Save Tracks (MD)". Only a folder inside Needledrop's md-only is touched."""
        temp, self._lp_temp = getattr(self, '_lp_temp', ''), ''
        if temp:
            root = os.path.realpath(os.path.join(data_dir(), 'md-only'))
            path = os.path.realpath(temp)
            if os.path.dirname(path) == root:
                shutil.rmtree(path, ignore_errors=True)
                self.log('Rip LP: temporary tracks removed')
        return {'ok': True}
