"""
CantoWork — chats that arrive through a connector (WhatsApp, Slack, Discord, Telegram)

A message from a connector runs exactly like a message typed in the app:
same turn lock, same saved-chat context, same activity trail (so plugin
connect / approval cards work), same effort level and long-run behaviour.
Each conversation is saved as a normal app chat tagged with its source, so
the sidebar files it under "Connectors › WhatsApp".

What goes back to the connector is only the result: the reply text plus any
files the agent produced this turn (documents, images, video, audio).
"""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from core import activity
from utils.logger import get_logger

log = get_logger(__name__)

LABELS = {"whatsapp": "WhatsApp", "discord": "Discord", "telegram": "Telegram", "slack": "Slack"}

MEDIA_EXTS = {
    "png": "image", "jpg": "image", "jpeg": "image", "webp": "image", "gif": "image", "bmp": "image",
    "mp4": "video", "mov": "video", "webm": "video", "mkv": "video", "avi": "video",
    "mp3": "audio", "wav": "audio", "m4a": "audio", "ogg": "audio", "flac": "audio", "aac": "audio",
    "glb": "file", "obj": "file", "stl": "file",
}
_MEDIA_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|\\\\|~[\\/]|(?<![\w.])/)[^\n<>\"|?*`]*?\.(?:"
    + "|".join(sorted(MEDIA_EXTS, key=len, reverse=True)) + r")\b", re.I)
MAX_FILES = 10

# Progress draft: one status message on the connector, edited as steps
# finish (OpenClaw's progress drafts). Only for turns that take a while.
PROGRESS_AFTER = 6.0      # seconds before the first status message
PROGRESS_EVERY = 3.0      # at most one edit this often
PROGRESS_LINES = 8

# Tells the agent where its answer is going.
_CHANNEL_NOTE = (
    "[This message came from the user's {name} chat (a CantoWork connector). You have the same tools and "
    "power as in the app: do the whole task, however many steps it takes. Only your final reply goes back "
    "to {name}, and any files you create this turn (documents, images, videos, audio) are attached to it "
    "automatically, so mention their full paths in your answer. Keep the reply chat-friendly: short "
    "paragraphs or simple lists, no tables or headings. Approval and connect cards appear in the CantoWork "
    "app; if you need the user to choose something, ask in your reply instead of using ask_user.]"
)


@dataclass
class ConnectorReply:
    text: str
    files: list[dict] = field(default_factory=list)    # {path, name, kind}
    chat_id: str = ""


class ConnectorTurn(activity.Turn):
    """An activity turn whose user is on another app: cards that wait for
    the user also send a heads-up there, and media files are tracked."""

    def __init__(self, chat_id: str, emit, source: str, notify: Callable[[str], Awaitable[None]] | None,
                 on_card: Callable | None = None, on_card_done: Callable | None = None):
        super().__init__(chat_id, emit)
        self.remote = LABELS.get(source, source.title())
        self._notify = notify
        # A connector that can show the card itself (Slack buttons): on_card(turn, step) -> True
        # when it took the card, on_card_done(chat_id, step_id, value) once it is answered anywhere.
        self._on_card = on_card
        self._on_card_done = on_card_done
        self.media: list[str] = []
        self._media_keys: set = set()
        # progress(text, final) -> awaitable; the bot sends the first one and edits it after
        self._progress = None
        self._progress_task = None
        self._progress_last = 0.0
        self._progress_text = ""

    # ── progress draft ──────────────────────────────────────────────────
    def add(self, step: dict) -> dict:
        out = super().add(step)
        self._progress_changed()
        return out

    def update(self, step_id: str, **fields):
        out = super().update(step_id, **fields)
        if "status" in fields:
            self._progress_changed()
        return out

    def progress_text(self, final: bool = False) -> str:
        tools = [st for st in self.steps if st.get("kind") == "tool"]
        if not tools:
            return ""
        lines = []
        for st in tools[-PROGRESS_LINES:]:
            done = st.get("status") == "done"
            label = str((done and st.get("done_label")) or st.get("label") or st.get("tool") or "Working")[:80]
            mark = {"done": "✅", "error": "⚠️"}.get(st.get("status"), "▢" if final else "▸")
            lines.append(f"{mark} {label}")
        more = len(tools) - PROGRESS_LINES
        head = (f"Done · {len(tools)} step{'s' if len(tools) != 1 else ''}" if final
                else "Working on it…") + (f" (+{more} earlier)" if more > 0 else "")
        return head + "\n" + "\n".join(lines)

    def _progress_changed(self):
        if not self._progress or self._progress_task:
            return
        import time as _t
        wait = max(self.started + PROGRESS_AFTER, self._progress_last + PROGRESS_EVERY) - _t.time()
        try:
            self._progress_task = asyncio.get_running_loop().create_task(self._progress_flush(max(0.0, wait)))
        except RuntimeError:
            pass

    async def _progress_flush(self, wait: float, final: bool = False):
        import time as _t
        try:
            if wait:
                await asyncio.sleep(wait)
            text = self.progress_text(final)
            if text and text != self._progress_text and (final or not self._closed):
                self._progress_text = text
                self._progress_last = _t.time()
                await self._progress(text, final)
        except asyncio.CancelledError:
            pass
        except Exception as e:
            log.debug("%s progress update failed: %s", self.remote, e)
        finally:
            if not final:
                self._progress_task = None

    async def progress_final(self):
        """Mark the status message finished (only if one was sent)."""
        if not self._progress:
            return
        if self._progress_task:
            self._progress_task.cancel()
            self._progress_task = None
        if self._progress_text:
            await self._progress_flush(0.0, final=True)

    def collect_media(self, *sources):
        for s in _flatten(sources):
            for cand in _MEDIA_RE.findall(s):
                p = os.path.expanduser(cand.strip().rstrip(".,;:)"))
                key = os.path.normcase(os.path.abspath(p))
                if key in self._media_keys or not os.path.isfile(p):
                    continue
                try:
                    if os.path.getmtime(p) < self.started - 2:
                        continue
                except OSError:
                    continue
                self._media_keys.add(key)
                self.media.append(p)

    def tool_end(self, name, args, result):
        self.collect_media(args, getattr(result, "data", None), getattr(result, "message", None),
                           getattr(result, "output", None), result if isinstance(result, (str, dict)) else None)
        super().tool_end(name, args, result)

    def ask(self, step: dict):
        s, fut = super().ask(step)
        if self._on_card:
            try:
                if self._on_card(self, s):
                    return s, fut
            except Exception as e:
                log.warning("%s card hook failed: %s", self.remote, e)
        if self.remote == "WhatsApp":
            try:      # the card itself goes to WhatsApp and can be answered there (core/phone_relay.py)
                from core import phone_relay
                if phone_relay.available():
                    return s, fut
            except Exception:
                pass
        if self._notify and step.get("kind") in ("approval", "connect"):
            label = step.get("label") or "an action"
            why = step.get("reason") or ""
            msg = (f"I need your OK in the CantoWork app before I continue: {label}."
                   + (f" {why}" if why else "")
                   + f" Open CantoWork → Connectors › {self.remote} to answer.")
            try:
                asyncio.get_running_loop().create_task(self._notify(msg))
            except RuntimeError:
                pass
        return s, fut

    def resolve(self, step_id: str, value) -> bool:
        ok = super().resolve(step_id, value)
        if ok and self._on_card_done:
            try:
                self._on_card_done(self.chat_id, step_id, value)
            except Exception as e:
                log.warning("%s card-done hook failed: %s", self.remote, e)
        return ok


class _ConnectorUI:
    """The orchestrator's UI hooks, routed into the turn (no window)."""

    def __init__(self, turn: ConnectorTurn):
        self.turn = turn

    def show_thinking(self):
        pass

    def add_thinking_step(self, step_text, is_delta: bool = False, overwrite_last: bool = False):
        if is_delta:
            self.turn.delta(str(step_text))
        else:
            self.turn.status_line(str(step_text))

    def show_skill_execution(self, tool_name, tool_args):
        pass

    def tool_start(self, tool_name, tool_args):
        self.turn.tool_start(tool_name, tool_args or {})

    def tool_end(self, tool_name, tool_args, result):
        self.turn.tool_end(tool_name, tool_args or {}, result)

    def display_screenshots(self, screenshots):
        pass

    def set_status(self, text, color: str = ""):
        pass


# ── chat per conversation ────────────────────────────────────────────────
def chat_for(source: str, peer: str, peer_label: str = "") -> str:
    """The saved app chat for this connector conversation (made on first use)."""
    from core import chat_store
    found = chat_store.find_by_source(source, peer)
    if found:
        return found
    name = LABELS.get(source, source.title())
    title = f"{name} · {peer_label}" if peer_label else name
    chat = chat_store.create_chat(title, source={"connector": source, "name": name,
                                                 "peer": str(peer), "peer_label": peer_label})
    return chat["id"]


async def run(source: str, peer: str, text: str, *, peer_label: str = "",
              attachments: list | None = None,
              notify: Callable[[str], Awaitable[None]] | None = None,
              on_card: Callable | None = None, on_card_done: Callable | None = None,
              progress: Callable[[str, bool], Awaitable[None]] | None = None) -> ConnectorReply:
    """Run one connector message through the full agent and return the result.

    progress(text, final): optional live status. The first call should send
    a message, later calls edit that same message (see PROGRESS_*)."""
    from core import chat_store, web_server
    orch = web_server._orchestrator
    if orch is None:
        return ConnectorReply("CantoWork is still starting up. Try again in a moment.")

    chat_id = chat_for(source, peer, peer_label)
    name = LABELS.get(source, source.title())
    meta = {"connector": source}
    atts = [a for a in (attachments or []) if isinstance(a, dict) and a.get("path")]
    if atts:
        meta["attachments"] = [{k: a.get(k) for k in ("id", "name", "kind", "mime", "size", "url")} for a in atts]

    # Registered BEFORE waiting for the lock, so Stop in the app also clears
    # messages still queued behind the running turn (cancelled while waiting,
    # they never start and nothing is sent back).
    web_server.track_turn(chat_id, asyncio.current_task())
    # its own session (core/sessions.py): a connector chat doesn't wait for an app chat's task
    from core import sessions
    sess = sessions.for_chat(chat_id)
    async with (sess.lock if sess is not None else web_server._turn_lock):
        turn = ConnectorTurn(chat_id, web_server.broadcast_app, source, notify, on_card, on_card_done)
        import config as _config
        if progress and getattr(_config, "CONNECTOR_PROGRESS", True):
            turn._progress = progress
        turn.__enter__()
        from core.engine import resilience as _res
        _res.keep_awake(f"cw:{chat_id}", True)
        try:
            if sess is not None:
                sess.ensure_loaded()
            else:
                web_server._use_chat_context(chat_id)
            chat_store.append(chat_id, "user", text, meta=meta)
            await web_server.broadcast_chat({"type": "chats_changed", "chat_id": chat_id})

            from core.brain import EFFORT_LEVELS, DEFAULT_EFFORT
            brain = sess.brain if sess is not None else orch.brain
            eff = getattr(orch.brain, "effort", "") or DEFAULT_EFFORT     # the app's current effort level
            brain.effort = eff if eff in EFFORT_LEVELS else DEFAULT_EFFORT
            content = f"{text}\n\n{_CHANNEL_NOTE.format(name=name)}"
            response = await (sess.process if sess is not None else orch._process_message)(
                content, ui=_ConnectorUI(turn), attachments=atts or None)
            response = str(response or "").strip() or "Done — there was nothing more to report."
            from core.canto_ui import to_text as _ui_text
            response = _ui_text(response)       # in case a block slipped through

            await turn.progress_final()
            record = turn.record()
            turn.collect_media(response)
            files = turn.deliverables(response)
            out_meta = {"connector": source}
            if record["steps"]:
                out_meta["activity"] = record
            if files:
                out_meta["files"] = files
            chat_store.append(chat_id, "assistant", response, meta=out_meta)
            await web_server.broadcast_app({"type": "reply", "content": response, "chat_id": chat_id,
                                            **({"activity": record} if record["steps"] else {}),
                                            **({"files": files} if files else {})})
            await web_server.broadcast_chat({"type": "chats_changed", "chat_id": chat_id})
            return ConnectorReply(response, _files_of(files, turn, response), chat_id)
        except asyncio.CancelledError:
            note = "Stopped."
            chat_store.append(chat_id, "assistant", note, meta={"connector": source, "stopped": True})
            from core import desktop_notify
            desktop_notify.clear(chat_id)
            await web_server.broadcast_app({"type": "reply", "content": note, "chat_id": chat_id})
            return ConnectorReply("Stopped from the CantoWork app.", [], chat_id)
        except Exception as e:
            log.error("%s turn failed: %s", name, e, exc_info=True)
            note = f"I hit an error working on that: {e}"
            chat_store.append(chat_id, "assistant", note, meta={"connector": source})
            return ConnectorReply(note, [], chat_id)
        finally:
            _res.keep_awake(f"cw:{chat_id}", False)
            turn.__exit__(None, None, None)
            await web_server.broadcast_app({"type": "turn", "op": "end", "chat_id": chat_id, "id": turn.id})


def _files_of(cards: list[dict], turn: ConnectorTurn, response: str) -> list[dict]:
    """What to attach on the connector: the finished files (same rule as
    the app, see Turn.deliverables) plus video / audio the agent made —
    only the ones the reply names, when it names any."""
    out, seen = [], set()
    paths = []
    try:
        from core import outputs
        for f in cards:
            e = outputs.get(f.get("id", ""))
            if e and e.get("path"):
                paths.append(e["path"])
    except Exception as e:
        log.debug("output lookup failed: %s", e)
    low = os.path.normcase(response or "")
    media = [p for p in turn.media if MEDIA_EXTS.get(os.path.splitext(p)[1].lower().lstrip(".")) != "image"]
    named = [p for p in media if os.path.normcase(p) in low or os.path.basename(p).lower() in low.lower()]
    paths += named or media
    for p in paths:
        key = os.path.normcase(os.path.abspath(p))
        if key in seen or not os.path.isfile(p):
            continue
        seen.add(key)
        ext = os.path.splitext(p)[1].lower().lstrip(".")
        out.append({"path": p, "name": os.path.basename(p), "kind": MEDIA_EXTS.get(ext, "document")})
    return out[:MAX_FILES]


def _flatten(sources) -> list[str]:
    out = []

    def walk(v, depth=0):
        if depth > 4 or v is None:
            return
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                walk(x, depth + 1)
        elif isinstance(v, (list, tuple, set)):
            for x in list(v)[:200]:
                walk(x, depth + 1)
    walk(sources)
    return out


async def keep_typing(send_typing: Callable[[], Awaitable[None]], every: float = 8.0) -> asyncio.Task:
    """Refresh a typing indicator until the returned task is cancelled —
    long jobs otherwise look dead after the first few seconds."""
    async def loop():
        while True:
            try:
                await send_typing()
            except Exception:
                pass
            await asyncio.sleep(every)
    return asyncio.create_task(loop())


def guess_mime(path: str) -> str:
    import mimetypes
    return mimetypes.guess_type(path)[0] or "application/octet-stream"

