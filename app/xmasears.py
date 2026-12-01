"""Is the file really the Christmas episode its name says it is?

A title and a description only say what Plex thinks a file is. With the same offline listener the commercials use
(listen.py), short pieces spread through each Christmas title are heard, and words like "merry Christmas", Santa and
reindeer are counted. A Christmas show says them over and over, so one that's never heard saying any is probably the
wrong file (or has nobody talking in it, like a silent cartoon): it's pointed out, and you decide. Nothing is taken
off by ear alone.

Like the commercials, it only runs while nobody is watching, at low priority, and each file is heard once.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

from . import listen, quiet, seasons
from .store import DATA_DIR, atomic_write_json, read_json

log = logging.getLogger("rerun.xmasears")

HEARD = DATA_DIR / "christmas_heard.json"
V = 1
PIECE = 30.0      # seconds of each piece listened to
PIECES = 16       # at most this many, spread through it
ENOUGH = 2        # words heard, and there's no need to hear more
_WORDS = re.compile(r"christmas\w*|\bx-?mas\b|\bsanta\b(?! (?:fe|monica|barbara|ana|cruz|maria|rosa|clara)\b)|"
                    r"\bmerry\b|hanukk?ah|chanukk?ah|kwanzaa|\breindeers?\b|north pole|\bsleighs?\b|mistletoe|"
                    r"jingle bells?|\brudolph\b|\bho,? ho,? ho\b|\bgrinch\w*|\bwhos?ville\b|\bkringle\b|\byuletide\b|"
                    r"\bsnowman\b|\bsnowmen\b|silent night|deck the halls|stockings\b", re.I)


def words_in(text: str) -> list[str]:
    return [m.lower() for m in _WORDS.findall(text or "")]


def places(dur: float) -> list[float]:
    """Where to listen: pieces spread from 4% to 94% of the way through, in an order that covers the whole show
    early (the middle first, then the quarters...), so a few pieces are usually enough."""
    n = min(PIECES, max(1, int(dur * 0.9 / PIECE)))
    at = [dur * (0.04 + 0.9 * (i + 0.5) / n) - PIECE / 2 for i in range(n)]
    order = sorted(range(n), key=lambda i: int(f"{i:0{max(1, (n - 1).bit_length())}b}"[::-1], 2))
    return [max(0.0, at[i]) for i in order]


class Ears:
    def __init__(self, app):
        self.app = app
        self.heard: dict[str, dict] = read_json(HEARD, {})
        self.progress = {"running": False, "done": 0, "total": 0, "step": "", "error": "", "paused": False, "finished": 0}
        self.task: asyncio.Task | None = None
        self.stop = False
        self._listener = None

    @staticmethod
    def _key(x: dict) -> str:
        return f"{V}:{x.get('file') or x.get('part')}:{round(float(x.get('dur') or 0))}"

    def record(self, item: str) -> dict | None:
        x = self.app.catalog.items.get(item) or {}
        rec = self.heard.get(item)
        return rec if rec and rec.get("k") == self._key(x) else None

    def note(self, item: str) -> tuple[str, str]:
        """("heard" | "unheard" | "", in words) for a title."""
        rec = self.record(item)
        if not rec:
            return "", ""
        if len(rec["words"]) >= ENOUGH:
            return "heard", "heard saying “" + "”, “".join(list(dict.fromkeys(rec["words"]))[:3]) + "”"
        if rec["words"]:
            return "unheard", f"only one Christmas word (“{rec['words'][0]}”) in {round(rec['secs'] / 60)} minutes of it"
        return "unheard", f"listened to {round(rec['secs'] / 60)} minutes of it and never heard Christmas mentioned"

    def titles(self) -> list[dict]:
        conf = (self.app.cfg.data.get("holidays") or {}).get("christmas") or {}
        rows = [r for r in seasons.review(self.app.catalog, conf) if r["in"] or not r["said"]]
        return [self.app.catalog.items[r["id"]] for r in rows if r["id"] in self.app.catalog.items]

    def todo(self) -> list[dict]:
        return [x for x in self.titles() if not self.record(x["id"])]

    def start(self) -> bool:
        if self.progress["running"]:
            return False
        if not listen.available():
            raise RuntimeError("The listening part isn't installed. Run 'rerun update' to add it.")
        if self.app.listener.progress["running"]:
            raise RuntimeError("Rerun is listening to commercials. Let it finish (or stop it) first.")
        self.stop = False
        self.progress.update(running=True, done=0, total=0, step="Starting", error="", paused=False)
        self.task = asyncio.create_task(self._run())
        return True

    def _hear(self, x: dict, at: float) -> str:
        piece = {**x, "in": at, "dur": min(PIECE, max(1.0, float(x["dur"]) - at))}
        return self._listener._hear(piece)

    async def _run(self):
        loop, low = asyncio.get_running_loop(), quiet.worker()
        self._listener = listen.Listener(self.app)
        wait = lambda: self.app.quiet.wait(lambda: self.stop, lambda why: self.progress.update(paused=True, step=why))  # noqa: E731
        try:
            todo = self.todo()
            self.progress["total"] = len(todo)
            failed, any_heard, saved = 0, False, time.time()
            for i, x in enumerate(todo):
                words: list[str] = []
                secs = 0.0
                show = self.app.catalog.shows.get(x.get("show"), {}).get("title")
                name = f"{show}: {x.get('title')}" if show else x.get("title") or ""
                try:
                    for at in places(float(x["dur"])):
                        await wait()
                        if self.stop:
                            break
                        self.progress.update(paused=False, done=i, step=name)
                        words += words_in(await loop.run_in_executor(low, self._hear, x, at))
                        secs += PIECE
                        if len(words) >= ENOUGH:
                            break
                except Exception as e:  # one unreadable file doesn't stop the rest, and isn't filed as heard
                    failed += 1
                    log.warning("Couldn't listen to %s (%s: %s)", name, e.__class__.__name__, e)
                    if failed >= 4 and not any_heard:
                        self.progress["error"] = f"Listening isn't working: {e.__class__.__name__}: {e}"[:300]
                        break
                    continue
                if self.stop:  # part of it isn't all of it
                    break
                any_heard = True
                self.heard[x["id"]] = {"k": self._key(x), "words": words[:6], "secs": secs}
                if time.time() - saved > 20:
                    await asyncio.to_thread(atomic_write_json, HEARD, self.heard)
                    saved = time.time()
            else:
                self.progress["done"] = self.progress["total"]
            self.heard = {k: v for k, v in self.heard.items() if k in self.app.catalog.items}
            await asyncio.to_thread(atomic_write_json, HEARD, self.heard)
            log.info("Listened to %s Christmas titles (%s couldn't be heard)", self.progress["done"], failed)
        except Exception as e:
            log.exception("Listening to the Christmas titles failed")
            self.progress["error"] = f"{e.__class__.__name__}: {e}"
        finally:
            self._listener = None  # give the memory back
            low.shutdown(wait=False)
            self.progress.update(running=False, paused=False, step="", finished=time.time())
