"""
CantoWork — approve and follow from your phone (WhatsApp)

When a card in a chat waits for you (an approval, a question, a Connect
card), it can also go to your own WhatsApp "Message yourself" chat, and you
answer there:

    🔐 CantoWork needs your OK
    Send an email to Kamal
    Reply YES 482 to allow or NO 482 to deny.

  approvals   need the card's code: "yes 482" / "no 482". A plain "yes" never
              approves anything, so a late reply can't hit the wrong card.
              Turning on Full access is never offered from the phone.
  questions   "1", "2,3", or typed text answer the open question (with the
              code when several are open). "skip 482" skips it.
  connect     needs a browser sign-in on the computer: "skip 482" carries on
              without that app.
  status      what CantoWork is working on and what's waiting for you.
  stop        stops the running task ("stop 2" when several are running).
  help        the commands.

When it goes to the phone (Settings › General › Phone):
  "away"    (default) only when nobody has touched the keyboard or mouse for
            AWAY_SECONDS; a card that waits while you're at the computer is
            sent once you walk away
  "always"  every card, straight away
  "off"     never
Tasks you started from WhatsApp always get their cards there. With "done
updates" on, a task that ran AWAY_DONE_SECONDS+ and finished while you were
away is reported there too.

Only the owner's self-chat can reach this (integrations/whatsapp.py), and the
only way out is send_to_self(), so nothing here can message anyone else.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import re
import sys
import time

from utils.logger import get_logger

log = get_logger(__name__)

AWAY_SECONDS = 5 * 60
AWAY_DONE_SECONDS = 2 * 60
CHECK_EVERY = 45
DEFAULTS = {"mode": "away", "done_updates": True}
MODES = ("away", "always", "off")

# code → {chat_id, step_id, kind, step, sent, by_phone, qi, answers, loop, ts}
_pending: dict[str, dict] = {}
_watchers: dict[str, asyncio.Task] = {}


# ── settings ─────────────────────────────────────────────────────────────
def _settings_path() -> str:
    from utils.paths import get_data_dir
    return os.path.join(get_data_dir(), "phone_relay.json")


def get_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            saved = json.load(f)
        if saved.get("mode") in MODES:
            s["mode"] = saved["mode"]
        if "done_updates" in saved:
            s["done_updates"] = bool(saved["done_updates"])
    except Exception:
        pass
    return s


def set_settings(mode: str | None = None, done_updates: bool | None = None) -> dict:
    s = get_settings()
    if mode in MODES:
        s["mode"] = mode
    if done_updates is not None:
        s["done_updates"] = bool(done_updates)
    os.makedirs(os.path.dirname(_settings_path()), exist_ok=True)
    with open(_settings_path(), "w", encoding="utf-8") as f:
        json.dump(s, f)
    return s


# ── where am I? ──────────────────────────────────────────────────────────
def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input on this computer (0 if unknown)."""
    if sys.platform == "win32":
        try:
            import ctypes

            class LASTINPUTINFO(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
            li = LASTINPUTINFO()
            li.cbSize = ctypes.sizeof(LASTINPUTINFO)
            if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
                return max(0.0, (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0)
        except Exception:
            return 0.0
    if sys.platform == "darwin":
        try:
            import subprocess
            out = subprocess.run(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True, timeout=3).stdout
            m = re.search(r'"HIDIdleTime" = (\d+)', out)
            return int(m.group(1)) / 1e9 if m else 0.0
        except Exception:
            return 0.0
    return 0.0


def is_away() -> bool:
    return idle_seconds() >= AWAY_SECONDS


# ── WhatsApp ─────────────────────────────────────────────────────────────
def _whatsapp():
    try:
        from core import web_server
        orch = getattr(web_server, "_orchestrator", None)
        return getattr(orch, "whatsapp", None)
    except Exception:
        return None


def available() -> bool:
    wa = _whatsapp()
    return bool(wa and getattr(wa, "client", None))


async def send(text: str) -> bool:
    """To the owner's own chat only (send_to_self is the one way out)."""
    wa = _whatsapp()
    if not wa:
        return False
    try:
        return bool(await wa.send_to_self(text))
    except Exception as e:
        log.info("phone relay: WhatsApp send failed: %s", e)
        return False


# ── formatting ───────────────────────────────────────────────────────────
def _clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _chat_title(chat_id: str) -> str:
    try:
        from core import chat_store
        return (chat_store.get_chat(chat_id) or {}).get("title", "") if chat_id else ""
    except Exception:
        return ""


def _question_text(p: dict) -> str:
    qs = p["step"].get("questions") or []
    q = qs[p["qi"]] if p["qi"] < len(qs) else {}
    n = f" ({p['qi'] + 1} of {len(qs)})" if len(qs) > 1 else ""
    lines = [f"❓ *CantoWork has a question*{n}", _clip(q.get("question") or p["step"].get("label"), 500)]
    for i, o in enumerate(q.get("options") or [], 1):
        desc = f" — {_clip(o.get('description'), 90)}" if o.get("description") else ""
        lines.append(f"{i}. {_clip(o.get('label'), 80)}{desc}")
    code = p["code"]
    how = []
    if q.get("options"):
        how.append(f"*{code} 1*" + (" (or a few, like *" + code + " 1,3*)" if q.get("multi_select") else ""))
    if q.get("allow_other", True) or not q.get("options"):
        how.append(f"*{code} your answer*")
    lines += ["", "Reply " + " or ".join(how) + f", or *SKIP {code}*."]
    return "\n".join(lines)


def _card_text(p: dict) -> str:
    step, code = p["step"], p["code"]
    where = _chat_title(p["chat_id"])
    foot = f"\n_From: {_clip(where, 60)}_" if where else ""
    if p["kind"] == "approval":
        lines = ["🔐 *CantoWork needs your OK*", _clip(step.get("label"), 200)]
        if step.get("detail"):
            lines.append(_clip(step["detail"], 400))
        if step.get("reason") and step.get("reason") != step.get("detail"):
            lines.append(f"_{_clip(step['reason'], 200)}_")
        return "\n".join(lines) + foot + f"\n\nReply *YES {code}* to allow or *NO {code}* to deny."
    if p["kind"] == "connect":
        app = (step.get("app") or {}).get("name") or "an app"
        return (f"🔌 *CantoWork needs {app} connected*\n{_clip(step.get('reason'), 300)}{foot}\n\n"
                f"Connecting needs a sign-in on the computer. Reply *SKIP {code}* to carry on without it.")
    return _question_text(p) + foot


# ── cards ────────────────────────────────────────────────────────────────
def _new_code() -> str:
    for _ in range(200):
        c = str(random.randint(100, 999))
        if c not in _pending:
            return c
    return str(random.randint(1000, 9999))


def on_ask(turn, step: dict):
    """activity.Turn.ask: a card is waiting. Decide whether (and when) it goes to the phone."""
    kind = step.get("kind")
    if kind not in ("approval", "question", "connect") or not getattr(turn, "chat_id", ""):
        return
    from_whatsapp = getattr(turn, "remote", "") == "WhatsApp"
    mode = get_settings()["mode"]
    if mode == "off" and not from_whatsapp:
        return
    if not available():
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    code = _new_code()
    p = {"code": code, "chat_id": turn.chat_id, "step_id": step["id"], "kind": kind, "step": step, "sent": False,
         "by_phone": False, "qi": 0, "answers": {}, "loop": loop, "ts": time.time()}
    _pending[code] = p
    _watchers[code] = loop.create_task(_deliver(p, immediate=from_whatsapp or mode == "always"))


async def _deliver(p: dict, immediate: bool):
    """Send now, or once the user has been away AWAY_SECONDS while the card still waits."""
    try:
        while not immediate:
            if p["code"] not in _pending:
                return
            if is_away():
                break
            await asyncio.sleep(CHECK_EVERY)
        if p["code"] not in _pending:
            return
        if await send(_card_text(p)):
            p["sent"] = True
            log.info("phone relay: sent %s card %s", p["kind"], p["code"])
    except asyncio.CancelledError:
        pass
    except Exception as e:
        log.info("phone relay delivery failed: %s", e)
    finally:
        _watchers.pop(p["code"], None)


def _find(chat_id: str, step_id: str) -> dict | None:
    return next((p for p in _pending.values() if p["chat_id"] == chat_id and p["step_id"] == step_id), None)


def on_resolved(chat_id: str, step_id: str, value=None):
    """activity.Turn.resolve: answered (here or in the app). Tell the phone if it was asked there."""
    p = _find(chat_id, step_id)
    if not p:
        return
    _drop(p["code"])
    if p["sent"] and not p["by_phone"]:
        msg = f"✓ {p['code']} was answered on the computer."
        try:
            p["loop"].create_task(send(msg))
        except Exception:
            pass


def on_turn_closed(chat_id: str):
    """The turn ended (finished or stopped): its cards can't be answered any more."""
    from core import approvals
    for code in [c for c, p in _pending.items() if p["chat_id"] == chat_id]:
        if approvals.is_parked(chat_id, _pending[code]["step_id"]):
            continue          # parked for later (core/approvals.py): the code still works
        _drop(code)


def _drop(code: str):
    _pending.pop(code, None)
    w = _watchers.pop(code, None)
    if w and not w.done():
        w.cancel()


def _resolve(p: dict, value) -> bool:
    from core import activity
    p["by_phone"] = True
    loop = p["loop"]
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    def go(cid=p["chat_id"], sid=p["step_id"]):
        if activity.resolve(cid, sid, value):
            return True
        from core import approvals          # parked card: its turn already ended
        return approvals.answer(cid, sid, value)
    if running is loop:
        return go()
    loop.call_soon_threadsafe(go)
    return True


# ── replies from the phone ───────────────────────────────────────────────
_YES = {"yes", "y", "ok", "okay", "allow", "approve", "approved", "go", "sure", "👍", "✅"}
_NO = {"no", "n", "deny", "decline", "reject", "stop it", "nope", "👎", "❌"}
_RE_CODED = re.compile(r"^\s*(?:(\S+?)\s+)?(\d{3,4})(?:\s+(.*))?\s*$", re.S)


def _open_cards() -> list[dict]:
    return sorted(_pending.values(), key=lambda p: p["ts"])


async def handle(text: str) -> str | None:
    """A message from the owner's self-chat. Returns the reply if it was a phone
    command or an answer to a card; None = an ordinary message for the agent."""
    raw = (text or "").strip()
    if not raw or len(raw) > 2000:
        return None
    low = raw.lower().strip(" .!")

    if low in ("status", "whats happening", "what's happening", "progress"):
        return status_text()
    if low in ("help", "commands", "?") and (_pending or get_settings()["mode"] != "off"):
        return HELP
    m_stop = re.fullmatch(r"stop(?:\s+(\d))?", low)
    if m_stop:
        return _stop(m_stop.group(1))

    # "yes 482" · "no 482" · "skip 482" · "482 2" · "482 my answer" · "482 yes"
    m = _RE_CODED.match(raw)
    if m and m.group(2) in _pending:
        word, code, rest = (m.group(1) or "").lower().strip(" .!"), m.group(2), (m.group(3) or "").strip()
        p = _pending[code]
        if not word and rest.lower().strip(" .!") in _YES | _NO | {"skip"}:
            word, rest = rest.lower().strip(" .!"), ""
        if word and word not in _YES | _NO | {"skip"}:
            return None              # "meet 300 people" is a message, not an answer to card 300
        return _answer(p, word, rest)

    # no code: only a question can be answered without one, and only when it's the only open card
    open_cards = _open_cards()
    sent = [p for p in open_cards if p["sent"]]
    if low in _YES | _NO:
        approvals = [p for p in sent if p["kind"] == "approval"]
        if approvals:
            codes = ", ".join(p["code"] for p in approvals[:4])
            return (f"Which one? Approvals need their code so a reply can't hit the wrong request: "
                    f"reply *YES {approvals[0]['code']}* or *NO {approvals[0]['code']}*"
                    + (f" (open: {codes})." if len(approvals) > 1 else "."))
        return None
    questions = [p for p in sent if p["kind"] == "question"]
    if len(sent) == 1 and len(questions) == 1 and low not in ("skip",):
        return _answer(questions[0], "", raw)
    if len(sent) == 1 and len(questions) == 1 and low == "skip":
        return _answer(questions[0], "skip", "")
    return None


def _answer(p: dict, word: str, rest: str) -> str:
    code, kind = p["code"], p["kind"]
    if kind == "approval":
        if word in _YES or (not word and rest.lower() in _YES):
            if _resolve(p, "allow"):
                _drop(code)
                return f"✅ Allowed ({code}). CantoWork is carrying on."
            _drop(code)
            return f"That request ({code}) has already closed."
        if word in _NO or (not word and rest.lower() in _NO):
            _resolve(p, "deny")
            _drop(code)
            return f"🚫 Denied ({code}). CantoWork won't do it."
        return f"Reply *YES {code}* to allow or *NO {code}* to deny."
    if kind == "connect":
        if word == "skip" or rest.lower() == "skip":
            _resolve(p, "dismiss")
            _drop(code)
            return f"OK, carrying on without it ({code})."
        return f"Connecting needs the computer. Reply *SKIP {code}* to carry on without it."
    # question
    qs = p["step"].get("questions") or []
    if word == "skip" or rest.lower() == "skip":
        _resolve(p, {"skipped": True})
        _drop(code)
        return f"Skipped ({code})."
    q = qs[p["qi"]] if p["qi"] < len(qs) else None
    if q is None:
        return f"That question ({code}) has already closed."
    answer = f"{word} {rest}".strip()
    opts = q.get("options") or []
    picked, text = [], ""
    nums = re.fullmatch(r"\s*\d+(\s*[,&]\s*\d+|\s+and\s+\d+)*\s*", answer)
    if opts and nums:
        idx = [int(x) for x in re.findall(r"\d+", answer)]
        if any(i < 1 or i > len(opts) for i in idx):
            return f"Pick a number from 1 to {len(opts)} (for {code})."
        if len(idx) > 1 and not q.get("multi_select"):
            idx = idx[:1]
        picked = [opts[i - 1]["label"] for i in idx]
    else:
        match = next((o["label"] for o in opts if o["label"].lower() == answer.lower()), None)
        if match:
            picked = [match]
        elif not opts or q.get("allow_other", True):
            text = answer
        else:
            return f"Reply with a number from 1 to {len(opts)} (for {code})."
    if not picked and not text:
        return _question_text(p)
    p["answers"][q["id"]] = {"selected": picked, "text": text}
    p["qi"] += 1
    if p["qi"] < len(qs):
        try:
            p["loop"].create_task(send(_question_text(p)))
        except Exception:
            pass
        return f"Got it ({code}). Next question coming up."
    _resolve(p, {"answers": p["answers"]})
    _drop(code)
    shown = ", ".join(picked) if picked else _clip(text, 80)
    return f"Got it: {shown} ({code}). CantoWork is carrying on."


def _running() -> list[dict]:
    from core import activity
    out = []
    for snap in activity.live_turns():
        steps = snap.get("steps") or []
        # what it's doing: the latest working step (cards waiting for you are listed separately)
        work = [s for s in steps if s.get("kind") == "tool"]
        cur = next((s for s in reversed(work) if s.get("status") == "running"), None)
        last = cur or (work[-1] if work else None)
        out.append({"chat_id": snap.get("chat_id", ""), "title": _chat_title(snap.get("chat_id", "")) or "A task",
                    "mins": max(0, int((time.time() - (snap.get("started") or time.time())) / 60)),
                    "now": (last or {}).get("label", "") if last else "", "steps": len([s for s in steps if s.get("kind") == "tool"])})
    return out


def status_text() -> str:
    run = _running()
    cards = [p for p in _open_cards() if p["sent"]]
    if not run and not cards:
        return "📋 Nothing running right now. Send a message here to give CantoWork a task."
    lines = ["📋 *CantoWork right now*"]
    for i, r in enumerate(run, 1):
        took = f"{r['mins']} min" if r["mins"] else "just started"
        lines.append(f"{i}. {_clip(r['title'], 50)} · {took}" + (f"\n   {_clip(r['now'], 80)}" if r["now"] else ""))
    if cards:
        lines.append("")
        lines.append("Waiting for you:")
        for p in cards:
            lines.append(f"• {p['code']}: {_clip(p['step'].get('label'), 70)}")
    if run:
        lines.append("")
        lines.append("Reply *STOP*" + (" with a number, like *STOP 1*," if len(run) > 1 else "") + " to stop a task.")
    return "\n".join(lines)


def _stop(n: str | None) -> str:
    run = _running()
    if not run:
        return "Nothing is running."
    if len(run) > 1 and not n:
        return status_text()
    i = int(n or 1)
    if i < 1 or i > len(run):
        return f"Pick a task from 1 to {len(run)}."
    target = run[i - 1]
    try:
        from core import web_server
        stopped = web_server.stop_chat(target["chat_id"])
    except Exception:
        stopped = 0
    return f"⏹ Stopped: {_clip(target['title'], 60)}." if stopped else "It had already finished."


HELP = ("*CantoWork on your phone*\n"
        "• *YES 482* / *NO 482*: answer an approval (use the code from the message)\n"
        "• *482 2* or *482 your answer*: answer a question · *SKIP 482* to skip\n"
        "• *STATUS*: what CantoWork is doing and what's waiting for you\n"
        "• *STOP*: stop the running task\n"
        "Anything else is a new task for CantoWork.")


# ── done updates ─────────────────────────────────────────────────────────
def turn_finished(chat_id: str, reply: str, started: float | None, *, error: str = "", remote: str = ""):
    """web_server after an app turn: tell the phone if a long task finished while the user was away."""
    if remote:                                   # it came from the phone: the reply already went there
        return
    s = get_settings()
    if s["mode"] == "off" or not s["done_updates"] or not available():
        return
    if not started or time.time() - started < AWAY_DONE_SECONDS:
        return
    if s["mode"] == "away" and not is_away():
        return
    title = _chat_title(chat_id) or "your task"
    text = (f"⚠️ *CantoWork stopped:* {_clip(title, 60)}\n{_clip(error, 300)}" if error else
            f"✅ *Done:* {_clip(title, 60)}\n\n{_clip(reply, 700)}\n\n_Open CantoWork to see the details._")
    try:
        asyncio.get_running_loop().create_task(send(text))
    except RuntimeError:
        pass
