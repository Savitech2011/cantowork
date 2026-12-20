"""
CantoWork — run automations while the app is closed.

Keeps one Windows Task Scheduler entry, "CantoWork Automations", pointed at
the earliest upcoming automation. At that time Windows starts
`CantoWork --run-automations` (core/cron_runner.py) with no window, which runs
whatever is due, emails/delivers the results and moves the entry on to the
next automation.

  • WakeToRun          — wakes the PC from sleep or hibernate for it.
  • StartWhenAvailable — if the PC was off at that moment, it runs as soon as
                         Windows is back up and you're signed in.

A PC that is shut down can't run anything until it is turned on again.
"""

import os
import subprocess
import sys
import tempfile
import threading
from datetime import datetime
from xml.sax.saxutils import escape

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

TASK_NAME = "CantoWork Automations"
HEARTBEAT = "automations.alive"
_NO_WINDOW = 0x08000000

_lock = threading.Lock()
_registered: str | None = None       # StartBoundary we last registered ("" = deleted)


def heartbeat_path() -> str:
    return os.path.join(get_data_dir(), HEARTBEAT)


def runner_command() -> tuple[str, str, str]:
    """(program, arguments, working folder) that start the headless runner."""
    if getattr(sys, "frozen", False):
        exe = sys.executable
        return exe, "--run-automations", os.path.dirname(exe)
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    py = sys.executable
    if sys.platform != "win32":
        return py, "--run-automations", root
    pyw = os.path.join(os.path.dirname(py), "pythonw.exe")
    if os.path.exists(pyw):
        py = pyw                      # no console window popping up at 8 a.m.
    return py, f'"{os.path.join(root, "cantowork.py")}" --run-automations', root


def next_due(jobs: list[dict]) -> datetime | None:
    times = []
    for j in jobs:
        if j.get("paused") or j.get("frequency") == "manual" or not j.get("next_run") or j.get("cloud"):
            continue
        try:
            times.append(datetime.fromisoformat(j["next_run"]))
        except Exception:
            pass
    return min(times) if times else None


def _task_xml(start: datetime) -> str:
    prog, args, cwd = runner_command()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Runs your CantoWork automations at their time while the app is closed.</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <StartBoundary>{start:%Y-%m-%dT%H:%M:%S}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <WakeToRun>true</WakeToRun>
    <ExecutionTimeLimit>PT2H</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(prog)}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(cwd)}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _schtasks(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["schtasks", *args], capture_output=True, text=True,
                          timeout=30, creationflags=_NO_WINDOW)


def sync(jobs: list[dict]) -> bool:
    """Point the Windows task at the earliest upcoming automation (or remove
    it when there is none). Cheap to call often: it only touches Task
    Scheduler when that time changes."""
    global _registered
    if sys.platform == "darwin":
        return _sync_mac(jobs)
    if sys.platform != "win32":
        return False
    start = next_due(jobs)
    want = f"{start:%Y-%m-%dT%H:%M:%S}" if start else ""
    with _lock:
        if want == _registered:
            return True
        try:
            if not start:
                _schtasks("/Delete", "/TN", TASK_NAME, "/F")
                _registered = ""
                return True
            fd, path = tempfile.mkstemp(suffix=".xml")
            os.close(fd)
            try:
                with open(path, "w", encoding="utf-16") as f:
                    f.write(_task_xml(start))
                r = _schtasks("/Create", "/TN", TASK_NAME, "/XML", path, "/F")
            finally:
                os.remove(path)
            if r.returncode != 0:
                log.warning(f"Couldn't schedule automations with Windows: {(r.stderr or r.stdout).strip()}")
                return False
            _registered = want
            log.info(f"Windows will run CantoWork automations at {want.replace('T', ' ')[:16]}, "
                     "even with the app closed.")
            return True
        except Exception as e:
            log.warning(f"Couldn't schedule automations with Windows: {e}")
            return False


# ── macOS: a per-user launchd agent does what Task Scheduler does on Windows ──
MAC_LABEL = "app.cantowork.automations"


def _mac_plist_path() -> str:
    return os.path.expanduser(f"~/Library/LaunchAgents/{MAC_LABEL}.plist")


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=30)


def _sync_mac(jobs: list[dict]) -> bool:
    """launchd runs a calendar job missed during sleep as soon as the Mac
    wakes, which matches Windows' WakeToRun + StartWhenAvailable closely."""
    import plistlib
    global _registered
    start = next_due(jobs)
    want = f"{start:%Y-%m-%dT%H:%M:%S}" if start else ""
    path = _mac_plist_path()
    domain = f"gui/{os.getuid()}"
    with _lock:
        if want == _registered:
            return True
        # Inside the launchd job itself (the headless runner) a bootout would
        # kill us mid-run, so the reload happens in a detached shell after we exit.
        in_job = "--run-automations" in sys.argv
        try:
            if not in_job:
                _launchctl("bootout", f"{domain}/{MAC_LABEL}")
            if not start:
                if in_job:
                    _deferred_reload(domain, "")
                if os.path.exists(path):
                    os.remove(path)
                _registered = ""
                return True
            prog, _args, cwd = runner_command()
            argv = [prog] + ([os.path.join(cwd, "cantowork.py")] if not getattr(sys, "frozen", False) else [])                 + ["--run-automations"]
            logs = os.path.join(get_data_dir(), "logs")
            os.makedirs(logs, exist_ok=True)
            plist = {
                "Label": MAC_LABEL,
                "ProgramArguments": argv,
                "WorkingDirectory": cwd,
                "StartCalendarInterval": {"Month": start.month, "Day": start.day,
                                          "Hour": start.hour, "Minute": start.minute},
                "ProcessType": "Background",
                "AbandonProcessGroup": True,
                "StandardOutPath": os.path.join(logs, "automations-launchd.log"),
                "StandardErrorPath": os.path.join(logs, "automations-launchd.log"),
            }
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                plistlib.dump(plist, f)
            if in_job:
                _deferred_reload(domain, path)
                _registered = want
                return True
            r = _launchctl("bootstrap", domain, path)
            if r.returncode != 0:
                log.warning(f"Couldn't schedule automations with launchd: {(r.stderr or r.stdout).strip()}")
                return False
            _registered = want
            log.info(f"macOS will run CantoWork automations at {want.replace('T', ' ')[:16]}, "
                     "even with the app closed.")
            return True
        except Exception as e:
            log.warning(f"Couldn't schedule automations with launchd: {e}")
            return False


def _deferred_reload(domain: str, path: str) -> None:
    import shlex
    cmd = f"sleep 20; /bin/launchctl bootout {domain}/{MAC_LABEL} 2>/dev/null"
    if path:
        cmd += f"; /bin/launchctl bootstrap {domain} {shlex.quote(path)}"
    subprocess.Popen(["/bin/sh", "-c", cmd], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def sync_soon(jobs: list[dict]):
    """sync() off the event loop — schtasks takes a moment."""
    snapshot = [dict(j) for j in jobs]
    threading.Thread(target=sync, args=(snapshot,), daemon=True, name="cron-wake").start()
