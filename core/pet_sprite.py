"""
Native per-pixel-alpha window for the desktop pet (Windows).

WebView2 windows can't be truly transparent on Windows (a colour key or window
region still leaves the browser host's dark fill), so the pet's 3D frames —
rendered by three.js in the pet page — are copied into a layered window with
UpdateLayeredWindow. Result: soft antialiased edges, the desktop showing
through, and clicks passing straight through empty pixels.

Mouse events (enter / leave / click / double-click / right-click / drag) are
forwarded to a callback.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte), ("SourceConstantAlpha", ctypes.c_byte),
                ("AlphaFormat", ctypes.c_byte)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD), ("hwndTrack", wintypes.HWND),
                ("dwHoverTime", wintypes.DWORD)]


class MSG(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT), ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM), ("time", wintypes.DWORD), ("pt", wintypes.POINT)]


if sys.platform == "win32":
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p,
                                           wintypes.HDC, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = ctypes.c_ssize_t
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.TrackMouseEvent.argtypes = [ctypes.c_void_p]
    user32.GetMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.c_void_p]
    user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.SetCursor.argtypes = [wintypes.HANDLE]
    user32.SetCapture.argtypes = [wintypes.HWND]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p),
                                       wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE

WM_DESTROY, WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0002, 0x0200, 0x0201, 0x0202, 0x0203
WM_RBUTTONUP, WM_MOUSELEAVE, WM_NCLBUTTONDOWN, WM_SETCURSOR, WM_APP = 0x0205, 0x02A3, 0x00A1, 0x0020, 0x8000
WS_POPUP = 0x80000000
WS_EX_LAYERED, WS_EX_TOPMOST, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x8, 0x80, 0x08000000


class LayeredSprite:
    def __init__(self, title: str, on_event=None, click_through: bool = False):
        self.title = title
        self.click_through = click_through   # every click goes to the app underneath (pointing ink)
        self.on_event = on_event          # (event, x, y) — x/y in window pixels
        self.hwnd = None
        self.size = (0, 0)
        self._frame = None                # (bgra bytes, w, h) waiting to be shown
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._tracking = False
        self._down = None
        self._memdc = self._dib = self._bits = None
        self._dib_size = (0, 0)
        self._proc = WNDPROC(self._wndproc)   # keep a reference
        self._thread = threading.Thread(target=self._run, daemon=True)

    # ── lifecycle ──────────────────────────────────────────────────────
    def start(self, x: int, y: int, w: int, h: int) -> bool:
        self._start_geo = (x, y, w, h)
        self._thread.start()
        return self._ready.wait(5)

    def _run(self):
        hinst = kernel32.GetModuleHandleW(None)
        cls = f"CantoWorkPetSprite{id(self)}"
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0x0008                                 # CS_DBLCLKS
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = cls
        wc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32649))   # IDC_HAND
        user32.RegisterClassExW(ctypes.byref(wc))
        x, y, w, h = self._start_geo
        ex = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.click_through:
            ex |= 0x20                                    # WS_EX_TRANSPARENT
        self.hwnd = user32.CreateWindowExW(ex, cls, self.title, WS_POPUP, x, y, w, h, None, None, hinst, None)
        self.size = (w, h)

        user32.ShowWindow(self.hwnd, 4)                   # SW_SHOWNOACTIVATE
        self._ready.set()
        msg = MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def close(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, 0x0010, 0, 0)      # WM_CLOSE → DestroyWindow → WM_DESTROY

    # ── frames ─────────────────────────────────────────────────────────
    def push(self, bgra: bytes, w: int, h: int, pos: tuple | None = None):
        """Queue a premultiplied BGRA frame (top-down); the UI thread paints it.
        `pos` (screen px) moves the window in the same update, so a frame never shows in the wrong place."""
        with self._lock:
            self._frame = (bgra, w, h, pos)
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP + 1, 0, 0)

    def _paint(self):
        with self._lock:
            f, self._frame = self._frame, None
        if not f or not self.hwnd:
            return
        data, w, h, pos = f
        screen = user32.GetDC(None)
        if self._dib_size != (w, h):
            if self._memdc:
                gdi32.DeleteObject(self._dib)
                gdi32.DeleteDC(self._memdc)
            bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
            self._bits = ctypes.c_void_p()
            self._memdc = gdi32.CreateCompatibleDC(screen)
            self._dib = gdi32.CreateDIBSection(screen, ctypes.byref(bmi), 0, ctypes.byref(self._bits), None, 0)
            gdi32.SelectObject(self._memdc, self._dib)
            self._dib_size = (w, h)
        ctypes.memmove(self._bits, data, w * h * 4)
        size = wintypes.SIZE(w, h)
        src = wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)               # AC_SRC_OVER, per-pixel AC_SRC_ALPHA
        dst = wintypes.POINT(int(pos[0]), int(pos[1])) if pos else None
        user32.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(dst) if dst else None, ctypes.byref(size),
                                   self._memdc, ctypes.byref(src), 0, ctypes.byref(blend), 2)  # ULW_ALPHA
        user32.ReleaseDC(None, screen)
        self.size = (w, h)

    # ── geometry ───────────────────────────────────────────────────────
    def rect(self):
        r = wintypes.RECT()
        if self.hwnd:
            user32.GetWindowRect(self.hwnd, ctypes.byref(r))
        return r

    def move(self, x: int, y: int):
        if self.hwnd:
            user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), int(x), int(y), 0, 0, 0x0001 | 0x0010)   # TOPMOST, NOSIZE|NOACTIVATE

    def show(self, on: bool):
        if self.hwnd:
            user32.ShowWindow(self.hwnd, 4 if on else 0)          # SW_SHOWNOACTIVATE / SW_HIDE

    def raise_top(self):
        if self.hwnd:
            user32.SetWindowPos(self.hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    # ── input ──────────────────────────────────────────────────────────
    def _emit(self, ev, lp=0):
        x, y = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value
        if self.on_event:
            try:
                self.on_event(ev, x, y)
            except Exception:
                pass

    def _wndproc(self, hwnd, msg, wp, lp):
        if msg == WM_APP + 1:
            self._paint()
            return 0
        if msg == WM_MOUSEMOVE:
            if not self._tracking:
                tme = TRACKMOUSEEVENT(ctypes.sizeof(TRACKMOUSEEVENT), 0x2, hwnd, 0)   # TME_LEAVE
                user32.TrackMouseEvent(ctypes.byref(tme))
                self._tracking = True
                self._emit("enter", lp)
            if self._down and (wp & 0x1):
                x, y = ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value
                if abs(x - self._down[0]) > 4 or abs(y - self._down[1]) > 4:
                    self._down = None
                    self._emit("dragstart", 0)
                    user32.ReleaseCapture()
                    user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, 2, 0)     # native move loop
                    self._emit("dragged", 0)
            return 0
        if msg == WM_MOUSELEAVE:
            self._tracking = False
            self._emit("leave", lp)
            return 0
        if msg == WM_LBUTTONDOWN:
            self._down = (ctypes.c_short(lp & 0xFFFF).value, ctypes.c_short((lp >> 16) & 0xFFFF).value, time.time())
            user32.SetCapture(hwnd)
            return 0
        if msg == WM_LBUTTONUP:
            user32.ReleaseCapture()
            if self._down and time.time() - self._down[2] < 0.5:
                self._emit("click", lp)
            self._down = None
            return 0
        if msg == WM_LBUTTONDBLCLK:
            self._emit("dblclick", lp)
            return 0
        if msg == WM_RBUTTONUP:
            self._emit("menu", lp)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        if msg == 0x0010:                                 # WM_CLOSE
            user32.DestroyWindow(hwnd)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)
