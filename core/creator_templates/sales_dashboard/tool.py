"""Sales dashboard — a CantoWork starter template.

Record sales (or import a CSV) and see revenue by month, product, channel and
client, with growth against the previous period. Paid invoices from the Invoice
tracker template count as sales too (switch that off in settings). Data:
sales.json and settings.json in this tool's data folder.
"""
import csv
import datetime as dt
import io
import json
import os
import uuid

from canto_tool import action, data_dir

PERIODS = ("this_month", "last_month", "last_30_days", "last_90_days", "last_6_months", "this_year", "last_year", "all")


def _p(name):
    return os.path.join(data_dir(), name)


def _read(name, default):
    try:
        with open(_p(name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(name, value):
    tmp = _p(name) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _p(name))


def _settings():
    return {"currency": "USD", "include_invoices": True, **_read("settings.json", {})}


def _date(value, field="date"):
    if not value:
        return dt.date.today().isoformat()
    s = str(value).strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"{field} must be a date like 2026-12-03")


def _invoice_sales():
    root = os.environ.get("CANTO_DATA_ROOT") or os.path.abspath(os.path.join(data_dir(), "..", "..", ".."))
    path = os.path.join(root, "tools", "invoice_tracker", "data", "invoices.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"id": "inv:" + r["id"], "date": r.get("paid_on") or r.get("issue_date"), "amount": float(r.get("total") or 0),
             "currency": r.get("currency", ""), "product": "Invoices", "client": r.get("client", ""),
             "channel": "Invoices", "quantity": 1, "note": r.get("number", ""), "source": "invoice"}
            for r in rows if r.get("status") == "paid"]


def _all_sales():
    rows = _read("sales.json", [])
    if _settings().get("include_invoices", True):
        rows = rows + _invoice_sales()
    return rows


def _range(period, today=None):
    """(start, end) dates for a period name or 'YYYY-MM'; end is inclusive."""
    t = today or dt.date.today()
    p = (period or "last_6_months").lower()
    if len(p) == 7 and p[4] == "-":
        start = dt.date.fromisoformat(p + "-01")
        nxt = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
        return start, nxt - dt.timedelta(days=1)
    if p == "this_month":
        return t.replace(day=1), t
    if p == "last_month":
        end = t.replace(day=1) - dt.timedelta(days=1)
        return end.replace(day=1), end
    if p == "last_30_days":
        return t - dt.timedelta(days=29), t
    if p == "last_90_days":
        return t - dt.timedelta(days=89), t
    if p == "last_6_months":
        m, y = t.month - 5, t.year
        while m <= 0:
            m, y = m + 12, y - 1
        return dt.date(y, m, 1), t
    if p == "this_year":
        return t.replace(month=1, day=1), t
    if p == "last_year":
        return dt.date(t.year - 1, 1, 1), dt.date(t.year - 1, 12, 31)
    if p == "all":
        return dt.date(1970, 1, 1), t
    raise ValueError(f"period must be one of {', '.join(PERIODS)} or a month like 2026-11")


def _in(rows, start, end):
    s, e = start.isoformat(), end.isoformat()
    return [r for r in rows if s <= (r.get("date") or "") <= e]


def _top(rows, key, n=6):
    agg = {}
    for r in rows:
        k = (r.get(key) or "").strip() or "Other"
        agg[k] = agg.get(k, 0.0) + float(r.get("amount") or 0)
    return [{"label": k, "value": round(v, 2)} for k, v in sorted(agg.items(), key=lambda kv: -kv[1])[:n]]


@action("Record a sale",
        amount="number: how much the sale was for",
        date="string: YYYY-MM-DD (default today)",
        product="string: what was sold",
        client="string: who bought it",
        channel="string: where it came from, e.g. Shop, Website, Instagram, Referral",
        quantity="integer: how many (default 1)",
        note="string: anything else",
        example={"amount": 240, "product": "Birthday cake", "client": "Ama Silva", "channel": "Instagram"})
def record_sale(amount, date="", product="", client="", channel="", quantity=1, note=""):
    amt = float(amount)
    if amt <= 0:
        raise ValueError("amount must be more than 0")
    rows = _read("sales.json", [])
    row = {"id": "s_" + uuid.uuid4().hex[:8], "date": _date(date), "amount": round(amt, 2),
           "currency": _settings()["currency"], "product": (product or "").strip(), "client": (client or "").strip(),
           "channel": (channel or "").strip(), "quantity": int(quantity or 1), "note": (note or "").strip(),
           "source": "manual"}
    rows.append(row)
    _write("sales.json", rows)
    return row


@action("List sales in a period, newest first (includes paid invoices)",
        period="string: this_month, last_month, last_30_days, last_90_days, last_6_months, this_year, last_year, "
               "all, or a month like 2026-11",
        limit="integer: at most this many (default 100)",
        example={"period": "last_90_days"})
def list_sales(period="last_90_days", limit=100):
    start, end = _range(period)
    rows = sorted(_in(_all_sales(), start, end), key=lambda r: (r["date"], r["id"]), reverse=True)
    return rows[: int(limit or 100)]


@action("Delete a sale you recorded by mistake",
        sale="string: the sale id from list_sales")
def delete_sale(sale):
    rows = _read("sales.json", [])
    if str(sale).startswith("inv:"):
        raise ValueError("That sale comes from a paid invoice; mark the invoice unpaid in the Invoice tracker instead")
    left = [r for r in rows if r["id"] != sale]
    if len(left) == len(rows):
        raise ValueError(f"No sale '{sale}'")
    _write("sales.json", left)
    return "Deleted"


@action("Sales summary for a period: revenue, orders, average order, growth vs the previous period, "
        "month by month, top products, channels and clients",
        period="string: this_month, last_month, last_30_days, last_90_days, last_6_months, this_year, last_year, "
               "all, or a month like 2026-11",
        example={"period": "last_6_months"})
def summary(period="last_6_months"):
    rows = _all_sales()
    start, end = _range(period)
    cur = _in(rows, start, end)
    span = (end - start).days + 1
    prev_end = start - dt.timedelta(days=1)
    prev = _in(rows, prev_end - dt.timedelta(days=span - 1), prev_end) if period != "all" else []
    revenue = round(sum(float(r["amount"]) for r in cur), 2)
    prev_rev = round(sum(float(r["amount"]) for r in prev), 2)
    growth = None if not prev_rev else round((revenue - prev_rev) / prev_rev * 100, 1)
    # month by month: the last 12 months up to the end of the period
    months = []
    y, m = end.year, end.month
    for _ in range(12):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    by_month = {k: 0.0 for k in months}
    for r in rows:
        k = (r.get("date") or "")[:7]
        if k in by_month:
            by_month[k] += float(r["amount"])
    orders = len(cur)
    return {
        "period": period, "from": start.isoformat(), "to": end.isoformat(), "currency": _settings()["currency"],
        "revenue": revenue, "orders": orders, "average_order": round(revenue / orders, 2) if orders else 0,
        "previous_revenue": prev_rev, "growth_percent": growth,
        "by_month": [{"month": k, "revenue": round(v, 2), "in_period": start.isoformat()[:7] <= k <= end.isoformat()[:7]}
                     for k, v in by_month.items()],
        "top_products": _top(cur, "product"), "top_channels": _top(cur, "channel"), "top_clients": _top(cur, "client", 5),
        "from_invoices": round(sum(float(r["amount"]) for r in cur if r.get("source") == "invoice"), 2),
    }


@action("Import sales from CSV text or a CSV file. Columns (any order, header row needed): date, amount, "
        "and optionally product, client, channel, quantity, note",
        text="string: the CSV content",
        path="string: or a path to a .csv file on this computer")
def import_csv(text="", path=""):
    if path and not text:
        with open(path, encoding="utf-8-sig") as f:
            text = f.read()
    if not (text or "").strip():
        raise ValueError("give the CSV text or a path to a .csv file")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = {(f or "").strip().lower(): f for f in (reader.fieldnames or [])}
    if "amount" not in fields or "date" not in fields:
        raise ValueError("the CSV needs 'date' and 'amount' columns (plus optional product, client, channel)")
    rows, added, skipped = _read("sales.json", []), 0, 0
    cur = _settings()["currency"]
    for line in reader:
        get = lambda k: (line.get(fields.get(k, ""), "") or "").strip()
        try:
            amt = float(get("amount").replace(",", "").replace("$", ""))
            date = _date(get("date"))
        except ValueError:
            skipped += 1
            continue
        rows.append({"id": "s_" + uuid.uuid4().hex[:8], "date": date, "amount": round(amt, 2), "currency": cur,
                     "product": get("product"), "client": get("client"), "channel": get("channel"),
                     "quantity": int(float(get("quantity") or 1)), "note": get("note"), "source": "csv"})
        added += 1
    _write("sales.json", rows)
    return {"imported": added, "skipped": skipped}


@action("Dashboard settings: the currency to show and whether paid invoices count as sales. "
        "Pass only what you want to change.",
        currency="string: currency code, e.g. USD or LKR",
        include_invoices="boolean: count paid invoices from the Invoice tracker",
        example={})
def dashboard_settings(currency=None, include_invoices=None):
    s = _settings()
    if currency:
        s["currency"] = currency.upper()[:3]
    if include_invoices is not None:
        s["include_invoices"] = bool(include_invoices)
    if currency or include_invoices is not None:
        _write("settings.json", s)
    return s
