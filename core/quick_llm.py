"""
CantoWork — short helper model calls (checks, summaries, routing, judging)

Stuck checks, context summaries, the complexity router and the goal judge
each need one short, tool-less model call that must not disturb the turn in
progress. They go through here:

  * a fast model first (config FAST_MODEL, else the Groq voice model when a
    Groq key is set), then the brain's usual chain;
  * the call goes through brain._create_completion, so every provider quirk,
    the effort fallbacks and the usage ledger (core/usage.py) apply;
  * it never touches the chat history or the per-turn model choice.

`ask()` returns "" when no model answered; callers treat that as "no
verdict" and carry on.
"""
from __future__ import annotations

import asyncio
import json
import os
import re

import config
from utils.logger import get_logger

log = get_logger(__name__)


def fast_model() -> str:
    """The model used for quick checks, or "" to use the brain's chain."""
    m = (os.getenv("FAST_MODEL") or getattr(config, "FAST_MODEL", "") or "").strip()
    if m:
        return m
    groq_key = os.getenv("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "")
    voice = getattr(config, "VOICE_BRAIN_MODEL", "")
    if groq_key and voice:
        return voice
    return ""


async def ask(brain, messages: list[dict], max_tokens: int = 800, prefer_fast: bool = True,
              timeout: float = 60.0, model: str | None = None) -> str:
    """One tool-less completion; the text of the first model that answers."""
    from core.brain import clean_thinking_tags
    cands: list[str] = []
    if model:
        cands.append(model)
    fast = fast_model() if prefer_fast else ""
    if fast and fast not in cands:
        cands.append(fast)
    try:
        for m in brain._candidate_models():
            if m and m not in cands:
                cands.append(m)
    except Exception:
        pass
    for m in cands[:4]:
        try:
            resp = await asyncio.wait_for(
                brain._create_completion(m, messages, stream=False, use_tools=False,
                                         max_tokens=max_tokens, temperature=0.1),
                timeout)
            text = clean_thinking_tags((resp.choices[0].message.content or "") if resp.choices else "")
            if text.strip():
                return text.strip()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.debug("quick check on %s failed: %s", m, str(e)[:160])
    return ""


def parse_json(text: str) -> dict:
    """The first JSON object in `text` (models wrap it in prose or fences)."""
    if not text:
        return {}
    t = re.sub(r"```(?:json)?", "", text)
    start = t.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(t)):
            if t[i] == "{":
                depth += 1
            elif t[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        val = json.loads(t[start:i + 1])
                        if isinstance(val, dict):
                            return val
                    except Exception:
                        break
        start = t.find("{", start + 1)
    return {}


def transcript(messages: list[dict], tool_clip: int = 1500, text_clip: int = 4000, limit: int = 60_000) -> str:
    """A plain-text rendering of chat messages for a helper model to read
    (tool output clipped; the newest part kept when it's too long)."""
    from core.llm_request import strip_context
    out = []
    for m in messages:
        role = m.get("role")
        c = m.get("content")
        if isinstance(c, list):
            c = " ".join(p.get("text", "") for p in c if isinstance(p, dict))
        c = strip_context(str(c or ""))
        if role == "tool":
            out.append(f"[tool result: {m.get('name') or ''}] {c[:tool_clip]}")
        elif role == "assistant" and m.get("tool_calls"):
            calls = "; ".join(f"{(tc.get('function') or {}).get('name')}"
                              f"({str((tc.get('function') or {}).get('arguments'))[:300]})"
                              for tc in m["tool_calls"])
            out.append(f"[assistant → tools] {c[:600]} {calls}".strip())
        elif role == "system":
            # only summaries of older messages; the system prompt and notes are noise here
            if c.startswith("--- EARLIER IN THIS CHAT"):
                out.append(f"[earlier summary] {c[:text_clip * 2]}")
        else:
            out.append(f"[{role}] {c[:text_clip]}")
    text = "\n".join(x for x in out if x)
    return text if len(text) <= limit else "…" + text[-limit:]
