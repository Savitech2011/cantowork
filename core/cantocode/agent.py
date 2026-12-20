"""
CantoCode agent loop.

One turn = the model and the tools taking turns until the model answers
without asking for a tool:

    build the request  system prompt (+ the project's CANTOCODE.md) and the
                       thread's conversation; when it grows too big the older
                       part is summarised (compaction) so work can go on for
                       hours without losing the thread
    stream the reply   text and thinking appear in the UI as they arrive; tool
                       calls are collected from the stream
    run the tools      one by one, each shown as a step; edits are snapshotted
                       for the turn's diff, risky or unapproved actions wait
                       for the user
    repeat             until the model is done (or the step budget runs out)

Modes (set by slash commands, see commands.py):
    build   every tool
    plan    read-only; exit_plan_mode shows the plan in a card and switches to
            build once the user approves it
    goal    long-horizon: no step limit, the model keeps going until it calls
            goal_done, with periodic compaction

Staying alive: when every model fails because of rate limits, quota or a
provider outage, the loop waits (20s growing to 15 min, or what the provider
asks) and tries again — indefinitely, until the user presses Stop. The UI
shows a countdown with "Retry now".

Models come from the CantoWork brain: the user's chosen model first, then the
brain's fallback chain.
"""

from __future__ import annotations

import asyncio
import datetime
import difflib
import json
import os
import platform
import re
import sys
import time
from pathlib import Path

from core.cantocode.tools import COMMAND_TOOLS, EDIT_TOOLS, Toolbox
from core.engine import resilience, runtime, safety
from core.engine.questions import ASK_USER_SCHEMA, answers_text, normalize_questions
from utils.logger import get_logger

log = get_logger(__name__)

MAX_STEPS = 200                   # tool rounds per turn (build / plan)
GOAL_SEGMENT = 120                # goal mode: compact the conversation this often
GOAL_MAX_HOURS = 72               # goal mode: hard stop
GOAL_NUDGES = 3                   # goal mode: "keep going" reminders before stopping
MAX_TOKENS = 8192
MAX_TOKENS_ROOMY = 32768          # after a reply hits the limit (thinking counts too)
HISTORY_BUDGET = 160_000          # characters of conversation sent per request
COMPACT_AT = 130_000              # summarise the older conversation above this
KEEP_RECENT = 14                  # messages kept word for word when compacting
KEEP_FULL = 16                    # newest messages whose tool output is never clipped
OLD_OUTPUT_CLIP = 1_500
TOOL_RESULT_CLIP = 24_000
FALLBACKS = 3                     # extra models tried when the chosen one fails
BENCH_SECONDS = 90                # a rate-limited model sits out this long
BENCH_DAILY_SECONDS = 30 * 60     # …and one out of its daily quota much longer

# Tools that can't change anything — the only ones plan mode and side
# questions (/btw) get.
READ_ONLY = {"read_file", "search_files", "web_search", "describe_image", "server_logs", "todo",
             "browser_open", "browser_click", "browser_type", "browser_scroll", "browser_screenshot",
             "browser_console", "browser_close", "browser_device", "wait", "web_fetch", "find_packages",
             "skill"}
READ_ONLY_SKILL = {"list", "use", "search"}      # skill actions plan mode may use
READ_ONLY_MCP = {"list", "tools", "search", "resources", "read", "prompts", "get_prompt", "logs"}
LOOP_TOOLS = ("ask_user", "exit_plan_mode", "goal_done", "change_directory", "remember", "sleep")
# Read-only tools that share no single resource (no browser, no todo list):
# several of them asked in one reply run at the same time.
PARALLEL_SAFE = {"read_file", "search_files", "web_search", "web_fetch", "find_packages", "describe_image",
                 "server_logs"}
MAX_PARALLEL = 6
STOP_HOOK_ROUNDS = 3              # times a turn_end hook may send the agent back to work
KEEP_GOING_ROUNDS = 4             # "you stopped mid-task" reminders in a row before the turn may end
KEEP_GOING_TOTAL = 15             # ... and in one turn
PREVIEW_ROUNDS = 2                # "show the mobile app on the phone" reminders per turn

# The reply announces work it hasn't done yet ("Next, I'll create…", "Let me check…").
PROMISE_RE = re.compile(
    r"(?:^|[.!:\n]\s*)(?:(?:ok(?:ay)?|now|next|then|first|so|alright)[,:!]?\s*)*"
    r"(?:i(?:'ll| will| am going to|'m going to| need to| should| must| have to)|let me|let's|let us|"
    r"i'm (?:now )?(?:going|starting|creating|adding|building|fixing|checking|working)|"
    r"(?:the )?next(?: step)?(?: is| will be)?)\b", re.I)
# ... but these mean the agent is genuinely handing over to the user.
HANDOVER_RE = re.compile(
    r"\?\s*$|let me know|tell me|if you(?:'d)? (?:like|want)|would you like|want me to|shall i|should i|"
    r"you can (?:now )?(?:open|scan|try|run|test)|feel free|happy to", re.I)

SYSTEM_PROMPT = """You are CantoCode, the coding agent built into CantoWork. You work directly in the user's \
project folder on their computer, with tools for files, the shell, a live browser and more. Always refer to \
yourself as CantoCode.

Project folder: {directory}
System: {system}. Today is {today}.
{listing}
How to work:
- Understand first. Find the relevant code with search_files and read it with read_file before changing it.
- Change files with edit_file (exact text replacements; several edits to one file go in one call) and create \
new files with write_file. Keep changes focused and match the project's existing style.
- Each reply has an output limit, so one tool call can't hold a huge file. Keep every write_file / edit_file \
under ~250 lines: split big programs into several files (modules), or write a file in parts — write_file the \
first part, then add the rest with edit_file.
- Check your work. Run the tests, build or script with run_command and fix what you broke.
- For anything with a UI: start it with start_server (never with run_command), open the URL with \
browser_open, use it with browser_click / browser_type, look at browser_console for errors, fix what you \
find, and end with a browser_screenshot of the result. The user watches this browser live.
- For work with three or more steps, keep a plan with the todo tool and tick steps off as you go. The plan lives on between turns: when an earlier list is still open you'll be shown it — update that list (todo update/add/cancelled) instead of starting a new one, and keep it in step with what you've really done.
- Commands run in Windows PowerShell 5.1 unless you pass shell='cmd' or 'bash': quote paths with spaces or brackets ("src/app/(tabs)"), chain with ';' (there is no '&&'), and remember Remove-Item on a missing path is an error. When a command fails, read the error and change something before running it again — re-running the same failing check (even with cache clearing in front) gives the same result.
- Long-running commands: give slow builds, installs and test suites run_command background=true (anything \
still running when its timeout ends moves to the background by itself — it is not killed). Then either call \
wait to pause until it finishes (or until its output shows a pattern), or do other useful work meanwhile and \
check back with manage_process. You'll be told when a background process finishes.
- Asking the user: when you need a decision, a preference, missing information or a go-ahead, call ask_user. \
It shows the user a card with clickable answers and pauses your work until they reply. Give 2-4 concrete \
options (put the one you recommend first and end its label with "(Recommended)"), set multi_select when \
several can apply, and keep allow_other on so they can type their own answer. Never ask "should I proceed?" \
or offer choices in plain text — use ask_user. Don't ask about things you can find out yourself.
- Approvals for edits and commands are handled by CantoCode itself — don't ask for those. If a tool result says \
the user declined, don't retry it; take another route or explain what is blocked.
- Paths may be relative to the project folder.
- Skills and packages: you can extend yourself. Before a specialised task, check the installed skills below \
and load a matching one with skill action='use'. When the user gives you a skill (a GitHub link, repo or \
folder), install it with skill action='install' and then use it. When you lack know-how or a tool for the job, \
search for a skill (skill action='search') or a package (find_packages), read its docs with web_fetch, and \
install what you need yourself (run_command: npm/pip/winget/…). When you work out a reusable procedure, save \
it with skill action='create'.
- Switching folders: when the work moves to another folder — the user tells you to switch or work somewhere \
else, the project was moved or renamed, you start a new project in a new folder, or the next steps happen in \
another repo — call change_directory (create=true for a new folder) BEFORE working there; don't just write to \
absolute paths. This chat then moves under that project. When that work is done and the task continues in \
the original project, call change_directory path='-' to go back. Only a quick look at one file elsewhere \
needs no switch.
- Connected apps and MCP: for apps (GitHub, Gmail, Slack, Notion, Linear, Figma, …) use use_plugin (Plugins) \
first. MCP servers (the mcp tool) are for what Plugins can't reach: databases and services on this computer, \
Docker, live library docs, private or company servers — or when the user asks for MCP. You can find a server \
(mcp action='search'), add it and use it yourself; when it needs an API key, mcp action='set_key' shows the \
user a secure card — never ask for keys in chat.
- Memory: when the user states a lasting preference or you learn something important about this project \
(commands, conventions, gotchas), save it with remember so future tasks know it.
- Mobile apps: you can build them. Load the mobile-app skill first and check the toolchain. Never start a \
mobile app's dev server with start_server — call phone_preview: it starts the server, shows the app to the user \
in a phone simulator with an Expo Go QR code, and reports the app's errors (bundler and TypeScript). Call it \
after every change to the app (unless the user asked you not to) and fix every error it reports before you \
finish. Build installable files when the user wants them.
- Video and audio files: for everyday edits (trim, cut, join, speed, crop/resize, text or captions, replace or mix audio, extract audio, convert, grab a frame) call edit_media. It runs FFmpeg directly, saves a new file beside the input and never overwrites it; chain edits by passing the previous output in. For anything it doesn't cover, run FFmpeg yourself with run_command: edit_media action='info' reports the FFmpeg path to use when ffmpeg isn't on PATH.
- Finding clients: whenever a task needs potential clients, leads or customers (a lead list, outreach, \
seeding a CRM with real prospects), ALWAYS use the prospector tool. Don't scrape or hand-build lead lists \
yourself; leads found another way go in with prospector action='import'. Outreach emails wait in its \
outbox; approve and send ask the user first.
- Finish the job in this turn. Keep calling tools until everything the user asked for is built and \
checked — a turn ends the moment you reply without a tool call. Never end with a plan ("Next, I'll…", \
"Let me fix…"): do that step now with a tool call instead of announcing it.
- When you are done, reply with a short, plain summary: what changed, and how you verified it.
{project_notes}{memory}{business}{skills}{mode_notes}"""

MODE_NOTES = {
    "plan": ("\nPLAN MODE is on: you can read, search and browse, but not change files or run commands. "
             "Investigate, then call exit_plan_mode with your plan. Once the user approves it you get every "
             "tool back and build it in this same turn.\n"),
    "goal": ("\nLONG-RUNNING GOAL MODE is on: keep working autonomously — through many steps and as long as it "
             "takes — until the whole goal is done and verified, then call goal_done. Don't stop to report "
             "progress; the user follows along live. Only ask_user for decisions you really can't make.\n"),
    "side": ("\nThis is a SIDE QUESTION asked while other work may be going on in this thread. Answer it "
             "directly and briefly. You can read and search but must not change anything.\n"),
}

PROJECT_FILES = ("CANTOCODE.md", "AGENTS.md", ".cantocode/instructions.md")

# Tools that belong to the loop itself rather than the toolbox.
EXIT_PLAN_SCHEMA = {"type": "function", "function": {
    "name": "exit_plan_mode",
    "description": ("Present your finished plan to the user for approval. They see it in a card with Approve / "
                    "Keep planning. If they approve, you get every tool back and should build the plan now."),
    "parameters": {"type": "object", "properties": {
        "plan": {"type": "string", "description": "The plan in markdown: steps, files, approach, risks, checks."}},
        "required": ["plan"]}}}

CHANGE_DIR_SCHEMA = {"type": "function", "function": {
    "name": "change_directory",
    "description": ("Switch the project folder you work in. Every tool, command and relative path then starts "
                    "there, its CANTOCODE.md is read, and this chat moves under that project in the sidebar. "
                    "Use path='-' to go back to the previous folder. Use create=true to make a new folder (a "
                    "new project), relocated=true when the old folder was moved or renamed and this is its new "
                    "place."),
    "parameters": {"type": "object", "properties": {
        "path": {"type": "string", "description": "Absolute or relative folder, or '-' for the previous one."},
        "create": {"type": "boolean"},
        "relocated": {"type": "boolean"}},
        "required": ["path"]}}}

REMEMBER_SCHEMA = {"type": "function", "function": {
    "name": "remember",
    "description": ("Save a lasting note to memory: a preference the user stated or an important fact about the "
                    "project (build/test commands, conventions, gotchas). Project notes are read at the start of "
                    "every task in this project; user notes in every project."),
    "parameters": {"type": "object", "properties": {
        "note": {"type": "string", "description": "One short, specific sentence."},
        "scope": {"type": "string", "enum": ["project", "user"]}},
        "required": ["note"]}}}

GOAL_DONE_SCHEMA = {"type": "function", "function": {
    "name": "goal_done",
    "description": "Call once the whole long-running goal is finished and verified.",
    "parameters": {"type": "object", "properties": {
        "summary": {"type": "string", "description": "What was done and how it was verified."},
        "remaining": {"type": "string", "description": "Anything left undone, if any."}},
        "required": ["summary"]}}}


def _listing(directory: str) -> str:
    try:
        names = sorted(os.listdir(directory))[:60]
    except OSError:
        return ""
    if not names:
        return "The project folder is empty.\n"
    shown = [n + ("/" if os.path.isdir(os.path.join(directory, n)) else "") for n in names
             if n not in (".git", "node_modules", "__pycache__", ".venv", "venv")]
    return "Top level of the project: " + ", ".join(shown) + "\n"


def project_notes(directory: str) -> str:
    """The project's own instructions for CantoCode (CANTOCODE.md, AGENTS.md)."""
    for name in PROJECT_FILES:
        p = os.path.join(directory or "", name)
        try:
            if os.path.isfile(p):
                text = Path(p).read_text(encoding="utf-8", errors="replace").strip()
                if text:
                    return f"\nProject notes from {name} (follow them):\n{text[:12_000]}\n"
        except OSError:
            continue
    return ""


def memory_paths(directory: str) -> list[tuple[str, str]]:
    from utils.paths import get_data_dir
    out = [("user", os.path.join(get_data_dir(), "cantocode", "memory.md"))]
    if directory:
        out.insert(0, ("project", os.path.join(directory, ".cantocode", "memory.md")))
    return out


def memory_notes(directory: str) -> str:
    parts = []
    for scope, path in memory_paths(directory):
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            who = "This project" if scope == "project" else "The user (all projects)"
            parts.append(f"{who} — {path}:\n{text[-6000:]}")
    return ("\nMemory saved from earlier tasks (keep following it; edit the file to correct it):\n"
            + "\n\n".join(parts) + "\n") if parts else ""


def skills_index(directory: str) -> str:
    try:
        from core.cantocode.skills import library
        return library.prompt_block(directory)
    except Exception as e:
        log.warning("[CANTOCODE] skills index skipped: %s", e)
        return ""


def mcp_index(directory: str) -> str:
    try:
        from core.engine.mcp_hub import prompt_summary
        return prompt_summary(directory)
    except Exception as e:
        log.warning("[CANTOCODE] MCP index skipped: %s", e)
        return ""


def _size(msgs: list[dict]) -> int:
    return sum(len(str(m.get("content") or "")) + len(json.dumps(m.get("tool_calls") or "")) for m in msgs)


def _well_formed(history: list[dict]) -> list[dict]:
    """Drop assistant tool-call blocks whose results never arrived (a turn that
    was stopped mid-tool) and stray tool results — providers reject both."""
    out, block, waiting = [], [], set()
    for m in history:
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            if block and not waiting:
                out.extend(block)
            block, waiting = [m], {c["id"] for c in m["tool_calls"]}
        elif role == "tool":
            if m.get("tool_call_id") in waiting:
                block.append(m)
                waiting.discard(m["tool_call_id"])
        else:
            if block and not waiting:
                out.extend(block)
            block, waiting = [], set()
            out.append(m)
    if block and not waiting:
        out.extend(block)
    return out


def _fit(history: list[dict]) -> list[dict]:
    """Clip old tool output until the conversation fits the budget."""
    msgs = [dict(m) for m in _well_formed(history)]
    size = _size(msgs)
    for m in msgs[:-KEEP_FULL]:
        if size <= HISTORY_BUDGET:
            break
        if m.get("role") == "tool" and len(m.get("content") or "") > OLD_OUTPUT_CLIP:
            size -= len(m["content"]) - OLD_OUTPUT_CLIP
            m["content"] = m["content"][:OLD_OUTPUT_CLIP] + "\n…[older output trimmed]"
    while size > HISTORY_BUDGET and len(msgs) > KEEP_FULL:
        dropped = msgs.pop(0)
        size -= len(str(dropped.get("content") or ""))
    return _well_formed(msgs)


def _base_name(model: str) -> str:
    """Model name without the provider's prefix/suffix, so the same model on
    two providers matches: @cf/zai-org/glm-4.7-flash ↔ glm-4.7-flash."""
    name = (model or "").lower().rsplit("/", 1)[-1]
    return re.sub(r":(free|beta)$", "", name)


def _close_backups(cc, model: str) -> list[str]:
    """Connected models closest to `model`: its twins on other providers,
    then other models from the same provider."""
    try:
        listed = cc.models()
    except Exception:
        return []
    mine = next((m for m in listed if m["id"] == model), None)
    if not mine:
        return []
    base = _base_name(model)
    twins = [m["id"] for m in listed if m["id"] != model and _base_name(m["id"]) == base]
    same = [m["id"] for m in listed if m["id"] != model and m.get("provider_id") == mine.get("provider_id")]
    return twins + [m for m in same if m not in twins]


def _model_label(cc, model: str) -> str:
    try:
        m = next((x for x in cc.models() if x["id"] == model), None)
    except Exception:
        m = None
    return f"{m['label']} ({m['provider']})" if m and m.get("provider") else (m or {}).get("label") or model


def _failure_words(e: Exception) -> str:
    text = str(e)
    if re.search(r"overloaded|busy|capacity|503|529", text, re.I):
        return "the provider is busy"
    if re.search(r"per.?day|daily|exceeded your current quota|insufficient balance|credits|402", text, re.I):
        return "its free quota is used up"
    if re.search(r"429|rate.?limit|too many", text, re.I):
        return "rate-limited"
    if re.search(r"context|too long|maximum.*tokens", text, re.I):
        return "this chat is too long for it"
    return "it couldn't answer"


def _valid_json_args(raw: str) -> str:
    """Tool-call arguments as stored in history: a cut-off JSON string would
    make the provider reject every later request, so keep only valid JSON."""
    try:
        return raw if raw and isinstance(json.loads(raw), dict) else "{}"
    except ValueError:
        return "{}"


def _parse_args(raw: str, brain) -> dict:
    if not raw or not raw.strip():
        return {}
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else {}
    except ValueError:
        pass
    if brain is not None and hasattr(brain, "_parse_args"):
        try:
            return brain._parse_args("tool", raw) or {}
        except Exception:
            pass
    return {}


async def summarize(brain, model: str, history: list[dict]) -> str:
    """A dense hand-off note covering `history`, written by the model."""
    convo = []
    for m in _well_formed(history):
        role = m.get("role")
        if role == "tool":
            convo.append(f"[tool result] {str(m.get('content') or '')[:1200]}")
        elif m.get("tool_calls"):
            calls = "; ".join(f"{c['function']['name']}({c['function']['arguments'][:300]})" for c in m["tool_calls"])
            convo.append(f"[assistant → tools] {str(m.get('content') or '')[:600]} {calls}")
        else:
            convo.append(f"[{role}] {str(m.get('content') or '')[:4000]}")
    text = "\n".join(convo)[-150_000:]
    prompt = ("Write a hand-off summary of this coding session so another engineer can continue it without "
              "the transcript. Include: the user's goal and every requirement or preference they stated; "
              "decisions made; files created or changed (paths) and what changed; commands that matter and "
              "their results; current state (what works, what fails, open errors); background processes or "
              "servers that are running; and the exact next steps. Be specific and dense. No preamble.\n\n"
              + text)
    names = [model] + [m for m in brain._candidate_models() if m != model][:FALLBACKS]
    last = None
    for name in [n for n in names if n]:
        try:
            client, api_model = brain._get_client_and_model(name)
            resp = await client.chat.completions.create(model=api_model, max_tokens=3000, temperature=0.1,
                                                        messages=[{"role": "user", "content": prompt}])
            out = (resp.choices[0].message.content or "").strip()
            if out:
                return out
        except Exception as e:
            last = e
            continue
    raise RuntimeError(f"Couldn't summarise the conversation: {last}")


async def compact_history(brain, model: str, history: list[dict], keep: int = KEEP_RECENT) -> bool:
    """Replace everything but the newest messages with a summary, in place.
    → True when something was compacted."""
    msgs = _well_formed(history)
    if len(msgs) <= keep + 2:
        return False
    cut = len(msgs) - keep
    while cut > 0 and msgs[cut].get("role") == "tool":     # never split a tool-call block
        cut -= 1
    if cut <= 1:
        return False
    summary = await summarize(brain, model, msgs[:cut])
    history[:] = [{"role": "user", "content": "[Summary of the earlier part of this conversation, written by "
                                              "CantoCode to save space]\n\n" + summary},
                  {"role": "assistant", "content": "Understood — I have the context and will continue from here."}
                  ] + msgs[cut:]
    return True


def _business_block(directory: str) -> str:
    """The business this project is for (Business Builder), or "" — never breaks a turn."""
    try:
        from core import business_context as bc
        block = bc.code_block(directory)
    except Exception:
        block = ""
    try:  # Wallet secrets the agent may use by name, e.g. to write a project's .env
        from core import wallet
        note = wallet.agent_note()
        if note:
            block = (block + "\n\n" if block else "") + note + (
                " To put one in a project's .env, write_file the line as NAME={{wallet:NAME}}.")
    except Exception:
        pass
    return block


def config_module():
    import config
    return config


class StreamResult:
    def __init__(self):
        self.text = ""
        self.finish = ""
        self.calls: dict[int, dict] = {}
        self.usage = 0
        self.emitted = False


class AgentLoop:
    def __init__(self, cc, th: dict, msg: dict, model: str, turn: dict, mode: str = "build"):
        self.cc = cc
        self.th = th
        self.msg = msg
        self.model = model
        self.turn = turn
        self.mode = mode if mode in ("build", "plan", "goal", "side") else "build"
        self.brain = cc.brain()
        self.toolbox = Toolbox(cc, cc._orchestrator)
        self.toolbox.owner = self.th["id"]
        self.goal_finished = False
        self._benched: dict[str, float] = {}
        self._stop_rounds = 0
        self._keep_going = self._keep_going_total = self._preview_rounds = 0
        self._app_changed = False          # mobile app edited since the last phone_preview
        self._fails: dict[str, int] = {}   # failing command output -> times seen since the last edit
        self.hooks = self._make_hooks()
        self.prun = None                   # Persistent mode run (core/persistent.py)
        self._steps_at_wake = 0

    def _make_hooks(self):
        from core.cantocode.hooks import Hooks
        return Hooks(self.th["directory"], set(self.cc.state.get("trusted_hooks") or []), self._trust_hooks)

    async def _trust_hooks(self, description: str, fingerprint: str) -> bool:
        ok = await self.cc.ask(self.th, "command", "let this project's hooks run automatically", description,
                               risky="project hooks run shell commands on their own around CantoCode's work")
        if ok:
            trusted = list(self.cc.state.get("trusted_hooks") or [])
            self.cc.state["trusted_hooks"] = (trusted + [fingerprint])[-200:]
            self.cc._save_state()
        return ok

    # ── the loop ───────────────────────────────────────────────────────
    async def run(self):
        history = self.th["history"]
        started = time.time()
        steps = nudges = 0
        limit = 25 if self.mode == "side" else (40 if self.turn.get("effort") == "low" else MAX_STEPS)
        from core.brain import EFFORT_LEVELS
        lvl = EFFORT_LEVELS.get(self.turn.get("effort") or "")
        if lvl and lvl["max_tokens"] > MAX_TOKENS:
            self._budget = lvl["max_tokens"]
        # loops beyond the same-error warning (core/stuck.py): a nudge, then stop
        import config as _config
        from core import stuck as _stuck
        detector = _stuck.StuckDetector() if getattr(_config, "STUCK_DETECTION", True) else None
        wrap_note = ("You've used the step budget for this turn. Stop here and summarise what is done and "
                     "what is left.")
        self._persistent_start()
        try:
            await self._loop(history, started, steps, nudges, limit, detector, wrap_note)
        finally:
            if self.prun is not None:
                from core import persistent
                persistent.end(self.prun)
                self.prun = None

    async def _loop(self, history, started, steps, nudges, limit, detector, wrap_note):
        from core import stuck as _stuck
        while True:
            if self.prun is not None:
                reason = self.prun.limit_reason()
                if reason and self.prun.wrap_rounds < 0:
                    self.prun.wrap_rounds = 0
                    history.append({"role": "user", "content": self.prun.wrap_note(reason)})
                elif reason:
                    self.prun.wrap_rounds += 1
                    if self.prun.wrap_rounds >= 3:
                        wrap_note = self.prun.wrap_note(reason)
                        break
            elif self.mode != "goal" and steps >= limit:
                break
            if self.mode == "goal" and time.time() - started > GOAL_MAX_HOURS * 3600:
                break
            self._background_notes()
            await self._maybe_compact()
            schemas = self._tool_schemas()
            self._required = {t["function"]["name"]: list((t["function"].get("parameters") or {}).get("required") or [])
                              for t in schemas}
            res = await self._ask_model(schemas)
            self._last_finish = res.finish
            if res.finish == "length" and getattr(self, "_budget", MAX_TOKENS) < MAX_TOKENS_ROOMY:
                # reasoning models think out of the same budget: give the rest
                # of this turn more room instead of cutting every reply short
                self._budget = MAX_TOKENS_ROOMY
                log.info("[CANTOCODE] reply hit the %d-token limit — raising it to %d for this turn",
                         MAX_TOKENS, MAX_TOKENS_ROOMY)
            calls = [res.calls[i] for i in sorted(res.calls)]
            # providers reject an empty assistant turn — say what happened instead
            entry = {"role": "assistant", "content": res.text or (
                "" if calls else "[my reply was cut off by the output limit before anything was kept]")}
            if calls:
                entry["tool_calls"] = [{"id": c["id"], "type": "function",
                                        "function": {"name": c["name"], "arguments": _valid_json_args(c["args"])}}
                                       for c in calls]
            history.append(entry)
            if not calls:
                if self.mode == "goal" and not self.goal_finished and nudges < GOAL_NUDGES:
                    nudges += 1
                    history.append({"role": "user", "content": (
                        "[CantoCode: the goal isn't marked as done yet. If it is fully finished and verified, "
                        "call goal_done. Otherwise continue with the next milestone now — don't wait for the "
                        "user. Use ask_user only for a decision you really can't make yourself.]")})
                    self.cc._save(self.th)
                    continue
                if self.mode in ("build", "goal") and self._keep_working(res):
                    self.cc._save(self.th)
                    continue
                if self.mode != "side" and await self._stop_hooks():
                    continue
                if self.prun is not None and await self._persistent_next(res, steps):
                    continue
                return
            nudges = 0
            self._keep_going = 0
            from core import tool_outputs
            outputs = await self._run_calls(calls)
            stop_now = False
            if detector is not None and outputs:
                for c, output in zip(calls, outputs):
                    detector.tool(c["name"], _parse_args(c["args"], None) if isinstance(c["args"], str) else c["args"],
                                  c.get("_ok", True), output)
                detector.round_done()
                reason = detector.pattern()
                if reason:
                    log.warning("[CANTOCODE] looks stuck (%d): %s", detector.nudged + 1, reason)
                    if not detector.nudged:
                        outputs[-1] = f"{outputs[-1]}\n\n{_stuck.nudge_note(reason)}"
                    else:
                        stop_now = True
                        wrap_note = (f"[CantoCode: you are still stuck ({reason}). Stop calling tools. Tell the "
                                     "user what you finished, what blocks you, and what you'd need to go on.]")
                    detector.nudged += 1
            for c, output in zip(calls, outputs):
                # over the cap the full output is saved to a file the agent can
                # read again (core/tool_outputs.py) instead of being dropped
                history.append({"role": "tool", "tool_call_id": c["id"],
                                "content": tool_outputs.spill(output, c["name"], c["id"], cap=TOOL_RESULT_CLIP,
                                                              reader="read_file")})
            steps += 1
            self._budget_info = None if (self.mode == "goal" or self.prun is not None) else (steps, limit)
            self.cc._save(self.th)
            if stop_now:
                break
            if (self.mode == "goal" or self.prun is not None) and steps % GOAL_SEGMENT == 0:
                await self._maybe_compact(force=True)
        history.append({"role": "user", "content": wrap_note})
        res = await self._ask_model(None)
        history.append({"role": "assistant", "content": res.text or ""})

    async def _run_calls(self, calls: list[dict]) -> list[str]:
        """Run one reply's tool calls. Neighbouring read-only calls
        (PARALLEL_SAFE) run at the same time; the rest one by one, in order.
        Outputs come back in the order the model asked for them."""
        out: list[str] = [""] * len(calls)
        i = 0
        while i < len(calls):
            batch = [i]
            if calls[i]["name"] in PARALLEL_SAFE:
                j = i + 1
                while j < len(calls) and calls[j]["name"] in PARALLEL_SAFE and len(batch) < MAX_PARALLEL:
                    batch.append(j)
                    j += 1
            if len(batch) == 1:
                out[i] = await self._run_tool(calls[i])
            else:
                results = await asyncio.gather(*(self._run_tool(calls[k]) for k in batch), return_exceptions=True)
                for k, r in zip(batch, results):
                    if isinstance(r, asyncio.CancelledError):
                        raise r
                    out[k] = f"ERROR: {type(r).__name__}: {r}" if isinstance(r, BaseException) else r
            i += len(batch)
        return out

    def _keep_working(self, res: "StreamResult") -> bool:
        """The model answered without a tool call, which ends the turn. Some
        models do that mid-task ("Next, I'll create the screens.") — send them
        back to work instead of stopping. True when a reminder was added."""
        reason = ""
        text = (res.text or "").strip()
        tail = text[-400:]
        open_todos = [t["content"] for t in _todos() if t["status"] in ("pending", "in_progress")]
        if res.finish == "length" and text and not res.calls and len(text) > 200:
            # a long written answer (summary, explanation) ran out of room: the
            # text so far is kept, so ask for the rest rather than a redo
            if self._keep_going_total >= KEEP_GOING_TOTAL + 2:
                return False
            self._keep_going_total += 1
            self.th["history"].append({"role": "user", "content": (
                "[CantoCode: your last message was cut off by the output limit. Continue it from the exact "
                "point where it stopped — don't repeat what you already wrote and don't start over.]")})
            return True
        if res.finish == "length":
            reason = ("your reply hit the output limit and was cut off, so the unfinished part (including any "
                      "half-written tool call) was lost. Don't resend the same big call: split big programs into "
                      "several files, or write a file in parts of under ~250 lines (write_file the first part, "
                      "then edit_file to add the rest)")
        elif not text:
            reason = "you sent an empty reply"
        elif HANDOVER_RE.search(tail):
            reason = ""
        elif PROMISE_RE.search(tail):
            reason = "your last message says what you'll do next, but you didn't do it"
        elif open_todos:
            reason = ("your to-do list still has unfinished steps: " + "; ".join(open_todos[:6])
                      + ". Finish them, or mark the ones that no longer apply as cancelled")
        if not reason and self._app_changed and self._preview_rounds < PREVIEW_ROUNDS and self._wants_preview():
            self._preview_rounds += 1
            self._app_changed = False
            self.th["history"].append({"role": "user", "content": (
                "[CantoCode: you changed the mobile app this turn but haven't shown it since. Call phone_preview "
                "now so the user sees the update on the phone, and fix any error it reports before finishing.]")})
            return True
        if not reason or self._keep_going >= KEEP_GOING_ROUNDS or self._keep_going_total >= KEEP_GOING_TOTAL:
            return False
        self._keep_going += 1
        self._keep_going_total += 1
        log.info("[CANTOCODE] reply ended mid-task (%s) — sending the agent back to work", reason[:80])
        self.th["history"].append({"role": "user", "content": (
            f"[CantoCode: the task isn't finished — {reason}. Don't describe the next step; do it now by "
            "calling the right tool, and keep going until everything the user asked for is done and checked. "
            "Only then give your final summary. If you really need the user, call ask_user.]")})
        return True

    # ── Persistent mode (core/persistent.py) ─────────────────────────────
    def _persistent_start(self):
        if self.turn.get("effort") != "persistent" or self.mode not in ("build", "goal"):
            return
        from core import persistent
        if not persistent.enabled():
            return
        tid = self.th["id"]
        if not persistent.eligible(self.model):
            self.th["history"].append({"role": "user", "content": (
                "[CantoCode: Persistent mode needs a stronger model than this free one, so this turn runs at Ultra "
                "effort. Mention that in one line at the end of your answer.]")})
            return
        saved = self.th.get("persistent_state") or {}
        resume = saved if (self.turn.get("resumed") and saved.get("status") == "active"
                           and float(saved.get("deadline") or 0) > time.time() + 60) else None
        if self.turn.get("resumed") and resume is None:
            return                          # its time ran out while CantoWork was closed
        opts = self.th.get("persistent_opts") or {}

        def store(data, th=self.th):
            th["persistent_state"] = data

        def status(info, cc=self.cc, tid=tid):
            try:
                asyncio.get_running_loop().create_task(cc.broadcast({"type": "persistent", "threadID": tid, **info}))
            except RuntimeError:
                pass
            if cc.turns.get(tid) is not None:
                cc.turns[tid]["persistent"] = info

        self.prun = persistent.start(f"cc:{tid}", None, str(opts.get("budget") or ""), opts.get("cap"),
                                     resume=resume, input_fn=lambda: bool(self.cc.queued.get(tid)),
                                     status_fn=status, store_fn=store)
        self.prun.run_ids.append("cc-" + str(self.msg.get("id") or ""))

    async def _persistent_next(self, res: "StreamResult", steps: int) -> bool:
        """The model answered without a tool call: in Persistent mode, rest or
        wait as needed, then wake it again. False = the turn ends."""
        from core import persistent
        run = self.prun
        text = (res.text or "").strip()
        if run.limit_reason():
            return False
        idle = persistent.is_idle_reply(text)
        if idle:            # "[[idle]]" isn't for the user: take it off the message
            parts = self.msg.get("parts") or []
            for i in range(len(parts) - 1, -1, -1):
                if parts[i].get("type") == "text":
                    if persistent.is_idle_reply(parts[i].get("text") or ""):
                        parts.pop(i)
                        await self.cc.broadcast({"type": "message", "threadID": self.th["id"], "message": self.msg})
                    break
            shown = False
        else:
            shown = await run.deliver(persistent.strip_idle(text))     # desktop / phone note; already on screen
        worked = steps > self._steps_at_wake
        answered_user = run.last_wake_steer or run.wakes == 0
        if idle or (run.wakes and not worked and not answered_user):
            why = await run.wait(max(0.0, run.remaining()), idle=True)
        elif run.wakes and not shown and not answered_user:
            run.recheck_streak += 1
            why = await run.wait(run.recheck_wait())
        else:
            run.recheck_streak = 0
            why = "time"
        if why in ("stop", "deadline") or run.limit_reason():
            return False
        waiting = self.cc.queued.pop(self.th["id"], [])
        steer = [{"text": t} for t, _ in waiting]
        if steer:
            run.renew()
        self._steps_at_wake = steps
        run.last_wake_steer = bool(steer)
        run.wrap_rounds = -1
        self.th["history"].append({"role": "user", "content": run.wake_note(steer)})
        run.status()
        run.save()
        self.cc._save(self.th)
        return True

    def _wants_preview(self) -> bool:
        """Mobile apps are shown on the phone after changes unless the user said not to."""
        return not self.th.get("phone_preview_off")

    async def _stop_hooks(self) -> bool:
        """turn_end hooks; True when one sends the agent back to work."""
        if self._stop_rounds >= STOP_HOOK_ROUNDS:
            return False
        results = await self._hooks("turn_end", "", {})
        if not results:
            return False
        part = {"id": _pid(), "type": "tool", "tool": "hook", "input": {"event": "turn_end"},
                "status": "completed", "started": time.time(), "ended": time.time(),
                "output": "\n\n".join(f"$ {c}\n[exit {code}]\n{out}" for code, out, c in results),
                "meta": {"blocked": any(code == 2 for code, _, _ in results)}}
        await self.cc.put_part(self.th, self.msg, part)
        blocking = [(c, out) for code, out, c in results if code == 2]
        if not blocking:
            return False
        self._stop_rounds += 1
        self.th["history"].append({"role": "user", "content": (
            "[CantoCode: the project's turn_end hook says the work isn't finished yet:\n"
            + "\n".join(f"`{c}`:\n{out}" for c, out in blocking)
            + "\nFix this, then finish with your summary.]")})
        self.cc._save(self.th)
        return True

    def _background_notes(self):
        """Tell the model about background processes that finished meanwhile."""
        try:
            from skills.workbench.shell import finished_unreported
            done = finished_unreported()
        except Exception:
            done = []
        if done:
            lines = [f"{j.id} `{j.command[:120]}` {j.state}" for j in done]
            self.th["history"].append({"role": "user", "content": (
                "[CantoCode: background process update — " + "; ".join(lines)
                + ". Read their output with manage_process action=output if you need it.]")})

    async def _maybe_compact(self, force: bool = False):
        history = self.th["history"]
        if not force and _size(history) < COMPACT_AT:
            return
        try:
            await self.cc.notice(self.th, "Summarising the earlier conversation to make room…")
            if await compact_history(self.brain, self.model, history):
                self.turn["compactions"] = self.turn.get("compactions", 0) + 1
                self.cc._save(self.th)
        except Exception as e:
            log.warning("[CANTOCODE] compaction skipped: %s", e)
        finally:
            await self.cc.notice(self.th, "")

    # ── model ──────────────────────────────────────────────────────────
    def _tool_schemas(self) -> list[dict]:
        tools = self.toolbox.schemas()
        if self.mode in ("plan", "side"):
            tools = [t for t in tools if t["function"]["name"] in READ_ONLY or t["function"]["name"] == "mcp"
                     or t["function"]["name"].startswith("mcp__")]
        if self.mode != "side":
            tools.append(ASK_USER_SCHEMA)
        if self.mode == "plan":
            tools.append(EXIT_PLAN_SCHEMA)
        if self.mode == "goal":
            tools.append(GOAL_DONE_SCHEMA)
        if self.mode != "side":
            tools += [CHANGE_DIR_SCHEMA, REMEMBER_SCHEMA]
        if self.prun is not None:
            from skills.persistent_skill import SleepSkill
            tools.append(SleepSkill().get_tool_definition())
        return tools

    def _request(self) -> list[dict]:
        directory = self.th["directory"]
        # Built once per turn (and again only if the folder or mode changes), so
        # the system prompt stays byte-identical across the turn's requests and
        # the provider's prompt cache keeps working. The folder listing used to
        # be re-read every step, which changed the prompt after each new file.
        key = (directory, self.mode, self.prun is not None)
        cached = getattr(self, "_system_cache", None)
        if cached and cached[0] == key:
            return [{"role": "system", "content": cached[1]}] + _fit(self.th["history"])
        system = SYSTEM_PROMPT.format(
            directory=directory, system=f"{platform.system()} {platform.release()}",
            today=datetime.date.today().strftime("%A %d %B %Y"), listing=_listing(directory),
            project_notes=project_notes(directory), memory=memory_notes(directory),
            skills=skills_index(directory) + mcp_index(directory), mode_notes=MODE_NOTES.get(self.mode, ""),
            business=_business_block(directory))
        from core.llm_request import CONTEXT_RULE
        system += "\n\n" + CONTEXT_RULE
        if self.prun is not None:
            from core.persistent import INSTRUCTIONS
            system += "\n\n" + INSTRUCTIONS.replace("Use `notify_user` for a short update in the middle of long work "
                                                     "when the user would want to know now. Use it sparingly.\n", "")
        self._system_cache = (key, system)
        return [{"role": "system", "content": system}] + _fit(self.th["history"])

    def _candidates(self, wide: bool = False) -> list[str]:
        out = [self.model] if self.model else []
        try:
            from core.brain import GEMMA_MODELS
        except Exception:
            GEMMA_MODELS = ()
        # Closest backups first: the same model served by another provider
        # (Z.ai's GLM 4.7 Flash ↔ Cloudflare's), then the chosen provider's
        # other models, then CantoWork's usual chain.
        for m in _close_backups(self.cc, self.model):
            if m not in out and m not in GEMMA_MODELS and (wide or len(out) < FALLBACKS + 1):
                out.append(m)
        for m in self.brain._candidate_models():
            if m and m not in out and m not in GEMMA_MODELS and (wide or len(out) < FALLBACKS + 1):
                out.append(m)
        now = time.time()
        fresh = [m for m in out if self._benched.get(m, 0) <= now]
        return fresh or out

    async def _ask_model(self, tools: list[dict] | None) -> StreamResult:
        attempt = 0
        compacted = False
        while True:
            messages = self._request()
            errors: list[Exception] = []
            chosen_error: Exception | None = None
            for name in self._candidates(wide=attempt > 0):
                try:
                    res = await self._stream(name, messages, tools)
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    errors.append(e)
                    if name == self.model:
                        chosen_error = e
                    log.warning("[CANTOCODE] model %s failed: %s", name, str(e)[:200])
                    if re.search(r"per.?day|daily", str(e), re.I) and not re.search(r"per.?minute", str(e), re.I):
                        self._benched[name] = time.time() + BENCH_DAILY_SECONDS
                    elif re.search(r"429|rate.?limit|quota|overloaded", str(e), re.I):
                        self._benched[name] = time.time() + BENCH_SECONDS
                    if getattr(e, "_emitted", False):
                        await self.cc.notice(self.th, "The model's reply was cut off — trying again…")
                    continue
                if res.text.strip() or res.calls:
                    if name != self.model:
                        self.msg["model"] = name
                    self.turn["tokens"] += res.usage or (sum(len(str(m.get("content") or "")) for m in messages)
                                                         + len(res.text)) // 4
                    if attempt:
                        await self.cc.set_waiting(self.th, None)
                    return res
                if res.finish == "length":
                    # Not a broken model: it ran out of output room (usually one huge
                    # tool call whose arguments the gateway dropped). Hand it back so
                    # the loop raises the budget and asks for smaller pieces — trying
                    # other models would hit the same wall.
                    self.turn["tokens"] += res.usage or 0
                    if attempt:
                        await self.cc.set_waiting(self.th, None)
                    return res
                errors.append(RuntimeError(f"{name} sent an empty reply"))
            last = errors[-1] if errors else RuntimeError("no model is set up")
            # The conversation is too long for the model: summarise and retry once.
            if not compacted and any(re.search(r"context|too long|maximum.*tokens", str(e), re.I) for e in errors):
                compacted = True
                try:
                    if await compact_history(self.brain, self.model, self.th["history"], keep=8):
                        continue
                except Exception as e:
                    log.warning("[CANTOCODE] emergency compaction failed: %s", e)
            if errors and all(resilience.classify(e) == "fatal" for e in errors):
                await self.cc.set_waiting(self.th, None)
                raise RuntimeError(f"No model could answer: {last}")
            delay = resilience.backoff(attempt, last)
            # Name the model the user picked and what it said, not whichever
            # backup happened to fail last
            shown = chosen_error or last
            reason = resilience.short_reason(shown)
            if chosen_error is not None:
                reason = f"{_model_label(self.cc, self.model)}: {_failure_words(chosen_error)}"
                if len(errors) > 1:
                    reason += " (backups too)"
            await self.cc.set_waiting(self.th, {"reason": reason,
                                                "until": time.time() + delay, "attempt": attempt + 1,
                                                "detail": "\n".join(str(e)[:300] for e in errors[:4])})
            await resilience.wait_out(delay, key=f"cc:{self.th['id']}")
            attempt += 1

    _NO_EFFORT: set = set()            # models whose provider rejected the reasoning-effort field
    _NO_CACHE: set = set()             # …rejected cache_control
    _NO_USAGE: set = set()             # …rejected stream_options

    def _effort_kwargs(self, client, name: str, api_model: str) -> dict:
        """Reasoning effort for the level picked in the composer (same mapping as CantoWork)."""
        from core.brain import EFFORT_LEVELS, _REASONING_HINTS
        eff = self.turn.get("effort") or "medium"
        if eff == "medium" or eff not in EFFORT_LEVELS or name in self._NO_EFFORT:
            return {}
        api = EFFORT_LEVELS[eff]["api"]
        if api is None:                      # auto: the Auto model's router decides; others run as medium
            return {}
        if "openrouter" in str(getattr(client, "base_url", "")):
            return {"extra_body": {"reasoning": {"effort": api}}}
        if any(h in api_model.lower() for h in _REASONING_HINTS):
            return {"reasoning_effort": api}
        return {}

    async def _stream(self, name: str, messages: list[dict], tools: list[dict] | None) -> StreamResult:
        client, api_model = self.brain._get_client_and_model(name)
        from core import llm_request
        # the turn budget rides at the end of the request (core/llm_request.py),
        # and Claude models get cache breakpoints on the stable prefix
        info = getattr(self, "_budget_info", None)
        context = llm_request.context_block([llm_request.budget_line(*info)]) if info else ""
        cache = (llm_request.wants_cache_control(api_model) and name not in self._NO_CACHE
                 and getattr(config_module(), "PROMPT_CACHING", True))
        want_usage = name not in self._NO_USAGE
        on_openrouter = "openrouter" in str(getattr(client, "base_url", ""))
        effort = self._effort_kwargs(client, name, api_model)

        def make(with_cache: bool, with_usage: bool, with_effort: bool) -> dict:
            kw = {"model": api_model, "messages": llm_request.build(messages, context, cache=with_cache),
                  "max_tokens": getattr(self, "_budget", MAX_TOKENS), "temperature": 0.2, "stream": True}
            if tools:
                kw["tools"] = tools
                kw["tool_choice"] = "auto"
            if with_usage:
                kw["stream_options"] = {"include_usage": True}
            body = {"usage": {"include": True}} if on_openrouter else {}
            if with_effort:
                for k, v in effort.items():
                    if k == "extra_body":
                        body.update(v)
                    else:
                        kw[k] = v
            if body:
                kw["extra_body"] = body
            return kw

        res = StreamResult()
        text_part = think_part = None
        usage_seen = None
        try:
            try:
                stream = await client.chat.completions.create(**make(cache, want_usage, True))
            except Exception as e:
                # a provider that doesn't know an optional field answers 400/422:
                # drop cache/usage first, then the reasoning-effort field
                if getattr(e, "status_code", None) not in (400, 422):
                    raise
                if cache or want_usage:
                    if cache:
                        self._NO_CACHE.add(name)
                    if want_usage:
                        self._NO_USAGE.add(name)
                    try:
                        stream = await client.chat.completions.create(**make(False, False, True))
                    except Exception as e2:
                        if getattr(e2, "status_code", None) not in (400, 422) or not effort:
                            raise
                        self._NO_EFFORT.add(name)
                        stream = await client.chat.completions.create(**make(False, False, False))
                elif effort:
                    self._NO_EFFORT.add(name)
                    stream = await client.chat.completions.create(**make(False, False, False))
                else:
                    raise
            async for chunk in stream:
                usage = getattr(chunk, "usage", None)
                if usage:
                    usage_seen = usage
                if usage and getattr(usage, "total_tokens", None):
                    res.usage = int(usage.total_tokens)
                if not chunk.choices:
                    continue
                if getattr(chunk.choices[0], "finish_reason", None):
                    res.finish = str(chunk.choices[0].finish_reason).lower()
                delta = chunk.choices[0].delta
                if delta is None:
                    continue
                extra = getattr(delta, "model_extra", None) or {}
                thinking = (getattr(delta, "reasoning_content", None) or extra.get("reasoning_content")
                            or extra.get("reasoning"))
                if isinstance(thinking, str) and thinking:
                    if think_part is None or text_part is not None:
                        think_part = {"id": _pid(), "type": "reasoning", "text": ""}
                        text_part = None
                        await self.cc.put_part(self.th, self.msg, think_part)
                    res.emitted = True
                    await self.cc.part_delta(self.th, self.msg, think_part, thinking)
                if delta.content:
                    if text_part is None:
                        text_part = {"id": _pid(), "type": "text", "text": ""}
                        await self.cc.put_part(self.th, self.msg, text_part)
                    res.emitted = True
                    res.text += delta.content
                    await self.cc.part_delta(self.th, self.msg, text_part, delta.content)
                for tc in delta.tool_calls or []:
                    idx = tc.index if tc.index is not None else len(res.calls)
                    slot = res.calls.setdefault(idx, {"id": "", "name": "", "args": ""})
                    if tc.id:
                        slot["id"] = tc.id
                    fn = tc.function
                    if fn is not None:
                        if fn.name:
                            slot["name"] = fn.name if not slot["name"] else slot["name"]
                        if fn.arguments:
                            slot["args"] += fn.arguments
        except Exception as e:
            e._emitted = res.emitted
            if res.emitted:   # a half-written reply is replaced by the retry
                for p in (text_part, think_part):
                    if p is not None:
                        p["text"] = (p.get("text") or "") + " …(interrupted)"
                        await self.cc.put_part(self.th, self.msg, p)
            raise
        for i, c in res.calls.items():
            c["id"] = c["id"] or f"call_{_pid()}"
        res.calls = {i: c for i, c in res.calls.items() if c["name"]}
        if usage_seen is not None:
            try:
                from core import usage as _usage
                _usage.record(name, usage_seen, purpose="code", run_id="cc-" + str(self.msg.get("id") or ""),
                              chat_id=self.th.get("id", ""), source="cantocode")
            except Exception:
                pass
        return res

    # ── tools ──────────────────────────────────────────────────────────
    def _abs(self, path: str) -> str:
        return runtime.resolve_path(path, self.th["directory"])

    async def _run_tool(self, call: dict) -> str:
        name = call["name"]
        args = _parse_args(call["args"], self.brain)
        args.pop("user_confirmed", None)
        part = {"id": _pid(), "type": "tool", "tool": name, "input": args, "status": "running",
                "output": "", "meta": {}, "started": time.time()}
        await self.cc.put_part(self.th, self.msg, part)

        # The arguments never arrived (or arrived half-written). This happens
        # when the reply hits the output limit mid tool call: some providers
        # then drop the arguments entirely. Running the tool would only say
        # "path is required" and the model retries the same oversized call.
        missing = [k for k in (getattr(self, "_required", {}) or {}).get(name, []) if k not in args]
        if missing:
            cut = getattr(self, "_last_finish", "") == "length" or not (call["args"] or "").strip() \
                or (name in EDIT_TOOLS and not args)
            if cut:
                text = (f"ERROR: this {name} call arrived without its arguments ({', '.join(missing)} missing) — "
                        f"your reply was cut off by the output limit (~{MAX_TOKENS} tokens) before the call was "
                        "finished, so nothing was done. Don't resend the same call. Make each call much smaller: "
                        "split big files into several modules, or write_file the first ~250 lines and add the rest "
                        "with further edit_file calls (each under ~250 lines).")
            else:
                text = f"ERROR: {name} is missing required argument(s): {', '.join(missing)}."
            part.update(status="error", output=text, ended=time.time())
            await self.cc.put_part(self.th, self.msg, part)
            return text

        if name in LOOP_TOOLS:
            ok, text, meta = await self._loop_tool(name, args, part)
            part.update(status="completed" if ok else "error", output=runtime.clip(text, 20_000),
                        meta=meta, ended=time.time())
            await self.cc.put_part(self.th, self.msg, part)
            return text

        read_only = name in READ_ONLY and (name != "skill" or str(args.get("action") or "list") in READ_ONLY_SKILL)
        if name == "mcp":
            read_only = str(args.get("action") or "list") in READ_ONLY_MCP
        elif name.startswith("mcp__"):
            read_only = bool((self.toolbox.mcp_direct().get(name) or ("", {}))[1].get("read_only"))
        if self.mode in ("plan", "side") and not read_only:
            text = ("Not available right now: this is read-only (plan mode or a side question). "
                    + ("Call exit_plan_mode with your plan to get every tool back." if self.mode == "plan" else ""))
            part.update(status="error", output=text, ended=time.time())
            await self.cc.put_part(self.th, self.msg, part)
            return text

        allowed, confirmed = await self._approve(name, args)
        if not allowed:
            text = "The user declined this action. Don't retry it — find another way or explain what is blocked."
            part.update(status="error", output="Declined by the user.", ended=time.time())
            await self.cc.put_part(self.th, self.msg, part)
            return text
        if confirmed:
            args = dict(args, user_confirmed=True)

        # {{wallet:NAME}}: ask once, then fill the value in only for the tool itself
        from core import wallet
        used = wallet.deep_placeholders(args)
        if used:
            hit = wallet.approval_hit(used, name)
            if not await self.cc.ask(self.th, "command", hit["label"].lower(), hit["detail"], risky=hit["reason"]):
                text = "The user declined to use those Wallet secrets. Don't retry; ask how they'd like to proceed."
                part.update(status="error", output="Declined by the user.", ended=time.time())
                await self.cc.put_part(self.th, self.msg, part)
                return text
            try:
                args = wallet.deep_fill(args)
            except wallet.WalletError as e:
                part.update(status="error", output=str(e), ended=time.time())
                await self.cc.put_part(self.th, self.msg, part)
                return f"ERROR: {e}"

        before = None
        target = self._abs(args["path"]) if name in EDIT_TOOLS and args.get("path") else ""
        if target:
            self.cc.snapshot(self.th["id"], target)
            before = _read(target)

        for code, out, cmd in await self._hooks("before_tool", name, args):
            if code == 2:
                text = f"A before_tool hook blocked this call (`{cmd}`):\n{out or '(no reason given)'}"
                part.update(status="error", output=text, ended=time.time())
                await self.cc.put_part(self.th, self.msg, part)
                return text

        ok, text, meta = await self.toolbox.call(name, args)
        text = wallet.mask(text) if isinstance(text, str) else text
        call["_ok"] = bool(ok)          # read by the stuck detector in run()

        for code, out, cmd in await self._hooks("after_tool", name, args):
            if code or out:
                text += f"\n\n[after_tool hook `{cmd}` · exit {code}]\n{out}"

        if target:
            after = _read(target)
            if after != before:
                diff = list(difflib.unified_diff((before or "").splitlines(keepends=True),
                                                 (after or "").splitlines(keepends=True), n=2))
                meta.update(existed=before is not None,
                            additions=sum(1 for l in diff if l.startswith("+") and not l.startswith("+++")),
                            deletions=sum(1 for l in diff if l.startswith("-") and not l.startswith("---")),
                            diff=wallet.mask("".join(diff[2:])[:40_000]))
        if name == "run_command":
            m = re.search(r"\[exit (-?\d+)", text[:400]) or re.search(r"exited with code (-?\d+)", text[:400])
            if m:
                meta["exit"] = int(m.group(1))
            m = re.search(r"moved to the background as (p\d+)", text[:300])
            if m:
                meta["background"] = m.group(1)
        if name == "todo":
            meta["todos"] = _todos()
            self.th["todos"] = _raw_todos()          # kept with the thread, so the next turn has it
        if name in EDIT_TOOLS and ok:
            self._fails.clear()
        elif name in ("run_command", "run_python") and not ok:
            text += self._repeat_warning(text)
        if name == "phone_preview":
            self._app_changed = False
        elif not self._app_changed and (name in EDIT_TOOLS or (name == "run_command" and re.search(
                r"\b(?:npm|npx|yarn|pnpm|bun)\b.*\b(?:install|add|remove|uninstall)\b",
                str(args.get("command") or "")))):
            self._app_changed = self._is_mobile()
        part.update(status="completed" if ok else "error", output=runtime.clip(text, 20_000),
                    meta=meta, ended=time.time())
        await self.cc.put_part(self.th, self.msg, part)
        return text

    def _repeat_warning(self, text: str) -> str:
        """Agents (weak models especially) re-run the same failing check over and
        over, sometimes with cache clearing in front. Same error, nothing edited
        in between = say so plainly."""
        body = re.sub(r"\[exit -?\d+ · [^\]]*\]", "", text)               # drop the timing header
        body = re.sub(r"\d+(?:\.\d+)?s\b", "", body)
        sig = re.sub(r"\s+", " ", body).strip()[:600]
        if not sig:
            return ""
        n = self._fails[sig] = self._fails.get(sig, 0) + 1
        if n < 2:
            return ""
        return (f"\n\n[CantoCode: this is the SAME error you already got {n - 1} time(s), and no file was changed in "
                "between — running it again (or clearing caches first) will not change the result. Stop re-running "
                "it. Open the files and lines the error names with read_file, fix the code with edit_file, and "
                "only then run the check again." + (" If you're stuck, try a different approach or call ask_user."
                                                     if n >= 4 else "") + "]")

    def _is_mobile(self) -> bool:
        try:
            from core.cantocode.mobile import detect
            return bool(detect(self.th["directory"]))
        except Exception:
            return False

    async def _hooks(self, event: str, name: str, args: dict) -> list:
        try:
            return await self.hooks.run(event, name, args)
        except Exception as e:
            log.warning("[CANTOCODE] %s hooks failed: %s", event, e)
            return []

    async def _change_directory(self, args: dict) -> tuple[bool, str, dict]:
        th = self.th
        raw = str(args.get("path") or "").strip()
        stack = th.setdefault("dir_history", [])
        old = th["directory"]
        going_back = raw in ("-", "back", "previous")
        if going_back:
            if not stack:
                return False, "There's no previous folder to go back to.", {}
            target = stack[-1]
        elif not raw:
            return False, "path is required.", {}
        else:
            target = runtime.resolve_path(raw, old if os.path.isdir(old) else None)
        if not os.path.isdir(target):
            if args.get("create") and not going_back:
                try:
                    os.makedirs(target, exist_ok=True)
                except OSError as e:
                    return False, f"Couldn't create {target}: {e}", {}
            else:
                return False, (f"Folder not found: {target}. Pass create=true to make it for a new project, or "
                               "look for where the project went first."), {}
        if os.path.normcase(os.path.abspath(target)) == os.path.normcase(os.path.abspath(old)):
            return True, f"Already working in {target}.", {"directory": target}
        if going_back:
            stack.pop()
        elif os.path.isdir(old) and not args.get("relocated"):
            stack.append(old)
            del stack[:-20]
        await self.cc.move_thread(th, target)
        self.hooks = self._make_hooks()
        back = f" To return, call change_directory path='-' (back to {stack[-1]})." if stack else ""
        return True, (f"Now working in {target} (was {old}). Every tool and relative path starts here, and this "
                      f"chat now sits under this project.{back}\n{_listing(target)}{project_notes(target)[:4000]}"), \
            {"directory": target, "previous": old}

    def _remember(self, args: dict) -> tuple[bool, str, dict]:
        note = re.sub(r"\s+", " ", str(args.get("note") or "")).strip()
        if not note:
            return False, "note is required.", {}
        scope = "user" if str(args.get("scope") or "") == "user" else "project"
        path = dict(memory_paths(self.th["directory"])).get(scope)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            existing = Path(path).read_text(encoding="utf-8") if os.path.isfile(path) else ""
            if note.lower() in existing.lower():
                return True, f"Already in memory ({path}).", {"path": path}
            with open(path, "a", encoding="utf-8") as f:
                f.write(("" if not existing or existing.endswith("\n") else "\n")
                        + f"- {note} ({datetime.date.today().isoformat()})\n")
        except OSError as e:
            return False, f"Couldn't save to {path}: {e}", {}
        return True, f"Saved to {scope} memory ({path}).", {"path": path, "scope": scope}

    async def _judge_goal(self, args: dict) -> str:
        """A judge model checks goal_done against the goal (core/goal.py).
        Returns why it isn't done yet, or '' to accept."""
        import config as _config
        if not getattr(_config, "GOAL_MODE", True) or not getattr(self, "brain", None):
            return ""
        from core import goal, quick_llm
        judge = getattr(self, "_goal_judge", None)
        if judge is None:
            goal_text = ""
            for m in reversed(self.th["history"]):
                c = m.get("content")
                if m.get("role") == "user" and isinstance(c, str) and c.strip() and not c.lstrip().startswith("["):
                    goal_text = c
                    break
            judge = self._goal_judge = goal.Goal(goal_text or "(see the steps)")
        if judge.checks >= goal.MAX_CHECKS:
            return ""                     # enough checks: let it finish and report what's left
        steps = quick_llm.transcript(self.th["history"][-120:], tool_clip=300, text_clip=800,
                                     limit=20_000).splitlines()
        claim = f"{args.get('summary') or ''}\nRemaining: {args.get('remaining') or 'nothing'}"
        try:
            verdict = await judge.judge(self.brain, steps, [], claim)
        except Exception as e:
            log.debug("[CANTOCODE] goal judge failed: %s", e)
            return ""
        if judge.done or verdict.get("score") is None:
            return ""
        return judge.continue_note(verdict).replace("CantoWork", "CantoCode") + \
            " Call goal_done again once these are done."

    async def _loop_tool(self, name: str, args: dict, part: dict) -> tuple[bool, str, dict]:
        if name == "sleep":
            if self.prun is None:
                return False, "sleep is only available in Persistent mode.", {}
            from skills.persistent_skill import SleepSkill
            from core import persistent
            token = persistent._current.set(self.prun)
            try:
                r = await SleepSkill().execute(**{k: v for k, v in args.items() if k in ("duration_ms", "reason")})
            finally:
                persistent._current.reset(token)
            return r.success, (r.data if r.success else r.error), {}
        if name == "change_directory":
            return await self._change_directory(args)
        if name == "remember":
            return self._remember(args)
        if name == "goal_done":
            rejected = await self._judge_goal(args)
            if rejected:
                return False, rejected, {}
            self.goal_finished = True
            return True, "Goal marked as done. Now give the user your final summary.", {}
        if name == "exit_plan_mode":
            if self.mode != "plan":
                return True, "Plan mode is already off — go ahead and build.", {}
            plan = str(args.get("plan") or "").strip()
            req = {"title": "Ready to build this plan?", "plan": plan[:20_000], "questions": [{
                "id": "q1", "question": "Approve this plan?", "header": "Plan",
                "options": [{"label": "Approve and build", "description": "CantoCode starts making the changes."},
                            {"label": "Keep planning", "description": "Stay read-only and refine the plan."}],
                "multi_select": False, "allow_other": True,
                "placeholder": "Or tell CantoCode what to change in the plan"}]}
            answer = await self.cc.question(self.th, req, part)
            picked = ((answer.get("answers") or {}).get("q1") or {})
            typed = str(picked.get("text") or "").strip()
            if "Approve and build" in (picked.get("selected") or []):
                self.mode = "build"
                return True, ("The user approved the plan" + (f' and added: "{typed}"' if typed else "")
                              + ". Plan mode is off and every tool is available — build it now, keeping a "
                                "to-do list."), {"approved": True, "answer": answer}
            return True, ("The user did not approve the plan yet. "
                          + (f'Their feedback: "{typed}". ' if typed else "")
                          + "Stay in plan mode, refine the plan and call exit_plan_mode again."), {"answer": answer}
        # ask_user
        questions = normalize_questions(args)
        if not questions:
            return False, "ask_user needs at least one question.", {}
        req = {"title": str(args.get("title") or "").strip()[:80], "questions": questions}
        answer = await self.cc.question(self.th, req, part)
        return True, answers_text(questions, answer), {"answer": answer, "questions": questions}

    async def _approve(self, name: str, args: dict) -> tuple[bool, bool]:
        """→ (go ahead, the user explicitly approved a flagged action)."""
        if name in COMMAND_TOOLS:
            src = args.get("command") if name == "run_command" else args.get("code")
            verdict = safety.check_command(src or "") if name == "run_command" else safety.check_python(src or "")
            title = "run a command" if name == "run_command" else "run Python code"
            if verdict.risky:
                ok = await self.cc.ask(self.th, "command", title, str(src or ""), risky=verdict.reason)
                return ok, ok
            return await self.cc.ask(self.th, "command", title, str(src or "")), False
        if name in EDIT_TOOLS:
            path = self._abs(args.get("path") or "")
            return await self.cc.ask(self.th, "edit", "edit files", path), False
        if name == "start_server":
            return await self.cc.ask(self.th, "command", "start a server", str(args.get("command") or "")), False
        if name == "skill" and str(args.get("action") or "") in ("install", "create", "remove"):
            action = str(args["action"])
            what = args.get("source") or args.get("name") or ""
            return await self.cc.ask(self.th, "edit", f"{action} a skill", str(what)), False
        if name == "prospector" and str(args.get("action") or "").lower() in ("approve", "send"):
            action = str(args.get("action")).lower()
            if action == "approve":
                from core.prospecting import outreach
                ids = args.get("ids") or []
                rows = outreach.list_outbox("pending", 500)
                rows = rows if ids in ("all", ["all"]) else [r for r in rows if r["id"] in ids]
                detail = "\n\n".join(f"To: {r['to_email']}\nSubject: {r['subject']}\n\n{r['body']}" for r in rows)
                ok = await self.cc.ask(self.th, "command", f"approve {len(rows)} outreach email(s)",
                                       detail or "(no matching pending emails)", risky="emails will be sent to real people")
            else:
                ok = await self.cc.ask(self.th, "command", "send approved outreach emails",
                                       "Send the approved emails in the Prospector outbox.",
                                       risky="emails will be sent to real people")
            return ok, ok
        return True, False


def _pid() -> str:
    from core.cantocode.harness import new_id
    return new_id("p")


def _read(path: str) -> str | None:
    try:
        if os.path.isfile(path) and os.path.getsize(path) <= 2_000_000:
            return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        pass
    return None


def _raw_todos() -> list[dict]:
    from skills.workbench import planning
    return [dict(i) for i in planning._lists.get(runtime.session_key(), [])]


def _todos() -> list[dict]:
    from skills.workbench import planning
    names = {"done": "completed", "in_progress": "in_progress", "cancelled": "cancelled"}
    return [{"content": i["text"], "status": names.get(i["status"], "pending")}
            for i in planning._lists.get(runtime.session_key(), [])]


if sys.platform != "win32":
    # Same agent, Mac shell: tell it the truth about where commands run.
    SYSTEM_PROMPT = SYSTEM_PROMPT.replace(
        "- Commands run in Windows PowerShell 5.1 unless you pass shell='cmd' or 'bash': quote paths with spaces or "
        "brackets (\"src/app/(tabs)\"), chain with ';' (there is no '&&'), and remember Remove-Item on a missing path "
        "is an error.",
        "- Commands run in zsh on macOS (BSD tools: `sed -i ''`, no GNU-only flags; `open` opens files and URLs). "
        "Quote paths with spaces or brackets (\"src/app/(tabs)\"); chain with '&&'.")
