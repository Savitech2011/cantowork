"""
CantoWork — run log with undo (what each agent run changed)

Every tool call goes through before() / after() (core/orchestrator.py and the
Agents team). Between the two, this works out what actually changed and keeps
what's needed to take it back:

  files      created · edited · deleted · moved, for any tool that names a path
             (write_file, edit_file, manage_files, edit_media, generate_* …) or
             mentions a file it wrote. Before the tool runs, files it may touch
             are copied into data/changes/blobs/<entry>; afterwards before/after
             hashes decide what happened. Undo restores the copy, moves a moved
             file back, or puts a new file in data/changes/trash (recoverable).
  skills     saving, installing or deleting a skill (a folder) — same idea.
  reminders  new reminders → undo cancels them.
  tasks      new scheduled automations → undo deletes them.
  tools      custom tools (Creator mode): new → undo deletes, edited → undo
             goes back a version, switched on → undo switches off.
  outside    sends, posts, plugin actions, commands, computer control: logged so
             the user sees them, marked "can't be undone" with the reason.

Undo refuses to overwrite a file the user changed after the agent did, unless
they confirm (force=True). Entries live in data/changes/journal.db; old ones are
pruned after RETENTION_DAYS or when backups pass MAX_BLOB_BYTES.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
import uuid

from utils.logger import get_logger

log = get_logger(__name__)

RETENTION_DAYS = 30
MAX_BLOB_BYTES = 2 * 1024 ** 3        # all backups together
MAX_FILE_BYTES = 80 * 1024 ** 2       # one file
MAX_DIR_BYTES = 120 * 1024 ** 2       # one folder (delete of a folder)
PATH_KEYS = ("path", "file_path", "filepath", "filename", "file", "target", "destination", "dest", "output",
             "output_path", "out", "save_path", "save_as", "output_file", "dst")
SOURCE_KEYS = ("source", "src", "from_path")

# tools that never change anything worth logging
READ_ONLY = {
    "read_file", "search_files", "list_skills", "load_skill", "default_web_search", "search_memory",
    "search_past_chats", "list_reminders", "analyze_video", "image_helper", "todo", "ask_user", "consult_models",
    "document_reader", "read_document", "screen_process", "stock_media", "manage_process", "image_generation_status",
}
# reading-type actions inside multi-action tools
READ_ACTIONS = {"list", "read", "search", "get", "info", "inspect", "status", "find", "browse", "mine", "view",
                "screenshot", "snapshot", "describe", "check", "preview", "export"}
OUTSIDE = {   # tool → (what it is, why it can't be undone)
    "use_plugin": ("app", "It happened in a connected app, so CantoWork can't take it back."),
    "discord": ("message", "Messages sent to other people can't be unsent from here."),
    "run_command": ("command", "Commands can't be reversed automatically. Check what they changed."),
    "run_python": ("command", "Code that ran can't be reversed automatically. Check what it changed."),
    "control_computer": ("computer", "Clicks and typing in other apps can't be undone from here."),
    "computer_use": ("computer", "Clicks and typing in other apps can't be undone from here."),
    "browser_use": ("computer", "What was done in the browser can't be undone from here."),
    "browser_control": ("computer", "What was done in the browser can't be undone from here."),
    "open_app": ("computer", "Opening apps doesn't need undoing; close them if you like."),
    "system_control": ("computer", "System changes (volume, apps, power) can't be undone from here."),
    "prospector": ("outreach", "Emails that were sent can't be unsent."),
    "canto_inbox": ("message", "Emails sent from Canto's inbox can't be unsent."),
    "share_skill": ("app", "Published skills are taken down from the Skills page, not here."),
}
_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_root_override: str | None = None


# ── storage ──────────────────────────────────────────────────────────────
def root() -> str:
    if _root_override:
        return _root_override
    from utils.paths import get_data_dir
    return os.path.join(get_data_dir(), "changes")


def _db() -> sqlite3.Connection:
    global _conn
    with _lock:
        if _conn is None:
            os.makedirs(root(), exist_ok=True)
            _conn = sqlite3.connect(os.path.join(root(), "journal.db"), check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
              id TEXT PRIMARY KEY, run_id TEXT NOT NULL, chat_id TEXT, source TEXT, run_title TEXT,
              ts REAL NOT NULL, tool TEXT, kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT,
              undo TEXT, reason TEXT, undone_at REAL, undo_note TEXT);
            CREATE INDEX IF NOT EXISTS ix_entries_run ON entries(run_id, ts);
            CREATE INDEX IF NOT EXISTS ix_entries_ts ON entries(ts);
            """)
        return _conn


def use_root(path: str | None):
    """Tests: keep the journal somewhere else."""
    global _conn, _root_override
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn, _root_override = None, path


def _blob_dir(entry_id: str) -> str:
    return os.path.join(root(), "blobs", entry_id)


def _sha(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_sig(path: str) -> str:
    h = hashlib.sha1()
    for d, dirs, files in sorted(os.walk(path)):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(d, f)
            try:
                st = os.stat(p)
            except OSError:
                continue
            h.update(f"{os.path.relpath(p, path)}|{st.st_size}|{int(st.st_mtime)}".encode())
    return h.hexdigest()


def _dir_size(path: str) -> int:
    total = 0
    for d, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(d, f))
            except OSError:
                pass
    return total


# ── run context ──────────────────────────────────────────────────────────
def _run_info(run: dict | None) -> dict:
    if run:
        return run
    try:
        from core import activity
        t = activity.current()
    except Exception:
        t = None
    if t is not None:
        return {"run_id": t.id, "chat_id": t.chat_id or "", "source": "chat"}
    return {"run_id": "bg-" + time.strftime("%Y%m%d-%H"), "chat_id": "", "source": "background"}


def _args_paths(args: dict, keys) -> list[str]:
    from core.engine import runtime
    try:
        from skills.workbench.shell import session_cwd
        cwd = session_cwd()
    except Exception:
        cwd = os.getcwd()
    out = []
    for k in keys:
        v = args.get(k)
        vals = v if isinstance(v, list) else [v]
        for x in vals:
            if isinstance(x, str) and x.strip() and len(x) < 600 and not re.match(r"^[a-z]+://", x.strip(), re.I):
                try:
                    p = runtime.resolve_path(x.strip().strip('"'), cwd)
                except Exception:
                    p = os.path.abspath(os.path.expanduser(x.strip().strip('"')))
                out.append(os.path.normpath(p))
    return list(dict.fromkeys(out))


def _action_of(args: dict) -> str:
    return str(args.get("action") or args.get("mode") or args.get("operation") or "").strip().lower()


def _snapshot(path: str, entry_id: str) -> dict:
    """What a path looks like before the tool runs (+ a copy to restore)."""
    snap = {"path": path, "existed": os.path.exists(path), "is_dir": os.path.isdir(path)}
    if not snap["existed"]:
        return snap
    try:
        if snap["is_dir"]:
            if _dir_size(path) > MAX_DIR_BYTES:
                snap["too_big"] = True
                return snap
            snap["sig"] = _dir_sig(path)
            dest = os.path.join(_blob_dir(entry_id), "dir")
            shutil.copytree(path, dest)
            snap["blob"] = dest
        else:
            size = os.path.getsize(path)
            if size > MAX_FILE_BYTES:
                snap["too_big"] = True
                snap["sha"] = ""
                return snap
            snap["sha"] = _sha(path)
            os.makedirs(_blob_dir(entry_id), exist_ok=True)
            dest = os.path.join(_blob_dir(entry_id), os.path.basename(path) or "file")
            shutil.copy2(path, dest)
            snap["blob"] = dest
    except OSError as e:
        log.debug("snapshot of %s failed: %s", path, e)
        snap["too_big"] = True
    return snap


class _Ctx:
    def __init__(self, tool, args, run):
        self.tool, self.args, self.run = tool, dict(args or {}), run
        self.t0 = time.time()
        self.snaps: list[tuple[str, dict]] = []      # (entry id, snapshot)
        self.src_paths: list[str] = []
        self.extra: dict = {}


def before(tool: str, args: dict, run: dict | None = None):
    """Call right before a tool runs. Returns a context for after() (or None)."""
    try:
        if tool in READ_ONLY:
            return None
        act = _action_of(args or {})
        if act in READ_ACTIONS and tool not in ("manage_files", "file_operations"):
            return None
        ctx = _Ctx(tool, args, _run_info(run))
        for p in _args_paths(ctx.args, PATH_KEYS):
            eid = uuid.uuid4().hex[:12]
            ctx.snaps.append((eid, _snapshot(p, eid)))
        ctx.src_paths = _args_paths(ctx.args, SOURCE_KEYS)
        for p in ctx.src_paths:                      # a move/copy source: copied too, in case it goes away
            if not any(s["path"] == p for _, s in ctx.snaps):
                eid = uuid.uuid4().hex[:12]
                ctx.snaps.append((eid, _snapshot(p, eid)))
        _before_special(ctx)
        return ctx
    except Exception as e:
        log.debug("changes.before(%s) failed: %s", tool, e)
        return None


def _orch():
    try:
        from core import web_server
        return getattr(web_server, "_orchestrator", None)
    except Exception:
        return None


def _before_special(ctx: _Ctx):
    tool, a = ctx.tool, ctx.args
    orch = _orch()
    if tool == "set_reminder" and orch is not None:
        sk = orch.skills.get("set_reminder")
        ctx.extra["reminders"] = {r.get("id") for r in getattr(sk, "_reminders", [])}
    if tool in ("schedule_task", "commit_future_action") and orch is not None:
        cm = getattr(orch, "cron_manager", None)
        ctx.extra["jobs"] = {j["id"] for j in getattr(cm, "jobs", [])}
    if tool in ("save_skill", "share_skill"):
        ctx.extra["skills"] = _skill_dirs()
        name = str(a.get("name") or "").strip()
        if name:
            try:
                from skills.skill_library import scan
                s = scan().get(name)
                if s and s["tier"] == "user":
                    eid = uuid.uuid4().hex[:12]
                    ctx.snaps.append((eid, {**_snapshot(s["dir"], eid), "skill": name}))
            except Exception:
                pass
    if tool == "creator":
        try:
            from core import creator
            tid = str(a.get("id") or a.get("tool") or "").strip()
            m = creator.manifest(tid) if tid else None
            ctx.extra["tool"] = {"id": tid, "existed": bool(m), "version": (m or {}).get("version"),
                                 "enabled": bool((m or {}).get("enabled"))}
        except Exception:
            pass


def _skill_dirs() -> dict:
    try:
        from skills.skill_library import scan
        return {s["dir"]: s["name"] for s in scan().values() if s["tier"] == "user"}
    except Exception:
        return {}


def _label(tool: str, args: dict) -> str:
    try:
        from core.activity import describe
        d = describe(tool, args or {})
        return d.get("done_label") or d.get("label") or tool
    except Exception:
        return tool.replace("_", " ")


def _pretty_path(p: str) -> str:
    home = os.path.expanduser("~")
    return ("~" + p[len(home):]) if p.lower().startswith(home.lower()) else p


def after(ctx, result) -> list[dict]:
    """Call right after the tool returns. Records what changed; returns the new entries."""
    if ctx is None:
        return []
    try:
        ok = bool(getattr(result, "success", True))
        entries = []
        if ok:
            entries += _file_entries(ctx, result)
            entries += _special_entries(ctx, result)
            if not entries and ctx.tool in OUTSIDE and _action_of(ctx.args) not in READ_ACTIONS:
                kind, why = OUTSIDE[ctx.tool]
                detail = ""
                if kind == "command":
                    detail = str(ctx.args.get("command") or ctx.args.get("code") or "")[:300]
                elif kind == "app":
                    detail = str(ctx.args.get("app") or ctx.args.get("toolkit") or "")
                if ctx.tool == "use_plugin" and not _plugin_mutates(ctx.args):
                    kind = ""
                if ctx.tool == "canto_inbox" and _action_of(ctx.args) not in ("send", "reply", "draft"):
                    kind = ""
                if kind:
                    entries.append(_entry(ctx, kind, _label(ctx.tool, ctx.args), detail, None, why))
        # backups that weren't needed
        used = {e["id"] for e in entries}
        for eid, _ in ctx.snaps:
            if eid not in used:
                shutil.rmtree(_blob_dir(eid), ignore_errors=True)
        if entries:
            _save(entries)
            _prune_soon()
        return entries
    except Exception as e:
        log.warning("changes.after(%s) failed: %s", getattr(ctx, "tool", "?"), e)
        return []


def record(tool: str, kind: str, title: str, detail: str = "", undo: dict | None = None, reason: str = "",
           run: dict | None = None) -> dict | None:
    """Log something that didn't come from a tool call's before/after pair
    (background learning, an auto-approved action, a standing reminder)."""
    try:
        ctx = _Ctx(tool, {}, _run_info(run))
        e = _entry(ctx, kind, title[:200], (detail or "")[:600], undo, reason[:300])
        _save([e])
        _prune_soon()
        return e
    except Exception as ex:
        log.debug("changes.record(%s) failed: %s", tool, ex)
        return None


def _plugin_mutates(args: dict) -> bool:
    slug = str(args.get("tool") or args.get("action") or args.get("tool_slug") or "").upper()
    return bool(re.search(r"(SEND|REPLY|FORWARD|CREATE|ADD|INSERT|UPDATE|EDIT|MODIFY|PATCH|DELETE|REMOVE|MOVE|ARCHIVE|"
                          r"TRASH|UPLOAD|POST|PUBLISH|SHARE|INVITE|SCHEDULE|CANCEL|MERGE|CLOSE|COMMENT|MARK|LABEL|"
                          r"EXECUTE|START|STOP|RENAME|APPEND|ASSIGN)", slug))


def _entry(ctx, kind, title, detail, undo, reason="", eid=None) -> dict:
    return {"id": eid or uuid.uuid4().hex[:12], "run_id": ctx.run["run_id"], "chat_id": ctx.run.get("chat_id", ""),
            "source": ctx.run.get("source", "chat"), "run_title": ctx.run.get("title", ""), "ts": time.time(),
            "tool": ctx.tool, "kind": kind, "title": title, "detail": detail, "undo": undo, "reason": reason}


def _file_entries(ctx: _Ctx, result) -> list[dict]:
    out = []
    seen = set()
    act = _action_of(ctx.args)
    moved_to = _args_paths(ctx.args, ("destination", "dest", "dst", "target")) if act in ("move", "rename") else []
    for eid, s in ctx.snaps:
        p = s["path"]
        if s.get("skill"):
            continue                                   # handled with the skills
        seen.add(os.path.normcase(p))
        now = os.path.exists(p)
        name = os.path.basename(p) or p
        if not s["existed"] and now:
            if os.path.isdir(p):
                undo = {"type": "trash", "path": p, "sig": _dir_sig(p), "is_dir": True}
                out.append(_entry(ctx, "file", f"Created the folder {name}", _pretty_path(p), undo, eid=eid))
            else:
                undo = {"type": "trash", "path": p, "sha": _sha(p)}
                out.append(_entry(ctx, "file", f"Created {name}", _pretty_path(p), undo, eid=eid))
        elif s["existed"] and not now:
            dest = next((m for m in moved_to if os.path.exists(m) and os.path.normcase(m) != os.path.normcase(p)), None)
            if dest:
                if os.path.isdir(dest) and not s["is_dir"]:
                    dest = os.path.join(dest, name)
                undo = {"type": "move_back", "path": dest, "to": p}
                out.append(_entry(ctx, "file", f"Moved {name}", f"{_pretty_path(p)} → {_pretty_path(dest)}", undo, eid=eid))
                seen.add(os.path.normcase(dest))
            elif s.get("blob"):
                undo = {"type": "restore", "path": p, "blob": s["blob"], "is_dir": s["is_dir"], "sha": "", "missing_ok": True}
                out.append(_entry(ctx, "file", f"Deleted {name}", _pretty_path(p), undo, eid=eid))
            else:
                out.append(_entry(ctx, "file", f"Deleted {name}", _pretty_path(p), None,
                                  "It was too big to keep a copy of, so it can't be restored here.", eid=eid))
        elif s["existed"] and now and not s["is_dir"] and not os.path.isdir(p):
            if s.get("too_big"):
                if os.path.getmtime(p) > ctx.t0 - 1:
                    out.append(_entry(ctx, "file", f"Edited {name}", _pretty_path(p), None,
                                      "It's too big to keep a copy of, so it can't be restored here.", eid=eid))
                continue
            new = _sha(p)
            if new != s["sha"]:
                undo = {"type": "restore", "path": p, "blob": s["blob"], "sha": new}
                out.append(_entry(ctx, "file", f"Edited {name}", _pretty_path(p), undo, eid=eid))
        elif (s["existed"] and now and s["is_dir"] and s.get("sig") and _dir_sig(p) != s["sig"] and act not in ("mkdir",)
              and os.path.normcase(p) not in {os.path.normcase(m) for m in moved_to}):   # a move's target folder: the move says it
            undo = {"type": "restore", "path": p, "blob": s["blob"], "is_dir": True, "sig": _dir_sig(p)}
            out.append(_entry(ctx, "file", f"Changed the folder {name}", _pretty_path(p), undo, eid=eid))
    # files the tool wrote that weren't named in its arguments (documents, images, videos…)
    try:
        from core import outputs
        texts = []
        for v in (getattr(result, "data", None), (getattr(result, "metadata", None) or {}).get("path"),
                  *((getattr(result, "metadata", None) or {}).get("deliver") or [])):
            if isinstance(v, str):
                texts.append(v)
        for t in texts:
            for cand in outputs.paths_in(t) + ([t] if os.path.isabs(t) and os.path.exists(t) else []):
                p = outputs._resolve(cand) if hasattr(outputs, "_resolve") else cand
                if not p or not os.path.isfile(p) or os.path.normcase(p) in seen:
                    continue
                st = os.stat(p)
                if st.st_ctime < ctx.t0 - 1 and st.st_mtime < ctx.t0 - 1:
                    continue
                seen.add(os.path.normcase(p))
                out.append(_entry(ctx, "file", f"Created {os.path.basename(p)}", _pretty_path(p),
                                  {"type": "trash", "path": p, "sha": _sha(p)}))
    except Exception as e:
        log.debug("output scan failed: %s", e)
    return out


def _special_entries(ctx: _Ctx, result) -> list[dict]:
    out, tool, a = [], ctx.tool, ctx.args
    orch = _orch()
    if "reminders" in ctx.extra and orch is not None:
        sk = orch.skills.get("set_reminder")
        for r in getattr(sk, "_reminders", []):
            if r.get("id") not in ctx.extra["reminders"]:
                out.append(_entry(ctx, "reminder", "Set a reminder", f"{r.get('message', '')} · {r.get('trigger_time', '')[:16].replace('T', ' ')}",
                                  {"type": "reminder_cancel", "id": r.get("id")}))
    if "jobs" in ctx.extra and orch is not None:
        cm = getattr(orch, "cron_manager", None)
        for j in getattr(cm, "jobs", []):
            if j["id"] not in ctx.extra["jobs"]:
                out.append(_entry(ctx, "task", f"Scheduled \"{j.get('name', 'a task')}\"", cm.cadence_text(j) if hasattr(cm, "cadence_text") else "",
                                  {"type": "job_delete", "id": j["id"]}))
    if "skills" in ctx.extra:
        now = _skill_dirs()
        before = ctx.extra["skills"]
        for d, name in now.items():
            if d not in before:
                out.append(_entry(ctx, "skill", f"Added the skill {name}", "",
                                  {"type": "trash", "path": d, "is_dir": True, "sig": _dir_sig(d)}))
        for eid, s in ctx.snaps:
            if not s.get("skill"):
                continue
            p = s["path"]
            if not os.path.exists(p) and s.get("blob"):
                out.append(_entry(ctx, "skill", f"Deleted the skill {s['skill']}", "",
                                  {"type": "restore", "path": p, "blob": s["blob"], "is_dir": True, "missing_ok": True}, eid=eid))
            elif os.path.isdir(p) and s.get("sig") and _dir_sig(p) != s["sig"]:
                out.append(_entry(ctx, "skill", f"Changed the skill {s['skill']}", "",
                                  {"type": "restore", "path": p, "blob": s["blob"], "is_dir": True, "sig": _dir_sig(p)}, eid=eid))
    if tool == "creator" and ctx.extra.get("tool", {}).get("id"):
        info = ctx.extra["tool"]
        act = _action_of(a)
        try:
            from core import creator
            m = creator.manifest(info["id"])
        except Exception:
            m = None
        name = (m or {}).get("name") or info["id"]
        if act == "write" and m:
            if not info["existed"]:
                out.append(_entry(ctx, "tool", f"Built the custom tool {name}", "", {"type": "tool_delete", "id": info["id"]}))
            elif m.get("version") != info["version"]:
                out.append(_entry(ctx, "tool", f"Changed the custom tool {name}", f"version {info['version']} → {m.get('version')}",
                                  {"type": "tool_rollback", "id": info["id"], "version": info["version"]}))
        elif act == "enable" and m and m.get("enabled") and not info["enabled"]:
            out.append(_entry(ctx, "tool", f"Switched on {name}", "", {"type": "tool_disable", "id": info["id"]}))
        elif act == "delete" and info["existed"] and not m:
            out.append(_entry(ctx, "tool", f"Deleted the custom tool {name}", "", {"type": "tool_untrash", "id": info["id"]}))
    return out


def _save(entries: list[dict]):
    with _lock:
        db = _db()
        db.executemany(
            "INSERT OR REPLACE INTO entries (id, run_id, chat_id, source, run_title, ts, tool, kind, title, detail, undo, reason) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [(e["id"], e["run_id"], e["chat_id"], e["source"], e["run_title"], e["ts"], e["tool"], e["kind"], e["title"],
              e["detail"], json.dumps(e["undo"]) if e["undo"] else None, e["reason"]) for e in entries])
        db.commit()


# ── reading ──────────────────────────────────────────────────────────────
def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    undo = json.loads(d.pop("undo") or "null")
    d["undoable"] = bool(undo) and not d.get("undone_at")
    d["can_undo"] = bool(undo)
    d["undone"] = bool(d.get("undone_at"))
    return d


def for_run(run_id: str) -> list[dict]:
    with _lock:
        rows = _db().execute("SELECT * FROM entries WHERE run_id = ? ORDER BY ts", (run_id,)).fetchall()
    return [_row(r) for r in rows]


def summary_for_run(run_id: str) -> list[dict]:
    """What the chat shows under a reply (kept small)."""
    return [{k: e[k] for k in ("id", "kind", "title", "detail", "undoable", "can_undo", "undone", "reason")}
            for e in for_run(run_id)][:60]


def runs(limit: int = 100, kind: str = "", query: str = "", before_ts: float | None = None) -> list[dict]:
    """Recent runs, newest first, each with its entries."""
    with _lock:
        db = _db()
        args: list = []
        where = []
        if before_ts:
            where.append("ts < ?")
            args.append(before_ts)
        sql = "SELECT run_id, MAX(ts) AS last, MIN(ts) AS first FROM entries"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " GROUP BY run_id ORDER BY last DESC LIMIT ?"
        ids = db.execute(sql, (*args, int(limit) * 3)).fetchall()
    out = []
    q = (query or "").lower()
    for r in ids:
        entries = for_run(r["run_id"])
        if kind:
            entries = [e for e in entries if e["kind"] == kind or (kind == "outside" and not e["can_undo"])]
        if q:
            entries = [e for e in entries if q in (e["title"] + " " + (e["detail"] or "")).lower()]
        if not entries:
            continue
        first = entries[0]
        out.append({"run_id": r["run_id"], "chat_id": first["chat_id"], "source": first["source"],
                    "title": first.get("run_title") or "", "ts": r["last"], "started": r["first"],
                    "entries": entries, "undoable": sum(1 for e in entries if e["undoable"]),
                    "usage": _usage_line(r["run_id"])})
        if len(out) >= limit:
            break
    return out


def _usage_line(run_id: str) -> str:
    """Tokens and cost of the run, from the usage ledger (core/usage.py)."""
    try:
        from core import usage
        return usage.format_cost(usage.run_summary(run_id))
    except Exception:
        return ""


def set_run_title(run_id: str, title: str):
    with _lock:
        _db().execute("UPDATE entries SET run_title = ? WHERE run_id = ? AND (run_title IS NULL OR run_title = '')",
                      (title[:120], run_id))
        _db().commit()


# ── undo ─────────────────────────────────────────────────────────────────
class UndoError(Exception):
    """str(e) is safe to show. .conflict = the file changed since (retry with force)."""
    def __init__(self, msg, conflict=False):
        super().__init__(msg)
        self.conflict = conflict


def _trash_dir(entry_id: str) -> str:
    d = os.path.join(root(), "trash", entry_id)
    os.makedirs(d, exist_ok=True)
    return d


def _to_trash(path: str, entry_id: str) -> str:
    dest = os.path.join(_trash_dir(entry_id), os.path.basename(path.rstrip("\\/")) or "item")
    n = 2
    while os.path.exists(dest):
        dest = f"{dest} ({n})"
        n += 1
    shutil.move(path, dest)
    return dest


def undo(entry_id: str, force: bool = False) -> dict:
    with _lock:
        r = _db().execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
    if not r:
        raise UndoError("That change isn't in the log any more.")
    if r["undone_at"]:
        raise UndoError("That change was already undone.")
    u = json.loads(r["undo"] or "null")
    if not u:
        raise UndoError(r["reason"] or "This change can't be undone from CantoWork.")
    note = _apply(u, entry_id, force)
    with _lock:
        _db().execute("UPDATE entries SET undone_at = ?, undo_note = ? WHERE id = ?", (time.time(), note, entry_id))
        _db().commit()
    return {"id": entry_id, "note": note}


def _apply(u: dict, entry_id: str, force: bool) -> str:
    t, p = u["type"], u.get("path", "")
    name = os.path.basename(p.rstrip("\\/")) if p else ""
    if t == "trash":
        if not os.path.exists(p):
            return f"{name} was already gone."
        same = (_dir_sig(p) == u.get("sig")) if u.get("is_dir") else (_sha(p) == u.get("sha"))
        if not same and not force:
            raise UndoError(f"{name} has changed since CantoWork made it. Undoing moves your newer version to the "
                            "CantoWork trash.", conflict=True)
        where = _to_trash(p, entry_id)
        return f"Moved {name} to the CantoWork trash ({_pretty_path(where)})."
    if t == "restore":
        blob = u.get("blob")
        if not blob or not os.path.exists(blob):
            raise UndoError("The saved copy is gone (it was cleaned up), so this can't be undone any more.")
        if os.path.exists(p):
            current_ok = (_dir_sig(p) == u.get("sig")) if u.get("is_dir") else (not u.get("sha") or _sha(p) == u.get("sha"))
            if not current_ok and not force:
                raise UndoError(f"{name} has changed again since then. Undoing replaces those newer changes "
                                "(they're kept in the CantoWork trash).", conflict=True)
            _to_trash(p, entry_id)
        elif not u.get("missing_ok") and not force:
            raise UndoError(f"{name} isn't there any more. Undo to bring back the earlier version anyway?", conflict=True)
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        if u.get("is_dir"):
            shutil.copytree(blob, p)
        else:
            shutil.copy2(blob, p)
        return f"Restored {name}."
    if t == "move_back":
        to = u["to"]
        if not os.path.exists(p):
            raise UndoError(f"{name} isn't at {_pretty_path(p)} any more, so it can't be moved back.")
        if os.path.exists(to) and not force:
            raise UndoError(f"There's already something at {_pretty_path(to)}. Undoing moves it to the CantoWork trash.",
                            conflict=True)
        if os.path.exists(to):
            _to_trash(to, entry_id)
        os.makedirs(os.path.dirname(to) or ".", exist_ok=True)
        shutil.move(p, to)
        return f"Moved {name} back to {_pretty_path(os.path.dirname(to))}."
    orch = _orch()
    if t == "reminder_cancel":
        sk = orch.skills.get("set_reminder") if orch else None
        rec = next((x for x in getattr(sk, "_reminders", []) if x.get("id") == u["id"]), None) if sk else None
        if not rec:
            return "That reminder was already gone."
        rec["status"] = "cancelled"
        sk._save_reminders()
        if rec.get("task_name") and hasattr(sk, "_delete_scheduled_task"):
            import asyncio
            try:
                asyncio.get_running_loop().create_task(sk._delete_scheduled_task(rec["task_name"]))
            except RuntimeError:
                asyncio.run(sk._delete_scheduled_task(rec["task_name"]))
        return "Cancelled the reminder."
    if t == "job_delete":
        cm = getattr(orch, "cron_manager", None) if orch else None
        if not cm or not cm.get_job(u["id"]):
            return "That task was already removed."
        cm.delete_job(u["id"])
        return "Removed the scheduled task."
    if t in ("tool_delete", "tool_rollback", "tool_disable", "tool_untrash"):
        from core import creator
        tid = u["id"]
        if t == "tool_delete":
            if creator.manifest(tid):
                creator.delete_tool(tid)
            msg = "Deleted the custom tool (it's in the tools trash folder)."
        elif t == "tool_rollback":
            creator.rollback(tid, u.get("version"))
            msg = f"Went back to version {u.get('version')} (switched off until you approve it)."
        elif t == "tool_disable":
            if creator.manifest(tid):
                creator.set_enabled(tid, False)
            msg = "Switched the custom tool off."
        else:
            trash = os.path.join(creator.ROOT, ".trash")
            cands = sorted([d for d in os.listdir(trash) if d.startswith(tid + "-")], reverse=True) if os.path.isdir(trash) else []
            if not cands or creator.manifest(tid):
                raise UndoError("The deleted tool can't be found in the tools trash folder.")
            shutil.move(os.path.join(trash, cands[0]), os.path.join(creator.ROOT, tid))
            m = creator.manifest(tid)
            if m:
                m["enabled"] = False
                creator._save_manifest(tid, m)
            msg = "Brought the custom tool back (switched off until you approve it)."
        try:
            creator.sync_orchestrator(orch)
        except Exception:
            pass
        return msg
    if t == "intent_cancel":
        from core import intents
        return "Removed the standing reminder." if intents.cancel(u["id"]) else "That standing reminder was already gone."
    if t == "learned_forget":
        from core import learning
        return learning.undo(u)
    if t == "shopify":
        from core.shopify import actions as shop_actions
        return shop_actions.undo_apply(u, force)
    raise UndoError("This kind of change can't be undone yet.")


def undo_run(run_id: str, force: bool = False) -> dict:
    """Undo everything undoable in a run, newest first. Conflicts are reported, not forced."""
    done, failed = [], []
    for e in reversed(for_run(run_id)):
        if not e["undoable"]:
            continue
        try:
            done.append({**undo(e["id"], force=force), "title": e["title"]})
        except UndoError as ex:
            failed.append({"id": e["id"], "title": e["title"], "error": str(ex), "conflict": ex.conflict})
    return {"undone": done, "failed": failed}


# ── housekeeping ─────────────────────────────────────────────────────────
_last_prune = 0.0


def _prune_soon():
    global _last_prune
    if time.time() - _last_prune > 3600:
        _last_prune = time.time()
        threading.Thread(target=prune, daemon=True).start()


def prune():
    """Forget entries older than RETENTION_DAYS and keep backups under MAX_BLOB_BYTES."""
    try:
        cutoff = time.time() - RETENTION_DAYS * 86400
        with _lock:
            old = [r["id"] for r in _db().execute("SELECT id FROM entries WHERE ts < ?", (cutoff,)).fetchall()]
            _db().execute("DELETE FROM entries WHERE ts < ?", (cutoff,))
            _db().commit()
        for eid in old:
            shutil.rmtree(_blob_dir(eid), ignore_errors=True)
            shutil.rmtree(os.path.join(root(), "trash", eid), ignore_errors=True)
        blobs = os.path.join(root(), "blobs")
        if os.path.isdir(blobs):
            items = sorted(((os.path.getmtime(os.path.join(blobs, d)), d) for d in os.listdir(blobs)))
            total = sum(_dir_size(os.path.join(blobs, d)) for _, d in items)
            for _, d in items:
                if total <= MAX_BLOB_BYTES:
                    break
                size = _dir_size(os.path.join(blobs, d))
                shutil.rmtree(os.path.join(blobs, d), ignore_errors=True)
                total -= size
    except Exception as e:
        log.debug("change log prune failed: %s", e)
