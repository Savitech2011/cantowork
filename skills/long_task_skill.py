"""
CantoWork — prepare_long_task skill

The agent calls this once at the start of a task it expects to run a long
time (many steps, several minutes or more, work meant to finish while the
user is away). Two things happen:

  1. Notifications — if desktop notifications are off (in CantoWork or in
     Windows itself), a suggestion card appears in the chat with a one-click
     fix. It never waits: the task carries on whether or not they answer.
  2. Full access — if it's off, the user is asked (a question card) whether
     to turn it on, so the run won't stop for approval cards halfway through.
     A yes switches it on right away (core/permissions.py). No answer within
     a few minutes counts as "keep asking", and the task carries on.
"""

from __future__ import annotations

import asyncio

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

ANSWER_WAIT = 5 * 60
_YES = "Turn on Full access"
_NO = "Keep asking me"
_asked: set[str] = set()          # chats already asked this session


class LongTaskSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = ANSWER_WAIT + 60.0

    @property
    def name(self) -> str:
        return "prepare_long_task"

    @property
    def description(self) -> str:
        return "Get ready for a long task: offer notifications and Full access"

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name,
            "description": (
                "Call this ONCE, before starting, when the user's task will clearly take a long time: many steps, "
                "roughly 5+ minutes of work, a big build / research / batch job, or anything they want done while "
                "they're away or asleep. It suggests turning on desktop notifications (without waiting) and, if "
                "Full access is off, asks the user whether to turn it on so the task doesn't stop halfway to ask "
                "permission for things like sending a message or running a command. Don't call it for quick "
                "tasks, and never more than once per task."),
            "parameters": {"type": "object", "properties": {
                "task_summary": {"type": "string", "description": "A few words on what the long task is."},
                "expected_minutes": {"type": "integer", "description": "Rough estimate of how long it will take."},
            }, "required": ["task_summary"]},
        }}

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        from core import activity, desktop_notify, permissions
        turn = activity.current()
        if turn is None or not getattr(turn, "chat_id", ""):
            return SkillResult(success=True, data="Nothing to set up here. Go ahead with the task.")
        notes = []

        # 1 · notifications: a suggestion, never a wait
        app_on = desktop_notify.enabled()
        win_on = desktop_notify.windows_allows()
        if not app_on or win_on is False:
            need = "both" if (not app_on and win_on is False) else ("app" if not app_on else "windows")
            turn.add({"kind": "suggest", "topic": "notify", "status": "done", "icon": "bell", "need": need,
                      "label": "Get notified when this is done",
                      "reason": ("This will take a while. Turn on notifications and Windows will tell you when "
                                 "CantoWork finishes or needs you, even if you're in another app.")})
            notes.append("Suggested turning on desktop notifications (the user may ignore it; don't wait).")

        # 2 · Full access: ask once per chat
        summary = str(kwargs.get("task_summary") or "this task").strip()[:120]
        if permissions.full_access():
            notes.append("Full access is already on: sensitive steps won't stop for approval.")
        elif getattr(turn, "remote", ""):
            notes.append("Full access is off, so sensitive steps will wait for approval in the CantoWork app. "
                         "Mention in your reply that they can turn on Full access in Settings › General.")
        elif turn.chat_id in _asked:
            notes.append("Full access is off (the user already chose this). Sensitive steps will ask for approval.")
        else:
            _asked.add(turn.chat_id)
            on = await self._ask(turn, summary, kwargs.get("expected_minutes"))
            if on:
                permissions.set_full_access(True)
                notes.append("The user turned on Full access: carry on without stopping for approvals.")
            else:
                notes.append("The user kept Full access off: sensitive steps (sending, posting, running commands, "
                             "deleting) will show an approval card. Batch them where you can.")
        return SkillResult(success=True, data=" ".join(notes) + " Now start the task.")

    async def _ask(self, turn, summary: str, minutes) -> bool:
        try:
            mins = int(minutes or 0)
        except (TypeError, ValueError):
            mins = 0
        how_long = f" (about {mins} minutes)" if mins >= 5 else ""
        q = {"id": "q1", "header": "Full access",
             "question": (f"“{summary}” looks like a long job{how_long}. Right now I stop and ask before sending "
                          "messages, running commands or deleting files, so I could end up waiting on you halfway "
                          "through. Turn on Full access so I can finish on my own?"),
             "options": [
                 {"label": _YES, "description": "I won't stop to ask. You can turn it off any time in Settings › General."},
                 {"label": _NO, "description": "I'll pause for your OK on each sensitive step."}],
             "multi_select": False, "allow_other": False, "placeholder": ""}
        step, answer = turn.ask({"kind": "question", "label": "Turn on Full access for this task?", "icon": "help",
                                 "title": "Before I start", "questions": [q]})
        try:
            value = await asyncio.wait_for(answer, timeout=ANSWER_WAIT)
        except asyncio.TimeoutError:
            value = {"skipped": True}
        except asyncio.CancelledError:
            turn.update(step["id"], status="error", outcome="stopped")
            raise
        value = value if isinstance(value, dict) else {"skipped": True}
        picked = ((value.get("answers") or {}).get("q1") or {}).get("selected") or []
        turn.update(step["id"], status="done", answer=value,
                    outcome="skipped" if value.get("skipped") else "answered")
        return _YES in picked
