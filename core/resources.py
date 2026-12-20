"""
CantoWork — locks for the things there is only one of

With per-chat sessions (core/sessions.py) several turns can run at once.
Most tools don't care, but a few drive something there is only one of on
the PC: the mouse and keyboard, the visible browser, the webcam, the screen
capture. A tool that needs one waits for it here, so two chats never type
into the same window at once. Re-entrant per task, so a tool that calls
another tool of the same kind doesn't deadlock.
"""
from __future__ import annotations

import asyncio

# tool name -> resource it needs
TOOL_RESOURCES = {
    "control_computer": "desktop", "open_app": "desktop", "system_control": "desktop", "media_control": "desktop",
    "clipboard": "desktop",
    "browser_use": "browser", "browser_control": "browser",
    "use_webcam": "webcam",
    "screen_process": "screen",
}


class _Res:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.owner: asyncio.Task | None = None
        self.depth = 0
        self.holder = ""


_res: dict[str, _Res] = {}


def needed(tool: str) -> str:
    return TOOL_RESOURCES.get(tool, "")


class hold:
    """async with resources.hold('desktop', 'chat 123'): …"""

    def __init__(self, name: str, holder: str = ""):
        self.name, self.holder = name, holder

    async def __aenter__(self):
        if not self.name:
            return self
        r = _res.setdefault(self.name, _Res())
        me = asyncio.current_task()
        if r.owner is me:
            r.depth += 1
            return self
        await r.lock.acquire()
        r.owner, r.depth, r.holder = me, 1, self.holder
        return self

    async def __aexit__(self, *exc):
        if not self.name:
            return False
        r = _res[self.name]
        r.depth -= 1
        if r.depth <= 0:
            r.owner, r.depth, r.holder = None, 0, ""
            r.lock.release()
        return False


def busy_with(name: str) -> str:
    r = _res.get(name)
    return r.holder if r is not None and r.lock.locked() else ""
