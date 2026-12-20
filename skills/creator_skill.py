"""
creator — lets the agent build custom tools into CantoWork (Creator mode).

See core/creator.py for the tool format and safety model. Turning a tool on
and deleting one go through the permission gateway (an approval card).
"""

import json

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

ACTIONS = ["inspect", "list", "read", "write", "test", "enable", "disable", "rollback", "delete"]


class CreatorSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "creator"

    @property
    def description(self) -> str:
        return (
            "Build custom tools into CantoWork (Creator mode): write a tool's Python actions and an optional "
            "mini-app panel, test it in a separate process, and turn it on (the user approves) so it works "
            "like a built-in tool. Actions: inspect (built-in + custom tools), list, read, write, test, "
            "enable, disable, rollback, delete. Use when the user asks to build/make/add a tool, feature, "
            "integration or mini app to CantoWork."
        )

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ACTIONS},
                "id": {"type": "string", "description": "Tool id, snake_case (e.g. currency_converter)."},
                "name": {"type": "string", "description": "write: display name."},
                "description": {"type": "string", "description": "write: one sentence on what the tool does."},
                "icon": {"type": "string", "description": "write: one emoji."},
                "tool_py": {"type": "string", "description": "write: the full tool.py file."},
                "panel_html": {"type": "string", "description":
                               "write: full panel.html (optional). Empty string removes the panel."},
                "version": {"type": "integer", "description": "rollback: version to restore (default: previous)."},
            }, "required": ["action"]},
        }}

    async def execute(self, action: str = "", progress_callback=None, **kw) -> SkillResult:
        from core import creator as c
        tid = str(kw.get("id") or "").strip().lower()
        try:
            if action == "inspect":
                return SkillResult(success=True, data=json.dumps({
                    "builtin_tools": c.builtin_tools(getattr(self, "orchestrator", None)),
                    "custom_tools": [_brief(m) for m in c.list_tools()],
                }, ensure_ascii=False) + "\n\nHOW TO BUILD A CUSTOM TOOL:\n" + c.TOOL_GUIDE)
            if action == "list":
                return SkillResult(success=True, data=json.dumps([_brief(m) for m in c.list_tools()],
                                                                 ensure_ascii=False) or "[]")
            if not tid:
                return SkillResult(success=False, data="", error=f"'{action}' needs an id.")
            if action == "read":
                m = c.manifest(tid)
                if not m:
                    return SkillResult(success=False, data="", error=f"No custom tool '{tid}'.")
                d = c._dir(tid)
                return SkillResult(success=True, data=json.dumps({
                    "manifest": m, "versions": c.versions(tid),
                    "tool_py": c._read(f"{d}/tool.py"), "panel_html": c._read(f"{d}/panel.html"),
                }, ensure_ascii=False))
            if action == "write":
                was = c.manifest(tid)
                m = c.write_tool(tid, kw.get("name", ""), kw.get("description", ""), kw.get("tool_py", ""),
                                 kw.get("panel_html"), kw.get("icon", ""))
                desc = await c.describe(tid)
                if not desc.get("ok"):
                    return SkillResult(success=False, data=f"Saved v{m['version']}, but it doesn't load:",
                                       error=str(desc.get("error") or desc.get("stderr"))[:3000])
                c.sync_orchestrator(getattr(self, "orchestrator", None))
                note = ""
                if was and was.get("enabled") and not m["enabled"]:
                    note = " It was switched off because the code changed — enable it again after testing."
                await _notify()
                return SkillResult(success=True, data=(
                    f"Saved '{m['name']}' v{m['version']} with actions: "
                    f"{', '.join(a['name'] for a in desc['actions'])}. Next: test it.{note}"))
            if action == "test":
                if not c.manifest(tid):
                    return SkillResult(success=False, data="", error=f"No custom tool '{tid}'.")
                res = await c.test(tid)
                await _notify()
                return SkillResult(success=res["ok"], data=json.dumps(res, ensure_ascii=False, default=str)[:12000],
                                   error="" if res["ok"] else "Some actions failed — fix tool.py and test again.")
            if action == "enable":
                m = c.manifest(tid)
                if not m:
                    return SkillResult(success=False, data="", error=f"No custom tool '{tid}'.")
                if not m.get("actions"):
                    return SkillResult(success=False, data="", error="It has no working actions yet — write and test it.")
                # the permission gateway already showed the approval card for this call
                c.set_enabled(tid, True)
                n = c.sync_orchestrator(getattr(self, "orchestrator", None))
                await _notify()
                names = [c._skill_name(tid, a["name"]) for a in m["actions"]]
                return SkillResult(success=True, data=(
                    f"'{m['name']}' is on. You can now call: {', '.join(names)}. "
                    f"{'Its panel is in Custom tools. ' if m.get('has_panel') or _has_panel(tid) else ''}"
                    f"({n} custom actions loaded in total.)"))
            if action == "disable":
                c.set_enabled(tid, False)
                c.sync_orchestrator(getattr(self, "orchestrator", None))
                await _notify()
                return SkillResult(success=True, data=f"'{tid}' is off.")
            if action == "rollback":
                m = c.rollback(tid, kw.get("version"))
                await c.describe(tid)
                c.sync_orchestrator(getattr(self, "orchestrator", None))
                await _notify()
                return SkillResult(success=True, data=(
                    f"Restored the earlier code as v{m['version']}. It is "
                    f"{'on' if m['enabled'] else 'off — enable it again if the user wants it'}."))
            if action == "delete":
                c.delete_tool(tid)
                c.sync_orchestrator(getattr(self, "orchestrator", None))
                await _notify()
                return SkillResult(success=True, data=f"Deleted '{tid}' (moved to the tools trash folder).")
            return SkillResult(success=False, data="", error=f"Unknown action '{action}'. Use one of {ACTIONS}.")
        except ValueError as e:
            return SkillResult(success=False, data="", error=str(e))
        except SyntaxError as e:
            return SkillResult(success=False, data="", error=f"tool.py has a syntax error: {e}")
        except Exception as e:
            log.exception("creator %s failed", action)
            return SkillResult(success=False, data="", error=f"{type(e).__name__}: {e}")


def _has_panel(tid: str) -> bool:
    import os
    from core import creator as c
    return os.path.exists(os.path.join(c._dir(tid), "panel.html"))


def _brief(m: dict) -> dict:
    return {"id": m["id"], "name": m["name"], "description": m.get("description", ""),
            "version": m.get("version"), "enabled": m.get("enabled"),
            "changed_since_approval": m.get("changed_since_approval"),
            "tested": m.get("tested"), "test_ok": m.get("test_ok"),
            "actions": [a["name"] for a in m.get("actions") or []], "panel": m.get("has_panel")}


async def _notify():
    """Tell open app windows the custom tools list changed."""
    try:
        from core.web_server import broadcast_app
        await broadcast_app({"type": "custom_tools_changed"})
    except Exception:
        pass
