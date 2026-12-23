"""Turns Blender's full pictures into what the app ships. Run: python pack.py <rendered folder> <decks/name folder>
The base pictures are cropped and reduced to the screen's size; of each arm picture only what differs from its base is kept."""
import json
import os
import sys

from PIL import Image, ImageChops, ImageDraw, ImageFilter

SRC, OUT = sys.argv[1:3]
AREA, FIT = (660, 600), (624, 560)                   # the deck's part of the screen, and the most of it the picture fills
BG = (23, 21, 26, 255)
meta = json.load(open(os.path.join(SRC, "meta.json")))


def over_bg(path):
    img = Image.open(path).convert("RGBA")
    alpha = img.getchannel("A").point(lambda v: 0 if v < 12 else v)            # the faint edge of the floor's shadow
    # the floor's shadow dies away towards the edges of the crop instead of stopping in a straight line
    if CROP:
        fade = Image.new("L", img.size)
        fade.paste(255, (CROP[0] + 22, CROP[1] + 22, CROP[2] - 22, CROP[3] - 22))
        fade = fade.filter(ImageFilter.GaussianBlur(11))
        solid = alpha.point(lambda v: 255 if v > 200 else 0)
        alpha = Image.composite(alpha, ImageChops.multiply(alpha, fade), solid)
    img.putalpha(alpha)
    flat = Image.new("RGBA", img.size, BG)
    flat.alpha_composite(img)
    return flat.convert("RGB"), img.getchannel("A")


CROP = None
bases = {n: over_bg(os.path.join(SRC, f"base-{n}.png")) for n in meta["sizes"]}
arms = {(n, k): over_bg(os.path.join(SRC, f"arm-{n}-{k:02d}.png"))[0] for n, v in meta["sizes"].items() for k in range(v["steps"])}
masks = {}
for (n, k), img in arms.items():
    r, g, b = ImageChops.difference(img, bases[n][0]).split()
    changed = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 14 else 0)
    changed = changed.filter(ImageFilter.MedianFilter(3)).filter(ImageFilter.MaxFilter(3))     # no specks of noise
    masks[n, k] = changed.filter(ImageFilter.GaussianBlur(0.8))

# one crop for everything, taking in the deck and wherever the arm goes
boxes = [bases[n][1].point(lambda v: 255 if v > 200 else 0).getbbox() for n in bases] + [m.getbbox() for m in masks.values()]
crop = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
CROP = crop = (max(0, crop[0] - 30), max(0, crop[1] - 24), min(990, crop[2] + 30), min(900, crop[3] + 40))
bases = {n: over_bg(os.path.join(SRC, f"base-{n}.png")) for n in meta["sizes"]}      # again, faded to the crop
arms = {(n, k): over_bg(os.path.join(SRC, f"arm-{n}-{k:02d}.png"))[0] for n, k in arms}
wide, high = crop[2] - crop[0], crop[3] - crop[1]
scale = min(FIT[0] / wide, FIT[1] / high)
size = (round(wide * scale), round(high * scale))
left, top = (AREA[0] - size[0]) // 2 + 8, (AREA[1] - size[1]) // 2
place = lambda p: [round(left + (p[0] - crop[0]) * scale, 2), round(top + (p[1] - crop[1]) * scale, 2)]
shrink = lambda img: img.crop(crop).resize(size, Image.LANCZOS)

os.makedirs(OUT, exist_ok=True)
out = {"spindle": [place(p) for p in meta["spindle"]], "sizes": {}}
for n, v in meta["sizes"].items():
    screen = Image.new("RGB", AREA, BG[:3])
    screen.paste(shrink(bases[n][0]), (left, top))
    screen.save(os.path.join(OUT, f"base-{n}.png"))
    if os.path.exists(os.path.join(SRC, f"dark-{n}.png")):
        def kept(mask, name):
            full = Image.new("L", AREA)
            full.paste(shrink(mask), (left, top))
            full.save(os.path.join(OUT, f"{name}-{n}.png"))

        def within(points):
            area = Image.new("L", bases[n][0].size)
            ImageDraw.Draw(area).polygon([tuple(p) for p in points], fill=255)
            return area.filter(ImageFilter.MaxFilter(5))
        # where the label can be seen: what a black label changes
        diff = ImageChops.difference(bases[n][0], over_bg(os.path.join(SRC, f"dark-{n}.png"))[0]).convert("L")
        kept(ImageChops.multiply(diff.point(lambda x: 255 if x > 40 else 0), within(v["label"])), "cover")
        # where the vinyl can be seen: what turned green when it glowed
        r, g, b = over_bg(os.path.join(SRC, f"rec-{n}.png"))[0].split()
        green = ImageChops.subtract(g, ImageChops.lighter(r, b)).point(lambda x: 255 if x > 90 else 0)
        kept(ImageChops.multiply(green, within(v["record"])), "vinyl")
    cuts = []
    for k in range(v["steps"]):
        piece = shrink(arms[n, k]).convert("RGBA")
        piece.putalpha(shrink(masks[n, k]))
        box = piece.getchannel("A").point(lambda a: 255 if a > 4 else 0).getbbox()
        piece.crop(box).save(os.path.join(OUT, f"arm-{n}-{k:02d}.png"))
        cuts.append([left + box[0], top + box[1]])
    out["sizes"][n] = {"arms": cuts, **{key: [place(p) for p in v[key]] for key in ("record", "label", "square")}}
json.dump(out, open(os.path.join(OUT, "meta.json"), "w"))
print("packed", len(arms), "arm positions into", OUT)
