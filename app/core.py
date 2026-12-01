"""The running app: settings, catalog, schedules and streams, wired together."""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
import time
from collections import deque
from pathlib import Path

from . import images, seasons
from .catalog import Catalog, Scanner
from . import channels as channels_mod
from .channels import sync_auto
from .archive import OWN as OWN_COMMERCIALS, Finder
from .diagnostics import Diagnostics
from .ffmpeg import FFmpeg
from .folders import Prober
from .plex import PlexClient
from .scheduler import Schedules
from .security import LoginLimiter, Sessions, parse_networks
from .store import DATA_DIR, atomic_write_json, load_config, load_secrets, read_json
from .streaming import StreamManager

log = logging.getLogger("rerun")


class LogBuffer(logging.Handler):
    """Keeps the last few hundred log lines for the Status page."""

    def __init__(self, size=400):
        super().__init__(logging.INFO)
        self.lines: deque = deque(maxlen=size)

    def emit(self, record):
        try:
            self.lines.append({"t": record.created, "level": record.levelname.lower(), "msg": record.getMessage()})
        except Exception:
            pass


class Chapters:
    """Chapter marks used to place commercial breaks; looked up once per episode and cached."""

    def __init__(self, app: "App"):
        self.app = app
        self.path = DATA_DIR / "chapters.json"
        self.cache: dict = read_json(self.path, {})
        self.dirty = False
        self._prober: Prober | None = None

    async def get(self, m: dict) -> list[float]:
        if m.get("chapters") is not None:
            return m["chapters"]
        if m["id"] in self.cache:
            return self.cache[m["id"]]
        chs: list[float] = []
        try:
            local = self.app.local_path(m.get("file") or "")
            if local:
                if self._prober is None:
                    self._prober = Prober(self.app.ffmpeg.ffprobe)
                chs = await asyncio.wait_for(self._prober.chapters(local), 20)
            elif m.get("part") and m["id"].startswith("p"):
                plex = self.app.plex()
                if plex:
                    chs = await asyncio.wait_for(plex.chapters(m["id"][1:]), 20)
        except Exception:
            chs = []
        self.cache[m["id"]] = chs
        self.dirty = True
        return chs

    def save(self):
        if self.dirty:
            atomic_write_json(self.path, self.cache)
            self.dirty = False
            if self._prober:
                self._prober.save()


class App:
    def __init__(self, port: int):
        self.port = port
        self.started = time.time()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.cfg = load_config()
        self.secrets = load_secrets()
        self.sessions = Sessions()
        self.limiter = LoginLimiter()
        self.logs = LogBuffer()
        self.diag = Diagnostics()
        self.finder = Finder(self)
        from .music import MusicFinder
        from .xmasmusic import XmasMusic
        self.music = MusicFinder(self)
        self.xmas_music = XmasMusic(self)
        from .characters import Grabber
        self.characters = Grabber(self)
        from .plexload import PlexLoad
        self.plexload = PlexLoad(self)
        from .quiet import Quiet
        self.quiet = Quiet(self)
        from .listen import Listener
        self.listener = Listener(self)
        from .xmasears import Ears
        self.ears = Ears(self)
        from .picture import PictureCheck
        self.picture = PictureCheck(self)
        channels_mod.hidden_filler = set(self.cfg.data.get("hidden_filler") or [])
        says = self.cfg.data.get("xmas_says") or {}
        seasons.xmas_says = {"yes": set(says.get("yes") or []), "no": set(says.get("no") or [])}
        if not self.cfg.data.get("breaks_between_shows"):  # once: shows and movies play straight through
            for ch in self.cfg.data.get("channels") or []:
                (ch.setdefault("commercials", {}))["break_style"] = "end"
            self.cfg.data["breaks_between_shows"] = True
            self.cfg.save()
        if not self.cfg.data.get("xmas_ads"):  # once: the Christmas Channel has commercials (its own can be turned off again)
            for ch in self.cfg.data.get("channels") or []:
                if ch.get("season") == "christmas" and not ch.get("plan") and ch.get("auto_key") != channels_mod.XMAS_MUSIC:
                    (ch.setdefault("commercials", {}))["enabled"] = True
            self.cfg.data["xmas_ads"] = True
            self.cfg.save()
        # "rerun report" on this computer shows the diagnostic report using this key.
        self.report_key = secrets.token_urlsafe(24)
        key_file = DATA_DIR / "report.key"
        key_file.write_text(self.report_key)
        try:
            key_file.chmod(0o600)
        except OSError:
            pass
        logging.getLogger().addHandler(self.logs)
        self.ffmpeg = FFmpeg()
        self.catalog = Catalog.load()
        self.refresh_show_pieces()
        self.scanner = Scanner(self)
        self.chapters = Chapters(self)
        self.schedules = Schedules(self)
        self.streams = StreamManager(self, port)
        roots = os.environ.get("RERUN_MEDIA_ROOTS", "/media" if os.name != "nt" else "")
        self.media_roots = [str(Path(r).resolve()) for r in roots.split(os.pathsep) if r.strip()]
        self._plex: PlexClient | None = None
        self._tasks: list[asyncio.Task] = []

    # ---- lifecycle ----------------------------------------------------------------------
    async def start(self):
        await asyncio.to_thread(self.ffmpeg.detect)
        await self.ffmpeg.self_test(self.cfg.data["stream"])
        self._tasks = [
            asyncio.create_task(self._guard(self.schedules.loop, "scheduler")),
            asyncio.create_task(self._guard(self.streams.reaper, "stream reaper")),
            asyncio.create_task(self._guard(self._daily_rescan, "daily rescan")),
            asyncio.create_task(self._guard(self._ready_logos, "logo maker")),
            asyncio.create_task(self._guard(self.plexload.loop, "Plex load")),
        ]
        self.picture.start()  # the picture levels of commercials not checked yet (only while nobody's watching)

    async def stop(self):
        await self.streams.stop_all()
        for t in self._tasks:
            t.cancel()
        self.chapters.save()
        if self._plex:
            await self._plex.aclose()

    async def _guard(self, fn, name):
        """Run a background job forever; if it crashes, log it and start it again."""
        while True:
            try:
                await fn()
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Background job '%s' crashed; restarting it in 30s", name)
                await asyncio.sleep(30)

    async def _ready_logos(self):
        """Have every channel's logo made before Plex asks, so it never waits on a slow download."""
        await asyncio.sleep(5)
        while True:
            online = self.cfg.data["metadata"].get("online_lookups", True)
            for ch in list(self.cfg.data["channels"]):
                try:
                    await images.channel_logo(ch, self.catalog, self.festive(), online)
                except Exception as e:
                    log.warning("Couldn't make the logo for %s: %s", ch.get("name"), e)
            await asyncio.sleep(600)

    def guide_changed(self):
        """Upcoming shows changed (a channel was edited, or planned again): ask Plex to read the guide
        again, or its guide keeps the old listings and the shows don't match what's on. Batched: one
        request a minute and a half after the last change."""
        if getattr(self, "_guide_task", None) and not self._guide_task.done():
            self._guide_task.cancel()

        async def later():
            await asyncio.sleep(90)
            plex = self.plex()
            if plex:
                try:
                    n = await asyncio.wait_for(plex.reload_guide(), 30)
                    log.info("Asked Plex to reload the guide (%s DVR%s)", n, "" if n == 1 else "s")
                except Exception as e:
                    log.info("Couldn't ask Plex to reload the guide (%s)", e.__class__.__name__)
        self._guide_task = asyncio.ensure_future(later())

    async def _listen_to_new(self):
        """After a library scan: listen to any commercials not heard yet (it waits until nobody's
        watching, see listen.Listener)."""
        from . import listen
        if listen.available() and self.listener.todo():
            try:
                self.listener.start()
            except RuntimeError:
                pass

    async def _new_cutouts(self):
        """Overnight, once the scan is done: character cut-outs for shows that are new to the library."""
        while self.scanner.progress.get("running"):
            await asyncio.sleep(30)
        try:
            self.characters.start(only_new=True)
        except RuntimeError:
            pass

    async def _top_up_bumpers(self):
        """Overnight: network channels with only a few bumpers get some more from YouTube, by themselves."""
        from . import looks, youtube
        while self.scanner.progress.get("running"):
            await asyncio.sleep(30)
        if not youtube.available() or (self.finder.task and not self.finder.task.done()):
            return
        hidden = set(self.cfg.data.get("hidden_filler") or [])
        keys = [n["tag"] for n in looks.networks(self.cfg.data) if looks.channels_using(self.cfg.data, n["tag"])
                and sum(1 for b in looks.bumpers(self.catalog, n["tag"], hidden) if not b["hidden"]) < 5]
        if keys:
            log.info("Getting more bumpers for %s", ", ".join(keys))
            try:
                self.finder.start_bumpers(keys)
            except (RuntimeError, ValueError) as e:
                log.info("Couldn't get bumpers: %s", e)

    async def _daily_rescan(self):
        last_day = None
        while True:
            await asyncio.sleep(300)
            lt = time.localtime()
            if (self.cfg.data.get("setup_complete") and lt.tm_hour == int(self.cfg.data.get("rescan_hour", 4))
                    and last_day != lt.tm_yday):
                last_day = lt.tm_yday
                log.info("Starting the nightly library scan")
                self.scanner.start(manual=False)
                if self.cfg.data.get("auto_bumpers"):
                    asyncio.create_task(self._top_up_bumpers())
                if self.characters.key():
                    asyncio.create_task(self._new_cutouts())

    # ---- helpers ------------------------------------------------------------------------
    def refresh_show_pieces(self):
        """Keep pieces of shows that were cut out of tapes along with the commercials off the air (see
        listen.show_piece), except the ones you put back."""
        from .listen import show_pieces
        keep = set(self.cfg.data.get("keep_filler") or [])
        found = show_pieces(self.catalog.all_filler(), self.listener.heard) - keep
        if found != channels_mod.show_pieces:
            if found - channels_mod.show_pieces:
                log.info("Keeping %s pieces of shows off the air (cut out of tapes along with the commercials)",
                         len(found - channels_mod.show_pieces))
            channels_mod.show_pieces = found

    def set_catalog(self, cat: Catalog):
        self.catalog = cat
        self.refresh_show_pieces()
        if self.cfg.data.get("setup_complete"):
            made = sync_auto(self.cfg.data, cat)
            self.cfg.save()
            for ch in made:
                log.info("Added channel %s %s (found in your library)", ch["number"], ch["name"])
                asyncio.ensure_future(self.schedules.ensure(ch, time.time() + 6 * 3600))
        asyncio.ensure_future(self.schedules.replan_missing())
        asyncio.ensure_future(self.schedules.replan_mtv())
        asyncio.ensure_future(self.schedules.replan_christmas())
        asyncio.ensure_future(self._listen_to_new())
        self.picture.start()  # new commercials from the scan

    def festive(self) -> str:
        """The holiday whose badge goes on channel logos right now, if any."""
        if not self.cfg.data.get("festive_logos", False):
            return ""
        on = seasons.active(self.cfg.data.get("holidays"), time.time())
        return on[0] if on else ""

    def channel_visible(self, ch: dict) -> bool:
        if not ch.get("enabled", True):
            return False
        if ch.get("season") and ch.get("off_season") == "hide":
            return seasons.in_window(self.cfg.data["holidays"].get(ch["season"]) or {}, time.time())
        return True

    def plex(self) -> PlexClient | None:
        url = self.cfg.data["plex"].get("url")
        token = self.secrets.data.get("plex_token")
        if not url or not token:
            return None
        if self._plex is None or self._plex.url != url.rstrip("/") or self._plex.token != token:
            old = self._plex
            self._plex = PlexClient(url, token, self.secrets.data["client_id"])
            if old:
                asyncio.ensure_future(old.aclose())
        return self._plex

    def channel(self, cid: str) -> dict | None:
        return next((c for c in self.cfg.data["channels"] if c["id"] == cid), None)

    def channel_by_number(self, number: int) -> dict | None:
        return next((c for c in self.cfg.data["channels"] if c["number"] == number and c.get("enabled", True)), None)

    def extra_networks(self):
        return parse_networks(self.cfg.data["security"].get("extra_networks"))

    # Folders the folder picker never shows: the system, and Rerun's own settings.
    SYSTEM_DIRS = ("/proc", "/sys", "/dev", "/run", "/boot", "/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32",
                   "/lib64", "/libx32", "/snap", "/var", "/tmp", "/root", "/lost+found", "/opt")

    def browse_ok(self, path: str) -> bool:
        """Folders you can pick from in Rerun's folder picker: anything but the system's own."""
        if not path:
            return False
        real = os.path.realpath(path)
        if self.path_allowed(real):
            return True
        if os.name == "nt":
            return os.path.isdir(real)
        data = os.path.realpath(DATA_DIR)
        if real == data or real.startswith(data + os.sep) or real == "/":
            return False
        return not any(real == d or real.startswith(d + "/") for d in self.SYSTEM_DIRS)

    def places(self) -> list[str]:
        """Where the folder picker starts: your media folders, your home folder, and drives."""
        out = list(self.media_roots)
        for p in (os.path.expanduser("~"), "/mnt", "/media", "/srv", "/home"):
            if os.path.isdir(p) and os.path.realpath(p) not in out:
                out.append(os.path.realpath(p))
        return out

    def path_allowed(self, path: str) -> bool:
        if not path:
            return False
        if not self.media_roots:
            return True
        real = os.path.realpath(path)
        own = os.path.realpath(OWN_COMMERCIALS)
        if real == own or real.startswith(own + os.sep):
            return True  # commercials Rerun downloaded itself
        for lst in self.cfg.data["sources"].values():  # folders you picked in Rerun
            for src in lst:
                p = os.path.realpath(src.get("path") or "") if src.get("type") == "folder" else ""
                if p and (real == p or real.startswith(p.rstrip(os.sep) + os.sep)):
                    return True
        return any(real == r or real.startswith(r.rstrip(os.sep) + os.sep) for r in self.media_roots)

    def map_path(self, path: str) -> str:
        for m in self.cfg.data.get("path_map") or []:
            src, dst = m.get("from", ""), m.get("to", "")
            if src and path.startswith(src):
                return dst + path[len(src):]
        return path

    def local_path(self, path: str) -> str | None:
        if not path:
            return None
        p = self.map_path(path)
        return p if os.path.isfile(p) else None

    def media_input(self, item: dict) -> str | None:
        """A file path if Rerun can see the file directly, otherwise a URL to fetch it from Plex."""
        local = self.local_path(item.get("f") or "")
        if local:
            return local
        # The schedule is planned days ahead, so a file moved or renamed since then (and found again by a
        # library scan) is looked up where it is now, rather than becoming a "We'll be right back" card.
        now = self.catalog.items.get(item.get("m") or "")
        if now and (now.get("file") or "") != (item.get("f") or ""):
            local = self.local_path(now.get("file") or "")
            if local:
                return local
            if now.get("part"):
                plex = self.plex()
                if plex:
                    return plex.part_url(now["part"])
        if item.get("p"):
            plex = self.plex()
            if plex:
                return plex.part_url(item["p"])
        return None
