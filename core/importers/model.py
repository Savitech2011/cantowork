"""The one shape every importer produces, plus shared helpers.

A conversation is a plain dict so it can be written to the staging JSONL as is:

    {"source": "chatgpt", "original_id": "…", "title": "…",
     "created": 1700000000.0, "updated": 1700000500.0, "project": "",
     "messages": [{"role": "user"|"assistant", "kind": "text"|"tool",
                   "text": "…", "ts": 1700000001.0,
                   "tool": {"name", "input", "output"}?,      # kind == "tool"
                   "images": ["<zip member name>", …]?,        # pictures in the export
                   "files": ["report.pdf", …]?}]}               # attachments we can't carry
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import IO, Iterator

SOURCES = {
    "chatgpt": "ChatGPT",
    "claude": "Claude",
    "gemini": "Gemini",
    "generic": "Other app",
}

TOOL_OUTPUT_MAX = 4000          # characters of tool output kept per call (sessport's default)

_KEY_SHAPED = re.compile(r"\b(?:sk|pk|rk|gsk|xai|ghp|gho|github_pat|hf|AIza|nvapi)[-_A-Za-z0-9]{16,}")
_BEARER = re.compile(r"(?i)(bearer\s+|api[_-]?key[\"'\s:=]+|token[\"'\s:=]+|password[\"'\s:=]+)[A-Za-z0-9._\-]{12,}")


def redact(text: str) -> str:
    """Strip key-shaped secrets out of tool output before it is saved."""
    text = _KEY_SHAPED.sub("<redacted>", text or "")
    return _BEARER.sub(lambda m: m.group(1) + "<redacted>", text)


def clip(text: str, n: int = TOOL_OUTPUT_MAX) -> str:
    text = text or ""
    return text if len(text) <= n else text[:n].rstrip() + f"\n… ({len(text) - n:,} more characters not kept)"


def to_ts(v) -> float:
    """Unix seconds from a number or an ISO-8601 string; 0 when unknown."""
    if v is None or v == "":
        return 0.0
    if isinstance(v, (int, float)):
        return float(v) / 1000.0 if v > 1e11 else float(v)       # milliseconds → seconds
    try:
        s = str(v).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def iter_json_array(fp: IO[str], chunk: int = 1 << 20) -> Iterator:
    """Yield the items of a top-level JSON array one at a time, without loading
    the whole file. ChatGPT exports can be hundreds of MB."""
    dec = json.JSONDecoder()
    buf = ""
    eof = False

    def more(size: int) -> bool:
        nonlocal buf, eof
        data = fp.read(size)
        if not data:
            eof = True
            return False
        buf += data
        return True

    # find the opening bracket
    while True:
        i = buf.find("[")
        if i >= 0:
            if buf[:i].strip().lstrip("﻿"):
                raise ValueError("not a JSON list")
            buf = buf[i + 1:]
            break
        if buf.strip().lstrip("﻿"):
            raise ValueError("not a JSON list")
        if not more(chunk):
            raise ValueError("empty file")
    size = chunk
    while True:
        j = 0
        while j < len(buf) and buf[j] in " \t\r\n,":
            j += 1
        if j == len(buf):
            buf = ""
            if not more(size):
                raise ValueError("the file ends early — is it the whole export?")
            continue
        if buf[j] == "]":
            return
        try:
            obj, end = dec.raw_decode(buf, j)
        except json.JSONDecodeError:
            if eof or not more(size):
                raise ValueError("the file ends early — is it the whole export?")
            size = min(size * 2, 64 << 20)      # a big item: read in bigger steps
            continue
        size = chunk
        yield obj
        buf = buf[end:]


def peek_first(fp: IO[str]):
    """The first item of a JSON list (or the object itself), for format sniffing."""
    head = fp.read(1 << 16)
    s = head.lstrip("﻿ \t\r\n")
    if s.startswith("["):
        dec = json.JSONDecoder()
        buf = head
        while True:
            try:
                k = buf.index("[") + 1
                while k < len(buf) and buf[k] in " \t\r\n":
                    k += 1
                if k < len(buf) and buf[k] == "]":
                    return None
                obj, _ = dec.raw_decode(buf, k)
                return obj
            except json.JSONDecodeError:
                more = fp.read(1 << 20)
                if not more:
                    return None
                buf += more
    if s.startswith("{"):
        rest = head + fp.read()
        try:
            return json.loads(rest.lstrip("﻿"))
        except Exception:
            return None
    return None


def finish(conv: dict) -> dict | None:
    """Fill in dates and a title; drop conversations with nothing in them."""
    msgs = [m for m in conv.get("messages", []) if (m.get("text") or m.get("images") or m.get("files") or m.get("tool"))]
    if not any(m["role"] == "user" for m in msgs):
        return None
    conv["messages"] = msgs
    stamps = [m["ts"] for m in msgs if m.get("ts")]
    conv["created"] = conv.get("created") or (min(stamps) if stamps else 0.0)
    conv["updated"] = conv.get("updated") or (max(stamps) if stamps else conv["created"])
    for m in msgs:                        # undated messages borrow the conversation's time
        if not m.get("ts"):
            m["ts"] = conv["created"]
    if not (conv.get("title") or "").strip():
        first = next((m["text"] for m in msgs if m["role"] == "user" and m.get("text")), "")
        t = re.sub(r"\s+", " ", first).strip()
        conv["title"] = (t[:56].rsplit(" ", 1)[0] + "…") if len(t) > 56 else (t or "Imported chat")
    conv["title"] = conv["title"].strip()[:120]
    return conv


def preview(conv: dict, key: str) -> dict:
    """What the picker shows for one conversation."""
    return {"key": key, "title": conv["title"], "created": conv["created"], "updated": conv["updated"],
            "count": sum(1 for m in conv["messages"] if m["kind"] == "text"),
            "project": conv.get("project") or ""}
