"""A tab per recorder, so a job can run on each at the same time.

The first tab is the window's own page and engine (the Api object), as always. The second tab is a second copy of the page in a frame, with a
second Api object behind it that is pinned to the other recorder's USB port. The two engines share the program, the settings and the saved data,
but never a recorder: the first one stops listing the port that the second one has.

The frame has no bridge of its own, so its calls arrive here as tab2(name, args), and what the second engine says back to its page is run
inside the frame."""
import json
import os

from mdm_paths import PLAY_DIR

# Kept to the first tab: these use one working folder, one set of speakers, the CD drive or the whole window.
_FIRST_TAB_ONLY = ('convert_', 'lpsp_', 'clone_', 'package_', 'edit_', 'disc_copy_', 'disc_cross_', 'cd_',
                   'radio_', 'bc_', 'lp_', 'yoto_', 'update_', 'skip_update', 'mkv_', 'walkman_', 'install_driver', 'set_zoom', 'tab')
_EITHER_TAB = ('cd_search',)              # only an online search, used by "name tracks from an album": no CD involved
_QUIET = ('set_zoom',)          # asked for by the page on its own: nothing to report


class _TabWindow:
    """What the second engine sees as its window: script goes into the frame, everything else (file dialogs) is the real window."""
    def __init__(self, real):
        self._real = real

    def evaluate_js(self, code, *args, **kwargs):
        return self._real.evaluate_js('(function(f){if(f&&f.contentWindow)f.contentWindow.eval(%s)})(document.getElementById("tabFrame"))' % json.dumps(code))

    def __getattr__(self, name):
        return getattr(self._real, name)


class SecondTabMixin:
    _tab_port = ''            # second engine: the only USB port it may use (not '_pin': tv_album.py has that name)
    _split_port = ''          # first engine: the port it must leave alone while the second tab is open
    _tab2 = None
    _tab_first = None         # second engine: the first one
    _cast_want = None         # the speaker / TV this engine last asked to play on
    _play_dir = PLAY_DIR

    def _as_second(self, port):
        self._tab_port = self._target = port
        self._play_dir = os.path.join(PLAY_DIR, 'tab2')     # its own folder: the first engine's clean-up must not remove what this one is casting
        os.makedirs(self._play_dir, exist_ok=True)

    def _mine(self, port):
        """May this engine use the recorder on this port?"""
        return port == self._tab_port if self._tab_port else port != self._split_port

    def cast(self, action, device_index, track_index, seconds, ip, chain=None):
        """Either tab may cast. A speaker or TV plays one thing: the tab that pressed play last has it, and the other one lets go."""
        if action == 'play':
            self._cast_want = ip
            other = self._tab2 or self._tab_first
            if other is not None:
                other._cast_let_go(ip)
        return super().cast(action, device_index, track_index, seconds, ip, chain)

    def _cast_let_go(self, ip):
        """The other tab is taking this speaker / TV: forget what was playing there, without sending it a stop."""
        if self._cast_want != ip and (self._cast_last or {}).get('ip') != ip:
            return
        self._cast_want = self._cast_last = self._sq = self._album_on = None
        self._cast_seq += 1                       # a track still being made ready here is out of date
        self._lv_stop()
        self._stop_cast_reads()
        try:
            self._window.evaluate_js('window.castTaken && window.castTaken()')
        except Exception as exc:
            self.log('cast: the other tab was not told (%s)' % exc)

    def tab_open(self, index):
        """Gives the recorder at `index` to a second engine. Needs no USB access to that recorder, so it works while this engine is busy."""
        if self._tab_port:
            return {'error': 'This tab already belongs to one recorder.'}
        try:
            usb_dev = self._devices[int(index)]
        except (IndexError, ValueError):
            return {'error': 'That recorder is no longer connected. Press rescan.'}
        if getattr(usb_dev, 'driverless', False):
            return {'error': 'That recorder needs its driver first.'}
        port = self._port_of(usb_dev)
        if self._tab2 is not None:
            return {'ok': True} if self._split_port == port else {'error': 'Close the second tab first.'}
        if port == self._target and self._lock.raw.locked():
            return {'error': 'That recorder is busy in this tab.'}
        second = type(self)(second=port)
        second._window = _TabWindow(self._window)
        second._tab_first = self
        for name in ('_cast_video', '_tv_lyr_shift', '_cast_viz'):        # the choices made for the TV carry over
            if name in self.__dict__:
                setattr(second, name, self.__dict__[name])
        second._spn_stale = self._spn_stale           # "reseat the disc before it is read again" goes with the recorder (spatial_netmd.py)
        self._split_port = port
        self._tab2 = second
        if self._target == port:
            self._target = ''
        if self._lock.raw.acquire(False):              # idle: let go of anything held open (a job does this itself when it ends)
            try:
                self._release_devices()
            finally:
                self._lock.raw.release()
        self.log('second tab opened for the recorder on USB port %s' % port)
        return {'ok': True}

    def tab_close(self):
        second = self._tab2
        if second is None:
            return {'ok': True}
        if second._lock.raw.locked():
            return {'error': 'The second tab is still working.'}
        for step in (second.stop_cast, second.popout_close, second._cancel_extract, second._preview_clear, second.wiki_window_close):
            try:
                step()
            except Exception:
                pass
        if second._spn_stale is not None:             # ...and comes back with it
            self._spn_stale = second._spn_stale
        self._tab2, self._split_port = None, ''
        self.log('second tab closed')
        return {'ok': True}

    def tab2(self, name, args=None):
        """A call from the second tab's page."""
        second = self._tab2
        name = str(name)
        if second is None:
            return {'error': 'The second tab is closed.'}
        if name.startswith(_FIRST_TAB_ONLY) and name not in _EITHER_TAB:
            if name in _QUIET or name.endswith(('_status', '_poll', '_state', '_available')):
                return {}
            return {'error': 'This only works with one view. When both tabs have finished, press “✕ One Recorder View”, then select this recorder.'}
        method = None if name.startswith('_') else getattr(second, name, None)
        if not callable(method):
            return {'error': 'Unknown request.'}
        return method(*(args or []))
