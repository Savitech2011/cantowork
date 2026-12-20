"""Connected Business — the user's businesses, shared with every CantoWork product.

Business Builder (core/biz/) is where the facts live: each business has its own
database with the plan (offer, audience, pricing, channels), goals, the owner's
standing instructions, leads, mail, posts, ads, research and files. This module
is the one read-only window other products use onto that data, so CantoWork
chat, CantoCode, Notebook and the rest never have to ask "what's your business?".

  list_businesses()        id, name, logo, stage for the switcher
  active_id() / active()   the business work is for right now (or None = personal)
  set_active(choice)       a business id, "personal", or "auto"
  card(biz_id)             ~300-token summary for a system prompt
  prompt_block()           the card wrapped with the rules, "" in personal mode
  section(biz_id, name)    full detail on demand (plan, leads, mail, research …)
  version()                bumps on every switch so prompts rebuild at once

"auto" (the default) follows the business the owner worked on most recently,
counting only businesses that got past onboarding with a plan.
"""
from __future__ import annotations

import json
import re
import os
import threading
import time

from utils.logger import get_logger

log = get_logger("business_context")

SECTIONS = ("overview", "leads", "mail", "research", "site", "marketing", "revenue", "store", "memory", "assets",
            "products")
# sections whose text came from outside (lead websites, emails, web pages)
UNTRUSTED_SECTIONS = {"leads", "mail", "research"}
CARD_TTL = 20.0

_lock = threading.RLock()
_version = 0
_card_cache: dict[str, tuple[float, str]] = {}


# ── settings file ───────────────────────────────────────────────────────────
def _settings_path() -> str:
    from utils.paths import get_data_dir
    return os.path.join(get_data_dir(), "business_context.json")


def _load() -> dict:
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict) -> None:
    path = _settings_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def version() -> int:
    return _version


def _bump() -> None:
    global _version
    with _lock:
        _version += 1
        _card_cache.clear()


# ── reading Business Builder ────────────────────────────────────────────────
def _store(biz_id: str):
    """The live BizStore, shared with Business Builder so we never open a second connection."""
    if not biz_id:
        return None
    try:
        from core.biz.manager import manager
        return manager.store(biz_id)
    except Exception as e:
        log.warning("Couldn't open business %s: %s", biz_id, e)
        return None


def _ids() -> list[str]:
    try:
        from core.biz import store as st
        return st.list_ids()
    except Exception:
        return []


def _clip(text, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _name(b: dict) -> str:
    return b.get("name") or (b.get("plan") or {}).get("name") or "New business"


def list_businesses() -> list[dict]:
    out = []
    for bid in _ids():
        s = _store(bid)
        b = s.business() if s else None
        if not b:
            continue
        plan = b.get("plan") or {}
        out.append({
            "id": bid, "name": _name(b),
            "tagline": b.get("tagline") or plan.get("tagline") or "",
            "logo": (b.get("profile") or {}).get("logo") or "",
            "stage": b.get("stage") or "",
            "ready": bool(plan.get("offer")),
            "updated": b.get("updated") or b.get("created") or 0,
        })
    out.sort(key=lambda x: x["updated"] or 0, reverse=True)
    return out


def choice() -> str:
    """What the owner picked: a business id, "personal" or "auto"."""
    c = str(_load().get("active") or "auto")
    return c


def active_id() -> str | None:
    c = choice()
    if c == "personal":
        return None
    ids = _ids()
    if c != "auto" and c in ids:
        return c
    for b in list_businesses():          # auto, or the chosen one was deleted
        if b["ready"]:
            return b["id"]
    return None


def active() -> dict | None:
    bid = active_id()
    return next((b for b in list_businesses() if b["id"] == bid), None) if bid else None


def set_active(value: str) -> dict:
    value = str(value or "").strip() or "auto"
    if value not in ("auto", "personal") and value not in _ids():
        raise ValueError("No business with that id.")
    data = _load()
    data["active"] = value
    _save(data)
    _bump()
    log.info("Active business → %s", value)
    return state()


def state() -> dict:
    return {"choice": choice(), "active": active_id(), "businesses": list_businesses()}


def find(name_or_id: str) -> str | None:
    """Match a business by id or (part of) its name."""
    key = str(name_or_id or "").strip().lower()
    if not key:
        return None
    items = list_businesses()
    for b in items:
        if b["id"].lower() == key or b["name"].lower() == key:
            return b["id"]
    hits = [b["id"] for b in items if key in b["name"].lower()]
    return hits[0] if len(hits) == 1 else None


# ── counts ──────────────────────────────────────────────────────────────────
def _group(s, sql: str) -> dict:
    try:
        return {str(r["k"] or "none"): r["n"] for r in s.q(sql)}
    except Exception:
        return {}


def _numbers(s) -> dict:
    leads = _group(s, "SELECT json_extract(data,'$.stage') AS k, COUNT(*) AS n FROM docs WHERE coll='leads' GROUP BY k")
    mail = _group(s, "SELECT json_extract(data,'$.folder') AS k, COUNT(*) AS n FROM docs WHERE coll='mail' GROUP BY k")
    posts = _group(s, "SELECT status AS k, COUNT(*) AS n FROM posts GROUP BY k")
    ads = _group(s, "SELECT status AS k, COUNT(*) AS n FROM campaigns GROUP BY k")
    pending = _group(s, "SELECT kind AS k, COUNT(*) AS n FROM approvals WHERE status='pending' GROUP BY k")
    return {"leads": leads, "mail": mail, "posts": posts, "ads": ads, "pending": pending}


def _fmt_counts(d: dict) -> str:
    return ", ".join(f"{n} {k}" for k, n in sorted(d.items(), key=lambda kv: -kv[1])) or "none"


def _site(s) -> tuple[str, int]:
    try:
        live = s.one("SELECT url FROM site_versions WHERE published=1 AND url IS NOT NULL ORDER BY n DESC LIMIT 1")
        n = (s.one("SELECT MAX(n) AS n FROM site_versions") or {}).get("n") or 0
        return (live or {}).get("url") or "", int(n)
    except Exception:
        return "", 0


# ── the card ────────────────────────────────────────────────────────────────
def card(biz_id: str) -> str:
    now = time.monotonic()
    hit = _card_cache.get(biz_id)
    if hit and now - hit[0] < CARD_TTL:
        return hit[1]
    s = _store(biz_id)
    b = s.business() if s else None
    if not b:
        return ""
    plan = b.get("plan") or {}
    settings = b.get("settings") or {}
    lines = [f"Business: {_name(b)} (id {biz_id}, stage: {b.get('stage') or 'unknown'})"]
    for label, key, n in (("Tagline", "tagline", 160), ("Offer", "offer", 320), ("Audience", "audience", 260),
                          ("Pricing", "pricing", 220)):
        if plan.get(key):
            lines.append(f"{label}: {_clip(plan[key], n)}")
    if plan.get("channels"):
        lines.append("Channels: " + _clip("; ".join(map(str, plan["channels"]))[:400], 400))
    site, versions = _site(s)
    if site:
        lines.append(f"Website: {site}")
    elif versions:
        lines.append(f"Website: {versions} draft version(s) in Business Builder, not published yet")
    sender = settings.get("sender") or {}
    if sender.get("name"):
        lines.append(f"Sender name for emails: {sender['name']}")
    try:
        goals = [g["title"] for g in s.q("SELECT title FROM goals WHERE status='active' ORDER BY created LIMIT 5")]
    except Exception:
        goals = []
    if goals:
        lines.append("Current goals: " + "; ".join(_clip(g, 110) for g in goals))
    try:
        notes = s.q("SELECT kind, text FROM memory_notes WHERE kind IN ('instruction_do','instruction_dont','decision') "
                    "ORDER BY created DESC LIMIT 5")
    except Exception:
        notes = []
    if notes:
        tag = {"instruction_do": "Do", "instruction_dont": "Don't", "decision": "Decided"}
        lines.append("Owner's recent instructions: " + " | ".join(f"{tag.get(r['kind'], '')}: {_clip(r['text'], 140)}"
                                                                  for r in notes))
    nums = _numbers(s)
    lines.append(f"Numbers so far — leads: {_fmt_counts(nums['leads'])}; emails: {_fmt_counts(nums['mail'])}; "
                 f"posts: {_fmt_counts(nums['posts'])}; ad campaigns: {_fmt_counts(nums['ads'])}; "
                 f"waiting for owner approval: {_fmt_counts(nums['pending'])}.")
    try:
        from core.biz import metrics as MX
        m = MX.summary(s)
    except Exception:
        m = {"entries": 0}
    if m.get("entries"):
        t = m["total"]
        lines.append(f"Revenue recorded by the owner: {m['currency']} {t['revenue']:,.2f} from {m['first']} to {m['last']} "
                     f"({m['entries']} entries; orders {t['orders']:,.0f}, costs {t['costs']:,.2f}). Monthly detail: "
                     "business_context section=revenue.")
    else:
        lines.append("Revenue: none recorded yet (the owner can log sales in Business Builder › Settings › Revenue "
                     "or tell you to log them).")
    try:
        from core.shopify import sync as shop_sync
        shop_line = shop_sync.card_line(biz_id)
    except Exception:
        shop_line = ""
    if shop_line:
        lines.append(shop_line)
    text = "\n".join(lines)
    _card_cache[biz_id] = (now, text)
    return text


def prompt_block() -> str:
    """System-prompt block for the active business ("" in personal mode or with no business)."""
    try:
        from core.engine import trust
        if not trust.is_owner():        # messages from other people never see the business
            return ""
        bid = active_id()
        if not bid:
            return ""
        body = card(bid)
        if not body:
            return ""
        others = [f"{b['name']} ({b['id']})" for b in list_businesses() if b["id"] != bid]
    except Exception as e:
        log.warning("Business card failed: %s", e)
        return ""
    return (
        "\n--- THE USER'S BUSINESS (from Business Builder) ---\n"
        f"{body}\n"
        + (f"Their other businesses: {', '.join(others)}.\n" if others else "")
        + "Rules: business requests (leads, emails, marketing, content, research, pricing, code for the business) are "
        "for this business unless the user names another one or the request is clearly personal. Don't ask for "
        "details that are above. For more (full plan, leads, emails, research reports, website, posts and ads, "
        "files, products) call business_context. Ask only for what is truly missing. Leads you find and files you make "
        "for this business go into it: call business_context action=send (send_kind leads / file), and say they are "
        "now in Business Builder. Bigger ongoing jobs (outreach, posting, follow-ups) can be handed to Canto, the "
        "business's AI employee, with send_kind=task when the user agrees. Never invent figures "
        "(revenue, customers, results) that aren't in this data.\n"
    )


# ── sections ────────────────────────────────────────────────────────────────
def _docs(s, coll: str, limit: int) -> list[dict]:
    try:
        return s.all(coll, limit=limit)
    except Exception:
        return []


def section(biz_id: str, name: str, item: str = "", limit: int = 25) -> str:
    s = _store(biz_id)
    b = s.business() if s else None
    if not b:
        return "No business with that id."
    name = (name or "overview").lower()
    limit = max(1, min(int(limit or 25), 100))
    plan = b.get("plan") or {}

    if name == "overview":
        out = [card(biz_id), ""]
        for key in ("why", "steps", "goals"):
            v = plan.get(key)
            if v:
                out.append(f"{key.title()}: " + ("\n- " + "\n- ".join(map(str, v)) if isinstance(v, list) else str(v)))
        prof = b.get("profile") or {}
        if prof.get("logo"):
            out.append(f"Logo: {prof['logo']}")
        contact = (b.get("settings") or {}).get("contact")
        if contact:
            out.append(f"Public contact details: {json.dumps(contact, ensure_ascii=False)}")
        return "\n".join(out)

    if name == "leads":
        rows = _docs(s, "leads", 500)
        try:
            rows.sort(key=lambda r: -float(r.get("fit") or 0))
        except Exception:
            pass
        out = [f"{len(rows)} leads (best fit first, showing {min(limit, len(rows))}):"]
        for r in rows[:limit]:
            bits = [r.get("company") or r.get("name") or "?", r.get("stage") or "",
                    r.get("location") or "", r.get("email") or "no email",
                    f"fit {r['fit']}" if r.get("fit") else "", _clip(r.get("fit_why"), 120)]
            out.append("- " + " · ".join(x for x in bits if x) + f" (id {r.get('id')})")
        return "\n".join(out)

    if name == "mail":
        rows = _docs(s, "mail", limit)
        out = [f"Latest {len(rows)} emails:"]
        for r in rows:
            out.append(f"- [{r.get('folder') or r.get('kind') or ''}] to {r.get('to_name') or ''} <{r.get('to') or ''}>: "
                       f"{_clip(r.get('subject'), 120)}")
        return "\n".join(out)

    if name == "research":
        rows = [r for r in _docs(s, "research", 50) if r.get("md") or r.get("summary")]
        if item:
            r = next((x for x in rows if x.get("id") == item or item.lower() in str(x.get("title", "")).lower()), None)
            if not r:
                return "No research report matched that."
            return f"# {r.get('title')}\n\n{str(r.get('md') or r.get('summary') or '')[:8000]}"
        return "Research reports (pass item=<id> for the full report):\n" + "\n".join(
            f"- {r.get('title')} (id {r.get('id')}): {_clip(r.get('summary'), 200)}" for r in rows) if rows else "No research yet."

    if name == "site":
        try:
            vers = s.q("SELECT n, note, path, published, url FROM site_versions ORDER BY n DESC LIMIT 5")
        except Exception:
            vers = []
        if not vers:
            return "No website yet."
        out = ["Website versions (newest first):"]
        for v in vers:
            path = s.file_path(v["path"]) if v.get("path") else ""
            out.append(f"- v{v['n']}: {'published at ' + v['url'] if v.get('published') and v.get('url') else 'draft'}"
                       f"{' — ' + _clip(v['note'], 100) if v.get('note') else ''}{' — file: ' + path if path else ''}")
        return "\n".join(out)

    if name == "marketing":
        out = []
        try:
            posts = s.q("SELECT network, caption, status, url, stats FROM posts ORDER BY created DESC LIMIT ?", (limit,))
            camps = s.q("SELECT platform, name, objective, status, daily_budget, total_cap, currency, stats "
                        "FROM campaigns ORDER BY created DESC LIMIT 20")
        except Exception:
            posts, camps = [], []
        out.append(f"Social posts ({len(posts)}):" if posts else "No social posts yet.")
        for p in posts:
            out.append(f"- [{p.get('status')}] {p.get('network')}: {_clip(p.get('caption'), 140)}"
                       f"{' — ' + p['url'] if p.get('url') else ''}{' — stats ' + json.dumps(p['stats']) if p.get('stats') else ''}")
        out.append(f"Ad campaigns ({len(camps)}):" if camps else "No ad campaigns yet.")
        for c in camps:
            out.append(f"- [{c.get('status')}] {c.get('platform')} “{c.get('name')}” ({c.get('objective') or ''}), "
                       f"{c.get('daily_budget') or 0}/day cap {c.get('total_cap') or 0} {c.get('currency') or ''}"
                       f"{' — stats ' + json.dumps(c['stats']) if c.get('stats') else ''}")
        return "\n".join(out)

    if name == "revenue":
        from core.biz import metrics as MX
        m = MX.summary(s)
        if not m["entries"]:
            return "No revenue recorded yet. Don't estimate it; ask the owner for real figures if they're needed."
        out = [f"Revenue log ({m['currency']}, {m['entries']} entries, {m['first']} to {m['last']}). Totals: "
               f"revenue {m['total']['revenue']:,.2f}, orders {m['total']['orders']:,.0f}, "
               f"new customers {m['total']['customers']:,.0f}, costs {m['total']['costs']:,.2f}.", "By month:"]
        for mo in m["months"][:24]:
            out.append(f"- {mo['month']}: revenue {mo['revenue']:,.2f}, orders {mo['orders']:,.0f}, "
                       f"customers {mo['customers']:,.0f}, costs {mo['costs']:,.2f}")
        return "\n".join(out)

    if name == "store":
        from core.shopify import sync as shop_sync
        return shop_sync.section_text(biz_id, limit)

    if name == "memory":
        try:
            rows = s.q("SELECT kind, text, created FROM memory_notes ORDER BY created DESC LIMIT ?", (limit,))
        except Exception:
            rows = []
        return ("What Business Builder remembers (newest first):\n" + "\n".join(
            f"- {r['kind']}: {_clip(r['text'], 300)}" for r in rows)) if rows else "No notes yet."

    if name == "assets":
        try:
            rows = s.q("SELECT kind, title, path FROM assets ORDER BY created DESC LIMIT ?", (limit,))
        except Exception:
            rows = []
        return ("Files in the business library (newest first):\n" + "\n".join(
            f"- [{r['kind']}] {r['title']}{' — ' + (s.file_path(r['path']) or r['path']) if r.get('path') else ''}"
            for r in rows)) if rows else "No files yet."

    if name == "products":
        rows = _docs(s, "products", 20)
        return ("Software built for the business by CantoCode:\n" + "\n".join(
            f"- {r.get('name')} ({r.get('kind')}, {r.get('status')}) in {r.get('dir')}" for r in rows)) if rows else "No products yet."

    return f"Unknown section. Use one of: {', '.join(SECTIONS)}."


# ── shared with the Prospector ──────────────────────────────────────────────
def prospector_profile() -> dict:
    """Prospector profile keys the active business can fill (empty dict in personal mode)."""
    bid = active_id()
    s = _store(bid) if bid else None
    b = s.business() if s else None
    if not b:
        return {}
    plan = b.get("plan") or {}
    snd = (b.get("settings") or {}).get("sender") or {}
    return {k: v for k, v in {
        "offer": _clip(plan.get("offer"), 400),
        "offer_details": _clip(plan.get("pricing"), 400),
        "sender_name": snd.get("name") or "",
        "sender_address": snd.get("address") or "",
        "sender_company": snd.get("company") or _name(b),
    }.items() if v}


def save_sender(values: dict) -> bool:
    """Write sender details into the active business. False in personal mode (caller keeps its own copy)."""
    bid = active_id()
    s = _store(bid) if bid else None
    b = s.business() if s else None
    if not b:
        return False
    settings = b.get("settings") or {}
    snd = dict(settings.get("sender") or {})
    for src, dst in (("sender_name", "name"), ("sender_address", "address"), ("sender_company", "company")):
        v = str(values.get(src) or "").strip()
        if v:
            snd[dst] = v[:300]
    s.patch_business(settings={**settings, "sender": snd})
    _after_write(bid, "settings", "sender", "Sender details updated", "cantowork")
    return True


# ── results flowing back into the business ──────────────────────────────────
ACTORS = {"cantowork": "CantoWork", "cantocode": "CantoCode", "notebook": "Notebook",
          "design": "Canto Design", "meetings": "Meetings"}
SEND_KINDS = ("leads", "file", "task", "note", "revenue")
FILE_KINDS = {".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image",
              ".mp4": "video", ".webm": "video", ".mov": "video"}
TEXT_EXT = {".md", ".txt"}
MAX_FILE = 200 * 1024 * 1024


def _after_write(bid: str, app: str, action: str, label: str, actor: str, payload: dict | None = None):
    _card_cache.pop(bid, None)
    try:
        from core.biz.manager import manager
        manager.emit(bid, app, action, "done", label[:160],
                     {**(payload or {}), "detail": f"From {ACTORS.get(actor, actor)}"}, actor=actor)
        manager.push_state(bid)
    except Exception as e:
        log.warning("Couldn't record %s.%s for %s: %s", app, action, bid, e)


def _lead_from(d: dict) -> dict | None:
    name = _clip(d.get("company") or d.get("name"), 160)
    if not name:
        return None
    site = str(d.get("website") or d.get("source_url") or d.get("domain") or "").strip()
    if site and not site.startswith("http"):
        site = "https://" + site
    try:
        fit = max(0, min(100, int(float(d.get("fit") or d.get("fit_score") or 55))))
    except (TypeError, ValueError):
        fit = 55
    email = str(d.get("email") or "").strip()
    return {
        "name": name, "company": name, "role": _clip(d.get("role"), 80),
        "location": _clip(d.get("location") or d.get("city"), 120),
        # an address we were told about still has to be checked on their own site before mail goes out
        "email": email if "@" in email else "", "email_conf": "unknown",
        "phone": _clip(d.get("phone"), 40), "address": _clip(d.get("address"), 200),
        "source": _clip(d.get("source") or "CantoWork", 60), "source_url": site, "website": site,
        "fit": fit, "fit_why": _clip(d.get("why") or d.get("fit_why") or d.get("note"), 240),
        "category": _clip(d.get("category"), 80),
    }


def _prospector_leads(company_ids: list) -> list[dict]:
    """Prospector companies → lead dicts, with the best contact the Prospector found."""
    from core.prospecting import store as pst
    out = []
    for cid in company_ids[:200]:
        row = pst.q("SELECT * FROM companies WHERE id=?", (str(cid),))
        if not row:
            continue
        c = row[0]
        cs = pst.contacts_for(c["id"])
        # guessed addresses (pattern / accept_all) are left out: only ones seen published or verified
        best = next((x for x in cs if x.get("reach") in ("published", "verified")), None) or {}
        out.append({"company": c.get("name"), "website": c.get("domain") or "", "location": c.get("city") or "",
                    "email": best.get("email") or "", "phone": c.get("phone") or "", "address": c.get("address") or "",
                    "fit": c.get("fit_score") or 55, "why": c.get("fit_reasons") or "", "category": c.get("category") or "",
                    "source": "Prospector"})
    return out


async def send_to_business(kind: str, payload: dict, biz: str = "", actor: str = "cantowork") -> dict:
    """Put work done in another product into a business. Returns {ok, business, message, ...}.

    kind: leads  payload {leads: [{company, website, email, location, phone, why, fit}]} or {company_ids: [...]}
          file   payload {path, title?}
          task   payload {title}             queued for Canto, started on the next shift
          note   payload {text, type?}       decision | learning | fact | instruction_do | instruction_dont
    """
    bid = find(biz) if biz else active_id()
    if not bid:
        return {"ok": False, "message": "No business is active and none was named."}
    s = _store(bid)
    b = s.business() if s else None
    if not b:
        return {"ok": False, "message": "That business doesn't exist any more."}
    name = _name(b)
    kind = (kind or "").lower()
    payload = payload or {}
    actor = actor if actor in ACTORS else "cantowork"

    if kind == "leads":
        raw = list(payload.get("leads") or [])
        if payload.get("company_ids"):
            raw += _prospector_leads(list(payload["company_ids"]))
        from core.biz.leads import duplicate_of
        added, dupes, new_ids = [], 0, []
        for d in raw[:200]:
            lead = _lead_from(d) if isinstance(d, dict) else None
            if not lead:
                continue
            twin = duplicate_of(s, lead)
            if twin:
                dupes += 1
                continue
            row = s.put("leads", {"stage": "researched", **lead,
                                  "timeline": [{"ts": time.time(), "kind": "note", "text": f"Added from {ACTORS[actor]}"}]})
            added.append(row)
            new_ids.append(row["id"])
        if new_ids:
            _after_write(bid, "leads", "add", f"{len(added)} lead{'s' if len(added) != 1 else ''} added",
                         actor, {"leads": new_ids[:50]})
            try:   # read each lead's own site for a published email, the way Canto's own leads are checked
                import asyncio
                from core.biz.manager import manager
                emp = manager.employee(bid)
                if emp:
                    asyncio.get_running_loop().create_task(emp.check_leads(new_ids))
            except Exception as e:
                log.warning("Lead check not started: %s", e)
        msg = f"Added {len(added)} lead(s) to {name}" + (f"; {dupes} were already there" if dupes else "") + "."
        if added:
            msg += " Business Builder is checking each one's own website for a published email before any outreach."
        return {"ok": bool(added) or bool(dupes), "business": bid, "message": msg, "added": new_ids, "duplicates": dupes}

    if kind == "file":
        import shutil
        src = os.path.abspath(os.path.expanduser(str(payload.get("path") or "")))
        if not os.path.isfile(src):
            return {"ok": False, "message": "That file doesn't exist."}
        if os.path.getsize(src) > MAX_FILE:
            return {"ok": False, "message": "That file is over 200 MB."}
        from core.biz import store as st
        aid = st.new_id("a_")
        ext = os.path.splitext(src)[1].lower()
        rel = f"library/{aid}{ext}"
        dst = s.file_path(rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(src, dst)
        title = _clip(payload.get("title") or os.path.splitext(os.path.basename(src))[0], 120)
        meta = {"from": actor, "original": os.path.basename(src), "size": f"{os.path.getsize(src) / 1024:.0f} KB"}
        akind = FILE_KINDS.get(ext, "file")
        if ext in TEXT_EXT:
            try:
                with open(src, encoding="utf-8", errors="replace") as f:
                    meta["md"] = f.read(200_000)
                akind = "doc"
            except OSError:
                pass
        s.insert("assets", {"id": aid, "kind": akind, "title": title, "path": rel, "meta": meta})
        _after_write(bid, "library", "save", f"Saved “{title}” to the Library", actor, {"asset": aid})
        return {"ok": True, "business": bid, "message": f"Saved “{title}” to {name}'s Library.", "asset": aid}

    if kind == "task":
        title = _clip(payload.get("title"), 200)
        if len(title) < 4:
            return {"ok": False, "message": "Say what Canto should do."}
        from core.biz.manager import manager
        emp = manager.employee(bid)
        if not emp:
            return {"ok": False, "message": "Couldn't reach Canto for that business."}
        emp.add_owner_task(title, app=str(payload.get("app") or "research"))
        _after_write(bid, "tasks", "handoff", f"New task: {title}", actor)
        shift = (b.get("shift") or {}).get("status", "idle")
        when = "Canto is on shift and will pick it up next." if shift in ("working", "waiting", "resting") \
            else "Canto will do it on the next shift (start one in Business Builder)."
        return {"ok": True, "business": bid, "message": f"Handed to Canto at {name}: “{title}”. {when}"}

    if kind == "note":
        text = _clip(payload.get("text"), 600)
        if not text:
            return {"ok": False, "message": "The note is empty."}
        ntype = payload.get("type") if payload.get("type") in ("decision", "learning", "fact", "instruction_do",
                                                               "instruction_dont") else "fact"
        from core.biz import store as st
        s.insert("memory_notes", {"id": st.new_id("n_"), "kind": ntype, "text": text, "source": actor})
        _after_write(bid, "memory", "note", f"Noted: {text}", actor)
        return {"ok": True, "business": bid, "message": f"Saved to {name}'s memory as a {ntype.replace('_', ' ')}."}

    if kind == "revenue":
        from core.biz import metrics as MX
        try:
            row = MX.add(s, payload, source=actor)
        except ValueError as e:
            return {"ok": False, "message": str(e)}
        parts = [f"{k} {row[k]:,.2f}" for k in ("revenue", "costs") if row.get(k) is not None] + \
                [f"{k} {row[k]:,.0f}" for k in ("orders", "customers") if row.get(k) is not None]
        _after_write(bid, "system", "metrics", f"Revenue logged for {row['date']}: {', '.join(parts)}", actor)
        return {"ok": True, "business": bid, "message": f"Logged for {row['date']} in {name} ({row['currency']}): {', '.join(parts)}."}

    return {"ok": False, "message": f"kind must be one of {', '.join(SEND_KINDS)}."}


# ── brand kit (for Canto Design and CantoCode) ──────────────────────────────
_HEX = re.compile(r"(--[\w-]+)\s*:\s*(#[0-9a-fA-F]{6}|#[0-9a-fA-F]{3})\b")
_SKIP_VARS = ("hover", "muted", "border", "shadow", "light", "dark", "overlay")


def _site_html(s) -> str:
    try:
        v = s.one("SELECT path FROM site_versions WHERE published=1 ORDER BY n DESC LIMIT 1") \
            or s.one("SELECT path FROM site_versions ORDER BY n DESC LIMIT 1")
        p = s.file_path(v["path"]) if v and v.get("path") else None
        if p and os.path.exists(p):
            with open(p, encoding="utf-8", errors="replace") as f:
                return f.read(400_000)
    except Exception:
        pass
    return ""


def brand_kit(biz_id: str = "") -> dict:
    """The business's real brand: name, tagline, logo file, colours and fonts read from its own
    website. Only what exists — nothing is invented. {} for no business / personal mode."""
    bid = biz_id or active_id()
    s = _store(bid) if bid else None
    if not s:
        return {}
    b = s.business()
    plan = b.get("plan") or {}
    kit = {"business": bid, "name": _name(b), "tagline": _clip(plan.get("tagline"), 160)}
    logo = ""
    for rel in ("brand/logo.png", "brand/logo.jpg", "brand/logo.svg", "brand/logo.webp"):
        p = s.file_path(rel)
        if p and os.path.exists(p):
            logo = p
            break
    if logo:
        kit["logo"] = logo
    html = _site_html(s)
    if html:
        seen, colors = set(), []
        for var, hx in _HEX.findall(html):
            hx = hx.lower()
            if any(w in var.lower() for w in _SKIP_VARS) or hx in seen:
                continue
            seen.add(hx)
            colors.append(hx)
        if colors:
            kit["colors"] = colors[:6]
        fonts = []
        for f in re.findall(r"family=([A-Za-z0-9+ ]+)", html) + re.findall(r"font-family\s*:\s*['\"]?([A-Za-z0-9 ]+)", html):
            f = f.replace("+", " ").strip()
            if f and f.lower() not in ("sans", "serif", "sans serif", "monospace", "system ui", "ui monospace", "inherit", "var", "ui", "system") \
                    and f not in fonts:
                fonts.append(f)
        if fonts:
            kit["fonts"] = fonts[:3]
    if plan.get("audience"):
        kit["audience"] = _clip(plan["audience"], 200)
    return kit


# ── project folders linked to a business (CantoCode) ────────────────────────
def _norm_dir(d: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(d or "").strip()))) if d else ""


def project_business(directory: str) -> str:
    """The business a CantoCode project folder is linked to ("" when none / unlinked).
    A parent folder's link covers its subfolders."""
    d = _norm_dir(directory)
    if not d:
        return ""
    links = _load().get("projects") or {}
    best = ""
    for folder, bid in links.items():
        if (d == folder or d.startswith(folder.rstrip("/\\") + os.sep)) and len(folder) > len(best):
            best = folder
    bid = links.get(best, "") if best else ""
    return bid if bid in ("none",) or bid in _ids() else ""


def link_project(directory: str, biz_id: str) -> dict:
    """Link a folder to a business id, "none" (never use a business here) or "" (forget the link)."""
    d = _norm_dir(directory)
    if not d:
        raise ValueError("No project folder.")
    if biz_id not in ("", "none") and biz_id not in _ids():
        raise KeyError("No business with that id.")
    with _lock:
        data = _load()
        links = data.setdefault("projects", {})
        if biz_id:
            links[d] = biz_id
        else:
            links.pop(d, None)
        _save(data)
    return project_state(directory)


def project_state(directory: str) -> dict:
    linked = project_business(directory)
    act = active_id()
    use = "" if linked == "none" else (linked or act or "")
    names = {b["id"]: b["name"] for b in list_businesses()}
    return {"directory": directory, "linked": linked, "active": act or "", "using": use,
            "name": names.get(use, ""), "businesses": list_businesses()}


def code_block(directory: str) -> str:
    """CantoCode system-prompt block: the business this project is for."""
    try:
        linked = project_business(directory)
        if linked == "none":
            return ""
        bid = linked or active_id()
        if not bid:
            return ""
        body = card(bid)
        if not body:
            return ""
        kit = brand_kit(bid)
    except Exception as e:
        log.warning("CantoCode business block failed: %s", e)
        return ""
    brand = []
    if kit.get("colors"):
        brand.append("colours " + ", ".join(kit["colors"]))
    if kit.get("fonts"):
        brand.append("fonts " + ", ".join(kit["fonts"]))
    if kit.get("logo"):
        brand.append("logo file " + kit["logo"])
    how = ("This project folder is linked to this business: what you build here is for it."
           if linked else
           "This is the user's active business. Use it only when the project is clearly for it (a site, tool, "
           "landing page, store or automation for the business); ignore it for unrelated code.")
    return (
        "\n# The user's business (from Business Builder)\n"
        f"{how}\n{body}\n"
        + (f"Brand from its website: {'; '.join(brand)}. Match it in anything customer-facing.\n" if brand else "")
        + "Use real details above for copy (name, offer, pricing, contact); never invent prices, testimonials, "
        "customer counts or results — leave a clearly marked placeholder instead. The user can link or unlink "
        "this folder with /business.\n"
    )
