"""
CantoWork Agent — Slack bridge (slack_sdk, Socket Mode)

Socket Mode keeps a websocket open from this computer to Slack, so the bot
works without a public web address. It needs two tokens from the user's own
Slack app: the bot token (xoxb-…) and an app-level token (xapp-…) with the
connections:write scope. The Connectors panel shows a ready-made app manifest
so setup is "create app from manifest → install → copy two tokens".

What it answers: direct messages to the bot, and @mentions in channels
(replied to in a thread) — only from people the owner allowed in the
Connectors panel. Everyone else is ignored: nothing saved, run or sent back.

Approval / question cards from a Slack turn are posted to Slack with buttons.
A button only counts when it is pressed by the person who started that turn
(they are on the allowed list), it is tied to that exact card, and only while
the card is still waiting. Anyone else pressing it gets a private "not yours".
"""

from __future__ import annotations

import asyncio
import os
import re
import time

from core.engine import trust
from utils.logger import get_logger

log = get_logger(__name__)

_MAX_LEN = 3900          # Slack truncates very long texts; stay well under
_MAX_FILE = 100 * 1024 * 1024
_WORKING_EMOJI = "eyes"

# Pasted into api.slack.com/apps → Create New App → From an app manifest.
MANIFEST = """display_information:
  name: CantoWork
  description: Your CantoWork assistant in Slack
  background_color: "#1b1f2a"
features:
  app_home:
    home_tab_enabled: false
    messages_tab_enabled: true
    messages_tab_read_only_enabled: false
  bot_user:
    display_name: CantoWork
    always_online: true
oauth_config:
  scopes:
    bot:
      - app_mentions:read
      - chat:write
      - im:history
      - im:read
      - im:write
      - files:read
      - files:write
      - reactions:write
      - users:read
settings:
  event_subscriptions:
    bot_events:
      - app_mention
      - message.im
  interactivity:
    is_enabled: true
  org_deploy_enabled: false
  socket_mode_enabled: true
  token_rotation_enabled: false
"""


def to_mrkdwn(text: str) -> str:
    """Markdown from the agent → Slack's mrkdwn."""
    s = str(text or "")
    code: list[str] = []

    def keep(m):
        code.append(m.group(0))
        return f"\x00{len(code) - 1}\x00"

    s = re.sub(r"```.*?```", keep, s, flags=re.S)
    s = re.sub(r"`[^`\n]+`", keep, s)
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    s = re.sub(r"!?\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"<\2|\1>", s)          # links
    s = re.sub(r"^#{1,6}\s+(.+?)\s*#*$", r"*\1*", s, flags=re.M)                   # headings
    s = re.sub(r"\*\*(.+?)\*\*", r"*\1*", s)                                       # bold
    s = re.sub(r"__(.+?)__", r"*\1*", s)
    s = re.sub(r"~~(.+?)~~", r"~\1~", s)                                           # strike
    s = re.sub(r"^(\s*)[-*]\s+", r"\1• ", s, flags=re.M)                           # bullets
    return re.sub(r"\x00(\d+)\x00", lambda m: code[int(m.group(1))], s)


def chunks(text: str, size: int = _MAX_LEN) -> list[str]:
    """Split on paragraph / line breaks where possible."""
    text = text or ""
    out = []
    while len(text) > size:
        cut = text.rfind("\n\n", 0, size)
        if cut < size // 2:
            cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    if text.strip() or not out:
        out.append(text)
    return out


class SlackIntegration:
    """Slack integration for CantoWork using Socket Mode."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.client = None            # SocketModeClient
        self.web = None               # AsyncWebClient
        self.is_running = False
        self.bot_user_id = ""
        self.team = ""
        self._tasks: set[asyncio.Task] = set()
        self._names: dict[str, str] = {}
        # (chat_id, step_id) -> {"user", "channel", "ts", "thread_ts", "step"}
        self._cards: dict[tuple[str, str], dict] = {}
        self._seen: dict[str, float] = {}       # event ids already handled (Slack retries)

    # ── state / settings ─────────────────────────────────────────────────
    @property
    def _mgr(self):
        return getattr(self.orchestrator, "connectors", None)

    def _report(self, **kwargs):
        if self._mgr:
            self._mgr.report("slack", **kwargs)

    @property
    def token(self) -> str:
        if self._mgr:
            return self._mgr.token("slack")
        import config
        return (getattr(config, "SLACK_TOKEN", "") or "").strip()

    @property
    def app_token(self) -> str:
        if self._mgr:
            return self._mgr.token2("slack")
        import config
        return (getattr(config, "SLACK_APP_TOKEN", "") or "").strip()

    def cards_enabled(self) -> bool:
        return bool(self._mgr.get("slack", "cards", True)) if self._mgr else True

    async def _name(self, user_id: str) -> str:
        if user_id in self._names:
            return self._names[user_id]
        name = user_id
        try:
            r = await self.web.users_info(user=user_id)
            u = r.get("user") or {}
            prof = u.get("profile") or {}
            name = prof.get("display_name") or u.get("real_name") or u.get("name") or user_id
        except Exception:
            pass
        self._names[user_id] = name
        return name

    # ── incoming ─────────────────────────────────────────────────────────
    async def _on_request(self, client, req):
        from slack_sdk.socket_mode.response import SocketModeResponse
        try:
            await client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        except Exception as e:
            log.warning("Slack ack failed: %s", e)
        try:
            if req.type == "events_api":
                await self._on_event(req.payload or {})
            elif req.type == "interactive":
                await self._on_interactive(req.payload or {})
        except Exception as e:
            log.error("Slack handler error: %s", e, exc_info=True)

    def _first_time(self, key: str) -> bool:
        now = time.time()
        for k in [k for k, t in self._seen.items() if now - t > 600]:
            self._seen.pop(k, None)
        if not key or key in self._seen:
            return not key
        self._seen[key] = now
        return True

    async def _on_event(self, payload: dict):
        ev = payload.get("event") or {}
        etype = ev.get("type")
        if etype not in ("message", "app_mention"):
            return
        if ev.get("bot_id") or ev.get("user") in ("", None, self.bot_user_id):
            return
        if ev.get("subtype") not in (None, "file_share", "thread_broadcast"):
            return           # edits, deletes, joins…
        is_dm = ev.get("channel_type") == "im"
        if etype == "message" and not is_dm:
            return           # channel messages only via @mention (app_mention)
        if not self._first_time(payload.get("event_id") or f"{ev.get('channel')}:{ev.get('ts')}"):
            return

        user = ev["user"]
        mgr = self._mgr
        if not mgr or not mgr.sender_allowed("slack", user):
            if mgr:
                mgr.note_blocked("slack", user, await self._name(user))
            return

        text = ev.get("text") or ""
        if self.bot_user_id:
            text = text.replace(f"<@{self.bot_user_id}>", "")
        text = _from_mrkdwn(text).strip()
        files = [f for f in (ev.get("files") or []) if isinstance(f, dict)]
        if not text and not files:
            text = "Hello"          # a bare @mention is still a greeting

        who = await self._name(user)
        log.info("Slack ← %s: %s", who, text[:60])
        self._report(detail=f"Handling message from {who}…")
        task = asyncio.create_task(self._run_turn(ev, user, who, text, files, is_dm))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _download(self, f: dict) -> dict | None:
        from core import attachments as _att
        url = f.get("url_private_download") or f.get("url_private")
        if not url or (f.get("size") or 0) > _MAX_FILE:
            return None
        try:
            import aiohttp
            async with aiohttp.ClientSession() as s:
                async with s.get(url, headers={"Authorization": f"Bearer {self.token}"}) as r:
                    if r.status != 200 or "text/html" in (r.headers.get("Content-Type") or ""):
                        log.warning("Slack file download refused (%s) — files:read scope missing?", r.status)
                        return None
                    data = await r.read()
            name = _att.safe_name(f.get("name") or f"slack_file_{int(time.time())}")
            uid, path = _att.new_upload_path(name)
            with open(path, "wb") as fh:
                fh.write(data)
            return _att.describe(uid, path, name)
        except Exception as e:
            log.warning("Slack file download failed: %s", e)
            return None

    async def _run_turn(self, ev: dict, user: str, who: str, text: str, files: list, is_dm: bool):
        from core import connector_chat
        channel = ev["channel"]
        # Channel mentions are answered in a thread; DMs inline (or in their thread).
        thread_ts = ev.get("thread_ts") or (None if is_dm else ev.get("ts"))

        async def notify(msg: str):
            await self._post(channel, msg, thread_ts)

        def on_card(turn, step: dict) -> bool:
            if not self.cards_enabled() or step.get("kind") not in ("approval", "question", "connect"):
                return False
            key = (turn.chat_id, step["id"])
            self._cards[key] = {"user": user, "channel": channel, "thread_ts": thread_ts, "step": step, "ts": ""}
            asyncio.get_running_loop().create_task(self._post_card(key))
            return True

        attachments = []
        for f in files[:10]:
            att = await self._download(f)
            if att:
                attachments.append(att)
        if not text.strip() and files:
            text = f"(sent {len(files)} file{'s' if len(files) != 1 else ''})"

        status = {"ts": ""}

        async def progress(text: str, final: bool):
            # one status message, edited with chat_update as steps finish (core/connector_chat.py)
            if not status["ts"]:
                if not final:
                    status["ts"] = await self._post(channel, text, thread_ts)
            else:
                await self.web.chat_update(channel=channel, ts=status["ts"], text=to_mrkdwn(text)[:_MAX_LEN])

        await self._react(channel, ev.get("ts"), add=True)
        peer = channel if is_dm else f"{channel}:{thread_ts}"
        label = who if is_dm else f"#{await self._channel_name(channel)}"
        try:
            with trust.message_origin(trust.EXTERNAL):
                reply = await connector_chat.run("slack", peer, text, peer_label=label,
                                                 attachments=attachments, notify=notify,
                                                 on_card=on_card, on_card_done=self.card_resolved,
                                                 progress=progress)
        except Exception as e:
            log.error("Slack brain error: %s", e, exc_info=True)
            reply = connector_chat.ConnectorReply(f"I hit an error processing that: {e}")
        finally:
            await self._react(channel, ev.get("ts"), add=False)
            self._close_cards(user, channel)

        try:
            await self._post(channel, reply.text, thread_ts)
            for f in reply.files:
                await self._upload(channel, f, thread_ts)
            self._report(state="connected", detail=f"Replied to {who}", error="")
        except Exception as e:
            log.error("Slack send failed: %s", e, exc_info=True)
            self._report(error=f"Send failed: {_slack_err(e)}")

    async def _channel_name(self, channel: str) -> str:
        try:
            r = await self.web.conversations_info(channel=channel)
            return (r.get("channel") or {}).get("name") or channel
        except Exception:
            return channel

    # ── outgoing ─────────────────────────────────────────────────────────
    async def _post(self, channel: str, text: str, thread_ts: str | None = None, blocks=None) -> str:
        ts = ""
        parts = chunks(to_mrkdwn(text)) if blocks is None else [text]
        for part in parts:
            r = await self.web.chat_postMessage(channel=channel, text=part[:_MAX_LEN] or " ",
                                                thread_ts=thread_ts, blocks=blocks,
                                                unfurl_links=False, unfurl_media=False)
            ts = r.get("ts") or ts
        return ts

    async def _upload(self, channel: str, f: dict, thread_ts: str | None):
        path, name = f["path"], f["name"]
        if os.path.getsize(path) > _MAX_FILE:
            await self._post(channel, f"{name} is too big to send here. It's saved at {path}", thread_ts)
            return
        try:
            await self.web.files_upload_v2(channel=channel, file=path, filename=name, title=name,
                                           thread_ts=thread_ts)
        except Exception as e:
            await self._post(channel, f"I couldn't attach {name} ({_slack_err(e)}). It's saved at {path}",
                             thread_ts)

    async def _react(self, channel: str, ts: str | None, add: bool):
        if not ts:
            return
        try:
            fn = self.web.reactions_add if add else self.web.reactions_remove
            await fn(channel=channel, timestamp=ts, name=_WORKING_EMOJI)
        except Exception:
            pass     # missing reactions:write, or already there / gone

    async def send_message(self, text: str) -> bool:
        """Automations: deliver a result to the first person on the allowed list (a DM)."""
        if not self.is_running or not self.web or not self._mgr:
            raise RuntimeError("Slack isn't connected")
        allowed = self._mgr.allowed_senders("slack")
        if not allowed:
            raise RuntimeError("nobody is on the Slack allowed list yet")
        r = await self.web.conversations_open(users=allowed[0]["id"])
        await self._post((r.get("channel") or {}).get("id"), text)
        return True

    # ── cards with buttons ───────────────────────────────────────────────
    def _card_blocks(self, key: tuple[str, str]) -> tuple[str, list]:
        c = self._cards[key]
        step, kind = c["step"], c["step"].get("kind")
        val = f"{key[0]}|{key[1]}"

        def btn(text, action, style=None, value=val):
            b = {"type": "button", "text": {"type": "plain_text", "text": text[:75]},
                 "action_id": f"cw_{action}", "value": value[:2000]}
            if style:
                b["style"] = style
            return b

        lines = []
        if kind == "approval":
            title = "CantoWork needs your OK"
            lines.append(f"*{_esc(step.get('label') or 'An action')}*")
            if step.get("detail"):
                lines.append(_esc(_clip(step["detail"], 900)))
            if step.get("reason") and step.get("reason") != step.get("detail"):
                lines.append(f"_{_esc(_clip(step['reason'], 300))}_")
            buttons = [btn("Allow", "allow", "primary"), btn("Deny", "deny", "danger")]
        elif kind == "connect":
            app = (step.get("app") or {}).get("name") or "an app"
            title = f"CantoWork needs {app} connected"
            lines.append(_esc(_clip(step.get("reason") or "", 500)))
            lines.append("Connecting needs a sign-in in the CantoWork app on the computer.")
            buttons = [btn("Carry on without it", "skip")]
        else:
            qs = step.get("questions") or []
            q = qs[0] if qs else {}
            title = "CantoWork has a question"
            lines.append(f"*{_esc(_clip(q.get('question') or step.get('label') or '', 500))}*")
            opts = q.get("options") or []
            buttons = []
            if len(qs) == 1 and opts and not q.get("multi_select"):
                for i, o in enumerate(opts[:5]):
                    buttons.append(btn(o.get("label") or f"Option {i + 1}", f"opt_{i}", value=f"{val}|{i}"))
                    if o.get("description"):
                        lines.append(f"• *{_esc(o.get('label') or '')}* — {_esc(_clip(o['description'], 120))}")
            else:
                lines.append("Answer this one in the CantoWork app.")
            buttons.append(btn("Skip", "skip"))
        text = f"{title}: " + " ".join(l for l in lines if l)[:300]
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": f"*{title}*\n" + "\n".join(l for l in lines if l)}},
                  {"type": "actions", "block_id": "cw_card", "elements": buttons},
                  {"type": "context", "elements": [{"type": "mrkdwn",
                   "text": f"Only <@{c['user']}> can answer. You can also answer in the CantoWork app."}]}]
        return text, blocks

    async def _post_card(self, key):
        c = self._cards.get(key)
        if not c:
            return
        try:
            text, blocks = self._card_blocks(key)
            c["ts"] = await self._post(c["channel"], text, c["thread_ts"], blocks=blocks)
        except Exception as e:
            log.warning("Slack card post failed: %s", e)

    async def _settle_card(self, key, outcome: str):
        """Replace the buttons with what happened."""
        c = self._cards.pop(key, None)
        if not c or not c.get("ts"):
            return
        try:
            await self.web.chat_update(channel=c["channel"], ts=c["ts"], text=outcome, blocks=[
                {"type": "section", "text": {"type": "mrkdwn", "text": outcome}}])
        except Exception:
            pass

    def card_resolved(self, chat_id: str, step_id: str, value):
        """activity resolved a card (here, in the app, or by timeout): update Slack."""
        key = (chat_id, step_id)
        if key not in self._cards:
            return
        word = {"allow": "✅ Allowed", "deny": "🚫 Denied", "dismiss": "Carried on without it"}.get(
            value if isinstance(value, str) else "", "✓ Answered")
        if isinstance(value, dict) and value.get("skipped"):
            word = "Skipped"
        label = self._cards[key]["step"].get("label") or ""
        try:
            asyncio.get_running_loop().create_task(
                self._settle_card(key, f"{word}" + (f" — {_esc(_clip(label, 150))}" if label else "")))
        except RuntimeError:
            self._cards.pop(key, None)

    def _close_cards(self, user: str, channel: str):
        from core import approvals
        for key in [k for k, c in self._cards.items() if c["user"] == user and c["channel"] == channel]:
            if approvals.is_parked(key[0], key[1]):
                continue          # parked (core/approvals.py): the buttons keep working
            asyncio.get_running_loop().create_task(self._settle_card(key, "_This request has closed._"))

    async def _on_interactive(self, payload: dict):
        if payload.get("type") != "block_actions":
            return
        user = (payload.get("user") or {}).get("id", "")
        for act in payload.get("actions") or []:
            aid, value = act.get("action_id") or "", act.get("value") or ""
            if not aid.startswith("cw_"):
                continue
            parts = value.split("|")
            if len(parts) < 2:
                continue
            key = (parts[0], parts[1])
            msg = await self.answer(key, aid[3:], user, parts[2] if len(parts) > 2 else None)
            if msg:
                await self._ephemeral(payload, user, msg)

    async def answer(self, key: tuple[str, str], action: str, user: str, opt: str | None = None) -> str:
        """A button was pressed. Returns a private note for the presser, or "" when it went through."""
        from core import activity
        c = self._cards.get(key)
        if not c:
            return "That request has already closed."
        if user != c["user"] or not (self._mgr and self._mgr.sender_allowed("slack", user)):
            log.info("Slack: %s pressed a card button that isn't theirs", user)
            return "Only the person who asked CantoWork can answer this."
        step = c["step"]
        kind = step.get("kind")
        if kind == "approval" and action in ("allow", "deny"):
            value = action
        elif action == "skip":
            value = "dismiss" if kind == "connect" else ({"skipped": True} if kind == "question" else "deny")
        elif kind == "question" and action.startswith("opt_") and opt is not None:
            qs = step.get("questions") or []
            opts = (qs[0].get("options") or []) if qs else []
            try:
                label = opts[int(opt)].get("label")
            except (ValueError, IndexError):
                return "That option isn't available any more."
            value = {"answers": {qs[0].get("id") or "q0": {"selected": [label], "text": ""}}}
        else:
            return "That button doesn't apply to this request."
        if not activity.resolve(key[0], key[1], value):
            from core import approvals
            if approvals.answer(key[0], key[1], value):
                await self._settle_card(key, "_Answered — carrying on with the task._")
                return ""
            await self._settle_card(key, "_This request has closed._")
            return "That request has already closed."
        return ""

    async def _ephemeral(self, payload: dict, user: str, msg: str):
        ch = (payload.get("channel") or {}).get("id") or (payload.get("container") or {}).get("channel_id")
        if not ch:
            return
        try:
            await self.web.chat_postEphemeral(channel=ch, user=user, text=msg)
        except Exception:
            pass

    # ── lifecycle ────────────────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return
        token, app_token = self.token, self.app_token
        if not token or not app_token:
            missing = " and ".join(n for n, v in (("bot token (xoxb-…)", token), ("app token (xapp-…)", app_token)) if not v)
            self._report(state="error", detail="Tokens required",
                         error=f"Add the Slack {missing}. Follow the setup steps on this card.")
            return
        if not token.startswith("xoxb-"):
            self._report(state="error", detail="Wrong token",
                         error="The bot token should start with xoxb-. Find it under OAuth & Permissions.")
            return
        if not app_token.startswith("xapp-"):
            self._report(state="error", detail="Wrong token",
                         error="The app token should start with xapp-. Make one under Basic Information → "
                               "App-Level Tokens with the connections:write scope.")
            return

        from slack_sdk.errors import SlackApiError
        from slack_sdk.socket_mode.aiohttp import SocketModeClient
        from slack_sdk.web.async_client import AsyncWebClient

        log.info("Starting Slack bot…")
        self._report(state="connecting", detail="Checking tokens…", error="")
        self.web = AsyncWebClient(token=token, timeout=30)
        try:
            me = await asyncio.wait_for(self.web.auth_test(), timeout=20)
            self.bot_user_id = me.get("user_id") or ""
            self.team = me.get("team") or ""
            self._report(detail="Opening a live connection…")
            self.client = SocketModeClient(app_token=app_token, web_client=self.web,
                                           auto_reconnect_enabled=True)
            self.client.socket_mode_request_listeners.append(self._on_request)
            await asyncio.wait_for(self.client.connect(), timeout=30)
        except asyncio.TimeoutError:
            self._report(state="error", detail="Timed out",
                         error="Slack did not respond within 30s. Check your internet connection and reconnect.")
            await self._teardown()
            return
        except SlackApiError as e:
            code = (e.response or {}).get("error", "") if hasattr(e, "response") else ""
            hint = {
                "invalid_auth": "Slack rejected a token. Copy both again from your Slack app's settings.",
                "not_authed": "Slack rejected a token. Copy both again from your Slack app's settings.",
                "account_inactive": "This Slack app was uninstalled or its token was revoked. Reinstall it.",
                "token_revoked": "This token was revoked. Reinstall the app and copy the new bot token.",
                "not_allowed_token_type": "The app token needs the connections:write scope "
                                          "(Basic Information → App-Level Tokens).",
            }.get(code, f"Slack said: {code or e}")
            self._report(state="error", detail="Token rejected", error=hint)
            await self._teardown()
            return
        except Exception as e:
            log.error("Failed to start Slack bot: %s", e, exc_info=True)
            self._report(state="error", detail="Could not start", error=str(e))
            await self._teardown()
            return

        self.is_running = True
        name = me.get("user") or "the bot"
        where = f" in {self.team}" if self.team else ""
        log.info("[bold green]Slack integration active as @%s%s[/bold green]", name, where)
        self._report(state="connected", detail=f"Live as @{name}{where}. DM it or @mention it in a channel.",
                     error="", account=f"@{name}{where}")

    async def _teardown(self):
        self.is_running = False
        client, self.client = self.client, None
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass
        self.web = None

    async def stop(self):
        if self.client is None and not self.is_running:
            return
        log.info("Stopping Slack bot…")
        for key in list(self._cards):
            self._cards.pop(key, None)
        await self._teardown()
        self._report(state="disconnected", detail="Disconnected", error="")


# ── helpers ──────────────────────────────────────────────────────────────
def _from_mrkdwn(s: str) -> str:
    """Slack's <url|text>, <@U…>, &amp; → plain text for the agent."""
    s = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2 (\1)", s)
    s = re.sub(r"<(https?://[^>]+)>", r"\1", s)
    s = re.sub(r"<mailto:([^|>]+)\|[^>]+>", r"\1", s)
    s = re.sub(r"<#\w+\|([^>]+)>", r"#\1", s)
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _esc(s) -> str:
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _slack_err(e) -> str:
    resp = getattr(e, "response", None)
    try:
        return (resp or {}).get("error") or str(e)
    except Exception:
        return str(e)
