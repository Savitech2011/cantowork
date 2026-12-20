"""
CantoWork — chat attachments

Files the user adds to a message (the + button or drag and drop): saved under
<data>/uploads/<yyyy-mm>/, then prepared for the agent when the message is
sent:

  images     → image parts for a vision-capable model (the brain switches to
               one for the turn if the chosen model can't see images)
  documents  → text extracted and put in front of the model (PDF, Word, Excel,
               CSV, text, code, JSON, …), plus the path for deeper work
  video/audio→ the path, with a pointer to the tool that can read it
"""

from __future__ import annotations

import base64
import io
import mimetypes
import os
import re
import time
import uuid

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

MAX_UPLOAD = 200 * 1024 * 1024        # 200 MB per file
MAX_DOC_CHARS = 14000                 # per document, in the prompt
MAX_IMAGE_SIDE = 1600                 # downscale big photos before sending

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".opus"}
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml", ".html", ".htm", ".css", ".js",
            ".ts", ".tsx", ".jsx", ".py", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".rb", ".php",
            ".sql", ".sh", ".ps1", ".bat", ".ini", ".toml", ".log", ".rtf", ".srt", ".vtt"}


def uploads_root() -> str:
    d = os.path.join(get_data_dir(), "uploads")
    os.makedirs(d, exist_ok=True)
    return d


def kind_of(name: str) -> str:
    ext = os.path.splitext(name or "")[1].lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return "document"


def safe_name(name: str) -> str:
    name = os.path.basename(name or "file")
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip() or "file"
    return name[:120]


def new_upload_path(name: str) -> tuple[str, str]:
    uid = uuid.uuid4().hex[:12]
    folder = os.path.join(uploads_root(), time.strftime("%Y-%m"))
    os.makedirs(folder, exist_ok=True)
    return uid, os.path.join(folder, f"{uid}_{safe_name(name)}")


def find(uid: str) -> str | None:
    """Path of an upload by id (ids are unique 12-hex prefixes)."""
    if not re.fullmatch(r"[0-9a-f]{12}", uid or ""):
        return None
    root = uploads_root()
    for sub in sorted(os.listdir(root), reverse=True):
        d = os.path.join(root, sub)
        if not os.path.isdir(d):
            continue
        for f in os.listdir(d):
            if f.startswith(uid + "_"):
                return os.path.join(d, f)
    return None


def describe(uid: str, path: str, name: str) -> dict:
    return {"id": uid, "name": name, "path": path, "kind": kind_of(name),
            "mime": mimetypes.guess_type(name)[0] or "application/octet-stream",
            "size": os.path.getsize(path) if os.path.exists(path) else 0,
            "url": f"/api/uploads/{uid}"}


# ── prepare for the agent ───────────────────────────────────────────────
def _image_data_url(path: str) -> str:
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
            if max(im.size) > MAX_IMAGE_SIDE:
                im.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
    except Exception:
        with open(path, "rb") as f:
            raw = f.read()
        mime = mimetypes.guess_type(path)[0] or "image/png"
        return f"data:{mime};base64," + base64.b64encode(raw).decode()


def extract_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            r = PdfReader(path)
            parts = []
            for i, pg in enumerate(r.pages[:60]):
                parts.append(f"--- page {i + 1} ---\n{pg.extract_text() or ''}")
                if sum(len(p) for p in parts) > MAX_DOC_CHARS:
                    break
            text = "\n".join(parts)
            if len(text.strip()) < 40:
                return "(This PDF has no text layer — it looks scanned. Use document_skills or image_helper on it.)"
            return text
        if ext == ".docx":
            import docx
            d = docx.Document(path)
            out = [p.text for p in d.paragraphs]
            for t in d.tables[:10]:
                for row in t.rows:
                    out.append(" | ".join(c.text.strip() for c in row.cells))
            return "\n".join(out)
        if ext in (".xlsx", ".xlsm", ".xls"):
            import openpyxl
            wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
            out = []
            for ws in wb.worksheets[:6]:
                out.append(f"--- sheet {ws.title} ---")
                for i, row in enumerate(ws.iter_rows(values_only=True)):
                    if i >= 200:
                        out.append("… (more rows)")
                        break
                    out.append(", ".join("" if v is None else str(v) for v in row))
            return "\n".join(out)
        if ext in TEXT_EXT or ext == "":
            with open(path, encoding="utf-8", errors="replace") as f:
                return f.read(MAX_DOC_CHARS + 1)
    except Exception as e:
        log.warning(f"[UPLOAD] couldn't read {path}: {e}")
        return f"(Couldn't read it automatically: {e})"
    return ""


def prepare(attachments: list[dict]) -> tuple[str, list[dict]]:
    """→ (note for the model, images for the vision path)."""
    notes, images = [], []
    for a in attachments or []:
        path = a.get("path") or find(a.get("id", ""))
        if not path or not os.path.exists(path):
            continue
        name = a.get("name") or os.path.basename(path)
        kind = kind_of(name)
        if kind == "image":
            try:
                images.append({"name": name, "path": path, "data_url": _image_data_url(path)})
                notes.append(f"- Image “{name}” (shown to you above) — file: {path}")
            except Exception as e:
                notes.append(f"- Image “{name}” at {path} (couldn't load it: {e}; try image_helper)")
        elif kind == "video":
            notes.append(f"- Video “{name}” at {path} — use analyze_video to watch it (or edit_video / video tools to work on it).")
        elif kind == "audio":
            notes.append(f"- Audio “{name}” at {path} — use the audio/video tools or run_python to work with it.")
        else:
            text = extract_text(path)
            clipped = text[:MAX_DOC_CHARS] + ("\n… (truncated — read the file for the rest)" if len(text) > MAX_DOC_CHARS else "")
            body = f"\n```\n{clipped}\n```" if clipped.strip() else " (no text could be extracted; read it with document_skills)"
            notes.append(f"- Document “{name}” at {path}:{body}")
    if not notes:
        return "", images
    return "[Files the user attached to this message:\n" + "\n".join(notes) + "\n]", images
