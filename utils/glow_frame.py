"""
The blue glow around the screen while an agent controls the computer (Windows).

A full-screen, click-through, per-pixel-alpha window (core/pet_sprite.LayeredSprite):
  - a soft blue glow that fades inward from the screen edges (the look the old browser
    control drew inside web pages), and
  - a solid glowing blue line with rounded corners on top of it.
The picture is built once with numpy; the gentle pulse only changes the window's overall
alpha (UpdateLayeredWindow with no new bitmap), so it costs next to nothing.
The window is excluded from screen capture, so the agent's own screenshots never see it.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
import time

from utils.logger import get_logger

log = get_logger(__name__)

LINE_RGB = (43, 140, 255)       # the solid line
GLOW_RGB = (0, 130, 255)        # the inward glow
RADIUS = 22                     # corner curve (px)
INSET = 3                       # line distance from the screen edge (px)
LINE_W = 3.2                    # line thickness (px)
GLOW_DEPTH = 34                 # how far the glow reaches inward (px, e-folding)


def build_frame(w: int, h: int):
    """Premultiplied top-down BGRA bytes of the glow + rounded line for a w×h screen."""
    import numpy as np
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    def rounded_sd(radius):
        # signed distance to a rounded rectangle inset INSET px from the edges (negative inside)
        hx, hy = w / 2 - INSET, h / 2 - INSET
        qx = np.abs(xs - w / 2) - (hx - radius)
        qy = np.abs(ys - h / 2) - (hy - radius)
        outside = np.sqrt(np.maximum(qx, 0) ** 2 + np.maximum(qy, 0) ** 2)
        inside = np.minimum(np.maximum(qx, qy), 0)
        return outside + inside - radius

    sd = rounded_sd(RADIUS)                             # 0 on the line's centre
    # glow distance: a smooth minimum of the four edge distances, so the glow's inner edge
    # curves round the corners with no diagonal seams and no bunching
    k = 14.0
    dl, dr = xs - INSET, (w - 1 - INSET) - xs
    dt, db = ys - INSET, (h - 1 - INSET) - ys
    m = np.minimum(np.minimum(dl, dr), np.minimum(dt, db))
    soft = m - k * np.log(np.exp(-(dl - m) / k) + np.exp(-(dr - m) / k) + np.exp(-(dt - m) / k) + np.exp(-(db - m) / k))
    sd_glow = -np.maximum(soft, 0)
    # solid line, antialiased, with a little halo
    line = np.clip(LINE_W / 2 + 0.75 - np.abs(sd), 0, 1)
    halo = np.exp(-(np.abs(sd) / 5.0) ** 2) * 0.55
    # glow inside the line, fading inward; nothing outside the curve (the corners stay clear)
    glow = np.where(sd < 0, np.exp(sd_glow / GLOW_DEPTH) * 0.55 + np.exp(sd_glow / (GLOW_DEPTH * 1.8)) * 0.06, 0)
    glow = glow * np.clip(-sd / 2.0, 0, 1)              # starts right at the line
    a_line = np.maximum(line, halo)
    alpha = np.clip(a_line + glow * (1 - a_line), 0, 1)
    # colour: line colour where the line is, glow colour elsewhere (premultiplied below)
    t = np.where(alpha > 0, a_line / np.maximum(alpha, 1e-6), 0)
    r = LINE_RGB[0] * t + GLOW_RGB[0] * (1 - t)
    g = LINE_RGB[1] * t + GLOW_RGB[1] * (1 - t)
    b = LINE_RGB[2] * t + GLOW_RGB[2] * (1 - t)
    out = np.empty((h, w, 4), dtype=np.uint8)
    out[..., 0] = (b * alpha).astype(np.uint8)
    out[..., 1] = (g * alpha).astype(np.uint8)
    out[..., 2] = (r * alpha).astype(np.uint8)
    out[..., 3] = (alpha * 255).astype(np.uint8)
    return out.tobytes()


class GlowFrame:
    def __init__(self):
        self._sprite = None
        self._lock = threading.Lock()
        self._on = False
        self._failed = sys.platform != "win32"
        self._pulse: threading.Thread | None = None

    def _ensure(self) -> bool:
        if self._failed:
            return False
        if self._sprite is not None:
            return True
        try:
            from core.pet_sprite import LayeredSprite, user32, BLENDFUNCTION, WM_APP
            u = ctypes.windll.user32
            w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
            frame = build_frame(w, h)
            sprite = _PulsingSprite("CantoWork control glow", click_through=True)
            if not sprite.start(0, 0, w, h):
                raise RuntimeError("glow window did not start")
            try:
                user32.SetWindowDisplayAffinity(sprite.hwnd, 0x11)   # WDA_EXCLUDEFROMCAPTURE
            except Exception:
                pass
            sprite.push(frame, w, h, (0, 0))
            sprite.show(False)
            self._sprite = sprite
            return True
        except Exception as e:
            log.warning("Glow frame unavailable (%s) — using the simple frame", e)
            self._failed = True
            return False

    @property
    def available(self) -> bool:
        return self._ensure()

    def show(self):
        with self._lock:
            if not self._ensure() or self._on:
                return
            self._on = True
            self._sprite.set_alpha(0)
            self._sprite.show(True)
            self._sprite.raise_top()
            if not (self._pulse and self._pulse.is_alive()):
                self._pulse = threading.Thread(target=self._pulse_loop, daemon=True, name="glow-pulse")
                self._pulse.start()

    def hide(self):
        with self._lock:
            if not self._on:
                return
            self._on = False
        if self._sprite:
            for k in range(6, -1, -1):          # quick fade out
                self._sprite.set_alpha(int(220 * k / 6))
                time.sleep(0.02)
            self._sprite.show(False)

    def _pulse_loop(self):
        t0 = time.monotonic()
        while self._on and self._sprite:
            el = time.monotonic() - t0
            fade_in = min(1.0, el / 0.35)
            wave = 0.80 + 0.20 * (0.5 + 0.5 * math.sin(el * 2 * math.pi / 2.4))   # 2.4 s breathe
            self._sprite.set_alpha(int(255 * wave * fade_in))
            time.sleep(0.05)


def _pulsing_base():
    from core.pet_sprite import LayeredSprite
    return LayeredSprite


class _PulsingSprite(_pulsing_base() if sys.platform == "win32" else object):
    """LayeredSprite that can change only its overall alpha (no new bitmap)."""

    def set_alpha(self, a: int):
        self._alpha = max(0, min(255, int(a)))
        if self.hwnd:
            from core.pet_sprite import user32, WM_APP
            user32.PostMessageW(self.hwnd, WM_APP + 2, 0, 0)

    def _wndproc(self, hwnd, msg, wp, lp):
        from core.pet_sprite import user32, BLENDFUNCTION, WM_APP
        if msg == WM_APP + 2:
            blend = BLENDFUNCTION(0, 0, getattr(self, "_alpha", 255), 1)
            user32.UpdateLayeredWindow(hwnd, None, None, None, None, None, 0, ctypes.byref(blend), 2)
            return 0
        if msg == 0x0084:                                 # WM_NCHITTEST → HTTRANSPARENT: never takes clicks
            return -1
        return super()._wndproc(hwnd, msg, wp, lp)


glow_frame = GlowFrame()
