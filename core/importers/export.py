"""Export everything: all chats (and imported ones), CantoCode threads and
saved memories, as one zip — so people know they can always leave.

Layout:
  README.txt
  chats.json            [{id, title, created, updated, imported_from, messages: [{role, content, ts}]}]
  chats/<date> <title>.md
  cantocode.json        [{id, title, folder, updated, messages: [{role, content, ts}]}]
  memories.json         [{fact, category, source?, timestamp}]

chats.json uses the {title, messages: [{role, content}]} shape, so it can be
imported back into CantoWork (Import → Another app) or into most other tools.
"""

from __future__ import annotations

import json
import os
import re
import time
import zipfile

from core import chat_store

README = """Your CantoWork data — exported {when}

chats.json       every chat, with each message's role, text and time
chats/           the same chats as readable Markdown files
cantocode.json   your CantoCode threads (what you asked and the replies)
memories.json    what CantoWork remembers about you

chats.json can be imported back into CantoWork (Import chats → Another app),
and its simple role/content format is easy for other tools to read.
Pictures and files you attached are not included.
"""


def exports_dir() -> str:
    d = os.path.join(chat_store.imports_dir(), "exports")
    os.makedirs(d, exist_ok=True)
    return d


def _safe(title: str) -> str:
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", title or "Chat").strip(" .")
    return re.sub(r"\s+", " ", t)[:80] or "Chat"


def _md(chat: dict, msgs: list[dict]) -> str:
    imp = chat.get("imported") or {}
    lines = [f"# {chat.get('title') or 'Chat'}", ""]
    if imp:
        lines += [f"_Imported from {imp.get('name') or 'another app'}_", ""]
    for m in msgs:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(m["ts"])) if m.get("ts") else ""
        who = "You" if m["role"] == "user" else (imp.get("name") if (m.get("imp") and imp) else "CantoWork")
        lines += [f"**{who}** · {when}", "", m["content"], ""]
    return "\n".join(lines)


def _memories() -> list[dict]:
    try:
        from core import web_server
        mgr = web_server._orchestrator.brain.memory.manager
        return [dict(f) for f in mgr.semantic_data.get("facts", [])]
    except Exception:
        pass
    try:
        from core.importers.memory_import import _manager
        return [dict(f) for f in _manager().semantic_data.get("facts", [])]
    except Exception:
        return []


def build() -> dict:
    """Write the zip; returns {name, chats, threads, memories}."""
    for f in os.listdir(exports_dir()):                      # keep only the newest export around
        try:
            os.remove(os.path.join(exports_dir(), f))
        except OSError:
            pass
    stamp = time.strftime("%Y-%m-%d")
    name = f"CantoWork chats {stamp}.zip"
    path = os.path.join(exports_dir(), name)
    tmp = path + ".part"
    chats_out, n_threads = [], 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        used = set()
        for s in chat_store.list_chats():
            chat = chat_store.get_chat(s["id"]) or {}
            msgs = [{"role": m.get("role"), "content": str(m.get("content") or ""), "ts": m.get("ts") or 0,
                     **({"imp": 1} if (m.get("meta") or {}).get("imp") else {})}
                    for m in chat_store.full_history(s["id"])
                    if m.get("kind", "text") == "text" and m.get("role") in ("user", "assistant") and m.get("content")]
            if not msgs:
                continue
            imp = chat.get("imported") or {}
            chats_out.append({"id": chat.get("id"), "title": chat.get("title") or "Chat", "created": chat.get("created"),
                              "updated": chat.get("updated"), **({"imported_from": imp.get("name")} if imp else {}),
                              "messages": [{k: v for k, v in m.items() if k != "imp"} for m in msgs]})
            day = time.strftime("%Y-%m-%d", time.localtime(chat.get("updated") or time.time()))
            fname = f"chats/{day} {_safe(chat.get('title'))}.md"
            i = 2
            while fname in used:
                fname = f"chats/{day} {_safe(chat.get('title'))} ({i}).md"
                i += 1
            used.add(fname)
            z.writestr(fname, _md(chat, msgs))
        z.writestr("chats.json", json.dumps(chats_out, ensure_ascii=False, indent=1))
        threads_out = []
        try:
            from utils.paths import get_data_dir
            td = os.path.join(get_data_dir(), "cantocode", "threads")
            for f in sorted(os.listdir(td)) if os.path.isdir(td) else []:
                if not f.endswith(".json"):
                    continue
                try:
                    th = json.load(open(os.path.join(td, f), encoding="utf-8"))
                except Exception:
                    continue
                msgs = []
                for m in th.get("messages") or []:
                    text = "\n\n".join(p.get("text") or "" for p in m.get("parts") or [] if p.get("type") == "text").strip()
                    if text:
                        msgs.append({"role": m.get("role"), "content": text, "ts": m.get("created") or 0})
                if msgs:
                    imp = th.get("imported") or {}
                    threads_out.append({"id": th.get("id"), "title": th.get("title") or "Thread", "folder": th.get("directory"),
                                        "updated": th.get("updated"), **({"imported_from": imp.get("name")} if imp else {}),
                                        "messages": msgs})
        except Exception:
            pass
        n_threads = len(threads_out)
        z.writestr("cantocode.json", json.dumps(threads_out, ensure_ascii=False, indent=1))
        mems = _memories()
        z.writestr("memories.json", json.dumps(mems, ensure_ascii=False, indent=1))
        z.writestr("README.txt", README.format(when=time.strftime("%d %B %Y")))
    os.replace(tmp, path)
    return {"name": name, "chats": len(chats_out), "threads": n_threads, "memories": len(mems),
            "size": os.path.getsize(path)}


def file_path(name: str) -> str | None:
    """A finished export by file name (never a path from elsewhere)."""
    name = os.path.basename(name or "")
    if not name.endswith(".zip"):
        return None
    p = os.path.join(exports_dir(), name)
    return p if os.path.isfile(p) else None
