"""Canto Meetings — meetings on disk, settings, live events.

data/meetings/<id>.json          one meeting (segments, notes, chat)
data/meetings/audio/<id>/        audio chunks waiting to be transcribed (deleted after, unless kept)
data/meetings/settings.json      your name, devices, retention, redaction, consent seen
data/meetings/asks.json          questions asked across several meetings
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from utils.logger import get_logger

log = get_logger("meetings")

TEMPLATES = {
    "general":   ("General", "Any meeting"),
    "sales":     ("Sales call", "Needs, objections, budget, next steps"),
    "standup":   ("Stand-up", "Done, doing next, blockers — per person"),
    "interview": ("Interview", "Questions asked, answers, strengths, concerns"),
    "client":    ("Client check-in", "Updates, requests, risks, promises made"),
    "lecture":   ("Lecture / class", "Key ideas, definitions, examples, things to revise"),
}

DEFAULT_SETTINGS = {
    "your_name": "",
    "mic_device": None,
    "speaker_device": None,
    "record_mic": True,
    "record_speakers": True,
    "keep_audio": False,
    "retention_days": 0,           # 0 = keep forever
    "redact_contacts": False,      # phone numbers + emails → [phone] / [email]
    "consent_seen": False,
    "consent_reminder": True,
    "default_template": "general",
    "bot_name": "",                # empty = "Canto (notes for <your name>)"
    "auto_join": {},
    "detect_calls": True,          # notice Zoom/Teams/Meet/… calls and offer to listen
    "caption_names": True,         # read speaker names from the meeting app's on-screen captions
    "voice_separation": False,     # tell voices apart (optional download) when there are no captions
    "who_prompt_seen": False,      # "Who said what?" window: don't ask again
    "auto_listen": False,          # start listening by itself when a call starts
    "auto_stop": True,             # stop when the call it was started for ends
    "import_zoom": False,          # transcribe new Zoom local recordings automatically
    "zoom_folder": "",             # empty = Documents\Zoom
    "imported": [],                # recording folders already imported
    "import_zoom_since": 0,        # when import_zoom was switched on (older recordings are only imported on request)              # {events: [ids], titles: [lowercase titles], done: {id: when joined}}
}

_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d ().-]{7,}\d)(?!\w)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")


def _now() -> float:
    return time.time()


def new_id(prefix: str = "m") -> str:
    return f"{prefix}{secrets.token_hex(5)}"


def data_root() -> Path:
    from utils.paths import get_data_dir
    p = Path(get_data_dir()) / "meetings"
    (p / "audio").mkdir(parents=True, exist_ok=True)
    return p


def _luhn(digits: str) -> bool:
    s, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        s += d
        alt = not alt
    return s % 10 == 0


def redact(text: str, contacts: bool) -> str:
    """Card numbers are always masked; phones/emails only when the setting is on."""
    def card(m):
        digits = re.sub(r"\D", "", m.group(0))
        return "[card number]" if 13 <= len(digits) <= 19 and _luhn(digits) else m.group(0)
    text = _CARD.sub(card, text)
    if contacts:
        text = _EMAIL.sub("[email]", text)
        text = _PHONE.sub(lambda m: "[phone]" if len(re.sub(r"\D", "", m.group(0))) >= 8 else m.group(0), text)
    return text


class Meetings:
    def __init__(self):
        self.cache: dict[str, dict] = {}
        self.clients: set = set()
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._loaded = False
        self._settings: dict | None = None
        self.loop: asyncio.AbstractEventLoop | None = None

    # ── disk ──────────────────────────────────────────────────────────
    def load(self):
        if self._loaded:
            return
        self._loaded = True
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
        for f in data_root().glob("m*.json"):
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
                self.cache[m["id"]] = m
            except Exception as e:
                log.warning("[MEETINGS] couldn't load %s: %s", f.name, e)
        self.purge_old()

    def _write(self, m: dict):
        path = data_root() / f"{m['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def save(self, m: dict, now: bool = False):
        m["updated"] = _now()
        if now or self.loop is None:
            t = self._timers.pop(m["id"], None)
            if t:
                t.cancel()
            self._write(m)
            return
        if m["id"] in self._timers:
            return

        def go(mid=m["id"]):
            self._timers.pop(mid, None)
            mm = self.cache.get(mid)
            if mm:
                try:
                    self._write(mm)
                except Exception as e:
                    log.warning("[MEETINGS] save failed: %s", e)
        self._timers[m["id"]] = self.loop.call_later(1.5, go)

    def audio_dir(self, mid: str) -> Path:
        p = data_root() / "audio" / mid
        p.mkdir(parents=True, exist_ok=True)
        return p

    # ── settings ──────────────────────────────────────────────────────
    def settings(self) -> dict:
        if self._settings is None:
            s = dict(DEFAULT_SETTINGS)
            try:
                s.update(json.loads((data_root() / "settings.json").read_text(encoding="utf-8")))
            except Exception:
                pass
            self._settings = s
        return self._settings

    def update_settings(self, patch: dict) -> dict:
        s = self.settings()
        if patch.get("import_zoom") and not s.get("import_zoom"):
            patch = {**patch, "import_zoom_since": time.time()}
        for k, v in (patch or {}).items():
            if k in DEFAULT_SETTINGS:
                s[k] = v
        (data_root() / "settings.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
        if "retention_days" in patch:
            self.purge_old()
        return s

    def your_name(self) -> str:
        n = (self.settings().get("your_name") or "").strip()
        if n:
            return n
        try:
            from core import cloud_account
            acc = cloud_account.load() or {}
            return (acc.get("name") or acc.get("username") or "").split(" ")[0]
        except Exception:
            return ""

    # ── events ────────────────────────────────────────────────────────
    async def _send(self, payload: dict):
        text = json.dumps(payload, ensure_ascii=False)
        for c in list(self.clients):
            try:
                await c.send_text(text)
            except Exception:
                self.clients.discard(c)

    def emit(self, payload: dict):
        try:
            asyncio.get_running_loop().create_task(self._send(payload))
        except RuntimeError:
            if self.loop is not None:
                self.loop.call_soon_threadsafe(lambda: self.loop.create_task(self._send(payload)))

    def emit_meeting(self, m: dict):
        self.emit({"type": "meeting", "meeting": self.summary(m)})

    # ── meetings ──────────────────────────────────────────────────────
    def create(self, *, title: str = "", template: str = "", app: str = "", mode: str = "listen") -> dict:
        self.load()
        t = time.localtime()
        when = time.strftime("%b %d, %I:%M %p", t).replace(" 0", " ")
        m = {
            "id": new_id(), "title": title.strip() or (f"{app} call · {when}" if app else f"Meeting · {when}"),
            "auto_title": not title.strip(), "created": _now(), "started": _now(), "ended": None,
            "status": "live", "mode": mode, "app": app,
            "template": template if template in TEMPLATES else self.settings().get("default_template", "general"),
            "duration": 0.0, "tracks": [], "segments": [], "pending": 0,
            "notes": {"rolling": "", "summary": "", "decisions": [], "actions": [], "questions": [],
                      "topics": [], "people": []},
            "notes_status": "idle", "notes_error": "", "user_notes": "", "chat": [], "tags": [],
            "warnings": [], "your_name": self.your_name(),
        }
        self.cache[m["id"]] = m
        self.save(m, now=True)
        self.emit_meeting(m)
        return m

    def get(self, mid: str) -> dict | None:
        self.load()
        return self.cache.get(mid)

    def all(self) -> list[dict]:
        self.load()
        return sorted(self.cache.values(), key=lambda m: m.get("started") or m.get("created") or 0, reverse=True)

    def summary(self, m: dict) -> dict:
        n = m.get("notes") or {}
        segs = m.get("segments") or []
        return {k: m.get(k) for k in ("id", "title", "created", "started", "ended", "status", "mode", "app",
                                      "template", "duration", "pending", "notes_status", "tags", "tracks", "progress",
                                      "source_name")} | {
            "words": sum(len((s.get("text") or "").split()) for s in segs),
            "segments": len(segs),
            "gist": (n.get("summary") or "").split("\n")[0][:220],
            "people": n.get("people") or [],
            "actions": len(n.get("actions") or []),
        }

    def update(self, mid: str, patch: dict) -> dict | None:
        m = self.get(mid)
        if not m:
            return None
        for k in ("title", "template", "user_notes", "tags"):
            if k in patch:
                m[k] = patch[k]
                if k == "title":
                    m["auto_title"] = False
        self.save(m)
        self.emit_meeting(m)
        return m

    def delete(self, mid: str) -> bool:
        m = self.cache.pop(mid, None)
        t = self._timers.pop(mid, None)
        if t:
            t.cancel()
        try:
            (data_root() / f"{mid}.json").unlink(missing_ok=True)
        except Exception:
            pass
        shutil.rmtree(data_root() / "audio" / mid, ignore_errors=True)
        from core.knowledge import forget_source
        forget_source(f"meeting:{mid}")
        if m:
            self.emit({"type": "deleted", "id": mid})
        return m is not None

    def purge_old(self):
        days = int(self.settings().get("retention_days") or 0)
        if days <= 0:
            return
        cutoff = _now() - days * 86400
        for m in list(self.cache.values()):
            if m.get("status") in ("done", "error") and (m.get("ended") or m.get("created") or 0) < cutoff:
                log.info("[MEETINGS] auto-deleting %s (older than %d days)", m["id"], days)
                self.delete(m["id"])

    # ── transcript ────────────────────────────────────────────────────
    def add_segment(self, m: dict, seg: dict) -> dict | None:
        seg["text"] = redact(seg["text"], bool(self.settings().get("redact_contacts")))
        segs = m["segments"]
        # echo guard: without headphones your mic also hears the other people;
        # drop a "you" line that repeats what the speakers track already has
        if seg["track"] in ("you", "others") and len(m.get("tracks") or []) > 1:
            other = "others" if seg["track"] == "you" else "you"
            for s in reversed(segs[-30:]):
                if s["track"] == other and abs(s["t0"] - seg["t0"]) < 25 and _overlap(s["text"], seg["text"]) > 0.6:
                    if seg["track"] == "you":
                        return None
                    segs.remove(s)            # the speakers copy is the real one
                    self.emit({"type": "segment_removed", "id": m["id"], "seg": s["id"]})
                    break
        seg["id"] = new_id("s")
        i = len(segs)
        while i > 0 and segs[i - 1]["t0"] > seg["t0"]:
            i -= 1
        segs.insert(i, seg)
        self.save(m)
        self.emit({"type": "segment", "id": m["id"], "seg": seg, "index": i})
        return seg

    def transcript_text(self, m: dict, *, start: int = 0, stamps: bool = True) -> str:
        out = []
        for s in m["segments"][start:]:
            who = speaker_label(m, s)
            out.append(f"[{fmt_time(s['t0'])}] {who}: {s['text']}" if stamps else f"{who}: {s['text']}")
        return "\n".join(out)

    # ── cross-meeting questions ───────────────────────────────────────
    def asks(self) -> list[dict]:
        try:
            return json.loads((data_root() / "asks.json").read_text(encoding="utf-8"))
        except Exception:
            return []

    def save_ask(self, item: dict):
        items = [a for a in self.asks() if a.get("id") != item.get("id")] + [item]
        (data_root() / "asks.json").write_text(json.dumps(items[-300:], ensure_ascii=False), encoding="utf-8")


def _overlap(a: str, b: str) -> float:
    ta = set(re.findall(r"\w+", a.lower()))
    tb = set(re.findall(r"\w+", b.lower()))
    if len(ta) < 3 or len(tb) < 3:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def fmt_time(sec: float) -> str:
    sec = int(sec or 0)
    h, r = divmod(sec, 3600)
    mi, s = divmod(r, 60)
    return f"{h}:{mi:02d}:{s:02d}" if h else f"{mi:02d}:{s:02d}"


def speaker_label(m: dict, s: dict) -> str:
    if s.get("who"):
        return s["who"]
    if s["track"] == "you":
        return (m.get("your_name") or "You") + (" (you)" if m.get("your_name") else "")
    if s["track"] == "room":
        return "Room"
    if s["track"] == "rec":
        return "Speaker"
    return "Others"


meetings = Meetings()
