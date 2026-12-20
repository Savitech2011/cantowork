"""The meeting that is being recorded right now + the transcription queue.

Only one meeting records at a time. Audio chunks land on disk first
(capture.py), then go through one ordered queue to speech-to-text. A rate
limit or outage makes the queue wait and retry — it never drops audio. If
CantoWork closes mid-meeting, the chunks still on disk are transcribed on the
next start and the notes are built then.
"""

from __future__ import annotations

import asyncio
import re
import shutil
import time
import wave
from pathlib import Path

from utils.logger import get_logger

from . import notes
from .capture import Recorder, detect_meeting_app
from .store import meetings

log = get_logger("meetings")

ROLLING_EVERY = 240          # seconds between live-notes updates
SILENCE_STOP = 30 * 60       # stop by itself after this long with nothing said
MAX_LENGTH = 4 * 3600        # hard cap on one recording

_HALLUCINATIONS = re.compile(
    r"^(thank you\.?|thanks\.?|thanks for watching!?|thank you for watching\.?|please subscribe\.?|bye\.?|you|"
    r"subtitles by .*|transcribed by .*|amara\.org.*|\.+|okay\.?)$", re.I)


def _plausible(text: str, voiced: float) -> bool:
    t = text.strip()
    if not t or _HALLUCINATIONS.match(t):
        return False
    words = t.split()
    norm = {re.sub(r"\W", "", w.lower()) for w in words} - {""}
    if len(words) <= 4 and len(norm) <= 1:
        return False                       # "Woo! Woo!", "Hmm." — noise, not speech
    if voiced < 0.15 and len(words) < 4:
        return False
    if len(words) > 20 and len(set(w.lower() for w in words)) / len(words) < 0.2:
        return False                       # "the the the the…" loops on noise
    return True


def _collapse_repeats(text: str) -> str:
    """Speech-to-text loops on noise: 'I'm going to bed. I'm going to bed. I'm going to bed.' → once."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    out: list[str] = []
    for p in parts:
        if out and re.sub(r"\W", "", p.lower()) == re.sub(r"\W", "", out[-1].lower()):
            continue
        out.append(p)
    return " ".join(out)


def _parse_chunk(path: Path) -> tuple[str, float, float]:
    """track, t0, t1 from '<track>-<seq>-<t0 ms>.wav' + the file length."""
    parts = path.stem.split("-")
    track, t0 = parts[0], int(parts[-1]) / 1000.0
    try:
        with wave.open(str(path), "rb") as w:
            dur = w.getnframes() / float(w.getframerate() or 16000)
    except Exception:
        dur = 0.0
    return track, t0, t0 + dur


class Live:
    def __init__(self):
        self.mid: str | None = None
        self.rec: Recorder | None = None
        self.paused = False
        self.queue: asyncio.PriorityQueue | None = None
        self.worker: asyncio.Task | None = None
        self.side_tasks: list[asyncio.Task] = []
        self.loop: asyncio.AbstractEventLoop | None = None
        self.state = "idle"                 # transcriber: idle | working | waiting
        self.state_note = ""
        self._seq = 0
        self.last_voice = 0.0
        self._recovered = False
        self.bot = None                     # BotSession of the current / last joined meeting
        self._start_lock: asyncio.Lock | None = None
        self.assist = None                  # Assistant (suggested answers / stand-in) for the live meeting
        self.captions = None                # CaptionLog: speaker names from the meeting app's captions (Listen)
        self.caption_reader = None

    # ── lifecycle ────────────────────────────────────────────────────
    def _ensure(self):
        meetings.load()
        if self.loop is None:
            self.loop = asyncio.get_running_loop()
            meetings.loop = self.loop
        if self.queue is None:
            self.queue = asyncio.PriorityQueue()
        if self.worker is None or self.worker.done():
            self.worker = self.loop.create_task(self._work())
        if not self._recovered:
            self._recovered = True
            self._recover()
            from . import upload, calendar, detect, imports
            upload.recover()
            calendar.ensure_ticker()
            detect.watcher.ensure()
            imports.ensure()

    def info(self) -> dict | None:
        if not self.mid:
            return None
        m = meetings.get(self.mid)
        if not m:
            return None
        return {"id": m["id"], "title": m["title"], "status": m["status"], "started": m["started"],
                "mode": m.get("mode"), "bot": m.get("bot"),
                "elapsed": round(self.rec.elapsed(), 1) if self.rec else 0, "paused": self.paused,
                "devices": self.rec.devices if self.rec else {}, "transcriber": self.state,
                "transcriber_note": self.state_note}

    def _emit_live(self):
        meetings.emit({"type": "live", "live": self.info()})

    def _brief(self, m: dict, briefing: dict | None):
        from .assist import default_briefing
        b = default_briefing()
        b.update({k: v for k, v in (briefing or {}).items() if k in b})
        m["briefing"] = b

    def _lock(self) -> asyncio.Lock:
        if self._start_lock is None:
            self._start_lock = asyncio.Lock()
        return self._start_lock

    async def start(self, *, title: str = "", template: str = "", briefing: dict | None = None) -> dict:
        self._ensure()
        async with self._lock():
            return await self._start(title=title, template=template, briefing=briefing)

    async def _start(self, *, title: str = "", template: str = "", briefing: dict | None = None) -> dict:
        if self.mid:
            raise RuntimeError("A meeting is already being recorded. Stop it first.")
        s = meetings.settings()
        if not s.get("record_mic", True) and not s.get("record_speakers", True):
            raise RuntimeError("Both the microphone and the computer sound are switched off in Meetings settings.")
        app = await asyncio.to_thread(detect_meeting_app)
        if not title:
            from .detect import calendar_title
            title = calendar_title(app)            # name it after the calendar meeting happening now
        m = meetings.create(title=title, template=template, app=app, mode="listen")
        self._brief(m, briefing)
        rec = Recorder(meetings.audio_dir(m["id"]), self._on_chunk_thread,
                       mic=s.get("record_mic", True), speakers=s.get("record_speakers", True),
                       mic_device=s.get("mic_device"), speaker_device=s.get("speaker_device"))
        try:
            await asyncio.to_thread(rec.start)
        except Exception as e:
            meetings.delete(m["id"])
            raise RuntimeError(str(e))
        m["tracks"] = list(rec.tracks)
        if m["tracks"] == ["you"]:
            # mic only: everyone in the room is on this one track
            m["tracks"] = ["room"]
            rec.tracks["room"] = rec.tracks.pop("you")
            rec.tracks["room"].name = "room"
        m["devices"] = dict(rec.devices)
        m["warnings"] = list(rec.errors)
        meetings.save(m, now=True)
        meetings.emit_meeting(m)
        self.mid, self.rec, self.paused = m["id"], rec, False
        if "others" in rec.tracks:
            rec.tracks["others"].min_chunk = 4.0      # suggested answers need questions quickly
        from .assist import Assistant
        self.assist = Assistant(m["id"], None)
        self.ensure_captions(app)
        self.last_voice = time.time()
        self.side_tasks = [self.loop.create_task(self._levels()), self.loop.create_task(self._rolling_loop()),
                           self.loop.create_task(self._watchdog())]
        self._emit_live()
        log.info("[MEETINGS] recording %s (%s) tracks=%s", m["id"], m["title"], m["tracks"])
        return m

    def ensure_captions(self, app: str):
        """Listen mode: read speaker names from the meeting app's live captions (if it shows them)."""
        from .captions import CaptionLog, CaptionReader
        if not app or app not in ("Zoom", "Microsoft Teams", "Google Meet") or not self.rec or self.bot is not None and self.rec is self.bot:
            return
        if not meetings.settings().get("caption_names", True) or self.caption_reader is not None:
            return
        self.captions = CaptionLog(self.rec.t_start)
        self.caption_reader = CaptionReader(app, self.captions)
        self.caption_reader.start()

    def _stop_captions(self):
        if self.caption_reader is not None:
            self.caption_reader.stop()
        self.caption_reader = None

    def bot_name(self) -> str:
        n = (meetings.settings().get("bot_name") or "").strip()
        if n:
            return n[:60]
        you = meetings.your_name()
        return f"Canto (notes for {you})" if you else "Canto notetaker"

    async def join(self, url: str, *, title: str = "", template: str = "", briefing: dict | None = None,
                   standin: bool = False) -> dict:
        """Stage 2: send Canto into the meeting as its own participant."""
        self._ensure()
        async with self._lock():
            return await self._join(url, title=title, template=template, briefing=briefing, standin=standin)

    async def _join(self, url: str, *, title: str = "", template: str = "", briefing: dict | None = None,
                    standin: bool = False) -> dict:
        from .bot.base import BotSession
        from .bot.platforms import detect, find_link
        self._ensure()
        if self.mid:
            raise RuntimeError("A meeting is already being recorded. Stop it first.")
        raw = url or ""
        url = find_link(raw)
        if not url:                                  # any link in the pasted text (other meeting apps)
            mm = re.search(r"https?://[^\s<>\"')\]]+", raw)
            url = mm.group(0).rstrip(".,;") if mm else raw.strip()
        if not re.match(r"^https?://", url):
            raise RuntimeError("Paste the meeting link (it starts with https://).")
        platform = detect(url)
        from .calendar import LISTEN_ONLY
        if platform.name in LISTEN_ONLY:
            raise RuntimeError(f"{platform.name} doesn't let automated guests join, so Canto can't join it as a "
                               "participant. Start listening when your call begins instead — Canto hears it through "
                               "your computer.")
        m = meetings.create(title=title, template=template, app=platform.name, mode="join")
        self._brief(m, briefing)
        m["tracks"] = ["others"]
        m["url"] = url
        name = self.bot_name()
        if standin:
            you = meetings.your_name()
            name = f"{you} (Canto stand-in)" if you else "Canto stand-in"
            m["assist"] = {"suggest": True, "standin": True, "paused": False, "suggestions": [], "acked": time.time()}
        m["bot"] = {"status": "starting", "detail": "", "platform": platform.name, "name": name}
        meetings.save(m, now=True)
        bot = BotSession(m["id"], platform.url(url), name, self._on_chunk_thread, platform)
        self.mid, self.rec, self.paused, self.bot = m["id"], bot, False, bot
        from .assist import Assistant
        self.assist = Assistant(m["id"], bot)
        self.last_voice = time.time()
        bot.task = self.loop.create_task(bot.run())
        bot.task.add_done_callback(lambda _t, b=bot: self.loop.create_task(self._bot_ended(b)))
        self.side_tasks = [self.loop.create_task(self._levels()), self.loop.create_task(self._rolling_loop())]
        meetings.emit_meeting(m)
        self._emit_live()
        log.info("[MEETINGS] bot joining %s (%s) for %s", platform.name, url, m["id"])
        return m

    async def _bot_ended(self, bot):
        """The bot's browser closed by itself (meeting ended, removed, couldn't join)."""
        if self.mid != bot.mid:
            return
        m = meetings.get(bot.mid)
        if bot.status == "failed" and m and not m["segments"]:
            self.mid, self.rec = None, None
            for t in self.side_tasks:
                t.cancel()
            self.side_tasks = []
            m["status"] = "error"
            m["ended"] = time.time()
            m["warnings"] = (m.get("warnings") or []) + [f"Canto couldn't join: {bot.detail or 'unknown reason'}"]
            meetings.save(m, now=True)
            meetings.emit_meeting(m)
            self._emit_live()
            return
        await self.stop(bot.detail if bot.status in ("left", "failed") and bot.detail != "You stopped it." else "")

    async def pause(self, on: bool) -> dict | None:
        if not self.mid or not self.rec:
            raise RuntimeError("No meeting is being recorded.")
        await asyncio.to_thread(self.rec.set_paused, on)
        self.paused = on
        m = meetings.get(self.mid)
        m["status"] = "paused" if on else "live"
        m.setdefault("pauses", []).append({"at": round(self.rec.elapsed(), 1), "paused": on})
        meetings.save(m)
        meetings.emit_meeting(m)
        self._emit_live()
        return m

    async def stop(self, reason: str = "") -> dict | None:
        if not self.mid or not self.rec:
            raise RuntimeError("No meeting is being recorded.")
        mid, rec = self.mid, self.rec
        self.mid, self.rec = None, None
        for t in self.side_tasks:
            t.cancel()
        self.side_tasks = []
        self._stop_captions()
        if getattr(rec, "platform", None) is not None:      # a bot session
            if rec.task and not rec.task.done():
                await rec.leave()
                try:
                    await asyncio.wait_for(asyncio.shield(rec.task), 15)
                except Exception:
                    rec.task.cancel()
        else:
            await asyncio.to_thread(rec.stop)
        m = meetings.get(mid)
        if not m:
            self._emit_live()
            return None
        m["ended"] = time.time()
        m["duration"] = round(rec.elapsed(), 1)
        m["status"] = "processing"
        if reason:
            m["warnings"] = (m.get("warnings") or []) + [reason]
        meetings.save(m, now=True)
        meetings.emit_meeting(m)
        self._emit_live()
        self.loop.create_task(self._finish(mid))
        return m

    async def _finish(self, mid: str):
        """Wait for this meeting's audio to be transcribed, then build the notes."""
        while True:
            m = meetings.get(mid)
            if not m:
                return
            if int(m.get("pending") or 0) <= 0:
                break
            await asyncio.sleep(1)
        await notes.final(m)
        m["status"] = "done" if m.get("notes_status") in ("done", "empty") else "error"
        if m["status"] == "error" and m["segments"]:
            m["status"] = "done"            # transcript is fine; notes can be regenerated
        meetings.save(m, now=True)
        meetings.emit_meeting(m)
        if not meetings.settings().get("keep_audio"):
            shutil.rmtree(meetings.audio_dir(mid), ignore_errors=True)
        try:
            from core import desktop_notify
            await asyncio.to_thread(desktop_notify.show, "Meeting notes ready", m["title"], tag=f"meeting:{mid}")
        except Exception:
            pass

    def _recover(self):
        """Meetings that were recording when CantoWork closed: transcribe what's left, then notes."""
        for m in meetings.all():
            if m.get("status") not in ("live", "paused", "processing") or m.get("mode") == "upload":
                continue
            files = sorted(meetings.audio_dir(m["id"]).glob("*.wav"))
            m["status"] = "processing"
            m["pending"] = len(files)
            if not m.get("ended"):
                m["ended"] = m.get("updated") or time.time()
                m["duration"] = max(m.get("duration") or 0, (m["ended"] - (m.get("started") or m["ended"])))
                m["warnings"] = (m.get("warnings") or []) + ["CantoWork closed during this meeting — the recording "
                                                             "stops at that point."]
            meetings.save(m, now=True)
            for f in files:
                track, t0, t1 = _parse_chunk(f)
                self._enqueue(m["id"], track, f, t0, t1, 1.0)
            self.loop.create_task(self._finish(m["id"]))
            log.info("[MEETINGS] recovering %s with %d chunks", m["id"], len(files))

    # ── audio → queue ────────────────────────────────────────────────
    def _on_chunk_thread(self, track: str, path: Path, t0: float, t1: float, voiced: float):
        mid = self.mid
        if not mid or not self.loop:
            return
        self.loop.call_soon_threadsafe(self._enqueue_new, mid, track, path, t0, t1, voiced)

    def _enqueue_new(self, mid, track, path, t0, t1, voiced):
        rec = self.rec
        if rec and "room" in getattr(rec, "tracks", {}) and track == "you":
            track = "room"
        m = meetings.get(mid)
        if not m:
            return
        m["pending"] = int(m.get("pending") or 0) + 1
        self.last_voice = time.time()
        self._enqueue(mid, track, path, t0, t1, voiced)
        meetings.emit({"type": "pending", "id": mid, "pending": m["pending"]})

    def _enqueue(self, mid, track, path, t0, t1, voiced):
        self._seq += 1
        self.queue.put_nowait((t0, self._seq, mid, track, str(path), t1, voiced))

    def _set_state(self, state: str, note: str = ""):
        if (state, note) != (self.state, self.state_note):
            self.state, self.state_note = state, note
            meetings.emit({"type": "transcriber", "state": state, "note": note})

    async def _work(self):
        from core import voice_chat
        from core.engine import resilience
        while True:
            t0, _seq, mid, track, path, t1, voiced = await self.queue.get()
            p = Path(path)
            m = meetings.get(mid)
            text = ""
            if m and p.exists():
                self._set_state("working")
                audio = p.read_bytes()
                for attempt in range(8):
                    try:
                        r = await voice_chat.transcribe(audio, "audio/wav")
                        text = (r.get("text") or "").strip()
                        break
                    except Exception as e:
                        wait = min(90, 5 * (2 ** attempt))
                        self._set_state("waiting", f"Speech-to-text is busy ({resilience.short_reason(e)}). "
                                                   f"Retrying in {wait}s — no audio is lost.")
                        log.warning("[MEETINGS] transcription failed (try %d): %s", attempt + 1, e)
                        await asyncio.sleep(wait)
                else:
                    m["warnings"] = (m.get("warnings") or []) + [f"A part of the audio at {int(t0 // 60)}:{int(t0 % 60):02d} "
                                                                 "couldn't be transcribed."]
                text = _collapse_repeats(text)
                if text and _plausible(text, voiced):
                    seg = {"t0": round(t0, 2), "t1": round(t1, 2), "track": track, "text": text}
                    if self.bot is not None and self.bot.mid == mid:
                        who = self.bot.speaker_for(t0, t1)      # from the meeting's captions
                        if who:
                            seg["who"] = who
                    elif track == "others" and self.captions is not None and self.mid == mid:
                        who = self.captions.speaker_for(t0, t1)  # from the app's on-screen captions
                        if who:
                            seg["who"] = who
                    if not seg.get("who") and track in ("others", "room", "rec"):
                        from . import voices
                        if voices.enabled():
                            try:
                                vec = await asyncio.to_thread(lambda: voices.embed(voices.read_wav(p)))
                                if vec is not None:
                                    seg["who"] = voices.assign(m, vec)
                                    seg["voice"] = True
                            except Exception as e:
                                log.info("[MEETINGS] voice separation skipped: %s", e)
                    added = meetings.add_segment(m, seg)
                    if added and self.assist is not None and self.assist.mid == mid and self.mid == mid:
                        self.assist.on_segment(m, added)
            if m:
                m["pending"] = max(0, int(m.get("pending") or 0) - 1)
                meetings.save(m)
                meetings.emit({"type": "pending", "id": mid, "pending": m["pending"]})
            if p.exists() and not meetings.settings().get("keep_audio"):
                try:
                    p.unlink()
                except Exception:
                    pass
            if self.queue.empty():
                self._set_state("idle")

    # ── while recording ──────────────────────────────────────────────
    async def _levels(self):
        while self.rec:
            if meetings.clients:
                meetings.emit({"type": "level", "id": self.mid, "levels": self.rec.levels(),
                               "elapsed": round(self.rec.elapsed(), 1)})
            await asyncio.sleep(0.15)

    async def _rolling_loop(self):
        while True:
            await asyncio.sleep(ROLLING_EVERY)
            m = meetings.get(self.mid) if self.mid else None
            if not m:
                return
            await notes.rolling(m)

    async def _watchdog(self):
        while self.rec:
            await asyncio.sleep(20)
            if not self.rec or self.paused:
                continue
            if self.rec.elapsed() > MAX_LENGTH:
                await self.stop("Stopped automatically after 4 hours.")
                return
            if time.time() - self.last_voice > SILENCE_STOP:
                await self.stop("Stopped automatically after 30 minutes with nothing said.")
                return


live = Live()
