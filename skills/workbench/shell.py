"""
CantoWork Workbench — shell commands and background processes

run_command     runs one command and returns its output, or starts it in the
                background (servers, watchers, long builds)
manage_process  lists background processes, reads their output, sends them
                input, waits for them, or stops them

Each session remembers its working folder, so "cd into the project, then run
the tests" works across calls.
"""

import asyncio
import itertools
import os
import time

from core.engine import runtime, safety
from skills.workbench.base import WorkbenchTool, fail, ok

_DEFAULT_TIMEOUT = 120
_MAX_TIMEOUT = 600
_BUFFER_LIMIT = 400_000        # characters kept per background process

_cwd: dict[str, str] = {}


def session_cwd() -> str:
    return _cwd.get(runtime.session_key()) or runtime.default_cwd()


def set_session_cwd(path: str):
    _cwd[runtime.session_key()] = path


async def _spawn(argv: list[str], cwd: str, stdin_pipe: bool = False):
    kwargs = dict(stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                  stdin=asyncio.subprocess.PIPE if stdin_pipe else asyncio.subprocess.DEVNULL,
                  cwd=cwd, env=runtime.child_env())
    if os.name == "nt":
        kwargs["creationflags"] = runtime.creation_flags()
    else:
        kwargs["start_new_session"] = True
    return await asyncio.create_subprocess_exec(*argv, **kwargs)


class _Output:
    """Collects a process's output as it arrives."""

    def __init__(self, limit: int):
        self.limit = limit
        self.text = ""
        self.dropped = 0
        self.read_pos = 0           # for "new output since last read"

    def add(self, chunk: str):
        self.text += chunk
        if len(self.text) > self.limit:
            cut = len(self.text) - self.limit
            self.text = self.text[cut:]
            self.dropped += cut
            self.read_pos = max(0, self.read_pos - cut)

    async def pump(self, stream):
        while True:
            data = await stream.read(4096)
            if not data:
                break
            self.add(data.decode("utf-8", errors="replace").replace("\r\n", "\n"))


# ── background process registry ──────────────────────────────────────────
class _Job:
    def __init__(self, jid: str, command: str, cwd: str, proc, session: str,
                 out: "_Output | None" = None, pump: "asyncio.Task | None" = None, started: float = 0.0):
        self.id = jid
        self.command = command
        self.cwd = cwd
        self.proc = proc
        self.session = session
        self.started = started or time.time()
        self.out = out or _Output(_BUFFER_LIMIT)
        self.pump = pump or asyncio.create_task(self.out.pump(proc.stdout))
        self.reported = False           # its exit has been told to the agent

    @property
    def state(self) -> str:
        rc = self.proc.returncode
        return "running" if rc is None else f"exited ({rc})"

    def line(self) -> str:
        age = int(time.time() - self.started)
        return f"{self.id}  {self.state:<12} {age:>6}s  {self.command[:90]}"


_jobs: dict[str, _Job] = {}
_ids = itertools.count(1)


def _job(jid: str) -> _Job | None:
    job = _jobs.get((jid or "").strip())
    return job if job and job.session == runtime.session_key() else None


def session_jobs() -> list[_Job]:
    return [j for j in _jobs.values() if j.session == runtime.session_key()]


def finished_unreported() -> list[_Job]:
    """Background processes of this session that ended since the agent last
    heard about them (each is reported once)."""
    done = []
    for j in session_jobs():
        if j.proc.returncode is not None and not j.reported:
            j.reported = True
            done.append(j)
    return done


async def wait_for_job(job: _Job, limit: float, until: str = "") -> tuple[str, str]:
    """Wait for a background process to exit, or for its new output to match
    the regex `until`. → (exited | matched | timeout, its new output)."""
    import re
    rx = re.compile(until, re.I | re.M) if until else None
    start_pos = job.out.read_pos
    end = time.time() + limit
    while True:
        if job.proc.returncode is not None:
            await asyncio.sleep(0.2)            # let the pump catch the last output
            what = "exited"
            break
        if rx and rx.search(job.out.text[start_pos:]):
            what = "matched"
            break
        if time.time() >= end:
            what = "timeout"
            break
        try:
            await asyncio.wait_for(asyncio.shield(job.proc.wait()), timeout=1.0)
        except asyncio.TimeoutError:
            pass
    if what == "exited":
        job.reported = True
    tail = job.out.text[job.out.read_pos:]
    job.out.read_pos = len(job.out.text)
    return what, tail


async def stop_all():
    for job in list(_jobs.values()):
        if job.proc.returncode is None:
            runtime.kill_tree(job.proc.pid)


class RunCommandTool(WorkbenchTool):
    tool_name = "run_command"
    confirmable = True
    summary = ("Run a shell command on this computer and get its output. "
               + ("PowerShell by default on Windows (shell='cmd' or 'bash' also work). "
                  if os.name == "nt" else "zsh by default on macOS (shell='bash' also works). ")
               + "The working folder "
               "is remembered between calls. Use background=true for servers, watchers "
               "and anything that runs longer than a few minutes, then manage_process "
               "to read its output or stop it.")
    params = {
        "command": {"type": "string", "description": "The command to run."},
        "cwd": {"type": "string", "description": "Folder to run in. Remembered for "
                                                 "later commands. Defaults to the last "
                                                 "folder used, else the home folder."},
        "shell": {"type": "string", "enum": (["powershell", "cmd", "bash", "pwsh"] if os.name == "nt"
                                             else ["zsh", "bash"]),
                  "description": ("Which shell to use (default powershell on Windows)." if os.name == "nt"
                                  else "Which shell to use (default zsh on macOS).")},
        "timeout": {"type": "integer", "description": f"Seconds to wait for it (default "
                                                      f"{_DEFAULT_TIMEOUT}, max {_MAX_TIMEOUT}). "
                                                      "If it is still running then, it keeps "
                                                      "running in the background."},
        "background": {"type": "boolean", "description": "Start it in the background and "
                                                         "return a process id at once."},
    }
    required = ["command"]

    async def run(self, confirmed, progress, command: str = "", cwd: str = "",
                  shell: str = "", timeout: int | None = None, background: bool = False,
                  **_):
        command = (command or "").strip()
        if not command:
            return fail("command is required.")
        blocked = self.needs_confirmation(safety.check_command(command), confirmed, "command")
        if blocked:
            return blocked

        folder = runtime.resolve_path(cwd, session_cwd()) if cwd else session_cwd()
        if not os.path.isdir(folder):
            return fail(f"Folder not found: {folder}")
        if cwd:
            set_session_cwd(folder)

        argv, used = runtime.shell_argv(shell, command)

        if background:
            proc = await _spawn(argv, folder, stdin_pipe=True)
            jid = f"p{next(_ids)}"
            _jobs[jid] = _Job(jid, command, folder, proc, runtime.session_key())
            await asyncio.sleep(1.5)              # catch instant failures
            job = _jobs[jid]
            early = job.out.text[-2000:]
            job.out.read_pos = len(job.out.text)
            return ok(f"Started in the background as {jid} ({used}, in {folder}). "
                      f"Status: {job.state}.\n"
                      + (f"First output:\n{early}" if early.strip() else "No output yet.")
                      + f"\nUse manage_process with id={jid} to read output or stop it.")

        limit = max(1, min(int(timeout or _DEFAULT_TIMEOUT), _MAX_TIMEOUT))
        await self.report(progress, f"Running: {command[:80]}")
        started = time.time()
        proc = await _spawn(argv, folder)
        out = _Output(2_000_000)
        pump = asyncio.create_task(out.pump(proc.stdout))
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), timeout=limit)
        except asyncio.CancelledError:          # the turn was stopped: don't leave it running
            runtime.kill_tree(proc.pid)
            raise
        except asyncio.TimeoutError:
            # Still going: don't throw the work away. It keeps running in the
            # background, so the agent can wait for it or do other work.
            jid = f"p{next(_ids)}"
            _jobs[jid] = _Job(jid, command, folder, proc, runtime.session_key(), out=out, pump=pump,
                              started=started)
            so_far = runtime.clip(out.text.rstrip(), 8000) or "(none yet)"
            out.read_pos = len(out.text)
            return ok(f"Still running after {limit}s, so it was moved to the background as {jid} — it was "
                      f"NOT stopped. Output so far:\n{so_far}\n\nEither call wait with process_id={jid} "
                      "to pause until it finishes, or carry on with other work and check it later with "
                      "manage_process (output / stop).")
        try:
            await asyncio.wait_for(pump, timeout=5)
        except asyncio.TimeoutError:
            pump.cancel()

        took = time.time() - started
        text = runtime.clip(out.text.rstrip()) or "(no output)"
        head = f"[exit {proc.returncode} · {used} · {folder} · {took:.1f}s]\n"
        if proc.returncode != 0:
            return fail(f"Command exited with code {proc.returncode}.", data=head + text)
        return ok(head + text)


class ManageProcessTool(WorkbenchTool):
    tool_name = "manage_process"
    summary = ("Manage commands started with run_command background=true: list them, "
               "read their output, send text to their input, wait for them to finish, "
               "or stop them.")
    params = {
        "action": {"type": "string",
                   "enum": ["list", "output", "write", "wait", "stop"],
                   "description": "output returns new output since the last read "
                                  "(all=true for everything kept)."},
        "id": {"type": "string", "description": "Process id from run_command, e.g. 'p3'."},
        "all": {"type": "boolean", "description": "output: return everything, not just new."},
        "text": {"type": "string", "description": "write: text to send (a newline is added)."},
        "timeout": {"type": "integer", "description": "wait: seconds to wait (max 3600)."},
    }
    required = ["action"]

    async def run(self, confirmed, progress, action: str = "", id: str = "",
                  all: bool = False, text: str = "", timeout: int | None = None, **_):
        if action == "list":
            mine = [j for j in _jobs.values() if j.session == runtime.session_key()]
            if not mine:
                return ok("No background processes.")
            return ok("id   state         age     command\n" + "\n".join(j.line() for j in mine))

        job = _job(id)
        if not job:
            return fail(f"No background process '{id}'. Use action=list.")

        if action == "output":
            start = 0 if all else job.out.read_pos
            chunk = job.out.text[start:]
            job.out.read_pos = len(job.out.text)
            note = f"[{job.id} {job.state}]"
            if job.out.dropped and all:
                note += f" (oldest {job.out.dropped:,} characters were discarded)"
            return ok(f"{note}\n{runtime.clip(chunk) if chunk.strip() else '(no new output)'}")

        if action == "write":
            if job.proc.returncode is not None or not job.proc.stdin:
                return fail(f"{job.id} is no longer running.")
            job.proc.stdin.write((text + "\n").encode("utf-8"))
            await job.proc.stdin.drain()
            return ok(f"Sent to {job.id}.")

        if action == "wait":
            limit = max(1, min(int(timeout or 60), 3600))
            what, tail = await wait_for_job(job, limit)
            if what == "timeout":
                return ok(f"{job.id} is still running after {limit}s."
                          + (f"\nNew output:\n{runtime.clip(tail)}" if tail.strip() else ""))
            return ok(f"{job.id} {job.state}.\n{runtime.clip(tail)}")

        if action == "stop":
            if job.proc.returncode is None:
                runtime.kill_tree(job.proc.pid)
                try:
                    await asyncio.wait_for(job.proc.wait(), timeout=10)
                except asyncio.TimeoutError:
                    pass
            _jobs.pop(job.id, None)
            return ok(f"Stopped {job.id} ({job.state}).")

        return fail(f"Unknown action '{action}'.")

    async def cleanup(self):
        await stop_all()
