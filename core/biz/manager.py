"""
Business Builder — the manager: every business, its live subscribers, and the
event bus the workspace replays.

Event contract (one shape for every app, see reports/Business Builder v2 plan.md §4):
  { seq, ts, biz, actor: "canto" | "worker:<id>" | "owner",
    app, action, phase: start | progress | done | error,
    target: "<app>.<action>", label, payload, task }

The backend never waits for the UI: events are stored, then pushed to every
open Business Builder page. A page that opens later loads state, not history.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Callable

from utils.logger import get_logger

from . import store as st

log = get_logger(__name__)

EMPLOYEE_NAME = "Canto"

# Approval categories → default mode. "owner" categories can never be switched
# to on_his_own: money, accounts, deleting things.
DEFAULT_POLICY = {
    "mode": "ask_first",                 # ask_first | on_his_own
    "email_new": "ask_first",
    "reply": "ask_first",
    "followup": "ask_first",
    "social_post": "ask_first",
    "site_publish": "ask_first",
}
OWNER_ONLY = ("spend", "ad_launch", "payments", "account_create", "delete")

DEFAULT_SETTINGS = {
    "work_hours": {"on": False, "start": "09:00", "end": "18:00", "days": [0, 1, 2, 3, 4]},
    "spend_cap": None,                   # optional model-spend cap per shift (user's own providers)
    "max_workers": 3,
    "daily_new_emails": 20,
    "notify": {"desktop": True, "connector": ""},
}

MODES = {"idea": "I have an idea", "website": "I have a website", "surprise": "Surprise me"}


class BizManager:
    def __init__(self):
        self.orchestrator = None
        self._stores: dict[str, st.BizStore] = {}
        self._subs: dict[str, set[Callable[[str], None]]] = {}
        self._push_due: set[str] = set()
        self._emps: dict = {}
        self._resumed = False

    # ── wiring ──────────────────────────────────────────────────────────────
    def attach(self, orchestrator):
        """Called by the web server once the orchestrator exists: give Canto the
        app's skills and resume every shift that was running."""
        self.orchestrator = orchestrator
        try:
            loop = asyncio.get_running_loop()
            loop.call_soon(self.ensure_running)
        except RuntimeError:
            pass        # no loop yet — the first request resumes them

    def employee(self, biz_id: str):
        from .employee import Employee
        if biz_id not in self._emps:
            if not self.store(biz_id):
                return None
            self._emps[biz_id] = Employee(biz_id)
        return self._emps[biz_id]

    def ensure_running(self):
        """Resume shifts after a restart (idempotent)."""
        if self._resumed:
            return
        self._resumed = True
        try:                                   # know the owner's connected apps before anything checks them
            from . import services as _svc
            asyncio.get_running_loop().create_task(_svc.ensure_fresh())
        except Exception:
            pass
        try:
            from . import mail as _mail
            _mail.start_ticker(self)          # scheduled sends + follow-ups, every minute
        except Exception as e:
            log.warning("[BIZ] mail ticker didn't start: %s", e)
        for bid in st.list_ids():
            try:
                emp = self.employee(bid)
                emp.recover()
                b = self.store(bid).business()
                if (b.get("shift") or {}).get("status") in ("working", "waiting", "resting"):
                    asyncio.get_running_loop().create_task(emp.start())
                elif b.get("stage") == "onboarding" and not (b.get("plan") or {}).get("ready"):
                    self.start_onboarding(bid)
            except Exception as e:
                log.warning("[BIZ] couldn't resume %s: %s", bid, e)

    def start_onboarding(self, biz_id: str):
        emp = self.employee(biz_id)

        async def go():
            try:
                await emp.onboard()
            except Exception as e:
                log.exception("[BIZ] onboarding failed")
                s = self.store(biz_id)
                plan = s.business().get("plan") or {}
                plan["error"] = str(e)[:300]
                s.patch_business(plan=plan)
                emp.say(f"I couldn't finish researching the plan: {str(e)[:200]}. Check Settings › Providers and press Retry.")
            self.touch(biz_id)
        asyncio.get_running_loop().create_task(go())

    def store(self, biz_id: str) -> st.BizStore | None:
        if biz_id in self._stores:
            return self._stores[biz_id]
        if biz_id not in st.list_ids():
            return None
        s = st.BizStore(biz_id)
        self._stores[biz_id] = s
        return s

    # ── live updates ────────────────────────────────────────────────────────
    def subscribe(self, biz_id: str, send: Callable[[str], None]):
        self._subs.setdefault(biz_id, set()).add(send)

    def unsubscribe(self, biz_id: str, send: Callable[[str], None]):
        self._subs.get(biz_id, set()).discard(send)

    def broadcast(self, biz_id: str, msg: dict):
        data = json.dumps(msg, default=str, ensure_ascii=False)
        for send in list(self._subs.get(biz_id, ())):
            try:
                send(data)
            except Exception:
                self.unsubscribe(biz_id, send)

    def emit(self, biz_id: str, app: str, action: str, phase: str = "done", label: str = "",
             payload: dict | None = None, actor: str = "canto", task: str | None = None,
             target: str = "") -> dict:
        """Record an app event and push it to open pages."""
        s = self.store(biz_id)
        if not s:
            return {}
        ev = {"ts": st.now(), "actor": actor, "app": app, "action": action, "phase": phase,
              "target": target or f"{app}.{action}", "label": label, "payload": payload or {}, "task": task}
        ev["seq"] = s.add_event(ev)
        ev["biz"] = biz_id
        self.broadcast(biz_id, {"kind": "event", "event": ev})
        return ev

    def push_state(self, biz_id: str):
        state = self.state(biz_id)
        if state:
            self.broadcast(biz_id, {"kind": "state", "state": state})

    # ── businesses ──────────────────────────────────────────────────────────
    def overview(self) -> list[dict]:
        out = []
        for bid in st.list_ids():
            s = self.store(bid)
            b = s.business() if s else {}
            if not b:
                continue
            pend = s.one("SELECT COUNT(*) AS n FROM approvals WHERE status='pending'") or {"n": 0}
            out.append({"id": bid, "name": b.get("name") or "New business", "tagline": b.get("tagline") or "",
                        "logo": (b.get("profile") or {}).get("logo") or "",
                        "stage": b.get("stage"), "mode": b.get("mode"),
                        "shift": (b.get("shift") or {}).get("status", "idle"),
                        "pending": pend["n"], "updated": b.get("updated") or b.get("created")})
        out.sort(key=lambda x: x.get("updated") or 0, reverse=True)
        return out

    def create(self, mode: str, text: str = "", constraints: dict | None = None) -> dict:
        if mode not in MODES:
            raise ValueError("mode must be idea, website or surprise")
        text = (text or "").strip()
        if mode == "idea" and len(text) < 8:
            raise ValueError("Tell Canto a little more about the idea.")
        if mode == "website" and "." not in text:
            raise ValueError("Enter the website's address, like example.com.")
        bid = st.new_id("b_")
        s = st.BizStore(bid)
        self._stores[bid] = s
        s.insert("business", {
            "id": bid, "name": "", "tagline": "", "mode": mode, "source": text,
            "stage": "onboarding",
            "profile": {"constraints": constraints or {}},
            "plan": {}, "policy": dict(DEFAULT_POLICY), "settings": json.loads(json.dumps(DEFAULT_SETTINGS)),
            "shift": {"status": "idle"}, "updated": st.now(),
        })
        self.emit(bid, "system", "created", label=f"Started from “{MODES[mode]}”",
                  payload={"mode": mode, "source": text}, actor="owner")
        try:
            self.start_onboarding(bid)
        except RuntimeError:
            pass
        return self.state(bid)

    def delete(self, biz_id: str) -> bool:
        emp = self._emps.pop(biz_id, None)
        if emp and emp._loop and not emp._loop.done():
            emp._loop.cancel()
        s = self._stores.pop(biz_id, None)
        if s:
            s.close()
        if biz_id not in st.list_ids():
            return False
        st.remove(biz_id)
        self._subs.pop(biz_id, None)
        return True

    _conn_refresh_at = 0.0

    def _refresh_connections_soon(self, biz_id: str):
        if time.time() - BizManager._conn_refresh_at < 60:
            return
        BizManager._conn_refresh_at = time.time()

        async def go():
            from . import services
            before = self.connections()
            await services.refresh_connections()
            if self.connections() != before:
                self.push_state(biz_id)
        try:
            asyncio.get_running_loop().create_task(go())
        except RuntimeError:
            pass

    def state(self, biz_id: str) -> dict | None:
        """Everything a Business Builder page needs to draw itself."""
        from . import mail as _mail
        self._refresh_connections_soon(biz_id)
        s = self.store(biz_id)
        if not s:
            return None
        b = s.business()
        vers = s.q("SELECT * FROM site_versions ORDER BY n DESC LIMIT 30")
        for v in vers:
            v["url"] = self.file_url(biz_id, v.get("path") or "")
        live = next((v.get("url") for v in vers if v.get("published") and v.get("url", "").startswith("http")), None)
        assets = s.q("SELECT * FROM assets ORDER BY created DESC LIMIT 80")
        for a in assets:
            m = a.get("meta") or {}
            if a.get("path") and not m.get("url"):
                m["url"] = self.file_url(biz_id, a["path"])
            if m.get("history"):              # the page only needs who/when; restore fetches the text
                m = {**m, "history": [{"ts": h.get("ts"), "by": h.get("by"), "title": h.get("title")} for h in m["history"]]}
            a["meta"] = m
        site_meta = (b.get("profile") or {}).get("site") or {}
        return {
            "business": b,
            "employee": {"name": EMPLOYEE_NAME},
            "goals": s.q("SELECT * FROM goals WHERE status='active' ORDER BY created"),
            "suggestions": s.q("SELECT * FROM suggestions WHERE state IN ('queued','shown') ORDER BY rank DESC LIMIT 6"),
            "tasks": s.q("SELECT id,title,why,app,status,origin,worker,result,created,started,finished "
                         "FROM tasks ORDER BY created DESC LIMIT 60"),
            "workers": s.q("SELECT * FROM workers ORDER BY created DESC LIMIT 30"),
            "approvals": s.q("SELECT * FROM approvals WHERE status IN ('pending','saved') ORDER BY created"),
            "assets": assets,
            "posts": s.q("SELECT * FROM posts ORDER BY created DESC LIMIT 40"),
            "campaigns": s.q("SELECT * FROM campaigns ORDER BY created DESC LIMIT 20"),
            "schedule": s.q("SELECT * FROM schedule_items ORDER BY at LIMIT 200"),
            "mail_cfg": {**_mail.settings(s), "sent_today": _mail.sent_today(s)},
            "events": s.events(limit=120),
            "research": s.all("research", 30),
            "pages": s.all("pages", 20),
            "products": s.all("products", 20),
            "leads": s.all("leads", 300),
            "mail": s.all("mail", 200),
            "conversations": s.all("conversations", 60),
            "chat": s.all("chat", 80, newest_first=False)[-80:],
            "shifts": s.all("shifts", 20),
            "site": {"versions": vers, "live_url": site_meta.get("live_url") or live,
                     "building": bool(site_meta.get("building"))},
            "revenue": (b.get("profile") or {}).get("revenue") or {},
            "visitors": (b.get("profile") or {}).get("visitors") or {},
            "connections": self.connections(),
            "owner_only": list(OWNER_ONLY),
        }

    @staticmethod
    def file_url(biz_id: str, rel: str) -> str:
        if not rel:
            return ""
        if rel.startswith("http"):
            return rel
        return f"/api/biz/{biz_id}/file/{rel.replace(os.sep, '/')}"

    def touch(self, biz_id: str, delay: float = 0.2):
        """Push fresh state to open pages soon (coalesces bursts of changes)."""
        if biz_id in self._push_due:
            return
        self._push_due.add(biz_id)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._push_due.discard(biz_id)
            return

        def go():
            self._push_due.discard(biz_id)
            self.push_state(biz_id)
        loop.call_later(delay, go)

    # ── connected apps (through Plugins) ─────────────────────────────────────
    @staticmethod
    def connections() -> dict:
        try:
            from core.plugins import plugin_manager
            have = set(plugin_manager.connected_cached())
        except Exception:
            have = set()
        apps = ["gmail", "outlook", "vercel", "instagram", "facebook", "linkedin", "twitter",
                "tiktok", "youtube", "metaads", "googleads", "stripe"]
        return {a: (a in have) for a in apps}


manager = BizManager()
