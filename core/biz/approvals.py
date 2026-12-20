"""
Business Builder — approvals: what waits for the owner, and doing it once
they say yes.

  request(kind, …)   create the approval (and the mail/post record the apps
                     show). If the owner lets Canto do this kind of thing on its
                     own, and nothing blocks it, it runs straight away.
  decide(id, verdict, edits)   approve / decline / save for later.

Money, payments, accounts and deleting things are owner-only whatever the
settings say. Every send is idempotent: an approval is marked "sending"
before the outside call and "sent" after, so a crash can't send twice.
"""

from __future__ import annotations

import time

from utils.logger import get_logger

from . import services
from . import store as st

log = get_logger("biz")

POLICY_KEY = {"email": "email_new", "reply": "reply", "followup": "followup", "post": "social_post", "site_publish": "site_publish",
              "shopify_product_copy": "shopify_copy"}
# Prices and discounts change what customers pay, so they always need the owner (Shopify plan, Phase 3).
OWNER_ONLY = {"ad_launch", "ad_resume", "spend", "shopify_price", "shopify_discount"}


class Approvals:
    def __init__(self, emp):
        from .manager import manager
        self.M = manager
        self.emp = emp
        self.bid = emp.bid

    @property
    def s(self) -> st.BizStore:
        return self.M.store(self.bid)

    def _allowed_alone(self, kind: str) -> bool:
        if kind in OWNER_ONLY:
            return False
        pol = self.s.business().get("policy") or {}
        return pol.get(POLICY_KEY.get(kind, ""), "ask_first") == "on_his_own"

    async def request(self, kind: str, title: str, payload: dict, context: dict | None = None, task: str | None = None) -> dict:
        aid = st.new_id("ap_")
        context = {k: v for k, v in (context or {}).items() if v}
        if kind in ("email", "reply", "followup"):
            mail = self.s.put("mail", {"folder": "waiting", "to": payload.get("to"), "to_name": payload.get("to_name"),
                                       "subject": payload.get("subject"), "body": payload.get("body"), "ts": time.time(),
                                       "lead": payload.get("lead"), "approval": aid, "why": context.get("why"),
                                       "checks": context.get("checks") or [], "thread_id": payload.get("thread_id"),
                                       "kind": kind})
            payload["mail"] = mail["id"]
        self.s.insert("approvals", {"id": aid, "kind": kind, "title": title[:160], "context": context, "payload": payload,
                                    "status": "pending", "idem": aid, "task": task})
        self.M.touch(self.bid)
        if self._allowed_alone(kind) and not context.get("blocked"):
            r = await self.decide(aid, "approve", auto=True)
            row = self.s.one("SELECT * FROM approvals WHERE id=?", (aid,)) or {}
            return {**row, "mail": payload.get("mail"), "auto": r}
        self.emp.notify(f"Waiting for your OK: {title}")
        return {"id": aid, "status": "pending", "mail": payload.get("mail")}

    async def decide(self, aid: str, verdict: str, edits: dict | None = None, auto: bool = False) -> dict:
        self.emp.bind_model()
        a = self.s.one("SELECT * FROM approvals WHERE id=?", (aid,))
        if not a:
            return {"ok": False, "error": "That request no longer exists."}
        if a["status"] in ("sent", "approved", "declined", "sending"):
            return {"ok": a["status"] != "sending", "error": "Already handled." if a["status"] != "sending" else "It's being sent right now."}
        kind = a["kind"]
        if kind in ("shopify_customer_email", "shopify_campaign"):
            edits = {k: v for k, v in (edits or {}).items() if k in ("subject", "body")}   # the owner may reword, not re-address
        elif kind.startswith("shopify_"):
            edits = None      # store changes run exactly as the card showed them (ask Canto for a new card to change one)
        p = {**(a.get("payload") or {}), **{k: v for k, v in (edits or {}).items() if v not in (None, "")}}
        if verdict == "save":
            self.s.update("approvals", aid, status="saved", decided=time.time())
            self.M.touch(self.bid)
            return {"ok": True}
        if verdict == "decline":
            self.s.update("approvals", aid, status="declined", decided=time.time())
            self._on_decline(kind, p)
            self.M.emit(self.bid, "approvals", "decline", "done", f"You declined: {a['title']}", {}, actor="owner")
            self.M.touch(self.bid)
            self.emp.wake()
            return {"ok": True}
        # approve
        blocked = (a.get("context") or {}).get("blocked") or []
        if (kind in ("email", "followup", "shopify_campaign") or p.get("purpose") == "abandoned_cart") and self.emp.sender_missing():
            return {"ok": False, "error": "Add your name and business postal address in Settings › Business first — "
                                          "the law requires them in cold emails."}
        if blocked and kind not in ("email", "followup"):
            return {"ok": False, "error": "; ".join(blocked)}
        if kind == "post":
            from . import social as SO
            probs = SO.check(p.get("network"), p.get("caption") or "", p.get("media") or [])
            if probs:
                return {"ok": False, "error": "Fix first: " + "; ".join(probs)}
            when = float(p.get("post_at") or 0)
            if when > time.time() + 60:
                p["send_at"] = when
                self.s.update("approvals", aid, status="scheduled", payload=p, decided=time.time(), send_at=when)
                if p.get("post"):
                    self.s.update("posts", p["post"], status="scheduled", post_at=when, caption=p.get("caption"), error=None)
                self.M.emit(self.bid, "social", "schedule", "done", f"Scheduled the {SO.network_name(p.get('network'))} post",
                            {"post": p.get("post")}, actor="owner" if not auto else "canto")
                self.M.touch(self.bid)
                return {"ok": True, "scheduled": when}
        if kind in ("email", "followup", "reply"):
            from . import mail as M
            when = float(p.get("send_at") or 0)
            note = ""
            if kind == "email" and when <= time.time() + 60 and M.room(self.s) <= 0:
                when, note = M.tomorrow_9(), f"Today's limit of {M.settings(self.s)['daily_new']} new emails is reached, so it goes tomorrow at 9:00."
            if when > time.time() + 60:
                p["send_at"] = when
                self.s.update("approvals", aid, status="scheduled", payload=p, decided=time.time(), send_at=when)
                if p.get("mail"):
                    self.s.patch("mail", p["mail"], folder="scheduled", send_at=when, body=p.get("body"), subject=p.get("subject"))
                self.M.emit(self.bid, "mail", "schedule", "done", f"Scheduled the email to {p.get('to_name') or p.get('to')}",
                            {"folder": "scheduled", "mail": p.get("mail")}, actor="owner" if not auto else "canto")
                self.M.touch(self.bid)
                return {"ok": True, "scheduled": when, "note": note}
        self.s.update("approvals", aid, status="sending", payload=p, decided=time.time())
        try:
            result = await self._execute(kind, p, a)
        except Exception as e:
            log.warning("[BIZ] approval %s failed: %s", aid, e)
            stale = kind.startswith("shopify_") and "wasn't applied" in str(e)   # the store moved on; this card can never work now
            self.s.update("approvals", aid, status="failed" if (auto or stale) else "pending", context={**(a.get("context") or {}), "error": str(e)[:300]})
            self.M.emit(self.bid, "approvals", "error", "error", f"Couldn't do it: {str(e)[:120]}", {}, actor="canto")
            self.M.touch(self.bid)
            return {"ok": False, "error": str(e)[:300]}
        self.s.update("approvals", aid, status="sent" if kind in ("email", "reply", "followup", "post") else "approved")
        self.M.touch(self.bid)
        self.emp.wake()
        return {"ok": True, **(result or {})}

    async def send_scheduled(self, aid: str) -> dict:
        """A scheduled email whose time has come (re-checks the daily limit)."""
        a = self.s.one("SELECT * FROM approvals WHERE id=?", (aid,))
        if not a or a["status"] != "scheduled":
            return {"ok": False}
        p = a.get("payload") or {}
        from . import mail as M
        if a["kind"] == "email" and M.room(self.s) <= 0:
            p["send_at"] = M.tomorrow_9()
            self.s.update("approvals", aid, payload=p, send_at=p["send_at"])
            if p.get("mail"):
                self.s.patch("mail", p["mail"], send_at=p["send_at"])
            return {"ok": True, "moved": p["send_at"]}
        self.s.update("approvals", aid, status="sending")
        try:
            r = await self._execute(a["kind"], p, a)
        except Exception as e:
            self.s.update("approvals", aid, status="pending", context={**(a.get("context") or {}), "error": str(e)[:300]})
            if p.get("mail"):
                self.s.patch("mail", p["mail"], folder="waiting")
            self.M.emit(self.bid, "mail", "send", "error", f"Couldn't send the scheduled email: {str(e)[:100]}", {}, actor="canto")
            self.M.touch(self.bid)
            return {"ok": False, "error": str(e)}
        self.s.update("approvals", aid, status="sent")
        self.M.touch(self.bid)
        return {"ok": True, **(r or {})}

    def unschedule(self, aid: str) -> dict:
        a = self.s.one("SELECT * FROM approvals WHERE id=?", (aid,))
        if not a or a["status"] != "scheduled":
            return {"ok": False, "error": "It isn't scheduled any more."}
        p = a.get("payload") or {}
        p.pop("send_at", None)
        self.s.update("approvals", aid, status="pending", payload=p, send_at=None)
        if p.get("mail"):
            self.s.patch("mail", p["mail"], folder="waiting", send_at=None)
        self.M.touch(self.bid)
        return {"ok": True}

    def _on_decline(self, kind: str, p: dict):
        if kind == "shopify_customer_email" and p.get("checkout"):    # don't offer this cart again
            from core.shopify.customers import COLL_CHECKOUTS
            self.s.patch(COLL_CHECKOUTS, p["checkout"], approval="", declined=True)
        if p.get("mail"):
            self.s.patch("mail", p["mail"], folder="declined")
        if kind == "post" and p.get("post"):
            self.s.update("posts", p["post"], status="set_aside")
        if kind == "ad_launch" and p.get("campaign"):
            self.s.update("campaigns", p["campaign"], status="draft")
        if kind == "ad_resume" and p.get("campaign"):
            self.s.update("campaigns", p["campaign"], status="paused")
        if kind == "reply" and p.get("conversation"):
            self.s.patch("conversations", p["conversation"], draft="", approval="")
        self.s.insert("memory_notes", {"id": st.new_id("n_"), "kind": "learning",
                                       "text": f"The owner declined a {kind}: {(p.get('subject') or p.get('caption') or p.get('name') or '')[:120]}",
                                       "source": "approvals"})

    async def _execute(self, kind: str, p: dict, a: dict) -> dict:
        if kind in ("email", "followup"):
            if not await services.is_connected("gmail"):
                raise RuntimeError("Connect Gmail in Plugins first.")
            from core.prospecting import store as pstore
            if pstore.is_opted_out(p["to"]):
                raise RuntimeError(f"{p['to']} asked not to be contacted, so this won't be sent.")
            p["body"] = self.emp.with_footer(p["body"])     # identity, postal address, opt-out (PECR / CAN-SPAM)
            if kind == "followup" and p.get("thread_id"):
                r = await services.gmail_reply(p["thread_id"], p["to"], p["body"])
                r["thread_id"] = p["thread_id"]
            else:
                r = await services.gmail_send(p["to"], p["subject"], p["body"])
            if p.get("mail"):
                self.s.patch("mail", p["mail"], folder="sent", ts=time.time(), body=p["body"], subject=p["subject"], thread_id=r.get("thread_id"))
            if p.get("lead"):
                from .leads import timeline as _tl
                _lead = self.s.get("leads", p["lead"]) or {}
                self.s.patch("leads", p["lead"], stage="contacted", thread_id=r.get("thread_id") or _lead.get("thread_id"), contacted=time.time(),
                             timeline=_tl(_lead, f"{'Followed up' if kind == 'followup' else 'Emailed'}: {p.get('subject') or ''}", "email"))
                from . import mail as M
                cfg = M.settings(self.s)
                done_fu = sum(1 for m in self.s.all("mail", 500) if m.get("lead") == p["lead"] and m.get("kind") == "followup" and m.get("folder") == "sent")
                if done_fu < cfg["followups_max"]:
                    self.s.insert("schedule_items", {"id": st.new_id("sc_"), "kind": "followup", "status": "",
                                                     "title": f"Follow up with {p.get('to_name') or p['to']}",
                                                     "at": time.time() + cfg["followup_days"] * 86400, "ref": p["lead"]})
            self.M.emit(self.bid, "mail", "send", "done", f"Sent the email to {p.get('to_name') or p['to']} from your Gmail",
                        {"folder": "sent", "mail": p.get("mail")}, actor="canto")
            return r
        if kind == "reply" and p.get("network") and p.get("network") != "email":
            net = p["network"]
            r = await services.act(net, "reply to this direct message or comment",
                                   {"text": p["body"], "message": p["body"], "thread_id": p.get("thread"), "conversation_id": p.get("thread"),
                                    "comment_id": p.get("reply_to"), "recipient": p.get("to")})
            if not r.get("ok"):
                raise RuntimeError(f"{net.title()} didn't take the reply ({str(r.get('error'))[:160]}). You can answer in the {net.title()} app.")
            if p.get("conversation"):
                from . import inbox
                c = self.s.get("conversations", p["conversation"]) or {}
                if c:
                    inbox.add_message(self.emp, c, "us", p["body"])
                self.s.patch("conversations", p["conversation"], draft="", approval="")
            self.M.emit(self.bid, "messages", "reply", "done", f"Replied to {p.get('to')} on {net.title()}", {"conversation": p.get("conversation")}, actor="canto")
            return {"tool": r.get("tool")}
        if kind == "reply":
            if not await services.is_connected("gmail"):
                raise RuntimeError("Connect Gmail in Plugins first.")
            r = await (services.gmail_reply(p["thread_id"], p["to"], p["body"]) if p.get("thread_id")
                       else services.gmail_send(p["to"], p.get("subject") or "Re:", p["body"]))
            if p.get("mail"):
                self.s.patch("mail", p["mail"], folder="sent", ts=time.time(), body=p["body"])
            if p.get("conversation"):
                c = self.s.get("conversations", p["conversation"]) or {}
                msgs = (c.get("messages") or []) + [{"from": "us", "text": p["body"], "ts": time.time()}]
                self.s.patch("conversations", p["conversation"], messages=msgs, draft="", approval="")
            self.M.emit(self.bid, "mail", "reply", "done", f"Replied to {p.get('to_name') or p['to']}", {"folder": "sent"}, actor="canto")
            return r
        if kind == "post":
            from . import social as SO
            net = p["network"]
            post = self.s.one("SELECT * FROM posts WHERE id=?", (p.get("post"),)) or {}
            media = post.get("media") or p.get("media") or []
            payload = {"caption": p["caption"], "text": p["caption"]}
            files = [self.s.file_path(m["path"]) for m in media if m.get("path")]
            if files:   # Composio uploads local files for file-type fields
                payload["media_file_paths"] = files
                payload["media_kind"] = media[0].get("kind", "image")
            intent = ("publish a new post with this caption" + (f" and this {payload.get('media_kind')} file" if files else "") +
                      " on the connected account")
            r = await services.act(net, intent, payload)
            if not r.get("ok"):
                self.s.update("posts", p["post"], status="failed", error=str(r.get("error"))[:300])
                raise RuntimeError(f"{SO.network_name(net)} didn't accept it ({str(r.get('error'))[:160]}). You can post it yourself from Social.")
            url = services._find(r.get("data"), "url", "permalink", "postUrl", "share_url")
            self.s.update("posts", p["post"], status="posted", posted_at=time.time(), how="auto", url=url if isinstance(url, str) else None, error=None)
            self.M.emit(self.bid, "social", "post", "done", f"Posted to {net.title()}", {"post": p["post"]}, actor="canto")
            return {"tool": r.get("tool")}
        if kind == "site_publish":
            return await self.emp.publish_site(p)
        if kind in ("ad_launch", "ad_resume"):
            from . import ads as AD
            c = self.s.one("SELECT * FROM campaigns WHERE id=?", (p.get("campaign"),))
            if not c:
                raise RuntimeError("That campaign no longer exists.")
            if float(c.get("total_cap") or 0) != float(p.get("total") or -1):
                raise RuntimeError("The budget changed after you were asked. Approve the new total instead.")
            if not await services.is_connected(c["platform"]):
                raise RuntimeError(f"Connect your {AD.PLATFORMS[c['platform']]} account first, or export the pack and run it yourself.")
            if kind == "ad_launch":
                probs = AD.check(c)
                if probs:
                    raise RuntimeError("Fix first: " + "; ".join(probs))
                r = await services.act(c["platform"], "create and start an ad campaign with a lifetime budget (spending limit), "
                                       "targeting and this creative", AD.launch_payload(self.s, c))
            else:
                r = await services.act(c["platform"], "resume (unpause) this ad campaign", {"campaign_id": c.get("remote_id"), "campaign_name": c["name"]})
            if not r.get("ok"):
                self.s.update("campaigns", c["id"], error=str(r.get("error"))[:300])
                raise RuntimeError(f"Your ad account didn't accept it: {str(r.get('error'))[:200]}")
            rid = c.get("remote_id") or services._find(r.get("data"), "campaign_id", "id", "resource_name")
            self.s.update("campaigns", c["id"], status="running", error=None, remote_id=str(rid) if rid else None,
                          launched=c.get("launched") or time.time(), stats=c.get("stats") or {"spent": 0, "clicks": 0})
            self.M.emit(self.bid, "ads", "launch", "done", f"{'Launched' if kind == 'ad_launch' else 'Resumed'} “{c['name']}” — never more than "
                        f"{c.get('currency')} {float(c['total_cap']):g}", {"campaign": c["id"]}, actor="owner")
            return {"tool": r.get("tool")}
        if kind in ("shopify_customer_email", "shopify_campaign"):
            from core.shopify import customers as CU
            return await (CU.send_email if kind == "shopify_customer_email" else CU.send_campaign)(self.bid, p, self.emp)
        if kind.startswith("shopify_"):
            from core.shopify import actions as SA
            try:
                return await SA.execute(self.bid, kind, p, a)
            except SA.StoreActionError as e:
                raise RuntimeError(str(e))
        if kind in OWNER_ONLY:
            raise RuntimeError("Spending other than ad campaigns isn't supported.")
        raise RuntimeError(f"don't know how to carry out a {kind}")
