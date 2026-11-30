"""Background jobs wait for whoever's watching, in Plex or in Rerun. Run: python tests/test_quiet.py"""
import asyncio
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from app import quiet  # noqa: E402
from app.listen import Listener  # noqa: E402
from app.picture import PictureCheck  # noqa: E402
from app.quiet import Quiet, plex_busy  # noqa: E402

PLAYING = {"Metadata": [{"type": "movie", "Player": {"state": "playing"}}]}
PAUSED = {"Metadata": [{"type": "movie", "Player": {"state": "paused"}}]}


class Plex:
    def __init__(self):
        self.sessions, self.jobs, self.asked, self.mode = {}, {}, 0, "ok"

    async def get(self, path):
        self.asked += 1
        if self.mode == "down":
            raise OSError("connection refused")
        if self.mode == "hangs":
            await asyncio.sleep(3600)
        return self.sessions if "status" in path else self.jobs


def make():
    plex = Plex()
    app = types.SimpleNamespace(plex=lambda: plex, streams=types.SimpleNamespace(by_token={}))
    app.quiet = Quiet(app)
    return app, plex


def check_plex_busy():
    assert not plex_busy({}, {}) and plex_busy(PLAYING, {}) and not plex_busy(PAUSED, {})
    assert plex_busy({"Metadata": [{"Player": {"state": "buffering"}}]}, {}) and plex_busy({"Metadata": [{}]}, {})
    job = {"videoDecision": "transcode", "speed": 1.4}
    assert plex_busy({}, {"TranscodeSession": [job]}), "a sync or a conversion, with nobody at the screen"
    assert plex_busy({}, {"TranscodeSession": [{"videoDecision": "transcode"}]}), "one that's only just started"
    for idle in ({"throttled": True}, {"complete": True}, {"speed": 0.0}):
        assert not plex_busy(PAUSED, {"TranscodeSession": [{**job, **idle}]}), idle
    print("what counts as busy: OK")


async def check_waiting():
    quiet.ASK_EVERY, quiet.SETTLE, quiet.NO_ANSWER = 0.03, 0.25, 0.5
    app, plex = make()
    q = app.quiet
    assert not await q.busy()
    plex.sessions = PLAYING
    await asyncio.sleep(0.04)
    assert await q.busy() and "Plex" in q.why
    plex.sessions = {}  # between two episodes isn't quiet
    await asyncio.sleep(0.04)
    assert await q.busy() and "minute" in q.why
    await asyncio.sleep(0.3)
    assert not await q.busy()
    app.streams.by_token["t"] = types.SimpleNamespace(done=False)
    n = plex.asked
    assert await q.busy() and plex.asked == n, "a Rerun channel is on: no need to ask Plex"
    app.streams.by_token.clear()
    await asyncio.sleep(0.3)
    plex.asked = 0  # many jobs waiting ask once between them
    await asyncio.gather(*(q.busy() for _ in range(20)))
    assert plex.asked == 2, plex.asked
    print("waiting: OK")


async def check_plex_not_answering():
    app, plex = make()
    plex.mode = "down"
    q = app.quiet
    q._answered = time.monotonic()
    assert await q.busy(), "not answering may mean overloaded"
    await asyncio.sleep(0.9)
    assert not await q.busy(), "switched off: jobs aren't stuck for ever"
    app, plex = make()
    real = asyncio.wait_for

    async def quick(aw, t):
        return await real(aw, 0.05)
    plex.mode = "hangs"
    asyncio.wait_for = quick
    try:
        assert await app.quiet.busy()
    finally:
        asyncio.wait_for = real
    app.plex = lambda: None
    app.quiet = Quiet(app)
    assert not await app.quiet.busy(), "no Plex connected"
    print("Plex not answering: OK")


async def check_jobs():
    """The jobs themselves: nothing is heard or measured while something's playing, and Stop still works."""
    quiet.SETTLE = 0.1
    app, plex = make()
    clips = [{"id": f"c{i}", "file": f"/m/{i}", "dur": 30, "title": f"Ad {i}", "tags": []} for i in range(6)]
    app.catalog = types.SimpleNamespace(all_filler=lambda: clips, shows={})
    app.local_path = lambda f: f
    app.ffmpeg = types.SimpleNamespace(ffmpeg="ffmpeg")
    import app.picture as pic
    during, done = [], []

    def work(what):
        (during if plex.sessions else done).append(what)
        return [(16, 235)]
    pic.measure = lambda *_a: work("picture")
    L = Listener(app)
    L._load = lambda: work("model")
    L._hear = lambda f: (work("listen"), "hello")[1]
    P = PictureCheck(app)
    real_wait = app.quiet.wait

    async def fast(*a, **k):
        k["every"] = 0.02
        await real_wait(*a, **k)
    app.quiet.wait = fast
    plex.sessions = PLAYING
    jobs = [asyncio.create_task(L._run()), asyncio.create_task(P._run())]
    L.progress["running"] = True
    await asyncio.sleep(0.4)
    assert not during and not done, f"worked while a movie was playing: {during}"
    assert L.progress["paused"] and "Plex" in L.progress["step"], L.progress
    plex.sessions = {}
    await real(asyncio.gather(*jobs), 10)
    assert done.count("listen") == 6 and done.count("picture") == 6 and not during, (done, during)
    plex.sessions = PLAYING
    await asyncio.sleep(quiet.ASK_EVERY * 2)  # (so Plex is asked again, not remembered as quiet)
    L2 = Listener(app)
    L2.heard, L2._load, L2._hear = {}, L._load, L._hear
    task = asyncio.create_task(L2._run())
    await asyncio.sleep(0.1)
    L2.stop = True
    await real(task, 5)
    assert not during, "Stop while waiting started it instead"
    plex.sessions = {}  # partway through, someone presses play; then Stop is pressed
    await asyncio.sleep(quiet.SETTLE * 2)
    done.clear()
    L3 = Listener(app)
    L3._load = L._load

    def hear(f):
        work("listen")
        if done.count("listen") == 2:
            plex.sessions = PLAYING
            time.sleep(quiet.ASK_EVERY * 2)
        return "hello"
    L3.heard, L3._hear = {}, hear
    task = asyncio.create_task(L3._run())
    await asyncio.sleep(0.5)
    assert done.count("listen") == 2 and not during and L3.progress["paused"], (done, during, L3.progress)
    L3.stop = True
    await real(task, 5)
    assert done.count("listen") == 2 and not during, "Stop while waiting heard another one first"
    print("the jobs wait: OK")


def check_priority():
    import threading
    pool = quiet.worker()
    name = pool.submit(lambda: threading.current_thread().name).result()
    assert name.startswith("quiet")
    if hasattr(os, "setpriority"):
        got = pool.submit(lambda: os.getpriority(os.PRIO_PROCESS, threading.get_native_id())).result()
        assert got == quiet.NICE and os.getpriority(os.PRIO_PROCESS, threading.get_native_id()) < quiet.NICE, \
            "low priority leaked to (or missed) the wrong threads"
        print("priority: OK (checked on this system)")
    else:
        assert quiet.nice(["x"]) == ["x"]
        print("priority: not checked (needs Linux)")
    pool.shutdown()


real = asyncio.wait_for


async def main():
    check_plex_busy()
    await check_waiting()
    await check_plex_not_answering()
    await check_jobs()
    check_priority()
    print("ALL QUIET CHECKS PASSED")

asyncio.run(main())
