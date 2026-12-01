"""Checks that only Christmas plays on the Christmas channels, that a title added to Plex (or your say on one) gets
on the air right away, and that the "Is it ready?" check notices what's wrong. Run: python tests/test_christmas.py"""
import asyncio
import copy
import os
import sys
import tempfile
import time
from datetime import datetime
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from app import scheduler, seasons, streaming, xmas, xmascheck, xmasdata  # noqa: E402
from app import catalog as _catalog  # noqa: E402
from app.channels import normalize_channel  # noqa: E402
from app.scheduler import Schedules  # noqa: E402
from app.seasons import DEFAULT_HOLIDAYS  # noqa: E402
from app.xmasjudge import judge  # noqa: E402

YEAR = datetime.now().year
_kept = []  # what's looked up is remembered by each library's address, so no address may be used twice


def Catalog(data):
    _kept.append(_catalog.Catalog(data))
    return _kept[-1]


# (verdict, title, what the description says, air date, the series, genres) for things really seen on a channel
EPISODES = [
    ("", "Santa Ana Street Fight", "The buyers head to Santa Ana, California.", "2011-07-27", "Storage Wars", ["Reality"]),
    ("", "Jet", "While traveling towards the North Pole, the group is almost captured.", "2005-05-06", "Avatar", ["Animation"]),
    ("", "Britney's New Look", "The boys must take her to the North Pole.", "2008-03-19", "South Park", ["Comedy"]),
    ("", "The One Where Nothing Happens", "Everyone has coffee.", "2000-12-14", "Friends", ["Comedy"]),
    ("", "Christmas Island", "The team surveys crabs.", "2004-03-01", "Wild Places", ["Documentary"]),
    ("", "Scrooge's Pet", "Huey, Dewey and Louie give their uncle a lemming.", "1987-12-01",
     "DuckTales Scrooge McDuck and his nephews", ["Animation"]),
    ("maybe", "Anti-Gravity Device", "Could leaving Christmas lights on your tree overnight start a fire?", "2006-12-06",
     "MythBusters", ["Documentary"]),
    ("maybe", "Building the Tree", "The crew builds a giant Christmas tree.", "2009-12-06", "How It's Built", ["Documentary"]),
    ("maybe", "Happy Holidays", "Nina confronts Muller, one of the detectives.", "2004-08-25", "Monster", ["Drama"]),
    ("maybe", "Boston Holiday", "Prince Sanjei wants to try being a regular kid.", "2006-01-27", "Suite Life", ["Comedy"]),
    ("maybe", "Roman Holiday", "They fly to Italy.", "2001-12-01", "Some Show", ["Comedy"]),
    ("maybe", "Dude, Where's My Ranch?", "Asked for a new Christmas carol, he writes a song.", "2003-04-27", "The Simpsons", []),
    ("maybe", "The Best Bits of Mr. Bean", "Clips, like the time he had the Christmas tree.", "1995-12-15", "Mr. Bean", []),
    ("maybe", "Winter", "It's a tough Christmas for Charlie.", "2024-10-03", "Heartstopper", ["Drama"]),
    ("maybe", "Snowman, Mentor And Model Mary", "A cake for a ski club.", "2016-05-02", "Cake Boss", ["Reality"]),
    ("maybe", "Rainy Day Daydream / Holly Jolly Secrets (2)", "Finn and Jake are bored.", "2010-09-06", "Adventure Time", []),
    ("maybe", "Christmas in July", "The gang celebrates early.", "2005-07-11", "Some Show", []),
    ("maybe", "Thanksgiving Special", "The family plans ahead for a perfect Christmas.", "1998-11-24", "Some Show", []),
    ("maybe", "The Return", "He hasn't been home since last Christmas.", "2003-12-10", "Some Show", []),
    ("maybe", "The Loan", "The Christmas gift he got last Christmas breaks.", "2003-07-10", "Some Show", []),
    ("yes", "The One with Phoebe's Dad", "It's Christmas time and Monica tips with cookies.", "1995-12-14", "Friends", []),
    ("yes", "Afternoon Delight", "Her quest to get a date at the company Christmas party fails.", "2004-12-19", "AD", []),
    ("yes", "Winter", "Kelso gives away the toys for the kids at the Christmas Party.", "2004-12-15", "That '70s Show", []),
    ("yes", "Verandah Santa", "The girls play a game.", "2019-12-12", "Bluey", ["Animation"]),
    ("yes", "iChristmas", "Spencer builds a tree.", "2008-12-13", "iCarly", ["Comedy"]),
    ("yes", "Merry Glitchmas", "", "2014-12-01", "Lab Rats", []),
    ("yes", "'Twas the Mission Before", "", "2013-12-02", "Lab Rats", []),
    ("yes", "Snowflake Day: A Very Special Holiday Episode", "", "2003-04-13", "Clone High", []),
    ("yes", "Red Sleigh Down", "The boys have a plan three days before Christmas.", "2002-12-11", "South Park", []),
    ("yes", "The Elf", "Everyone is very small.", "1999-12-08", "Some Show", []),
    ("yes", "A Rugrats Chanukah", "", "1996-12-04", "Rugrats", ["Animation"]),
    ("yes", "The Show", "They put on a Christmas pageant, and it's the best Christmas yet.", "2002-07-04", "Some Show", []),
    ("yes", "The Show", "They put on a Christmas pageant.", "", "Some Show", []),
    ("yes", "Santa Claus in the House / Christmas Eve", "", "2000-08-01", "Some Show", []),
]
MOVIES = [
    ("yes", "Die Hard", "Hostages are taken during a Christmas Eve party.", ["Action", "Thriller"]),
    ("yes", "The Holdovers", "He stays on campus during Christmas break.", ["Comedy", "Drama"]),
    ("yes", "The Guardians of the Galaxy Holiday Special", "", ["Action"]),
    ("maybe", "Terrifier 3", "A killer clown sets out to slay on Christmas Eve.", ["Horror"]),
    ("maybe", "Halloween Is Grinch Night", "The Grinch who stole Christmas is back for Halloween.", ["Family"]),
    ("maybe", "Roman Holiday", "A princess sees Rome.", ["Romance"]),
    ("maybe", "The Snowman", "A detective hunts a killer.", ["Thriller"]),
    ("", "Santa Fe Trail", "Cavalry officers ride west.", ["Western"]),
    ("", "Cars", "A race car learns about friendship.", ["Family"]),
]


def check_judge():
    for want, title, text, date, show, genres in EPISODES:
        got, why = judge(title, text, date, show=show, genres=genres)
        assert got == want, f"{show} / {title}: {got!r} ({why}), not {want!r}"
        assert bool(why) == bool(want), f"{title}: no reason given"
    for want, title, text, genres in MOVIES:
        got, why = judge(title, text, movie=True, genres=genres)
        assert got == want, f"{title}: {got!r} ({why}), not {want!r}"
    assert judge("Snow Day", "", "2001-03-01", words=["snow day"])[0] == "yes", "the words from the Holidays page"
    assert judge("Frosty Weather", "", "2001-03-01")[0] == "maybe"
    print(f"what's Christmas: OK ({len(EPISODES)} episodes, {len(MOVIES)} movies)")


def movie(mid, title, year, mins, text="", genres=("Family",), **kw):
    return {"id": mid, "title": title, "year": year, "genres": list(genres), "network": "", "dur": mins * 60,
            "file": "", "part": "/p", "audio": True, "chapters": [], "thumb": "", "summary": text, "date": "",
            "rating": "PG", "collections": [], **kw}


def catalog(*more):
    movies = {m["id"]: m for m in [
        movie("grinch", "How the Grinch Stole Christmas", 2000, 104), movie("elf", "Elf", 2003, 97),
        movie("polar", "The Polar Express", 2004, 100), movie("cars", "Cars", 2006, 117),
        movie("terrifier", "Terrifier 3", 2024, 125, "A clown kills on Christmas Eve.", ["Horror"]), *more]}
    shows = {}
    episodes = {}

    def show(sid, title, eps, rating="TV-PG", collections=(), summary=""):
        shows[sid] = {"id": sid, "title": title, "network": "NBC", "genres": ["Comedy"], "year": 2000, "thumb": "",
                      "summary": summary, "rating": rating, "src": "plex:1", "collections": list(collections)}
        episodes[sid] = [{"id": f"{sid}e{i}", "show": sid, "title": t, "season": 1, "episode": i, "summary": s, "date": d,
                          "dur": 22 * 60, "file": "", "part": "/p", "audio": True, "chapters": []}
                         for i, (t, s, d) in enumerate(eps)]
    show("sw", "Storage Wars", [("Santa Ana Street Fight", "", "2011-07-27"), ("Christmas Day Lockers", "", "2011-12-20")])
    show("fr", "Friends", [(f"Christmas {i}", "", "1999-12-16") for i in range(8)] + [("Coffee", "", "1999-03-01")],
         collections=["Christmas"])
    show("mini", "The Littlest Tree", [("Part One", "", "1999-03-01"), ("Part Two", "", "1999-03-02")],
         collections=["Christmas"])
    show("ma", "South Park", [("A Very Crappy Christmas", "", "2000-12-20")], rating="TV-MA")
    show("maybe", "Monster", [("Happy Holidays", "", "2004-08-25")])
    show("simp", "The Simpsons", [("Simpsons Roasting on an Open Fire", "The dog track.", "1989-12-17")])
    ads = [{"id": f"a{i}", "title": f"Ad {i}", "dur": 30, "file": f"/m/{i}.mp4", "in": 0, "part": "", "audio": True,
            "tags": ["abcfamily", "25days", "y2008", "christmas"], "src": "folder:/ads"} for i in range(60)]
    return Catalog({"shows": shows, "episodes": episodes, "movies": movies, "filler": {"folder:/ads": ads},
                    "music_videos": {}, "networks": {}, "scanned_at": time.time()})


def says(yes=(), no=()):
    seasons.xmas_says = {"yes": set(yes), "no": set(no)}


def check_review():
    says()
    cat = catalog()
    got = seasons.matches(cat, "christmas", {})
    assert "swe0" not in got["episodes"] and "swe1" in got["episodes"], got
    assert "fre8" not in got["episodes"] and "fre0" in got["episodes"], "a long series in a Christmas collection isn't all Christmas"
    assert {"minie0", "minie1"} <= got["episodes"], "a short series filed under Christmas is"
    assert "simpe0" in got["episodes"], "Rerun's own list counts whatever the description says"
    assert got["movies"] == {"grinch", "elf", "polar"}, got["movies"]
    rows = {r["id"]: r for r in seasons.review(cat, {})}
    assert rows["terrifier"]["verdict"] == "maybe" and not rows["terrifier"]["in"]
    assert rows["maybee0"]["why"] and "cars" not in rows and "fre8" not in rows
    says(yes=["maybee0", "cars"], no=["elf", "fre0", "simpe0"])
    got = seasons.matches(cat, "christmas", {})
    assert "maybee0" in got["episodes"] and "cars" in got["movies"], "what you say is Christmas counts"
    assert "elf" not in got["movies"] and not {"fre0", "simpe0"} & got["episodes"], "what you say isn't, doesn't"
    assert {r["id"]: r for r in seasons.review(cat, {})}["elf"]["said"] == "no", "it stays on the list, to undo"
    says()
    assert "elf" in seasons.matches(cat, "christmas", {})["movies"], "undone"
    print("your library: OK")


async def check_ads():
    """The Christmas Channel's commercials: only Christmas ones, once there are enough; its own business, nobody else's."""
    from app import scheduler as sch
    from app.channels import normalize_channel

    def ad(i, *tags, title="", dur=30.0):
        return {"id": f"a{i}", "dur": dur, "file": f"/a/{i}.mp4", "part": "", "audio": True, "chapters": [], "tags": list(tags), "src": "folder:/a", "title": title or f"Ad {i}"}
    merry = [ad(i, "christmas") for i in range(sch.XMAS_ADS - 2)] + [ad(900, title="Coca-Cola Christmas 1998"), ad(901)]
    plain = [ad(1000 + i) for i in range(200)] + [ad(1300, "halloween")]
    bumps = [ad(1400, "bumper", "abcfamily"), ad(1401, "bumper", "christmas")]
    heard = {"a901": {"text": "Give the gift of music this Christmas"}, "a1001": {"text": "Crunchy cereal"}}
    pool = merry + plain + bumps
    ch = normalize_channel({"id": "c", "season": "christmas", "seed": 4, "commercials": {"enabled": True, "break_style": "end"}, "rules": [{"type": "holiday", "key": "christmas"}]})
    ids = lambda fs: {f["id"] for f in fs}      # noqa: E731
    assert ids(sch.christmas_ads(ch, pool, heard)) == ids(merry + bumps), "something that isn't a Christmas commercial"
    assert sch.christmas_ads(ch, merry[1:] + plain, heard) == merry[1:] + plain, "with too few, it's the same ones over and over"
    assert sch.christmas_ads(ch, pool, {"a1001": {"text": "x"}}) == pool, "(that one's only known by what's said in it)"
    for other in ({**ch, "season": ""}, {**ch, "season": "halloween"}, {**ch, "plan": {"name": "abcfamily25", "year": 2008}}, {**ch, "auto_key": "music:christmas"}):
        assert sch.christmas_ads(other, pool, heard) == pool
    # on the air
    movies = {f"m{i}": {"id": f"m{i}", "title": f"A Christmas {i}", "dur": 5000.0, "file": f"/m/{i}.mp4", "part": "", "audio": True, "chapters": [], "genres": ["Holiday"], "collections": [],
                        "summary": "Christmas.", "year": 2000, "network": "", "date": "2000-12-01", "rating": ""} for i in range(8)}
    cat = Catalog({"shows": {}, "episodes": {}, "movies": movies, "filler": {"folder:/a": pool}, "music_videos": {}, "networks": {}})
    start = datetime(2026, 12, 5, 12).timestamp()

    async def none(_m):
        return []

    async def aired(c):
        p = sch.Playout("c")
        p.blocks.append({"s": start, "e": start})
        await sch.Builder(c, cat, p.state, none, seasons.DEFAULT_HOLIDAYS, heard).extend(p, start + 10 * 3600)
        return [x for x in p.items if x["k"] == "f"]
    got = await aired(ch)
    assert len(got) > 15 and {x["m"] for x in got} <= ids(merry + bumps), f"{len(got)} commercials, some not Christmas ones"
    assert await aired({**ch, "commercials": {**ch["commercials"], "enabled": False}}) == []
    mgr = streaming.StreamManager.__new__(streaming.StreamManager)
    mgr._pools, mgr.app = {}, SimpleNamespace(catalog=cat, channel=lambda _c: ch, listener=SimpleNamespace(heard=heard), cfg=SimpleNamespace(data={}),
                                                    media_input=lambda alt: alt["f"])
    mgr._is_bad = lambda _k: False
    for _ in range(60):
        alt, _src = mgr._stand_in("c", {"m": "a0", "k": "f"}, 29.0)
        assert alt["m"] in ids(merry), "a stand-in that isn't a Christmas commercial"
    # once, the Christmas Channel's are turned on; after that it's up to you
    from app import core, store
    chans = [{"season": "christmas", "commercials": {"enabled": False}}, {"season": "", "commercials": {"enabled": False}},
             {"season": "christmas", "plan": {"name": "abcfamily25"}, "commercials": {"enabled": False}}, {"season": "christmas", "auto_key": "music:christmas", "commercials": {"enabled": False}}]
    cfg = store.load_config()
    cfg.data.update(channels=chans, breaks_between_shows=True)
    cfg.data.pop("xmas_ads", None)
    cfg.save()
    a = core.App(1)
    assert [c["commercials"]["enabled"] for c in a.cfg.data["channels"]] == [True, False, False, False] and a.cfg.data["xmas_ads"]
    a.cfg.data["channels"][0]["commercials"]["enabled"] = False
    a.cfg.save()
    assert not core.App(1).cfg.data["channels"][0]["commercials"]["enabled"], "you turned them off, and they came back on"
    print("its commercials: OK")


def check_slashers():
    """Set at Christmas, but not for the Christmas Channel, unless you say so; whatever collection or list they're in."""
    movies = {t: {'id': t, 'title': t, 'genres': ['Horror', 'Holiday'], 'collections': ['Christmas'], 'summary': 'A clown at Christmas.', 'dur': 5400}
              for t in ('Terrifier 3', 'Terrifier', 'Silent Night, Deadly Night', 'Silent Night', 'The Terrifiers', 'Gremlins')}
    cat = Catalog({'shows': {}, 'episodes': {}, 'movies': movies, 'filler': {}, 'music_videos': {}, 'networks': {}})
    on = {r['title'] for r in seasons.review(cat, {}) if r['in']}
    assert on == {'Silent Night', 'The Terrifiers', 'Gremlins'}, on
    seasons.xmas_says['yes'].add('Terrifier 3')
    try:
        assert 'Terrifier 3' in {r['title'] for r in seasons.review(cat, {}) if r['in']}, 'it can still be put back'
    finally:
        seasons.xmas_says['yes'].discard('Terrifier 3')
    print('slashers: OK')


def check_find():
    assert xmas.find_key(catalog(movie("x", "The Cat in the Hat", 0, 82)), "seuss_cat") is None, \
        "a movie with no year isn't the half-hour special"
    assert xmas.find_key(catalog(movie("x", "The Cat in the Hat", 1971, 25)), "seuss_cat")
    assert xmas.find_key(catalog(movie("x", "Snow", 2004, 22)), "snow") is None, "a short clip isn't the movie"
    assert xmas.find_key(catalog(movie("x", "The First Christmas: The Story of the First Christmas Snow", 1975, 24)), "first_snow")
    assert xmas.find_key(catalog(movie("x", "Home Alone 4: Taking Back the House", 2002, 89)), "home_alone4")
    assert xmas.find_key(catalog(movie("x", "Dr. Seuss: The Lorax", 1972, 25)), "seuss_lorax")
    assert xmas.find_key(catalog(movie("x", "The Lorax", 2012, 86)), "seuss_lorax") is None
    cat = catalog()
    cat.shows["jf"] = {**cat.shows["fr"], "id": "jf", "title": "The Lorax", "year": 2012}
    cat.episodes["jf"] = [{**cat.episodes["fr"][0], "id": f"jf{i}", "show": "jf"} for i in range(2)]
    assert xmas.find_key(cat, "seuss_lorax") is None, "a newer series of the same name"
    cat.shows["jf"]["year"] = 1972
    assert xmas.find_key(cat, "seuss_lorax")
    for key in xmasdata.TITLES:
        info = xmasdata.title_info(key)
        for t in [info["title"], *info["alt"]]:
            slot = xmas.longest_slot(key)
            mins = max(45, slot / 60 * 0.75) if info["kind"] == "movie" else slot / 60 * 0.8
            assert xmas.find_key(Catalog({"movies": {"m": movie("m", t, info["year"], mins)}}), key), f"{t} isn't found"
    print("finding the right file: OK")


def make_app(cat, channels):
    async def chapters(m):
        return []
    told = []
    app = SimpleNamespace(
        catalog=cat, told=told, guide_changed=lambda: told.append(1), chapters=SimpleNamespace(get=chapters),
        cfg=SimpleNamespace(data={"channels": channels, "holidays": copy.deepcopy(DEFAULT_HOLIDAYS), "guide_hours": 72,
                                  "metadata": {"include_specials": True}}),
        streams=SimpleNamespace(by_token={}), local_path=lambda p: None, map_path=lambda p: p)
    app.channel = lambda cid: next((c for c in channels if c["id"] == cid), None)
    app.schedules = Schedules(app)
    return app


def plan_ch(**kw):
    return normalize_channel({"id": "abc25", "number": 303, "name": "25 Days", "season": "christmas",
                              "rules": [{"type": "holiday", "key": "christmas", "media": "episodes"}],
                              "plan": {"name": "abcfamily25", "year": 2008}, "commercials": {"enabled": True}, **kw})


def xmas_ch():
    return normalize_channel({"id": "xm", "number": 301, "name": "Christmas Channel", "season": "christmas",
                              "rules": [{"type": "holiday", "key": "christmas"}], "commercials": {"enabled": True}})


class At:
    """The scheduler's clock, set to a day in December."""
    def __init__(self, day, hh, mm=0):
        self.t = datetime(YEAR, 12, day, hh, mm).timestamp()

    def __enter__(self):
        self.real = scheduler.time
        at = self.t

        class Clock:
            def time(self):
                return at

            def __getattr__(self, name):
                return getattr(time, name)
        scheduler.time = Clock()
        return self

    def __exit__(self, *a):
        scheduler.time = self.real


def playing(app, cid, t0=0.0, t1=9e12):
    return {x["m"] for x in app.schedules.get(cid).items if x["k"] == "c" and t0 <= x["s"] < t1}


def lines(r, level=None):
    return [ln["text"] for g in r["groups"] for ln in g["lines"] if level in (None, ln["level"])]


async def check_replan():
    says()
    with At(1, 12) as at:
        other = normalize_channel({"id": "fr", "number": 5, "name": "Friends", "rules": [{"type": "show", "id": "fr"}]})
        app = make_app(catalog(), [plan_ch(), xmas_ch(), other])
        s = app.schedules
        for ch in app.cfg.data["channels"]:
            await s.ensure(ch)
        d = lambda day, h, m=0: datetime(YEAR, 12, day, h, m).timestamp()  # noqa: E731
        p = s.get("abc25")
        assert p.block_at(d(2, 18, 5))["title"] == "The Polar Express"
        before = p.block_at(d(1, 19, 5))
        assert before["title"] != "Dr. Seuss on the Loose" and "standing in" in before["desc"], before
        on_now, sigs = p.block_at(at.t), {c: s.get(c).sig for c in ("abc25", "xm", "fr")}
        # nothing new: nothing is planned again
        app.catalog = catalog()
        await s.replan_christmas()
        assert not app.told and s.get("abc25").sig == sigs["abc25"], "planned again for nothing"
        # a title is added to Plex: on the 25 Days channel at once, from the end of what's on
        app.catalog = catalog(movie("loose", "Dr. Seuss on the Loose", 1973, 25))
        await s.replan_christmas()
        for ch in app.cfg.data["channels"]:
            await s.ensure(ch)
        b = p.block_at(d(1, 19, 5))
        assert b["title"] == "Dr. Seuss on the Loose" and b["s"] == d(1, 19), b
        assert p.block_at(at.t)["s"] == on_now["s"] and p.block_at(at.t)["title"] == on_now["title"], "what's on was cut off"
        assert s.get("abc25").sig != sigs["abc25"] and s.get("fr").sig == sigs["fr"], "other channels are left alone"
        # you say something isn't Christmas: off both channels (after what's on)
        assert "elf" in playing(app, "xm", at.t)
        says(no=["elf"])
        await s.replan_christmas()
        for ch in app.cfg.data["channels"]:
            await s.ensure(ch)
        cut = s.get("xm").block_at(at.t)["e"]
        assert s.get("fr").sig == sigs["fr"], "a channel that isn't Christmas was planned again"
        assert "elf" not in playing(app, "xm", cut) and "elf" not in playing(app, "abc25", cut), "still on the air"
        says()
        # only Christmas, and nothing for adults standing in on ABC Family
        await s.replan_christmas()
        for ch in app.cfg.data["channels"]:
            await s.ensure(ch)
        ok = seasons.matches(app.catalog, "christmas", {})
        ok = ok["episodes"] | ok["movies"]
        after = s.get("xm").block_at(at.t)["e"]
        assert playing(app, "xm", after) and playing(app, "xm", after) <= ok, playing(app, "xm") - ok
        assert "mae0" in ok and "mae0" not in playing(app, "abc25"), "TV-MA on ABC Family"
        assert "swe0" not in playing(app, "abc25") | playing(app, "xm")
        ch = app.cfg.data["channels"][0]
        b = scheduler.Builder(ch, app.catalog, {}, app.chapters.get, app.cfg.data["holidays"])
        picks = {m["id"] for _ in range(60) for m in b._stand_in(1800)}
        assert "fre0" in picks and "mae0" not in picks, f"TV-MA standing in on ABC Family: {picks}"
    print("new titles get on the air: OK")


async def check_shelf():
    says()
    cat = catalog()
    cat.shows["ab"] = {**cat.shows["fr"], "id": "ab", "title": "Full House", "network": "ABC Family", "collections": []}
    cat.episodes["ab"] = [{**cat.episodes["fr"][8], "id": f"ab{i}", "show": "ab", "title": t} for i, t in
                          enumerate(["Halloween Scare", "Regular Day", "Our First Christmas Show", "Another Day"])]
    cat.reindex()
    with At(1, 1):
        ch = plan_ch(rules=[{"type": "show", "id": "ab"}])
        app = make_app(cat, [ch])
        await app.schedules.ensure(ch)
        got = playing(app, "abc25", datetime(YEAR, 12, 1).timestamp(), datetime(YEAR, 12, 1, 19).timestamp())
        assert "ab1" in got and "ab2" in got and "ab0" not in got, f"a Halloween episode in December: {got}"
    print("other holidays stay off 25 Days: OK")


async def check_check():
    says()
    now = datetime(YEAR, 12, 1, 12).timestamp()
    app = make_app(catalog(), [])
    app.catalog.scanned_at = now
    r = xmascheck.check(app, 2008, now)
    assert any("no 25 Days channel" in x for x in lines(r, "bad")), r
    ch = plan_ch()
    app = make_app(catalog(), [ch, xmas_ch()])
    app.catalog.scanned_at = now
    with At(1, 12):
        for c in app.cfg.data["channels"]:
            await app.schedules.ensure(c)
    r = xmascheck.check(app, 2008, now)
    assert not r["bad"], lines(r, "bad")
    assert any("all" in x and "are Christmas" in x for x in lines(r, "ok")), lines(r)
    missing = [x for x in lines(r, "need") if x.startswith("Not in your library")]
    assert missing[0].startswith("Not in your library: Dr. Seuss on the Loose (1973), airs Dec 1, 7:00pm"), missing[:2]
    assert len(missing) == 56 - 3 == r["need"], len(missing)
    assert any(x.startswith("You have 3 of 56") for x in lines(r)), lines(r)
    planned = next(x for x in lines(r) if "planned exactly" in x)
    assert planned.startswith("6 listings are planned exactly as they aired, 2 are standing in"), planned
    text = xmascheck.as_text(r)
    assert "25 Days of Christmas check, December 2008: 0 wrong, " in text and "53 titles to get" in text and "What counts as Christmas" in text
    # a title was added and the plan is out of date
    app.catalog = catalog(movie("loose", "Dr. Seuss on the Loose", 1973, 25))
    app.catalog.scanned_at = now
    r = xmascheck.check(app, 2008, now)
    assert any("you have Dr. Seuss on the Loose, but" in x for x in lines(r, "bad")), lines(r, "bad")
    # the wrong thing planned on the Christmas channel
    app.catalog = catalog()
    app.catalog.scanned_at = now
    item = next(x for x in app.schedules.get("xm").items if x["k"] == "c" and x["s"] > now)
    item["m"] = "swe0"
    r = xmascheck.check(app, 2008, now)
    assert any("aren't Christmas: Santa Ana Street Fight" in x for x in lines(r, "bad")), lines(r, "bad")
    # off time
    p = app.schedules.get("abc25")
    b = next(b for b in p.blocks if b["title"] == "The Polar Express")
    b["s"] -= 60
    assert any("The Polar Express doesn't start on time" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    b["s"] += 60
    # a copy that's too long, one that's too short, one whose file is gone
    here = os.path.dirname(os.path.abspath(__file__))
    app.catalog = catalog(movie("mary", "Mary Poppins", 1964, 200), movie("jing", "Jingle All the Way", 1996, 41),
                          movie("fam", "The Family Man", 2000, 125, file=os.path.join(here, "gone.mkv")))
    app.catalog.scanned_at = now
    r = xmascheck.check(app, 2008, now)
    assert any(x.startswith("Mary Poppins: your copy is 200 minutes, longer") for x in lines(r, "warn")), lines(r, "warn")
    assert any(x.startswith("Jingle All the Way: your copy is only 41") for x in lines(r, "warn"))
    assert any(x.startswith("The Family Man: its file isn't there") for x in lines(r, "bad"))
    # settings that would spoil it
    d = app.cfg.data
    d["holidays"]["christmas"].update(start="12-10")
    assert any("doesn't cover December 1 to 25" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    d["holidays"]["christmas"].update(start="12-01", enabled=False)
    assert any("switched off on the Holidays page" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    d["holidays"]["christmas"]["enabled"] = True
    d["metadata"]["include_specials"] = False
    assert any("Specials" in x for x in lines(xmascheck.check(app, 2008, now), "warn"))
    ch["enabled"] = False
    assert any("is switched off" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    ch["enabled"], ch["commercials"]["enabled"] = True, False
    assert any("Commercials are switched off" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    ch["quick"] = {"until": now + 600}
    assert any("test mode" in x for x in lines(xmascheck.check(app, 2008, now), "bad"))
    app.catalog.scanned_at = now - 5 * 86400
    assert any("last scanned 5 days ago" in x for x in lines(xmascheck.check(app, 2008, now), "warn"))
    print("the check: OK")


async def check_ears():
    """Listening for what a file really is: pieces all through it, stopping as soon as it's sure."""
    from app import listen, xmasears
    says()
    assert xmasears.words_in("Merry Christmas, Santa!") == ["merry", "christmas", "santa"]
    assert not xmasears.words_in("We drove from Santa Monica to the coffee house. It was a present.")
    for mins in (1, 5, 22, 48, 130):
        at = xmasears.places(mins * 60)
        assert at == sorted(set(at), key=at.index) and 1 <= len(at) <= 16, at
        assert min(at) >= 0 and max(at) + 30 <= mins * 60 + 1, (mins, at)
        if len(at) >= 8:
            early = sorted(at[:4])
            assert early[0] < mins * 60 * 0.35 and early[-1] > mins * 60 * 0.6, "the first few pieces should cover the show"
    asked, waits, said, broken = [], [], {}, set()

    class Fake(listen.Listener):
        def _hear(self, f):
            asked.append((f["id"], f["in"], f["dur"]))
            if f["id"] in broken:
                raise RuntimeError("no sound")
            n = sum(1 for a in asked if a[0] == f["id"])
            return said.get(f["id"], lambda n: "Merry Christmas everyone, says Santa.")(n)
    listen.Listener, real, was_there = Fake, listen.Listener, listen.available
    listen.available = lambda: True
    try:
        app = make_app(catalog(), [])
        app.listener = SimpleNamespace(progress={"running": False})

        async def wait(stop, waiting):
            waits.append(1)
        app.quiet = SimpleNamespace(wait=wait)
        ears = app.ears = xmasears.Ears(app)
        said["fre0"] = lambda n: "Could I have a coffee please."          # the wrong file
        said["fre1"] = lambda n: "Nice tree." if n < 5 else "Merry Christmas"  # only said later on
        said["fre2"] = lambda n: "I went to Santa Monica."
        broken.add("fre3")
        said["fre4"] = lambda n: "He's a merry old soul." if n == 2 else "Coffee, please."
        said["fre5"] = lambda n: "Merry that." if n in (2, 9) else "Coffee."

        async def run():
            assert ears.start() and not ears.start(), "started twice"
            await ears.task
        titles = {x["id"] for x in ears.titles()}
        assert {"fre0", "elf", "terrifier", "maybee0"} <= titles and "cars" not in titles, titles
        await run()
        assert not ears.progress["running"] and not ears.progress["error"], ears.progress
        assert ears.note("elf")[0] == "heard" and "merry" in ears.note("elf")[1]
        assert ears.note("fre0")[0] == "unheard" and "never heard" in ears.note("fre0")[1] and "8 minutes" in ears.note("fre0")[1]
        assert ears.note("fre1")[0] == "heard" and ears.note("fre2")[0] == "unheard"
        assert ears.note("fre4")[0] == "unheard" and "only one Christmas word (“merry”)" in ears.note("fre4")[1]
        assert ears.note("fre5")[0] == "heard", "it adds up over the pieces"
        assert ears.note("fre3") == ("", ""), "what couldn't be read isn't filed as heard"
        assert sum(1 for a in asked if a[0] == "elf") == 1, "it stops once it's sure"
        assert sum(1 for a in asked if a[0] == "fre0") == 16 and len(waits) == len(asked), "it makes way before every piece"
        assert all(d <= 30 for _, _, d in asked)
        # each file once; one that's been replaced, again
        asked.clear()
        broken.clear()
        await run()
        assert {a[0] for a in asked} == {"fre3"}, asked
        app.catalog.items["fre0"]["dur"] += 60
        assert ears.note("fre0") == ("", "") and [x["id"] for x in ears.todo()] == ["fre0"]
        said.pop("fre0")
        await run()
        assert ears.note("fre0")[0] == "heard"
        # it's kept, and after a restart nothing is heard again
        again = xmasears.Ears(app)
        assert again.note("elf")[0] == "heard" and not again.todo()
        # the check points out the wrong file, and stops when you say it's right
        ch = xmas_ch()
        app.cfg.data["channels"].append(ch)
        now = time.time()
        r = xmascheck.check(app, 2008, now)
        assert any(x.startswith("Friends: Christmas 2: listened to 8 minutes") for x in lines(r, "warn")), lines(r, "warn")
        n = sum(1 for t in seasons.matches(app.catalog, "christmas", {}).values() for i in t if ears.note(i)[0] == "heard")
        assert n > 5 and f"{n} of them were listened to, and Christmas is really heard in them." in lines(r, "ok"), lines(r, "ok")
        assert not any("haven't been listened to" in x for x in lines(r))
        says(no=["elf"])
        assert "elf" not in {x["id"] for x in ears.titles()}, "no need to hear what you've said isn't Christmas"
        says(yes=["fre2"])
        assert not any("Christmas 2" in x for x in lines(xmascheck.check(app, 2008, now), "warn"))
        says()
        ears.heard.pop("elf")
        assert any(x.startswith("1 haven't been listened to") for x in lines(xmascheck.check(app, 2008, now), "need"))
        # stopping part-way through a file doesn't file it as heard
        said["elf"] = lambda n: setattr(ears, "stop", True) or "Nice weather."
        await run()
        assert ears.note("elf") == ("", ""), "part of it isn't all of it"
        said.pop("elf")
        # nothing can be heard at all: it says so rather than trying them all
        ears.heard.clear()
        broken.update(titles)
        asked.clear()
        await run()
        assert "no sound" in ears.progress["error"] and len(asked) == 4, (ears.progress, len(asked))
        app.listener.progress["running"] = True
        try:
            ears.start()
            raise AssertionError("two models in memory at once")
        except RuntimeError as e:
            assert "listening to commercials" in str(e)
        app.listener.progress["running"] = False
        ears.progress["running"] = True
        try:
            real(app).start()
            raise AssertionError("two models in memory at once (the other way round)")
        except RuntimeError as e:
            assert "Christmas episodes" in str(e)
    finally:
        listen.Listener, listen.available = real, was_there
    print("listening: OK")


def check_speed():
    cat = catalog()
    cat.shows["big"] = {**cat.shows["fr"], "id": "big", "collections": []}
    cat.episodes["big"] = [{**cat.episodes["fr"][8], "id": f"b{i}", "show": "big", "title": f"The One with Thing {i}",
                            "summary": "They go to the coffee house and talk about their day. " * 8} for i in range(7000)]
    cat.reindex()
    t = time.perf_counter()
    seasons.review(cat, {})
    took = time.perf_counter() - t
    assert took < 0.8, f"judging 7000 episodes took {took:.1f} s"
    print(f"speed: OK (7000 episodes in {took * 1000:.0f} ms)")


async def main():
    check_judge()
    check_review()
    check_slashers()
    await check_ads()
    check_find()
    await check_replan()
    await check_shelf()
    await check_check()
    await check_ears()
    check_speed()
    print("ALL CHRISTMAS ACCURACY CHECKS PASSED")


asyncio.run(main())
