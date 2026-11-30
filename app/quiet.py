"""Background jobs wait until nobody's watching anything, in Plex or in Rerun.

Listening to commercials and checking their pictures can take hours of processor time, on a computer that
is usually the Plex server too. They used to pause only while a Rerun channel was on, so they ran right
through someone's movie. Now they ask here first, before every commercial: it's quiet when no channel is
on and Plex has nothing playing or transcoding, and has been for a minute (the gap between two episodes
isn't quiet). Plex is asked only while a job has something to do, at most every ASK_EVERY seconds.

What does run is low priority as well (see lower and NICE), for whoever presses play in the middle of one.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor

log = logging.getLogger("rerun.quiet")

ASK_EVERY = 10.0     # seconds between asking Plex
SETTLE = 60.0        # how long it has to have been quiet
NO_ANSWER = 600.0    # Plex not answering counts as busy for this long (it may be overloaded), then as off
NICE = 15            # 19 is the lowest priority there is


def lower():
    """Make the thread that calls this (and any it starts) low priority. Linux only: there, priority
    belongs to a thread."""
    try:
        os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), NICE)
    except (AttributeError, OSError):
        pass


def worker() -> ThreadPoolExecutor:
    """One low-priority thread of its own, so the threads everything else shares keep their priority."""
    return ThreadPoolExecutor(1, thread_name_prefix="quiet", initializer=lower)


def nice(cmd: list[str]) -> list[str]:
    """A command, run at low priority where that's possible."""
    return ["nice", "-n", str(NICE), *cmd] if shutil.which("nice") and os.name != "nt" else cmd


def plex_busy(sessions: dict, transcodes: dict) -> bool:
    """Whether Plex is doing something for someone: playing (not just paused), or transcoding and not
    merely waiting with its buffer full."""
    for m in sessions.get("Metadata") or []:
        if ((m.get("Player") or {}).get("state") or "playing") != "paused":
            return True
    for t in transcodes.get("TranscodeSession") or []:
        speed = t.get("speed")  # not there yet just after it starts; 0 when it's stalled or done
        if not t.get("throttled") and not t.get("complete") and (speed is None or float(speed) > 0):
            return True
    return False


class Quiet:
    def __init__(self, app):
        self.app = app
        self.why = ""             # what's being waited for, in words; "" when it's quiet
        self._plex_was = False
        self._asked = -1e9
        self._answered = time.monotonic()
        self._busy_at = -1e9
        self._asking: asyncio.Lock | None = None

    def rerun_on(self) -> bool:
        streams = getattr(self.app, "streams", None)
        return bool(streams and any(not getattr(s, "done", False) for s in list(streams.by_token.values())))

    async def _ask_plex(self) -> bool:
        plex = self.app.plex()
        if plex is None:
            return False
        if self._asking is None:
            self._asking = asyncio.Lock()
        async with self._asking:  # two jobs waiting ask once between them
            now = time.monotonic()
            if now - self._asked < ASK_EVERY:
                return self._plex_was
            self._asked = now
            try:
                got = await asyncio.wait_for(asyncio.gather(plex.get("/status/sessions"), plex.get("/transcode/sessions")), 8)
                self._answered = time.monotonic()
                self._plex_was = plex_busy(*got)
            except Exception as e:
                self._plex_was = time.monotonic() - self._answered < NO_ANSWER
                log.debug("Plex didn't say whether it's busy (%s)", e.__class__.__name__)
            return self._plex_was

    async def busy(self) -> bool:
        now = time.monotonic()
        if self.rerun_on():
            self.why = "Waiting until nobody's watching"
        elif await self._ask_plex():
            self.why = "Waiting until Plex isn't busy"
        elif now - self._busy_at < SETTLE:
            self.why = "Waiting a minute, in case someone's still watching"
            return True
        else:
            self.why = ""
            return False
        self._busy_at = now
        return True

    async def wait(self, stop=lambda: False, waiting=lambda why: None, every: float = 5.0):
        """Come back once it's quiet (or `stop()` says so). `waiting(why)` is told each time it isn't."""
        while not stop() and await self.busy():
            waiting(self.why)
            await asyncio.sleep(every)
