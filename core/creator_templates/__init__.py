"""
CantoWork — starter templates for Creator mode (Custom tools › Start from a template)

Ready-made, tested business tools a solo owner or small team can add in one
click and change later like any tool CantoWork built:

  client_crm       Clients and deals: a pipeline board, follow-ups, notes, and
                   an import of Prospector's leads.
  invoice_tracker  Invoices with line items, tax, due dates, paid / overdue,
                   a printable invoice, and clients picked from the CRM.
  sales_dashboard  Sales by month, product and channel, with growth vs the
                   previous period; counts paid invoices too.

Each template is a folder here with tool.py and panel.html. Installing one goes
through creator.write_tool (versions, code hash) and creator.test (run in a
throwaway copy of the data), and the tool arrives OFF: the user switches it on
in Custom tools, which is their approval, exactly like a tool the agent wrote.
"""
from __future__ import annotations

import os

HERE = os.path.dirname(os.path.abspath(__file__))

TEMPLATES = {
    "client_crm": {
        "name": "Client CRM",
        "icon": "users",
        "description": "Keep every client and deal in one place: a pipeline from lead to won, follow-up dates, "
                       "notes, and the leads Canto Prospector found.",
        "highlights": ["Pipeline board: lead → contacted → proposal → won", "Follow-ups due today and overdue",
                       "Import leads from Canto Prospector", "CantoWork can add and update clients in chat"],
    },
    "invoice_tracker": {
        "name": "Invoice tracker",
        "icon": "invoice",
        "description": "Create invoices with line items and tax, see what's unpaid or overdue, mark them paid "
                       "and print a clean invoice to send.",
        "highlights": ["Line items, tax and any currency", "Paid, unpaid and overdue at a glance",
                       "Printable invoice (save as PDF)", "Picks clients from your Client CRM"],
    },
    "sales_dashboard": {
        "name": "Sales dashboard",
        "icon": "chart",
        "description": "Record sales and see how the business is doing: revenue by month, best products and "
                       "channels, and growth against the previous period.",
        "highlights": ["Revenue, orders and average order value", "Month-by-month chart with growth",
                       "Top products and channels", "Counts paid invoices automatically"],
    },
}


def catalog() -> list[dict]:
    return [{"id": k, **v} for k, v in TEMPLATES.items()]


def _files(tpl: str) -> tuple[str, str]:
    d = os.path.join(HERE, tpl)
    with open(os.path.join(d, "tool.py"), encoding="utf-8") as f:
        tool_py = f.read()
    panel = ""
    if os.path.isfile(os.path.join(d, "panel.html")):
        with open(os.path.join(d, "panel.html"), encoding="utf-8") as f:
            panel = f.read()
    return tool_py, panel


async def install(tpl: str) -> dict:
    """Add the template as a custom tool (id = template id). Tested, but off until the user switches it on."""
    from core import creator
    meta = TEMPLATES.get(tpl)
    if not meta:
        raise ValueError(f"There's no template called '{tpl}'.")
    if creator.manifest(tpl):
        raise ValueError(f"You already have {meta['name']}. Open it from your tools.")
    tool_py, panel = _files(tpl)
    creator.write_tool(tpl, meta["name"], meta["description"], tool_py, panel or None, meta["icon"])
    m = creator.manifest(tpl)
    m["template"], m["template_name"] = tpl, meta["name"]
    creator._save_manifest(tpl, m)
    res = await creator.test(tpl)
    if not res.get("ok"):
        creator.delete_tool(tpl)          # don't leave a half-added tool behind
        bad = [r for r in res.get("results", []) if not r.get("ok") and "skipped" not in r]
        raise ValueError(f"The {meta['name']} template didn't pass its test"
                         + (f": {bad[0].get('error', '')[:200]}" if bad else "") + ". Please report this.")
    return creator.manifest(tpl)
