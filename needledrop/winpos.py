"""Remember where the window was, how big, and whether it was maximised."""
import ctypes
import json
import logging
from ctypes import wintypes


class Placement(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", wintypes.RECT)]


def _handle(window):
    return wintypes.HWND(window.native.Handle.ToInt64())


def save(window, path):
    try:
        p = Placement(length=ctypes.sizeof(Placement))
        if not ctypes.windll.user32.GetWindowPlacement(_handle(window), ctypes.byref(p)):
            return
        r = p.normal
        # 3 = maximised; 2 = minimised, which may have been maximised before (flag 2)
        full = p.showCmd == 3 or (p.showCmd == 2 and bool(p.flags & 2))
        path.write_text(json.dumps({"box": [r.left, r.top, r.right, r.bottom], "maximised": full}), "utf-8")
    except Exception:
        logging.exception("could not save the window size")


def load(path):
    try:
        saved = json.loads(path.read_text("utf-8"))
        left, top, right, bottom = (int(v) for v in saved["box"])
        if right - left < 300 or bottom - top < 300:
            return None
        return {"box": [left, top, right, bottom], "maximised": bool(saved.get("maximised"))}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def restore(window, saved):
    """Windows itself moves the window back on screen if that monitor has gone."""
    try:
        p = Placement(length=ctypes.sizeof(Placement))
        hwnd = _handle(window)
        ctypes.windll.user32.GetWindowPlacement(hwnd, ctypes.byref(p))
        p.normal = wintypes.RECT(*saved["box"])
        p.showCmd = 3 if saved["maximised"] else 1
        ctypes.windll.user32.SetWindowPlacement(hwnd, ctypes.byref(p))
    except Exception:
        logging.exception("could not restore the window size")
