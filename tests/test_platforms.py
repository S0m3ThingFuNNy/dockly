"""The macOS / Linux backends (media, volume, windows) with the command-line tools mocked, so they are tested on every OS."""
import asyncio
import os
import platform

import pytest

from dockly import media_linux, media_mac, volume


# ------------------------------------------------------------------ Linux: playerctl (MPRIS)
def test_linux_players_come_from_playerctl(monkeypatch):
    calls = []
    meta = {"spotify": "Playing\tBlinding Lights\tThe Weeknd\tAfter Hours\t65000000\t200000000\tfile:///tmp/cover.jpg\n",
            "firefox.instance42": "Paused\tlofi radio\tLofi Girl\t\t0\t0\t\n"}

    def fake_run(args, timeout=2.0):
        calls.append(args)
        if args[:2] == ["playerctl", "-l"]:
            return "spotify\nfirefox.instance42\n"
        if "metadata" in args:
            return meta[args[2]]
        if args[-1] == "shuffle":
            return "On\n"
        if args[-1] == "loop":
            return "Playlist\n"
        return ""
    monkeypatch.delenv("DOCKLY_NO_MEDIA", raising=False)
    monkeypatch.setattr(media_linux, "_run", fake_run)
    monkeypatch.setattr(media_linux.shutil, "which", lambda n: "/usr/bin/playerctl")
    players = asyncio.run(media_linux.players())
    assert [p["sid"] for p in players] == ["spotify", "firefox.instance42"]           # the playing one first
    s = players[0]
    assert s["title"] == "Blinding Lights" and s["label"] == "Spotify" and s["playing"] and s["current"]
    assert s["position"] == 65.0 and s["duration"] == 200.0 and s["shuffle"] is True and s["repeat"] == 2 and s["can_seek"]
    assert players[1]["label"] == "Firefox" and not players[1]["playing"] and players[1]["can_seek"] is False


def test_linux_controls_target_one_player(monkeypatch):
    seen = []
    monkeypatch.setattr(media_linux.shutil, "which", lambda n: "/usr/bin/playerctl")
    monkeypatch.setattr(media_linux, "_run", lambda args, timeout=2.0: seen.append(args) or "")
    assert asyncio.run(media_linux.control("playpause", None, "spotify"))
    assert asyncio.run(media_linux.control("next", None, "spotify"))
    assert asyncio.run(media_linux.control("seek", 42, "spotify"))
    assert asyncio.run(media_linux.pause("firefox.instance42"))
    assert not asyncio.run(media_linux.control("explode", None, "spotify"))
    assert ["playerctl", "-p", "spotify", "play-pause"] in seen and ["playerctl", "-p", "spotify", "position", "42.0"] in seen
    assert ["playerctl", "-p", "firefox.instance42", "pause"] in seen


def test_linux_without_playerctl_shows_nothing(monkeypatch):
    monkeypatch.delenv("DOCKLY_NO_MEDIA", raising=False)
    monkeypatch.setattr(media_linux.shutil, "which", lambda n: None)
    assert asyncio.run(media_linux.players()) == [] and not asyncio.run(media_linux.control("playpause"))


# ------------------------------------------------------------------ macOS: Spotify / Music through AppleScript
def test_mac_players_come_from_applescript(monkeypatch):
    monkeypatch.delenv("DOCKLY_NO_MEDIA", raising=False)
    monkeypatch.setattr(media_mac.shutil, "which", lambda n: "/usr/bin/osascript")
    monkeypatch.setattr(media_mac, "_running", lambda app: app == "Spotify")
    monkeypatch.setattr(media_mac, "_script", lambda src, timeout=3.0: "Blinding, Lights||The Weeknd||After Hours||playing||65.5||200.0")
    p = asyncio.run(media_mac.players())
    assert len(p) == 1 and p[0]["title"] == "Blinding, Lights" and p[0]["playing"] and p[0]["duration"] == 200.0   # a comma in a title is safe


def test_mac_controls(monkeypatch):
    sent = []
    monkeypatch.setattr(media_mac.shutil, "which", lambda n: "/usr/bin/osascript")
    monkeypatch.setattr(media_mac, "_running", lambda app: True)
    monkeypatch.setattr(media_mac, "_script", lambda src, timeout=3.0: sent.append(src) or "")
    assert asyncio.run(media_mac.control("playpause", None, "Music"))
    assert asyncio.run(media_mac.control("seek", 12, "Spotify"))
    assert asyncio.run(media_mac.pause("Spotify"))
    assert not asyncio.run(media_mac.control("repeat", None, "Music"))
    assert 'tell application "Music" to playpause' in sent and 'set player position to 12.0' in sent[1]


# ------------------------------------------------------------------ volume without pycaw
@pytest.mark.parametrize("tool,get_out,expect", [
    ("wpctl", {"wpctl": "Volume: 0.42 [MUTED]\n"}, {"level": 42, "muted": True}),
    ("pactl", {"pactl-vol": "Volume: front-left: 32768 /  50% / -18.06 dB\n", "pactl-mute": "Mute: no\n"}, {"level": 50, "muted": False}),
    ("amixer", {"amixer": "  Front Left: Playback 40 [61%] [off]\n"}, {"level": 61, "muted": True}),
])
def test_linux_volume_tools_are_read(monkeypatch, tool, get_out, expect):
    monkeypatch.setattr(volume, "_SYSTEM", "Linux")
    monkeypatch.setattr(volume, "_linux_tool", lambda: tool)

    def fake(args, timeout=2.0):
        if args[0] == "wpctl":
            return get_out["wpctl"]
        if args[0] == "pactl":
            return get_out["pactl-vol"] if "get-sink-volume" in args else get_out["pactl-mute"]
        return get_out["amixer"]
    monkeypatch.setattr(volume, "_sh", fake)
    assert volume._cli_get() == expect


def test_linux_volume_is_set_with_the_right_commands(monkeypatch):
    sent = []
    monkeypatch.setattr(volume, "_SYSTEM", "Linux")
    monkeypatch.setattr(volume, "_linux_tool", lambda: "wpctl")
    monkeypatch.setattr(volume, "_sh", lambda args, timeout=2.0: sent.append(args) or "")
    assert volume._cli_set(level=35, mute=False)
    assert ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.35"] in sent and ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"] in sent


def test_mac_volume_uses_osascript(monkeypatch):
    sent = []
    monkeypatch.setattr(volume, "_SYSTEM", "Darwin")
    monkeypatch.setattr(volume, "_sh", lambda args, timeout=2.0: sent.append(args) or "40|false\n")
    assert volume._cli_get() == {"level": 40, "muted": False}
    assert volume._cli_set(level=55, mute=True)
    assert "set volume output volume 55" in sent[-1][-1] and "muted true" in sent[-1][-1]


# ------------------------------------------------------------------ windows on Linux (X11)
@pytest.mark.skipif(platform.system() == "Windows", reason="the Linux / macOS window helpers only exist off Windows")
def test_linux_window_lookup_reads_wmctrl(monkeypatch):
    from dockly import winfocus
    out = ("0x04200007  0 1234 host Terminal - dockly\\n".replace("\\n", "\n") + "0x04200099  0 5678 host Spotify Premium\n" + "0x00000001 -1 9 host Desktop\n")
    monkeypatch.setattr(winfocus, "AVAILABLE", True)
    monkeypatch.setattr(winfocus, "_MAC", False)
    monkeypatch.setattr(winfocus, "_sh", lambda args, timeout=2.0: out)
    monkeypatch.setattr(winfocus.psutil, "Process", lambda pid: type("P", (), {"name": lambda self: {1234: "gnome-terminal", 5678: "spotify"}[pid]})())
    assert [w[0] for w in winfocus.find_windows("title:terminal")] == ["0x04200007"]
    assert [w[0] for w in winfocus.find_windows("proc:spotify")] == ["0x04200099"]
    assert winfocus.find_windows("title:nothing") == []
    assert [w[0] for w in winfocus.find_windows_by_pid({5678})] == ["0x04200099"]


def test_mac_music_cover_art_is_read_once_per_track(monkeypatch):
    monkeypatch.delenv("DOCKLY_NO_MEDIA", raising=False)
    monkeypatch.setattr(media_mac.shutil, "which", lambda n: "/usr/bin/osascript")
    monkeypatch.setattr(media_mac, "_running", lambda app: app == "Music")
    media_mac._arts.clear()
    art_calls = []

    def fake_script(src, timeout=3.0):
        if "raw data of artwork" in src:
            path = src.split('POSIX file "', 1)[1].split('"', 1)[0]
            with open(path, "wb") as fh:
                fh.write(b"\x89PNG fake cover")
            art_calls.append(path)
            return ""
        return "Song||Artist||Album||playing||1||100"

    monkeypatch.setattr(media_mac, "_script", fake_script)
    p = asyncio.run(media_mac.players())
    assert p[0]["art"] > 0
    assert media_mac.art("Music") == (b"\x89PNG fake cover", "image/png")
    asyncio.run(media_mac.players())
    assert len(art_calls) == 1                                    # same track: not read again
    assert not any(os.path.exists(c) for c in art_calls)          # the temporary file is gone


def test_mac_spotify_shows_no_cover_and_fetches_nothing(monkeypatch):
    monkeypatch.delenv("DOCKLY_NO_MEDIA", raising=False)
    monkeypatch.setattr(media_mac.shutil, "which", lambda n: "/usr/bin/osascript")
    monkeypatch.setattr(media_mac, "_running", lambda app: app == "Spotify")
    media_mac._arts.clear()
    sent = []
    monkeypatch.setattr(media_mac, "_script", lambda src, timeout=3.0: sent.append(src) or "Song||Artist||Album||playing||1||100")
    assert asyncio.run(media_mac.players())[0]["art"] == 0
    assert not any("artwork" in s for s in sent)


# ------------------------------------------------------------------ windows on macOS (System Events)
_MAC_WINDOWS = "487\tBrave Browser\t1\tIssues - Brave\n3675\tCode\t1\tmain.py - dockly\n3675\tCode\t2\tREADME.md - other\n99\tFinder\t1\t\n"


@pytest.mark.skipif(platform.system() == "Windows", reason="the Linux / macOS window helpers only exist off Windows")
def test_mac_window_lookup_reads_system_events(monkeypatch):
    from dockly import winfocus
    monkeypatch.setattr(winfocus, "AVAILABLE", True)
    monkeypatch.setattr(winfocus, "_MAC", True)
    monkeypatch.setattr(winfocus, "_sh", lambda args, timeout=2.0: _MAC_WINDOWS)
    assert winfocus.find_windows("title:dockly") == [("3675:1", "main.py - dockly", "code")]
    assert [w[0] for w in winfocus.find_windows("proc:code")] == ["3675:1", "3675:2"]
    assert winfocus.find_windows("proc:finder") == []                       # untitled windows are skipped
    assert [w[0] for w in winfocus.find_windows_by_pid({487})] == ["487:1"]


@pytest.mark.skipif(platform.system() == "Windows", reason="the Linux / macOS window helpers only exist off Windows")
def test_mac_focus_by_title_raises_that_window(monkeypatch):
    from dockly import winfocus
    sent = []
    monkeypatch.setattr(winfocus, "AVAILABLE", True)
    monkeypatch.setattr(winfocus, "_MAC", True)
    monkeypatch.setattr(winfocus, "_sh", lambda args, timeout=2.0: sent.append(args) or _MAC_WINDOWS)
    assert winfocus.focus("title:readme")
    assert "unix id is 3675" in sent[-1][-1] and "window 2 of p" in sent[-1][-1]
    sent.clear()
    assert not winfocus.focus("title:nothing open")
    assert len(sent) == 1                                                    # only the lookup, nothing raised


@pytest.mark.skipif(platform.system() == "Windows", reason="the Linux / macOS window helpers only exist off Windows")
def test_mac_focus_by_app_does_not_launch_a_closed_app(monkeypatch):
    from dockly import winfocus
    sent = []
    monkeypatch.setattr(winfocus, "AVAILABLE", True)
    monkeypatch.setattr(winfocus, "_MAC", True)
    monkeypatch.setattr(winfocus, "_sh", lambda args, timeout=2.0: sent.append(args) or None)   # pgrep finds nothing
    assert not winfocus.focus("proc:Spotify")
    assert sent == [["pgrep", "-ix", "Spotify"]]                             # `activate` would have started it


# ------------------------------------------------------------------ Settings tells you what to install
def _hints(monkeypatch, system, np=True, vol=True, win=True, env=None):
    from dockly import main
    monkeypatch.setattr(main.platform, "system", lambda: system)
    monkeypatch.setattr(main.nowplaying, "AVAILABLE", np)
    monkeypatch.setattr(main.volume, "AVAILABLE", vol)
    monkeypatch.setattr(main.winfocus, "AVAILABLE", win)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("XDG_SESSION_TYPE", raising=False)
    for k, v in (env or {}).items():
        monkeypatch.setenv(k, v)
    return main.setup_hints()


def test_linux_with_every_tool_needs_no_hint(monkeypatch):
    assert _hints(monkeypatch, "Linux", env={"XDG_SESSION_TYPE": "x11"}) == []


def test_linux_names_each_missing_tool(monkeypatch):
    hints = " ".join(_hints(monkeypatch, "Linux", np=False, vol=False, win=False))
    assert "playerctl" in hints and "wpctl" in hints and "wmctrl" in hints


def test_linux_wayland_explains_window_focus(monkeypatch):
    assert any("Wayland" in h for h in _hints(monkeypatch, "Linux", env={"XDG_SESSION_TYPE": "wayland"}))


def test_windows_gets_no_linux_hints(monkeypatch):
    assert _hints(monkeypatch, "Windows", np=False, vol=False, win=False) == []


def test_status_carries_the_hints(monkeypatch):
    from fastapi.testclient import TestClient

    from dockly import main
    _hints(monkeypatch, "Linux", np=False)
    st = TestClient(main.admin, base_url="http://127.0.0.1:8766", client=("127.0.0.1", 50000)).get("/api/status").json()
    assert any("playerctl" in h for h in st["media_support"]["hints"]) and "window_focus" in st["media_support"]
