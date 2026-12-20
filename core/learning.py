"""
CantoWork — background learning loop

After a turn with real work in it (5+ tool calls) or one where the user
corrected Canto, a helper model looks back at the turn and saves what is
worth keeping (Hermes Agent's background review):

  * facts about the user, their business and how they want things done;
  * a better skill: patch the skill that was loaded → else fold it into an
    existing umbrella skill → else a new CLASS-level skill. Never a one-off
    skill for this exact task. It reads a skill before rewriting it.

Every learned item is recorded with the chat it came from (provenance), is
listed in Settings › Memory and in Run history ("Learned"), and can be undone
there; forget_chat() removes everything one chat taught.

Safety: nothing is learned from a turn that read untrusted content (web,
email, other people's messages) or came from someone other than the owner,
so outside text can't plant instructions in skills or memory. Only the
user's own skills are changed, never built-in ones.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
import time
import uuid

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

MIN_TOOL_CALLS = 5
MAX_FACTS = 4
_lock = threading.Lock()
_running: set[str] = set()

_CORRECTION = re.compile(
    r"^\s*(no[,.! ]|nope|wrong|that'?s (not|wrong)|not (what|like) (i|that)|i (said|meant|asked)|you (forgot|missed|"
    r"didn'?t)|don'?t\b|do not\b|stop\b|instead\b|actually\b|please (don'?t|stop|use|always|never)|always\b|never\b|"
    r"next time\b|from now on\b|remember (to|that)\b)", re.I)

REVIEW_PROMPT = """You review a finished turn between a user and their AI assistant (Canto) to decide what is worth REMEMBERING for future turns. Most turns teach nothing new: then return empty results. Be selective.

1. FACTS: durable facts about the user, their business, people they work with, or how they want things done (preferences, rules, corrections they gave). Not facts about the task's topic, not things true only today, not anything already in KNOWN FACTS. At most 4, each one short sentence.

2. SKILL: only when this turn worked out a REUSABLE way of doing a kind of task (steps, pitfalls, tools that worked, what the user corrected) that will recur. In this order of preference:
   a. "update" a skill that was LOADED this turn (its text is below): return its full improved text;
   b. "update" an existing user skill from the list that covers this class of task (an umbrella): set name only, you will be shown it to merge into;
   c. "create" a new skill named for the CLASS of task (e.g. "weekly-sales-report", not "sales-report-for-acme-march").
   Never a skill for a one-off task. Never copy secrets, passwords, personal contact details or private message text into a skill. If unsure, "none".

Reply with JSON only:
{"facts": ["..."], "skill": {"action": "none|update|create", "name": "lowercase-name", "description": "one line: what it does and when to use it", "content": "the full SKILL.md body in markdown (for create, or for update of a loaded skill)", "why": "one short line"}}"""

MERGE_PROMPT = """Merge what was learned into this existing skill. Keep everything still valid, add the new steps/pitfalls in the right places, remove nothing the new lesson doesn't contradict. Return JSON only: {"description": "one line", "content": "the full new SKILL.md body (markdown, no front matter)"}"""


def _path() -> str:
    return os.path.join(get_data_dir(), "learned.json")


def _backup_dir() -> str:
    return os.path.join(get_data_dir(), "learned_backups")


def _load() -> list[dict]:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict]):
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items[-1000:], f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def enabled() -> bool:
    import config
    return bool(getattr(config, "BACKGROUND_LEARNING", True))


def is_correction(text: str) -> bool:
    return bool(_CORRECTION.search(re.sub(r"\[[^\]]*\]", " ", text or "")))


def should_review(tool_calls: int, user_text: str, tainted: str, owner: bool) -> bool:
    if not enabled() or tainted or not owner:
        return False
    return tool_calls >= MIN_TOOL_CALLS or is_correction(user_text)


# ── the review ──────────────────────────────────────────────────────────
def _turn_messages(history: list[dict]) -> tuple[list[dict], list[str]]:
    """This turn's messages (from the last real user message) and the skills it loaded."""
    start = 0
    for i in range(len(history) - 1, -1, -1):
        m = history[i]
        c = m.get("content")
        if m.get("role") == "user" and isinstance(c, str) and c.strip() and not c.lstrip().startswith("[CantoWork"):
            start = i
            break
    msgs = [m for m in history[start:] if m.get("role") != "system"]
    loaded = []
    for m in msgs:
        for tc in m.get("tool_calls") or []:
            fn = tc.get("function") or {}
            if fn.get("name") == "load_skill":
                try:
                    n = json.loads(fn.get("arguments") or "{}").get("name")
                except Exception:
                    n = None
                if n and n not in loaded:
                    loaded.append(n)
    return msgs, loaded


def _skill_text(info: dict) -> str:
    try:
        with open(os.path.join(info["dir"], "SKILL.md"), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _known_facts(brain) -> list[str]:
    try:
        return [f.get("fact", "") for f in brain.memory.manager.semantic_data.get("facts", [])][-60:]
    except Exception:
        return []


async def review(brain, history: list[dict], chat_id: str = "", run_id: str = ""):
    """Look back at the turn that just ended and save what's worth keeping."""
    key = chat_id or "-"
    if key in _running:
        return
    _running.add(key)
    try:
        await _review(brain, [dict(m) for m in history], chat_id, run_id)
    except Exception as e:
        log.debug("learning review failed: %s", e)
    finally:
        _running.discard(key)


async def _review(brain, history, chat_id, run_id):
    from core import quick_llm
    from skills.skill_library import scan
    msgs, loaded = _turn_messages(history)
    if len(msgs) < 2:
        return
    skills = scan()
    user_skills = {n: s for n, s in skills.items() if s["tier"] == "user"}
    loaded_text = "\n\n".join(f"### LOADED SKILL '{n}' ({skills[n]['tier']})\n{_skill_text(skills[n])[:6000]}"
                              for n in loaded if n in skills)
    listing = "\n".join(f"- {n}: {s['description'][:150]}" for n, s in list(user_skills.items())[:80]) or "(none)"
    facts = "\n".join(f"- {f}" for f in _known_facts(brain)) or "(none)"
    prompt = (f"KNOWN FACTS:\n{facts}\n\nUSER SKILLS:\n{listing}\n\n{loaded_text}\n\n"
              f"THE TURN (oldest first):\n{quick_llm.transcript(msgs, tool_clip=500, text_clip=2500, limit=30_000)}")
    text = await quick_llm.ask(brain, [{"role": "system", "content": REVIEW_PROMPT},
                                       {"role": "user", "content": prompt}], max_tokens=2500, timeout=120)
    data = quick_llm.parse_json(text)
    if not data:
        return
    learned: list[dict] = []
    for fact in (data.get("facts") or [])[:MAX_FACTS]:
        item = _add_fact(brain, str(fact).strip(), chat_id)
        if item:
            learned.append(item)
    sk = data.get("skill") or {}
    action = str(sk.get("action") or "none").lower()
    name = re.sub(r"[^a-z0-9._-]", "-", str(sk.get("name") or "").lower()).strip("-")[:60]
    if action in ("update", "create") and name:
        existing = skills.get(name)
        if existing and existing["tier"] != "user":
            # a built-in skill: learn into the user's own copy instead of changing it
            name, existing = name + "-mine", user_skills.get(name + "-mine")
        content, desc = str(sk.get("content") or ""), str(sk.get("description") or "")
        if existing and (action == "update") and (name not in loaded or not content.strip()):
            # read before write: merge into the umbrella skill
            merged = quick_llm.parse_json(await quick_llm.ask(brain, [
                {"role": "system", "content": MERGE_PROMPT},
                {"role": "user", "content": f"EXISTING SKILL:\n{_skill_text(existing)[:12000]}\n\nNEW LESSON:\n"
                                            f"{sk.get('why') or ''}\n{content[:6000]}"}], max_tokens=3500, timeout=120))
            content, desc = str(merged.get("content") or ""), str(merged.get("description") or desc)
        if content.strip() and len(content) > 120:
            item = _write_skill(name, desc or (existing or {}).get("description", ""), content, existing, chat_id,
                                str(sk.get("why") or ""))
            if item:
                learned.append(item)
    if not learned:
        return
    with _lock:
        items = _load()
        items.extend(learned)
        _save(items)
    try:
        from core import changes
        run = {"run_id": run_id or ("learn-" + time.strftime("%Y%m%d-%H")), "chat_id": chat_id,
               "source": "background", "title": "Canto learned from this chat"}
        for it in learned:
            changes.record("learning", "learned", it["title"], it.get("detail", ""),
                           {"type": "learned_forget", "id": it["id"]}, run=run)
    except Exception:
        pass
    log.info("Learned %d item(s) from chat %s: %s", len(learned), chat_id or "-",
             "; ".join(i["title"] for i in learned))
    try:
        from core import web_server
        await web_server.broadcast_app({"type": "learned", "chat_id": chat_id,
                                        "items": [{"id": i["id"], "title": i["title"]} for i in learned]})
    except Exception:
        pass


def _add_fact(brain, fact: str, chat_id: str) -> dict | None:
    if len(fact) < 8 or len(fact) > 400:
        return None
    try:
        mgr = brain.memory.manager
        facts = mgr.semantic_data.setdefault("facts", [])
        if any(f.get("fact", "").strip().lower() == fact.lower() for f in facts):
            return None
        lid = uuid.uuid4().hex[:10]
        import datetime
        facts.append({"fact": fact, "timestamp": datetime.datetime.now().isoformat(), "category": "general",
                      "source": "learned", "chat_id": chat_id, "learned_id": lid})
        mgr.save_all()
    except Exception as e:
        log.debug("learned fact not saved: %s", e)
        return None
    return {"id": lid, "kind": "fact", "title": f"Remembered: {fact[:140]}", "fact": fact, "chat_id": chat_id,
            "ts": time.time()}


def _write_skill(name: str, desc: str, content: str, existing: dict | None, chat_id: str, why: str) -> dict | None:
    import config
    lid = uuid.uuid4().hex[:10]
    backup = ""
    if existing:
        folder = existing["dir"]
        backup = os.path.join(_backup_dir(), lid)
        try:
            shutil.copytree(folder, backup)
        except OSError as e:
            log.debug("skill backup failed, not changing %s: %s", name, e)
            return None
    else:
        folder = os.path.join(config.USER_SKILLS_DIR, "learned", name)
    body = content.strip()
    if body.startswith("---"):          # keep the model's front matter out; ours carries provenance
        body = re.sub(r"^---.*?---\s*", "", body, flags=re.S)
    desc = " ".join((desc or "").split())[:300]
    text = (f"---\nname: {name}\ndescription: {desc}\nlearned_from_chat: {chat_id}\n"
            f"learned_at: {time.strftime('%Y-%m-%d')}\n---\n\n{body}\n")
    try:
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(text)
    except OSError as e:
        log.debug("learned skill not written: %s", e)
        return None
    verb = "Improved the skill" if existing else "Made a new skill"
    return {"id": lid, "kind": "skill", "title": f"{verb} {name}", "detail": why[:300], "name": name,
            "dir": folder, "backup": backup, "created": not existing, "chat_id": chat_id, "ts": time.time()}


# ── listing and undo ────────────────────────────────────────────────────
def items(include_forgotten: bool = False) -> list[dict]:
    with _lock:
        data = _load()
    return [i for i in reversed(data) if include_forgotten or not i.get("forgotten")]


def _forget_item(it: dict, brain=None) -> str:
    if it.get("forgotten"):
        return "Already forgotten."
    if it["kind"] == "fact":
        try:
            if brain is None:
                from core import web_server
                brain = web_server._orchestrator.brain
            mgr = brain.memory.manager
            facts = mgr.semantic_data.get("facts", [])
            keep = [f for f in facts if f.get("learned_id") != it["id"]]
            if len(keep) != len(facts):
                mgr.semantic_data["facts"] = keep
                mgr.save_all()
        except Exception as e:
            return f"Couldn't remove the fact: {e}"
        msg = "Forgot the fact."
    else:
        folder = it.get("dir") or ""
        if it.get("created"):
            if os.path.isdir(folder):
                shutil.rmtree(folder, ignore_errors=True)
            msg = f"Removed the skill {it.get('name')}."
        elif it.get("backup") and os.path.isdir(it["backup"]):
            if os.path.isdir(folder):
                shutil.rmtree(folder, ignore_errors=True)
            shutil.copytree(it["backup"], folder)
            msg = f"Put the skill {it.get('name')} back the way it was."
        else:
            msg = "The earlier version of that skill isn't saved any more."
    it["forgotten"] = time.time()
    return msg


def forget(item_id: str) -> str:
    with _lock:
        data = _load()
        it = next((i for i in data if i["id"] == item_id), None)
        if not it:
            return "Nothing learned with that id."
        msg = _forget_item(it)
        _save(data)
    return msg


def undo(u: dict) -> str:
    """Run history undo (core/changes.py, type learned_forget)."""
    return forget(u.get("id", ""))


def forget_chat(chat_id: str) -> int:
    """Remove everything one chat taught (facts and skill changes)."""
    if not chat_id:
        return 0
    n = 0
    with _lock:
        data = _load()
        for it in reversed(data):          # newest first, so skill backups unwind in order
            if it.get("chat_id") == chat_id and not it.get("forgotten"):
                _forget_item(it)
                n += 1
        if n:
            _save(data)
    return n
