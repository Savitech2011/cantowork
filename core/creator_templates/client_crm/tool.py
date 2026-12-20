"""Client CRM — a CantoWork starter template.

Clients and deals with a pipeline (lead → contacted → proposal → won / lost),
follow-up dates, notes, and an import of Canto Prospector's leads. Data lives in
clients.json in this tool's data folder. Other templates (Invoice tracker) read it.
"""
import datetime as dt
import json
import os
import sqlite3
import uuid

from canto_tool import action, data_dir

STAGES = ["lead", "contacted", "proposal", "won", "lost"]
STAGE_NAMES = {"lead": "Lead", "contacted": "Contacted", "proposal": "Proposal", "won": "Won", "lost": "Lost"}
# Prospector status → CRM stage
FROM_PROSPECTOR = {"shortlisted": "lead", "read": "lead", "contacted": "contacted", "replied": "contacted",
                   "won": "won", "lost": "lost"}


def _path():
    return os.path.join(data_dir(), "clients.json")


def _load():
    try:
        with open(_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save(rows):
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def _now():
    return dt.datetime.now().isoformat(timespec="seconds")


def _today():
    return dt.date.today().isoformat()


def _date(value, field="date"):
    if not value:
        return ""
    try:
        return dt.date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        raise ValueError(f"{field} must be a date like 2026-12-15")


def _stage(value):
    v = (value or "lead").strip().lower()
    if v not in STAGES:
        raise ValueError(f"stage must be one of: {', '.join(STAGES)}")
    return v


def _find(rows, client_id):
    key = (client_id or "").strip().lower()
    for r in rows:
        if r["id"] == client_id or r["name"].lower() == key or (r.get("email") or "").lower() == key:
            return r
    raise ValueError(f"No client '{client_id}'. Use list_clients to find the id.")


@action("Add a client or deal to the CRM",
        name="string: the person's or business's name",
        company="string: their company",
        email="string: email address",
        phone="string: phone number",
        stage="string: lead, contacted, proposal, won or lost",
        value="number: what the deal is worth",
        currency="string: currency code, e.g. USD or LKR",
        next_follow_up="string: date to follow up, YYYY-MM-DD",
        note="string: a first note",
        example={"name": "Nimal Perera", "company": "Perera Bakery", "email": "nimal@pererabakery.lk",
                 "stage": "lead", "value": 1200, "currency": "USD", "next_follow_up": "2026-12-20",
                 "note": "Met at the trade fair, wants a quote for a website."})
def add_client(name, company="", email="", phone="", stage="lead", value=0, currency="USD",
               next_follow_up="", note=""):
    name = (name or "").strip()
    if not name:
        raise ValueError("name is required")
    rows = _load()
    if email and any((r.get("email") or "").lower() == email.strip().lower() for r in rows):
        raise ValueError(f"A client with {email} is already in the CRM")
    row = {"id": "c_" + uuid.uuid4().hex[:8], "name": name, "company": company.strip(), "email": email.strip(),
           "phone": phone.strip(), "stage": _stage(stage), "value": float(value or 0),
           "currency": (currency or "USD").upper()[:3], "next_follow_up": _date(next_follow_up, "next_follow_up"),
           "source": "manual", "notes": [], "created": _now(), "updated": _now()}
    if note:
        row["notes"].append({"at": _now(), "text": note.strip()})
    if row["stage"] == "won":
        row["won_at"] = _today()
    rows.append(row)
    _save(rows)
    return row


@action("Change a client's details, stage, deal value or follow-up date",
        client="string: the client's id, name or email",
        stage="string: lead, contacted, proposal, won or lost",
        value="number: new deal value",
        next_follow_up="string: YYYY-MM-DD, or 'none' to clear",
        name="string: new name", company="string: company", email="string: email", phone="string: phone",
        example={"client": "Nimal Perera", "stage": "proposal", "value": 1500})
def update_client(client, stage=None, value=None, next_follow_up=None, name=None, company=None, email=None,
                  phone=None):
    rows = _load()
    r = _find(rows, client)
    if stage is not None:
        new = _stage(stage)
        if new == "won" and r["stage"] != "won":
            r["won_at"] = _today()
        if new != r["stage"]:
            r["notes"].append({"at": _now(), "text": f"Moved from {STAGE_NAMES[r['stage']]} to {STAGE_NAMES[new]}",
                               "auto": True})
        r["stage"] = new
    if value is not None:
        r["value"] = float(value)
    if next_follow_up is not None:
        r["next_follow_up"] = "" if str(next_follow_up).lower() in ("none", "") else _date(next_follow_up, "next_follow_up")
    for k, v in (("name", name), ("company", company), ("email", email), ("phone", phone)):
        if v is not None:
            r[k] = str(v).strip()
    r["updated"] = _now()
    _save(rows)
    return r


@action("Add a note to a client (a call, a meeting, what they said)",
        client="string: the client's id, name or email",
        text="string: the note",
        example={"client": "Nimal Perera", "text": "Called, sending the proposal on Friday."})
def add_note(client, text):
    if not (text or "").strip():
        raise ValueError("text is required")
    rows = _load()
    r = _find(rows, client)
    r["notes"].append({"at": _now(), "text": text.strip()})
    r["updated"] = _now()
    _save(rows)
    return {"client": r["name"], "notes": len(r["notes"])}


@action("List clients, optionally by stage or matching a search",
        stage="string: only this stage (lead, contacted, proposal, won, lost)",
        search="string: words to match in name, company or email",
        example={})
def list_clients(stage="", search=""):
    rows = _load()
    if stage:
        rows = [r for r in rows if r["stage"] == _stage(stage)]
    if search:
        q = search.lower()
        rows = [r for r in rows if q in (r["name"] + " " + r.get("company", "") + " " + r.get("email", "")).lower()]
    rows.sort(key=lambda r: r.get("updated", ""), reverse=True)
    return rows


@action("Get one client with all their notes",
        client="string: the client's id, name or email",
        example=None)
def get_client(client):
    return _find(_load(), client)


@action("Remove a client from the CRM (can't be undone)",
        client="string: the client's id, name or email")
def delete_client(client):
    rows = _load()
    r = _find(rows, client)
    rows = [x for x in rows if x["id"] != r["id"]]
    _save(rows)
    return f"Removed {r['name']}"


@action("Follow-ups that are overdue or due in the next days",
        days="integer: how many days ahead to include (default 7)",
        example={"days": 7})
def follow_ups(days=7):
    today = dt.date.today()
    until = today + dt.timedelta(days=int(days or 7))
    out = []
    for r in _load():
        d = r.get("next_follow_up")
        if not d or r["stage"] in ("won", "lost"):
            continue
        day = dt.date.fromisoformat(d)
        if day <= until:
            out.append({"id": r["id"], "name": r["name"], "company": r.get("company", ""), "stage": r["stage"],
                        "next_follow_up": d, "overdue": day < today, "due_today": day == today})
    out.sort(key=lambda x: x["next_follow_up"])
    return out


@action("Pipeline summary: clients and deal value per stage, win rate and what's due",
        example={})
def pipeline_summary():
    rows = _load()
    today = dt.date.today()
    month = today.isoformat()[:7]
    by_stage = {s: {"stage": s, "name": STAGE_NAMES[s], "count": 0, "value": 0.0} for s in STAGES}
    for r in rows:
        b = by_stage[r["stage"]]
        b["count"] += 1
        b["value"] += float(r.get("value") or 0)
    closed = by_stage["won"]["count"] + by_stage["lost"]["count"]
    open_rows = [r for r in rows if r["stage"] not in ("won", "lost")]
    due = [r for r in open_rows if r.get("next_follow_up") and r["next_follow_up"] <= today.isoformat()]
    currencies = sorted({r.get("currency", "USD") for r in rows}) or ["USD"]
    return {
        "clients": len(rows),
        "open_deals": len(open_rows),
        "open_value": round(sum(float(r.get("value") or 0) for r in open_rows), 2),
        "won_this_month": round(sum(float(r.get("value") or 0) for r in rows
                                    if r["stage"] == "won" and (r.get("won_at") or "").startswith(month)), 2),
        "win_rate": round(by_stage["won"]["count"] / closed * 100) if closed else None,
        "follow_ups_due": len(due),
        "currency": currencies[0] if len(currencies) == 1 else "mixed",
        "stages": list(by_stage.values()),
    }


def _prospector_db():
    root = os.environ.get("CANTO_DATA_ROOT") or os.path.abspath(os.path.join(data_dir(), "..", "..", ".."))
    path = os.path.join(root, "prospecting", "pipeline.db")
    return path if os.path.isfile(path) else ""


@action("See how many leads Canto Prospector has that aren't in the CRM yet",
        example={})
def prospector_leads():
    path = _prospector_db()
    if not path:
        return {"available": 0, "note": "Canto Prospector hasn't found any leads yet."}
    have = {r.get("prospector_id") for r in _load()}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT id, status FROM companies WHERE status NOT IN ('skipped')").fetchall()
    finally:
        con.close()
    new = [r for r in rows if r[0] not in have]
    by = {}
    for _, s in new:
        by[s or "new"] = by.get(s or "new", 0) + 1
    return {"available": len(new), "by_status": by}


@action("Import leads from Canto Prospector into the CRM (skips ones already here)",
        status="string: which Prospector leads: 'shortlisted', 'contacted', 'replied', 'won', 'new' or 'all' "
               "(default all except skipped, best fit first)",
        limit="integer: at most this many (default 50)",
        example={"limit": 5})
def import_from_prospector(status="", limit=50):
    path = _prospector_db()
    if not path:
        return {"imported": 0, "note": "Canto Prospector hasn't found any leads yet."}
    rows = _load()
    have_ids = {r.get("prospector_id") for r in rows}
    have_emails = {(r.get("email") or "").lower() for r in rows if r.get("email")}
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        st = (status or "all").strip().lower()
        if st == "all":
            q, args = "SELECT * FROM companies WHERE COALESCE(status, 'new') != 'skipped'", ()
        else:
            q, args = "SELECT * FROM companies WHERE COALESCE(status, 'new') = ?", (st,)
        companies = con.execute(q + " ORDER BY COALESCE(fit_score, 0) DESC, updated_at DESC", args).fetchall()
        added = []
        for c in companies:
            if len(added) >= int(limit or 50):
                break
            if c["id"] in have_ids:
                continue
            person = con.execute("SELECT full_name, role, email FROM contacts WHERE company_id = ? "
                                 "ORDER BY (email IS NULL OR email = ''), rowid LIMIT 1", (c["id"],)).fetchone()
            email = (person["email"] if person and person["email"] else "") or ""
            if email and email.lower() in have_emails:
                continue
            row = {"id": "c_" + uuid.uuid4().hex[:8],
                   "name": (person["full_name"] if person and person["full_name"] else c["name"]),
                   "company": c["name"], "email": email, "phone": c["phone"] or "",
                   "stage": FROM_PROSPECTOR.get(c["status"] or "", "lead"), "value": 0.0, "currency": "USD",
                   "next_follow_up": "", "source": "prospector", "prospector_id": c["id"],
                   "website": c["website"] or "", "city": c["city"] or "",
                   "notes": [{"at": _now(), "text": "Imported from Canto Prospector"
                              + (f" (fit score {c['fit_score']})" if c["fit_score"] is not None else "")
                              + (f". Role: {person['role']}" if person and person["role"] else ""), "auto": True}],
                   "created": _now(), "updated": _now()}
            rows.append(row)
            added.append(row["name"])
            have_ids.add(c["id"])
            if email:
                have_emails.add(email.lower())
    finally:
        con.close()
    _save(rows)
    return {"imported": len(added), "clients": added[:20]}
