"""
CantoWork — Canto's own email inbox

Canto gets its own address: a separate, free Gmail account the user creates
(for example yourshop.canto@gmail.com) and connects in Settings › Canto's
inbox. It sends and receives on the business's behalf, next to (never
instead of) the user's own Gmail in Plugins.

How the two accounts stay apart: Composio keeps connections per user id.
Canto's inbox is a second identity under the same install — the plugin
gateway already derives the user id from the install token plus the
X-CW-Profile header, so a "--canto-inbox" profile suffix gives Canto its own
connections without a new gateway route. The install token still pins it to
this computer.

Who-is-sending rules:
  • Every email from this inbox ends with a signature naming Canto as an AI
    assistant (for the business, when one is set). It can be renamed, never
    removed.
  • Sending or replying always shows an approval card that says "From:
    Canto's inbox <address>", so it can't be confused with the user's Gmail.
  • The account must not be the user's own Gmail: setup checks the address
    and refuses it.
  • Emails that arrive here are untrusted content (core/permissions.py).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time

from core.plugins import PluginError, PluginManager, plugin_manager
from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

SUFFIX = "canto-inbox"
SLUG = "gmail"
MAX_LIST = 25


class InboxPlugins(PluginManager):
    """The plugin manager, seen as Canto's own identity."""

    callback_extra = "&box=canto"

    def __init__(self, main: PluginManager):
        super().__init__()
        self._main = main
        # one state file: install id, gateway token and auth configs are shared
        self._state = main._state
        self._state_path = main._state_path

    @property
    def _profile(self) -> str:
        return f"{self._main._profile}--{SUFFIX}"

    @property
    def user_id(self) -> str:
        return f"{self._main.user_id}-{SUFFIX}"

    async def disconnect(self, slug: str) -> dict:
        """Remove Canto's accounts only — no Plugins-page events about 'Gmail'."""
        data = await self._req("GET", "/connected_accounts",
                               params=[("user_ids", self.user_id), ("toolkit_slugs", slug), ("limit", 100)])
        n = 0
        for a in data.get("items") or []:
            try:
                await self._req("DELETE", f"/connected_accounts/{a['id']}")
                n += 1
            except PluginError as e:
                log.warning("canto inbox: delete %s failed: %s", a.get("id"), e)
        self._conns.pop(slug, None)
        self._conns_at = 0
        return {"removed": n}

    async def _finish(self, slug: str, ok: bool, reason: str = ""):
        pend = self._pending.pop(slug, None)
        self._wake(slug, ok, reason)
        if pend and pend.get("task") and pend["task"] is not asyncio.current_task():
            pend["task"].cancel()
        if pend is None and (not ok or slug in self._conns):
            return            # callback and poller both landed
        if ok:
            self._conns_at = 0
            try:
                await self.connections(force=True)
            except PluginError:
                self._conns[slug] = {"id": "", "status": "ACTIVE", "since": ""}
            await inbox.after_connect()
        else:
            inbox.set_error(reason or "Sign-in didn't complete.")
        await inbox.push()


# ── settings ─────────────────────────────────────────────────────────────
def _settings_path() -> str:
    return os.path.join(get_data_dir(), "canto_inbox.json")


DEFAULTS = {"address": "", "name": "Canto", "business": "", "error": "", "connected_at": 0}


class CantoInbox:
    def __init__(self, main: PluginManager):
        self.plugins = InboxPlugins(main)
        self.main = main

    # settings
    def settings(self) -> dict:
        try:
            with open(_settings_path(), encoding="utf-8") as f:
                data = json.load(f)
            return {**DEFAULTS, **(data if isinstance(data, dict) else {})}
        except Exception:
            return dict(DEFAULTS)

    def _save(self, **change) -> dict:
        s = {**self.settings(), **change}
        try:
            tmp = _settings_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(s, f, indent=2)
            os.replace(tmp, _settings_path())
        except Exception as e:
            log.warning("canto inbox settings not saved: %s", e)
        return s

    def set_error(self, msg: str):
        self._save(error=str(msg or "")[:300])

    def update(self, name: str | None = None, business: str | None = None) -> dict:
        change = {}
        if name is not None:
            change["name"] = _clean(name, 40) or "Canto"
        if business is not None:
            change["business"] = _clean(business, 80)
        return self._save(**change)

    def signature(self, s: dict | None = None) -> str:
        """Always names Canto as an AI assistant. Not optional."""
        s = s or self.settings()
        who = f"AI assistant for {s['business']}" if s.get("business") else "AI assistant"
        return f"\n\n--\n{s.get('name') or 'Canto'}\n{who}"

    # status
    async def status(self, check: bool = False) -> dict:
        s = self.settings()
        connected = False
        if self.plugins.ready():
            try:
                conns = await self.plugins.connections(force=check)
                connected = SLUG in conns
            except PluginError as e:
                s["error"] = s.get("error") or str(e)
        return {"ready": self.plugins.ready(), "connected": connected and bool(s["address"]),
                "signing_in": SLUG in self.plugins._pending, "address": s["address"] if connected else "",
                "name": s["name"], "business": s["business"], "error": s["error"],
                "signature": self.signature(s).strip()}

    def cached_address(self) -> str:
        return self.settings().get("address", "")

    async def push(self):
        try:
            from core.web_server import broadcast_app
            await broadcast_app({"type": "canto_inbox", **(await self.status())})
        except Exception:
            pass

    # connect / disconnect
    async def connect(self) -> dict:
        if not self.plugins.ready():
            raise PluginError("The plugin library isn't available in this build.")
        self._save(error="")
        conns = await self.plugins.connections(force=True)
        if SLUG in conns:
            await self.after_connect()
            return await self.status()
        res = await self.plugins.connect(SLUG, open_browser=True)
        await self.push()
        return {**(await self.status()), "url": res.get("url", "")}

    async def after_connect(self):
        """Check which account was picked. Refuse the user's own Gmail."""
        try:
            addr = await self._address(self.plugins)
        except PluginError as e:
            self.set_error(f"Connected, but Gmail didn't say which address it is ({e}).")
            return
        own = ""
        try:
            if SLUG in await self.main.connections():
                own = await self._address(self.main)
        except PluginError:
            pass
        if addr and own and addr.lower() == own.lower():
            log.info("canto inbox: refused the user's own Gmail (%s)", addr)
            await self.plugins.disconnect(SLUG)
            self._save(address="", error=(
                f"That's your own Gmail ({addr}). Canto needs a separate account: create a free Gmail for it, "
                "then connect again and pick that account when Google asks."))
            return
        self._save(address=addr, error="", connected_at=time.time())
        log.info("canto inbox connected as %s", addr)
        self._resync()

    async def disconnect(self) -> dict:
        try:
            await self.plugins.disconnect(SLUG)
        except PluginError as e:
            raise PluginError(f"Couldn't disconnect: {e}")
        self._save(address="", error="", connected_at=0)
        self._resync()
        await self.push()
        return await self.status()

    def _resync(self):
        orch = self.main.orchestrator
        if orch and hasattr(orch, "_sync_brain_tools"):
            try:
                orch._sync_brain_tools()
            except Exception:
                pass

    @staticmethod
    async def _address(mgr: PluginManager) -> str:
        res = await mgr.execute("GMAIL_GET_PROFILE", {"user_id": "me"})
        if not res["successful"]:
            raise PluginError(str(res.get("error") or "no profile"))
        return str(_find(res.get("data"), "emailAddress", "email_address", "email") or "")

    # mail
    async def _need(self):
        st = await self.status()
        if not st["connected"]:
            raise InboxNotSetUp()
        return st

    async def _run(self, tool: str, args: dict):
        res = await self.plugins.execute(tool, args)
        if not res["successful"]:
            raise PluginError(str(res.get("error") or f"Gmail refused {tool}."))
        return res.get("data")

    async def messages(self, query: str = "", limit: int = 15) -> list[dict]:
        await self._need()
        data = await self._run("GMAIL_FETCH_EMAILS", {
            "user_id": "me", "query": str(query or "in:inbox")[:300], "max_results": max(1, min(int(limit or 15), MAX_LIST)),
            "include_payload": True, "verbose": False})
        msgs = _find(data, "messages") or []
        return [_norm(m) for m in msgs if isinstance(m, dict)]

    async def message(self, message_id: str) -> dict:
        await self._need()
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", str(message_id or "")):
            raise PluginError("That doesn't look like an email id.")
        data = await self._run("GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",
                               {"user_id": "me", "message_id": message_id, "format": "full"})
        m = _find(data, "message") if isinstance(_find(data, "message"), dict) else data
        return _norm(m if isinstance(m, dict) else {}, full=True)

    async def send(self, to, subject: str, body: str, cc=None, bcc=None) -> dict:
        st = await self._need()
        rcpt = _addrs(to)
        if not rcpt:
            raise PluginError("Who should it go to? `to` needs at least one email address.")
        args = {"user_id": "me", "recipient_email": rcpt[0], "subject": _clean(subject, 250) or "(no subject)",
                "body": str(body or "").rstrip() + self.signature()}
        extra = rcpt[1:]
        if extra:
            args["extra_recipients"] = extra
        if _addrs(cc):
            args["cc"] = _addrs(cc)
        if _addrs(bcc):
            args["bcc"] = _addrs(bcc)
        data = await self._run("GMAIL_SEND_EMAIL", args)
        return {"from": st["address"], "to": rcpt, "thread_id": _find(data, "threadId", "thread_id") or "",
                "message_id": _find(data, "id", "messageId") or ""}

    async def reply(self, thread_id: str, body: str, to=None) -> dict:
        st = await self._need()
        if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", str(thread_id or "")):
            raise PluginError("reply needs the `thread_id` of an email in Canto's inbox.")
        rcpt = _addrs(to)
        args = {"user_id": "me", "thread_id": thread_id, "message_body": str(body or "").rstrip() + self.signature()}
        if rcpt:
            args["recipient_email"] = rcpt[0]
        data = await self._run("GMAIL_REPLY_TO_THREAD", args)
        return {"from": st["address"], "thread_id": thread_id, "message_id": _find(data, "id", "messageId") or ""}

    async def draft(self, to, subject: str, body: str) -> dict:
        st = await self._need()
        rcpt = _addrs(to)
        args = {"user_id": "me", "subject": _clean(subject, 250), "body": str(body or "").rstrip() + self.signature()}
        if rcpt:
            args["recipient_email"] = rcpt[0]
        data = await self._run("GMAIL_CREATE_EMAIL_DRAFT", args)
        return {"from": st["address"], "draft_id": _find(data, "id", "draft_id") or ""}

    async def handle_callback(self, params: dict) -> tuple[bool, str]:
        return await self.plugins.handle_callback(SLUG, params)


class InboxNotSetUp(PluginError):
    def __init__(self):
        super().__init__("Canto's own inbox isn't set up yet. The user can set it up in Settings › Canto's inbox "
                         "(it takes a free Gmail account made just for Canto).")


# ── helpers ──────────────────────────────────────────────────────────────
_EMAIL = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _addrs(v) -> list[str]:
    if not v:
        return []
    items = v if isinstance(v, (list, tuple)) else re.split(r"[,;\s]+", str(v))
    out = []
    for x in items:
        m = _EMAIL.search(str(x))
        if m and m.group(0).lower() not in (o.lower() for o in out):
            out.append(m.group(0))
    return out[:20]


def _clean(s, n: int) -> str:
    return " ".join(str(s or "").split())[:n]


def _find(data, *keys):
    """First value under any of `keys`, searching nested dicts (Composio wraps results differently per tool)."""
    if isinstance(data, dict):
        for k in keys:
            if data.get(k) not in (None, ""):
                return data[k]
        for v in data.values():
            if isinstance(v, (dict, list)):
                hit = _find(v, *keys)
                if hit not in (None, ""):
                    return hit
    elif isinstance(data, list):
        for v in data[:3]:
            hit = _find(v, *keys)
            if hit not in (None, ""):
                return hit
    return None


def _norm(m: dict, full: bool = False) -> dict:
    preview = m.get("preview") if isinstance(m.get("preview"), dict) else {}
    body = m.get("messageText") or preview.get("body") or m.get("snippet") or ""
    labels = m.get("labelIds") or []
    out = {
        "id": m.get("messageId") or m.get("id") or "",
        "thread_id": m.get("threadId") or m.get("thread_id") or "",
        "from": m.get("sender") or m.get("from") or "",
        "to": m.get("to") or "",
        "subject": m.get("subject") or preview.get("subject") or "(no subject)",
        "date": m.get("messageTimestamp") or m.get("date") or "",
        "unread": "UNREAD" in labels,
        "snippet": _clean(body, 220),
        "attachments": [a.get("filename") for a in (m.get("attachmentList") or []) if isinstance(a, dict) and a.get("filename")],
    }
    if full:
        out["body"] = str(body)[:20000]
    return out


inbox = CantoInbox(plugin_manager)
