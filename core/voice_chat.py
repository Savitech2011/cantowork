"""
CantoWork — voice chat engine (the app's voice mode)

The page records one utterance at a time in the browser (it detects when you
stop talking), then:

  speech → text   Groq Whisper large-v3-turbo (free tier, typically well
                  under a second) → Gemini 2.5 Flash Lite (free) as fallback
  text → reply    a normal agent turn, answered by a fast model first
                  (config.VOICE_BRAIN_MODEL on Groq) — see orchestrator
  reply → speech  a local voice (core/local_tts.py, Paradee or Piper on D:) when
                  installed, else Microsoft Edge neural voices via edge-tts
                  (free, no key) — spoken sentence by sentence so the first
                  words play while the rest is still being written

The microphone is only ever opened by the page, after the user turns voice
mode on.
"""

from __future__ import annotations

import base64
import os
import time

import config
from utils.logger import get_logger

log = get_logger(__name__)

_EXT = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/wav": "wav", "audio/x-wav": "wav",
        "audio/mpeg": "mp3", "audio/mp4": "m4a", "audio/m4a": "m4a"}
_groq = None


def _groq_client():
    global _groq
    key = (os.getenv("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "") or "").strip()
    if not key:
        return None
    if _groq is None:
        from groq import AsyncGroq
        _groq = AsyncGroq(api_key=key, timeout=20)
    return _groq


async def transcribe(audio: bytes, mime: str = "audio/webm") -> dict:
    if not audio or len(audio) < 800:
        return {"text": "", "ms": 0, "engine": "none"}
    t0 = time.perf_counter()
    ext = _EXT.get(mime, "webm")
    errors = []
    client = _groq_client()
    if client is not None:
        try:
            r = await client.audio.transcriptions.create(
                file=(f"speech.{ext}", audio), model=config.VOICE_STT_MODEL,
                response_format="text", temperature=0)
            text = r if isinstance(r, str) else getattr(r, "text", "")
            return {"text": _clean(text), "ms": int((time.perf_counter() - t0) * 1000), "engine": "groq"}
        except Exception as e:
            errors.append(f"Groq: {e}")
            log.warning(f"[VOICE] Groq transcription failed: {e}")
    key = (getattr(config, "GOOGLE_GEMINI_API_KEY", "") or "").strip()
    if key:
        try:
            from google import genai
            from google.genai import types
            c = genai.Client(api_key=key)
            r = await c.aio.models.generate_content(
                model="gemini-2.5-flash-lite",
                contents=[types.Part.from_bytes(data=audio, mime_type=mime or "audio/webm"),
                          "Transcribe exactly what is said. Reply with the transcript only, nothing else. "
                          "If nothing intelligible is said, reply with an empty string."])
            return {"text": _clean(r.text or ""), "ms": int((time.perf_counter() - t0) * 1000), "engine": "gemini"}
        except Exception as e:
            errors.append(f"Gemini: {e}")
            log.warning(f"[VOICE] Gemini transcription failed: {e}")
    raise RuntimeError("No speech-to-text service answered. Add a free Groq key in Settings → Providers. "
                       + "; ".join(errors)[:300])


_NOISE = {"", "you", "thank you.", "thanks for watching!", "thank you for watching.", ".", "bye."}


def _clean(text: str) -> str:
    t = " ".join(str(text or "").split())
    # Whisper hallucinates these on silence
    return "" if t.lower() in _NOISE else t


async def _edge_stream(text: str, voice: str):
    import edge_tts
    comm = edge_tts.Communicate(text, voice or config.VOICE_TTS_VOICE, rate="+6%", connect_timeout=4)
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            yield chunk["data"]


async def _groq_tts(text: str) -> bytes:
    import httpx
    key = (os.getenv("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "") or "").strip()
    if not key:
        raise RuntimeError("no Groq key")
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.post("https://api.groq.com/openai/v1/audio/speech",
                         headers={"Authorization": f"Bearer {key}"},
                         json={"model": "canopylabs/orpheus-v1-english", "input": text[:1000],
                               "voice": config.VOICE_GROQ_TTS_VOICE, "response_format": "wav"})
    if r.status_code != 200:
        raise RuntimeError(r.text[:160])
    return r.content


_groq_tts_off = False


async def open_tts(text: str, voice: str = ""):
    """→ (media_type, async byte iterator). Tries the local voice first (no
    network, ~0.1-0.5 s; waits for it while it is still loading, since the
    first reply usually arrives before Paradee is ready), then edge-tts (twice,
    since its connection is sometimes refused), then Groq Orpheus. Raises if
    none works, and the app then speaks with the voices built into Windows."""
    global _groq_tts_off
    errors = []
    from core import local_tts
    if local_tts.installed() and await local_tts.wait_ready(20):
        try:
            # `voice` names an Edge voice; the local engine uses its own
            wav = await local_tts.synth(text)

            async def local():
                yield wav
            return "audio/wav", local()
        except Exception as e:
            errors.append(f"local: {e}")
    for _ in range(2):
        gen = _edge_stream(text, voice)
        try:
            first = await gen.__anext__()
        except StopAsyncIteration:
            break
        except Exception as e:
            errors.append(f"edge: {e.__class__.__name__}")
            continue

        async def rest(first=first, gen=gen):
            yield first
            try:
                async for ch in gen:
                    yield ch
            except Exception as e:
                log.warning(f"[VOICE] TTS stream cut short: {e}")
        return "audio/mpeg", rest()
    if not _groq_tts_off:
        try:
            data = await _groq_tts(text)

            async def one():
                yield data
            return "audio/wav", one()
        except Exception as e:
            errors.append(f"groq: {e}")
            if "terms" in str(e).lower() or "model" in str(e).lower():
                _groq_tts_off = True      # not enabled on this account: stop trying
    raise RuntimeError("; ".join(errors)[:300] or "no speech service")
