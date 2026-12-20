"""
CantoWork Workbench — run Python

Runs a snippet in a fresh process with CantoWork's own interpreter, so the
same libraries the app ships with (requests, pandas, PIL, openpyxl, …) are
available with nothing to install. The snippet runs in the session's working
folder; print() whatever should come back.
"""

import asyncio
import os
import tempfile
import time

from core.engine import runtime, safety
from skills.workbench.base import WorkbenchTool, fail, ok
from skills.workbench.shell import _Output, _spawn, session_cwd, set_session_cwd

_DEFAULT_TIMEOUT = 120
_MAX_TIMEOUT = 600


class RunPythonTool(WorkbenchTool):
    tool_name = "run_python"
    confirmable = True
    summary = ("Run a Python snippet and get everything it prints. Good for calculations, "
               "data wrangling (csv/json/excel), quick scripts and checking ideas. Runs in "
               "the session's working folder with CantoWork's bundled libraries.")
    params = {
        "code": {"type": "string", "description": "Python source to run. print() results."},
        "cwd": {"type": "string", "description": "Folder to run in (remembered, shared "
                                                 "with run_command)."},
        "timeout": {"type": "integer", "description": f"Seconds before it is stopped "
                                                      f"(default {_DEFAULT_TIMEOUT}, "
                                                      f"max {_MAX_TIMEOUT})."},
    }
    required = ["code"]

    async def run(self, confirmed, progress, code: str = "", cwd: str = "",
                  timeout: int | None = None, **_):
        if not (code or "").strip():
            return fail("code is required.")
        blocked = self.needs_confirmation(safety.check_python(code), confirmed, "code")
        if blocked:
            return blocked

        folder = runtime.resolve_path(cwd, session_cwd()) if cwd else session_cwd()
        if not os.path.isdir(folder):
            return fail(f"Folder not found: {folder}")
        if cwd:
            set_session_cwd(folder)

        fd, script = tempfile.mkstemp(prefix="cantowork_", suffix=".py")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code)

        limit = max(1, min(int(timeout or _DEFAULT_TIMEOUT), _MAX_TIMEOUT))
        await self.report(progress, "Running Python…")
        started = time.time()
        try:
            proc = await _spawn(runtime.python_argv(script), folder)
            out = _Output(2_000_000)
            pump = asyncio.create_task(out.pump(proc.stdout))
            try:
                await asyncio.wait_for(proc.wait(), timeout=limit)
            except asyncio.TimeoutError:
                runtime.kill_tree(proc.pid)
                await asyncio.wait_for(pump, timeout=5)
                return fail(f"Stopped after {limit}s without finishing.",
                            data=runtime.clip(out.text))
            await asyncio.wait_for(pump, timeout=5)
        finally:
            try:
                os.remove(script)
            except OSError:
                pass

        text = runtime.clip(out.text.rstrip()) or "(no output)"
        head = f"[exit {proc.returncode} · {time.time() - started:.1f}s]\n"
        if proc.returncode != 0:
            return fail("The Python code raised an error.", data=head + text)
        return ok(head + text)
