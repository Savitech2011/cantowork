"""Import jobs: upload → read (staged) → user picks chats → commit into chat_store.

Reading never loads a whole export into memory: each conversation is parsed
one at a time and written as one line of staging/<job>/convs.jsonl, with its
byte offset kept so the chosen ones can be read back at commit.

Importing the same export again is safe: index.json maps
"<source>:<original id>" to the CantoWork chat. A chat already imported is
skipped, gets only its new messages if it grew in the other app, and is never
touched once the user has continued it in CantoWork.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading
import time
import uuid
import zipfile

from core import chat_store
from utils.logger import get_logger

from . import chatgpt, claude_ai, gemini_takeout, generic
from .model import SOURCES, iter_json_array, peek_first, preview

log = get_logger("chat_import")

MAX_UPLOAD = 5 * 1024 ** 3            # 5 GB, the same ceiling Gemini uses
_MAX_MEMBER = 4 * 1024 ** 3           # one file inside the zip, uncompressed
_MAX_MEMBERS = 200_000
_MAX_IMAGE = 50 * 1024 ** 2
_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_CONV_FILE = re.compile(r"(^|/)conversations(-\d+)?\.json$", re.I)
_STAGING_TTL = 24 * 3600

_LOCK = threading.RLock()
_jobs: dict[str, dict] = {}


# ── paths & small stores ────────────────────────────────────────────────
def _staging_root() -> str:
    p = os.path.join(chat_store.imports_dir(), "staging")
    os.makedirs(p, exist_ok=True)
    return p


def _load(name: str, default):
    p = os.path.join(chat_store.imports_dir(), name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(name: str, data) -> None:
    p = os.path.join(chat_store.imports_dir(), name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, p)


def _clean_old_staging() -> None:
    root = _staging_root()
    now = time.time()
    for d in os.listdir(root):
        p = os.path.join(root, d)
        try:
            if now - os.path.getmtime(p) > _STAGING_TTL and d not in _jobs:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


# ── jobs ────────────────────────────────────────────────────────────────
def new_job(filename: str) -> tuple[dict, str]:
    """A job + the path the upload should be streamed to."""
    _clean_old_staging()
    jid = uuid.uuid4().hex[:12]
    folder = os.path.join(_staging_root(), jid)
    os.makedirs(folder, exist_ok=True)
    ext = os.path.splitext(filename or "")[1].lower()[:10] or ".bin"
    job = {"id": jid, "state": "uploading", "filename": os.path.basename(filename or "")[:160],
           "source": "", "source_name": "", "conversations": [], "done": 0, "total": 0,
           "error": "", "result": None, "created": time.time(), "_dir": folder, "_offsets": {}}
    with _LOCK:
        _jobs[jid] = job
    return job, os.path.join(folder, "upload" + ext)


def public(job: dict) -> dict:
    return {k: v for k, v in job.items() if not k.startswith("_")}


def get(jid: str) -> dict | None:
    return _jobs.get(jid)


def fail(job: dict, msg: str) -> None:
    job["state"] = "error"
    job["error"] = msg


def drop(jid: str) -> None:
    job = _jobs.pop(jid, None)
    if job:
        shutil.rmtree(job["_dir"], ignore_errors=True)


# ── reading an upload ───────────────────────────────────────────────────
def _open_text(zf: zipfile.ZipFile | None, member: str | None, path: str):
    if zf is not None:
        return io.TextIOWrapper(zf.open(member), encoding="utf-8", errors="replace")
    return open(path, encoding="utf-8", errors="replace")


def _sniff(first) -> str:
    if chatgpt.looks_like(first):
        return "chatgpt"
    if claude_ai.looks_like(first):
        return "claude"
    return "generic"


def _conversations(path: str, job: dict):
    """Yield (source, conversation) for everything readable in the upload."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_MEMBERS:
                raise ValueError("That zip has too many files in it to be a chat export.")
            for i in infos:
                if i.filename.startswith(("/", "\\")) or ".." in i.filename.replace("\\", "/").split("/"):
                    raise ValueError("That zip has unsafe file paths in it, so it wasn't opened.")
            gem = [i for i in infos if gemini_takeout.is_gemini_path(i.filename)]
            if gem:                              # Google Takeout: Gemini activity (JSON preferred over HTML)
                pick = next((i for i in gem if i.filename.lower().endswith(".json")), gem[0])
                if pick.file_size > _MAX_MEMBER:
                    raise ValueError(f"{pick.filename} is too big to read.")
                with _open_text(zf, pick.filename, path) as f:
                    for c in gemini_takeout.read(f.read(), pick.filename):
                        yield "gemini", c
                return
            convs = [i for i in infos if _CONV_FILE.search(i.filename.replace("\\", "/"))]
            others = [i for i in infos if not convs and i.filename.lower().endswith((".json", ".md", ".markdown", ".txt"))
                      and not i.is_dir()]
            for info in convs + others:
                if info.file_size > _MAX_MEMBER:
                    raise ValueError(f"{info.filename} is too big to read.")
            for info in convs:
                with _open_text(zf, info.filename, path) as f:
                    src = _sniff(peek_first(f))
                with _open_text(zf, info.filename, path) as f:
                    yield from _read_list(f, src)
            for info in others[:5000]:
                with _open_text(zf, info.filename, path) as f:
                    yield from _read_other(f, os.path.basename(info.filename))
        return
    low = (job.get("filename") or path).lower()
    if low.endswith((".json", ".html", ".htm")):
        with open(path, encoding="utf-8", errors="replace") as f:
            head = f.read(4096)
        if low.endswith((".html", ".htm")) or '"header": "Gemini' in head or '"header":"Gemini' in head \
                or '"header": "Bard' in head:
            with open(path, encoding="utf-8", errors="replace") as f:
                for c in gemini_takeout.read(f.read(), "MyActivity" + (".json" if low.endswith(".json") else ".html")):
                    yield "gemini", c
            return
    if low.endswith(".json"):
        with open(path, encoding="utf-8", errors="replace") as f:
            src = _sniff(peek_first(f))
        if src in ("chatgpt", "claude"):
            with open(path, encoding="utf-8", errors="replace") as f:
                yield from _read_list(f, src)
            return
    with open(path, encoding="utf-8", errors="replace") as f:
        yield from _read_other(f, job.get("filename") or "chat.txt")


def _read_list(f, src: str):
    if src == "generic":
        yield from _read_other(f, "conversations.json")
        return
    parse = chatgpt.parse if src == "chatgpt" else claude_ai.parse
    for item in iter_json_array(f):
        try:
            c = parse(item)
        except Exception as e:                # one odd conversation never sinks the import
            log.warning("[IMPORT] skipped a %s conversation: %s", src, e)
            continue
        if c:
            yield src, c


def _read_other(f, name: str):
    text = f.read(50 * 1024 ** 2)
    if name.lower().endswith(".json"):
        try:
            data = json.loads(text.lstrip("﻿"))
        except Exception:
            return
        for c in generic.parse_json(data):
            yield "generic", c
        return
    for c in generic.parse_text(text, name):
        yield "generic", c


def read_upload(job: dict, path: str) -> None:
    """Runs in a worker thread: stage every conversation and list them for the picker."""
    job["state"] = "reading"
    out = os.path.join(job["_dir"], "convs.jsonl")
    index = _load("index.json", {})
    sources = set()
    try:
        with open(out, "w", encoding="utf-8") as w:
            for n, (src, conv) in enumerate(_conversations(path, job)):
                key = f"c{n}"
                job["_offsets"][key] = w.tell()
                w.write(json.dumps(conv, ensure_ascii=False) + "\n")
                p = preview(conv, key)
                p["already"] = f"{src}:{conv['original_id']}" in index
                job["conversations"].append(p)
                sources.add(src)
                job["total"] = len(job["conversations"])
        if not job["conversations"]:
            fail(job, "We couldn't find any chats in that file. For ChatGPT or Claude, upload the .zip from the export email as it is.")
            return
        src = next((s for s in ("chatgpt", "claude", "gemini") if s in sources), "generic")
        job["source"], job["source_name"] = src, SOURCES[src]
        job["conversations"].sort(key=lambda c: -c["updated"])
        job["state"] = "ready"
        log.info("[IMPORT] %s: %d conversations from %s", job["id"], job["total"], src)
    except ValueError as e:
        fail(job, str(e))
    except zipfile.BadZipFile:
        fail(job, "That zip file is damaged. Try downloading the export again.")
    except Exception as e:
        log.exception("[IMPORT] reading failed")
        fail(job, f"We couldn't read that file ({str(e)[:120]}).")


def new_local_job(source: str) -> dict:
    """A job that reads coding sessions saved on this computer (Codex / Claude Code)."""
    from .coding import CODING_SOURCES
    job, _ = new_job(f"{CODING_SOURCES[source]} sessions on this computer")
    job["source"], job["source_name"], job["local"] = source, CODING_SOURCES[source], True
    return job


def read_local(job: dict) -> None:
    """Runs in a worker thread: stage the sessions for the picker."""
    from .coding import sessions
    job["state"] = "reading"
    out = os.path.join(job["_dir"], "convs.jsonl")
    index = _load("index.json", {})
    try:
        with open(out, "w", encoding="utf-8") as w:
            for n, conv in enumerate(sessions(job["source"])):
                key = f"c{n}"
                job["_offsets"][key] = w.tell()
                w.write(json.dumps(conv, ensure_ascii=False) + "\n")
                p = preview(conv, key)
                info = conv.get("coding") or {}
                p.update(already=f"{conv['source']}:{conv['original_id']}" in index, folder=info.get("cwd") or "",
                         branch=info.get("branch") or "", files=len(info.get("files") or []))
                job["conversations"].append(p)
                job["total"] = len(job["conversations"])
        if not job["conversations"]:
            fail(job, f"No {job['source_name']} sessions were found on this computer.")
            return
        job["conversations"].sort(key=lambda c: -c["updated"])
        job["state"] = "ready"
        log.info("[IMPORT] %s: %d local %s sessions", job["id"], job["total"], job["source"])
    except Exception as e:
        log.exception("[IMPORT] local scan failed")
        fail(job, f"We couldn't read the {job['source_name']} sessions ({str(e)[:120]}).")


def _commit_coding(conv: dict, index: dict, stats: dict, thread_ids: list) -> tuple[float, str]:
    from . import threads
    ikey = f"{conv['source']}:{conv['original_id']}"
    had = index.get(ikey)
    th = threads.load_thread(had["thread_id"]) if had and had.get("thread_id") else None
    n_src = len(conv["messages"])
    if th:
        if threads.continued(th) or (th.get("imported") or {}).get("continued"):
            stats["kept"] += 1
        elif n_src > had.get("count", 0):
            threads.save_thread(conv, th)
            had["count"] = n_src
            stats["updated"] += 1
        else:
            stats["skipped"] += 1
        return 0.0, ""
    th = threads.save_thread(conv)
    index[ikey] = {"thread_id": th["id"], "count": n_src}
    thread_ids.append(th["id"])
    stats["imported"] += 1
    return conv["updated"], th["id"]


# ── committing ──────────────────────────────────────────────────────────
class _Images:
    """Copies pictures referenced by a ChatGPT export into CantoWork's uploads."""

    def __init__(self, path: str):
        self.zf = zipfile.ZipFile(path) if zipfile.is_zipfile(path) else None
        self.names = [i for i in (self.zf.infolist() if self.zf else [])
                      if i.filename.lower().endswith(_IMAGE_EXT) and i.file_size <= _MAX_IMAGE]

    def copy(self, pointer: str) -> dict | None:
        if not self.zf or not pointer:
            return None
        pid = pointer.split("/")[-1]
        hit = next((i for i in self.names if os.path.basename(i.filename).startswith(pid)), None)
        if not hit:
            return None
        from core import attachments as att
        name = att.safe_name(os.path.basename(hit.filename))
        uid, dest = att.new_upload_path(name)
        with self.zf.open(hit) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out)
        d = att.describe(uid, dest, name)
        return {k: d[k] for k in ("id", "name", "kind", "mime", "size", "url")}

    def close(self):
        if self.zf:
            self.zf.close()


def _to_messages(conv: dict, images: _Images) -> list[dict]:
    out = []
    for m in conv["messages"]:
        meta: dict = {"imp": 1}
        atts = [a for a in (images.copy(p) for p in m.get("images") or []) if a]
        if atts:
            meta["attachments"] = atts
        missing = len(m.get("images") or []) - len(atts)
        if m.get("files"):
            meta["files"] = m["files"][:20]
        if missing > 0:
            meta["missing_images"] = missing
        if m["kind"] == "tool":
            meta["tool"] = m.get("tool") or {}
        out.append({"id": uuid.uuid4().hex[:10], "role": m["role"], "kind": m["kind"],
                    "content": m.get("text") or "", "ts": m.get("ts") or conv["created"], "meta": meta})
    return out


def commit(job: dict, keys: list[str]) -> None:
    """Runs in a worker thread: write the chosen conversations into chat_store."""
    job["state"] = "importing"
    job["done"], job["total"] = 0, len(keys)
    stats = {"imported": 0, "updated": 0, "skipped": 0, "kept": 0}
    chat_ids: list[str] = []
    thread_ids: list[str] = []
    latest = (0.0, "")
    path = next((os.path.join(job["_dir"], f) for f in os.listdir(job["_dir"]) if f.startswith("upload")), "")
    images = _Images(path) if path else None
    try:
        with chat_store._LOCK:
            index = _load("index.json", {})
        with open(os.path.join(job["_dir"], "convs.jsonl"), encoding="utf-8") as f:
            for key in keys:
                off = job["_offsets"].get(key)
                if off is None:
                    continue
                f.seek(off)
                conv = json.loads(f.readline())
                if conv.get("coding"):                       # Codex / Claude Code → a CantoCode thread
                    upd, tid = _commit_coding(conv, index, stats, thread_ids)
                    if tid and upd >= latest[0]:
                        latest = (upd, tid)
                    job["done"] += 1
                    continue
                src = conv["source"]
                ikey = f"{src}:{conv['original_id']}"
                had = index.get(ikey)
                existing = chat_store.get_chat(had["chat_id"]) if had else None
                n_src = len(conv["messages"])
                imported = {"from": src, "name": SOURCES.get(src, "Other app"), "original_id": conv["original_id"],
                            "imported_at": time.time(), "message_count": n_src, "import_id": job["id"]}
                if existing:
                    if (existing.get("imported") or {}).get("continued"):
                        stats["kept"] += 1                   # the user carried it on here: leave it alone
                    elif n_src > had.get("count", 0):
                        newer = conv["messages"][had.get("count", 0):]
                        chat_store.save_imported(existing, title=existing.get("title") or conv["title"], source=existing.get("source") or {},
                                                 imported={**imported, "import_id": existing["imported"].get("import_id", job["id"])},
                                                 messages=_to_messages({**conv, "messages": newer}, images),
                                                 created=existing.get("created", 0), updated=conv["updated"])
                        had["count"] = n_src
                        stats["updated"] += 1
                    else:
                        stats["skipped"] += 1
                else:
                    chat = chat_store.save_imported(
                        None, title=conv["title"], source={"imported": src, "name": SOURCES.get(src, "Other app")},
                        imported=imported, messages=_to_messages(conv, images),
                        created=conv["created"], updated=conv["updated"])
                    index[ikey] = {"chat_id": chat["id"], "count": n_src}
                    chat_ids.append(chat["id"])
                    stats["imported"] += 1
                    if conv["updated"] >= latest[0]:
                        latest = (conv["updated"], chat["id"])
                job["done"] += 1
                if job["done"] % 25 == 0:
                    _save("index.json", index)
        _save("index.json", index)
        if chat_ids or thread_ids:
            record_history({"id": job["id"], "source": job["source"], "name": job["source_name"],
                            "file": job["filename"], "at": time.time(), "chat_ids": chat_ids,
                            **({"thread_ids": thread_ids, "kind": "code"} if thread_ids else {})})
        job["result"] = {**stats, "latest": latest[1], "code": bool(job.get("local"))}
        job["state"] = "done"
        log.info("[IMPORT] %s committed: %s", job["id"], stats)
    except Exception as e:
        log.exception("[IMPORT] commit failed")
        fail(job, f"The import stopped part way ({str(e)[:120]}). Chats imported so far were kept; run it again to finish.")
        if "index" in locals():
            _save("index.json", index)
    finally:
        if images:
            images.close()
    if job["state"] == "done":
        shutil.rmtree(job["_dir"], ignore_errors=True)   # the export isn't kept once its chats are in


# ── past imports ────────────────────────────────────────────────────────
def record_history(entry: dict) -> None:
    hist = _load("history.json", [])
    hist.insert(0, entry)
    _save("history.json", hist[:200])


def history() -> list[dict]:
    out = []
    for h in _load("history.json", []):
        base = {k: h.get(k) for k in ("id", "source", "name", "file", "at")} | {"kind": h.get("kind", "chats")}
        if h.get("kind") == "memory":
            out.append(base | {"count": h.get("count", 0)})
            continue
        if h.get("kind") == "code":
            from . import threads
            alive = [t for t in h.get("thread_ids", []) if threads.load_thread(t) is not None]
            if alive:
                out.append(base | {"count": len(alive)})
            continue
        alive = [cid for cid in h.get("chat_ids", []) if chat_store.get_chat(cid) is not None]
        if alive:
            out.append(base | {"count": len(alive)})
    return out


def undo(import_id: str) -> dict:
    """Delete the chats an import created (chats the user has since continued
    are kept), or forget the facts a memory import added."""
    hist = _load("history.json", [])
    entry = next((h for h in hist if h.get("id") == import_id), None)
    if not entry:
        return {"removed": 0, "kept": 0}
    if entry.get("kind") == "memory":
        from . import memory_import
        removed = memory_import.remove(import_id)
        _save("history.json", [h for h in hist if h.get("id") != import_id])
        return {"removed": removed, "kept": 0, "kind": "memory"}
    removed = kept = 0
    index = _load("index.json", {})
    if entry.get("kind") == "code":
        from . import threads
        gone = set()
        for tid in entry.get("thread_ids", []):
            th = threads.load_thread(tid)
            if th is None:
                continue
            if threads.continued(th):
                kept += 1
                continue
            threads.delete_thread(tid)
            gone.add(tid)
            removed += 1
        _save("index.json", {k: v for k, v in index.items() if v.get("thread_id") not in gone})
        _save("history.json", [h for h in hist if h.get("id") != import_id])
        return {"removed": removed, "kept": kept, "kind": "code"}
    for cid in entry.get("chat_ids", []):
        chat = chat_store.get_chat(cid)
        if chat is None:
            continue
        if (chat.get("imported") or {}).get("continued"):
            kept += 1
            continue
        chat_store.delete_chat(cid)
        removed += 1
    index = {k: v for k, v in index.items() if v.get("chat_id") not in set(entry.get("chat_ids", [])) or
             (chat_store.get_chat(v["chat_id"]) is not None)}
    _save("index.json", index)
    _save("history.json", [h for h in hist if h.get("id") != import_id])
    return {"removed": removed, "kept": kept}
