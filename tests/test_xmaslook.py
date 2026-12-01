"""Checks for the Christmas Channel's own on-air look: what it says and counts, that its clips are made once and never
hold a stream up, and that they land where they should over a show. Run: python tests/test_xmaslook.py (needs ffmpeg)"""
import asyncio
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from PIL import Image  # noqa: E402

from app import images, streaming, xmaslook as X  # noqa: E402
from app.channels import content_signature, normalize_channel  # noqa: E402
from app.ffmpeg import FFmpeg  # noqa: E402
from app.streaming import ChannelStream  # noqa: E402

FF = os.environ.get("RERUN_FFMPEG") or shutil.which("ffmpeg")
DEC = lambda d, h=20: datetime(2026, 12, d, h).timestamp()  # noqa: E731


def jpg(colour=(200, 30, 30), size=(400, 600)):
    b = io.BytesIO()
    Image.new("RGB", size, colour).save(b, "JPEG")
    return b.getvalue()


def ch(**kw):
    return normalize_channel({"id": "xm", "number": 301, "name": "Christmas Channel", "season": "christmas",
                              "rules": [{"type": "holiday", "key": "christmas"}], **kw})


def check_which():
    assert X.on(ch()), "a Christmas channel gets it without being asked"
    assert not X.on(ch(xlook=False)) and not X.on(ch(plan={"name": "abcfamily25", "year": 2008}))
    assert not X.on(normalize_channel({"id": "n", "name": "Nick", "rules": []})) and not X.on(ch(season="halloween"))
    assert content_signature(ch(seed=3)) == content_signature(ch(seed=3, xlook=False)), "switching it re-plans the channel"
    print("which channels: OK")


def same(a, b):
    return a.size == b.size and a.convert("RGBA").tobytes() == b.convert("RGBA").tobytes()


def check_words():
    assert X._words("") == ["Up Next"] and X._words("More after the break") == ["Stay Tuned"] and X._words("Coming up") == ["Coming Up"]
    assert X._words("Tonight at 8") == ["Tonight", "at 8"] and X._words("Tomorrow at 10:30") == ["Tomorrow", "at 10:30"]
    assert X._words("All-new, up next") == ["All-New", "Up Next"]
    key = lambda t="Elf", label="", when=DEC(5), name="C", art=None, n=11.0, who=None: X.spec(t, label, 720, when, name, who, art, n)["key"]  # noqa: E731
    assert key() == key(when=DEC(5, 9)), "the same day, the same clip"
    others = [key(t="Fred"), key(label="Tonight at 8"), key(when=DEC(6)), key(name="D"), key(art=jpg()), key(n=8.0)]
    assert key() not in others and len(set(others)) == 6, "a clip was reused for something else"
    assert key(n=10.9) == key(n=11.1), "a hair longer or shorter is the same clip"
    assert key(when=DEC(26)) == key(when=DEC(27)), "after Christmas there's nothing to count"
    sc = X.scene(720)
    globe = lambda t: X.Next(sc, "Elf", "", t).back  # noqa: E731
    assert not same(globe(DEC(1)), globe(DEC(2))) and not same(globe(DEC(24)), globe(DEC(25))), "the globe doesn't count"
    assert same(globe(DEC(25)), globe(DEC(26)))
    long = "Rudolph the Red-Nosed Reindeer and the Island of Misfit Toys: The Very Extended and Complete Holiday Edition"
    for title in ("M", "Elf", "How the Grinch Stole Christmas", long, "Supercalifragilisticexpialidociousnesses"):
        for art in (None, jpg(), jpg(size=(900, 300)), b"not a picture"):
            n = X.Next(sc, title, "", DEC(3), "Christmas Channel", None, art)
            right = n.char_x if n.char is not None else n.globe_x
            assert n.name_x + n.name.width <= right, f"{title}: the name runs into what's right of it"
            assert n.name_y >= sc.top and n.name_y + n.name.height <= sc.G - 30, f"{title}: the name is in the snow"
            assert n.sign_x + n.sign.width <= n.name_x + 4
            assert (n.char is None) == (art in (None, b"not a picture"))
    print("what it says: OK")


def check_frames():
    sc = X.scene(720)
    n = X.Next(sc, "Elf", "", DEC(3), "Christmas Channel", None, jpg())
    assert n.frame(0.0).crop((0, 0, 900, sc.G)).getbbox() is None, "something's there before it comes on"
    assert n.frame(X.LEN).crop((430, 0, 1280, sc.G)).getbbox() is None, "something's left behind"
    mid = n.frame(5.0)
    assert mid.getpixel((640, sc.G - 3))[3] == 255 and mid.getpixel((640, 4))[3] == 0
    lights, snow = (340, sc.top + 12, 860, sc.top + 40), sc.snow
    sc.snow = Image.new("RGBA", snow.size, (0, 0, 0, 0))
    assert not same(n.frame(5.0).crop(lights), n.frame(5.5).crop(lights)), "the lights don't twinkle"
    sc.snow = snow
    bar = (360, sc.G - 60, 840, sc.G - 45)
    assert not same(n.frame(5.0).crop(bar), n.frame(5.2).crop(bar)), "the snow doesn't fall"
    ball = (n.globe_x + 30, n.globe_y + 20, n.globe_x + 150, n.globe_y + 130)
    assert not same(n.frame(5.0).crop(ball), n.frame(5.2).crop(ball)), "the globe's snow doesn't fall"
    corner = mid.getpixel((n.globe_x + 2, n.globe_y + 2))
    assert corner[3] == 0, "the globe's snow falls outside the glass"
    sign = (n.sign_x, n.sign_y, n.sign_x + n.sign.width, sc.top - 30)
    assert n.frame(0.4).crop(sign).getbbox() is None and mid.crop(sign).getbbox(), "the sign doesn't pop up"
    for L in (6.0, 8.5):  # shorter ones still come and go
        assert n.frame(L / 2, L).crop(sign).getbbox() and n.frame(L, L).crop((430, 0, 1280, sc.G)).getbbox() is None
    st = X.still("Elf", 720, "", DEC(3), "Christmas Channel", None, jpg(), Image.new("RGB", (1280, 720), (9, 99, 9)))
    assert st.size == (1280, 720) and st.getpixel((640, 100))[:3] == (9, 99, 9)
    for H in (480, 1080):
        s = X.still("Elf", H, "", DEC(3))
        assert s.width == round(1280 * H / 720) // 2 * 2 and s.height % 2 == 0, (H, s.size)
    mark = Image.open(X.corner(720))
    assert mark.getchannel("A").getextrema()[1] < 190, "the corner mark should be see-through"
    a = mark.getchannel("A")
    assert max(a.crop((mark.width - 2, 0, mark.width, mark.height)).getextrema()) < 60, "the corner mark is cut off"
    print("what it draws: OK")


def ffrun(cmd, timeout=60):
    out = os.path.join(os.environ["RERUN_DATA"], "x.ts")
    with open(out, "wb") as fh:
        r = subprocess.run(cmd, stdout=fh, stderr=subprocess.PIPE, timeout=timeout)
    assert r.returncode == 0 and not r.stderr.strip(), r.stderr.decode(errors="replace")[-400:]
    return out


def grab(ts, t):
    r = subprocess.run([FF, "-v", "error", "-i", ts, "-ss", f"{t}", "-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "-"],
                       capture_output=True, timeout=60)
    return Image.open(io.BytesIO(r.stdout)).convert("RGB")


def near(a, b, by=22):
    return all(abs(x - y) <= by for x, y in zip(a, b))


def check_clip():
    sp = X.spec("Elf", "", 720, DEC(3), "Christmas Channel", None, jpg(), 6.0)
    assert not X.ready(sp)
    t = time.time()
    X.render(sp, FF)
    took = time.time() - t
    assert X.ready(sp) and not [f for f in os.listdir(X.FOLDER) if f.endswith(".part")]
    size = os.path.getsize(sp["file"])
    assert 100_000 < size < 4_000_000, size
    bg = os.path.join(os.environ["RERUN_DATA"], "bg.mkv")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x208040:s=1280x720:r=30:d=40", "-f", "lavfi", "-i",
                    "sine=d=40", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", bg], check=True, timeout=120)
    f = FFmpeg()
    f.detect()
    f.encoder_status = {"using": "none"}
    s = {"resolution": "720p", "video_kbps": 4000, "audio_kbps": 128, "hwaccel": "none"}
    green = grab(ffrun(f.media_cmd(bg, 0, 2, s, None, True)), 1.0).getpixel((640, 300))
    out = ffrun(f.media_cmd(bg, 0, 10, s, None, True, overlay={"anims": [X.anim(sp, 2.0)]}))
    want = X.Next(X.scene(720), "Elf", "", DEC(3), "Christmas Channel", None, jpg()).frame(3.0, 6.0)
    mid, G = grab(out, 5.0), sp["G"]
    for x, y in ((640, 715), (1200, 600), (100, 700), (560, 712)):
        c = want.getpixel((x, y - (720 - G)))
        assert c[3] == 255 and near(mid.getpixel((x, y)), c[:3]), f"({x},{y}): {mid.getpixel((x, y))}, not {c}"
    for x, y in ((640, 300), (640, 720 - G + 5), (20, 420), (1270, 400)):
        assert near(mid.getpixel((x, y)), green, 6), f"the show is covered at ({x},{y}): {mid.getpixel((x, y))}"
    assert near(grab(out, 2.2).getpixel((1200, 700)), green, 6), "it's already in place as it comes on"
    for t2 in (1.8, 8.3):
        assert near(grab(out, t2).getpixel((640, 700)), green, 6), f"it's on at {t2} s"
    # it never hangs, wherever in the piece it is, or with two (each of these has to finish)
    for ov in ([X.anim(sp, 0.5)], [X.anim(sp, 30.0)], [X.anim(sp, 4.0), X.anim(sp, 25.0)], [X.anim(sp, 38.0)]):
        ffrun(f.media_cmd(bg, 0, 39, s, None, True, overlay={"anims": ov, "logo": X.corner(720)}), 90)
    f2 = f.media_cmd(bg, 0, 3, s, None, True, overlay={"anims": [{**X.anim(sp, 1.0), "file": sp["file"] + "gone"}]})
    ffrun(f2)  # a clip that's gone is left out
    for bad, ff in (({**X.spec("Broken", "", 720, DEC(3)), "file": str(X.FOLDER / "nowhere" / "x.mp4")}, FF),
                    (X.spec("Broken too", "", 720, DEC(3)), FF + "-that-isnt-there")):
        try:
            X.render(bad, ff)
            raise AssertionError("a clip that couldn't be made was kept")
        except (OSError, RuntimeError):
            pass
        assert not X.ready(bad) and not [x for x in os.listdir(X.FOLDER) if x.endswith(".part")], "half a clip was left behind"
    fails, popen = X.spec("Fails", "", 720, DEC(3), n := "C", None, None, 6.0), subprocess.Popen
    X.subprocess = SimpleNamespace(PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL, Popen=lambda cmd, **kw: popen(
        [sys.executable, "-c", "import sys; open(sys.argv[1], 'wb').write(b'half'); sys.stdin.buffer.read(); sys.exit(3)", cmd[-1]], **kw))
    try:
        X.render(fails, FF)
        raise AssertionError("half a clip was kept as a whole one")
    except RuntimeError:
        pass
    finally:
        X.subprocess = subprocess
    assert n and not X.ready(fails) and not [x for x in os.listdir(X.FOLDER) if x.endswith(".part")], "half a clip was left behind"
    print(f"the clip: OK ({took:.1f} s to make 6 s, {size // 1024} KB)")


async def check_making():
    """Made once, one at a time, in the background; a stream waits only so long."""
    log, real, gate = [], X._make, asyncio.Event()

    async def fake(sp, ffmpeg):
        log.append(("start", sp["title"]))
        await gate.wait()
        if sp["title"] == "Broken":
            raise RuntimeError("no")
        with open(sp["file"], "wb") as fh:
            fh.write(b"x")
        log.append(("end", sp["title"]))
    X._make = fake
    try:
        a = X.spec("A", "", 720, DEC(4))
        t = X.prepare(a, FF)
        assert t and X.prepare(a, FF) is t, "made twice at once"
        began = time.monotonic()
        assert not await X.wait(a, FF, 0.2) and time.monotonic() - began < 1, "it waited longer than it said"
        assert not t.cancelled() and not t.done(), "giving up on waiting stopped it being made"
        gate.set()
        assert await X.wait(a, FF, 5) and X.prepare(a, FF) is None and log == [("start", "A"), ("end", "A")], log
        b = X.spec("Broken", "", 720, DEC(4))
        task = X.prepare(b, FF)
        assert not await X.wait(b, FF, 5) and task.done() and task.exception() is None, "a clip that couldn't be made"
        assert not X._making
    finally:
        X._make = real
    # for real, in a process of its own
    r = X.spec("Real", "Tonight at 8", 720, DEC(4), "Christmas Channel", None, jpg(), 6.0)
    order, popen = [], asyncio.create_subprocess_exec

    async def watch(*cmd, **kw):
        order.append(cmd)
        return await popen(*cmd, **kw)
    asyncio.create_subprocess_exec = watch
    beat, worst = time.monotonic(), 0.0

    async def heart():
        nonlocal beat, worst
        while True:
            worst, beat = max(worst, time.monotonic() - beat), time.monotonic()
            await asyncio.sleep(0.02)
    h = asyncio.create_task(heart())
    try:
        assert await X.wait(r, FF, 120), "it wasn't made"
    finally:
        asyncio.create_subprocess_exec = popen
        h.cancel()
    assert "app.xmaslook" in order[0] and worst < 0.5, f"everything else stopped for {worst:.2f} s while it was made"
    keep, X.KEEP = X.KEEP, 2
    try:
        for i in range(5):
            f = X.FOLDER / f"old{i}.mp4"
            f.write_bytes(b"x")
            os.utime(f, (1000 + i, 1000 + i))
        X.tidy()
        left = sorted(x.name for x in X.FOLDER.iterdir() if x.suffix in (".mp4", ".png"))
        assert len(left) == 2 and not any(x.startswith("old") for x in left), left
    finally:
        X.KEEP = keep
    print(f"making them: OK (nothing else waited more than {worst * 1000:.0f} ms)")


class Playout:
    def __init__(self, items, blocks):
        self.items, self.blocks = items, blocks

    def block_at(self, t):
        return next((b for b in self.blocks if b["s"] <= t < b["e"]), None)


async def check_stream():
    t = DEC(5)
    b1 = {"s": t, "e": t + 1500, "title": "Friends", "cats": ["Comedy"], "img": "sh1"}
    b2 = {"s": t + 1500, "e": t + 3000, "title": "Elf", "cats": ["Movie"], "img": "m1", "movie": True}
    item = {"s": t, "e": t + 1500, "k": "c", "m": "e1", "f": "/x.mkv", "t": "Friends"}
    p = Playout([item, {"s": t + 1500, "e": t + 3000, "k": "c", "m": "m1", "t": "Elf"}], [b1, b2])
    st = ChannelStream.__new__(ChannelStream)
    app = SimpleNamespace(cfg=SimpleNamespace(data={"stream": {"resolution": "720p"}, "metadata": {"online_lookups": False}}),
                          catalog=SimpleNamespace(items={}, shows={}, networks={}))
    st.mgr, st.cid = SimpleNamespace(app=app, ffmpeg=SimpleNamespace(ffmpeg=FF)), "xm"
    seen, ok = [], {"ready": True}
    real = X.prepare, X.wait, images.artwork, images.character_for, X.still_file

    async def wait(sp, ff, seconds):
        seen.append(("wait", sp["title"], seconds))
        return ok["ready"]

    async def artwork(app, mid):
        return jpg() if mid == "m1" else None
    X.prepare = lambda sp, ff: seen.append(("prepare", sp["title"], sp["label"], sp["channel"], bool(sp["art"])))
    X.wait, images.artwork, images.character_for = wait, artwork, lambda title, pick=None: None
    X.still_file = lambda sp: "/still.png"
    try:
        c = ch()
        st.cursor = t  # the start of the show: its clip is started, and nothing waits
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert ov["logo"] == X.corner(720), "not its own mark in the corner"
        assert ("prepare", "Elf", "", "Christmas Channel", True) in seen and not any(x[0] == "wait" for x in seen), seen
        assert [round(a["t0"]) for a in ov["anims"]] == [1468] and ov["anims"][0]["len"] == X.LEN, ov
        dur, end, cut = st._split_for_overlay(ov, 1500.0, t + 1500)
        assert round(dur) == 1466 and "anims" not in cut, "the piece should stop just before it"
        seen.clear()
        st.cursor = t + 1466  # the piece that has it
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert seen[-1][:2] == ("wait", "Elf") and 0 < seen[-1][2] <= streaming.XMAS_WAIT, seen
        assert round(ov["anims"][0]["t0"]) == 2 and not ov.get("banners")
        assert st._split_for_overlay(ov, 34.0, t + 1500)[2] is ov
        ok["ready"] = False  # it isn't made in time: the still one, in the same place, and the show goes on
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert not ov.get("anims") and ov["banners"][0]["file"] == "/still.png" and ov["banners"][0]["place"] == "edge", ov
        ok["ready"] = True
        st.patience = 60.0  # a preview waits for the real thing
        seen.clear()
        st.cursor = t + 1400
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert seen[-1][0] == "wait" and seen[-1][2] > 50 and ov["anims"]
        del st.patience
        seen.clear()
        for other in (ch(xlook=False), ch(plan={"name": "abcfamily25", "year": 2008}), ch(season="")):
            st.cursor = t + 1466
            ov = await st._overlay(other, p, 0, item, b1, t + 1500) or {}
            assert not seen and ov.get("logo") != X.corner(720), "another channel has the Christmas channel's look"
        app.cfg.data["stream"]["up_next"] = False
        assert not (await st._overlay(c, p, 0, item, b1, t + 1500) or {}).get("anims") and not seen, "Up next is off"
        app.cfg.data["stream"].update(up_next=True, screen_bug=False)
        assert "logo" not in await st._overlay(c, p, 0, item, b1, t + 1500), "the corner logo is off"
        # a piece with only a sliver of it left shows nothing
        st.cursor = t + 1495
        assert not (await st._overlay(c, p, 0, item, b1, t + 1500) or {}).get("anims")
    finally:
        X.prepare, X.wait, images.artwork, images.character_for, X.still_file = real
    print("on the air: OK")


def main():
    check_which()
    check_words()
    check_frames()
    check_clip()
    asyncio.run(check_making())
    asyncio.run(check_stream())
    print("ALL CHRISTMAS LOOK CHECKS PASSED")


main()
