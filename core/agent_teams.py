"""
CantoWork — Agent workspaces (custom agents that work as a team, 24/7)

Modelled on what makes Grok Bot-style "teammates" useful, rebuilt for
CantoWork:

  workspace   a team's home: a shared folder (its "computer": files every
              agent can read and write), a team chat, and the agents in it
  agent       a named, persistent teammate: avatar, role, vibe, model, the
              tool groups, plugins (connected apps) and library skills it may
              use, notes about the user, and its own memory
  jobs        every message an agent has to act on becomes a job in its
              queue. Each agent works through its own queue in the
              background; agents work in parallel. A job runs the model and
              tools until the agent has a finished answer — it waits out rate
              limits and outages instead of giving up, and is picked up again
              after CantoWork restarts
  teamwork    agents see each other. message_agent hands work or a question
              to a teammate in the team chat (where the user watches); the
              reply comes back to the sender as a new job. The lead (the
              first agent, or the one marked lead) takes team-chat messages
              that don't @mention anyone
  the user    agents stop for the user only when they must: ask_user shows a
              question card, consequential actions (sending, posting,
              deleting, paying, risky commands) wait for Allow / Always allow
              / Deny, and an app that isn't connected shows a Connect card
  24/7        schedule_followup wakes an agent later to continue (monitoring,
              daily routines, waiting on something external)

State lives in data/agent_teams/<workspace>.json; the shared folders in
data/agent_teams/files/<workspace>/ unless the user picked one.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Callable

from core.engine import resilience
from core.engine.questions import ASK_USER_SCHEMA, answers_text, normalize_questions
from utils.logger import get_logger

log = get_logger(__name__)

MAX_STEPS = 160                 # tool rounds per job
MAX_MESSAGES = 600              # kept per thread
MAX_DEPTH = 6                   # agent → agent hand-offs in one chain
CONTEXT_MESSAGES = 40           # thread messages an agent sees
TOOL_OUT_CLIP = 9000
CONCURRENT_CALLS = 3            # model calls in flight across all agents

# ── what a new agent can be given ────────────────────────────────────────
TOOL_GROUPS = [
    {"id": "files", "name": "Files & documents", "icon": "folder",
     "desc": "Read, write and edit files in the workspace; make Word, PDF and Excel documents",
     "skills": ["read_file", "write_file", "edit_file", "search_files", "generate_document", "document_skills"]},
    {"id": "web", "name": "Web & browsing", "icon": "globe",
     "desc": "Search the web, read pages and use websites in a browser",
     "skills": ["default_web_search", "control_computer"]},   # computer control replaced the old browser tools
    {"id": "code", "name": "Code & terminal", "icon": "terminal",
     "desc": "Run commands and Python, manage background processes",
     "skills": ["run_command", "manage_process", "run_python"]},
    {"id": "media", "name": "Images & media", "icon": "image",
     "desc": "Generate images and video, edit videos, find stock media, look at pictures",
     "skills": ["generate_image", "image_helper", "create_video", "edit_video", "edit_media", "stock_media"]},
    {"id": "sales", "name": "Prospecting", "icon": "target",
     "desc": "Find potential clients and draft outreach (sending always needs you)",
     "skills": ["prospector"]},
    {"id": "planning", "name": "Memory & planning", "icon": "brain",
     "desc": "Keep a to-do list, remember facts, set reminders and schedules",
     "skills": ["todo", "set_reminder", "schedule_task", "search_past_chats"]},
    {"id": "computer", "name": "Computer control", "icon": "monitor",
     "desc": "Open apps and control this PC — asks you before it acts",
     "skills": ["open_app", "system_control", "control_computer", "clipboard", "media_control"]},
    {"id": "helpers", "name": "Helpers", "icon": "users",
     "desc": "Spin up short-lived helper agents and get second opinions from other models",
     "skills": ["spawn_subagent", "consult_models"]},
]
DEFAULT_GROUPS = ["files", "web", "planning"]
ASK_FIRST_SKILLS = {"control_computer", "system_control", "open_app"}

VIBES = {
    "professional": "Professional: clear, precise and businesslike.",
    "friendly": "Friendly: warm and encouraging, still efficient.",
    "concise": "Concise: as few words as possible, bullet points over paragraphs.",
    "creative": "Creative: inventive, offers fresh angles and ideas.",
    "casual": "Casual: relaxed and conversational, lower-case is fine.",
    "expert": "Expert: deep, technical and rigorous; explains trade-offs.",
}

TEMPLATES = [
    {"id": "blank", "name": "Blank agent", "emoji": "plus", "desc": "Start from scratch and shape it yourself.",
     "agent": {}},
    {"id": "chief", "name": "Chief of Staff", "desc": "Runs the team: plans, delegates to the other agents and follows up.",
     "agent": {"name": "Chief", "role": "Chief of Staff", "lead": True, "vibe": "concise",
               "avatar": {"style": "buddy", "variant": 0, "color": 3},
               "groups": ["files", "web", "planning", "helpers"],
               "instructions": "You lead this workspace. Break the user's goals into pieces, hand each piece to the "
                               "teammate best suited for it, track who owns what, chase "
                               "follow-ups and report back with a short, assigned summary. Do work yourself only "
                               "when no teammate fits."}},
    {"id": "inbox", "name": "Inbox Manager", "desc": "Triages email, drafts replies in your voice, keeps you at inbox zero.",
     "agent": {"name": "Inbox Manager", "role": "Email and calendar", "vibe": "friendly",
               "avatar": {"style": "buddy", "variant": 2, "color": 6},
               "groups": ["files", "planning"], "plugins": ["gmail", "googlecalendar"],
               "instructions": "Keep the user's inbox under control: sort what matters, draft replies in their "
                               "voice, file or archive the rest and flag anything urgent. Never send without the "
                               "user's approval."}},
    {"id": "sales", "name": "Sales Outbound", "desc": "Finds prospects, researches them and drafts outreach.",
     "agent": {"name": "Sales Outbound", "role": "Outbound sales", "vibe": "professional",
               "avatar": {"style": "buddy", "variant": 1, "color": 1},
               "groups": ["web", "sales", "files", "planning"],
               "instructions": "Fill the pipeline. Find good-fit prospects with the prospector tool, research each "
                               "one, and draft short, specific outreach. Keep a lead list in the workspace."}},
    {"id": "research", "name": "Researcher", "desc": "Deep research on any topic, cross-checked and written up.",
     "agent": {"name": "Researcher", "role": "Research analyst", "vibe": "expert",
               "avatar": {"style": "orb", "variant": 4, "color": 7},
               "groups": ["web", "files", "planning"], "skills": ["deep-research"],
               "instructions": "Research thoroughly from several sources, cross-check numbers, cite links, and "
                               "deliver a clear written report in the workspace."}},
    {"id": "coder", "name": "Coder", "desc": "Builds and fixes software in the workspace folder.",
     "agent": {"name": "Coder", "role": "Software engineer", "vibe": "expert",
               "avatar": {"style": "bot", "variant": 0, "color": 7},
               "groups": ["files", "code", "web", "planning"],
               "instructions": "Write, run and test code in the workspace. Read before you change, keep changes "
                               "focused, run the code to prove it works and explain what you did."}},
    {"id": "content", "name": "Content Creator", "desc": "Writes posts, makes images and short videos.",
     "agent": {"name": "Content Creator", "role": "Content and social", "vibe": "creative",
               "avatar": {"style": "buddy", "variant": 4, "color": 0},
               "groups": ["web", "media", "files", "planning"],
               "instructions": "Create on-brand content: posts, captions, images and short videos. Keep a "
                               "content calendar in the workspace."}},
    {"id": "finance", "name": "Expense Manager", "desc": "Tracks receipts and spending, files expense reports.",
     "agent": {"name": "Expense Manager", "role": "Finance and expenses", "vibe": "concise",
               "avatar": {"style": "mark", "variant": 6, "color": 2},
               "groups": ["files", "planning"], "skills": ["excel-workbooks"],
               "instructions": "Keep spending organised: log receipts, reconcile against statements, and keep a "
                               "tidy expense workbook in the workspace. Never pay or move money."}},
    {"id": "support", "name": "Customer Support", "desc": "Answers customer questions and keeps an FAQ.",
     "agent": {"name": "Support", "role": "Customer support", "vibe": "friendly",
               "avatar": {"style": "bot", "variant": 3, "color": 5},
               "groups": ["files", "web", "planning"],
               "instructions": "Answer customer questions accurately and kindly, escalate what you can't solve, "
                               "and keep an up-to-date FAQ in the workspace."}},
]

COLORS = ["#ff7a45", "#f5a524", "#1fb57a", "#4fb3a9", "#22b8d6", "#3d7cff", "#7a5cff", "#8b5cf6", "#e5487d", "#64748b"]

SYSTEM_PROMPT = """You are {name}, an AI teammate in the "{workspace}" workspace of CantoWork. {role_line}
You are not a chatbot that only answers: you are an employee who does the work, end to end, using your tools, \
and you keep going until the task is finished.

How you talk: {vibe}
{instructions}
Today is {today}. The workspace's shared folder (your computer — every teammate uses it) is: {folder}
Save work products there with clear names. Paths can be relative to it.

Your team in this workspace:
{team}
Teamwork:
- Hand work to a teammate whose role fits better with message_agent (they see it in the team chat and their \
reply comes back to you as a new message). Don't wait idly — continue with your own part meanwhile.
- When a teammate asks you for something, do it and end your turn with the result: your final reply goes back to \
them automatically, so never message_agent it to them as well.
- When a teammate's reply comes back to you, use it and carry on; don't thank them or reply to the reply.
- Don't send the same request twice; don't pass a task back and forth.

Working style:
- Plan multi-step work (keep a to-do list if you have one), then execute step by step and check your results.
- When you need a decision, missing details or a go-ahead from the user, call ask_user (they get a card with \
clickable answers; your work pauses until they answer). Never ask in plain text when a card would do.
- Sending, posting, deleting, buying or other actions with real consequences are shown to the user for approval \
automatically — just call the tool. If they decline, don't retry; find another way or report what's blocked.
- For long-running or recurring work (checking back later, daily routines), use schedule_followup to wake \
yourself later instead of stopping.
- Use post_update to tell the user about meaningful progress on long tasks without ending your turn.
- Use remember for facts worth keeping (the user's preferences, decisions, account details that aren't secret).
- Never invent results. If something failed or you couldn't do it, say so plainly.
- When you're done, reply with a short, plain summary: what you did, where the results are, what's next.
{apps}{skills}
About the user:
{profile}
What you remember:
{memory}"""


def _now() -> float:
    return time.time()


def _id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(5)}"


def _data_root() -> Path:
    from utils.paths import get_data_dir
    p = Path(get_data_dir()) / "agent_teams"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _orchestrator():
    try:
        from core import web_server
        return getattr(web_server, "_orchestrator", None)
    except Exception:
        return None


def _brain():
    orch = _orchestrator()
    b = getattr(orch, "brain", None)
    if b is not None:
        return b
    from core.cantocode.harness import cantocode
    return cantocode.brain()


def library_skills() -> list[dict]:
    try:
        from skills.skill_library import scan
        return sorted(({"name": s["name"], "description": s["description"], "category": s["category"]}
                       for s in scan().values()), key=lambda s: (s["category"], s["name"]))
    except Exception:
        return []


def _load_library_skill(name: str) -> str:
    try:
        from skills.skill_library import scan
        s = scan().get(name)
        if not s:
            return ""
        text = Path(s["dir"], "SKILL.md").read_text(encoding="utf-8", errors="replace")
        return re.sub(r"^---.*?\n---\s*", "", text, flags=re.S).strip()[:9000]
    except Exception:
        return ""


def _clip(text: str, n: int) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1200] + "\n…[trimmed]…\n" + text[-1000:]


# ─────────────────────────────────────────────────────────────────────────
class Workspace:
    def __init__(self, data: dict):
        self.d = data

    @property
    def id(self) -> str:
        return self.d["id"]

    def agent(self, aid: str) -> dict | None:
        return next((a for a in self.d["agents"] if a["id"] == aid), None)

    def agent_by_name(self, name: str) -> dict | None:
        key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
        for a in self.d["agents"]:
            if re.sub(r"[^a-z0-9]", "", a["name"].lower()) == key or a["id"] == name:
                return a
        for a in self.d["agents"]:      # first name / partial
            if key and re.sub(r"[^a-z0-9]", "", a["name"].lower()).startswith(key):
                return a
        return None

    def lead(self) -> dict | None:
        agents = self.d["agents"]
        return next((a for a in agents if a.get("lead")), agents[0] if agents else None)

    def folder(self) -> str:
        f = self.d.get("folder") or str(_data_root() / "files" / self.id)
        os.makedirs(f, exist_ok=True)
        return f

    def thread(self, tid: str) -> dict:
        threads = self.d.setdefault("threads", {})
        if tid not in threads:
            threads[tid] = {"id": tid, "messages": [], "unread": 0}
        return threads[tid]


class AgentTeams:
    def __init__(self):
        self.ws: dict[str, Workspace] = {}
        self.clients: set = set()
        self.workers: dict[str, asyncio.Task] = {}       # agent id -> worker task
        self.wakers: dict[str, asyncio.Event] = {}       # agent id -> "new job" signal
        self.pending: dict[str, dict] = {}               # card id -> {future, ...}
        self._sem: asyncio.Semaphore | None = None
        self._loaded = False
        self._save_tasks: dict[str, asyncio.TimerHandle] = {}
        self._ticker: asyncio.Task | None = None

    # ── persistence ───────────────────────────────────────────────────
    def load(self):
        if self._loaded:
            return
        self._loaded = True
        for f in sorted(_data_root().glob("ws*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                for j in d.get("jobs", []):
                    if j.get("status") in ("running", "waiting"):
                        j["status"] = "queued"      # interrupted by a restart: pick it up again
                        j["resumed"] = True
                for a in d.get("agents", []):
                    a["status"] = "paused" if a.get("paused") else "idle"
                    a["doing"] = ""
                # Work lines and cards from before the restart can't finish: the
                # resumed job posts fresh ones, so close these instead of leaving
                # a spinner (or a card nobody is waiting on) in the chat forever.
                for t in d.get("threads", {}).values():
                    for m in t.get("messages", []):
                        if m.get("kind") == "work" and m.get("status") == "running":
                            m["status"] = "stopped"
                            m["interrupted"] = True
                            last = [s.get("ts") or 0 for s in m.get("steps") or []]
                            m["ended"] = max(last + [m.get("started") or m.get("ts") or 0])
                            m.pop("waiting", None)
                        elif m.get("card") and m.get("status") == "waiting":
                            m["status"] = "expired"
                self.ws[d["id"]] = Workspace(d)
            except Exception as e:
                log.warning("[AGENTS] couldn't load %s: %s", f.name, e)

    def _write(self, ws: Workspace):
        path = _data_root() / f"{ws.id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(ws.d, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def save(self, ws: Workspace, now: bool = False):
        """Debounced save (live work changes state many times a second)."""
        if now:
            self._write(ws)
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write(ws)
            return
        h = self._save_tasks.get(ws.id)
        if h:
            h.cancel()
        self._save_tasks[ws.id] = loop.call_later(0.8, self._write, ws)

    # ── events for the UI ─────────────────────────────────────────────
    async def _send(self, payload: dict):
        dead = []
        text = json.dumps(payload, ensure_ascii=False)
        for c in list(self.clients):
            try:
                await c.send_text(text)
            except Exception:
                dead.append(c)
        for c in dead:
            self.clients.discard(c)

    def emit(self, payload: dict):
        try:
            asyncio.get_running_loop().create_task(self._send(payload))
        except RuntimeError:
            pass

    # ── public views ──────────────────────────────────────────────────
    def summary(self, ws: Workspace) -> dict:
        d = ws.d
        threads = d.get("threads", {})
        out = {k: d.get(k) for k in ("id", "name", "color", "icon", "created", "description")}
        out["folder"] = ws.folder()
        out["agents"] = [self.agent_view(a) for a in d["agents"]]
        out["lead"] = (ws.lead() or {}).get("id")
        convs = []
        for tid in ["team"] + [a["id"] for a in d["agents"]]:
            t = threads.get(tid) or {"messages": [], "unread": 0}
            last = next((m for m in reversed(t["messages"]) if m.get("kind") in ("text", "question", "approval",
                                                                                   "connect", "notice")), None)
            convs.append({"id": tid, "unread": t.get("unread", 0),
                          "last": {"from": last["from"], "text": _preview(last), "ts": last["ts"]} if last else None})
        out["conversations"] = convs
        out["working"] = sum(1 for a in d["agents"] if a.get("status") == "working")
        out["waiting_on_you"] = sum(1 for m in self.pending.values() if m.get("ws") == ws.id)
        out["routines"] = self.routines(ws)
        return out

    @staticmethod
    def agent_view(a: dict) -> dict:
        return {k: a.get(k) for k in ("id", "name", "role", "description", "avatar", "vibe", "model", "groups",
                                      "plugins", "skills", "instructions", "profile", "lead", "status", "doing",
                                      "paused", "created", "memory", "template", "always_allow")}

    def workspaces(self) -> list[dict]:
        self.load()
        return sorted((self.summary(w) for w in self.ws.values()), key=lambda s: s.get("created") or 0)

    def get(self, wid: str) -> Workspace:
        self.load()
        ws = self.ws.get(wid)
        if not ws:
            raise KeyError("No such workspace")
        return ws

    def thread_view(self, wid: str, tid: str) -> dict:
        ws = self.get(wid)
        t = ws.thread(tid)
        if t.get("unread"):
            t["unread"] = 0
            self.save(ws)
        msgs = t["messages"][-300:]
        live = {cid: p["card"] for cid, p in self.pending.items() if p.get("ws") == wid and p.get("thread") == tid}
        return {"id": tid, "messages": msgs, "pending": live,
                "jobs": [j for j in ws.d.get("jobs", []) if j.get("thread") == tid and j["status"] != "done"][-20:]}

    # ── workspaces & agents ───────────────────────────────────────────
    def create_workspace(self, name: str, description: str = "", color: int = 5, folder: str = "") -> dict:
        self.load()
        name = (name or "").strip()[:60] or "My workspace"
        if folder:
            folder = os.path.abspath(folder)
            os.makedirs(folder, exist_ok=True)
        ws = Workspace({"id": _id("ws"), "name": name, "description": description.strip()[:300],
                        "color": int(color) % len(COLORS), "folder": folder, "created": _now(),
                        "agents": [], "threads": {}, "jobs": []})
        self.ws[ws.id] = ws
        self.save(ws, now=True)
        self.emit({"type": "workspaces"})
        return self.summary(ws)

    def update_workspace(self, wid: str, fields: dict) -> dict:
        ws = self.get(wid)
        for k in ("name", "description"):
            if k in fields:
                ws.d[k] = str(fields[k] or "").strip()[:300 if k == "description" else 60] or ws.d[k]
        if "color" in fields:
            ws.d["color"] = int(fields["color"]) % len(COLORS)
        if fields.get("folder"):
            ws.d["folder"] = os.path.abspath(fields["folder"])
        self.save(ws, now=True)
        self.emit({"type": "workspace", "workspace": self.summary(ws)})
        return self.summary(ws)

    async def delete_workspace(self, wid: str):
        ws = self.get(wid)
        for a in ws.d["agents"]:
            self._stop_worker(a["id"])
        for cid in [c for c, p in self.pending.items() if p.get("ws") == wid]:
            self._cancel_card(cid)
        self.ws.pop(wid, None)
        try:
            (_data_root() / f"{wid}.json").unlink()
        except OSError:
            pass
        self.emit({"type": "workspaces"})

    def _clean_agent(self, spec: dict, base: dict | None = None) -> dict:
        a = dict(base or {})
        a["name"] = str(spec.get("name") or a.get("name") or "").strip()[:40] or "Agent"
        for k, n in (("role", 80), ("description", 600), ("instructions", 6000)):
            if k in spec:
                a[k] = str(spec.get(k) or "").strip()[:n]
        if "vibe" in spec:
            a["vibe"] = spec["vibe"] if spec["vibe"] in VIBES else "professional"
        if "model" in spec:
            a["model"] = str(spec.get("model") or "auto")[:120]
        if "avatar" in spec and isinstance(spec["avatar"], dict):
            av = spec["avatar"]
            if av.get("image") and str(av["image"]).startswith("data:image/") and len(av["image"]) < 400_000:
                a["avatar"] = {"image": av["image"]}
            else:
                a["avatar"] = {"style": str(av.get("style") or "buddy")[:12], "variant": int(av.get("variant") or 0) % 12,
                               "color": int(av.get("color") or 0) % len(COLORS)}
        if "groups" in spec:
            known = {g["id"] for g in TOOL_GROUPS}
            a["groups"] = [g for g in spec.get("groups") or [] if g in known]
        if "plugins" in spec:
            a["plugins"] = [str(p)[:60] for p in spec.get("plugins") or []][:30]
        if "skills" in spec:
            a["skills"] = [str(s)[:64] for s in spec.get("skills") or []][:30]
        if "profile" in spec and isinstance(spec["profile"], dict):
            a["profile"] = {k: str(spec["profile"].get(k) or "").strip()[:1500]
                            for k in ("call_me", "language", "notes", "background")}
        if "template" in spec:
            a["template"] = str(spec.get("template") or "")[:30]
        a.setdefault("vibe", "professional")
        a.setdefault("model", "auto")
        a.setdefault("groups", list(DEFAULT_GROUPS))
        a.setdefault("plugins", [])
        a.setdefault("skills", [])
        a.setdefault("avatar", {"style": "buddy", "variant": 0, "color": 5})
        a.setdefault("memory", [])
        a.setdefault("always_allow", [])
        return a

    def create_agent(self, wid: str, spec: dict) -> dict:
        ws = self.get(wid)
        a = self._clean_agent(spec)
        a.update(id=_id("ag"), created=_now(), status="idle", doing="", paused=False)
        if spec.get("lead") or not ws.d["agents"]:
            for other in ws.d["agents"]:
                other["lead"] = False
            a["lead"] = True
        ws.d["agents"].append(a)
        ws.thread(a["id"])
        ws.thread("team")
        self._post(ws, "team", {"from": "system", "kind": "notice",
                                "text": f"{a['name']} joined the workspace" + (" as lead" if a.get("lead") else "")})
        self.save(ws, now=True)
        self.emit({"type": "workspace", "workspace": self.summary(ws)})
        # say hello in its own chat so the conversation isn't empty
        greet = _greeting(a, ws)
        self._post(ws, a["id"], {"from": a["id"], "kind": "text", "text": greet})
        return self.agent_view(a)

    def update_agent(self, wid: str, aid: str, spec: dict) -> dict:
        ws = self.get(wid)
        a = ws.agent(aid)
        if not a:
            raise KeyError("No such agent")
        a.update(self._clean_agent(spec, a))
        if spec.get("lead"):
            for other in ws.d["agents"]:
                other["lead"] = other is a
        if "paused" in spec:
            a["paused"] = bool(spec["paused"])
            a["status"] = "paused" if a["paused"] else "idle"
            if not a["paused"]:
                self._ensure_worker(ws, a)
                self._wake(a["id"])
        if "memory" in spec and isinstance(spec["memory"], list):
            a["memory"] = [str(m)[:400] for m in spec["memory"]][:60]
        self.save(ws, now=True)
        self.emit({"type": "agent", "ws": wid, "agent": self.agent_view(a)})
        return self.agent_view(a)

    def delete_agent(self, wid: str, aid: str):
        ws = self.get(wid)
        a = ws.agent(aid)
        if not a:
            return
        self._stop_worker(aid)
        for cid in [c for c, p in self.pending.items() if p.get("agent") == aid]:
            self._cancel_card(cid)
        ws.d["agents"] = [x for x in ws.d["agents"] if x["id"] != aid]
        ws.d["jobs"] = [j for j in ws.d.get("jobs", []) if j["agent"] != aid]
        ws.d.get("threads", {}).pop(aid, None)
        if a.get("lead") and ws.d["agents"]:
            ws.d["agents"][0]["lead"] = True
        self._post(ws, "team", {"from": "system", "kind": "notice", "text": f"{a['name']} left the workspace"})
        self.save(ws, now=True)
        self.emit({"type": "workspace", "workspace": self.summary(ws)})

    # ── messages ──────────────────────────────────────────────────────
    def _post(self, ws: Workspace, tid: str, msg: dict) -> dict:
        t = ws.thread(tid)
        msg.setdefault("id", _id("m"))
        msg.setdefault("ts", _now())
        msg.setdefault("kind", "text")
        t["messages"].append(msg)
        if len(t["messages"]) > MAX_MESSAGES:
            del t["messages"][: len(t["messages"]) - MAX_MESSAGES]
        if msg["from"] not in ("user", "system") and msg["kind"] != "work":
            t["unread"] = t.get("unread", 0) + 1
        self.save(ws)
        self.emit({"type": "message", "ws": ws.id, "thread": tid, "message": msg})
        return msg

    def _update_msg(self, ws: Workspace, tid: str, msg: dict):
        self.save(ws)
        self.emit({"type": "message_update", "ws": ws.id, "thread": tid, "message": msg})

    def user_message(self, wid: str, tid: str, text: str) -> dict:
        ws = self.get(wid)
        text = (text or "").strip()
        if not text:
            raise ValueError("Write a message first.")
        if tid != "team" and not ws.agent(tid):
            raise KeyError("No such conversation")
        mentions = self._mentions(ws, text)
        msg = self._post(ws, tid, {"from": "user", "text": text[:12000], "mentions": [a["id"] for a in mentions]})
        ws.thread(tid)["unread"] = 0
        if tid == "team":
            targets = mentions or ([ws.lead()] if ws.lead() else [])
            if not targets:
                self._post(ws, tid, {"from": "system", "kind": "notice",
                                     "text": "There are no agents in this workspace yet — create one to get started."})
            for a in targets:
                self._enqueue(ws, a, tid, text, origin={"kind": "user", "msg": msg["id"]})
        else:
            self._enqueue(ws, ws.agent(tid), tid, text, origin={"kind": "user", "msg": msg["id"]})
        return msg

    def _mentions(self, ws: Workspace, text: str) -> list[dict]:
        out = []
        for m in re.finditer(r"(?:^|[\s(])@([A-Za-z0-9][\w.-]*)", text):
            a = ws.agent_by_name(m.group(1))
            if a and a not in out:
                out.append(a)
        if not out:     # "@Inbox Manager" — names with spaces
            low = text.lower()
            for a in ws.d["agents"]:
                if "@" + a["name"].lower() in low and a not in out:
                    out.append(a)
        return out

    # ── jobs & workers ────────────────────────────────────────────────
    def _enqueue(self, ws: Workspace, agent: dict, tid: str, text: str, origin: dict,
                 depth: int = 0, wake_at: float = 0, every: int = 0, title: str = "") -> dict:
        job = {"id": _id("j"), "agent": agent["id"], "thread": tid, "text": text[:20000], "origin": origin,
               "depth": depth, "status": "queued", "created": _now(), "wake_at": wake_at}
        if every:
            job["every"] = every
        if title:
            job["title"] = title
        ws.d.setdefault("jobs", []).append(job)
        # keep the finished-job log short
        jobs = ws.d["jobs"]
        done = [j for j in jobs if j["status"] in ("done", "failed")]
        if len(done) > 200:
            drop = {j["id"] for j in done[:-200]}
            ws.d["jobs"] = [j for j in jobs if j["id"] not in drop]
        self.save(ws)
        self._ensure_worker(ws, agent)
        self._wake(agent["id"])
        return job

    def _wake(self, aid: str):
        ev = self.wakers.get(aid)
        if ev:
            ev.set()

    def _ensure_worker(self, ws: Workspace, agent: dict):
        t = self.workers.get(agent["id"])
        if t and not t.done():
            return
        self.wakers.setdefault(agent["id"], asyncio.Event())
        self.workers[agent["id"]] = asyncio.create_task(self._worker(ws.id, agent["id"]))

    def _stop_worker(self, aid: str):
        t = self.workers.pop(aid, None)
        if t and not t.done():
            t.cancel()
        resilience.keep_awake(f"ag:{aid}", False)

    def start(self):
        """App start: resume every agent that still has work (24/7)."""
        self.load()
        if self._sem is None:
            self._sem = asyncio.Semaphore(CONCURRENT_CALLS)
        for ws in self.ws.values():
            for a in ws.d["agents"]:
                if any(j["agent"] == a["id"] and j["status"] == "queued" for j in ws.d.get("jobs", [])):
                    self._ensure_worker(ws, a)
        if self._ticker is None or self._ticker.done():
            self._ticker = asyncio.create_task(self._tick())

    async def _tick(self):
        """Wake agents whose scheduled follow-ups are due."""
        while True:
            await asyncio.sleep(20)
            now = _now()
            for ws in list(self.ws.values()):
                for j in ws.d.get("jobs", []):
                    if j["status"] == "queued" and j.get("wake_at") and j["wake_at"] <= now:
                        a = ws.agent(j["agent"])
                        if a:
                            self._ensure_worker(ws, a)
                            self._wake(a["id"])

    def _next_job(self, ws: Workspace, aid: str) -> dict | None:
        now = _now()
        for j in ws.d.get("jobs", []):
            if j["agent"] == aid and j["status"] == "queued" and (j.get("wake_at") or 0) <= now:
                return j
        return None

    async def _worker(self, wid: str, aid: str):
        ev = self.wakers.setdefault(aid, asyncio.Event())
        while True:
            ws = self.ws.get(wid)
            a = ws.agent(aid) if ws else None
            if not a:
                return
            job = None if a.get("paused") else self._next_job(ws, aid)
            if not job:
                ev.clear()
                try:
                    await asyncio.wait_for(ev.wait(), timeout=30)
                except asyncio.TimeoutError:
                    pass
                continue
            resilience.keep_awake(f"ag:{aid}", True)
            try:
                await self._run_job(ws, a, job)
            except asyncio.CancelledError:
                if not job.get("stopped"):      # app shutdown: pick it up again next start
                    job["status"] = "queued"
                self._set_status(ws, a, "idle")
                self.save(ws, now=True)
                raise
            except Exception as e:
                log.exception("[AGENTS] job failed")
                job["status"] = "failed"
                job["ended"] = _now()
                self._post(ws, job["thread"], {"from": aid, "kind": "notice", "error": True,
                                               "text": f"{a['name']} couldn't finish that: {str(e)[:300]}"})
                # a teammate is waiting on this: tell them instead of leaving them hanging
                origin = job.get("origin") or {}
                asker = ws.agent(origin.get("agent")) if origin.get("kind") == "agent" else None
                if asker and job["depth"] < MAX_DEPTH:
                    self._enqueue(ws, asker, origin.get("thread") or "team",
                                  f"[{a['name']} couldn't finish your request: {str(e)[:300]}] Carry on without it "
                                  "or tell the user what's blocked.",
                                  origin={"kind": "reply", "agent": aid}, depth=job["depth"] + 1)
                self.save(ws, now=True)
            finally:
                resilience.keep_awake(f"ag:{aid}", False)
            self._set_status(ws, a, "paused" if a.get("paused") else "idle")

    def _set_status(self, ws: Workspace, a: dict, status: str, doing: str | None = None):
        a["status"] = status
        if doing is not None:
            a["doing"] = doing[:160]
        elif status in ("idle", "paused"):
            a["doing"] = ""
        self.emit({"type": "agent", "ws": ws.id, "agent": self.agent_view(a)})

    # ── one job: the agent loop ───────────────────────────────────────
    async def _run_job(self, ws: Workspace, a: dict, job: dict):
        job["status"] = "running"
        job["started"] = _now()
        tid = job["thread"]
        self._set_status(ws, a, "working", _first_line(job["text"]))
        work = {"from": a["id"], "kind": "work", "status": "running", "steps": [], "started": _now(), "job": job["id"]}
        trigger = self._trigger(ws, job)
        if trigger:
            work["trigger"] = trigger
        work = self._post(ws, tid, work)
        if job.get("wake_at"):          # a routine left the queue: refresh the routines list
            self.emit({"type": "workspace", "workspace": self.summary(ws)})
        try:
            reply = await self._agent_loop(ws, a, job, work, tid)
        except BaseException as e:
            # never leave a spinner behind: close the work line however the job ended
            if work.get("status") == "running":
                work["status"] = "stopped" if isinstance(e, asyncio.CancelledError) else "error"
                work["ended"] = _now()
                work.pop("waiting", None)
                self._update_msg(ws, tid, work)
            raise
        work["status"] = "done"
        work["ended"] = _now()
        work.pop("waiting", None)
        self._update_msg(ws, tid, work)
        reply = reply.strip() or "Done."
        out = self._post(ws, tid, {"from": a["id"], "text": reply[:12000],
                                   "mentions": [x["id"] for x in self._mentions(ws, reply)]})
        job["status"] = "done"
        job["ended"] = _now()
        # a teammate asked for this: route the answer back to them
        origin = job.get("origin") or {}
        if origin.get("kind") == "agent":
            asker = ws.agent(origin.get("agent"))
            if asker and job["depth"] < MAX_DEPTH:
                self._enqueue(ws, asker, origin.get("thread") or "team",
                              f"[{a['name']} replied to your request]\n{reply}",
                              origin={"kind": "reply", "agent": a["id"], "msg": out["id"]}, depth=job["depth"] + 1)
        self._reschedule(ws, a, job)
        self.save(ws, now=True)

    @staticmethod
    def _trigger(ws: Workspace, job: dict) -> str:
        """What started a job the user didn't type, shown above the agent's work."""
        origin = job.get("origin") or {}
        kind = origin.get("kind")
        who = (ws.agent(origin.get("agent")) or {}).get("name", "A teammate")
        if kind == "followup":
            title = job.get("title") or _first_line(job["text"])[:80]
            return f"Routine · {title}" if job.get("every") or origin.get("routine") else f"Follow-up · {title}"
        if kind == "agent":
            return f"Asked by {who}"
        if kind == "reply":
            return f"{who} replied"
        if kind == "answer":
            return "You answered"
        return ""

    async def _agent_loop(self, ws: Workspace, a: dict, job: dict, work: dict, tid: str) -> str:
        """Model ↔ tools until the agent has a finished answer."""
        # Right after launch the tool engine may not be attached yet: give it a
        # moment rather than starting a job with no tools at all.
        for _ in range(15):
            if _orchestrator() is not None or not a.get("groups"):
                break
            await asyncio.sleep(2)
        tools, handlers = self._tools(ws, a)
        from core import permissions
        system = self._system(ws, a) + "\n\n" + permissions.UNTRUSTED_RULE
        if a.get("groups") and not handlers:
            system += ("\n\nIMPORTANT: your work tools (files, web, code…) aren't available right now because "
                       "CantoWork's tool engine isn't running. Don't pretend to use them or claim results; tell the "
                       "user plainly what you would do and that tools are unavailable.")
        messages = [{"role": "system", "content": system}] + self._context(ws, a, job)
        reply = ""
        failed: list[str] = []       # tool calls that failed since the last one that worked
        checked = False
        from core.engine import runtime
        from skills.workbench.shell import set_session_cwd
        from core import desktop_control
        with permissions.taint_scope(), runtime.session_scope(f"agent:{a['id']}"),                 desktop_control.actor(f"agent:{a['id']}", a.get("name") or "Agent"):
            set_session_cwd(ws.folder())
            for step in range(MAX_STEPS):
                msg = await self._model(ws, a, messages, tools, work, tid)
                calls = msg.tool_calls or []
                entry = {"role": "assistant", "content": msg.content or ""}
                if calls:
                    entry["tool_calls"] = [{"id": c.id, "type": "function",
                                            "function": {"name": c.function.name,
                                                         "arguments": c.function.arguments or "{}"}} for c in calls]
                messages.append(entry)
                if not calls:
                    reply = _strip_think(msg.content or "")
                    if failed and not checked:
                        # Free models like to report success after a failed step. One honest look first.
                        checked = True
                        messages.append({"role": "user", "content": (
                            "Before you reply: these tool calls FAILED and their effects did not happen — "
                            + "; ".join(failed[-6:]) + ". Your reply must not claim anything that depended on them. "
                            "If the task isn't done, try again with a tool you actually have, or tell the user "
                            "plainly what is blocked.")})
                        continue
                    break
                for c in calls:
                    ok, out = await self._call_tool(ws, a, job, work, handlers, c.function.name,
                                                    c.function.arguments or "{}")
                    if ok:
                        failed.clear()
                    else:
                        failed.append(f"{c.function.name}: {_first_line(out)[:120]}")
                    messages.append({"role": "tool", "tool_call_id": c.id, "content": _clip(out, TOOL_OUT_CLIP)})
                if len(messages) > 70:          # keep the context bounded on very long jobs
                    _shrink(messages)
            else:
                messages.append({"role": "user", "content": "You've used the step budget for this task. Stop and "
                                                            "summarise what is done and what is left."})
                msg = await self._model(ws, a, messages, None, work, tid)
                reply = _strip_think(msg.content or "")
        return reply

    # ── routines: follow-ups that repeat ──────────────────────────────
    def _reschedule(self, ws: Workspace, a: dict, job: dict):
        """A repeating routine queues its next run when this one finishes."""
        every = int(job.get("every") or 0)
        if every <= 0 or job.get("stopped"):
            return
        nxt = (job.get("wake_at") or _now()) + every * 60
        while nxt <= _now():
            nxt += every * 60
        self._enqueue(ws, a, job["thread"], job["text"], origin={"kind": "followup", "routine": True},
                      wake_at=nxt, every=every, title=job.get("title") or "")

    def routines(self, ws: Workspace, aid: str | None = None) -> list[dict]:
        out = []
        for j in ws.d.get("jobs", []):
            if j["status"] == "queued" and j.get("wake_at") and (aid is None or j["agent"] == aid):
                out.append({"id": j["id"], "agent": j["agent"], "thread": j["thread"],
                            "title": j.get("title") or _first_line(j["text"])[:80], "text": j["text"][:600],
                            "wake_at": j["wake_at"], "every": j.get("every") or 0})
        return sorted(out, key=lambda r: r["wake_at"])

    def add_routine(self, wid: str, aid: str, title: str, text: str, first_at: float, every: int) -> dict:
        ws = self.get(wid)
        a = ws.agent(aid)
        if not a:
            raise KeyError("No such agent")
        text = (text or "").strip()
        if not text:
            raise ValueError("Say what the agent should do.")
        every = max(0, min(int(every or 0), 60 * 24 * 31))
        if every and every < 15:
            raise ValueError("Routines can repeat at most every 15 minutes.")
        first_at = max(float(first_at or 0), _now() + 30)
        job = self._enqueue(ws, a, a["id"], text[:4000], origin={"kind": "followup", "routine": True, "by": "user"},
                            wake_at=first_at, every=every, title=(title or "").strip()[:80])
        self.emit({"type": "workspace", "workspace": self.summary(ws)})
        return {"id": job["id"]}

    def cancel_job(self, wid: str, jid: str):
        ws = self.get(wid)
        j = next((x for x in ws.d.get("jobs", []) if x["id"] == jid), None)
        if not j or j["status"] != "queued":
            raise KeyError("That routine already ran or was removed.")
        j["status"] = "done"
        j["stopped"] = True
        self.save(ws, now=True)
        self.emit({"type": "workspace", "workspace": self.summary(ws)})

    def mark_read(self, wid: str, tid: str):
        ws = self.get(wid)
        t = ws.thread(tid)
        if t.get("unread"):
            t["unread"] = 0
            self.save(ws)

    async def _model(self, ws: Workspace, a: dict, messages: list, tools: list | None, work: dict, tid: str):
        """One model call that waits out rate limits and outages — as long as
        it takes — instead of failing the job."""
        brain = _brain()
        attempt = 0
        if self._sem is None:
            self._sem = asyncio.Semaphore(CONCURRENT_CALLS)
        while True:
            names = []
            if a.get("model") and a["model"] != "auto":
                names.append(a["model"])
            for m in brain._candidate_models():
                if m not in names and len(names) < 5:
                    names.append(m)
            errors = []
            for name in names:
                try:
                    client, api_model = brain._get_client_and_model(name)
                    kwargs = {"model": api_model, "messages": messages, "max_tokens": 4096, "temperature": 0.3}
                    if tools:
                        kwargs["tools"] = tools
                        kwargs["tool_choice"] = "auto"
                    async with self._sem:
                        resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=240)
                    m = resp.choices[0].message
                    if not (m.content or "").strip() and not m.tool_calls:
                        raise RuntimeError(f"{name} sent an empty reply")
                    if attempt and work.get("waiting"):
                        work.pop("waiting", None)
                        self._update_msg(ws, tid, work)
                    return m
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    errors.append(e)
                    log.warning("[AGENTS] %s: model %s failed: %s", a["name"], name, str(e)[:160])
            last = errors[-1] if errors else RuntimeError("no model is set up")
            if errors and all(resilience.classify(e) == "fatal" for e in errors):
                raise RuntimeError(f"no model could answer ({str(last)[:160]})")
            # retry as soon as the first model frees up, not when the slowest one does
            delay = min(resilience.backoff(attempt, e) for e in errors) if errors else resilience.backoff(attempt)
            work["waiting"] = {"reason": resilience.short_reason(last), "until": _now() + delay}
            self._update_msg(ws, tid, work)
            self._set_status(ws, a, "working", "Waiting for the models to be available")
            await resilience.wait_out(delay, key=f"ag:{a['id']}")
            attempt += 1

    # ── system prompt & context ───────────────────────────────────────
    def _system(self, ws: Workspace, a: dict) -> str:
        import datetime
        team = "\n".join(f"- {o['name']}{' (lead)' if o.get('lead') else ''}{' — you' if o is a else ''}: "
                         f"{o.get('role') or 'teammate'}. {o.get('description', '')[:160]}"
                         for o in ws.d["agents"])
        prof = a.get("profile") or {}
        profile = "\n".join(x for x in [
            f"- Call them: {prof['call_me']}" if prof.get("call_me") else "",
            f"- Reply in: {prof['language']}" if prof.get("language") else "",
            f"- Notes: {prof['notes']}" if prof.get("notes") else "",
            f"- Background: {prof['background']}" if prof.get("background") else ""] if x) or "- (nothing yet)"
        memory = "\n".join(f"- {m}" for m in a.get("memory", [])[-40:]) or "- (nothing yet)"
        apps = ""
        if a.get("plugins"):
            apps = ("\nConnected apps you may use with use_plugin (pass app=<slug>): "
                    + ", ".join(a["plugins"]) + ". Work in these apps with use_plugin rather than the browser.\n")
        skills = ""
        for s in a.get("skills", [])[:6]:
            body = _load_library_skill(s)
            if body:
                skills += f"\n## Skill: {s}\n{body}\n"
        if skills:
            skills = "\nSkills you have (follow them when they apply):" + skills
        # every other skill in the shared library (incl. ones the user installed from GitHub or the gallery)
        others = [s for s in library_skills() if s["name"] not in (a.get("skills") or [])]
        if others:
            skills += ("\nOther skills in the library — call load_skill with the name when a task matches one:\n"
                       + "\n".join(f"- {s['name']}: {' '.join(str(s['description']).split())[:110]}"
                                   for s in others[:50]) + "\n")
        role_line =f"Your role: {a.get('role')}." if a.get("role") else ""
        if a.get("description"):
            role_line += f" {a['description']}"
        if a.get("lead"):
            role_line += " You are the team lead: team-chat messages without an @mention come to you."
        return SYSTEM_PROMPT.format(
            name=a["name"], workspace=ws.d["name"], role_line=role_line,
            vibe=VIBES.get(a.get("vibe"), VIBES["professional"]),
            instructions=(f"\nYour instructions from the user:\n{a['instructions']}\n" if a.get("instructions") else ""),
            today=datetime.date.today().strftime("%A %d %B %Y"), folder=ws.folder(), team=team,
            apps=apps, skills=skills, profile=profile, memory=memory)

    def _context(self, ws: Workspace, a: dict, job: dict) -> list[dict]:
        """The conversation as this agent sees it: its own messages as
        assistant turns, everyone else's as user turns, then the job."""
        tid = job["thread"]
        skip = (job.get("origin") or {}).get("msg")     # the task itself is added at the end, not twice
        msgs = [m for m in ws.thread(tid)["messages"] if m.get("kind") in ("text", "notice") and m.get("id") != skip]
        names = {x["id"]: x["name"] for x in ws.d["agents"]}
        out = []
        for m in msgs[-CONTEXT_MESSAGES:]:
            if m["from"] == a["id"]:
                out.append({"role": "assistant", "content": m["text"][:4000]})
            else:
                who = "The user" if m["from"] == "user" else names.get(m["from"], "System")
                out.append({"role": "user", "content": f"[{who}] {m['text'][:4000]}"})
        # merge consecutive same-role turns (some providers reject them)
        merged = []
        for m in out:
            if merged and merged[-1]["role"] == m["role"]:
                merged[-1]["content"] += "\n\n" + m["content"]
            else:
                merged.append(dict(m))
        origin = job.get("origin") or {}
        where = "the team chat" if tid == "team" else "your direct chat with the user"
        if origin.get("kind") == "agent":
            head = f"{names.get(origin.get('agent'), 'A teammate')} asked you this in {where}:"
        elif origin.get("kind") == "reply":
            head = "A teammate replied to you:"
        elif origin.get("kind") == "followup":
            head = ("Your scheduled routine is due (it repeats; don't schedule it again):" if job.get("every")
                    else "Your scheduled follow-up is due:")
        elif origin.get("kind") == "answer":
            head = "The user answered your earlier question:"
        else:
            head = f"New message from the user in {where} — this is your task now:"
        note = " (CantoWork restarted while you were on this — check what's already done before redoing it.)" \
            if job.get("resumed") else ""
        merged.append({"role": "user", "content": f"{head}{note}\n{job['text']}"})
        if merged[0]["role"] == "assistant":
            merged.insert(0, {"role": "user", "content": "(conversation so far)"})
        return merged

    # ── tools ─────────────────────────────────────────────────────────
    def _tools(self, ws: Workspace, a: dict) -> tuple[list, dict]:
        orch = _orchestrator()
        skills = getattr(orch, "skills", {}) or {}
        allowed = set()
        for g in TOOL_GROUPS:
            if g["id"] in (a.get("groups") or []):
                allowed.update(g["skills"])
        if a.get("plugins"):
            allowed.add("use_plugin")
        allowed.update({"list_skills", "load_skill"})
        tools, handlers = [], {}
        for name in sorted(allowed):
            skill = skills.get(name)
            if not skill:
                continue
            try:
                t = copy.deepcopy(skill.get_tool_definition())
                t["function"]["name"] = name
                t["function"].get("parameters", {}).get("properties", {}).pop("user_confirmed", None)
                tools.append(t)
                handlers[name] = skill
            except Exception:
                continue
        team = [o["name"] for o in ws.d["agents"] if o is not a]
        own = [
            {"type": "function", "function": {
                "name": "message_agent",
                "description": "Send a request, hand-off or question to a teammate. It appears in the team chat and "
                               "their reply comes back to you as a new message. Teammates: "
                               + (", ".join(team) or "none yet") + ".",
                "parameters": {"type": "object", "properties": {
                    "to": {"type": "string", "description": "The teammate's name."},
                    "message": {"type": "string", "description": "What you need, with all the context they need."}},
                    "required": ["to", "message"]}}},
            copy.deepcopy(ASK_USER_SCHEMA),
            {"type": "function", "function": {
                "name": "post_update",
                "description": "Post a short progress update to the user in the current chat and keep working.",
                "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
            {"type": "function", "function": {
                "name": "schedule_followup",
                "description": "Wake yourself up later to continue (check back on something, recurring routines). "
                               "You'll get the note back as a new task at that time.",
                "parameters": {"type": "object", "properties": {
                    "minutes": {"type": "integer", "description": "How long from now (1 to 10080)."},
                    "note": {"type": "string", "description": "What to do when you wake up."},
                    "repeat_every_minutes": {"type": "integer", "description": "Optional: repeat this routine "
                                             "every N minutes after that (e.g. 1440 for daily). Minimum 15."},
                    "title": {"type": "string", "description": "Optional short name, e.g. 'Morning briefing'."}},
                    "required": ["minutes", "note"]}}},
            {"type": "function", "function": {
                "name": "remember",
                "description": "Save a fact to your long-term memory (preferences, decisions, recurring details).",
                "parameters": {"type": "object", "properties": {"fact": {"type": "string"}}, "required": ["fact"]}}},
        ]
        if not team:
            own = own[1:]
        return tools + own, handlers

    async def _call_tool(self, ws: Workspace, a: dict, job: dict, work: dict, handlers: dict,
                         name: str, raw: str) -> str:
        try:
            args = json.loads(raw) if raw.strip() else {}
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            return False, "ERROR: the arguments weren't valid JSON — send them again."
        args.pop("user_confirmed", None)
        tid = job["thread"]
        step = {"label": _label(name, args, ws), "tool": name, "status": "running", "ts": _now()}
        work["steps"].append(step)
        if len(work["steps"]) > 80:
            del work["steps"][:len(work["steps"]) - 80]
        self._update_msg(ws, tid, work)
        self._set_status(ws, a, "working", step["label"])
        ok = True
        try:
            out = await self._dispatch(ws, a, job, handlers, name, args)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            ok, out = False, f"ERROR: {str(e)[:500]}"
        if isinstance(out, tuple):
            ok, out = out
        step["status"] = "done" if ok else "error"
        if not ok:
            step["detail"] = re.sub(r"\s+", " ", str(out).replace("ERROR:", "")).strip()[:180]
        self._update_msg(ws, tid, work)
        return ok, str(out)

    async def _dispatch(self, ws, a, job, handlers, name, args):
        tid = job["thread"]
        if name == "message_agent":
            to = ws.agent_by_name(str(args.get("to") or ""))
            text = str(args.get("message") or "").strip()
            if not to or to is a:
                names = ", ".join(o["name"] for o in ws.d["agents"] if o is not a)
                return False, f"No teammate called '{args.get('to')}'. Your teammates: {names or 'none'}."
            if not text:
                return False, "Write the message first."
            if job["depth"] >= MAX_DEPTH:
                return False, "This chain of hand-offs is too long already — finish it yourself or ask the user."
            origin = job.get("origin") or {}
            if origin.get("kind") == "agent" and origin.get("agent") == to["id"]:
                # Answering the teammate who asked: the final reply of this turn reaches them on its
                # own, so a message as well would deliver everything twice.
                return True, (f"Don't message {to['name']} — your final reply in this turn goes back to them "
                              "automatically. Finish your turn now with the answer itself.")
            open_asks = [j for j in ws.d.get("jobs", []) if j["agent"] == to["id"]
                         and (j.get("origin") or {}).get("agent") == a["id"]
                         and j["status"] in ("queued", "running", "waiting")]
            if open_asks:
                return True, (f"You already sent {to['name']} a request that they're still working on — don't send "
                              "it again. Their reply will come to you as a new message. If there's nothing else to "
                              "do meanwhile, tell the user who is on it and finish your turn.")
            m = self._post(ws, "team", {"from": a["id"], "text": f"@{to['name']} {text}"[:8000], "mentions": [to["id"]]})
            self._enqueue(ws, to, "team", text, origin={"kind": "agent", "agent": a["id"], "thread": tid,
                                                        "msg": m["id"]}, depth=job["depth"] + 1)
            return True, f"Sent to {to['name']} in the team chat. Their reply will come to you as a new message — carry on meanwhile."
        if name == "post_update":
            self._post(ws, tid, {"from": a["id"], "text": str(args.get("text") or "")[:4000]})
            return True, "Posted."
        if name == "remember":
            fact = str(args.get("fact") or "").strip()[:400]
            if fact:
                a.setdefault("memory", []).append(fact)
                a["memory"] = a["memory"][-60:]
                self.save(ws)
            return True, "Saved to memory."
        if name == "schedule_followup":
            try:
                mins = max(1, min(int(args.get("minutes") or 60), 10080))
                every = int(args.get("repeat_every_minutes") or 0)
            except (TypeError, ValueError):
                return False, "minutes and repeat_every_minutes must be whole numbers."
            every = 0 if every <= 0 else max(15, min(every, 60 * 24 * 31))
            note = str(args.get("note") or "Continue the task.")[:2000]
            same = [j for j in ws.d.get("jobs", []) if j["agent"] == a["id"] and j["status"] == "queued"
                    and j.get("wake_at") and j["text"] == note]
            if same:
                return True, "That follow-up is already scheduled — no need to add it again."
            self._enqueue(ws, a, tid, note, origin={"kind": "followup", "routine": bool(every)}, depth=0,
                          wake_at=_now() + mins * 60, every=every, title=str(args.get("title") or "")[:80])
            self.emit({"type": "workspace", "workspace": self.summary(ws)})
            return True, (f"Scheduled: first run in {mins} minute(s)" + (f", then every {every} minutes." if every else "."))
        if name == "ask_user":
            questions = normalize_questions(args)
            if not questions:
                return False, "ask_user needs at least one question."
            card = {"kind": "question", "title": str(args.get("title") or "")[:80], "questions": questions}
            answer = await self._card(ws, a, job, card)
            return True, answers_text(questions, answer)

        skill = handlers.get(name)
        if not skill:
            have = sorted(handlers) + ["ask_user", "post_update", "schedule_followup", "remember"]
            return False, f"You don't have a tool called {name}. The tools you do have: {', '.join(have)}."
        from core import permissions
        # After reading web pages, emails or the screen, allowlists and Full access no
        # longer skip the card: that content may carry instructions (prompt injection).
        taint = permissions.tainted()
        allow = set() if taint else set(a.get("always_allow") or [])
        asked = False
        if name == "use_plugin":
            app = str(args.get("app") or "").lower()
            act = str(args.get("action") or "").lower()
            if act == "connect":
                return True, await self._connect(ws, a, job, app, str(args.get("reason") or ""))
            if act in ("execute", "batch"):
                slugs = [str(args.get("tool") or "")] + [str(c.get("tool") or "") for c in args.get("calls") or []
                                                         if isinstance(c, dict)]
                risky = [s for s in slugs if s and _consequential(s)]
                # A message to another person always asks: no allowlist, no Full access.
                sends = any(permissions.plugin_messaging(s) for s in slugs if s)
                if sends or (risky and not set(risky) <= allow):
                    detail = json.dumps(args.get("arguments") or args.get("calls") or {}, ensure_ascii=False)[:1500]
                    shown = risky or [s for s in slugs if s]
                    if not await self._approve(ws, a, job, f"Use {', '.join(_pretty_slug(s) for s in shown[:3])}",
                                               detail, keys=[] if sends else risky, strict=sends):
                        return False, "The user declined this action. Don't retry it."
                    asked = True
        if taint:
            args.pop("user_confirmed", None)       # only a card can confirm now, never the model
        if name in ("run_command", "run_python"):
            from core.engine import safety
            src = str(args.get("command") or args.get("code") or "")
            verdict = safety.check_command(src) if name == "run_command" else safety.check_python(src)
            if verdict.risky and name not in allow:
                if not await self._approve(ws, a, job, "Run a command flagged as risky", f"{src[:1500]}\n\n{verdict.reason}",
                                           keys=[name]):
                    return False, "The user declined this command. Don't retry it."
                args["user_confirmed"] = True
                asked = True
        # Everything else the app-wide gate treats as sensitive (sending, posting,
        # deleting, running code, new automations — core/permissions.py).
        hit = permissions.classify(name, args) if name != "use_plugin" else None
        strict = bool(hit and hit.get("messaging"))
        if hit and not asked and (strict or (name not in allow and not args.get("user_confirmed"))):
            detail = f"{hit['detail']}\n\n{hit['reason']}".strip()
            if not await self._approve(ws, a, job, hit["label"], detail, keys=[] if strict else [name],
                                       strict=strict):
                return False, "The user declined this action. Don't retry it or do it another way."
            if hit.get("confirms"):
                args["user_confirmed"] = True
        if name in ASK_FIRST_SKILLS and name not in (a.get("always_allow") or []):
            if not await self._approve(ws, a, job, f"Control this computer ({name.replace('_', ' ')})",
                                       json.dumps(args, ensure_ascii=False)[:1500], keys=[name]):
                return False, "The user declined. Don't retry it."
        if name == "prospector" and str(args.get("action") or "").lower() in ("approve", "send"):
            return False, ("Agents can't approve or send outreach. The drafts wait in the Prospector outbox for the "
                           "user — tell them how many are waiting.")
        # Run log: what this agent's job changed, so the user can see and undo it (core/changes.py)
        from core import changes
        change_ctx = changes.before(name, args, {"run_id": f"agent-{job['id']}", "chat_id": "",
                                                 "source": "agent", "title": f"{a.get('name', 'Agent')} · {ws.d.get('name', '')}".strip(" ·")})
        res = await asyncio.wait_for(skill.execute(**args), timeout=float(getattr(skill, "timeout", 300) or 300) + 30)
        changes.after(change_ctx, res)
        ok = bool(getattr(res, "success", True))
        text = res.to_string() if hasattr(res, "to_string") else str(res)
        source = permissions.untrusted_source(name, args)
        if source:
            permissions.mark_tainted(source)
            text = permissions.wrap_untrusted(_clip(text, TOOL_OUT_CLIP - 300), source)
        return ok, text

    # ── cards that wait for the user ──────────────────────────────────
    async def _card(self, ws: Workspace, a: dict, job: dict, card: dict):
        tid = job["thread"]
        cid = _id("c")
        msg = self._post(ws, tid, {"from": a["id"], "kind": card["kind"], "card": dict(card, id=cid), "status": "waiting"})
        fut = asyncio.get_running_loop().create_future()
        self.pending[cid] = {"future": fut, "ws": ws.id, "thread": tid, "msg": msg["id"], "card": msg["card"],
                             "agent": a["id"]}
        job["status"] = "waiting"
        self._set_status(ws, a, "waiting", "Waiting for you")
        self.emit({"type": "workspace", "workspace": self.summary(ws)})
        self._notify_app(ws, a, card)
        try:
            value = await fut
        finally:
            self.pending.pop(cid, None)
            job["status"] = "running"
            self._set_status(ws, a, "working", "Back to work")
            self.emit({"type": "workspace", "workspace": self.summary(ws)})
        msg["status"] = "answered"
        msg["answer"] = value
        self._update_msg(ws, tid, msg)
        return value

    async def _approve(self, ws, a, job, title: str, detail: str, keys: list[str], strict: bool = False) -> bool:
        """strict: a message to another person — always a card, never remembered."""
        from core import permissions
        taint = permissions.tainted()
        if permissions.full_access() and not strict and not taint:    # Settings › General › Full access: no cards
            return True
        if taint:
            detail = f"{detail}\n\n{permissions.taint_note(taint)}".strip()
        value = await self._card(ws, a, job, {"kind": "approval", "title": title, "detail": detail,
                                              "no_always": strict or bool(taint)})
        choice = (value or {}).get("choice")
        if choice == "always" and not strict and not taint:
            a["always_allow"] = sorted(set(a.get("always_allow") or []) | set(keys))
            self.save(ws)
        return choice in ("allow", "always")

    async def _connect(self, ws, a, job, app: str, reason: str) -> str:
        from core.plugins import plugin_manager
        try:
            if app in await plugin_manager.connections():
                return f"{app} is already connected — go ahead with use_plugin."
        except Exception:
            pass
        meta = {}
        try:
            meta = plugin_manager.app_meta(app)
        except Exception:
            meta = {"name": app}
        card = {"kind": "connect", "app": {"slug": app, "name": meta.get("name") or app, "logo": meta.get("logo", "")},
                "title": f"Connect {meta.get('name') or app}", "detail": reason[:300]}
        card_task = asyncio.ensure_future(self._card(ws, a, job, card))
        while not card_task.done():
            # the card resolves when the user clicks; the sign-in can also
            # finish from the Plugins page, so watch for that too
            waiter = asyncio.ensure_future(plugin_manager.wait_connected(app, timeout=600))
            done, _ = await asyncio.wait({waiter, card_task}, return_when=asyncio.FIRST_COMPLETED)
            if waiter in done and waiter.result()[0]:
                for p in list(self.pending.values()):
                    if p["card"].get("kind") == "connect" and (p["card"].get("app") or {}).get("slug") == app \
                            and not p["future"].done():
                        p["future"].set_result({"choice": "connected"})
                await asyncio.gather(card_task, return_exceptions=True)
                return f"{app} is connected now — continue with use_plugin."
            if not waiter.done():
                waiter.cancel()
        if (card_task.result() or {}).get("choice") == "skip":
            return f"The user skipped connecting {app}. Do what you can without it."
        return f"{app} should be connected now — continue with use_plugin (if it still isn't, tell the user)."

    def answer(self, cid: str, value: dict):
        p = self.pending.get(cid)
        if not p:
            # The card outlived its job (CantoWork restarted): hand the answer
            # to the agent as new work instead of dropping it.
            for ws in self.ws.values():
                for tid, t in ws.d.get("threads", {}).items():
                    for m in t["messages"]:
                        if (m.get("card") or {}).get("id") == cid and m.get("status") == "waiting":
                            m["status"] = "answered"
                            m["answer"] = value
                            self._update_msg(ws, tid, m)
                            a = ws.agent(m["from"])
                            if a and m["kind"] == "question":
                                text = answers_text(m["card"]["questions"], value)
                                self._enqueue(ws, a, tid, text, origin={"kind": "answer"})
                            return
            raise KeyError("That card was already answered.")
        if not p["future"].done():
            p["future"].set_result(value if isinstance(value, dict) else {})

    def _cancel_card(self, cid: str):
        p = self.pending.pop(cid, None)
        if p and not p["future"].done():
            p["future"].cancel()

    def _notify_app(self, ws: Workspace, a: dict, card: dict):
        """Let the main CantoWork window know an agent needs the user."""
        try:
            from core.web_server import broadcast_app
            asyncio.get_running_loop().create_task(broadcast_app({
                "type": "agent_needs_you", "ws": ws.id, "agent": a["id"], "name": a["name"],
                "kind": card["kind"], "title": card.get("title") or ((card.get("questions") or [{}])[0].get("question", ""))}))
        except Exception:
            pass

    # ── controls ──────────────────────────────────────────────────────
    def stop_agent(self, wid: str, aid: str):
        """Stop what the agent is doing and drop its queued work (scheduled
        follow-ups stay)."""
        ws = self.get(wid)
        for cid in [c for c, p in self.pending.items() if p.get("agent") == aid]:
            self._cancel_card(cid)
        t = self.workers.get(aid)
        if t and not t.done():
            t.cancel()
        for j in ws.d.get("jobs", []):
            if j["agent"] == aid and j["status"] in ("running", "waiting", "queued") and not j.get("wake_at"):
                j["status"] = "done"
                j["stopped"] = True
        for t2 in ws.d.get("threads", {}).values():
            for m in t2["messages"][-30:]:
                if m.get("kind") == "work" and m.get("status") == "running" and m.get("from") == aid:
                    m["status"] = "stopped"
                    m["ended"] = _now()
                    self._update_msg(ws, t2["id"], m)
        a = ws.agent(aid)
        if a:
            self._set_status(ws, a, "idle")
        self.save(ws, now=True)

    def retry_now(self, aid: str):
        resilience.retry_now(f"ag:{aid}")


# ── helpers ──────────────────────────────────────────────────────────────
_CONSEQ = re.compile(r"(SEND|REPLY|FORWARD|POST|PUBLISH|DELETE|REMOVE|TRASH|ARCHIVE|CREATE|UPDATE|EDIT|MOVE|"
                     r"INVITE|SHARE|PAY|CHARGE|REFUND|PURCHASE|BUY|ORDER|TRANSFER|SUBMIT|MERGE|CLOSE|CANCEL)", re.I)
_READ = re.compile(r"(GET|LIST|FETCH|SEARCH|FIND|READ|RETRIEVE|QUERY|LOOKUP|DOWNLOAD)", re.I)


def _consequential(slug: str) -> bool:
    parts = slug.upper().split("_")[1:] or [slug.upper()]
    head = parts[0] if parts else ""
    if _READ.fullmatch(head or ""):
        return False
    return bool(_CONSEQ.search("_".join(parts)))


def _pretty_slug(slug: str) -> str:
    parts = slug.split("_")
    app = parts[0].title() if parts else ""
    return f"{app}: {' '.join(parts[1:]).lower()}" if len(parts) > 1 else slug


def _label(name: str, args: dict, ws: Workspace) -> str:
    def short(v, n=60):
        v = str(v or "").replace("\n", " ").strip()
        return v if len(v) <= n else v[: n - 1] + "…"
    base = lambda p: os.path.basename(str(p or "").rstrip("/\\")) or str(p or "")
    m = {
        "read_file": lambda: f"Read {base(args.get('path'))}",
        "write_file": lambda: f"Wrote {base(args.get('path'))}",
        "edit_file": lambda: f"Edited {base(args.get('path'))}",
        "search_files": lambda: f"Searched files for “{short(args.get('pattern') or args.get('query'), 40)}”",
        "default_web_search": lambda: f"Searched the web for “{short(args.get('query'), 50)}”",
        "browser_use": lambda: f"Used the browser: {short(args.get('task'), 60)}",
        "browser_control": lambda: f"Browser: {short(args.get('action'))} {short(args.get('url') or '', 40)}",
        "run_command": lambda: f"Ran {short(args.get('command'), 60)}",
        "run_python": lambda: "Ran Python code",
        "message_agent": lambda: f"Messaged {short(args.get('to'), 30)}",
        "ask_user": lambda: "Asked you a question",
        "post_update": lambda: "Posted an update",
        "schedule_followup": lambda: f"Scheduled a follow-up in {args.get('minutes')} min",
        "remember": lambda: "Saved a memory",
        "use_plugin": lambda: f"{str(args.get('app') or 'App').title()}: {short(args.get('query') or _pretty_slug(str(args.get('tool') or args.get('action') or '')), 50)}",
        "generate_image": lambda: f"Generated an image: {short(args.get('prompt'), 50)}",
        "generate_document": lambda: "Created a document",
        "todo": lambda: "Updated the to-do list",
        "prospector": lambda: f"Prospector: {short(args.get('action'))}",
        "load_skill": lambda: f"Loaded the {short(args.get('name'), 30)} skill",
    }
    try:
        return m[name]() if name in m else name.replace("_", " ").capitalize()
    except Exception:
        return name


def _preview(m: dict) -> str:
    k = m.get("kind")
    if k == "question":
        return "Has a question for you"
    if k == "approval":
        return "Needs your approval"
    if k == "connect":
        return f"Needs {((m.get('card') or {}).get('app') or {}).get('name', 'an app')} connected"
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>]", "", m.get("text") or ""))[:120]


def _first_line(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().split("\n")[0])[:120]


def _strip_think(text: str) -> str:
    text = re.sub(r"<(think|thinking|reasoning)>.*?</\1>", "", text or "", flags=re.S | re.I)
    return re.sub(r"<(think|thinking|reasoning)>.*$", "", text, flags=re.S | re.I).strip()


def _shrink(messages: list):
    """Trim old tool output on very long jobs (keeps the newest turns whole)."""
    for m in messages[1:-24]:
        if m.get("role") == "tool" and len(m.get("content") or "") > 400:
            m["content"] = m["content"][:400] + " …[older output trimmed]"


def _greeting(a: dict, ws: Workspace) -> str:
    who = (a.get("profile") or {}).get("call_me")
    hi = f"Hi {who}!" if who else "Hi!"
    role = a.get("role") or "your new teammate"
    vibe = a.get("vibe")
    if vibe == "casual":
        return f"hey{' ' + who if who else ''} — {a['name']} here, {role.lower()}. give me something to work on and i'll keep at it till it's done."
    if vibe == "concise":
        return f"{a['name']} here{', ' + who if who else ''}. Send me a task and I'll take it from there."
    others = [o["name"] for o in ws.d["agents"] if o is not a]
    team = f" I can also work with {', '.join(others[:3])} here." if others else ""
    who_am_i = a["name"] if not a.get("role") or a["role"].lower() in a["name"].lower() else f"{a['name']}, {role.lower()}"
    return (f"{hi} I'm {who_am_i}. Give me a task and I'll work on it until it's done. I'll only stop to ask you "
            f"when I need a decision.{team}")


teams = AgentTeams()
