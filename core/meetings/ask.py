"""Questions about one or many meetings, answered from their transcripts with citations.

    resolve()  "the Acme call last week and Monday's stand-up" → meeting ids
    ask()      passages from those meetings → cited answer ([n] → transcript line)
"""

from __future__ import annotations

import re
import time

from core.notebook import llm
from core.notebook.chat import _renumber, _strip_followups
from core.notebook.sources import Index
from utils.logger import get_logger

from .notes import GUARD
from .store import fmt_time, meetings, new_id, speaker_label

log = get_logger("meetings")

PASSAGE_CHARS = 480


def _passages(m: dict) -> list[dict]:
    """Consecutive transcript lines grouped into ~900-character passages."""
    out, cur, size = [], [], 0
    for s in m["segments"]:
        line = f"[{fmt_time(s['t0'])}] {speaker_label(m, s)}: {s['text']}"
        if size + len(line) > PASSAGE_CHARS and cur:
            out.append(cur)
            cur, size = [], 0
        cur.append((s, line))
        size += len(line) + 1
    if cur:
        out.append(cur)
    return [{"sid": m["id"], "i": i, "seg": grp[0][0]["id"], "t0": grp[0][0]["t0"],
             "text": "\n".join(line for _, line in grp)} for i, grp in enumerate(out)]


def _when(m: dict) -> str:
    return time.strftime("%a %d %b %Y, %H:%M", time.localtime(m.get("started") or m.get("created") or 0))


def _catalog(limit: int = 80) -> list[dict]:
    rows = []
    for m in meetings.all()[:limit]:
        if not m["segments"]:
            continue
        n = m.get("notes") or {}
        rows.append({"id": m["id"], "title": m["title"], "when": _when(m), "app": m.get("app") or "",
                     "people": (n.get("people") or [])[:8], "topics": (n.get("topics") or [])[:6],
                     "gist": (n.get("summary") or n.get("rolling") or "")[:240].replace("\n", " ")})
    return rows


async def resolve(question: str) -> tuple[list[str], str]:
    """Which meetings the question is about. ([ids], short reason)."""
    rows = _catalog()
    if not rows:
        return [], "There are no recorded meetings yet."
    if len(rows) == 1:
        return [rows[0]["id"]], "your only meeting"
    today = time.strftime("%A %d %B %Y, %H:%M")
    lines = "\n".join(f"- id={r['id']} | {r['when']} | {r['title']}" + (f" | {r['app']}" if r['app'] else "")
                      + (f" | people: {', '.join(r['people'])}" if r['people'] else "")
                      + (f" | topics: {', '.join(r['topics'])}" if r['topics'] else "")
                      + (f" | {r['gist']}" if r['gist'] else "") for r in rows)
    prompt = (f"Now is {today}. These are the user's recorded meetings, newest first:\n{lines}\n\n"
              f"User's question: {question}\n\n"
              "Which meetings is the question about? Match on dates/weekdays ('yesterday', 'last Monday'), titles, "
              "people, companies and topics. If the question names two meetings to compare, return both. If it "
              "doesn't point at specific meetings, return the ones most likely to hold the answer (max 5). "
              'Reply with JSON only: {"ids": ["…"], "reason": "one short line"}')
    valid = {r["id"] for r in rows}
    try:
        data = await llm.complete_json(prompt, max_tokens=500, temperature=0.1,
                                       check=lambda d: "" if isinstance(d, dict) and isinstance(d.get("ids"), list) else "need ids list")
        ids = [i for i in data["ids"] if i in valid][:6]
        if ids:
            return ids, str(data.get("reason") or "")[:200]
    except Exception as e:
        log.info("[MEETINGS] resolver fell back to search: %s", str(e)[:120])
    # fallback: keyword search over every meeting
    allp = [p for r in rows for p in _passages(meetings.get(r["id"]))]
    hits = Index(allp).search(question, k=20) if allp else []
    ids = []
    for _, i in hits:
        if allp[i]["sid"] not in ids:
            ids.append(allp[i]["sid"])
    return (ids[:3] or [rows[0]["id"]]), "best keyword matches"


def _select(ms: list[dict], question: str) -> list[dict]:
    """Best passages across the meetings, with a few from each so comparisons have both sides."""
    allp = [p for m in ms for p in _passages(m)]
    if not allp:
        return []
    total = sum(len(p["text"]) for p in allp)
    if total < 26000:
        return allp                         # small enough: give the model everything
    idx = Index(allp)
    picked: list[int] = []
    for _, i in idx.search(question, k=18):
        picked.append(i)
    for m in ms:                            # at least 3 per meeting
        own = [i for i, p in enumerate(allp) if p["sid"] == m["id"]]
        sub = Index([allp[i] for i in own]).search(question, k=3)
        got = [own[j] for _, j in sub] or own[:2]
        picked += [i for i in got if i not in picked]
    picked = sorted(set(picked), key=lambda i: (allp[i]["sid"], allp[i]["i"]))
    return [allp[i] for i in picked][:40]


async def ask(question: str, ids: list[str] | None = None, *, on_token=None, history: list[dict] | None = None,
              save: bool = True) -> dict:
    question = (question or "").strip()
    if not question:
        raise ValueError("Ask a question.")
    reason = ""
    ids = [i for i in (ids or []) if meetings.get(i)]
    explicit = len(ids) == 1
    if not ids:
        ids, reason = await resolve(question)
    ms = [meetings.get(i) for i in ids if meetings.get(i)]
    ms = [m for m in ms if m["segments"]]
    if not ms:
        return {"answer": "I don't have any transcript to answer from yet." if not ids else
                "Those meetings don't have any transcript yet.", "cites": [], "ids": ids, "reason": reason}
    passages = _select(ms, question)
    titles = {m["id"]: m["title"] for m in ms}
    heads = []
    for k, m in enumerate(ms):
        n = m.get("notes") or {}
        summ = (n.get("summary") or n.get("rolling") or "").strip()
        heads.append(f"Meeting {chr(65 + k)}: \"{m['title']}\" — {_when(m)}, {fmt_time(m.get('duration') or 0)} long"
                     + (f"\nIts summary (made by CantoWork, may be incomplete): {summ[:1500]}" if summ else ""))
    numbered = "\n\n".join(f"[{i + 1}] (Meeting {chr(65 + [m['id'] for m in ms].index(p['sid']))}) {p['text']}"
                           for i, p in enumerate(passages))
    you = meetings.your_name() or "the user"
    system = (f"You answer {you}'s questions about their recorded meetings, using only the transcript passages "
              f"given. {GUARD} Lines marked '(you)' or 'You' are {you}; 'Others' is everyone else on the call; "
              "'Room' is a single microphone that heard everyone; 'Speaker' lines come from an uploaded recording "
              "where voices aren't separated — work out who is talking from context when you can.\n"
              "Rules:\n- Cite every claim with the passage number in square brackets, like [3] or [2][5].\n"
              "- When the question covers several meetings, compare them clearly (what each said, what changed, "
              "what conflicts) and name which meeting each point comes from.\n"
              "- If the transcripts don't contain the answer, say so plainly — never guess or fill gaps.\n"
              "- Be concise; use Markdown bullets or a small table when it helps.\n"
              "- On the very last line write FOLLOW-UPS: then three short, specific follow-up questions the user "
              "might ask next about these meetings, separated by ' | ' (write the real questions).")
    user = ("\n\n".join(heads) + f"\n\n<transcript>\n{numbered}\n</transcript>\n\nQuestion: {question}")
    try:   # a playbook from the shared skill library that fits this question (e.g. a recap format)
        from skills.skill_library import skill_context
        sk = skill_context(question, max_chars=3000)
        if sk:
            system += ("\n\n" + sk + "\n(Use the playbook only for how to shape the answer; facts still come only "
                       "from the transcripts, with citations.)")
    except Exception:
        pass
    msgs = [{"role": "system", "content": system}]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("text"):
            msgs.append({"role": h["role"], "content": h["text"][:3000]})
    msgs.append({"role": "user", "content": user})
    raw = await llm.complete(msgs, max_tokens=2500, temperature=0.3, on_token=on_token)
    body, follow = _strip_followups(raw)
    follow = [q for q in follow if not re.fullmatch(r"<?\s*q\d\s*>?|question \d", q.strip(), flags=re.I)]
    body, cites = _renumber(body, passages, titles)
    by_key = {(p["sid"], p["i"]): p for p in passages}
    for c in cites:
        p = by_key.get((c["sid"], c["i"]))
        if p:
            c.update(mid=p["sid"], seg=p["seg"], t0=p["t0"], time=fmt_time(p["t0"]))
    result = {"answer": body, "cites": cites, "followups": follow, "ids": [m["id"] for m in ms], "reason": reason}
    if save:
        item = {"id": new_id("q"), "at": time.time(), "question": question, **result}
        if explicit and len(ms) == 1:
            m = ms[0]
            m["chat"].append({"role": "user", "text": question, "at": item["at"]})
            m["chat"].append({"role": "assistant", "text": body, "cites": cites, "followups": follow, "at": time.time()})
            meetings.save(m)
        else:
            meetings.save_ask(item)
        result["id"] = item["id"]
    return result


def search(query: str, limit: int = 10) -> list[dict]:
    """Keyword search across every transcript → [{mid, title, when, time, text}]."""
    allp = []
    for m in meetings.all():
        allp += _passages(m)
    if not allp or not re.search(r"\w", query or ""):
        return []
    out = []
    for score, i in Index(allp).search(query, k=limit):
        p = allp[i]
        m = meetings.get(p["sid"])
        out.append({"mid": p["sid"], "title": m["title"], "when": _when(m), "time": fmt_time(p["t0"]),
                    "seg": p["seg"], "text": p["text"][:600], "score": round(score, 2)})
    return out
