"""
Unit tests for the agent runtime upgrade (Phases 1-4, Dec 2026).

    .venv/Scripts/python.exe -m pytest tests/test_runtime_upgrade.py -q

Every test runs in its own temp data folder: nothing touches the real data/.
"""
import asyncio
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture()
def data(tmp_path, monkeypatch):
    """Point every module that stores files at tmp_path."""
    import utils.paths
    monkeypatch.setattr(utils.paths, "get_data_dir", lambda: str(tmp_path))
    import importlib
    for name in ("core.approvals", "core.intents", "core.learning", "core.task_journal"):
        m = importlib.import_module(name)
        if hasattr(m, "get_data_dir"):
            monkeypatch.setattr(m, "get_data_dir", lambda: str(tmp_path))
    from core import usage, tool_outputs, permissions
    monkeypatch.setattr(usage, "_conn", None)
    monkeypatch.setattr(usage, "_DIR", str(tmp_path))
    monkeypatch.setattr(usage, "_DB_PATH", str(tmp_path / "usage.db"))
    monkeypatch.setattr(tool_outputs, "ROOT", str(tmp_path / "tool-outputs"))
    monkeypatch.setattr(permissions, "_full", None)
    monkeypatch.setattr(permissions, "_smart", None)
    try:
        from core.auth import auth_manager
        monkeypatch.setattr(auth_manager, "current_user", None)
    except Exception:
        pass
    return tmp_path


def run(coro):
    return asyncio.run(coro)


# ── Phase 1 ──────────────────────────────────────────────────────────────
def test_llm_request_context_and_cache_markers():
    from core import llm_request
    msgs = [{"role": "system", "content": "SYS"}, {"role": "user", "content": "hello"}]
    out = llm_request.build(msgs, context=llm_request.context_block(["Current time: now"]), cache=True)
    assert msgs[1]["content"] == "hello"                      # the history itself is not changed
    assert "<turn-context>" in json.dumps(out)
    assert "ephemeral" in json.dumps(out)                     # cache breakpoints for Anthropic models
    assert llm_request.wants_cache_control("anthropic/claude-sonnet-4.5")
    assert not llm_request.wants_cache_control("openai/gpt-4o")
    assert llm_request.strip_context("hi\n<turn-context>x</turn-context>").strip() == "hi"


def test_usage_parse_estimate_and_ledger(data):
    from core import usage
    u = usage.parse_usage({"prompt_tokens": 1000, "completion_tokens": 200,
                           "prompt_tokens_details": {"cached_tokens": 600}, "cost": 0.0123})
    assert u == {"prompt": 1000, "completion": 200, "cached": 600, "cost": 0.0123}
    assert usage.parse_usage(None) is None
    usage.record("m/x", {"prompt": 10, "completion": 5, "cached": 0, "cost": 0.5}, run_id="r1", chat_id="c")
    usage.record("m/x", {"prompt": 10, "completion": 5, "cached": 0, "cost": 0.25}, run_id="r1", chat_id="c")
    s = usage.run_summary("r1")
    assert abs(s["cost"] - 0.75) < 1e-9
    assert "$" in usage.format_cost(s)


def test_tool_output_spill(data):
    from core import tool_outputs
    big = "A" * 5000 + "MIDDLE" + "Z" * 50000
    out = tool_outputs.spill(big, "db_export", "call_1", cap=2000)
    assert len(out) < 4000
    assert out.startswith("A") and "Z" in out[-500:]
    path = next(p for p in out.split() if p.endswith(".txt"))
    assert os.path.isfile(path) and open(path, encoding="utf-8").read() == big
    assert str(data) in path


def test_parallel_tools_safety_list():
    from core import parallel_tools as pt
    assert pt.is_safe("default_web_search", {"action": "search"})
    assert pt.is_safe("manage_files", {"action": "read"})
    assert not pt.is_safe("manage_files", {"action": "delete"})
    assert not pt.is_safe("run_command", {"command": "ls"})
    assert not pt.is_safe("use_plugin", {"action": "execute"})


# ── Phase 2 ──────────────────────────────────────────────────────────────
def test_stuck_error_streak_and_false_positives():
    from core.stuck import StuckDetector
    d = StuckDetector()
    for i in range(3):
        d.tool("db", {"q": f"SELECT {i}"}, False, "ERROR: connection refused")
        d.round_done()
    assert "failed 3 times" in d.pattern()

    d = StuckDetector()          # four different files written: progress, not a loop
    for i in range(4):
        d.tool("write_file", {"path": f"src/file_{chr(97 + i)}.py"}, True, "written")
        d.round_done()
    assert d.pattern() == ""

    d = StuckDetector()          # polling a process is fine
    for _ in range(6):
        d.tool("manage_process", {"action": "status", "id": 1}, True, "running")
        d.round_done()
    assert d.pattern() == ""


def test_stuck_alternating_with_failure():
    from core.stuck import StuckDetector
    d = StuckDetector()
    for _ in range(4):
        d.tool("edit", {"path": "a.py"}, True, "edited")
        d.round_done()
        d.tool("test", {"cmd": "pytest"}, False, "ERROR: 1 failed")
        d.round_done()
    assert d.pattern()
    d = StuckDetector()           # edit/test cycles that pass are progress
    for i in range(4):
        d.tool("edit", {"path": "a.py"}, True, f"edited {i}")
        d.round_done()
        d.tool("test", {"cmd": "pytest"}, True, f"{i} passed")
        d.round_done()
    assert d.pattern() == ""


def test_goal_parse_and_judge():
    from core import goal
    assert goal.parse_command("/goal ship the landing page") == "ship the landing page"
    assert goal.parse_command("ship it") == ""
    g = goal.Goal("three taglines")

    class B:
        pass

    async def fake_ask(brain, messages, **kw):
        return '{"score": 0.5, "done": false, "missing": ["two more"], "next": "write them"}'
    import core.quick_llm as q
    old = q.ask
    q.ask = fake_ask
    try:
        v = run(g.judge(B(), ["write · ok"], [], "1. one"))
    finally:
        q.ask = old
    assert v["done"] is False and v["missing"] == ["two more"] and g.can_retry()
    assert "two more" in g.continue_note(v)


def test_quick_llm_parse_json():
    from core.quick_llm import parse_json
    assert parse_json('sure: {"a": 1}') == {"a": 1}
    assert parse_json("```json\n{\"b\": true}\n```") == {"b": True}
    assert parse_json("nothing") == {}


def test_tool_search_split_search_preload():
    from core import tool_search as ts

    def d(n, desc):
        return {"type": "function", "function": {"name": n, "description": desc}}
    defs = [d(f"tool_{i}", "everyday thing") for i in range(30)] + [
        d("create_video", "Make a video with scenes, voiceover and music"),
        d("edit_media", "Trim, cut or convert audio and video files"),
        d("use_webcam", "Take a photo with the webcam"),
        d("generate_image", "Generate a picture or illustration from a prompt"),
        d("export_video_project", "Export a project to DaVinci Resolve, Final Cut or Premiere"),
        d("edit_voiceover", "Rewrite or re-record the narration of a rendered piece"),
        d("meetings", "Join, record and summarise online meetings"),
        d("canto_inbox", "Canto's own email inbox: check, read, send")]
    sent, deferred = ts.split(defs, set())
    names = {ts.name_of(t) for t in deferred}
    assert {"create_video", "edit_media", "use_webcam"} <= names
    assert ts.name_of(ts.search("trim my mp3", deferred)[0]) == "edit_media"
    assert ts.preload("make a video about my bakery", deferred)[:1] == ["create_video"]
    assert ts.preload("hi", deferred) == []
    sent2, _ = ts.split(defs, {"create_video"})              # used in this chat: stays loaded
    assert "create_video" in {ts.name_of(t) for t in sent2}


def test_turn_router_complexity():
    from core import turn_router as tr
    for t in ("hi", "thanks!", "what time is it", "what's the capital of France"):
        assert tr.complexity(t) == "simple", t
    for t in ("build me a landing page", "fix the failing test in app.py", "Find 20 leads for my bakery",
              "summarize this pdf"):
        assert tr.complexity(t) == "complex", t
    assert tr.complexity("hi", attachments=True) == "complex"


# ── Phase 3 ──────────────────────────────────────────────────────────────
def test_intents_add_match_cancel(data):
    from core import intents
    once = intents.add("Bob", "Bob is on leave.")                 # one-shot: fires once
    assert intents.match("message Bob") and not intents.match("message Bob again")
    it = intents.add("Anna", "Anna prefers formal English.", repeat=True)
    assert [h["id"] for h in intents.match("draft a reply to anna please")] == [it["id"]]
    assert intents.match("draft a reply to bob") == []
    assert "formal English" in intents.note_for(intents.match("email Anna"))
    intents.cancel(it["id"])
    assert intents.match("email Anna") == []


def test_learning_gate(data):
    from core import learning
    assert not learning.should_review(10, "do the thing", "a web page", True)       # read the web
    assert not learning.should_review(10, "do the thing", "", False)                # not the owner
    assert not learning.should_review(1, "ok thanks", "", True)                     # nothing to learn
    assert learning.should_review(learning.MIN_TOOL_CALLS, "build the report", "", True)
    assert learning.is_correction("no, that's wrong — use metric units")
    assert learning.should_review(0, "no, that's wrong — use metric units", "", True)


def test_permissions_hard_kinds_and_messaging():
    from core import permissions as p
    assert p.classify("run_command", {"command": "npm run build"}).get("hard") is None
    assert p.classify("run_command", {"command": "rm -rf /"}).get("hard") is True
    assert p.classify("manage_files", {"action": "delete", "path": "a"}).get("hard") is True
    hit = p.classify("use_plugin", {"action": "execute", "tool": "GMAIL_SEND_EMAIL"})
    assert hit.get("messaging") is True
    assert p.classify("use_plugin", {"action": "execute", "tool": "GMAIL_FETCH_EMAILS"}) is None


def test_smart_approval_pref_roundtrip(data, monkeypatch):
    from core import permissions as p
    monkeypatch.setattr(p, "_pref_path", lambda: str(data / "permissions.json"))
    assert p.smart_approvals() is False
    p.set_smart_approvals(True)
    p._smart = None
    assert p.smart_approvals() is True


def test_reviewer_falls_back_to_ask(monkeypatch):
    from core import reviewer, quick_llm

    async def boom(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(quick_llm, "ask", boom)
    v = run(reviewer.review("run_command", {"command": "git status"}, {"label": "Run", "reason": ""}))
    assert v["decision"] == "ask"


def test_connector_progress_text():
    from core.connector_chat import ConnectorTurn

    async def emit(e):
        pass
    t = ConnectorTurn("c1", emit, "telegram", None)
    a = t.add({"kind": "tool", "tool": "default_web_search", "label": "Searching the web", "status": "running"})
    assert "▸ Searching the web" in t.progress_text()
    t.update(a["id"], status="done", done_label="Searched the web")
    assert t.progress_text(final=True).startswith("Done · 1 step")
    assert "✅ Searched the web" in t.progress_text(final=True)


# ── Phase 4 ──────────────────────────────────────────────────────────────
def test_resources_serialise_and_reenter():
    from core import resources
    order = []

    async def job(name):
        async with resources.hold("desktop", name):
            order.append(name + "+")
            async with resources.hold("desktop", name):       # same holder: re-entrant
                await asyncio.sleep(0.03)
            order.append(name + "-")

    async def main():
        await asyncio.gather(job("a"), job("b"))
    run(main())
    assert order in (["a+", "a-", "b+", "b-"], ["b+", "b-", "a+", "a-"])
    assert resources.needed("control_computer") == "desktop"
    assert resources.needed("default_web_search") == ""


def test_approvals_hash_park_expire(data, monkeypatch):
    from core import approvals
    h1 = approvals.call_hash("use_plugin", {"tool": "X", "arguments": {"to": "a"}, "user_confirmed": True})
    assert h1 == approvals.call_hash("use_plugin", {"tool": "X", "arguments": {"to": "a"}})
    assert h1 != approvals.call_hash("use_plugin", {"tool": "X", "arguments": {"to": "b"}})
    rec = approvals.park("chat1", {"id": "s1"}, "use_plugin", {"tool": "X"}, {"label": "Send", "messaging": True})
    assert approvals.is_parked("chat1", "s1") and not approvals.is_parked("chat2", "s1")
    assert [r["id"] for r in approvals.waiting("chat1")] == [rec["id"]]
    # older than 7 days: answering it doesn't run anything
    data_ = approvals._load()
    data_["s1"]["created"] = time.time() - 8 * 86400
    approvals._save(data_)
    started = []
    monkeypatch.setattr(approvals, "resume", lambda *a, **k: started.append(a) or asyncio.sleep(0))
    monkeypatch.setattr(approvals, "_update_card", lambda rec, outcome: None)

    async def go():
        return approvals.answer("chat1", "s1", "allow")
    assert run(go()) is True and started == []
    assert approvals._load()["s1"]["status"] == "expired"


def test_chat_store_update_step(data):
    from core import chat_store
    c = chat_store.create_chat("t")
    chat_store.append(c["id"], "assistant", "hi", meta={"activity": {"steps": [{"id": "s1", "status": "waiting"}]}})
    assert chat_store.update_step(c["id"], "s1", status="done", outcome="allowed")
    st = chat_store.get_chat(c["id"])["messages"][-1]["meta"]["activity"]["steps"][0]
    assert st["status"] == "done" and st["outcome"] == "allowed"
    assert not chat_store.update_step(c["id"], "nope", status="x")


def test_turn_record_keeps_parked_card_open():
    from core import activity

    async def emit(e):
        pass
    t = activity.Turn("c1", emit)
    t.steps.append({"id": "a", "kind": "approval", "status": "waiting", "parked": True})
    t.steps.append({"id": "b", "kind": "tool", "status": "running"})
    rec = t.record()
    by = {s["id"]: s["status"] for s in rec["steps"]}
    assert by == {"a": "waiting", "b": "done"}


def test_sessions_isolated_and_steering(monkeypatch):
    import types
    from core import sessions, web_server
    from core.brain import CantoBrain
    b = CantoBrain.__new__(CantoBrain)
    b.conversation_history = [{"role": "system", "content": "S"}]
    b.model, b.memory, b.tool_definitions = "m/a", object(), []
    monkeypatch.setattr(CantoBrain, "reset_conversation",
                        lambda self: setattr(self, "conversation_history", [{"role": "system", "content": "S"}]))
    orch = types.SimpleNamespace(brain=b, uploaded_files=["main.txt"])
    monkeypatch.setattr(web_server, "_orchestrator", orch)
    monkeypatch.setattr(sessions, "_sessions", {})
    a, c = sessions.get("A", "A"), sessions.get("C", "C")
    a.brain.conversation_history.append({"role": "user", "content": "only in A"})
    assert len(c.brain.conversation_history) == 1 and len(b.conversation_history) == 1
    assert a.runner.uploaded_files == [] and orch.uploaded_files == ["main.txt"]
    b.model = "m/new"
    a.sync()
    assert a.brain.model == "m/new" and a.brain.memory is b.memory
    a.pinned_model = "m/pinned"
    a.sync()
    assert a.brain.model == "m/pinned"
    tok = sessions._current.set(a)
    try:
        sessions.steer(a, "use blue")
        assert sessions.steering_pending()
        got = sessions.take_steering()
        assert [g["text"] for g in got] == ["use blue"] and not sessions.steering_pending()
    finally:
        sessions._current.reset(tok)
    for i in range(sessions.MAX_SESSIONS + 3):
        sessions.get(f"x{i}", f"x{i}")
    assert len(sessions._sessions) <= sessions.MAX_SESSIONS + 1
