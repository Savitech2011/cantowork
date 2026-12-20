"""
CantoWork — durable approvals

An Approve card used to hold the whole turn: the agent waited up to 15
minutes, then took silence as "no", and the task was lost. Now:

  1. The card waits PARK_AFTER seconds as before (the user is often right
     there).
  2. Still no answer: the exact call (tool + arguments, hashed) is saved
     here, the turn ends with "waiting for your OK", and the chat's session
     is free for other work. The card stays open, in the app, on WhatsApp
     (phone relay code) and on Slack.
  3. Allow, hours later, from any of them: the saved call runs exactly as
     it was asked (the hash is checked again first), and the task carries on
     in that chat with the result. Deny: the agent is told and wraps up.
  4. After EXPIRE_DAYS a parked card can't be answered any more.

Only chat turns park (an app chat or a connector chat). Automations still
refuse to send at once, and chat-less turns keep the pop-up confirm.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

PARK_AFTER = 90.0
EXPIRE_DAYS = 7
_lock = threading.Lock()


def enabled() -> bool:
    """Parking needs per-chat sessions: the resume runs in the chat's own session."""
    import config
    from core import sessions
    return bool(getattr(config, "DURABLE_APPROVALS", True)) and sessions.enabled()


def _path() -> str:
    return os.path.join(get_data_dir(), "pending_approvals.json")


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data: dict):
    os.makedirs(os.path.dirname(_path()), exist_ok=True)
    cutoff = time.time() - EXPIRE_DAYS * 86400 * 2           # keep answered/expired ones a while for the log
    data = {k: v for k, v in data.items() if v.get("created", 0) > cutoff}
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path())


def call_hash(name: str, args: dict) -> str:
    clean = {k: v for k, v in (args or {}).items() if k != "user_confirmed"}
    raw = name + json.dumps(clean, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()


def park(chat_id: str, step: dict, name: str, args: dict, hit: dict, source: str = "") -> dict:
    """Save a call that waits for the user's OK. Returns the record."""
    rec = {"id": step["id"], "chat_id": chat_id, "step_id": step["id"], "tool": name,
           "args": {k: v for k, v in (args or {}).items() if k != "user_confirmed"},
           "hash": call_hash(name, args), "label": hit.get("label", ""), "detail": hit.get("detail", ""),
           "confirms": bool(hit.get("confirms")), "messaging": bool(hit.get("messaging")),
           "source": source, "created": time.time(), "status": "waiting"}
    with _lock:
        data = _load()
        data[rec["id"]] = rec
        _save(data)
    log.info("Approval parked in chat %s: %s", chat_id, rec["label"])
    return rec


def get(chat_id: str, step_id: str) -> dict | None:
    with _lock:
        rec = _load().get(step_id)
    return rec if rec and rec.get("chat_id") == chat_id else None


def is_parked(chat_id: str, step_id: str) -> bool:
    rec = get(chat_id, step_id)
    return bool(rec and rec.get("status") == "waiting")


def waiting(chat_id: str = "") -> list[dict]:
    with _lock:
        data = _load()
    now = time.time()
    return [r for r in data.values() if r.get("status") == "waiting" and (not chat_id or r["chat_id"] == chat_id)
            and now - r.get("created", 0) < EXPIRE_DAYS * 86400]


def _mark(rec_id: str, **fields):
    with _lock:
        data = _load()
        if rec_id in data:
            data[rec_id].update(fields)
            _save(data)


def parked_reply(rec: dict) -> str:
    return (f"I need your OK before I go on: **{rec['label']}**. I've paused the task here. Approve or decline "
            "the card above whenever suits you (in the app, or from your phone if you get the card there), "
            "and I'll pick up from exactly this point. Nothing else waits on it in the meantime.")


def answer(chat_id: str, step_id: str, value) -> bool:
    """A parked card was answered (app, phone code or Slack button). Starts the
    resume in the background; False when there's no such parked card."""
    rec = get(chat_id, step_id)
    if not rec or rec.get("status") != "waiting":
        return False
    if value is None:
        return False
    if time.time() - rec.get("created", 0) > EXPIRE_DAYS * 86400:
        _mark(rec["id"], status="expired")
        _update_card(rec, "expired")
        return True
    ok = value in ("allow", "allow_all")
    _mark(rec["id"], status="allowed" if ok else "denied", answered=time.time())
    _update_card(rec, "allowed" if ok else "denied")
    try:      # a Persistent turn running in that chat takes the answer itself
        from core import persistent
        if persistent.take_approval(rec["chat_id"], rec, ok, value == "allow_all"):
            return True
    except Exception as e:
        log.debug("persistent hand-off skipped: %s", e)
    try:
        asyncio.get_running_loop().create_task(resume(rec, ok, allow_all=value == "allow_all"))
    except RuntimeError:
        log.warning("approval answered with no event loop running: %s", rec["id"])
        return False
    return True


def _update_card(rec: dict, outcome: str):
    """The saved card in the chat stops showing buttons."""
    try:
        from core import chat_store
        chat_store.update_step(rec["chat_id"], rec["step_id"], status="done" if outcome == "allowed" else "error",
                               outcome=outcome, parked=False)
    except Exception as e:
        log.debug("card update failed: %s", e)
    try:
        from core import web_server
        asyncio.get_running_loop().create_task(web_server.broadcast_app(
            {"type": "approval_resolved", "chat_id": rec["chat_id"], "step_id": rec["step_id"], "outcome": outcome}))
    except Exception:
        pass
    try:
        from core import phone_relay
        phone_relay.on_resolved(rec["chat_id"], rec["step_id"], "allow" if outcome == "allowed" else "deny")
    except Exception:
        pass


async def resume(rec: dict, ok: bool, allow_all: bool = False):
    """Run the approved call (or note the refusal) and continue the task in its chat."""
    from core import chat_store, permissions, sessions, web_server
    from core.connector_chat import _ConnectorUI
    from core import activity
    chat_id = rec["chat_id"]
    sess = sessions.for_chat(chat_id)
    if sess is None:
        log.warning("approval resume: no session for chat %s", chat_id)
        return
    if allow_all and not rec.get("messaging"):
        permissions.set_full_access(True)
    async with sess.lock:
        turn = activity.Turn(chat_id, web_server.broadcast_app)
        turn.__enter__()
        try:
            sess.ensure_loaded()
            sess.sync()
            note = await run_answered(rec, ok, allow_all=False, runner=sess.runner, ui=_ConnectorUI(turn))
            response = await sess.process(note, ui=_ConnectorUI(turn))
            response = str(response or "").strip()
            if response:
                record = turn.record()
                meta = {"resumed_approval": rec["id"], **({"activity": record} if record["steps"] else {})}
                files = turn.deliverables(response)
                if files:
                    meta["files"] = files
                chat_store.append(chat_id, "assistant", response, meta=meta)
                await web_server.broadcast_app({"type": "reply", "content": response, "chat_id": chat_id,
                                                **({"activity": record} if record["steps"] else {}),
                                                **({"files": files} if files else {})})
                await web_server.broadcast_chat({"type": "chats_changed", "chat_id": chat_id})
                try:
                    from core import desktop_notify
                    from core.canto_ui import to_text
                    desktop_notify.turn_finished(chat_id, to_text(response))
                except Exception:
                    pass
        except Exception as e:
            log.error("approval resume failed: %s", e, exc_info=True)
        finally:
            turn.__exit__(None, None, None)
            await web_server.broadcast_app({"type": "turn", "op": "end", "chat_id": chat_id, "id": turn.id})


async def run_answered(rec: dict, ok: bool, allow_all: bool, runner, ui) -> str:
    """Run an answered card's saved call (approved) and return the note for the
    model. Used by resume() and by a running Persistent turn (core/persistent.py)."""
    from core import permissions
    if ok and allow_all and not rec.get("messaging") and not permissions.full_access():
        permissions.set_full_access(True)
    if not ok:
        return (f"[CantoWork: the user declined '{rec['label']}'. Don't do it, and don't do the same thing "
                "another way. Finish what you can without it and tell the user what was left undone.]")
    args = dict(rec["args"])
    if call_hash(rec["tool"], args) != rec["hash"]:
        return (f"[CantoWork: the approval for '{rec['label']}' didn't match the saved action, so it "
                "was NOT run. Tell the user and ask them to repeat the request.]")
    if rec.get("confirms"):
        args["user_confirmed"] = True
    if ui is not None and hasattr(ui, "tool_start"):
        ui.tool_start(rec["tool"], args)
    with permissions.preapproved(f"approved card {rec['id']}"):
        result = await runner._execute_skill(rec["tool"], args)
    if ui is not None and hasattr(ui, "tool_end"):
        ui.tool_end(rec["tool"], args, result)
    out = result.to_string() if hasattr(result, "to_string") else str(result)
    return (f"[CantoWork: the user approved '{rec['label']}' (it was waiting since "
            f"{time.strftime('%d %b %H:%M', time.localtime(rec['created']))}). It has now run "
            f"exactly as you asked. Result:\n{out[:6000]}\n\nCarry on with the task from where you "
            "stopped. Don't repeat that action.]")
