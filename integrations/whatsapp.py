"""
CantoWork Agent — WhatsApp bridge (Neonize / whatsmeow, user-level session)

Pairing is QR based: the code is pushed straight to the Connectors HUD as a
data: URI, refreshed every time WhatsApp rotates it, so the user never has to
go hunting for a PNG on disk.

Once paired, CantoWork answers ONLY the messages you send to *yourself*
("Message yourself" / Note to Self). Everything else on your account —
friends' DMs, groups, channels, status — is your private conversation:
CantoWork never reads it into a chat, never runs on it and never replies.
(It used to answer friends' DMs too, which saved their messages as chats
and sent them replies they never asked for.)

Two independent locks enforce that:
  * inbound  - a message only reaches the agent when it is in your own chat
               AND sent by you (IsFromMe, and the sender is your number/LID);
  * outbound - every send-style method on the WhatsApp client is wrapped
               (`_lock_outbound`) so it refuses any recipient except your own
               chat, whichever code calls it. Group/status/profile changes and
               read receipts are refused outright.
Every accepted message, reply and refused send is written to
data/logs/whatsapp_audit.jsonl (nothing from other people's chats is kept).
"""

import asyncio
import base64
import functools
import io
import json
import os
import time

import segno
from neonize.aioze.client import NewAClient
from neonize.aioze.events import (
    ClientOutdatedEv,
    ConnectedEv,
    ConnectFailureEv,
    DisconnectedEv,
    LoggedOutEv,
    MessageEv,
    PairStatusEv,
    StreamReplacedEv,
    TemporaryBanEv,
)
from neonize.utils.jid import JIDToNonAD, build_jid

from core.engine import trust
from utils.logger import get_logger
import config

log = get_logger(__name__)

# WhatsApp rotates the pairing code; the first one lives ~60s, refreshes ~20s.
_QR_TTL = 60

# Ignore anything older than this on connect — whatsmeow replays offline
# history when a session resumes, and we must not answer week-old messages.
_MAX_MESSAGE_AGE = 90

# One-to-one chats: phone-number JIDs and the newer LID addressing.
_DM_SERVERS = {"s.whatsapp.net", "lid"}

# Client methods whose first argument is the chat they act on: allowed only
# for your own chat.
_TO_SELF_ONLY = ("send_message", "send_image", "send_video", "send_audio", "send_document", "send_sticker",
                 "send_stickerpack", "send_album", "send_contact", "send_fb_message", "send_interactive_message",
                 "edit_message", "revoke_message", "send_chat_presence", "set_disappearing_timer", "pin_message")
# Things CantoWork never does on your account.
_NEVER = ("reply_message", "create_group", "create_newsletter", "set_status_message", "set_profile_name",
          "set_profile_photo", "set_group_name", "set_group_photo", "set_group_topic", "set_group_announce",
          "set_group_locked", "set_privacy_setting", "set_default_disappearing_timer", "update_group_participants",
          "join_group_with_link", "follow_newsletter", "send_app_state", "mark_read",
          # added in neonize 0.12
          "join_group_with_invite", "leave_group", "link_group", "unlink_group",
          "set_group_join_approval_mode", "set_group_member_add_mode", "update_group_request_participants",
          "update_blocklist", "unfollow_newsletter", "upload_newsletter", "send_spr_group", "reject_call",
          "subscribe_presence", "set_force_activate_delivery_receipts")


class OutboundBlocked(RuntimeError):
    """A send to anyone but the owner's own chat was refused."""


def _audit(event: str, **fields):
    """Append one line to the WhatsApp audit log. Never raises."""
    try:
        path = os.path.join(os.path.dirname(config.WHATSAPP_DB_PATH), "logs", "whatsapp_audit.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **fields}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


class WhatsAppIntegration:
    """WhatsApp integration for CantoWork using Neonize (user session)."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        db_path = config.WHATSAPP_DB_PATH
        os.makedirs(os.path.dirname(db_path), exist_ok=True)

        self.client = NewAClient(db_path)
        self._lock_outbound(self.client)
        self.is_running = False
        self.qr_code_path = os.path.join(os.path.dirname(db_path), "whatsapp_qr.png")

        self._my_user = ""          # own phone number, no server/device suffix
        self._my_lid = ""           # own LID — newer accounts address self-chat by this
        self._sent_ids: set[str] = set()   # our own outgoing message ids (echo guard)
        self._seen_ids: set[str] = set()   # incoming ids already handled (duplicate guard)
        self._started_at = 0.0
        self._tasks: set[asyncio.Task] = set()   # agent turns in flight
        self._setup_events()

    # ── state reporting ──────────────────────────────────────────────────
    def _report(self, **kwargs):
        mgr = getattr(self.orchestrator, "connectors", None)
        if mgr:
            mgr.report("whatsapp", **kwargs)

    async def logged_in(self) -> bool:
        # neonize's is_logged_in hands back a coroutine (asyncio.to_thread), so
        # a plain bool() of it is always True.
        try:
            value = self.client.is_logged_in
            if asyncio.iscoroutine(value):
                value = await value
            return bool(value)
        except Exception:
            return False

    # ── events ───────────────────────────────────────────────────────────
    def _setup_events(self):
        client = self.client

        # Raw QR callback — whatsmeow calls this with the *current* code each
        # time it rotates. Registering it also replaces neonize's default
        # handler, which prints block characters straight to stdout and blows
        # up on a Windows cp1252 console.
        client.event.qr(self._on_qr)

        @client.event(ConnectedEv)
        async def on_connected(cl: NewAClient, _: ConnectedEv):
            self.is_running = True
            log.info("[bold green]WhatsApp connected[/bold green]")
            self._report(state="connected", detail="Linked and listening", error="")
            asyncio.create_task(self._resolve_account())

        @client.event(PairStatusEv)
        async def on_pair(cl: NewAClient, ev: PairStatusEv):
            # Fired right after a QR scan completes.
            err = getattr(ev, "Error", "") or ""
            if err:
                log.error("WhatsApp pairing failed: %s", err)
                self._report(state="error", detail="Pairing failed", error=str(err))
                return
            try:
                self._my_user = str(ev.ID.User)
            except Exception:
                pass
            log.info("[bold green]WhatsApp paired: %s[/bold green]", self._my_user or "?")
            self._report(state="connected", detail="Paired — linked and listening",
                         error="", account=self._my_user)

        @client.event(LoggedOutEv)
        async def on_logged_out(cl: NewAClient, ev: LoggedOutEv):
            self.is_running = False
            reason = getattr(ev, "Reason", "")
            log.warning("WhatsApp logged out (reason=%s)", reason)
            self._report(
                state="error", detail="Logged out",
                error="WhatsApp unlinked this device. Press RESET to scan a new QR code.",
            )

        # Connection refusals: say why on the panel instead of "connecting…".
        @client.event(ClientOutdatedEv)
        async def on_outdated(cl: NewAClient, _: ClientOutdatedEv):
            self.is_running = False
            log.error("WhatsApp rejected this client as outdated (405)")
            self._report(state="error", detail="WhatsApp client outdated",
                         error="WhatsApp rejected this client version (405). Update neonize "
                               "(see requirements.txt) and reconnect.")

        @client.event(ConnectFailureEv)
        async def on_connect_failure(cl: NewAClient, ev: ConnectFailureEv):
            reason = getattr(ev, "Reason", "") or ""
            msg = getattr(ev, "Message", "") or ""
            log.error("WhatsApp connect failure: %s %s", reason, msg)
            self._report(state="error", detail="WhatsApp refused the connection",
                         error=f"Connect failure {reason} {msg}".strip())

        @client.event(TemporaryBanEv)
        async def on_temp_ban(cl: NewAClient, ev: TemporaryBanEv):
            self.is_running = False
            log.error("WhatsApp temporary ban: %s", ev)
            self._report(state="error", detail="WhatsApp temporarily banned this account",
                         error=str(ev)[:300])

        @client.event(StreamReplacedEv)
        async def on_replaced(cl: NewAClient, _: StreamReplacedEv):
            self.is_running = False
            log.warning("WhatsApp session opened elsewhere (stream replaced)")
            self._report(state="error", detail="Session opened elsewhere",
                         error="This WhatsApp session was opened by another program. Press RECONNECT.")

        @client.event(DisconnectedEv)
        async def on_disconnected(cl: NewAClient, _: DisconnectedEv):
            # whatsmeow reconnects on its own; only report if we were live.
            if self.is_running:
                self._report(state="connecting", detail="Reconnecting…")

        @client.event(MessageEv)
        async def on_message(cl: NewAClient, message: MessageEv):
            # Never let a handler exception kill the receive loop.
            try:
                await self._handle_message(cl, message)
            except Exception as e:
                log.error("WhatsApp message handler error: %s", e, exc_info=True)

    async def _on_qr(self, _client: NewAClient, qr_data: bytes):
        """A fresh pairing code arrived — render it and push it to the HUD."""
        try:
            code = qr_data.decode() if isinstance(qr_data, (bytes, bytearray)) else str(qr_data)
            if not code:
                return

            qr = segno.make_qr(code)

            # In-memory PNG → data URI for the HUD.
            buf = io.BytesIO()
            qr.save(buf, kind="png", scale=8, border=2, dark="#000000", light="#ffffff")
            data_uri = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

            # Keep the on-disk copy too, for anyone using the old flow.
            try:
                qr.save(self.qr_code_path, scale=10, border=2)
            except Exception:
                pass

            log.info("[bold yellow]WhatsApp QR code ready — scan it in the Connectors panel[/bold yellow]")
            self._report(
                state="awaiting_qr",
                detail="Scan with WhatsApp → Settings → Linked devices → Link a device",
                error="",
                qr=data_uri,
                qr_ttl=_QR_TTL,
            )
        except Exception as e:
            log.error("Failed to render WhatsApp QR: %s", e)
            self._report(state="error", detail="QR render failed", error=str(e))

    async def _resolve_account(self):
        """Learn our own number so self-chat detection works."""
        for _ in range(5):
            await asyncio.sleep(1.0)
            try:
                me = await self.client.get_me()
                if me and me.JID:
                    self._my_user = str(me.JID.User)
                    self._my_lid = str(me.LID.User) if me.LID else ""
                    log.info("[bold green]WhatsApp account: %s[/bold green]", self._my_user)
                    self._report(account=self._my_user, state="connected",
                                 detail=f"Linked as +{self._my_user}", error="")
                    return
            except Exception:
                continue

    # ── message handling ─────────────────────────────────────────────────
    async def _handle_message(self, client: NewAClient, message: MessageEv):
        text = self._extract_text(message)
        media_kind = self._media_kind(message)
        if not text.strip() and not media_kind:
            return

        info = message.Info
        source = info.MessageSource           # IsFromMe/Chat/Sender live HERE, not on Info
        msg_id = str(info.ID)

        # Our own outgoing reply comes straight back as an event — drop it,
        # otherwise self-chat turns into an infinite talks-to-itself loop.
        if msg_id in self._sent_ids:
            self._sent_ids.discard(msg_id)
            return

        # Skip replayed history from before this session came up.
        ts = int(getattr(info, "Timestamp", 0) or 0)
        now = time.time()
        if ts and ts < now - _MAX_MESSAGE_AGE:
            return
        if ts and self._started_at and ts < self._started_at - 5:
            return

        # DMs only. Groups (g.us), Channels you follow (newsletter — their
        # ids look like a phone number, 120363…), Status updates and
        # broadcast lists are other people's posts, not messages to you;
        # answering them ran the agent on random channel job ads.
        if source.IsGroup or str(source.Chat.Server) not in _DM_SERVERS:
            return
        if msg_id in self._seen_ids:   # the same post can arrive twice
            return
        self._seen_ids.add(msg_id)
        if len(self._seen_ids) > 500:
            self._seen_ids = set(list(self._seen_ids)[-250:])

        chat = JIDToNonAD(source.Chat)       # strip the device suffix

        # Only your own "Message yourself" chat reaches the agent. A message
        # from anyone else is their conversation with you, not a request to
        # CantoWork — never read it, save it or answer it.
        if not source.IsFromMe:
            return
        # Anything you type to someone else from your phone is a real
        # conversation too — stay out. WhatsApp now addresses the self-chat by
        # your LID (…@lid) rather than your phone number, so match either one.
        my_user = self._my_user or await self._my_user_lazy()
        mine = {my_user, self._my_lid} - {""}
        if not my_user or str(chat.User) not in mine:
            return
        # Belt and braces: the sender must be you as well, not just the chat.
        try:
            sender = str(JIDToNonAD(source.Sender).User)
        except Exception:
            sender = ""
        if sender and sender not in mine:
            _audit("ignored", why="self-chat message not sent by the owner")
            return
        chat = build_jid(my_user)
        _audit("accepted", chat="self", text=(text or f"[{media_kind}]")[:200])

        # An answer to a card sent here ("yes 482"), or status / stop / help
        # (core/phone_relay.py). Those never start a new agent task.
        if text.strip() and not media_kind:
            try:
                from core import phone_relay
                answer = await phone_relay.handle(text)
            except Exception as e:
                log.warning("phone relay couldn't read that reply: %s", e)
                answer = None
            if answer:
                _audit("phone_relay", chat="self", text=text[:120])
                await self._send(client, chat, answer)
                return

        log.info("WhatsApp ← %s: %s", chat.User, (text or f"[{media_kind}]")[:60])
        self._report(detail=f"Working on a message from +{chat.User}…")

        # The agent can take minutes (or hours) on a long task: run it off the
        # event handler so the receive loop keeps flowing.
        task = asyncio.create_task(self._run_turn(client, message, chat, text, media_kind))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_turn(self, client: NewAClient, message: MessageEv, chat, text: str, media_kind: str):
        from core import connector_chat

        async def typing():
            from neonize.utils.enum import ChatPresence, ChatPresenceMedia
            await client.send_chat_presence(chat, ChatPresence.CHAT_PRESENCE_COMPOSING,
                                            ChatPresenceMedia.CHAT_PRESENCE_MEDIA_TEXT)

        async def notify(msg: str):
            await self._send(client, chat, msg)

        attachments = []
        if media_kind:
            att = await self._download(client, message, media_kind)
            if att:
                attachments.append(att)
            if not text.strip():
                text = f"(sent a {media_kind})"

        typer = await connector_chat.keep_typing(typing)
        try:
            # Only your own "Message yourself" chat gets this far.
            with trust.message_origin(trust.OWNER):
                reply = await connector_chat.run(
                    "whatsapp", str(chat.User), text, peer_label=f"+{chat.User}",
                    attachments=attachments, notify=notify)
        except Exception as e:
            log.error("WhatsApp turn error: %s", e, exc_info=True)
            reply = connector_chat.ConnectorReply(f"I hit an error processing that: {e}")
        finally:
            typer.cancel()
            try:
                from neonize.utils.enum import ChatPresence, ChatPresenceMedia
                await client.send_chat_presence(chat, ChatPresence.CHAT_PRESENCE_PAUSED,
                                                ChatPresenceMedia.CHAT_PRESENCE_MEDIA_TEXT)
            except Exception:
                pass

        await self._send(client, chat, reply.text)
        _audit("replied", chat="self", text=(reply.text or "")[:200], files=len(reply.files))
        for f in reply.files:
            await self._send_file(client, chat, f)
        self._report(state="connected", detail=f"Replied to +{chat.User}", error="")

    async def _download(self, client: NewAClient, message: MessageEv, kind: str) -> dict | None:
        """Save a photo / video / voice note / document the user sent."""
        from core import attachments as _att
        m = message.Message
        sub = getattr(m, f"{kind}Message", None)
        ext = {"image": ".jpg", "video": ".mp4", "audio": ".ogg", "document": ""}.get(kind, "")
        name = (getattr(sub, "fileName", "") or "") if sub is not None else ""
        name = _att.safe_name(name or f"whatsapp_{kind}_{int(time.time())}{ext}")
        try:
            data = await client.download_any(m)
            uid, path = _att.new_upload_path(name)
            with open(path, "wb") as f:
                f.write(data)
            return _att.describe(uid, path, name)
        except Exception as e:
            log.warning("WhatsApp media download failed: %s", e)
            return None

    async def _send_file(self, client: NewAClient, chat, f: dict):
        """Attach a file the agent made: photos and videos inline, the rest as documents."""
        from core.connector_chat import guess_mime
        path, name, kind = f["path"], f["name"], f.get("kind", "document")
        try:
            size = os.path.getsize(path)
            if size > 95 * 1024 * 1024:
                await self._send(client, chat, f"{name} is too big for WhatsApp ({size // (1024 * 1024)} MB). "
                                               f"It's saved on your computer at {path}")
                return
            if kind == "image" and not name.lower().endswith(".gif"):
                resp = await client.send_image(chat, path, caption=name)
            elif kind == "video" and size <= 60 * 1024 * 1024:
                resp = await client.send_video(chat, path, caption=name)
            elif kind == "audio":
                resp = await client.send_audio(chat, path)
            else:
                resp = await client.send_document(chat, path, caption=name, filename=name,
                                                  mimetype=guess_mime(path))
            mid = str(getattr(resp, "ID", "") or "")
            if mid:
                self._sent_ids.add(mid)
        except Exception as e:
            log.error("WhatsApp file send failed (%s): %s", name, e, exc_info=True)
            await self._send(client, chat, f"I made {name} but couldn't attach it ({e}). "
                                           f"It's saved at {path}")

    async def _send(self, client: NewAClient, chat, text: str):
        """Send a reply, chunked to WhatsApp's limit, remembering our own ids."""
        CHUNK = 4000
        chunks = [text[i:i + CHUNK] for i in range(0, len(text), CHUNK)] or [text]
        for chunk in chunks:
            try:
                # send_message needs a JID protobuf — passing the string form
                # raises AttributeError and the reply silently never goes out.
                resp = await client.send_message(chat, chunk)
                mid = str(getattr(resp, "ID", "") or "")
                if mid:
                    self._sent_ids.add(mid)
                    if len(self._sent_ids) > 200:
                        self._sent_ids = set(list(self._sent_ids)[-100:])
            except OutboundBlocked:
                return
            except Exception as e:
                log.error("WhatsApp send failed: %s", e, exc_info=True)
                self._report(state="error", detail="Send failed", error=str(e))
                return

    async def send_to_self(self, text: str) -> bool:
        """Post to your own "Message yourself" chat (automation results).
        There is deliberately no way to message anyone else from here."""
        my_user = self._my_user or await self._my_user_lazy()
        if not my_user or not self.client:
            return False
        await self._send(self.client, build_jid(my_user), text)
        return True

    # -- outbound lock ------------------------------------------------------
    def _is_owner_chat(self, jid) -> bool:
        try:
            user, server = str(jid.User), str(jid.Server)
        except Exception:
            return False
        mine = {self._my_user, self._my_lid} - {""}
        return bool(mine) and user in mine and server in _DM_SERVERS

    def _lock_outbound(self, client: NewAClient):
        """Wrap the client's send-style methods so nothing can reach anyone
        but your own chat, whatever code (now or later) calls them."""
        def refuse(name: str, target: str = ""):
            log.error("[bold red]Blocked WhatsApp %s to %s: CantoWork only talks in your own chat[/bold red]",
                      name, target or "?")
            _audit("blocked_send", method=name, to=target)
            self._report(detail=f"Blocked an outgoing {name.replace('_', ' ')} to someone else")
            raise OutboundBlocked(f"WhatsApp {name} refused: CantoWork only messages your own chat.")

        def guard_to(name: str, fn):
            @functools.wraps(fn)
            async def wrapper(*args, **kwargs):
                target = args[0] if args else (kwargs.get("to") or kwargs.get("chat") or kwargs.get("jid")
                                               or kwargs.get("chat_jid"))
                if not self._is_owner_chat(target):
                    if not self._my_user and self.is_running:
                        await self._my_user_lazy()      # learn who we are, then re-check
                    if not self._is_owner_chat(target):
                        refuse(name, str(getattr(target, "User", target) or ""))
                return await fn(*args, **kwargs)
            return wrapper

        def guard_never(name: str, fn):
            @functools.wraps(fn)
            async def wrapper(*args, **kwargs):
                refuse(name)
            return wrapper

        for name in _TO_SELF_ONLY:
            fn = getattr(client, name, None)
            if fn is not None:
                setattr(client, name, guard_to(name, fn))
        for name in _NEVER:
            fn = getattr(client, name, None)
            if fn is not None:
                setattr(client, name, guard_never(name, fn))

    async def _my_user_lazy(self) -> str:
        if self._my_user and self._my_lid:
            return self._my_user
        try:
            me = await self.client.get_me()
            if me and me.JID:
                self._my_user = str(me.JID.User)
                self._my_lid = str(me.LID.User) if me.LID else ""
        except Exception:
            pass
        return self._my_user

    @staticmethod
    def _media_kind(message: MessageEv) -> str:
        m = message.Message
        for kind in ("image", "video", "audio", "document"):
            try:
                if m.HasField(f"{kind}Message"):
                    return kind
            except ValueError:
                continue
        return ""

    @staticmethod
    def _extract_text(message: MessageEv) -> str:
        m = message.Message
        if m.conversation:
            return m.conversation
        if m.extendedTextMessage and m.extendedTextMessage.text:
            return m.extendedTextMessage.text
        for attr in ("imageMessage", "videoMessage", "documentMessage"):
            sub = getattr(m, attr, None)
            if sub is not None and getattr(sub, "caption", ""):
                return sub.caption
        return ""

    # ── lifecycle ────────────────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return
        log.info("Starting WhatsApp integration…")
        self._started_at = time.time()
        self._report(state="connecting", detail="Connecting to WhatsApp…", error="")
        try:
            # connect() hands back the background task immediately; it does not
            # block the caller. If that task dies, nobody awaits it — so watch
            # it, or a failed connect just sits on "connecting" until the
            # handshake timeout fires.
            task = await self.client.connect()
            if isinstance(task, asyncio.Future):
                task.add_done_callback(self._on_connect_task_done)
            self.is_running = True

            # Give the handshake a moment, then say what actually happened
            # instead of leaving the panel on "connecting" forever.
            asyncio.create_task(self._watch_handshake())
        except Exception as e:
            self.is_running = False
            log.error("WhatsApp start error: %s", e, exc_info=True)
            self._report(state="error", detail="Could not start", error=str(e))

    def _on_connect_task_done(self, task: asyncio.Future):
        if task.cancelled():
            return
        err = task.exception()
        if err is None:
            return
        self.is_running = False
        log.error("WhatsApp connect task failed: %s", err)
        self._report(state="error", detail="Could not connect", error=str(err))

    async def _watch_handshake(self):
        """If nothing happens within 25s, tell the user rather than hang."""
        for _ in range(50):
            await asyncio.sleep(0.5)
            mgr = getattr(self.orchestrator, "connectors", None)
            if not mgr:
                return
            state = mgr._state["whatsapp"]["state"]
            if state in ("connected", "awaiting_qr", "error"):
                return
        self._report(
            state="error", detail="No response from WhatsApp",
            error="WhatsApp did not respond within 25s. Check your internet "
                  "connection and press RECONNECT. If it keeps happening, WhatsApp "
                  "may be rejecting an outdated client — update neonize "
                  "(see requirements.txt).",
        )

    async def stop(self):
        self.is_running = False
        try:
            await self.client.disconnect()
        except Exception:
            pass
        self._report(state="disconnected", detail="Disconnected", error="")

    async def reset_session(self):
        """Unlink and start a fresh pairing (new QR)."""
        log.info("Resetting WhatsApp session…")
        self.is_running = False
        self._my_user = ""
        self._my_lid = ""
        self._sent_ids.clear()
        self._report(state="connecting", detail="Clearing session…", error="")

        try:
            if await self.logged_in():
                await self.client.logout()
        except Exception:
            pass
        try:
            await self.client.disconnect()
        except Exception:
            pass

        # Release the client so the sqlite file lock is dropped.
        self.client = None
        await asyncio.sleep(2)

        db = config.WHATSAPP_DB_PATH
        for path in (db, db + "-wal", db + "-shm"):
            if not os.path.exists(path):
                continue
            for attempt in range(5):
                try:
                    os.remove(path)
                    break
                except Exception:
                    log.warning("Session file busy, retrying (%d/5)…", attempt + 1)
                    await asyncio.sleep(2)

        self.client = NewAClient(db)
        self._lock_outbound(self.client)
        self._setup_events()
        await self.start()
