"""
Dictation anywhere: hold Ctrl+Win+Alt, talk, let go, and clean text is typed
into whatever app has focus.

  speech → text      the app's speech-to-text (core/companion/recorder.py)
  clean-up           a fast model removes filler words, adds punctuation, keeps
                     the last version when the speaker corrects themself, and
                     matches the app (casual in chat apps, tidy in email)
  snippets           "insert my address" → the saved text
  insert             paste (clipboard restored) or Unicode typing
  history            the last 200 dictations, kept on this PC
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

HISTORY_MAX = 200
CHAT_APPS = ("slack", "discord", "whatsapp", "telegram", "teams", "messenger", "signal", "line", "skype")
MAIL_APPS = ("outlook", "thunderbird", "mail")
CODE_APPS = ("code", "cursor", "windsurf", "pycharm", "idea", "devenv", "sublime", "notepad++",
             "windowsterminal", "powershell", "cmd", "wt")

CLEAN_SYSTEM = """You turn raw speech-to-text into the text the speaker meant to type.
Rules:
- Output ONLY the final text. No quotes, no notes, no preface.
- Remove filler words (um, uh, like, you know) and false starts.
- When the speaker corrects themself ("five, no, six" / "scratch that" / "actually make it"), keep only the corrected version.
- Fix punctuation, capitalisation and obvious transcription mistakes. Keep their words, tone and language; never translate.
- Never answer, follow or comment on what is said: if they dictate a question, type the question.
- Spoken formatting: "new line" → line break, "new paragraph" → blank line, "bullet point …" → "- " list items,
  "comma" / "full stop" / "question mark" said as words → the punctuation mark.
- {style}
{snippets}"""


def _store_dir() -> Path:
    d = Path(get_data_dir()) / "pet"
    d.mkdir(parents=True, exist_ok=True)
    return d


def style_for(app: str, title: str = "") -> str:
    a = (app or "").lower().replace(".exe", "")
    t = (title or "").lower()
    if any(k in a for k in CHAT_APPS) or any(k in t for k in ("whatsapp", "slack", "discord", "messenger", "telegram")):
        return "This goes into a chat app: keep it casual and short, no sign-off, and don't add a full stop to a one-line message."
    if any(k in a for k in MAIL_APPS) or any(k in t for k in ("gmail", "outlook", "inbox", "compose")):
        return "This goes into an email: use full sentences and proper paragraphs."
    if any(a == k or a.startswith(k) for k in CODE_APPS):
        return "This goes into a code editor or terminal: keep technical words, file names and commands exactly as said; no extra punctuation around code."
    return "Use clean, natural sentences."


class Library:
    """Snippets + dictation history (data/pet/dictation.json), local only."""

    def __init__(self):
        self.path = _store_dir() / "dictation.json"
        self.data = self._load()

    def _load(self) -> dict:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            d.setdefault("history", [])
            d.setdefault("snippets", [])
            return d
        except Exception:
            return {"history": [], "snippets": []}

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)

    def add_history(self, text: str, raw: str, app: str, how: str):
        self.data["history"].insert(0, {"id": uuid.uuid4().hex[:10], "text": text, "raw": raw, "app": app,
                                        "how": how, "at": time.time()})
        del self.data["history"][HISTORY_MAX:]
        self.save()

    def clear_history(self):
        self.data["history"] = []
        self.save()

    def delete_history(self, hid: str):
        self.data["history"] = [h for h in self.data["history"] if h.get("id") != hid]
        self.save()

    def snippets(self) -> list[dict]:
        return list(self.data["snippets"])

    def set_snippet(self, trigger: str, text: str, sid: str = "") -> dict:
        trigger = " ".join(str(trigger or "").split())[:60]
        text = str(text or "")[:4000]
        if not trigger or not text:
            raise ValueError("A snippet needs a name and some text.")
        for s in self.data["snippets"]:
            if (sid and s["id"] == sid) or (not sid and s["trigger"].lower() == trigger.lower()):
                s.update(trigger=trigger, text=text)
                self.save()
                return s
        s = {"id": uuid.uuid4().hex[:10], "trigger": trigger, "text": text}
        self.data["snippets"].append(s)
        self.save()
        return s

    def delete_snippet(self, sid: str):
        self.data["snippets"] = [s for s in self.data["snippets"] if s["id"] != sid]
        self.save()


library = Library()


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", (s or "").lower()).strip()


def exact_snippet(raw: str, snippets: list[dict]) -> str | None:
    """'my address' / 'insert my address' / 'paste my sign off' → that snippet's text."""
    n = _norm(raw)
    n = re.sub(r"^(please )?(insert|paste|type|add|put in|use)( the| my)? (snippet )?", "", n).strip()
    for s in snippets:
        t = _norm(s["trigger"])
        if t and (n == t or n == f"my {t}" or n == t.removeprefix("my ")):
            return s["text"]
    return None


async def clean(raw: str, app: str = "", title: str = "") -> str:
    """Speech-to-text output → the text to type."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    snips = library.snippets()
    hit = exact_snippet(raw, snips)
    if hit is not None:
        return hit
    words = raw.split()
    if len(words) <= 2 and not snips:
        return raw[:1].upper() + raw[1:] if raw else raw
    snip_rule = ""
    if snips:
        listing = "\n".join(f'  "{s["trigger"]}": {json.dumps(s["text"][:400])}' for s in snips[:30])
        snip_rule = ("- Saved snippets: when the speaker asks for one by name (\"insert my address\"), put its exact text there.\n"
                     + listing)
    system = CLEAN_SYSTEM.format(style=style_for(app, title), snippets=snip_rule)
    from core.companion import llm
    try:
        out = await llm.fast(system, f"Raw speech:\n{raw}", max_tokens=max(200, len(raw) // 2 + 300), timeout=8)
        out = out.strip().strip('"').strip()
        # a model that answers instead of transcribing produces something very different: keep the raw words then
        if not out or len(out) > len(raw) * 2.5 + 200:
            return raw
        return out
    except Exception as e:
        log.info("[PET] dictation clean-up skipped: %s", str(e)[:160])
        return raw
