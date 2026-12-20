"""
CantoWork — Persistent mode (∞)

A normal turn ends when the agent answers. A Persistent turn doesn't: the
answer is delivered to the chat, and the agent is woken again with no new
message from the user. It then follows up on the work it just finished (waits
for a build, checks that a change took effect, watches for a reply) and paces
itself with the `sleep` tool, until the user puts it to sleep, the time limit
passes or the cost cap is reached. Messages the user sends meanwhile steer the
running turn (core/sessions.py) and wake it from a sleep.

Same design as Codex's Persistent reasoning effort (openai/codex: a
"persistent" effort level, proactivity instructions as tracked developer
context, a clock.sleep tool that ends early on new input, a per-turn time
budget with a deadline shown to the model), built into our own loop:

  * switched on per message with the effort "persistent" (composer slider or
    /persistent), for app chats only, on models able to do long unattended
    work (not the free ones unless PERSISTENT_FREE_MODELS);
  * the rules below are pinned to every request while the turn runs, so they
    survive history trimming and model switches;
  * each delivered answer becomes its own chat bubble (activity.Turn
    checkpoint), the turn stays open underneath;
  * a wake-up that does no tool work puts the turn to rest until something
    happens (Codex: no-tool continuations aren't repeated); repeated wake-ups
    that only re-check back off;
  * Persistent mode never widens permissions: the permission gateway, the
    approval cards and Full access apply exactly as before. A card that would
    park (core/approvals.py) is answered INTO the running turn instead.
  * the state is saved in the task journal, so a Persistent task that was
    running when CantoWork closed carries on by itself at the next start.
"""
from __future__ import annotations

import asyncio
import contextvars
import datetime as _dt
import re
import time

from utils.logger import get_logger

log = get_logger(__name__)

EFFORT = "persistent"
TOOLS = ("sleep", "notify_user")          # only offered while a Persistent turn runs
MAX_SLEEP_MS = 12 * 3600 * 1000

# time limits the user can pick when switching it on (seconds; "until stopped"
# is 24 h that renews whenever the user writes, so it can't run unwatched forever)
BUDGETS = {"30m": 1800, "2h": 7200, "8h": 8 * 3600, "24h": 24 * 3600, "until_stopped": 24 * 3600}
DEFAULT_BUDGET = "2h"
DEFAULT_COST_CAP = 2.0                     # US$ per Persistent turn (Settings PERSISTENT_COST_CAP_USD)

IDLE_MARK = re.compile(r"^\s*\[\[\s*idle\s*\]\]\s*\.?\s*$", re.I)
_IDLE_ANY = re.compile(r"\[\[\s*idle\s*\]\]", re.I)
WRAP_ROUNDS = 3                            # tool rounds allowed after the deadline before a forced wrap-up
RECHECK_BASE, RECHECK_MAX = 60.0, 900.0    # back-off when wake-ups only re-check (s): 1, 2, 4 … 15 min

INSTRUCTIONS = """PERSISTENT MODE (∞) is on for this chat. Your turn does not end when you give an answer: after each answer you are woken again, with no new user message, until the user puts you to sleep or the time limit is reached.

When you are woken without a new user request:
- Look for follow-ups that directly support the work you just finished: close an open loop, wait for a result the task depends on (a build, a render, a reply, a deploy, a file, a price), or check that a change really took effect. Don't invent new or unrelated work. Use what you know about the user to decide what matters, never to assume new permission.
- Before you start a follow-up, be clear about its scope, the outcome you want to establish, the evidence that proves it, and when you'll stop. Stop when the outcome is established, the user cancels or replaces it, it stops being relevant, the observation window the task implies is over, or you need the user's input or permission to go on. "Still running", "pending", "no change yet" or an inconclusive check is NOT done.
- Wait with the `sleep` tool, never with busy loops or repeated identical checks. Keep any check rhythm the user asked for. Otherwise use short waits while things move fast (about 1-3 minutes) and longer ones when progress is slow. Don't sleep long while an earlier check is already due. A new message from the user ends a sleep early.
- If there is nothing useful left to do, reply with exactly [[idle]] and nothing else. You stay available: the user's next message wakes you.

Messages:
- Being woken, or a tool result arriving, is not a reason to message the user. Work quietly between meaningful changes. Speak up for a real result, a real blocker, or something that needs the user.
- Never repeat an answer, question, blocker or approval request you already gave, unless the user asks again or new information changes it. One reply is enough for thanks or a greeting.
- When you do report, lead with the finding or result, as a natural part of the conversation. Don't announce "follow-up tasks", don't say "the follow-up is complete", don't narrate your bookkeeping.
- Use `notify_user` for a short update in the middle of long work when the user would want to know now. Use it sparingly.
- A question the user hasn't answered stays open: carry on with authorised work that doesn't depend on it, or wait quietly.

Memory across sleeps: keep the target, the last known state, the stop condition and the next check in your todo plan, so the work survives sleeps, context trimming and restarts.

Permission: persistence does NOT widen what you may do. Safe checks and reads within what the user already asked for are fine. Anything that needs new authority, clearly widens the scope, or changes things outside what was already agreed (sending, buying, posting, deleting, contacting someone, spending money): describe it and get the user's OK first (ask_user, or the approval card the action raises). Never treat being woken as permission."""

_current: contextvars.ContextVar["PersistentRun | None"] = contextvars.ContextVar("cw_persistent", default=None)
_runs: dict[str, "PersistentRun"] = {}


# ── settings ─────────────────────────────────────────────────────────────
def _cfg(name: str, default):
    import os
    import config
    v = os.getenv(name)
    if v is None or v == "":
        v = getattr(config, name, default)
    return v


def enabled() -> bool:
    return str(_cfg("PERSISTENT_MODE", "1")).lower() not in ("0", "false", "off", "")


def cost_cap() -> float:
    try:
        return max(0.0, float(_cfg("PERSISTENT_COST_CAP_USD", DEFAULT_COST_CAP)))
    except (TypeError, ValueError):
        return DEFAULT_COST_CAP


def eligible(model: str) -> bool:
    """Long unattended work needs a capable model: free ones aren't offered
    it unless PERSISTENT_FREE_MODELS is on (testing)."""
    if not model:
        return False
    if str(_cfg("PERSISTENT_FREE_MODELS", "0")).lower() in ("1", "true", "on"):
        return True
    try:
        from core import usage
        return not usage.is_free(model)
    except Exception:
        return True


def _fmt_time(ts: float) -> str:
    d = _dt.datetime.fromtimestamp(ts)
    today = _dt.date.today()
    day = "" if d.date() == today else (" tomorrow" if d.date() == today + _dt.timedelta(days=1)
                                        else d.strftime(" %a %d %b"))
    return d.strftime("%H:%M") + day


def _fmt_span(secs: float) -> str:
    secs = max(0, int(secs))
    if secs < 90:
        return f"{secs} s"
    if secs < 5400:
        return f"{round(secs / 60)} min"
    h, m = divmod(round(secs / 60), 60)
    return f"{h} h {m} min" if m else f"{h} h"


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (text or "").lower()).split())


def _similar(a: str, b: str) -> bool:
    """Near-duplicate messages (the same blocker or result said again)."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return False
    if a == b or (len(a) > 40 and (a in b or b in a)):
        return True
    wa, wb = set(a.split()), set(b.split())
    return len(wa) > 6 and len(wa & wb) / max(1, len(wa | wb)) > 0.85


# ── one Persistent turn ──────────────────────────────────────────────────
class PersistentRun:
    def __init__(self, chat_id: str, budget: str = DEFAULT_BUDGET, cap: float | None = None,
                 started: float | None = None, deadline: float | None = None):
        self.chat_id = chat_id
        self.budget = budget if budget in BUDGETS else DEFAULT_BUDGET
        self.renews = self.budget == "until_stopped"
        self.started = started or time.time()
        self.deadline = deadline or (self.started + BUDGETS[self.budget])
        self.cap = cost_cap() if cap is None else max(0.0, float(cap))
        self.cost_before = 0.0               # spent before a restart (saved in the journal)
        self.run_ids: list[str] = []
        self.turn = None                     # activity.Turn of the chat (app chats)
        self.state = "working"               # working | sleeping | idle | ended
        self.sleep_until = 0.0
        self.stop_reason = ""                # "" or why the turn ends
        self.wakes = 0
        self.iter_at_wake = 0
        self.idle = False
        self.recheck_streak = 0              # wake-ups that only re-checked, nothing new to say
        self.last_wake = 0.0
        self.delivered: list[str] = []       # texts already shown to the user
        self.last_delivered = False          # the newest answer already went out as a bubble
        self.approved: list[tuple[dict, bool, bool]] = []   # parked cards answered while running
        self.wrap_rounds = -1                # tool rounds since the deadline note (-1 = not sent)
        self.last_wake_steer = False         # the latest wake-up carried a message from the user
        # hosts other than app chats (CantoCode) plug in their own inbox, status and storage
        self.input_fn = None                 # () -> True when a user message is waiting
        self.status_fn = None                # (info) -> None
        self.store_fn = None                 # (state dict) -> None
        self.event = asyncio.Event()

    # ── limits ──
    def remaining(self) -> float:
        return self.deadline - time.time()

    def renew(self):
        """'Until stopped' runs 24 h past the user's latest message."""
        if self.renews:
            self.deadline = max(self.deadline, time.time() + BUDGETS["until_stopped"])

    def spent(self) -> float:
        total = self.cost_before
        try:
            from core import usage
            for rid in set(self.run_ids):
                s = usage.run_summary(rid)
                if s:
                    total += float(s.get("cost") or 0)
        except Exception:
            pass
        return total

    def over_budget(self) -> bool:
        if self.cap <= 0:
            return False
        return self.spent() >= self.cap

    def limit_reason(self) -> str:
        if self.stop_reason:
            return self.stop_reason
        if self.remaining() <= 0:
            return "time"
        if self.over_budget():
            return "cost"
        return ""

    def note_run(self, turn):
        if turn is not None and getattr(turn, "id", "") and turn.id not in self.run_ids:
            self.run_ids.append(turn.id)

    # ── waking ──
    def poke(self):
        self.event.set()

    def request_stop(self, reason: str = "user"):
        self.stop_reason = self.stop_reason or reason
        self.poke()

    async def wait(self, seconds: float, *, idle: bool = False) -> str:
        """Sleep up to `seconds` (never past the deadline). Returns why it
        woke: 'time', 'message', 'approval', 'stop' or 'deadline'."""
        from core import sessions
        end = time.time() + max(0.0, seconds)
        self.state, self.sleep_until, self.idle = ("idle" if idle else "sleeping"), end, idle
        self.status()
        why = "time"
        try:
            while True:
                if self.stop_reason:
                    why = "stop"
                    break
                if self.approved:
                    why = "approval"
                    break
                if self.input_fn is not None:
                    if self.input_fn():
                        why = "message"
                        break
                else:
                    s = sessions.current()
                    if s is not None and any(not e["consumed"] for e in s.inbox):
                        why = "message"
                        break
                left = min(end, self.deadline) - time.time()
                if left <= 0:
                    why = "deadline" if self.deadline <= end else "time"
                    break
                self.event.clear()
                try:
                    await asyncio.wait_for(self.event.wait(), timeout=min(left, 1.0))
                except asyncio.TimeoutError:
                    pass
        finally:
            self.state, self.sleep_until = "working", 0.0
            if why != "deadline":
                self.status()
            self.save()
        return why

    # ── what the model sees ──
    def pinned(self) -> str:
        left = self.remaining()
        lines = [INSTRUCTIONS, "",
                 f"Time limit: until {_fmt_time(self.deadline)} ({_fmt_span(left)} left)"
                 + (", renewed whenever the user writes" if self.renews else "") + "."]
        if self.cap > 0:
            lines.append(f"Cost so far: ${self.spent():.2f} of the ${self.cap:.2f} cap for this task.")
        return "--- " + "\n".join(lines)

    def wake_note(self, steer: list[dict] | None = None) -> str:
        self.wakes += 1
        self.last_wake = time.time()
        now = _dt.datetime.now().strftime("%H:%M")
        head = (f"[CantoWork persistent mode, wake-up {self.wakes}. Time now {now}; time limit {_fmt_time(self.deadline)} "
                f"({_fmt_span(self.remaining())} left).")
        if steer:
            from core import sessions
            return (f"{head} The user sent a new message: this is a new request, so answer it.]\n\n"
                    + sessions.steering_note(steer))
        return (head + " No new message from the user. Your last answer has been delivered. Follow the persistent-"
                "mode rules: if an authorised follow-up of the finished work is useful (an open loop, a result to "
                "wait for, a change to verify), do it now with tools and use `sleep` to wait between checks. If "
                "nothing useful is left, reply with exactly [[idle]] and nothing else.]")

    def recheck_wait(self) -> float:
        return min(RECHECK_BASE * 2 ** max(0, self.recheck_streak - 1), RECHECK_MAX)

    def wrap_note(self, reason: str) -> str:
        why = {"time": "the time limit for this task has been reached",
               "cost": f"the ${self.cap:.2f} cost cap for this task has been reached",
               "user": "the user put you to sleep"}.get(reason, "Persistent mode is ending")
        return (f"[CantoWork persistent mode: {why}. Don't start anything new: finish the step in hand so nothing "
                "is left half-done, then give the user a short wrap-up (what's done, what's still open, what "
                "you'd check next). Plain text, no more tools after that.]")

    # ── the chat ──
    def status(self):
        if self.status_fn is not None:
            try:
                self.status_fn(self.info())
            except Exception:
                pass
        t = self.turn
        if t is None or not hasattr(t, "_send"):
            return
        info = self.info()
        try:
            t.persistent = info
            t._send({"type": "persistent", **info})
        except Exception:
            pass

    def info(self) -> dict:
        return {"state": self.state, "started": self.started, "deadline": self.deadline,
                "until": self.sleep_until or None, "budget": self.budget, "renews": self.renews,
                "cap": self.cap, "wakes": self.wakes}

    async def deliver(self, text: str, *, kind: str = "answer") -> bool:
        """Show `text` as its own message and keep the turn open. False when
        it was a repeat (not shown)."""
        text = (text or "").strip()
        if not text or IDLE_MARK.match(text):
            return False
        if any(_similar(text, d) for d in self.delivered[-12:]):
            log.info("Persistent: repeat message not shown (%s)", text[:80])
            return False
        self.delivered.append(text)
        t = self.turn
        if t is not None and hasattr(t, "checkpoint"):
            try:
                await t.checkpoint(text, meta={"persistent": kind})
                self.note_run(t)
            except Exception as e:
                log.warning("persistent checkpoint failed: %s", e)
        try:
            from core import desktop_notify
            from core.canto_ui import to_text
            where = desktop_notify._chat_title(self.chat_id)
            desktop_notify.show(f"CantoWork update: {where}" if where else "CantoWork update",
                                to_text(text)[:300], chat_id=self.chat_id, tag=self.chat_id)
        except Exception:
            pass
        try:
            from core import phone_relay
            from core.canto_ui import to_text
            phone_relay.turn_finished(self.chat_id, to_text(text), self.started)
        except Exception:
            pass
        return True

    def closing_line(self) -> str:
        reason = self.limit_reason() or "idle"
        dur = _fmt_span(time.time() - self.started)
        why = {"time": f"the time limit ({_fmt_time(self.deadline)}) was reached",
               "cost": f"the ${self.cap:.2f} cost cap was reached (${self.spent():.2f} spent)",
               "user": "you put it to sleep",
               "error": "the AI models stopped answering"}.get(reason, "it finished")
        return (f"∞ Persistent mode has ended for this task: {why}, after {dur}. Send a message to carry on, "
                "or switch Persistent on again for another long run.")

    # ── restarts ──
    def save(self, status: str = "active"):
        data = {"status": status, "budget": self.budget, "started": self.started, "deadline": self.deadline,
                "cap": self.cap, "spent": round(self.spent(), 4), "wakes": self.wakes, "state": self.state,
                "sleep_until": self.sleep_until or None}
        try:
            if self.store_fn is not None:
                self.store_fn(data)
                return
            from core import task_journal
            task_journal.set_persistent(self.chat_id, data)
        except Exception as e:
            log.debug("persistent state not saved: %s", e)


# ── registry ─────────────────────────────────────────────────────────────
def start(chat_id: str, turn=None, budget: str = "", cap: float | None = None, resume: dict | None = None,
          *, input_fn=None, status_fn=None, store_fn=None) -> PersistentRun:
    if resume:
        run = PersistentRun(chat_id, resume.get("budget") or DEFAULT_BUDGET, resume.get("cap"),
                            resume.get("started"), resume.get("deadline"))
        run.cost_before = float(resume.get("spent") or 0)
        run.wakes = int(resume.get("wakes") or 0)
    else:
        run = PersistentRun(chat_id, budget or DEFAULT_BUDGET, cap)
    run.turn = turn
    run.input_fn, run.status_fn, run.store_fn = input_fn, status_fn, store_fn
    run.note_run(turn)
    _runs[chat_id] = run
    _current.set(run)
    run.save()
    run.status()
    log.info("Persistent mode on in chat %s until %s (cap $%.2f)", chat_id, _fmt_time(run.deadline), run.cap)
    return run


def end(run: PersistentRun, reason: str = ""):
    run.state = "ended"
    if reason and not run.stop_reason:
        run.stop_reason = reason
    if _runs.get(run.chat_id) is run:
        _runs.pop(run.chat_id, None)
    run.save("ended")
    try:
        _current.set(None)
    except Exception:
        pass


def current() -> PersistentRun | None:
    return _current.get()


def for_chat(chat_id: str) -> PersistentRun | None:
    return _runs.get(chat_id or "")


def active(chat_id: str) -> bool:
    r = _runs.get(chat_id or "")
    return bool(r and r.state != "ended")


def poke(chat_id: str):
    r = _runs.get(chat_id or "")
    if r is not None:
        if r.renews:
            r.renew()
        r.poke()


def request_stop(chat_id: str) -> bool:
    """'Put to sleep' in the app: the turn wraps up gracefully."""
    r = _runs.get(chat_id or "")
    if r is None or r.state == "ended":
        return False
    r.request_stop("user")
    return True


def take_approval(chat_id: str, rec: dict, ok: bool, allow_all: bool) -> bool:
    """A parked card was answered while this chat's Persistent turn runs: the
    running turn runs it (the chat's session is busy, so a separate resume
    would wait for hours)."""
    r = _runs.get(chat_id or "")
    if r is None or r.state == "ended":
        return False
    r.approved.append((rec, ok, allow_all))
    r.poke()
    return True


def state_for(chat_id: str) -> dict | None:
    r = _runs.get(chat_id or "")
    return r.info() if r is not None and r.state != "ended" else None


def is_idle_reply(text: str) -> bool:
    return bool(IDLE_MARK.match(text or ""))


def strip_idle(text: str) -> str:
    return _IDLE_ANY.sub("", text or "").strip()


# ── after a restart ───────────────────────────────────────────────────────
RESUME_DELAY = 12.0          # seconds after start-up (the app window and models come up first)


def resume_after_restart(chat_id: str, journal: dict) -> bool:
    """A Persistent task was running when CantoWork closed. With time left on
    its limit it carries on by itself; returns False to fall back to the
    usual Resume button."""
    p = (journal or {}).get("persistent") or {}
    if not enabled() or p.get("status") != "active":
        return False
    if float(p.get("deadline") or 0) - time.time() < 120:
        return False
    try:
        asyncio.get_running_loop().create_task(_resume(chat_id, dict(p)))
    except RuntimeError:
        return False
    log.info("Persistent task in chat %s will carry on after the restart", chat_id)
    return True


async def _resume(chat_id: str, state: dict):
    await asyncio.sleep(RESUME_DELAY)
    from core import activity, chat_store, sessions, web_server
    from core.connector_chat import _ConnectorUI
    sess = sessions.for_chat(chat_id)
    if sess is None:
        return
    note = ("CantoWork restarted while I was working on this in Persistent mode. Picking it up from the saved "
            f"progress (time limit {_fmt_time(float(state.get('deadline') or time.time()))}).")
    chat_store.append(chat_id, "assistant", note, meta={"persistent": "resumed"})
    await web_server.broadcast_app({"type": "reply", "content": note, "chat_id": chat_id})
    try:          # Stop in the app reaches this task like any chat turn
        web_server.track_turn(chat_id, asyncio.current_task())
    except Exception:
        pass
    async with sess.lock:
        turn = activity.Turn(chat_id, web_server.broadcast_app)
        turn.__enter__()
        try:
            sess.ensure_loaded()
            sess.brain.effort = EFFORT
            sess.brain.persistent_opts = {"resume": state}
            response = await sess.process("Continue the interrupted task", ui=_ConnectorUI(turn))
            response = str(response or "").strip()
            if response:
                record = turn.record()
                meta = {"activity": record} if record["steps"] else {}
                chat_store.append(chat_id, "assistant", response, meta=meta or None)
                await web_server.broadcast_app({"type": "reply", "content": response, "chat_id": chat_id,
                                                "turn_id": turn.id, **({"activity": record} if record["steps"] else {})})
        except asyncio.CancelledError:
            chat_store.append(chat_id, "assistant", "Stopped.", meta={"stopped": True})
            await web_server.broadcast_app({"type": "reply", "content": "Stopped.", "chat_id": chat_id,
                                            "turn_id": turn.id})
            raise
        except Exception as e:
            log.error("persistent resume failed in chat %s: %s", chat_id, e, exc_info=True)
        finally:
            turn.__exit__(None, None, None)
            await web_server.broadcast_app({"type": "turn", "op": "end", "chat_id": chat_id, "id": turn.id})
