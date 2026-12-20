"""
CantoWork — Agent Collaboration
A lead agent assembles a team (1–100 agents, each with its own brain, role and
full skill access), the team debates the approach until it agrees, members
work their tasks in parallel, and the lead monitors, reviews and wraps up.

Everything the team says or does is streamed into the chat over /ws/chat as
`{"type": "collab", "event": ...}` frames, and the user can message the team
(or one agent with @Name) while it works.

Flow per session:
  assemble → debate (rounds until consensus) → execute (parallel) → review → wrap
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import threading
import time
import uuid

import config
from utils.logger import get_logger

log = get_logger(__name__)

MAX_AGENTS = 100
DEBATE_ROUNDS = 4            # proposal rounds before the lead makes the call
DEBATE_SPEAKERS = 8          # max voices per round (one per role on big teams)
WORK_ITERATIONS = 8          # tool rounds per task attempt
MAX_REVISIONS = 1            # lead can send work back once
# Free-tier providers rate-limit hard; cap simultaneous LLM calls across the
# whole team so 100 agents queue politely instead of tripping 429s.
LLM_PARALLEL = int(os.getenv("COLLAB_MAX_PARALLEL", "6"))

_COLORS = ["#6b5cff", "#0ea5e9", "#f5a524", "#34a36f", "#e5484d", "#22b8d6",
           "#d946ef", "#ff6b5e", "#4f8bff", "#10b981", "#f97316", "#8b5cf6"]
_NAMES = ["Ava", "Kai", "Mira", "Leo", "Nova", "Ezra", "Iris", "Theo", "Luna", "Owen",
          "Zara", "Finn", "Maya", "Jude", "Sage", "Remy", "Nia", "Axel", "Cleo", "Rafa",
          "Ines", "Milo", "Tess", "Omar", "Yara", "Hugo", "Lila", "Arlo", "Wren", "Eli"]

# Skills that drive the one shared mouse/keyboard/screen — only one agent at
# a time may use them, otherwise two agents fight over the same desktop.
_EXCLUSIVE_SKILLS = {"computer_use", "app_control", "browser_use", "screen_process",
                     "system_control", "media_control", "clipboard", "use_webcam"}
# Main-brain bookkeeping tools that make no sense for a team member.
_HIDDEN_TOOLS = {"remember_fact", "remember_routine", "set_user_name",
                 "commit_future_action", "start_agent_collaboration"}

_TEAM_TOOLS = [
    {"type": "function", "function": {
        "name": "team_message",
        "description": ("Post a message in the team chat. Use it to share findings another member "
                        "needs, coordinate hand-offs, or push back on something. Set `to` to a "
                        "teammate's name to address them directly (they receive it in their inbox)."),
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string", "description": "The message."},
            "to": {"type": "string", "description": "Optional teammate name. Omit to address everyone."}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "ask_lead",
        "description": ("Ask the lead agent a question when you're blocked or need a decision. "
                        "Returns the lead's answer."),
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string"}}, "required": ["question"]}}},
    {"type": "function", "function": {
        "name": "submit_work",
        "description": ("Hand in your finished task to the lead for review. Call this exactly once "
                        "when your task is done. Put the full deliverable in `result` (findings, "
                        "text, file paths you created, links)."),
        "parameters": {"type": "object", "properties": {
            "summary": {"type": "string", "description": "One or two sentences on what you did."},
            "result": {"type": "string", "description": "The complete deliverable."}},
            "required": ["summary", "result"]}}},
]


def _now() -> float:
    return time.time()


def _extract_json(text: str):
    from utils.jsonx import extract_json
    return extract_json(text)


def _clip(s, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


async def _broadcast(data: dict):
    try:
        from core.web_server import broadcast_chat
        await broadcast_chat(data)
    except Exception as e:
        log.debug(f"[COLLAB] broadcast failed: {e}")


def _store_dir() -> str:
    from core import chat_store
    path = os.path.join(chat_store._chats_dir(), "collab")
    os.makedirs(path, exist_ok=True)
    return path


# ─────────────────────────────────────────────────────────────────────────────
# LLM access — each agent has its own model ("brain"); every call self-heals
# across the live fallback chain and benches rate-limited models briefly.
# ─────────────────────────────────────────────────────────────────────────────
class NoModelsAvailable(RuntimeError):
    """Every model is dead, out of quota or rate-limited — the team can't think."""


_llm_sem: asyncio.Semaphore | None = None
_cooldowns: dict[str, float] = {}


def _live_models() -> list[str]:
    retired = getattr(config, "RETIRED_MODELS", set())
    out: list[str] = []
    for m in list(getattr(config, "MODEL_FALLBACK_CHAIN", [])) + list(config.AVAILABLE_MODELS):
        if m and m not in retired and m not in out:
            out.append(m)
    return out


def _own_provider(model: str) -> bool:
    """A model from a provider the user added (e.g. a paid gateway). A team
    started on one stays on that provider instead of drifting to free models."""
    try:
        from core.brain import CantoBrain
        return CantoBrain._is_own_provider_model(model)
    except Exception:
        return False


async def _llm(orch, model: str, messages: list, tools: list | None = None,
               temperature: float = 0.6, max_tokens: int = 2048):
    """One chat completion. Returns (message, model_used).

    Walks the agent's own model first, then the live pool. Dead models (404 /
    no longer free) are benched for an hour, rate-limited ones briefly; when
    every model is rate-limited the call waits and retries instead of failing,
    so a big team slows down rather than losing members.
    """
    global _llm_sem
    if _llm_sem is None:
        _llm_sem = asyncio.Semaphore(LLM_PARALLEL)
    brain = orch.brain
    pool_models = _live_models()
    if _own_provider(model):
        # the user picked (and pays for) this model: retry it rather than
        # drifting to free models — or to a pricier model on the same gateway
        pool_models = []
    candidates = [model] + [m for m in pool_models if m != model]
    roomy: set[str] = set()     # models that ran out of tokens thinking get more room
    last_err: Exception | None = None
    for attempt in range(6):
        now = _now()
        pool = [m for m in candidates if _cooldowns.get(m, 0) < now]
        if not pool:
            soonest = min(_cooldowns.get(m, now) for m in candidates)
            await asyncio.sleep(min(max(soonest - now, 3), 45))
            continue
        async with _llm_sem:
            for m in pool:
                try:
                    client, api_model = brain._get_client_and_model(m)
                    if client is None:
                        raise RuntimeError("no client (missing API key)")
                    kwargs = dict(model=api_model, messages=messages,
                                  max_tokens=max(max_tokens, 32768) if m in roomy else max_tokens,
                                  temperature=temperature)
                    if tools:
                        kwargs["tools"] = tools
                        if m not in config.BLUESMINDS_MODELS:
                            kwargs["tool_choice"] = "auto"
                    resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=150)
                    if not getattr(resp, "choices", None):
                        raise RuntimeError("empty choices")
                    msg = resp.choices[0].message
                    if not (msg.content or "").strip() and not msg.tool_calls:
                        if resp.choices[0].finish_reason == "length" and m not in roomy:
                            # a reasoning model spent the whole budget thinking: same
                            # model, more room — not a reason to bench it
                            roomy.add(m)
                            kwargs["max_tokens"] = max(max_tokens, 32768)
                            resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=240)
                            msg = resp.choices[0].message if getattr(resp, "choices", None) else msg
                    if not (msg.content or "").strip() and not msg.tool_calls:
                        raise RuntimeError("empty response")
                    if not msg.tool_calls and _GUARD_REPLY.match(msg.content or ""):
                        # openrouter/free occasionally routes to a safety
                        # classifier that answers "User Safety: safe"
                        raise RuntimeError("safety-classifier reply instead of an answer")
                    return msg, m
                except Exception as e:
                    last_err = e
                    err = str(e)
                    low = err.lower()
                    log.warning(f"[COLLAB] {m} failed ({err[:140]})")
                    if "404" in err or "does not exist" in low or "unavailable for free" in low \
                            or "no endpoints" in low or "missing api key" in low:
                        _cooldowns[m] = _now() + 3600      # gone — don't keep asking
                    elif "402" in err or "credits" in low or "billing" in low:
                        _cooldowns[m] = _now() + 900
                    elif "per-day" in low or "per day" in low or "exceeded your current quota" in low:
                        _cooldowns[m] = _now() + 3600      # daily free quota used up
                    elif "429" in err or "rate" in low or "quota" in low:
                        _cooldowns[m] = _now() + 45
                    elif re.search(r"\b5\d\d\b", err) or isinstance(e, asyncio.TimeoutError):
                        _cooldowns[m] = _now() + 20
                    elif "empty" in low or "safety-classifier" in low:
                        _cooldowns[m] = _now() + 25
                    # other 400s are request-specific: just move on
        # wait for the soonest rate-limited model to come back (not the dead ones)
        now = _now()
        recovering = [_cooldowns[m] - now for m in candidates if 0 < _cooldowns.get(m, 0) - now <= 60]
        await asyncio.sleep(min(recovering) + 0.5 if recovering else 3 + attempt * 4)
    raise NoModelsAvailable(
        "Every AI model is out of free quota or rate-limited right now"
        + (f" (last error: {_clip(last_err, 140)})" if last_err else "")
        + ". Add credits or another provider key in Settings → Providers, or try again later.")


_GUARD_REPLY = re.compile(r"^\s*(?:(?:user|response|prompt)?\s*safety\s*:\s*\w+|safe|unsafe(?:\s*\n\s*S\d+)?)\s*\.?\s*$",
                          re.I)


_MARKUP_TAGS = r"(?:thought|think|thinking|reasoning|tool_call|tool_calls|function_call)"


def _strip_thoughts(text: str) -> str:
    """Drop thinking blocks and tool-call markup some models write as plain
    text (DeepSeek ended a chat post with a bare '<tool_call>')."""
    text = re.sub(rf"<({_MARKUP_TAGS})\b[^>]*>[\s\S]*?</\1>", "", text or "", flags=re.I)
    text = re.split(rf"<{_MARKUP_TAGS}\b[^>]*>", text, maxsplit=1, flags=re.I)[0]   # unclosed opener
    text = re.sub(rf"</{_MARKUP_TAGS}>", "", text, flags=re.I)
    return text.strip()


# ─────────────────────────────────────────────────────────────────────────────
# Data
# ─────────────────────────────────────────────────────────────────────────────
class CollabAgent:
    def __init__(self, aid: str, name: str, role: str, focus: str, color: str,
                 model: str, lead: bool = False):
        self.id = aid
        self.name = name
        self.role = role
        self.focus = focus
        self.color = color
        self.model = model
        self.lead = lead
        self.status = "idle"     # idle · thinking · working · waiting · reviewing · done · error
        self.task = ""
        self.task_title = ""
        self.summary = ""
        self.result = ""
        self.revisions = 0
        self.stage = 1           # tasks in stage N start once stage N-1 is finished
        self.inbox: list[str] = []

    def public(self) -> dict:
        return {"id": self.id, "name": self.name, "role": self.role, "focus": self.focus,
                "color": self.color, "model": self.model, "lead": self.lead,
                "status": self.status, "task": self.task_title or _clip(self.task, 90),
                "summary": self.summary}


class CollabSession:
    def __init__(self, orch, chat_id: str | None, goal: str, size: int | None,
                 context: str = ""):
        self.orch = orch
        self.id = uuid.uuid4().hex[:12]
        self.chat_id = chat_id
        self.goal = goal.strip()
        self.requested_size = max(1, min(MAX_AGENTS, int(size))) if size else None
        self.context = context
        self.status = "running"   # running · done · stopped · error
        self.phase = "assemble"
        self.decision = ""
        self.final = ""
        self.created = _now()
        self.agents: dict[str, CollabAgent] = {}
        self.messages: list[dict] = []
        self.lead: CollabAgent | None = None
        self.task: asyncio.Task | None = None
        self._dirty = False
        self._save_lock = threading.Lock()
        self._exclusive = asyncio.Lock()

    # ── state / events ──────────────────────────────────────────────────────
    def public(self, with_messages: bool = True) -> dict:
        d = {"id": self.id, "chat_id": self.chat_id, "goal": self.goal, "status": self.status,
             "phase": self.phase, "decision": self.decision, "final": self.final,
             "created": self.created,
             "agents": [a.public() for a in self.agents.values()]}
        if with_messages:
            d["messages"] = self.messages
        return d

    async def _emit(self, event: str, **data):
        await _broadcast({"type": "collab", "event": event, "session_id": self.id,
                          "chat_id": self.chat_id, **data})

    async def post(self, agent: CollabAgent | None, text: str, kind: str = "chat", **extra) -> dict:
        """Add one line to the team transcript and stream it to the app.
        kinds: chat · stance · decision · task · tool · result · review · system · user"""
        msg = {"id": uuid.uuid4().hex[:10], "ts": _now(), "kind": kind,
               "text": str(text or "").strip(),
               "agent_id": agent.id if agent else None,
               "name": agent.name if agent else ("You" if kind == "user" else "Team"),
               "role": agent.role if agent else "", "color": agent.color if agent else "",
               "lead": bool(agent and agent.lead), **extra}
        self.messages.append(msg)
        self._dirty = True
        await self._emit("msg", msg=msg)
        return msg

    async def set_agent(self, agent: CollabAgent, status: str | None = None, **fields):
        if status:
            agent.status = status
        for k, v in fields.items():
            setattr(agent, k, v)
        self._dirty = True
        await self._emit("agent", agent=agent.public())

    async def set_phase(self, phase: str):
        self.phase = phase
        self._dirty = True
        await self._emit("phase", phase=phase)

    def save(self):
        with self._save_lock:
            try:
                path = os.path.join(_store_dir(), f"{self.id}.json")
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self.public(), f, ensure_ascii=False)
                os.replace(tmp, path)
                self._dirty = False
            except Exception as e:
                log.warning(f"[COLLAB] save failed: {e}")

    async def _autosave(self):
        while self.status == "running":
            await asyncio.sleep(2)
            if self._dirty:
                await asyncio.to_thread(self.save)

    def transcript(self, limit: int = 30, chars: int = 600) -> str:
        lines = []
        for m in self.messages[-limit:]:
            if m["kind"] == "tool":
                continue
            who = m["name"] + (f" ({m['role']})" if m.get("role") else "")
            tag = f" [{m['stance']}]" if m.get("stance") else ""
            lines.append(f"{who}{tag}: {_clip(m['text'], chars)}")
        return "\n".join(lines) or "(no messages yet)"

    def roster(self) -> str:
        return "\n".join(f"- {a.name}: {a.role}" + (" (lead)" if a.lead else f" — {_clip(a.focus, 80)}")
                         for a in self.agents.values())

    def find_agent(self, name: str) -> CollabAgent | None:
        n = (name or "").strip().lstrip("@").lower()
        if not n:
            return None
        for a in self.agents.values():
            if a.name.lower() == n:
                return a
        for a in self.agents.values():
            if a.name.lower().startswith(n) or n in a.role.lower():
                return a
        return None

    # ── lifecycle ───────────────────────────────────────────────────────────
    def start(self):
        self.task = asyncio.create_task(self._run())

    async def stop(self):
        if self.status != "running":
            return
        self.status = "stopped"
        if self.task and not self.task.done():
            self.task.cancel()
        for a in self.agents.values():
            if a.status not in ("done", "error"):
                a.status = "idle"
        await self.post(None, "You stopped the team. Work done so far is kept above.", "system")
        await self._emit("end", status="stopped", session=self.public(with_messages=False))
        await asyncio.to_thread(self.save)

    async def _run(self):
        saver = asyncio.create_task(self._autosave())
        try:
            await self._emit("start", session=self.public())
            await self._assemble()
            await self._debate()
            await self._execute()
            await self._wrap()
            self.status = "done"
            await self._emit("end", status="done", session=self.public(with_messages=False))
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.error(f"[COLLAB] session {self.id} failed: {e}")
            self.status = "error"
            if isinstance(e, NoModelsAvailable):
                for a in self.agents.values():
                    if a.status not in ("done", "error"):
                        a.status = "idle"
                await self.post(None, str(e), "system")
                await self._emit("end", status="error", session=self.public(with_messages=False))
                await self._deliver(f"I had to stop the agent team: {e}")
                return
            await self.post(None, f"The team hit a problem it couldn't recover from: {_clip(e, 300)}", "system")
            await self._emit("end", status="error", session=self.public(with_messages=False))
            await self._deliver(f"The agent team couldn't finish: {_clip(e, 300)}")
        finally:
            saver.cancel()
            await asyncio.to_thread(self.save)
            manager.forget(self)

    # ── 1. assemble ────────────────────────────────────────────────────────
    async def _assemble(self):
        await self.set_phase("assemble")
        lead_model = getattr(self.orch.brain, "model", None) or _live_models()[0]
        self.lead = CollabAgent("lead", "Canto", "Lead agent", "Plans, assigns, monitors and decides",
                                "#6b5cff", lead_model, lead=True)
        self.agents["lead"] = self.lead
        await self.set_agent(self.lead, "thinking")
        await self.post(self.lead, f"I'm putting a team together for: **{_clip(self.goal, 300)}**", "system")

        size_rule = (f"The user asked for EXACTLY {self.requested_size} team members (not counting you)."
                     if self.requested_size else
                     "Pick the SMALLEST team that does the job well — every extra agent costs time. "
                     "Guide: 2–3 for small tasks, 3–6 for typical projects, "
                     "10–30 for large multi-part work, more only when the work truly splits into that "
                     f"many independent parallel pieces (hard max {MAX_AGENTS}).")
        prompt = (
            "You are the lead of a team of AI agents. Each member is a full agent with its own model "
            "and access to every CantoWork skill (web search & research, browser, files, documents, "
            "images, video, code, email/workspace, the user's computer).\n\n"
            f"GOAL:\n{self.goal}\n\n"
            + (f"RECENT CHAT CONTEXT:\n{_clip(self.context, 2500)}\n\n" if self.context else "")
            + f"{size_rule}\n\n"
            "Design the team as ROLES. Members sharing a role each get their own concrete task. "
            "Tasks must be specific, independent where possible, and together cover the goal.\n"
            "Give every task a `stage`: 1 = can start immediately; 2 = needs stage-1 results "
            "(e.g. writing that builds on research); 3 = needs stage-2 results, and so on. Put as "
            "much as possible in stage 1 so the team works in parallel. Later stages automatically "
            "receive the earlier stages' finished work.\n"
            "Reply with ONLY this JSON:\n"
            '{"plan": "2-4 sentence approach", "roles": [{"role": "short role title", '
            '"focus": "what this role is responsible for", "tasks": [{"title": "short", '
            '"details": "exact instructions for one member", "stage": 1}]}]}'
        )
        team: list[tuple[str, str, dict]] = []
        plan = ""
        try:
            msg, used = await _llm(self.orch, lead_model, [{"role": "user", "content": prompt}],
                                   temperature=0.4, max_tokens=7000)
            self.lead.model = used
            data = _extract_json(msg.content or "")
            plan = str(data.get("plan") or "").strip()
            for r in data.get("roles") or []:
                role = _clip(str(r.get("role") or "Specialist").strip(), 40)
                focus = str(r.get("focus") or "").strip()
                for t in r.get("tasks") or []:
                    if isinstance(t, str):
                        t = {"title": _clip(t, 60), "details": t}
                    team.append((role, focus, t))
        except NoModelsAvailable:
            raise
        except Exception as e:
            log.warning(f"[COLLAB] team plan failed, using default team: {e}")
        if not team:
            plan = plan or "Research the problem, build the deliverable, then check it."
            team = [("Researcher", "Gathers facts and sources",
                     {"title": "Research", "details": f"Research everything needed for: {self.goal}"}),
                    ("Builder", "Produces the deliverable",
                     {"title": "Build", "details": f"Produce the main deliverable for: {self.goal}", "stage": 2}),
                    ("Reviewer", "Checks quality and gaps",
                     {"title": "Review", "details": f"Critically check the deliverable for: {self.goal}", "stage": 3})]

        if self.requested_size:
            n = self.requested_size
            if len(team) > n:
                team = team[:n]
            while len(team) < n:
                role, focus, t = team[len(team) % max(1, len(team))]
                team.append((role, focus, {"title": f"{t.get('title', 'Task')} (part {len(team) + 1})",
                                           "stage": t.get("stage", 1),
                                           "details": f"{t.get('details', '')}\nCover a different angle "
                                                      f"or subset than your teammates in the same role."}))
        team = team[:MAX_AGENTS]

        # free models are spread across the team to dodge rate limits; a model
        # the user picked from their own provider is used by every member
        models = [lead_model] if _own_provider(lead_model) else (_live_models() or [lead_model])
        names = list(_NAMES)
        random.shuffle(names)
        role_colors: dict[str, str] = {}
        for i, (role, focus, t) in enumerate(team):
            base = names[i % len(names)]
            name = base if i < len(names) else f"{base} {i // len(names) + 1}"
            color = role_colors.setdefault(role, _COLORS[(len(role_colors) + 1) % len(_COLORS)])
            a = CollabAgent(f"a{i + 1}", name, role, focus, color, models[(i + 1) % len(models)])
            a.task_title = _clip(str(t.get("title") or role), 70)
            a.task = str(t.get("details") or t.get("title") or "")
            try:
                a.stage = max(1, min(5, int(t.get("stage") or 1)))
            except (TypeError, ValueError):
                a.stage = 1
            self.agents[a.id] = a

        await self._emit("team", agents=[a.public() for a in self.agents.values()])
        n_members = len(self.agents) - 1
        roles = {}
        for a in self.agents.values():
            if not a.lead:
                roles[a.role] = roles.get(a.role, 0) + 1
        role_line = ", ".join(f"{c}× {r}" if c > 1 else r for r, c in roles.items())
        await self.post(self.lead, f"Team of {n_members} ready — {role_line}.\n\n**Plan:** {plan}", "task")
        self.decision = plan
        # renumber stages to 1..k so a plan that skips stage 1 still starts
        used = sorted({a.stage for a in self.agents.values() if not a.lead})
        for a in self.agents.values():
            if not a.lead:
                a.stage = used.index(a.stage) + 1
        if n_members <= 12:
            multi = len(used) > 1
            for a in self.agents.values():
                if not a.lead:
                    when = f" (stage {a.stage})" if multi else ""
                    await self.post(self.lead, f"@{a.name} — {a.task_title}{when}: {_clip(a.task, 400)}",
                                    "task", to=a.id)
        await self.set_agent(self.lead, "waiting")

    # ── 2. debate until the team agrees ────────────────────────────────────
    def _speakers(self, objectors: set[str]) -> list[CollabAgent]:
        members = [a for a in self.agents.values() if not a.lead]
        if len(members) <= DEBATE_SPEAKERS:
            return members
        # one representative per role, objectors first so dissent is heard
        picked, seen = [], set()
        for a in sorted(members, key=lambda x: x.id not in objectors):
            if a.role not in seen:
                picked.append(a)
                seen.add(a.role)
        return picked[:DEBATE_SPEAKERS]

    async def _debate(self):
        members = [a for a in self.agents.values() if not a.lead]
        if len(members) < 2:
            return  # a solo agent has no one to argue with
        await self.set_phase("debate")
        objectors: set[str] = set()
        speakers = self._speakers(objectors)
        if len(speakers) < len(members):
            await self.post(None, f"{len(members)} agents on this team — one representative per role "
                                  f"speaks in each debate round.", "system")
        for rnd in range(1, DEBATE_ROUNDS + 1):
            speakers = self._speakers(objectors)
            for a in speakers:
                await self.set_agent(a, "thinking")
            replies = await asyncio.gather(*(self._stance(a, rnd) for a in speakers),
                                           return_exceptions=True)
            if replies and all(isinstance(r, NoModelsAvailable) for r in replies):
                raise replies[0]
            objections = []
            objectors = set()
            for a, r in zip(speakers, replies):
                await self.set_agent(a, "waiting")
                if isinstance(r, Exception) or not r:
                    continue
                stance, text = r
                if stance == "object":
                    objectors.add(a.id)
                    objections.append(f"{a.name} ({a.role}): {text}")
            if not objections:
                await self.post(self.lead, f"Everyone agrees{' after ' + str(rnd) + ' rounds' if rnd > 1 else ''}. "
                                           f"Locking it in:\n\n**Decision:** {self.decision}", "decision")
                return
            final = rnd == DEBATE_ROUNDS
            await self.set_agent(self.lead, "thinking")
            revised = await self._lead_revise(objections, final)
            await self.set_agent(self.lead, "waiting")
            if revised:
                self.decision = revised
            if final:
                await self.post(self.lead, "We've argued this out — I'm making the call so we can move.\n\n"
                                           f"**Decision:** {self.decision}", "decision")
                return
            await self.post(self.lead, f"Revised proposal (round {rnd + 1}):\n\n{self.decision}", "chat")

    async def _stance(self, a: CollabAgent, rnd: int):
        prompt = (
            f"You are {a.name}, the {a.role} on an AI agent team. Your focus: {a.focus}.\n"
            f"Team goal: {self.goal}\n"
            f"Your assigned task: {a.task}\n\n"
            f"Team:\n{self.roster()}\n\n"
            f"Current proposal from the lead:\n{self.decision}\n\n"
            f"Team chat so far:\n{self.transcript(24)}\n\n"
            "Debate the approach and the features/scope from your role's point of view. Be candid "
            "and specific — argue for what you believe produces the best result for the user. If "
            "the proposal is good enough, agree; if something important is wrong or missing, object "
            "and say exactly what to change. Don't object over trivia. Keep it to 1–3 sentences, "
            "conversational, and respond to teammates by name when relevant.\n"
            'Reply with ONLY JSON: {"stance": "agree" | "object", "message": "..."}'
        )
        msg, used = await _llm(self.orch, a.model, [{"role": "user", "content": prompt}],
                               temperature=0.8, max_tokens=1200)
        a.model = used
        try:
            data = _extract_json(msg.content or "")
            stance = "object" if str(data.get("stance", "")).lower().startswith("obj") else "agree"
            text = str(data.get("message") or "").strip()
        except Exception:
            # truncated / malformed JSON — salvage the fields instead of
            # leaking raw JSON into the team chat
            raw = _strip_thoughts(msg.content or "")
            m_st = re.search(r'"stance"\s*:\s*"(\w+)', raw)
            m_tx = re.search(r'"message"\s*:\s*"((?:[^"\\]|\\.)*)', raw, re.S)
            text = m_tx.group(1).replace('\\"', '"').replace("\\n", "\n").strip() if m_tx else raw
            if m_st:
                stance = "object" if m_st.group(1).lower().startswith("obj") else "agree"
            else:
                stance = "object" if re.search(r"\b(disagree|object|concern|instead)\b", text, re.I) else "agree"
        # models sometimes echo the transcript format: "Name (Role) [agree]: ..."
        text = re.sub(r"^\s*" + re.escape(a.name) + r"\b[^:\n]{0,60}:\s*", "", text)
        if len(text) < 12:   # a cut-off fragment ("Canto") says nothing
            return None
            return None
        await self.post(a, text, "stance", stance=stance, round=rnd)
        return stance, text

    async def _lead_revise(self, objections: list[str], final: bool) -> str:
        prompt = (
            f"You lead an AI agent team. Goal: {self.goal}\n\nCurrent proposal:\n{self.decision}\n\n"
            "Objections from the team:\n- " + "\n- ".join(objections) + "\n\n"
            f"Recent chat:\n{self.transcript(20)}\n\n"
            + ("This is the FINAL round: make the decision now. " if final else "")
            + "Weigh each objection on its merits — adopt good ones, reject weak ones with a reason. "
            "Reply with ONLY JSON: "
            '{"response": "1-3 sentences addressing the objectors by name", '
            '"proposal": "the full updated plan/decision in 2-5 sentences"}'
        )
        try:
            msg, used = await _llm(self.orch, self.lead.model, [{"role": "user", "content": prompt}],
                                   temperature=0.4, max_tokens=900)
            self.lead.model = used
            data = _extract_json(msg.content or "")
            resp = str(data.get("response") or "").strip()
            if resp:
                await self.post(self.lead, resp, "chat")
            return str(data.get("proposal") or "").strip()
        except Exception as e:
            log.warning(f"[COLLAB] lead revise failed: {e}")
            return ""

    # ── 3. execute ─────────────────────────────────────────────────────────
    def _tools(self) -> list:
        defs = [t for t in getattr(self.orch.brain, "tool_definitions", [])
                if t.get("function", {}).get("name") not in _HIDDEN_TOOLS]
        return defs + _TEAM_TOOLS

    async def _execute(self):
        members = [a for a in self.agents.values() if not a.lead]
        await self.set_phase("execute")
        await self.post(self.lead, "Go — I'll be monitoring and reviewing as work comes in.", "system")
        await self.set_agent(self.lead, "reviewing")
        tools = self._tools()
        done = [0]
        outage: list[NoModelsAvailable] = []

        async def run_member(a: CollabAgent):
            try:
                await self._work(a, tools)
                if len(members) <= 12:
                    await self._review(a, tools)
                else:
                    await self.set_agent(a, "done")
            except asyncio.CancelledError:
                raise
            except NoModelsAvailable as e:
                outage.append(e)
                await self.set_agent(a, "error", summary="No AI model available")
            except Exception as e:
                log.warning(f"[COLLAB] {a.name} failed: {e}")
                await self.set_agent(a, "error", summary=_clip(e, 160))
                await self.post(a, f"I couldn't finish: {_clip(e, 200)}", "system")
            done[0] += 1
            if len(members) > 3 and done[0] < len(members) and done[0] % max(1, len(members) // 4) == 0:
                await self.post(self.lead, f"Progress: {done[0]} of {len(members)} tasks in.", "system")

        stages = sorted({a.stage for a in members})
        for st in stages:
            group = [a for a in members if a.stage == st]
            if len(stages) > 1:
                names = ", ".join(a.name for a in group[:6]) + (f" +{len(group) - 6}" if len(group) > 6 else "")
                await self.post(None, f"Stage {st} of {len(stages)} — {names} "
                                      f"{'start' if st == 1 else 'pick up the finished work'}.", "system")
            for a in members:
                if a.stage > st and a.status == "idle":
                    await self.set_agent(a, "waiting")
            await asyncio.gather(*(run_member(a) for a in group))
            if self.status != "running":
                return
            if outage and not any(a.result for a in group):
                raise outage[0]
        if len(members) > 12:
            await self._group_review(members)

    def _work_system(self, a: CollabAgent) -> str:
        return (
            f"You are {a.name}, the {a.role} on a CantoWork AI agent team led by {self.lead.name}.\n"
            f"Your focus: {a.focus}\n\nTEAM GOAL: {self.goal}\n\n"
            f"AGREED DECISION:\n{self.decision}\n\nTEAM:\n{self.roster()}\n\n"
            "You have every CantoWork skill as a tool, plus team_message, ask_lead and submit_work. "
            "Actually DO the work with your own tools — don't just describe it, and don't ask the lead "
            "to do it for you. For finding potential clients, leads or customers ALWAYS use the "
            "prospector tool (leads found any other way go in with action='import'); you may draft "
            "outreach but never approve or send it. Stay inside your own task; "
            "share anything a teammate needs with team_message. Messages from the user or teammates "
            "may arrive mid-task — the user's instructions override the plan. When finished, call "
            "submit_work with the complete deliverable. Be efficient."
        )

    def _drain_inbox(self, a: CollabAgent, history: list):
        if a.inbox:
            notes = "\n".join(a.inbox)
            a.inbox.clear()
            history.append({"role": "user", "content": f"[New messages for you]\n{notes}"})

    async def _work(self, a: CollabAgent, tools: list, feedback: str = ""):
        await self.set_agent(a, "working")
        history = getattr(a, "_history", None)
        if not history:
            earlier = [b for b in self.agents.values() if not b.lead and b.stage < a.stage and b.result]
            handoff = ""
            if earlier:
                budget = max(500, 12000 // len(earlier))
                handoff = ("\n\nFINISHED WORK FROM EARLIER STAGES (build on this — don't redo it):\n"
                           + "\n\n".join(f"### {b.name} — {b.role} — {b.task_title}\n{_clip(b.result, budget)}"
                                         for b in earlier))
            from core.permissions import UNTRUSTED_RULE
            history = [{"role": "system", "content": self._work_system(a) + "\n\n" + UNTRUSTED_RULE},
                       {"role": "user", "content": f"Your task — {a.task_title}:\n{a.task}{handoff}"}]
            a._history = history
        if feedback:
            history.append({"role": "user", "content": f"The lead sent your work back:\n{feedback}\n"
                                                       "Fix it, then call submit_work again."})
        seen: set[str] = set()
        for _ in range(WORK_ITERATIONS):
            if self.status != "running":
                return
            self._drain_inbox(a, history)
            msg, used = await _llm(self.orch, a.model, history, tools=tools, temperature=0.5, max_tokens=12000)
            a.model = used
            calls = msg.tool_calls or []
            text = _strip_thoughts(msg.content or "")
            if not calls:
                # a plain answer counts as the deliverable
                a.result, a.summary = text, _clip(text.split("\n")[0], 160)
                history.append({"role": "assistant", "content": text})
                await self.post(a, f"Done — {a.summary}", "result", detail=_clip(text, 4000))
                await self.set_agent(a, "waiting")
                return
            history.append({"role": "assistant", "content": msg.content or None, "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                for c in calls]})
            if text and len(text) > 12:
                await self.post(a, _clip(text, 600), "chat")
            submitted = False
            for c in calls:
                name = c.function.name
                try:
                    args = json.loads(c.function.arguments or "{}")
                    if not isinstance(args, dict):
                        args = {}
                except Exception:
                    args = {}
                out = await self._call_tool(a, name, args, seen)
                history.append({"role": "tool", "tool_call_id": c.id, "content": _clip(out, 6000)})
                if name == "submit_work":
                    submitted = True
            if submitted:
                await self.set_agent(a, "waiting")
                return
        # ran out of rounds — salvage what we have
        history.append({"role": "user", "content": "Time's up. Reply now with your complete deliverable as plain text."})
        msg, _ = await _llm(self.orch, a.model, history, temperature=0.4, max_tokens=12000)
        text = _strip_thoughts(msg.content or "") or "(no output)"
        a.result, a.summary = text, _clip(text.split("\n")[0], 160)
        await self.post(a, f"Wrapping up — {a.summary}", "result", detail=_clip(text, 4000))
        await self.set_agent(a, "waiting")

    async def _call_tool(self, a: CollabAgent, name: str, args: dict, seen: set) -> str:
        if name == "team_message":
            text = str(args.get("text") or "").strip()
            target = self.find_agent(str(args.get("to") or "")) if args.get("to") else None
            if not text:
                return "Empty message not sent."
            await self.post(a, text, "chat", to=target.id if target else None)
            for b in ([target] if target else [x for x in self.agents.values() if x is not a and not x.lead]):
                if b and b is not a:
                    b.inbox.append(f"{a.name} ({a.role}): {text}")
            return "Message posted to the team."
        if name == "ask_lead":
            q = str(args.get("question") or "").strip()
            await self.post(a, q, "chat", to="lead")
            return await self._lead_answer(f"{a.name} ({a.role}) asks: {q}", reply_to=a)
        if name == "submit_work":
            a.summary = _clip(str(args.get("summary") or "").strip(), 300)
            a.result = str(args.get("result") or "").strip()
            await self.post(a, a.summary or "Submitted my work.", "result", detail=_clip(a.result, 4000))
            return "Submitted to the lead for review."

        if name == "prospector":
            args = {k: v for k, v in args.items() if k != "user_confirmed"}
            if str(args.get("action") or "").lower() in ("approve", "send"):
                return ("Team agents can't approve or send outreach. Leave the drafts in the Prospector outbox "
                        "and say in submit_work how many wait for the user's approval.")

        try:
            sig = f"{name}:{json.dumps(args, sort_keys=True, default=str)}"
        except Exception:
            sig = f"{name}:{args}"
        if sig in seen:
            return f"DUPLICATE CALL BLOCKED: you already ran {name} with these arguments — use that result."
        seen.add(sig)

        label = _tool_label(name, args)
        await self.post(a, label, "tool", tool=name)
        from core import desktop_control, permissions
        # Each agent keeps its own record of untrusted reads (prompt injection):
        # once it has read a page or an email, sensitive actions always ask.
        taint = getattr(a, "_taint", None)
        if taint is None:
            taint = a._taint = {}
        try:
            with desktop_control.actor(f"collab:{a.id}", a.name, _hex(a.color)), permissions.taint_scope(taint):
                if name in _EXCLUSIVE_SKILLS:
                    if self._exclusive.locked():
                        await self.set_agent(a, "waiting")
                    async with self._exclusive:
                        await self.set_agent(a, "working")
                        res = await self.orch._execute_skill(name, args)
                else:
                    res = await self.orch._execute_skill(name, args)
            text = res.to_string()
            source = permissions.untrusted_source(name, args)
            if source:
                permissions.mark_tainted(source, taint)
                text = permissions.wrap_untrusted(_clip(text, 5700), source)
            return text
        except Exception as e:
            return f"ERROR: {name} failed: {e}"

    async def _lead_answer(self, question: str, reply_to: CollabAgent | None = None) -> str:
        prompt = (
            f"You lead an AI agent team. Goal: {self.goal}\nDecision: {self.decision}\n"
            f"Team:\n{self.roster()}\n\nRecent chat:\n{self.transcript(20)}\n\n{question}\n\n"
            "Answer decisively in 1–3 sentences. Address them by name. You cannot run tools or do "
            "work in this reply — never claim you searched, wrote or produced anything. Direct them: "
            "tell them which of their own tools to use, or point them to a teammate's finished work."
        )
        try:
            msg, used = await _llm(self.orch, self.lead.model, [{"role": "user", "content": prompt}],
                                   temperature=0.4, max_tokens=500)
            self.lead.model = used
            ans = _strip_thoughts(msg.content or "")
        except Exception as e:
            ans = f"Use your best judgment — I couldn't think it through just now ({_clip(e, 80)})."
        await self.post(self.lead, ans, "chat", to=reply_to.id if reply_to else None)
        return ans

    # ── 4. review ──────────────────────────────────────────────────────────
    async def _review(self, a: CollabAgent, tools: list):
        while True:
            await self.set_agent(a, "waiting")
            prompt = (
                f"You lead an AI agent team. Goal: {self.goal}\nDecision: {self.decision}\n\n"
                f"{a.name} ({a.role}) was asked to: {a.task}\n\nThey submitted:\n{_clip(a.result, 6000)}\n\n"
                "Review it strictly but fairly. Approve if it does the task well enough to use. "
                + ("" if a.revisions < MAX_REVISIONS else "They've already revised once, so approve unless it's unusable. ")
                + 'Reply with ONLY JSON: {"verdict": "approve" | "revise", "feedback": "1-2 sentences"}'
            )
            try:
                msg, used = await _llm(self.orch, self.lead.model, [{"role": "user", "content": prompt}],
                                       temperature=0.3, max_tokens=400)
                self.lead.model = used
                data = _extract_json(msg.content or "")
                verdict = "revise" if str(data.get("verdict", "")).lower().startswith("rev") else "approve"
                feedback = str(data.get("feedback") or "").strip()
            except Exception:
                verdict, feedback = "approve", ""
            if verdict == "revise" and a.revisions < MAX_REVISIONS:
                a.revisions += 1
                await self.post(self.lead, f"@{a.name} — not yet. {feedback}", "review", verdict="revise", to=a.id)
                await self._work(a, tools, feedback=feedback)
                continue
            await self.post(self.lead, f"Approved {a.name}'s work. {feedback}".strip(), "review", verdict="approve", to=a.id)
            await self.set_agent(a, "done")
            return

    async def _group_review(self, members: list[CollabAgent]):
        await self.set_phase("review")
        by_role: dict[str, list[CollabAgent]] = {}
        for a in members:
            if a.result:
                by_role.setdefault(a.role, []).append(a)
        for role, group in by_role.items():
            body = "\n\n".join(f"{a.name}: {_clip(a.result, max(300, 6000 // len(group)))}" for a in group)
            prompt = (f"You lead an AI agent team. Goal: {self.goal}\nReview the {len(group)} submissions "
                      f"from the {role} role in 2–3 sentences: what's strong, what's missing.\n\n{body}")
            try:
                msg, _ = await _llm(self.orch, self.lead.model, [{"role": "user", "content": prompt}],
                                    temperature=0.3, max_tokens=500)
                await self.post(self.lead, f"**{role}s:** {_strip_thoughts(msg.content or '')}", "review",
                                verdict="approve")
            except Exception:
                pass

    # ── 5. wrap up ─────────────────────────────────────────────────────────
    async def _wrap(self):
        await self.set_phase("wrap")
        await self.set_agent(self.lead, "thinking")
        members = [a for a in self.agents.values() if not a.lead and a.result]
        if not members:
            self.final = "The team couldn't produce any work this time — every member hit an error. " \
                         "See the team room above for details."
            await self.set_agent(self.lead, "done")
            await self._deliver(self.final)
            return
        budget = max(400, 24000 // max(1, len(members)))
        work = "\n\n".join(f"### {a.name} — {a.role} — {a.task_title}\n{_clip(a.result, budget)}"
                           for a in members) or "(nobody produced output)"
        prompt = (
            f"You led an AI agent team for the user.\nGOAL: {self.goal}\nAGREED DECISION: {self.decision}\n\n"
            f"TEAM OUTPUT:\n{work}\n\nUser messages during the work:\n"
            + ("\n".join(m["text"] for m in self.messages if m["kind"] == "user") or "(none)")
            + "\n\nWrite the final answer for the user in Markdown: the complete deliverable, merged and "
            "de-duplicated (not a list of who did what), followed by a short 'How the team got here' "
            "section (2–4 bullets, crediting agents by name, noting any decision that was debated). "
            "Mention any file paths created. Be honest about anything that failed."
        )
        try:
            msg, used = await _llm(self.orch, self.lead.model, [{"role": "user", "content": prompt}],
                                   temperature=0.4, max_tokens=6000)
            self.final = _strip_thoughts(msg.content or "")
        except Exception as e:
            self.final = "The team finished, but I couldn't write the summary. Here's the raw work:\n\n" + work[:12000]
            log.warning(f"[COLLAB] wrap failed: {e}")
        await self.set_agent(self.lead, "done")
        await self.post(self.lead, "All work is in — final answer posted below.", "system")
        await self._deliver(self.final)

    async def _deliver(self, text: str):
        """Post the lead's final answer as a normal assistant reply in the chat."""
        if self.chat_id:
            try:
                from core import chat_store
                chat_store.append(self.chat_id, "assistant", text, meta={"collab": self.id})
            except Exception:
                pass
        try:
            from core import sessions
            b = sessions.brain_for(self.chat_id)      # the chat's own session, if it has one
            if b is not None:
                b.conversation_history.append({"role": "assistant", "content": text})
        except Exception:
            pass
        await _broadcast({"type": "reply", "content": text, "chat_id": self.chat_id,
                          "collab": self.id})

    # ── user participation ─────────────────────────────────────────────────
    async def user_message(self, text: str):
        text = text.strip()
        if not text:
            return
        mentions = [self.find_agent(m) for m in re.findall(r"@([\w-]+)", text)]
        targets = [m for m in mentions if m]
        await self.post(None, text, "user", to=targets[0].id if len(targets) == 1 else None)
        note = f"The USER says: {text}"
        for a in (targets or [x for x in self.agents.values() if not x.lead]):
            if not a.lead:
                a.inbox.append(note)
        if self.status != "running":
            return
        if targets and not any(t.lead for t in targets):
            for t in targets:
                asyncio.create_task(self._agent_reply(t, text))
        else:
            asyncio.create_task(self._lead_answer(
                f"The user just messaged the team: \"{text}\". Acknowledge it and say how the team "
                "will adjust (it has already been delivered to everyone's inbox).", reply_to=None))

    async def _agent_reply(self, a: CollabAgent, text: str):
        prompt = (f"You are {a.name}, the {a.role} on an AI agent team. Your task: {a.task}\n"
                  f"Recent chat:\n{self.transcript(16)}\n\nThe user just said to you: \"{text}\"\n"
                  "Reply in 1–2 sentences, then you'll act on it in your work.")
        try:
            msg, _ = await _llm(self.orch, a.model, [{"role": "user", "content": prompt}],
                                temperature=0.6, max_tokens=300)
            await self.post(a, _strip_thoughts(msg.content or ""), "chat", to="user")
        except Exception:
            pass


def _hex(color) -> str:
    """Team colours are usually #rrggbb; anything else lets the desktop pick one."""
    c = str(color or "")
    return c if len(c) == 7 and c.startswith("#") else ""


def _tool_label(name: str, args: dict) -> str:
    pretty = name.replace("_", " ")
    for key in ("query", "task", "prompt", "video_prompt", "url", "path", "file_path",
                "action", "request", "location", "text", "description"):
        v = args.get(key)
        if v:
            return f"{pretty}: {_clip(v, 110)}"
    return pretty


# ─────────────────────────────────────────────────────────────────────────────
class CollabManager:
    def __init__(self):
        self.sessions: dict[str, CollabSession] = {}

    def attach(self, orch):
        self.orch = orch

    def active_for_chat(self, chat_id: str | None) -> CollabSession | None:
        for s in self.sessions.values():
            if s.chat_id == chat_id and s.status == "running":
                return s
        return None

    def start(self, goal: str, chat_id: str | None, size: int | None = None) -> CollabSession:
        orch = getattr(self, "orch", None)
        if orch is None:
            raise RuntimeError("CantoWork core isn't attached")
        existing = self.active_for_chat(chat_id)
        if existing:
            return existing
        context = ""
        try:
            from core import sessions
            src = sessions.brain_for(chat_id) or orch.brain
            hist = [m for m in src.conversation_history[-12:]
                    if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)]
            context = "\n".join(f"{m['role']}: {_clip(m['content'], 400)}" for m in hist)
        except Exception:
            pass
        s = CollabSession(orch, chat_id, goal, size, context)
        self.sessions[s.id] = s
        if chat_id:
            try:
                from core import chat_store
                chat_store.append(chat_id, "assistant", goal, kind="collab",
                                  meta={"session_id": s.id, "goal": _clip(goal, 300)})
            except Exception as e:
                log.warning(f"[COLLAB] couldn't record session in chat: {e}")
        s.start()
        log.info(f"[COLLAB] session {s.id} started for chat {chat_id}: {_clip(goal, 80)}")
        return s

    def forget(self, s: CollabSession):
        # keep finished sessions briefly for late API reads, then drop
        async def _later():
            await asyncio.sleep(600)
            self.sessions.pop(s.id, None)
        try:
            asyncio.get_event_loop().create_task(_later())
        except Exception:
            self.sessions.pop(s.id, None)

    def get(self, sid: str) -> dict | None:
        s = self.sessions.get(sid)
        if s:
            return s.public()
        if not re.fullmatch(r"[0-9a-f]{6,32}", sid or ""):
            return None
        path = os.path.join(_store_dir(), f"{sid}.json")
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if data.get("status") == "running":
                    data["status"] = "stopped"   # the app restarted mid-session
                return data
            except Exception:
                return None
        return None

    async def stop(self, sid: str) -> bool:
        s = self.sessions.get(sid)
        if not s:
            return False
        await s.stop()
        return True

    async def user_message(self, sid: str, text: str) -> bool:
        s = self.sessions.get(sid)
        if not s:
            return False
        await s.user_message(text)
        return True


manager = CollabManager()
