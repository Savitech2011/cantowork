"""Call & visit: the way to reach leads that publish no email (most walk-in
shops and cafés). Canto can't phone or walk in — the owner does — so this is
the owner's sheet: who to contact, their number, address and hours, a sensible
walking order, a short honest script, and a quick way to log what happened.

  backfill(s, lead)        copy phone/address/coordinates/hours/socials from the map record
  sheet(s)                 the leads to call or visit, in walking order, with map links
  outcome(emp, lid, ...)   log a call/visit result (stage, timeline, call-back reminder)
  script(emp, kind)        a short call/visit script for one kind of business (cached)
"""
from __future__ import annotations

import math
import time
import urllib.parse

from . import store as st
from .leads import timeline
from utils.logger import get_logger

log = get_logger("biz.calls")
USABLE = ("published", "verified", "provided")
WALK_GAP_KM = 1.5
CHAINS = __import__("re").compile(          # only names that aren't ordinary words ("Next Door Cafe" is independent)
    r"\b(starbucks|costa coffee|costa|caff[eè] nero|pret a manger|greggs|mcdonald'?s|subway|kfc|burger king|nando'?s|"
    r"domino'?s|pizza hut|papa john'?s|wetherspoon|tesco|sainsbury'?s|morrisons|aldi|lidl|asda|co-?op food|waitrose|"
    r"marks (and|&) spencer|iceland foods|spar shop|one stop|nisa local|londis|premier (stores|express)|best[- ]?one|"
    r"budgens|boots|superdrug|new look|primark|tk ?maxx|specsavers|vision express|ladbrokes|william hill|betfred|"
    r"paddy power|vodafone|santander|barclays|lloyds|natwest|hsbc|halifax|nationwide|post office|wh ?smith|card factory|"
    r"poundland|holland (and|&) barrett|timpson|screwfix|toolstation|halfords|currys|argos|itsu|wasabi|gail'?s bakery|"
    r"black sheep coffee|joe (and|&) the juice|boost juice)\b", __import__("re").I)
CHAIN_EXACT = {"next", "river island", "boost", "spar", "leon", "three", "ee", "o2", "coral", "premier", "iceland", "co-op",
               "the co-operative food", "m&s", "m&s food", "h&m", "zara", "pret", "nero", "gails", "cex", "game", "jd sports",
               "schuh", "clarks", "fat face", "white stuff", "seasalt", "oliver bonas", "paperchase", "lush", "the body shop"}
OPEN = ("new", "researched", "contacted", "interested", "")


def is_chain(name: str) -> bool:
    n = " ".join((name or "").lower().replace("'", "").split())
    return n in CHAIN_EXACT or bool(CHAINS.search(name or ""))
OUTCOMES = {
    "interested": ("interested", "Interested"),
    "no_answer": (None, "No answer"),
    "call_back": (None, "Asked to call back"),
    "left_info": ("contacted", "Left our details"),
    "not_interested": ("lost", "Not interested"),
    "wrong_fit": ("lost", "Not a fit"),
}


def backfill(s, lead: dict) -> dict:
    """Fill phone, address, coordinates, hours and socials from the map record behind the lead."""
    if not lead.get("pid") or lead.get("map_filled"):
        return lead
    try:
        from core.prospecting import store as pstore
        c = pstore.company(lead["pid"]) or {}
    except Exception:
        c = {}
    upd = {"map_filled": time.time()}
    for k in ("phone", "address", "lat", "lon", "category"):
        if c.get(k) and not lead.get(k):
            upd[k] = c[k]
    lead.update(upd)
    s.put("leads", lead)
    return lead


def _phone_of(lead: dict) -> str:
    if lead.get("phone"):
        return lead["phone"]
    for f in lead.get("facts") or []:
        if isinstance(f, dict) and f.get("k") == "Phone" and f.get("v"):
            return f["v"]
    return ""


def _maps_url(lead: dict, area: str) -> str:
    q = " ".join(x for x in (lead.get("company") or lead.get("name"), lead.get("address"), lead.get("location") or area) if x)
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(q)


def _dist(a: dict, b: dict) -> float:
    """Kilometres between two leads (haversine)."""
    la1, lo1, la2, lo2 = map(math.radians, (float(a["lat"]), float(a["lon"]), float(b["lat"]), float(b["lon"])))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _same_place(a: dict, b: dict) -> bool:
    if (a.get("name") or "").strip().lower() != (b.get("name") or "").strip().lower():
        return False
    if a.get("lat") and b.get("lat"):
        return _dist(a, b) < 0.15
    return (a.get("address") or "") == (b.get("address") or "")


def _route(stops: list[dict]) -> list[dict]:
    """Nearest-neighbour walking order, starting from the most westerly stop."""
    if len(stops) < 3:
        return stops
    left = sorted(stops, key=lambda l: float(l["lon"]))
    order = [left.pop(0)]
    while left:
        nxt = min(left, key=lambda l: _dist(order[-1], l))
        left.remove(nxt)
        order.append(nxt)
    return order


def _walks(order: list[dict]) -> list[dict]:
    """Walking routes: break wherever the next stop is more than WALK_GAP_KM away, then into legs of up to
    10 stops (Google Maps' waypoint limit). Groups of one aren't a walk."""
    groups, cur = [], []
    for l in order:
        if cur and _dist(cur[-1], l) > WALK_GAP_KM:
            groups.append(cur)
            cur = []
        cur.append(l)
    if cur:
        groups.append(cur)
    legs = []
    for g in groups:
        for i in range(0, len(g), 9):
            leg = g[i:i + 10]
            if len(leg) >= 2:
                legs.append(leg)
    out = []
    for leg in legs:
        pt = lambda l: f"{l['lat']},{l['lon']}"
        url = ("https://www.google.com/maps/dir/?api=1&travelmode=walking&origin=" + pt(leg[0]) + "&destination=" + pt(leg[-1]) +
               ("&waypoints=" + urllib.parse.quote("|".join(pt(l) for l in leg[1:-1])) if len(leg) > 2 else ""))
        km = sum(_dist(leg[j], leg[j + 1]) for j in range(len(leg) - 1))
        from collections import Counter
        streets = Counter(" ".join(w for w in (l.get("address") or "").split() if not w[:1].isdigit()) for l in leg if l.get("address"))
        where = (streets.most_common(1)[0][0] if streets else "") or Counter((l.get("location") or "").split(",")[0].strip() for l in leg).most_common(1)[0][0]
        if streets and len(streets) > 1:
            where += " area"
        out.append({"from": leg[0]["name"], "to": leg[-1]["name"], "stops": len(leg), "km": round(km, 1), "url": url,
                    "where": where, "ids": [l["id"] for l in leg]})
    return sorted(out, key=lambda w: -w["stops"])


def sheet(s) -> dict:
    from .leads import main_area
    area = main_area(s)
    rows = []
    for l in s.all("leads", 3000):
        if l.get("email_conf") in USABLE or (l.get("stage") or "") not in OPEN or int(l.get("fit") or 0) < 50:
            continue
        if is_chain(l.get("name") or ""):          # head office decides; the local shop can't sign up
            continue
        l = backfill(s, l)
        if any(_same_place(l, r) for r in rows):        # the same shop listed twice: keep one
            if not l.get("thread_id") and l.get("stage") in ("new", "researched", ""):
                s.drop("leads", l["id"])
            continue
        rows.append(l)
    located = [l for l in rows if l.get("lat") and l.get("lon")]
    order = _route(located)
    pos = {l["id"]: i for i, l in enumerate(order)}
    items = []
    for l in sorted(rows, key=lambda l: (pos.get(l["id"], 10 ** 6), -int(l.get("fit") or 0))):
        last = next((t for t in reversed(l.get("timeline") or []) if t.get("kind") in ("call", "visit")), None)
        items.append({"id": l["id"], "name": l.get("name"), "category": (l.get("category") or "").split("=")[-1].replace("_", " "),
                      "address": l.get("address") or "", "location": l.get("location") or "", "phone": _phone_of(l),
                      "website": l.get("website") or "", "maps": _maps_url(l, area), "fit": l.get("fit"), "why": l.get("fit_why") or "",
                      "stop": pos.get(l["id"], -1) + 1 if l["id"] in pos else None, "stage": l.get("stage"),
                      "last": last, "callback": l.get("callback")})
    return {"items": items, "walks": _walks(order), "area": area,
            "counts": {"total": len(items), "phone": sum(1 for i in items if i["phone"]), "mapped": len(order)}}


def outcome(emp, lid: str, how: str, result: str, note: str = "", when: float | None = None) -> dict:
    s = emp.s
    lead = s.get("leads", lid)
    if not lead or result not in OUTCOMES or how not in ("call", "visit"):
        raise ValueError("Unknown lead or outcome")
    stage, label = OUTCOMES[result]
    text = f"{'Called' if how == 'call' else 'Visited'}: {label}" + (f" — {note}" if note else "")
    upd = {"timeline": timeline(lead, text, how), "contacted": lead.get("contacted") or time.time()}
    if stage:
        upd["stage"] = stage
    elif lead.get("stage") in ("new", "researched", ""):
        upd["stage"] = "contacted"
    if result == "call_back" and when:
        upd["callback"] = when
        s.insert("schedule_items", {"id": st.new_id("sc_"), "kind": "reminder", "title": f"Call {lead.get('name')} back",
                                    "at": float(when), "status": "", "detail": (note or "")[:600] + (f"\n{_phone_of(lead)}" if _phone_of(lead) else ""),
                                    "by": "owner", "ref": lid})
    else:
        upd["callback"] = None
    if result in ("not_interested",):
        upd["timeline"] = timeline({**lead, **upd}, "Won't contact again", how)
    lead.update(upd)
    s.put("leads", lead)
    emp.emit("leads", how, "done", f"{text} ({lead.get('name')})", {"lead": lid}, actor="owner")
    emp.M.touch(emp.bid)
    return lead


async def script(emp, kind: str) -> dict:
    """A short call / walk-in script for one kind of business, cached per kind."""
    from . import llm
    kind = (kind or "business").strip().lower()[:40]
    prof = emp.s.business().get("profile") or {}
    cache = prof.get("call_scripts") or {}
    if cache.get(kind):
        return cache[kind]
    b = emp.s.business()
    plan = b.get("plan") or {}
    snd = ((b.get("settings") or {}).get("sender") or {}).get("name") or ""
    emp.bind_model()
    res = await llm.json_call(
        f"Business: {b.get('name')} — {b.get('tagline')}\nOffer: {plan.get('offer')}\nPricing: {plan.get('pricing')}\n"
        f"Caller's name: {snd or '(owner)'}\nWho they're contacting: a {kind}.\n\n"
        "Write a short, friendly, honest script for (a) a phone call and (b) walking in. Under 90 words each. "
        "Ask for the person who decides, say plainly who you are and what you offer with one concrete benefit for a "
        f"{kind}, ask one question, and offer to leave details. No made-up claims, customers, discounts or deadlines. "
        "Then list 3 likely objections with a one-line honest answer each.\n"
        'JSON: {"call": "...", "visit": "...", "objections": [{"q": "...", "a": "..."}]}', max_tokens=1200)
    out = {"call": str((res or {}).get("call") or "")[:900], "visit": str((res or {}).get("visit") or "")[:900],
           "objections": [o for o in (res or {}).get("objections") or [] if isinstance(o, dict)][:4]}
    if out["call"]:
        cache[kind] = out
        emp.s.patch_business(profile={**(emp.s.business().get("profile") or {}), "call_scripts": cache})
    return out
