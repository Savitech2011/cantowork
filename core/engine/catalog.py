"""
CantoWork Engine — catalog

Policy shared by the workbench tools: how long each may run, which ones a
message from someone else's chat may use, and the short guide added to the
system prompt so the model picks the right tool.
"""

import os

# Tools a message from someone else's chat (Discord, Telegram, other people's
# WhatsApp DMs) may still use. Everything else on the workbench is owner-only
# unless ENGINE_ALLOW_REMOTE_SYSTEM_TOOLS is set.
REMOTE_SAFE = {"todo"}

# Seconds the orchestrator waits for each tool. Commands enforce their own,
# shorter timeouts inside; these are the outer safety net.
TIMEOUTS = {
    "run_command": 660,
    "manage_process": 120,
    "run_python": 660,
    "spawn_subagent": 1500,
    "consult_models": 300,
    "ask_expert": 300,
    "browser_control": 180,
    "analyze_video": 300,
    "edit_media": 1800,
    "export_video_project": 3600,
}
DEFAULT_TIMEOUT = 120

PROMPT_HINT = (
    "--- WORKBENCH ---\n"
    "Files: read_file (paged, with line numbers), search_files (text or file names), "
    "edit_file (exact find-and-replace edits) and write_file (new or fully rewritten "
    "files); manage_files moves, copies, deletes, organises and opens files.\n"
    "Running things: run_command runs a shell command ("
    + ("PowerShell" if os.name == "nt" else "zsh") + " by default; "
    "background=true for servers and long jobs, then manage_process to read output or "
    "stop them); run_python runs a Python snippet.\n"
    "Bigger jobs: plan multi-step work with todo and keep it updated; spawn_subagent "
    "hands self-contained sub-tasks to helper agents (several can run in parallel); "
    "consult_models gets independent answers from several models for hard questions; "
    "ask_expert gets one second opinion from the strongest configured model when you are stuck "
    "or before a big decision.\n"
    "Web: default_web_search reads pages and searches. To DO something on a website or in an app "
    "(open, search on a site, click, play, fill in), call control_computer once with the whole goal: it works "
    "in the user's own open browser and apps.\n"
    "If a tool says an action needs confirmation, show the user exactly what will run "
    "and only retry with user_confirmed=true after they say yes.\n"
)
