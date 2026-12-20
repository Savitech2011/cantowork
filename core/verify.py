"""
CantoWork — check the work before saying "done"

Before a task turn hands its answer over, this looks at what was actually
produced and compares it with what was asked:

  1. Files (free, instant): every file the turn made opens — PDFs have pages,
     Word / Excel / PowerPoint files aren't damaged, CSV and JSON parse,
     images decode, videos and audio have a length. Empty or missing files
     are caught too.
  2. Links (free, a few seconds): links in the answer load. A 404 or a site
     that doesn't exist counts as broken; a site that blocks robots (401,
     403, 429, 5xx) is given the benefit of the doubt.
  3. Review (one short model call, only for real tasks): does the answer
     cover everything the request asked for, and does it claim anything no
     step actually did ("I emailed…" with no email sent)?

Problems send the agent back for ONE fix round. Whatever still fails after
that is added to the answer in plain words, so the user never gets a
"done" that isn't.

The checks are plain functions so they can be tested without a model.
"""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import zipfile

from utils.logger import get_logger

log = get_logger(__name__)

MAX_LINKS = 8
LINK_TIMEOUT = 6.0
REVIEW_TIMEOUT = 45.0

_OFFICE_PART = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "xlsm": "xl/workbook.xml",
                "pptx": "ppt/presentation.xml"}
_IMAGE = {"png", "jpg", "jpeg", "webp", "gif", "bmp"}
_MEDIA = {"mp4", "mov", "webm", "mkv", "m4v", "avi", "mp3", "wav", "m4a", "aac", "ogg", "flac", "opus"}
_URL_RE = re.compile(r"https?://[^\s<>\"'`)\]]+[^\s<>\"'`)\].,;:!?]")
# links that are examples or local, never worth fetching
_SKIP_HOST = re.compile(r"^(localhost|127\.|0\.0\.0\.0|\[::1\]|example\.(com|org|net)$|.*\.local$|.*\.test$)", re.I)


# ── files ────────────────────────────────────────────────────────────────
def check_file(path: str) -> str:
    """'' when the file looks fine, else a short plain description of the problem."""
    name = os.path.basename(path)
    if not os.path.isfile(path):
        return f"{name} doesn't exist any more"
    size = os.path.getsize(path)
    if size == 0:
        return f"{name} is empty (0 bytes)"
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    try:
        if ext == "pdf":
            return _check_pdf(path, name)
        if ext in _OFFICE_PART:
            return _check_office(path, name, _OFFICE_PART[ext])
        if ext == "zip":
            with zipfile.ZipFile(path) as z:
                bad = z.testzip()
            return f"{name} is a damaged zip ({bad} is corrupt)" if bad else ""
        if ext in ("csv", "tsv"):
            with open(path, encoding="utf-8-sig", errors="replace") as f:
                text = f.read(400_000)
            rows = [r for r in csv.reader(io.StringIO(text), delimiter="\t" if ext == "tsv" else ",") if any(c.strip() for c in r)]
            return "" if rows else f"{name} has no rows"
        if ext == "json":
            with open(path, encoding="utf-8-sig") as f:
                json.load(f)
            return ""
        if ext in ("html", "htm", "md", "txt", "xml", "svg"):
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read(200_000)
            if not text.strip():
                return f"{name} has no content"
            if ext in ("html", "htm") and "<" not in text:
                return f"{name} isn't HTML"
            return ""
        if ext in _IMAGE:
            from PIL import Image
            with Image.open(path) as im:
                im.verify()
            return ""
        if ext in _MEDIA:
            from utils import ffmpeg
            if not ffmpeg.available():
                return ""
            info = ffmpeg.probe(path)
            if not info.get("duration"):
                return f"{name} has no length (the video or audio didn't finish writing)"
            return ""
    except Exception as e:
        return f"{name} won't open ({type(e).__name__}: {str(e)[:120]})"
    return ""


def _check_pdf(path: str, name: str) -> str:
    with open(path, "rb") as f:
        head = f.read(1024)
        f.seek(max(0, os.path.getsize(path) - 2048))
        tail = f.read()
    if b"%PDF" not in head:
        return f"{name} isn't a real PDF"
    if b"%%EOF" not in tail:
        return f"{name} is cut off (the PDF didn't finish writing)"
    try:
        from pypdf import PdfReader
        pages = len(PdfReader(path).pages)
        if pages == 0:
            return f"{name} has no pages"
    except ImportError:
        pass
    return ""


def _check_office(path: str, name: str, part: str) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if part not in names:
                return f"{name} is damaged (it's missing {part})"
            bad = z.testzip()
            if bad:
                return f"{name} is damaged ({bad} is corrupt)"
    except zipfile.BadZipFile:
        return f"{name} is damaged and won't open"
    return ""


def turn_files(turn) -> list[str]:
    """Paths of the files this turn made (core/activity.py Turn.files)."""
    if turn is None:
        return []
    from core import outputs
    paths = []
    for c in getattr(turn, "files", []) or []:
        e = outputs.get(c.get("id", ""))
        if e and e.get("path"):
            paths.append(e["path"])
        elif c.get("id"):                       # registered but gone from disk
            paths.append(c.get("name", "file"))
    return paths


# ── links ────────────────────────────────────────────────────────────────
def links_in(text: str) -> list[str]:
    seen, out = set(), []
    for m in _URL_RE.finditer(text or ""):
        url = m.group(0)
        host = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0]
        if _SKIP_HOST.match(host) or url in seen:
            continue
        seen.add(url)
        out.append(url)
    return out[:MAX_LINKS]


async def _check_link(client, url: str) -> str:
    try:
        r = await client.get(url)
        if r.status_code in (404, 410):
            return f"{url} doesn't exist (error {r.status_code})"
        return ""
    except Exception as e:
        msg = str(e).lower()
        if any(k in msg for k in ("getaddrinfo", "name or service not known", "nodename nor servname",
                                  "no address associated", "name resolution")):
            return f"{url} goes to a site that doesn't exist"
        return ""                                   # timeouts, TLS quirks: not proof it's broken


async def check_links(urls: list[str]) -> list[str]:
    if not urls:
        return []
    import httpx
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                             "Chrome/126.0 Safari/537.36", "Accept": "text/html,*/*;q=0.8"}
    async with httpx.AsyncClient(follow_redirects=True, timeout=LINK_TIMEOUT, headers=headers) as client:
        results = await asyncio.gather(*(_check_link(client, u) for u in urls), return_exceptions=True)
    return [r for r in results if isinstance(r, str) and r]


# ── review ───────────────────────────────────────────────────────────────
REVIEW_PROMPT = """You check an AI assistant's work before it is handed to the user. Compare what the user \
asked for with what the assistant did (its steps) and its final answer.

Report ONLY clear, concrete problems:
- "missing": a part of the request the answer doesn't do or address at all (not style, not extras \
the user didn't ask for, not things the answer explains it couldn't do).
- "unsupported": something the answer says was done (sent, saved, booked, created, posted, checked) that \
none of the steps actually did, or a number/fact the steps contradict.

The steps are the evidence of what was done. FILES lists only the documents shown to the user, so a \nfile written in a step but not listed there still counts as made. If the work is complete and honest, both \nlists are empty. When in doubt, leave it out.

Reply with JSON only: {"missing": ["..."], "unsupported": ["..."]}

USER REQUEST:
<<request>>

STEPS THE ASSISTANT TOOK (tool, ok/failed, note):
<<steps>>

FILES IT MADE:
<<files>>

FINAL ANSWER:
<<answer>>"""


def review_messages(request: str, steps: list[str], files: list[str], answer: str) -> list[dict]:
    p = (REVIEW_PROMPT.replace("<<request>>", request.strip()[:3000])
         .replace("<<steps>>", "\n".join(steps[-40:]) or "(no tool steps)")
         .replace("<<files>>", "\n".join(files) or "(no documents shown; files may still be in the steps)")
         .replace("<<answer>>", answer.strip()[:6000]))
    return [{"role": "user", "content": p}]


def parse_review(text: str) -> list[str]:
    """The problems a review reply lists ([] when it's clean or unreadable)."""
    text = re.sub(r"<(think|thinking)>[\s\S]*?</\1>", "", text or "")
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    out = []
    for key, label in (("missing", "Not done yet"), ("unsupported", "Claimed but not done")):
        for item in data.get(key) or []:
            item = str(item).strip()
            if item and len(item) > 3:
                out.append(f"{label}: {item[:240]}")
    return out[:6]


def steps_from(turn, journal_id: str = "") -> list[str]:
    """One line per tool step this turn, from the activity trail."""
    lines = []
    for s in getattr(turn, "steps", []) or []:
        if s.get("kind") != "tool" or s.get("tool") == "verify_work":
            continue
        status = "failed" if s.get("status") == "error" else "ok"
        bits = [s.get("tool", "?"), status, s.get("done_label") or s.get("label") or ""]
        if s.get("detail"):
            bits.append(str(s["detail"])[:160])
        lines.append(" · ".join(b for b in bits if b))
    return lines


# ── the whole check ──────────────────────────────────────────────────────
async def check(answer: str, request: str, turn=None, review_fn=None, do_review: bool = True,
                journal_id: str = "") -> dict:
    """{files, links, problems, checked_files, checked_links, reviewed}.
    review_fn(messages) -> str is the model call (None = no review)."""
    files = turn_files(turn)
    file_problems = [p for p in (check_file(f) if os.path.isabs(f) else f"{f} doesn't exist any more"
                                 for f in files) if p]
    urls = links_in(answer)
    try:
        link_problems = await asyncio.wait_for(check_links(urls), timeout=LINK_TIMEOUT * 2 + 2)
    except asyncio.TimeoutError:
        link_problems = []
    review_problems: list[str] = []
    reviewed = False
    if do_review and review_fn is not None:
        names = []
        for f in files:
            p = next((x for x in file_problems if x.startswith(os.path.basename(f))), "")
            names.append(f"{os.path.basename(f)}" + (f" — PROBLEM: {p}" if p else " — opens fine"))
        try:
            reply = await asyncio.wait_for(review_fn(review_messages(request, steps_from(turn, journal_id),
                                                                     names, answer)), timeout=REVIEW_TIMEOUT)
            review_problems = parse_review(reply)
            reviewed = True
        except Exception as e:
            log.info("Work review skipped: %s", str(e)[:160])
    return {
        "problems": file_problems + link_problems + review_problems,
        "file_problems": file_problems, "link_problems": link_problems, "review_problems": review_problems,
        "checked_files": len(files), "checked_links": len(urls), "reviewed": reviewed,
    }


def fix_note(problems: list[str]) -> str:
    return ("[CantoWork check before finishing — these problems were found in your work:\n- " +
            "\n- ".join(problems) +
            "\nFix each one now with tools (remake a broken file, replace a dead link with one you have "
            "actually opened, do the missing part). If something can't be fixed, say so plainly in the "
            "final answer instead of claiming it's done. Then give the complete final answer again.]")


def summary_label(result: dict) -> str:
    bits = []
    if result["checked_files"]:
        n = result["checked_files"]
        bits.append(f"{n} file{'s' if n != 1 else ''}")
    if result["checked_links"]:
        n = result["checked_links"]
        bits.append(f"{n} link{'s' if n != 1 else ''}")
    what = " and ".join(bits) if bits else "the answer against your request"
    if result["problems"]:
        n = len(result["problems"])
        return f"Checked {what}: found {n} problem{'s' if n != 1 else ''}"
    return f"Checked {what}: all good"


def leftover_note(problems: list[str]) -> str:
    """Appended to the answer when problems survive the fix round."""
    return ("\n\n**Couldn't confirm everything:**\n" + "\n".join(f"- {p}" for p in problems[:6]))
