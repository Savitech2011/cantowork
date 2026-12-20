"""
No separate Windows title strip on the main CantoWork window (Windows).

The window keeps its real frame — so Aero Snap, the drop shadow, rounded corners, maximise
that respects the taskbar and resizing from the left/right/bottom edges all stay native — but
the caption (the dark strip with "CantoWork" and the three buttons) is removed by answering
WM_NCCALCSIZE ourselves. The app draws its own minimise / maximise / close buttons in its top
bar (app.js) and asks for these through the js_api:
  drag()            move the window (the top bar's empty area was pressed)
  resize(edge)      resize from an edge the frame no longer covers (the top)
  minimize() / toggle_max() / close() / is_max()
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallWindowProcW.restype = LRESULT
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT]
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = LRESULT
    user32.GetCursorPos.argtypes = [ctypes.c_void_p]

WM_NCCALCSIZE, WM_SYSCOMMAND = 0x0083, 0x0112
SC_SIZE, SC_MOVE, SC_MINIMIZE, SC_MAXIMIZE, SC_RESTORE, SC_CLOSE = 0xF000, 0xF010, 0xF020, 0xF030, 0xF120, 0xF060
HTCAPTION = 2
EDGES = {"left": 1, "right": 2, "top": 3, "topleft": 4, "topright": 5, "bottom": 6, "bottomleft": 7, "bottomright": 8}

_state: dict = {"hwnd": 0, "old": None, "proc": None}


WM_APP_DRAG = 0x8000 + 77
WM_NCLBUTTONDOWN = 0x00A1


def _proc(hwnd, msg, wp, lp):
    old = _state["old"]
    if msg == WM_APP_DRAG:
        # on the window's own thread: let go of the web view's mouse capture, then hand the press
        # to Windows as a press on the title bar — its native move loop runs (snap included)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.ReleaseCapture()
        user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, (pt.y & 0xFFFF) << 16 | (pt.x & 0xFFFF))
        return 0
    if msg == WM_NCCALCSIZE and wp:
        rc = ctypes.cast(lp, ctypes.POINTER(wintypes.RECT)).contents
        top = rc.top
        left = rc.left
        r = user32.CallWindowProcW(old, hwnd, msg, wp, lp)
        # keep the native left/right/bottom frame (invisible resize borders), drop the caption;
        # when maximised the window hangs past the screen edge by the frame width, so inset by it
        rc.top = top + ((rc.left - left) if user32.IsZoomed(hwnd) else 0)
        return r
    return user32.CallWindowProcW(old, hwnd, msg, wp, lp)


def install(hwnd: int) -> bool:
    """Remove the title strip from this window (once)."""
    if sys.platform != "win32" or not hwnd or _state["hwnd"]:
        return False
    cb = WNDPROC(_proc)
    _state["proc"] = cb                                      # keep the callback alive
    _state["old"] = user32.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))   # GWLP_WNDPROC
    if not _state["old"]:
        _state["proc"] = None
        return False
    _state["hwnd"] = hwnd
    # recalculate the frame now: SWP_FRAMECHANGED | NOMOVE | NOSIZE | NOZORDER | NOACTIVATE
    user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0020 | 0x0002 | 0x0001 | 0x0004 | 0x0010)
    return True


def active() -> bool:
    return bool(_state["hwnd"])


def _cmd(sc: int, extra: int = 0) -> bool:
    h = _state["hwnd"]
    if not h:
        return False
    return bool(user32.PostMessageW(h, WM_SYSCOMMAND, sc | extra, 0))


def drag() -> bool:
    """Start moving the window with the mouse button that is already down (snap works too)."""
    h = _state["hwnd"]
    return bool(h and user32.PostMessageW(h, WM_APP_DRAG, 0, 0))


def resize(edge: str) -> bool:
    return _cmd(SC_SIZE, EDGES.get(str(edge), 0)) if str(edge) in EDGES else False


def minimize() -> bool:
    return _cmd(SC_MINIMIZE)


def is_max() -> bool:
    h = _state["hwnd"]
    return bool(h and user32.IsZoomed(h))


def toggle_max() -> bool:
    _cmd(SC_RESTORE if is_max() else SC_MAXIMIZE)
    return not is_max()          # the state it is going to


def close() -> bool:
    """The same as the old title bar's X (the app's normal closing runs)."""
    return _cmd(SC_CLOSE)
