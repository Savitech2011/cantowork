"""
Is this speech meant for Canto?

The live model (Gemini Live) makes this call itself from the raw audio — tone,
distance, phrasing — which is what OpenAI's Skydive does. This module is our
own layer for when that model isn't available (the fallback listener in
session.py) and a cheap pre-check on what the live model heard:

  quick_reject(text)         rules only, instant: filler, laughter, half words
  await classify(...)        a fast model reads the last ~20 s of speech with the
                             running task and the app in front and returns
                             command | context | ignore with a confidence
"""

from __future__ import annotations

import re
import time

from utils.logger import get_logger

log = get_logger(__name__)

WAKE = re.compile(r"^\s*(hey\s+|ok(ay)?\s+)?canto\b[\s,!.:-]*", re.I)
FILLER = re.compile(r"^\s*(um+|uh+|hmm+|mm+|ah+|oh+|ha(ha)+|lol|yeah|yep|okay|ok|right|cool|nice|wow|thanks?)\W*$", re.I)

_CLASSIFY = """You decide whether speech picked up by the user's microphone is meant for Canto, an assistant
that is operating their computer right now. People in the room may be talking to each other.

Return ONE JSON object: {"class": "command" | "context" | "ignore", "confidence": 0-1, "request": "the request in
the user's words, cleaned up (command only)"}

command  — an instruction or question for the assistant ("open my email", "scroll down", "no, the second one",
           "stop", "make it bigger", "what's this?"), including short corrections that only make sense for the
           running task.
context  — talk between people that the running task asked to use (e.g. the user said "draw what we talk
           about"), or details that change what the assistant is doing without being a direct instruction.
ignore   — people talking to each other, phone calls, thinking aloud, reactions ("haha", "wow", "nice"),
           a TV/video, anything addressed to someone by name other than Canto.
When unsure between command and ignore, prefer ignore unless it clearly fits the running task."""


def strip_wake(text: str) -> tuple[str, bool]:
    m = WAKE.match(text or "")
    if m:
        return text[m.end():].strip(), True
    return (text or "").strip(), False


def quick_reject(text: str, me: str = "Canto") -> str | None:
    """A reason to ignore this without asking a model, or None."""
    t = (text or "").strip()
    if len(t) < 2 or FILLER.match(t):
        return "filler"
    return None


async def classify(text: str, recent: list[tuple[float, str]], task: str = "", app: str = "",
                   listen_mode: str = "") -> dict:
    """recent: [(time, words)] of the last ~20 s, oldest first."""
    body, woke = strip_wake(text)
    if woke and body:
        return {"class": "command", "confidence": 1.0, "request": body}
    why = quick_reject(body)
    if why:
        return {"class": "ignore", "confidence": 0.9, "request": "", "why": why}
    now = time.time()
    convo = "\n".join(f"[{now - t:4.0f}s ago] {w}" for t, w in recent[-10:]) or "(silence)"
    prompt = (f"Running task: {task or '(none — the assistant is idle and waiting)'}\n"
              f"App in front: {app or 'unknown'}\n"
              + (f"The user asked the assistant to: {listen_mode}\n" if listen_mode else "")
              + f"Earlier speech (oldest first):\n{convo}\n\nNEW SPEECH: \"{body}\"")
    try:
        from core.companion import llm
        from utils.jsonx import extract_json
        raw = await llm.fast(_CLASSIFY, prompt, max_tokens=150, timeout=4)
        out = extract_json(raw) or {}
        c = str(out.get("class") or "ignore").lower()
        if c not in ("command", "context", "ignore"):
            c = "ignore"
        return {"class": c, "confidence": float(out.get("confidence") or 0.5),
                "request": str(out.get("request") or body)}
    except Exception as e:
        log.debug("[LIVE] addressee check failed: %s", e)
        # no model: act only on short imperative phrases while a task runs
        imperative = re.match(r"^(stop|wait|pause|go|scroll|click|open|close|type|press|undo|go back|no\b|yes\b)",
                              body, re.I)
        return {"class": "command" if (imperative and task) else "ignore", "confidence": 0.4, "request": body}
