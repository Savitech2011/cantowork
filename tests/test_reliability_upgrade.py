"""
Reliability tests for the Nov 2026 upgrade (run: .venv/Scripts/python.exe -m pytest tests/test_reliability_upgrade.py -q)

They drive CantoBrain's dispatch with a fake model provider, so cut-off
replies, models failing mid-stream, rate limits, empty replies, context
overflow and history compaction can be simulated without network calls.
"""
import asyncio
import json
import os
import sys
import types

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ── fake OpenAI-style objects ────────────────────────────────────────────
def _chunk(content=None, finish=None, tool=None):
    tc = None
    if tool:
        tc = [types.SimpleNamespace(index=tool.get("index", 0), id=tool.get("id"),
                                    function=types.SimpleNamespace(name=tool.get("name"),
                                                                   arguments=tool.get("args")))]
    delta = types.SimpleNamespace(content=content, tool_calls=tc)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish)])


class FakeStream:
    def __init__(self, chunks, fail_after=None):
        self.chunks, self.fail_after = chunks, fail_after

    def __aiter__(self):
        async def gen():
            for i, c in enumerate(self.chunks):
                if self.fail_after is not None and i == self.fail_after:
                    raise RuntimeError("connection reset mid-stream")
                yield c
        return gen()

    async def close(self):
        pass


def _full(content, finish="stop"):
    msg = types.SimpleNamespace(content=content, tool_calls=None)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason=finish)])


class RateLimit(Exception):
    status_code = 429


@pytest.fixture()
def brain(monkeypatch):
    from core import brain as brain_mod
    b = brain_mod.CantoBrain.__new__(brain_mod.CantoBrain)
    # minimal state (skip __init__: no keys, memory or prompt building needed)
    b.conversation_history = [{"role": "system", "content": "SYSTEM"}]
    b.tool_definitions = []
    b.effort = "medium"
    b._no_effort, b._dead_until, b._first_token_secs = set(), {}, {}
    b.model = "model-a"
    b._turn_model = None
    b.memory = types.SimpleNamespace(manager=None, add_fact=lambda *a: None, add_routine=lambda *a: None,
                                     set_user_name=lambda *a: None)
    monkeypatch.setattr(b, "_candidate_models", lambda: ["model-a", "model-b", "model-c"], raising=False)
    monkeypatch.setattr(b, "_hedge_for", lambda lead, secs: None, raising=False)

    async def no_wait(attempt, err):
        return False
    monkeypatch.setattr(b, "_wait_for_models", no_wait, raising=False)
    return b


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


# ── 1. a reply cut off by the output limit is continued ─────────────────
def test_cut_off_reply_is_continued(brain, monkeypatch):
    calls = []

    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        calls.append((model, stream, max_tokens))
        if stream:
            return FakeStream([_chunk("Here is the plan. Day 1: Colombo to Ella by train. Here"),
                               _chunk(None, "length")])
        assert "cut off" in messages[-1]["content"]
        return _full("'s Day 2: Little Adam's Peak and Nine Arches Bridge. Total: 58,000 LKR.")
    monkeypatch.setattr(brain, "_create_completion", fake)
    out = run(brain._dispatch(["model-a"]))
    assert out["content"].endswith("Total: 58,000 LKR.")
    assert "Here's Day 2" in out["content"]
    assert calls[1][0] == "model-a" and calls[1][1] is False


# ── 2. a model failing mid-stream falls back to the next one ────────────
def test_mid_stream_failure_falls_back(brain, monkeypatch):
    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        if model == "model-a":
            return FakeStream([_chunk("Partial ans"), _chunk("wer that"), _chunk("never ends")], fail_after=2)
        return FakeStream([_chunk("Complete answer from model B."), _chunk(None, "stop")])
    monkeypatch.setattr(brain, "_create_completion", fake)
    out = run(brain._dispatch(["model-a", "model-b"]))
    assert out["model"] == "model-b"
    assert out["content"] == "Complete answer from model B."


# ── 3. a rate-limited model is skipped and the task continues ───────────
def test_rate_limit_switches_model_and_keeps_history(brain, monkeypatch):
    brain.conversation_history += [{"role": "user", "content": "Research pet food in Sri Lanka"}]

    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        if model == "model-a":
            raise RateLimit("429 rate limit exceeded")
        assert messages[-1]["content"] == "Research pet food in Sri Lanka"   # same task, same context
        return FakeStream([_chunk("Findings…"), _chunk(None, "stop")])
    monkeypatch.setattr(brain, "_create_completion", fake)
    res = run(brain.continue_turn())
    assert res["type"] == "text" and res["content"] == "Findings…"
    assert brain.conversation_history[-1] == {"role": "assistant", "content": "Findings…"}


# ── 4. tool calls stream through continue_turn too, text before them is kept ─
def test_tool_call_after_tool_results(brain, monkeypatch):
    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        return FakeStream([_chunk("Let me check the page."),
                           _chunk(tool={"index": 0, "id": "c1", "name": "default_web_search", "args": '{"action": "vi'}),
                           _chunk(tool={"index": 0, "args": 'sit", "query": "https://x.com"}'}),
                           _chunk(None, "tool_calls")])
    monkeypatch.setattr(brain, "_create_completion", fake)
    res = run(brain.continue_turn())
    assert res["type"] == "tool_call"
    assert res["tool_calls"][0]["arguments"] == {"action": "visit", "query": "https://x.com"}
    assert brain.conversation_history[-1]["content"] == "Let me check the page."


# ── 5. an empty (thinking-only) reply gets a forced final answer, not a canned line ─
def test_empty_reply_forces_final_answer(brain, monkeypatch):
    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        if stream:
            return FakeStream([_chunk("<think>hmm</think>"), _chunk(None, "stop")])
        return _full("Here is the summary of what I found.")
    monkeypatch.setattr(brain, "_create_completion", fake)
    res = run(brain.continue_turn())
    assert res["content"] == "Here is the summary of what I found."


# ── 6. every model down: a clear message and model_failed is set ────────
def test_all_models_fail_reports_clearly(brain, monkeypatch):
    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        raise RateLimit("429 rate limit")
    monkeypatch.setattr(brain, "_create_completion", fake)
    brain.model_failed = False
    res = run(brain.continue_turn())
    assert brain.model_failed is True
    assert "rate-limited" in res["content"] or "quota" in res["content"]


# ── 7. context overflow compacts and retries ────────────────────────────
def test_context_overflow_compacts_and_retries(brain, monkeypatch):
    for i in range(80):
        brain.conversation_history.append({"role": "user", "content": f"message {i} " + "x" * 3000})
        brain.conversation_history.append({"role": "assistant", "content": f"answer {i}"})
    state = {"n": 0}

    class TooLong(Exception):
        status_code = 400

    async def fake(model, messages, stream, use_tools, max_tokens=2048, temperature=0.5):
        state["n"] += 1
        if sum(len(str(m.get("content"))) for m in messages) > 100_000:
            raise TooLong("This model's maximum context length is 131072 tokens")
        return FakeStream([_chunk("fits now"), _chunk(None, "stop")])
    monkeypatch.setattr(brain, "_create_completion", fake)
    brain._squeezed = False
    out = run(brain._dispatch(["model-a"]))
    assert out["content"] == "fits now"
    assert any(str(m.get("content", "")).startswith("--- EARLIER IN THIS CHAT") for m in brain.conversation_history)


# ── 8. compaction keeps the user's identity facts as a summary ──────────
def test_trim_history_summarises_instead_of_dropping(brain):
    brain.conversation_history.append({"role": "user", "content": "My name is Savin and I run a bakery called Crumbs."})
    brain.conversation_history.append({"role": "assistant", "content": "Nice to meet you, Savin!"})
    for i in range(70):
        brain.conversation_history.append({"role": "user", "content": f"question {i}"})
        brain.conversation_history.append({"role": "assistant", "tool_calls": [
            {"id": f"t{i}", "type": "function", "function": {"name": "default_web_search", "arguments": "{}"}}]})
        brain.conversation_history.append({"role": "tool", "tool_call_id": f"t{i}", "content": "result"})
        brain.conversation_history.append({"role": "assistant", "content": f"answer {i}"})
    brain.trim_history(max_messages=30)
    h = brain.conversation_history
    assert h[0]["content"] == "SYSTEM"
    assert "Crumbs" in h[1]["content"] and h[1]["content"].startswith("--- EARLIER IN THIS CHAT")
    assert h[2]["role"] == "user"                  # cut lands on a user turn: no orphan tool results
    assert len(h) <= 62


# ── 9. the pinned task note rides on every request ──────────────────────
def test_pinned_task_note_is_sent(brain, monkeypatch):
    seen = {}

    class FakeClient:
        base_url = "https://example"

        class chat:
            class completions:
                @staticmethod
                async def create(**kw):
                    seen["system"] = kw["messages"][0]["content"]
                    return _full("ok")
    monkeypatch.setattr(brain, "_get_client_and_model", lambda m=None: (FakeClient, "m"))
    monkeypatch.setattr(brain, "_effort_kwargs", lambda *a: {})
    brain.pinned_fn = lambda: "--- CURRENT TASK ---\nObjective: build the report"
    run(brain._create_completion("m", brain.conversation_history, stream=False, use_tools=False))
    assert seen["system"].startswith("SYSTEM") and "Objective: build the report" in seen["system"]


# ── 10. hidden (desktop) tools are not offered to the model ─────────────
def test_hidden_tools_are_filtered(brain, monkeypatch):
    seen = {}

    class FakeClient:
        base_url = "https://example"

        class chat:
            class completions:
                @staticmethod
                async def create(**kw):
                    seen["tools"] = [t["function"]["name"] for t in kw.get("tools", [])]
                    return _full("ok")
    brain.tool_definitions = [{"type": "function", "function": {"name": n}} for n in
                              ("default_web_search", "browser_use", "open_app")]
    brain.hidden_tools = {"browser_use", "open_app"}
    brain.pinned_fn = None
    monkeypatch.setattr(brain, "_get_client_and_model", lambda m=None: (FakeClient, "m"))
    monkeypatch.setattr(brain, "_effort_kwargs", lambda *a: {})
    run(brain._create_completion("m", brain.conversation_history, stream=False, use_tools=True))
    assert seen["tools"] == ["default_web_search"]


# ── 11. plugin detection: no more "connect Reply" / "connect GitHub" ────
def test_plugin_detection_false_positives():
    from core.plugins import plugin_manager as pm
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "plugins", "catalog.json")
    if os.path.exists(path):
        pm._catalog = json.load(open(path, encoding="utf-8"))["items"]
    assert pm.detect_apps("use the interactive ui to reply to me") == []
    assert pm.soft_request("Can you install a GitHub skill if I give you the URL?")
    assert pm.detect_apps("list my github issues") == [["github"]]
    assert not pm.soft_request("list my github issues")


# ── 12. router: interactive / capability / research / skills ────────────
def test_turn_router():
    from core import turn_router as r
    assert r.route("Hi", interactive=True) == ""
    t = r.route("Create a timetable that I can mark my progress in directly inside the CantoWork chat", interactive=True)
    assert "canto-ui" in t and "schedule" in t
    assert "question about what you can do" in r.route("Can you install a GitHub skill if I give you the URL?", True)
    assert "default_web_search" in r.route("Find the top 10 AI updates today")
    assert r.asked_for_ui("reply using the interactive UI")


# ── 13. canto-ui validation + timetable text fallback ───────────────────
def test_canto_ui_problems_and_schedule():
    from core import canto_ui
    good = '```canto-ui\n{"type":"schedule","days":[{"day":"Mon","items":[{"time":"9:00","text":"Maths"}]}]}\n```'
    assert canto_ui.problems(good) == []
    assert canto_ui.problems('```canto-ui\n{"type":"chart",') != []
    assert "9:00 Maths" in canto_ui.to_text(good)


# ── 14. task journal: objective, plan and resume ────────────────────────
def test_task_journal_roundtrip(tmp_path, monkeypatch):
    from core import task_journal as tj
    monkeypatch.setattr(tj, "_dir", lambda: str(tmp_path))
    tj._cache.clear()
    tj.begin("c1", "Build a 10-page market report on Sri Lankan pet food")
    tj.set_plan("c1", [{"text": "Research", "status": "done"}, {"text": "Write report", "status": "in_progress"}])
    for i in range(6):
        tj.step("c1", "default_web_search", True, f"query {i}")
    assert tj.open_steps("c1") == ["Write report"]
    assert tj.recover_interrupted() == ["c1"]            # app "crashed" while running
    tj._cache.clear()
    st = tj.begin("c1", "Continue the interrupted task")
    assert st["objective"].startswith("Build a 10-page") and st["resumed"] == 1
    note = tj.pinned_note("c1")
    assert "being resumed" in note and "[>] Write report" in note
    tj.finish("c1", "done")
    assert tj.load("c1")["status"] == "paused"           # plan still open, so not "done"


# ── 15. one gate: automations wait for a running chat turn ──────────────
def test_turn_gate_serialises_and_is_reentrant():
    from core.turn_gate import TurnGate
    g = TurnGate()
    order = []

    async def chat():
        async with g:
            order.append("chat-start")
            async with g.using("nested"):          # re-entrant for the same task
                await asyncio.sleep(0.05)
            order.append("chat-end")

    async def automation():
        await asyncio.sleep(0.01)
        async with g.using("automation"):
            order.append("automation")

    async def main():
        await asyncio.gather(chat(), automation())
    asyncio.run(main())
    assert order == ["chat-start", "chat-end", "automation"]


# ── 16. reading a page with browser_use is served by web search ────────
def test_read_only_browse_detection():
    from core.orchestrator import _read_only_browse, DESKTOP_TOOLS
    assert _read_only_browse({"task": "Go to https://aiedgeinsights.com/ai-news and extract the top AI news headlines"})
    assert not _read_only_browse({"task": "Go to https://bank.com, log in and download my statement"})
    assert "browser_use" in DESKTOP_TOOLS


def test_cron_desktop_intent():
    from core.cron_manager import _wants_desktop
    assert not _wants_desktop("Find the top 10 most significant AI news and updates published today")
    assert _wants_desktop("Open Spotify and play my focus playlist")


# ── 17. unattended runs can't open desktop windows; page reads skip the browser ─
def test_unattended_guard_and_visit_redirect(monkeypatch):
    from core import orchestrator as O
    from skills.base_skill import SkillResult
    calls = []

    class FakeSkill:
        def __init__(self, name):
            self.name = name
            self.timeout = 5

        def get_tool_definition(self):
            return {"type": "function", "function": {"name": self.name, "parameters": {"properties": {}}}}

        async def execute(self, progress_callback=None, **kw):
            calls.append((self.name, kw))
            return SkillResult(success=True, data="PAGE TEXT " * 100)

    orch = O.CantoOrchestrator.__new__(O.CantoOrchestrator)
    orch.skills = {"browser_use": FakeSkill("browser_use"), "default_web_search": FakeSkill("default_web_search")}

    async def no_gate(name, args):
        return None
    import core.permissions as perms
    monkeypatch.setattr(perms, "gate", no_gate)

    orch._unattended = True
    r = asyncio.run(orch._execute_skill("browser_use", {"task": "open https://x.com and click login"}))
    assert not r.success and "default_web_search" in r.error and calls == []

    orch._unattended = False
    r = asyncio.run(orch._execute_skill("browser_use", {"task": "Go to https://news.site/ai and extract the headlines"}))
    assert r.success and calls == [("default_web_search", {"action": "visit", "query": "https://news.site/ai"})]
