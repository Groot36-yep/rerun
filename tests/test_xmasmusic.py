"""The Christmas music channel: the playlist, the videos, the songs by the fire, what's behind them, and what it says over
them, in real rendered video. Needs ffmpeg. No internet needed. Run: python tests/test_xmasmusic.py"""
import asyncio
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import types
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from PIL import Image, ImageChops  # noqa: E402

from app import channels, music, streaming, xmaskit as K, xmaslook as X, xmasmusic as M, xmasscenes as Z, xmastunes as T, youtube  # noqa: E402
from app.catalog import Catalog  # noqa: E402
from app.channels import XMAS_MUSIC, normalize_channel  # noqa: E402
from app.ffmpeg import FFmpeg  # noqa: E402
from app.folders import Prober, scan_folder  # noqa: E402
from app.plex import PlexClient  # noqa: E402
from app.scheduler import Builder, Playout, tz_offset  # noqa: E402
from app.seasons import DEFAULT_HOLIDAYS  # noqa: E402

free = [500e9]     # (a pretend disk)
FF = os.environ.get("RERUN_FFMPEG") or shutil.which("ffmpeg")
DEC = datetime(2026, 12, 5, 20).timestamp()


def track(artist, title, **k):
    return {"type": "track", "grandparentTitle": artist, "title": title, "parentTitle": k.pop("album", "Album"), "parentYear": k.pop("year", 1984),
            "duration": k.pop("ms", 200000), "Media": [{"Part": [{"key": "/library/parts/1/file.flac", "file": k.pop("path", "/m/x.flac")}]}], **k}


def check_songs():
    got = M.songs_from([track("Wham!", "Last Christmas (2009 Remaster)"), track("WHAM!", "Last Christmas"), track("Various Artists", "Blue Christmas", originalTitle="Elvis Presley"),
                        track("Various Artists", "Nobody's"), track("Brenda Lee", "Rockin' Around the Christmas Tree", album="The Best Christmas Collection", year=2015),
                        track("Mariah Carey", "Silent Night (Live)"), {"type": "episode", "title": "x", "grandparentTitle": "y"}, track("", "None"),
                        {"type": "track", "grandparentTitle": "No File", "title": "Song"}])
    rows = [(s["artist"], s["title"], s["year"], s["look"]) for s in got.values()]
    assert rows == [("Wham!", "Last Christmas", 1984, True), ("Elvis Presley", "Blue Christmas", 0, True), ("Brenda Lee", "Rockin' Around the Christmas Tree", 0, True),
                    ("Mariah Carey", "Silent Night (Live)", 1984, False), ("No File", "Song", 0, True)], rows
    s = list(got.values())
    assert s[0]["part"] == "/library/parts/1/file.flac" and s[0]["path"] == "/m/x.flac" and s[0]["len"] == 200 and not s[4]["part"]
    assert M.windows(200) == [(5.0, 15.0), (186.0, 196.0)] and M.windows(30) == [(5.0, 15.0)] and M.windows(12) == []
    assert M.fireside_file(s[0]).parent == M.FIRESIDE and M.fireside_file(s[0]) != M.fireside_file(s[1])
    assert "/" not in M.fireside_file({"artist": "AC/DC", "title": "Mistress: for?"}).name
    print("the playlist's songs: OK")


async def check_plex():
    asked = []

    class C(PlexClient):
        async def get(self, path, **p):
            asked.append((path, p))
            if path == "/playlists":
                return {"Metadata": [{"ratingKey": 7, "title": "Christmas", "leafCount": 3}, {"title": "no key"}]}
            at = p["X-Plex-Container-Start"]
            return {"totalSize": 3, "Metadata": [{"title": str(i)} for i in range(3)][at:at + 2]}
    c = C("http://x", "t", "id")
    assert await c.playlists() == [{"id": "7", "title": "Christmas", "count": 3}] and asked[0][1] == {"playlistType": "audio"}
    assert [t["title"] async for t in c.playlist_items("7")] == ["0", "1", "2"] and asked[1][0] == "/playlists/7/items"
    print("reading Plex: OK")


def make_app(tracks):
    class Plex:
        async def playlists(self):
            return [{"id": "1", "title": "Road trip", "count": 4}, {"id": "2", "title": "xmas jams", "count": 9}, {"id": "3", "title": "A Christmas", "count": 2}]

        async def playlist_items(self, _p):
            for t in tracks:
                yield t

        def part_url(self, part):
            return f"http://plex{part}?X-Plex-Token=SECRET"
    started = []
    cfg = types.SimpleNamespace(data={"sources": {"music_videos": []}}, save=lambda: None)
    app = types.SimpleNamespace(plex=lambda: Plex(), cfg=cfg, finder=None, ffmpeg=types.SimpleNamespace(ffmpeg=FF), started=started,
                                scanner=types.SimpleNamespace(progress={}, start=lambda manual: started.append(manual)),
                                local_path=lambda p: p if p and os.path.isfile(p) else None)
    app.music = music.MusicFinder(app)
    app.xmas_music = M.XmasMusic(app)
    return app


def result(artist, title):
    return {"id": f"v{abs(hash(title)) % 10 ** 9:010d}"[:11], "url": "https://www.youtube.com/watch?v=x", "title": f"{artist} - {title} (Official Video)", "uploader": artist,
            "duration": 210, "views": 9_000_000}


async def check_finding():
    music.EVERY = 0
    music.shutil.disk_usage = lambda _p: types.SimpleNamespace(free=free[0])
    tone = os.path.join(os.environ["RERUN_DATA"], "tone.flac")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=440:duration=7", tone], check=True)
    tracks = [track("Wham!", "Last Christmas"), track("Brenda Lee", "Jingle Bell Rock", path=tone, ms=7000), track("Mariah Carey", "Silent Night (Live)", path="/gone.flac")]
    tracks[2]["Media"] = []
    app = make_app(tracks)
    xm, m = app.xmas_music, app.music
    assert [p["title"] for p in await xm.playlists()] == ["A Christmas", "xmas jams", "Road trip"], "the Christmas ones come first"
    searched, fetched, mode = [], [], {"down": False}

    def search(q, _n):
        searched.append(q)
        if mode["down"]:
            raise OSError("no")
        return [result("Wham!", "Last Christmas")] if "Wham" in q else []

    def download(url, folder, name, *_a, **_k):
        fetched.append(url)
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, name + ".mp4")
        open(p, "wb").write(b"x" * 50)
        return p, {}
    youtube.search, youtube.download, youtube.available = search, download, lambda: True
    for bad in ("", "x", "1;2", "../3"):
        try:
            xm.start(bad)
            raise SystemExit("took " + bad)
        except ValueError:
            pass
    # MTV had already found, and downloaded, one of them
    k = music.key_of("Wham!", "Last Christmas")
    old = music.OWN / "1984" / "Wham.mp4"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"v")
    (old.parent / "Wham.mp4.mv.json").write_text("{}")
    m.index[k] = {"artist": "Wham!", "title": "Last Christmas", "album": "Music from the Edge", "label": "Epic", "year": 1984, "v": music.V, "vid": result("Wham!", "Last Christmas"),
                  "why": "ok", "file": "1984/Wham.mp4"}
    assert len(m.summary()["found"]) == 1
    xm.start("2", "xmas jams")
    try:
        xm.start("2")
        raise SystemExit("started twice")
    except RuntimeError:
        pass
    await m.task
    assert m.progress["error"] == "", m.progress
    assert not any("Wham" in q for q in searched) and not any("Live" in q for q in searched) and not fetched, searched
    s = xm.summary()
    assert [(x["title"], x["have"], x["can"], x["fireside"]) for x in s["songs"]] == [("Last Christmas", True, True, False), ("Jingle Bell Rock", False, True, False),
                                                                                     ("Silent Night (Live)", False, False, False)], s["songs"]
    assert not old.exists() and (music.OWN / "Christmas" / "Wham.mp4").is_file() and (music.OWN / "Christmas" / "Wham.mp4.mv.json").is_file(), "MTV's copy wasn't moved over"
    assert app.started == [True], "the library isn't read again after that"
    assert m.summary()["found"] == [] and m.summary()["looked"] == 0, "MTV's page lists the Christmas ones"
    assert app.cfg.data["xmas_music"]["playlist"] == {"id": "2", "title": "xmas jams", "count": 3} and m.index[k]["label"] == "Epic"
    assert s["songs"][2]["why"] == "a live or special version"
    n = len(searched)
    xm.start("2")
    await m.task
    assert len(searched) == n, "looked up again what it knows"
    for r in m.index.values():
        r.pop("v", None)
    mode["down"] = True
    xm.start("2")
    await m.task
    mode["down"] = False
    assert not m.index[music.key_of("Brenda Lee", "Jingle Bell Rock")].get("v"), "filed a song as having no video when YouTube didn't answer"
    # its videos go in a folder of their own
    os.remove(music.OWN / "Christmas" / "Wham.mp4")
    xm.start("2")
    await m.task
    m.start_download([k], 10 ** 9)
    await m.task
    assert not m.progress["error"] and len(fetched) == 1, (m.progress, fetched)
    assert m.index[k]["file"].startswith("Christmas/Wham! - Last Christmas [") and m.have(m.index[k]), m.index[k]
    # off the playlist: off the channel's list
    tracks.pop(0)
    xm.start("2")
    await m.task
    assert [x["title"] for x in xm.summary()["songs"]] == ["Jingle Bell Rock", "Silent Night (Live)"] and not m.index[k].get("xmas")
    tracks.insert(0, track("Wham!", "Last Christmas"))
    xm.start("2")
    await m.task
    print("finding its videos: OK")
    return app, tone


async def check_fireside(app, tone):
    xm, m = app.xmas_music, app.music
    Z.LEN, W, H = 2, Z.W, Z.H       # (a short loop, so it doesn't take all day)
    b, w = music.key_of("Brenda Lee", "Jingle Bell Rock"), music.key_of("Wham!", "Last Christmas")
    sc = xm.scenes()
    assert [s["name"] for s in sc] == ["hearth", "village", "lights"] and len({s["file"] for s in sc}) == 3
    for s in sc:                    # stand-ins here; the real ones are looked at in check_scenes
        os.makedirs(os.path.dirname(s["file"]), exist_ok=True)
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"color=0x804020:s={W}x{H}:r=20:d=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", s["file"]], check=True)
    for bad in ([], ["nope"], [w], [music.key_of("Mariah Carey", "Silent Night (Live)")]):
        try:
            xm.start_fireside(bad)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    app.started.clear()
    xm.start_fireside([b, w])
    await m.task
    assert m.progress["error"] == "" and app.started == [True], m.progress
    f = M.fireside_file(m.index[b])
    items = await scan_folder(str(music.OWN), "music_videos", Prober(FF.replace("ffmpeg.exe", "ffprobe.exe") if FF.endswith(".exe") else "ffprobe"))
    it = next(x for x in items if x["file"] == str(f))
    assert it["tags"] == ["christmas", "fireside"] and (it["artist"], it["title"], it["year"]) == ("Brenda Lee", "Jingle Bell Rock", 1984), it
    assert 6.5 < it["dur"] < 8.2 and it["audio"], f"it isn't as long as the song: {it['dur']}"
    v = subprocess.run([FF, "-v", "error", "-ss", "6", "-i", str(f), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True).stdout
    px = Image.open(io.BytesIO(v)).convert("RGB").getpixel((640, 360))
    assert px[0] > 100 and px[2] < 60, f"the picture stops when the loop does: {px}"
    assert xm.summary()["songs"][1]["fireside"] and xm.sound(m.index[b]) == tone
    assert xm.sound({"path": "/gone", "part": "/p/1"}) == "http://plex/p/1?X-Plex-Token=SECRET" and xm.sound({}) is None
    # a song that can't be made says so, without Plex's token
    async def bad(*_a):
        raise RuntimeError("http://plex/p/1?X-Plex-Token=SECRET: 404")
    real, xm.make = xm.make, bad
    f.unlink()
    xm.start_fireside([b])
    await m.task
    xm.make = real
    assert "SECRET" not in json.dumps(m.progress) and any("Couldn't make" in x for x in m.progress["log"]), m.progress["log"]
    xm.start_fireside([b])
    await m.task
    free[0] = 5e9
    f.unlink()
    xm.start_fireside([b])
    await m.task
    assert not f.exists(), "made one with the disk nearly full"
    free[0] = 500e9
    xm.start_fireside([b])
    await m.task
    # now it has a video: it doesn't play by the fire as well
    m.index[b]["vid"] = result("Brenda Lee", "Jingle Bell Rock")
    m.start_download([b], 10 ** 9)
    await m.task
    assert m.have(m.index[b]) and not f.exists() and not os.path.exists(f"{f}.mv.json")
    print("by the fire: OK")


async def check_behind(app):
    xm, m = app.xmas_music, app.music
    ids = [x["id"] for x in M.IDEAS]
    assert len(ids) == len(set(ids)) >= 20 and all(2005 < x["year"] < 2022 and len(x["id"]) == 11 and x["by"] and x["what"] for x in M.IDEAS), "one of them could be AI"
    asked, when = [], {"date": "20191201", "duration": 3600.0}
    youtube.posted = lambda url: {"id": url[-11:], "title": "Cozy", "uploader": "Somebody", **when}

    def download(url, folder, name, ff, p, stop, height, part=None):
        asked.append((url, height, part))
        os.makedirs(folder, exist_ok=True)
        f = os.path.join(folder, name + ".mp4")
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=640x480:r=24:d=2", "-f", "lavfi", "-i", "sine=d=2", "-pix_fmt", "yuv420p", f], check=True)
        return f, {}
    youtube.download = download
    for bad in ("", "https://example.com/watch?v=aaaaaaaaaaa", "https://www.youtube.com/watch?v=short", "https://www.youtube.com/playlist?list=PLx", "file:///etc/passwd",
                "https://www.youtube.com.evil.com/watch?v=aaaaaaaaaaa", "http://www.youtube.com/watch?v=aaaaaaaaaaa"):
        try:
            xm.start_background(bad)
            raise SystemExit("took " + bad)
        except ValueError:
            pass
    for url in ("https://www.youtube.com/watch?v=aaaaaaaaaa1", "https://youtu.be/aaaaaaaaaa2?t=3", "https://m.youtube.com/watch?app=x&v=aaaaaaaaaa3&t=1"):
        xm.start_background(url)
        await m.task
        assert m.progress["error"] == "", m.progress["error"]
    assert asked[0] == ("https://www.youtube.com/watch?v=aaaaaaaaaa1", 720, (20, 320)), "all ten hours of it were asked for"
    assert [x["id"] for x in xm.backgrounds()] == ["aaaaaaaaaa1", "aaaaaaaaaa2", "aaaaaaaaaa3"] and not (M.SCENES / "_new").exists()
    out = subprocess.run([FF, "-i", xm.backgrounds()[0]["file"]], capture_output=True, text=True).stderr
    assert "1280x720" in out and "30 fps" in out and "Audio" not in out and "h264" in out, out
    when["duration"] = 100.0
    xm.remove_background("aaaaaaaaaa3")
    xm.start_background("https://youtu.be/aaaaaaaaaa3")
    await m.task
    assert asked[-1][2] is None
    for date in ("20220101", "20240505", ""):
        when["date"] = date
        xm.start_background("https://youtu.be/aaaaaaaaaa4")
        await m.task
        assert m.progress["error"] and len(xm.backgrounds()) == 3, f"took one from {date or 'nobody knows when'}"
        assert len(asked) == 4, "downloaded it before seeing how old it is"
    when["date"] = "20240505"
    xm.start_background("https://youtu.be/aaaaaaaaaa4", newer=True)
    await m.task
    assert len(xm.backgrounds()) == 4
    when["date"] = "20211231"
    try:
        xm.start_background("https://youtu.be/aaaaaaaaaa4")
        raise SystemExit("got it twice")
    except ValueError:
        pass
    b = xm.behind()
    assert [x["key"] for x in b["built_in"]] == ["hearth", "village", "lights"] and all(x["on"] for x in b["built_in"] + b["yours"]) and not any(x["have"] for x in b["ideas"])
    for k in ("hearth", "lights", "aaaaaaaaaa1"):
        xm.set_scene(k, False)
    assert [s["name"] for s in xm.scenes()] == ["aaaaaaaaaa2", "aaaaaaaaaa3", "aaaaaaaaaa4", "village"], "what's off is still used"
    xm.set_scene("hearth", True)
    assert "hearth" in [s["name"] for s in xm.scenes()]
    for k in ("hearth", "village"):
        xm.set_scene(k, False)
    for k in ("aaaaaaaaaa2", "aaaaaaaaaa3", "aaaaaaaaaa4"):
        xm.remove_background(k)
    assert [s["name"] for s in xm.scenes()] == ["hearth"], "with everything off there'd be nothing to look at"
    for k in ("aaaaaaaaaa2", "../x", "hearth"):
        try:
            xm.remove_background(k)
            raise SystemExit("removed " + k)
        except LookupError:
            pass
    assert os.path.exists(xm.backgrounds()[0]["file"])
    print("what's behind them: OK")


def library(n=60, per=3):
    mv = [{"id": f"x{i}", "artist": f"Singer {i // per}", "title": f"Carol {i}", "dur": 150 + i % 7 * 20, "file": f"/mv/Christmas/{i}.mp4", "part": "", "audio": True, "chapters": [],
           "tags": ["christmas"], "year": 1960 + i, "src": "folder:/mv", "h": 480} for i in range(n)]
    mv += [{**mv[0], "id": f"m{i}", "artist": f"Band {i}", "title": f"Rock {i}", "tags": [str(1990 + i % 20)], "year": 1990 + i % 20, "file": f"/mv/{i}.mp4"} for i in range(60)]
    return Catalog({"shows": {}, "episodes": {}, "movies": {}, "filler": {}, "music_videos": {"folder:/mv": mv}, "networks": {}})


async def chapters(_m):
    return []


def channel(**k):
    s = next(s for s in channels.suggest(library(), []) if s["key"] == XMAS_MUSIC)
    return normalize_channel({**channels.channel_from_suggestion(s, [], False), "id": "xm", "seed": 3, **k})


async def check_channel():
    cat = library()
    sugg = {s["key"]: s for s in channels.suggest(cat, [])}
    s = sugg[XMAS_MUSIC]
    assert s["why"] == "60 Christmas songs" and s["season"] == "christmas" and s["slot_minutes"] == 0 and not s["recommended"], s
    assert sugg["music:all"]["why"] == "60 music videos", "MTV counts the carols"
    assert XMAS_MUSIC not in {x["key"] for x in channels.suggest(library(7), [])}, "seven songs isn't a channel"
    ch = channel()
    assert not ch["commercials"]["enabled"] and ch["season"] == "christmas" and channels.christmas_style(ch) == "" and X.tuned(ch) and not X.on(ch)
    assert channels.christmas_style({**ch, "auto_key": "holiday:christmas"}) == "2000s" and X.on({**ch, "auto_key": "holiday:christmas"})
    assert X.tuned({"quick": {"key": XMAS_MUSIC}}) and not X.tuned({"auto_key": "music:all"})
    ids = {i for p in channels.resolve(ch, cat) for i in p["items"]}
    assert ids == {f"x{i}" for i in range(60)}
    rules = [{"type": "filter", "media": "music_videos"}]
    for r in (rules, [{**rules[0], "year_from": 1990, "year_to": 2010}]):
        got = {i for p in channels.resolve({"rules": r}, cat) for i in p["items"]}
        assert got and not any(i.startswith("x") for i in got), "carols in July"
    p = Playout("xm")
    start = DEC - (DEC + tz_offset(DEC)) % 1800
    p.blocks.append({"s": start, "e": start})
    await Builder(ch, cat, p.state, chapters, DEFAULT_HOLIDAYS, {}).extend(p, start + 12 * 3600)
    p.blocks = [b for b in p.blocks if b["e"] > b["s"]]
    assert all(x["k"] == "c" for x in p.items), "something that isn't a song"
    for a, b in zip(p.items, p.items[1:]):
        assert abs(a["e"] - b["s"]) < 1e-6
    who = [cat.items[x["m"]]["artist"] for x in p.items]
    assert sum(a == b for a, b in zip(who, who[1:])) <= 1, "the same singer twice running"
    assert all(x["title"] == "Christmas Music" for x in p.blocks) and "Carol" in p.blocks[0]["desc"]
    july = Playout("xm")
    t = datetime(2027, 7, 1, 12).timestamp()
    july.blocks.append({"s": t, "e": t})
    await Builder(ch, cat, july.state, chapters, DEFAULT_HOLIDAYS, {}).extend(july, t + 3600)
    assert not any(x["k"] == "c" for x in july.items), "carols in July"
    print("the channel: OK")


async def check_stream():
    """What's playing, laid over the song at the right moments, and the piece cut off before it."""
    cat = library()
    ch = channel()
    song = dict(cat.items["x1"], dur=200.0, artist="Brenda Lee", title="Rockin' Around the Christmas Tree")
    cat.items["x1"] = song
    p = Playout("xm")
    p.items = [{"s": 1000.0, "e": 1150.0, "k": "c", "m": "x0", "in": 0, "t": ""}, {"s": 1150.0, "e": 1350.0, "k": "c", "m": "x1", "in": 0, "t": ""}]
    p.items += [{"s": 1350.0 + 200 * i, "e": 1550.0 + 200 * i, "k": k, "m": m, "in": 0, "t": ""} for i, (k, m) in enumerate((("c", "x2"), ("x", ""), ("c", "x4"), ("c", "x5")))]
    p.blocks = [{"s": 1000.0, "e": 2150.0, "title": "Christmas Music"}]
    app = types.SimpleNamespace(catalog=cat, cfg=types.SimpleNamespace(data={"stream": {"resolution": "720p", "screen_bug": True}, "metadata": {"online_lookups": False}}))
    st = streaming.ChannelStream.__new__(streaming.ChannelStream)
    st.mgr, st.cid = types.SimpleNamespace(app=app, ffmpeg=types.SimpleNamespace(ffmpeg=FF)), "xm"
    made, real = [], (X.prepare, X.wait, X.still_file)
    X.prepare = lambda sp, ff: made.append(sp["title"])

    async def wait(sp, ff, s):
        return True
    X.wait = wait
    try:
        async def at(into):
            st.cursor = 1150.0 + into
            ov = await st._overlay(ch, p, 1, p.items[1], p.blocks[0], 1350.0)
            return ov, [(round(a["t0"], 1), a["len"]) for a in (ov or {}).get("anims") or []]
        ov, a = await at(0)
        assert a == [(5.0, 10.0), (186.0, 10.0)] and set(made) == {song["title"], "Carol 2", "Carol 4"}, f"the next two songs' aren't being made: {a} {made}"
        assert os.path.basename(ov["logo"]) == "corner-720-Music.png" and set(ov) == {"logo", "anims"}, ov
        dur, end, o = st._split_for_overlay(ov, 200.0, 1350.0)
        assert dur < 5 and "anims" not in o, "it isn't cut off before the first"
        assert (await at(20))[1] == [(166.0, 10.0)] and (await at(8))[1] == [(178.0, 10.0)], "half of one is shown"
        assert (await at(190))[1] == []
        _ov, quiet = await at(0)
        ch["xlook"] = False
        ov, a = await at(0)
        assert a == [] and ov["logo"], "it's switched off and still says it"
        ch["xlook"] = True

        async def slow(sp, ff, s):
            return False
        X.wait, X.still_file = slow, lambda sp: "still.png"
        st.cursor = 1153.5
        ov = await st._overlay(ch, p, 1, p.items[1], p.blocks[0], 1350.0)
        assert [b["file"] for b in ov["banners"]] == ["still.png"] and len(ov["anims"]) == 1, "one that isn't ready isn't shown as a picture"
    finally:
        X.prepare, X.wait, X.still_file = real
    a, b = X.tune(song, 720, DEC, 10.0), X.tune({**song, "title": "Other"}, 720, DEC, 10.0)
    assert a["key"] != b["key"] and a == X.tune(song, 720, DEC + 9999, 10.0) | {"t": DEC} and X.tune(song, 1080, DEC, 10.0)["key"] != a["key"]
    styles = [X.tune({"artist": f"A{i}", "title": f"T{i}"}, 720, DEC, 10.0)["style"] for i in range(80)]
    assert set(styles) == set(T.TUNES) and min(map(styles.count, T.TUNES)) > 8, "they don't take turns"
    for i in range(40):
        n = X.tune({"artist": f"A{i}", "title": f"T{i}"}, 720, DEC, 10.0, before=f"A{i + 1}|T{i + 1}")
        assert n["style"] != X.choose(f"A{i + 1}|T{i + 1}", "", list(T.TUNES)), "the same look twice running"
    print("what it says over them: OK")


def solid(im):
    h = im.getchannel("A").histogram()
    return sum(h[200:]) / sum(h)


def check_looks():
    names = ("Rockin' Around the Christmas Tree", "O", "The Christmas Song (Merry Christmas to You) [From the Original Motion Picture Soundtrack]", "", "¡Feliz Navidad! ☃ Ünïcode",
             "Supercalifragilisticexpialidociouscarol")
    for name, cls in T.TUNES.items():
        for title in names:
            for by in ("Brenda Lee", "", "Mannheim Steamroller featuring Absolutely Everybody & the Mormon Tabernacle Choir"):
                s = cls({"title": title, "label": by, "year": 1958, "t": DEC, "photo": ""})
                f = s.frame(5.0, 10.0)
                assert f.size == (K.W, K.G) and solid(f) > 0.10, (name, title, by)
                assert max(f.crop((0, 0, K.W, 2)).getchannel("A").getdata()) < 130, f"{name}: cut off at the top ({title!r}, {by!r})"
                if name != "knit":   # nobody's words run off the right
                    assert max(f.crop((K.W - 4, 0, K.W, K.G)).getchannel("A").getdata()) < 60, (name, title, by)
        a = cls({"title": names[0], "label": "Brenda Lee", "year": 1958, "t": DEC, "photo": ""})
        for L in (10.0, 8.0):
            assert a.frame(0, L).getbbox() is None, f"{name}: something's there before it comes on"
            e = a.frame(L, L)
            assert e.getbbox() is None or e.getchannel("A").getextrema()[1] < 12, f"{name}: something's left behind"
        assert a.frame(0.5, 10).tobytes() != a.frame(0.7, 10).tobytes() and a.frame(1.6, 10).tobytes() != a.frame(2.2, 10).tobytes(), f"{name}: it doesn't move"
        # nothing jumps: how solid it is changes a little at a time
        tot = [solid(a.frame(i / 30, 10)) for i in range(300)]
        assert max(abs(p - q) for p, q in zip(tot, tot[1:])) < 0.16, f"{name}: it jumps ({max(abs(p - q) for p, q in zip(tot, tot[1:])):.2f})"
        for other in ({"title": "Last Christmas"}, {"label": "Wham!"}):
            b = cls({"title": names[0], "label": "Brenda Lee", "year": 1958, "t": DEC, "photo": "", **other})
            assert b.frame(5, 10).tobytes() != a.frame(5, 10).tobytes(), f"{name}: {other} isn't on it"
    for title in names:             # it doesn't cover the channel's mark in the corner
        f = T.Record({"title": title, "label": "Trans-Siberian Orchestra and Friends", "t": DEC}).frame(5.0, 10)
        assert max(f.crop((1050, 300, K.W, K.G)).getchannel("A").getdata()) < 120, title
    g = T.Tag({"title": "A", "label": "B", "t": DEC}).frame(6.0, 10)
    px = g.getpixel((150, 246))
    assert px[3] > 200 and g.getpixel((90, 300))[3] < 60, f"the tag isn't hanging by its hole: {px}"
    rec = T.Record({"title": "A", "label": "B", "t": DEC})
    assert rec.frame(4.0, 10).crop((230, 100, 520, 380)).tobytes() != rec.frame(4.2, 10).crop((230, 100, 520, 380)).tobytes(), "the record doesn't go round"
    assert T._plain("¡José’s “Noël”!") == "JOSE'S NOEL!" and T._wide("AB") == 9
    k = T.Knit({"title": "A" * 90, "label": "B" * 90, "t": DEC})
    assert all(len(r) == k.cols for r in [[0] * k.cols]) and k.hh < K.G, "it's taller than the screen has room for"
    check_knitting()
    print("how it says it: OK")


def check_knitting():
    """Somebody who knits is going to see this."""
    k = next(x for x in (T.Knit({"title": "Let It Snow!" + " Let It Snow!" * (1 + n % 2) + " " * n + "!" * (n // 4), "label": "Dean Martin", "t": DEC}) for n in range(40)) if x.band[1] > x.band[0])
    assert all(len(set(row)) <= 2 for row in k.grid), "three colors in a round"
    at = [k.place(i / 30) for i in range(round(k.OFF * 30) + 1)]
    for (r0, d0), (r1, d1) in zip(at, at[1:]):
        assert (r1 == r0 and d1 >= d0) or (r1 == r0 - 1 and d0 > k.cols and d1 < 1), f"it goes backwards, or skips: {r0, d0} {r1, d1}"
        step = d1 - d0 if r1 == r0 else d1 - d0 + k.cols + k.BACK
        assert step * k.SW < 112, f"it hops about: {step * k.SW:.0f} across in a frame"
    assert at[0][0] == k.ROUNDS - 1 and at[-1][0] == -1 and at[-1][1] >= k.cols, "it isn't all knitted and bound off"
    assert {r for r, _ in at} == set(range(-1, k.ROUNDS))
    slow = [k.worked(i / 30) for i in range(round(k.UP * 30), round(k.SLOW_END * 30) + 1)]
    assert abs(slow[-1] - k.SLOW) < 0.2 and max(b - a for a, b in zip(slow, slow[1:])) < 0.12, "too quick to see how it's done"
    assert all(b >= a for a, b in zip(slow, slow[1:]))
    # what's knitted is on the right of the needle, a round higher than what's waiting on the left
    t = next(i / 30 for i in range(90, 160) if k.place(i / 30)[0] in (1, 2, 3) and 60 < k.place(i / 30)[1] < 90)
    row, done = k.place(t)
    wx = k.cols * k.SW - int(done) * k.SW
    f = k.frame(t, 12).getchannel("A").point([0] * 235 + [255] * 21)

    def edge(x):        # the top of the knitting, looked for from below: the yarn's in the air above it
        for y in range(K.G - 1, 0, -1):
            if max(f.crop((x, y, x + 24, y + 1)).getdata()) == 0:
                return y + 1
    for i in range(round(12 * 15)):     # all of it can be drawn
        k.frame(i / 15, 12)
    left, right = edge(wx - 420), edge(min(K.W - 30, wx + 420))
    assert 3 <= left - right <= 12 and edge(wx - 4) < right - 8, f"it isn't held up where it's being worked: {left} {edge(wx - 4)} {right}"
    # a stitch at a time: in, round, through, off
    each = (k.SLOW_END - k.UP) / k.SLOW
    seen = [k.frame(k.UP + each * (1 + q), 12).tobytes() for q in (0.05, 0.27, 0.45, 0.62, 0.85)]
    assert len(set(seen)) == 5, "a stitch isn't made in steps"
    # and it's the tips and the yarn that do it, not just the cloth going up and down: the same height, at each part of a stitch
    row, done = k.place(k.UP + each * 1.05)
    x = k.cols * k.SW - math.floor(done) * k.SW - k.SW / 2
    poses = []
    for q in (0.05, 0.27, 0.45, 0.62, 0.85):
        g = K.blank()
        k._tips(g, K.blank(), x, 200, 20, q, row, 1.0, 0, True)
        poses.append(g.crop((round(x) - 40, 120, round(x) + 40, 220)))
    moved = [sum(1 for v in ImageChops.difference(a, b).convert("L").getdata() if v > 25) for a, b in zip(poses, poses[1:])]
    assert min(moved) > 40, f"the needle or the yarn isn't doing anything: {moved}"
    real, told = k._tips, []
    k._tips = lambda *a: told.append(a[5])
    for q in (0.05, 0.45, 0.85):
        k.frame(k.UP + each * (1 + q), 12)
    k._tips = real
    assert all(abs(a - b) < 0.02 for a, b in zip(told, (0.05, 0.45, 0.85))), told
    # under the stitches waiting on the left there's a round less of cloth than on the right: not the stitch they're waiting to become
    put_, got = T.put, []
    T.put = lambda base, im, x_, y_, *a: (got.append((im.size, round(x_), round(y_))), put_(base, im, x_, y_, *a))[1]
    k.frame(t, 12)
    T.put = put_
    cloth = [(at_, y_) for (w_, h_), at_, y_ in got if h_ > 150 and w_ < K.W]
    assert len(cloth) == 2 and cloth[0][0] == 0 and cloth[0][1] - cloth[1][1] == k.SH, f"both sides are as far along: {cloth}"
    # binding off leaves its chain behind it as it goes, and all the way along at the end
    for when, want in ((k.DONE + 0.7, lambda x_: 0 < x_ < K.W), (k.OFF + 1, lambda x_: x_ == 0), (k.DONE - 0.5, None)):
        got.clear()
        T.put = lambda base, im, x_, y_, *a: (got.append((im.height, round(x_), round(y_))), put_(base, im, x_, y_, *a))[1]
        k.frame(when, 12)
        T.put = put_
        edges = [(x_, y_) for h_, x_, y_ in got if h_ == k.chain.height]
        assert (len(edges) == 1 and want(edges[0][0]) and edges[0][1] == K.G - k.hh + 3) if want else not edges, f"the bound-off edge, at {when}: {edges}"
    after = k.frame(k.OFF + 1, 12)
    for x in (10, 640, 1260):   # bound off all the way along: nothing but fabric under the chain
        c = after.crop((x, 0, x + 14, K.G)).getchannel("A").point([0] * 235 + [255] * 21).getbbox()
        assert abs(c[1] - (K.G - k.hh + 10 - 7)) < 10, f"there's still a stitch, or a needle, up there: {c}"
    short = T.Knit({"title": "Elf", "label": "", "t": DEC})
    assert short.frame(5, 10).getbbox() and all(len(set(r)) <= 2 for r in short.grid)
    print("how it's knitted: OK")


def check_scenes():
    Z.LEN = 24
    for name, cls in Z.SCENES.items():
        s = cls("")
        a, b = s.frame(3.0), s.frame(3.6)
        assert a.size == (Z.W, Z.H) and a.mode == "RGB" and a.tobytes() != b.tobytes(), f"{name}: it's a still picture"
        assert s.frame(0).tobytes() == s.frame(Z.LEN).tobytes(), f"{name}: it jumps when it comes round"
    f = Z.Hearth("")
    fire, wall = f.frame(2.0).crop((560, 440, 720, 560)).resize((1, 1), Image.BOX).getpixel((0, 0)), f.frame(2.0).crop((1000, 60, 1200, 200)).resize((1, 1), Image.BOX).getpixel((0, 0))
    assert fire[0] > wall[0] + 80 and fire[0] > fire[2] + 90, f"there's no fire: {fire} {wall}"
    out = os.path.join(os.environ["RERUN_DATA"], "loop.mp4")
    Z.LEN = 1
    Z.render("lights", "", out, FF)
    r = subprocess.run([FF, "-i", out], capture_output=True, text=True).stderr
    assert "1280x720" in r and "20 fps" in r and "h264" in r, r
    Z.LEN = 24
    print("the scenes: OK")


async def check_clip():
    """One made for real, the way the server makes them."""
    sp = X.tune({"artist": "Wham!", "title": "Last Christmas", "year": 1984}, 360, DEC, 4.0)
    assert await X.wait(sp, FF, 120), "it wasn't made"
    ff = FFmpeg()
    ff.ffmpeg = FF
    r = subprocess.run([FF, "-i", sp["file"]], capture_output=True, text=True).stderr
    assert f"{sp['W']}x{sp['G'] * 2}" in r and os.path.isfile(sp["still"]), r
    print("making one: OK")


async def main():
    check_songs()
    await check_plex()
    app, tone = await check_finding()
    await check_fireside(app, tone)
    await check_behind(app)
    await check_channel()
    await check_stream()
    check_looks()
    check_scenes()
    await check_clip()
    print("ALL CHRISTMAS MUSIC CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
