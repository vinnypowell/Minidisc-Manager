"""Detailed logging, added in 0.50.6 for one build to find where a full-size NetMD deck stops (set DETAILED to False to switch it off).

Everything goes to app.log: each recorder operation with its start, end and time taken, the page's button presses and errors, and, when an
operation takes too long, where the program is at that moment."""
import datetime
import itertools
import platform
import sys
import threading
import time
import traceback

DETAILED = False      # switch on only to track down a fault
SLOW_AFTER = 20            # seconds before a running operation is reported
SLOW_AGAIN = 60            # and how often after that
PAGE_SILENT = 90           # seconds without a sign of life from the window (a hidden window may be slowed to once a minute)

_running = {}              # number -> [what, thread id, started, last reported]
_numbers = itertools.count(1)
_lock = threading.Lock()
_log = None
_beat = [0.0, False]       # when the page last reported, and whether its silence has been logged


def start(log, version):
    global _log
    if not DETAILED or _log:
        return
    _log = log
    log('==== MiniDisc Manager %s started %s on %s (detailed logging) ====' % (version, datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), platform.platform()))
    threading.Thread(target=_watch, daemon=True).start()


def note(text):
    if DETAILED and _log:
        _log(text)


def begin(what):
    if not DETAILED:
        return 0
    n = next(_numbers)
    with _lock:
        _running[n] = [what, threading.get_ident(), time.time(), 0.0]
    note('#%d %s: start' % (n, what))
    return n


def end(n, outcome='done'):
    with _lock:
        item = _running.pop(n, None)
    if item:
        note('#%d %s: %s (%.1f s)' % (n, item[0], outcome, time.time() - item[2]))


def beat():
    if _beat[1]:
        note('the window is responding again')
    _beat[0], _beat[1] = time.time(), False


def _watch():
    while True:
        time.sleep(5)
        try:
            now = time.time()
            with _lock:
                items = list(_running.items())
            for n, item in items:
                what, thread, started, reported = item
                if now - started >= SLOW_AFTER and now - reported >= SLOW_AGAIN:
                    item[3] = now
                    frame = sys._current_frames().get(thread)
                    where = ' < '.join('%s:%d %s' % (f.filename.replace(chr(92), '/').rsplit('/', 1)[-1], f.lineno, f.name)
                                       for f in reversed(traceback.extract_stack(frame)[-6:])) if frame else '?'
                    note('#%d %s: STILL RUNNING after %d s, at %s' % (n, what, now - started, where))
            if _beat[0] and not _beat[1] and now - _beat[0] >= PAGE_SILENT:
                _beat[1] = True
                note('the window has not responded for %d s' % (now - _beat[0]))
        except Exception:
            pass
