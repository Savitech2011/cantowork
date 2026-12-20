"""
Model calls for the pet's screen features.

  see(...)    a vision call (screenshot + text) that returns JSON
  fast(...)   a quick text call (dictation clean-up, short rewrites)

Routing follows the app's rules: the model the user picked comes first when
it can see images, and a paid pick is never raced against or replaced by free
models. On free models (testing), the two best vision models are raced and
the first good answer wins, because the pet has to feel instant.
"""

from __future__ import annotations

import asyncio
import time

import config
from utils.jsonx import extract_json
from utils.logger import get_logger

log = get_logger(__name__)

FREE_VISION = ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest"]
FAST_TEXT = [getattr(config, "VOICE_BRAIN_MODEL", "") or "groq:qwen/qwen3.8-27b", "groq:openai/gpt-oss-20b",
             "gemini-2.5-flash-lite", "gemini-2.5-flash"]
_bench: dict[str, float] = {}


def _brain():
    from core.biz.llm import _brain as b
    return b()


def _is_free(name: str) -> bool:
    n = (name or "").lower()
    return (not n or n in ("openrouter/free", "auto") or n.endswith(":free") or n.startswith("gemini") or n.startswith("@cf/")
            or n.startswith("groq:") or (n.startswith("glm-") and n.endswith("flash")))


def _active() -> str:
    try:
        return getattr(_brain(), "model", "") or ""
    except Exception:
        return ""


def vision_candidates() -> list[str]:
    act = _active()
    if act and not _is_free(act) and config.model_sees_images(act):
        return [act]                                  # the user's paid pick, alone
    have_gemini = bool((config.GOOGLE_GEMINI_API_KEY or "").strip())
    names = [m for m in FREE_VISION if have_gemini] + [m for m in config.vision_models() if m not in FREE_VISION]
    if act and config.model_sees_images(act) and act not in names:
        names.insert(0, act)
    now = time.time()
    live = [m for m in names if _bench.get(m, 0) < now]
    return live or names


def text_candidates() -> list[str]:
    act = _active()
    if act and not _is_free(act):
        return [act]
    names = [m for m in FAST_TEXT if not m.startswith("groq:") or (getattr(config, "GROQ_API_KEY", "") or "").strip()]
    if not (config.GOOGLE_GEMINI_API_KEY or "").strip():
        names = [m for m in names if not m.startswith("gemini")]
    now = time.time()
    live = [m for m in names if _bench.get(m, 0) < now]
    return (live or names) + ([act] if act and act not in names else [])


def _bench_for(name: str, e: Exception):
    s = str(e).lower()
    if any(k in s for k in ("402", "404", "quota", "per-day", "insufficient")):
        _bench[name] = time.time() + 1800
    elif any(k in s for k in ("429", "503", "overloaded", "high demand", "unavailable")):
        _bench[name] = time.time() + 60


async def _call(name: str, messages: list, max_tokens: int, json_mode: bool, timeout: float) -> str:
    brain = await asyncio.to_thread(_brain)
    client, api_model = brain._get_client_and_model(name)
    kw = {"model": api_model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.2}
    low = api_model.lower()
    if low.startswith("gemini-2.5-flash") and "lite" not in low or low.startswith("gemini-flash-latest"):
        kw["reasoning_effort"] = "none"               # thinking off: a pointing answer must be quick
    elif low.startswith("gemini-3"):
        kw["reasoning_effort"] = "low"
    if json_mode and (low.startswith("gemini") or "gpt" in low):
        kw["response_format"] = {"type": "json_object"}
    resp = await asyncio.wait_for(client.chat.completions.create(**kw), timeout=timeout)
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError(f"{name} sent an empty reply")
    from core.biz.llm import strip_think
    return strip_think(text)


async def _race(names: list[str], messages: list, max_tokens: int, json_mode: bool, timeout: float,
                parse=None, width: int = 2):
    """Start `width` models; whenever one fails, or nobody has answered for `stagger` seconds,
    start the next. The first answer that parses wins. `timeout` bounds the whole race, so a
    stuck model never costs more than the stagger."""
    errors = []
    queue = list(names)
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    stagger = max(4.0, min(9.0, timeout / 4))
    tasks: dict = {}

    def launch():
        n = queue.pop(0)
        left = max(1.0, end - loop.time())
        tasks[asyncio.create_task(_call(n, messages, max_tokens, json_mode, left))] = n

    try:
        for _ in range(min(width, len(queue))):
            launch()
        while tasks:
            left = end - loop.time()
            if left <= 0:
                break
            done, _ = await asyncio.wait(tasks, timeout=min(stagger, left) if queue else left,
                                         return_when=asyncio.FIRST_COMPLETED)
            if not done:
                if queue:
                    log.info("[PET] %s slow, also asking %s", ", ".join(tasks.values()), queue[0])
                    launch()
                continue
            for t in done:
                n = tasks.pop(t)
                try:
                    raw = t.result()
                    out = parse(raw) if parse else raw
                    log.info("[PET] %s answered", n)
                    return out
                except Exception as e:
                    errors.append(f"{n}: {str(e)[:140]}")
                    log.info("[PET] %s failed: %s", n, str(e)[:160])
                    _bench_for(n, e)
                    if queue:
                        launch()
    finally:
        for t in tasks:
            t.cancel()
    raise RuntimeError("No AI model could answer in time. " + " | ".join(errors[-3:]))


def _parse_json(raw: str):
    out = extract_json(raw)
    if isinstance(out, list) and out and isinstance(out[0], dict):
        out = out[0]
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return out


async def see(system: str, text: str, images: list[str], *, max_tokens: int = 1500, timeout: float = 30) -> dict:
    """Vision call → JSON object. `images` are data: URLs."""
    content = [{"type": "text", "text": text}] + [{"type": "image_url", "image_url": {"url": u}} for u in images]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    names = vision_candidates()
    width = 1 if len(names) == 1 else 2
    return await _race(names, messages, max_tokens, True, timeout, _parse_json, width)


async def think_json(system: str, text: str, *, max_tokens: int = 3000, timeout: float = 45) -> dict:
    """Text-only call that returns JSON (whiteboard specs and the like)."""
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    names = vision_candidates()          # strong models: the board has to be right, not just quick
    return await _race(names, messages, max_tokens, True, timeout, _parse_json, 1 if len(names) == 1 else 2)


async def fast(system: str, text: str, *, max_tokens: int = 1200, timeout: float = 12) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
    return await _race(text_candidates(), messages, max_tokens, False, timeout, None, 1)
