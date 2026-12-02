"""Where a song is in a video of it, found by listening to both.

Each is turned into a picture of its sound (how loud it is, pitch by pitch, over time), and the song's is slid along the video's
until they match. It's done a stretch at a time: if every stretch is found on one straight line, it's the same recording all
the way, and the slope of the line says whether the video runs a little fast or slow. Nothing but ffmpeg is needed.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from array import array

BANDS = 16
COARSE, FINE = 8, 40        # columns a second
STRETCH = 16.0              # seconds of the song listened for at a time
SURE = 0.42                 # how alike a stretch has to be (1: the same; anything else, however alike, is under 0.3)


def seconds(ffprobe: str, path: str) -> float:
    r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
    return float(r.stdout.strip())


def picture(ffmpeg: str, path: str, fps: int, length: float) -> list[list[float]]:
    """One row a band: how loud it is there, `fps` times a second, evened out so how loud the whole thing is doesn't matter."""
    hz = [110 * 2 ** (i * 4.9 / (BANDS - 1)) for i in range(BANDS)]         # a few to the octave, from A2 up to where voices end
    graph = [f"[0:a:0]aformat=channel_layouts=mono,aresample=8000,asplit={BANDS}" + "".join(f"[i{i}]" for i in range(BANDS))]
    for i, f in enumerate(hz):
        graph.append(f"[i{i}]bandpass=f={f:.1f}:width_type=q:w=5,aeval=abs(val(0)):c=same,lowpass=f={fps * 0.4:.1f},aresample=1000,aformat=sample_fmts=flt:channel_layouts=mono[o{i}]")
    graph.append("".join(f"[o{i}]" for i in range(BANDS)) + f"amerge=inputs={BANDS}[m]")
    r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", path, "-filter_complex", ";".join(graph), "-map", "[m]", "-t", f"{length:.3f}", "-f", "f32le", "-c:a", "pcm_f32le", "-"],
                       capture_output=True, timeout=600)
    got = array("f")
    got.frombytes(r.stdout[:len(r.stdout) // (4 * BANDS) * 4 * BANDS])
    if sys.byteorder == "big":
        got.byteswap()
    n = len(got) // BANDS * fps // 1000
    if r.returncode != 0 or n < fps * 4:
        raise ValueError("it has no sound that can be read")
    at = [min(len(got) // BANDS - 1, int(k * 1000 / fps)) for k in range(n)]
    rows: list[list[float]] = []
    for b in range(BANDS):
        band = [math.log(1e-4 + max(0.0, got[k * BANDS + b])) for k in at]
        k, acc, pre = fps, 0.0, [0.0]     # take away how loud it's been around there: what's left is the notes
        for v in band:
            acc += v
            pre.append(acc)
        rows.append([v - (pre[min(n, i + k + 1)] - pre[max(0, i - k)]) / (min(n, i + k + 1) - max(0, i - k)) for i, v in enumerate(band)])
    return rows


def stretched(rows: list[list[float]], rate: float) -> list[list[float]]:
    """The same, as if it were played so it takes `rate` times as long."""
    if abs(rate - 1) < 1e-6:
        return rows
    n = len(rows[0])
    m = int(n * rate)
    idx = [(min(n - 2, int(k / rate)), k / rate) for k in range(m)]
    return [[r[a] + (r[a + 1] - r[a]) * (x - a) for a, x in idx] for r in rows]


def _unit(rows: list[list[float]], a: int, b: int) -> list[list[float]]:
    out = []
    for r in rows:
        s = r[a:b]
        m = sum(s) / len(s)
        s = [v - m for v in s]
        out.append(s)
    e = math.sqrt(sum(v * v for s in out for v in s)) or 1.0
    return [[v / e for v in s] for s in out]


def _score(piece: list[list[float]], rows: list[list[float]], pre: list[list[float]], at: int) -> float:
    n = len(piece[0])
    dot = e = 0.0
    for p, r, q in zip(piece, rows, pre):
        dot += sum(map(float.__mul__, p, r[at:at + n]))
        e += q[at + n] - q[at]
    return dot / math.sqrt(e) if e > 1e-6 else 0.0


def _squares(rows: list[list[float]]) -> list[list[float]]:
    out = []
    for r in rows:
        acc, p = 0.0, [0.0]
        for v in r:
            acc += v * v
            p.append(acc)
        out.append(p)
    return out


def find(song: list[list[float]], video: list[list[float]], fps: int, near: list[tuple[float, float]] | None = None, spots: list[float] | None = None) -> list[tuple[float, float, float]]:
    """[(how far into the song, where that is in the video, how alike)], a stretch at a time. `near`: only looked for around there."""
    n, ns, nv = round(STRETCH * fps), len(song[0]), len(video[0])
    pre, out = _squares(video), []
    length = ns / fps
    spots = spots if spots is not None else [STRETCH * 0.5 * i for i in range(int((length - STRETCH) / (STRETCH * 0.5)) + 1)] if length > STRETCH else [0.0]
    for i, t in enumerate(spots):
        a = round(t * fps)
        n_ = min(n, ns - a, nv)
        if n_ < fps * 4:
            continue
        piece = _unit(song, a, a + n_)
        if near:
            c = round(near[i][1] * fps)
            places = range(max(0, c - fps // 2), min(nv - n_, c + fps // 2) + 1)
        else:
            places = range(0, nv - n_ + 1)
        best = max(((_score(piece, video, pre, at), at) for at in places), default=(0.0, 0))
        out.append((t, best[1] / fps, best[0]))
    return out


def line(hits: list[tuple[float, float, float]]) -> dict | None:
    """The straight line most of the stretches are on: {"at": where the song starts in the video, "rate": seconds of video to one of
    song, "share": how much of the song is on it, "like": how alike it is}."""
    good = [h for h in hits if h[2] >= SURE]
    if not good:
        return None
    best: list = []
    for t0, v0, _s in good:         # every pair of them, as a guess at the line
        for t1, v1, _s1 in good:
            if t1 - t0 < STRETCH * 2 and len(good) > 1 and t1 != t0:
                continue
            rate = (v1 - v0) / (t1 - t0) if t1 != t0 else 1.0
            if not 0.93 <= rate <= 1.07:
                continue
            on = [h for h in good if abs(h[1] - (v0 + (h[0] - t0) * rate)) < 0.30]
            if len(on) > len(best):
                best = on
    if not best:
        return None
    mt, mv = sum(h[0] for h in best) / len(best), sum(h[1] for h in best) / len(best)
    den = sum((h[0] - mt) ** 2 for h in best)
    rate = sum((h[0] - mt) * (h[1] - mv) for h in best) / den if den > STRETCH * STRETCH else 1.0
    return {"at": mv - mt * rate, "rate": rate, "share": len(best) / len(hits), "like": sum(h[2] for h in best) / len(best)}


def align(ffmpeg: str, ffprobe: str, song: str, video: str, tell=lambda s: None) -> dict:
    """{"at", "rate", "share", "like", "song": its length, "video": its length}, or {"why"} if it isn't in there."""
    ls, lv = seconds(ffprobe, song), seconds(ffprobe, video)
    if not 5 < ls < 1800 or not 5 < lv < 3600:
        return {"why": "one of them is too long or too short"}
    tell("listening")
    a, b = picture(ffmpeg, song, COARSE, ls), picture(ffmpeg, video, COARSE, lv)
    rough, speed = None, 1.0
    for sp in (1.0, 0.96, 1.0417, 0.98, 1.02):      # (a film shown at television's speed is 4% fast; tapes run a little off)
        got = line(find(stretched(a, sp), b, COARSE))
        if got and (not rough or got["share"] * got["like"] > rough["share"] * rough["like"]):
            rough, speed = got, sp
        if rough and rough["share"] >= 0.7 and rough["like"] > 0.6:
            break
    if not rough or rough["share"] < 0.3:
        return {"why": "your song isn't in it, or it's a different recording", "differ": True}
    tell("lining it up")
    speed *= rough["rate"]
    a, b = stretched(picture(ffmpeg, song, FINE, ls), speed), picture(ffmpeg, video, FINE, lv)
    L = ls * speed
    step = max(STRETCH * 0.5, (L - STRETCH) / 12)
    spots = [i * step for i in range(13) if i * step <= L - min(STRETCH, L)] or [0.0]
    spots = [t for t in spots if 0 <= rough["at"] + t <= lv]
    hits = find(a, b, FINE, [(t, rough["at"] + t) for t in spots], spots)
    fine = line(hits) or {**rough, "rate": 1.0}
    fine["rate"] *= speed
    if abs(fine["rate"] - 1) * ls < 0.10:     # (so little nobody'd see it: leave it at the speed it is)
        mid = sorted(v - t for t, v, s_ in hits if s_ >= SURE) or [fine["at"]]
        fine["at"], fine["rate"] = mid[len(mid) // 2], 1.0
    return {**fine, "song": ls, "video": lv}


if __name__ == "__main__":      # python -m app.xmasalign, with what to listen to on stdin: in a process of its own, at low priority
    try:
        j = json.loads(sys.stdin.buffer.read().decode())
        print(json.dumps(align(j["ffmpeg"], j["ffprobe"], j["song"], j["video"])))
    except Exception as e:
        print(json.dumps({"why": str(e)[:200]}))
