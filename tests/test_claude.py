"""Tests for the Claude Code control features (sessions, usage, approvals, hook install, launching)."""
import io
import json
import os
import threading
import time

import pytest
from fastapi.testclient import TestClient

from dockly import claude_control, claude_hook, main

PHONE_HOST = "http://127.0.0.1:8765"
ADMIN_HOST = "http://127.0.0.1:8766"
SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throw-away ~/.claude with one running session (this very process) and a transcript."""
    monkeypatch.setenv("DOCKLY_CLAUDE_HOME", str(tmp_path))
    (tmp_path / "sessions").mkdir()
    proj = tmp_path / "projects" / "demo"
    proj.mkdir(parents=True)
    now = time.time()
    (tmp_path / "sessions" / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "sessionId": SID, "cwd": str(tmp_path), "kind": "interactive", "name": "demo", "status": "busy",
         "updatedAt": int(now * 1000), "startedAt": int(now * 1000)}), encoding="utf-8")
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 60))

    def reply(mid, inp, cache_new, cache_read, out, sidechain=False):
        return json.dumps({"type": "assistant", "timestamp": ts, "isSidechain": sidechain, "uuid": mid + "u",
                           "message": {"id": mid, "model": "claude-sonnet-5-5", "content": [{"type": "text", "text": "ok"}],
                                       "usage": {"input_tokens": inp, "cache_creation_input_tokens": cache_new,
                                                 "cache_read_input_tokens": cache_read, "output_tokens": out}}})
    lines = [reply("m1", 10, 1000, 0, 200), reply("m1", 10, 1000, 0, 200),            # the same reply written twice: counted once
             reply("m2", 5, 500, 9000, 300), reply("m3", 1, 1, 1, 7, sidechain=True)]  # a sub-agent: counts as usage, not as context
    (proj / f"{SID}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    claude_control._files.clear()
    claude_control._scan["t"] = 0.0
    yield tmp_path
    claude_control._files.clear()
    claude_control._scan["t"] = 0.0


def test_usage_counts_each_reply_once(home):
    claude_control.refresh(0, wait=True)
    row = claude_control.sessions()[0]
    assert row["id"] == SID and row["name"] == "demo" and row["state"] == "working" and row["kind"] == "terminal"
    assert row["model"] == "claude-sonnet-5-5"
    assert row["tokens"] == (10 + 1000 + 200) + (5 + 500 + 300) + (1 + 1 + 7)
    assert row["ctx"] == 5 + 500 + 9000 and row["ctx_max"] == 200_000                  # the last main-thread request, not the sub-agent
    u = claude_control.usage()
    assert u["five_hour"]["tokens"] == row["tokens"] and u["week"]["tokens"] == row["tokens"]
    assert 0 < u["five_hour"]["resets_in"] <= 5 * 3600


def test_big_context_means_the_1m_window():
    assert claude_control.context_window("claude-opus-5-5", 250_000) == 1_000_000
    assert claude_control.context_window("claude-opus-5-5", 10_000) == 200_000


def test_a_waiting_request_marks_the_session_as_needing_you(home):
    claude_control.refresh(0, wait=True)

    async def go():
        item = claude_control.add_pending(SID, "Bash", {"command": "rm -rf build"}, str(home), [{"type": "addRules"}])
        try:
            return claude_control.sessions(claude_control.pending_by_session())[0], claude_control.pending_public()
        finally:
            claude_control.pending.pop(item["id"], None)
    import asyncio
    row, pend = asyncio.run(go())
    assert row["state"] == "needs" and row["pending"] == 1
    assert pend[0]["summary"] == "rm -rf build" and pend[0]["tool"] == "Bash" and pend[0]["always"] is True


def test_installing_the_hook_keeps_your_other_hooks_and_is_reversible(home):
    original = {"model": "sonnet", "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "node x.js"}]}],
                                              "PermissionRequest": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}
    (home / "settings.json").write_text(json.dumps(original), encoding="utf-8")
    assert not claude_control.hook_installed()
    claude_control.install_hook()
    claude_control.install_hook()                                                        # twice: still one entry
    data = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    ours = [e for e in data["hooks"]["PermissionRequest"] if claude_control._is_ours(e)]
    assert len(ours) == 1 and len(data["hooks"]["PermissionRequest"]) == 2 and data["hooks"]["SessionStart"] == original["hooks"]["SessionStart"]
    assert data["model"] == "sonnet" and (home / "settings.json.dockly-backup").exists()
    assert claude_control.hook_installed()
    assert claude_control.remove_hook() and not claude_control.hook_installed()
    assert json.loads((home / "settings.json").read_text(encoding="utf-8")) == original


def test_the_first_backup_of_settings_survives_a_reinstall(home):
    (home / "settings.json").write_text(json.dumps({"model": "sonnet"}), encoding="utf-8")
    claude_control.install_hook()
    first = (home / "settings.json.dockly-backup").read_text(encoding="utf-8")
    claude_control.remove_hook()
    claude_control.install_hook()
    assert json.loads(first) == {"model": "sonnet"}
    assert json.loads((home / "settings.json.dockly-backup").read_text(encoding="utf-8")) == {"model": "sonnet"}


def test_a_flood_of_requests_is_capped():
    claude_control.pending.clear()
    items = [claude_control.add_pending("s", "Bash", {"command": str(i)}, "") for i in range(claude_control.MAX_PENDING + 5)]
    assert items.count(None) == 5 and len(claude_control.pending) == claude_control.MAX_PENDING
    claude_control.pending.clear()


def test_a_broken_settings_file_is_never_overwritten(home):
    (home / "settings.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(claude_control.LaunchError):
        claude_control.install_hook()
    assert (home / "settings.json").read_text(encoding="utf-8") == "{ not json"


# ---------- the hook script ----------
def run_hook(monkeypatch, answer, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "ls"},
                                                              "permission_suggestions": [{"type": "addRules"}]})))

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    seen = {}

    def fake(req, timeout=0):
        seen["body"] = json.loads(req.data)
        if isinstance(answer, Exception):
            raise answer
        return Resp(json.dumps(answer).encode())
    monkeypatch.setattr(claude_hook.urllib.request, "urlopen", fake)
    claude_hook.main()
    return capsys.readouterr().out, seen["body"]


def test_hook_script_outputs(monkeypatch, capsys):
    out, body = run_hook(monkeypatch, {"decision": "allow", "rules": [{"type": "addRules", "destination": "session"}]}, capsys)
    d = json.loads(out)["hookSpecificOutput"]
    assert d["hookEventName"] == "PermissionRequest" and d["decision"]["behavior"] == "allow" and d["decision"]["updatedPermissions"]
    assert body["suggestions"] == [{"type": "addRules"}]
    out, _ = run_hook(monkeypatch, {"decision": "deny"}, capsys)
    assert json.loads(out)["hookSpecificOutput"]["decision"]["behavior"] == "deny"
    assert run_hook(monkeypatch, {"decision": "none"}, capsys)[0] == ""                 # no answer: Claude asks in the terminal
    assert run_hook(monkeypatch, OSError("Dockly is not running"), capsys)[0] == ""


# ---------- the agent's routes ----------
@pytest.fixture
def phone():
    return TestClient(main.phone, base_url=PHONE_HOST)


@pytest.fixture
def admin():
    return TestClient(main.admin, base_url=ADMIN_HOST, client=("127.0.0.1", 50000))


@pytest.fixture
def paired(phone, admin, monkeypatch):
    main.claim_limiter.hits.clear()
    code = admin.post("/api/pair/new").json()["code"]
    assert phone.post("/api/pair/claim", json={"code": code}).status_code == 200
    main.cc_limiter.hits.clear()
    yield phone
    main.cfg.data["claude"].update(approve=False, launch=False)
    main.phones.clear()


def set_claude(**kw):
    main.cfg.data["claude"].update(kw)


HOOK_BODY = {"session_id": SID, "tool_name": "Bash", "tool_input": {"command": "npm test"}, "cwd": "/x", "suggestions": [{"type": "addRules", "rules": []}]}


def test_the_hook_does_not_wait_when_approvals_are_off_or_no_phone(admin, paired):
    set_claude(approve=False)
    main.phones.append({"ip": "1.2.3.4"})
    assert admin.post("/api/claude/hook/permission", json=HOOK_BODY).json() == {"decision": "none"}
    set_claude(approve=True)
    main.phones.clear()
    assert admin.post("/api/claude/hook/permission", json=HOOK_BODY).json() == {"decision": "none"}


@pytest.mark.parametrize("answer,expect", [("allow", "allow"), ("deny", "deny"), ("always", "allow")])
def test_a_phone_can_answer_a_waiting_request(admin, paired, answer, expect):
    set_claude(approve=True, approve_timeout=20)
    main.phones.append({"ip": "1.2.3.4"})
    result = {}
    t = threading.Thread(target=lambda: result.update(admin.post("/api/claude/hook/permission", json=HOOK_BODY).json()))
    t.start()
    for _ in range(100):
        if claude_control.pending:
            break
        time.sleep(0.05)
    rid = next(iter(claude_control.pending))
    r = paired.post(f"/api/claude/permission/{rid}/{answer}")
    assert r.status_code == 200
    t.join(10)
    assert result["decision"] == expect
    assert bool(result.get("rules")) == (answer == "always")
    assert result.get("rules", [{"destination": "session"}])[0]["destination"] == "session"     # never written to disk
    assert not claude_control.pending


def test_answering_needs_a_paired_phone_and_the_setting(phone, paired):
    set_claude(approve=False)
    assert paired.post("/api/claude/permission/p1/allow").status_code == 403
    set_claude(approve=True)
    assert paired.post("/api/claude/permission/p1/allow").status_code == 404           # nothing waiting under that id
    assert paired.post("/api/claude/permission/p1/maybe").status_code == 404
    assert TestClient(main.phone, base_url=PHONE_HOST).post("/api/claude/permission/p1/allow").status_code == 401


def test_the_tests_never_write_to_your_real_data_folder():
    from dockly import config, paths
    real = (paths.REPO / "agent").resolve()
    for p in (main.LOG_PATH, main.USER_TEMPLATES, config.CONFIG_PATH):
        assert p.resolve().parent != real, p                         # not agent/action-log.jsonl, agent/config.json...
        assert p.resolve().parent == paths.DATA.resolve(), p        # but the throw-away folder conftest.py made


def _set_role(admin, role):
    dev = main.cfg.data["devices"][-1]
    assert admin.put(f"/api/devices/{dev['id']}", json={"role": role, "expire_days": 0}).status_code == 200


def test_a_buttons_phone_may_answer_and_type_but_not_start_or_stop(home, paired, admin):
    set_claude(approve=True, launch=True)
    _set_role(admin, "buttons")
    assert paired.post("/api/claude/permission/p1/allow").status_code == 404          # past the role check: just nothing waiting
    assert paired.post("/api/claude/type/" + SID, json={"text": ""}).status_code == 400   # past the role check: empty text
    assert paired.post("/api/claude/new", json={"cwd": "/x"}).status_code == 403
    assert paired.post("/api/claude/stop/" + SID).status_code == 403
    _set_role(admin, "view")
    assert paired.post("/api/claude/permission/p1/allow").status_code == 403
    assert paired.post("/api/claude/type/" + SID, json={"text": "hi"}).status_code == 403
    _set_role(admin, "full")


def test_typed_text_is_one_clean_line():
    assert claude_control.clean_typed("fix it\r\nthen\ttest\x1b[A now\x03 ") == "fix it thentest[A now"
    assert claude_control.clean_typed("héllo ✓") == "héllo ✓"
    assert len(claude_control.clean_typed("x" * 5000)) == claude_control.MAX_TYPE
    assert claude_control.clean_typed(None) == ""


def test_typing_reaches_only_a_live_terminal_session(home, paired, monkeypatch):
    set_claude(approve=False)
    assert paired.post("/api/claude/type/" + SID, json={"text": "hi"}).status_code == 403   # follows the approvals switch
    set_claude(approve=True)
    monkeypatch.setattr(claude_control.sys, "platform", "win32")
    monkeypatch.setattr(claude_control.psutil, "Process", lambda pid: type("P", (), {"name": lambda self: "claude.exe"})())
    ran = []
    monkeypatch.setattr(claude_control.subprocess, "run", lambda args, **kw: ran.append((args, kw)) or type("R", (), {"returncode": 0})())
    assert paired.post("/api/claude/type/not-a-session", json={"text": "hi"}).status_code == 400
    assert paired.post("/api/claude/type/" + SID.replace("1", "9"), json={"text": "hi"}).status_code == 400   # not running
    assert paired.post("/api/claude/type/" + SID, json=["hi"]).status_code == 400
    r = paired.post("/api/claude/type/" + SID, json={"text": "run the tests\nplease"})
    assert r.status_code == 200, r.text
    args, kw = ran[-1]
    assert args[1:] == ["-m", "dockly.console_type", str(os.getpid())]
    assert kw["input"] == "run the tests please".encode("utf-8")              # the text goes on stdin, never on the command line
    claude_control.pending["px"] = {"id": "px", "session": SID, "decision": None, "at": time.time()}
    try:
        r = paired.post("/api/claude/type/" + SID, json={"text": "hi"})
        assert r.status_code == 400 and "request" in r.json()["detail"]          # keys would land in the permission menu
    finally:
        claude_control.pending.pop("px", None)
    assert len(ran) == 1
    assert not any("run the tests" in e.get("label", "") for e in main.action_log)   # the log records that you typed, not what


def test_starting_sessions_is_off_by_default_and_checked(paired, monkeypatch):
    set_claude(launch=False)
    assert paired.post("/api/claude/new", json={"cwd": "/x", "prompt": "hi"}).status_code == 403
    assert paired.post("/api/claude/stop/" + SID).status_code == 403
    set_claude(launch=True)
    monkeypatch.setattr(claude_control, "claude_cli", lambda: "claude")
    monkeypatch.setattr(claude_control, "known_folders", lambda limit=12: ["D:\\code\\mine"])
    ran = []
    monkeypatch.setattr(claude_control.subprocess, "run", lambda args, **kw: ran.append((args, kw)) or type("P", (), {"returncode": 0, "stdout": "backgrounded · ab12cd34 · x", "stderr": ""})())
    bad = [{"cwd": "C:\\Windows", "prompt": "hi"},                                      # a folder the phone made up
           {"cwd": "D:\\code\\mine", "prompt": "hi", "mode": "bypassPermissions"},      # never from the phone
           {"cwd": "D:\\code\\mine", "prompt": "hi", "model": "x; rm -rf /"},
           {"cwd": "D:\\code\\mine", "prompt": "hi", "effort": "insane"},
           {"cwd": "D:\\code\\mine", "prompt": ""},
           {"cwd": "D:\\code\\mine", "prompt": "hi", "resume": "../../etc"}]
    for b in bad:
        assert paired.post("/api/claude/new", json=b).status_code == 400, b
    assert not ran
    ok = paired.post("/api/claude/new", json={"cwd": "D:\\code\\mine", "prompt": "fix the bug", "model": "opus", "effort": "high", "mode": "plan", "name": "phone"})
    assert ok.status_code == 200 and ok.json()["id"] == "ab12cd34"
    args = ran[0][0]
    assert args[:2] == ["claude", "--bg"] and "--model" in args and "opus" in args and "--effort" in args and "plan" in args and args[-1] == "fix the bug"
    assert ran[0][1]["cwd"] == "D:\\code\\mine"


def test_only_background_sessions_can_be_stopped(home, paired, monkeypatch):
    set_claude(launch=True)
    monkeypatch.setattr(claude_control, "claude_cli", lambda: "claude")
    assert paired.post(f"/api/claude/stop/{SID}").status_code == 400                    # this one is a terminal session


def test_claude_settings_are_validated_and_saved(admin):
    s = admin.get("/api/settings").json()
    s["claude"] = {"approve": True, "launch": True, "approve_timeout": 30}
    assert admin.put("/api/settings", json=s).status_code == 200
    got = admin.get("/api/settings").json()["claude"]
    assert got == {"approve": True, "launch": True, "approve_timeout": 30}
    for bad in ({"approve": "yes"}, {"approve_timeout": 5}, {"launch": 1}, []):
        s = admin.get("/api/settings").json()
        s["claude"] = bad
        assert admin.put("/api/settings", json=s).status_code == 400, bad
    s = admin.get("/api/settings").json()
    s["claude"] = {"approve": False, "launch": False, "approve_timeout": 60}
    assert admin.put("/api/settings", json=s).status_code == 200


def test_phone_control_of_claude_is_on_by_default():
    from dockly import config
    assert config.DEFAULT_CONFIG["claude"]["approve"] is True and config.DEFAULT_CONFIG["claude"]["launch"] is True
    got = config.validate_settings({**{k: v for k, v in main.cfg.data.items() if k in ("grid", "theme", "pages", "actions")}})
    assert got["claude"]["approve"] is True and got["claude"]["launch"] is True


def test_start_up_adds_the_approval_hook_when_approvals_are_on(monkeypatch):
    calls = []
    monkeypatch.setattr(main.claude_control, "claude_cli", lambda: "claude")
    monkeypatch.setattr(main.claude_control, "hook_is_current", lambda: False)
    monkeypatch.setattr(main.claude_control, "install_hook", lambda: calls.append(1))
    monkeypatch.setitem(main.cfg.data["claude"], "approve", True)
    main.ensure_claude_hook()
    assert calls == [1]
    monkeypatch.setitem(main.cfg.data["claude"], "approve", False)
    main.ensure_claude_hook()
    assert calls == [1]


def test_thread_returns_the_recent_conversation(home, paired, admin):
    path = next((home / "projects").glob("*/*.jsonl"))
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rows = [
        {"type": "user", "timestamp": ts, "gitBranch": "dev", "message": {"content": "fix the weather card"}},
        {"type": "user", "timestamp": ts, "isMeta": True, "message": {"content": "meta"}},
        {"type": "user", "timestamp": ts, "message": {"content": "<system-reminder>hidden</system-reminder>"}},
        {"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "text", "text": "On it."}, {"type": "tool_use", "name": "Bash", "input": {"command": "pytest -q"}}]}},
        {"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "text", "text": "All green."}]}},
        {"type": "assistant", "timestamp": ts, "isSidechain": True, "message": {"content": [{"type": "text", "text": "sub-agent chatter"}]}},
    ]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in rows) + "\n")
    claude_control._index["paths"][SID] = path
    out = claude_control.thread(SID)
    assert out["branch"] == "dev"
    roles = [t["role"] for t in out["turns"]]
    assert roles[-2:] == ["you", "claude"]
    reply = out["turns"][-1]
    assert "On it." in reply["text"] and "All green." in reply["text"] and "sub-agent" not in reply["text"]
    assert [(t["name"], t["desc"]) for t in reply["tools"]] == [("Bash", "pytest -q")]
    assert not any("hidden" in t["text"] or t["text"] == "meta" for t in out["turns"])


def test_thread_rejects_bad_ids_and_needs_a_token(phone, admin, home):
    with pytest.raises(claude_control.LaunchError):
        claude_control.thread("../../etc/passwd")
    assert phone.get(f"/api/claude/thread/{SID}").status_code == 401
    tok = main.cfg.data["token"]
    assert admin.get("/api/claude/thread/..%2F..%2Fx", headers={"x-dockly-token": tok}).status_code in (400, 404)
    assert admin.get("/api/claude/thread/aaaaaaaa-bbbb", headers={"x-dockly-token": tok}).status_code == 404


def test_thread_shows_what_a_tool_printed_and_how_big_an_edit_was(home):
    path = next((home / "projects").glob("*/*.jsonl"))
    ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    edit_input = {"file_path": "a.py", "old_string": "x\ny", "new_string": "x\ny\nz"}
    rows = [{"type": "assistant", "timestamp": ts, "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest -q"}},
                {"type": "tool_use", "id": "t2", "name": "Edit", "input": edit_input}]}},
            {"type": "user", "timestamp": ts, "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "82 passed in 12s"}]}}]
    with open(path, "a", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in rows) + "\n")
    claude_control._index["paths"][SID] = path
    tools = claude_control.thread(SID)["turns"][-1]["tools"]
    assert tools[0]["out"] == "82 passed in 12s"
    assert tools[1]["diff"] == "+3 -2" and tools[1]["out"] == ""


def test_a_stale_hook_entry_is_repaired(home, monkeypatch):
    claude_control.install_hook()
    assert claude_control.hook_is_current()
    monkeypatch.setattr(claude_control, "hook_command", lambda: '"python" "/somewhere/else/claude_hook.py"')
    assert claude_control.hook_installed() and not claude_control.hook_is_current()     # still "ours", but it points at another copy
    claude_control.install_hook()                                                        # what start-up does
    assert claude_control.hook_is_current()
    s = json.loads((home / "settings.json").read_text(encoding="utf-8"))
    assert len(s["hooks"]["PermissionRequest"]) == 1                                     # replaced, not duplicated
