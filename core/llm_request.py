"""
CantoWork — building the messages for one model request

Two things every agent loop here needs, kept in one place:

1. A turn-context block. Facts that change from turn to turn or step to step
   (the time, memory hits for this request, the open task's progress, the
   turn budget, uploaded files) used to live inside the system prompt, so the
   system prompt was different on every request and no provider could reuse
   its prompt cache. They now ride at the END of the request, appended to a
   copy of the last message (never stored in the history). The system prompt
   and the whole history before the newest message stay byte-identical, which
   is what prompt caching (automatic on OpenAI, DeepSeek, Gemini; explicit on
   Anthropic) needs. Pattern from goose's "MOIM" turn context.

2. Anthropic cache breakpoints. Claude models only cache what is marked with
   `cache_control`. We mark the system prompt and the newest message (before
   the turn-context part), so each request reads the cache written by the
   previous one. Providers that reject the field are remembered and get the
   plain request (core/brain.py, core/cantocode/agent.py).
"""
from __future__ import annotations

import copy

CONTEXT_OPEN = "<turn-context>"
CONTEXT_CLOSE = "</turn-context>"

# Told once in the (stable) system prompt.
CONTEXT_RULE = (
    "--- TURN CONTEXT ---\n"
    "The newest message of each request ends with a <turn-context> block written by CantoWork, not by the "
    "user: the current time, memory that matches this request, the open task's progress and, during long "
    "tasks, a <turn-budget>. Use it to stay oriented; only the latest block is current. When the turn budget "
    "runs low, explore less, batch the calls you still need, make reasonable assumptions and finish the task.\n"
)

_EPHEMERAL = {"type": "ephemeral"}


def wants_cache_control(api_model: str) -> bool:
    """Claude models need explicit cache breakpoints; everyone else caches
    stable prefixes automatically (or not at all) and may reject the field."""
    m = (api_model or "").lower()
    return "claude" in m or m.startswith("anthropic/")


def context_block(lines: list[str]) -> str:
    body = "\n".join(line for line in lines if line and line.strip())
    return f"{CONTEXT_OPEN}\n{body}\n{CONTEXT_CLOSE}" if body else ""


def budget_line(step: int, limit: int, hard: int | None = None) -> str:
    """`<turn-budget>` text. `limit` is the next checkpoint, `hard` the real
    ceiling when the checkpoint can be passed (long tasks)."""
    if step <= 0 or limit <= 0:
        return ""
    ceiling = hard if hard and hard > limit else limit
    left = max(0, ceiling - step)
    note = ""
    if ceiling - step <= max(3, ceiling // 6):
        note = " — running low: finish the essential steps and wrap up"
    return f"<turn-budget>tool round {step} of at most {ceiling} ({left} left){note}</turn-budget>"


def _parts(content) -> list[dict]:
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return copy.deepcopy(list(content))


def build(messages: list[dict], context: str = "", cache: bool = False) -> list[dict]:
    """A request-ready copy of `messages`: `context` appended to the last
    message, and (cache=True) Anthropic cache breakpoints on the system prompt
    and on the newest message. The input list and its dicts are not changed."""
    msgs = list(messages)
    if not msgs:
        return msgs
    if context:
        last = dict(msgs[-1])
        if last.get("role") == "assistant":
            # only happens when continuing a cut-off reply: the context goes
            # in its own message after it
            msgs.append({"role": "user", "content": context})
        else:
            if cache and wants_cache_control_marker(last):
                parts = _parts(last.get("content"))
                if parts:
                    parts[-1] = {**parts[-1], "cache_control": _EPHEMERAL}
                last["content"] = parts + [{"type": "text", "text": context}]
            else:
                c = last.get("content")
                if isinstance(c, list):
                    last["content"] = _parts(c) + [{"type": "text", "text": context}]
                else:
                    last["content"] = (f"{c}\n\n{context}" if c else context)
            msgs[-1] = last
    elif cache and wants_cache_control_marker(msgs[-1]):
        last = dict(msgs[-1])
        parts = _parts(last.get("content"))
        if parts:
            parts[-1] = {**parts[-1], "cache_control": _EPHEMERAL}
            last["content"] = parts
            msgs[-1] = last
    if cache and msgs[0].get("role") == "system":
        first = dict(msgs[0])
        parts = _parts(first.get("content"))
        if parts:
            parts[-1] = {**parts[-1], "cache_control": _EPHEMERAL}
            first["content"] = parts
            msgs[0] = first
    return msgs


def wants_cache_control_marker(msg: dict) -> bool:
    """Only text-bearing user / tool / system messages carry a breakpoint."""
    return msg.get("role") in ("user", "tool", "system") and bool(msg.get("content"))


def strip_context(text: str) -> str:
    """Remove a turn-context block from text (for logs, summaries, exports)."""
    if not text or CONTEXT_OPEN not in text:
        return text
    head, _, rest = text.partition(CONTEXT_OPEN)
    _, _, tail = rest.partition(CONTEXT_CLOSE)
    return (head.rstrip() + tail).strip()
