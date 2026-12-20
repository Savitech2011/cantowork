"""Revenue log — real sales numbers the owner records, kept with the business.

Business Builder knows leads, mail, posts and ads, but not money coming in.
This is a plain ledger: one entry per day (or per period) with revenue, orders,
new customers and costs. Entries come from the owner (typed in, CSV import, or
told to CantoWork chat), never from a model's guess. Notebook's Revenue pack
and the business card read it; with no entries they say so instead of
inventing figures.

  add(s, entry)          validate + store, returns the entry
  entries(s)             newest first
  delete(s, eid)
  import_csv(s, text)    columns: date, revenue, orders, customers, costs, note
  summary(s)             totals by month + overall
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re

from . import store as st

COLL = "metrics"
NUM_FIELDS = ("revenue", "orders", "customers", "costs")
CURRENCIES = ("GBP", "USD", "EUR", "AUD", "CAD", "INR", "LKR", "NZD", "SGD", "ZAR")


def _num(v) -> float | None:
    if v is None or str(v).strip() == "":
        return None
    s = re.sub(r"[^\d.\-]", "", str(v).replace(",", ""))
    if s in ("", "-", ".", "-."):
        raise ValueError(f"“{v}” isn't a number.")
    n = float(s)
    if n < 0:
        raise ValueError("Numbers can't be negative.")
    return round(n, 2)


def _date(v) -> str:
    s = str(v or "").strip()
    if not s:
        return dt.date.today().isoformat()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y", "%Y-%m"):
        try:
            d = dt.datetime.strptime(s, fmt).date()
            if d > dt.date.today() + dt.timedelta(days=1):
                raise ValueError("That date is in the future.")
            return d.isoformat()
        except ValueError as e:
            if "future" in str(e):
                raise
    raise ValueError(f"“{s}” isn't a date (use 2026-12-09).")


def add(s, entry: dict, source: str = "owner") -> dict:
    nums = {k: _num(entry.get(k)) for k in NUM_FIELDS}
    if all(v is None for v in nums.values()):
        raise ValueError("Enter at least one number (revenue, orders, customers or costs).")
    cur = str(entry.get("currency") or "").upper()[:3] or currency(s)
    row = {"id": st.new_id("m_"), "date": _date(entry.get("date")), **{k: v for k, v in nums.items() if v is not None},
           "currency": cur if cur in CURRENCIES else "GBP", "note": str(entry.get("note") or "").strip()[:200],
           "source": source}
    return s.put(COLL, row)


def entries(s, limit: int = 1000) -> list[dict]:
    rows = s.all(COLL, limit=limit)
    rows.sort(key=lambda r: (r.get("date") or "", r.get("created") or 0), reverse=True)
    return rows


def delete(s, eid: str) -> None:
    s.drop(COLL, eid)


def currency(s) -> str:
    rows = s.all(COLL, limit=1)
    if rows and rows[0].get("currency"):
        return rows[0]["currency"]
    return ((s.business().get("settings") or {}).get("currency") or "GBP").upper()


def import_csv(s, text: str) -> dict:
    reader = csv.DictReader(io.StringIO(text.strip()))
    if not reader.fieldnames:
        raise ValueError("The CSV is empty.")
    alias = {"sales": "revenue", "income": "revenue", "turnover": "revenue", "amount": "revenue", "total": "revenue",
             "order": "orders", "transactions": "orders", "new_customers": "customers", "customer": "customers",
             "cost": "costs", "expenses": "costs", "spend": "costs", "day": "date", "period": "date", "notes": "note"}
    added, errors = 0, []
    for i, raw in enumerate(reader, start=2):
        row = {}
        for k, v in raw.items():
            key = re.sub(r"[^a-z_]", "", str(k or "").strip().lower().replace(" ", "_"))
            row[alias.get(key, key)] = v
        try:
            add(s, row, source="csv")
            added += 1
        except ValueError as e:
            errors.append(f"Row {i}: {e}")
        if added >= 5000:
            break
    return {"added": added, "errors": errors[:20]}


def summary(s) -> dict:
    rows = entries(s)
    months: dict[str, dict] = {}
    for r in rows:
        m = (r.get("date") or "")[:7]
        b = months.setdefault(m, {"month": m, **{k: 0.0 for k in NUM_FIELDS}, "entries": 0})
        b["entries"] += 1
        for k in NUM_FIELDS:
            b[k] += float(r.get(k) or 0)
    total = {k: round(sum(float(r.get(k) or 0) for r in rows), 2) for k in NUM_FIELDS}
    return {"currency": currency(s) if rows else "", "entries": len(rows), "total": total,
            "months": sorted(months.values(), key=lambda x: x["month"], reverse=True),
            "first": rows[-1]["date"] if rows else "", "last": rows[0]["date"] if rows else ""}
