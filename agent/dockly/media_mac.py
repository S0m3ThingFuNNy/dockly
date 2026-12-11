"""Now Playing + controls on macOS for Spotify and Apple Music, through AppleScript (`osascript`, built in).

The first time, macOS asks to let Terminal / Python control Spotify or Music (System Settings -> Privacy & Security ->
Automation): allow it. Same API as the Windows backend in nowplaying.py: players(), pause(sid), control(cmd, arg, sid), art(sid).
Everything degrades to "nothing playing" when an app is not running.
"""
import asyncio
import os
import shutil
import subprocess
import tempfile

APPS = ("Spotify", "Music")
SEP = "||"
_arts: dict = {}                 # sid -> {"key", "id", "bytes", "type"}
_seq = {"id": 0, "cur": ""}


def available() -> bool:
    return shutil.which("osascript") is not None


def _run(args: list[str], timeout: float = 3.0):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _script(src: str, timeout: float = 3.0):
    return _run(["osascript", "-e", src], timeout)


def _running(app: str) -> bool:
    return _run(["pgrep", "-x", app], 1.5) is not None


def _info_script(app: str) -> str:
    dur = "(duration of current track) / 1000" if app == "Spotify" else "(duration of current track)"
    return (f'tell application "{app}" to return (name of current track) & "{SEP}" & (artist of current track) & "{SEP}" & '
            f'(album of current track) & "{SEP}" & (player state as string) & "{SEP}" & (player position as string) & "{SEP}" & ({dur} as string)')


# Apple Music hands over the cover itself; it is written to a temporary file because osascript can only print text.
# Spotify only gives a web address for its covers, and Dockly fetches nothing from the internet, so Spotify shows none.
_ART_SCRIPT = """tell application "Music"
  set d to raw data of artwork 1 of current track
end tell
set f to open for access (POSIX file "{path}") with write permission
set eof f to 0
write d to f
close access f"""


def _load_art(app: str, key: str) -> None:
    entry = _arts.setdefault(app, {"key": None, "id": 0, "bytes": None, "type": "image/jpeg"})
    if entry["key"] == key:
        return
    entry["key"], entry["bytes"] = key, None
    if app != "Music":
        return
    fd, path = tempfile.mkstemp(prefix="dockly-art-")
    os.close(fd)
    try:
        if _script(_ART_SCRIPT.replace("{path}", path.replace('"', ""))) is not None:
            with open(path, "rb") as fh:
                data = fh.read(4_000_001)
            if 0 < len(data) <= 4_000_000:
                entry["bytes"] = data
                entry["type"] = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
                _seq["id"] += 1
                entry["id"] = _seq["id"]
    except OSError:
        entry["bytes"] = None
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _players_sync() -> list[dict]:
    out = []
    for app in APPS:
        if not _running(app):
            continue
        raw = _script(_info_script(app))
        if not raw:
            continue
        parts = (raw.split(SEP) + [""] * 6)[:6]
        title, artist, album, state, pos, dur = parts
        if not title and not artist:
            continue
        try:
            position, duration = float(pos.replace(",", ".") or 0), float(dur.replace(",", ".") or 0)
        except ValueError:
            position, duration = 0.0, 0.0
        _load_art(app, f"{title}|{artist}|{album}")
        entry = _arts.get(app) or {}
        out.append({
            "sid": app, "current": False, "shuffle": None, "repeat": None,
            "title": title, "artist": artist, "album": album, "app": app, "label": "Apple Music" if app == "Music" else app,
            "playing": state.lower().startswith("play"), "position": round(position, 1), "duration": round(duration, 1),
            "art": entry.get("id", 0) if entry.get("bytes") else 0, "can_next": True, "can_prev": True, "can_seek": duration > 0,
        })
    out.sort(key=lambda d: not d["playing"])
    if out:
        out[0]["current"] = True
        _seq["cur"] = out[0]["sid"]
    return out


async def players() -> list[dict]:
    if os.environ.get("DOCKLY_NO_MEDIA") or not available():
        return []
    try:
        return await asyncio.to_thread(_players_sync)
    except Exception:
        return []


async def current():
    p = await players()
    return p[0] if p else None


def art(sid: str | None = None):
    e = _arts.get(sid or _seq["cur"]) or {}
    return e.get("bytes"), e.get("type", "image/jpeg")


async def pause(sid: str) -> bool:
    if sid not in APPS or not available():
        return False
    return await asyncio.to_thread(lambda: _script(f'tell application "{sid}" to pause') is not None)


async def control(cmd: str, arg: float | None = None, sid: str | None = None) -> bool:
    if not available():
        return False
    app = sid if sid in APPS else next((a for a in APPS if _running(a)), None)
    if not app:
        return False
    if cmd == "playpause":
        src = f'tell application "{app}" to playpause'
    elif cmd == "next":
        src = f'tell application "{app}" to next track'
    elif cmd == "prev":
        src = f'tell application "{app}" to previous track'
    elif cmd == "seek" and arg is not None:
        src = f'tell application "{app}" to set player position to {float(arg)}'
    elif cmd == "shuffle":
        src = 'tell application "Spotify" to set shuffling to not shuffling' if app == "Spotify" else 'tell application "Music" to set shuffle enabled to not shuffle enabled'
    elif cmd == "repeat" and app == "Spotify":
        src = 'tell application "Spotify" to set repeating to not repeating'
    else:
        return False
    return await asyncio.to_thread(lambda: _script(src) is not None)
