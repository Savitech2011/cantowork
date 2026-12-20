"""
CantoWork Agent — Session search

Search across the user's saved conversations — CantoWork chats, chats they
imported from ChatGPT / Claude / other apps, and coding sessions imported
into CantoCode — so the agent can find what was said or decided earlier
("what was that API we picked last week?", "what did I tell ChatGPT about
pricing?"). Ranking and caching live in core/chat_search.py.
"""

import asyncio

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult

_MAX_HITS = 6


class SearchPastChatsSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "search_past_chats"

    @property
    def description(self) -> str:
        return ("Search the user's past conversations by keywords — CantoWork chats plus chats and coding sessions "
                "they imported from ChatGPT, Claude, Codex or other apps. Use when the user refers to something "
                "said or decided in an earlier chat that isn't in the current one. Results link to the chats.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string",
                          "description": "Keywords: names, topics, numbers, product names. Short and specific works best."},
                "source": {"type": "string",
                           "description": "Optional: only chats imported from this app, e.g. 'ChatGPT', 'Claude', 'Codex'."},
                "limit": {"type": "integer", "description": f"Max results (default {_MAX_HITS})."},
            }, "required": ["query"]},
        }}

    async def execute(self, query: str = "", limit: int = _MAX_HITS, source: str = "",
                      progress_callback=None, **_) -> SkillResult:
        if not trust.is_owner():
            return SkillResult(success=False, data="",
                               error="Past conversations are private to the owner.")
        query = (query or "").strip()
        if not query:
            return SkillResult(success=False, data="", error="query is required.")
        from core import chat_search
        try:
            from core import sessions
            here = sessions.current_chat_id()
        except Exception:
            here = ""
        hits = await asyncio.to_thread(chat_search.search, query, max(1, min(int(limit or _MAX_HITS), 20)),
                                       here, str(source or ""))
        return SkillResult(success=True, data=chat_search.format_for_agent(hits, query))
