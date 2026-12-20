"""Write imported coding sessions as CantoCode threads.

A thread file has two lists: `messages` (what the CantoCode window shows:
user/assistant messages made of text and tool parts) and `history` (what
the agent reads). Imported tool calls can't be replayed to a different
agent, so `history` starts empty; the first time the user continues the
thread, harness.prompt() puts a handoff note there (see brief_note()).
"""

from __future__ import annotations

import json
import os
import time

from .model import SOURCES

NAMES = {**SOURCES, "codex": "Codex", "claude_code": "Claude Code", "gemini_cli": "Gemini CLI", "cursor": "Cursor"}


def _cc():
    from core.cantocode.harness import cantocode
    return cantocode


def _new_id(prefix: str) -> str:
    from core.cantocode.harness import new_id
    return new_id(prefix)


def _ui_messages(conv: dict, name: str) -> list[dict]:
    """Group the flat message list into CantoCode turns: one user message,
    then one assistant message holding every tool step and reply after it."""
    out: list[dict] = []
    cur = None
    for m in conv["messages"]:
        ts = m.get("ts") or conv["created"]
        if m["role"] == "user":
            cur = None
            out.append({"id": _new_id("m"), "role": "user", "created": ts, "completed": ts, "model": "",
                        "imp": 1, "parts": [{"id": _new_id("p"), "type": "text", "text": m.get("text") or ""}]})
            continue
        if cur is None:
            cur = {"id": _new_id("m"), "role": "assistant", "created": ts, "completed": ts,
                   "model": f"Imported from {name}", "imp": 1, "parts": []}
            out.append(cur)
        cur["completed"] = ts
        if m["kind"] == "tool":
            t = m.get("tool") or {}
            part = {"id": _new_id("p"), "type": "tool", "tool": t.get("name") or "tool", "input": t.get("input") or {},
                    "status": "error" if t.get("error") else "completed", "started": ts, "ended": ts,
                    "output": t.get("output") or "", "meta": {}}
            if t.get("todos"):
                part["meta"]["todos"] = t["todos"]
            if t.get("exit") is not None:
                part["meta"]["exit"] = str(t["exit"])
            cur["parts"].append(part)
        elif m.get("text"):
            cur["parts"].append({"id": _new_id("p"), "type": "text", "text": m["text"]})
    return out


def save_thread(conv: dict, existing: dict | None = None) -> dict:
    """Create (or refresh, when not yet continued) the CantoCode thread for a session."""
    cc = _cc()
    info = conv.get("coding") or {}
    name = NAMES.get(conv["source"], "another app")
    cwd = info.get("cwd") or ""
    if cwd and os.path.isdir(cwd):
        cc.add_project(cwd)
    th = existing or {"id": _new_id("th"), "created": conv["created"] or time.time(), "history": []}
    th.update({
        "title": conv["title"], "directory": os.path.abspath(cwd) if cwd else str(os.path.expanduser("~")),
        "messages": _ui_messages(conv, name),
        "imported": {**(th.get("imported") or {}), "from": conv["source"], "name": name,
                     "original_id": conv["original_id"], "imported_at": time.time(),
                     "message_count": len(conv["messages"]), "cwd": cwd, "branch": info.get("branch") or "",
                     "model": info.get("model") or "", "files": info.get("files") or [],
                     "commands": info.get("commands") or [], "last_error": info.get("last_error") or ""},
    })
    th["imported"].pop("briefed", None)
    # keep the original "last worked on" time so old sessions sort where they belong
    # (cc._save would stamp "now")
    th["updated"] = conv["updated"] or time.time()
    cc._cache[th["id"]] = th
    path = cc._thread_path(th["id"])
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(th, default=str), encoding="utf-8")
    os.replace(tmp, path)
    return th


def load_thread(tid: str) -> dict | None:
    try:
        return _cc()._load(tid)
    except Exception:
        return None


def delete_thread(tid: str) -> None:
    cc = _cc()
    try:
        path = cc._thread_path(tid)
    except Exception:
        return
    cc._cache.pop(tid, None)
    path.unlink(missing_ok=True)
    for f in cc.turns_dir.glob(f"{tid}.*"):
        f.unlink(missing_ok=True)


def continued(th: dict) -> bool:
    return any(not m.get("imp") for m in th.get("messages") or [])


def transcript_messages(th: dict) -> list[dict]:
    """The imported part of a thread, in the chat_store shape handoff.py reads."""
    out = []
    for m in th.get("messages") or []:
        if not m.get("imp"):
            continue
        for p in m.get("parts") or []:
            if p.get("type") == "text" and p.get("text"):
                out.append({"role": m["role"], "kind": "text", "content": p["text"], "meta": {"imp": 1}})
            elif p.get("type") == "tool":
                inp = p.get("input") or {}
                what = inp.get("command") or inp.get("path") or inp.get("pattern") or inp.get("url") or inp.get("query") or ""
                out.append({"role": "assistant", "kind": "tool", "content": f"{p.get('tool')} {what}".strip(),
                            "meta": {"imp": 1, "tool": {"output": (p.get("output") or "")[:300]}}})
    return out


def brief_note(th: dict, brief: str) -> str:
    """The message that opens the agent's history in an imported thread."""
    imp = th.get("imported") or {}
    name = imp.get("name") or "another coding agent"
    when = time.strftime("%d %b %Y", time.localtime(imp.get("imported_at") or time.time()))
    lines = [f"[Context from CantoWork] This coding session was started in {name} and moved to CantoCode on {when}. "
             f"The earlier work was done by {name}, not by you."]
    if imp.get("cwd"):
        lines.append(f"Project folder: {imp['cwd']}" + (f" (branch {imp['branch']} at the time)" if imp.get("branch") else ""))
    if imp.get("files"):
        lines.append("Files it changed: " + ", ".join(imp["files"][-25:]))
    if imp.get("commands"):
        lines.append("Last commands it ran:\n" + "\n".join(f"  {c}" for c in imp["commands"][-6:]))
    if imp.get("last_error"):
        lines.append("Last error it hit:\n" + imp["last_error"][:500])
    lines.append("Files may have changed since then. Before editing, run `git status` (and `git log -3` if useful) "
                 "and re-read any file you rely on — don't trust the transcript for current file contents.")
    if brief:
        lines.append("Summary of the session so far:\n" + brief)
    # the last few exchanges, word for word
    recent, used = [], 0
    for m in reversed(transcript_messages(th)):
        if m["kind"] != "text":
            continue
        t = m["content"] if len(m["content"]) < 3000 else m["content"][:3000] + " …"
        if recent and used + len(t) > 12000:
            break
        recent.append(f"{'User' if m['role'] == 'user' else name}: {t}")
        used += len(t)
    if recent:
        lines.append("The most recent messages:\n\n" + "\n\n".join(reversed(recent)))
    lines.append("Continue from where this leaves off.")
    return "\n\n".join(lines)
