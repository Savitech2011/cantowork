"""
CantoWork Engine — message origin

Each message CantoWork handles is tagged with where it came from:

  owner     the local HUD / GUI / voice, cron jobs, your own WhatsApp
            "Message yourself" chat
  external  anyone else — Discord, Telegram, WhatsApp DMs from other people

The tag lives in a context variable, so it follows the message through every
await into the skills it triggers without threading a parameter everywhere.
Engine system tools (shell, code, files, browser) refuse external messages.
"""

import contextvars
from contextlib import contextmanager

OWNER = "owner"
EXTERNAL = "external"

_origin: contextvars.ContextVar[str] = contextvars.ContextVar(
    "cantowork_message_origin", default=OWNER,
)


def current_origin() -> str:
    return _origin.get()


def is_owner() -> bool:
    return _origin.get() == OWNER


@contextmanager
def message_origin(origin: str):
    token = _origin.set(origin)
    try:
        yield
    finally:
        _origin.reset(token)
