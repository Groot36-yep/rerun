"""The Christmas Channel's own on-air look: "Up next", "Stay tuned" and "Tonight at 8", and its mark in the corner.

There are four looks (xmasstyles.py), made of things rather than shapes: wrapping paper, a snapshot, cut paper, a photograph
of lights. They take turns. The photographs are yours (Holidays page; kept in Rerun's data folder, nowhere else).

Each "Up next" is made beforehand, as a short clip, by a process of its own at low priority (see `prepare`): laying a clip
over a show costs a stream almost nothing, and nothing in it can hold the stream up. One that isn't ready in time is shown
as a still picture.
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

from . import images, quiet
from .ffmpeg import FPS
from .xmaskit import G, W, blank, ink, photos, pt, put
from .xmasstyles import STYLES, countdown
from .xmastunes import TUNES

log = logging.getLogger("rerun.xmaslook")

V = 4
TV = 6              # goes up when the music channel's looks (xmastunes.py) are drawn differently
LEN = 11.0          # seconds, start to finish
FOLDER = images.BUG_DIR / "anim" / f"xmas{V}"
KEEP = 250          # clips kept on disk (a few megabytes each); the ones not used for longest go first
DEFAULT = list(STYLES)


def on(ch: dict) -> bool:
    """Whether a channel has this look: a Christmas channel of your own (25 Days has ABC Family's), unless it's off."""
    return ch.get("season") == "christmas" and not ch.get("plan") and ch.get("xlook", True) and not tuned(ch)


def tuned(ch: dict) -> bool:
    """The Christmas music channel: it says what's playing instead (xmastunes.py)."""
    return (ch.get("auto_key") or (ch.get("quick") or {}).get("key")) == "music:christmas"


def turns(cfg: dict | None) -> list[str]:
    """The looks that take turns: the ones you've left on."""
    chosen = (cfg or {}).get("xmas_styles")
    return [s for s in STYLES if chosen is None or s in chosen] or DEFAULT


def _n(text: str) -> int:
    return int(hashlib.sha1(text.encode()).hexdigest(), 16)


def choose(title: str, before: str, allowed: list[str]) -> str:
    """Which look a title gets: always the same one, unless what's on now was announced in it too."""
    a = allowed[_n(title) % len(allowed)]
    if len(allowed) > 1 and before and allowed[_n(before) % len(allowed)] == a:
        a = allowed[(_n(title) + 1 + _n(title + before) % (len(allowed) - 1)) % len(allowed)]
    return a


def spec(title: str, label: str, height: int, t: float, character: str | None = None, length: float = LEN, *, style: str = "",
         before: str = "", allowed: list[str] | None = None, photo: str = "", src: str = "", dur: float = 0.0) -> dict:
    """What one clip is made from. The same things make the same clip, so it's only made once. `photo`: one of your
    photographs by name (otherwise a different one from show to show); `src`: the next show's own file, for a snapshot
    from it."""
    style = style if style in STYLES else choose(title, before, allowed or DEFAULT)
    have = photos()
    pick = next((f for f in have if f.name == photo), None)
    if pick is None and have:
        pick = have[_n(f"{title}:{label}") % len(have)]
    if style != "snapshot" or not (src and os.path.isfile(src)):
        src, dur = "", 0.0
    pv = f"{pick.name}:{pick.stat().st_mtime_ns}" if pick else ""
    cv = f"{character}:{int(os.path.getmtime(character))}" if character and os.path.isfile(character) else ""
    length = round(length * 2) / 2  # to the half second, so nearly the same length is the same clip
    day = time.strftime("%j", time.localtime(t)) if style == "snapshot" else ""  # it has the date on it
    key = hashlib.sha1(f"{V}:{style}:{title}:{label}:{height}:{countdown(t)}:{day}:{cv}:{pv}:{src}:{length}".encode()).hexdigest()[:18]
    return {"key": key, "style": style, "title": title, "label": label, "height": height, "t": t, "character": character if cv else None,
            "photo": str(pick) if pick else "", "src": src, "dur": dur, "len": length, "fps": 30,
            "W": round(W * height / 720) // 2 * 2, "G": round(G * height / 720) // 2 * 2,
            "file": str(FOLDER / f"{key}.mp4"), "still": str(FOLDER / f"{key}.png")}


def tune(song: dict, height: int, t: float, length: float, before: str = "", again: bool = False) -> dict:
    """The clip that says what a song is: the same look at its start and its end, and not the one the song before had."""
    title, by = song.get("title") or "", song.get("artist") or ""
    names = list(TUNES)
    style = choose(f"{by}|{title}", before, names)
    length = round(length * 2) / 2
    year = int(song.get("year") or 0)
    key = hashlib.sha1(f"{V}:tune{TV}:{style}:{title}:{by}:{year}:{height}:{length}".encode()).hexdigest()[:18]
    return {"key": key, "style": style, "title": title, "label": by, "year": year, "height": height, "t": t, "character": None, "photo": "",
            "src": "", "dur": 0.0, "len": length, "fps": 30, "W": round(W * height / 720) // 2 * 2, "G": round(G * height / 720) // 2 * 2,
            "file": str(FOLDER / f"{key}.mp4"), "still": str(FOLDER / f"{key}.png")}


def anim(sp: dict, t0: float) -> dict:
    """The entry for FFmpeg.media_cmd's "anims"."""
    return {"kind": "xmas", "file": sp["file"], "W": sp["W"], "G": sp["G"], "t0": t0, "len": sp["len"]}


# ---- making a clip (in a process of its own) ---------------------------------------------------

def picture_from(src: str, dur: float, ffmpeg: str) -> Image.Image | None:
    """A moment from a show, for a snapshot of it: of a few looked at, the one with the most in it (not a fade, a black
    or a blur)."""
    best, score = None, 8.0
    for part in (0.22, 0.37, 0.51, 0.64):
        try:
            r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-ss", f"{max(0.0, dur * part):.2f}", "-i", "file:" + src, "-an", "-sn",
                                "-frames:v", "1", "-vf", "scale=640:-2", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=25)
            im = Image.open(io.BytesIO(r.stdout)).convert("RGB")
        except Exception:
            continue
        grey = im.convert("L")
        st = ImageStat.Stat(grey)
        edges = ImageStat.Stat(grey.filter(ImageFilter.FIND_EDGES)).mean[0]
        s = st.stddev[0] + edges * 1.5 - (40 if st.mean[0] < 34 or st.mean[0] > 225 else 0)
        if s > score:
            best, score = im, s
    return best


def _save(im: Image.Image, f: Path):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.stem}.{os.getpid()}.png")
    im.save(tmp)
    os.replace(tmp, f)


def render(sp: dict, ffmpeg: str) -> str:
    """Make a clip: every frame drawn here and piped to ffmpeg, its picture above and how solid it is below. The still
    version comes first, so there's something to show if the clip isn't finished in time."""
    FOLDER.mkdir(parents=True, exist_ok=True)
    w, h, L = sp["W"], sp["G"], sp["len"]
    job = {k: sp[k] for k in ("title", "label", "t", "character", "photo")}
    if sp.get("src"):
        got = picture_from(sp["src"], float(sp.get("dur") or 1200), ffmpeg)
        if got:
            buf = io.BytesIO()
            got.save(buf, "PNG")
            job["picture"] = io.BytesIO(buf.getvalue())
    job["year"] = sp.get("year") or 0
    style = {**STYLES, **TUNES}[sp["style"]](job)
    size = lambda im: im if im.size == (w, h) else im.resize((w, h), Image.LANCZOS)  # noqa: E731
    if sp.get("still"):
        _save(size(style.frame(style.tick(L * style.MID, L), L)), Path(sp["still"]))
        if sp.get("only") == "still":
            return sp["still"]
    tmp = sp["file"] + f".{os.getpid()}.part"
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h * 2}", "-r", FPS, "-i", "-",      # (the stream's own rate: at 30 a frame would be dropped now and then)
          
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-bf", "0", "-g", "30", "-threads", "2", "-pix_fmt", "yuv420p", "-f", "mp4", tmp]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    tv_y = [round(16 + v * 219 / 255) for v in range(256)]          # the picture in TV range, like the show under it;
    tv_c = [round(128 + (v - 128) * 224 / 255) for v in range(256)]  # how solid it is exactly as it is, 0 to 255
    plain = bytes([128]) * (w * h // 4)
    data = last = None
    try:
        for i in range(round(L * 30000 / 1001)):
            t = style.tick(i * 1001 / 30000, L)
            if data is None or t != last:
                last = t
                strip = size(style.shown(t, L))
                a = strip.getchannel("A")
                y, cb, cr = strip.convert("RGB").convert("YCbCr").split()
                half = [c.resize((w // 2, h // 2), Image.BOX).point(tv_c).tobytes() for c in (cb, cr)]
                data = b"".join((y.point(tv_y).tobytes(), a.tobytes(), half[0], plain, half[1], plain))
            proc.stdin.write(data)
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


# ---- getting them made, from the server --------------------------------------------------------

_making: dict[str, asyncio.Task] = {}
_one: asyncio.Semaphore | None = None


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
            _out, err = await asyncio.wait_for(proc.communicate(json.dumps(sp).encode()), 240)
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


def still_file(sp: dict) -> str | None:
    """The still version, as a picture to lay over a show, if that much is made. (It's never drawn here: it's work.)"""
    return sp["still"] if os.path.isfile(sp["still"]) else None


async def make_still(sp: dict, ffmpeg: str) -> str | None:
    """Just the still version, made if it has to be (for the page)."""
    if not still_file(sp):
        try:
            await _make({**sp, "only": "still"}, ffmpeg)
        except Exception as e:
            log.info("Couldn't draw the Christmas look (%s)", e)
    return still_file(sp)


def tidy():
    try:
        files = sorted((f for f in FOLDER.iterdir() if f.suffix in (".mp4", ".png") and not f.name.startswith("corner")),
                       key=lambda f: f.stat().st_mtime)
        for f in files[:max(0, len(files) - KEEP)]:
            f.unlink(missing_ok=True)
        for f in FOLDER.glob("*.part"):
            if time.time() - f.stat().st_mtime > 600:
                f.unlink(missing_ok=True)
    except OSError:
        pass


# ---- the corner --------------------------------------------------------------------------------

def corner(height: int, second: str = "Channel") -> str:
    """The channel's own mark for the corner of the picture: its name, in see-through ink."""
    f = FOLDER / f"corner-{height}{'' if second == 'Channel' else '-' + second}.png"
    if f.exists():
        return str(f)
    a, b = (ink(x, 27, (255, 248, 230), rough=0.2) for x in ("Christmas", second))
    pad = 10
    im = blank(max(a.width, b.width) + pad * 2, a.height + 27 + pad * 2)
    put(im, a, pad, pad)
    put(im, b, pad, pad + 26)
    shade = Image.new("RGBA", im.size, (10, 8, 4, 0))
    shade.putalpha(pt(im.getchannel("A").filter(ImageFilter.GaussianBlur(2.4)), lambda v: v * 0.6))
    shade.alpha_composite(im)
    shade.putalpha(pt(shade.getchannel("A"), lambda v: v * 0.62))
    k = height / 720
    if k != 1:
        shade = shade.resize((max(1, round(shade.width * k)), max(1, round(shade.height * k))), Image.LANCZOS)
    _save(shade, f)
    return str(f)


if __name__ == "__main__":  # python -m app.xmaslook <ffmpeg>, with what to make on stdin
    render(json.loads(sys.stdin.buffer.read().decode()), sys.argv[1])
