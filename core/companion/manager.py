"""
The pet's screen companion: hold a key, talk, and see the answer on screen.

  Ctrl+Win (hold)        ask about what's on screen → spoken answer + bubble,
                         step-by-step pointing, a whiteboard, or an agent task
  Ctrl+Win + drag        circle something while asking about it
  Ctrl+Win+Alt (hold)    dictate into any app

Surfaces
  avatar   the 3D pet when it's out; otherwise a glowing voice orb (the same
           orb as the app's voice mode) in the pet's spot
  card     a small rounded window beside the avatar (companion.html): status,
           answers, guide steps, dictation results
  ink      see-through, click-through layer for arrows / boxes / circles

Everything runs here in the backend process; the card page draws the orb and
the ink and streams them into native per-pixel-alpha windows (pet_sprite.py).
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import queue
import sys
import threading
import time
from pathlib import Path

from utils.logger import get_logger
from utils.osutil import BACKEND_PORT
from utils.paths import get_data_dir

log = get_logger(__name__)

TITLE = "CantoWork Companion"
ORB_TITLE = "CantoWork Orb"
INK_TITLE = "CantoWork Ink"
ORB_CSS = 150                     # css px square the orb (with its glow) is drawn in
FOLLOW_UP_SECS = 120              # a question within 2 minutes continues the conversation
TAP_SECS = 0.35                   # a shorter hold is an accidental tap

DEFAULTS = {
    "enabled": True, "ask": True, "dictate": True, "guide": True, "whiteboard": True, "circle": True,
    "agents": True, "speak": True, "hotkey_ask": "Ctrl + Win", "hotkey_dictate": "Ctrl + Win + Alt",
}

if sys.platform == "win32":
    from ctypes import wintypes as _wt
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _u32.FindWindowW.restype = _wt.HWND
    _u32.FindWindowW.argtypes = [_wt.LPCWSTR, _wt.LPCWSTR]
    _u32.SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, _wt.UINT]
    _u32.GetWindowLongPtrW.argtypes = [_wt.HWND, ctypes.c_int]
    _u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u32.SetWindowLongPtrW.argtypes = [_wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u32.ShowWindow.argtypes = [_wt.HWND, ctypes.c_int]
    _u32.MonitorFromPoint.argtypes = [_wt.POINT, _wt.DWORD]
    _u32.MonitorFromPoint.restype = _wt.HANDLE
    _u32.GetMonitorInfoW.argtypes = [_wt.HANDLE, ctypes.c_void_p]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", _wt.DWORD), ("rcMonitor", _wt.RECT), ("rcWork", _wt.RECT), ("dwFlags", _wt.DWORD)]


def work_area_at(x: int, y: int) -> tuple:
    """The work area (no taskbar) of the monitor holding (x, y)."""
    if sys.platform != "win32":
        return (0, 0, 1920, 1080)
    mi = _MONITORINFO()
    mi.cbSize = ctypes.sizeof(_MONITORINFO)
    h = _u32.MonitorFromPoint(_wt.POINT(int(x), int(y)), 2)
    _u32.GetMonitorInfoW(h, ctypes.byref(mi))
    r = mi.rcWork
    return (r.left, r.top, r.right, r.bottom)


def _scale_at(x: int, y: int) -> float:
    try:
        shcore = ctypes.WinDLL("shcore")
        h = _u32.MonitorFromPoint(_wt.POINT(int(x), int(y)), 2)
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        shcore.GetDpiForMonitor(h, 0, ctypes.byref(dx), ctypes.byref(dy))
        return (dx.value or 96) / 96
    except Exception:
        return 1.0


class CompanionApi:
    """window.pywebview.api for companion.html."""

    def card(self, w, h):
        return companion.place_card(float(w or 0), float(h or 0))

    def open_app(self, chat_id=""):
        from core.pet import pet
        return pet.open_app(chat_id or companion.chat_id or "")

    def action(self, name, arg=None):
        companion.ui_action(str(name or ""), arg)
        return True

    def close_board(self):
        from core.companion import board
        threading.Thread(target=board.close_window, daemon=True).start()
        return True

    def minimize_board(self):
        from core.companion import board
        w = board._window
        if w is not None:
            threading.Thread(target=w.minimize, daemon=True).start()
        return True


class Companion:
    def __init__(self):
        self.agent_running = False        # a task handed to the CantoWork agent is still going
        self.live_on = False              # a live voice session is listening (core/live/session.py)
        self.dir = Path(get_data_dir()) / "pet"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "companion.json"
        self.settings = self._load()
        from core.companion.hotkeys import HoldHotkeys
        from core.companion.recorder import HoldRecorder
        self.hk = HoldHotkeys(self._on_combo, self._on_mouse)
        self.rec = HoldRecorder()
        self.api = CompanionApi()
        self.window = None
        self.orb = None
        self.ink = None
        self.started = False
        self.holding = None                       # 'ask' | 'dictate' while a hotkey is held
        self.busy = False                         # a question is being answered
        self.task: asyncio.Task | None = None
        self.ctx_future = None                    # screen captured the moment the key went down
        self.circle: list = []
        self.circle_down = False
        self.convo: list = []                     # recent (question, answer) for follow-ups
        self.convo_at = 0.0
        self.chat_id = ""
        self.avatar = {"mood": "idle", "level": 0.0, "look": None, "point": 0, "active": False}
        self.speaking_level = 0.0
        self.orb_home = None                      # (x, y) top-left of the orb window
        self.orb_pos = None
        self.ink_gen = 0
        self.ink_pos = (0, 0)
        self.guide = None
        self.anchor_override = None               # avatar rect while it stands beside a guide target
        self._ui_q: "queue.Queue" = queue.Queue()
        self._card_side = None
        threading.Thread(target=self._ui_loop, daemon=True, name="pet-companion-ui").start()

    # ── settings ───────────────────────────────────────────────────────
    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            d = {}
        return {**DEFAULTS, **{k: v for k, v in d.items() if k in DEFAULTS}}

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.settings, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def public(self) -> dict:
        from core.companion.dictate import library
        return {**self.settings, "running": self.hk.running, "supported": sys.platform == "win32",
                "snippets": library.snippets(), "history": library.data["history"][:50]}

    def update(self, changes: dict) -> dict:
        from core.companion.hotkeys import parse_combo, combo_label
        new = dict(self.settings)                             # nothing changes unless all of it is valid
        for k, v in (changes or {}).items():
            if k not in DEFAULTS:
                continue
            if k.startswith("hotkey_"):
                v = combo_label(parse_combo(v))               # raises ValueError with a readable message
            else:
                v = bool(v)
            new[k] = v
        if parse_combo(new["hotkey_ask"]) == parse_combo(new["hotkey_dictate"]):
            raise ValueError("Ask and dictation need different hotkeys.")
        self.settings = new
        self.save()
        self._apply_combos()
        return self.public()

    def _apply_combos(self):
        from core.companion.hotkeys import parse_combo
        combos = {}
        if self.settings["enabled"]:
            if self.settings["ask"]:
                combos["ask"] = parse_combo(self.settings["hotkey_ask"])
            if self.settings["dictate"]:
                combos["dictate"] = parse_combo(self.settings["hotkey_dictate"])
        self.hk.set_combos(combos)

    # ── startup ────────────────────────────────────────────────────────
    def start(self):
        """Called once the desktop app's window loop is running."""
        if self.started or sys.platform != "win32":
            return
        self.started = True
        self._apply_combos()
        ok = self.hk.start()
        log.info("[PET] hold-to-talk hotkeys %s", "on" if ok else "unavailable")
        try:
            from core.companion import screen
            screen.warm()
        except Exception:
            pass
        self._create_windows()

    def _create_windows(self):
        try:
            import webview
            from core.pet_sprite import LayeredSprite
        except Exception as e:
            log.warning("[PET] companion windows unavailable: %s", e)
            return
        self.orb = LayeredSprite(ORB_TITLE, on_event=self._orb_event)
        self.orb.start(-9000, -9000, 8, 8)
        self.orb.show(False)
        self.ink = LayeredSprite(INK_TITLE, click_through=True)
        self.ink.start(-9000, -9000, 8, 8)
        self.ink.show(False)
        self.window = webview.create_window(
            TITLE, url=f"http://127.0.0.1:{BACKEND_PORT}/hud/companion.html", js_api=self.api,
            width=300, height=80, x=-7000, y=-7000, min_size=(1, 1), resizable=False, frameless=True,
            easy_drag=False, on_top=True, shadow=False, background_color="#ffffff", focus=False)
        self._prev_fg = _u32.GetForegroundWindow()
        self.window.events.shown += self._setup_card
        self.window.events.loaded += lambda *_: self._give_back_focus()
        threading.Thread(target=self._card_watchdog, daemon=True, name="pet-card-watchdog").start()

    def _give_back_focus(self):
        """WebView2 can take keyboard focus when its page loads, even in a no-activate window.
        If the parked card ends up in front, hand focus back to the app the user was in."""
        def run():
            for _ in range(10):
                hwnd = self._card_hwnd()
                fg = _u32.GetForegroundWindow()
                if hwnd and fg == hwnd:
                    prev = getattr(self, "_prev_fg", 0)
                    if prev and prev != hwnd and _u32.IsWindow(prev):
                        _u32.SetForegroundWindow(prev)
                    else:   # at launch: the main CantoWork window, else the desktop
                        _u32.SetForegroundWindow(_u32.FindWindowW(None, "CantoWork") or _u32.GetShellWindow())
                    return
                if fg and fg != hwnd:
                    self._prev_fg = fg
                time.sleep(0.2)
        threading.Thread(target=run, daemon=True).start()

    def _setup_card(self, *_):
        def run():
            hwnd = 0
            for _ in range(60):
                hwnd = _u32.FindWindowW(None, TITLE)
                if hwnd:
                    break
                time.sleep(0.05)
            if not hwnd:
                return
            ex = _u32.GetWindowLongPtrW(hwnd, -20)
            _u32.ShowWindow(hwnd, 0)
            _u32.SetWindowLongPtrW(hwnd, -20, (ex | 0x80 | 0x08000000) & ~0x40000)   # TOOLWINDOW|NOACTIVATE, no APPWINDOW
            try:
                pref = ctypes.c_int(2)
                ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)   # rounded corners
            except Exception:
                pass
            self._park()
            _u32.ShowWindow(hwnd, 4)
            self._park()
            self._give_back_focus()
        threading.Thread(target=run, daemon=True).start()

    def _card_hwnd(self):
        return _u32.FindWindowW(None, TITLE) if sys.platform == "win32" else 0

    def _park(self):
        h = self._card_hwnd()
        if h:
            _u32.SetWindowPos(h, None, -8000, -8000, 0, 0, 0x0001 | 0x0004 | 0x0010)

    # ── ui plumbing ────────────────────────────────────────────────────
    def ui(self, op: str, **kw):
        self._ui_q.put({"op": op, **kw})

    def _card_ready(self, win, wait: float) -> bool:
        """The card page is loaded. If it never loaded (e.g. it opened while the core was still busy
        starting, and the load failed), reload it — before, every Ctrl+Win press was caught but had
        nowhere to show, so the shortcut looked dead until the app was restarted."""
        loaded = win.events.loaded
        if loaded.wait(wait):
            return True
        if time.time() - getattr(self, "_card_reload_at", 0) > 12:
            self._card_reload_at = time.time()
            log.info("[PET] card page didn't load — reloading it")
            try:
                win.load_url(f"http://127.0.0.1:{BACKEND_PORT}/hud/companion.html")
            except Exception as e:
                log.info("[PET] card reload failed: %s", e)
        return loaded.wait(12)

    def _card_watchdog(self):
        """Keep the card page alive in the background: reload it if it isn't loaded."""
        time.sleep(20)
        while True:
            win = self.window
            if win is not None:
                self._card_ready(win, 0.1)
            time.sleep(30)

    def _ui_loop(self):
        while True:
            msg = self._ui_q.get()
            win = self.window
            if win is None:
                continue
            if not self._card_ready(win, 3):
                if not msg.get("_retry") and msg.get("op") in ("listen", "think", "bubble", "agent", "orb", "say"):
                    self._ui_q.put({**msg, "_retry": 1})                         # try once more after the reload
                log.info("[PET] card page still not ready — %s skipped", msg.get("op"))
                time.sleep(1)
                continue
            try:
                win.evaluate_js(f"window.C && C.cmd({json.dumps(msg)})")
            except Exception as e:
                log.info("[PET] companion ui: %s", e)

    def pet_js(self, payload: dict):
        from core.pet import pet
        win = pet.window
        if win is None:
            return
        def run():
            try:
                win.evaluate_js(f"window.petCompanion && petCompanion({json.dumps(payload)})")
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def pet_out() -> bool:
        from core.pet import pet
        return bool(pet.window is not None and pet.sprite and pet.sprite.hwnd)

    def set_mood(self, mood: str, **extra):
        self.avatar.update(mood=mood, **extra)
        self.avatar["active"] = mood != "idle" or bool(self.guide)
        if self.pet_out():
            self.pet_js({"mood": mood, "active": self.avatar["active"], **extra})

    def avatar_state(self) -> dict:
        a = dict(self.avatar)
        if self.rec.active:
            a["level"] = round(self.rec.level, 3)
        elif a["mood"] == "talk":
            a["level"] = round(self.speaking_level, 3)
        else:
            a["level"] = 0.0
        g = self.guide
        if g is not None and g.target:
            a["target"] = list(g.target)
        return a

    # ── the avatar's place on screen ───────────────────────────────────
    def anchor_rect(self) -> tuple:
        """Screen rect of whatever stands for the pet right now."""
        if self.anchor_override:
            return self.anchor_override
        from core.pet import pet
        if self.pet_out():
            r = pet.sprite.rect()
            return (r.left, r.top, r.right, r.bottom)
        x, y = self.orb_pos or self._orb_home()
        s = _scale_at(x, y)
        n = int(ORB_CSS * s)
        return (x, y, x + n, y + n)

    def _orb_home(self) -> tuple:
        from core.pet import pet
        wa = work_area_at(0, 0)
        right = int(pet.state.get("px_right") or wa[2] - 16)
        bottom = int(pet.state.get("px_bottom") or wa[3])
        wa = work_area_at(right - 10, bottom - 10)
        s = _scale_at(right - 10, bottom - 10)
        n = int(ORB_CSS * s)
        x = min(max(right - n, wa[0]), wa[2] - n)
        y = min(max(bottom - n, wa[1]), wa[3] - n)
        return x, y

    def show_orb(self, on: bool):
        if not self.orb:
            return
        if on and not self.pet_out():
            if self.orb_pos is None:
                self.orb_pos = self._orb_home()
            x, y = self.orb_pos
            s = _scale_at(x, y)
            if not getattr(self, "_orb_shown", False):
                self._orb_on_at = time.time()
            self._orb_shown = True
            self._orb_scale = s
            self.ui("orb", on=True, size=int(ORB_CSS * s), scale=s)
            self.orb.show(True)
            self.orb.move(x, y)
        else:
            self._orb_shown = False
            self.ui("orb", on=False)
            self.orb.show(False)

    def move_avatar(self, x: int, y: int, secs: float = 0.6):
        """Glide the pet (or the orb) so its window's top-left lands at (x, y)."""
        from core.pet import pet
        if self.pet_out():
            pet.walk_to(x, y, secs)
            return
        if not self.orb:
            return
        x0, y0 = self.orb_pos or self._orb_home()
        steps = max(1, int(secs * 60))
        for i in range(1, steps + 1):
            t = i / steps
            e = 1 - (1 - t) ** 3
            self.orb_pos = (int(x0 + (x - x0) * e), int(y0 + (y - y0) * e))
            self.orb.move(*self.orb_pos)
            self._follow_card()
            time.sleep(secs / steps)

    def go_home(self):
        from core.pet import pet
        self.anchor_override = None
        if self.pet_out():
            pet.walk_home()
        elif self.orb_pos and self.orb_pos != self._orb_home():
            hx, hy = self._orb_home()
            self.move_avatar(hx, hy, 0.5)

    def _orb_close_hit(self, x: int, y: int) -> bool:
        """Is (x, y) — orb-window pixels — on the × the card draws at the orb's top-right on hover?
        Same geometry as drawOrb() in companion.html."""
        k = float(getattr(self, "_orb_scale", 1.0) or 1.0)
        c = ORB_CSS * k / 2
        bx, by = c + 40 * k * 0.8, c - 40 * k * 0.8
        return (x - bx) ** 2 + (y - by) ** 2 <= (14 * k) ** 2

    def _orb_event(self, ev, x, y):
        if ev == "enter":
            self.ui("orb_hover", on=True)
        elif ev == "leave":
            self.ui("orb_hover", on=False)
        elif ev == "click":
            self.ui_action("orb_close" if self._orb_close_hit(x, y) else "orb_click")
        elif ev == "menu":
            self.ui_action("stop")
        elif ev == "dragged" and self.orb:
            r = self.orb.rect()
            self.orb_pos = (r.left, r.top)

    # ── the card ───────────────────────────────────────────────────────
    def place_card(self, w: float, h: float):
        hwnd = self._card_hwnd()
        if not hwnd:
            return None
        if w <= 0 or h <= 0:
            self._park()
            self._card_size = None
            return {"parked": True}
        self._card_size = (w, h)
        return self._position_card(hwnd, w, h)

    def _position_card(self, hwnd, w, h):
        l, t, r, b = self.anchor_rect()
        s = _scale_at((l + r) // 2, (t + b) // 2)
        wa = work_area_at((l + r) // 2, (t + b) // 2)
        W, H = int(round(w * s)), int(round(h * s))
        try:   # the window's frame (even a frameless one keeps a thin border): size the inside, not the outside
            wr, cr = _wt.RECT(), _wt.RECT()
            _u32.GetWindowRect(hwnd, ctypes.byref(wr))
            _u32.GetClientRect(hwnd, ctypes.byref(cr))
            W += max(0, (wr.right - wr.left) - cr.right)
            H += max(0, (wr.bottom - wr.top) - cr.bottom)
        except Exception:
            pass
        inset = int(22 * s)
        prefer = self._card_side or "left"
        if prefer == "left":
            x = l + inset - W
            if x < wa[0]:
                x = r - inset
        else:
            x = r - inset
            if x + W > wa[2]:
                x = l + inset - W
        x = min(max(x, wa[0]), wa[2] - W)
        y = min(max(b - int(30 * s) - H, wa[1]), wa[3] - H)
        _u32.SetWindowPos(hwnd, _wt.HWND(-1), int(x), int(y), W, H, 0x0010 | 0x0040)   # TOPMOST, NOACTIVATE|SHOW
        from core.pet import pet
        if self.pet_out():
            pet.sprite.raise_top()
        elif self.orb:
            self.orb.raise_top()
        return {"x": x, "y": y}

    def _follow_card(self):
        size = getattr(self, "_card_size", None)
        hwnd = self._card_hwnd()
        if size and hwnd:
            self._position_card(hwnd, *size)

    # ── frames from the page (orb / ink) ───────────────────────────────
    def push_frame(self, layer: str, data: bytes, w: int, h: int, gen: int = 0) -> bool:
        sp = self.orb if layer == "orb" else self.ink if layer == "ink" else None
        if not sp or w <= 0 or h <= 0 or len(data) != w * h * 4:
            return False
        if layer == "ink" and gen != self.ink_gen:
            return False                                       # an old drawing still in flight
        import numpy as np
        a = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)
        out = np.empty_like(a)
        alpha = a[:, :, 3]
        for i, c in enumerate((2, 1, 0)):                      # canvas getImageData is straight RGBA → premultiplied BGRA
            out[:, :, i] = (a[:, :, c].astype(np.uint16) * alpha // 255).astype(np.uint8)
        out[:, :, 3] = alpha
        if layer == "orb":
            t_on = getattr(self, "_orb_on_at", 0)
            if t_on:
                self._orb_on_at = 0
                log.info("[PET] orb first frame after %d ms", (time.time() - t_on) * 1000)
            # keep a faint hit area over the orb so clicks land on it steadily
            cy, cx = h // 2, w // 2
            rr = int(min(w, h) * 0.22)
            np.maximum(out[cy - rr:cy + rr, cx - rr:cx + rr, 3], 1, out=out[cy - rr:cy + rr, cx - rr:cx + rr, 3])
            sp.push(out.tobytes(), w, h, self.orb_pos)
        else:
            sp.push(out.tobytes(), w, h, self.ink_pos)
        return True

    # ── ink: arrows / boxes / circles on screen ────────────────────────
    def draw_ink(self, items: list[dict], *, origin_from_avatar: bool = True, hold: float = 0) -> int:
        """items: {'kind': 'point'|'circle'|'box', 'rect': (l,t,r,b) screen px, 'label': str}.
        One click-through layer covering all of them (and the avatar for the arrow)."""
        if not self.ink or not items:
            return 0
        self.ink_gen += 1
        gen = self.ink_gen
        rects = [it["rect"] for it in items] + [it["to"] for it in items if it.get("to")]
        av = self.anchor_rect()
        cx, cy = (rects[0][0] + rects[0][2]) // 2, (rects[0][1] + rects[0][3]) // 2
        s = _scale_at(cx, cy)
        pad = int(70 * s)
        label_room = int(60 * s)
        xs = [r[0] for r in rects] + [r[2] for r in rects]
        ys = [r[1] for r in rects] + [r[3] for r in rects]
        start = None
        if origin_from_avatar and any(it.get("kind") in ("point", "drag") for it in items):
            # the arrow starts at the avatar's "hand": the edge facing the target
            al, at, ar, ab = av
            sx = ar - int((ar - al) * 0.25) if cx > (al + ar) / 2 else al + int((ar - al) * 0.25)
            sy = at + int((ab - at) * 0.45)
            start = (sx, sy)
            xs.append(sx)
            ys.append(sy)
        note = any(it.get("note") for it in items)
        l, t = min(xs) - pad, min(ys) - pad - label_room - (int(40 * s) if note else 0)
        r, b = max(xs) + pad + (int(260 * s) if note else 0), max(ys) + pad + label_room + (int(50 * s) if note else 0)
        wa = work_area_at(cx, cy)
        l, t = max(l, wa[0] - 0), max(t, wa[1] - 40)
        r, b = min(r, wa[2]), min(b, wa[3] + 60)
        self.ink_pos = (l, t)
        out = []
        for it in items:
            rl, rt, rr, rb = it["rect"]
            o = {"kind": it.get("kind", "point"), "rect": [rl - l, rt - t, rr - l, rb - t],
                 "label": str(it.get("label") or "")[:400 if it.get("kind") == "text" else 60],
                 "note": str(it.get("note") or "")[:60],
                 "color": str(it.get("color") or ""), "size": int(it.get("size") or 0) or None,
                 "action": it.get("action") or "click"}
            if it.get("to"):
                tl, tt, tr, tb = it["to"]
                o["to"] = [tl - l, tt - t, tr - l, tb - t]
                o["to_label"] = str(it.get("to_label") or "")[:40]
            out.append(o)
        self.ui("ink", gen=gen, w=int(r - l), h=int(b - t), scale=s, items=out,
                start=[start[0] - l, start[1] - t] if start else None)
        self.ink.show(True)
        return gen

    def clear_ink(self):
        self.ink_gen += 1
        self.ui("ink_clear")
        if self.ink:
            self.ink.show(False)

    # ── hotkeys ────────────────────────────────────────────────────────
    def _loop(self):
        from core import web_server
        loop = getattr(web_server, "_main_loop", None)
        return loop if loop and loop.is_running() else None

    def _spawn(self, coro):
        loop = self._loop()
        if loop is None:
            coro.close()
            return None
        return asyncio.run_coroutine_threadsafe(coro, loop)

    def _on_combo(self, event: str, name: str, secs: float):
        if not self.settings["enabled"]:
            return
        if event == "start":
            self.holding = name
            if name == "ask":
                self._start_ask()
            else:
                self._start_dictate()
        elif event == "cancel":
            if self.holding == name:
                self.holding = None
                self._live_mute(False)
                self.rec.cancel()
                self.circle = []
                self.hk.want_moves = False
                self.ui("hold_cancel")
                if not self.busy and not self.guide:
                    self._idle()
        elif event == "end":
            if self.holding != name:
                return
            self.holding = None
            wav = self.rec.stop()
            circle = list(self.circle)
            self.circle = []
            self.hk.want_moves = False
            if name == "dictate":
                self._spawn(self._finish_dictation(wav, secs))
            else:
                if secs < TAP_SECS and len(circle) < 4:
                    self._live_mute(False)
                    self.ui("hold_cancel")
                    if not self.busy and not self.guide:
                        self._idle()
                    return
                self._spawn(self._finish_ask(wav, circle))

    def _on_mouse(self, ev: str, x: int, y: int, held: bool):
        if held and self.holding == "ask" and self.settings["circle"]:
            if ev == "down":
                self.circle_down = True
                self.circle = [(x, y)]
                self.hk.want_moves = True
            elif ev == "move" and self.circle_down:
                if not self.circle or abs(self.circle[-1][0] - x) + abs(self.circle[-1][1] - y) > 6:
                    self.circle.append((x, y))
                    if len(self.circle) % 3 == 0:
                        self._draw_circle_trail()
            elif ev == "up":
                self.circle_down = False
                self._draw_circle_trail(done=True)
            return
        g = self.guide
        if g is not None and ev in ("down", "up") and not held:
            g.on_mouse(ev, x, y)

    def _draw_circle_trail(self, done: bool = False):
        pts = self.circle
        if len(pts) < 2 or not self.ink:
            return
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cx, cy = (min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2
        s = _scale_at(cx, cy)
        pad = int(24 * s)
        l, t = min(xs) - pad, min(ys) - pad
        if self.ink_pos != (l, t) or not getattr(self, "_trail_gen", 0) == self.ink_gen:
            self.ink_gen += 1
            self._trail_gen = self.ink_gen
        self.ink_pos = (l, t)
        self.ui("trail", gen=self.ink_gen, w=max(xs) - l + pad, h=max(ys) - t + pad, scale=s,
                pts=[[x - l, y - t] for x, y in pts], done=done)
        self.ink.show(True)

    # ── ask ────────────────────────────────────────────────────────────
    def _start_ask(self):
        from core.companion import screen
        if self.task and not self.task.done() and self._loop():
            self._loop().call_soon_threadsafe(self.task.cancel)   # a new question replaces the one being answered
        if self.guide:
            self.guide.stop(quiet=True)
        self.ui("hush")
        self.clear_ink()
        self._hold_until = 0
        self._live_mute(True)
        try:
            self.rec.start()
        except Exception as e:
            self.show_error(str(e))
            return
        self.ctx_future = screen._outer.submit(screen.capture)
        if self.settings.get("speak", True):
            from core import local_tts
            local_tts.warm()                 # no-op when it's already loaded (it loads with the app)
        self._card_side = None
        self.show_orb(True)
        self.set_mood("listen")
        self.ui("listen", mode="ask", follow=bool(self.convo and time.time() - self.convo_at < FOLLOW_UP_SECS))

    def _live_mute(self, on: bool):
        try:
            from core.live.session import session
            if session.ears is not None:
                session.ears.muted = on
        except Exception:
            pass

    async def _finish_ask(self, wav: bytes, circle: list, typed: str = ""):
        from core.companion import ask
        from core.companion.recorder import transcribe
        self._live_mute(False)
        self.busy = True
        self.set_mood("think")
        self.ui("think", text="")
        try:
            question = typed or (await transcribe(wav) if wav else "")
            if not question and len(circle) < 4:
                self.ui("status", text=f"I didn't catch that. Hold {self.settings['hotkey_ask']} and try again.", end=2.5)
                self.set_mood("idle")
                self._idle(later=2.6)
                return
            if not question:
                question = "What is this? Explain what I circled."
            if not typed and not circle and self._live_directed(question):
                return                       # the live session took it (it steers the running task)
            self.ui("think", text=question)
            ctx = await asyncio.wrap_future(self.ctx_future) if self.ctx_future else None
            if ctx is None:
                from core.companion import screen
                ctx = await screen.capture_async()
            if time.time() - self.convo_at > FOLLOW_UP_SECS:
                self.convo = []
            self.task = asyncio.current_task()
            await ask.handle(self, question, ctx, circle)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.warning("[PET] ask failed: %s", e, exc_info=True)
            self.show_error(f"Something went wrong: {str(e)[:180]}")
        finally:
            self.busy = False

    def _live_directed(self, question: str) -> bool:
        """While a live voice session is on, held-key speech goes to it (always counted as meant for
        Canto): it can steer the running task. Without a live model, a running task is steered here."""
        try:
            from core.live import engine
            from core.live.session import session
            if session.state == "live":
                session.directed(question)
                self.ui("live", on=True, text=question, who="you")
                return True
            if engine.latest_task() is not None and session.on:
                engine.steer(question)
                self.ui("live", on=True, text=question, who="you")
                return True
        except Exception as e:
            log.debug("[PET] live hand-off failed: %s", e)
        return False

    async def voice_ready(self):
        """The local voice loads with the app (~15-20 s). If it isn't awake yet,
        say so on the card and wait, so the answer is spoken straight away."""
        from core import local_tts
        if not local_tts.installed() or local_tts.ready():
            return
        self.ui("waking")
        await local_tts.wait_ready(45)

    def remember(self, question: str, answer: str):
        self.convo.append((question, answer))
        self.convo = self.convo[-4:]
        self.convo_at = time.time()

    def show_error(self, text: str):
        self.set_mood("idle")
        self.ui("bubble", text=text, error=True)

    def _idle(self, later: float = 0):
        # only the newest request counts: an older, shorter timer must not close a card
        # that something newer (an answer being read out, a finished task) asked to keep
        self._idle_gen = getattr(self, "_idle_gen", 0) + 1
        gen = self._idle_gen

        def go():
            if later:
                time.sleep(later)
            if gen != self._idle_gen:
                return
            if self.holding or self.busy or self.guide or self.agent_running or self.live_on \
                    or self.avatar.get("mood") == "talk":
                return
            self.set_mood("idle", point=0)
            self.clear_ink()
            self.show_orb(False)
            self.ui("idle")
            self.go_home()
        threading.Thread(target=go, daemon=True).start()

    def ui_action(self, name: str, arg=None):
        """Buttons in the card / clicks on the orb."""
        if name in ("stop", "close"):
            try:                                 # stop the computer work too, and on close stop listening
                from core.live import engine
                from core.live.session import session
                engine.stop_task(reason="You pressed stop.")
                if name == "close":
                    session.stop("closed")
            except Exception:
                pass
            self.agent_running = False
            if self.task and not self.task.done() and self._loop():
                self._loop().call_soon_threadsafe(self.task.cancel)
            if self.guide:
                self.guide.stop()
            self.ui("hush")
            self.busy = False
            self._idle()
        elif name == "orb_close":      # the × on the orb: stop everything, stop listening, hide the orb
            self.ui_action("close")
            self.live_on = False
            self.holding = False
            self.ui("idle_force")
            self.set_mood("idle", point=0)
            self.clear_ink()
            self.show_orb(False)
        elif name == "orb_click":
            if self.avatar.get("mood") == "talk":
                self.ui("hush")
            elif not self.busy and not self.guide:
                self.ui("hint", ask=self.settings["hotkey_ask"], dictate=self.settings["hotkey_dictate"])
        elif name == "skip" and self.guide:
            self.guide.skip()
        elif name == "back" and self.guide:
            self.guide.back()
        elif name == "said":           # the card finished speaking
            self.speaking_level = 0.0
            if self.avatar.get("mood") == "talk":
                if self.guide:
                    self.set_mood("point", point=self.avatar.get("point", 0))
                else:
                    self.set_mood("idle", point=0)
            if not self.busy and not self.guide and not self.holding:
                self._idle(later=max(8.0, getattr(self, "_hold_until", 0) - time.time()))
        elif name == "speaking":
            self.set_mood("talk", point=self.avatar.get("point", 0) if self.guide else 0)
        elif name == "level":
            try:
                self.speaking_level = float(arg or 0)
            except (TypeError, ValueError):
                pass
        elif name == "agent_done":   # the result stays up while it's read out; "said" then closes it
            self.busy = False
            self.agent_running = False
            self._hold_until = time.time() + 45      # a task's result is longer to read than a quick answer
            if not self.guide:
                self._idle(later=45)
        elif name == "whiteboard_closed":
            pass

    # ── dictation ──────────────────────────────────────────────────────
    def _start_dictate(self):
        from core.companion import screen
        try:
            self.rec.start()
        except Exception as e:
            self.show_error(str(e))
            return
        self._dict_app = screen.foreground()
        self._card_side = None
        self.show_orb(True)
        self.set_mood("listen")
        self.ui("listen", mode="dictate")

    async def _finish_dictation(self, wav: bytes, secs: float, typed: str = ""):
        from core.companion import dictate, insert
        from core.companion.recorder import transcribe
        app = getattr(self, "_dict_app", {}) or {}
        try:
            if not wav and not typed:
                self.ui("dict", state="empty", text="I didn't hear anything.")
                return
            self.set_mood("think")
            self.ui("dict", state="working")
            raw = typed or await transcribe(wav)
            if not raw:
                self.ui("dict", state="empty", text="I didn't catch that.")
                return
            text = await dictate.clean(raw, app.get("process", ""), app.get("title", ""))
            how = await asyncio.to_thread(insert.insert_text, text)
            dictate.library.add_history(text, raw, app.get("process", "") or app.get("title", ""), how)
            words = len(text.split())
            self.ui("dict", state="done", text=f"Typed {words} word{'s' if words != 1 else ''}", preview=text[:160])
            if self.pet_out():
                self.pet_js({"react": "nod"})
        except Exception as e:
            log.warning("[PET] dictation failed: %s", e, exc_info=True)
            self.ui("dict", state="error", text=str(e)[:200])
        finally:
            self.set_mood("idle")
            if not self.busy and not self.guide:
                self._idle(later=2.2)

    # ── typed input (tests, and asking without a microphone) ───────────
    def run_typed(self, mode: str, text: str):
        """Run the ask or dictation flow with typed words in place of speech."""
        from core.companion import screen
        if mode == "click":                      # tests: a click the hook would skip as synthetic
            x, y = (int(v) for v in str(text).split(","))
            self._on_mouse("down", x, y, False)
            self._on_mouse("up", x, y, False)
            return None
        if mode == "stop":                       # tests: end whatever is running (guide, answer, card)
            self.ui_action("stop")
            return None
        if mode == "drag":                       # tests: "x1,y1,x2,y2"
            x1, y1, x2, y2 = (int(v) for v in str(text).split(","))
            self._on_mouse("down", x1, y1, False)
            self._on_mouse("up", x2, y2, False)
            return None
        text = (text or "").strip()
        if not text:
            raise ValueError("Nothing to run")
        if mode == "dictate":
            self._dict_app = screen.foreground()
            self._card_side = None
            self.show_orb(True)
            return self._spawn(self._finish_dictation(b"", 0, typed=text))
        if self.guide:
            self.guide.stop(quiet=True)
        self.ui("hush")
        self.clear_ink()
        self.ctx_future = screen._outer.submit(screen.capture)
        self._card_side = None
        self.show_orb(True)
        return self._spawn(self._finish_ask(b"", [], typed=text))


companion = Companion()
