"""
Canto Prospector — who to contact, and can we actually reach them.

Order of preference for an address:
  1. published   — the address is printed on their own website or listing
  2. verified    — a verification service confirmed the mailbox exists
  3. accept_all  — the domain accepts every address, so it can't be confirmed
  4. pattern     — built from the company's address format; NOT confirmed
  5. unknown     — nothing to go on

Only `published` and `verified` are sendable by default. A pattern-built
address is a guess, and the outbox check refuses guesses — bounces burn the
sender's domain. Live SMTP probing is not used: home connections can't reach
port 25 and the big mail hosts accept everything from unknown IPs anyway.

Optional verification keys (environment / .env): ZEROBOUNCE_API_KEY or
REOON_API_KEY. Without one, named people only get pattern addresses.
"""

from __future__ import annotations

import asyncio
import os
import re
import unicodedata

import httpx

from core.prospecting import store
from core.prospecting.siteread import GENERIC_BOXES
from utils.logger import get_logger

log = get_logger(__name__)

SENDABLE = {"published", "verified"}

# Address formats, written with {f}irst, {l}ast, and initials {fi}/{li}.
FORMATS = ["{f}", "{f}.{l}", "{f}{l}", "{fi}{l}", "{f}{li}", "{fi}.{l}", "{f}_{l}", "{l}", "{l}.{f}", "{f}-{l}"]


def _ascii(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", s.lower())


def build(fmt: str, first: str, last: str, domain: str) -> str:
    f, l = _ascii(first), _ascii(last)
    if not f or ("{l" in fmt and not l):
        return ""
    local = fmt.format(f=f, l=l, fi=f[:1], li=l[:1])
    return f"{local}@{domain}"


def infer_format(email: str, first: str, last: str) -> str | None:
    local, _, domain = (email or "").lower().partition("@")
    for fmt in FORMATS:
        if build(fmt, first, last, domain) == email.lower():
            return fmt
    return None


async def mail_host(domain: str) -> str:
    """'google', 'microsoft', 'other', or 'none' (no MX = can't receive mail)."""
    def lookup():
        try:
            import dns.resolver
            answers = dns.resolver.resolve(domain, "MX", lifetime=6)
            hosts = sorted(((r.preference, str(r.exchange).lower()) for r in answers))
            return hosts[0][1] if hosts else ""
        except Exception as e:
            name = type(e).__name__
            return "" if name in ("NXDOMAIN", "NoAnswer", "NoNameservers") else "?"
    host = await asyncio.to_thread(lookup)
    if host == "?":
        return "other"
    if not host:
        return "none"
    if "google" in host or "googlemail" in host:
        return "google"
    if "outlook" in host or "protection.outlook" in host or "microsoft" in host:
        return "microsoft"
    return "other"


async def verify(email: str) -> tuple[str, str]:
    """Ask a verification service about one address. Returns (reach, note)."""
    zb, reoon = os.getenv("ZEROBOUNCE_API_KEY", ""), os.getenv("REOON_API_KEY", "")
    try:
        async with httpx.AsyncClient(timeout=25) as c:
            if zb:
                r = await c.get("https://api.zerobounce.net/v2/validate", params={"api_key": zb, "email": email})
                st = (r.json().get("status") or "").lower()
                return {"valid": ("verified", "ZeroBounce: valid"), "catch-all": ("accept_all", "ZeroBounce: catch-all"),
                        "invalid": ("bad", "ZeroBounce: invalid"), "spamtrap": ("bad", "ZeroBounce: spam trap"),
                        "abuse": ("bad", "ZeroBounce: abuse address"), "do_not_mail": ("bad", "ZeroBounce: do not mail")
                        }.get(st, ("pattern", f"ZeroBounce: {st or 'unknown'}"))
            if reoon:
                r = await c.get("https://emailverifier.reoon.com/api/v1/verify",
                                params={"email": email, "key": reoon, "mode": "power"})
                st = (r.json().get("status") or "").lower()
                return {"safe": ("verified", "Reoon: safe"), "valid": ("verified", "Reoon: valid"),
                        "catch_all": ("accept_all", "Reoon: catch-all"), "invalid": ("bad", "Reoon: invalid"),
                        "disabled": ("bad", "Reoon: disabled"), "disposable": ("bad", "Reoon: disposable"),
                        "spamtrap": ("bad", "Reoon: spam trap")}.get(st, ("pattern", f"Reoon: {st or 'unknown'}"))
    except Exception as e:
        return "pattern", f"verification failed: {str(e)[:80]}"
    if gateway_url():
        return await _verify_via_gateway(email)
    return "pattern", "no verification service available"


def gateway_url() -> str:
    """CantoWork's hosted verification service (holds the shared key server-side)."""
    import config
    return (os.getenv("VERIFY_GATEWAY_URL") or getattr(config, "VERIFY_GATEWAY_URL", "") or "").rstrip("/")


async def _verify_via_gateway(email: str) -> tuple[str, str]:
    from core.plugins import plugin_manager     # same signed install token as the Plugins gateway
    for attempt in (0, 1):
        try:
            tok = await plugin_manager._gateway_token(renew=attempt == 1)
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(gateway_url(), json={"email": email}, headers={"Authorization": f"Bearer {tok}"})
        except Exception as e:
            return "pattern", f"verification service unreachable ({type(e).__name__})"
        if r.status_code == 401 and attempt == 0:
            continue
        if r.status_code == 429:
            return "pattern", "today's verification allowance is used up"
        if r.status_code != 200:
            return "pattern", f"verification service error {r.status_code}"
        data = r.json()
        reach = data.get("reach")
        return ({"verified": "verified", "accept_all": "accept_all", "bad": "bad"}.get(reach, "pattern"),
                data.get("note") or "not confirmed")
    return "pattern", "verification service rejected the request"


def has_verifier() -> bool:
    return bool(os.getenv("ZEROBOUNCE_API_KEY") or os.getenv("REOON_API_KEY") or gateway_url())


async def find_for_company(company_id: str, verify_addresses: bool = True) -> dict:
    co = store.company(company_id)
    if not co:
        return {"ok": False, "error": "unknown company"}
    domain = co.get("domain") or ""
    people = store.contacts_for(company_id)
    if not domain:
        return {"ok": True, "company": co["name"], "note": "no website domain; use the phone or contact form",
                "contacts": people}

    host = await mail_host(domain)
    store.add_fact(company_id, "mail_host", host, 0.9)
    if host == "none":
        for p in people:
            if p.get("email", "").endswith("@" + domain):
                store.upsert_contact(company_id, {**p, "reach": "bad", "reach_note": "domain has no mail server"})
        return {"ok": True, "company": co["name"], "note": "domain can't receive email (no MX record)",
                "contacts": store.contacts_for(company_id)}

    # Learn the company's address format from any personal address on their site.
    fmt = None
    for p in people:
        e = p.get("email") or ""
        if e.endswith("@" + domain) and e.split("@")[0] not in GENERIC_BOXES:
            for q in people:
                if q.get("first_name") and q.get("last_name"):
                    fmt = infer_format(e, q["first_name"], q["last_name"]) or fmt
            if not fmt and p.get("first_name"):
                fmt = infer_format(e, p["first_name"], p.get("last_name") or "")
    if fmt:
        store.add_fact(company_id, "email_format", fmt, 0.8)

    checked = 0
    for p in people:
        if p.get("email") or not p.get("first_name"):
            continue
        guesses = [fmt] if fmt else (["{f}"] if not p.get("last_name") else ["{f}", "{f}.{l}", "{fi}{l}"])
        chosen, reach, note = "", "pattern", "built from a common address format, not confirmed"
        if fmt:
            note = f"built from this company's address format ({fmt})"
        for g in guesses:
            cand = build(g, p["first_name"], p.get("last_name") or "", domain)
            if not cand:
                continue
            chosen = chosen or cand
            if verify_addresses and has_verifier() and checked < 6:
                checked += 1
                r, n = await verify(cand)
                if r in ("verified", "accept_all"):
                    chosen, reach, note = cand, r, n
                    break
                if r == "bad":
                    note = n
                    continue
            else:
                break
        if chosen:
            store.upsert_contact(company_id, {"id": p["id"], "full_name": p["full_name"], "email": chosen,
                                              "reach": reach, "reach_note": note})

    # Check published addresses too, when a verifier is available.
    if verify_addresses and has_verifier():
        for p in store.contacts_for(company_id):
            if p.get("reach") == "published" and checked < 8 and p.get("email"):
                checked += 1
                r, n = await verify(p["email"])
                if r == "bad":
                    store.upsert_contact(company_id, {**p, "reach": "bad", "reach_note": n})

    out = store.contacts_for(company_id)
    return {"ok": True, "company": co["name"], "mail_host": host, "email_format": fmt,
            "sendable": sum(1 for c in out if c.get("reach") in SENDABLE), "contacts": out,
            "note": "" if has_verifier() else
            "No verification key set, so addresses for named people stay unconfirmed and won't be sent to. "
            "Published addresses (on their website) can be used."}
