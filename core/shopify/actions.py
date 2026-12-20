"""
Shopify store work (Phase 3): every change Canto makes to the store goes
through the owner's approval, is checked again right before it runs, and is
logged with what's needed to take it back.

  plan(kind, …)     reads the live store and works out exactly what would
                    change (before → after). Nothing is written.
  propose(…)        plan + an approval card in Business Builder › Approvals.
  execute(kind, p)  called by core/biz/approvals once the owner says yes:
                    re-checks that the store still looks like the card said,
                    makes the change, records it in core/changes (Run history)
                    with an undo step, and refreshes the synced copy.
  undo_apply(u)     Run history › Undo: puts the old value back, refusing if
                    someone changed it again since (unless forced).

Kinds:
  shopify_product_copy  title, description, SEO title / description
  shopify_product_new   a new product, always created as a DRAFT, optional images
  shopify_publish       a draft goes live (status active + Online Store)
  shopify_inventory     set stock for one variant at one location
  shopify_price         price / compare-at price            (owner-only, always)
  shopify_discount      a discount code with an end date    (owner-only, always)
  shopify_fulfil        mark an order shipped with the owner's tracking number

Not here on purpose: refunds, cancelling orders, deleting products, themes,
customer emails (Phase 4, needs protected customer data).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import html
import mimetypes
import os
import re
import time

from utils.logger import get_logger

from . import client, queries as Q

log = get_logger(__name__)

KINDS = {
    "shopify_product_copy": "Product text",
    "shopify_product_new": "New product (draft)",
    "shopify_publish": "Publish a product",
    "shopify_inventory": "Stock level",
    "shopify_price": "Price change",
    "shopify_discount": "Discount code",
    "shopify_fulfil": "Mark as shipped",
}
OWNER_ONLY = {"shopify_price", "shopify_discount"}
MAX_IMAGES = 6


class StoreActionError(RuntimeError):
    pass


# ── small helpers ───────────────────────────────────────────────────────────
def _gid(kind: str, v) -> str:
    v = str(v or "").strip()
    if v.startswith("gid://shopify/"):
        return v
    return f"gid://shopify/{kind}/{re.sub(r'[^0-9]', '', v)}" if re.sub(r"[^0-9]", "", v) else ""


def _num(gid: str) -> str:
    return str(gid or "").rsplit("/", 1)[-1]


def _link(biz_id: str) -> dict:
    from . import sync as SH
    lk = SH.link(biz_id)
    if not lk.get("shop"):
        raise StoreActionError("This business isn't linked to a Shopify store. Connect it in Business Builder › Settings › Shopify store.")
    return lk


def _currency(biz_id: str) -> str:
    from . import sync as SH
    try:
        return ((SH._info(SH._store(biz_id)).get("summary") or {}).get("currency")) or ""
    except Exception:
        return ""


def _errors(data: dict, root: str) -> list[str]:
    node = (data or {}).get(root) or {}
    return [str(e.get("message") or e) for e in (node.get("userErrors") or [])]


async def _write(shop: str, op: str, variables: dict, root: str) -> dict:
    data = await client.op(shop, op, variables)
    errs = _errors(data, root)
    if errs:
        raise StoreActionError("Shopify refused it: " + "; ".join(errs)[:400])
    if not isinstance((data or {}).get(root), dict):
        # GraphQL can answer 200 with the field null and the reason only in top-level errors
        raise StoreActionError("Shopify didn't make the change (it gave no confirmation). Nothing was changed.")
    return data[root]


def same_text(a: str, b: str) -> bool:
    """Same description once HTML and spacing are set aside (Shopify re-flows the HTML it stores)."""
    return " ".join(plain(a).split()) == " ".join(plain(b).split())


def plain(text_or_html: str) -> str:
    """What a description says, without HTML (for cards and comparisons)."""
    t = re.sub(r"<(br|/p|/li|/h\d)\s*/?>", "\n", str(text_or_html or ""), flags=re.I)
    t = re.sub(r"<li[^>]*>", "• ", t, flags=re.I)
    t = html.unescape(re.sub(r"<[^>]+>", "", t))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", t)).strip()


_BAD_TAGS = re.compile(r"<\s*(script|style|iframe|object|embed|form|input|button|link|meta)\b[^>]*>.*?<\s*/\s*\1\s*>|"
                       r"<\s*(script|style|iframe|object|embed|form|input|button|link|meta)\b[^>]*/?>", re.I | re.S)


def to_html(text: str) -> str:
    """Owner/Canto text → safe description HTML. Plain text becomes paragraphs and lists;
    HTML is kept but scripts, frames, forms and event handlers are removed."""
    t = str(text or "").strip()
    if re.search(r"<(p|ul|ol|li|h[1-6]|strong|em|br)\b", t, re.I):
        t = _BAD_TAGS.sub("", t)
        t = re.sub(r"\s(on\w+|style)\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", t, flags=re.I)
        t = re.sub(r"(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2", r'\1="#"', t, flags=re.I)
        return t
    out, items = [], []
    for block in re.split(r"\n\s*\n", t):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if lines and all(re.match(r"^[-*•]\s+", l) for l in lines):
            items = [html.escape(re.sub(r"^[-*•]\s+", "", l)) for l in lines]
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
        elif lines:
            out.append("<p>" + "<br>".join(html.escape(l) for l in lines) + "</p>")
    return "".join(out)


async def live_product(shop: str, ref_gid: str) -> dict:
    p = (await client.op(shop, Q.PRODUCT_GET, {"id": ref_gid})).get("product")
    if not p:
        raise StoreActionError("That product isn't in the store any more.")
    return p


def resolve_product(biz_id: str, ref: str) -> dict:
    """A synced product by id, handle or title (exact first, then contains)."""
    from . import sync as SH
    rows = SH._store(biz_id).all(SH.COLL_PRODUCTS, limit=5000)
    r = str(ref or "").strip()
    rid = _num(r) if r.startswith("gid://") else r
    low = r.lower()
    p = next((x for x in rows if x["id"] == rid or x["handle"] == low), None) or \
        next((x for x in rows if x["title"].lower() == low), None)
    if not p:
        hits = [x for x in rows if low and low in x["title"].lower()]
        if len(hits) > 1:
            raise StoreActionError("More than one product matches: " + ", ".join(h["title"] for h in hits[:6]) + ". Be more specific.")
        p = hits[0] if hits else None
    if not p:
        raise StoreActionError(f"No product matches “{ref}”. Sync the store or use the product's exact title.")
    return p


def _pick_variant(variants: list[dict], ref: str | None) -> dict:
    if len(variants) == 1 and not ref:
        return variants[0]
    r = str(ref or "").strip().lower()
    if not r:
        raise StoreActionError("This product has several variants: " + ", ".join(v["title"] for v in variants) + ". Say which one.")
    v = next((v for v in variants if _num(v["id"]) == _num(r) or (v.get("sku") or "").lower() == r or v["title"].lower() == r), None) or \
        next((v for v in variants if r in v["title"].lower()), None)
    if not v:
        raise StoreActionError("No variant matches “%s”. Variants: %s." % (ref, ", ".join(x["title"] for x in variants)))
    return v


# ── plans (read only) ───────────────────────────────────────────────────────
async def plan(biz_id: str, kind: str, **kw) -> dict:
    """→ {kind, title, payload, changes: [{label, before, after}]}"""
    if kind not in KINDS:
        raise StoreActionError(f"Unknown store action {kind}.")
    lk = _link(biz_id)
    fn = globals()["_plan_" + kind.split("_", 1)[1]]
    out = await fn(biz_id, lk["shop"], **{k: v for k, v in kw.items() if v is not None})
    out["payload"]["shop"] = lk["shop"]
    out["kind"] = kind
    return out


async def _plan_product_copy(biz_id, shop, product, title=None, description=None, seo_title=None, seo_description=None):
    loc = resolve_product(biz_id, product)
    p = await live_product(shop, _gid("Product", loc["id"]))
    seo = p.get("seo") or {}
    fields = []
    if title is not None and title.strip() and title.strip() != p["title"]:
        fields.append(("title", "Title", p["title"], title.strip()[:255]))
    if description is not None and description.strip():
        new_html = to_html(description)[:60000]
        if not same_text(new_html, p.get("descriptionHtml")):
            fields.append(("descriptionHtml", "Description", p.get("descriptionHtml") or "", new_html))
    if seo_title is not None and seo_title.strip() != (seo.get("title") or ""):
        fields.append(("seoTitle", "Search title", seo.get("title") or "", seo_title.strip()[:70]))
    if seo_description is not None and seo_description.strip() != (seo.get("description") or ""):
        fields.append(("seoDescription", "Search description", seo.get("description") or "", seo_description.strip()[:320]))
    if not fields:
        raise StoreActionError("Nothing would change: the store already has that text.")
    return {"title": f"Update the text of {p['title']}",
            "payload": {"product_id": p["id"], "product_title": p["title"], "updated_at": p.get("updatedAt"),
                        "fields": [{"key": k, "before": b, "after": a} for k, _, b, a in fields]},
            "changes": [{"label": l, "before": plain(b) if k == "descriptionHtml" else b,
                         "after": plain(a) if k == "descriptionHtml" else a} for k, l, b, a in fields]}


async def _plan_product_new(biz_id, shop, title, description="", price=None, compare_at=None, product_type="", vendor="",
                            tags=None, seo_title="", seo_description="", images=None):
    if not str(title or "").strip():
        raise StoreActionError("A new product needs a title.")
    pr = _money_str(price, "price", required=True)
    ca = _money_str(compare_at, "compare-at price") if compare_at not in (None, "") else None
    imgs = []
    for im in (images or [])[:MAX_IMAGES]:
        path = im.get("path") if isinstance(im, dict) else str(im)
        if not path or not os.path.isfile(path):
            raise StoreActionError(f"Image not found: {path}")
        imgs.append({"path": path, "alt": (im.get("alt") if isinstance(im, dict) else "") or title})
    tg = [str(t)[:60] for t in (tags or [])][:40]
    cur = _currency(biz_id)
    changes = [{"label": "Title", "before": "", "after": title.strip()},
               {"label": "Price", "before": "", "after": f"{cur} {pr}".strip() + (f" (was {ca})" if ca else "")},
               {"label": "Description", "before": "", "after": plain(to_html(description))}]
    if product_type:
        changes.append({"label": "Type", "before": "", "after": product_type})
    if imgs:
        changes.append({"label": "Pictures", "before": "", "after": ", ".join(os.path.basename(i["path"]) for i in imgs)})
    changes.append({"label": "Status", "before": "", "after": "Draft (not visible to shoppers until you publish it)"})
    return {"title": f"Add a new product: {title.strip()[:80]} (draft)",
            "payload": {"title": title.strip()[:255], "descriptionHtml": to_html(description), "price": pr, "compare_at": ca,
                        "product_type": product_type[:255], "vendor": vendor[:255], "tags": tg,
                        "seo_title": seo_title[:70], "seo_description": seo_description[:320], "images": imgs},
            "changes": changes}


async def _plan_publish(biz_id, shop, product):
    loc = resolve_product(biz_id, product)
    p = await live_product(shop, _gid("Product", loc["id"]))
    online = await _online_store(shop)
    if p["status"] == "ACTIVE" and p.get("onlineStoreUrl"):
        raise StoreActionError(f"{p['title']} is already live in the online store.")
    return {"title": f"Publish {p['title']} to your store",
            "payload": {"product_id": p["id"], "product_title": p["title"], "status_before": p["status"],
                        "publication_id": online, "was_online": bool(p.get("onlineStoreUrl"))},
            "changes": [{"label": "Status", "before": p["status"].title(), "after": "Active"},
                        {"label": "Online Store", "before": "Not shown" if not p.get("onlineStoreUrl") else "Shown",
                         "after": "Shown" if online else "Unchanged (no Online Store channel found)"}]}


async def _plan_inventory(biz_id, shop, product, quantity, variant=None, location=None):
    loc = resolve_product(biz_id, product)
    p = await live_product(shop, _gid("Product", loc["id"]))
    v = _pick_variant((p.get("variants") or {}).get("nodes") or [], variant)
    item = (v.get("inventoryItem") or {}).get("id")
    if not item:
        raise StoreActionError("Shopify didn't return the stock item for that variant.")
    if not (v.get("inventoryItem") or {}).get("tracked"):
        raise StoreActionError(f"Shopify doesn't track stock for {p['title']} — {v['title']}. Turn on “Track quantity” in Shopify first.")
    try:
        qty = int(quantity)
    except (TypeError, ValueError):
        raise StoreActionError("Stock must be a whole number.")
    if not 0 <= qty <= 1_000_000:
        raise StoreActionError("Stock must be between 0 and 1,000,000.")
    inv = (await client.op(shop, Q.INVENTORY_LEVEL, {"id": item})).get("inventoryItem") or {}
    levels = [l for l in ((inv.get("inventoryLevels") or {}).get("nodes") or []) if (l.get("location") or {}).get("id")]
    for l in levels:   # names need read_locations, which CantoWork doesn't ask for
        l["location"]["name"] = l["location"].get("name") or f"location {_num(l['location']['id'])}"
    if not levels:
        raise StoreActionError("That item isn't stocked at any active location.")
    if len(levels) > 1:
        want = str(location or "").lower()
        pick = [l for l in levels if want and (want in l["location"]["name"].lower() or want == _num(l["location"]["id"]))]
        if len(pick) != 1:
            raise StoreActionError("This item is stocked at several locations: " + ", ".join(l["location"]["name"] for l in levels) + ". Say which one.")
        levels = pick
    lv = levels[0]
    before = next((q["quantity"] for q in lv.get("quantities") or [] if q.get("name") == "available"), 0)
    if before == qty:
        raise StoreActionError(f"Stock is already {qty}.")
    name = p["title"] + ("" if v["title"] == "Default Title" else f" — {v['title']}")
    return {"title": f"Set stock for {name} to {qty}",
            "payload": {"product_title": name, "inventory_item_id": item, "location_id": lv["location"]["id"],
                        "location_name": lv["location"]["name"], "before": before, "after": qty},
            "changes": [{"label": f"Available at {lv['location']['name']}", "before": str(before), "after": str(qty)}]}


async def _plan_price(biz_id, shop, product, price=None, compare_at=None, variant=None, all_variants=False):
    loc = resolve_product(biz_id, product)
    p = await live_product(shop, _gid("Product", loc["id"]))
    variants = (p.get("variants") or {}).get("nodes") or []
    targets = variants if all_variants else [_pick_variant(variants, variant)]
    pr = _money_str(price, "price") if price not in (None, "") else None
    clear_ca = compare_at in ("", "none", "remove", 0, "0")
    ca = None if clear_ca else (_money_str(compare_at, "compare-at price") if compare_at is not None else None)
    if pr is None and compare_at is None:
        raise StoreActionError("Give a new price or compare-at price.")
    rows, changes, cur = [], [], _currency(biz_id)
    for v in targets:
        row = {"id": v["id"], "title": v["title"], "price_before": v["price"], "compare_before": v.get("compareAtPrice")}
        if pr is not None and float(pr) != float(v["price"]):
            row["price"] = pr
            changes.append({"label": f"Price{'' if v['title'] == 'Default Title' else ' · ' + v['title']}",
                            "before": f"{cur} {v['price']}".strip(), "after": f"{cur} {pr}".strip()})
        if compare_at is not None:
            new_ca = None if clear_ca else ca
            if (new_ca or None) != (v.get("compareAtPrice") or None):
                row["compareAtPrice"] = new_ca
                changes.append({"label": f"Compare-at{'' if v['title'] == 'Default Title' else ' · ' + v['title']}",
                                "before": v.get("compareAtPrice") or "none", "after": new_ca or "none"})
        if "price" in row or "compareAtPrice" in row:
            rows.append(row)
    if not rows:
        raise StoreActionError("Nothing would change: the prices are already that.")
    return {"title": f"Change the price of {p['title']}",
            "payload": {"product_id": p["id"], "product_title": p["title"], "variants": rows, "currency": cur},
            "changes": changes}


async def _plan_discount(biz_id, shop, code, percentage=None, amount=None, days=7, starts=None, title="",
                         usage_limit=None, once_per_customer=True):
    code = re.sub(r"[^A-Za-z0-9_-]", "", str(code or "")).upper()
    if not 3 <= len(code) <= 40:
        raise StoreActionError("The code must be 3-40 letters or digits, e.g. SPRING15.")
    if (percentage in (None, "")) == (amount in (None, "")):
        raise StoreActionError("Give either a percentage or a fixed amount off.")
    if percentage not in (None, ""):
        pc = float(percentage)
        if not 1 <= pc <= 90:
            raise StoreActionError("A percentage discount must be 1-90%.")
        value = {"percentage": pc}
        shown = f"{pc:g}% off everything"
    else:
        value = {"amount": _money_str(amount, "amount", required=True)}
        shown = f"{_currency(biz_id)} {value['amount']} off the order".strip()
    start = dt.datetime.fromisoformat(starts) if starts else dt.datetime.now(dt.timezone.utc)
    if start.tzinfo is None:
        start = start.replace(tzinfo=dt.timezone.utc)
    days = max(1, min(92, int(days or 7)))
    end = start + dt.timedelta(days=days)
    return {"title": f"Create discount code {code} ({shown})",
            "payload": {"code": code, "title": (title or code)[:255], **value, "starts_at": start.isoformat(),
                        "ends_at": end.isoformat(), "usage_limit": int(usage_limit) if usage_limit else None,
                        "once_per_customer": bool(once_per_customer)},
            "changes": [{"label": "Code", "before": "", "after": code}, {"label": "Discount", "before": "", "after": shown},
                        {"label": "Runs", "before": "", "after": f"{start:%d %b %Y} to {end:%d %b %Y} ({days} day{'s' if days != 1 else ''})"},
                        {"label": "Limits", "before": "", "after": ("once per customer" if once_per_customer else "no per-customer limit") +
                         (f", {int(usage_limit)} uses in total" if usage_limit else "")}]}


async def _plan_fulfil(biz_id, shop, order, tracking_number="", tracking_company="", tracking_url="", notify_customer=False):
    from . import sync as SH
    s = SH._store(biz_id)
    r = str(order or "").strip().lstrip("#")
    rows = s.all(SH.COLL_ORDERS, limit=5000)
    o = next((x for x in rows if x["id"] == r or str(x.get("name", "")).lstrip("#") == r), None)
    if not o:
        raise StoreActionError(f"No synced order matches “{order}”. Sync the store or use the order number, like #1001.")
    data = (await client.op(shop, Q.FULFILLMENT_ORDERS, {"id": _gid("Order", o["id"])})).get("order") or {}
    if data.get("cancelledAt"):
        raise StoreActionError(f"Order {data.get('name')} is cancelled.")
    fos = [f for f in ((data.get("fulfillmentOrders") or {}).get("nodes") or [])
           if f.get("status") in ("OPEN", "IN_PROGRESS") and any(int(li.get("remainingQuantity") or 0) > 0
                                                                for li in (f.get("lineItems") or {}).get("nodes") or [])]
    if not fos:
        raise StoreActionError(f"Order {data.get('name') or o.get('name')} has nothing left to ship.")
    if tracking_url and not str(tracking_url).startswith("https://"):
        raise StoreActionError("The tracking link must start with https://")
    changes = [{"label": "Order", "before": data.get("displayFulfillmentStatus", "").replace("_", " ").title(), "after": "Fulfilled"}]
    if tracking_number:
        changes.append({"label": "Tracking", "before": "", "after": " ".join(x for x in (tracking_company, tracking_number) if x)})
    changes.append({"label": "Shipping email to the customer", "before": "", "after": "Shopify sends it" if notify_customer else "Not sent"})
    return {"title": f"Mark order {data.get('name') or o.get('name')} as shipped",
            "payload": {"order_id": data.get("id"), "order_name": data.get("name") or o.get("name"),
                        "fulfillment_order_ids": [f["id"] for f in fos], "tracking_number": str(tracking_number or "")[:100],
                        "tracking_company": str(tracking_company or "")[:100], "tracking_url": str(tracking_url or "")[:500],
                        "notify_customer": bool(notify_customer)},
            "changes": changes}


def _money_str(v, what: str, required: bool = False) -> str | None:
    if v in (None, ""):
        if required:
            raise StoreActionError(f"A {what} is required.")
        return None
    try:
        n = round(float(str(v).replace(",", "").strip().lstrip("$£€")), 2)
    except ValueError:
        raise StoreActionError(f"The {what} must be an amount like 24.00.")
    if not 0 <= n < 1_000_000_000:
        raise StoreActionError(f"The {what} is out of range.")
    return f"{n:.2f}"


async def _online_store(shop: str) -> str:
    pubs = ((await client.op(shop, Q.PUBLICATIONS)).get("publications") or {}).get("nodes") or []
    return next((p["id"] for p in pubs if str(p.get("name", "")).lower() == "online store"), "")


# ── proposing (an approval card) ────────────────────────────────────────────
async def propose(biz_id: str, kind: str, why: str = "", task: str | None = None, **kw) -> dict:
    """Plan the change and put it in front of the owner. → the approval row (status pending,
    or done when the owner lets Canto do this kind on its own)."""
    from core.biz.manager import manager
    emp = manager.employee(biz_id)
    if not emp:
        raise StoreActionError("Business not found.")
    pl = await plan(biz_id, kind, **kw)
    ctx = {"why": why[:400], "changes": pl["changes"], "owner_only": kind in OWNER_ONLY}
    return await emp.approvals.request(kind, pl["title"], pl["payload"], ctx, task=task)


# ── doing it (after approval) ───────────────────────────────────────────────
async def execute(biz_id: str, kind: str, p: dict, approval: dict | None = None) -> dict:
    shop = p.get("shop") or _link(biz_id)["shop"]
    if shop != _link(biz_id)["shop"]:
        raise StoreActionError("This business is now linked to a different store, so this change was not made.")
    fn = globals()["_do_" + kind.split("_", 1)[1]]
    title, detail, undo = await fn(shop, p)
    undo = {**undo, "type": "shopify", "shop": shop, "kind": kind} if undo else None
    from core import changes
    changes.record("shopify_store", "store", title, detail,
                   undo=undo, reason="" if undo else "Shopify can't take this back.",
                   run={"run_id": f"biz-{biz_id}", "source": "business", "title": "Store changes"})
    _refresh(biz_id)
    try:
        from core.biz.manager import manager
        manager.emit(biz_id, "approvals", "shopify_change", "done", title, {"kind": kind}, actor="canto")
    except Exception:
        pass
    return {"done": title}


def _refresh(biz_id: str):
    from . import sync as SH
    if biz_id in SH._pending or biz_id in SH._running:
        return
    SH._pending.add(biz_id)
    try:
        asyncio.get_running_loop().create_task(SH._sync_soon(biz_id))
    except RuntimeError:
        SH._pending.discard(biz_id)


def _stale(what: str) -> StoreActionError:
    return StoreActionError(f"{what} changed in Shopify after Canto suggested this, so it wasn't applied. Ask Canto to suggest it again.")


async def _do_product_copy(shop, p):
    cur = await live_product(shop, p["product_id"])
    now = {"title": cur["title"], "descriptionHtml": cur.get("descriptionHtml") or "",
           "seoTitle": (cur.get("seo") or {}).get("title") or "", "seoDescription": (cur.get("seo") or {}).get("description") or ""}
    for f in p["fields"]:
        same = same_text(now[f["key"]], f["before"]) if f["key"] == "descriptionHtml" else now[f["key"]] == f["before"]
        if not same:
            raise _stale(f"The {f['key'].replace('Html', '').replace('seo', 'search ').lower()} of {cur['title']}")
    await _write(shop, Q.PRODUCT_UPDATE, {"id": p["product_id"], **{f["key"]: f["after"] for f in p["fields"]}}, "productUpdate")
    names = ", ".join({"title": "title", "descriptionHtml": "description", "seoTitle": "search title",
                       "seoDescription": "search description"}[f["key"]] for f in p["fields"])
    return (f"Updated the {names} of {p['product_title']}", "",
            {"op": "copy", "product_id": p["product_id"], "fields": p["fields"]})


async def _do_product_new(shop, p):
    media = []
    for im in p.get("images") or []:
        media.append({"originalSource": await _upload(shop, im["path"]), "alt": im.get("alt") or p["title"]})
    res = await _write(shop, Q.PRODUCT_CREATE, {k: v for k, v in {
        "title": p["title"], "descriptionHtml": p.get("descriptionHtml") or None, "productType": p.get("product_type") or None,
        "vendor": p.get("vendor") or None, "tags": p.get("tags") or None, "seoTitle": p.get("seo_title") or None,
        "seoDescription": p.get("seo_description") or None, "media": media or None}.items() if v is not None}, "productCreate")
    prod = res.get("product") or {}
    var = ((prod.get("variants") or {}).get("nodes") or [{}])[0]
    if var.get("id") and p.get("price"):
        row = {"id": var["id"], "price": p["price"]}
        if p.get("compare_at"):
            row["compareAtPrice"] = p["compare_at"]
        await _write(shop, Q.VARIANTS_UPDATE, {"productId": prod["id"], "variants": [row]}, "productVariantsBulkUpdate")
    return (f"Added {p['title']} to the store as a draft", f"Shopify id {_num(prod.get('id'))}",
            {"op": "new_product", "product_id": prod.get("id"), "title": p["title"]})


async def _do_publish(shop, p):
    cur = await live_product(shop, p["product_id"])
    if cur["status"] != p["status_before"]:
        raise _stale(f"The status of {cur['title']}")
    await _write(shop, Q.PRODUCT_UPDATE, {"id": p["product_id"], "status": "ACTIVE"}, "productUpdate")
    pub = p.get("publication_id") or ""
    if pub and not p.get("was_online"):
        await _write(shop, Q.PUBLISH, {"id": p["product_id"], "publicationId": pub}, "publishablePublish")
    return (f"Published {p['product_title']}", "",
            {"op": "publish", "product_id": p["product_id"], "status_before": p["status_before"],
             "publication_id": pub if not p.get("was_online") else ""})


async def _do_inventory(shop, p):
    try:
        await _write(shop, Q.INVENTORY_SET, {"inventoryItemId": p["inventory_item_id"], "locationId": p["location_id"],
                                             "quantity": int(p["after"]), "changeFromQuantity": int(p["before"])},
                     "inventorySetQuantities")
    except StoreActionError as e:
        if re.search(r"compare|changeFrom|mismatch|stale", str(e), re.I):
            raise _stale(f"Stock for {p['product_title']}")
        raise
    return (f"Set stock for {p['product_title']} to {p['after']} (was {p['before']})", p.get("location_name", ""),
            {"op": "stock", "inventory_item_id": p["inventory_item_id"], "location_id": p["location_id"],
             "before": int(p["before"]), "after": int(p["after"]), "product_title": p["product_title"]})


async def _do_price(shop, p):
    cur = await live_product(shop, p["product_id"])
    live = {v["id"]: v for v in (cur.get("variants") or {}).get("nodes") or []}
    rows = []
    for r in p["variants"]:
        v = live.get(r["id"])
        if not v:
            raise _stale(f"A variant of {cur['title']}")
        if float(v["price"]) != float(r["price_before"]) or (v.get("compareAtPrice") or None) != (r.get("compare_before") or None):
            raise _stale(f"The price of {cur['title']} — {v['title']}")
        row = {"id": r["id"]}
        if "price" in r:
            row["price"] = r["price"]
        if "compareAtPrice" in r:
            row["compareAtPrice"] = r["compareAtPrice"]
        rows.append(row)
    await _write(shop, Q.VARIANTS_UPDATE, {"productId": p["product_id"], "variants": rows}, "productVariantsBulkUpdate")
    cur_s = p.get("currency") or ""
    first = p["variants"][0]
    return (f"Changed the price of {p['product_title']}" + (f" to {cur_s} {first['price']}".rstrip() if "price" in first else ""), "",
            {"op": "price", "product_id": p["product_id"], "variants": p["variants"]})


async def _do_discount(shop, p):
    v = {"title": p["title"], "code": p["code"], "startsAt": p["starts_at"], "endsAt": p["ends_at"],
         "oncePerCustomer": bool(p.get("once_per_customer", True))}
    if p.get("percentage") is not None:
        v["percentage"] = p["percentage"]
    else:
        v["amount"] = p["amount"]
    if p.get("usage_limit"):
        v["usageLimit"] = int(p["usage_limit"])
    res = await _write(shop, Q.DISCOUNT_CREATE, v, "discountCodeBasicCreate")
    did = (res.get("codeDiscountNode") or {}).get("id")
    return (f"Created discount code {p['code']}", f"Ends {p['ends_at'][:10]}",
            {"op": "discount", "id": did, "code": p["code"]} if did else None)


async def _do_fulfil(shop, p):
    vars_ = {"fulfillmentOrderIds": p["fulfillment_order_ids"], "notifyCustomer": bool(p.get("notify_customer"))}
    for k_in, k_out in (("tracking_number", "trackingNumber"), ("tracking_company", "trackingCompany"), ("tracking_url", "trackingUrl")):
        if p.get(k_in):
            vars_[k_out] = p[k_in]
    res = await _write(shop, Q.FULFILLMENT_CREATE, vars_, "fulfillmentCreate")
    fid = (res.get("fulfillment") or {}).get("id")
    note = "Shopify emailed the customer, and that email can't be taken back." if p.get("notify_customer") else ""
    return (f"Marked order {p['order_name']} as shipped", note,
            {"op": "fulfil", "id": fid, "order_name": p["order_name"]} if fid else None)


async def _upload(shop: str, path: str) -> str:
    """Put a local picture where Shopify can fetch it (a staged upload). → its resourceUrl."""
    import httpx
    size = os.path.getsize(path)
    mime = mimetypes.guess_type(path)[0] or "image/png"
    if mime not in ("image/png", "image/jpeg", "image/webp"):
        raise StoreActionError(f"{os.path.basename(path)} isn't a PNG, JPEG or WebP picture.")
    res = await _write(shop, Q.STAGED_UPLOAD, {"filename": os.path.basename(path)[:200], "mimeType": mime, "fileSize": size},
                       "stagedUploadsCreate")
    tgt = (res.get("stagedTargets") or [{}])[0]
    if not tgt.get("url"):
        raise StoreActionError("Shopify didn't give an upload address for the picture.")
    fields = {x["name"]: x["value"] for x in tgt.get("parameters") or []}
    with open(path, "rb") as f:
        data = f.read()
    async with httpx.AsyncClient(timeout=120) as c:
        r = await c.post(tgt["url"], data=fields, files={"file": (os.path.basename(path), data, mime)})
    if r.status_code >= 300:
        raise StoreActionError(f"Uploading the picture failed ({r.status_code}).")
    return tgt["resourceUrl"]


# ── undo (Run history) ──────────────────────────────────────────────────────
class Conflict(Exception):
    pass


def undo_apply(u: dict, force: bool = False) -> str:
    """Called from core/changes._apply (sync). Runs the async undo on its own loop."""
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, _undo(u, force)).result(timeout=120)


async def _undo(u: dict, force: bool) -> str:
    from core.changes import UndoError
    shop, op = u["shop"], u.get("op")
    try:
        if op == "copy":
            cur = await live_product(shop, u["product_id"])
            now = {"title": cur["title"], "descriptionHtml": cur.get("descriptionHtml") or "",
                   "seoTitle": (cur.get("seo") or {}).get("title") or "", "seoDescription": (cur.get("seo") or {}).get("description") or ""}
            moved = [f["key"] for f in u["fields"]
                     if (not same_text(now[f["key"]], f["after"]) if f["key"] == "descriptionHtml" else now[f["key"]] != f["after"])]
            if moved and not force:
                raise UndoError(f"{cur['title']} was edited again since then. Undoing puts back the older text over those edits.",
                                conflict=True)
            await _write(shop, Q.PRODUCT_UPDATE, {"id": u["product_id"], **{f["key"]: f["before"] for f in u["fields"]}}, "productUpdate")
            return f"Put back the earlier text of {cur['title']}."
        if op == "new_product":
            cur = await live_product(shop, u["product_id"])
            if cur["status"] == "ACTIVE" and not force:
                raise UndoError(f"{cur['title']} is live now. Undoing archives it, so shoppers can't buy it.", conflict=True)
            await _write(shop, Q.PRODUCT_ARCHIVE, {"id": u["product_id"]}, "productUpdate")
            return f"Archived {cur['title']} (it's kept in Shopify › Products › Archived)."
        if op == "publish":
            cur = await live_product(shop, u["product_id"])
            if u.get("publication_id"):
                await _write(shop, Q.UNPUBLISH, {"id": u["product_id"], "publicationId": u["publication_id"]}, "publishableUnpublish")
            if u.get("status_before") in ("DRAFT", "ACTIVE") and cur["status"] != u["status_before"]:
                await _write(shop, Q.PRODUCT_UPDATE, {"id": u["product_id"], "status": u["status_before"]}, "productUpdate")
            return f"Took {cur['title']} off the store again."
        if op == "stock":
            change_from = u["after"]
            if force:
                inv = (await client.op(shop, Q.INVENTORY_LEVEL, {"id": u["inventory_item_id"]})).get("inventoryItem") or {}
                lv = next((l for l in ((inv.get("inventoryLevels") or {}).get("nodes") or [])
                           if l["location"]["id"] == u["location_id"]), None)
                change_from = next((q["quantity"] for q in (lv or {}).get("quantities") or [] if q["name"] == "available"), change_from)
            try:
                await _write(shop, Q.INVENTORY_SET, {"inventoryItemId": u["inventory_item_id"], "locationId": u["location_id"],
                                                     "quantity": u["before"], "changeFromQuantity": change_from}, "inventorySetQuantities")
            except StoreActionError as e:
                if re.search(r"compare|changeFrom|mismatch|stale", str(e), re.I):
                    raise UndoError(f"Stock for {u['product_title']} changed since then (orders or edits). Undoing sets it "
                                    f"back to {u['before']} anyway.", conflict=True)
                raise
            return f"Set stock for {u['product_title']} back to {u['before']}."
        if op == "price":
            cur = await live_product(shop, u["product_id"])
            live = {v["id"]: v for v in (cur.get("variants") or {}).get("nodes") or []}
            rows = []
            for r in u["variants"]:
                v = live.get(r["id"])
                if not v:
                    continue
                if not force and (("price" in r and float(v["price"]) != float(r["price"])) or
                                  ("compareAtPrice" in r and (v.get("compareAtPrice") or None) != (r["compareAtPrice"] or None))):
                    raise UndoError(f"The price of {cur['title']} was changed again since then. Undoing puts back the older price.",
                                    conflict=True)
                row = {"id": r["id"]}
                if "price" in r:
                    row["price"] = r["price_before"]
                if "compareAtPrice" in r:
                    row["compareAtPrice"] = r.get("compare_before")
                rows.append(row)
            if rows:
                await _write(shop, Q.VARIANTS_UPDATE, {"productId": u["product_id"], "variants": rows}, "productVariantsBulkUpdate")
            return f"Put back the earlier price of {cur['title']}."
        if op == "discount":
            await _write(shop, Q.DISCOUNT_DEACTIVATE, {"id": u["id"]}, "discountCodeDeactivate")
            return f"Switched off discount code {u['code']} (orders that already used it keep it)."
        if op == "fulfil":
            await _write(shop, Q.FULFILLMENT_CANCEL, {"id": u["id"]}, "fulfillmentCancel")
            return f"Cancelled the shipment for order {u['order_name']} (any email Shopify sent the customer stays sent)."
    except client.ShopifyError as e:
        raise UndoError(f"Shopify: {e}")
    except StoreActionError as e:
        raise UndoError(str(e))
    raise UndoError("This kind of store change can't be undone yet.")


# ── store duties (the employee's shift) ─────────────────────────────────────
def duties(biz_id: str, limit: int = 3) -> list[dict]:
    """At most `limit` store tasks worth doing today, from the synced copy.
    → [{title, why, app}] for the employee's suggestions."""
    from . import sync as SH
    s = SH._store(biz_id)
    sm = (SH._info(s).get("summary") or {})
    if not sm:
        return []
    out = []
    top = {t["title"]: t for t in sm.get("top_30") or []}
    for x in sm.get("low_stock") or []:
        if x["product"] in top:
            out.append({"title": f"Plan a restock of {x['product']}" + (f" — {x['variant']}" if x.get("variant") else ""),
                        "why": f"Only {x['stock']} left and it's a best seller ({top[x['product']]['qty']} sold in 30 days).",
                        "app": "store"})
    old = [o for o in sm.get("unshipped") or [] if _age_days(o.get("created_at")) >= 2]
    if old:
        out.append({"title": f"Remind me about {len(old)} paid order{'s' if len(old) != 1 else ''} waiting to ship over 2 days",
                    "why": "Late shipping is the top cause of bad reviews. " + ", ".join(o["name"] for o in old[:5]) + ".",
                    "app": "store"})
    try:
        from .customers import checkouts, _can_follow_up
        carts = [c for c in checkouts(biz_id) if _can_follow_up(c)]
    except Exception:
        carts = []
    if carts:
        out.append({"title": f"Follow up {len(carts)} abandoned cart{'s' if len(carts) != 1 else ''} by email",
                    "why": "These shoppers agreed to marketing email and left items in their cart. Each email waits for your OK.",
                    "app": "store"})
    thin = sm.get("thin_descriptions") or []
    if thin:
        out.append({"title": f"Rewrite the product descriptions for {', '.join(thin[:3])}",
                    "why": "Very short descriptions sell less and rank lower in search. Each change waits for your OK.",
                    "app": "store"})
    if sm.get("no_sales_30") and (sm.get("last_30") or {}).get("orders"):
        out.append({"title": "Suggest a time-limited discount for products with no sales in 30 days",
                    "why": f"{sm['no_sales_30']} active products sold nothing this month. Discounts always wait for your OK.",
                    "app": "store"})
    return out[:limit]


def _age_days(iso: str | None) -> float:
    try:
        t = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return (dt.datetime.now(dt.timezone.utc) - t).total_seconds() / 86400
    except Exception:
        return 0.0
