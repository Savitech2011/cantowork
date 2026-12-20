"""
CantoWork Agent — Shopify store (plan: reports/Shopify Store plan.md, Phase 1)

Reads the Shopify store linked to a business in Business Builder: sales
reports, products, orders, best sellers, low stock and orders to ship. The
store is copied into the business on each sync (core/shopify/sync.py), so
answers come from that copy; action=sync refreshes it.

action=change (Phase 3) never writes either: it puts a before → after card
in Business Builder › Approvals (core/shopify/actions.py). The store only
changes when the owner approves it there, and Run history can undo it.
"""

import asyncio
import time

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult


class ShopifyStoreSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "shopify_store"

    @property
    def description(self) -> str:
        return ("The Shopify store linked to the user's business (Business Builder). action=report = sales for the last "
                "N days (orders, revenue after refunds, per day); action=find = search synced products or orders; "
                "action=product = one product in full (description, SEO, variants, stock); action=overview = best "
                "sellers, low stock, orders waiting to ship, products with thin descriptions; action=sync = refresh "
                "the copy from Shopify; action=status = is a store linked and connected; action=connect = link a "
                "store (needs its address, opens Shopify's approval page for the owner); action=carts / order_lookup / segment = shoppers (names and emails only: abandoned checkouts, an "
                "order's status and tracking, how many repeat/lapsed buyers agreed to marketing email); action=email_shopper / "
                "campaign = propose an email to one shopper or a segment (waits in Approvals, consent checked); action=change = propose a "
                "store change (change = product_copy | product_new | publish | inventory | price | discount | fulfil): "
                "it waits in Business Builder › Approvals with a before → after card, and only happens when the owner "
                "approves it there (prices and discounts are owner-only; new products are always drafts; every change "
                "can be undone in Run history). No refunds, cancels, deletes or theme edits. Use real figures from here; "
                "never estimate sales.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["overview", "report", "find", "product", "sync", "status", "connect", "change",
                                                     "carts", "order_lookup", "segment", "email_shopper", "campaign"],
                           "description": "What to do (default overview)."},
                "change": {"type": "string", "enum": ["product_copy", "product_new", "publish", "inventory", "price", "discount", "fulfil"],
                           "description": "For change: what kind of store change to propose."},
                "fields": {"type": "object", "description": (
                    "For change: product_copy {title, description, seo_title, seo_description}; product_new {title, "
                    "description, price, compare_at, product_type, vendor, tags, images: [file paths]}; inventory "
                    "{variant, quantity, location}; price {variant, price, compare_at}; discount {code, percentage | "
                    "amount, days ≤92, usage_limit}; fulfil {order, tracking_number, tracking_company, tracking_url, "
                    "notify_customer}. publish needs only product. Descriptions are plain text (blank line = paragraph, "
                    "'- ' = list item).")},
                "why": {"type": "string", "description": "For change: one sentence the owner sees on the card."},
                "checkout": {"type": "string", "description": "For email_shopper: the abandoned checkout id (from carts)."},
                "order": {"type": "string", "description": "For order_lookup / email_shopper: order number like 1001."},
                "email": {"type": "string", "description": "For order_lookup / email_shopper: the shopper's email."},
                "segment": {"type": "string", "enum": ["repeat", "lapsed", "recent", "all"], "description": "For segment / campaign."},
                "subject": {"type": "string", "description": "For email_shopper / campaign."},
                "body": {"type": "string", "description": "For email_shopper / campaign. {first_name} is filled in per shopper."},
                "days": {"type": "integer", "description": "For report: how many days back (1-60, default 7)."},
                "kind": {"type": "string", "enum": ["products", "orders"], "description": "For find (default products)."},
                "query": {"type": "string", "description": "For find: words to match (title, type, tag, SKU, order "
                                                           "number, status such as unfulfilled). Empty lists everything."},
                "product": {"type": "string", "description": "For product: product id, handle or title words."},
                "shop": {"type": "string", "description": "For connect: the store address, e.g. my-store.myshopify.com."},
                "business": {"type": "string", "description": "Business id or name. Leave out for the active business."},
                "limit": {"type": "integer", "description": "Max rows for find (default 20)."},
            }},
        }}

    async def execute(self, action: str = "overview", days: int = 7, kind: str = "products", query: str = "",
                      product: str = "", shop: str = "", business: str = "", limit: int = 20,
                      change: str = "", fields: dict | None = None, why: str = "", checkout: str = "", order: str = "",
                      email: str = "", segment: str = "", subject: str = "", body: str = "",
                      progress_callback=None, **_) -> SkillResult:
        if not trust.is_owner():
            return SkillResult(success=False, data="", error="The store is private to the owner.")
        from core import business_context as bc
        from core.shopify import sync, client

        if business:
            bid = await asyncio.to_thread(bc.find, business)
            if not bid:
                return SkillResult(success=False, data="", error=f"No single business matches “{business}”.")
        else:
            bid = await asyncio.to_thread(bc.active_id)
            if not bid:
                return SkillResult(success=False, data="", error="No business is active. Ask which business the store "
                                                                 "belongs to, or switch with business_context.")
        action = (action or "overview").lower()
        try:
            if action == "connect":
                res = await sync.connect(bid, shop)
                if res["connected"]:
                    summary = await sync.sync(bid)
                    return SkillResult(success=True, data=f"{res['shop']} was already connected; synced "
                                                          f"{summary['products']} products and {summary['orders_synced']} orders.")
                return SkillResult(success=True, data=(
                    f"Opened Shopify's approval page for {res['shop']} in the browser. The owner approves CantoWork "
                    "there (it asks for read access plus product, stock, fulfilment and discount changes that "
                    "Canto will always ask before making). Then run shopify_store action=sync."))
            if action == "status":
                st = await sync.status(bid)
                if not st["shop"]:
                    return SkillResult(success=True, data="No Shopify store is linked to this business.")
                sm = st.get("summary") or {}
                return SkillResult(success=True, data=(
                    f"Store {st['shop']}: {'connected' if st['connected'] else 'NOT connected (owner must approve again)'}"
                    f"{'; last synced ' + str(int((time.time() - st['last_sync']) / 60)) + ' min ago' if st.get('last_sync') else '; never synced'}"
                    f"{'; ' + str(sm.get('products')) + ' products' if sm else ''}"
                    f"{'; last error: ' + st['error'] if st.get('error') else ''}."))
            if action == "sync":
                if progress_callback:
                    await progress_callback("Syncing the Shopify store…")
                sm = await sync.sync(bid)
                return SkillResult(success=True, data=f"Synced: {sm['products']} products ({sm['active']} active), "
                                                      f"{sm['orders_synced']} orders from the last 60 days.\n\n"
                                                      + await asyncio.to_thread(sync.section_text, bid))
            if action == "change":
                return await self._propose(bid, change, product, fields or {}, why)
            if action in ("carts", "order_lookup", "segment", "email_shopper", "campaign"):
                return await self._shoppers(bid, action, checkout, order, email, segment, subject, body, why)
            if action == "report":
                return SkillResult(success=True, data=await asyncio.to_thread(sync.report, bid, days))
            if action == "find":
                return SkillResult(success=True, data=await asyncio.to_thread(sync.find, bid, kind, query, limit))
            if action == "product":
                return SkillResult(success=True, data=await asyncio.to_thread(sync.product, bid, product))
            return SkillResult(success=True, data=await asyncio.to_thread(sync.section_text, bid))
        except client.ShopifyError as e:
            hint = " The owner needs to connect the store again (Business Builder › Settings › Shopify store)." if e.reconnect else ""
            return SkillResult(success=False, data="", error=f"{e}{hint}")

    async def _propose(self, bid: str, change: str, product: str, fields: dict, why: str) -> SkillResult:
        import os
        from core.shopify import actions as SA
        kind = "shopify_" + (change or "")
        if kind not in SA.KINDS:
            return SkillResult(success=False, data="", error="Say which change: product_copy, product_new, publish, "
                                                             "inventory, price, discount or fulfil.")
        allowed = {"product_copy": {"title", "description", "seo_title", "seo_description"},
                   "product_new": {"title", "description", "price", "compare_at", "product_type", "vendor", "tags", "images",
                                   "seo_title", "seo_description"},
                   "publish": set(), "inventory": {"variant", "quantity", "location"},
                   "price": {"variant", "price", "compare_at"},
                   "discount": {"code", "percentage", "amount", "days", "usage_limit", "title"},
                   "fulfil": {"order", "tracking_number", "tracking_company", "tracking_url", "notify_customer"}}[change]
        extra = sorted(k for k in fields if k not in allowed)
        if extra:
            return SkillResult(success=False, data="", error=f"{change} doesn't take {', '.join(extra)}.")
        args = dict(fields)
        if change not in ("product_new", "discount", "fulfil"):
            if not product:
                return SkillResult(success=False, data="", error="Say which product.")
            args["product"] = product
        if change == "product_new" and args.get("images"):
            args["images"] = [{"path": os.path.abspath(str(p))} for p in args["images"]][:SA.MAX_IMAGES]
        if change == "fulfil" and not args.get("tracking_number"):
            return SkillResult(success=False, data="", error="Ask the owner for the tracking number first; Canto never makes one up.")
        try:
            ap = await SA.propose(bid, kind, why=why, **args)
        except SA.StoreActionError as e:
            return SkillResult(success=False, data="", error=str(e))
        if ap.get("status") in ("approved", "sent"):
            return SkillResult(success=True, data=f"Done on its own (the owner allows this kind of change): {ap.get('title')}. "
                                                  "It can be undone in Run history.")
        return SkillResult(success=True, data=(
            f"Proposed: {ap.get('title') or SA.KINDS[kind]}. It is waiting in Business Builder › Approvals with a "
            f"before → after card{' (owner-only)' if kind in SA.OWNER_ONLY else ''}; the store changes only when the "
            "owner approves it there. Tell the owner that, plainly; don't say it's done."))

    async def _shoppers(self, bid, action, checkout, order, email, segment, subject, body, why) -> SkillResult:
        from core.shopify import customers as CU
        try:
            if action == "carts":
                return SkillResult(success=True, data=await asyncio.to_thread(CU.checkouts_text, bid))
            if action == "order_lookup":
                found = await CU.find_orders(bid, order, email)
                return SkillResult(success=True, data="\n".join("- " + CU.describe_order(o) for o in found) or "No matching order.")
            if action == "segment":
                sg = await CU.segment(bid, segment or "repeat")
                return SkillResult(success=True, data=f"{sg['label']}: {sg['total']} customers, {sg['emailable']} agreed to marketing email.")
            if action == "email_shopper":
                ap = await CU.propose_email(bid, subject, body, checkout=checkout, to=email, order=order, why=why)
            else:
                ap = await CU.propose_campaign(bid, segment or "repeat", subject, body, why=why)
        except CU.CustomerError as e:
            return SkillResult(success=False, data="", error=str(e))
        return SkillResult(success=True, data=(f"Proposed: {ap.get('title')}. It waits in Business Builder › Approvals; nothing "
                                               "is sent until the owner approves it there. Tell the owner that plainly."))
