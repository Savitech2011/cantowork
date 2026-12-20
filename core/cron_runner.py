"""
CantoWork — headless automation runner.

Started by Windows Task Scheduler (see core/cron_wake.py) as
`CantoWork --run-automations` when an automation is due and the app is
closed. No window: it signs in with the saved session, runs every task that
is due, delivers the results (Gmail, WhatsApp, …), records them so the
Automations page shows them next time you open the app, re-arms the Windows
task for the next one and exits.

If the app is open it does nothing — the app's own scheduler runs the task.
"""

import asyncio
import ctypes
import os
import socket
import sys
import time
from datetime import datetime

ALIVE_FOR = 120          # seconds a heartbeat counts as "the app is open"


def _log_to_file():
    """pythonw / the packaged exe have no console — keep a log instead."""
    from utils.paths import get_data_dir
    folder = os.path.join(get_data_dir(), "logs")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "automations.log")
    try:
        if os.path.getsize(path) > 2_000_000:
            os.replace(path, path + ".old")
    except OSError:
        pass
    f = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = f
    print(f"\n──── automation runner · {datetime.now():%Y-%m-%d %H:%M:%S} ────")


def _app_is_open() -> bool:
    from core.cron_wake import heartbeat_path
    try:
        return time.time() - os.path.getmtime(heartbeat_path()) < ALIVE_FOR
    except OSError:
        return False


def _wait_for_network(timeout: float = 90.0) -> bool:
    """Just woken from sleep: Wi-Fi can take a few seconds to come back."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("1.1.1.1", 443), timeout=3).close()
            return True
        except OSError:
            time.sleep(3)
    return False


def _keep_awake(on: bool):
    """Stop the computer dozing off again halfway through a run."""
    from utils.osutil import keep_awake
    keep_awake(on)


def _sign_in(owner: str) -> bool:
    from core.auth import auth_manager
    if owner and auth_manager.has_saved_password(owner) and auth_manager.login_saved(owner):
        return True
    return auth_manager.try_auto_login()


async def _run() -> int:
    from core import cron_wake
    from core.cron_manager import CronManager, CATCH_UP_GRACE

    # A plain store first, to see whether anything is due before paying for
    # the whole agent start-up.
    store = CronManager(orchestrator=None)
    now = datetime.now()

    def due(job) -> bool:
        if job.get("paused") or job.get("frequency") == "manual" or not job.get("next_run") \
                or job.get("cloud"):
            return False
        try:
            at = datetime.fromisoformat(job["next_run"])
        except Exception:
            return False
        return now - CATCH_UP_GRACE <= at <= now

    store._catch_up_pass()               # rolls very old misses forward
    pending = [j["id"] for j in store.jobs if due(j)]
    if not pending:
        print("Nothing due.")
        cron_wake.sync(store.jobs)
        return 0

    owner = next((j.get("owner") for j in store.jobs if j["id"] in pending and j.get("owner")), "")
    if not _sign_in(owner):
        print("No saved sign-in — open CantoWork once and stay signed in.")
        cron_wake.sync(store.jobs)
        return 1
    if not _wait_for_network():
        print("No internet — the tasks will run when CantoWork next opens.")
        return 1

    from core.orchestrator import CantoOrchestrator
    orch = CantoOrchestrator()
    cron = orch.cron_manager
    for job_id in pending:
        job = cron.get_job(job_id)
        if not job:
            continue
        print(f"Running '{job['name']}'…")
        cron._reschedule(job)
        cron.save_jobs()
        res = await cron._execute_job(job)
        print(f"  → {'ok' if res['success'] else 'error'} · {res.get('delivery') or ''}")
    cron_wake.sync(cron.jobs)
    return 0


def main() -> int:
    _log_to_file()
    if _app_is_open():
        print("CantoWork is open — its own scheduler runs the task.")
        return 0
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    _keep_awake(True)
    try:
        return asyncio.run(_run())
    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Runner failed: {e}")
        return 1
    finally:
        _keep_awake(False)
