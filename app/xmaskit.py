"""What the Christmas Channel's on-air looks are made out of: paper, ink, scissors, tape, and photographs of lights.

Everything here is meant to look as if somebody made it by hand, so nothing comes out quite straight, quite even or quite
the same twice; but it comes out the same every time it's made (the randomness is always seeded), so a clip can be made
again and match. Drawn for a picture 1280 by 720 (see xmaslook for other sizes).
"""
from __future__ import annotations

import io
import math
import os
import random
import re
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

from . import images

W, G = 1280, 400    # the strip along the bottom of the picture that everything's drawn on
PHOTOS = images.BUG_DIR / "custom" / "christmas"


# ---- small tools -------------------------------------------------------------------------------

def ramp(f) -> list[int]:
    return [max(0, min(255, round(f(v)))) for v in range(256)]


def pt(im: Image.Image, f) -> Image.Image:
    return im.point(ramp(f) * len(im.getbands()))


def ss(x: float) -> float:
    """Ease in and out."""
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def out(x: float, p: float = 3) -> float:
    """Arrive fast, settle slowly."""
    return 1 - (1 - min(1.0, max(0.0, x))) ** p


def into(x: float, p: float = 2) -> float:
    return min(1.0, max(0.0, x)) ** p


def spring(x: float, bounce: float = 1.0) -> float:
    """0 to 1 and past it, rocking back to rest."""
    if x <= 0:
        return 0.0
    return 1 - math.exp(-5.2 * x) * math.cos(9.5 * x) * (1.0 if bounce >= 1 else 1) if x < 2.5 else 1.0


def blank(w: float = W, h: float = G) -> Image.Image:
    return Image.new("RGBA", (max(1, round(w)), max(1, round(h))), (0, 0, 0, 0))


def noise(w: int, h: int, seed: int, scale: float = 1.0, soft: float = 0.0) -> Image.Image:
    w0, h0 = max(2, round(w / scale)), max(2, round(h / scale))
    im = Image.frombytes("L", (w0, h0), random.Random(seed).randbytes(w0 * h0))
    if scale != 1.0:
        im = im.resize((w, h), Image.BICUBIC)
    return im.filter(ImageFilter.GaussianBlur(soft)) if soft else im


def put(base: Image.Image, im: Image.Image, x: float, y: float, alpha: float = 1.0):
    """im onto base, wherever that is, cut off by base's edges."""
    if alpha <= 0.004:
        return
    x, y = round(x), round(y)
    l, t, r, b = max(0, -x), max(0, -y), min(im.width, base.width - x), min(im.height, base.height - y)
    if r <= l or b <= t:
        return
    if (l, t, r, b) != (0, 0, im.width, im.height):
        im = im.crop((l, t, r, b))
    if alpha < 1:
        im = im.copy()
        im.putalpha(pt(im.getchannel("A"), lambda v: v * alpha))
    base.alpha_composite(im, (x + l, y + t))


def shadow(im: Image.Image, blur: float, dark: float, dx: int, dy: int, pad: int = 30, colour=(10, 7, 4)) -> tuple[Image.Image, int]:
    """(im with the shadow it casts, how much bigger it is on each side)."""
    big = Image.new("RGBA", (im.width + pad * 2, im.height + pad * 2), tuple(colour) + (0,))
    m = Image.new("L", big.size, 0)
    m.paste(im.getchannel("A"), (pad + dx, pad + dy))
    big.putalpha(pt(m.filter(ImageFilter.GaussianBlur(blur)), lambda v: v * dark))
    big.alpha_composite(im, (pad, pad))
    return big, pad


def turned(im: Image.Image, degrees: float, scale: float = 1.0) -> Image.Image:
    if scale != 1.0:
        im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.BICUBIC)
    return im.rotate(degrees, resample=Image.BICUBIC, expand=True) if degrees else im


# ---- ink and handwriting -----------------------------------------------------------------------

_fonts: dict = {}


def face(name: str, size: float, weight: int = 900):
    """"clarendon" (Besley: what Christmas catalogues and light boxes were set in), "marker" or "pen"."""
    size = max(4, round(size))
    key = (name, size, weight if name == "clarendon" else 0)
    if key not in _fonts:
        f = images._font(size, name)
        if name == "clarendon":
            try:
                f.set_variation_by_axes([weight])
            except (OSError, AttributeError, NotImplementedError):  # a fallback font, or no support for it: as it comes
                pass
        if len(_fonts) > 300:
            _fonts.clear()
        _fonts[key] = f
    return _fonts[key]


def ink(text: str, size: float, colour, font: str = "clarendon", weight: int = 900, rough: float = 0.5, seed: int = 7) -> Image.Image:
    """Lettering, printed or written: its corners filled in a little, not quite even. Trimmed to its ink."""
    k = 2
    f = face(font, size * k, weight)
    pad = round(size * 0.7)
    up, down = f.getmetrics()
    m = Image.new("L", (max(1, round(f.getlength(text))) + pad * 2, up + down + pad * 2), 0)
    d = ImageDraw.Draw(m)
    d.text((pad, pad), text, font=f, fill=255)
    if font == "marker":  # a fat felt tip
        d.text((pad + size * 0.03, pad + size * 0.01), text, font=f, fill=255)
    m = pt(m.filter(ImageFilter.GaussianBlur(size * 0.026)), lambda v: (v - 72) * 255 / 100)
    m = ImageChops.multiply(m, pt(noise(m.width, m.height, seed, 3.4, 0.8), lambda v: 255 - rough * max(0, 120 - v)))
    m = m.resize((max(1, m.width // k), max(1, m.height // k)), Image.LANCZOS)
    im = Image.new("RGBA", m.size, tuple(colour) + (0,))
    im.putalpha(m)
    return im.crop(pt(m, lambda v: 255 if v > 40 else 0).getbbox() or (0, 0, 1, 1))


def rows(title: str, font: str, size: float, room: float, weight: int = 900) -> list[str]:
    """The title on one line if it fits, else two about as long as each other."""
    f = face(font, size, weight)
    w = title.split()
    if f.getlength(title) <= room or len(w) < 2:
        return [title]
    cut = min(range(1, len(w)), key=lambda i: max(f.getlength(" ".join(w[:i])), f.getlength(" ".join(w[i:]))))
    return [" ".join(w[:cut]), " ".join(w[cut:])]


def set_title(title: str, font: str, room: float, one: float, two: float, least: float = 22) -> tuple[list[str], float]:
    """(lines, size): as big as fits, no bigger than `one` on one line or `two` on two."""
    title, size = " ".join((title or "").split()) or " ", one
    while size > least:
        r = rows(title, font, size, room)
        f = face(font, size)
        if max(f.getlength(x) for x in r) <= room and (len(r) == 1 or size <= two):
            return r, size
        size -= 1.5
    f = face(font, size)
    return [x if f.getlength(x) <= room else images._fit(x, f, room) for x in rows(title, font, size, room)], size


def write_on(im: Image.Image, k: float) -> Image.Image | None:
    """Handwriting, as much of it as has been written: `k` 0 to 1."""
    if k <= 0:
        return None
    if k >= 1:
        return im
    edge = round(im.width * k)
    m = Image.new("L", im.size, 0)
    d = ImageDraw.Draw(m)
    d.polygon([(0, 0), (edge + im.height * 0.16, 0), (edge - im.height * 0.16, im.height), (0, im.height)], fill=255)
    o = im.copy()
    o.putalpha(ImageChops.multiply(im.getchannel("A"), m.filter(ImageFilter.GaussianBlur(2))))
    return o


# ---- paper -------------------------------------------------------------------------------------

def paper(w: int, h: int, colour, seed: int, depth: int = 26, fibre: float = 0.5) -> Image.Image:
    """A sheet of paper: not one even colour, a tooth to it, and the odd fibre."""
    w, h = max(1, round(w)), max(1, round(h))
    im = Image.new("RGB", (w, h), tuple(colour))
    dark = tuple(max(0, c - depth) for c in colour)
    im.paste(dark, (0, 0), pt(noise(w, h, seed, 70), lambda v: v * 0.55))
    im.paste(dark, (0, 0), pt(noise(w, h, seed + 1, 2.2, 0.5), lambda v: v * 0.42))
    if fibre:
        f, r = Image.new("L", (w, h), 0), random.Random(seed)
        d = ImageDraw.Draw(f)
        for _ in range(w * h // 900):
            x, y, t, n = r.uniform(0, w), r.uniform(0, h), r.uniform(0, 6.28), r.uniform(3, 11)
            d.line((x, y, x + math.cos(t) * n, y + math.sin(t) * n), fill=r.randrange(60, 200), width=1)
        im.paste(tuple(min(255, c + 34) for c in colour), (0, 0), pt(f.filter(ImageFilter.GaussianBlur(0.7)), lambda v: v * fibre))
    return im


def torn(n: int, seed: int, amp: float) -> list[float]:
    """How a torn edge wanders: it drifts, it turns, and it has teeth."""
    r, o, a = random.Random(seed), [], 0.0
    ph = [r.uniform(0, 6.28) for _ in range(5)]
    for i in range(n):
        a = a * 0.86 + r.uniform(-1, 1) * 0.9
        o.append(amp * (0.5 * math.sin(i / 61 + ph[0]) + 0.3 * math.sin(i / 23 + ph[1]) + 0.16 * math.sin(i / 9 + ph[2])
                        + 0.16 * a + 0.05 * r.uniform(-1, 1)))
    return o


def cut(pts: list, colour, seed: int, wobble: float = 2.4) -> tuple[Image.Image, float, float]:
    """A shape cut out of paper with scissors: (it, where its corner goes). The line wanders and the corners aren't
    quite corners."""
    r, o = random.Random(seed), []
    for (xa, ya), (xb, yb) in zip(pts, pts[1:] + pts[:1]):
        n = max(2, int(math.hypot(xb - xa, yb - ya) / 26))
        for i in range(n):
            o.append((xa + (xb - xa) * i / n + r.uniform(-wobble, wobble), ya + (yb - ya) * i / n + r.uniform(-wobble, wobble)))
    x0, y0 = min(p[0] for p in o) - 6, min(p[1] for p in o) - 6
    w, h = round(max(p[0] for p in o) - x0 + 12), round(max(p[1] for p in o) - y0 + 12)
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).polygon([((x - x0) * 2, (y - y0) * 2) for x, y in o], fill=255)
    im = paper(w, h, colour, seed, 20, 0.4).convert("RGBA")
    im.putalpha(m.filter(ImageFilter.GaussianBlur(1.1)).resize((w, h), Image.LANCZOS))
    return im, x0, y0


def sticker(im: Image.Image, width: int, colour=(240, 229, 204), seed: int = 5) -> Image.Image:
    """A cut-out, cut out of paper: with the border scissors leave round it."""
    big = blank(im.width + width * 4, im.height + width * 4)
    big.alpha_composite(im, (width * 2, width * 2))
    a = big.getchannel("A")
    m = pt(a.filter(ImageFilter.GaussianBlur(width * 0.75)), lambda v: (v - 14) * 12)
    m = pt(m.filter(ImageFilter.GaussianBlur(1.6)), lambda v: (v - 90) * 4)
    under = paper(big.width, big.height, colour, seed, 18, 0.3).convert("RGBA")
    under.putalpha(m)
    under.alpha_composite(big)
    return under.crop(under.getbbox() or (0, 0, 1, 1))


# ---- photographs -------------------------------------------------------------------------------

def photos() -> list[Path]:
    try:
        return sorted(f for f in PHOTOS.iterdir() if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and not f.name.startswith("."))
    except OSError:
        return []


def add_photo(data: bytes, name: str = "") -> str:
    """Keep one of your photographs: straightened, no bigger than it needs to be, and nothing in it but the picture (a
    phone's says where it was taken)."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        im = ImageOps.exif_transpose(im).convert("RGB")
    except Exception as e:
        raise ValueError("That isn't a picture Rerun can read") from e
    if im.width < 400 or im.height < 120:
        raise ValueError("That picture is too small (400 across at least)")
    im.thumbnail((2400, 2400), Image.LANCZOS)
    PHOTOS.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w -]+", "", os.path.splitext(os.path.basename(name or ""))[0]).strip()[:40] or "lights"
    f, n = PHOTOS / f"{stem}.jpg", 2
    while f.exists():
        f, n = PHOTOS / f"{stem} {n}.jpg", n + 1
    clean = Image.new("RGB", im.size)
    clean.paste(im)
    tmp = PHOTOS / f".{os.getpid()}.tmp"
    clean.save(tmp, "JPEG", quality=92)
    os.replace(tmp, f)
    return f.name


def remove_photo(name: str):
    f = PHOTOS / name
    if name != os.path.basename(name) or name.startswith(".") or f not in photos():
        raise LookupError("No such picture")
    f.unlink()


# ---- Christmas cut-outs ------------------------------------------------------------------------

_XMAS = re.compile(r"^(.*?)[ _-]*\bchristmas\b[ _-]*#?\s*(\d*)$", re.I)


def cutouts() -> list[dict]:
    """The Christmas pictures of shows' characters: [{"file", "show"}]."""
    try:
        files = sorted(f for f in images.CHARACTERS.iterdir() if f.suffix.lower() in (".png", ".webp"))
    except OSError:
        return []
    return [{"file": f.name, "show": m.group(1).strip()} for f in files if (m := _XMAS.match(f.stem)) and m.group(1).strip()]


def show_named(name: str, shows) -> str:
    """Which show or movie a picture's for, by its name: "SpongeBob SquarePants Christmas #2.png". Its name just as it is
    comes first: "Home Alone 3" and "A Garfield Christmas" are titles, not the third of something or somebody's Christmas one."""
    stem = os.path.splitext(os.path.basename(name or ""))[0]
    bare = re.sub(r"[ _-]*#?\s*\d+$", "", stem)
    m = _XMAS.match(stem)
    by = {images._slug(t): t for t in reversed(list(shows))}
    return next((by[w] for x in (re.sub(r"\s*#\s*\d+$", "", stem), m and m.group(1), bare) if x and (w := images._slug(x)) in by), "")


def add_cutout(data: bytes, title: str) -> str:
    """Keep a Christmas picture of a show's character. It has to be see-through round them, or it'd be a box."""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:
        raise ValueError("That isn't a picture Rerun can read. Use a PNG.") from e
    clear = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA")
    if not clear or im.getchannel("A").getextrema()[0] > 200:
        raise ValueError("That picture has no see-through background, so it would show as a box. Use a PNG cut-out of the character.")
    im = images._trim(im)
    if max(im.size) < 120:
        raise ValueError("That picture is too small to look good on the screen.")
    if len([c for c in cutouts() if images._slug(c["show"]) == images._slug(title)]) >= 12:
        raise ValueError(f"{title} already has 12 Christmas pictures. Remove one first.")
    images.CHARACTERS.mkdir(parents=True, exist_ok=True)
    safe, n = re.sub(r'[\\/:*?"<>|#]+', "", title).strip(". ") or "Show", 1
    while True:
        f = images.CHARACTERS / f"{safe} Christmas{f' #{n}' if n > 1 else ''}.png"
        if not f.exists():
            break
        n += 1
    tmp = images.CHARACTERS / f".{os.getpid()}.tmp"
    im.save(tmp, "PNG")
    os.replace(tmp, f)
    return f.name


def remove_cutout(name: str):
    if name not in [c["file"] for c in cutouts()]:
        raise LookupError("No such picture")
    (images.CHARACTERS / name).unlink()


def out_of_focus(w: int, h: int) -> Image.Image:
    """Lights a long way out of focus: what there is until you add a photograph. Discs, a little brighter at the rim, as
    a lens makes them, the near ones big and faint."""
    im = Image.new("RGB", (w, h), (17, 14, 8))
    hues = [(236, 66, 26), (250, 132, 30), (250, 182, 60), (250, 182, 60), (96, 168, 48), (58, 128, 178), (226, 86, 74)]
    rng = random.Random(1964)
    for n, lo, hi, al in ((16, 48, 80, 0.24), (34, 24, 40, 0.50), (50, 8, 17, 0.85)):
        for _ in range(round(n * w / 900)):
            r = rng.uniform(lo, hi)
            c, x, y, a = rng.choice(hues), rng.uniform(-0.02, 1.02) * w, rng.uniform(-0.1, 1.1) * h, al * rng.uniform(0.6, 1.0)
            m = round(r * 2.6)
            disc = Image.new("L", (m, m), 0)
            d = ImageDraw.Draw(disc)
            d.ellipse((m / 2 - r, m / 2 - r, m / 2 + r, m / 2 + r), fill=255)
            d.ellipse((m / 2 - r * 0.86, m / 2 - r * 0.86, m / 2 + r * 0.86, m / 2 + r * 0.86), fill=198)
            disc = disc.filter(ImageFilter.GaussianBlur(max(1.0, r * 0.07)))
            spot = Image.merge("RGB", [pt(disc, lambda v, k=k: v * k * a / 255) for k in c])
            X, Y = round(x - m / 2), round(y - m / 2)
            box = (max(0, -X), max(0, -Y), min(m, w - X), min(m, h - Y))
            if box[2] > box[0] and box[3] > box[1]:
                at = (max(0, X), max(0, Y), max(0, X) + box[2] - box[0], max(0, Y) + box[3] - box[1])
                im.paste(ImageChops.screen(im.crop(at), spot.crop(box)), at)
    return im


def framed(im: Image.Image, w: int, h: int) -> Image.Image:
    """The part of a photograph to show, w by h: all its width (or height), where the most light is."""
    s = max(w / im.width, h / im.height)
    big = im.resize((max(w, round(im.width * s)), max(h, round(im.height * s))), Image.LANCZOS)
    small = big.resize((max(1, big.width // 8), max(1, big.height // 8)), Image.BOX).convert("RGB")
    lit = pt(ImageChops.lighter(ImageChops.lighter(*small.split()[:2]), small.split()[2]), lambda v: max(0, v - 120) * 1.9)
    best, at = -1.0, (0, 0)
    for i in range(13):
        x, y = round((big.width - w) * i / 12), round((big.height - h) * i / 12)
        hist = lit.crop((x // 8, y // 8, (x + w) // 8, (y + h) // 8)).histogram()
        score = sum(v * k for v, k in enumerate(hist)) / max(1, sum(hist))
        if score > best + 0.5:
            best, at = score, (x, y)
    return big.crop((at[0], at[1], at[0] + w, at[1] + h))


def lights(photo: str, w: int, h: int) -> Image.Image:
    """A photograph of lights, w by h; lights out of focus if there isn't one, or it can't be read any more."""
    try:
        pic = framed(Image.open(photo).convert("RGB"), w, h) if photo else out_of_focus(w, h)
    except Exception:
        pic = out_of_focus(w, h)
    pic = Image.blend(pic, Image.new("RGB", pic.size, (30, 20, 8)), 0.03)  # ink never prints as bright as glass
    soft = pt(pic.resize((max(1, w // 4), max(1, h // 4)), Image.BOX), lambda v: (v - 150) * 1.2)
    soft = soft.filter(ImageFilter.GaussianBlur(5)).resize(pic.size, Image.BICUBIC)  # the bright parts bloom a little
    return ImageChops.screen(pic, Image.merge("RGB", [pt(c, lambda v, k=k: v * k) for c, k in zip(soft.split(), (0.42, 0.30, 0.17))]))


class Bulbs:
    """A photograph of lights you can turn on: each patch of it comes on in its own time, warms and cools a little the
    way filaments do, and goes out in its own time."""
    def __init__(self, pic: Image.Image, dim=(70, 62, 50)):
        w, h = pic.size
        grey = ImageOps.grayscale(pic)
        self.lit = pic
        self.unlit = ImageChops.multiply(Image.blend(pic, Image.merge("RGB", (grey,) * 3), 0.45), Image.new("RGB", pic.size, dim))
        cells = noise(w, h, 57, 92, 16)
        lo, hi = cells.getextrema()
        cells = pt(cells, lambda v: (v - lo) * 255 / max(1, hi - lo))
        across = Image.linear_gradient("L").rotate(90, expand=True).resize((w, h))
        self.turn = Image.blend(cells, across, 0.42)
        self.share = 0.0  # how much of it's on

    def at(self, t: float, on: float, off: float, over: float = 1.15) -> Image.Image:
        def level(v: int) -> float:
            q = v / 255
            up = ss((t - on - q * over) / 0.42)                # a filament takes a moment to come up
            down = ss((off - t + (1 - q) * 0.45) / 0.40)       # and another to die away
            breathe = 0.93 + 0.07 * math.sin(2 * math.pi * (t * 0.31 + q * 2.6)) * math.sin(2 * math.pi * (t * 0.17 + q * 1.3))
            return 255 * up * down * breathe
        lut = ramp(level)
        self.share = sum(lut) / (255 * 256)
        return Image.composite(self.lit, self.unlit, self.turn.point(lut))


_SEG = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg",
        "9": "abfgcd"}


def stamp(text: str, h: float) -> Image.Image:
    """The date, as a point-and-shoot burned it into the corner of the picture."""
    k, w, x = 4, h * 0.56, 0.0
    m = Image.new("L", (round((w + h * 0.22) * len(text) * k), round(h * 1.3 * k)), 0)
    d = ImageDraw.Draw(m)
    for c in text:
        if c == "'":
            d.line(((x + w * 0.4) * k, h * 0.05 * k, (x + w * 0.4) * k, h * 0.28 * k), fill=255, width=round(h * 0.1 * k))
            x += h * 0.4
        elif c == " ":
            x += h * 0.45
        else:
            at = {"a": (0, 0, w, 0), "b": (w, 0, w, h / 2), "c": (w, h / 2, w, h), "d": (0, h, w, h), "e": (0, h / 2, 0, h),
                  "f": (0, 0, 0, h / 2), "g": (0, h / 2, w, h / 2)}
            for sg in _SEG.get(c, ""):
                d.line([(v + (x if i % 2 == 0 else 0) + h * 0.1) * k for i, v in enumerate(at[sg])], fill=255, width=round(h * 0.12 * k))
            x += w + h * 0.22
    m = m.resize((max(1, m.width // k), max(1, m.height // k)), Image.LANCZOS)
    core = Image.new("RGBA", m.size, (255, 120, 30, 0))
    core.putalpha(pt(m.filter(ImageFilter.GaussianBlur(0.7)), lambda v: v * 1.2))
    glow = Image.new("RGBA", m.size, (255, 70, 10, 0))
    glow.putalpha(pt(m.filter(ImageFilter.GaussianBlur(4)), lambda v: v * 0.8))
    glow.alpha_composite(core)
    return glow
