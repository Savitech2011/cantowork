"""Ads on the owner's own ad accounts (Meta Ads, Google Ads).

  check(c)            problems that block a campaign from being approved
  launch_payload(s,c) everything the ad network needs: words, audience, picture file,
                      and the total cap as a LIFETIME budget (a hard limit the network
                      enforces), not just a daily budget
  sync(emp)           every 30 minutes for running campaigns: fetch spend and clicks;
                      if spend reaches the cap, pause it (a second safety net)
  pack_md(c)          a readable "upload it yourself" pack

Money never moves without the owner's approval of the exact total (approvals.OWNER_ONLY).
"""
from __future__ import annotations

import json
import time

from . import services
from utils.logger import get_logger

log = get_logger("biz.ads")
PLATFORMS = {"metaads": "Meta (Facebook & Instagram)", "googleads": "Google Ads"}
SYNC_EVERY = 1800
LIMITS = {"metaads": {"headline": 40, "text": 125}, "googleads": {"headline": 30, "text": 90}}


def check(c: dict) -> list[str]:
    probs = []
    cr = c.get("creative") or {}
    lim = LIMITS.get(c.get("platform"), {"headline": 40, "text": 125})
    if c.get("platform") not in PLATFORMS:
        probs.append("pick Meta or Google")
    if not (cr.get("headline") or "").strip():
        probs.append("add a headline")
    elif len(cr["headline"]) > lim["headline"]:
        probs.append(f"the headline is {len(cr['headline'])} characters; keep it under {lim['headline']}")
    if not (cr.get("text") or "").strip():
        probs.append("add the ad text")
    elif len(cr["text"]) > lim["text"] * 2:
        probs.append(f"the ad text is long ({len(cr['text'])} characters); most people see only the first {lim['text']}")
    daily, total = float(c.get("daily_budget") or 0), float(c.get("total_cap") or 0)
    if daily <= 0 or total <= 0:
        probs.append("set a daily budget and a total cap")
    elif daily > total:
        probs.append("the daily budget is more than the total cap")
    if c.get("platform") == "metaads" and not cr.get("path"):
        probs.append("Meta ads need a picture or video")
    if (cr.get("url") or "") and not str(cr["url"]).startswith("http"):
        probs.append("the link must start with http")
    return probs


def launch_payload(s, c: dict) -> dict:
    cr, au = c.get("creative") or {}, c.get("audience") or {}
    days = max(1, int(round(float(c["total_cap"]) / float(c["daily_budget"]))))
    p = {"campaign_name": c["name"], "objective": c.get("objective") or "Leads", "status": "ACTIVE",
         "daily_budget": c["daily_budget"], "lifetime_budget": c["total_cap"], "spend_cap": c["total_cap"],
         "currency": c.get("currency") or "USD", "duration_days": days,
         "headline": cr.get("headline"), "primary_text": cr.get("text"), "description": cr.get("text"),
         "link_url": cr.get("url") or "", "call_to_action": cr.get("cta") or "LEARN_MORE",
         "targeting": {"location": au.get("location"), "age": au.get("age"), "interests": au.get("interests")}}
    if cr.get("path"):
        p["media_file_paths"] = [s.file_path(cr["path"])]
        p["media_kind"] = cr.get("kind") or "image"
    return p


async def sync(emp, force: bool = False):
    s = emp.s
    for c in s.q("SELECT * FROM campaigns WHERE status='running'"):
        if not force and time.time() - float(c.get("synced") or 0) < SYNC_EVERY:
            continue
        s.update("campaigns", c["id"], synced=time.time())
        if not await services.is_connected(c["platform"]):
            continue
        r = await services.act(c["platform"], "get spend, impressions, clicks and results for this ad campaign",
                               {"campaign_id": c.get("remote_id"), "campaign_name": c["name"]})
        if not r.get("ok"):
            log.info("[BIZ] ad stats for %s: %s", c["name"], r.get("error"))
            continue
        st = _stats(r.get("data"))
        if st:
            s.update("campaigns", c["id"], stats={**(c.get("stats") or {}), **st})
        spent = float((st or {}).get("spent") or 0)
        if spent >= float(c["total_cap"]) * 0.995:
            p = await services.act(c["platform"], "pause this ad campaign", {"campaign_id": c.get("remote_id"), "campaign_name": c["name"]})
            s.update("campaigns", c["id"], status="ended" if p.get("ok") else "running",
                     error=None if p.get("ok") else "Reached the cap but your ad account didn't pause it — pause it in the ad manager.")
            emp.emit("ads", "cap", "done", f"“{c['name']}” reached its {c.get('currency')} {c['total_cap']:g} cap" +
                     (" and stopped" if p.get("ok") else " — pause it in your ad manager"), {"campaign": c["id"]})
            emp.notify(f"Ad “{c['name']}” reached its cap")
    emp.M.touch(emp.bid)


def _stats(data) -> dict:
    out = {}
    for k, names in (("spent", ("spend", "amount_spent", "cost", "cost_micros")), ("clicks", ("clicks", "link_clicks")),
                     ("impressions", ("impressions",)), ("results", ("results", "conversions", "leads"))):
        v = services._find(data, *names)
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if names[-1] == "cost_micros" and v > 10000:
            v = v / 1_000_000
        out[k] = round(v, 2)
    if out.get("clicks") and out.get("impressions"):
        out["ctr"] = round(100 * out["clicks"] / out["impressions"], 2)
    if out.get("clicks") and out.get("spent") is not None:
        out["cpc"] = round(out["spent"] / out["clicks"], 2)
    return out


def pack_md(c: dict) -> str:
    cr, au = c.get("creative") or {}, c.get("audience") or {}
    return "\n".join([
        f"# Ad pack: {c['name']}", "",
        f"**Where:** {PLATFORMS.get(c['platform'], c['platform'])}  ", f"**Goal:** {c.get('objective') or 'Leads'}", "",
        "## The ad", f"**Headline:** {cr.get('headline') or ''}", "", f"**Text:** {cr.get('text') or ''}", "",
        f"**Button:** {cr.get('cta') or 'Learn more'}  ", f"**Link:** {cr.get('url') or '(your website)'}", "",
        "## Who sees it", f"- Location: {au.get('location') or 'not set'}", f"- Age: {au.get('age') or 'not set'}",
        f"- Interests: {au.get('interests') or 'not set'}", "",
        "## Budget", f"- Daily: {c.get('currency')} {float(c.get('daily_budget') or 0):g}",
        f"- Total cap: {c.get('currency')} {float(c.get('total_cap') or 0):g} — set this as the campaign's lifetime budget or spending limit",
        "", "## How to run it",
        "1. Open Meta Ads Manager (adsmanager.facebook.com) or Google Ads (ads.google.com).",
        "2. Create a campaign with the goal above, then paste the headline, text and link.",
        "3. Upload the picture from this business's Library.",
        "4. Set the lifetime budget to the total cap so it can never spend more.", ""])


def creative_from_asset(emp, asset_id: str) -> dict:
    a = emp.s.one("SELECT * FROM assets WHERE id=?", (asset_id,)) if asset_id else None
    if not a or not a.get("path"):
        return {}
    return {"path": a["path"], "image": emp.M.file_url(emp.bid, a["path"]), "kind": "video" if a["kind"] == "video" else "image", "asset": a["id"]}
