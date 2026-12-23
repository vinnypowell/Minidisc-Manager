"""The picture shown on the TV while an album plays: a turntable (one of DECKS) with the record turning and the arm
following the side, the track list of that side and the times. Drawn with Pillow and fed to ffmpeg as raw frames."""
import io
import math
import os
import re

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import deck_classic
import deck_flamingo
import deck_linear
import deck_photo
import deck_retro
from deck_common import BG, BLUE, CARD, DIM, GREEN, LINE, ORANGE, PURPLE, TEXT, W, H, FPS, record_size, vinyl_colour

DRAWN = {"flamingo": deck_flamingo, "linear": deck_linear, "classic": deck_classic,
         "walnut": deck_retro.walnut, "suitcase": deck_retro.suitcase, "gramophone": deck_retro.gramophone}
# the rendered picture of a deck where there is one, the drawn one where there is not
DECKS = {name: deck_photo.deck(name) if deck_photo.has(name) else DRAWN.get(name)
         for name in (*DRAWN, "sl1200") if deck_photo.has(name) or name in DRAWN}
AREA = (660, 600)                                # where a deck draws, to the left of the words


def _font(size, bold=False, mono=False):
    name = "consolab.ttf" if mono else "segoeuib.ttf" if bold else "segoeui.ttf"
    try:
        return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name), size)
    except OSError:
        return ImageFont.load_default(size)


def _fit(draw, text, font, width):
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def _clock(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class Screen:
    """titles, lengths: every track of the album in order. sides: tracks on each side, e.g. [5, 4]."""

    def __init__(self, artist, album, titles, lengths, sides=None, cover=None, sound="", facts=None, deck="flamingo"):
        self.facts = list((facts or {}).items())
        self.titles, self.lengths = titles, lengths
        self.marks = [sum(lengths[:i]) for i in range(len(lengths))]
        if not sides or sum(sides) != len(titles):
            sides = [len(titles)]
        self.sides, first = [], 0
        for n, count in enumerate(sides):
            name = "SIDE " + "ABCDEFGH"[n % 8] if len(sides) > 1 else "TRACKS"
            self.sides.append((name, first, first + count))
            first += count
        art = None
        if cover:
            try:
                art = Image.open(io.BytesIO(cover) if isinstance(cover, bytes) else cover).convert("RGB")
            except (OSError, ValueError):
                art = None
        self.artist, self.album, self.art, self.sound = artist, album, art, sound
        inches, rpm = record_size(facts)
        kind = DECKS.get(deck, deck_flamingo)
        self.deck, self.zoom = kind.Deck(art, inches, rpm, vinyl_colour(facts)), kind.ZOOM
        self.bases = {}
        self.big, self.small, self.mono = _font(30, True), _font(20), _font(34, mono=True)
        self.clock, self.tiny = _font(28, mono=True), _font(14)

    def _side(self, track):
        return next((s for s in self.sides if s[1] <= track < s[2]), self.sides[-1])

    def _base(self, track):
        """Everything that only changes from one track to the next."""
        if track in self.bases:
            return self.bases[track]
        img = Image.new("RGB", (W, H), BG)
        g = ImageDraw.Draw(img)
        x = 660
        if self.art:
            img.paste(self.art.resize((170, 170), Image.LANCZOS), (x, 40))
            tx = x + 190
        else:
            tx = x
        g.text((tx, 56), _fit(g, self.artist, _font(34, True), W - 30 - tx), font=_font(34, True), fill=TEXT)
        g.text((tx, 106), _fit(g, self.album, _font(28), W - 30 - tx), font=_font(28), fill=ORANGE)
        g.text((tx, 156), "Recorded from vinyl", font=self.small, fill=DIM)
        name, first, end = self._side(track)
        g.text((x, 236), name, font=_font(22, True), fill=PURPLE)
        rows = end - first
        # the list has the space between the side's name and the release details: up to 7 rows, closer together when there are more
        count = min(rows, 7)
        step = min(34, 180 // max(1, count))
        size = 20 if step >= 30 else 17
        plain, bold = _font(size), _font(size + 1, True)
        top = max(first, min(track - 3, end - count))             # a longer side scrolls with the music
        for row, i in enumerate(range(top, top + count)):
            y = 270 + row * step
            on = i == track
            if on:
                g.rounded_rectangle((x - 10, y - 1, W - 30, y + step - 1), 8, fill=CARD, outline=ORANGE, width=2)
            colour = TEXT if on else DIM
            middle = y + step // 2
            g.text((x, middle), f"{i + 1:2d}", font=plain, fill=ORANGE if on else DIM, anchor="lm")
            g.text((x + 44, middle), _fit(g, self.titles[i], bold if on else plain, 440), font=bold if on else plain, fill=colour, anchor="lm")
            g.text((W - 40, middle), _clock(self.lengths[i]), font=plain, fill=colour, anchor="rm")
        self._facts(g, x)
        g.text((40, 604), _fit(g, self.titles[track], self.big, 900), font=self.big, fill=TEXT)
        g.text((W - 40, 608), f"TRACK {track + 1:02d} / {len(self.titles):02d}", font=self.mono, fill=BLUE, anchor="ra")
        if self.sound:
            wide = g.textlength(self.sound, font=_font(18, True)) + 28
            g.rounded_rectangle((W - 30 - wide, 232, W - 30, 262), 14, fill=GREEN)
            g.text((W - 30 - wide / 2, 247), self.sound, font=_font(18, True), fill=BG, anchor="mm")
        self.bases = {track: img}                              # only the current one is kept
        return img

    def _facts(self, g, x):
        """Release details in two columns, the ones people look for first."""
        order = ("Released", "Country", "Label", "Catalogue no.", "Genre", "Style", "Pressing", "Barcode")
        found = dict(self.facts)
        shown = [(k, str(found[k])) for k in order if str(found.get(k) or "").strip().lower() not in ("", "none")][:6]
        if not shown:
            return
        g.line((x, 456, W - 30, 456), fill=LINE, width=2)
        small, value = _font(14), _font(18)
        for i, (name, text) in enumerate(shown):
            left, y = x + (i % 2) * 300, 464 + (i // 2) * 42
            g.text((left, y), name.upper(), font=small, fill=DIM)
            g.text((left, y + 16), _fit(g, text, value, 285), font=value, fill=TEXT)

    def frame(self, seconds, n):
        """The picture at `seconds` into the album; n counts frames, for the turning."""
        track = max(0, sum(m <= seconds + 0.05 for m in self.marks) - 1)
        img = self._base(track).copy()
        # the turntable, drawn full size on its own and then reduced to fit; the arm goes as far as the side has
        name, first, end = self._side(track)
        begin, length = self.marks[first], sum(self.lengths[first:end])
        done = min(1.0, max(0.0, (seconds - begin) / length)) if length else 0.0
        stage = Image.new("RGB", AREA, BG)
        draw = ImageDraw.Draw(stage)
        self.deck.base(stage, draw)
        self.deck.draw(stage, draw, n, done)
        if self.zoom != 1:
            stage = stage.resize((round(AREA[0] * self.zoom), round(AREA[1] * self.zoom)), Image.BICUBIC, reducing_gap=2)
        img.paste(stage, (round(318 * (1 - self.zoom)), round(310 * (1 - self.zoom))))
        g = ImageDraw.Draw(img)
        # the times, as on a deck: elapsed and remaining for the track, then where the side and the album have got to
        into = max(0.0, seconds - self.marks[track])
        long = self.lengths[track]
        g.text((40, 660), _clock(into), font=self.clock, fill=TEXT)
        g.text((W - 40, 660), "-" + _clock(long - into), font=self.clock, fill=ORANGE, anchor="ra")
        left, right = 130, W - 140
        g.rounded_rectangle((left, 670, right, 678), 4, fill=LINE)
        if long:
            g.rounded_rectangle((left, 670, left + max(8, (right - left) * min(1.0, into / long)), 678), 4, fill=ORANGE)
        total = sum(self.lengths)
        parts = [("TRACK LENGTH", _clock(long))]
        if len(self.sides) > 1:
            parts.append((name, f"{_clock(seconds - begin)} of {_clock(length)}"))
        parts.append(("ALBUM", f"{_clock(seconds)} of {_clock(total)}"))
        for i, (label, value) in enumerate(parts):
            x = left + i * (right - left) / len(parts)
            g.text((x, 692), label, font=self.tiny, fill=DIM)
            g.text((x + g.textlength(label, font=self.tiny) + 10, 688), value, font=self.small, fill=TEXT)
        return img
