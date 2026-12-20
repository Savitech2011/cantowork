"""
CantoCode harness — threads, live events and evidence for the coding agent.

  threads    one JSON file per thread in the data folder: its messages (what
             the UI shows) and the model conversation (what the agent sees)
  turns      each prompt runs the agent loop (agent.py) as an asyncio task,
             inside the thread's own session scope, so commands, the to-do
             list and background processes start in that project
  events     every change is pushed to the /ws/cantocode clients as it happens:
             new messages, parts, streamed text, status and approvals
  approvals  with "Approve for me" off, edits and commands wait for the user;
             commands the safety screen flags always wait
  questions  the agent's ask_user cards (choices, multi-select, typed
             answers); the turn pauses until the user answers
  evidence   files are snapshotted right before the agent edits them; when the
             turn ends the exact +/- diff per file is saved, with Undo
  long runs  a running turn is marked in its thread file, so if CantoWork
             closes or crashes mid-task it picks the work up again on the next
             start; the computer is kept awake while agents work; rate limits
             are waited out (agent.py) with a countdown in the UI
  extras     /btw side questions (read-only, don't touch the thread), /fork,
             /compact, and @file mentions in prompts
"""

from __future__ import annotations

import asyncio
import contextvars
import difflib
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

import config
from core.cantocode.browser import browser
from core.cantocode.servers import ServerManager
from core.engine import resilience
from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

MAX_DIFF_BYTES = 2_000_000
_running_thread: contextvars.ContextVar[str] = contextvars.ContextVar("cantocode_thread", default="")


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path)) if path else ""


def new_id(prefix: str) -> str:
    return f"{prefix}{int(time.time() * 1000):x}{secrets.token_hex(4)}"


class CantoCode:
    def __init__(self):
        self.root = Path(get_data_dir()) / "cantocode"
        self.threads_dir = self.root / "threads"
        self.turns_dir = self.root / "turns"
        self.shots_dir = self.root / "shots"
        for d in (self.threads_dir, self.turns_dir, self.shots_dir):
            d.mkdir(parents=True, exist_ok=True)
        self._remove_legacy_files()
        self.state_path = self.root / "state.json"
        self.state = self._load_state()
        self.clients: set = set()            # websockets
        self.busy: set[str] = set()
        self.turns: dict[str, dict] = {}       # threadID -> live turn state
        self.tasks: dict[str, asyncio.Task] = {}
        self.queued: dict[str, list[tuple[str, str]]] = {}  # threadID -> (text, mode) waiting for the next turn
        self.approvals: dict[str, dict] = {}    # requestID -> pending approval
        self.questions: dict[str, dict] = {}    # questionID -> pending ask_user card
        self.btws: dict[str, asyncio.Task] = {}  # side-question id -> task
        self._shutting_down = False
        self.allowed: dict[str, set[str]] = {}  # threadID -> kinds the user allowed for the thread
        self._cache: dict[str, dict] = {}
        self._active_tid = ""
        self._orchestrator = None
        browser.on_frame = self._on_frame
        browser.on_event = self._on_browser_event
        browser.shots_dir = str(self.shots_dir)
        self.servers = ServerManager(self.root / "server-logs")
        self.servers.on_change = lambda lst: asyncio.get_event_loop().create_task(
            self.broadcast({"type": "servers", "servers": lst}))
        from core.cantocode.mobile import MobilePreview
        self.mobile = MobilePreview(self)

    # ── housekeeping ───────────────────────────────────────────────────
    def _remove_legacy_files(self):
        """Earlier builds kept a separate engine and its data here. None of it
        is used any more, so it is cleared away once."""
        for name in ("engine-home", "engine"):
            p = self.root / name
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
        for name in ("engine.log", "instructions.md"):
            try:
                (self.root / name).unlink()
            except OSError:
                pass
        for f in self.turns_dir.glob("ses_*"):
            try:
                f.unlink()
            except OSError:
                pass

    def _load_state(self) -> dict:
        try:
            st = json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            st = {"approve": True, "model": "", "projects": []}
        st.setdefault("approve", True)
        st.setdefault("projects", [])
        return st

    def _save_state(self):
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def attach(self, orchestrator):
        self._orchestrator = orchestrator

    # ── models ─────────────────────────────────────────────────────────
    def models(self) -> list[dict]:
        out = []
        retired = getattr(config, "RETIRED_MODELS", set())
        try:
            from utils.providers import get_all_providers, provider_is_usable
            provs = [p for p in get_all_providers() if provider_is_usable(p)]
        except Exception:
            provs = []
        # Every connected provider (built-in or custom) that has its key
        all_ids = [m for p in provs for m in (p.get("enabled_models") or [])]
        meta = config.get_model_metadata(all_ids)
        seen = set()
        for p in provs:
            for m in p.get("enabled_models") or []:
                if m in retired or m in seen:
                    continue
                seen.add(m)
                out.append({"id": m, "provider": p.get("name") or p.get("id") or "Custom",
                            "provider_id": p.get("id"),
                            "label": (meta.get(m) or {}).get("label") or m})
        # Auto (OpenRouter's model router) leads the list whenever OpenRouter is connected
        if any(p.get("id") == "openrouter" for p in provs):
            out.insert(0, {"id": "auto", "provider": "OpenRouter", "provider_id": "openrouter",
                           "label": "Auto"})
        return out

    def current_model(self) -> str:
        ids = [m["id"] for m in self.models()]
        want = self.state.get("model") or ""
        for cand in (want, want.partition("/")[2]):
            if cand and cand in ids:
                return cand
        for pref in ("nvidia/nemotron-3-super-120b-a12b:free", "openrouter/free"):
            if pref in ids:
                return pref
        return ids[0] if ids else ""

    def brain(self):
        b = getattr(self._orchestrator, "brain", None)
        if b is None:
            if not hasattr(self, "_own_brain"):
                from core.brain import CantoBrain
                self._own_brain = CantoBrain()
            b = self._own_brain
        return b

    # ── status ─────────────────────────────────────────────────────────
    @property
    def status(self) -> str:
        return "ready" if self.models() else "nomodel"

    @property
    def status_detail(self) -> str:
        return "" if self.status == "ready" else (
            "CantoCode needs a model. Add a provider key in CantoWork → Settings → Providers.")

    async def ensure_started(self) -> bool:
        return self.status == "ready"

    def current_thread(self) -> dict | None:
        return self._cache.get(_running_thread.get() or self._active_tid)

    def active_directory(self) -> str:
        tid = _running_thread.get() or self._active_tid
        th = self._cache.get(tid)
        return th["directory"] if th else ""

    async def stop(self):
        # App shutdown: running turns stay marked as active in their thread
        # files, so resume_interrupted() carries them on next time.
        self._shutting_down = True
        for task in list(self.tasks.values()) + list(self.btws.values()):
            task.cancel()
        self.servers.stop_all()
        try:
            from skills.workbench.shell import stop_all
            await stop_all()
        except Exception:
            pass
        try:
            from core.engine.mcp_hub import hub
            await hub.shutdown()
        except Exception:
            pass

    # ── projects & threads ─────────────────────────────────────────────
    def add_project(self, path: str) -> dict:
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            raise RuntimeError("That folder doesn't exist.")
        projs = [p for p in self.state.get("projects", []) if _norm(p["path"]) != _norm(path)]
        proj = {"path": path, "name": os.path.basename(path.rstrip("\\/")) or path, "used": time.time()}
        self.state["projects"] = [proj] + projs
        self._save_state()
        return proj

    def _thread_path(self, tid: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", tid or ""):
            raise RuntimeError("Unknown thread.")
        return self.threads_dir / f"{tid}.json"

    def _load(self, tid: str) -> dict:
        if tid in self._cache:
            return self._cache[tid]
        path = self._thread_path(tid)
        if not path.exists():
            raise RuntimeError("That thread doesn't exist.")
        th = json.loads(path.read_text(encoding="utf-8"))
        self._cache[tid] = th
        return th

    def _save(self, th: dict):
        th["updated"] = time.time()
        path = self._thread_path(th["id"])
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(th, default=str), encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def _summary(th: dict, busy: bool = False) -> dict:
        imp = th.get("imported")
        return {"id": th["id"], "title": th.get("title") or "New thread", "directory": th.get("directory", ""),
                "created": th.get("created", 0), "updated": th.get("updated", 0), "busy": busy,
                **({"imported": {"from": imp.get("from"), "name": imp.get("name"), "branch": imp.get("branch") or "",
                                 "files": len(imp.get("files") or []), "imported_at": imp.get("imported_at"),
                                 "briefed": bool(imp.get("briefed"))}} if imp else {})}

    async def threads(self) -> list[dict]:
        out = []
        for f in self.threads_dir.glob("*.json"):
            try:
                th = self._cache.get(f.stem) or json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            out.append(self._summary(th, th["id"] in self.busy))
        out.sort(key=lambda t: -t["updated"])
        return out

    async def create_thread(self, directory: str) -> dict:
        self.add_project(directory)
        now = time.time()
        th = {"id": new_id("th"), "title": "", "directory": os.path.abspath(directory),
              "created": now, "updated": now, "messages": [], "history": []}
        self._cache[th["id"]] = th
        self._save(th)
        await self.broadcast({"type": "thread", "thread": self._summary(th)})
        return self._summary(th)

    def context_size(self, tid: str) -> dict:
        """Roughly how much a newly picked model has to read to continue this
        thread, and which model answered it last."""
        from core.cantocode.agent import _fit, _size
        th = self._load(tid)
        from core.cantocode.agent import HISTORY_BUDGET
        history = th.get("history") or []
        convo = _size(_fit(history)) // 4
        base = 6000                      # instructions and the tool list, roughly
        tokens = convo + base
        last = next((m.get("model") for m in reversed(th.get("messages") or [])
                     if m.get("role") == "assistant" and m.get("model") and m.get("parts")), "")
        # what the composer's usage ring shows: the window CantoCode keeps per request
        # (older tool output is clipped past it; /compact summarises)
        return {"tokens": tokens if history else 0, "last_model": last,
                "conversation": convo, "instructions": base,
                "window": HISTORY_BUDGET // 4 + base, "full_history": _size(history) // 4,
                "effort": th.get("effort") or "medium"}

    async def thread(self, tid: str) -> dict:
        th = self._load(tid)
        live = self.turns.get(tid)
        return {"info": self._summary(th, tid in self.busy), "messages": th["messages"],
                "turns": self._load_turns(tid), "busy": tid in self.busy,
                "live": {"started": live["started"], "shots": live["shots"], "mode": live.get("mode", "build"),
                         "waiting": live.get("waiting"), "notice": live.get("notice", ""),
                         "persistent": live.get("persistent")} if live else None,
                "approvals": [a["request"] for a in self.approvals.values() if a["request"]["threadID"] == tid],
                "questions": [q["request"] for q in self.questions.values() if q["request"]["threadID"] == tid]}

    async def move_thread(self, th: dict, directory: str):
        """The agent switched folders: the thread now belongs to that project
        (the sidebar regroups it live) and tools start there."""
        from skills.workbench.shell import set_session_cwd
        directory = os.path.abspath(directory)
        th["directory"] = directory
        self.add_project(directory)
        if _running_thread.get() == th["id"]:
            set_session_cwd(directory)          # inside the turn's session scope
        self._save(th)
        await self.broadcast({"type": "thread", "thread": self._summary(th, th["id"] in self.busy)})
        await self.broadcast_state()

    async def rename(self, tid: str, title: str):
        th = self._load(tid)
        th["title"] = title.strip()[:120] or th.get("title") or "Thread"
        self._save(th)
        await self.broadcast({"type": "thread", "thread": self._summary(th, tid in self.busy)})

    async def delete(self, tid: str):
        await self.abort(tid)
        path = self._thread_path(tid)
        self._cache.pop(tid, None)
        path.unlink(missing_ok=True)
        for f in self.turns_dir.glob(f"{tid}.*"):
            f.unlink(missing_ok=True)
        self.allowed.pop(tid, None)
        await self.broadcast({"type": "thread_removed", "threadID": tid})

    def _auto_title(self, th: dict, text: str):
        if th.get("title") or not text.strip():
            return
        first = re.sub(r"\s+", " ", text).strip()
        first = first[:58].rsplit(" ", 1)[0] + "…" if len(first) > 60 else first
        th["title"] = first[:1].upper() + first[1:]

    # ── messages & parts (the agent loop reports through these) ───────
    async def add_message(self, th: dict, role: str, text: str = "", model: str = "") -> dict:
        msg = {"id": new_id("m"), "role": role, "created": time.time(), "completed": None,
               "model": model, "parts": []}
        if text:
            msg["parts"].append({"id": new_id("p"), "type": "text", "text": text})
        th["messages"].append(msg)
        await self.broadcast({"type": "message", "threadID": th["id"], "message": msg})
        return msg

    async def put_part(self, th: dict, msg: dict, part: dict):
        if not any(p is part for p in msg["parts"]):
            msg["parts"].append(part)
        await self.broadcast({"type": "part", "threadID": th["id"], "messageID": msg["id"], "part": part})

    async def part_delta(self, th: dict, msg: dict, part: dict, text: str):
        part["text"] = (part.get("text") or "") + text
        await self.broadcast({"type": "delta", "threadID": th["id"], "messageID": msg["id"],
                              "partID": part["id"], "text": text})

    # ── turns ──────────────────────────────────────────────────────────
    async def prompt(self, tid: str, text: str, model: str = "", files: list[str] | None = None,
                     command: str = "", args: str = "", effort: str = "", voice: bool = False,
                     persistent: dict | None = None):
        th = self._load(tid)
        from core.brain import EFFORT_LEVELS
        if effort in EFFORT_LEVELS:
            th["effort"] = effort
        if isinstance(persistent, dict):      # Persistent mode: time limit and cost cap (core/persistent.py)
            th["persistent_opts"] = {"budget": str(persistent.get("budget") or ""), "cap": persistent.get("cap")}
        if self.status != "ready":
            raise RuntimeError(self.status_detail)
        if model and model != self.state.get("model"):
            self.state["model"] = model
            self._save_state()
        mode = "build"
        agent_text = text
        if command:
            from core.cantocode.commands import expand_for
            got = expand_for(command, args, th.get("directory") or "")
            if not got:
                raise RuntimeError(f"There's no /{command} command.")
            agent_text, mode = got
            text = f"/{command} {args}".strip()
        for f in files or []:
            if os.path.isfile(f):
                agent_text += f"\n\n[Attached file: {f}]"
        agent_text += self._mention_notes(th, text)
        from core.orchestrator import _EFFORT_NOTES
        if _EFFORT_NOTES.get(th.get("effort") or ""):
            agent_text += "\n\n" + _EFFORT_NOTES[th["effort"]]
        if voice:
            agent_text += ("\n\n[Voice chat: the user said this out loud and will hear your final message read "
                           "aloud. Do the work as usual, then end with a short spoken-style summary: two to four "
                           "plain sentences, no code, lists, file paths or markdown.]")
        self._auto_title(th, args if command and args else text)
        imp = th.get("imported")
        if imp and not imp.get("briefed"):
            # A session brought over from Codex / Claude Code: the agent gets a
            # handoff (summary, files, last commands, recent messages) first.
            from core.importers.handoff import brief_thread
            await self.broadcast({"type": "status", "threadID": tid, "busy": True})
            note = await brief_thread(th)
            th["history"] = [{"role": "user", "content": note},
                             {"role": "assistant", "content": f"Understood — I've read where {imp.get('name') or 'the other agent'} "
                                                              "left off. I'll check the current state of the files before changing anything."}] \
                + [m for m in th.get("history") or []]
            imp["briefed"] = time.time()
        if imp:
            imp["continued"] = imp.get("continued") or time.time()
        await self.add_message(th, "user", text)
        self._save(th)
        await self.broadcast({"type": "thread", "thread": self._summary(th, True)})
        if tid in self.busy:
            self.queued.setdefault(tid, []).append((agent_text, mode))   # runs as soon as the turn ends
            return
        self._start(th, [agent_text], mode)

    def _mention_notes(self, th: dict, text: str) -> str:
        """@path mentions of project files: the agent gets their contents."""
        root = th.get("directory") or ""
        seen, notes = set(), []
        for m in re.finditer(r"(?:^|\s)@([\w./\\-]+[\w/\\])", text):
            rel = m.group(1)
            path = os.path.normpath(os.path.join(root, rel))
            if path in seen or not _norm(path).startswith(_norm(root)) or not os.path.exists(path):
                continue
            seen.add(path)
            if os.path.isdir(path):
                try:
                    names = sorted(os.listdir(path))[:80]
                except OSError:
                    continue
                notes.append(f"[The user mentioned the folder {rel}: {', '.join(names)}]")
            elif os.path.getsize(path) <= 40_000 and len(notes) < 6:
                try:
                    body = Path(path).read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                notes.append(f"[The user mentioned {rel} — its current contents:]\n```\n{body}\n```")
            else:
                notes.append(f"[The user mentioned {rel} (large file — read the parts you need).]")
        return ("\n\n" + "\n\n".join(notes)) if notes else ""

    def _start(self, th: dict, texts: list[str], mode: str = "build", resumed: bool = False):
        tid = th["id"]
        self.busy.add(tid)
        self._active_tid = tid
        self.turns[tid] = {"started": time.time(), "baseline": {}, "shots": [], "tokens": 0, "mode": mode,
                           "waiting": None, "notice": "", "effort": th.get("effort") or "medium",
                           "resumed": resumed}
        # Mark the thread as working, on disk: if the app stops mid-turn the
        # work is picked up again next time (resume_interrupted).
        th["active"] = {"since": time.time(), "mode": mode, "texts": texts if not resumed else
                        (th.get("active") or {}).get("texts", texts)}
        self._save(th)
        resilience.keep_awake(f"cc:{tid}", True)
        self.tasks[tid] = asyncio.create_task(self._run_turn(th, texts, mode))

    async def _run_turn(self, th: dict, texts: list[str], mode: str = "build"):
        from core.cantocode.agent import AgentLoop
        from core.engine import runtime
        from skills.workbench.shell import set_session_cwd

        tid = th["id"]
        turn = self.turns[tid]
        browser.last_activity = time.time()
        await self.broadcast({"type": "turn_start", "threadID": tid, "started": turn["started"], "mode": mode})
        await self.broadcast({"type": "status", "threadID": tid, "busy": True})
        model = self.current_model()
        msg = await self.add_message(th, "assistant", model=model)
        msg["mode"] = mode
        start_dir = th["directory"]
        if not os.path.isdir(start_dir):
            # The project was moved, renamed or deleted since the last turn.
            texts = texts + [f"[CantoCode note: this thread's project folder {start_dir} no longer exists — it "
                             "was probably moved, renamed or deleted. Find where it went (look in nearby folders, "
                             "or ask_user with the likely locations), then call change_directory with "
                             "relocated=true to point this thread at its new place before doing the task.]"]
            start_dir = next((p for p in Path(start_dir).parents if p.is_dir()), Path.home())
        # The task list survives between turns (and app restarts): an open plan is
        # handed back to the agent so it updates it instead of forgetting it.
        from skills.workbench import planning
        plan_key = f"cantocode:{tid}"
        saved = [dict(i) for i in th.get("todos") or [] if isinstance(i, dict) and i.get("text")]
        if saved and not planning._lists.get(plan_key):
            planning._lists[plan_key] = saved
        plan = planning._lists.get(plan_key) or []
        if any(i.get("status") in ("pending", "in_progress") for i in plan):
            texts = texts + ["[CantoCode: your task list from earlier is still open:\n" + planning._render(plan)
                             + "\nKeep working from this list: tick steps off with todo update as you finish them, "
                             "add steps this request needs (todo add), and mark ones that no longer apply as "
                             "cancelled. Don't start a second list.]"]
            names = {"done": "completed", "in_progress": "in_progress", "cancelled": "cancelled"}
            await self.put_part(th, msg, {
                "id": new_id("p"), "type": "tool", "tool": "todo", "input": {"action": "view"},
                "status": "completed", "started": time.time(), "ended": time.time(), "output": planning._render(plan),
                "meta": {"carried": True, "todos": [{"content": i["text"], "status": names.get(i["status"], "pending")}
                                                    for i in plan]}})
        th["history"].append({"role": "user", "content": "\n\n".join(texts)})
        if texts:
            self._phone_preference(th, texts[0])
        token = _running_thread.set(tid)
        stopped_by_app = cancelled = False
        try:
            with runtime.session_scope(f"cantocode:{tid}"):
                set_session_cwd(str(start_dir))
                await AgentLoop(self, th, msg, model, turn, mode).run()
        except asyncio.CancelledError:
            cancelled = True
            stopped_by_app = self._shutting_down
            for p in msg["parts"]:
                if p.get("type") == "tool" and p.get("status") == "running":
                    p.update(status="error", output="Stopped — CantoWork closed." if stopped_by_app
                             else "Stopped by the user.")
                    await self.put_part(th, msg, p)
            await self._cancel_approvals(tid)
        except Exception as e:
            log.exception("[CANTOCODE] turn failed")
            await self.broadcast({"type": "error", "threadID": tid, "message": str(e)})
            msg["error"] = str(e)
        finally:
            _running_thread.reset(token)
            resilience.keep_awake(f"cc:{tid}", False)
            th["todos"] = [dict(i) for i in planning._lists.get(plan_key) or []]
            msg["completed"] = time.time()
            if not msg["parts"] and not msg.get("error") and not cancelled:
                msg["error"] = ("The model ended this turn without replying or doing anything. Send the message "
                                "again, or pick a stronger model in the model menu.")
            if not stopped_by_app:
                th.pop("active", None)
            await self.broadcast({"type": "message", "threadID": tid, "message": msg})
            self._save(th)
            changed = bool((self.turns.get(tid) or {}).get("baseline"))
            await self._finish_turn(th, msg)
            self.busy.discard(tid)
            self.tasks.pop(tid, None)
            await self.broadcast({"type": "status", "threadID": tid, "busy": False})
            if changed and not cancelled and mode in ("build", "goal"):
                asyncio.create_task(self._show_phone(th))
            # messages sent after the loop's last steering check run as the next turn
            await self.broadcast({"type": "thread", "thread": self._summary(th)})
            waiting = self.queued.pop(tid, [])
            if waiting and tid in self._cache and not self._shutting_down and not stopped_by_app:
                modes = [m for _, m in waiting if m != "build"]
                self._start(th, [t for t, _ in waiting], modes[-1] if modes else "build")

    # ── mobile apps: show every update on the phone ──────────────────────
    PHONE_OFF = re.compile(r"\b(?:(?:don'?t|do not|dont|no need to|stop|never)\s+(?:\w+\s+){0,2}?"
                           r"(?:open|show|start|launch|run|display|pop|us)\w*|no(?:\s+phone)?)\b[^.?!\n]{0,30}?"
                           r"\b(?:pr[a-z]{1,3}v[a-z]{0,3}w|simulator|expo go|on (?:the|my) phone)\b", re.I)
    PHONE_ON = re.compile(r"\b(?:open|show|start|turn on|bring up|see)\b[^.?!\n]{0,40}"
                          r"\b(?:pr[a-z]{1,3}v[a-z]{0,3}w|phone|simulator)", re.I)

    def _phone_preference(self, th: dict, text: str):
        """The user can switch the automatic phone preview off ("don't open the
        preview") and on again ("show it on the phone")."""
        if self.PHONE_OFF.search(text or ""):
            th["phone_preview_off"] = True
        elif self.PHONE_ON.search(text or ""):
            th.pop("phone_preview_off", None)

    async def _show_phone(self, th: dict):
        """After a turn changed a mobile app, make sure its dev server runs and
        open the Phone tab, even when the agent didn't call phone_preview."""
        if th.get("phone_preview_off"):
            return
        try:
            from core.cantocode.mobile import detect
            if not detect(th["directory"]):
                return
            st = await self.mobile.start(th["directory"])
            await self.broadcast({"type": "mobile_open", "threadID": th["id"], "directory": th["directory"],
                                  "status": st})
        except Exception as e:
            log.warning("[CANTOCODE] showing the app on the phone failed: %s", e)

    async def resume_interrupted(self):
        """Carry on with turns that were still running when CantoWork closed."""
        if self.status != "ready":
            return
        for f in self.threads_dir.glob("*.json"):
            try:
                th = self._load(f.stem)
            except Exception:
                continue
            active = th.get("active")
            if not active or th["id"] in self.busy:
                continue
            if time.time() - float(active.get("since") or 0) > 7 * 86400:
                th.pop("active", None)        # too old to pick up blindly
                self._save(th)
                continue
            log.info("[CANTOCODE] resuming interrupted thread %s", th["id"])
            note = ("[CantoCode note: CantoWork was closed while you were working on this, so the last steps "
                    "may not have finished. Check the to-do list and the current state of the files, then "
                    "continue the task from where it stopped.]")
            self._start(th, [note], active.get("mode") or "build", resumed=True)

    # ── live notes for the UI: rate-limit waits and short notices ──────
    async def set_waiting(self, th: dict, info: dict | None):
        turn = self.turns.get(th["id"])
        if turn is not None:
            turn["waiting"] = info
        await self.broadcast({"type": "waiting", "threadID": th["id"], "waiting": info})

    async def notice(self, th: dict, text: str):
        turn = self.turns.get(th["id"])
        if turn is not None:
            turn["notice"] = text
        await self.broadcast({"type": "notice", "threadID": th["id"], "text": text})

    def retry_now(self, tid: str) -> bool:
        return resilience.retry_now(f"cc:{tid}")

    # ── ask_user cards ─────────────────────────────────────────────────
    async def question(self, th: dict, req: dict, part: dict | None = None) -> dict:
        """Show a question card and wait (as long as it takes) for the answer:
        {"answers": {qid: {"selected": [...], "text": "..."}}} or {"skipped": True}."""
        qid = new_id("q")
        req = dict(req, id=qid, threadID=th["id"], partID=(part or {}).get("id", ""), created=time.time())
        fut = asyncio.get_event_loop().create_future()
        self.questions[qid] = {"request": req, "future": fut}
        if part is not None:
            part["meta"] = dict(part.get("meta") or {}, question=req)
            part["status"] = "waiting"
            msg = next((m for m in reversed(th["messages"]) if any(p is part for p in m["parts"])), None)
            if msg:
                await self.put_part(th, msg, part)
        await self.broadcast({"type": "question", "request": req})
        try:
            return await fut
        finally:
            self.questions.pop(qid, None)
            await self.broadcast({"type": "question_done", "threadID": th["id"], "id": qid})

    async def answer_question(self, qid: str, answer: dict):
        pending = self.questions.get(qid)
        if not pending:
            raise RuntimeError("That question was already answered.")
        clean: dict = {"skipped": True} if answer.get("skipped") else {"answers": {}}
        if not answer.get("skipped"):
            for k, v in (answer.get("answers") or {}).items():
                if isinstance(v, dict):
                    clean["answers"][str(k)[:8]] = {
                        "selected": [str(x)[:120] for x in (v.get("selected") or [])][:10],
                        "text": str(v.get("text") or "")[:4000]}
        if not pending["future"].done():
            pending["future"].set_result(clean)

    async def abort(self, tid: str):
        self.queued.pop(tid, None)
        th = self._cache.get(tid)
        if th is not None:
            th.pop("active", None)
        task = self.tasks.get(tid)
        if task and not task.done():
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=10)
            except BaseException:
                pass

    # ── approvals ──────────────────────────────────────────────────────
    async def ask(self, th: dict, kind: str, title: str, detail: str, risky: str = "") -> bool:
        """Wait for the user's answer when needed. kind: 'edit' or 'command'."""
        tid = th["id"]
        if not risky and (self.state.get("approve", True) or kind in self.allowed.get(tid, set())):
            return True
        rid = new_id("a")
        req = {"id": rid, "threadID": tid, "kind": kind, "title": title, "detail": detail[:4000],
               "risky": risky}
        fut = asyncio.get_event_loop().create_future()
        self.approvals[rid] = {"request": req, "future": fut}
        await self.broadcast({"type": "approval", "request": req})
        try:
            answer = await fut
        finally:
            self.approvals.pop(rid, None)
            await self.broadcast({"type": "approval_done", "threadID": tid, "id": rid})
        if answer == "always" and not risky:
            self.allowed.setdefault(tid, set()).add(kind)
        return answer in ("once", "always")

    async def reply_permission(self, rid: str, reply: str, tid: str = ""):
        pending = self.approvals.get(rid)
        if not pending:
            raise RuntimeError("That request was already answered.")
        if not pending["future"].done():
            pending["future"].set_result(reply if reply in ("once", "always") else "reject")

    async def _cancel_approvals(self, tid: str):
        for rid, a in list(self.approvals.items()) + list(self.questions.items()):
            if a["request"]["threadID"] == tid and not a["future"].done():
                a["future"].cancel()

    # ── /btw: a side question that never touches the thread ───────────
    async def btw(self, tid: str, question: str) -> str:
        th = self._load(tid)
        if self.status != "ready":
            raise RuntimeError(self.status_detail)
        question = question.strip()
        if not question:
            raise RuntimeError("Type your side question after /btw.")
        bid = new_id("b")
        self.btws[bid] = asyncio.create_task(self._run_btw(th, bid, question))
        return bid

    async def _run_btw(self, th: dict, bid: str, question: str):
        from core.cantocode.agent import AgentLoop, _fit
        from core.engine import runtime
        from skills.workbench.shell import set_session_cwd

        tid = th["id"]
        side = {"id": tid, "directory": th["directory"], "messages": [],
                "history": [dict(m) for m in _fit(th["history"])[-40:]]
                + [{"role": "user", "content": question}]}
        sink = _SideSink(self, bid, tid)
        msg = {"id": bid, "role": "assistant", "parts": [], "created": time.time(), "model": ""}
        await self.broadcast({"type": "btw", "op": "start", "threadID": tid, "id": bid, "question": question})
        text, error = "", ""
        try:
            with runtime.session_scope(f"cantocode:{tid}:btw"):
                set_session_cwd(th["directory"])
                loop = AgentLoop(sink, side, msg, self.current_model(), {"tokens": 0}, mode="side")
                await loop.run()
            text = next((m.get("content") for m in reversed(side["history"])
                         if m.get("role") == "assistant" and m.get("content")), "")
        except asyncio.CancelledError:
            error = "Stopped."
        except Exception as e:
            log.exception("[CANTOCODE] side question failed")
            error = str(e)
        finally:
            self.btws.pop(bid, None)
            await self.broadcast({"type": "btw", "op": "done", "threadID": tid, "id": bid,
                                  "text": text, "error": error})

    def cancel_btw(self, bid: str):
        task = self.btws.get(bid)
        if task and not task.done():
            task.cancel()

    # ── /fork and /compact ─────────────────────────────────────────────
    async def fork(self, tid: str) -> dict:
        src = self._load(tid)
        now = time.time()
        th = {"id": new_id("th"), "title": f"Fork of {src.get('title') or 'thread'}"[:120],
              "directory": src["directory"], "created": now, "updated": now,
              "messages": json.loads(json.dumps(src["messages"])),
              "history": json.loads(json.dumps(src["history"])), "forked_from": tid}
        self._cache[th["id"]] = th
        self._save(th)
        await self.broadcast({"type": "thread", "thread": self._summary(th)})
        return self._summary(th)

    async def compact(self, tid: str) -> dict:
        from core.cantocode.agent import _size, compact_history
        if tid in self.busy:
            raise RuntimeError("Wait for CantoCode to finish (or stop it) before compacting.")
        th = self._load(tid)
        before = _size(th["history"])
        if not await compact_history(self.brain(), self.current_model(), th["history"]):
            return {"compacted": False, "before": before, "after": before}
        self._save(th)
        msg = await self.add_message(th, "assistant", "Compacted the conversation: the earlier part is now a "
                                                      "summary, so there's room to keep going.")
        msg["completed"] = time.time()
        msg["kind"] = "notice"
        self._save(th)
        return {"compacted": True, "before": before, "after": _size(th["history"])}

    # ── @ mentions: project files for the picker ──────────────────────
    def list_files(self, directory: str, query: str = "", limit: int = 40) -> list[dict]:
        root = os.path.abspath(directory or "")
        if not os.path.isdir(root):
            return []
        q = query.lower().replace("\\", "/")
        skip = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".next", ".cache",
                ".idea", ".vscode", "coverage", ".pytest_cache", ".mypy_cache", "target"}
        hits: list[tuple[int, str, bool]] = []
        seen = 0
        for cur, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip and not d.startswith(".")]
            rel_dir = os.path.relpath(cur, root).replace("\\", "/")
            rel_dir = "" if rel_dir == "." else rel_dir + "/"
            for name, is_dir in [(d, True) for d in dirs] + [(f, False) for f in files]:
                rel = rel_dir + name + ("/" if is_dir else "")
                seen += 1
                low = rel.lower()
                if q and q not in low:
                    continue
                score = (0 if name.lower().startswith(q) else 1 if q in name.lower() else 2) if q else rel.count("/")
                hits.append((score, rel, is_dir))
            if seen > 20_000:
                break
        hits.sort(key=lambda h: (h[0], len(h[1])))
        return [{"path": r, "dir": d} for _, r, d in hits[:limit]]

    # ── evidence: exact diffs per turn ────────────────────────────────
    def snapshot(self, tid: str, path: str):
        """Remember a file as it was before the first edit in this turn."""
        turn = self.turns.get(tid)
        if turn is None:
            return
        key = _norm(path)
        if key in turn["baseline"]:
            return
        try:
            if os.path.isfile(path) and os.path.getsize(path) <= MAX_DIFF_BYTES:
                turn["baseline"][key] = (path, Path(path).read_text(encoding="utf-8", errors="replace"))
            elif not os.path.exists(path):
                turn["baseline"][key] = (path, None)
        except Exception:
            pass

    async def _finish_turn(self, th: dict, msg: dict):
        tid = th["id"]
        turn = self.turns.pop(tid, None)
        if not turn:
            return
        files, befores = [], {}
        for _key, (path, before) in turn["baseline"].items():
            try:
                after = Path(path).read_text(encoding="utf-8", errors="replace") if os.path.isfile(path) else None
            except Exception:
                continue
            if before == after:
                continue
            befores[path] = before
            rel = os.path.relpath(path, th.get("directory") or os.path.dirname(path))
            diff = list(difflib.unified_diff((before or "").splitlines(keepends=True),
                                             (after or "").splitlines(keepends=True),
                                             f"a/{rel}", f"b/{rel}", n=3))
            files.append({"path": rel.replace("\\", "/"), "abs": path,
                          "additions": sum(1 for l in diff if l.startswith("+") and not l.startswith("+++")),
                          "deletions": sum(1 for l in diff if l.startswith("-") and not l.startswith("---")),
                          "status": "added" if before is None else ("deleted" if after is None else "modified"),
                          "patch": "".join(diff)[:200_000]})
        summary = {"messageID": msg["id"], "started": turn["started"], "ended": time.time(),
                   "files": sorted(files, key=lambda f: f["path"]), "shots": turn["shots"],
                   "tokens": turn["tokens"], "undo": bool(befores)}
        if befores:
            (self.turns_dir / f"{tid}.{msg['id']}.before.json").write_text(json.dumps(befores), encoding="utf-8")
        turns = self._load_turns(tid)
        turns.append(summary)
        (self.turns_dir / f"{tid}.json").write_text(json.dumps(turns[-200:]), encoding="utf-8")
        await self.broadcast({"type": "turn_end", "threadID": tid, "summary": summary})

    async def undo(self, tid: str, message_id: str) -> dict:
        """Restore every file the given turn changed to how it was before the turn."""
        turns = self._load_turns(tid)
        idx = next((i for i, t in enumerate(turns) if t.get("messageID") == message_id), None)
        if idx is None:
            raise RuntimeError("That turn isn't in this thread.")
        if any(t.get("files") and not t.get("reverted") for t in turns[idx + 1:]):
            raise RuntimeError("A later turn changed files too — undo that one first.")
        path = self.turns_dir / f"{tid}.{message_id}.before.json"
        if not path.exists():
            raise RuntimeError("There's nothing to undo for that turn.")
        befores = json.loads(path.read_text(encoding="utf-8"))
        restored = 0
        for file, before in befores.items():
            try:
                if before is None:
                    if os.path.isfile(file):
                        os.remove(file)
                else:
                    os.makedirs(os.path.dirname(file), exist_ok=True)
                    Path(file).write_text(before, encoding="utf-8")
                restored += 1
            except Exception as e:
                log.warning(f"[CANTOCODE] undo couldn't restore {file}: {e}")
        turns[idx]["reverted"] = True
        (self.turns_dir / f"{tid}.json").write_text(json.dumps(turns[-200:]), encoding="utf-8")
        path.unlink(missing_ok=True)
        th = self._load(tid)
        th["history"].append({"role": "user", "content": (
            "[Note from CantoCode: the user pressed Undo on an earlier turn. Every file it changed is back "
            "to how it was before that turn.]")})
        th["history"].append({"role": "assistant", "content": "Understood — those changes were undone."})
        self._save(th)
        await self.broadcast({"type": "turn_reverted", "threadID": tid, "messageID": message_id})
        return {"restored": restored}

    def _load_turns(self, tid: str) -> list:
        try:
            return json.loads((self.turns_dir / f"{tid}.json").read_text(encoding="utf-8"))
        except Exception:
            return []

    # ── browser → UI ───────────────────────────────────────────────────
    def _on_frame(self, frame: dict):
        if not self.clients:
            return
        asyncio.get_event_loop().create_task(self.broadcast(
            {"type": "browser_frame", "threadID": self._active_tid, **frame}))

    def _on_browser_event(self, ev: dict):
        tid = self._active_tid
        if ev.get("event") == "screenshot" and ev.get("path") and tid in self.turns:
            self.turns[tid]["shots"].append({"path": ev["path"], "at": time.time()})
        payload = {k: v for k, v in ev.items() if k != "image"}
        asyncio.get_event_loop().create_task(self.broadcast({"type": "browser", "threadID": tid, **payload}))

    # ── UI fan-out ─────────────────────────────────────────────────────
    async def broadcast(self, data: dict):
        if not self.clients:
            return
        msg = json.dumps(data, default=str)
        for ws in list(self.clients):
            try:
                await ws.send_text(msg)
            except Exception:
                self.clients.discard(ws)

    def public_state(self) -> dict:
        return {"engine": {"status": self.status, "detail": self.status_detail},
                "approve": bool(self.state.get("approve", True)),
                "model": self.current_model(), "models": self.models(),
                "projects": self.state.get("projects", []),
                "busy": sorted(self.busy),
                "servers": self.servers.list(),
                "browser": {"open": bool(browser.page and not browser.page.is_closed()),
                            "url": browser.page.url if browser.page and not browser.page.is_closed() else ""}}

    async def broadcast_state(self):
        await self.broadcast({"type": "state", "state": self.public_state()})

    # ── themes (animated backgrounds) ──────────────────────────────────
    def theme_catalog(self) -> dict:
        from core.cantocode import themes
        return themes.catalog(self.state)

    async def set_theme(self, **changes) -> dict:
        """Switch the background or its options ({id, dim, blur, motion, effects});
        every open CantoCode window follows."""
        from core.cantocode import themes
        cur = themes.prefs(self.state)
        if "id" in changes:
            tid = str(changes["id"] or "")
            if tid and not themes.get(tid):
                raise RuntimeError("That theme doesn't exist.")
            cur["id"] = tid
            if tid != (self.state.get("theme") or {}).get("id"):
                cur["dim"] = cur["blur"] = None     # a new theme starts with its own look
        for k in ("dim", "blur"):
            if k in changes:
                cur[k] = None if changes[k] is None else float(changes[k])
        for k in ("motion", "effects"):
            if k in changes:
                cur[k] = bool(changes[k])
        self.state["theme"] = cur
        self._save_state()
        await self.broadcast({"type": "theme", "catalog": self.theme_catalog()})
        return cur

    async def themes_changed(self):
        await self.broadcast({"type": "theme", "catalog": self.theme_catalog()})

    def set_settings(self, approve: bool | None = None, model: str | None = None):
        if approve is not None:
            self.state["approve"] = bool(approve)
        if model:
            self.state["model"] = model
        self._save_state()


class _SideSink:
    """Stands in for the harness while a /btw side question runs: its steps
    and text go to the UI's side-question panel, never into the thread."""

    def __init__(self, cc: CantoCode, bid: str, tid: str):
        self._cc, self._bid, self._tid = cc, bid, tid

    def __getattr__(self, name):
        return getattr(self._cc, name)

    def _save(self, th):
        pass

    def snapshot(self, tid, path):
        pass

    async def put_part(self, th, msg, part):
        if not any(p is part for p in msg["parts"]):
            msg["parts"].append(part)
        await self._cc.broadcast({"type": "btw", "op": "part", "threadID": self._tid, "id": self._bid,
                                  "part": {k: v for k, v in part.items() if k != "output"}})

    async def part_delta(self, th, msg, part, text):
        part["text"] = (part.get("text") or "") + text
        if part.get("type") == "text":
            await self._cc.broadcast({"type": "btw", "op": "delta", "threadID": self._tid, "id": self._bid,
                                      "text": text})

    async def notice(self, th, text):
        pass

    async def set_waiting(self, th, info):
        await self._cc.broadcast({"type": "btw", "op": "waiting", "threadID": self._tid, "id": self._bid,
                                  "waiting": info})

    async def ask(self, *a, **k) -> bool:
        return False


cantocode = CantoCode()
