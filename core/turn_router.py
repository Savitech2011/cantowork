"""
CantoWork — turn router.

A cheap, deterministic look at the user's message before the model sees it.
It does not answer anything; it adds one short bracketed note that points the
model at the capability that fits, because free and mid-size models often
miss capabilities that only sit somewhere in a long system prompt:

  • interactive answers (canto-ui blocks) for research, plans, timetables,
    comparisons, numbers … and always when the user asks for "interactive UI"
  • a matching skill from the skill library (load_skill before starting)
  • web research vs. browser control (default_web_search reads pages; the
    browser is only for clicking, typing and logging in)
  • a direct answer for questions about what CantoWork can do

Everything here is advisory text. The model still decides.
"""
from __future__ import annotations

import re
import time

# ── interactive answers ───────────────────────────────────────────────────
_ASKED_UI = re.compile(
    r"\b(interactive|intelligent ui|smart ui|canto-?ui|widget|clickable|tick (them|it|items) off|check (them|it) off|"
    r"mark (my|the)? ?progress|track(ing)? (my )?progress|progress track|dashboard|"
    r"(with|using|as|in) (an? )?(ui|chart|graph|table|tracker|timetable))\b", re.I)
_SUGGEST = [
    (re.compile(r"\b(time ?table|schedule|study plan|revision plan|routine|habit|tracker|weekly plan|daily plan|"
                r"workout plan|meal plan|itinerary|day[- ]by[- ]day|week[- ]by[- ]week|"
                r"plan (my|the|a|our) (day|week|month|trip|semester|holiday|studies))\b", re.I),
     "schedule (a timetable the user ticks off, progress saved in the chat)"),
    (re.compile(r"\b(to-?do|checklist|packing list|shopping list|action items)\b", re.I), "checklist"),
    (re.compile(r"\b(market|competitor|industry|research|analy[sz]e|analysis|report|trends?|statistics|stats|"
                r"growth|revenue|sales|figures|data|survey results|benchmark)\b", re.I),
     "stats for headline numbers, chart for trends or shares, compare for options, callout for the takeaway"),
    (re.compile(r"\b(compare|comparison|versus|vs\.?|which (one|is better)|pros and cons|best .* for|alternatives)\b", re.I),
     "compare"),
    (re.compile(r"\b(budget|cost|price|loan|mortgage|interest|savings|roi|profit|calculate|how much)\b", re.I),
     "calculator or stats (and chart if there is a breakdown)"),
    (re.compile(r"\b(how (do|to|can) i|step[- ]by[- ]step|guide|tutorial|walk me through|set ?up|install)\b", re.I),
     "steps"),
    (re.compile(r"\b(quiz|test me|flashcards?|practice questions)\b", re.I), "quiz"),
    (re.compile(r"\b(roadmap|timeline|history of|milestones|phases)\b", re.I), "timeline"),
    (re.compile(r"\b(game|simulat|converter|timer|stopwatch|playground)\w*\b", re.I), "widget"),
]
_SMALL_TALK = re.compile(r"^\s*(hi|hey|hello|yo|thanks|thank you|ok|okay|cool|nice|good (morning|night|evening)|"
                         r"how are you|what'?s up|bye)\b[\s!.?]*$", re.I)
_PLAIN = re.compile(r"\b(plain text|no (ui|charts?|widgets?|tables?)|just (text|tell me)|in words)\b", re.I)
_WRITING = re.compile(r"^\s*(write|draft|rewrite|edit|proofread|translate|summari[sz]e this|fix (this|my) (code|text))\b", re.I)

# ── capability questions ──────────────────────────────────────────────────
_CAPABILITY = re.compile(
    r"^\s*(can|could|will|would|do|does|are|is)\s+(you|it|cantowork|canto)\b[^.!]*\?\s*$|"
    r"\b(are you able to|is it possible (for you )?to|do you (support|have)|what can you do|can you even)\b", re.I | re.S)

# ── web research vs. browser control ──────────────────────────────────────
_RESEARCH = re.compile(r"\b(research|look up|find (out|me)|search|latest|news|updates?|what is|who is|top \d+|"
                       r"sources?|articles?|read (this|the) (page|article|site)|summari[sz]e (this|the) (page|article|link))\b", re.I)
_INTERACT = re.compile(r"\b(log ?in|sign ?in|sign up|click|fill (in|out)|submit|book|buy|order|checkout|upload|"
                       r"post (it|this)|apply|register|add to cart|navigate|scroll|show me (in|on) (the )?browser|"
                       r"open (chrome|the browser|edge|firefox)|browse with me)\b", re.I)


def ui_hint(text: str) -> str:
    """Note about interactive answers, or '' when they don't fit."""
    t = text or ""
    if not t.strip() or _SMALL_TALK.match(t) or _PLAIN.search(t):
        return ""
    if _ASKED_UI.search(t):
        kinds = [k for rx, k in _SUGGEST if rx.search(t)]
        pick = f" Good fit: {kinds[0]}." if kinds else ""
        return ("The user wants an interactive answer: include at least one ```canto-ui block (JSON) in your reply. "
                "It is part of your reply text, not a tool or plugin — do not search for it or connect anything."
                + pick)
    if _WRITING.match(t) or len(t) < 12:
        return ""
    kinds = []
    for rx, k in _SUGGEST:
        if rx.search(t) and k not in kinds:
            kinds.append(k)
    if not kinds:
        return ""
    return ("This answer would be clearer with interactive parts in the app: consider "
            + "; ".join(kinds[:2]) + " (```canto-ui blocks, written in your reply; real data only).")


# ── skill matching ────────────────────────────────────────────────────────
_STOP = set("""a an the and or to of for in on at by with from my me i you your it is are be can could would
should will do does please this that these those make create give get help need want about into how what
when which who why use using via some any all new one two more most best good also just like find top today
show tell thing things stuff let them they our his her its""".split())
_index_cache: tuple[float, list[dict]] = (0.0, [])


def _skills() -> list[dict]:
    global _index_cache
    if time.time() - _index_cache[0] < 60:
        return _index_cache[1]
    try:
        from skills.skill_library import scan
        items = list(scan().values())
    except Exception:
        items = []
    _index_cache = (time.time(), items)
    return items


def _words(s: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z][a-z0-9+#-]{2,}", (s or "").lower()):
        w = w.strip("-")
        if w in _STOP:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def match_skills(text: str, limit: int = 2) -> list[dict]:
    """Skills whose name/description share the most meaningful words with
    the message. Name words weigh triple."""
    want = _words(text)
    if not want:
        return []
    scored = []
    for s in _skills():
        name_w = _words(s["name"].replace("-", " "))
        desc_w = _words(s.get("description", ""))
        score = 3 * len(want & name_w) + len(want & desc_w)
        if score >= 3:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    if not scored:
        return []
    best = scored[0][0]
    # a runner-up only when it is as strong a match as the winner
    return [s for sc, s in scored[:limit] if sc >= best]


def skill_hint(text: str) -> str:
    hits = match_skills(text)
    if not hits:
        return ""
    names = ", ".join(f"'{s['name']}'" for s in hits)
    return (f"Skill library match: {names}. If it fits this task, call load_skill with that name first and follow "
            "it; skip it if it doesn't fit.")


def route(text: str, interactive: bool = False, unattended: bool = False) -> str:
    """All notes for this message as one bracketed line ('' when none apply)."""
    notes = []
    t = text or ""
    capability = bool(_CAPABILITY.search(t) and not _INTERACT.search(t))
    if capability:
        notes.append("This is a question about what you can do: answer it directly and honestly from your tools "
                     "and skills. Don't start the task, connect plugins or ask for details unless the user then "
                     "asks you to go ahead.")
    elif _RESEARCH.search(t) and not _INTERACT.search(t):
        notes.append("Research: use default_web_search (action='search' for results, 'visit' to read a page, "
                     "'research' for deep multi-source work). Don't open the browser just to read pages.")
    if interactive and (not capability or _ASKED_UI.search(t)):
        h = ui_hint(t)
        if h:
            notes.append(h)
    if not unattended:
        h = skill_hint(t)
        if h:
            notes.append(h)
    return ("[CantoWork routing: " + " ".join(notes) + "]") if notes else ""


def asked_for_ui(text: str) -> bool:
    return bool(_ASKED_UI.search(text or "")) and not _PLAIN.search(text or "")



# ── complexity: which model a turn needs ──────────────────────────────────
# A plain look at the message (no model call, so routing adds no delay).
# Only "simple" messages are sent to the fast model; anything unsure stays on
# the user's model. The orchestrator also switches back to the user's model
# as soon as a routed turn needs several tool rounds.
_HARD = re.compile(
    r"\b(build|create|make|write|draft|design|develop|code|program|script|fix|debug|refactor|deploy|install|"
    r"set ?up|configure|automate|plan|strategy|research|analy[sz]e|analysis|investigate|compare|review|audit|"
    r"optimi[sz]e|migrate|convert|translate|summari[sz]e|report|proposal|essay|campaign|video|website|app|"
    r"spreadsheet|presentation|slides|email|send|post|book|order|buy|schedule|organi[sz]e|find|search|look up|"
    r"generate|edit|update|delete|remind|track|leads?|step[- ]by[- ]step|explain (in detail|how|why))\b", re.I)
_EASY = re.compile(
    r"^\s*(hi|hey|hello|yo|thanks|thank you|thx|ok(ay)?|cool|nice|great|good (morning|night|evening)|"
    r"what('?s| is) (the )?(time|date|day|weather)|who are you|how are you|what can you do|"
    r"(yes|no|sure|nope|yep)\b)", re.I)


def complexity(text: str, attachments: bool = False) -> str:
    """'simple' for chit-chat and one-line questions, else 'complex'."""
    t = (text or "").strip()
    if not t or attachments:
        return "complex"
    if _EASY.search(t) and len(t) < 160:
        return "simple"
    if len(t) > 220 or t.count("\n") > 2 or len(re.findall(r"[.?!](\s|$)", t)) > 2:
        return "complex"
    if _HARD.search(t) or re.search(r"https?://|[a-z]:\\|\.\w{2,4}\b", t, re.I):
        return "complex"
    return "simple"


def fast_model_for(chosen: str) -> str:
    """The fast model a simple turn may use instead of `chosen`, or ''."""
    import os
    import config
    if not getattr(config, "SMART_ROUTING", False):
        return ""
    from core import quick_llm, usage
    fast = (os.getenv("ROUTER_FAST_MODEL") or getattr(config, "ROUTER_FAST_MODEL", "") or quick_llm.fast_model()).strip()
    if not fast or fast == chosen:
        return ""
    # a paid pick is never swapped for a free model (frontier quality at launch)
    if usage.is_free(fast) and not usage.is_free(chosen):
        return ""
    return fast
