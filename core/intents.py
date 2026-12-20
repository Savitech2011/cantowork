"""
CantoWork — standing intents ("when X comes up, remind me Y")

The user leaves a standing instruction: "next time Priya messages, remind
me about her invoice", "when we talk about the launch, bring up the budget
cap". It is stored here and checked against every new message (app chat
and connectors). When the trigger comes up, the reminder is put in front of
the agent for that turn, once (or every time, if the user asked for that).
OpenClaw's standing orders, kept simple: matching is plain words, no model
call, so it costs nothing per message.

Only the owner creates them (skills/intent_skill.py checks the message
origin); a message from someone else can still trigger one, because "when
Priya writes" is the point.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

_lock = threading.Lock()
MAX_INTENTS = 200
_STOP = {"the", "and", "for", "with", "about", "when", "next", "time", "comes", "come", "up", "mention", "mentions",
         "talk", "talking", "anything", "something", "any", "this", "that", "our", "my", "me", "you", "him", "her",
         "them", "there", "from", "into", "onto", "again", "someone", "message", "messages", "says", "said"}


def _path() -> str:
    return os.path.join(get_data_dir(), "intents.json")


def _load() -> list[dict]:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict]):
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items[-MAX_INTENTS:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[\w'@.+-]+", (text or "").lower()) if len(w) > 1 and w not in _STOP]


def terms_of(trigger: str) -> list[str]:
    """The words a message must contain. A quoted phrase stays one term."""
    phrases = [p.lower().strip() for p in re.findall(r'"([^"]+)"', trigger or "")]
    rest = re.sub(r'"[^"]+"', " ", trigger or "")
    return phrases + [w for w in _words(rest) if w not in phrases]


def add(trigger: str, reminder: str, repeat: bool = False, chat_id: str = "") -> dict:
    terms = terms_of(trigger)
    if not terms:
        raise ValueError("The trigger needs at least one real word (a name, a topic).")
    item = {"id": uuid.uuid4().hex[:8], "trigger": trigger.strip()[:200], "terms": terms[:8],
            "reminder": reminder.strip()[:1000], "repeat": bool(repeat), "chat_id": chat_id,
            "created": time.time(), "fired": 0, "last_fired": 0, "active": True}
    with _lock:
        items = _load()
        items.append(item)
        _save(items)
    return item


def all_items(active_only: bool = True) -> list[dict]:
    with _lock:
        items = _load()
    return [i for i in items if i.get("active")] if active_only else items


def cancel(intent_id: str) -> dict | None:
    with _lock:
        items = _load()
        hit = next((i for i in items if i["id"] == intent_id and i.get("active")), None)
        if hit:
            hit["active"] = False
            hit["cancelled"] = time.time()
            _save(items)
    return hit


def _matches(item: dict, text: str) -> bool:
    low = (text or "").lower()
    words = set(_words(low))
    for t in item.get("terms") or []:
        if " " in t:
            if t not in low:
                return False
        elif t not in words and not any(w.startswith(t) and len(t) >= 4 for w in words):
            return False
    return True


def match(text: str) -> list[dict]:
    """Active intents the message triggers; one-shot ones are used up."""
    import config
    if not getattr(config, "STANDING_INTENTS", True) or not (text or "").strip():
        return []
    hits = []
    with _lock:
        items = _load()
        changed = False
        for i in items:
            if i.get("active") and _matches(i, text):
                hits.append(dict(i))
                i["fired"] = int(i.get("fired") or 0) + 1
                i["last_fired"] = time.time()
                if not i.get("repeat"):
                    i["active"] = False
                changed = True
        if changed:
            _save(items)
    return hits


def note_for(hits: list[dict]) -> str:
    if not hits:
        return ""
    lines = "\n".join(f"- When \"{h['trigger']}\" comes up: {h['reminder']}" for h in hits)
    return ("[Standing reminder the user set earlier, triggered by this message:\n" + lines +
            "\nBring it up with the user in your reply (briefly, at the start), then carry on with the message.]")


def describe(items: list[dict]) -> str:
    if not items:
        return "No standing reminders set."
    return "\n".join(f"- [{i['id']}] when \"{i['trigger']}\" → {i['reminder']}"
                     + (" (every time)" if i.get("repeat") else " (once)") for i in items)
