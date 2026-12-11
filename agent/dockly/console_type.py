"""Type text into a running Claude Code session's own console (Windows), as if you typed it at the keyboard.

Run as a separate, console-less helper:   python -m dockly.console_type <pid> [--no-enter]   (text on stdin, UTF-8)

It attaches to the console of process <pid> and writes key events straight into that console's input buffer. That
reaches exactly that session (even in a background tab or a minimised window) and never moves keyboard focus, so it
cannot land in another window, tab or your editor. It runs in its own process because a process can only be attached
to one console at a time, and Dockly's own server must not give up its handles to do it.
"""
import ctypes
import sys
import time

if sys.platform == "win32":
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE

    class _KEY(ctypes.Structure):
        _fields_ = [("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD), ("wVirtualKeyCode", wintypes.WORD),
                    ("wVirtualScanCode", wintypes.WORD), ("uChar", wintypes.WCHAR), ("dwControlKeyState", wintypes.DWORD)]

    class _EV(ctypes.Union):
        _fields_ = [("KeyEvent", _KEY), ("_pad", ctypes.c_byte * 16)]

    class _REC(ctypes.Structure):
        _fields_ = [("EventType", wintypes.WORD), ("Event", _EV)]

ENTER_DELAY = 0.35     # a pause before Enter, so Claude Code sees the text first and the Enter as "send", not as pasted text


def _records(text: str, vk: int = 0):
    out = []
    for ch in text:
        for down in (True, False):
            r = _REC()
            r.EventType = 1                     # KEY_EVENT
            r.Event.KeyEvent.bKeyDown = down
            r.Event.KeyEvent.wRepeatCount = 1
            r.Event.KeyEvent.wVirtualKeyCode = vk
            r.Event.KeyEvent.uChar = ch
            out.append(r)
    return out


def _write(h, recs) -> None:
    for i in range(0, len(recs), 512):
        part = recs[i:i + 512]
        arr = (_REC * len(part))(*part)
        n = wintypes.DWORD()
        if not k32.WriteConsoleInputW(h, arr, len(part), ctypes.byref(n)):
            raise OSError(ctypes.get_last_error(), "WriteConsoleInputW failed")


def type_into(pid: int, text: str, enter: bool = True) -> None:
    k32.FreeConsole()
    if not k32.AttachConsole(pid):
        raise OSError(ctypes.get_last_error(), "could not attach to that session's console")
    try:
        h = k32.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)   # read/write, shared, OPEN_EXISTING
        if not h or h == wintypes.HANDLE(-1).value:
            raise OSError(ctypes.get_last_error(), "could not open that session's console input")
        try:
            if text:
                _write(h, _records(text))
            if enter:
                time.sleep(ENTER_DELAY)
                _write(h, _records("\r", vk=0x0D))
        finally:
            k32.CloseHandle(h)
    finally:
        k32.FreeConsole()


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if sys.platform != "win32" or not argv or not argv[0].isdigit():
        return 2
    text = sys.stdin.buffer.read().decode("utf-8", "replace")
    try:
        type_into(int(argv[0]), text, enter="--no-enter" not in argv)
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
