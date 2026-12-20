"""
Canto Prospector — reading a company's website.

A handful of plain HTTP requests per company (home page, a contact/about/team
page if one is linked, robots.txt and the sitemap), then pattern checks over
the HTML. No browser and no model calls, so it is fast and free. Every fact
records the page it came from, and anything uncertain carries a confidence
below 1 so the writer knows not to state it as certain.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from urllib.parse import urljoin, urlparse

import httpx
from utils.lazy import lazy_module

_bs4 = lazy_module("bs4")          # ~0.3 s to import; only needed when a site is read


def BeautifulSoup(*a, **k):
    return _bs4.BeautifulSoup(*a, **k)

from core.prospecting import store
from utils.logger import get_logger

log = get_logger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CantoWork-Prospector/1.0",
      "Accept": "text/html,application/xhtml+xml,*/*;q=0.8", "Accept-Language": "en"}

# What each fact means, for people and for the fit scorer. Kinds not listed
# here are still stored; these are the ones the scorer and playbook know.
FACT_GUIDE: dict[str, str] = {
    "no_website": "No website found. Strong lead for anyone selling websites or online presence.",
    "site_unreachable": "Website didn't load. Broken site = urgent problem.",
    "no_https": "Site isn't served over HTTPS. Browsers flag it as 'Not secure'.",
    "not_mobile_ready": "No mobile viewport tag. Site likely looks broken on phones.",
    "platform": "Website builder / CMS the site runs on (WordPress, Shopify, Wix…).",
    "outdated_copyright": "Footer copyright year is 2+ years old. Site probably not maintained.",
    "built_by": "Agency or freelancer credited in the footer. Who you'd be replacing.",
    "ads_google": "Google Ads tag present. They pay for customers today (budget exists).",
    "ads_meta": "Meta (Facebook/Instagram) pixel present. Spending on paid social.",
    "ads_other": "Other ad pixels (TikTok, LinkedIn, Microsoft, Pinterest).",
    "analytics": "Analytics tools installed (GA4, Plausible, Hotjar…).",
    "no_analytics": "No analytics found. They can't measure their marketing.",
    "online_booking": "Online booking/scheduling widget present.",
    "no_online_booking": "No online booking. Customers must call or email.",
    "live_chat": "Live chat / chatbot widget present.",
    "no_live_chat": "No chat widget on the site.",
    "ecommerce": "Sells online (cart / checkout found).",
    "newsletter": "Collects emails (newsletter / mailing list form).",
    "no_structured_data": "No schema.org structured data. A concrete SEO gap.",
    "no_meta_description": "Home page has no meta description. Basic SEO gap.",
    "blocks_ai_crawlers": "robots.txt blocks AI crawlers (GPTBot, ClaudeBot…).",
    "blog_last_update": "Most recent dated blog/news entry found in the sitemap.",
    "blog_stale": "Blog exists but hasn't been updated in 6+ months.",
    "page_count": "Number of URLs in the sitemap (rough size of the site).",
    "hiring": "Careers/jobs page or open roles found. Company is growing.",
    "contact_form": "Has a contact form.",
    "phone_listed": "Phone number listed.",
    "social_facebook": "Facebook page linked.", "social_instagram": "Instagram linked.",
    "social_linkedin": "LinkedIn linked.", "social_youtube": "YouTube linked.", "social_tiktok": "TikTok linked.",
    "no_social": "No social profiles linked from the site.",
    "reviews_widget": "Shows reviews/testimonials widget (Trustpilot, Google reviews…).",
    "multilingual": "Site offers several languages.",
    "slow_home_page": "Home page HTML took over 3 seconds to arrive.",
}

PLATFORMS = [
    ("WordPress", r"wp-content|wp-includes|/wp-json"),
    ("Shopify", r"cdn\.shopify\.com|Shopify\.theme"),
    ("Wix", r"static\.wixstatic\.com|wix-code|_wixCIDX"),
    ("Squarespace", r"static1\.squarespace\.com|squarespace-cdn"),
    ("Webflow", r"webflow\.(js|css)|data-wf-page"),
    ("GoDaddy Website Builder", r"img1\.wsimg\.com|godaddy-?site"),
    ("Weebly", r"weebly\.com|editmysite\.com"),
    ("Joomla", r"/media/jui/|Joomla!"),
    ("Drupal", r"Drupal\.settings|/sites/default/files"),
    ("Duda", r"irp\.cdn-website\.com|dudaone"),
    ("Framer", r"framerusercontent\.com|framer\.com/m/"),
    ("Next.js", r"/_next/static"),
    ("HubSpot CMS", r"hs-sites\.com|hubspot\.net/hub"),
    ("WooCommerce", r"woocommerce"),
    ("BigCommerce", r"bigcommerce\.com"),
    ("Magento", r"Magento_|mage/cookies"),
]
ADS = {
    "ads_google": r"googleads\.g\.doubleclick\.net|gtag\(['\"]config['\"],\s*['\"]AW-|google_conversion_id|AW-\d{6,}",
    "ads_meta": r"connect\.facebook\.net/[^\"']+/fbevents\.js|fbq\(['\"]init",
}
OTHER_ADS = {"TikTok pixel": r"analytics\.tiktok\.com", "LinkedIn Insight": r"snap\.licdn\.com|_linkedin_partner_id",
             "Microsoft Ads": r"bat\.bing\.com", "Pinterest tag": r"pintrk\("}
ANALYTICS = {"Google Analytics": r"googletagmanager\.com/gtag/js\?id=G-|google-analytics\.com|gtag\(['\"]config['\"],\s*['\"]G-",
             "Google Tag Manager": r"googletagmanager\.com/gtm\.js|GTM-[A-Z0-9]{4,}",
             "Plausible": r"plausible\.io/js", "Hotjar": r"static\.hotjar\.com", "Matomo": r"matomo\.js|piwik\.js",
             "Microsoft Clarity": r"clarity\.ms/tag", "Fathom": r"cdn\.usefathom\.com"}
BOOKING = r"calendly\.com|acuityscheduling|squareup\.com/appointments|booksy|fresha\.com|setmore|simplybook|" \
          r"vagaro|mindbodyonline|opentable|resy\.com|zocdoc|janeapp|cliniko|timely(app)?\.com|book(ing)?[-_ ]?now|" \
          r"schedule[-_ ]?(an?[-_ ])?appointment|book[-_ ]online|youcanbook\.me|tidycal|hubspot\.com/meetings"
CHAT = r"widget\.intercom\.io|js\.driftt\.com|tawk\.to|crisp\.chat|tidio|livechatinc|zopim|zendesk\.com/embeddable|" \
       r"hs-scripts\.com|olark|chatra|freshchat|messenger\.com/t/|wa\.me/|api\.whatsapp\.com"
ECOM = r"add[-_ ]to[-_ ]cart|/cart\b|checkout|woocommerce|cdn\.shopify\.com|snipcart|ecwid"
NEWSLETTER = r"mailchimp|list-manage\.com|klaviyo|convertkit|mailerlite|sendinblue|brevo|newsletter|subscribe"
REVIEWS = r"trustpilot|elfsight|birdeye|reviews\.io|yotpo|judge\.me|google[-_ ]reviews|testimonial"
AI_BOTS = ("gptbot", "claudebot", "anthropic-ai", "ccbot", "google-extended", "perplexitybot", "bytespider")

# Footer credit wording, strongest first. A wrong "built by" in an email is
# worse than none, so only explicit credits are kept.
CREDIT_STRONG = re.compile(r"(?:powered|crafted|created|made|built|developed|designed|web\s*design|site|website)"
                           r"\s*(?:and\s+\w+\s+)?by\s*[:\-]?\s*(?:<[^>]+>\s*)*([A-Z0-9][\w&.' \-]{2,40})", re.I)
SKIP_CREDITS = re.compile(r"^(the\s|our\s|us\b|we\b|theme|elementor|divi|hubspot|framer|duda|google|drupal|"
                          r"joomla|webflow|weebly|godaddy|shopify|squarespace|wix|wordpress)", re.I)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")
BAD_EMAIL_PARTS = ("example.", "domain.", "sentry", "wixpress", "@2x", ".png", ".jpg", ".gif", ".webp", ".svg",
                   "yourname", "email@", "name@", "user@", "godaddy")
PHONE_RE = re.compile(r"(?:\+|00)?\d[\d\s().\-]{7,}\d")

CONTACT_WORDS = ("contact", "about", "team", "staff", "people", "our-story", "who-we-are", "meet", "leadership")
CAREER_WORDS = ("careers", "jobs", "join-us", "work-with-us", "hiring", "vacancies")


def _clean_emails(text: str, domain: str) -> list[str]:
    out = []
    for e in EMAIL_RE.findall(text or ""):
        e = e.strip(".").lower()
        if any(b in e for b in BAD_EMAIL_PARTS) or len(e) > 80:
            continue
        if e not in out:
            out.append(e)
    # Prefer addresses on the company's own domain.
    own = [e for e in out if domain and e.endswith("@" + domain) or (domain and e.split("@")[-1].endswith("." + domain))]
    return own + [e for e in out if e not in own]


async def _fetch(client: httpx.AsyncClient, url: str) -> tuple[int, str, str, float]:
    t0 = asyncio.get_event_loop().time()
    try:
        r = await client.get(url)
        took = asyncio.get_event_loop().time() - t0
        ctype = r.headers.get("content-type", "")
        text = r.text if ("html" in ctype or "xml" in ctype or "text" in ctype or not ctype) else ""
        return r.status_code, str(r.url), text[:1_500_000], took
    except Exception:
        return 0, url, "", 0.0


def _links(soup: BeautifulSoup, base: str, domain: str) -> list[tuple[str, str]]:
    out = []
    for a in soup.find_all("a", href=True):
        href = urljoin(base, a["href"])
        host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if host == domain or host.endswith("." + domain):
            out.append((href.split("#")[0], (a.get_text(" ", strip=True) or "").lower()))
    return out


def _sitemap_dates(xml: str) -> tuple[int, dt.date | None, list[str]]:
    locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml or "", re.I)
    blog_dates = []
    for block in re.findall(r"<url>(.*?)</url>", xml or "", re.I | re.S):
        loc = re.search(r"<loc>\s*([^<\s]+)", block)
        mod = re.search(r"<lastmod>\s*(\d{4}-\d{2}-\d{2})", block)
        if loc and mod and re.search(r"/(blog|news|articles?|posts?|insights|journal)/", loc.group(1), re.I):
            try:
                blog_dates.append(dt.date.fromisoformat(mod.group(1)))
            except ValueError:
                pass
    child_maps = [u for u in locs if u.lower().endswith(".xml")]
    return len(locs), (max(blog_dates) if blog_dates else None), child_maps


def _blocked_bots(robots: str) -> list[str]:
    """AI crawlers whose robots.txt group disallows the whole site."""
    blocked, agents, in_rules = set(), [], False
    for raw in robots.lower().splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = (p.strip() for p in line.split(":", 1))
        if key == "user-agent":
            if in_rules:
                agents, in_rules = [], False
            agents.append(val)
        elif key in ("disallow", "allow"):
            in_rules = True
            if key == "disallow" and val == "/":
                blocked.update(a for a in agents if a in AI_BOTS)
    return sorted(blocked)


def detect_people(soup: BeautifulSoup) -> list[dict]:
    """Name + role pairs from team/about pages (e.g. 'Jane Smith — Owner')."""
    roles = r"(owner|founder|co-?founder|ceo|chief executive|managing director|director|principal|president|" \
            r"partner|general manager|manager|head of [a-z ]+|marketing manager|practice manager|proprietor|lead dentist|dr\.?)"
    people, seen = [], set()
    text_blocks = [t.get_text(" ", strip=True) for t in soup.find_all(["h1", "h2", "h3", "h4", "h5", "p", "li", "div", "span", "strong"])
                   if 3 < len(t.get_text(" ", strip=True)) < 120]
    name_re = re.compile(r"^(?:dr\.?\s+)?([A-Z][a-z'\-]+(?:\s+[A-Z][a-z'\-]+){1,2})\b")
    for i, block in enumerate(text_blocks):
        m = name_re.match(block)
        if not m:
            continue
        name = m.group(1)
        rest = block[m.end():] + " " + (text_blocks[i + 1] if i + 1 < len(text_blocks) else "")
        r = re.search(roles, rest[:90], re.I)
        if r and name.lower() not in seen and not re.search(r"(street|road|avenue|privacy|cookie|terms|copyright)", name, re.I):
            seen.add(name.lower())
            people.append({"full_name": name, "role": r.group(1).strip().title()})
        if len(people) >= 8:
            break
    return people


async def read_company(company_id: str) -> dict:
    co = store.q("SELECT * FROM companies WHERE id=?", (company_id,))
    if not co:
        return {"ok": False, "error": "unknown company"}
    co = co[0]
    domain = co.get("domain") or ""
    store.clear_facts(company_id)            # re-reading replaces old site facts
    store.add_fact(company_id, "found_via", co.get("source") or "pipeline", 1.0)
    facts: list[tuple] = []

    def add(kind, value="", conf=1.0, url=""):
        facts.append((kind, value, conf, url))
        store.add_fact(company_id, kind, value, conf, url)

    if not domain:
        add("no_website", "no website listed or found", 0.7)
        store.set_status(company_id, "read")
        return {"ok": True, "company": co["name"], "facts": len(facts), "people": 0, "emails": 0}

    async with httpx.AsyncClient(timeout=15, follow_redirects=True, headers=UA, verify=False) as client:
        status, final_url, html, took = await _fetch(client, f"https://{domain}/")
        if status == 0 or status >= 400:
            s2, u2, h2, t2 = await _fetch(client, f"http://{domain}/")
            if s2 and s2 < 400:
                status, final_url, html, took = s2, u2, h2, t2
        if status == 0 or status >= 400 or not html:
            add("site_unreachable", f"home page returned {status or 'no answer'}", 0.9, f"https://{domain}/")
            store.set_status(company_id, "read")
            return {"ok": True, "company": co["name"], "facts": len(facts), "people": 0, "emails": 0}

        home = final_url
        if not home.startswith("https://"):
            add("no_https", "site served over plain HTTP", 0.9, home)
        if took > 3:
            add("slow_home_page", f"{took:.1f}s to load the HTML", 0.7, home)

        soup = BeautifulSoup(html, "lxml")
        low = html.lower()

        if not soup.find("meta", attrs={"name": re.compile("viewport", re.I)}):
            add("not_mobile_ready", "no viewport meta tag", 0.7, home)
        md = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        if not md or not (md.get("content") or "").strip():
            add("no_meta_description", "", 0.9, home)
        if "schema.org" not in low and "application/ld+json" not in low:
            add("no_structured_data", "", 0.85, home)

        for name, pat in PLATFORMS:
            if re.search(pat, html, re.I):
                add("platform", name, 0.9, home)
                break
        for kind, pat in ADS.items():
            if re.search(pat, html, re.I):
                add(kind, "tag found on home page", 0.9, home)
        others = [n for n, p in OTHER_ADS.items() if re.search(p, html, re.I)]
        if others:
            add("ads_other", ", ".join(others), 0.9, home)
        tools = [n for n, p in ANALYTICS.items() if re.search(p, html, re.I)]
        add("analytics", ", ".join(tools), 0.9, home) if tools else add("no_analytics", "", 0.7, home)

        add("online_booking", "", 0.8, home) if re.search(BOOKING, low) else add("no_online_booking", "", 0.6, home)
        add("live_chat", "", 0.8, home) if re.search(CHAT, low) else add("no_live_chat", "", 0.6, home)
        if re.search(ECOM, low):
            add("ecommerce", "", 0.7, home)
        if re.search(NEWSLETTER, low):
            add("newsletter", "", 0.6, home)
        if re.search(REVIEWS, low):
            add("reviews_widget", "", 0.6, home)
        if soup.find("form") and re.search(r"(message|enquiry|inquiry|contact)", low):
            add("contact_form", "", 0.7, home)
        if len(soup.find_all("link", attrs={"hreflang": True})) > 1:
            add("multilingual", "", 0.8, home)

        # Footer copyright year.
        years = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\s*(?:\d{4}\s*[-–]\s*)?(\d{4})", html, re.I)]
        if years:
            newest = max(years)
            if newest <= dt.date.today().year - 2:
                add("outdated_copyright", str(newest), 0.75, home)

        # Agency credit in the footer (explicit wording only).
        foot = soup.find("footer")
        foot_html = str(foot) if foot else html[-12000:]
        m = CREDIT_STRONG.search(BeautifulSoup(foot_html, "lxml").get_text(" ", strip=True))
        if m:
            credit = m.group(1).strip(" .-|")
            if not SKIP_CREDITS.match(credit) and credit.lower() not in co["name"].lower():
                add("built_by", credit, 0.85, home)

        # Socials.
        nets = {"facebook": "facebook.com", "instagram": "instagram.com", "linkedin": "linkedin.com",
                "youtube": "youtube.com", "tiktok": "tiktok.com"}
        any_social = False
        for net, host in nets.items():
            a = soup.find("a", href=re.compile(host, re.I))
            if a:
                any_social = True
                add(f"social_{net}", a["href"][:200], 1.0, home)
        if not any_social:
            add("no_social", "", 0.6, home)

        emails = _clean_emails(html + " " + " ".join(a["href"] for a in soup.find_all("a", href=re.compile("^mailto:", re.I))), domain)
        phones = PHONE_RE.findall(soup.get_text(" ", strip=True))
        if phones:
            add("phone_listed", phones[0].strip(), 0.8, home)

        # Contact / team / careers pages linked from the home page.
        links = _links(soup, home, domain)
        people_pages = []
        for href, label in links:
            path = urlparse(href).path.lower()
            if any(w in path or w in label for w in CONTACT_WORDS) and href not in people_pages:
                people_pages.append(href)
        careers = next((h for h, l in links if any(w in urlparse(h).path.lower() or w in l for w in CAREER_WORDS)), "")
        if careers:
            add("hiring", "careers page linked", 0.7, careers)

        people: list[dict] = []
        for href in people_pages[:3]:
            s, u, page, _ = await _fetch(client, href)
            if s and s < 400 and page:
                psoup = BeautifulSoup(page, "lxml")
                for p in detect_people(psoup):
                    p["source_url"] = u
                    people.append(p)
                for e in _clean_emails(page, domain):
                    if e not in emails:
                        emails.append(e)

        # robots.txt + sitemap.
        origin = f"{urlparse(home).scheme}://{urlparse(home).netloc}"
        s, _, robots, _ = await _fetch(client, f"{origin}/robots.txt")
        if s == 200 and robots:
            blocked = _blocked_bots(robots)
            if blocked:
                add("blocks_ai_crawlers", ", ".join(blocked), 0.9, f"https://{domain}/robots.txt")
        sm_url = next((ln.split(":", 1)[1].strip() for ln in (robots or "").splitlines()
                       if ln.lower().startswith("sitemap:")), f"{origin}/sitemap.xml")
        s, _, sm, _ = await _fetch(client, sm_url)
        if s == 200 and sm and "<loc>" in sm.lower():
            count, last_blog, children = _sitemap_dates(sm)
            for child in children[:3]:
                s2, _, sm2, _ = await _fetch(client, child)
                if s2 == 200 and sm2:
                    c2, lb2, _ = _sitemap_dates(sm2)
                    count += c2
                    if lb2 and (not last_blog or lb2 > last_blog):
                        last_blog = lb2
                    count -= 1
            add("page_count", str(count), 0.8, sm_url)
            if last_blog:
                add("blog_last_update", last_blog.isoformat(), 0.8, sm_url)
                if (dt.date.today() - last_blog).days > 180:
                    add("blog_stale", f"last post {last_blog.isoformat()}", 0.75, sm_url)

    # Save people and addresses found on the site.
    for e in emails[:6]:
        store.upsert_contact(company_id, {"email": e, "reach": "published", "reach_note": "shown on the company website",
                                          "role": "general inbox" if e.split("@")[0] in GENERIC_BOXES else "",
                                          "source_url": home})
    for p in people:
        first, *rest = p["full_name"].split()
        store.upsert_contact(company_id, {"full_name": p["full_name"], "first_name": first,
                                          "last_name": rest[-1] if rest else "", "role": p["role"],
                                          "source_url": p.get("source_url", home)})
    store.set_status(company_id, "read") if co["status"] == "new" else None
    return {"ok": True, "company": co["name"], "facts": len(facts), "people": len(people), "emails": len(emails)}


GENERIC_BOXES = {"info", "hello", "contact", "office", "admin", "enquiries", "inquiries", "sales", "support",
                 "team", "mail", "reception", "bookings", "booking", "help", "general", "studio", "hi"}


async def read_many(company_ids: list[str], concurrency: int = 5) -> dict:
    sem = asyncio.Semaphore(concurrency)
    results = []

    async def one(cid):
        async with sem:
            try:
                results.append(await read_company(cid))
            except Exception as e:
                log.warning("[PROSPECTOR] reading %s failed: %s", cid, e)
                results.append({"ok": False, "id": cid, "error": str(e)[:200]})

    await asyncio.gather(*(one(c) for c in company_ids))
    return {"ok": True, "read": sum(1 for r in results if r.get("ok")), "results": results}
