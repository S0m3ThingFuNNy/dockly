"""Claude Code control for the phone: every running session, how much of its context and your usage window is used,
approve permission requests, open a session's window, and start / fork / stop background sessions with a chosen
model, effort and permission mode.

Where the data comes from (nothing here talks to the internet or reads your code):
  ~/.claude/sessions/<pid>.json     one file per running session (name, folder, status busy/idle, background or not)
  ~/.claude/projects/*/<id>.jsonl   the session transcripts: token usage of every reply, model, last messages
  `claude --bg ...`, `claude stop`  the official background-session commands

Approvals use Claude Code's own PermissionRequest hook (see claude_hook.py). It is ON by default (switch it off in
Settings), and Dockly only adds one clearly marked entry to ~/.claude/settings.json (with a backup).
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil

from . import claude_sessions, winfocus

NOWIN = 0x08000000 if sys.platform == "win32" else 0   # CREATE_NO_WINDOW
HOOK_MARK = "claude_hook.py"                             # identifies the one hook entry Dockly owns
HOOK_TIMEOUT = 135                                       # seconds Claude Code waits for the hook (max approval wait is 120)

MODELS = ["opus", "sonnet", "haiku", "opusplan"]         # aliases the launcher offers (any full model name also works)
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
PERMISSION_MODES = ["manual", "acceptEdits", "plan"]     # what a phone may start sessions with: never "bypass" / "auto"
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-\[\]]{0,59}$")
_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def claude_home() -> Path:
    return Path(os.environ.get("DOCKLY_CLAUDE_HOME") or Path.home() / ".claude")


def claude_cli() -> str | None:
    return shutil.which("claude")


# ---------------------------------------------------------------------------------------------------------------------
# Usage: tokens per reply, read incrementally from the transcripts (only files touched in the last 7 days)
# ---------------------------------------------------------------------------------------------------------------------
WEEK = 7 * 24 * 3600
FIVE_H = 5 * 3600
_files: dict[Path, dict] = {}          # transcript -> {pos, model, ctx, msgs{id: (ts, tokens, out)}}
_index = {"t": 0.0, "paths": {}}        # session id -> transcript path
_scan = {"t": 0.0, "running": False}


def _ts(s) -> float:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _read_new(path: Path, st: dict) -> None:
    """Parse only what was appended since last time (whole lines only)."""
    try:
        size = path.stat().st_size
    except OSError:
        return
    if size < st["pos"]:                                   # file was rewritten: start over
        st.update(pos=0, model="", ctx=0, msgs={})
    if size == st["pos"]:
        return
    with open(path, "rb") as f:
        f.seek(st["pos"])
        raw = f.read(size - st["pos"])
    end = raw.rfind(b"\n")
    if end < 0:
        return
    st["pos"] += end + 1
    for line in raw[: end + 1].decode("utf-8", "replace").splitlines():
        if '"usage"' not in line:
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        m = d.get("message") or {}
        u = m.get("usage")
        if d.get("type") != "assistant" or not isinstance(u, dict) or m.get("model") in (None, "<synthetic>"):
            continue
        fresh = int(u.get("input_tokens") or 0) + int(u.get("cache_creation_input_tokens") or 0)
        out = int(u.get("output_tokens") or 0)
        # one reply is written as several lines that repeat the same usage: keep it once, by message id
        st["msgs"][m.get("id") or d.get("uuid") or f"{st['pos']}:{len(st['msgs'])}"] = (_ts(d.get("timestamp")), fresh + out, out)
        if not d.get("isSidechain"):                        # context size = what the last main-thread request carried
            st["model"] = m.get("model", st["model"])
            st["ctx"] = fresh + int(u.get("cache_read_input_tokens") or 0)


def refresh(max_age: float = 4.0, wait: bool = False) -> None:
    """Bring the usage numbers up to date. The very first scan reads up to a week of transcripts, so it runs in the
    background (the cards say "counting..." meanwhile) instead of holding up the live stream; later calls are cheap."""
    now = time.time()
    if now - _scan["t"] < max_age or _scan["running"]:
        return
    if _scan["t"] == 0.0 and not wait:
        _scan["running"] = True
        threading.Thread(target=lambda: _do_refresh(), name="dockly-claude-scan", daemon=True).start()
        return
    _scan["running"] = True
    _do_refresh()


def _do_refresh() -> None:
    now = time.time()
    try:
        root = claude_home() / "projects"
        paths = {}
        for p in root.glob("*/*.jsonl"):
            try:
                if now - p.stat().st_mtime < WEEK:
                    paths[p.stem] = p
            except OSError:
                pass
        _index["paths"] = paths
        for p in list(paths.values()):            # the only writer; readers copy with list(...) (atomic), so nothing waits on a long scan
            st = _files.setdefault(p, {"pos": 0, "model": "", "ctx": 0, "msgs": {}})
            _read_new(p, st)
        _scan["t"] = time.time()
    finally:
        _scan["running"] = False


def _window(seconds: float) -> dict:
    """Tokens in the last `seconds` across every session, and when the oldest of them ages out."""
    cut = time.time() - seconds
    total = out = 0
    oldest = None
    for st in list(_files.values()):
        for ts, tok, o in list(st["msgs"].values()):
            if ts >= cut:
                total += tok
                out += o
                oldest = ts if oldest is None else min(oldest, ts)
    return {"tokens": total, "output": out, "resets_in": int(oldest + seconds - time.time()) if oldest else 0}


def context_window(model: str, ctx: int) -> int:
    """Size of the model's context window. Transcripts do not say whether the 1M variant is on, so a session that
    already holds more than 200k tokens must have it."""
    return 1_000_000 if ctx > 200_000 or "[1m]" in (model or "") else 200_000


# ---------------------------------------------------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------------------------------------------------
def _live_files() -> list[dict]:
    out = []
    for p in (claude_home() / "sessions").glob("*.json"):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        pid = d.get("pid")
        if isinstance(pid, int) and d.get("sessionId") and psutil.pid_exists(pid):
            out.append(d)
    return out


def known_folders(limit: int = 12) -> list[str]:
    """Folders a new session may start in: where your sessions run (or ran lately). A phone cannot name another path."""
    seen, out = set(), []
    for s in sorted(_live_files(), key=lambda d: -(d.get("updatedAt") or 0)):
        c = s.get("cwd")
        if c and c.lower() not in seen and Path(c).is_dir():
            seen.add(c.lower())
            out.append(c)
    for s in claude_sessions.snapshot(8):
        c = s.get("cwd")
        if c and c.lower() not in seen and Path(c).is_dir():
            seen.add(c.lower())
            out.append(c)
    return out[:limit]


def sessions(pending_by_session: dict | None = None) -> list[dict]:
    refresh()
    pending_by_session = pending_by_session or {}
    now = time.time()
    rows = []
    for d in _live_files():
        sid = d["sessionId"]
        path = _index["paths"].get(sid)
        st = _files.get(path) if path else None
        snippet = {}
        if path:
            try:
                snippet = claude_sessions._read(path, now) or {}
            except OSError:
                snippet = {}
        model = (st or {}).get("model", "")
        ctx = (st or {}).get("ctx", 0)
        win = context_window(model, ctx)
        total = sum(t for _ts_, t, _o in list((st or {"msgs": {}})["msgs"].values()))
        status = d.get("status") or "idle"
        state = "needs" if sid in pending_by_session else "working" if status == "busy" else "idle"
        if state == "idle" and snippet.get("state") == "done":
            state = "done"
        rows.append({
            "id": sid, "short": sid[:8], "name": d.get("name") or Path(d.get("cwd") or "").name or sid[:8],
            "cwd": d.get("cwd") or "", "kind": "background" if d.get("kind") in ("bg", "background") else "terminal",
            "where": d.get("entrypoint") or "", "state": state, "model": model, "ctx": ctx, "ctx_max": win,
            "tokens": total, "age": max(0, int(now - (d.get("updatedAt") or d.get("startedAt") or 0) / 1000)),
            "you": snippet.get("you", ""), "claude": snippet.get("claude", ""), "pending": len(pending_by_session.get(sid, [])),
        })
    order = {"needs": 0, "working": 1, "done": 2, "idle": 3}
    rows.sort(key=lambda r: (order.get(r["state"], 9), r["age"]))
    return rows


def usage() -> dict:
    refresh()
    return {"five_hour": _window(FIVE_H), "week": _window(WEEK), "counting": _scan["t"] == 0.0}


# ---------------------------------------------------------------------------------------------------------------------
# Open a session's window
# ---------------------------------------------------------------------------------------------------------------------
def _ancestors(pid: int) -> list[int]:
    chain = []
    try:
        p = psutil.Process(pid)
        for _ in range(12):
            chain.append(p.pid)
            p = p.parent()
            if p is None:
                break
    except psutil.Error:
        pass
    return chain


def focus_session(session_id: str) -> str:
    """Bring the window running this session to the front. Returns "focused", "attached" (background session: opened a
    terminal on it) or "" if no window was found."""
    if not winfocus.AVAILABLE:
        return ""
    d = next((x for x in _live_files() if x["sessionId"] == session_id), None)
    if not d:
        return ""
    if d.get("kind") in ("bg", "background"):
        short = session_id[:8]
        cli = claude_cli()
        if not cli:
            return ""
        if sys.platform != "win32":                              # a new terminal window is only known how to open on Windows
            return ""
        subprocess.Popen(["cmd", "/c", "start", "", "cmd", "/k", cli, "attach", short], creationflags=0, cwd=d.get("cwd") or None)
        return "attached"
    folder = Path(d.get("cwd") or "").name.lower()
    wins = winfocus.find_windows_by_pid(set(_ancestors(d["pid"])))
    if len(wins) > 1 and folder:                           # one VS Code process owns several windows: pick the folder's
        named = [w for w in wins if folder in w[1].lower()]
        wins = named or wins
    if not wins and folder:                                  # no parent window (e.g. detached): look for the folder in a title
        wins = [w for w in winfocus.find_windows("title:" + folder)]
    if not wins:
        return ""
    winfocus.raise_window(wins[0][0])
    return "focused"


# ---------------------------------------------------------------------------------------------------------------------
# Start / fork / stop (background sessions are Claude Code's own `claude --bg`)
# ---------------------------------------------------------------------------------------------------------------------
class LaunchError(ValueError):
    pass


def launch(cwd: str = "", model: str = "", effort: str = "", mode: str = "manual", prompt: str = "", name: str = "",
           resume: str = "", fork: bool = True) -> dict:
    """Start a background session, or fork a running one into a background session with another model / effort."""
    cli = claude_cli()
    if not cli:
        raise LaunchError("the claude command was not found on this PC")
    if resume:
        if not _ID_RE.match(resume):
            raise LaunchError("bad session id")
        src = next((x for x in _live_files() if x["sessionId"] == resume), None) or {}
        cwd = src.get("cwd") or cwd
    norm = lambda x: os.path.normcase(os.path.normpath(x))
    match = next((f for f in known_folders(50) if cwd and norm(f) == norm(cwd)), None)
    if not match:
        raise LaunchError("that folder is not one of your Claude Code project folders")
    cwd = match                                              # always the folder Dockly itself listed, never the phone's spelling
    if model and not _MODEL_RE.match(model):
        raise LaunchError("bad model name")
    if effort and effort not in EFFORTS:
        raise LaunchError("bad effort level")
    if mode not in PERMISSION_MODES:
        raise LaunchError("permission mode not allowed from the phone")
    prompt = (prompt or "").strip()[:2000]
    if not prompt and not resume:
        raise LaunchError("write a first message for the new session")
    args = [cli, "--bg", "--permission-mode", mode]
    if name:
        args += ["-n", re.sub(r"[^\w .\-]", "", name)[:40] or "dockly"]
    if model:
        args += ["--model", model]
    if effort:
        args += ["--effort", effort]
    if resume:
        args += ["--resume", resume] + (["--fork-session"] if fork else [])
    if prompt:
        args.append(prompt if not prompt.startswith("-") else " " + prompt)
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=60, creationflags=NOWIN, encoding="utf-8", errors="replace")
    text = (p.stdout or "") + (p.stderr or "")
    if p.returncode != 0:
        raise LaunchError(re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text).strip()[:200] or "claude could not start the session")
    m = re.search(r"backgrounded\s*·\s*([0-9a-f]{8})", text)
    return {"ok": True, "id": m.group(1) if m else ""}


_SID = re.compile(r"^[0-9A-Fa-f-]{8,40}$")
THREAD_TAIL = 700 * 1024


def thread(session_id: str, limit: int = 16) -> dict:
    """The recent conversation of one session for the phone's thread view: [{role, text, tools:[{name, desc}], ts}].
    Read-only, from the transcript the session itself writes (the last ~700 KB of it)."""
    if not _SID.match(session_id or ""):
        raise LaunchError("bad session id")
    refresh()
    path = _index["paths"].get(session_id)
    if not path:
        raise FileNotFoundError("no transcript for that session yet")
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - THREAD_TAIL))
        lines = f.read().decode("utf-8", "replace").splitlines()
    if size > THREAD_TAIL:
        lines = lines[1:]                                   # the first line is probably cut in half
    turns, branch, results = [], "", {}
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        t = d.get("type")
        if t not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
            continue
        branch = d.get("gitBranch") or branch
        content = (d.get("message") or {}).get("content")
        ts = _ts(d.get("timestamp"))
        if t == "user":
            for b in content if isinstance(content, list) else []:             # what a tool printed (kept short)
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    out = claude_sessions._text(b.get("content")).strip()
                    if out:
                        results[b.get("tool_use_id")] = " ".join(out.split())[:200]
            text = claude_sessions._text(content).strip()
            if text and not text.startswith("<"):           # tool results and injected system reminders are not "you"
                turns.append({"role": "you", "text": text[:700], "tools": [], "ts": ts})
            continue
        blocks = content if isinstance(content, list) else [{"type": "text", "text": content}] if isinstance(content, str) else []
        text = " ".join(b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text").strip()
        tools = [{"name": str(b.get("name", ""))[:40], "desc": summarize(b.get("name", ""), b.get("input"))[:160], "id": b.get("id"), "diff": _diff_size(b.get("name"), b.get("input"))}
                 for b in blocks if isinstance(b, dict) and b.get("type") == "tool_use"]
        if not text and not tools:
            continue
        if turns and turns[-1]["role"] == "claude":         # one reply is written as several lines: keep it as one turn
            last = turns[-1]
            last["text"] = (last["text"] + ("\n\n" if last["text"] and text else "") + text)[:900]
            last["tools"] = (last["tools"] + tools)[-6:]
            last["ts"] = ts or last["ts"]
        else:
            turns.append({"role": "claude", "text": text[:900], "tools": tools[-6:], "ts": ts})
    for turn in turns:
        for tool in turn["tools"]:
            tool["out"] = results.get(tool.pop("id", None), "")
    return {"id": session_id, "branch": branch, "turns": turns[-max(1, min(30, limit)):]}


def _diff_size(name, tool_input) -> str:
    """"+3 -1" for an Edit, "+40" for a Write: how big a change Claude made (never the file content)."""
    ti = tool_input if isinstance(tool_input, dict) else {}
    lines = lambda v: len(str(v).splitlines()) if v else 0
    if name in ("Edit", "MultiEdit") and ("old_string" in ti or "new_string" in ti):
        return f"+{lines(ti.get('new_string'))} -{lines(ti.get('old_string'))}"
    if name == "Write" and ti.get("content"):
        return f"+{lines(ti['content'])}"
    return ""


def stop_session(session_id: str) -> bool:
    """Stop a BACKGROUND session (the conversation is kept). Sessions you started in a terminal are never stopped from here."""
    d = next((x for x in _live_files() if x["sessionId"] == session_id), None)
    cli = claude_cli()
    if not d or d.get("kind") not in ("bg", "background") or not cli:
        return False
    p = subprocess.run([cli, "stop", session_id[:8]], capture_output=True, text=True, timeout=30, creationflags=NOWIN)
    return p.returncode == 0


# ---------------------------------------------------------------------------------------------------------------------
# Type into a running terminal session (Windows): see console_type.py for how
# ---------------------------------------------------------------------------------------------------------------------
MAX_TYPE = 2000
DETACHED = 0x00000008 if sys.platform == "win32" else 0   # DETACHED_PROCESS: the helper starts with no console of its own
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")


def clean_typed(text) -> str:
    """One line of plain text: newlines become spaces and every control character (Esc, Ctrl+..., Tab) is dropped, so
    the phone can only ever type words into Claude's prompt, never press a key that answers a menu or interrupts."""
    text = re.sub(r"[\r\n  ]+", " ", str(text or ""))
    return _CTRL.sub("", text).strip()[:MAX_TYPE]


def type_text(session_id: str, text: str) -> None:
    """Type `text` + Enter into the prompt of a running terminal session. Raises LaunchError with a phone-readable reason."""
    if sys.platform != "win32":
        raise LaunchError("typing to a session is only supported on Windows")
    if not _ID_RE.match(session_id or ""):
        raise LaunchError("unknown session")
    text = clean_typed(text)
    if not text:
        raise LaunchError("nothing to send")
    d = next((x for x in _live_files() if x["sessionId"] == session_id), None)
    if not d:
        raise LaunchError("that session is not running any more")
    if d.get("kind") in ("bg", "background"):
        raise LaunchError("background sessions have no prompt to type into: open it first")
    if session_id in pending_by_session():
        raise LaunchError("answer its waiting request first (the keys would land in the permission menu)")
    try:                                                   # the pid in the file must still be Claude, not a reused pid
        name = psutil.Process(d["pid"]).name().lower()
    except psutil.Error:
        raise LaunchError("that session is not running any more")
    if "claude" not in name and "node" not in name:
        raise LaunchError("that session is not running any more")
    p = subprocess.run([sys.executable, "-m", "dockly.console_type", str(d["pid"])], input=text.encode("utf-8"),
                       capture_output=True, timeout=20, creationflags=DETACHED)
    if p.returncode != 0:
        raise LaunchError("could not reach that session's console")


# ---------------------------------------------------------------------------------------------------------------------
# Permission requests (from claude_hook.py) waiting for an answer from the phone
# ---------------------------------------------------------------------------------------------------------------------
pending: dict[str, dict] = {}   # request id -> {id, session, tool, summary, cwd, at, event, decision}
_seq = {"n": 0}


def summarize(tool: str, tool_input: dict) -> str:
    """One readable line for the phone: the command, the file, the URL..."""
    ti = tool_input if isinstance(tool_input, dict) else {}
    for key in ("command", "file_path", "path", "url", "pattern", "query", "prompt", "description"):
        if ti.get(key):
            return " ".join(str(ti[key]).split())[:240]
    return " ".join(json.dumps(ti, ensure_ascii=False).split())[:240]


MAX_PENDING = 20


def add_pending(session: str, tool: str, tool_input: dict, cwd: str, suggestions=None) -> dict | None:
    if len([i for i in pending.values() if not i["decision"]]) >= MAX_PENDING:
        return None
    _seq["n"] += 1
    rid = f"p{_seq['n']}"
    item = {"id": rid, "session": session, "tool": str(tool)[:60], "summary": summarize(tool, tool_input), "cwd": cwd or "",
            "at": time.time(), "decision": None, "event": asyncio.Event(),
            "suggestions": [s for s in (suggestions or []) if isinstance(s, dict)][:4]}
    pending[rid] = item
    return item


def decide(rid: str, decision: str) -> bool:
    item = pending.get(rid)
    if not item or decision not in ("allow", "deny", "always") or item["decision"]:
        return False
    if decision == "always" and not item["suggestions"]:
        decision = "allow"
    item["decision"] = decision
    item["event"].set()
    return True


def session_rules(item: dict) -> list[dict]:
    """"Always allow" = Claude Code's own suggested rule, but only for the rest of THIS session (nothing is written to disk)."""
    return [dict(s, destination="session") for s in item["suggestions"]]


def pending_by_session() -> dict[str, list]:
    out: dict[str, list] = {}
    for it in pending.values():
        if not it["decision"]:
            out.setdefault(it["session"], []).append(it)
    return out


def pending_public() -> list[dict]:
    return [{"id": it["id"], "session": it["session"], "tool": it["tool"], "summary": it["summary"], "cwd": it["cwd"],
             "age": int(time.time() - it["at"]), "always": bool(it["suggestions"])} for it in sorted(pending.values(), key=lambda i: i["at"]) if not it["decision"]]


# ---------------------------------------------------------------------------------------------------------------------
# The hook entry in ~/.claude/settings.json
# ---------------------------------------------------------------------------------------------------------------------
def _settings_path() -> Path:
    return claude_home() / "settings.json"


def _is_ours(entry) -> bool:
    return any(HOOK_MARK in (h.get("command") or "") for h in (entry.get("hooks") or []) if isinstance(h, dict))


def hook_command() -> str:
    py = sys.executable
    if py.lower().endswith("pythonw.exe"):                 # a hidden agent runs under pythonw: the hook needs stdout
        py = py[:-len("pythonw.exe")] + "python.exe"
    script = Path(__file__).resolve().parent / HOOK_MARK
    return f'"{py}" "{script}"'.replace("\\", "/")


def hook_installed() -> bool:
    try:
        s = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(_is_ours(e) for e in (s.get("hooks", {}).get("PermissionRequest") or []) if isinstance(e, dict))


def hook_is_current() -> bool:
    """True when the installed hook points at THIS copy of Dockly. After moving between a source folder and an installed copy
    (or a reinstall into another folder) the old entry would point at a file that is gone; start-up repairs it."""
    try:
        s = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(h.get("command") == hook_command() for e in (s.get("hooks", {}).get("PermissionRequest") or []) if isinstance(e, dict) and _is_ours(e)
               for h in (e.get("hooks") or []) if isinstance(h, dict))


def _write_settings(data: dict) -> None:
    p = _settings_path()
    tmp = p.with_name(p.name + ".dockly-tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def install_hook() -> None:
    p = _settings_path()
    try:
        raw = p.read_text(encoding="utf-8") if p.exists() else "{}"
        data = json.loads(raw)
    except (OSError, ValueError) as e:
        raise LaunchError(f"could not read {p.name}: {e}")
    if not isinstance(data, dict):
        raise LaunchError("settings.json is not a JSON object")
    if p.exists() and not hook_installed():                  # a second install must not overwrite the original backup
        backup = p.with_name(f"{p.name}.dockly-backup")
        if backup.exists():
            backup = p.with_name(f"{p.name}.dockly-backup-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(p, backup)
    hooks = data.setdefault("hooks", {})
    entries = [e for e in (hooks.get("PermissionRequest") or []) if not (isinstance(e, dict) and _is_ours(e))]
    entries.append({"hooks": [{"type": "command", "command": hook_command(), "timeout": HOOK_TIMEOUT}]})
    hooks["PermissionRequest"] = entries
    _write_settings(data)


def remove_hook() -> bool:
    p = _settings_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    hooks = data.get("hooks", {})
    entries = hooks.get("PermissionRequest") or []
    kept = [e for e in entries if not (isinstance(e, dict) and _is_ours(e))]
    if len(kept) == len(entries):
        return False
    if kept:
        hooks["PermissionRequest"] = kept
    else:
        hooks.pop("PermissionRequest", None)
    if not hooks:
        data.pop("hooks", None)
    _write_settings(data)
    return True
