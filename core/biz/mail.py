"""Mail: the outbox rules and the clock that drives them.

  daily limit       new cold emails per day (settings.daily_new, default 20)
                    protect the owner's Gmail reputation. Over the limit an
                    approved email is scheduled for tomorrow 9:00, never dropped.
  scheduled sends   approvals with status "scheduled" go out at send_at.
  follow-ups        schedule_items(kind=followup) come due; if the lead hasn't
                    replied (an out-of-office doesn't count), Canto drafts a short
                    follow-up in the same Gmail thread, which waits for the OK
                    like any email. At most settings.followups_max per lead.
  tick(emp)         runs every minute for every business while CantoWork runs.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import time

from . import store as st
from utils.logger import get_logger

log = get_logger("biz.mail")
NO_REPLY_STAGES = {"contacted", "drafted"}          # still waiting to hear back


PREAMBLE = re.compile(r"^\s*(?:(?:sure|okay|ok|certainly|of course)[,!.]?\s*)?(?:here(?:'s| is)|below is|this is)\b[^\n]{0,80}:\s*\n+", re.I)
SUBJECT_LINE = re.compile(r"^\s*subject\s*:[^\n]*\n+", re.I)


def clean_body(text: str) -> str:
    """Drop model chatter around an email body ("Here's the reply to the gym:", a Subject: line, quotes)."""
    t = (text or "").strip()
    for _ in range(2):
        t = PREAMBLE.sub("", t, count=1)
        t = SUBJECT_LINE.sub("", t, count=1)
    t = re.sub(r"^```[a-z]*\s*|\s*```$", "", t.strip())
    if len(t) > 2 and t[0] == t[-1] and t[0] in "\"“”'":
        t = t[1:-1]
    return t.strip()


def settings(s) -> dict:
    x = (s.business().get("settings") or {})
    return {"daily_new": max(1, min(int(x.get("daily_new") or 20), 200)),
            "followup_days": max(1, min(int(x.get("followup_days") or 4), 30)),
            "followups_max": max(0, min(int(x.get("followups_max") or 1), 3))}


def _day_start(ts: float | None = None) -> float:
    d = dt.datetime.fromtimestamp(ts or time.time())
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def sent_today(s) -> int:
    t0 = _day_start()
    return sum(1 for m in s.all("mail", 500) if m.get("folder") == "sent" and (m.get("kind") or "email") == "email" and (m.get("ts") or 0) >= t0)


def tomorrow_9() -> float:
    d = dt.datetime.now() + dt.timedelta(days=1)
    return d.replace(hour=9, minute=0, second=0, microsecond=0).timestamp()


def room(s) -> int:
    return max(0, settings(s)["daily_new"] - sent_today(s))


async def draft_followup(emp, item: dict) -> str:
    """Write the follow-up for one due schedule item. Returns what happened."""
    from . import llm
    s = emp.s
    lead = s.get("leads", item.get("ref")) if item.get("ref") else None
    done = lambda note: s.update("schedule_items", item["id"], status="done", note=note) or note
    if not lead:
        return done("lead gone")
    if lead.get("stage") not in NO_REPLY_STAGES:
        return done("they replied or moved on")
    first = next((m for m in sorted(s.all("mail", 500), key=lambda m: m.get("ts") or 0)
                  if m.get("lead") == lead["id"] and m.get("folder") == "sent" and (m.get("kind") or "email") == "email"), None)
    if not first:
        return done("no first email found")
    count = sum(1 for m in s.all("mail", 500) if m.get("lead") == lead["id"] and m.get("kind") == "followup" and m.get("folder") in ("sent", "waiting", "scheduled"))
    if count >= settings(s)["followups_max"]:
        return done("follow-up limit reached")
    emp.bind_model()
    b = s.business()
    in_thread = bool(first.get("thread_id"))
    subject = ("Re: " if in_thread else "Following up: ") + (first.get("subject") or "")
    ask = (f"You are following up on a cold email for {b.get('name')} ({b.get('tagline')}). They haven't replied.\n\n"
           f"Our first email to {lead.get('name')}:\nSubject: {first.get('subject')}\n{first.get('body')}\n\n"
           "Write a short, polite follow-up (40-70 words, plain text, no subject line, no links, no pressure, no fake urgency). "
           "Sound like a real person: no stock phrases such as 'circling back', 'touching base', 'bumping this', 'just checking in'. "
           "Add one new useful point; make it easy to say no. Sign off with the owner's first name only if it appears in the first email.")
    body, problems = "", []
    for _ in range(3):                    # the outbox check is strict: rewrite with its notes rather than give up
        body = clean_body(await llm.text(ask + (f"\n\nYour last draft was rejected for: {'; '.join(problems)}. Rewrite it." if problems else ""),
                               max_tokens=400) or "")
        if len(body) < 20:
            continue
        problems = [p for p in emp.check_email(lead, subject, body, 2 if in_thread else 1) if not p.startswith("owner:")]
        if not problems:
            break
    if len(body) < 20:
        return "couldn't write it"
    if problems:
        return done("follow-up blocked: " + "; ".join(problems)[:200])
    await emp.approvals.request(
        "followup", f"Follow-up to {lead['name']}",
        {"to": first.get("to"), "to_name": lead.get("name"), "subject": subject, "body": body,
         "lead": lead["id"], "thread_id": first.get("thread_id")},
        {"why": f"No reply to “{first.get('subject')}” after {settings(s)['followup_days']} days.", "checks": emp.passed_checks(lead)})
    s.update("schedule_items", item["id"], status="done", note="follow-up drafted")
    return "drafted"


async def tick(emp):
    """Every minute: send what's due, draft follow-ups that came due."""
    s = emp.s
    now = time.time()
    for a in s.q("SELECT * FROM approvals WHERE status='scheduled'"):
        if ((a.get("payload") or {}).get("send_at") or 0) <= now:
            try:
                await emp.approvals.send_scheduled(a["id"])
            except Exception as e:
                log.warning("[BIZ] scheduled send failed: %s", e)
    for item in s.q("SELECT * FROM schedule_items WHERE kind IN ('task','check','reminder') AND COALESCE(status,'') = '' AND at <= ?", (now,))[:5]:
        try:
            fire(emp, item)
        except Exception as e:
            log.warning("[BIZ] schedule item failed: %s", e)
    try:
        from . import ads as AD
        await AD.sync(emp)
    except Exception as e:
        log.info("[BIZ] ad sync failed: %s", e)
    try:
        from . import inbox
        await inbox.sync_social(emp)
    except Exception as e:
        log.info("[BIZ] inbox sync failed: %s", e)
    for item in s.q("SELECT * FROM schedule_items WHERE kind='followup' AND COALESCE(status,'') NOT IN ('done','skipped') AND at <= ?", (now,))[:5]:
        try:
            await draft_followup(emp, item)
        except Exception as e:
            log.warning("[BIZ] follow-up failed: %s", e)


def fire(emp, item: dict):
    """A schedule item came due."""
    s = emp.s
    title = item.get("title") or "Scheduled item"
    if item.get("kind") == "task":
        emp.add_owner_task(title + (f" — {item['detail']}" if item.get("detail") else ""), app="schedule", remember=False)
        s.update("schedule_items", item["id"], status="done", note="Canto started it")
        emp.emit("schedule", "fire", "done", f"Time to do: {title}", {"item": item["id"]})
        if emp.shift().get("status") not in ("working", "waiting", "resting"):
            asyncio.create_task(emp.start())
    else:
        s.update("schedule_items", item["id"], status="done", note="reminded you")
        emp.emit("schedule", "fire", "done", f"Reminder: {title}", {"item": item["id"]})
        emp.notify(f"Reminder: {title}")
        emp.say(f"⏰ Reminder: **{title}**" + (f"\n\n{item['detail']}" if item.get("detail") else ""))


_ticker: asyncio.Task | None = None


def start_ticker(manager):
    global _ticker
    if _ticker and not _ticker.done():
        return

    async def loop():
        while True:
            await asyncio.sleep(60)
            for bid in st.list_ids():
                try:
                    emp = manager.employee(bid)
                    if emp:
                        await tick(emp)
                except Exception as e:
                    log.info("[BIZ] mail tick failed for %s: %s", bid, e)
    _ticker = asyncio.get_running_loop().create_task(loop())
