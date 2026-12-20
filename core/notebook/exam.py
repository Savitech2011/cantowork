"""Canto Notebook phase 2 — practice exams (with AI marking against a mark
scheme) and revision plans. The Studio dispatcher (studio.create) finds
gen_exam / gen_plan through studio's globals, which import them at the end.
"""

from __future__ import annotations

import datetime as dt
import re

from core.notebook import llm
from core.notebook.store import _id, _now, notebooks
from core.notebook.studio import _focus, _lang_rule, _set_title, _src

EXAM_STYLES = {
    "mixed": "a mix of multiple-choice, short-answer, structured (multi-part) and one essay question",
    "short": "short-answer questions (1-4 marks each)",
    "structured": "structured questions with lettered parts (a), (b), (c) that build on each other",
    "essay": "extended essay questions that need an argued, evidenced answer",
    "mcq": "multiple-choice questions only (4 options each)",
}
EXAM_COUNTS = {"fewer": 5, "standard": 8, "more": 12}


# ── practice exam ─────────────────────────────────────────────────────
async def gen_exam(nb, it, opts):
    style = opts.get("style") if opts.get("style") in EXAM_STYLES else "mixed"
    n = EXAM_COUNTS.get(opts.get("count"), 8)
    if style == "essay":
        n = max(2, n // 3)
    diff = opts.get("difficulty") if opts.get("difficulty") in ("easy", "medium", "hard") else "medium"
    past = ""
    sid = str(opts.get("match_source") or "")
    if sid:
        s = next((x for x in nb["sources"] if x["id"] == sid and x["status"] == "ready"), None)
        if s:
            past = ("\nPAST PAPER — copy its exam style exactly (question wording, command words like 'describe', "
                    "'explain', 'evaluate', mark allocation, layout), but write NEW questions on the material:\n"
                    f"{notebooks.source_text(nb, s)[:9000]}\n")
    notebooks.progress(nb, it, 10, "Setting the paper")

    def ok(d):
        qs = d.get("questions") if isinstance(d, dict) else None
        if not qs or len(qs) < 2:
            return "too few questions"
        for q in qs:
            if not q.get("q") or not q.get("mark_scheme"):
                return "every question needs q and a mark_scheme"
        return ""
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 50000)}\n{past}\n---\nWrite a practice exam paper on these sources: {n} questions, "
        f"{EXAM_STYLES[style]}, difficulty {diff}, like a real school/university exam.{_focus(opts)} {_lang_rule(opts)}\n"
        "Each question has a mark allocation and a mark scheme: a list of the specific points an examiner awards marks "
        "for (one point per mark), plus a model answer. Multiple-choice questions have \"options\" (4) and \"answer\" "
        "(index 0-3) and are worth 1 mark.\n"
        "Return JSON: {\"title\": \"paper title\", \"instructions\": \"one or two lines of exam instructions\", "
        "\"questions\": [{\"q\": \"question text (structured parts on new lines as (a) … (b) …)\", \"type\": "
        "\"mcq\"|\"short\"|\"structured\"|\"essay\", \"marks\": <int>, \"options\": [..only for mcq..], \"answer\": "
        "<int, only for mcq>, \"mark_scheme\": [\"point worth 1 mark\", …], \"model_answer\": \"…\", \"topic\": \"1-3 words\"}]}",
        max_tokens=9000, temperature=0.45, check=ok)
    _set_title(it, data)
    qs = []
    for q in data["questions"]:
        t = q.get("type") if q.get("type") in ("mcq", "short", "structured", "essay") else "short"
        scheme = [str(x) for x in (q.get("mark_scheme") or []) if str(x).strip()]
        try:
            marks = int(q.get("marks") or len(scheme) or 1)
        except (TypeError, ValueError):
            marks = max(1, len(scheme))
        item = {"q": str(q.get("q")), "type": t, "marks": max(1, min(marks, 30)), "mark_scheme": scheme,
                "model_answer": str(q.get("model_answer") or ""), "topic": str(q.get("topic") or "")[:40]}
        if t == "mcq":
            item["options"] = [re.sub(r"^\s*[A-Da-d][).:]\s+", "", str(o)) for o in (q.get("options") or [])][:4]
            try:
                item["answer"] = max(0, min(int(q.get("answer", 0)), len(item["options"]) - 1))
            except (TypeError, ValueError):
                item["answer"] = 0
            item["marks"] = 1
            if len(item["options"]) < 2:
                item["type"] = "short"
                item.pop("options", None)
        qs.append(item)
    total = sum(q["marks"] for q in qs)
    try:
        minutes = int(opts.get("minutes"))
    except (TypeError, ValueError):
        minutes = round(total * 1.2)
    # the model's own "Total marks: 15" can disagree with the questions it wrote
    ins = re.sub(r"(total(?: of)?\s*(?:marks)?\s*[:=]?\s*)\d+", lambda m: m.group(1) + str(total),
                 str(data.get("instructions") or ""), flags=re.I)
    ins = re.sub(r"\b\d+\s+marks?\s+in\s+total\b", f"{total} marks in total", ins, flags=re.I)
    it["data"] = {"questions": qs, "instructions": ins, "total": total,
                  "minutes": max(0, min(minutes, 240)), "style": style, "difficulty": diff}
    it["review"] = {"attempts": []}


def _grade(pct: float) -> str:
    for cut, g in ((90, "A*"), (80, "A"), (70, "B"), (60, "C"), (50, "D"), (40, "E")):
        if pct >= cut:
            return g
    return "U"


async def mark_exam(nid: str, iid: str, answers: list, seconds: int = 0) -> dict:
    nb = notebooks.get(nid)
    it = notebooks.item(nb, iid)
    qs = (it.get("data") or {}).get("questions") or []
    answers = (list(answers or []) + [""] * len(qs))[:len(qs)]
    results: list = [None] * len(qs)
    to_mark = []
    for k, q in enumerate(qs):
        a = answers[k]
        if q["type"] == "mcq":
            try:
                ok = int(a) == q["answer"]
            except (TypeError, ValueError):
                ok = False
            results[k] = {"score": 1 if ok else 0, "max": 1, "good": [], "missing": [],
                          "feedback": "Correct." if ok else f"The answer is “{q['options'][q['answer']]}”."}
        elif not str(a or "").strip():
            results[k] = {"score": 0, "max": q["marks"], "feedback": "Not answered.", "good": [],
                          "missing": q["mark_scheme"][:6]}
        else:
            to_mark.append(k)
    if to_mark:
        listing = "\n\n".join(
            f"QUESTION {k + 1} [{qs[k]['marks']} marks]: {qs[k]['q']}\nMARK SCHEME: " + " | ".join(qs[k]["mark_scheme"])
            + f"\nSTUDENT ANSWER: {str(answers[k])[:4000]}" for k in to_mark)
        lang = (it.get("options") or {}).get("language")
        data = await llm.complete_json(
            "You are a fair, encouraging but strict examiner. Mark each student answer against its mark scheme: award "
            "one mark per mark-scheme point the answer clearly makes (accept equivalent wording and correct extra "
            "detail; don't award vague answers). Never exceed the marks available.\n\n" + listing +
            "\n\n---\nReturn JSON: {\"marks\": [{\"question\": <number>, \"score\": <int>, \"good\": [\"what earned marks\"], "
            "\"missing\": [\"mark-scheme points they missed\"], \"feedback\": \"one or two sentences: how to improve\"}]}"
            + (f" Write the feedback in {lang}." if lang and lang != "auto" else ""),
            max_tokens=5000, temperature=0.2,
            check=lambda d: "" if isinstance(d, dict) and isinstance(d.get("marks"), list) else "missing marks")
        by_q = {}
        for m in data["marks"]:
            try:
                by_q[int(m.get("question")) - 1] = m
            except (TypeError, ValueError):
                continue
        for k in to_mark:
            m = by_q.get(k, {})
            try:
                sc = int(m.get("score", 0))
            except (TypeError, ValueError):
                sc = 0
            results[k] = {"score": max(0, min(sc, qs[k]["marks"])), "max": qs[k]["marks"],
                          "feedback": str(m.get("feedback") or ""), "good": [str(x) for x in (m.get("good") or [])][:6],
                          "missing": [str(x) for x in (m.get("missing") or [])][:6]}
    score = sum(r["score"] for r in results)
    total = sum(r["max"] for r in results) or 1
    pct = round(score / total * 100)
    stats: dict[str, list[int]] = {}
    for q, r in zip(qs, results):
        s = stats.setdefault(q.get("topic") or "General", [0, 0])
        s[0] += r["score"]
        s[1] += r["max"]
    weak = sorted((t for t, (a, b) in stats.items() if b and a / b < 0.6), key=lambda t: stats[t][0] / stats[t][1])
    attempt = {"at": _now(), "answers": answers, "results": results, "score": score, "total": total, "pct": pct,
               "grade": _grade(pct), "weak": weak, "seconds": int(seconds or 0)}
    it.setdefault("review", {}).setdefault("attempts", []).append(attempt)
    notebooks.record_progress(nb, [{"topic": q.get("topic") or "General", "ok": r["score"] / max(1, r["max"]) >= 0.6}
                                   for q, r in zip(qs, results)], source="exam")
    notebooks.save(nb)
    notebooks.emit_item(nb, it)
    return attempt


# ── study plan ────────────────────────────────────────────────────────
async def gen_plan(nb, it, opts):
    try:
        exam = dt.date.fromisoformat(str(opts.get("exam_date")))
    except ValueError:
        exam = dt.date.today() + dt.timedelta(days=14)
    today = dt.date.today()
    if exam <= today:
        raise ValueError("Pick an exam date in the future.")
    days = [int(d) for d in (opts.get("days") or list(range(7))) if str(d).isdigit() and 0 <= int(d) <= 6] or list(range(7))
    try:
        minutes = max(15, min(int(opts.get("minutes") or 45), 240))
    except (TypeError, ValueError):
        minutes = 45
    dates = [today + dt.timedelta(days=k) for k in range((exam - today).days)
             if (today + dt.timedelta(days=k)).weekday() in days]
    if len(dates) > 45:                     # long runways stay readable: spread 45 sessions evenly
        step = len(dates) / 45
        dates = [dates[int(k * step)] for k in range(45)]
    if not dates:
        raise ValueError("No study days fit before the exam — pick more days of the week.")
    weak = notebooks.weak_topics(nb)[:6]
    notebooks.progress(nb, it, 15, "Planning your sessions")
    listing = ", ".join(f"{d.isoformat()} ({d.strftime('%a')})" for d in dates)
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 30000)}\n\n---\nMake a revision plan for a student whose exam is on {exam.isoformat()}. "
        f"They can study on exactly these dates: {listing}. Each session is about {minutes} minutes.\n"
        + (f"Their weak topics so far (give these extra time): {', '.join(weak)}.\n" if weak else "")
        + f"{_focus(opts)}\nCover every important topic in the sources first, then mix in spaced review, and use the last "
        "sessions for practice exams and weak spots. Tasks should use the notebook's tools where useful: "
        "\"Read …\", \"Flashcards: …\", \"Quiz: …\", \"Practice exam\", \"Audio overview: …\".\n"
        f"{_lang_rule(opts)}\nReturn JSON: {{\"title\": \"plan title\", \"sessions\": [{{\"date\": \"YYYY-MM-DD (one of the dates)\", "
        "\"topic\": \"main topic\", \"goal\": \"what they should be able to do after\", \"tasks\": [\"2-4 short tasks\"]}]}",
        max_tokens=7000, temperature=0.4,
        check=lambda d: "" if isinstance(d, dict) and len(d.get("sessions") or []) >= min(2, len(dates)) else "too few sessions")
    _set_title(it, data)
    allowed = {d.isoformat() for d in dates}
    sessions, used = [], set()
    for s in data["sessions"]:
        if not isinstance(s, dict):
            continue
        d = str(s.get("date") or "")[:10]
        if d not in allowed or d in used:
            free = [x for x in sorted(allowed) if x not in used]
            if not free:
                continue
            d = free[0]
        used.add(d)
        sessions.append({"id": _id("p"), "date": d, "topic": str(s.get("topic") or "Review")[:80],
                         "goal": str(s.get("goal") or "")[:240],
                         "tasks": [str(t)[:140] for t in (s.get("tasks") or [])][:5], "done": False})
    sessions.sort(key=lambda x: x["date"])
    remind = str(opts.get("time") or "").strip()
    it["data"] = {"exam_date": exam.isoformat(), "minutes": minutes, "days": days, "sessions": sessions,
                  "remind_at": remind if re.match(r"^\d{1,2}:\d{2}$", remind) else "", "weak": weak}
    notebooks.progress(nb, it, 90, "Finishing")
