"""
Canto Prospector — outbox, safety check, sending and reply triage.

Every email the agent drafts goes through `check()` — plain code, no model —
before it can even enter the outbox, and again right before it is sent. The
model is told the rules too, but prompts can be ignored; this can't.

Nothing is sent without the user's approval. Approved mail goes out either
through SMTP (CANTO_SMTP_* settings) or is handed back to the agent to send
through the user's connected Gmail/Outlook plugin, then marked sent.
"""

from __future__ import annotations

import asyncio
import os
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from email.utils import make_msgid

from core.prospecting import store
from core.prospecting.contacts import SENDABLE

ADDRESS_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}$")
LEFTOVER_TAG = re.compile(r"\{\{[^}]*\}\}|\[(?:first ?name|company|name|city|your name)\]|<(?:first_?name|company)>", re.I)
LINK_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
HTML_RE = re.compile(r"<\s*/?\s*(br|p|span|strong|em|img|table|div|a|body|html)\b", re.I)

# Words that trip spam filters or make an email read as machine-written.
SPAMMY = (
    "dear sir", "dear madam", "you have been selected", "once in a lifetime", "don't miss out", "last chance",
    "urgent", "guaranteed", "risk-free", "risk free", "100% free", "free money", "cash bonus", "$$$",
    "earn money", "make money", "triple your", "double your", "winner", "congratulations",
    "exclusive offer", "special offer", "limited time", "order now", "buy now", "click below", "click here", "act now",
)
ROBOTIC = (
    "i hope this email finds you", "i hope this finds you", "hope you're doing well", "hope you are doing well",
    "i wanted to reach out", "i am reaching out", "i'm reaching out", "just circling back", "circling back",
    "just following up", "touching base", "i came across your", "in today's fast-paced", "in today's digital",
    "game-changer", "game changer", "revolutionize", "supercharge", "unlock the power", "unleash",
    "take your business to the next level", "next level", "leverage synergies", "seamless solution",
    "cutting-edge", "best-in-class", "world-class", "delve", "as an ai", "as a language model", "i'm an ai",
    "picture this", "imagine a world", "what if i told you", "i know you're busy",
)

LIMITS = {"subject_chars": 80, "first_touch_words": 120, "follow_up_words": 90, "reply_words": 200, "links": 1}


def _settings() -> dict:
    p = store.get_profile()
    try:
        daily = int(p.get("daily_send_limit") or 30)
    except ValueError:
        daily = 30
    return {"profile": p, "daily": max(1, min(daily, 200)),
            "allow_accept_all": os.getenv("PROSPECTOR_SEND_ACCEPT_ALL", "").lower() in ("1", "true", "yes")}


def footer(profile: dict) -> str:
    """Identity + postal address + opt-out line, appended to cold email (CAN-SPAM / PECR / GDPR basics)."""
    who = " | ".join(p for p in (profile.get("sender_name"), profile.get("sender_company")) if p)
    lines = [who] if who else []
    if profile.get("sender_address"):
        lines.append(profile["sender_address"])
    lines.append("Not relevant? Reply \"no thanks\" and I won't email you again.")
    return "\n\n--\n" + "\n".join(lines)


def check(to_email: str, subject: str, body: str, step: int = 1, contact: dict | None = None) -> list[str]:
    """Return a list of problems. Empty list = OK to queue / send."""
    problems = []
    s = _settings()
    to = (to_email or "").strip().lower()
    subject, body = (subject or "").strip(), (body or "").strip()
    text = f"{subject}\n{body}".lower()

    if not ADDRESS_RE.match(to):
        problems.append(f"'{to}' is not a valid email address")
    if store.is_opted_out(to):
        problems.append("recipient has opted out; never contact them again")
    if step != 0:     # replies go to someone who wrote to us, so reachability is proven
        reach = (contact or {}).get("reach") or "unknown"
        ok = SENDABLE | ({"accept_all"} if s["allow_accept_all"] else set())
        if reach not in ok:
            problems.append(f"address is '{reach}' (not confirmed). Only published or verified addresses are sent to")
        prof = s["profile"]
        missing = [k for k in ("sender_name", "sender_company", "sender_address") if not prof.get(k)]
        if missing:
            problems.append("cold email needs the sender's identity and postal address first. "
                            f"Set {', '.join(missing)} with prospector action='setup'")
    if not subject and step != 0:
        problems.append("subject is empty")
    if len(subject) > LIMITS["subject_chars"]:
        problems.append(f"subject is {len(subject)} characters (max {LIMITS['subject_chars']})")
    if re.match(r"^\s*(re|fwd?)\s*:", subject, re.I) and step == 1:      # replies (0) and in-thread follow-ups (2+) really are 'Re:'
        problems.append("fake 'Re:'/'Fwd:' subject (pretends there was a prior conversation)")
    if not body:
        problems.append("body is empty")
    words = len(body.split())
    cap = LIMITS["reply_words"] if step == 0 else LIMITS["first_touch_words"] if step == 1 else LIMITS["follow_up_words"]
    if words > cap:
        problems.append(f"body is {words} words (max {cap} for this step)")
    tags = LEFTOVER_TAG.findall(subject + " " + body)
    if tags:
        problems.append(f"unfilled placeholders: {', '.join(sorted(set(tags))[:3])}")
    hits = [w for w in SPAMMY if w in text]
    if hits:
        problems.append(f"spam-trigger wording: {', '.join(hits[:4])}")
    hits = [w for w in ROBOTIC if w in text]
    if hits:
        problems.append(f"reads machine-written: {', '.join(hits[:4])}")
    if len(LINK_RE.findall(body)) > LIMITS["links"]:
        problems.append(f"more than {LIMITS['links']} link (links push cold email into spam)")
    if step == 1 and LINK_RE.search(body):
        problems.append("no links in the first email")
    if HTML_RE.search(body):
        problems.append("HTML in the body; plain text only")
    if re.search(r"\b[A-Z]{5,}\b", subject + " " + body.replace("CAN-SPAM", "")):
        problems.append("ALL-CAPS words")
    if body.count("!") > 1:
        problems.append("too many exclamation marks")
    return problems


def queue(company_id: str, contact_id: str, subject: str, body: str, step: int = 1, send_after_hours: float = 0) -> dict:
    co = store.company(company_id)
    ct = store.q("SELECT * FROM contacts WHERE id=?", (contact_id,))
    if not co or not ct:
        return {"ok": False, "error": "unknown company or contact"}
    ct = ct[0]
    problems = check(ct.get("email") or "", subject, body, step, ct)
    oid = store.new_id("ob")
    full_body = body.strip() + (footer(store.get_profile()) if step != 0 else "")
    status = "blocked" if problems else "pending"
    store.x("INSERT INTO outbox(id, company_id, contact_id, to_email, subject, body, step, send_after, status, "
            "check_notes, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (oid, company_id, contact_id, (ct.get("email") or "").lower(), subject.strip(), full_body, int(step),
             time.time() + float(send_after_hours or 0) * 3600, status, "; ".join(problems), time.time()))
    return {"ok": not problems, "id": oid, "status": status, "to": ct.get("email"), "problems": problems}


def list_outbox(status: str = "pending", limit: int = 50) -> list[dict]:
    if status == "all":
        return store.q("SELECT o.*, c.name AS company FROM outbox o LEFT JOIN companies c ON c.id=o.company_id "
                       "ORDER BY o.created_at DESC LIMIT ?", (limit,))
    return store.q("SELECT o.*, c.name AS company FROM outbox o LEFT JOIN companies c ON c.id=o.company_id "
                   "WHERE o.status=? ORDER BY o.created_at LIMIT ?", (status, limit))


def decide(ids: list[str], approve: bool, note: str = "") -> dict:
    changed = 0
    for i in ids:
        changed += store.x("UPDATE outbox SET status=?, check_notes=coalesce(check_notes,'') || ? "
                           "WHERE id=? AND status='pending'",
                           ("approved" if approve else "rejected", f" {note}".rstrip() if note else "", i))
    return {"ok": True, "changed": changed}


def sent_today() -> int:
    start = time.time() - 24 * 3600
    return store.q("SELECT count(*) AS n FROM outbox WHERE status='sent' AND sent_at>?", (start,))[0]["n"]


def _smtp_ready() -> bool:
    return bool(os.getenv("CANTO_SMTP_HOST") and os.getenv("CANTO_SMTP_USER") and os.getenv("CANTO_SMTP_PASSWORD"))


def _smtp_send(item: dict, profile: dict):
    msg = EmailMessage()
    sender = os.getenv("CANTO_SMTP_FROM") or profile.get("sender_email") or os.getenv("CANTO_SMTP_USER")
    name = profile.get("sender_name")
    msg["From"] = f"{name} <{sender}>" if name else sender
    msg["To"] = item["to_email"]
    msg["Subject"] = item["subject"]
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg["List-Unsubscribe"] = f"<mailto:{sender}?subject=unsubscribe>"
    msg.set_content(item["body"])
    host, port = os.getenv("CANTO_SMTP_HOST"), int(os.getenv("CANTO_SMTP_PORT") or 587)
    if port == 465:
        with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
            s.login(os.getenv("CANTO_SMTP_USER"), os.getenv("CANTO_SMTP_PASSWORD"))
            s.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=30) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(os.getenv("CANTO_SMTP_USER"), os.getenv("CANTO_SMTP_PASSWORD"))
            s.send_message(msg)


def mark_sent(ids: list[str], via: str = "plugin") -> dict:
    n = 0
    for i in ids:
        rows = store.q("SELECT * FROM outbox WHERE id=?", (i,))
        if not rows or rows[0]["status"] != "approved":
            continue
        n += store.x("UPDATE outbox SET status='sent', sent_at=?, sent_via=? WHERE id=?", (time.time(), via, i))
        if rows[0]["company_id"]:
            store.x("UPDATE companies SET status='contacted', updated_at=? WHERE id=? AND status NOT IN ('replied','won','lost')",
                    (time.time(), rows[0]["company_id"]))
    return {"ok": True, "marked": n}


async def send_approved(max_count: int = 10) -> dict:
    """Send approved, due mail. Re-checks each one, honours the daily limit,
    and spaces messages out. Without SMTP it hands the batch back for the
    agent to send through the user's connected mail plugin."""
    s = _settings()
    room = max(0, s["daily"] - sent_today())
    if room == 0:
        return {"ok": True, "sent": 0, "note": f"daily limit of {s['daily']} reached; the rest waits until tomorrow"}
    due = store.q("SELECT * FROM outbox WHERE status='approved' AND (send_after IS NULL OR send_after<=?) "
                  "ORDER BY created_at LIMIT ?", (time.time(), min(room, max(1, int(max_count or 10)))))
    ready, blocked = [], []
    for item in due:
        ct = store.q("SELECT * FROM contacts WHERE id=?", (item["contact_id"],))
        body_only = item["body"].split("\n\n--\n")[0]
        problems = check(item["to_email"], item["subject"], body_only, item["step"], ct[0] if ct else None)
        if problems:
            store.x("UPDATE outbox SET status='blocked', check_notes=? WHERE id=?", ("; ".join(problems), item["id"]))
            blocked.append({"id": item["id"], "problems": problems})
        else:
            ready.append(item)

    if not ready:
        return {"ok": True, "sent": 0, "blocked": blocked, "note": "nothing approved and due"}

    if not _smtp_ready():
        return {"ok": True, "sent": 0, "blocked": blocked, "handoff": [
            {"id": r["id"], "to": r["to_email"], "subject": r["subject"], "body": r["body"]} for r in ready],
            "note": ("No SMTP mailbox is set up, so send these through the user's connected email app "
                     "(use_plugin, e.g. Gmail 'send email'), one at a time and a minute or two apart, then call "
                     "prospector action='mark_sent' with the ids that went out.")}

    sent = 0
    profile = s["profile"]
    for i, item in enumerate(ready):
        try:
            await asyncio.to_thread(_smtp_send, item, profile)
            mark_sent([item["id"]], via="smtp")
            sent += 1
        except Exception as e:
            store.x("UPDATE outbox SET check_notes=? WHERE id=?", (f"send failed: {str(e)[:200]}", item["id"]))
        if i < len(ready) - 1:
            await asyncio.sleep(45)     # human-like spacing between messages
    return {"ok": True, "sent": sent, "blocked": blocked}


# ── replies ────────────────────────────────────────────────────────────────
OPT_OUT = re.compile(r"\b(no thanks|opt[- ]?out|unsubscribe|(do not|don't|never) (contact|email|message) (me|us)|"
                     r"(please )?stop (sending|emailing|contacting|messaging)|(remove|delete) (me|us|this address)|"
                     r"off (your|the) (mailing )?list)\b", re.I)
HOSTILE = re.compile(r"\b(lawyer|attorney|legal action|sue|lawsuit|report(ed)? (you|this) (as|for) spam|spam(ming)?|"
                     r"harass|gdpr|can-?spam|data protection|ico\b|cease and desist|how did you get my)\b", re.I)
AWAY = re.compile(r"\b(out of (the )?office|on (annual )?leave|on vacation|away until|auto-?reply|automatic reply)\b", re.I)
BOUNCE = re.compile(r"(delivery (status notification|has failed)|undeliverable|mailbox (unavailable|not found)|"
                    r"address not found|user unknown|550[ -])", re.I)
NO = re.compile(r"\b(not interested|no need|we're (all )?set|we are (all )?set|already have|not right now|not a fit|pass\b)", re.I)
WRONG = re.compile(r"\b(wrong person|not the right person|no longer (works|with)|left the company|try contacting|"
                   r"you should (talk|speak) to|reach out to)\b", re.I)
YES = re.compile(r"\b(interested|sounds good|tell me more|let's (talk|chat)|happy to (talk|chat)|book|call me|"
                 r"what (does|would) it cost|pricing|how much|send (me )?(more|details|info)|available|free (on|at))\b", re.I)

# What the agent should do for each kind of reply.
NEXT_STEP = {
    "opt_out": "Do NOT reply. The address is now on the opt-out list and queued mail is cancelled.",
    "hostile": "Do NOT reply. Flag it to the user to handle personally.",
    "bounce": "Address marked bad and pending mail to it cancelled. Look for another contact at the company.",
    "away": "Do nothing now; the follow-up timing can shift to after they're back.",
    "not_interested": "Do not reply or follow up. The company is marked lost and the address won't be emailed again.",
    "wrong_person": "Thank them in one line and ask who handles it. Draft with step=0.",
    "interested": "Answer what they asked, then propose 2 specific meeting times. Draft with step=0.",
    "question": "Answer the question plainly from the offer details, one question back at most. Draft with step=0.",
}


def classify(text: str) -> str:
    t = text or ""
    if BOUNCE.search(t):
        return "bounce"
    if HOSTILE.search(t):
        return "hostile"
    if OPT_OUT.search(t):
        return "opt_out"
    if AWAY.search(t):
        return "away"
    if WRONG.search(t):
        return "wrong_person"
    if NO.search(t):
        return "not_interested"
    if YES.search(t):
        return "interested"
    return "question"


def log_reply(from_email: str, body: str, category: str = "") -> dict:
    from_email = (from_email or "").lower().strip()
    rows = store.q("SELECT company_id FROM contacts WHERE email=? LIMIT 1", (from_email,))
    company_id = rows[0]["company_id"] if rows else None
    if not company_id and "@" in from_email:
        dom = from_email.split("@")[-1]
        r2 = store.q("SELECT id FROM companies WHERE domain=?", (dom,))
        company_id = r2[0]["id"] if r2 else None
    # Rule-based safety categories always win over a model's guess.
    rule = classify(body)
    cat = rule if rule in ("bounce", "hostile", "opt_out") or not category else category
    needs_human = cat == "hostile"

    # Any reply stops the automatic follow-ups to that company.
    if company_id:
        store.x("UPDATE outbox SET status='cancelled', check_notes='they replied' "
                "WHERE company_id=? AND status IN ('pending','approved') AND step>0", (company_id,))
    if cat in ("opt_out", "hostile", "not_interested"):     # one "no" is enough
        store.add_opt_out(from_email, cat)
    if cat == "bounce":
        store.x("UPDATE contacts SET reach='bad', reach_note='bounced' WHERE email=?", (from_email,))
        store.x("UPDATE outbox SET status='cancelled', check_notes='address bounced' "
                "WHERE to_email=? AND status IN ('pending','approved')", (from_email,))
    stage = {"interested": "talking", "question": "talking", "wrong_person": "redirected",
             "not_interested": "lost", "opt_out": "lost", "hostile": "lost"}.get(cat, "contacted")
    if company_id:
        store.set_status(company_id, "lost" if stage == "lost" else "replied" if stage in ("talking", "redirected") else "contacted")
    rid = store.new_id("rp")
    store.x("INSERT INTO replies(id, company_id, from_email, body, category, stage, needs_human, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)", (rid, company_id, from_email, (body or "")[:5000], cat, stage, int(needs_human), time.time()))
    return {"ok": True, "id": rid, "company_id": company_id, "category": cat, "stage": stage,
            "needs_human": needs_human, "next_step": NEXT_STEP.get(cat, "")}
