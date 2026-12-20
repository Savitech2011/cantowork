"""
CantoWork — tool search (deferred tools)

Every tool definition is sent with every request. Most turns use a handful,
so the niche ones (video, image, webcam, meetings, sharing, Creator …) are
held back and the model gets one `find_tools` tool instead whose description
names them. A search (BM25 over names + descriptions) loads the matches for
the rest of the chat. Pattern from Claude Code's ToolSearch and Codex's
tool_search.

Kept loaded without a search:
  * every tool not in DEFERRABLE (all the everyday ones);
  * a deferred tool already called in this chat (history must keep matching);
  * tools the user's message clearly points at (preload(), at turn start).

A deferred tool called directly still runs: the orchestrator looks skills up
by name, so a model that guesses right loses nothing. Switch off with
config TOOL_SEARCH = False.
"""
from __future__ import annotations

import math
import re

# Niche tools held back until searched for. Aliases (Read, Glob, …) are only
# there for models that use other names: they run when called, but listing
# them twice in every request is waste.
DEFERRABLE = {
    "create_video", "edit_video", "edit_media", "export_video_project", "edit_voiceover", "generate_image",
    "generate_ai_video", "image_helper", "stock_media", "use_webcam", "screen_process", "media_control",
    "clipboard", "meetings", "creator", "share_skill", "save_skill", "canto_inbox", "start_agent_collaboration",
    "prepare_long_task", "analyze_video", "discord", "consult_models", "business_context", "shopify_store",
    # aliases
    "pdf_extractor", "Read", "Glob", "file_operations",
}
MIN_TOOLS = 25          # below this many tools nothing is deferred
MAX_LOADED = 30
PRELOAD_SCORE = 2.2     # BM25 score a user message needs to preload a tool

_WORD = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    out = []
    for w in _WORD.findall((text or "").lower().replace("_", " ")):
        if len(w) > 2 and w not in _STOP:
            out.append(w[:-1] if w.endswith("s") and len(w) > 4 else w)
    return out


_STOP = {"the", "and", "for", "with", "you", "your", "this", "that", "use", "when", "from", "are", "can", "not",
         "any", "all", "one", "into", "only", "will", "its", "has", "have", "been", "more", "than", "then",
         "user", "users", "tool", "tools", "call", "e.g", "etc", "also", "out", "get", "set"}


def enabled() -> bool:
    import config
    return bool(getattr(config, "TOOL_SEARCH", True))


def name_of(t: dict) -> str:
    return (t.get("function") or {}).get("name", "")


def split(defs: list[dict], keep: set[str]) -> tuple[list[dict], list[dict]]:
    """(sent, deferred). `keep` = names loaded or used in this chat."""
    if not enabled() or len(defs) < MIN_TOOLS:
        return defs, []
    sent, deferred = [], []
    for t in defs:
        n = name_of(t)
        (deferred if n in DEFERRABLE and n not in keep else sent).append(t)
    return sent, deferred


def find_tools_def(deferred: list[dict]) -> dict:
    names = ", ".join(sorted(name_of(t) for t in deferred if name_of(t) not in ("Read", "Glob", "file_operations",
                                                                                   "pdf_extractor")))
    return {"type": "function", "function": {
        "name": "find_tools",
        "description": ("Load more tools. Some specialised tools aren't listed until you need them: " + names +
                        ". Search by what you want to do (e.g. 'make a video', 'take a webcam photo', 'edit an "
                        "audio file') or pass their exact names; the matches become callable right away for the "
                        "rest of this chat."),
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What you need to do, in a few words."},
            "names": {"type": "array", "items": {"type": "string"}, "description": "Exact tool names to load."},
        }},
    }}


def _bm25(query: str, defs: list[dict]) -> list[tuple[float, dict]]:
    docs = [(t, _tokens(name_of(t) + " " + name_of(t) + " " + (t.get("function") or {}).get("description", "")))
            for t in defs]
    if not docs:
        return []
    avg = sum(len(d) for _, d in docs) / len(docs) or 1
    q = set(_tokens(query))
    n = len(docs)
    df = {w: sum(1 for _, d in docs if w in d) for w in q}
    k1, b = 1.4, 0.75
    out = []
    for t, d in docs:
        score = 0.0
        for w in q:
            tf = d.count(w)
            if not tf:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / avg))
        if score > 0:
            out.append((score, t))
    out.sort(key=lambda x: -x[0])
    return out


def search(query: str, deferred: list[dict], k: int = 5) -> list[dict]:
    return [t for _, t in _bm25(query, deferred)[:k]]


def preload(message: str, deferred: list[dict], k: int = 3) -> list[str]:
    """Deferred tools the user's message clearly points at."""
    return [name_of(t) for s, t in _bm25(message, deferred)[:k] if s >= PRELOAD_SCORE]
