"""Is Christmas ready? Everything that decides whether the 25 Days channel and the Christmas channels are right,
looked at in one go: the channel and its dates, every title against the file it found, and the guide as it's
really planned against ABC Family's timetable. It only looks; nothing is changed."""
from __future__ import annotations

import os
import time
from datetime import datetime

from . import seasons, xmas, xmasdata


def _when(t: float) -> str:
    d = datetime.fromtimestamp(t)
    return f"Dec {d.day}, {xmas._clock(f'{d.hour}:{d.minute:02d}')}" if d.month == 12 else f"{d:%b} {d.day}"


def _mins(s: float) -> int:
    return round(s / 60)


def plan_channel(app) -> dict | None:
    return next((c for c in app.cfg.data["channels"] if (c.get("plan") or {}).get("name") == "abcfamily25"), None)


def check(app, year: int, now: float | None = None) -> dict:
    """{"groups": [{"name", "lines": [{"level": "ok" | "need" | "warn" | "bad", "text"}]}], "bad", "warn", "need"}"""
    now = now or time.time()
    groups: list[dict] = []

    def group(name: str):
        groups.append({"name": name, "lines": []})

    def say(level: str, text: str):
        groups[-1]["lines"].append({"level": level, "text": text})

    cfg, cat = app.cfg.data, app.catalog
    ch = plan_channel(app)
    if ch and int(ch["plan"]["year"]) in xmasdata.SCHEDULES:
        year = int(ch["plan"]["year"])
    conf = (cfg.get("holidays") or {}).get("christmas") or {}
    season = datetime.fromtimestamp(now).year

    # ---- the channel
    group("The 25 Days channel")
    if not ch:
        say("bad", "There is no 25 Days channel yet. Add it at the top of this page.")
    elif not ch.get("enabled", True):
        say("bad", f"Channel {ch['number']} is switched off.")
    else:
        say("ok", f"Channel {ch['number']} plays December {year}, December 1 to 25.")
    if ch and (ch.get("quick") or {}).get("until", 0) > now:
        say("bad", "The channel is in test mode, so it isn't playing the timetable.")
    if not conf.get("enabled", True):
        say("bad", "Christmas is switched off on the Holidays page.")
    elif not all(seasons.in_window(conf, datetime(season, 12, d, 12).timestamp()) for d in range(1, 26)):
        say("bad", f"Christmas runs {conf.get('start')} to {conf.get('end')} on the Holidays page, which doesn't cover "
                   "December 1 to 25.")
    if not (cfg.get("metadata") or {}).get("include_specials"):
        say("warn", "Specials (season 0 in Plex) aren't scanned. Many Christmas specials are kept there: turn on "
                    "“Include specials” in Settings.")
    age = now - (cat.scanned_at or 0)
    if age > 2 * 86400:
        say("warn", f"Your library was last scanned {int(age // 86400)} days ago. Press “Check my Plex again”.")
    zone = time.localtime(now).tm_zone or ""
    say("ok", f"Times play on this server's clock ({zone}), which reads {datetime.fromtimestamp(now):%I:%M %p} now.".replace(" 0", " "))

    # ---- the titles
    group("The titles")
    first: dict[str, float] = {}
    for s in xmas.plan_slots(year, season):
        first.setdefault(s["key"], s["s"])
    left = {s["key"]: s["s"] for s in reversed(xmas.plan_slots(year, season)) if s["e"] > now}  # its next airing
    have = used = 0
    by_item: dict[str, list[str]] = {}
    missing = []
    for key in sorted(first, key=first.get):
        info = xmasdata.title_info(key)
        got = xmas.find_key(cat, key)
        if not got:
            missing.append(key)
            continue
        have += 1
        item = cat.items.get(got["id"]) or {}
        by_item.setdefault(got["id"], []).append(info["title"])
        path = item.get("file") or ""
        if path and not app.local_path(path) and os.path.isdir(os.path.dirname(app.map_path(path))):
            say("bad", f"{info['title']}: its file isn't there any more ({os.path.basename(path)}).")
        slot, dur = xmas.longest_slot(key), item.get("dur") or 0
        if dur > slot + 60:
            say("warn", f"{info['title']}: your copy is {_mins(dur)} minutes, longer than ABC Family's {_mins(slot)}-minute "
                        "slot, so it will run late.")
        elif dur < slot * (0.4 if info["kind"] == "movie" else 0.3):
            say("warn", f"{info['title']}: your copy is only {_mins(dur)} minutes for a {_mins(slot)}-minute slot. Is it "
                        f"the whole thing? (matched {got['title']})")
        else:
            used += 1
    for names in by_item.values():
        if len(names) > 1:
            say("bad", f"{' and '.join(names)} both matched the same file.")
    say("ok" if not missing else "need", f"You have {have} of {len(first)} titles; {used} of those fit their slots properly.")
    for key in sorted((k for k in missing if k in left), key=left.get)[:60]:
        info = xmasdata.title_info(key)
        say("need", f"Not in your library: {info['title']} ({info['year']}), airs {_when(left[key])}")

    # ---- the guide, as planned
    if ch and ch.get("enabled", True):
        group("What's planned, against the timetable")
        p = app.schedules.get(ch["id"])
        end = max((b["e"] for b in p.blocks), default=0)
        right = wrong = waiting = 0
        for s in xmas.plan_slots(year, season):
            if s["s"] < now or s["s"] >= end - 1:
                continue
            title = xmasdata.title_info(s["key"])["title"]
            b = p.block_at(s["s"] + 1)
            got = xmas.find_key(cat, s["key"])
            items = {x.get("m") for x in p.items if x.get("k") == "c" and b and b["s"] <= x["s"] < b["e"]}
            if not b or abs(b["s"] - s["s"]) > 2:
                wrong += 1
                say("bad", f"{_when(s['s'])}: {title} doesn't start on time"
                           + (f" ({b['title']} is on)." if b else " (nothing is planned)."))
            elif got and got["id"] not in items:
                wrong += 1
                say("bad", f"{_when(s['s'])}: you have {title}, but “{b['title']}” is planned instead.")
            elif not got:
                waiting += 1
            else:
                right += 1
        if right or wrong or waiting:
            say("ok" if not wrong else "bad", f"{right} listings are planned exactly as they aired"
                + (f", {waiting} are standing in for titles you don't have" if waiting else "")
                + (f", {wrong} are wrong." if wrong else "."))
        else:
            say("warn", "Nothing from the timetable is planned yet (the guide reaches three days ahead).")
        tagged = sum(1 for f in cat.all_filler() if {"25days", "abcfamily"} & set(f.get("tags") or []) and not f.get("dup"))
        if not (ch.get("commercials") or {}).get("enabled"):
            say("bad", "Commercials are switched off on this channel.")
        elif tagged < 40:
            say("warn", f"You have {tagged} ABC Family commercials, so they'll repeat. Get more below.")
        else:
            say("ok", f"{tagged} ABC Family commercials to play, the real 25 Days ones first.")

    # ---- is everything on the Christmas channels Christmas?
    group("What counts as Christmas")
    rows = seasons.review(cat, conf)
    ok = {r["id"] for r in rows if r["in"]}
    maybe = [r for r in rows if not r["in"] and not r["said"]]
    say("ok", f"{sum(1 for r in rows if r['in'] and not r['movie'])} episodes and "
              f"{sum(1 for r in rows if r['in'] and r['movie'])} movies count as Christmas.")
    if maybe:
        say("warn", f"{len(maybe)} are doubtful, so they're kept off until you say. They're listed below.")
    ears = getattr(app, "ears", None)
    if ears:
        on = [r for r in rows if r["in"]]
        notes = {r["id"]: ears.note(r["id"])[0] for r in on}
        silent = [r for r in on if notes[r["id"]] == "unheard" and r["said"] != "yes"]
        n = sum(1 for v in notes.values() if v == "heard")
        if n or silent:
            say("ok", f"{n} of them were listened to, and Christmas is really heard in them.")
        left = sum(1 for v in notes.values() if not v)
        if left:
            say("need", f"{left} haven't been listened to yet (“Listen to them” below), so only their names are checked.")
        for r in silent[:40]:
            say("warn", f"{r['show'] + ': ' if r['show'] else ''}{r['title']}: {ears.note(r['id'])[1]}. Is it the right file?")
    for c in cfg["channels"]:
        if c.get("season") != "christmas" or c.get("plan") or c.get("auto_key") == "music:christmas" or not c.get("enabled", True):
            continue
        if any(r.get("type") != "holiday" for r in c.get("rules", [])):
            say("ok", f"Channel {c['number']} {c['name']} also plays shows you picked yourself, so it isn't judged.")
            continue
        p = app.schedules.get(c["id"])
        odd = sorted({(cat.items.get(x["m"]) or {}).get("title") or x.get("t") or "?" for x in p.items
                      if x.get("k") == "c" and x["e"] > now and x.get("m") not in ok})
        if odd:
            say("bad", f"Channel {c['number']} {c['name']} has {len(odd)} things planned that aren't Christmas: "
                       + "; ".join(odd[:8]))
        else:
            n = len({x["m"] for x in p.items if x.get("k") == "c" and x["e"] > now})
            say("ok", f"Channel {c['number']} {c['name']}: all {n} things planned are Christmas.")
        if not (c.get("commercials") or {}).get("enabled"):
            say("warn", f"Channel {c['number']} {c['name']} has commercials switched off.")
    levels = [ln["level"] for g in groups for ln in g["lines"]]
    return {"groups": groups, "bad": levels.count("bad"), "warn": levels.count("warn"), "need": len(missing), "year": year}


def as_text(r: dict) -> str:
    mark = {"ok": "  ok ", "need": "  -  ", "warn": "  !  ", "bad": "  X  "}
    out = [f"25 Days of Christmas check, December {r['year']}: {r['bad']} wrong, {r['warn']} to look at, "
           f"{r['need']} titles to get"]
    for g in r["groups"]:
        out += ["", g["name"]] + [mark[ln["level"]] + ln["text"] for ln in g["lines"]]
    return "\n".join(out) + "\n"
