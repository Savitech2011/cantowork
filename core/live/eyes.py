"""
Fast local eyes: a background thread grabs a small, grey copy of the screen
~20 times a second while anyone needs it (ref-counted), so the engine can ask:

  changed_since(t)        did anything on screen change after time t?
  await settled(...)      wait until the screen stops changing (an app finished
                          opening, a page loaded, a menu dropped) — this replaces
                          every fixed sleep the old loop used
  await changed(...)      wait for the first change after an action (proof that
                          a click did something)

Only differences are kept (a few KB per frame); nothing is saved or sent.
"""

from __future__ import annotations

import asyncio
import threading
import time

from utils.logger import get_logger

log = get_logger(__name__)

FPS = 20
STEP = 6            # keep every 6th pixel each way for the difference test
NOISE = 6           # grey-level change that counts as "changed" for one sample
MIN_CHANGED = 0.0004  # share of samples that must change: a calculator digit counts, a blinking caret (≈3 samples) does not
# Our own animated windows (pet, orb, cards, ink, the full-screen ghost-cursor overlay) must
# never count as "the screen changed". While the eyes run they are excluded from screen
# grabs at the window level (WDA_EXCLUDEFROMCAPTURE) — they stay visible to the user.
OWN_TITLES = ("CantoWork Pet", "CantoWork Pet Character", "CantoWork Companion", "CantoWork Orb",
              "CantoWork Ink", "canto-overlay", "CantoWork Live")
_hidden: set = set()


def _hide_own(on: bool):
    import sys
    if sys.platform != "win32":
        return
    import ctypes
    u = ctypes.windll.user32
    if not on:
        for h in list(_hidden):
            try:
                u.SetWindowDisplayAffinity(h, 0)
            except Exception:
                pass
        _hidden.clear()
        return
    for t in OWN_TITLES:
        h = u.FindWindowW(None, t)
        if h:                       # re-applied each time: the pet's own screenshot code resets it to 0
            try:
                if u.SetWindowDisplayAffinity(h, 0x11):
                    _hidden.add(h)
            except Exception:
                pass


class Eyes:
    def __init__(self):
        self._users = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.last_change = time.monotonic()
        self.last_frame_at = 0.0
        self.change_level = 0.0          # share of samples that changed in the last frame
        self.ok = True
        self._listeners: list = []       # callables(level) — e.g. the live session's keyframe sender
        self.extra_masks: list = []      # (l, t, r, b) screen areas to ignore, e.g. around a ghost cursor

    # ── lifetime ───────────────────────────────────────────────────────
    def acquire(self):
        with self._lock:
            self._users += 1
            if self._thread is None or not self._thread.is_alive():
                self._stop.clear()
                self._thread = threading.Thread(target=self._run, daemon=True, name="live-eyes")
                self._thread.start()

    def release(self):
        with self._lock:
            self._users = max(0, self._users - 1)
            if self._users == 0:
                self._stop.set()

    def on_change(self, fn):
        self._listeners.append(fn)

    def off_change(self, fn):
        try:
            self._listeners.remove(fn)
        except ValueError:
            pass

    # ── the watcher ────────────────────────────────────────────────────
    def _run(self):
        try:
            import mss
            import numpy as np
        except Exception as e:
            log.info("[LIVE] eyes unavailable (%s) — falling back to short fixed waits", e)
            self.ok = False
            return
        prev = None
        busy = None
        period = 1.0 / FPS
        hid_at = 0.0
        with mss.mss() as sct:
            mon = sct.monitors[0]                      # the whole virtual desktop
            while not self._stop.is_set():
                t0 = time.monotonic()
                try:
                    if t0 - hid_at > 0.5:
                        _hide_own(True)                # windows that appeared since
                        hid_at = t0
                    shot = sct.grab(mon)
                    a = np.frombuffer(shot.raw, dtype=np.uint8).reshape(shot.height, shot.width, 4)
                    g = a[::STEP, ::STEP, 1].astype(np.int16)        # green channel ≈ brightness
                    for (l, t, r, b) in list(self.extra_masks):
                        x0, y0 = max(0, (l - mon["left"]) // STEP), max(0, (t - mon["top"]) // STEP)
                        x1, y1 = max(0, (r - mon["left"]) // STEP + 1), max(0, (b - mon["top"]) // STEP + 1)
                        g[y0:y1, x0:x1] = 0
                    if prev is not None and prev.shape == g.shape:
                        d = np.abs(g - prev) > NOISE
                        # A playing video / animation changes all the time: areas that kept changing
                        # over the last ~second don't count, so "has the page settled?" still works.
                        if busy is None or busy.shape != d.shape:
                            busy = np.zeros(d.shape, dtype=np.float32)
                        level = float((d & (busy < 0.5)).mean())
                        busy *= 0.92
                        busy += 0.08 * d
                        self.change_level = level
                        if level >= MIN_CHANGED:
                            self.last_change = time.monotonic()
                            for fn in list(self._listeners):
                                try:
                                    fn(level)
                                except Exception:
                                    pass
                    prev = g
                    self.last_frame_at = time.monotonic()
                    self.ok = True
                except Exception as e:                  # display change, locked screen …
                    log.debug("[LIVE] eyes grab failed: %s", e)
                    prev = None
                    time.sleep(0.25)
                dt = time.monotonic() - t0
                if dt < period:
                    time.sleep(period - dt)
        _hide_own(False)

    # ── questions ──────────────────────────────────────────────────────
    @property
    def running(self) -> bool:
        return self.ok and self._thread is not None and self._thread.is_alive() \
            and time.monotonic() - self.last_frame_at < 1.0

    def changed_since(self, t: float) -> bool:
        return self.last_change > t

    async def changed(self, since: float, timeout: float = 0.6) -> bool:
        """True as soon as the screen changes after `since`; False after `timeout`."""
        if not self.running:
            await asyncio.sleep(min(timeout, 0.3))
            return True                                   # can't tell — assume it did
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.last_change > since:
                return True
            await asyncio.sleep(0.02)
        return False

    async def settled(self, quiet: float = 0.15, timeout: float = 3.0, min_wait: float = 0.05) -> float:
        """Wait until nothing has changed for `quiet` seconds (or `timeout`).
        Returns how long it waited."""
        start = time.monotonic()
        await asyncio.sleep(min_wait)
        if not self.running:
            await asyncio.sleep(0.35)                     # no eyes: the old fixed wait
            return time.monotonic() - start
        while time.monotonic() - start < timeout:
            if time.monotonic() - self.last_change >= quiet:
                break
            await asyncio.sleep(0.02)
        return time.monotonic() - start


eyes = Eyes()
