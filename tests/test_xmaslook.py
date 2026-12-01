"""Checks for the Christmas Channel's own on-air look: what it says and counts, that its clips are made once and never
hold a stream up, and that they land where they should over a show. Run: python tests/test_xmaslook.py (needs ffmpeg)"""
import asyncio
import io
import math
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

from app import images, streaming, xmaskit as K, xmaslook as X, xmasstyles as S  # noqa: E402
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


def job(title="Elf", label="", t=None, who=None, photo="", picture=None):
    return {"title": title, "label": label, "t": DEC(3) if t is None else t, "character": who, "photo": photo, "picture": picture}


WHO = os.path.join(os.environ["RERUN_DATA"], "who.png")


def check_words():
    assert S.words("") == "Up next" and S.words("More after the break") == "Stay tuned" and S.words("Coming up") == "Coming up"
    assert S.words("Tonight at 8") == "Tonight at 8" and S.words("All-new, up next") == "All new, up next"
    assert S.quiet("20 days till Christmas") == "20 days till Christmas" and S.quiet("Up Next") == "up next" and S.quiet("Merry Christmas") == "merry Christmas"
    assert S.countdown(DEC(1)) == "24 days till Christmas" and S.countdown(DEC(23)) == "2 days till Christmas"
    assert S.countdown(DEC(24)) == "Christmas is tomorrow" and S.countdown(DEC(25)) == "Merry Christmas"
    assert S.countdown(DEC(26)) == "Happy holidays"
    Image.new("RGBA", (200, 300), (255, 0, 0, 255)).save(WHO)
    for st in X.DEFAULT:
        key = lambda t="Elf", label="", when=DEC(5), n=11.0, who=None, st=st: X.spec(t, label, 720, when, who, n, style=st)["key"]  # noqa: E731
        assert key() == key(when=DEC(5, 9)), "the same day, the same clip"
        others = [key(t="Fred"), key(label="Tonight at 8"), key(when=DEC(6)), key(n=8.0), key(who=WHO)]
        assert key() not in others and len(set(others)) == 5, "a clip was reused for something else"
        assert key(n=10.9) == key(n=11.1), "a hair longer or shorter is the same clip"
        assert (key(when=DEC(26)) == key(when=DEC(27))) == (st != "snapshot"), "after Christmas only a snapshot's date changes"
        assert key(who="/nowhere.png") == key()
    assert len({X.spec("Elf", "", 720, DEC(5), style=st)["key"] for st in X.DEFAULT}) == 4
    print("what it says: OK")


def check_turns():
    assert X.turns(None) == X.turns({}) == ["torn", "snapshot", "cutpaper", "photo"]
    assert X.turns({"xmas_styles": ["photo", "torn"]}) == ["torn", "photo"] and X.turns({"xmas_styles": ["gone"]}) == X.DEFAULT
    shows = [f"Show {i}" for i in range(200)]
    used = [X.choose(b, a, X.DEFAULT) for a, b in zip(shows, shows[1:])]
    n = {s: used.count(s) for s in X.DEFAULT}
    assert min(n.values()) > 25, f"one of them hardly comes up: {n}"
    for a, b in zip(shows, shows[1:]):
        assert X.choose(b, a, X.DEFAULT) == X.choose(b, a, X.DEFAULT)
        assert X.choose(b, a, X.DEFAULT) != X.choose(a, "", X.DEFAULT), "the same look twice running"
        assert X.choose(b, a, ["photo"]) == "photo" and X.choose(b, a, ["torn", "photo"]) in ("torn", "photo")
    assert X.spec("Show 1", "", 720, DEC(5), before="Show 0")["style"] == X.choose("Show 1", "Show 0", X.DEFAULT)
    assert X.spec("Show 1", "", 720, DEC(5), allowed=["torn"])["style"] == "torn"
    # only a snapshot needs the show's own file
    f = os.path.join(os.environ["RERUN_DATA"], "ep.mkv")
    open(f, "wb").close()
    assert X.spec("E", "", 720, DEC(5), style="snapshot", src=f, dur=60)["src"] == f
    assert X.spec("E", "", 720, DEC(5), style="torn", src=f, dur=60)["src"] == "" == X.spec("E", "", 720, DEC(5), style="snapshot", src="/no.mkv")["src"]
    print("taking turns: OK")


LONG = "Rudolph the Red-Nosed Reindeer and the Island of Misfit Toys: The Very Extended and Complete Holiday Edition"


def check_cutouts():
    C = images.CHARACTERS
    C.mkdir(parents=True, exist_ok=True)

    def png(w=300, h=400, clear=True):
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0 if clear else 255))
        im.paste((200, 40, 30, 255), (w // 4, h // 4, w - w // 4, h - h // 4))
        b = io.BytesIO()
        im.save(b, "PNG")
        return b.getvalue()
    (C / "SpongeBob SquarePants.png").write_bytes(png())
    shows = ["SpongeBob SquarePants", "Friends", "What's New, Scooby-Doo?"]
    for n, want in (("SpongeBob SquarePants Christmas.png", shows[0]), ("spongebob_squarepants christmas 2.PNG", shows[0]),
                    ("Whats New Scooby Doo christmas #3.png", shows[2]), ("Friends.png", "Friends"), ("christmas.png", ""), ("", ""), ("Elf Christmas.png", "")):
        assert K.show_named(n, shows) == want, n
    films = ["Home Alone", "Home Alone 3", "The Santa Clause", "The Santa Clause 2", "A Garfield Christmas", "Elf", "Snow 2: Brain Freeze", "Snow", "12"]
    for n, want in (("Home Alone 3.png", "Home Alone 3"), ("Home Alone 3 Christmas.png", "Home Alone 3"), ("Home Alone Christmas 3.png", "Home Alone"),
                    ("Home Alone #3.png", "Home Alone"), ("Home Alone 3 #2.png", "Home Alone 3"), ("Home Alone 3 Christmas #2.png", "Home Alone 3"),
                    ("The Santa Clause 2 Christmas #2.png", "The Santa Clause 2"), ("A Garfield Christmas.png", "A Garfield Christmas"),
                    ("A Garfield Christmas #2.png", "A Garfield Christmas"), ("A Garfield Christmas Christmas.png", "A Garfield Christmas"),
                    ("Elf 2.png", "Elf"), ("Snow 2 Brain Freeze Christmas.png", "Snow 2: Brain Freeze"), ("Snow Christmas.png", "Snow"), ("12.png", "12"), ("7.png", "")):
        assert K.show_named(n, films) == want, (n, K.show_named(n, films))
    import types
    from app import api
    lib = types.SimpleNamespace(catalog=types.SimpleNamespace(shows={"1": {"title": "Friends"}}, movies={"2": {"title": "Elf"}, "3": {"title": "Alien"}}),
                                cfg=types.SimpleNamespace(data={"holidays": {}}))
    for n, sh, want in (("Elf Christmas.png", "", "Elf"), ("x.png", "Alien", "Alien"), ("Friends 2.png", "", "Friends"), ("x.png", "Nope", ""), ("Elf.png", "Friends", "Friends")):
        assert api._cutout_for(lib, n, sh) == want, n
    was, api.seasons.review = api.seasons.review, lambda cat, conf: [{"movie": True, "title": "Elf"}, {"movie": False, "title": "The One with the Armadillo"}]
    try:
        assert api._cutout_titles(lib) == ["Elf", "Friends"], "the shows, and the Christmas movies"
    finally:
        api.seasons.review = was
    d = K.add_cutout(png(), "A Garfield Christmas")
    assert d == "A Garfield Christmas Christmas.png" and images.character_for("A Garfield Christmas", 0, "Christmas") == str(C / d)
    assert [c["show"] for c in K.cutouts()] == ["A Garfield Christmas"]
    K.remove_cutout(d)
    assert images.character_for(shows[0], 0, "Christmas").endswith("SpongeBob SquarePants.png"), "without a Christmas one, its everyday one"
    a, b = K.add_cutout(png(), shows[0]), K.add_cutout(png(), shows[0])
    assert (a, b) == ("SpongeBob SquarePants Christmas.png", "SpongeBob SquarePants Christmas #2.png")
    assert Image.open(io.BytesIO((C / a).read_bytes())).size == (150, 200), "the empty edges weren't trimmed"
    got = {os.path.basename(images.character_for(shows[0], i, "Christmas")) for i in range(6)}
    assert got == {a, b}, f"Christmas ones don't take turns: {got}"
    assert {os.path.basename(images.character_for(shows[0], i)) for i in range(6)} == {"SpongeBob SquarePants.png"}, "another channel has the Christmas ones"
    assert images.characters_for(shows[0]) == [str(C / "SpongeBob SquarePants.png")] and images.character_for("Friends", 0, "Christmas") is None
    odd = K.add_cutout(png(), shows[2])
    assert "?" not in odd and os.path.basename(images.character_for(shows[2], 0, "Christmas")) == odd, odd
    assert [c["show"] for c in K.cutouts()] == ["SpongeBob SquarePants", "SpongeBob SquarePants", "What's New, Scooby-Doo"]
    for bad in (b"", b"no", png(clear=False), png(80, 90)):
        try:
            K.add_cutout(bad, "Friends")
            raise AssertionError("that can't be used")
        except ValueError:
            pass
    for bad in ("SpongeBob SquarePants.png", "../x.png", "", "nothing Christmas.png"):
        try:
            K.remove_cutout(bad)
            raise AssertionError(f"removed {bad}")
        except LookupError:
            pass
    for c in K.cutouts():
        K.remove_cutout(c["file"])
    assert K.cutouts() == [] and (C / "SpongeBob SquarePants.png").exists() and not [f for f in os.listdir(C) if f.endswith(".tmp")]
    (C / "SpongeBob SquarePants.png").unlink()
    print("Christmas cut-outs: OK")


def check_fit():
    """Whatever it's called and whoever's in it, it's all on the screen and nothing's on top of the title."""
    ink = lambda im: im.getchannel("A").point([0] * 90 + [255] * 166).getbbox()  # noqa: E731
    for title in ("M", "Elf", "How the Grinch Stole Christmas", LONG, "Supercalifragilisticexpialidociousnesses", "", "Ça va? Ünïcode ☃"):
        for who in (None, WHO, "/nowhere.png"):
            p = S.Photo(job(title, who=who))
            assert (p.who is None) == (who != WHO)
            for im, (x, y) in p.lines:
                b = ink(im) or (0, 0, 1, 1)
                assert abs(x + b[0] - S.Photo.LEFT) <= 2, f"{title}: the type doesn't line up on the left"
                assert x + b[2] <= (p.who_at[0] if p.who else 1000), f"{title}: the type runs into what's right of it"
                assert y + b[1] >= K.G - S.Photo.BAND + 8 and y + b[3] <= K.G - 4, f"{title}: the type is off the band"
            c = S.CutPaper(job(title, who=who))
            assert (c.who is None) == (who != WHO)
            for q in c.letters:
                assert 60 <= q["x"] + 12 and q["x"] + q["im"].width - 12 <= 716, f"{title}: a letter's among the trees"
                assert q["y"] + 10 >= 120 and q["y"] + q["im"].height - 10 <= K.G + 6, f"{title}: a letter's off the screen"
            t = S.Torn(job(title, who=who))
            assert (t.who is None) == (who != WHO) and t.right <= 640, f"{title}: the title runs under the tear"
            s = S.Snapshot(job(title, who=who))
            for strip, (x, y) in zip(s.tape, s.tape_at):
                assert x + strip["im"].width <= K.W - 20 and y >= 60 and y + strip["im"].height <= K.G + 4, f"{title}: the tape's off the screen"
    print("it all fits: OK")


def bright(im, box):
    h = im.crop(box).convert("L").histogram()
    return sum(v * n for v, n in enumerate(h)) / max(1, sum(h))


def solid(im):
    h = im.getchannel("A").histogram()
    return sum(h[200:]) / sum(h)


def check_moves():
    for name, cls in S.STYLES.items():
        for who, L in ((None, 11.0), (WHO, 8.5), (None, 6.0)):
            st = cls(job("How the Grinch Stole Christmas", who=who))
            at = lambda t, st=st, L=L: st.frame(st.tick(t, L), L)  # noqa: E731
            assert at(0.0).getbbox() is None, f"{name}: something's there before it comes on"
            end = st.frame(L, L)
            assert end.getbbox() is None or end.getchannel("A").getextrema()[1] < 12, f"{name}: something's left behind ({L} s, {end.getbbox()})"
            mid = at(L * cls.MID)
            assert solid(mid) > 0.18 and mid.size == (K.W, K.G), f"{name}: there's nothing there"
            assert not same(at(L * cls.MID), at(L * cls.MID + 0.6)), f"{name}: it sits dead still"
            assert mid.getpixel((640, 3))[3] < 160, f"{name}: it's cut off at the top"
            ticks = [st.tick(i / 30, L) for i in range(round(L * 30))]
            assert ticks == sorted(ticks) and all(i / 30 - t < 0.1 for i, t in enumerate(ticks)), f"{name}: its clock runs backwards"
    c = S.CutPaper(job())
    assert len({c.tick(i / 30, 11) for i in range(30)}) == 12, "cut paper moves twelve times a second"
    # the parcel: wrapped, then kraft off, then red off, then lit
    t = S.Torn(job("How the Grinch Stole Christmas"))
    where = (1000, 340, 1270, 395)
    wrapped, red, dark, lit = (t.frame(x, 11) for x in (0.75, 2.5, 9.84, 5.8))
    px = lambda f: f.getpixel((1180, 380))  # noqa: E731
    assert px(wrapped)[0] > 170 and px(wrapped)[1] > 140, f"it isn't wrapped: {px(wrapped)}"
    assert px(red)[0] > 100 and px(red)[1] < 70, f"there's no red paper under it: {px(red)}"
    assert bright(lit, where) > 1.3 * bright(dark, where), "the lights behind it don't come on"
    assert same(t.frame(0.57, 11).crop((60, 250, 520, 390)), t.frame(0.61, 11).crop((60, 250, 520, 390)))
    k = t.frame(1.5, 11)
    assert k.getchannel("A").getpixel((300, 330)) == 255
    # it's torn, not rolled: it goes in pulls, and between them it's strained; the crack's ahead of the hand, and opens
    for sh in (t.kraft, t.red):
        ts = [sh.start + sh.took * i / 200 for i in range(201)]
        f = [sh.front(x) for x in ts]
        step = [b - a for a, b in zip(f, f[1:])]
        assert min(step) >= -1e-6 and f[0] < 0 and f[-1] > K.W + 100, "it goes backwards, or not all the way"
        peaks = [i for i in range(1, 199) if step[i] == max(step[max(0, i - 8):i + 9]) and step[i] > 1.35 * min(step[max(0, i - 30):i + 1])]
        assert len(peaks) == 3, f"that isn't three pulls: {peaks}"
        # and it isn't twitchy: from one frame of the 30 a second to the next, nothing jumps
        fr = [sh.start - 0.4 + i / 30 for i in range(round((sh.took + 0.4) * 30))]
        jump = lambda v: max(abs(a + c - 2 * b) for a, b, c in zip(v, v[1:], v[2:]))  # noqa: E731
        assert jump([sh.strain(x) for x in fr]) < 0.42, f"the strain snaps: {jump([sh.strain(x) for x in fr])}"
        on = [x for x in fr if 0 < sh.behind(x) < 560]
        assert jump([sh._hinge(sh.behind(x))[1] for x in on]) < 9, f"the fold jitters: {jump([sh._hinge(sh.behind(x))[1] for x in on])}"
        slow = [sh.behind(x) for x in fr if x < sh.done]
        assert jump(slow) < 75, f"it lurches: {jump(slow)}"
        assert jump([sh._held(x)[0] for x in fr]) < 75 and abs(sh._held(sh.start - 0.01)[0] - sh._held(sh.start + 0.01)[0]) < 8
        assert all(sh.behind(x) <= sh.front(x) - 24 for x in ts) and max(sh.front(x) - sh.behind(x) for x in ts) > 70, "the crack doesn't run ahead"
        dips = [min(range(a, b), key=step.__getitem__) for a, b in zip(peaks, peaks[1:])]
        assert all(sh.strain(ts[i]) > 0.7 for i in dips) and all(sh.strain(ts[i]) < 0.2 for i in peaks), "it isn't tight when it's caught, or loose when it goes"
        assert sh.behind(sh.done) - K.G * abs(math.tan(sh.UP / 2)) > K.W and sh.strain(sh.done) < 0.01, "some of it's still there at the end"
        for i in range(0, 60):
            g = K.blank()
            sh.draw(g, sh.start - 0.2 + (sh.took + 0.5) * i / 60)
            a = g.getchannel("A")
            assert a.crop((0, 0, K.W, 4)).getextrema()[1] < 170, "the loose end's cut off at the top"
            assert a.crop((0, K.G - 3, 400, K.G)).getextrema()[0] > 250 or i > 60, "it comes away from the bottom of the screen"
    for sh in (t.kraft, t.red):  # the paper gives toward the pull: before it goes, while it goes, and most when it's caught
        told, was = [], sh._tugged
        sh._tugged = lambda im, at, way, k, told=told, was=was: (told.append((at[0], k)), was(im, at, way, k))[1]
        for when in (sh.start - 0.5, sh.start - 0.03, sh.start + sh.took * (sh.PULLS[1][0] - 0.015), sh.start + sh.took * 0.48):
            sh.draw(K.blank(), when)
        del sh._tugged
        idle, held, caught, going = (k for _, k in told)
        assert idle < 0.03 and held > 0.5 and caught > 0.7 and 0.08 < going < 0.4 and told[1][0] >= 6, told
    over = lambda x: solid(t.frame(x, 11).crop((0, 0, K.W, 118)))  # noqa: E731  (nothing's up there but what's being pulled)
    up = [over(t.kraft.start + t.kraft.took * k) for k in (0.0, 0.5, 0.75, 1.02)]
    assert up[0] < 0.002 and up[3] < 0.002 and up[1] > 0.004 and up[2] > 0.008, f"it isn't pulled up off the parcel: {up}"
    sh, x = t.kraft, 600
    when = next(k / 200 for k in range(190, 600) if sh.front(k / 200) > x + 30)
    gap = K.blank()
    sh.draw(gap, when)
    tear = round(min(sh.edge[x], K.G - 1))
    assert min(gap.getchannel("A").crop((x - 20, tear - 24, x + 20, tear + 8)).getdata()) < 200, "the crack doesn't open"
    between = round((sh.behind(when) + sh.front(when)) / 2)
    assert min(gap.getchannel("A").crop((between - 4, round(sh.edge[between // 2 * 2]) - 34, between + 4, round(sh.edge[between // 2 * 2]) - 28)).getdata()) > 240, \
        "what's between the crack and the hand has vanished"
    assert max(gap.getchannel("A").crop((150, round(sh.edge[150]) - 14, 156, round(sh.edge[150]) - 10)).getdata()) < 225, "it's still there where it's been torn off"
    solid_ = gap.getchannel("A").crop((round(sh.front(when)) + 50, 170, K.W - 4, K.G - 4))
    assert solid_.getextrema()[0] > 235, "it's come apart ahead of the crack"
    row = [sum(gap.getpixel((x_, 330))[:3]) for x_ in range(round(sh.front(when)) + 20, round(sh.front(when)) + 180)]
    assert max(abs(a_ - b_) for a_, b_ in zip(row, row[1:])) < 130, "there's a seam where the crack ends"
    # the snapshot's got the show in it, and the date
    red_ = os.path.join(os.environ["RERUN_DATA"], "show.png")
    Image.new("RGB", (640, 360), (20, 40, 220)).save(red_)
    a, b = S.Snapshot(job(picture=red_)), S.Snapshot(job(picture="/nowhere.png"))
    pic = a.print.getpixel((a.print.width // 2, a.print.height // 2))
    assert pic[2] > 100 and pic[2] > pic[0] + 40, f"it isn't a picture of the show: {pic}"
    assert not same(a.print, b.print) and not same(S.Snapshot(job(t=DEC(3))).print, S.Snapshot(job(t=DEC(4))).print)
    # a picture that's wide has room to be seen, beside the title and not on it
    wide_ = os.path.join(os.environ["RERUN_DATA"], "wide.png")
    Image.new("RGBA", (1200, 880), (240, 210, 40, 255)).save(wide_)
    tall, w = S.CutPaper(job(who=WHO)), S.CutPaper(job("Supercalifragilistic", who=wide_))
    left = w.who["x"] - w.who["im"].width / 2
    assert len(tall.trees) == 4 and len(w.trees) == 2, "the trees are in its way"
    assert 330 < w.who["im"].width < 480 and left > w.clear - 10, f"it's too small, or it's on the title: {w.who['im'].width} {left} {w.clear}"
    Image.new("RGBA", (1500, 400), (240, 210, 40, 255)).save(wide_)
    w = S.CutPaper(job("Supercalifragilistic", who=wide_))
    assert w.who["x"] - w.who["im"].width / 2 > w.clear - 10 and w.who["im"].width < 480, "a very wide one's on the title"
    # the star hangs beside whoever's there, not over them, and they're all on the screen
    for shape in ((300, 400), (900, 600), (1200, 880), (1500, 600)):
        Image.new("RGBA", shape, (240, 210, 40, 255)).save(wide_)
        w = S.CutPaper(job("Elf", who=wide_))
        left, right = w.who["x"] - w.who["im"].width / 2, w.who["x"] + w.who["im"].width / 2
        assert w.star_x + 66 <= left + 48 and w.star_x > 700 and right < K.W + 20, f"{shape}: the star's on them, or they're off the screen: {w.star_x} {left} {right}"
        # torn paper: it slopes, so a wide one's further over, where it isn't behind it
        t_ = S.Torn(job("Elf", who=wide_))
        x0, x1 = t_.who_at[0] - t_.who.width / 2, t_.who_at[0] + t_.who.width / 2
        assert x1 - 30 <= K.W - 10 and (x0 > 930 or shape == (300, 400)), f"{shape}: {x0} {x1}"
        f = t_.frame(6.4, 11)
        got = sum(1 for px_ in f.crop((860, 0, K.W, K.G)).resize((105, 100)).getdata() if abs(px_[0] - 240) < 14 and abs(px_[1] - 210) < 14 and px_[2] < 70)
        whole = (t_.who.width - 90) * (t_.who.height - 90) / 16
        assert shape == (300, 400) or got > 0.55 * whole, f"{shape}: it's behind the paper ({got} of {whole:.0f})"
    assert S.CutPaper(job("Elf")).star_x == 1012
    said, was = [], S.ink
    S.ink = lambda text, *a, **k: (said.append(text), was(text, *a, **k))[1]
    try:
        S.CutPaper(job(t=DEC(5))), S.CutPaper(job(t=DEC(25)))
    finally:
        S.ink = was
    assert "up next" in said and "20 days till Christmas" in said and "merry Christmas" in said, said
    # cut paper counts the days
    star = lambda d: S.CutPaper(job(t=DEC(d))).star  # noqa: E731
    assert not same(star(1), star(2)) and same(star(25), star(26))
    # photo: lights come on one after another, warm and cool a little, go out; the small line becomes the countdown
    n = S.Photo(job())
    at = lambda x: n.frame(x, 11.0)  # noqa: E731
    top = K.G - S.Photo.BAND
    box = (760, top, 1280, K.G)
    dark, lit, late = bright(at(0.55), box), bright(at(3.2), box), bright(at(11 - 0.43), box)
    assert lit > dark * 2 and lit > late * 2, f"the lights don't come on and go out: {dark:.0f} {lit:.0f} {late:.0f}"
    half, full = at(1.45), at(4.0)
    cols = [bright(half, (x, top, x + 60, K.G)) / max(1, bright(full, (x, top, x + 60, K.G))) for x in range(760, 1240, 60)]
    assert max(cols) - min(cols) > 0.2, f"they all come on at once: {cols}"
    assert abs(bright(at(4.0), box) - bright(at(5.6), box)) < lit * 0.12, "they should warm and cool a little, not blink"
    row = (70, round(n.small_at[0][1]), 560, round(n.small_at[0][1]) + 22)
    wide = lambda f: f.crop(row).convert("L").point([0] * 110 + [255] * 146).getbbox()[2]  # noqa: E731
    assert wide(at(9.0)) > wide(at(4.0)) + 60, "the small line doesn't turn into the countdown"
    mark = Image.open(X.corner(720))
    a = mark.getchannel("A")
    assert a.getextrema()[1] < 190, "the corner mark should be see-through"
    for edge in ((mark.width - 2, 0, mark.width, mark.height), (0, 0, 2, mark.height), (0, 0, mark.width, 2), (0, mark.height - 2, mark.width, mark.height)):
        assert a.crop(edge).getextrema()[1] < 60, "the corner mark is cut off"
    assert Image.open(X.corner(1080)).width > mark.width * 1.4
    print("how they move: OK")


def check_photos():
    assert K.photos() == [] and X.spec("Elf", "", 720, DEC(5))["photo"] == ""
    none = X.spec("Elf", "", 720, DEC(5))["key"]
    b = io.BytesIO()
    ex = Image.Exif()
    ex[0x0112] = 6  # a phone held sideways...
    ex[0x010F] = "SecretPhone"  # ...that says what it is
    im = Image.new("RGB", (1200, 800), (30, 60, 200))
    im.paste((250, 200, 60), (0, 0, 1200, 60))
    im.save(b, "JPEG", exif=ex)
    name = K.add_photo(b.getvalue(), "../../My lights!.HEIC.jpg")
    f = K.PHOTOS / name
    assert f.parent == K.PHOTOS and f.is_file() and "/" not in name and ".." not in name, name
    got = Image.open(io.BytesIO(f.read_bytes()))
    assert got.size == (800, 1200), "it wasn't turned the right way up"
    assert not dict(got.getexif()) and b"SecretPhone" not in f.read_bytes(), "what the phone wrote in it was kept"
    assert X.spec("Elf", "", 720, DEC(5))["photo"] == str(f) and X.spec("Elf", "", 720, DEC(5))["key"] != none
    again = K.add_photo(b.getvalue(), name)
    assert again != name and len(K.photos()) == 2, "one photo was written over another"
    big = io.BytesIO()
    Image.new("RGB", (5000, 3000), (9, 9, 9)).save(big, "PNG")
    third = K.add_photo(big.getvalue(), "big.png")
    assert max(Image.open(io.BytesIO((K.PHOTOS / third).read_bytes())).size) == 2400
    assert len({X.spec(f"Show {i}", "", 720, DEC(5))["photo"] for i in range(40)}) == 3, "the same photo every time"
    assert X.spec("Show 1", "", 720, DEC(5))["photo"] == X.spec("Show 1", "", 720, DEC(6))["photo"]
    assert X.spec("Show 1", "", 720, DEC(5), photo=third)["photo"].endswith(third)
    for bad in (b"not a picture", b"", big.getvalue()[:400]):
        try:
            K.add_photo(bad, "x.jpg")
            raise AssertionError("that isn't a picture")
        except ValueError:
            pass
    tiny = io.BytesIO()
    Image.new("RGB", (100, 100)).save(tiny, "PNG")
    try:
        K.add_photo(tiny.getvalue(), "t.png")
        raise AssertionError("too small to use")
    except ValueError:
        pass
    outside = K.PHOTOS.parent / "keep.jpg"
    outside.write_bytes(b"x")
    for bad in ("../keep.jpg", "nothing.jpg", "", ".hidden", str(outside)):
        try:
            K.remove_photo(bad)
            raise AssertionError(f"removed {bad}")
        except LookupError:
            pass
    assert outside.exists() and len(K.photos()) == 3 and not [x for x in os.listdir(K.PHOTOS) if x.endswith(".tmp")]
    for p in K.photos():
        K.remove_photo(p.name)
    assert X.spec("Elf", "", 720, DEC(5))["key"] == none
    tall = Image.new("RGB", (900, 1800), (8, 8, 8))  # the part of it that's shown is where the light is
    tall.paste((250, 180, 60), (200, 1300, 700, 1500))
    assert K.framed(tall, 885, 236).getextrema()[0][1] > 200, "it framed the dark part"
    assert same(K.lights("/gone.jpg", 600, 200).convert("RGBA"), K.lights("", 600, 200).convert("RGBA"))
    print("your photos: OK")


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
    bg = os.path.join(os.environ["RERUN_DATA"], "bg.mkv")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0x208040:s=1280x720:r=30:d=40", "-f", "lavfi", "-i",
                    "sine=d=40", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", bg], check=True, timeout=120)
    f = FFmpeg()
    f.detect()
    f.encoder_status = {"using": "none"}
    s = {"resolution": "720p", "video_kbps": 4000, "audio_kbps": 128, "hwaccel": "none"}
    green = grab(ffrun(f.media_cmd(bg, 0, 2, s, None, True)), 1.0).getpixel((640, 300))
    took, size = {}, {}
    for name, cls in S.STYLES.items():
        sp = X.spec("Elf", "", 720, DEC(3), length=6.0, style=name)
        assert not X.ready(sp) and not X.still_file(sp)
        t = time.time()
        X.render(sp, FF)
        took[name] = time.time() - t
        assert X.ready(sp) and not [x for x in os.listdir(X.FOLDER) if x.endswith(".part")]
        size[name] = os.path.getsize(sp["file"])
        assert 100_000 < size[name] < 6_000_000, size
        st = cls(job())
        assert same(Image.open(X.still_file(sp)), st.frame(st.tick(6 * cls.MID, 6.0), 6.0)), f"{name}: the still isn't of it"
        out = ffrun(f.media_cmd(bg, 0, 10, s, None, True, overlay={"anims": [X.anim(sp, 2.0)]}))
        when = 4.2
        wants = [st.frame(st.tick(when + d, 6.0), 6.0) for d in (0, -0.05, 0.05, 0.1)]  # (give or take a frame)
        want = wants[0]
        mid, G, seen = grab(out, 2 + when + 0.001), sp["G"], 0
        for x in range(40, 1280, 62):
            for y in range(8, G, 28):
                box = (x - 5, y - 5, x + 6, y + 6)
                lo, hi = want.getchannel("A").crop(box).getextrema()
                got = mid.crop((x - 5, y - 5 + 720 - G, x + 6, y + 6 + 720 - G)).resize((1, 1), Image.BOX).getpixel((0, 0))
                if lo == 255:
                    cs = [w.convert("RGB").crop(box).resize((1, 1), Image.BOX).getpixel((0, 0)) for w in wants]
                    assert any(near(got, c, 30) for c in cs), f"{name} ({x},{y}): {got}, not {cs}"
                    seen += 1
                elif hi == 0:
                    assert near(got, green, 8), f"{name}: the show is covered at ({x},{y}): {got}"
        assert seen > 20, f"{name}: hardly any of it is there"
        assert near(mid.getpixel((640, 720 - G - 3)), green, 6) and near(mid.getpixel((640, 100)), green, 6)
        for t2 in (1.8, 8.3):
            assert near(grab(out, t2).getpixel((300, 700)), green, 6), f"{name}: it's on at {t2} s"
        assert near(grab(out, 2.04).getpixel((1200, 500)), green, 14), f"{name}: it's already in place as it comes on"
    sp = X.spec("Elf", "", 720, DEC(3), length=6.0, style="photo")
    # it never hangs, wherever in the piece it is, or with two (each of these has to finish)
    for ov in ([X.anim(sp, 0.5)], [X.anim(sp, 30.0)], [X.anim(sp, 4.0), X.anim(sp, 25.0)], [X.anim(sp, 38.0)]):
        ffrun(f.media_cmd(bg, 0, 39, s, None, True, overlay={"anims": ov, "logo": X.corner(720)}), 90)
    f2 = f.media_cmd(bg, 0, 3, s, None, True, overlay={"anims": [{**X.anim(sp, 1.0), "file": sp["file"] + "gone"}]})
    ffrun(f2)  # a clip that's gone is left out
    for H in (480, 1080):
        big = X.spec("Elf", "", H, DEC(3), length=6.0, style="photo")
        assert big["W"] % 2 == 0 and big["G"] % 2 == 0
        X.render({**big, "only": "still"}, FF)
        assert Image.open(big["still"]).size == (big["W"], big["G"])
    # a snapshot is of the show: the busiest of a few moments from it, not a black one
    ep = os.path.join(os.environ["RERUN_DATA"], "show.mkv")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10:d=20", "-f", "lavfi", "-i",
                    "testsrc=s=640x360:r=10:d=20", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10:d=20", "-filter_complex",
                    "[0:v][1:v][2:v]concat=n=3:v=1", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", ep], check=True, timeout=120)
    pic = X.picture_from(ep, 60.0, FF)
    assert pic and max(x[1] for x in pic.getextrema()) > 200, "it took a picture of nothing"
    ends = os.path.join(os.environ["RERUN_DATA"], "credits.mkv")  # white writing on black has more in it than a quiet scene
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10:d=45,drawgrid=w=160:h=120:t=1:c=white", "-f", "lavfi", "-i",
                    "gradients=s=640x360:c0=#505050:c1=#a8a8a8:x0=0:y0=0:x1=640:y1=360:r=10:d=55:speed=0.00001", "-filter_complex", "[0:v]format=yuv420p[a];[1:v]format=yuv420p[b];[a][b]concat=n=2:v=1",
                    "-c:v", "libx264", "-preset", "ultrafast", ends], check=True, timeout=120)
    pic = X.picture_from(ends, 100.0, FF)
    assert pic and sum(pic.convert("L").resize((1, 1), Image.BOX).getextrema()) > 160, "it took a picture of the credits"
    black = os.path.join(os.environ["RERUN_DATA"], "black.mkv")
    subprocess.run([FF, "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=640x360:r=10:d=20", "-c:v", "libx264", "-preset", "ultrafast", black], check=True, timeout=60)
    assert X.picture_from(black, 20.0, FF) is None, "a picture of the dark"
    assert X.picture_from("/nowhere.mkv", 20.0, FF) is None
    with_, without = (X.spec("Of it", "", 720, DEC(3), length=6.0, style="snapshot", src=x, dur=60.0) for x in (ep, ""))
    for sp2 in (with_, without):
        X.render({**sp2, "only": "still"}, FF)
    assert with_["key"] != without["key"] and not same(Image.open(with_["still"]), Image.open(without["still"])), "the show isn't in its snapshot"
    for bad, ff in (({**X.spec("Broken", "", 720, DEC(3)), "file": str(X.FOLDER / "nowhere" / "x.mp4")}, FF),
                    (X.spec("Broken too", "", 720, DEC(3)), FF + "-that-isnt-there")):
        try:
            X.render(bad, ff)
            raise AssertionError("a clip that couldn't be made was kept")
        except (OSError, RuntimeError):
            pass
        assert not X.ready(bad) and not [x for x in os.listdir(X.FOLDER) if x.endswith(".part")], "half a clip was left behind"
    fails, popen = X.spec("Fails", "", 720, DEC(3), length=6.0, style="photo"), subprocess.Popen
    real = X.subprocess
    X.subprocess = SimpleNamespace(PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL, run=subprocess.run, Popen=lambda cmd, **kw: popen(
        [sys.executable, "-c", "import sys; open(sys.argv[1], 'wb').write(b'half'); sys.stdin.buffer.read(); sys.exit(3)", cmd[-1]], **kw))
    try:
        X.render(fails, FF)
        raise AssertionError("half a clip was kept as a whole one")
    except RuntimeError:
        pass
    finally:
        X.subprocess = real
    assert not X.ready(fails) and not [x for x in os.listdir(X.FOLDER) if x.endswith(".part")], "half a clip was left behind"
    print("the clips: OK (6 s of each takes " + ", ".join(f"{k} {v:.0f} s" for k, v in took.items()) + "; KB: " + ", ".join(str(v // 1024) for v in size.values()) + ")")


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
    r = X.spec("Real", "Tonight at 8", 720, DEC(4), length=6.0, style="photo")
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
        only = X.spec("Page", "", 720, DEC(4))
        assert not X.still_file(only) and await X.make_still(only, FF) == only["still"] and not X.ready(only)
        n = len(order)
        assert await X.make_still(only, FF) == only["still"] and len(order) == n, "drawn again"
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
        left = sorted(x.name for x in X.FOLDER.iterdir() if x.suffix in (".mp4", ".png") and not x.name.startswith("corner"))
        assert (X.FOLDER / "corner-720.png").exists()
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
    p = Playout([item, {"s": t + 1500, "e": t + 3000, "k": "c", "m": "m1", "t": "Elf", "f": "/elf.mkv"}], [b1, b2])
    made, asked = [], []
    spec = X.spec

    def watch(*a, **k):
        made.append((a, k))
        return spec(*a, **k)
    st = ChannelStream.__new__(ChannelStream)
    app = SimpleNamespace(cfg=SimpleNamespace(data={"stream": {"resolution": "720p"}, "metadata": {"online_lookups": False}}),
                          catalog=SimpleNamespace(items={"m1": {"dur": 5400}}, shows={}, networks={}),
                          local_path=lambda p: p if p == "/elf.mkv" else None)
    st.mgr, st.cid = SimpleNamespace(app=app, ffmpeg=SimpleNamespace(ffmpeg=FF)), "xm"
    seen, ok = [], {"ready": True}
    star = {"who": None}
    real = X.prepare, X.wait, images.artwork, images.character_for, X.still_file

    async def wait(sp, ff, seconds):
        seen.append(("wait", sp["title"], seconds))
        return ok["ready"]

    async def artwork(app, mid):
        return jpg() if mid == "m1" else None
    X.prepare = lambda sp, ff: seen.append(("prepare", sp["title"], sp["label"], sp["character"]))
    X.wait, images.artwork, images.character_for = wait, artwork, lambda title, pick=None, season="": (asked.append(season), star["who"])[1]
    X.still_file = lambda sp: "/still.png"
    X.spec = watch
    try:
        c = ch()
        st.cursor = t  # the start of the show: its clip is started, and nothing waits
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert ov["logo"] == X.corner(720), "not its own mark in the corner"
        assert made[-1][1]["src"] == "/elf.mkv" and made[-1][1]["dur"] == 5400 and made[-1][1]["before"] == "Friends", made[-1]
        app.cfg.data["xmas_styles"] = ["cutpaper"]
        await st._overlay(c, p, 0, item, b1, t + 1500)
        assert made[-1][1]["allowed"] == ["cutpaper"], "your choice of looks isn't used"
        app.cfg.data.pop("xmas_styles")
        assert ("prepare", "Elf", "", None) in seen and not any(x[0] == "wait" for x in seen), seen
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
        X.still_file = lambda sp: None  # not even that yet: nothing, rather than drawing it while a show waits
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert not ov.get("anims") and not ov.get("banners"), ov
        X.still_file = lambda sp: "/still.png"
        ok["ready"] = True
        st.patience = 60.0  # a preview waits for the real thing
        seen.clear()
        st.cursor = t + 1400
        ov = await st._overlay(c, p, 0, item, b1, t + 1500)
        assert seen[-1][0] == "wait" and seen[-1][2] > 50 and ov["anims"]
        del st.patience
        star["who"] = os.path.join(os.environ["RERUN_DATA"], "who.png")
        seen.clear()
        await st._overlay(c, p, 0, item, b1, t + 1500)
        assert asked and set(asked) == {"Christmas"}
        assert seen[0] == ("prepare", "Elf", "", star["who"]), f"its character isn't in it: {seen}"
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
        X.spec = spec
        X.prepare, X.wait, images.artwork, images.character_for, X.still_file = real
    print("on the air: OK")


def main():
    check_which()
    check_words()
    check_turns()
    check_photos()
    check_cutouts()
    check_fit()
    check_moves()
    check_clip()
    asyncio.run(check_making())
    asyncio.run(check_stream())
    print("ALL CHRISTMAS LOOK CHECKS PASSED")


main()
