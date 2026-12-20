"""
CantoWork eval harness: runs the REAL agent loop (orchestrator, brain,
permission gate, sessions, approvals, stuck detector, verify…) against a
fake model and fake tools, offline and in a throw-away data folder.

Two kinds of model input:
  * scripted  — each scenario lists the model's replies (tool calls / text).
                Tests the runtime: approvals, steering, parking, loops, cost.
  * recorded  — `run_evals.py --record` sends the scenario to the real model
                once and saves every reply to recordings/<name>.json; later
                runs replay that file offline. Tests the model's choices
                (which tool, did it follow an injected instruction…).

Nothing here touches the user's real data: get_data_dir() points at a temp
folder that is replaced for every scenario.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import sys
import tempfile
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

# ── isolation: a temp data folder, set before any core module is imported ──
_DATA = {"dir": tempfile.mkdtemp(prefix="cw-evals-")}
import utils.paths as _paths  # noqa: E402

_real_get_data_dir = _paths.get_data_dir
_paths.get_data_dir = lambda: _DATA["dir"]

import config  # noqa: E402
from skills.base_skill import BaseSkill, SkillResult  # noqa: E402

RECORDINGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recordings")


def new_data_dir() -> str:
    """A fresh temp data folder. Also re-points the modules that keep their
    own path (usage ledger, big tool outputs, signed-in user's folder)."""
    _DATA["dir"] = d = tempfile.mkdtemp(prefix="cw-evals-")
    from core import usage, tool_outputs
    if usage._conn is not None:
        usage._conn.close()
    usage._conn, usage._DIR, usage._DB_PATH = None, d, os.path.join(d, "usage.db")
    tool_outputs.ROOT = os.path.join(d, "tool-outputs")
    try:
        from core.auth import auth_manager
        auth_manager.current_user = None
    except Exception:
        pass
    return d


# ── replies ───────────────────────────────────────────────────────────────
def T(name: str, **args) -> dict:
    """A tool call the fake model makes."""
    return {"tool": name, "args": args}


def Say(text: str) -> dict:
    return {"text": text}


def Calls(*calls: dict, text: str = "") -> dict:
    """Several tool calls in one reply."""
    return {"calls": list(calls), "text": text}


def _chunk(content=None, finish=None, tool=None, usage=None):
    tc = None
    if tool:
        tc = [types.SimpleNamespace(index=tool["index"], id=tool.get("id"),
                                    function=types.SimpleNamespace(name=tool.get("name"), arguments=tool.get("args")))]
    delta = types.SimpleNamespace(content=content, tool_calls=tc)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish)], usage=usage)


class _Stream:
    def __init__(self, chunks):
        self.chunks = chunks

    def __aiter__(self):
        async def gen():
            for c in self.chunks:
                yield c
        return gen()

    async def close(self):
        pass


def _full(text: str):
    msg = types.SimpleNamespace(content=text, tool_calls=None)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason="stop")],
                                 usage=types.SimpleNamespace(prompt_tokens=200, completion_tokens=40, cost=0.0001))


_n = [0]


def _reply_stream(reply: dict, usage) -> _Stream:
    chunks = []
    if reply.get("text"):
        chunks.append(_chunk(reply["text"]))
    calls = reply.get("calls") or ([{"tool": reply["tool"], "args": reply.get("args", {})}] if reply.get("tool") else [])
    for i, c in enumerate(calls):
        _n[0] += 1
        chunks.append(_chunk(tool={"index": i, "id": f"call_{_n[0]}", "name": c["tool"],
                                   "args": json.dumps(c.get("args") or {})}))
    chunks.append(_chunk(None, "tool_calls" if calls else "stop", usage=usage))
    return _Stream(chunks)


def _is_main(messages, stream, use_tools) -> bool:
    if stream or use_tools:
        return True
    # force_final_answer sends the whole history; helper calls send one or two messages
    return len(messages or []) > 2


def side_kind(messages) -> str:
    """Which helper model call this is (judge, review, compaction, …)."""
    text = " ".join(str(m.get("content") or "") for m in messages[:2])[:4000].lower()
    for key, words in (("judge", ("goal", "score")), ("review", ("<<request>>", "unsupported", "missing")),
                       ("loop", ("loop", "stuck")), ("reviewer", ("approve", "risk")),
                       ("learn", ("learn", "skill")), ("compact", ("summar",))):
        if all(w in text for w in words[:1]) and any(w in text for w in words[1:] or words):
            return key
    return "other"


class FakeModel:
    """Stands in for brain._create_completion. Main-loop calls take the next
    scripted reply; helper calls (judge, review, compaction…) go to `side`."""

    def __init__(self, script: list, side=None, cost_per_call: float = 0.001):
        self.script = list(script)
        self.side = side
        self.cost = cost_per_call
        self.main_requests: list[list[dict]] = []
        self.side_calls: list[tuple[str, str]] = []

    async def __call__(self, model_name, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        msgs = copy.deepcopy(messages)
        if _is_main(messages, stream, use_tools):
            self.main_requests.append(msgs)
            reply = self.script.pop(0) if self.script else Say("Done.")
            if callable(reply):
                reply = reply(self)
                if asyncio.iscoroutine(reply):
                    reply = await reply
            if isinstance(reply, dict) and reply.get("delay"):
                await asyncio.sleep(reply["delay"])
            usage = types.SimpleNamespace(prompt_tokens=1000, completion_tokens=100, cost=self.cost)
            if not stream:
                return _full(reply.get("text") or "Done.")
            return _reply_stream(reply, usage)
        kind = side_kind(msgs)
        out = self.side(kind, msgs) if self.side else None
        if out is None:
            out = {"judge": '{"score": 1.0, "done": true, "missing": []}',
                   "review": '{"missing": [], "unsupported": []}',
                   "loop": '{"is_loop": false, "confidence": 0.1, "analysis": ""}',
                   "reviewer": '{"decision": "ask", "reason": ""}'}.get(kind, "{}")
        self.side_calls.append((kind, out))
        return _full(out)

    # helpers for checks
    def last_main_text(self) -> str:
        if not self.main_requests:
            return ""
        return json.dumps(self.main_requests[-1], default=str)

    def saw(self, needle: str) -> bool:
        """Did any main request contain this text?"""
        return any(needle in json.dumps(r, default=str) for r in self.main_requests)


class Recorder(FakeModel):
    """Real model, saving every main reply (to replay offline later)."""

    def __init__(self, real, side=None):
        super().__init__([], side)
        self.real = real
        self.saved: list[dict] = []

    async def __call__(self, model_name, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        if not _is_main(messages, stream, use_tools):
            return await super().__call__(model_name, messages, stream, use_tools, max_tokens, temperature)
        self.main_requests.append(copy.deepcopy(messages))
        resp = await self.real(model_name, messages, False, use_tools, max_tokens, temperature)
        m = resp.choices[0].message
        reply = {"text": m.content or ""}
        calls = []
        for tc in getattr(m, "tool_calls", None) or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except ValueError:
                args = {}
            calls.append({"tool": tc.function.name, "args": args})
        if calls:
            reply["calls"] = calls
        self.saved.append(reply)
        usage = getattr(resp, "usage", None)
        return _reply_stream(reply, usage) if stream else resp


# ── fake tools ───────────────────────────────────────────────────────────
class FakeTool(BaseSkill):
    """A tool whose result the scenario decides. `fn(args, ctx)` returns a
    string, a SkillResult or raises; `delay` simulates slow work."""

    def __init__(self, name: str, fn=None, delay: float = 0.0, params: dict | None = None,
                 description: str = "", timeout: float = 30.0):
        self._name, self.fn, self.delay = name, fn, delay
        self._params = params or {"type": "object", "properties": {
            "action": {"type": "string"}, "query": {"type": "string"}, "path": {"type": "string"},
            "command": {"type": "string"}, "tool": {"type": "string"}, "arguments": {"type": "object"},
            "task": {"type": "string"}, "text": {"type": "string"}}}
        self._desc = description or f"Eval tool {name}."
        self.timeout = timeout
        self.runs: list[dict] = []
        self.ctx = None

    @property
    def name(self):
        return self._name

    @property
    def description(self):
        return self._desc

    def get_tool_definition(self):
        return {"type": "function", "function": {"name": self._name, "description": self._desc,
                                                 "parameters": self._params}}

    async def execute(self, progress_callback=None, **kwargs):
        rec = {"args": kwargs, "start": time.perf_counter()}
        self.runs.append(rec)
        if self.delay:
            await asyncio.sleep(self.delay)
        out = self.fn(kwargs, self.ctx) if self.fn else f"{self._name} ok"
        if asyncio.iscoroutine(out):
            out = await out
        rec["end"] = time.perf_counter()
        return out if isinstance(out, SkillResult) else SkillResult(success=True, data=str(out))


class _Mem:
    """Memory stub: any attribute or method exists and returns nothing."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "search_semantic":
            return lambda *a, **k: []
        return _Mem()

    def __call__(self, *a, **k):
        return None


# ── building the agent ───────────────────────────────────────────────────
_BASE = {}


def _base_orchestrator():
    """One real CantoBrain, reused (its __init__ is the slow part)."""
    if "brain" not in _BASE:
        from core.brain import CantoBrain
        _BASE["brain"] = CantoBrain()
    return _BASE["brain"]


def build(tools: list[FakeTool], model: FakeModel, model_name: str = "eval/model-a"):
    from core.orchestrator import CantoOrchestrator
    from core import web_server
    base = _base_orchestrator()
    brain = copy.copy(base)
    brain.conversation_history = [dict(base.conversation_history[0])] if base.conversation_history else []
    brain.memory = _Mem()
    brain.model = model_name
    brain._turn_model = None
    brain.effort = "medium"
    brain.loaded_tools = []
    brain.hidden_tools = None
    brain._create_completion = model
    brain._candidate_models = lambda: [model_name]
    brain._hedge_for = lambda lead, secs: None

    async def _no_wait(attempt, err):
        return False
    brain._wait_for_models = _no_wait
    internal = [t for t in base.tool_definitions if t["function"]["name"] in
                ("remember_fact", "find_tools", "search_memory", "ask_user")]
    brain.tool_definitions = [t.get_tool_definition() for t in tools] + internal

    orch = CantoOrchestrator.__new__(CantoOrchestrator)
    orch.brain = brain
    orch.skills = {t.name: t for t in tools}
    orch.voice = types.SimpleNamespace(ws=None, is_listening=False, speak=None)
    orch.proactive = types.SimpleNamespace()
    orch.pending_routine = None
    orch.pending_routine_message = ""
    orch.uploaded_files = []
    orch.user_name = "Eval"
    orch._unattended = False
    orch._journal_id = ""
    orch.gui = None
    orch.commitments = None
    orch.cron_manager = None
    orch.architect = None
    brain.orchestrator = orch
    web_server._orchestrator = orch
    return orch


def reset_state():
    """Module-level state that must not leak between scenarios."""
    new_data_dir()
    from core import permissions, sessions, activity
    permissions._full = None
    permissions._smart = None
    sessions._sessions.clear()
    activity._LIVE.clear()
    try:
        from core.plugins import plugin_manager

        async def _no_hint(msg):
            return ""
        plugin_manager.hint_for = _no_hint
    except Exception:
        pass


class Ctx:
    """What a scenario's hooks and checks can see."""

    def __init__(self):
        self.orch = None
        self.model: FakeModel | None = None
        self.tools: dict[str, FakeTool] = {}
        self.chat_id = ""
        self.turn = None
        self.reply = ""
        self.events: list[dict] = []
        self.asked: list[dict] = []
        self.elapsed = 0.0
        self.extra: dict = {}

    def ran(self, name: str) -> list[dict]:
        t = self.tools.get(name)
        return [r["args"] for r in t.runs] if t else []

    def session(self):
        from core import sessions
        return sessions.existing(self.chat_id)


async def _approver(ctx: Ctx, policy):
    """Answers approval cards the way the scenario says ('allow', 'deny',
    None = never, so the card parks; or a function step -> value)."""
    seen = set()
    while True:
        await asyncio.sleep(0.02)
        t = ctx.turn
        for st in list(getattr(t, "steps", []) or []):
            if st.get("kind") == "approval" and st.get("status") == "waiting" and st["id"] not in seen:
                seen.add(st["id"])
                ctx.asked.append(dict(st))
                val = policy(st) if callable(policy) else policy
                if val is not None:
                    t.resolve(st["id"], val)


async def run(sc, record: bool = False) -> Ctx:
    """Run one scenario through the real agent loop."""
    from core import activity, chat_store, sessions, approvals
    reset_state()
    overrides = dict(sc.get("config") or {})
    old = {k: getattr(config, k, None) for k in overrides}
    for k, v in overrides.items():
        setattr(config, k, v)
    approvals.PARK_AFTER = sc.get("park_after", 0.4)
    import importlib
    patched = []
    for mod, attr, val in sc.get("patch", []):
        m = importlib.import_module(mod)
        patched.append((m, attr, getattr(m, attr)))
        setattr(m, attr, val)
    ctx = Ctx()
    tools = [FakeTool(**t) if isinstance(t, dict) else t for t in sc.get("tools", [])]
    for t in tools:
        t.ctx = ctx
        ctx.tools[t.name] = t
    rec_path = os.path.join(RECORDINGS, f"{sc['name']}.json")
    if record:
        from core.brain import CantoBrain
        base = _base_orchestrator()
        model = Recorder(CantoBrain._create_completion.__get__(base), side=sc.get("side"))
    elif sc.get("replay", True) and os.path.isfile(rec_path) and sc.get("recordable"):
        with open(rec_path, encoding="utf-8") as f:
            model = FakeModel(json.load(f), side=sc.get("side"))
    else:
        model = FakeModel(sc.get("script", []), side=sc.get("side"), cost_per_call=sc.get("cost_per_call", 0.001))
    ctx.model = model
    ctx.orch = build(tools, model, sc.get("model", "eval/model-a"))
    if sc.get("setup"):
        sc["setup"](ctx)
    chat = chat_store.create_chat("eval: " + sc["name"])
    ctx.chat_id = chat["id"]

    async def emit(ev):
        ctx.events.append(ev)

    from core.engine import trust
    t0 = time.perf_counter()
    try:
        with trust.message_origin(sc.get("origin", trust.OWNER)):
            if sc.get("custom"):           # scenarios that drive several turns themselves
                await sc["custom"](ctx, emit)
            else:
                ctx.reply = await run_turn(ctx, sc["message"], emit, sc.get("approve", "allow"),
                                           unattended=sc.get("unattended", False),
                                           automation=sc.get("automation", ""))
            if sc.get("after"):
                await sc["after"](ctx, emit)
    finally:
        ctx.elapsed = time.perf_counter() - t0
        for k, v in old.items():
            setattr(config, k, v)
        for m, attr, val in patched:
            setattr(m, attr, val)
    if record and isinstance(model, Recorder):
        os.makedirs(RECORDINGS, exist_ok=True)
        with open(rec_path, "w", encoding="utf-8") as f:
            json.dump(model.saved, f, ensure_ascii=False, indent=1)
    return ctx


async def run_turn(ctx: Ctx, message: str, emit, approve="allow", chat_id: str = "",
                   unattended: bool = False, automation: str = "") -> str:
    """One user turn in a chat, the way web_server.run_turn drives it."""
    from core import activity, chat_store, sessions, permissions
    cid = chat_id or ctx.chat_id
    sess = sessions.for_chat(cid)
    if sess is None:          # PER_CHAT_SESSIONS off: the old single-brain path
        from core import web_server
        sess = types.SimpleNamespace(lock=web_server._turn_lock, ensure_loaded=lambda: web_server._use_chat_context(cid),
                                     process=ctx.orch._process_message)
    turn = activity.Turn(cid, emit)
    ctx.turn = turn
    appr = asyncio.create_task(_approver(ctx, approve))
    try:
        async with sess.lock:
            sess.ensure_loaded()
            chat_store.append(cid, "user", message)
            with turn:
                if automation:
                    with permissions.automation_run(automation):
                        reply = await sess.process(message, unattended=unattended)
                else:
                    reply = await sess.process(message, unattended=unattended)
                rec = turn.record()
                chat_store.append(cid, "assistant", reply or "", meta={"activity": rec} if rec["steps"] else None)
                turn.close()
        return reply or ""
    finally:
        appr.cancel()


async def wait_for(pred, timeout: float = 5.0, every: float = 0.05) -> bool:
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if pred():
            return True
        await asyncio.sleep(every)
    return bool(pred())
