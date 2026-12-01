"""The Christmas Channel's four ways of saying what's next. Each is one idea, made by hand, and moves the way the thing it's
made of would move:

- Torn:     wrapping paper. A parcel slides in; the paper's torn off it, twice, and there are lights behind.
- Snapshot: a print from the drugstore, tossed on the table, and what's next written on masking tape.
- CutPaper: scissors and construction paper, like an old holiday special, moved a twelfth of a second at a time.
- Photo:    a photograph of lights, and big type. The lights warm up one by one.

A job is {"title", "label", "t", "character", "photo", "picture"}; `frame(t, length)` draws the strip along the bottom of
the picture, `t` seconds in; `tick` says which moments it's drawn at.
"""
from __future__ import annotations

import math
import random
from datetime import datetime

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import images, xmas
from .xmaskit import (Bulbs, G, W, blank, cut, face, framed, ink, into, lights, noise, out, paper, pt, put, ramp, set_title,
                      shadow, ss, stamp, sticker, torn, turned, write_on)


def words(label: str) -> str:
    """The small line: "Up next", "Stay tuned", "Tonight at 8"."""
    said = {"": "Up next", "more after the break": "Stay tuned", "all-new, up next": "All new, up next"}.get((label or "").strip().lower(), label)
    return said[:1].upper() + said[1:]


def days(t: float) -> int | None:
    return xmas.days_until_christmas(t)


def countdown(t: float) -> str:
    d, n = datetime.fromtimestamp(t), days(t)
    if n is None:
        return "Merry Christmas" if (d.month, d.day) == (12, 25) else "Happy holidays"
    return "Christmas is tomorrow" if n == 1 else f"{n} days till Christmas"


def quiet(text: str) -> str:
    """In small letters, except for what's never in small letters."""
    return text.lower().replace("christmas", "Christmas")


def cutout(path: str | None, tall: int, wide: int, broad: int) -> Image.Image | None:
    """A show's character, at most `tall` high (`wide` for one that's wider than it's high) and `broad` across."""
    if not path:
        return None
    try:
        pic = images._trim(Image.open(path).convert("RGBA"))
    except Exception:  # one that can't be read: go without
        return None
    h = wide if pic.width > pic.height * 1.25 else tall
    pic = pic.resize((max(1, round(h * pic.width / pic.height)), h), Image.LANCZOS)
    if pic.width > broad:
        pic = pic.resize((broad, max(1, round(pic.height * broad / pic.width))), Image.LANCZOS)
    return pic


SHUTTER = 0.6 / 30      # how long it's open


class Style:
    name, label = "", ""
    IN, OUT = 2.6, 1.4   # in between these from either end, nothing moves much
    HOLD = 15            # drawn this many times a second then
    MID = 0.5            # how far through it's all in place: the still

    def __init__(self, job: dict):
        self.job = job

    def tick(self, t: float, length: float) -> float:
        return math.floor(t * self.HOLD + 1e-6) / self.HOLD if self.IN < t < length - self.OUT else t

    def frame(self, t: float, length: float) -> Image.Image:
        raise NotImplementedError

    def shutter(self, t: float, length: float) -> int:
        """How many moments go into one frame of the clip: more than one, and what's moving is blurred the way a camera would."""
        return 1

    def shown(self, t: float, length: float) -> Image.Image:
        """A frame of the clip: what went by while the shutter was open."""
        n = self.shutter(t, length)
        if n < 2:
            return self.frame(t, length)
        o = None
        for i in range(n):      # (averaged with the color weighed by how solid it is, or edges would go dark)
            f = self.frame(t + SHUTTER * i / n, length).convert("RGBa")
            f = Image.frombytes("RGBA", f.size, f.tobytes())
            o = f if o is None else Image.blend(o, f, 1 / (i + 1))
        return Image.frombytes("RGBa", o.size, o.tobytes()).convert("RGBA")


# ------------------------------------------------------------------------------------------ wrapping paper

def _below(pts: list) -> Image.Image:
    m = Image.new("L", (W, G), 0)
    ImageDraw.Draw(m).polygon(pts + [(W, G), (0, G)], fill=255)
    return m


class Sheet:
    """A sheet of paper round a parcel, and somebody tearing a piece off it, left to right. It catches, and strains, and
    puckers where it's about to give; then it goes: the crack runs on ahead and opens, and the hand that has the loose
    end yanks it up and away after it, plain side out and bunching up. Three of those, each running into the next, and it's off."""

    PULLS = ((0.0, 0.40, 0.25), (0.31, 0.72, 0.38), (0.62, 1.0, 0.37))  # from, to, how much
    UP = math.radians(-36)   # which way it's pulled
    REACH = 185.0            # how far from the sheet the loose end gets before it's all in the hand

    def __init__(self, face_: Image.Image, back: tuple, top: list, edge: list, seed: int, start: float, took: float):
        self.seed, self.start, self.took = seed, start, took
        self.edge = dict(edge)
        ys = [y for _, y in edge]
        n = 24  # where the tear's got to, without every fiber of it: what's being pulled doesn't jump about
        self.run = [sum(ys[max(0, i - n):i + n + 1]) / len(ys[max(0, i - n):i + n + 1]) for i in range(len(ys))]
        all_, stays = _below(top), _below(edge)
        self.off = ImageChops.subtract(all_, stays)
        rough = ImageChops.add(pt(noise(W, G, seed + 3, 30), lambda v: v * 0.30), pt(noise(W, G, seed + 4, 3.0), lambda v: v * 0.13))
        white = paper(W, G, (241, 232, 213), seed + 2, 34, 0.5)
        whole = face_.copy()
        whole.putalpha(all_.filter(ImageFilter.GaussianBlur(0.7)))
        self.whole = shadow(whole, 14, 0.75, -3, -5, 40)[0].crop((40, 40, W + 40, G + 40))
        # what's left when it's been torn: lifted a little along the tear, with the white of the paper showing
        near = self.off.filter(ImageFilter.GaussianBlur(9))
        lip = ImageChops.multiply(stays, pt(ImageChops.subtract(near, rough), lambda v: (v - 14) * 9))
        kept = face_.copy()
        bend = ImageChops.subtract(self.off.filter(ImageFilter.GaussianBlur(26)), self.off.filter(ImageFilter.GaussianBlur(7)))
        kept.paste((20, 10, 4, 255), (0, 0), pt(bend, lambda v: v * 0.62))
        kept.paste(white, (0, 0), lip)
        kept.paste((150, 128, 98, 255), (0, 0), ImageChops.multiply(lip, pt(self.off.filter(ImageFilter.GaussianBlur(2.2)), lambda v: (70 - v) * 1.6)))
        kept.putalpha(stays.filter(ImageFilter.GaussianBlur(0.7)))
        self.kept = shadow(kept, 14, 0.75, -3, -5, 40)[0].crop((40, 40, W + 40, G + 40))
        # its other side, crumpled a little by the hand that's pulling it, and torn white along its edge
        rear = paper(W, G, back, seed + 40, 26, 0.5)
        cr = self._creased(W, G, seed + 80)
        rear.paste((74, 52, 34), (0, 0), pt(cr, lambda v: max(0, 124 - v) * 1.5))
        rear.paste((255, 250, 238), (0, 0), pt(cr, lambda v: max(0, v - 132) * 1.3))
        fray = ImageChops.multiply(self.off, pt(ImageChops.subtract(stays.filter(ImageFilter.GaussianBlur(5)), pt(rough, lambda v: v * 1.3)), lambda v: (v - 18) * 7))
        rear.paste(white, (0, 0), fray)
        self.rear = rear
        self.piece = whole.copy()   # the part that comes off, with the white of the tear along it
        self.piece.paste(white, (0, 0), ImageChops.multiply(self.off, pt(ImageChops.subtract(stays.filter(ImageFilter.GaussianBlur(3)), rough), lambda v: (v - 22) * 8)))
        self.piece.putalpha(ImageChops.multiply(whole.getchannel("A"), self.off))
        r = random.Random(seed + 9)
        tone = face_.convert("RGB").resize((1, 1), Image.BOX).getpixel((0, 0))
        self.bits = []
        for i in range(8):
            n = r.uniform(4, 11)
            c = (236, 226, 206) if i % 3 == 0 else back if i % 3 == 1 else tone
            self.bits.append(cut([(math.cos(q * 1.05 + r.uniform(-0.3, 0.3)) * n * r.uniform(0.5, 1.2), math.sin(q * 1.05) * n * r.uniform(0.4, 1.0))
                                  for q in range(6)], c, seed + 60 + i, 1.6)[0])
        self.done = start + took

    @staticmethod
    def _creased(w: int, h: int, seed: int) -> Image.Image:
        """Paper that's been in somebody's fist: flat faces, meeting in creases."""
        r, w3, h3 = random.Random(seed), max(8, w // 3), max(8, h // 3)
        m = Image.new("L", (w3, h3), 128)
        for _ in range(26):
            t = r.uniform(0.3, 2.8)
            x, y, nx, ny, far = r.uniform(0, w3), r.uniform(0, h3), math.cos(t), math.sin(t), 4 * (w3 + h3)
            side = Image.new("L", (w3, h3), 0)
            ImageDraw.Draw(side).polygon([(x + ny * far, y - nx * far), (x - ny * far, y + nx * far),
                                          (x - ny * far + nx * far, y + nx * far + ny * far), (x + ny * far + nx * far, y - nx * far + ny * far)], fill=255)
            d = r.uniform(-15, 15)
            m = Image.composite(pt(m, lambda v: v + d), m, side)
        return m.filter(ImageFilter.GaussianBlur(1.1)).resize((w, h), Image.BICUBIC)

    def _pulls(self, t: float):
        k = (t - self.start) / self.took
        return [(min(1.0, max(0.0, (k - a) / (b - a))), share) for a, b, share in self.PULLS]

    def front(self, t: float) -> float:
        """How far along the crack has got. It gives all at once, runs, and catches again."""
        return -60 + (W + 280) * sum(share * (1 - (1 - k ** 1.7) ** 2.3) for k, share in self._pulls(t))

    def strain(self, t: float) -> float:
        """How tight it's pulled: most just before it goes."""
        k = (t - self.start) / self.took
        return max(math.exp(-((k - a + 0.015) / (0.085 if k < a - 0.015 else 0.06)) ** 2) for a, _, _ in self.PULLS)

    def behind(self, t: float) -> float:
        """Where the loose part leaves the sheet: the hand's a moment behind the crack."""
        return self.front(t - 0.065) - 24

    def _tip(self, f: float) -> tuple[float, float]:
        q = min(max(0.0, f / 2), len(self.run) - 1.001)
        i = int(q)
        return f, min(self.run[i] + (self.run[i + 1] - self.run[i]) * (q - i), G + 30.0)

    def _held(self, t: float) -> tuple[float, float]:
        """Where the sheet's being pulled from."""
        x, y = self._tip(self.front(t))
        return max(6.0, x), y

    def _tugged(self, im: Image.Image, at: tuple, way: tuple, k: float) -> Image.Image:
        """The sheet with the tear about to run into it: it gives toward the pull, and puckers."""
        gx, gy = at
        if k < 0.04 or gx > W + 120:
            return im
        nx, ny, x0, y0, x1, y1 = 10, 6, max(0, gx - 150), 60, min(W, gx + 330), G
        if x1 - x0 < 40:
            return im
        mesh, pull, spread = [], 20 * k, 92.0

        def moved(x, y):
            f = math.exp(-((x - gx - 30) ** 2 + (y - gy) ** 2) / (2 * spread * spread)) * ss((G - y) / 90) * ss((x - x0) / 60) * ss((x1 - x) / 60)
            return x - way[0] * pull * f, y - way[1] * pull * f
        for i in range(nx):
            for j in range(ny):
                l, r = round(x0 + (x1 - x0) * i / nx), round(x0 + (x1 - x0) * (i + 1) / nx)
                t, b = round(y0 + (y1 - y0) * j / ny), round(y0 + (y1 - y0) * (j + 1) / ny)
                q = [moved(l, t), moved(l, b), moved(r, b), moved(r, t)]
                mesh.append(((l, t, r, b), [v for p in q for v in p]))
        o = im.transform(im.size, Image.MESH, mesh, Image.BICUBIC)
        full = im.copy()
        full.paste(o.crop((round(x0), y0, round(x1), y1)), (round(x0), y0))
        light, dark = Image.new("L", (W, G), 0), Image.new("L", (W, G), 0)
        r = random.Random(self.seed)
        dl, dd = ImageDraw.Draw(light), ImageDraw.Draw(dark)
        for i in range(5):  # puckers, running on ahead of the tear
            t, n = -0.55 + i * 0.30 + r.uniform(-0.09, 0.09), r.uniform(110, 250)
            w, nx_, ny_ = r.uniform(6, 13), -math.sin(t), math.cos(t)
            tip = (gx + math.cos(t) * n, gy + math.sin(t) * n)
            mid = (gx + math.cos(t) * n * 0.42, gy + math.sin(t) * n * 0.42)
            dl.polygon([(gx, gy), (mid[0] - nx_ * w, mid[1] - ny_ * w), tip, mid], fill=r.randrange(120, 235))
            dd.polygon([(gx, gy), (mid[0] + nx_ * w, mid[1] + ny_ * w), tip, mid], fill=r.randrange(120, 235))
        a = full.getchannel("A")
        for m, c, amt in ((dark, (40, 20, 8, 255), 0.42), (light, (255, 246, 226, 255), 0.34)):
            full.paste(c, (0, 0), ImageChops.multiply(pt(m.filter(ImageFilter.GaussianBlur(4.6)), lambda v: v * amt * k), a))
        full.putalpha(a)
        return full

    def draw(self, g: Image.Image, t: float):
        """The sheet, as far as it's been torn."""
        if t <= self.start:
            put(g, self._tugged(self.whole, self._held(t), (0.86, -0.5), 0.8 * self.strain(t)), 0, 0)  # taken hold of
            return
        if t >= self.done:
            q = t - self.done
            put(g, self.kept, 0, 2.5 * math.exp(-6 * q) * math.sin(9 * q) ** 2 if q < 0.6 else 0)
            return
        c, f, pull = self.front(t), self.behind(t), self.strain(t)
        speed = min(1.0, (self.front(t + 0.02) - self.front(t - 0.02)) / 0.04 / 1600)
        gone = Image.linear_gradient("L").rotate(90, expand=True).transform((W, G), Image.AFFINE, (-4, 0, 4 * c, 0, 0, 128), fillcolor=0)
        if c > 64:  # (past the end of the gradient: all of it)
            gone.paste(255, (0, 0, min(W, round(c - 63)), G))
        side = self._side(f)
        sheet = Image.composite(self.kept, self.whole, gone)
        self._gap(sheet, f, c, side, pull)
        sheet = self._tugged(sheet, self._held(t), (0.86, -0.5), 0.2 * speed + 0.8 * pull)
        put(g, sheet, 0, 0)
        loose = ImageChops.multiply(self.off, side)
        if loose.getbbox():
            self._yanked(g, loose, f, t, pull)

    def _gap(self, g: Image.Image, f: float, c: float, side: Image.Image, pull: float):
        """Between the hand and the end of the crack: torn, and lifting, but not turned over yet."""
        x0, x1 = max(0, round(f) - 150), min(W, round(c) + 40)
        if x1 - x0 < 48:
            return
        im = self.piece.copy()
        ahead = Image.new("L", (W, G), 0)
        ImageDraw.Draw(ahead).rectangle((x0, 0, x1, G), fill=255)
        im.putalpha(ImageChops.multiply(im.getchannel("A"), ImageChops.multiply(ahead, ImageChops.invert(side))))

        def up(x):
            return (13 + 9 * pull) * min(1.0, max(0.0, (c - x) / max(60.0, c - f))) ** 1.3
        n, mesh = 16, []
        for i in range(n):
            l, r = round(x0 + (x1 - x0) * i / n), round(x0 + (x1 - x0) * (i + 1) / n)
            if r > l:
                mesh.append(((l, 0, r, G), (l, up(l), l, G + up(l), r, G + up(r), r, up(r))))
        im = im.transform((W, G), Image.MESH, mesh, Image.BICUBIC)
        # what's under it is in its shadow; less and less, to nothing where it's still whole
        dark = im.getchannel("A").transform((W, G), Image.AFFINE, (1, 0, 0, 0, 1, -9)).filter(ImageFilter.GaussianBlur(6))
        fade = Image.linear_gradient("L").rotate(90, expand=True).transform((W, G), Image.AFFINE, (-1.6, 0, 1.6 * c, 0, 0, 128), fillcolor=0)
        if c > 160:
            fade.paste(255, (0, 0, min(W, round(c - 159)), G))
        shade = Image.new("RGBA", (W, G), (20, 8, 4, 0))
        shade.putalpha(pt(ImageChops.multiply(dark, fade), lambda v: v * 0.62))
        g.alpha_composite(shade)
        g.alpha_composite(im)

    def _yanked(self, g: Image.Image, loose: Image.Image, f: float, t: float, pull: float):
        """What's come off so far: up and away from the fold, the plain side out, and the further the more bunched up."""
        way = self.UP * (1 + 0.10 * pull) + 0.03 * math.sin(t * 5 + self.seed)
        ux, uy, k = math.cos(way), math.sin(way), math.tan(self._lean(f))
        px, py = self._hinge(f)
        reach, across = self.REACH, ux + uy * k

        def source(x, y):
            c = (x - px + (y - py) * k) / across
            q = min(c, reach - 0.5)
            far = -reach * math.log(1 - q / reach) if q > 0 else q
            row = y - uy * c + 6 * math.sin(c / 34 - t * 7) * max(0.0, c / reach)
            return px - (row - py) * k - far, row
        x0, x1 = max(0, math.floor((px - 160) / 12) * 12), min(W, math.ceil((px + reach + 130) / 12) * 12)
        if x1 - x0 < 12:
            return
        mesh = []
        for l in range(x0, x1, 12):
            for a in range(0, G, 40):
                r, b = min(x1, l + 12), min(G, a + 40)
                mesh.append(((l - x0, a, r - x0, b), [v for p in ((l, a), (l, b), (r, b), (r, a)) for v in source(*p)]))
        size = (x1 - x0, G)
        flap = self.rear.transform(size, Image.MESH, mesh, Image.BILINEAR).convert("RGBA")
        a = loose.transform(size, Image.MESH, mesh, Image.BILINEAR)
        # how far from the fold, as a picture: 0 to 255 is 0 to REACH
        m = 255 / reach / across
        dist = Image.linear_gradient("L").rotate(90, expand=True)
        far = dist.transform(size, Image.AFFINE, (m, m * k, m * (x0 - px - py * k), 0, 0, 128), Image.BILINEAR, fillcolor=0)
        on = lambda v: v / 255 * reach  # noqa: E731
        run = lambda v: -math.log(max(0.004, 1 - v / 255))  # noqa: E731  (how much paper that is)
        creases = pt(far, lambda v: 255 * max(0.0, math.sin(run(v) * 6.2 + 0.8 + self.seed)) ** 2 * 0.34 * min(1, run(v)))
        ridges = pt(far, lambda v: 255 * max(0.0, math.sin(run(v) * 6.2 + 2.5 + self.seed)) ** 3 * 0.42 * min(1, run(v)))
        fold = pt(far, lambda v: 255 * 0.46 * math.exp(-(on(v) / 5.5) ** 2))
        shine = pt(far, lambda v: 255 * 0.22 * math.exp(-((on(v) - 15) / 9) ** 2))
        for mask, colour in ((creases, (66, 44, 26, 255)), (ridges, (255, 250, 238, 255)), (shine, (255, 251, 240, 255)), (fold, (58, 38, 22, 255))):
            flap.paste(colour, (0, 0), mask)
        flap.putalpha(a)
        sh, p = shadow(flap, 11, 0.6, 5, 14, 40)
        put(g, sh, x0 - p, -p)

    def _lean(self, f: float) -> float:
        return self.UP / 2        # a fold's halfway between where the paper was and where it's going

    def _hinge(self, f: float) -> tuple[float, float]:
        return self._tip(f)

    def _side(self, f: float) -> Image.Image:
        """Everything that's been lifted off the sheet."""
        k = math.tan(self._lean(f))
        x, y = self._hinge(f)
        m = Image.new("L", (W, G), 0)
        ImageDraw.Draw(m).polygon([(-600, -10), (x + (y + 10) * k, -10), (x - (G + 10 - y) * k, G + 10), (-600, G + 10)], fill=255)
        return m.filter(ImageFilter.GaussianBlur(0.8))

    def scraps(self, g: Image.Image, t: float):
        """Little bits, along where it tore."""
        r = random.Random(self.seed * 13)
        for i in range(18):
            when = self.start + self.took * (0.10 + 0.84 * (i + r.random()) / 18)
            side, up_, across, spin = r.uniform(-16, 16), r.uniform(-150, -20), r.uniform(20, 170), r.uniform(-420, 420)
            q = t - when
            if not 0 < q < 1.2:
                continue
            x0, y0 = self._tip(self.front(when))
            y = min(y0, G - 30) + side + up_ * q + 520 * q * q
            if y < G + 20:
                im = self.bits[i % len(self.bits)]
                sq = max(0.25, abs(math.cos(7 * q + i)))
                im = turned(im.resize((max(2, round(im.width * sq)), im.height), Image.BILINEAR), spin * q)
                put(g, im, x0 + across * q - im.width / 2, y - im.height / 2)


class Torn(Style):
    name, label = "torn", "Wrapping paper"
    IN, OUT = 5.2, 1.3
    MID = 0.66

    @staticmethod
    def _kraft(x: float) -> float:
        return 182 + 18 * math.sin(x / 210) + 280 * ss((x - 600) / 400)

    @staticmethod
    def _red(x: float) -> float:
        return 164 + 14 * math.sin(x / 170 + 2) + 120 * ss((x - 590) / 420) + 150 * ss((x - 960) / 240)

    @staticmethod
    def _top(x: float) -> float:
        return 138 + 7 * math.sin(x / 260 + 1)

    def __init__(self, job: dict):
        super().__init__(job)
        xs = list(range(0, W + 1, 2))
        # what's inside
        j = torn(W + 20, 21, 15)
        self.inside_at = 118
        self.inside = Bulbs(lights(job.get("photo") or "", W, G - self.inside_at))
        self.inside_mask = _below([(x, 150 + j[x] + 10 * math.sin(x / 300)) for x in xs]).filter(ImageFilter.GaussianBlur(0.8))
        back = Image.new("RGBA", (W, G), (0, 0, 0, 0))
        back.putalpha(self.inside_mask)
        self.back_shadow = shadow(back, 13, 0.6, 0, -2, 30)[0].crop((30, 30, W + 30, G + 30))
        # the sheets; the top of the parcel's cut, not torn, but nobody's hand is that steady
        wob = torn(W + 20, 77, 4)
        top = [(x, self._top(x) + wob[x]) for x in xs]
        red = paper(W, G, (158, 38, 26), 33, 22, 0.25).convert("RGBA")
        r = random.Random(12)
        for row in range(7):  # a printed pattern: little stars, a bit out of line
            for col in range(16):
                x, y = col * 86 + (row % 2) * 43 + r.uniform(-4, 4), 128 + row * 46 + r.uniform(-4, 4)
                st = blank(26, 26)
                ImageDraw.Draw(st).polygon(images._star(13, 13, 10.5, 5, 0.46, r.uniform(0, 72)), fill=(226, 190, 128, 225))
                put(red, st.filter(ImageFilter.GaussianBlur(0.7)), x, y)
        kraft = paper(W, G, (208, 180, 134), 47, 22, 0.3).convert("RGBA")
        for x in (1012, 396):  # it was folded once
            fold = Image.new("L", (W, G), 0)
            ImageDraw.Draw(fold).line((x, 90, x + 8, G), fill=255, width=3)
            kraft.paste((250, 228, 188, 255), (0, 0), pt(fold.filter(ImageFilter.GaussianBlur(1.6)), lambda v: v * 0.30))
            kraft.paste((110, 82, 48, 255), (4, 0), pt(fold.filter(ImageFilter.GaussianBlur(3)), lambda v: v * 0.34))
        self._print(kraft)

        def edge(line, seed, start):  # the tear starts at the top edge a little way along
            a = torn(W + 20, seed, 12)
            return [(x, self._top(x) + max(22.0 + a[x] * 0.5, line(x) + a[x] - self._top(x)) * ss((x - start) / 260)) for x in xs]
        self.kraft = Sheet(kraft, (226, 210, 178), top, edge(self._kraft, 47, -40), 47, 0.95, 1.55)
        self.red = Sheet(red, (236, 224, 204), top, edge(self._red, 33, 30), 33, 2.48, 1.36)
        self.open = self.red.start + 0.45  # the lights start coming on while the last of it's still being pulled off
        # what's pencilled on it when the paper's off
        self.note = turned(ink(self._note(), 43, (58, 48, 44), "pen", rough=0.5, seed=3), 1.5)
        who = cutout(job.get("character"), 262, 200, 250)
        self.who = shadow(sticker(who, 7), 9, 0.6, 2, 4, 30)[0] if who else None
        # the paper slopes down to the right, so a wide picture's further over and higher, or half of it's behind it
        self.who_at = (988, G - 52) if not who or who.width < 200 else (1280 - 24 - who.width / 2, G - 52 - max(0, 205 - who.height) * 0.6)

    def _note(self) -> str:
        n = days(self.job["t"])
        return (f"{n} days to go!" if n and n > 1 else "just one more day!" if n == 1 else
                "Merry Christmas!" if datetime.fromtimestamp(self.job["t"]).day == 25 else "Happy holidays!")

    def _print(self, sheet: Image.Image):
        """The words, printed on the kraft paper, a degree off straight."""
        layer = blank()
        lines, size = set_title(self.job["title"], "clarendon", 520, 80, 56)
        green, step = (36, 54, 32), size * 1.0
        y = 238 + max(0, (144 - 40 - step * len(lines)) / 2)
        small = ink(words(self.job["label"]), 27, (166, 42, 28), weight=700, rough=0.7, seed=9)
        put(layer, small, 86, y)
        self.small_w, self.small_y, self.right = small.width, y, 84.0
        for i, text in enumerate(lines):
            im = ink(text, size, green, rough=0.75, seed=10 + i)
            up = face("clarendon", size).getbbox("H")[1]
            asc = face("clarendon", size).getbbox(text)[1]
            put(layer, im, 84 + i * 4, y + 42 + step * i + (asc - up))
            self.right = max(self.right, 84 + im.width)
        put(sheet, layer.rotate(1.1, resample=Image.BICUBIC, center=(84, 300)), 0, 0)

    def frame(self, t: float, length: float) -> Image.Image:
        s = blank()
        end, b = length - 1.15, self.open
        if t > 1.2:
            pic = self.inside.at(t, b, end - 0.35, 1.5).convert("RGBA")
            full = blank()
            full.paste(pic, (0, self.inside_at))
            full.putalpha(self.inside_mask)
            put(s, self.back_shadow, 0, 0)
            put(s, full, 0, 0)
            if self.who and t > self.red.done:  # peeking out from behind the paper
                q = t - self.red.done - 0.30
                k = ss(q / 0.42) - 0.05 * math.exp(-4 * max(0, q - 0.42)) * math.sin(14 * max(0, q - 0.42))
                im = turned(self.who, 5 * (1 - k) - 3)
                put(s, im, self.who_at[0] - im.width / 2, self.who_at[1] - (im.height - 70) * k - (1 - k) * (self.who_at[1] - (G - 52)))
        if t > 0.8:
            self.red.draw(s, t)
        self.kraft.draw(s, t)
        n = write_on(self.note, (t - self.red.done - 0.45) / 0.85)
        if n is not None:
            put(s, n, 118 + self.small_w, self.small_y - 15)
        self.red.scraps(s, t)
        self.kraft.scraps(s, t)
        # in: slid up onto the screen; out: the whole thing pulled down and away
        up, away = out(t / 0.5, 3), into((t - end) / 0.55, 2.2)
        dy = (G + 20) * (1 - up) * (1 if t > 0 else 2) + 420 * away
        if away:
            s = s.rotate(-2.2 * away, resample=Image.BICUBIC, center=(200, G))
        if round(dy) == 0:
            return s
        g = blank()
        put(g, s, 0, dy)
        return g


# --------------------------------------------------------------------------------- a snapshot and masking tape

class Snapshot(Style):
    name, label = "snapshot", "Snapshot and tape"
    IN, OUT = 2.9, 1.2
    MID = 0.72

    def __init__(self, job: dict):
        super().__init__(job)
        r = random.Random(sum(map(ord, job["title"])))
        self.rest = r.choice([4.6, -3.4, 3.2])
        self.print = self._print()
        lines, size = set_title(job["title"], "marker", 640, 104, 82, 30)
        self.tape = [self._strip(words(job["label"]).lower(), 38, 71, r.uniform(1.2, 2.6))]
        for i, text in enumerate(lines):
            self.tape.append(self._strip(text, size, 72 + i, (-1.7, 0.8)[i % 2] + r.uniform(-0.4, 0.4)))
        step = round(size * 1.16)
        y0 = (178 if len(lines) > 1 else 226) + (0 if size > 60 else 16)
        self.tape_at = [(474, y0 - 48), (456, y0), (516 + r.randrange(26), y0 + step)][:1 + len(lines)]
        n = days(job["t"])
        self.last = self._strip(countdown(job["t"]) if n is None or n == 1 else f"{n} days to go", 36, 78, -2.2, (196, 72, 52), (250, 238, 214))
        self.dark = Image.new("L", (W, G), 0)
        ImageDraw.Draw(self.dark).rectangle((-80, 250, W + 80, G + 90), fill=205)
        self.dark = self.dark.filter(ImageFilter.GaussianBlur(74))
        self.spots = [Image.merge("RGB", [pt(m, lambda v, k=k: v * k / 255 * 0.34) for k in c]) for m, c in (
            (self._spot(360, 1), (255, 120, 40)), (self._spot(300, 2), (70, 150, 90)), (self._spot(320, 3), (220, 50, 40)))]

    @staticmethod
    def _spot(n: int, seed: int) -> Image.Image:
        m = Image.new("L", (n, n), 0)
        ImageDraw.Draw(m).ellipse((n * 0.24, n * 0.24, n * 0.76, n * 0.76), fill=255)
        return m.filter(ImageFilter.GaussianBlur(n * 0.11))

    def _print(self) -> Image.Image:
        w, h = 372, 268
        pic, d = None, datetime.fromtimestamp(self.job["t"])
        if self.job.get("picture"):
            try:
                src = Image.open(self.job["picture"]).convert("RGB")
                k = max(w / src.width, h / src.height)
                src = src.resize((math.ceil(src.width * k), math.ceil(src.height * k)), Image.LANCZOS)
                x, y = (src.width - w) // 2, round((src.height - h) * 0.28)
                pic = src.crop((x, y, x + w, y + h))
            except Exception:
                pic = None
        if pic is None:
            pic = lights(self.job.get("photo") or "", w, h)
            who = cutout(self.job.get("character"), 250, 180, 330)
            if who:
                base = pic.filter(ImageFilter.GaussianBlur(5)).convert("RGBA")
                put(base, shadow(who, 8, 0.6, 2, 4)[0], w / 2 - who.width / 2 - 30, h - who.height - 20)
                pic = base.convert("RGB")
        # one-hour developing: warm, the blacks gone milky, the flash not reaching the corners
        pic = Image.merge("RGB", [pt(c, lambda v, a=a, b=b: a + v * b) for c, (a, b) in zip(pic.split(), ((30, 0.90), (20, 0.86), (22, 0.75)))])
        pic = pic.filter(ImageFilter.GaussianBlur(0.8))
        v = Image.new("L", (w, h), 255)
        ImageDraw.Draw(v).ellipse((-40, -50, w + 40, h + 50), fill=0)
        pic.paste((22, 11, 7), (0, 0), pt(v.filter(ImageFilter.GaussianBlur(50)), lambda x: x * 0.7))
        g = pt(noise(w, h, 8, 1.5), lambda x: 106 + x * 44 / 255)
        pic = ImageChops.overlay(pic, Image.merge("RGB", (g, g, g))).convert("RGBA")
        st = stamp(f"{d.month} {d.day} '{d.year % 100:02d}", 18)
        put(pic, st, w - st.width - 2, h - 42)
        pr = paper(w + 36, h + 36, (241, 234, 217), 61, 18, 0.15).convert("RGBA")
        pr.paste(pic, (18, 18))
        shine = Image.new("RGBA", pr.size, (255, 250, 235, 0))
        m = Image.new("L", pr.size, 0)
        ImageDraw.Draw(m).polygon([(0, 46), (160, 0), (270, 0), (0, 160)], fill=44)
        shine.putalpha(m.filter(ImageFilter.GaussianBlur(22)))
        pr.alpha_composite(shine)
        big = blank(pr.width + 8, pr.height + 8)
        put(big, pr, 4, 4)
        return big

    @staticmethod
    def _strip(text: str, size: float, seed: int, angle: float, colour=(224, 206, 162), pen=(34, 28, 32)) -> dict:
        """A strip of masking tape with something written on it: the tape, and the writing (it goes on afterwards)."""
        said = ink(text, size, pen, "marker", rough=0.5, seed=seed)
        w, h = said.width + 66, round(size * 1.30)
        im = paper(w, h, colour, seed, 22, 0.25).convert("RGBA")
        r = random.Random(seed)
        for _ in range(5):  # it's crepe paper
            x = r.uniform(0, w)
            ImageDraw.Draw(im).line((x, 0, x + r.uniform(-9, 9), h), fill=tuple(c - 16 for c in colour) + (255,), width=1)
        a = Image.new("L", (w * 2, h * 2), 0)
        lft = [(r.uniform(0, 8) + (7 if i % 2 else 0), h * 2 * i / 12) for i in range(13)]
        rgt = [(w * 2 - r.uniform(0, 8) - (7 if i % 2 else 0), h * 2 * i / 12) for i in range(13)]
        ImageDraw.Draw(a).polygon(lft + rgt[::-1], fill=240)
        im.putalpha(a.resize((w, h), Image.LANCZOS))
        line = blank(w, h)
        put(line, said, 31, (h - said.height) / 2 + (size * 0.05 if any(c in text for c in "gjpqy") else 0))
        return {"im": im, "said": line, "angle": angle}

    def _tape(self, g: Image.Image, s: dict, at: tuple, t: float, wrote: float, kx: float = 0, ky: float = 0):
        if t <= 0:
            return
        k = 1 + 0.22 * (1 - out(t / 0.10, 2))          # slapped on
        im = s["im"].copy()
        n = write_on(s["said"], (t - 0.16) / wrote)
        if n is not None:
            im.alpha_composite(n)
        im = turned(im, s["angle"] + 2.5 * (1 - out(t / 0.14, 2)), k * 1.0)
        sh, p = shadow(im, 4 + 10 * (k - 1) * 4, 0.5, 1, 3 + round(16 * (k - 1) * 4), 22)
        w, h = s["im"].width, s["im"].height
        put(g, sh, at[0] + w / 2 - im.width / 2 - p + kx, at[1] + h / 2 - im.height / 2 - p + ky, min(1.0, t / 0.05))

    def tick(self, t: float, length: float) -> float:
        late = length * 0.60
        if late - 0.1 < t < late + 1.0:
            return t
        return super().tick(t, length)

    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        end = length - 0.85
        here = ss(t / 0.35) * (1 - ss((t - end - 0.2) / 0.5))
        shade = Image.new("RGBA", (W, G), (22, 14, 9, 0))
        shade.putalpha(pt(self.dark, lambda v: v * here))
        g.alpha_composite(shade)
        swept = into((t - end) / 0.5, 2.2)
        # tossed in: it comes spinning, lands, and slides a little to a stop
        f, land = (t - 0.18) / 0.46, 0.64
        times = [land + 0.42 + 0.50 * i for i in range(len(self.tape))]
        knock = sum(math.exp(-16 * (t - x)) * 3 for x in times if t >= x)
        if f > 0:
            k = min(1.0, f)
            e = 1 - (1 - k) ** 2.2
            slide = out((t - land) / 0.5, 3) if t > land else 0
            x = -420 + (246 - 34 + 420) * e + 34 * slide - 1500 * swept
            y = 520 + (218 - 520) * e - 70 * math.sin(math.pi * k) * (1 - k) + 60 * swept
            ang = -64 + (64 + self.rest + 5.5) * e - 5.5 * slide + 1.0 * math.exp(-9 * max(0, t - land)) * math.sin(34 * max(0, t - land)) + 16 * swept
            lift = (1 - k) * 1.0 + 0.4 * math.sin(math.pi * k)
            im = turned(self.print, ang, 1 + 0.16 * (1 - e))
            sh, p = shadow(im, 11 + 20 * lift, 0.72 - 0.3 * min(1, lift), 4 + round(16 * lift), 9 + round(46 * lift), 60)
            put(g, sh, x - im.width / 2 - p + knock * 0.4, y - im.height / 2 - p + knock * 0.3)
        wrote = [0.26] + [0.46] * 2
        for s, at, when, w in zip(self.tape, self.tape_at, times, wrote):
            self._tape(g, s, (at[0] - 1700 * swept, at[1] + 40 * swept), t - when, w)
        late = length * 0.60
        if t > late:
            s = self.last
            low = self.tape_at[-1]
            x, y = low[0] + self.tape[-1]["im"].width - 24, min(G - 64, low[1] + self.tape[-1]["im"].height - 40)
            if x + s["im"].width > 1034:  # (the channel's mark is there) above the first line instead
                x, y = self.tape_at[1][0] + self.tape[1]["im"].width - s["im"].width * 0.8, self.tape_at[1][1] - s["im"].height + 10
            self._tape(g, s, (x - 1900 * swept, y + 40 * swept), t - late, 0.4)
        # somewhere off the screen a tree is lit, and its light wanders over everything on the table
        if here > 0.02:
            a = g.getchannel("A")
            rgb, glow = Image.merge("RGB", g.split()[:3]), Image.new("RGB", (W, G))
            for i, sp in enumerate(self.spots):
                x = 130 + 330 * i + 90 * math.sin(t * 0.50 + i * 2.1)
                y = 120 + 60 * math.sin(t * 0.37 + i * 1.3)
                k = here * (0.55 + 0.45 * math.sin(t * 1.1 + i * 2.0))
                glow.paste(ImageChops.screen(glow.crop((round(x), round(y) - 100, round(x) + sp.width, round(y) - 100 + sp.height)),
                                             pt(sp, lambda v, k=k: v * k)), (round(x), round(y) - 100))
            rgb = ImageChops.screen(rgb, glow)
            rgb.putalpha(a)
            g = rgb
        return g


# ------------------------------------------------------------------------------------------------ cut paper

class CutPaper(Style):
    name, label = "cutpaper", "Cut paper"
    FPS = 12
    MID = 0.5
    BLUE, HILL, CREAM, MUSTARD = (30, 64, 68), (56, 88, 60), (240, 229, 204), (226, 170, 64)
    TREES = [(196, 60, 38), (222, 160, 52), (98, 124, 58), (46, 110, 110), (228, 214, 180)]

    def tick(self, t: float, length: float) -> float:
        return math.floor(t * self.FPS + 1e-6) / self.FPS

    def __init__(self, job: dict):
        super().__init__(job)
        r = random.Random(sum(map(ord, job["title"])) + 9)

        def piece(pts, colour, seed, wobble=2.4, sh=(7, 0.6, 2, 5)):
            im, x, y = cut(pts, colour, seed, wobble)
            im, p = shadow(im, *sh, 20)
            return {"im": im, "x": x - p, "y": y - p, "seed": seed}
        self.sky = piece([(-60, 206), (190, 176), (420, 190), (640, 160), (900, 184), (1120, 154), (1340, 176), (1340, 520), (-60, 520)], self.BLUE, 201, 5)
        self.hill = piece([(700, 292), (960, 248), (1130, 272), (1340, 242), (1340, 520), (560, 520)], self.HILL, 202, 4)
        self.bank = piece([(-60, 384), (240, 370), (560, 386), (840, 346), (1100, 372), (1340, 348), (1340, 520), (-60, 520)], self.CREAM, 203, 4)
        # trees: no two alike, and not the same ones for every show
        self.trees = []
        spots = [(752, 356, 122), (838, 354, 208), (942, 372, 256), (1058, 356, 196), (1160, 378, 288), (1244, 370, 180)]
        order = [0, 2, 3, 1, 2, 0, 4, 3]
        shift = r.randrange(8)
        who = cutout(job.get("character"), 250, 272, 390)
        if who:  # somebody's standing in among them
            spots = [spots[0], spots[1], spots[4], spots[5]] if who.width <= 300 else [spots[0], spots[5]]  # or a whole scene of them
        for i, (x, base, h) in enumerate(spots):
            h *= r.uniform(0.92, 1.08)
            lean, colour = r.uniform(-9, 9), self.TREES[order[(i + shift) % 8]]
            canvas = blank(320, 400)
            bx, by = 160, 372
            t, tx, ty = cut([(bx - 8, by - 6), (bx + 8, by - 10), (bx + 9, by + 26), (bx - 9, by + 26)], (86, 56, 36), 300 + i + shift, 1.4)
            put(canvas, t, tx, ty)
            k = 3 if h > 170 else 2
            for j in range(k):
                w2, y = h * (0.30 - 0.065 * j), by - h * 0.27 * j
                t, tx, ty = cut([(bx - w2 + lean * j * 0.3, y), (bx + w2 * r.uniform(0.9, 1.1) + lean * j * 0.3, y - r.uniform(-8, 8)),
                                 (bx + lean * (j + 1) * 0.5, y - h * (0.56 if j == k - 1 else 0.42))], colour, 320 + i * 5 + j + shift, 2.6)
                sh, p = shadow(t, 5, 0.5, 1, 4, 16)
                put(canvas, sh, tx - p, ty - p)
            self.trees.append({"im": canvas, "x": x, "base": base, "foot": by, "seed": 500 + i})
        self.who = None
        if who:
            im, p = shadow(sticker(who, 8, self.CREAM), 7, 0.55, 2, 5, 24)
            self.who = {"im": im, "x": 1000 if who.width <= 300 else 1052, "base": 386, "foot": im.height - p, "seed": 560}
        # the star that counts the days, on its thread: beside whoever's there, not over them
        self.star_x = 1012 if not who else min(868, round(self.who["x"] - who.width / 2 - 62))
        n = days(job["t"])
        self.n = n
        pts = [(90 + (66 if i % 2 == 0 else 35) * math.sin(math.pi * i / 7 + 0.1), 90 - (66 if i % 2 == 0 else 35) * math.cos(math.pi * i / 7 + 0.1)) for i in range(14)]
        st, x, y = cut(pts, self.MUSTARD, 410, 2.2)
        self.star = blank(180, 180)
        put(self.star, st, x, y)
        if n:
            num = turned(ink(str(n), 44, (146, 36, 24), rough=0.6), 4)
            put(self.star, num, 90 - num.width / 2, 90 - num.height / 2)
        self.star = shadow(self.star, 5, 0.5, 1, 5, 12)[0]
        # the letters
        lines, size = set_title(job["title"], "clarendon", 566, 92, 66, 26)
        self.letters, idx = [], 0
        f = face("clarendon", size * 3)
        cap = f.getbbox("H")
        step = size * 1.08
        y0 = (262 if len(lines) == 1 else 218) + (0 if size > 50 else 10)
        for li, text in enumerate(lines):
            x = 82 + li * 24
            for ch in text:
                if ch == " ":
                    x += size * 0.27
                    continue
                q = random.Random(idx * 31 + 5)
                bb = f.getbbox(ch)
                m = Image.new("L", (max(1, bb[2]) + 60, round(size * 4.5)), 0)
                ImageDraw.Draw(m).text((30, 30), ch, font=f, fill=255)
                # scissors round the corners off and can't quite do serifs
                m = pt(m.filter(ImageFilter.GaussianBlur(size * 0.082)), lambda v: (v - 108) * 9)
                w, h = m.size
                m = m.transform(m.size, Image.QUAD, (q.uniform(-4, 4), q.uniform(-4, 4), q.uniform(-4, 4), h + q.uniform(-5, 5), w + q.uniform(-4, 4),
                                                     h + q.uniform(-5, 5), w + q.uniform(-4, 4), q.uniform(-4, 4)), Image.BICUBIC)
                m = m.resize((max(1, w // 3), max(1, h // 3)), Image.LANCZOS)
                t = paper(m.width, m.height, self.CREAM, 700 + idx, 22, 0.35).convert("RGBA")
                t.putalpha(m)
                t, p = shadow(t, 2.6, 0.6, 1, 3, 12)
                self.letters.append({"im": t, "x": x - 10 - p, "y": y0 + step * li - 10 - cap[1] / 3 - p + q.uniform(-3, 3), "turn": q.uniform(-3.4, 3.4),
                                     "seed": 600 + idx})
                x += face("clarendon", size).getlength(ch) + size * 0.015
                idx += 1
        self.small = [turned(ink(x, 31, self.MUSTARD, weight=700, rough=0.5), 1.4) for x in (quiet(words(job["label"])), quiet(countdown(job["t"])))]
        self.small_at = (90, y0 - 48)
        self.clear = max(q["x"] + q["im"].width for q in self.letters) if self.letters else 0  # no snow across the words
        self.flakes = []
        for i in range(54):
            s = r.uniform(4, 8.5)
            im, _, _ = cut([(8 + math.cos(a * 1.26 + i) * s, 8 + math.sin(a * 1.26 + i) * s) for a in range(5)], (238, 226, 198), 400 + i, 1.2)
            self.flakes.append((im, r.uniform(0, W), r.uniform(0, 400), r.uniform(34, 66), r.uniform(0, 6), r.uniform(-60, 60)))

    @staticmethod
    def _boil(seed: int, t: float) -> tuple[float, float, float]:
        """Nothing under a camera stays quite where it was put: it's nudged every time somebody reaches in."""
        r = random.Random(seed * 977 + int(t * 4))
        return r.uniform(-0.8, 0.8), r.uniform(-0.7, 0.7), r.uniform(-0.5, 0.5)

    def _stand(self, g: Image.Image, p: dict, k: float, t: float, hop: float = 0.0):
        """A piece standing up from its foot, the way a pop-up book does it: `k` 0 lying down, 1 up."""
        if k <= 0.02:
            return
        x, y, a = self._boil(p["seed"], t)
        im = p["im"]
        foot = p["foot"]
        top = im.crop((0, 0, im.width, min(im.height, foot)))
        h = max(1, round(top.height * k))
        im = top.resize((top.width, h), Image.BICUBIC)
        if abs(a) > 0.1:
            im = im.rotate(a + (1 - min(k, 1)) * 3, resample=Image.BICUBIC, center=(im.width / 2, h))
        put(g, im, p["x"] - im.width / 2 + x, p["base"] - h + y - hop)

    def _lay(self, g: Image.Image, p: dict, dx: float, dy: float, t: float):
        x, y, _ = self._boil(p["seed"], t)
        put(g, p["im"], p["x"] + dx + x, p["y"] + dy + y)

    @staticmethod
    def _pop(x: float) -> float:
        """Up, too far, and back, in the five or six drawings there's time for."""
        steps = [0.0, 0.34, 0.80, 1.12, 1.04, 0.97, 1.0]
        i = int(max(0.0, x) * CutPaper.FPS + 1e-6)
        return steps[min(i, len(steps) - 1)] if x > 0 else 0.0

    def frame(self, t: float, length: float) -> Image.Image:
        g = blank()
        end = length - 1.25
        down = lambda a: 1 - ss((t - end - a) / 0.30)  # noqa: E731
        away = round(380 * into((t - end - 0.62) / 0.46, 2))
        # the sheets come in from below and the sides
        up = out((t - 0.0) / 0.42, 2.4)
        if up > 0 and t > 0:
            self._lay(g, self.sky, 0, 340 * (1 - up) + away, t)
        for im, x, y, v, ph, sp in self.flakes:  # snow: scraps of paper, let fall behind everything
            k = ss((t - 0.6) / 0.5) * (1 - ss((t - end - 0.4) / 0.4))
            yy = 110 + (y + t * v) % 300
            if k > 0.05 and yy > 168 and not (50 < x + 13 * math.sin(t * 1.3 + ph) < self.clear and self.small_at[1] - 14 < yy < 352):
                put(g, turned(im, sp * t), x + 13 * math.sin(t * 1.3 + ph) - im.width / 2, yy + away, k)
        if t > 0.25:
            self._lay(g, self.hill, 760 * (1 - out((t - 0.25) / 0.42, 2.4)), away, t)
        n = len(self.trees)
        for i, p in enumerate(self.trees):
            at = 0.62 + 0.11 * ((i * 3) % n)
            self._stand(g, p, self._pop(t - at) * down(0.05 * (n - i)), t)
            if self.who and i == 1:
                self._stand(g, self.who, self._pop(t - 1.5) * down(0.0), t, 10 * abs(math.sin(5.2 * (t - 1.9))) * math.exp(-1.7 * max(0, t - 1.9)) if t > 1.9 else 0)
        if t > 0.5 and self.n is not None:  # the star's let down on its thread, and swings
            s = t - 0.95
            drop = out(s / 0.5, 2) * (1 - into((t - end - 0.1) / 0.4, 2))
            swing = 13 * math.exp(-0.62 * max(0, s)) * math.sin(3.4 * max(0, s)) + 1.6 * math.sin(1.5 * t)
            cx, cy = self.star_x, -60
            a = math.radians(swing)
            ln = (176 if not self.who else 148) * drop + 20
            x, y = cx + math.sin(a) * ln, cy + math.cos(a) * ln
            if drop > 0.02:
                d = ImageDraw.Draw(g)  # the thread comes down out of the dark
                for k in range(24):
                    d.line((cx + (x - cx) * k / 24, -4 + (y + 4) * k / 24, cx + (x - cx) * (k + 1) / 24, -4 + (y + 4) * (k + 1) / 24),
                           fill=(222, 206, 170, round(190 * ss((-4 + (y + 4) * k / 24) / 110))), width=2)
                im = turned(self.star, swing)
                put(g, im, x - im.width / 2, y + 44 - im.height / 2)
        if t > 0.42:
            self._lay(g, self.bank, 0, 190 * (1 - out((t - 0.42) / 0.36, 2.4)) + away, t)
        # the letters are dropped in, one after another, and don't all land straight
        gap = min(0.055, 0.9 / max(1, len(self.letters)))
        for i, p in enumerate(self.letters):
            s = t - 1.0 - gap * i
            if s <= 0:
                continue
            fall = [-300, -150, 10, -7, 0]
            j = int(s * self.FPS + 1e-6)
            dy = fall[min(j, 4)] + 260 * into((t - end - 0.02 * i) / 0.4, 2)
            x, y, a = self._boil(p["seed"], t)
            spin = p["turn"] + a + (14 if j == 0 else -6 if j == 1 else 2 if j == 2 else 0) * (1 if i % 2 else -1)
            im = turned(p["im"], spin)
            put(g, im, p["x"] + (p["im"].width - im.width) / 2 + x * 0.7, p["y"] + (p["im"].height - im.height) / 2 + y * 0.7 + dy)
        turn = length * 0.56
        for im, a, b in ((self.small[0], 0.9, turn), (self.small[1], turn + 0.17, end)):
            if a < t < b:
                s = t - a
                x, y, _ = self._boil(88, t)
                put(g, im, self.small_at[0] + x + (-26 if s < 0.09 else 5 if s < 0.17 else 0), self.small_at[1] + y)
        return g


# ---------------------------------------------------------------------------------- one photograph and big type

class Photo(Style):
    name, label = "photo", "Photo and big type"
    IN, OUT = 2.4, 1.6
    MID = 0.45
    BAND, LEFT, EDGE, WIDE = 236, 76, 395, 330
    GREEN, INK, TAN = (24, 33, 20), (241, 228, 194), (216, 192, 142)

    def __init__(self, job: dict):
        super().__init__(job)
        B, x0 = self.BAND, self.EDGE
        pic = lights(job.get("photo") or "", W - x0, B)
        tone = Image.new("RGB", (W, B), self.GREEN)
        tone.paste((14, 20, 12), (0, 0), pt(noise(W, B, 31, 120), lambda v: v * 0.42))
        tone.paste((58, 60, 34), (0, 0), pt(noise(W, B, 33, 2.2), lambda v: v * 0.10))
        fade = Image.new("L", (W, 1))
        for x in range(W):
            fade.putpixel((x, 0), round(255 * ss((x - x0) / self.WIDE)))
        fade = fade.resize((W, B))
        full = Image.new("RGB", (W, B))
        full.paste(pic, (x0, 0))
        self.bulbs = Bulbs(full)
        self.bulbs.lit, self.bulbs.unlit = Image.composite(full, tone, fade), Image.composite(self.bulbs.unlit, tone, fade)
        # what the lights throw on the paper beside them
        throw = full.resize((W // 8, B // 8), Image.BOX).filter(ImageFilter.GaussianBlur(17)).resize((W, B), Image.BICUBIC)
        fall = Image.new("L", (W, 1))
        for x in range(W):
            fall.putpixel((x, 0), round(255 * 0.40 * ss((x - x0 * 0.30) / (x0 * 1.1)) * (1 - 0.85 * ss((x - x0) / self.WIDE))))
        fall = fall.resize((W, B))
        self.throw = Image.merge("RGB", [ImageChops.multiply(c, fall) for c in throw.split()])
        self.grain = [pt(noise(W, B, 90 + i, 1.5, 0.5), lambda v: 112 + v * 32 / 255) for i in range(4)]
        who = cutout(job.get("character"), 300, 236, 400)
        self.who = self._in_the_light(who) if who else None
        self.who_at = (W - 64 - self.who.width, G - round(self.who.height * 0.97)) if self.who else (W, G)
        room = min(690, (self.who_at[0] if self.who else W - 330) - self.LEFT - 20)
        lines, size = set_title(job["title"], "clarendon", room, 70, 58)
        self.small = [ink(x, 26, self.TAN, weight=700, rough=0.25) for x in (words(job["label"]), countdown(job["t"]))]
        step = size * 1.04
        top = G - B + (B - 40 - step * len(lines)) / 2 - 4
        base = face("clarendon", 26, 700)
        self.small_at = [(self.LEFT, top + base.getbbox(x)[1] - base.getbbox("U")[1]) for x in (words(job["label"]), countdown(job["t"]))]
        f = face("clarendon", size)
        self.lines = [(ink(x, size, self.INK, rough=0.35, seed=7 + i), (self.LEFT, top + 42 + step * i + f.getbbox(x)[1] - f.getbbox("H")[1]))
                      for i, x in enumerate(lines)]

    @staticmethod
    def _in_the_light(pic: Image.Image) -> Image.Image:
        """A cut-out, in the room the photograph's in: a little of its light, and some of its softness."""
        a = pic.getchannel("A")
        rgb = ImageChops.multiply(Image.merge("RGB", pic.split()[:3]), Image.new("RGB", pic.size, (250, 234, 210)))
        warm = pt(Image.linear_gradient("L").resize(pic.size), lambda v: v * 0.16)
        rgb = ImageChops.screen(rgb, Image.merge("RGB", [pt(warm, lambda v, k=k: v * k) for k in (1.0, 0.62, 0.26)]))
        o = rgb.filter(ImageFilter.GaussianBlur(0.5)).convert("RGBA")
        o.putalpha(a.filter(ImageFilter.GaussianBlur(0.5)))
        return shadow(o, 8, 0.55, 0, 2, 16)[0]

    def frame(self, t: float, length: float) -> Image.Image:
        L, B, g = length, self.BAND, blank()
        drop = round(B * (1 - out(t / 0.5) + into((t - (L - 0.42)) / 0.40))) + (1 if t >= L - 0.02 or t <= 0 else 0)
        if drop < B:
            band = self.bulbs.at(t, 0.55, L - 0.85)
            share = self.bulbs.share
            band = ImageChops.screen(band, pt(self.throw, lambda v: v * share))
            n = self.grain[int(t * 12) % 4]
            band = Image.blend(band, ImageChops.overlay(band, Image.merge("RGB", (n, n, n))), 0.6)
            g.paste(band.crop((0, 0, W, B - drop)), (0, G - B + drop))
        if self.who:
            x, y = self.who_at
            y += round((G - y + 4) * (1 - ss((t - 1.0) / 0.55) + ss((t - (L - 1.25)) / 0.45)))
            if y < G:
                put(g, self.who, x, y)
        a = ss((t - 0.35) / 0.4) * ss((L - 0.55 - t) / 0.35)
        for im, (x, y) in self.lines:
            put(g, im, x, y + drop, a)
        turn = ss((t - L * 0.56) / 0.5)  # half way through, the small line says how long it is till Christmas
        for im, (x, y), k in zip(self.small, self.small_at, (1 - turn * 2, turn * 2 - 1)):
            put(g, im, x, y + drop, a * ss(k))
        return g


STYLES: dict[str, type[Style]] = {s.name: s for s in (Torn, Snapshot, CutPaper, Photo)}

__all__ = ["STYLES", "Style", "Torn", "Snapshot", "CutPaper", "Photo", "words", "countdown", "days", "framed", "ramp"]
