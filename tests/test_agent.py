"""Smoke + security tests for the Dockly agent.  Run:  pip install -r requirements-dev.txt  then  pytest"""
import json
import time

import pytest
from fastapi.testclient import TestClient

from dockly import config as config_mod
from dockly import main

PHONE_HOST = "http://127.0.0.1:8765"
ADMIN_HOST = "http://127.0.0.1:8766"
NAV = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


@pytest.fixture
def phone():
    return TestClient(main.phone, base_url=PHONE_HOST)


@pytest.fixture
def admin():
    return TestClient(main.admin, base_url=ADMIN_HOST, client=("127.0.0.1", 50000))


@pytest.fixture(autouse=True)
def reset_limits():
    main.claim_limiter.hits.clear()
    main.pair_codes.clear()
    yield


def pair(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    r = phone.post("/api/pair/claim", json={"code": code})
    assert r.status_code == 200 and main.COOKIE in phone.cookies
    return code


# ---------- the panel and the phone port ----------
def test_panel_and_pwa_files_are_served(phone):
    assert phone.get("/panel/").status_code == 200
    for f in ("panel.js", "widgets.js", "widgets-more.js", "panel.css", "manifest.webmanifest"):
        assert phone.get(f"/panel/{f}").status_code == 200, f


def test_every_pc_card_that_needs_a_measurement_is_registered():
    """The agent only measures what a card on screen needs (_NEEDS); a card key that no widget file defines would be a typo."""
    import re
    from pathlib import Path
    panel = Path(__file__).resolve().parents[1] / "panel"
    src = (panel / "widgets.js").read_text(encoding="utf-8") + (panel / "widgets-more.js").read_text(encoding="utf-8")
    defined = set(re.findall(r'W\.([a-z0-9]+)\s*=', src)) | set(re.findall(r'(?:add|stat|ticker|ringCard|fx|tapper|rotator|elapsed|presetTimer|phaseTimer|prog)\(\s*"([a-z0-9]+)"', src))
    for group, cards in main._NEEDS.items():
        missing = {c for c in cards if c not in defined and c not in ("sysmon", "sysdash")}
        assert not missing, (group, missing)
    assert len(defined) >= 100, len(defined)     # "over 100 cards" is a promise on the website


def test_phone_port_has_no_settings_routes(phone):
    for path in ("/settings/", "/api/settings", "/api/pair", "/api/devices", "/api/status"):
        assert phone.get(path).status_code == 404, path


def test_api_needs_a_token(phone):
    for path in ("/api/layout", "/api/metrics", "/api/weather", "/api/github"):
        assert phone.get(path).status_code == 401, path
    assert phone.post("/api/action/sys-lock").status_code == 401
    assert phone.post("/api/volume?level=10").status_code == 401


def test_new_install_has_no_reusable_phone_link(phone):
    assert main.cfg.data["legacy_phone_token"] is False
    assert phone.get("/api/layout", headers={"x-dockly-token": main.cfg.data["token"]}).status_code == 401


# ---------- pairing ----------
def test_pairing_code_works_once_and_gives_a_device_cookie(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    r = phone.post("/api/pair/claim", json={"code": code})
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert phone.get("/api/layout").status_code == 200                      # the cookie now authenticates
    other = TestClient(main.phone, base_url=PHONE_HOST)
    assert other.post("/api/pair/claim", json={"code": code}).status_code == 410


def test_a_stale_stored_token_does_not_lock_out_a_valid_cookie(phone, admin):
    pair(phone, admin)
    assert phone.get("/api/layout", headers={"x-dockly-token": "an-old-revoked-token"}).status_code == 200
    stranger = TestClient(main.phone, base_url=PHONE_HOST)
    assert stranger.get("/api/layout", headers={"x-dockly-token": "an-old-revoked-token"}).status_code == 401


def _device_token(phone, admin):
    pair(phone, admin)
    return phone.cookies.get(main.COOKIE)


def test_a_header_token_also_gets_the_device_cookie(phone, admin):
    """An old "?token=" link or a Home Screen app signs in with a header once; after that the cookie carries it."""
    token = _device_token(phone, admin)
    fresh = TestClient(main.phone, base_url=PHONE_HOST)
    r = fresh.get("/api/layout", headers={"x-dockly-token": token})
    assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
    assert fresh.cookies.get(main.COOKIE) == token
    assert "set-cookie" not in fresh.get("/api/layout").headers               # already has it: nothing to set
    stranger = TestClient(main.phone, base_url=PHONE_HOST)
    assert "set-cookie" not in stranger.get("/api/layout", headers={"x-dockly-token": "nope"}).headers


def test_the_cookie_is_secure_over_https(admin):
    tls = TestClient(main.phone, base_url="https://127.0.0.1:8765")
    code = admin.post("/api/pair/new").json()["code"]
    r = tls.post("/api/pair/claim", json={"code": code})
    assert r.status_code == 200 and "secure" in r.headers["set-cookie"].lower()


def test_the_cookie_is_not_secure_over_plain_http(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    assert "secure" not in phone.post("/api/pair/claim", json={"code": code}).headers["set-cookie"].lower()


def test_websocket_takes_the_token_as_a_subprotocol(phone, admin):
    token = _device_token(phone, admin)
    fresh = TestClient(main.phone, base_url=PHONE_HOST)
    with fresh.websocket_connect("/ws", subprotocols=["dockly", "dockly-token." + token]) as ws:
        assert ws.accepted_subprotocol == "dockly"
        ws.receive_json()


def test_websocket_refuses_a_bad_subprotocol_token(phone):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with phone.websocket_connect("/ws", subprotocols=["dockly", "dockly-token.not-a-real-token"]) as ws:
            ws.receive_json()


def test_websocket_still_takes_an_old_query_token(phone, admin):
    token = _device_token(phone, admin)
    fresh = TestClient(main.phone, base_url=PHONE_HOST)
    with fresh.websocket_connect("/ws?token=" + token) as ws:
        ws.receive_json()


def test_only_the_hash_of_a_device_token_is_stored(phone, admin):
    pair(phone, admin)
    token = phone.cookies.get(main.COOKIE)
    assert token and token not in json.dumps(main.cfg.data)
    assert any(d["hash"] == main._hash(token) for d in main.cfg.data["devices"])


def test_wrong_codes_are_rate_limited(phone):
    codes = [phone.post("/api/pair/claim", json={"code": "AAAAAAAA"}).status_code for _ in range(14)]
    assert 429 in codes


def test_typed_code_claim(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    r = phone.post("/api/pair/claim", json={"code": f"{code[:4]}-{code[4:]}"})
    assert r.status_code == 200 and r.json()["ok"]
    assert phone.post("/api/pair/claim", json={"code": code}).status_code == 410


def test_signing_out_all_phones_revokes_access(phone, admin):
    pair(phone, admin)
    assert phone.get("/api/layout").status_code == 200
    assert admin.post("/api/token/rotate").json()["ok"]
    assert phone.get("/api/layout").status_code == 401


def test_cookie_writes_from_another_origin_are_refused(phone, admin):
    pair(phone, admin)
    assert phone.post("/api/action/nope", headers={"Origin": "http://evil.example"}).status_code == 403
    assert phone.post("/api/action/nope").status_code == 404                  # same-origin: reaches the action lookup


def test_layout_never_contains_commands(phone, admin):
    s = admin.get("/api/settings").json()
    s["actions"]["x1"] = {"label": "X", "icon": "", "kind": "command", "value": "python secret_script.py"}
    assert admin.put("/api/settings", json=s).status_code == 200
    pair(phone, admin)
    body = json.dumps(phone.get("/api/layout").json())
    assert "secret_script" not in body and main.cfg.data["token"] not in body


# ---------- the admin port ----------
def test_admin_only_answers_this_computer():
    outsider = TestClient(main.admin, base_url=ADMIN_HOST, client=("192.168.1.50", 50000))
    assert outsider.get("/api/pair").status_code == 403


def test_admin_blocks_dns_rebinding_and_cross_site_requests(admin):
    assert admin.get("/api/pair", headers={"Host": "evil.example:8766"}).status_code == 403
    assert admin.get("/api/pair", headers={"Origin": "http://evil.example"}).status_code == 403
    assert admin.get("/api/pair", headers={"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "cors"}).status_code == 403
    assert admin.get("/api/pair", headers=NAV).status_code == 403             # an API is never a page to navigate to
    assert admin.get("/settings/", headers={**NAV, "Sec-Fetch-Dest": "iframe"}).status_code == 403


def test_a_link_to_settings_from_another_page_still_opens(admin):
    assert admin.get("/settings/", headers=NAV).status_code == 200


def test_settings_roundtrip_and_secrets_stay_home(admin):
    s = admin.get("/api/settings").json()
    for k in ("token", "devices", "legacy_phone_token"):
        assert k not in s
    s["pages"][0]["name"] = "Renamed"
    assert admin.put("/api/settings", json=s).status_code == 200
    assert admin.get("/api/settings").json()["pages"][0]["name"] == "Renamed"


def test_settings_write_needs_json_and_a_fresh_revision(admin):
    s = admin.get("/api/settings").json()
    assert admin.put("/api/settings", content=json.dumps(s), headers={"Content-Type": "text/plain"}).status_code == 403
    assert admin.put("/api/settings", json=dict(s, _rev=1)).status_code == 409


@pytest.mark.parametrize("patch", [
    {"theme": {"accent": "red", "background": "#000000"}},
    {"port": 80},
    {"port": 9000, "admin_port": 9000},
    {"pages": []},
    {"actions": {"bad id!": {"kind": "url", "value": "https://x.com"}}},
    {"actions": {"a1": {"kind": "rm -rf", "value": ""}}},
    {"grid": {"cols": 0, "rows": 6}},
])
def test_settings_validation_rejects_bad_values(admin, patch):
    s = admin.get("/api/settings").json()
    s.update(patch)
    assert admin.put("/api/settings", json=s).status_code == 400


def test_url_and_system_actions_reject_unsafe_values():
    from dockly.actions import run_action
    with pytest.raises(ValueError):
        run_action({"kind": "url", "value": "file:///c:/windows/system32/calc.exe"}, new=True)
    with pytest.raises(ValueError):
        run_action({"kind": "system", "value": "format"})


def test_restart_starts_a_new_copy_that_waits_for_the_ports(admin, monkeypatch):
    calls = []
    monkeypatch.setattr(main.subprocess, "Popen", lambda args, **kw: calls.append(args))
    monkeypatch.setattr(main.threading, "Timer", lambda *a, **k: type("T", (), {"start": lambda self: None})())
    assert admin.post("/api/restart").json()["ok"]
    assert calls and "--restart" in calls[0] and calls[0][1].endswith("run.py")
    st = admin.get("/api/status").json()
    assert {"started", "running_lan", "running_port"} <= set(st)


# ---------- config file safety ----------
def test_damaged_config_is_kept_not_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text('{"port": 9001, "actions": {"mine": {"kind": "url"', encoding="utf-8")   # cut off mid-write
    monkeypatch.setattr(config_mod, "CONFIG_PATH", path)
    cfg = config_mod.Config()
    backups = list(tmp_path.glob("config.broken-*.json"))
    assert len(backups) == 1 and '"mine"' in backups[0].read_text(encoding="utf-8")
    assert cfg.data["port"] == 8765 and cfg.data["token"]


def test_fresh_config_is_created_with_a_token(tmp_path, monkeypatch):
    monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
    cfg = config_mod.Config()
    assert len(cfg.data["token"]) >= 24 and (tmp_path / "config.json").exists()


# ---------- web hardening ----------
@pytest.mark.parametrize("path", [
    "/panel/../agent/config.json", "/panel/%2e%2e/agent/config.json", "/panel/..%2fagent%2fconfig.json", "/panel/%2e%2e%2f%2e%2e%2fREADME.md",
    "/panel/....//agent/config.json", "/panel//agent/config.json", "/panel/..%5Cagent%5Cconfig.json", "/panel/%5c..%5cagent%5cconfig.json",
    "/settings/../agent/config.json", "/agent/config.json", "/.git/config", "/panel/%00",
])
def test_static_files_cannot_escape_their_folder(phone, admin, path):
    for client in (phone, admin):
        r = client.get(path, follow_redirects=False)
        body = r.text if r.status_code == 200 else ""
        assert main.cfg.data["token"] not in body and "legacy_phone_token" not in body and "[core]" not in body, (path, r.status_code)


def test_responses_forbid_framing_and_sniffing(phone, admin):
    r = phone.get("/panel/")
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer"
    r = admin.get("/settings/")
    assert r.headers["x-frame-options"] == "SAMEORIGIN" and r.headers["x-content-type-options"] == "nosniff"
    refused = admin.get("/api/pair", headers={"Host": "evil.example:8766"})                  # even refusals carry the headers
    assert refused.status_code == 403 and refused.headers.get("x-content-type-options") == "nosniff"


def test_oversized_and_malformed_bodies_are_refused(admin):
    json_type = {"Content-Type": "application/json"}
    assert admin.put("/api/settings", content=b"x" * (300 * 1024), headers=json_type).status_code == 413
    assert admin.put("/api/settings", content=b"{not json", headers=json_type).status_code == 400
    assert admin.put("/api/settings", content=bytes([255, 254, 0]), headers=json_type).status_code == 400
    assert admin.put("/api/templates/user", json=[1, 2]).status_code == 400


def test_user_templates_are_checked_like_settings(admin, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "USER_TEMPLATES", tmp_path / "templates.local.json")
    widget = {"type": "clock", "x": 0, "y": 0, "w": 4, "h": 2, "opts": {"seconds": True}}
    good = {"desk": {"pages": [{"name": "Main", "widgets": [widget]}],
                     "actions": {"sys-lock": {"label": "Lock PC", "icon": "ic:lock", "kind": "system", "value": "lock", "match": ""}}}}
    assert admin.put("/api/templates/user", json=good).status_code == 200
    assert admin.get("/api/templates/user").json() == good          # saved as sent, still without widget ids
    for bad in ({"desk": {"pages": [{"name": "Main", "widgets": [{**widget, "w": "<img src=x onerror=alert(1)>"}]}], "actions": {}}},
                {"desk": {"pages": "nope"}},
                {"desk": {"pages": [{"name": "Main", "widgets": ["nope"]}], "actions": {}}},
                {"<b>": good["desk"]}):
        assert admin.put("/api/templates/user", json=bad).status_code == 400, bad
    assert admin.get("/api/templates/user").json() == good          # a refused save changes nothing
    assert admin.put("/api/templates/user", json={}).status_code == 200    # "back to the original" for the last one


def test_query_values_cannot_inject_into_weather_media_or_github(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    phone.post("/api/pair/claim", json={"code": code})
    assert phone.get("/api/weather?lat=abc&lon=1").status_code == 422
    assert phone.get("/api/github?repo=-x/../../etc;rm").status_code in (400, 503)      # bad repo name (or no gh installed): never run
    assert phone.post("/api/media/rm -rf").status_code == 400
    assert phone.post("/api/volume").status_code == 400


# ---------- every route, so a future route cannot silently skip authentication ----------
PUBLIC_ON_PHONE = {"/", "/panel/", "/pair", "/api/pair/claim"}          # the panel entry point and the two one-time-code claims


def _concrete(path: str) -> str:
    return path.replace("{action_id}", "x").replace("{cmd}", "next").replace("{rid}", "p1").replace("{decision}", "allow") \
               .replace("{session_id}", "11111111-2222-3333-4444-555555555555").replace("{device_id}", "x").replace("{id}", "x")


def api_routes(app):
    """Every API route an app serves, including the shared ones it includes (recent FastAPI hides those inside a wrapper)."""
    from fastapi.routing import APIRoute
    return [r for r in list(app.routes) + list(main.router.routes) if isinstance(r, APIRoute)]


def test_every_phone_route_demands_a_device_token(phone):
    checked = 0
    for r in api_routes(main.phone):
        if r.path in PUBLIC_ON_PHONE:
            continue
        for method in r.methods - {"HEAD", "OPTIONS"}:
            resp = phone.request(method, _concrete(r.path), json={})
            assert resp.status_code in (401, 405), (method, r.path, resp.status_code)
            checked += 1
    assert checked >= 10


def test_every_websocket_demands_a_device_token(phone):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with phone.websocket_connect("/ws") as ws:
            ws.receive_json()


def test_every_admin_route_refuses_other_computers():
    outsider = TestClient(main.admin, base_url=ADMIN_HOST, client=("192.168.1.50", 50000))
    checked = 0
    for r in api_routes(main.admin):
        for method in r.methods - {"HEAD", "OPTIONS"}:
            resp = outsider.request(method, _concrete(r.path), json={})
            assert resp.status_code == 403, (method, r.path, resp.status_code)
            checked += 1
    assert checked >= 25


def test_every_admin_write_refuses_a_foreign_origin(admin):
    for r in api_routes(main.admin):
        if any(r.path.startswith(p) for p in main.guard_exempt):         # routes that sign their requests with their own key (a private extension may add some)
            continue
        for method in r.methods & {"POST", "PUT", "DELETE"}:
            resp = admin.request(method, _concrete(r.path), json={}, headers={"Origin": "http://evil.example"})
            assert resp.status_code == 403, (method, r.path, resp.status_code)


def test_liquid_glass_is_a_valid_card_style():
    from dockly import config
    body = {"grid": {"cols": 12, "rows": 6}, "theme": {"accent": "#4f9dff", "background": "#0b0f17", "card": "liquid"},
            "pages": [{"name": "Main", "widgets": []}], "actions": {}}
    assert config.validate_settings(body)["theme"]["card"] == "liquid"
    body["theme"]["card"] = "chrome"
    import pytest
    with pytest.raises(ValueError):
        config.validate_settings(body)


def test_glass_transparency_defaults_to_50_and_is_range_checked():
    import pytest
    from dockly import config
    body = {"grid": {"cols": 12, "rows": 6}, "theme": {"accent": "#4f9dff", "background": "#0b0f17"},
            "pages": [{"name": "Main", "widgets": []}], "actions": {}}
    assert config.validate_settings(body)["theme"]["transparency"] == 50
    body["theme"]["transparency"] = 35
    assert config.validate_settings(body)["theme"]["transparency"] == 35
    for bad in (5, 95, "60", True):
        body["theme"]["transparency"] = bad
        with pytest.raises(ValueError):
            config.validate_settings(body)



def test_playlist_links_are_allow_listed():
    import pytest
    from dockly import actions
    assert actions.playlist_target("https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M?si=abc") == ("spotify", "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M:play")
    assert actions.playlist_target("https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI")[0] == "youtube"
    for bad in ("javascript:alert(1)", "file:///c:/windows/system32/calc.exe", "https://evil.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI",
                "https://www.youtube.com.evil.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI", "http://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI",
                "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M && calc", "spotify:playlist:x", ""):
        with pytest.raises(ValueError):
            actions.playlist_target(bad)


def test_playlist_route_needs_a_token_and_refuses_bad_links(phone, admin):
    assert phone.post("/api/playlist", json={"url": "https://www.youtube.com/playlist?list=PLFgquLnL59alCl_2TQvOiD5Vgm1hCaGSI"}).status_code == 401
    tok = main.cfg.data["token"]
    r = admin.post("/api/playlist", json={"url": "https://evil.example/x"}, headers={"x-dockly-token": tok})
    assert r.status_code == 400


def test_media_state_lists_every_player_and_commands_can_target_one(monkeypatch):
    import asyncio
    players = [{"sid": "Spotify.exe", "current": True, "title": "A", "artist": "x", "playing": True, "duration": 1, "art": 0, "can_next": True, "can_prev": True, "can_seek": True, "shuffle": None, "repeat": None},
               {"sid": "brave.exe", "current": False, "title": "B", "artist": "y", "playing": False, "duration": 0, "art": 0, "can_next": True, "can_prev": False, "can_seek": False, "shuffle": None, "repeat": None}]

    async def fake_players():
        return players
    monkeypatch.setattr(main.nowplaying, "players", fake_players)
    main._media["t"] = 0.0
    media, _vol = asyncio.run(main.get_media_state())
    assert media["title"] == "A" and [p["sid"] for p in media["players"]] == ["Spotify.exe", "brave.exe"]
    assert main._media_sig(media, None) != main._media_sig({**media, "players": media["players"][:1]}, None)   # a second player appearing redraws the phones
    seen = []

    async def fake_control(cmd, arg=None, sid=None):
        seen.append((cmd, sid))
        return True
    monkeypatch.setattr(main.nowplaying, "control", fake_control)
    assert asyncio.run(main._transport("playpause", None, "brave.exe")) is True
    assert seen == [("playpause", "brave.exe")]
    main._media["t"] = 0.0


def test_only_one_player_plays_at_a_time(monkeypatch):
    import asyncio
    paused = []

    async def fake_pause(sid):
        paused.append(sid)
        return True
    monkeypatch.setattr(main.nowplaying, "pause", fake_pause)
    main._playing_prev = {"Spotify.exe"}
    plist = [{"sid": "Spotify.exe", "playing": True}, {"sid": "brave.exe", "playing": True}]
    asyncio.run(main._enforce_single_player(plist))
    assert paused == ["Spotify.exe"]                       # the player that started later (the browser) keeps playing
    assert [p["playing"] for p in plist] == [False, True]
    paused.clear()
    asyncio.run(main._enforce_single_player([{"sid": "brave.exe", "playing": True}, {"sid": "Spotify.exe", "playing": False}]))
    assert paused == []


def test_the_phone_only_gets_what_changed():
    data = {"ts": 1, "cpu": {"percent": 5}, "market": {"big": [1, 2, 3]}, "media": None, "volume": None}
    first, last = main._delta(data, {})
    assert set(first) == {"cpu", "market", "media", "volume"}
    again, last = main._delta({**data, "ts": 2, "cpu": {"percent": 6}}, last)
    assert set(again) == {"cpu"}                                   # market did not change: not sent again
    ticking = {"ts": 3, "cpu": {"percent": 6}, "market": {"big": [1, 2, 3], "age": 9}}
    out, last = main._delta(ticking, last)
    assert "market" not in out                                     # only an age counter moved
    out, last = main._delta({**ticking, "market": {"big": [1, 2, 3], "age": 99}}, last, now=time.monotonic() + 31)
    assert "market" in out                                         # but everything is refreshed every 30 s
    gone, last = main._delta({"ts": 3, "cpu": {"percent": 6}}, last)
    assert gone == {"market": None}                                # a removed key is cleared on the phone


def test_media_is_resent_only_when_it_changed_or_every_ten_seconds():
    m = {"title": "A", "artist": "x", "playing": True, "duration": 1, "art": 0, "can_next": True, "can_prev": True, "can_seek": True, "position": 3.0}
    data = {"media": m, "volume": {"level": 5, "muted": False}}
    _, last = main._delta(data, {})
    out, _ = main._delta({"media": {**m, "position": 4.0}, "volume": data["volume"]}, last)
    assert "media" not in out                                      # only the position moved: the phone extrapolates it
    out, _ = main._delta({"media": {**m, "position": 4.0}, "volume": data["volume"]}, last, media_due=True)
    assert "media" in out                                          # but it is re-synced now and then


def test_measurements_a_page_does_not_need_are_skipped():
    from dockly import metrics
    snap = metrics.Metrics().snapshot(want=set())
    assert snap["disks"] == [] and snap["gpu"] is None and snap["processes"] == [] and snap["battery"] is None
    assert "percent" in snap["cpu"] and "percent" in snap["ram"]
    full = metrics.Metrics().snapshot()
    assert isinstance(full["net"]["up_bps"], int) and full["disks"] is not None


def test_nvidia_smi_runs_without_a_console_and_backs_off_when_it_fails(monkeypatch):
    """#53: on Windows every nvidia-smi call flashed a console window, and with the driver but no usable GPU it
    was retried every 3 s forever."""
    from dockly import metrics
    calls = []

    class Done:
        stdout = ""

    def fake_run(cmd, **kw):
        calls.append(kw)
        return Done()

    monkeypatch.setattr(metrics.subprocess, "run", fake_run)
    m = metrics.Metrics()
    m._has_nvidia = True
    clock = [1000.0]
    monkeypatch.setattr(metrics.time, "time", lambda: clock[0])

    assert m._gpu() is None and len(calls) == 1
    assert calls[0]["creationflags"] == metrics.NOWIN
    clock[0] += metrics.GPU_POLL_S + 1
    assert m._gpu() is None and len(calls) == 1                    # failed: not asked again on the next poll
    clock[0] += metrics.GPU_RETRY_S
    m._gpu()
    assert len(calls) == 2                                         # but it is retried later


def test_panel_files_are_compressed_on_the_wire(phone):
    r = phone.get("/panel/panel.css", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert r.num_bytes_downloaded < 40_000 < len(r.content)       # about a third of the size goes over the wire


# ---------- pairing link, per-client limits, per-device permissions ----------
def test_opening_the_pair_link_does_not_spend_the_code(phone, admin):
    code = admin.post("/api/pair/new").json()["code"]
    for _ in range(3):                                                      # a link preview robot, a prefetch, a second look
        r = phone.get(f"/pair?code={code}")
        assert r.status_code == 200 and main.COOKIE not in phone.cookies and "/api/pair/claim" in r.text
    assert phone.post("/api/pair/claim", json={"code": code}).status_code == 200      # the phone itself can still pair


def test_a_stranger_guessing_codes_cannot_lock_the_real_phone_out(phone, admin):
    main.claim_limiter.hits.clear()
    stranger = TestClient(main.phone, base_url=PHONE_HOST, client=("192.168.1.99", 5000))
    codes = [stranger.post("/api/pair/claim", json={"code": "BBBBBBBB"}).status_code for _ in range(14)]
    assert 429 in codes
    code = admin.post("/api/pair/new").json()["code"]
    assert phone.post("/api/pair/claim", json={"code": code}).status_code == 200      # a different client is unaffected


def test_rate_limits_are_per_key():
    lim = main.RateLimiter(limit=2, window=10)
    assert lim.allow("a") and lim.allow("a") and not lim.allow("a")
    assert lim.allow("b")                                                    # another device still has its budget
    small = main.RateLimiter(limit=1, window=10, max_keys=3)
    for k in "abcde":
        small.allow(k)
    assert len(small.hits) <= 3


def _add_action(kind, value):
    main.cfg.data["actions"]["t-" + kind] = {"label": "T " + kind, "icon": "", "kind": kind, "value": value, "match": ""}
    return "t-" + kind


def test_phone_roles_limit_what_a_phone_can_run(phone, admin, monkeypatch):
    pair(phone, admin)
    monkeypatch.setattr(main, "run_action", lambda a, n=False: "launched")
    dev = main.cfg.data["devices"][-1]
    cmd, url = _add_action("command", "echo hi"), _add_action("url", "https://example.com")
    main.action_limiter.hits.clear()
    assert phone.post(f"/api/action/{cmd}").status_code == 200              # full control by default
    r = admin.put(f"/api/devices/{dev['id']}", json={"role": "buttons", "expire_days": 0})
    assert r.status_code == 200
    assert phone.post(f"/api/action/{cmd}").status_code == 403              # no commands for a "buttons only" phone
    assert phone.post(f"/api/action/{url}").status_code == 200
    admin.put(f"/api/devices/{dev['id']}", json={"role": "view", "expire_days": 0})
    assert phone.post(f"/api/action/{url}").status_code == 403
    assert phone.post("/api/media/playpause").status_code == 403
    assert phone.get("/api/layout").status_code == 200                      # but it can still look
    assert admin.put(f"/api/devices/{dev['id']}", json={"role": "root"}).status_code == 400
    assert any(e["result"] == "refused" and e["label"] == "T command" for e in main.action_log)
    assert any(e["result"] == "ok" and e["label"] == "T url" for e in main.action_log)
    for k in (cmd, url):
        main.cfg.data["actions"].pop(k, None)


def test_a_phone_is_forgotten_after_its_idle_days(phone, admin):
    pair(phone, admin)
    dev = main.cfg.data["devices"][-1]
    admin.put(f"/api/devices/{dev['id']}", json={"role": "full", "expire_days": 7})
    assert phone.get("/api/layout").status_code == 200
    dev["last_seen"] = time.time() - 8 * 86400                              # unused for 8 days
    assert phone.get("/api/layout").status_code == 401
    assert admin.get("/api/actionlog").status_code == 200


def test_health_endpoint_answers_without_a_token(admin):
    r = admin.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["uptime"] >= 0


def test_status_says_whether_the_agent_is_supervised(admin, monkeypatch):
    monkeypatch.setenv("DOCKLY_SUPERVISED", "1")
    monkeypatch.setenv("DOCKLY_RESTARTS", "3")
    monkeypatch.setenv("DOCKLY_LAST_EXIT", "crashed (exit code 1)")
    s = admin.get("/api/status").json()
    assert s["supervised"] is True and s["restarts"] == 3 and s["last_exit"].startswith("crashed")


def test_panel_index_stamps_asset_urls_and_versioned_files_are_cached_for_good(phone):
    page = phone.get("/panel/").text
    assert "panel.js?v=" in page and "panel.css?v=" in page and 'href="/panel/manifest.webmanifest"' in page
    v = phone.get("/panel/panel.js?v=123")
    assert v.status_code == 200 and "immutable" in v.headers["cache-control"]
    assert phone.get("/panel/panel.js").headers["cache-control"] == "no-cache"      # unversioned stays revalidated
    assert phone.get("/panel/").headers["cache-control"] == "no-cache"


def test_scripts_and_styles_declare_utf8(phone):
    for path in ("/panel/panel.js", "/panel/panel.css"):
        assert "charset=utf-8" in phone.get(path).headers["content-type"].lower()


# ---- Browser button -------------------------------------------------------------------------------------------------
def test_browser_button_wears_the_logo_of_the_default_browser(phone, admin, monkeypatch):
    from dockly import browsers
    monkeypatch.setattr(browsers, "default_key", lambda: "brave")
    s = admin.get("/api/settings").json()
    s["actions"]["br1"] = {"label": "", "icon": "ic:globe", "kind": "browser", "value": "default", "match": ""}
    s["actions"]["br2"] = {"label": "Work", "icon": "", "kind": "browser", "value": "Firefox", "match": ""}
    assert admin.put("/api/settings", json=s).status_code == 200
    pair(phone, admin)
    acts = phone.get("/api/layout").json()["actions"]
    assert acts["br1"]["icon"] == "ic:brave" and acts["br1"]["label"] == "Brave" and acts["br1"]["multi"]   # follows the PC, name is automatic
    assert acts["br2"]["icon"] == "ic:firefox" and acts["br2"]["label"] == "Work"                          # picked browser, own name
    assert main.cfg.data["actions"]["br2"]["value"] == "firefox"                                          # stored normalised


def test_browser_button_rejects_an_unknown_browser(admin):
    s = admin.get("/api/settings").json()
    s["actions"]["bad"] = {"label": "", "icon": "", "kind": "browser", "value": "notepad.exe", "match": ""}
    assert admin.put("/api/settings", json=s).status_code == 400


def test_browser_button_focuses_or_launches_the_browser(monkeypatch):
    from dockly import actions, browsers
    started = []
    monkeypatch.setattr(browsers, "default_key", lambda: "edge")
    monkeypatch.setattr(browsers, "launch", lambda key, new=False: started.append((key, new)))
    monkeypatch.setattr(actions.winfocus, "AVAILABLE", True)
    monkeypatch.setattr(actions.winfocus, "focus", lambda target: target == "proc:msedge")
    assert actions.run_action({"kind": "browser", "value": "default"}) == "focused" and not started   # already open: jump to it
    assert actions.run_action({"kind": "browser", "value": "default"}, new=True) == "launched"        # long-press: a new window
    assert actions.run_action({"kind": "browser", "value": "firefox"}) == "launched"                  # not open: start it
    assert started == [("edge", True), ("firefox", False)]
    with pytest.raises(ValueError):
        actions.run_action({"kind": "browser", "value": "rm -rf"})


def test_haptics_switch_is_saved_and_reaches_the_phone(phone, admin):
    s = admin.get("/api/settings").json()
    assert s["ui"]["haptics"] is True                                         # on by default
    s["ui"]["haptics"] = False
    assert admin.put("/api/settings", json=s).status_code == 200
    pair(phone, admin)
    assert phone.get("/api/layout").json()["ui"]["haptics"] is False
    s = admin.get("/api/settings").json()
    s["ui"]["haptics"] = "no"
    assert admin.put("/api/settings", json=s).status_code == 400
    s["ui"]["haptics"] = True
    assert admin.put("/api/settings", json=s).status_code == 200


def test_tick_sound_switch_is_saved_and_reaches_the_phone(phone, admin):
    s = admin.get("/api/settings").json()
    assert s["ui"]["sound"] is True                                           # on by default
    s["ui"]["sound"] = False
    assert admin.put("/api/settings", json=s).status_code == 200
    pair(phone, admin)
    assert phone.get("/api/layout").json()["ui"]["sound"] is False
    s = admin.get("/api/settings").json()                                     # fresh revision
    s["ui"]["sound"] = "loud"
    assert admin.put("/api/settings", json=s).status_code == 400
    s["ui"]["sound"] = True
    assert admin.put("/api/settings", json=s).status_code == 200
