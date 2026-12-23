"""Read an LP's barcode from a photo taken on a linked phone."""
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
import zxingcpp
from PIL import Image, ImageOps

import spatial

WANTED = ("EAN13", "EAN8", "UPCA", "UPCE")


def photo_folders():
    """Where photos from a phone turn up: Phone Link's device storage and the OneDrive camera roll."""
    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    patterns = ("CrossDevice/*/storage/DCIM/Camera", "CrossDevice/*/DCIM/Camera",
                "OneDrive/Pictures/Camera Roll", "Pictures/Camera Roll")
    return [d for p in patterns for d in home.glob(p) if d.is_dir()]


def new_photos(since):
    found = []
    for folder in photo_folders():
        for f in os.scandir(folder):
            if f.name.lower().endswith((".jpg", ".jpeg", ".png")) and f.stat().st_mtime >= since:
                found.append((f.stat().st_mtime, f.path))
    return [p for _, p in sorted(found, reverse=True)]


def _stripy(im):
    """Boxes (left, top, right, bottom) around the parts of the photo that look like parallel bars."""
    scale = max(1, max(im.size) // 1000)
    a = np.asarray(im.reduce(scale), np.float32)
    dx, dy = np.abs(np.diff(a, axis=1))[:-1], np.abs(np.diff(a, axis=0))[:, :-1]
    cell = 16
    h, w = dx.shape[0] // cell, dx.shape[1] // cell
    block = lambda v: v[:h * cell, :w * cell].reshape(h, cell, w, cell).mean((1, 3))
    ex, ey = block(dx), block(dy)
    boxes = []
    for score in (ey - ex, ex - ey):                  # bars lying flat, then standing up
        mask = score > max(6.0, float(np.percentile(score, 99)) * 0.35)
        seen = np.zeros_like(mask)
        for y, x in zip(*np.nonzero(mask)):
            if seen[y, x]:
                continue
            stack, cells = [(y, x)], []
            seen[y, x] = True
            while stack:
                cy, cx = stack.pop()
                cells.append((cy, cx))
                for ny in range(max(0, cy - 1), min(h, cy + 2)):
                    for nx in range(max(0, cx - 1), min(w, cx + 2)):
                        if mask[ny, nx] and not seen[ny, nx]:
                            seen[ny, nx] = True
                            stack.append((ny, nx))
            if len(cells) >= 4:
                ys, xs = [c[0] for c in cells], [c[1] for c in cells]
                k = cell * scale
                boxes.append((float(score[ys, xs].sum()),
                              (min(xs) * k, min(ys) * k, (max(xs) + 1) * k, (max(ys) + 1) * k)))
    return [b for _, b in sorted(boxes, reverse=True)[:8]]


def _views(im):
    """The whole photo, then each stripy patch: a small barcode reads far better cropped and cleaned up."""
    yield im
    yield im.resize((im.width // 2, im.height // 2))
    for left, top, right, bottom in _stripy(im):
        for margin in (0.03, 0.1, 0.2):
            mx, my = int((right - left) * margin) + 8, int((bottom - top) * margin) + 8
            crop = im.crop((max(0, left - mx), max(0, top - my),
                            min(im.width, right + mx), min(im.height, bottom + my)))
            clean = ImageOps.autocontrast(crop, 2)
            yield crop
            yield clean
            for level in (90, 120, 150):
                yield clean.point(lambda p, level=level: 255 if p > level else 0)
            yield clean.resize((clean.width * 2, clean.height))
            yield clean.rotate(90, expand=True)
    # straighten a slightly tilted shot
    for angle in (-4, 4, -8, 8, -2, 2, -6, 6):
        turned = im.rotate(angle, expand=True, fillcolor=255)
        for left, top, right, bottom in _stripy(turned)[:3]:
            crop = turned.crop((max(0, left - 20), max(0, top - 20), right + 20, bottom + 20))
            yield ImageOps.autocontrast(crop, 2)
            yield crop


def _valid(digits):
    """The last digit of a retail barcode checks the others."""
    d = [int(c) for c in digits]
    return len(d) in (8, 12, 13) and sum(v * (3 if i % 2 else 1) for i, v in enumerate(reversed(d))) % 10 == 0


def read(path, limit=25.0):
    """The barcode in the photo, or ""."""
    with Image.open(path) as source:
        im = ImageOps.exif_transpose(source).convert("L")
    return decode(im, limit)


def decode(im, limit=25.0):
    start = time.time()
    for view in _views(im):
        pad = Image.new("L", (view.width + 80, view.height + 80), 255)
        pad.paste(view, (40, 40))
        for v in (view, pad):
            for r in zxingcpp.read_barcodes(v):
                kind = str(r.format).replace("-", "").replace("BarcodeFormat.", "").upper()
                if kind in WANTED and _valid(r.text):
                    return r.text
        if time.time() - start > limit:
            break
    return ""


def too_dark(grey):
    """Is there too little light on what is held up? A barcode's paper is the brightest thing in the middle of the
    picture, so even the brightest spots there staying dull means the light is poor (a black sleeve alone does not)."""
    g = np.asarray(grey)
    h, w = g.shape
    return bool(np.percentile(g[int(h * .3):int(h * .7), int(w * .25):int(w * .75)], 98) < 115)


def camera_names():
    """The cameras by name, in the order OpenCV's DirectShow numbers them ([] if they cannot be listed)."""
    try:
        said = subprocess.run([spatial.FFMPEG, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                              capture_output=True, creationflags=spatial.NOWIN, timeout=20).stderr.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    return re.findall(r'"([^"\r\n]+)" \(video\)', said)


def camera_order(names):
    """Real webcams first; a phone lent to Windows as a camera ("... (Windows Virtual Camera)") comes last."""
    return sorted(range(len(names)), key=lambda i: "virtual camera" in names[i].lower())


class Webcam:
    """Reads a barcode from a camera plugged into the PC, with a small live picture."""

    def __init__(self):
        self.job = 0
        self.frame = b""
        self.code = ""
        self.error = ""
        self.dark = False

    def start(self, index=0):
        self.job += 1
        self.frame, self.code, self.error, self.dark = b"", "", "", False
        threading.Thread(target=self._run, args=(self.job, int(index)), daemon=True).start()

    def stop(self):
        self.job += 1

    def _open(self, index):
        import cv2
        order = camera_order(camera_names())
        if order:                       # index counts through the cameras in the order above ("Try another camera")
            if index >= len(order):
                return None
            camera = cv2.VideoCapture(order[index], cv2.CAP_DSHOW)
            if camera.isOpened():
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                return camera
            camera.release()
            return None
        for backend in (cv2.CAP_MSMF, cv2.CAP_DSHOW):
            camera = cv2.VideoCapture(index, backend)
            if camera.isOpened():
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
                return camera
            camera.release()
        return None

    def _run(self, job, index):
        import cv2
        camera = self._open(index)
        if camera is None:
            self.error = "No webcam was found." if index == 0 else "There is no other camera."
            return
        try:
            started = looked = time.time()
            misses = 0
            while job == self.job and time.time() - started < 120:
                ok, picture = camera.read()
                if not ok:
                    misses += 1
                    if misses > 40:
                        self.error = "The webcam is not sending a picture. Is another program using it?"
                        return
                    time.sleep(0.1)
                    continue
                height = picture.shape[0] * 480 // picture.shape[1]
                small = cv2.imencode(".jpg", cv2.resize(picture, (480, height)))[1]
                self.frame = small.tobytes()
                grey = Image.fromarray(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY))
                self.dark = too_dark(grey)
                code = next((r.text for r in zxingcpp.read_barcodes(grey) if _valid(r.text)), "")
                if not code and time.time() - looked > 1.0:      # the thorough search, now and then
                    code = decode(grey, limit=1.0)
                    looked = time.time()
                if code and job == self.job:
                    self.code = code
                    return
                time.sleep(0.05)
        finally:
            camera.release()
