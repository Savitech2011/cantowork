"""Reading sources and finding passages.

Every source becomes plain text (saved next to the notebook) plus a
"source guide" (summary + key topics). For chat, the text is cut into
passages; questions are matched with BM25, or — when the selected sources
are small enough — every passage goes to the model (long-context mode).
"""

from __future__ import annotations

import asyncio
import html as _html
import math
import os
import re
import zipfile
from collections import Counter
from urllib.parse import parse_qs, urlparse

import httpx

from utils.logger import get_logger

log = get_logger("notebook")

MAX_SOURCE_CHARS = 600_000          # ~150k words per source
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")

KINDS = {
    ".pdf": "pdf", ".docx": "doc", ".doc": "doc", ".pptx": "slides", ".txt": "text", ".md": "text",
    ".markdown": "text", ".rtf": "text", ".csv": "sheet", ".xlsx": "sheet", ".xls": "sheet", ".epub": "book",
    ".html": "web", ".htm": "web", ".json": "text",
    ".mp3": "audio", ".wav": "audio", ".m4a": "audio", ".ogg": "audio", ".webm": "audio", ".flac": "audio",
    ".aac": "audio", ".mp4": "video", ".mov": "video", ".mkv": "video",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image", ".bmp": "image",
}
ACCEPT = sorted(KINDS)


def kind_of(name: str) -> str:
    return KINDS.get(os.path.splitext(name or "")[1].lower(), "text")


def clean_text(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()[:MAX_SOURCE_CHARS]


# ── files ─────────────────────────────────────────────────────────────
async def read_file(path: str) -> str:
    kind = kind_of(path)
    ext = os.path.splitext(path)[1].lower()
    if kind == "pdf":
        text = await asyncio.to_thread(_pdf, path)
        if len(text.strip()) < 60:
            text = await _scanned_pdf(path) or text
        return text
    if ext == ".docx":
        return await asyncio.to_thread(_docx, path)
    if ext == ".pptx":
        return await asyncio.to_thread(_pptx, path)
    if ext == ".epub":
        return await asyncio.to_thread(_epub, path)
    if ext in (".xlsx", ".xls", ".csv"):
        return await asyncio.to_thread(_sheet, path)
    if ext in (".html", ".htm"):
        with open(path, encoding="utf-8", errors="replace") as f:
            return html_to_text(f.read())[1]
    if kind in ("audio", "video"):
        return await transcribe_file(path)
    if kind == "image":
        return await _image(path)
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read(MAX_SOURCE_CHARS)


def _pdf(path: str) -> str:
    from pypdf import PdfReader
    r = PdfReader(path)
    parts, total = [], 0
    for i, pg in enumerate(r.pages):
        t = pg.extract_text() or ""
        parts.append(f"[Page {i + 1}]\n{t}")
        total += len(t)
        if total > MAX_SOURCE_CHARS:
            break
    return "\n\n".join(parts)


async def _scanned_pdf(path: str) -> str:
    """No text layer: read the first pages with the vision model."""
    try:
        import tempfile
        from skills.pdf_render import preview_png  # noqa: F401 (only to check Playwright exists)
    except Exception:
        pass
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        out = []
        for i, pg in enumerate(r.pages[:8]):
            for img in list(pg.images)[:1]:
                import tempfile
                p = os.path.join(tempfile.gettempdir(), f"nbpdf-{os.getpid()}-{i}.png")
                with open(p, "wb") as f:
                    f.write(img.data)
                t = await _image(p, ocr=True)
                if t:
                    out.append(f"[Page {i + 1}]\n{t}")
        return "\n\n".join(out)
    except Exception as e:
        log.info("[NOTEBOOK] scanned PDF read skipped: %s", e)
        return ""


def _docx(path: str) -> str:
    import docx
    d = docx.Document(path)
    out = []
    for p in d.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        out.append(("## " + t) if style.startswith("heading") or style == "title" else t)
    for tb in d.tables[:40]:
        for row in tb.rows:
            out.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n\n".join(out)


def _pptx(path: str) -> str:
    from pptx import Presentation
    prs = Presentation(path)
    out = []
    for i, slide in enumerate(prs.slides, 1):
        lines = []
        for shp in slide.shapes:
            if getattr(shp, "has_text_frame", False) and shp.has_text_frame:
                for para in shp.text_frame.paragraphs:
                    t = "".join(r.text for r in para.runs).strip()
                    if t:
                        lines.append(t)
        try:
            notes = slide.notes_slide.notes_text_frame.text.strip() if slide.has_notes_slide else ""
        except Exception:
            notes = ""
        out.append(f"[Slide {i}]\n" + "\n".join(lines) + (f"\nSpeaker notes: {notes}" if notes else ""))
    return "\n\n".join(out)


def _epub(path: str) -> str:
    from bs4 import BeautifulSoup
    out = []
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith((".xhtml", ".html", ".htm"))]
        # spine order when we can find it
        try:
            opf = next(n for n in z.namelist() if n.lower().endswith(".opf"))
            soup = BeautifulSoup(z.read(opf), "html.parser")
            base = os.path.dirname(opf)
            ids = {i.get("id"): i.get("href") for i in soup.find_all("item")}
            order = [os.path.normpath(os.path.join(base, ids[r.get("idref")])).replace("\\", "/")
                     for r in soup.find_all("itemref") if ids.get(r.get("idref"))]
            if order:
                names = [n for n in order if n in z.namelist()] or names
        except Exception:
            pass
        for n in names:
            s = BeautifulSoup(z.read(n), "html.parser")
            t = s.get_text("\n")
            if t.strip():
                out.append(t)
            if sum(len(x) for x in out) > MAX_SOURCE_CHARS:
                break
    return "\n\n".join(out)


def _sheet(path: str) -> str:
    import pandas as pd
    if path.lower().endswith(".csv"):
        sheets = {"Sheet": pd.read_csv(path, nrows=3000)}
    else:
        sheets = pd.read_excel(path, sheet_name=None, nrows=3000)
    out = []
    for name, df in list(sheets.items())[:8]:
        out.append(f"[Sheet {name}]\n" + df.to_csv(index=False))
    return "\n\n".join(out)


async def _image(path: str, ocr: bool = False) -> str:
    try:
        import base64
        import io
        from PIL import Image
        from skills.image_helper_skill import describe_image_b64
        im = Image.open(path).convert("RGB")
        im.thumbnail((1600, 1600))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=88)
        b64 = base64.b64encode(buf.getvalue()).decode()
        q = ("Transcribe ALL the text in this image exactly, keeping its structure (headings, lists, tables). "
             "Then, under 'Visual description:', describe any diagrams, charts or pictures in detail so a student "
             "could study from it.") if not ocr else "Transcribe all the text on this page exactly. Reply with the text only."
        return (await asyncio.wait_for(describe_image_b64(b64, "image/jpeg", q), timeout=120)).strip()
    except Exception as e:
        log.warning("[NOTEBOOK] image read failed: %s", e)
        return ""


async def transcribe_file(path: str) -> str:
    """Audio/video → transcript with Groq Whisper (chunks of ~10 min)."""
    import subprocess
    import tempfile
    from core import voice_chat
    tmp = tempfile.mkdtemp(prefix="nbaudio-")
    pattern = os.path.join(tmp, "part%03d.mp3")
    cmd = ["ffmpeg", "-y", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", "-f", "segment",
           "-segment_time", "600", pattern]
    await asyncio.to_thread(subprocess.run, cmd, capture_output=True, timeout=900,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    parts = sorted(f for f in os.listdir(tmp) if f.endswith(".mp3"))
    if not parts:
        raise RuntimeError("Couldn't read the audio in this file (is ffmpeg installed?).")
    out = []
    for i, f in enumerate(parts):
        with open(os.path.join(tmp, f), "rb") as fh:
            data = fh.read()
        r = await voice_chat.transcribe(data, "audio/mpeg")
        if r.get("text"):
            out.append(f"[{i * 10:02d}:00] {r['text']}")
    try:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    except Exception:
        pass
    return "\n\n".join(out)


# ── the web ───────────────────────────────────────────────────────────
def html_to_text(page: str) -> tuple[str, str]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page, "html.parser")
    title = (soup.title.string or "").strip() if soup.title and soup.title.string else ""
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        title = og["content"].strip() or title
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"]):
        tag.decompose()
    main = soup.find("article") or soup.find("main") or soup.body or soup
    lines = []
    for el in main.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th", "pre", "blockquote", "figcaption"]):
        t = " ".join(el.get_text("").split())
        t = re.sub(r"\[\s*(?:\d+|[a-z]|citation needed|note \d+)\s*\]", "", t)     # footnote markers clash with our citations
        t = re.sub(r"\s+([,.;:!?)\]])", r"\1", t).strip()
        if len(t) < 2:
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            t = "## " + t
        elif el.name == "li":
            t = "- " + t
        lines.append(t)
    text = "\n".join(lines)
    if len(text) < 400:
        text = "\n".join(l.strip() for l in main.get_text("\n").splitlines() if l.strip())
    return title, text


def youtube_id(url: str) -> str:
    u = urlparse(url.strip())
    host = (u.netloc or "").lower().replace("www.", "").replace("m.", "")
    if host == "youtu.be":
        return u.path.strip("/").split("/")[0]
    if host.endswith("youtube.com"):
        if u.path == "/watch":
            return (parse_qs(u.query).get("v") or [""])[0]
        m = re.match(r"^/(?:shorts|embed|live|v)/([\w-]{6,})", u.path)
        if m:
            return m.group(1)
    return ""


async def read_url(url: str) -> dict:
    """→ {title, text, kind, url}"""
    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    vid = youtube_id(url)
    if vid:
        return await read_youtube(vid, url)
    r, last = None, None
    # some sites (Wikipedia…) refuse disguised browsers but accept an honest app agent
    for agent in (UA, "CantoNotebook/1.0 (study notebook; https://cantowork.vercel.app)"):
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": agent}) as c:
                r = await c.get(url)
            if r.status_code < 400:
                break
            last = f"the site answered {r.status_code}"
        except httpx.HTTPError as e:
            last = str(e).splitlines()[0][:120]
        r = None
    if r is None:
        try:
            from skills.default_web_search import DefaultWebSearchSkill
            res = await DefaultWebSearchSkill()._visit(url)
            text = re.sub(r"^### .*?\n\n", "", res.data or "", count=1) if res.success else ""
            if len(text) > 200:
                return {"title": urlparse(url).netloc, "text": text, "kind": "web", "url": url}
        except Exception:
            pass
        raise RuntimeError(f"This website blocked automatic reading ({last}). Copy the text and use “Paste text” instead.")
    ctype = r.headers.get("content-type", "").lower()
    if "pdf" in ctype or url.lower().endswith(".pdf"):
        import tempfile
        p = os.path.join(tempfile.gettempdir(), f"nbweb-{abs(hash(url))}.pdf")
        with open(p, "wb") as f:
            f.write(r.content)
        text = await asyncio.to_thread(_pdf, p)
        return {"title": os.path.basename(urlparse(url).path) or url, "text": text, "kind": "pdf", "url": url}
    title, text = html_to_text(r.text)
    if len(text) < 200:
        # JS-heavy page: the main assistant's scraper (Firecrawl when set up)
        try:
            from skills.default_web_search import DefaultWebSearchSkill
            res = await DefaultWebSearchSkill()._visit(url)
            if res.success and len(res.data) > len(text):
                text = re.sub(r"^### .*?\n\n", "", res.data, count=1)
        except Exception:
            pass
    if len(text) < 80:
        raise RuntimeError("This page has almost no readable text (it may need a sign-in or block robots).")
    return {"title": title or urlparse(url).netloc, "text": text, "kind": "web", "url": url}


async def read_youtube(vid: str, url: str) -> dict:
    title = ""
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/watch?v={vid}",
                                                                    "format": "json"})
            if r.status_code == 200:
                title = r.json().get("title", "")
    except Exception:
        pass

    def _fetch():
        from youtube_transcript_api import YouTubeTranscriptApi
        api = YouTubeTranscriptApi()
        try:
            tl = api.list(vid)
            try:
                t = tl.find_transcript(["en", "en-US", "en-GB"])
            except Exception:
                t = next(iter(tl))
            items = t.fetch()
        except Exception:
            items = api.fetch(vid)
        rows = []
        for it in items:
            start = getattr(it, "start", None) if not isinstance(it, dict) else it.get("start")
            text = getattr(it, "text", None) if not isinstance(it, dict) else it.get("text")
            rows.append((float(start or 0), str(text or "")))
        return rows

    try:
        rows = await asyncio.to_thread(_fetch)
    except Exception as e:
        raise RuntimeError("This video has no captions we can read (YouTube only shares videos with captions). "
                           f"({str(e).splitlines()[0][:120]})")
    lines, block, block_t = [], [], 0.0
    for start, text in rows:
        if not block:
            block_t = start
        block.append(_html.unescape(text.replace("\n", " ")))
        if start - block_t > 45:
            m, s = divmod(int(block_t), 60)
            lines.append(f"[{m:02d}:{s:02d}] " + " ".join(block))
            block = []
    if block:
        m, s = divmod(int(block_t), 60)
        lines.append(f"[{m:02d}:{s:02d}] " + " ".join(block))
    return {"title": title or f"YouTube video {vid}", "text": "\n".join(lines), "kind": "youtube", "url": url,
            "video_id": vid}


# ── passages + search ─────────────────────────────────────────────────
def chunk(text: str, size: int = 1100, overlap: int = 150) -> list[str]:
    """Paragraph-aware passages of ~size characters."""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=\[(?:Page|Slide|Sheet) \d+)", text or "") if p.strip()]
    out, cur = [], ""
    for p in paras:
        while len(p) > size * 1.6:                 # a giant paragraph: cut at sentence ends
            cut = p.rfind(". ", 0, size)
            cut = cut + 1 if cut > size * 0.5 else size
            piece, p = p[:cut].strip(), p[cut:].strip()
            if cur:
                out.append(cur)
                cur = ""
            out.append(piece)
        if len(cur) + len(p) + 2 <= size:
            cur = f"{cur}\n\n{p}" if cur else p
        else:
            if cur:
                out.append(cur)
            tail = cur[-overlap:] if cur and overlap else ""
            tail = tail[tail.find(" ") + 1:] if " " in tail else tail
            cur = (tail + " … " + p) if tail and len(p) < size else p
    if cur:
        out.append(cur)
    return out


_STOP = set("""a an the and or but if of to in on at by for with from as is are was were be been being it its this that
these those there here what which who whom whose when where why how do does did done can could should would will
shall may might must not no yes i you he she we they me him her us them my your his our their about into over under
than then so such very just also more most some any each other own same too only both few many much all""".split())


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[\w඀-෿஀-௿ऀ-ॿ]+", (text or "").lower())
            if t not in _STOP and len(t) > 1]


class Index:
    """BM25 over a notebook's passages. passages: [{sid, i, text}]"""

    def __init__(self, passages: list[dict]):
        self.passages = passages
        self.docs = [Counter(tokens(p["text"])) for p in passages]
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1
        df = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs) or 1
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def search(self, query: str, k: int = 14) -> list[tuple[float, int]]:
        q = tokens(query)
        if not q:
            return []
        k1, b = 1.4, 0.72
        scores = []
        for i, d in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    s += self.idf.get(t, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * self.lens[i] / self.avg))
            if s > 0:
                scores.append((s, i))
        scores.sort(reverse=True)
        return scores[:k]
