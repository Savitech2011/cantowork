"""
CantoWork Engine — shared runtime helpers

Small pieces every workbench tool needs: which session a call belongs to,
which shell and Python to use (also inside the packaged app), clipping huge
outputs, and killing a process together with its children.
"""

import contextvars
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from contextlib import contextmanager

import config
from core.engine import trust

OWNER_SESSION = "owner"
REMOTE_SESSION = "remote"

MAX_OUTPUT = 30_000          # characters handed back to the model per call


_scope: contextvars.ContextVar[str] = contextvars.ContextVar("cantowork_session_scope", default="")


def session_key() -> str:
    """Remote chats get their own session, so they never see the owner's
    to-do list, shell state, background processes or browser tabs. Work that
    runs inside session_scope() (each CantoCode thread) gets its own as well."""
    scoped = _scope.get()
    if scoped:
        return scoped
    return OWNER_SESSION if trust.is_owner() else REMOTE_SESSION


@contextmanager
def session_scope(key: str):
    """Give everything awaited inside this block its own working folder,
    task list and background processes, keyed by `key`."""
    token = _scope.set(key)
    try:
        yield
    finally:
        _scope.reset(token)


def clip(text: str, limit: int = MAX_OUTPUT) -> str:
    """Keep the start and the end of long output — errors usually sit at the
    bottom, context at the top."""
    text = text or ""
    if len(text) <= limit:
        return text
    head = int(limit * 0.4)
    tail = limit - head
    dropped = len(text) - limit
    return f"{text[:head]}\n\n… [{dropped:,} characters omitted] …\n\n{text[-tail:]}"


def default_cwd() -> str:
    return os.path.expanduser("~")


def resolve_path(path: str, cwd: str | None = None) -> str:
    path = os.path.expandvars(os.path.expanduser((path or "").strip().strip('"')))
    if not os.path.isabs(path):
        path = os.path.join(cwd or default_cwd(), path)
    return os.path.normpath(path)


# ── shells ───────────────────────────────────────────────────────────────
def _git_bash() -> str | None:
    for cand in (shutil.which("bash"),
                 r"C:\Program Files\Git\bin\bash.exe",
                 r"C:\Program Files (x86)\Git\bin\bash.exe"):
        if cand and os.path.isfile(cand) and "system32" not in cand.lower():
            return cand
    return None


def shell_argv(shell: str, command: str) -> tuple[list[str], str]:
    """→ (argv, shell actually used). Falls back to the platform default when
    the requested shell isn't available."""
    shell = (shell or "").lower()
    if os.name != "nt":
        # macOS: a login zsh, so Homebrew / nvm / pyenv PATHs are there like in Terminal.
        if sys.platform == "darwin" and os.path.exists("/bin/zsh") and shell not in ("bash", "sh"):
            return ["/bin/zsh", "-lc", command], "zsh"
        return ["/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh", "-lc", command], "bash"
    if shell == "bash":
        bash = _git_bash()
        if bash:
            return [bash, "-lc", command], "bash"
    if shell == "cmd":
        return ["cmd.exe", "/d", "/s", "/c", command], "cmd"
    exe = shutil.which("pwsh") if shell == "pwsh" else None
    exe = exe or shutil.which("powershell") or "powershell.exe"
    prefix = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "$OutputEncoding=[Text.Encoding]::UTF8;"
              "$ProgressPreference='SilentlyContinue';")
    return [exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-Command", prefix + command], "powershell"


_roomy: dict = {"at": 0.0, "near": None, "env": {}}


def roomy_env(near: str = "") -> dict:
    """Temp folder and npm cache live on the system drive; when it is nearly
    full (< 10 GB) npm installs crawl or fail and Metro can't write its cache.
    Then both move to a drive with room — the project's own drive first, then
    D:. Empty when the system drive is fine. Checked at most once a minute."""
    if _roomy["near"] == near and time.time() - _roomy["at"] < 60:
        return dict(_roomy["env"])
    env: dict = {}
    home = os.path.expanduser("~")
    try:
        low = shutil.disk_usage(home).free < 10 * 1024 ** 3
    except OSError:
        low = False
    if low:
        home_drive = os.path.splitdrive(home)[0].lower()
        for cand in ((os.path.splitdrive(os.path.abspath(near))[0] + "\\") if near else "", "D:\\", "E:\\"):
            try:
                if (not cand or os.path.splitdrive(cand)[0].lower() == home_drive or not os.path.isdir(cand)
                        or shutil.disk_usage(cand).free < 5 * 1024 ** 3):
                    continue
            except OSError:
                continue
            tmp = os.path.join(cand, "cantocode-temp")
            os.makedirs(tmp, exist_ok=True)
            env = {"TEMP": tmp, "TMP": tmp, "TMPDIR": tmp}
            if not os.environ.get("npm_config_cache"):
                env["npm_config_cache"] = os.path.join(cand, "npm-cache")
            break
    _roomy.update(at=time.time(), near=near, env=env)
    return dict(env)


def child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env.setdefault("TERM", "dumb")
    env.setdefault("NO_COLOR", "1")
    env.update(roomy_env())
    env.pop("PORT", None)        # CantoWork's own port: an app started from a command must not grab it
    return env


def creation_flags() -> int:
    # No console window flashing up for every command on Windows.
    return subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


def python_argv(script_path: str) -> list[str]:
    """Run a script with CantoWork's own interpreter. The packaged app has no
    python.exe, so it re-launches itself in script mode (see cantowork.py)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-python", script_path]
    return [sys.executable, "-u", script_path]


def kill_tree(pid: int):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                           capture_output=True, creationflags=creation_flags(), timeout=15)
        else:
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:
        pass


# ── connectors ───────────────────────────────────────────────────────────
def discord_token() -> str:
    try:
        from utils.paths import get_data_dir
        path = os.path.join(get_data_dir(), "connectors.json")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                token = (json.load(f).get("discord", {}).get("token") or "").strip()
                if token:
                    return token
    except Exception:
        pass
    return (getattr(config, "DISCORD_TOKEN", "") or "").strip()
