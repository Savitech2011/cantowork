"""Search the user's past chats — including ones imported from ChatGPT,
Claude and other apps — so any chat can answer "what did I decide about X
back in ChatGPT?" and link to where it was said.

Plain keyword search, all local: every chat file is read once and kept as
lowercase text in a small cache keyed by file mtime/size, so later searches
only re-read chats that changed. Long imported chats include the older part
kept in imports/raw/. Coding sessions imported into CantoCode are searched
too.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time

from core import chat_store

_LOCK = threading.Lock()
_CACHE: dict[str, tuple[float, int, dict]] = {}       # path -> (mtime, size, doc)
_WORD = re.compile(r"[\w'’-]{2,}", re.U)
_STOP = {
    "the", "and", "for", "with", "that", "this", "what", "when", "where", "how", "why", "who", "did", "does",
    "was", "were", "are", "you", "your", "about", "from", "into", "have", "has", "had", "can", "could", "would",
    "should", "will", "just", "back", "there", "their", "them", "they", "then", "than", "said", "say", "tell",
    "told", "chat", "chats", "conversation", "earlier", "before", "past", "remember", "talked", "talk", "our",
    "me", "my", "we", "us", "it", "is", "in", "on", "of", "to", "a", "an", "or", "i", "do", "be", "at", "by",
    "chatgpt", "claude", "gemini", "codex",
}


def _terms(text: str) -> list[str]:
    out = []
    for w in _WORD.findall((text or "").lower()):
        w = w.strip("'’-")
        if len(w) >= 2 and w not in _STOP and w not in out:
            out.append(w)
    return out[:12]


def _chat_doc(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            chat = json.load(f)
    except Exception:
        return None
    msgs = chat.get("messages") or []
    raw = chat_store.raw_path(chat.get("id", "")) if chat.get("imported") else ""
    if raw and os.path.isfile(raw):
        try:
            with open(raw, encoding="utf-8") as f:
                msgs = [json.loads(line) for line in f if line.strip()] + msgs
        except Exception:
            pass
    imp = chat.get("imported") or {}
    rows = []
    for m in msgs:
        if m.get("kind", "text") != "text" or not m.get("content"):
            continue
        text = str(m["content"])
        rows.append((m.get("role", ""), float(m.get("ts") or 0), text, text.lower()))
    return {"kind": "chat", "id": chat.get("id", ""), "title": chat.get("title") or "Untitled chat",
            "from": imp.get("name") or "", "updated": float(chat.get("updated") or 0), "rows": rows}


def _thread_doc(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            th = json.load(f)
    except Exception:
        return None
    imp = th.get("imported") or {}
    rows = []
    for m in th.get("messages") or []:
        for p in m.get("parts") or []:
            if p.get("type") == "text" and p.get("text"):
                t = str(p["text"])
                rows.append((m.get("role", ""), float(m.get("created") or 0), t, t.lower()))
    return {"kind": "thread", "id": th.get("id", ""), "title": th.get("title") or "CantoCode thread",
            "from": imp.get("name") or "", "updated": float(th.get("updated") or 0), "rows": rows,
            "folder": th.get("directory") or ""}


def _docs() -> list[dict]:
    paths = []
    d = chat_store._chats_dir()
    paths += [("chat", os.path.join(d, n)) for n in os.listdir(d) if n.endswith(".json")]
    try:
        from utils.paths import get_data_dir
        td = os.path.join(get_data_dir(), "cantocode", "threads")
        if os.path.isdir(td):
            paths += [("thread", os.path.join(td, n)) for n in os.listdir(td) if n.endswith(".json")]
    except Exception:
        pass
    out = []
    with _LOCK:
        alive = set()
        for kind, p in paths:
            alive.add(p)
            try:
                st = os.stat(p)
            except OSError:
                continue
            hit = _CACHE.get(p)
            if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
                out.append(hit[2])
                continue
            doc = _chat_doc(p) if kind == "chat" else _thread_doc(p)
            if doc:
                _CACHE[p] = (st.st_mtime, st.st_size, doc)
                out.append(doc)
        for p in list(_CACHE):
            if p not in alive:
                _CACHE.pop(p, None)
    return out


def _snippet(text: str, low: str, terms: list[str], width: int = 260) -> str:
    pos = min((low.find(t) for t in terms if low.find(t) >= 0), default=0)
    start = max(0, pos - width // 3)
    s = text[start:start + width]
    s = re.sub(r"\s+", " ", s).strip()
    return ("…" if start else "") + s + ("…" if start + width < len(text) else "")


def search(query: str, limit: int = 6, exclude: str = "", source: str = "") -> list[dict]:
    """Best-matching messages across past chats, at most two per chat."""
    terms = _terms(query)
    if not terms:
        return []
    docs = _docs()
    phrase = re.sub(r"\s+", " ", query.lower()).strip()
    df = {t: sum(1 for d in docs if any(t in r[3] for r in d["rows"])) for t in terms}
    n = max(1, len(docs))
    idf = {t: math.log(1 + n / (1 + df[t])) for t in terms}
    hits = []
    for d in docs:
        if d["id"] == exclude:
            continue
        if source and source.lower() not in (d["from"] or "cantowork").lower():
            continue
        best = []
        for role, ts, text, low in d["rows"]:
            got = [t for t in terms if t in low]
            if not got:
                continue
            score = sum(idf[t] for t in got) * (1 + 0.6 * (len(got) - 1))
            if len(phrase) > 6 and phrase in low:
                score *= 2
            if role == "user":
                score *= 1.15                      # the user's own words are usually what they're after
            best.append((score, role, ts, text, low, got))
        if not best:
            continue
        best.sort(key=lambda x: -x[0])
        for b in best[:2]:
            hits.append({"score": b[0], "kind": d["kind"], "chat_id": d["id"], "title": d["title"], "from": d["from"],
                         "role": b[1], "ts": b[2] or d["updated"], "snippet": _snippet(b[3], b[4], b[5]),
                         **({"folder": d["folder"]} if d.get("folder") else {})})
    hits.sort(key=lambda h: -h["score"])
    # keep chats together and in score order
    out, seen = [], {}
    for h in hits:
        seen.setdefault(h["chat_id"], 0)
        if seen[h["chat_id"]] >= 2:
            continue
        seen[h["chat_id"]] += 1
        out.append(h)
        if len(out) >= limit:
            break
    return out


def format_for_agent(hits: list[dict], query: str) -> str:
    if not hits:
        return (f"No past chats mention \"{query}\". Try other words (names, numbers, product names), "
                "or tell the user you couldn't find it.")
    lines = ["Past chats that match, best match first. When you use one, mention which chat it was "
             "and link it like [chat title](#/chat/<id>) for normal chats; CantoCode threads can't be linked."]
    for h in hits:
        when = time.strftime("%d %b %Y", time.localtime(h["ts"])) if h["ts"] else ""
        where = f"imported from {h['from']}" if h["from"] else "CantoWork"
        if h["kind"] == "thread":
            where = f"CantoCode thread{', ' + where if h['from'] else ''}"
            ref = f"\"{h['title']}\""
        else:
            ref = f"[{h['title']}](#/chat/{h['chat_id']})"
        who = "User" if h["role"] == "user" else (h["from"] or "Assistant")
        lines.append(f"- {ref} — {where}, {when}\n  {who}: {h['snippet']}")
    return "\n".join(lines)
