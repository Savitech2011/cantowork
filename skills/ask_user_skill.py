"""
CantoWork — ask_user skill

The agent asks the user something mid-task and waits for the answer. In the
app the question appears as a card over the prompt box: options to click
(one or several), a field for their own answer, and Skip. The task pauses
until they answer — there is no time limit; Stop ends the turn.

Chats from other apps (WhatsApp, Discord, Telegram) can't show cards, so
there the agent is told to ask in its reply instead.
"""

from __future__ import annotations

import asyncio
import copy

from core.engine.questions import ASK_USER_SCHEMA, answers_text, normalize_questions
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)


class AskUserSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 7 * 24 * 3600.0     # the turn waits for the user, however long

    @property
    def name(self) -> str:
        return "ask_user"

    @property
    def description(self) -> str:
        return "Ask the user a question with clickable answers and wait for their reply"

    def get_tool_definition(self) -> dict:
        return copy.deepcopy(ASK_USER_SCHEMA)

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        from core import activity
        questions = normalize_questions(kwargs)
        if not questions:
            return SkillResult(success=False, data="", error="ask_user needs at least one question.")
        title = str(kwargs.get("title") or "").strip()[:80]
        turn = activity.current()
        remote = getattr(turn, "remote", "")       # the user is on WhatsApp / Discord / Telegram
        if remote:
            return SkillResult(success=True, data=(
                f"The user is talking to you from {remote}, which can't show question cards. Ask in your "
                "reply instead — list the options as a short numbered list — and stop until they answer."))
        if turn is None or not turn.chat_id:
            # No app chat to show a card in (voice, WhatsApp, Discord …)
            q = questions[0]
            opts = [{"value": o["label"], "label": o["label"], "desc": o["description"]} for o in q["options"]]
            try:
                from core import web_server
                if opts and len(questions) == 1 and web_server.has_hud_clients():
                    picked = await web_server.request_choice(q["question"], opts, default="", timeout=600)
                    if picked:
                        return SkillResult(success=True, data=answers_text(
                            questions, {"answers": {q["id"]: {"selected": [picked], "text": ""}}}))
            except Exception as e:
                log.debug("choice popup unavailable: %s", e)
            return SkillResult(success=True, data=(
                "There's no CantoWork app window to show a question card in. Ask the user in your reply "
                "instead — list the options as a short numbered list — and stop until they answer."))

        step, answer = turn.ask({"kind": "question", "label": title or questions[0]["question"][:90],
                                 "icon": "help", "title": title, "questions": questions})
        try:
            value = await answer
        except asyncio.CancelledError:
            turn.update(step["id"], status="error", outcome="stopped")
            raise
        value = value if isinstance(value, dict) else ({"skipped": True} if value in (None, "skip", "dismiss")
                                                      else {"answers": {questions[0]["id"]: {"selected": [str(value)],
                                                                                              "text": ""}}})
        turn.update(step["id"], status="done", answer=value, outcome="skipped" if value.get("skipped") else "answered")
        return SkillResult(success=True, data=answers_text(questions, value))
