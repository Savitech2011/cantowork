"""
CantoWork Engine — staying alive through long jobs

Agents that work for hours (or days) hit the same walls over and over: free
models run out of quota, providers rate-limit or go down for a few minutes,
the laptop wants to go to sleep. None of those should end the task.

  classify(e)      is a model error worth waiting out (rate limit, quota,
                   overload, network) or a real failure (bad key, bad request)?
  backoff(n, e)    how long to wait before the next try: the provider's
                   Retry-After when it sends one, else 20s growing to 15 min
  wait_out(...)    sleep that long, reporting a countdown, wakeable early by
                   retry_now() (the "Retry now" button)
  keep_awake(on)   stop Windows from sleeping while agents are working
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Awaitable, Callable

from utils.logger import get_logger

log = get_logger(__name__)

SCHEDULE = [20, 45, 90, 180, 300, 600, 900]     # seconds between rounds of retries
MAX_WAIT = 900

_TRANSIENT = re.compile(
    r"429|rate.?limit|too many requests|quota|per.?day|per.?minute|credits|402|"
    r"overload|capacity|busy|temporarily|unavailable|503|502|500|504|529|"
    r"timeout|timed out|connection|connect error|network|reset by peer|eof|"
    r"empty (reply|response)|no endpoints|upstream", re.I)
_FATAL = re.compile(r"401|403|invalid api key|api key|unauthori[sz]ed|forbidden|"
                    r"context length|maximum context|too long", re.I)


def classify(e: BaseException | str | None) -> str:
    """'transient' (wait and retry) or 'fatal' (stop and tell the user)."""
    if e is None:
        return "transient"
    status = getattr(e, "status_code", None)
    if status in (408, 409, 425, 429, 500, 502, 503, 504, 529, 402):
        return "transient"
    if status in (401, 403):
        return "fatal"
    text = str(e)
    if _FATAL.search(text) and not re.search(r"429|rate.?limit", text, re.I):
        return "fatal"
    if _TRANSIENT.search(text) or isinstance(e, (asyncio.TimeoutError, ConnectionError, OSError)):
        return "transient"
    # Unknown errors from a whole chain of models are most often an outage.
    return "transient"


def retry_after(e: BaseException | None) -> float | None:
    """Seconds the provider asked us to wait, when it said so."""
    resp = getattr(e, "response", None)
    headers = getattr(resp, "headers", None) or {}
    for key in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset"):
        try:
            val = headers.get(key)
        except Exception:
            val = None
        if not val:
            continue
        try:
            secs = float(val)
            if secs > 1e9:                     # an epoch (ms or s), not a delay
                secs = secs / 1000 if secs > 1e12 else secs
                secs = secs - time.time()
            return max(1.0, min(secs, MAX_WAIT))
        except (TypeError, ValueError):
            continue
    m = re.search(r"(?:retry|try again) (?:in|after) (\d+(?:\.\d+)?)\s*(s|sec|seconds|m|min|minutes)\b",
                  str(e or ""), re.I)
    if m:
        secs = float(m.group(1)) * (60 if m.group(2).lower().startswith("m") else 1)
        return max(1.0, min(secs, MAX_WAIT))
    return None


def backoff(attempt: int, e: BaseException | None = None) -> float:
    asked = retry_after(e)
    if asked:
        return asked
    return float(SCHEDULE[min(max(attempt, 0), len(SCHEDULE) - 1)])


def short_reason(e: BaseException | str | None) -> str:
    text = str(e or "")
    if re.search(r"429|rate.?limit|too many", text, re.I):
        return "The models are rate-limited"
    if re.search(r"quota|per.?day|credits|402", text, re.I):
        return "The free model quota is used up for now"
    if re.search(r"timeout|timed out|connection|network|eof|reset", text, re.I):
        return "The connection to the model provider dropped"
    return "The model providers are busy"


# ── waiting that the user can cut short ──────────────────────────────────
_wake: dict[str, asyncio.Event] = {}


def retry_now(key: str = "") -> bool:
    """Wake a wait_out() early. Empty key wakes every waiter."""
    hit = False
    for k, ev in list(_wake.items()):
        if not key or k == key:
            ev.set()
            hit = True
    return hit


async def wait_out(seconds: float, key: str = "",
                   on_tick: Callable[[float], Awaitable[None] | None] | None = None,
                   tick: float = 5.0) -> None:
    """Sleep `seconds`, calling on_tick(remaining) now and then. Returns early
    when retry_now(key) is called. Cancellation (Stop) passes straight through."""
    ev = asyncio.Event()
    if key:
        _wake[key] = ev
    end = time.monotonic() + max(0.0, seconds)
    try:
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            if on_tick:
                res = on_tick(left)
                if asyncio.iscoroutine(res):
                    await res
            try:
                await asyncio.wait_for(ev.wait(), timeout=min(tick, left))
                return
            except asyncio.TimeoutError:
                continue
    finally:
        if key and _wake.get(key) is ev:
            _wake.pop(key, None)


# ── keep the computer awake while agents work ─────────────────────────────
_awake_holders: set[str] = set()


def keep_awake(holder: str, on: bool):
    """Ask Windows not to sleep while at least one holder is working. The
    display may still turn off; only system sleep is blocked."""
    if on:
        _awake_holders.add(holder)
    else:
        _awake_holders.discard(holder)
    try:
        from utils.osutil import keep_awake as _os_keep_awake   # Windows API / macOS caffeinate
        _os_keep_awake(bool(_awake_holders))
    except Exception as e:      # never let this break a turn
        log.debug("keep_awake failed: %s", e)
