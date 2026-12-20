"""
Computer-Use Skill — exposes CantoWork's desktop control to the brain.

When the user asks CantoWork to *do* something on the computer (open apps, click
around, fill forms, operate any program), the brain calls this skill. It hands
the goal to the ComputerAgent, which looks at the screen and drives the mouse
and keyboard until the task is done, asking permission before sensitive steps.
"""

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)


class ComputerUseSkill(BaseSkill):
    # A whole task (open the app, search, play …) runs inside one call. The default 30 s skill
    # timeout cut every task off mid-way; the engine has its own step cap and the user can stop it.
    timeout = 900.0

    @property
    def name(self) -> str:
        return "control_computer"

    @property
    def description(self) -> str:
        return (
            "Take direct control of the user's computer to accomplish a task the way a human "
            "would — moving the mouse, clicking buttons, typing, using keyboard shortcuts, "
            "navigating any application or website on screen. Use this whenever the user asks "
            "CantoWork to actually DO something on their PC (e.g. 'open Spotify and play jazz', "
            "'fill this form', 'find X in the settings and turn it on', 'reply to this email'). "
            "Several agents can use it at the same time: each works in its own window, mostly in the "
            "background without moving the real mouse, with its own coloured cursor on screen. "
            "It works fast and live: it can open links and folders directly, take screenshots and short screen "
            "recordings (put on the clipboard to attach), use the webcam when the task needs it, find a moment in a "
            "video file, and write notes or circles on the user's screen. The user can pause it by moving the mouse "
            "or stop it with Esc twice. "
            "CantoWork automatically asks for confirmation before destructive or sensitive actions."
        )

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "description": "The full goal to accomplish on the computer, in plain language, including any specifics the user gave.",
                        },
                        "max_steps": {
                            "type": "integer",
                            "description": "Optional safety cap on UI actions (default 40).",
                        },
                    },
                    "required": ["task"],
                },
            },
        }

    async def execute(self, task: str, max_steps: int = 40, progress_callback=None) -> SkillResult:
        from core.computer_agent import computer_agent

        try:
            from core.web_server import broadcast_chat
        except Exception:
            broadcast_chat = None

        async def on_event(kind: str, text: str):
            if progress_callback:
                try:
                    r = progress_callback(text)
                    if hasattr(r, "__await__"):
                        await r
                except Exception:
                    pass
            if broadcast_chat:
                # stream the agent's reasoning into the HUD process log
                ev = "think" if kind in ("step", "status", "await_confirm") else "think"
                try:
                    await broadcast_chat({"type": ev, "content": f"[CONTROL] {text}"})
                except Exception:
                    pass

        try:
            summary = await computer_agent.run(task, max_steps=max_steps, on_event=on_event)
            status = getattr(computer_agent, "last_status", "done") or "done"
            return SkillResult(success=status in ("done", "stopped"), data=summary,
                               error="" if status in ("done", "stopped") else summary,
                               metadata={"status": status})
        except Exception as e:
            log.error(f"control_computer failed: {e}")
            return SkillResult(success=False, data="", error=str(e))
