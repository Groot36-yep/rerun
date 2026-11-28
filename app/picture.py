"""Checking each commercial's picture levels, so blown-out ones are shown right.

TV pictures keep black at 16 and white at 235 ("limited range"). Many tapes were captured with black at 0
and white at 255 instead ("full range", common with VHS capture cards that record MJPEG), often without
saying so in the file, or captured too hot (whites pushed past 235). Shown as TV pictures, the darks
crush to black and the whites blow out. A file that says it's full range (yuvj, or tagged "pc") is
converted by its tag (see FFmpeg.media_cmd); for the rest, a few frames of each commercial are measured
once, while nobody's watching: black below 8 or white above 248 in a couple of them, and that clip's own
black and white are brought to TV black and white when it plays (only what's out of range moves).
"""
from __future__ import annotations

import asyncio
import logging
import re
import subprocess
import time

from .store import DATA_DIR, atomic_write_json, read_json

log = logging.getLogger("rerun.picture")

LEVELS = DATA_DIR / "picture_levels.json"  # {clip id: {"k": key, "full": bool, "lo": int, "hi": int}}
V = 2  # 2: each clip's own black and white points (1 only said full range or not)


def judge(frames: list[tuple[float, float]]) -> bool:
    """Out of TV range, from (10th, 90th percentile of brightness) of some frames: a TV picture never has a
    tenth of its pixels below 8 (black is 16) or above 248 (white is 235). Either it was captured full
    range (black 0, white 255), or too hot (whites past 235, blown out)."""
    hits = sum(1 for lo, hi in frames if lo <= 8 or hi >= 248)
    return hits >= 2 or (hits == 1 and len(frames) <= 3)


def points(frames: list[tuple[float, float]]) -> tuple[int, int]:
    """(black, white) to bring to TV black and white: the darkest and brightest the clip really goes, but
    never moving a black that's already at or above 16 or a white at or below 235 (a hot capture's whites
    come down; its blacks stay put)."""
    lo = min(lo for lo, _ in frames)
    hi = max(hi for _, hi in frames)
    return int(min(lo, 16)), int(max(hi, 235))


def measure(ffmpeg: str, path: str, start: float, dur: float) -> list[tuple[float, float]]:
    """(YLOW, YHIGH) of the key frames in a clip (key frames only: quick to decode)."""
    a, span = start + min(1.0, dur * 0.1), max(1.0, dur * 0.85)
    cmd = [ffmpeg, "-hide_banner", "-nostdin", "-skip_frame", "nokey", "-ss", f"{a:.2f}", "-i", "file:" + path,
           "-t", f"{span:.2f}", "-map", "0:v:0", "-vf", "scale=320:-2:flags=neighbor,signalstats,metadata=mode=print",
           "-frames:v", "24", "-f", "null", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    lows = [float(x) for x in re.findall(r"lavfi\.signalstats\.YLOW=([\d.]+)", r.stderr)]
    highs = [float(x) for x in re.findall(r"lavfi\.signalstats\.YHIGH=([\d.]+)", r.stderr)]
    return list(zip(lows, highs))


class PictureCheck:
    def __init__(self, app):
        self.app = app
        self.levels: dict[str, dict] = read_json(LEVELS, {})
        self.task: asyncio.Task | None = None

    @staticmethod
    def _key(f: dict) -> str:
        return f"{V}:{f.get('file')}:{f.get('in', 0)}:{round(float(f.get('dur') or 0), 1)}"

    def fix_for(self, clip_id: str) -> tuple[int, int] | None:
        """(black, white) to bring to TV range for a clip measured out of range, else None."""
        rec = self.levels.get(clip_id or "") or {}
        if not rec.get("full") or "b" not in rec:
            return None
        return int(rec["b"]), int(rec["w"])

    def todo(self) -> list[dict]:
        return [f for f in self.app.catalog.all_filler()
                if (self.levels.get(f["id"]) or {}).get("k") != self._key(f)]

    def start(self):
        if self.task and not self.task.done():
            return
        self.task = asyncio.create_task(self._run())

    async def _run(self):
        try:
            todo = self.todo()
            if not todo:
                return
            log.info("Checking the picture levels of %s commercials (while nobody's watching)", len(todo))
            last_save, found = time.time(), 0
            listener = getattr(self.app, "listener", None)
            for f in todo:
                while listener and listener._watching():  # never while anyone's watching
                    await asyncio.sleep(30)
                src = self.app.local_path(f.get("file") or "")
                if not src:
                    continue
                frames = await asyncio.to_thread(measure, self.app.ffmpeg.ffmpeg, src, float(f.get("in") or 0),
                                                 float(f.get("dur") or 0))
                if not frames:
                    continue
                full = judge(frames)
                found += full
                b, w = points(frames)
                self.levels[f["id"]] = {"k": self._key(f), "full": full, "b": b, "w": w,
                                        "lo": round(min(lo for lo, _ in frames)), "hi": round(max(hi for _, hi in frames))}
                if time.time() - last_save > 30:
                    await asyncio.to_thread(atomic_write_json, LEVELS, self.levels)
                    last_save = time.time()
            ids = {f["id"] for f in self.app.catalog.all_filler()}
            self.levels = {k: v for k, v in self.levels.items() if k in ids}
            await asyncio.to_thread(atomic_write_json, LEVELS, self.levels)
            log.info("Picture levels checked: %s commercials were captured too bright or in full range and are "
                     "brought to TV levels when they play", found)
        except Exception:
            log.exception("Checking picture levels failed")
