"""
CantoWork Workbench — base tool

Every workbench tool is an ordinary CantoWork skill. This base adds what they
all share: a declarative parameter schema, the owner-only gate for messages
from other people's chats, the user_confirmed round trip for risky input, and
turning exceptions into clean errors for the model.
"""

import config
from core.engine import catalog, trust
from core.engine.safety import Verdict
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

CONFIRM_PARAM = {
    "type": "boolean",
    "description": "Set true ONLY after the user explicitly approved this exact "
                   "action in chat.",
}


def ok(data: str, **meta) -> SkillResult:
    return SkillResult(success=True, data=data, metadata=meta)


def fail(error: str, data: str = "") -> SkillResult:
    return SkillResult(success=False, data=data, error=error)


class WorkbenchTool(BaseSkill):
    tool_name: str = ""
    summary: str = ""
    params: dict = {}
    required: list[str] = []
    confirmable = False          # adds the user_confirmed parameter

    orchestrator = None          # set by the orchestrator on registration

    def __init__(self):
        self.timeout = float(catalog.TIMEOUTS.get(self.tool_name, catalog.DEFAULT_TIMEOUT))

    @property
    def name(self) -> str:
        return self.tool_name

    @property
    def description(self) -> str:
        return self.summary

    def get_tool_definition(self) -> dict:
        props = dict(self.params)
        if self.confirmable:
            props["user_confirmed"] = CONFIRM_PARAM
        schema = {"type": "object", "properties": props}
        if self.required:
            schema["required"] = list(self.required)
        return {"type": "function", "function": {
            "name": self.tool_name, "description": self.summary, "parameters": schema,
        }}

    # ── gates ────────────────────────────────────────────────────────────
    def _remote_blocked(self) -> bool:
        return (not trust.is_owner()
                and self.tool_name not in catalog.REMOTE_SAFE
                and not config.ENGINE_ALLOW_REMOTE_SYSTEM_TOOLS)

    @staticmethod
    def needs_confirmation(verdict: Verdict, confirmed: bool, what: str) -> SkillResult | None:
        """None when the action may go ahead."""
        if not verdict.risky:
            return None
        if confirmed and trust.is_owner():
            log.info("Risky action approved by user (%s)", verdict.rule)
            return None
        return fail(
            f"Needs confirmation: this {what} {verdict.reason}. Show the user the exact "
            f"{what} and ask them to approve it. Only after they say yes, call the tool "
            "again with the same input and user_confirmed=true."
        )

    # ── execution ────────────────────────────────────────────────────────
    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        if self._remote_blocked():
            return fail(f"'{self.tool_name}' is only available to the owner on this computer "
                        "or in their own 'Message yourself' chat. Tell the person you can't "
                        "do that from here.")
        confirmed = bool(kwargs.pop("user_confirmed", False))
        try:
            return await self.run(confirmed=confirmed, progress=progress_callback, **kwargs)
        except TypeError as e:
            return fail(f"Bad arguments for {self.tool_name}: {e}")
        except Exception as e:
            log.exception("%s failed", self.tool_name)
            return fail(f"{self.tool_name} failed: {type(e).__name__}: {e}")

    async def run(self, confirmed: bool, progress, **kwargs) -> SkillResult:
        raise NotImplementedError

    @staticmethod
    async def report(progress, text: str):
        if progress:
            try:
                await progress(text)
            except Exception:
                pass
