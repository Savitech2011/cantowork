"""
Groq fast lane for computer control (core/live/engine.py).

Groq's Qwen answers a computer-control step in ~0.5-1 s (free Gemini: 3-13 s), but the free
tier allows only ~7,000 input tokens a minute — 1-2 steps. So each step goes to Groq first
only when it fits in what's left of this minute's allowance; otherwise straight to Gemini, with
no failed request in between.

What's left comes from Groq's own answer headers (x-ratelimit-remaining-tokens and the reset
time), so other Groq use in the app (voice replies, the pet) is counted too. A 429 blocks the
lane until the time Groq names. Between answers a local estimate keeps track.
"""

from __future__ import annotations

import re
import threading
import time

import config

_lock = threading.Lock()
_state = {"remaining": None, "reset_at": 0.0, "blocked_until": 0.0, "spent": []}   # spent: [(t, tokens)]


def model() -> str:
    return str(getattr(config, "LIVE_GROQ_MODEL", "") or "groq:qwen/qwen3.8-27b")


def enabled() -> bool:
    if not getattr(config, "LIVE_GROQ_FIRST", True):
        return False
    import os
    return bool((os.environ.get("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "") or "").strip())


def per_minute() -> int:
    return int(getattr(config, "LIVE_GROQ_TPM", 7000) or 7000)


def estimate(messages: list) -> int:
    """Input tokens of a request: text ≈ chars/3.6, each picture ≈ 800 (Groq counted 791 for a
    1280-px screenshot plus a line of text)."""
    chars, pics = 0, 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            chars += len(c)
        elif isinstance(c, list):
            for p in c:
                if isinstance(p, dict) and p.get("type") == "text":
                    chars += len(p.get("text") or "")
                elif isinstance(p, dict) and p.get("type") == "image_url":
                    pics += 1
    return int(chars / 3.6) + 800 * pics + 40


def _left(now: float) -> int:
    """Tokens left this minute: Groq's last report minus what we've sent since, else our own count."""
    spent = [(t, n) for t, n in _state["spent"] if now - t < 60]
    _state["spent"] = spent
    own = per_minute() - sum(n for _, n in spent)        # the input-tokens-a-minute cap (7,000 free)
    rem = _state["remaining"]
    if rem is not None and now < _state["reset_at"]:
        since = sum(n for t, n in spent if t > _state.get("reported_at", 0))
        return min(own, rem - since)                      # Groq's report also counts other Groq use
    return own


def fits(tokens: int) -> bool:
    """True when a request this big can go to Groq now without hitting its limit."""
    if not enabled():
        return False
    now = time.time()
    with _lock:
        if now < _state["blocked_until"]:
            return False
        return tokens + 300 <= _left(now)          # 300: room for the estimate being a little low


def sent(tokens: int):
    with _lock:
        _state["spent"].append((time.time(), tokens))


def _secs(v) -> float:
    """Groq reset values look like '7.66s', '1m2.5s' or '120ms'."""
    s = str(v or "").strip()
    if not s:
        return 0.0
    total = 0.0
    for num, unit in re.findall(r"([\d.]+)(ms|m|s|h)", s):
        x = float(num)
        total += x / 1000 if unit == "ms" else x * 60 if unit == "m" else x * 3600 if unit == "h" else x
    return total


def report(headers) -> None:
    """Groq's answer headers: what's left this minute and when it refills."""
    try:
        rem = headers.get("x-ratelimit-remaining-tokens")
        if rem is None:
            return
        now = time.time()
        with _lock:
            _state["remaining"] = int(float(rem))
            _state["reset_at"] = now + max(1.0, _secs(headers.get("x-ratelimit-reset-tokens")) or 60.0)
            _state["reported_at"] = now
    except Exception:
        pass


def limited(error_text: str) -> None:
    """A 429 from Groq: keep off it until the time it names (else 20 s)."""
    m = re.search(r"try again in ([\dms.]+)", str(error_text or ""))
    wait = _secs(m.group(1)) if m else 20.0
    with _lock:
        _state["blocked_until"] = time.time() + max(2.0, min(wait, 90.0))
