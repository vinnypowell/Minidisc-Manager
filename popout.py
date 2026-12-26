"""The pop-out window: the Visualiser and the track that is playing in a window of their own. PopoutMixin is mixed into himd_app.Api (the page calls
these methods on it).

The window is a second page (ui/popout.html) served by the same local web server as the main page, so both have the same address and can talk to each
other through the browser (a BroadcastChannel): the main window draws the Visualiser as always and sends each picture, the title and the time across, and
the pop-out sends back what was pressed. Python only opens and closes the window."""
import json
import os
import urllib.parse

import webview

from mdm_paths import USER_DIR

GEOM_FILE = os.path.join(USER_DIR, 'popout-window.json')      # where the pop-out window was and how big it was (the whole window, as pywebview reports it)


def _geom_read():
    try:
        with open(GEOM_FILE, encoding='utf-8') as f:
            g = json.load(f)
        return g if isinstance(g, dict) else {}
    except (OSError, ValueError):
        return {}


def _geom_write(g):
    try:
        os.makedirs(USER_DIR, exist_ok=True)
        with open(GEOM_FILE, 'w', encoding='utf-8') as f:
            json.dump(g, f)
    except OSError:
        pass


def _on_screen(x, y, w, h):
    """True when the window's top-left part would be visible on a connected screen (a monitor that was unplugged since last time must not hide the window). Only Windows can say;
    elsewhere the saved place is used as it is."""
    try:
        import ctypes
        u = ctypes.windll.user32
        left, top, width, height = u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        return left - 40 <= x <= left + width - 120 and top <= y <= top + height - 80
    except Exception:
        return True


class PopoutMixin:
    def popout_open(self, title='MiniDisc Manager', width=760, height=560, x=None, y=None):
        """Opens the pop-out window (or brings the open one forward)."""
        try:
            win = getattr(self, '_pop_win', None)
            if win is not None:
                try:
                    win.show()
                    return {'ok': True}
                except Exception:
                    self._pop_win = None
            base = str(getattr(self._window, 'real_url', '') or getattr(self._window, 'original_url', '') or '')
            if not base.startswith('http'):
                return {'error': 'The pop-out window needs the program\'s own page address, which is not available here.'}
            url = urllib.parse.urljoin(base, 'popout.html' + ('?tab=2' if self._tab_port else ''))       # each tab talks to its own pop-out
            saved = _geom_read()                                  # the window as it was when it was closed last time (the page cannot say: it only sees the inside of the window)
            try:
                width = int(saved.get('w') or width or 760)
                height = int(saved.get('h') or height or 560)
                if saved.get('x') is not None and saved.get('y') is not None:
                    x, y = int(saved['x']), int(saved['y'])
            except (TypeError, ValueError):
                pass
            w = max(420, min(int(width or 760), 4000))
            h = max(320, min(int(height or 560), 3000))
            pos = {}
            try:
                if self._tab_port and x is not None and y is not None:
                    x, y = int(x) + 40, int(y) + 40       # not exactly on top of the first tab's one
                if x is not None and y is not None and _on_screen(int(x), int(y), w, h):
                    pos = {'x': int(x), 'y': int(y)}              # where the window was last time
            except (TypeError, ValueError):
                pos = {}
            win = webview.create_window(str(title or 'MiniDisc Manager')[:80], url, width=w, height=h, min_size=(420, 320), background_color='#0f1115', on_top=bool(self._app_setting('popoutOnTop')), **pos)

            geom = dict(saved)

            def resized(*a):
                try:
                    if len(a) >= 2 and int(a[0]) >= 420 and int(a[1]) >= 320:      # a minimized window reports a tiny size: not kept
                        geom['w'], geom['h'] = int(a[0]), int(a[1])
                except (TypeError, ValueError):
                    pass

            def moved(*a):
                try:
                    if len(a) >= 2 and int(a[0]) > -20000 and int(a[1]) > -20000:  # a minimized window sits far off-screen: not kept
                        geom['x'], geom['y'] = int(a[0]), int(a[1])
                except (TypeError, ValueError):
                    pass
            win.events.resized += resized
            win.events.moved += moved

            def closed(*_a):
                _geom_write(geom)
                try:
                    self.log('pop-out window closed: kept size and place %s' % (geom,))
                except Exception:
                    pass
                self._pop_win = None
                try:
                    self._window.evaluate_js('window.popoutClosed && window.popoutClosed()')      # the Visualiser goes back into the main window
                except Exception:
                    pass
            win.events.closed += closed
            self._pop_win = win
            return {'ok': True}
        except Exception as exc:
            self.log('popout_open failed: %r' % (exc,))
            return {'error': 'The pop-out window could not be opened: %s' % exc}

    def popout_ontop(self, on):
        """Keeps the open pop-out window in front of other windows (or lets it go behind them)."""
        win = getattr(self, '_pop_win', None)
        if win is not None:
            try:
                win.on_top = bool(on)
            except Exception as exc:
                self.log('popout_ontop failed: %r' % (exc,))
        return {'ok': True}

    def popout_close(self):
        win = getattr(self, '_pop_win', None)
        self._pop_win = None
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        return {'ok': True}
