"""Three older record players, seen at the same angle as the linear tracking deck: a 1970s walnut hi-fi deck, a 1960s
suitcase portable and a wind-up gramophone."""
import math
from types import SimpleNamespace

from PIL import Image, ImageDraw, ImageFilter

from deck_classic import ARM, PIVOT, _arm
from deck_common import CX, CY, H, R, SIZES, W, flat_records
from deck_linear import RECORD, PLATTER, _drum, _outline, _project, _tilt

AREA = (660, 600)
CASE = (CX - 290, CY - 288, CX + 324, CY + 288)          # the box under each player, in flat positions


class _Pen:
    """Drawing in screen positions onto a picture three times size, for smooth edges."""

    def __init__(self):
        self.img = Image.new("RGBA", (3 * AREA[0], 3 * AREA[1]))
        self.g = ImageDraw.Draw(self.img)

    def polygon(self, points, fill=None, outline=None, width=1):
        self.g.polygon([(3 * x, 3 * y) for x, y in points], fill=fill)
        if outline:
            self.line(list(points) + [points[0]], outline, width)

    def line(self, points, fill=None, width=1, joint="curve"):
        self.g.line([(3 * x, 3 * y) for x, y in points], fill=fill, width=int(3 * width), joint=joint)

    def ellipse(self, x, y, rx, ry, fill=None, outline=None, width=1):
        self.g.ellipse((3 * (x - rx), 3 * (y - ry), 3 * (x + rx), 3 * (y + ry)), fill=fill, outline=outline, width=int(3 * width))

    def done(self):
        return self.img.resize(AREA, Image.LANCZOS)


def _case(pen, side, top, lit, deep):
    """The box: its shadow, its front and its lid."""
    x0, y0, x1, y1 = CASE
    corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
    up = [_project(x, y, 0) for x, y in corners]
    down = [_project(x, y, -deep) for x, y in corners]
    pen.polygon([(x, y + 14) for x, y in (up[0], up[1], down[2], down[3])], fill=(0, 0, 0, 90))
    pen.polygon([up[3], up[2], down[2], down[3]], fill=side)
    pen.polygon(up, fill=top, outline=lit, width=2)


def _platter(pen, radius, rim, mat):
    pen.polygon(_outline(CX + 7, CY + 10, R + 16, 0), fill=(0, 0, 0, 70))
    _drum(pen, CX, CY, R + 9, 2, PLATTER, rim, rim + (255,), tuple(min(255, c + 50) for c in rim))
    pen.polygon(_outline(CX, CY, R + 1, PLATTER), fill=mat)
    for r in range(R - 14, radius, -26):
        ring = _outline(CX, CY, r, PLATTER)
        pen.line(ring + ring[:1], fill=tuple(min(255, c + 22) for c in mat[:3]) + (255,), width=1.5)


def _simple_arm(tube, lit, head, width):
    """A plain thick arm hanging from the middle of the picture (the pivot) to its head at the stylus."""
    s, half = 3, int(ARM) + 34
    img = Image.new("RGBA", (2 * half * s, 2 * half * s))
    g = ImageDraw.Draw(img)
    at = lambda x, y: ((half + x) * s, (half + y) * s)
    line = [at(0, 0), at(0, ARM * 0.55), at(8, ARM - 40), at(0, ARM - 14)]
    for colour, wide, across in ((tube, width, 0), (lit, width * 0.3, -width * 0.2)):
        g.line([(x + across * s, y) for x, y in line], fill=colour, width=int(wide * s), joint="curve")
    g.ellipse((*at(-width, -width), *at(width, width)), fill=tube, outline=lit, width=2 * s)
    head(g, at, s)
    small = img.resize((2 * half, 2 * half), Image.LANCZOS)
    shadow = Image.new("RGBA", small.size, (0, 0, 0, 0))
    shadow.putalpha(small.getchannel("A").point(lambda v: v * 45 // 100))
    return small, shadow.filter(ImageFilter.GaussianBlur(4))


class _Player:
    """What the three share: the still parts, the turning record and a pivoted arm."""
    height = 52                                          # how high the arm is

    def __init__(self, art, inches, rpm, colour):
        self.radius, self.label = SIZES[inches]
        self.records = [_tilt(f, (CX - self.radius, CY - self.radius), RECORD, 2)
                        for f in flat_records(art, self.radius, self.label, rpm, colour, sheen=False)]
        self.rim = tuple(int(c * 0.6) for c in colour) if colour else (48, 44, 58)
        self.arm, self.turned = self.make_arm(), (None, None, None)
        self.still, self.over = self.parts()

    def base(self, img, g):
        img.paste(self.still, (0, 0), self.still)
        _drum(g, CX, CY, self.radius, PLATTER, RECORD - 1, self.rim, self.rim, self.rim)

    def draw(self, img, g, n, done):
        record, at = self.records[n % len(self.records)]
        img.paste(record, at, record)
        _drum(g, CX, CY, 7, RECORD, RECORD + 17, (190, 192, 204), (232, 234, 242), (255, 255, 255))     # spindle
        outer, inner = self.radius - 10, self.label + 18
        radius = outer - done * (outer - inner)
        base = math.dist(PIVOT, (CX, CY))
        away = math.atan2(PIVOT[1] - CY, PIVOT[0] - CX)
        spread = math.acos(max(-1.0, min(1.0, (radius ** 2 + base ** 2 - ARM ** 2) / (2 * radius * base))))
        tip = (CX + radius * math.cos(away + spread), CY + radius * math.sin(away + spread))
        swing = round(math.degrees(math.atan2(tip[0] - PIVOT[0], tip[1] - PIVOT[1])), 1)
        if self.turned[0] != swing:
            arm, shadow = (part.rotate(swing, Image.BICUBIC) for part in self.arm)
            left, top = PIVOT[0] - arm.width // 2, PIVOT[1] - arm.height // 2
            self.turned = (swing, _tilt(arm, (left, top), self.height), _tilt(shadow, (left + 10, top + 12), RECORD))
        _, (arm, arm_at), (shadow, shadow_at) = self.turned
        img.paste(shadow, shadow_at, shadow)
        img.paste(arm, arm_at, arm)
        if self.over:
            img.paste(self.over, (0, 0), self.over)


class Walnut(_Player):
    """A 1970s hi-fi deck: walnut plinth, silver top plate, the long arm with its counterweight."""
    height = 44

    def make_arm(self):
        return _arm()

    def parts(self):
        pen = _Pen()
        _case(pen, (88, 50, 28, 255), (132, 80, 44, 255), (190, 136, 92, 255), 56)
        x0, y0, x1, y1 = CASE
        for i in range(9):                                                   # the grain
            y = y0 + 30 + i * 64
            pen.line([_project(x, y + 9 * math.sin(x / 90 + i), 0) for x in range(int(x0) + 4, int(x1) - 3, 24)],
                     fill=(108, 63, 34, 255), width=1.5)
        for part in (-16, -30, -44):
            pen.line([_project(x, y1, part) for x in (x0 + 2, x1 - 2)], fill=(66, 36, 20, 255), width=1.5)
        _platter(pen, self.radius, (168, 170, 180), (26, 24, 28, 255))
        _drum(pen, *PIVOT, 36, 0, 14, (150, 152, 162), (112, 114, 124, 255), (220, 222, 230, 255))
        _drum(pen, *PIVOT, 17, 14, self.height - 4, (170, 172, 184), (180, 182, 192, 255), (240, 242, 248, 255))
        for dx in (0, 34):                                                   # speed and start knobs
            _drum(pen, x0 + 34 + dx, y1 - 30, 13, 0, 14, (178, 180, 190), (214, 216, 224, 255), (248, 249, 253, 255))
        return pen.done(), None


class Suitcase(_Player):
    """A 1960s portable: a red case with its lid up, a cream motor board and a chunky arm."""

    def make_arm(self):
        def head(g, at, s):
            g.rounded_rectangle((*at(-17, ARM - 50), *at(17, ARM + 2)), 9 * s, fill=(226, 214, 184), outline=(150, 136, 108), width=2 * s)
            g.rectangle((*at(-9, ARM - 40), *at(9, ARM - 20)), fill=(176, 36, 40))
        return _simple_arm((214, 202, 172), (250, 242, 220), head, 16)

    def parts(self):
        pen = _Pen()
        x0, y0, x1, y1 = CASE
        red, dark = (156, 36, 42, 255), (108, 22, 30, 255)
        lid = lambda inset, h0, h1: [_project(x0 + inset, y0, h0), _project(x1 - inset, y0, h0),
                                     _project(x1 - inset, y0 - 14, h1), _project(x0 + inset, y0 - 14, h1)]
        pen.polygon(lid(0, 0, 165), fill=red, outline=(214, 96, 96, 255), width=2)
        pen.polygon(lid(20, 14, 148), fill=(226, 214, 184, 255), outline=(150, 136, 108, 255), width=2)
        for i in range(1, 12):                                               # the cloth in the lid
            x = x0 + 20 + i * (x1 - x0 - 40) / 12
            pen.line([_project(x, y0, 18), _project(x, y0 - 13, 143)], fill=(204, 190, 158, 255), width=2)
        _case(pen, dark, red, (214, 96, 96, 255), 66)
        board = [_project(x, y, 0) for x, y in ((x0 + 18, y0 + 16), (x1 - 18, y0 + 16), (x1 - 18, y1 - 16), (x0 + 18, y1 - 16))]
        pen.polygon(board, fill=(226, 214, 184, 255), outline=(150, 136, 108, 255), width=2)
        grille = [_project(x, y1, h) for x, h in ((x0 + 120, -12), (x1 - 120, -12), (x1 - 120, -54), (x0 + 120, -54))]
        pen.polygon(grille, fill=(190, 158, 96, 255), outline=(236, 214, 156, 255), width=2)
        for i in range(1, 26):
            x = x0 + 120 + i * (x1 - x0 - 240) / 26
            pen.line([_project(x, y1, -15), _project(x, y1, -51)], fill=(132, 104, 56, 255), width=1.5)
        for x in (x0 + 50, x1 - 50):                                         # catches
            pen.polygon([_project(x + dx, y1, h) for dx, h in ((-16, -18), (16, -18), (16, -40), (-16, -40))],
                        fill=(206, 208, 216, 255), outline=(250, 250, 255, 255))
        _platter(pen, self.radius, (170, 160, 136), (112, 26, 34, 255))
        _drum(pen, *PIVOT, 34, 0, self.height - 6, (206, 194, 164), (226, 214, 184, 255), (250, 242, 220, 255))
        for i, x in enumerate((x0 + 46, x0 + 92)):
            _drum(pen, x, y1 - 46, 17, 0, 18, (96, 26, 32), (226, 214, 184, 255) if i else (206, 208, 216, 255), (250, 250, 255, 255))
        return pen.done(), None


class Gramophone(_Player):
    """A wind-up gramophone: an oak case, a winding handle, a soundbox on a nickel arm and a brass horn."""
    height = 58

    def make_arm(self):
        def head(g, at, s):
            for r, fill in ((27, (138, 142, 152)), (23, (214, 218, 228)), (17, (60, 56, 62)), (8, (196, 200, 210))):
                g.ellipse((*at(-r, ARM - 24 - r), *at(r, ARM - 24 + r)), fill=fill, outline=(240, 242, 248), width=s)
        return _simple_arm((168, 172, 184), (244, 246, 252), head, 13)

    def parts(self):
        pen = _Pen()
        x0, y0, x1, y1 = CASE
        _case(pen, (86, 56, 30, 255), (128, 88, 48, 255), (188, 144, 92, 255), 72)
        inner = [_project(x, y1, h) for x, h in ((x0 + 36, -14), (x1 - 36, -14), (x1 - 36, -58), (x0 + 36, -58))]
        pen.polygon(inner, fill=(104, 68, 36, 255), outline=(176, 130, 80, 255), width=2)
        _platter(pen, self.radius, (176, 178, 188), (42, 74, 52, 255))
        _drum(pen, *PIVOT, 28, 0, self.height - 6, (164, 168, 180), (196, 200, 210, 255), (244, 246, 252, 255))
        hx, hy = _project(x1, CY + 90, -30)                                  # the winding handle
        pen.line([(hx - 4, hy), (hx + 26, hy + 4), (hx + 26, hy + 46), (hx + 50, hy + 50)], fill=(190, 194, 206, 255), width=7)
        pen.line([(hx + 44, hy + 50), (hx + 66, hy + 53)], fill=(60, 34, 20, 255), width=15)
        return pen.done(), self.horn()

    def horn(self):
        """A brass flower horn rising from the front left corner and leaning back over the record."""
        pen = _Pen()
        brass = lambda f: (min(255, int(198 * f)), min(255, int(150 * f)), min(255, int(62 * f)), 255)
        foot = _project(CASE[0] + 40, CY + 150, 0)
        mouth, rx, ry = (142, 104), 100, 92
        neck = [foot, (foot[0] - 30, foot[1] - 60), (foot[0] - 28, foot[1] - 135), (foot[0] - 4, foot[1] - 200), (mouth[0] - 10, mouth[1] + 40)]
        for width, shade in ((26, 0.55), (19, 0.85), (7, 1.25)):
            pen.line(neck, fill=brass(shade), width=width)
        pen.ellipse(foot[0], foot[1], 24, 13, fill=brass(0.6), outline=brass(1.2), width=2)
        petals = 10
        edge = lambda k, grow=1.0: (mouth[0] + rx * grow * math.cos(k * 2 * math.pi / petals),
                                    mouth[1] + ry * grow * math.sin(k * 2 * math.pi / petals))
        for k in range(petals):                                              # the scalloped bell
            curve = [edge(k + i / 8, 1 + 0.09 * math.sin(math.pi * i / 8)) for i in range(9)]
            shade = 0.82 + 0.3 * math.cos((k + 0.5) * 2 * math.pi / petals - math.radians(235))
            pen.polygon([mouth] + curve, fill=brass(shade))
            pen.line(curve, fill=brass(1.35), width=2)
        for k in range(petals):
            pen.line([mouth, edge(k)], fill=brass(0.62), width=1.5)
        for i, (f, shade) in enumerate(((0.62, 0.8), (0.46, 0.66), (0.32, 0.5), (0.2, 0.34), (0.11, 0.2))):
            pen.ellipse(mouth[0] + i * 3, mouth[1] + i * 4, rx * f, ry * f, fill=brass(shade))
        return pen.done()


walnut, suitcase, gramophone = (SimpleNamespace(Deck=kind, ZOOM=0.82) for kind in (Walnut, Suitcase, Gramophone))
