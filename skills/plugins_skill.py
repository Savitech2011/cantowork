"""
CantoWork — use_plugin skill
Lets the agent work inside the apps the user connected in the Plugins library
(Gmail, GitHub, Notion, Slack, … — see core/plugins.py):

  list     what's connected
  search   find the right tools (and their parameters) in connected apps
  execute  run one tool
  batch    run several tools at once (e.g. fetch 20 emails in one go)
  connect  ask the user to connect an app: a Connect card appears in the
           chat and the call returns once they've connected or dismissed it

Actions that spend money or paid credits are shown to the user for approval
first (an Approve card in the chat).
"""

import asyncio
import json

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

MAX_BATCH = 20
APPROVAL_TIMEOUT = 10 * 60


class PluginsSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        # `connect` waits for the user to finish signing in (up to 10 minutes)
        self.timeout = 900.0

    @property
    def name(self) -> str:
        return "use_plugin"

    @property
    def description(self) -> str:
        return "Work inside the user's connected apps (plugins)"

    def get_tool_definition(self) -> dict:
        from core.plugins import plugin_manager
        connected = plugin_manager.connected_cached()
        apps = ", ".join(f"{plugin_manager.app_meta(s)['name']} ('{s}')" for s in connected) if connected else "none yet"
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Work inside the external apps the user connected in the Plugins library: read, search, "
                    "create, update and send things in them (email, calendar, docs, drive, repos, issues, chat, "
                    f"CRM, design files, payments, …). Connected right now: {apps}. ALWAYS use this (never the "
                    "browser, computer control or a web search) when the task involves one of these apps. "
                    "Steps: (1) action='search' with a short description of what you want (and `app`) to get "
                    "matching tools and their parameters; (2) action='execute' with the exact `tool` slug and "
                    "`arguments`, or action='batch' with `calls` to run many at once (e.g. fetch every email "
                    "in a list). Prefer tools that return full content in one call over one call per item. "
                    "If the app the task needs is NOT connected, or connecting one would clearly make the job "
                    "easier, call action='connect' with `app` and a one-sentence `reason` (optional=true when it's "
                    "only a suggestion): the user gets a Connect card in the chat and this call returns when "
                    "they've connected (then continue the task) or dismissed it. Actions that spend money or "
                    "paid credits are shown to the user for approval automatically; set may_cost=true plus "
                    "cost_note if you know an action costs something. Never pretend you did the work."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["list", "search", "execute", "batch", "connect"]},
                        "query": {"type": "string",
                                  "description": "search: what you want to do, e.g. 'fetch unread emails with bodies'."},
                        "app": {"type": "string",
                                "description": "search/connect: app slug, e.g. 'gmail', 'github', 'googlecalendar'."},
                        "tool": {"type": "string",
                                 "description": "execute: exact tool slug from search results, e.g. GMAIL_FETCH_EMAILS."},
                        "arguments": {"type": "object",
                                      "description": "execute: arguments for the tool, matching its parameters."},
                        "calls": {"type": "array", "description": f"batch: up to {MAX_BATCH} calls run in parallel.",
                                  "items": {"type": "object", "properties": {
                                      "tool": {"type": "string"}, "arguments": {"type": "object"}}}},
                        "reason": {"type": "string",
                                   "description": "connect: one sentence on why the app is needed, shown on the card."},
                        "optional": {"type": "boolean",
                                     "description": "connect: true when it's a suggestion, not required."},
                        "may_cost": {"type": "boolean",
                                     "description": "execute/batch: true if this spends money or paid credits."},
                        "cost_note": {"type": "string",
                                      "description": "execute/batch: what it costs, e.g. 'charges the customer $40'."},
                    },
                    "required": ["action"],
                },
            },
        }

    async def execute(self, action: str = "list", query: str = "", app: str = "", tool: str = "",
                      arguments=None, calls=None, reason: str = "", optional=False, may_cost=False,
                      cost_note: str = "", progress_callback=None, **kwargs) -> SkillResult:
        from core.plugins import plugin_manager, PluginError
        if not plugin_manager.ready():
            return SkillResult(success=False, data="", error=(
                "The plugin library isn't set up on this computer yet. Tell the user to open "
                "Plugins in the sidebar to finish setup."))
        action = (action or "list").strip().lower()
        app = (app or "").strip().lower()
        try:
            if action == "list":
                conns = await plugin_manager.connections(force=True)
                if not conns:
                    return SkillResult(success=True, data=(
                        "No apps are connected yet. If the task needs one, call action='connect' with the app "
                        "slug and a reason."))
                names = ", ".join(f"{plugin_manager.app_meta(s)['name']} ('{s}')" for s in sorted(conns))
                return SkillResult(success=True, data="Connected apps: " + names)

            if action == "connect":
                return await self._connect(app, reason, bool(optional))

            if action == "search":
                apps = [app] if app else None
                if apps:
                    conns = await plugin_manager.connections()
                    if app not in conns:
                        return SkillResult(success=True, data=(
                            f"'{app}' isn't connected. Connected apps: {', '.join(sorted(conns)) or 'none'}. "
                            f"Call action='connect' with app='{app}' and a reason so the user can connect it."))
                tools = await plugin_manager.search_tools(query, apps, limit=10)
                if not tools:
                    return SkillResult(success=True, data=(
                        "No matching tools in the connected apps. Try a broader query, or another app."))
                return SkillResult(success=True, data=json.dumps(tools, ensure_ascii=False)[:16000])

            if action == "execute":
                if not tool:
                    return SkillResult(success=False, data="", error="execute needs a `tool` slug from search.")
                args = _as_dict(arguments)
                if not await self._approve([(tool.strip(), args)], may_cost, cost_note):
                    return _declined()
                res = await plugin_manager.execute(tool.strip(), args)
                text = _dump(res.get("data"), 16000)
                if not res["successful"]:
                    return SkillResult(success=False, data=text, error=res.get("error") or "The tool reported a failure.")
                return SkillResult(success=True, data=text)

            if action == "batch":
                items = [c for c in (calls if isinstance(calls, list) else []) if isinstance(c, dict) and c.get("tool")]
                if not items:
                    return SkillResult(success=False, data="", error="batch needs `calls`: [{tool, arguments}, …].")
                items = items[:MAX_BATCH]
                pairs = [(str(c["tool"]).strip(), _as_dict(c.get("arguments"))) for c in items]
                if not await self._approve(pairs, may_cost, cost_note):
                    return _declined()
                sem = asyncio.Semaphore(6)

                async def one(t, a):
                    async with sem:
                        try:
                            r = await plugin_manager.execute(t, a)
                            return {"tool": t, "successful": r["successful"], "error": r.get("error"), "data": r.get("data")}
                        except PluginError as e:
                            return {"tool": t, "successful": False, "error": str(e), "data": None}
                results = await asyncio.gather(*(one(t, a) for t, a in pairs))
                per = max(1500, 30000 // len(results))
                out = [{**r, "data": _clip_json(r["data"], per)} for r in results]
                ok = sum(1 for r in results if r["successful"])
                return SkillResult(success=ok > 0, data=f"{ok}/{len(results)} succeeded.\n" + _dump(out, 34000),
                                   error=None if ok else "Every call in the batch failed.")

            return SkillResult(success=False, data="", error=f"Unknown action '{action}'.")
        except PluginError as e:
            return SkillResult(success=False, data="", error=str(e))

    # ── connect from the chat ───────────────────────────────────────────
    async def _connect(self, app: str, reason: str, optional: bool) -> SkillResult:
        from core.plugins import plugin_manager
        from core import activity
        if not app:
            return SkillResult(success=False, data="", error="connect needs `app` (e.g. 'gmail').")
        info = await plugin_manager.find(app)
        if not info:
            return SkillResult(success=False, data="", error=f"There's no '{app}' plugin. Check the slug with action='search'.")
        name = info["name"]
        conns = await plugin_manager.connections(force=True)
        if app in conns:
            return SkillResult(success=True, data=f"{name} is already connected. Go ahead and use it.")
        turn = activity.current()
        if turn is None:
            return SkillResult(success=True, data=(
                f"{name} isn't connected and this conversation can't show a Connect card. Tell the user to "
                f"connect {name} under Plugins in the CantoWork app, then ask again."))
        step, answer = turn.ask({
            "kind": "connect", "label": f"Connect {name}", "icon": "puzzle",
            "app": {"slug": app, "name": name, "logo": info["logo"]},
            "reason": (reason or f"CantoWork needs {name} to finish this task.").strip()[:300],
            "optional": optional,
        })
        connected = asyncio.ensure_future(plugin_manager.wait_connected(app))
        try:
            done, _ = await asyncio.wait({answer, connected}, return_when=asyncio.FIRST_COMPLETED)
            if connected in done:
                ok, why = connected.result()
            else:
                choice = answer.result()
                if choice in ("dismiss", None):
                    turn.update(step["id"], status="done", outcome="dismissed")
                    return SkillResult(success=True, data=(
                        f"The user dismissed connecting {name}. Don't ask again in this turn: do what you can "
                        "without it and say briefly what connecting it would unlock."))
                ok, why = await connected      # they clicked Connect: wait for the browser sign-in
        finally:
            if not connected.done():
                connected.cancel()
        if ok:
            turn.update(step["id"], status="done", outcome="connected")
            return SkillResult(success=True, data=(
                f"{name} is now connected. Continue the user's task with use_plugin (app='{app}') right away."))
        turn.update(step["id"], status="error", outcome="failed", detail=why or "Sign-in didn't complete.")
        return SkillResult(success=True, data=(
            f"Connecting {name} didn't complete ({why or 'sign-in not finished'}). Tell the user, and do what "
            "you can without it."))

    # ── paid actions need a yes ─────────────────────────────────────────
    async def _approve(self, pairs, may_cost: bool, cost_note: str) -> bool:
        from core.plugins import plugin_manager
        from core import activity
        from core.activity import plugin_action_label
        risky = []
        for t, a in pairs:
            why = plugin_manager.cost_risk(t)
            if why or may_cost:
                risky.append((t, a, why))
        if not risky:
            return True
        app = plugin_manager.app_for_tool(risky[0][0])
        meta = plugin_manager.app_meta(app)
        actions = [plugin_action_label(t, plugin_manager.app_for_tool(t))[0] for t, _, _ in risky]
        summary = actions[0] if len(actions) == 1 else f"{len(actions)} actions: " + "; ".join(actions[:4])
        note = (cost_note or risky[0][2] or "This action may cost money or use paid credits.").strip()
        details = _arg_summary(risky[0][1])
        turn = activity.current()
        if turn is None:
            from core.web_server import request_confirmation
            return await request_confirmation(f"{meta['name']}: {summary}. {note} Allow it?", timeout=120)
        step, answer = turn.ask({
            "kind": "approval", "label": f"{meta['name']} · {summary}", "icon": "puzzle", "app": meta,
            "reason": note[:300], "detail": details,
        })
        try:
            choice = await asyncio.wait_for(answer, timeout=APPROVAL_TIMEOUT)
        except asyncio.TimeoutError:
            choice = None
        ok = choice == "allow"
        turn.update(step["id"], status="done" if ok else "error", outcome="allowed" if ok else "denied")
        return ok


def _declined() -> SkillResult:
    return SkillResult(success=False, data="", error=(
        "The user declined this paid action, so it was NOT run. Don't retry it. Continue without it or "
        "explain what's left for them to do."))


def _as_dict(v) -> dict:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return {}
    return v if isinstance(v, dict) else {}


def _dump(v, n: int) -> str:
    text = json.dumps(v, ensure_ascii=False, default=str)
    return text if len(text) <= n else text[:n] + "… (truncated)"


def _clip_json(v, n: int):
    text = json.dumps(v, ensure_ascii=False, default=str)
    return v if len(text) <= n else text[:n] + "… (truncated)"


def _arg_summary(args: dict) -> str:
    keys = ("amount", "price", "currency", "quantity", "customer", "email", "to", "recipient", "description",
            "product", "plan", "name", "title")
    parts = []
    for k in keys:
        for ak, av in args.items():
            if ak.lower() == k and isinstance(av, (str, int, float)) and str(av).strip():
                parts.append(f"{ak}: {str(av)[:60]}")
    return " · ".join(parts[:5])
