"""
CantoWork — the clock tools of Persistent mode (core/persistent.py)

  sleep        wait up to 12 h without using the model; ends early when the
               user writes, a waiting approval card is answered, or the user
               puts the task to sleep. Returns the wall time and why it woke.
  notify_user  a short message in the chat while the work goes on (the turn
               doesn't end). Repeats are dropped.

Both exist only while a Persistent turn runs (core/brain.py hides them
otherwise).
"""
from __future__ import annotations

import time

from skills.base_skill import BaseSkill, SkillResult


def _run():
    from core import persistent
    return persistent.current()


class SleepSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 12 * 3600 + 120.0        # the orchestrator's per-tool timeout

    @property
    def name(self) -> str:
        return "sleep"

    @property
    def description(self) -> str:
        return ("Persistent mode: pause for a while without doing anything, then carry on. Use it to wait between "
                "checks on something in progress (a build, a render, a reply, a deploy). The sleep ends early when "
                "the user sends a message. Returns how long it slept and why it woke.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "duration_ms": {"type": "integer",
                                "description": "How long to sleep in milliseconds, 1 to 43200000 (12 h). Active "
                                               "work: about 60000-180000; slower progress: longer."},
                "reason": {"type": "string",
                           "description": "Optional, a few words shown to the user: what you're waiting for."},
            }, "required": ["duration_ms"]},
        }}

    async def execute(self, duration_ms: int = 0, reason: str = "", progress_callback=None, **_) -> SkillResult:
        from core import persistent
        run = _run()
        if run is None:
            return SkillResult(success=False, data="", error="sleep is only available in Persistent mode.")
        try:
            ms = int(float(duration_ms))
        except (TypeError, ValueError):
            ms = 0
        if not 1 <= ms <= persistent.MAX_SLEEP_MS:
            return SkillResult(success=False, data="",
                               error=f"duration_ms must be between 1 and {persistent.MAX_SLEEP_MS}.")
        if progress_callback and reason:
            try:
                await progress_callback(f"Waiting: {str(reason)[:120]}")
            except Exception:
                pass
        t0 = time.time()
        why = await run.wait(ms / 1000.0)
        wall = time.time() - t0
        msg = {"time": "Sleep completed.",
               "message": "Sleep interrupted by a new message from the user (it follows below).",
               "approval": "Sleep interrupted: a waiting approval card was answered.",
               "stop": "Sleep interrupted: the user put this task to sleep. Wrap up now.",
               "deadline": "Sleep ended: the time limit for this task has been reached. Wrap up now."}[why]
        return SkillResult(success=True, data=f"Wall time: {wall:.1f} seconds\n{msg}",
                           metadata={"woke": why})


class NotifyUserSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 60.0

    @property
    def name(self) -> str:
        return "notify_user"

    @property
    def description(self) -> str:
        return ("Persistent mode: post a short message in the chat now and keep working (the turn doesn't end). "
                "For a real result, a blocker, or something the user should know before you finish. Use it "
                "sparingly; never to repeat something already said or to narrate routine progress.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "message": {"type": "string", "description": "The message, written for the user. Markdown is fine."},
            }, "required": ["message"]},
        }}

    async def execute(self, message: str = "", progress_callback=None, **_) -> SkillResult:
        run = _run()
        if run is None:
            return SkillResult(success=False, data="", error="notify_user is only available in Persistent mode.")
        text = str(message or "").strip()
        if not text:
            return SkillResult(success=False, data="", error="message is empty.")
        shown = await run.deliver(text, kind="update")
        if not shown:
            return SkillResult(success=True, data="Not sent: the user already has this (it repeats an earlier "
                                                  "message). Carry on.")
        return SkillResult(success=True, data="Sent to the user. Carry on with the work; don't repeat it in your "
                                              "next answer.")
