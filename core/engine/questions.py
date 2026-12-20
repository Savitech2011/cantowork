"""
CantoWork Engine — questions the agent asks the user

Both agents (CantoWork chat and CantoCode) have an ask_user tool. The model
sends questions in a forgiving shape; normalize_questions() turns them into
the card format the apps render (clickable options, single or multi-select,
a field for the user's own answer), and answers_text() writes the user's
reply back for the model.
"""

from __future__ import annotations

ASK_USER_SCHEMA = {"type": "function", "function": {
    "name": "ask_user",
    "description": (
        "Ask the user a question and pause until they answer. They see a card with clickable options (and a "
        "field to type their own answer). Use it for decisions, preferences, missing details and go-aheads — "
        "never ask those in plain text. Up to 4 questions at once. Returns their answers."),
    "parameters": {"type": "object", "properties": {
        "questions": {"type": "array", "minItems": 1, "maxItems": 4, "items": {
            "type": "object", "properties": {
                "question": {"type": "string", "description": "The full question, ending with '?'."},
                "header": {"type": "string", "description": "A 1-3 word label for the question."},
                "options": {"type": "array", "maxItems": 6, "items": {"type": "object", "properties": {
                    "label": {"type": "string", "description": "1-6 words."},
                    "description": {"type": "string", "description": "What choosing it means."}},
                    "required": ["label"]},
                    "description": "2-4 choices; empty for a free-text question. Recommended one first."},
                "multi_select": {"type": "boolean", "description": "Let them pick several options."},
                "allow_other": {"type": "boolean",
                                "description": "Show a field for their own answer (default true)."},
                "placeholder": {"type": "string", "description": "Hint text for the typed answer."}},
            "required": ["question"]}},
        "title": {"type": "string", "description": "Optional short title for the card."}},
        "required": ["questions"]}}}


def normalize_questions(args: dict) -> list[dict]:
    """Accept the documented shape and the simpler ones models often send."""
    qs = args.get("questions")
    if isinstance(qs, dict):
        qs = [qs]
    if not isinstance(qs, list) or not qs:
        qs = [{k: args[k] for k in ("question", "header", "options", "multi_select", "allow_other", "placeholder")
               if k in args}]
    out = []
    for i, q in enumerate(qs[:4]):
        if isinstance(q, str):
            q = {"question": q}
        if not isinstance(q, dict) or not str(q.get("question") or "").strip():
            continue
        opts = []
        for o in q.get("options") or []:
            if isinstance(o, str):
                o = {"label": o}
            if isinstance(o, dict) and str(o.get("label") or "").strip():
                opts.append({"label": str(o["label"]).strip()[:80],
                             "description": str(o.get("description") or "").strip()[:240]})
        out.append({"id": f"q{i + 1}", "question": str(q["question"]).strip()[:500],
                    "header": str(q.get("header") or "").strip()[:24],
                    "options": opts[:6], "multi_select": bool(q.get("multi_select")),
                    "allow_other": q.get("allow_other") is not False or not opts,
                    "placeholder": str(q.get("placeholder") or "").strip()[:120]})
    return out


def answers_text(questions: list[dict], answer: dict) -> str:
    """The user's answers, written for the model."""
    if not answer or answer.get("skipped"):
        return ("The user dismissed the question without answering. Use your best judgement and say which "
                "choice you made and why — or stop if you truly can't continue without them.")
    got = answer.get("answers") or {}
    lines = []
    for q in questions:
        a = got.get(q["id"]) or {}
        picked = [str(x) for x in (a.get("selected") or [])]
        typed = str(a.get("text") or "").strip()
        parts = []
        if picked:
            parts.append(", ".join(f'"{p}"' for p in picked))
        if typed:
            parts.append(f'(their own words) "{typed}"')
        lines.append(f'- {q["question"]} → {" and ".join(parts) if parts else "(no answer)"}')
    return "The user answered:\n" + "\n".join(lines)
