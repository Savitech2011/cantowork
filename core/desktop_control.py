"""
CantoWork Desktop Control — the engine behind multi-agent computer use.

Several agents can work on the same Windows desktop at once. Four ideas make
that safe:

  1. Snapshot refs. Each look at a window gives every interactive element a
     ref such as "@k3f9q2xa:e12". The snapshot id is part of the ref, so a ref
     from an old look (or an element that vanished) is refused as STALE_REF
     instead of clicking whatever now sits at those pixels.

  2. Headless first. Buttons, checkboxes, list items, menus and text fields are
     driven through Windows UI Automation patterns (Invoke, Toggle, Select,
     ExpandCollapse, Value, ScrollItem). Those calls never move the real mouse
     and never need the window in front, so agents don't fight over input.

  3. One physical-input lock. Real keystrokes and pixel clicks (games, canvas
     editors, shortcuts) still need the single mouse and keyboard. Those go
     through one lock: the agent brings its own window forward, acts, and lets
     go. Other agents keep working headless meanwhile.

  4. Window claims. Every agent works in windows it claimed. Another agent
     asking for a claimed window is told who has it.

Each agent gets a DesktopSession with its own worker thread (UI Automation
COM objects belong to the thread that made them) and its own colour, used by
its ghost cursor on the desktop overlay.
"""

from __future__ import annotations

import asyncio
import contextvars
import ctypes
try:
    import ctypes.wintypes as wt
except Exception:  # pragma: no cover - only some non-Windows Pythons refuse this
    import types as _types
    wt = _types.SimpleNamespace(DWORD=ctypes.c_uint32, LONG=ctypes.c_int32, WORD=ctypes.c_uint16)
import io
import os
import secrets
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from utils.logger import get_logger

log = get_logger(__name__)

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

try:
    import uiautomation as uia
    UIA_AVAILABLE = True
except Exception:  # pragma: no cover - not on Windows
    uia = None
    UIA_AVAILABLE = False

# Own WinDLL instances with real 64-bit handle types, so we never fight other
# modules over ctypes.windll's shared argtypes (default c_int truncates handles).
if IS_WIN:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    for _fn, _res, _args in (
        (user32.GetWindowDC, wt.HDC, [wt.HWND]),
        (user32.ReleaseDC, ctypes.c_int, [wt.HWND, wt.HDC]),
        (user32.PrintWindow, wt.BOOL, [wt.HWND, wt.HDC, wt.UINT]),
        (user32.GetForegroundWindow, wt.HWND, []),
        (user32.GetWindow, wt.HWND, [wt.HWND, wt.UINT]),
        (user32.GetWindowThreadProcessId, wt.DWORD, [wt.HWND, ctypes.POINTER(wt.DWORD)]),
        (gdi32.CreateCompatibleDC, wt.HDC, [wt.HDC]),
        (gdi32.CreateCompatibleBitmap, wt.HBITMAP, [wt.HDC, ctypes.c_int, ctypes.c_int]),
        (gdi32.SelectObject, wt.HGDIOBJ, [wt.HDC, wt.HGDIOBJ]),
        (gdi32.DeleteObject, wt.BOOL, [wt.HGDIOBJ]),
        (gdi32.DeleteDC, wt.BOOL, [wt.HDC]),
        (gdi32.GetDIBits, ctypes.c_int, [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p,
                                         ctypes.c_void_p, wt.UINT]),
        (kernel32.OpenProcess, wt.HANDLE, [wt.DWORD, wt.BOOL, wt.DWORD]),
        (kernel32.CloseHandle, wt.BOOL, [wt.HANDLE]),
    ):
        _fn.restype, _fn.argtypes = _res, _args
else:
    user32 = gdi32 = kernel32 = None

# Colours handed out to agents in turn (ghost cursor + click ripple).
PALETTE = ["#2f7bff", "#ff5c8a", "#16b38a", "#ff9f1a", "#8b5cf6", "#00a3c4", "#e5484d", "#6b8e23"]

INTERACTIVE = {
    "ButtonControl", "MenuItemControl", "ListItemControl", "TabItemControl",
    "EditControl", "CheckBoxControl", "RadioButtonControl", "ComboBoxControl",
    "HyperlinkControl", "TreeItemControl", "SplitButtonControl", "MenuControl",
    "DocumentControl", "SliderControl", "DataItemControl", "SpinnerControl",
}

# Windows we never offer to agents.
_SKIP_TITLES = {"", "Program Manager", "Taskbar", "New notification", "canto-overlay"}
_SKIP_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW",
                 "Windows.UI.Core.CoreWindow", "TkTopLevel"}


class DesktopError(RuntimeError):
    """An action failed in a way the planner should hear about verbatim."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


# ─────────────────────────────────────────────────────────── win32 helpers

def _window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def list_top_windows() -> list[dict]:
    """Visible top-level app windows, front-most first."""
    out: list[dict] = []
    own_pid = os.getpid()

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER
                return True
            title = _window_title(hwnd).strip()
            cls = _window_class(hwnd)
            if title in _SKIP_TITLES or cls in _SKIP_CLASSES:
                return True
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == own_pid:
                return True
            l, t, r, b = window_rect(hwnd)
            if r - l < 80 or b - t < 60:
                return True
            out.append({"hwnd": int(hwnd), "title": title[:90], "pid": pid.value,
                        "minimized": bool(user32.IsIconic(hwnd))})
        except Exception:
            pass
        return True

    user32.EnumWindows(cb, 0)
    return out


def process_name(pid: int) -> str:
    """Executable name of a process ('notepad.exe'), '' if unreadable."""
    h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wt.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
    finally:
        kernel32.CloseHandle(h)
    return ""


def bring_to_front(hwnd: int) -> bool:
    """Reliably foreground a window (Windows blocks plain SetForegroundWindow
    from background processes, so attach to the current foreground thread)."""
    if not is_window(hwnd):
        return False
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    cur = kernel32.GetCurrentThreadId()
    fg_thread = user32.GetWindowThreadProcessId(fg, None)
    attached = False
    try:
        if fg_thread and fg_thread != cur:
            attached = bool(user32.AttachThreadInput(fg_thread, cur, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(fg_thread, cur, False)
    for _ in range(10):
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.03)
    return user32.GetForegroundWindow() == hwnd


class _BITMAPINFOHEADER(ctypes.Structure):  # (Windows only; harmless elsewhere)
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def capture_window(hwnd: int):
    """Picture of one window even when other windows cover it (PrintWindow
    with PW_RENDERFULLCONTENT). Falls back to a screen grab of its rectangle."""
    from PIL import Image, ImageGrab

    l, t, r, b = window_rect(hwnd)
    w, h = max(r - l, 1), max(b - t, 1)
    img = None
    hdc = user32.GetWindowDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    try:
        if user32.PrintWindow(hwnd, mem, 2):
            bih = _BITMAPINFOHEADER()
            bih.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bih.biWidth, bih.biHeight = w, -h
            bih.biPlanes, bih.biBitCount = 1, 32
            buf = ctypes.create_string_buffer(w * h * 4)
            if gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bih), 0):
                img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1)
                if img.getextrema() in (((0, 0), (0, 0), (0, 0)),):
                    img = None  # GPU surface PrintWindow can't read
    finally:
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(hwnd, hdc)
    if img is None:
        img = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    return img


def jpeg(img, max_w: int = 1280, quality: int = 70) -> tuple[bytes, float]:
    """Downscaled JPEG and the scale factor (image px → real px)."""
    scale = 1.0
    if img.width > max_w:
        scale = img.width / max_w
        img = img.resize((max_w, int(img.height / scale)))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="JPEG", quality=quality)
    return buf.getvalue(), scale


def _restore_quietly(hwnd: int):
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE — restore without stealing focus


# macOS: same functions on Quartz + the Accessibility API (core/desktop_mac.py).
if IS_MAC:
    from core import desktop_mac as _mac
    _window_title = _mac.window_title
    window_rect = _mac.window_rect
    is_window = _mac.is_window
    list_top_windows = _mac.list_top_windows
    process_name = _mac.process_name
    bring_to_front = _mac.bring_to_front
    capture_window = _mac.capture_window
    _restore_quietly = _mac.restore_quietly
else:
    _mac = None


# ───────────────────────────────────────────────────── physical input lock

class InputLock:
    """One owner of the real mouse + keyboard at a time, across threads and
    event loops. Waiters poll so the asyncio loop stays free."""

    def __init__(self):
        self._lock = threading.Lock()
        self.holder: str = ""

    async def acquire(self, key: str, timeout: float = 90.0):
        deadline = time.monotonic() + timeout
        while not self._lock.acquire(blocking=False):
            if time.monotonic() > deadline:
                raise DesktopError("INPUT_BUSY", f"the mouse and keyboard stayed busy ({self.holder}) "
                                                 "for too long; try a headless action or wait")
            await asyncio.sleep(0.05)
        self.holder = key

    def release(self):
        self.holder = ""
        try:
            self._lock.release()
        except RuntimeError:
            pass


# ──────────────────────────────────────────────────────────────── sessions

class DesktopSession:
    """One agent's view of the desktop: its windows, its latest snapshot,
    its colour and its own UI Automation thread."""

    def __init__(self, hub: "DesktopHub", key: str, label: str, color: str):
        self.hub = hub
        self.key = key
        self.label = label
        self.color = color
        self.hwnd: int = 0
        self.snap_id: str = ""
        self.elements: dict[str, dict] = {}
        self.cursor: tuple[int, int] | None = None
        self.busy = False
        self._pool = ThreadPoolExecutor(max_workers=1, initializer=self._thread_init,
                                        thread_name_prefix=f"desk-{key[:16]}")

    @staticmethod
    def _thread_init():
        if UIA_AVAILABLE:
            # Keep the initializer alive for the thread's lifetime.
            threading.current_thread()._cw_uia = uia.UIAutomationInitializerInThread()

    async def call(self, fn, *args):
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._pool, lambda: fn(*args))

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ── window ────────────────────────────────────────────────────────────
    def use_window(self, hwnd: int):
        hwnd = int(hwnd)
        if not is_window(hwnd):
            raise DesktopError("NO_WINDOW", f"window {hwnd} doesn't exist (any more)")
        owner = self.hub.claim(hwnd, self.key)
        if owner != self.key:
            raise DesktopError("WINDOW_CLAIMED", f"'{_window_title(hwnd)}' is being used by "
                                                 f"{self.hub.label_of(owner)}; pick or launch another window")
        if self.hwnd and self.hwnd != hwnd:
            self.hub.release_window(self.hwnd, self.key)
        self.hwnd = hwnd
        self.snap_id, self.elements = "", {}
        _restore_quietly(hwnd)

    # ── snapshot ──────────────────────────────────────────────────────────
    def snapshot_sync(self, max_elements: int = 90) -> str:
        """Fresh ref list for this session's window (runs on the session thread)."""
        if not self.hwnd or not is_window(self.hwnd):
            raise DesktopError("NO_WINDOW", "no window selected — use_window or launch first")
        self.snap_id = secrets.token_hex(4)
        self.elements = {}
        lines: list[str] = []
        if _mac is not None:
            return _mac.snapshot(self, max_elements)
        if not UIA_AVAILABLE:
            return ""
        wl, wt_, wr, wb = window_rect(self.hwnd)
        try:                                   # one-call cached snapshot (core/live/fastuia.py)
            from core.live import fastuia
            fast = fastuia.snapshot(self.hwnd, (wl, wt_, wr, wb), max_elements=max(max_elements, 120))
        except Exception as e:
            log.debug("fast snapshot failed: %s", e)
            fast = None
        if fast:
            for i, d in enumerate(fast, 1):
                eid = f"e{i}"
                self.elements[eid] = {"ctrl": d["ctrl"], "role": d["role"], "name": d["name"],
                                      "x": d["x"], "y": d["y"], "actions": d["actions"],
                                      "rect": d["rect"], "password": d["password"]}
                lines.append(f"@{self.snap_id}:{eid} {d['role']} '{d['name']}'{d['extra']} "
                             f"{{{','.join(d['actions']) or 'click'}}}")
            title = _window_title(self.hwnd)[:80]
            return f"Window: {title} (hwnd {self.hwnd})\n" + "\n".join(lines)
        root = uia.ControlFromHandle(self.hwnd)
        if not root:
            return ""

        def walk(ctrl, depth):
            if len(self.elements) >= max_elements or depth > 14:
                return
            try:
                children = ctrl.GetChildren()
            except Exception:
                return
            for child in children:
                if len(self.elements) >= max_elements:
                    return
                try:
                    ct = child.ControlTypeName
                    if ct in INTERACTIVE and not child.IsOffscreen:
                        r = child.BoundingRectangle
                        if r and r.width() > 1 and r.height() > 1 and r.right > wl and r.left < wr \
                                and r.bottom > wt_ and r.top < wb:
                            name = (child.Name or "").strip().replace("\n", " ")[:60]
                            if name or ct in ("EditControl", "DocumentControl", "ComboBoxControl"):
                                eid = f"e{len(self.elements) + 1}"
                                acts = _patterns(child)
                                extra = ""
                                if "value" in acts:
                                    try:
                                        v = (child.GetPattern(uia.PatternId.ValuePattern).Value or "")
                                        if v:
                                            extra = f" value='{v[:40]}'"
                                    except Exception:
                                        pass
                                if "toggle" in acts:
                                    try:
                                        st = child.GetPattern(uia.PatternId.TogglePattern).ToggleState
                                        extra += " [on]" if st == 1 else " [off]"
                                    except Exception:
                                        pass
                                if not child.IsEnabled:
                                    extra += " (disabled)"
                                self.elements[eid] = {
                                    "ctrl": child, "role": ct.replace("Control", ""), "name": name,
                                    "x": (r.left + r.right) // 2, "y": (r.top + r.bottom) // 2,
                                    "actions": acts,
                                }
                                lines.append(f"@{self.snap_id}:{eid} {ct.replace('Control', '')} "
                                             f"'{name}'{extra} {{{','.join(acts) or 'click'}}}")
                    walk(child, depth + 1)
                except Exception:
                    continue

        walk(root, 0)
        title = _window_title(self.hwnd)[:80]
        return f"Window: {title} (hwnd {self.hwnd})\n" + ("\n".join(lines) or "(no accessible elements)")

    def resolve(self, ref: str) -> dict:
        ref = str(ref or "").strip().lstrip("@")
        if ":" not in ref:
            raise DesktopError("INVALID_REF", f"'{ref}' isn't a full ref like @{self.snap_id or 'abcd1234'}:e3")
        sid, eid = ref.split(":", 1)
        if sid != self.snap_id:
            raise DesktopError("STALE_REF", f"ref is from an older snapshot ({sid}); use refs from the latest list")
        el = self.elements.get(eid)
        if not el:
            raise DesktopError("INVALID_REF", f"{eid} isn't in the latest snapshot")
        if _mac is not None:
            try:
                _mac.refresh(el)
            except Exception:
                raise DesktopError("STALE_REF", f"{eid} changed or is gone since the snapshot; look again")
            return el
        try:  # still alive and still the same thing?
            r = el["ctrl"].BoundingRectangle
            name = (el["ctrl"].Name or "").strip().replace("\n", " ")[:60]
            if (r.width() <= 1 and r.height() <= 1) or name != el["name"]:
                raise DesktopError("STALE_REF", f"{eid} changed since the snapshot; look again")
            el["x"], el["y"] = (r.left + r.right) // 2, (r.top + r.bottom) // 2
        except DesktopError:
            raise
        except Exception:
            raise DesktopError("STALE_REF", f"{eid} is gone from the window; look again")
        return el


def _patterns(ctrl) -> list[str]:
    acts = []
    P = uia.PatternId
    for pid, name in ((P.InvokePattern, "invoke"), (P.TogglePattern, "toggle"),
                      (P.SelectionItemPattern, "select"), (P.ExpandCollapsePattern, "expand"),
                      (P.ValuePattern, "value"), (P.ScrollItemPattern, "scroll_into_view")):
        try:
            if ctrl.GetPattern(pid):
                acts.append(name)
        except Exception:
            continue
    return acts


# ─────────────────────────────────────────────────── headless UIA actions

def headless(el: dict, action: str, text: str = "") -> bool:
    """Do `action` on the element through UI Automation only. True if it
    worked; False means the caller should fall back to real input."""
    if _mac is not None:
        return _mac.headless(el, action, text)
    if not UIA_AVAILABLE:
        return False
    ctrl, acts, P = el["ctrl"], el["actions"], uia.PatternId

    def pat(pid):
        try:
            return ctrl.GetPattern(pid)
        except Exception:
            return None

    try:
        if "scroll_into_view" in acts and action in ("click", "set_value", "toggle", "select"):
            try:
                pat(P.ScrollItemPattern).ScrollIntoView(waitTime=0)
            except Exception:
                pass
        if action == "click":
            if "invoke" in acts:
                pat(P.InvokePattern).Invoke(waitTime=0.05)
                return True
            if "toggle" in acts:
                pat(P.TogglePattern).Toggle(waitTime=0.05)
                return True
            if "select" in acts:
                pat(P.SelectionItemPattern).Select(waitTime=0.05)
                return True
            if "expand" in acts:
                ec = pat(P.ExpandCollapsePattern)
                (ec.Collapse if ec.ExpandCollapseState == 1 else ec.Expand)(waitTime=0.05)
                return True
            lg = pat(P.LegacyIAccessiblePattern)
            if lg and (lg.DefaultAction or ""):
                lg.DoDefaultAction(waitTime=0.05)
                return True
            return False
        if action in ("toggle", "check", "uncheck"):
            tp = pat(P.TogglePattern)
            if not tp:
                return action == "toggle" and headless(el, "click")
            want = {"check": 1, "uncheck": 0}.get(action)
            if want is None or tp.ToggleState != want:
                tp.Toggle(waitTime=0.05)
            return True
        if action == "select":
            sp = pat(P.SelectionItemPattern)
            if sp:
                sp.Select(waitTime=0.05)
                return True
            return headless(el, "click")
        if action in ("expand", "collapse"):
            ec = pat(P.ExpandCollapsePattern)
            if not ec:
                return False
            (ec.Expand if action == "expand" else ec.Collapse)(waitTime=0.05)
            return True
        if action == "set_value":
            vp = pat(P.ValuePattern)
            if vp and not vp.IsReadOnly:
                vp.SetValue(text, waitTime=0.05)
                return True
            return False
        if action == "append_value":
            vp = pat(P.ValuePattern)
            if vp and not vp.IsReadOnly:
                vp.SetValue((vp.Value or "") + text, waitTime=0.05)
                return True
            return False
        if action == "scroll_into_view":
            sp = pat(P.ScrollItemPattern)
            if sp:
                sp.ScrollIntoView(waitTime=0)
                return True
            return False
    except Exception as e:
        log.debug(f"headless {action} failed on {el.get('name')}: {e}")
    return False


# ──────────────────────────────────────────────────────────────────── hub

class DesktopHub:
    """Shared state: sessions, window claims and the input lock."""

    def __init__(self):
        self.sessions: dict[str, DesktopSession] = {}
        self.claims: dict[int, str] = {}
        self.input = InputLock()
        self.launching = InputLock()   # one launch at a time, so new windows map to the right agent
        self._lock = threading.Lock()
        self._color_i = 0

    def session(self, key: str, label: str = "", color: str = "") -> DesktopSession:
        with self._lock:
            s = self.sessions.get(key)
            if s is None:
                if not color:
                    used = {x.color for x in self.sessions.values()}
                    free = [c for c in PALETTE if c not in used]
                    color = free[0] if free else PALETTE[self._color_i % len(PALETTE)]
                    self._color_i += 1
                s = DesktopSession(self, key, label or _default_label(key), color)
                self.sessions[key] = s
            elif label:
                s.label = label
            return s

    def end(self, key: str):
        with self._lock:
            s = self.sessions.pop(key, None)
            for h in [h for h, k in self.claims.items() if k == key]:
                del self.claims[h]
        if s:
            s.close()

    def claim(self, hwnd: int, key: str) -> str:
        with self._lock:
            for h in [h for h in self.claims if not is_window(h)]:
                del self.claims[h]
            owner = self.claims.get(hwnd)
            if owner and owner != key and owner in self.sessions:
                return owner
            self.claims[hwnd] = key
            return key

    def release_window(self, hwnd: int, key: str):
        with self._lock:
            if self.claims.get(hwnd) == key:
                del self.claims[hwnd]

    def label_of(self, key: str) -> str:
        s = self.sessions.get(key)
        return s.label if s else _default_label(key)

    def windows(self) -> list[dict]:
        wins = list_top_windows()
        for w in wins:
            owner = self.claims.get(w["hwnd"])
            w["claimed_by"] = self.label_of(owner) if owner else ""
        return wins

    def status(self) -> list[dict]:
        return [{"key": s.key, "label": s.label, "color": s.color, "busy": s.busy,
                 "window": _window_title(s.hwnd) if s.hwnd and is_window(s.hwnd) else ""}
                for s in list(self.sessions.values())]


def _default_label(key: str) -> str:
    if not key or key == "owner":
        return "CantoWork"
    if key.startswith("agent:"):
        return "Agent"
    if key.startswith("collab:"):
        return "Teammate"
    if key.startswith("design:"):
        return "Canto Design"
    if key.startswith("cantocode:"):
        return "CantoCode"
    return key[:24]


hub = DesktopHub()


# ── who is acting ─────────────────────────────────────────────────────────
# Agent runners set this around their tool calls so control_computer knows
# which agent (name + colour) is driving. Without it the engine session key
# (owner / agent:<id> / design:<id> …) is used.

_actor: contextvars.ContextVar[tuple] = contextvars.ContextVar("cw_desktop_actor", default=())


@contextmanager
def actor(key: str, label: str = "", color: str = ""):
    token = _actor.set((key, label, color))
    try:
        yield
    finally:
        _actor.reset(token)


def current_actor() -> tuple[str, str, str]:
    a = _actor.get()
    if a:
        return a
    try:
        from core.engine import runtime
        return runtime.session_key(), "", ""
    except Exception:
        return "owner", "", ""
