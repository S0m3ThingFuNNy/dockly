"""Dockly agent.

Two separate web apps, on two ports:

  phone  (cfg.port,       0.0.0.0 if lan_enabled else 127.0.0.1)
         panel + token API only. This is the ONLY port the phone ever sees (adb reverse / Wi-Fi).
  admin  (cfg.admin_port, always 127.0.0.1)
         settings editor + pairing + everything in `phone`, so the live preview works.
         Hardened against drive-by web pages: Host/Origin/Sec-Fetch-Site checks, JSON-only writes.

Because the phone port has no settings routes at all, a paired (or stolen) phone cannot edit actions.
"""
import asyncio
import hashlib
import hmac
import re
import io
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import threading
import time
from urllib.parse import urlparse
from collections import deque

import qrcode
import qrcode.image.svg
from starlette.middleware.gzip import GZipMiddleware
from fastapi import APIRouter, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from . import browsers, claude_control, claude_sessions, github, nowplaying, tailscale, volume, weather, webmedia, winfocus
from .actions import open_playlist, press_media_key, run_action
from .config import Config, is_repeatable, validate_user_templates
from .paths import ASSETS as ROOT, DATA, launch_argv
from .metrics import Metrics

cfg = Config()
metrics = Metrics()
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
MAX_SETTINGS_BYTES = 256 * 1024

# --- extension points for an OPTIONAL private module, agent/dockly/local_ext.py (git-ignored, may not exist) ---
background_tasks: list = []   # callables run once inside the event loop when the agent starts
snapshot_extras: list = []    # async callables(data: dict) that add fields to every metrics snapshot
guard_exempt: list = []       # admin URL prefixes that skip the browser Origin checks (they authenticate with their own key)


# ---------- security helpers ----------
COOKIE = "dockly_device"
COOKIE_MAX_AGE = 60 * 60 * 24 * 400   # 400 days = the longest a browser keeps a cookie


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- what a paired phone may do ----------
ROLES = {"view": 0, "buttons": 1, "full": 2}      # view = widgets only; buttons = no commands / hotkeys / Claude control; full = everything
ROLE_TEXT = {"view": "view only", "buttons": "buttons only (no commands)", "full": "full control"}
BUTTON_ROLE_BLOCKED = {"command", "hotkey"}
action_log: deque = deque(maxlen=200)
LOG_PATH = DATA / "action-log.jsonl"


def _load_log():
    try:
        for line in LOG_PATH.read_text(encoding="utf-8").splitlines()[-200:]:
            action_log.append(json.loads(line))
    except (OSError, ValueError):
        pass


def log_action(dev, label: str, kind: str, result: str) -> None:
    """Who pressed what, and whether it ran: shown in Settings -> Connect phone. The command text itself is never stored."""
    e = {"t": round(time.time()), "device": (dev or {}).get("name", "?"), "label": str(label)[:60], "kind": str(kind)[:20], "result": result}
    action_log.append(e)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
        if LOG_PATH.stat().st_size > 300_000:                 # keep the file small: only the last 200 entries
            LOG_PATH.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in action_log), encoding="utf-8")
    except OSError:
        pass


_load_log()


def need_role(dev, level: str):
    role = (dev or {}).get("role", "full")
    if ROLES.get(role, 2) < ROLES[level]:
        raise HTTPException(403, f"this phone is set to {ROLE_TEXT.get(role, role)}; change it in Settings -> Connect phone")


def authenticate(token: str | None, app=None):
    """Device record for a valid token, else None.
    - device tokens (from a one-time pairing) are stored only as sha256 hashes
    - the admin/master token works for the admin app (settings preview); on the phone port only while the
      old reusable-link mode is still on (it is switched off by the first one-time pairing)."""
    if not token:
        return None
    if hmac.compare_digest(token, cfg.data["token"]):
        return {"id": "legacy", "name": "Original link"} if (app is admin or cfg.data.get("legacy_phone_token", True)) else None
    h = _hash(token)
    for d in cfg.data.get("devices", []):
        if hmac.compare_digest(d["hash"], h):
            days = d.get("expire_days") or 0
            if days and time.time() - (d.get("last_seen") or d.get("created") or 0) > days * 86400:
                return None                   # "forget this phone after N days without use"
            d["last_seen"] = time.time()
            return d
    return None


def _request_token(request: Request):
    t = request.headers.get("x-dockly-token") or request.query_params.get("token")
    if t:
        return t, "token"
    c = request.cookies.get(COOKIE)
    return (c, "cookie") if c else (None, None)


def _same_origin(headers) -> bool:
    origin = headers.get("origin")
    return not origin or urlparse(origin).netloc == headers.get("host", "")


def require_token(request: Request):
    token, source = _request_token(request)
    dev = authenticate(token, request.scope.get("app"))
    if not dev and source == "token" and request.cookies.get(COOKIE):
        # an old token kept in the phone's own storage must not lock out a phone whose cookie is still valid
        token, source = request.cookies[COOKIE], "cookie"
        dev = authenticate(token, request.scope.get("app"))
    if not dev:
        raise HTTPException(401, "bad or missing token")
    if source == "token" and request.cookies.get(COOKIE) != token:
        # A phone that signed in with a header (an old "?token=" link, an iPhone Home Screen app) gets the HttpOnly cookie
        # too, so the panel never has to put the token in a URL again (WebSocket, <img>). Set by the phone app's middleware.
        request.state.dockly_cookie = token
    # Browsers attach cookies by themselves, so a hostile page could try to ride on one: writes must be same-origin.
    if source == "cookie" and request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request.headers):
        raise HTTPException(403, "cross-origin request blocked")
    return dev


# ---------- one-time pairing codes ----------
PAIR_TTL = 600                                   # a code works once, for 10 minutes
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O/1/I
pair_codes: dict[str, float] = {}                # code -> expiry (unix time); never written to disk


def new_pair_code() -> str:
    now = time.time()
    for k in [k for k, e in pair_codes.items() if e < now]:
        del pair_codes[k]
    while len(pair_codes) >= 5:
        pair_codes.pop(next(iter(pair_codes)))
    code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    pair_codes[code] = now + PAIR_TTL
    return code


def device_name(ua: str) -> str:
    ua = ua or ""
    dev = "iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua else "Android phone" if "Android" in ua else "Windows PC" if "Windows" in ua else "Mac" if "Macintosh" in ua else "Phone"
    br = "Edge" if "Edg/" in ua else "Firefox" if "Firefox" in ua else "Chrome" if ("Chrome" in ua or "CriOS" in ua) else "Safari" if "Safari" in ua else "app"
    return f"{dev} ({br})"


def claim_code(code: str, ua: str) -> str | None:
    """Spend a one-time code. Returns a brand-new device token (the only copy; we keep its hash) or None."""
    code = "".join(ch for ch in (code or "").upper() if ch.isalnum())
    exp = pair_codes.pop(code, None)             # removed even when expired: single use, no retries
    if exp is None or exp < time.time():
        return None
    token = secrets.token_urlsafe(32)
    cfg.add_device(device_name(ua), _hash(token))
    return token


def set_device_cookie(response, token: str, secure: bool = False):
    # Server-set, HttpOnly, one year+: survives closing the app/browser and Safari's 7-day cap on script storage.
    # Secure whenever the request came over HTTPS (e.g. through a TLS proxy), so the browser never sends it back over plain HTTP.
    response.set_cookie(COOKIE, token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="lax", path="/", secure=secure)


def lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is sent; just picks the LAN interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class RateLimiter:
    """Sliding window: at most `limit` hits per `window` seconds PER KEY (a phone's device id, or a client IP while pairing),
    so one noisy device cannot block the others. Keeps at most `max_keys` keys (oldest dropped)."""

    def __init__(self, limit: int, window: float, max_keys: int = 500):
        self.limit, self.window, self.max_keys, self.hits = limit, window, max_keys, {}

    def _queue(self, key, create=False):
        q = self.hits.get(key)
        if q is None and create:
            if len(self.hits) >= self.max_keys:
                self.hits.pop(next(iter(self.hits)))
            q = self.hits[key] = deque()
        if q is not None:
            now = time.monotonic()
            while q and now - q[0] > self.window:
                q.popleft()
        return q

    def blocked(self, key="") -> bool:
        q = self._queue(key)
        return bool(q) and len(q) >= self.limit

    def hit(self, key="") -> None:
        self._queue(key, create=True).append(time.monotonic())

    def allow(self, key="") -> bool:
        if self.blocked(key):
            return False
        self.hit(key)
        return True


def client_ip(request) -> str:
    return request.client.host if request.client else "?"


action_limiter = RateLimiter(limit=20, window=10)
claim_limiter = RateLimiter(limit=10, window=60)   # pairing attempts
# Holding a volume button fires ~8 requests/second, so repeatable actions get their own, larger budget.
repeat_limiter = RateLimiter(limit=150, window=10)


# ---------- routes shared by both apps (token required) ----------
router = APIRouter()


@router.get("/api/layout")
def get_layout(request: Request):
    require_token(request)
    return cfg.public_layout()


_snap = {"t": 0.0, "data": None}
_snap_lock = asyncio.Lock()
_media = {"t": 0.0, "media": None, "volume": None}
_media_lock = asyncio.Lock()
_wakers: set[asyncio.Event] = set()   # one per connected WebSocket: set() = "send an update right now"


_playing_prev: set = set()


async def _enforce_single_player(plist: list) -> None:
    """Only one player plays at a time: when a second one starts (from the phone OR on the PC), pause the others.
    The newest one to start wins; if several were already playing, the system's current player stays."""
    global _playing_prev
    playing = [p["sid"] for p in plist if p["playing"]]
    if len(playing) > 1:
        new = [s for s in playing if s not in _playing_prev]
        keep = new[0] if new else playing[0]
        for p in plist:
            if p["playing"] and p["sid"] != keep:
                if await nowplaying.pause(p["sid"]):
                    p["playing"] = False                 # show it paused straight away
        playing = [keep]
    _playing_prev = set(playing)


async def get_media_state():
    """What's playing + master volume, refreshed at most every 0.45 s and shared by all clients.
    A slow or hung OS call must never freeze the stream, so each source has its own short timeout."""
    async with _media_lock:
        if time.monotonic() - _media["t"] > 0.45:
            try:
                plist = await asyncio.wait_for(nowplaying.players(), 2.5)
                if len(plist) > 1 and cfg.data.get("ui", {}).get("single_player", True):
                    await asyncio.wait_for(_enforce_single_player(plist), 2.5)
                # the primary card keeps its old shape; `players` lists every open player so the phone can stack them
                _media["media"] = {**plist[0], "players": plist} if plist else None
            except asyncio.TimeoutError:
                _media["media"] = None
            try:
                _media["volume"] = ({"level": 60, "muted": False} if os.environ.get("DOCKLY_NO_MEDIA")   # demo mode (screenshots)
                                    else await asyncio.wait_for(asyncio.to_thread(volume.get), 1.5))
            except asyncio.TimeoutError:
                _media["volume"] = None
            _media["t"] = time.monotonic()
        return _media["media"], _media["volume"]


def after_command(delay: float = 0.3):
    """After a play/skip/seek/volume command: let the player update, then push fresh state to every phone at once
    (instead of waiting for the next 1 s tick)."""
    async def _go():
        await asyncio.sleep(delay)
        _media["t"] = 0.0
        for ev in list(_wakers):
            ev.set()
    asyncio.get_running_loop().create_task(_go())


def _widget_types() -> set:
    return {w.get("type") for p in cfg.data.get("pages", []) for w in p.get("widgets", [])}


# Which optional measurements each card needs. A phone page without a network / GPU / disk / process / battery card never
# makes the PC measure them (the Settings editor's live preview, which can show a card before you save it, gets everything).
_NEEDS = {"net": {"net", "sysmon", "sysdash", "netdown", "netup", "netsession", "overview"},
          "gpu": {"gpu", "sysmon", "sysdash", "gputemp", "gpuload", "vram", "loadbars", "statusdot"},
          "disks": {"disk", "sysmon", "sysdash", "diskfree", "statusdot"},
          "procs": {"processes", "sysmon", "sysdash", "topproc", "topmem"},
          "battery": {"battery", "sysdash", "batterybig"}}
_full_clients = {"n": 0}      # connected editors: while one is open, measure everything


def _want() -> set | None:
    if _full_clients["n"] > 0:
        return None
    types = _widget_types()
    return {g for g, cards in _NEEDS.items() if cards & types}


def _media_needed() -> bool:
    """A What's Playing card, or the island pill, is the only reason to ask Windows what is playing."""
    if _full_clients["n"] > 0 or cfg.data.get("ui", {}).get("island", True):
        return True
    return bool(_widget_types() & {"nowplaying", "mediacontrol"})


_VOLATILE = {"age", "resets_in", "uptime_s"}     # counters that tick every second: they alone never make a card worth re-sending


def _strip(v):
    if isinstance(v, dict):
        return {k: _strip(x) for k, x in v.items() if k not in _VOLATILE}
    if isinstance(v, list):
        return [_strip(x) for x in v]
    return v


def _delta(data: dict, last: dict, media_due: bool = False, now: float | None = None):
    """What changed since this phone's last message: (changed keys, new fingerprints). The phone keeps what it has and merges
    the changes, so an 8 KB snapshot becomes ~0.3 KB per second when only the CPU/RAM numbers move. Ticking "age" counters
    are ignored for the comparison (every 30 s everything is re-sent so "3 min ago" stays right). media is compared by its
    signature (position moves every second and the phone extrapolates it) and is re-sent every 10 s to keep the clock honest."""
    now = time.monotonic() if now is None else now
    out, new = {}, {}
    for k, v in data.items():
        if k == "ts":
            continue
        fp = repr(_media_sig(v, data.get("volume")) if v else ("none",)) if k == "media" else json.dumps(_strip(v), separators=(",", ":"), sort_keys=True, default=str)
        prev = last.get(k)
        if prev is None or prev[0] != fp or now - prev[1] > 30 or (k == "media" and media_due and v and v.get("playing")):
            out[k] = v
            new[k] = (fp, now)
        else:
            new[k] = prev
    for k in last:
        if k not in new:
            out[k] = None
    return out, new


async def get_snapshot():
    """One shared sample per second, whoever asks (phone, preview, /api/metrics).
    Each Metrics.snapshot() call moves the network-rate baseline, so calling it once per client
    gave wrong rates; it also does blocking work (psutil, nvidia-smi), so run it off the event loop."""
    async with _snap_lock:
        if _snap["data"] is None or time.monotonic() - _snap["t"] > 0.9:
            want = _want()
            data = await asyncio.to_thread(metrics.snapshot, want)
            data["media"], data["volume"] = await get_media_state() if _media_needed() else (None, None)  # (None, None) when unavailable
            if "claude" in _widget_types():                                          # only scan Claude sessions if a page has that widget
                data["claude"] = await asyncio.to_thread(claude_sessions.snapshot)
            if any(str(t).startswith("cc") for t in _widget_types()):                # Claude control cards
                data["cc"] = await asyncio.to_thread(cc_state)
            for fn in snapshot_extras:
                try:
                    await fn(data)
                except Exception:
                    pass
            _snap["data"], _snap["t"] = data, time.monotonic()
        return _snap["data"]


@router.get("/api/metrics")
async def get_metrics(request: Request):
    require_token(request)
    return await get_snapshot()


@router.get("/api/weather")
async def get_weather(request: Request, lat: float | None = None, lon: float | None = None, f: int = 0, auto: int = 0):
    """Weather fetched by the PC. auto=1 (or no lat/lon) uses the PC's own location."""
    require_token(request)
    city = ""
    if auto or lat is None or lon is None:
        here = await asyncio.to_thread(weather.locate)
        if not here:
            raise HTTPException(503, "could not find this PC's location")
        lat, lon, city = here["lat"], here["lon"], here["city"]
    wx = await asyncio.to_thread(weather.forecast, lat, lon, bool(f))
    if not wx:
        raise HTTPException(503, "weather service unreachable")
    return {**wx, "city": city, "lat": lat, "lon": lon}


@router.get("/api/github")
async def get_github(request: Request, repo: str = ""):
    """Open PRs + issues for `repo`, or for the repo of the Claude Code session you used last."""
    require_token(request)
    if not github.available():
        raise HTTPException(503, "GitHub CLI (gh) not installed on the PC")
    if not repo:
        for s in await asyncio.to_thread(claude_sessions.snapshot, 6):
            repo = await asyncio.to_thread(github.repo_of, s.get("cwd", "")) or ""
            if repo:
                break
        if not repo:
            raise HTTPException(404, "no GitHub repo in your recent Claude Code sessions")
    try:
        return await asyncio.to_thread(github.snapshot, repo)
    except ValueError:
        raise HTTPException(400, "repo must look like owner/name")
    except Exception as e:
        raise HTTPException(502, f"gh failed: {e}")


# ---------- Claude Code control (cards whose type starts with "cc") ----------
_cc = {"t": 0.0, "extra": {}}
cc_limiter = RateLimiter(limit=40, window=10)


def cc_state() -> dict:
    """Everything the Claude cards draw: sessions, usage, requests waiting for you, and what the phone may do."""
    now = time.monotonic()
    if now - _cc["t"] > 8:    # slower-changing facts: hook installed? which folders? (each touches the disk)
        _cc["extra"] = {"hook": claude_control.hook_installed(), "folders": claude_control.known_folders(), "cli": bool(claude_control.claude_cli())}
        _cc["t"] = now
    c = cfg.data["claude"]
    return {"sessions": claude_control.sessions(claude_control.pending_by_session()), "usage": claude_control.usage(),
            "pending": claude_control.pending_public(), "approve": c["approve"] and _cc["extra"].get("hook", False), "launch": c["launch"],
            "models": claude_control.MODELS, "efforts": claude_control.EFFORTS, "modes": claude_control.PERMISSION_MODES, **_cc["extra"]}


def push_now():
    """Send fresh state to every phone at once (a permission request arrived / was answered)."""
    _snap["t"] = 0.0
    for ev in list(_wakers):
        ev.set()


def _cc_gate(request: Request, flag: str | None = None, role: str = "full"):
    dev = require_token(request)
    need_role(dev, role)
    if flag and not cfg.data["claude"][flag]:
        raise HTTPException(403, "this is switched off in Dockly Settings")
    if not cc_limiter.allow(dev["id"]):
        raise HTTPException(429, "too many requests")
    return dev


@router.post("/api/claude/permission/{rid}/{decision}")
async def cc_permission(rid: str, decision: str, request: Request):
    """The phone answers a waiting Claude Code permission request: allow | deny | always (allow this kind of request for the rest of that session)."""
    dev = _cc_gate(request, "approve", role="buttons")    # local change: a "buttons" phone may answer (New / Stop stay full-only)
    if not claude_control.decide(rid, decision):
        raise HTTPException(404, "that request is gone (answered, or Claude stopped waiting)")
    log_action(dev, f"Claude request: {decision}", "claude", "ok")
    push_now()
    return {"ok": True}


@router.post("/api/claude/focus/{session_id}")
async def cc_focus(session_id: str, request: Request):
    _cc_gate(request, role="buttons")
    did = await asyncio.to_thread(claude_control.focus_session, session_id)
    if not did:
        raise HTTPException(404, "could not find that session's window")
    return {"ok": True, "did": did}


@router.get("/api/claude/thread/{session_id}")
async def cc_thread(session_id: str, request: Request):
    """The recent conversation of one Claude Code session (the Claude agents card's thread view)."""
    _cc_gate(request, role="buttons")
    try:
        return await asyncio.to_thread(claude_control.thread, session_id)
    except claude_control.LaunchError as e:
        raise HTTPException(400, str(e))
    except (FileNotFoundError, OSError):
        raise HTTPException(404, "no conversation found for that session yet")


@router.post("/api/claude/type/{session_id}")
async def cc_type(session_id: str, request: Request):
    """Type a message into a running terminal session's prompt and press Enter (Windows). Same switch as approvals."""
    dev = _cc_gate(request, "approve", role="buttons")
    try:
        b = await request.json()
        if not isinstance(b, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "bad request")
    try:
        await asyncio.to_thread(claude_control.type_text, session_id, str(b.get("text", "")))
    except claude_control.LaunchError as e:
        raise HTTPException(400, str(e))
    log_action(dev, f"typed to Claude {session_id[:8]} ({len(claude_control.clean_typed(b.get('text')))} chars)", "claude", "ok")
    return {"ok": True}


@router.post("/api/claude/stop/{session_id}")
async def cc_stop(session_id: str, request: Request):
    _cc_gate(request, "launch")
    if not await asyncio.to_thread(claude_control.stop_session, session_id):
        raise HTTPException(400, "only background sessions can be stopped from the phone")
    push_now()
    return {"ok": True}


@router.post("/api/claude/new")
async def cc_new(request: Request):
    """Start a background Claude Code session (or fork a running one) with a chosen model, effort and permission mode."""
    dev = _cc_gate(request, "launch")
    try:
        b = await request.json()
        if not isinstance(b, dict):
            raise ValueError
    except ValueError:
        raise HTTPException(400, "bad request")
    try:
        r = await asyncio.to_thread(lambda: claude_control.launch(
            cwd=str(b.get("cwd", "")), model=str(b.get("model", "")), effort=str(b.get("effort", "")), mode=str(b.get("mode", "manual")),
            prompt=str(b.get("prompt", "")), name=str(b.get("name", "")), resume=str(b.get("resume", "")), fork=bool(b.get("fork", True))))
    except claude_control.LaunchError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"could not start Claude: {e}")
    log_action(dev, "new Claude session" + (" (fork)" if b.get("resume") else ""), "claude", "ok")
    push_now()
    return r


TRANSPORT = {"next", "prev", "playpause"}
media_limiter = RateLimiter(limit=60, window=10)


async def _transport(cmd: str, arg: float | None = None, sid: str | None = None) -> bool:
    """Ask a player directly (SMTC): the one named by `sid` (the phone's stacked media card), else the active one.
    If it can't (no session / player says no), try YouTube's own shortcut, then the media key (active player only)."""
    global _playing_prev
    if cmd == "playpause" and cfg.data.get("ui", {}).get("single_player", True):
        # starting a player: pause the others in the same breath (not a poll later), so the switch is instant
        plist = await nowplaying.players()
        target = sid or next((p["sid"] for p in plist if p["current"]), None)
        me = next((p for p in plist if p["sid"] == target), None)
        if me and not me["playing"]:
            others = [p["sid"] for p in plist if p["playing"] and p["sid"] != target]
            started, *_ = await asyncio.gather(nowplaying.control(cmd, arg, target), *(nowplaying.pause(o) for o in others))
            if started:
                _playing_prev = {target}
                return True
    if await nowplaying.control(cmd, arg, sid):
        return True
    if cmd in ("next", "prev"):   # YouTube in a browser has no "next track" for Windows: use YouTube's own shortcut
        st = next((p for p in await nowplaying.players() if p["sid"] == sid), None) if sid else await nowplaying.current()
        if st and webmedia.is_browser(st.get("app", "")) and await asyncio.to_thread(webmedia.skip, cmd, st.get("title", "")):
            return True
    if cmd in TRANSPORT and not sid:
        await asyncio.to_thread(press_media_key, cmd)
        return True
    return False


@router.post("/api/action/{action_id}")
async def post_action(action_id: str, request: Request, new: bool = False):
    dev = require_token(request)
    action = cfg.data["actions"].get(action_id)
    if not action:
        raise HTTPException(404, "unknown action")
    role = dev.get("role", "full")
    if role == "view" or (role == "buttons" and action.get("kind") in BUTTON_ROLE_BLOCKED):
        log_action(dev, action.get("label", action_id), action.get("kind", ""), "refused")
        raise HTTPException(403, f"this phone is set to {ROLE_TEXT.get(role, role)}; change it in Settings -> Connect phone")
    if not (repeat_limiter if is_repeatable(action) else action_limiter).allow(dev["id"]):
        raise HTTPException(429, "too many actions, slow down")
    if not is_repeatable(action):
        log_action(dev, action.get("label", action_id), action.get("kind", ""), "ok")
    try:
        if action.get("kind") == "media" and action.get("value") in TRANSPORT:
            await _transport(action["value"])
            after_command()
        else:
            did = await asyncio.to_thread(run_action, action, new)
            return {"ok": True, "did": did}
    except Exception as e:
        raise HTTPException(500, str(e))
    return {"ok": True}


@router.post("/api/playlist")
async def post_playlist(request: Request):
    """Open a Spotify / YouTube playlist link on the PC (the media cards' Playlists list). Only allow-listed links."""
    dev = require_token(request)
    need_role(dev, "buttons")
    if not action_limiter.allow(dev["id"]):
        raise HTTPException(429, "too many requests")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "bad request")
    link = body.get("url") if isinstance(body, dict) else None
    try:
        service = await asyncio.to_thread(open_playlist, str(link or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    except OSError as e:
        raise HTTPException(502, f"could not open it: {e}")
    return {"ok": True, "service": service}


@router.post("/api/media/{cmd}")
async def post_media(cmd: str, request: Request, pos: float | None = None, sid: str = ""):
    """Built-in transport controls for the Now Playing widget / island: prev | next | playpause | seek?pos=seconds."""
    dev = require_token(request)
    need_role(dev, "buttons")
    if cmd not in TRANSPORT | {"seek", "shuffle", "repeat"} or (cmd == "seek" and pos is None):
        raise HTTPException(400, "unknown media command")
    if not media_limiter.allow(dev["id"]):
        raise HTTPException(429, "too many requests")
    ok = await _transport(cmd, pos, sid[:120] or None)
    after_command()
    return {"ok": ok}


@router.post("/api/volume")
async def post_volume(request: Request, level: float | None = None, mute: str | None = None):
    """Master volume: ?level=0-100 sets it, ?mute=on|off|toggle mutes. Uses the repeat budget (slider drags)."""
    dev = require_token(request)
    need_role(dev, "buttons")
    if not repeat_limiter.allow(dev["id"]):
        raise HTTPException(429, "too many requests")
    if level is None and mute is None:
        raise HTTPException(400, "need level or mute")
    ok = True
    if level is not None:
        ok = await asyncio.to_thread(volume.set_level, max(0.0, min(100.0, level)))
    if mute is not None:
        ok = await asyncio.to_thread(volume.set_mute, {"on": True, "off": False}.get(mute)) and ok
    _snap["t"] = 0.0  # next sample reflects the change immediately
    after_command(0.05)
    return {"ok": ok}


@router.get("/api/nowplaying/art")
def now_playing_art(request: Request, id: int = 0, sid: str = ""):
    require_token(request)  # an <img> tag sends the device cookie (the editor's own preview passes ?token=)
    data, mime = nowplaying.art(sid[:120] or None)
    if not data:
        raise HTTPException(404, "no cover")
    return Response(data, media_type=mime, headers={"Cache-Control": "private, max-age=3600"})


def _media_sig(m, vol):
    """What a phone needs to redraw: ignores the position (phones extrapolate it themselves)."""
    if not m:
        return ("none", (vol or {}).get("level"), (vol or {}).get("muted"))
    return (m["title"], m["artist"], m["playing"], m["duration"], m["art"], m["can_next"], m["can_prev"], m["can_seek"],
            m.get("shuffle"), m.get("repeat"), (vol or {}).get("level"), (vol or {}).get("muted"),
            tuple((p["sid"], p["title"], p["playing"], p["art"], p.get("shuffle"), p.get("repeat")) for p in m.get("players", [])))


def start_background():
    """Things that must run even when no phone is connected (called once from run.py inside the event loop)."""
    for fn in background_tasks:   # optional private extension (git-ignored local_ext.py) registers its loops here
        fn()
    ensure_claude_hook()


def ensure_claude_hook():
    """Phone approvals are on by default, but they only work once Claude Code has Dockly's hook. Add it at start-up
    (one marked entry + a backup, see claude_control.install_hook) so a new session is not told to "switch it on"."""
    try:
        if cfg.data.get("claude", {}).get("approve") and claude_control.claude_cli() and not claude_control.hook_is_current():
            claude_control.install_hook()
            print("[dockly] added the Claude Code approval hook", flush=True)
    except Exception as e:
        print(f"[dockly] could not add the Claude Code approval hook: {type(e).__name__}: {e}", flush=True)


phones: list[dict] = []                      # phones currently connected over WebSocket
presence = {"ever": False, "last": None}     # has any phone connected since the agent started / when did one last leave

_build = {"t": 0.0, "id": ""}
WS_PROTOCOL, WS_TOKEN_PREFIX = "dockly", "dockly-token."


def build_id() -> str:
    """Changes whenever a panel file changes on disk. Phones reload themselves when it changes,
    so updating Dockly never needs a manual refresh on the phone. Checked at most once a second."""
    if time.monotonic() - _build["t"] > 1:
        try:
            _build["id"] = str(max(p.stat().st_mtime_ns for p in (ROOT / "panel").iterdir() if p.is_file()))
        except (OSError, ValueError):
            pass
        _build["t"] = time.monotonic()
    return _build["id"]


@router.websocket("/ws")
async def ws_metrics(ws: WebSocket):
    # The panel sends its token as a WebSocket subprotocol ("dockly-token.<token>"), never in the URL, where it would end up
    # in logs and history. "?token=" still works for a panel that has not reloaded yet; the device cookie is the usual path.
    offered = ws.scope.get("subprotocols") or []
    token = next((p[len(WS_TOKEN_PREFIX):] for p in offered if p.startswith(WS_TOKEN_PREFIX)), None) or ws.query_params.get("token")
    source = "token"
    if not token:
        token, source = ws.cookies.get(COOKIE), "cookie"
    dev = authenticate(token, ws.scope.get("app"))
    if not dev and source == "token" and ws.cookies.get(COOKIE):
        token, source = ws.cookies[COOKIE], "cookie"
        dev = authenticate(token, ws.scope.get("app"))
    if not dev:
        await ws.close(code=4401)
        return
    if source == "cookie" and not _same_origin(ws.headers):   # cross-site WebSocket hijacking
        await ws.close(code=4403)
        return
    await ws.accept(subprotocol=WS_PROTOCOL if WS_PROTOCOL in offered else None)
    # Track real phones (connected to the phone app, not the editor's preview iframe) for the Settings status chip
    me = None
    if ws.scope.get("app") is phone:
        ua = ws.headers.get("user-agent", "")
        ip = ws.client.host if ws.client else "?"
        me = {"ip": ip, "since": time.time(), "device": dev["id"], "name": device_name(ua) if dev["id"] == "legacy" else dev["name"]}
        if dev["id"] != "legacy":
            dev["last_ip"] = ip
        phones.append(me)
        presence["ever"] = True
        print(f"[dockly] phone connected: {me['name']} ({ip})", flush=True)
    wake = asyncio.Event()
    _wakers.add(wake)
    last_full, last_sig, last_pos, last_pos_at = 0.0, None, 0.0, 0.0
    last_sent, last_media_at, is_editor = {}, 0.0, ws.scope.get("app") is admin
    if is_editor:
        _full_clients["n"] += 1
        _snap["t"] = 0.0                       # re-measure everything for the editor's preview right away
    try:
        while True:
            # Re-check every tick so "Rotate token" really disconnects phones that are already connected.
            if not authenticate(token, ws.scope.get("app")):   # revoked / rotated -> disconnect
                await ws.close(code=4401)
                return
            now = time.monotonic()
            if now - last_full >= 1.0:
                # v = layout version (phone re-fetches layout when it changes), build = panel code version (phone reloads)
                data = await get_snapshot()
                first = not last_sent
                changed, last_sent = _delta(data, last_sent, now - last_media_at > 10)
                if changed.get("media") is not None or first:
                    last_media_at = now
                changed["ts"] = data.get("ts")
                await ws.send_json({"type": "metrics", "data": changed, "delta": not first, "v": cfg.version, "build": build_id()})
                m = data.get("media")
                last_full, last_sig, last_pos, last_pos_at = now, _media_sig(m, data.get("volume")), (m or {}).get("position", 0.0), now
            elif _media_needed():
                # quick path (2 Hz): push only when the track, play state, volume... changed, or the position jumped
                m, vol = await get_media_state()
                sig = _media_sig(m, vol)
                expected = last_pos + ((now - last_pos_at) if m and m.get("playing") else 0.0)
                if sig != last_sig or (m and abs(m["position"] - expected) > 1.8):
                    await ws.send_json({"type": "media", "media": m, "volume": vol})
                    last_sig, last_pos, last_pos_at = sig, (m or {}).get("position", 0.0), now
            try:
                await asyncio.wait_for(wake.wait(), 0.5 if _media_needed() else 1.0)   # no media card: nothing to poll between ticks
            except asyncio.TimeoutError:
                pass
            wake.clear()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        _wakers.discard(wake)
        if is_editor:
            _full_clients["n"] = max(0, _full_clients["n"] - 1)
        if me in phones:
            phones.remove(me)
            presence["last"] = time.time()
            print(f"[dockly] phone disconnected: {me['name']} ({me['ip']})", flush=True)
            try:
                cfg.flush()            # remember "last seen" of paired phones
            except Exception:
                pass


# ---------- phone app: panel + token API, nothing else ----------
phone = FastAPI(title="Dockly Phone API", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
phone.add_middleware(GZipMiddleware, minimum_size=700)   # the panel's files and JSON shrink to about a third on the wire
phone.include_router(router)


def _harden(response, framing: str):
    ct = response.headers.get("content-type", "")
    if ct.startswith(("application/javascript", "text/javascript", "text/css")) and "charset" not in ct:
        response.headers["content-type"] = ct + "; charset=utf-8"   # never let a browser guess the encoding: a label like "Terminal ⇄" must not turn into mojibake
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = framing
    return response


def _revalidate(response, path: str, versioned: bool = False):
    """The page itself (and unversioned files) must be revalidated on every load. Without this, Chrome/WebView may
    serve a cached old index.html next to a freshly updated .js file and the app breaks after an update.
    The panel's own files are requested as file.js?v=<build>: that URL changes whenever any panel file changes, so such a
    request can be cached for good and a reload downloads nothing at all."""
    if path.startswith("/panel/") and versioned and not path.endswith("/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif not path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


_LOCAL_ASSET = re.compile(r'(<(?:script|link)\b[^>]*?\b(?:src|href)=")((?!https?:|//|/|data:|#)[^"?]+\.(?:js|css))(")')


def _panel_index():
    """index.html with every script / stylesheet URL stamped ?v=<build id>."""
    html = (ROOT / "panel" / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(_LOCAL_ASSET.sub(lambda m: f"{m.group(1)}{m.group(2)}?v={build_id()}{m.group(3)}", html), headers={"Cache-Control": "no-cache"})


@phone.middleware("http")
async def phone_cache(request: Request, call_next):
    response = await call_next(request)
    token = getattr(request.state, "dockly_cookie", None)
    if token and response.status_code < 400:
        set_device_cookie(response, token, secure=request.url.scheme == "https")
    return _harden(_revalidate(response, request.url.path, "v" in request.query_params), "DENY")


@phone.get("/panel/")
def phone_panel_index():
    return _harden(_panel_index(), "DENY")


phone.mount("/panel", StaticFiles(directory=ROOT / "panel", html=True), name="panel")


@phone.get("/")
def phone_root():
    return RedirectResponse("/panel/")


@phone.get("/pair")
def pair_page(request: Request, code: str = ""):
    """The QR code opens this. It does NOT spend the one-time code (a GET must not change anything: chat apps and browsers
    fetch links to preview them, which used to burn the code before the phone could use it). The page claims the code with a POST
    from JavaScript, which link-preview robots do not run."""
    safe = "".join(ch for ch in (code or "").upper() if ch.isalnum())[:16]
    page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Dockly</title>"
            "<body style='background:#0b0f17;color:#fff;font:16px system-ui;display:flex;flex-direction:column;gap:14px;align-items:center;justify-content:center;height:100vh;text-align:center;padding:24px'>"
            "<div id=m>Pairing this phone...</div><noscript>Turn on JavaScript to pair this phone.</noscript>"
            "<button id=b hidden style='padding:12px 26px;border-radius:12px;border:0;background:#4f9dff;color:#fff;font:600 16px system-ui'>Pair this phone</button><script>"
            "const code=" + json.dumps(safe) + ",m=document.getElementById('m'),b=document.getElementById('b');"
            "async function go(){m.textContent='Pairing this phone...';b.hidden=true;try{const r=await fetch('/api/pair/claim',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({code})});"
            "if(r.status===429){m.textContent='Too many tries. Wait a minute.';b.hidden=false;return}"
            "if(!r.ok){location.replace('/panel/?pair=expired');return}"
            "const j=await r.json();try{localStorage.setItem('dockly-token',j.token)}catch(e){}location.replace('/panel/')}catch(e){m.textContent='Could not reach your PC.';b.hidden=false}}"
            "b.onclick=go;go()</script>")
    return HTMLResponse(page, headers={"Cache-Control": "no-store"})


@phone.post("/api/pair/claim")
async def pair_claim(request: Request):
    """Claim a one-time code (the /pair page calls this, and so does typing the code by hand on an iPhone Home Screen app).
    Only FAILED tries count against the caller's IP, so a stranger guessing codes cannot lock the real phone out for everyone."""
    ip = client_ip(request)
    if claim_limiter.blocked(ip):
        raise HTTPException(429, "too many attempts, wait a minute")
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "bad request")
    token = claim_code(str(body.get("code", "")) if isinstance(body, dict) else "", request.headers.get("user-agent", ""))
    if not token:
        claim_limiter.hit(ip)
        raise HTTPException(410, "That code was already used or has expired. Show a new one on the PC.")
    resp = JSONResponse({"ok": True, "token": token}, headers={"Cache-Control": "no-store"})
    set_device_cookie(resp, token, secure=request.url.scheme == "https")
    return resp


# ---------- admin app: localhost only + anti drive-by guard ----------
admin = FastAPI(title="Dockly Admin", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)


def _allowed_hosts() -> set[str]:
    p = cfg.data["admin_port"]
    return {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}"}


@admin.middleware("http")
async def admin_guard(request: Request, call_next):
    def deny(msg):
        return JSONResponse({"detail": msg}, status_code=403)

    if request.client is None or request.client.host not in LOCAL_HOSTS:
        return deny("admin is only available on this computer")
    # DNS rebinding: a hostile domain pointing at 127.0.0.1 still sends its own name in Host.
    if request.headers.get("host", "").lower() not in _allowed_hosts():
        return deny("bad Host header")
    if any(request.url.path.startswith(p) for p in guard_exempt):   # e.g. a browser userscript posting with its own secret
        return _revalidate(await call_next(request), request.url.path)
    # CSRF: another site's page can fire requests at localhost; browsers label them with Origin / Sec-Fetch-Site.
    origin = request.headers.get("origin")
    if origin is not None and origin.lower() not in {f"http://{h}" for h in _allowed_hosts()}:
        return deny("cross-origin request blocked")
    site = request.headers.get("sec-fetch-site", "same-origin")
    # A link to Settings clicked on another page (chat, docs, mail) is a harmless top-level GET: the other site cannot read
    # the result, and the page itself then talks to us same-origin. Anything else cross-site (fetch, iframe, form POST) stays blocked.
    top_level_page = (request.method == "GET" and request.headers.get("sec-fetch-mode") == "navigate"
                      and request.headers.get("sec-fetch-dest") == "document" and not request.url.path.startswith("/api/"))
    if site not in ("same-origin", "none") and not top_level_page:
        return deny("cross-site request blocked")
    # A plain <form>/text/plain cross-site POST needs no CORS preflight; a JSON content-type does.
    if request.method == "PUT" and "application/json" not in request.headers.get("content-type", ""):
        return deny("JSON body required")
    return _revalidate(await call_next(request), request.url.path)


# registered AFTER admin_guard so it is the outer layer: refusals get the headers too
@admin.middleware("http")
async def admin_headers(request: Request, call_next):
    return _harden(await call_next(request), "SAMEORIGIN")   # the editor's own live preview frames /panel/ from the same origin


admin.add_middleware(GZipMiddleware, minimum_size=700)
admin.include_router(router)


@admin.get("/api/browsers")
async def admin_browsers():
    """Settings -> Browser button: this PC's default browser and which others are installed (for the picker + its logo)."""
    def look():
        have = set(browsers.installed())
        return {"default": browsers.default_key(),
                "items": [{"key": k, "label": b["label"], "installed": k in have} for k, b in browsers.BROWSERS.items()]}
    return await asyncio.to_thread(look)


@admin.get("/api/geo")
async def admin_geo():
    """Settings: 'Use my location' (city from this PC's public IP)."""
    here = await asyncio.to_thread(weather.locate)
    if not here:
        raise HTTPException(503, "could not find this PC's location")
    return here


@admin.get("/api/geocode")
async def admin_geocode(q: str = ""):
    """Settings: city name -> lat/lon, looked up by the PC."""
    hit = await asyncio.to_thread(weather.geocode, q)
    if not hit:
        raise HTTPException(404, "city not found")
    return hit


@admin.get("/api/settings")
def get_settings():
    data = dict(cfg.data)
    for k in ("token", "devices", "legacy_phone_token"):   # never leave the PC through the editor
        data.pop(k, None)
    data["_rev"] = cfg.version   # the editor sends this back; a save from an out-of-date copy is refused (see put_settings)
    return data


@admin.put("/api/settings")
async def put_settings(request: Request):
    raw = await request.body()
    if len(raw) > MAX_SETTINGS_BYTES:
        raise HTTPException(413, "settings too large")
    try:
        body = json.loads(raw)
        rev = body.pop("_rev", None) if isinstance(body, dict) else None
        # An editor tab that was opened before the layout last changed must not silently overwrite it with its old copy.
        if rev != cfg.version:
            raise HTTPException(409, "The layout changed since this Settings page was loaded. Reload the page (Ctrl+F5), then make your change again.")
        cfg.save(body)
    except (ValueError, UnicodeDecodeError) as e:  # JSONDecodeError is a ValueError
        raise HTTPException(400, f"invalid settings: {e}")
    return {"ok": True, "rev": cfg.version, "note": "restart the agent if you changed a port or lan_enabled"}


# ---------- Claude Code approvals: the hook (claude_hook.py) asks here, the phone answers ----------
@admin.post("/api/claude/hook/permission")
async def cc_hook_permission(request: Request):
    """Called by Claude Code's PermissionRequest hook on THIS PC. Waits for the phone's answer; "none" = let the terminal ask."""
    try:
        b = await request.json()
        sid, tool = str(b.get("session_id", "")), str(b.get("tool_name", ""))
    except (ValueError, AttributeError):
        return {"decision": "none"}
    c = cfg.data["claude"]
    if not c["approve"] or not phones:        # off, or no phone connected to answer: don't make Claude wait
        return {"decision": "none"}
    item = claude_control.add_pending(sid, tool, b.get("tool_input") or {}, str(b.get("cwd", "")), b.get("suggestions"))
    if item is None:                           # too many waiting already: let the terminal ask
        return {"decision": "none"}
    push_now()
    try:
        end = time.monotonic() + c["approve_timeout"]
        while not item["decision"] and time.monotonic() < end:
            if await request.is_disconnected():    # answered in the terminal meanwhile: Claude closed the connection
                break
            try:
                await asyncio.wait_for(item["event"].wait(), 0.5)
            except asyncio.TimeoutError:
                pass
    finally:
        claude_control.pending.pop(item["id"], None)
        push_now()
    if item["decision"] == "always":
        return {"decision": "allow", "rules": claude_control.session_rules(item)}
    return {"decision": item["decision"] or "none"}


@admin.get("/api/claude/hook")
def cc_hook_status():
    return {"installed": claude_control.hook_installed(), "cli": bool(claude_control.claude_cli())}


@admin.post("/api/claude/hook")
def cc_hook_install():
    try:
        claude_control.install_hook()
    except claude_control.LaunchError as e:
        raise HTTPException(500, str(e))
    _cc["t"] = 0.0
    return {"ok": True}


@admin.delete("/api/claude/hook")
def cc_hook_remove():
    claude_control.remove_hook()
    _cc["t"] = 0.0
    return {"ok": True}


# Your own versions of the templates: whatever you change on a page that came from a template is remembered here and
# becomes what that template gives you next time (Templates -> Add / Replace). Pure data for the editor, git-ignored.
USER_TEMPLATES = DATA / "templates.local.json"


@admin.get("/api/templates/user")
async def get_user_templates():
    try:
        return json.loads(USER_TEMPLATES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@admin.put("/api/templates/user")
async def put_user_templates(request: Request):
    raw = await request.body()
    if len(raw) > MAX_SETTINGS_BYTES:
        raise HTTPException(413, "too large")
    try:
        data = validate_user_templates(json.loads(raw))
    except ValueError as e:
        raise HTTPException(400, str(e))
    tmp = USER_TEMPLATES.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, USER_TEMPLATES)
    return {"ok": True}


STARTED = {"at": time.time(), "lan": cfg.data["lan_enabled"], "port": cfg.data["port"]}   # what THIS process is running with


@admin.get("/api/health")
def health():
    """"Is the agent answering?" (the supervisor and the second-start check use this, not just "is the port open")."""
    return {"ok": True, "version": __version__, "uptime": round(time.time() - STARTED["at"]), "pid": os.getpid()}


@admin.post("/api/restart")
def restart():
    """Restart the agent so a changed port / Wi-Fi setting takes effect. The new copy waits until this one has let go of the ports."""
    if os.environ.get("DOCKLY_SUPERVISED"):                  # a supervisor (run.py --watch) starts the new copy itself
        threading.Timer(0.8, lambda: os._exit(75)).start()   # 75 = "restart me"
        return {"ok": True}
    kw = {"creationflags": 0x00000008 | 0x00000200} if sys.platform == "win32" else {"start_new_session": True}   # detached: survives this process
    log = open(DATA / "dockly.log", "a", encoding="utf-8")
    subprocess.Popen(launch_argv() + ["--no-browser", "--restart"], cwd=str(DATA), stdin=subprocess.DEVNULL,
                     stdout=log, stderr=log, close_fds=True, **kw)
    threading.Timer(0.8, lambda: os._exit(0)).start()        # let this reply reach the browser first
    return {"ok": True}


def setup_hints() -> list[str]:
    """What is missing on this PC for the media, volume and window features, said as what to install (Linux and macOS).
    Settings -> Connect phone shows these, so a missing tool is never a silent "not available"."""
    system, hints = platform.system(), []
    if system == "Linux":
        if not nowplaying.AVAILABLE:
            hints.append("What's Playing needs playerctl: sudo apt install playerctl (dnf / pacman: playerctl).")
        if not volume.AVAILABLE:
            hints.append("Volume needs wpctl (PipeWire), pactl (PulseAudio) or amixer (ALSA): sudo apt install wireplumber, pulseaudio-utils or alsa-utils.")
        if not winfocus.AVAILABLE:
            hints.append("Jumping to an open window needs wmctrl or xdotool: sudo apt install wmctrl.")
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or os.environ.get("WAYLAND_DISPLAY"):
            hints.append("This is a Wayland session: jumping to an open window only reaches apps that run through XWayland; "
                         "other buttons open the app again instead.")
    elif system == "Darwin" and not nowplaying.AVAILABLE:
        hints.append("What's Playing needs osascript, which is part of macOS: check that /usr/bin/osascript is there.")
    return hints


@admin.get("/api/status")
def status():
    return {"started": STARTED["at"], "running_lan": STARTED["lan"], "running_port": STARTED["port"], "phones": [{"ip": p["ip"], "since": p["since"], "name": p.get("name", "")} for p in phones], "ever_connected": presence["ever"],
            "last_seen": presence["last"], "version": __version__,
            "supervised": bool(os.environ.get("DOCKLY_SUPERVISED")), "restarts": int(os.environ.get("DOCKLY_RESTARTS", "0") or 0),
            "last_exit": os.environ.get("DOCKLY_LAST_EXIT", ""),
            "media_support": {"now_playing": nowplaying.AVAILABLE, "volume": volume.AVAILABLE, "volume_error": volume.last_error,
                              "window_focus": winfocus.AVAILABLE, "hints": setup_hints()}}


@admin.get("/api/pair")
def pair_info():
    port = cfg.data["port"]
    return {"admin_token": cfg.data["token"],      # only for this PC's own editor (live preview, Test buttons); never in a QR
            "lan_enabled": cfg.data["lan_enabled"], "lan_ip": lan_ip(), "hostname": socket.gethostname(),
            "tailscale": tailscale.info(max_age=0), "port": port, "admin_port": cfg.data["admin_port"]}


def _pair_urls(code: str) -> dict:
    port = cfg.data["port"]
    lan = cfg.data["lan_enabled"]
    ts = tailscale.info()
    return {"tailscale_url": f"http://{ts['ip']}:{port}/pair?code={code}" if lan and ts["ip"] else None,
            "usb_url": f"http://127.0.0.1:{port}/pair?code={code}",
            "wifi_url": f"http://{lan_ip()}:{port}/pair?code={code}" if lan else None,
            # survives the PC getting a new IP (iPhone resolves *.local names through Bonjour)
            "name_url": f"http://{socket.gethostname()}.local:{port}/pair?code={code}" if lan else None}


@admin.post("/api/pair/new")
def pair_new():
    """A fresh ONE-TIME code (valid 10 minutes, works once). Scan it, or type it on the phone."""
    code = new_pair_code()
    return {"code": code, "display": f"{code[:4]}-{code[4:]}", "expires_in": PAIR_TTL, **_pair_urls(code)}


@admin.get("/api/pair/qr.svg")
def pair_qr(code: str = "", via: str = ""):
    if code not in pair_codes:
        raise HTTPException(404, "unknown or used code")
    urls = _pair_urls(code)
    target = (urls["tailscale_url"] if via == "tailscale" else None) or urls["wifi_url"] or urls["usb_url"]
    img = qrcode.make(target, image_factory=qrcode.image.svg.SvgPathImage, box_size=12)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


@admin.get("/api/devices")
def list_devices():
    online = {p.get("device") for p in phones}
    out = [{"id": d["id"], "name": d["name"], "created": d["created"], "last_seen": d["last_seen"], "online": d["id"] in online,
            "role": d.get("role", "full"), "expire_days": d.get("expire_days", 0),
            "ip": next((p["ip"] for p in phones if p.get("device") == d["id"]), d.get("last_ip", "")),
            "since": next((p["since"] for p in phones if p.get("device") == d["id"]), None)}
           for d in cfg.data.get("devices", [])]
    if cfg.data.get("legacy_phone_token", True):
        leg = next((p for p in phones if p.get("device") == "legacy"), None)
        out.insert(0, {"id": "legacy", "name": (leg["name"] + " · " if leg else "") + "old reusable link (retired by your next pairing)", "created": None,
                       "last_seen": None, "online": leg is not None, "ip": leg["ip"] if leg else "", "since": leg["since"] if leg else None})
    return out


@admin.put("/api/devices/{device_id}")
async def update_device(device_id: str, request: Request):
    """What this phone may do (role) and when it is forgotten (days without use, 0 = never)."""
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(400, "bad request")
    role, days = (body or {}).get("role", "full"), (body or {}).get("expire_days", 0)
    if role not in ROLES or not isinstance(days, int) or isinstance(days, bool) or not 0 <= days <= 365:
        raise HTTPException(400, "role must be view / buttons / full and expire_days 0-365")
    dev = next((d for d in cfg.data.get("devices", []) if d["id"] == device_id), None)
    if not dev:
        raise HTTPException(404, "no such device")
    dev["role"], dev["expire_days"] = role, days
    cfg.flush()
    return {"ok": True}


@admin.get("/api/actionlog")
def get_action_log():
    return list(action_log)[::-1][:60]


@admin.delete("/api/devices/{device_id}")
def delete_device(device_id: str):
    if not cfg.remove_device(device_id):
        raise HTTPException(404, "no such device")
    return {"ok": True}


@admin.post("/api/token/rotate")
def rotate():
    cfg.rotate_token()
    pair_codes.clear()
    return {"ok": True}


admin.mount("/panel", StaticFiles(directory=ROOT / "panel", html=True), name="panel")
admin.mount("/settings", StaticFiles(directory=ROOT / "settings", html=True), name="settings")


@admin.get("/")
def admin_root():
    return RedirectResponse("/settings/")


# optional private extension (not part of the repo)
try:
    from . import local_ext
except ImportError:
    local_ext = None
if local_ext is not None:
    try:
        local_ext.setup(sys.modules[__name__])
    except Exception as e:  # a broken private extension must never stop Dockly itself
        print(f"[dockly] local_ext failed to load: {type(e).__name__}: {e}", flush=True)
