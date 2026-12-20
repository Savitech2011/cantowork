"""
CantoWork Workbench — task list

A short, visible plan for multi-step work. The agent writes the steps first,
marks one in progress at a time and ticks them off as it goes, so long jobs
stay on track and the user can see where things stand. One list per session.
"""

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok

_STATUSES = ("pending", "in_progress", "done", "cancelled")
_MARK = {"pending": "[ ]", "in_progress": "[>]", "done": "[x]", "cancelled": "[-]"}

_lists: dict[str, list[dict]] = {}


def _chat_id() -> str:
    try:
        if runtime._scope.get():      # a CantoCode thread keeps its own list (session_scope)
            return ""
        from core import activity
        t = activity.current()
        return (t.chat_id or "") if t is not None and not getattr(t, "remote", "") else ""
    except Exception:
        return ""


def _render(items: list[dict]) -> str:
    if not items:
        return "The task list is empty."
    done = sum(1 for i in items if i["status"] == "done")
    lines = [f"Tasks ({done}/{len(items)} done):"]
    lines += [f"{n}. {_MARK[i['status']]} {i['text']}" for n, i in enumerate(items, 1)]
    return "\n".join(lines)


class TodoTool(WorkbenchTool):
    tool_name = "todo"
    summary = ("Keep a step-by-step task list for work with three or more steps. 'set' "
               "writes the whole plan; 'update' changes one step's status (keep exactly "
               "one in_progress while working); 'add' appends steps; 'view' shows it; "
               "'clear' empties it.")
    params = {
        "action": {"type": "string", "enum": ["set", "update", "add", "view", "clear"]},
        "steps": {"type": "array", "description": "set/add: the steps, in order.",
                  "items": {"type": "object", "properties": {
                      "text": {"type": "string"},
                      "status": {"type": "string", "enum": list(_STATUSES)},
                  }, "required": ["text"]}},
        "step": {"type": "integer", "description": "update: step number (1-based)."},
        "status": {"type": "string", "enum": list(_STATUSES), "description": "update: new status."},
        "text": {"type": "string", "description": "update: optional new wording for the step."},
    }
    required = ["action"]

    async def run(self, confirmed, progress, action: str = "view", steps=None,
                  step: int | None = None, status: str = "", text: str = "", **_):
        # An app chat gets its own list (it used to be one list shared by every
        # chat), mirrored into the chat's task journal so the plan survives a
        # crash, a restart or a model switch (core/task_journal.py).
        chat_id = _chat_id()
        key = f"chat:{chat_id}" if chat_id else runtime.session_key()
        if key not in _lists and chat_id:
            try:
                from core import task_journal
                _lists[key] = [{"text": i["text"], "status": i.get("status", "pending")}
                               for i in task_journal.plan(chat_id) if i.get("text")]
            except Exception:
                pass
        items = _lists.setdefault(key, [])
        res = await self._apply(key, items, action, steps, step, status, text)
        if chat_id and action != "view":
            try:
                from core import task_journal
                task_journal.set_plan(chat_id, _lists.get(key, []))
            except Exception:
                pass
        return res

    async def _apply(self, key, items, action, steps, step, status, text):

        def parse(raw) -> list[dict]:
            out = []
            for s in raw or []:
                if isinstance(s, str):
                    s = {"text": s}
                t = str(s.get("text") or "").strip()
                if t:
                    st = s.get("status") if s.get("status") in _STATUSES else "pending"
                    out.append({"text": t, "status": st})
            return out

        if action == "set":
            new = parse(steps)
            if not new:
                return fail("steps is required for set.")
            _lists[key] = new
            return ok(_render(new))
        if action == "add":
            new = parse(steps)
            if not new:
                return fail("steps is required for add.")
            items.extend(new)
            return ok(_render(items))
        if action == "update":
            if not step or not 1 <= int(step) <= len(items):
                return fail(f"step must be between 1 and {len(items)}.")
            item = items[int(step) - 1]
            if status:
                if status not in _STATUSES:
                    return fail(f"status must be one of {', '.join(_STATUSES)}.")
                if status == "in_progress":
                    for other in items:
                        if other is not item and other["status"] == "in_progress":
                            other["status"] = "pending"
                item["status"] = status
            if text.strip():
                item["text"] = text.strip()
            return ok(_render(items))
        if action == "clear":
            _lists[key] = []
            return ok("Cleared the task list.")
        return ok(_render(items))
