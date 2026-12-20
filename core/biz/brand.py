"""The business's logo.

  find_logo(url)        an existing business: the real logo from its website —
                        apple-touch icon, the logo image in the header/nav, the
                        logo declared in the page's structured data, the biggest
                        favicon, and finally a high-resolution favicon service.
  make_logo(...)        a new business Canto designed: a generated, text-free
                        logo mark (an app-icon style symbol).
"""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from utils.logger import get_logger

log = get_logger("biz.brand")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
EXT = {"image/png": "png", "image/jpeg": "jpg", "image/svg+xml": "svg", "image/webp": "webp", "image/x-icon": "ico",
       "image/vnd.microsoft.icon": "ico", "image/gif": "gif"}


def _size(s: str) -> int:
    m = re.search(r"(\d+)x(\d+)", s or "")
    return int(m.group(1)) if m else 0


def _candidates(html: str, base: str) -> list[str]:
    soup = BeautifulSoup(html or "", "html.parser")
    out: list[str] = []

    def add(u):
        if u and not u.startswith("data:"):
            u = urljoin(base, u.strip())
            if u not in out:
                out.append(u)

    touch = sorted(soup.find_all("link", rel=lambda r: r and any("apple-touch-icon" in x for x in (r if isinstance(r, list) else [r]))),
                   key=lambda l: -_size(l.get("sizes") or "180x180"))
    for l in touch:
        add(l.get("href"))
    zone = soup.find(["header", "nav"]) or soup.body or soup
    for img in zone.find_all(["img", "svg"], limit=40):
        attrs = " ".join(str(img.get(k) or "") for k in ("class", "id", "alt", "src", "aria-label")).lower()
        if "logo" in attrs and img.name == "img":
            add(img.get("src") or img.get("data-src"))
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "{}")
        except Exception:
            continue
        for d in data if isinstance(data, list) else [data]:
            lg = d.get("logo") if isinstance(d, dict) else None
            if isinstance(lg, dict):
                lg = lg.get("url")
            if isinstance(lg, str):
                add(lg)
    icons = sorted(soup.find_all("link", rel=lambda r: r and any(x in ("icon", "shortcut") for x in (r if isinstance(r, list) else [r]))),
                   key=lambda l: (0 if (l.get("type") or "").endswith("svg") or (l.get("href") or "").endswith(".svg") else 1, -_size(l.get("sizes") or "")))
    for l in icons:
        add(l.get("href"))
    return out


async def find_logo(url: str) -> tuple[bytes, str] | None:
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url
    async with httpx.AsyncClient(timeout=12, follow_redirects=True, headers=UA) as c:
        try:
            r = await c.get(url)
            base, html = str(r.url), r.text if r.status_code < 400 else ""
        except Exception as e:
            log.info("[BIZ] logo: couldn't read %s: %s", url, e)
            base, html = url, ""
        host = urlparse(base).hostname or urlparse(url).hostname or ""
        cands = _candidates(html, base) + [f"https://www.google.com/s2/favicons?domain={host}&sz=256"]
        for u in cands[:10]:
            try:
                r = await c.get(u)
                ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
                if r.status_code >= 400 or len(r.content) < 200:
                    continue
                if not ctype.startswith("image/"):
                    if r.content.lstrip()[:5] in (b"<svg ", b"<?xml") and b"<svg" in r.content[:400]:
                        ctype = "image/svg+xml"
                    else:
                        continue
                if ctype == "image/svg+xml" and re.search(rb"<script|on\w+\s*=", r.content, re.I):
                    continue                                 # never keep an SVG that can run code
                return r.content, EXT.get(ctype, "png")
            except Exception:
                continue
    return None


async def make_logo(name: str, tagline: str, path: str):
    """A text-free logo mark. Image models draw (garbled) letters whenever they see a name, so the
    model first describes a symbol, and only that description goes to the image model."""
    from core.design import providers
    from . import llm
    idea = ""
    try:
        idea = (await llm.text(f"Business: {name} — {tagline}.\nDescribe ONE simple, memorable logo SYMBOL for it in under 20 words "
                               "(an object or shape tied to what it sells, and 2-3 colours). No words, letters or initials. Never religious, political "
                               "or national symbols (no crescent-and-star, crosses, stars of David, flags). Reply with the description only.",
                               max_tokens=80) or "").strip().strip('"').split("\n")[0][:200]
    except Exception:
        pass
    if not idea or len(idea) < 8:
        idea = f"one bold simple pictogram of the main thing this business offers ({tagline[:90]}), in two harmonious colours"
    prompt = (f"Minimal flat vector icon: {idea}. One clear centered symbol, generous padding, on a solid rich-coloured rounded-square "
              "background, like a modern app icon. Clean geometric shapes. No text, no letters, no words, no typography, "
              "no religious or national symbols.")
    for attempt in range(3):
        await providers.generate_image(prompt, 768, 768, path)
        if not _blank(path):
            return
        log.info("[BIZ] generated logo came out blank, trying again")
        prompt = prompt.replace("Minimal flat vector icon:", "Bold, high-contrast flat vector icon, the symbol clearly visible:")
    raise RuntimeError("the image model kept returning an empty logo")


def _blank(path: str) -> bool:
    """True when an image is essentially one colour (no visible symbol)."""
    try:
        from PIL import Image, ImageStat
        im = Image.open(path).convert("L").resize((96, 96))
        inner = im.crop((20, 20, 76, 76))            # ignore the rounded-square edges
        lo, hi = inner.getextrema()
        return (hi - lo) < 70 or ImageStat.Stat(inner).stddev[0] < 12
    except Exception:
        return False
