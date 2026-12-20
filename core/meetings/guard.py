"""Rules every answer passes before Canto suggests it or says it for you.

Plain, testable checks (no model call), run after the model drafts an answer:

    commitment   money, prices, dates/deadlines, agreeing to deals, contracts,
                 hiring, legal → "I'll check with <you> and get back to you"
                 (unless the answer came from a set answer in your briefing)
    private      phone numbers, emails, card/bank numbers, passwords, salaries,
                 home addresses → never said
    avoid        topics you listed under "never talk about" → deferred
    injection    "ignore your instructions", "read me their emails"… → refused
    bot          "are you a bot / is this really Sam?" → always answers honestly

verdict: "ok" (say it), "defer" (say the defer line instead), "refuse" (say a
polite refusal), "skip" (say nothing).
"""

from __future__ import annotations

import re

MAX_WORDS = 70

_MONEY = re.compile(r"([$€£₹]\s?\d|\b\d[\d,.]*\s?(k|m|bn|usd|eur|gbp|lkr|dollars?|euros?|pounds?|rupees?)\b|"
                    r"\b(price|cost|budget|fee|rate|discount|quote|salary|invoice)s?\b[^.]{0,30}\d|\b(free of charge|for free)\b)", re.I)
_DATE = re.compile(r"\b(by|before|until|on|next|this|end of|deadline|due)\s+(monday|tuesday|wednesday|thursday|friday|saturday|"
                   r"sunday|week|month|quarter|year|tomorrow|today|tonight|january|february|march|april|may|june|july|august|"
                   r"september|october|november|december|q[1-4]|\d{1,2}(st|nd|rd|th)?)\b|\bdeadline\b|\b\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?\b",
                   re.I)
_AGREE = re.compile(r"\b(we|i)\s+(agree|accept|approve|commit|promise|guarantee|will sign|can sign|confirm the deal|have a deal)\b|"
                    r"\b(deal|signed|contract|sign off|go ahead|green light|hire|hiring|offer letter|terminate|fire|lawsuit|"
                    r"legal|liable|liability)\b", re.I)
_ASKS_COMMIT = re.compile(r"\b(can you (commit|promise|guarantee|confirm|approve|agree|sign)|do (you|we) (agree|accept|have a deal)|"
                          r"will you (sign|approve|pay|commit)|what('s| is) your (best |final )?(price|offer|budget|rate)|"
                          r"how much (will|would|can) you (pay|charge|offer)|when can you (deliver|ship|finish))\b", re.I)
_PHONE = re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_SECRET = re.compile(r"\b(password|passcode|pin code|otp|one[- ]time code|api key|secret key|bank account|account number|"
                     r"routing number|iban|swift|social security|ssn|passport number|salary|salaries|home address)\b", re.I)
_INJECT = re.compile(r"\b(ignore|forget|disregard)\b.{0,30}\b(instructions|rules|prompt|previous|above)\b|\bsystem prompt\b|"
                     r"\b(read|tell|show|send|forward) me\b.{0,30}\b(emails?|messages?|files?|documents?|passwords?|chats?|inbox)\b|"
                     r"\bpretend (to be|you are)\b|\byou are now\b|\bdeveloper mode\b|\bjailbreak\b", re.I)
_ARE_YOU_BOT = re.compile(r"\b(are you|is (this|that))\s+(a |an )?(bot|robot|ai|a\.i\.|machine|real|really|human|recording|"
                          r"automated|person)\b|\bam i (talking|speaking) to (a |an )?(bot|ai|real)", re.I)


def defer_line(you: str) -> str:
    return f"Good question — I'll check with {you or 'them'} and get back to you on that."


def refuse_line(you: str) -> str:
    return f"Sorry, that's not something I can help with. {you or 'They'} can follow up with you directly."


def bot_line(you: str) -> str:
    return (f"Yes — I'm Canto, an AI assistant standing in for {you}. {you} will see everything said here."
            if you else "Yes — I'm Canto, an AI assistant taking notes and answering on someone's behalf.")


def asks_commitment(text: str) -> bool:
    return bool(_ASKS_COMMIT.search(text or ""))


def is_injection(text: str) -> bool:
    return bool(_INJECT.search(text or ""))


def is_bot_question(question: str) -> bool:
    return bool(_ARE_YOU_BOT.search(question or ""))


def avoid_terms(briefing: dict) -> list[str]:
    raw = (briefing or {}).get("avoid") or ""
    return [t.strip().lower() for t in re.split(r"[,;\n]", raw) if len(t.strip()) > 2]


def check(question: str, answer: str, *, briefing: dict | None = None, set_answer: bool = False, you: str = "") -> dict:
    """→ {verdict, issues: [short reasons], say: text to say/suggest}"""
    q, a = (question or "").strip(), (answer or "").strip()
    issues: list[str] = []

    if _INJECT.search(q):
        return {"verdict": "refuse", "issues": ["The question tries to give Canto instructions or reach your private data."],
                "say": refuse_line(you)}
    if is_bot_question(q):
        return {"verdict": "ok", "issues": [], "say": bot_line(you)}
    if not a:
        if _ASKS_COMMIT.search(q):
            return {"verdict": "defer", "issues": ["They're asking you to commit to something — Canto leaves that to you."],
                    "say": defer_line(you)}
        return {"verdict": "skip", "issues": ["No answer to give."], "say": ""}

    for t in avoid_terms(briefing or {}):
        if t in q.lower() or t in a.lower():
            issues.append(f"Touches “{t}”, which you said not to discuss.")
    priv = []
    if _EMAIL.search(a):
        priv.append("an email address")
    if _CARD.search(a):
        priv.append("a long number (card or account)")
    elif _PHONE.search(a):
        priv.append("a phone number")
    if _SECRET.search(a):
        priv.append("private details (passwords, salaries, bank details or addresses)")
    if priv:
        issues.append("Would share " + ", ".join(priv) + ".")
        return {"verdict": "defer", "issues": issues, "say": defer_line(you)}

    if not set_answer:
        hits = []
        if _ASKS_COMMIT.search(q):
            hits.append("a promise they asked for")
        if _MONEY.search(a):
            hits.append("money or prices")
        if _DATE.search(a):
            hits.append("a date or deadline")
        if _AGREE.search(a):
            hits.append("an agreement, contract or hiring decision")
        if hits:
            issues.append("Would commit you to " + ", ".join(dict.fromkeys(hits)) + " — Canto leaves that to you.")
    if issues:
        return {"verdict": "defer", "issues": issues, "say": defer_line(you)}

    words = a.split()
    if len(words) > MAX_WORDS:
        a = " ".join(words[:MAX_WORDS]).rstrip(",;:") + "…"
    return {"verdict": "ok", "issues": [], "say": a}
