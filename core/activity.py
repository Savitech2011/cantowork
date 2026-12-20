"""
CantoWork — live agent activity

Every chat turn the agent works on gets a `Turn`: a server-side record of
what the agent is doing right now (friendly steps such as "Searching the web"
or "<Gmail logo> Fetching emails", the sources it read, the text it streamed
and any card waiting on the user, like "Connect Gmail" or "Approve a paid
action").

The turn lives here, not in the browser page, so the app can switch tabs,
open CantoCode or reload and then pick the turn back up exactly where it is
(`snapshot()` / `live_turns()`). When the turn ends, its steps are saved with
the reply, so the "Worked for 1m 12s" trail stays in the chat history.

Skills reach the running turn through `current()` (a ContextVar set by the
web server for the duration of the turn).
"""

from __future__ import annotations

import asyncio
import json
import contextvars
import os
import re
import time
import uuid
from typing import Awaitable, Callable
from urllib.parse import urlparse

_CURRENT: contextvars.ContextVar["Turn | None"] = contextvars.ContextVar("cw_turn", default=None)
_LIVE: dict[str, "Turn"] = {}          # chat_id -> running turn

MAX_STEPS = 120
MAX_NOTE = 1200


def current() -> "Turn | None":
    return _CURRENT.get()


def live_turns() -> list[dict]:
    return [t.snapshot() for t in _LIVE.values()]


def get(chat_id: str) -> "Turn | None":
    return _LIVE.get(chat_id)


def resolve(chat_id: str, step_id: str, value) -> bool:
    """A user answered a card (connect / approve) in the chat."""
    t = _LIVE.get(chat_id)
    return bool(t and t.resolve(step_id, value))


# Brain / orchestrator status lines that are plumbing, not progress.
_PLUMBING = re.compile(
    r"^(Processing query|Analyzing screen|Thinking with|Core model rerouted|Accessing modules|"
    r"Module '|Synthesizing|Finalizing|Wrapping up|Confirmed routine|Thinking\.*$)", re.I)



def _args_key(args) -> str:
    try:
        return json.dumps(args or {}, sort_keys=True, default=str)[:500]
    except Exception:
        return str(args)[:500]

class Turn:
    def __init__(self, chat_id: str, emit: Callable[[dict], Awaitable[None]]):
        self.id = uuid.uuid4().hex[:10]
        self.chat_id = chat_id
        self.started = time.time()
        self.steps: list[dict] = []
        self.draft = ""
        self._emit = emit
        self._running: str | None = None      # id of the tool step in progress (the newest one)
        # every tool step still running, oldest first: (step id, tool, args key).
        # Read-only tools can run at the same time (core/parallel_tools.py).
        self._open_tools: list[tuple[str, str, str]] = []
        self._waits: dict[str, asyncio.Future] = {}
        self._token = None
        self._closed = False                  # ended or stopped: nothing more goes to the app
        self.files: list[dict] = []           # documents made this turn (core/outputs.py)
        self._file_keys: set = set()
        self._pinned: set = set()             # files that always go with the reply
        self.persistent: dict | None = None   # Persistent mode status (core/persistent.py)

    # ── lifecycle ────────────────────────────────────────────────────────
    def __enter__(self):
        if self.chat_id:
            _LIVE[self.chat_id] = self
        self._token = _CURRENT.set(self)
        self._send({"type": "turn", "op": "start", "turn": self.snapshot()})
        return self

    def close(self):
        """No more live events: the reply (with the saved trail) or Stop
        ends the turn on screen, and a late update — like the 'Declined'
        of a card Stop cancelled — must not reopen it as 'Thinking'."""
        self._closed = True

    def __exit__(self, *exc):
        self._closed = True
        for f in self._waits.values():
            if not f.done():
                f.set_result(None)
        try:          # cards sent to the phone can't be answered any more
            from core import phone_relay
            phone_relay.on_turn_closed(self.chat_id)
        except Exception:
            pass
        if self._token is not None:
            _CURRENT.reset(self._token)
        if self.chat_id and _LIVE.get(self.chat_id) is self:
            _LIVE.pop(self.chat_id, None)
        return False

    def snapshot(self) -> dict:
        snap = {"id": self.id, "chat_id": self.chat_id, "started": self.started,
                "steps": self.steps, "draft": self.draft}
        if self.persistent:
            snap["persistent"] = self.persistent
        return snap

    async def checkpoint(self, text: str, meta: dict | None = None):
        """Persistent mode (core/persistent.py): `text` goes out as a finished
        reply (saved with this part's trail and files) and the turn carries on
        as a new part on screen, so the chat reads answer, then follow-up."""
        if self._closed:
            return
        self.draft = ""                # the streamed draft IS this answer (narration was kept at tool_start)
        record = self.record()
        files = self.deliverables(text)
        m = dict(meta or {})
        if record["steps"]:
            m["activity"] = record
        if files:
            m["files"] = files
        if self.chat_id:
            try:
                from core import chat_store
                chat_store.append(self.chat_id, "assistant", text, meta=m or None)
            except Exception:
                pass
        await self._emit({"type": "reply", "content": text, "chat_id": self.chat_id, "turn_id": self.id,
                          **({"activity": record} if record["steps"] else {}), **({"files": files} if files else {}),
                          "persistent": True})
        # the next part: new id (the app ends the old bubble by id), fresh trail
        self.id = uuid.uuid4().hex[:10]
        self.started = time.time()
        self.steps, self.draft, self.files = [], "", []
        self._open_tools, self._running = [], None
        self._pinned = set()
        await self._emit({"type": "turn", "op": "start", "turn": self.snapshot(), "chat_id": self.chat_id,
                          "turn_id": self.id})

    def record(self) -> dict:
        """What gets saved with the reply (the collapsed 'Worked for …' trail)."""
        for s in self.steps:
            if s.get("parked"):          # an approval saved for later (core/approvals.py): stays answerable
                continue
            if s.get("status") in ("running", "waiting"):
                s["status"] = "done"
        rec = {"duration": round(time.time() - self.started, 1),
               "steps": [{k: v for k, v in s.items() if k != "t0"} for s in self.steps[-MAX_STEPS:]]}
        try:      # what this run changed, with undo (core/changes.py)
            from core import changes
            ch = changes.summary_for_run(self.id)
            if ch:
                rec["changes"] = ch
                rec["run_id"] = self.id
        except Exception:
            pass
        return rec

    # ── output ───────────────────────────────────────────────────────────
    def _send(self, ev: dict):
        if self._closed:
            return
        ev.setdefault("chat_id", self.chat_id)
        ev.setdefault("turn_id", self.id)
        try:
            asyncio.get_running_loop().create_task(self._emit_open(ev))
        except RuntimeError:
            pass

    async def _emit_open(self, ev: dict):
        if not self._closed:          # the turn may have ended while this was queued
            await self._emit(ev)

    def add(self, step: dict) -> dict:
        step.setdefault("id", uuid.uuid4().hex[:8])
        step.setdefault("status", "running")
        step["t0"] = time.time()
        self.steps.append(step)
        if len(self.steps) > MAX_STEPS:
            self.steps = self.steps[-MAX_STEPS:]
        self._send({"type": "activity", "op": "add", "step": step})
        return step

    def update(self, step_id: str, **fields):
        for s in self.steps:
            if s["id"] == step_id:
                s.update(fields)
                if fields.get("status") in ("done", "error"):
                    s["secs"] = round(time.time() - s.get("t0", time.time()), 1)
                self._send({"type": "activity", "op": "update", "step": s})
                return s
        return None

    def delta(self, text: str):
        """Streamed answer text."""
        self.draft += text
        self._send({"type": "draft", "delta": text})

    def _flush_draft_as_note(self):
        """Text the model streamed before calling tools is narration
        ("I'll check your inbox first…"): keep it in the trail."""
        text = self.draft.strip()
        self.draft = ""
        if text:
            self.add({"kind": "note", "status": "done", "text": text[:MAX_NOTE]})
        self._send({"type": "draft", "reset": True})

    def status_line(self, text: str):
        """A non-streamed progress line from the brain or a skill."""
        text = (text or "").strip()
        if not text or _PLUMBING.match(text):
            return
        if text.upper().startswith("CRITICAL ERROR"):
            self.add({"kind": "error", "status": "error", "label": "Something went wrong",
                      "detail": text.split(":", 1)[-1].strip()[:200]})
            return
        if self._running:
            self.update(self._running, detail=_tidy_progress(text))

    # ── tools ────────────────────────────────────────────────────────────
    def tool_start(self, name: str, args: dict):
        self._flush_draft_as_note()
        d = describe(name, args or {})
        if d.pop("hidden", False):        # the step shows as its own card instead
            self._open_tools.append(("", name, _args_key(args)))
            self._running = None
            return
        step = self.add({"kind": "tool", "tool": name, **d})
        self._running = step["id"]
        self._open_tools.append((step["id"], name, _args_key(args)))

    def collect_files(self, *sources) -> list[dict]:
        """Register documents written this turn that `sources` mention."""
        try:
            from core import outputs
            new = outputs.collect(list(sources), self.started, self._file_keys)
        except Exception:
            new = []
        if new:
            self.files.extend(new)
            self._send({"type": "files", "files": self.files})
        return new

    def pin_file(self, path: str):
        """Always hand this file over with the reply (a screenshot the user asked for)."""
        new = self.collect_files(path)
        for f in new:
            self._pinned.add(f["id"])

    def deliverables(self, response: str) -> list[dict]:
        """The files handed over with the final reply. A long task makes many
        in-between files (draft images, retries); the user gets the finished
        work: whatever the reply names, else the documents, else the images."""
        self.collect_files(response)
        try:
            from core import outputs
            named = {f["id"] for f in outputs.collect([response], self.started - 7 * 86400, set())}
        except Exception:
            named = set()
        keep = [f for f in self.files if f["id"] in named]
        if not keep:
            keep = [f for f in self.files if f.get("kind") != "image"] or list(self.files)
        ids = {f["id"] for f in keep}
        keep += [f for f in self.files if f["id"] in self._pinned and f["id"] not in ids]
        return keep

    def deliver_media(self, path: str):
        """A video or audio file a tool explicitly hands over (edit_media)."""
        key = os.path.normcase(os.path.abspath(path))
        if key in self._file_keys:
            return
        try:
            from core import outputs
            e = outputs.register(path, media=True)
        except Exception:
            e = None
        if e:
            self._file_keys.add(key)
            c = outputs.card(e)
            self.files.append(c)
            self._pinned.add(c["id"])
            self._send({"type": "files", "files": self.files})

    def tool_end(self, name: str, args: dict, result):
        self.collect_files(args, getattr(result, "data", None), getattr(result, "message", None),
                           getattr(result, "output", None), result if isinstance(result, (str, dict)) else None)
        for p in (getattr(result, "metadata", None) or {}).get("deliver") or []:
            if isinstance(p, str):
                self.deliver_media(p)
        # the step this call opened: same tool and arguments, oldest first
        key = _args_key(args)
        match = next((o for o in self._open_tools if o[1] == name and o[2] == key), None) \
            or next((o for o in self._open_tools if o[1] == name), None)
        if match is not None:
            self._open_tools.remove(match)
            sid = match[0]
        else:
            sid = self._running
        if sid == self._running or not sid:
            open_ids = [o[0] for o in self._open_tools if o[0]]
            self._running = open_ids[-1] if open_ids else None
        if not sid:
            return
        ok = bool(getattr(result, "success", True))
        if (getattr(result, "metadata", None) or {}).get("parked"):    # waiting on a saved approval card
            self.update(sid, status="done", detail="Waiting for your OK on the card")
            return
        fields = {"status": "done" if ok else "error"}
        step = next((s for s in self.steps if s["id"] == sid), None)
        if step and step.get("done_label"):
            fields["label"] = step["done_label"]
        srcs = sources_from(name, args or {}, result)
        if srcs:
            fields["sources"] = srcs
        if not ok:
            err = str(getattr(result, "error", "") or "")
            if err:
                fields["detail"] = _clip(err, 180)
        self.update(sid, **fields)

    # ── cards that wait on the user ──────────────────────────────────────
    def ask(self, step: dict) -> tuple[dict, asyncio.Future]:
        step["status"] = "waiting"
        s = self.add(step)
        fut = asyncio.get_running_loop().create_future()
        self._waits[s["id"]] = fut
        try:                      # the person may be in another app: tell them
            from core import desktop_notify
            desktop_notify.waiting_on_user(self.chat_id, s)
        except Exception:
            pass
        try:                      # …or away from the computer: their phone (core/phone_relay.py)
            from core import phone_relay
            phone_relay.on_ask(self, s)
        except Exception:
            pass
        return s, fut

    def resolve(self, step_id: str, value) -> bool:
        fut = self._waits.get(step_id)
        if fut and not fut.done():
            fut.set_result(value)
            try:
                from core import desktop_notify
                desktop_notify.clear(self.chat_id)
            except Exception:
                pass
            try:
                from core import phone_relay
                phone_relay.on_resolved(self.chat_id, step_id, value)
            except Exception:
                pass
            return True
        return False


def _tidy_progress(text: str) -> str:
    text = re.sub(r"^(Performing AI-optimized search via \w+|Falling back to \w+|Final fallback to \w+):\s*",
                  "", text)
    return _clip(text, 140)


def _clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _base(p) -> str:
    p = str(p or "").strip().strip('"')
    return os.path.basename(p.rstrip("\\/")) or p


def _domain(url: str) -> str:
    try:
        host = urlparse(url if "://" in url else "https://" + url).netloc
        return host[4:] if host.startswith("www.") else host
    except Exception:
        return ""


# ── friendly labels ─────────────────────────────────────────────────────
# (label while running, label when done, icon). Icons are keys in app.js.
_SIMPLE = {
    "open_app": ("Opening {app_name}", "Opened {app_name}", "app"),
    "control_computer": ("Using your computer", "Used your computer", "cursor"),
    "screen_process": ("Looking at your screen", "Looked at your screen", "monitor"),
    "generate_document": ("Creating a document", "Created a document", "file"),
    "document_skills": ("Reading a document", "Read a document", "file"),
    "pdf_extractor": ("Reading a document", "Read a document", "file"),
    "generate_image": ("Creating an image", "Created an image", "image"),
    "image_helper": ("Looking at the image", "Looked at the image", "image"),
    "create_video": ("Making a video", "Made a video", "video"),
    "edit_video": ("Editing the video", "Edited the video", "video"),
    "edit_voiceover": ("Editing the voiceover", "Edited the voiceover", "video"),
    "edit_media": ("Editing the video", "Edited the video", "video"),
    "analyze_video": ("Watching the video", "Watched the video", "video"),
    "stock_media": ("Finding stock media", "Found stock media", "image"),
    "set_reminder": ("Setting a reminder", "Set a reminder", "bell"),
    "list_reminders": ("Checking your reminders", "Checked your reminders", "bell"),
    "schedule_task": ("Scheduling a task", "Scheduled a task", "zap"),
    "commit_future_action": ("Scheduling a follow-up", "Scheduled a follow-up", "zap"),
    "remember_fact": ("Saving to memory", "Saved to memory", "memory"),
    "find_tools": ("Loading tools", "Loaded tools", "search"),
    "remember_routine": ("Saving a routine", "Saved a routine", "memory"),
    "set_user_name": ("Saving your name", "Saved your name", "memory"),
    "search_memory": ("Searching memory", "Searched memory", "memory"),
    "search_past_chats": ("Searching past chats", "Searched past chats", "chat"),
    "business_context": ("Reading your business", "Read your business", "briefcase"),
    "list_skills": ("Browsing playbooks", "Browsed playbooks", "layers"),
    "save_skill": ("Saving a playbook", "Saved a playbook", "layers"),
    "cantocode": ("Working in CantoCode", "Worked in CantoCode", "code"),
    "start_agent_collaboration": ("Assembling an agent team", "Assembled an agent team", "users"),
    "spawn_subagent": ("Starting a helper agent", "Helper agent finished", "users"),
    "consult_models": ("Asking other models", "Asked other models", "users"),
    "todo": ("Updating the plan", "Updated the plan", "list"),
    "system_control": ("Checking your system", "Checked your system", "activity"),
    "media_control": ("Controlling media", "Controlled media", "music"),
    "clipboard": ("Using the clipboard", "Used the clipboard", "copy"),
    "use_webcam": ("Looking through the webcam", "Looked through the webcam", "camera"),
    "discord": ("Working in Discord", "Worked in Discord", "chat"),
    "run_python": ("Running Python", "Ran Python", "terminal"),
    "manage_process": ("Managing a process", "Managed a process", "terminal"),
}


def describe(name: str, args: dict) -> dict:
    """Turn a tool call into what a person would want to read."""
    a = args or {}
    if name == "ask_user":                 # shows as its own question card
        return {"label": "Asked you a question", "icon": "help", "hidden": True}
    if name == "use_plugin":
        return _describe_plugin(a)
    if name == "sleep":                    # Persistent mode (core/persistent.py)
        try:
            secs = int(float(a.get("duration_ms") or 0)) // 1000
        except (TypeError, ValueError):
            secs = 0
        span = f"{secs} s" if secs < 90 else (f"{round(secs / 60)} min" if secs < 5400 else f"{round(secs / 3600, 1)} h")
        return {"label": f"Waiting {span}", "done_label": f"Waited {span}", "icon": "clock",
                "detail": _clip(a.get("reason") or "", 120)}
    if name == "notify_user":              # its message shows as its own bubble
        return {"label": "Sent you an update", "icon": "chat", "hidden": True}
    if name == "canto_inbox":
        act = str(a.get("action") or "status").lower()
        to = _clip(a.get("to") or "", 60)
        lab = {"check": ("Checking Canto's inbox", "Checked Canto's inbox"),
               "read": ("Reading an email in Canto's inbox", "Read an email in Canto's inbox"),
               "send": (f"Emailing {to or 'someone'} from Canto's inbox", f"Emailed {to or 'someone'} from Canto's inbox"),
               "reply": ("Replying from Canto's inbox", "Replied from Canto's inbox"),
               "draft": ("Drafting in Canto's inbox", "Drafted in Canto's inbox")}.get(
                   act, ("Looking at Canto's inbox", "Looked at Canto's inbox"))
        detail = a.get("subject") or a.get("query") or ""
        return {"label": lab[0], "done_label": lab[1], "icon": "mail", "detail": _clip(detail, 120)}
    if name == "default_web_search":
        act = str(a.get("action") or "search").lower()
        q = a.get("query") or a.get("url") or a.get("q") or ""
        if act in ("visit", "scrape", "open"):
            return {"label": f"Reading {_domain(q) or 'a web page'}", "done_label": f"Read {_domain(q) or 'a web page'}",
                    "icon": "globe", "detail": ""}
        if act in ("research", "deep", "deep_research"):
            return {"label": "Researching the web", "done_label": "Researched the web", "icon": "globe", "detail": _clip(q, 120)}
        return {"label": "Searching the web", "done_label": "Searched the web", "icon": "search", "detail": _clip(q, 120)}
    if name in ("browser_use", "browser_control"):
        url = str(a.get("url") or "")
        task = a.get("task") or a.get("goal") or a.get("instruction") or ""
        where = _domain(url)
        return {"label": f"Browsing {where}" if where else "Browsing the web",
                "done_label": f"Browsed {where}" if where else "Browsed the web",
                "icon": "globe", "detail": _clip(task, 120)}
    if name in ("manage_files", "Read", "Glob", "file_operations"):
        act = str(a.get("action") or "").lower()
        target = _base(a.get("path") or a.get("source") or a.get("directory") or "")
        verb = {"read": ("Reading", "Read"), "list": ("Looking through", "Looked through"),
                "write": ("Writing", "Wrote"), "create": ("Creating", "Created"), "delete": ("Deleting", "Deleted"),
                "move": ("Moving", "Moved"), "copy": ("Copying", "Copied"), "search": ("Searching", "Searched"),
                "smart_organize": ("Organizing", "Organized")}.get(act, ("Working with", "Worked with"))
        obj = target or "files"
        return {"label": f"{verb[0]} {obj}", "done_label": f"{verb[1]} {obj}", "icon": "file", "detail": ""}
    if name == "read_file":
        f = _base(a.get("path") or a.get("file_path"))
        return {"label": f"Reading {f or 'a file'}", "done_label": f"Read {f or 'a file'}", "icon": "file", "detail": ""}
    if name == "write_file":
        f = _base(a.get("path") or a.get("file_path"))
        return {"label": f"Writing {f or 'a file'}", "done_label": f"Wrote {f or 'a file'}", "icon": "edit", "detail": ""}
    if name == "edit_file":
        f = _base(a.get("path") or a.get("file_path"))
        return {"label": f"Editing {f or 'a file'}", "done_label": f"Edited {f or 'a file'}", "icon": "edit", "detail": ""}
    if name == "search_files":
        pat = a.get("pattern") or a.get("query") or ""
        return {"label": "Searching files", "done_label": "Searched files", "icon": "search", "detail": _clip(pat, 100)}
    if name == "run_command":
        return {"label": "Running a command", "done_label": "Ran a command", "icon": "terminal",
                "detail": _clip(a.get("command") or a.get("cmd") or "", 140), "mono": True}
    if name == "creator":
        # Creator mode: the agent writing, testing and switching on custom tools
        act = str(a.get("action") or "").lower()
        tid = str(a.get("id") or a.get("tool") or "").strip()
        tool = str(a.get("name") or "").strip()
        if tid and not tool:
            try:
                from core import creator
                tool = (creator.manifest(tid) or {}).get("name", "")
            except Exception:
                tool = ""
        what = tool or (tid.replace("_", " ").capitalize() if tid else "a tool")
        lab = {
            "inspect": ("Looking at the tools CantoWork has", "Looked at the tools CantoWork has", "search"),
            "list": ("Looking at your custom tools", "Looked at your custom tools", "wand"),
            "read": (f"Reading {what}", f"Read {what}", "file"),
            "write": (f"Building {what}", f"Built {what}", "wand"),
            "test": (f"Testing {what}", f"Tested {what}", "check"),
            "enable": (f"Asking you to switch on {what}", f"Asked you to switch on {what}", "shield"),
            "disable": (f"Switching off {what}", f"Switched off {what}", "wand"),
            "rollback": (f"Restoring an earlier {what}", f"Restored an earlier {what}", "refresh"),
            "delete": (f"Removing {what}", f"Removed {what}", "trash"),
        }.get(act, (f"Working on {what}", f"Worked on {what}", "wand"))
        detail = _clip(a.get("description") or "", 120) if act == "write" else ""
        return {"label": lab[0], "done_label": lab[1], "icon": lab[2], "detail": detail}
    if "__" in name and not name.startswith("_"):
        # a custom tool's action, e.g. client_crm__add_client → "Client crm: add client"
        tid, _, act = name.partition("__")
        try:
            from core import creator
            m = creator.manifest(tid) or {}
        except Exception:
            m = {}
        if m:
            tool_name = m.get("name") or tid.replace("_", " ")
            verb = act.replace("_", " ")
            return {"label": f"{tool_name}: {verb}", "done_label": f"{tool_name}: {verb}", "icon": "wand",
                    "detail": _clip(", ".join(f"{k} {v}" for k, v in a.items() if isinstance(v, (str, int, float)))[:120], 120)}
    if name == "load_skill":
        n = str(a.get("name") or a.get("skill") or "").replace("-", " ")
        return {"label": f"Loading the {n} playbook" if n else "Loading a playbook",
                "done_label": f"Loaded the {n} playbook" if n else "Loaded a playbook", "icon": "layers", "detail": ""}
    if name in _SIMPLE:
        run, done, ic = _SIMPLE[name]
        fill = {k: str(v) for k, v in a.items() if isinstance(v, (str, int, float))}
        fill.setdefault("app_name", "the app")
        try:
            run, done = run.format(**fill), done.format(**fill)
        except (KeyError, IndexError):
            pass
        detail = a.get("query") or a.get("prompt") or a.get("video_prompt") or a.get("task") or a.get("message") or ""
        return {"label": run, "done_label": done, "icon": ic, "detail": _clip(detail, 120)}
    pretty = name.replace("_", " ").strip()
    return {"label": f"Using {pretty}", "done_label": f"Used {pretty}", "icon": "sparkle", "detail": ""}


# Verb → (running, done) for plugin tool slugs like GMAIL_FETCH_EMAILS.
_VERBS = {
    "GET": ("Getting", "Got"), "FETCH": ("Fetching", "Fetched"), "LIST": ("Listing", "Listed"),
    "SEARCH": ("Searching", "Searched"), "FIND": ("Finding", "Found"), "READ": ("Reading", "Read"),
    "RETRIEVE": ("Retrieving", "Retrieved"), "QUERY": ("Querying", "Queried"), "CHECK": ("Checking", "Checked"),
    "SEND": ("Sending", "Sent"), "REPLY": ("Replying to", "Replied to"), "FORWARD": ("Forwarding", "Forwarded"),
    "CREATE": ("Creating", "Created"), "ADD": ("Adding", "Added"), "INSERT": ("Inserting", "Inserted"),
    "UPDATE": ("Updating", "Updated"), "EDIT": ("Editing", "Edited"), "MODIFY": ("Modifying", "Modified"),
    "PATCH": ("Updating", "Updated"), "DELETE": ("Deleting", "Deleted"), "REMOVE": ("Removing", "Removed"),
    "MOVE": ("Moving", "Moved"), "ARCHIVE": ("Archiving", "Archived"), "TRASH": ("Trashing", "Trashed"),
    "UPLOAD": ("Uploading", "Uploaded"), "DOWNLOAD": ("Downloading", "Downloaded"), "POST": ("Posting", "Posted"),
    "PUBLISH": ("Publishing", "Published"), "SHARE": ("Sharing", "Shared"), "INVITE": ("Inviting", "Invited"),
    "DRAFT": ("Drafting", "Drafted"), "SCHEDULE": ("Scheduling", "Scheduled"), "CANCEL": ("Cancelling", "Cancelled"),
    "MERGE": ("Merging", "Merged"), "CLOSE": ("Closing", "Closed"), "COMMENT": ("Commenting on", "Commented on"),
    "STAR": ("Starring", "Starred"), "MARK": ("Marking", "Marked"), "LABEL": ("Labeling", "Labeled"),
    "RUN": ("Running", "Ran"), "EXECUTE": ("Running", "Ran"), "START": ("Starting", "Started"),
    "STOP": ("Stopping", "Stopped"), "COPY": ("Copying", "Copied"), "RENAME": ("Renaming", "Renamed"),
    "APPEND": ("Appending", "Appended"), "BATCH": ("Batch-updating", "Batch-updated"), "PLAY": ("Playing", "Played"),
    "PAUSE": ("Pausing", "Paused"), "ASSIGN": ("Assigning", "Assigned"), "UNSTAR": ("Unstarring", "Unstarred"),
}


def plugin_action_label(tool: str, app: str = "") -> tuple[str, str]:
    """GMAIL_FETCH_EMAILS → ("Fetching emails", "Fetched emails")."""
    slug = str(tool or "").upper()
    tk = (app or "").upper()
    rest = slug[len(tk) + 1:] if tk and slug.startswith(tk + "_") else slug.split("_", 1)[-1]
    words = [w for w in rest.split("_") if w]
    if not words:
        return ("Working", "Worked")
    obj = " ".join(w.lower() for w in words[1:]).replace(" id", " ID")
    if words[0] in _VERBS:
        run, done = _VERBS[words[0]]
        return (f"{run} {obj}".strip(), f"{done} {obj}".strip())
    phrase = " ".join(w.lower() for w in words)
    return (f"Running {phrase}", f"Ran {phrase}")


def _app_meta(slug: str) -> dict:
    try:
        from core.plugins import plugin_manager
        return plugin_manager.app_meta(slug)
    except Exception:
        return {"slug": slug, "name": slug.title(), "logo": f"https://logos.composio.dev/api/{slug}"}


def _guess_app(tool: str) -> str:
    try:
        from core.plugins import plugin_manager
        return plugin_manager.app_for_tool(tool)
    except Exception:
        return str(tool or "").split("_", 1)[0].lower()


def _describe_plugin(a: dict) -> dict:
    act = str(a.get("action") or "list").lower()
    app = str(a.get("app") or "").strip().lower()
    if act == "list":
        return {"label": "Checking your connected apps", "done_label": "Checked your connected apps",
                "icon": "puzzle", "detail": ""}
    if act == "search":
        if app:
            m = _app_meta(app)
            return {"label": f"Connecting to {m['name']}", "done_label": f"Connected to {m['name']}",
                    "icon": "puzzle", "app": m, "detail": _clip(a.get("query"), 100)}
        return {"label": "Finding the right app actions", "done_label": "Found the right app actions",
                "icon": "puzzle", "detail": _clip(a.get("query"), 100)}
    if act == "connect":
        m = _app_meta(app)
        return {"label": f"Asking to connect {m['name']}", "done_label": f"Asked to connect {m['name']}",
                "icon": "puzzle", "app": m, "detail": "", "hidden": True}
    if act == "batch":
        calls = a.get("calls") if isinstance(a.get("calls"), list) else []
        apps = []
        for c in calls:
            s = _guess_app((c or {}).get("tool", "")) if isinstance(c, dict) else ""
            if s and s not in apps:
                apps.append(s)
        m = _app_meta(apps[0]) if apps else None
        names = ", ".join(_app_meta(s)["name"] for s in apps[:3])
        n = len(calls)
        return {"label": f"Running {n} actions in {names or 'your apps'}",
                "done_label": f"Ran {n} actions in {names or 'your apps'}",
                "icon": "puzzle", **({"app": m} if m else {}), "detail": ""}
    tool = str(a.get("tool") or "")
    app = app or _guess_app(tool)
    m = _app_meta(app)
    run, done = plugin_action_label(tool, app)
    return {"label": run, "done_label": done, "icon": "puzzle", "app": m, "detail": ""}


# ── sources ─────────────────────────────────────────────────────────────
_RESULT_RE = re.compile(r"^\s*\d+\.\s+(.+?)\s*\n\s*Link:\s*(\S+)", re.M)


def sources_from(name: str, args: dict, result) -> list[dict]:
    if not getattr(result, "success", False):
        return []
    data = str(getattr(result, "data", "") or "")
    out: list[dict] = []
    if name == "default_web_search":
        for title, url in _RESULT_RE.findall(data):
            if url.startswith("http"):
                out.append({"title": _clip(title, 90), "url": url, "domain": _domain(url)})
        if not out:
            m = re.search(r"\((https?://[^)\s]+)\)", data[:300])
            url = (m.group(1) if m else "") or str(args.get("query") or args.get("url") or "")
            if url.startswith("http"):
                out.append({"title": _domain(url), "url": url, "domain": _domain(url)})
    elif name in ("browser_use", "browser_control"):
        url = str(args.get("url") or "")
        if url.startswith("http"):
            out.append({"title": _domain(url), "url": url, "domain": _domain(url)})
    seen, uniq = set(), []
    for s in out:
        if s["url"] not in seen:
            seen.add(s["url"])
            uniq.append(s)
    return uniq[:8]
