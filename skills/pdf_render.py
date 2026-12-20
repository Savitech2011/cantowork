"""
CantoWork — designed PDFs, rendered by Chromium

generate_document(file_type="pdf") builds an HTML page set from the agent's
blocks and prints it with headless Chromium (Playwright). Chromium shapes
every script properly (Sinhala, Tamil, Hindi, Arabic, CJK …), so text is
real, selectable type in good fonts — never text painted into an image.

Two shapes of content:

  • a document  — headings, paragraphs, tables, charts, images flowing over
                  as many pages as they need
  • pages       — {"type": "page", ...} blocks, one designed sheet each
                  (covers, posters, certificates): background image or
                  colour, an overlay, and blocks placed on it

Images are embedded as data URIs (scaled down to print size first), fonts
come from Google Fonts when online and fall back to the Windows script fonts
(Nirmala UI covers the Indic scripts) when not.
"""

from __future__ import annotations

import base64
import html
import io
import os
import re

from utils.logger import get_logger

log = get_logger(__name__)

PAGE_SIZES = {"A4": ("210mm", "297mm"), "A3": ("297mm", "420mm"), "A5": ("148mm", "210mm"),
              "LETTER": ("8.5in", "11in"), "LEGAL": ("8.5in", "14in")}

# Fonts the agent can name. Google families load when online; every stack
# ends in a local font that has the script.
GOOGLE_FONTS = {
    "Abhaya Libre": "Abhaya+Libre:wght@400;600;800",
    "Noto Serif Sinhala": "Noto+Serif+Sinhala:wght@400;600;800",
    "Noto Sans Sinhala": "Noto+Sans+Sinhala:wght@400;600;800",
    "Yaldevi": "Yaldevi:wght@400;600;700",
    "Gemunu Libre": "Gemunu+Libre:wght@400;600;800",
    "Noto Serif Tamil": "Noto+Serif+Tamil:wght@400;600;800",
    "Noto Sans Tamil": "Noto+Sans+Tamil:wght@400;600;800",
    "Noto Serif Devanagari": "Noto+Serif+Devanagari:wght@400;600;800",
    "Cinzel": "Cinzel:wght@400;600;800",
    "Cinzel Decorative": "Cinzel+Decorative:wght@400;700;900",
    "Playfair Display": "Playfair+Display:wght@400;600;800",
    "Cormorant Garamond": "Cormorant+Garamond:wght@400;600;700",
    "EB Garamond": "EB+Garamond:wght@400;600;800",
    "Inter": "Inter:wght@400;600;800",
    "Montserrat": "Montserrat:wght@400;600;800",
    "Poppins": "Poppins:wght@400;600;800",
    "Lora": "Lora:wght@400;600;700",
    "Merriweather": "Merriweather:wght@400;700;900",
    "Oswald": "Oswald:wght@400;600;700",
    "Bebas Neue": "Bebas+Neue",
    "Great Vibes": "Great+Vibes",
    "Dancing Script": "Dancing+Script:wght@400;700",
    "Noto Sans": "Noto+Sans:wght@400;600;800",
    "Noto Serif": "Noto+Serif:wght@400;600;800",
}
# Appended to every font stack so any script still renders offline.
_FALLBACK = ("'Noto Serif Sinhala', 'Abhaya Libre', 'Noto Serif Tamil', 'Nirmala UI', 'Iskoola Pota', "
             "'Latha', 'Segoe UI', 'Arial Unicode MS', serif")
DEFAULT_BODY = "Inter"
DEFAULT_HEAD = "Playfair Display"

_SINHALA = re.compile(r"[඀-෿]")
_TAMIL = re.compile(r"[஀-௿]")
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

MAX_IMAGE_PX = 2400            # longest side kept for print (≈ A4 at 290 dpi)


class RenderError(RuntimeError):
    pass


# ── helpers ──────────────────────────────────────────────────────────────
def _esc(s) -> str:
    return html.escape(str(s if s is not None else ""))


def _len(v, default: str = "") -> str:
    """12 → 12pt for fonts handled by caller; '80%' / '40mm' / '3in' pass through."""
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return f"{v}px"
    v = str(v).strip()
    return v if re.fullmatch(r"-?[\d.]+(px|pt|mm|cm|in|%|vh|vw|em|rem)", v) else (f"{v}px" if re.fullmatch(r"[\d.]+", v) else default)


def _pt(v, default: float) -> str:
    try:
        return f"{float(v)}pt"
    except (TypeError, ValueError):
        return f"{default}pt"


def _color(v, default: str = "") -> str:
    v = str(v or "").strip()
    if not v:
        return default
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}|[a-zA-Z]{3,20}|rgba?\([\d\s.,%]+\)|hsla?\([\d\s.,%deg]+\)", v):
        return v
    return default


def _safe_css(v: str) -> str:
    """Background / gradient strings from the agent, minus anything that can
    break out of the declaration or pull remote resources."""
    v = str(v or "")
    if re.search(r"[;{}<>]|url\s*\(|expression|@import|javascript:", v, re.I):
        return ""
    return v[:400]


def _font_stack(name: str | None, text: str = "", heading: bool = False) -> tuple[str, set]:
    used = set()
    stack = []
    if name:
        for part in str(name).split(","):
            fam = part.strip().strip("'\"")
            if fam:
                stack.append(f"'{fam}'")
                if fam in GOOGLE_FONTS:
                    used.add(fam)
    if _SINHALA.search(text or ""):
        stack += ["'Abhaya Libre'", "'Noto Serif Sinhala'"]
        used |= {"Abhaya Libre", "Noto Serif Sinhala"}
    elif _TAMIL.search(text or ""):
        stack += ["'Noto Serif Tamil'"]
        used.add("Noto Serif Tamil")
    elif _DEVANAGARI.search(text or ""):
        stack += ["'Noto Serif Devanagari'"]
        used.add("Noto Serif Devanagari")
    if not stack:
        fam = DEFAULT_HEAD if heading else DEFAULT_BODY
        stack.append(f"'{fam}'")
        used.add(fam)
    return ", ".join(stack + [_FALLBACK]), used


def resolve_image(path: str) -> str | None:
    """Accepts absolute paths, ~ paths, file:// URLs and bare names from the
    agent's own image folders."""
    if not path:
        return None
    p = str(path).strip().strip("\"'")
    if p.lower().startswith("file:///"):
        p = p[8:]
    p = os.path.expanduser(p.replace("/", os.sep) if os.name == "nt" else p)
    if os.path.isfile(p):
        return p
    name = os.path.basename(p)
    candidates = [os.path.join(os.getcwd(), name), os.path.join(os.getcwd(), "Documents", name),
                  os.path.join(os.getcwd(), "generated_images", name)]
    try:
        from utils.paths import get_data_dir
        candidates.append(os.path.join(get_data_dir(), "generated_images", name))
    except Exception:
        pass
    try:
        from utils.paths import get_media_dir
        candidates.append(os.path.join(get_media_dir("generated_images"), name))
    except Exception:
        pass
    return next((c for c in candidates if os.path.isfile(c)), None)


def image_data_uri(path: str) -> str:
    """Scale to print size and inline. PNG keeps transparency; photos go JPEG."""
    from PIL import Image
    with Image.open(path) as im:
        im.load()
        if max(im.size) > MAX_IMAGE_PX:
            im.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))
        buf = io.BytesIO()
        has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
        if has_alpha:
            im.save(buf, "PNG", optimize=True)
            mime = "image/png"
        else:
            im.convert("RGB").save(buf, "JPEG", quality=90, optimize=True)
            mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()


# ── blocks → HTML ────────────────────────────────────────────────────────
class _Builder:
    def __init__(self):
        self.fonts: set = {DEFAULT_BODY, DEFAULT_HEAD}
        self.warnings: list[str] = []
        self.images = 0

    def text_style(self, item: dict, heading: bool, default_size: float) -> str:
        stack, used = _font_stack(item.get("font"), item.get("text", ""), heading)
        self.fonts |= used
        css = [f"font-family:{stack}", f"font-size:{_pt(item.get('size') or item.get('font_size'), default_size)}"]
        col = _color(item.get("color"))
        if col:
            css.append(f"color:{col}")
        align = str(item.get("align") or item.get("alignment") or "").lower()
        if align in ("left", "center", "right", "justify"):
            css.append(f"text-align:{align}")
        w = str(item.get("weight") or ("bold" if item.get("bold") else "")).lower()
        if w in ("bold", "800", "700", "600", "900"):
            css.append(f"font-weight:{'800' if w == 'bold' else w}")
        elif w in ("normal", "400", "300"):
            css.append(f"font-weight:{'400' if w == 'normal' else w}")
        if item.get("italic"):
            css.append("font-style:italic")
        if item.get("letter_spacing") is not None:
            css.append(f"letter-spacing:{_len(item.get('letter_spacing'), '0')}")
        if item.get("shadow"):
            sh = item["shadow"] if isinstance(item["shadow"], str) and _safe_css(item["shadow"]) else "0 2px 10px rgba(0,0,0,.45)"
            css.append(f"text-shadow:{sh}")
        if item.get("uppercase"):
            css.append("text-transform:uppercase")
        for k, prop in (("margin_top", "margin-top"), ("margin_bottom", "margin-bottom"), ("spacing_after", "margin-bottom")):
            if item.get(k) is not None:
                css.append(f"{prop}:{_len(item.get(k), '0')}")
        return ";".join(css)

    def block(self, item) -> str:
        if isinstance(item, str):
            item = {"type": "paragraph", "text": item}
        if not isinstance(item, dict):
            return ""
        t = str(item.get("type") or ("image" if item.get("path") else "paragraph")).lower()
        if t in ("heading", "title", "h1", "h2", "h3"):
            level = int(item.get("level") or {"h1": 1, "h2": 2, "h3": 3}.get(t, 1))
            level = min(max(level, 1), 4)
            size = {1: 30, 2: 22, 3: 17, 4: 14}[level]
            return f'<h{level} style="{self.text_style(item, True, size)}">{_esc(item.get("text"))}</h{level}>'
        if t in ("paragraph", "text", "p"):
            txt = _esc(item.get("text")).replace("\n", "<br>")
            if not txt:
                return f'<div style="height:{_len(item.get("spacing_after"), "12px")}"></div>'
            return f'<p style="{self.text_style(item, False, 12)}">{txt}</p>'
        if t in ("list", "bullets"):
            items = "".join(f"<li>{_esc(x)}</li>" for x in (item.get("items") or []))
            tag = "ol" if item.get("ordered") else "ul"
            return f'<{tag} style="{self.text_style(item, False, 12)}">{items}</{tag}>'
        if t == "image":
            return self.image(item)
        if t in ("spacer", "space"):
            return f'<div style="height:{_len(item.get("height"), "24px")}"></div>'
        if t in ("divider", "rule", "ornament"):
            col = _color(item.get("color"), "currentColor")
            return f'<div class="rule" style="color:{col}"><span></span><i>❖</i><span></span></div>'
        if t == "table":
            return self.table(item)
        if t == "chart":
            return self.chart(item)
        if t in ("page_break", "pagebreak", "break"):
            return '<div class="page-break"></div>'
        if t == "quote":
            return f'<blockquote style="{self.text_style(item, False, 13)}">{_esc(item.get("text"))}</blockquote>'
        self.warnings.append(f"Unknown block type '{t}' was skipped.")
        return ""

    def image(self, item: dict) -> str:
        src = resolve_image(item.get("path") or item.get("src") or item.get("image") or "")
        if not src:
            self.warnings.append(f"Image not found: {item.get('path') or item.get('src')!s} — it was left out.")
            return ""
        try:
            uri = image_data_uri(src)
        except Exception as e:
            self.warnings.append(f"Couldn't read image {os.path.basename(src)}: {e}")
            return ""
        self.images += 1
        w = _len(item.get("width"), "100%")
        h = _len(item.get("height"), "")
        fit = "contain" if str(item.get("fit") or "").lower() == "contain" else "cover"
        css = [f"width:{w}", f"object-fit:{fit}"]
        if h:
            css.append(f"height:{h}")
        if item.get("radius") is not None:
            css.append(f"border-radius:{_len(item.get('radius'), '0')}")
        if item.get("border"):
            col = _color(item.get("border_color"), "#c9a14a")
            css.append(f"border:{_len(item.get('border_width'), '3px')} solid {col}")
        if item.get("shadow", True):
            css.append("box-shadow:0 10px 30px rgba(0,0,0,.35)")
        align = str(item.get("align") or item.get("alignment") or "center").lower()
        just = {"left": "flex-start", "right": "flex-end"}.get(align, "center")
        cap = item.get("caption")
        cap_html = (f'<figcaption style="{self.text_style({**item, "text": cap, "size": item.get("caption_size") or 10}, False, 10)}">'
                    f'{_esc(cap)}</figcaption>') if cap else ""
        return (f'<figure style="display:flex;flex-direction:column;align-items:{just};margin:0">'
                f'<img src="{uri}" style="{";".join(css)}" alt="">{cap_html}</figure>')

    def table(self, item: dict) -> str:
        headers = item.get("headers") or []
        rows = item.get("rows") or []
        style = self.text_style(item, False, 10.5)
        head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
        body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>" for r in rows if isinstance(r, (list, tuple)))
        return f'<table style="{style}">' + (f"<thead><tr>{head}</tr></thead>" if head else "") + f"<tbody>{body}</tbody></table>"

    def chart(self, item: dict) -> str:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            data = item.get("data") or {}
            labels = list(data.get("labels") or [])
            values = list(data.get("values") or [])
            fig, ax = plt.subplots(figsize=(7, 3.6), dpi=180)
            kind = str(item.get("chart_type") or "bar").lower()
            if kind == "pie":
                ax.pie(values, labels=labels, autopct="%1.0f%%")
            elif kind == "line":
                ax.plot(labels, values, marker="o", color="#4f46e5")
            else:
                ax.bar(labels, values, color="#4f46e5")
            ax.set_title(str(item.get("title") or ""))
            fig.tight_layout()
            buf = io.BytesIO()
            fig.savefig(buf, format="png")
            plt.close(fig)
            uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
            return f'<figure style="margin:8px 0"><img src="{uri}" style="width:100%" alt=""></figure>'
        except Exception as e:
            self.warnings.append(f"Chart skipped: {e}")
            return ""

    def page(self, item: dict) -> str:
        """One designed sheet: background, overlay, frame and positioned content."""
        css = []
        bg_img = resolve_image(item.get("background_image") or "")
        if item.get("background_image") and not bg_img:
            self.warnings.append(f"Background image not found: {item.get('background_image')}")
        bg = _safe_css(item.get("background") or "")
        if bg and resolve_image(bg):            # a path passed as `background`
            bg_img, bg = resolve_image(bg), ""
        layers = []
        if bg_img:
            try:
                layers.append(f'<div class="pg-bg" style="background-image:url(\'{image_data_uri(bg_img)}\')"></div>')
                self.images += 1
            except Exception as e:
                self.warnings.append(f"Couldn't read background {os.path.basename(bg_img)}: {e}")
        if bg:
            css.append(f"background:{bg}")
        overlay = _safe_css(item.get("overlay") or "")
        if overlay:
            layers.append(f'<div class="pg-ov" style="background:{overlay}"></div>')
        if item.get("frame") or item.get("border"):
            col = _color(item.get("frame_color") or item.get("border_color"), "#c9a14a")
            layers.append(f'<div class="pg-frame" style="border-color:{col}"></div>')
        align = str(item.get("align") or item.get("vertical_align") or "top").lower()
        justify = {"center": "center", "middle": "center", "bottom": "flex-end", "spread": "space-between"}.get(align, "flex-start")
        pad = _len(item.get("padding"), "18mm")
        gap = _len(item.get("gap"), "8mm")
        color = _color(item.get("color"))
        inner = "".join(self.block(b) for b in (item.get("blocks") or item.get("content") or []))
        return (f'<section class="page designed" style="{";".join(css)}">' + "".join(layers) +
                f'<div class="pg-body" style="padding:{pad};justify-content:{justify};gap:{gap};'
                f'{"color:" + color if color else ""}">{inner}</div></section>')


def build_html(title: str, structure, *, page_size: str = "A4", landscape: bool = False,
               show_title: bool | None = None, page_numbers: bool | None = None) -> tuple[str, _Builder]:
    b = _Builder()
    items = structure if isinstance(structure, list) else [structure]
    pages_mode = any(isinstance(x, dict) and str(x.get("type", "")).lower() == "page" for x in items)
    w, h = PAGE_SIZES.get(str(page_size or "A4").upper(), PAGE_SIZES["A4"])
    if landscape:
        w, h = h, w

    if pages_mode:
        # Loose blocks between pages become their own plain page.
        parts, loose = [], []
        for x in items:
            if isinstance(x, dict) and str(x.get("type", "")).lower() == "page":
                if loose:
                    parts.append(b.page({"blocks": loose}))
                    loose = []
                parts.append(b.page(x))
            else:
                loose.append(x)
        if loose:
            parts.append(b.page({"blocks": loose}))
        body = "".join(parts)
    else:
        show_title = True if show_title is None else show_title
        head = (f'<h1 class="doc-title" style="{b.text_style({"text": title}, True, 26)}">{_esc(title)}</h1>'
                if show_title and title else "")
        body = f'<main class="flow">{head}{"".join(b.block(x) for x in items)}</main>'

    numbers = (not pages_mode) if page_numbers is None else page_numbers
    fams = "&".join(f"family={GOOGLE_FONTS[f]}" for f in sorted(b.fonts) if f in GOOGLE_FONTS)
    font_link = (f'<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
                 f'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?{fams}&display=block">') if fams else ""
    margin = "0" if pages_mode else "18mm 16mm 20mm"
    css = f"""
@page {{ size: {w} {h}; margin: {margin}; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; }}
body {{ font-family: '{DEFAULT_BODY}', {_FALLBACK}; color: #1f2328; font-size: 12pt; line-height: 1.45;
       -webkit-print-color-adjust: exact; print-color-adjust: exact; text-rendering: geometricPrecision; }}
h1, h2, h3, h4 {{ margin: 0 0 .35em; line-height: 1.15; font-family: '{DEFAULT_HEAD}', {_FALLBACK}; }}
p {{ margin: 0 0 .7em; }}
figure img {{ display: block; max-width: 100%; }}
figcaption {{ margin-top: 6px; opacity: .85; }}
table {{ width: 100%; border-collapse: collapse; margin: 8px 0 14px; }}
th {{ background: #1f2a44; color: #fff; text-align: left; padding: 7px 9px; font-weight: 600; }}
td {{ padding: 6px 9px; border-bottom: 1px solid #d9dde3; }}
tr:nth-child(even) td {{ background: #f6f7f9; }}
blockquote {{ margin: 10px 0; padding: 8px 14px; border-left: 3px solid #c9a14a; font-style: italic; }}
.page-break {{ break-after: page; }}
.rule {{ display: flex; align-items: center; gap: 10px; margin: 6px 0; }}
.rule span {{ flex: 1; height: 1px; background: currentColor; opacity: .6; }}
.rule i {{ font-style: normal; font-size: 12pt; opacity: .8; }}
.page {{ position: relative; width: {w}; height: {h}; overflow: hidden; break-after: page; page-break-after: always; }}
.page:last-child {{ break-after: auto; page-break-after: auto; }}
.pg-bg, .pg-ov {{ position: absolute; inset: 0; }}
.pg-bg {{ background-size: cover; background-position: center; }}
.pg-frame {{ position: absolute; inset: 9mm; border: 2.5px solid; outline: 1px solid; outline-offset: 3px;
             outline-color: inherit; border-radius: 2px; pointer-events: none; }}
.pg-body {{ position: relative; height: 100%; display: flex; flex-direction: column; }}
.pg-body > * {{ margin-left: 0; margin-right: 0; }}
"""
    page_num_css = ""
    if numbers and not pages_mode:
        page_num_css = "@page { @bottom-center { content: counter(page); font-size: 9pt; color: #888; } }"
    doc = (f'<!doctype html><html><head><meta charset="utf-8"><title>{_esc(title)}</title>{font_link}'
           f'<style>{css}{page_num_css}</style></head><body>{body}</body></html>')
    return doc, b


async def render_pdf(html_doc: str, out_path: str, *, page_size: str = "A4", landscape: bool = False,
                     page_numbers: bool = False) -> int:
    """Print the HTML with headless Chromium. Returns the page count."""
    from playwright.async_api import async_playwright
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    async with async_playwright() as pw:
        try:
            browser = await pw.chromium.launch()
        except Exception as e:
            raise RenderError(f"Chromium isn't available for PDF rendering ({e}). Run: python -m playwright install chromium")
        try:
            page = await browser.new_page()
            try:
                await page.set_content(html_doc, wait_until="networkidle", timeout=45000)
            except Exception:
                # offline: Google Fonts never answer — local fonts take over
                await page.set_content(html_doc, wait_until="load", timeout=30000)
            try:
                await page.evaluate("document.fonts.ready.then(() => true)")
            except Exception:
                pass
            opts = {"path": out_path, "print_background": True, "prefer_css_page_size": True}
            if page_numbers:
                opts.update(display_header_footer=True, header_template="<span></span>",
                            footer_template='<div style="width:100%;text-align:center;font-size:8pt;color:#888">'
                                            '<span class="pageNumber"></span></div>',
                            margin={"top": "18mm", "bottom": "20mm", "left": "16mm", "right": "16mm"})
            await page.pdf(**opts)
        finally:
            await browser.close()
    try:
        from pypdf import PdfReader
        return len(PdfReader(out_path).pages)
    except Exception:
        return 0


async def preview_png(pdf_html: str, out_png: str, page_index: int = 0) -> str | None:
    """Screenshot one page of the HTML (for the agent to check its work)."""
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            try:
                page = await browser.new_page(viewport={"width": 794, "height": 1123})
                try:
                    await page.set_content(pdf_html, wait_until="networkidle", timeout=45000)
                except Exception:
                    await page.set_content(pdf_html, wait_until="load", timeout=30000)
                sheets = await page.query_selector_all("section.page")
                target = sheets[page_index] if len(sheets) > page_index else None
                if target:
                    await target.screenshot(path=out_png)
                else:
                    await page.screenshot(path=out_png, full_page=False)
            finally:
                await browser.close()
        return out_png
    except Exception as e:
        log.debug("preview failed: %s", e)
        return None
