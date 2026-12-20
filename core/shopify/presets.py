"""
Ready-made store automations (Shopify Phase 2).

One click in Business Builder › Settings › Shopify store creates a normal
automation (core/cron_manager), so it shows on the Automations page where the
owner can edit, pause, move to the cloud or delete it. None of them change the
store or send anything except the summary to the owner's own channel.
"""

from __future__ import annotations

PRESETS = {
    "daily_brief": {
        "name": "Daily store brief",
        "description": "Every morning at 8, a short brief on yesterday's sales, orders to ship and stock running low.",
        "frequency": "daily", "at": "08:00",
        "prompt": ("Give me a short morning brief on my Shopify store. Use the shopify_store tool: first action=sync, "
                   "then report for the last 1 day and overview. Cover yesterday's orders and sales (and how that "
                   "compares with the day before), paid orders still waiting to ship, items low on stock, and at most "
                   "three things worth doing today. Keep it under 150 words. Don't change anything in the store."),
    },
    "low_stock": {
        "name": "Low-stock alert",
        "description": "Tells you when an active product's stock falls to 5 or below.",
        "frequency": "event",
        "trigger": {"type": "shopify", "events": ["inventory_levels/update"], "stock_below": 5},
        "prompt": ("A product in my Shopify store is running low (details in the event). Tell me in two or three "
                   "sentences: which item, how many are left, and how fast it has been selling over the last 30 days "
                   "(shopify_store action=product). Suggest whether to reorder now. Don't change the store."),
    },
    "big_order": {
        "name": "Big order alert",
        "description": "Tells you straight away when an order of 100 or more comes in.",
        "frequency": "event",
        "trigger": {"type": "shopify", "events": ["orders/create"], "min_total": 100},
        "prompt": ("A big order just came in to my Shopify store (details in the event). Tell me in two or three "
                   "sentences: the order number, total and what was bought, and anything to watch, such as items "
                   "that are now low on stock. Don't change the store."),
    },
    "weekly_report": {
        "name": "Weekly sales report",
        "description": "Every Monday at 9, last week's sales, best sellers and what to do next.",
        "frequency": "weekly", "at": "09:00", "weekday": 0,
        "prompt": ("Write my weekly Shopify sales report. Use the shopify_store tool: action=sync, then report for 7 "
                   "days and for 14 days to compare. Cover revenue, orders and average order value against the week "
                   "before, the best sellers, products with no sales, refunds, stock running low, and three concrete "
                   "suggestions for this week. Under 300 words. Don't change anything in the store."),
    },
}


def job_fields(key: str, biz_id: str) -> dict:
    p = PRESETS.get(key)
    if not p:
        raise ValueError("Unknown store automation.")
    out = {k: v for k, v in p.items()}
    out["source"] = "shopify"
    out["connector"] = "HUD"
    if "trigger" in out:
        out["trigger"] = dict(out["trigger"], business=biz_id)
    return out
