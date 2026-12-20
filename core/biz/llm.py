"""
Business Builder — model calls for Canto and its helpers.

Same routing as Canto Design and Notebook: the model the user picked in
CantoWork first (a paid pick is never swapped for a free one), then the
brain's self-healing fallback chain. Rate limits and outages are waited out
with backoff instead of failing the task; only "every model is fatally
misconfigured" raises.
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import re
import time

from core.engine import resilience
from utils.jsonx import extract_json
from utils.logger import get_logger

log = get_logger("biz")

_sem: asyncio.Semaphore | None = None


def _brain():
    try:
        from core import web_server
        b = getattr(getattr(web_server, "_orchestrator", None), "brain", None)
        if b is not None:
            return b
    except Exception:
        pass
    from core.cantocode.harness import cantocode
    return cantocode.brain()


def _is_free(name: str) -> bool:
    # "auto" counts here: when its router can't answer (no credits) the free models take over
    return not name or name in ("openrouter/free", "auto") or name.endswith(":free")


# Free models that answer tool calls reliably (probed 2026-11-22). When the
# user is on free models, Canto tries these first — the OpenRouter free pool
# hits its daily cap quickly under an agent's load.
RELIABLE_FREE = ["@cf/google/gemma-4-26b-a4b-it", "glm-4.5-flash", "@cf/openai/gpt-oss-120b",
                 "glm-4.7-flash", "@cf/zai-org/glm-4.7-flash"]

# The model the owner picked for this business (Business Builder's model
# picker). Set by the employee before it works; every call inside inherits it.
_chosen = contextvars.ContextVar("biz_model", default="")


def use_model(name: str):
    _chosen.set(name or "")


def chosen() -> str:
    return _chosen.get()


def model_list() -> list[dict]:
    """Models the owner can pick, with labels; Canto's recommended free ones first."""
    import config
    avail = list(getattr(config, "AVAILABLE_MODELS", []) or [])
    try:
        meta = config.get_model_metadata(avail)
    except Exception:
        meta = {}
    order = [m for m in RELIABLE_FREE if m in avail] + [m for m in avail if m not in RELIABLE_FREE]
    return [{"id": m, "label": (meta.get(m) or {}).get("label") or m, "provider": (meta.get(m) or {}).get("provider") or _provider_of(m),
             "free": m != "auto" and (_is_free(m) or m in RELIABLE_FREE or m.startswith("@cf/") or m.startswith("glm-4.") and m.endswith("flash")),
             "recommended": m in RELIABLE_FREE} for m in order]


def _provider_of(m: str) -> str:
    if m.startswith("@cf/"):
        return "Cloudflare"
    if m.startswith("glm-"):
        return "Z.ai"
    if m.startswith("gemini") or m.startswith("gemma"):
        return "Google"
    if "/" in m:
        return "OpenRouter"
    return ""


# models that hard-failed (no credits, gone, daily cap) sit out for a while
_bench: dict[str, float] = {}


def _bench_for(name: str, err: Exception):
    e = str(err).lower()
    if any(k in e for k in ("402", "404", "410", "deprecated", "insufficient credits", "unavailable for free",
                            "free-models-per-day", "per-day", "quota")):
        _bench[name] = time.time() + 1800
    elif "429" in e or "capacity" in e or "overloaded" in e:
        _bench[name] = time.time() + 90
    elif "empty reply" in e:
        _bench[name] = time.time() + 300


def candidates(prefer: str = "") -> list[str]:
    import config
    brain = _brain()
    prefer = prefer or _chosen.get()
    names = [prefer] if prefer else []
    if prefer and not _is_free(prefer) and prefer not in RELIABLE_FREE and not prefer.startswith("@cf/"):
        return names                                          # the owner's paid pick is never swapped for free models
    active = getattr(brain, "model", "") or ""
    if active and not _is_free(active) and not prefer:
        return names + ([active] if active not in names else [])   # a paid pick is never swapped for free models
    avail = set(getattr(config, "AVAILABLE_MODELS", []) or [])
    for m in RELIABLE_FREE:
        if m in avail and m not in names:
            names.append(m)
    if active and active not in names:
        names.append(active)
    for m in brain._candidate_models():
        if m not in names:
            names.append(m)
    now = time.time()
    live = [m for m in names if _bench.get(m, 0) < now]
    return (live or names)[:8]


def strip_think(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I)
    text = re.sub(r"^.*?</think>", "", text, flags=re.S | re.I)
    if "assistantfinal" in text:
        text = text.split("assistantfinal", 1)[1]
    return text.strip()


async def chat(messages: list, tools: list | None = None, *, max_tokens: int = 4096, temperature: float = 0.4,
               timeout: float = 240, prefer: str = "", on_wait=None, max_waits: int = 30):
    """One model call. Returns the OpenAI-style message (content / tool_calls)."""
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(4)
    brain = await asyncio.to_thread(_brain)   # the first call builds the model client (slow, blocking): keep the server responsive
    attempt = 0
    while True:
        errors = []
        for name in candidates(prefer):
            try:
                client, api_model = brain._get_client_and_model(name)
                kw = {"model": api_model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
                if tools:
                    kw["tools"] = tools
                    kw["tool_choice"] = "auto"
                async with _sem:
                    resp = await asyncio.wait_for(client.chat.completions.create(**kw), timeout=timeout)
                m = resp.choices[0].message
                if not (m.content or "").strip() and not m.tool_calls:
                    raise RuntimeError(f"{name} sent an empty reply")
                return m
            except asyncio.CancelledError:
                raise
            except Exception as e:
                errors.append(e)
                _bench_for(name, e)
                log.warning("[BIZ] model %s failed: %s", name, str(e)[:160])
        last = errors[-1] if errors else RuntimeError("no AI model is set up")
        if (errors and all(resilience.classify(e) == "fatal" for e in errors)) or attempt >= max_waits:
            raise RuntimeError(f"No AI model could answer ({resilience.short_reason(last)}). "
                               "Check Settings › Providers in CantoWork.")
        delay = resilience.backoff(attempt, last)
        if on_wait:
            try:
                on_wait(resilience.short_reason(last), delay)
            except Exception:
                pass
        await resilience.wait_out(delay, key="biz")
        attempt += 1


async def text(prompt: str, *, system: str = "", max_tokens: int = 2000, temperature: float = 0.5) -> str:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    m = await chat(msgs, max_tokens=max_tokens, temperature=temperature)
    return strip_think(m.content or "")


async def json_call(prompt: str, *, system: str = "", max_tokens: int = 3000, temperature: float = 0.3):
    """Ask for JSON and parse it leniently; one repair round if the reply isn't JSON."""
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    for _ in range(2):
        m = await chat(msgs, max_tokens=max_tokens, temperature=temperature)
        raw = strip_think(m.content or "")
        try:
            return extract_json(raw)
        except Exception:
            msgs = msgs + [{"role": "assistant", "content": raw},
                           {"role": "user", "content": "Reply with ONLY the JSON, nothing else."}]
    raise RuntimeError("the model didn't return JSON")


def args_of(tool_call) -> dict:
    try:
        a = json.loads(tool_call.function.arguments or "{}")
        return a if isinstance(a, dict) else {}
    except Exception:
        try:
            a = extract_json(tool_call.function.arguments or "")
            return a if isinstance(a, dict) else {}
        except Exception:
            return {}
