"""Fallback reader for chats saved by hand or by other apps.

Accepts:
- JSON: [{role, content}], {title?, messages: [{role, content}]}, or a list of those
  (DeepSeek, Grok, browser-extension exports and most "export chat" tools look like this).
- Markdown / plain text with speaker lines such as "**You:**", "## ChatGPT", "User: …".
  Text with no speaker lines comes in as a single message, so nothing is ever refused.
"""

from __future__ import annotations

import hashlib
import re

from .model import finish, to_ts

_USER = {"user", "human", "you", "me", "prompt", "question"}
_BOT = {"assistant", "ai", "bot", "model", "chatgpt", "gpt", "claude", "gemini", "copilot", "deepseek", "grok",
        "perplexity", "answer", "response", "llama", "mistral"}

_LEAD = re.compile(r"^\s*(?:#{1,6}\s*)?(?:\*\*|__)?\s*")
_SAYS = re.compile(r"^([A-Za-z][A-Za-z ]{0,20}?)\s*(?:\*\*|__)?\s*[:：]\s*(?:\*\*|__)?\s*(.*)$")   # "You: hi" / "**You:** hi"
_HEAD = re.compile(r"^([A-Za-z][A-Za-z ]{0,20}?)\s*(?:\*\*|__)?\s*$")                              # "## ChatGPT"


def _speaker(line: str):
    """(role, rest of line) when the line starts a new speaker's turn."""
    s = _LEAD.sub("", line, count=1)
    m = _SAYS.match(s) or _HEAD.match(s)
    if not m:
        return None, ""
    role = _role(m.group(1))
    return (role, m.group(2) if m.re is _SAYS else "") if role else (None, "")


def _role(name: str) -> str | None:
    n = (name or "").strip().lower()
    if n in _USER:
        return "user"
    if n in _BOT or n.startswith("chatgpt") or n.startswith("claude") or n.startswith("gemini"):
        return "assistant"
    return None


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text_of(c) for c in content)
    if isinstance(content, dict):
        return str(content.get("text") or content.get("content") or "")
    return ""


def _from_messages(items: list, title: str = "", oid: str = "") -> dict | None:
    msgs = []
    for it in items:
        if not isinstance(it, dict):
            continue
        role = _role(str(it.get("role") or it.get("sender") or it.get("author") or it.get("from") or ""))
        if not role:
            continue
        text = _text_of(it.get("content") if "content" in it else it.get("text") or it.get("message") or it.get("parts"))
        msgs.append({"role": role, "kind": "text", "text": text.strip(),
                     "ts": to_ts(it.get("timestamp") or it.get("created_at") or it.get("create_time") or it.get("time"))})
    if not msgs:
        return None
    oid = oid or hashlib.sha1(("|".join(m["text"][:200] for m in msgs[:6]) + title).encode("utf-8", "ignore")).hexdigest()[:16]
    return finish({"source": "generic", "original_id": oid, "title": title, "created": 0.0, "updated": 0.0,
                   "project": "", "messages": msgs})


def looks_like_messages(item) -> bool:
    return isinstance(item, dict) and _role(str(item.get("role") or item.get("sender") or item.get("author") or "")) is not None


def parse_json(data) -> list[dict]:
    """Every conversation found in a parsed JSON value."""
    out = []
    if isinstance(data, dict):
        msgs = data.get("messages") or data.get("conversation") or data.get("chat")
        if isinstance(msgs, list):
            c = _from_messages(msgs, str(data.get("title") or data.get("name") or ""), str(data.get("id") or ""))
            if c:
                out.append(c)
    elif isinstance(data, list):
        if data and all(looks_like_messages(x) for x in data[:5] if isinstance(x, dict)) and looks_like_messages(data[0]):
            c = _from_messages(data)
            if c:
                out.append(c)
        else:
            for x in data:
                out.extend(parse_json(x))
    return out


def parse_text(text: str, name: str = "") -> list[dict]:
    msgs, cur = [], None
    for line in text.splitlines():
        role, rest = _speaker(line) if len(line) < 400 else (None, "")
        if role:
            cur = {"role": role, "kind": "text", "text": rest, "ts": 0.0}
            msgs.append(cur)
        elif cur is not None:
            cur["text"] += "\n" + line
        elif line.strip():
            cur = {"role": "user", "kind": "text", "text": line, "ts": 0.0}
            msgs.append(cur)
    for m in msgs:
        m["text"] = m["text"].strip()
    title = re.sub(r"\.(md|markdown|txt)$", "", name or "", flags=re.I)
    oid = hashlib.sha1(text[:4000].encode("utf-8", "ignore")).hexdigest()[:16]
    c = finish({"source": "generic", "original_id": oid, "title": title, "created": 0.0, "updated": 0.0,
                "project": "", "messages": msgs})
    return [c] if c else []
