"""Invoice tracker — a CantoWork starter template.

Invoices with line items, tax and due dates; unpaid / overdue / paid; your
business details for the printed invoice. Data: invoices.json and settings.json
in this tool's data folder. Clients can come from the Client CRM template, and
the Sales dashboard template counts paid invoices.
"""
import datetime as dt
import json
import os
import uuid

from canto_tool import action, data_dir

DEFAULTS = {"business_name": "", "address": "", "email": "", "phone": "", "currency": "USD", "tax_rate": 0.0,
            "payment_days": 14, "prefix": "INV-", "next_number": 1, "footer": "Thank you for your business."}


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
    return {**DEFAULTS, **_read("settings.json", {})}


def _date(value, field):
    if not value:
        return ""
    try:
        return dt.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        raise ValueError(f"{field} must be a date like 2026-12-31")


def _status(inv, today=None):
    today = today or dt.date.today().isoformat()
    if inv["status"] == "unpaid" and inv.get("due_date") and inv["due_date"] < today:
        return "overdue"
    return inv["status"]


def _view(inv):
    return {**inv, "status": _status(inv)}


def _find(invoices, key):
    k = str(key or "").strip().lower()
    for inv in invoices:
        if inv["id"] == key or inv["number"].lower() == k:
            return inv
    raise ValueError(f"No invoice '{key}'. Use list_invoices to see them.")


@action("Create an invoice for a client",
        client="string: who the invoice is for",
        items="array: line items, each {\"description\": text, \"quantity\": number, \"price\": number}",
        client_email="string: where to send it",
        due_date="string: YYYY-MM-DD (default: payment terms from settings)",
        issue_date="string: YYYY-MM-DD (default today)",
        currency="string: currency code (default from settings)",
        tax_rate="number: tax percent, e.g. 15 (default from settings)",
        notes="string: anything to print on the invoice",
        example={"client": "Perera Bakery", "client_email": "nimal@pererabakery.lk",
                 "items": [{"description": "Website design", "quantity": 1, "price": 900},
                           {"description": "Hosting (12 months)", "quantity": 12, "price": 25}],
                 "tax_rate": 0})
def create_invoice(client, items, client_email="", due_date="", issue_date="", currency="", tax_rate=None, notes=""):
    if not (client or "").strip():
        raise ValueError("client is required")
    if isinstance(items, str):
        items = json.loads(items)
    if not isinstance(items, list) or not items:
        raise ValueError("items must be a list with at least one line")
    s = _settings()
    lines, subtotal = [], 0.0
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict) or not str(it.get("description", "")).strip():
            raise ValueError(f"line {i} needs a description")
        qty = float(it.get("quantity", 1) or 1)
        price = float(it.get("price", 0) or 0)
        amount = round(qty * price, 2)
        subtotal += amount
        lines.append({"description": str(it["description"]).strip(), "quantity": qty, "price": price, "amount": amount})
    rate = float(s["tax_rate"] if tax_rate is None else tax_rate)
    tax = round(subtotal * rate / 100, 2)
    issue = _date(issue_date, "issue_date") or dt.date.today().isoformat()
    due = _date(due_date, "due_date") or (dt.date.fromisoformat(issue) + dt.timedelta(days=int(s["payment_days"]))).isoformat()
    invoices = _read("invoices.json", [])
    number = f"{s['prefix']}{int(s['next_number']):04d}"
    inv = {"id": "i_" + uuid.uuid4().hex[:8], "number": number, "client": client.strip(),
           "client_email": (client_email or "").strip(), "items": lines, "subtotal": round(subtotal, 2),
           "tax_rate": rate, "tax": tax, "total": round(subtotal + tax, 2),
           "currency": (currency or s["currency"] or "USD").upper()[:3], "issue_date": issue, "due_date": due,
           "status": "unpaid", "paid_on": "", "notes": (notes or "").strip(),
           "created": dt.datetime.now().isoformat(timespec="seconds")}
    invoices.append(inv)
    _write("invoices.json", invoices)
    _write("settings.json", {**s, "next_number": int(s["next_number"]) + 1})
    return _view(inv)


@action("List invoices, optionally only unpaid, overdue, paid or void ones",
        status="string: unpaid, overdue, paid, void or all (default all)",
        client="string: only this client",
        example={})
def list_invoices(status="", client=""):
    rows = [_view(i) for i in _read("invoices.json", [])]
    st = (status or "all").lower()
    if st == "unpaid":
        rows = [r for r in rows if r["status"] in ("unpaid", "overdue")]
    elif st != "all":
        rows = [r for r in rows if r["status"] == st]
    if client:
        rows = [r for r in rows if client.lower() in r["client"].lower()]
    rows.sort(key=lambda r: (r["issue_date"], r["number"]), reverse=True)
    return rows


@action("Get one invoice with its lines and your business details (for printing)",
        invoice="string: invoice number (e.g. INV-0001) or id")
def get_invoice(invoice):
    inv = _view(_find(_read("invoices.json", []), invoice))
    return {"invoice": inv, "business": _settings()}


@action("Mark an invoice as paid",
        invoice="string: invoice number or id",
        paid_on="string: YYYY-MM-DD (default today)")
def mark_paid(invoice, paid_on=""):
    invoices = _read("invoices.json", [])
    inv = _find(invoices, invoice)
    if inv["status"] == "void":
        raise ValueError(f"{inv['number']} is void")
    inv["status"], inv["paid_on"] = "paid", _date(paid_on, "paid_on") or dt.date.today().isoformat()
    _write("invoices.json", invoices)
    return _view(inv)


@action("Mark a paid invoice as unpaid again (undo a payment)",
        invoice="string: invoice number or id")
def mark_unpaid(invoice):
    invoices = _read("invoices.json", [])
    inv = _find(invoices, invoice)
    inv["status"], inv["paid_on"] = "unpaid", ""
    _write("invoices.json", invoices)
    return _view(inv)


@action("Void an invoice (keeps it on record, no longer owed)",
        invoice="string: invoice number or id")
def void_invoice(invoice):
    invoices = _read("invoices.json", [])
    inv = _find(invoices, invoice)
    inv["status"] = "void"
    _write("invoices.json", invoices)
    return _view(inv)


@action("Money summary: outstanding, overdue, paid this month and the last 6 months",
        example={})
def summary():
    today = dt.date.today()
    month = today.isoformat()[:7]
    rows = [_view(i) for i in _read("invoices.json", []) if i["status"] != "void"]
    cur = _settings()["currency"]
    curs = sorted({r["currency"] for r in rows})
    if len(curs) == 1:
        cur = curs[0]
    months = []
    y, m = today.year, today.month
    for _ in range(6):
        months.append(f"{y:04d}-{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    months.reverse()
    paid_by_month = {k: 0.0 for k in months}
    for r in rows:
        if r["status"] == "paid" and r.get("paid_on", "")[:7] in paid_by_month:
            paid_by_month[r["paid_on"][:7]] += r["total"]
    unpaid = [r for r in rows if r["status"] in ("unpaid", "overdue")]
    overdue = [r for r in rows if r["status"] == "overdue"]
    return {
        "currency": cur if len(curs) <= 1 else "mixed",
        "outstanding": round(sum(r["total"] for r in unpaid), 2), "unpaid_count": len(unpaid),
        "overdue": round(sum(r["total"] for r in overdue), 2), "overdue_count": len(overdue),
        "paid_this_month": round(sum(r["total"] for r in rows if r["status"] == "paid" and r.get("paid_on", "").startswith(month)), 2),
        "invoices": len(rows),
        "paid_by_month": [{"month": k, "total": round(v, 2)} for k, v in paid_by_month.items()],
    }


@action("Your business details printed on invoices, and invoice defaults. Pass only what you want to change.",
        business_name="string", address="string: postal address (use \\n for new lines)", email="string",
        phone="string", currency="string: default currency code", tax_rate="number: default tax percent",
        payment_days="integer: days until an invoice is due", prefix="string: number prefix, e.g. INV-",
        footer="string: line at the bottom of every invoice",
        example={})
def business_settings(business_name=None, address=None, email=None, phone=None, currency=None, tax_rate=None,
                      payment_days=None, prefix=None, footer=None):
    s = _settings()
    changes = {"business_name": business_name, "address": address, "email": email, "phone": phone,
               "currency": currency.upper()[:3] if currency else None,
               "tax_rate": float(tax_rate) if tax_rate is not None else None,
               "payment_days": int(payment_days) if payment_days is not None else None,
               "prefix": prefix, "footer": footer}
    changes = {k: v for k, v in changes.items() if v is not None}
    if changes:
        s.update(changes)
        _write("settings.json", s)
    return s


@action("Clients from the Client CRM, to pick who an invoice is for",
        example={})
def crm_clients():
    root = os.environ.get("CANTO_DATA_ROOT") or os.path.abspath(os.path.join(data_dir(), "..", "..", ".."))
    path = os.path.join(root, "tools", "client_crm", "data", "clients.json")
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return []
    return [{"name": r.get("company") or r["name"], "contact": r["name"], "email": r.get("email", "")}
            for r in rows if r.get("stage") != "lost"]
