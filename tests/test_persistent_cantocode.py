"""
Persistent mode (core/persistent.py) inside CantoCode's own agent loop
(core/cantocode/agent.py): the loop doesn't end at the answer, sleeps on
`sleep`, wakes for a queued message, drops "[[idle]]" from the message and
ends at the time limit. Model and tools are stubbed.

    .venv/Scripts/python.exe -m pytest -q tests/test_persistent_cantocode.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import persistent  # noqa: E402
from core.cantocode import agent as cc_agent  # noqa: E402


class _CC:
    def __init__(self):
        self.queued: dict = {}
        self.turns: dict = {}
        self.events: list = []

    async def broadcast(self, ev):
        self.events.append(ev)

    def _save(self, th):
        pass

    async def notice(self, th, text):
        pass


def _res(text="", calls=None):
    r = cc_agent.StreamResult()
    r.text, r.finish = text, ("tool_calls" if calls else "stop")
    r.calls = {i: {"id": f"c{i}", "name": c[0], "args": json.dumps(c[1])} for i, c in enumerate(calls or [])}
    return r


def _loop(script, cc, effort="persistent"):
    lp = cc_agent.AgentLoop.__new__(cc_agent.AgentLoop)
    lp.cc, lp.model, lp.mode = cc, "paid/model-x", "build"
    lp.th = {"id": "t1", "history": [], "directory": ROOT, "persistent_opts": {"budget": "2h", "cap": 0}}
    lp.msg = {"id": "m1", "parts": []}
    lp.turn = {"effort": effort, "tokens": 0}
    lp.prun, lp._steps_at_wake, lp.goal_finished = None, 0, False
    lp._keep_going = lp._keep_going_total = lp._preview_rounds = 0
    lp._background_notes = lambda: None

    async def no_compact(force=False):
        return None
    lp._maybe_compact = no_compact
    lp._tool_schemas = lambda: []
    lp._keep_working = lambda res: False

    async def no_hooks():
        return False
    lp._stop_hooks = no_hooks
    lp.asked = []

    async def ask(tools):
        lp.asked.append([dict(m) for m in lp.th["history"]])
        step = script.pop(0) if script else _res("[[idle]]")
        if callable(step):
            step = step(lp)
        if step.text:
            lp.msg["parts"].append({"type": "text", "text": step.text})
        return step
    lp._ask_model = ask
    lp.ran = []

    async def run_calls(calls):
        out = []
        for c in calls:
            lp.ran.append(c["name"])
            if c["name"] == "sleep":
                ok, text, _ = await lp._loop_tool("sleep", json.loads(c["args"]), {})
                out.append(text)
            else:
                out.append(f"{c['name']} ok")
        return out
    lp._run_calls = run_calls
    return lp


def _run(coro, timeout=20):
    return asyncio.run(asyncio.wait_for(coro, timeout))


def test_cantocode_persistent_follow_up_and_idle(monkeypatch):
    monkeypatch.setattr(persistent, "BUDGETS", {k: 2.5 for k in persistent.BUDGETS})
    monkeypatch.setattr(persistent, "eligible", lambda m: True)
    cc = _CC()
    script = [_res("", [("run_command", {"command": "npm run build"})]),
              _res("Build started."),
              _res("", [("sleep", {"duration_ms": 200})]),
              _res("Build passed."),
              _res("[[idle]]")]
    lp = _loop(script, cc)
    t0 = time.time()
    _run(lp.run())
    assert lp.ran == ["run_command", "sleep"]
    hist = " ".join(str(m.get("content")) for m in lp.th["history"])
    assert "wake-up 1" in hist and "wake-up 2" in hist
    assert not any(p.get("text") == "[[idle]]" for p in lp.msg["parts"])          # idle marker removed
    assert any(e.get("type") == "persistent" for e in cc.events)
    assert lp.th["persistent_state"]["status"] == "ended"
    assert time.time() - t0 < 10
    assert persistent.for_chat("cc:t1") is None


def test_cantocode_persistent_wakes_for_queued_message(monkeypatch):
    monkeypatch.setattr(persistent, "BUDGETS", {k: 30.0 for k in persistent.BUDGETS})
    monkeypatch.setattr(persistent, "eligible", lambda m: True)
    cc = _CC()

    def stop_after_answer(lp):
        persistent.request_stop("cc:t1")
        return _res("Done: the tests are fixed too.")
    script = [_res("Here is the fix."), _res("[[idle]]"), stop_after_answer]
    lp = _loop(script, cc)

    async def go():
        async def later():
            await asyncio.sleep(0.6)
            cc.queued["t1"] = [("Also fix the tests", "build")]
            persistent.poke("cc:t1")
        asyncio.get_running_loop().create_task(later())
        await lp.run()
    t0 = time.time()
    _run(go())
    hist = " ".join(str(m.get("content")) for m in lp.th["history"])
    assert "Also fix the tests" in hist                  # the queued message was read by the running turn
    assert "t1" not in cc.queued                         # …and taken out of the queue
    assert time.time() - t0 < 10                         # woke early, then put to sleep


def test_cantocode_normal_effort_unchanged(monkeypatch):
    cc = _CC()
    lp = _loop([_res("All done.")], cc, effort="high")
    _run(lp.run())
    assert lp.prun is None and len(lp.asked) == 1
    assert "persistent_state" not in lp.th
