"""Memory import: what ChatGPT, Claude, Gemini … know about the user.

No AI app puts its saved memory in a usable export, so this works the way
Claude's and Gemini's own importers do: the user runs a prompt in the old app,
pastes its answer here, we split it into separate facts, the user ticks the
ones to keep, and they go into CantoWork's memory (semantic.json facts).
Each import is recorded so it can be removed again from Settings.
"""

from __future__ import annotations

import re
import time
import uuid

from utils.logger import get_logger

log = get_logger("chat_import")

APPS = {"chatgpt": "ChatGPT", "claude": "Claude", "gemini": "Gemini", "codex": "Codex", "claude_code": "Claude Code",
        "gemini_cli": "Gemini CLI", "cursor": "Cursor",
        "other": "another AI app"}
MAX_TEXT = 60_000
MAX_FACTS = 200

PROMPT = """I'm moving to a new AI assistant and want it to know me the way you do. Please list everything you know or remember about me, from your saved memories and our past conversations:

- my name, where I live, languages I use
- my work, role, business or studies, and the projects I'm working on
- people, teams, clients or companies I often mention
- tools, apps and services I use
- my goals, plans and what I'm trying to get done
- how I like answers: tone, length, format, things to avoid

Write one fact per line, each starting with "- ". Only facts about me, no commentary. Leave out passwords, card numbers and anything you're unsure about."""

_SENSITIVE = re.compile(r"(?i)\b(password|passcode|pin code|cvv|card number|credit card|bank account|routing number|iban|"
                        r"social security|ssn|passport number|api key|secret key)\b|\b(?:\d[ -]?){13,19}\b")
_BULLET = re.compile(r"^\s*(?:[-*•·]|\d{1,3}[.)])\s+")

_SPLIT_PROMPT = """Below is {lead}. Turn it into separate memory facts for a new assistant.

Rules:
- One fact per item, short and standalone, written about "the user" in the third person (e.g. "The user runs a candle business in Colombo.").
- Keep names, numbers, places, tools and preferences exactly as given. Do not invent anything.
- Merge duplicates. Drop greetings, commentary, disclaimers and anything that is not a fact about the user.
- Never include passwords, card or bank numbers, ID numbers or keys.
- Mark "core": true for facts about who the user is (name, location, job, business) and how they want answers; false for everything else.
- At most {max} facts.

Reply with JSON only: {{"facts": [{{"text": "...", "core": true}}]}}

Text:
{text}"""


def heuristic_split(text: str) -> list[dict]:
    """Fallback when no model is available: one fact per bullet or line."""
    out, seen = [], set()
    lines = text.splitlines()
    bullets = [ln for ln in lines if _BULLET.match(ln)]
    if len(bullets) >= 2:                  # a list was asked for: the chatter around it isn't a fact
        lines = bullets
    for line in lines:
        s = _BULLET.sub("", line).strip().strip("*").strip()
        if len(s) < 4 or s.endswith(":") or len(s) > 400:
            continue
        if _SENSITIVE.search(s):
            continue
        key = s.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append({"text": s, "core": False})
        if len(out) >= MAX_FACTS:
            break
    return out


async def split(text: str, app: str) -> dict:
    """Pasted answer → suggested facts for the review list."""
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        return {"facts": [], "method": "none"}
    name = APPS.get(app, APPS["other"])
    try:
        from core.notebook import llm

        def check(d):
            if not isinstance(d, dict) or not isinstance(d.get("facts"), list):
                return 'expected {"facts": [...]}'
            return ""
        lead = (f"the instructions file the user wrote for their coding agent ({name}) — keep the standing preferences and rules about how they work, skip one-off project details" if app in ("codex", "claude_code", "gemini_cli", "cursor")
                else f"what another AI assistant ({name}) said it knows about a user")
        data = await llm.complete_json(_SPLIT_PROMPT.format(lead=lead, max=MAX_FACTS, text=text),
                                       max_tokens=6000, temperature=0.2, check=check)
        facts, seen = [], set()
        for f in data["facts"]:
            t = str((f or {}).get("text") or "").strip()[:500] if isinstance(f, dict) else str(f).strip()[:500]
            if not t or t.lower() in seen or _SENSITIVE.search(t):
                continue
            seen.add(t.lower())
            facts.append({"text": t, "core": bool(f.get("core")) if isinstance(f, dict) else False})
        if facts:
            return {"facts": facts[:MAX_FACTS], "method": "model"}
    except Exception as e:
        log.warning("[IMPORT] memory split by model failed, using lines: %s", e)
    return {"facts": heuristic_split(text), "method": "lines"}


def _manager():
    """The signed-in user's memory (the same one the assistant reads)."""
    try:
        from core import web_server
        orch = getattr(web_server, "_orchestrator", None)
        mgr = getattr(getattr(getattr(orch, "brain", None), "memory", None), "manager", None)
        if mgr:
            return mgr
    except Exception:
        pass
    from core.auth import auth_manager
    from utils.memory import SmartMemoryManager
    from utils.paths import get_data_dir
    user = auth_manager.current_user
    if not user:
        raise RuntimeError("Sign in to CantoWork first, then import your memories.")
    return SmartMemoryManager(user, get_data_dir())


def save(facts: list[dict], app: str) -> dict:
    from . import service
    clean = [{"text": str(f.get("text", "")).strip()[:500], "core": bool(f.get("core"))}
             for f in facts if isinstance(f, dict) and str(f.get("text", "")).strip()
             and not _SENSITIVE.search(str(f.get("text", "")))][:MAX_FACTS]
    if not clean:
        return {"added": 0, "id": ""}
    iid = "m" + uuid.uuid4().hex[:11]
    name = APPS.get(app, APPS["other"])
    added = _manager().add_facts(clean, category="imported", source=name, import_id=iid)
    if added:
        service.record_history({"id": iid, "kind": "memory", "source": app, "name": name,
                                "file": "Memories", "at": time.time(), "count": added})
    return {"added": added, "skipped": len(clean) - added, "id": iid}


def remove(import_id: str) -> int:
    return _manager().remove_import(import_id)
