"""
CantoWork Desktop Overlay — visible agent presence while CantoWork controls the PC.

A fullscreen, always-on-top, *click-through* window that draws:
  - a pulsing blue glow frame around the screen edges while any agent has control
  - one ghost cursor per agent (its own colour + name label), gliding to each
    element the agent works on — several agents can be watched at once
  - an expanding ripple (in the agent's colour) at every point an agent clicks

Runs tkinter in its own daemon thread with a command queue, so it is safe to
call from asyncio code. Every public call is fire-and-forget and never raises.
"""

import queue
import sys
import threading

from utils.logger import get_logger

log = get_logger(__name__)

TRANSPARENT = "#010203"  # magic color keyed out of the window
GLOW = ["#0a64ff", "#1e7dff", "#3f97ff", "#66b2ff", "#8ec9ff"]


def _mix(c1: str, c2: str, t: float) -> str:
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{int(x + (y - x) * t):02x}" for x, y in zip(a, b))


class DesktopOverlay:
    def __init__(self):
        self._q: "queue.Queue[tuple]" = queue.Queue()
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        # Windows only: the overlay is a tkinter window on a worker thread, and
        # macOS aborts any app that opens a window off the main thread.
        self._failed = sys.platform != "win32"
        self._owners: set = set()
        self._olock = threading.Lock()

    # ------------------------------------------------------------- public API

    def show(self, owner: str = "default"):
        """Turn on the glow frame (stays on until every owner hid it)."""
        with self._olock:
            self._owners.add(owner)
        if self._glow("show"):
            return
        self._send(("show",))

    def hide(self, owner: str = "default"):
        """Drop one owner's hold on the glow frame and its ghost cursor."""
        with self._olock:
            self._owners.discard(owner)
            empty = not self._owners
        self._send(("cursor_off", owner))
        if empty:
            if self._glow("hide"):
                return
            self._send(("hide",))

    def ripple(self, x: int, y: int, color: str = "#2b9fff"):
        """Play a click ripple at absolute screen coordinates."""
        self._send(("ripple", int(x), int(y), color))

    def cursor(self, owner: str, x: int, y: int, color: str = "#2f7bff", label: str = ""):
        """Glide this agent's ghost cursor to (x, y)."""
        self._send(("cursor", owner, int(x), int(y), color, label))

    def cursor_off(self, owner: str):
        self._send(("cursor_off", owner))

    # -------------------------------------------------------------- internals

    def _glow(self, what: str) -> bool:
        """The soft glow + rounded blue line (utils/glow_frame.py); False = use the simple frame."""
        try:
            from utils.glow_frame import glow_frame
            if not glow_frame.available:
                return False
            threading.Thread(target=getattr(glow_frame, what), daemon=True).start()
            return True
        except Exception:
            return False

    def _send(self, cmd: tuple):
        if self._failed:
            return
        try:
            self._ensure_thread()
            self._q.put_nowait(cmd)
        except Exception:
            pass

    def _ensure_thread(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, daemon=True, name="canto-overlay")
        self._thread.start()
        self._started.wait(timeout=3)

    def _run(self):
        try:
            import tkinter as tk
            import ctypes

            root = tk.Tk()
            root.title("canto-overlay")
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.attributes("-transparentcolor", TRANSPARENT)
            root.attributes("-alpha", 0.0)  # start invisible
            sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            root.geometry(f"{sw}x{sh}+0+0")
            root.configure(bg=TRANSPARENT)

            canvas = tk.Canvas(root, width=sw, height=sh, bg=TRANSPARENT,
                               highlightthickness=0, bd=0)
            canvas.pack(fill="both", expand=True)

            # Glow frame: nested rectangles fading inward.
            frame_ids = []
            for i, color in enumerate(GLOW):
                w = max(10 - i * 2, 1)
                inset = sum(max(10 - j * 2, 1) for j in range(i))
                frame_ids.append(canvas.create_rectangle(
                    inset, inset, sw - inset, sh - inset, outline=color, width=w))

            # Make the window click-through (WS_EX_TRANSPARENT | WS_EX_LAYERED).
            root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
            GWL_EXSTYLE = -20
            WS_EX_LAYERED, WS_EX_TRANSPARENT_, WS_EX_TOOLWINDOW = 0x80000, 0x20, 0x80
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd, GWL_EXSTYLE,
                style | WS_EX_LAYERED | WS_EX_TRANSPARENT_ | WS_EX_TOOLWINDOW)

            state = {"visible": False, "t": 0.0, "dir": 1}
            cursors: dict = {}   # owner -> {"ids": [...], "x", "y", "anim": after-id}

            def frame_visible(on: bool):
                for fid in frame_ids:
                    canvas.itemconfigure(fid, state="normal" if on else "hidden")

            def update_alpha():
                any_on = state["visible"] or bool(cursors)
                root.attributes("-alpha", 0.92 if any_on else 0.0)

            def pulse():
                if state["visible"]:
                    t = state["t"] + state["dir"] * 0.04
                    if t <= 0 or t >= 1:
                        state["dir"] *= -1
                        t = max(0.0, min(1.0, t))
                    state["t"] = t
                    for fid, c in zip(frame_ids, GLOW):
                        canvas.itemconfigure(fid, outline=_mix(c, "#ffffff", t * 0.35))
                root.after(60, pulse)

            def play_ripple(x, y, color, step=0):
                r = 8 + step * 6
                oid = canvas.create_oval(x - r, y - r, x + r, y + r,
                                         outline=color, width=max(4 - step // 2, 1))
                canvas.after(45, lambda: canvas.delete(oid))
                if step < 6:
                    canvas.after(40, lambda: play_ripple(x, y, color, step + 1))

            def arrow(x, y):
                return [x, y, x, y + 22, x + 6, y + 17, x + 10, y + 26,
                        x + 14, y + 24, x + 10, y + 15, x + 17, y + 15]

            import tkinter.font as tkfont
            label_font = tkfont.Font(root=root, family="Segoe UI", size=9, weight="bold")

            def pill_points(x1, y1, x2, y2, r=10):
                # rounded pill drawn as a smoothed polygon (tk has no rounded rectangle)
                return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
                        x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]

            def make_cursor(owner, x, y, color, label):
                poly = canvas.create_polygon(arrow(x, y), fill=color, outline="#ffffff", width=2)
                text = label or "Agent"
                # measured with the real font, plus padding, so the name always fits inside
                tw = label_font.measure(text) + 20
                pill = canvas.create_polygon(pill_points(x + 16, y + 26, x + 16 + tw, y + 47),
                                             smooth=True, fill=color, outline="#ffffff", width=1)
                txt = canvas.create_text(x + 16 + tw / 2, y + 36.5, text=text, anchor="center",
                                         fill="#ffffff", font=label_font)
                cursors[owner] = {"ids": [poly, pill, txt], "x": x, "y": y, "anim": None, "tw": tw}

            def place(c, x, y):
                poly, pill, txt = c["ids"]
                canvas.coords(poly, *arrow(x, y))
                canvas.coords(pill, *pill_points(x + 16, y + 26, x + 16 + c["tw"], y + 47))
                canvas.coords(txt, x + 16 + c["tw"] / 2, y + 36.5)
                c["x"], c["y"] = x, y

            def glide(owner, x, y, color, label):
                c = cursors.get(owner)
                if c is None:
                    make_cursor(owner, x, y, color, label)
                    update_alpha()
                    return
                if c["anim"]:
                    canvas.after_cancel(c["anim"])
                sx, sy, steps = c["x"], c["y"], 9

                def step(i=1):
                    t = i / steps
                    t = 1 - (1 - t) ** 3   # ease-out
                    place(c, int(sx + (x - sx) * t), int(sy + (y - sy) * t))
                    c["anim"] = canvas.after(16, lambda: step(i + 1)) if i < steps else None

                step()

            def drop_cursor(owner):
                c = cursors.pop(owner, None)
                if c:
                    if c["anim"]:
                        canvas.after_cancel(c["anim"])
                    for i in c["ids"]:
                        canvas.delete(i)
                update_alpha()

            def poll():
                try:
                    while True:
                        cmd = self._q.get_nowait()
                        kind = cmd[0]
                        if kind == "show":
                            state["visible"] = True
                            frame_visible(True)
                            root.deiconify()
                            update_alpha()
                        elif kind == "hide":
                            state["visible"] = False
                            frame_visible(False)
                            update_alpha()
                        elif kind == "ripple":
                            play_ripple(cmd[1], cmd[2], cmd[3])
                        elif kind == "cursor":
                            glide(*cmd[1:])
                        elif kind == "cursor_off":
                            drop_cursor(cmd[1])
                        canvas.tag_raise("all")
                except queue.Empty:
                    pass
                root.after(30, poll)

            frame_visible(False)
            self._started.set()
            poll()
            pulse()
            root.mainloop()
        except Exception as e:
            log.warning(f"Desktop overlay unavailable: {e}")
            self._failed = True
            self._started.set()


# module-level singleton
desktop_overlay = DesktopOverlay()
