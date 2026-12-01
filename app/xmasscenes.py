"""Something to look at while a song with no video plays: a fire in the hearth, a village in the snow, lights in the dark.

Each is a loop, drawn once by a process of its own at low priority and kept. A song is laid over it without drawing anything
again (see xmasmusic.py). They're made the way the Christmas looks are: cut out of paper, or your own photographs of lights.
"""
from __future__ import annotations

import json
import math
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from .xmaskit import Bulbs, blank, cut, lights, paper, pt, put, shadow

V = 1
W, H, FPS, LEN = 1280, 720, 20, 24     # it comes round every LEN seconds


def _wave(t: float, times: int, phase: float = 0.0) -> float:
    """A wave that comes round `times` in a loop, so the end meets the beginning."""
    return round(math.sin(2 * math.pi * ((times * t / LEN + phase) % 1.0)), 6)


def _vignette(dark: float = 0.5) -> Image.Image:
    m = Image.new("L", (W // 8, H // 8), 0)
    ImageDraw.Draw(m).ellipse((-18, -14, W // 8 + 18, H // 8 + 14), fill=255)
    m = m.filter(ImageFilter.GaussianBlur(17)).resize((W, H), Image.BICUBIC)
    return pt(m, lambda v: 255 - (255 - v) * dark)


def piece(pts, colour, seed, wobble=2.2, sh=(6, 0.55, 2, 5)):
    im, x, y = cut(pts, colour, seed, wobble)
    im, p = shadow(im, *sh, 22)
    return im, x - p, y - p


def box(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


class Lights:
    """Your photograph of lights, warming and cooling."""
    def __init__(self, photo: str = ""):
        self.b = Bulbs(lights(photo, W, H))
        self.v = _vignette(0.62)

    def frame(self, t: float) -> Image.Image:
        def level(v: int) -> float:
            q = v / 255
            return 255 * (0.80 + 0.20 * _wave(t, 5, q * 2.6) * _wave(t, 3, q * 1.3))
        lut = [max(0, min(255, round(level(v)))) for v in range(256)]
        im = Image.composite(self.b.lit, self.b.unlit, self.b.turn.point(lut))
        return ImageChops.multiply(im, Image.merge("RGB", (self.v,) * 3))


class Snow:
    """Scraps of paper, let fall: each comes down a whole number of times in a loop."""
    def __init__(self, n: int, top: float, bottom: float, seed: int, big=(3.5, 8.5), colour=(238, 228, 204)):
        r = random.Random(seed)
        self.top, self.span, self.flakes = top, bottom - top, []
        for i in range(n):
            s = r.uniform(*big)
            im, _, _ = cut([(9 + math.cos(a * 1.26 + i) * s, 9 + math.sin(a * 1.26 + i) * s) for a in range(5)], colour, 900 + i, 1.1)
            times = 1 if s < sum(big) / 2 and r.random() < 0.6 else 2
            self.flakes.append((im, r.uniform(-20, W + 20), r.random(), times, r.choice([1, 2, 3]), r.random(), r.choice([-1, 1]) * r.choice([1, 2])))

    def draw(self, g: Image.Image, t: float):
        for im, x, y0, times, sway, ph, spin in self.flakes:
            y = self.top - 20 + ((y0 + times * t / LEN) % 1.0) * (self.span + 40)
            k = im.rotate(360 * spin * t / LEN, resample=Image.BILINEAR, expand=True)
            put(g, k, x + 16 * _wave(t, sway, ph) - k.width / 2, y - k.height / 2)


class Village:
    """A village on a hill at night, cut out of paper, in the snow."""
    def __init__(self, _photo: str = ""):
        g = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        g.paste(paper(W, H, (28, 52, 70), 301, 24, 0.5), (0, 0))
        r = random.Random(7)
        for i in range(46):      # stars, punched
            x, y, s = r.uniform(10, W - 10), r.uniform(10, 330), r.uniform(1.2, 3.2)
            d = ImageDraw.Draw(g)
            d.ellipse((x - s, y - s, x + s, y + s), fill=(236, 222, 180, 255))
        moon, x, y = piece([(1010 + 74 * math.cos(a / 26 * 6.283), 140 + 74 * math.sin(a / 26 * 6.283)) for a in range(26)], (240, 226, 186), 305, 1.4, (16, 0.5, 2, 5))
        put(g, moon, x, y)
        for pts, c, seed in (([(-60, 430), (160, 360), (380, 410), (640, 340), (900, 400), (1120, 350), (1340, 400), (1340, 800), (-60, 800)], (38, 72, 88), 311),
                             ([(-60, 520), (220, 450), (520, 500), (800, 430), (1080, 490), (1340, 440), (1340, 800), (-60, 800)], (58, 96, 106), 312)):
            put(g, *piece(pts, c, seed, 4, (10, 0.55, 0, -3)))
        self.trees(g, [(70, 520, 130), (180, 500, 92), (1190, 486, 120), (1250, 520, 150), (610, 480, 84)], 320)
        put(g, *piece([(-60, 592), (200, 556), (470, 590), (760, 540), (1020, 580), (1340, 548), (1340, 800), (-60, 800)], (214, 210, 196), 331, 4, (10, 0.5, 0, -3)))
        self.windows, self.smoke = [], []
        houses = [(250, 604, 150, 118, (150, 62, 48), 341), (430, 590, 118, 150, (190, 138, 74), 342), (566, 612, 132, 104, (96, 112, 96), 343),
                  (742, 578, 112, 196, (186, 170, 140), 344), (880, 604, 152, 124, (142, 78, 56), 345), (1052, 610, 124, 110, (84, 92, 112), 346)]
        for x, base, w, h, c, seed in houses:
            rr = random.Random(seed)
            put(g, *piece(box(x - w / 2, base - h, x + w / 2, base + 30), c, seed, 2))
            church = seed == 344
            cx = x + w * 0.24
            if not church:
                put(g, *piece(box(cx - 10, base - h - w * 0.36, cx + 12, base - h + 6), (92, 62, 52), seed + 20, 1.4))
                self.smoke.append((cx, base - h - w * 0.38, rr.random()))
            roof = [(x - w * 0.62, base - h + 4), (x, base - h - w * (1.15 if church else 0.50)), (x + w * 0.62, base - h + 4)]
            put(g, *piece(roof, (58, 46, 50), seed + 10, 2))
            top = roof[1][1]
            snow = [(x - w * 0.62, base - h + 6), (x, top - 3), (x + w * 0.62, base - h + 6), (x + w * 0.44, base - h - 2), (x + w * 0.22, base - h - w * (0.3 if church else 0.12)),
                    (x + 2, top + w * (0.42 if church else 0.22)), (x - w * 0.2, base - h - w * (0.34 if church else 0.14)), (x - w * 0.42, base - h + 2)]
            put(g, *piece(snow, (236, 230, 212), seed + 12, 2.4, (3, 0.4, 0, 3)))
            cols = 1 if church else 2
            rows_ = 2 if h > 130 and not church else 1
            for i in range(cols):
                for j in range(rows_):
                    wx, wy = x + (i - (cols - 1) / 2) * w * 0.46, base - h + 30 + j * 50
                    self.windows.append((wx - 13, wy, wx + 13, wy + 32, rr.random()))
            put(g, *piece(box(x - 12, base - 40, x + 13, base + 12), (70, 44, 38), seed + 30, 1.2, (2, 0.4, 0, 1)))
        self.back = g
        glow = Image.new("L", (W, H), 0)
        panes = Image.new("L", (W, H), 0)
        for x0, y0, x1, y1, _ in self.windows:
            ImageDraw.Draw(glow).rectangle((x0 - 4, y0 - 4, x1 + 4, y1 + 4), fill=255)
            d = ImageDraw.Draw(panes)
            d.rectangle((x0, y0, x1, y1), fill=255)
            d.line(((x0 + x1) / 2, y0, (x0 + x1) / 2, y1), fill=0, width=3)
            d.line((x0, (y0 + y1) / 2, x1, (y0 + y1) / 2), fill=0, width=3)
        self.glow = glow.filter(ImageFilter.GaussianBlur(24))
        self.panes = panes.filter(ImageFilter.GaussianBlur(0.8))
        f = blank(W, H)
        put(f, *piece([(-60, 660), (240, 622), (560, 668), (900, 626), (1340, 664), (1340, 800), (-60, 800)], (240, 234, 216), 361, 4, (12, 0.5, 0, -4)))
        self.trees(f, [(96, 690, 250), (1176, 700, 290), (1010, 706, 150), (224, 704, 140)], 370)
        self.front = f
        self.far, self.near = Snow(70, 0, 640, 41, (2.5, 5)), Snow(46, 0, H, 42, (5, 9))
        self.v = _vignette(0.42)
        self.pane_colour = paper(W, H, (252, 206, 112), 391, 26, 0.3)

    @staticmethod
    def trees(g, spots, seed):
        tones = [(40, 84, 66), (52, 98, 74), (32, 70, 60), (66, 108, 80)]
        for i, (x, base, h) in enumerate(spots):
            put(g, *piece(box(x - h * .05, base - 8, x + h * .05, base + h * .12), (86, 58, 40), seed + i * 7, 1.2))
            for j in range(3):
                w2, y = h * (0.30 - 0.065 * j), base - h * 0.27 * j
                put(g, *piece([(x - w2, y), (x + w2 * 1.04, y - 3), (x + 2, y - h * (0.56 if j == 2 else 0.42))], tones[(i + j) % 4], seed + i * 7 + j + 1, 2.4))

    def frame(self, t: float) -> Image.Image:
        g = self.back.copy()
        for cx, cy, ph in self.smoke:       # puffs of paper, going up
            for k in range(3):
                f = (t / 8 + ph + k / 3) % 1.0
                s = 7 + 15 * f
                puff, _, _ = cut([(40 + math.cos(a * 0.9) * s, 40 + math.sin(a * 0.9) * s) for a in range(7)], (206, 206, 200), 800 + k, 1.6)
                put(g, puff, cx + 18 * f + 7 * math.sin(f * 7 + ph * 9) - puff.width / 2, cy - 84 * f - puff.height / 2, 0.75 * min(1, f * 5) * (1 - f) ** 0.7)
        warm = 0.86 + 0.14 * _wave(t, 9) * _wave(t, 5, .3)
        g.paste((255, 176, 84), (0, 0), pt(self.glow, lambda v: v * 0.62 * warm))
        g.paste(self.pane_colour, (0, 0), self.panes)
        self.far.draw(g, t)
        g.alpha_composite(self.front)
        self.near.draw(g, t)
        return ImageChops.multiply(g.convert("RGB"), Image.merge("RGB", (self.v,) * 3))


class Hearth:
    """A fire, stockings, and a tree in the corner: cut out of paper, and moved a little every frame."""
    def __init__(self, _photo: str = ""):
        g = Image.new("RGBA", (W, H), (0, 0, 0, 255))
        g.paste(paper(W, H, (106, 58, 46), 501, 22, 0.4), (0, 0))
        r = random.Random(11)
        d = ImageDraw.Draw(g)
        for x in range(34, W, 68):      # wallpaper: printed stripes and a sprig
            d.line((x, 0, x, 560), fill=(122, 72, 56, 255), width=2)
            for y in range(40 + (x // 68 % 2) * 46, 560, 92):
                for a in range(0, 360, 72):
                    d.ellipse((x + 34 + 6 * math.cos(math.radians(a)) - 3, y + 6 * math.sin(math.radians(a)) - 3, x + 34 + 6 * math.cos(math.radians(a)) + 3, y + 6 * math.sin(math.radians(a)) + 3), fill=(134, 84, 64, 255))
        put(g, *piece([(-40, 566), (1320, 560), (1320, 760), (-40, 760)], (84, 54, 38), 503, 3, (8, 0.5, 0, -2)))
        for y in (604, 654):
            ImageDraw.Draw(g).line((0, y, W, y - 3), fill=(66, 42, 30, 255), width=3)
        # the chimney breast, brick by brick
        put(g, *piece(box(330, 210, 950, 590), (112, 62, 50), 507, 2.6, (14, 0.6, 2, 6)))
        for j in range(12):
            for i in range(-1, 11):
                x0 = 336 + i * 60 + (j % 2) * 30
                x1, y0 = x0 + 55, 218 + j * 31
                x0, x1 = max(x0, 336), min(x1, 944)
                if x1 - x0 < 12:
                    continue
                c = r.choice([(156, 76, 58), (146, 68, 52), (166, 86, 64), (138, 66, 54), (150, 80, 66)])
                put(g, *piece(box(x0, y0, x1, y0 + 26), c, 520 + j * 12 + i, 1.3, (2, 0.35, 1, 2)))
        arch = [(452, 590), (452, 400)] + [(640 - 188 * math.cos(a / 12 * math.pi), 400 - 92 * math.sin(a / 12 * math.pi)) for a in range(13)] + [(828, 400), (828, 590)]
        put(g, *piece([(x + (x - 640) * 0.08, y - (12 if y < 500 else 0)) for x, y in arch], (190, 168, 134), 509, 2, (5, 0.5, 1, 3)))
        put(g, *piece(arch, (30, 20, 20), 510, 2, (3, 0.4, 0, 0)))
        put(g, *piece([(300, 586), (980, 584), (996, 628), (286, 630)], (150, 136, 116), 511, 2.6, (8, 0.55, 1, 5)))
        put(g, *piece(box(292, 186, 988, 222), (92, 58, 38), 512, 2.4, (10, 0.6, 1, 7)))
        put(g, *piece(box(312, 222, 968, 240), (74, 46, 32), 513, 2, (5, 0.5, 0, 4)))
        self.arch = Image.new("L", (W, H), 0)
        ImageDraw.Draw(self.arch).polygon(arch, fill=255)
        # on the mantel: a garland, candles, a clock
        for x, h in ((352, 62), (386, 44), (894, 44), (928, 62)):
            put(g, *piece(box(x - 9, 186 - h, x + 9, 188), (236, 222, 190), 560 + x, 1.2, (4, 0.5, 1, 3)))
        put(g, *piece([(640 + 46 * math.cos(a / 20 * 6.283), 136 + 46 * math.sin(a / 20 * 6.283)) for a in range(20)], (120, 78, 46), 565, 1.4))
        put(g, *piece([(640 + 35 * math.cos(a / 18 * 6.283), 136 + 35 * math.sin(a / 18 * 6.283)) for a in range(18)], (240, 228, 198), 566, 1.2, (2, 0.4, 0, 1)))
        for x, y, w_ in ((640 + 12, 136 + 14, 5), (640 - 4, 136 - 27, 3)):      # ten to... it's late, anyway
            ImageDraw.Draw(g).line((640, 136, x, y), fill=(70, 46, 34, 255), width=w_)
        put(g, *piece([(590, 188), (690, 188), (672, 168), (608, 168)], (104, 66, 40), 567, 1.4))
        self.wicks = [(352, 122), (386, 140), (894, 140), (928, 122)]
        for i in range(44):
            x = 300 + i * 16
            y = 206 + 20 * abs(math.sin((x - 300) / 682 * math.pi * 3))
            for k in range(2):
                a = r.uniform(0, 6.28)
                put(g, *piece([(x + math.cos(a) * 15, y + math.sin(a) * 9), (x + math.cos(a + 2.2) * 10, y + math.sin(a + 2.2) * 10), (x + math.cos(a + 4.1) * 13, y + math.sin(a + 4.1) * 9)],
                              r.choice([(46, 88, 60), (60, 104, 70), (38, 76, 56)]), 600 + i * 2 + k, 1.4, (3, 0.45, 0, 2)))
        for i in range(13):
            x = 316 + i * 54
            y = 210 + 20 * abs(math.sin((x - 300) / 682 * math.pi * 3))
            put(g, *piece([(x + 6 * math.cos(a / 9 * 6.283), y + 6 * math.sin(a / 9 * 6.283)) for a in range(9)], (186, 48, 38), 700 + i, 0.8, (2, 0.4, 0, 1)))
        # the rest of the room: a tree, presents, a chair
        self.tree(g)
        for x0, y0, x1, y1, c, b, s in ((60, 560, 160, 650, (166, 44, 38), (236, 214, 160), 721), (150, 590, 262, 668, (60, 96, 88), (206, 70, 50), 722), (1010, 606, 1096, 668, (206, 160, 74), (158, 40, 34), 723)):
            put(g, *piece(box(x0, y0, x1, y1), c, s, 2))
            put(g, *piece(box((x0 + x1) / 2 - 7, y0, (x0 + x1) / 2 + 7, y1), b, s + 10, 1.2, (1, 0.3, 0, 0)))
            m = (x0 + x1) / 2
            for sd in (-1, 1):
                put(g, *piece([(m, y0 + 2), (m + sd * 30, y0 - 22), (m + sd * 36, y0 - 4)], b, s + 20 + sd, 1.4, (2, 0.4, 0, 2)))
        put(g, *piece([(1040, 700), (1020, 560), (1030, 520), (1066, 512), (1076, 430), (1096, 372), (1150, 350), (1230, 352), (1290, 380), (1290, 740), (1040, 740)], (64, 88, 84), 731, 3))
        put(g, *piece([(1060, 700), (1056, 590), (1100, 574), (1290, 570), (1290, 740), (1060, 740)], (80, 106, 98), 732, 3))
        put(g, *piece([(230, 690), (1010, 690), (1060, 760), (180, 760)], (146, 48, 42), 741, 3, (6, 0.5, 0, 2)))
        for i in range(27):
            ImageDraw.Draw(g).line((232 + i * 29.9, 688, 231 + i * 30, 700), fill=(226, 204, 160, 255), width=3)
        self.back = g
        # stockings, each on its own nail
        self.socks = []
        for i, (x, c, cuff) in enumerate(((394, (160, 40, 36), (238, 228, 204)), (500, (52, 92, 72), (222, 178, 96)), (780, (206, 158, 72), (158, 40, 34)), (886, (160, 40, 36), (52, 92, 72)))):
            s = blank(150, 200)
            put(s, *piece([(48, 40), (102, 40), (100, 112), (126, 142), (120, 166), (88, 170), (54, 140)], c, 760 + i, 1.8, (5, 0.55, 2, 5)))
            put(s, *piece([(96, 152), (124, 148), (120, 168), (92, 172)], cuff, 770 + i, 1.2, (1, 0.3, 0, 0)))
            put(s, *piece([(42, 26), (108, 24), (108, 54), (42, 56)], cuff, 780 + i, 1.6, (3, 0.5, 1, 3)))
            self.socks.append((s, x, i / 4))
        # the fire: paper flames, a few of each, changed about eight times a second as you would on a table top
        self.flames = []
        for k in range(7):
            rr = random.Random(800 + k)
            f = blank(W, H)
            for layer, (c, hh, ww, n) in enumerate((((176, 44, 24), 196, 64, 7), ((222, 96, 30), 158, 54, 6), ((244, 164, 52), 112, 42, 5), ((254, 224, 128), 64, 30, 3))):
                for i in range(n):
                    x = 640 + (i - (n - 1) / 2) * (238 / n) * (1 - layer * 0.10) + rr.uniform(-9, 9)
                    h = hh * rr.uniform(0.66, 1.06) * (1 - 0.46 * abs(x - 640) / 150)
                    lean = rr.uniform(-18, 18)
                    put(f, *piece([(x - ww * .5, 566), (x - ww * .46, 566 - h * .34), (x - ww * .18 + lean * .3, 566 - h * .62), (x + lean, 566 - h), (x + ww * .2 + lean * .4, 566 - h * .58), (x + ww * .48, 566 - h * .3), (x + ww * .5, 566)],
                                  c, 840 + k * 30 + layer * 8 + i, 1.8, (4, 0.35, 0, 0)))
            f.putalpha(ImageChops.multiply(f.getchannel("A"), self.arch))
            self.flames.append(f)
        logs = blank(W, H)
        for pts, c, s in (([(530, 560), (752, 538), (756, 566), (534, 588)], (88, 56, 38), 811), ([(540, 540), (742, 566), (738, 590), (536, 566)], (70, 44, 32), 812)):
            put(logs, *piece(pts, c, s, 2.6, (5, 0.5, 0, 3)))
        for x, y in ((757, 552), (533, 553)):
            put(logs, *piece([(x + 15 * math.cos(a / 10 * 6.283), y + 14 * math.sin(a / 10 * 6.283)) for a in range(10)], (196, 152, 100), 815 + int(x), 1.2, (2, 0.4, 0, 1)))
        for x in (548, 738):
            put(logs, *piece(box(x - 6, 520, x + 6, 596), (40, 34, 34), 818 + int(x), 1.2))
        self.logs = logs
        gl = Image.new("L", (W // 4, H // 4), 0)
        ImageDraw.Draw(gl).ellipse((640 // 4 - 92, 500 // 4 - 66, 640 // 4 + 92, 500 // 4 + 78), fill=255)
        self.glow = gl.filter(ImageFilter.GaussianBlur(34)).resize((W, H), Image.BICUBIC)
        cg = Image.new("L", (W, H), 0)
        for x, y in self.wicks:
            ImageDraw.Draw(cg).ellipse((x - 34, y - 42, x + 34, y + 26), fill=255)
        self.candle = cg.filter(ImageFilter.GaussianBlur(22))
        tg = Image.new("L", (W, H), 0)
        self.bulb = []
        for i, (x, y, c) in enumerate(self.bulbs):
            ImageDraw.Draw(tg).ellipse((x - 12, y - 12, x + 12, y + 12), fill=255)
            self.bulb.append((*piece([(x + 7 * math.cos(a / 8 * 6.283), y + 8 * math.sin(a / 8 * 6.283)) for a in range(8)], c, 880 + i, 0.8, (2, 0.3, 0, 1)), i / len(self.bulbs)))
        self.tglow = tg.filter(ImageFilter.GaussianBlur(13))
        self.v = _vignette(0.55)
        self.dim = Image.new("RGB", (W, H), (168, 150, 138))

    def tree(self, g):
        tones = [(40, 82, 60), (50, 96, 68), (34, 72, 56), (58, 104, 74), (42, 86, 64)]
        put(g, *piece(box(140, 560, 170, 640), (80, 54, 38), 705, 1.6))
        for j in range(5):
            w2, y = 158 - 26 * j, 590 - 92 * j
            put(g, *piece([(155 - w2, y), (155 - w2 * .4, y + 8), (155, y - 4), (155 + w2 * .5, y + 10), (155 + w2, y - 2), (158, y - 170)], tones[j], 706 + j, 4, (8, 0.55, 1, 5)))
        star = [(156 + (30 if i % 2 == 0 else 13) * math.sin(math.pi * i / 5), 62 - (30 if i % 2 == 0 else 13) * math.cos(math.pi * i / 5)) for i in range(10)]
        put(g, *piece(star, (232, 184, 84), 715, 1.2))
        r = random.Random(5)
        self.bulbs = []
        for j in range(5):
            w2, y = 128 - 23 * j, 566 - 92 * j
            for i in range(6 - j):
                x = 155 - w2 + (2 * w2) * (i + 0.5) / (6 - j) + r.uniform(-7, 7)
                if x > 12:
                    self.bulbs.append((x, y - 22 * math.cos((x - 155) / max(40, w2) * 1.4) + 10, r.choice([(238, 84, 58), (250, 190, 84), (92, 160, 110), (110, 150, 196), (250, 206, 120)])))

    def frame(self, t: float) -> Image.Image:
        g = self.back.copy()
        for s, x, ph in self.socks:
            a = round(1.8 * _wave(t, 5, ph) * (0.6 + 0.4 * _wave(t, 2, ph)), 3)
            k = s.rotate(a, resample=Image.BICUBIC, center=(75, 26))
            put(g, k, x - 75, 214)
        n = int(t * 8 + 1e-6) % (LEN * 8)
        g = ImageChops.multiply(g.convert("RGB"), self.dim).convert("RGBA")
        flick = 0.84 + 0.16 * math.sin(n * 2.4) * math.sin(n * 1.1 + 1)
        # (the fire's different every eighth of a second, and the same again after a loop: LEN * 8 of them)
        f = self.flames[(n * n * 3 + n * 5) % (LEN * 8) % len(self.flames)]
        g.alpha_composite(f)
        g.alpha_composite(self.logs)
        light = pt(self.glow, lambda v: v * 0.50 * flick)
        warm = ImageChops.screen(g.convert("RGB"), Image.merge("RGB", [pt(light, lambda v, k=k: v * k) for k in (1.0, 0.50, 0.20)]))
        g = warm.convert("RGBA")
        tw = pt(self.tglow, lambda v: v * (0.34 + 0.10 * _wave(t, 6)))
        g.paste((255, 206, 128), (0, 0), tw)
        for im, x, y, ph in self.bulb:
            put(g, im, x, y, 0.74 + 0.26 * _wave(t, 6, ph * 3))
        for i, (x, y) in enumerate(self.wicks):
            h = 17 + 3 * math.sin(n * 1.9 + i * 2)
            ln = 2.4 * math.sin(n * 1.3 + i)
            put(g, *piece([(x - 5, y), (x - 4, y - h * .5), (x + ln, y - h), (x + 5, y - h * .45), (x + 5, y)], (252, 208, 110), 890 + i + n % 5, 0.7, (2, 0.2, 0, 0)))
        g.paste((255, 190, 96), (0, 0), pt(self.candle, lambda v: v * 0.26 * flick))
        return ImageChops.multiply(g.convert("RGB"), Image.merge("RGB", (self.v,) * 3))


SCENES = {"hearth": Hearth, "village": Village, "lights": Lights}




def render(name: str, photo: str, file: str, ffmpeg: str):
    """Draw a scene's loop and save it."""
    s = SCENES[name](photo)
    f = Path(file)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.stem}.part.mp4")
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-vf", "scale=out_color_matrix=bt709:out_range=tv",
           "-c:v", "libx264", "-preset", "medium", "-crf", "24", "-g", str(FPS * 2), "-threads", "2", "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
           "-color_trc", "bt709", "-color_range", "tv", str(tmp)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for i in range(LEN * FPS):
            p.stdin.write(s.frame(i / FPS).tobytes())
        p.stdin.close()
        err = p.stderr.read().decode(errors="replace")
        if p.wait(120) != 0:
            raise RuntimeError(err.strip()[-200:])
        tmp.replace(f)
    except BaseException:
        p.kill()
        p.wait()
        tmp.unlink(missing_ok=True)
        raise


if __name__ == "__main__":      # python -m app.xmasscenes <ffmpeg>, with what to make on stdin
    job = json.loads(sys.stdin.buffer.read().decode())
    if sys.argv[1] == "still":      # just what it looks like
        SCENES[job["name"]](job.get("photo") or "").frame(3.0).resize((480, 270), Image.LANCZOS).save(job["file"], "JPEG", quality=86)
        sys.exit(0)
    render(job["name"], job.get("photo") or "", job["file"], sys.argv[1])
