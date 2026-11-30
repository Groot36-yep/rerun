"""MTV as it looked in the early 2000s: the credits over the videos, and the tag in the corner.

Measured off recordings of MTV from July 29-30 and December 27, 2001, frame by frame (positions as shares of
the picture, times in seconds):

  * Credits: five lines at the bottom left, in a heavy geometric face (Kabel), white with a hard black shadow
    down and to the right: the artist, the song in quotes, the album, the label and "Director: ...". They cut
    on 7 s into the video and off 5 s later (no fade), and again from 9 s to 4.4 s before it ends.
  * The tag: a blue box at the bottom right with the logo in white, all through the video.

Kabel isn't free, so the lettering is the nearest free face Rerun has, set to the widths measured. Put your
own copy of the font in the data folder as bugs/custom/credits.ttf (or .otf) and it's used instead.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import time

from PIL import Image, ImageChops, ImageDraw, ImageFont

from . import images

log = logging.getLogger("rerun.mtv")

V = 1
PLAN = 1   # goes up when MTV's schedule is put together differently: only MTV is planned again
START, END = (7.0, 12.0), (9.0, 4.4)   # from the start of the video; before its end
LEFT, FIRST, STEP, CAP = 0.09, 0.685, 0.0555, 0.040   # left edge (of the width), first baseline, line spacing, capitals (of the height)
WIDTH = 4 / 3                          # what the widths were measured on
MAX_LINE = 0.80                        # a line longer than this share of the width is narrowed to it
TAG = (0.759, 0.847, 0.151, 0.077)     # left, top, width, height
BLUE = (42, 87, 181)
LOGO = "commons:MTV_1981_logo_(no_outline).svg"
YEAR = 2001                            # bumpers and commercials from around here suit it best


def is_mtv(auto_key: str) -> bool:
    """MTV's own channel, or the one made from your music videos."""
    return auto_key in ("network:MTV", "music:all")


def is_video(m: dict | None) -> bool:
    return bool(m and m.get("artist") and not m.get("show") and m.get("title"))


def lines(m: dict) -> list[str]:
    """What the credits say. What isn't known is left out, as it was when MTV didn't have it."""
    out = [m.get("artist") or "", f'"{m["title"].strip()}"' if m.get("title") else "", m.get("album") or "", m.get("label") or "",
           f"Director: {m['director']}" if m.get("director") else ""]
    return [" ".join(x.split()) for x in out if x.strip()]


def windows(length: float) -> list[tuple[float, float]]:
    """When the credits are up, in seconds of a video `length` long."""
    out = []
    if length >= START[1] + 3:
        out.append(START)
    if length >= START[1] + END[0] + 20:  # long enough that they aren't just up
        out.append((length - END[0], length - END[1]))
    return out


def _face(size: int):
    for ext in ("ttf", "otf"):
        p = images.BUG_DIR / "custom" / f"credits.{ext}"
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size), str(p), int(p.stat().st_mtime)
            except OSError:
                log.warning("Couldn't use the font %s", p)
    return images._font(size), "", 0


# how wide some real lines were, as shares of the picture's width: sets how wide the stand-in face is drawn
_MEASURED = (("Ludacris featuring Nate Dogg", 0.515), ("Disturbing Tha Peace/Def Jam", 0.529), ("Director: Marc Klasfeld", 0.400))


def _caps(font) -> float:
    box = font.getbbox("HED")
    return box[3] - box[1]


def credits(text: list[str], height: int) -> str:
    """The credits as a picture for a video `height` lines tall, made once and kept. It covers the picture
    from its left edge at FIRST - CAP down; where it goes is worked out in place()."""
    k = 3  # drawn bigger and shrunk: smooth edges
    H = height * k
    probe, name, when = _face(200)
    size = max(8, round(200 * CAP * H / _caps(probe)))
    font, _n, _w = _face(size)
    key = hashlib.sha1(f"cr{V}:{height}:{name}:{when}:{'|'.join(text)}".encode()).hexdigest()[:16]
    path = images.BUG_DIR / "mtv" / f"{key}.png"
    if path.exists():
        return str(path)
    W = H * WIDTH
    heavier = 0 if name else max(1, round(H * 0.0012))   # the real face is a little heavier than the stand-in
    natural = sum(font.getlength(t) + 2 * heavier for t, _ in _MEASURED) / sum(w * W for _, w in _MEASURED)
    squeeze = 1.0 if name else 1 / natural
    shadow = max(1, round(H * 0.0052))
    rows = []
    for t in text[:6]:
        x0, y0, x1, y1 = font.getbbox(t, stroke_width=heavier)
        pic = Image.new("L", (max(1, x1 - x0 + 8), size * 2), 0)
        ImageDraw.Draw(pic).text((4 - x0, size * 1.4), t, font=font, fill=255, stroke_width=heavier, anchor="ls")
        w = max(1, round(min(pic.width * squeeze, MAX_LINE * W)))
        rows.append(pic.resize((w, pic.height), Image.LANCZOS))
    top = round((FIRST - CAP * 1.6) * H)
    out = Image.new("RGBA", (max(r.width for r in rows) + shadow + 4, round(STEP * H * (len(rows) - 1) + CAP * H * 2.6)), (0, 0, 0, 0))
    base = [round((FIRST + STEP * i) * H) - top for i in range(len(rows))]
    for r, b in zip(rows, base):
        at = round(b - size * 1.4)
        dark = Image.new("L", out.size, 0)
        for d in range(1, shadow + 1):  # a solid edge, not a soft one
            dark.paste(ImageChops.lighter(dark.crop((d, at + d, d + r.width, at + d + r.height)), r), (d, at + d))
        out.paste((0, 0, 0, 255), (0, 0), dark)
        out.paste((240, 240, 240, 255), (0, at), r)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.resize((max(1, round(out.width / k)), max(1, round(out.height / k))), Image.LANCZOS).save(path)
    return str(path)


def place() -> tuple[float, float]:
    """Where the credits' picture goes: (x of the width, y of the height)."""
    return LEFT, FIRST - CAP * 1.6


def _white(logo: Image.Image) -> Image.Image:
    """The 1981 logo as it was on the tag: the M, its name under it in white, its side a shade darker, and the
    TV cut out (the tag shows through)."""
    logo = logo.convert("RGBA")
    out = Image.new("RGBA", logo.size, (0, 0, 0, 0))
    src, dst = logo.load(), out.load()
    for y in range(logo.height):
        for x in range(logo.width):
            r, g, b, a = src[x, y]
            if a < 8:
                continue
            if r > 150 and g < 110 and b < 110:      # the red TV
                continue
            if b > 110 and r < 110:                  # the M's side
                dst[x, y] = (176, 192, 226, a)
            else:                                    # the M, and MUSIC TELEVISION
                dst[x, y] = (246, 248, 252, a)
    return out


def tag(raw: bytes, height: int) -> str:
    """The blue tag for a picture `height` lines tall, made once and kept."""
    key = hashlib.sha1(raw + f"tag{V}:{height}".encode()).hexdigest()[:16]
    path = images.BUG_DIR / "mtv" / f"tag-{key}.png"
    if path.exists():
        return str(path)
    w, h = round(TAG[2] * height * WIDTH), round(TAG[3] * height)
    k = 4
    box = Image.new("RGBA", (w * k, h * k), (*BLUE, 235))
    logo = images._trim(_white(Image.open(io.BytesIO(raw))))
    s = h * k * 0.76 / logo.height
    logo = logo.resize((max(1, round(logo.width * s)), max(1, round(logo.height * s))), Image.LANCZOS)
    box.alpha_composite(logo, ((box.width - logo.width) // 2, (box.height - logo.height) // 2))
    path.parent.mkdir(parents=True, exist_ok=True)
    box.resize((w, h), Image.LANCZOS).save(path)
    return str(path)


_raw: dict[str, bytes] = {}
_tried = [0.0]


async def corner(height: int, online: bool) -> str | None:
    """The tag, or None when the logo can't be had (it's asked for at most once an hour)."""
    folder = images.BUG_DIR / "mtv"
    kept = folder / "logo.png"
    if "logo" not in _raw:
        if kept.is_file():
            _raw["logo"] = kept.read_bytes()
        elif online and (not _tried[0] or time.monotonic() - _tried[0] > 3600):
            _tried[0] = time.monotonic()
            got = await images.official_logo(LOGO)
            if got:
                folder.mkdir(parents=True, exist_ok=True)
                kept.write_bytes(got)
                _raw["logo"] = got
    if "logo" not in _raw:
        return None
    return await asyncio.to_thread(tag, _raw["logo"], height)


def tag_place() -> tuple[float, float]:
    """The tag's distance from the picture's right and bottom edges, as shares of its width and height."""
    return 1 - TAG[0] - TAG[2], 1 - TAG[1] - TAG[3]

