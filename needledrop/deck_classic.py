"""The turntable seen from straight above, with a pivoted arm."""
import math

from PIL import Image, ImageDraw, ImageFilter

from deck_common import CX, CY, LINE, R, SIZES, flat_records

PIVOT = (598, 92)                                # the tonearm
ZOOM = 0.82


ARM = math.dist(PIVOT, (CX, CY)) * 0.92          # pivot to stylus


def _arm():
    """The tonearm with its counterweight, headshell and cartridge, and its shadow, pointing straight down from the middle of
    a square picture (the pivot), so that turning the picture swings the arm. Drawn three times size and reduced."""
    s, half = 3, int(ARM) + 30                     # room for the counterbalance too
    img = Image.new("RGBA", (2 * half * s, 2 * half * s))
    g = ImageDraw.Draw(img)
    at = lambda x, y: ((half + x) * s, (half + y) * s)
    shape = lambda points, fill, outline=None: g.polygon([at(*p) for p in points], fill=fill, outline=outline, width=s)
    box = lambda x0, y0, x1, y1, r, fill, outline=None: g.rounded_rectangle((*at(x0, y0), *at(x1, y1)), r * s, fill=fill, outline=outline, width=s)

    def tube(points, width, colour, across=0.0):
        line = [at(x + across, y) for x, y in points]
        g.line(line, fill=colour, width=int(width * s), joint="curve")
        for x, y in (line[0], line[-1]):
            r = width * s / 2
            g.ellipse((x - r, y - r, x + r, y + r), fill=colour)

    # counterbalance on its stub behind the pivot: the tracking-force dial, then the heavy barrel, shaded round
    tube([(0, 0), (0, -84)], 7, (150, 152, 160))
    box(-20, -44, 20, -34, 2, (30, 29, 35), (196, 198, 206))                  # the dial, with its marks
    for x in range(-16, 17, 4):
        g.line((at(x, -42), at(x, -37 if x % 8 else -35)), fill=(236, 238, 244), width=s)
    for wide, off, shade in ((30, 0, (70, 72, 82)), (25, -2, (112, 114, 126)), (18, -5, (156, 158, 170)), (10, -8, (198, 200, 212)), (3, -10, (236, 238, 246))):
        box(off - wide, -80, off + wide, -46, 5, shade)
    box(-30, -80, 30, -46, 6, None, (214, 216, 226))
    for y in (-74, -52):
        g.line((at(-29, y), at(29, y)), fill=(52, 52, 62), width=s)
    box(-9, -87, 9, -80, 2, (182, 184, 194), (100, 102, 112))                 # end cap
    # the arm tube: straight, then the bend that carries the headshell in over the grooves
    end = ARM - 58
    path = [(0, 0), (0, end * 0.66)]
    for i in range(1, 13):
        t = i / 12
        path.append((17 * t * t * (3 - 2 * t), end * (0.66 + 0.34 * t)))
    tube(path, 9, (84, 84, 94))
    tube(path, 6.4, (178, 181, 191))
    tube(path, 2.2, (246, 247, 252), -1.2)
    # the locking collar where the headshell plugs in
    box(10, end - 8, 24, end + 8, 3, (120, 122, 132), (214, 216, 224))
    for y in (-4, 0, 4):
        g.line((at(10, end + y), at(24, end + y)), fill=(84, 84, 94), width=s)
    # headshell and cartridge, set at an angle; the stylus is exactly ARM from the pivot
    a, b = (17, end + 6), (0, ARM)
    length = math.dist(a, b)
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    here = lambda along, across: (a[0] + ux * along - uy * across, a[1] + uy * along + ux * across)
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


def _pivot(g):
    """The arm's bearing, which stays still."""
    x, y = PIVOT
    for r, fill, edge in ((36, (42, 39, 48), (84, 78, 96)), (27, (96, 94, 104), (176, 178, 188)), (19, (150, 152, 162), (220, 222, 230))):
        g.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=edge, width=2)


class Deck:
    def __init__(self, art, inches, rpm, colour):
        self.radius, self.label = SIZES[inches]
        self.records = [f.resize((2 * self.radius, 2 * self.radius), Image.LANCZOS)
                        for f in flat_records(art, self.radius, self.label, rpm, colour)]
        self.arm, self.turned = _arm(), (None, None, None)

    def base(self, img, g):
        g.ellipse((CX - R - 14, CY - R - 14, CX + R + 14, CY + R + 14), fill=(30, 27, 35), outline=LINE, width=2)
        if self.radius < R:                                    # the platter's mat shows round a smaller record
            for r in range(R, self.radius, -22):
                g.ellipse((CX - r, CY - r, CX + r, CY + r), fill=(24, 22, 28), outline=(44, 40, 52), width=2)

    def draw(self, img, g, n, done):
        record = self.records[n % len(self.records)]
        img.paste(record, (CX - self.radius, CY - self.radius), record)
        outer, inner = self.radius - 10, self.label + 18
        radius = outer - done * (outer - inner)
        base = math.dist(PIVOT, (CX, CY))
        away = math.atan2(PIVOT[1] - CY, PIVOT[0] - CX)
        spread = math.acos(max(-1.0, min(1.0, (radius ** 2 + base ** 2 - ARM ** 2) / (2 * radius * base))))
        tip = (CX + radius * math.cos(away + spread), CY + radius * math.sin(away + spread))
        swing = round(math.degrees(math.atan2(tip[0] - PIVOT[0], tip[1] - PIVOT[1])), 1)   # from straight down
        if self.turned[0] != swing:                     # it moves very slowly: turn it only when it has moved
            self.turned = (swing, *(part.rotate(swing, Image.BICUBIC) for part in self.arm))
        _, arm, shadow = self.turned
        half = arm.width // 2
        _pivot(g)
        img.paste(shadow, (PIVOT[0] - half + 9, PIVOT[1] - half + 12), shadow)
        img.paste(arm, (PIVOT[0] - half, PIVOT[1] - half), arm)
        g.ellipse((PIVOT[0] - 9, PIVOT[1] - 9, PIVOT[0] + 9, PIVOT[1] + 9), fill=(62, 58, 70), outline=(232, 234, 240), width=2)
