"""Music videos for the songs in your Plex music library, for an MTV that plays what you listen to.

The songs (artist, title, album, record label, year) come from Plex. Each one from the years you choose,
best known first, is looked up on YouTube, and only its real video counts: see judge(). You see what was
found before anything is downloaded. Leaving a song out is better than airing a lyric video, album audio
with a still picture, a concert, or something a fan made for a song that never had a video.

Videos are saved at 480 lines, as they aired, in "music videos/<year>/" in Rerun's data folder, each with
a small file of what MTV's credits would say (artist, song, album, label, year).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import unicodedata

from .store import DATA_DIR, atomic_write_json, read_json

log = logging.getLogger("rerun.music")

OWN = DATA_DIR / "music videos"
INDEX = DATA_DIR / "music_videos.json"   # {song key: the song, and what was found for it}
V = 1                    # songs looked up by an older judge are looked up again
HEIGHT = 480
ERAS = {"90s": (1990, 1999), "2000s": (2000, 2009)}
KEEP_FREE = 10_000_000_000
SECONDS = (60, 900)      # a music video is this long
EVERY = 1.5              # seconds between searches, so YouTube isn't hammered

_BRACKET = re.compile(r"\s*[\(\[]([^\)\]]*)[\)\]]")
_VERSION = re.compile(r"remaster|\bversion\b|\bedit\b|\balbum\b|\bsingle\b|explicit|\bclean\b|\bmono\b|\bstereo\b|bonus|deluxe|"
                      r"^(feat|ft|featuring|with)\b|^\d{4}$|original mix|from (the|\")", re.I)
_NOT_THE_SONG = re.compile(r"\b(live|skit|intro|outro|interlude|demo|acoustic|karaoke|instrumental|remix|commentary|session|"
                           r"reprise|a ?cappella|rehearsal|outtake|unplugged|rmx|dub|megamix|medley)\b", re.I)
_ONLY = re.compile(r"^(intro|outro|interlude|skit|hidden track|untitled|prelude|overture|commentary)\b", re.I)
_COMPILATION = re.compile(r"greatest|\bhits\b|best of|the very best|essential|anthology|collection|\bgold\b|singles|"
                          r"now that'?s what|retrospective|platinum|ultimate|\bbox ?set\b|soundtrack|compilation|"
                          r"\b(19|20)\d\d\s*[-–]\s*(19|20)?\d\d\b|decade|\bsongs of\b|\d0'?s\b", re.I)

# words that mean it isn't the song's video, when they aren't part of the song's own name or the artist's
_BAD = {"lyric", "lyrics", "letra", "legendado", "subtitulado", "sub", "karaoke", "cover", "covers", "live", "audio", "remix",
        "reaction", "reacts", "making", "behind", "scenes", "tutorial", "lesson", "drum", "drums", "bass", "guitar", "piano",
        "8d", "slowed", "reverb", "sped", "nightcore", "instrumental", "teaser", "trailer", "parody", "tribute", "concert",
        "session", "sessions", "unplugged", "acoustic", "performance", "performs", "perform", "rehearsal", "demo",
        "interview", "fanmade", "fan", "unofficial", "ai", "visualizer", "visualiser", "short", "shorts", "cut", "screens",
        "loop", "mashup", "vs", "unreleased", "alternate", "alternative", "episode", "full", "album", "playlist", "hour",
        "hours", "compilation", "mix", "festival", "tour", "woodstock", "jools", "letterman", "conan", "snl", "pops",
        "tonight", "show", "stern", "awards", "vmas", "reading", "paramount", "anniversary", "bts", "explained", "review",
        "countdown", "germany", "edit", "outtakes", "blooper", "bloopers", "reversed", "backwards", "chipmunk", "bardcore"}
_UPSCALE = {"4k", "60fps", "50fps", "120fps", "hdr", "hdr10", "upscale", "upscaled", "remastered", "remaster", "fps", "uhd", "8k"}
_FILLER = {"official", "music", "video", "videoclip", "clip", "hd", "hq", "version", "explicit", "clean", "dirty", "uncensored",
           "censored", "original", "promo", "oficial", "from", "the", "by", "and", "a", "high", "quality", "in", "of", "mv"}


def words(s: str) -> list[str]:
    """A name as it's compared: plain lower-case words ("Beyoncé" as beyonce, "Hey Ya!" as hey ya, "Ke$ha" as kesha)."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"(?<=[a-z])!(?=[a-z])", "i", s)  # P!nk
    s = s.replace("&", " and ").replace("$", "s").replace("'", "").replace("’", "")
    return re.findall(r"[a-z0-9]+", s)


def squash(s: str) -> str:
    w = words(s)
    return "".join(w[1:] if len(w) > 1 and w[0] == "the" else w)


def clean_song(title: str) -> str:
    """A track's name without what only says which version it is ("(2011 Remaster)", "[Explicit]", "(feat. X)")."""
    t = _BRACKET.sub(lambda m: "" if _VERSION.search(m[1].strip()) else m[0], title or "")
    head, dash, tail = t.rpartition(" - ")
    if dash and _VERSION.search(tail):
        t = head
    t = re.sub(r"\s+(feat\.?|ft\.?|featuring)\s.+$", "", t, flags=re.I)
    return re.sub(r"\s+", " ", t).strip() or (title or "").strip()


def is_song(title: str) -> bool:
    """Not a skit, a live take or a remix. "Live Forever" is a song; "Alive (Live)" isn't the one with the video."""
    if _ONLY.match(title or ""):
        return False
    extra = " ".join(m[1] for m in _BRACKET.finditer(title or ""))
    _head, dash, tail = (title or "").rpartition(" - ")
    return not _NOT_THE_SONG.search(extra) and not (dash and _NOT_THE_SONG.search(tail))


def key_of(artist: str, title: str) -> str:
    return f"{squash(artist)}|{squash(title)}"


def _take(hay: list[str], needle: list[str]) -> list[str] | None:
    """`hay` without the first run of words that is `needle`, or None if it isn't in there."""
    n = len(needle)
    for i in range(len(hay) - n + 1):
        if hay[i:i + n] == needle:
            return hay[:i] + hay[i + n:]
    return None


def _take_name(hay: list[str], name: str) -> list[str] | None:
    """The same, however the name is split into words ("Blink 182", "blink-182", "Blink182")."""
    got = _take(hay, words(name))
    if got is not None:
        return got
    want = squash(name)
    for i in range(len(hay)):
        for j in range(i + 1, min(len(hay), i + 8) + 1):
            if "".join(hay[i:j]) == want:
                return hay[:i] + hay[j:]
    return None


def _own_channel(uploader: str, artist: str) -> bool:
    up, a = "".join(words(uploader)), "".join(words(artist))
    bare = squash(artist)
    return bool(up) and any(up == x + end or up == "the" + x + end for x in {a, bare} if x
                            for end in ("", "vevo", "official", "tv", "music", "channel", "band", "videos"))


def judge(song: dict, r: dict) -> tuple[float, str]:
    """(how sure, why) that a YouTube result is this song's real music video; 0 if it isn't.

    The name has to be the song's and the artist's, with nothing left over that says it's something else
    (live, lyrics, audio, a cover...). Then either it's the artist's own channel calling it the video, or a
    much-watched upload that calls itself the official one. Album audio sits on the artists' own channels
    too, so their own uploads count only if they say "video". A fan's "4K remaster" never does."""
    d = float(r.get("duration") or 0)
    if not SECONDS[0] <= d <= SECONDS[1]:
        return 0, "not a music video's length"
    # without the guests: "(feat. X)", "ft. X" to the end, or between the artist and the song ("2Pac ft. X - Song")
    title = re.sub(r"[\(\[]\s*(feat|ft|featuring)\b[^\)\]]*[\)\]]|\b(feat|ft|featuring)\b\.?((?!\s[-–—]\s)[^\)\]\(\[|])*", " ",
                   r.get("title") or "", flags=re.I)
    left = words(title)
    own = _own_channel(r.get("uploader") or "", song["artist"])
    after = _take_name(left, song["artist"])  # the artist first: "Korn" isn't part of the song
    if after is None:
        if not own:
            return 0, "another artist"
        after = left
    rest = _take_name(after, song["title"])
    if rest is None:
        return 0, "another song"
    bad = set(rest) & _BAD
    if bad:
        return 0, "it's " + "/".join(sorted(bad))
    official = "official" in rest or "oficial" in rest
    says = bool({"video", "videoclip", "mv"} & set(rest))
    strange = [w for w in rest if w not in _FILLER and w not in _UPSCALE and not re.fullmatch(r"\d{3,4}p?|(19|20)\d\d", w)]
    views = int(r.get("views") or 0)
    if len(strange) > 2:
        return 0, "the name says more than the song"
    if own:
        if says:
            return 10 + official - len(strange), "the artist's own video"
        if views >= 5_000_000 and song.get("len") and abs(d - song["len"]) > 8:
            return 4, "the artist's own, and not the album's length"
        if views >= 30_000_000 and after is not left and not strange:
            return 3, "the artist's own, watched too much to be album audio"
        return 0, "doesn't say it's the video"
    if set(rest) & _UPSCALE:
        return 0, "someone's remaster"
    if says and not strange and not official and "original" in rest and views >= 20_000_000:
        return 5, "the original video, uploaded by its label"
    if not (official and says) or strange:
        return 0, "doesn't say it's the official video"
    if not r.get("uploader"):
        return 8, "check whose it is"
    if views >= 1_000_000:
        return 5, "the official video, uploaded by someone else"
    return 0, "a fan's upload"


def pick(song: dict, results: list[dict], look=None) -> tuple[dict | None, str]:
    """The best result, or (None, why not). `look(url)` gets the details of one whose uploader isn't listed."""
    good, why = ranked(song, results, look)
    return (good[0][0], good[0][1]) if good else (None, why)


def ranked(song: dict, results: list[dict], look=None) -> tuple[list[tuple[dict, str]], str]:
    """Every result that's the song's real video, best first, each with why; and if there are none, why not."""
    good, whys = [], []
    for r in results:
        score, why = judge(song, r)
        if score == 8 and not r.get("uploader"):
            full = look(r) if look else None
            score, why = judge(song, full) if full and full.get("uploader") else (0, "couldn't tell whose it is")
            r = full or r
        if score:
            good.append((score, int(r.get("views") or 0), r, why))
        else:
            whys.append(why)
    if not good:
        close = [w for w in whys if w not in ("another song", "another artist", "not a music video's length")]
        return [], (max(set(close), key=close.count) if close else "nothing by that name")
    good.sort(key=lambda g: (g[0], g[1]), reverse=True)
    return [({**r, "score": score}, why) for score, _v, r, why in good], ""


def songs_from(tracks: list[dict], albums: dict[str, dict]) -> dict[str, dict]:
    """The songs in a music library, once each: {key: {"artist", "title", "album", "label", "year", "len", "pop"}}.
    The year is the earliest of the albums it's on; a hits collection's or soundtrack's year says nothing
    about its songs, so one that's only on those has year 0."""
    out: dict[str, dict] = {}
    for t in tracks:
        artist, title = t.get("grandparentTitle") or "", t.get("title") or ""
        various = squash(artist) in ("variousartists", "various", "soundtrack")
        if various:
            artist = t.get("originalTitle") or ""
        if not artist or not title or not is_song(title):
            continue
        name = clean_song(title)
        if not words(name) or not words(artist):
            continue
        al = albums.get(str(t.get("parentRatingKey"))) or {}
        album = t.get("parentTitle") or ""
        year = int(t.get("parentYear") or al.get("year") or 0)
        if various or _COMPILATION.search(album):
            year = 0
        rec = {"artist": artist, "title": name, "album": "" if not year else album, "label": al.get("studio") or "" if year else "",
               "year": year, "len": round(int(t.get("duration") or 0) / 1000),
               "pop": int(t.get("ratingCount") or 0), "plays": int(t.get("viewCount") or 0)}
        k = key_of(artist, name)
        was = out.get(k)
        if was is None:
            out[k] = rec
            continue
        first, other = (rec, was) if year and (not was["year"] or year < was["year"]) else (was, rec)
        out[k] = {**first, "pop": max(rec["pop"], was["pop"]), "plays": rec["plays"] + was["plays"],
                  "len": first["len"] or other["len"]}
    return out


def safe(s: str, n: int = 80) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", s).strip(" .")[:n].strip(" .") or "_"


def file_for(song: dict, vid: str):
    if song.get("xmas"):  # a folder of its own: what's in it plays on the Christmas music channel, and nowhere else
        return OWN / "Christmas" / f"{safe(song['artist'], 60)} - {safe(song['title'])} [{re.sub(r'[^A-Za-z0-9_-]', '', vid)}].mp4"
    return OWN / str(song["year"]) / f"{safe(song['artist'], 60)} - {safe(song['title'])} [{re.sub(r'[^A-Za-z0-9_-]', '', vid)}].mp4"


def credits_of(path: str) -> dict:
    """What was saved with a downloaded video: artist, song, album, label and year."""
    try:
        with open(path + ".mv.json", encoding="utf-8") as f:
            rec = json.load(f)
        return {k: rec[k] for k in ("artist", "title", "album", "label", "year", "director") if rec.get(k)}
    except (OSError, ValueError, AttributeError):
        return {}


_DIRECTOR = re.compile(r"^[\s•*-]*(?:video\s+)?direct(?:ed\s+by|or)(?:\s*\(s\))?\s*[:\-–—]?\s*(.{3,60}?)\s*$", re.I | re.M)


def director_in(description: str) -> str:
    """Who a video's description says directed it, or ""."""
    m = _DIRECTOR.search(description or "")
    if not m:
        return ""
    name = re.split(r"\s*(?:[|•(\[]|https?:|\bproduc|\bwritten|\bfor\b|,\s*produc)", m[1], maxsplit=1, flags=re.I)[0].strip(" .,-–:")
    plain = re.fullmatch(r"[^\W\d_][\w.'’&-]*(?:,?\s+[\w.'’&+-]+){0,6}", name)
    return name if plain and 3 <= len(name) <= 48 and not re.search(r"\b(the|this|video|official|of photography|cut|photo)\b", name, re.I) else ""


class MusicFinder:
    def __init__(self, app):
        self.app = app
        self.index: dict[str, dict] = read_json(INDEX, {})
        self.progress = {"running": False, "step": "", "done": 0, "total": 0, "error": "", "log": [], "stats": {}}
        self.task: asyncio.Task | None = None
        self.stop = False

    # ---- what's there ------------------------------------------------------------------
    def have(self, rec: dict) -> bool:
        return bool(rec.get("file")) and os.path.isfile(OWN / rec["file"])

    def summary(self) -> dict:
        """What was found for the songs in your music library. (The Christmas playlist's are xmasmusic.py's.)"""
        mine = {k: r for k, r in self.index.items() if not r.get("xmas")}
        found = [{"key": k, **{f: r.get(f) for f in ("artist", "title", "album", "year", "pop")}, "have": self.have(r),
                  "video": {f: (r.get("vid") or {}).get(f) for f in ("id", "url", "title", "uploader", "duration", "views")},
                  "off": bool(r.get("off")), "why": r.get("why", "")}
                 for k, r in mine.items() if r.get("vid")]
        found.sort(key=lambda x: (-(x["pop"] or 0), x["artist"].lower(), x["title"].lower()))
        have = [x for x in found if x["have"]]
        size = 0
        for r in mine.values():
            try:
                size += os.path.getsize(OWN / r["file"]) if r.get("file") else 0
            except OSError:
                pass
        missing: dict[str, int] = {}
        for r in mine.values():
            if not r.get("vid"):
                missing[r.get("why") or "?"] = missing.get(r.get("why") or "?", 0) + 1
        try:
            free = shutil.disk_usage(DATA_DIR).free
        except OSError:
            free = 0
        return {"found": found, "have": len(have), "bytes": size, "free": free, "looked": len(mine),
                "missing": sorted(missing.items(), key=lambda kv: -kv[1])[:8], "progress": self.progress}

    def set_off(self, keys: list[str], off: bool):
        for k in keys:
            if k in self.index:
                self.index[k]["off"] = off
        atomic_write_json(INDEX, self.index)

    def _note(self, text: str):
        self.progress["log"] = (self.progress["log"] + [text])[-40:]
        log.info("%s", text)

    def _begin(self, fn, *args):
        finder = getattr(self.app, "finder", None)
        if self.task and not self.task.done():
            raise RuntimeError("Already working on music videos")
        if finder and finder.task and not finder.task.done():
            raise RuntimeError("Wait for the commercial search to finish first (they share YouTube)")
        self.stop = False
        self.progress.update(running=True, step="Starting…", done=0, total=0, error="", log=[])
        self.task = asyncio.create_task(self._guard(fn, *args))

    async def _guard(self, fn, *args):
        try:
            await fn(*args)
        except Exception as e:
            log.exception("Music videos")
            self.progress["error"] = f"{e.__class__.__name__}: {e}"[:300]
        finally:
            atomic_write_json(INDEX, self.index)
            self.progress.update(running=False, step="")

    # ---- the songs -----------------------------------------------------------------------
    async def libraries(self) -> list[dict]:
        plex = self.app.plex()
        return [s for s in await plex.sections() if s["type"] == "artist"] if plex else []

    async def songs(self, section: str) -> dict[str, dict]:
        plex = self.app.plex()
        albums = {}
        self.progress["step"] = "Reading your albums from Plex"
        async for a in plex.items(section, 9):
            albums[str(a.get("ratingKey"))] = {"year": a.get("year"), "studio": a.get("studio") or ""}
        tracks = []
        async for t in plex.items(section, 10):
            tracks.append({k: t.get(k) for k in ("title", "grandparentTitle", "originalTitle", "parentTitle", "parentRatingKey",
                                                 "parentYear", "duration", "ratingCount", "viewCount")})
            if len(tracks) % 500 == 0:
                self.progress["step"] = f"Reading your songs from Plex ({len(tracks):,} so far)"
        return await asyncio.to_thread(songs_from, tracks, albums)

    # ---- looking ------------------------------------------------------------------------
    def start_look(self, section: str, eras: list[str], most: int):
        eras = [e for e in eras if e in ERAS]
        if not eras:
            raise ValueError("Choose the 90s, the 2000s or both")
        if not self.app.plex():
            raise ValueError("Connect Plex first")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self._begin(self._look, str(section), eras, max(1, min(int(most), 1000)))

    async def search(self, s: dict) -> tuple[dict | None, str]:
        """A song's real video on YouTube, or (None, why not)."""
        from . import youtube

        def look(r):
            return youtube.details(r["url"])
        results = await asyncio.to_thread(youtube.search, f"{s['artist']} {s['title']} official music video", 8)
        vid, why = await asyncio.to_thread(pick, s, results, look)
        if not vid and why not in ("nothing by that name", "doesn't say it's the video"):  # asked another way
            await asyncio.sleep(EVERY)
            results = await asyncio.to_thread(youtube.search, f"{s['artist']} - {s['title']} video vevo", 8)
            vid, why2 = await asyncio.to_thread(pick, s, results, look)
            why = why2 if vid else why
        return vid, why

    async def _look(self, section: str, eras: list[str], most: int):
        songs = await self.songs(section)
        years = [ERAS[e] for e in eras]
        wanted = {k: s for k, s in songs.items() if any(a <= s["year"] <= b for a, b in years)
                  and not (self.index.get(k) or {}).get("xmas")}  # (those are on the Christmas channel)
        undated = sum(1 for s in songs.values() if not s["year"])
        # the best known first: those are the ones that had videos. What you play most breaks ties.
        order = sorted((k for k in wanted if (self.index.get(k) or {}).get("v") != V),
                       key=lambda k: (-wanted[k]["pop"], -wanted[k]["plays"], k))[:most]
        self.progress["stats"] = {"songs": len(songs), "in_years": len(wanted), "undated": undated,
                                  "left": sum(1 for k in wanted if (self.index.get(k) or {}).get("v") != V)}
        self.progress["total"] = len(order)
        found = failed = 0
        for n, k in enumerate(order):
            if self.stop:
                break
            s = wanted[k]
            self.progress.update(done=n, step=f"Looking for {s['artist']} – {s['title']} ({found} found so far)")
            try:
                vid, why = await self.search(s)
                failed = 0
            except Exception as e:
                failed += 1
                self._note(f"Couldn't look up {s['artist']} – {s['title']}: {str(e)[:120]}")
                if failed >= 3:
                    self._note("YouTube didn't answer three times in a row, so the rest were left for next time.")
                    break
                continue
            old = self.index.get(k) or {}
            self.index[k] = {**s, "v": V, "why": why, **({"vid": vid} if vid else {}),
                             **{f: old[f] for f in ("file", "off") if f in old}}
            found += bool(vid)
            if n % 20 == 19:
                await asyncio.to_thread(atomic_write_json, INDEX, self.index)
            await asyncio.sleep(EVERY)
        self.progress["done"] = self.progress["total"]
        self.progress["stats"]["left"] = sum(1 for k in wanted if (self.index.get(k) or {}).get("v") != V)
        self._note(f"Found the real video for {found} of the {len(order)} songs looked up.")

    # ---- downloading ----------------------------------------------------------------------
    def start_download(self, keys: list[str], budget: int, again: bool = False):
        """`again`: even the ones there already are (in a better picture: the old file stays until the new one's here)."""
        todo = [k for k in keys if (self.index.get(k) or {}).get("vid") and (again or not self.have(self.index[k]))]
        if not todo:
            raise ValueError("Nothing to download")
        self._begin(self._download, todo, int(budget))

    async def _download(self, todo: list[str], budget: int):
        from . import youtube
        used = got = refused = 0
        self.progress["total"] = len(todo)
        for n, k in enumerate(todo):
            if self.stop:
                break
            if used >= budget:
                self._note("Stopped at the space limit you chose.")
                break
            if shutil.disk_usage(DATA_DIR).free < KEEP_FREE:
                self._note("Stopped: less than 10 GB of disk space is left.")
                break
            s = self.index[k]
            dest = file_for(s, s["vid"]["id"])
            tall = self.app.xmas_music.height() if s.get("xmas") else HEIGHT    # (MTV's are as they aired)
            self.progress.update(done=n, step=f"Downloading {s['artist']} – {s['title']}")
            try:
                path, info = await asyncio.to_thread(youtube.download, s["vid"]["url"], str(OWN / "_new"),
                                                      f"{safe(s['artist'], 40)} [{s['vid']['id']}]",
                                                      self.app.ffmpeg.ffmpeg, None, lambda: self.stop, tall)
                refused = 0
            except Exception as e:
                if self.stop:
                    break
                self._note(f"Couldn't download {s['artist']} – {s['title']}: {str(e)[:200]}")
                refused += bool(re.search(r"\b403\b|forbidden", str(e), re.I))
                if refused >= 3:
                    self._note("YouTube refused three in a row, so the rest were left for next time.")
                    break
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, dest)
            s["director"] = director_in((info or {}).get("description") or "")
            (dest.parent / (dest.name + ".mv.json")).write_text(json.dumps(
                {f: s.get(f) for f in ("artist", "title", "album", "label", "year", "director")} | {"source": s["vid"]["url"]}),
                encoding="utf-8")
            if s.get("xmas"):
                self.app.xmas_music.fresh(s)
            was, s["file"], s["h"] = s.get("file"), str(dest.relative_to(OWN)).replace(os.sep, "/"), int((info or {}).get("height") or tall)
            s["most"] = int((info or {}).get("_most") or 0)       # (the most YouTube has of it, up to what was asked for)
            if was and was != s["file"]:
                (OWN / was).unlink(missing_ok=True)
                (OWN / (was + ".mv.json")).unlink(missing_ok=True)
            used += dest.stat().st_size
            got += 1
            if s.get("xmas"):       # with your own copy of the song for its sound, if it's the same recording
                self.progress["step"] = f"Lining up {s['artist']} – {s['title']} with your copy"
                await self.app.xmas_music.after(s)
            await asyncio.to_thread(atomic_write_json, INDEX, self.index)
        shutil.rmtree(OWN / "_new", ignore_errors=True)
        self.progress["done"] = self.progress["total"]
        self._note(f"Downloaded {got} music videos ({used / 1e9:.1f} GB).")
        for k in todo:  # what it played by the fire until now
            if self.have(self.index[k]) and self.index[k].get("xmas"):
                from .xmasmusic import fireside_file
                f = fireside_file(self.index[k])
                f.unlink(missing_ok=True)
                f.with_name(f.name + ".mv.json").unlink(missing_ok=True)
        if got:
            self._register()
            while self.app.scanner.progress.get("running"):
                await asyncio.sleep(2)
            self.app.scanner.start(manual=True)

    def _register(self):
        lst = self.app.cfg.data["sources"]["music_videos"]
        if not any(s.get("type") == "folder" and s.get("path") == str(OWN) for s in lst):
            lst.append({"type": "folder", "path": str(OWN)})
            self.app.cfg.save()
