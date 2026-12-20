"""
CantoWork — noticing when the agent is stuck

The orchestrator already blocks a tool call repeated with the exact same
arguments. That misses the loops that actually happen on long tasks:

  * the same tool failing with the same error, with slightly different
    arguments each time                                  (error streak, x3)
  * a tool returning the same thing again and again     (same result, x4)
  * two steps alternating with nothing changing (edit → build → edit →
    build, same error each time)                         (A-B-A-B, x3 cycles)
  * replies that restate the plan without doing anything (monologue, x3)

Patterns from OpenHands' StuckDetector. On long turns (30+ tool rounds) a
helper model also looks at the recent steps every 5-15 rounds, using Gemini
CLI's loop-check prompt, which is careful not to flag batch work on many
files as a loop.

The first detection sends the agent a nudge to change approach; a second one
ends the tool loop so the work so far is summarised instead of burnt.
"""
from __future__ import annotations

import hashlib
import json
import re

from utils.logger import get_logger

log = get_logger(__name__)

ERROR_STREAK = 3
SAME_RESULT = 4
ALTERNATING_CYCLES = 3
MONOLOGUE = 3
LLM_CHECK_AFTER = 30
LLM_INTERVAL_DEFAULT = 10
LLM_INTERVAL_MIN = 5
LLM_INTERVAL_MAX = 15
LLM_CONFIDENCE = 0.9
# checking on a long job again and again is waiting, not looping
POLLING = {"manage_process", "server_logs"}

LOOP_CHECK_PROMPT = """You are a diagnostic agent that determines whether a conversational AI assistant is stuck in an unproductive loop. Analyze the recent steps (and the original user request) to make this determination.

An unproductive state requires BOTH:
1. A repetitive pattern over at least 5 consecutive assistant actions (tool calls or text replies).
2. The repetition produces NO net change or forward progress toward the user's goal.

Patterns that count: alternating cycles where each iteration applies the same change and hits the same error; the same tool called with semantically equivalent arguments producing the same outcome; consecutive replies that restate the same plan or question without acting.

NOT a loop (must not be flagged): the same tool used on DIFFERENT files, pages, queries or line ranges (batch work, reading or searching different things); re-running a build or test after making a change; retrying a failed step with modified arguments or another approach. Compare the ARGUMENTS and OUTCOMES, not just tool names. If the request implies a batch ("update all files", "find 50 leads"), repeated calls with varying arguments are expected.

Reply with JSON only: {"is_loop": true|false, "confidence": <0.0-1.0>, "analysis": "<one or two sentences: what repeats and why it makes no progress, or why it is progress>"}"""


def _norm(text: str, limit: int = 2000) -> str:
    """Error / result text with volatile bits (numbers, ids, paths, times) removed."""
    t = str(text or "")[:limit].lower()
    t = re.sub(r"[a-z]:\\[^\s'\"]+|/[\w./-]{6,}", "<path>", t)
    t = re.sub(r"\b[0-9a-f]{8,}\b", "<id>", t)
    t = re.sub(r"\d+", "#", t)
    return re.sub(r"\s+", " ", t).strip()


def _h(text: str) -> str:
    return hashlib.sha1(_norm(text).encode("utf-8", "replace")).hexdigest()[:16]


class StuckDetector:
    """Per-turn record of actions; ask `check()` after each round."""

    def __init__(self):
        self.events: list[dict] = []      # {"kind": "tool"|"text", "name", "args", "ok", "res"}
        self.nudged = 0
        self.rounds = 0
        self._next_llm = LLM_CHECK_AFTER
        self._interval = LLM_INTERVAL_DEFAULT
        self.last_reason = ""

    # ── recording ─────────────────────────────────────────────────────
    def tool(self, name: str, args: dict, ok: bool, result_text: str):
        try:
            a = json.dumps(args or {}, sort_keys=True, default=str)[:600]
        except Exception:
            a = str(args)[:600]
        self.events.append({"kind": "tool", "name": name, "args": a, "ok": bool(ok), "res": _h(result_text)})
        self.events = self.events[-40:]

    def text(self, content: str):
        if (content or "").strip():
            self.events.append({"kind": "text", "name": "", "args": "", "ok": True, "res": _h(content)})
            self.events = self.events[-40:]

    def round_done(self):
        self.rounds += 1

    # ── pattern checks ────────────────────────────────────────────────
    def pattern(self) -> str:
        """A reason string when a stuck pattern shows in the recent steps."""
        ev = self.events
        tools = [e for e in ev if e["kind"] == "tool"]
        # same tool failing with the same error, whatever the arguments
        if len(tools) >= ERROR_STREAK:
            tail = tools[-ERROR_STREAK:]
            if all(not e["ok"] for e in tail) and len({e["name"] for e in tail}) == 1 \
                    and len({e["res"] for e in tail}) == 1:
                return (f"{tail[0]['name']} failed {ERROR_STREAK} times in a row with the same error, "
                        "even with different arguments")
        # the same tool giving the same result again and again
        if len(tools) >= SAME_RESULT:
            tail = tools[-SAME_RESULT:]
            # (writing four different files gives four alike "saved" results:
            # only near-identical calls, or failures, count)
            if len({e["name"] for e in tail}) == 1 and len({e["res"] for e in tail}) == 1 \
                    and not (tail[0]["name"] in POLLING and all(e["ok"] for e in tail)) and (
                    len({re.sub(r"\d+", "#", e["args"]) for e in tail}) == 1 or all(not e["ok"] for e in tail)):
                return f"{tail[0]['name']} returned the same result {SAME_RESULT} times in a row"
        # A-B-A-B with identical outcomes
        n = ALTERNATING_CYCLES * 2
        if len(tools) >= n:
            tail = tools[-n:]
            a, b = tail[0::2], tail[1::2]
            # edit → test → edit → test with the tests passing is progress: one
            # side has to keep failing
            if (len({(e["name"], e["res"]) for e in a}) == 1 and len({(e["name"], e["res"]) for e in b}) == 1
                    and a[0]["name"] != b[0]["name"]
                    and (all(not e["ok"] for e in a) or all(not e["ok"] for e in b))):
                return (f"alternating {a[0]['name']} and {b[0]['name']} {ALTERNATING_CYCLES} times with the "
                        "same outcome each time")
        # replies with no action, saying the same thing
        texts = []
        for e in reversed(ev):
            if e["kind"] != "text":
                break
            texts.append(e)
        if len(texts) >= MONOLOGUE and len({e["res"] for e in texts[:MONOLOGUE]}) <= 2:
            return f"{MONOLOGUE} replies in a row restate the plan without doing anything"
        return ""

    def wants_llm_check(self) -> bool:
        return self.rounds >= self._next_llm

    def llm_checked(self, confidence: float):
        """Check sooner when the model was unsure-but-suspicious, later when it was clearly fine."""
        c = max(0.0, min(1.0, float(confidence or 0)))
        self._interval = int(round(LLM_INTERVAL_MAX - (LLM_INTERVAL_MAX - LLM_INTERVAL_MIN) * c))
        self._next_llm = self.rounds + max(LLM_INTERVAL_MIN, self._interval)


async def llm_loop_check(brain, request: str, history: list[dict]) -> tuple[bool, float, str]:
    """Ask a helper model whether the recent steps are a loop."""
    from core import quick_llm
    recent = []
    count = 0
    for m in reversed(history):
        if m.get("role") == "system":
            continue
        recent.append(m)
        if m.get("role") == "assistant":
            count += 1
            if count >= 20:
                break
    recent.reverse()
    text = await quick_llm.ask(brain, [
        {"role": "system", "content": LOOP_CHECK_PROMPT},
        {"role": "user", "content": f"ORIGINAL USER REQUEST:\n{(request or '')[:3000]}\n\n"
                                    f"RECENT STEPS (oldest first):\n{quick_llm.transcript(recent, tool_clip=600, limit=40_000)}"},
    ], max_tokens=400, timeout=45)
    data = quick_llm.parse_json(text)
    if not data:
        return False, 0.0, ""
    try:
        conf = float(data.get("confidence") or 0)
    except (TypeError, ValueError):
        conf = 0.0
    return bool(data.get("is_loop")), conf, str(data.get("analysis") or "")[:400]


def nudge_note(reason: str) -> str:
    return (f"[CantoWork: you look stuck — {reason}. Doing the same thing again won't work. Step back: re-read "
            "the error or result, then take a DIFFERENT approach (other arguments, another tool, a smaller step, "
            "or check your assumptions). If the step isn't essential, skip it. If you genuinely can't continue "
            "without the user, explain what blocks you and ask with ask_user.]")
