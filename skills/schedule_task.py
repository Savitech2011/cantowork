"""
CantoWork Agent — Automated Task Scheduling Skill

Lets CantoWork create, list, pause and delete recurring automated tasks straight
from chat or voice ("every weekday at 8am, brief me on my inbox"). The HUD's
AUTOMATED TASKS module manages exactly the same store.
"""

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)


class ScheduleTaskSkill(BaseSkill):
    """Create and manage recurring background tasks."""

    def __init__(self):
        self.orchestrator = None

    @property
    def name(self) -> str:
        return "schedule_task"

    @property
    def description(self) -> str:
        return "Create, list, pause or delete recurring automated tasks that CantoWork runs on a schedule"

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Manage AUTOMATED TASKS — work CantoWork performs repeatedly on a schedule, "
                    "without the user present (daily briefings, weekly reports, periodic checks, "
                    "recurring folder cleanups). Use this whenever the user asks for something to "
                    "happen 'every day / every morning / weekly / every N minutes / from now on'. "
                    "Also for work that should start WHEN SOMETHING HAPPENS: a new email (in the user's Gmail or "
                    "Canto's inbox, optionally from someone / about something), a Stripe payment, someone "
                    "filling in a form on their website, another app calling a link (Zapier, Make, Typeform), "
                    "or a new file in a folder on this PC — e.g. 'whenever a client emails me, draft a reply', "
                    "'when someone pays on Stripe, write a thank-you note'. "
                    "For a ONE-OFF alert at a specific time, use 'set_reminder' instead — this "
                    "skill is for repeating work that produces a result."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["create", "list", "pause", "resume", "delete"],
                            "description": "What to do. Defaults to 'create'.",
                        },
                        "request": {
                            "type": "string",
                            "description": (
                                "For 'create': the user's full request in plain language, "
                                "including the cadence and any time of day, e.g. "
                                "'every weekday at 8am summarize my unread emails and calendar' or "
                                "'whenever an email from acme.com arrives, summarize it'. "
                                "CantoWork classifies it into a scheduled task automatically."
                            ),
                        },
                        "name": {
                            "type": "string",
                            "description": "For 'pause'/'resume'/'delete': the name of the task to act on.",
                        },
                    },
                    "required": ["action"],
                },
            },
        }

    def _cron(self):
        return getattr(self.orchestrator, "cron_manager", None) if self.orchestrator else None

    @staticmethod
    def _summary(cron, job: dict) -> str:
        lines = [
            "AUTOMATED TASK REGISTERED",
            "─────────────────────────",
            f"Name: {job['name']}",
            f"Purpose: {job.get('description') or job['prompt'][:120]}",
            f"Cadence: {cron.cadence_text(job)}",
        ]
        if job.get("next_run") and job.get("frequency") != "event":
            lines.append(f"Next run: {job['next_run'].replace('T', ' ')[:16]}")
        if job.get("folder"):
            lines.append(f"Working folder: {job['folder']}")
        lines.append(f"Delivered via: {job.get('connector', 'HUD')}")
        trig = job.get("trigger") or {}
        if trig:
            how = {
                "email": "It's connecting to the inbox now; new emails start it within a minute or two.",
                "stripe": "The user must add the link shown on the Automations page as a Stripe webhook "
                          "(Developers › Webhooks), then paste its signing secret back in Edit.",
                "form": "The Automations page shows the form link and a ready-made HTML form to paste into "
                        "their website.",
                "webhook": "The Automations page shows the link the other app should call.",
                "folder": "It watches the folder while CantoWork is open; files already there are ignored.",
            }.get(trig.get("type"), "")
            lines.append(f"Trigger: {how} Each event runs it once (at most 20 runs an hour). "
                         "'Try it' runs it with a sample event.")
        lines.append("Manage it in the HUD under MORE » AUTOMATED TASKS.")
        return "\n".join(lines)

    def _find(self, cron, name: str):
        needle = (name or "").strip().lower()
        if not needle:
            return None
        return next((j for j in cron.jobs if j["name"].lower() == needle), None) or \
               next((j for j in cron.jobs if needle in j["name"].lower()), None)

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        cron = self._cron()
        if not cron:
            return SkillResult(success=False, data="",
                               error="The task scheduler is not available right now.")

        action = str(kwargs.get("action") or "create").lower()

        if action == "list":
            if not cron.jobs:
                return SkillResult(success=True, data="No automated tasks are scheduled.")
            rows = [
                f"• {j['name']} — {cron.cadence_text(j)}"
                f"{' [PAUSED]' if j.get('paused') else ''}"
                f" — last run: {(j.get('last_run') or 'never').replace('T', ' ')[:16]}"
                f" ({j.get('last_status', 'never')})"
                for j in cron.jobs
            ]
            return SkillResult(success=True,
                               data="AUTOMATED TASKS\n───────────────\n" + "\n".join(rows))

        if action in ("pause", "resume", "delete"):
            job = self._find(cron, kwargs.get("name", ""))
            if not job:
                return SkillResult(
                    success=False, data="",
                    error=f"No automated task named '{kwargs.get('name', '')}'. "
                          f"Known tasks: {', '.join(j['name'] for j in cron.jobs) or 'none'}.")
            if action == "delete":
                cron.delete_job(job["id"])
                return SkillResult(success=True, data=f"Deleted the automated task '{job['name']}'.")
            want_paused = action == "pause"
            if not want_paused and job.get("blocked") == "gmail":
                if any(j["id"] == job["id"] for j in await cron.check_gmail()):
                    return SkillResult(success=False, data="", error=(
                        f"'{job['name']}' emails its results and Gmail isn't connected. Ask the user to connect "
                        "Gmail in Plugins; it resumes by itself once they do."))
                return SkillResult(success=True, data=f"Automated task '{job['name']}' resumed.")
            if bool(job.get("paused")) != want_paused:
                cron.toggle_pause(job["id"])
            state = "paused" if want_paused else "resumed"
            return SkillResult(success=True, data=f"Automated task '{job['name']}' {state}.")

        # ── create ──
        request = str(kwargs.get("request") or "").strip()
        if not request:
            return SkillResult(success=False, data="",
                               error="Tell me what should be automated and how often.")
        if progress_callback:
            await progress_callback("Classifying the request into a scheduled task...")

        result = await cron.create_from_prompt(request)
        if not result.get("success"):
            return SkillResult(success=False, data="",
                               error=result.get("error", "Could not schedule that task."))

        job = result["job"]
        note = f"\nReasoning: {result['reasoning']}" if result.get("reasoning") else ""
        if any(j["id"] == job["id"] for j in await cron.check_gmail()):
            note += ("\n\nPAUSED UNTIL GMAIL IS CONNECTED: this task emails its results, and the user hasn't "
                     "connected their Gmail yet. Tell them plainly: connect Gmail in Plugins (it's sent from "
                     "their own Gmail account) and the task starts by itself; until then it stays paused and "
                     "CantoWork reminds them once a day.")
        return SkillResult(
            success=True,
            data=self._summary(cron, job) + note,
            notification=f"Automated task '{job['name']}' scheduled — {job['cadence']}.",
            metadata={"task_id": job["id"], "cadence": job["cadence"]},
        )
