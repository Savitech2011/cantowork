"""
CantoWork — mcp skill
MCP servers for the main assistant, through the same hub CantoCode uses
(core/engine/mcp_hub.py): a server added in one is there in the other.

Plugins (use_plugin) stay first for apps; MCP covers what Plugins can't
reach — tools on this computer, live docs, private or company servers.

In the app chat, API keys are asked for on a secure card (a password field;
the value goes straight into the encrypted key store and never into the
conversation), and actions a server doesn't mark as read-only get an Approve
card when they may change or delete things.
"""

import asyncio
import copy
import json

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

APPROVAL_TIMEOUT = 10 * 60


class McpSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 900.0        # first start downloads the server; key cards wait for the user

    @property
    def name(self) -> str:
        return "mcp"

    @property
    def description(self) -> str:
        return "Use MCP servers: extra tools on this computer, live docs and private servers"

    def get_tool_definition(self) -> dict:
        from core.engine import mcp_hub
        desc = mcp_hub.MCP_TOOL_DESCRIPTION
        try:
            rows = [r for r in mcp_hub.hub.overview() if r["status"] != "off"]
        except Exception:
            rows = []
        if rows:
            desc += " Configured now: " + "; ".join(
                f"{r['name']} ({', '.join(t['name'] for t in r['tools'][:8]) or 'tools load on first use'})"
                for r in rows[:12]) + "."
        return {"type": "function", "function": {"name": self.name, "description": desc[:4000],
                                                 "parameters": copy.deepcopy(mcp_hub.MCP_TOOL_PARAMS)}}

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        from core.engine import mcp_hub
        try:
            ok, text, meta = await mcp_hub.run_action(kwargs, self._context())
        except mcp_hub.MissingKeys as e:
            return SkillResult(success=False, data="", error=str(e))
        except RuntimeError as e:
            return SkillResult(success=False, data="", error=str(e))
        except Exception as e:
            log.exception("[MCP] action failed")
            return SkillResult(success=False, data="", error=f"{type(e).__name__}: {e}")
        return SkillResult(success=ok, data=text if ok else "", error=None if ok else text, metadata=meta)

    def _context(self):
        from core import activity
        from core.engine import mcp_hub
        turn = activity.current()
        in_app = turn is not None and bool(getattr(turn, "chat_id", "")) and not getattr(turn, "remote", "")

        async def ask_key(server: str, key: str, reason: str, link: str):
            step, answer = turn.ask({
                "kind": "question", "label": f"{server} needs a key", "icon": "help",
                "title": f"{server} needs a key",
                "questions": [{"id": "q1", "header": "API key", "secret": True, "link": link,
                               "question": (reason or f"Paste your {key} for {server}.").strip(),
                               "options": [], "multi_select": False, "allow_other": True, "placeholder": key}]})
            try:
                value = await answer
            except asyncio.CancelledError:
                turn.update(step["id"], status="error", outcome="stopped")
                raise
            text = ""
            if isinstance(value, dict) and not value.get("skipped"):
                text = str(((value.get("answers") or {}).get("q1") or {}).get("text") or "")
            # the step keeps only the outcome, never the key
            turn.update(step["id"], status="done", outcome="answered" if text else "skipped")
            return text or None

        async def approve(title: str, detail: str, risky: bool):
            if not risky:
                return True            # the assistant works on its own; only risky actions need a yes
            if not in_app:
                try:
                    from core.web_server import request_confirmation
                    return await request_confirmation(f"CantoWork wants to {title}. Allow it?", timeout=120)
                except Exception:
                    return False
            step, answer = turn.ask({"kind": "approval", "label": title[:1].upper() + title[1:], "icon": "puzzle",
                                     "app": {"slug": "mcp", "name": "MCP", "logo": ""},
                                     "reason": "This MCP action can change or delete things.",
                                     "detail": detail[:300]})
            try:
                choice = await asyncio.wait_for(answer, timeout=APPROVAL_TIMEOUT)
            except asyncio.TimeoutError:
                choice = None
            ok = choice == "allow"
            turn.update(step["id"], status="done" if ok else "error", outcome="allowed" if ok else "denied")
            return ok

        async def plugin_for(name: str):
            from core.cantocode.tools import plugin_app
            return await plugin_app(self.orchestrator, name)

        return mcp_hub.Context(project="", ask_key=ask_key if in_app else None, approve=approve,
                               plugin_for=plugin_for)

    async def cleanup(self):
        from core.engine.mcp_hub import hub
        await hub.shutdown()
