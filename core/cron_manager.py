"""
CantoWork — Automated Tasks engine (cron).

Runs saved tasks on a schedule. A task is a natural-language prompt plus a
cadence; CantoWork executes it with the full skill set and delivers the result
to the HUD (or a connector), writing any files into the task's working
folder if one was chosen.

Two creation paths, both landing in the same store:
  • MANUAL    — the HUD dialog fills every field itself.
  • AUTOMATIC — the user describes what they want; `create_from_prompt()`
                sends a dedicated classification prompt to the brain, which
                returns the whole task definition as JSON.
"""

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timedelta

from core import cloud_automations
from core import triggers
from utils.logger import get_logger
from utils.paths import get_data_dir, get_project_root

log = get_logger(__name__)

FREQUENCIES = ("manual", "hourly", "daily", "weekdays", "weekly", "monthly", "interval", "event")
CONNECTORS = ("HUD", "Gmail", "WhatsApp", "Slack", "Discord", "Telegram")
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

# A run missed while CantoWork was closed / the PC was asleep is executed ONCE
# as soon as possible if it was due within this window (the next run is then
# computed from now, so there is never a burst). Older ones roll forward.
# Was 12h, which silently dropped a whole day's run whenever the PC slept
# overnight and was opened in the evening (2026-11-07).
CATCH_UP_GRACE = timedelta(days=3)

# Folders under the project root that are never offered as a working folder.
_FOLDER_BLACKLIST = {
    "core", "skills", "ui", "utils", "integrations", "data", "logs", "dist",
    "build", "scratch", "node_modules", "remotion", "remotion-project",
    "hyperframes-project", "web_dashboard",
    "test_scripts_archive", "users", "Lib", "Scripts", "_reminders",
    "imporvments", "docs",
}



def _wants_desktop(prompt: str) -> bool:
    """An automation whose instruction explicitly asks for something on the
    desktop ("open Spotify at 7", "take a screenshot") keeps the desktop
    tools. Everything else runs with them hidden, so research never pops a
    browser window up (it uses default_web_search)."""
    import re as _re
    return bool(_re.search(r"(?i)\b(open|launch|start|show)\b[^.]{0,40}\b(app|application|browser|chrome|edge|"
                           r"firefox|window|program|spotify|website in)\b|\bscreenshot\b|\bon (my|the) screen\b|"
                           r"\bcontrol (my|the) (pc|computer)\b|\bwebcam\b", prompt or ""))

class _Done(Exception):
    """Ends the session branch of _execute_job early (it did the run and the delivery)."""


class CronManager:
    """Stores, schedules and executes CantoWork automated tasks."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.file_path = os.path.join(get_data_dir(), "cron_jobs.json")
        self._legacy_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "cron_jobs.json")
        self.jobs = self.load_jobs()
        self.is_running = False
        self._running_ids: set[str] = set()
        # The brain (history + active model) is shared with the user's chat, so
        # only one background task may drive it at a time.
        self._exec_lock = asyncio.Lock()
        self._booted = False
        self.triggers = triggers.TriggerEngine(self)   # "event" automations (core/triggers.py)

    # ─────────────────────────────────────────────
    # Persistence
    # ─────────────────────────────────────────────
    def load_jobs(self):
        path = self.file_path
        if not os.path.exists(path) and os.path.exists(self._legacy_path):
            path = self._legacy_path
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    return [self._normalise(j) for j in raw if isinstance(j, dict)]
        except Exception as e:
            log.error(f"Failed to load automated tasks: {e}")
        return []

    def save_jobs(self):
        try:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self.jobs, f, indent=4)
        except Exception as e:
            log.error(f"Failed to save automated tasks: {e}")
        # Keep Windows' wake-up entry on the next due task so it still runs
        # with the app closed or the PC asleep.
        from core import cron_wake
        cron_wake.sync_soon(self.jobs)

    def _normalise(self, raw: dict) -> dict:
        """Fill in defaults and migrate the old {connector, time_phrase,
        job_description} shape to the full task schema."""
        job = dict(raw)
        job.setdefault("id", str(uuid.uuid4()))

        # ── legacy migration ──
        if "prompt" not in job and "job_description" in job:
            job["prompt"] = job.get("job_description") or ""
            phrase = str(job.pop("time_phrase", "")).lower()
            job["frequency"] = (
                "hourly" if "hour" in phrase else
                "weekly" if "week" in phrase else
                "monthly" if "month" in phrase else
                "daily" if "day" in phrase else "hourly")
            job.setdefault("name", (job["prompt"] or "task")[:40].strip() or "task")
        job.pop("job_description", None)

        job.setdefault("name", "untitled-task")
        job.setdefault("description", "")
        job.setdefault("prompt", "")
        freq = str(job.get("frequency", "daily")).lower()
        job["frequency"] = freq if freq in FREQUENCIES else "daily"
        job["at"] = self._clean_hhmm(job.get("at"))
        job.setdefault("weekday", 0)
        job.setdefault("day_of_month", 1)
        job.setdefault("interval_minutes", 60)
        job.setdefault("folder", "")
        job.setdefault("model", "")
        conn = str(job.get("connector") or "HUD")
        job["connector"] = next((c for c in CONNECTORS if c.lower() == conn.lower()), "HUD")
        job.setdefault("notify_target", "")
        job.setdefault("owner", "")
        job.setdefault("last_delivery", "")
        job["cloud"] = bool(job.get("cloud", False))     # runs in the CantoWork cloud, not here
        job.setdefault("tz", "")
        job.setdefault("blocked", "")                    # "gmail": paused until Gmail is connected
        job.setdefault("blocked_was_paused", False)
        job.setdefault("source", "manual")
        job["paused"] = bool(job.get("paused", False))
        job.setdefault("created_at", datetime.now().isoformat())
        job.setdefault("last_run", None)
        job.setdefault("last_status", "never")
        job.setdefault("last_result", "")
        job.setdefault("run_count", 0)
        history = job.get("history")
        job["history"] = history[-10:] if isinstance(history, list) else []

        if job["frequency"] == "event":
            try:
                job["trigger"] = triggers.clean(job.get("trigger"))
            except triggers.TriggerError:
                job["frequency"], job["trigger"] = "manual", None
        else:
            job["trigger"] = None
        if job["frequency"] in ("manual", "event"):
            job["next_run"] = None
        elif not job.get("next_run"):
            job["next_run"] = self._compute_next_run(job).isoformat()
        return job

    # ─────────────────────────────────────────────
    # Schedule maths
    # ─────────────────────────────────────────────
    @staticmethod
    def _clean_hhmm(value) -> str:
        m = re.match(r"^\s*(\d{1,2})\s*[:.]\s*(\d{2})", str(value or ""))
        if not m:
            return "09:00"
        h, mi = int(m.group(1)) % 24, int(m.group(2)) % 60
        return f"{h:02d}:{mi:02d}"

    @staticmethod
    def _month_day(year: int, month: int, day: int, hh: int, mm: int) -> datetime:
        """Day-of-month clamped to the length of that month (31st → 28/30th)."""
        nxt_month = datetime(year + (month == 12), 1 if month == 12 else month + 1, 1)
        last_day = (nxt_month - timedelta(days=1)).day
        return datetime(year, month, max(1, min(day, last_day)), hh, mm)

    def _compute_next_run(self, job: dict, after: datetime | None = None):
        """Next firing time strictly after `after` (default: now).
        Returns None for manual tasks, which only run on demand."""
        now = after or datetime.now()
        freq = job.get("frequency", "daily")

        if freq in ("manual", "event"):
            return None

        if freq == "interval":
            mins = max(1, int(job.get("interval_minutes") or 60))
            return now + timedelta(minutes=mins)

        hh, mm = (int(x) for x in self._clean_hhmm(job.get("at")).split(":"))

        if freq == "hourly":
            nxt = now.replace(minute=mm, second=0, microsecond=0)
            return nxt if nxt > now else nxt + timedelta(hours=1)

        base = now.replace(hour=hh, minute=mm, second=0, microsecond=0)

        if freq == "daily":
            return base if base > now else base + timedelta(days=1)

        if freq == "weekdays":
            cand = base if base > now else base + timedelta(days=1)
            while cand.weekday() >= 5:       # 5 = Sat, 6 = Sun
                cand += timedelta(days=1)
            return cand

        if freq == "weekly":
            target = int(job.get("weekday") or 0) % 7
            cand = base + timedelta(days=(target - base.weekday()) % 7)
            return cand if cand > now else cand + timedelta(days=7)

        if freq == "monthly":
            dom = int(job.get("day_of_month") or 1)
            cand = self._month_day(now.year, now.month, dom, hh, mm)
            if cand <= now:
                y, m = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
                cand = self._month_day(y, m, dom, hh, mm)
            return cand

        return now + timedelta(days=1)

    def _reschedule(self, job: dict):
        nxt = self._compute_next_run(job)
        job["next_run"] = nxt.isoformat() if nxt else None

    @staticmethod
    def cadence_text(job: dict) -> str:
        f = job.get("frequency", "daily")
        at = job.get("at", "09:00")
        if f == "manual":
            return "Manual — runs only when you say so"
        if f == "event":
            return triggers.describe(job.get("trigger"))
        if f == "hourly":
            return f"Hourly at :{at.split(':')[1]}"
        if f == "daily":
            return f"Every day at {at}"
        if f == "weekdays":
            return f"Weekdays (Mon–Fri) at {at}"
        if f == "weekly":
            return f"Every {WEEKDAYS[int(job.get('weekday') or 0) % 7].capitalize()} at {at}"
        if f == "monthly":
            return f"Day {job.get('day_of_month', 1)} of each month at {at}"
        if f == "interval":
            return f"Every {job.get('interval_minutes', 60)} minutes"
        return f

    # ─────────────────────────────────────────────
    # CRUD
    # ─────────────────────────────────────────────
    def create_job(self, **fields) -> dict:
        """Create a task from explicit fields (the manual HUD dialog)."""
        secret = self._take_secret(fields)
        if str(fields.get("frequency") or "").lower() == "event":
            triggers.clean(fields.get("trigger"))        # raises TriggerError with a plain reason
        job = self._normalise({
            "id": str(uuid.uuid4()),
            "created_at": datetime.now().isoformat(),
            "owner": self._current_user(),
            **{k: v for k, v in fields.items() if v is not None},
        })
        if not job["prompt"].strip():
            raise ValueError("A task needs a prompt describing what CantoWork should do.")
        if job["frequency"] == "event":
            job["trigger"].update(ready=False, error="Setting up…")
        self.jobs.append(job)
        self.save_jobs()
        if job["frequency"] == "event":
            self._trigger_soon(job["id"], secret)
        log.info(f"Automated task created: {job['name']} ({self.cadence_text(job)})")
        return job

    @staticmethod
    def _current_user() -> str:
        try:
            from core.auth import auth_manager
            return auth_manager.current_user or ""
        except Exception:
            return ""

    def update_job(self, job_id: str, **fields) -> dict | None:
        job = self.get_job(job_id)
        if not job:
            return None
        secret = self._take_secret(fields)
        old_trig = dict(job.get("trigger") or {}) if job.get("frequency") == "event" else None
        if str(fields.get("frequency") or job.get("frequency")).lower() == "event" and fields.get("trigger") is not None:
            triggers.clean(fields.get("trigger"))
        schedule_keys = {"frequency", "at", "weekday", "day_of_month", "interval_minutes"}
        touched_schedule = any(k in fields and fields[k] is not None for k in schedule_keys)
        for k, v in fields.items():
            if v is not None:
                job[k] = v
        if touched_schedule:
            job.pop("next_run", None)
        merged = self._normalise(job)
        new_trig = merged.get("trigger")
        resetup = False
        if old_trig and not new_trig:                       # no longer started by an event
            self._trigger_soon(job_id, "", teardown=old_trig, setup=False)
        elif new_trig:
            if old_trig and not self._needs_new_hook(old_trig, new_trig, secret):
                for k in ("hook_id", "hook_url", "trigger_id", "ready", "error", "has_secret"):
                    if k in old_trig:
                        new_trig[k] = old_trig[k]
            else:
                for k in ("hook_id", "hook_url", "trigger_id", "has_secret"):
                    new_trig.pop(k, None)
                new_trig.update(ready=False, error="Setting up…")
                resetup = True
        idx = next(i for i, j in enumerate(self.jobs) if j["id"] == job_id)
        self.jobs[idx] = merged
        self.save_jobs()
        if resetup:
            self._trigger_soon(job_id, secret, teardown=old_trig)
        if merged["cloud"]:
            self._cloud_soon(cloud_automations.push, merged)
        return merged

    def get_job(self, job_id: str) -> dict | None:
        return next((j for j in self.jobs if j["id"] == job_id), None)

    # ── event triggers ──
    @staticmethod
    def _take_secret(fields: dict) -> str:
        """A Stripe signing secret goes to the gateway only, never into cron_jobs.json."""
        t = fields.get("trigger")
        if isinstance(t, dict) and "secret" in t:
            t = dict(t)
            secret = str(t.pop("secret") or "").strip()
            fields["trigger"] = t
            return secret
        return ""

    @staticmethod
    def _needs_new_hook(old: dict, new: dict, secret: str) -> bool:
        if old.get("type") != new.get("type") or not old.get("hook_id") and new["type"] in triggers.REMOTE:
            return True
        if new["type"] == "email":
            return old.get("inbox") != new.get("inbox")
        if new["type"] == "form":
            return (old.get("redirect_url") or "") != (new.get("redirect_url") or "")
        if new["type"] == "stripe":
            return bool(secret)
        if new["type"] == "folder":
            return old.get("path") != new.get("path")
        return False

    def _trigger_soon(self, job_id: str, secret: str = "", *, teardown: dict | None = None, setup: bool = True):
        """Create (or remove) a trigger's hook at the gateway in the background."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def go():
            if teardown:
                await triggers.teardown(teardown)
            if not setup:
                return
            job = self.get_job(job_id)
            if not job or job.get("frequency") != "event":
                return
            try:
                trig = dict(job["trigger"])
                if secret:
                    trig["secret"] = secret
                done = await triggers.setup({**job, "trigger": trig})
            except Exception as e:
                done = dict(job["trigger"], ready=False, error=str(e) or "Couldn't set this trigger up.")
            job = self.get_job(job_id)
            if not job:                                   # deleted while we were setting up
                await triggers.teardown(done)
                return
            job["trigger"] = done
            self.triggers.forget(job_id)                  # a fresh folder baseline / queue
            self.save_jobs()
            if job.get("cloud"):
                self._cloud_soon(cloud_automations.push, job)
            await self._broadcast({"type": "automation_update", "job_id": job_id, "name": job["name"],
                                   "status": job.get("last_status", "never")})
        loop.create_task(go())

    async def retry_trigger(self, job_id: str) -> dict | None:
        job = self.get_job(job_id)
        if not job or job.get("frequency") != "event":
            return None
        job["trigger"].update(ready=False, error="Setting up…")
        for k in ("hook_id", "hook_url", "trigger_id"):
            job["trigger"].pop(k, None)
        self.save_jobs()
        self._trigger_soon(job_id)
        return job

    def delete_job(self, job_id: str) -> bool:
        before = len(self.jobs)
        gone = self.get_job(job_id)
        self.jobs = [j for j in self.jobs if j["id"] != job_id]
        self.save_jobs()
        if gone and gone.get("trigger"):
            self.triggers.forget(job_id)
            self._trigger_soon(job_id, "", teardown=gone["trigger"], setup=False)
        if gone and gone.get("cloud"):
            self._cloud_soon(cloud_automations.remove, job_id)
        return len(self.jobs) < before

    def toggle_pause(self, job_id: str) -> dict | None:
        job = self.get_job(job_id)
        if not job:
            return None
        job["paused"] = not job.get("paused", False)
        if not job["paused"]:
            # Resuming: don't fire instantly for a slot that passed while paused.
            self._reschedule(job)
        self.save_jobs()
        if job["cloud"]:
            self._cloud_soon(cloud_automations.push, job)
        return job

    # ─────────────────────────────────────────────
    # Cloud mode (core/cloud_automations.py)
    # ─────────────────────────────────────────────
    async def set_cloud(self, job_id: str, on: bool, tz: str = "") -> dict:
        """Move a task to the CantoWork cloud (runs with this PC off) or back."""
        job = self.get_job(job_id)
        if not job:
            return {"success": False, "error": "Task not found."}
        try:
            if on:
                # the cloud runs on the person's own keys: set those up first (cloud-runner.js)
                st = await cloud_automations.runner_status()
                if st.get("signed_in") and not st.get("configured") and not st.get("error"):
                    return {"success": False, "needs_setup": True,
                            "error": "Set up the cloud runner with your own AI key first."}
                job["tz"] = tz or job.get("tz") or ""
                if job.get("frequency") not in ("manual", "event") and not job.get("next_run"):
                    self._reschedule(job)
                await cloud_automations.push(job)
            elif job.get("cloud"):
                await cloud_automations.remove(job_id)
        except cloud_automations.CloudError as e:
            return {"success": False, "error": str(e)}
        job["cloud"] = on
        if not on:
            self._reschedule(job)        # back on this PC: pick up from the next slot
        self.save_jobs()
        return {"success": True, "job": job}

    async def pull_cloud(self) -> bool:
        """Bring the cloud's runs back into the local store."""
        ids = [j["id"] for j in self.jobs if j.get("cloud")]
        if not ids:
            return False
        try:
            data = await cloud_automations.pull(ids)
        except cloud_automations.CloudError as e:
            log.debug(f"Cloud automations not refreshed: {e}")
            return False
        changed = False
        for job in self.jobs:
            if job["id"] in data:
                changed = cloud_automations.merge(job, data[job["id"]]) or changed
        if changed:
            self.save_jobs()
            await self._broadcast({"type": "automation_update", "status": "cloud"})
        return changed

    # ─────────────────────────────────────────────
    # Gmail gate — a Gmail task waits, paused, until the user has connected
    # their own Gmail, and resumes by itself once they have.
    # ─────────────────────────────────────────────
    @staticmethod
    async def gmail_connected() -> bool | None:
        """None when the plugin service can't be reached (don't change anything then)."""
        from core.plugins import plugin_manager
        try:
            return "gmail" in await plugin_manager.connections()
        except Exception:
            return None

    def _block(self, job: dict):
        if job.get("blocked") != "gmail":
            job["blocked_was_paused"] = bool(job.get("paused"))
            job["blocked"] = "gmail"
        job["paused"] = True

    async def check_gmail(self) -> list[dict]:
        """Pause Gmail tasks while Gmail isn't connected, resume them once it
        is. Returns the tasks still waiting on Gmail."""
        connected = None
        if any(j.get("connector") == "Gmail" for j in self.jobs):
            connected = await self.gmail_connected()
        changed = []
        for job in self.jobs:
            wants_gmail = job.get("connector") == "Gmail"
            if wants_gmail and connected is False and job.get("blocked") != "gmail":
                self._block(job)
                changed.append(job)
            elif job.get("blocked") == "gmail" and (connected or not wants_gmail):
                job["blocked"] = ""
                job["paused"] = bool(job.pop("blocked_was_paused", False))
                if not job["paused"]:
                    self._reschedule(job)    # no burst for slots missed while waiting
                changed.append(job)
        if changed:
            self.save_jobs()
            for job in changed:
                if job.get("cloud"):
                    self._cloud_soon(cloud_automations.push, job)
                log.info(f"Automation '{job['name']}' "
                         f"{'waits for Gmail' if job.get('blocked') else 'resumed — Gmail is connected'}")
            await self._broadcast({"type": "automation_update", "status": "gmail"})
        return [j for j in self.jobs if j.get("blocked") == "gmail"]

    def _state(self, **updates) -> dict:
        path = os.path.join(get_data_dir(), "automations_state.json")
        try:
            with open(path, encoding="utf-8") as f:
                state = json.load(f)
        except Exception:
            state = {}
        if updates:
            state.update(updates)
            try:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(state, f)
            except OSError:
                pass
        return state

    async def _gmail_housekeeping(self):
        """Every few minutes: apply the Gmail gate; once a day, remind the
        user about tasks still waiting on it."""
        waiting = await self.check_gmail()
        today = datetime.now().date().isoformat()
        if not waiting or self._state().get("gmail_reminded") == today:
            return
        self._state(gmail_reminded=today)
        names = ", ".join(f"“{j['name']}”" for j in waiting[:4]) + ("…" if len(waiting) > 4 else "")
        n = len(waiting)
        text = (f"{n} automation{'s are' if n > 1 else ' is'} paused because Gmail isn't connected: {names}. "
                "Connect Gmail in Plugins and they start again by themselves — or remove them in Automations.")
        await self._broadcast({"type": "reply", "content": f"⚠ {text}"})
        await self._broadcast({"type": "automation_update", "status": "gmail"})
        try:
            from core import desktop_notify
            desktop_notify.show("Automations waiting for Gmail", text, tag="cw-gmail-blocked")
        except Exception as e:
            log.debug(f"Gmail reminder toast skipped: {e}")

    @staticmethod
    def _cloud_soon(fn, *args):
        """Mirror a local edit to the cloud copy without blocking the caller."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        async def go():
            try:
                await fn(*args)
            except Exception as e:
                log.warning(f"Couldn't update the cloud copy of an automation: {e}")
        loop.create_task(go())

    # Backwards-compatible entry point used by the old tkinter Cron HUD.
    def add_job(self, connector, time_phrase, job_description):
        phrase = str(time_phrase).lower()
        freq = ("hourly" if "hour" in phrase else
                "weekly" if "week" in phrase else
                "monthly" if "month" in phrase else
                "daily" if "day" in phrase else "interval")
        return self.create_job(
            name=(job_description or "task")[:40].strip() or "task",
            description=job_description,
            prompt=job_description,
            frequency=freq,
            interval_minutes=5 if freq == "interval" else 60,
            connector=connector,
        )

    def public_view(self, job: dict) -> dict:
        """Job + derived display fields for the HUD."""
        data = dict(job)
        data["cadence"] = self.cadence_text(job)
        data["running"] = job["id"] in self._running_ids
        data["folder_path"] = self.folder_path(job.get("folder", "")) or ""
        data["cloud_blocker"] = cloud_automations.eligible(job)
        trig = job.get("trigger")
        if trig:
            data["trigger"] = {k: v for k, v in trig.items() if k != "secret"}
            data["trigger_queued"] = self.triggers.status(job)["queued"]
            if trig.get("type") == "form" and trig.get("hook_url"):
                data["form_snippet"] = triggers.form_snippet(trig["hook_url"])
        return data

    def list_public(self) -> list[dict]:
        return [self.public_view(j) for j in self.jobs]

    # ─────────────────────────────────────────────
    # Working folders
    # ─────────────────────────────────────────────
    @staticmethod
    def available_folders() -> list[str]:
        """Top-level project folders a task's output can be filed into."""
        root = get_project_root()
        try:
            names = sorted(
                n for n in os.listdir(root)
                if os.path.isdir(os.path.join(root, n))
                and not n.startswith((".", "_"))
                and n not in _FOLDER_BLACKLIST
            )
        except Exception:
            names = []
        return names

    @staticmethod
    def folder_path(folder: str) -> str | None:
        """Absolute path for a chosen folder, sandboxed to the project root."""
        if not folder:
            return None
        root = os.path.abspath(get_project_root())
        path = os.path.abspath(os.path.join(root, folder))
        if os.path.commonpath([root, path]) != root:
            log.warning(f"Task folder '{folder}' escapes the project root — ignoring.")
            return None
        return path

    # ─────────────────────────────────────────────
    # Automatic creation (CantoWork builds the task itself)
    # ─────────────────────────────────────────────
    _CLASSIFY_PROMPT = """You are CantoWork's task scheduler. Turn the user's request into ONE scheduled automation.

USER REQUEST:
\"\"\"{request}\"\"\"

CONTEXT:
- Current date and time: {now} ({weekday})
- Folders the output can be filed into: {folders}
- Delivery connectors available: HUD (show it in the CantoWork interface, the default), Gmail, WhatsApp, Slack, Discord, Telegram

Reply with ONE JSON object and NOTHING else — no prose, no markdown fence:
{{
  "name": "short-kebab-case-id",
  "description": "one line, what this automation is for",
  "prompt": "the full instruction CantoWork executes on every run. Self-contained: it runs with no chat history, so restate everything needed.",
  "frequency": "manual|hourly|daily|weekdays|weekly|monthly|interval|event",
  "trigger": null,
  "at": "HH:MM in 24h — the time of day it runs (ignored for hourly/interval/manual)",
  "weekday": 0,
  "day_of_month": 1,
  "interval_minutes": 60,
  "folder": "one of the folders above, or \\"\\" if the task produces no files",
  "connector": "HUD|Gmail|WhatsApp|Discord|Telegram",
  "notify_target": "an email address ONLY if the user named one — \\"\\" means the user's own Gmail address",
  "reasoning": "one sentence on why you picked this cadence"
}}

RULES:
- weekday: 0=Monday … 6=Sunday. Only meaningful for "weekly".
- If the user names no time, pick a sensible one (morning briefings 08:00, end-of-day summaries 18:00).
- "every morning/day" -> daily. "every workday/weekday" -> weekdays. "every N minutes/hours" -> interval.
- Use "manual" ONLY if the user explicitly wants to trigger it by hand.
- "event" when it should start because something HAPPENS ("when/whenever/each time/as soon as …"), not at a time.
  Then set "trigger" to ONE of:
    {{"type": "email", "inbox": "me|canto", "from": "sender name/address or \"\"", "subject": "words or \"\""}}
       (inbox "canto" only when the user means Canto's own inbox / emails sent to Canto)
    {{"type": "stripe", "events": ["payment_intent.succeeded", "checkout.session.completed", "invoice.paid",
       "customer.subscription.created", "charge.refunded", "charge.dispute.created"]}}  (pick the ones that fit)
    {{"type": "form", "match": ""}}      someone fills in a form on their website
    {{"type": "webhook", "match": ""}}   another service (Zapier, Make, Typeform, Shopify…) calls a URL
    {{"type": "folder", "path": "full folder path", "pattern": "*.pdf or *"}}   a new file lands in a folder on this PC
  The prompt then says what to do with the thing that happened (the run is given the email / payment / form / file).
- Choose a folder only when the task actually writes files (reports, images, videos, spreadsheets).
- Default connector is HUD unless the user asks to be emailed or messaged.
- The prompt only PRODUCES the content. Never tell it to send, email or message anything — CantoWork
  delivers the final answer through the connector by itself after the run."""

    async def create_from_prompt(self, request: str) -> dict:
        """AUTOMATIC mode: classify a free-text request into a full task."""
        request = (request or "").strip()
        if not request:
            return {"success": False, "error": "Describe what you want automated."}

        now = datetime.now()
        prompt = self._CLASSIFY_PROMPT.format(
            request=request,
            now=now.strftime("%Y-%m-%d %H:%M"),
            weekday=now.strftime("%A"),
            folders=", ".join(self.available_folders()) or "(none)",
        )

        spec, reasoning = {}, ""
        try:
            raw = await self.orchestrator.brain.architect_reason(prompt)
            spec = self._extract_json(raw)
            reasoning = str(spec.pop("reasoning", "")) if spec else ""
        except Exception as e:
            log.error(f"Task classification failed: {e}")

        if not spec:
            log.warning("Classifier returned no usable JSON — falling back to heuristics.")
            spec = self._heuristic_spec(request)
            reasoning = "Scheduled from the phrasing of your request."

        spec = self._sanitise_spec(spec, request)
        try:
            job = self.create_job(source="canto", **spec)
        except (ValueError, triggers.TriggerError) as e:
            return {"success": False, "error": str(e)}
        return {"success": True, "job": self.public_view(job), "reasoning": reasoning}

    @staticmethod
    def _extract_json(text: str) -> dict:
        """Pull the first JSON object out of a model reply (fences tolerated)."""
        if not text:
            return {}
        cleaned = re.sub(r"^\s*```(?:json)?|```\s*$", "", text.strip(),
                         flags=re.MULTILINE).strip()
        try:
            data = json.loads(cleaned)
            return data if isinstance(data, dict) else {}
        except Exception:
            pass
        depth, start = 0, -1
        for i, ch in enumerate(cleaned):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}" and depth:
                depth -= 1
                if depth == 0 and start >= 0:
                    try:
                        data = json.loads(cleaned[start:i + 1])
                        if isinstance(data, dict):
                            return data
                    except Exception:
                        start = -1
        return {}

    def _heuristic_spec(self, request: str) -> dict:
        """Regex fallback so AUTOMATIC still works when the model is unusable."""
        text = request.lower()
        spec = {"prompt": request, "description": request[:120], "frequency": "daily"}

        m = re.search(r"every\s+(\d+)\s*(minute|min|hour)", text)
        if m:
            n = int(m.group(1))
            spec["frequency"] = "interval"
            spec["interval_minutes"] = n * 60 if m.group(2) == "hour" else n
        elif "weekday" in text or "workday" in text or "monday to friday" in text:
            spec["frequency"] = "weekdays"
        elif "every hour" in text or "hourly" in text:
            spec["frequency"] = "hourly"
        elif "every month" in text or "monthly" in text:
            spec["frequency"] = "monthly"
        elif "every week" in text or "weekly" in text or any(d in text for d in WEEKDAYS):
            spec["frequency"] = "weekly"
            spec["weekday"] = next((i for i, d in enumerate(WEEKDAYS) if d in text), 0)

        t = re.search(r"(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)", text)
        if t:
            hour = int(t.group(1)) % 12 + (12 if t.group(3) == "pm" else 0)
            spec["at"] = f"{hour:02d}:{int(t.group(2) or 0):02d}"
        else:
            t = re.search(r"at\s+(\d{1,2}):(\d{2})", text)
            if t:
                spec["at"] = f"{int(t.group(1)) % 24:02d}:{int(t.group(2)) % 60:02d}"
            elif "morning" in text:
                spec["at"] = "08:00"
            elif "evening" in text or "end of day" in text:
                spec["at"] = "18:00"
            elif "night" in text:
                spec["at"] = "21:00"

        words = re.findall(r"[a-z0-9]+", text)[:4]
        spec["name"] = "-".join(words) or "automated-task"
        for conn in ("gmail", "whatsapp", "slack", "discord", "telegram"):
            if conn in text or (conn == "gmail" and "email" in text):
                spec["connector"] = conn.capitalize() if conn != "gmail" else "Gmail"
                break
        return spec

    def _sanitise_spec(self, spec: dict, request: str) -> dict:
        """Clamp whatever the classifier produced into valid field values."""
        folders = {f.lower(): f for f in self.available_folders()}
        folder = str(spec.get("folder") or "").strip().strip("/\\")
        out = {
            "name": (str(spec.get("name") or "").strip() or "automated-task")[:60],
            "description": str(spec.get("description") or request)[:240],
            "prompt": str(spec.get("prompt") or request).strip() or request,
            "frequency": str(spec.get("frequency") or "daily").lower(),
            "at": self._clean_hhmm(spec.get("at")),
            "folder": folders.get(folder.lower(), ""),
            "connector": str(spec.get("connector") or "HUD"),
            "notify_target": str(spec.get("notify_target") or "").strip(),
        }
        if out["frequency"] not in FREQUENCIES:
            out["frequency"] = "daily"
        if out["frequency"] == "event":
            try:
                out["trigger"] = triggers.clean(spec.get("trigger"))
            except triggers.TriggerError:
                out["frequency"] = "manual"              # the user can pick the trigger in the dialog
        try:
            out["weekday"] = max(0, min(6, int(spec.get("weekday", 0))))
        except Exception:
            out["weekday"] = 0
        try:
            out["day_of_month"] = max(1, min(31, int(spec.get("day_of_month", 1))))
        except Exception:
            out["day_of_month"] = 1
        try:
            out["interval_minutes"] = max(5, min(10080, int(spec.get("interval_minutes", 60))))
        except Exception:
            out["interval_minutes"] = 60
        return out

    # ─────────────────────────────────────────────
    # Execution
    # ─────────────────────────────────────────────
    def _build_query(self, job: dict, event: dict | None = None) -> str:
        parts = [
            "AUTOMATED TASK RUN — you are executing a scheduled task with no user "
            "watching. Do not ask questions and do not wait for approval; complete "
            "the work and report the outcome.",
            f"Task name: {job['name']}",
        ]
        if job.get("description"):
            parts.append(f"Purpose: {job['description']}")
        parts.append(f"Cadence: {self.cadence_text(job)}")
        parts.append(f"Run started: {datetime.now().strftime('%Y-%m-%d %H:%M')}")

        folder = self.folder_path(job.get("folder", ""))
        if folder:
            try:
                os.makedirs(folder, exist_ok=True)
            except Exception as e:
                log.warning(f"Could not create task folder {folder}: {e}")
            parts.append(
                f"Working folder: {folder}\n"
                "Every file this task produces must be saved inside that folder.")
        connector = str(job.get("connector") or "HUD")
        if connector.lower() != "hud":
            parts.append(
                f"Delivery: when you finish, CantoWork sends your final answer via {connector} by itself. "
                "Do NOT send, email or message anything yourself — no Gmail, WhatsApp, Slack, Discord or Telegram "
                "tool, browser or script — even if the instruction below says to. Make your final answer the "
                "finished content, written ready to be sent as-is.")
        if event and job.get("trigger"):
            parts.append(triggers.event_prompt(job["trigger"], event))
            if event.get("test"):
                parts.append("(This is a TEST event the user made up to try the automation; "
                             "treat names and addresses in it as examples.)")
        parts.append(f"\nINSTRUCTION:\n{job['prompt']}")
        return "\n".join(parts)

    async def run_job(self, job_id: str, manual: bool = False) -> dict:
        """Execute one task now. Returns {success, output}. An event automation
        run by hand gets a made-up sample event."""
        job = self.get_job(job_id)
        if not job:
            return {"success": False, "output": "Task not found."}
        if job_id in self._running_ids:
            return {"success": False, "output": "That task is already running."}
        event = await self.triggers.test_event(job) if job.get("frequency") == "event" else None
        return await self._execute_job(job, manual=manual, event=event)

    # Kept for the old tkinter HUD.
    async def test_run(self, job_id):
        return await self.run_job(job_id, manual=True)

    async def _execute_job(self, job: dict, manual: bool = False, event: dict | None = None) -> dict:
        job_id = job["id"]
        self._running_ids.add(job_id)
        job["last_status"] = "running"
        await self._broadcast({"type": "automation_update", "job_id": job_id, "status": "running",
                               "name": job["name"]})

        started = datetime.now()
        success, output, delivery = False, "", ""
        try:
            from core import sessions
            sess = sessions.ephemeral(f"auto:{job_id}") if sessions.enabled() else None
            if sess is not None:
                # its own session (core/sessions.py): runs alongside chats, fresh history every run
                async with self._exec_lock:
                    sess.pinned_model = job.get("model") or None
                    sess.sync()
                    sess.brain.effort = "high"     # nobody to ask for a retry: do it properly
                    from core import permissions
                    with permissions.automation_run(job["name"]):
                        output = await sess.process(
                            self._build_query(job, event), is_screen_share=False,
                            unattended=not _wants_desktop(job.get("prompt", "")))
                    output = (output or "").strip() or "Task ran but produced no output."
                    success = True
                delivery = await self._deliver(job, output)
                raise _Done()
            from core.turn_gate import gate as _brain_gate
            # wait for any chat turn first: the brain holds one conversation at a time
            async with self._exec_lock, _brain_gate.using(f"automation:{job.get('name', '')}"):
                brain = self.orchestrator.brain
                # The brain's history and active model belong to the user's
                # chat — borrow them, then hand them back untouched.
                saved_history = list(getattr(brain, "conversation_history", []))
                saved_model = getattr(brain, "model", None)
                saved_effort = getattr(brain, "effort", "medium")
                try:
                    if job.get("model") and job["model"] != saved_model:
                        brain.set_model(job["model"])
                    brain.effort = "high"     # nobody to ask for a retry: do it properly
                    from core import permissions
                    with permissions.automation_run(job["name"]):
                        output = await self.orchestrator._process_message(
                            self._build_query(job, event), is_screen_share=False,
                            unattended=not _wants_desktop(job.get("prompt", "")))
                    output = (output or "").strip() or "Task ran but produced no output."
                    success = True
                finally:
                    try:
                        brain.effort = saved_effort
                        brain.conversation_history = saved_history
                        if saved_model and getattr(brain, "model", None) != saved_model:
                            brain.set_model(saved_model)
                    except Exception as e:
                        log.warning(f"Could not restore brain state after task run: {e}")

            delivery = await self._deliver(job, output)
        except _Done:
            pass
        except Exception as e:
            success, output = False, f"Task failed: {e}"
            log.error(f"Automated task '{job.get('name')}' failed: {e}")
        finally:
            self._running_ids.discard(job_id)

        # The task may have been edited mid-run (which swaps the dict) — write
        # the outcome onto whatever is in the store now.
        job = self.get_job(job_id) or job
        job["last_run"] = started.isoformat()
        # The user asked for the result somewhere — a run whose delivery
        # failed didn't do its job, however good the content was.
        delivered = success and not delivery.startswith("failed")
        job["last_status"] = "ok" if delivered else "error"
        job["last_delivery"] = delivery
        job["last_result"] = output[:4000]
        job["run_count"] = int(job.get("run_count", 0)) + 1
        job.setdefault("history", []).append({
            "at": started.isoformat(),
            "status": job["last_status"],
            "trigger": "manual" if manual else ("event" if event else "schedule"),
            **({"event": triggers.summarize(job.get("trigger") or {}, event).get("title", "")[:160]}
               if event and job.get("trigger") else {}),
            "delivery": delivery,
            "output": output[:1500],
        })
        job["history"] = job["history"][-10:]
        self.save_jobs()

        await self._broadcast({
            "type": "automation_update", "job_id": job_id, "name": job["name"],
            "status": job["last_status"], "delivery": delivery, "output": output[:1500],
        })
        return {"success": delivered, "output": output, "delivery": delivery}

    async def _send_gmail(self, job: dict, subject: str, body: str) -> str:
        """Email the result straight through the Gmail plugin — no model in the
        loop, so the address can't be guessed and a failure can't be glossed
        over. Returns the address it went to."""
        from core.plugins import plugin_manager
        if "gmail" not in await plugin_manager.connections(force=True):
            stored = self.get_job(job["id"])
            if stored:
                self._block(stored)      # wait, paused, until Gmail is connected again
            raise RuntimeError("Gmail isn't connected — connect it in Plugins")
        to = (job.get("notify_target") or "").strip()
        if not to:
            prof = await plugin_manager.execute("GMAIL_GET_PROFILE", {"user_id": "me"})
            data = prof.get("data") or {}
            data = data.get("response_data") or data.get("data") or data
            to = str(data.get("emailAddress") or data.get("email_address") or "").strip()
            if not prof.get("successful") or "@" not in to:
                raise RuntimeError(f"couldn't read your Gmail address ({prof.get('error') or 'no address'})")
        res = await plugin_manager.execute("GMAIL_SEND_EMAIL", {
            "recipient_email": to, "subject": subject, "body": body, "user_id": "me"})
        if not res.get("successful"):
            raise RuntimeError(str(res.get("error") or "Gmail refused the message"))
        log.info(f"Automation '{job['name']}' emailed to {to}")
        return to

    async def _deliver(self, job: dict, output: str) -> str:
        """Route the result to the task's connector. HUD is the default and
        always works — connectors are best-effort on top. Returns what
        happened ("hud", "sent to …", "failed: …")."""
        connector = str(job.get("connector") or "HUD").lower()
        header = f"⏱ AUTOMATED TASK · {job['name']}"

        if connector == "hud":
            await self._broadcast({"type": "reply", "content": f"{header}\n\n{output}"})
            return "hud"

        try:
            if connector == "gmail":
                # The agent often opens with its own "Subject: …" line — use it.
                m = re.match(r"\s*\**subject\**\s*:\s*(.+?)\s*(?:\n|$)", output, re.I)
                if m:
                    subject, body = m.group(1).strip("* "), output[m.end():].lstrip()
                else:
                    title = job["name"].replace("-", " ").replace("_", " ").strip().capitalize()
                    subject, body = f"{title} · {datetime.now():%d %b %Y}", output
                to = await self._send_gmail(job, subject[:150], body)
                await self._broadcast({"type": "reply", "content": f"{header}\n\n(Emailed to {to})\n\n{output}"})
                return f"sent to {to}"
            elif connector == "whatsapp" and getattr(self.orchestrator, "whatsapp", None):
                # Results only ever go to your own "Message yourself" chat.
                if not await self.orchestrator.whatsapp.send_to_self(f"🤖 {header}\n\n{output}"):
                    raise RuntimeError("WhatsApp isn't linked")
                return "sent to WhatsApp"
            elif connector == "slack" and getattr(self.orchestrator, "slack", None):
                # A DM to the first person on the Slack allowed list.
                await self.orchestrator.slack.send_message(f"*{header}*\n\n{output}")
                return "sent to Slack"
            elif connector == "discord" and getattr(self.orchestrator, "discord", None):
                await self.orchestrator.discord.send_message(f"🤖 **{header}**\n\n{output}")
                return "sent to Discord"
            elif connector == "telegram" and getattr(self.orchestrator, "telegram", None):
                await self.orchestrator.telegram.send_message(f"🤖 {header}\n\n{output}")     # plain text: no parse mode
                return "sent to Telegram"
            else:
                raise RuntimeError(f"{job.get('connector')} isn't set up")
        except Exception as e:
            log.error(f"Delivery via {connector} failed: {e}")
            await self._broadcast({
                "type": "reply",
                "content": f"{header}\n\n(Delivery via {job.get('connector')} failed: {e})\n\n{output}",
            })
            return f"failed: {e}"

    @staticmethod
    async def _broadcast(payload: dict):
        try:
            from core.web_server import broadcast_chat
            await broadcast_chat(payload)
        except Exception:
            pass

    # ─────────────────────────────────────────────
    # Scheduler loop
    # ─────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return
        self.is_running = True
        asyncio.create_task(self._loop())
        from core import cron_wake
        cron_wake.sync_soon(self.jobs)
        log.info(f"Automated task scheduler online — {len(self.jobs)} task(s) loaded.")

    def stop(self):
        self.is_running = False
        from core import cron_wake
        try:
            os.remove(cron_wake.heartbeat_path())
        except OSError:
            pass

    @staticmethod
    def _beat():
        """Tells the headless runner the app is open and running tasks itself."""
        from core import cron_wake
        try:
            with open(cron_wake.heartbeat_path(), "w") as f:
                f.write(datetime.now().isoformat())
        except OSError:
            pass

    def _catch_up_pass(self):
        """First tick after launch: decide what to do with runs that were due
        while CantoWork was closed."""
        now = datetime.now()
        changed = False
        for job in self.jobs:
            if job.get("frequency") in ("manual", "event") or not job.get("next_run") or job.get("cloud"):
                continue
            try:
                due = datetime.fromisoformat(job["next_run"])
            except Exception:
                self._reschedule(job)
                changed = True
                continue
            if due < now - CATCH_UP_GRACE:
                log.info(f"Task '{job['name']}' missed its slot by more than "
                         f"{CATCH_UP_GRACE} — rolling forward.")
                self._reschedule(job)
                changed = True
        if changed:
            self.save_jobs()

    async def _loop(self):
        ticks = 0
        while self.is_running:
            self._beat()
            if ticks % 10 == 0:              # every ~5 minutes: cloud results + Gmail gate
                asyncio.create_task(self.pull_cloud())
                asyncio.create_task(self._gmail_housekeeping())
            ticks += 1
            asyncio.create_task(self.triggers.tick())      # events: pull, folders, start runs
            try:
                if not self._booted:
                    self._booted = True
                    self._catch_up_pass()

                now = datetime.now()
                for job in list(self.jobs):
                    try:
                        if job.get("paused") or job.get("frequency") in ("manual", "event") or job.get("cloud"):
                            continue
                        if job["id"] in self._running_ids or not job.get("next_run"):
                            continue
                        due = datetime.fromisoformat(job["next_run"])
                        if now < due:
                            continue
                        log.info(f"Automated task triggered: {job['name']}")
                        # Reschedule before running so a long task can't
                        # re-trigger itself on the next tick.
                        self._reschedule(job)
                        self.save_jobs()
                        asyncio.create_task(self._execute_job(job))
                    except Exception as e:
                        log.error(f"Task '{job.get('name', job.get('id'))}' "
                                  f"could not be scheduled: {e}")
                        self._reschedule(job)
                        self.save_jobs()
            except Exception as e:
                log.error(f"Task scheduler loop error: {e}")

            await asyncio.sleep(30)
