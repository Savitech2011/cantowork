"""Shopify store ↔ business: link, sync, and answers from the synced copy.

A business (Business Builder) links to one store: settings["shopify"] =
{shop, linked, last_sync, error}. A sync pulls the shop, its products and the
last 60 days of orders through the gateway and keeps them in the business's
own store (docs collections "shop", "shop_products", "shop_orders"). Real
order totals go into the revenue log (core/biz/metrics.py, source
"shopify"), one entry per day; days the owner logged by hand are left alone
so nothing is counted twice.

Everything here reads that copy, so reports are quick and work offline.
Nothing in Phase 1 changes the store.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import time
from collections import defaultdict

from utils.logger import get_logger

from . import client, queries as Q

log = get_logger(__name__)

LOW_STOCK = 5
COLL_INFO, COLL_PRODUCTS, COLL_ORDERS = "shop", "shop_products", "shop_orders"
METRIC_PREFIX = "m_shopify_"
_running: set[str] = set()


# ── link ────────────────────────────────────────────────────────────────────
def _store(biz_id: str):
    from core.biz.manager import manager
    s = manager.store(biz_id)
    if not s or not s.business():
        raise client.ShopifyError("No business with that id.")
    return s


def link(biz_id: str) -> dict:
    """The business's Shopify link ({} if none)."""
    try:
        s = _store(biz_id)
    except client.ShopifyError:
        return {}
    return dict((s.business().get("settings") or {}).get("shopify") or {})


def _save_link(biz_id: str, **fields) -> dict:
    s = _store(biz_id)
    settings = dict(s.business().get("settings") or {})
    cur = dict(settings.get("shopify") or {})
    cur.update(fields)
    settings["shopify"] = cur
    s.patch_business(settings=settings)
    _push(biz_id)
    return cur


def _push(biz_id: str) -> None:
    try:
        from core.biz.manager import manager
        manager.push_state(biz_id)
    except Exception:
        pass
    try:
        from core import business_context as bc
        bc._card_cache.pop(biz_id, None)
    except Exception:
        pass


async def connect(biz_id: str, shop: str) -> dict:
    """Link the business to `shop` and open Shopify's approval page. → {url, shop, connected}"""
    _store(biz_id)
    s = client.clean_shop(shop)
    if not s:
        raise client.ShopifyError("That isn't a Shopify store address. It looks like your-store.myshopify.com.")
    already = await client.connected(s)
    _save_link(biz_id, shop=s, linked=time.time(), error="")
    if already:
        return {"shop": s, "connected": True, "url": ""}
    res = await client.start(s)
    return {"shop": s, "connected": False, "url": res["url"]}


async def unlink(biz_id: str, forget_token: bool = True) -> dict:
    s = _store(biz_id)
    lk = link(biz_id)
    if lk.get("shop") and forget_token:
        try:
            await client.disconnect(lk["shop"])
        except client.ShopifyError as e:
            log.warning("Shopify disconnect: %s", e)
    settings = dict(s.business().get("settings") or {})
    settings.pop("shopify", None)
    s.patch_business(settings=settings)
    from .customers import COLL_CHECKOUTS
    for coll in (COLL_INFO, COLL_PRODUCTS, COLL_ORDERS, COLL_CHECKOUTS):   # shopper data goes with the link
        s.replace(coll, [])
    _drop_shopify_metrics(s, keep=set())
    _push(biz_id)
    return {"ok": True}


async def status(biz_id: str) -> dict:
    """{shop, connected, last_sync, error, summary} for the UI."""
    lk = link(biz_id)
    out = {"shop": lk.get("shop", ""), "connected": False, "last_sync": lk.get("last_sync"), "error": lk.get("error", ""),
           "customers_error": lk.get("customers_error", ""),
           "event_topics": lk.get("event_topics") or [], "events_refused": lk.get("events_refused") or []}
    if lk.get("shop"):
        try:
            out["connected"] = await client.connected(lk["shop"])
        except client.ShopifyError as e:
            out["error"] = str(e)
        info = _store(biz_id).get(COLL_INFO, "info") or {}
        out["summary"] = info.get("summary") or {}
        out["name"] = info.get("name", "")
    return out


# ── sync ────────────────────────────────────────────────────────────────────
def _money(m) -> float:
    try:
        return round(float(((m or {}).get("shopMoney") or {}).get("amount") or 0), 2)
    except (TypeError, ValueError):
        return 0.0


def _num_id(gid: str) -> str:
    return str(gid or "").rsplit("/", 1)[-1]


async def _pages(shop: str, name: str, key: str, first: int, max_pages: int, extra: dict | None = None) -> list[dict]:
    out, after = [], None
    for _ in range(max_pages):
        v = {"first": first, **(extra or {})}
        if after:
            v["after"] = after
        data = await client.op(shop, name, v)
        conn = data.get(key) or {}
        out.extend(conn.get("nodes") or [])
        page = conn.get("pageInfo") or {}
        if not page.get("hasNextPage"):
            break
        after = page.get("endCursor")
    return out


def _product(n: dict) -> dict:
    variants = []
    for v in ((n.get("variants") or {}).get("nodes") or []):
        variants.append({
            "id": _num_id(v.get("id")), "title": v.get("title") or "", "sku": v.get("sku") or "",
            "price": float(v.get("price") or 0), "compare_at": float(v["compareAtPrice"]) if v.get("compareAtPrice") else None,
            "stock": v.get("inventoryQuantity"), "tracked": bool((v.get("inventoryItem") or {}).get("tracked")),
            "inventory_item": _num_id((v.get("inventoryItem") or {}).get("id") or ""),
        })
    seo = n.get("seo") or {}
    img = (((n.get("featuredMedia") or {}).get("preview") or {}).get("image") or {})
    pr = n.get("priceRangeV2") or {}
    return {
        "id": _num_id(n.get("id")), "gid": n.get("id"), "title": n.get("title") or "", "handle": n.get("handle") or "",
        "status": (n.get("status") or "").lower(), "type": n.get("productType") or "", "vendor": n.get("vendor") or "",
        "tags": n.get("tags") or [], "stock": n.get("totalInventory"), "tracks": bool(n.get("tracksInventory")),
        "description": n.get("description") or "", "seo_title": seo.get("title") or "", "seo_description": seo.get("description") or "",
        "url": n.get("onlineStoreUrl") or "", "image": img.get("url") or "",
        "price_min": float(((pr.get("minVariantPrice") or {}).get("amount")) or 0),
        "price_max": float(((pr.get("maxVariantPrice") or {}).get("amount")) or 0),
        "updated_at": n.get("updatedAt") or "", "created_at": n.get("createdAt") or "",
        "variants": variants,
    }


def _order(n: dict) -> dict:
    items = []
    for li in ((n.get("lineItems") or {}).get("nodes") or []):
        items.append({"title": li.get("title") or "", "variant": li.get("variantTitle") or "", "sku": li.get("sku") or "",
                      "qty": int(li.get("quantity") or 0), "product": _num_id((li.get("product") or {}).get("id")),
                      "price": _money(li.get("originalUnitPriceSet"))})
    return {
        "id": _num_id(n.get("id")), "name": n.get("name") or "", "created_at": n.get("createdAt") or "",
        "cancelled": bool(n.get("cancelledAt")), "test": bool(n.get("test")),
        "financial": (n.get("displayFinancialStatus") or "").lower(),
        "fulfillment": (n.get("displayFulfillmentStatus") or "").lower(),
        "items_count": int(n.get("currentSubtotalLineItemsQuantity") or 0),
        "total": _money(n.get("totalPriceSet")), "current_total": _money(n.get("currentTotalPriceSet")),
        "refunded": _money(n.get("totalRefundedSet")),
        "currency": ((n.get("totalPriceSet") or {}).get("shopMoney") or {}).get("currencyCode") or "",
        "items": items,
    }


def _local_day(iso: str, tz) -> str:
    try:
        t = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (t.astimezone(tz) if tz else t).date().isoformat()
    except ValueError:
        return ""


def _counts(o: dict, dev_store: bool) -> bool:
    """Does this order count as a sale? Cancelled never; test orders only on a development store."""
    return not o["cancelled"] and (dev_store or not o["test"])


def summarize(info: dict, products: list[dict], orders: list[dict], tz=None) -> dict:
    dev = bool(info.get("dev_store"))
    today = dt.datetime.now(tz).date() if tz else dt.date.today()

    def window(days: int) -> dict:
        start = (today - dt.timedelta(days=days - 1)).isoformat()
        sel = [o for o in orders if _counts(o, dev) and _local_day(o["created_at"], tz) >= start]
        return {"orders": len(sel), "revenue": round(sum(o["current_total"] for o in sel), 2),
                "items": sum(o["items_count"] for o in sel)}

    sold = defaultdict(lambda: {"qty": 0, "revenue": 0.0, "title": ""})
    start30 = (today - dt.timedelta(days=29)).isoformat()
    for o in orders:
        if _counts(o, dev) and _local_day(o["created_at"], tz) >= start30:
            for li in o["items"]:
                k = li["product"] or li["title"]
                sold[k]["qty"] += li["qty"]
                sold[k]["revenue"] += li["qty"] * li["price"]
                sold[k]["title"] = sold[k]["title"] or li["title"]
    top = sorted(sold.items(), key=lambda kv: -kv[1]["qty"])[:5]
    active_ids = {p["id"] for p in products if p["status"] == "active"}
    sold_ids = {k for k, v in sold.items() if v["qty"]}
    low = []
    for p in products:
        if p["status"] != "active":
            continue
        for v in p["variants"]:
            if v["tracked"] and v["stock"] is not None and v["stock"] <= LOW_STOCK:
                low.append({"product": p["title"], "variant": "" if v["title"] == "Default Title" else v["title"],
                            "stock": v["stock"], "sku": v["sku"]})
    low.sort(key=lambda x: x["stock"])
    unshipped = [o for o in orders if _counts(o, dev) and o["fulfillment"] in ("unfulfilled", "partially_fulfilled")
                 and o["financial"] in ("paid", "partially_paid", "partially_refunded")]
    thin = [p["title"] for p in products if p["status"] == "active" and len(p["description"]) < 40]
    return {
        "currency": info.get("currency", ""),
        "products": len(products), "active": len(active_ids),
        "draft": sum(1 for p in products if p["status"] == "draft"),
        "archived": sum(1 for p in products if p["status"] == "archived"),
        "last_7": window(7), "last_30": window(30),
        "orders_synced": len(orders),
        "top_30": [{"title": v["title"], "qty": v["qty"], "revenue": round(v["revenue"], 2)} for _, v in top],
        "no_sales_30": len(active_ids - sold_ids) if orders else None,
        "low_stock": low[:20], "low_stock_count": len(low),
        "unshipped": [{"name": o["name"], "created_at": o["created_at"], "total": o["current_total"]} for o in unshipped[:20]],
        "unshipped_count": len(unshipped),
        "thin_descriptions": thin[:20], "thin_count": len(thin),
        "test_orders_counted": dev,
    }


def _drop_shopify_metrics(s, keep: set[str]) -> None:
    from core.biz import metrics as MX
    for r in s.all(MX.COLL, limit=5000):
        if r.get("source") == "shopify" and r.get("id", "").startswith(METRIC_PREFIX) and r["id"] not in keep:
            s.drop(MX.COLL, r["id"])


def _revenue(s, orders: list[dict], info: dict, tz) -> dict:
    """One revenue-log entry per day with sales (source "shopify"). Days the owner logged by hand are skipped."""
    from core.biz import metrics as MX
    dev = bool(info.get("dev_store"))
    days: dict[str, dict] = defaultdict(lambda: {"revenue": 0.0, "orders": 0})
    for o in orders:
        if _counts(o, dev):
            d = _local_day(o["created_at"], tz)
            if d:
                days[d]["revenue"] += o["current_total"]
                days[d]["orders"] += 1
    manual = {r.get("date") for r in s.all(MX.COLL, limit=5000) if r.get("source") != "shopify"}
    keep, skipped = set(), []
    for day, v in sorted(days.items()):
        if day in manual:
            skipped.append(day)
            continue
        mid = f"{METRIC_PREFIX}{day}"
        keep.add(mid)
        old = s.get(MX.COLL, mid) or {}
        s.put(MX.COLL, {"id": mid, "created": old.get("created") or time.time(), "date": day,
                        "revenue": round(v["revenue"], 2), "orders": v["orders"],
                        "currency": info.get("currency") or "USD",
                        "note": "From Shopify" + (" (includes test orders: development store)" if dev else ""),
                        "source": "shopify"})
    _drop_shopify_metrics(s, keep)
    return {"days": len(keep), "skipped_manual_days": skipped}


async def sync(biz_id: str) -> dict:
    """Pull the linked store into the business. → the summary (raises ShopifyError)."""
    lk = link(biz_id)
    shop = lk.get("shop")
    if not shop:
        raise client.ShopifyError("This business isn't linked to a Shopify store yet.")
    if biz_id in _running:
        raise client.ShopifyError("A Shopify sync is already running for this business.")
    _running.add(biz_id)
    s = _store(biz_id)
    started = time.time()
    try:
        raw = (await client.op(shop, Q.SHOP_INFO)).get("shop") or {}
        plan = raw.get("plan") or {}
        info = {"id": "info", "name": raw.get("name") or "", "domain": raw.get("myshopifyDomain") or shop,
                "currency": raw.get("currencyCode") or "", "timezone": raw.get("ianaTimezone") or "",
                "url": (raw.get("primaryDomain") or {}).get("url") or "",
                "dev_store": bool(plan.get("partnerDevelopment")), "plus": bool(plan.get("shopifyPlus"))}
        tz = None
        if info["timezone"]:
            try:
                from zoneinfo import ZoneInfo
                tz = ZoneInfo(info["timezone"])
            except Exception:
                tz = None
        products = [_product(n) for n in await _pages(shop, Q.PRODUCTS, "products", Q.PAGE_PRODUCTS, Q.MAX_PRODUCT_PAGES)]
        since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=Q.ORDER_DAYS)).date().isoformat()
        orders = [_order(n) for n in await _pages(shop, Q.ORDERS, "orders", Q.PAGE_ORDERS, Q.MAX_ORDER_PAGES,
                                                  {"query": f"created_at:>={since}"})]
        info["summary"] = summarize(info, products, orders, tz)
        info["synced_at"] = time.time()
        s.replace(COLL_PRODUCTS, products)
        s.replace(COLL_ORDERS, orders)
        s.replace(COLL_INFO, [info])
        rev = _revenue(s, orders, info, tz)
        info["summary"]["revenue_log"] = rev
        s.put(COLL_INFO, info)
        _save_link(biz_id, last_sync=info["synced_at"], error="")
        if not link(biz_id).get("hook_id"):
            await ensure_events(biz_id)
        try:                                    # Phase 4: abandoned checkouts (needs protected customer data)
            from . import customers as CU
            cs = await CU.sync_checkouts(biz_id)
            info["summary"]["checkouts"] = cs
            s.put(COLL_INFO, info)
            _save_link(biz_id, customers_error="")
        except Exception as e:
            from . import customers as CU
            _save_link(biz_id, customers_error=(CU._access_problem(e) or str(e))[:300])
        try:
            from core.biz.manager import manager
            sm = info["summary"]
            manager.emit(biz_id, "system", "shopify_sync", "done",
                         f"Shopify synced: {sm['products']} products, {sm['orders_synced']} orders (last {Q.ORDER_DAYS} days)",
                         {"shop": shop, "seconds": round(time.time() - started, 1)}, actor="system")
        except Exception:
            pass
        return info["summary"]
    except client.ShopifyError as e:
        _save_link(biz_id, error=str(e)[:300], reconnect=bool(e.reconnect))
        if e.reconnect and "isn't connected" in str(e):
            # the app was uninstalled in Shopify (the gateway already deleted the key): shopper data goes too
            from .customers import COLL_CHECKOUTS
            _store(biz_id).replace(COLL_CHECKOUTS, [])
        raise
    finally:
        _running.discard(biz_id)


# ── store events (Phase 2) ──────────────────────────────────────────────────
# Shopify posts orders, refunds, stock and product changes to the website's
# gateway, which files them in the shared event queue under this install's
# 'shopify' hook. core/triggers.py pulls them every 30 s: automations with a
# Shopify trigger run, and on_event() below keeps the synced copy fresh and
# puts the event on the business's activity feed.

EVENT_SYNC_DELAY = 20          # seconds: a burst of events becomes one sync
_pending: set[str] = set()


async def ensure_events(biz_id: str) -> dict:
    """Ask the gateway to send this store's events to us. Never raises."""
    lk = link(biz_id)
    if not lk.get("shop"):
        return {}
    try:
        res = await client.events(lk["shop"])
    except client.ShopifyError as e:
        log.info("Shopify events setup: %s", e)
        _save_link(biz_id, events_error=str(e)[:200])
        return {}
    _save_link(biz_id, hook_id=res.get("hook_id", ""), event_topics=res.get("topics") or [],
               events_refused=[r.get("topic") for r in res.get("refused") or []], events_error="")
    if res.get("refused"):
        log.info("Shopify refused some webhook topics: %s", res["refused"])
    return res


def linked() -> list[tuple[str, dict]]:
    """(business id, link) for every business linked to a store."""
    out = []
    try:
        from core.biz import store as st
        ids = st.list_ids()
    except Exception:
        return out
    for bid in ids:
        try:
            lk = link(bid)
        except Exception:
            continue
        if lk.get("shop"):
            out.append((bid, lk))
    return out


def any_linked() -> bool:
    return bool(linked())


def event_line(topic: str, body: dict) -> str:
    """One short line for a store event, for feeds, alerts and the agent."""
    b = body or {}
    cur = b.get("currency") or ""
    money = lambda v: f"{cur} {float(v):,.2f}".strip() if v not in (None, "") else ""
    if topic.startswith("orders/"):
        verb = {"orders/create": "New order", "orders/paid": "Order paid", "orders/fulfilled": "Order shipped"}.get(topic, "Order")
        items = sum(int(i.get("qty") or 0) for i in b.get("items") or [])
        bits = [money(b.get("total")), f"{items} item{'s' if items != 1 else ''}" if items else "", "test" if b.get("test") else ""]
        return f"{verb} {b.get('name') or ''}".strip() + (" · " + ", ".join(x for x in bits if x) if any(bits) else "")
    if topic == "refunds/create":
        return "Refund" + (f" of {money(b.get('amount'))}" if b.get("amount") else "") + \
               (f" on order {b.get('order_id')}" if b.get("order_id") else "")
    if topic == "inventory_levels/update":
        name = " — ".join(x for x in (b.get("product"), None if b.get("variant") in (None, "Default Title") else b.get("variant")) if x)
        return f"Stock for {name or 'an item'} is now {b.get('available')}"
    if topic == "products/update":
        return f"Product updated: {b.get('title') or 'a product'}"
    return f"Store event: {topic}"


def on_event(event: dict) -> None:
    """A pulled store event: note it on each linked business and refresh its copy soon."""
    p = event.get("payload") or {}
    topic, shop = str(p.get("topic") or ""), client.clean_shop(p.get("shop") or "")
    if not topic or not shop:
        return
    if topic.startswith("customers/"):          # Shopify privacy requests (Phase 4)
        from . import customers as CU
        CU.on_privacy(event)
        return
    for bid, lk in linked():
        if lk.get("shop") != shop:
            continue
        try:
            from core.biz.manager import manager
            manager.emit(bid, "system", "shopify_event", "done", event_line(topic, p.get("body") or {}),
                         {"topic": topic, "shop": shop}, actor="system")
        except Exception:
            pass
        if bid not in _pending and bid not in _running:
            _pending.add(bid)
            try:
                asyncio.get_running_loop().create_task(_sync_soon(bid))
            except RuntimeError:
                _pending.discard(bid)


async def _sync_soon(biz_id: str) -> None:
    try:
        await asyncio.sleep(EVENT_SYNC_DELAY)
        await sync(biz_id)
    except Exception as e:
        log.info("Shopify sync after event: %s", e)
    finally:
        _pending.discard(biz_id)


# ── answers from the synced copy ────────────────────────────────────────────
def _info(s) -> dict:
    return s.get(COLL_INFO, "info") or {}


def _n(n, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _m(v: float, cur: str) -> str:
    return f"{cur} {v:,.2f}".strip()


def card_line(biz_id: str) -> str:
    """One line for the business card ('' when no store is linked or synced)."""
    try:
        s = _store(biz_id)
    except client.ShopifyError:
        return ""
    lk = dict((s.business().get("settings") or {}).get("shopify") or {})
    if not lk.get("shop"):
        return ""
    info = _info(s)
    sm = info.get("summary") or {}
    if not sm:
        return f"Shopify store: {lk['shop']} (linked, not synced yet — shopify_store action=sync)."
    cur = sm.get("currency", "")
    l7, l30 = sm.get("last_7") or {}, sm.get("last_30") or {}
    age = int((time.time() - float(info.get("synced_at") or 0)) / 3600)
    return (f"Shopify store: {info.get('name') or lk['shop']} ({lk['shop']}{', development store' if info.get('dev_store') else ''}). "
            f"{_n(sm['active'], 'active product')} ({_n(sm['draft'], 'draft')}). Last 7 days {_n(l7.get('orders', 0), 'order')}, "
            f"{_m(l7.get('revenue', 0), cur)}; last 30 days {_n(l30.get('orders', 0), 'order')}, {_m(l30.get('revenue', 0), cur)}. "
            f"{_n(sm.get('unshipped_count', 0), 'paid order')} waiting to ship, {_n(sm.get('low_stock_count', 0), 'variant')} low on stock. "
            f"Synced {age} h ago. Detail: business_context section=store, or the shopify_store tool.")


def section_text(biz_id: str, limit: int = 25) -> str:
    try:
        s = _store(biz_id)
    except client.ShopifyError as e:
        return str(e)
    lk = link(biz_id)
    if not lk.get("shop"):
        return ("No Shopify store linked. The owner connects one in Business Builder › Settings › Shopify store "
                "(or ask them for the store's address and use shopify_store action=connect).")
    info = _info(s)
    sm = info.get("summary") or {}
    if not sm:
        return f"Shopify store {lk['shop']} is linked but hasn't synced yet. Run shopify_store action=sync."
    cur = sm.get("currency", "")
    out = [card_line(biz_id), ""]
    if sm.get("test_orders_counted"):
        out.append("Note: this is a development store, so its test orders are counted as sales.")
    out.append("Best sellers, last 30 days:" if sm.get("top_30") else "No sales in the last 30 days.")
    for t in sm.get("top_30") or []:
        out.append(f"- {t['title']}: {t['qty']} sold, {_m(t['revenue'], cur)}")
    if sm.get("no_sales_30") is not None:
        out.append(f"Active products with no sales in 30 days: {sm['no_sales_30']}.")
    if sm.get("low_stock"):
        out.append(f"Low stock (≤{LOW_STOCK}):")
        out += [f"- {x['product']}{' — ' + x['variant'] if x['variant'] else ''}: {x['stock']} left" for x in sm["low_stock"][:limit]]
    if sm.get("unshipped"):
        out.append("Paid orders waiting to ship:")
        out += [f"- {o['name']} ({o['created_at'][:10]}): {_m(o['total'], cur)}" for o in sm["unshipped"][:limit]]
    if sm.get("thin_descriptions"):
        out.append("Active products with very short descriptions: " + ", ".join(sm["thin_descriptions"][:limit]) + ".")
    rv = sm.get("revenue_log") or {}
    if rv.get("skipped_manual_days"):
        out.append("Revenue log: Shopify days skipped because the owner logged them by hand: "
                   + ", ".join(rv["skipped_manual_days"][:10]) + ".")
    return "\n".join(out)


def report(biz_id: str, days: int = 7) -> str:
    s = _store(biz_id)
    info = _info(s)
    sm = info.get("summary") or {}
    if not sm:
        return section_text(biz_id)
    days = max(1, min(int(days or 7), Q.ORDER_DAYS))
    tz = None
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(info["timezone"]) if info.get("timezone") else None
    except Exception:
        pass
    orders = s.all(COLL_ORDERS, limit=5000)
    dev = bool(info.get("dev_store"))
    today = dt.datetime.now(tz).date() if tz else dt.date.today()
    start = (today - dt.timedelta(days=days - 1)).isoformat()
    sel = [o for o in orders if _counts(o, dev) and _local_day(o["created_at"], tz) >= start]
    cur = sm.get("currency", "")
    per_day = defaultdict(lambda: [0, 0.0])
    for o in sel:
        d = _local_day(o["created_at"], tz)
        per_day[d][0] += 1
        per_day[d][1] += o["current_total"]
    rev = sum(o["current_total"] for o in sel)
    refunds = sum(o["refunded"] for o in sel)
    out = [f"{info.get('name') or info.get('domain')} — last {days} day(s) ({start} to {today.isoformat()}), "
           f"synced {time.strftime('%Y-%m-%d %H:%M', time.localtime(float(info.get('synced_at') or 0)))}:",
           f"{_n(len(sel), 'order')}, {_m(rev, cur)} after refunds ({_m(refunds, cur)} refunded), "
           f"average order {_m(rev / len(sel), cur) if sel else '—'}."]
    if dev:
        out.append("(Development store: test orders are counted.)")
    for d in sorted(per_day):
        out.append(f"- {d}: {_n(per_day[d][0], 'order')}, {_m(per_day[d][1], cur)}")
    return "\n".join(out)


def find(biz_id: str, kind: str, query: str = "", limit: int = 20) -> str:
    s = _store(biz_id)
    q = (query or "").lower().strip()
    limit = max(1, min(int(limit or 20), 100))
    info = _info(s)
    cur = (info.get("summary") or {}).get("currency", "")
    if kind == "orders":
        rows = s.all(COLL_ORDERS, limit=5000)
        if q:
            rows = [o for o in rows if q in o["name"].lower() or q in o["financial"] or q in o["fulfillment"]
                    or any(q in li["title"].lower() for li in o["items"])]
        rows.sort(key=lambda o: o["created_at"], reverse=True)
        if not rows:
            return "No synced orders matched."
        return f"{len(rows)} order(s), newest first:\n" + "\n".join(
            f"- {o['name']} {o['created_at'][:10]}: {_m(o['current_total'], cur)}, {o['financial']}, {o['fulfillment']}"
            f"{', cancelled' if o['cancelled'] else ''}{', test' if o['test'] else ''} — "
            + ", ".join(f"{li['qty']}× {li['title']}" for li in o["items"][:5]) for o in rows[:limit])
    rows = s.all(COLL_PRODUCTS, limit=5000)
    if q:
        rows = [p for p in rows if q in p["title"].lower() or q in p["type"].lower() or q in p["status"]
                or any(q in str(t).lower() for t in p["tags"]) or any(q in v["sku"].lower() for v in p["variants"])]
    rows.sort(key=lambda p: p["title"])
    if not rows:
        return "No synced products matched."
    return f"{len(rows)} product(s):\n" + "\n".join(
        f"- {p['title']} (id {p['id']}, {p['status']}, {p['type'] or 'no type'}): "
        f"{_m(p['price_min'], cur)}{'–' + _m(p['price_max'], cur) if p['price_max'] != p['price_min'] else ''}, "
        f"stock {p['stock'] if p['stock'] is not None else '—'}" for p in rows[:limit])


def product(biz_id: str, ref: str) -> str:
    s = _store(biz_id)
    r = (ref or "").strip().lower()
    rows = s.all(COLL_PRODUCTS, limit=5000)
    p = next((x for x in rows if x["id"] == r or x["handle"] == r), None) or \
        next((x for x in rows if r and r in x["title"].lower()), None)
    if not p:
        return "No synced product matched that. Try shopify_store action=find."
    cur = (_info(s).get("summary") or {}).get("currency", "")
    lines = [f"{p['title']} (id {p['id']}, handle {p['handle']}, {p['status']})",
             f"Type: {p['type'] or '—'} · Vendor: {p['vendor'] or '—'} · Tags: {', '.join(p['tags']) or '—'}",
             f"Description: {p['description'] or '(none)'}",
             f"SEO title: {p['seo_title'] or '(not set)'} · SEO description: {p['seo_description'] or '(not set)'}",
             f"Store page: {p['url'] or '(not published)'}", "Variants:"]
    for v in p["variants"]:
        lines.append(f"- {v['title']} (SKU {v['sku'] or '—'}): {_m(v['price'], cur)}"
                     f"{' (was ' + _m(v['compare_at'], cur) + ')' if v['compare_at'] else ''}, "
                     f"stock {v['stock'] if v['tracked'] and v['stock'] is not None else 'not tracked'}")
    return "\n".join(lines)
