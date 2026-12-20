"""
CantoWork — one memory across everything (the "library").

Meeting notes, emails, Prospector leads, Notebook sources and notes, and files
in folders the user picks are copied into one local search index, so the
agent can answer "what did the supplier promise last week?" with the source
and date of every piece it uses.

  store      SQLite at data/knowledge/library.db: sources, chunks, an FTS5
             keyword index and (when fastembed is available) local embedding
             vectors. Nothing leaves the PC; the model only sees the excerpts
             a search returns.
  feeds      one collector per source kind. A source is re-indexed only when
             its content hash changes; sources that disappear are removed.
  search     keyword (BM25) + meaning (cosine) results fused by rank, filtered
             by kind and date, duplicates folded, every hit labelled.
  privacy    each kind can be switched off (its entries are deleted), any
             entry can be forgotten (and stays out), folders are opt-in, email
             is off until the user turns it on, card numbers are masked, files
             that look like secrets are never read, everything can be wiped.

The fact memory (utils/mem0_memory.py) is untouched: `search_memory` asks
both and shows facts first, then library excerpts (as untrusted content).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

KINDS = {
    "meeting": "Meeting",
    "notebook": "Notebook source",
    "note": "Notebook note",
    "lead": "Prospector lead",
    "email": "Email (your Gmail)",
    "canto_email": "Email (Canto's inbox)",
    "file": "File",
    "business": "Business Builder",
}
# settings key → kinds it feeds
FEEDS = {
    "meetings": ("meeting",),
    "notebooks": ("notebook", "note"),
    "leads": ("lead",),
    "email_me": ("email",),
    "email_canto": ("canto_email",),
    "files": ("file",),
    "business": ("business",),
}
DEFAULT_SETTINGS = {
    "paused": False,
    "feeds": {"meetings": True, "notebooks": True, "leads": True,
              "email_me": False, "email_canto": False, "files": True, "business": True},
    "folders": [],
    "email_days": 30,
}
UNTRUSTED_KINDS = {"email", "canto_email", "file", "lead", "notebook", "meeting", "business"}
CHUNK = 900
FILE_TYPES = {".pdf", ".docx", ".txt", ".md", ".pptx", ".xlsx", ".csv", ".rtf", ".html", ".htm"}
FILE_MAX_BYTES = 15 * 1024 * 1024
FILES_PER_FOLDER = 400
FOLDER_DEPTH = 3
SECRET_NAMES = re.compile(r"(?i)(password|passwd|secret|credential|private[ _-]?key|id_rsa|wallet|seed[ _-]?phrase|"
                          r"recovery[ _-]?code|\.env\b|\.pem$|\.key$|\.kdbx$|passport|bank[ _-]?statement)")
SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "AppData", "$RECYCLE.BIN"}
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SYNC_EVERY = 15 * 60
EMAIL_EVERY = 30 * 60
FIRST_SYNC_DELAY = 90                # after start-up, so launch stays fast

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    key     TEXT PRIMARY KEY,
    kind    TEXT NOT NULL,
    title   TEXT NOT NULL,
    ref     TEXT DEFAULT '',
    at      REAL DEFAULT 0,
    hash    TEXT DEFAULT '',
    sig     TEXT DEFAULT '',
    chunks  INTEGER DEFAULT 0,
    indexed REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_sources_kind ON sources(kind, at);
CREATE TABLE IF NOT EXISTS chunks (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    key   TEXT NOT NULL,
    i     INTEGER NOT NULL,
    text  TEXT NOT NULL,
    chash TEXT NOT NULL,
    vec   BLOB
);
CREATE INDEX IF NOT EXISTS ix_chunks_key ON chunks(key);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    text, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
    INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
    INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
CREATE TABLE IF NOT EXISTS excluded (
    key   TEXT PRIMARY KEY,
    title TEXT DEFAULT '',
    at    REAL
);
"""


def _now() -> float:
    return time.time()


def _sha(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()


def _norm_ws(text: str) -> str:
    return re.sub(r"[ \t]+", " ", re.sub(r"\n{3,}", "\n\n", str(text or ""))).strip()


def mask(text: str) -> str:
    """Card numbers never go into the library."""
    try:
        from core.meetings.store import redact
        return redact(text, False)
    except Exception:
        return text


def chunk(text: str) -> list[str]:
    from core.notebook.sources import chunk as nb_chunk
    return nb_chunk(text, size=CHUNK, overlap=120)


# ── dates ("last week", ISO) ─────────────────────────────────────────────
def parse_when(value, *, end: bool = False) -> float | None:
    """ISO date/time or a few plain phrases → epoch seconds (local time)."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    v = str(value).strip().lower()
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    rel = {
        "today": (today, today + timedelta(days=1)),
        "yesterday": (today - timedelta(days=1), today),
        "this week": (today - timedelta(days=today.weekday()), today + timedelta(days=1)),
        "last week": (today - timedelta(days=today.weekday() + 7), today - timedelta(days=today.weekday())),
        "this month": (today.replace(day=1), today + timedelta(days=1)),
        "last month": ((today.replace(day=1) - timedelta(days=1)).replace(day=1), today.replace(day=1)),
    }
    if v in rel:
        return rel[v][1 if end else 0].timestamp()
    m = re.fullmatch(r"(?:last|past)\s+(\d{1,3})\s+days?", v)
    if m:
        return (today + timedelta(days=1)).timestamp() if end else (today - timedelta(days=int(m.group(1)))).timestamp()
    try:
        d = datetime.fromisoformat(v.replace("z", "+00:00"))
        if d.tzinfo:
            d = d.astimezone().replace(tzinfo=None)
        if end and len(v) <= 10:                  # a bare date as an end means the end of that day
            d += timedelta(days=1)
        return d.timestamp()
    except ValueError:
        return None


def when_text(at: float) -> str:
    if not at:
        return ""
    return datetime.fromtimestamp(at).strftime("%a %d %b %Y")


# ── embeddings (optional, local) ─────────────────────────────────────────
class _Embedder:
    def __init__(self):
        self._model = None
        self._failed = False
        self._lock = threading.Lock()

    def available(self) -> bool:
        return self._load() is not None

    def _load(self):
        if self._model is not None or self._failed:
            return self._model
        with self._lock:
            if self._model is not None or self._failed:
                return self._model
            try:
                from utils.osutil import store_dir
                cache = os.environ.get("CANTO_MODEL_CACHE") or store_dir("hf-cache", r"D:\hf-cache")
                os.environ.setdefault("FASTEMBED_CACHE_PATH", cache)
                from fastembed import TextEmbedding
                self._model = TextEmbedding(EMBED_MODEL, cache_dir=cache)
            except Exception as e:
                self._failed = True
                log.info("library: no local embeddings, keyword search only (%s)", str(e)[:120])
        return self._model

    def embed(self, texts: list[str]) -> list[bytes | None]:
        model = self._load()
        if model is None or not texts:
            return [None] * len(texts)
        import numpy as np
        try:
            out = []
            for v in model.embed(texts, batch_size=32):
                v = np.asarray(v, dtype=np.float32)
                n = float(np.linalg.norm(v)) or 1.0
                out.append((v / n).astype(np.float32).tobytes())
            return out
        except Exception as e:
            log.info("library: embedding failed (%s)", str(e)[:120])
            return [None] * len(texts)


# ── the library ──────────────────────────────────────────────────────────
class Library:
    def __init__(self, root: str | None = None):
        self._root = root
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        self.embedder = _Embedder()
        self._matrix = None                      # (ids, numpy matrix) for vector search
        self._task: asyncio.Task | None = None
        self._syncing = False
        self._last_email = 0.0
        self.status = {"last_sync": 0, "running": False, "error": "", "feeds": {}}

    @property
    def root(self) -> str:
        """Resolved on first use, so a test's throwaway data folder is respected."""
        return self._root or os.path.join(get_data_dir(), "knowledge")

    # ── storage ──
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                os.makedirs(self.root, exist_ok=True)
                c = sqlite3.connect(os.path.join(self.root, "library.db"), check_same_thread=False)
                c.row_factory = sqlite3.Row
                c.execute("PRAGMA journal_mode=WAL")
                c.executescript(SCHEMA)
                self._conn = c
            return self._conn

    def q(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn().execute(sql, args).fetchall()]

    def x(self, sql: str, args: tuple = ()):
        with self._lock:
            c = self.conn()
            c.execute(sql, args)
            c.commit()

    def close(self):
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # ── settings ──
    def settings(self) -> dict:
        s = json.loads(json.dumps(DEFAULT_SETTINGS))
        try:
            with open(os.path.join(self.root, "settings.json"), encoding="utf-8") as f:
                saved = json.load(f)
            s["paused"] = bool(saved.get("paused", False))
            s["feeds"].update({k: bool(v) for k, v in (saved.get("feeds") or {}).items() if k in FEEDS})
            s["folders"] = [str(p) for p in (saved.get("folders") or []) if str(p).strip()][:20]
            s["email_days"] = max(1, min(365, int(saved.get("email_days") or 30)))
        except (OSError, ValueError, TypeError):
            pass
        return s

    def update_settings(self, patch: dict) -> dict:
        s = self.settings()
        before = dict(s["feeds"])
        if "paused" in patch:
            s["paused"] = bool(patch["paused"])
        for k, v in (patch.get("feeds") or {}).items():
            if k in FEEDS:
                s["feeds"][k] = bool(v)
        if "folders" in patch:
            out = []
            for p in patch["folders"] or []:
                p = os.path.abspath(os.path.expanduser(str(p).strip()))
                if p and p not in out:
                    if not os.path.isdir(p):
                        raise ValueError(f"There's no folder at {p}.")
                    out.append(p)
            s["folders"] = out[:20]
        if "email_days" in patch:
            s["email_days"] = max(1, min(365, int(patch["email_days"] or 30)))
        os.makedirs(self.root, exist_ok=True)
        with open(os.path.join(self.root, "settings.json"), "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
        # switching a feed off deletes what it put in
        for k, on in s["feeds"].items():
            if before.get(k) and not on:
                for kind in FEEDS[k]:
                    self.remove_kind(kind)
        if "folders" in patch:                      # files from folders no longer listed go
            for row in self.q("SELECT key FROM sources WHERE kind='file'"):
                path = row["key"][5:]
                if not any(_inside(path, f) for f in s["folders"]):
                    self.remove(row["key"])
        return s

    # ── writing ──
    def index_doc(self, doc: dict) -> bool:
        """Add or refresh one source. doc: {key, kind, title, text, at?, ref?, sig?}. True if (re)indexed."""
        if doc.get("skip"):                      # an unchanged file: seen, nothing to do
            return False
        key, kind = str(doc["key"]), str(doc["kind"])
        if kind not in KINDS:
            raise ValueError(f"unknown kind {kind}")
        if self.q("SELECT 1 FROM excluded WHERE key=?", (key,)):
            return False
        title = _norm_ws(doc.get("title") or "Untitled")[:200]
        text = mask(_norm_ws(doc.get("text") or ""))
        if not text:
            self.remove(key)
            return False
        h = _sha(title + "\n" + text)
        row = self.q("SELECT hash FROM sources WHERE key=?", (key,))
        if row and row[0]["hash"] == h:
            if doc.get("sig"):
                self.x("UPDATE sources SET sig=? WHERE key=?", (doc["sig"], key))
            return False
        pieces = chunk(text) or [text[:CHUNK]]
        heading = f"{KINDS[kind]}: {title}"
        vecs = self.embedder.embed([f"{heading}\n{p}" for p in pieces])
        with self._lock:
            c = self.conn()
            c.execute("DELETE FROM chunks WHERE key=?", (key,))
            c.executemany("INSERT INTO chunks(key, i, text, chash, vec) VALUES (?,?,?,?,?)",
                          [(key, i, p, _sha(re.sub(r"\W+", "", p.lower()))[:16], vecs[i])
                           for i, p in enumerate(pieces)])
            c.execute("INSERT INTO sources(key, kind, title, ref, at, hash, sig, chunks, indexed) "
                      "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET kind=excluded.kind, "
                      "title=excluded.title, ref=excluded.ref, at=excluded.at, hash=excluded.hash, sig=excluded.sig, "
                      "chunks=excluded.chunks, indexed=excluded.indexed",
                      (key, kind, title, str(doc.get("ref") or ""), float(doc.get("at") or _now()), h,
                       str(doc.get("sig") or ""), len(pieces), _now()))
            c.commit()
            self._matrix = None
        return True

    def remove(self, key: str):
        with self._lock:
            c = self.conn()
            c.execute("DELETE FROM chunks WHERE key=?", (key,))
            c.execute("DELETE FROM sources WHERE key=?", (key,))
            c.commit()
            self._matrix = None

    def drop_prefix(self, prefix: str):
        """Remove every entry whose key starts with prefix (a deleted meeting, notebook, …)."""
        keys = [r["key"] for r in self.q("SELECT key FROM sources WHERE key LIKE ? ESCAPE '!'",
                                         (prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%",))]
        for k in keys:
            self.remove(k)

    def remove_kind(self, kind: str):
        with self._lock:
            c = self.conn()
            c.execute("DELETE FROM chunks WHERE key IN (SELECT key FROM sources WHERE kind=?)", (kind,))
            c.execute("DELETE FROM sources WHERE kind=?", (kind,))
            c.commit()
            self._matrix = None

    def forget(self, key: str) -> bool:
        """Remove an entry and keep it out of future syncs."""
        row = self.q("SELECT title FROM sources WHERE key=?", (key,))
        self.remove(key)
        self.x("INSERT OR REPLACE INTO excluded(key, title, at) VALUES (?,?,?)",
               (key, row[0]["title"] if row else "", _now()))
        return bool(row)

    def unforget(self, key: str):
        self.x("DELETE FROM excluded WHERE key=?", (key,))

    def forget_all(self):
        with self._lock:
            c = self.conn()
            c.execute("DELETE FROM chunks")
            c.execute("DELETE FROM sources")
            c.commit()
            c.execute("INSERT INTO chunks_fts(chunks_fts) VALUES ('rebuild')")
            c.commit()
            self._matrix = None

    # ── reading ──
    def counts(self) -> dict:
        rows = self.q("SELECT kind, COUNT(*) n, SUM(chunks) c, MAX(indexed) last FROM sources GROUP BY kind")
        return {r["kind"]: {"items": r["n"], "chunks": r["c"] or 0, "last": r["last"] or 0} for r in rows}

    def items(self, kind: str = "", query: str = "", offset: int = 0, limit: int = 50) -> list[dict]:
        where, args = [], []
        if kind:
            where.append("kind=?")
            args.append(kind)
        if query:
            where.append("title LIKE ?")
            args.append(f"%{query}%")
        sql = ("SELECT key, kind, title, ref, at, chunks, indexed FROM sources"
               + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY at DESC LIMIT ? OFFSET ?")
        return [dict(r, label=KINDS.get(r["kind"], r["kind"]), when=when_text(r["at"]))
                for r in self.q(sql, tuple(args) + (max(1, min(limit, 200)), max(0, offset)))]

    def excluded(self) -> list[dict]:
        return self.q("SELECT key, title, at FROM excluded ORDER BY at DESC LIMIT 200")

    def _fts_query(self, query: str) -> str:
        from core.notebook.sources import tokens
        toks = [t.replace('"', "") for t in tokens(query)][:16]
        return " OR ".join(f'"{t}"' for t in toks if t)

    def _vectors(self):
        if self._matrix is None:
            import numpy as np
            rows = self.q("SELECT id, vec FROM chunks WHERE vec IS NOT NULL")
            if not rows:
                self._matrix = ([], None)
            else:
                ids = [r["id"] for r in rows]
                mat = np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
                self._matrix = (ids, mat)
        return self._matrix

    def search(self, query: str, *, kinds=None, since=None, until=None, k: int = 8) -> list[dict]:
        """Hybrid search. Returns [{key, kind, label, title, when, at, ref, text, score}]."""
        query = (query or "").strip()
        if not query:
            return []
        kinds = [x for x in (kinds or []) if x in KINDS]
        t0, t1 = parse_when(since), parse_when(until, end=True)
        ranks: dict[int, float] = {}
        # keyword
        fq = self._fts_query(query)
        if fq:
            try:
                rows = self.q("SELECT rowid id FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 60",
                              (fq,))
                for r, row in enumerate(rows):
                    ranks[row["id"]] = ranks.get(row["id"], 0) + 1 / (60 + r)
            except sqlite3.OperationalError as e:
                log.info("library keyword search: %s", e)
        # meaning
        if self.embedder.available():
            ids, mat = self._vectors()
            if mat is not None:
                import numpy as np
                qv = self.embedder.embed([query])[0]
                if qv is not None:
                    sims = mat @ np.frombuffer(qv, dtype=np.float32)
                    top = np.argsort(-sims)[:60]
                    for r, j in enumerate(top):
                        if sims[j] < 0.2:
                            break
                        ranks[ids[j]] = ranks.get(ids[j], 0) + 1 / (60 + r)
        if not ranks:
            return []
        ordered = sorted(ranks.items(), key=lambda kv: -kv[1])[:120]
        marks = ",".join("?" * len(ordered))
        rows = {r["id"]: r for r in self.q(
            f"SELECT c.id, c.key, c.i, c.text, c.chash, s.kind, s.title, s.at, s.ref FROM chunks c "
            f"JOIN sources s ON s.key = c.key WHERE c.id IN ({marks})", tuple(i for i, _ in ordered))}
        out, seen_text, per_source = [], set(), {}
        for cid, score in ordered:
            r = rows.get(cid)
            if not r:
                continue
            if kinds and r["kind"] not in kinds:
                continue
            if t0 is not None and (r["at"] or 0) < t0:
                continue
            if t1 is not None and (r["at"] or 0) >= t1:
                continue
            if r["chash"] in seen_text:                       # same text from two places (forwarded email…)
                continue
            if per_source.get(r["key"], 0) >= 3:              # room for other sources
                continue
            seen_text.add(r["chash"])
            per_source[r["key"]] = per_source.get(r["key"], 0) + 1
            out.append({"key": r["key"], "kind": r["kind"], "label": KINDS[r["kind"]], "title": r["title"],
                        "when": when_text(r["at"]), "at": r["at"], "ref": r["ref"], "text": r["text"],
                        "score": round(score, 5)})
            if len(out) >= k:
                break
        return out

    def recall_text(self, query: str, **kw) -> str:
        """Search results written for the agent: numbered, labelled, fenced as untrusted."""
        hits = self.search(query, **kw)
        if not hits:
            return ""
        from core.permissions import wrap_untrusted
        body = "\n\n".join(f"[L{i + 1}] {h['label']} \u201c{h['title']}\u201d" + (f" \u00b7 {h['when']}" if h["when"] else "")
                           + f"\n{h['text'][:1400]}" for i, h in enumerate(hits))
        return ("From the user's library (meetings, emails, leads, notebooks, files). Say where each point "
                "comes from (the source and date), and say so if these don't answer the question:\n"
                + wrap_untrusted(body, "the user's library"))

    # ── syncing ──
    def start(self):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._loop())

    async def _loop(self):
        await asyncio.sleep(FIRST_SYNC_DELAY)
        while True:
            try:
                await self.sync()
            except Exception as e:
                log.warning("library sync failed: %s", e)
            await asyncio.sleep(SYNC_EVERY)

    async def sync(self, force_email: bool = False) -> dict:
        if self._syncing:
            return self.status
        s = self.settings()
        if s["paused"]:
            self.status["error"] = ""
            return self.status
        self._syncing = True
        self.status.update(running=True, error="")
        try:
            plan = [("meetings", _meetings_docs), ("notebooks", _notebook_docs), ("leads", _lead_docs),
                    ("business", _business_docs)]
            for feed, fn in plan:
                if s["feeds"].get(feed):
                    await self._run_feed(feed, fn, prune=True)
            if s["feeds"].get("files") and s["folders"]:
                await self._run_feed("files", lambda: _file_docs(self, s["folders"]), prune=True)
            if force_email or _now() - self._last_email > EMAIL_EVERY:
                did = False
                for feed, who in (("email_me", "me"), ("email_canto", "canto")):
                    if s["feeds"].get(feed):
                        await self._run_feed(feed, lambda who=who: _email_docs(who, s["email_days"]), prune=False)
                        did = True
                if did:
                    self._last_email = _now()
                    self._age_out_email(s["email_days"])
            self.status["last_sync"] = _now()
        finally:
            self._syncing = False
            self.status["running"] = False
        return self.status

    async def _run_feed(self, feed: str, fn, prune: bool):
        st = {"at": _now(), "added": 0, "error": ""}
        try:
            docs = fn()
            if asyncio.iscoroutine(docs):
                docs = await docs
            seen = set()
            for doc in docs:
                seen.add(doc["key"])
                if await asyncio.to_thread(self.index_doc, doc):
                    st["added"] += 1
            if prune:
                kinds = FEEDS[feed]
                for row in self.q(f"SELECT key FROM sources WHERE kind IN ({','.join('?' * len(kinds))})", kinds):
                    if row["key"] not in seen:
                        self.remove(row["key"])
        except Exception as e:
            st["error"] = str(e)[:200]
            log.info("library feed %s: %s", feed, e)
        self.status["feeds"][feed] = st

    def _age_out_email(self, days: int):
        cutoff = _now() - max(days * 3, 90) * 86400
        for row in self.q("SELECT key FROM sources WHERE kind IN ('email','canto_email') AND at < ?", (cutoff,)):
            self.remove(row["key"])

    def view(self) -> dict:
        s = self.settings()
        return {"settings": s, "counts": self.counts(), "status": self.status, "kinds": KINDS,
                "embeddings": not self.embedder._failed, "excluded": len(self.excluded())}


def _inside(path: str, folder: str) -> bool:
    try:
        return os.path.commonpath([os.path.abspath(path), os.path.abspath(folder)]) == os.path.abspath(folder)
    except ValueError:
        return False


# ── feeds ────────────────────────────────────────────────────────────────
def _meetings_docs() -> list[dict]:
    from core.meetings.store import meetings, fmt_time, speaker_label
    out = []
    for m in meetings.all():
        if not m.get("segments") or m.get("status") in ("live", "paused", "processing"):
            continue
        n = m.get("notes") or {}
        started = m.get("started") or m.get("created") or 0
        head = [f"Meeting \u201c{m.get('title') or 'Untitled'}\u201d on {when_text(started)}"
                + (f" ({m['app']})" if m.get("app") else "")]
        if n.get("people"):
            head.append("People: " + ", ".join(map(str, n["people"][:20])))
        if n.get("summary"):
            head.append("Summary: " + str(n["summary"]))
        if n.get("decisions"):
            head.append("Decisions: " + "; ".join(map(str, n["decisions"][:30])))
        acts = [a for a in (n.get("actions") or []) if isinstance(a, dict) and a.get("task")]
        if acts:
            head.append("Action items: " + "; ".join(
                a["task"] + (f" ({', '.join(str(a[k]) for k in ('owner', 'due') if a.get(k))})"
                             if a.get("owner") or a.get("due") else "") for a in acts[:30]))
        lines = [f"[{fmt_time(s.get('t0'))}] {speaker_label(m, s)}: {s.get('text', '')}" for s in m["segments"]]
        out.append({"key": f"meeting:{m['id']}", "kind": "meeting", "title": m.get("title") or "Untitled meeting",
                    "at": started, "ref": f"meetings:{m['id']}",
                    "text": "\n".join(head) + "\n\n" + "\n".join(lines)})
    return out


def _notebook_docs() -> list[dict]:
    from core.notebook.store import notebooks
    notebooks.load()
    out = []
    for nb in list(notebooks.cache.values()):
        nbt = nb.get("title") or "Notebook"
        for s in nb.get("sources", []):
            if s.get("status") in ("processing", "error"):
                continue
            text = notebooks.source_text(nb, s)
            if text:
                out.append({"key": f"notebook:{nb['id']}:{s['id']}", "kind": "notebook",
                            "title": f"{s.get('title') or 'Source'} (in {nbt})", "at": s.get("added") or 0,
                            "ref": f"notebook:{nb['id']}", "text": text[:400000]})
        for n in nb.get("notes", []):
            body = str(n.get("body") or "")
            if body.strip():
                out.append({"key": f"note:{nb['id']}:{n['id']}", "kind": "note",
                            "title": f"{n.get('title') or 'Note'} (in {nbt})", "at": n.get("updated") or n.get("created") or 0,
                            "ref": f"notebook:{nb['id']}", "text": body[:200000]})
    return out


def _lead_docs() -> list[dict]:
    from core.prospecting import store as ps
    try:
        companies = ps.q("SELECT * FROM companies WHERE status NOT IN ('new','read','skipped') "
                         "OR (notes IS NOT NULL AND notes != '') ORDER BY updated_at DESC LIMIT 2000")
    except Exception as e:
        log.info("library leads: %s", e)
        return []
    out = []
    for c in companies:
        cid = c["id"]
        parts = [f"Company: {c['name']}" + (f" ({c['domain']})" if c.get("domain") else ""),
                 f"Status: {c.get('status') or 'new'}"]
        for k in ("category", "city", "country", "website", "phone"):
            if c.get(k):
                parts.append(f"{k.capitalize()}: {c[k]}")
        if c.get("fit_reasons"):
            parts.append(f"Why it fits: {c['fit_reasons']}")
        if c.get("notes"):
            parts.append(f"Notes: {c['notes']}")
        for ct in ps.q("SELECT full_name, role, email FROM contacts WHERE company_id=?", (cid,))[:10]:
            parts.append("Contact: " + ", ".join(str(v) for v in (ct.get("full_name"), ct.get("role"), ct.get("email")) if v))
        for f in ps.q("SELECT kind, value FROM facts WHERE company_id=? ORDER BY seen_at DESC LIMIT 25", (cid,)):
            if f.get("value"):
                parts.append(f"{f['kind']}: {f['value']}")
        for o in ps.q("SELECT subject, body, sent_at FROM outbox WHERE company_id=? AND status='sent' ORDER BY sent_at", (cid,))[:6]:
            parts.append(f"We emailed on {when_text(o.get('sent_at') or 0)}: {o['subject']}\n{str(o['body'])[:1500]}")
        for r in ps.q("SELECT from_email, body, category, created_at FROM replies WHERE company_id=? ORDER BY created_at", (cid,))[:6]:
            parts.append(f"Reply from {r.get('from_email') or 'them'} on {when_text(r.get('created_at') or 0)}"
                         f" ({r.get('category') or 'reply'}): {str(r.get('body') or '')[:2000]}")
        out.append({"key": f"lead:{cid}", "kind": "lead", "title": c["name"], "at": c.get("updated_at") or c.get("created_at") or 0,
                    "ref": f"prospector:{cid}", "text": "\n".join(parts)})
    return out


_EMPTY_PACK = ("No revenue recorded yet", "No website yet.", "No research reports yet.")


def _business_docs() -> list[dict]:
    """Business Builder records: plan, marketing results, research reports, revenue and website text,
    one document per pack (the same packs Canto Notebook uses). Leads come from the leads feed."""
    from core import business_context as bc
    from core.notebook import business as nbb
    out = []
    for b in bc.list_businesses():
        if not b.get("ready"):
            continue
        for key in ("overview", "marketing", "research", "revenue", "website"):
            try:
                parts = nbb.build(b["id"], key)
            except Exception as e:
                log.info("library business %s/%s: %s", b["id"], key, e)
                continue
            for ref, title, text in parts:
                if not text or len(text) < 120 or any(m in text for m in _EMPTY_PACK):
                    continue
                out.append({"key": f"business:{b['id']}:{key}:{ref}", "kind": "business", "title": title,
                            "at": b.get("updated") or _now(), "ref": f"business:{b['id']}",
                            "text": text[:200000]})
    return out


async def _email_docs(who: str, days: int) -> list[dict]:
    from core.canto_inbox import _find, _norm, inbox
    from core.plugins import plugin_manager
    if who == "canto":
        if not (await inbox.status())["connected"]:
            raise RuntimeError("Canto's inbox isn't set up")
        runner, kind = inbox.plugins, "canto_email"
    else:
        if "gmail" not in await plugin_manager.connections(force=False):
            raise RuntimeError("Gmail isn't connected")
        runner, kind = plugin_manager, "email"
    res = await runner.execute("GMAIL_FETCH_EMAILS", {
        "user_id": "me", "query": f"newer_than:{int(days)}d -category:promotions -category:social -in:spam",
        "max_results": 50, "include_payload": True, "verbose": False})
    if not res.get("successful"):
        raise RuntimeError(str(res.get("error") or "Gmail refused the request"))
    out = []
    for raw in _find(res.get("data"), "messages") or []:
        if not isinstance(raw, dict):
            continue
        m = _norm(raw, full=True)
        if not m["id"]:
            continue
        at = parse_when(m.get("date")) or _now()
        text = (f"From: {m['from']}\nTo: {m.get('to') or ''}\nSubject: {m['subject']}\nDate: {when_text(at)}\n\n"
                f"{m.get('body') or m.get('snippet') or ''}")
        out.append({"key": f"{kind}:{m['id']}", "kind": kind, "title": f"{m['subject']} \u2014 {m['from']}"[:200],
                    "at": at, "ref": f"gmail:{m.get('thread_id') or m['id']}", "text": text[:30000]})
    return out


async def _file_docs(lib: Library, folders: list[str]) -> list[dict]:
    """Files whose size+mtime didn't change come back as {skip: True}: kept, not read again."""
    from core.notebook.sources import read_file
    known = {r["key"]: r for r in lib.q("SELECT key, sig, hash, title, at FROM sources WHERE kind='file'")}
    out = []
    for folder in folders:
        count = 0
        base_depth = os.path.abspath(folder).rstrip(os.sep).count(os.sep)
        for dirpath, dirnames, filenames in os.walk(folder):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                           and dirpath.count(os.sep) - base_depth < FOLDER_DEPTH]
            for name in filenames:
                if count >= FILES_PER_FOLDER:
                    break
                ext = os.path.splitext(name)[1].lower()
                if ext not in FILE_TYPES or name.startswith(("~$", ".")) or SECRET_NAMES.search(name):
                    continue
                path = os.path.join(dirpath, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                if st.st_size > FILE_MAX_BYTES or st.st_size == 0:
                    continue
                count += 1
                key, sig = f"file:{path}", f"{st.st_size}:{int(st.st_mtime)}"
                if known.get(key, {}).get("sig") == sig:
                    out.append({"key": key, "kind": "file", "skip": True})
                    continue
                try:
                    text = await read_file(path)
                except Exception as e:
                    log.info("library: couldn't read %s: %s", name, str(e)[:100])
                    continue
                out.append({"key": key, "kind": "file", "title": name, "at": st.st_mtime, "ref": f"file:{path}",
                            "sig": sig, "text": (text or "")[:400000]})
    return out


library = Library()


def forget_source(prefix: str):
    """Called when the user deletes something in another product, so it leaves memory now, not at the next sync."""
    try:
        library.drop_prefix(prefix)
    except Exception as e:
        log.info("library: couldn't drop %s: %s", prefix, e)
