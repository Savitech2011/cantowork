"""Speaker names for Listen mode, read from the meeting app's own live captions.

Zoom, Teams and Google Meet can all show live captions with the speaker's
name. Windows' accessibility interface (UI Automation) can read that text from
your screen — locally, nothing leaves the PC. Canto finds the caption area in
the meeting window once, then reads it about every 1.5 s, and gives each
transcript line the name of whoever the captions say was talking then.

Only works while captions are switched on in the meeting app. When there are
no captions, lines simply stay "Others".
"""

from __future__ import annotations

import re
import sys
import threading
import time

from utils.logger import get_logger

log = get_logger("meetings")

_CAPTION_WORDS = ("caption", "subtitle", "transcript")
_NAME = re.compile(r"^[A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3}$")
_NAME_COLON = re.compile(r"^([A-Z][\w.'’-]*(?: [A-Z][\w.'’-]*){0,3})\s*[:：]\s+(.+)$", re.S)
_SKIP = {"captions", "live captions", "live transcript", "transcript", "turn off captions", "turn on captions",
         "close", "settings", "more options", "you", "subtitles"}
_NOT_NAMES = {"okay", "ok", "yes", "yeah", "no", "thanks", "thank", "right", "sure", "great", "cool", "hello", "hi",
              "bye", "so", "and", "but", "well", "agreed", "exactly", "perfect", "sorry", "hmm", "um", "uh", "alright"}


class CaptionLog:
    """Timed caption lines + 'who spoke most in this window'."""

    def __init__(self, t_start: float):
        self.t_start = t_start
        self.lines: list[dict] = []          # {t0, t1, who, text}

    def add(self, who: str, text: str):
        t = time.time() - self.t_start
        if self.lines and self.lines[-1]["who"] == who and (
                text.startswith(self.lines[-1]["text"][:25]) or self.lines[-1]["text"].startswith(text[:25])):
            self.lines[-1].update(text=text, t1=t)        # the same caption growing
            return
        if any(l["who"] == who and l["text"] == text for l in self.lines[-6:]):
            return
        self.lines.append({"t0": t, "t1": t, "who": who, "text": text})
        self.lines = self.lines[-600:]

    def speaker_for(self, t0: float, t1: float) -> str:
        talk: dict[str, float] = {}
        for c in self.lines:
            a, b = max(t0, c["t0"] - 2.5), min(t1, c["t1"] + 2.5)
            if b > a:
                talk[c["who"]] = talk.get(c["who"], 0) + (b - a)
        if not talk:
            return ""
        best = max(talk, key=talk.get)
        return best if talk[best] >= 0.7 * sum(talk.values()) else ""


def parse(texts: list[str]) -> list[tuple[str, str]]:
    """Caption area text (in reading order) → [(speaker, words)]."""
    out: list[tuple[str, str]] = []
    pending_name = ""
    for raw in texts:
        t = " ".join((raw or "").split())
        if not t or t.lower() in _SKIP:
            continue
        m = _NAME_COLON.match(t)
        if m and len(m[2]) > 1:
            out.append((m[1].strip(), m[2].strip()))
            pending_name = ""
            continue
        if _NAME.match(t) and len(t) <= 40 and len(t.split()) <= 4 and t.lower().strip(".!?") not in _NOT_NAMES:
            pending_name = t
            continue
        if pending_name:
            out.append((pending_name, t))
    return out


class CaptionReader:
    """Background thread: find the caption area in the meeting window and read it."""

    def __init__(self, app: str, log_: CaptionLog):
        self.app = app
        self.log = log_
        self.stop_ev = threading.Event()
        self.thread: threading.Thread | None = None
        self.found = False
        self.last_error = ""

    def start(self):
        if sys.platform != "win32":
            return
        self.thread = threading.Thread(target=self._run, name="meeting-captions", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_ev.set()

    # ── UI Automation ────────────────────────────────────────────────
    def _windows(self, auto) -> list:
        from .detect import APPS
        hints = next((h for a, _e, h in APPS if a == self.app), ())
        wins = []
        for w in auto.GetRootControl().GetChildren():
            name = (w.Name or "").lower()
            if hints and any(h in name for h in hints):
                wins.append(w)
            elif self.app == "Zoom" and ("zoom" in name and ("meeting" in name or "transcript" in name or "caption" in name)):
                wins.append(w)
        return wins

    def _find_area(self, auto, win, deadline: float):
        for c, _depth in auto.WalkControl(win, maxDepth=40):
            if time.time() > deadline:
                return None
            label = f"{c.Name or ''} {c.AutomationId or ''}".lower()
            if any(w in label for w in _CAPTION_WORDS) and c.ControlTypeName in (
                    "GroupControl", "PaneControl", "ListControl", "DocumentControl", "CustomControl", "WindowControl",
                    "TextControl", "DataGridControl"):
                return c
        return None

    def _texts(self, auto, area, deadline: float) -> list[str]:
        out = []
        for c, _d in auto.WalkControl(area, maxDepth=12):
            if time.time() > deadline:
                break
            if c.ControlTypeName in ("TextControl", "ListItemControl", "DataItemControl") and c.Name:
                out.append(c.Name)
        return out

    def _run(self):
        try:
            import uiautomation as auto
        except ImportError:
            self.last_error = "UI Automation isn't available"
            return
        with auto.UIAutomationInitializerInThread():
            area, last_search = None, 0.0
            while not self.stop_ev.is_set():
                try:
                    if area is None and time.time() - last_search > (3 if not self.found else 10):
                        last_search = time.time()
                        for win in self._windows(auto):
                            area = self._find_area(auto, win, time.time() + 4)
                            if area is not None:
                                if not self.found:
                                    log.info("[MEETINGS] reading %s captions for speaker names", self.app)
                                self.found = True
                                break
                    if area is not None:
                        texts = self._texts(auto, area, time.time() + 1.0)
                        if not texts and not area.Exists(0, 0):
                            area = None
                        for who, words in parse(texts)[-6:]:
                            self.log.add(who, words)
                except Exception as e:
                    self.last_error = str(e)[:200]
                    area = None
                self.stop_ev.wait(1.5)
