"""Tuner checks: idle channels make room, watched ones never do. Run: python tests/test_tuners.py

Stand-in "encoders" are real processes, so "has the old one exited before the new one starts?" is
answered by the processes themselves, not by what the code believes. (Plain programs: Windows' own Python
starts a chain of launchers for each, and killing those in a hurry sometimes took the test down with them.)"""
import asyncio
import os
import sys
import tempfile
import time
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["RERUN_DATA"] = tempfile.mkdtemp()

from app import streaming  # noqa: E402
from app.streaming import ChannelStream, StreamManager, TunersBusy  # noqa: E402

ALIVE: dict[int, object] = {}   # channel number -> its running process
OVER: list[str] = []            # moments when more were running than there are tuners
TUNERS = 4


class FF:
    has_burst = True

    def joiner_cmd(self, *_a):
        return ["ping", "-t", "127.0.0.1"] if os.name == "nt" else ["sleep", "1000"]


_real_spawn = ChannelStream._spawn_joiner


async def spawn(self):
    running = [n for n, p in ALIVE.items() if p.returncode is None]
    if len(running) >= TUNERS:
        OVER.append(f"{self.number} started while {running} were still running")
    await _real_spawn(self)
    ALIVE[self.number] = self.proc


ChannelStream._spawn_joiner = spawn


def manager():
    ALIVE.clear()
    OVER.clear()
    app = types.SimpleNamespace(cfg=types.SimpleNamespace(data={"stream": {"tuners": TUNERS}}), ffmpeg=FF(), plexload=types.SimpleNamespace(on=False))
    app.plexload.active = lambda: app.plexload.on
    app.streams = StreamManager(app, 1)
    return app.streams


def ch(n):
    return {"id": f"c{n}", "name": f"Ch {n}", "number": n}


def running(m):
    return sorted(s.number for s in m.by_token.values() if not s.stopping and not s.done)


async def settle(m):
    await m.stop_all()
    await asyncio.sleep(0.2)
    assert not m.by_token and not m.by_channel, f"left behind: {m.by_token}"
    assert all(p.returncode is not None for p in ALIVE.values()), "an encoder was left running"
    assert not OVER, OVER


async def check_reclaim():
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    for n in (3, 1, 2):  # 3 has been idle longest
        got[n][1].unsubscribe(got[n][0])
        await asyncio.sleep(0.02)
    await m.subscribe(ch(5))
    assert running(m) == [1, 2, 4, 5], f"the channel idle longest should have made room: {running(m)}"
    await m.subscribe(ch(6))
    await m.subscribe(ch(7))
    assert running(m) == [4, 5, 6, 7], running(m)
    for n in (8, 1):  # everything's watched now
        try:
            await m.subscribe(ch(n))
            raise SystemExit("started a fifth channel with four watched")
        except TunersBusy:
            pass
    assert running(m) == [4, 5, 6, 7], "a watched channel was touched"
    sub, _st = await m.subscribe(ch(4))  # joining one that's on needs no tuner
    assert running(m) == [4, 5, 6, 7] and sub
    await settle(m)
    print("reclaiming: OK")


async def check_race():
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    for n in (1, 2):
        got[n][1].unsubscribe(got[n][0])
    res = await asyncio.gather(*(m.subscribe(ch(n)) for n in (5, 6, 7)), return_exceptions=True)
    assert [isinstance(r, TunersBusy) for r in res] == [False, False, True], res
    assert running(m) == [3, 4, 5, 6], "two requests should get one place each"
    got2 = await asyncio.gather(*(m.subscribe(ch(5)) for _ in range(5)))
    assert len({id(st) for _s, st in got2}) == 1, "one encoder a channel, however many watch"
    await settle(m)
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    got[1][1].unsubscribe(got[1][0])
    res = await asyncio.gather(*(m.subscribe(ch(9)) for _ in range(6)))
    assert len({id(st) for _s, st in res}) == 1, "six people tuning to one new channel at once"
    await settle(m)
    print("two at once: OK")


async def check_not_blocking():
    """Someone waiting for an old encoder to exit holds up nobody else."""
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    got[1][1].unsubscribe(got[1][0])
    old, slow = got[1][1], asyncio.Event()
    real = old.gone

    async def slow_gone(*a):
        await slow.wait()
        return await real(*a)
    old.gone = slow_gone
    waiting = asyncio.create_task(m.subscribe(ch(5)))
    await asyncio.sleep(0.05)
    await asyncio.wait_for(m.subscribe(ch(2)), 0.5)
    assert not waiting.done() and 5 not in ALIVE, "the new channel started before the old encoder had exited"
    try:
        await asyncio.wait_for(m.subscribe(ch(6)), 0.5)
        raise SystemExit("the place was promised twice")
    except TunersBusy:
        pass
    again = asyncio.create_task(m.subscribe(ch(1)))  # back to the one that's leaving: not joined on its way out
    await asyncio.sleep(0.05)
    assert again.done() and isinstance(again.exception(), TunersBusy)
    slow.set()
    await asyncio.wait_for(waiting, 5)
    assert running(m) == [2, 3, 4, 5]
    await settle(m)
    print("nobody else waits: OK")


async def check_leaving_while_waiting():
    """A viewer who gives up while their channel waits for a place, and someone else taking that place."""
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    got[1][1].unsubscribe(got[1][0])
    old, slow = got[1][1], asyncio.Event()
    real = old.gone

    async def slow_gone(*a):
        await slow.wait()
        return await real(*a)
    old.gone = slow_gone
    first = asyncio.create_task(m.subscribe(ch(5)))
    await asyncio.sleep(0.05)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    second = asyncio.create_task(m.subscribe(ch(6)))
    await asyncio.sleep(0.1)
    assert not second.done() and 6 not in ALIVE, "started while the first one's encoder was still running"
    slow.set()
    await asyncio.wait_for(second, 5)
    assert running(m) == [2, 3, 4, 6] and 5 not in ALIVE, running(m)
    await settle(m)
    print("giving up while waiting: OK")


async def check_leaving_while_starting():
    """A viewer who leaves at the very moment their channel's encoder is being created: the next channel
    waits for that encoder too, though it didn't exist yet when its place was taken."""
    m = manager()
    for n in (2, 3, 4):
        await m.subscribe(ch(n))
    going = asyncio.Event()
    ours = ChannelStream._spawn_joiner

    async def slow_spawn(self):
        if self.number == 1:
            await going.wait()
        await ours(self)
    ChannelStream._spawn_joiner = slow_spawn
    try:
        first = asyncio.create_task(m.subscribe(ch(1)))
        await asyncio.sleep(0.05)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        second = asyncio.create_task(m.subscribe(ch(5)))
        await asyncio.sleep(0.2)
        assert not second.done() and 5 not in ALIVE, "started while another encoder was being created in its place"
        going.set()
        await asyncio.wait_for(second, 5)
        assert running(m) == [2, 3, 4, 5] and ALIVE[1].returncode is not None, "the abandoned encoder was left running"
    finally:
        ChannelStream._spawn_joiner = ours
    await settle(m)
    print("leaving while starting: OK")


async def check_surf():
    """Surfing as fast as fingers go, with someone else watching one channel throughout."""
    m = manager()
    keep, kst = await m.subscribe(ch(50))
    for n in range(1, 41):
        sub, st = await m.subscribe(ch(n))
        await asyncio.sleep(0.01)
        st.unsubscribe(sub)
    assert 50 in running(m) and keep in kst.subs, "surfing took the channel someone was watching"
    assert len(m.by_token) <= TUNERS, len(m.by_token)
    await settle(m)
    print("surfing: OK (40 channels, never more than the tuners, nobody's channel lost)")


async def check_encoder_outliving_stop():
    """A piece that was just starting an encoder when its channel was stopped counts until it has ended."""
    m = manager()
    sub, st = await m.subscribe(ch(1))
    st.unsubscribe(sub)
    st.encoding = 1
    gone = asyncio.create_task(st.gone())
    await asyncio.sleep(0.2)
    assert not gone.done(), "called gone while a piece was still starting"
    st.encoding = 0
    assert await asyncio.wait_for(gone, 2)
    # and one that never ends: refused, and its tuner isn't forgotten about
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    got[1][1].unsubscribe(got[1][0])

    async def never(*_a):
        return False
    got[1][1].gone = never
    try:
        await m.subscribe(ch(5))
        raise SystemExit("started while an encoder wouldn't exit")
    except TunersBusy:
        pass
    assert 5 not in ALIVE
    del got[1][1].gone  # it can exit after all: its tuner wasn't lost
    await m.subscribe(ch(6))
    assert running(m) == [2, 3, 4, 6]
    await settle(m)
    print("slow encoders: OK")


async def until(test, seconds=5.0):
    end = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < end, "it never happened"
        await asyncio.sleep(0.02)


async def leave(got):
    got[1].unsubscribe(got[0])
    await asyncio.sleep(0.02)


async def check_warm():
    """A channel kept ready ahead of watching it."""
    m = manager()
    st, until_ = m.warm(ch(1), "box")
    assert abs(until_ - time.time() - streaming.WARM) < 0.5 and not st.subs and not st.ready(), "ready before it had a picture"
    await until(lambda: 1 in ALIVE)
    st.gop, st.pat, st.pmt = [b"x"], b"p", b"m"
    assert st.ready() and m.warm(ch(1), "box")[0] is st
    sub, same = await m.subscribe(ch(1))
    assert same is st and len(ALIVE) == 1, "tuning to the warm channel started it again"
    await leave((sub, st))
    # one for each device: the second request replaces the first
    m2 = manager()
    a, _ = m2.warm(ch(1), "box")
    b, _ = m2.warm(ch(2), "box")
    await until(lambda: 1 not in running(m2) and 2 in running(m2))
    c, _ = m2.warm(ch(3), "another box")
    assert running(m2) == [2, 3], "another device's warm channel was taken"
    b2, t1 = m2.warm(ch(2), "box")
    assert b2 is b and t1 >= b.warm["box"] - 0.01 and running(m2) == [2, 3]
    # but a channel that's watched, or was a moment ago, isn't stopped by warming another
    got = await m2.subscribe(ch(2))
    m2.warm(ch(4), "box")
    assert 2 in running(m2)
    await leave(got)
    m2.warm(ch(5), "box")
    await until(lambda: 4 not in running(m2))
    assert 2 in running(m2), "flipping back should still be instant"
    for x in (m, m2):
        await settle_one(x)
    print("warming: OK")


async def settle_one(m):
    await m.stop_all()
    await until(lambda: not m.by_token)


async def check_warm_expires():
    m = manager()
    st, end = m.warm(ch(1), "box")
    await until(lambda: 1 in ALIVE)
    m.reap(end - 0.5)
    assert running(m) == [1], "stopped early"
    _, later = m.warm(ch(1), "box")
    assert later >= end
    m.reap(end + 0.001 if later > end + 0.002 else end - 0.001)
    assert running(m) == [1], "asking again should have kept it on"
    got = await m.subscribe(ch(1))
    m.reap(later + 999)
    assert running(m) == [1], "expired under someone watching it"
    await leave(got)
    m.reap(time.time() + 1)
    assert running(m) == [1], "left a moment ago"
    m.reap(later + 999)
    await until(lambda: not m.by_token)
    await settle(m)
    m = manager()  # flipping back: a channel just left stays on for a while, warmed or not
    got = await m.subscribe(ch(1))
    await leave(got)
    m.reap(got[1].idle_since + streaming.IDLE_GRACE - 1)
    assert running(m) == [1], "stopped the moment it was left"
    m.reap(got[1].idle_since + streaming.IDLE_GRACE + 1)
    await until(lambda: not m.by_token)
    m.warm(ch(2), "box")
    await until(lambda: 2 in ALIVE)
    await leave(await m.subscribe(ch(2)))  # warmed, watched, left
    m.warm(ch(3), "box")                   # ...and the box moves on to another
    await asyncio.sleep(0.2)
    assert running(m) == [2, 3], "the one just left was stopped because another was warmed"
    await settle(m)
    print("warm channels expire: OK")


async def check_warm_costs_nobody():
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3, 4)}
    try:
        m.warm(ch(5), "box")
        raise SystemExit("warmed with every tuner watched")
    except TunersBusy:
        pass
    assert running(m) == [1, 2, 3, 4]
    await leave(got[1])
    m.warm(ch(5), "box")  # 1 isn't watched any more: its place is free to use
    await until(lambda: running(m) == [2, 3, 4, 5])
    try:
        m.warm(ch(6), "another box")
        raise SystemExit("took another device's warm channel to warm one")
    except TunersBusy:
        pass
    m.warm(ch(6), "box")  # its own it may replace
    await until(lambda: running(m) == [2, 3, 4, 6])
    await m.subscribe(ch(7))  # and watching beats warming, whoever's it is
    assert running(m) == [2, 3, 4, 7]
    await settle(m)
    m = manager()  # watching takes a warm channel before one that was just watched
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3)}
    await leave(got[1])
    await asyncio.sleep(0.05)
    m.warm(ch(4), "box")
    await m.subscribe(ch(5))
    assert running(m) == [1, 2, 3, 5], f"the warm one should have made room: {running(m)}"
    await settle(m)
    m = manager()  # warmed and refused at the same moment: never more than the tuners
    res = await asyncio.gather(*(asyncio.to_thread(lambda: None) for _ in range(2)))
    for i in range(8):
        try:
            m.warm(ch(i), f"box {i}")
        except TunersBusy:
            pass
    assert len(m.by_token) == TUNERS and res
    await settle(m)
    print("warming costs nobody a channel: OK")


async def check_plex_transcoding():
    """While Plex transcodes video, one channel nobody's watching stays (the last one left) and the rest go at
    once; watched ones are never touched, and tuning works as always."""
    m = manager()
    got = {n: await m.subscribe(ch(n)) for n in (1, 2, 3)}
    for n in (1, 2):
        await leave(got[n])
    m.warm(ch(4), "box")
    await until(lambda: 4 in ALIVE)
    assert running(m) == [1, 2, 3, 4]
    m.trim()
    assert running(m) == [1, 2, 3, 4], "Plex isn't transcoding: nothing to hold back"
    m.app.plexload.on = True
    m.trim()
    assert running(m) == [2, 3], f"the last one left (2) and the watched one (3) stay: {running(m)}"
    keep = got[3][0]
    for n in range(10, 20):  # surfing, with someone else watching 3
        g = await m.subscribe(ch(n))
        await leave(g)
        idle = [s for s in m.by_token.values() if not s.subs and not s.stopping]
        assert len(idle) <= 1 and idle[0].number == n, [s.number for s in idle]
        assert keep in got[3][1].subs and 3 in running(m)
    back = await m.subscribe(ch(19))
    assert back[1].idle_since is None and ALIVE[19].returncode is None, "flipping back started it again"
    for n in (21, 22):  # every tuner can still be watched
        await m.subscribe(ch(n))
    assert running(m) == [3, 19, 21, 22]
    m.trim()
    m.reap(time.time())
    assert running(m) == [3, 19, 21, 22], "a watched channel was stopped"
    await settle(m)
    m = manager()  # when all that's unwatched is warm, one may stay
    m.warm(ch(1), "a")
    m.warm(ch(2), "b")
    m.app.plexload.on = True
    m.reap(time.time())
    await until(lambda: len(m.by_token) == 1)
    await settle(m)
    print("while Plex transcodes: OK")


async def main():
    for f in (check_reclaim, check_race, check_not_blocking, check_leaving_while_waiting,
              check_leaving_while_starting, check_warm, check_warm_expires, check_warm_costs_nobody, check_plex_transcoding,
              check_surf,
              check_encoder_outliving_stop):
        await asyncio.wait_for(f(), 60)
    print("ALL TUNER CHECKS PASSED")


assert streaming.IDLE_GRACE >= 20, "flipping back should still be instant"
asyncio.run(main())
