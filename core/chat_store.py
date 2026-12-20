"""
Persistent chat history for the CantoWork desktop app.

One JSON file per conversation under the signed-in user's folder
(<user dir>/chats/<id>.json), falling back to the app data dir when nobody
is signed in. The web server writes user/assistant turns as they happen,
so a reply is saved even if the window closes mid-answer; the app adds
media cards (videos, tracks, images) and voice transcripts itself.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid

_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[a-f0-9]{12}$")
_MAX_MESSAGES = 2000          # per chat, oldest dropped beyond this
_RESTORE_TURNS = 24           # messages fed back to the brain on resume


def _chats_dir() -> str:
    base = None
    try:
        from core.auth import auth_manager
        if auth_manager.current_user:
            base = auth_manager.user_dir(auth_manager.current_user)
    except Exception:
        base = None
    if not base:
        try:
            from utils.paths import get_data_dir
            base = get_data_dir()
        except Exception:
            base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    path = os.path.join(base, "chats")
    os.makedirs(path, exist_ok=True)
    return path


def _path(chat_id: str) -> str | None:
    if not chat_id or not _ID_RE.match(chat_id):
        return None
    return os.path.join(_chats_dir(), f"{chat_id}.json")


def _read(chat_id: str) -> dict | None:
    p = _path(chat_id)
    if not p or not os.path.isfile(p):
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write(chat: dict) -> None:
    p = _path(chat["id"])
    if not p:
        return
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(chat, f, ensure_ascii=False)
    os.replace(tmp, p)


def _summary(chat: dict) -> dict:
    msgs = chat.get("messages", [])
    preview = ""
    for m in reversed(msgs):
        if m.get("kind", "text") == "text" and m.get("content"):
            preview = str(m["content"])[:140]
            break
    imp = chat.get("imported")
    return {
        "id": chat["id"],
        "title": chat.get("title") or "New chat",
        "created": chat.get("created", 0),
        "updated": chat.get("updated", 0),
        "pinned": bool(chat.get("pinned")),
        "count": len(msgs),
        "preview": preview,
        "space": chat.get("space") or "personal",
        **({"source": chat["source"]} if chat.get("source") else {}),
        **({"imported": {"from": imp.get("from"), "name": imp.get("name"),
                         "continued": bool(imp.get("continued"))}} if imp else {}),
    }


# list_chats() runs on every sidebar refresh; after an import there can be
# hundreds of big chat files, so summaries are cached by file mtime/size.
_SUMMARIES: dict[str, tuple[float, int, dict]] = {}


def _auto_title(text: str) -> str:
    t = re.sub(r"[*_`#>]+", "", str(text or ""))       # markdown marks
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > 56:
        t = t[:56].rsplit(" ", 1)[0] + "…"
    return t[:1].upper() + t[1:] if t else "New chat"


def list_chats() -> list[dict]:
    with _LOCK:
        out = []
        d = _chats_dir()
        for name in os.listdir(d):
            if not name.endswith(".json"):
                continue
            p = os.path.join(d, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            hit = _SUMMARIES.get(p)
            if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
                out.append(hit[2])
                continue
            chat = _read(name[:-5])
            if chat:
                s = _summary(chat)
                _SUMMARIES[p] = (st.st_mtime, st.st_size, s)
                out.append(s)
        out.sort(key=lambda c: (not c["pinned"], -c["updated"]))
        return out


def get_chat(chat_id: str) -> dict | None:
    with _LOCK:
        return _read(chat_id)


def current_space() -> str:
    """The chat space new chats go into: the active business id, or "personal"."""
    try:
        from core import business_context as bc
        return bc.active_id() or "personal"
    except Exception:
        return "personal"


def create_chat(title: str | None = None, source: dict | None = None, space: str | None = None) -> dict:
    """`source` tags a chat that lives in a connector (WhatsApp, Discord, …):
    {connector, name, peer, peer_label}. The sidebar files it under
    "Connectors › <name>". `space` is the business the chat belongs to
    ("personal" for none); it defaults to the active business. Older chats
    have no space and count as personal."""
    with _LOCK:
        now = time.time()
        chat = {"id": uuid.uuid4().hex[:12], "title": title or "", "created": now,
                "updated": now, "pinned": False, "messages": [],
                "space": (space or current_space())[:40]}
        if source:
            chat["source"] = source
        _write(chat)
        return chat


def find_by_source(connector: str, peer: str) -> str | None:
    """The chat id already holding this connector conversation, if any."""
    with _LOCK:
        d = _chats_dir()
        for name in os.listdir(d):
            if not name.endswith(".json"):
                continue
            chat = _read(name[:-5])
            src = (chat or {}).get("source") or {}
            if src.get("connector") == connector and str(src.get("peer")) == str(peer):
                return chat["id"]
        return None


def append(chat_id: str, role: str, content: str = "", kind: str = "text",
           meta: dict | None = None) -> dict | None:
    """Add one message. Auto-titles the chat from its first user message."""
    with _LOCK:
        chat = _read(chat_id)
        if chat is None:
            return None
        msg = {"id": uuid.uuid4().hex[:10], "role": role, "kind": kind,
               "content": content, "ts": time.time()}
        if meta:
            msg["meta"] = meta
        chat.setdefault("messages", []).append(msg)
        if len(chat["messages"]) > _MAX_MESSAGES:
            chat["messages"] = chat["messages"][-_MAX_MESSAGES:]
        if not chat.get("title") and role == "user" and kind == "text":
            chat["title"] = _auto_title(content)
        imp = chat.get("imported")
        if imp and not imp.get("continued") and role == "user":
            imp["continued"] = msg["ts"]       # now a CantoWork chat: leaves the "Imported" group
        chat["updated"] = msg["ts"]
        _write(chat)
        return msg


def update_step(chat_id: str, step_id: str, **fields) -> bool:
    """Change one saved activity step (e.g. a parked approval card that was
    answered later, core/approvals.py)."""
    with _LOCK:
        chat = _read(chat_id)
        if chat is None:
            return False
        for m in reversed(chat.get("messages", [])):
            for st in ((m.get("meta") or {}).get("activity") or {}).get("steps") or []:
                if st.get("id") == step_id:
                    st.update(fields)
                    _write(chat)
                    return True
    return False


def imports_dir() -> str:
    """<user dir>/imports — staging, the duplicate index and full raw histories."""
    path = os.path.join(os.path.dirname(_chats_dir()), "imports")
    os.makedirs(path, exist_ok=True)
    return path


def raw_path(chat_id: str) -> str:
    """Full history of an imported chat that was longer than the per-chat cap."""
    return os.path.join(imports_dir(), "raw", f"{chat_id}.jsonl")


def save_imported(chat: dict | None, *, title: str, source: dict, imported: dict,
                  messages: list[dict], created: float, updated: float) -> dict:
    """Create an imported chat (chat=None) or append newer messages to one,
    in a single write. Keeps the original dates so old chats don't all land
    under "Today"."""
    with _LOCK:
        if chat is None:
            chat = {"id": uuid.uuid4().hex[:12], "title": title, "created": created or time.time(),
                    "pinned": False, "messages": [], "source": source}
        chat["imported"] = {**(chat.get("imported") or {}), **imported}
        chat["messages"] = chat.get("messages", []) + messages
        allm = chat["messages"]
        if len(allm) > _MAX_MESSAGES:
            p = raw_path(chat["id"])
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:     # the cut-off part stays readable for the handoff
                for m in allm[:-_MAX_MESSAGES]:
                    f.write(json.dumps(m, ensure_ascii=False) + "\n")
            chat["messages"] = allm[-_MAX_MESSAGES:]
        chat["updated"] = updated or chat.get("updated") or time.time()
        _write(chat)
        return chat


def full_history(chat_id: str) -> list[dict]:
    """Every message of a chat, including any older part kept in imports/raw."""
    chat = _read(chat_id) or {}
    older = []
    p = raw_path(chat_id)
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                try:
                    older.append(json.loads(line))
                except Exception:
                    pass
    return older + chat.get("messages", [])


def set_handoff(chat_id: str, handoff: dict) -> None:
    with _LOCK:
        chat = _read(chat_id)
        if chat is None or not chat.get("imported"):
            return
        chat["imported"]["handoff"] = handoff
        _write(chat)


def update(chat_id: str, *, title: str | None = None, pinned: bool | None = None,
           space: str | None = None) -> dict | None:
    with _LOCK:
        chat = _read(chat_id)
        if chat is None:
            return None
        if space is not None:
            chat["space"] = str(space).strip()[:40] or "personal"
        if title is not None:
            chat["title"] = str(title).strip()[:120]
        if pinned is not None:
            chat["pinned"] = bool(pinned)
        _write(chat)
        return _summary(chat)


def delete_chat(chat_id: str) -> bool:
    with _LOCK:
        p = _path(chat_id)
        if p and os.path.isfile(p):
            os.remove(p)
            try:
                os.remove(raw_path(chat_id))
            except OSError:
                pass
            return True
        return False


_IMPORTED_BUDGET = 24000        # characters (~6k tokens) of recent imported turns replayed


def restore_into_brain(chat_id: str, brain) -> None:
    """Reset the brain's context and replay the chat's recent text turns, so
    resuming an old conversation picks up where it left off. Chats brought in
    from another app first get their handoff brief (goal, decisions, where it
    stands), then as many recent turns as fit the budget."""
    chat = _read(chat_id) or {}
    brain.reset_conversation()
    turns = [m for m in chat.get("messages", [])
             if m.get("kind", "text") == "text" and m.get("role") in ("user", "assistant")
             and m.get("content")]
    imp = chat.get("imported")
    if not imp:
        for m in turns[-_RESTORE_TURNS:]:
            brain.conversation_history.append({"role": m["role"], "content": str(m["content"])})
        return
    name = imp.get("name") or "another app"
    brief = (imp.get("handoff") or {}).get("text") or ""
    when = time.strftime("%d %b %Y", time.localtime(imp.get("imported_at") or time.time()))
    note = (f"[Context from CantoWork] This conversation was started in {name} and moved to CantoWork on {when}. "
            f"The earlier assistant replies below were written by {name}, not by you; its tools, files and "
            f"settings are not available here, so check anything you rely on before acting on it.")
    if brief:
        note += "\n\nSummary of the whole conversation so far:\n" + brief
    note += "\n\nThe most recent messages follow. Continue from where they leave off."
    brain.conversation_history.append({"role": "user", "content": note})
    brain.conversation_history.append({"role": "assistant", "content":
                                       f"Understood — I've read the summary and the recent messages from {name} and will carry on from there."})
    picked, used = [], 0
    for m in reversed(turns):
        text = str(m["content"])
        if len(text) > 6000:
            text = text[:6000] + "\n… (cut short)"
        if picked and used + len(text) > _IMPORTED_BUDGET:
            break
        picked.append({"role": m["role"], "content": text})
        used += len(text)
    picked.reverse()
    while picked and picked[0]["role"] != "user":   # keep user/assistant alternation after the note pair
        picked.pop(0)
    brain.conversation_history.extend(picked)
