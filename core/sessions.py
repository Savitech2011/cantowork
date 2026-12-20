"""
CantoWork — per-chat sessions

The orchestrator had ONE brain: one conversation history, one model choice,
one set of per-turn flags. So only one turn could run at a time in the whole
app (core/turn_gate.py): a WhatsApp message or an 8 a.m. automation waited
behind a long chat task, and switching chats replayed history into the one
brain each time.

Now every chat (and every automation run, connector conversation and
commitment) gets a Session:

  brain   a light copy of the main brain. Its own history, loaded tools,
          turn budget, effort, per-turn model and flags; SHARED model
          clients, memory, provider health, prices and tool definitions
          (synced from the main brain at the start of every turn, so new
          plugins, Creator tools and the model picked in Settings apply);
  runner  a copy of the orchestrator pointing at that brain, so the turn
          fields _process_message keeps on `self` (journal id, verify state,
          uploads …) are per session. Skills, connectors, cron and the voice
          stay the shared ones;
  lock    one turn at a time IN THIS CHAT; other chats run alongside.

What really is single on the PC gets a small lock instead (core/resources.py):
desktop input, the visible browser, the webcam, the screen.

Turns without a chat (voice, the legacy HUD) still use the main orchestrator
under the old global gate. Switch the whole thing off with config
PER_CHAT_SESSIONS = False.
"""
from __future__ import annotations

import asyncio
import contextvars
import copy
import time

from utils.logger import get_logger

log = get_logger(__name__)

MAX_SESSIONS = 16          # idle ones beyond this are dropped (their chats replay history next time)

_current: contextvars.ContextVar["Session | None"] = contextvars.ContextVar("cw_session", default=None)
_sessions: dict[str, "Session"] = {}

# fields the main brain owns and every session follows (rebound there, so copied each turn)
_SHARED_FIELDS = ("tool_definitions", "extra_prompt", "custom_tools_note", "_skill_categories", "memory",
                  "client", "orchestrator", "architect", "_openrouter_key")


def enabled() -> bool:
    import config
    return bool(getattr(config, "PER_CHAT_SESSIONS", True))


def _main():
    try:
        from core import web_server
        return web_server._orchestrator
    except Exception:
        return None


class Session:
    def __init__(self, key: str, chat_id: str | None, main_orch):
        self.key = key
        self.chat_id = chat_id
        self.main = main_orch
        self.brain = _clone_brain(main_orch.brain)
        self.brain._session_key = key
        self.runner = _clone_runner(main_orch, self.brain)
        self.lock = asyncio.Lock()
        self.loaded = False            # chat history replayed into self.brain
        self.pinned_model: str | None = None   # an automation's own model
        self.last_used = time.time()
        self.inbox: list[dict] = []    # messages sent while a turn runs (mid-turn steering, 4.3)
        self.task: asyncio.Task | None = None

    # ── per turn ────────────────────────────────────────────────────────
    def sync(self):
        """Pick up what changed on the main brain since the last turn."""
        main = self.main.brain
        for f in _SHARED_FIELDS:
            if hasattr(main, f):
                setattr(self.brain, f, getattr(main, f))
        want = self.pinned_model or main.model
        if want and self.brain.model != want:
            self.brain.model = want
            self.brain.orchestrator_model = want
            self.brain.architect_model = want
        self.last_used = time.time()

    def ensure_loaded(self):
        if self.loaded or not self.chat_id:
            return
        from core import chat_store
        try:
            chat_store.restore_into_brain(self.chat_id, self.brain)
        except Exception as e:
            log.warning("session %s: history replay failed: %s", self.key, e)
            self.brain.reset_conversation()
        self.loaded = True

    def running(self) -> bool:
        return self.lock.locked()

    async def process(self, *args, **kwargs):
        """Run one turn of this session (caller holds self.lock)."""
        self.sync()
        token = _current.set(self)
        self.task = asyncio.current_task()
        try:
            return await self.runner._process_message(*args, **kwargs)
        finally:
            self.task = None
            self.last_used = time.time()
            _current.reset(token)


def _clone_brain(main):
    b = copy.copy(main)
    b.conversation_history = []
    b.loaded_tools = []
    b._turn_uploads = []
    b._turn_memory = ""
    b.turn_budget = None
    b.hidden_tools = None
    b.pinned_fn = None
    b._turn_model = None
    b._thinking_cb = None
    b.model_failed = False
    b._last_system_prompt_update = 0
    b.reset_conversation()
    return b


def _clone_runner(main_orch, brain):
    r = copy.copy(main_orch)
    r.brain = brain
    r.uploaded_files = []
    return r


# ── registry ────────────────────────────────────────────────────────────
def get(key: str, chat_id: str | None = None) -> Session | None:
    """The session for `key` (a chat id, or e.g. 'auto:<job id>'), made on first use."""
    main = _main()
    if main is None or not key:
        return None
    s = _sessions.get(key)
    if s is None:
        s = _sessions[key] = Session(key, chat_id if chat_id is not None else key, main)
        _evict()
    return s


def for_chat(chat_id: str) -> Session | None:
    return get(chat_id, chat_id) if (chat_id and enabled()) else None


def ephemeral(key: str) -> Session | None:
    """A session that isn't a saved chat (an automation run, a commitment):
    fresh history, dropped when idle."""
    main = _main()
    if main is None:
        return None
    s = Session(key, None, main)
    s.loaded = True
    return s


def _evict():
    if len(_sessions) <= MAX_SESSIONS:
        return
    idle = sorted((s for s in _sessions.values() if not s.running() and not s.inbox), key=lambda s: s.last_used)
    for s in idle[: len(_sessions) - MAX_SESSIONS]:
        _sessions.pop(s.key, None)


def forget(chat_id: str):
    """Next turn in this chat replays its saved history again (chat edited, imported, deleted)."""
    s = _sessions.get(chat_id or "")
    if s is not None:
        if s.running():
            s.loaded = False
        else:
            _sessions.pop(chat_id, None)


def existing(chat_id: str) -> Session | None:
    return _sessions.get(chat_id or "")


# ── "which brain / chat is this?" for code outside the turn ────────────────
def current() -> Session | None:
    return _current.get()


def current_brain():
    s = _current.get()
    if s is not None:
        return s.brain
    main = _main()
    return getattr(main, "brain", None)


def brain_for(chat_id: str):
    """The brain holding this chat's live history: its session's, else the
    main brain when that one currently has the chat loaded, else None."""
    s = _sessions.get(chat_id or "")
    if s is not None:
        return s.brain
    try:
        from core import web_server
        if web_server._brain_chat_id == chat_id and web_server._orchestrator:
            return web_server._orchestrator.brain
    except Exception:
        pass
    return None


def current_chat_id() -> str:
    s = _current.get()
    if s is not None and s.chat_id:
        return s.chat_id
    try:
        from core import activity
        t = activity.current()
        if t is not None and t.chat_id:
            return t.chat_id
    except Exception:
        pass
    try:
        from core import web_server
        return web_server._brain_chat_id or ""
    except Exception:
        return ""


# ── mid-turn steering (4.3) ─────────────────────────────────────────────
def steering_enabled() -> bool:
    import config
    return enabled() and bool(getattr(config, "MID_TURN_STEERING", True))


def steer(sess: "Session", text: str) -> dict:
    """A message for a chat whose turn is running: read at the turn's next step."""
    import uuid
    entry = {"id": uuid.uuid4().hex[:8], "text": text, "consumed": False, "ts": time.time()}
    sess.inbox.append(entry)
    try:      # a Persistent turn asleep in this chat wakes up for it (core/persistent.py)
        from core import persistent
        persistent.poke(sess.chat_id or "")
    except Exception:
        pass
    return entry


def steering_pending() -> bool:
    if not steering_enabled():
        return False
    s = _current.get()
    return bool(s is not None and any(not e["consumed"] for e in s.inbox))


def take_steering() -> list[dict]:
    """Messages waiting for the running turn (marked read)."""
    s = _current.get()
    if s is None or not s.inbox or not steering_enabled():
        return []
    items = [e for e in s.inbox if not e["consumed"]]
    for e in items:
        e["consumed"] = True
    s.inbox = []
    return items


def steering_note(items: list[dict]) -> str:
    msgs = "\n".join(f"- \"{e['text'][:2000]}\"" for e in items)
    return ("[The user sent a new message while you were working:\n" + msgs + "\nRead it now. If it changes or "
            "corrects the task, follow it from here (drop steps it makes pointless); if it adds something, fit it "
            "in; if it's a question, answer it in your reply. Don't start over unless it asks you to.]")


def busy() -> list[str]:
    return [k for k, s in _sessions.items() if s.running()]
