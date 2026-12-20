"""Claude.ai data export (Settings → Privacy → Export data).

conversations.json is a flat list: {uuid, name, created_at, updated_at,
chat_messages: [{sender: human|assistant, text, content: [blocks], attachments,
files, created_at}]}. Content blocks can be text, thinking, tool_use and
tool_result; thinking is dropped (it isn't part of the conversation).
"""

from __future__ import annotations

import json

from .model import clip, finish, redact, to_ts

_TOOL_NAMES = {"web_search": "Searched the web", "web_fetch": "Read a web page", "repl": "Ran code",
               "artifacts": "Made an artifact", "google_drive_search": "Searched Google Drive",
               "conversation_search": "Searched past chats", "recent_chats": "Looked at recent chats"}


def looks_like(item) -> bool:
    return isinstance(item, dict) and "chat_messages" in item


def _tool_text(block) -> str:
    c = block.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for x in c:
            if isinstance(x, dict):
                out.append(str(x.get("text") or x.get("title") or x.get("url") or ""))
            else:
                out.append(str(x))
        return "\n".join(o for o in out if o)
    return json.dumps(c, ensure_ascii=False) if c else ""


def parse(conv: dict) -> dict | None:
    msgs = []
    for m in conv.get("chat_messages") or []:
        role = "user" if m.get("sender") == "human" else "assistant"
        ts = to_ts(m.get("created_at"))
        files = [a.get("file_name") for a in (m.get("attachments") or []) + (m.get("files") or [])
                 if isinstance(a, dict) and a.get("file_name")]
        blocks = m.get("content") or []
        if not blocks:
            msgs.append({"role": role, "kind": "text", "text": (m.get("text") or "").strip(), "ts": ts,
                         **({"files": files} if files else {})})
            continue
        texts = []

        def flush():
            if texts:
                msgs.append({"role": role, "kind": "text", "text": "\n\n".join(texts).strip(), "ts": ts})
                texts.clear()

        for b in blocks:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text" and b.get("text"):
                texts.append(b["text"])
            elif t == "tool_use":
                flush()
                name = b.get("name") or "tool"
                inp = b.get("input")
                msgs.append({"role": "assistant", "kind": "tool", "text": _TOOL_NAMES.get(name, f"Used {name}"), "ts": ts,
                             "tool": {"name": name, "input": clip(redact(json.dumps(inp, ensure_ascii=False) if inp else ""), 2000),
                                      "output": ""}})
            elif t == "tool_result":
                out = clip(redact(_tool_text(b)))
                last = msgs[-1] if msgs else None
                if last and last["kind"] == "tool" and not last["tool"]["output"]:
                    last["tool"]["output"] = out
            # "thinking" / "redacted_thinking" and anything unknown are skipped
        flush()
        if files:                              # attachments ride on the last text message of the turn
            for x in reversed(msgs):
                if x["role"] == role and x["kind"] == "text":
                    x["files"] = files
                    break
            else:
                msgs.append({"role": role, "kind": "text", "text": "", "ts": ts, "files": files})
    return finish({
        "source": "claude",
        "original_id": str(conv.get("uuid") or f"{conv.get('name')}|{conv.get('created_at')}"),
        "title": conv.get("name") or "",
        "created": to_ts(conv.get("created_at")),
        "updated": to_ts(conv.get("updated_at")),
        "project": "",
        "messages": msgs,
    })
