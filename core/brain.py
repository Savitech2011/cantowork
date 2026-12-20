"""
CantoWork Agent — Brain Module
Handles LLM interaction with OpenRouter and NIM.
Manages tool/function calling for dispatching skills.
"""

import json
import time
import os
import asyncio
from typing import Any, Optional
from openai import AsyncOpenAI
import config
from utils.logger import get_logger
from utils.memory import CantoMemory
import re

log = get_logger(__name__)

# Gemma now runs through OpenRouter, which DOES support tool calling for
# it — the old Gemini OpenAI-compat route is gone. Kept as a tuple so the
# per-provider tool gate below stays readable.
GEMMA_MODELS = ()

# Effort levels picked next to the model in the composer. Each one sets the
# reasoning budget sent to models that support it, the answer length cap and
# (in the orchestrator) how many tool rounds a turn may take.
# Per tool result kept in context (plugin searches, page reads, file lists …).
TOOL_RESULT_CAP = 12000

# Reasoning models spend their thinking out of max_tokens too, so the caps
# leave room for both (a 4096 cap left DeepSeek V4.1 Flash with 0 answer
# tokens). Only tokens actually produced are billed, so a roomy cap is free.
EFFORT_LEVELS = {
    # auto (the default until the user moves the effort slider): with the Auto model the router
    # decides how hard to reason (no reasoning field is sent); other models run it as medium
    "auto":   {"api": None,     "max_tokens": 16384, "rounds": 40},
    "low":    {"api": "low",    "max_tokens": 4096,  "rounds": 10},
    "medium": {"api": "medium", "max_tokens": 8192,  "rounds": 25},
    "high":   {"api": "high",   "max_tokens": 16384, "rounds": 40},
    "xhigh":  {"api": "high",   "max_tokens": 24576, "rounds": 60},
    "ultra":  {"api": "high",   "max_tokens": 32768, "rounds": 90},
    # Persistent (∞, core/persistent.py): ultra per call; the turn is bounded by
    # its time limit and cost cap, not a round count
    "persistent": {"api": "high", "max_tokens": 32768, "rounds": 90},
}
# A reply that used its whole budget on thinking is retried on the same model
# with this much room before anything falls back.
OUT_OF_TOKENS_RETRY = 32768


class OutOfTokens(RuntimeError):
    """The model thought until max_tokens ran out and wrote no answer."""


# Sent (never stored in the history) when a reply was cut off by the output limit.
CONTINUE_NOTE = ("[CantoWork: your reply above was cut off by the output limit. Continue it from the exact "
                 "character where it stopped. Do not repeat anything already written, do not add a preamble, "
                 "and close any open code or canto-ui block.]")


SUMMARY_HEAD = "--- EARLIER IN THIS CHAT (summary of older messages; the user said all of this to you) ---"


def _is_summary(m: dict) -> bool:
    return m.get("role") == "system" and str(m.get("content") or "").startswith(SUMMARY_HEAD)


def _summary_text(m: dict) -> str:
    return str(m.get("content") or "")[len(SUMMARY_HEAD):].strip()


def _summarise_messages(msgs: list[dict]) -> str:
    """Extractive summary (no model call, so trimming stays instant): every
    user request, the start of every answer, and which tools ran."""
    lines = []
    tools: list[str] = []

    def flush_tools():
        if tools:
            names = sorted(set(tools))
            lines.append(f"  (tools used: {', '.join(names[:8])})")
            tools.clear()

    for m in msgs:
        role = m.get("role")
        content = m.get("content")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        text = " ".join(str(content or "").split())
        if role == "user":
            flush_tools()
            if text and not text.startswith("[CantoWork"):
                lines.append(f"- User: {text[:400]}")
        elif role == "assistant":
            for tc in m.get("tool_calls") or []:
                tools.append(((tc.get("function") or {}).get("name") or "tool"))
            if text:
                flush_tools()
                lines.append(f"  You: {clean_thinking_tags(text)[:300]}")
        elif role == "system" and _is_summary(m):
            lines.insert(0, _summary_text(m))
    flush_tools()
    return "\n".join(lines)


# Written by a helper model after a compaction (core/quick_llm.py), replacing
# the instant extractive summary in the background. Structure after Gemini
# CLI's state snapshot and Codex's hand-off summary.
COMPACT_PROMPT = """You are compressing the older part of a chat between a user and their AI assistant (CantoWork) into a hand-off note. The assistant will continue the chat with ONLY this note plus the newest messages, so anything you leave out is forgotten.

Write these sections, dense and specific, no preamble:
## User & preferences
Who the user is, names, facts about them and their business, and every preference, rule or constraint they stated (quote short ones exactly).
## Goals
What the user asked for, in order; mark each done, in progress or still to do.
## Work done
Concrete results: files created or changed (full paths), links, people or companies involved, numbers, decisions made and why.
## Open threads
What was promised, pending approvals, questions waiting on the user, errors not yet solved, background jobs still running.
## Next steps
What the assistant should do next if the user says "continue".

Keep names, paths, URLs, figures and dates exact. Leave out greetings, chit-chat and tool output that no longer matters. At most about 900 words."""


_DANGLING = {"a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "for", "with", "by", "at", "from",
             "like", "such", "as", "is", "are", "was", "were", "be", "your", "my", "their", "this", "that",
             "which", "who", "if", "than", "then", "so", "into", "about", "between", "including", "e.g.", "i.e."}


def _looks_cut(text: str, finish) -> bool:
    """Did the reply stop before it was finished? 'length' says so outright.
    Some providers end a stream that ran out of room with no finish reason
    (or even 'stop' — seen with Gemini's OpenAI endpoint on long answers),
    so a LONG reply that stops mid-sentence counts too: a dangling 'or' /
    'the', an open bracket or bold, or an unclosed code block."""
    if finish == "length":
        return True
    t = (text or "").rstrip()
    if len(t) < 1500 or finish in ("tool_calls", "function_call", "content_filter"):
        return False
    if t.count("```") % 2 == 1:
        return True
    last_line = t.splitlines()[-1] if t else ""
    last_word = re.sub(r"[^\w.]", "", last_line.split()[-1].lower()) if last_line.split() else ""
    if last_word in _DANGLING:
        return True
    if last_line.count("(") > last_line.count(")") or last_line.count("**") % 2 == 1:
        return True
    if finish in (None, "") and t[-1].isalnum() and not last_line.lstrip().startswith(("-", "*", "#", "|", ">")):
        return True
    return False


def _strip_overlap(done: str, more: str) -> str:
    """Models sometimes restart a few words back when continuing; drop the
    repeated part so the joined reply reads once."""
    tail = done[-300:]
    for n in range(min(len(tail), len(more), 200), 15, -1):
        if tail.endswith(more[:n]):
            return more[n:]
    return more
DEFAULT_EFFORT = "medium"
# model-name hints for providers that take a top-level reasoning_effort
_REASONING_HINTS = ("gpt-oss", "gpt-5", "/o1", "/o3", "/o4", "o3-", "o4-", "gemini-2.5", "gemini-3",
                    "grok-3-mini", "grok-4", "deepseek-r1", "magistral")

def clean_thinking_tags(text: str) -> str:
    if not text:
        return ""
    # Free reasoning models use several tag names; remove complete blocks,
    # then anything after an unclosed opener, then stray closers.
    text = re.sub(r'<(thought|think|thinking|reasoning)>[\s\S]*?</\1>', '', text, flags=re.I)
    text = re.split(r'<(?:thought|think|thinking|reasoning)>', text, maxsplit=1, flags=re.I)[0]
    text = re.sub(r'</(?:thought|think|thinking|reasoning)>', '', text, flags=re.I)
    return text.strip()


# Hedging (utils/hedge.py): if the model hasn't started answering after this
# many seconds, race the next model in the chain too. Typical first tokens
# measured 0.8-4s; the router's slow picks took 6-33s. Higher effort levels
# get more patience because reasoning models think before they speak.
HEDGE_AFTER_SECS = {"auto": 6.0, "low": 3.5, "medium": 4.5, "high": 10.0, "xhigh": 20.0, "ultra": 30.0}
# non-streaming calls return the WHOLE reply, so they get longer
HEDGE_AFTER_FULL_SECS = 20.0
# Models that hard-failed (no credits, gone from the provider, bad key) are
# skipped for this long instead of being retried on every turn.
DEAD_MODEL_SECS = 600
# the free auto-router: in this mode the brain may lead with a faster model
AUTO_MODEL = "openrouter/free"


def _is_hard_failure(e: Exception) -> bool:
    status = getattr(e, "status_code", None)
    low = str(e).lower()
    # 413 "request too large" (e.g. Groq's per-minute token cap on the voice model) fails the same
    # way on every turn with tools attached: skip that model a while instead of paying for it each time
    return status in (401, 402, 403, 404, 413) or "insufficient credits" in low or "no endpoints" in low \
        or "request too large" in low


def friendly_model_error(e: Exception) -> str:
    """Turn a provider failure (after the whole fallback chain) into a message
    a person can act on, instead of a raw HTTP error dump."""
    err = str(e)
    low = err.lower()
    if any(k in low for k in ("429", "rate limit", "quota", "per-day", "402", "credits")):
        return ("All of my AI models are out of free quota or rate-limited right now, so I can't answer yet. "
                "Free limits reset daily — or add credits or another provider key in Settings → Providers.")
    if any(k in low for k in ("401", "403", "api key", "unauthorized", "authentication")):
        return ("My AI provider rejected the API key. Check your keys in Settings → Providers.")
    if any(k in low for k in ("timed out", "timeout", "connect", "network", "getaddrinfo")):
        return "I couldn't reach my AI provider — check your internet connection and try again."
    return ("None of my AI models could answer just now. Try again in a moment, or pick a different model "
            "in Settings → Model.")


class CantoBrain:

    @property
    def vision(self):
        """The Gemini client, created the first time something needs it."""
        if self._vision is None and config.GOOGLE_GEMINI_API_KEY:
            try:
                from google import genai
                self._vision = genai.Client(api_key=config.GOOGLE_GEMINI_API_KEY)
            except Exception as e:
                log.warning(f"Gemini client unavailable: {e}")
        return self._vision

    @vision.setter
    def vision(self, value):
        self._vision = value
    def __init__(self):
        self._last_system_prompt_update = 0  # Throttle system prompt rebuilds
        # Use OpenRouter for all agentic tasks. The client is rebuilt lazily
        # whenever the API key changes (user saves new credentials from the
        # IDE/GUI settings while the brain is already alive).
        self._openrouter_key = ""
        self._provider_clients: dict[tuple[str, str, str], AsyncOpenAI] = {}
        self.client: Optional[AsyncOpenAI] = None
        self._ensure_openrouter_client()
        self.model = config.OPENROUTER_MODEL
        if not self.client:
            log.warning("OPENROUTER_API_KEY missing at startup — brain will come alive once keys are saved.")

        # Shared clients for special tasks
        self.orchestrator = self.client
        self.orchestrator_model = self.model
        self.architect = self.client
        self.architect_model = self.model

        # 3. Vision Client (Gemini) — made on first use (see the `vision` property);
        #    importing google.genai costs ~3 s at start-up
        self._vision = None

        # 4. Memory & Context
        self.memory = CantoMemory()
        
        self.tool_definitions = []
        self.loaded_tools: list[str] = []      # deferred tools loaded by find_tools (core/tool_search.py)
        self.conversation_history = []
        self.effort = DEFAULT_EFFORT
        self._no_effort: set[str] = set()     # models that rejected the effort params
        self._dead_until: dict[str, float] = {}  # hard-failed models on cooldown
        self._first_token_secs: dict[str, float] = {}  # running first-token time per model
        # Extra system-prompt guidance set once the engine tools are online.
        self.extra_prompt = ""
        self.creator_mode = False   # Creator mode: the agent builds custom tools into CantoWork
        self.interactive_ui = False  # Interactive answers: canto-ui blocks in desktop-app replies
        self.custom_tools_note = ""  # which custom tools are on right now (set by core/creator.py)
        self._skill_categories: list[str] | None = None
        self._turn_memory = ""        # memory hits for the current request (turn context)
        self._turn_uploads: list = []  # files uploaded in this chat (turn context)
        self.turn_budget = None       # (round, checkpoint, ceiling) set by the orchestrator's tool loop
        self._no_cache: set[str] = set()   # models whose provider rejected cache_control
        self._no_usage: set[str] = set()   # models whose provider rejected stream_options
        self._update_system_prompt()
        log.info("[bold green]Brain initialized[/bold green] - Orchestrator: %s", self.orchestrator_model)

    def _update_system_prompt(self, user_query: str = "", uploaded_files: list = None, force: bool = False):
        """Rebuild the system prompt (throttled to once per 30 s unless force).

        The system prompt is kept STABLE so providers can reuse their prompt
        cache: nothing in it changes from turn to turn. The time, memory that
        matches the request, uploaded files, the open task and the turn budget
        travel in a turn-context block at the end of each request instead
        (_turn_context, core/llm_request.py). `user_query` and `uploaded_files`
        are kept for callers; they now feed the turn context."""
        if user_query:
            self._set_turn_memory(user_query)
        if uploaded_files is not None:
            self._turn_uploads = list(uploaded_files)
        import time as _time
        now = _time.monotonic()
        try:   # switching business in the top bar must reach the very next reply
            from core import business_context as _bc
            if getattr(self, "_biz_ctx_version", None) != _bc.version():
                self._biz_ctx_version = _bc.version()
                force = True
        except Exception:
            _bc = None
        if not force and self.conversation_history and (now - self._last_system_prompt_update) < 30:
            return  # Skip rebuild — prompt is fresh enough
        self._last_system_prompt_update = now
        biz_block = _bc.prompt_block() if _bc else ""
        try:
            from core import wallet as _wallet
            wallet_note = _wallet.agent_note()
            if wallet_note:
                biz_block = (biz_block + "\n\n" if biz_block else "") + wallet_note
        except Exception:
            pass

        import getpass
        username = getpass.getuser()
        home = os.path.expanduser("~")
        cwd = os.getcwd()
        from core.llm_request import CONTEXT_RULE

        # The user's name comes from their profile / CantoWork account — the
        # Windows login name ("User: savin") used to sit here unlabelled and
        # models greeted people by their PC account instead of their name.
        person = ""
        try:
            mgr = getattr(self.memory, "manager", None)
            person = ((getattr(mgr, "semantic_data", {}) or {}).get("profile", {}) or {}).get("name", "") if mgr else ""
            if not person:
                from core.auth import auth_manager
                person = auth_manager.current_user or ""
        except Exception:
            person = ""
        from core.permissions import UNTRUSTED_RULE
        full_context = (
            f"{config.CANTOWORK_SYSTEM_PROMPT}\n\n"
            f"{UNTRUSTED_RULE}\n\n"
            f"--- SYSTEM ENVIRONMENT ---\n"
            + (f"The user's name: {person} (call them this)\n" if person and person.lower() != "guest" else "")
            + f"Windows account (for file paths only, not their name): {username}\n"
            f"Home: {home}\n"
            f"CWD: {cwd}\n"
            f"{CONTEXT_RULE}"
            f"--- WEB SEARCH PREFERENCE ---\n"
            f"Use 'default_web_search' for all general information gathering and fact-checking as it is much faster.\n"
            f"For DEEP RESEARCH: FIRST judge whether the task truly needs thorough multi-source research — polished reports, market/competitor analysis, technical deep-dives. ONLY then use default_web_search with action='research' (Exa-powered, returns full page content). For quick facts and simple lookups ALWAYS use plain action='search' — never waste the deep research path on them.\n"
            f"To READ a page you found, use default_web_search action='visit' with its URL — never open a browser just to read. "
            f"To DO something on a website or in an app — open it, search on a site (YouTube, Amazon…), click, play a video or song, fill in a form, log in — call 'control_computer' ONCE with the user's whole goal as its task. It works in the user's OWN browser and apps that are already open on their screen (fast, it finishes every step, skips ads, asks before sending/paying). Don't ask the user to connect a plugin for that: plugins are for working inside their accounts through an API (read/send email, calendar events…), not for using a website on screen.\n"
            f"--- WEBCAM & VISION PREFERENCE ---\n"
            f"If the user asks you to look at something, see their environment, check a physical object in their room, or help them with something in front of their webcam, use the 'use_webcam' tool. Do NOT ask for permission before using 'use_webcam' since it is a read-only vision tool.\n"
            f"--- ASKING THE USER ---\n"
            f"When you need a decision, a preference, missing details or a go-ahead before continuing, call 'ask_user'. "
            f"The user sees a card with clickable answers and your work pauses until they reply. Give 2-4 concrete options "
            f"(recommended one first, its label ending in '(Recommended)'), set multi_select when several can apply, and keep "
            f"allow_other on for a typed answer. Never ask 'should I proceed?' or list choices in plain text in the app — use "
            f"ask_user. Don't ask about things you can look up or decide sensibly yourself.\n"
            f"--- LONG TASKS ---\n"
            f"Big jobs can run for a long time: keep going step by step until the task is fully done instead of stopping "
            f"halfway to report. Start slow commands with run_command background=true and check them with manage_process; "
            f"commands still running at their timeout keep running in the background.\n"
            f"--- DELIVERING WORK ---\n"
            f"Hand over only finished work, in one final answer. Make exactly what was asked (one PDF with six pages "
            f"means ONE generate_document call with six page blocks, not six files). Before answering, check the "
            f"result (page count, the preview image via image_helper) and fix problems yourself. In the final answer "
            f"name the finished file(s) by full path and nothing else as a deliverable — drafts and intermediate "
            f"images stay out of it. Technical choices (tools, models, libraries, formats) are yours to make.\n"
            f"{biz_block}"
            f"{self._skill_library_prompt()}"
            f"{self.extra_prompt}"
            f"{self._creator_prompt()}"
            f"{self._interactive_prompt()}"
            f"\n--- MEMORY DIRECTIVE ---\n"
            f"You have a persistent memory system. Use 'remember_fact' to save important user details PROACTIVELY during conversations.\n"
            f"Save facts when the user mentions: their name, job, projects, preferences, schedule, tools they use, goals, or any personal detail.\n"
            f"Do NOT ask 'should I remember this?' — just save it silently alongside your response.\n"
            f"When saving routines with 'remember_routine', ALWAYS use kind='open_app' for steps that launch desktop apps.\n"
            f"Use 'search_memory' when the user references something from the past that is not in the context below (a person, project, preference, or event) — it also searches their meetings, emails, leads, notebooks, Business Builder records and chosen folders. For time words ('last week', 'yesterday') pass since/until. Say which source and date each point comes from, and say plainly when nothing was found. Set deep=true only when a simple lookup was not enough.\n"
            f"Use 'search_past_chats' when the user refers to an earlier conversation or something they said in another chat, including chats imported from ChatGPT, Claude or Codex. Link the chat you found it in.\n"
            f"Whenever the user expresses a FUTURE OBLIGATION ('remind me to...', 'when X happens, do Y', 'every morning...', 'don't let me forget...'), call 'commit_future_action' to store it as a commitment so you act when the time/condition is met. Use 'set_reminder' only for a simple one-off toast notification.\n"
            f"Memory that matches the current request (profile, facts, past episodes) is in the turn context.\n"
            f"--- END CONTEXT ---\n"
        )

        if not self.conversation_history:
            self.conversation_history.append({"role": "system", "content": full_context})
        elif self.conversation_history[0].get("content") != full_context:
            # only a real change replaces it, so the cached prefix survives rebuilds
            self.conversation_history[0] = {"role": "system", "content": full_context}

    # ── turn context (changes every turn / step; never in the system prompt) ──
    def _set_turn_memory(self, query: str):
        try:
            self._turn_memory = self.memory.get_summary(query) or ""   # semantic search over the memory graph
        except Exception as e:
            log.debug("memory summary unavailable: %s", e)
            self._turn_memory = ""

    def _turn_context(self) -> str:
        """The <turn-context> block appended to the newest message of a request."""
        import datetime
        from core.llm_request import context_block, budget_line
        lines = [f"Current time: {datetime.datetime.now().strftime('%A %d %B %Y, %H:%M')} (local)"]
        uploads = getattr(self, "_turn_uploads", None) or []
        if uploads:
            files = "\n".join(f"- {f.get('name', '')}: {f.get('path', '')} ({f.get('type', '')})" for f in uploads[-20:])
            lines.append("Files the user uploaded (you have full access; use these paths directly, never ask for "
                         "them; 'this file' / 'the image' means the matching one):\n" + files)
        mem = (getattr(self, "_turn_memory", "") or "").strip()
        if mem:
            lines.append("Memory and personalization for this request:\n" + mem)
        pin = self._pinned_text()
        if pin:
            lines.append(pin)
        tb = getattr(self, "turn_budget", None)
        if tb:
            lines.append(budget_line(*tb))
        return context_block(lines)

    def system_prompt_with_context(self) -> str:
        """System prompt + current turn context as one text (voice sessions
        that take a single instruction string)."""
        self._update_system_prompt(force=True)
        base = self.conversation_history[0]["content"] if self.conversation_history else ""
        return f"{base}\n\n{self._turn_context()}"

    def _pinned_text(self) -> str:
        fn = getattr(self, "pinned_fn", None)
        if not fn:
            return ""
        try:
            return fn() or ""
        except Exception:
            return ""

    def _creator_prompt(self) -> str:
        out = self.custom_tools_note
        if self.creator_mode:
            try:
                from core.creator import TOOL_GUIDE
                out += TOOL_GUIDE
            except Exception:
                pass
        return out

    def _interactive_prompt(self) -> str:
        if not self.interactive_ui:
            return ""
        try:
            from core.canto_ui import GUIDE
            return GUIDE
        except Exception:
            return ""

    def set_interactive_ui(self, on: bool):
        """Interactive answers on/off (app chats only); rebuild the prompt when it changes."""
        on = bool(on)
        if on != self.interactive_ui:
            self.interactive_ui = on
            self._update_system_prompt(force=True)

    def set_creator_mode(self, on: bool):
        """Switch Creator mode; rebuild the system prompt right away when it changes."""
        on = bool(on)
        if on != self.creator_mode:
            self.creator_mode = on
            self._update_system_prompt(force=True)

    def _skill_library_prompt(self) -> str:
        # The prompt used to list only category names, so a model had to call
        # list_skills just to learn a skill existed — most never did, and new
        # or installed skills weren't seen until a restart. Now every skill's
        # name and one-line description is in the prompt (re-scanned each
        # rebuild), which is what models need to pick the right one.
        try:
            from core.turn_router import _skills
            items = sorted(_skills(), key=lambda s: (s.get("category", ""), s["name"]))
        except Exception:
            items = []
        if not items:
            return ""
        lines = []
        for s in items[:80]:
            desc = " ".join(str(s.get("description", "")).split())
            lines.append(f"- {s['name']}: {desc[:140]}")
        more = f"\n(+{len(items) - 80} more: list_skills)" if len(items) > 80 else ""
        return (
            "--- SKILL LIBRARY ---\n"
            "Step-by-step playbooks for specialised tasks. When the task matches one below, call "
            "load_skill with its name BEFORE starting and follow it (only the matching one; skip "
            "skills for quick questions). After working out a reusable multi-step workflow, save it "
            "with save_skill. save_skill action='install' adds a skill from a public GitHub URL after a safety check (the Skills page has Import from GitHub too).\n"
            + "\n".join(lines) + more + "\n"
        )

    def set_tool_definitions(self, tools: list[dict]):
        """Register the available tools."""
        internal_tools = [
            {
                "type": "function",
                "function": {
                    "name": "remember_fact",
                    "description": "Store a permanent fact about the user in CantoWork's memory. PROACTIVELY call this whenever the user reveals personal information, preferences, habits, goals, projects, relationships, work details, or any important context. Examples: their job title, favorite tools, timezone, project names, coding languages, music preferences, daily schedule, or any detail that would help personalize future interactions. Do NOT wait for the user to ask you to remember — save it automatically.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "fact": {"type": "string", "description": "The fact to remember."}
                        },
                        "required": ["fact"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "remember_routine",
                    "description": "Store a user-taught recurring workflow or setup routine. Use only when the user explicitly describes a routine or repeated behavior.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "trigger": {"type": "string", "description": "When to suggest it, e.g. startup, morning_startup, coding_startup."},
                            "description": {"type": "string"},
                            "user_goal": {"type": "string"},
                            "steps": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "kind": {"type": "string", "description": "The type of action. ALWAYS use 'open_app' when the step involves launching or opening a desktop application. Other valid values: 'search_web', 'coach_tip'."},
                                        "app_name": {"type": "string", "description": "For open_app."},
                                        "url": {"type": "string", "description": "For open_url."},
                                        "query": {"type": "string", "description": "For search_web."},
                                        "message": {"type": "string", "description": "For coach_tip."},
                                        "requires_confirmation": {"type": "boolean", "description": "Set to true for sensitive actions."}
                                    },
                                    "required": ["kind"]
                                },
                                "description": "Safe executable steps."
                            }
                        },
                        "required": ["name", "description"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "search_memory",
                    "description": "Search CantoWork's memory: remembered facts about the user PLUS their library — meeting transcripts and notes, emails, Prospector leads (companies, contacts, our emails and their replies), Notebook sources and notes, Business Builder records (plan, marketing results, research, revenue, website), and files in folders they chose. Use whenever the user refers to something from the past that isn't in the current context (\"what did the supplier promise last week?\", \"when did Acme reply?\", \"what was decided in Monday's call?\"). Answer from the results and say which source and date each point comes from.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string", "description": "What to look for, phrased as a natural question or topic. Include names, companies and key words."},
                            "deep": {"type": "boolean", "description": "true = wider search (use only if a normal search wasn't enough). Default false."},
                            "sources": {"type": "array", "items": {"type": "string", "enum": ["meeting", "email", "canto_email", "lead", "notebook", "note", "file", "business"]},
                                        "description": "Only search these kinds of library entries. Leave out to search everything."},
                            "since": {"type": "string", "description": "Only entries from this date on: an ISO date (2026-11-30) or 'today', 'yesterday', 'this week', 'last week', 'this month', 'last month', 'last N days'."},
                            "until": {"type": "string", "description": "Only entries up to this date (same forms as since)."}
                        },
                        "required": ["query"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "set_user_name",
                    "description": "Update the user's name in CantoWork's memory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "description": "The new name to call the user."}
                        },
                        "required": ["name"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "commit_future_action",
                    "description": (
                        "Commit CantoWork to perform an action when a specific future TIME or CONDITION is met. "
                        "USE THIS whenever the user expresses any future obligation: 'remind me to X at 5pm', "
                        "'when the file download finishes, tell me', 'every morning check X', 'don't let me forget...', "
                        "'alert me when BTC drops below 60k'. Unlike set_reminder (simple toast), commitments can be "
                        "condition-based or recurring, and CantoWork will actually perform the action when triggered. "
                        "Also use action='list' to show tracked commitments and action='cancel' to remove one."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "action": {"type": "string", "enum": ["create", "list", "cancel"], "description": "create (default), list tracked commitments, or cancel one."},
                            "commitment_id": {"type": "string", "description": "For cancel: the id (or part of the action text) of the commitment to cancel."},
                            "task": {"type": "string", "description": "What CantoWork must do or say when the trigger is met. Self-contained instruction."},
                            "trigger_type": {"type": "string", "enum": ["time", "condition", "cron"], "description": "time = one moment, condition = when something becomes true, cron = recurring schedule."},
                            "at": {"type": "string", "description": "For time triggers: ISO datetime, e.g. 2026-08-22T17:00:00. Compute it from the current date/time given in context."},
                            "kind": {"type": "string", "enum": ["notify", "task"], "description": "notify = just alert the user (default); task = CantoWork executes real work through its skills."},
                            "frequency": {"type": "string", "enum": ["daily", "weekdays", "weekly", "hourly", "interval", "monthly"], "description": "For cron triggers."},
                            "at_time": {"type": "string", "description": "For cron triggers: HH:MM in 24h."},
                            "weekday": {"type": "integer", "description": "For weekly cron: 0=Monday … 6=Sunday."},
                            "interval_minutes": {"type": "integer", "description": "For interval cron: minutes between runs."},
                            "checker": {"type": "string", "enum": ["file_exists", "process_running", "battery_below", "url_contains", "price_below", "price_above", "time_window", "semantic"], "description": "For condition triggers: which free checker evaluates the condition. Use 'semantic' only when no specific checker fits."},
                            "path": {"type": "string", "description": "file_exists: path to watch."},
                            "process_name": {"type": "string", "description": "process_running: executable name to wait for, e.g. chrome.exe."},
                            "percent": {"type": "number", "description": "battery_below: battery percentage threshold."},
                            "url": {"type": "string", "description": "url_contains: page to poll."},
                            "text": {"type": "string", "description": "url_contains: text to wait for on the page."},
                            "symbol": {"type": "string", "description": "price_below/price_above: crypto symbol, e.g. BTC."},
                            "currency": {"type": "string", "description": "price_below/price_above: quote currency, e.g. USD."},
                            "price": {"type": "number", "description": "price_below/price_above: threshold price."},
                            "condition": {"type": "string", "description": "Plain-English description of the condition (required for semantic, helpful for all)."}
                        },
                        "required": ["task"]
                    }
                }
            }
        ]
        self.tool_definitions = tools + internal_tools

    # ── deferred tools (core/tool_search.py) ───────────────────────────
    def _used_tool_names(self) -> set[str]:
        used = set()
        for m in self.conversation_history:
            for tc in m.get("tool_calls") or []:
                n = (tc.get("function") or {}).get("name") or tc.get("name")
                if n:
                    used.add(n)
        return used

    def _tool_split(self) -> tuple[list[dict], list[dict]]:
        hidden = set(getattr(self, "hidden_tools", None) or ())
        # sleep / notify_user exist only while a Persistent turn runs (core/persistent.py)
        persistent_on = bool(getattr(self, "persistent_on", False))
        try:
            from core.persistent import TOOLS as _ptools
        except Exception:
            _ptools = ()
        if not persistent_on:
            hidden |= set(_ptools)
        base = [t for t in self.tool_definitions if t["function"]["name"] not in hidden] if hidden \
            else self.tool_definitions
        try:
            from core import tool_search
            return tool_search.split(base, set(self.loaded_tools) | self._used_tool_names()
                                     | (set(_ptools) if persistent_on else set()))
        except Exception as e:
            log.debug("tool search split failed: %s", e)
            return base, []

    def request_tools(self) -> list[dict]:
        """The tool list for a request: everyday tools, loaded ones, and
        find_tools naming the rest."""
        sent, deferred = self._tool_split()
        if not deferred:
            return sent
        from core import tool_search
        return sent + [tool_search.find_tools_def(deferred)]

    def deferred_tools(self) -> list[dict]:
        return self._tool_split()[1]

    def load_tools(self, names) -> list[str]:
        """Make deferred tools callable for the rest of the chat."""
        from core import tool_search
        known = {t["function"]["name"] for t in self.tool_definitions}
        added = []
        for n in names or []:
            if n in known and n not in self.loaded_tools:
                self.loaded_tools.append(n)
                added.append(n)
        self.loaded_tools = self.loaded_tools[-tool_search.MAX_LOADED:]
        return added

    def reset_conversation(self):
        self.loaded_tools = []
        self.conversation_history = []
        self._update_system_prompt()

    def set_model(self, model_name: str):
        """Switch the active LLM model."""
        if model_name in getattr(config, "RETIRED_MODELS", set()):
            log.warning("Model '%s' is retired — keeping %s.", model_name, self.model)
            return
        self.model = model_name
        self.orchestrator_model = model_name
        self.architect_model = model_name
        log.info(f"Brain model switched to: {model_name}")

    def _ensure_openrouter_client(self):
        """(Re)build the OpenRouter client when the saved key changes so
        credentials saved mid-session take effect without a restart."""
        import os as _os
        live_key = (_os.environ.get("OPENROUTER_API_KEY", "")
                    or getattr(config, "OPENROUTER_API_KEY", "") or "").strip()
        if live_key and live_key != self._openrouter_key:
            self.client = AsyncOpenAI(
                base_url=config.OPENROUTER_BASE_URL,
                api_key=live_key,
                timeout=120.0,
                max_retries=0,   # the fallback chain + hedging retry faster than the SDK
            )
            self._openrouter_key = live_key
            self.orchestrator = self.client
            self.architect = self.client
            log.info("OpenRouter client (re)built with current API key.")

    def _get_client_and_model(self, model_name=None):
        self._ensure_openrouter_client()
        target_model = model_name or self.model
        if target_model == getattr(config, "AUTO_MODEL_ID", "auto"):
            # Auto: OpenRouter's router picks the model per request (config.AUTO_MODEL_ROUTE)
            return self.client, getattr(config, "AUTO_MODEL_ROUTE", "typesafe/jev-router")
        # "groq:<model>" pins a model to Groq even when another provider
        # serves the same name (e.g. groq:openai/gpt-oss-20b)
        if target_model.startswith("groq:"):
            key = (os.environ.get("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "") or "").strip()
            cache_key = ("groq", config.GROQ_BASE_URL, key)
            if cache_key not in self._provider_clients:
                self._provider_clients[cache_key] = AsyncOpenAI(base_url=config.GROQ_BASE_URL,
                                                                api_key=key or "missing-key", timeout=60.0,
                                                                max_retries=0)
            return self._provider_clients[cache_key], target_model[5:]
        try:
            from utils.providers import resolve_client_config
            resolved = resolve_client_config(target_model)
        except Exception:
            resolved = None
        if resolved:
            base_url, api_key, provider_id = resolved
            cache_key = (provider_id, base_url, api_key)
            if cache_key not in self._provider_clients:
                self._provider_clients[cache_key] = AsyncOpenAI(
                    base_url=base_url,
                    api_key=api_key or "missing-key",
                    timeout=120.0,
                    max_retries=0,   # the fallback chain + hedging retry faster than the SDK
                )
            return self._provider_clients[cache_key], target_model

        if target_model in config.BLUESMINDS_MODELS:
            if not hasattr(self, "_bluesminds_client") or not self._bluesminds_client:
                self._bluesminds_client = AsyncOpenAI(
                    base_url=config.BLUESMINDS_BASE_URL,
                    api_key=config.BLUESMINDS_API_KEY,
                    timeout=120.0,
                    max_retries=0,   # the fallback chain + hedging retry faster than the SDK
                )
            return self._bluesminds_client, target_model

        if target_model.startswith("gemini"):
            if config.GOOGLE_GEMINI_API_KEY:
                if not hasattr(self, "_gemini_openai_client") or not self._gemini_openai_client:
                    self._gemini_openai_client = AsyncOpenAI(
                        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                        api_key=config.GOOGLE_GEMINI_API_KEY,
                        timeout=120.0,
                        max_retries=0,   # the fallback chain + hedging retry faster than the SDK
                    )
                return self._gemini_openai_client, target_model
            else:
                log.warning("GOOGLE_GEMINI_API_KEY not found. Falling back to OpenRouter client.")
        return self.client, target_model

    # ── per-turn model choice (voice replies, attached images) ──────────
    def begin_turn(self, model: str | None = None):
        """Use `model` first for this turn only, without changing the
        user's chosen model."""
        self._turn_model = model or None

    def end_turn(self):
        """Drop the per-turn model and shrink image parts in the history to
        short text notes, so later text-only models never choke on them."""
        self._turn_model = None
        self._thinking_cb = None
        self.turn_budget = None
        for m in self.conversation_history:
            c = m.get("content")
            if isinstance(c, list):
                texts = [p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text"]
                n = sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url")
                m["content"] = "\n".join(t for t in texts if t) + (f"\n[{n} image(s) were attached here]" if n else "")

    def _candidate_models(self) -> list[str]:
        """Active model first, then the self-healing fallback chain (deduped)."""
        retired = getattr(config, "RETIRED_MODELS", set())
        chain = [self.model] if self.model not in retired else []
        turn_model = getattr(self, "_turn_model", None)
        if turn_model:
            chain = [turn_model] + [m for m in chain if m != turn_model]
        for m in getattr(config, "MODEL_FALLBACK_CHAIN", []):
            if m not in chain:
                chain.append(m)
        # Hard-failed models (no credits, removed upstream) sit out a while —
        # unless that would leave nothing to try.
        now = time.time()
        alive = [m for m in chain if self._dead_until.get(m, 0) < now] or chain
        if turn_model and self._dead_until.get(turn_model, 0) >= now and len(chain) > 1:
            alive = [m for m in alive if m != turn_model] or alive
        # "openrouter/free" means "pick for me", so in that mode the model
        # that has actually been answering fastest goes first (the router
        # itself was slow on most turns when measured). A model the user
        # chose by name always stays first.
        if not turn_model and self.model == AUTO_MODEL and alive and alive[0] == AUTO_MODEL:
            known = [m for m in alive[:5] if m in self._first_token_secs]
            if known:
                fastest = min(known, key=self._first_token_secs.get)
                router = self._first_token_secs.get(AUTO_MODEL, 0.0)
                if fastest != AUTO_MODEL and router - self._first_token_secs[fastest] > 1.5:
                    alive = [fastest] + [m for m in alive if m != fastest]
        return alive

    def _record_speeds(self, started: dict, winner: str | None, errors: dict):
        """Keep a running first-token time per model. A model still waiting
        when another won is recorded as at least that slow."""
        now = time.monotonic()
        for m, t0 in started.items():
            if m in errors:
                continue
            took = now - t0
            old = self._first_token_secs.get(m)
            if m == winner:
                self._first_token_secs[m] = took if old is None else 0.6 * old + 0.4 * took
            elif old is None or took > old:
                self._first_token_secs[m] = took if old is None else 0.6 * old + 0.4 * took

    def _note_model_error(self, model: str, e: Exception):
        if _is_hard_failure(e):
            self._dead_until[model] = time.time() + DEAD_MODEL_SECS

    def _hedge_after(self) -> float:
        return HEDGE_AFTER_SECS.get(getattr(self, "effort", DEFAULT_EFFORT), 4.5)

    @staticmethod
    def _is_own_provider_model(model: str) -> bool:
        """A model from a provider the user added themselves (Settings →
        Providers, e.g. a paid gateway). Those are never raced against free
        models on a timer: a slow-but-thinking paid model must not be beaten
        by a free one that then answers under its name."""
        try:
            from utils.providers import get_all_providers
            return any(str(p.get("id", "")).startswith("custom_") and model in (p.get("enabled_models") or [])
                       for p in get_all_providers())
        except Exception:
            return False

    def _hedge_for(self, lead: str, secs: float):
        return None if self._is_own_provider_model(lead) else secs

    async def _open_stream(self, candidate: str, messages: list):
        """Open a streaming completion and wait for its first real output
        (text or a tool call). Returns (stream, iterator, buffered_chunks).
        Used as the opener for hedged_race, so it cleans up when cancelled.
        A reply that spent its whole budget thinking is retried once on the
        same model with much more room."""
        try:
            return await self._open_stream_once(candidate, messages, 2048)
        except OutOfTokens:
            log.info("%s used its whole budget thinking — retrying with %d tokens.", candidate, OUT_OF_TOKENS_RETRY)
            return await self._open_stream_once(candidate, messages, OUT_OF_TOKENS_RETRY)

    async def _open_stream_once(self, candidate: str, messages: list, max_tokens: int):
        stream = await self._create_completion(candidate, messages, stream=True, use_tools=True,
                                               max_tokens=max_tokens)
        it = stream.__aiter__()
        buffered = []
        finish = None
        try:
            while True:
                try:
                    chunk = await it.__anext__()
                except StopAsyncIteration:
                    if finish == "length" and max_tokens < OUT_OF_TOKENS_RETRY:
                        raise OutOfTokens("the model used its whole token budget thinking")
                    raise RuntimeError("empty response from model")
                buffered.append(chunk)
                if chunk.choices:
                    finish = chunk.choices[0].finish_reason or finish
                    d = chunk.choices[0].delta
                    if d is not None and (d.content or d.tool_calls):
                        return stream, it, buffered
        except BaseException:
            try:
                await stream.close()
            except Exception:
                pass
            raise

    @staticmethod
    async def _close_opened(result):
        try:
            await result[0].close()
        except Exception:
            pass

    def _sanitize_history(self):
        """Repair conversation history so every request is provider-valid.

        Providers return 400s for orphan 'tool' messages or assistant
        tool_calls whose results never arrived (which happens after a
        mid-loop error or history trim). Drop those incomplete blocks.
        """
        msgs = self.conversation_history
        if not msgs:
            return
        cleaned = []
        pending_block = []
        pending_ids = set()

        def flush():
            nonlocal pending_block, pending_ids
            if pending_block and not pending_ids:
                cleaned.extend(pending_block)
            elif pending_block:
                log.warning("Dropped incomplete tool-call block (%d msgs) from history.", len(pending_block))
            pending_block = []
            pending_ids = set()

        for msg in msgs:
            role = msg.get("role")
            if role == "assistant" and msg.get("tool_calls"):
                flush()
                pending_block.append(msg)
                pending_ids = {tc.get("id") for tc in msg["tool_calls"]}
            elif role == "tool":
                if msg.get("tool_call_id") in pending_ids:
                    pending_block.append(msg)
                    pending_ids.discard(msg.get("tool_call_id"))
                # orphan tool messages are silently dropped
            else:
                flush()
                cleaned.append(msg)
        flush()
        self.conversation_history = cleaned

    async def _create_completion(self, model_name: str, messages: list, stream: bool,
                                 use_tools: bool, max_tokens: int = 2048, temperature: float = 0.5):
        """Fire one chat completion with per-provider quirks handled."""
        client, api_model = self._get_client_and_model(model_name)
        from core import llm_request
        # Requests built on the chat history get the turn context (time, memory
        # hits, the open task's objective + progress, turn budget) appended to
        # a copy of their last message, so the system prompt and history stay
        # a stable, cacheable prefix. The task journal used to be pasted into
        # the system prompt here, which changed it on every step.
        on_history = bool(messages) and bool(self.conversation_history) and messages[0] is self.conversation_history[0]
        context = self._turn_context() if on_history else ""
        cache = (on_history and llm_request.wants_cache_control(api_model)
                 and model_name not in self._no_cache and getattr(config, "PROMPT_CACHING", True))
        on_openrouter = "openrouter" in str(getattr(client, "base_url", ""))
        want_usage = stream and model_name not in self._no_usage

        def base_kwargs(with_cache: bool, with_usage: bool) -> dict:
            kw = {
                "model": api_model,
                "messages": llm_request.build(messages, context, cache=with_cache),
                "max_tokens": max_tokens,
                "temperature": temperature,
            }
            if stream:
                kw["stream"] = True
                if with_usage:
                    kw["stream_options"] = {"include_usage": True}
            else:
                # A whole long reply can take minutes on a slow free model; the
                # client's default would cut it off around two.
                kw["timeout"] = float(getattr(config, "LONG_REPLY_TIMEOUT", 480))
            if on_openrouter:
                kw["extra_body"] = {"usage": {"include": True}}   # OpenRouter reports the real cost
            if use_tools and self.tool_definitions and model_name not in GEMMA_MODELS:
                kw["tools"] = self.request_tools()
                # The BluesMinds gateway rejects explicit tool_choice
                if model_name not in config.BLUESMINDS_MODELS:
                    kw["tool_choice"] = "auto"
            return kw

        def merged(kw: dict, extra: dict) -> dict:
            out = {**kw, **extra}
            if "extra_body" in kw and "extra_body" in extra:
                out["extra_body"] = {**kw["extra_body"], **extra["extra_body"]}
            return out

        extra = self._effort_kwargs(client, model_name, api_model, max_tokens)
        kwargs = base_kwargs(cache, want_usage)
        try:
            response = await client.chat.completions.create(**merged(kwargs, extra))
        except Exception as e:
            # A provider that doesn't know one of the optional fields answers
            # 400/422. Drop the newest ones first (cache_control, usage in the
            # stream), then the effort params; remember what each model refused.
            if getattr(e, "status_code", None) not in (400, 422):
                raise
            if cache or want_usage:
                log.info("%s rejected cache/usage fields (%s) — sending without them.", model_name, str(e)[:120])
                if cache:
                    self._no_cache.add(model_name)
                if want_usage:
                    self._no_usage.add(model_name)
                kwargs = base_kwargs(False, False)
                try:
                    response = await client.chat.completions.create(**merged(kwargs, extra))
                except Exception as e2:
                    if getattr(e2, "status_code", None) not in (400, 422) or not extra:
                        raise
                    log.info("Effort params rejected by %s (%s) — sending without them.", model_name, str(e2)[:120])
                    self._no_effort.add(model_name)
                    response = await client.chat.completions.create(**kwargs)
            elif extra:
                # a provider that doesn't know reasoning_effort / the bigger cap
                log.info("Effort params rejected by %s (%s) — sending without them.", model_name, str(e)[:120])
                self._no_effort.add(model_name)
                response = await client.chat.completions.create(**kwargs)
            else:
                raise
        if not stream:
            try:
                from core import usage as _usage
                _usage.record(model_name, getattr(response, "usage", None),
                              purpose="chat" if on_history else "helper")
            except Exception:
                pass
        return response

    def _effort_kwargs(self, client, model_name: str, api_model: str, max_tokens: int) -> dict:
        """Extra request fields for the chosen effort (empty = defaults)."""
        lvl = EFFORT_LEVELS.get(getattr(self, "effort", DEFAULT_EFFORT)) or EFFORT_LEVELS[DEFAULT_EFFORT]
        if lvl.get("api") is None:
            if model_name == getattr(config, "AUTO_MODEL_ID", "auto"):
                return {"max_tokens": lvl["max_tokens"]} if max_tokens == 2048 else {}   # the router decides
            lvl = EFFORT_LEVELS["medium"]
        if model_name in self._no_effort:
            return {}
        extra: dict = {}
        if max_tokens == 2048 and lvl["max_tokens"] != 2048:   # 2048 = "the normal answer budget"
            extra["max_tokens"] = lvl["max_tokens"]
        name = api_model.lower()
        if "openrouter" in str(getattr(client, "base_url", "")):
            # OpenRouter maps this onto every reasoning model and ignores it elsewhere
            extra["extra_body"] = {"reasoning": {"effort": lvl["api"]}}
        elif any(h in name for h in _REASONING_HINTS):
            extra["reasoning_effort"] = lvl["api"]
        return extra

    async def _completion_with_fallback(self, messages: list, use_tools: bool = True,
                                        max_tokens: int = 2048, temperature: float = 0.5):
        """Non-streaming completion that walks the fallback chain on any failure.

        If a fallback model succeeds, it becomes the active brain model so the
        rest of the project doesn't keep hitting the broken one.
        """
        from utils.hedge import hedged_race, AllCandidatesFailed

        async def opener(candidate):
            budget = max_tokens
            while True:
                response = await self._create_completion(
                    candidate, messages, stream=False,
                    use_tools=use_tools, max_tokens=budget, temperature=temperature
                )
                choice = response.choices[0]
                message = choice.message
                if (message.content or "").strip() and not message.tool_calls and choice.finish_reason == "length":
                    # cut off mid-answer: carry on instead of handing over half a reply
                    message.content = await self._finish_cut_reply(candidate, messages, message.content)
                    return message
                if (message.content or "").strip() or message.tool_calls:
                    return message
                # thought until the budget ran out: same model, more room
                if choice.finish_reason == "length" and budget < OUT_OF_TOKENS_RETRY:
                    log.info("%s used its whole budget thinking — retrying with %d tokens.",
                             candidate, OUT_OF_TOKENS_RETRY)
                    budget = OUT_OF_TOKENS_RETRY
                    continue
                raise RuntimeError("empty response from model")

        attempt = 0
        while True:
            try:
                cands = self._candidate_models()
                candidate, message, errors = await hedged_race(
                    cands, opener, self._hedge_for(cands[0], HEDGE_AFTER_FULL_SECS) if cands else None,
                    on_error=self._note_model_error)
            except AllCandidatesFailed as e:
                if not await self._wait_for_models(attempt, e.last):
                    raise e.last or e
                attempt += 1
                continue
            # Only re-point the brain when the chosen model actually broke —
            # a hedge that merely beat a slow model shouldn't override the user's pick.
            if self.model in errors and candidate not in (self.model, getattr(self, "_turn_model", None)):
                # for the rest of this turn only: the user's pick stays their pick (a broken model is
                # skipped for a while by the dead-model cooldown, then tried again)
                log.warning("[bold yellow]BRAIN FALLBACK ENGAGED:[/bold yellow] using '%s' for this turn", candidate)
                self._turn_model = candidate
            return message

    async def _wait_for_models(self, attempt: int, err: Exception | None) -> bool:
        """Every model failed. When that's passing (rate limits, quota, an
        outage) and the user is watching a chat turn, wait it out with a
        countdown step in the chat and return True to try again; long tasks
        then survive API limits instead of failing. Stop ends the wait."""
        from core.engine import resilience
        from core import activity
        turn = activity.current()
        if turn is None or not turn.chat_id or resilience.classify(err) == "fatal":
            return False
        started = getattr(turn, "_model_wait_since", None) or time.time()
        turn._model_wait_since = started
        if time.time() - started > float(getattr(config, "MODEL_WAIT_HOURS", 48)) * 3600:
            return False
        delay = resilience.backoff(attempt, err)
        reason = resilience.short_reason(err)
        until = time.time() + delay
        step = turn.add({"kind": "tool", "icon": "clock", "status": "running", "wait_until": until,
                         "label": f"{reason} — waiting it out",
                         "detail": f"Trying again in {int(delay)}s. Your task is kept; you can leave it running."})

        def tick(left: float):
            m, s = divmod(int(left), 60)
            turn.update(step["id"], detail=f"Trying again in {m}m {s:02d}s" if m else f"Trying again in {s}s")

        try:
            await resilience.wait_out(delay, key=f"cw:{turn.chat_id}", on_tick=tick, tick=10)
        finally:
            turn.update(step["id"], status="done", label="Waited for the models to be available again", detail="")
        return True


    async def think(self, user_message: str, thinking_callback=None, is_screen_share: bool = False,
                    uploaded_files: list = None, images: list = None) -> dict:
        """Main thinking loop — simplified single-client approach."""
        log.info("[bold cyan]Brain thinking...[/bold cyan]")
        try:
            self.memory.log_interaction(user_message)  # behavior-pattern learning
        except Exception:
            pass
        self._update_system_prompt(user_message, uploaded_files)
        
        async def _run_vision():
            if not is_screen_share: return None
            try:
                from utils.vision import vision_service
                return await vision_service.capture_and_analyze("Screenshare", f"The user asks: '{user_message}'. Detail the screen content related to this. Be concise.")
            except Exception as e:
                log.error(f"Concurrent screen share analysis failed: {e}")
                return None

        if thinking_callback:
            await thinking_callback("Analyzing screen..." if is_screen_share else "Processing query...")

        vision_data = await _run_vision()

        final_message = user_message
        if vision_data and vision_data.get("analysis"):
            final_message += f"\n\n[Live Screen Analysis]: {vision_data['analysis']}"

        # Attached images go to the model as image parts. If the chosen model
        # can't see images, a vision-capable one handles this turn; if none
        # answers, a fast vision model describes them as text instead.
        image_parts = []
        for im in images or []:
            if im.get("data_url"):
                image_parts.append({"type": "image_url", "image_url": {"url": im["data_url"]}})
        if image_parts:
            self.conversation_history.append({"role": "user", "content": [{"type": "text", "text": final_message}] + image_parts})
        else:
            self.conversation_history.append({"role": "user", "content": final_message})
        self._sanitize_history()

        full_response_content = ""
        tool_calls_data = {}

        cands = self._candidate_models()
        if image_parts:
            vis = [c for c in cands if config.model_sees_images(c)]
            vis += [v for v in config.vision_models() if v not in vis]
            if vis and vis[0] != cands[0]:
                self._turn_model = vis[0]
                try:
                    from core import activity
                    t = activity.current()
                    if t:
                        name = config.get_model_metadata([vis[0]]).get(vis[0], {}).get("label", vis[0])
                        t.add({"kind": "tool", "status": "done", "icon": "image",
                               "label": f"Switched to {name} to see your images",
                               "detail": "The selected model can't read images, so this reply uses one that can."})
                except Exception:
                    pass
            cands = vis

        self._thinking_cb = thinking_callback
        try:
            if image_parts and not cands:
                cands = await self._images_to_text(images, thinking_callback)

            async def image_fallback():
                # every candidate failed once and a vision model was the
                # blocker: describe the images as text and go on with text models
                nonlocal image_parts
                if not image_parts:
                    return []
                image_parts = []
                return await self._images_to_text(images, thinking_callback)

            out = await self._dispatch(cands, thinking_callback, image_fallback=image_fallback)
            result = self._record_reply(out)
            if result["type"] == "text":
                full_response_content = result["content"]
                automated = user_message.lstrip().startswith(("AUTOMATED TASK RUN", "COMMITMENT TRIGGERED"))
                if (len(user_message) > 10 and len(full_response_content) > 10 and self.memory.manager
                        and not automated):   # scheduled runs aren't things the user said
                    self.memory.manager.log_episode(
                        "conversation", f"User: {user_message[:50]}... -> CantoWork: {full_response_content[:50]}...")
            return result

        except Exception as e:
            log.error("[bold red]Brain error:[/bold red] %s", str(e))
            error_msg = str(e)
            if hasattr(e, 'response') and hasattr(e.response, 'text'):
                try:
                    error_data = json.loads(e.response.text)
                    if 'failed_generation' in error_data:
                        error_msg += f" | Details: {error_data['failed_generation']}"
                except: pass
            log.error("All models failed: %s", error_msg[:500])
            self.model_failed = True
            return {"type": "text", "content": friendly_model_error(e)}

    # ── one dispatch path for every model call of a turn ─────────────────
    async def _dispatch(self, cands: list[str], thinking_callback=None, image_fallback=None) -> dict:
        """Stream one reply on the current history, walking the fallback chain.

        Used for the first reply of a turn AND every reply after tool results,
        so all of them stream to the chat, are hedged on first-token time and
        survive a model failing halfway (the next model starts over on the
        same history — nothing from the broken attempt is kept). A reply cut
        off by the output limit is continued on the same model instead of
        being handed over unfinished.

        Returns {"content", "tool_calls" (index -> {id,name,arguments}),
        "model", "finish"}."""
        from utils.hedge import hedged_race, AllCandidatesFailed
        cands = list(cands or self._candidate_models())
        last_error = None
        wait_attempt = 0
        start = 0
        while True:
            if start >= len(cands):
                extra = await image_fallback() if image_fallback else []
                if extra:
                    cands.extend(m for m in extra if m not in cands[start:])
                    if start < len(cands):
                        continue
                if not await self._wait_for_models(wait_attempt, last_error):
                    raise last_error or RuntimeError("no model could answer")
                wait_attempt += 1
                start = 0
                cands = self._candidate_models() if not image_fallback else cands
                continue
            content = ""
            tool_calls_data: dict = {}
            finish = None
            remaining = cands[start:]
            log.info(f"[bold yellow]DISPATCHING TASK TO MODEL:[/bold yellow] {remaining[0]}")
            if thinking_callback:
                await thinking_callback(f"Thinking with {remaining[0]}...")
            history = self.conversation_history
            started = {}
            try:
                candidate, opened, errors = await hedged_race(
                    remaining, lambda c: self._open_stream(c, history),
                    self._hedge_for(remaining[0], self._hedge_after()),
                    discard=self._close_opened, on_error=self._note_model_error, started=started)
            except AllCandidatesFailed as e:
                last_error = e.last or e
                if not getattr(self, "_squeezed", False) and re.search(
                        r"context|too long|maximum.{0,20}tokens|token limit|reduce the length", str(last_error), re.I):
                    # a long task outgrew the model's context: cut old tool
                    # output hard and summarise older turns, then try again
                    self._squeezed = True
                    log.warning("Context too long for the models — compacting and retrying.")
                    self.shrink_old_tool_output(keep=8, limit=160)
                    self.trim_history(max_messages=30, hard=True)
                    self._sanitize_history()
                    start = 0
                    continue
                start = len(cands)
                continue
            self._squeezed = False
            self._record_speeds(started, candidate, errors)
            start = cands.index(candidate) + 1 if candidate in cands else len(cands)
            stream, stream_iter, buffered = opened

            async def _chunks():
                for c in buffered:
                    yield c
                async for c in stream_iter:
                    yield c

            streamed = False
            usage_seen = None
            try:
                async for chunk in _chunks():
                    if getattr(chunk, "usage", None):
                        usage_seen = chunk.usage      # the last chunk carries the call's usage
                    if not chunk.choices:
                        continue
                    ch = chunk.choices[0]
                    finish = ch.finish_reason or finish
                    delta = ch.delta
                    if delta is None:
                        continue
                    if delta.content:
                        content += delta.content
                        streamed = True
                        if thinking_callback:
                            await thinking_callback(delta.content)
                    if delta.tool_calls:
                        for tc in delta.tool_calls:
                            idx = tc.index if tc.index is not None else len(tool_calls_data)
                            if idx not in tool_calls_data:
                                tool_calls_data[idx] = {
                                    "id": tc.id or f"call_{int(time.time() * 1000)}_{idx}",
                                    "name": tc.function.name if tc.function and tc.function.name else "",
                                    "arguments": ""}
                            elif tc.function and tc.function.name and not tool_calls_data[idx]["name"]:
                                tool_calls_data[idx]["name"] = tc.function.name
                            if tc.function and tc.function.arguments:
                                tool_calls_data[idx]["arguments"] += tc.function.arguments
                tool_calls_data = {k: v for k, v in tool_calls_data.items() if v["name"]}
                if usage_seen is not None:
                    try:
                        from core import usage as _usage
                        _usage.record(candidate, usage_seen, purpose="chat")
                    except Exception:
                        pass
                if not content.strip() and not tool_calls_data:
                    raise RuntimeError("empty response from model")
            except Exception as e:
                last_error = e
                self._note_model_error(candidate, e)
                log.warning("Model '%s' failed mid-reply (%s). Engaging fallback...", candidate, str(e)[:200])
                try:
                    await stream.close()
                except Exception:
                    pass
                if streamed and thinking_callback:
                    # the chat showed part of a reply that is now thrown away
                    await thinking_callback(f"{candidate} stopped mid-reply — continuing with another model.")
                continue

            # Re-point the brain only when the chosen model actually broke —
            # a hedge that merely beat a slow model keeps the user's pick.
            if (self.model in errors and candidate != self.model
                    and candidate != getattr(self, "_turn_model", None)):
                log.warning("[bold yellow]BRAIN FALLBACK ENGAGED:[/bold yellow] using '%s' for this turn", candidate)
                if thinking_callback:
                    await thinking_callback(f"Core model rerouted to {candidate} for this reply.")
                self._turn_model = candidate                     # the user's pick is kept

            if not tool_calls_data and content.strip() and _looks_cut(content, finish):
                content = await self._finish_cut_reply(candidate, history, content, thinking_callback)
                finish = "stop"
            return {"content": content, "tool_calls": tool_calls_data, "model": candidate, "finish": finish}

    async def _finish_cut_reply(self, model: str, history: list, text: str, thinking_callback=None,
                                rounds: int = 4) -> str:
        """The reply hit the output limit mid-answer (reasoning models spend
        the same budget on thinking). Ask the same model to carry on from
        the exact point it stopped, a few times if needed, and join the parts."""
        log.info("Reply from %s was cut off by the output limit — continuing it.", model)
        for _ in range(rounds):
            msgs = list(history) + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": CONTINUE_NOTE}]
            resp = None
            # the same model first; any working model can finish the sentence
            for m in [model] + [c for c in self._candidate_models() if c != model][:2]:
                try:
                    resp = await self._create_completion(m, msgs, stream=False, use_tools=False,
                                                         max_tokens=OUT_OF_TOKENS_RETRY)
                    break
                except Exception as e:
                    log.warning("Continuing the cut-off reply failed on %s: %s", m, str(e)[:160])
            if resp is None or not resp.choices:
                break
            choice = resp.choices[0]
            more = clean_thinking_tags(choice.message.content or "")
            if not more.strip():
                break
            more = _strip_overlap(text, more)
            text += more
            if thinking_callback:
                await thinking_callback(more)
            if choice.finish_reason != "length":
                break
        return text

    def _record_reply(self, out: dict) -> dict:
        """Put a dispatched reply into the history and turn it into the
        {"type": "tool_call" | "text"} result the orchestrator expects."""
        content = out.get("content") or ""
        tool_calls_data = out.get("tool_calls") or {}
        if tool_calls_data:
            final_tool_calls = []
            for index in sorted(tool_calls_data.keys()):
                tc_info = tool_calls_data[index]
                args = self._parse_args(tc_info["name"], tc_info["arguments"])
                if tc_info["name"] == "remember_fact":
                    self.memory.add_fact(args.get("fact", ""))
                elif tc_info["name"] == "remember_routine":
                    self.memory.add_routine(args)
                elif tc_info["name"] == "set_user_name":
                    self.memory.set_user_name(args.get("name", ""))
                final_tool_calls.append({"id": tc_info["id"], "name": tc_info["name"], "arguments": args})
            msg = {"role": "assistant", "tool_calls": [
                {"id": tc["id"], "type": "function",
                 "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"])}}
                for tc in final_tool_calls]}
            if content.strip():
                msg["content"] = content   # what the model said before the tool call stays in context
            self.conversation_history.append(msg)
            return {"type": "tool_call", "tool_calls": final_tool_calls, "content": clean_thinking_tags(content),
                    "cut": out.get("finish") == "length"}
        self.conversation_history.append({"role": "assistant", "content": content})
        return {"type": "text", "content": clean_thinking_tags(content)}

    async def _images_to_text(self, images: list, thinking_callback=None) -> list[str]:
        """Replace this turn's image parts with text descriptions from a fast
        vision model, and return the normal (text) model chain."""
        notes = []
        try:
            from skills.image_helper_skill import describe_image_b64
        except Exception:
            describe_image_b64 = None
        for im in images or []:
            desc = ""
            if describe_image_b64 and im.get("data_url", "").startswith("data:"):
                head, b64 = im["data_url"].split(",", 1)
                mime = head[5:].split(";")[0]
                try:
                    desc = await describe_image_b64(b64, mime, "Describe this image in full detail, including any text in it.")
                except Exception as e:
                    log.warning("image description failed: %s", e)
            notes.append(f"[Image {im.get('name', '')} at {im.get('path', '')}: {desc or 'could not be read automatically; use image_helper with this path'}]")
        for m in reversed(self.conversation_history):
            if m.get("role") == "user" and isinstance(m.get("content"), list):
                text = "".join(p.get("text", "") for p in m["content"] if p.get("type") == "text")
                m["content"] = text + "\n\n" + "\n".join(notes)
                break
        self._turn_model = None
        return [c for c in self._candidate_models()]

    async def architect_reason(self, prompt: str) -> str:
        """Call the dedicated Architect for complex reasoning or code generation."""
        log.info("[bold magenta]Invoking Architect (Reasoning)...[/bold magenta]")
        try:
            message = await self._completion_with_fallback(
                [{"role": "user", "content": prompt}],
                use_tools=False, max_tokens=4096, temperature=0.7
            )
            return clean_thinking_tags(message.content)
        except Exception as e:
            log.error("Architect error: %s", str(e))
            return f"Error in reasoning: {str(e)}"

    async def process_tool_results(self, results: list[dict], ask_model: bool = True) -> dict:
        """Feed tool execution results back to the LLM (Orchestrator).
        ask_model=False only records them (a turn parked on an approval)."""
        failed = []
        from core import tool_outputs
        for r in results:
            content = str(r.get("content", ""))
            # Cap each result so one huge output can't flood the context: the
            # full text is saved to a file and the model gets its start, its
            # end and the path to read the rest (core/tool_outputs.py). Long
            # loops also trim old results (shrink_old_tool_output).
            if len(content) > TOOL_RESULT_CAP:
                content = tool_outputs.spill(content, r.get("name") or "tool", r.get("id") or "",
                                             cap=TOOL_RESULT_CAP, reader="read_file")
            low = content.lower()
            if r.get("untrusted"):        # web, email, screen…: fenced as data (core/permissions.py)
                from core.permissions import wrap_untrusted
                content = wrap_untrusted(content, r["untrusted"])
            if "critical error" in low or "failed: " in low or "api error" in low or low.startswith("error"):
                failed.append(r.get("name") or "a tool")
            self.conversation_history.append({
                "role": "tool",
                "tool_call_id": r.get("id"),
                "name": r.get("name"),
                "content": content
            })

        # A failed tool is a reason to fix the step, not to re-plan the task.
        # (This used to ask a second model for a "REVISED STRATEGY" while
        # showing it only the tool output and none of the conversation — it
        # invented new plans, e.g. "switch to an image-native API", that
        # derailed finished work.)
        if not ask_model:
            return {"type": "text", "content": ""}
        if failed:
            self.conversation_history.append({
                "role": "system",
                "content": (f"{', '.join(sorted(set(failed)))} reported an error. The user's goal and everything "
                            "already done still stand: fix that one step (other arguments or another tool) or "
                            "skip it if it isn't needed, then carry on. Don't redo finished work, and don't ask "
                            "the user to choose a technical approach — that's your call."),
            })
        return await self.continue_turn()

    async def continue_turn(self, note: str = "", role: str = "system") -> dict:
        """Ask the model for its next move on the current history (optionally
        after a system note), with tools available."""
        if note:
            self.conversation_history.append({"role": role, "content": note})
        try:
            self._sanitize_history()
            # Streams like the first reply of the turn (the user watches the
            # answer appear, and a long answer can't hit a whole-reply timeout).
            out = await self._dispatch(self._candidate_models(), getattr(self, "_thinking_cb", None))
            result = self._record_reply(out)
            if result["type"] == "text" and not (result.get("content") or "").strip():
                # thinking-only reply: the work is above, ask once more for the answer
                self.conversation_history.pop()
                return await self.force_final_answer()
            return result
        except Exception as e:
            log.error("Brain error processing results: %s", str(e))
            # Try to extract more details if available (e.g. from OpenRouter)
            error_msg = str(e)
            if hasattr(e, 'response') and hasattr(e.response, 'text'):
                try:
                    error_data = json.loads(e.response.text)
                    if 'failed_generation' in error_data:
                        error_msg += f" | Details: {error_data['failed_generation']}"
                except: pass
            log.error("Follow-up failed on all models: %s", error_msg[:500])
            self.model_failed = True
            return {"type": "text", "content": friendly_model_error(e)}

    async def force_final_answer(self) -> dict:
        """Salvage a stopped tool loop: disable tools and demand a plain-text
        wrap-up from everything gathered so far, instead of discarding the work."""
        log.info("[bold yellow]Forcing final synthesis (tools disabled)...[/bold yellow]")
        self._sanitize_history()
        messages = self.conversation_history + [{
            "role": "system",
            "content": (
                "TOOL ACCESS SUSPENDED. You may not call any more tools this turn. "
                "Using everything gathered above, give the user your best final answer now: "
                "what was accomplished, what (if anything) remains, and the clearest next step. "
                "Be direct and concise. Plain text only."
            )
        }]
        try:
            message = await self._completion_with_fallback(messages, use_tools=False)
            content = clean_thinking_tags(message.content or "")
            if content:
                self.conversation_history.append({"role": "assistant", "content": content})
                return {"type": "text", "content": content}
        except Exception as e:
            log.error("Final synthesis failed: %s", str(e))
        return {
            "type": "text",
            "content": "I completed several steps but hit repeated obstacles finishing the task. The partial results are in the logs — tell me which part to retry and I'll take a different approach."
        }

    async def analyze_screenshot(self, image_path: str, prompt: str = "Describe what is happening on this screen in detail.") -> str:
        from utils.vision import vision_service
        return await vision_service.analyze_image(image_path, prompt)

    def _parse_args(self, name: str, args_input: Any) -> dict:
        """Helper to parse tool arguments with robust cleanup for malformed or truncated LLM outputs."""
        if isinstance(args_input, dict):
            return args_input
        if isinstance(args_input, list):
            return {"items": args_input}
        if not args_input or not isinstance(args_input, str):
            return {}

        args_str = args_input.strip()
        if not args_str:
            return {}

        # Remove markdown code blocks if wrapped
        if args_str.startswith("```"):
            lines = args_str.splitlines()
            if len(lines) >= 2:
                args_str = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])
            else:
                args_str = args_str.strip("`")
                if args_str.startswith("json"):
                    args_str = args_str[4:]

        # Attempt 1: Standard JSON parse
        try:
            return json.loads(args_str)
        except Exception:
            pass

        # Attempt 2: Extract JSON object substring
        try:
            import re
            match = re.search(r'\{.*\}', args_str, re.DOTALL)
            if match:
                return json.loads(match.group(0))
        except Exception:
            pass

        # Attempt 3: Repair truncated JSON (unbalanced quotes, brackets, braces)
        try:
            import re
            candidate = args_str.strip()
            # If unmatched double quote at end
            quote_count = candidate.count('"') - candidate.count(r'\"')
            if quote_count % 2 != 0:
                candidate += '"'
            open_brackets = candidate.count('[') - candidate.count(']')
            open_braces = candidate.count('{') - candidate.count('}')
            candidate += (']' * max(0, open_brackets)) + ('}' * max(0, open_braces))
            return json.loads(candidate)
        except Exception:
            pass

        # Attempt 4: Regex key-value extraction for essential string params
        extracted = {}
        try:
            import re
            pairs = re.findall(r'"(\w+)":\s*(?:"([^"]*)"|(\d+|true|false|null))', args_str)
            for k, v_str, v_raw in pairs:
                val = v_str if v_str else v_raw
                if val == "true": val = True
                elif val == "false": val = False
                elif val == "null": val = None
                extracted[k] = val
        except Exception:
            pass

        if extracted:
            log.info(f"Salvaged args for '{name}' via regex recovery: {list(extracted.keys())}")
            return extracted

        log.warning(f"Failed to parse tool arguments for '{name}'. Raw snippet: {args_str[:120]}")
        return {}

    def shrink_old_tool_output(self, keep: int = 16, limit: int = 300):
        """Long tool loops: cut old tool results down to their first lines so
        the conversation keeps fitting while the agent works on."""
        from core import tool_outputs
        msgs = self.conversation_history
        for m in msgs[1:max(1, len(msgs) - keep)]:
            c = m.get("content")
            if m.get("role") == "tool" and isinstance(c, str) and len(c) > limit + 200 \
                    and "…[older output trimmed]" not in c:
                trimmed = c[:limit] + " …[older output trimmed]"
                if not tool_outputs.NOTE_RE.search(c):
                    # keep the whole thing on disk so it can be read again
                    path = tool_outputs.save(c, m.get("name") or "tool", m.get("tool_call_id") or "")
                    if path:
                        trimmed += tool_outputs.note(path, len(c))
                m["content"] = tool_outputs.keep_note(c, trimmed)

    async def _llm_summary(self, target: dict, previous: str, pruned: list[dict]):
        """Replace an extractive compaction summary with a model-written one."""
        try:
            from core import quick_llm
            convo = quick_llm.transcript(pruned, tool_clip=800, text_clip=3000, limit=50_000)
            prompt = (f"EARLIER NOTE (already summarised, merge it in):\n{previous[:8000]}\n\n" if previous else "") \
                + f"MESSAGES TO COMPRESS (oldest first):\n{convo}"
            text = await quick_llm.ask(self, [{"role": "system", "content": COMPACT_PROMPT},
                                              {"role": "user", "content": prompt}],
                                       max_tokens=1800, timeout=90)
            text = (text or "").strip()
            if len(text) < 200:
                return          # keep the extractive one
            text = text[:12000]
            for m in self.conversation_history:
                if m is target:     # still the live summary (no newer compaction since)
                    m["content"] = f"{SUMMARY_HEAD}\n{text}"
                    log.info("Compaction summary rewritten by a helper model (%d chars).", len(text))
                    break
        except Exception as e:
            log.debug("LLM compaction summary skipped: %s", e)

    def trim_history(self, max_messages: int = 20, hard: bool = False):
        """
        Trim conversation history to stay within context limits.
        Old messages are summarized and saved to Episodic memory before being pruned.
        """
        # This used to keep the last N messages and silently drop the rest, so
        # a tool-heavy turn could push the user's own earlier requests (their
        # name, the goal, what was agreed) out of the context: the agent
        # "forgot". Now the cut lands on a user turn (no orphan tool results),
        # stays well above N for short chats, and what falls out is kept as a
        # compact running summary pinned right after the system prompt.
        msgs = self.conversation_history
        if not msgs:
            return
        max_chars = int(getattr(config, "HISTORY_MAX_CHARS", 160_000))
        if hard:      # the models said the context is too long
            max_chars //= 3
        else:
            max_messages = max(int(max_messages), int(getattr(config, "HISTORY_MAX_MESSAGES", 60)))
        system_msg = msgs[0] if msgs[0].get("role") == "system" else None
        body = msgs[1:] if system_msg else list(msgs)
        summary_msg = body[0] if body and _is_summary(body[0]) else None
        if summary_msg:
            body = body[1:]

        def size(ms):
            return sum(len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or "")) for m in ms)

        if len(body) <= max_messages and size(body) <= max_chars:
            return
        # newest messages first until the budget is used, then back up to a user turn
        keep, used = 0, 0
        for m in reversed(body):
            used += len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or ""))
            if keep >= max_messages - 1 or used > max_chars:
                break
            keep += 1
        cut = len(body) - max(keep, 1)
        # never cut into the turn in progress: its user message always stays
        last_user = max((i for i, m in enumerate(body) if m.get("role") == "user"), default=0)
        if cut >= last_user:
            cut = last_user
        else:
            while cut < last_user and body[cut].get("role") != "user":
                cut += 1
        if cut <= 0:
            return
        pruned, kept = body[:cut], body[cut:]
        old = _summary_text(summary_msg) if summary_msg else ""
        new_summary = _summarise_messages(pruned)
        combined = (old + "\n" + new_summary).strip()
        # a model-written note (## sections) is kept whole; the background
        # rewrite merges the new part into it
        limit = 14000 if old.lstrip().startswith("## ") else 7000
        if len(combined) > limit:
            combined = "…" + combined[-limit:]
        new_msg = {"role": "system", "content": f"{SUMMARY_HEAD}\n{combined}"}
        self.conversation_history = ([system_msg] if system_msg else []) + [new_msg] + kept
        # the extractive summary is instant; a helper model rewrites it as a
        # proper hand-off note in the background (core/quick_llm.py)
        if getattr(config, "LLM_COMPACTION", True) and len(pruned) >= 4:
            try:
                asyncio.get_running_loop().create_task(self._llm_summary(new_msg, old, pruned))
            except RuntimeError:
                pass
        if self.memory.manager and len(pruned) > 4:
            try:
                self.memory.manager.log_episode("consolidation", new_summary[:1500])
            except Exception:
                pass
        log.info("Context compacted: %d older messages summarised, %d kept.", len(pruned), len(kept))
