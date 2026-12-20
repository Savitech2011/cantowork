"""
Canto Prospector — pipeline storage.

One SQLite file per user (data/prospecting/pipeline.db). What we learn about a
company is stored as individual facts (kind + value + confidence + where we
saw it) instead of fixed columns, so a new kind of fact needs no migration and
every claim an email makes can be traced back to its source page.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid

from utils.paths import get_data_dir

_LOCK = threading.RLock()
_CONN: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS profile (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS companies (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    domain      TEXT,
    website     TEXT,
    phone       TEXT,
    category    TEXT,
    address     TEXT,
    city        TEXT,
    country     TEXT,
    lat         REAL,
    lon         REAL,
    source      TEXT,
    status      TEXT DEFAULT 'new',      -- new | read | shortlisted | contacted | replied | won | lost | skipped
    fit_score   INTEGER,
    fit_reasons TEXT,
    notes       TEXT,
    created_at  REAL,
    updated_at  REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_companies_domain ON companies(domain) WHERE domain IS NOT NULL AND domain != '';
CREATE INDEX IF NOT EXISTS ix_companies_status ON companies(status);

CREATE TABLE IF NOT EXISTS facts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    value       TEXT,
    confidence  REAL DEFAULT 1.0,
    source_url  TEXT,
    seen_at     REAL
);
CREATE INDEX IF NOT EXISTS ix_facts_company ON facts(company_id, kind);

CREATE TABLE IF NOT EXISTS contacts (
    id          TEXT PRIMARY KEY,
    company_id  TEXT NOT NULL,
    full_name   TEXT,
    first_name  TEXT,
    last_name   TEXT,
    role        TEXT,
    email       TEXT,
    reach       TEXT DEFAULT 'unknown',  -- published | verified | accept_all | pattern | unknown | bad
    reach_note  TEXT,
    linkedin    TEXT,
    source_url  TEXT,
    created_at  REAL
);
CREATE INDEX IF NOT EXISTS ix_contacts_company ON contacts(company_id);

CREATE TABLE IF NOT EXISTS outbox (
    id          TEXT PRIMARY KEY,
    company_id  TEXT,
    contact_id  TEXT,
    to_email    TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    step        INTEGER DEFAULT 1,       -- 1 = first touch, 2/3 = follow-ups, 0 = reply
    send_after  REAL,
    status      TEXT DEFAULT 'pending',  -- pending | approved | rejected | sent | blocked | cancelled
    check_notes TEXT,
    sent_via    TEXT,
    sent_at     REAL,
    created_at  REAL
);
CREATE INDEX IF NOT EXISTS ix_outbox_status ON outbox(status);

CREATE TABLE IF NOT EXISTS replies (
    id          TEXT PRIMARY KEY,
    company_id  TEXT,
    from_email  TEXT,
    body        TEXT,
    category    TEXT,
    stage       TEXT,
    needs_human INTEGER DEFAULT 0,
    created_at  REAL
);

CREATE TABLE IF NOT EXISTS opt_outs (
    value      TEXT PRIMARY KEY,         -- an address or a whole @domain
    reason     TEXT,
    created_at REAL
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT,
    detail     TEXT,
    created_at REAL
);
"""


def db_path() -> str:
    folder = os.path.join(get_data_dir(), "prospecting")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "pipeline.db")


def conn() -> sqlite3.Connection:
    global _CONN
    with _LOCK:
        if _CONN is None:
            c = sqlite3.connect(db_path(), check_same_thread=False, timeout=15)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            c.commit()
            _CONN = c
        return _CONN


def reset_for_tests(path: str):
    """Point the store at a throwaway database (used by tests)."""
    global _CONN
    with _LOCK:
        if _CONN is not None:
            _CONN.close()
        c = sqlite3.connect(path, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.executescript(SCHEMA)
        _CONN = c


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def q(sql: str, args: tuple = ()) -> list[dict]:
    with _LOCK:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def x(sql: str, args: tuple = ()) -> int:
    with _LOCK:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur.rowcount


def log_event(kind: str, detail: str | dict):
    if not isinstance(detail, str):
        detail = json.dumps(detail, ensure_ascii=False)
    x("INSERT INTO events(kind, detail, created_at) VALUES (?,?,?)", (kind, detail[:2000], time.time()))


# ── target profile (who we sell to, what we offer, who is sending) ──────────
PROFILE_KEYS = (
    "offer",            # what the user sells, in one or two sentences
    "offer_details",    # pricing, proof points, anything emails may cite
    "industries",       # comma list of target business types
    "locations",        # comma list of cities / regions
    "company_size",     # e.g. "1-50 staff"
    "decision_roles",   # owner, founder, marketing manager…
    "wanted_signals",   # facts that make a lead better (comma list of fact kinds)
    "excluded_signals", # facts that disqualify a lead
    "sender_name",
    "sender_company",
    "sender_email",
    "sender_address",   # postal address — required in cold email by CAN-SPAM
    "daily_send_limit",
    "tone",
)


def own_profile() -> dict:
    """Only what was saved in the Prospector itself."""
    rows = q("SELECT key, value FROM profile")
    return {r["key"]: r["value"] for r in rows}


def get_profile() -> dict:
    """The Prospector's profile, joined with the active business in Business Builder:
    sender details come from the business (one copy), its offer fills an empty offer."""
    prof = own_profile()
    try:
        from core import business_context as bc
        biz = bc.prospector_profile()
    except Exception:
        biz = {}
    for k, v in biz.items():
        if v and (k in BUSINESS_OWNED or not prof.get(k)):
            prof[k] = v
    return prof


# keys whose value lives in the business while one is active
BUSINESS_OWNED = ("sender_name", "sender_address", "sender_company")


def set_profile(values: dict) -> dict:
    try:
        from core import business_context as bc
        owned = {k: values[k] for k in BUSINESS_OWNED if values.get(k)}
        if owned and bc.save_sender(owned):
            values = {k: v for k, v in values.items() if k not in owned}
    except Exception:
        pass
    for k, v in values.items():
        if k in PROFILE_KEYS and v is not None and str(v).strip() != "":
            x("INSERT INTO profile(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (k, str(v).strip()))
    return get_profile()


def split_list(value: str | list | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return [p.strip() for p in str(value).replace(";", ",").split(",") if p.strip()]


# ── companies + facts ───────────────────────────────────────────────────────
def upsert_company(c: dict) -> tuple[str, bool]:
    """Insert a company or merge into the one with the same domain/name+city.
    Returns (id, created)."""
    now = time.time()
    domain = (c.get("domain") or "").lower().strip() or None
    existing = None
    if domain:
        rows = q("SELECT * FROM companies WHERE domain=?", (domain,))
        existing = rows[0] if rows else None
    if not existing and c.get("name"):
        rows = q("SELECT * FROM companies WHERE lower(name)=lower(?) AND coalesce(lower(city),'')=coalesce(lower(?),'')",
                 (c["name"], c.get("city") or ""))
        existing = rows[0] if rows else None
    cols = ("name", "domain", "website", "phone", "category", "address", "city", "country", "lat", "lon", "source")
    if existing:
        sets, args = [], []
        for k in cols:
            v = domain if k == "domain" else c.get(k)
            if v not in (None, "") and not existing.get(k):
                sets.append(f"{k}=?")
                args.append(v)
        if sets:
            x(f"UPDATE companies SET {', '.join(sets)}, updated_at=? WHERE id=?", (*args, now, existing["id"]))
        return existing["id"], False
    cid = new_id("co")
    vals = [domain if k == "domain" else c.get(k) for k in cols]
    x(f"INSERT INTO companies(id, {', '.join(cols)}, status, created_at, updated_at) "
      f"VALUES (?, {', '.join('?' * len(cols))}, 'new', ?, ?)", (cid, *vals, now, now))
    return cid, True


def add_fact(company_id: str, kind: str, value="", confidence: float = 1.0, source_url: str = ""):
    if isinstance(value, (list, dict)):
        value = json.dumps(value, ensure_ascii=False)
    x("DELETE FROM facts WHERE company_id=? AND kind=? AND coalesce(value,'')=?",
      (company_id, kind, str(value)))
    x("INSERT INTO facts(company_id, kind, value, confidence, source_url, seen_at) VALUES (?,?,?,?,?,?)",
      (company_id, kind, str(value), float(confidence), source_url, time.time()))


def clear_facts(company_id: str, origin_prefix: str = ""):
    if origin_prefix:
        x("DELETE FROM facts WHERE company_id=? AND kind LIKE ?", (company_id, origin_prefix + "%"))
    else:
        x("DELETE FROM facts WHERE company_id=?", (company_id,))


def facts_for(company_id: str) -> list[dict]:
    return q("SELECT kind, value, confidence, source_url FROM facts WHERE company_id=? ORDER BY kind", (company_id,))


def company(company_id_or_domain: str) -> dict | None:
    key = (company_id_or_domain or "").strip()
    rows = q("SELECT * FROM companies WHERE id=? OR domain=? OR lower(name)=lower(?) LIMIT 1", (key, key.lower(), key))
    return rows[0] if rows else None


def set_status(company_id: str, status: str):
    x("UPDATE companies SET status=?, updated_at=? WHERE id=?", (status, time.time(), company_id))


# ── contacts ────────────────────────────────────────────────────────────────
def upsert_contact(company_id: str, c: dict) -> str:
    email = (c.get("email") or "").lower().strip() or None
    rows = []
    if email:
        rows = q("SELECT id FROM contacts WHERE company_id=? AND email=?", (company_id, email))
    if not rows and c.get("full_name"):
        rows = q("SELECT id FROM contacts WHERE company_id=? AND lower(full_name)=lower(?)",
                 (company_id, c["full_name"]))
    fields = ("full_name", "first_name", "last_name", "role", "email", "reach", "reach_note", "linkedin", "source_url")
    if rows:
        cid = rows[0]["id"]
        for k in fields:
            v = email if k == "email" else c.get(k)
            if v not in (None, ""):
                x(f"UPDATE contacts SET {k}=? WHERE id=?", (v, cid))
        return cid
    cid = new_id("ct")
    x(f"INSERT INTO contacts(id, company_id, {', '.join(fields)}, created_at) VALUES (?,?,{', '.join('?' * len(fields))},?)",
      (cid, company_id, *[email if k == "email" else c.get(k) for k in fields], time.time()))
    return cid


def contacts_for(company_id: str) -> list[dict]:
    return q("SELECT * FROM contacts WHERE company_id=? ORDER BY "
             "CASE reach WHEN 'verified' THEN 0 WHEN 'published' THEN 1 WHEN 'accept_all' THEN 2 "
             "WHEN 'pattern' THEN 3 ELSE 4 END", (company_id,))


# ── opt-outs ────────────────────────────────────────────────────────────────
def is_opted_out(email: str) -> bool:
    email = (email or "").lower().strip()
    if not email:
        return False
    domain = "@" + email.split("@")[-1]
    return bool(q("SELECT 1 FROM opt_outs WHERE value IN (?, ?)", (email, domain)))


def add_opt_out(value: str, reason: str = ""):
    value = (value or "").lower().strip()
    if not value:
        return
    x("INSERT OR REPLACE INTO opt_outs(value, reason, created_at) VALUES (?,?,?)", (value, reason, time.time()))
    # Anything still queued for them is cancelled immediately.
    if value.startswith("@"):
        x("UPDATE outbox SET status='cancelled', check_notes='recipient opted out' "
          "WHERE status IN ('pending','approved') AND to_email LIKE ?", ("%" + value,))
    else:
        x("UPDATE outbox SET status='cancelled', check_notes='recipient opted out' "
          "WHERE status IN ('pending','approved') AND to_email=?", (value,))
