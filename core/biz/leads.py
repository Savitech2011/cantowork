"""Leads: making each one real and checkable.

  enrich(store, lead_id)   plain code, no model, a few seconds:
      • finds the lead's own website (their URL, or the source page when it's
        their site — never a directory like Yelp or LinkedIn)
      • reads the home page plus contact / about / team pages
      • collects published emails (preferring their own domain), phone,
        social profiles, a description and named people, each fact with the
        page it came from
      • an address printed on their site becomes "published"; a domain that
        can't receive mail is flagged
      • records what it did on the lead's timeline
  to_csv(leads) / parse_csv(text)   export and import
"""
from __future__ import annotations

import asyncio
import csv
import io
import re
import time
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from core.prospecting.discover import JUNK_HOSTS, normalize_domain
from core.prospecting.siteread import CONTACT_WORDS, PHONE_RE, _clean_emails, _fetch, _links, detect_people
from utils.logger import get_logger

log = get_logger("biz.leads")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
SOCIAL = {"linkedin.com": "LinkedIn", "facebook.com": "Facebook", "instagram.com": "Instagram", "x.com": "X", "twitter.com": "X",
          "tiktok.com": "TikTok", "youtube.com": "YouTube"}
GENERIC_LOCAL = re.compile(r"^(info|hello|contact|enquiries|enquiry|office|admin|sales|support|team|mail|bookings?|reception)$")


# search engines and search APIs: where Canto found a lead, never the lead's own site
SEARCH_HOSTS = re.compile(r"(tavily\.com|duckduckgo|bing\.com|google\.|serpapi|serper\.dev|exa\.ai|brave\.com|search\.yahoo|"
                          r"startpage|ecosia|perplexity|firecrawl|jina\.ai|reddit\.com|quora\.com|indeed\.|glassdoor|"
                          r"companieshouse|endole|yell\.|checkatrade|trustpilot|nhs\.uk/services)", re.I)
FREE_MAIL = re.compile(r"(gmail|googlemail|outlook|hotmail|live|yahoo|icloud|aol|proton|gmx|mail)\.", re.I)
GENERIC_WORDS = {"the", "and", "ltd", "limited", "llc", "inc", "group", "team", "office", "branch", "manchester", "london", "uk",
                 "nhs", "staff", "services", "service", "company", "co", "care", "health", "healthcare", "support", "trust",
                 "foundation", "wellbeing", "recruitment", "agency", "jobs", "charity"}


def _ok_host(d: str) -> bool:
    return bool(d) and "." in d and not JUNK_HOSTS.search(d) and not SEARCH_HOSTS.search(d)


BUILDERS = re.compile(r"\.(squarespace|wixsite|wordpress|webflow|godaddysites|square\.site|carrd|weebly|business\.site|myshopify)\.", re.I)
DIRECTORY_HOSTS = re.compile(r"(bbb\.org|checkatrade|trustpilot|cylex|192\.com|thomsonlocal|scoot\.co|freeindex|hotfrog|"
                             r"companieshouse|company-information|opencorporates|endole|find-and-update|bizdb|misterwhat|"
                             r"restaurantguru|squaremeal|timeout\.com|visitbristol|wanderlog|happycow|ubereats|menulog|"
                             r"wikipedia|reddit|bristol247|bristolpost|manchestereveningnews|tavily|mapquest|birdeye|euansguide|curatedlocale|"
                             r"tracxn|rocketreach|zoominfo|crunchbase|indeed\.|glassdoor|dnb\.com|apollo\.io|cybo\.com|"
                             r"wheree|placedigger|nicelocal|top-rated\.online|waze\.com|uk\.linkedin)", re.I)


def _town(lead: dict) -> str:
    loc = (lead.get("location") or "").split(",")[0].strip()
    return loc if len(loc) > 2 else ""


def _names_them(name: str, domain: str, text: str) -> bool:
    """Stricter than looks_like_theirs: the whole name is on the page (or every distinctive word of it
    is in the domain), so 'Clifton Flowers' doesn't match another florist that mentions flowers."""
    norm = lambda t: " ".join(re.findall(r"[a-z0-9]+", (t or "").lower().replace("&", " and ").replace("'", "")))
    n, page = norm(name), norm(text[:80000])
    words = [w for w in n.split() if len(w) > 2 and w not in GENERIC_WORDS]
    label = re.sub(r"[^a-z0-9]", "", domain.lower().split(".")[0] if not domain.lower().startswith("www.") else domain.lower().split(".")[1])
    if len(words) <= 1:
        # a one-word name ("The Grill", "Fed") is too common to trust on page text: the address must start with it
        return bool(words) and label.startswith(words[0])
    if f" {n} " in f" {page} ":
        return True
    return all(w in label for w in words)


def main_area(s) -> str:
    """The business's main town, from its leads (the most common location's last place name)."""
    from collections import Counter
    towns = Counter()
    for l in s.all("leads", 2000):
        parts = [p.strip() for p in (l.get("location") or "").split(",") if p.strip() and p.strip().upper() not in ("UK", "USA", "US")]
        if parts:
            towns[parts[-1]] += 1
    return towns.most_common(1)[0][0] if towns else ""


async def find_site(lead: dict, search, area: str = "") -> tuple[str, list[str]]:
    """Their own website via one web search: '"Name" place, area'. A result counts only if its page shows
    the full name and the place, so a same-named business elsewhere isn't picked."""
    clean = lambda t: re.sub(r"\s*[\(\[].*?[\)\]]\s*", " ", t or "").strip()      # "Fed (Gloucester Road)" → "Fed"
    names = [n for n in dict.fromkeys([clean(lead.get("name")), clean(lead.get("company"))]) if n]
    name = min(names, key=len) if names else ""
    loc = (lead.get("location") or "").strip()
    town = _town(lead)
    if not name or not town:
        return "", []
    where = loc if not area or area.lower() in loc.lower() else f"{loc}, {area}"
    try:
        res = await search(f'"{name}" {where}')
    except Exception as e:
        log.info("[BIZ] site search failed for %s: %s", name, e)
        return "", []
    cands = []
    for u in re.findall(r"https?://[^\s)\]>\"'<]+", res or ""):
        d = normalize_domain(u)
        sub = d.count(".") >= 2 and not re.search(r"\.(co|org|ac|gov|net|com)\.[a-z]{2}$", d) and not BUILDERS.search(d)
        if _ok_host(d) and not DIRECTORY_HOSTS.search(d) and not sub and d not in cands:
            cands.append(d)
    async with httpx.AsyncClient(timeout=10, follow_redirects=True, headers=UA) as c:
        # a specific street/neighbourhood must match (two cafés can share a name in one city); the city alone only
        # counts when it's all we know about where the lead is
        places = [town.lower()] if town and area and town.lower() != area.lower() else [p.lower() for p in (town, area) if p]
        for d in cands[:4]:
            _, url, html, _ = await _fetch(c, f"https://{d}")
            text = BeautifulSoup(html or "", "html.parser").get_text(" ", strip=True)
            if len(text) < 200:          # a page built by JavaScript: use what the search engine read from it
                text = _section(res, d)
                if not any(_names_them(n, d, "") for n in names):     # weaker evidence: the name must be in the address too
                    continue
            if not text or not any(_names_them(n, d, text) for n in names):
                continue
            seen = _their_emails(names, d, _section(res, d))
            if any(p in text.lower() for p in places):
                return f"https://{d}", seen
            for path in ("/contact", "/contact-us", "/find-us", "/about"):    # the town is often only on the contact page
                _, _, h2, _ = await _fetch(c, f"https://{d}{path}")
                if h2 and any(p in BeautifulSoup(h2, "html.parser").get_text(" ", strip=True).lower() for p in places):
                    return f"https://{d}", seen
    return "", []


def _section(res: str, domain: str) -> str:
    """The one search result whose link is on `domain` (results are '1. Title / Link: … / Content: …')."""
    parts = re.split(r"\n(?=\d{1,2}\.\s)", res or "")
    for p in parts:
        link = re.search(r"Link:\s*(\S+)", p)
        if link and normalize_domain(link.group(1)) == domain:
            return p[:4000]
    return ""


def _their_emails(names: list[str], domain: str, text: str) -> list[str]:
    """Emails in the search engine's copy of their page that are clearly theirs: on their own domain,
    or a free-mail address named after the business (theolddairycafe@outlook.com)."""
    base = re.sub(r"^www\.", "", domain.lower())
    out = []
    for e in dict.fromkeys(x.lower().strip(".") for x in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text or "")):
        local, host = e.split("@", 1)
        if host == base or host.endswith("." + base):
            out.append(e)
        elif FREE_MAIL.search(host) and any(_names_them(n, re.sub(r"[^a-z0-9]", "", local), "") for n in names):
            out.append(e)
    return out[:3]


def website_of(lead: dict) -> str:
    d = normalize_domain(lead.get("website") or "")
    if _ok_host(d):
        return f"https://{d}"
    src = normalize_domain(lead.get("source_url") or "")
    em = (lead.get("email") or "").split("@")[-1].lower()
    em_ok = em and "." in em and not FREE_MAIL.search(em)
    if _ok_host(src):
        return f"https://{src}"
    if em_ok and _ok_host(em):
        return f"https://{em}"
    return ""


def looks_like_theirs(lead: dict, domain: str, text: str) -> bool:
    """Does this site plausibly belong to the lead? Its name (minus generic words) must show up on it or in the domain."""
    words = [w for w in re.findall(r"[a-z0-9]+", f"{lead.get('company') or ''} {lead.get('name') or ''}".lower())
             if len(w) > 2 and w not in GENERIC_WORDS]
    if not words:
        return True
    hay = (text[:60000] + " " + domain.replace("-", " ").replace(".", " ")).lower()
    return any(w in hay or w in domain.replace("-", "") for w in words)


def timeline(lead: dict, text: str, kind: str = "note") -> list:
    tl = (lead.get("timeline") or [])[-60:]
    tl.append({"ts": time.time(), "kind": kind, "text": text[:300]})
    return tl


def _norm_name(n: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", " ", (n or "").lower())
    drop = {"ltd", "limited", "the", "uk", "co", "inc", "llc", "plc", "group", "branch", "office"}
    return " ".join(w for w in n.split() if w not in drop)


def _domain(u: str) -> str:
    return re.sub(r"^www\.", "", re.sub(r"^https?://", "", (u or "").lower()).split("/")[0])


def duplicate_of(s, lead: dict) -> dict | None:
    """Another lead for the same business: same email, or same company name on the same website."""
    email = (lead.get("email") or "").lower()
    dom = _domain(lead.get("website") or lead.get("source_url") or "")
    name = _norm_name(lead.get("company") or lead.get("name"))
    for other in s.all("leads", 2000):
        if other["id"] == lead.get("id"):
            continue
        if email and email == (other.get("email") or "").lower():
            return other
        if lead.get("pid") and lead.get("pid") == other.get("pid"):
            return other
        if (lead.get("lat") and other.get("lat") and name and name == _norm_name(other.get("company") or other.get("name"))
                and abs(float(lead["lat"]) - float(other["lat"])) < 0.0015 and abs(float(lead["lon"]) - float(other["lon"])) < 0.0025):
            return other                    # same name within ~150 m: the same shop
        odom = _domain(other.get("website") or other.get("source_url") or "")
        if dom and dom == odom and name and name == _norm_name(other.get("company") or other.get("name")):
            return other
    return None


async def enrich(s, lead_id: str, search=None, area: str = "") -> dict:
    lead = s.get("leads", lead_id)
    if not lead:
        raise RuntimeError("Lead not found")
    site = website_of(lead)
    if not site and search and not lead.get("site_searched"):
        lead["site_searched"] = time.time()
        site, seen = await find_site(lead, search, area)
        if site:
            lead["website"] = site
            lead["timeline"] = timeline(lead, f"Found their website by searching the web: {normalize_domain(site)}", "check")
            if seen and lead.get("email_conf") not in ("published", "verified", "provided"):
                lead.update(email=seen[0], email_conf="published", email_src=site)
                lead["timeline"] = timeline(lead, f"{seen[0]} is printed on their website", "check")
        s.put("leads", lead)
    if not site:
        lead["timeline"] = timeline(lead, "Couldn't check: no website for this lead yet", "check")
        lead["checked"] = time.time()
        s.put("leads", lead)
        return lead
    domain = normalize_domain(site)
    facts = {(f.get("k"), f.get("v")): f for f in lead.get("facts") or []}

    def fact(k, v, src):
        if v and (k, v) not in facts:
            facts[(k, v)] = {"k": k, "v": str(v)[:200], "src": src}

    texts: list[tuple[str, str]] = []
    async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers=UA) as c:
        st, url, html, _ = await _fetch(c, site)
        if not html:
            st, url, html, _ = await _fetch(c, f"https://www.{domain}")
        if not html:
            lead["timeline"] = timeline(lead, f"Couldn't open {domain} (HTTP {st or 'no answer'})", "check")
            lead["checked"] = time.time()
            s.put("leads", lead)
            return lead
        soup = BeautifulSoup(html, "html.parser")
        if not looks_like_theirs(lead, domain, soup.get_text(" ", strip=True)):
            lead["timeline"] = timeline(lead, f"{domain} doesn't look like {lead.get('company') or lead.get('name')}'s site, so nothing from it was used", "check")
            lead["checked"] = time.time()
            s.put("leads", lead)
            return lead
        texts.append((url, html))
        cands = []
        for href, label in _links(soup, url, domain):
            if any(w in href.lower() or w in label for w in CONTACT_WORDS) and href not in cands and href.rstrip("/") != url.rstrip("/"):
                cands.append(href)
        results = await asyncio.gather(*(_fetch(c, u) for u in cands[:4]))
        texts += [(u2, h2) for (_, u2, h2, _) in results if h2]

    emails, phones, people = [], [], []
    for u, h in texts:
        sp = BeautifulSoup(h, "html.parser")
        for a in sp.find_all("a", href=True):
            href = a["href"]
            if href.lower().startswith("mailto:"):
                e = href[7:].split("?")[0].strip().lower()
                if e and e not in [x for x, _ in emails]:
                    emails.append((e, u))
            host = (urlparse(urljoin(u, href)).hostname or "").lower().removeprefix("www.")
            for dom, name in SOCIAL.items():
                if host == dom or host.endswith("." + dom):
                    path = urlparse(href).path.strip("/")
                    if path and not re.match(r"^(sharer|share|intent|plugins|dialog|authwall|profile\.php|login|signup|pg/.+/reviews)", path):
                        fact(name, urljoin(u, href).split("?")[0], u)
            if href.lower().startswith("tel:"):
                ph = re.sub(r"[^\d+]", "", href[4:])
                if 8 <= len(ph) <= 16 and ph not in [p for p, _ in phones]:
                    phones.append((ph, u))
        text = sp.get_text(" ", strip=True)
        for e in _clean_emails(text, domain):
            if e not in [x for x, _ in emails]:
                emails.append((e, u))
        if not phones:
            for m in PHONE_RE.findall(text)[:2]:
                ph = re.sub(r"[^\d+]", "", m)
                if 9 <= len(ph) <= 15:
                    phones.append((ph, u))
        for p in detect_people(sp):
            if re.search(r"^(visit|contact|meet|about|our|read|view|find|join|call|email|book|learn|see|register|sign|apply|log|start|get|click|shop|order)\b|\b(home|senior|now|page|us)$", p["full_name"], re.I):
                continue
            if p["full_name"] not in [x["full_name"] for x in people]:
                people.append({**p, "src": u})
        if u == texts[0][0]:
            title = (sp.title.get_text(strip=True) if sp.title else "")[:120]
            desc = sp.find("meta", attrs={"name": re.compile("^description$", re.I)})
            fact("Website", texts[0][0], u)
            if desc and desc.get("content"):
                fact("About", desc["content"].strip()[:200], u)
            elif title:
                fact("About", title, u)

    own = [(e, u) for e, u in emails if e.endswith("@" + domain) or e.split("@")[-1].endswith("." + domain)]
    best = list(own or emails)
    # Chains print one inbox per branch (bedford@, leeds@…): pick the one for THIS lead's town or name,
    # else a general inbox — never another branch's address.
    mine = [w for w in re.findall(r"[a-z]+", f"{lead.get('location') or ''} {lead.get('name') or ''}".lower()) if len(w) > 3 and w not in GENERIC_WORDS - {"manchester", "london"}]
    def rank(x):
        local = re.sub(r"[^a-z]", "", x[0].split("@")[0].lower())
        if any(w in local for w in mine):
            return 0
        if GENERIC_LOCAL.match(x[0].split("@")[0]):
            return 1
        return 2
    best.sort(key=rank)
    branchy = len(own) >= 3 and sum(1 for x in own if rank(x) == 2) >= 2
    if best and branchy and rank(best[0]) == 2:
        best = []                      # only other branches' inboxes: better no address than the wrong gym's
    changes = []
    cur, conf = (lead.get("email") or "").lower(), lead.get("email_conf") or "unknown"
    found = {e for e, _ in emails}
    if cur and cur in found and conf not in ("published", "verified", "provided"):
        lead["email_conf"], lead["email_src"] = "published", next(u for e, u in emails if e == cur)
        changes.append(f"confirmed {cur} is printed on their site")
    elif best and (not cur or conf in ("pattern", "unknown", "accept_all")):
        e, u = best[0]
        if cur and cur != e:
            changes.append(f"replaced the guessed {cur} with {e}, printed on their site")
        else:
            changes.append(f"found {e} on their site")
        lead.update(email=e, email_conf="published", email_src=u)
    for e, u in emails[:5]:
        fact("Email", e, u)
    for ph, u in phones[:2]:
        fact("Phone", ph, u)
    if phones and not lead.get("phone"):
        lead["phone"] = phones[0][0]
    for p in people[:5]:
        fact("Person", f"{p['full_name']} — {p['role']}", p["src"])

    from core.prospecting.contacts import mail_host
    if lead.get("email"):
        mh = await mail_host(lead["email"].split("@")[-1])
        if mh == "none":
            lead["email_conf"] = "no_mx"
            changes.append(f"{lead['email'].split('@')[-1]} can't receive email (no mail server)")
    lead["facts"] = list(facts.values())[:30]
    lead["website"] = lead.get("website") or texts[0][0]
    lead["checked"] = time.time()
    if lead.get("stage") == "new":
        lead["stage"] = "researched"
    pages = len(texts)
    lead["timeline"] = timeline(lead, f"Checked {domain} ({pages} page{'s' if pages != 1 else ''})" + (": " + "; ".join(changes) if changes else
                                ": no published email" if not lead.get("email") else ""), "check")
    twin = duplicate_of(s, lead)
    if twin and lead.get("stage") in ("new", "researched") and not lead.get("thread_id"):
        s.drop("leads", lead["id"])                # the same business is already a lead: keep the older one
        twin["timeline"] = timeline(twin, f"Merged a duplicate lead ({lead.get('name')})", "check")
        s.put("leads", twin)
        return twin
    s.put("leads", lead)
    return lead


SEARCHES_PER_CHECK = 15


async def enrich_many(s, ids: list[str], concurrency: int = 4, search=None) -> int:
    """Check each lead on its own site. With `search`, leads with no known site get one web search
    (good-fit leads first, at most SEARCHES_PER_CHECK per call, never twice for the same lead)."""
    sem = asyncio.Semaphore(concurrency)
    done = 0
    allow = set()
    if search:
        need = [s.get("leads", i) or {} for i in ids]
        need = [l for l in need if l and not website_of(l) and not l.get("site_searched") and int(l.get("fit") or 0) >= 50]
        need.sort(key=lambda l: -int(l.get("fit") or 0))
        allow = {l["id"] for l in need[:SEARCHES_PER_CHECK]}
    area = main_area(s) if allow else ""

    async def one(i):
        nonlocal done
        async with sem:
            try:
                await enrich(s, i, search=search if i in allow else None, area=area)
                done += 1
            except Exception as e:
                log.info("[BIZ] lead check failed for %s: %s", i, e)
    await asyncio.gather(*(one(i) for i in ids))
    return done


COLS = ["name", "company", "role", "email", "email_conf", "phone", "website", "location", "stage", "fit", "fit_why", "source", "source_url", "notes"]


def to_csv(leads: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLS, extrasaction="ignore")
    w.writeheader()
    for l in leads:
        row = dict(l)
        row["phone"] = l.get("phone") or next((f["v"] for f in l.get("facts") or [] if f.get("k") == "Phone"), "")
        w.writerow({k: row.get(k, "") for k in COLS})
    return buf.getvalue()


def parse_csv(text: str) -> list[dict]:
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except Exception:
        dialect = csv.excel
    out = []
    for r in list(csv.DictReader(io.StringIO(text), dialect=dialect))[:2000]:
        low = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items() if k}
        g = lambda *ks: next((low[k] for k in ks if low.get(k)), "")
        name = g("name", "full name", "contact", "contact name") or " ".join(x for x in (g("first name", "first"), g("last name", "last")) if x)
        company = g("company", "business", "organisation", "organization", "account")
        if not (name or company):
            continue
        out.append({"name": name or company, "company": company or name, "role": g("title", "role", "job title", "position"),
                    "email": g("email", "e-mail", "email address").lower(), "phone": g("phone", "telephone", "mobile"),
                    "website": g("website", "url", "site", "domain"), "location": g("city", "location", "town", "address"),
                    "notes": g("notes", "note", "comments")})
    return out
