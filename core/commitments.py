"""
CantoWork — Future Commitments engine ("remember to act later").

Gives CantoWork the ability to remember an action and perform it when a
specific future TIME or CONDITION is met. Complements (does not replace)
the cron manager and the reminder skill.

Architecture — the cheap version of a cron heartbeat:
  1. CAPTURE happens at conversation time: the brain's
     `commit_future_action` tool stores a structured commitment here,
     so no background LLM polling is needed to notice it.
  2. WATCH loop (30s): time/cron triggers fire by pure clock
     comparison; condition triggers run FREE checkers first
     (file exists, process running, battery, price API, URL contents),
     throttled per commitment. Only genuinely ambiguous natural-language
     conditions reach an LLM — and then ONE batched Groq call evaluates
     all of them together, throttled to once per 10 minutes.
  3. SAFETY-NET HEARTBEAT (30 min): scans only NEW episodic memories
     for implicit obligations ("I must not forget to submit by Friday").
     A keyword prefilter means the single Groq classification call only
     runs when the text actually sounds like a reminder.

Everything runs on free tiers — $0.
"""

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timedelta

import config
from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

TICK_SECONDS = 30
CATCH_UP_GRACE = timedelta(hours=12)       # missed time triggers fire within this window
CONDITION_DEFAULT_GAP_MIN = 5              # min minutes between condition checks
CONDITION_COOLDOWN_MIN = 60                # min minutes between two fires of the same commitment
SEMANTIC_BATCH_GAP_MIN = 10                # min minutes between batched semantic-LLM checks
HEARTBEAT_GAP_MIN = 30                     # safety-net reconciliation cadence

# Words that make an episode worth handing to the (free) classifier.
_HEARTBEAT_KEYWORDS = (
    "remind", "don't forget", "dont forget", "must not forget", "mustn't",
    "remember to", "by tomorrow", "deadline", "no later than", "at ",
    "when ", "before ", "until ", "follow up", "check back",
)

CONDITION_CHECKERS = (
    "file_exists", "process_running", "battery_below", "url_contains",
    "price_below", "price_above", "time_window", "semantic",
)


class CommitmentWatcher:
    """Stores commitments and fires them when their trigger is met."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        from core.auth import auth_manager
        self.file_path = auth_manager.get_user_data_path("commitments.json")
        self.commitments = self._load()
        self.is_running = False
        self._firing_ids: set[str] = set()
        self._exec_lock = asyncio.Lock()
        self._last_semantic_check = datetime.min
        self._last_heartbeat = datetime.min
        self._heartbeat_cursor = self._episodic_line_count()  # only scan NEW episodes

    # ─────────────────────────────────────────────
    # Persistence
    # ─────────────────────────────────────────────
    def _load(self) -> list[dict]:
        try:
            if os.path.exists(self.file_path):
                with open(self.file_path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    return [c for c in raw if isinstance(c, dict)]
        except Exception as e:
            log.error(f"Failed to load commitments: {e}")
        return []

    def _save(self):
        try:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
            with open(self.file_path, "w", encoding="utf-8") as f:
                json.dump(self.commitments, f, indent=4, ensure_ascii=False)
        except Exception as e:
            log.error(f"Failed to save commitments: {e}")

    def _episodic_path(self) -> str:
        return os.path.join(
            get_data_dir(), "users",
            getattr(self.orchestrator, "user_name", "") or "default",
            "memory", "episodic.jsonl")

    def _episodic_line_count(self) -> int:
        try:
            path = self._episodic_path()
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    return sum(1 for line in f if line.strip())
        except Exception:
            pass
        return 0

    # ─────────────────────────────────────────────
    # CRUD
    # ─────────────────────────────────────────────
    def create(self, spec: dict) -> dict:
        """Create a commitment from a (possibly partial) spec produced by
        the brain. Raises ValueError on unusable input."""
        action = str(spec.get("action") or spec.get("task") or "").strip()
        if not action:
            raise ValueError("A commitment needs an 'action' describing what to do.")

        trigger = dict(spec.get("trigger") or {})
        ttype = str(trigger.get("type") or spec.get("trigger_type") or "time").lower()
        if ttype not in ("time", "cron", "condition"):
            raise ValueError(f"Unknown trigger type '{ttype}' (time|cron|condition).")

        now = datetime.now()
        commitment = {
            "id": str(uuid.uuid4()),
            "created_at": now.isoformat(),
            "action": action,
            "kind": str(spec.get("kind") or "notify").lower(),   # notify | task
            "trigger": {"type": ttype},
            "repeat": bool(spec.get("repeat", False)),
            "status": "active",
            "last_check": None,
            "last_fired": None,
            "run_count": 0,
        }
        if commitment["kind"] not in ("notify", "task"):
            commitment["kind"] = "notify"

        if ttype == "time":
            at = trigger.get("at") or spec.get("at")
            when = self._parse_when(at)
            if not when:
                raise ValueError(f"Could not parse trigger time: '{at}'.")
            if when <= now and not spec.get("_allow_past"):
                raise ValueError("A time trigger must be in the future.")
            commitment["trigger"]["at"] = when.isoformat()

        elif ttype == "cron":
            commitment["trigger"].update({
                "frequency": str(trigger.get("frequency") or "daily").lower(),
                "at": trigger.get("at") or "09:00",
                "weekday": int(trigger.get("weekday") or 0),
                "day_of_month": int(trigger.get("day_of_month") or 1),
                "interval_minutes": int(trigger.get("interval_minutes") or 60),
            })
            commitment["repeat"] = True

        else:  # condition
            checker = str(trigger.get("checker") or "").lower()
            if checker not in CONDITION_CHECKERS:
                raise ValueError(
                    f"Unknown condition checker '{checker}'. "
                    f"Options: {', '.join(CONDITION_CHECKERS)}.")
            commitment["trigger"]["checker"] = checker
            commitment["trigger"]["params"] = dict(trigger.get("params") or {})
            commitment["trigger"]["description"] = str(
                trigger.get("description") or spec.get("condition") or "").strip()
            if checker == "semantic" and not commitment["trigger"]["description"]:
                raise ValueError("A semantic condition needs a plain-English description.")
            commitment["trigger"]["gap_minutes"] = max(
                1, int(spec.get("check_every_minutes") or CONDITION_DEFAULT_GAP_MIN))
            commitment["trigger"]["cooldown_minutes"] = max(
                1, int(spec.get("cooldown_minutes") or CONDITION_COOLDOWN_MIN))

        self.commitments.append(commitment)
        self._save()
        self._log("commitment_created", self.describe(commitment))
        log.info(f"Commitment created: {self.describe(commitment)}")
        return commitment

    def list_active(self) -> list[dict]:
        return [c for c in self.commitments if c.get("status") == "active"]

    def cancel(self, commitment_id: str) -> bool:
        c = self.get(commitment_id)
        if not c:
            return False
        c["status"] = "cancelled"
        c["cancelled_at"] = datetime.now().isoformat()
        self._save()
        self._log("commitment_cancelled", self.describe(c))
        return True

    def get(self, commitment_id: str) -> dict | None:
        return next((c for c in self.commitments if c.get("id") == commitment_id), None)

    def describe(self, c: dict) -> str:
        t = c.get("trigger", {})
        ttype = t.get("type")
        if ttype == "time":
            try:
                when = datetime.fromisoformat(t.get("at", ""))
                trig = f"at {when.strftime('%Y-%m-%d %H:%M')}"
            except Exception:
                trig = f"at {t.get('at')}"
        elif ttype == "cron":
            trig = f"every {t.get('frequency', 'day')} at {t.get('at', '??:??')}"
        else:
            trig = f"when: {t.get('description') or t.get('checker')}"
        return f"'{c.get('action')}' ({trig})"

    @staticmethod
    def _parse_when(value) -> datetime | None:
        if not value:
            return None
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value))
        except ValueError:
            pass
        try:
            from dateutil import parser as dateparser
            parsed = dateparser.parse(str(value), fuzzy=True)
            if parsed and parsed > datetime.now():
                return parsed
        except Exception:
            pass
        return None

    # ─────────────────────────────────────────────
    # Scheduler loop
    # ─────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return
        self.is_running = True
        asyncio.create_task(self._loop())
        log.info(f"Commitment watcher online — {len(self.list_active())} active commitment(s).")

    def stop(self):
        self.is_running = False

    async def _loop(self):
        first_tick = True
        while self.is_running:
            try:
                now = datetime.now()
                if first_tick:
                    first_tick = False
                    self._catch_up_pass(now)

                for c in list(self.commitments):
                    if c.get("status") != "active" or c["id"] in self._firing_ids:
                        continue
                    try:
                        if self._trigger_met(c, now):
                            asyncio.create_task(self._fire(c))
                    except Exception as e:
                        log.error(f"Commitment check failed for {c.get('id')}: {e}")

                # Natural-language conditions: one batched free LLM call,
                # self-throttled to once per SEMANTIC_BATCH_GAP_MIN minutes.
                await self._semantic_batch()

                if (now - self._last_heartbeat) >= timedelta(minutes=HEARTBEAT_GAP_MIN):
                    self._last_heartbeat = now
                    asyncio.create_task(self._heartbeat())
            except Exception as e:
                log.error(f"Commitment loop error: {e}")
            await asyncio.sleep(TICK_SECONDS)

    def _catch_up_pass(self, now: datetime):
        """Time triggers missed while CantoWork was closed: fire if inside the
        grace window, otherwise mark missed (no stale bursts)."""
        changed = False
        for c in self.commitments:
            if c.get("status") != "active" or c["trigger"].get("type") != "time":
                continue
            try:
                when = datetime.fromisoformat(c["trigger"]["at"])
            except Exception:
                continue
            if when <= now and not c.get("last_fired"):
                if now - when <= CATCH_UP_GRACE:
                    log.info(f"Commitment missed its slot while offline — firing now: {self.describe(c)}")
                else:
                    c["status"] = "missed"
                    changed = True
                    log.info(f"Commitment too old to catch up — marked missed: {self.describe(c)}")
        if changed:
            self._save()

    # ─────────────────────────────────────────────
    # Trigger evaluation (deterministic + free checkers)
    # ─────────────────────────────────────────────
    def _trigger_met(self, c: dict, now: datetime) -> bool:
        t = c["trigger"]
        ttype = t.get("type")

        if ttype == "time":
            try:
                return now >= datetime.fromisoformat(t["at"])
            except Exception:
                return False

        if ttype == "cron":
            nxt = t.get("next_run")
            if nxt:
                try:
                    if now < datetime.fromisoformat(nxt):
                        return False
                    return True
                except Exception:
                    pass
            # First sighting: compute the next slot via the cron manager's math.
            t["next_run"] = self._next_cron_run(t, now).isoformat()
            self._save()
            return False

        # condition — throttle per commitment
        gap = timedelta(minutes=int(t.get("gap_minutes") or CONDITION_DEFAULT_GAP_MIN))
        if c.get("last_check"):
            try:
                if now - datetime.fromisoformat(c["last_check"]) < gap:
                    return False
            except Exception:
                pass
        cooldown = timedelta(minutes=int(t.get("cooldown_minutes") or CONDITION_COOLDOWN_MIN))
        if c.get("last_fired"):
            try:
                if now - datetime.fromisoformat(c["last_fired"]) < cooldown:
                    return False
            except Exception:
                pass

        checker = t.get("checker")
        if checker == "semantic":
            return False  # handled in batch by _semantic_batch()

        c["last_check"] = now.isoformat()
        met = self._run_checker(checker, t.get("params") or {})
        if met:
            self._save()
        return met

    def _next_cron_run(self, t: dict, after: datetime) -> datetime:
        """Reuse CronManager's schedule maths on a job-shaped dict."""
        job = {
            "frequency": t.get("frequency", "daily"),
            "at": t.get("at", "09:00"),
            "weekday": t.get("weekday", 0),
            "day_of_month": t.get("day_of_month", 1),
            "interval_minutes": t.get("interval_minutes", 60),
        }
        try:
            nxt = self.orchestrator.cron_manager._compute_next_run(job, after)
            if nxt:
                return nxt
        except Exception as e:
            log.warning(f"Cron math for commitment failed: {e}")
        return after + timedelta(hours=1)

    def _run_checker(self, checker: str, params: dict) -> bool:
        """Free, local-first condition checks. Never raises."""
        try:
            if checker == "file_exists":
                path = str(params.get("path") or "").strip()
                return bool(path) and os.path.exists(os.path.expandvars(path))

            if checker == "process_running":
                name = str(params.get("name") or "").strip().lower()
                if not name:
                    return False
                import psutil
                for proc in psutil.process_iter(["name"]):
                    try:
                        if name in (proc.info.get("name") or "").lower():
                            return True
                    except Exception:
                        continue
                return False

            if checker == "battery_below":
                import psutil
                batt = psutil.sensors_battery()
                if not batt or batt.power_plugged:
                    return False
                return batt.percent <= float(params.get("percent", 20))

            if checker == "time_window":
                now = datetime.now()
                fmt = "%H:%M"
                start = datetime.strptime(str(params.get("start") or "09:00"), fmt).time()
                end = datetime.strptime(str(params.get("end") or "17:00"), fmt).time()
                cur = now.time()
                if start <= end:
                    return start <= cur <= end
                return cur >= start or cur <= end  # overnight window

            if checker == "url_contains":
                return self._url_contains(
                    str(params.get("url") or ""), str(params.get("text") or ""))

            if checker in ("price_below", "price_above"):
                price = self._crypto_price(
                    str(params.get("symbol") or "BTC"),
                    str(params.get("currency") or "USD"))
                if price is None:
                    return False
                if checker == "price_below":
                    return price <= float(params.get("price", 0))
                return price >= float(params.get("price", 0))

        except Exception as e:
            log.warning(f"Condition checker '{checker}' errored: {e}")
        return False

    @staticmethod
    def _url_contains(url: str, text: str) -> bool:
        if not url or not text:
            return False
        import httpx
        resp = httpx.get(url, timeout=15.0, follow_redirects=True,
                         headers={"User-Agent": "Mozilla/5.0 (CantoWork)"})
        return text.lower() in resp.text.lower()

    @staticmethod
    def _crypto_price(symbol: str, currency: str) -> float | None:
        """Free spot price from Coinbase's public API — no key required."""
        import httpx
        try:
            resp = httpx.get(
                f"https://api.coinbase.com/v2/prices/{symbol.upper()}-{currency.upper()}/spot",
                timeout=10.0)
            return float(resp.json()["data"]["amount"])
        except Exception:
            return None

    # ── batched semantic conditions (one free Groq call, throttled) ──
    async def _semantic_batch(self):
        """Evaluate ALL pending natural-language conditions in ONE small
        Groq call, at most once per SEMANTIC_BATCH_GAP_MIN minutes."""
        pending = [c for c in self.list_active()
                   if c["trigger"].get("checker") == "semantic"
                   and c["id"] not in self._firing_ids]
        if not pending:
            return
        now = datetime.now()
        if now - self._last_semantic_check < timedelta(minutes=SEMANTIC_BATCH_GAP_MIN):
            return
        self._last_semantic_check = now
        if not getattr(config, "GROQ_API_KEY", ""):
            return

        lines = [f"{i + 1}. [id:{c['id'][:8]}] {c['trigger'].get('description', '')}"
                 for i, c in enumerate(pending)]
        recent = self._recent_episode_texts(8)
        prompt = (
            "You are CantoWork's condition evaluator. Current time: "
            f"{now.strftime('%Y-%m-%d %H:%M %A')}.\n"
            "Recent events:\n" + (("\n".join(f"- {r}" for r in recent) if recent else "- (none)") + "\n") +
            "\nOpen conditions:\n" + "\n".join(lines) +
            "\nWhich conditions are TRUE right now? Reply with JSON only: "
            '{"true_ids": ["<8-char id>", ...]} — empty list if none.'
        )
        try:
            raw = await asyncio.to_thread(self._groq_json, prompt)
            ids = set(str(i) for i in (raw.get("true_ids") or []))
        except Exception as e:
            log.warning(f"Semantic condition batch failed: {e}")
            return

        for c in pending:
            c["last_check"] = now.isoformat()
            if c["id"][:8] in ids:
                asyncio.create_task(self._fire(c))
        self._save()

    @staticmethod
    def _groq_json(prompt: str) -> dict:
        """Small, cheap Groq call returning parsed JSON (free tier)."""
        from groq import Groq
        client = Groq(api_key=config.GROQ_API_KEY)
        resp = client.chat.completions.create(
            model=getattr(config, "MEM0_LLM_MODEL", "openai/gpt-oss-20b"),
            messages=[{"role": "user", "content": prompt}],
            temperature=0.0,
            max_tokens=400,
            response_format={"type": "json_object"},
        )
        text = resp.choices[0].message.content or "{}"
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        return json.loads(m.group(0) if m else "{}")

    def _recent_episode_texts(self, count: int = 8) -> list[str]:
        try:
            path = self._episodic_path()
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8") as f:
                lines = [l for l in f.readlines() if l.strip()][-count:]
            out = []
            for l in lines:
                try:
                    ep = json.loads(l)
                    out.append(f"{str(ep.get('timestamp', ''))[:16]} "
                               f"{ep.get('type', '')}: {ep.get('description', '')}")
                except Exception:
                    continue
            return out
        except Exception:
            return []

    # ─────────────────────────────────────────────
    # Firing & delivery
    # ─────────────────────────────────────────────
    async def _fire(self, c: dict):
        cid = c["id"]
        if cid in self._firing_ids:
            return
        self._firing_ids.add(cid)
        try:
            now = datetime.now()
            log.info(f"Commitment triggered: {self.describe(c)}")

            if c.get("kind") == "task":
                output = await self._run_as_task(c)
                await self._deliver(c, output)
            else:
                await self._notify(c)

            c["last_fired"] = now.isoformat()
            c["run_count"] = int(c.get("run_count", 0)) + 1
            t = c["trigger"]

            if t.get("type") == "cron":
                t["next_run"] = self._next_cron_run(t, now).isoformat()
            elif t.get("type") == "condition":
                pass  # stays active; cooldown throttles re-fires
            else:
                c["status"] = "done" if not c.get("repeat") else "active"

            self._save()
            self._log("commitment_fired", self.describe(c))
        except Exception as e:
            log.error(f"Commitment fire failed for {cid}: {e}")
        finally:
            self._firing_ids.discard(cid)

    async def _notify(self, c: dict):
        """Simple notification: Windows toast + HUD broadcast."""
        message = c.get("action", "")
        try:
            import sys
            notify_script = os.path.join(config.REMINDER_SCRIPT_DIR, "_show_notification.py")
            if os.path.exists(notify_script):
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, notify_script, "CantoWork — Commitment", message,
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
        except Exception as e:
            log.warning(f"Commitment toast failed: {e}")
        await self._broadcast({"type": "reply",
                               "content": f"⏰ COMMITMENT DUE\n\n{message}"})

    async def _run_as_task(self, c: dict) -> str:
        """Execute the action through the brain, borrowing it the same way
        the cron manager does (history + model restored afterwards)."""
        query = (
            "COMMITMENT TRIGGERED — you previously promised the user you would "
            "do this when a specific time/condition was met. That moment is now. "
            "Do not ask questions; complete the work and report the outcome.\n"
            f"Triggered: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            f"INSTRUCTION:\n{c.get('action', '')}"
        )
        from core import sessions
        sess = sessions.ephemeral("commitment") if sessions.enabled() else None
        if sess is not None:       # its own session (core/sessions.py): doesn't wait for chat turns
            async with self._exec_lock:
                output = await sess.process(query, is_screen_share=False)
                return (output or "").strip() or "Commitment ran but produced no output."
        from core.turn_gate import gate as _brain_gate
        async with self._exec_lock, _brain_gate.using("commitment"):
            brain = self.orchestrator.brain
            saved_history = list(getattr(brain, "conversation_history", []))
            saved_model = getattr(brain, "model", None)
            try:
                output = await self.orchestrator._process_message(
                    query, is_screen_share=False)
                return (output or "").strip() or "Commitment ran but produced no output."
            finally:
                try:
                    brain.conversation_history = saved_history
                    if saved_model and getattr(brain, "model", None) != saved_model:
                        brain.set_model(saved_model)
                except Exception as e:
                    log.warning(f"Could not restore brain state after commitment: {e}")

    async def _deliver(self, c: dict, output: str):
        header = f"⏰ COMMITMENT · {c.get('action', '')[:80]}"
        await self._broadcast({"type": "reply", "content": f"{header}\n\n{output[:3000]}"})
        try:
            import sys
            notify_script = os.path.join(config.REMINDER_SCRIPT_DIR, "_show_notification.py")
            if os.path.exists(notify_script):
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, notify_script, "CantoWork — Commitment done",
                    c.get("action", "")[:200],
                    stdout=asyncio.subprocess.DEVNULL,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                await proc.wait()
        except Exception:
            pass

    @staticmethod
    async def _broadcast(payload: dict):
        try:
            from core.web_server import broadcast_chat
            await broadcast_chat(payload)
        except Exception:
            pass

    def _log(self, event: str, description: str):
        """Mirror lifecycle events into episodic memory (which itself
        mirrors into Mem0), so CantoWork remembers making/keeping promises."""
        try:
            manager = getattr(self.orchestrator.brain.memory, "manager", None)
            if manager:
                manager.log_episode(event, description)
        except Exception:
            pass

    # ─────────────────────────────────────────────
    # Safety-net heartbeat (the cheap cron idea)
    # ─────────────────────────────────────────────
    async def _heartbeat(self):
        """Scan NEW episodic memories for implicit commitments the brain
        did not capture explicitly. Keyword prefilter keeps this to at most
        one small free Groq call per 30 minutes — and only when warranted."""
        try:
            path = self._episodic_path()
            if not os.path.exists(path):
                return
            with open(path, "r", encoding="utf-8") as f:
                lines = [l for l in f.readlines() if l.strip()]
            new_lines = lines[self._heartbeat_cursor:]
            self._heartbeat_cursor = len(lines)
            if not new_lines or not getattr(config, "GROQ_API_KEY", ""):
                return

            candidates = []
            for l in new_lines:
                try:
                    ep = json.loads(l)
                except Exception:
                    continue
                text = str(ep.get("description", ""))
                low = text.lower()
                if any(k in low for k in _HEARTBEAT_KEYWORDS):
                    candidates.append(f"{str(ep.get('timestamp', ''))[:16]} {text}")
            if not candidates:
                return

            # Never re-create something we already track.
            existing = "; ".join(self.describe(c) for c in self.list_active()) or "(none)"
            prompt = (
                "You are CantoWork's subconscious. Current time: "
                f"{datetime.now().strftime('%Y-%m-%d %H:%M %A')}.\n"
                f"Already scheduled commitments: {existing}\n\n"
                "Recent memories:\n" + "\n".join(f"- {c}" for c in candidates[-12:]) +
                "\n\nExtract any NEW future obligation the user must not forget "
                "(a specific time, or a condition to watch). Skip anything vague "
                "or already scheduled. Reply JSON only: "
                '{"commitments": [{"action": "...", "trigger_type": "time|condition", '
                '"at": "YYYY-MM-DDTHH:MM (time only)", '
                '"condition": "plain-English condition (condition only)"}]} '
                '— empty list if none.'
            )
            try:
                parsed = await asyncio.to_thread(self._groq_json, prompt)
            except Exception as e:
                log.warning(f"Commitment heartbeat classification failed: {e}")
                return

            created = 0
            for item in parsed.get("commitments") or []:
                try:
                    ttype = str(item.get("trigger_type") or "").lower()
                    spec = {"action": str(item.get("action") or ""), "kind": "notify"}
                    if ttype == "time" and item.get("at"):
                        spec["trigger_type"] = "time"
                        spec["at"] = item["at"]
                        spec["_allow_past"] = False
                    elif ttype == "condition" and item.get("condition"):
                        spec["trigger_type"] = "condition"
                        spec["trigger"] = {"type": "condition", "checker": "semantic",
                                           "description": item["condition"]}
                    else:
                        continue
                    self.create(spec)
                    created += 1
                except Exception as e:
                    log.warning(f"Heartbeat could not create commitment: {e}")
            if created:
                log.info(f"Commitment heartbeat recovered {created} implicit obligation(s).")

            # Semantic conditions may exist now — give them a cheap check soon.
            await self._semantic_batch()
        except Exception as e:
            log.error(f"Commitment heartbeat error: {e}")

    # ─────────────────────────────────────────────
    # Public views (HUD / brain tool)
    # ─────────────────────────────────────────────
    def list_view(self) -> list[dict]:
        out = []
        for c in self.commitments:
            if c.get("status") not in ("active", "done"):
                continue
            t = c["trigger"]
            if t.get("type") == "time":
                trigger_txt = f"at {t.get('at', '')}"
            elif t.get("type") == "cron":
                trigger_txt = f"every {t.get('frequency')} at {t.get('at')}"
            else:
                trigger_txt = f"when: {t.get('description') or t.get('checker')}"
            out.append({
                "id": c["id"],
                "action": c.get("action", ""),
                "trigger": trigger_txt,
                "kind": c.get("kind"),
                "status": c.get("status"),
                "run_count": c.get("run_count", 0),
            })
        return out
