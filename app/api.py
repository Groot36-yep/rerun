"""The JSON API behind the web page. Everything here needs you to be signed in."""
from __future__ import annotations

import asyncio
from collections import Counter
import ipaddress
import logging
import os
import random
import shutil
import socket
import httpx
import re
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse

from urllib.parse import quote

from . import __version__, seasons, xmas, xmascheck, xmasdata
from . import archive as archive_mod
from . import lineups as lineups_mod
from . import youtube as youtube_mod
from . import characters as characters_mod
from . import listen as listen_mod
from . import preview as preview_mod
from . import looks as looks_mod
from . import recommend as recommend_mod
from . import trivia as trivia_mod
from . import channels as channels_mod
from .archive import OWN as OWN_COMMERCIALS
from .guide import logo_url as plex_logo_url, tuner_id
from .store import DATA_DIR
from .channels import (
    BREAK_STYLES, HOLIDAY_CHANNEL_NAMES, XMAS_MUSIC, channel_from_suggestion, describe_content, library_networks,
    network_logo, network_rules, next_free_number, normalize_channel, suggest, sync_auto,
)
from .images import VERSION as LOGO_V
from .logos_table import TMDB_LOGOS, WIKIPEDIA_ARTICLES
from .listen import available as listen_available
from .networks import CATEGORIES, HOLIDAY_START, family_for
from .folders import VIDEO_EXT
from .ffmpeg import RESOLUTIONS
from .metadata import test_tmdb_key
from .plex import PlexClient, PlexError, check_pin, create_pin, find_servers, pick_connection
from .scheduler import XMAS_ADS, clip_holidays
from .security import hash_password, is_name, verify_password

COOKIE = "rerun_session"
log = logging.getLogger("rerun")
router = APIRouter(prefix="/api")
_pins: dict[int, dict] = {}


def rerun(request: Request):
    return request.app.state.rerun


async def signed_in(request: Request):
    app = rerun(request)
    if not app.sessions.valid(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Please sign in")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-rerun") != "1":
        raise HTTPException(403, "Request blocked")
    return app


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def _set_cookie(resp: Response, request: Request, token: str):
    resp.set_cookie(COOKIE, token, max_age=30 * 86400, httponly=True, samesite="strict",
                    secure=request.url.scheme == "https", path="/")


def _base_url(request: Request) -> str:
    host = request.headers.get("host") or f"127.0.0.1:{rerun(request).port}"
    if not all(c.isalnum() or c in ".:-[]" for c in host):
        host = f"127.0.0.1:{rerun(request).port}"
    return f"{request.url.scheme}://{host}"


# ---- sign in ------------------------------------------------------------------------------

@router.get("/bootstrap")
async def bootstrap(request: Request):
    app = rerun(request)
    return {
        "needs_password": not app.secrets.data.get("password_hash"),
        "signed_in": app.sessions.valid(request.cookies.get(COOKIE)),
        "setup_complete": app.cfg.data.get("setup_complete", False),
        "version": __version__,
    }


@router.post("/auth/setup")
async def auth_setup(request: Request, body: dict):
    app = rerun(request)
    if request.headers.get("x-rerun") != "1":
        raise HTTPException(403, "Request blocked")
    if app.secrets.data.get("password_hash"):
        raise HTTPException(409, "A password is already set")
    pw = str(body.get("password") or "")
    if len(pw) < 8:
        raise HTTPException(400, "Use at least 8 characters")
    app.secrets.data["password_hash"] = await asyncio.to_thread(hash_password, pw)
    app.secrets.save()
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, app.sessions.create())
    return resp


@router.post("/auth/login")
async def auth_login(request: Request, body: dict):
    app = rerun(request)
    if request.headers.get("x-rerun") != "1":
        raise HTTPException(403, "Request blocked")
    ip = _client_ip(request)
    wait = app.limiter.wait_seconds(ip)
    if wait:
        raise HTTPException(429, f"Too many tries. Wait {wait} seconds.")
    ok = await asyncio.to_thread(verify_password, str(body.get("password") or ""), app.secrets.data["password_hash"])
    if not ok:
        app.limiter.fail(ip)
        raise HTTPException(401, "That password isn't right")
    app.limiter.clear(ip)
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, app.sessions.create())
    return resp


@router.post("/auth/logout")
async def auth_logout(request: Request):
    rerun(request).sessions.revoke(request.cookies.get(COOKIE))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.post("/auth/password")
async def auth_password(request: Request, body: dict, app=Depends(signed_in)):
    ok = await asyncio.to_thread(verify_password, str(body.get("current") or ""), app.secrets.data["password_hash"])
    if not ok:
        raise HTTPException(401, "Your current password isn't right")
    new = str(body.get("new") or "")
    if len(new) < 8:
        raise HTTPException(400, "Use at least 8 characters")
    app.secrets.data["password_hash"] = await asyncio.to_thread(hash_password, new)
    app.secrets.save()
    app.sessions.revoke_all()
    resp = JSONResponse({"ok": True})
    _set_cookie(resp, request, app.sessions.create())
    return resp


# ---- Plex ---------------------------------------------------------------------------------

def _friendly(e: Exception) -> str:
    if isinstance(e, PlexError):
        return str(e)
    return f"Couldn't reach Plex ({e.__class__.__name__})."


@router.post("/plex/pin")
async def plex_pin(app=Depends(signed_in)):
    try:
        pin = await create_pin(app.secrets.data["client_id"])
    except Exception as e:
        raise HTTPException(502, f"Couldn't reach plex.tv to start sign-in ({e.__class__.__name__}).")
    _pins[int(pin["id"])] = {"created": time.time()}
    for pid in [p for p, v in _pins.items() if v["created"] < time.time() - 900]:
        _pins.pop(pid, None)
    return pin


@router.get("/plex/pin/{pin_id}")
async def plex_pin_check(pin_id: int, app=Depends(signed_in)):
    entry = _pins.get(pin_id)
    if entry is None:
        raise HTTPException(404, "That sign-in expired. Try again.")
    if "servers" in entry:
        return {"authorized": True, "servers": [{k: s[k] for k in ("name", "id", "owned")} for s in entry["servers"]]}
    token = await check_pin(app.secrets.data["client_id"], pin_id)
    if not token:
        return {"authorized": False}
    servers = await find_servers(app.secrets.data["client_id"], token)
    entry.update(token=token, servers=servers)
    return {"authorized": True, "servers": [{k: s[k] for k in ("name", "id", "owned")} for s in servers]}


async def _save_plex(app, url: str, token: str, name: str, server_id: str):
    app.cfg.data["plex"].update(url=url.rstrip("/"), server_name=name, server_id=server_id)
    app.secrets.data["plex_token"] = token
    app.cfg.save()
    app.secrets.save()


@router.post("/plex/use-server")
async def plex_use_server(body: dict, app=Depends(signed_in)):
    entry = _pins.get(int(body.get("pin_id") or 0)) or {}
    server = next((s for s in entry.get("servers", []) if s["id"] == body.get("server_id")), None)
    if not server:
        raise HTTPException(404, "Pick a server from the list")
    url = await pick_connection(app.secrets.data["client_id"], server)
    if not url:
        raise HTTPException(502, f"Signed in, but Rerun couldn't reach “{server['name']}” from this machine. "
                                 "Use the manual option with the server's address.")
    await _save_plex(app, url, server["token"], server["name"], server["id"])
    return {"ok": True, "url": url, "name": server["name"]}


@router.post("/plex/new-tuner")
async def new_tuner(app=Depends(signed_in)):
    """Give the tuner a new ID so Plex treats it as a different device, forgetting old logos."""
    app.cfg.data["tuner_generation"] = int(app.cfg.data.get("tuner_generation") or 0) + 1
    app.cfg.save()
    log.info("Rerun now shows Plex a new tuner ID (%s)", tuner_id(app))
    return {"ok": True, "device_id": tuner_id(app)}


@router.post("/plex/manual")
async def plex_manual(body: dict, app=Depends(signed_in)):
    url = str(body.get("url") or "").strip().rstrip("/")
    token = str(body.get("token") or "").strip() or app.secrets.data.get("plex_token", "")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    if ":" not in url.split("//", 1)[1]:
        url += ":32400"
    try:
        async with PlexClient(url, token, app.secrets.data["client_id"], timeout=8) as p:
            ident = await p.identity()
            await p.sections()
    except Exception as e:
        raise HTTPException(502, _friendly(e))
    await _save_plex(app, url, token, ident.get("friendlyName") or "Plex", ident.get("machineIdentifier", ""))
    return {"ok": True, "url": url}


@router.get("/plex/status")
async def plex_status(app=Depends(signed_in)):
    plex = app.plex()
    if not plex:
        return {"connected": False}
    try:
        await asyncio.wait_for(plex.identity(), 8)
        return {"connected": True, "url": plex.url, "name": app.cfg.data["plex"].get("server_name")}
    except Exception as e:
        return {"connected": False, "url": plex.url, "error": _friendly(e)}


@router.get("/plex/libraries")
async def plex_libraries(app=Depends(signed_in)):
    plex = app.plex()
    if not plex:
        raise HTTPException(400, "Connect Plex first")
    try:
        return await plex.sections()
    except Exception as e:
        raise HTTPException(502, _friendly(e))


# ---- sources and folders ------------------------------------------------------------------

@router.get("/sources")
async def get_sources(app=Depends(signed_in)):
    return {"sources": app.cfg.data["sources"], "media_roots": app.media_roots}


@router.put("/sources")
async def put_sources(body: dict, app=Depends(signed_in)):
    clean = {}
    for kind in ("shows", "movies", "music_videos", "commercials"):
        out = []
        for s in body.get(kind) or []:
            if s.get("type") == "plex" and s.get("id"):
                out.append({"type": "plex", "id": str(s["id"]), "name": str(s.get("name") or "")[:100]})
            elif s.get("type") == "folder" and s.get("path"):
                path = os.path.realpath(str(s["path"]))
                if not app.browse_ok(path) or not os.path.isdir(path):
                    raise HTTPException(400, f"Rerun can't use {s['path']}")
                out.append({"type": "folder", "path": path})
        clean[kind] = out
    app.cfg.data["sources"] = clean
    app.cfg.save()
    return {"ok": True}


@router.get("/folders")
async def folders(path: str = "", app=Depends(signed_in)):
    if not path:
        home = os.path.realpath(os.path.expanduser("~"))
        names = {home: "Home folder", "/mnt": "Drives (/mnt)", "/media": "Drives (/media)"}
        return {"path": "", "parent": None, "videos": 0,
                "dirs": [{"name": names.get(r, r), "path": r, "place": True} for r in app.places()]}
    real = os.path.realpath(os.path.expanduser(path.strip()))
    if not os.path.isdir(real):
        raise HTTPException(404, "There's no folder there")
    if not app.browse_ok(real):
        raise HTTPException(403, "That's a system folder; Rerun leaves those alone")
    dirs, videos = [], 0
    try:
        for e in sorted(os.scandir(real), key=lambda e: e.name.lower()):
            if e.name.startswith((".", "@")):
                continue
            if e.is_dir(follow_symlinks=False):
                dirs.append({"name": e.name, "path": e.path})
            elif os.path.splitext(e.name)[1].lower() in VIDEO_EXT:
                videos += 1
    except OSError:
        raise HTTPException(403, "Rerun can't read that folder")
    parent = os.path.dirname(real)
    return {"path": real, "parent": parent if parent != real and app.browse_ok(parent) else "",
            "dirs": dirs, "videos": videos}


# ---- settings -----------------------------------------------------------------------------

@router.get("/settings")
async def get_settings(app=Depends(signed_in)):
    d = app.cfg.data
    return {
        "stream": d["stream"], "security": d["security"], "metadata": d["metadata"],
        "rescan_hour": d["rescan_hour"], "guide_hours": d["guide_hours"], "path_map": d["path_map"],
        "has_tmdb_key": bool(app.secrets.data.get("tmdb_key")),
        "encoder": app.ffmpeg.encoder_status, "ffmpeg": app.ffmpeg.version,
        "plex": {"url": d["plex"].get("url"), "name": d["plex"].get("server_name")},
        "auto": {k: v for k, v in d["auto"].items() if k != "dismissed"}, "dismissed": len(d["auto"]["dismissed"]),
        "festive_logos": d.get("festive_logos", False),
        "plex_logos": d.get("plex_logos", "public"),
    }


def _num(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


@router.put("/settings")
async def put_settings(body: dict, app=Depends(signed_in)):
    d = app.cfg.data
    old_stream = dict(d["stream"])
    if "stream" in body:
        s, cur = body["stream"], d["stream"]
        if s.get("resolution") in RESOLUTIONS:
            cur["resolution"] = s["resolution"]
        cur["video_kbps"] = _num(s.get("video_kbps", cur["video_kbps"]), 1000, 20000, 4000)
        cur["audio_kbps"] = _num(s.get("audio_kbps", cur["audio_kbps"]), 96, 320, 192)
        if s.get("hwaccel") in ("auto", "none", "vaapi", "nvenc"):
            cur["hwaccel"] = s["hwaccel"]
        if str(s.get("vaapi_device", "")).startswith("/dev/dri/"):
            cur["vaapi_device"] = s["vaapi_device"]
        cur["even_volume"] = bool(s.get("even_volume", cur["even_volume"]))
        cur["screen_bug"] = bool(s.get("screen_bug", cur.get("screen_bug", True)))
        cur["up_next"] = bool(s.get("up_next", cur.get("up_next", True)))
        cur["promos"] = bool(s.get("promos", cur.get("promos", True)))
        cur["trivia"] = bool(s.get("trivia", cur.get("trivia", True)))
        cur["tuners"] = _num(s.get("tuners", cur["tuners"]), 1, 20, 4)
    if "security" in body:
        sec = body["security"]
        d["security"]["lan_only"] = bool(sec.get("lan_only", True))
        nets, names = [], []
        for n in sec.get("extra_networks") or []:
            n = str(n).strip().lower()
            try:
                nets.append(str(ipaddress.ip_network(n, strict=False)))
            except ValueError:
                # a name Rerun goes by (rerun.example.com), see security.host_ok
                if "/" in n or not is_name(n) or not any(c.isalpha() for c in n):
                    raise HTTPException(400, f"“{n}” isn't a network like 203.0.113.0/24, or a name like tv.example.com")
                names.append(n)
        d["security"]["extra_networks"], d["security"]["names"] = nets, names
    if "metadata" in body:
        d["metadata"]["online_lookups"] = bool(body["metadata"].get("online_lookups", True))
        d["metadata"]["include_specials"] = bool(body["metadata"].get("include_specials", False))
    if "rescan_hour" in body:
        d["rescan_hour"] = _num(body["rescan_hour"], 0, 23, 4)
    if "guide_hours" in body:
        d["guide_hours"] = _num(body["guide_hours"], 24, 168, 72)
    if "path_map" in body:
        d["path_map"] = [{"from": str(m.get("from", "")), "to": str(m.get("to", ""))}
                         for m in body["path_map"] or [] if m.get("from") and m.get("to")]
    if body.get("tmdb_key") is not None:
        app.secrets.data["tmdb_key"] = str(body["tmdb_key"]).strip()
        app.secrets.save()
    if "auto" in body:
        a = body["auto"]
        d["auto"]["networks"] = bool(a.get("networks", d["auto"]["networks"]))
        d["auto"]["holidays"] = bool(a.get("holidays", d["auto"]["holidays"]))
        d["auto"]["min_shows"] = _num(a.get("min_shows", d["auto"]["min_shows"]), 1, 20, 2)
    if "festive_logos" in body:
        d["festive_logos"] = bool(body["festive_logos"])
    if body.get("plex_logos") in ("public", "direct"):
        d["plex_logos"] = body["plex_logos"]
    app.cfg.save()
    if d["stream"] != old_stream:
        await app.ffmpeg.self_test(d["stream"])
    return await get_settings(app)


@router.post("/settings/test-tmdb")
async def settings_test_tmdb(body: dict, app=Depends(signed_in)):
    key = str(body.get("key") or app.secrets.data.get("tmdb_key") or "").strip()
    if not key:
        return {"ok": False}
    return {"ok": await test_tmdb_key(key)}


# ---- scanning and suggestions -------------------------------------------------------------

@router.post("/scan")
async def start_scan(app=Depends(signed_in)):
    app.scanner.start()
    return app.scanner.progress


@router.get("/scan")
async def scan_progress(app=Depends(signed_in)):
    return {**app.scanner.progress, "catalog": app.catalog.summary()}


def _suggest(app):
    d = app.cfg.data
    return suggest(app.catalog, d["channels"], d["holidays"], d["auto"].get("min_shows", 2))


@router.get("/suggestions")
async def suggestions(app=Depends(signed_in)):
    out = _suggest(app)
    for s in out:
        s["logo_url"] = f"/netlogo/{quote(s['name'], safe='')}.png?v={LOGO_V}" if s["key"].startswith("network:") else ""
    return {"suggestions": out, "has_commercials": bool(app.catalog.filler)}


@router.post("/channels/from-suggestions")
async def from_suggestions(body: dict, app=Depends(signed_in)):
    wanted = set(body.get("keys") or [])
    d = app.cfg.data
    made = []
    for s in _suggest(app):
        if s["key"] in wanted:
            ch = channel_from_suggestion(s, d["channels"], bool(app.catalog.filler))
            d["channels"].append(ch)
            made.append(ch)
        elif body.get("dismiss_others") and s["key"].startswith(("network:", "holiday:")):
            # You unticked it during setup, so don't add it behind your back later.
            if s["key"] not in d["auto"]["dismissed"]:
                d["auto"]["dismissed"].append(s["key"])
    app.cfg.save()
    _build_soon(app, made)
    return {"created": len(made)}


def _build_soon(app, chans):
    async def go():
        for ch in chans:
            try:
                await app.schedules.ensure(ch, time.time() + 6 * 3600)
            except Exception:
                pass
    asyncio.create_task(go())


@router.post("/setup/complete")
async def setup_complete(app=Depends(signed_in)):
    app.cfg.data["setup_complete"] = True
    app.cfg.save()
    return {"ok": True}


# ---- channels -----------------------------------------------------------------------------

def _now_next(app, ch):
    p = app.schedules.get(ch["id"])
    now = time.time()
    cur = p.block_at(now)
    nxt = next((b for b in p.blocks if b["s"] >= (cur["e"] if cur else now)), None)

    def slim(b):
        return {"s": b["s"], "e": b["e"], "title": b.get("title"), "sub": b.get("sub")} if b else None

    return slim(cur), slim(nxt)


def _channel_out(app, ch, info=False):
    cur, nxt = _now_next(app, ch)
    out = {**ch, "now": cur, "next": nxt, "live": ch["id"] in app.streams.by_channel,
           "logo_url": plex_logo_url(app, "", ch), "on_air": app.channel_visible(ch)}
    if ch.get("season"):
        conf = app.cfg.data["holidays"].get(ch["season"]) or {}
        out["in_season"] = seasons.in_window(conf, time.time())
        out["season_dates"] = f"{seasons.friendly_date(conf.get('start', ''))} – {seasons.friendly_date(conf.get('end', ''))}"
    if info:
        out["info"] = describe_content(ch, app.catalog, app.cfg.data["holidays"])
    return out


@router.get("/channels")
async def list_channels(app=Depends(signed_in)):
    chans = sorted(app.cfg.data["channels"], key=lambda c: c["number"])
    return [_channel_out(app, c, info=True) for c in chans]


def _check_number(app, ch):
    clash = next((c for c in app.cfg.data["channels"] if c["number"] == ch["number"] and c["id"] != ch["id"]), None)
    if clash:
        raise HTTPException(400, f"Channel number {ch['number']} is already used by {clash['name']}")


@router.post("/channels")
async def create_channel(body: dict, app=Depends(signed_in)):
    body = {**body, "id": ""}
    body.setdefault("number", next_free_number(app.cfg.data["channels"]))
    body.setdefault("commercials", {"enabled": bool(app.catalog.filler)})
    ch = normalize_channel(body)
    _check_number(app, ch)
    app.cfg.data["channels"].append(ch)
    app.cfg.save()
    _build_soon(app, [ch])
    return _channel_out(app, ch, info=True)


@router.get("/channels/{cid}")
async def get_channel(cid: str, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    return _channel_out(app, ch, info=True)


@router.put("/channels/{cid}")
async def update_channel(cid: str, body: dict, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    merged = normalize_channel({**ch, **body, "id": cid, "seed": ch["seed"], "auto_key": ch.get("auto_key", "")})
    _check_number(app, merged)
    idx = app.cfg.data["channels"].index(ch)
    app.cfg.data["channels"][idx] = merged
    app.cfg.save()
    if not merged["enabled"]:
        await app.streams.stop_channel(cid)
    _build_soon(app, [merged])
    return _channel_out(app, merged, info=True)


@router.post("/channels/{cid}/reshuffle")
async def reshuffle_channel(cid: str, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    ch["seed"] = random.randint(1, 2**31)
    app.cfg.save()
    _build_soon(app, [ch])
    return {"ok": True}


@router.delete("/channels/{cid}")
async def delete_channel(cid: str, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    _remove_channel(app, ch)
    await app.streams.stop_channel(cid)
    app.cfg.save()
    return {"ok": True}


def _remove_channel(app, ch):
    app.cfg.data["channels"].remove(ch)
    app.schedules.remove(ch["id"])
    key = ch.get("auto_key")
    if key and key not in app.cfg.data["auto"]["dismissed"]:
        app.cfg.data["auto"]["dismissed"].append(key)  # so it isn't added back automatically


@router.post("/channels/missing")
async def channel_missing(body: dict, app=Depends(signed_in)):
    """For a Nick or Disney channel (being edited): the network's best-known shows by decade, and which
    you have, which are on the channel, and which to get."""
    ch = normalize_channel(body)
    keys = recommend_mod.channel_networks(ch)
    if not keys:
        return {"lists": []}
    on = {p["show"] for p in channels_mod.resolve(ch, app.catalog, app.cfg.data["holidays"]) if p["kind"] == "show"}
    return {"lists": [recommend_mod.report(app.catalog, k, on) for k in keys]}


@router.get("/missing/{key}.txt")
async def missing_text(key: str, app=Depends(signed_in)):
    if key not in recommend_mod.LISTS:
        raise HTTPException(404, "No list for that network")
    return PlainTextResponse(recommend_mod.need_text(app.catalog, key))


@router.get("/missing/{key}")
async def missing_list(key: str, app=Depends(signed_in)):
    if key not in recommend_mod.LISTS:
        raise HTTPException(404, "No list for that network")
    return recommend_mod.report(app.catalog, key)


@router.post("/channels/preview")
async def preview_channel(body: dict, app=Depends(signed_in)):
    return describe_content(normalize_channel(body), app.catalog, app.cfg.data["holidays"])


@router.get("/channels/{cid}/schedule")
async def channel_schedule(cid: str, hours: int = 12, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    p = await app.schedules.ensure(ch, time.time() + 6 * 3600)
    now = time.time()
    return [{k: b.get(k) for k in ("s", "e", "title", "sub", "sn", "en", "movie")}
            for b in p.blocks_between(now, now + min(hours, 72) * 3600)]



@router.get("/channels/{cid}/rundown")
async def channel_rundown(cid: str, hours: float = 3, start: float = 0, app=Depends(signed_in)):
    """Everything coming up, item by item: shows, idents, bumpers, commercials, and where the logo and
    "Up next" appear."""
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    now = time.time()
    return {"now": now, "items": await preview_mod.rundown(app, ch, start or now, hours)}


@router.post("/channels/{cid}/test")
async def channel_test_start(cid: str, body: dict | None = None, app=Depends(signed_in)):
    """Test mode: for a while the channel plays a minute or so of each show, so every bumper, break and
    "Up next" comes round within minutes, on the channel Plex already has. Then it's back to normal."""
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    if ch.get("plan"):
        raise HTTPException(400, "This channel follows a fixed historical schedule, so it can't be sped up. "
                                 "Use “Watch the next break” instead.")
    if (ch.get("quick") or {}).get("of") and not (ch.get("quick") or {}).get("until"):
        raise HTTPException(400, "This is already a test channel")
    minutes = max(5, min(int((body or {}).get("minutes") or 30), 180))
    ch["quick"] = {"of": cid, "key": ch.get("auto_key") or "", "part": 75, "until": time.time() + minutes * 60}
    app.cfg.save()
    await app.streams.stop_channel(cid)  # whoever's watching gets the test version when they tune back in
    await app.schedules.restart_now(ch)
    return {"ok": True, "until": ch["quick"]["until"], "number": ch["number"]}


@router.delete("/channels/{cid}/test")
async def channel_test_stop(cid: str, app=Depends(signed_in)):
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    if (ch.get("quick") or {}).get("until"):
        ch["quick"] = {}
        app.cfg.save()
        await app.streams.stop_channel(cid)
        await app.schedules.restart_now(ch)
    return {"ok": True}


@router.post("/channels/{cid}/watch")
async def channel_watch_preview(cid: str, body: dict, app=Depends(signed_in)):
    """Make a short video of the channel at any time, exactly as live TV will show it."""
    ch = app.channel(cid)
    if not ch:
        raise HTTPException(404, "No such channel")
    start = float(body.get("at") or 0) or time.time()
    length = float(body.get("length") or 75)
    if start < time.time() - 120:
        raise HTTPException(400, "That's already been on")
    if start > time.time() + 7 * 86400:
        raise HTTPException(400, "Pick a time within the next week")
    try:
        path = await preview_mod.render(app, ch, start, length)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"url": f"/api/previews/{os.path.basename(path)}", "at": start, "length": length}


@router.get("/previews/{name}")
async def preview_file(name: str, app=Depends(signed_in)):
    if not re.fullmatch(r"[\w.-]+\.mp4", name):
        raise HTTPException(404, "No such preview")
    path = preview_mod.PREVIEW_DIR / name
    if not path.is_file():
        raise HTTPException(404, "That preview has been cleared away; make it again")
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, max-age=3600"})


# ---- the test channel: any channel, minutes long, to check everything in Plex itself -------------

TEST_NAME = "Rerun Test"


def _test_channel(app) -> dict | None:
    return next((c for c in app.cfg.data["channels"] if c.get("quick")), None)


@router.get("/test-channel")
async def test_channel(app=Depends(signed_in)):
    ch = _test_channel(app)
    return {"channel": _channel_out(app, ch) if ch else None,
            "of": (ch.get("quick") or {}).get("of") if ch else None}


@router.post("/test-channel")
async def make_test_channel(body: dict, app=Depends(signed_in)):
    """A copy of a channel whose shows are cut to a minute or so each, so the logo, "Up next", bumpers,
    commercials and idents all come round within a few minutes, in Plex, exactly as they will for real."""
    from .images import logo_ref
    src = app.channel(str(body.get("of") or ""))
    if not src:
        raise HTTPException(404, "No such channel")
    if src.get("plan") and not src.get("rules"):
        raise HTTPException(400, "This channel follows a fixed historical schedule, so it can't be sped up. "
                                 "Use Preview on its page instead.")
    old = _test_channel(app)
    if old:
        _remove_channel(app, old)
        await app.streams.stop_channel(old["id"])
    chans = app.cfg.data["channels"]
    number = 999 if all(c["number"] != 999 for c in chans) else next_free_number(chans, 990)
    ch = normalize_channel({
        "number": number, "name": TEST_NAME, "group": "Testing", "enabled": True,
        "rules": src.get("rules") or [], "exclude": src.get("exclude") or [], "order": "shuffle",
        "slot_minutes": 0, "commercials": src.get("commercials") or {}, "season": src.get("season", ""),
        "holiday_mix": src.get("holiday_mix", True), "style": "plain",
        "logo": src.get("logo") or logo_ref(src, app.catalog),
        "quick": {"of": src["id"], "key": src.get("auto_key") or "", "part": body.get("part") or 0},
    })
    chans.append(ch)
    app.cfg.save()
    await app.schedules.ensure(ch, time.time() + 3 * 3600)
    plex, told = app.plex(), False
    if plex:
        try:
            told = await asyncio.wait_for(plex.reload_guide(), 20) > 0
        except Exception as e:
            log.info("Couldn't ask Plex to reload the guide (%s)", e.__class__.__name__)
    return {"channel": _channel_out(app, ch), "plex_reloaded": told}


@router.delete("/test-channel")
async def remove_test_channel(app=Depends(signed_in)):
    ch = _test_channel(app)
    if ch:
        _remove_channel(app, ch)
        await app.streams.stop_channel(ch["id"])
        app.cfg.save()
    return {"ok": True}

# ---- catalog, guide, status ---------------------------------------------------------------

@router.get("/catalog/facets")
async def catalog_facets(app=Depends(signed_in)):
    holidays = [{"key": k, "name": p["name"], "icon": p["icon"]} for k, p in seasons.PRESETS.items()]
    return {**app.catalog.facets(), "summary": app.catalog.summary(), "break_styles": BREAK_STYLES,
            "holidays": holidays}


@router.get("/logos")
async def logo_choices(app=Depends(signed_in)):
    """Official logos you can put on any channel."""
    names = sorted(set(TMDB_LOGOS) | set(WIKIPEDIA_ARTICLES), key=str.lower)
    return [{"name": n, "ref": network_logo(n), "url": f"/netlogo/{quote(n, safe='')}.png?v={LOGO_V}"} for n in names]


# ---- networks: pick which ones become channels ---------------------------------------------

def _network_channel(app, name: str):
    return next((c for c in app.cfg.data["channels"] if c.get("auto_key") == f"network:{name}"), None)


@router.get("/networks")
async def networks(app=Depends(signed_in)):
    d = app.cfg.data
    out = []
    for n in library_networks(app.catalog, d["auto"].get("min_shows", 2)):
        ch = _network_channel(app, n["name"])
        out.append({**n, "channel": ch["id"] if ch else "", "number": ch["number"] if ch else None,
                    "missing": recommend_mod.which(n["name"]),
                    "logo_url": f"/netlogo/{quote(n['name'], safe='')}.png?v={LOGO_V}",
                    "dismissed": f"network:{n['name']}" in d["auto"]["dismissed"]})
    return {"networks": out, "auto": d["auto"]["networks"], "min_shows": d["auto"].get("min_shows", 2)}


@router.post("/networks/{name}/channel")
async def network_on(name: str, app=Depends(signed_in)):
    d = app.cfg.data
    if _network_channel(app, name):
        return {"ok": True}
    net = next((n for n in library_networks(app.catalog, 1) if n["name"] == name), None)
    if not net:
        raise HTTPException(404, "That network isn't in your library")
    sugg = {"key": f"network:{name}", "name": name, "group": net["group"], "rules": network_rules(net, app.catalog),
            "number_start": net["number_start"], "logo": network_logo(name, app.catalog)}
    ch = channel_from_suggestion(sugg, d["channels"], bool(app.catalog.filler))
    d["channels"].append(ch)
    d["auto"]["dismissed"] = [k for k in d["auto"]["dismissed"] if k != sugg["key"]]
    app.cfg.save()
    _build_soon(app, [ch])
    return {"ok": True, "channel": ch["id"], "number": ch["number"]}


@router.delete("/networks/{name}/channel")
async def network_off(name: str, app=Depends(signed_in)):
    ch = _network_channel(app, name)
    key = f"network:{name}"
    if ch:
        _remove_channel(app, ch)
        await app.streams.stop_channel(ch["id"])
    elif key not in app.cfg.data["auto"]["dismissed"]:
        app.cfg.data["auto"]["dismissed"].append(key)
    app.cfg.save()
    return {"ok": True}


@router.post("/auto/restore")
async def auto_restore(app=Depends(signed_in)):
    app.cfg.data["auto"]["dismissed"] = []
    made = sync_auto(app.cfg.data, app.catalog)
    app.cfg.save()
    _build_soon(app, made)
    return {"created": len(made)}


# ---- holidays -----------------------------------------------------------------------------

@router.get("/holidays")
async def holidays(app=Depends(signed_in)):
    conf_all = app.cfg.data["holidays"]
    now = time.time()
    out = []
    for key, p in seasons.PRESETS.items():
        conf = conf_all.get(key) or seasons.DEFAULT_HOLIDAYS[key]
        found = seasons.matches(app.catalog, key, conf)
        ch = next((c for c in app.cfg.data["channels"] if c.get("season") == key and c.get("auto_key") != XMAS_MUSIC), None)
        mine = [{"id": c["id"], "name": c["name"], "number": c["number"], "kind": _holiday_kind(c)}
                for c in app.cfg.data["channels"] if c.get("season") == key and c.get("auto_key") != XMAS_MUSIC]
        samples = sorted({app.catalog.items[e]["title"] for e in list(found["episodes"])[:40] if e in app.catalog.items})
        samples += sorted(app.catalog.movies[m]["title"] for m in list(found["movies"])[:10])
        out.append({
            "key": key, "name": p["name"], "icon": p["icon"], "enabled": conf.get("enabled", True),
            "start": conf.get("start"), "end": conf.get("end"), "mix": conf.get("mix", True),
            "words": conf.get("words", []), "default_start": p["start"], "default_end": p["end"],
            "when": f"{seasons.friendly_date(conf.get('start', ''))} – {seasons.friendly_date(conf.get('end', ''))}",
            "episodes": len(found["episodes"]), "movies": len(found["movies"]), "samples": samples[:12],
            "on_now": seasons.in_window(conf, now), "channel": ch["id"] if ch else "", "channels": mine,
            "logo_url": f"/holidaylogo/{key}.png?v={LOGO_V}",
            "starts_in": 0 if seasons.in_window(conf, now) else (seasons.next_start(conf, now) or now + 400 * 86400) - now,
        })
    out.sort(key=lambda x: (not x["enabled"], x["starts_in"]))  # what's on now, then what's coming up next
    return {"holidays": out, "festive_logos": app.cfg.data.get("festive_logos", False)}


@router.put("/holidays/{key}")
async def holiday_update(key: str, body: dict, app=Depends(signed_in)):
    if key not in seasons.PRESETS:
        raise HTTPException(404, "No such holiday")
    conf = app.cfg.data["holidays"].setdefault(key, dict(seasons.DEFAULT_HOLIDAYS[key]))
    for field in ("start", "end"):
        if field in body:
            if not seasons.valid_date(str(body[field])):
                raise HTTPException(400, "Dates look like 12-01 (month-day)")
            conf[field] = str(body[field])
    if "enabled" in body:
        conf["enabled"] = bool(body["enabled"])
    if "mix" in body:
        conf["mix"] = bool(body["mix"])
    if "words" in body:
        conf["words"] = [str(w).strip()[:40] for w in body["words"] or [] if str(w).strip()][:40]
    app.cfg.save()
    return {"ok": True}


def _holiday_kind(ch: dict) -> str:
    """ "tv", "movies" or "both" — what a holiday channel plays."""
    kinds = {r.get("media") for r in ch.get("rules", []) if r.get("type") == "holiday"}
    return "tv" if kinds == {"episodes"} else "movies" if kinds == {"movies"} else "both"


@router.post("/holidays/{key}/channel")
async def holiday_channel(key: str, body: dict | None = None, app=Depends(signed_in)):
    """A holiday channel: "tv" (episodes only), "movies" (movies only) or "both"."""
    if key not in seasons.PRESETS:
        raise HTTPException(404, "No such holiday")
    kind = (body or {}).get("kind", "both")
    if kind not in ("tv", "movies", "both"):
        raise HTTPException(400, "kind is tv, movies or both")
    d = app.cfg.data
    existing = next((c for c in d["channels"] if c.get("season") == key and c.get("auto_key") != XMAS_MUSIC and _holiday_kind(c) == kind), None)
    if existing:
        return {"ok": True, "channel": existing["id"], "number": existing["number"]}
    p = seasons.PRESETS[key]
    name = {"tv": f"{p['name']} TV", "movies": f"{p['name']} Movies"}.get(
        kind, HOLIDAY_CHANNEL_NAMES.get(key, f"{p['name']} TV"))
    rule = {"type": "holiday", "key": key, **({"media": "episodes"} if kind == "tv" else
                                              {"media": "movies"} if kind == "movies" else {})}
    sugg = {"key": f"holiday:{key}" + ("" if kind == "both" else f":{kind}"), "name": name, "group": "Holidays",
            "rules": [rule], "number_start": HOLIDAY_START, "season": key}
    ch = channel_from_suggestion(sugg, d["channels"], bool(app.catalog.filler))
    d["channels"].append(ch)
    d["auto"]["dismissed"] = [k for k in d["auto"]["dismissed"] if k != sugg["key"]]
    app.cfg.save()
    _build_soon(app, [ch])
    return {"ok": True, "channel": ch["id"], "number": ch["number"]}


# ---- ABC Family's 25 Days of Christmas, and the 2000s Christmas channel ----------------------

def _plan_channel(app) -> dict | None:
    return xmascheck.plan_channel(app)


def _year(year) -> int:
    y = int(year or 2008)
    if y not in xmasdata.SCHEDULES:
        raise HTTPException(400, f"Rerun has the 25 Days schedule for {', '.join(map(str, xmasdata.SCHEDULES))}")
    return y


@router.get("/25days")
async def twentyfive(year: int = 0, app=Depends(signed_in)):
    ch = _plan_channel(app)
    year = _year(year or (ch["plan"]["year"] if ch else 2008))
    wants = xmas.plan_wants(app.catalog, year)
    now = time.time()
    season = time.localtime(now).tm_year
    slots = xmas.plan_slots(year, season)
    on_now = next((s for s in slots if s["s"] <= now < s["e"]), None)
    up_next = next((s for s in slots if s["s"] > now), None)
    days = {}
    for d, lst in sorted(xmasdata.SCHEDULES[year].items()):
        days[d] = [{"start": s, "end": e, "key": k, "title": xmasdata.TITLES[k][0]} for s, e, k in lst]
    return {
        "years": list(xmasdata.SCHEDULES), "year": year, "source": xmasdata.SOURCES.get(year, ""),
        "wants": wants, "have": sum(1 for w in wants if w["have"]), "total": len(wants),
        "days": days, "scanned_at": app.catalog.scanned_at, "scan": app.scanner.progress,
        "channel": {"id": ch["id"], "number": ch["number"], "name": ch["name"], "year": ch["plan"]["year"],
                    "stand_ins": ch["plan"].get("stand_ins", True), "exact_breaks": ch["plan"].get("exact_breaks", True)}
        if ch else None,
        "on_now": {"title": xmasdata.TITLES[on_now["key"]][0], "e": on_now["e"]} if on_now else None,
        "up_next": {"title": xmasdata.TITLES[up_next["key"]][0], "s": up_next["s"]} if up_next else None,
        "finder": app.finder.summary_25days(),
    }


@router.get("/25days/need.txt")
async def twentyfive_need(year: int = 2008, app=Depends(signed_in)):
    """The titles you still need, as a plain list to copy or print."""
    year = _year(year)
    need = [w for w in xmas.plan_wants(app.catalog, year) if not w["have"]]
    lines = [f"ABC Family's 25 Days of Christmas {year} — {len(need)} titles to get", ""]
    for kind, label in (("movie", "Movies"), ("special", "TV specials")):
        group = [w for w in need if w["kind"] == kind]
        if group:
            lines.append(f"{label}:")
            lines += [f"  {w['title']} ({w['year']})" + (f" — airs {w['airings']} times" if w["airings"] > 1 else "")
                      for w in sorted(group, key=lambda w: w["title"].lower())]
            lines.append("")
    return PlainTextResponse("\n".join(lines))


@router.get("/25days/check")
async def twentyfive_check(year: int = 2008, app=Depends(signed_in)):
    """Is Christmas ready? Every title, the planned guide against the timetable, and what counts as Christmas."""
    for c in list(app.cfg.data["channels"]):  # the newest plan, all the way to the end of the guide
        if (c.get("season") == "christmas" or c.get("plan")) and c.get("enabled", True):
            await app.schedules.ensure(c)
    r = await asyncio.to_thread(xmascheck.check, app, _year(year))
    return {**r, "text": xmascheck.as_text(r)}


@router.get("/christmas/looks")
async def christmas_looks(app=Depends(signed_in)):
    """The Christmas channel's looks, and which of them take turns."""
    from . import xmaslook, xmasstyles
    on = xmaslook.turns(app.cfg.data)
    return {"looks": [{"key": k, "label": s.label, "on": k in on} for k, s in xmasstyles.STYLES.items()]}


@router.put("/christmas/looks/{key}")
async def christmas_look_turn(key: str, body: dict, app=Depends(signed_in)):
    from . import xmaslook, xmasstyles
    if key not in xmasstyles.STYLES:
        raise HTTPException(404, "No such look")
    on = [k for k in xmasstyles.STYLES if (bool(body.get("on")) if k == key else k in xmaslook.turns(app.cfg.data))]
    if not on:
        raise HTTPException(400, "Leave at least one on")
    app.cfg.data["xmas_styles"] = on
    app.cfg.save()
    return {"ok": True}


@router.get("/christmas/looks/{key}.jpg")
async def christmas_look(key: str, photo: str = "", app=Depends(signed_in)):
    """One of the looks, as it is on the air today."""
    from . import xmaslook, xmasstyles
    if key not in xmasstyles.STYLES:
        raise HTTPException(404)
    sp = xmaslook.spec("How the Grinch Stole Christmas", "", 720, time.time(), style=key, photo=photo)
    png = await xmaslook.make_still(sp, app.ffmpeg.ffmpeg)
    if not png:
        raise HTTPException(503, "It couldn't be drawn")

    def lay() -> bytes:
        import io
        from PIL import Image
        strip = Image.open(png).convert("RGBA")
        pic = Image.new("RGBA", strip.size, (70, 60, 52, 255))
        pic.alpha_composite(strip)
        buf = io.BytesIO()
        pic.convert("RGB").crop((0, 40, strip.width, strip.height)).save(buf, "JPEG", quality=88)
        return buf.getvalue()
    return Response(await asyncio.to_thread(lay), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/christmas/photos")
async def christmas_photos(app=Depends(signed_in)):
    """Your photographs of lights, for the Christmas channel's "Up next"."""
    from . import xmaskit
    return {"photos": [{"name": f.name, "v": int(f.stat().st_mtime)} for f in xmaskit.photos()]}


@router.post("/christmas/photos")
async def christmas_photo_add(request: Request, name: str = "", app=Depends(signed_in)):
    from . import xmaskit
    data = await request.body()
    if len(data) > 25_000_000:
        raise HTTPException(400, "That picture is too big (25 MB at most)")
    if len(xmaskit.photos()) >= 40:
        raise HTTPException(400, "That's 40 pictures. Remove one first.")
    try:
        return {"file": await asyncio.to_thread(xmaskit.add_photo, data, name)}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/christmas/photos/{name}")
async def christmas_photo_remove(name: str, app=Depends(signed_in)):
    from . import xmaskit
    try:
        xmaskit.remove_photo(name)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


@router.get("/christmas/photos/{name}")
async def christmas_photo(name: str, app=Depends(signed_in)):
    from . import xmaskit
    f = next((f for f in xmaskit.photos() if f.name == name), None)
    if f is None:
        raise HTTPException(404)

    def small() -> bytes:
        import io
        from PIL import Image
        im = Image.open(f).convert("RGB")
        im.thumbnail((360, 360))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=84)
        return buf.getvalue()
    return Response(await asyncio.to_thread(small), media_type="image/jpeg", headers={"Cache-Control": "no-cache"})


def _cutout_titles(app) -> list[str]:
    """What a Christmas picture could be for: every show, and the movies a Christmas channel can have on."""
    movies = {r["title"] for r in seasons.review(app.catalog, app.cfg.data["holidays"].get("christmas") or {}) if r["movie"]}
    return sorted({s["title"] for s in app.catalog.shows.values()} | movies, key=str.lower)


def _cutout_for(app, name: str, show: str) -> str:
    """Which of them a picture's for: the one that was picked, or by the file's name."""
    from . import xmaskit
    titles = [x["title"] for x in [*app.catalog.shows.values(), *app.catalog.movies.values()]]
    return show if show in titles else xmaskit.show_named(name, titles)


@router.get("/christmas/cutouts")
async def christmas_cutouts(app=Depends(signed_in)):
    """The Christmas pictures of shows' characters, and the shows there could be some for."""
    from . import xmaskit
    return {"cutouts": xmaskit.cutouts(), "shows": _cutout_titles(app)}


@router.post("/christmas/cutouts")
async def christmas_cutout_add(request: Request, name: str = "", show: str = "", app=Depends(signed_in)):
    from . import xmaskit
    title = _cutout_for(app, name, show)
    if not title:
        raise HTTPException(400, "Which show or movie is it? Pick one, or name the file after it (“SpongeBob SquarePants Christmas.png”).")
    data = await request.body()
    if len(data) > 15_000_000:
        raise HTTPException(400, "That picture is too big (15 MB at most)")
    try:
        return {"file": await asyncio.to_thread(xmaskit.add_cutout, data, title), "show": title}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/christmas/cutouts/{name}")
async def christmas_cutout_remove(name: str, app=Depends(signed_in)):
    from . import xmaskit
    try:
        xmaskit.remove_cutout(name)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


@router.get("/christmas/titles")
async def christmas_titles(app=Depends(signed_in)):
    """Everything that might be Christmas, why, and what you said."""
    rows = seasons.review(app.catalog, app.cfg.data["holidays"].get("christmas") or {})
    rows.sort(key=lambda r: (r["movie"], r["show"].lower(), r["title"].lower()))
    for r in rows:
        r["ear"], r["ear_note"] = app.ears.note(r["id"])
    return {"titles": rows, "ears": _ears(app)}


def _ears(app) -> dict:
    return {"available": listen_available(), "left": len(app.ears.todo()), "total": len(app.ears.titles()),
            "progress": app.ears.progress}


@router.get("/christmas/listen")
async def christmas_ears(app=Depends(signed_in)):
    return _ears(app)


@router.post("/christmas/listen")
async def christmas_listen(body: dict | None = None, app=Depends(signed_in)):
    """Listen to the Christmas titles not heard yet; {"stop": true} stops."""
    if (body or {}).get("stop"):
        app.ears.stop = True
    else:
        try:
            app.ears.start()
        except RuntimeError as e:
            raise HTTPException(400, str(e))
    return _ears(app)


@router.put("/christmas/titles/{item}")
async def christmas_say(item: str, body: dict, app=Depends(signed_in)):
    """Your say on one title: "yes" it's Christmas, "no" it isn't, "" for Rerun's own verdict."""
    said = str(body.get("say") or "")
    if said not in ("", "yes", "no"):
        raise HTTPException(400, "Say yes, no or nothing")
    if item not in app.catalog.items:
        raise HTTPException(404, "That's not in your library any more")
    for k in ("yes", "no"):
        seasons.xmas_says[k].discard(item)
    if said:
        seasons.xmas_says[said].add(item)
    app.cfg.data["xmas_says"] = {k: sorted(v) for k, v in seasons.xmas_says.items()}
    app.cfg.save()
    asyncio.create_task(app.schedules.replan_christmas())
    return {"ok": True}


@router.post("/25days/channel")
async def twentyfive_channel(body: dict | None = None, app=Depends(signed_in)):
    """Make (or update) the 25 Days of Christmas channel."""
    body = body or {}
    year = _year(body.get("year"))
    plan = {"name": "abcfamily25", "year": year, "stand_ins": bool(body.get("stand_ins", True)),
            "exact_breaks": bool(body.get("exact_breaks", True))}
    d = app.cfg.data
    ch = _plan_channel(app)
    if ch:
        merged = normalize_channel({**ch, "plan": plan})
        d["channels"][d["channels"].index(ch)] = merged
        app.cfg.save()
        _build_soon(app, [merged])
        return {"ok": True, "channel": merged["id"], "number": merged["number"]}
    # Between listings ABC Family ran its regular shows: yours if you have them, else Christmas episodes.
    rules = [{"type": "filter", "media": "shows", "networks": ["ABC Family", "Fox Family", "Freeform"]},
             {"type": "holiday", "key": "christmas", "media": "episodes"}]
    sugg = {"key": "plan:abcfamily25", "name": "ABC Family 25 Days of Christmas", "group": "Holidays",
            "rules": rules, "number_start": HOLIDAY_START, "season": "christmas",
            "logo": network_logo("ABC Family", app.catalog)}
    ch = channel_from_suggestion(sugg, d["channels"], bool(app.catalog.filler))
    ch = normalize_channel({**ch, "plan": plan})
    d["channels"].append(ch)
    d["auto"]["dismissed"] = [k for k in d["auto"]["dismissed"] if k != sugg["key"]]
    app.cfg.save()
    _build_soon(app, [ch])
    return {"ok": True, "channel": ch["id"], "number": ch["number"]}


@router.post("/25days/finder")
async def twentyfive_finder(body: dict | None = None, app=Depends(signed_in)):
    body = body or {}
    try:
        gb = min(max(float(body.get("budget_gb", 4)), 0.2), 50)
        app.finder.start_25days(_year(body.get("year")), int(gb * 1e9), int(body.get("min_height") or 0),
                                bool(body.get("nearby", True)), bool(body.get("youtube", True)))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return app.finder.summary_25days()


# ---- classic channel lineups (Boomerang) ---------------------------------------------------

def _lineup(key: str) -> dict:
    if key not in lineups_mod.LINEUPS:
        raise HTTPException(404, "No such channel lineup")
    return lineups_mod.LINEUPS[key]


def _lineup_channel(app, key: str) -> dict | None:
    return next((c for c in app.cfg.data["channels"] if c.get("auto_key") == f"lineup:{key}"), None)


@router.get("/lineups")
async def lineups_list(app=Depends(signed_in)):
    out = []
    for key, ln in lineups_mod.LINEUPS.items():
        w = lineups_mod.wants(app.catalog, key)
        ch = _lineup_channel(app, key)
        out.append({"key": key, "name": ln["name"], "years": ln["years"], "about": ln["about"],
                    "have": sum(1 for x in w if x["have"]), "total": len(w),
                    "logo_url": f"/netlogo/{quote(ln['network'])}.png",
                    "channel": {"id": ch["id"], "number": ch["number"]} if ch else None})
    return {"lineups": out}


@router.get("/lineups/{key}")
async def lineup(key: str, app=Depends(signed_in)):
    ln = _lineup(key)
    w = lineups_mod.wants(app.catalog, key)
    ch = _lineup_channel(app, key)
    tag = ln["ads"]
    ads = [f for f in app.catalog.all_filler() if tag in (f.get("tags") or []) and not f.get("dup")]
    return {"key": key, "name": ln["name"], "years": ln["years"], "about": ln["about"], "wants": w,
            "have": sum(1 for x in w if x["have"]), "total": len(w),
            "staples": {"have": sum(1 for x in w if x["have"] and x["tier"] == "staple"),
                        "total": sum(1 for x in w if x["tier"] == "staple")},
            "logo_url": f"/netlogo/{quote(ln['network'])}.png",
            "commercials": sum(1 for f in ads if "bumper" not in f["tags"]),
            "bumpers": sum(1 for f in ads if "bumper" in f["tags"]),
            "channel": {"id": ch["id"], "number": ch["number"], "name": ch["name"]} if ch else None,
            "scanned_at": app.catalog.scanned_at, "scan": app.scanner.progress, "finder": app.finder.progress}


@router.get("/lineups/{key}/need.txt")
async def lineup_need(key: str, app=Depends(signed_in)):
    ln = _lineup(key)
    need = [w for w in lineups_mod.wants(app.catalog, key) if not w["have"]]
    lines = [f"{ln['name']} ({ln['years']}) — {len(need)} shows to get", ""]
    for tier, label in (("staple", "Aired all the time"), ("regular", "Aired often"), ("occasional", "Aired now and then")):
        group = [w for w in need if w["tier"] == tier]
        if group:
            lines.append(f"{label}:")
            lines += [f"  {w['title']} ({w['year']})" for w in sorted(group, key=lambda w: w["title"].lower())]
            lines.append("")
    return PlainTextResponse("\n".join(lines))


@router.post("/lineups/{key}/channel")
async def lineup_channel(key: str, app=Depends(signed_in)):
    ln = _lineup(key)
    d = app.cfg.data
    ch = _lineup_channel(app, key)
    if ch:
        return {"ok": True, "channel": ch["id"], "number": ch["number"]}
    _fam, category = family_for(ln["network"])
    group, start = CATEGORIES.get(category, CATEGORIES["other"])
    sugg = {"key": f"lineup:{key}", "name": ln["name"], "group": group, "rules": [{"type": "lineup", "key": key}],
            "number_start": start, "logo": network_logo(ln["network"], app.catalog)}
    ch = channel_from_suggestion(sugg, d["channels"], bool(app.catalog.filler))
    d["channels"].append(ch)
    d["auto"]["dismissed"] = [k for k in d["auto"]["dismissed"] if k != sugg["key"]]
    app.cfg.save()
    _build_soon(app, [ch])
    return {"ok": True, "channel": ch["id"], "number": ch["number"]}


@router.post("/lineups/{key}/finder")
async def lineup_finder(key: str, body: dict | None = None, app=Depends(signed_in)):
    """Bumpers, idents and commercials for a classic channel (Boomerang's own)."""
    ln = _lineup(key)
    body = body or {}
    try:
        gb = min(max(float(body.get("budget_gb", 3)), 0.2), 50)
        app.finder.start([ln["ads"]], ["2000s"], int(gb * 1e9), ["christmas"] if body.get("christmas") else [],
                         int(body.get("min_height") or 0), True)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


def _xmas_ad_count(app) -> int:
    heard = app.listener.heard if getattr(app, "listener", None) else {}
    return sum(1 for f in app.catalog.all_filler() if "bumper" not in (f.get("tags") or []) and not f.get("dup") and "christmas" in clip_holidays(f, heard)
               and f["id"] not in channels_mod.hidden_filler and f["id"] not in channels_mod.show_pieces)


@router.get("/christmas")
async def christmas(app=Depends(signed_in)):
    """The 2000s Christmas essentials (have / need) and the Christmas channels' style."""
    ess = xmas.essentials(app.catalog)
    chans = [{"id": c["id"], "name": c["name"], "number": c["number"], "style": channels_mod.christmas_style(c),
              "xlook": c.get("xlook", True)}
             for c in app.cfg.data["channels"] if c.get("season") == "christmas" and not c.get("plan") and c.get("auto_key") != XMAS_MUSIC]
    return {"essentials": ess, "have": sum(1 for e in ess if e["have"]), "total": len(ess), "channels": chans,
            "has_story": bool(xmas.christmas_story(app.catalog)), "ads": await asyncio.to_thread(_xmas_ad_count, app), "ads_enough": XMAS_ADS,
            "dayparts": [{"from": a % 24, "to": b % 24, "name": n} for a, b, n, _m in xmas.DAYPARTS]}


# ---- the Christmas music channel (xmasmusic.py) -----------------------------------------------

@router.get("/christmas/music")
async def xmas_music(app=Depends(signed_in)):
    ch = next((c for c in app.cfg.data["channels"] if c.get("auto_key") == XMAS_MUSIC), None)
    n = sum(1 for v in app.catalog.all_music_videos() if "christmas" in (v.get("tags") or []))
    return {**await asyncio.to_thread(app.xmas_music.summary), "channel": {"number": ch["number"], "id": ch["id"]} if ch else None, "ready": n}


@router.get("/christmas/music/playlists")
async def xmas_music_playlists(again: bool = False, app=Depends(signed_in)):
    try:
        return {"folders": await app.xmas_music.folders(again), "playlists": await app.xmas_music.playlists()}
    except Exception as e:
        raise HTTPException(502, f"Plex didn't answer: {e}")


@router.post("/christmas/music/look")
async def xmas_music_look(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.start(str(body.get("playlist") or ""), str(body.get("title") or "")[:120])
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/download")
async def xmas_music_download(body: dict, app=Depends(signed_in)):
    try:
        mine = app.xmas_music.mine()
        gb = min(max(float(body.get("budget_gb") or 5), 0.2), 200)
        keys, again = [k for k in map(str, body.get("keys") or []) if k in mine], bool(body.get("again"))
        app.music.start_download([k for k in keys if app.xmas_music.lower(mine[k])] if again else keys, int(gb * 1e9), again)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/fireside")
async def xmas_music_fireside(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.start_fireside([str(k) for k in body.get("keys") or []])
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/christmas/music/behind")
async def xmas_music_behind(app=Depends(signed_in)):
    return await asyncio.to_thread(app.xmas_music.behind)


@router.post("/christmas/music/behind")
async def xmas_music_behind_add(body: dict, app=Depends(signed_in)):
    """A real artist's video to go behind the songs (from before there was AI video, unless you say you don't mind)."""
    try:
        urls = [str(u) for u in body.get("urls") or [] if u][:60] or [str(body.get("url") or "")]
        app.xmas_music.start_backgrounds(urls, bool(body.get("newer")))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/christmas/music/thumb/{name}.jpg")
async def xmas_music_thumb(name: str, app=Depends(signed_in)):
    """What one of the backgrounds looks like."""
    f = await app.xmas_music.thumb(name)
    if not f:
        raise HTTPException(404)
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.put("/christmas/music/behind/{name}")
async def xmas_music_behind_set(name: str, body: dict, app=Depends(signed_in)):
    b = app.xmas_music.behind()
    if name not in [x["key"] for x in b["built_in"]] + [x["id"] for x in b["yours"]]:
        raise HTTPException(404, "No such background")
    app.xmas_music.set_scene(name, bool(body.get("on")))
    return {"ok": True}


@router.delete("/christmas/music/behind/{name}")
async def xmas_music_behind_remove(name: str, app=Depends(signed_in)):
    try:
        app.xmas_music.remove_background(name)
    except LookupError as e:
        raise HTTPException(404, str(e))
    return {"ok": True}


@router.post("/christmas/music/off")
async def xmas_music_off(body: dict, app=Depends(signed_in)):
    mine = app.xmas_music.mine()
    app.music.set_off([k for k in map(str, body.get("keys") or []) if k in mine], bool(body.get("off", True)))
    return {"ok": True}


@router.put("/christmas/music/quality")
async def xmas_music_quality(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.set_height(int(body.get("height") or 0))
    except (ValueError, TypeError):
        raise HTTPException(400, "Choose 480p, 720p or 1080p")
    return {"ok": True}


@router.post("/christmas/music/video")
async def xmas_music_video(body: dict, app=Depends(signed_in)):
    """A link to a song's video, or links to new ones."""
    try:
        app.xmas_music.start_videos([str(x) for x in body.get("links") or []][:100], str(body.get("key") or ""))
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/upload")
async def xmas_music_upload(request: Request, name: str = "", key: str = "", app=Depends(signed_in)):
    """A video file of your own. It's written straight to disk as it comes: it can be bigger than the memory there is."""
    from . import music, xmasmusic
    if os.path.splitext(name)[1].lower() not in xmasmusic.FILES:
        raise HTTPException(400, "That isn't a video file Rerun can play. Use an MP4, MKV, WebM, MOV or AVI.")
    size = int(request.headers.get("content-length") or 0)
    if size > xmasmusic.BIGGEST:
        raise HTTPException(400, "That file is too big (4 GB at most)")
    up = music.OWN / "_up"
    up.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(up).free - size < music.KEEP_FREE:
        raise HTTPException(400, "There isn't room for it: Rerun leaves 10 GB of the disk free")
    part = up / f"{secrets.token_hex(8)}{os.path.splitext(name)[1].lower()}"
    try:
        n = 0
        with open(part, "wb") as f:
            async for chunk in request.stream():
                n += len(chunk)
                if n > xmasmusic.BIGGEST:
                    raise HTTPException(400, "That file is too big (4 GB at most)")
                await asyncio.to_thread(f.write, chunk)
        try:
            k = await app.xmas_music.add_file(name, part, key)
        except ValueError as e:
            raise HTTPException(400, str(e))
        r = app.music.index[k]
        return {"ok": True, "key": k, "artist": r["artist"], "title": r["title"]}
    finally:
        part.unlink(missing_ok=True)


@router.post("/christmas/music/sync")
async def xmas_music_sync(body: dict, app=Depends(signed_in)):
    """Line videos up with your own copies of the songs (or cut one where you say)."""
    try:
        at, to = body.get("at"), body.get("to")
        app.xmas_music.start_sync([str(k) for k in body.get("keys") or []], None if at is None else float(at), None if to is None else float(to), bool(body.get("sound", True)))
    except (ValueError, TypeError, RuntimeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/unsync")
async def xmas_music_unsync(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.unsync(str(body.get("key") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/christmas/music/watch")
async def xmas_music_watch(key: str, now: bool = False, app=Depends(signed_in)):
    """A song's video, to look at on the page: as it came, or (`now`) as it's on the air."""
    from . import music
    r = app.xmas_music.mine().get(key)
    f = r and ((music.OWN / r["file"]) if now and r.get("file") else app.xmas_music.original(r))
    if not f or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="video/webm" if f.suffix == ".webm" else "video/mp4", headers={"Cache-Control": "no-store"})


@router.post("/christmas/music/rename")
async def xmas_music_rename(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.rename(str(body.get("key") or ""), str(body.get("artist") or ""), str(body.get("title") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/remove")
async def xmas_music_remove(body: dict, app=Depends(signed_in)):
    try:
        app.xmas_music.remove(str(body.get("key") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/christmas/music/channel")
async def xmas_music_channel(app=Depends(signed_in)):
    """Make the channel, or say which one it is."""
    d = app.cfg.data
    ch = next((c for c in d["channels"] if c.get("auto_key") == XMAS_MUSIC), None)
    if not ch:
        sugg = next((s for s in _suggest(app) if s["key"] == XMAS_MUSIC), None)
        if not sugg:
            raise HTTPException(400, "It needs at least 8 songs first: download their videos, or play them by the fire")
        ch = channel_from_suggestion(sugg, d["channels"], False)  # (no commercials over carols; turn them on if you like)
        d["channels"].append(ch)
        d["auto"]["dismissed"] = [k for k in d["auto"]["dismissed"] if k != XMAS_MUSIC]
        app.cfg.save()
        _build_soon(app, [ch])
    return {"ok": True, "channel": ch["id"], "number": ch["number"]}


@router.get("/catalog/search")
async def catalog_search(q: str = "", app=Depends(signed_in)):
    q = q.strip().lower()
    if len(q) < 2:
        return {"shows": [], "movies": []}
    shows = [{"id": s["id"], "title": s["title"], "year": s.get("year"), "network": s.get("network"),
              "episodes": len(app.catalog.episodes.get(s["id"], []))}
             for s in app.catalog.shows.values() if q in s["title"].lower()]
    movies = [{"id": m["id"], "title": m["title"], "year": m.get("year")}
              for m in app.catalog.movies.values() if q in m["title"].lower()]
    return {"shows": sorted(shows, key=lambda x: x["title"])[:40], "movies": sorted(movies, key=lambda x: x["title"])[:40]}


@router.get("/catalog/names")
async def catalog_names(ids: str = "", app=Depends(signed_in)):
    out = {}
    for i in ids.split(",")[:500]:
        x = app.catalog.shows.get(i) or app.catalog.movies.get(i)
        if x:
            out[i] = x["title"]
    return out


@router.get("/guide")
async def guide(hours: int = 6, app=Depends(signed_in)):
    now = time.time()
    start = now - (now % 1800)
    end = start + max(1, min(hours, 24)) * 3600
    out = []
    for ch in sorted(app.cfg.data["channels"], key=lambda c: c["number"]):
        if not ch.get("enabled", True):
            continue
        p = app.schedules.get(ch["id"])
        out.append({"id": ch["id"], "number": ch["number"], "name": ch["name"],
                    "blocks": [{**{k: b.get(k) for k in ("s", "e", "title", "sub", "movie")},
                                "card": not b.get("cats") and not b.get("img")}  # "returns December 1" and the like
                               for b in p.blocks_between(start, end)]})
    return {"start": start, "end": end, "channels": out}


def _lan_ip() -> str | None:
    """This machine's address on the home network (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.254.254.254", 1))
        ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        s.close()


@router.get("/connect")
async def connect_info(request: Request, app=Depends(signed_in)):
    base = _base_url(request)
    note = ""
    host = request.url.hostname or ""
    if host in ("localhost", "127.0.0.1", "::1"):
        lan = _lan_ip()
        if lan:
            base = f"{request.url.scheme}://{lan}:{app.port}"
            note = (f"You opened Rerun on the server itself, so these addresses use the server's network address "
                    f"({lan}). If Plex can't reach it, try 127.0.0.1:{app.port} instead.")
    return {"base": base, "tuner": base, "xmltv": f"{base}/xmltv.xml", "m3u": f"{base}/iptv.m3u", "note": note,
            "channels": len([c for c in app.cfg.data["channels"] if c.get("enabled", True)])}


# ---- the Commercials page ------------------------------------------------------------------

def _ad_source(app, f: dict) -> str:
    path = os.path.realpath(f.get("file") or "")
    own = os.path.realpath(str(OWN_COMMERCIALS))
    if path.startswith(own + os.sep):
        return "found"
    return "folder" if f.get("file") else "plex"


@router.get("/commercials")
async def commercials_list(app=Depends(signed_in)):
    hidden = set(app.cfg.data.get("hidden_filler") or [])
    show = channels_mod.show_pieces  # pieces of shows Rerun keeps off the air (see listen.show_piece)
    items = [{"id": f["id"], "title": f.get("title", ""), "dur": round(f["dur"], 1),
              "tags": f.get("tags", []), "source": _ad_source(app, f), "hidden": f["id"] in hidden or f["id"] in show,
              "show_piece": f["id"] in show and f["id"] not in hidden,
              "h": int(f.get("h") or 0), "q": f.get("q") or None,
              "kind": listen_mod.KIND_LABELS.get((app.listener.heard.get(f["id"]) or {}).get("cat", ""), ""),
              "about": (app.listener.heard.get(f["id"]) or {}).get("shows") or []}
             for f in app.catalog.all_filler() if not f.get("dup")]  # a better copy of a duplicate airs
    items.sort(key=lambda x: (x["title"].lower(), x["id"]))
    tags = Counter(t for x in items for t in x["tags"])
    on_air = [x for x in items if not x["hidden"]]
    return {"items": items, "tags": [{"name": k, "count": n} for k, n in tags.most_common()],
            "hidden": len(hidden & {x["id"] for x in items}), "labels": _tag_labels(tags),
            "show_pieces": sum(1 for x in items if x["show_piece"]),
            "groups": {"network": [k for k in archive_mod.PROFILES if k in tags] + (["25days"] if "25days" in tags else []),
                       "era": [e for e in archive_mod.ERAS if e in tags],
                       "season": [s for s in ("christmas", "halloween", "december", "october") if s in tags],
                       "bumpers": tags.get("bumper", 0)},
            "stats": {"on_air": len(on_air), "seconds": round(sum(x["dur"] for x in on_air)),
                      "dupes": sum(1 for f in app.catalog.all_filler() if f.get("dup"))}}


@router.get("/commercials/storage")
async def commercials_storage(app=Depends(signed_in)):
    """How much disk space the commercials take: what Rerun downloaded (by network), the files in your
    own folders it plays them from, and what's left on the disk."""
    def measure() -> dict:
        own_root = os.path.realpath(str(OWN_COMMERCIALS))
        by: dict[str, int] = {}
        if os.path.isdir(own_root):
            for root, _dirs, files in os.walk(own_root):
                top = os.path.relpath(root, own_root).split(os.sep)[0]
                for n in files:
                    try:
                        by[top] = by.get(top, 0) + os.path.getsize(os.path.join(root, n))
                    except OSError:
                        pass
        yours, seen = 0, set()
        for f in app.catalog.all_filler():  # a tape split into many commercials is one file, counted once
            src = app.local_path(f.get("file") or "") or ""
            if not src or src in seen or os.path.realpath(src).startswith(own_root + os.sep):
                continue
            seen.add(src)
            try:
                yours += os.path.getsize(src)
            except OSError:
                pass
        disk = shutil.disk_usage(str(DATA_DIR))
        return {"downloaded": sum(by.values()), "yours": yours, "free": disk.free, "disk": disk.total,
                # (Rerun's own lists sit loose in the folder: a few KB, not a network)
                "networks": sorted(({"key": k, "label": _storage_label(k), "bytes": b} for k, b in by.items()
                                    if b and k != "."),
                                   key=lambda x: -x["bytes"])}
    return await asyncio.to_thread(measure)


def _storage_label(key: str) -> str:
    if key in archive_mod.PROFILES:
        return archive_mod.PROFILES[key][0].replace(" / Fox Family", "")
    return {"25days": "25 Days of Christmas", "youtube": "YouTube (no network)",
            "_youtube": "Downloading now"}.get(key, key[:1].upper() + key[1:])


def _tag_labels(tags) -> dict:
    """Friendly names for commercial tags: "nick" -> "Nickelodeon", "y2008" -> "December 2008"."""
    out = {}
    for t in tags:
        if t in archive_mod.PROFILES:
            out[t] = archive_mod.PROFILES[t][0].replace(" / Fox Family", "")
        elif t == "25days":
            out[t] = "25 Days of Christmas"
        elif t == "bumper":
            out[t] = "Bumper or ident"
        elif len(t) == 5 and t[0] == "y" and t[1:].isdigit():
            out[t] = f"December {t[1:]}"
        elif t in ("october", "december"):
            out[t] = f"{t.title()} tapes"
        elif t in archive_mod.ERAS:
            out[t] = t
        else:
            out[t] = t[:1].upper() + t[1:]
    return out


def _filler(app, fid: str) -> dict:
    f = app.catalog.items.get(fid)
    if not f or fid not in {x["id"] for x in app.catalog.all_filler()}:
        raise HTTPException(404, "No such commercial")
    src = app.media_input({"f": f.get("file") or "", "p": f.get("part") or ""})
    if not src:
        raise HTTPException(404, "That commercial's file can't be found")
    return {**f, "_src": src}


@router.get("/commercials/{fid}/thumb.jpg")
async def commercial_thumb(fid: str, app=Depends(signed_in)):
    f = _filler(app, fid)
    path = DATA_DIR / "thumbs" / f"c2-{''.join(ch for ch in fid if ch.isalnum())}.jpg"
    if not path.exists():
        at = float(f.get("in") or 0) + min(f["dur"] * 0.35, 8)  # past the fade in, before the end card
        src = f["_src"] if f["_src"].startswith("http") else "file:" + f["_src"]
        proc = await asyncio.create_subprocess_exec(
            app.ffmpeg.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{at:.2f}", "-i", src, "-frames:v", "1",
            "-vf", "scale=320:-2", "-f", "image2", "-c:v", "mjpeg", "-q:v", "5", "pipe:1",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        data, _ = await asyncio.wait_for(proc.communicate(), 30)
        if not data:
            raise HTTPException(404, "Couldn't make a picture")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/commercials/{fid}/preview.mp4")
async def commercial_preview(fid: str, app=Depends(signed_in)):
    """The commercial, made playable in a web browser."""
    f = _filler(app, fid)
    src = f["_src"] if f["_src"].startswith("http") else "file:" + f["_src"]
    proc = await asyncio.create_subprocess_exec(
        app.ffmpeg.ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{float(f.get('in') or 0):.2f}", "-i", src,
        "-t", f"{f['dur']:.2f}", "-vf", "scale=-2:360", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", "-movflags", "frag_keyframe+empty_moov+default_base_moof",
        "-f", "mp4", "pipe:1", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)

    async def body():
        try:
            while True:
                chunk = await proc.stdout.read(65536)
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()

    return StreamingResponse(body(), media_type="video/mp4")


@router.post("/commercials/hide")
async def commercials_hide(body: dict, app=Depends(signed_in)):
    """Take commercials off the air (or put them back). Nothing is deleted."""
    ids = {str(i) for i in body.get("ids") or []}
    hidden = set(app.cfg.data.get("hidden_filler") or [])
    hidden = hidden | ids if body.get("hidden", True) else hidden - ids
    app.cfg.data["hidden_filler"] = sorted(hidden)
    # a piece of a show Rerun took off by itself, that you put back: it stays on (and taken off again, Rerun
    # may judge it once more)
    keep = set(app.cfg.data.get("keep_filler") or [])
    keep = keep - ids if body.get("hidden", True) else keep | (ids & channels_mod.show_pieces)
    app.cfg.data["keep_filler"] = sorted(keep)
    app.cfg.save()
    channels_mod.hidden_filler = hidden
    app.refresh_show_pieces()
    return {"ok": True, "hidden": len(hidden)}


# ---- YouTube ----------------------------------------------------------------------------------

@router.get("/youtube")
async def youtube_status(app=Depends(signed_in)):
    return {"available": youtube_mod.available(), "version": youtube_mod.version(), "js": youtube_mod.js_runtime(),
            "problem": youtube_mod.problems(),
            "networks": [{"key": k, "label": v[0].replace(" / Fox Family", "")} for k, v in archive_mod.PROFILES.items()],
            "eras": list(archive_mod.ERAS)}


def _need_youtube():
    if not youtube_mod.available():
        raise HTTPException(400, "The YouTube downloader isn't installed. Run “rerun update” on the server.")


# ---- the On-air look page: each network's "Up next" and trivia look ------------------------------

@router.get("/looks")
async def looks_page(app=Depends(signed_in)):
    hidden = set(app.cfg.data.get("hidden_filler") or [])
    nets = looks_mod.networks(app.cfg.data)
    for n in nets:
        n["bumpers"] = looks_mod.bumpers(app.catalog, n["tag"], hidden)
        n["channels"] = looks_mod.channels_using(app.cfg.data, n["tag"])
        n["in_use"] = looks_mod.in_use(app.cfg.data, n["tag"])
    nets.sort(key=lambda n: (not (n["channels"] or n["bumpers"]), n["label"].lower()))
    return {"networks": nets, "finder": app.finder.progress.get("running", False),
            "auto_bumpers": bool(app.cfg.data.get("auto_bumpers")), "n9": looks_mod.n9_options(app.cfg.data),
            "styles": [{"key": k, "label": l} for k, l in looks_mod.STYLES],
            "files": {"upnext": looks_mod.files("upnext"), "trivia": looks_mod.files("trivia")},
            "search": looks_mod.SEARCH, "youtube": youtube_mod.available()}


@router.post("/looks/sample/{tag}")
async def looks_sample(tag: str, app=Depends(signed_in)):
    """A short clip of one of the network's shows ending with its "Up next", as live TV draws it."""
    if tag not in archive_mod.PROFILES:
        raise HTTPException(404, "No such network")
    try:
        path = await looks_mod.sample(app, tag)
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return {"url": f"/api/previews/{os.path.basename(path)}"}


@router.put("/looks/n9")
async def looks_n9(body: dict, app=Depends(signed_in)):
    """The Nick 2009 "Up next" settings: lettering clear of the edge or as the original, and the poster."""
    cur = looks_mod.n9_options(app.cfg.data)
    clear = bool(body.get("clear", cur["clear"]))
    app.cfg.data["n9"] = {"text": "clear" if clear else "original", "poster": bool(body.get("poster", cur["poster"]))}
    app.cfg.save()
    return looks_mod.n9_options(app.cfg.data)


@router.get("/listen")
async def listen_status(app=Depends(signed_in)):
    return app.listener.summary()


@router.post("/listen/run")
async def listen_run(body: dict | None = None, app=Depends(signed_in)):
    """{"again": true} hears every commercial once more; {"ids": [...]} just those."""
    body = body or {}
    if app.listener.progress["running"]:
        raise HTTPException(409, "Already listening. Stop it first, or wait until it's done.")
    try:
        app.listener.start(again=bool(body.get("again")), ids=[str(i) for i in body.get("ids") or []])
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    return app.listener.summary()


@router.get("/listen/{cid}")
async def listen_one(cid: str, app=Depends(signed_in)):
    return app.listener.record(cid)


@router.post("/listen/stop")
async def listen_stop(app=Depends(signed_in)):
    app.listener.stop = True
    return {"ok": True}


@router.get("/characters")
async def characters_list(app=Depends(signed_in)):
    return {"has_key": bool(app.characters.key()), "progress": app.characters.progress,
            "items": app.characters.listing()}


@router.put("/characters/key")
async def characters_key(body: dict, app=Depends(signed_in)):
    key = str(body.get("key") or "").strip()
    client = str(body.get("client") or "").strip()
    if key:
        why = await characters_mod.test_key(key, client)
        if why:
            raise HTTPException(400, why)
    app.secrets.data["fanart_key"] = key
    app.secrets.data["fanart_client"] = client if key else ""
    app.secrets.data.pop("fanart_header", None)
    app.secrets.save()
    return {"has_key": bool(key)}


@router.post("/characters/run")
async def characters_run(app=Depends(signed_in)):
    try:
        app.characters.start()
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    return app.characters.progress


@router.post("/characters/{sid}/another")
async def characters_another(sid: str, app=Depends(signed_in)):
    if sid not in app.catalog.shows:
        raise HTTPException(404, "No such show")
    try:
        names = await app.characters.another(sid)
    except (RuntimeError, PermissionError) as e:
        raise HTTPException(400, str(e))
    except httpx.HTTPError:
        raise HTTPException(502, "Couldn't reach fanart.tv")
    return {"files": names}


@router.post("/characters/{sid}/upload")
async def characters_upload(sid: str, request: Request, app=Depends(signed_in)):
    if sid not in app.catalog.shows:
        raise HTTPException(404, "No such show")
    data = await request.body()
    if len(data) > 15_000_000:
        raise HTTPException(400, "That picture is too big (15 MB at most)")
    try:
        name = await asyncio.to_thread(app.characters.upload, sid, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"file": name}


@router.delete("/characters/{sid}")
async def characters_remove(sid: str, file: str = "", app=Depends(signed_in)):
    """One of a show's pictures (`file`), or all of them."""
    if sid not in app.catalog.shows:
        raise HTTPException(404, "No such show")
    if "/" in file or "\\" in file:
        raise HTTPException(400, "No such picture")
    app.characters.remove(sid, file)
    return {"ok": True}


@router.get("/characters/img/{name}")
async def characters_img(name: str, app=Depends(signed_in)):
    f = characters_mod.DIR / name
    if "/" in name or "\\" in name or name.startswith(".") or not f.is_file():
        raise HTTPException(404)
    return FileResponse(f, media_type="image/png", headers={"Cache-Control": "no-cache"})


@router.put("/looks/auto")
async def looks_auto(body: dict, app=Depends(signed_in)):
    """Keep network channels stocked with bumpers: each night, any with fewer than five get more."""
    app.cfg.data["auto_bumpers"] = bool(body.get("on"))
    app.cfg.save()
    return {"ok": True, "on": app.cfg.data["auto_bumpers"]}


@router.post("/looks/bumpers")
async def looks_get_bumpers(body: dict, app=Depends(signed_in)):
    """Get bumpers for some networks (or every network with a channel), by themselves, from YouTube."""
    _need_youtube()
    keys = [str(k) for k in body.get("tags") or []]
    if body.get("all"):
        keys = [n["tag"] for n in looks_mod.networks(app.cfg.data) if looks_mod.channels_using(app.cfg.data, n["tag"])]
        if not keys:
            raise HTTPException(400, "None of your channels is a network's own channel yet")
    try:
        app.finder.start_bumpers(keys)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "networks": keys}


@router.post("/looks/finder/{tag}")
async def looks_finder(tag: str, app=Depends(signed_in)):
    """Find this network's bumpers, idents and commercials on the Internet Archive."""
    if tag not in archive_mod.PROFILES:
        raise HTTPException(404, "No such network")
    try:
        eras = [e for e in ("90s", "2000s") if e in archive_mod.ERAS] or list(archive_mod.ERAS)[:1]
        app.finder.start([tag], eras, int(2e9), [], 0, True)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.put("/looks/{tag}")
async def looks_set(tag: str, body: dict, app=Depends(signed_in)):
    if tag not in archive_mod.PROFILES:
        raise HTTPException(404, "No such network")
    cur = (app.cfg.data.setdefault("looks", {})).setdefault(tag, {})
    up = str(body.get("up_next", cur.get("up_next", "auto")))
    if up == "auto" or (up.startswith("style:") and up[6:] in looks_mod.STYLE_KEYS) or (
            up.startswith("file:") and (looks_mod.UPNEXT_DIR / up[5:]).is_file() and "/" not in up[5:]):
        cur["up_next"] = up
    bg = str(body.get("trivia_bg", cur.get("trivia_bg", "")))
    if bg in ("", "none") or (bg.startswith("file:") and (looks_mod.TRIVIA_DIR / bg[5:]).is_file() and "/" not in bg[5:]):
        cur["trivia_bg"] = bg
    app.cfg.save()
    return {"ok": True, "look": cur}


@router.get("/looks/style/{style}.jpg")
async def looks_style(style: str, app=Depends(signed_in)):
    if style not in looks_mod.STYLE_KEYS:
        raise HTTPException(404, "No such style")
    jpg = await asyncio.to_thread(looks_mod.style_preview, style, "", looks_mod.n9_options(app.cfg.data))
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/looks/trivia/{theme}.jpg")
async def looks_trivia(theme: str, app=Depends(signed_in)):
    if theme not in trivia_mod.THEMES and theme != "plain":
        raise HTTPException(404, "No such style")
    jpg = await asyncio.to_thread(looks_mod.trivia_preview, "" if theme == "plain" else theme)
    return Response(jpg, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.get("/looks/thumb/{kind}/{name}")
async def looks_thumb(kind: str, name: str, app=Depends(signed_in)):
    if kind not in looks_mod.FOLDERS or "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(404, "Not found")
    path = await asyncio.to_thread(looks_mod.thumb, kind, name, app.ffmpeg.ffmpeg, app.ffmpeg.ffprobe)
    if not path:
        raise HTTPException(404, "No picture")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.get("/looks/file/{kind}/{name}")
async def looks_file(kind: str, name: str, app=Depends(signed_in)):
    """The template or background itself, to play on the page."""
    if kind not in looks_mod.FOLDERS or "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(404, "Not found")
    path = looks_mod.FOLDERS[kind] / name
    if not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path)


@router.delete("/looks/file/{kind}/{name}")
async def looks_delete(kind: str, name: str, app=Depends(signed_in)):
    if kind not in looks_mod.FOLDERS or "/" in name or "\\" in name or name.startswith("."):
        raise HTTPException(404, "Not found")
    path = looks_mod.FOLDERS[kind] / name
    if path.is_file():
        path.unlink()
        for side in (".rerun.json", ".rerun-audio.json", ".json"):
            (path.parent / (path.name + side)).unlink(missing_ok=True)
    what = "up_next" if kind == "upnext" else "trivia_bg"
    for look in (app.cfg.data.get("looks") or {}).values():
        if look.get(what) == f"file:{name}":
            look[what] = "auto" if kind == "upnext" else ""
    app.cfg.save()
    return {"ok": True}


@router.post("/looks/youtube")
async def looks_youtube(body: dict, app=Depends(signed_in)):
    """Download a real "Up next" template or bumper from YouTube, and use it for that network."""
    _need_youtube()
    kind, tag, url = body.get("kind"), str(body.get("tag") or ""), str(body.get("url") or "")
    if kind not in looks_mod.FOLDERS or tag not in archive_mod.PROFILES:
        raise HTTPException(400, "Pick a network and what it's for")
    if not re.match(r"^https://(www\.|m\.)?(youtube\.com|youtu\.be)/", url):
        raise HTTPException(400, "That isn't a YouTube link")
    label = archive_mod.PROFILES[tag][0]
    name = looks_mod.safe_name(f"{label} - {body.get('title') or 'from YouTube'}")
    folder = looks_mod.FOLDERS[kind]
    try:
        path, _info = await asyncio.to_thread(youtube_mod.download, url, str(folder), name, app.ffmpeg.ffmpeg)
    except Exception as e:
        raise HTTPException(502, f"The download didn't work: {str(e)[:200]}")
    fname = os.path.basename(path)
    look = app.cfg.data.setdefault("looks", {}).setdefault(tag, {})
    look["up_next" if kind == "upnext" else "trivia_bg"] = f"file:{fname}"
    app.cfg.save()
    if kind == "upnext":  # works out its see-through colour and window now, not on the air
        from . import images as images_mod
        await asyncio.to_thread(images_mod.analyse_template, path, app.ffmpeg.ffmpeg)
    return {"ok": True, "name": fname}


@router.get("/youtube/search")
async def youtube_search(q: str = "", app=Depends(signed_in)):
    _need_youtube()
    q = q.strip()[:200]
    if len(q) < 2:
        return {"results": []}
    try:
        return {"results": await asyncio.to_thread(youtube_mod.search, q, 24)}
    except Exception as e:
        raise HTTPException(502, f"YouTube search didn't work: {str(e)[:200]}")


@router.get("/youtube/thumb/{vid}.jpg")
async def youtube_thumb(vid: str, app=Depends(signed_in)):
    """A video's thumbnail, fetched by Rerun (the page only loads pictures from Rerun itself)."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid):
        raise HTTPException(404, "No such video")
    path = DATA_DIR / "thumbs" / f"yt-{vid}.jpg"
    if not path.exists():
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg")
        except httpx.HTTPError:
            raise HTTPException(404, "No thumbnail")
        if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
            raise HTTPException(404, "No thumbnail")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r.content)
    return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/youtube/links")
async def youtube_links(body: dict, app=Depends(signed_in)):
    """The videos behind pasted links (a playlist becomes its videos)."""
    _need_youtube()
    out, bad = [], []
    for url in [u.strip() for u in str(body.get("text") or "").split() if u.strip()][:20]:
        if not url.startswith("http"):
            continue
        try:
            out += await asyncio.to_thread(youtube_mod.expand, url, 200)
        except Exception as e:
            bad.append(f"{url[:60]}: {str(e)[:120]}")
    return {"results": out[:200], "problems": bad}


@router.post("/youtube")
async def youtube_download(body: dict, app=Depends(signed_in)):
    _need_youtube()
    try:
        app.finder.start_youtube(list(body.get("items") or []), str(body.get("kind") or ""),
                                 str(body.get("network") or ""), str(body.get("era") or ""),
                                 str(body.get("holiday") or ""), str(body.get("name") or ""))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.get("/finder")
async def finder_status(app=Depends(signed_in)):
    return app.finder.summary()


@router.post("/finder")
async def finder_start(body: dict, app=Depends(signed_in)):
    try:
        gb = min(max(float(body.get("budget_gb", 1.5)), 0.2), 50)
        app.finder.start(list(body.get("networks") or []), list(body.get("eras") or []), int(gb * 1e9),
                         list(body.get("holidays") or []), int(body.get("min_height") or 0),
                         bool(body.get("airings", True)), bool(body.get("youtube", False)))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(400, str(e))
    return app.finder.summary()


@router.post("/finder/stop")
async def finder_stop(app=Depends(signed_in)):
    app.finder.stop = True
    return {"ok": True}


@router.delete("/finder/{key}")
async def finder_remove(key: str, app=Depends(signed_in)):
    if app.finder.task and not app.finder.task.done():
        raise HTTPException(400, "Wait for the search to finish first")
    app.finder.remove(key)
    # once the library has been scanned again without them, the breaks are planned again
    asyncio.create_task(_replan_after_scan(app))
    return app.finder.summary()


# ---- music videos for the songs in your Plex music library (see music.py) -------------------------

@router.get("/music")
async def music_status(app=Depends(signed_in)):
    return await asyncio.to_thread(app.music.summary)


@router.get("/music/libraries")
async def music_libraries(app=Depends(signed_in)):
    try:
        return {"libraries": await app.music.libraries(), "youtube": youtube_mod.available(), "problem": youtube_mod.problems()}
    except Exception as e:
        raise HTTPException(502, f"Couldn't ask Plex for your music libraries ({e.__class__.__name__})")


@router.post("/music/look")
async def music_look(body: dict, app=Depends(signed_in)):
    try:
        app.music.start_look(str(body.get("section") or ""), list(body.get("eras") or []), int(body.get("most") or 100))
    except (RuntimeError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/music/download")
async def music_download(body: dict, app=Depends(signed_in)):
    try:
        gb = min(max(float(body.get("budget_gb") or 5), 0.2), 200)
        app.music.start_download([str(k) for k in body.get("keys") or []], int(gb * 1e9))
    except (RuntimeError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/music/filler")
async def music_filler(body: dict, app=Depends(signed_in)):
    """MTV's bumpers, promos and commercials from the 2000s (see archive.Finder.start_mtv)."""
    try:
        if app.music.task and not app.music.task.done():
            raise RuntimeError("Wait for the music videos to finish first (they share YouTube)")
        app.finder.start_mtv(int(min(max(float(body.get("budget_gb") or 3), 0.2), 50) * 1e9))
    except (RuntimeError, ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/music/off")
async def music_off(body: dict, app=Depends(signed_in)):
    app.music.set_off([str(k) for k in body.get("keys") or []], bool(body.get("off", True)))
    return {"ok": True}


@router.post("/music/stop")
async def music_stop(app=Depends(signed_in)):
    app.music.stop = True
    return {"ok": True}


async def _replan_after_scan(app):
    await asyncio.sleep(1)
    while app.scanner.progress.get("running"):
        await asyncio.sleep(2)
    await app.schedules.replan_breaks()


@router.get("/report")
async def report(app=Depends(signed_in)):
    return PlainTextResponse(await app.diag.report(app))


@router.get("/status")
async def status(app=Depends(signed_in)):
    warnings = []
    if not app.ffmpeg.available:
        warnings.append("ffmpeg wasn't found, so channels can't play.")
    if app.ffmpeg.encoder_status.get("message"):
        warnings.append(app.ffmpeg.encoder_status["message"])
    if app.scanner.progress.get("error"):
        warnings.append(app.scanner.progress["error"])
    if youtube_mod.available() and youtube_mod.problems():
        warnings.append("YouTube downloads: " + youtube_mod.problems())
    if not app.cfg.data["security"].get("lan_only", True):
        warnings.append("Rerun is answering devices outside your home network. Turn on “Home network only” "
                        "in Settings unless you meant to do this.")
    return {
        "version": __version__, "uptime": int(time.time() - app.started), "ffmpeg": app.ffmpeg.version,
        "encoder": app.ffmpeg.encoder_status, "streams": app.streams.status(), "catalog": app.catalog.summary(),
        "scan": app.scanner.progress, "warnings": warnings, "logs": list(app.logs.lines)[-200:],
    }
