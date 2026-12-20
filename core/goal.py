"""
CantoWork — goal mode with a judge

`/goal <objective>` in the app chat starts a goal turn: the agent works with
the long-task limits, and when it says it is finished a separate judge model
scores the work against the objective from the evidence (the steps it took,
the files it made, its answer). Below the bar the agent gets told exactly
what is missing and keeps going, up to MAX_CHECKS times; then it stops and
says what is left. Pattern from Codex's /goal and Hermes' goal judge.

The judge never sees the agent's reasoning, only evidence, and is told to
be strict about claims the steps don't back up.
"""
from __future__ import annotations

import re

from utils.logger import get_logger

log = get_logger(__name__)

MAX_CHECKS = 6          # judge rounds before goal mode gives up
DONE_SCORE = 0.9

_CMD = re.compile(r"^\s*/goal\b[:\s]*(.*)$", re.I | re.S)

JUDGE_PROMPT = """You are the judge for an AI agent working on a goal for a user. Decide from the EVIDENCE whether the goal is fully achieved.

Score 0.0-1.0: the share of the goal that is really done. 1.0 only when every part is done and backed by the steps (a file was written, a command succeeded, a message was actually sent, a search actually ran). Things the answer claims but no step shows count as NOT done. Work the user must do themselves (sign in, pay, approve) does not count against the agent when the answer says so clearly.

Reply with JSON only:
{"score": <0.0-1.0>, "done": true|false, "missing": ["<concrete missing piece>", ...], "next": "<the single most useful next step>"}

GOAL:
<<goal>>

STEPS THE AGENT TOOK (tool, ok/failed, note):
<<steps>>

FILES IT MADE:
<<files>>

ITS LATEST ANSWER:
<<answer>>"""


def parse_command(text: str) -> str:
    """The objective of a '/goal …' message, or ''."""
    m = _CMD.match(text or "")
    return m.group(1).strip() if m else ""


def turn_note(objective: str) -> str:
    return (f"{objective}\n\n[CantoWork goal mode: work on this until it is FULLY done, as many steps as it takes. "
            "Plan it with todo, then keep going milestone by milestone without stopping to report. Check your "
            "own work (open the files, run the code, read back what you made). Ask the user only for decisions "
            "or access you can't get yourself. When you finish, a judge checks the result against the goal; "
            "if parts are missing you'll be asked to continue.]")


class Goal:
    def __init__(self, objective: str):
        self.objective = objective
        self.checks = 0
        self.score = 0.0
        self.missing: list[str] = []
        self.done = False

    async def judge(self, brain, steps: list[str], files: list[str], answer: str) -> dict:
        from core import quick_llm
        prompt = (JUDGE_PROMPT.replace("<<goal>>", self.objective[:4000])
                  .replace("<<steps>>", "\n".join(steps[-80:])[:20000] or "(no steps)")
                  .replace("<<files>>", "\n".join(files[:40]) or "(none)")
                  .replace("<<answer>>", (answer or "")[:8000]))
        # the judge is a check, not a chat: the user's model (stronger) first
        text = await quick_llm.ask(brain, [{"role": "user", "content": prompt}], max_tokens=600,
                                   prefer_fast=False, timeout=90)
        data = quick_llm.parse_json(text)
        self.checks += 1
        if not data:          # no verdict: don't loop on a broken judge
            self.done = True
            return {"score": None, "done": True, "missing": [], "next": "", "error": "no verdict"}
        try:
            score = max(0.0, min(1.0, float(data.get("score") or 0)))
        except (TypeError, ValueError):
            score = 0.0
        missing = [str(m)[:300] for m in (data.get("missing") or []) if str(m).strip()][:8]
        done = bool(data.get("done")) and score >= DONE_SCORE or (score >= 0.97 and not missing)
        self.score, self.missing, self.done = score, missing, done
        return {"score": score, "done": done, "missing": missing, "next": str(data.get("next") or "")[:400]}

    def can_retry(self) -> bool:
        return not self.done and self.checks < MAX_CHECKS

    def continue_note(self, verdict: dict) -> str:
        miss = "\n".join(f"- {m}" for m in verdict.get("missing") or []) or "- (the judge gave no details)"
        nxt = verdict.get("next") or ""
        return (f"[CantoWork goal check {self.checks}/{MAX_CHECKS}: about {int((verdict.get('score') or 0) * 100)}% "
                f"of the goal is done. Still missing:\n{miss}\n" + (f"Next step: {nxt}\n" if nxt else "") +
                "Keep working on these now with your tools; don't just describe them. When really finished, "
                "give the user the final summary again.]")

    def status_line(self) -> str:
        if self.done:
            pct = f" ({int(self.score * 100)}%)" if self.score else ""
            return f"\n\n---\nGoal check: done{pct} after {self.checks} check{'s' if self.checks != 1 else ''}."
        left = "; ".join(self.missing[:4]) or "see above"
        return (f"\n\n---\nGoal check: stopped after {self.checks} checks at about {int(self.score * 100)}%. "
                f"Still missing: {left}. Send **continue** to keep going.")
