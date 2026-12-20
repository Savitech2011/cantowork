"""Add your business — Business Builder data as Notebook sources.

The owner picks one of their businesses and ticks packs. Each pack becomes a
normal notebook source (plain Markdown with tables) so chat, mind maps,
podcasts, videos and reports all work on it, and each one remembers where it
came from (origin "business:<id>:<pack>") so "Sync latest" can rebuild it.

Every pack is built from stored records only. A pack with no data says so in
its text ("No revenue recorded yet") rather than leaving a gap a model could
fill with made-up numbers.
"""
from __future__ import annotations

import datetime as dt
import json

PACKS = {
    "overview": ("Business overview", "Offer, customers, pricing, channels, goals and decisions"),
    "marketing": ("Marketing performance", "Emails, replies, social posts and the leads pipeline"),
    "ads": ("Ads & spend", "Ad campaigns, budgets and results"),
    "leads": ("Leads list", "Every lead with stage, area and why they fit"),
    "research": ("Market research", "Canto's research reports with their sources"),
    "website": ("Website", "The text of the latest website version"),
    "revenue": ("Revenue", "Sales, orders, customers and costs you recorded"),
}
DEFAULT_PACKS = ("overview", "marketing", "revenue", "research")


def _bc():
    from core import business_context as bc
    return bc


def _store(bid: str):
    s = _bc()._store(bid)
    if not s or not s.business():
        raise KeyError("That business doesn't exist any more.")
    return s


def _cell(v, n: int = 80) -> str:
    return " ".join(str(v if v is not None else "").split()).replace("|", "/")[:n]


def _table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def _header(b: dict, title: str) -> str:
    name = b.get("name") or (b.get("plan") or {}).get("name") or "the business"
    return (f"# {name} — {title}\n\n"
            f"Exported from Business Builder on {dt.date.today().isoformat()}. These are the business's own records: "
            "only the figures listed here are real. Anything not listed is unknown.\n")


def available(bid: str) -> list[dict]:
    """The packs with a count of what each holds, for the picker."""
    s = _store(bid)
    from core.biz import metrics as MX
    n_leads = len(s.all("leads", limit=5000))
    n_mail = len(s.all("mail", limit=5000))
    n_research = len([r for r in s.all("research", limit=200) if r.get("md")])
    counts = {
        "overview": 1,
        "marketing": n_mail + (s.one("SELECT COUNT(*) AS n FROM posts") or {}).get("n", 0) + n_leads,
        "ads": (s.one("SELECT COUNT(*) AS n FROM campaigns") or {}).get("n", 0),
        "leads": n_leads,
        "research": n_research,
        "website": (s.one("SELECT COUNT(*) AS n FROM site_versions") or {}).get("n", 0),
        "revenue": MX.summary(s)["entries"],
    }
    detail = {"marketing": f"{n_mail} emails, {n_leads} leads", "leads": f"{n_leads} leads",
              "research": f"{n_research} report{'s' if n_research != 1 else ''}",
              "revenue": f"{counts['revenue']} entr{'y' if counts['revenue'] == 1 else 'ies'}",
              "ads": f"{counts['ads']} campaign{'s' if counts['ads'] != 1 else ''}",
              "website": f"{counts['website']} version{'s' if counts['website'] != 1 else ''}"}
    return [{"key": k, "title": t, "description": d, "count": counts[k], "detail": detail.get(k, ""),
             "default": k in DEFAULT_PACKS} for k, (t, d) in PACKS.items()]


def build(bid: str, key: str, ref: str = "") -> list[tuple[str, str, str]]:
    """[(ref, title, markdown)] for one pack. Research gives one source per report (ref = report id);
    pass ref to rebuild just that report."""
    return [(x[0], x[1], x[2]) for x in _build(bid, key, ref)]


def _build(bid: str, key: str, ref: str = ""):
    s = _store(bid)
    b = s.business()
    name = b.get("name") or "Business"
    title = PACKS[key][0]
    bc = _bc()

    if key == "overview":
        text = _header(b, title) + "\n" + bc.section(bid, "overview") + "\n\n" + bc.section(bid, "memory", limit=40)
        return [("", f"{title} · {name}", text)]

    if key == "marketing":
        mail = s.all("mail", limit=2000)
        by_folder: dict[str, int] = {}
        for m in mail:
            by_folder[m.get("folder") or m.get("kind") or "other"] = by_folder.get(m.get("folder") or m.get("kind") or "other", 0) + 1
        convs = s.all("conversations", limit=500)
        leads = s.all("leads", limit=5000)
        stages: dict[str, int] = {}
        for l in leads:
            stages[l.get("stage") or "new"] = stages.get(l.get("stage") or "new", 0) + 1
        posts = s.q("SELECT network, caption, status, url, stats, post_at, posted_at FROM posts ORDER BY created DESC LIMIT 200")
        parts = [_header(b, title)]
        parts.append("## Email outreach\n" + (_table(["Folder", "Emails"], [[k, v] for k, v in sorted(by_folder.items())])
                                              if mail else "No emails yet."))
        if mail:
            parts.append("### Latest emails\n" + _table(["To", "Subject", "Folder"],
                                                       [[m.get("to_name") or "", m.get("subject") or "", m.get("folder") or ""]
                                                        for m in mail[:60]]))
        parts.append(f"## Conversations and replies\n{len(convs)} conversation(s) in the inbox." if convs
                     else "## Conversations and replies\nNo replies or conversations recorded yet.")
        parts.append("## Leads pipeline\n" + (_table(["Stage", "Leads"], [[k, v] for k, v in sorted(stages.items(), key=lambda x: -x[1])])
                                             if leads else "No leads yet."))
        if posts:
            parts.append("## Social posts\n" + _table(["Network", "Status", "Posted", "Caption", "Stats"], [
                [p.get("network"), p.get("status"),
                 dt.datetime.fromtimestamp(p["posted_at"]).date().isoformat() if p.get("posted_at") else "",
                 p.get("caption"), json.dumps(p.get("stats")) if p.get("stats") else ""] for p in posts]))
        else:
            parts.append("## Social posts\nNo social posts yet.")
        return [("", f"{title} · {name}", "\n\n".join(parts))]

    if key == "ads":
        camps = s.q("SELECT platform, name, objective, status, daily_budget, total_cap, currency, stats, launched "
                    "FROM campaigns ORDER BY created DESC")
        body = _table(["Platform", "Campaign", "Objective", "Status", "Daily budget", "Total cap", "Currency", "Results"], [
            [c.get("platform"), c.get("name"), c.get("objective"), c.get("status"), c.get("daily_budget"),
             c.get("total_cap"), c.get("currency"), json.dumps(c.get("stats")) if c.get("stats") else "no results yet"]
            for c in camps]) if camps else "No ad campaigns yet, so no ad spend or results."
        return [("", f"{title} · {name}", _header(b, title) + "\n" + body)]

    if key == "leads":
        leads = s.all("leads", limit=5000)
        try:
            leads.sort(key=lambda r: -float(r.get("fit") or 0))
        except (TypeError, ValueError):
            pass
        # contact details stay in Business Builder: the notebook gets the business picture, not people's addresses
        body = _table(["Company", "Area", "Category", "Stage", "Fit", "Why they fit", "Has email"], [
            [l.get("company") or l.get("name"), l.get("location"), l.get("category"), l.get("stage"), l.get("fit"),
             l.get("fit_why"), "yes" if l.get("email") else "no"] for l in leads[:400]]) if leads else "No leads yet."
        return [("", f"{title} · {name}", _header(b, title) + f"\n{len(leads)} leads in total.\n\n" + body)]

    if key == "research":
        out = []
        for r in s.all("research", limit=100):
            if not r.get("md") or (ref and r.get("id") != ref):
                continue
            src = r.get("sources") or []
            refs = "\n".join(f"- {x.get('title') or ''} {x.get('url') or ''}".strip() for x in src[:40] if isinstance(x, dict))
            out.append((r.get("id") or "", f"{name} — {_cell(r.get('title') or 'Research', 90)}",
                        _header(b, "Market research") + "\n" + str(r["md"])[:120000] + (f"\n\n## Sources\n{refs}" if refs else "")))
        if ref and not out:
            raise KeyError("That research report was deleted in Business Builder.")
        return out or [("", f"{title} · {name}", _header(b, title) + "\nNo research reports yet.")]

    if key == "website":
        v = s.one("SELECT n, path, published, url FROM site_versions ORDER BY n DESC LIMIT 1")
        if not v:
            return [("", f"{title} · {name}", _header(b, title) + "\nNo website yet.")]
        path = s.file_path(v["path"]) if v.get("path") else None
        html = ""
        if path:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    html = f.read()
            except OSError:
                html = ""
        from core.notebook.sources import html_to_text
        _t, text = html_to_text(html) if html else ("", "")
        state = f"Published at {v['url']}" if v.get("published") and v.get("url") else "Draft, not published yet"
        return [("", f"{title} · {name}", _header(b, title) + f"\nVersion {v['n']}. {state}.\n\n{text or 'The page has no readable text.'}")]

    if key == "revenue":
        from core.biz import metrics as MX
        m = MX.summary(s)
        if not m["entries"]:
            return [("", f"{title} · {name}", _header(b, title) +
                     "\nNo revenue recorded yet. Revenue, orders, customers and costs are unknown: they have not been "
                     "entered in Business Builder › Settings › Revenue. Do not estimate them.")]
        cur = m["currency"]
        this_month = f"{dt.date.today():%Y-%m}"
        partial = (f"{this_month} is the current month and still in progress, so it isn't comparable with full "
                   "months yet.\n\n") if m["months"] and m["months"][0]["month"] == this_month else ""
        parts = [_header(b, title),
                 f"Currency: {cur}. {m['entries']} entries from {m['first']} to {m['last']}.",
                 "## Totals\n" + _table(["Revenue", "Orders", "New customers", "Costs", "Revenue minus costs"], [[
                     f"{m['total']['revenue']:,.2f}", f"{m['total']['orders']:,.0f}", f"{m['total']['customers']:,.0f}",
                     f"{m['total']['costs']:,.2f}", f"{m['total']['revenue'] - m['total']['costs']:,.2f}"]]),
                 "## By month\n" + partial + _table(["Month", "Revenue", "Orders", "New customers", "Costs"], [
                     [mo["month"], f"{mo['revenue']:,.2f}", f"{mo['orders']:,.0f}", f"{mo['customers']:,.0f}", f"{mo['costs']:,.2f}"]
                     for mo in m["months"]]),
                 "## Every entry\n" + _table(["Date", "Revenue", "Orders", "New customers", "Costs", "Note"], [
                     [r.get("date"), r.get("revenue", ""), r.get("orders", ""), r.get("customers", ""), r.get("costs", ""), r.get("note", "")]
                     for r in MX.entries(s)[:1000]])]
        return [("", f"{title} · {name}", "\n\n".join(parts))]

    raise ValueError(f"Unknown pack. Use one of: {', '.join(PACKS)}.")


def origin(bid: str, key: str, ref: str = "") -> str:
    return f"business:{bid}:{key}:{ref}"


def parse_origin(o: str) -> tuple[str, str, str] | None:
    parts = str(o or "").split(":")
    if len(parts) != 4 or parts[0] != "business" or parts[2] not in PACKS:
        return None
    return parts[1], parts[2], parts[3]
