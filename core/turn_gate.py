"""
CantoWork — one brain, one turn at a time.

The orchestrator has a single brain whose conversation history, model,
interactive-answers switch and effort belong to whichever turn is running.
Chat turns (app, pet, connectors) already queued on a lock in web_server,
but automations (core/cron_manager.py) and commitments (core/commitments.py)
borrowed the brain under their OWN locks — so an 8 a.m. automation could
swap the history out from under a chat turn that was mid-way through, then
"restore" it over the chat's new messages. The chat then answered with the
wrong context, used the automation's tools, or came back blank.

Everyone now goes through `gate`. It is re-entrant for the task that holds
it, so a chat turn that runs an automation inline doesn't deadlock.
"""
from __future__ import annotations

import asyncio


class TurnGate:
    def __init__(self):
        self._lock: asyncio.Lock | None = None
        self._owner: asyncio.Task | None = None
        self._depth = 0
        self.holder = ""          # what holds it right now (for logs and status)

    def _get(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def locked(self) -> bool:
        return self._get().locked()

    def held_by_me(self) -> bool:
        try:
            return self._owner is not None and self._owner is asyncio.current_task()
        except RuntimeError:
            return False

    async def acquire(self, holder: str = ""):
        if self.held_by_me():
            self._depth += 1
            return
        await self._get().acquire()
        self._owner = asyncio.current_task()
        self._depth = 1
        self.holder = holder

    def release(self):
        if self._depth > 1:
            self._depth -= 1
            return
        self._depth = 0
        self._owner = None
        self.holder = ""
        self._get().release()

    def using(self, holder: str = ""):
        gate = self

        class _Ctx:
            async def __aenter__(self_inner):
                await gate.acquire(holder)
                return gate

            async def __aexit__(self_inner, *exc):
                gate.release()
                return False
        return _Ctx()

    async def __aenter__(self):
        await self.acquire("chat")
        return self

    async def __aexit__(self, *exc):
        self.release()
        return False


gate = TurnGate()
