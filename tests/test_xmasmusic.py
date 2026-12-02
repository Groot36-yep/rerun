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

from PIL import Image, ImageChops, ImageFilter, ImageStat  # noqa: E402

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
    app = types.SimpleNamespace(plex=lambda: Plex(), cfg=cfg, finder=None, ffmpeg=types.SimpleNamespace(ffmpeg=FF, ffprobe=FF.replace("ffmpeg.exe", "ffprobe.exe") if FF.endswith(".exe") else "ffprobe"), started=started,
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
        fetched.append(url) if not name.startswith("listen") else None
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

    def download(url, folder, name, ff, p, stop, height, part=None, sound=True):
        assert not sound, "the music in it is downloaded for nothing"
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
    """Somebody who knits is going to see this; and it isn't to be choppy, or have anything flying about."""
    k = T.Knit({"title": "Let It Snow! Let It Snow! Let It Snow!", "label": "Dean Martin", "t": DEC})
    assert all(len(set(row)) <= 2 for row in k.grid), "three colors in a row"
    L, fps = 10.0, 30
    n = [k.long(i / fps) for i in range(round(L * fps))]
    step = [b - a for a, b in zip(n, n[1:])]
    assert min(step) >= -1e-9 and abs(n[-1] - k.rows) < 1e-6 and n[0] == k.BEGUN, "it gets shorter, or it isn't finished"
    assert max(step) < 0.54 and max(abs(b - a) for a, b in zip(step, step[1:])) < 0.03, f"it isn't smooth: {max(step):.2f}"
    assert k.HANDS * 8 < fps and k.DONE + 0.5 < k.LEAVE < k.LEFT < L - k.OUT - 1 and k.IN >= k.LEFT + 0.2, "the hands go too fast to follow, or it's drawn at half speed while they move"
    h = [k.hands(i / fps)[1] for i in range(round(L * fps))]
    assert h[60] == 1 and h[round((k.DONE + 0.6) * fps)] == 0 and all(b <= a for a, b in zip(h, h[1:])) and max(a - b for a, b in zip(h, h[1:])) < 0.07, "they don't come to rest gently"
    # where the top of it is, frame by frame: up, then still, then down and away; nothing jumps
    tops, was = [], None
    bare = T.Knit(k.job)            # (the yarn swings about above it: it's looked at further on)
    bare._yarn = lambda *a: None
    for i in range(0, round(L * fps)):
        f = k.frame(i / fps, L)
        a = bare.frame(i / fps, L).getchannel("A").point([0] * 200 + [255] * 56)
        box = a.crop((300, 0, 420, K.G)).getbbox()
        tops.append(box[1] if box else K.G)
        small = f.resize((160, 50), Image.BOX)
        if was is not None:
            d = ImageChops.difference(small, was).getchannel("A")
            assert sum(d.getdata()) / 8000 < 22, f"something jumps at {i / fps:.2f} s: {sum(d.getdata()) / 8000:.0f}"
        was = small
    climb, still = tops[round(k.UP * fps):round(k.DONE * fps)], tops[round((k.LEFT + 0.1) * fps):round((L - k.OUT) * fps)]
    rest, loose = tops[round((k.DONE + 0.47) * fps):round(k.LEAVE * fps) + 1], tops[round(k.LEAVE * fps):round(k.LEFT * fps)]
    assert max(rest) - min(rest) <= 1 and max(abs(b - a) for a, b in zip(loose, loose[1:])) <= 14, f"it doesn't let go gently: {rest} {loose}"
    away = tops[round((L - k.OUT) * fps):]
    assert max(b - a for a, b in zip(climb, climb[1:])) <= 2 and max(a - b for a, b in zip(climb, climb[1:])) <= 7, "the needles don't climb smoothly"
    assert climb[0] - climb[-1] > 120 and max(still) - min(still) <= 1, f"it doesn't come to rest: {min(still)} {max(still)}"
    assert all(b >= a - 1 for a, b in zip(away, away[1:])) and away[-1] == K.G and max(b - a for a, b in zip(away, away[1:])) < 40, "something comes back at the end"
    # the needles stick out of both sides, and meet in the middle
    end = bare.frame(k.LEAVE - 0.05, L)
    for x in (k.x0 - 22, K.W - k.x0 + 12):
        col = end.crop((x, 80, x + 1, K.G)).getchannel("A").point([0] * 200 + [255] * 56).getbbox()     # (below the yarn)
        assert col and col[3] - col[1] < 60, f"there's no needle at {x}: {col}"
    mid = end.crop((K.W // 2 - 60, 0, K.W // 2 - 20, K.G)).getchannel("A").getbbox()[1]
    side = end.crop((k.x0 + 20, 0, k.x0 + 60, K.G)).getchannel("A").getbbox()[1]
    assert side - mid > 20, "the needles don't meet in the middle"
    # the live stitches are there, a loop for each; and they don't flip from one row to the next, they run into it
    assert all(x.width == k.cols * k.SW for x in k.loops)
    real, seen = T.put, []
    T.put = lambda base, im, x, y, *a: (seen.append((im, round(x), round(y))), real(base, im, x, y, *a))[1]
    strips = []
    for i in range(66, 84):
        seen.clear()
        k.frame(i / fps, L)
        got = [(im, x, y) for im, x, y in seen if im.width == k.cols * k.SW and im.height == k.LOOP + 2]
        assert len(got) == 1 and got[0][1] == k.x0, "the stitches aren't all on the needles"
        strips.append(got[0][0].crop((0, 6, k.cols * k.SW, 12)).resize((k.cols, 1), Image.BOX).convert("RGB"))
    T.put = real
    flips = [max(ImageStat.Stat(ImageChops.difference(a, b)).mean) for a, b in zip(strips, strips[1:])]
    assert max(flips) < 34 and min(flips) > 0, f"a row changes all at once: {[round(x) for x in flips]}"
    # nothing's placed on whole pixels while it creeps: a needle moved by a third of one isn't where it was
    def middle(y):
        im, _x, y0 = k._laid(k.wood[1], 3.0, 1, 30, 100.0, y)
        rows = im.getchannel("A").resize((1, im.height), Image.BOX).getdata()
        return y0 + sum(i * v for i, v in enumerate(rows)) / max(1, sum(rows))
    mids = [middle(60 + q / 5) for q in range(6)]
    assert all(0.08 < b - a < 0.33 for a, b in zip(mids, mids[1:])), f"it moves in jumps: {mids}"
    # the yarn's a yarn from each side, and its twist goes along with it
    for side, box in (("left", (0, 0, 90, K.G)), ("right", (K.W - 90, 0, K.W, K.G))):
        one, two = k.frame(2.5, L).crop(box), k.frame(2.5 + 1 / fps, L).crop(box)
        assert one.getchannel("A").getbbox() and one.tobytes() != two.tobytes(), f"there's no yarn on the {side}, or it's still"
    fed = [k._fed(i / fps) for i in range(round(L * fps))]
    assert all(b >= a for a, b in zip(fed, fed[1:])) and fed[-1] == fed[round((k.DONE + 0.5) * fps)] and max(abs(c - 2 * b + a) for a, b, c in zip(fed, fed[1:], fed[2:])) < 0.25, "the yarn jerks"
    # the needles stay in the stitches all along them, however the hands go
    for q in range(12):
        ph = q / 12
        for sd, x in ((0, k.x0 + 30), (1, K.W - k.x0 - 30), (0, K.W // 2 - 170), (1, K.W // 2 + 170)):
            b = K.blank()
            k._yarn, keep = (lambda *a: None), k._yarn
            k._points(b, K.blank(), 250, 1.0, ph, 1.0)
            k._yarn = keep
            col = b.crop((x, 0, x + 1, K.G)).getchannel("A").point([0] * 200 + [255] * 56).getbbox()
            at = 250 - k._rise(x, 1.0, ph, 1.0)
            assert col and col[1] - 9 < at < col[3] + 13, f"the stitches aren't on the needle at {x}: {col} {at:.0f}"
    # the cloth hangs from them: pulled up in the middle, and straight again further down
    k._points, keep = (lambda *a: None), k._points
    bare = k.frame(k.LEAVE - 0.05, L).getchannel("A").point([0] * 200 + [255] * 56)
    k._points = keep
    mid_, side_ = (bare.crop((x, 0, x + 40, K.G)).getbbox()[1] for x in (K.W // 2 - 20, k.x0 + 20))
    assert 20 < side_ - mid_ < 50, f"it isn't hung from the needles: {mid_} {side_}"
    # the points and the yarn move by themselves, smoothly, while it's being knitted; and not once it's done
    def points(q, live):
        b = K.blank()
        k._points(b, K.blank(), 200, 1.0, q, live)
        return b.crop((K.W // 2 - 90, 110, K.W // 2 + 90, 210))
    poses = [points(q / 16, 1.0) for q in range(17)]
    diff = [sum(ImageChops.difference(a, b).convert("L").getdata()) for a, b in zip(poses, poses[1:])]
    assert min(diff) > 0 and max(diff) < 14 * min(diff), f"the hands jerk: {diff}"
    assert poses[0].tobytes() == poses[16].tobytes(), "one stitch doesn't run into the next"
    assert points(0.2, 0.0).tobytes() == points(0.7, 0.0).tobytes(), "they don't rest"
    # the second yarn's color changes over a row or two
    cols = [k._other(i / 10) for i in range(k.rows * 10)]
    assert max(max(abs(a - b) for a, b in zip(p, q)) for p, q in zip(cols, cols[1:])) < 60 and len(set(cols)) > 3, "a yarn pops in and out"
    # and then they're drawn out: straight back along themselves, gently, and they don't come back; the stitches close behind them
    out_ = [k.drawn(i / fps) for i in range(round(L * fps))]
    assert out_[math.floor(k.LEAVE * fps)] == 0 and out_[-1] == 1 and all(b >= a for a, b in zip(out_, out_[1:]))
    go_ = [b - a for a, b in zip(out_, out_[1:])]
    assert max(go_) * k.AWAY < 42 and max(abs(b - a) for a, b in zip(go_, go_[1:])) * k.AWAY < 4, "the needles are snatched away"
    laid, where = k._laid, []
    k._laid = lambda im, deg, px, py, x, y: (where.append((deg, x, y)), laid(im, deg, px, py, x, y))[1]
    for i in range(round((k.DONE + 0.6) * fps), round(k.LEFT * fps)):
        k.frame(i / fps, L)
    k._laid = laid
    for side, way in ((where[0::2], -1), (where[1::2], 1)):
        assert len({round(d, 3) for d, _x, _y in side}) == 1, "they turn as they go"
        assert all((b[1] - a[1]) * way >= -1e-6 for a, b in zip(side, side[1:])) and (side[-1][1] - side[0][1]) * way > 700, "they go the wrong way, or not all of it"
        d, x0_, y0_ = side[0]
        for _d, x_, y_ in side[1:]:
            assert abs((y_ - y0_) - abs(x_ - x0_) * math.tan(math.radians(abs(d)))) < 0.5, "they don't go along themselves"
    for t in (k.LEFT + 0.05, k.LEFT + 1, L - 0.6):
        f = k.frame(t, L)
        for box in ((0, 0, k.x0 - 20, K.G), (K.W - k.x0 + 20, 0, K.W, K.G)):
            assert max(f.crop(box).getchannel("A").getdata()) < 130, f"something's still there, or back, at {t:.1f} s"
    flat = k.frame(k.LEFT + 0.1, L).getchannel("A").point([0] * 230 + [255] * 26)
    tops_ = [flat.crop((x, 0, x + 30, K.G)).getbbox()[1] for x in range(k.x0 + 20, K.W - k.x0 - 50, 60)]
    assert max(tops_) - min(tops_) <= 2, f"it doesn't hang straight: {tops_}"
    put_, edges = T.put, []
    T.put = lambda base, im, x, y, *a: (edges.append((im, x, y)), put_(base, im, x, y, *a))[1]
    closed = []
    for t in (k.LEAVE - 0.1, (k.LEAVE + k.LEFT) / 2 - 0.15, (k.LEAVE + k.LEFT) / 2, k.LEFT):
        edges.clear()
        k.frame(t, L)
        e = [im for im, _x, _y in edges if im.size == k.chain.size]
        closed.append(sum(v > 128 for v in e[0].getchannel("A").resize((k.cols, 1), Image.BOX).point([0] * 60 + [255] * 196).getdata()) if e else 0)
        live_ = [im for im, _x, _y in edges if im.size == (k.cols * k.SW, k.LOOP + 2)][0]
        left_ = sum(v > 128 for v in live_.getchannel("A").resize((k.cols, 1), Image.BOX).point([0] * 60 + [255] * 196).getdata())
        assert abs(closed[-1] + left_ - k.cols) <= 8, f"a stitch is neither on the needle nor bound off: {closed[-1]} {left_}"
    T.put = put_
    assert closed[0] == 0 and 5 < closed[1] < closed[2] < k.cols and closed[3] >= k.cols - 1, f"they don't close behind the needles: {closed}"
    # the yarn hangs: it isn't jelly
    yarns, keep = [], k._yarn
    k._yarn = lambda on, pts, *a: yarns.append(pts)
    for q in range(16):
        k._points(K.blank(), K.blank(), 200, 1.0, q / 16, 1.0)
    k._yarn = keep
    for side in (yarns[0::2], yarns[1::2]):
        for f in range(2, 61):
            ys = [pts[f][1] for pts in side]
            assert max(ys) - min(ys) < 15, f"the yarn bounces {max(ys) - min(ys):.0f} at {f}"
        ends = [pts[58][1] for pts in side]
        assert 0.3 < max(ends) - min(ends) < 5
    # the cloth doesn't shiver as it's knitted: the words well below the needles are exactly where they were
    words_ = [k.frame(2.6 + i / fps, L).crop((300, 330, 980, 396)) for i in range(6)]
    assert all(ImageStat.Stat(ImageChops.difference(a, b).convert("L")).mean[0] < 0.35 for a, b in zip(words_, words_[1:])), "the words shiver"
    # it comes and goes by fractions of a pixel, and what's moving is blurred; what's still is sharp
    heights = []
    for i in range(9):
        f = k.frame(L - k.OUT + 0.05 + i / 120, L).getchannel("A").crop((600, 0, 640, K.G)).resize((1, K.G), Image.BOX).getdata()
        heights.append(sum(f) / 255)
    assert all(b < a for a, b in zip(heights, heights[1:])), f"it goes by whole pixels: {heights}"
    assert k.shutter(4.6, L) >= 4 and k.shutter(2.0, L) >= 2 and k.shutter(7.5, L) == 1 and T.Record({"title": "A", "label": "B", "t": DEC}).shutter(1, L) == 1
    sharp, soft = k.frame(4.6, L), k.shown(4.6, L)
    edge = lambda im: ImageStat.Stat(im.getchannel("A").crop((0, 90, K.W, 150)).filter(ImageFilter.FIND_EDGES)).mean[0]     # noqa: E731
    assert soft.tobytes() != sharp.tobytes() and edge(soft) < edge(sharp), "the needles aren't blurred as they go"
    assert k.shown(7.5, L).tobytes() == k.frame(7.5, L).tobytes()
    half = Image.new("RGBA", (4, 4), (200, 0, 0, 255))
    two = types.SimpleNamespace(frame=lambda t, L_: half if t < 1 else Image.new("RGBA", (4, 4), (0, 0, 0, 0)), shutter=lambda t, L_: 2)
    px = T.Style.shown(two, 0.995, 9).getpixel((1, 1))
    assert abs(px[3] - 128) <= 1 and abs(px[0] - 200) <= 3, f"edges go dark when they're blurred: {px}"
    for title in ("Elf", "", "A" * 120):
        x = T.Knit({"title": title, "label": title * 2, "t": DEC})
        assert x.frame(5, 10).getbbox() and x.hh < K.G - 70 and all(len(set(r)) <= 2 for r in x.grid)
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
    assert "29.97 fps" in r, f"it isn't at the stream's rate, so frames get dropped: {r}"
    assert f"{sp['W']}x{sp['G'] * 2}" in r and os.path.isfile(sp["still"]), r
    print("making one: OK")


async def check_folders():
    """Your Christmas music can be a folder: it's found by where Plex says the songs are."""
    for path, want in (("/mnt/m/Music/Christmas Music/Wham/Last.flac", "/mnt/m/Music/Christmas Music"), ("/m/Christmas/Buble/Christmas/01.mp3", "/m/Christmas"),
                       (r"D:\Music\Xmas\a.mp3", r"D:\Music\Xmas"), ("/m/Music/Pop/Last Christmas.mp3", ""), ("/m/Noelle Band/x.mp3", ""), ("/m/Holiday Music/x.mp3", "/m/Holiday Music"),
                       ("/m/Billie Holiday/x.mp3", ""), ("", "")):
        assert M.folder_of(path) == want, (path, M.folder_of(path))
    app = make_app([track("Nobody", "On A Playlist")])
    lib = [track(f"Singer {i}", f"Carol {i}", path=f"/music/Christmas Music/{i}.flac") for i in range(5)] + [track("Sufjan", f"Song {i}", path=f"/music/Sufjan/Songs for Christmas/{i}.flac") for i in range(3)]
    lib += [track("Band", f"Rock {i}", path=f"/music/Band/{i}.flac") for i in range(9)] + [{"type": "track", "title": "x"}]
    asked = []
    plex = app.plex()

    async def sections():
        return [{"id": "1", "type": "show", "title": "TV"}, {"id": "5", "type": "artist", "title": "Music"}]

    async def items(sec, kind):
        asked.append((sec, kind))
        for t in lib:
            yield t
    plex.sections, plex.items = sections, items
    app.plex = lambda: plex
    xm, m = app.xmas_music, app.music
    youtube.search, youtube.available = lambda q, n: [], lambda: True
    try:
        xm.start("folder:/music/Christmas Music")
        raise SystemExit("took a folder before it had looked")
    except ValueError:
        pass
    f = await xm.folders()
    assert [(x["title"], x["count"], x["path"]) for x in f] == [("Christmas Music", 5, "/music/Christmas Music"), ("Songs for Christmas", 3, "/music/Sufjan/Songs for Christmas")], f
    await xm.folders()
    assert asked == [("5", 10)], "Plex was asked for all its music twice"
    await xm.folders(again=True)
    assert len(asked) == 2
    for bad in ("folder:/music/Band", "folder:/etc", "folder:", "folder:/music/Christmas Music/.."):
        try:
            xm.start(bad)
            raise SystemExit("took " + bad)
        except ValueError:
            pass
    xm.start(f[0]["id"], f[0]["title"])
    await m.task
    assert m.progress["error"] == "" and [s["title"] for s in xm.summary()["songs"]] == [f"Carol {i}" for i in range(5)], m.progress
    assert app.cfg.data["xmas_music"]["playlist"] == {"id": "folder:/music/Christmas Music", "title": "Christmas Music", "count": 5}
    print("a folder of it: OK")


async def check_several(app):
    """A few backgrounds at once, and what they look like."""
    xm, m = app.xmas_music, app.music
    for b in xm.backgrounds():
        xm.remove_background(b["id"])
    when = {}
    youtube.posted = lambda url: {"id": url[-11:], "title": "Cozy " + url[-1], "uploader": "Somebody", "date": when.get(url[-11:], "20190101"), "duration": 60.0}
    ids = [f"bbbbbbbbbb{i}" for i in range(4)]
    url = lambda i: "https://www.youtube.com/watch?v=" + i      # noqa: E731
    when[ids[1]] = "20240101"
    xm.start_backgrounds([url(i) for i in ids] + [url(ids[0]), "nonsense"])
    await m.task
    assert m.progress["error"] == "" and [b["id"] for b in xm.backgrounds()] == [ids[0], ids[2], ids[3]], m.progress
    assert any("2024" in x for x in m.progress["log"]) and m.progress["log"][-1] == "Got 3 of 4 backgrounds." and m.progress["done"] == m.progress["total"] == 4, m.progress
    for bad in ([url(ids[0]), url(ids[2])], ["x", "y"], []):
        try:
            xm.start_backgrounds(bad)
            raise SystemExit(f"took {bad}")
        except (ValueError, IndexError):
            pass
    import httpx
    asked, real = [], httpx.AsyncClient

    class C:
        def __init__(self, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            pass

        async def get(self, u):
            asked.append(u)
            return types.SimpleNamespace(status_code=404 if "/mq2" in u and ids[2] in u else 200, content=b"\xff\xd8jpeg" if ids[3] not in u else b"<html>")
    httpx.AsyncClient = C
    try:
        f = await xm.thumb(ids[0])
        assert open(f, "rb").read() == b"\xff\xd8jpeg" and asked == [f"https://i.ytimg.com/vi/{ids[0]}/mq2.jpg"]
        assert await xm.thumb(ids[0]) == f and len(asked) == 1, "asked for it again"
        assert await xm.thumb(ids[2]) and asked[-1].endswith("/mqdefault.jpg")
        assert await xm.thumb(ids[3]) is None, "kept something that isn't a picture"
        assert await xm.thumb(M.IDEAS[0]["id"])
        n = len(asked)
        ran, spawn = [], asyncio.create_subprocess_exec

        async def spy(*a, **kw):
            ran.append(a)
            return await spawn(*a, **kw)
        asyncio.create_subprocess_exec = spy
        for bad in ("ccccccccccc", "../../secrets", "", "hearth.jpg"):
            assert await xm.thumb(bad) is None
        asyncio.create_subprocess_exec = spawn
        assert not ran, "tried to draw something there isn't"
        assert len(asked) == n, "asked YouTube for something nobody offered"
    finally:
        httpx.AsyncClient = real
    for k in Z.SCENES:
        assert Image.open(await xm.thumb(k)).size == (480, 270), k
    print("several at once, and what they look like: OK")


async def check_own_videos():
    """Videos you add yourself: a link or a file, for a song on the list or a new one."""
    for t, w, want in (("Wham! - Last Christmas (Official Video)", "WhamVEVO", ("Wham!", "Last Christmas")), ("Feliz Navidad", "José Feliciano - Topic", ("José Feliciano", "Feliz Navidad")),
                       ("Mariah Carey – All I Want for Christmas Is You [4K Remaster]", "", ("Mariah Carey", "All I Want for Christmas Is You")), ("Run-D.M.C. - Christmas In Hollis", "x", ("Run-D.M.C.", "Christmas In Hollis")),
                       ("", "", ("Unknown artist", "Untitled"))):
        assert M.guess(t, w) == want, (t, M.guess(t, w))
    for f in (music.OWN / "Christmas").glob("*.*"):
        f.unlink() if f.is_file() else None
    tracks = [track("Wham!", "Last Christmas"), track("Brenda Lee", "Jingle Bell Rock")]
    app = make_app(tracks)
    app.ffmpeg.ffprobe = FF.replace("ffmpeg.exe", "ffprobe.exe") if FF.endswith(".exe") else "ffprobe"
    xm, m = app.xmas_music, app.music
    m.index.clear()
    youtube.search, youtube.available = lambda q, n: [], lambda: True
    xm.start("2", "x")
    await m.task
    w, b = music.key_of("Wham!", "Last Christmas"), music.key_of("Brenda Lee", "Jingle Bell Rock")
    info = {"aaaaaaaaaa1": ("Wham! - Last Christmas (Official Video)", "Wham!", 260), "aaaaaaaaaa2": ("Some upload", "Somebody", 200), "aaaaaaaaaa3": ("Run-D.M.C. - Christmas In Hollis", "RunDMC", 180),
            "aaaaaaaaaa4": ("Yule log", "x", 36000), "aaaaaaaaaa5": ("Brenda Lee - Jingle Bell Rock", "x", 130), "aaaaaaaaaa6": ("Darlene Love - Christmas (Baby Please Come Home) [Live on Letterman]", "x", 200)}

    def posted(url):
        if url[-11:] not in info:
            raise RuntimeError("Video unavailable")
        t, u, d = info[url[-11:]]
        return {"id": url[-11:], "title": t, "uploader": u, "date": "2024", "duration": float(d)}
    youtube.posted = posted
    youtube.expand = lambda url, n: [{"id": i, "title": info[i][0], "uploader": info[i][1], "duration": info[i][2], "url": ""} for i in ("aaaaaaaaaa5", "aaaaaaaaaa6", "aaaaaaaaaa4")]
    got = []

    def download(url, folder, name, *_a, **_k):
        got.append(url[-11:])
        os.makedirs(folder, exist_ok=True)
        f = os.path.join(folder, name + ".mp4")
        open(f, "wb").write(b"x" * 20)
        return f, {}
    youtube.download = download
    link = lambda i: "https://www.youtube.com/watch?v=" + i     # noqa: E731
    for bad in (([], w), (["http://x"], w), ([link("aaaaaaaaaa1"), link("aaaaaaaaaa2")], w), ([link("aaaaaaaaaa1")], "nobody|nothing"), ([], ""), (["https://evil.com/watch?v=aaaaaaaaaa1"], ""),
                (["https://www.youtube.com/playlist?list=PL1234567890"], w), (["file:///etc/passwd"], "")):
        try:
            xm.start_videos(*bad)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    # the picture: 720 unless you say otherwise, and what came at less can be had again without losing it meanwhile
    tall = []

    def at(url, folder, name, ff, p, stop, height, *_a, **_k):
        tall.append(height)
        return download(url, folder, name)
    youtube.download = at
    assert xm.height() == 720 and xm.summary()["quality"] == 720
    xm.start_videos([link("aaaaaaaaaa2")], w)
    await m.task
    assert tall == [720] and m.index[w]["h"] == 720 and not xm.lower(m.index[w])
    for bad in (0, 144, 2160, "720", None):
        try:
            xm.set_height(bad)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    xm.set_height(1080)
    assert xm.lower(m.index[w]) and [s["lower"] for s in xm.summary()["songs"]] == [True, False]
    try:
        m.start_download([w], 10 ** 9)
        raise SystemExit("downloaded what it has")
    except ValueError:
        pass
    f, there = music.OWN / m.index[w]["file"], []

    def slow(*a, **k):
        there.append(f.is_file())
        return at(*a, **k)
    youtube.download = slow
    m.start_download([w], 10 ** 9, True)
    await m.task
    assert tall == [720, 1080] and there == [True] and f.is_file() and m.index[w]["h"] == 1080 and not xm.lower(m.index[w]), "there's a moment with no video"
    m.index[w].pop("h")             # (one from before this could be chosen was 480)
    assert xm.lower(m.index[w])
    xm.start("2", "x")
    await m.task
    m.index[w]["up"] = True
    assert not xm.lower(m.index[w]), "a file of your own is to be replaced from YouTube"
    m.index[w].pop("up")
    xm.set_height(480)
    assert not xm.lower(m.index[w])
    app.cfg.data["xmas_music"]["quality"] = "junk"
    assert xm.height() == 720
    other = music.key_of("Korn", "Blind")     # MTV's are still as they aired
    m.index[other] = {"artist": "Korn", "title": "Blind", "album": "", "label": "", "year": 1994, "vid": {"id": "kkkkkkkkkkk", "url": link("kkkkkkkkkkk")}}
    m.start_download([other], 10 ** 9)
    await m.task
    assert tall[-1] == 480
    del m.index[other]
    xm.remove(w)
    got.clear()
    youtube.download = download
    # a link for a song: whatever it's called, it's that song's, and it's downloaded
    xm.start_videos([link("aaaaaaaaaa2")], w)
    await m.task
    r = m.index[w]
    assert m.progress["error"] == "" and m.have(r) and r["title"] == "Last Christmas" and r["vid"]["id"] == "aaaaaaaaaa2" and got == ["aaaaaaaaaa2"], (m.progress, r)
    first = music.OWN / r["file"]
    xm.start_videos([link("aaaaaaaaaa1")], w)       # a different one takes its place
    await m.task
    assert not first.exists() and m.have(r) and r["vid"]["id"] == "aaaaaaaaaa1" and got[-1] == "aaaaaaaaaa1"
    xm.start_videos([link("aaaaaaaaaa1")], w)
    await m.task
    assert len(got) == 2, "downloaded the same one again"
    # looking again doesn't undo what you chose, or lose what you added
    xm.start_videos([link("aaaaaaaaaa3"), link("aaaaaaaaaa4"), link("zzzzzzzzzzz"), link("aaaaaaaaaa3"), "https://www.youtube.com/playlist?list=PL1234567890"])
    await m.task
    names = [(s["artist"], s["title"], s["have"], s["own"]) for s in xm.summary()["songs"]]
    assert names == [("Wham!", "Last Christmas", True, False), ("Brenda Lee", "Jingle Bell Rock", True, False), ("Run-D.M.C.", "Christmas In Hollis", True, True),
                     ("Darlene Love", "Christmas (Baby Please Come Home) [Live on Letterman]", True, True)], names
    assert "aaaaaaaaaa4" not in got and any("half an hour" in x for x in m.progress["log"]), "a ten-hour video was taken for a song"
    xm.start("2", "x")
    await m.task
    assert [(s["artist"], s["have"]) for s in xm.summary()["songs"]] == [("Wham!", True), ("Brenda Lee", True), ("Run-D.M.C.", True), ("Darlene Love", True)]
    # a file of your own
    up = music.OWN / "_up"
    up.mkdir(exist_ok=True)

    def clip(name, *extra, d=6):
        f = up / name
        subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=s=320x240:d={d}", *(extra or ("-f", "lavfi", "-i", f"sine=d={d}")), "-pix_fmt", "yuv420p", "-shortest", str(f)], check=True)
        return f
    old = music.OWN / m.index[b]["file"]
    side = M.fireside_file(m.index[b])
    side.parent.mkdir(parents=True, exist_ok=True)
    side.write_bytes(b"x")
    assert await xm.add_file("whatever.mp4", clip("p1.mp4"), b) == b
    r = m.index[b]
    assert not old.exists() and not side.exists() and m.have(r) and r["up"] and r["file"].startswith("Christmas/Brenda Lee - Jingle Bell Rock [yours-") and not (up / "p1.mp4").exists(), r
    assert music.credits_of(str(music.OWN / r["file"]))["artist"] == "Brenda Lee"
    k = await xm.add_file("The Waitresses - Christmas Wrapping.mkv", clip("p2.mkv"))
    assert (m.index[k]["artist"], m.index[k]["title"], m.index[k]["own"]) == ("The Waitresses", "Christmas Wrapping", True) and m.index[k]["file"].endswith(".mkv")
    n = len(m.index)
    silent = up / "p3.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:d=6", "-pix_fmt", "yuv420p", str(silent)], check=True)
    sound = up / "p4.mp4"
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=6", str(sound)], check=True)
    (up / "p5.mp4").write_bytes(b"not a video at all")
    for name, part, key in (("a.mp4", silent, ""), ("a.mp4", sound, ""), ("a.mp4", up / "p5.mp4", ""), ("a.exe", clip("p6.mp4"), ""), ("a.mp4", clip("p7.mp4", d=2), ""), ("a.mp4", clip("p8.mp4"), "no|song"), ("", clip("p9.mp4"), "")):
        try:
            await xm.add_file(name, part, key)
            raise SystemExit(f"took {name} {part.name}")
        except ValueError:
            pass
    assert len(m.index) == n, "a file that wasn't taken left a song behind"
    odd = await xm.add_file("../../../etc/AC:DC - Mistress? for <Christmas>.mp4", clip("p10.mp4"))
    f = (music.OWN / m.index[odd]["file"]).resolve()
    assert f.parent == (music.OWN / "Christmas").resolve(), f"it was put somewhere else: {f}"
    # its name can be put right, and it can be taken off again
    xm.rename(k, "  Waitresses ", "Christmas  Wrapping (1981)")
    assert (m.index[k]["artist"], m.index[k]["title"]) == ("Waitresses", "Christmas Wrapping (1981)") and music.credits_of(str(music.OWN / m.index[k]["file"]))["title"] == "Christmas Wrapping (1981)"
    for bad in ((k, "", "x"), (k, "x", " "), ("no|song", "a", "b")):
        try:
            xm.rename(*bad)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    f, g = music.OWN / m.index[k]["file"], music.OWN / m.index[w]["file"]
    xm.remove(k)
    assert not f.exists() and k not in m.index and not os.path.exists(f"{f}.mv.json")
    xm.remove(w)
    assert not g.exists() and w in m.index and not m.index[w].get("vid") and m.index[w]["v"] == music.V, "a song from your folder is gone, or its video's still there"
    try:
        xm.remove(k)
        raise SystemExit("removed it twice")
    except ValueError:
        pass
    xm._rescan.cancel()
    print("videos you add: OK")


def tune(path, seed, secs):
    import random
    import struct
    import wave
    r_, sr, o, t_ = random.Random(seed), 16000, [], 0.0
    while t_ < secs:
        n, fs = r_.choice([0.22, 0.33, 0.45, 0.6]), [r_.choice([220, 247, 262, 294, 330, 349, 392, 440, 494, 523]) * m_ for m_ in (1, r_.choice([1.26, 1.5]), 2)]
        o += [int(6500 * math.exp(-3.2 * i / (n * sr)) * sum(math.sin(2 * math.pi * f * i / sr) for f in fs) / 3) for i in range(int(n * sr))]
        t_ += n
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(struct.pack(f"<{len(o)}h", *o))


async def check_sync():
    """A video lined up with your own copy of the song: found by listening, cut to it, and given its sound."""
    from app import xmasalign as A
    probe = FF.replace("ffmpeg.exe", "ffprobe.exe") if FF.endswith(".exe") else "ffprobe"
    D = os.path.join(os.environ["RERUN_DATA"], "sync")
    os.makedirs(D, exist_ok=True)
    song, talk, other = (os.path.join(D, n) for n in ("song.wav", "talk.wav", "other.wav"))
    tune(song, 1, 50)
    tune(talk, 2, 24)
    tune(other, 3, 70)
    ls = A.seconds(probe, song)

    def video(name, chain="anull", rate=1.0, intro=24.0, noise=0.00001):     # red while they talk, green for the song, blue after
        f = os.path.join(D, name)
        n = ls * rate
        subprocess.run([FF, "-v", "error", "-y", "-i", talk, "-i", song, "-f", "lavfi", "-i", f"anoisesrc=d=130:a={noise}", "-filter_complex",
                        f"[0]atrim=0:{intro},asetpts=N/SR/TB[a];[1]{chain},atempo={1 / rate:.6f}[b];[0]atrim=0:9,asetpts=N/SR/TB[c];[a][b][c]concat=n=3:v=0:a=1[d];[d][2]amix=inputs=2:duration=first:normalize=0[o];"
                        f"color=red:s=320x240:r=25:d={intro}[x];color=lime:s=320x240:r=25:d={n:.3f}[y];color=blue:s=320x240:r=25:d=9[z];[x][y][z]concat=n=3[v]",
                        "-map", "[v]", "-map", "[o]", "-ar", "44100", "-c:a", "aac", "-b:a", "96k", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", f], check=True)
        return f
    for name, args, rate in (("plain.mp4", {}, 1.0), ("tinny.mp4", {"chain": "volume=0.25,highpass=f=300,lowpass=f=3000", "noise": 0.004}, 1.0), ("fast.mp4", {"rate": 0.96}, 0.96)):
        f = video(name, **args)
        got = A.align(FF, probe, song, f)
        assert abs(got.get("at", 99) - 24) < 0.06 and abs(got["rate"] - rate) < 0.002 and got["share"] > 0.8, (name, got)
    no = os.path.join(D, "no.m4a")
    subprocess.run([FF, "-v", "error", "-y", "-i", other, no], check=True)
    assert A.align(FF, probe, song, no).get("why"), "heard a song that isn't there"
    assert A.line([]) is None and A.line([(0, 5, 0.2)]) is None
    k_ = A.line([(0.0, 10.0, .9), (16.0, 26.0, .9), (32.0, 42.0, .9), (48.0, 3.0, .5)])
    assert abs(k_["at"] - 10) < 0.01 and abs(k_["rate"] - 1) < 0.001 and k_["share"] == 0.75

    app = make_app([track("Alvin", "Chipmunk Song", path=song), track("Wham!", "Last Christmas", path=other), track("No", "Copy")])
    app.ffmpeg.ffprobe = probe
    xm, m = app.xmas_music, app.music
    m.index.clear()
    youtube.search, youtube.available = lambda q, n: [], lambda: True
    xm.start("2", "x")
    await m.task
    c, w, n_ = (music.key_of(*x) for x in (("Alvin", "Chipmunk Song"), ("Wham!", "Last Christmas"), ("No", "Copy")))
    m.index[n_].update(part="", path="")
    for bad in ([], ["no"], [c]):
        try:
            xm.start_sync(bad)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    up = music.OWN / "_up"
    up.mkdir(exist_ok=True)

    def part(f):
        return shutil.copy(f, up / f"p{os.path.basename(f)}")
    for k, f in ((c, "plain.mp4"), (w, "plain.mp4"), (n_, "plain.mp4")):
        from pathlib import Path
        await xm.add_file("x.mp4", Path(part(os.path.join(D, f))), k)
    came = {k: music.OWN / m.index[k]["file"] for k in (c, w, n_)}

    def color(f, at):
        b = subprocess.run([FF, "-v", "error", "-ss", f"{at:.2f}", "-i", str(f), "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True).stdout
        px = Image.open(io.BytesIO(b)).convert("RGB").getpixel((160, 120))
        return "rgb"[px.index(max(px))] if max(px) > 60 else "-"
    xm.start_sync([c])
    await m.task
    r_ = m.index[c]
    out = music.OWN / r_["file"]
    assert m.progress["error"] == "" and r_["sync"]["by"] == "ear" and abs(r_["sync"]["at"] - 24) < 0.06 and r_["sync"]["sound"], (m.progress, r_)
    assert abs(A.seconds(probe, str(out)) - ls) < 0.15, "it isn't as long as the song"
    assert [color(out, t) for t in (0.8, 25, ls - 0.9)] == ["g", "g", "g"], "some of it isn't the song"
    back = A.align(FF, probe, song, str(out))
    assert abs(back["at"]) < 0.03 and back["like"] > 0.95 and back["share"] == 1, f"the sound isn't your copy, from the start: {back}"
    assert music.credits_of(str(out))["title"] == "Chipmunk Song" and (M.ORIGINALS / r_["orig"]).is_file() and xm.original(r_) == M.ORIGINALS / r_["orig"]
    assert [x for x in await scan_folder(str(music.OWN), "music_videos", Prober(probe)) if ".originals" in x["file"]] == [], "the one it came from is on the channel as well"
    # one that isn't your recording is left alone, and says so; a song you've no copy of can still be cut
    xm.start_sync([w])
    await m.task
    assert not m.index[w].get("sync") and came[w].is_file() and any("different recording" in x for x in m.progress["log"]), m.progress["log"]
    try:
        xm.start_sync([n_])
        raise SystemExit("lined up with nothing")
    except ValueError:
        pass
    for bad in ((-1, 20), (10, 12), (9000, None)):
        try:
            xm.start_sync([n_], *bad, False)
            raise SystemExit(f"took {bad}")
        except ValueError:
            pass
    xm.start_sync([n_], 20.0, 40.0, False)
    await m.task
    f = music.OWN / m.index[n_]["file"]
    assert abs(A.seconds(probe, str(f)) - 20) < 0.2 and [color(f, t) for t in (1, 3.2, 4.8, 19)] == ["r", "r", "g", "g"], "it isn't cut where it was said"
    # by hand, with your sound: from there, for as long as the song is
    xm.start_sync([w], 30.0, None, True)
    await m.task
    f = music.OWN / m.index[w]["file"]
    assert abs(A.seconds(probe, str(f)) - A.seconds(probe, other)) < 0.2 and A.align(FF, probe, other, str(f))["like"] > 0.95, "that isn't your copy's sound"
    # done again it starts from the video as it came; and it can be put back
    xm.start_sync([c], 0.0, 10.0, False)
    await m.task
    assert color(music.OWN / m.index[c]["file"], 5) == "r" and len(list(M.ORIGINALS.iterdir())) == 3
    xm.unsync(c)
    r_ = m.index[c]
    assert "sync" not in r_ and "orig" not in r_ and abs(A.seconds(probe, str(music.OWN / r_["file"])) - (33 + ls)) < 0.3 and music.credits_of(str(music.OWN / r_["file"]))["artist"] == "Alvin"
    try:
        xm.unsync(c)
        raise SystemExit("put it back twice")
    except ValueError:
        pass
    # looking again keeps it; a new video, or taking it off, clears what was kept of the old one
    xm.start("2", "x")
    await m.task
    assert m.index[w].get("sync") and m.index[w].get("orig")
    keep_ = M.ORIGINALS / m.index[w]["orig"]
    await xm.add_file("y.mp4", Path(part(os.path.join(D, "fast.mp4"))), w)
    assert not keep_.exists() and not m.index[w].get("sync")
    xm.remove(n_)
    assert list(M.ORIGINALS.iterdir()) == []
    xm.start_sync([c, w])
    await m.task
    assert m.index[c].get("sync") and not m.index[w].get("sync") and m.progress["log"][-1] == "1 of 2 lined up.", m.progress["log"]
    # Plex's token isn't in anything anybody sees, or on the command line of what listens
    argv, spawn = [], asyncio.create_subprocess_exec

    async def spy(*a, **kw):
        argv.append(a)
        return await spawn(*a, **kw)
    asyncio.create_subprocess_exec = spy
    await xm._listen("http://127.0.0.1:9/x?X-Plex-Token=SECRET", str(came[c]))
    asyncio.create_subprocess_exec = spawn
    assert argv and "SECRET" not in str(argv)
    xm._rescan.cancel()
    print("lined up with your copy: OK")


async def check_heard():
    """Only your recording: the videos found are listened to, and one that's live or another version isn't used."""
    D = os.path.join(os.environ["RERUN_DATA"], "sync")
    song, other, plain = (os.path.join(D, n) for n in ("song.wav", "other.wav", "plain.mp4"))
    live = os.path.join(D, "live.mp4")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x240:r=25", "-i", other, "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", live], check=True)
    for f in list((music.OWN / "Christmas").glob("*.*")) + list(M.ORIGINALS.glob("*")):
        f.unlink()
    tracks = [track("Alvin", "Chipmunk Song", path=song), track("Wham!", "Last Christmas", path=other), track("No", "Copy")]
    tracks[2]["Media"] = []
    app = make_app(tracks)
    app.ffmpeg.ffprobe = probe = FF.replace("ffmpeg.exe", "ffprobe.exe") if FF.endswith(".exe") else "ffprobe"
    xm, m = app.xmas_music, app.music
    m.index.clear()
    a, w, n_ = (music.key_of(*x) for x in (("Alvin", "Chipmunk Song"), ("Wham!", "Last Christmas"), ("No", "Copy")))
    vids = {"live0000000": ("Alvin", "Chipmunk Song", 9_000_000, live), "real0000000": ("Alvin", "Chipmunk Song", 100_000, plain),
            "wham0000000": ("Wham!", "Last Christmas", 1_000_000, plain), "nono0000000": ("No", "Copy", 1_000_000, plain)}

    def search(q, _n):
        return [{"id": i, "url": "https://www.youtube.com/watch?v=" + i, "title": f"{x[0]} - {x[1]} (Official Video)", "uploader": x[0], "views": x[2], "duration": 120}
                for i, x in vids.items() if q.startswith(x[0])]
    calls = []

    def download(url, folder, name, ff, prog=None, stop=None, height=720, part=None, sound=True, listen=False):
        calls.append((url[-11:], listen))
        os.makedirs(folder, exist_ok=True)
        f = os.path.join(folder, name + ".mp4")
        shutil.copy(vids[url[-11:]][3], f)
        return f, {"height": 240, "_most": 240}
    youtube.search, youtube.download, youtube.available = search, download, lambda: True
    xm.start("2", "x")
    await m.task
    A, W, N = m.index[a], m.index[w], m.index[n_]
    assert m.progress["error"] == "" and A["vid"]["id"] == "real0000000" and A["vid"]["heard"] > 0.9 and A["not"] == ["live0000000"], (m.progress, A)
    assert "vid" not in W and "different recording" in W["why"] and W["not"] == ["wham0000000"], W
    assert N["vid"]["id"] == "nono0000000" and "heard" not in N["vid"], "one you've no copy of can't be listened to: it's as before"
    assert sorted(calls) == [("live0000000", True), ("real0000000", True), ("wham0000000", True)], calls
    assert not list((music.OWN / "_new").glob("*")), "what it listened to was left behind"
    calls.clear()
    xm.start("2", "x")
    await m.task
    assert calls == [], "listened again to what it's heard"
    # downloaded: cut to the song, with your copy for its sound
    m.start_download([a], 10 ** 9)
    await m.task
    A = m.index[a]
    from app import xmasalign as AL
    out = music.OWN / A["file"]
    assert A["sync"]["by"] == "ear" and abs(A["sync"]["at"] - 24) < 0.06 and A["h"] == 240 and A["most"] == 240 and not xm.lower(A), A
    assert abs(AL.seconds(probe, str(out)) - AL.seconds(probe, song)) < 0.15 and AL.align(FF, probe, song, str(out))["like"] > 0.95
    # one from before it listened: if it isn't your recording, it goes, and if it is, it's lined up
    xm.unsync(a)
    A, W = m.index[a], m.index[w]
    A["vid"].pop("heard")
    shutil.copy(plain, music.OWN / "Christmas" / "wham.mp4")
    W.update(vid={"id": "oldw0000000", "url": "https://www.youtube.com/watch?v=oldw0000000"}, file="Christmas/wham.mp4", h=720)
    xm.start("2", "x")
    await m.task
    A, W = m.index[a], m.index[w]
    assert "file" not in W and "vid" not in W and W["not"] == ["wham0000000", "oldw0000000"] and not (music.OWN / "Christmas" / "wham.mp4").exists(), W
    assert any("wasn't your recording" in x for x in m.progress["log"]) and A["sync"]["by"] == "ear" and A["h"] == 240, (m.progress["log"], A)
    # a link of your own that's another recording is kept, with its own sound
    vids["mine0000000"] = ("Wham!", "Last Christmas", 1, plain)
    youtube.posted = lambda url: {"id": url[-11:], "title": "Some upload", "uploader": "x", "date": "2024", "duration": 120.0}
    xm.start_videos(["https://www.youtube.com/watch?v=mine0000000"], w)
    await m.task
    assert m.have(W) and W["vid"]["yours"] and "sync" not in W and any("keeps its own sound" in x for x in m.progress["log"]), (W, m.progress["log"])
    xm._rescan.cancel()
    print("only your recording: OK")


async def main():
    check_songs()
    await check_plex()
    app, tone = await check_finding()
    await check_fireside(app, tone)
    await check_behind(app)
    await check_several(app)
    await check_folders()
    await check_own_videos()
    await check_sync()
    await check_heard()
    await check_channel()
    await check_stream()
    check_looks()
    check_scenes()
    await check_clip()
    print("ALL CHRISTMAS MUSIC CHECKS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
