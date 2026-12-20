"""Exports for Studio items: the slide deck page (viewer + PDF), PPTX,
report PDF/DOCX/Markdown, flashcards CSV (Anki), quiz/table CSV & Excel,
and notebook Markdown."""

from __future__ import annotations

import csv
import html as _h
import io
import os
import re

SANS = "'Inter','Segoe UI Variable Display','Segoe UI',Arial,sans-serif"
SERIF = "Georgia,'Times New Roman',serif"

DECK_THEMES = {
    "paper": dict(bg="#fbfaf7", fg="#16161b", muted="#5f5f6b", accent="#6b5cff", soft="rgba(107,92,255,.10)", card="#ffffff", head=SANS),
    "night": dict(bg="#0f1117", fg="#f1f1f4", muted="#a3a3b2", accent="#8b7fff", soft="rgba(139,127,255,.16)", card="#181a22", head=SANS),
    "ocean": dict(bg="#f2f8fb", fg="#0b2a3a", muted="#4b6878", accent="#0ea5c4", soft="rgba(14,165,196,.12)", card="#ffffff", head=SANS),
    "classic": dict(bg="#fffdf7", fg="#1f1b16", muted="#6b6257", accent="#b4541f", soft="rgba(180,84,31,.10)", card="#ffffff", head=SERIF),
    "forest": dict(bg="#f3f7f2", fg="#13281c", muted="#4e6656", accent="#15803d", soft="rgba(21,128,61,.12)", card="#ffffff", head=SANS),
}


def _e(s) -> str:
    return _h.escape(str(s or "").strip())


def inline(s: str) -> str:
    s = _e(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    out, lst, table = [], None, []

    def close_list():
        nonlocal lst
        if lst:
            out.append(f"</{lst}>")
            lst = None

    def flush_table():
        nonlocal table
        if table:
            rows = [r for r in table if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            if cells:
                h = "".join(f"<th>{inline(c)}</th>" for c in cells[0])
                b = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in cells[1:])
                out.append(f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>")
            table = []
    for line in (md or "").splitlines():
        if line.strip().startswith("|"):
            close_list()
            table.append(line)
            continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            close_list()
            n = len(m.group(1))
            out.append(f"<h{n}>{inline(m.group(2))}</h{n}>")
            continue
        m = re.match(r"^\s*[-*•]\s+(.*)", line)
        if m:
            if lst != "ul":
                close_list()
                out.append("<ul>")
                lst = "ul"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        m = re.match(r"^\s*\d+[.)]\s+(.*)", line)
        if m:
            if lst != "ol":
                close_list()
                out.append("<ol>")
                lst = "ol"
            out.append(f"<li>{inline(m.group(1))}</li>")
            continue
        close_list()
        if re.match(r"^\s*(---|\*\*\*)\s*$", line):
            out.append("<hr>")
        elif line.strip().startswith(">"):
            out.append(f"<blockquote>{inline(line.strip()[1:])}</blockquote>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    close_list()
    flush_table()
    return "\n".join(out)


# ── slide deck ────────────────────────────────────────────────────────
def _bullets(items) -> str:
    items = [x for x in (items or []) if str(x).strip()]
    return "<ul>" + "".join(f"<li>{inline(x)}</li>" for x in items) + "</ul>" if items else ""


def slide_html(s: dict, k: int, total: int, title: str) -> str:
    lay = s.get("layout") or "bullets"
    t = inline(s.get("title"))
    foot = f'<div class="foot"><span>{_e(title)}</span><span>{k + 1} / {total}</span></div>'
    if lay == "title":
        inner = f'<div class="hero"><div class="bar"></div><h1>{t}</h1><p class="sub">{inline(s.get("subtitle"))}</p></div>'
        foot = ""
    elif lay == "section":
        inner = f'<div class="hero sec"><span class="kick">Section</span><h1>{t}</h1><p class="sub">{inline(s.get("subtitle"))}</p></div>'
    elif lay == "two_col":
        L, R = s.get("left") or {}, s.get("right") or {}
        inner = (f'<h2>{t}</h2><div class="cols"><div class="col"><h3>{inline(L.get("heading"))}</h3>{_bullets(L.get("bullets"))}</div>'
                 f'<div class="col"><h3>{inline(R.get("heading"))}</h3>{_bullets(R.get("bullets"))}</div></div>')
    elif lay == "stat":
        st = s.get("stat") or {}
        inner = (f'<h2>{t}</h2><div class="statw"><div class="stat"><b>{_e(st.get("value"))}</b><span>{inline(st.get("label"))}</span></div>'
                 f'<div class="body"><p>{inline(s.get("body"))}</p>{_bullets(s.get("bullets"))}</div></div>')
    elif lay == "quote":
        inner = f'<div class="quote"><div class="qm">“</div><blockquote>{inline(s.get("quote") or s.get("title"))}</blockquote><cite>{inline(s.get("by"))}</cite></div>'
    else:
        body = f'<p class="lead">{inline(s.get("body"))}</p>' if s.get("body") else ""
        inner = f'<h2>{t}</h2>{body}{_bullets(s.get("bullets"))}'
    return f'<section class="slide l-{_e(lay)}" id="s{k}" data-i="{k}">{inner}{foot}</section>'


def deck_html(data: dict, theme: str = "paper", viewer: bool = False) -> str:
    th = DECK_THEMES.get(theme, DECK_THEMES["paper"])
    slides = data.get("slides") or []
    title = data.get("title") or "Slides"
    body = "\n".join(slide_html(s, k, len(slides), title) for k, s in enumerate(slides))
    css = f"""
@page{{size:1280px 720px;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{background:{'#e9e7e2' if viewer else th['bg']}}}
body{{font-family:{SANS};color:{th['fg']};-webkit-font-smoothing:antialiased}}
.deck{{{'display:flex;flex-direction:column;align-items:center;gap:24px;padding:24px 0;transform-origin:top center' if viewer else ''}}}
.slide{{position:relative;width:1280px;height:720px;overflow:hidden;background:{th['bg']};padding:72px 88px 80px;page-break-after:always;break-after:page;
  {'box-shadow:0 1px 3px rgba(0,0,0,.08),0 20px 50px -24px rgba(0,0,0,.35);border-radius:10px' if viewer else ''}}}
.slide::before{{content:"";position:absolute;right:-140px;top:-160px;width:420px;height:420px;border-radius:50%;background:{th['soft']}}}
h1{{font-family:{th['head']};font-size:72px;line-height:1.04;letter-spacing:-0.035em;font-weight:{400 if th['head'] == SERIF else 700};max-width:1000px;text-wrap:balance}}
h2{{font-family:{th['head']};font-size:46px;line-height:1.1;letter-spacing:-0.03em;font-weight:{400 if th['head'] == SERIF else 700};margin-bottom:34px;max-width:1050px;text-wrap:balance;position:relative}}
h3{{font-size:26px;font-weight:650;margin-bottom:16px;color:{th['accent']}}}
.sub{{margin-top:22px;font-size:28px;line-height:1.35;color:{th['muted']};max-width:900px}}
.lead{{font-size:26px;line-height:1.45;color:{th['muted']};margin-bottom:22px;max-width:1040px}}
ul{{list-style:none;display:flex;flex-direction:column;gap:18px;position:relative}}
li{{position:relative;padding-left:36px;font-size:27px;line-height:1.38}}
li::before{{content:"";position:absolute;left:4px;top:.55em;width:12px;height:12px;border-radius:4px;background:{th['accent']}}}
strong{{color:{th['accent']};font-weight:650}}
.hero{{position:absolute;left:88px;right:88px;top:0;bottom:0;display:flex;flex-direction:column;justify-content:center}}
.bar{{width:120px;height:8px;border-radius:99px;background:{th['accent']};margin-bottom:34px}}
.kick{{font-size:22px;font-weight:600;color:{th['accent']};margin-bottom:14px}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:36px}}
.col{{background:{th['card']};border-radius:18px;padding:30px 32px;box-shadow:0 0 0 1px rgba(0,0,0,.06)}}
.col li{{font-size:24px}}
.statw{{display:grid;grid-template-columns:380px 1fr;gap:56px;align-items:center}}
.stat{{background:{th['card']};border-radius:22px;padding:40px 36px;box-shadow:0 0 0 1px rgba(0,0,0,.06)}}
.stat b{{display:block;font-family:{th['head']};font-size:96px;line-height:1;letter-spacing:-0.04em;color:{th['accent']}}}
.stat span{{display:block;margin-top:14px;font-size:24px;color:{th['muted']}}}
.body p{{font-size:27px;line-height:1.45;margin-bottom:18px}}
.quote{{position:absolute;left:120px;right:120px;top:0;bottom:0;display:flex;flex-direction:column;justify-content:center}}
.qm{{font-family:{SERIF};font-size:180px;line-height:.6;color:{th['accent']};height:90px}}
blockquote{{font-family:{SERIF};font-size:50px;line-height:1.22;letter-spacing:-0.015em}}
cite{{margin-top:30px;font-style:normal;font-size:24px;color:{th['muted']}}}
.foot{{position:absolute;left:88px;right:88px;bottom:34px;display:flex;justify-content:space-between;font-size:17px;color:{th['muted']}}}
"""
    fit = """<script>
// shrink any slide whose text overflows
document.querySelectorAll('.slide').forEach(function(s){var f=1;var kids=s.querySelectorAll('h2,ul,.lead,.cols,.statw,blockquote');
for(var i=0;i<14&&s.scrollHeight>720;i++){f*=0.94;kids.forEach(function(k){k.style.fontSize='';k.style.zoom=f;});}});
""" + ("""
function fitDeck(){var d=document.querySelector('.deck');var z=Math.min(1,(innerWidth-32)/1280);d.style.zoom=z;}
addEventListener('resize',fitDeck);fitDeck();
addEventListener('message',function(e){var m=e.data||{};if(m.type==='goto'){var el=document.getElementById('s'+m.i);if(el)el.scrollIntoView({behavior:'smooth',block:'center'});}});
var io=new IntersectionObserver(function(es){es.forEach(function(x){if(x.isIntersecting&&x.intersectionRatio>.6)parent.postMessage({type:'slide',i:+x.target.dataset.i},'*');});},{threshold:[.6]});
document.querySelectorAll('.slide').forEach(function(s){io.observe(s);});
""" if viewer else "") + "</script>"
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{_e(title)}</title><style>{css}</style></head>'
            f'<body><div class="deck">{body}</div>{fit}</body></html>')


def deck_pptx(data: dict, theme: str, out: str) -> str:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Emu, Pt
    th = DECK_THEMES.get(theme, DECK_THEMES["paper"])

    def rgb(h):
        h = h.lstrip("#")
        return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(12192000), Emu(6858000)
    blank = prs.slide_layouts[6]
    W, H = prs.slide_width, prs.slide_height
    px = lambda v: Emu(int(v * 9525))           # noqa: E731  (1280px canvas → EMU)

    def box(slide, x, y, w, h, text, size, bold=False, color=None, font=None):
        tb = slide.shapes.add_textbox(px(x), px(y), px(w), px(h))
        tf = tb.text_frame
        tf.word_wrap = True
        lines = text if isinstance(text, list) else [text]
        for k, ln in enumerate(lines):
            p = tf.paragraphs[0] if k == 0 else tf.add_paragraph()
            r = p.add_run()
            r.text = re.sub(r"\*\*(.+?)\*\*", r"\1", str(ln))
            r.font.size = Pt(size)
            r.font.bold = bold
            r.font.color.rgb = rgb(color or th["fg"])
            r.font.name = font or ("Georgia" if th["head"] == SERIF else "Segoe UI")
            p.space_after = Pt(size * 0.5)
        return tb

    def bullets(slide, x, y, w, h, items, size=20):
        items = [i for i in (items or []) if str(i).strip()]
        if items:
            box(slide, x, y, w, h, [f"•  {i}" for i in items], size)
    slides = data.get("slides") or []
    for k, s in enumerate(slides):
        sl = prs.slides.add_slide(blank)
        bg = sl.background.fill
        bg.solid()
        bg.fore_color.rgb = rgb(th["bg"])
        lay = s.get("layout") or "bullets"
        if lay in ("title", "section"):
            bar = sl.shapes.add_shape(1, px(88), px(250), px(120), px(8))
            bar.fill.solid()
            bar.fill.fore_color.rgb = rgb(th["accent"])
            bar.line.fill.background()
            box(sl, 88, 280, 1100, 200, s.get("title", ""), 48, bold=True)
            if s.get("subtitle"):
                box(sl, 88, 470, 1000, 120, s["subtitle"], 22, color=th["muted"])
        elif lay == "quote":
            box(sl, 120, 220, 1040, 260, f"“{s.get('quote') or s.get('title', '')}”", 34, font="Georgia")
            if s.get("by"):
                box(sl, 120, 520, 900, 60, s["by"], 18, color=th["muted"])
        else:
            box(sl, 88, 60, 1100, 110, s.get("title", ""), 32, bold=True)
            if lay == "two_col":
                for j, side in enumerate((s.get("left") or {}, s.get("right") or {})):
                    x = 88 + j * 560
                    box(sl, x, 190, 520, 50, side.get("heading", ""), 20, bold=True, color=th["accent"])
                    bullets(sl, x, 250, 520, 400, side.get("bullets"), 17)
            elif lay == "stat":
                st = s.get("stat") or {}
                box(sl, 88, 210, 400, 140, st.get("value", ""), 60, bold=True, color=th["accent"])
                box(sl, 88, 360, 400, 100, st.get("label", ""), 18, color=th["muted"])
                box(sl, 540, 210, 650, 200, s.get("body", ""), 19)
                bullets(sl, 540, 400, 650, 260, s.get("bullets"), 18)
            else:
                y = 180
                if s.get("body"):
                    box(sl, 88, y, 1100, 100, s["body"], 19, color=th["muted"])
                    y += 110
                bullets(sl, 88, y, 1100, 700 - y - 60, s.get("bullets"), 20)
        if s.get("notes"):
            sl.notes_slide.notes_text_frame.text = str(s["notes"])
    prs.save(out)
    return out


async def deck_pdf(data: dict, theme: str, out: str) -> str:
    from skills.pdf_render import render_pdf
    await render_pdf(deck_html(data, theme, viewer=False), out)
    return out


# ── reports ───────────────────────────────────────────────────────────
def report_html(title: str, md: str) -> str:
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{_e(title)}</title><style>
@page{{size:A4;margin:20mm 18mm}}
body{{font-family:{SANS};color:#16161b;font-size:11.5pt;line-height:1.6}}
h1{{font-size:24pt;line-height:1.15;letter-spacing:-0.02em;margin:0 0 14pt}} h2{{font-size:15pt;margin:20pt 0 8pt;color:#3d34b0}}
h3{{font-size:12.5pt;margin:14pt 0 6pt}} p{{margin:0 0 8pt}} ul,ol{{margin:0 0 10pt 18pt}} li{{margin:2pt 0}}
table{{border-collapse:collapse;width:100%;margin:8pt 0 12pt;font-size:10pt}} th,td{{border:1px solid #ddd;padding:5pt 7pt;text-align:left;vertical-align:top}}
th{{background:#f3f1ff}} blockquote{{border-left:3px solid #6b5cff;padding-left:10pt;color:#555;margin:8pt 0}} strong{{color:#16161b}}
code{{font-family:Consolas,monospace;background:#f4f4f6;padding:0 3px;border-radius:3px}}
</style></head><body>{md_to_html(md)}</body></html>"""


def md_docx(title: str, md: str, out: str) -> str:
    import docx
    from docx.shared import Pt
    d = docx.Document()
    st = d.styles["Normal"]
    st.font.name = "Segoe UI"
    st.font.size = Pt(11)

    def runs(p, text):
        for k, part in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
            if part:
                r = p.add_run(part)
                r.bold = k % 2 == 1
    table = []

    def flush():
        nonlocal table
        rows = [r for r in table if not re.match(r"^\s*\|?\s*:?-{2,}", r)]
        cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
        if cells:
            t = d.add_table(rows=len(cells), cols=max(len(r) for r in cells))
            t.style = "Table Grid"
            for i, r in enumerate(cells):
                for j, c in enumerate(r):
                    t.cell(i, j).text = re.sub(r"\*\*(.+?)\*\*", r"\1", c)
        table = []
    for line in (md or "").splitlines():
        if line.strip().startswith("|"):
            table.append(line)
            continue
        if table:
            flush()
        m = re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            d.add_heading(re.sub(r"\*\*(.+?)\*\*", r"\1", m.group(2)), level=len(m.group(1)) - 1)
        elif re.match(r"^\s*[-*•]\s+", line):
            runs(d.add_paragraph(style="List Bullet"), re.sub(r"^\s*[-*•]\s+", "", line))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            runs(d.add_paragraph(style="List Number"), re.sub(r"^\s*\d+[.)]\s+", "", line))
        elif line.strip():
            runs(d.add_paragraph(), line.strip())
    if table:
        flush()
    d.save(out)
    return out


# ── tables ────────────────────────────────────────────────────────────
def to_csv(columns: list, rows: list) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(columns)
    w.writerows(rows)
    return ("﻿" + buf.getvalue()).encode("utf-8")


def to_xlsx(title: str, columns: list, rows: list, out: str) -> str:
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\\/*?:\[\]]", "", title)[:30] or "Table"
    ws.append(columns)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="EEEBFF")
    for r in rows:
        ws.append(r)
    for k, col in enumerate(columns, 1):
        width = max([len(str(col))] + [len(str(r[k - 1])) for r in rows if len(r) >= k])
        ws.column_dimensions[openpyxl.utils.get_column_letter(k)].width = min(60, max(10, width + 2))
    wb.save(out)
    return out


def safe_name(s: str) -> str:
    return (re.sub(r"[^\w\- ]+", "", s or "").strip() or "export")[:80]


def notebook_md(nb: dict, text_of) -> str:
    out = [f"# {nb['title']}", ""]
    g = nb.get("guide") or {}
    if g.get("summary"):
        out += ["## Overview", g["summary"], ""]
    out.append("## Sources")
    for s in nb["sources"]:
        out.append(f"- {s['title']}" + (f" — {s.get('url')}" if s.get("url") else ""))
    if nb.get("notes"):
        out += ["", "## Notes"]
        for n in nb["notes"]:
            out += ["", f"### {n['title']}", n.get("body", "")]
    return "\n".join(out)
