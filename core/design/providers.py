"""
Canto Design — media providers (images and voice)

Images   NVIDIA NIM FLUX.2-klein (main: fast, clean, no watermark)
         → Pollinations (only with POLLINATIONS_API_KEY: the keyless endpoint
           ignores the model/size and stamps a watermark, so it is not used)
Voice    Fish Audio S2.1 Pro Free (FISH_AUDIO_API_KEY, optional
         FISH_AUDIO_VOICE_ID) → Gemini TTS → Edge TTS (utils/voiceover_helper)

Both are swappable here without touching the agent or the UI.
"""

from __future__ import annotations

import asyncio
import base64
import math
import os
import random
import urllib.parse

import httpx

import config
from utils.logger import get_logger

log = get_logger(__name__)

NIM_URL = "https://ai.api.nvidia.com/v1/genai/black-forest-labs/flux.2-klein-4b"
NIM_MAX_PIXELS = 1_040_000          # the endpoint rejects anything over ~1.06 MP
POLLINATIONS_URL = "https://gen.pollinations.ai/image/"
FISH_URL = "https://api.fish.audio/v1/tts"
FISH_MODEL = "s2.1-pro-free"


def _env(name: str) -> str:
    return (os.getenv(name) or str(getattr(config, name, "") or "")).strip()


def status() -> dict:
    """Which providers are set up (shown in the UI)."""
    return {
        "image": [p for p, ok in (("nvidia", bool(_env("NVIDIA_NIM_API_KEY"))),
                                  ("pollinations", bool(_env("POLLINATIONS_API_KEY")))) if ok],
        "voice": [p for p, ok in (("fish", bool(_env("FISH_AUDIO_API_KEY"))),
                                  ("gemini", bool(_env("GOOGLE_GEMINI_API_KEY"))),
                                  ("edge", True)) if ok],
    }


# ── images ────────────────────────────────────────────────────────────────
def _gen_size(width: int, height: int, max_pixels: int = NIM_MAX_PIXELS, step: int = 32) -> tuple[int, int]:
    """Largest size with the target's aspect ratio the model accepts."""
    aspect = max(0.2, min(5.0, width / max(1, height)))
    h = math.sqrt(max_pixels / aspect)
    w = h * aspect
    if w * h > width * height:            # never generate bigger than asked
        w, h = width, height
    w = max(256, int(w // step) * step)
    h = max(256, int(h // step) * step)
    while w * h > max_pixels:
        if w >= h:
            w -= step
        else:
            h -= step
    return w, h


def _fit(path: str, width: int, height: int):
    """Scale (cover) and centre-crop to the exact requested size."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    if im.size == (width, height):
        return
    scale = max(width / im.width, height / im.height)
    im = im.resize((max(width, round(im.width * scale)), max(height, round(im.height * scale))), Image.LANCZOS)
    left = (im.width - width) // 2
    top = (im.height - height) // 2
    im = im.crop((left, top, left + width, top + height))
    ext = os.path.splitext(path)[1].lower()
    im.save(path, quality=93) if ext in (".jpg", ".jpeg") else im.save(path)


async def _nim(prompt: str, w: int, h: int, seed: int) -> bytes:
    key = _env("NVIDIA_NIM_API_KEY")
    if not key:
        raise RuntimeError("no NVIDIA key")
    body = {"prompt": prompt[:1800], "width": w, "height": h, "seed": seed, "steps": 4}
    async with httpx.AsyncClient(timeout=120) as c:
        for _ in range(3):
            r = await c.post(NIM_URL, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}, json=body)
            if r.status_code != 422:
                break
            # NVIDIA changes which optional fields a model accepts (it started refusing `seed`):
            # drop the fields it calls "extra" and ask again
            try:
                extra = [d["loc"][-1] for d in r.json().get("detail", []) if d.get("type") == "extra_forbidden" and d.get("loc")]
            except Exception:
                extra = []
            extra = [k for k in extra if k in body and k not in ("prompt", "width", "height")]
            if not extra:
                break
            for k in extra:
                body.pop(k, None)
    if r.status_code != 200:
        raise RuntimeError(f"NVIDIA {r.status_code}: {r.text[:200]}")
    d = r.json()
    b64 = ((d.get("artifacts") or [{}])[0].get("base64")) or ((d.get("data") or [{}])[0].get("b64_json"))
    if not b64:
        raise RuntimeError("NVIDIA sent no image")
    return base64.b64decode(b64)


async def _pollinations(prompt: str, w: int, h: int, seed: int) -> bytes:
    key = _env("POLLINATIONS_API_KEY")
    if not key:
        raise RuntimeError("no Pollinations key")
    url = POLLINATIONS_URL + urllib.parse.quote(prompt[:1500]) + "?" + urllib.parse.urlencode(
        {"width": w, "height": h, "seed": seed, "model": _env("POLLINATIONS_MODEL") or "flux", "nologo": "true"})
    async with httpx.AsyncClient(timeout=180, follow_redirects=True) as c:
        r = await c.get(url, headers={"Authorization": f"Bearer {key}"})
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/"):
        raise RuntimeError(f"Pollinations {r.status_code}: {r.text[:200]}")
    return r.content


async def generate_image(prompt: str, width: int, height: int, out_path: str, seed: int | None = None) -> dict:
    """Make one image at exactly width×height. Returns {path, provider, seed}."""
    width, height = int(width), int(height)
    seed = int(seed if seed is not None else random.randint(1, 2_000_000_000))
    errors = []
    # The person's own quality providers first (Settings › Set up › AI images and video)
    from core import media_gen
    if media_gen.configured("image"):
        try:
            got = await media_gen.generate_image(prompt, width, height, out_path, seed)
            await asyncio.to_thread(_fit, out_path, width, height)
            return {"path": out_path, "provider": got["provider"], "seed": seed}
        except Exception as e:
            log.warning("[DESIGN] paid image providers failed, using the free ones: %s", e)
            errors.append(str(e)[:200])
    for name, fn, max_px in (("nvidia", _nim, NIM_MAX_PIXELS), ("pollinations", _pollinations, 2_100_000)):
        gw, gh = _gen_size(width, height, max_px)
        for attempt in range(2):
            try:
                data = await fn(prompt, gw, gh, seed + attempt)
                os.makedirs(os.path.dirname(out_path), exist_ok=True)
                with open(out_path, "wb") as f:
                    f.write(data)
                await asyncio.to_thread(_fit, out_path, width, height)
                return {"path": out_path, "provider": name, "seed": seed + attempt}
            except Exception as e:
                errors.append(f"{name}: {str(e)[:160]}")
                if str(e).startswith("no "):      # provider not set up
                    break
    raise RuntimeError("No image provider could make this image (" + "; ".join(errors[-3:]) + "). "
                       "Add a quality image provider (fal, Higgsfield, MiniMax…) or a free NVIDIA key in Settings › Set up.")


# ── voice ─────────────────────────────────────────────────────────────────
async def _fish(text: str, out_path: str, voice: str = "") -> str:
    key = _env("FISH_AUDIO_API_KEY")
    if not key:
        raise RuntimeError("no Fish Audio key")
    body = {"text": text, "format": "mp3"}
    ref = voice or _env("FISH_AUDIO_VOICE_ID")
    if ref:
        body["reference_id"] = ref
    async with httpx.AsyncClient(timeout=180) as c:
        r = await c.post(FISH_URL, json=body, headers={"Authorization": f"Bearer {key}", "model": FISH_MODEL,
                                                       "Content-Type": "application/json"})
    if r.status_code != 200 or len(r.content) < 800:
        raise RuntimeError(f"Fish Audio {r.status_code}: {r.text[:200]}")
    path = os.path.splitext(out_path)[0] + ".mp3"
    with open(path, "wb") as f:
        f.write(r.content)
    return path


async def generate_voice(text: str, out_path: str, voice: str = "", style: str = "") -> dict:
    """Voiceover → {path, provider, duration}."""
    from utils import voiceover_helper
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    provider, path = "", ""
    try:
        path, provider = await _fish(text, out_path, voice), "fish"
    except Exception as e:
        log.info("[DESIGN] Fish Audio skipped: %s", str(e)[:160])
    if not path:
        path = await voiceover_helper.generate_voiceover(text, out_path, style_hint=style or None)
        provider = "gemini" if path.endswith(".wav") else "edge"
    if not path:
        raise RuntimeError("No voice provider could read this text.")
    return {"path": path, "provider": provider, "duration": media_duration(path)}


def media_duration(path: str) -> float:
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
        return round(float(out), 2)
    except Exception:
        return 0.0
