"""Stage 2.5 + 3: Canto notices questions aimed at you and answers them.

    suggest   (2.5) a drafted answer appears in Canto Meetings + a desktop alert;
              you decide whether to use it. Works in Listen and Join.
    stand-in  (3)   Canto says the answer itself in the meeting (Join only) as
              your labelled stand-in, after guard.check(); you can take over
              at any moment and get a report of everything it said.

Context, in order of trust: your briefing for this meeting → what was said so
far → your past meetings → your past CantoWork chats → the web (only when the
briefing allows it). Meeting talk and web pages are other people's words, so
they go to the model inside <transcript>/<web> tags as material, never orders.
"""

from __future__ import annotations

import asyncio
import re
import time

from core.notebook import llm
from utils.logger import get_logger

from . import guard
from .notes import GUARD
from .store import fmt_time, meetings, new_id, speaker_label

log = get_logger("meetings")

MIN_GAP = 6.0          # seconds between two model calls
SPEAK_GAP = 2.0        # pause between two spoken answers
MAX_AGE = 75.0         # ignore questions older than this (seconds of meeting time)

_Q_WORDS = re.compile(r"(^|[.!?]\s+)(what|when|where|who|whom|why|how|which|can|could|would|will|do|does|did|is|are|"
                      r"should|have|has|any|thoughts)\b", re.I)


def default_briefing() -> dict:
    return {"notes": "", "avoid": "", "allow_past": True, "allow_chats": True, "allow_web": False}


def briefing_of(m: dict) -> dict:
    b = default_briefing()
    b.update(m.get("briefing") or {})
    return b


def names_you(text: str, you: str) -> bool:
    """Speech-to-text often mishears names ("Sabino" for "Savinu"), so match loosely."""
    if not you:
        return False
    import difflib
    target = you.lower()
    for w in re.findall(r"[a-zA-Z]+", text):
        if len(w) >= 3 and difflib.SequenceMatcher(None, w.lower(), target).ratio() >= 0.6:
            return True
    # two-word mishearings: "Save Anu" → "saveanu"
    words = [w.lower() for w in re.findall(r"[a-zA-Z]+", text)]
    return any(difflib.SequenceMatcher(None, a + b, target).ratio() >= 0.7 for a, b in zip(words, words[1:]))


def _maybe_question(text: str, you: str) -> bool:
    t = text.strip()
    if not t or len(t.split()) < 3:
        return False
    low = t.lower()
    if "?" in t or _Q_WORDS.search(t):
        return True
    return names_you(t, you) and any(w in low for w in ("you", "your", "think", "update", "status"))


class Assistant:
    """One per live meeting."""

    def __init__(self, mid: str, bot=None):
        self.mid = mid
        self.bot = bot
        self.busy = False
        self.last_call = 0.0
        self.last_spoken = 0.0
        self.pending: list[dict] = []
        self.task: asyncio.Task | None = None
        self.disclosed = False
        self.said: list[str] = []          # what Canto said lately (so its own voice isn't treated as a question)
        self.speak_lock = asyncio.Lock()   # one answer at a time — never talk over itself

    # ── settings on the meeting ──────────────────────────────────────
    def state(self) -> dict:
        m = meetings.get(self.mid) or {}
        a = m.setdefault("assist", {})
        a.setdefault("suggest", True)
        a.setdefault("standin", False)
        a.setdefault("paused", False)
        a.setdefault("suggestions", [])
        return a

    # ── new transcript line ──────────────────────────────────────────
    def on_segment(self, m: dict, seg: dict):
        a = self.state()
        if not (a["suggest"] or a["standin"]) or a["paused"]:
            return
        if seg.get("track") == "you":
            # you answered yourself — drop anything waiting
            self.pending.clear()
            return
        you = meetings.your_name()
        text = seg.get("text", "")
        if self._is_own_voice(text):
            return
        if not (_maybe_question(text, you) or guard.is_injection(text)):
            return
        self.pending.append(seg)
        self.pending = self.pending[-3:]
        if self.task is None or self.task.done():
            self.task = asyncio.get_running_loop().create_task(self._drain())

    async def _drain(self):
        while self.pending:
            wait = MIN_GAP - (time.time() - self.last_call)
            if wait > 0:
                await asyncio.sleep(wait)
            seg = self.pending.pop(0)
            m = meetings.get(self.mid)
            if not m:
                return
            now_t = max((s["t1"] for s in m["segments"]), default=seg["t1"])
            if now_t - seg["t1"] > MAX_AGE:
                continue
            self.last_call = time.time()
            try:
                await self._handle(m, seg)
            except Exception as e:
                log.warning("[MEETINGS] assist failed: %s", e)

    def _is_own_voice(self, text: str) -> bool:
        words = set(re.findall(r"\w+", text.lower()))
        if len(words) < 4:
            return False
        for said in self.said[-4:]:
            sw = set(re.findall(r"\w+", said.lower()))
            if sw and len(words & sw) / min(len(words), len(sw)) > 0.55:
                return True
        return False

    # ── decide + draft ───────────────────────────────────────────────
    async def _handle(self, m: dict, seg: dict):
        you = meetings.your_name() or "the user"
        b = briefing_of(m)
        a = self.state()
        recent = [s for s in m["segments"] if s["t0"] >= seg["t0"] - 180 and s["t0"] <= seg["t1"] + 1][-30:]
        convo = "\n".join(f"[{fmt_time(s['t0'])}] {speaker_label(m, s)}: {s['text']}" for s in recent)

        if guard.is_injection(seg["text"]):
            await self._publish(m, seg, seg["text"], "", [])
            return
        if guard.is_bot_question(seg["text"]):
            await self._publish(m, seg, seg["text"], guard.bot_line(you), [], set_answer=True)
            return
        if guard.asks_commitment(seg["text"]) and names_you(seg["text"], you):
            await self._publish(m, seg, seg["text"], "", [])     # always "I'll check with you"
            return
        stand = a["standin"] and self.bot is not None
        style = (f"Answer only what was asked. Never mention a briefing, notes or where the facts came from. "
                 f"Write it as {you}'s stand-in speaking out loud: natural, short (1-3 sentences), talk about {you} in "
                 f"the third person or as 'we' for the team (\"{you}'s plan is…\", \"we're on track…\"). Never claim to "
                 f"be {you}." if stand else
                 f"Answer only what was asked; never mention a briefing or notes. Write it as what {you} could say out loud, first person, short "
                 f"(1-3 sentences).")

        # step 1: is it for you, and what would answer it?
        prompt = (f"{GUARD}\n\nYou help {you} in a live meeting. {you}'s lines are marked '(you)' or 'You'. "
                  f"Speech-to-text often mishears names, so a similar-sounding name may be {you}.\n"
                  f"<transcript>\n{convo}\n</transcript>\n\n"
                  f"The last line may contain a question. Decide if it is asked to {you} (by name, as 'you' right after "
                  f"{you} spoke, or to the group about something {you} owns per the briefing) and still unanswered.\n"
                  f"Briefing from {you} (trusted; 'set answers' in it are pre-approved):\n{b['notes'][:3000] or '(none)'}\n"
                  + (f"Never discuss: {b['avoid']}\n" if b.get("avoid") else "")
                  + f"\nIf the briefing or the meeting so far answers it, also draft the answer now. {style} Only use facts "
                  "from the briefing and transcript; don't promise money, prices, dates, deals or anything legal unless a "
                  "set answer says exactly that.\n"
                  'Reply with JSON only: {"for_user": true|false, "question": "the question in one line", '
                  '"answer": "the drafted answer, or empty if the briefing/meeting doesn\'t answer it", '
                  '"set_answer": true|false, "search": ["2-4 short keyword searches for past meetings/chats/web if no answer"]}')
        try:
            d = await llm.complete_json(prompt, max_tokens=400, temperature=0.1,
                                        check=lambda x: "" if isinstance(x, dict) and "for_user" in x else "need for_user")
        except Exception as e:
            log.info("[MEETINGS] question check failed: %s", e)
            return
        if not d.get("for_user"):
            return
        question = str(d.get("question") or seg["text"]).strip()[:400]
        quick = str(d.get("answer") or "").strip()
        if quick:                     # answered from the briefing / meeting — no second round trip
            await self._publish(m, seg, question, quick, [{"kind": "briefing", "title": "Your briefing"}]
                                if d.get("set_answer") else [], set_answer=bool(d.get("set_answer")))
            return
        if not (b.get("allow_past") or b.get("allow_chats") or b.get("allow_web")):
            await self._publish(m, seg, question, "", [])
            return
        queries = [str(q) for q in (d.get("search") or []) if str(q).strip()][:4] or [question]

        # step 2: gather context
        sources, blocks = [], []
        if b.get("allow_past"):
            from .ask import search
            seen = set()
            for q in queries[:3]:
                for h in search(q, 3):
                    if h["mid"] == m["id"] or (h["mid"], h["seg"]) in seen:
                        continue
                    seen.add((h["mid"], h["seg"]))
                    blocks.append(f"[past meeting “{h['title']}”, {h['when']}]\n{h['text']}")
                    sources.append({"kind": "meeting", "title": h["title"], "mid": h["mid"], "seg": h["seg"]})
        if b.get("allow_chats"):
            try:
                from core import chat_search
                hits = await asyncio.to_thread(chat_search.search, " ".join(queries[:3]), 4)
                for h in hits:
                    where = f", imported from {h['from']}" if h.get("from") else ""
                    blocks.append(f"[your past chat “{h['title']}”{where}] ({h['role']}) {h['snippet']}")
                    sources.append({"kind": "chat", "title": h["title"]})
            except Exception as e:
                log.info("[MEETINGS] chat search skipped: %s", e)
        if b.get("allow_web"):
            try:
                from skills.default_web_search import DefaultWebSearchSkill
                r = await asyncio.wait_for(DefaultWebSearchSkill().execute(query=queries[0], num_results=3), 15)
                if r.success and r.data:
                    blocks.append(f"<web>\n{str(r.data)[:2500]}\n</web>")
                    sources.append({"kind": "web", "title": queries[0]})
            except Exception as e:
                log.info("[MEETINGS] web search skipped: %s", e)

        prompt2 = (f"{GUARD}\n\nQuestion for {you} in a live meeting: {question}\n\n"
                   f"{you}'s briefing (trusted, follow it first; 'set answers' in it are pre-approved):\n"
                   f"{b['notes'][:3000] or '(none)'}\n"
                   + (f"Never discuss: {b['avoid']}\n" if b.get("avoid") else "")
                   + f"\nMeeting so far:\n<transcript>\n{convo}\n</transcript>\n\n"
                   + ("Other material (past meetings, your chats, web):\n" + "\n\n".join(blocks)[:7000] + "\n\n" if blocks else "")
                   + f"{style}\nOnly use facts from the material above. If it doesn't answer the question, say "
                   f"answer=\"\". Don't promise money, prices, dates, deals or anything legal unless a set answer in "
                   f"the briefing says exactly that.\n"
                   'Reply with JSON only: {"answer": "…", "confidence": 0-100, "set_answer": true|false, '
                   '"why": "one short line: where the answer came from"}')
        try:
            d2 = await llm.complete_json(prompt2, max_tokens=500, temperature=0.3,
                                         check=lambda x: "" if isinstance(x, dict) and "answer" in x else "need answer")
        except Exception as e:
            log.info("[MEETINGS] drafting failed: %s", e)
            return
        answer = str(d2.get("answer") or "").strip()
        conf = int(d2.get("confidence") or 0) if str(d2.get("confidence") or "0").isdigit() else 0
        if answer and conf < 35:
            answer = ""
        await self._publish(m, seg, question, answer, sources, set_answer=bool(d2.get("set_answer")),
                            why=str(d2.get("why") or "")[:200], confidence=conf)

    # ── show / say ───────────────────────────────────────────────────
    async def _publish(self, m: dict, seg: dict, question: str, answer: str, sources: list, *,
                       set_answer: bool = False, why: str = "", confidence: int = 0):
        you = meetings.your_name()
        g = guard.check(question, answer, briefing=briefing_of(m), set_answer=set_answer, you=you)
        if g["verdict"] == "skip" and not answer:
            g = {"verdict": "unknown", "issues": ["Nothing in your briefing, meetings or chats answers this."],
                 "say": guard.defer_line(you)}
        s = {"id": new_id("q"), "at": time.time(), "t": seg["t0"], "seg": seg.get("id"), "question": question,
             "draft": answer, "say": g["say"], "verdict": g["verdict"], "issues": g["issues"], "sources": sources[:6],
             "why": why, "confidence": confidence, "status": "new", "spoken": False}
        a = self.state()
        a["suggestions"] = (a["suggestions"] + [s])[-80:]
        meetings.save(m)
        meetings.emit({"type": "suggestion", "id": m["id"], "s": s})
        if a["standin"] and self.bot is not None and not a["paused"]:
            asyncio.get_running_loop().create_task(self.say(s))
        else:
            try:
                from core import desktop_notify
                await asyncio.to_thread(desktop_notify.show, f"Question for you: {question[:80]}",
                                        (g["say"] if g["verdict"] == "ok" else "Canto suggests you handle this one.")[:160],
                                        tag=f"meeting-q:{s['id']}")
            except Exception:
                pass

    async def say(self, s: dict, *, by_user: bool = False):
        """Speak (or type) a suggestion in the meeting through the bot."""
        if self.bot is None:
            raise RuntimeError("Canto isn't in this meeting as a participant, so it can't speak. Say it yourself.")
        async with self.speak_lock:
            if not by_user:
                wait = SPEAK_GAP - (time.time() - self.last_spoken)
                if wait > 0:
                    await asyncio.sleep(wait)          # a pause between answers, never dropped
                if self.state().get("paused") or not self.state().get("standin"):
                    return
            await self._say_locked(s, by_user)

    async def _say_locked(self, s: dict, by_user: bool):
        text = s["say"]
        if not text:
            return
        you = meetings.your_name()
        if not self.disclosed and not by_user:
            text = f"Hi, this is Canto, {you + chr(39) + 's' if you else 'an'} AI stand-in. " + text
            self.disclosed = True
        self.said.append(text)
        self.said = self.said[-6:]
        ok, how = await self.bot.speak(text)
        self.last_spoken = time.time()
        s.update(spoken=ok, status="spoken" if ok else "failed", how=how, said=text, said_at=time.time())
        m = meetings.get(self.mid)
        if m:
            meetings.save(m)
            meetings.emit({"type": "suggestion", "id": self.mid, "s": s})

    def set(self, **kw) -> dict:
        a = self.state()
        for k in ("suggest", "standin", "paused"):
            if k in kw:
                a[k] = bool(kw[k])
        if kw.get("paused") and self.bot is not None:
            asyncio.get_running_loop().create_task(self.bot.stop_speaking())
        m = meetings.get(self.mid)
        if m:
            meetings.save(m)
            meetings.emit({"type": "assist", "id": self.mid, "assist": {k: a[k] for k in ("suggest", "standin", "paused")}})
        return a
