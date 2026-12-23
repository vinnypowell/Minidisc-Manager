"""A linear tracking turntable seen at an angle: the arm runs on two rails across the record."""
import math

from PIL import Image, ImageDraw, ImageFilter

from deck_common import CX, CY, H, R, SIZES, W, flat_records

RAIL = CY - 112                                  # the rails run across, behind the spindle
ZOOM = 0.82

REACH = CY - RAIL                                # from the rails forward to the stylus


def _arm():
    """The short arm that hangs forward from the carriage, with its headshell and cartridge, and its shadow. The rails'
    middle is the middle of the picture, the stylus is REACH below it. Drawn three times size and reduced."""
    s, half = 3, REACH + 24
    img = Image.new("RGBA", (2 * half * s, 2 * half * s))
    g = ImageDraw.Draw(img)
    at = lambda x, y: ((half + x) * s, (half + y) * s)
    shape = lambda points, fill, outline=None: g.polygon([at(*p) for p in points], fill=fill, outline=outline, width=s)

    def tube(points, width, colour, across=0.0):
        line = [at(x + across, y) for x, y in points]
        g.line(line, fill=colour, width=int(width * s), joint="curve")
        for x, y in (line[0], line[-1]):
            r = width * s / 2
            g.ellipse((x - r, y - r, x + r, y + r), fill=colour)

    end = REACH - 58
    tube([(0, 0), (0, end)], 12, (84, 84, 94))
    tube([(0, 0), (0, end)], 9, (178, 181, 191))
    tube([(0, 0), (0, end)], 3, (246, 247, 252), -1.8)
    g.rounded_rectangle((*at(-9, end - 8), *at(9, end + 8)), 3 * s, fill=(120, 122, 132), outline=(214, 216, 224), width=s)
    # headshell and cartridge, square to the rails as a linear tracker's always is
    here = lambda along, across: (-across, end + 6 + along)
    length = REACH - end - 6
    tube([here(12, -9), here(18, -24), here(30, -27)], 2.6, (206, 208, 216))          # finger lift
    shape([here(0, -6), here(10, -13), here(34, -14), here(38, -9), here(38, 9), here(34, 14), here(10, 13), here(0, 6)],
          (44, 42, 50), (168, 170, 180))
    for across in (-8, 8):                                                              # the two cartridge screws
        x, y = here(17, across)
        g.ellipse((*at(x - 2.6, y - 2.6), *at(x + 2.6, y + 2.6)), fill=(218, 220, 228), outline=(90, 90, 100), width=s)
    # the red, faceted stylus body, in the manner of an Ortofon 2M Red
    shape([here(22, -15), here(36, -16), here(56, -8), here(58, -4), here(58, 4), here(56, 8), here(36, 16), here(22, 15)],
          (196, 26, 40), (110, 10, 22))
    shape([here(23, -13), here(35, -14), here(54, -7), here(35, -6), here(23, -6)], (234, 62, 70))        # the lit facet
    shape([here(23, 6), here(35, 6), here(54, 7), here(35, 14), here(23, 13)], (146, 14, 28))             # the shaded one
    shape([here(36, -6), here(54, -7), here(58, -3), here(58, 3), here(54, 7), here(35, 6)], (214, 38, 50))
    g.line((at(*here(36, -16)), at(*here(35, -6))), fill=(255, 130, 130), width=s)
    g.line((at(*here(36, 16)), at(*here(35, 6))), fill=(120, 8, 20), width=s)
    shape([here(19, -13), here(25, -13), here(25, 13), here(19, 13)], (20, 19, 23))                       # where it meets the black body
    tube([here(55, 0), here(length, 0)], 2.4, (232, 234, 240))                           # cantilever and tip
    small = img.resize((2 * half, 2 * half), Image.LANCZOS)
    shadow = Image.new("RGBA", small.size, (0, 0, 0, 0))
    shadow.putalpha(small.getchannel("A").point(lambda v: v * 45 // 100))
    return small, shadow.filter(ImageFilter.GaussianBlur(4))


def _box(g, x0, y0, x1, y1, low, high, top, front, edge):
    """A solid block: the side that can be seen, the front and the top."""
    side = tuple(int(c * 0.7) for c in front)
    for x, seen in ((x1, x1 < CX), (x0, x0 > CX)):
        if seen:
            g.polygon([_project(x, y0, high), _project(x, y1, high), _project(x, y1, low), _project(x, y0, low)], fill=side)
    g.polygon([_project(x0, y1, high), _project(x1, y1, high), _project(x1, y1, low), _project(x0, y1, low)], fill=front)
    lid = [_project(x, y, high) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    g.polygon(lid, fill=top)
    g.line([lid[3], lid[2]], fill=edge, width=2)


def _rails():
    """The two chrome rails from post to post, and the shadow they throw. Drawn twice size and reduced."""
    img = Image.new("RGBA", (2 * W, 2 * H))
    g = ImageDraw.Draw(img)
    left, right = TOWERS
    line = lambda x0, y, h, width, fill: g.line([tuple(2 * c for c in _project(x, y, h)) for x in (x0, right)], fill=fill, width=2 * width)
    for y in (RAIL - 9, RAIL + 7):
        line(left, y, 60, 9, (78, 80, 90, 255))
        line(left, y, 61, 6, (176, 179, 190, 255))
        line(left, y, 63, 2, (248, 249, 253, 255))
    rails = img.resize((W, H), Image.LANCZOS)
    img = Image.new("RGBA", (W, H))
    g = ImageDraw.Draw(img)
    g.line([_project(x, RAIL + 24, RECORD) for x in (left + 36, right - 50)], fill=(0, 0, 0, 90), width=16)
    return rails, img.filter(ImageFilter.GaussianBlur(5))


def _posts(g):
    for x in TOWERS:
        _box(g, x - 18, RAIL - 26, x + 18, RAIL + 24, 0, 68, (188, 190, 200), (112, 114, 126), (240, 242, 248))


def _carriage(g, x):
    """The housing that rides the rails and carries the arm, with its lamp."""
    _box(g, x - 30, RAIL - 22, x + 30, RAIL + 22, 48, 76, (58, 55, 66), (30, 28, 36), (190, 192, 202))
    _box(g, x - 20, RAIL - 12, x + 20, RAIL + 8, 76, 79, (184, 186, 196), (110, 112, 122), (240, 242, 248))
    lx, ly = _project(x, RAIL + 22, 62)
    g.ellipse((lx - 4, ly - 4, lx + 4, ly + 4), fill=(255, 176, 70), outline=(120, 70, 20))


# The deck is drawn flat, then seen from the front and above. Flat positions are those of a view from straight overhead
# (CX, CY, RAIL); heights are how far something stands above the top of the plinth.
TILT, EYE, SCALE = math.radians(38), 1400.0, 0.92
SX, SY = 310, 300                                # where the middle of the platter's foot lands on the screen
PLATTER, RECORD, ARM_AT = 22, 27, 52             # heights of the platter's top, the record's top and the arm
TOWERS = (CX - 286, CX + 300)                    # the posts that hold the rails
PLINTH = (CX - 292, CY - 290, CX + 326, CY + 290)
DEEP = 30                                        # thickness of the plinth


def _project(x, y, h=0):
    """Screen position of the flat point (x, y) at height h."""
    u, v = (x - CX) * SCALE, (y - CY) * SCALE
    depth = EYE - v * math.sin(TILT) - h * math.cos(TILT)
    return SX + EYE * u / depth, SY + EYE * (v * math.cos(TILT) - h * math.sin(TILT)) / depth


def _tilt(layer, origin, h, fine=1):
    """(picture, screen position): a flat layer as it looks lying at height h. origin is the flat position of its top left
    corner, and fine is how many of its pixels make one flat unit."""
    ox, oy = origin
    wide, high = layer.width / fine, layer.height / fine
    corners = [_project(x, y, h) for x in (ox, ox + wide) for y in (oy, oy + high)]
    left, top = math.floor(min(x for x, _ in corners)), math.floor(min(y for _, y in corners))
    right, bottom = math.ceil(max(x for x, _ in corners)), math.ceil(max(y for _, y in corners))
    s, c = math.sin(TILT), math.cos(TILT)
    # backwards, from a screen point (a, b) from the middle: u = a (EYE c - h) / d, v = (b (EYE - h c) + EYE h s) / d,
    # where d = EYE c + b s. Pillow wants that as a ratio of straight-line terms in the output's own pixels.
    a0, b0 = left - SX + 0.0, top - SY + 0.0
    d0 = EYE * c + b0 * s                            # d at the top of the picture
    u = (EYE * c - h) * fine / SCALE                 # flat x = px + a u / d
    v0, v1 = EYE * h * s * fine / SCALE, (EYE - h * c) * fine / SCALE      # flat y = py + (v0 + b v1) / d
    px, py = (CX - ox) * fine, (CY - oy) * fine
    step = 0.5                                       # drawn twice size and reduced
    coeffs = (u * step / d0, px * s * step / d0, (u * a0 + px * d0) / d0,
              0.0, (v1 + py * s) * step / d0, (v0 + v1 * b0 + py * d0) / d0,
              0.0, s * step / d0)
    size = (right - left, bottom - top)
    big = layer.transform((2 * size[0], 2 * size[1]), Image.PERSPECTIVE, coeffs, Image.BICUBIC)
    return big.resize(size, Image.LANCZOS), (left, top)


def _outline(x, y, r, h):
    """The screen outline of a circle of radius r lying at height h."""
    return [_project(x + r * math.cos(a), y + r * math.sin(a), h) for a in (i * math.pi / 60 for i in range(120))]


def _drum(g, x, y, r, low, high, side, top, edge):
    """A solid cylinder standing from height low to high, its wall lit from the left."""
    steps = max(2, int(high - low))
    for i in range(steps):
        ring = _outline(x, y, r, low + (high - low) * i / steps)
        g.polygon(ring, fill=tuple(int(c * (0.55 + 0.45 * i / steps)) for c in side))
    cap = _outline(x, y, r, high)
    g.polygon(cap, fill=top)
    g.line(cap + cap[:1], fill=edge, width=2, joint="curve")


def _deck(radius):
    """The parts that never move: the plinth, the platter and the foot of the arm. Drawn twice size and reduced."""
    img = Image.new("RGBA", (2 * W, 2 * H))
    g = ImageDraw.Draw(img)

    class Twice:                                  # the drawing calls, in screen pixels
        def polygon(self, points, **kw):
            g.polygon([(2 * x, 2 * y) for x, y in points], **kw)

        def line(self, points, width=1, **kw):
            g.line([(2 * x, 2 * y) for x, y in points], width=2 * width, **kw)

    pen = Twice()
    x0, y0, x1, y1 = PLINTH
    top = [_project(x, y, 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    low = [_project(x, y, -DEEP) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    shade = Image.new("L", (W, H))
    ImageDraw.Draw(shade).polygon([(x, y + 16) for x, y in (top[0], top[1], low[2], low[3])], fill=170)
    shade = shade.filter(ImageFilter.GaussianBlur(12)).resize(img.size)
    img.paste((0, 0, 0, 255), (0, 0), shade)
    pen.polygon([top[3], top[2], low[2], low[3]], fill=(96, 56, 32, 255))                       # walnut front
    for part, tone in ((0.22, (122, 76, 44)), (0.45, (72, 40, 24)), (0.68, (116, 70, 40)), (0.85, (80, 46, 27))):     # its grain
        pen.line([tuple(a + (b - a) * part for a, b in zip(top[i], low[i])) for i in (3, 2)], fill=tone + (255,), width=2)
    pen.line([low[3], low[2]], fill=(44, 24, 14, 255), width=2)
    pen.polygon(top, fill=(132, 132, 138, 255))                                                 # brushed aluminium
    for y in range(int(y0) + 4, int(y1), 5):
        shade = 122 + (y * 37) % 23
        pen.line([_project(x0 + 3, y, 0), _project(x1 - 3, y, 0)], fill=(shade, shade, shade + 6, 255), width=1)
    for a, b in ((3, 0), (1, 2), (0, 1)):                                                       # walnut edging
        pen.line([top[a], top[b]], fill=(96, 56, 32, 255), width=5)
    pen.line([top[3], top[2]], fill=(196, 150, 108, 255), width=2)
    for i in range(3):                                                                          # piano keys
        x = x1 - 74 + i * 23
        _box(pen, x, y1 - 40, x + 19, y1 - 10, 0, 9, (214, 216, 224, 255), (130, 132, 142, 255), (250, 250, 255, 255))
    pen.polygon(_outline(CX + 7, CY + 10, R + 20, 0), fill=(27, 24, 33, 255))                   # the platter's shadow
    _drum(pen, CX, CY, R + 12, 2, PLATTER, (150, 152, 164), (116, 118, 130, 255), (206, 208, 220, 255))
    mat = _outline(CX, CY, R + 2, PLATTER)
    pen.polygon(mat, fill=(24, 22, 28, 255))
    if radius < R:                                # the mat shows round a smaller record
        for r in range(R, radius, -22):
            ring = _outline(CX, CY, r, PLATTER)
            pen.line(ring + ring[:1], fill=(52, 48, 62, 255), width=2)
    for i in range(96):                                                                          # strobe dots
        a = i * math.pi / 48
        px, py = _project(CX + (R + 7) * math.cos(a), CY + (R + 7) * math.sin(a), PLATTER)
        pen.polygon([(px - 1.6, py), (px, py - 1.2), (px + 1.6, py), (px, py + 1.2)], fill=(40, 40, 48, 255))
    return img.resize((W, H), Image.LANCZOS)


class Deck:
    def __init__(self, art, inches, rpm, colour):
        self.radius, self.label = SIZES[inches]
        self.records = [_tilt(f, (CX - self.radius, CY - self.radius), RECORD, 2)
                        for f in flat_records(art, self.radius, self.label, rpm, colour, sheen=False)]
        self.arm, self.turned = _arm(), (None, None, None)
        self.plinth = _deck(self.radius)
        self.rails, self.rail_shadow = _rails()
        self.rim = tuple(int(c * 0.6) for c in colour) if colour else (48, 44, 58)

    def base(self, img, g):
        img.paste(self.plinth, (0, 0), self.plinth)
        _drum(g, CX, CY, self.radius, PLATTER, RECORD - 1, self.rim, self.rim, self.rim)      # the record's edge

    def draw(self, img, g, n, done):
        record, at = self.records[n % len(self.records)]
        img.paste(record, at, record)
        _drum(g, CX, CY, 7, RECORD, RECORD + 17, (190, 192, 204), (232, 234, 242), (255, 255, 255))     # spindle
        outer, inner = self.radius - 10, self.label + 18
        radius = outer - done * (outer - inner)
        x = round(CX + radius, 1)
        if self.turned[0] != x:                         # it moves very slowly: redraw it only when it has moved
            arm, shadow = self.arm
            left, top = x - arm.width // 2, RAIL - arm.height // 2
            self.turned = (x, _tilt(arm, (left, top), ARM_AT), _tilt(shadow, (left + 10, top + 8), RECORD))
        _, (arm, arm_at), (shadow, shadow_at) = self.turned
        img.paste(self.rail_shadow, (0, 0), self.rail_shadow)
        img.paste(shadow, shadow_at, shadow)
        _posts(g)
        img.paste(arm, arm_at, arm)
        img.paste(self.rails, (0, 0), self.rails)
        _carriage(g, x)
