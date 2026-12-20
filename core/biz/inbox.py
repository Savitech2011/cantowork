"""Messages: one inbox for email replies and social messages / comments.

  conversation(emp, network, key, who)   find or start a conversation (one per thread)
  add_message(...)                       append to it, newest last, marking unread when it's theirs
  sync_social(emp)                       for connected networks: fetch recent DMs and comments
                                         (through the network's own connected app), add the new
                                         ones, and have Canto draft a reply for each new message.
                                         Every 15 minutes at most; failures are noted, not fatal.
"""
from __future__ import annotations

import json
import time

from . import services
from . import store as st
from utils.logger import get_logger

log = get_logger("biz.inbox")
SOCIAL = ("facebook", "instagram", "linkedin", "twitter")
SYNC_EVERY = 900


def conversation(emp, network: str, key: str, who: str, extra: dict | None = None) -> dict:
    for c in emp.s.all("conversations", 400):
        if c.get("network") == network and key and c.get("key") == key:
            return c
    return emp.s.put("conversations", {"network": network, "key": key, "who": who or "Someone", "messages": [], "unread": False,
                                       "thread_id": (extra or {}).get("thread_id"), **(extra or {})})


def add_message(emp, conv: dict, frm: str, text: str, ts: float | None = None, mid: str = "", kind: str = "") -> bool:
    """False if that message is already there."""
    conv = emp.s.get("conversations", conv["id"]) or conv
    msgs = conv.get("messages") or []
    if mid and any(m.get("id") == mid for m in msgs):
        return False
    if not mid and any(m.get("text") == text and m.get("from") == frm for m in msgs[-5:]):
        return False
    msgs.append({"from": frm, "text": (text or "")[:5000], "ts": ts or time.time(), "id": mid, "kind": kind})
    msgs.sort(key=lambda m: m.get("ts") or 0)
    fields = {"messages": msgs[-200:], "updated": time.time()}
    if frm == "them":
        fields.update(unread=True, archived=False)
    emp.s.patch("conversations", conv["id"], **fields)
    return True


async def draft_reply(emp, conv: dict, network: str):
    from . import llm
    from .employee import PERSONA
    conv = emp.s.get("conversations", conv["id"]) or conv
    if conv.get("approval"):
        return
    hist = "\n".join(f"{'Us' if m['from'] == 'us' else conv.get('who')}: {m['text'][:600]}" for m in (conv.get("messages") or [])[-8:])
    draft = await llm.text(f"{PERSONA}\n\n{emp.brief()}\n\nA conversation on {network}:\n{hist}\n\n"
                           "Write our short, warm, helpful reply (plain text, under 90 words, no hashtags). Answer from the "
                           "plan's facts only; if you don't know, say the owner will get back to them. Return ONLY the reply.",
                           max_tokens=400)
    from .mail import clean_body
    draft = clean_body(draft)
    if len(draft) < 5:
        return
    appr = await emp.approvals.request("reply", f"Reply to {conv.get('who')} on {network.title()}",
                                       {"network": network, "to": conv.get("who"), "body": draft, "conversation": conv["id"],
                                        "thread": conv.get("key"), "reply_to": ((conv.get("messages") or [{}])[-1]).get("id")},
                                       {"why": f"New message on {network.title()}."})
    emp.s.patch("conversations", conv["id"], draft=draft, approval=appr["id"])


async def sync_social(emp, force: bool = False):
    from . import llm
    prof = emp.s.business().get("profile") or {}
    last = prof.get("inbox_sync") or {}
    for net in SOCIAL:
        if not await services.is_connected(net):
            continue
        if not force and time.time() - (last.get(net) or 0) < SYNC_EVERY:
            continue
        last[net] = time.time()
        r = await services.act(net, "list the most recent direct messages and comments on my posts", {"limit": 20})
        if not r.get("ok"):
            log.info("[BIZ] %s inbox sync: %s", net, r.get("error"))
            last[net + "_error"] = str(r.get("error"))[:200]
            continue
        last.pop(net + "_error", None)
        emp.bind_model()
        try:
            items = (await llm.json_call(
                f"These are recent messages/comments from a {net} account's API:\n{json.dumps(r.get('data'), ensure_ascii=False, default=str)[:12000]}\n\n"
                "List each message someone ELSE sent us (skip our own). JSON: {\"items\": [{\"id\": \"message or comment id\", "
                "\"thread\": \"conversation / post id it belongs to\", \"kind\": \"dm|comment\", \"who\": \"their name or handle\", "
                "\"text\": \"what they wrote\", \"ts\": \"ISO time if given\"}]}", max_tokens=3000) or {}).get("items") or []
        except Exception as e:
            log.info("[BIZ] %s inbox parse failed: %s", net, e)
            continue
        for it in items[:30]:
            if not isinstance(it, dict) or not it.get("text"):
                continue
            key = str(it.get("thread") or it.get("id") or it.get("who"))
            conv = conversation(emp, net, key, str(it.get("who") or ""), {"kind": it.get("kind") or "dm"})
            if add_message(emp, conv, "them", str(it["text"]), mid=str(it.get("id") or ""), kind=it.get("kind") or "dm"):
                emp.emit("messages", "new", "done", f"New {it.get('kind') or 'message'} from {it.get('who')} on {net.title()}", {"conversation": conv["id"]})
                try:
                    await draft_reply(emp, conv, net)
                except Exception as e:
                    log.info("[BIZ] reply draft failed: %s", e)
    emp.s.patch_business(profile={**(emp.s.business().get("profile") or {}), "inbox_sync": last})
    emp.M.touch(emp.bid)
