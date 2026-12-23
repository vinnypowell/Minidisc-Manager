"""What the turntable pictures for the TV share: the layout, the pressing's size and colour, and the turning record."""
import re

from PIL import Image, ImageDraw

W, H, FPS = 1280, 720, 10
TURN = 18                                        # frames for one turn: 33 1/3 rpm at 10 frames a second
BG, CARD, LINE, TEXT, DIM = (23, 21, 26), (34, 31, 39), (53, 48, 61), (243, 238, 230), (154, 147, 166)
PURPLE, BLUE, ORANGE, GREEN = (179, 157, 219), (111, 195, 223), (242, 166, 90), (143, 209, 138)
CX, CY, R = 318, 318, 262                        # the record, before the whole deck is reduced to fit


# record and label radius on screen, to scale with the real thing: 12" (and LPs) 302 mm, 10" 250 mm, 7" 175 mm
SIZES = {7: (152, 79), 10: (217, 100), 12: (R, 100)}


def record_size(facts):
    """(inches, rpm) of the pressing, from what the look-up said about it. A 12" at 33 when nothing says otherwise."""
    text = " ".join(str((facts or {}).get(k) or "") for k in ("Size", "Pressing"))
    found = re.search(r'(?<!\d)(7|10|12)\s*"', text)
    inches = int(found.group(1)) if found else 12
    fast = "45 RPM" in text or (inches == 7 and "33" not in text)
    return inches, 45 if fast else 33


# coloured vinyl, by the words Discogs uses in a pressing's description
VINYL = {"orange": (214, 100, 20), "red": (168, 24, 32), "blue": (30, 78, 170), "green": (32, 128, 62), "yellow": (214, 176, 24),
         "purple": (98, 44, 140), "violet": (98, 44, 140), "pink": (214, 92, 144), "turquoise": (20, 148, 150), "teal": (20, 148, 150),
         "brown": (110, 68, 36), "gold": (168, 132, 48), "silver": (140, 142, 152), "grey": (104, 106, 114), "gray": (104, 106, 114),
         "white": (214, 212, 206), "cream": (214, 200, 164), "clear": (118, 128, 140), "transparent": (118, 128, 140)}


def vinyl_colour(facts):
    """The pressing's colour, or None for ordinary black. The first colour named wins ("Red / White Splatter" is red)."""
    words = re.findall(r"[a-z]+", str((facts or {}).get("Pressing") or "").lower())
    return next((VINYL[w] for w in words if w in VINYL), None)


def flat_records(art, radius, labelled, rpm=33, colour=None, sheen=True):
    """One picture of the record, twice size, for each step of a turn. The grooves stay put; the label goes round."""
    s = 2                                        # drawn large and reduced, for smooth edges
    turns = TURN if rpm == 33 else 13            # 45 rpm at 10 frames a second
    d = 2 * radius * s
    disc = Image.new("RGBA", (d, d))
    g = ImageDraw.Draw(disc)
    tone = lambda f: tuple(min(255, int(c * f)) for c in colour) + (255,)
    body, edge, groove = (tone(0.82), tone(1.3), tone(0.62)) if colour else ((12, 11, 14, 255), (70, 64, 82, 255), (32, 29, 38, 255))
    g.ellipse((0, 0, d - 1, d - 1), fill=body, outline=edge, width=3)
    for r in range(labelled + 12, radius - 8, 6):
        a = (radius - r) * s
        g.ellipse((a, a, d - a, d - a), outline=groove, width=2)
    if colour:                                   # a ring that sets the label off from vinyl of a similar shade
        a = (radius - labelled - 5) * s
        g.ellipse((a, a, d - a, d - a), outline=tone(0.45), width=5 * s)
    shine = Image.new("RGBA", (d, d))
    sg = ImageDraw.Draw(shine)
    for start in (20, 200):                      # two soft wedges of light on the vinyl
        for spread, alpha in ((22, 10), (12, 12), (4, 16)):
            sg.pieslice((6, 6, d - 7, d - 7), start - spread, start + spread, fill=(255, 255, 255, alpha))
    hole = (radius - labelled - 6) * s
    ImageDraw.Draw(shine).ellipse((hole, hole, d - hole, d - hole), fill=(0, 0, 0, 0))
    size = 2 * labelled * s
    if art:
        label = art.resize((size, size), Image.LANCZOS).convert("RGBA")
    else:
        label = Image.new("RGBA", (size, size), ORANGE + (255,))
        ImageDraw.Draw(label).rectangle((size // 2 - 8, 20, size // 2 + 8, 90), fill=BG + (255,))
    mask = Image.new("L", (size, size))
    ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    out = []
    for n in range(turns):
        turn = -360 * n / turns                  # clockwise
        frame = disc.copy()
        frame.alpha_composite(shine.rotate(turn / 2, Image.BICUBIC) if sheen else shine)   # a still light, or a slow sheen
        spun = label.rotate(turn, Image.BICUBIC)
        frame.paste(spun, (d // 2 - size // 2, d // 2 - size // 2), mask)
        ImageDraw.Draw(frame).ellipse((d // 2 - 9 * s, d // 2 - 9 * s, d // 2 + 9 * s, d // 2 + 9 * s), fill=BG + (255,),
                                      outline=(200, 200, 205, 255), width=3)
        out.append(frame)
    return out
