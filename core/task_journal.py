"""
CantoWork — task journal (long-running work that survives interruptions).

A chat turn used to live only in memory: the objective, the plan (todo tool)
and which steps were done vanished if a model failed for good, the app
crashed or the PC restarted — and replaying the chat afterwards only brings
back the text messages, not the tool work in between. So "continue" started
the whole task again.

Each app chat now keeps a small JSON journal in data/tasks/<chat_id>.json:

  objective   what the user asked for (kept when they say "continue")
  plan        the todo list, mirrored here by the todo tool
  steps       recent tool steps: which tool, ok/failed, a one-line note
  status      running | done | paused | interrupted
  rounds      tool rounds so far (across resumes)

The brain pins a short summary of the journal to every request while a task
is open (core/brain.py), so the objective and progress stay in front of the
model however long the conversation gets, whichever model is answering. On
start-up, tasks that were still "running" are marked interrupted and the
chat gets a Resume button.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

_lock = threading.Lock()
_cache: dict[str, dict] = {}
MAX_STEPS = 60

_CONTINUE = re.compile(r"^\s*(continue|resume|go on|keep going|carry on|proceed|finish (it|the task)|"
                       r"continue the (interrupted )?task|pick up where you left off|try again|retry)\b", re.I)


def _dir() -> str:
    d = os.path.join(get_data_dir(), "tasks")
    os.makedirs(d, exist_ok=True)
    return d


def _path(chat_id: str) -> str:
    safe = re.sub(r"[^\w-]", "_", str(chat_id))[:80]
    return os.path.join(_dir(), f"{safe}.json")


def load(chat_id: str) -> dict | None:
    if not chat_id:
        return None
    with _lock:
        if chat_id in _cache:
            return _cache[chat_id]
        try:
            with open(_path(chat_id), encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            st = None
        if st is not None:
            _cache[chat_id] = st
        return st


def _save(chat_id: str, st: dict):
    st["updated"] = time.time()
    with _lock:
        _cache[chat_id] = st
        tmp = _path(chat_id) + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f, ensure_ascii=False, indent=1)
            os.replace(tmp, _path(chat_id))
        except OSError as e:
            log.warning("task journal not saved: %s", e)


def is_continuation(text: str) -> bool:
    return bool(_CONTINUE.match(text or ""))


def begin(chat_id: str, user_text: str) -> dict | None:
    """A turn starts. A 'continue' keeps the open task; anything else that
    isn't a short follow-up starts a new objective."""
    if not chat_id:
        return None
    st = load(chat_id) or {}
    open_task = st.get("status") in ("running", "interrupted", "paused") and st.get("objective")
    if open_task and (is_continuation(user_text) or len((user_text or "").strip()) < 25):
        st["resumed"] = int(st.get("resumed", 0)) + (1 if st.get("status") == "interrupted" else 0)
    else:
        st = {"objective": (user_text or "").strip()[:2000], "plan": [], "steps": [], "rounds": 0,
              "started": time.time(), "resumed": 0}
    st["status"] = "running"
    _save(chat_id, st)
    return st


def step(chat_id: str, tool: str, ok: bool, note: str = ""):
    st = load(chat_id)
    if not st:
        return
    st.setdefault("steps", []).append({"t": round(time.time()), "tool": tool, "ok": bool(ok),
                                        "note": " ".join(str(note or "").split())[:160]})
    st["steps"] = st["steps"][-MAX_STEPS:]
    st["rounds"] = int(st.get("rounds", 0)) + 1
    _save(chat_id, st)


def set_plan(chat_id: str, items: list[dict]):
    st = load(chat_id)
    if not st:
        return
    st["plan"] = [{"text": str(i.get("text", ""))[:200], "status": i.get("status", "pending")} for i in items][:40]
    _save(chat_id, st)


def plan(chat_id: str) -> list[dict]:
    st = load(chat_id) or {}
    return list(st.get("plan") or [])


def open_steps(chat_id: str) -> list[str]:
    return [i["text"] for i in plan(chat_id) if i.get("status") in ("pending", "in_progress")]


def finish(chat_id: str, status: str = "done", note: str = ""):
    st = load(chat_id)
    if not st:
        return
    if status == "done" and open_steps(chat_id):
        status = "paused"          # the answer came back but the plan isn't finished
    st["status"] = status
    if note:
        st["last_note"] = note[:500]
    _save(chat_id, st)


def set_persistent(chat_id: str, data: dict):
    """Persistent mode state (core/persistent.py), so a long run survives a restart."""
    st = load(chat_id)
    if not st:
        return
    st["persistent"] = dict(data or {})
    _save(chat_id, st)


def persistent_state(chat_id: str) -> dict | None:
    st = load(chat_id) or {}
    p = st.get("persistent")
    return p if isinstance(p, dict) else None


def pinned_note(chat_id: str) -> str:
    """Short context block pinned to every request while a task is open."""
    st = load(chat_id)
    if not st or st.get("status") not in ("running", "interrupted", "paused"):
        return ""
    has_plan = bool(st.get("plan"))
    if not has_plan and int(st.get("rounds", 0)) < 6 and not st.get("resumed"):
        return ""           # short turns don't need it — the history has everything
    lines = ["--- CURRENT TASK (kept across interruptions and model switches) ---",
             f"Objective: {st.get('objective', '')[:1200]}"]
    if st.get("resumed"):
        lines.append("This task was interrupted before and is being resumed: continue from the progress below. "
                     "Don't redo steps that already succeeded; re-check only what may have changed.")
    if has_plan:
        mark = {"pending": "[ ]", "in_progress": "[>]", "done": "[x]", "cancelled": "[-]"}
        lines.append("Plan:")
        lines += [f"  {mark.get(i.get('status'), '[ ]')} {i.get('text')}" for i in st["plan"]]
    recent = st.get("steps", [])[-10:]
    if recent:
        lines.append(f"Recent steps ({st.get('rounds', 0)} so far):")
        lines += [f"  - {s['tool']} {'ok' if s['ok'] else 'FAILED'}{': ' + s['note'] if s.get('note') else ''}"
                  for s in recent]
    if st.get("last_note"):
        lines.append(f"Last note: {st['last_note']}")
    return "\n".join(lines)


def recover_interrupted() -> list[str]:
    """At start-up: tasks still marked running were cut off by a crash or a
    shutdown. Mark them interrupted and return their chat ids."""
    out = []
    try:
        names = os.listdir(_dir())
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json"):
            continue
        cid = n[:-5]
        st = load(cid)
        if st and st.get("status") == "running":
            st["status"] = "interrupted"
            st["last_note"] = "CantoWork closed or crashed while this task was running."
            _save(cid, st)
            out.append(cid)
    return out
