"""Grounded chat: answers come only from the selected sources, with
numbered citations that point at the exact passages.

Live progress uses the main chat's shape (a turn with steps + a draft), so
the page can draw the same "Thinking" shimmer and step timeline.
"""

from __future__ import annotations

import asyncio
import re
import time

from core.notebook import llm
from core.notebook.store import _id, _now, notebooks

LONG_CONTEXT_CHARS = 80_000      # below this, every passage goes to the model

STYLES = {
    "default": "Answer clearly and helpfully, like a knowledgeable study partner.",
    "guide": ("Act as a learning guide. Help the student truly understand: explain step by step, use simple examples "
              "and analogies, check understanding with ONE short question at the end, and encourage them to think "
              "rather than just handing over answers when they're clearly working through a problem."),
    "analyst": ("Act as a sharp research analyst: precise, structured, compare viewpoints across sources, note "
                "agreements, contradictions and gaps in the evidence."),
}
LENGTHS = {"default": "", "shorter": "Keep the answer short: a few sentences or a tight list.",
           "longer": "Give a thorough, detailed answer with headings where useful."}

SYSTEM = """You are Canto Notebook, a study and research assistant inside CantoWork.
You answer ONLY from the numbered source passages provided. Rules:
- Every factual sentence must end with citations in square brackets that point to the passages it came from, like [3] or [2][5]. Use only passage numbers that exist.
- If the sources don't contain the answer, say so plainly ("Your sources don't cover …") and suggest what kind of source would help. Never invent facts. You may add brief general explanation to make something understandable, but mark it clearly as general knowledge (no citation).
- Write in clean Markdown: short paragraphs, **bold** key terms, bullet or numbered lists and tables where they help. No preamble like "Based on the sources".
- Answer in the language the user writes in.
- {style}
{length}
- On the very last line write: FOLLOW-UPS: <question 1> | <question 2> | <question 3>  (three short, specific follow-up questions the student might ask next, answerable from these sources)."""

NO_SOURCE_SYSTEM = """You are Canto Notebook, a study and research assistant inside CantoWork. This notebook has no sources selected yet.
Help the student get started: answer briefly from general knowledge (say it isn't from their sources), then suggest what sources to add
(textbook chapters, lecture notes, papers, YouTube lectures) or tell them they can use "Search the web for new sources" on the left.
Write in clean Markdown. On the very last line write: FOLLOW-UPS: <q1> | <q2> | <q3>"""


def _strip_followups(text: str) -> tuple[str, list[str]]:
    m = re.search(r"\n?\s*\**FOLLOW[- ]?UPS?\**\s*:\s*(.*)$", text, flags=re.I | re.S)
    if not m:
        return text.strip(), []
    qs = [q.strip(" -*•\"'") for q in re.split(r"\s*\|\s*|\n+", m.group(1)) if q.strip(" -*•\"'")]
    return text[:m.start()].rstrip(), [q for q in qs if len(q) > 3][:3]


def _renumber(text: str, passages: list[dict], titles: dict) -> tuple[str, list[dict]]:
    """[7][2] → [1][2] in order of first use, and the citation list."""
    order: dict[int, int] = {}
    cites: list[dict] = []

    def one(n: int) -> str:
        if n < 1 or n > len(passages):
            return ""
        if n not in order:
            order[n] = len(order) + 1
            p = passages[n - 1]
            cites.append({"n": order[n], "sid": p["sid"], "i": p["i"], "title": titles.get(p["sid"], "Source"),
                          "text": p["text"][:1600]})
        return f"[{order[n]}]"

    def group(m):
        nums = re.findall(r"\d+", m.group(0))
        out = "".join(one(int(x)) for x in nums)
        return out
    text = re.sub(r"\[(?:\s*\d+\s*(?:[,;–-]\s*|\]\s*\[)?)+\]", group, text)
    return text, cites


def _select(nb: dict, question: str, history: list[dict]) -> tuple[list[dict], str]:
    enabled = [s for s in nb["sources"] if s["status"] == "ready" and s.get("enabled", True)]
    if not enabled:
        return [], "none"
    ids = [s["id"] for s in enabled]
    ps = notebooks.passages(nb, ids)
    total = sum(len(p["text"]) for p in ps)
    if total <= LONG_CONTEXT_CHARS:
        return ps, "all"
    idx = notebooks.index(nb)
    all_ps = idx.passages
    allowed = set(ids)
    prev_q = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
    hits = [(sc, i) for sc, i in idx.search(f"{question} {question} {prev_q}", k=60) if all_ps[i]["sid"] in allowed][:16]
    chosen: list[int] = []
    for rank, (_, i) in enumerate(hits):
        for j in ([i - 1, i, i + 1] if rank < 4 else [i]):     # neighbours give the best hits context
            if 0 <= j < len(all_ps) and all_ps[j]["sid"] == all_ps[i]["sid"] and j not in chosen:
                chosen.append(j)
    if not chosen:                      # nothing matched the words: the start of each source
        for sid in ids:
            chosen += [k for k, p in enumerate(all_ps) if p["sid"] == sid][:3]
    chosen = chosen[:28]
    chosen.sort(key=lambda k: (ids.index(all_ps[k]["sid"]), all_ps[k]["i"]))
    return [all_ps[k] for k in chosen], "search"


async def ask(nid: str, text: str, *, source_ids: list[str] | None = None):
    nb = notebooks.get(nid)
    if notebooks.turns.get(nid):
        raise ValueError("Still answering the last question.")
    text = text.strip()
    user = {"id": _id("m"), "role": "user", "content": text, "ts": _now()}
    nb["messages"].append(user)
    notebooks.save(nb)
    turn = {"id": _id("t"), "started": _now(), "steps": [], "draft": "", "user": user["id"]}
    notebooks.turns[nid] = turn
    notebooks.emit({"type": "message", "nb": nid, "message": user})
    notebooks.emit({"type": "turn", "nb": nid, "turn": turn})
    notebooks.run(nb, "chat", _answer(nb, turn, text))
    return user


def stop(nid: str):
    t = notebooks.tasks.get(f"{nid}:chat")
    if t:
        t.cancel()


def _step(nb, turn, label, detail="", icon="sparkle", status="running") -> dict:
    st = {"id": _id("st"), "kind": "step", "label": label, "detail": detail, "icon": icon, "status": status}
    turn["steps"].append(st)
    notebooks.emit({"type": "turn", "nb": nb["id"], "turn": turn})
    return st


def _done(nb, turn, st, detail=None):
    st["status"] = "done"
    if detail is not None:
        st["detail"] = detail
    notebooks.emit({"type": "turn", "nb": nb["id"], "turn": turn})


async def _answer(nb: dict, turn: dict, question: str):
    nid = nb["id"]
    titles = {s["id"]: s["title"] for s in nb["sources"]}
    history = [m for m in nb["messages"][:-1] if m.get("role") in ("user", "assistant")][-8:]
    reply_text, cites, followups, error = "", [], [], ""
    try:
        enabled = [s for s in nb["sources"] if s["status"] == "ready" and s.get("enabled", True)]
        st = _step(nb, turn, "Reading your sources",
                   f"{len(enabled)} source{'s' if len(enabled) != 1 else ''} selected" if enabled else "No sources selected",
                   icon="book")
        await asyncio.sleep(0.15)
        passages, mode = await asyncio.to_thread(_select, nb, question, history)
        _done(nb, turn, st)
        if passages:
            n_src = len({p["sid"] for p in passages})
            st2 = _step(nb, turn, "Finding the relevant passages", icon="search")
            await asyncio.sleep(0.1)
            _done(nb, turn, st2, (f"Using all {len(passages)} passages" if mode == "all" else
                                  f"{len(passages)} passages from {n_src} source{'s' if n_src != 1 else ''}"))
        cfg = nb.get("chat_cfg") or {}
        style = cfg.get("custom") if cfg.get("style") == "custom" and cfg.get("custom") else STYLES.get(cfg.get("style"), STYLES["default"])
        if passages:
            system = SYSTEM.format(style=style, length=("- " + LENGTHS[cfg.get("length", "default")]) if LENGTHS.get(cfg.get("length", "default")) else "")
            ctx = "\n\n".join(f"[{k}] (from \"{titles.get(p['sid'], 'Source')}\")\n{p['text']}" for k, p in enumerate(passages, 1))
            user_msg = f"SOURCE PASSAGES:\n\n{ctx}\n\n---\nQuestion: {question}"
        else:
            system, user_msg = NO_SOURCE_SYSTEM, question
        try:   # a playbook from the shared skill library that fits this question
            from skills.skill_library import skill_context
            sk = skill_context(question, max_chars=3500)
            if sk:
                system += ("\n\n" + sk + "\n(Use the playbook only for how to shape the answer; facts still come "
                           "only from the sources, with citations.)")
        except Exception:
            pass
        msgs = [{"role": "system", "content": system}]
        for m in history:
            msgs.append({"role": m["role"], "content": re.sub(r"\[\d+\]", "", m["content"])[:3000]})
        msgs.append({"role": "user", "content": user_msg})

        last_emit = [0.0]

        def on_token(visible: str):
            body, _ = _strip_followups(visible)
            body = re.sub(r"\n?\s*\**FOLLOW[- ]?U?P?S?\**\s*:?\s*$", "", body, flags=re.I)
            turn["draft"] = body
            now = time.monotonic()
            if now - last_emit[0] > 0.08:
                last_emit[0] = now
                notebooks.emit({"type": "draft", "nb": nid, "turn": turn["id"], "draft": body})
        max_t = 3200 if cfg.get("length") == "longer" else 2000
        raw = await llm.complete(msgs, max_tokens=max_t, temperature=0.3, on_token=on_token, timeout=180)
        body, followups = _strip_followups(raw)
        reply_text, cites = _renumber(body, passages, titles) if passages else (body, [])
    except asyncio.CancelledError:
        reply_text = (turn.get("draft") or "").strip()
        error = "stopped"
    except Exception as e:
        error = str(e)[:400]
    duration = round(_now() - turn["started"], 1)
    for s in turn["steps"]:
        if s["status"] == "running":
            s["status"] = "done"
    msg = {"id": _id("m"), "role": "assistant", "content": reply_text or "", "ts": _now(), "citations": cites,
           "followups": followups, "activity": {"steps": turn["steps"], "duration": duration}}
    if error == "stopped":
        msg["stopped"] = True
    elif error:
        msg["error"] = error
    nb["messages"].append(msg)
    notebooks.turns.pop(nid, None)
    notebooks.save(nb)
    notebooks.emit({"type": "message", "nb": nid, "message": msg})
    notebooks.emit({"type": "turn", "nb": nid, "turn": None})
