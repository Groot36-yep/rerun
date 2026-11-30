"""MTV: the credits and tag as measured, in real rendered video, and how its breaks go. Needs ffmpeg.
Run: python tests/test_mtv.py"""
import asyncio
import os
import random
import subprocess
import sys
import tempfile
import types
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from PIL import Image, ImageDraw  # noqa: E402

from app import archive, channels, images, mtv, streaming  # noqa: E402
from app.catalog import Catalog  # noqa: E402
from app.channels import content_signature, normalize_channel  # noqa: E402
from app.ffmpeg import FFmpeg  # noqa: E402
from app.scheduler import Builder, Playout, tz_offset  # noqa: E402
from app.seasons import DEFAULT_HOLIDAYS  # noqa: E402

BRIGHT = bytes(1 if v > 200 else 0 for v in range(256))
SONG = {"artist": "Ludacris featuring Nate Dogg", "title": "Area Codes", "album": "Def Jam's Rush Hour II Soundtrack",
        "label": "Disturbing Tha Peace/Def Jam", "director": "Marc Klasfeld"}


def logo():
    """A stand-in for the 1981 logo, in its colours."""
    im = Image.new("RGBA", (500, 395), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 430, 330), fill=(255, 200, 0, 255))
    d.rectangle((430, 0, 470, 330), fill=(0, 140, 190, 255))
    d.rectangle((200, 60, 480, 250), fill=(240, 40, 60, 255))
    d.rectangle((0, 350, 430, 390), fill=(0, 0, 0, 255))
    return images._png(im)


def check_words():
    assert mtv.lines(SONG) == ["Ludacris featuring Nate Dogg", '"Area Codes"', "Def Jam's Rush Hour II Soundtrack",
                               "Disturbing Tha Peace/Def Jam", "Director: Marc Klasfeld"]
    assert mtv.lines({"artist": "A", "title": " B  C "}) == ["A", '"B C"']
    assert mtv.windows(209) == [(7.0, 12.0), (200.0, 204.6)]
    assert mtv.windows(30) == [(7.0, 12.0)] and mtv.windows(10) == [], "a short one has no room for both"
    assert mtv.is_video({"artist": "A", "title": "B"}) and not mtv.is_video({"artist": "A", "title": "B", "show": "s"}) and not mtv.is_video(None)
    assert [mtv.is_mtv(k) for k in ("network:MTV", "music:all", "music:1990", "network:MTV2", "")] == [True, True, False, False, False]
    print("words: OK")


def check_geometry():
    """The credits drawn at the size of the frame they were measured on, held against its measurements."""
    im = Image.open(mtv.credits(mtv.lines(SONG), 600)).convert("RGBA")
    ox, oy = round(mtv.place()[0] * 800), round(mtv.place()[1] * 600)
    seen = Image.new("RGBA", im.size, (96, 120, 132, 255))  # as it's seen: over a picture
    seen.alpha_composite(im)
    white = seen.getchannel("R").point(lambda v: 255 if v > 180 else 0)
    black = seen.getchannel("R").point(lambda v: 255 if v < 45 else 0)
    ends, n = [], 0
    for base, right in ((411, 484), (445, 258), (478, 562), (510, 495), (544, 392)):
        row = white.crop((0, base - oy - 15, im.width, base - oy)).getbbox()
        assert row, f"nothing where line {n + 1} should be"
        ends.append(ox + row[2])
        assert abs(ox + row[0] - 72) <= 8, (n, ox + row[0])
        assert abs(ox + row[2] - right) <= 14, f"line {n + 1} ends at {ox + row[2]}, on MTV at {right}"
        n += 1
    w, b = white.getbbox(), black.getbbox()
    assert b[2] > w[2] and b[3] > w[3] and b[0] > w[0] and b[1] > w[1], f"the shadow should fall down and to the right: {w} {b}"
    assert sum(1 for p in black.getdata() if p) > 2500, "the shadow should be solid black"
    long = Image.open(mtv.credits(["A" * 200, '"B"'], 720))
    assert long.width <= 720 * 4 / 3 * (mtv.MAX_LINE + 0.02), "a long line runs off the picture"
    assert mtv.credits(mtv.lines(SONG), 600) == mtv.credits(mtv.lines(SONG), 600) != mtv.credits(["x"], 600)
    Image.open(mtv.credits(["Björk", '"It\'s Oh So Quiet"', "日本"], 480))
    print(f"credits: OK (lines end at {ends}, on MTV at [484, 258, 562, 495, 392])")


def check_tag():
    im = Image.open(mtv.tag(logo(), 600)).convert("RGBA")
    assert abs(im.width - 121) <= 1 and abs(im.height - 46) <= 1, im.size
    r, g, b, a = im.getpixel((4, 4))
    assert b > 150 > r and a > 200, "the box is blue"
    px = Counter("white" if min(p[:3]) > 220 else "blue" if p[2] > 140 and p[0] < 90 else "other" for p in im.getdata())
    assert px["white"] > 150 and px["blue"] > px["white"], px
    red = sum(1 for p in im.getdata() if p[0] > 150 and p[1] < 100)
    assert not red, "the TV is cut out of it, not red"
    big = Image.open(mtv.tag(logo(), 2400)).convert("RGBA")  # (the stand-in's TV is a block across the M's right half)
    s = big.height * 0.76 / 391
    x, y = round(big.width / 2 - 481 * s / 2 + 320 * s), round(big.height * 0.12 + 150 * s)
    assert big.getpixel((x, y))[2] > 140 and big.getpixel((x, y))[0] < 90, "the tag should show through the TV"
    assert min(big.getpixel((round(big.width / 2 - 481 * s / 2 + 60 * s), y))[:3]) > 220, "and the M is white"
    print("tag: OK")


def grab(path, t):
    out = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-f", "image2", "-c:v", "png", "-"],
                         capture_output=True).stdout
    import io
    return Image.open(io.BytesIO(out)).convert("RGB")


def check_rendered():
    """Through Rerun's own live command, the real picture: the credits cut on and off when they should, and the
    tag stays where MTV's was."""
    d = tempfile.mkdtemp()
    src, out = os.path.join(d, "v.mp4"), os.path.join(d, "o.ts")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=0x506878:s=640x480:r=30:d=42", "-c:v", "libx264", "-preset", "ultrafast", src], check=True)
    ff = FFmpeg()
    ff.detect()
    ff.encoder_status = {"using": "none", "ok": True}
    card = {"file": mtv.credits(mtv.lines(SONG), 720), "x": mtv.place()[0], "y": mtv.place()[1], "times": mtv.windows(42)}
    ov = {"logo": mtv.tag(logo(), 720), "logo_at": mtv.tag_place(), "card": card}
    cmd = ff.media_cmd(src, 0, 41.5, {"resolution": "720p", "video_kbps": 3000}, None, False, overlay=ov)
    with open(out, "wb") as f:
        r = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE, text=True)
    assert r.returncode == 0, r.stderr[-400:]

    # bright lettering in the credits' place (the picture is 960 wide, between side bars), every frame in order
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-vf", "crop=520:200:240:470,format=gray", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    size = 520 * 200
    up = [sum(raw[i * size:(i + 1) * size].translate(BRIGHT)) > 1500 for i in range(len(raw) // size)]
    fps = 30000 / 1001
    cuts = [round(i / fps, 2) for i in range(1, len(up)) if up[i] != up[i - 1]]
    assert len(cuts) == 4 and not up[0], cuts
    for got, want in zip(cuts, (7.0, 12.0, 33.0, 37.6)):
        assert abs(got - want) <= 0.1, f"the credits cut at {cuts}, on MTV at (7, 12, 33, 37.6)"
    for t in (1, 9, 25, 40):
        im = grab(out, t)
        box = [(x, y) for x in range(160, 1120, 4) for y in range(360, 720, 4) if (lambda p: p[2] > 140 and p[0] < 80)(im.getpixel((x, y)))]
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        got = ((min(xs) - 160) / 960, min(ys) / 720, (max(xs) - 160) / 960, max(ys) / 720)
        for a, b in zip(got, (0.759, 0.847, 0.91, 0.924)):
            assert abs(a - b) < 0.012, (t, got)
    print(f"in real video: OK (credits cut on and off at {cuts})")


async def check_overlay():
    """What's asked for at each point of a video, also when a piece starts partway through it."""
    song = {**SONG, "id": "v1", "dur": 209.0}
    cat = types.SimpleNamespace(items={"v1": song, "e1": {"id": "e1", "show": "s", "title": "Ep", "artist": ""}}, shows={"s": {"network": "MTV"}}, artwork=lambda _x: None)
    app = types.SimpleNamespace(catalog=cat, cfg=types.SimpleNamespace(data={"stream": {"resolution": "720p"}, "metadata": {"online_lookups": False}}))
    mgr = types.SimpleNamespace(app=app, ffmpeg=None, trim=lambda: None)
    mtv._raw["logo"] = logo()
    ch = {"id": "c", "name": "MTV", "number": 180, "auto_key": "network:MTV"}
    st = streaming.ChannelStream(mgr, ch)
    item = {"k": "c", "s": 1000.0, "e": 1209.0, "m": "v1", "in": 0, "t": "x"}

    async def at(cursor, end, it=item, c=ch):
        st.cursor = cursor
        p = types.SimpleNamespace(items=[it], blocks=[], block_at=lambda _t: None)
        return await st._overlay(c, p, 0, it, {"s": 1000, "e": 1209, "title": "MTV Music Videos"}, end)
    ov = await at(1000.0, 1209.0)
    assert set(ov) == {"logo", "logo_at", "card"} and ov["card"]["times"] == [(7.0, 12.0), (200.0, 204.6)], ov
    ov = await at(1100.0, 1209.0)
    assert ov["card"]["times"] == [(100.0, 104.6)]
    ov = await at(1009.0, 1209.0)
    assert ov["card"]["times"][0] == (0.0, 3.0), "tuned in while they're up"
    assert "card" not in await at(1050.0, 1100.0) and [tuple(round(x, 1) for x in w) for w in (await at(1000.0, 1010.0))["card"]["times"]] == [(7.0, 12.0)]
    it = {**item, "in": 100.0, "e": 1109.0}
    assert (await at(1000.0, 1109.0, it))["card"]["times"] == [(100.0, 104.6)], "a piece from the middle of the video"
    ov = await at(1000.0, 1209.0, {**item, "m": "e1"})
    assert "card" not in ov and ov["logo"], "an MTV show gets the tag and no credits"
    other = await at(1000.0, 1209.0, item, {**ch, "auto_key": "music:1990"})
    assert not other or ("card" not in other and "logo_at" not in other), "only MTV looks like MTV"
    app.cfg.data["stream"]["screen_bug"] = False
    ov = await at(1000.0, 1209.0)
    assert "logo" not in ov and ov["card"], "with corner logos switched off"
    app.cfg.data["stream"]["screen_bug"] = True
    mtv._raw.clear()
    for f in (images.BUG_DIR / "mtv").glob("logo.png"):
        f.unlink()
    ov = await at(1000.0, 1209.0)
    assert ov["card"], "no logo to be had (offline): the credits are still there"
    print("overlay: OK")


def library(n_ads, n_ids):
    rnd = random.Random(7)
    mv = [{"id": f"v{i}", "title": f"Song {i}", "artist": f"Band {i % 40}", "year": 1990 + i % 20, "dur": rnd.uniform(170, 290), "file": f"/m/mv/{i}.mp4",
           "part": "", "audio": True, "tags": [], "src": "folder:/m/mv"} for i in range(160)]
    ads = [{"id": f"a{i}", "title": f"MTV commercial block, {1998 + i % 9} ({i})", "dur": rnd.choice([15, 30, 30, 30, 60]), "file": f"/m/ads/{i}.mp4", "part": "",
            "audio": True, "tags": ["mtv", "2000s"], "src": "folder:/m/ads"} for i in range(n_ads)]
    ids = [{"id": f"b{i}", "title": f"MTV ID {i}", "dur": rnd.choice([4.5, 5, 8, 10, 12]), "file": f"/m/ids/{i}.mp4", "part": "", "audio": True,
            "tags": ["mtv", "bumper"], "src": "folder:/m/ads"} for i in range(n_ids)]
    return Catalog({"shows": {}, "episodes": {}, "movies": {}, "filler": {"folder:/m/ads": ads + ids}, "music_videos": {"folder:/m/mv": mv}, "networks": {}})


async def chapters(_m):
    return []


async def plan(cat, hours=48, key="music:all", **com):
    ch = normalize_channel({"id": "m", "name": "MTV", "seed": 2, "auto_key": key, "commercials": {"enabled": True, "break_style": "end", **com},
                            "rules": [{"type": "filter", "media": "music_videos"}]})
    p = Playout("m")
    start = 1_800_000_000 - (1_800_000_000 + tz_offset(1_800_000_000)) % 1800
    p.blocks.append({"s": start, "e": start})
    await Builder(ch, cat, p.state, chapters, DEFAULT_HOLIDAYS, {}).extend(p, start + hours * 3600)
    p.blocks = [b for b in p.blocks if b["e"] > b["s"]]
    return p, start


async def check_schedule():
    cat = library(400, 60)
    p, start = await plan(cat)
    ids = {f["id"] for f in cat.all_filler() if "bumper" in f["tags"]}
    for a, b in zip(p.items, p.items[1:]):
        assert abs(a["e"] - b["s"]) < 1e-6, "a gap, or two things at once"
    assert all(b["title"] == "MTV Music Videos" for b in p.blocks)
    runs, between, straight, blank = [], 0, 0, 0
    i = 0
    while i < len(p.items):
        if p.items[i]["k"] == "c":
            i += 1
            continue
        j = i
        while j < len(p.items) and p.items[j]["k"] != "c":
            j += 1
        run = p.items[i:j]
        blank += sum(x["e"] - x["s"] for x in run if x["k"] == "x")
        if 0 < i and j < len(p.items):
            if all(x["m"] in ids for x in run):
                between += 1
            else:
                runs.append(run)
        i = j
    for a, b in zip(p.items, p.items[1:]):
        straight += a["k"] == b["k"] == "c"
    total = p.end - start
    videos = sum(x["e"] - x["s"] for x in p.items if x["k"] == "c")
    assert between >= len(p.blocks) * 0.8, f"an ID between two videos only {between} times in {len(p.blocks)} half hours"
    assert len(runs) >= len(p.blocks) * 1.8, f"{len(runs)} breaks in {len(p.blocks)} half hours"
    assert straight <= len(p.items) * 0.02, f"{straight} videos ran straight into each other"
    assert 0.70 < videos / total < 0.82, f"{videos / total:.0%} of the time is videos"
    assert max(sum(x["e"] - x["s"] for x in r) for r in runs) < 420, "a break that goes on and on"
    bracketed = sum(r[0]["m"] in ids or r[-1]["m"] in ids for r in runs)
    assert bracketed > len(runs) * 0.6, f"only {bracketed} of {len(runs)} breaks have an ID going in or coming out"
    assert blank < total * 0.01, f"{blank:.0f} s of filler card"
    grid = sum(abs((b["s"] + tz_offset(b["s"])) % 1800) < 35 for b in p.blocks)
    assert grid > len(p.blocks) * 0.9, f"only {grid} of {len(p.blocks)} start on the half hour"
    day = [x["m"] for x in p.items if x["k"] == "c" and x["s"] < start + 8 * 3600]
    assert len(set(day)) >= len(day) * 0.95, "the same video twice in a few hours"
    first = Counter(x["m"] for x in p.items if x["m"] in ids)
    assert len(first) > 45 and max(first.values()) < 4 * sum(first.values()) / len(ids), "the same few IDs over and over"
    print(f"schedule: OK ({videos / total:.0%} videos, {len(runs)} breaks and {between} IDs between videos in {len(p.blocks)} half hours, {grid} on the clock)")
    opens = [next(x for x in p.items if abs(x["s"] - b["s"]) < 1e-6)["m"] in ids for b in p.blocks]
    assert sum(opens) > len(opens) * 0.9, f"only {sum(opens)} of {len(opens)} half hours open with an ID"
    order = [x["m"] for x in p.items if x["m"] in ids]
    soon = sum(m in order[max(0, i - 15):i] for i, m in enumerate(order))
    assert soon < len(order) * 0.03, f"{soon} of {len(order)} IDs had just been on"
    by = {v["id"]: v["artist"] for v in cat.all_music_videos()}
    vids = [x["m"] for x in p.items if x["k"] == "c"]
    assert sum(by[a] == by[b] for a, b in zip(vids, vids[1:])) <= len(vids) * 0.004, "the same artist twice running"
    assert len(set(vids)) == 160 and max(Counter(vids).values()) - min(Counter(vids).values()) <= 2, "some videos never come up"
    for size in (1, 2, 5):  # hardly any videos: it still runs, with nothing missing
        tiny = library(400, 20)
        src = next(iter(tiny.music_videos))
        tiny = Catalog({"shows": {}, "episodes": {}, "movies": {}, "filler": tiny.filler, "music_videos": {src: tiny.music_videos[src][:size]}, "networks": {}})
        q, _ = await plan(tiny, 4)
        assert any(x["k"] == "c" for x in q.items) and all(abs(a["e"] - b["s"]) < 1e-6 for a, b in zip(q.items, q.items[1:])), size
    long = library(400, 20)
    src = next(iter(long.music_videos))
    long.music_videos[src][:] = [{**v, "dur": 2400.0} for v in long.music_videos[src][:4]]
    q, _ = await plan(Catalog({"shows": {}, "episodes": {}, "movies": {}, "filler": long.filler, "music_videos": long.music_videos, "networks": {}}), 4)
    assert any(x["k"] == "c" for x in q.items), "nothing but videos longer than a half hour"
    few, _ = await plan(library(3, 2), 6)  # hardly any filler: the videos just run, as before
    assert all(b["title"] == "Music Videos" for b in few.blocks)
    none, _ = await plan(library(0, 0), 4)
    assert none.items and not any(x["k"] == "f" for x in none.items)
    only_ids, _ = await plan(library(0, 40), 6)
    assert not any(x["k"] == "x" for x in only_ids.items), "breaks with nothing to put in them"
    no_ids, _ = await plan(library(400, 0), 12)
    assert all(b["title"] == "MTV Music Videos" for b in no_ids.blocks)
    assert sum(x["e"] - x["s"] for x in no_ids.items if x["k"] == "x") < 60, "without IDs it's commercials, not blank card"
    capped, s2 = await plan(cat, 12, per_half_hour=3)
    ad = sum(x["e"] - x["s"] for x in capped.items if x["k"] == "f") / ((capped.end - s2) / 1800)
    assert ad < 240, f"{ad:.0f} s of filler a half hour with a 3-minute limit"
    on = sum(abs((b["s"] + tz_offset(b["s"])) % 1800) < 35 for b in capped.blocks)
    assert on > len(capped.blocks) * 0.8, f"with a limit, {on} of {len(capped.blocks)} start on the half hour"
    plain, _ = await plan(cat, 6, key="music:1990")
    assert all(b["title"] == "Music Videos" for b in plain.blocks), "only MTV is put together like MTV"


def check_signature():
    base = {"id": "x", "name": "X", "commercials": {"enabled": True}, "rules": []}
    a, b = normalize_channel({**base, "auto_key": "network:MTV"}), normalize_channel({**base, "auto_key": "network:Nickelodeon"})
    was = content_signature(a), content_signature(b)
    mtv.PLAN += 1
    try:
        assert content_signature(a) != was[0] and content_signature(b) == was[1], "a change to MTV re-plans every channel"
    finally:
        mtv.PLAN -= 1
    assert channels.SCHEDULE_VERSION == 7, "every channel would be planned again"
    print("re-planning: OK (only MTV)")


async def check_new_videos():
    """Videos and filler that arrive with a library scan are on MTV from the next half hour, and nothing else is
    planned again."""
    import time
    from app.scheduler import Schedules
    empty = Catalog({"shows": {}, "episodes": {}, "movies": {}, "filler": {}, "music_videos": {}, "networks": {}})
    chans = [normalize_channel({"id": i, "name": i, "auto_key": k, "seed": 1, "commercials": {"enabled": True, "break_style": "end"},
                                "rules": [{"type": "filter", "media": "music_videos"}]}) for i, k in (("rm", "music:all"), ("other", "music:1990"))]
    told, stopped = [], []

    async def stop(cid):
        stopped.append(cid)
    app = types.SimpleNamespace(catalog=empty, cfg=types.SimpleNamespace(data={"channels": chans, "holidays": DEFAULT_HOLIDAYS, "guide_hours": 72}),
                                chapters=types.SimpleNamespace(get=chapters), listener=None, channel=lambda c: next(x for x in chans if x["id"] == c),
                                streams=types.SimpleNamespace(by_token={}, stop_channel=stop), guide_changed=lambda: told.append(1))
    s = Schedules(app)
    for c in chans:
        await s.ensure(c)
    assert not any(x["k"] == "c" for x in s.get("rm").items)
    await s.replan_mtv()
    other = [dict(x) for x in s.get("other").items]
    app.catalog = library(0, 0)  # the first videos arrive
    await s.replan_mtv()
    now = time.time()
    p = s.get("rm")
    first = next(x for x in p.items if x["k"] == "c")
    assert first["s"] < now + 30, f"the first video is on in {first['s'] - now:.0f} s"
    assert told, "Plex's guide keeps the old listings"
    assert s.get("other").items == other, "another channel was planned again"
    await s.ensure(chans[0])
    cur = p.block_at(time.time())
    on = [dict(x) for x in p.items if x["s"] < cur["e"]]
    n = len(told)
    await s.replan_mtv()
    assert len(told) == n, "planned again with nothing new"
    app.catalog = library(200, 30)  # then its filler
    await s.replan_mtv()
    assert [dict(x) for x in p.items if x["s"] < cur["e"]] == on, "what's on now was cut off"
    nxt = next(b for b in p.blocks if b["s"] >= cur["e"] - 1e-6)
    assert nxt["title"] == "MTV Music Videos" and any(x["m"].startswith("b") for x in p.items if nxt["s"] <= x["s"] < nxt["e"])
    for a, b in zip(p.items, p.items[1:]):
        assert abs(a["e"] - b["s"]) < 1e-6
    s2 = Schedules(app)  # after a restart it remembers what it had
    n = len(told)
    await s2.replan_mtv()
    assert len(told) == n, "planned again after every restart"
    print("new videos: OK")


async def check_filler_search():
    """Which tapes are MTV's own, by their real names."""
    def ok(title):
        return archive.judge("mtv", {"identifier": "yt-x", "title": title, "downloads": 1000}, 2000, 2009)[0] > 0
    for t in ("MTV commercial block, December 2004 VOL.17", "MTV Commercials (August 1, 2003)", "MTV Ad Breaks & Continuity 09-14-2001 | Post-9/11 Coverage",
              "MTV Commercials on October 13, 2003 (60fps)", "11/16/2003 MTV Commercial Breaks", "MTV commercials 2002", "MTV Commercial Break (August 2000)",
              "MTV Commercials - August 28th 2003 5pm-10pm PST 2003"):
        assert ok(t), t
    for t in ("MTV2 Commercial Break - July 2004", "MTV Japan Continuity & Adverts - Summer 2002", "MTV commercial block, March 1993 VOL. 25",
              "MTV Indonesia commercials 2004", "MTV Hits commercials 2006", "MTV Türkiye reklam commercials 2007", "MTVU commercial break 2005",
              "MTV Classic (UK) adverts 2008", "MTV Pinoy commercials 2005", "MTV Adria commercials 2006", "Nickelodeon commercials 2003", "2003 MTV Video Music Awards (Full Show)"):
        assert not ok(t), t
    from app.archive import Finder
    F = Finder(types.SimpleNamespace(cfg=None))
    did = []

    async def run(*a):
        did.append(("tapes", a))
        F.progress["running"] = False

    async def bumps(*a):
        did.append(("ids", a))
        F.progress["running"] = False
    F._run, F._run_bumpers = run, bumps
    F.start_mtv(5)
    await F.task
    assert [d[0] for d in did] == ["tapes", "ids"] and did[0][1][:3] == (["mtv"], ["2000s"], 5), did
    did.clear()

    async def stopped(*a):
        did.append("tapes")
        F.stop = True
    F._run = stopped
    F.start_mtv(5)
    await F.task
    assert did == ["tapes"], "carried on after Stop"
    print("finding its filler: OK")


async def main():
    check_words()
    check_geometry()
    check_tag()
    check_rendered()
    await check_overlay()
    await check_schedule()
    check_signature()
    await check_new_videos()
    await check_filler_search()
    print("ALL MTV CHECKS PASSED")

asyncio.run(main())
