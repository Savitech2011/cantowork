"""
Canto Prospector — finding businesses.

Free and key-less: places come from OpenStreetMap (Nominatim to locate the
area, Overpass to list businesses inside it). OSM is strongest for businesses
with premises (shops, clinics, restaurants, gyms, salons, offices) and thin
for trades that work from a van, so results report that honestly. Leads found
any other way (web search, a list the user pasted, a CSV) go in through
`import_companies`, so every lead lives in the same pipeline.
"""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import urlparse

import httpx

from core.prospecting import store
from utils.logger import get_logger

log = get_logger(__name__)

UA = {"User-Agent": "CantoWork-Prospector/1.0 (desktop assistant)", "Accept-Language": "en"}
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter")

_last_nominatim = [0.0]

# Plain-language business type → OpenStreetMap tag filters.
TYPE_TAGS: dict[str, list[tuple[str, str]]] = {
    "dentist": [("amenity", "dentist"), ("healthcare", "dentist")],
    "dental": [("amenity", "dentist"), ("healthcare", "dentist")],
    "clinic": [("amenity", "clinic"), ("healthcare", "clinic")],
    "doctor": [("amenity", "doctors")],
    "physio": [("healthcare", "physiotherapist")],
    "chiropractor": [("healthcare", "chiropractor")],
    "vet": [("amenity", "veterinary")],
    "pharmacy": [("amenity", "pharmacy")],
    "optician": [("shop", "optician")],
    "restaurant": [("amenity", "restaurant")],
    "cafe": [("amenity", "cafe")],
    "coffee": [("amenity", "cafe")],
    "bar": [("amenity", "bar"), ("amenity", "pub")],
    "bakery": [("shop", "bakery")],
    "hotel": [("tourism", "hotel"), ("tourism", "guest_house")],
    "gym": [("leisure", "fitness_centre")],
    "fitness": [("leisure", "fitness_centre")],
    "yoga": [("leisure", "fitness_centre"), ("sport", "yoga")],
    "salon": [("shop", "hairdresser"), ("shop", "beauty")],
    "hairdresser": [("shop", "hairdresser")],
    "barber": [("shop", "hairdresser")],
    "beauty": [("shop", "beauty")],
    "spa": [("leisure", "spa"), ("shop", "massage")],
    "lawyer": [("office", "lawyer")],
    "law firm": [("office", "lawyer")],
    "accountant": [("office", "accountant"), ("office", "tax_advisor")],
    "accounting": [("office", "accountant")],
    "real estate": [("office", "estate_agent")],
    "estate agent": [("office", "estate_agent")],
    "insurance": [("office", "insurance")],
    "architect": [("office", "architect")],
    "marketing agency": [("office", "advertising_agency")],
    "agency": [("office", "advertising_agency"), ("office", "company")],
    "it company": [("office", "it")],
    "software": [("office", "it"), ("office", "company")],
    "consultant": [("office", "consulting")],
    "plumber": [("craft", "plumber")],
    "electrician": [("craft", "electrician")],
    "roofer": [("craft", "roofer")],
    "carpenter": [("craft", "carpenter")],
    "builder": [("craft", "builder"), ("office", "construction_company")],
    "construction": [("office", "construction_company"), ("craft", "builder")],
    "hvac": [("craft", "hvac")],
    "painter": [("craft", "painter")],
    "landscaping": [("craft", "gardener"), ("shop", "garden_centre")],
    "car repair": [("shop", "car_repair")],
    "mechanic": [("shop", "car_repair")],
    "car dealer": [("shop", "car")],
    "florist": [("shop", "florist")],
    "jeweller": [("shop", "jewelry")],
    "jewelry": [("shop", "jewelry")],
    "clothing": [("shop", "clothes")],
    "boutique": [("shop", "boutique"), ("shop", "clothes")],
    "furniture": [("shop", "furniture")],
    "pet shop": [("shop", "pet")],
    "school": [("amenity", "school")],
    "tutoring": [("amenity", "prep_school"), ("office", "educational_institution")],
    "driving school": [("amenity", "driving_school")],
    "childcare": [("amenity", "childcare"), ("amenity", "kindergarten")],
    "photographer": [("craft", "photographer"), ("shop", "photo")],
    "printing": [("craft", "printer"), ("shop", "copyshop")],
    "travel agency": [("shop", "travel_agency")],
    "supermarket": [("shop", "supermarket")],
    "shop": [("shop", "*")],
    "retail": [("shop", "*")],
    "office": [("office", "*")],
}

# Sites that are directories, platforms or institutions — never "the company's website".
JUNK_HOSTS = re.compile(
    r"(yelp|tripadvisor|linkedin|facebook|tiktok|instagram|youtube|pinterest|twitter|x\.com|"
    r"wikipedia|wikidata|google\.|goo\.gl|maps\.app|bing\.|yellowpages|yell\.com|foursquare|"
    r"booking\.com|airbnb|opentable|ubereats|doordash|deliveroo|justeat|grubhub|zomato|"
    r"wix\.com$|linktr\.ee|bit\.ly|\.gov\b|\.gov\.|\.edu\b|\.ac\.)", re.I)


def normalize_domain(url_or_domain: str) -> str:
    s = (url_or_domain or "").strip()
    if not s:
        return ""
    if "://" not in s:
        s = "http://" + s
    host = (urlparse(s).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def usable_domain(domain: str) -> bool:
    return bool(domain) and "." in domain and not JUNK_HOSTS.search(domain)


def tags_for(business_type: str) -> list[tuple[str, str]]:
    t = (business_type or "").lower().strip()
    if t in TYPE_TAGS:
        return TYPE_TAGS[t]
    for key in sorted(TYPE_TAGS, key=len, reverse=True):
        if key in t or (t and t.rstrip("s") == key):
            return TYPE_TAGS[key]
    return []


async def _geocode(client: httpx.AsyncClient, place: str) -> dict | None:
    wait = 1.1 - (time.time() - _last_nominatim[0])
    if wait > 0:
        await asyncio.sleep(wait)
    _last_nominatim[0] = time.time()
    r = await client.get(NOMINATIM, params={"q": place, "format": "json", "limit": 1}, headers=UA)
    r.raise_for_status()
    hits = r.json()
    if not hits:
        return None
    h = hits[0]
    s, n, w, e = (float(v) for v in h["boundingbox"])
    return {"name": h.get("display_name", place), "lat": float(h["lat"]), "lon": float(h["lon"]),
            "bbox": (s, w, n, e)}


def _overpass_query(business_type: str, area: dict, radius_m: int, limit: int) -> str:
    tags = tags_for(business_type)
    lat, lon = area["lat"], area["lon"]
    around = f"(around:{int(radius_m)},{lat},{lon})"
    parts = []
    for k, v in tags:
        sel = f'["{k}"]' if v == "*" else f'["{k}"="{v}"]'
        parts.append(f'nwr{sel}["name"]{around};')
    if not tags:
        # Unknown type: look for it in names and descriptive tags.
        term = re.sub(r'["\\]', "", business_type)[:60]
        parts.append(f'nwr["name"~"{term}",i]{around};')
        parts.append(f'nwr["description"~"{term}",i]["name"]{around};')
        parts.append(f'nwr["cuisine"~"{term}",i]["name"]{around};')
    return f"[out:json][timeout:60];({''.join(parts)});out center tags {int(limit) * 3};"


async def _ask_overpass(client: httpx.AsyncClient, query: str) -> tuple[dict | None, str]:
    """The public Overpass servers are often busy, so ask them all at once and
    keep the first good answer."""
    async def one(url):
        r = await client.post(url, data={"data": query}, headers=UA, timeout=90)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}")
        return r.json()

    tasks = [asyncio.create_task(one(u)) for u in OVERPASS]
    last_err = ""
    try:
        for fut in asyncio.as_completed(tasks):
            try:
                return await fut, ""
            except Exception as e:
                last_err = str(e)[:120] or type(e).__name__
    finally:
        for t in tasks:
            t.cancel()
    return None, last_err


def _to_company(el: dict, business_type: str, area_name: str) -> dict | None:
    t = el.get("tags") or {}
    name = (t.get("name") or "").strip()
    if not name:
        return None
    site = t.get("website") or t.get("contact:website") or t.get("url") or ""
    domain = normalize_domain(site)
    if domain and not usable_domain(domain):
        domain, site = "", ""
    lat = el.get("lat") or (el.get("center") or {}).get("lat")
    lon = el.get("lon") or (el.get("center") or {}).get("lon")
    addr = " ".join(p for p in (t.get("addr:housenumber"), t.get("addr:street")) if p)
    category = next((f"{k}={t[k]}" for k in ("shop", "amenity", "office", "craft", "healthcare", "leisure", "tourism")
                     if k in t), business_type)
    return {
        "name": name, "domain": domain, "website": site if site.startswith("http") else (f"https://{domain}" if domain else ""),
        "phone": t.get("phone") or t.get("contact:phone") or "",
        "email_public": t.get("email") or t.get("contact:email") or "",
        "category": category, "address": addr,
        "city": t.get("addr:city") or area_name.split(",")[0], "country": t.get("addr:country") or "",
        "lat": lat, "lon": lon, "source": "openstreetmap",
        "socials": {k.split(":")[-1]: t[k] for k in ("contact:facebook", "contact:instagram", "contact:linkedin") if k in t},
        "opening_hours": t.get("opening_hours", ""),
    }


async def discover(business_type: str, location: str, radius_km: float = 10, limit: int = 40) -> dict:
    """Find businesses of `business_type` around `location` and add them to the pipeline."""
    limit = max(1, min(int(limit or 40), 200))
    radius_m = int(max(0.5, min(float(radius_km or 10), 50)) * 1000)
    async with httpx.AsyncClient(timeout=70, follow_redirects=True) as client:
        area = await _geocode(client, location)
        if not area:
            return {"ok": False, "error": f"Couldn't find the place '{location}'. Try a city and country."}
        query = _overpass_query(business_type, area, radius_m, limit)
        data, last_err = await _ask_overpass(client, query)
        if data is None:
            return {"ok": False, "error": f"The OpenStreetMap search service didn't answer ({last_err}). Try again shortly."}

    found, added, with_site = [], 0, 0
    seen = set()
    for el in data.get("elements", []):
        c = _to_company(el, business_type, area["name"])
        if not c:
            continue
        key = c["domain"] or (c["name"].lower() + "|" + (c["city"] or "").lower())
        if key in seen:
            continue
        seen.add(key)
        cid, created = store.upsert_company(c)
        added += int(created)
        with_site += int(bool(c["domain"]))
        store.add_fact(cid, "found_via", f"OpenStreetMap: {business_type} near {location}", 1.0)
        if not c["domain"]:
            store.add_fact(cid, "no_website", "no website listed on the map", 0.6)
        if c["email_public"]:
            store.upsert_contact(cid, {"email": c["email_public"], "reach": "published",
                                       "reach_note": "listed publicly on OpenStreetMap", "role": "general inbox"})
        if c["phone"]:
            store.add_fact(cid, "phone_listed", c["phone"], 1.0)
        for net, handle in c["socials"].items():
            store.add_fact(cid, f"social_{net}", handle, 1.0)
        if c["opening_hours"]:
            store.add_fact(cid, "opening_hours", c["opening_hours"], 1.0)
        found.append({"id": cid, "name": c["name"], "domain": c["domain"], "city": c["city"], "category": c["category"]})
        if len(found) >= limit:
            break

    store.log_event("discover", {"type": business_type, "location": location, "found": len(found), "new": added})
    note = ""
    if len(found) < 5:
        note = ("OpenStreetMap only lists businesses with premises, so coverage for this type/area is thin. "
                "Search the web for more and add them with prospector action='import'.")
    return {"ok": True, "area": area["name"], "found": len(found), "new": added, "with_website": with_site,
            "companies": found, "note": note}


def import_companies(items: list[dict], source: str = "manual") -> dict:
    """Add leads found elsewhere. Each item: name (required), website/domain, city, category, phone, email, notes."""
    added, merged, skipped = 0, 0, []
    ids = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        name = (it.get("name") or it.get("company") or "").strip()
        site = it.get("website") or it.get("url") or it.get("domain") or ""
        domain = normalize_domain(site)
        if domain and not usable_domain(domain):
            domain = ""
        if not name and domain:
            name = domain.split(".")[0].replace("-", " ").title()
        if not name:
            skipped.append(it)
            continue
        cid, created = store.upsert_company({
            "name": name, "domain": domain, "website": f"https://{domain}" if domain else "",
            "phone": it.get("phone", ""), "category": it.get("category") or it.get("industry") or "",
            "address": it.get("address", ""), "city": it.get("city") or it.get("location") or "",
            "country": it.get("country", ""), "source": it.get("source") or source})
        if it.get("notes"):
            store.x("UPDATE companies SET notes=? WHERE id=?", (str(it["notes"])[:1000], cid))
        if it.get("email"):
            store.upsert_contact(cid, {"email": it["email"], "full_name": it.get("contact_name", ""),
                                       "role": it.get("role", ""), "reach": "published" if it.get("email_public", True) else "unknown",
                                       "reach_note": f"provided via {source}"})
        store.add_fact(cid, "found_via", source, 1.0)
        ids.append(cid)
        added += int(created)
        merged += int(not created)
    store.log_event("import", {"source": source, "added": added, "merged": merged})
    return {"ok": True, "added": added, "merged": merged, "skipped": len(skipped), "ids": ids}
