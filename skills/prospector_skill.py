"""
CantoWork — Canto Prospector skill (`prospector`).

The one tool every CantoWork agent uses to find potential clients and run
outreach: CantoWork itself, CantoCode, Business Builder employees and agent
teams. The engine lives in core/prospecting; the playbook the agent follows
(what makes a good lead, how to write to them, how to handle replies) is the
`find-clients` skill in skill_library/core/sales.
"""

from __future__ import annotations

import csv
import json
import os
import time

from core.prospecting import contacts, discover, fit, outreach, siteread, store
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

ACTIONS = ["setup", "find", "import", "research", "shortlist", "lead", "check", "draft", "outbox",
           "approve", "reject", "send", "mark_sent", "reply", "opt_out", "pipeline", "export"]


def _j(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, default=str)


class ProspectorSkill(BaseSkill):
    orchestrator = None
    timeout = 900.0      # research reads many sites; sending spaces messages out

    @property
    def name(self) -> str:
        return "prospector"

    @property
    def description(self) -> str:
        return (
            "Canto Prospector: ALWAYS use this to find potential clients, leads or customers for the user's "
            "business and to run outreach to them. Never hand-roll lead lists with plain web searches or the "
            "browser. Web-found leads go in with action='import' so they get researched, scored and "
            "safety-checked like the rest. Flow: setup (who we sell to, the offer, sender identity) → "
            "find (businesses by type + location, free OpenStreetMap) or import → research (reads their "
            "websites for buying signals and finds reachable contacts) → shortlist (ranked by fit with reasons) "
            "→ lead (full dossier for one company) → draft (queue a personalised email; it is safety-checked) "
            "→ outbox → approve (only after the user says yes) → send → reply (log and triage any reply). "
            "Load the 'find-clients' skill for the playbook before writing emails."
        )

    def get_tool_definition(self) -> dict:
        s = {"type": "string"}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ACTIONS, "description": (
                    "setup = save target profile/offer/sender (call with no fields to view it). "
                    "find = discover businesses (business_type + location). import = add leads found elsewhere "
                    "(companies list). research = read sites + find contacts + score (company_ids, or none for all "
                    "new ones). shortlist = best leads (min_score, limit). lead = one company's full dossier. "
                    "check = dry-run the email safety check. draft = queue an email for approval. "
                    "outbox = list queued mail (status). approve/reject = decide queued mail (ids). "
                    "send = send approved mail. mark_sent = record mail sent via a mail plugin (ids). "
                    "reply = log + classify a reply (from_email, body). opt_out = never contact (email or @domain). "
                    "pipeline = counts and recent activity. export = CSV of leads.")},
                "business_type": {**s, "description": "find: kind of business, e.g. 'dentist', 'plumber', 'yoga studio'."},
                "location": {**s, "description": "find: city/area, e.g. 'Austin, Texas'."},
                "radius_km": {"type": "number", "description": "find: search radius in km (default 10, max 50)."},
                "limit": {"type": "integer", "description": "find/shortlist/outbox: how many (default 25)."},
                "auto_research": {"type": "boolean", "description": "find/import: also research the new companies right away (default true)."},
                "companies": {"type": "array", "items": {"type": "object"}, "description": (
                    "import: [{name, website, city, category, phone, email, contact_name, role, notes}] — name or website required.")},
                "source": {**s, "description": "import: where these came from, e.g. 'web search: best dentists Leeds'."},
                "company_ids": {"type": "array", "items": s, "description": "research: company ids (default: every company not yet researched)."},
                "company": {**s, "description": "lead/draft: company id, domain or exact name."},
                "contact_id": {**s, "description": "draft: which contact to email (default: the best reachable one)."},
                "subject": s, "body": {**s, "description": "draft/check: plain-text email body WITHOUT a signature footer (added automatically)."},
                "to_email": {**s, "description": "check: recipient to test."},
                "step": {"type": "integer", "description": "draft/check: 1 = first email, 2-3 = follow-ups, 0 = reply to their reply."},
                "send_after_hours": {"type": "number", "description": "draft: wait this many hours before it may send (follow-ups: 72-120)."},
                "ids": {"type": "array", "items": s, "description": "approve/reject/mark_sent: outbox ids ('all' approves every pending one)."},
                "status": {**s, "description": "outbox: pending | approved | blocked | sent | rejected | all."},
                "min_score": {"type": "integer", "description": "shortlist: minimum fit score (default 50)."},
                "from_email": s, "category": {**s, "description": "reply: optional category if you already classified it."},
                "email": {**s, "description": "opt_out: address or @domain."},
                "via": {**s, "description": "mark_sent: how it was sent, e.g. 'gmail plugin'."},
                "user_confirmed": {"type": "boolean", "description": (
                    "approve/send: true ONLY after the user explicitly said yes to these exact emails in chat.")},
                **{k: s for k in store.PROFILE_KEYS},
            }, "required": ["action"]}}}

    async def execute(self, progress_callback=None, **kw) -> SkillResult:
        action = (kw.pop("action", "") or "").strip().lower()
        try:
            handler = getattr(self, f"_a_{action}", None)
            if not handler:
                return SkillResult(False, f"Actions: {', '.join(ACTIONS)}", error=f"unknown action '{action}'")
            return await handler(progress_callback, **kw)
        except Exception as e:
            log.exception("[PROSPECTOR] %s failed", action)
            return SkillResult(False, "", error=f"prospector {action} failed: {type(e).__name__}: {e}")

    # ── setup ───────────────────────────────────────────────────────────
    async def _a_setup(self, _p, **kw):
        prof = store.set_profile({k: kw.get(k) for k in store.PROFILE_KEYS if k in kw})
        missing = [k for k in ("offer", "industries", "locations", "sender_name", "sender_company", "sender_address")
                   if not prof.get(k)]
        msg = {"profile": prof, "missing": missing,
               "fact_kinds_you_can_target": siteread.FACT_GUIDE,
               "tip": ("wanted_signals / excluded_signals take fact kinds from the list above, e.g. "
                       "wanted_signals='ads_google, no_online_booking'.")}
        if missing:
            msg["next"] = "Ask the user for: " + ", ".join(missing) + " (sender_address is the postal address cold-email law requires)."
        return SkillResult(True, _j(msg), metadata={"profile": prof})

    # ── finding ─────────────────────────────────────────────────────────
    async def _a_find(self, progress, business_type="", location="", radius_km=10, limit=25, auto_research=True, **_):
        prof = store.get_profile()
        business_type = business_type or (store.split_list(prof.get("industries")) or [""])[0]
        location = location or (store.split_list(prof.get("locations")) or [""])[0]
        if not business_type or not location:
            return SkillResult(False, "", error="find needs business_type and location (or set industries/locations with setup).")
        if progress:
            await _say(progress, f"Finding {business_type} businesses near {location}…")
        res = await discover.discover(business_type, location, radius_km, limit)
        if not res.get("ok"):
            return SkillResult(False, "", error=res.get("error"))
        if auto_research and res["companies"]:
            ids = [c["id"] for c in res["companies"]]
            if progress:
                await _say(progress, f"Reading {len(ids)} websites for buying signals…")
            res["research"] = await self._research(ids)
        return SkillResult(True, _j(res), metadata={"found": res["found"]})

    async def _a_import(self, progress, companies=None, source="manual", auto_research=True, **_):
        if isinstance(companies, str):
            try:
                companies = json.loads(companies)
            except json.JSONDecodeError:
                return SkillResult(False, "", error="companies must be a list of objects")
        res = discover.import_companies(companies or [], source or "manual")
        if auto_research and res["ids"]:
            if progress:
                await _say(progress, f"Researching {len(res['ids'])} imported companies…")
            res["research"] = await self._research(res["ids"])
        return SkillResult(True, _j(res))

    async def _research(self, ids: list[str]) -> dict:
        read = await siteread.read_many(ids)
        reach = 0
        for cid in ids:
            try:
                r = await contacts.find_for_company(cid)
                reach += int(bool(r.get("sendable")))
            except Exception as e:
                log.warning("[PROSPECTOR] contacts for %s failed: %s", cid, e)
            fit.score_company(cid)
        top = store.q(f"SELECT id, name, domain, fit_score FROM companies WHERE id IN ({','.join('?' * len(ids))}) "
                      "ORDER BY fit_score DESC LIMIT 10", tuple(ids))
        return {"websites_read": read["read"], "with_reachable_contact": reach, "top": top}

    async def _a_research(self, progress, company_ids=None, **_):
        ids = company_ids or [r["id"] for r in store.q("SELECT id FROM companies WHERE status='new' LIMIT 60")]
        if not ids:
            return SkillResult(True, "Nothing new to research. Use find or import first.")
        if progress:
            await _say(progress, f"Researching {len(ids)} companies…")
        return SkillResult(True, _j(await self._research(ids)))

    async def _a_shortlist(self, _p, min_score=50, limit=25, **_):
        for r in store.q("SELECT id FROM companies WHERE fit_score IS NULL AND status!='new'"):
            fit.score_company(r["id"])
        rows = store.q("SELECT id, name, domain, city, category, status, fit_score, fit_reasons FROM companies "
                       "WHERE fit_score>=? AND status IN ('read','shortlisted','new') ORDER BY fit_score DESC LIMIT ?",
                       (int(min_score or 0), int(limit or 25)))
        for r in rows:
            best = store.contacts_for(r["id"])
            r["best_contact"] = next(({"id": c["id"], "name": c["full_name"], "role": c["role"], "email": c["email"],
                                       "reach": c["reach"]} for c in best if c.get("reach") in contacts.SENDABLE), None)
            r["hooks"] = [f"{f['kind']}: {f['value']}".rstrip(": ") for f in store.facts_for(r["id"])
                          if f["kind"] not in ("found_via", "mail_host", "page_count", "phone_listed", "opening_hours")
                          and not f["kind"].startswith("social_")][:6]
            store.x("UPDATE companies SET status='shortlisted' WHERE id=? AND status IN ('read','new')", (r["id"],))
        if not rows:
            return SkillResult(True, f"No leads scored {min_score}+ yet. Lower min_score, or find/import more companies.")
        return SkillResult(True, _j({"count": len(rows), "leads": rows}))

    async def _a_lead(self, _p, company="", **_):
        co = store.company(company)
        if not co:
            return SkillResult(False, "", error=f"no company '{company}' in the pipeline")
        facts = store.facts_for(co["id"])
        for f in facts:
            f["means"] = siteread.FACT_GUIDE.get(f["kind"], "")
        dossier = {
            "company": co, "facts": facts, "contacts": store.contacts_for(co["id"]),
            "emails": store.q("SELECT id, step, subject, status, sent_at FROM outbox WHERE company_id=? ORDER BY created_at", (co["id"],)),
            "replies": store.q("SELECT from_email, category, stage, body, created_at FROM replies WHERE company_id=?", (co["id"],)),
            "rule": "Only mention facts with confidence >= 0.8 as certain; soften or skip the rest. Never invent details.",
        }
        return SkillResult(True, _j(dossier))

    # ── writing + outbox ────────────────────────────────────────────────
    async def _a_check(self, _p, to_email="", subject="", body="", step=1, **_):
        ct = store.q("SELECT * FROM contacts WHERE email=? LIMIT 1", ((to_email or "").lower(),))
        problems = outreach.check(to_email, subject, body, int(step or 1), ct[0] if ct else {"reach": "unknown"})
        return SkillResult(True, _j({"ok": not problems, "problems": problems}))

    async def _a_draft(self, _p, company="", contact_id="", subject="", body="", step=1, send_after_hours=0, **_):
        co = store.company(company)
        if not co:
            return SkillResult(False, "", error=f"no company '{company}' in the pipeline")
        if not contact_id:
            best = [c for c in store.contacts_for(co["id"]) if c.get("reach") in contacts.SENDABLE and c.get("email")]
            if not best:
                return SkillResult(False, "", error="this company has no reachable contact yet (run research, or find the address another way and import it)")
            named = [c for c in best if c.get("full_name")]
            contact_id = (named or best)[0]["id"]
        res = outreach.queue(co["id"], contact_id, subject, body, int(step if step is not None else 1), send_after_hours)
        if not res["ok"]:
            return SkillResult(False, _j(res), error="the email failed the safety check. Fix the problems listed and draft again.")
        res["next"] = "Show the user the drafts and ask for approval before calling approve."
        return SkillResult(True, _j(res))

    async def _a_outbox(self, _p, status="pending", limit=25, **_):
        rows = outreach.list_outbox(status or "pending", int(limit or 25))
        return SkillResult(True, _j({"count": len(rows), "items": [
            {k: r[k] for k in ("id", "company", "to_email", "step", "subject", "body", "status", "check_notes")} for r in rows]}))

    async def _a_approve(self, _p, ids=None, user_confirmed=False, **_):
        if not user_confirmed:
            return SkillResult(False, "", error=("Needs the user's OK: show them each email (to, subject, body) and ask. "
                                                 "Only after they say yes, call approve again with user_confirmed=true."))
        if ids in ("all", ["all"]):
            ids = [r["id"] for r in outreach.list_outbox("pending", 500)]
        return SkillResult(True, _j(outreach.decide(list(ids or []), True)))

    async def _a_reject(self, _p, ids=None, **_):
        return SkillResult(True, _j(outreach.decide(list(ids or []), False, "rejected by user")))

    async def _a_send(self, progress, limit=10, user_confirmed=False, **_):
        if not user_confirmed:
            return SkillResult(False, "", error=("Sending needs the user's go-ahead in chat. Ask them, then call send "
                                                 "again with user_confirmed=true."))
        if progress:
            await _say(progress, "Sending approved emails…")
        return SkillResult(True, _j(await outreach.send_approved(int(limit or 10))))

    async def _a_mark_sent(self, _p, ids=None, via="plugin", **_):
        return SkillResult(True, _j(outreach.mark_sent(list(ids or []), via or "plugin")))

    async def _a_reply(self, _p, from_email="", body="", category="", **_):
        if not from_email or not body:
            return SkillResult(False, "", error="reply needs from_email and body")
        return SkillResult(True, _j(outreach.log_reply(from_email, body, category)))

    async def _a_opt_out(self, _p, email="", **_):
        store.add_opt_out(email, "requested")
        return SkillResult(True, f"{email} is on the opt-out list. Nothing will be sent to it again.")

    # ── reporting ───────────────────────────────────────────────────────
    async def _a_pipeline(self, _p, **_):
        by_status = {r["status"]: r["n"] for r in store.q("SELECT status, count(*) n FROM companies GROUP BY status")}
        mail = {r["status"]: r["n"] for r in store.q("SELECT status, count(*) n FROM outbox GROUP BY status")}
        replies = {r["category"]: r["n"] for r in store.q("SELECT category, count(*) n FROM replies GROUP BY category")}
        sent = mail.get("sent", 0)
        return SkillResult(True, _j({
            "companies": by_status, "outbox": mail, "replies": replies,
            "reply_rate": f"{(sum(replies.values()) / sent * 100):.0f}%" if sent else "n/a",
            "needs_human": store.q("SELECT from_email, body FROM replies WHERE needs_human=1 ORDER BY created_at DESC LIMIT 5"),
            "profile_ready": not [k for k in ("offer", "sender_name", "sender_company", "sender_address") if not store.get_profile().get(k)],
            "recent": store.q("SELECT kind, detail, created_at FROM events ORDER BY id DESC LIMIT 8"),
        }))

    async def _a_export(self, _p, min_score=0, **_):
        rows = store.q("SELECT * FROM companies WHERE coalesce(fit_score,0)>=? ORDER BY fit_score DESC", (int(min_score or 0),))
        folder = os.path.join(os.path.expanduser("~"), "Documents", "CantoWork", "Prospects")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"leads_{time.strftime('%Y-%m-%d_%H%M')}.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["company", "website", "city", "category", "status", "fit_score", "why", "contact", "role",
                        "email", "email_reach", "phone", "signals"])
            for r in rows:
                cts = store.contacts_for(r["id"])
                best = cts[0] if cts else {}
                sig = "; ".join(f"{x['kind']}={x['value']}".rstrip("=") for x in store.facts_for(r["id"])
                                if x["kind"] not in ("found_via", "mail_host"))
                w.writerow([r["name"], r.get("website"), r.get("city"), r.get("category"), r.get("status"),
                            r.get("fit_score"), r.get("fit_reasons"), best.get("full_name"), best.get("role"),
                            best.get("email"), best.get("reach"), r.get("phone"), sig[:1500]])
        return SkillResult(True, f"Exported {len(rows)} leads to {path}", metadata={"path": path})


async def _say(progress, text: str):
    try:
        r = progress(text)
        if hasattr(r, "__await__"):
            await r
    except Exception:
        pass
