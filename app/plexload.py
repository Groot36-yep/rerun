"""Whether Plex is transcoding video right now, known without asking.

While it is, Rerun makes no channel that nobody's watching beyond the one just left: nothing is warmed ahead
(POST /box/warm), and what surfing leaves behind is stopped at once. Plex gets the graphics chip.

Only video being transcoded counts. Direct Play, remuxing (the video copied as it is) and audio-only
transcodes cost next to nothing. (quiet.py asks a different question: whether anyone's watching at all.)

Plex is asked in the background and the answer kept, so tuning and warming never wait on it. Not knowing
counts as transcoding, for a while: Plex not answering may mean it's overloaded.
"""
from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger("rerun.plexload")

FAST, SLOW = 3.0, 15.0   # seconds between asking: with a channel on (or lately warmed), and otherwise
RESUME = 30.0            # how long without a video transcode before warming again, so it doesn't flap
NO_ANSWER = 120.0        # Plex not answering counts as transcoding for this long, then as switched off
WAIT = 5.0               # for an answer


def transcoding_video(answer: dict) -> bool:
    """One of Plex's transcoder jobs is re-encoding video (also while it waits with its buffer full: it'll
    go on). A finished one isn't."""
    return any(t.get("videoDecision") == "transcode" and not t.get("complete")
               for t in answer.get("TranscodeSession") or [])


class PlexLoad:
    def __init__(self, app):
        self.app = app
        self.seen = -1e9                      # when a video transcode was last known (or feared) to be running
        self.answered = time.monotonic()      # when Plex last answered (it's given NO_ANSWER from the start)
        self.known = False                    # its last answer still holds
        self.wanted = -1e9                    # when the answer last mattered (a warm request)

    def active(self) -> bool:
        """Whether to hold back. From what's known: this never asks, so it never waits."""
        now = time.monotonic()
        if self.app.plex() is None:
            return False
        stale = not self.known or now - self.answered > 2 * SLOW + WAIT  # (the asking itself has stopped)
        return now - self.seen < RESUME or (stale and now - self.answered < NO_ANSWER)

    async def ask(self):
        plex = self.app.plex()
        if plex is None:
            return
        try:
            got = await asyncio.wait_for(plex.get("/transcode/sessions"), WAIT)
            busy = transcoding_video(got)
            self.answered, self.known = time.monotonic(), True
            if busy:
                self.seen = self.answered
        except Exception as e:  # including an answer that isn't what it should be
            if self.known:
                log.info("Plex isn't saying whether it's transcoding (%s)", e.__class__.__name__)
            self.known = False
            now = time.monotonic()
            if now - self.answered < NO_ANSWER:
                self.seen = now

    def every(self) -> float:
        streams = getattr(self.app, "streams", None)
        on = bool(streams and streams.by_token)
        return FAST if on or time.monotonic() - self.wanted < 60 else SLOW

    async def loop(self):
        was = None
        while True:
            await self.ask()
            now = self.active()
            if now != was:
                if was is not None or now:
                    log.info("Plex is %s: %s", *(("transcoding video", "holding back channels nobody's watching") if now
                                                 else ("done transcoding", "back to normal")))
                was = now
            if now:
                self.app.streams.trim()
            await asyncio.sleep(self.every())
