"""
CantoCode on the web without the browser: read a page as text and look up
packages in the public registries.

  fetch      any URL → readable text (HTML is stripped to its main content,
             GitHub file links are read raw, JSON is pretty-printed)
  packages   search npm, PyPI, pub.dev (Flutter/Dart), crates.io and GitHub
             at once, with versions, popularity and the install command, so
             the agent picks a real, maintained package before installing it

Both work without API keys and without the CantoWork app running.
"""

from __future__ import annotations

import asyncio
import json
import re

import httpx

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) CantoCode/1.0"}
MAX_FETCH = 5_000_000


def _raw_github(url: str) -> str:
    m = re.match(r"^https?://github\.com/([\w.-]+)/([\w.-]+)/blob/(.+)$", url)
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else url


def html_to_text(html: str) -> tuple[str, str]:
    """→ (title, readable text with headings, list items and links kept)."""
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
        text = re.sub(r"<[^>]+>", " ", text)
        return "", re.sub(r"\s+", " ", text).strip()
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "form", "nav", "footer", "header", "aside"]):
        tag.decompose()
    main = soup.find("main") or soup.find("article") or soup.find(attrs={"role": "main"}) or soup.body or soup
    lines = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "td", "th", "dt", "dd", "blockquote"]):
        if el.find_parent(["li", "pre", "td", "blockquote"]) is not None and el.name != "pre":
            continue
        txt = el.get_text("\n" if el.name == "pre" else " ", strip=el.name != "pre")
        if not txt.strip():
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            lines.append("\n" + "#" * int(el.name[1]) + " " + txt)
        elif el.name == "li":
            lines.append("- " + txt)
        elif el.name == "pre":
            lines.append("```\n" + txt.strip("\n") + "\n```")
        else:
            lines.append(txt)
    text = "\n".join(lines).strip()
    if len(text) < 200:                 # unusual markup: take everything
        text = re.sub(r"\n{3,}", "\n\n", main.get_text("\n", strip=True))
    links = []
    for a in main.find_all("a", href=True)[:400]:
        href, label = a["href"], a.get_text(" ", strip=True)
        if href.startswith(("http", "/")) and label and len(label) < 80:
            links.append(f"{label} → {href}")
    if links:
        text += "\n\nLinks on the page:\n" + "\n".join(dict.fromkeys(links[:60]))
    return title, text


async def fetch(url: str, max_chars: int = 40_000) -> str:
    url = (url or "").strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    url = _raw_github(url)
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers=UA) as client:
        async with client.stream("GET", url) as r:
            buf = bytearray()
            async for chunk in r.aiter_bytes():
                buf += chunk
                if len(buf) > MAX_FETCH:
                    break
            status, ctype, final = r.status_code, r.headers.get("content-type", ""), str(r.url)
    body = bytes(buf).decode("utf-8", errors="replace")
    head = f"URL: {final}\nHTTP {status} · {ctype.split(';')[0] or 'unknown type'}\n"
    if "json" in ctype:
        try:
            body = json.dumps(json.loads(body), indent=2)[:max_chars]
        except ValueError:
            pass
        return head + "\n" + body[:max_chars]
    if "html" in ctype or body.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        title, text = html_to_text(body)
        return head + (f"Title: {title}\n" if title else "") + "\n" + _clip(text, max_chars)
    if not ctype.startswith(("text/", "application/xml", "application/javascript")) and "\x00" in body[:2000]:
        return head + f"\n(binary content, {len(buf):,} bytes — download it with run_command if you need the file)"
    return head + "\n" + _clip(body, max_chars)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[:n] + f"\n\n…[{len(text) - n:,} more characters — fetch with a larger max_chars]"


async def search(query: str, client: httpx.AsyncClient | None = None) -> list[dict]:
    """Web search without an API key → [{title, url, snippet}]."""
    from urllib.parse import parse_qs, unquote, urlparse
    own = client is None
    client = client or httpx.AsyncClient(timeout=20, follow_redirects=True, headers=UA)
    try:
        r = await client.post("https://html.duckduckgo.com/html/", data={"q": query})
    finally:
        if own:
            await client.aclose()
    rows = re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?class="result__snippet"[^>]*>(.*?)</a>',
                      r.text, re.S)
    clean = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()
    out = []
    for href, title, snip in rows:
        uddg = parse_qs(urlparse(href).query).get("uddg")
        url = unquote(uddg[0]) if uddg else href
        if "duckduckgo.com/y.js" in url:        # ads
            continue
        out.append({"title": clean(title), "url": url, "snippet": clean(snip)})
    return out


# ── package registries ───────────────────────────────────────────────────
async def _npm(client, q):
    r = await client.get("https://registry.npmjs.org/-/v1/search", params={"text": q, "size": 8})
    out = []
    for o in r.json().get("objects", []):
        p = o["package"]
        dl = (o.get("downloads") or {}).get("weekly")
        out.append({"ecosystem": "npm", "name": p["name"], "version": p.get("version", ""),
                    "description": (p.get("description") or "")[:200],
                    "popularity": f"{dl:,} downloads/week" if dl else "",
                    "updated": (p.get("date") or "")[:10], "install": f"npm install {p['name']}",
                    "url": (p.get("links") or {}).get("npm", "")})
    return out


async def _pypi(client, q):
    out, names = [], []
    try:
        r = await client.get("https://pypi.org/search/", params={"q": q})
        names = re.findall(r'class="package-snippet__name">([^<]+)<', r.text)[:8]
    except httpx.HTTPError:
        pass
    if not names:       # PyPI's search page is often behind a bot check: ask a web search instead
        try:
            for r in await search(f"site:pypi.org/project {q}", client):
                m = re.match(r"https?://pypi\.org/project/([^/?#]+)", r["url"])
                if m and m.group(1).lower() not in (n.lower() for n in names):
                    names.append(m.group(1))
        except Exception:
            pass
        names = names[:8] or list(dict.fromkeys([q.strip().replace(" ", "-"), *q.split()]))[:4]

    async def info(name):
        try:
            r = await client.get(f"https://pypi.org/pypi/{name.strip()}/json")
            if r.status_code != 200:
                return None
            i = r.json()["info"]
            return {"ecosystem": "pypi", "name": i["name"], "version": i.get("version", ""),
                    "description": (i.get("summary") or "")[:200], "popularity": "",
                    "updated": "", "install": f"pip install {i['name']}",
                    "url": i.get("package_url") or f"https://pypi.org/project/{i['name']}/"}
        except (httpx.HTTPError, KeyError, ValueError):
            return None
    for res in await asyncio.gather(*(info(n) for n in names)):
        if res:
            out.append(res)
    return out


async def _pub(client, q):
    r = await client.get("https://pub.dev/api/search", params={"q": q})
    names = [p["package"] for p in r.json().get("packages", [])[:6]]

    async def info(name):
        try:
            d = (await client.get(f"https://pub.dev/api/packages/{name}")).json()
            pub = d.get("latest", {}).get("pubspec", {})
            return {"ecosystem": "pub (Flutter/Dart)", "name": name, "version": d.get("latest", {}).get("version", ""),
                    "description": (pub.get("description") or "")[:200], "popularity": "",
                    "updated": (d.get("latest", {}).get("published") or "")[:10],
                    "install": f"flutter pub add {name}", "url": f"https://pub.dev/packages/{name}"}
        except (httpx.HTTPError, ValueError):
            return None
    return [x for x in await asyncio.gather(*(info(n) for n in names)) if x]


async def _crates(client, q):
    r = await client.get("https://crates.io/api/v1/crates", params={"q": q, "per_page": 6})
    return [{"ecosystem": "crates (Rust)", "name": c["name"], "version": c.get("max_stable_version") or c.get("max_version", ""),
             "description": (c.get("description") or "")[:200],
             "popularity": f"{c.get('recent_downloads') or 0:,} recent downloads",
             "updated": (c.get("updated_at") or "")[:10], "install": f"cargo add {c['name']}",
             "url": f"https://crates.io/crates/{c['name']}"} for c in r.json().get("crates", [])]


async def _github(client, q):
    r = await client.get("https://api.github.com/search/repositories",
                         params={"q": q, "sort": "stars", "per_page": 6},
                         headers={"Accept": "application/vnd.github+json"})
    return [{"ecosystem": "github", "name": it["full_name"], "version": "",
             "description": (it.get("description") or "")[:200],
             "popularity": f"{it.get('stargazers_count', 0):,} stars",
             "updated": (it.get("pushed_at") or "")[:10], "install": f"git clone {it['clone_url']}",
             "url": it["html_url"]} for it in r.json().get("items", [])]


REGISTRIES = {"npm": _npm, "pypi": _pypi, "pub": _pub, "crates": _crates, "github": _github}


async def packages(query: str, ecosystems: list[str] | None = None) -> str:
    query = (query or "").strip()
    if not query:
        raise RuntimeError("query is required.")
    eco = [e for e in (ecosystems or ["npm", "pypi", "github"]) if e in REGISTRIES] or ["npm", "pypi", "github"]
    async with httpx.AsyncClient(timeout=20, follow_redirects=True, headers=UA) as client:
        results = await asyncio.gather(*(REGISTRIES[e](client, query) for e in eco), return_exceptions=True)
    lines = []
    for e, res in zip(eco, results):
        if isinstance(res, Exception):
            lines.append(f"## {e}: search failed ({type(res).__name__}: {str(res)[:120]})")
            continue
        lines.append(f"## {e}" + ("" if res else ": nothing found"))
        for p in res:
            meta = " · ".join(x for x in (p["version"] and f"v{p['version']}", p["popularity"],
                                          p["updated"] and f"updated {p['updated']}") if x)
            lines.append(f"- {p['name']}" + (f" ({meta})" if meta else "") + f"\n  {p['description']}\n"
                         f"  install: {p['install']}   {p['url']}")
    return (f"Package search for '{query}':\n\n" + "\n".join(lines)
            + "\n\nPrefer well-maintained, popular packages; check the README with web_fetch before relying on one.")
