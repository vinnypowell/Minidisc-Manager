"""Turntables shown as ready-rendered 3D pictures (made by render/, kept in decks/). The record's label turns and the arm
moves across; a coloured pressing is tinted."""
import json
import os
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from deck_common import TURN

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "decks")
AREA = (660, 600)


def _mask(shapes, holes=()):
    """A smooth-edged mask of polygons."""
    img = Image.new("L", (AREA[0] * 3, AREA[1] * 3))
    g = ImageDraw.Draw(img)
    for fill, group in ((255, shapes), (0, holes)):
        for points in group:
            g.polygon([(3 * x, 3 * y) for x, y in points], fill=fill)
    return img.resize(AREA, Image.LANCZOS)


# Where something stands over the record, as part of the deck: (left, top, right, bottom) on the picture. Only these decks
# have any; on them the render's own mask is kept there, and the whole disc is coloured everywhere else.
OVER = {"linear": (0, 0, AREA[0], 152), "flamingo": (282, 175, 444, AREA[1])}


def _vinyl(name, data, rendered):
    """Where the record shows. The rendered mask misses wherever a reflection lies across the vinyl."""
    disc = _mask([data["record"]], [data["label"]])
    if name in OVER and rendered:
        disc.paste(0, OVER[name])
        return ImageChops.lighter(rendered, disc)
    return disc


def _hull(points):
    points = sorted(map(tuple, points))
    cross = lambda o, a, b: (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def half(seq):
        out = []
        for p in seq:
            while len(out) > 1 and cross(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]
    return half(points) + half(reversed(points))


class Photo:
    def __init__(self, name, art, inches, rpm, colour):
        folder = os.path.join(FOLDER, name)
        with open(os.path.join(folder, "meta.json")) as f:
            meta = json.load(f)
        data = meta["sizes"][str(inches)]
        still = Image.open(os.path.join(folder, f"base-{inches}.png")).convert("RGB")
        label = _mask([data["label"]])

        def saved(name):                                  # a mask made from the render itself, where there is one
            path = os.path.join(folder, f"{name}-{inches}.png")
            return Image.open(path).convert("L") if os.path.exists(path) else None
        if colour:                                        # keep the grooves and the light, change the vinyl's colour
            light = np.asarray(still.convert("L"), np.float32)[..., None] / 255
            tinted = np.clip(np.array(colour, np.float32) * (0.5 + 1.7 * light) + 90 * light ** 2, 0, 255)
            vinyl = _vinyl(name, data, saved("vinyl"))
            still = Image.composite(Image.fromarray(tinted.astype(np.uint8)), still, vinyl)
        # the label: the art turned a step at a time, laid into the picture and lit as the blank one was
        if art is None:
            art = Image.new("RGB", (400, 400), (242, 166, 90))
        art = art.resize((400, 400), Image.LANCZOS)
        round_ = Image.new("L", (400, 400))
        ImageDraw.Draw(round_).ellipse((0, 0, 399, 399), fill=255)
        rows, wanted = [], []
        for (x, y), (u, v) in zip(data["square"], ((0, 0), (400, 0), (400, 400), (0, 400))):
            rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
            wanted += [u, v]
        coeffs = tuple(np.linalg.solve(np.array(rows, float), np.array(wanted, float)))
        spindle = _mask([_hull(meta["spindle"])])
        cover = saved("cover") or ImageChops.subtract(label, spindle)
        shade = still.convert("L").point(lambda v: min(255, int(v * 1.12))).convert("RGB")
        turns = TURN if rpm == 33 else 13
        self.frames = []
        for n in range(turns):
            spun = art.rotate(-360 * n / turns, Image.BICUBIC)
            laid = spun.transform(AREA, Image.PERSPECTIVE, coeffs, Image.BICUBIC)
            self.frames.append(Image.composite(ImageChops.multiply(laid, shade), still, cover))
        self.arms = [(Image.open(os.path.join(folder, f"arm-{inches}-{k:02d}.png")).convert("RGBA"), tuple(at))
                     for k, at in enumerate(data["arms"])]

    def base(self, img, g):
        pass

    def draw(self, img, g, n, done):
        img.paste(self.frames[n % len(self.frames)], (0, 0))
        arm, at = self.arms[round(done * (len(self.arms) - 1))]
        img.paste(arm, at, arm)


def has(name):
    return os.path.isfile(os.path.join(FOLDER, name, "meta.json"))


def deck(name):
    return SimpleNamespace(Deck=lambda *args: Photo(name, *args), ZOOM=1)
