"""
Hold-to-talk hotkeys for the pet (Windows).

A low-level keyboard + mouse hook on its own thread. It watches for
press-and-hold modifier combos (default: Ctrl+Win to ask, Ctrl+Win+Alt to
dictate) while any app has focus, and reports start / end / cancel.

Rules:
  * a combo matches only on its exact modifier set (Ctrl+Shift+Win is not Ctrl+Win)
  * when one combo is a subset of another (Ctrl+Win ⊂ Ctrl+Win+Alt) the smaller
    one waits a moment before starting, and switches to the bigger one if the
    extra key arrives just after it started
  * pressing any ordinary key while the combo is held means the user is using a
    Windows shortcut (Ctrl+Win+D, Ctrl+Win+→ …): the combo is cancelled
  * a harmless, unassigned key is sent once a combo starts, so letting go of
    Win doesn't open the Start menu and letting go of Alt doesn't open an app's
    menu bar
  * while a combo is held, left clicks are swallowed and reported instead
    (circle to ask); otherwise the mouse is only observed (guide step clicks)

Nothing is ever recorded: keys are only compared with the combos.
"""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
from ctypes import wintypes

from utils.logger import get_logger

log = get_logger(__name__)

WH_KEYBOARD_LL, WH_MOUSE_LL = 13, 14
WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0100, 0x0101, 0x0104, 0x0105
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN = 0x0200, 0x0201, 0x0202, 0x0204
LLKHF_INJECTED, LLMHF_INJECTED = 0x10, 0x01
DUMMY_VK = 0xE8          # unassigned: "a key was pressed" without doing anything

GROUPS = {0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl", 0x5B: "win", 0x5C: "win",
          0x12: "alt", 0xA4: "alt", 0xA5: "alt", 0x10: "shift", 0xA0: "shift", 0xA1: "shift"}
NAMES = {"ctrl": "ctrl", "control": "ctrl", "win": "win", "windows": "win", "super": "win", "meta": "win",
         "alt": "alt", "option": "alt", "shift": "shift"}

SUBSET_WAIT = 0.16       # s the smaller combo waits for a possible extra key
SWITCH_WINDOW = 0.7      # s after starting in which the bigger combo may still take over


def parse_combo(text: str) -> frozenset:
    """'Ctrl + Win + Alt' → frozenset({'ctrl','win','alt'}); only modifier keys are allowed."""
    parts = [p.strip().lower() for p in str(text or "").replace("-", "+").split("+") if p.strip()]
    out = set()
    for p in parts:
        if p not in NAMES:
            raise ValueError(f"'{p}' isn't a modifier key (use Ctrl, Win, Alt, Shift)")
        out.add(NAMES[p])
    if len(out) < 2:
        raise ValueError("a hotkey needs at least two keys, e.g. Ctrl + Win")
    return frozenset(out)


def combo_label(c: frozenset) -> str:
    order = ["ctrl", "win", "alt", "shift"]
    return " + ".join({"ctrl": "Ctrl", "win": "Win", "alt": "Alt", "shift": "Shift"}[k] for k in order if k in c)


class ComboState:
    """The pure decision logic (no Windows calls), so it can be unit tested.

    feed(kind, group) with kind in {'down','up','other'} returns a list of
    events: ('start', name) / ('end', name, secs) / ('cancel', name) /
    ('pending', name) — the caller arms a timer for 'pending' and calls
    fire_pending(name) when it expires.
    """

    def __init__(self, combos: dict[str, frozenset]):
        self.combos = dict(combos)
        self.held: set[str] = set()
        self.active: str | None = None
        self.started = 0.0
        self.pending: str | None = None
        self.spoiled = False       # an ordinary key was pressed: wait until everything is released
        self.latched = False       # a combo just ended: wait until everything is released

    def _match(self) -> str | None:
        for name, c in self.combos.items():
            if set(c) == self.held:
                return name
        return None

    def _is_subset(self, name: str) -> bool:
        c = self.combos[name]
        return any(c < other for n, other in self.combos.items() if n != name)

    def feed(self, kind: str, group: str | None = None, now: float | None = None) -> list:
        now = time.monotonic() if now is None else now
        ev: list = []
        if kind == "other":
            if self.held:
                if self.active:
                    ev.append(("cancel", self.active))
                    self.active = None
                self.pending = None
                self.spoiled = True
            return ev
        if kind == "down":
            if group in self.held:
                return ev                       # key repeat
            self.held.add(group)
            if self.spoiled or self.latched:
                return ev
            m = self._match()
            if self.active:
                if m and m != self.active and self.combos[self.active] < self.combos[m] \
                        and now - self.started <= SWITCH_WINDOW:
                    ev.append(("cancel", self.active))
                    self.active, self.started = m, now
                    ev.append(("start", m))
                elif not m:
                    # a key outside the combo joined in (e.g. Shift): not ours any more
                    ev.append(("cancel", self.active))
                    self.active = None
                    self.spoiled = True
                return ev
            self.pending = None
            if m:
                if self._is_subset(m):
                    self.pending = m
                    ev.append(("pending", m))
                else:
                    self.active, self.started = m, now
                    ev.append(("start", m))
            return ev
        if kind == "up":
            self.held.discard(group)
            if self.pending and set(self.combos[self.pending]) != self.held:
                self.pending = None
            if self.active and group in self.combos[self.active]:
                ev.append(("end", self.active, now - self.started))
                self.active = None
                self.latched = True
            if not self.held:
                self.spoiled = self.latched = False
            return ev
        return ev

    def fire_pending(self, name: str, now: float | None = None) -> list:
        now = time.monotonic() if now is None else now
        if self.pending != name or self.active or self.spoiled or self.latched:
            return []
        self.pending = None
        if set(self.combos.get(name, ())) != self.held:
            return []
        self.active, self.started = name, now
        return [("start", name)]


if sys.platform == "win32":
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _u32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _u32.SetWindowsHookExW.restype = wintypes.HHOOK
    _u32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _u32.CallNextHookEx.restype = LRESULT
    _u32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    _u32.GetMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
    _u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _u32.GetAsyncKeyState.restype = ctypes.c_short
    _k32.GetModuleHandleW.restype = wintypes.HMODULE
    _k32.GetCurrentThreadId.restype = wintypes.DWORD


def send_dummy_key():
    """Press and release an unassigned key (stops Start / menu-bar activation)."""
    if sys.platform != "win32":
        return
    arr = (INPUT * 2)()
    for i, flags in enumerate((0, 0x0002)):          # down, KEYEVENTF_KEYUP
        arr[i].type = 1
        arr[i].u.ki = KEYBDINPUT(DUMMY_VK, 0, flags, 0, 0)
    _u32.SendInput(2, ctypes.byref(arr), ctypes.sizeof(INPUT))


def modifiers_down() -> bool:
    if sys.platform != "win32":
        return False
    return any(_u32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x11, 0x12, 0x10, 0x5B, 0x5C))


def wait_modifiers_up(timeout: float = 2.0) -> bool:
    t0 = time.time()
    while modifiers_down():
        if time.time() - t0 > timeout:
            return False
        time.sleep(0.02)
    return True


class HoldHotkeys:
    """Owns the hook thread. Callbacks run on a separate dispatcher thread:

        on_combo(event, name, secs)   event: 'start' | 'end' | 'cancel'
        on_mouse(event, x, y)         event: 'down' | 'up' | 'move' | 'rdown'
                                      ('move' only while want_moves is True)
    """

    def __init__(self, on_combo, on_mouse=None):
        self.on_combo = on_combo
        self.on_mouse = on_mouse
        self.state = ComboState({})
        self.want_moves = False
        self._q: "queue.Queue" = queue.Queue()
        self._thread = None
        self._tid = 0
        self._kb_proc = self._ms_proc = None
        self._hooks = []
        self._lock = threading.Lock()
        self.running = False

    # ── public ─────────────────────────────────────────────────────────
    def set_combos(self, combos: dict[str, frozenset]):
        with self._lock:
            self.state = ComboState(combos)

    def start(self) -> bool:
        if sys.platform != "win32" or self.running:
            return self.running
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(ready,), daemon=True, name="pet-hotkeys")
        self._thread.start()
        threading.Thread(target=self._dispatch, daemon=True, name="pet-hotkeys-dispatch").start()
        ready.wait(3)
        return self.running

    def stop(self):
        if self._tid:
            _u32.PostThreadMessageW(self._tid, 0x0012, 0, 0)     # WM_QUIT

    # ── hook thread ────────────────────────────────────────────────────
    def _run(self, ready: threading.Event):
        self._tid = _k32.GetCurrentThreadId()
        self._kb_proc = HOOKPROC(self._kb)
        self._ms_proc = HOOKPROC(self._ms)
        hmod = _k32.GetModuleHandleW(None)
        kb = _u32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc, hmod, 0)
        ms = _u32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_proc, hmod, 0)
        self._hooks = [h for h in (kb, ms) if h]
        self.running = bool(kb)
        if not kb:
            log.warning("[PET] keyboard hook failed: %s", ctypes.get_last_error())
        ready.set()
        msg = wintypes.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            pass
        for h in self._hooks:
            _u32.UnhookWindowsHookEx(h)
        self.running = False

    def _kb(self, code, wp, lp):
        if code == 0:
            try:
                k = ctypes.cast(lp, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not (k.flags & LLKHF_INJECTED):
                    down = wp in (WM_KEYDOWN, WM_SYSKEYDOWN)
                    g = GROUPS.get(k.vkCode)
                    with self._lock:
                        if g:
                            evs = self.state.feed("down" if down else "up", g)
                        elif down:
                            evs = self.state.feed("other")
                        else:
                            evs = []
                    for e in evs:
                        self._q.put(("combo", e))
            except Exception:
                pass
        return _u32.CallNextHookEx(None, code, wp, lp)

    def _ms(self, code, wp, lp):
        if code == 0:
            try:
                m = ctypes.cast(lp, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not (m.flags & LLMHF_INJECTED):
                    x, y = m.pt.x, m.pt.y
                    held = self.state.active is not None
                    if wp == WM_LBUTTONDOWN:
                        self._q.put(("mouse", ("down", x, y, held)))
                        if held:
                            return 1                  # swallowed: it's a circle, not a click on the app
                    elif wp == WM_LBUTTONUP:
                        self._q.put(("mouse", ("up", x, y, held)))
                        if held:
                            return 1
                    elif wp == WM_RBUTTONDOWN:
                        self._q.put(("mouse", ("rdown", x, y, held)))
                    elif wp == WM_MOUSEMOVE and (self.want_moves or held):
                        self._q.put(("mouse", ("move", x, y, held)))
            except Exception:
                pass
        return _u32.CallNextHookEx(None, code, wp, lp)

    # ── dispatcher thread ──────────────────────────────────────────────
    def _arm(self, name: str):
        def fire():
            with self._lock:
                evs = self.state.fire_pending(name)
            for e in evs:
                self._q.put(("combo", e))
        t = threading.Timer(SUBSET_WAIT, fire)
        t.daemon = True
        t.start()

    def _dispatch(self):
        while True:
            kind, e = self._q.get()
            try:
                if kind == "combo":
                    if e[0] == "pending":
                        self._arm(e[1])
                        continue
                    if e[0] == "start":
                        send_dummy_key()
                    self.on_combo(e[0], e[1], e[2] if len(e) > 2 else 0.0)
                elif kind == "mouse" and self.on_mouse:
                    self.on_mouse(*e)
            except Exception as ex:
                log.warning("[PET] hotkey callback failed: %s", ex)
