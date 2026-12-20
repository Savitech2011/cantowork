"""Notice when you're in a call — the bot-free way the big notetakers work.

"In a call" = a meeting app is using the microphone right now (Windows keeps a
per-app record of that) or a meeting window is open (Zoom's "Zoom Meeting",
a Teams meeting/call window, a Google Meet tab in the browser). Nothing is
recorded automatically unless you switch on "Start listening by itself":

    call starts   → desktop alert + banner "Zoom call — start listening?"
    call ends     → the recording started for it stops by itself
    calendar      → a meeting from your calendar names the recording

Windows only for now; on other systems detection simply finds nothing.
"""

from __future__ import annotations

import asyncio
import sys
import time

from utils.logger import get_logger

from .store import meetings

log = get_logger("meetings")

POLL = 4.0               # seconds between checks
END_GRACE = 25.0         # a call must be gone this long before it counts as ended

# (app name, exe names that hold the mic, window-title hints)
APPS = [
    ("Zoom", ("zoom.exe",), ("zoom meeting", "zoom webinar")),
    ("Microsoft Teams", ("ms-teams.exe", "teams.exe", "msteams"), ("| microsoft teams", "meeting with", "call with")),
    ("Google Meet", (), ("meet - ", "google meet")),
    ("Webex", ("webexmta.exe", "ciscocollabhost.exe", "atmgr.exe"), ("webex",)),
    ("Slack huddle", ("slack.exe",), ("huddle",)),
    ("Discord", ("discord.exe",), ()),
    ("WhatsApp call", ("whatsapp.exe", "whatsapp"), ("whatsapp call", "voice call", "video call")),
    ("Skype", ("skype.exe",), ()),
]
_BROWSERS = ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "comet.exe", "arc.exe", "vivaldi.exe")
_SELF = ("python.exe", "pythonw.exe", "cantowork.exe")


def _mic_users() -> list[str]:
    """Lower-case program names / package ids using the microphone right now."""
    if sys.platform != "win32":
        return []
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    out: list[str] = []

    def scan(path: str, depth: int):
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
        except OSError:
            return
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(k, i)
            except OSError:
                break
            i += 1
            try:
                sk = winreg.OpenKey(k, sub)
                stop = winreg.QueryValueEx(sk, "LastUsedTimeStop")[0]
                start = winreg.QueryValueEx(sk, "LastUsedTimeStart")[0]
                if start and stop == 0:
                    out.append(sub.replace("#", "\\").lower().rsplit("\\", 1)[-1])
            except OSError:
                if depth == 0:
                    scan(path + "\\" + sub, 1)

    scan(base, 0)
    return out


def _titles() -> list[str]:
    try:
        from .capture import _window_titles
        return _window_titles()
    except Exception:
        return []


def current_call() -> dict | None:
    """{app, title, how} for the call you're in, or None."""
    mic = [m for m in _mic_users() if not m.endswith(_SELF)]
    titles = _titles()
    for app, exes, hints in APPS:
        mic_hit = any(m.endswith(exes) or any(e.rstrip(".exe") in m for e in exes) for m in mic) if exes else False
        title = next((t for t in titles if any(h in t.lower() for h in hints)), "") if hints else ""
        if app == "Google Meet":
            # a Meet tab only counts while the browser holds the mic
            if title and any(m.endswith(_BROWSERS) for m in mic):
                return {"app": app, "title": title, "how": "browser tab + microphone"}
            continue
        if mic_hit:
            return {"app": app, "title": title, "how": "microphone"}
        if title and app in ("Zoom",):
            return {"app": app, "title": title, "how": "meeting window"}
    return None


class CallWatcher:
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.call: dict | None = None          # the call in progress
        self.last_seen = 0.0
        self.offered_for: float = 0.0          # call start we already asked about
        self.dismissed_for: float = 0.0

    def ensure(self):
        if sys.platform != "win32":
            return
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._loop())

    def info(self) -> dict | None:
        return dict(self.call) if self.call else None

    def dismiss(self):
        if self.call:
            self.dismissed_for = self.call["since"]
        meetings.emit({"type": "call", "call": None})

    async def _loop(self):
        from .live import live
        while True:
            await asyncio.sleep(POLL)
            s = meetings.settings()
            if not s.get("detect_calls", True):
                continue
            try:
                found = await asyncio.to_thread(current_call)
            except Exception as e:
                log.info("[MEETINGS] call check failed: %s", e)
                continue
            now = time.time()
            if found:
                self.last_seen = now
                if not self.call or self.call["app"] != found["app"]:
                    self.call = {**found, "since": now}
                    log.info("[MEETINGS] call detected: %s (%s)", found["app"], found["how"])
                    await self._on_start(live, s)
                elif found.get("title"):
                    self.call["title"] = found["title"]
            elif self.call and now - self.last_seen > END_GRACE:
                ended = self.call
                self.call = None
                meetings.emit({"type": "call", "call": None})
                await self._on_end(live, ended, s)

    async def _on_start(self, live, s: dict):
        call = self.call
        if live.mid:                              # already recording
            m = meetings.get(live.mid)
            if m and not m.get("call_app"):
                m["call_app"] = call["app"]
                if not m.get("app"):
                    m["app"] = call["app"]
                meetings.save(m)
                live.ensure_captions(call["app"])
            return
        title = calendar_title(call["app"])
        if s.get("auto_listen"):
            try:
                m = await live.start(title=title, template=s.get("default_template", "general"))
                m["call_app"] = call["app"]
                m["auto_started"] = True
                meetings.save(m)
                await _toast(f"Canto is listening to your {call['app']} call",
                             "Remember to let people know they're being transcribed. Stop any time in Canto Meetings.")
            except Exception as e:
                log.warning("[MEETINGS] auto-listen failed: %s", e)
            return
        if self.dismissed_for == call["since"] or self.offered_for == call["since"]:
            return
        self.offered_for = call["since"]
        meetings.emit({"type": "call", "call": {**call, "suggest_title": title}})
        await _toast(f"{call['app']} call — start listening?",
                     (f"“{title}”. " if title else "") + "Open Canto Meetings and press Start to get a transcript and notes.")

    async def _on_end(self, live, ended: dict, s: dict):
        if not live.mid or not s.get("auto_stop", True):
            return
        m = meetings.get(live.mid)
        if m and m.get("mode") == "listen" and m.get("call_app") == ended["app"]:
            log.info("[MEETINGS] %s call ended — stopping", ended["app"])
            await live.stop(f"Stopped automatically when the {ended['app']} call ended.")


def calendar_title(app: str) -> str:
    """Title of a calendar meeting on this app that's happening now ('' if none)."""
    try:
        from . import calendar as C
        now = time.time()
        for e in C._cache.get("events") or []:
            if e["start"] - 600 <= now <= e["end"] and (e["platform"] == app or not app):
                return e["title"]
    except Exception:
        pass
    return ""


async def _toast(title: str, body: str):
    try:
        from core import desktop_notify
        await asyncio.to_thread(desktop_notify.show, title, body, tag="meeting-call")
    except Exception:
        pass


watcher = CallWatcher()
