"""What the Christmas music channel says over its songs: what's playing, and who it's by.

Four looks, and they take turns: a 45 slipping out of its sleeve, a gift tag on baker's twine ("from Nat King Cole"), a
sweater being knitted, and the mixtape somebody made you. Drawn on the same strip, and made into clips the same way, as
the Christmas Channel's "Up next" (see xmaslook.py).

A job is {"title": the song, "label": who it's by, "t": when, "photo", "year"}; `frame(t, length)` draws the strip.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .xmaskit import (G, W, blank, face, ink, into, noise, out, paper, pt, put, set_title, shadow, spring, ss, turned, write_on)
from .xmasstyles import Style

CREAM, RED, GREEN, BROWN = (240, 229, 204), (158, 38, 26), (40, 66, 40), (58, 44, 34)


def _disc(d: int, k: int = 3) -> Image.Image:
    m = Image.new("L", (d * k, d * k), 0)
    ImageDraw.Draw(m).ellipse((0, 0, d * k - 1, d * k - 1), fill=255)
    return m.resize((d, d), Image.LANCZOS)


def _round(text: str, size: float, colour, radius: float, middle: float, box: int, font: str = "clarendon", weight: int = 800) -> Image.Image:
    """Words bent round a circle `radius` from the middle of a box; `middle` is the angle they're centered on (0 is the top)."""
    im = blank(box, box)
    f = face(font, size, weight)
    total = sum(f.getlength(c) for c in text) + 0.6 * max(0, len(text) - 1)
    a = math.radians(middle) - total / radius / 2
    for c in text:
        w = f.getlength(c)
        mid = a + w / radius / 2
        g = blank(size * 2.4, size * 2.4)
        ImageDraw.Draw(g).text((g.width / 2, g.height / 2), c, font=f, fill=(*colour, 255), anchor="mm")
        g = g.rotate(-math.degrees(mid), resample=Image.BICUBIC)
        put(im, g, box / 2 + math.sin(mid) * radius - g.width / 2, box / 2 - math.cos(mid) * radius - g.height / 2)
        a += (w + 0.6) / radius
    return im


# ------------------------------------------------------------------------------------------------ a 45

class Record(Style):
    name, label = "record", "A 45 and its sleeve"
    IN, OUT, HOLD, MID = 2.8, 1.5, 24, 0.5
    SIDE, DISC = 300, 284

    def __init__(self, job: dict):
        super().__init__(job)
        s, d = self.SIDE, self.DISC
        rnd = random.Random(job["title"])
        self.deep, self.pale = rnd.choice([((150, 36, 28), CREAM), ((38, 78, 62), CREAM), ((40, 62, 92), (236, 226, 200))])
        # the sleeve: brown-cream paper, two colors of ink a hair out of register, and worn where a record's been inside it
        base = paper(s, s, (226, 211, 178), 81, 26, 0.5).convert("RGBA")
        art = Image.new("L", (s * 2, s * 2), 0)
        a = ImageDraw.Draw(art)
        for i in range(15):  # rays
            t0, t1 = math.pi * 2 * i / 15, math.pi * 2 * (i + 0.5) / 15
            a.polygon([(s, s), (s + math.cos(t0) * 3 * s, s + math.sin(t0) * 3 * s), (s + math.cos(t1) * 3 * s, s + math.sin(t1) * 3 * s)], fill=255)
        a.ellipse((s - 214, s - 214, s + 214, s + 214), fill=0)
        for y in (0, s * 2 - 44):
            a.rectangle((0, y, s * 2, y + 44), fill=0)
        art = art.resize((s, s), Image.LANCZOS)
        worn = pt(noise(s, s, 83, 5, 1), lambda v: 255 - 0.7 * max(0, 118 - v))
        base.paste((*self.deep, 255), (1, 0), ImageChops.multiply(art, worn))
        ring = Image.new("L", (s, s), 0)
        ImageDraw.Draw(ring).ellipse((s / 2 - d / 2 + 6, s / 2 - d / 2 + 6, s / 2 + d / 2 - 6, s / 2 + d / 2 - 6), outline=255, width=5)
        base.paste((248, 240, 220, 255), (0, 0), ImageChops.multiply(ring.filter(ImageFilter.GaussianBlur(2.2)), pt(noise(s, s, 84, 9, 1), lambda v: v * 0.6)))
        for word, y in (("Christmas Favorites", 5), ("45 rpm", s - 19)):
            w = ink(word, 15, self.deep, weight=800, rough=0.8)
            put(base, w, s / 2 - w.width / 2, y)
        hole = _disc(130)
        al = Image.new("L", (s, s), 255)
        al.paste(0, (s // 2 - 65, s // 2 - 65), hole)
        edge = Image.new("L", (s, s), 0)
        ImageDraw.Draw(edge).rectangle((0, 0, s - 1, s - 1), outline=255, width=2)
        base.paste((128, 104, 70, 255), (0, 0), pt(edge.filter(ImageFilter.GaussianBlur(1.6)), lambda v: v * 0.7))
        base.putalpha(al)
        self.sleeve, self.pad = shadow(base, 12, 0.6, 4, 9, 34)
        self.inner = Image.new("RGBA", (s - 8, s - 8), (*[round(c * 0.36) for c in (190, 170, 130)], 255))
        # the record: black, with a sheen that stays put while the grooves and the label go round
        k = 2
        disc = Image.new("RGBA", (d * k, d * k), (17, 16, 17, 255))
        dd = ImageDraw.Draw(disc)
        for r in range(round(d * 0.20 * k), round(d * 0.49 * k), 3):
            v = 17 + rnd.randrange(0, 14)
            dd.ellipse((d * k / 2 - r, d * k / 2 - r, d * k / 2 + r, d * k / 2 + r), outline=(v, v, v + 1, 255), width=1)
        for r in (0.30, 0.385):
            dd.ellipse((d * k * (0.5 - r), d * k * (0.5 - r), d * k * (0.5 + r), d * k * (0.5 + r)), outline=(6, 6, 6, 255), width=3)
        disc = disc.resize((d, d), Image.LANCZOS)
        n = 128
        lab = paper(n, n, self.deep, 91, 22, 0.2).convert("RGBA")
        ld = ImageDraw.Draw(lab)
        ld.ellipse((6, 6, n - 7, n - 7), outline=(*self.pale, 200), width=1)
        title, size = set_title(job["title"], "clarendon", 86, 13, 11, 6)
        y = n * 0.66
        for line in title:
            w = ink(line, size, self.pale, weight=800, rough=0.2)
            put(lab, w, n / 2 - w.width / 2, y)
            y += size * 1.15
        lab.alpha_composite(_round(" ".join(job["label"].split())[:34], 10, self.pale, n / 2 - 15, 0, n, weight=800))
        if job.get("year"):
            w = ink(str(job["year"]), 9.5, self.pale, rough=0.2)
            put(lab, w, n - 25 - w.width / 2, n / 2 - 5)
        w = ink("Side A", 8, self.pale, weight=700, rough=0.2)
        put(lab, w, 12, n / 2 - 4)
        lab.putalpha(_disc(n))
        disc.alpha_composite(lab, ((d - n) // 2, (d - n) // 2))
        al = _disc(d)
        al.paste(0, ((d - 44) // 2, (d - 44) // 2), _disc(44))
        disc.putalpha(al)
        self.disc = disc
        sheen = Image.new("L", (d * 2, d * 2), 0)
        sd = ImageDraw.Draw(sheen)
        for t in (-38, 142):
            for w_, v in ((26, 60), (14, 70), (5, 70)):
                sd.pieslice((0, 0, d * 2, d * 2), t - w_ / 2, t + w_ / 2, fill=v)
        ring = _disc(d)
        ring.paste(0, ((d - n) // 2 - 8, (d - n) // 2 - 8), _disc(n + 16))
        self.sheen = Image.new("RGBA", (d, d), (236, 232, 222, 0))
        self.sheen.putalpha(ImageChops.multiply(pt(sheen.filter(ImageFilter.GaussianBlur(9)).resize((d, d), Image.LANCZOS), lambda v: v * 0.8), ring))
        # what it is, on a strip of the label maker's paper tucked under the sleeve
        lines, size = set_title(job["title"], "clarendon", 440, 56, 44, 20)
        ims = [ink(x, size, BROWN, rough=0.6, seed=11 + i) for i, x in enumerate(lines)]
        by, bs = set_title(job["label"], "clarendon", 430, 28, 24, 15)
        by = ink(by[0] if len(by) == 1 else " ".join(by), bs, RED, weight=700, rough=0.6)
        if by.width > 440:
            by = by.resize((440, max(1, round(by.height * 440 / by.width))), Image.LANCZOS)
        w = max([by.width, *(x.width for x in ims)]) + 96
        h = round(48 + size * 1.08 * len(ims) + 34)
        card = paper(w, h, (243, 233, 209), 61, 20, 0.5).convert("RGBA")
        y, cap = 22.0, face("clarendon", size)
        for text, x in zip(lines, ims):
            put(card, x, 60, y + cap.getbbox(text)[1] - cap.getbbox("H")[1])
            y += size * 1.08
        put(card, by, 61, y + 10)
        self.card, self.cp = shadow(turned(card, 0.7), 10, 0.55, 2, 7, 30)

    def frame(self, t: float, length: float) -> Image.Image:
        g, s, d = blank(), self.SIDE, self.DISC
        end = length - self.OUT
        if t <= 0:
            return g
        up = 1 - (1 - out(t / 0.6, 3)) + 0.02 * math.exp(-5 * max(0, t - .5)) * math.sin(13 * max(0, t - .5))
        down = into((t - end - 0.55) / 0.6, 2.2)
        y0 = 88 + (G + 30 - 88) * (1 - up) + 420 * down
        x0 = 78
        tilt = -2.2 + 1.6 * (1 - up)
        slide = ss((t - 0.75) / 1.0) * (1 - ss((t - end) / 0.6))
        rx = x0 + (s - d) / 2 + 148 * slide
        # the strip with the words comes out from behind
        k = out((t - 1.15) / 0.7, 3) * (1 - ss((t - end + 0.15) / 0.45))
        if k > 0.01:
            x = x0 + 250 + 178 * 1.0 - (1 - k) * (self.card.width * 0.9)
            layer = blank()
            put(layer, self.card, x - self.cp, y0 + s / 2 - self.card.height / 2 + self.cp * 0.1)
            m = Image.new("L", (W, G), 0)
            ImageDraw.Draw(m).rectangle((x0 + s * 0.6, 0, W, G), fill=255)
            layer.putalpha(ImageChops.multiply(layer.getchannel("A"), m))
            g.alpha_composite(layer)
        inner = turned(self.inner, tilt)
        put(g, inner, x0 + s / 2 - inner.width / 2, y0 + s / 2 - inner.height / 2)
        spin = self.disc.rotate(-(max(0.0, t - 0.6) * 33.3 * 6) % 360, resample=Image.BICUBIC)
        spin = spin.copy()
        spin.alpha_composite(self.sheen)
        disc, p = shadow(spin, 8, 0.55 * slide, 3, 5, 24)
        put(g, disc, rx - p, y0 + (s - d) / 2 - p)
        sl = turned(self.sleeve, tilt)
        put(g, sl, x0 + s / 2 - sl.width / 2, y0 + s / 2 - sl.height / 2)
        return g


# ------------------------------------------------------------------------------------------------ a gift tag

class Tag(Style):
    name, label = "tag", "A gift tag"
    IN, OUT, HOLD, MID = 2.9, 1.2, 24, 0.55

    def __init__(self, job: dict):
        super().__init__(job)
        w, h = 620, 236
        self.size_ = (w, h)
        k = 2
        m = Image.new("L", (w * k, h * k), 0)
        c = 58
        ImageDraw.Draw(m).polygon([(c * k, 0), (w * k, 0), (w * k, h * k), (c * k, h * k), (0, (h - c) * k), (0, c * k)], fill=255)
        ImageDraw.Draw(m).ellipse((34 * k, (h / 2 - 11) * k, 56 * k, (h / 2 + 11) * k), fill=0)
        m = m.filter(ImageFilter.GaussianBlur(2)).resize((w, h), Image.LANCZOS)
        tag = paper(w, h, (205, 172, 124), 141, 24, 0.5).convert("RGBA")
        d = ImageDraw.Draw(tag)
        d.ellipse((24, h / 2 - 21, 66, h / 2 + 21), outline=(236, 222, 190, 255), width=10)   # the paper ring round the hole
        red, pen = (150, 34, 26), (44, 40, 46)
        # printed in red: a border of little dashes, "to" and "from", and the lines to write on
        for x in range(96, w - 22, 13):
            for y in (16, h - 17):
                d.line((x, y, x + 7, y), fill=(*red, 190), width=2)
        for y in range(20, h - 22, 13):
            d.line((w - 17, y, w - 17, y + 7), fill=(*red, 190), width=2)
        put(tag, ink("from", 27, red, weight=700, rough=0.7), 98, 170)
        for y, x0 in ((76, 98), (136, 98), (204, 178)):
            d.line((x0, y, w - (118 if y == 76 else 40), y), fill=(*red, 120), width=2)
        self.holly(tag, w - 78, 46)
        tag.putalpha(m)
        self.tag = tag
        # written: the song's what's in it, and it's from whoever sings it
        lines, size = set_title(job["title"], "marker", w - 150, 66, 56, 24)
        self.words = []
        for i, x in enumerate(lines):
            small = size if len(lines) == 1 else min(size, 54, 54 * (w - 240) / max(1, face("marker", 54).getlength(x)) if i == 0 else 54)
            im = turned(ink(x, small, pen, "marker", rough=0.25, seed=5 + i), 0.8)
            line = (136 if len(lines) == 1 else 76 + 60 * i)
            self.words.append((im, 110 + i * 8, line - im.height + small * 0.10, 1.2 + 0.6 * i, 0.58))
        by, bs = set_title(job["label"], "marker", w - 244, 48, 48, 20)
        im = ink(" ".join(by), bs, pen, "marker", rough=0.25, seed=9)
        if im.width > w - 240:
            im = im.resize((w - 240, max(1, round(im.height * (w - 240) / im.width))), Image.LANCZOS)
        self.words.append((turned(im, 0.6), 190, 202 - im.height, 1.35 + 0.6 * len(lines), 0.55))

    @staticmethod
    def holly(on: Image.Image, x: float, y: float):
        """A sprig of holly, off a rubber stamp."""
        k = 4
        m, b = Image.new("L", (90 * k, 64 * k), 0), Image.new("L", (90 * k, 64 * k), 0)
        d = ImageDraw.Draw(m)
        for side in (-1, 1):
            pts = []
            for i in range(9):
                f = i / 8
                wid = 13 * math.sin(math.pi * f) * (1 if i % 2 else 0.62)
                pts.append((f, wid))
            top = [(45 + side * (6 + 34 * f), 32 - 8 * f - w_) for f, w_ in pts]
            bot = [(45 + side * (6 + 34 * f), 32 - 8 * f + w_) for f, w_ in reversed(pts)]
            d.polygon([(px * k, py * k) for px, py in top + bot], fill=255)
            d.line([((45 + side * 8) * k, 31 * k), ((45 + side * 34) * k, 25 * k)], fill=0, width=k)
        for bx, by in ((40, 36), (50, 37), (45, 45)):
            d.ellipse(((bx - 8) * k, (by - 8) * k, (bx + 8) * k, (by + 8) * k), fill=0)
            ImageDraw.Draw(b).ellipse(((bx - 6) * k, (by - 6) * k, (bx + 6) * k, (by + 6) * k), fill=255)
        for mask, c in ((m, (44, 78, 48)), (b, (158, 34, 26))):
            mask = mask.resize((90, 64), Image.LANCZOS)
            mask = ImageChops.multiply(mask, pt(noise(90, 64, 17, 3, 0.6), lambda v: 255 - max(0, 120 - v)))
            im = Image.new("RGBA", (90, 64), (*c, 0))
            im.putalpha(pt(mask, lambda v: v * 0.9))
            put(on, im, x - 45, y - 32)

    @staticmethod
    def twine(g: Image.Image, pts: list, width: float = 5.0):
        """Baker's twine: white cotton and red, twisted."""
        n, along = len(pts), 0.0
        k = 2
        # (only the part of the strip it crosses)
        x0, y0 = max(0, math.floor(min(p[0] for p in pts)) - 12), max(0, math.floor(min(p[1] for p in pts)) - 12)
        x1, y1 = min(W, math.ceil(max(p[0] for p in pts)) + 12), min(G, math.ceil(max(p[1] for p in pts)) + 12)
        if x1 <= x0 or y1 <= y0:
            return
        pts = [(x - x0, y - y0) for x, y in pts]
        layer = blank((x1 - x0) * k, (y1 - y0) * k)
        d = ImageDraw.Draw(layer)
        d.line([(x * k + 3, y * k + 5) for x, y in pts], fill=(10, 7, 4, 80), width=round(width * k), joint="curve")
        d.line([(x * k, y * k) for x, y in pts], fill=(90, 70, 50, 255), width=round((width + 1.2) * k), joint="curve")
        d.line([(x * k, y * k) for x, y in pts], fill=(240, 232, 212, 255), width=round(width * k), joint="curve")
        for i in range(1, n):
            (xa, ya), (xb, yb) = pts[i - 1], pts[i]
            seg = math.hypot(xb - xa, yb - ya)
            q = -along % 9
            while q < seg and seg > 0:
                f = q / seg
                x, y = xa + (xb - xa) * f, ya + (yb - ya) * f
                ux, uy = (xb - xa) / seg, (yb - ya) / seg
                p, o = width * 0.5, width * 0.55
                d.line(((x - ux * o + uy * p) * k, (y - uy * o - ux * p) * k, (x + ux * o - uy * p) * k, (y + uy * o + ux * p) * k),
                       fill=(176, 36, 30, 255), width=round(2.6 * k))
                q += 9
            along += seg
        g.alpha_composite(layer.resize((x1 - x0, y1 - y0), Image.LANCZOS), (x0, y0))

    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        if t <= 0:
            return g
        w, h = self.size_
        end = length - self.OUT
        come = out(t / 0.85, 2.8)
        away = into((t - end - 0.1) / 0.75, 2)
        swing = 6.0 * math.exp(-1.15 * t) * math.cos(5.2 * t) + 0.45 * math.sin(1.7 * t) - 1.6
        # the twine comes in from the side, and pulls it on and off again
        hx = 150 + (-w - 260) * (1 - come) + (-w - 300) * away
        hy = 246 + 26 * math.exp(-1.5 * t) * math.sin(5.2 * t)
        tag = self.tag.copy()
        for im, x, y, at, took in self.words:
            part = write_on(im, (t - at) / took)
            if part is not None:
                put(tag, part, x, y)
        tag, p = shadow(tag, 11, 0.6, 4, 9, 36)
        big = tag.rotate(swing, resample=Image.BICUBIC, expand=True)      # turned about its hole
        a, dx, dy = math.radians(-swing), p + 45 - tag.width / 2, p + h / 2 - tag.height / 2
        put(g, big, hx - (big.width / 2 + dx * math.cos(a) - dy * math.sin(a)), hy - (big.height / 2 + dx * math.sin(a) + dy * math.cos(a)))
        for lift, sag, off in ((-46, 20, 0), (16, 34, 4)):
            x0, y0 = min(-30, hx - 190), hy + lift + 12 * math.sin(2.1 * t + off) * math.exp(-0.5 * t)
            self.twine(g, [(x0 + (hx - x0) * q / 24, y0 + (hy - y0) * (q / 24) ** 1.3 + sag * math.sin(math.pi * q / 24)) for q in range(25)])
        return g


# ------------------------------------------------------------------------------------------------ a sweater

# a small alphabet, seven stitches tall, to knit with
_A = {
    "A": "0110 1001 1001 1111 1001 1001 1001", "B": "1110 1001 1001 1110 1001 1001 1110", "C": "0110 1001 1000 1000 1000 1001 0110",
    "D": "1110 1001 1001 1001 1001 1001 1110", "E": "1111 1000 1000 1110 1000 1000 1111", "F": "1111 1000 1000 1110 1000 1000 1000",
    "G": "0110 1001 1000 1011 1001 1001 0110", "H": "1001 1001 1001 1111 1001 1001 1001", "I": "111 010 010 010 010 010 111",
    "J": "0011 0001 0001 0001 0001 1001 0110", "K": "1001 1001 1010 1100 1010 1001 1001", "L": "1000 1000 1000 1000 1000 1000 1111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "1001 1101 1101 1011 1011 1001 1001", "O": "0110 1001 1001 1001 1001 1001 0110",
    "P": "1110 1001 1001 1110 1000 1000 1000", "Q": "0110 1001 1001 1001 1001 1010 0101", "R": "1110 1001 1001 1110 1010 1001 1001",
    "S": "0111 1000 1000 0110 0001 0001 1110", "T": "11111 00100 00100 00100 00100 00100 00100", "U": "1001 1001 1001 1001 1001 1001 0110",
    "V": "10001 10001 10001 01010 01010 00100 00100", "W": "10001 10001 10001 10101 10101 11011 10001", "X": "1001 1001 0110 0110 0110 1001 1001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "1111 0001 0010 0100 0100 1000 1111",
    "0": "0110 1001 1001 1001 1001 1001 0110", "1": "010 110 010 010 010 010 111", "2": "0110 1001 0001 0010 0100 1000 1111",
    "3": "1110 0001 0001 0110 0001 0001 1110", "4": "1001 1001 1001 1111 0001 0001 0001", "5": "1111 1000 1110 0001 0001 1001 0110",
    "6": "0110 1000 1110 1001 1001 1001 0110", "7": "1111 0001 0010 0010 0100 0100 0100", "8": "0110 1001 1001 0110 1001 1001 0110",
    "9": "0110 1001 1001 0111 0001 0001 0110", "'": "1 1 0 0 0 0 0", ".": "0 0 0 0 0 0 1", ",": "00 00 00 00 00 01 10", "!": "1 1 1 1 1 0 1",
    "?": "0110 1001 0001 0010 0010 0000 0010", "&": "0100 1010 1010 0100 1010 1001 0110", "-": "000 000 000 111 000 000 000",
    "(": "01 10 10 10 10 10 01", ")": "10 01 01 01 01 01 10", "/": "001 001 010 010 010 100 100", ":": "0 0 1 0 0 1 0",
    "$": "0100 0111 1100 0110 0011 1110 0010", "+": "000 000 010 111 010 000 000", " ": "00 00 00 00 00 00 00",
}


def _plain(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", (s or "").replace("’", "'").replace("‘", "'").replace("–", "-").replace("—", "-"))
    return "".join(c for c in s.encode("ascii", "ignore").decode().upper() if c in _A)


def _wide(s: str) -> int:
    return sum(len(_A[c].split()[0]) + 1 for c in s) - 1 if s else 0


@lru_cache(maxsize=24)
def _stitch(colour: tuple, w: int, h: int, seed: int) -> Image.Image:
    """One knit stitch: two plump legs meeting at the bottom, with the twist of the yarn on them."""
    k = 6
    im = Image.new("RGBA", (w * k, round(h * 1.6) * k), (0, 0, 0, 0))
    r = random.Random(seed)
    for side in (-1, 1):
        leg = Image.new("L", im.size, 0)
        d = ImageDraw.Draw(leg)
        cx = w * k / 2 + side * w * k * 0.235
        d.line([(cx + side * w * k * 0.15, h * k * 0.16), (cx - side * w * k * 0.13, h * k * 1.28)], fill=255, width=round(w * k * 0.44))
        d.ellipse((cx + side * w * k * 0.15 - w * k * 0.22, -w * k * 0.02, cx + side * w * k * 0.15 + w * k * 0.22, w * k * 0.40), fill=255)
        d.ellipse((cx - side * w * k * 0.13 - w * k * 0.2, h * k * 1.12, cx - side * w * k * 0.13 + w * k * 0.2, h * k * 1.12 + w * k * 0.36), fill=255)
        leg = leg.filter(ImageFilter.GaussianBlur(k * 0.42))
        shade = Image.new("L", im.size, 0)
        sd = ImageDraw.Draw(shade)
        for i in range(-2, 12):     # the ply
            y = i * h * k * 0.19 + r.uniform(-1, 1)
            sd.line([(cx - w * k * 0.4, y + side * h * k * 0.16), (cx + w * k * 0.4, y - side * h * k * 0.16)], fill=255, width=round(k * 0.5))
        shade = shade.filter(ImageFilter.GaussianBlur(k * 0.34))
        body = Image.new("RGB", im.size, colour)
        body.paste(tuple(round(c * 0.60) for c in colour), (0, 0), pt(shade, lambda v: v * 0.75))
        lit = leg.filter(ImageFilter.GaussianBlur(k * 1.3))
        body.paste(tuple(round(c * 0.42) for c in colour), (0, 0), pt(lit, lambda v: max(0, 226 - v) * 1.05))
        body.paste(tuple(min(255, round(c * 1.12 + 16)) for c in colour), (0, 0), pt(lit, lambda v: max(0, v - 236) * 6))
        im.paste(body, (0, 0), leg)
    return im.resize((w, round(h * 1.6)), Image.LANCZOS)


class Knit(Style):
    """Somebody's knitting: it grows up from the bottom of the picture, off two wooden needles. Its stitches are really on them,
    the tips work, and the yarn runs to them; but nothing hurries. The needles climb as it gets longer. When it's done they rest,
    and are drawn out, one to each side, the stitches closing into an edge behind them; and it hangs straight."""
    name, label = "knit", "A sweater being knitted"
    IN, OUT, HOLD, MID = 5.7, 1.2, 15, 0.39
    SW, SH = 9, 7
    UP, DONE = 0.65, 3.4                # it's up in the picture; the last row's done
    LEAVE, LEFT = 4.0, 5.3             # the needles are drawn out
    BEGUN = 7                           # rows there already
    HANDS = 2.7                         # stitches a second, as the hands go
    SLOPE = 0.066                       # how the needles lean, up to where they meet
    DRAPE = 84                          # how far down the cloth hangs straight again

    def __init__(self, job: dict):
        super().__init__(job)
        pick = random.Random(job["title"] + "k").choice([0, 1, 2])
        self.ground, self.band, self.white, self.gold = [((140, 32, 34), (38, 74, 54), (238, 230, 212), (214, 166, 74)),
                                                         ((36, 70, 56), (140, 34, 34), (240, 232, 214), (220, 176, 92)),
                                                         ((44, 56, 88), (150, 40, 36), (238, 232, 218), (216, 172, 92))][pick]
        cols = 117
        title, by = _plain(job["title"]).strip() or "CHRISTMAS", _plain(job["label"]).strip()
        room = cols - 8
        big = 2 if _wide(title) * 2 + 4 <= room else 1
        lines = [title]
        if big == 1 and _wide(title) > room:
            w = title.split()
            at = min(range(1, max(2, len(w))), key=lambda i: max(_wide(" ".join(w[:i])), _wide(" ".join(w[i:]))))
            lines = [" ".join(w[:at]), " ".join(w[at:])]
            lines = [x if _wide(x) <= room else self._cut(x, room) for x in lines if x]
        by = by if _wide(by) <= room else self._cut(by, room)
        R = 7 * big
        rows = 13 + (R + 2) * len(lines) + 1 + 7 + 4
        grid = [[0] * cols for _ in range(rows)]        # 0 ground, 1 band, 2 white, 3 gold
        self._border(grid, 1, cols)
        y = 12
        for x in lines:
            self._write(grid, x, (cols - _wide(x) * big) // 2, y, 2, big)
            y += R + 2
        self._write(grid, by, (cols - _wide(by)) // 2, y + 1, 3, 1)
        self.rows, self.cols, self.grid = rows, cols, grid
        self._art(grid)

    @staticmethod
    def _cut(s: str, room: int) -> str:
        while s and _wide(s + "...") > room:
            s = s[:-1]
        return s.rstrip() + "..."

    @staticmethod
    def _write(grid, text, x, y, v, k):
        for c in text:
            g = _A[c].split()
            for j, row in enumerate(g):
                for i, bit in enumerate(row):
                    if bit == "1":
                        for a in range(k):
                            for b in range(k):
                                if 0 <= y + j * k + a < len(grid) and 0 <= x + i * k + b < len(grid[0]):
                                    grid[y + j * k + a][x + i * k + b] = v
            x += (len(g[0]) + 1) * k

    @staticmethod
    def _border(grid, top, cols):
        """Fair Isle across the top: a line of trees and snowflakes."""
        tree = ["0001000", "0011100", "0111110", "0011100", "0111110", "1111111", "0001000"]
        flake = ["0001000", "0101010", "0010100", "1101011", "0010100", "0101010", "0001000"]
        for x in range(cols):
            grid[top][x] = 1
            grid[top + 1][x] = 2 if x % 2 else 1
        for n, x in enumerate(range(3, cols - 7, 11)):
            art = tree if n % 2 else flake
            for j, row in enumerate(art):
                for i, bit in enumerate(row):
                    if bit == "1":
                        grid[top + 2 + j][x + i] = 2      # (no more than two colors in a round: nobody carries three)

    def _art(self, grid):
        sw, sh = self.SW, self.SH
        self.colours = col = [self.ground, self.band, self.white, self.gold]
        w = self.cols * sw
        self.x0 = (W - w) // 2
        r = random.Random(3)
        strips = []
        for row in grid:
            st = blank(w, round(sh * 1.6))
            for x, v in enumerate(row):
                st.alpha_composite(_stitch(col[v], sw, sh, r.randrange(4)), (x * sw, 0))
            strips.append(st)
        self.hh = self.rows * sh + round(sh * 0.6)
        whole = blank(w, self.hh + 10)
        whole.alpha_composite(Image.new("RGBA", (w, self.hh - 4), (*[round(c * 0.36) for c in self.ground], 255)), (0, 3))
        for j in range(self.rows - 1, -1, -1):
            whole.alpha_composite(strips[j], (0, j * sh))
        whole = self._wool(whole)
        # its edges roll under a little, as stockinette's do
        shade = Image.new("L", whole.size, 0)
        d = ImageDraw.Draw(shade)
        for i in range(26):
            v = round(190 * (1 - i / 26) ** 2)
            d.line((i, 0, i, whole.height), fill=v)
            d.line((w - 1 - i, 0, w - 1 - i, whole.height), fill=v)
        a = whole.getchannel("A")
        whole.paste((14, 6, 6, 255), (0, 0), shade)
        whole.putalpha(a)
        # the sides wander by a hair: no two rows are quite as wide
        pad = blank(w + 12, whole.height)
        for j in range(0, whole.height, sh):
            dx = round(1.3 * math.sin(j * 0.23) + r.uniform(-0.8, 0.8))
            pad.alpha_composite(whole.crop((0, j, w, min(whole.height, j + sh))), (6 + dx, j))
        self.whole = pad
        self.loops = [self._loops([col[v] for v in row]) for row in grid]
        self.chain = self._wool(self._bound(col[1]))
        self.wood = [self._needle(sd) for sd in (0, 1)]
        self.flipped = self.wood[0].transpose(Image.FLIP_LEFT_RIGHT)

    @staticmethod
    def _needle(which: int) -> Image.Image:
        """A straight wooden needle, its point at the left: turned birch, oiled, with a brass collar and a lacquered knob."""
        n, h, k = 660, 60, 2
        N, H, m, hw = n * k, h * k, h * k / 2, 8.2 * k
        # round: dark underneath, light a third of the way down, and a thin shine along the top
        turn = [(0.0, (206, 160, 108)), (0.16, (236, 198, 148)), (0.34, (246, 216, 172)), (0.56, (214, 166, 112)), (0.82, (150, 102, 60)), (1.0, (92, 58, 34))]
        col = Image.new("RGB", (1, H))
        for y in range(H):
            f = min(1.0, max(0.0, (y - (m - hw)) / (2 * hw)))
            for (a, ca), (b, cb) in zip(turn, turn[1:]):
                if a <= f <= b:
                    q = (f - a) / (b - a)
                    col.putpixel((0, y), tuple(round(u + (v - u) * q) for u, v in zip(ca, cb)))
                    break
        im = col.resize((N, H))
        grain = noise(N, H, 70 + which, 1.0).resize((max(2, N // 34), H // 2), Image.BOX).resize((N, H), Image.BICUBIC)
        im.paste((122, 74, 38), (0, 0), pt(grain, lambda v: max(0, v - 128) * 2.2))
        im.paste((250, 222, 178), (0, 0), pt(grain, lambda v: max(0, 124 - v) * 1.2))
        shape = Image.new("L", (N, H), 0)
        d = ImageDraw.Draw(shape)
        end = N - 46 * k
        pts = [(x, m - hw * min(1.0, (max(0.0, x / (64 * k))) ** 0.62) * (1 if x > 3 else 0.12)) for x in range(0, 66 * k, 2)]
        d.polygon(pts + [(end, m - hw), (end, m + hw)] + [(x, 2 * m - y) for x, y in reversed(pts)], fill=255)
        out_ = Image.new("RGBA", (N, H), (0, 0, 0, 0))
        out_.paste(im, (0, 0), shape.filter(ImageFilter.GaussianBlur(0.8)))
        shine = Image.new("L", (N, H), 0)
        ImageDraw.Draw(shine).line((34 * k, m - hw * 0.50, end - 10, m - hw * 0.50), fill=210, width=round(1.5 * k))
        shine = ImageChops.multiply(shine.filter(ImageFilter.GaussianBlur(1.6)), pt(noise(N, H, 80 + which, 60), lambda v: 120 + v * 0.5))
        out_.paste((255, 250, 236, 255), (0, 0), ImageChops.multiply(shine, shape))
        # burned into the wood: what size it is
        mark = ink("8 mm", 10 * k, (112, 68, 36), weight=700, rough=0.5)
        put(out_, mark, end - 60 * k, m - mark.height / 2)
        # the collar, then the knob
        d = ImageDraw.Draw(out_)
        for y in range(round(m - hw * 1.12), round(m + hw * 1.12)):
            f = (y - (m - hw * 1.12)) / (2.24 * hw)
            g = 1 - abs(f - 0.30) * 1.5
            d.line((end - 4 * k, y, end + 9 * k, y), fill=(round(120 + 126 * max(0, g)), round(84 + 108 * max(0, g)), round(34 + 66 * max(0, g)), 255))
        for x in (end - 3 * k, end + 6 * k):
            d.line((x, m - hw * 1.12, x, m + hw * 1.12), fill=(104, 70, 26, 255), width=k // 2)
        cx, cy, rad = end + 25 * k, m, 19 * k
        ball = Image.new("L", (2 * rad, 2 * rad), 0)
        ImageDraw.Draw(ball).ellipse((0, 0, 2 * rad - 1, 2 * rad - 1), fill=255)
        rd = Image.radial_gradient("L").resize((round(rad * 4.2), round(rad * 4.2)))
        rd = rd.crop((round(rad * 1.42), round(rad * 1.50), round(rad * 1.42) + 2 * rad, round(rad * 1.50) + 2 * rad))
        body = Image.merge("RGB", [pt(rd, lambda v, a=a, b=b: a + (b - a) * min(1.0, v / 150) ** 0.9) for a, b in ((232, 74), (70, 8), (58, 12))])
        out_.paste(body, (round(cx - rad), round(cy - rad)), ball)
        gl = Image.new("L", out_.size, 0)
        ImageDraw.Draw(gl).ellipse((cx - rad * 0.52, cy - rad * 0.66, cx + rad * 0.02, cy - rad * 0.28), fill=235)
        ImageDraw.Draw(gl).arc((cx - rad * 0.80, cy - rad * 0.80, cx + rad * 0.80, cy + rad * 0.80), 30, 95, fill=90, width=2 * k)
        out_.paste((255, 244, 236, 255), (0, 0), ImageChops.multiply(gl.filter(ImageFilter.GaussianBlur(1.7 * k)), out_.getchannel("A")))
        return out_.resize((n, h), Image.LANCZOS)

    @staticmethod
    def _wool(im: Image.Image) -> Image.Image:
        """Wool isn't flat, or one color, and it has a little fuzz on it."""
        a = im.getchannel("A")
        rgb = im.convert("RGB")
        rgb.paste((20, 8, 8), (0, 0), pt(noise(im.width, im.height, 5, 120), lambda v: max(0, v - 110) * 0.30))
        rgb.paste((255, 236, 206), (0, 0), pt(noise(im.width, im.height, 6, 150), lambda v: max(0, v - 140) * 0.20))
        rgb.paste((255, 244, 226), (0, 0), pt(noise(im.width, im.height, 9, 1.6), lambda v: max(0, v - 178) * 0.34))
        o = rgb.convert("RGBA")
        o.putalpha(a)
        return o

    LOOP = 19     # how tall the picture of a row of loops is; the needle goes through it 8 down

    def _loops(self, colours: list) -> Image.Image:
        """A row of live stitches. Facing us, each one's right leg is in front of the needle and leans a little."""
        k, sw, h = 4, self.SW, self.LOOP
        im = Image.new("RGBA", (self.cols * sw * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for x, c in enumerate(colours):
            cx = (x + 0.5) * sw
            legs = [(cx - 1.4, h - 1), (cx + 0.4, 12), (cx + 2.2, 7), (cx + 1.8, 3.2), (cx - 0.6, 2.0)]
            for wide, shade in ((5.6, 0.40), (4.4, 0.86), (1.7, 1.18)):
                q = tuple(min(255, round(v * shade + (10 if shade > 1 else 0))) for v in c)
                off = -0.6 if shade > 1 else 0
                d.line([((px + off) * k, py * k) for px, py in legs], fill=(*q, 255), width=round(wide * k), joint="curve")
                for px, py in (legs[0], legs[-1]):
                    d.ellipse(((px + off - wide / 2) * k, (py - wide / 2) * k, (px + off + wide / 2) * k, (py + wide / 2) * k), fill=(*q, 255))
            for t in range(4):      # the twist of the yarn
                py = 4.5 + t * 3.4
                d.line(((cx - 0.6) * k, (py + 1.3) * k, (cx + 3.0) * k, (py - 1.0) * k), fill=(*[round(v * 0.62) for v in c], 200), width=round(0.7 * k))
        return im.resize((self.cols * sw, h), Image.LANCZOS)

    def _bound(self, c: tuple) -> Image.Image:
        """The bound-off edge: a chain of stitches lying on their sides, each through the last."""
        k, sw, h = 4, self.SW, 13
        im = Image.new("RGBA", ((self.cols * sw + 4) * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for x in range(self.cols - 1, -1, -1):
            x0 = x * sw + 2
            for sd in (-1, 1):
                a, b = (x0 + 0.4, 6.5 + sd * 0.7), (x0 + sw + 1.6, 6.5 + sd * 3.4)
                for wide, shade, up in ((5.4, 0.40, 0.0), (4.3, 0.86, -0.2), (1.5, 1.16, -0.8)):
                    q = tuple(min(255, round(v * shade + (10 if shade > 1 else 0))) for v in c)
                    d.line((a[0] * k, (a[1] + up) * k, b[0] * k, (b[1] + up) * k), fill=(*q, 255), width=round(wide * k))
                    for px, py in (a, b):
                        d.ellipse(((px - wide / 2) * k, (py + up - wide / 2) * k, (px + wide / 2) * k, (py + up + wide / 2) * k), fill=(*q, 255))
        return im.resize((self.cols * sw + 4, h), Image.LANCZOS)

    # ---- how far it's got ------------------------------------------------------------------------
    def long(self, t: float) -> float:
        """How many rows there are. It only ever gets longer, and it starts and stops gently."""
        k = min(1.0, max(0.0, (t - self.UP * 0.55) / (self.DONE - self.UP * 0.55)))
        a = 0.24        # (gathers speed, keeps it, and slows)
        e = k * k / (2 * a) if k < a else k - a / 2 if k < 1 - a else 1 - a - (1 - k) ** 2 / (2 * a)
        return self.BEGUN + (self.rows - self.BEGUN) * e / (1 - a)

    def hands(self, t: float) -> tuple[float, float]:
        """(where they are in a stitch, how much they're moving): they come to rest when it's done."""
        return (t * self.HANDS) % 1.0, 1 - ss((t - self.DONE + 0.35) / 0.8)

    def drawn(self, t: float) -> float:
        """How far out the needles have been drawn, 0 to 1: gently away, and gently gone."""
        k = min(1.0, max(0.0, (t - self.LEAVE) / (self.LEFT - self.LEAVE)))
        return k * k * k * (k * (k * 6 - 15) + 10)

    # ---- drawing it ------------------------------------------------------------------------------
    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        if t <= 0:
            return g
        sh = self.SH
        end = length - self.OUT
        down = (self.hh + 140) * into((t - end) / 0.95, 2.1) + 190 * (1 - out(t / self.UP, 2.4))
        n = self.long(t)
        done = self.rows - n                            # rows still to come (from the top)
        foot = G + 10 - self.hh
        y = foot + done * sh                            # the top of the knitting
        ph, live = self.hands(t)
        gone = self.drawn(t)
        # the cloth stays where it is; it's only ever added to at the top
        cloth = blank()
        cut_ = max(0, math.floor(y - foot))
        put(cloth, self.whole.crop((0, cut_, self.whole.width, self.whole.height)), self.x0 - 6, foot + cut_)
        # the live stitches: each row of them runs into the next, like a picture of something moving
        top = max(0, math.floor(done))
        row, f = min(top, self.rows - 1), done - top
        a, b = self.loops[row], self.loops[max(0, row - 1)]
        strip = Image.blend(b, a, f) if f > 0 else a
        fy = y - 11
        iy = math.floor(fy)
        tall = blank(strip.width, strip.height + 2)
        tall.paste(strip, (0, 1))
        tall = tall.transform(tall.size, Image.AFFINE, (1, 0, 0, 0, 1, iy - fy), Image.BILINEAR)     # to a fraction of a pixel
        shut = gone * self.AWAY - self.CROSS      # how far each side of the middle the stitches have closed
        if shut > 0:
            mid = self.cols * self.SW / 2
            closed = Image.new("L", tall.size, 0)
            ImageDraw.Draw(closed).rectangle((mid - shut, 0, mid + shut, tall.height), fill=255)
            closed = closed.filter(ImageFilter.GaussianBlur(7))
            tall.putalpha(ImageChops.multiply(tall.getchannel("A"), ImageChops.invert(closed)))
            edge = self.chain.copy()
            edge.putalpha(ImageChops.multiply(edge.getchannel("A"), closed.resize(edge.size)))
            put(cloth, edge, self.x0 - 2, iy + 4)
        put(cloth, tall, self.x0, iy - 1)
        cloth = self._draped(cloth, y - 12, t, ph, live, gone)
        sheet, p = shadow(cloth, 11, 0.5, 0, 3, 26)
        back, front = blank(), blank()
        self._points(back, front, y, t, ph, live, gone)
        put(g, back, 0, 0)
        put(g, sheet, -p, -p)
        put(g, front, 0, 0)
        # in and out, to a fraction of a pixel
        return g.transform(g.size, Image.AFFINE, (1, 0, 0, 0, 1, -down), Image.BILINEAR) if down > 0.01 else g

    def shutter(self, t: float, length: float) -> int:
        if t < self.UP or self.LEAVE < t < self.LEFT or t > length - self.OUT:
            return 4
        return 2 if t < self.DONE + 0.45 else 1

    AWAY, CROSS = 800, 60       # how far the needles go, and how far past each other they start

    def _rise(self, x: float, t: float = 0.0, ph: float = 0.0, live: float = 0.0, gone: float = 0.0) -> float:
        """How much higher the needles are at x than at the sides; and the ripple that runs along the stitches as they're worked."""
        half = self.cols * self.SW / 2
        d = abs(x - W / 2)
        a = 2 * math.pi * ph
        bob = 2.6 * math.sin(a) + 1.1 * math.sin(2 * a + 0.6)
        near = math.exp(-d / 230)
        ripple = 1.9 * math.sin(a - d / 62) * math.exp(-d / 330)
        return self.SLOPE * (1 - gone) * (half - d) + live * (bob * near + ripple + 1.2 * math.sin(a + 1.2) * (x - W / 2) / half)

    def _draped(self, im: Image.Image, y: float, t: float, ph: float, live: float, gone: float = 0.0) -> Image.Image:
        """Hung from the needles: pulled up most in the middle, less and less further down."""
        # the grid it's bent on stays where it is, or the cloth would shiver every time that moved along
        a, b = max(0, math.floor((y - 46) / 12) * 12), min(G, math.ceil((y + self.DRAPE + 40) / 12) * 12)
        if b - a < 24:
            return im
        rows_ = list(range(a, b, 12)) + ([b] if b % 12 else [])
        rows_ = rows_ if rows_[-1] == b else rows_ + [b]
        xs = list(range(0, W, 20)) + [W]
        lift = [self._rise(min(max(x, self.x0), W - self.x0), t, ph, live, gone) for x in xs]

        def back_to(u, v):      # which place comes up to here: the pull fades to nothing at the bottom of the drape
            s_ = v
            for _ in range(3):
                s_ = v + u * (1 - ss((s_ - y) / self.DRAPE))
            return s_ - a
        at = [[back_to(u, v) for v in rows_] for u in lift]
        mesh = []
        for i in range(len(xs) - 1):
            l, r_ = xs[i], xs[i + 1]
            for j in range(len(rows_) - 1):
                mesh.append(((l, rows_[j] - a, r_, rows_[j + 1] - a), (l, at[i][j], l, at[i][j + 1], r_, at[i + 1][j + 1], r_, at[i + 1][j])))
        tall = blank(W, b - a + 60)
        tall.paste(im.crop((0, a, W, min(G, b + 60))), (0, 0))
        o = im.copy()
        o.paste(tall.transform((W, b - a), Image.MESH, mesh, Image.BICUBIC), (0, a))
        return o

    def _other(self, at: float) -> tuple:
        """The second yarn's color, `at` rows from the top: it changes over a row or two, it doesn't jump."""
        def of(row):
            for q in range(max(0, min(self.rows - 1, row)), self.rows):     # (or what it last was, further down)
                got = [v for v in set(self.grid[q]) if v]
                if got:
                    return self.colours[min(got)]
            return self.gold
        near = [of(math.floor(at) + d) for d in (-1, 0, 1, 2)]
        f = at - math.floor(at)
        wt = (0.25 * (1 - f), 0.25, 0.25, 0.25 + 0.25 * f)
        wt = [w / sum(wt) for w in wt]
        return tuple(round(sum(c[k] * w for c, w in zip(near, wt))) for k in range(3))

    @staticmethod
    def _laid(im: Image.Image, degrees: float, px: float, py: float, x: float, y: float) -> tuple[Image.Image, int, int]:
        """A picture turned about its own point (px, py), with that point at (x, y) exactly: (it, where it goes)."""
        a = math.radians(degrees)
        c, s_ = math.cos(a), math.sin(a)
        pts = [((qx - px) * c - (qy - py) * s_ + x, (qx - px) * s_ + (qy - py) * c + y) for qx, qy in ((0, 0), (im.width, 0), (0, im.height), (im.width, im.height))]
        x0, y0 = math.floor(min(q[0] for q in pts)), math.floor(min(q[1] for q in pts))
        w, h = math.ceil(max(q[0] for q in pts)) - x0, math.ceil(max(q[1] for q in pts)) - y0
        ox, oy = x - x0, y - y0
        m = (c, s_, px - ox * c - oy * s_, -s_, c, py + ox * s_ - oy * c)
        return im.transform((w, h), Image.AFFINE, m, Image.BICUBIC), x0, y0

    def _points(self, back: Image.Image, front: Image.Image, y: float, t: float, ph: float, live: float, gone: float = 0.0):
        """The needles through the stitches, crossing in the middle, and the yarn: a color from each side, as somebody knitting with
        two of them holds it. In, round, through and off, over and over, and the rest of it goes along with that."""
        cx, ang = W / 2, math.degrees(math.atan(self.SLOPE))
        if gone >= 1:
            return
        a, far = 2 * math.pi * ph, gone * self.AWAY
        yy = y - 2 - self._rise(cx, t, ph, live)
        go = lambda off, n=1: math.sin(n * a + off) * live      # noqa: E731
        # (how far past the middle its point is, how high, how far it's turned): the right one goes in under the left one and out
        left = (60 + 3.5 * go(2.6), -15 + 2.2 * go(1.2), 0.20 * go(2.2) + 0.08 * go(0.4, 2))
        right = (60 + 14.0 * go(0.0), -16 + 4.0 * go(1.6), 0.34 * go(1.1) + 0.12 * go(0.0, 2))
        # the yarn
        other = self._other(self.rows - self.long(t))
        for i, c in enumerate((self.ground, other)):
            sd = 1 if i == 0 else -1
            held = ss(far / 130)      # (by now it's caught round the needle that's going, just behind its point, and goes with it)
            sx = cx + sd * ((9 + far) * (1 - held) + (far + 34) * held) + 2.4 * math.cos(a + i * 2.4) * live
            sy = yy - 17 + (far + 34) * math.sin(math.radians(ang + 0.9)) * held + 6 * held + 2.0 * math.sin(a + i * 2.4) * live
            if abs(sx - cx) > W / 2 + 20:
                continue
            ex, ey = (W + 40 if sd > 0 else -40), max(20, y - 80 - self._rise(cx)) + 60 * gone + 0.8 * go(0.8 + i)
            pts = []
            for q in range(61):
                f = q / 60
                # it hangs, and every stitch gives it a tug that runs along it and dies away
                hang = (50 - 5 * i) * (1 - gone) * math.sin(math.pi * min(1.0, f * 1.04)) * (1 - 0.35 * f)
                tug = 1.9 * live * math.exp(-3.4 * f) * math.sin(a - 7.5 * f + i * 2.4) * ss(f / 0.06)
                slow = 0.5 * live * math.sin(a + 5 * f + i) * f
                pts.append((sx + (ex - sx) * f, sy + (ey - sy) * (1 - (1 - f) ** 2.0) + hang + tug + slow))
            self._yarn(back, pts, c, self._fed(t), 30 + i)
        for sd, (dx, dy, tilt) in enumerate((left, right)):
            im = self.wood[sd] if sd else self.flipped
            deg = ang + 0.9 + tilt if sd else -(ang + 0.9 + tilt)
            # (drawn out, it goes straight back along itself)
            ox, oy = far * math.cos(math.radians(deg)) * (1 if sd else -1), far * math.sin(math.radians(abs(deg)))
            nd, nx, ny = self._laid(im, deg, 1 if sd else im.width - 1, im.height / 2, (cx - dx if sd else cx + dx) + ox, yy + dy + oy)
            sh_, p = shadow(nd, 5, 0.42, 1, 5, 14)
            put(back, sh_, nx - p, ny - p)
        # and the stitch that's being made: round the point, through, and off
        c = other
        k = 4
        big = blank(48 * k, 52 * k)
        e = ImageDraw.Draw(big)
        u = 0.5 + 0.5 * math.sin(a - 0.9) * live
        v = 0.5 + 0.5 * math.sin(a + 0.7) * live
        path = [(33 - 3 * v, 17 + 3 * u), (29, 9 + 3 * u), (23, 8 + 2.5 * u), (18.5 - 1.5 * v, 13 + 3 * u), (17 - 2 * v, 22), (18, 30 + 4 * u), (20, 36 + 6 * u)]
        smooth = []
        for q in range(len(path) - 1):
            p0, p1, p2, p3 = path[max(0, q - 1)], path[q], path[q + 1], path[min(len(path) - 1, q + 2)]
            for w in range(8):
                f = w / 8
                smooth.append(tuple(.5 * (2 * p1[z] + (p2[z] - p0[z]) * f + (2 * p0[z] - 5 * p1[z] + 4 * p2[z] - p3[z]) * f * f + (3 * p1[z] - p0[z] - 3 * p2[z] + p3[z]) * f ** 3) for z in (0, 1)))
        for wide, shade, off in ((7.4, 0.40, 0.0), (6.0, 0.80, -0.3), (4.2, 1.0, -0.7), (1.8, 1.22, -1.4)):
            q = tuple(min(255, round(z * shade)) for z in c)
            for x_, y_ in smooth:
                e.ellipse(((x_ + off - wide / 2) * k, (y_ + off - wide / 2) * k, (x_ + off + wide / 2) * k, (y_ + off + wide / 2) * k), fill=(*q, 255))
        for n_ in range(0, len(smooth), 4):
            x_, y_ = smooth[n_]
            e.line(((x_ - 2.2) * k, (y_ + 1.7) * k, (x_ + 2.2) * k, (y_ - 1.7) * k), fill=(*[round(z * 0.58) for z in c], 200), width=round(0.8 * k))
        lp, p = shadow(big.resize((48, 52), Image.LANCZOS), 2.4, 0.5, 1, 2, 8)
        fx, fy = cx - 25 + 2.0 * go(0.0), yy - 31
        ix, iy = math.floor(fx), math.floor(fy)
        lp2 = blank(lp.width + 2, lp.height + 2)
        lp2.paste(lp, (1, 1))
        put(front, lp2.transform(lp2.size, Image.AFFINE, (1, 0, ix - fx, 0, 1, iy - fy), Image.BILINEAR), ix - p - 1, iy - p - 1, 1 - ss(far / 70))

    def _fed(self, t: float) -> float:
        """How much yarn's gone through: it slows to nothing as the hands do."""
        k = min(t, self.DONE + 0.45)
        return 46 * (k - 0.5 * max(0.0, k - (self.DONE - 0.35)) ** 2 / 0.8)

    @staticmethod
    def _yarn(on: Image.Image, pts: list, c: tuple, fed: float, seed: int):
        """Wool: plied, its twist moving along as it's drawn in, with a fuzz to it and a shadow under it."""
        k = 2
        x0, y0 = math.floor(min(p[0] for p in pts)) - 14, math.floor(min(p[1] for p in pts)) - 14
        w, h = math.ceil(max(p[0] for p in pts)) + 14 - x0, math.ceil(max(p[1] for p in pts)) + 18 - y0
        if w < 2 or h < 2:
            return
        P = [((x - x0) * k, (y - y0) * k) for x, y in pts]
        lay = blank(w * k, h * k)
        d = ImageDraw.Draw(lay)
        tone = lambda f: tuple(min(255, round(z * f + (12 if f > 1 else 0))) for z in c)      # noqa: E731
        d.line([(x + 2, y + 8) for x, y in P], fill=(8, 5, 3, 70), width=9 * k, joint="curve")
        d.line(P, fill=(*tone(1.0), 60), width=round(10.5 * k), joint="curve")       # the fuzz
        for wide, f, up in ((8.0, 0.40, 0), (6.8, 0.72, -0.5), (5.2, 0.94, -1.2), (2.2, 1.16, -2.2)):
            d.line([(x, y + up) for x, y in P], fill=(*tone(f), 255), width=round(wide * k), joint="curve")
        # the plies: evenly along it, however it bends, and moving with it
        along, r, q = 0.0, random.Random(seed), (-fed) % 8.6
        for (xa, ya), (xb, yb) in zip(P, P[1:]):
            seg = math.hypot(xb - xa, yb - ya) / k
            while q < along + seg and seg > 0:
                f = (q - along) / seg
                x, y = xa + (xb - xa) * f, ya + (yb - ya) * f
                ux, uy = (xb - xa) / seg / k, (yb - ya) / seg / k
                for sh_, wd, off in ((0.50, 1.5, 0.0), (1.20, 0.9, 1.7)):
                    ax, ay = x + (ux * (off - 2.6) - uy * 3.1) * k, y + (uy * (off - 2.6) + ux * 3.1) * k
                    bx, by = x + (ux * (off + 2.6) + uy * 3.1) * k, y + (uy * (off + 2.6) - ux * 3.1) * k
                    d.line((ax, ay, bx, by), fill=(*tone(sh_), 150 if sh_ < 1 else 90), width=round(wd * k))
                q += 8.6
            along += seg
        # a few loose fibers, carried along too
        n = len(P) - 1
        for _ in range(60):
            f0, side, ln, bend = r.random(), r.choice((-1, 1)), r.uniform(2.5, 5.5), r.uniform(-2.5, 2.5)
            f = (f0 + fed / 900) % 1.0
            i = min(n - 1, int(f * n))
            x, y = P[i][0] + (P[i + 1][0] - P[i][0]) * (f * n - i), P[i][1] + (P[i + 1][1] - P[i][1]) * (f * n - i)
            d.line((x, y + side * 3.2 * k, x + bend * k, y + side * (3.2 + ln * 0.7) * k), fill=(*tone(1.05), 90), width=1)
        put(on, lay.resize((w, h), Image.LANCZOS), x0, y0)


# ------------------------------------------------------------------------------------------------ the mixtape

class Tape(Style):
    name, label = "tape", "The Christmas mixtape"
    IN, OUT, HOLD, MID = 2.4, 1.3, 24, 0.5

    def __init__(self, job: dict):
        super().__init__(job)
        w, h = 520, 326
        self.w, self.h = w, h
        k = 2
        rnd = random.Random(job["title"] + "t")
        shell = Image.new("L", (w * k, h * k), 0)
        ImageDraw.Draw(shell).rounded_rectangle((0, 0, w * k - 1, h * k - 1), 22 * k, fill=255)
        shell = shell.resize((w, h), Image.LANCZOS)
        body = Image.new("RGB", (w, h), (46, 43, 42))
        body.paste((64, 60, 57), (0, 0), pt(noise(w, h, 31, 1.4), lambda v: v * 0.25))
        up = Image.linear_gradient("L").resize((w, h))
        body.paste((22, 20, 20), (0, 0), pt(up, lambda v: v * 0.55))
        body = body.convert("RGBA")
        d = ImageDraw.Draw(body)
        d.rounded_rectangle((2, 2, w - 3, h - 3), 20, outline=(96, 91, 86, 255), width=2)
        d.polygon([(96, h - 2), (118, h - 62), (w - 118, h - 62), (w - 96, h - 2)], fill=(38, 36, 35, 255), outline=(82, 78, 74, 255))
        for x, y, r in ((24, 24, 7), (w - 24, 24, 7), (24, h - 24, 7), (w - 24, h - 24, 7), (w / 2, h - 34, 6)):
            d.ellipse((x - r, y - r, x + r, y + r), fill=(84, 80, 77, 255), outline=(20, 18, 18, 255))
            d.line((x - r * .6, y - r * .6, x + r * .6, y + r * .6), fill=(30, 28, 28, 255), width=2)
            d.line((x - r * .6, y + r * .6, x + r * .6, y - r * .6), fill=(30, 28, 28, 255), width=2)
        for x in (150, w - 150):
            d.ellipse((x - 8, h - 30, x + 8, h - 14), fill=(16, 15, 15, 255))
        # the label: stuck on by hand, ruled, with a stripe across it
        lw, lh = w - 68, 216
        lab = paper(lw, lh, (240, 231, 208), 37, 18, 0.4).convert("RGBA")
        ld = ImageDraw.Draw(lab)
        stripe = [(156, 40, 32), (206, 148, 58), (52, 92, 70)]
        for i, c in enumerate(stripe):
            lay = Image.new("L", lab.size, 0)
            ImageDraw.Draw(lay).rectangle((0, 160 + i * 15, lw, 173 + i * 15), fill=255)
            lab.paste((*c, 255), (0, 0), ImageChops.multiply(lay, pt(noise(lw, lh, 40 + i, 4, 0.8), lambda v: 255 - max(0, 116 - v))))
        for y in (38, 76, 112):
            ld.line((62, y, lw - 22, y), fill=(150, 120, 90, 150), width=1)
        put(lab, ink("A", 36, (156, 40, 32), rough=0.5), 19, 14)
        lm = Image.new("L", (lw * k, lh * k), 0)
        ImageDraw.Draw(lm).rounded_rectangle((0, 0, lw * k - 1, lh * k - 1), 11 * k, fill=255)
        lab.putalpha(lm.resize((lw, lh), Image.LANCZOS))
        pens = [(36, 52, 116), (128, 30, 36), (34, 84, 56)]
        pen = rnd.choice(pens)
        lines, size = set_title(job["title"], "pen", lw - 92, 52, 40, 24)
        self.words = []
        if len(lines) == 1:
            self.words.append((ink(lines[0], size, pen, "pen", rough=0.3), 66, 76, 0.95, 0.7))
        else:
            for i, x in enumerate(lines):
                self.words.append((ink(x, min(size, 38), pen, "pen", rough=0.3, seed=3 + i), 66 + 5 * i, 39 + 37 * i, 0.95 + 0.6 * i, 0.55))
        by, bs = set_title(job["label"], "pen", lw - 150, 36, 36, 20)
        self.by = (ink(" ".join(by), bs, pen, "pen", rough=0.3, seed=8), 1.1 + 0.6 * len(lines), 0.55)
        self.lab, self.lw, self.lh = lab, lw, lh
        self.two = len(lines) > 1
        # the window the reels show through
        wx, wy, ww, wh = w / 2 - 112, 150, 224, 68
        hole = Image.new("L", (w * k, h * k), 0)
        ImageDraw.Draw(hole).rounded_rectangle((wx * k, wy * k, (wx + ww) * k, (wy + wh) * k), 36 * k, fill=255)
        self.hole = hole.resize((w, h), Image.LANCZOS)
        self.at = (wx, wy, ww, wh)
        self.body, self.shell = body, shell
        note = turned(ink("Christmas mix", 24, (96, 70, 50), "pen", rough=0.3), 0)
        self.note = note
        self.reel = self._reel()

    @staticmethod
    def _reel() -> Image.Image:
        k, n = 3, 60
        im = Image.new("RGBA", (n * k, n * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.ellipse((2 * k, 2 * k, (n - 2) * k, (n - 2) * k), fill=(232, 226, 212, 255), outline=(120, 112, 100, 255), width=k)
        d.ellipse((13 * k, 13 * k, (n - 13) * k, (n - 13) * k), fill=(24, 22, 22, 255))
        for i in range(6):
            a = math.radians(i * 60)
            x, y = n / 2 + math.cos(a) * 16, n / 2 + math.sin(a) * 16
            d.line(((n / 2 + math.cos(a) * 18) * k, (n / 2 + math.sin(a) * 18) * k, (n / 2 + math.cos(a) * 11) * k, (n / 2 + math.sin(a) * 11) * k),
                   fill=(232, 226, 212, 255), width=5 * k)
        return im.resize((n, n), Image.LANCZOS)

    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        if t <= 0:
            return g
        w, h = self.w, self.h
        end = length - self.OUT
        wx, wy, ww, wh = self.at
        tape = self.body.copy()
        lab = self.lab.copy()
        for im, x, base, at, took in self.words:
            p = write_on(im, (t - at) / took)
            if p is not None:
                put(lab, p, x, base - im.height * 0.86)
        im, at, took = self.by
        p = write_on(im, (t - at) / took)
        if p is not None:
            put(lab, p, self.lw - 26 - im.width, 112 - im.height * 0.86)
        put(tape, lab, 34, 30)
        # through the window: the brown of the tape, more of it on one side than the other, and the reels going round
        win = Image.new("RGBA", (w, h), (20, 18, 18, 255))
        d = ImageDraw.Draw(win)
        cy = wy + wh / 2
        for x, r in ((wx + 44, 62), (wx + ww - 44, 42)):
            d.ellipse((x - r, cy - r, x + r, cy + r), fill=(62, 40, 28, 255), outline=(90, 62, 44, 255), width=2)
            for q in range(int(r) - 4, 30, -5):
                d.ellipse((x - q, cy - q, x + q, cy + q), outline=(74, 49, 35, 255))
            reel = self.reel.rotate(-(t * 92) % 360, resample=Image.BICUBIC)
            put(win, reel, x - 30, cy - 30)
        tape.paste(win, (0, 0), self.hole)
        rim = ImageChops.subtract(self.hole.filter(ImageFilter.MaxFilter(5)), self.hole)
        tape.paste((90, 84, 76, 255), (0, 0), pt(rim, lambda v: v * 0.8))
        glare = Image.new("L", (w, h), 0)
        ImageDraw.Draw(glare).polygon([(wx + 70, wy), (wx + 130, wy), (wx + 86, wy + wh), (wx + 26, wy + wh)], fill=90)
        tape.paste((255, 255, 255, 255), (0, 0), ImageChops.multiply(glare.filter(ImageFilter.GaussianBlur(3)), pt(self.hole, lambda v: v * 0.5)))
        tape.putalpha(self.shell)
        sh, pad = shadow(tape, 14, 0.62, 5, 11, 40)
        up = spring(t / 0.95) if t < 1.6 else 1.0
        away = into((t - end - 0.1) / 0.75, 2.2)
        tilt = -2.6 + 7 * (1 - up) + 0.3 * math.sin(1.3 * t) - 5 * away
        sh = turned(sh, tilt)
        cx, cy = 86 + w / 2, G - h / 2 - 22 + (G + 60) * (1 - up) + 460 * away
        put(g, sh, cx - sh.width / 2, cy - sh.height / 2)
        return g


TUNES: dict[str, type[Style]] = {c.name: c for c in (Record, Tag, Knit, Tape)}
