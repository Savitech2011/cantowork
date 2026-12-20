"""
CantoCode hooks — shell commands that run automatically around the agent's
work, so a project can enforce its own rules without the model remembering
them (format every edited file, block commands that touch production, run
the tests before the agent says it's done).

Configured in .cantocode/settings.json (in the project) or settings.json in
the CantoCode data folder (every project):

    {"hooks": {
      "before_tool": [{"match": "run_command", "command": "python .cantocode/guard.py"}],
      "after_tool":  [{"match": "edit_file|write_file",
                       "command": "npx prettier --write \\"$CANTOCODE_FILE\\""}],
      "turn_end":    [{"command": "npm test --silent"}]
    }}

  match       regex on the tool name (empty = every tool)
  before_tool exit code 2 blocks the call; the hook's output tells the agent why
  after_tool  anything the hook prints (or a failure) is added to the tool result
  turn_end    exit code 2 sends the agent back to work with the hook's output
              (e.g. failing tests), at most a few times per turn

Each hook gets the call as JSON on stdin and CANTOCODE_EVENT, CANTOCODE_TOOL,
CANTOCODE_FILE and CANTOCODE_PROJECT in its environment. Project hooks run
only after the user has approved that exact hooks configuration once.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
from pathlib import Path

from core.engine import runtime
from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

EVENTS = ("before_tool", "after_tool", "turn_end")
HOOK_TIMEOUT = 120
BLOCK = 2


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        hooks = data.get("hooks") if isinstance(data, dict) else None
        return hooks if isinstance(hooks, dict) else {}
    except (OSError, ValueError):
        return {}


def user_settings() -> Path:
    return Path(get_data_dir()) / "cantocode" / "settings.json"


def project_settings(project: str) -> Path:
    return Path(project) / ".cantocode" / "settings.json"


def config(project: str) -> tuple[dict, dict]:
    """→ (user hooks, project hooks)."""
    return _load(user_settings()), (_load(project_settings(project)) if project else {})


def fingerprint(hooks: dict) -> str:
    return hashlib.sha256(json.dumps(hooks, sort_keys=True).encode()).hexdigest()[:24]


def describe(hooks: dict) -> str:
    lines = []
    for ev in EVENTS:
        for h in hooks.get(ev) or []:
            if isinstance(h, dict) and h.get("command"):
                lines.append(f"{ev}{' [' + h['match'] + ']' if h.get('match') else ''}: {h['command']}")
    return "\n".join(lines)


async def _run_one(command: str, env_extra: dict, payload: dict, cwd: str) -> tuple[int, str]:
    argv, _ = runtime.shell_argv("", command)
    env = dict(runtime.child_env(), **env_extra)
    kwargs = dict(stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                  stderr=asyncio.subprocess.STDOUT, cwd=cwd if os.path.isdir(cwd) else None, env=env)
    if os.name == "nt":
        kwargs["creationflags"] = runtime.creation_flags()
    proc = await asyncio.create_subprocess_exec(*argv, **kwargs)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(json.dumps(payload, default=str).encode()),
                                        timeout=HOOK_TIMEOUT)
    except asyncio.TimeoutError:
        runtime.kill_tree(proc.pid)
        return 1, f"(hook timed out after {HOOK_TIMEOUT}s)"
    return proc.returncode or 0, runtime.clip(out.decode("utf-8", errors="replace").strip(), 8000)


class Hooks:
    """The hooks for one turn. `approve` is an async callback that asks the
    user to trust a project's hooks (→ bool)."""

    def __init__(self, project: str, trusted: set[str], approve):
        self.project = project
        self.trusted = trusted
        self.approve = approve
        self._checked = False
        self._active: dict[str, list[dict]] = {}

    async def _ready(self) -> dict[str, list[dict]]:
        if self._checked:
            return self._active
        self._checked = True
        user, proj = config(self.project)
        merged = {ev: [h for h in (user.get(ev) or []) if isinstance(h, dict) and h.get("command")] for ev in EVENTS}
        if proj and describe(proj):
            fp = fingerprint(proj)
            if fp in self.trusted or await self.approve(describe(proj), fp):
                for ev in EVENTS:
                    merged[ev] += [h for h in (proj.get(ev) or []) if isinstance(h, dict) and h.get("command")]
        self._active = merged
        return merged

    async def run(self, event: str, tool: str = "", args: dict | None = None) -> list[tuple[int, str, str]]:
        """→ [(exit code, output, command)] for every hook that matched."""
        hooks = (await self._ready()).get(event) or []
        if not hooks:
            return []
        args = args or {}
        path = args.get("path") or ""
        if path:
            path = runtime.resolve_path(path, self.project)
        env = {"CANTOCODE_EVENT": event, "CANTOCODE_TOOL": tool, "CANTOCODE_FILE": path,
               "CANTOCODE_PROJECT": self.project}
        out = []
        for h in hooks:
            pat = str(h.get("match") or "")
            try:
                if pat and tool and not re.fullmatch(pat, tool):
                    continue
            except re.error:
                continue
            try:
                code, text = await _run_one(str(h["command"]), env, {"event": event, "tool": tool, "input": args},
                                            self.project)
            except Exception as e:
                code, text = 1, f"(hook couldn't start: {e})"
            out.append((code, text, str(h["command"])))
        return out
