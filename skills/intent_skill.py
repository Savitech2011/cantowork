"""
CantoWork — standing_intent skill: "when X comes up, remind me Y" (core/intents.py)
"""
from __future__ import annotations

import asyncio

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult


class IntentSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "standing_intent"

    @property
    def description(self) -> str:
        return ("Standing reminders tied to a topic, person or word instead of a time: 'when Priya messages, "
                "remind me about her invoice', 'whenever we talk about the launch, mention the budget cap'. "
                "Checked against every new message (app and connected chats); when the trigger comes up you are "
                "told and pass it on. action='add' (trigger + reminder), 'list', or 'cancel' (id). For a reminder "
                "at a TIME use set_reminder instead.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["add", "list", "cancel"]},
                "trigger": {"type": "string", "description": "Words that must come up: a name, topic or phrase. "
                                                             "Put an exact phrase in double quotes."},
                "reminder": {"type": "string", "description": "What to remind the user of, or do, when it does."},
                "repeat": {"type": "boolean", "description": "Every time (true) or only the first time (false, "
                                                             "default)."},
                "id": {"type": "string", "description": "For cancel: the reminder's id from list."},
            }, "required": ["action"]},
        }}

    async def execute(self, action: str = "list", trigger: str = "", reminder: str = "", repeat: bool = False,
                      id: str = "", progress_callback=None, **_) -> SkillResult:
        from core import intents
        if not trust.is_owner():
            return SkillResult(success=False, data="", error="Only the owner can set or change standing reminders.")
        action = (action or "list").lower()
        if action == "list":
            return SkillResult(success=True, data=intents.describe(await asyncio.to_thread(intents.all_items)))
        if action == "cancel":
            hit = await asyncio.to_thread(intents.cancel, (id or "").strip())
            if not hit:
                return SkillResult(success=False, data="", error="No active standing reminder with that id. "
                                                                 "Use action='list' to see them.")
            return SkillResult(success=True, data=f"Cancelled: when \"{hit['trigger']}\" → {hit['reminder']}")
        if action == "add":
            if not trigger.strip() or not reminder.strip():
                return SkillResult(success=False, data="", error="add needs both a trigger and a reminder.")
            try:
                from core import activity
                turn = activity.current()
                item = await asyncio.to_thread(intents.add, trigger, reminder, bool(repeat),
                                               getattr(turn, "chat_id", "") or "")
            except ValueError as e:
                return SkillResult(success=False, data="", error=str(e))
            try:       # undoable from Run history (core/changes.py)
                from core import changes
                changes.record("standing_intent", "reminder", f"Standing reminder: when “{item['trigger']}” comes up",
                               item["reminder"], {"type": "intent_cancel", "id": item["id"]})
            except Exception:
                pass
            return SkillResult(success=True, data=(
                f"Saved (id {item['id']}). When a message mentions {', '.join(item['terms'])}, I'll bring up: "
                f"{item['reminder']}" + (" — every time." if item["repeat"] else " — once.")))
        return SkillResult(success=False, data="", error="action must be add, list or cancel.")
