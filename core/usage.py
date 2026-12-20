"""
CantoWork — token and cost ledger

Every model call made by the main agent, CantoCode and the helpers records
what it used here: prompt / completion / cached tokens and, when it can be
known, the cost in US dollars. Run history shows a cost line per run and
Settings can show totals per day.

Where the cost comes from, best first:
  1. the provider says so (OpenRouter returns `usage.cost` for the call);
  2. the model's price from OpenRouter's public model list (cached for a day
     in data/model_prices.json) times the tokens used;
  3. the model is a free one (":free", "openrouter/free", Cloudflare, Z.ai
     flash, Groq free tier) → 0;
  4. otherwise unknown (cost NULL) — shown as "cost unknown", never guessed.

Recording never raises: a broken ledger must not break a reply.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

from utils.logger import get_logger

log = get_logger(__name__)

_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_DB_PATH = os.path.join(_DIR, "usage.db")
_PRICES_PATH = os.path.join(_DIR, "model_prices.json")
_PRICES_URL = "https://openrouter.ai/api/v1/models"
_PRICES_MAX_AGE = 24 * 3600

_lock = threading.Lock()
_conn: sqlite3.Connection | None = None
_prices: dict | None = None
_prices_loading = False

FREE_HINTS = (":free", "openrouter/free", "@cf/", "glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash")


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        os.makedirs(_DIR, exist_ok=True)
        _conn = sqlite3.connect(_DB_PATH, check_same_thread=False, timeout=10)
        _conn.execute("""
            CREATE TABLE IF NOT EXISTS usage (
              ts REAL NOT NULL, run_id TEXT, chat_id TEXT, source TEXT, model TEXT,
              prompt INTEGER, completion INTEGER, cached INTEGER, cost REAL, purpose TEXT)""")
        _conn.execute("CREATE INDEX IF NOT EXISTS ix_usage_run ON usage(run_id)")
        _conn.execute("CREATE INDEX IF NOT EXISTS ix_usage_ts ON usage(ts)")
        _conn.commit()
    return _conn


# ── prices ────────────────────────────────────────────────────────────────
def _load_prices() -> dict:
    """{model_id: {"prompt": $/token, "completion": $/token, "cache_read": $/token}}"""
    global _prices
    if _prices is not None:
        return _prices
    _prices = {}
    try:
        with open(_PRICES_PATH, encoding="utf-8") as f:
            data = json.load(f)
        _prices = data.get("models") or {}
        if time.time() - float(data.get("fetched", 0)) > _PRICES_MAX_AGE:
            _refresh_prices_later()
    except Exception:
        _refresh_prices_later()
    return _prices


def _refresh_prices_later():
    """Fetch OpenRouter's public price list in a background thread."""
    global _prices_loading
    if _prices_loading:
        return
    _prices_loading = True

    def work():
        global _prices, _prices_loading
        try:
            import httpx
            r = httpx.get(_PRICES_URL, timeout=20)
            r.raise_for_status()
            models = {}
            for m in r.json().get("data") or []:
                p = m.get("pricing") or {}
                try:
                    models[m["id"]] = {"prompt": float(p.get("prompt") or 0),
                                       "completion": float(p.get("completion") or 0),
                                       "cache_read": float(p.get("input_cache_read") or 0)}
                except (TypeError, ValueError, KeyError):
                    continue
            if models:
                os.makedirs(_DIR, exist_ok=True)
                tmp = _PRICES_PATH + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"fetched": time.time(), "models": models}, f)
                os.replace(tmp, _PRICES_PATH)
                _prices = models
        except Exception as e:
            log.debug("model price list not refreshed: %s", e)
        finally:
            _prices_loading = False

    threading.Thread(target=work, name="price-refresh", daemon=True).start()


def is_free(model: str) -> bool:
    m = (model or "").lower()
    if any(h in m for h in FREE_HINTS):
        return True
    if m.startswith("groq:"):
        return True
    return False


def price_of(model: str) -> dict | None:
    """Per-token prices for `model`, matched against OpenRouter ids
    (exact, then by the part after the provider prefix)."""
    prices = _load_prices()
    if not prices or not model:
        return None
    if model in prices:
        return prices[model]
    tail = model.split("/", 1)[-1].lower()
    for mid, p in prices.items():
        if mid.split("/", 1)[-1].lower() == tail:
            return p
    return None


def estimate_cost(model: str, prompt: int, completion: int, cached: int = 0) -> float | None:
    if is_free(model):
        return 0.0
    p = price_of(model)
    if not p:
        return None
    fresh = max(0, prompt - cached)
    read = p.get("cache_read") or p.get("prompt") or 0
    return fresh * p.get("prompt", 0) + cached * read + completion * p.get("completion", 0)


# ── recording ─────────────────────────────────────────────────────────────
def _field(obj, name, default=None):
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    v = getattr(obj, name, None)
    if v is None:
        extra = getattr(obj, "model_extra", None) or {}
        v = extra.get(name, default)
    return default if v is None else v


def parse_usage(usage) -> dict | None:
    """Normalise an OpenAI-style `usage` object (or dict) into
    {"prompt", "completion", "cached", "cost"}; None when it holds nothing."""
    if usage is None:
        return None
    prompt = int(_field(usage, "prompt_tokens", 0) or 0)
    completion = int(_field(usage, "completion_tokens", 0) or 0)
    if not prompt and not completion:
        total = int(_field(usage, "total_tokens", 0) or 0)
        if not total:
            return None
        prompt = total
    details = _field(usage, "prompt_tokens_details")
    cached = int(_field(details, "cached_tokens", 0) or 0)
    if not cached:   # Anthropic-style fields, passed through by some gateways
        cached = int(_field(usage, "cache_read_input_tokens", 0) or 0)
    cost = _field(usage, "cost")
    try:
        cost = float(cost) if cost is not None else None
    except (TypeError, ValueError):
        cost = None
    return {"prompt": prompt, "completion": completion, "cached": cached, "cost": cost}


def _run_context() -> tuple[str, str, str]:
    try:
        from core import activity
        t = activity.current()
        if t is not None:
            return t.id, t.chat_id or "", "chat"
    except Exception:
        pass
    return "", "", "background"


def record(model: str, usage, purpose: str = "chat", run_id: str | None = None,
           chat_id: str | None = None, source: str | None = None) -> dict | None:
    """Store one model call's usage. `usage` is the provider's usage object
    (or a dict from parse_usage). Returns the stored row, or None."""
    try:
        u = usage if (isinstance(usage, dict) and "completion" in usage) else parse_usage(usage)
        if not u:
            return None
        cost = u.get("cost")
        if cost is None:
            cost = estimate_cost(model, u["prompt"], u["completion"], u.get("cached", 0))
        r_id, c_id, src = _run_context()
        row = (time.time(), run_id if run_id is not None else r_id, chat_id if chat_id is not None else c_id,
               source or src, model or "", u["prompt"], u["completion"], u.get("cached", 0), cost, purpose)
        with _lock:
            db = _db()
            db.execute("INSERT INTO usage (ts, run_id, chat_id, source, model, prompt, completion, cached, cost, purpose)"
                       " VALUES (?,?,?,?,?,?,?,?,?,?)", row)
            db.commit()
        return {"model": model, **u, "cost": cost}
    except Exception as e:
        log.debug("usage not recorded: %s", e)
        return None


# ── reading ───────────────────────────────────────────────────────────────
def _summarise(rows) -> dict:
    out = {"calls": 0, "prompt": 0, "completion": 0, "cached": 0, "cost": 0.0, "cost_known": True,
           "free": True, "models": []}
    models = []
    for model, prompt, completion, cached, cost in rows:
        out["calls"] += 1
        out["prompt"] += prompt or 0
        out["completion"] += completion or 0
        out["cached"] += cached or 0
        if cost is None:
            out["cost_known"] = False
        else:
            out["cost"] += cost
            if cost > 0:
                out["free"] = False
        if model and model not in models:
            models.append(model)
    if not out["cost_known"]:
        out["free"] = False
    out["models"] = models
    out["cost"] = round(out["cost"], 6)
    return out


def run_summary(run_id: str) -> dict | None:
    """Totals for one run (an app turn id). None when nothing was recorded."""
    if not run_id:
        return None
    try:
        with _lock:
            rows = _db().execute("SELECT model, prompt, completion, cached, cost FROM usage WHERE run_id = ?",
                                 (run_id,)).fetchall()
        return _summarise(rows) if rows else None
    except Exception:
        return None


def totals(days: int = 30) -> list[dict]:
    """Per-day totals for the last `days` days, newest first."""
    since = time.time() - days * 86400
    try:
        with _lock:
            rows = _db().execute(
                "SELECT date(ts, 'unixepoch', 'localtime') AS d, model, prompt, completion, cached, cost "
                "FROM usage WHERE ts >= ? ORDER BY ts DESC", (since,)).fetchall()
    except Exception:
        return []
    by_day: dict[str, list] = {}
    for d, *rest in rows:
        by_day.setdefault(d, []).append(rest)
    return [{"day": d, **_summarise(r)} for d, r in by_day.items()]


def format_cost(summary: dict | None) -> str:
    """A short line for the UI: "12.4k tokens · $0.0213" / "· free" / "· cost unknown"."""
    if not summary:
        return ""
    tokens = summary["prompt"] + summary["completion"]
    tk = f"{tokens / 1000:.1f}k tokens" if tokens >= 1000 else f"{tokens} tokens"
    if summary.get("cached"):
        tk += f" ({summary['cached'] * 100 // max(1, summary['prompt'])}% cached)"
    if summary.get("free") and summary.get("cost_known"):
        return f"{tk} · free"
    if not summary.get("cost_known"):
        return f"{tk} · cost unknown" if not summary.get("cost") else f"{tk} · ≥${summary['cost']:.4f}"
    return f"{tk} · ${summary['cost']:.4f}"
