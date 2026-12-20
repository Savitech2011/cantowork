"""
Put dictated text into whatever app has focus (Windows).

Paste is the most reliable way into every kind of app (browsers, Electron,
Office, terminals). The clipboard is saved and put back afterwards, and the
dictated text is marked so it stays out of Windows' clipboard history.
When the clipboard holds something that isn't plain text (an image, files),
it is left alone and the text is typed as Unicode keystrokes instead.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

from utils.logger import get_logger

log = get_logger(__name__)

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
TEXT_FORMATS = {1, 7, 13, 16}             # CF_TEXT, CF_OEMTEXT, CF_UNICODETEXT, CF_LOCALE

if sys.platform == "win32":
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32.OpenClipboard.argtypes = [wintypes.HWND]
    _u32.GetClipboardData.argtypes = [wintypes.UINT]
    _u32.GetClipboardData.restype = wintypes.HANDLE
    _u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    _u32.SetClipboardData.restype = wintypes.HANDLE
    _u32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    _u32.EnumClipboardFormats.restype = wintypes.UINT
    _u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    _u32.RegisterClipboardFormatW.restype = wintypes.UINT
    _k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    _k32.GlobalAlloc.restype = wintypes.HGLOBAL
    _k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    _k32.GlobalLock.restype = ctypes.c_void_p
    _k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    _u32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]


def _open(retries: int = 10) -> bool:
    for _ in range(retries):
        if _u32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def _formats() -> list[int]:
    out, f = [], 0
    while True:
        f = _u32.EnumClipboardFormats(f)
        if not f:
            break
        out.append(f)
    return out


def _get_text() -> str | None:
    h = _u32.GetClipboardData(CF_UNICODETEXT)
    if not h:
        return None
    p = _k32.GlobalLock(h)
    try:
        return ctypes.wstring_at(p) if p else None
    finally:
        _k32.GlobalUnlock(h)


def _set_text(text: str, private: bool = True):
    data = (text + "\0").encode("utf-16-le")
    h = _k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    p = _k32.GlobalLock(h)
    ctypes.memmove(p, data, len(data))
    _k32.GlobalUnlock(h)
    _u32.EmptyClipboard()
    _u32.SetClipboardData(CF_UNICODETEXT, h)
    if private:   # keep dictation out of Win+V history and cloud clipboard
        for name in ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory",
                     "CanUploadToCloudClipboard"):
            fmt = _u32.RegisterClipboardFormatW(name)
            hz = _k32.GlobalAlloc(GMEM_MOVEABLE, 4)
            pz = _k32.GlobalLock(hz)
            ctypes.memmove(pz, b"\0\0\0\0", 4)
            _k32.GlobalUnlock(hz)
            _u32.SetClipboardData(fmt, hz)


# ── keystrokes ───────────────────────────────────────────────────────────
class _KI(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", _KI), ("pad", ctypes.c_byte * 32)]


class _IN(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send(events: list[tuple[int, int, int]]):
    arr = (_IN * len(events))()
    for i, (vk, scan, flags) in enumerate(events):
        arr[i].type = 1
        arr[i].u.ki = _KI(vk, scan, flags, 0, 0)
    _u32.SendInput(len(events), ctypes.byref(arr), ctypes.sizeof(_IN))


def _chord(*vks: int):
    _send([(vk, 0, 0) for vk in vks])
    time.sleep(0.02)
    _send([(vk, 0, 2) for vk in reversed(vks)])


def type_unicode(text: str):
    """Type text as Unicode keystrokes; line breaks as Shift+Enter (Enter would send a chat message)."""
    lines = text.split("\n")
    for li, line in enumerate(lines):
        units = line.encode("utf-16-le")
        codes = [int.from_bytes(units[i:i + 2], "little") for i in range(0, len(units), 2)]
        i = 0
        while i < len(codes):
            # press and release go in separate batches a few ms apart: rich editors (the new
            # Notepad, for one) drop and repeat keys when both arrive in the same SendInput call
            n = 2 if 0xD800 <= codes[i] <= 0xDBFF and i + 1 < len(codes) else 1
            chunk = codes[i:i + n]
            _send([(0, c, 0x4) for c in chunk])                  # KEYEVENTF_UNICODE
            time.sleep(0.009)
            _send([(0, c, 0x4 | 0x2) for c in chunk])            # ... + KEYUP
            time.sleep(0.009)
            i += n
        if li < len(lines) - 1:
            _chord(0x10, 0x0D)
            time.sleep(0.08)               # let the editor finish the new line before typing on


def insert_text(text: str) -> str:
    """Insert into the focused app. Returns 'paste' or 'type'."""
    if sys.platform != "win32" or not text:
        return "none"
    from core.companion.hotkeys import wait_modifiers_up
    wait_modifiers_up(2.0)                   # Ctrl/Win/Alt still down would turn Ctrl+V into something else
    time.sleep(0.03)
    saved = None
    use_paste = False
    if _open():
        try:
            fmts = _formats()
            if all(f in TEXT_FORMATS or f >= 0xC000 for f in fmts) and not any(f in (2, 8, 15, 17) for f in fmts):
                saved = _get_text() if CF_UNICODETEXT in fmts else ""
                _set_text(text)
                use_paste = True
        finally:
            _u32.CloseClipboard()
    if not use_paste:
        type_unicode(text)
        return "type"
    _chord(0x11, 0x56)                       # Ctrl+V
    time.sleep(0.35)                         # let the app read it before the clipboard goes back
    if _open():
        try:
            if saved:
                _set_text(saved, private=False)
            else:
                _u32.EmptyClipboard()
        finally:
            _u32.CloseClipboard()
    return "paste"
