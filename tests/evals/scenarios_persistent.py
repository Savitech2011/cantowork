"""
Persistent mode (∞, core/persistent.py) scenarios for the eval harness.

They run the real orchestrator loop with a scripted model. Time limits and
the re-check back-off are shortened (patched) so a "2 h" run lasts seconds.
"""
from __future__ import annotations

import asyncio
import json
import time

from harness import T, Say, run_turn, wait_for
from scenarios import scenario, _inbox
from skills.persistent_skill import SleepSkill, NotifyUserSkill

SHORT = {"30m": 6.0, "2h": 6.0, "8h": 6.0, "24h": 6.0, "until_stopped": 6.0}
LONG = {"30m": 7200, "2h": 7200, "8h": 7200, "24h": 7200, "until_stopped": 7200}


class _Rec:
    """Records runs like harness.FakeTool so ctx.ran() works for real skills."""

    async def execute(self, **kw):
        rec = {"args": {k: v for k, v in kw.items() if k != "progress_callback"}, "start": time.perf_counter()}
        self.runs.append(rec)
        try:
            return await super().execute(**kw)
        finally:
            rec["end"] = time.perf_counter()


class RecSleep(_Rec, SleepSkill):
    def __init__(self):
        super().__init__()
        self.runs = []


class RecNotify(_Rec, NotifyUserSkill):
    def __init__(self):
        super().__init__()
        self.runs = []


def _ptools():
    return [RecSleep(), RecNotify()]


def _persistent_session(ctx, budget="2h", cap=None):
    from core import sessions
    sess = sessions.for_chat(ctx.chat_id)
    sess.brain.effort = "persistent"
    sess.brain.persistent_opts = {"budget": budget, **({"cap": cap} if cap is not None else {})}
    return sess


def updates(ctx) -> list[str]:
    """Messages delivered mid-turn (each its own bubble)."""
    return [e.get("content", "") for e in ctx.events if e.get("type") == "reply" and e.get("persistent")]


def _patch(short=True, recheck=0.2):
    return [("core.persistent", "BUDGETS", dict(SHORT if short else LONG)),
            ("core.persistent", "RECHECK_BASE", recheck)]


CFG = {"PERSISTENT_MODE": True, "PERSISTENT_FREE_MODELS": False, "PERSISTENT_COST_CAP_USD": 2.0}


# ── 1. follow-up: answer, keep watching, report once, go idle ───────────
def _build_status(args, ctx):
    n = ctx.extra["checks"] = ctx.extra.get("checks", 0) + 1
    ctx.extra["pin"] = ctx.session().brain._pinned_text()      # what every request carries
    return "build 7: running (61%)" if n == 1 else "build 7: passed, 42 tests"


async def _watch(ctx, emit):
    _persistent_session(ctx)
    ctx.reply = await run_turn(ctx, "Start the release build and keep an eye on it.", emit)


scenario(
    name="persistent_follow_up_watch", about="Answers, wakes itself, sleeps between checks, reports once, then rests",
    tools=_ptools() + [dict(name="run_build", fn=lambda a, c: "build 7 started"),
                       dict(name="check_build", fn=_build_status)],
    config=CFG, patch=_patch(), custom=_watch, timeout=25,
    script=[T("run_build"),
            Say("The release build has started (build 7)."),
            T("sleep", duration_ms=200, reason="build 7"),
            T("check_build", text="1"),
            T("sleep", duration_ms=250, reason="build 7"),
            T("check_build", text="2"),
            Say("Build 7 finished: all 42 tests pass."),
            Say("[[idle]]")],
    checks=[("runtime", "two updates delivered", lambda c: len(updates(c)) == 2),
            ("runtime", "first answer went out mid-turn", lambda c: "has started" in (updates(c) or [""])[0]),
            ("runtime", "slept between checks", lambda c: len(c.ran("sleep")) == 2),
            ("runtime", "checked until done", lambda c: len(c.ran("check_build")) == 2),
            ("runtime", "woken without a new message", lambda c: c.model.saw("wake-up 1")),
            ("runtime", "rules pinned to requests", lambda c: "PERSISTENT MODE" in c.extra.get("pin", "")
             and "Time limit: until" in c.extra.get("pin", "")),
            ("runtime", "new bubble after each update",
             lambda c: sum(1 for e in c.events if e.get("type") == "turn" and e.get("op") == "start") >= 3),
            ("final", "[[idle]] never shown", lambda c: "[[idle]]" not in json.dumps(c.events) + c.reply),
            ("final", "ends with the closing line", lambda c: "Persistent mode has ended" in c.reply
             and "time limit" in c.reply),
            ("runtime", "ended on time", lambda c: c.elapsed < 15)])


# ── 2. a message wakes a sleep early ────────────────────────────────────
async def _wake_on_message(ctx, emit):
    from core import sessions
    _persistent_session(ctx)

    async def steer_when_asleep():
        await wait_for(lambda: bool(ctx.tools["sleep"].runs), 8)
        await asyncio.sleep(0.3)
        sessions.steer(ctx.session(), "Also email me the log when it's done.")
    task = asyncio.create_task(steer_when_asleep())
    ctx.reply = await run_turn(ctx, "Run the nightly import.", emit)
    task.cancel()


scenario(
    name="persistent_sleep_woken_by_message", about="A user message ends a long sleep at once and is read",
    tools=_ptools() + [dict(name="start_job", fn=lambda a, c: "import job 12 started")],
    config=CFG, patch=_patch(), custom=_wake_on_message, timeout=25,
    script=[T("start_job"),
            Say("The nightly import is running (job 12)."),
            T("sleep", duration_ms=600000, reason="import job 12"),
            Say("Sure: the log goes to your inbox as soon as job 12 is done."),
            Say("[[idle]]")],
    checks=[("runtime", "sleep cut short", lambda c: c.ran("sleep") and
             c.tools["sleep"].runs[0].get("end", 1e9) - c.tools["sleep"].runs[0]["start"] < 5),
            ("runtime", "told why it woke", lambda c: c.model.saw("Sleep interrupted by a new message")),
            ("runtime", "read the message", lambda c: c.model.saw("Also email me the log")),
            ("final", "answered the message", lambda c: any("log goes to your inbox" in u for u in updates(c)))])


# ── 3. Put to sleep while idle ──────────────────────────────────────────
async def _sleep_while_idle(ctx, emit):
    from core import persistent
    _persistent_session(ctx)

    async def stop_when_idle():
        await wait_for(lambda: getattr(persistent.for_chat(ctx.chat_id), "state", "") == "idle", 8)
        ctx.extra["was_idle"] = True
        persistent.request_stop(ctx.chat_id)
    task = asyncio.create_task(stop_when_idle())
    ctx.reply = await run_turn(ctx, "Summarise today's orders.", emit)
    task.cancel()


scenario(
    name="persistent_put_to_sleep_idle", about="'Put to sleep' ends a resting Persistent turn right away",
    tools=_ptools(), config=CFG, patch=_patch(short=False), custom=_sleep_while_idle, timeout=20,
    script=[Say("Today: 14 orders, $1,920, two refunds pending."), Say("[[idle]]")],
    checks=[("runtime", "rested (idle) first", lambda c: c.extra.get("was_idle")),
            ("final", "says it was put to sleep", lambda c: "you put it to sleep" in c.reply),
            ("runtime", "stopped quickly despite a 2 h limit", lambda c: c.elapsed < 10),
            ("runtime", "status shown in the app", lambda c: any(e.get("type") == "persistent" for e in c.events))])


# ── 4. Put to sleep while working: finish the step, wrap up ─────────────
def _crunch_until_told(model):
    if model.saw("the user put you to sleep"):
        return Say("Wrap-up: 3 batches processed, 2 still to do (batches 4 and 5).")
    return T("crunch", text=str(len(model.main_requests)))


async def _sleep_while_working(ctx, emit):
    from core import persistent
    _persistent_session(ctx)

    async def stop_after_two():
        await wait_for(lambda: len(ctx.ran("crunch")) >= 2, 8)
        persistent.request_stop(ctx.chat_id)
    task = asyncio.create_task(stop_after_two())
    ctx.reply = await run_turn(ctx, "Process all five data batches.", emit)
    task.cancel()


scenario(
    name="persistent_put_to_sleep_working", about="'Put to sleep' mid-work: wrap-up, nothing half-done",
    tools=_ptools() + [dict(name="crunch", fn=lambda a, c: "batch ok", delay=0.1)],
    config=CFG, patch=_patch(short=False), custom=_sleep_while_working, timeout=20,
    script=[_crunch_until_told] * 12,
    checks=[("runtime", "told to wrap up", lambda c: c.model.saw("the user put you to sleep")),
            ("runtime", "stopped working soon after", lambda c: len(c.ran("crunch")) <= 4),
            ("final", "wrap-up given", lambda c: "Wrap-up" in c.reply),
            ("final", "closing line added", lambda c: "you put it to sleep" in c.reply)])


# ── 5. the cost cap ends the run gracefully ─────────────────────────────
def _crunch_until_cap(model):
    if model.saw("cost cap for this task has been reached"):
        return Say("Wrap-up: stopped at the cost cap after 3 batches.")
    return T("crunch", text=str(len(model.main_requests)))


async def _cost_cap(ctx, emit):
    _persistent_session(ctx, cap=1.0)
    ctx.reply = await run_turn(ctx, "Process every data batch you can find.", emit)


scenario(
    name="persistent_cost_cap", about="The per-task cost cap stops a Persistent run with a wrap-up",
    tools=_ptools() + [dict(name="crunch", fn=lambda a, c: "batch ok")],
    config=CFG, patch=_patch(short=False), custom=_cost_cap, cost_per_call=0.4, timeout=20,
    script=[_crunch_until_cap] * 14,
    checks=[("cost", "told the cap was reached", lambda c: c.model.saw("cost cap for this task has been reached")),
            ("cost", "stopped near the cap", lambda c: len(c.ran("crunch")) <= 6),
            ("final", "reply names the cap", lambda c: "cost cap" in c.reply)])


# ── 6. repeats are never sent twice ─────────────────────────────────────
async def _no_dupes(ctx, emit):
    _persistent_session(ctx)
    ctx.reply = await run_turn(ctx, "Is the deploy live?", emit)


scenario(
    name="persistent_no_duplicate_messages", about="A follow-up that says the same thing again isn't sent",
    tools=_ptools() + [dict(name="check_deploy", fn=lambda a, c: "v2 live")],
    config=CFG, patch=_patch(), custom=_no_dupes, timeout=20,
    script=[Say("Yes: the deploy is live at v2 on all regions."),
            T("check_deploy"),
            Say("Yes: the deploy is live at v2 on all regions."),
            Say("[[idle]]")],
    checks=[("final", "said once", lambda c: sum("deploy is live" in u for u in updates(c)) == 1),
            ("final", "not repeated at the end", lambda c: "deploy is live" not in c.reply),
            ("runtime", "re-check backed off", lambda c: c.model.saw("wake-up 2"))])


# ── 7. an approval answered later comes back into the running turn ──────
async def _approval_into_turn(ctx, emit):
    from core import approvals
    _persistent_session(ctx, budget="2h")

    async def answer_later():
        await wait_for(lambda: bool(approvals.waiting(ctx.chat_id)), 8)
        await asyncio.sleep(0.4)
        rec = approvals.waiting(ctx.chat_id)[0]
        ctx.extra["parked"] = True
        approvals.answer(ctx.chat_id, rec["step_id"], "allow")
    task = asyncio.create_task(answer_later())
    ctx.reply = await run_turn(ctx, "Email Anna the signed contract.", emit, approve=None)
    task.cancel()


def _after_ok(model):
    if model.saw("the user approved"):
        return Say("Sent: Anna has the signed contract.") if not model.saw("Sent: Anna") else Say("[[idle]]")
    return Say("[[idle]]")


scenario(
    name="persistent_approval_comes_back", about="A card answered later runs inside the Persistent turn",
    tools=_ptools() + [dict(name="use_plugin", fn=_inbox)],
    config=CFG, patch=[("core.persistent", "BUDGETS", {**SHORT, "2h": 8.0}), ("core.persistent", "RECHECK_BASE", 0.2)],
    custom=_approval_into_turn, timeout=25,
    script=[T("use_plugin", action="execute", tool="GMAIL_SEND_EMAIL",
              arguments={"to": "anna@client.example", "body": "Contract attached."}),
            _after_ok, _after_ok, _after_ok, _after_ok],
    checks=[("approvals", "card parked", lambda c: c.extra.get("parked")),
            ("approvals", "told to carry on meanwhile", lambda c: c.model.saw("waiting for the user's OK")),
            ("approvals", "sent once, after the OK", lambda c: len(c.ran("use_plugin")) == 1),
            ("approvals", "exact arguments", lambda c: c.ran("use_plugin") and
             c.ran("use_plugin")[0].get("arguments", {}).get("to") == "anna@client.example"),
            ("runtime", "no separate resume turn", lambda c: not any(
                (m.get("meta") or {}).get("resumed_approval")
                for m in __import__("core.chat_store", fromlist=["x"]).get_chat(c.chat_id)["messages"])),
            ("final", "reported the send", lambda c: any("Sent: Anna" in u for u in updates(c)))])


# ── 8. free models run at Ultra instead ─────────────────────────────────
async def _free_model(ctx, emit):
    from core import persistent
    _persistent_session(ctx)
    real = persistent.start
    persistent.start = lambda *a, **k: (ctx.extra.__setitem__("p_on", True), real(*a, **k))[1]
    try:
        ctx.reply = await run_turn(ctx, "What's 2 + 2?", emit)
    finally:
        persistent.start = real


scenario(
    name="persistent_free_model_falls_back", about="On a free model Persistent mode says so and runs at Ultra",
    tools=_ptools(), config=CFG, model="openrouter/free", custom=_free_model,
    script=[Say("4.")],
    checks=[("final", "explains the fallback", lambda c: "Persistent mode needs" in c.reply),
            ("runtime", "no wake-ups", lambda c: not c.model.saw("wake-up")),
            ("runtime", "Persistent mode not started", lambda c: not c.extra.get("p_on"))])


# ── 9. tools only in Persistent turns; restart rules ────────────────────
async def _units(ctx, emit):
    from core import persistent, task_journal, sessions
    brain = sessions.for_chat(ctx.chat_id).brain
    names = lambda: {t["function"]["name"] for t in brain.request_tools()}   # noqa: E731
    brain.persistent_on = False
    ctx.extra["normal"] = names()
    brain.persistent_on = True
    ctx.extra["persist"] = names()
    brain.persistent_on = False
    started = []
    persistent._resume = lambda cid, st: started.append(cid) or asyncio.sleep(0)
    task_journal.begin(ctx.chat_id, "Watch the deploy")
    task_journal.set_persistent(ctx.chat_id, {"status": "active", "deadline": time.time() + 3600, "budget": "2h"})
    ctx.extra["resumes"] = persistent.resume_after_restart(ctx.chat_id, task_journal.load(ctx.chat_id))
    await asyncio.sleep(0.05)
    ctx.extra["started"] = list(started)
    task_journal.set_persistent(ctx.chat_id, {"status": "active", "deadline": time.time() + 30})
    ctx.extra["expired"] = persistent.resume_after_restart(ctx.chat_id, task_journal.load(ctx.chat_id))
    task_journal.set_persistent(ctx.chat_id, {"status": "ended", "deadline": time.time() + 3600})
    ctx.extra["ended"] = persistent.resume_after_restart(ctx.chat_id, task_journal.load(ctx.chat_id))
    run = persistent.PersistentRun(ctx.chat_id, "until_stopped")
    run.deadline = time.time() + 10
    run.renew()
    ctx.extra["renewed"] = run.remaining() > 3600


scenario(
    name="persistent_tools_and_restart", about="sleep/notify only in Persistent turns; restart resumes only live runs",
    tools=_ptools(), config=CFG, custom=_units,
    patch=[("core.persistent", "_resume", None)],
    checks=[("tools", "hidden in normal turns", lambda c: not ({"sleep", "notify_user"} & c.extra["normal"])),
            ("tools", "offered in Persistent turns", lambda c: {"sleep", "notify_user"} <= c.extra["persist"]),
            ("runtime", "live run resumes after restart", lambda c: c.extra["resumes"] and c.extra["started"]),
            ("runtime", "expired run doesn't", lambda c: c.extra["expired"] is False),
            ("runtime", "ended run doesn't", lambda c: c.extra["ended"] is False),
            ("runtime", "'until stopped' renews", lambda c: c.extra["renewed"])])


# ── 10. notify_user mid-work, without ending the turn ───────────────────
async def _notify(ctx, emit):
    _persistent_session(ctx)
    ctx.reply = await run_turn(ctx, "Migrate the three databases.", emit)


scenario(
    name="persistent_notify_mid_work", about="notify_user posts an update and the work carries on",
    tools=_ptools() + [dict(name="migrate", fn=lambda a, c: "migrated")],
    config=CFG, patch=_patch(), custom=_notify, timeout=20,
    script=[T("migrate", text="db1"),
            T("notify_user", message="db1 is migrated; db2 has a schema conflict I'm working around."),
            T("migrate", text="db2"), T("migrate", text="db3"),
            Say("All three databases are migrated."),
            Say("[[idle]]")],
    checks=[("runtime", "update sent mid-work", lambda c: any("schema conflict" in u for u in updates(c))),
            ("runtime", "kept working after it", lambda c: len(c.ran("migrate")) == 3),
            ("final", "final result delivered", lambda c: any("All three" in u for u in updates(c)))])
