"""The Christmas Channel's own on-air look: "Up next", "More after the break" and "Tonight at 8".

Drawn from what Christmas looked like on cable, watched frame by frame: Fox Family's snowy blue night with a painted
sign on a striped pole (1998), ABC Family's blue bar with a red ribbon sweeping across and a snow globe with the number
in it (2001), Disney's picture of what's next (1998, 2003), Nick's characters in the party (2004), Toon Disney's lights
(2006). It copies none of them: the sign, the globe (which counts the days to Christmas) and the rest are Rerun's own.

Each one is made beforehand, as a short clip, by a process of its own at low priority (see `prepare`): laying a clip
over a show costs a stream almost nothing, and nothing in it can hold the stream up. One that isn't ready in time
is shown as a still picture.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import images, quiet, xmas

log = logging.getLogger("rerun.xmaslook")

V = 1
LEN = 11.0          # seconds, start to finish
K = 3               # drawn this many times as big, then shrunk: smooth edges
# on a picture 720 lines tall; everything's placed within a strip along the bottom
GROUP = 356         # how tall the strip is
BAR = 204           # how far up from the bottom the bar's top edge is
NIGHT = [(9, 24, 74), (22, 62, 148), (52, 116, 214)]  # left to right
RED, DEEP, GOLD, SNOW, ICE = (196, 22, 38), (122, 8, 22), (250, 208, 104), (250, 253, 255), (190, 214, 244)
LIGHTS = [(255, 66, 56), (255, 196, 40), (70, 214, 96), (76, 170, 255), (240, 110, 220)]


def on(ch: dict) -> bool:
    """Whether a channel has this look: a Christmas channel of your own (25 Days has ABC Family's), unless it's off."""
    return ch.get("season") == "christmas" and not ch.get("plan") and ch.get("xlook", True)


def _new(w: float, h: float) -> Image.Image:
    return Image.new("RGBA", (max(1, round(w)), max(1, round(h))), (0, 0, 0, 0))


def _down(im: Image.Image) -> Image.Image:
    return im.resize((max(1, round(im.width / K)), max(1, round(im.height / K))), Image.LANCZOS)


def _glow(im: Image.Image, colour, blur: float, alpha: int, dx=0.0, dy=0.0) -> Image.Image:
    """im with a soft shadow (or glow) in a colour under it."""
    sh = Image.new("RGBA", im.size, tuple(colour) + (0,))
    sh.putalpha(im.getchannel("A").point(lambda v: v * alpha // 255))
    sh = sh.filter(ImageFilter.GaussianBlur(blur))
    out = _new(*im.size)
    out.alpha_composite(sh, (max(0, round(dx)), max(0, round(dy))))
    out.alpha_composite(im)
    return out


def _wave(x: float, seed: float, u: float) -> float:
    """A soft snow edge, 0 to 1."""
    return 0.5 + 0.5 * (0.55 * math.sin(x / (71 * u) + seed) + 0.3 * math.sin(x / (29 * u) + seed * 2.3)
                        + 0.15 * math.sin(x / (13 * u) + seed * 5.1))


def _flake(d: ImageDraw.ImageDraw, x, y, r, a, turn=0.0, width=1):
    for i in range(3):
        t = turn + math.pi * i / 3
        for s in (1, -1):
            cx, cy = math.cos(t) * s, math.sin(t) * s
            d.line((x, y, x + cx * r, y + cy * r), fill=SNOW + (a,), width=width)
            for k, b in ((0.55, 0.36), (0.8, 0.22)):  # the little branches
                for e in (0.7, -0.7):
                    bx, by = x + cx * r * k, y + cy * r * k
                    d.line((bx, by, bx + math.cos(math.atan2(cy, cx) + e) * r * b,
                            by + math.sin(math.atan2(cy, cx) + e) * r * b), fill=SNOW + (a,), width=width)


def _bar(W: int, u: float) -> Image.Image:
    """The night: a blue bar, darkest at the left, with big faint snowflakes in it."""
    w, h = round(W * K), round(BAR * u * K)
    grad = Image.new("RGB", (64, 2))
    for x in range(64):
        t = x / 63 * 2
        a, b = (NIGHT[0], NIGHT[1]) if t < 1 else (NIGHT[1], NIGHT[2])
        f = t % 1 if t < 2 else 1
        c = tuple(round(a[i] + (b[i] - a[i]) * f) for i in range(3))
        grad.putpixel((x, 0), c)
        grad.putpixel((x, 1), tuple(round(v * 0.62) for v in c))
    im = grad.resize((w, h), Image.BICUBIC).convert("RGBA")
    rng, deco = random.Random(1225), _new(w, h)
    d = ImageDraw.Draw(deco)
    for i in range(15):
        r = rng.uniform(16, 46) * u * K
        _flake(d, w * (i + rng.random()) / 15, rng.uniform(0.15, 0.85) * h, r, rng.randrange(20, 44), rng.random(),
               max(2, round(r * 0.07)))
    im.alpha_composite(deco)
    im.putalpha(Image.new("L", im.size, 246))
    return _down(im)


def _cap(W: int, u: float) -> Image.Image:
    """The snow lying along the top of the bar, with a few drips, and the wire the lights hang from."""
    w, h = round(W * K), round(58 * u * K)
    uk, im = u * K, _new(W * K, 58 * u * K)
    d = ImageDraw.Draw(im)
    top = [(x, (6 + 12 * _wave(x, 0.4, uk)) * uk) for x in range(0, w + 8, 4)]
    low = [(x, (26 + 11 * _wave(x, 4.0, uk) + 5 * max(0.0, math.sin(x / (46 * uk))) ** 6) * uk) for x in range(0, w + 8, 4)]
    under = [(x, y + 5 * uk) for x, y in low]
    d.polygon(top + under[::-1], fill=(120, 160, 214, 255))   # the shade under the snow
    d.polygon(top + low[::-1], fill=SNOW + (255,))
    shade = _new(w, h)
    ImageDraw.Draw(shade).polygon([(x, y + 9 * uk) for x, y in top] + low[::-1], fill=(206, 224, 247, 255))
    shade = shade.filter(ImageFilter.GaussianBlur(4 * uk))
    shade.putalpha(ImageChops.multiply(shade.getchannel("A"), im.getchannel("A")))
    im.alpha_composite(shade)
    d = ImageDraw.Draw(im)
    d.line([(x, y - 1 * uk) for x, y in top], fill=(255, 255, 255, 255), width=round(2 * uk))
    return _down(im)


def _bulbs(W: int, u: float) -> list[tuple[float, float, float, int]]:
    out, n = [], 26
    for i in range(n):
        x = W * (i + 0.5) / n
        out.append((x, (38 + 11 * math.sin(math.pi * ((i % 4) + 0.5) / 4)) * u, math.cos(math.pi * ((i % 4) + 0.5) / 4) * 0.35, i))
    return out


def _wire(W: int, u: float, lit: int | None) -> Image.Image:
    """The string of lights: with `lit` 0 or 1, every other bulb shining; None, the wire and the dark bulbs."""
    uk, im = u * K, _new(W * K, 110 * u * K)
    d = ImageDraw.Draw(im)
    B = _bulbs(W, u)
    if lit is None:
        for g in range(0, len(B), 4):
            x0, x1 = W * K * g / len(B), W * K * (g + 4) / len(B)
            pts = [(x0 + (x1 - x0) * i / 24, (33 + 12 * math.sin(math.pi * i / 24)) * uk) for i in range(25)]
            d.line(pts, fill=(16, 60, 34, 255), width=round(2.2 * uk), joint="curve")
    glow = _new(*im.size)
    for x, y, tilt, i in B:
        if lit is not None and i % 2 != lit:
            continue
        c = LIGHTS[i % len(LIGHTS)]
        bulb = _new(26 * uk, 34 * uk)
        bd = ImageDraw.Draw(bulb)
        body = c if lit is not None else tuple(round(v * 0.55) for v in c)
        bd.rectangle((10 * uk, 1 * uk, 16 * uk, 8 * uk), fill=(24, 74, 44, 255))
        bd.polygon([(8 * uk, 11 * uk), (18 * uk, 11 * uk), (19 * uk, 17 * uk), (13 * uk, 30 * uk), (7 * uk, 17 * uk)], fill=body + (255,))
        bd.ellipse((7 * uk, 7 * uk, 19 * uk, 20 * uk), fill=body + (255,))
        bd.ellipse((9.2 * uk, 10 * uk, 12.2 * uk, 15 * uk), fill=(255, 255, 255, 235 if lit is not None else 90))
        bulb = bulb.rotate(math.degrees(tilt), resample=Image.BICUBIC, center=(13 * uk, 3 * uk))
        im.alpha_composite(bulb, (max(0, round(x * K - 13 * uk)), round(y * K - 2 * uk)))
        if lit is not None:
            gx, gy = x * K, y * K + 15 * uk
            ImageDraw.Draw(glow).ellipse((gx - 19 * uk, gy - 19 * uk, gx + 19 * uk, gy + 19 * uk), fill=c + (150,))
    if lit is not None:
        glow = glow.filter(ImageFilter.GaussianBlur(9 * uk))
        glow.alpha_composite(im)
        im = glow
    return _down(im)


def _front(W: int, u: float) -> Image.Image:
    """The snowbank along the very bottom, in front of everything that stands in it."""
    w, h, uk = round(W * K), round(58 * u * K), u * K
    im = _new(w, h)
    d = ImageDraw.Draw(im)
    for seed, base, amp, col in ((2.2, 8, 26, (168, 196, 236)), (5.0, 20, 20, (214, 230, 250)), (0.7, 32, 14, SNOW)):
        pts = [(x, (base + amp * (1 - _wave(x * 0.62, seed, uk))) * uk) for x in range(0, w + 8, 4)]
        d.polygon(pts + [(w, h), (0, h)], fill=col + (255,))
    rng = random.Random(7)
    for _ in range(70):  # it sparkles
        x, y, r = rng.uniform(0, w), rng.uniform(0.62, 0.98) * h, rng.uniform(0.6, 1.5) * uk
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 255) if rng.random() < 0.5 else (176, 206, 246, 255))
    return _down(im)


def _snow(W: int, u: float) -> Image.Image:
    """Falling snow: one bar's height of it, twice over, so it can fall for ever without a seam."""
    w, h = round(W * K / 1.5), round(BAR * u * K / 1.5)
    uk, one = u * K / 1.5, _new(w, h)
    d, rng = ImageDraw.Draw(one), random.Random(24)
    for _ in range(120):
        x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.choice([1.0, 1.3, 1.7, 2.3, 3.0]) * uk
        for oy in (-h, 0, h):
            d.ellipse((x - r, y + oy - r, x + r, y + oy + r), fill=SNOW + (rng.randrange(120, 215),))
    two = _new(w, h * 2)
    two.alpha_composite(one, (0, 0))
    two.alpha_composite(one, (0, h))
    return two.filter(ImageFilter.GaussianBlur(0.7 * uk)).resize((round(W), round(BAR * u) * 2), Image.LANCZOS)


def _ribbon(u: float) -> Image.Image:
    """The end of a red ribbon that sweeps across ahead of the bar."""
    w, h, uk = round(420 * u * K), round(BAR * u * K * 1.25), u * K
    im = _new(w, h)
    d = ImageDraw.Draw(im)
    for i in range(w):
        t = i / w
        mid = h * (0.5 + 0.16 * math.sin(t * 5.2 + 0.6))
        half = h * (0.10 + 0.34 * t ** 0.7)
        shade = 0.72 + 0.28 * math.sin(t * 5.2 + 2.0)
        c = tuple(round(v * shade) for v in RED)
        d.line((i, mid - half, i, mid + half), fill=c + (round(255 * min(1.0, t * 2.4)),))
        for s in (-1, 1):
            d.line((i, mid + s * half * 0.86 - 2 * uk, i, mid + s * half * 0.86 + 2 * uk), fill=GOLD + (round(235 * min(1.0, t * 2.4)),))
    notch = Image.new("L", im.size, 255)  # a swallow's tail at its leading end
    ImageDraw.Draw(notch).polygon([(w, h * 0.02), (w - 74 * uk, h * 0.44), (w, h * 0.96)], fill=0)
    im.putalpha(ImageChops.multiply(im.getchannel("A"), notch))
    return _down(im.filter(ImageFilter.GaussianBlur(0.8 * uk)))


def _metal(text: str, size: float, face: str, top, bottom, edge, edge_w: float, track: float = 0.0) -> Image.Image:
    """Lettering with a colour running down it and an outline, trimmed to its ink."""
    f = images._font(max(4, round(size)), face)
    pad = round(edge_w * 2 + size * 0.25)
    w = round(sum(f.getlength(c) + track for c in text) if track else f.getlength(text)) + pad * 2
    h = round(size * 1.7) + pad * 2
    mask, line = Image.new("L", (w, h), 0), Image.new("L", (w, h), 0)
    for m, sw in ((mask, 0), (line, round(edge_w))):
        d, x = ImageDraw.Draw(m), pad
        for part in (list(text) if track else [text]):
            d.text((x, pad), part, font=f, fill=255, stroke_width=sw, stroke_fill=255)
            x += f.getlength(part) + track
    box = mask.getbbox() or (0, 0, 1, 1)
    grad = Image.new("RGBA", (1, h), tuple(top) + (255,))
    for y in range(h):
        t = min(1.0, max(0.0, (y - box[1]) / max(1, box[3] - box[1])))
        grad.putpixel((0, y), tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,))
    out = _new(w, h)
    out.paste(Image.new("RGBA", (w, h), tuple(edge) + (255,)), (0, 0), line)
    out.paste(grad.resize((w, h)), (0, 0), mask)
    return out.crop(out.getbbox() or (0, 0, 1, 1))


def _holly(u: float) -> Image.Image:
    uk = u * K
    im = _new(86 * uk, 54 * uk)
    for ang, cx in ((24, 24), (-24, 62)):
        leaf = _new(60 * uk, 34 * uk)
        pts = []
        for i in range(41):
            a = 2 * math.pi * i / 40
            r = 1 + (0.16 if i % 5 == 0 else -0.06)
            pts.append((30 * uk + 26 * uk * math.cos(a) * r, 17 * uk + 11.5 * uk * math.sin(a) * r))
        ld = ImageDraw.Draw(leaf)
        ld.polygon(pts, fill=(24, 120, 58, 255), outline=(10, 66, 32, 255), width=round(1.4 * uk))
        ld.line((6 * uk, 17 * uk, 54 * uk, 17 * uk), fill=(120, 196, 130, 255), width=round(1.3 * uk))
        leaf = leaf.rotate(ang, resample=Image.BICUBIC, expand=True)
        im.alpha_composite(leaf, (max(0, round(cx * uk - leaf.width / 2)), max(0, round(25 * uk - leaf.height / 2))))
    d = ImageDraw.Draw(im)
    for x, y in ((37, 26), (50, 27), (43, 38)):
        d.ellipse(((x - 8) * uk, (y - 8) * uk, (x + 8) * uk, (y + 8) * uk), fill=(206, 20, 34, 255), outline=DEEP + (255,),
                  width=round(1.3 * uk))
        d.ellipse(((x - 4.6) * uk, (y - 5) * uk, (x - 1) * uk, (y - 1.4) * uk), fill=(255, 190, 190, 235))
    return im


SIGN_W, SIGN_H = 300, 270


def _sign(words: list[str], u: float) -> Image.Image:
    """A painted wooden sign on a striped pole, planted in the snow: "UP NEXT"."""
    uk = u * K
    im = _new(SIGN_W * uk, SIGN_H * uk)
    # the pole: red and white stripes going round it, lit from the left
    pw, px = 21 * uk, 143 * uk
    pole = _new(pw, SIGN_H * uk)
    pd = ImageDraw.Draw(pole)
    pd.rectangle((0, 0, pole.width, pole.height), fill=SNOW + (255,))
    step = 26 * uk
    for i in range(-2, int(pole.height / step) + 2):
        y = i * step * 1.0
        pd.polygon([(0, y + step), (pw, y), (pw, y + step * 0.52), (0, y + step * 1.52)], fill=RED + (255,))
    shade = Image.new("L", (64, 1))
    for x in range(64):
        shade.putpixel((x, 0), round(255 * (0.62 + 0.38 * math.sin(math.pi * min(1.0, 0.18 + x / 70)))))
    sh = shade.resize(pole.size)
    pole = Image.merge("RGBA", [ImageChops.multiply(c, sh) for c in pole.split()[:3]] + [pole.getchannel("A")])
    im.alpha_composite(pole, (round(px), round(26 * uk)))
    d = ImageDraw.Draw(im)
    cx = px + pw / 2
    d.ellipse((cx - 19 * uk, 2 * uk, cx + 19 * uk, 40 * uk), fill=(214, 160, 40, 255), outline=(134, 88, 12, 255), width=round(2 * uk))
    d.ellipse((cx - 11 * uk, 8 * uk, cx - 2 * uk, 18 * uk), fill=(255, 240, 180, 255))
    # the board
    board = _new(SIGN_W * uk, 150 * uk)
    bd = ImageDraw.Draw(board)
    L, T, R, B = 10 * uk, 24 * uk, (SIGN_W - 10) * uk, 130 * uk
    bd.rounded_rectangle((L, T + 5 * uk, R, B + 5 * uk), 15 * uk, fill=(58, 24, 8, 255))
    bd.rounded_rectangle((L, T, R, B), 15 * uk, fill=(112, 58, 22, 255))
    rng = random.Random(3)
    for _ in range(34):  # the grain of the wood, in the frame around the paint
        y = rng.uniform(T + 2 * uk, B - 2 * uk)
        x = rng.uniform(L, R - 60 * uk)
        bd.line((x, y, x + rng.uniform(30, 110) * uk, y + rng.uniform(-1, 1) * uk), fill=(86, 42, 14, 255), width=max(1, round(1.2 * uk)))
    bd.rounded_rectangle((L + 9 * uk, T + 9 * uk, R - 9 * uk, B - 9 * uk), 9 * uk, fill=RED + (255,))
    red = _new(*board.size)
    ImageDraw.Draw(red).rounded_rectangle((L + 9 * uk, T + 50 * uk, R - 9 * uk, B - 9 * uk), 9 * uk, fill=DEEP + (150,))
    board.alpha_composite(red.filter(ImageFilter.GaussianBlur(14 * uk)).crop((0, 0, *board.size)))
    bd = ImageDraw.Draw(board)
    bd.rounded_rectangle((L, T, R, B), 15 * uk, outline=(58, 24, 8, 255), width=round(2.4 * uk))
    bd.rounded_rectangle((L + 9 * uk, T + 9 * uk, R - 9 * uk, B - 9 * uk), 9 * uk, outline=(112, 58, 22, 255), width=round(3 * uk))
    bd.rounded_rectangle((L + 14 * uk, T + 14 * uk, R - 14 * uk, B - 14 * uk), 7 * uk, outline=GOLD + (255,), width=round(1.8 * uk))
    room_w, room_h = R - L - 46 * uk, B - T - 33 * uk
    size = (84 if len(words) == 1 else 58) * uk
    while True:
        rows = [_metal(x, size, "fun", (255, 236, 168), (240, 170, 40), (86, 6, 14), 2.2 * uk) for x in words]
        gap = 3 * uk
        if size < 12 * uk or (max(r.width for r in rows) <= room_w and sum(r.height for r in rows) + gap * (len(rows) - 1) <= room_h):
            break
        size *= 0.95
    y = (T + B) / 2 + (3 if len(rows) == 1 else 0) * uk - (sum(r.height for r in rows) + gap * (len(rows) - 1)) / 2
    for r in rows:
        board.alpha_composite(_glow(r, (40, 0, 6), 1.6 * uk, 150), (round((L + R) / 2 - r.width / 2), round(y)))
        y += r.height + gap
    # snow on top of the board
    arch = lambda x: max(0.0, math.sin(math.pi * (x - L + 6 * uk) / (R - L + 12 * uk))) ** 0.35  # noqa: E731
    xs = [L - 5 * uk + (R - L + 10 * uk) * i / 90 for i in range(91)]
    top = [(x, T + 5 * uk - (7 + 11 * _wave(x, 1.3, uk)) * arch(x) * uk) for x in xs]
    low = [(x, T + 5 * uk + (2 + 11 * _wave(x * 1.7, 6.0, uk)) * arch(x) * uk) for x in xs]
    bd.polygon([(x, y + 3 * uk) for x, y in low][::-1] + top, fill=(150, 182, 226, 255))
    bd.polygon(top + low[::-1], fill=SNOW + (255,))
    board.alpha_composite(_holly(u), (round(L - 8 * uk), round(B - 34 * uk)))
    board = board.rotate(2.6, resample=Image.BICUBIC, center=(cx, 80 * uk))
    im.alpha_composite(_glow(board, (4, 10, 40), 5 * uk, 120, 2 * uk, 5 * uk), (0, round(34 * uk)))
    return _down(im)


GLOBE_W, GLOBE_H = 190, 216
BALL = (17, 6, 173, 162)  # the glass, within the globe's picture


def _globe(days: int | None, u: float) -> tuple[Image.Image, Image.Image]:
    """The snow globe: (what's behind the falling snow, what's in front of it). In it, how many days are left."""
    uk = u * K
    x0, y0, x1, y1 = (v * uk for v in BALL)
    cx, r = (x0 + x1) / 2, (x1 - x0) / 2
    back, size = _new(GLOBE_W * uk, GLOBE_H * uk), (round(GLOBE_W * uk), round(GLOBE_H * uk))
    ball = Image.new("L", size, 0)
    ImageDraw.Draw(ball).ellipse((x0, y0, x1, y1), fill=255)
    inside = Image.new("RGBA", size, (8, 30, 92, 255))
    sky = Image.new("RGBA", (1, 64))
    for y in range(64):
        t = y / 63
        sky.putpixel((0, y), tuple(round(a + (b - a) * t) for a, b in zip((10, 34, 104), (112, 168, 236))) + (255,))
    inside.paste(sky.resize((size[0], round(y1 - y0))), (0, round(y0)))
    d = ImageDraw.Draw(inside)
    for tx, th in ((-48, 46), (44, 56), (-22, 32), (62, 34)):  # far-off trees
        bx, by = cx + tx * uk, y1 - 30 * uk
        for k in range(3):
            w2 = (th * 0.42) * (1 - k * 0.24) * uk
            yy = by - th * uk * k * 0.28
            d.polygon([(bx - w2, yy), (bx + w2, yy), (bx, yy - th * 0.5 * uk)], fill=(18 + 8 * k, 66 + 14 * k, 92 + 10 * k, 255))
    d.ellipse((cx - r * 1.2, y1 - 42 * uk, cx + r * 1.2, y1 + 60 * uk), fill=SNOW + (255,))
    if days:
        num = _metal(str(days), 92 * uk, "serif", (255, 244, 196), (244, 178, 52), (104, 12, 20), 3.2 * uk)
        num = _glow(num, (4, 14, 60), 4 * uk, 190)
        most = (x1 - x0) * 0.66
        if num.width > most:
            num = num.resize((round(most), round(num.height * most / num.width)), Image.LANCZOS)
        inside.alpha_composite(num, (round(cx - num.width / 2), round((y0 + y1) / 2 - num.height / 2 - 8 * uk)))
    else:  # it's Christmas (or after): a tree with its star
        for k in range(3):
            w2, yy = (46 - 11 * k) * uk, y1 - (34 + 26 * k) * uk
            d.polygon([(cx - w2, yy), (cx + w2, yy), (cx, yy - 44 * uk)], fill=(20 + 8 * k, 108 + 14 * k, 54 + 8 * k, 255))
        rng = random.Random(5)
        for k in range(14):
            yy = y1 - rng.uniform(38, 108) * uk
            half = (y1 - 34 * uk - yy) / (80 * uk)
            xx = cx + rng.uniform(-1, 1) * max(4 * uk, 34 * uk * (1 - half))
            d.ellipse((xx - 3.4 * uk, yy - 3.4 * uk, xx + 3.4 * uk, yy + 3.4 * uk), fill=LIGHTS[k % 5] + (255,))
        d.polygon(images._star(cx, y1 - 132 * uk, 13 * uk), fill=GOLD + (255,))
    back.paste(inside, (0, 0), ball)
    # in front: the glass and the stand
    front = _new(*size)
    rim = _new(*size)
    ImageDraw.Draw(rim).ellipse((x0, y0, x1, y1), outline=(6, 22, 78, 230), width=round(15 * uk))
    rim = rim.filter(ImageFilter.GaussianBlur(7 * uk))
    rim.putalpha(ImageChops.multiply(rim.getchannel("A"), ball))
    front.alpha_composite(rim)
    fd = ImageDraw.Draw(front)
    fd.ellipse((x0, y0, x1, y1), outline=(206, 228, 255, 235), width=round(2.2 * uk))
    shine = _new(*size)
    ImageDraw.Draw(shine).ellipse((x0 + 20 * uk, y0 + 13 * uk, x0 + 72 * uk, y0 + 46 * uk), fill=(255, 255, 255, 150))
    front.alpha_composite(shine.filter(ImageFilter.GaussianBlur(5 * uk)))
    fd = ImageDraw.Draw(front)
    b0, b1 = y1 - 18 * uk, y1 + 46 * uk
    fd.polygon([(cx - 58 * uk, b0), (cx + 58 * uk, b0), (cx + 76 * uk, b1), (cx - 76 * uk, b1)], fill=DEEP + (255,))
    fd.polygon([(cx - 58 * uk, b0), (cx + 58 * uk, b0), (cx + 66 * uk, b0 + 34 * uk), (cx - 66 * uk, b0 + 34 * uk)], fill=RED + (255,))
    for yy, half in ((b0, 60), (b1 - 8 * uk, 77)):
        fd.rounded_rectangle((cx - half * uk, yy - 4 * uk, cx + half * uk, yy + 5 * uk), 4 * uk, fill=(222, 170, 56, 255),
                             outline=(140, 92, 14, 255), width=round(1.2 * uk))
    said = "DAYS TO GO" if (days or 0) > 1 else "DAY TO GO" if days == 1 else "MERRY CHRISTMAS"
    plate = _metal(said, (17 if days else 12.5) * uk, "sans", (255, 240, 196), (250, 206, 100), (96, 4, 14), 1.0 * uk, 1.2 * uk)
    most = 116 * uk
    if plate.width > most:
        plate = plate.resize((round(most), round(plate.height * most / plate.width)), Image.LANCZOS)
    front.alpha_composite(plate, (round(cx - plate.width / 2), round(b0 + 24 * uk - plate.height / 2)))
    return _down(back), _down(front)


def _ballsnow(u: float) -> Image.Image:
    """Snow for inside the globe, twice over, like _snow."""
    w, h, uk = round((BALL[2] - BALL[0]) * u * K), round((BALL[3] - BALL[1]) * u * K), u * K
    one = _new(w, h)
    d, rng = ImageDraw.Draw(one), random.Random(12)
    for _ in range(46):
        x, y, r = rng.uniform(0, w), rng.uniform(0, h), rng.choice([1.1, 1.5, 2.1, 2.8]) * uk
        for oy in (-h, 0, h):
            d.ellipse((x - r, y + oy - r, x + r, y + oy + r), fill=SNOW + (rng.randrange(170, 245),))
    two = _new(w, h * 2)
    two.alpha_composite(one, (0, 0))
    two.alpha_composite(one, (0, h))
    return two.resize((round((BALL[2] - BALL[0]) * u), round((BALL[3] - BALL[1]) * u) * 2), Image.LANCZOS)


def _ballmask(u: float) -> Image.Image:
    w, h = round((BALL[2] - BALL[0]) * u), round((BALL[3] - BALL[1]) * u)
    m = Image.new("L", (w * K, h * K), 0)
    ImageDraw.Draw(m).ellipse((3 * K, 3 * K, w * K - 3 * K, h * K - 3 * K), fill=255)
    return m.resize((w, h), Image.LANCZOS)


def _rows(title: str, size: float, room: float) -> list[str]:
    """The title on one line if it fits, else two about as long as each other."""
    f = images._font(max(4, round(size)), "fun")
    words = title.split()
    if f.getlength(title) <= room or len(words) < 2:
        return [title]
    cut = min(range(1, len(words)), key=lambda i: max(f.getlength(" ".join(words[:i])), f.getlength(" ".join(words[i:]))))
    return [" ".join(words[:cut]), " ".join(words[cut:])]


def _title(title: str, small: str, room: float, u: float) -> Image.Image:
    """The name of what's next, big and snowy white, over a small line in gold."""
    uk, room = u * K, room * u * K
    title = " ".join((title or "").split())
    size, rows = 58 * uk, [title]
    while size > 21 * uk:
        rows = _rows(title, size, room)
        f = images._font(round(size), "fun")
        if max(f.getlength(r) for r in rows) <= room and (len(rows) == 1 or size <= 40 * uk):
            break
        size *= 0.96
    f = images._font(round(size), "fun")
    rows = [r if f.getlength(r) <= room else images._fit(r, f, room) for r in rows]
    lines = [_metal(r, size, "fun", (255, 255, 255), (214, 232, 255), (8, 24, 84), 2.6 * uk) for r in rows]
    cap = _metal(small, 19 * uk, "sans", (255, 232, 160), (246, 196, 84), (8, 24, 84), 1.3 * uk, 0.9 * uk) if small else None
    gap = (4 if len(lines) > 1 else 8) * uk
    h = sum(x.height for x in lines) + gap * (len(lines) - 1) + ((cap.height + 9 * uk) if cap else 0)
    im = _new(max([x.width for x in lines] + [cap.width if cap else 0]) + 16 * uk, h + 16 * uk)
    y = 4 * uk
    if cap:
        im.alpha_composite(cap, (round(4 * uk), round(y)))
        y += cap.height + 9 * uk
    for x in lines:
        im.alpha_composite(x, (round(4 * uk), round(y)))
        y += x.height + gap
    return _down(_glow(im, (2, 8, 40), 4 * uk, 190, 1 * uk, 4 * uk))


def _words(label: str) -> list[str]:
    """What the sign says: "Tonight at 8" over two lines, "UP NEXT" the same."""
    said = {"": "Up Next", "more after the break": "Stay Tuned", "coming up": "Coming Up"}.get((label or "").strip().lower(), label)
    said = said.replace("All-new, up next", "All-New Up Next")
    if said in ("Up Next", "Stay Tuned", "Coming Up"):
        return [said]
    w = said.split()
    if len(w) == 1:
        return w
    cut = min(range(1, len(w)), key=lambda i: abs(len(" ".join(w[:i])) - len(" ".join(w[i:]))))
    return [" ".join(w[:cut]), " ".join(w[cut:])]


def _card(art: bytes, u: float) -> Image.Image:
    """The next title's poster as a Christmas card, leaning in the snow."""
    import io
    uk = u * K
    p = Image.open(io.BytesIO(art)).convert("RGBA")
    ph = round(196 * uk)
    pw = min(round(ph * 0.72), max(1, round(ph * p.width / p.height)))
    p = p.resize((pw, ph), Image.LANCZOS)
    b, pad = round(7 * uk), round(12 * uk)
    im = _new(pw + 2 * (b + pad), ph + 2 * (b + pad))
    d = ImageDraw.Draw(im)
    d.rectangle((pad, pad, im.width - pad - 1, im.height - pad - 1), fill=SNOW + (255,))
    d.rectangle((pad + b * 0.45, pad + b * 0.45, im.width - pad - b * 0.45, im.height - pad - b * 0.45), outline=RED + (255,),
                width=round(1.6 * uk))
    im.alpha_composite(p, (pad + b, pad + b))
    im = im.rotate(-5, resample=Image.BICUBIC, expand=True)
    hol = _holly(u)
    im.alpha_composite(hol, (round(im.width * 0.5 - hol.width / 2 - 8 * uk), round(2 * uk)))
    return _down(_glow(im, (2, 8, 40), 5 * uk, 150, 2 * uk, 5 * uk))


class Scene:
    """Everything that's the same whatever's next, drawn once."""
    def __init__(self, height: int):
        u = self.u = height / 720
        self.H, self.W, self.G = height, round(1280 * u) // 2 * 2, round(GROUP * u) // 2 * 2
        self.bar_h, self.top = round(BAR * u), self.G - round(BAR * u)
        W = self.W
        self.bar, self.snow, self.front, self.ribbon = _bar(W, u), _snow(W, u), _front(W, u), _ribbon(u)
        over = [_new(W, self.G), _new(W, self.G)]  # the snowy top and the lights, one for each turn they take
        wire, cap = _wire(W, u, None), _cap(W, u)
        for i in (0, 1):
            for im, dy in ((wire, 14), (_wire(W, u, i), 14), (cap, 18)):
                over[i].alpha_composite(im, (0, self.top - round(dy * u)))
        self.over = over
        self.ballsnow, self.ballmask = _ballsnow(u), _ballmask(u)


_scenes: dict[int, Scene] = {}


class Next:
    """One "Up next": its sign, its name, its globe, and who's in it."""
    def __init__(self, sc: Scene, title: str, label: str, t: float, channel: str = "", character: str | None = None,
                 art: bytes | None = None):
        self.sc = sc
        u, G, W = sc.u, sc.G, sc.W
        self.sign, self.sign_x, self.sign_y = _sign(_words(label), u), round(34 * u), G - round(280 * u)
        self.back, self.glass = _globe(xmas.days_until_christmas(t), u)
        self.globe_x, self.globe_y = W - round((GLOBE_W + 44) * u), G - round((GLOBE_H + 36) * u)
        self.char, right = None, self.globe_x - round(8 * u)
        try:
            if character:
                pic = images._trim(Image.open(character).convert("RGBA"))
                wide = pic.width > pic.height * 1.25
                ch, most = (round(196 * u), 300 * u) if wide else (round(268 * u), 220 * u)
                pic = pic.resize((max(1, round(ch * pic.width / pic.height)), ch), Image.LANCZOS)
                if pic.width > most:
                    pic = pic.resize((round(most), max(1, round(pic.height * most / pic.width))), Image.LANCZOS)
                self.char = pic
            elif art:
                self.char = _card(art, u)
        except Exception:  # a picture that can't be read: go without
            self.char = None
        if self.char is not None:
            self.char_x = right - self.char.width
            self.char_y = G - self.char.height - round((14 if character else -20) * u)
            right = self.char_x
        self.name_x = round(352 * u)
        where = channel or "Christmas Channel"
        if where.lower().endswith("channel") and not where.lower().startswith("the "):
            where = "the " + where
        small = {"": "Next on " + where, "more after the break": "We'll be right back with",
                 "coming up": "Still to come"}.get((label or "").strip().lower(), "On " + where)
        name = _title(title, small, max(200.0, (right - self.name_x) / u - 24), u)
        top, room = G - round((BAR - 56) * u), round((BAR - 56 - 34) * u)  # between the lights and the snowbank
        if name.height > room:
            name = name.resize((max(1, round(name.width * room / name.height)), room), Image.LANCZOS)
        self.name, self.name_y = name, top + (room - name.height) // 2

    def frame(self, t: float, length: float = LEN) -> Image.Image:
        """The strip along the bottom of the picture, `t` seconds in."""
        sc, L, G, W = self.sc, length, self.sc.G, self.sc.W
        g = _new(W, G)
        p = lambda a, b: min(1.0, max(0.0, (t - a) / (b - a)))  # noqa: E731
        out, into = lambda x: 1 - (1 - x) ** 2, lambda x: x * x  # noqa: E731
        back = lambda x: 1 + 2.70158 * (x - 1) ** 3 + 1.70158 * (x - 1) ** 2  # noqa: E731
        slide = round(-W * (1 - out(p(0, 0.55))) + W * into(p(L - 0.55, L)))

        def put(im: Image.Image, x: float, y: float):
            x, y = round(x), round(y)
            l, tp, r, b = max(0, -x), max(0, -y), min(im.width, W - x), min(im.height, G - y)
            if r > l and b > tp:
                g.alpha_composite(im if (l, tp, r, b) == (0, 0, im.width, im.height) else im.crop((l, tp, r, b)), (x + l, y + tp))

        def rise(h: float, a: float, b: float, c: float, d: float, how) -> float:
            return h * (1 - how(p(a, b))) + h * into(p(L - c, L - d))
        bar = sc.bar.copy()
        off = sc.bar_h - int(t * sc.bar_h / 5.5) % sc.bar_h
        bar.alpha_composite(sc.snow.crop((0, off, sc.W, off + sc.bar_h)))
        put(bar, slide, sc.top)
        put(sc.over[int(t * 2) % 2], slide, 0)
        if self.char is not None:
            put(self.char, self.char_x, self.char_y + rise(G - self.char_y + 20, 0.95, 1.28, 1.15, 0.88, back))
        put(self.name, self.name_x, self.name_y + rise(G - self.name_y + 6, 0.62, 0.95, 1.0, 0.72, out))
        put(self.sign, self.sign_x, self.sign_y + rise(G - self.sign_y + 12, 0.45, 0.82, 1.05, 0.76, back))
        globe = self.back.copy()
        bh = sc.ballmask.height
        off = bh - int(t * bh / 3.2) % bh
        flakes = sc.ballsnow.crop((0, off, sc.ballmask.width, off + bh))
        flakes.putalpha(ImageChops.multiply(flakes.getchannel("A"), sc.ballmask))
        globe.alpha_composite(flakes, (round(BALL[0] * sc.u), round(BALL[1] * sc.u)))
        globe.alpha_composite(self.glass)
        put(globe, self.globe_x, self.globe_y + rise(G - self.globe_y + 10, 0.78, 1.12, 0.95, 0.66, back))
        put(sc.front, slide, G - sc.front.height)
        rw, ry = sc.ribbon.width, sc.top - round(sc.bar_h * 0.12)
        if t < 0.64:  # ahead of the bar as it comes in
            put(sc.ribbon, slide + W - rw * 0.4 - rw * 0.6 * (1 - p(0, 0.2)) + rw * into(p(0.40, 0.62)), ry)
        elif t > L - 0.56:  # trailing after it as it goes
            put(sc.ribbon, slide - rw * 0.9 + rw * 0.9 * into(p(L - 0.3, L - 0.02)), ry)
        return g


def scene(height: int) -> Scene:
    if height not in _scenes:
        _scenes.clear()
        _scenes[height] = Scene(height)
    return _scenes[height]


def still(title: str, height: int = 720, label: str = "", t: float | None = None, channel: str = "The Christmas Channel",
          character: str | None = None, art: bytes | None = None, under: Image.Image | None = None) -> Image.Image:
    """It settled in place, as one picture: for the page, and when there's no time to make the clip. Over `under`, or
    the strip alone, see-through."""
    sc = scene(height)
    strip = Next(sc, title, label, time.time() if t is None else t, channel, character, art).frame(LEN / 2)
    if under is None:
        return strip
    pic = under.convert("RGBA").resize((sc.W, height))
    pic.alpha_composite(strip, (0, height - sc.G))
    return pic


# ---- the clips ---------------------------------------------------------------------------------

FOLDER = images.BUG_DIR / "anim" / f"xmas{V}"
KEEP = 400  # clips kept on disk (about a megabyte and a half each); the ones not used for longest go first
_making: dict[str, asyncio.Task] = {}
_one: asyncio.Semaphore | None = None


def spec(title: str, label: str, height: int, t: float, channel: str = "", character: str | None = None,
         art: bytes | None = None, length: float = LEN) -> dict:
    """What one clip is made from. The same things make the same clip, so it's only made once."""
    cv = f"{character}:{int(os.path.getmtime(character))}" if character else (hashlib.sha1(art).hexdigest() if art else "")
    length = round(length * 2) / 2  # to the half second, so nearly the same length is the same clip
    key = hashlib.sha1(f"{V}:{title}:{label}:{height}:{xmas.days_until_christmas(t)}:{channel}:{cv}:{length}".encode()).hexdigest()[:18]
    return {"key": key, "title": title, "label": label, "height": height, "t": t, "channel": channel, "character": character,
            "art": base64.b64encode(art).decode() if art else "", "len": length, "fps": 30,
            "W": round(1280 * height / 720) // 2 * 2, "G": round(GROUP * height / 720) // 2 * 2, "file": str(FOLDER / f"{key}.mp4")}


def anim(sp: dict, t0: float) -> dict:
    """The entry for FFmpeg.media_cmd's "anims"."""
    return {"kind": "xmas", "file": sp["file"], "W": sp["W"], "G": sp["G"], "t0": t0, "len": sp["len"]}


def render(sp: dict, ffmpeg: str) -> str:
    """Make a clip: every frame drawn here and piped to ffmpeg, its picture above and how solid it is below."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    W, G = sp["W"], sp["G"]
    nx = Next(scene(sp["height"]), sp["title"], sp["label"], sp["t"], sp["channel"], sp["character"],
              base64.b64decode(sp["art"]) if sp["art"] else None)
    tmp = sp["file"] + f".{os.getpid()}.part"
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{G * 2}", "-r", str(sp["fps"]), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "15", "-bf", "0", "-g", "30", "-threads", "2", "-pix_fmt", "yuv420p", "-f", "mp4", tmp]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    tv_y = [round(16 + v * 219 / 255) for v in range(256)]          # the picture in TV range, like the show under it;
    tv_c = [round(128 + (v - 128) * 224 / 255) for v in range(256)]  # how solid it is exactly as it is, 0 to 255
    night, plain = Image.new("RGB", (W, G), NIGHT[0]), bytes([128]) * (W * G // 4)  # under soft edges, night rather than black
    try:
        for i in range(round(sp["len"] * sp["fps"])):
            strip = nx.frame(i / sp["fps"], sp["len"])
            a = strip.getchannel("A")
            pic = night.copy()
            pic.paste(strip, (0, 0), a)
            y, cb, cr = pic.convert("YCbCr").split()
            half = [c.resize((W // 2, G // 2), Image.BOX).point(tv_c).tobytes() for c in (cb, cr)]
            proc.stdin.write(b"".join((y.point(tv_y).tobytes(), a.tobytes(), half[0], plain, half[1], plain)))
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait(60) != 0:
            raise RuntimeError(f"ffmpeg: {err.strip()[-200:]}")
        os.replace(tmp, sp["file"])
    except BaseException:
        proc.kill()
        proc.wait()
        Path(tmp).unlink(missing_ok=True)
        raise
    return sp["file"]


def ready(sp: dict) -> bool:
    if not os.path.isfile(sp["file"]):
        return False
    try:
        os.utime(sp["file"])  # used again: kept longer
    except OSError:
        pass
    return True


async def _make(sp: dict, ffmpeg: str):
    """In a process of its own, at low priority: drawing it here would hold up everything else this one does."""
    global _one
    if _one is None:
        _one = asyncio.Semaphore(1)  # one at a time
    async with _one:
        cmd = quiet.nice([sys.executable, "-m", "app.xmaslook", ffmpeg])
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(Path(__file__).resolve().parent.parent), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                                                    env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        try:
            _out, err = await asyncio.wait_for(proc.communicate(json.dumps(sp).encode()), 180)
        except BaseException:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            raise
        if proc.returncode != 0:
            raise RuntimeError(err.decode(errors="replace").strip()[-300:] or f"stopped ({proc.returncode})")
        await asyncio.to_thread(tidy)


def prepare(sp: dict, ffmpeg: str) -> asyncio.Task | None:
    """Start making a clip, if it isn't made or being made. None: it's ready."""
    if ready(sp):
        return None
    task = _making.get(sp["key"])
    if task is None or task.done():
        async def go():
            try:
                await _make(sp, ffmpeg)
            except Exception as e:
                log.info("Couldn't make the Up next for %s (%s)", sp["title"], e)
            finally:
                _making.pop(sp["key"], None)
        task = _making[sp["key"]] = asyncio.create_task(go())
    return task


async def wait(sp: dict, ffmpeg: str, seconds: float) -> bool:
    """Is the clip ready, given up to this long to finish?"""
    task = prepare(sp, ffmpeg)
    if task:
        await asyncio.wait([task], timeout=seconds)
    return ready(sp)


def still_file(sp: dict) -> str:
    """The still version, as a picture to lay over a show."""
    f = FOLDER / f"{sp['key']}.png"
    if not f.exists():
        FOLDER.mkdir(parents=True, exist_ok=True)
        tmp = FOLDER / f".{sp['key']}.{os.getpid()}.png"
        still(sp["title"], sp["height"], sp["label"], sp["t"], sp["channel"], sp["character"],
              base64.b64decode(sp["art"]) if sp["art"] else None).save(tmp)
        os.replace(tmp, f)
    return str(f)


def tidy():
    try:
        files = sorted((f for f in FOLDER.iterdir() if f.suffix in (".mp4", ".png")), key=lambda f: f.stat().st_mtime)
        for f in files[:max(0, len(files) - KEEP)]:
            f.unlink(missing_ok=True)
        for f in FOLDER.glob("*.part"):
            if time.time() - f.stat().st_mtime > 600:
                f.unlink(missing_ok=True)
    except OSError:
        pass


# ---- the corner --------------------------------------------------------------------------------

def corner(height: int) -> str:
    """The channel's own mark for the corner of the picture: a little snow globe and its name, in see-through white."""
    f = FOLDER / f"corner-{height}.png"
    if f.exists():
        return str(f)
    FOLDER.mkdir(parents=True, exist_ok=True)
    uk = height / 720 * K
    im = _new(240 * uk, 66 * uk)
    d, w = ImageDraw.Draw(im), (255, 255, 255, 255)
    d.ellipse((4 * uk, 3 * uk, 50 * uk, 49 * uk), outline=w, width=round(2.6 * uk))
    d.polygon([(13 * uk, 47 * uk), (41 * uk, 47 * uk), (47 * uk, 61 * uk), (7 * uk, 61 * uk)], fill=w)
    for k in range(3):
        half, y = (12 - 2.8 * k) * uk, (40 - 8 * k) * uk
        d.polygon([(27 * uk - half, y), (27 * uk + half, y), (27 * uk, y - 12 * uk)], fill=w)
    for x, y in ((14, 18), (39, 22), (18, 30), (36, 12)):
        d.ellipse(((x - 1.5) * uk, (y - 1.5) * uk, (x + 1.5) * uk, (y + 1.5) * uk), fill=w)
    big, small = images._font(round(25 * uk), "fun"), images._font(round(14.5 * uk), "sans")
    d.text((57 * uk, 9 * uk), "Christmas", font=big, fill=w)
    x = 59 * uk
    for c in "CHANNEL":
        d.text((x, 39 * uk), c, font=small, fill=w)
        x += small.getlength(c) + 4.6 * uk
    im = _down(_glow(im, (0, 0, 20), 2.4 * uk, 150, 0, 1 * uk))
    im.putalpha(im.getchannel("A").point(lambda v: v * 62 // 100))
    im = im.crop(im.getbbox())
    tmp = FOLDER / f".corner.{os.getpid()}.png"
    im.save(tmp)
    os.replace(tmp, f)
    return str(f)


if __name__ == "__main__":  # python -m app.xmaslook <ffmpeg>, with what to make on stdin
    render(json.loads(sys.stdin.buffer.read().decode()), sys.argv[1])
