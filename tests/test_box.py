"""The TV box's routes and what they know about Plex. Run: python tests/test_box.py"""
import asyncio
import json
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from app import main, plexload, streaming  # noqa: E402
from app.plexload import PlexLoad, transcoding_video  # noqa: E402


def job(**k):
    return {"TranscodeSession": [{"videoDecision": "transcode", "audioDecision": "transcode", "speed": 1.2, **k}]}


def check_what_counts():
    assert transcoding_video(job()) and transcoding_video(job(throttled=True)), "waiting with its buffer full: it'll go on"
    assert transcoding_video({"TranscodeSession": [{"videoDecision": "copy"}, {"videoDecision": "transcode"}]})
    assert not transcoding_video({}) and not transcoding_video({"TranscodeSession": []}), "Direct Play has no job at all"
    assert not transcoding_video(job(videoDecision="copy")), "remuxing, or only the audio: the video is copied"
    assert not transcoding_video({"TranscodeSession": [{"audioDecision": "transcode"}]}), "music"
    assert not transcoding_video(job(complete=True))
    # the owner's own report of 2026-11-27: one real transcode, the live buffer copying, and an audio-only one
    three = [{"videoDecision": "transcode", "speed": 1.4}, {"videoDecision": "copy", "speed": 1.1},
             {"videoDecision": "copy", "audioDecision": "transcode", "speed": 0.0, "throttled": True}]
    assert transcoding_video({"TranscodeSession": three}) and not transcoding_video({"TranscodeSession": three[1:]})
    print("what counts as transcoding: OK")


class Plex:
    def __init__(self):
        self.answer, self.asked, self.mode = {}, [], "ok"

    async def get(self, path):
        self.asked.append(path)
        if self.mode == "down":
            raise OSError("refused")
        if self.mode == "hangs":
            await asyncio.sleep(3600)
        return self.answer if self.mode == "ok" else "nonsense"


class Clock:
    """Time that only moves when it's told to."""
    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        return self.t


async def check_load():
    clock = Clock()
    real, plexload.time = plexload.time, clock
    plex = Plex()
    app = types.SimpleNamespace(plex=lambda: plex, streams=types.SimpleNamespace(by_token={}))
    L = PlexLoad(app)
    assert L.active(), "not known yet counts as transcoding"
    await L.ask()
    assert not L.active()
    plex.answer = job()
    await L.ask()
    assert L.active()
    plex.answer = {}
    clock.t += 1
    await L.ask()
    for dt, want in ((20, True), (8.5, True), (1, False)):  # about 30 seconds without one
        clock.t += dt
        await L.ask()
        assert L.active() is want, (dt, want)
    for mode in ("down", "nonsense", "hangs"):  # it stops answering: busy, for a limited time, then not
        plex.mode, plexload.WAIT = "ok", 0.05
        await L.ask()
        clock.t += 60
        await L.ask()
        assert not L.active()
        plex.mode = mode
        await L.ask()
        assert L.active(), mode
        for _ in range(11):
            clock.t += 10
            await L.ask()
            assert L.active(), mode
        for _ in range(5):
            clock.t += 10
            await L.ask()
        assert not L.active(), f"{mode}: held back for ever"
    plex.mode = "ok"
    await L.ask()
    plex.mode = "down"
    await L.ask()
    plex.mode = "ok"
    clock.t += 3
    await L.ask()
    assert L.active(), "one missed answer and straight back: that's flapping"
    clock.t += 30
    await L.ask()
    assert not L.active()
    clock.t += 36  # the asking itself has stopped: the old answer isn't trusted
    assert L.active()
    n = len(plex.asked)
    for _ in range(100):
        L.active()
    assert len(plex.asked) == n, "it's asked when it's only looked at"
    assert set(plex.asked) == {"/transcode/sessions"}
    assert L.every() == plexload.SLOW
    app.streams.by_token["x"] = 1
    assert L.every() == plexload.FAST
    app.streams.by_token.clear()
    L.wanted = clock.t
    assert L.every() == plexload.FAST
    app.plex = lambda: None
    assert not L.active(), "no Plex connected"
    await L.ask()
    plexload.time = real
    print("knowing: OK")


async def check_loop():
    plex, trims = Plex(), []
    app = types.SimpleNamespace(plex=lambda: plex, streams=types.SimpleNamespace(by_token={1: 1}, trim=lambda: trims.append(1)))
    L, plexload.FAST, plexload.WAIT = PlexLoad(app), 0.02, 0.2
    t = asyncio.create_task(L.loop())
    await asyncio.sleep(0.15)
    assert not trims and not L.active()
    plex.answer = job()
    await asyncio.sleep(0.15)
    assert trims and L.active(), "a transcode starting should trim what's left on, without anyone tuning"
    plex.mode = "nonsense"
    await asyncio.sleep(0.1)
    assert not t.done(), "an odd answer stopped it for good"
    t.cancel()
    print("the background asking: OK")


async def call(path, method="POST", headers=(), host="192.0.2.1", home=True):
    """One real request through the whole app, guard included."""
    got = {}
    scope = {"type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"", "http_version": "1.1",
             "scheme": "http", "server": ("rerun", 8410), "client": ("10.0.0.5" if home else host, 1),
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers]}

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        if m["type"] == "http.response.start":
            got["status"], got["headers"] = m["status"], dict(m["headers"])
        else:
            got["body"] = got.get("body", b"") + m.get("body", b"")
    await main.web(scope, receive, send)
    try:
        return got["status"], json.loads(got["body"])
    except ValueError:
        return got["status"], got["body"].decode()


async def check_route():
    plex = Plex()
    warmed, mode = [], {"busy": False, "plex": False, "ready": False}
    chans = {21: {"id": "n", "name": "Nick", "number": 21}}

    class Streams:
        by_token: dict = {}

        def warm(self, ch, who):
            if mode["busy"]:
                raise streaming.TunersBusy()
            warmed.append((ch["number"], who))
            return types.SimpleNamespace(ready=lambda: mode["ready"]), time.time() + 25
    app = types.SimpleNamespace(
        cfg=types.SimpleNamespace(data={"security": {"lan_only": True}, "stream": {"tuners": 4}}), plex=lambda: plex,
        extra_networks=lambda: [], diag=types.SimpleNamespace(wants=lambda p: False, request=lambda *a: None),
        channel_by_number=chans.get, streams=Streams(), plexload=types.SimpleNamespace(active=lambda: mode["plex"], wanted=0))
    main.web.state.rerun = app
    X = [("X-Rerun", "1")]
    st, body = await call("/box/warm/21", headers=X)
    assert st == 200 and set(body) == {"number", "ready", "expires"} and body["number"] == 21 and body["ready"] is False, (st, body)
    assert abs(body["expires"] - time.time() - 25) < 1 and warmed == [(21, "10.0.0.5")]
    mode["ready"] = True
    assert (await call("/box/warm/21", headers=X))[1]["ready"] is True
    n = len(warmed)
    for headers in ([], [("X-Rerun", "0")], [("X-Rerun", "")], [("Origin", "http://evil.example"), ("Content-Type", "text/plain")]):
        assert (await call("/box/warm/21", headers=headers))[0] == 403, headers
    assert (await call("/box/warm/21", headers=X, home=False))[0] == 403, "from outside the home network"
    for bad in ("22", "abc", "-21", "21.5", "9" * 40, "²¹", "0", " "):
        assert (await call(f"/box/warm/{bad}", headers=X))[0] == 404, bad
    for method in ("GET", "HEAD", "PUT", "DELETE", "OPTIONS"):
        assert (await call("/box/warm/21", method, X))[0] == 405, f"{method} did something"
    assert len(warmed) == n, "something that was refused warmed a channel anyway"
    mode["busy"] = True
    assert await call("/box/warm/21", headers=X) == (409, {"reason": "tuners"})
    mode["plex"] = True
    assert await call("/box/warm/21", headers=X) == (409, {"reason": "plex"})
    assert (await call("/box/warm/22", headers=X))[0] == 404 and (await call("/box/warm/21"))[0] == 403
    mode["busy"] = False
    assert await call("/box/warm/21", headers=X) == (409, {"reason": "plex"}) and len(warmed) == n, "warmed while paused"
    assert not plex.asked, "Plex was asked while someone was waiting"
    assert app.plexload.wanted > 0, "asking often starts when the box starts warming"
    print("the route: OK")


def check_names():
    from app.security import host_ok, own_names
    own_names().add("media-box.example.org")
    for yes in ("10.0.0.5:8410", "10.0.0.5", "127.0.0.1:8410", "localhost:8410", "[fe80::1]:8410", "[::1]", "fe80::1%eth0", "plexbox",
                "plexbox:8410", "tv.local:8410", "TV.LOCAL", "box.tail1234.ts.net", "nas.home.arpa.", "media-box.example.org", "", "8.8.8.8"):
        assert host_ok(yes), yes
    for no in ("evil.example", "evil.example:8410", "10.0.0.5.nip.io", "10-0-0-5.evil.com:8410", "local.evil.com", "evil.com.", "x" * 300 + ".com",
               "evil.com:80:90", "a b.local", "tv.local/../x", "<script>.local", "0x7f.1", "evil.localx", "rerun.example.com", "\u00e9vil.com", ".local", "a..local"):
        assert not host_ok(no), no
    assert host_ok("Rerun.Example.com:443", ["rerun.example.com"]) and not host_ok("evil.rerun.example.com", ["rerun.example.com"])
    print("names: OK")


async def check_rebinding():
    """A website that points its own name at your server: refused everywhere, whatever else it sends."""
    chans = {21: {"id": "n", "name": "Nick", "number": 21}}
    sec = {"lan_only": True, "names": []}
    touched = []
    app = types.SimpleNamespace(cfg=types.SimpleNamespace(data={"security": sec, "stream": {"tuners": 4}}), extra_networks=lambda: [],
                                diag=types.SimpleNamespace(wants=lambda p: False), channel_by_number=lambda n: (touched.append(n), chans.get(n))[1],
                                plexload=types.SimpleNamespace(active=lambda: True, wanted=0), streams=types.SimpleNamespace(status=lambda: []),
                                ffmpeg=types.SimpleNamespace(available=True))
    main.web.state.rerun = app
    X = ("X-Rerun", "1")
    evil = ("Host", "evil.example:8410")
    for path, method in (("/box/warm/21", "POST"), ("/health", "GET"), ("/stream/21.ts", "GET"), ("/api/bootstrap", "GET"), ("/xmltv.xml", "GET"), ("/", "GET"),
                         ("/api/auth/login", "POST"), ("/static/app.js", "GET")):
        st, body = await call(path, method, [X, evil, ("X-Forwarded-Host", "10.0.0.5"), ("Cookie", "a=b")])
        assert st == 403 and "by that name" in body, (path, st, body)
    assert not touched
    assert (await call("/box/warm/21", headers=[X, ("Host", "10.0.0.5:8410")]))[0] == 409 and (await call("/health", "GET", [("Host", "tv.local")]))[0] == 200
    assert (await call("/health", "GET"))[0] == 200, "a player that sends no name"
    sec["names"] = ["evil.example"]
    assert (await call("/health", "GET", [evil]))[0] == 200, "a name you've added"
    sec["names"], sec["lan_only"] = [], False
    assert (await call("/health", "GET", [evil]))[0] == 200, "open to the internet on purpose: names are up to you"
    del sec["names"]
    sec["lan_only"] = True
    assert (await call("/health", "GET", [evil]))[0] == 403 and (await call("/health", "GET", [("Host", "10.0.0.5")]))[0] == 200, "settings saved before this"
    print("rebinding: OK")


async def check_never_waits_for_plex():
    """The real pieces together: Plex hanging doesn't hold up a tune or a warm for a moment."""
    plex = Plex()
    plex.mode = "hangs"

    class FF:
        has_burst = True

        def joiner_cmd(self, *_a):
            return [sys.executable, "-c", "import time;time.sleep(60)"]
    app = types.SimpleNamespace(cfg=types.SimpleNamespace(data={"security": {"lan_only": True}, "stream": {"tuners": 4}}), plex=lambda: plex,
                                ffmpeg=FF(), extra_networks=lambda: [], diag=types.SimpleNamespace(wants=lambda p: False))
    app.plexload = PlexLoad(app)
    app.streams = streaming.StreamManager(app, 1)
    app.channel_by_number = lambda n: {"id": f"c{n}", "name": "C", "number": n} if n < 100 else None
    main.web.state.rerun = app
    plexload.WAIT = 30
    t = asyncio.create_task(app.plexload.loop())
    await asyncio.sleep(0.05)
    a = time.monotonic()
    assert await call("/box/warm/5", headers=[("X-Rerun", "1")]) == (409, {"reason": "plex"})
    took = time.monotonic() - a
    sub, st = await app.streams.subscribe({"id": "c7", "name": "C", "number": 7})
    assert took < 0.5 and time.monotonic() - a < 3 and len(plex.asked) == 1, (took, plex.asked)
    t.cancel()
    app.plexload.known, app.plexload.answered, app.plexload.seen = True, time.monotonic(), -1e9
    status, body = await call("/box/warm/8", headers=[("X-Rerun", "1")])
    assert status == 200 and body["ready"] is False and {s.number for s in app.streams.by_token.values()} == {7, 8}
    assert len(plex.asked) == 1
    await app.streams.stop_all()
    print("never waits for Plex: OK")


async def go():
    check_what_counts()
    await check_load()
    await check_loop()
    await check_route()
    check_names()
    await check_rebinding()
    await check_never_waits_for_plex()
    print("ALL BOX CHECKS PASSED")

asyncio.run(go())
