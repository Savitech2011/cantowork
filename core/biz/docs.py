"""Documents: Canto's docs (markdown), sheets (rows) and decks (markdown
slides separated by a line with ---), and exporting them.

  blocks(md)              a tiny markdown reader: headings, bullets, numbered
                          lists, tables, quotes, paragraphs, **bold**/*italic*/links
  slides(md)              a deck's slides: [{title, blocks}]
  export(asset, fmt)      -> (bytes, filename, mime)
        doc / report: docx, pdf, md, txt
        sheet:        xlsx, csv
        deck:         pptx, pdf, md
"""
from __future__ import annotations

import csv
import html
import io
import os
import re
import tempfile

INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\)|`[^`]+`)")


def blocks(md: str) -> list[dict]:
    out, para, table = [], [], []

    def flush():
        nonlocal para, table
        if para:
            out.append({"t": "p", "text": " ".join(para)})
            para = []
        if table:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in table if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
            if rows:
                out.append({"t": "table", "rows": rows})
            table = []

    for raw in (md or "").replace("\r", "").split("\n"):
        line = raw.rstrip()
        if line.strip().startswith("|") and line.strip().count("|") >= 2:
            if para:
                out.append({"t": "p", "text": " ".join(para)}); para = []
            table.append(line)
            continue
        if table:
            flush()
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            flush(); out.append({"t": "h", "level": len(m.group(1)), "text": m.group(2).strip()}); continue
        m = re.match(r"^\s*[-*•]\s+(.*)", line)
        if m:
            flush(); out.append({"t": "li", "text": m.group(1).strip()}); continue
        m = re.match(r"^\s*(\d+)[.)]\s+(.*)", line)
        if m:
            flush(); out.append({"t": "ol", "n": int(m.group(1)), "text": m.group(2).strip()}); continue
        m = re.match(r"^\s*>\s?(.*)", line)
        if m:
            flush(); out.append({"t": "quote", "text": m.group(1).strip()}); continue
        if not line.strip() or re.match(r"^\s*(-{3,}|\*{3,})\s*$", line):
            flush(); continue
        para.append(line.strip())
    flush()
    return out


def plain(text: str) -> str:
    t = re.sub(r"\*\*([^*]+)\*\*", r"\1", text or "")
    t = re.sub(r"\*([^*]+)\*", r"\1", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", t)
    return t.replace("`", "")


def inline_html(text: str) -> str:
    t = html.escape(text or "")
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![*\w])\*([^*\s][^*]*)\*", r"<i>\1</i>", t)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', t)
    return t


def slides(md: str) -> list[dict]:
    parts = re.split(r"\n\s*-{3,}\s*\n", "\n" + (md or "") + "\n")
    out = []
    for p in parts:
        bl = blocks(p)
        if not bl:
            continue
        title = ""
        if bl[0]["t"] == "h":
            title = bl.pop(0)["text"]
        out.append({"title": title, "blocks": bl})
    return out


def save_version(s, a: dict, by: str, md=None, rows=None, title=None):
    """Save a new version of a document, keeping the previous ones (last 15) to restore."""
    import time
    m = dict(a.get("meta") or {})
    hist = (m.get("history") or [])[-14:]
    hist.append({"ts": time.time(), "by": m.get("by") or "canto", "md": m.get("md"), "rows": m.get("rows"), "title": a.get("title")})
    m["history"] = hist
    if md is not None:
        m["md"] = md
    if rows is not None:
        m["rows"] = rows
    m["by"] = by
    m["edited"] = time.time()
    fields = {"meta": m}
    if title:
        fields["title"] = title[:160]
    s.update("assets", a["id"], **fields)


def _safe(name: str) -> str:
    return re.sub(r"[^\w\- ]+", "", name or "document").strip()[:70] or "document"


# ── docx ─────────────────────────────────────────────────────────────────────
def _docx_runs(par, text):
    for part in INLINE.split(text or ""):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            par.add_run(part[2:-2]).bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            par.add_run(part[1:-1]).italic = True
        elif part.startswith("[") and "](" in part:
            label, url = re.match(r"\[([^\]]+)\]\(([^)]+)\)", part).groups()
            par.add_run(f"{label} ({url})")
        elif part.startswith("`"):
            par.add_run(part.strip("`")).font.name = "Consolas"
        else:
            par.add_run(part)


def to_docx(title: str, md: str) -> bytes:
    from docx import Document
    from docx.shared import Pt
    d = Document()
    d.styles["Normal"].font.name = "Calibri"
    d.styles["Normal"].font.size = Pt(11)
    bl = blocks(md)
    if not (bl and bl[0]["t"] == "h"):
        d.add_heading(title, 0)
    for b in bl:
        if b["t"] == "h":
            d.add_heading(plain(b["text"]), 0 if b["level"] == 1 else min(b["level"] - 1, 4))
        elif b["t"] in ("li", "ol"):
            _docx_runs(d.add_paragraph(style="List Bullet" if b["t"] == "li" else "List Number"), b["text"])
        elif b["t"] == "quote":
            _docx_runs(d.add_paragraph(style="Intense Quote"), b["text"])
        elif b["t"] == "table":
            rows = b["rows"]
            cols = max(len(r) for r in rows)
            t = d.add_table(rows=len(rows), cols=cols)
            t.style = "Light Grid Accent 1"
            for i, r in enumerate(rows):
                for j in range(cols):
                    cell = t.cell(i, j)
                    cell.text = ""
                    _docx_runs(cell.paragraphs[0], r[j] if j < len(r) else "")
                    if i == 0:
                        for run in cell.paragraphs[0].runs:
                            run.bold = True
        else:
            _docx_runs(d.add_paragraph(), b["text"])
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ── html / pdf ───────────────────────────────────────────────────────────────
CSS = """body{font-family:Inter,'Segoe UI',Arial,sans-serif;color:#1d2130;line-height:1.6;font-size:11pt;margin:0}
h1{font-size:24pt;letter-spacing:-.02em;margin:0 0 14pt}h2{font-size:16pt;margin:20pt 0 6pt}h3{font-size:13pt;margin:14pt 0 4pt}
p{margin:0 0 9pt}ul,ol{margin:0 0 9pt;padding-left:18pt}li{margin:2pt 0}blockquote{border-left:3pt solid #c7cbe0;margin:0 0 9pt;padding:2pt 0 2pt 10pt;color:#4a5065}
table{border-collapse:collapse;margin:6pt 0 12pt;width:100%;font-size:10pt}th,td{border:1px solid #d6d9e6;padding:5pt 7pt;text-align:left;vertical-align:top}th{background:#f1f3f9}
a{color:#2f5ee0}code{font-family:Consolas,monospace;background:#f1f3f9;padding:0 3pt;border-radius:3pt}
.slide{width:100%;height:100vh;box-sizing:border-box;padding:46pt 56pt;page-break-after:always;display:flex;flex-direction:column;justify-content:center}
.slide h1{font-size:30pt}.slide li,.slide p{font-size:17pt}"""


def blocks_html(bl: list[dict]) -> str:
    out, lst = [], None
    for b in bl:
        kind = "ul" if b["t"] == "li" else "ol" if b["t"] == "ol" else None
        if lst and kind != lst:
            out.append(f"</{lst}>"); lst = None
        if kind and not lst:
            out.append(f"<{kind}>"); lst = kind
        if b["t"] == "h":
            out.append(f"<h{min(b['level'], 3)}>{inline_html(b['text'])}</h{min(b['level'], 3)}>")
        elif kind:
            out.append(f"<li>{inline_html(b['text'])}</li>")
        elif b["t"] == "quote":
            out.append(f"<blockquote>{inline_html(b['text'])}</blockquote>")
        elif b["t"] == "table":
            rows = b["rows"]
            out.append("<table>" + "".join("<tr>" + "".join(f"<{'th' if i == 0 else 'td'}>{inline_html(c)}</{'th' if i == 0 else 'td'}>" for c in r) + "</tr>"
                                           for i, r in enumerate(rows)) + "</table>")
        else:
            out.append(f"<p>{inline_html(b['text'])}</p>")
    if lst:
        out.append(f"</{lst}>")
    return "".join(out)


async def to_pdf(title: str, md: str, deck: bool = False) -> bytes:
    from skills.pdf_render import render_pdf
    if deck:
        body = "".join(f'<section class="slide">{"<h1>" + inline_html(s["title"]) + "</h1>" if s["title"] else ""}{blocks_html(s["blocks"])}</section>' for s in slides(md))
    else:
        bl = blocks(md)
        body = ("" if bl and bl[0]["t"] == "h" else f"<h1>{html.escape(title)}</h1>") + blocks_html(bl)
    doc = f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title><style>{CSS}</style></head><body>{body}</body></html>"
    fd, path = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        await render_pdf(doc, path, landscape=deck)
        with open(path, "rb") as f:
            return f.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


# ── sheets ───────────────────────────────────────────────────────────────────
def to_xlsx(title: str, rows: list[list]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = _safe(title)[:31] or "Sheet1"
    for r in rows or []:
        ws.append([_num(c) for c in r])
    if rows:
        for c in ws[1]:
            c.font = Font(bold=True)
            c.fill = PatternFill("solid", fgColor="EEF1F8")
        for col in ws.columns:
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
        ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _num(v):
    s = str(v if v is not None else "").strip()
    if re.fullmatch(r"-?\d+", s) and len(s) < 15 and not (s.startswith("0") and len(s) > 1):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+", s):
        return float(s)
    return s


def to_csv(rows: list[list]) -> bytes:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows or [])
    return buf.getvalue().encode("utf-8-sig")


# ── decks ────────────────────────────────────────────────────────────────────
def to_pptx(title: str, md: str) -> bytes:
    from pptx import Presentation
    from pptx.util import Inches, Pt
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    sl = slides(md) or [{"title": title, "blocks": []}]
    for i, s in enumerate(sl):
        layout = prs.slide_layouts[0 if i == 0 and not s["blocks"] else 1]
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = plain(s["title"] or (title if i == 0 else ""))
        if len(slide.placeholders) > 1 and s["blocks"]:
            body = slide.placeholders[1].text_frame
            body.clear()
            first = True
            for b in s["blocks"]:
                if b["t"] == "table":
                    lines = [" | ".join(r) for r in b["rows"]]
                else:
                    lines = [b["text"]]
                for ln in lines:
                    p = body.paragraphs[0] if first else body.add_paragraph()
                    first = False
                    p.text = plain(ln)
                    p.level = 0
                    for r in p.runs:
                        r.font.size = Pt(22 if b["t"] in ("li", "ol") else 20)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


MIME = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "pdf": "application/pdf", "csv": "text/csv", "md": "text/markdown", "txt": "text/plain"}
FORMATS = {"doc": ("docx", "pdf", "md", "txt"), "report": ("docx", "pdf", "md", "txt"), "sheet": ("xlsx", "csv"), "deck": ("pptx", "pdf", "md")}


async def export(asset: dict, fmt: str) -> tuple[bytes, str, str]:
    kind = asset.get("kind")
    if fmt not in FORMATS.get(kind, ()):
        raise ValueError(f"A {kind} can't be exported as {fmt}.")
    m = asset.get("meta") or {}
    title = asset.get("title") or "Document"
    md = m.get("md") or ""
    if kind == "sheet":
        rows = m.get("rows") or []
        data = to_xlsx(title, rows) if fmt == "xlsx" else to_csv(rows)
    elif fmt == "docx":
        data = to_docx(title, md)
    elif fmt == "pptx":
        data = to_pptx(title, md)
    elif fmt == "pdf":
        data = await to_pdf(title, md, deck=kind == "deck")
    else:
        data = (md if fmt == "md" else "\n".join(plain(b.get("text") or " | ".join(" ".join(r) for r in b.get("rows", []))) for b in blocks(md))).encode("utf-8")
    return data, f"{_safe(title)}.{fmt}", MIME[fmt]
