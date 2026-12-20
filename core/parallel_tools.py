"""
CantoWork — which tool calls may run at the same time

When the model asks for several tools in one round, the ones listed here run
together (asyncio.gather); everything else runs alone, in the order asked.
Only calls that just READ and share no single resource are listed: web search
and page reads, file and document reads, memory and past-chat search, the
skill library. Anything that types, clicks, opens windows, writes, sends,
spends or asks the user is left out, so it can never overlap with another
call. Plugin and MCP tools are never parallel (we can't tell what they do).

Same rule as Codex (`tools/parallel.rs`: parallel-safe tools share a read
lock, the rest take the write lock) and OpenHands' resource locks.
"""
from __future__ import annotations

import config

# tool name -> True (every call) or the set of `action` values that only read
SAFE: dict[str, object] = {
    "default_web_search": True,           # search / visit / research: all reads
    "document_skills": True,              # read_pdf / read_excel / read_csv / read_image
    "pdf_extractor": True,
    "search_memory": True,
    "search_past_chats": True,
    "list_skills": True,
    "load_skill": True,
    "read_file": True,
    "search_files": True,
    "manage_files": {"list", "read", "search"},
}

MAX_PARALLEL = 6   # at most this many at once (rate limits, CPU)


def enabled() -> bool:
    return bool(getattr(config, "PARALLEL_TOOLS", True))


def is_safe(name: str, args: dict | None) -> bool:
    rule = SAFE.get(name or "")
    if rule is True:
        return True
    if isinstance(rule, set):
        action = str((args or {}).get("action") or "").lower().strip()
        return action in rule
    return False
