"""
Hedged model requests — the cure for free-model tail latency.

Measured 2026-10-20 with the real brain prompt + 56 tools: the same request
to `openrouter/free` started answering after 1.8s, 6.4s or 33s depending on
which free model the router picked, and a stuck provider could hold a turn
for minutes before the fallback chain moved on. Waiting on one model at a
time made the slowest pick the user's experience.

hedged_race() starts the first candidate; if it has not produced a result
within `hedge_after` seconds it ALSO starts the next one (up to
`max_parallel` in flight), and the first success wins — the losers are
cancelled. A candidate that fails starts the next one immediately, so dead
models cost milliseconds, not timeouts.
"""

import asyncio
import time
from typing import Any, Awaitable, Callable, Iterable

from utils.logger import get_logger

log = get_logger(__name__)


class AllCandidatesFailed(Exception):
    def __init__(self, errors: dict, last: Exception | None):
        self.errors = errors
        self.last = last
        super().__init__(str(last) if last else "no models to try")


async def hedged_race(cands: Iterable[str],
                      opener: Callable[[str], Awaitable[Any]],
                      hedge_after: float,
                      max_parallel: int = 3,
                      discard: Callable[[Any], Awaitable[None]] | None = None,
                      on_error: Callable[[str, Exception], None] | None = None,
                      started: dict | None = None):
    """Return (winning_candidate, result, errors_by_candidate).

    `opener(candidate)` must raise on failure and clean up after itself when
    cancelled. `discard(result)` releases a result that finished but lost
    (e.g. closes a stream). `started`, if given, is filled with each launched
    candidate's time.monotonic() start, for latency bookkeeping.
    Raises AllCandidatesFailed when nothing worked."""
    cands = list(cands)
    if not cands:
        raise AllCandidatesFailed({}, None)
    errors: dict[str, Exception] = {}
    tasks: dict[asyncio.Future, str] = {}
    nxt = 0
    last_err: Exception | None = None

    def launch():
        nonlocal nxt
        c = cands[nxt]
        nxt += 1
        if started is not None:
            started[c] = time.monotonic()
        tasks[asyncio.ensure_future(opener(c))] = c

    launch()
    try:
        while tasks:
            # hedge_after=None: no racing on time, only move on when a model fails
            can_hedge = hedge_after is not None and nxt < len(cands) and len(tasks) < max_parallel
            done, _ = await asyncio.wait(list(tasks), timeout=hedge_after if can_hedge else None,
                                         return_when=asyncio.FIRST_COMPLETED)
            if not done:
                log.info("No reply from %s after %gs — also trying %s.",
                         ", ".join(tasks.values()), hedge_after, cands[nxt])
                launch()
                continue
            winner = None
            for t in done:
                c = tasks.pop(t)
                if t.cancelled():
                    continue
                exc = t.exception()
                if exc is not None:
                    errors[c] = last_err = exc
                    if on_error:
                        on_error(c, exc)
                    log.warning("Model '%s' failed (%s).", c, str(exc)[:160])
                    continue
                if winner is None:
                    winner = (c, t.result())
                elif discard:
                    await discard(t.result())
            if winner:
                return winner[0], winner[1], errors
            # a failure frees its slot straight away — no waiting for the hedge timer
            if nxt < len(cands) and len(tasks) < max_parallel:
                launch()
        raise AllCandidatesFailed(errors, last_err)
    finally:
        if tasks:
            for t in tasks:
                t.cancel()
            results = await asyncio.gather(*tasks, return_exceptions=True)
            if discard:
                for r in results:
                    if not isinstance(r, BaseException):
                        try:
                            await discard(r)
                        except Exception:
                            pass
