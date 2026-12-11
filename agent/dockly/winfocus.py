"""Bring an already-open window to the front instead of launching a second copy (Windows).

A "target" is a string:  "proc:code"      the window belongs to Code.exe        (process name without .exe)
                         "title:YouTube"   the window title contains YouTube      (case-insensitive)
"""
import ctypes
import platform
from ctypes import wintypes

WINDOWS = platform.system() == "Windows"
AVAILABLE = WINDOWS

if AVAILABLE:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    dwmapi = ctypes.windll.dwmapi
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
DWMWA_CLOAKED = 14
SW_RESTORE, SW_SHOW = 9, 5


def _title(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if not n:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _proc_name(hwnd) -> str:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value.rsplit("\\", 1)[-1].lower().removesuffix(".exe")
        return ""
    finally:
        kernel32.CloseHandle(h)


def _is_app_window(hwnd) -> bool:
    """A real window you could alt-tab to (not a tooltip, tray helper, or hidden/cloaked UWP shell)."""
    if not user32.IsWindowVisible(hwnd) or not _title(hwnd):
        return False
    ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex & WS_EX_TOOLWINDOW and not ex & WS_EX_APPWINDOW:
        return False
    cloaked = wintypes.DWORD()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
        return False
    return True


def find_windows(target: str) -> list[tuple[int, str, str]]:
    """[(hwnd, title, process)] top-to-bottom in z-order for windows matching the target."""
    if not AVAILABLE or not target:
        return []
    kind, _, needle = target.partition(":")
    if not needle:                       # plain text = title contains
        kind, needle = "title", target
    needle = needle.strip().lower()
    out = []

    def cb(hwnd, _):
        if _is_app_window(hwnd):
            title, proc = _title(hwnd), _proc_name(hwnd)
            if (kind == "proc" and proc == needle) or (kind == "title" and needle in title.lower()):
                out.append((hwnd, title, proc))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def find_windows_by_pid(pids) -> list[tuple[int, str, str]]:
    """[(hwnd, title, process)] of app windows owned by any of these process ids (z-order, top first)."""
    if not AVAILABLE or not pids:
        return []
    out = []

    def cb(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and _is_app_window(hwnd):
            out.append((hwnd, _title(hwnd), _proc_name(hwnd)))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def raise_window(hwnd) -> None:
    """Restore + bring one window to the front."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)
    # Windows only lets the foreground app take focus; a tap of ALT (the classic trick) lifts that restriction.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)


def focus(target: str) -> bool:
    """Restore + raise the first window that matches. True if one was found."""
    wins = find_windows(target)
    if not wins:
        return False
    hwnd = wins[0][0]
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)
    # Windows only lets the foreground app take focus; a tap of ALT (the classic trick) lifts that restriction.
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    return True


# ---------------------------------------------------------------------------------------------------------------------
# Linux (X11) with wmctrl / xdotool, and macOS with osascript: the same functions, a smaller feature set.
# ---------------------------------------------------------------------------------------------------------------------
if not WINDOWS:
    import shutil
    import subprocess

    import psutil

    _MAC = platform.system() == "Darwin"
    AVAILABLE = _MAC or shutil.which("wmctrl") is not None or shutil.which("xdotool") is not None

    def _sh(args, timeout=2.0):
        try:
            r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None

    def _linux_windows() -> list[tuple[str, str, str]]:
        """[(window id, title, process name)] from `wmctrl -lp` (X11; a Wayland-only session shows no windows)."""
        out, res, names = _sh(["wmctrl", "-lp"]) or "", [], {}
        for line in out.splitlines():
            parts = line.split(None, 4)                     # id desktop pid host title
            if len(parts) < 5 or parts[1] == "-1":
                continue
            wid, pid, title = parts[0], parts[2], parts[4]
            if pid not in names:
                try:
                    names[pid] = psutil.Process(int(pid)).name().lower().removesuffix(".exe")
                except (psutil.Error, ValueError):
                    names[pid] = ""
            res.append((wid, title, names[pid]))
        return res

    # macOS: System Events lists every window of every app in the Dock (window titles need the one-time Accessibility
    # permission for Terminal / Python: System Settings -> Privacy & Security -> Accessibility). A window id is "pid:n",
    # the n-th window of that process, which is what raise_window() needs to bring it forward.
    _MAC_LIST = """set out to {}
tell application "System Events"
  repeat with p in (every process whose background only is false)
    try
      set pid to unix id of p
      set pn to name of p
      set i to 0
      repeat with w in (windows of p)
        set i to i + 1
        set t to ""
        try
          set t to name of w
          if t is missing value then set t to ""
        end try
        set end of out to (pid as text) & tab & pn & tab & (i as text) & tab & t
      end repeat
    end try
  end repeat
end tell
set AppleScript's text item delimiters to linefeed
return out as text"""

    def _mac_windows() -> list[tuple[str, str, str, int]]:
        """[(window id "pid:n", title, process name lower-case, pid)] of titled windows; [] without the permission."""
        res = []
        for line in (_sh(["osascript", "-e", _MAC_LIST], timeout=4.0) or "").splitlines():
            parts = line.split("\t", 3)
            if len(parts) < 4 or not parts[0].isdigit() or not parts[3].strip():
                continue
            res.append((f"{parts[0]}:{parts[2]}", parts[3].strip(), parts[1].strip().lower(), int(parts[0])))
        return res

    def _match(kind: str, needle: str, title: str, proc: str) -> bool:
        return (kind == "proc" and proc == needle) or (kind == "title" and needle in title.lower())

    def find_windows(target: str) -> list[tuple[str, str, str]]:
        if not AVAILABLE or not target:
            return []
        kind, _, needle = target.partition(":")
        if not needle:
            kind, needle = "title", target
        needle = needle.strip().lower()
        if _MAC:
            return [(w, t, p) for w, t, p, _pid in _mac_windows() if _match(kind, needle, t, p)]
        return [w for w in _linux_windows() if _match(kind, needle, w[1], w[2])]

    def find_windows_by_pid(pids) -> list[tuple[str, str, str]]:
        if not AVAILABLE or not pids:
            return []
        if _MAC:
            return [(w, t, p) for w, t, p, pid in _mac_windows() if pid in pids]
        out, res = _sh(["wmctrl", "-lp"]) or "", []
        for line in out.splitlines():
            parts = line.split(None, 4)
            if len(parts) >= 5 and parts[1] != "-1" and parts[2].isdigit() and int(parts[2]) in pids:
                res.append((parts[0], parts[4], ""))
        return res

    def _mac_raise(wid: str) -> bool:
        pid, _, n = str(wid).partition(":")
        if not pid.isdigit() or not n.isdigit():
            return False
        return _sh(["osascript", "-e", f"""tell application "System Events"
  set p to first process whose unix id is {int(pid)}
  set frontmost of p to true
  try
    perform action "AXRaise" of window {int(n)} of p
  end try
end tell"""]) is not None

    def raise_window(hwnd) -> None:
        if _MAC:
            _mac_raise(hwnd)
        elif shutil.which("wmctrl"):
            _sh(["wmctrl", "-ia", str(hwnd)])
        elif shutil.which("xdotool"):
            _sh(["xdotool", "windowactivate", str(hwnd)])

    def focus(target: str) -> bool:
        """Raise the first matching window. macOS: `proc:Name` activates that app (it need not have a window open);
        `title:...` raises the window with that title (System Events asks for the Accessibility permission once)."""
        if _MAC:
            kind, _, name = target.partition(":")
            if kind == "proc" and name.strip():
                name = name.strip().replace('"', "")
                return _sh(["pgrep", "-ix", name]) is not None and _sh(["osascript", "-e", f'tell application "{name}" to activate']) is not None
            wins = find_windows(target)
            return bool(wins) and _mac_raise(wins[0][0])
        wins = find_windows(target)
        if not wins:
            return False
        raise_window(wins[0][0])
        return True
