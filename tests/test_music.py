"""Music video checks: which songs, and which YouTube result is really a song's video. No internet needed: the
results are real ones, as YouTube's search gave them on 2026-11-30. Run: python tests/test_music.py"""
import asyncio
import json
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from app import folders, music, youtube  # noqa: E402
from app.music import clean_song, is_song, judge, pick, songs_from  # noqa: E402

# (seconds, views, uploader, title)
REAL = {
    ("Nirvana", "Smells Like Teen Spirit", 301): (0, [
        (279, 2283609845, "Nirvana", "Nirvana - Smells Like Teen Spirit (Official Music Video)"),
        (300, 15961114, "7clouds Rock", "Nirvana - Smells Like Teen Spirit (Lyrics)"),
        (301, 2799229, "Grunge +", "Nirvana - Smells Like Teen Spirit"),
        (300, 1206, "classicrockhits", "Nirvana - Smells Like Teen Spirit Official Video 1991 [HQ]"),
        (284, 107345, "Free Fire", "Nirvana - Smells Like Teen Spirit (Director's Cut)"),
        (278, 358900, "Life Sucks", "Smells Like Teen Spirit (Two Screens:  Kurt Cobain's cut and Director's cut)"),
        (277, 4821, "CatBoy", "Nirvana - Smells Like Teen Spirit (4K HDR10 30fps)")]),
    ("TLC", "No Scrubs", 214): (0, [
        (250, 546841117, "TLC", "TLC - No Scrubs (Official HD Video)"),
        (215, 49594029, "7clouds", "TLC - No Scrubs (Lyrics)"),
        (250, 25313, "MVIDEO4K", "[4K] TLC - No Scrubs (Music Video)"),
        (223, 517429, "Santiagocuellarmk99", "TLC - No Scrubs (Lyrics and Music Video)"),
        (258, 41136, "thelanoz video Comeback", "TLC - No Scrubs (Official 4K 60FPS Video)"),
        (219, 6204217, "Top Squad", "TLC - No Scrubs")]),
    ("blink-182", "All the Small Things", 168): (0, [
        (171, 440950501, "blink-182", "blink-182 - All The Small Things (Official Music Video)"),
        (171, 2361325, "Skyline95100", "Blink 182 - All the Small Things (HQ)"),
        (167, 1148618, "blink-182", "blink-182 - All The Small Things"),
        (176, 1055084, "Sing King", "blink-182 - All the Small Things (Karaoke Version)"),
        (147, 161830292, "blink-182", "blink-182 - What's My Age Again? (Official Music Video)"),
        (223, 516965, "Music Films", "Blink 182 - All The Small Things Live 1999 (Mark Tom and Travis Show)")]),
    ("Missy Elliott", "Work It", 263): (0, [
        (266, 199070147, "Missy Elliott", "Missy Elliott - Work It [Official Music Video]"),
        (266, 868835, "Song des Tages", "Missy Elliott - Work It (Official Video) l Throwback Thursday"),
        (263, 199049, "Missy Elliott", "Work It"),
        (299, 75190, "Album Jamz", "Missy Elliott - Work It")]),
    ("Fiona Apple", "Criminal", 341): (0, [
        (264, 55418782, "fionaapple", "Fiona Apple - Criminal (Official HD Video)"),
        (343, 4849325, "fionaapple", "Criminal"),
        (360, 492537, "The Howard Stern Show", "Fiona Apple “Criminal” on the Stern Show (1997)"),
        (326, 12850387, "fionaapple", "Fiona Apple - Shadowboxer (Official HD Video)"),
        (236, 10754079, "fionaapple", "Fiona Apple - Fast As You Can"),
        (345, 66694, "Bezz Music", "Fiona Apple - Criminal [HD]")]),
    ("Korn", "Freak on a Leash", 255): (0, [
        (267, 436981209, "KoRn", "Korn - Freak On A Leash (Official Video)"),
        (267, 60037, "el canal secundario de s", "KoRn - Freak On A Leash (Uncensored Music Video)"),
        (268, 24449, "Remastered By Criszato", "[4K] Korn - Freak On A Leash | REMASTERED"),
        (256, 3228839, "The Korn Projekt", "Korn - Freak on a Leash"),
        (279, 8912942, "Alternative Voltage", "Korn - Freak On A Leash | Live at Woodstock 99")]),
    ("OutKast", "Hey Ya!", 235): (0, [
        (304, 809019109, "Outkast", "Outkast - Hey Ya! (Official HD Video)"),
        (310, 34132, "MASTER RJ", "Outkast - Hey Ya! (Official Video) [4K Remastered]"),
        (355, 22056, "Bad Boy Edd", "OutKast - Hey Ya! Official Music Video MTV Germany"),
        (211, 1225355, "Outkast", "OutKast - Hey Ya!")]),
    # songs that never had a video: the right answer is nothing
    ("Nirvana", "Territorial Pissings", 143): (None, [
        (152, 10547472, "Nirvana", "Nirvana - Territorial Pissings (Live At The Paramount/1991)"),
        (144, 5086783, "Nirvana", "Nirvana - Territorial Pissings (Audio)"),
        (219, 203553, "MusicVideos4K", "Nirvana - Territorial Pissings - Tonight With Jonathan Ross (4K 60 FPS)"),
        (143, 13056, "MRKRAA32", "Nirvana - Territorial Pissings (Music video)"),
        (178, 7769257, "Nirvana", "Nirvana - Territorial Pissings (Live at Reading 1992)"),
        (144, 14871, "ivan uriel cruz valerio", "Nirvana-Territorial Pissings Video Oficial"),
        (190, 545765, "David Castillo", "Nirvana - Territorial Pissings [Live] (12/06/91, Tonight with Jonathan Ross)")]),
    ("Radiohead", "How to Disappear Completely", 356): (None, [
        (357, 0, "", "How to Disappear Completely"),
        (352, 0, "", "Radiohead \"How To Disappear Completely\" Original Music Video by David Herrera"),
        (163, 0, "", "Radiohead - How To Disappear Completely (Unreleased Video)"),
        (351, 0, "", "Radiohead How to Disappear Completely Music Video Kid A"),
        (357, 0, "", "Radiohead - How To Disappear Completely")]),
}


def res(rows):
    return [{"id": f"v{i}", "url": f"https://youtu.be/v{i}", "duration": d, "views": v, "uploader": u, "title": t}
            for i, (d, v, u, t) in enumerate(rows)]


def song(artist, title, n=200, **k):
    return {"artist": artist, "title": title, "len": n, **k}


def check_real_results():
    for (artist, title, n), (want, rows) in REAL.items():
        got, why = pick(song(artist, title, n), res(rows))
        assert (got and got["id"]) == (None if want is None else f"v{want}"), (artist, title, got, why)
        for i, r in enumerate(res(rows)):  # and nothing but the real video passes on its own, either
            score, w = judge(song(artist, title, n), r)
            assert bool(score) == (i == want), (r["title"], r["uploader"], score, w)
    print(f"real searches: OK ({len(REAL)} songs, {sum(len(r) for _w, r in REAL.values())} results)")


def check_names():
    def ok(artist, title, uploader, name, views=5_000_000, d=220, n=200):
        return bool(judge(song(artist, title, n), res([(d, views, uploader, name)])[0])[0])
    # a song whose own name has a "bad" word, and artists written every which way
    assert ok("Oasis", "Live Forever", "Oasis", "Oasis - Live Forever (Official Video)")
    assert ok("Garbage", "Special", "Garbage", "Garbage - Special (Official Video)")
    assert ok("The Cardigans", "Lovefool", "TheCardigansVEVO", "The Cardigans - Lovefool (Official Music Video)")
    assert ok("P!nk", "Get the Party Started", "PinkVEVO", "P!nk - Get The Party Started (Official Video)")
    plain = ("Beyoncé", "Crazy in Love", "BeyoncéVEVO", "Beyoncé - Crazy In Love ft. JAY Z")
    assert ok(*plain, 900_000_000, d=237, n=220), "their own, much watched, and not the album's length"
    assert not ok(*plain, 9_000_000, d=221, n=220) and not ok(*plain, 80_000, d=237, n=220), "could be the album's audio"
    assert ok("Beyoncé", "Crazy in Love", "BeyoncéVEVO", "Beyoncé - Crazy In Love (Video) ft. JAY Z")
    assert ok("Jay-Z", "99 Problems", "JAY-Z", "JAY-Z - 99 Problems (Official Music Video)")
    assert ok("AC/DC", "Thunderstruck", "AC/DC", "AC/DC - Thunderstruck (Official Video)")
    assert ok("Blur", "Song 2", "Blur", "Blur - Song 2 (Official Music Video)")
    assert ok("U2", "One", "U2", "U2 - One (Official Music Video)")
    assert ok("Third Eye Blind", "Jumper", "Someone", "Third Eye Blind - Jumper (Official Music Video)", 3_000_000)
    assert not ok("U2", "One", "U2", "U2 - Beautiful Day (Official Music Video)")
    assert not ok("Blur", "Song 2", "Blur", "Blur - Song 2 (Official Music Video)", d=30)
    assert not ok("Third Eye Blind", "Jumper", "Someone", "Third Eye Blind - Jumper (Official Music Video)", 30_000)
    assert not ok("Nine Inch Nails", "Hurt", "Johnny Cash", "Johnny Cash - Hurt (Official Music Video)", 200_000_000)
    assert not ok("Korn", "Blind", "Korn", "Korn - Blind (Live from Woodstock) Official Video")
    assert not ok("Weezer", "Buddy Holly", "Weezer", "Weezer - Buddy Holly (Official Music Video) Reaction")
    assert not ok("Hole", "Violet", "Hole", "Hole - Violet (Official Audio)")
    assert not ok("Blur", "Parklife", "Blur", "Parklife", d=187, n=187), "album audio on the artist's own channel"
    # found by trying it on songs it had never seen
    assert ok("2Pac", "California Love", "2Pac", "2Pac ft. Dr. Dre and Roger Troutman - California Love (Official Music Video)", d=407)
    assert ok("Salt-N-Pepa", "Shoop", "Salt-N-Pepa", "Salt-N-Pepa - Shoop", 158_000_000, d=243, n=247)
    assert not ok("Salt-N-Pepa", "Shoop", "Salt-N-Pepa", "Shoop", 158_000_000, d=243, n=247), "album audio is named just the song"
    assert ok("Aaliyah", "Try Again", "Blackground Records 2.0", "Aaliyah -Try Again (Original Video)", 69_000_000)
    assert not ok("Radiohead", "Let Down", "David Herrera", "Radiohead - Let Down (Original Music Video)", 90_000)
    assert ok("Linkin Park", "In the End", "Linkin Park", "In The End [Official HD Music Video] - Linkin Park")
    assert not ok("Pearl Jam", "Black", "Pearl Jam", "Pearl Jam - Black (Official Audio)", 117_000_000)
    assert not ok("Eve", "Who's That Girl", "Eve", "Eve ft. Gwen Stefani - Let Me Blow Ya Mind (Official Video)"), "a guest isn't the song"
    print("names: OK")


def check_unlisted():
    """Sometimes the search doesn't say whose a video is: it's looked up, and judged again by that."""
    rows = res([(121, 0, "", "The White Stripes - Fell In Love With A Girl (Official Music Video)"),
                (164, 0, "", "White Stripes Perform \"Fell In Love With A Girl\" | Letterman")])
    s, asked = song("The White Stripes", "Fell in Love with a Girl", 110), []

    def look(up, views):
        return lambda r: (asked.append(r["id"]), {**r, "uploader": up, "views": views})[1]
    assert pick(s, rows, look("The White Stripes", 40_000_000))[0]["id"] == "v0" and asked == ["v0"], "looked up more than it had to"
    assert pick(s, rows, look("some fan", 900))[0] is None
    assert pick(s, rows, lambda r: None)[0] is None and pick(s, rows)[0] is None
    print("unlisted uploaders: OK")


def check_songs():
    assert clean_song("Come as You Are (2011 Remaster)") == "Come as You Are"
    assert clean_song("Work It [Explicit]") == "Work It"
    assert clean_song("Creep - Remastered 2009") == "Creep"
    assert clean_song("Crazy in Love (feat. JAY-Z)") == "Crazy in Love" == clean_song("Crazy in Love feat. JAY-Z")
    assert clean_song("(I Can't Get No) Satisfaction") == "(I Can't Get No) Satisfaction", "part of the song's name"
    assert clean_song("What's the Frequency, Kenneth?") == "What's the Frequency, Kenneth?"
    for t in ("Live Forever", "Live and Let Die", "Introspection", "Acoustic Motorbike", "Remix (Ignition)"):
        assert is_song(t), t
    for t in ("Alive (Live)", "Alive - Live at Red Rocks", "Intro", "Skit: The Pizza", "Hurt (Acoustic)", "Closer [Remix]", "Interlude 2"):
        assert not is_song(t), t
    albums = {"1": {"year": 1991, "studio": "DGC"}, "2": {"year": 2002, "studio": "Geffen"}, "3": {"year": 1999, "studio": "X"}}

    def t(artist, title, album, year, **k):
        return {"grandparentTitle": artist, "title": title, "parentTitle": album, "parentYear": year, "duration": 301000, **k}
    got = songs_from([
        t("Nirvana", "Lithium", "Nirvana (The Best of)", 2002, parentRatingKey="2", ratingCount=900),
        t("Nirvana", "Lithium (2021 Remaster)", "Nevermind", 1991, parentRatingKey="1", ratingCount=500, viewCount=3),
        t("Nirvana", "You Know You're Right", "Greatest Hits", 2002, parentRatingKey="2"),
        t("Various Artists", "Steal My Sunshine", "Go Soundtrack", 1999, parentRatingKey="3", originalTitle="Len"),
        t("Len", "Steal My Sunshine", "You Can't Stop the Bum Rush", None, parentRatingKey="3"),
        t("Various Artists", "Mystery", "Hits of the 90s", 1999), t("Nirvana", "Something (Live)", "Nevermind", 1991)], albums)
    L = got["nirvana|lithium"]
    assert (L["year"], L["album"], L["label"], L["pop"], L["plays"]) == (1991, "Nevermind", "DGC", 900, 3), L
    assert got["nirvana|youknowyoureright"]["year"] == 0, "a hits collection's year says nothing about its songs"
    assert got["len|stealmysunshine"]["year"] == 1999, "the album's own year, when the track has none"
    assert len(got) == 3, list(got)
    print("songs: OK")


async def check_finder():
    """Looking and downloading, with a pretend Plex and YouTube: nothing is downloaded until it's asked for,
    it stops at the space limit and when YouTube refuses, and picks up where it left off."""
    music.EVERY = 0
    tracks = [{"grandparentTitle": f"Band {i}", "title": f"Song {i}", "parentTitle": f"Album {i}", "parentRatingKey": str(i),
               "duration": 200000, "ratingCount": i, "parentYear": 1995 if i % 2 else 2003} for i in range(1, 13)]
    tracks += [{"grandparentTitle": "Old", "title": "Thing", "parentTitle": "A", "parentRatingKey": "50", "parentYear": 1975}]

    class Plex:
        async def sections(self):
            return [{"id": "5", "title": "Music", "type": "artist"}, {"id": "1", "title": "TV", "type": "show"}]

        async def items(self, _section, kind):
            for x in ([{"ratingKey": str(i), "year": 1995, "studio": f"Label {i}"} for i in range(1, 13)] if kind == 9 else tracks):
                yield x
    started = []
    cfg = types.SimpleNamespace(data={"sources": {"music_videos": []}}, save=lambda: None)
    app = types.SimpleNamespace(plex=lambda: Plex(), cfg=cfg, finder=None, ffmpeg=types.SimpleNamespace(ffmpeg="ffmpeg"),
                                scanner=types.SimpleNamespace(progress={}, start=lambda manual: started.append(manual)))
    searched, fetched, mode = [], [], {"m": "ok"}

    def search(q, n):
        searched.append(q)
        if mode["m"] == "down":
            raise OSError("no answer")
        i = q.split()[1]
        return res([(210, 9_000_000, f"Band {i}", f"Band {i} - Song {i} (Official Video)")]) if int(i) % 3 else []

    def download(url, folder, name, *_a):
        fetched.append(url)
        if mode["m"] == "403":
            raise RuntimeError("HTTP Error 403: Forbidden")
        os.makedirs(folder, exist_ok=True)
        p = os.path.join(folder, name + ".mp4")
        open(p, "wb").write(b"x" * 1000)
        return p, {}
    youtube.search, youtube.download, youtube.available = search, download, lambda: True
    usage = music.shutil.disk_usage
    music.shutil.disk_usage = lambda _p: types.SimpleNamespace(free=mode.get("free", 500e9))
    M = music.MusicFinder(app)
    assert [x["id"] for x in await M.libraries()] == ["5"]
    M.start_look("5", ["90s"], 4)
    try:
        M.start_look("5", ["90s"], 4)
        raise SystemExit("started twice")
    except RuntimeError:
        pass
    await M.task
    assert searched == [f"Band {i} Song {i} official music video" for i in (11, 9, 7, 5)], "the best known of the 90s first"
    assert not fetched and not os.path.exists(music.OWN), "downloaded something that was only to be looked for"
    s = M.summary()
    assert [x["artist"] for x in s["found"]] == ["Band 11", "Band 7", "Band 5"] and s["have"] == 0, s
    assert M.progress["stats"] == {"songs": 13, "in_years": 6, "undated": 0, "left": 2}, M.progress["stats"]
    searched.clear()
    M = music.MusicFinder(app)  # after a restart it carries on with the rest
    M.start_look("5", ["90s", "2000s"], 100)
    await M.task
    assert len(searched) == 8 and not any(" 11 " in q or "Band 9 " in q for q in searched), searched
    mode["m"] = "down"
    M.index.clear()
    searched.clear()
    M.start_look("5", ["90s", "2000s"], 100)
    await M.task
    assert len(searched) == 3 and not M.index, "kept asking a YouTube that isn't answering, or filed songs as having no video"
    mode["m"] = "ok"
    M.start_look("5", ["90s", "2000s"], 100)
    await M.task
    keys = [x["key"] for x in M.summary()["found"]]
    assert len(keys) == 8
    mode["m"] = "403"
    M.start_download(keys, 10**9)
    await M.task
    assert len(fetched) == 3 and not started and M.summary()["have"] == 0, "kept going while YouTube refuses"
    mode["m"] = "ok"
    M.start_download(keys, 2500)
    await M.task
    assert M.summary()["have"] == 3 and started == [True] and len(cfg.data["sources"]["music_videos"]) == 1
    n = len(fetched)
    M.start_download(keys, 10**9)
    await M.task
    assert M.summary()["have"] == 8 and len(fetched) == n + 5 and len(cfg.data["sources"]["music_videos"]) == 1, "fetched some twice"
    assert not os.path.exists(music.OWN / "_new")
    rec = M.index[keys[0]]
    path = str(music.OWN / rec["file"])
    assert music.credits_of(path) == {"artist": rec["artist"], "title": rec["title"], "album": rec["album"],
                                      "label": rec["label"], "year": rec["year"]}, music.credits_of(path)
    os.remove(path)
    mode["free"] = 5e9
    M.start_download(keys, 10**9)
    await M.task
    assert M.summary()["have"] == 7, "downloaded with the disk nearly full"
    music.shutil.disk_usage = usage
    for bad in ((["80s"], 5), ([], 5)):
        try:
            M.start_look("5", *bad)
            raise SystemExit("accepted " + str(bad))
        except ValueError:
            pass
    print("finder: OK")


async def check_scan():
    """A downloaded video's credits come from what was saved with it, not from its file name."""
    root = tempfile.mkdtemp()
    d = os.path.join(root, "1991")
    os.makedirs(d)
    p = os.path.join(d, "AC_DC - Who_s [abc].mp4")
    open(p, "wb").write(b"x")
    json.dump({"artist": "AC/DC", "title": "Who's", "album": "A", "label": "L", "year": 1991}, open(p + ".mv.json", "w"))
    open(p.replace("AC_DC", "Plain"), "wb").write(b"x")

    class Pr:
        async def probe(self, _p):
            return {"v": True, "dur": 200, "a": True, "ch": [], "h": 480, "q": None}
    items = await folders.scan_folder(root, "music_videos", Pr())
    it = next(x for x in items if "AC_DC" in x["file"])
    assert (it["artist"], it["title"], it["album"], it["label"], it["year"]) == ("AC/DC", "Who's", "A", "L", 1991), it
    assert len(items) == 2 and next(x for x in items if "Plain" in x["file"])["artist"] == "Plain"
    print("scan: OK")


def check_files():
    f = music.file_for({"artist": "../..//etc", "title": "a:b*?\"<>|\n", "year": 1999}, "../x")
    assert music.OWN in f.parents and f.parent.name == "1999" and ".." not in f.name.split("[")[1], f
    assert len(music.file_for({"artist": "a" * 300, "title": "b" * 300, "year": 1999}, "x").name) < 200
    print("file names: OK")


async def main():
    check_real_results()
    check_names()
    check_unlisted()
    check_songs()
    check_files()
    await check_scan()
    await check_finder()
    print("ALL MUSIC CHECKS PASSED")

asyncio.run(main())
