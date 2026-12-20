"""Coding sessions saved on this computer by other agents → CantoCode threads.

Read-only: nothing under ~/.codex or ~/.claude is ever written.

Codex CLI / app — ~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl(.zst) and
~/.codex/archived_sessions/ (CODEX_HOME overrides ~/.codex). One JSON event
per line: {timestamp, type, payload}. `session_meta` carries the id, cwd and
git branch; `response_item` carries messages (role user/assistant/developer),
function_call / custom_tool_call (+ *_output), local_shell_call and reasoning.
Newer Codex versions compress sessions with zstd; reading those needs the
`zstandard` package.

Claude Code — ~/.claude/projects/<encoded folder>/<session id>.jsonl
(CLAUDE_CONFIG_DIR overrides ~/.claude). One JSON object per line; type
user/assistant lines hold {message: {content: str | [blocks]}} with text,
thinking, tool_use and tool_result blocks, plus cwd, gitBranch, timestamp.
Sub-agent lines (isSidechain) and app bookkeeping lines are skipped; a
`custom-title` / `summary` line gives the title.

Both formats are undocumented and change between versions, so every reader
is defensive: one odd line or session never sinks the scan.
"""

from __future__ import annotations

import io
import json
import os
import re
import time
from pathlib import Path

from utils.logger import get_logger

from .model import clip, finish, redact, to_ts

log = get_logger("chat_import")

CODING_SOURCES = {"codex": "Codex", "claude_code": "Claude Code", "gemini_cli": "Gemini CLI", "cursor": "Cursor"}
_MAX_FILE = 300 * 1024 ** 2           # a session file bigger than this is skipped


# ── where sessions live ──────────────────────────────────────────────────
def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _zstd():
    try:
        import zstandard  # noqa: F401
        return zstandard
    except Exception:
        return None


def codex_files() -> list[Path]:
    home = codex_home()
    out = []
    for sub in ("sessions", "archived_sessions"):
        d = home / sub
        if d.is_dir():
            out += [p for p in d.rglob("rollout-*.jsonl*") if p.suffix in (".jsonl", ".zst")]
    return out


def claude_code_files() -> list[Path]:
    d = claude_home() / "projects"
    if not d.is_dir():
        return []
    return [p for p in d.glob("*/*.jsonl")]          # one level down: sub-agent folders are skipped


def detect() -> dict:
    """What's on this computer, for the import picker (cheap: no parsing)."""
    cx = codex_files()
    cc = claude_code_files()
    compressed = sum(1 for p in cx if p.suffix == ".zst")
    return {
        "codex": {"name": "Codex", "found": len(cx), "compressed": compressed,
                  "readable": len(cx) - (compressed if not _zstd() else 0),
                  "note": "" if (not compressed or _zstd()) else
                  "Some Codex sessions are compressed and need an update to CantoWork to read."},
        "claude_code": {"name": "Claude Code", "found": len(cc), "compressed": 0, "readable": len(cc), "note": ""},
        "gemini_cli": {"name": "Gemini CLI", "found": len(gemini_cli_files()), "compressed": 0,
                       "readable": len(gemini_cli_files()), "note": ""},
        "cursor": {"name": "Cursor", "found": cursor_count(), "compressed": 0, "readable": cursor_count(), "note": ""},
    }


def _lines(path: Path):
    if path.stat().st_size > _MAX_FILE:
        return
    if path.suffix == ".zst":
        zs = _zstd()
        if not zs:
            return
        with open(path, "rb") as fh:
            reader = zs.ZstdDecompressor().stream_reader(fh)
            for line in io.TextIOWrapper(reader, encoding="utf-8", errors="replace"):
                yield line
        return
    with open(path, encoding="utf-8", errors="replace") as fh:
        yield from fh


def _json_lines(path: Path):
    for line in _lines(path):
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except Exception:
            continue


# ── tool calls in CantoCode's own words (so the work log reads naturally) ──
_PATCH_FILE = re.compile(r"^\*\*\* (?:Update|Add|Delete) File: (.+)$", re.M)


def _cmd_text(cmd) -> str:
    if isinstance(cmd, list):
        # ["bash", "-lc", "real command"] / ["powershell", "-Command", "..."]
        if len(cmd) >= 3 and cmd[1] in ("-lc", "-c", "-Command", "/c"):
            return str(cmd[2])
        return " ".join(str(c) for c in cmd)
    return str(cmd or "")


def _tool(name: str, args) -> tuple[str, dict]:
    """Map another agent's tool call to a CantoCode tool name + input."""
    a = args if isinstance(args, dict) else {}
    n = (name or "").strip()
    low = n.lower()
    if "target_file" in a and "path" not in a:                    # Cursor names the file target_file
        a = {**a, "path": a["target_file"]}
    if "absolute_path" in a and "path" not in a:                  # Gemini CLI
        a = {**a, "path": a["absolute_path"]}
    low = {"run_terminal_cmd": "bash", "run_shell_command": "bash", "replace": "edit", "search_replace": "edit",
           "codebase_search": "grep", "grep_search": "grep", "file_search": "glob", "list_dir": "ls",
           "list_directory": "ls", "search_file_content": "grep", "google_web_search": "web_search",
           "read_many_files": "read", "delete_file": "edit"}.get(low, low)
    if low in ("bash", "shell", "shell_command", "exec_command", "local_shell", "run_command", "powershell", "exec"):
        return "run_command", {"command": _cmd_text(a.get("command") or a.get("cmd") or args)[:2000]}
    if low in ("js", "python", "run_python", "repl"):                 # Codex's code cells
        code = str(a.get("code") or args or "")
        return "run_python", {"code": (f"// {a['title']}\n" if a.get("title") else "") + code[:2000]}
    if low in ("view_image", "read_image"):
        return "describe_image", {"path": a.get("path") or ""}
    if low == "wait":
        return "wait", {"seconds": round((a.get("yield_time_ms") or 30000) / 1000)}
    if low in ("read", "read_file", "view", "notebookread"):
        return "read_file", {"path": a.get("file_path") or a.get("path") or ""}
    if low in ("write", "write_file", "create_file"):
        return "write_file", {"path": a.get("file_path") or a.get("path") or ""}
    if low in ("edit", "multiedit", "str_replace", "notebookedit", "edit_file", "str_replace_based_edit_tool"):
        return "edit_file", {"path": a.get("file_path") or a.get("notebook_path") or a.get("path") or ""}
    if low == "apply_patch":
        text = args if isinstance(args, str) else a.get("input") or a.get("patch") or ""
        files = _PATCH_FILE.findall(str(text))
        return "edit_file", {"path": files[0] if files else "", **({"files": files} if len(files) > 1 else {})}
    if low in ("grep", "glob", "search", "ls", "list_dir", "find"):
        return "search_files", {"pattern": a.get("pattern") or a.get("query") or a.get("path")
                                or a.get("relative_workspace_path") or ""}
    if low in ("webfetch", "web_fetch", "fetch"):
        return "web_fetch", {"url": a.get("url") or ""}
    if low in ("websearch", "web_search", "web_search_call"):
        return "web_search", {"query": a.get("query") or a.get("search_term") or (a.get("action") or {}).get("query") or ""}
    if low in ("todowrite", "update_plan", "todo"):
        return "todo", {"action": "view"}
    if low in ("task", "agent"):
        return "spawn_subagent", {"goal": a.get("description") or a.get("prompt", "")[:120]}
    return n or "tool", {k: (v if isinstance(v, (str, int, float, bool)) else json.dumps(v, ensure_ascii=False)[:300])
                         for k, v in list(a.items())[:4]}


def _out_text(out) -> str:
    if isinstance(out, str):
        try:                                        # Codex wraps output as {"output": "...", "metadata": {...}}
            j = json.loads(out)
            if isinstance(j, dict) and "output" in j:
                return str(j["output"])
        except Exception:
            pass
        return out
    if isinstance(out, dict):
        return str(out.get("output") or out.get("content") or out.get("text") or "")
    if isinstance(out, list):
        return "\n".join(str(x.get("text") or "") if isinstance(x, dict) else str(x) for x in out)
    return ""


def _todos(args) -> list[dict]:
    a = args if isinstance(args, dict) else {}
    items = a.get("todos") or a.get("plan") or []
    out = []
    for t in items if isinstance(items, list) else []:
        if not isinstance(t, dict):
            continue
        st = str(t.get("status") or "pending")
        out.append({"content": str(t.get("content") or t.get("step") or ""),
                    "status": "completed" if st in ("completed", "done") else st})
    return out


# ── shared "noise" filters ───────────────────────────────────────────────
_CODEX_INJECTED = ("<environment_context>", "<user_instructions>", "# AGENTS.md instructions", "<turn_aborted>",
                   "<user_shell_command>", "<permissions instructions>")
_CC_INJECTED = ("<command-name>", "<command-message>", "<local-command-stdout>", "<local-command-stderr>",
                "Caveat: The messages below", "<bash-input>", "<bash-stdout>", "<bash-stderr>", "[Request interrupted")
_REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def _clean_user(text: str, injected: tuple) -> str:
    t = _REMINDER.sub("", text or "").strip()
    if not t or t.startswith(injected):
        return ""
    return t


def _session(source: str, oid: str, title: str, cwd: str, branch: str, model: str, msgs: list) -> dict | None:
    files, commands, last_error = [], [], ""
    for m in msgs:
        tool = m.get("tool") or {}
        if m["kind"] != "tool":
            continue
        name, inp = tool.get("name"), tool.get("input") or {}
        if name in ("edit_file", "write_file"):
            for f in inp.get("files") or [inp.get("path")]:
                if f and f not in files:
                    files.append(f)
        if name == "run_command" and inp.get("command"):
            commands.append(inp["command"][:200])
        if tool.get("error"):
            last_error = (tool.get("output") or "")[:600]
    conv = finish({"source": source, "original_id": oid, "title": title, "created": 0.0, "updated": 0.0,
                   "project": os.path.basename(cwd.rstrip("\\/")) if cwd else "", "messages": msgs})
    if not conv:
        return None
    conv["coding"] = {"cwd": cwd, "branch": branch, "model": model, "files": files[-40:],
                      "commands": commands[-8:], "last_error": last_error}
    return conv


# ── Codex ────────────────────────────────────────────────────────────────
def read_codex(path: Path) -> dict | None:
    oid = cwd = branch = model = ""
    msgs: list[dict] = []
    calls: dict[str, dict] = {}
    fallback: list[dict] = []                 # event_msg copies, used when there are no response_items
    for ev in _json_lines(path):
        typ = ev.get("type")
        p = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        ts = to_ts(ev.get("timestamp"))
        if typ == "session_meta":
            oid = str(p.get("id") or oid)
            cwd = str(p.get("cwd") or cwd)
            branch = str((p.get("git") or {}).get("branch") or branch)
        elif typ == "turn_context":
            model = str(p.get("model") or model)
            cwd = cwd or str(p.get("cwd") or "")
        elif typ == "response_item":
            pt = p.get("type")
            if pt == "message":
                role = p.get("role")
                text = "\n".join(str(c.get("text") or "") for c in p.get("content") or [] if isinstance(c, dict)
                                 and c.get("type") in ("input_text", "output_text", "text"))
                if role == "user":
                    text = _clean_user(text, _CODEX_INJECTED)
                    if text:
                        msgs.append({"role": "user", "kind": "text", "text": text, "ts": ts})
                elif role == "assistant" and text.strip():
                    msgs.append({"role": "assistant", "kind": "text", "text": text.strip(), "ts": ts})
            elif pt in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                if pt == "function_call":
                    try:
                        args = json.loads(p.get("arguments") or "{}")
                    except Exception:
                        args = {"input": p.get("arguments")}
                    name = p.get("name") or "tool"
                elif pt == "custom_tool_call":
                    name, args = p.get("name") or "tool", p.get("input") or ""
                elif pt == "local_shell_call":
                    name, args = "shell", {"command": (p.get("action") or {}).get("command")}
                else:
                    name, args = "web_search", {"query": (p.get("action") or {}).get("query", "")}
                cname, inp = _tool(name, args)
                m = {"role": "assistant", "kind": "tool", "text": "", "ts": ts,
                     "tool": {"name": cname, "input": inp, "output": "", "raw": name}}
                if cname == "todo":
                    m["tool"]["todos"] = _todos(args)
                msgs.append(m)
                cid = p.get("call_id") or p.get("id")
                if cid:
                    calls[cid] = m
            elif pt in ("function_call_output", "custom_tool_call_output"):
                m = calls.get(p.get("call_id"))
                if m:
                    out = _out_text(p.get("output"))
                    m["tool"]["output"] = clip(redact(out))
                    meta = p.get("output") if isinstance(p.get("output"), dict) else {}
                    try:
                        j = json.loads(p.get("output")) if isinstance(p.get("output"), str) else {}
                        meta = (j.get("metadata") if isinstance(j, dict) else None) or meta
                    except Exception:
                        pass
                    code = (meta or {}).get("exit_code")
                    if code not in (None, 0):
                        m["tool"]["error"] = True
                        m["tool"]["exit"] = code
        elif typ == "event_msg":
            pt = p.get("type")
            if pt == "user_message" and p.get("message"):
                t = _clean_user(str(p["message"]), _CODEX_INJECTED)
                if t:
                    fallback.append({"role": "user", "kind": "text", "text": t, "ts": ts})
            elif pt == "agent_message" and p.get("message"):
                fallback.append({"role": "assistant", "kind": "text", "text": str(p["message"]), "ts": ts})
    if not any(m["role"] == "user" for m in msgs) and fallback:
        msgs = fallback
    if not oid:
        oid = path.name.split(".")[0]
    return _session("codex", oid, "", cwd, branch, model, msgs)


# ── Claude Code ──────────────────────────────────────────────────────────
def read_claude_code(path: Path) -> dict | None:
    oid = path.stem
    title = cwd = branch = model = ""
    msgs: list[dict] = []
    calls: dict[str, dict] = {}
    for d in _json_lines(path):
        typ = d.get("type")
        if typ in ("custom-title",) and d.get("customTitle"):
            title = str(d["customTitle"])
            continue
        if typ == "summary" and d.get("summary") and not title:
            title = str(d["summary"])
            continue
        if typ not in ("user", "assistant") or d.get("isSidechain") or d.get("isMeta"):
            continue
        cwd = str(d.get("cwd") or cwd)
        branch = str(d.get("gitBranch") or branch)
        ts = to_ts(d.get("timestamp"))
        m = d.get("message") or {}
        content = m.get("content")
        if typ == "assistant":
            model = str(m.get("model") or model)
        if isinstance(content, str):
            if typ == "user":
                t = _clean_user(content, _CC_INJECTED)
                if t:
                    msgs.append({"role": "user", "kind": "text", "text": t, "ts": ts})
            elif content.strip():
                msgs.append({"role": "assistant", "kind": "text", "text": content.strip(), "ts": ts})
            continue
        for b in content or []:
            if not isinstance(b, dict):
                continue
            bt = b.get("type")
            if bt == "text":
                t = b.get("text") or ""
                if typ == "user":
                    t = _clean_user(t, _CC_INJECTED)
                    if t:
                        msgs.append({"role": "user", "kind": "text", "text": t, "ts": ts})
                elif t.strip():
                    msgs.append({"role": "assistant", "kind": "text", "text": t.strip(), "ts": ts})
            elif bt == "tool_use" and typ == "assistant":
                cname, inp = _tool(b.get("name") or "tool", b.get("input"))
                tm = {"role": "assistant", "kind": "tool", "text": "", "ts": ts,
                      "tool": {"name": cname, "input": inp, "output": "", "raw": b.get("name")}}
                if cname == "todo":
                    tm["tool"]["todos"] = _todos(b.get("input"))
                msgs.append(tm)
                if b.get("id"):
                    calls[b["id"]] = tm
            elif bt == "tool_result":
                tm = calls.get(b.get("tool_use_id"))
                if tm:
                    tm["tool"]["output"] = clip(redact(_out_text(b.get("content"))))
                    if b.get("is_error"):
                        tm["tool"]["error"] = True
            # thinking / redacted_thinking / image blocks are skipped
    return _session("claude_code", oid, title, cwd, branch, model, msgs)


# ── Gemini CLI ───────────────────────────────────────────────────────────
# ~/.gemini/tmp/<project>/chats/session-*.json (or .jsonl): {sessionId, startTime,
# lastUpdated, messages: [{type: user|gemini|info|error, content, toolCalls:
# [{name, args, result, status}], timestamp, model}]}. The project's folder is
# in ~/.gemini/tmp/<project>/.project_root.
def gemini_home() -> Path:
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home() / ".gemini")


def gemini_cli_files() -> list[Path]:
    d = gemini_home() / "tmp"
    if not d.is_dir():
        return []
    return [p for p in d.glob("*/chats/session-*.json*") if p.suffix in (".json", ".jsonl")]


def _gem_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(x.get("text") or "") if isinstance(x, dict) else str(x) for x in content).strip()
    return ""


def _gem_result(tc: dict) -> str:
    for r in tc.get("result") or []:
        resp = ((r or {}).get("functionResponse") or {}).get("response") or {}
        out = resp.get("output") or resp.get("error") or resp.get("content")
        if out:
            return _out_text(out)
    return str(tc.get("resultDisplay") or "")


def read_gemini_cli(path: Path) -> dict | None:
    cwd = ""
    try:
        cwd = (path.parent.parent / ".project_root").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if path.suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return None
        meta, items = (data, data.get("messages") or []) if isinstance(data, dict) else ({}, data)
    else:
        lines = list(_json_lines(path))
        meta = next((x for x in lines if isinstance(x, dict) and x.get("sessionId") and "type" not in x), {})
        items = [x for x in lines if isinstance(x, dict) and x.get("type")]
    model = ""
    msgs: list[dict] = []
    for m in items if isinstance(items, list) else []:
        if not isinstance(m, dict):
            continue
        typ, ts = m.get("type"), to_ts(m.get("timestamp"))
        if typ == "user":
            t = _gem_text(m.get("content")).strip()
            if t and not t.startswith("/"):            # slash commands aren't part of the work
                msgs.append({"role": "user", "kind": "text", "text": t, "ts": ts})
        elif typ in ("gemini", "model", "assistant"):
            model = m.get("model") or model
            for tc in m.get("toolCalls") or []:
                if not isinstance(tc, dict):
                    continue
                cname, inp = _tool(tc.get("name") or "tool", tc.get("args"))
                msgs.append({"role": "assistant", "kind": "tool", "text": "", "ts": ts,
                             "tool": {"name": cname, "input": inp, "output": clip(redact(_gem_result(tc))),
                                      "raw": tc.get("name"), **({"error": True} if tc.get("status") == "error" else {})}})
            t = _gem_text(m.get("content")).strip()
            if t:
                msgs.append({"role": "assistant", "kind": "text", "text": t, "ts": ts})
    oid = str(meta.get("sessionId") or path.stem)
    return _session("gemini_cli", oid, "", cwd, "", model, msgs)


# ── Cursor ───────────────────────────────────────────────────────────────
# Agent/composer chats live in SQLite: <Cursor>/User/globalStorage/state.vscdb,
# table cursorDiskKV — "composerData:<id>" (name, dates, bubble order) and
# "bubbleId:<composer>:<bubble>" (type 1 = user, 2 = AI; text; toolFormerData).
# Which project a chat belongs to is in workspaceStorage/<hash>/state.vscdb
# (ItemTable "composer.composerData") next to workspace.json {folder}. The
# database is opened read-only; Cursor may be running.
def cursor_home() -> Path:
    if os.environ.get("CURSOR_USER_DIR"):
        return Path(os.environ["CURSOR_USER_DIR"])
    if os.name == "nt":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Cursor" / "User"
    mac = Path.home() / "Library/Application Support/Cursor/User"
    return mac if mac.is_dir() else Path.home() / ".config/Cursor/User"


def _ro(db: Path):
    import sqlite3
    from urllib.parse import quote
    return sqlite3.connect(f"file:{quote(str(db).replace(chr(92), '/'))}?mode=ro", uri=True, timeout=2)


def _cursor_folders() -> dict[str, str]:
    """composer id → project folder."""
    out: dict[str, str] = {}
    ws = cursor_home() / "workspaceStorage"
    if not ws.is_dir():
        return out
    from urllib.parse import unquote, urlparse
    for d in ws.iterdir():
        try:
            folder = json.loads((d / "workspace.json").read_text(encoding="utf-8")).get("folder") or ""
            if not folder or not (d / "state.vscdb").is_file():
                continue
            u = urlparse(folder)
            path = unquote(u.path)
            if re.match(r"^/[A-Za-z]:", path):
                path = path[1:]
            with _ro(d / "state.vscdb") as con:
                row = con.execute("SELECT value FROM ItemTable WHERE key = 'composer.composerData'").fetchone()
            for c in (json.loads(row[0]) if row and row[0] else {}).get("allComposers") or []:
                if c.get("composerId"):
                    out[c["composerId"]] = os.path.normpath(path)
        except Exception:
            continue
    return out


def _cursor_db() -> Path:
    return cursor_home() / "globalStorage" / "state.vscdb"


def cursor_count() -> int:
    db = _cursor_db()
    if not db.is_file():
        return 0
    try:
        with _ro(db) as con:
            return con.execute("SELECT COUNT(*) FROM cursorDiskKV WHERE key LIKE 'composerData:%'").fetchone()[0]
    except Exception:
        return 0


def cursor_sessions():
    db = _cursor_db()
    if not db.is_file():
        return
    folders = _cursor_folders()
    with _ro(db) as con:
        rows = con.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'").fetchall()
        for key, value in rows:
            try:
                cd = json.loads(value) if value else None
                if not isinstance(cd, dict):
                    continue
                cid = cd.get("composerId") or key.split(":", 1)[1]
                heads = cd.get("fullConversationHeadersOnly") or []
                bubbles = []
                if heads:
                    for h in heads:
                        r = con.execute("SELECT value FROM cursorDiskKV WHERE key = ?",
                                        (f"bubbleId:{cid}:{h.get('bubbleId')}",)).fetchone()
                        if r and r[0]:
                            bubbles.append(json.loads(r[0]))
                else:
                    bubbles = cd.get("conversation") or []          # older Cursor versions kept them inline
                msgs = []
                base = to_ts(cd.get("createdAt"))
                for b in bubbles:
                    if not isinstance(b, dict):
                        continue
                    ts = to_ts(b.get("createdAt")) or base
                    if b.get("type") == 1:
                        t = (b.get("text") or "").strip()
                        if t:
                            msgs.append({"role": "user", "kind": "text", "text": t, "ts": ts})
                        continue
                    tf = b.get("toolFormerData") or {}
                    if tf.get("name"):
                        try:
                            args = json.loads(tf.get("rawArgs") or tf.get("params") or "{}")
                        except Exception:
                            args = {}
                        cname, inp = _tool(tf["name"], args)
                        res = tf.get("result")
                        try:
                            res = json.loads(res) if isinstance(res, str) and res[:1] in "{[" else res
                        except Exception:
                            pass
                        msgs.append({"role": "assistant", "kind": "tool", "text": "", "ts": ts,
                                     "tool": {"name": cname, "input": inp, "output": clip(redact(_out_text(res))),
                                              "raw": tf["name"], **({"error": True} if tf.get("status") == "error" else {})}})
                    t = (b.get("text") or "").strip()
                    if t:
                        msgs.append({"role": "assistant", "kind": "text", "text": t, "ts": ts})
                conv = _session("cursor", cid, cd.get("name") or "", folders.get(cid, ""), "", "", msgs)
                if conv:
                    conv["updated"] = to_ts(cd.get("lastUpdatedAt")) or conv["updated"]
                    yield conv
            except Exception as e:
                log.warning("[IMPORT] skipped a Cursor chat: %s", e)


READERS = {"codex": (codex_files, read_codex), "claude_code": (claude_code_files, read_claude_code),
           "gemini_cli": (gemini_cli_files, read_gemini_cli)}


def sessions(source: str, max_age_days: float | None = None):
    """Yield normalized sessions for one source, newest files first."""
    if source == "cursor":
        convs = sorted(cursor_sessions(), key=lambda c: -c["updated"])
        cutoff = time.time() - max_age_days * 86400 if max_age_days else 0
        yield from (c for c in convs if c["updated"] >= cutoff)
        return
    list_files, read = READERS[source]
    files = list_files()
    if source == "codex" and not _zstd():
        files = [p for p in files if p.suffix != ".zst"]
    files.sort(key=lambda p: -p.stat().st_mtime)
    cutoff = time.time() - max_age_days * 86400 if max_age_days else 0
    for p in files:
        try:
            if cutoff and p.stat().st_mtime < cutoff:
                continue
            conv = read(p)
        except Exception as e:
            log.warning("[IMPORT] skipped %s session %s: %s", source, p.name, e)
            continue
        if conv:
            yield conv


# ── instruction files → suggested memories ───────────────────────────────
def instruction_files() -> list[dict]:
    """Global instructions the user gave their coding agents (AGENTS.md / CLAUDE.md)."""
    out = []
    for path, app in ((codex_home() / "AGENTS.md", "Codex"), (claude_home() / "CLAUDE.md", "Claude Code"),
                      (gemini_home() / "GEMINI.md", "Gemini CLI")):
        try:
            if path.is_file() and 0 < path.stat().st_size < 200_000:
                out.append({"app": app, "path": str(path), "text": path.read_text(encoding="utf-8", errors="replace")})
        except OSError:
            pass
    return out
