"""
Business Builder — per-business storage.

Every business Canto runs gets its own folder under <data>/biz/<id>/:
  biz.db     SQLite: profile, goals, memory, tasks, suggestions, workers,
             approvals, assets, posts, campaigns, schedule, and the
             append-only event log the workspace replays
  files/     everything Canto makes (sites, images, videos, documents)

Leads live in the Canto Prospector pipeline (core/prospecting), scoped by
business id, so one lead engine serves the chat agent and Canto alike.

Writes are serialized per business with a lock; every connection uses WAL so
the UI can read while the employee writes.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
import time
import uuid

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS business (
  id TEXT PRIMARY KEY,
  name TEXT, tagline TEXT, mode TEXT, source TEXT,
  stage TEXT DEFAULT 'onboarding',
  profile TEXT DEFAULT '{}',      -- offer, audience, pricing, channels, site url …
  plan TEXT DEFAULT '{}',         -- the approved plan
  policy TEXT DEFAULT '{}',       -- approvals: ask_first / on_his_own per category
  settings TEXT DEFAULT '{}',     -- work hours, spend cap, worker limit, models
  shift TEXT DEFAULT '{}',        -- current shift state
  created REAL, updated REAL
);

CREATE TABLE IF NOT EXISTS goals (
  id TEXT PRIMARY KEY, title TEXT, metric TEXT, target TEXT,
  status TEXT DEFAULT 'active', created REAL
);

CREATE TABLE IF NOT EXISTS memory_notes (
  id TEXT PRIMARY KEY, kind TEXT,   -- fact | decision | learning | instruction_do | instruction_dont
  text TEXT, source TEXT, created REAL
);

CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, title TEXT, why TEXT, app TEXT,
  status TEXT DEFAULT 'queued',    -- queued | running | waiting | done | blocked | interrupted | cancelled
  origin TEXT,                     -- planner | owner | followup | signal
  score REAL DEFAULT 0, parent TEXT, worker TEXT,
  journal TEXT DEFAULT '{}', result TEXT DEFAULT '',
  created REAL, started REAL, finished REAL
);

CREATE TABLE IF NOT EXISTS suggestions (
  id TEXT PRIMARY KEY, title TEXT, why TEXT, app TEXT, icon TEXT,
  rank REAL DEFAULT 0,
  state TEXT DEFAULT 'queued',     -- queued | shown | explored | dismissed
  reason TEXT DEFAULT '', task TEXT, created REAL, decided REAL
);

CREATE TABLE IF NOT EXISTS workers (
  id TEXT PRIMARY KEY, name TEXT, role TEXT, brief TEXT, tools TEXT DEFAULT '[]',
  status TEXT DEFAULT 'working',   -- working | done | stopped | failed
  progress TEXT DEFAULT '', task TEXT, color TEXT,
  result TEXT DEFAULT '', created REAL, finished REAL
);

CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, kind TEXT,  -- email | reply | post | site_publish | ad_launch | spend | other
  title TEXT, context TEXT DEFAULT '{}', payload TEXT DEFAULT '{}',
  status TEXT DEFAULT 'pending',   -- pending | approved | declined | saved | sending | sent | failed
  idem TEXT, send_at REAL, task TEXT, created REAL, decided REAL
);

CREATE TABLE IF NOT EXISTS assets (
  id TEXT PRIMARY KEY, kind TEXT,  -- site | image | video | doc | sheet | deck | report | post | ad
  title TEXT, path TEXT, meta TEXT DEFAULT '{}', task TEXT, created REAL
);

CREATE TABLE IF NOT EXISTS site_versions (
  id TEXT PRIMARY KEY, n INTEGER, note TEXT, path TEXT,
  published INTEGER DEFAULT 0, url TEXT, created REAL
);

CREATE TABLE IF NOT EXISTS posts (
  id TEXT PRIMARY KEY, network TEXT, caption TEXT, media TEXT DEFAULT '[]',
  status TEXT DEFAULT 'draft',     -- draft | waiting | scheduled | posted | set_aside | failed
  post_at REAL, url TEXT, stats TEXT DEFAULT '{}', created REAL
);

CREATE TABLE IF NOT EXISTS campaigns (
  id TEXT PRIMARY KEY, platform TEXT, name TEXT, objective TEXT,
  audience TEXT DEFAULT '{}', creative TEXT DEFAULT '{}',
  daily_budget REAL, total_cap REAL, currency TEXT DEFAULT 'USD',
  status TEXT DEFAULT 'draft',     -- draft | waiting | running | paused | ended
  stats TEXT DEFAULT '{}', created REAL
);

CREATE TABLE IF NOT EXISTS schedule_items (
  id TEXT PRIMARY KEY, kind TEXT, title TEXT, at REAL, ref TEXT, created REAL
);

-- flexible records the apps keep (research, pages, leads, mail, conversations,
-- chat, shifts): one JSON document per row, grouped by collection
CREATE TABLE IF NOT EXISTS docs (
  coll TEXT, id TEXT, data TEXT, created REAL, updated REAL,
  PRIMARY KEY (coll, id)
);
CREATE INDEX IF NOT EXISTS docs_coll ON docs(coll, created);

CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL, actor TEXT, app TEXT, action TEXT, phase TEXT,
  target TEXT, label TEXT, payload TEXT DEFAULT '{}', task TEXT
);
CREATE INDEX IF NOT EXISTS ev_ts ON events(ts);
"""

JSON_COLS = {"profile", "plan", "policy", "settings", "shift", "journal", "tools",
             "context", "payload", "meta", "media", "stats", "audience", "creative"}


def now() -> float:
    return time.time()


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:10]}"


def root() -> str:
    from utils.paths import get_data_dir
    r = os.path.join(get_data_dir(), "biz")
    os.makedirs(r, exist_ok=True)
    return r


def _row(r: sqlite3.Row | None) -> dict | None:
    if r is None:
        return None
    d = dict(r)
    for k in JSON_COLS & d.keys():
        try:
            d[k] = json.loads(d[k]) if d[k] else ({} if k not in ("tools", "media") else [])
        except (TypeError, ValueError):
            pass
    return d


def _enc(v):
    return json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (dict, list)) else v


class BizStore:
    """One business's database + files folder."""

    def __init__(self, biz_id: str):
        self.id = biz_id
        self.dir = os.path.join(root(), biz_id)
        self.files = os.path.join(self.dir, "files")
        os.makedirs(self.files, exist_ok=True)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(os.path.join(self.dir, "biz.db"), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        for table, col in (("schedule_items", "status TEXT"), ("schedule_items", "note TEXT"), ("posts", "approval TEXT"),
                           ("posts", "error TEXT"), ("posts", "how TEXT"), ("posts", "posted_at REAL"),
                           ("schedule_items", "detail TEXT"), ("schedule_items", "by TEXT"),
                           ("campaigns", "approval TEXT"), ("campaigns", "error TEXT"), ("campaigns", "remote_id TEXT"),
                           ("campaigns", "synced REAL"), ("campaigns", "launched REAL")):
            try:                                    # columns added after the first release
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
            except sqlite3.OperationalError:
                pass
        self._db.execute("INSERT OR IGNORE INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        self._db.commit()

    def close(self):
        with self._lock:
            try:
                self._db.close()
            except Exception:
                pass

    # ── generic helpers ─────────────────────────────────────────────────────
    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [_row(r) for r in self._db.execute(sql, args).fetchall()]

    def one(self, sql: str, args: tuple = ()) -> dict | None:
        with self._lock:
            return _row(self._db.execute(sql, args).fetchone())

    def insert(self, table: str, row: dict) -> dict:
        row = dict(row)
        row.setdefault("created", now())
        cols = ",".join(row)
        with self._lock:
            self._db.execute(f"INSERT OR REPLACE INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})",
                             tuple(_enc(v) for v in row.values()))
            self._db.commit()
        return row

    def update(self, table: str, row_id: str, **fields) -> None:
        if not fields:
            return
        sets = ",".join(f"{k}=?" for k in fields)
        with self._lock:
            self._db.execute(f"UPDATE {table} SET {sets} WHERE id=?",
                             tuple(_enc(v) for v in fields.values()) + (row_id,))
            self._db.commit()

    def delete_row(self, table: str, row_id: str) -> None:
        with self._lock:
            self._db.execute(f"DELETE FROM {table} WHERE id=?", (row_id,))
            self._db.commit()

    # ── flexible documents ──────────────────────────────────────────────────
    def put(self, coll: str, doc: dict) -> dict:
        doc = dict(doc)
        doc.setdefault("id", new_id(coll[:2] + "_"))
        doc.setdefault("created", now())
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO docs (coll, id, data, created, updated) VALUES (?,?,?,?,?)",
                             (coll, doc["id"], json.dumps(doc, ensure_ascii=False, default=str), doc["created"], now()))
            self._db.commit()
        return doc

    def get(self, coll: str, doc_id: str) -> dict | None:
        with self._lock:
            r = self._db.execute("SELECT data FROM docs WHERE coll=? AND id=?", (coll, doc_id)).fetchone()
        return json.loads(r[0]) if r else None

    def patch(self, coll: str, doc_id: str, **fields) -> dict | None:
        with self._lock:
            d = self.get(coll, doc_id)
            if d is None:
                return None
            d.update(fields)
            return self.put(coll, d)

    def all(self, coll: str, limit: int = 200, newest_first: bool = True) -> list[dict]:
        order = "DESC" if newest_first else "ASC"
        with self._lock:
            rows = self._db.execute(f"SELECT data FROM docs WHERE coll=? ORDER BY created {order} LIMIT ?",
                                    (coll, limit)).fetchall()
        return [json.loads(r[0]) for r in rows]

    def replace(self, coll: str, docs: list[dict]) -> int:
        """Swap a whole collection for `docs` in one transaction (synced copies, e.g. a Shopify store)."""
        t = now()
        rows = []
        for d in docs:
            d = dict(d)
            d.setdefault("id", new_id(coll[:2] + "_"))
            d.setdefault("created", t)
            rows.append((coll, str(d["id"]), json.dumps(d, ensure_ascii=False, default=str), d["created"], t))
        with self._lock:
            self._db.execute("DELETE FROM docs WHERE coll=?", (coll,))
            self._db.executemany("INSERT OR REPLACE INTO docs (coll, id, data, created, updated) VALUES (?,?,?,?,?)", rows)
            self._db.commit()
        return len(rows)

    def drop(self, coll: str, doc_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM docs WHERE coll=? AND id=?", (coll, doc_id))
            self._db.commit()

    def file_path(self, rel: str) -> str | None:
        """Absolute path of a file inside this business's files folder (None if it escapes)."""
        p = os.path.normpath(os.path.join(self.files, rel))
        return p if p.startswith(os.path.normpath(self.files) + os.sep) else None

    # ── business record ─────────────────────────────────────────────────────
    def business(self) -> dict:
        return self.one("SELECT * FROM business WHERE id=?", (self.id,)) or {}

    def patch_business(self, **fields) -> dict:
        fields["updated"] = now()
        self.update("business", self.id, **fields)
        return self.business()

    # ── events ──────────────────────────────────────────────────────────────
    def add_event(self, ev: dict) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO events (ts, actor, app, action, phase, target, label, payload, task) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (ev.get("ts") or now(), ev.get("actor", "canto"), ev.get("app", ""), ev.get("action", ""),
                 ev.get("phase", "done"), ev.get("target", ""), ev.get("label", ""),
                 _enc(ev.get("payload") or {}), ev.get("task")))
            self._db.commit()
            return cur.lastrowid

    def events(self, after: int = 0, limit: int = 200) -> list[dict]:
        rows = self.q("SELECT * FROM events WHERE seq>? ORDER BY seq DESC LIMIT ?", (after, limit))
        return list(reversed(rows))


def list_ids() -> list[str]:
    r = root()
    return sorted(d for d in os.listdir(r)
                  if os.path.isfile(os.path.join(r, d, "biz.db")))


def remove(biz_id: str) -> None:
    """Move a business folder to the trash folder rather than deleting it."""
    src = os.path.join(root(), biz_id)
    if not os.path.isdir(src):
        return
    dst = os.path.join(root(), "_trash", f"{biz_id}-{int(now())}")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
