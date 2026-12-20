"""Stage 2: Canto joins a meeting as its own, clearly named participant.

A Chromium browser (Playwright, its own profile on disk — never the user's
browser) opens the meeting link, joins through the web version of the app with
camera off and a silent mic, and posts one chat line saying who it is. What the
meeting plays is captured inside the page (inject.js) and fed into the same
Track → chunk → transcription pipeline as Stage 1.

Every platform-specific step lives in platforms.py behind the same few calls
(prejoin, join, admitted, ended, post_chat, captions), so official meeting-bot
SDKs can replace a platform later without touching the rest.
"""

from __future__ import annotations

import asyncio
import base64
import time
from pathlib import Path

import numpy as np

from utils.logger import get_logger

from ..capture import RATE, Track
from ..store import data_root, meetings

log = get_logger("meetings")

INJECT = (Path(__file__).parent / "inject.js").read_text(encoding="utf-8")
ADMIT_TIMEOUT = 10 * 60        # give up waiting in the lobby after 10 minutes
ALONE_LEAVE = 2 * 60           # leave when nobody else has been heard / present for this long
MAX_LENGTH = 4 * 3600

STATUS_TEXT = {
    "starting": "Starting Canto's browser…",
    "opening": "Opening the meeting link…",
    "joining": "Joining…",
    "lobby": "Waiting for the host to let Canto in",
    "in_call": "In the meeting, taking notes",
    "leaving": "Leaving…",
    "left": "Left the meeting",
    "failed": "Couldn't join",
}


def profile_dir() -> Path:
    p = data_root() / "bot-profile"
    p.mkdir(parents=True, exist_ok=True)
    return p


class BotSession:
    def __init__(self, mid: str, url: str, name: str, on_chunk, platform):
        self.mid, self.url, self.name = mid, url, name
        self.on_chunk = on_chunk               # same signature as capture.Track's handler
        self.platform = platform
        self.status = "starting"
        self.detail = ""
        self.t_start = time.time()
        self.track: Track | None = None
        self.captions: list[dict] = []         # {t, who, text}
        self.pw = None
        self.ctx = None
        self.page = None
        self.task: asyncio.Task | None = None
        self.last_heard = time.time()
        self.joined_at = 0.0
        self.shot: bytes = b""
        self.devices: dict = {}
        self._stop = asyncio.Event()

    def set_paused(self, on: bool):
        if self.track:
            if on:
                self.track.flush()
            self.track.paused = on

    # ── status ───────────────────────────────────────────────────────
    def set_status(self, status: str, detail: str = ""):
        self.status, self.detail = status, detail
        m = meetings.get(self.mid)
        if m:
            m["bot"] = {"status": status, "detail": detail, "platform": self.platform.name, "name": self.name}
            meetings.save(m)
            meetings.emit({"type": "bot", "id": self.mid, "bot": m["bot"]})
        log.info("[MEETINGS] bot %s: %s %s", self.mid, status, detail)

    def elapsed(self) -> float:
        return time.time() - self.t_start

    def levels(self) -> dict:
        return {"others": round(self.track.level, 3) if self.track and time.time() - self.track.last_audio < 0.8 else 0.0}

    # ── audio from the page ──────────────────────────────────────────
    def _on_audio(self, _source, b64: str):
        try:
            pcm = np.frombuffer(base64.b64decode(b64), dtype="<i2").astype(np.float32) / 32768.0
        except Exception:
            return
        if self.track is None or not len(pcm):
            return
        if float(np.abs(pcm).max(initial=0)) > 0.01:
            self.last_heard = time.time()
        self.track.feed(pcm, time.time() - self.t_start)

    def _on_caption(self, _source, raw: str):
        import json
        try:
            d = json.loads(raw)
        except Exception:
            return
        who, text = (d.get("who") or "").strip(), (d.get("text") or "").strip()
        if not text:
            return
        t = time.time() - self.t_start
        if self.captions and self.captions[-1]["who"] == who and text.startswith(self.captions[-1]["text"][:20]):
            self.captions[-1].update(text=text, t1=t)          # the same caption growing
        else:
            self.captions.append({"t0": t, "t1": t, "who": who, "text": text})
        self.captions = self.captions[-400:]

    def speaker_for(self, t0: float, t1: float) -> str:
        """Who spoke most during [t0, t1], from captions ('' if unknown or several people)."""
        talk: dict[str, float] = {}
        for c in self.captions:
            if not c["who"]:
                continue
            a, b = max(t0, c["t0"] - 2), min(t1, c["t1"] + 2)
            if b > a:
                talk[c["who"]] = talk.get(c["who"], 0) + (b - a)
        if not talk:
            return ""
        best = max(talk, key=talk.get)
        return best if talk[best] >= 0.7 * sum(talk.values()) else ""

    # ── lifecycle ────────────────────────────────────────────────────
    async def run(self):
        try:
            await self._run()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.exception("[MEETINGS] bot crashed")
            self.set_status("failed", str(e)[:300])
        finally:
            await self._close()

    async def _run(self):
        from playwright.async_api import async_playwright
        self.set_status("starting")
        self.pw = await async_playwright().start()
        self.ctx = await self.pw.chromium.launch_persistent_context(
            str(profile_dir()), channel="chromium", headless=True,
            viewport={"width": 1280, "height": 800}, locale="en-US",
            permissions=["microphone", "camera"],
            # No disguises: the bot doesn't hide that it's an automated browser. Apps that block
            # automated guests get a clear "can't join" and the user is pointed at another route.
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                  "--autoplay-policy=no-user-gesture-required", "--mute-audio"])
        await self.ctx.expose_binding("cantoAudio", self._on_audio)
        await self.ctx.expose_binding("cantoCaption", self._on_caption)
        await self.ctx.add_init_script(INJECT)
        self.page = self.ctx.pages[0] if self.ctx.pages else await self.ctx.new_page()
        self.track = Track("others", meetings.audio_dir(self.mid), self.on_chunk, self.t_start)
        self.track.min_chunk = 3.5            # questions reach the answering assistant sooner

        self.set_status("opening")
        try:
            await self.page.goto(self.url, wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            why = "the page took too long to load" if "Timeout" in str(e) else "the page didn't load"
            self.set_status("failed", f"Couldn't open the meeting link ({why}). Check the link and your internet connection.")
            return
        await self._snap()
        self.set_status("joining")
        await self.platform.prejoin(self.page, self.name)
        await self._snap()
        await self.platform.join(self.page)
        await self._snap()

        # lobby → admitted
        waited = time.time()
        while not self._stop.is_set():
            state = await self.platform.state(self.page)
            if state == "in_call":
                break
            if state == "denied":
                self.set_status("failed", "The host didn't let Canto in.")
                return
            if state == "ended":
                self.set_status("failed", "The meeting has already ended.")
                return
            if isinstance(state, str) and state.startswith("error:"):
                self.set_status("failed", state[6:])
                return
            if state == "lobby" and self.status != "lobby":
                self.set_status("lobby")
            if time.time() - waited > ADMIT_TIMEOUT:
                self.set_status("failed", "Nobody let Canto in within 10 minutes.")
                return
            await self._snap()
            await asyncio.sleep(2)
        if self._stop.is_set():
            return

        self.joined_at = time.time()
        self.last_heard = time.time()
        self.set_status("in_call")
        await self._snap()
        try:
            await self.platform.after_join(self.page)
        except Exception as e:
            log.info("[MEETINGS] after-join step skipped: %s", e)
        you = meetings.your_name()
        try:
            await self.platform.post_chat(self.page, f"Hi everyone — I'm Canto, an AI notetaker"
                                                     f"{' for ' + you if you else ''}. I'm only listening and "
                                                     "taking notes.")
        except Exception as e:
            log.info("[MEETINGS] couldn't post the intro chat line: %s", e)

        # in the call
        tick = 0
        while not self._stop.is_set():
            await asyncio.sleep(3)
            tick += 1
            if tick % 5 == 0:
                await self._snap()
            state = await self.platform.state(self.page)
            if state in ("ended", "removed", "denied"):
                self.set_status("left", {"ended": "The meeting ended.", "removed": "Canto was removed from the meeting.",
                                         "denied": "Canto was removed from the meeting."}[state])
                return
            alone = await self.platform.alone(self.page)
            if alone and time.time() - self.last_heard > ALONE_LEAVE:
                self.set_status("leaving", "Everyone else left.")
                await self.platform.leave(self.page)
                self.set_status("left", "Everyone else left, so Canto left too.")
                return
            if self.elapsed() > MAX_LENGTH:
                await self.platform.leave(self.page)
                self.set_status("left", "Left automatically after 4 hours.")
                return

    async def speak(self, text: str) -> tuple[bool, str]:
        """Say `text` in the meeting: voice through the bot's mic, else a chat message. → (ok, how)"""
        if not self.page or self.status != "in_call":
            return False, "not in the meeting"
        audio = b""
        try:
            from core import voice_chat
            _mt, gen = await voice_chat.open_tts(text)
            async for ch in gen:
                audio += ch
        except Exception as e:
            log.info("[MEETINGS] stand-in voice unavailable: %s", e)
        if audio:
            try:
                await self.platform.set_mic(self.page, True)
                r = await self.page.evaluate("(b) => window.__cantoSay(b)", base64.b64encode(audio).decode())
                await self.platform.set_mic(self.page, False)
                if isinstance(r, (int, float)):
                    return True, "voice"
                log.info("[MEETINGS] couldn't speak (%s); typing instead", r)
            except Exception as e:
                log.info("[MEETINGS] speaking failed: %s", e)
        try:
            await self.platform.post_chat(self.page, text)
            return True, "chat"
        except Exception as e:
            return False, f"couldn't speak or type ({e})"

    async def stop_speaking(self):
        try:
            if self.page:
                await self.page.evaluate("() => window.__cantoHush && window.__cantoHush()")
                await self.platform.set_mic(self.page, False)
        except Exception:
            pass

    async def stats(self) -> dict:
        out = {"status": self.status, "detail": self.detail, "captions": len(self.captions),
               "heard_ago": round(time.time() - self.last_heard, 1)}
        try:
            out["page"] = await self.page.evaluate("() => window.__cantoBot || null")
            out["url"] = self.page.url
        except Exception as e:
            out["page_error"] = str(e)[:200]
        return out

    async def _snap(self):
        try:
            self.shot = await self.page.screenshot(type="jpeg", quality=55, timeout=5000)
            meetings.emit({"type": "bot_shot", "id": self.mid, "at": time.time()})
        except Exception:
            pass

    async def leave(self):
        """User pressed Leave / Stop."""
        if self.page and self.status in ("in_call", "lobby", "joining"):
            self.set_status("leaving")
            try:
                await asyncio.wait_for(self.platform.leave(self.page), 8)
            except Exception:
                pass
        self._stop.set()
        if self.status != "failed":
            self.set_status("left", "You stopped it.")

    async def _close(self):
        if self.track:
            await asyncio.to_thread(self.track.flush)
        for obj in (self.ctx, self.pw):
            try:
                if obj is self.pw and obj:
                    await obj.stop()
                elif obj:
                    await obj.close()
            except Exception:
                pass
        self.ctx = self.pw = self.page = None
