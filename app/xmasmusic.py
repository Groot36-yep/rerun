"""A Christmas music channel, out of a playlist of yours in Plex.

You choose the playlist. Every song in it is looked up, and its real music video is found the same strict way as MTV's are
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
from pathlib import Path

from . import music, quiet, xmasscenes, xmaskit
from .store import DATA_DIR, atomic_write_json

log = logging.getLogger("rerun.xmasmusic")

FIRESIDE = music.OWN / "Christmas" / "Fireside"
SCENES = DATA_DIR / "christmas scenes"
OWN_SCENES = SCENES / "yours"
BEFORE_AI = "20220101"      # what's posted from here on might not have been made by anybody
TAKE, SKIP = 300, 20        # how much of a long video is taken, and from how far in
START, SAY, BEFORE_END = 5.0, 10.0, 14.0    # what's playing: from 5 s in, for 10 s; and again, from 14 s before the end
CHRISTMASSY = re.compile(r"christmas|xmas|x-mas|holiday|noel|navidad|yule|santa|winter", re.I)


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
]


class XmasMusic:
    """Shares MusicFinder's index, progress and turn-taking: they both use YouTube, so only one works at a time."""
    def __init__(self, app):
        self.app = app

    @property
    def m(self) -> music.MusicFinder:
        return self.app.music

    def conf(self) -> dict:
        return self.app.cfg.data.setdefault("xmas_music", {})

    def mine(self) -> dict[str, dict]:
        return {k: r for k, r in self.m.index.items() if r.get("xmas")}

    async def playlists(self) -> list[dict]:
        plex = self.app.plex()
        got = await plex.playlists() if plex else []
        return sorted(got, key=lambda p: (not CHRISTMASSY.search(p["title"]), p["title"].lower()))

    def fireside(self, rec: dict) -> bool:
        return fireside_file(rec).is_file()

    def summary(self) -> dict:
        rows = []
        for k, r in self.mine().items():
            v = r.get("vid") or {}
            rows.append({"key": k, "artist": r["artist"], "title": r["title"], "year": r.get("year") or 0, "n": r.get("n", 0), "have": self.m.have(r),
                         "fireside": self.fireside(r), "can": bool(r.get("part") or r.get("path")), "off": bool(r.get("off")), "why": r.get("why", ""),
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
        return {"songs": rows, "playlist": self.conf().get("playlist"), "bytes": size, "free": free, "progress": self.m.progress}

    # ---- looking -----------------------------------------------------------------------------
    def start(self, pid: str, title: str = ""):
        if not self.app.plex():
            raise ValueError("Connect Plex first")
        if not re.fullmatch(r"\d{1,12}", str(pid)):
            raise ValueError("Choose a playlist")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._look, str(pid), title)

    async def _look(self, pid: str, title: str):
        m = self.m
        m.progress["step"] = "Reading the playlist from Plex"
        tracks = [t async for t in self.app.plex().playlist_items(pid)]
        songs = songs_from(tracks)
        if not songs:
            raise ValueError("Plex says that playlist has no songs in it")
        self.conf()["playlist"] = {"id": pid, "title": title, "count": len(songs)}
        self.app.cfg.save()
        for k in [k for k, r in m.index.items() if r.get("xmas") and k not in songs]:  # taken off the playlist
            m.index[k].pop("xmas")
        moved = False
        for n, (k, s) in enumerate(songs.items()):
            old = m.index.get(k) or {}
            keep = {f: old[f] for f in ("v", "why", "vid", "file", "off", "director") if f in old}
            if old.get("year") and not s["year"]:  # the music library knew what album it's from
                s.update(year=old["year"], album=old.get("album") or s["album"])
            m.index[k] = {**s, **keep, "label": old.get("label") or "", "xmas": True, "n": n}
            moved |= self._move(m.index[k])
        todo = [k for k in songs if m.index[k].get("v") != music.V]
        m.progress["total"] = len(todo)
        found = failed = 0
        for n, k in enumerate(todo):
            if m.stop:
                break
            s = m.index[k]
            m.progress.update(done=n, step=f"Looking for {s['artist']} – {s['title']} ({found} found so far)")
            if not s["look"]:
                s.update(v=music.V, why="a live or special version")
                continue
            try:
                vid, why = await m.search(s)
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
        m._note(f"{has} of the {len(songs)} songs have a real video.")
        if moved:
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

    def start_background(self, url: str, newer: bool = False):
        m = re.fullmatch(r"https://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})(?:[?&#].*)?", (url or "").strip())
        if not m:
            raise ValueError("Paste a link to one YouTube video")
        if any(b["id"] == m[1] for b in self.backgrounds()):
            raise ValueError("You've already got that one")
        from . import youtube
        if not youtube.available():
            raise ValueError("The YouTube downloader isn't installed. Run “rerun update” on the server.")
        self.m._begin(self._background, m[1], newer)

    async def _background(self, vid: str, newer: bool):
        from . import youtube
        m, url = self.m, f"https://www.youtube.com/watch?v={vid}"
        m.progress.update(total=3, step="Seeing when it was posted")
        info = await asyncio.to_thread(youtube.posted, url)
        if not info["date"]:
            raise ValueError("YouTube didn't say when that was posted")
        if info["date"] >= BEFORE_AI and not newer:
            raise ValueError(f"“{info['title'][:60]}” was posted in {info['date'][:4]}, so it might be AI. Rerun only takes ones from before 2022 unless you say so.")
        long_ = info["duration"] > SKIP * 2 + TAKE
        m.progress.update(done=1, step=f"Downloading {info['title'][:60]}")
        new = SCENES / "_new"
        try:
            path, _i = await asyncio.to_thread(youtube.download, url, str(new), vid, self.app.ffmpeg.ffmpeg, None, lambda: m.stop, 720,
                                               (SKIP, SKIP + TAKE) if long_ else None)
            m.progress.update(done=2, step="Getting it ready")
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
        m.progress["done"] = 3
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
