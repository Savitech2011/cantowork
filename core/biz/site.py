"""Website helpers for Business Builder's Build app.

  find_section / replace_section   locate one block of the page by its element
                                   path from <body> (what the preview iframe
                                   sends when the owner clicks a section)
  check_site                       plain-code checks for things that break a
                                   small-business site: dead buttons, forms
                                   that send nowhere, broken links, missing
                                   phone/SEO basics. No model involved.
"""
from __future__ import annotations

import asyncio
import re

import httpx
from bs4 import BeautifulSoup, Tag


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html or "", "html.parser")


def _kids(el: Tag) -> list[Tag]:
    return [c for c in el.children if isinstance(c, Tag) and c.name not in ("script", "style", "template", "noscript")]


def find_section(html: str, path: list[int], tag: str = "") -> tuple[BeautifulSoup, Tag | None]:
    """Follow element-child indices from <body>. The browser skips script/style
    the same way the preview does, so paths line up for normal pages."""
    soup = _soup(html)
    el = soup.body or soup
    for i in path or []:
        kids = _kids(el)
        if not isinstance(i, int) or i < 0 or i >= len(kids):
            return soup, None
        el = kids[i]
    if tag and el.name != tag.lower():
        return soup, None
    return soup, (el if el is not (soup.body or soup) else None)


def replace_section(soup: BeautifulSoup, el: Tag, new_html: str) -> str:
    frag = _soup(new_html)
    nodes = list(frag.body.contents if frag.body else frag.contents)
    if not any(isinstance(n, Tag) for n in nodes):
        raise ValueError("the new section was empty")
    for n in nodes:
        el.insert_before(n.extract() if hasattr(n, "extract") else n)
    el.decompose()
    out = str(soup)
    return out if out.lower().lstrip().startswith("<!doctype") else "<!doctype html>\n" + out


def short_note(text: str, limit: int = 70) -> str:
    t = re.sub(r"\s+", " ", (text or "").strip())
    t = re.split(r"(?<=[a-z)\]][.!?])\s", t)[0]     # first sentence; "else: 1." is not a sentence end
    return t if len(t) <= limit else t[: limit - 1].rstrip(" ,;:") + "…"


async def check_site(html: str, check_links: bool = True) -> list[dict]:
    """Issues as [{level: 'problem'|'tip', text, fix}] — fix is an instruction Canto can apply."""
    soup = _soup(html)
    issues: list[dict] = []

    def add(level, text, fix):
        issues.append({"level": level, "text": text, "fix": fix})

    head = soup.head or soup
    if not head.find("meta", attrs={"name": re.compile("^viewport$", re.I)}):
        add("problem", "No mobile viewport tag, so phones show a zoomed-out desktop page.",
            'Add <meta name="viewport" content="width=device-width, initial-scale=1"> to the head.')
    if not (soup.title and soup.title.get_text(strip=True)):
        add("problem", "The page has no title (what shows in Google and browser tabs).", "Add a clear <title> with the business name and what it offers.")
    if not head.find("meta", attrs={"name": re.compile("^description$", re.I)}):
        add("tip", "No meta description, so Google picks random text for the search snippet.",
            "Add a meta description (under 155 characters) saying what the business offers and where.")

    ids = {el.get("id") for el in soup.find_all(attrs={"id": True})}
    dead, missing = [], []
    for a in soup.find_all("a"):
        href = (a.get("href") or "").strip()
        label = a.get_text(" ", strip=True)[:40] or "a link"
        if not href or href == "#" or href.lower().startswith("javascript:"):
            in_top = a.find_parent(["nav", "header"])
            if href == "#" and in_top and in_top.find("a") is a:      # the logo linking back to the top is fine
                continue
            dead.append(label)
        elif href.startswith("#") and href[1:] not in ids:
            missing.append(f"“{label}” → {href}")
    for b in soup.find_all("button"):
        if b.find_parent("form") or b.get("onclick") or b.get("type") == "submit":
            continue
        if not soup.find("script"):
            dead.append(b.get_text(" ", strip=True)[:40] or "a button")
    if dead:
        add("problem", f"{len(dead)} button/link{'s' if len(dead) != 1 else ''} go nowhere: {', '.join(dict.fromkeys(dead))}"[:300],
            f"Make these buttons/links do something real (scroll to the right section, or link to the signup form): {', '.join(dict.fromkeys(dead))}.")
    if missing:
        add("problem", f"Links point to sections that don't exist: {'; '.join(missing[:5])}"[:300],
            f"Fix these in-page links so each points to a section id that exists: {'; '.join(missing[:8])}.")

    for f in soup.find_all("form"):
        action = (f.get("action") or "").strip()
        scripted = bool(f.get("onsubmit")) or bool(soup.find("script", string=re.compile(r"submit|fetch\(", re.I)))
        if not action and not scripted:
            add("problem", "A form doesn't send anywhere, so signups would be lost.",
                "Make the form usable: point it to a mailto: link with the owner's email or a form service, or replace it with a "
                "clear 'Email us' button. Never pretend it submitted.")
            break

    for img in soup.find_all("img"):
        if not (img.get("alt") or "").strip():
            add("tip", "Some images have no alt text (screen readers and Google can't describe them).", "Add short, descriptive alt text to every image.")
            break
    for el in soup.find_all(style=re.compile(r"(?<![-\w])(min-)?width\s*:\s*(\d{4}|[6-9]\d\d)px", re.I)):
        add("problem", "Something has a fixed width wider than a phone screen, so the page scrolls sideways on phones.",
            "Replace fixed pixel widths over 480px with max-width and percentages so nothing overflows on phones.")
        break

    text = soup.get_text(" ", strip=True)
    fake_phone = re.search(r"\b(07700\s?900\s?\d{3}|0\d{3}\s?496\s?0\d{3}|01632\s?96\d{4}|020\s?7946\s?0\d{3}|"
                           r"\(?555\)?[\s.-]?01\d\d|0123\s?456\s?789\d?|01234\s?567\s?890|123[\s.-]?456[\s.-]?7890)\b", text)
    if fake_phone:
        add("problem", f"The phone number {fake_phone.group(0)} is a made-up/example number — customers can't call it.",
            "Replace the made-up phone number with [Add your phone number] (the owner will fill it in), or the owner's real number.")
    holes = sorted(set(re.findall(r"\[(?:add|your|insert|enter)[^\]]{2,40}\]", text, re.I)))
    if holes:
        add("problem", f"Fill in before publishing: {', '.join(holes[:6])}", "Ask the owner for these details, then put them in.")
    emails = set(re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text + " " + " ".join(a.get("href") or "" for a in soup.find_all("a"))))
    if emails:
        from core.prospecting.contacts import mail_host
        dead_mail = []
        for e in list(emails)[:5]:
            try:
                if await mail_host(e.split("@")[-1]) == "none":
                    dead_mail.append(e)
            except Exception:
                pass
        if dead_mail:
            add("problem", f"{', '.join(dead_mail)} can't receive email (that domain has no mail server) — messages would be lost.",
                f"Replace {', '.join(dead_mail)} with the owner's real email, or [Add your email].")
    import datetime as _dt
    yrs = [int(y) for y in re.findall(r"(?:©|&copy;|copyright)\s*(20\d\d)", str(soup), re.I)]
    if yrs and max(yrs) < _dt.datetime.now().year:
        add("tip", f"The footer says © {max(yrs)}.", f"Change the copyright year to {_dt.datetime.now().year}.")

    if check_links:
        urls = []
        for a in soup.find_all("a"):
            h = (a.get("href") or "").strip()
            if h.startswith("http") and h not in urls:
                urls.append(h)
        bad = await _broken(urls[:20])
        if bad:
            add("problem", f"{len(bad)} external link{'s' if len(bad) != 1 else ''} don't work: {', '.join(bad[:4])}"[:300],
                f"Fix or remove these broken links: {', '.join(bad)}.")
    return issues


BLOCKERS = ("made-up/example number", "Fill in before publishing", "can't receive email", "form doesn't send anywhere")


async def publish_blockers(html: str) -> list[str]:
    """Problems that would lose real customers if the page went live."""
    return [i["text"] for i in await check_site(html, check_links=False) if i["level"] == "problem" and any(b in i["text"] for b in BLOCKERS)]


async def _broken(urls: list[str]) -> list[str]:
    if not urls:
        return []
    out = []
    async with httpx.AsyncClient(timeout=7, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 (link check)"}) as c:
        async def one(u):
            try:
                r = await c.head(u)
                if r.status_code in (403, 405, 429):          # many sites refuse HEAD or bots; try a real GET
                    r = await c.get(u)
                if r.status_code >= 400 and r.status_code not in (401, 403, 429):
                    out.append(u)
            except Exception:
                out.append(u)
        await asyncio.gather(*(one(u) for u in urls))
    return out
