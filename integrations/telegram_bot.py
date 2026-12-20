"""
CantoWork Agent — Telegram bridge (python-telegram-bot)

Answers messages to the bot from people the owner allowed in the Connectors
panel; everyone else is ignored. The token is validated with getMe before
polling starts, so a typo shows up as "Telegram rejected the token" in the
Connectors panel instead of a silent no-op.
"""

import asyncio
import os

from telegram import Update
from telegram.error import Conflict, InvalidToken, NetworkError, TelegramError
from telegram.ext import ApplicationBuilder, ContextTypes, MessageHandler, filters

from core.engine import trust
from utils.logger import get_logger

log = get_logger(__name__)

_MAX_LEN = 4096  # Telegram's per-message character limit


class TelegramIntegration:
    """Telegram integration for CantoWork using python-telegram-bot."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.application = None
        self.is_running = False
        self._tasks: set[asyncio.Task] = set()   # agent turns in flight
        self.username = ""

    # ── state reporting ──────────────────────────────────────────────────
    def _report(self, **kwargs):
        mgr = getattr(self.orchestrator, "connectors", None)
        if mgr:
            mgr.report("telegram", **kwargs)

    @property
    def token(self) -> str:
        mgr = getattr(self.orchestrator, "connectors", None)
        if mgr:
            return mgr.token("telegram")
        import config
        return (config.TELEGRAM_TOKEN or "").strip()

    # ── message handling ─────────────────────────────────────────────────
    async def _handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return

        user_text = update.message.text
        user = update.effective_user
        who = user.first_name if user else "unknown"

        # Anyone can find a bot and message it: only people the owner allowed
        # in the Connectors panel reach the agent. Everyone else is ignored —
        # nothing saved, nothing run, no reply.
        mgr = getattr(self.orchestrator, "connectors", None)
        if not user or not mgr or not mgr.sender_allowed("telegram", user.id):
            if user and mgr:
                label = f"{user.full_name}" + (f" (@{user.username})" if user.username else "")
                mgr.note_blocked("telegram", user.id, label)
            return
        log.info("Telegram ← %s: %s", who, user_text[:60])
        self._report(detail=f"Handling message from {who}…")

        # Long tasks run off the update handler so polling keeps flowing.
        task = asyncio.create_task(self._run_turn(update, context, user_text, who))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_turn(self, update: Update, context: ContextTypes.DEFAULT_TYPE, user_text: str, who: str):
        from core import connector_chat
        chat_id = update.effective_chat.id

        async def typing():
            await context.bot.send_chat_action(chat_id=chat_id, action="typing")

        async def notify(msg: str):
            await context.bot.send_message(chat_id=chat_id, text=msg[:_MAX_LEN])

        status = {"id": None}

        async def progress(text: str, final: bool):
            # one status message, edited as steps finish (core/connector_chat.py)
            if status["id"] is None:
                if final:
                    return
                m = await context.bot.send_message(chat_id=chat_id, text=text[:_MAX_LEN])
                status["id"] = m.message_id
            else:
                await context.bot.edit_message_text(chat_id=chat_id, message_id=status["id"], text=text[:_MAX_LEN])

        typer = await connector_chat.keep_typing(typing, every=4.5)
        try:
            with trust.message_origin(trust.EXTERNAL):
                reply = await connector_chat.run("telegram", str(chat_id), user_text,
                                                 peer_label=who, notify=notify, progress=progress)
        except Exception as e:
            log.error("Telegram brain error: %s", e, exc_info=True)
            reply = connector_chat.ConnectorReply(f"I hit an error processing that: {e}")
        finally:
            typer.cancel()

        text = reply.text
        try:
            for i in range(0, len(text), _MAX_LEN):
                await update.message.reply_text(text[i:i + _MAX_LEN])
            for f in reply.files:
                path, name, kind = f["path"], f["name"], f.get("kind")
                if os.path.getsize(path) > 49 * 1024 * 1024:
                    await update.message.reply_text(f"{name} is too big for Telegram. It's saved at {path}")
                    continue
                with open(path, "rb") as fh:
                    if kind == "image" and not name.lower().endswith(".gif"):
                        await context.bot.send_photo(chat_id=chat_id, photo=fh, caption=name)
                    elif kind == "video":
                        await context.bot.send_video(chat_id=chat_id, video=fh, caption=name)
                    elif kind == "audio":
                        await context.bot.send_audio(chat_id=chat_id, audio=fh, caption=name)
                    else:
                        await context.bot.send_document(chat_id=chat_id, document=fh, filename=name)
            self._report(state="connected", detail=f"Replied to {who}", error="")
        except Exception as e:
            log.error("Telegram send failed: %s", e, exc_info=True)
            self._report(error=f"Send failed: {e}")

    async def send_message(self, text: str) -> bool:
        """Automations: deliver a result to the first person on the allowed list.
        They messaged the bot to get on the list, so the bot may write to them."""
        if not self.is_running or self.application is None:
            raise RuntimeError("Telegram isn't connected")
        mgr = getattr(self.orchestrator, "connectors", None)
        allowed = mgr.allowed_senders("telegram") if mgr else []
        if not allowed:
            raise RuntimeError("nobody is on the Telegram allowed list yet")
        chat_id = int(allowed[0]["id"])
        text = text or " "
        for i in range(0, len(text), _MAX_LEN):
            await self.application.bot.send_message(chat_id=chat_id, text=text[i:i + _MAX_LEN])
        return True

    async def _on_error(self, update: object, context: ContextTypes.DEFAULT_TYPE):
        """Polling-loop errors — surface them instead of swallowing."""
        err = context.error
        if isinstance(err, Conflict):
            self._report(
                state="error", detail="Another session is polling",
                error="Another program is already polling this bot token "
                      "(a second CantoWork, or BotFather's webhook). Stop it, then reconnect.",
            )
        elif isinstance(err, NetworkError):
            self._report(state="connecting", detail="Network hiccup — retrying…")
        else:
            log.error("Telegram error: %s", err)
            self._report(error=str(err))

    # ── lifecycle ────────────────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return

        token = self.token
        if not token:
            msg = "No bot token set. Open @BotFather in Telegram → /newbot → paste the token here."
            log.warning("Telegram: %s", msg)
            self._report(state="error", detail="Token required", error=msg)
            return

        log.info("Starting Telegram bot…")
        self._report(state="connecting", detail="Validating token…", error="")

        try:
            # PTB's default 5s connect timeout trips on a slow first handshake
            # and surfaces as a bare httpx.ConnectError.
            self.application = (
                ApplicationBuilder().token(token)
                .connect_timeout(15).read_timeout(20)
                .get_updates_connect_timeout(15).get_updates_read_timeout(30)
                .build()
            )
        except InvalidToken:
            self._report(state="error", detail="Invalid token",
                         error="That doesn't look like a Telegram bot token. It should look "
                               "like 123456789:AAExxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx.")
            self.application = None
            return
        except Exception as e:
            self._report(state="error", detail="Could not build bot", error=str(e))
            self.application = None
            return

        self.application.add_handler(
            MessageHandler(filters.TEXT & (~filters.COMMAND), self._handle_message)
        )
        self.application.add_error_handler(self._on_error)

        try:
            # Prove the token works before we start polling. initialize() calls
            # getMe itself; retry it a few times so one network blip doesn't
            # leave the connector in "Needs attention".
            for attempt in range(3):
                try:
                    await asyncio.wait_for(self.application.initialize(), timeout=20)
                    break
                except NetworkError as e:
                    if attempt == 2:
                        raise
                    log.warning("Telegram connect attempt %d failed (%s), retrying…", attempt + 1, e)
                    self._report(detail=f"Network hiccup — retrying ({attempt + 2}/3)…")
                    await asyncio.sleep(2)
            me = await asyncio.wait_for(self.application.bot.get_me(), timeout=20)
            self.username = me.username or ""

            await self.application.start()
            await self.application.updater.start_polling(drop_pending_updates=True)

            self.is_running = True
            handle = f"@{self.username}" if self.username else "the bot"
            log.info("[bold green]Telegram integration active as %s[/bold green]", handle)
            self._report(state="connected", detail=f"Live as {handle} — message it in Telegram.",
                         error="", account=self.username)
        except InvalidToken:
            self._report(state="error", detail="Token rejected",
                         error="Telegram rejected this token. Get a fresh one from @BotFather "
                               "(/mybots → your bot → API Token).")
            await self._teardown()
        except asyncio.TimeoutError:
            self._report(state="error", detail="Timed out",
                         error="Telegram did not respond within 20s. Check your internet "
                               "connection and press RECONNECT.")
            await self._teardown()
        except Conflict:
            self._report(state="error", detail="Another session is polling",
                         error="Another program is already polling this bot token. "
                               "Stop it, then reconnect.")
            await self._teardown()
        except TelegramError as e:
            self._report(state="error", detail="Telegram error", error=str(e))
            await self._teardown()
        except Exception as e:
            log.error("Failed to start Telegram bot: %s", e, exc_info=True)
            self._report(state="error", detail="Could not start", error=str(e))
            await self._teardown()

    async def _teardown(self):
        self.is_running = False
        app, self.application = self.application, None
        if app is None:
            return
        for step in (
            lambda: app.updater.stop() if app.updater and app.updater.running else None,
            app.stop,
            app.shutdown,
        ):
            try:
                result = step()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                pass

    async def stop(self):
        if self.application is None:
            return
        log.info("Stopping Telegram bot…")
        await self._teardown()
        self._report(state="disconnected", detail="Disconnected", error="")
