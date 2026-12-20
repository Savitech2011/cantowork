"""Gemini history from Google Takeout (takeout.google.com → "My Activity" →
only "Gemini Apps").

Takeout doesn't keep Gemini chats as threads: it's an activity log, one
entry per prompt — {title: "Prompted <prompt>", time, safeHtmlItem: [{html:
reply}], attachedFiles?} in MyActivity.json, or the same as cards in
MyActivity.html (the default format). Entries are put back in time order and
grouped into conversations: a new one starts after a long gap.

Exports differ by account, language and date, so this reader is defensive
and has not been run against a real export yet.
"""

from __future__ import annotations

import hashlib
import json
import re

from .model import finish, to_ts

GAP = 45 * 60                       # seconds between prompts that starts a new conversation
_PREFIX = re.compile(r"^\s*(Prompted|You asked|Asked|Searched for|Said)\b\s*[:  ]?\s*", re.I)
_SKIP = re.compile(r"^\s*(Used|Gave feedback|Created|Deleted|Shared|Pinned|Renamed|Visited)\b", re.I)


def looks_like_json(item) -> bool:
    return (isinstance(item, dict) and str(item.get("header", "")).lower().startswith(("gemini", "bard"))
            and "title" in item)


def is_gemini_path(name: str) -> bool:
    n = name.replace("\\", "/").lower()
    return ("gemini" in n or "bard" in n) and n.endswith(("myactivity.json", "myactivity.html",
                                                          "my activity.json", "my activity.html"))


def _html_text(html: str) -> str:
    """Reply HTML → plain text that keeps paragraphs, list items and code."""
    try:
        import lxml.html
        root = lxml.html.fromstring(f"<div>{html}</div>")
        for br in root.iter("br"):
            br.tail = "\n" + (br.tail or "")
        for el in root.iter("p", "li", "pre", "h1", "h2", "h3", "h4", "tr"):
            if el.tag == "li":
                el.text = "- " + (el.text or "")
            el.tail = "\n" + (el.tail or "")
        for el in root.iter("pre"):
            el.text = "```\n" + (el.text or "")
            el.tail = "\n```\n" + (el.tail or "")
        text = root.text_content()
    except Exception:
        text = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\n{3,}", "\n\n", text.replace(" ", " ")).strip()


def _when(s: str) -> float:
    """Takeout dates: ISO in JSON; 'Nov 30, 2026, 10:00:00 AM GMT+05:30' in HTML."""
    ts = to_ts(s)
    if ts:
        return ts
    try:
        from dateutil import parser
        t = str(s).replace(" ", " ").replace(" ", " ")
        t = re.sub(r"\b(GMT|UTC)(?=[+-]\d)", "", t)        # dateutil reads "GMT+05:30" with the sign flipped
        return parser.parse(t, fuzzy=True).timestamp()
    except Exception:
        return 0.0


def _entry(prompt: str, reply: str, when: float, files: list[str]) -> dict | None:
    prompt = _PREFIX.sub("", prompt or "").strip()
    if not prompt or _SKIP.match(prompt):
        return None
    return {"prompt": prompt, "reply": (reply or "").strip(), "ts": when, "files": files}


def entries_from_json(items) -> list[dict]:
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        html = " ".join(str(h.get("html") or "") for h in it.get("safeHtmlItem") or [] if isinstance(h, dict))
        files = [str(f) for f in it.get("attachedFiles") or [] if f]
        e = _entry(str(it.get("title") or ""), _html_text(html) if html else "", _when(it.get("time")), files)
        if e:
            out.append(e)
    return out


def entries_from_html(html: str) -> list[dict]:
    import lxml.html
    root = lxml.html.fromstring(html)
    out = []
    for cell in root.xpath('//div[contains(@class,"outer-cell")]'):
        content = cell.xpath('.//div[contains(@class,"content-cell")]')
        if not content:
            continue
        c = content[0]
        # "Prompted <prompt><br><date><br><reply html…>"
        parts, reply_nodes, seen_br = [], [], 0
        if c.text:
            parts.append(c.text)
        for child in c:
            if child.tag == "br" and seen_br < 2:
                seen_br += 1
                if child.tail:
                    parts.append("\n" + child.tail)
                continue
            if seen_br < 2 and child.tag in ("a", "span", "b", "i"):
                parts.append(child.text_content() + (child.tail or ""))
                continue
            reply_nodes.append(lxml.html.tostring(child, encoding="unicode"))
        lines = [x.strip() for x in "".join(parts).split("\n") if x.strip()]
        if not lines:
            continue
        prompt = lines[0]
        when = _when(lines[1]) if len(lines) > 1 else 0.0
        e = _entry(prompt, _html_text("".join(reply_nodes)), when, [])
        if e:
            out.append(e)
    return out


def conversations(entries: list[dict]) -> list[dict]:
    """Activity entries → conversations, split where the user paused for long."""
    entries = sorted([e for e in entries if e["ts"]], key=lambda e: e["ts"]) + [e for e in entries if not e["ts"]]
    groups, cur, last = [], [], None
    for e in entries:
        if cur and (not e["ts"] or not last or e["ts"] - last > GAP):
            groups.append(cur)
            cur = []
        cur.append(e)
        last = e["ts"] or last
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        msgs = []
        for e in g:
            msgs.append({"role": "user", "kind": "text", "text": e["prompt"], "ts": e["ts"],
                         **({"files": e["files"]} if e["files"] else {})})
            if e["reply"]:
                msgs.append({"role": "assistant", "kind": "text", "text": e["reply"], "ts": e["ts"]})
        oid = hashlib.sha1(f"{g[0]['ts']}|{g[0]['prompt'][:200]}".encode("utf-8", "ignore")).hexdigest()[:16]
        c = finish({"source": "gemini", "original_id": oid, "title": "", "created": g[0]["ts"],
                    "updated": g[-1]["ts"], "project": "", "messages": msgs})
        if c:
            out.append(c)
    return out


def read(text: str, name: str) -> list[dict]:
    if name.lower().endswith(".json"):
        try:
            data = json.loads(text.lstrip("﻿"))
        except Exception:
            return []
        return conversations(entries_from_json(data if isinstance(data, list) else []))
    return conversations(entries_from_html(text))
