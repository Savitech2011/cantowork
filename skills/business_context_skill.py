"""
CantoWork Agent — Business context

Lets the agent read the user's businesses from Business Builder (the plan,
leads, emails, research, website, posts and ads, files, products) and switch
which business it is working for. The active business's summary is already
in the system prompt (core/business_context.prompt_block); this tool is for
the detail behind it. Read-only apart from switching the active business.
"""

import asyncio

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult


class BusinessContextSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "business_context"

    @property
    def description(self) -> str:
        return ("Read the user's businesses from Business Builder: the full plan, leads, emails, research reports, "
                "website, social posts and ads, files and products. Use it instead of asking the user about their "
                "business. action=list shows every business; action=get reads one section of a business "
                "(the active one unless business is given); action=switch changes which business CantoWork works for; "
                "action=send puts your work into the business: leads you found (send_kind=leads), a file you made "
                "(send_kind=file), a job for Canto, the business's AI employee (send_kind=task), or a decision to "
                "remember (send_kind=note), or sales figures the user tells you (send_kind=revenue; only numbers they gave you). Leads found or files made for the business belong there: send them.")

    def get_tool_definition(self) -> dict:
        from core.business_context import SECTIONS
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["get", "list", "switch", "send"],
                           "description": "get (default) = read a section; list = all businesses; switch = make another "
                                          "business active; send = add your results to the business."},
                "send_kind": {"type": "string", "enum": ["leads", "file", "task", "note", "revenue"],
                              "description": "For send: what you are adding."},
                "leads": {"type": "array", "items": {"type": "object", "properties": {
                              "company": {"type": "string"}, "website": {"type": "string"}, "email": {"type": "string"},
                              "location": {"type": "string"}, "phone": {"type": "string"},
                              "why": {"type": "string", "description": "Why they fit, one line."},
                              "fit": {"type": "integer", "description": "0-100"}}, "required": ["company"]},
                          "description": "For send_kind=leads: the leads. Only real businesses you found, never made up."},
                "company_ids": {"type": "array", "items": {"type": "string"},
                                "description": "For send_kind=leads: Prospector company ids instead of (or as well as) leads."},
                "path": {"type": "string", "description": "For send_kind=file: full path of the file."},
                "title": {"type": "string", "description": "For send_kind=file: a title (optional). For send_kind=task: what Canto should do."},
                "text": {"type": "string", "description": "For send_kind=note: the note."},
                "revenue": {"type": "object", "properties": {
                                "date": {"type": "string", "description": "YYYY-MM-DD (default today)"},
                                "revenue": {"type": "number"}, "orders": {"type": "number"},
                                "customers": {"type": "number", "description": "new customers"},
                                "costs": {"type": "number"}, "currency": {"type": "string", "description": "e.g. GBP, USD"},
                                "note": {"type": "string"}},
                            "description": "For send_kind=revenue: figures the user stated."},
                "note_type": {"type": "string", "enum": ["decision", "learning", "fact", "instruction_do", "instruction_dont"],
                              "description": "For send_kind=note (default fact)."},
                "section": {"type": "string", "enum": list(SECTIONS),
                            "description": "For get. overview = full plan, goals, contact details; leads; mail; "
                                           "research (add item for one full report); site; marketing (posts + ads); "
                                           "revenue (the revenue log); store (the linked Shopify store: sales, best "
                                           "sellers, low stock, orders to ship); "
                                           "memory (decisions and instructions); assets (files); products (software)."},
                "business": {"type": "string",
                             "description": "Business id or name. Leave out for the active business. For switch: "
                                            "the business, or 'personal' for no business."},
                "item": {"type": "string", "description": "For section=research: a report id or title words."},
                "limit": {"type": "integer", "description": "Max rows for lists (default 25)."},
            }},
        }}

    async def execute(self, action: str = "get", section: str = "overview", business: str = "",
                      item: str = "", limit: int = 25, send_kind: str = "", leads=None, company_ids=None,
                      path: str = "", title: str = "", text: str = "", note_type: str = "", revenue=None,
                      progress_callback=None, **_) -> SkillResult:
        if not trust.is_owner():
            return SkillResult(success=False, data="", error="Business details are private to the owner.")
        from core import business_context as bc
        action = (action or "get").lower()

        if action == "list":
            items = await asyncio.to_thread(bc.list_businesses)
            if not items:
                return SkillResult(success=True, data="The user has no businesses in Business Builder yet. "
                                                      "They can start one from the product switcher → Business Builder.")
            act = await asyncio.to_thread(bc.active_id)
            lines = [f"- {b['name']} (id {b['id']}, {b['stage']}){' ← active' if b['id'] == act else ''}"
                     + (f": {b['tagline']}" if b.get("tagline") else "") for b in items]
            mode = "personal mode (no business active)" if not act else "active business marked"
            return SkillResult(success=True, data=f"Businesses ({mode}):\n" + "\n".join(lines))

        if action == "send":
            payload = {"leads": leads if isinstance(leads, list) else [], "company_ids": company_ids or [],
                       "path": path, "title": title, "text": text, "type": note_type,
                       **(revenue if isinstance(revenue, dict) and send_kind == "revenue" else {})}
            res = await bc.send_to_business(send_kind, payload, business)
            if not res.get("ok"):
                return SkillResult(success=False, data="", error=res.get("message") or "Couldn't send that.")
            return SkillResult(success=True, data=res["message"])

        if action == "switch":
            target = (business or "").strip()
            if target.lower() in ("personal", "none", "auto"):
                value = target.lower() if target.lower() != "none" else "personal"
            else:
                value = await asyncio.to_thread(bc.find, target)
                if not value:
                    return SkillResult(success=False, data="", error=f"No single business matches “{target}”. "
                                                                     "Call action=list to see them.")
            st = await asyncio.to_thread(bc.set_active, value)
            name = next((b["name"] for b in st["businesses"] if b["id"] == st["active"]), None)
            return SkillResult(success=True, data=f"Now working for: {name}." if name else "Now in personal mode.")

        bid = None
        if business:
            bid = await asyncio.to_thread(bc.find, business)
            if not bid:
                return SkillResult(success=False, data="", error=f"No single business matches “{business}”. "
                                                                 "Call action=list to see them.")
        else:
            bid = await asyncio.to_thread(bc.active_id)
            if not bid:
                return SkillResult(success=True, data="No business is active (personal mode or none set up). "
                                                      "Call action=list, or ask the user which business.")
        sec = (section or "overview").lower()
        text = await asyncio.to_thread(bc.section, bid, sec, item, limit)
        if sec in bc.UNTRUSTED_SECTIONS:
            # lead pages, emails and web research were written by others
            from core import permissions as _perm
            _perm.mark_tainted("business leads, emails and research")
        return SkillResult(success=True, data=text)
