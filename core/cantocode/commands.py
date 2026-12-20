"""
CantoCode slash commands.

Typing "/" in the CantoCode prompt box opens this list. Some commands are
handled by the app itself (/new, /model, /undo, /btw …); the ones here turn
into a full instruction for the agent, plus the mode the turn runs in:

  build   the normal mode: every tool
  plan    read-only until the user approves the plan in a choice card
  goal    long-horizon: keeps going across many steps (and rate limits)
          until the agent reports the goal as done

The UI gets the list from /api/cantocode/commands, so the two never drift.
"""

from __future__ import annotations

# name -> (one-line description, argument hint, mode, instruction for the agent)
# "{args}" in an instruction is replaced by whatever the user typed after the
# command; "{args_or}" falls back to the text in brackets when nothing was typed.
_AGENT = {
    "doctor": (
        "Full health check of the project: find problems, fix them, report",
        "optional focus",
        "build",
        """Run a full, deep health check of this project and fix what you find. {args_or[Check every part of it.]}

Work through it in this order and keep a to-do list as you go:
1. Map the project: languages, frameworks, entry points, how it is built, run and tested. Read the README and \
config files (package.json, pyproject/requirements, build scripts, CI config).
2. Toolchain: check the needed runtimes and package managers are installed and dependencies are installed and \
consistent (lockfiles, missing or unused packages, known-vulnerable versions where a quick audit command exists).
3. Static checks: run the project's own linters, type checkers and formatters if it has them; otherwise use the \
standard ones for the language when available (don't install new global tools without asking).
4. Build: run the build. Fix errors; note warnings that matter.
5. Tests: run the test suite. Fix failing tests when the bug is in the code; flag tests that are wrong.
6. Run it: if it is an app or site, start it with start_server, open it in the browser, click through the main \
flows, check the console and failed requests, and take a screenshot.
7. Code review pass: look for real bugs (unhandled errors, race conditions, broken edge cases, security issues \
such as injection, secrets in code, unsafe input handling), dead code and obvious performance problems.
8. Fix every bug you are confident about, smallest safe change each time, and re-run the checks after fixing.

End with a short report: what you checked, what you fixed (file by file), what still fails, and a ranked list of \
suggested improvements you did not make. Use ask_user before any risky or broad change (deleting things, \
upgrading major versions, rewriting large parts).""",
    ),
    "debug": (
        "Deep debugging session: reproduce, find the root cause, fix, prove it",
        "what's wrong",
        "build",
        """Start a deep debugging session. The problem: {args_or[not described yet — first use ask_user to ask what is going wrong (with a few likely options and a field to describe it), then continue.]}

Work like a senior engineer, step by step, keeping a to-do list:
1. Reproduce: find or write the smallest command, test or browser flow that shows the bug. Don't fix anything \
you haven't seen fail.
2. Gather evidence: read the code on the failing path, logs, stack traces, server_logs and browser_console. Add \
temporary logging or a failing test where that helps.
3. Hypothesise: list the likely root causes and rule them out one at a time with evidence — not guesses.
4. Fix the root cause, not the symptom. Keep the change minimal.
5. Prove it: re-run the reproduction (it must pass now), run the related tests, and add a regression test when \
the project has tests.
6. Clean up any temporary logging.
Long builds or servers: run them in the background and use wait instead of blocking.
Finish with: the root cause in one or two sentences, the fix, and how you proved it.""",
    ),
    "review": (
        "Review the uncommitted changes (or a branch / files) for bugs",
        "optional files or branch",
        "build",
        """Review code changes for correctness. Target: {args_or[the uncommitted changes in this repository (git diff and git diff --staged); if there are none, the last commit.]}

Read every changed hunk and enough surrounding code to judge it. Look for real bugs first: wrong logic, \
unhandled errors and edge cases, broken contracts with callers, concurrency problems, security issues, and \
missing tests for new behaviour. Then simpler or more idiomatic ways to write the same thing.
Report findings ranked most severe first, each with file:line, what goes wrong and a concrete fix. Don't change \
files during the review; at the end use ask_user to ask which findings to fix (multi-select, with "Fix all").""",
    ),
    "test": (
        "Run the tests, fix what fails, add missing tests",
        "optional scope",
        "build",
        """Run this project's tests{args_prefix[ for: ]}. Find the test command from the project's config. Fix failing \
tests when the bug is in the code (explain when the test itself is wrong). Then add tests for important code \
that has none, matching the existing test style. Re-run until green and report the results.""",
    ),
    "init": (
        "Write CANTOCODE.md: project notes CantoCode reads at the start of every task",
        "",
        "build",
        """Create (or improve) a CANTOCODE.md file in the project root. CantoCode reads it at the start of every task, \
so it should hold what a new engineer needs to work here: what the project is, how to install, build, run and \
test it (exact commands), the layout of the important folders, code style and conventions, and gotchas. Explore \
the project first. Keep it short and factual — no filler. If the file exists, update it instead of replacing \
good content. {args}""",
    ),
    "plan": (
        "Plan first: investigate read-only, then approve the plan before any change",
        "what to build or change",
        "plan",
        """{args_or[Ask me what I'd like to plan with ask_user.]}

You are in plan mode: you can read and search the project and the web, but you can't change files or run \
commands yet. Investigate until you understand what is needed, then call exit_plan_mode with a clear \
step-by-step plan (files to change, approach, risks, how you will verify). The user approves it in a card; once \
they do, build it.""",
    ),
    "goal": (
        "Long-running goal: keeps working (for hours if needed) until it's done",
        "the goal",
        "goal",
        """Long-running goal: {args_or[ask me for the goal with ask_user first.]}

Work on this autonomously until it is fully done — this can take many hours and many steps, and that's fine. \
Break it into milestones with the todo tool, finish and verify each one, and keep going without waiting for me \
unless you truly need a decision (then use ask_user). Run long builds, installs and servers in the background \
and use wait or do other work while they run. If something fails, investigate and try another route rather than \
stopping. When everything is done and verified, call goal_done with a summary.""",
    ),
    "security": (
        "Security review of the project, with fixes",
        "optional scope",
        "build",
        """Do a security review of {args_or[this project]}. Check for injection (SQL, command, path, template), XSS and \
unsafe HTML, broken authentication or authorization, secrets or keys in code and config, insecure defaults, \
unsafe deserialization, SSRF, missing input validation and vulnerable dependencies (run the ecosystem's audit \
command if one exists). Rank findings by severity with file:line and a fix. Fix the clear, low-risk ones; use \
ask_user before anything that changes behaviour.""",
    ),
    "explain": (
        "Explain how the project (or a part of it) works",
        "file, feature or question",
        "plan",
        """Explain {args_or[how this project is structured and how it works]}. Read the relevant code first. Give a \
clear walkthrough: the main pieces, how data and control flow between them, and the key files to look at. \
Don't change any files.""",
    ),
    "commit": (
        "Write a good commit message and commit the current changes",
        "optional message hint",
        "build",
        """Commit the current changes in this git repository. Look at git status and the diff, group them sensibly \
(use more than one commit only if the changes are clearly unrelated), and write clear commit messages in the \
style of the existing history. {args} Don't push. Report what you committed.""",
    ),
    "optimize": (
        "Find and fix performance problems",
        "optional scope",
        "build",
        """Find performance problems in {args_or[this project]}: slow algorithms, repeated or N+1 work, blocking I/O, \
memory waste, oversized bundles and slow page loads. Measure before and after where you can. Fix the clear wins \
and list the rest with the expected gain.""",
    ),
    "refactor": (
        "Clean up code without changing behaviour",
        "what to refactor",
        "build",
        """Refactor {args_or[the messiest important part of this project — ask me with ask_user which area if it's unclear]} \
for readability and maintainability without changing behaviour. Run the tests before and after.""",
    ),
}

# Commands the app handles itself (shown in the same "/" list).
_APP = {
    "btw": ("Ask a side question without interrupting the current work", "question"),
    "new": ("Start a new thread", ""),
    "fork": ("Copy this thread into a new one and continue there", ""),
    "compact": ("Summarise the conversation so far to free up context", ""),
    "undo": ("Undo the file changes from the last turn", ""),
    "model": ("Choose the model", ""),
    "approve": ("Turn 'Approve for me' on or off", ""),
    "usage": ("Show the tokens and time this thread has used", ""),
    "status": ("Show the model, servers and background processes", ""),
    "mcp": ("Manage MCP servers: tools for databases, local services, live docs", ""),
    "custom-theme": ("Pick an animated background, or describe one and CantoCode designs it",
                     "theme name, off, or a description"),
    "business": ("Choose which Business Builder business this project is for", "business name, off, or auto"),
    "help": ("List every command", ""),
}

ORDER = ["btw", "doctor", "debug", "plan", "goal", "review", "test", "init", "security", "explain",
         "optimize", "refactor", "commit", "fork", "compact", "undo", "new", "model", "approve",
         "usage", "status", "mcp", "business", "custom-theme", "help"]

# Started from the theme picker (/custom-theme → "Design it"), not listed.
_AGENT["design-theme"] = (
    "Design a custom animated background for CantoCode",
    "what it should look like",
    "build",
    """Design a custom animated background theme for CantoCode (the backdrop behind this chat). The user wants: \
{args_or[ask me what it should look like with ask_user.]}

Use the skill tool to load the `theme-design` skill first and follow it exactly. In short:
1. Decide how to make it. Unless the request says code only, use ask_user to offer: "AI visuals + animated \
layers" (recommended: generate_image makes a rich still, then a code scene animates particles, light and motion on \
top), "AI video loop" (generate_ai_video makes real footage, slower) and "Code only" (everything drawn in \
HTML/canvas). If the request says code only / no AI, skip the question and go code only.
2. Build the files in a new folder inside the themes folder (custom_theme action='list' shows it), keep the \
middle calm so chat text stays readable, and keep it smooth (one canvas, requestAnimationFrame, pause when hidden).
3. Save and turn it on with custom_theme action='save'. Then tell me in two sentences what you made.""",
)


def catalog() -> list[dict]:
    out = []
    for name in ORDER:
        if name in _AGENT:
            desc, hint, mode, _ = _AGENT[name]
            out.append({"name": name, "description": desc, "hint": hint, "mode": mode, "kind": "agent"})
        elif name in _APP:
            desc, hint = _APP[name]
            out.append({"name": name, "description": desc, "hint": hint, "kind": "app"})
    return out


def expand(name: str, args: str) -> tuple[str, str] | None:
    """→ (instruction for the agent, mode), or None for an unknown command."""
    spec = _AGENT.get((name or "").lower().lstrip("/"))
    if not spec:
        return None
    _, _, mode, text = spec
    args = (args or "").strip()
    import re

    def fill(m: re.Match) -> str:
        kind, fallback = m.group(1), m.group(2)
        if kind == "args_or":
            return args or fallback
        return (fallback + args) if args else ""          # args_prefix

    text = re.sub(r"\{(args_or|args_prefix)\[(.*?)\]\}", fill, text, flags=re.S)
    text = text.replace("{args}", args)
    return text.strip(), mode


# ── custom commands: .cantocode/commands/<name>.md ───────────────────────
# A project (or the user, in the CantoCode data folder) can add its own slash
# commands as markdown files. Optional front matter sets the description,
# argument hint and mode; $ARGUMENTS or {args} in the body is replaced by what
# was typed after the command.

def _custom_dirs(directory: str = "") -> list[tuple[str, str]]:
    import os
    from utils.paths import get_data_dir
    out = []
    if directory:
        out.append(("project", os.path.join(directory, ".cantocode", "commands")))
    out.append(("user", os.path.join(get_data_dir(), "cantocode", "commands")))
    return out


def custom(directory: str = "") -> dict[str, dict]:
    import os
    import re
    from core.cantocode.skills import parse_skill_md
    found: dict[str, dict] = {}
    for scope, folder in _custom_dirs(directory):
        if not os.path.isdir(folder):
            continue
        for fn in sorted(os.listdir(folder)):
            name = re.sub(r"[^a-z0-9_-]+", "-", fn[:-3].lower()).strip("-") if fn.lower().endswith(".md") else ""
            if not name or name in found or name in _AGENT or name in _APP:
                continue
            try:
                with open(os.path.join(folder, fn), encoding="utf-8", errors="replace") as f:
                    meta, body = parse_skill_md(f.read())
            except OSError:
                continue
            if not body.strip():
                continue
            first = next((l.strip("# ").strip() for l in body.splitlines() if l.strip()), name)
            mode = str(meta.get("mode") or "build").lower()
            found[name] = {"name": name, "description": str(meta.get("description") or first)[:120],
                           "hint": str(meta.get("argument-hint") or meta.get("hint") or ""),
                           "mode": mode if mode in ("build", "plan", "goal") else "build",
                           "kind": "agent", "scope": scope, "body": body.strip()}
    return found


def catalog_for(directory: str = "") -> list[dict]:
    extra = [{k: v for k, v in c.items() if k != "body"} for c in custom(directory).values()]
    return catalog() + extra


def expand_for(name: str, args: str, directory: str = "") -> tuple[str, str] | None:
    got = expand(name, args)
    if got:
        return got
    c = custom(directory).get((name or "").lower().lstrip("/"))
    if not c:
        return None
    args = (args or "").strip()
    text = c["body"].replace("$ARGUMENTS", args).replace("{args}", args)
    if args and "$ARGUMENTS" not in c["body"] and "{args}" not in c["body"]:
        text += f"\n\n{args}"
    return text, c["mode"]
