"""
CantoWork — start_agent_collaboration skill
Lets the main agent decide mid-chat that a task needs a whole team. The user
gets a popup asking whether to switch agent collaboration on; if they agree,
a team starts working live in the same chat (see core/agent_collab.py).
"""

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)


class AgentCollabSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 90.0  # the user has 75s to answer the popup

    @property
    def name(self) -> str:
        return "start_agent_collaboration"

    @property
    def description(self) -> str:
        return "Offer to hand a big task to a team of collaborating agents"

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Offer the user AGENT COLLABORATION: a lead agent spawns a team of specialist "
                    "agents (each with its own model and every skill) that debate the approach, "
                    "split the work, run in parallel and report back live in this chat. The user "
                    "sees a popup and decides. Use it ONLY when the task is genuinely big enough "
                    "to benefit from a team — multi-part projects, research + build + review, "
                    "comparing many options, plans with several workstreams, anything with 3+ "
                    "independent pieces. NEVER for quick questions, chit-chat, or single actions."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "goal": {"type": "string",
                                 "description": "The full task for the team, self-contained, in the user's words plus any context from the chat."},
                        "reason": {"type": "string",
                                   "description": "One short sentence for the user on why a team helps here."},
                        "team_size": {"type": "integer",
                                      "description": "Optional suggested number of agents (1-100). Omit to let the lead decide."},
                    },
                    "required": ["goal", "reason"],
                },
            },
        }

    async def execute(self, goal: str = "", reason: str = "", team_size=None,
                      progress_callback=None, **kwargs) -> SkillResult:
        goal = str(goal or "").strip()
        if not goal:
            return SkillResult(success=False, data="", error="start_agent_collaboration needs a 'goal'.")
        try:
            from core import web_server
            from core.agent_collab import manager
        except Exception as e:
            return SkillResult(success=False, data="", error=f"Collaboration unavailable: {e}")

        from core import sessions
        chat_id = sessions.current_chat_id() or web_server._brain_chat_id
        running = manager.active_for_chat(chat_id)
        if running:
            return SkillResult(success=True, data=(
                "A team is already working in this chat. Tell the user they can message the team "
                "directly in the team room."))

        try:
            size = int(team_size) if team_size else None
        except (TypeError, ValueError):
            size = None

        if not web_server.has_hud_clients():
            return SkillResult(success=True, data=(
                "Agent collaboration can only be switched on from the CantoWork app, which isn't "
                "open. Do the task yourself."))

        choice = await web_server.request_choice(
            text="This looks like a job for a team of agents",
            options=[
                {"value": "on", "label": "Switch on agent collaboration",
                 "desc": "A lead agent spawns a team that debates, splits the work and reports here live."},
                {"value": "off", "label": "Keep it to one agent",
                 "desc": "CantoWork handles it on its own, as usual."},
            ],
            default="off",
            timeout=75.0,
            extra={"kind": "collab", "goal": goal[:400], "reason": str(reason or "")[:240],
                   "size": size},
        )
        if choice != "on":
            return SkillResult(success=True, data=(
                "The user chose not to use agent collaboration. Do the task yourself now, "
                "without offering a team again."))

        try:
            session = manager.start(goal, chat_id, size)
        except Exception as e:
            log.error(f"Collaboration start failed: {e}")
            return SkillResult(success=False, data="", error=f"Couldn't start the team: {e}")
        return SkillResult(success=True, data=(
            f"Agent collaboration is ON (session {session.id}). A team is now working on this live in "
            "the chat and the lead will post the final answer automatically. Reply to the user with ONE "
            "short sentence saying the team has started and that they can message it any time. Do NOT "
            "attempt the task yourself."), metadata={"collab_session": session.id})
