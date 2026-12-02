"""A Christmas music channel, out of a folder of your music, or a playlist, in Plex.

You choose which. Every song in it is looked up, and its real music video is found the same strict way as MTV's are
(music.py); you see what was found before anything's downloaded. A song that has no video can play anyway: your own copy of
it, from Plex, over a fire, a village in the snow or your photographs of lights (xmasscenes.py). All of it's kept in
"music videos/Christmas/" in Rerun's data folder, which plays on the Christmas music channel and nowhere else.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import music, quiet, xmasscenes, xmaskit
from .store import DATA_DIR, atomic_write_json

log = logging.getLogger("rerun.xmasmusic")

ORIGINALS = music.OWN / ".originals"      # (a folder that starts with a dot isn't read)
FIRESIDE = music.OWN / "Christmas" / "Fireside"
SCENES = DATA_DIR / "christmas scenes"
OWN_SCENES = SCENES / "yours"
BEFORE_AI = "20220101"      # what's posted from here on might not have been made by anybody
TAKE, SKIP = 300, 20        # how much of a long video is taken, and from how far in
QUALITY, QUALITIES = 720, (480, 720, 1080)
START, SAY, BEFORE_END = 5.0, 10.0, 14.0    # what's playing: from 5 s in, for 10 s; and again, from 14 s before the end
CHRISTMASSY = re.compile(r"christmas|xmas|x-mas|holiday|noel|navidad|yule|santa|winter", re.I)


_VIDEO = re.compile(r"https://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})(?:[?&#].*)?")


_FOLDER = re.compile(r"christmas|\bx-?mas\b|\bnoel\b|navidad|yuletide|\bholiday (music|songs|hits)", re.I)


def path_of(t: dict) -> str:
    return next((p["file"] for m in t.get("Media") or [] for p in m.get("Part") or [] if p.get("file")), "")


def folder_of(path: str) -> str:
    """The Christmas folder a song's in: the outermost one named for it ("/music/Christmas Music", for what's anywhere in there)."""
    parts = re.split(r"([/\\])", path)
    for i in range(0, len(parts) - 1, 2):
        if _FOLDER.search(parts[i]):
            return "".join(parts[:i + 1])
    return ""


_LIST = re.compile(r"https://(?:www\.|m\.)?youtube\.com/playlist\?(?:.*&)?list=([A-Za-z0-9_-]{10,64})(?:[&#].*)?")
FILES = {".mp4", ".m4v", ".mkv", ".webm", ".mov", ".avi", ".mpg", ".mpeg", ".ts"}
LONGEST = 1800          # seconds: half an hour is a special, not a song
BIGGEST = 4_000_000_000
_SAYS = re.compile(r"\s*[\(\[][^\)\]]*\b(official|video|audio|lyrics?|visuali[sz]er|remaster(ed)?|hd|4k|hq|mv|clip)\b[^\)\]]*[\)\]]", re.I)


def guess(title: str, who: str = "") -> tuple[str, str]:
    """(who it's by, what it's called), from what a video or a file is named: "Wham! - Last Christmas (Official Video)"."""
    t = re.sub(r"\s+", " ", _SAYS.sub("", title or "")).strip(" -–—|")
    m = re.match(r"(.+?)\s+[-–—]\s+(.+)", t)
    if m:
        a, b = m[1].strip(), m[2].strip()
    else:
        a, b = re.sub(r"(\s+-\s+Topic|VEVO)$", "", who or "").strip(), t
    return (a or "Unknown artist")[:120], (b.split(" | ")[0].strip() or "Untitled")[:160]


def windows(length: float) -> list[tuple[float, float]]:
    """When it says what's playing, in seconds of a song `length` long."""
    out = []
    if length >= START + SAY + 5:
        out.append((START, START + SAY))
    if length >= START + SAY + BEFORE_END + 30:
        out.append((length - BEFORE_END, length - BEFORE_END + SAY))
    return out


def songs_from(tracks: list[dict]) -> dict[str, dict]:
    """The songs on a playlist, once each, in its order: {key: {"artist", "title", "album", "year", "len", "part", "path", "look"}}.
    `look`: worth looking for a video of (a live take or a medley has none)."""
    out: dict[str, dict] = {}
    for t in tracks:
        artist, title = t.get("grandparentTitle") or "", t.get("title") or ""
        if t.get("type") not in (None, "track") or not title:
            continue
        if not artist or music.squash(artist) in ("variousartists", "various", "soundtrack"):
            artist = t.get("originalTitle") or ""
        if not artist:
            continue
        name = music.clean_song(title)
        k = music.key_of(artist, name)
        if not music.words(name) or not music.words(artist) or k in out:
            continue
        part = next((p for m in t.get("Media") or [] for p in m.get("Part") or [] if p.get("key")), {})
        album = t.get("parentTitle") or ""
        old = bool(music._COMPILATION.search(album)) or music.squash(t.get("grandparentTitle") or "") == "variousartists"
        out[k] = {"artist": artist, "title": name, "album": "" if old else album, "label": "", "year": 0 if old else int(t.get("parentYear") or 0),
                  "len": round(int(t.get("duration") or 0) / 1000), "pop": int(t.get("ratingCount") or 0), "plays": int(t.get("viewCount") or 0),
                  "part": part.get("key") or "", "path": part.get("file") or "", "look": music.is_song(title)}
    return out


def fireside_file(s: dict) -> Path:
    tag = hashlib.sha1(music.key_of(s["artist"], s["title"]).encode()).hexdigest()[:6]
    return FIRESIDE / f"{music.safe(s['artist'], 60)} - {music.safe(s['title'])} [{tag}].mp4"


# Made by people, and posted before there was AI video. (Each one's date was read off YouTube, and each was looked at.)
IDEAS: list[dict] = [
    {"id": "v0W2h9aUB6s", "kind": "Pixel art", "what": "Living room: tree, stockings, a teddy bear", "by": "Mike Joseph", "year": 2021},
    {"id": "gr-9Wf77M84", "kind": "Pixel art", "what": "Pokémon by the fire", "by": "Dorkly", "year": 2018},
    {"id": "jPN8BxvPBYU", "kind": "Pixel art", "what": "A fire with a face", "by": "Birds & Kings", "year": 2020},
    {"id": "0wC5Ay9Ps3c", "kind": "Pixel art", "what": "A snowy train station", "by": "Lofi christmas", "year": 2020},
    {"id": "ZQJ12l33yu0", "kind": "Pixel art", "what": "Several pixel Christmas rooms", "by": "OMMO", "year": 2018},
    {"id": "8pSB2Rbv58g", "kind": "Stop motion", "what": "A clay cat asleep by the fire", "by": "Threadwood Animation", "year": 2020},
    {"id": "2Vy4KMO0Zk4", "kind": "Stop motion", "what": "A fire made of pretzels and candy corn", "by": "PES", "year": 2016},
    {"id": "bbS9v19cb1w", "kind": "Stop motion", "what": "A drawn fireplace, paper flames", "by": "Catholic Adventures!!!", "year": 2018},
    {"id": "-FZKMGFN2DQ", "kind": "Stop motion", "what": "A LEGO living room", "by": "LEGO", "year": 2020},
    {"id": "P8sYrpKI53I", "kind": "Drawn", "what": "Pets asleep by the fire, snow outside", "by": "Chill with Taiki", "year": 2020},
    {"id": "_m9R8d4Mzx0", "kind": "Drawn", "what": "A snowy town on a canal", "by": "The Jazz Hop Café", "year": 2020},
    {"id": "i_cV8B2pjqk", "kind": "Drawn", "what": "A winter valley at dusk", "by": "Chillhop Music", "year": 2020},
    {"id": "gY7WatH4tig", "kind": "Drawn", "what": "Stone fireplace, sleeping pet", "by": "Jim Elston", "year": 2021},
    {"id": "1dE26FcXj-U", "kind": "Drawn", "what": "A hand-drawn log fire", "by": "Ten-Four Animation", "year": 2015},
    {"id": "U6qrLdtFWU4", "kind": "Drawn", "what": "A fire and a tree in a green room", "by": "False Fruit Studios", "year": 2014},
    {"id": "8nHUDGt-3LU", "kind": "Drawn", "what": "Grandma knitting by the fire", "by": "HakJak Games", "year": 2021},
    {"id": "r9dCMqEYufE", "kind": "Drawn", "what": "Reading at the window, snow falling", "by": "SageNine Music", "year": 2021},
    {"id": "sy8GU_19V4E", "kind": "Drawn", "what": "House of Hades fireplace", "by": "Supergiant Games", "year": 2020},
    {"id": "LZMZu3OnK_c", "kind": "Cartoon", "what": "PBS Kids yule log", "by": "PBS KIDS", "year": 2018},
    {"id": "D9N9L4hFYFE", "kind": "Cartoon", "what": "Unikitty by the fire (Cartoon Network)", "by": "Cartoon Network", "year": 2017},
    {"id": "fHT8K5Qvfbs", "kind": "Cartoon", "what": "Cartoon Network's snowflakes", "by": "Cartoon Network", "year": 2018},
    {"id": "gTfPgNqf5Ys", "kind": "Games", "what": "Minecraft's holiday fireplace", "by": "Minecraft", "year": 2016},
    {"id": "y5wv7UAtTA4", "kind": "Retro", "what": "A fire on an 80s Macintosh", "by": "Fireplace For Your Home & Ambient Scenery", "year": 2017},
    {"id": "_tV5LEBDs7w", "kind": "Drawn", "what": "Lofi Girl's cozy winter room", "by": "Lofi Girl", "year": 2021},
    {"id": "xES3W19nONc", "kind": "Drawn", "what": "Studying by the Christmas tree", "by": "HELLO LOFI", "year": 2020},
    {"id": "zdWBdRNLAwE", "kind": "Drawn", "what": "Window seat, tree and fire", "by": "Christian Lofi Girl", "year": 2021},
    {"id": "VRSfFmZan24", "kind": "Drawn", "what": "A Christmas market at night", "by": "Music Addiction", "year": 2018},
    {"id": "yTR6lw6bIxc", "kind": "Drawn", "what": "Painted fireplace with stockings", "by": "Taylor Cox", "year": 2018},
    {"id": "q5Zj7fnCvxE", "kind": "Drawn", "what": "A bright cartoon fire", "by": "Glajdus", "year": 2020},
    {"id": "3Xfm2wmNZdw", "kind": "Drawn", "what": "A soft pink fire", "by": "Bird Witch", "year": 2019},
    {"id": "YdOHyk3aM_E", "kind": "Drawn", "what": "A painted cottage in the snow", "by": "The Magic of Life", "year": 2021},
    {"id": "Vqefb2pCCrs", "kind": "Pixel art", "what": "A pixel Christmas tree", "by": "GIFs Milkshake", "year": 2021},
    {"id": "Y7YurrKLuf8", "kind": "Pixel art", "what": "An NES fireplace", "by": "TheThorns “TheThorns”", "year": 2016},
    {"id": "KJKIMYWtatI", "kind": "Stop motion", "what": "A LEGO house in the snow", "by": "LEGO", "year": 2020},
    {"id": "ajrOSy4wAMQ", "kind": "Cartoon", "what": "Pixar's fireplace", "by": "Pixar", "year": 2018},
    {"id": "7-f9JKqFyr8", "kind": "Cozy rooms", "what": "A living room in Whoville", "by": "Relax Portal", "year": 2021},
    {"id": "kJhmK6kXqr4", "kind": "Cozy rooms", "what": "A Christmas coffee shop", "by": "Cozy Corner", "year": 2020},
    {"id": "42omQ18vgnk", "kind": "Cozy rooms", "what": "A cabin under the stars", "by": "Rainbow", "year": 2020},
    {"id": "3TTOMTqrBX4", "kind": "Hogwarts & hobbits", "what": "Christmas in the Great Hall", "by": "ASMR rooms", "year": 2016},
    {"id": "4x4SdRNU0dg", "kind": "Hogwarts & hobbits", "what": "A Hogwarts room with a tree", "by": "ASMR rooms", "year": 2018},
    {"id": "IY-57AvSQd4", "kind": "Hogwarts & hobbits", "what": "Gryffindor common room", "by": "Ambient Worlds", "year": 2021},
    {"id": "m8V-KpzvBxA", "kind": "Hogwarts & hobbits", "what": "Christmas at Grimmauld Place", "by": "ASMR rooms", "year": 2019},
    {"id": "OPja3GTyCGA", "kind": "Hogwarts & hobbits", "what": "A hobbit hole at Christmas", "by": "DREAM ALLIANCE", "year": 2021},
    {"id": "tj0HXZ0PFwk", "kind": "Games", "what": "Club Penguin at Christmas", "by": "Blitzen", "year": 2020},
    {"id": "RLAeqeX1FAo", "kind": "Games", "what": "Building a snowman", "by": "Yumiru beats ♥ slow", "year": 2021},
    {"id": "UKBXxbzOWUc", "kind": "Retro", "what": "An 8-bit fire on an old TV", "by": "Fireplace For Your Home & Ambient Scenery", "year": 2017},
    {"id": "K-8Zxy0KJEI", "kind": "Real", "what": "Snow globes", "by": "Relax with TV Backgrounds", "year": 2021},
    {"id": "9XMGMjcTWrY", "kind": "Real", "what": "A Polar Express model village", "by": "Titans Arc", "year": 2020},
    {"id": "wNOFn2aXF1A", "kind": "Real", "what": "A Department 56 village and train", "by": "Dan Kuzma", "year": 2017},
]


class XmasMusic:
    """Shares MusicFinder's index, progress and turn-taking: they both use YouTube, so only one works at a time."""
    def __init__(self, app):
        self.app = app
        self._folders: tuple | None = None

    @property
    def m(self) -> music.MusicFinder:
        return self.app.music

    def conf(self) -> dict:
        return self.app.cfg.data.setdefault("xmas_music", {})

    def height(self) -> int:
        """How many lines its videos are downloaded at."""
        h = self.conf().get("quality")
        return h if h in QUALITIES else QUALITY

    def set_height(self, h: int):
        if h not in QUALITIES:
            raise ValueError("Choose 480p, 720p or 1080p")
        self.conf()["quality"] = h
        self.app.cfg.save()

    def lower(self, r: dict) -> bool:
        """It's here, from YouTube, at less than you'd like now. (The first ones were all 480.)"""
        return bool(r.get("vid")) and not r.get("up") and self.m.have(r) and int(r.get("h") or 480) < min(self.height(), int(r.get("most") or 0) or 9999)

    def mine(self) -> dict[str, dict]:
        return {k: r for k, r in self.m.index.items() if r.get("xmas")}

    async def playlists(self) -> list[dict]:
        plex = self.app.plex()
        got = await plex.playlists() if plex else []
        return sorted(got, key=lambda p: (not CHRISTMASSY.search(p["title"]), p["title"].lower()))

    async def tracks(self):
        """Every song in your music libraries, as Plex has it."""
        plex = self.app.plex()
        for sec in await plex.sections() if plex else []:
            if sec["type"] == "artist":
                async for t in plex.items(sec["id"], 10):
                    yield t

    async def folders(self, again: bool = False) -> list[dict]:
        """The Christmas folders in your music, the fullest first: [{"id", "title", "path", "count"}]. Remembered for a while:
        Plex has to list every song to find them."""
        if again or not self._folders or time.monotonic() - self._folders[0] > 900:
            n: dict[str, int] = {}
            async for t in self.tracks():
                f = folder_of(path_of(t))
                if f:
                    n[f] = n.get(f, 0) + 1
            out = [{"id": "folder:" + f, "title": re.split(r"[/\\]", f)[-1], "path": f, "count": c} for f, c in n.items()]
            self._folders = (time.monotonic(), sorted(out, key=lambda x: (-x["count"], x["path"].lower())))
        return self._folders[1]

    def fireside(self, rec: dict) -> bool:
        return fireside_file(rec).is_file()

    def summary(self) -> dict:
        rows = []
        for k, r in self.mine().items():
            v = r.get("vid") or {}
            rows.append({"key": k, "artist": r["artist"], "title": r["title"], "year": r.get("year") or 0, "n": r.get("n", 0), "have": self.m.have(r),
                         "fireside": self.fireside(r), "can": bool(r.get("part") or r.get("path")), "own": bool(r.get("own")), "up": bool(r.get("up")), "lower": self.lower(r), "sync": r.get("sync") if self.m.have(r) else None, "off": bool(r.get("off")), "why": r.get("why", ""),
                         "video": {f: v.get(f) for f in ("id", "url", "title", "uploader", "duration", "views")} if v else None})
        rows.sort(key=lambda x: x["n"])
        size = 0
        for r in self.mine().values():
            for f in (music.OWN / r["file"] if r.get("file") else None, fireside_file(r)):
                try:
                    size += f.stat().st_size if f else 0
                except OSError:
                    pass
        try:
            free = shutil.disk_usage(DATA_DIR).free
        except OSError:
            free = 0
        return {"songs": rows, "quality": self.height(), "playlist": self.conf().get("playlist"), "bytes": size, "free": free, "progress": self.m.progress}

    # ---- looking -----------------------------------------------------------------------------
    def start(self, pid: str, title: str = ""):
        if not self.app.plex():
            raise ValueError("Connect Plex first")
        if str(pid).startswith("folder:"):
            if not any(f["id"] == pid for f in (self._folders or (0, []))[1]):
                raise ValueError("Choose a folder")
        elif not re.fullmatch(r"\d{1,12}", str(pid)):
            raise ValueError("Choose a folder or a playlist")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._look, str(pid), title)

    async def _look(self, pid: str, title: str):
        m = self.m
        if pid.startswith("folder:"):
            m.progress["step"] = "Reading the folder from Plex"
            tracks = [t async for t in self.tracks() if "folder:" + folder_of(path_of(t)) == pid]
        else:
            m.progress["step"] = "Reading the playlist from Plex"
            tracks = [t async for t in self.app.plex().playlist_items(pid)]
        songs = songs_from(tracks)
        if not songs:
            raise ValueError("Plex says there are no songs in it")
        self.conf()["playlist"] = {"id": pid, "title": title, "count": len(songs)}
        self.app.cfg.save()
        for k in [k for k, r in m.index.items() if r.get("xmas") and k not in songs and not r.get("own")]:  # taken off the playlist
            m.index[k].pop("xmas")
        moved = False
        for n, (k, s) in enumerate(songs.items()):
            old = m.index.get(k) or {}
            keep = {f: old[f] for f in ("v", "why", "vid", "file", "off", "director", "up", "h", "most", "orig", "sync", "not") if f in old}
            if old.get("year") and not s["year"]:  # the music library knew what album it's from
                s.update(year=old["year"], album=old.get("album") or s["album"])
            m.index[k] = {**s, **keep, "label": old.get("label") or "", "xmas": True, "n": n}
            moved |= self._move(m.index[k])
        todo = [k for k in songs if m.index[k].get("v") != music.V or self._unheard(m.index[k])]
        m.progress["total"] = len(todo)
        found = failed = gone = 0
        line: list[str] = []
        for n, k in enumerate(todo):
            if m.stop:
                break
            s = m.index[k]
            m.progress.update(done=n, step=f"Looking for {s['artist']} – {s['title']} ({found} found so far)")
            if not s["look"]:
                s.update(v=music.V, why="a live or special version")
                continue
            try:
                if self._unheard(s) and m.have(s):     # one from before it was listened to: is it your recording?
                    m.progress["step"] = f"Listening to {s['artist']} – {s['title']}"
                    f = music.OWN / s["file"]
                    s["h"] = await self._tall(f) or s.get("h") or 480
                    ok, got = await self._hear(self.sound(s), str(self.original(s) or f))
                    if ok is not False:
                        s["vid"]["heard"] = round(got.get("share", 0), 2) if ok else 0
                        line += [k] if ok and not s.get("sync") else []
                        s["v"] = music.V
                        continue
                    s["not"] = [*(s.get("not") or []), s["vid"]["id"]]
                    self._drop(s)
                    s.pop("vid")
                    gone += 1
                vid, why = await self._find(s)
                failed = 0
            except Exception as e:
                failed += 1
                m._note(f"Couldn't look up {s['artist']} – {s['title']}: {str(e)[:120]}")
                if failed >= 3:
                    m._note("YouTube didn't answer three times in a row, so the rest were left for next time.")
                    break
                continue
            s.update(v=music.V, why=why)
            if vid:
                s["vid"] = vid
                found += 1
            if n % 20 == 19:
                await asyncio.to_thread(atomic_write_json, music.INDEX, m.index)
            await asyncio.sleep(music.EVERY)
        m.progress["done"] = m.progress["total"]
        has = sum(1 for k in songs if m.index[k].get("vid"))
        await asyncio.to_thread(atomic_write_json, music.INDEX, m.index)
        if gone:
            m._note(f"{gone} of the videos weren't your recording (live, or another version), so they're gone, and another was looked for." if gone > 1
                    else "One video wasn't your recording (live, or another version), so it's gone, and another was looked for.")
        m._note(f"{has} of the {len(songs)} songs have a real video.")
        if line and not m.stop:        # your copy for the sound, in the ones you have
            await self._sync(line, None, None, True)
        elif moved:
            self.app.scanner.start(manual=True)

    def _move(self, r: dict) -> bool:
        """A video MTV already had, now the Christmas channel's."""
        if not self.m.have(r) or r["file"].startswith("Christmas/"):
            return False
        was = music.OWN / r["file"]
        to = music.OWN / "Christmas" / was.name
        try:
            to.parent.mkdir(parents=True, exist_ok=True)
            os.replace(was, to)
            if os.path.isfile(f"{was}.mv.json"):
                os.replace(f"{was}.mv.json", f"{to}.mv.json")
        except OSError as e:
            log.info("Couldn't move %s (%s)", was.name, e)
            return False
        r["file"] = f"Christmas/{to.name}"
        return True

    # ---- videos you add yourself -------------------------------------------------------------
    def _song(self, artist: str, title: str) -> str:
        """The song there is by that name, or a new one of your own. Its key."""
        k = music.key_of(artist, title)
        r = self.m.index.get(k)
        if not r or not r.get("xmas"):
            n = max((x.get("n", 0) for x in self.mine().values()), default=-1) + 1
            self.m.index[k] = {**(r or {"album": "", "label": "", "year": 0, "len": 0, "pop": 0, "plays": 0, "part": "", "path": "", "look": False}),
                               "artist": artist, "title": title, "xmas": True, "own": True, "n": n, "v": music.V, "why": ""}
        return k

    def start_videos(self, links: list[str], key: str = ""):
        """Videos you've found yourself: for one song, or for new ones (each link a song; a YouTube playlist, all of it)."""
        links = [x.strip() for x in links if x and x.strip()]
        if key and key not in self.mine():
            raise ValueError("That song isn't on the list any more")
        if not links or not all(_VIDEO.fullmatch(x) or (not key and _LIST.fullmatch(x)) for x in links):
            raise ValueError("Paste a link to a YouTube video" if key else "Paste links to YouTube videos or playlists, one on each line")
        if key and len(links) > 1:
            raise ValueError("Just one link for a song")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._videos, list(dict.fromkeys(links))[:100], key)

    async def _videos(self, links: list[str], key: str):
        from . import youtube
        m = self.m
        m.progress["step"] = "Looking at your links"
        found: list[dict] = []
        for x in links:
            try:
                if _LIST.fullmatch(x):
                    found += [r for r in await asyncio.to_thread(youtube.expand, x, 200) if r.get("id")]
                else:
                    vid = _VIDEO.fullmatch(x)[1]
                    r = await asyncio.to_thread(youtube.posted, f"https://www.youtube.com/watch?v={vid}")
                    found.append({**r, "id": vid})
            except Exception as e:
                m._note(f"Couldn't open {x}: {str(e)[:140]}")
        todo, gone = [], 0
        for r in found[:300]:
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", r["id"]) or float(r.get("duration") or 0) > LONGEST:
                gone += 1
                continue
            k = key or self._song(*guess(r.get("title") or "", r.get("uploader") or ""))
            s = m.index[k]
            if self.m.have(s) and (s.get("vid") or {}).get("id") == r["id"]:
                continue
            self._drop(s)
            s.update(v=music.V, why="", vid={"id": r["id"], "url": f"https://www.youtube.com/watch?v={r['id']}", "title": r.get("title") or "", "uploader": r.get("uploader") or "",
                                             "duration": r.get("duration") or 0, "views": int(r.get("views") or 0), "yours": True})
            if k not in todo:
                todo.append(k)
        if gone:
            m._note(f"{gone} left out: longer than half an hour, or not there any more.")
        await asyncio.to_thread(atomic_write_json, music.INDEX, m.index)
        if todo:
            await m._download(todo, 50_000_000_000)
        elif not m.progress["log"]:
            m._note("Nothing new in those links.")

    def _drop(self, r: dict):
        """A song's video, off the disk."""
        if r.get("file"):
            f = music.OWN / r["file"]
            f.unlink(missing_ok=True)
            Path(f"{f}.mv.json").unlink(missing_ok=True)
        self.fresh(r)
        for x in ("file", "up", "h"):
            r.pop(x, None)

    async def add_file(self, name: str, part: Path, key: str = "") -> str:
        """A video file of your own, already here as `part`: for a song on the list, or a new one named after the file."""
        from .folders import Prober, parse_music_video
        ext = os.path.splitext(name or "")[1].lower()
        if ext not in FILES:
            raise ValueError("That isn't a video file Rerun can play. Use an MP4, MKV, WebM, MOV or AVI.")
        if key and key not in self.mine():
            raise ValueError("That song isn't on the list any more")
        p = Prober(self.app.ffmpeg.ffprobe)
        got = await p.probe(str(part))
        p.cache.pop(str(part), None)
        if not got or not got.get("v") or not got.get("a"):
            raise ValueError("That file has no picture, or no sound")
        if not 5 <= got["dur"] <= LONGEST:
            raise ValueError("That's longer than half an hour" if got["dur"] > LONGEST else "That's too short to be a song")
        if not key:
            stem = os.path.splitext(os.path.basename(name))[0]
            a = parse_music_video(stem, [])
            key = self._song(*((a["artist"], a["title"]) if a["artist"] else guess(stem)))
        r = self.m.index[key]
        tag = hashlib.sha1(f"{key}{time.time_ns()}".encode()).hexdigest()[:6]
        f = music.OWN / "Christmas" / f"{music.safe(r['artist'], 60)} - {music.safe(r['title'])} [yours-{tag}]{ext}"
        f.parent.mkdir(parents=True, exist_ok=True)
        self._drop(r)
        os.replace(part, f)
        r.update(file=f"Christmas/{f.name}", up=True, v=music.V, why="")
        self._credits(r)
        x = fireside_file(r)
        x.unlink(missing_ok=True)
        x.with_name(x.name + ".mv.json").unlink(missing_ok=True)
        await asyncio.to_thread(atomic_write_json, music.INDEX, self.m.index)
        self._soon()
        return key

    def _credits(self, r: dict):
        if r.get("file"):
            Path(f"{music.OWN / r['file']}.mv.json").write_text(json.dumps({x: r.get(x) for x in ("artist", "title", "album", "label", "year", "director")}), encoding="utf-8")

    def rename(self, key: str, artist: str, title: str):
        r = self.mine().get(key)
        artist, title = " ".join((artist or "").split())[:120], " ".join((title or "").split())[:160]
        if not r:
            raise ValueError("That song isn't on the list any more")
        if not artist or not title:
            raise ValueError("It needs an artist and a name")
        r.update(artist=artist, title=title)
        self._credits(r)
        atomic_write_json(music.INDEX, self.m.index)
        self._soon()

    def remove(self, key: str):
        """A song's video, taken off. One you added goes altogether."""
        r = self.mine().get(key)
        if not r:
            raise ValueError("That song isn't on the list any more")
        self._drop(r)
        if r.get("own"):
            del self.m.index[key]
        else:
            r.pop("vid", None)
            r.update(v=music.V, why="you took its video off")
        atomic_write_json(music.INDEX, self.m.index)
        self._soon()

    # ---- lining a video up with your own copy of the song -----------------------------------------
    def original(self, r: dict) -> Path | None:
        """A song's video as it came, before it was cut or given your sound."""
        f = ORIGINALS / r["orig"] if r.get("orig") else music.OWN / r["file"] if r.get("file") else None
        return f if f and f.is_file() else None

    def fresh(self, r: dict):
        """There's a new video (or none): what was kept of the old one goes."""
        if r.get("orig"):
            (ORIGINALS / r["orig"]).unlink(missing_ok=True)
        r.pop("orig", None)
        r.pop("sync", None)

    def start_sync(self, keys: list[str], at: float | None = None, to: float | None = None, sound: bool = True):
        """Cut a song's video to where the song is, with your own copy of it for its sound. Where that is, is found by listening,
        unless you say: `at` (and `to`), in seconds of the video as it came. `sound` False: just the cut."""
        todo = [k for k in keys if (r := self.mine().get(k)) and self.original(r) and (not sound or self.sound(r))]
        if not todo:
            raise ValueError("That needs a video, and your own copy of the song in Plex" if sound else "It has no video yet")
        if at is not None and (len(todo) > 1 or not 0 <= at < 7200 or (to is not None and not at + 5 <= to <= 7200)):
            raise ValueError("The end has to be at least 5 seconds after the start")
        self.m._begin(self._sync, todo, at, to, sound)

    async def _listen(self, song: str, video: str) -> dict:
        cmd = quiet.nice([sys.executable, "-m", "app.xmasalign"])
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(Path(__file__).resolve().parent.parent), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            out, _e = await asyncio.wait_for(proc.communicate(json.dumps({"ffmpeg": self.app.ffmpeg.ffmpeg, "ffprobe": self.app.ffmpeg.ffprobe, "song": song, "video": video}).encode()), 900)
            return json.loads(out.decode() or "{}") or {"why": "it couldn't be listened to"}
        except (ValueError, asyncio.TimeoutError):
            return {"why": "it couldn't be listened to"}
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    def _unheard(self, r: dict) -> bool:
        """It has a video Rerun found that nobody's yet heard is your recording."""
        v = r.get("vid") or {}
        return bool(v) and not v.get("yours") and not v.get("heard") and (r.get("sync") or {}).get("by") != "ear" and bool(r.get("part") or r.get("path"))

    async def _hear(self, song: str | None, video: str) -> tuple[bool | None, dict]:
        """(True: the video is your recording, False: it isn't, None: it couldn't be told), and where in it the song is."""
        if not song:
            return None, {}
        got = await self._listen(song, video)
        if got.get("differ") or (not got.get("why") and got.get("share", 0) < 0.5):
            return False, got
        if got.get("why"):
            log.info("Couldn't listen to %s: %s", video, re.sub(r"X-Plex-Token=[^ &]+", "", got["why"]))
            return None, got
        return True, got

    async def _tall(self, f: Path) -> int:
        try:
            proc = await asyncio.create_subprocess_exec(self.app.ffmpeg.ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height", "-of", "csv=p=0", str(f),
                                                        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            out, _e = await asyncio.wait_for(proc.communicate(), 60)
            return int(out.decode().split()[0])
        except (OSError, ValueError, IndexError, asyncio.TimeoutError):
            return 0

    async def _find(self, s: dict) -> tuple[dict | None, str]:
        """The song's real video, and of those, one that's your recording: not a live one or another version. A few are
        listened to (just their sound is downloaded for that); if none is yours, it plays by the fire instead."""
        from . import youtube
        m, song = self.m, self.sound(s)
        if not song:
            return await m.search(s)

        def look(r):
            return youtube.details(r["url"])
        tried, why, heard, keep = set(s.get("not") or []), "", 0, None
        for q in (f"{s['artist']} {s['title']} official music video", f"{s['artist']} - {s['title']} video vevo"):
            if heard >= 3 or m.stop:
                break
            if why or heard:
                await asyncio.sleep(music.EVERY)
            good, why2 = await asyncio.to_thread(music.ranked, s, await asyncio.to_thread(youtube.search, q, 8), look)
            why = why or why2
            for r, w in good:
                if r["id"] in tried or heard >= 3 or m.stop:
                    continue
                tried.add(r["id"])
                heard += 1
                m.progress["step"] = f"Listening to a video of {s['artist']} – {s['title']}"
                f = None
                try:
                    f, _i = await asyncio.to_thread(youtube.download, r["url"], str(music.OWN / "_new"), f"listen [{r['id']}]", self.app.ffmpeg.ffmpeg, None, lambda: m.stop, 144, None, True, True)
                    ok, got = await self._hear(song, f)
                except Exception as e:
                    ok, got = None, {}
                    log.info("Couldn't listen to %s: %s", r["url"], str(e)[:160])
                finally:
                    if f:
                        Path(f).unlink(missing_ok=True)
                if ok:
                    return {**r, "heard": round(got["share"], 2)}, w
                if ok is False:
                    s["not"] = [*(s.get("not") or []), r["id"]]
                    why = "its videos are a different recording than yours (live, or another version)"
                elif not keep:
                    keep = ({**r, "heard": 0}, w)       # (couldn't be told: the best one, as before)
        return keep or (None, why or "nothing by that name")

    async def after(self, r: dict):
        """Just downloaded: if it's your recording, cut to the song, with your copy for its sound."""
        name = f"{r['artist']} – {r['title']}"
        try:
            ok, got = await self._hear(self.sound(r), str(music.OWN / r["file"]))
            if ok:
                await self._apply(r, got, True, None)
                if r.get("vid"):
                    r["vid"]["heard"] = r["vid"].get("heard") or round(got["share"], 2)
            elif ok is False and (r.get("vid") or {}).get("yours"):
                self.m._note(f"{name}: that video is a different recording than your copy, so it keeps its own sound.")
            elif ok is False:
                self.m._note(f"{name}: the video is a different recording than your copy, so it plays by the fire instead.")
                r["not"] = [*(r.get("not") or []), r["vid"]["id"]]
                self._drop(r)
                r.pop("vid", None)
                r["why"] = "its videos are a different recording than yours (live, or another version)"
        except Exception as e:
            self.m._note(f"Couldn't line up {name}: {re.sub(r'X-Plex-Token=[^ &]+', '', str(e))[:160]}")

    async def _apply(self, r: dict, got: dict, sound: bool, length: float | None, by: str = "ear"):
        await self._cut(r, self.original(r), self.sound(r) if sound else None, got["at"], got["rate"], length)
        r["sync"] = {"at": round(got["at"], 2), "rate": round(got["rate"], 4), "share": round(got["share"], 2), "sound": sound, "by": by}

    async def _sync(self, todo: list[str], at: float | None, to: float | None, sound: bool):
        m, good = self.m, 0
        m.progress["total"] = len(todo)
        for n, k in enumerate(todo):
            if m.stop:
                break
            r = m.index[k]
            name = f"{r['artist']} – {r['title']}"
            try:
                src, song = self.original(r), self.sound(r)
                if at is None:
                    m.progress.update(done=n, step=f"Listening to {name}")
                    got = await self._listen(song, str(src))
                    if got.get("why"):
                        m._note(f"{name}: {got['why']}, so it was left as it is.")
                        continue
                    if len(todo) > 1 and got["share"] < 0.7:
                        m._note(f"{name}: only part of your song is in it, so it was left as it is.")
                        continue
                else:
                    got = {"at": at, "rate": 1.0, "share": 1.0, "like": 0.0}
                m.progress.update(done=n, step=f"Cutting {name}" if not sound else f"Lining up {name}")
                await self._apply(r, got, sound, (to - at) if at is not None and to is not None else None, "you" if at is not None else "ear")
                good += 1
                if at is None and got["share"] < 0.7:
                    m._note(f"{name}: only {round(100 * got['share'])}% of your song matched, so part of it may not line up. Watch it.")
                await asyncio.to_thread(atomic_write_json, music.INDEX, m.index)
            except Exception as e:
                m._note(f"Couldn't line up {name}: {re.sub(r'X-Plex-Token=[^ &]+', '', str(e))[:160]}")
        m.progress["done"] = len(todo)
        if len(todo) > 1 or good:
            m._note(f"{good} of {len(todo)} lined up." if len(todo) > 1 else "It's lined up." if sound else "It's cut.")
        if good:
            self._soon()

    async def _cut(self, r: dict, src: Path, song: str | None, at: float, rate: float, length: float | None):
        """The video from `at`, made to run at the song's own speed, for as long as the song is; with the song for its sound."""
        ff = self.app.ffmpeg.ffmpeg
        before = max(0.0, -at) / rate       # (the song starts before the video does: its first frame waits)
        if length is None:
            from .xmasalign import seconds
            length = await asyncio.to_thread(seconds, self.app.ffmpeg.ffprobe, song if song else str(src))
            if not song:
                length -= max(0.0, at)
        work = music.OWN / "_up" / f"{hashlib.sha1(f'{src}{time.time_ns()}'.encode()).hexdigest()[:10]}.mp4"
        work.parent.mkdir(parents=True, exist_ok=True)
        fade = min(0.5, length / 8)
        v = (f"[0:v:0]setpts=(PTS-STARTPTS)/{rate:.6f},fps=30000/1001,tpad=start_mode=clone:start_duration={before:.3f}:stop_mode=clone:stop_duration={length:.3f},"
             f"trim=0:{length:.3f},fade=t=in:st=0:d={fade:.2f},fade=t=out:st={length - fade:.3f}:d={fade:.2f},format=yuv420p[v]")
        a = f"[{1 if song else 0}:a:0]aresample=48000,apad,atrim=0:{length:.3f}" + ("" if song else f",afade=t=in:st=0:d=0.15,afade=t=out:st={length - fade:.3f}:d={fade:.2f}") + "[a]"
        cmd = quiet.nice([ff, "-nostdin", "-v", "error", "-y", "-ss", f"{max(0.0, at):.3f}", "-i", "file:" + str(src), *(["-i", song if song.startswith("http") else "file:" + song] if song else []),
                          "-filter_complex", f"{v};{a}", "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-threads", "2", "-c:a", "aac", "-b:a", "256k", "-ac", "2",
                          "-t", f"{length:.3f}", "-movflags", "+faststart", str(work)])
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            try:
                _o, err = await asyncio.wait_for(proc.communicate(), 3600)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode != 0:
                raise RuntimeError(err.decode(errors="replace").strip()[-200:])
            old = music.OWN / r["file"]
            if not r.get("orig"):       # kept, so it can be put back or done again
                ORIGINALS.mkdir(parents=True, exist_ok=True)
                os.replace(old, ORIGINALS / old.name)
                r["orig"] = old.name
            else:
                old.unlink(missing_ok=True)
            Path(f"{old}.mv.json").unlink(missing_ok=True)
            new = old.with_suffix(".mp4")
            os.replace(work, new)
            r["file"] = f"Christmas/{new.name}"
            self._credits(r)
        finally:
            work.unlink(missing_ok=True)

    def unsync(self, key: str):
        """Put a song's video back how it came."""
        r = self.mine().get(key)
        src = r and r.get("orig") and self.original(r)
        if not src:
            raise ValueError("It's already how it came")
        old = music.OWN / r["file"]
        old.unlink(missing_ok=True)
        Path(f"{old}.mv.json").unlink(missing_ok=True)
        to = music.OWN / "Christmas" / src.name
        os.replace(src, to)
        r["file"] = f"Christmas/{to.name}"
        r.pop("orig", None)
        r.pop("sync", None)
        self._credits(r)
        atomic_write_json(music.INDEX, self.m.index)
        self._soon()

    def _soon(self):
        """Read the folder again, once for however many files are being added."""
        if getattr(self, "_rescan", None) and not self._rescan.done():
            self._rescan.cancel()

        async def go():
            await asyncio.sleep(4)
            while self.app.scanner.progress.get("running") or self.m.progress["running"]:
                await asyncio.sleep(2)
            self.m._register()
            self.app.scanner.start(manual=True)
        try:
            self._rescan = asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    # ---- by the fire -------------------------------------------------------------------------
    def start_fireside(self, keys: list[str]):
        todo = [k for k in keys if (r := self.mine().get(k)) and (r.get("part") or r.get("path")) and not self.m.have(r) and not self.fireside(r)]
        if not todo:
            raise ValueError("Nothing to make")
        self.m._begin(self._fireside, todo)

    def scenes(self) -> list[dict]:
        """The loops there are to go behind songs: the fire, the village, and one for each photograph of lights you've added."""
        off = set(self.conf().get("off") or [])
        mine = [x for x in self.backgrounds() if x["id"] not in off]
        out = [{"name": n, "photo": ""} for n in ("hearth", "village") if n not in off]
        if "lights" not in off:
            out += [{"name": "lights", "photo": str(p)} for p in xmaskit.photos()[:4]] or [{"name": "lights", "photo": ""}]
        if not out and not mine:  # (something has to be behind them)
            out = [{"name": "hearth", "photo": ""}]
        for s in out:
            mark = f"{s['name']}:{s['photo']}:{int(os.path.getmtime(s['photo'])) if s['photo'] else 0}:{xmasscenes.V}"
            s["file"] = str(SCENES / f"{s['name']}-{hashlib.sha1(mark.encode()).hexdigest()[:8]}.mp4")
        return [{"name": x["id"], "photo": "", "file": x["file"]} for x in mine] + out

    # ---- what's behind the songs: real artists' videos you've added -------------------------------
    def backgrounds(self) -> list[dict]:
        """The ones you've added: [{"id", "title", "by", "year", "file"}]."""
        out = []
        for b in self.conf().get("backgrounds") or []:
            f = OWN_SCENES / f"{b.get('id')}.mp4"
            if f.is_file():
                out.append({**b, "file": str(f)})
        return out

    async def thumb(self, name: str) -> str | None:
        """A small picture of a background: YouTube's own for a video, a frame of it for one Rerun draws. Kept."""
        yt = name in {x["id"] for x in IDEAS} | {b["id"] for b in self.backgrounds()}
        if not yt and name not in xmasscenes.SCENES:
            return None
        pic = next(iter(xmaskit.photos()), None) if name == "lights" else None
        f = SCENES / "thumbs" / (f"{name}.jpg" if yt else f"{name}-{xmasscenes.V}-{hashlib.sha1(str(pic).encode()).hexdigest()[:6]}.jpg")
        if f.is_file():
            return str(f)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f".{f.name}.{os.getpid()}")
        try:
            if yt:
                import httpx
                async with httpx.AsyncClient(timeout=12) as c:
                    for which in ("mq2", "mqdefault"):     # a frame from the middle of it, rather than its cover
                        r = await c.get(f"https://i.ytimg.com/vi/{name}/{which}.jpg")
                        if r.status_code == 200:
                            break
                if r.status_code != 200 or not r.content.startswith(b"\xff\xd8"):
                    return None
                tmp.write_bytes(r.content)
            else:
                cmd = quiet.nice([sys.executable, "-m", "app.xmasscenes", "still"])
                proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(Path(__file__).resolve().parent.parent), stdin=asyncio.subprocess.PIPE,
                                                            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                await asyncio.wait_for(proc.communicate(json.dumps({"name": name, "photo": str(pic or ""), "file": str(tmp)}).encode()), 60)
                if proc.returncode != 0:
                    return None
            os.replace(tmp, f)
            return str(f)
        except Exception as e:
            log.info("No picture of %s (%s)", name, e.__class__.__name__)
            return None
        finally:
            tmp.unlink(missing_ok=True)

    def start_backgrounds(self, urls: list[str], newer: bool = False):
        if len(urls) == 1:
            return self.start_background(urls[0], newer)
        have = {b["id"] for b in self.backgrounds()}
        ids = [m[1] for u in dict.fromkeys(urls) if (m := _VIDEO.fullmatch(u.strip())) and m[1] not in have]
        if not ids:
            raise ValueError("You've already got those")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._several, ids, newer)

    async def _several(self, ids: list[str], newer: bool):
        got = 0
        for n, vid in enumerate(ids):
            if self.m.stop:
                break
            try:
                await self._background(vid, newer, (n, len(ids)))
                got += 1
            except Exception as e:      # one that can't be had doesn't cost you the others
                if not self.m.stop:
                    self.m._note(f"Couldn't get {next((x['what'] for x in IDEAS if x['id'] == vid), vid)}: {str(e)[:140]}")
        self.m.progress.update(done=len(ids), total=len(ids))
        self.m._note(f"Got {got} of {len(ids)} backgrounds.")

    def start_background(self, url: str, newer: bool = False):
        m = _VIDEO.fullmatch((url or "").strip())
        if not m:
            raise ValueError("Paste a link to one YouTube video")
        if any(b["id"] == m[1] for b in self.backgrounds()):
            raise ValueError("You've already got that one")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._background, m[1], newer)

    async def _background(self, vid: str, newer: bool, of: tuple[int, int] | None = None):
        from . import youtube
        m, url = self.m, f"https://www.youtube.com/watch?v={vid}"
        def at(n: int, step: str):
            m.progress.update(total=of[1] if of else 3, done=of[0] if of else n, step=step)
        at(0, "Seeing when it was posted")
        info = await asyncio.to_thread(youtube.posted, url)
        if not info["date"]:
            raise ValueError("YouTube didn't say when that was posted")
        if info["date"] >= BEFORE_AI and not newer:
            raise ValueError(f"“{info['title'][:60]}” was posted in {info['date'][:4]}, so it might be AI. Rerun only takes ones from before 2022 unless you say so.")
        long_ = info["duration"] > SKIP * 2 + TAKE
        at(1, f"Downloading {info['title'][:60]}")
        new = SCENES / "_new"
        try:
            path, _i = await asyncio.to_thread(youtube.download, url, str(new), vid, self.app.ffmpeg.ffmpeg, None, lambda: m.stop, 720,
                                               (SKIP, SKIP + TAKE) if long_ else None, False)
            at(2, f"Getting {info['title'][:60]} ready")
            OWN_SCENES.mkdir(parents=True, exist_ok=True)
            tmp = OWN_SCENES / f".{vid}.part.mp4"
            cmd = quiet.nice([self.app.ffmpeg.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", "file:" + str(path), "-t", str(TAKE), "-an", "-sn", "-map", "0:v:0",
                              "-vf", "scale=1280:720:force_original_aspect_ratio=decrease:flags=lanczos,pad=1280:720:-1:-1,setsar=1,fps=30,format=yuv420p",
                              "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-maxrate", "3M", "-bufsize", "6M", "-g", "60", "-threads", "2",
                              "-color_range", "tv", "-movflags", "+faststart", str(tmp)])
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            try:
                _o, err = await asyncio.wait_for(proc.communicate(), 1800)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode != 0:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(err.decode(errors="replace").strip()[-200:])
            os.replace(tmp, OWN_SCENES / f"{vid}.mp4")
        finally:
            shutil.rmtree(new, ignore_errors=True)
        c = self.conf()
        c["backgrounds"] = [b for b in c.get("backgrounds") or [] if b.get("id") != vid] + [
            {"id": vid, "title": info["title"][:120], "by": info["uploader"][:60], "year": int(info["date"][:4])}]
        self.app.cfg.save()
        at(3, "")
        m._note(f"Added {info['title'][:60]}, by {info['uploader'][:40]} ({info['date'][:4]}).")

    def remove_background(self, vid: str):
        c = self.conf()
        if not any(b.get("id") == vid for b in c.get("backgrounds") or []):
            raise LookupError("No such video")
        c["backgrounds"] = [b for b in c["backgrounds"] if b.get("id") != vid]
        self.app.cfg.save()
        (OWN_SCENES / f"{vid}.mp4").unlink(missing_ok=True)

    def set_scene(self, name: str, on: bool):
        off = set(self.conf().get("off") or [])
        (off.discard if on else off.add)(name)
        self.conf()["off"] = sorted(off)
        self.app.cfg.save()

    def behind(self) -> dict:
        """Everything that can go behind the songs, for the page."""
        off = set(self.conf().get("off") or [])
        have = {b["id"] for b in self.backgrounds()}
        return {"built_in": [{"key": k, "label": n, "on": k not in off} for k, n in
                             (("hearth", "Paper hearth"), ("village", "Paper village"), ("lights", "Your photos of lights"))],
                "yours": [{k: b.get(k) for k in ("id", "title", "by", "year")} | {"on": b["id"] not in off} for b in self.backgrounds()],
                "ideas": [{**x, "have": x["id"] in have} for x in IDEAS]}

    async def scene(self, s: dict) -> str:
        if not os.path.isfile(s["file"]):
            cmd = quiet.nice([sys.executable, "-m", "app.xmasscenes", self.app.ffmpeg.ffmpeg])
            proc = await asyncio.create_subprocess_exec(*cmd, cwd=str(Path(__file__).resolve().parent.parent), stdin=asyncio.subprocess.PIPE,
                                                        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
                                                        env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            try:
                _o, err = await asyncio.wait_for(proc.communicate(json.dumps(s).encode()), 900)
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            if proc.returncode != 0:
                raise RuntimeError(err.decode(errors="replace").strip()[-200:])
        return s["file"]

    def sound(self, r: dict) -> str | None:
        """A song's own file, or a link to it in Plex."""
        local = self.app.local_path(r.get("path") or "")
        plex = self.app.plex()
        return local or (plex.part_url(r["part"]) if plex and r.get("part") else None)

    async def _fireside(self, todo: list[str]):
        m, made = self.m, 0
        m.progress["total"] = len(todo)
        scenes = self.scenes()
        for n, k in enumerate(todo):
            if m.stop:
                break
            if shutil.disk_usage(DATA_DIR).free < music.KEEP_FREE:
                m._note("Stopped: less than 10 GB of disk space is left.")
                break
            r = m.index[k]
            sc = scenes[n % len(scenes)]
            m.progress.update(done=n, step=f"Making {r['artist']} – {r['title']}" if os.path.isfile(sc["file"])
                              else "Drawing the fire, the village and the lights (once only)")
            try:
                await self.make(r, await self.scene(sc))
                made += 1
            except Exception as e:
                m._note(f"Couldn't make {r['artist']} – {r['title']}: {re.sub(r'X-Plex-Token=[^ &]+', '', str(e))[:160]}")
        m.progress["done"] = m.progress["total"]
        m._note(f"{made} songs will play by the fire.")
        if made:
            m._register()
            while self.app.scanner.progress.get("running"):
                await asyncio.sleep(2)
            self.app.scanner.start(manual=True)

    async def make(self, r: dict, scene: str) -> Path:
        """A song over a scene: the scene's picture as it is, over and over, for as long as the song is."""
        src = self.sound(r)
        if not src:
            raise RuntimeError("Plex doesn't say where its file is")
        f = fireside_file(r)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(".part.mp4")
        cmd = quiet.nice([self.app.ffmpeg.ffmpeg, "-nostdin", "-v", "error", "-y", "-stream_loop", "-1", "-i", scene,
                          "-i", src if src.startswith("http") else "file:" + src, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                          "-b:a", "192k", "-ac", "2", "-ar", "48000", "-shortest", "-fflags", "+shortest", "-max_interleave_delta", "100M",
                          *(["-t", str(r["len"] + 1)] if r.get("len") else ["-t", "900"]), "-movflags", "+faststart", str(tmp)])
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
        try:
            _o, err = await asyncio.wait_for(proc.communicate(), 600)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        if proc.returncode != 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(err.decode(errors="replace").strip()[-200:])
        os.replace(tmp, f)
        Path(f"{f}.mv.json").write_text(json.dumps({x: r.get(x) for x in ("artist", "title", "album", "year")}), encoding="utf-8")
        return f
