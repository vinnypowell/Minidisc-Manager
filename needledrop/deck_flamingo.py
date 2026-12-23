"""An upright portable linear tracking turntable in the manner of Sony's PS-F9 "Flamingo": the record stands behind a narrow
off-white body, its round clamp head over the label, and the stylus carriage climbs the window down the front.

It is seen a little from one side and above. Positions are those of a view from straight ahead, plus z, how far something
stands out in front of the record."""
import math

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from deck_common import flat_records

X, Y = 318, 282                                  # the record's centre
# record and label radius: 12", 10", 7"
SIZES = {12: (212, 82), 10: (176, 82), 7: (123, 66)}
HALF, FOOT = 68, 540                             # half the body's width, and where it ends
WHITE, EDGE, NAVY, DARK = (226, 224, 216), (150, 148, 142), (34, 42, 66), (20, 20, 24)
ZOOM = 1
YAW, PITCH, EYE = math.radians(26), math.radians(9), 1300.0
BACK, FRONT = 6, 50                              # where the body's back and face are, in front of the record


def _project(x, y, z=0):
    u, v = x - X, y - Y
    u, z = u * math.cos(YAW) + z * math.sin(YAW), z * math.cos(YAW) - u * math.sin(YAW)
    v, z = v * math.cos(PITCH) + z * math.sin(PITCH), z * math.cos(PITCH) - v * math.sin(PITCH)
    k = EYE / (EYE - z)
    return X - 8 + u * k, Y + v * k


def _warp(layer, origin, z, fine):
    """A flat layer as it looks from the viewing angle, filling the 660 x 600 area. origin is the flat position of its top
    left corner, and fine is how many of its pixels make one flat unit."""
    rows, wanted = [], []
    for px, py in ((0, 0), (layer.width, 0), (layer.width, layer.height), (0, layer.height)):
        x, y = _project(origin[0] + px / fine, origin[1] + py / fine, z)
        x, y = 2 * x, 2 * y                                     # drawn twice size and reduced
        rows += [[x, y, 1, 0, 0, 0, -px * x, -px * y], [0, 0, 0, x, y, 1, -py * x, -py * y]]
        wanted += [px, py]
    coeffs = np.linalg.solve(np.array(rows, float), np.array(wanted, float))
    big = layer.transform((1320, 1200), Image.PERSPECTIVE, tuple(coeffs), Image.BICUBIC)
    return big.resize((660, 600), Image.LANCZOS)


def _body():
    """The deck itself, which never moves: its face, stood out from the record with solid sides, and its shadow."""
    s = 3
    img = Image.new("RGBA", (660 * s, 600 * s))
    g = ImageDraw.Draw(img)
    box = lambda x0, y0, x1, y1, r, fill, outline=None, width=1: g.rounded_rectangle(
        (x0 * s, y0 * s, x1 * s, y1 * s), r * s, fill=fill, outline=outline, width=width * s)
    disc = lambda x, y, r, fill, outline=None, width=1: g.ellipse(
        ((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s), fill=fill, outline=outline, width=width * s)
    for side in (-1, 1):                                                   # the two feet it stands on
        x = X + side * (HALF - 4)
        box(x - 19, FOOT - 2, x + 19, FOOT + 15, 3, (62, 64, 72), (108, 110, 120))
    disc(X, Y, HALF, WHITE)                                               # the face: a column with a round head
    box(X - HALF, Y, X + HALF, FOOT, 7, WHITE)
    g.arc(((X - HALF) * s, (Y - HALF) * s, (X + HALF) * s, (Y + HALF) * s), 180, 360, fill=(250, 249, 244), width=2 * s)
    g.line(((X - HALF + 1) * s, Y * s, (X - HALF + 1) * s, (FOOT - 7) * s), fill=(246, 245, 240), width=2 * s)
    disc(X, Y, HALF - 9, NAVY)                                             # the clamp: blue ring, black face, silver centre
    disc(X, Y, HALF - 17, DARK, (84, 92, 120))
    for r, shade in ((30, 96), (28, 132), (22, 148), (14, 160), (7, 172)):
        disc(X, Y, r, (shade, shade + 2, shade + 10))
    g.arc(((X - 43) * s, (Y - 43) * s, (X + 43) * s, (Y + 43) * s), 200, 290, fill=(120, 130, 168), width=2 * s)
    top = Y + HALF + 8
    box(X - 30, top, X + 30, FOOT - 54, 4, DARK, EDGE)                     # the window the carriage runs in
    for i in range(9):
        y = top + 14 + i * (FOOT - 54 - top - 22) / 9
        g.line(((X - 24) * s, y * s, (X - 8) * s, y * s), fill=(120, 122, 134), width=s)
    g.line(((X + 12) * s, (top + 7) * s, (X + 12) * s, (FOOT - 61) * s), fill=(96, 98, 110), width=3 * s)    # its rod
    box(X - HALF, FOOT - 46, X + HALF, FOOT - 43, 0, NAVY)                 # the band above the controls
    box(X - 56, FOOT - 36, X + 8, FOOT - 9, 3, (168, 168, 164), (128, 128, 124))     # cueing bar
    for i in range(3):                                                     # keys
        y = FOOT - 37 + i * 11
        box(X + 26, y, X + 56, y + 8, 2, (146, 147, 150), (100, 102, 108))
    face = _warp(img, (0, 0), FRONT, s)
    outline = img.getchannel("A")
    solid = Image.new("RGBA", (660, 600))
    steps = 24
    for i in range(steps):                                                 # the sides, from the back forwards
        tone = 0.42 + 0.3 * i / steps
        slab = Image.new("RGBA", img.size, (int(226 * tone), int(224 * tone), int(216 * tone), 0))
        slab.putalpha(outline)
        solid.alpha_composite(_warp(slab, (0, 0), BACK + (FRONT - BACK) * i / steps, s))
    solid.alpha_composite(face)
    shadow = Image.new("RGBA", (660, 600))
    cast = _warp(img, (14, 12), 0, s).getchannel("A")
    shadow.putalpha(cast.point(lambda v: v * 50 // 100).filter(ImageFilter.GaussianBlur(8)))
    shadow.alpha_composite(solid)
    return shadow


class Deck:
    def __init__(self, art, inches, rpm, colour):
        self.radius, self.label = SIZES[inches]
        flat = flat_records(art, self.radius, self.label, rpm, colour, sheen=False)
        self.records = [_warp(f, (X - self.radius, Y - self.radius), 0, 2) for f in flat]
        # the record's thickness: its outline again, a little further back
        tone = tuple(int(c * 0.6) for c in colour) if colour else (62, 58, 72)
        edge = Image.new("RGBA", flat[0].size, tone + (0,))
        edge.putalpha(flat[0].getchannel("A"))
        self.edge = _warp(edge, (X - self.radius, Y - self.radius), -7, 2)
        self.body = _body()

    def base(self, img, g):
        img.paste(self.edge, (0, 0), self.edge)

    def draw(self, img, g, n, done):
        record = self.records[n % len(self.records)]
        img.paste(record, (0, 0), record)
        img.paste(self.body, (0, 0), self.body)
        # the carriage starts at the outer groove, at the bottom, and climbs towards the label
        low = min(FOOT - 70, Y + self.radius - 12)
        high = min(low - 24, max(Y + HALF + 20, Y + self.label + 8))
        y = low - done * (low - high)
        four = lambda x0, y0, x1, y1, z: [_project(x, y, z) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        back, front = four(X - 16, y - 8, X + 22, y + 8, FRONT), four(X - 16, y - 8, X + 22, y + 8, FRONT + 9)
        g.polygon([back[0], back[3], front[3], front[0]], fill=(30, 46, 88))             # its side
        g.polygon([back[0], back[1], front[1], front[0]], fill=(96, 122, 188))
        g.polygon(front, fill=(58, 84, 150), outline=(206, 212, 228))
        g.polygon(four(X - 11, y - 3, X + 1, y + 3, FRONT + 9), fill=(232, 234, 240))
        g.polygon(four(X + 9, y - 3, X + 15, y + 3, FRONT + 9), fill=(255, 176, 70))
