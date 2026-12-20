"""Model calls for Canto Notebook over the CantoWork model pool.

Same routing as Canto Design: the chosen model first, then the brain's
self-healing fallback chain. Rate limits and outages are waited out a few
times before giving up (a notebook action is interactive, so we don't wait
for hours like the long-running agents do).
"""

from __future__ import annotations

import asyncio
import json
import re

from core.engine import resilience
from utils.logger import get_logger

log = get_logger("notebook")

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


def strip_think(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I)
    return re.sub(r"^.*?</think>", "", text, flags=re.S | re.I).strip()


# When CantoWork runs on the free auto-router, these answer notebook prompts
# most reliably (clean JSON, no leaked reasoning). A model the user picked
# themselves — e.g. a paid frontier model — always goes first instead.
RELIABLE_FREE = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]


def _is_free(name: str) -> bool:
    return name in ("openrouter/free", "auto") or name.endswith(":free") or not name   # auto: free models back it up


def _candidates(prefer: str = "") -> list[str]:
    import config
    brain = _brain()
    chain = brain._candidate_models()
    names = [prefer] if prefer else []
    active = getattr(brain, "model", "") or ""
    if not _is_free(active):
        names.append(active)
    else:
        avail = set(getattr(config, "AVAILABLE_MODELS", []) or [])
        names += [m for m in RELIABLE_FREE if m in avail]
    for m in chain:
        if m not in names and len(names) < 6:
            names.append(m)
    return names


_LEAK = re.compile(r"^\s*(we need|we must|we should|we have to|the user (asks|wants|is asking|said|requests)|let'?s (think|parse|craft|analy[sz]e)|"
                   r"i need to|okay,? so|alright,? (so|let)|first,? i|so the user|my task)\b", re.I)


class ReasoningLeak(RuntimeError):
    pass


def _check_leak(text: str):
    if "assistantfinal" in text:
        return
    if _LEAK.match(text[:80]):
        raise ReasoningLeak("the model wrote its private reasoning into the answer")


def _clean_final(text: str) -> str:
    if "assistantfinal" in text:          # harmony-format leak: keep only the final channel
        text = text.split("assistantfinal", 1)[1]
    return text.strip()


async def complete(messages: list, *, max_tokens: int = 4000, temperature: float = 0.4,
                   on_token=None, timeout: float = 240, prefer: str = "", max_waits: int = 4) -> str:
    """One answer. With on_token(text_so_far) the reply is streamed."""
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(4)
    brain = _brain()
    attempt = 0
    while True:
        errors = []
        for name in _candidates(prefer):
            try:
                client, api_model = brain._get_client_and_model(name)
                kw = {"model": api_model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
                async with _sem:
                    if on_token is None:
                        resp = await asyncio.wait_for(client.chat.completions.create(**kw), timeout=timeout)
                        text = strip_think(resp.choices[0].message.content or "")
                        _check_leak(text)
                    else:
                        text = await asyncio.wait_for(_stream(client, kw, on_token), timeout=timeout)
                text = _clean_final(text)
                if not text.strip():
                    raise RuntimeError(f"{name} sent an empty reply")
                return text
            except asyncio.CancelledError:
                raise
            except Exception as e:
                errors.append(e)
                log.warning("[NOTEBOOK] model %s failed: %s", name, str(e)[:160])
        last = errors[-1] if errors else RuntimeError("no model is set up")
        if (errors and all(resilience.classify(e) == "fatal" for e in errors)) or attempt >= max_waits:
            raise RuntimeError(f"No AI model could answer right now ({resilience.short_reason(last)}). "
                               "Check Settings › Providers, or try again in a minute.")
        await resilience.wait_out(resilience.backoff(attempt, last), key="notebook")
        attempt += 1


async def _stream(client, kw: dict, on_token) -> str:
    stream = await client.chat.completions.create(**kw, stream=True)
    out, think = [], False
    async for chunk in stream:
        if not chunk.choices:
            continue
        piece = getattr(chunk.choices[0].delta, "content", None) or ""
        if not piece:
            continue
        out.append(piece)
        text = "".join(out)
        if "<think>" in text and "</think>" not in text:
            think = True
            continue
        if think and "</think>" in text:
            think = False
        visible = strip_think(text)
        if len(visible) >= 40 or (visible and len(out) > 30):
            _check_leak(visible)          # fail fast → the next model takes over
        if len(visible) >= 40:
            try:
                r = on_token(visible)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                pass
    return strip_think("".join(out))


def parse_json(text: str):
    """The first JSON object/array in a model reply (tolerates fences, prose, trailing commas)."""
    t = strip_think(text or "")
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t.strip(), flags=re.M)
    starts = [i for i in (t.find("{"), t.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON in the reply")
    start = min(starts)
    opener = t[start]
    closer = "}" if opener == "{" else "]"
    depth, in_str, esc_ = 0, False, False
    end = -1
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc_:
                esc_ = False
            elif ch == "\\":
                esc_ = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth == 0:
                end = i
                break
    chunk = t[start:end + 1] if end > 0 else t[start:] + closer
    chunk = re.sub(r",\s*([}\]])", r"\1", chunk)
    try:
        return json.loads(chunk)
    except json.JSONDecodeError:
        # unescaped newlines inside strings are the usual culprit
        return json.loads(re.sub(r"(?<!\\)\n", " ", chunk))


async def complete_json(prompt: str, *, system: str = "", max_tokens: int = 6000, temperature: float = 0.4,
                        check=None):
    """Ask for JSON; one repair round if the reply doesn't parse or fails check(data) -> error text."""
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    last_err = ""
    for _ in range(3):
        text = await complete(msgs, max_tokens=max_tokens, temperature=temperature)
        try:
            data = parse_json(text)
            problem = check(data) if check else ""
            if not problem:
                return data
            last_err = problem
        except Exception as e:
            last_err = f"it wasn't valid JSON ({e})"
        msgs = msgs + [{"role": "assistant", "content": text[:6000]},
                       {"role": "user", "content": f"That didn't work: {last_err}. Reply again with ONLY the corrected "
                                                   "JSON, no prose and no code fences."}]
    raise RuntimeError(f"The AI model didn't return usable content ({last_err}).")
