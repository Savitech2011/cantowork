"""
CantoWork — big tool outputs go to a file, not to /dev/null

A tool result larger than the cap used to be cut and the rest was gone: the
agent couldn't go back to a long page, log or listing it had already fetched.
Now the full output is saved under data/tool-outputs/<day>/ and the model
gets the start, the end and the file path, so it can read any part again
(read_file with offset). Same idea as Gemini CLI's tool-output distillation
and goose's large-response handler.

Files older than KEEP_DAYS are removed once per process.
"""
from __future__ import annotations

import os
import re
import shutil
import time

from utils.logger import get_logger

log = get_logger(__name__)

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tool-outputs")
KEEP_DAYS = 7
NOTE_RE = re.compile(r"\n?\[Full output \([\d,]+ characters\) saved to: [^\]]+\]")
_cleaned = False


def _cleanup():
    global _cleaned
    if _cleaned:
        return
    _cleaned = True
    try:
        cutoff = time.time() - KEEP_DAYS * 86400
        for name in os.listdir(ROOT):
            p = os.path.join(ROOT, name)
            if os.path.isdir(p) and os.path.getmtime(p) < cutoff:
                shutil.rmtree(p, ignore_errors=True)
    except FileNotFoundError:
        pass
    except Exception as e:
        log.debug("tool-output cleanup skipped: %s", e)


def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s or "")[:60] or "out"


def save(text: str, tool: str, call_id: str = "") -> str | None:
    """Write `text` to a new file and return its path (None on failure)."""
    _cleanup()
    try:
        day = os.path.join(ROOT, time.strftime("%Y-%m-%d"))
        os.makedirs(day, exist_ok=True)
        path = os.path.join(day, f"{time.strftime('%H%M%S')}-{_safe(tool)}-{_safe(call_id)[-12:]}.txt")
        with open(path, "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
        return path
    except Exception as e:
        log.warning("could not save the full tool output: %s", e)
        return None


def note(path: str, size: int, reader: str = "read_file") -> str:
    return f"\n[Full output ({size:,} characters) saved to: {path} — use {reader} with offset/limit to read more]"


def spill(text: str, tool: str, call_id: str = "", cap: int = 12000, reader: str = "read_file") -> str:
    """`text` unchanged when it fits in `cap`; otherwise its start (~60%) and
    end (~25%), an omission marker and a note with the saved file's path."""
    text = text if isinstance(text, str) else str(text)
    if len(text) <= cap:
        return text
    path = save(text, tool, call_id)
    head = int(cap * 0.6)
    tail = int(cap * 0.25)
    dropped = len(text) - head - tail
    body = f"{text[:head]}\n\n… [{dropped:,} characters omitted] …\n\n{text[-tail:]}"
    if path:
        return body + note(path, len(text), reader)
    return body


def keep_note(original: str, trimmed: str) -> str:
    """When old output is trimmed further, keep its saved-file note."""
    m = NOTE_RE.search(original or "")
    if m and m.group(0) not in trimmed:
        return trimmed + m.group(0)
    return trimmed
