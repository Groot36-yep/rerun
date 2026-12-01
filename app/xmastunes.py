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
    """A sweater, in the round, on a circular needle, as it's really done. The stitches waiting are on the left tip, the ones
    that have been worked on the right; the right tip goes into the next one, the yarn goes round it, it's drawn through, and the
    old stitch is let off. Every round's knitted right to left, in two yarns where there are two colors. It begins at a knitter's
    own pace, then goes by in a blur; and it's bound off, because nobody takes the needle out of live stitches."""
    name, label = "knit", "A sweater being knitted"
    IN, OUT, HOLD, MID = 7.2, 1.2, 15, 0.75
    SW, SH = 9, 7
    UP = 0.75                           # it's brought up into the picture by now
    SLOW, SLOW_END = 4, 2.6            # this many stitches at a knitter's own pace, until then
    DONE, OFF = 5.35, 6.5                # the last round's finished; it's all bound off
    ROUNDS = 4                          # how many rounds are knitted while we watch
    TIP = 152                           # the stiff part of the needle, before the cable

    def __init__(self, job: dict):
        super().__init__(job)
        pick = random.Random(job["title"] + "k").choice([0, 1, 2])
        self.ground, self.band, self.white, self.gold = [((140, 32, 34), (38, 74, 54), (238, 230, 212), (214, 166, 74)),
                                                         ((36, 70, 56), (140, 34, 34), (240, 232, 214), (220, 176, 92)),
                                                         ((44, 56, 88), (150, 40, 36), (238, 232, 218), (216, 172, 92))][pick]
        cols = math.ceil(W / self.SW) + 1
        title, by = _plain(job["title"]).strip() or "CHRISTMAS", _plain(job["label"]).strip()
        room = cols - 10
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
        self.whole = self._wool(whole)
        # the live stitches: a loop for each, its front leg over the needle
        self.loops = [self._loops([col[v] for v in row]) for row in grid[:self.ROUNDS + 2]]
        self.chain = self._wool(self._bound([col[1]] * self.cols))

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

    def _bound(self, colours: list) -> Image.Image:
        """The bound-off edge: a chain of stitches lying on their sides, each through the last."""
        k, sw, h = 4, self.SW, 11
        im = Image.new("RGBA", ((self.cols + 1) * sw * k, h * k), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for x in range(self.cols - 1, -1, -1):
            c, x0 = colours[x], x * sw
            for sd in (-1, 1):
                a, b = (x0 + 0.6, 5.5 + sd * 0.8), (x0 + sw + 1.8, 5.5 + sd * 3.0)
                for wide, shade in ((4.8, 0.42), (3.7, 0.92), (1.3, 1.18)):
                    q = tuple(min(255, round(v * shade + (8 if shade > 1 else 0))) for v in c)
                    d.line((a[0] * k, (a[1] - (0.5 if shade > 1 else 0)) * k, b[0] * k, (b[1] - (0.5 if shade > 1 else 0)) * k), fill=(*q, 255), width=round(wide * k))
                    for px, py in (a, b):
                        d.ellipse(((px - wide / 2) * k, (py - wide / 2) * k, (px + wide / 2) * k, (py + wide / 2) * k), fill=(*q, 255))
        return im.resize(((self.cols + 1) * sw, h), Image.LANCZOS)

    # ---- how far it's got ------------------------------------------------------------------------
    def worked(self, t: float) -> float:
        """How many stitches have been knitted, counted from where we came in: partway along a round."""
        total = self.ROUNDS * (self.cols + self.BACK) - self.BEGUN
        if t <= self.UP:
            return 0.0
        pace = self.SLOW / (self.SLOW_END - self.UP)
        if t <= self.SLOW_END:
            return pace * (t - self.UP)
        # it leaves at the pace it was going, gathers speed, and eases off at the end of the last round
        over = self.DONE - self.SLOW_END
        k = min(1.0, (t - self.SLOW_END) / over)
        gentle = pace * over
        return self.SLOW + gentle * k + (total - self.SLOW - gentle) * ss(k)

    BACK = 40       # the part of each round that's round the back, where we can't see it
    BEGUN = 92

    def place(self, t: float) -> tuple[int, float]:
        """(which round's being worked, how many of its stitches are done). Round 0's the last one knitted; -1's the bind-off.
        Fewer than none, or more than there are: it's round the back."""
        per, half = self.cols + self.BACK, self.BACK / 2
        if t >= self.DONE:
            return -1, ss((t - self.DONE) / (self.OFF - self.DONE)) * per - half
        n = self.worked(t) + self.BEGUN
        r = min(int(n // per), self.ROUNDS - 1)
        return self.ROUNDS - 1 - r, n - r * per - half

    # ---- drawing it ------------------------------------------------------------------------------
    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        if t <= 0:
            return g
        end = length - self.OUT
        away = into((t - end) / 0.85, 2)
        sw, sh = self.SW, self.SH
        rise = (self.hh + 60) * (1 - out(t / self.UP, 2.6)) + (self.hh + 70) * away
        top = G - self.hh + 10
        row, done = self.place(t)
        n = math.floor(done)
        part = done - n
        wx = self.cols * sw - n * sw - sw * 0.5             # the next stitch to be worked
        slow = t < self.SLOW_END
        live = t < self.OFF                                # it's on the needle
        y = top + (row + 1) * sh                            # the top of what the left tip's stitches hang from
        # the fabric: what's right of the tips is a round further on
        fab = blank()
        split = round(wx + sw * 0.5)
        hi, lo = max(0, row + 1), max(0, row + 2)
        if not live:
            fab.alpha_composite(self.whole.crop((0, 0, W, min(self.whole.height, G - top))), (0, top))
        else:
            for x0, x1, first in ((0, min(W, max(0, split)), lo), (min(W, max(0, split)), W, hi)):
                if x1 > x0 and first < self.rows:
                    piece = self.whole.crop((x0, first * sh, x1, self.whole.height))
                    put(fab, piece, x0, top + first * sh)
        loops = blank()
        if live:
            if row >= 0:
                put(loops, self._part(self.loops[row], split, W), max(split, 0), y - sh - 9)
            if split > 0 and row + 1 < len(self.loops):
                put(loops, self._part(self.loops[row + 1], 0, split), 0, y - 9)
        if row < 0:
            x = 0 if not live else max(0, split)
            if x < W:
                put(fab, self.chain.crop((x, 0, W, self.chain.height)), x, top - 7)
        # held up where it's being worked
        lift = (21 if live else 0) * (1 if t > 0.1 else t / 0.1)
        ph = part if slow else 0.40      # (too quick to see: the hands are a blur, not a twitch)
        dip = 1.4 * math.sin(2 * math.pi * part) if slow and live else 0.0
        fab, loops = (self._tent(im, wx, y, lift + dip) for im in (fab, loops))
        sheet, p = shadow(fab, 11, 0.5, 0, -2, 26)
        o = blank()
        put(o, sheet, -p, -p)
        if t < self.OFF + 0.6:
            k = into((t - self.OFF) / 0.6, 2)
            self._tips(o, loops, wx, y, lift + dip, ph, row, t, k, slow)
        else:
            o.alpha_composite(loops)
        put(g, o, 0, rise)
        return g

    @staticmethod
    def _part(im: Image.Image, x0: int, x1: int) -> Image.Image:
        x0, x1 = max(0, x0), min(im.width, max(0, x1))
        return im.crop((x0, 0, max(x0 + 1, x1), im.height)) if x1 > x0 else blank(1, 1)

    REACH = 172

    def _rise_at(self, x: float, wx: float, lift: float) -> float:
        """How much higher it's held at x than where it hangs."""
        return lift * max(0.0, 1 - abs(x - wx) / self.REACH) ** 1.25

    def _tent(self, im: Image.Image, wx: float, y: float, lift: float) -> Image.Image:
        x0, x1 = max(0, round((wx - self.REACH) / 10) * 10), min(W, round((wx + self.REACH) / 10) * 10)
        if lift < 0.3 or x1 - x0 < 10:
            return im
        a, b = max(0, round(y) - 44), min(G, round(y) + 120)
        if b - a < 30:
            return im
        cut_ = im.crop((x0, a, x1, b))
        mesh = []
        for l in range(0, x1 - x0, 10):
            r = min(l + 10, x1 - x0)
            u, v = self._rise_at(x0 + l, wx, lift), self._rise_at(x0 + r, wx, lift)
            mesh.append(((l, 0, r, b - a), (l, u, l, b - a, r, b - a, r, v)))
        o = im.copy()
        o.paste(cut_.transform(cut_.size, Image.MESH, mesh, Image.BICUBIC), (x0, a))
        return o

    def _tips(self, o: Image.Image, loops: Image.Image, wx: float, y: float, lift: float, ph: float, row: int, t: float, gone: float, slow: bool):
        """The needle's two tips and its cable, the yarn, and the live stitches over them."""
        sh, T = self.SH, self.TIP
        yl, yr = y - 1, y - 1 - (sh if row >= 0 else 0)
        seg = lambda x: ss(x)   # noqa: E731
        # in, round, through, off: what each part of a stitch does
        inn, rnd, thru, offs = seg(ph / 0.28), seg((ph - 0.26) / 0.30), seg((ph - 0.54) / 0.24), seg((ph - 0.78) / 0.22)
        poke = 12 * inn - 12 * thru                     # the right tip, in through the stitch and back out with the new one
        if gone > 0:
            poke = 0.0
        slope = lift * 1.25 / self.REACH
        tl, tr = 33 - 7 * math.sin(math.pi * offs), 17 + poke     # they cross, the left one a little in front
        up = -90 * gone
        left = [(wx + tl, yl - lift - slope * tl * 1.9 - 6), (wx - T, yl - self._rise_at(wx - T, wx, lift))]
        right = [(wx - tr, yr - lift - slope * tr * 2.0 - 4), (wx + T, yr - self._rise_at(wx + T, wx, lift))]
        left = [(x - 500 * gone, v + up * 0.4) for x, v in left]
        right = [(x + 420 * gone, v + up) for x, v in right]
        k = 2
        lay = blank(W * k, G * k)
        d = ImageDraw.Draw(lay)
        sc = lambda pts: [(a * k, b * k) for a, b in pts]   # noqa: E731
        # the cable: thin, and the stitches are strung along it
        if gone < 0.02:
            for tip, x1, yy in ((left, -30, yl), (right, W + 30, yr)):
                d.line(sc([tip[1], (x1, yy)]), fill=(120, 34, 40, 255), width=4 * k)
                d.line(sc([(tip[1][0], tip[1][1] - 1), (x1, yy - 1)]), fill=(196, 90, 92, 255), width=k)
        # the yarns: one for each color in the round, from behind the work, held off to the right
        at = self.grid[row][max(0, min(self.cols - 1, int(wx / self.SW)))] if row >= 0 else 1
        used = [at] + [v for v in sorted(set(self.grid[row])) if v != at] if row >= 0 else [1]      # the one it's knitting with first
        ring = 8 * rnd * (1 - offs)
        for i, v in enumerate(used[:2]):
            c = self.colours[v]
            # the one in use goes to the tip, and round it; the other's carried along behind, from the last stitch it made
            sx, sy = (wx + 5 - ring * math.cos(6.283 * rnd), yr - lift - 5 - ring * abs(math.sin(3.1416 * rnd))) if i == 0 else (wx + 22, yr - lift * 0.86 + 1)
            ex, ey = W + 40, yr - 62 - 26 * i + 5 * math.sin(t * 3.1 + i)
            if gone > 0:
                break
            pts = []
            for q in range(19):
                f = q / 18
                pts.append((sx + (ex - sx) * f, sy + (ey - sy) * (1 - (1 - f) ** 1.9) + (22 + 10 * i) * math.sin(math.pi * f) * (0.5 if i else 1)))
            for wide, shade in ((6.6, 0.42), (5.0, 0.92), (1.6, 1.2)):
                d.line(sc([(a, b - (1 if shade > 1 else 0)) for a, b in pts]), fill=(*[min(255, round(z * shade)) for z in c], 255), width=round(wide * k), joint="curve")
            for (xa, ya), (xb, yb) in zip(pts, pts[1:]):        # twisted
                m = max(1, int(math.hypot(xb - xa, yb - ya) / 6))
                for e in range(m):
                    cx, cy = xa + (xb - xa) * e / m, ya + (yb - ya) * e / m
                    d.line(sc([(cx - 2, cy + 2), (cx + 2, cy - 2)]), fill=(*[round(z * 0.60) for z in c], 190), width=k)
        # the right tip goes behind the left one while it's in the stitch
        behind = 0.12 < ph < 0.66 and gone == 0
        for tip in ((right, left) if behind else (left, right)):
            self._wood(d, tip[0], tip[1], k)
        o.alpha_composite(lay.resize((W, G), Image.LANCZOS))
        o.alpha_composite(loops)
        if row >= 0 and gone == 0 and slow:
            # the stitch being made: the yarn round the right tip, then drawn through and lengthening onto it
            c = self.colours[self.grid[row][max(0, min(self.cols - 1, int(wx / self.SW)))]]
            big = blank(44 * 4, 44 * 4)
            e = ImageDraw.Draw(big)
            if rnd > 0.05:
                # up behind the tip, over it, and down the front: what's in front of the tip is all we see of it
                f = min(1.0, rnd)
                path = [(26, 13), (23.5, 10.5), (21, 13), (19.5, 18), (19.5, 23), (21, 23 + 7 * thru)]
                n_ = max(2, round(1 + f * (len(path) - 1)))
                for wide, shade in ((5.8, 0.42), (4.5, 0.92), (1.6, 1.2)):
                    q = tuple(min(255, round(z * shade)) for z in c)
                    e.line([(a * 4, b * 4) for a, b in path[:n_]], fill=(*q, 255), width=round(wide * 4), joint="curve")
                    for a, b in (path[0], path[n_ - 1]):
                        e.ellipse(((a - wide / 2) * 4, (b - wide / 2) * 4, (a + wide / 2) * 4, (b + wide / 2) * 4), fill=(*q, 255))
                im = big.resize((44, 44), Image.LANCZOS)
                put(o, im, wx - 24 + 2.5 * thru + 1.5 * offs, right[0][1] + 5 - 18 + 3 * thru, 1.0 if rnd > 0.2 else rnd * 5)
        if row < 0 and gone == 0:      # binding off: one stitch is on the right tip, and the last is being passed over it
            c = self.colours[1]
            im = blank(60 * 4, 40 * 4)
            e = ImageDraw.Draw(im)
            hop = -7 * math.sin(math.pi * ph)
            for x, lift_ in ((20, 0), (32, hop)):
                for wide, shade in ((5.6, 0.42), (4.2, 0.92), (1.5, 1.2)):
                    q = tuple(min(255, round(z * shade)) for z in c)
                    e.line([((x - 2) * 4, 30 * 4), (x * 4, (18 + lift_) * 4), ((x + 2.4) * 4, (12 + lift_) * 4), (x * 4, (9 + lift_) * 4)], fill=(*q, 255), width=round(wide * 4), joint="curve")
            put(o, im.resize((60, 40), Image.LANCZOS), wx - 4, yr - lift - 17)

    @staticmethod
    def _wood(d: ImageDraw.ImageDraw, point: tuple, tail: tuple, k: int):
        """One tip: birch, tapered to a point, with the metal join where the cable goes in."""
        (x0, y0), (x1, y1) = point, tail
        n = math.hypot(x1 - x0, y1 - y0) or 1
        ux, uy = (x1 - x0) / n, (y1 - y0) / n
        nx, ny = -uy, ux
        if ny < 0:
            nx, ny = -nx, -ny
        at = lambda f, s: ((x0 + ux * f + nx * s) * k, (y0 + uy * f + ny * s) * k)     # noqa: E731
        hw = 4.6
        body = [at(0, 0), at(7, -1.7), at(26, -hw), at(n - 14, -hw), at(n - 14, hw), at(26, hw), at(7, 1.7)]
        d.polygon([(a + 2 * k * 0.6, b + 3 * k) for a, b in body], fill=(10, 6, 4, 70))
        d.polygon(body, fill=(120, 80, 46, 255))
        for s, c, w in ((1.6, (156, 108, 64), 4.4), (0.2, (198, 150, 98), 3.8), (-1.4, (222, 180, 128), 2.6), (-2.7, (238, 206, 160), 1.1)):
            d.line([at(20, s), at(n - 15, s)], fill=(*c, 255), width=round(w * k))
            d.line([at(4, s * 0.25), at(21, s)], fill=(*c, 255), width=max(1, round(w * 0.6 * k)))
        d.polygon([at(n - 15, -hw), at(n - 3, -hw * 0.7), at(n - 3, hw * 0.7), at(n - 15, hw)], fill=(150, 150, 154, 255))
        d.line([at(n - 14, -1.8), at(n - 4, -1.4)], fill=(224, 224, 228, 255), width=round(1.6 * k))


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
