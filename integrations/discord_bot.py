"""
CantoWork Agent — Discord bridge (discord.py)

Answers direct messages to the bot and @mentions in server channels — only
from people the owner allowed in the Connectors panel.

Login failures used to vanish: the bot was launched with a bare
create_task and is_running was flipped to True before the handshake, so a bad
token or a missing privileged intent looked identical to "connected". Now the
handshake is awaited and every failure mode lands in the Connectors panel with
the actual fix spelled out.
"""

import asyncio
import os

import discord
from discord.ext import commands

from core.engine import trust
from utils.logger import get_logger

log = get_logger(__name__)

_MAX_LEN = 2000  # Discord's per-message character limit


class DiscordIntegration:
    """Discord integration for CantoWork using discord.py."""

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.bot: commands.Bot | None = None
        self.is_running = False
        self._tasks: set[asyncio.Task] = set()   # agent turns in flight
        self._task: asyncio.Task | None = None

    # ── state reporting ──────────────────────────────────────────────────
    def _report(self, **kwargs):
        mgr = getattr(self.orchestrator, "connectors", None)
        if mgr:
            mgr.report("discord", **kwargs)

    @property
    def token(self) -> str:
        mgr = getattr(self.orchestrator, "connectors", None)
        if mgr:
            return mgr.token("discord")
        import config
        return (config.DISCORD_TOKEN or "").strip()

    # ── bot construction ─────────────────────────────────────────────────
    def _build_bot(self) -> commands.Bot:
        intents = discord.Intents.default()
        # message_content is privileged and genuinely required — without it
        # every message arrives with an empty body.
        intents.message_content = True
        # NOTE: members/presences are privileged too and we don't use them.
        # Requesting them only adds a way for startup to fail.

        bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)

        @bot.event
        async def on_ready():
            self.is_running = True
            name = str(bot.user)
            log.info("[bold blue]Discord bot logged in as %s[/bold blue]", name)
            invite = (
                f"https://discord.com/oauth2/authorize?client_id={bot.user.id}"
                "&scope=bot&permissions=274877959168"
            )
            self._report(
                state="connected",
                detail=f"Live as {name} · {len(bot.guilds)} server(s). DM the bot or @mention it.",
                error="",
                account=name,
            )
            log.info("Discord invite link: %s", invite)

        @bot.event
        async def on_disconnect():
            if self.is_running:
                self._report(state="connecting", detail="Reconnecting…")

        @bot.event
        async def on_resumed():
            if self.is_running:
                self._report(state="connected", detail="Reconnected", error="")

        @bot.event
        async def on_message(message: discord.Message):
            try:
                await self._handle_message(bot, message)
            except Exception as e:
                log.error("Discord message handler error: %s", e, exc_info=True)

        return bot

    async def _handle_message(self, bot: commands.Bot, message: discord.Message):
        if message.author.bot or message.author == bot.user:
            return

        is_dm = isinstance(message.channel, discord.DMChannel)
        is_mentioned = bot.user in message.mentions
        if not (is_dm or is_mentioned):
            return

        # Anyone in a server (or anyone who finds the bot) can message it:
        # only people the owner allowed in the Connectors panel reach the
        # agent. Everyone else is ignored — nothing saved, run or sent back.
        mgr = getattr(self.orchestrator, "connectors", None)
        if not mgr or not mgr.sender_allowed("discord", message.author.id):
            if mgr:
                mgr.note_blocked("discord", message.author.id, str(message.author))
            return

        content = message.content
        if is_mentioned:
            for token in (f"<@!{bot.user.id}>", f"<@{bot.user.id}>"):
                content = content.replace(token, "")
        content = content.strip()

        if not content:
            # A bare @mention is still a greeting — don't leave it hanging.
            content = "Hello"

        if not message.content.strip() and not is_dm:
            # Empty body in a guild almost always means the privileged
            # MESSAGE CONTENT INTENT is switched off in the dev portal.
            self._report(
                detail="Message content was empty",
                error="Discord delivered an empty message body — turn ON the "
                      "MESSAGE CONTENT INTENT at discord.com/developers → your app → Bot.",
            )

        log.info("Discord ← %s: %s", message.author, content[:60])
        self._report(detail=f"Handling message from {message.author}…")

        # Long tasks run off the event handler so the gateway keeps flowing.
        task = asyncio.create_task(self._run_turn(message, content))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_turn(self, message: discord.Message, content: str):
        from core import connector_chat

        async def typing():
            await message.channel.typing()        # discord.py 2: one-shot indicator

        async def notify(msg: str):
            await message.channel.send(msg[:_MAX_LEN])

        status = {"msg": None}

        async def progress(text: str, final: bool):
            # one status message, edited as steps finish (core/connector_chat.py)
            if status["msg"] is None:
                if not final:
                    status["msg"] = await message.channel.send(text[:_MAX_LEN])
            else:
                await status["msg"].edit(content=text[:_MAX_LEN])

        typer = await connector_chat.keep_typing(typing)
        try:
            with trust.message_origin(trust.EXTERNAL):
                reply = await connector_chat.run(
                    "discord", str(message.channel.id), content,
                    peer_label=str(message.author) if isinstance(message.channel, discord.DMChannel)
                    else f"#{getattr(message.channel, 'name', message.channel.id)}",
                    notify=notify, progress=progress)
        except Exception as e:
            log.error("Discord brain error: %s", e, exc_info=True)
            reply = connector_chat.ConnectorReply(f"I hit an error processing that: {e}")
        finally:
            typer.cancel()

        text = reply.text
        try:
            for i in range(0, len(text), _MAX_LEN):
                await message.channel.send(text[i:i + _MAX_LEN])
            for f in reply.files:
                if os.path.getsize(f["path"]) > 24 * 1024 * 1024:
                    await message.channel.send(f"{f['name']} is too big for Discord. It's saved at {f['path']}")
                    continue
                await message.channel.send(file=discord.File(f["path"], filename=f["name"]))
            self._report(state="connected", detail=f"Replied to {message.author}", error="")
        except discord.Forbidden:
            self._report(error="Discord blocked the reply — the bot lacks Send Messages "
                               "permission in that channel.")
        except Exception as e:
            log.error("Discord send failed: %s", e, exc_info=True)
            self._report(error=f"Send failed: {e}")

    async def send_message(self, text: str) -> bool:
        """Automations: deliver a result as a DM to the first person on the allowed list."""
        if not self.is_running or self.bot is None:
            raise RuntimeError("Discord isn't connected")
        mgr = getattr(self.orchestrator, "connectors", None)
        allowed = mgr.allowed_senders("discord") if mgr else []
        if not allowed:
            raise RuntimeError("nobody is on the Discord allowed list yet")
        uid = int(allowed[0]["id"])
        user = self.bot.get_user(uid) or await self.bot.fetch_user(uid)
        text = text or " "
        try:
            for i in range(0, len(text), _MAX_LEN):
                await user.send(text[i:i + _MAX_LEN])
        except discord.Forbidden:
            raise RuntimeError(f"{user} doesn't accept DMs from the bot (Discord privacy settings)")
        return True

    # ── lifecycle ────────────────────────────────────────────────────────
    async def start(self):
        if self.is_running:
            return

        token = self.token
        if not token:
            msg = ("No bot token set. discord.com/developers → your app → Bot → "
                   "Reset Token, then paste it here.")
            log.warning("Discord: %s", msg)
            self._report(state="error", detail="Token required", error=msg)
            return

        log.info("Starting Discord bot…")
        self._report(state="connecting", detail="Logging in…", error="")

        self.bot = self._build_bot()
        ready = asyncio.get_running_loop().create_future()

        async def runner():
            try:
                await self.bot.start(token)
            except discord.LoginFailure:
                self._fail(ready, "Discord rejected the token. Copy a fresh one from "
                                  "discord.com/developers → your app → Bot → Reset Token.")
            except discord.PrivilegedIntentsRequired:
                self._fail(ready, "MESSAGE CONTENT INTENT is off. Enable it at "
                                  "discord.com/developers → your app → Bot → "
                                  "Privileged Gateway Intents, then reconnect.")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                self._fail(ready, f"Discord connection failed: {e}")
            finally:
                self.is_running = False
                if not ready.done():
                    ready.set_result(False)

        self._task = asyncio.create_task(runner())

        # Wait for either on_ready or a login failure — no more silent success.
        async def wait_ready():
            await self.bot.wait_until_ready()
            if not ready.done():
                ready.set_result(True)

        waiter = asyncio.create_task(wait_ready())
        try:
            ok = await asyncio.wait_for(asyncio.shield(ready), timeout=30)
        except asyncio.TimeoutError:
            ok = False
            self._report(state="error", detail="Login timed out",
                         error="Discord did not respond within 30s. Check your internet "
                               "connection and the token, then press RECONNECT.")
        finally:
            waiter.cancel()

        if ok:
            log.info("[bold green]Discord integration active[/bold green]")
        else:
            await self._teardown()

    def _fail(self, ready: asyncio.Future, message: str):
        log.error("Discord: %s", message)
        self._report(state="error", detail="Login failed", error=message)
        if not ready.done():
            ready.set_result(False)

    async def _teardown(self):
        self.is_running = False
        if self.bot is not None:
            try:
                await self.bot.close()
            except Exception:
                pass
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        self.bot = None

    async def stop(self):
        if not self.is_running and self.bot is None:
            return
        log.info("Stopping Discord bot…")
        await self._teardown()
        self._report(state="disconnected", detail="Disconnected", error="")
