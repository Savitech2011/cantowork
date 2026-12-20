"""Handoff brief: what the agent needs to carry on an imported conversation.

Built from the *whole* history (not just the last turns the brain replays),
only when the user opens or continues that chat — never for every chat at
import time. Long histories are summarised in parts first (map), then the
parts are combined into one brief (reduce).
"""

from __future__ import annotations

import asyncio
import time

from core import chat_store
from utils.logger import get_logger

log = get_logger("chat_import")

_PART_CHARS = 40000          # transcript characters per summarising call
_MAX_PARTS = 12              # beyond this, older messages are squeezed harder first
_locks: dict[str, asyncio.Lock] = {}

_BRIEF_PROMPT = """You are preparing a handoff so a different AI assistant can continue this conversation exactly where it left off. The conversation took place in {app}.

Write the brief in this structure, in English unless the conversation is clearly in another language (then use that language). Use short bullet points. Leave a section out if there is nothing for it. Be concrete: names, numbers, versions, file names, links, decisions. No preamble.

Goal: what the user is trying to get done overall.
Decided so far: choices, facts and answers that were settled.
Where it stands now: the latest state of the work and the last thing the user asked for.
Open questions and next steps: what is unfinished or was about to happen next.
About the user: preferences, constraints and style they asked for (tone, format, tools, budget, deadlines).
Key material: important names, files, links, code or numbers worth keeping.

{body}"""

_PART_PROMPT = """Below is part {i} of {n} of a conversation between a user and an AI assistant ({app}). Write compact notes on it for a later summary: what the user wanted, what was decided or produced (keep names, numbers, file names, links, code identifiers), and what was left open. Bullet points, no preamble.

{text}"""


def _transcript(msgs: list[dict], per_msg: int) -> str:
    lines = []
    for m in msgs:
        role = m.get("role")
        kind = m.get("kind", "text")
        text = str(m.get("content") or "")
        if kind == "tool":
            out = ((m.get("meta") or {}).get("tool") or {}).get("output") or ""
            lines.append(f"[tool] {text}" + (f": {out[:300]}" if out else ""))
            continue
        if kind != "text" or not text:
            continue
        if len(text) > per_msg:
            text = text[:per_msg] + " …"
        lines.append(f"{'User' if role == 'user' else 'Assistant'}: {text}")
    return "\n\n".join(lines)


def _parts(text: str) -> list[str]:
    out, cur, size = [], [], 0
    for block in text.split("\n\n"):
        if size + len(block) > _PART_CHARS and cur:
            out.append("\n\n".join(cur))
            cur, size = [], 0
        cur.append(block[:_PART_CHARS])
        size += len(block) + 2
    if cur:
        out.append("\n\n".join(cur))
    return out


async def build(chat_id: str, *, force: bool = False) -> dict | None:
    """Make (or return the saved) brief for an imported chat."""
    chat = chat_store.get_chat(chat_id)
    imp = (chat or {}).get("imported")
    if not imp:
        return None
    lock = _locks.setdefault(chat_id, asyncio.Lock())
    async with lock:
        chat = chat_store.get_chat(chat_id) or {}
        imp = chat.get("imported") or {}
        # only the imported part needs summarising; later CantoWork turns are replayed as they are
        history = [m for m in await asyncio.to_thread(chat_store.full_history, chat_id)
                   if (m.get("meta") or {}).get("imp")]
        have = imp.get("handoff") or {}
        if have.get("text") and have.get("count") == len(history) and not force:
            return have
        brief = await summarize(history, imp.get("name") or "another app")
        if not brief:
            return None
        out = {"text": brief, "at": time.time(), "count": len(history)}
        chat_store.set_handoff(chat_id, out)
        return out


_CODING_EXTRA = """
This was a coding session with an AI coding agent. Also cover, where the conversation shows them: the project and stack,
files created or changed and why, commands that were run and whether they worked (tests, builds), errors still open,
and the exact next step the agent was on."""


async def summarize(history: list[dict], app: str, coding: bool = False) -> str:
    """The handoff brief for a list of messages (chat_store shape: role, kind, content, meta)."""
    from core.notebook import llm
    text = _transcript(history, 4000)
    parts = _parts(text)
    if len(parts) > _MAX_PARTS:                # very long: squeeze each message harder
        text = _transcript(history, 700)
        parts = _parts(text)
        if len(parts) > _MAX_PARTS:            # still long: keep the start and the most recent parts
            parts = parts[:2] + parts[-(_MAX_PARTS - 2):]
    t0 = time.time()
    if len(parts) <= 1:
        body = "Conversation:\n\n" + text
    else:
        notes = await asyncio.gather(*[
            llm.complete([{"role": "user", "content": _PART_PROMPT.format(i=i + 1, n=len(parts), app=app, text=p)}],
                         max_tokens=1200, temperature=0.2, max_waits=2)
            for i, p in enumerate(parts)])
        body = ("Notes on the conversation, in order:\n\n"
                + "\n\n".join(f"Part {i + 1}:\n{n}" for i, n in enumerate(notes))
                + "\n\nThe last messages, word for word:\n\n" + _transcript(history[-6:], 3000))
    prompt = _BRIEF_PROMPT.format(app=app, body=body)
    if coding:
        prompt = prompt.replace("\n\n" + body, _CODING_EXTRA + "\n\n" + body, 1)
    brief = await llm.complete([{"role": "user", "content": prompt}], max_tokens=1500, temperature=0.2, max_waits=2)
    brief = llm.strip_think(brief).strip()
    log.info("[IMPORT] handoff brief: %d messages, %d parts, %.1fs", len(history), len(parts), time.time() - t0)
    return brief


async def brief_thread(th: dict) -> str:
    """Handoff note for an imported CantoCode thread (its summary is best effort)."""
    from . import threads
    imp = th.get("imported") or {}
    brief = ""
    try:
        brief = await asyncio.wait_for(summarize(threads.transcript_messages(th), imp.get("name") or "another agent",
                                                 coding=True), timeout=120)
    except Exception as e:
        log.warning("[IMPORT] coding brief skipped: %s", e)
    return threads.brief_note(th, brief)


def needs_brief(chat_id: str) -> bool:
    chat = chat_store.get_chat(chat_id) or {}
    imp = chat.get("imported")
    return bool(imp) and not (imp.get("handoff") or {}).get("text")
