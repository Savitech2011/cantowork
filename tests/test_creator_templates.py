"""Creator mode starter templates — tests (real tool processes, a throwaway data folder).

    .venv/Scripts/python.exe tests/test_creator_templates.py

Installs the three templates into a temporary tools folder, checks they arrive
tested and OFF, that testing left no example data behind, and runs their actions
end to end (CRM → invoices → sales). Prospector is a small fake database.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from core import creator, creator_templates  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-tpl-test-")
creator.ROOT = os.path.join(_TMP, "tools")
creator.config.get_data_dir = lambda: _TMP

# a tiny Prospector database: two leads, one with a contact
os.makedirs(os.path.join(_TMP, "prospecting"))
_db = sqlite3.connect(os.path.join(_TMP, "prospecting", "pipeline.db"))
_db.executescript("""
CREATE TABLE companies (id TEXT PRIMARY KEY, name TEXT, domain TEXT, website TEXT, phone TEXT, category TEXT, address TEXT,
  city TEXT, country TEXT, lat REAL, lon REAL, source TEXT, status TEXT, fit_score INTEGER, fit_reasons TEXT, notes TEXT,
  created_at REAL, updated_at REAL);
CREATE TABLE contacts (id TEXT, company_id TEXT, full_name TEXT, first_name TEXT, last_name TEXT, role TEXT, email TEXT);
INSERT INTO companies (id, name, website, phone, city, status, fit_score, updated_at) VALUES
  ('co1', 'Lazy Lobster', 'https://lazylobster.example', '011 222', 'Colombo', 'shortlisted', 82, 2),
  ('co2', 'Perfect Pizza', '', '', 'Kandy', 'new', 40, 1),
  ('co3', 'Skip Me Ltd', '', '', '', 'skipped', 10, 0);
INSERT INTO contacts VALUES ('p1', 'co1', 'Ravi Kumar', 'Ravi', 'Kumar', 'Owner', 'ravi@lazylobster.example');
""")
_db.commit()
_db.close()


def run(coro):
    return asyncio.run(coro)


def call(tid, action, args=None):
    r = run(creator.call(tid, action, args or {}))
    assert r.get("ok"), f"{tid}.{action} failed: {r.get('error')} {r.get('stderr', '')[-400:]}"
    return r["result"]


def test_1_install_all_templates():
    for t in creator_templates.TEMPLATES:
        m = run(creator_templates.install(t))
        assert m["tested"] and m["test_ok"], t
        assert not m["enabled"], f"{t} must arrive off"
        assert m["template"] == t and len(m["actions"]) >= 6
        data = os.path.join(creator.ROOT, t, "data")
        assert os.listdir(data) == [], f"testing left data behind in {t}: {os.listdir(data)}"
    assert not os.listdir(os.path.join(creator.ROOT, ".sandbox"))
    try:
        run(creator_templates.install("client_crm"))
        raise AssertionError("installing twice should fail")
    except ValueError as e:
        assert "already have" in str(e)


def test_2_crm_flow_and_prospector():
    c = call("client_crm", "add_client", {"name": "Kamal Silva", "company": "Silva Traders", "email": "kamal@silva.example",
                                          "value": 800, "next_follow_up": "2020-01-01"})
    assert c["stage"] == "lead"
    try:
        call("client_crm", "add_client", {"name": "Dup", "email": "kamal@silva.example"})
        raise AssertionError("duplicate email should fail")
    except AssertionError as e:
        assert "already in the CRM" in str(e)
    u = call("client_crm", "update_client", {"client": "Kamal Silva", "stage": "proposal", "value": 950})
    assert u["stage"] == "proposal" and u["value"] == 950 and any("Moved from Lead" in n["text"] for n in u["notes"])
    assert call("client_crm", "prospector_leads")["available"] == 2          # skipped one not counted
    imp = call("client_crm", "import_from_prospector")
    assert imp["imported"] == 2 and imp["clients"][0] == "Ravi Kumar"         # best fit first, contact name used
    again = call("client_crm", "import_from_prospector")
    assert again["imported"] == 0                                              # no duplicates
    s = call("client_crm", "pipeline_summary")
    assert s["clients"] == 3 and s["open_deals"] == 3 and s["open_value"] == 950 and s["follow_ups_due"] == 1
    assert [f["name"] for f in call("client_crm", "follow_ups")] == ["Kamal Silva"]


def test_3_invoices_flow():
    assert {c["name"] for c in call("invoice_tracker", "crm_clients")} >= {"Silva Traders", "Lazy Lobster"}
    call("invoice_tracker", "business_settings", {"business_name": "Test Studio", "tax_rate": 10, "currency": "LKR"})
    inv = call("invoice_tracker", "create_invoice", {"client": "Silva Traders", "items": [
        {"description": "Logo", "quantity": 1, "price": 300}, {"description": "Cards", "quantity": 2, "price": 50}]})
    assert (inv["number"], inv["subtotal"], inv["tax"], inv["total"], inv["currency"]) == ("INV-0001", 400, 40, 440, "LKR")
    old = call("invoice_tracker", "create_invoice", {"client": "Lazy Lobster", "issue_date": "2020-01-01",
                                                     "items": [{"description": "Menu", "price": 100}]})
    assert old["number"] == "INV-0002" and old["status"] == "overdue"
    assert call("invoice_tracker", "mark_paid", {"invoice": "INV-0001"})["status"] == "paid"
    s = call("invoice_tracker", "summary")
    assert s["outstanding"] == 110 and s["overdue_count"] == 1 and s["paid_this_month"] == 440
    doc = call("invoice_tracker", "get_invoice", {"invoice": "inv-0001"})
    assert doc["business"]["business_name"] == "Test Studio" and len(doc["invoice"]["items"]) == 2
    r = run(creator.call("invoice_tracker", "create_invoice", {"client": "X", "items": []}))
    assert not r["ok"] and "at least one line" in r["error"]


def test_4_sales_flow_counts_paid_invoices():
    call("sales_dashboard", "record_sale", {"amount": 120, "product": "Cake", "channel": "Instagram"})
    imp = call("sales_dashboard", "import_csv", {"text": "date,amount,product,channel\n2026-10-05,90,Bread,Shop\nbad,x,y,z"})
    assert imp == {"imported": 1, "skipped": 1}
    s = call("sales_dashboard", "summary", {"period": "all"})
    assert s["revenue"] == 120 + 90 + 440 and s["from_invoices"] == 440 and s["orders"] == 3
    call("sales_dashboard", "dashboard_settings", {"include_invoices": False})
    assert call("sales_dashboard", "summary", {"period": "all"})["revenue"] == 210
    r = run(creator.call("sales_dashboard", "summary", {"period": "someday"}))
    assert not r["ok"] and "period must be one of" in r["error"]


def test_5_panels_get_the_kit():
    page = creator.panel_page("client_crm")
    assert "canto-panel.css" in page and "canto-panel.js" in page and "CantoTool" in page
    assert page.index("canto-panel.js") < page.index('class="cp-page"')


def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    passed = failed = 0
    for name, fn in tests:
        try:
            fn()
            passed += 1
            print(f"  ok    {name}")
        except Exception:
            failed += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    shutil.rmtree(_TMP, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
