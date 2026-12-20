"""
Files the agent makes (PDF, Word, Excel, slides, CSV …) shown in the chat.

During a turn every tool call and the final reply are scanned for paths to
documents that were written while the turn ran. Each one is registered under
a short id (kept in <user dir>/outputs.json) so the app can show it as a
card, preview it in the side panel, save a copy or send it to Google Drive
without ever showing the user a raw file path.
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import mimetypes
import os
import re
import threading
import time
import zipfile

_LOCK = threading.RLock()
_ID_RE = re.compile(r"^[a-f0-9]{12}$")
_MAX_INDEX = 3000

DOC_EXTS = {
    "pdf", "docx", "doc", "rtf", "odt", "xlsx", "xlsm", "xls", "ods", "csv", "tsv",
    "pptx", "ppt", "odp", "txt", "md", "json", "html", "htm", "xml", "svg", "zip",
    "png", "jpg", "jpeg", "webp", "gif",
}
# Video and audio become cards only when a tool hands them over explicitly
# (metadata deliver=[...]), so a path merely mentioned in passing doesn't.
MEDIA_EXTS = {"mp4", "mov", "webm", "mkv", "m4v", "avi", "mp3", "wav", "m4a", "aac", "ogg", "flac", "opus"}
_EXT_ALT = "|".join(sorted(DOC_EXTS, key=len, reverse=True))
# C:\Users\me\My Docs\report.pdf · C:/x/y.xlsx · /home/me/a.csv · ~/a.docx
_PATH_RE = re.compile(
    rf"(?:[A-Za-z]:[\\/]|\\\\|~[\\/]|(?<![\w.])/)[^\n<>\"|?*`]*?\.(?:{_EXT_ALT})\b",
    re.I)
_TICKED_RE = re.compile(r"`([^`\n]+)`")

KIND = {
    "pdf": "pdf", "docx": "doc", "doc": "doc", "rtf": "doc", "odt": "doc",
    "xlsx": "sheet", "xlsm": "sheet", "xls": "sheet", "ods": "sheet", "csv": "sheet", "tsv": "sheet",
    "pptx": "slides", "ppt": "slides", "odp": "slides",
    "txt": "text", "md": "text", "json": "text", "xml": "text",
    "html": "web", "htm": "web", "svg": "image", "zip": "archive",
    "png": "image", "jpg": "image", "jpeg": "image", "webp": "image", "gif": "image",
    "mp4": "video", "mov": "video", "webm": "video", "mkv": "video", "m4v": "video", "avi": "video",
    "mp3": "audio", "wav": "audio", "m4a": "audio", "aac": "audio", "ogg": "audio", "flac": "audio",
    "opus": "audio",
}
MIME_EXTRA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xlsm": "application/vnd.ms-excel.sheet.macroEnabled.12",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "md": "text/markdown", "csv": "text/csv", "tsv": "text/tab-separated-values",
}


# ── index ────────────────────────────────────────────────────────────────
def _index_path() -> str:
    from core import chat_store
    return os.path.join(os.path.dirname(chat_store._chats_dir()), "outputs.json")


def _load() -> dict:
    try:
        with open(_index_path(), encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save(data: dict):
    if len(data) > _MAX_INDEX:
        keep = sorted(data.items(), key=lambda kv: kv[1].get("ts", 0))[-_MAX_INDEX:]
        data = dict(keep)
    path = _index_path()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def ext_of(path: str) -> str:
    return os.path.splitext(path)[1].lstrip(".").lower()


def mime_of(path: str) -> str:
    e = ext_of(path)
    return MIME_EXTRA.get(e) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def card(entry: dict) -> dict:
    """What the chat stores and the app renders (no path)."""
    e = entry.get("ext", "")
    return {"id": entry["id"], "name": entry["name"], "ext": e, "size": entry.get("size", 0),
            "kind": KIND.get(e, "file"), "mime": entry.get("mime", "")}


def register(path: str, media: bool = False) -> dict | None:
    path = os.path.abspath(os.path.expanduser(path))
    if not os.path.isfile(path) or ext_of(path) not in (DOC_EXTS | MEDIA_EXTS if media else DOC_EXTS):
        return None
    norm = os.path.normcase(path)
    fid = hashlib.sha1(norm.encode("utf-8", "ignore")).hexdigest()[:12]
    st = os.stat(path)
    entry = {"id": fid, "path": path, "name": os.path.basename(path), "ext": ext_of(path),
             "size": st.st_size, "mime": mime_of(path), "ts": time.time()}
    with _LOCK:
        data = _load()
        data[fid] = entry
        _save(data)
    return entry


def get(fid: str) -> dict | None:
    if not _ID_RE.match(fid or ""):
        return None
    with _LOCK:
        e = _load().get(fid)
    if not e or not os.path.isfile(e.get("path", "")):
        return None
    try:
        e["size"] = os.path.getsize(e["path"])
    except OSError:
        pass
    return e


# ── finding files in tool calls and replies ──────────────────────────────
def _strings(obj, depth=0):
    if depth > 6:
        return
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v, depth + 1)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v, depth + 1)
    elif obj is not None and hasattr(obj, "__dict__"):
        yield from _strings(vars(obj), depth + 1)


def paths_in(text: str) -> list[str]:
    """Candidate file paths in free text (handles spaces in folder names)."""
    if not text or len(text) > 400_000:
        return []
    found = []
    for t in _TICKED_RE.findall(text):          # `C:\Users\me\My Docs\a.pdf`
        t = t.strip()
        if ext_of(t) in DOC_EXTS:
            found.append(t)
    for m in _PATH_RE.finditer(text):
        found.append(m.group(0).rstrip(".,;:)]}"))
    return found


def _resolve(cand: str) -> str | None:
    """Absolute paths only. A match can hold two paths ("C:/a.txt or
    C:/b.pdf"), so also try from every later drive letter."""
    cand = cand.strip().strip("\"'")
    p = os.path.expanduser(cand)
    if os.path.isabs(p) and os.path.isfile(p):
        return p
    if not os.path.isabs(p):
        rel = os.path.join(os.getcwd(), p)     # `report.pdf` written to the working folder
        if os.path.isfile(rel):
            return rel
    # the lazy match may run from one path into the next
    for m in re.finditer(r"[A-Za-z]:[\\/]", cand[1:]):
        p = cand[m.start() + 1:]
        if os.path.isfile(p):
            return p
    return None


def collect(sources, since: float, seen: set | None = None) -> list[dict]:
    """Register every document mentioned in `sources` (strings, dicts, tool
    results) that was written at or after `since`. Returns card dicts."""
    seen = seen if seen is not None else set()
    out = []
    for s in _strings(sources):
        for cand in paths_in(s):
            p = _resolve(cand)
            if not p:
                continue
            key = os.path.normcase(os.path.abspath(p))
            if key in seen:
                continue
            try:
                if os.path.getmtime(p) < since - 2:
                    continue
            except OSError:
                continue
            e = register(p)
            if e:
                seen.add(key)
                out.append(card(e))
    return out


# ── previews (HTML fragments for the side panel) ─────────────────────────
_PREVIEW_CAP = 400          # rows per sheet / paragraphs safety cap


def preview(entry: dict) -> dict:
    """{type: 'pdf'|'html'|'text'|'image'|'none', html?, text?, sheets?}"""
    p, e = entry["path"], entry["ext"]
    try:
        if e == "pdf":
            return {"type": "pdf"}
        if e in ("svg", "png", "jpg", "jpeg", "webp", "gif"):
            return {"type": "image"}
        if e in ("html", "htm"):
            return {"type": "web"}
        if e == "docx":
            return {"type": "html", "html": _docx_html(p)}
        if e in ("xlsx", "xlsm"):
            return {"type": "sheets", "sheets": _xlsx_sheets(p)}
        if e in ("csv", "tsv"):
            return {"type": "sheets", "sheets": [_csv_sheet(p, "\t" if e == "tsv" else ",")]}
        if e == "pptx":
            return {"type": "slides", "slides": _pptx_slides(p)}
        if e in MEDIA_EXTS:
            return {"type": KIND.get(e, "none")}
        if e in ("txt", "md", "json", "xml"):
            with open(p, encoding="utf-8", errors="replace") as f:
                return {"type": "markdown" if e == "md" else "text", "text": f.read(300_000)}
    except Exception as ex:
        return {"type": "none", "error": f"Couldn't read this file ({ex.__class__.__name__})."}
    return {"type": "none"}


def _runs_html(par) -> str:
    out = []
    for r in par.runs:
        t = html.escape(r.text)
        if not t:
            continue
        if r.bold:
            t = f"<strong>{t}</strong>"
        if r.italic:
            t = f"<em>{t}</em>"
        if r.underline:
            t = f"<u>{t}</u>"
        if r.font.highlight_color:
            t = f"<mark>{t}</mark>"
        out.append(t)
    return "".join(out) or html.escape(par.text)


def _docx_html(path: str) -> str:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(path)
    parts, n, list_open = [], 0, None
    align_css = {1: "center", 2: "right", 3: "justify"}

    def close_list():
        nonlocal list_open
        if list_open:
            parts.append(f"</{list_open}>")
            list_open = None

    for child in d.element.body.iterchildren():
        n += 1
        if n > _PREVIEW_CAP * 4:
            parts.append("<p class='pv-more'>…</p>")
            break
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            par = Paragraph(child, d)
            style = (par.style.name if par.style is not None else "") or ""
            text = _runs_html(par)
            if not par.text.strip():
                close_list()
                continue
            al = align_css.get(int(par.alignment) if par.alignment is not None else 0)
            st = f" style='text-align:{al}'" if al else ""
            if style.startswith("Title"):
                close_list(); parts.append(f"<h1{st}>{text}</h1>")
            elif style.startswith("Heading"):
                close_list()
                lvl = re.sub(r"\D", "", style) or "2"
                lvl = str(min(max(int(lvl) + 1, 2), 4))
                parts.append(f"<h{lvl}{st}>{text}</h{lvl}>")
            elif "List" in style or child.find(".//{*}numPr") is not None:
                kind = "ol" if "Number" in style else "ul"
                if list_open != kind:
                    close_list(); parts.append(f"<{kind}>"); list_open = kind
                parts.append(f"<li>{text}</li>")
            else:
                close_list(); parts.append(f"<p{st}>{text}</p>")
        elif tag == "tbl":
            close_list()
            t = Table(child, d)
            rows = []
            for ri, row in enumerate(t.rows[:_PREVIEW_CAP]):
                cells, prev = [], None
                for c in row.cells:
                    if prev is not None and c._tc is prev:
                        continue
                    prev = c._tc
                    cell_html = "<br>".join(_runs_html(p) for p in c.paragraphs if p.text.strip())
                    cells.append(f"<td>{cell_html}</td>")
                rows.append("<tr>" + "".join(cells) + "</tr>")
            parts.append("<table>" + "".join(rows) + "</table>")
    close_list()
    return "".join(parts)


def _fmt_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) >= 1000 or v != int(v) else f"{int(v):,}"
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}" if abs(v) >= 10000 else str(v)
    if hasattr(v, "strftime"):
        return v.strftime("%Y-%m-%d")
    return str(v)


def _xlsx_sheets(path: str) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    sheets = []
    for ws in wb.worksheets[:12]:
        rows = []
        for row in ws.iter_rows(values_only=True):
            if len(rows) >= _PREVIEW_CAP:
                break
            rows.append([_fmt_cell(v) for v in row[:40]])
        while rows and not any(rows[-1]):
            rows.pop()
        width = max((max((i + 1 for i, v in enumerate(r) if v), default=0) for r in rows), default=0)
        sheets.append({"name": ws.title, "rows": [r[:width] for r in rows]})
    wb.close()
    return sheets


def _csv_sheet(path: str, delim: str) -> dict:
    rows = []
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        for r in csv.reader(f, delimiter=delim):
            rows.append(r[:40])
            if len(rows) >= _PREVIEW_CAP:
                break
    return {"name": os.path.basename(path), "rows": rows}


def _pptx_slides(path: str) -> list[dict]:
    """Slide titles + text straight from the XML (no python-pptx needed)."""
    slides = []
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        names.sort(key=lambda n: int(re.findall(r"\d+", n)[-1]))
        for n in names[:80]:
            xml = z.read(n).decode("utf-8", "replace")
            paras = []
            for p in re.findall(r"<a:p>(.*?)</a:p>", xml, re.S):
                t = "".join(re.findall(r"<a:t>(.*?)</a:t>", p, re.S))
                t = html.unescape(t).strip()
                if t:
                    paras.append(t)
            slides.append({"title": paras[0] if paras else "", "lines": paras[1:30]})
    return slides
