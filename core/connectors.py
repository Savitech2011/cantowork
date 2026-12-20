"""
CantoWork Agent — Connector Manager

Single source of truth for every bridge between CantoWork and the outside world.

Two families of connectors live here:

  • LIVE BRIDGES  (whatsapp, slack, discord, telegram) — long-lived sessions owned by
    the orchestrator. They report their state here as it changes, so the HUD
    always shows the real thing instead of a guess.

Account integrations (Gmail, Google Workspace, GitHub, Slack, Notion,
Spotify, …) moved to the Plugins library — see core/plugins.py.

The manager owns:
  - persisted settings (data/connectors.json): enable flags + tokens, so a
    connector that was on before a restart comes back on by itself
  - a real state machine per connector, with a human-readable detail line and
    the last error, so failures are visible instead of silent
  - connect / disconnect / reset commands used by the connectors HUD
  - live push to every HUD listening on /ws/connectors
"""

import asyncio
import json
import os
import time

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)


# ── States ────────────────────────────────────────────────────────────────
DISCONNECTED = "disconnected"   # off, by choice
CONNECTING = "connecting"       # handshake in flight
AWAITING_QR = "awaiting_qr"     # WhatsApp: QR is on screen, waiting for scan
CONNECTED = "connected"         # live, messages flow
ERROR = "error"                 # tried and failed — `error` says why

_SETTINGS_FILE = "connectors.json"


class ConnectorManager:
    """Owns connector state, settings and the connect/disconnect commands."""

    # Live bridges, in HUD display order.
    LIVE = ("whatsapp", "slack", "discord", "telegram")

    # Account links (OAuth apps) now live in the Plugins library
    # (core/plugins.py). Kept as an empty map so the link code paths stay inert.
    LINKS: dict = {}

    META = {
        "whatsapp": {
            "label": "WhatsApp",
            "icon": "🟢",
            "kind": "live",
            "auth": "qr",
            "desc": "Scan the QR with WhatsApp → Linked devices. "
                    "Message yourself (Message Yourself / Note to Self) and CantoWork replies there.",
        },
        "discord": {
            "label": "Discord",
            "icon": "🎮",
            "kind": "live",
            "auth": "token",
            "token_label": "Bot token",
            "token_help": "discord.com/developers → your app → Bot → Reset Token. "
                          "Turn ON the MESSAGE CONTENT INTENT on the same page.",
            "desc": "DM the bot, or @mention it in a server channel. Only people you allow here can use it.",
        },
        "slack": {
            "label": "Slack",
            "icon": "#",
            "kind": "live",
            "auth": "token",
            "token_label": "Bot token (xoxb-…)",
            "token_help": "OAuth & Permissions → Bot User OAuth Token.",
            "token2_label": "App token (xapp-…)",
            "token2_help": "Basic Information → App-Level Tokens → Generate, with the connections:write scope.",
            "setup": "slack",
            "desc": "DM the bot, or @mention it in a channel (it answers in a thread). Only people you "
                    "allow here can use it. Approval cards come with Allow / Deny buttons.",
        },
        "telegram": {
            "label": "Telegram",
            "icon": "✈",
            "kind": "live",
            "auth": "token",
            "token_label": "Bot token",
            "token_help": "Open @BotFather in Telegram → /newbot → copy the token it gives you.",
            "desc": "Message the bot directly in Telegram. Only people you allow here can use it.",
        },
    }

    def __init__(self, orchestrator):
        self.orchestrator = orchestrator
        self.settings_path = os.path.join(get_data_dir(), _SETTINGS_FILE)
        self.settings = self._load_settings()

        # Live state for the bridge connectors.
        self._state: dict[str, dict] = {
            cid: {
                "state": DISCONNECTED,
                "detail": "Not connected",
                "error": "",
                "account": "",
                "qr": "",           # data: URI, WhatsApp only
                "qr_expires": 0,    # epoch seconds
                "updated": time.time(),
            }
            for cid in self.LIVE
        }
        # Recent senders a bot ignored (not on the allowed list), newest last.
        self._pending: dict[str, list[dict]] = {}

    # ── Settings ─────────────────────────────────────────────────────────
    def _load_settings(self) -> dict:
        try:
            if os.path.exists(self.settings_path):
                with open(self.settings_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
        except Exception as e:
            log.warning("Could not read %s: %s", _SETTINGS_FILE, e)
        return {}

    def _save_settings(self):
        try:
            with open(self.settings_path, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=2)
        except Exception as e:
            log.error("Could not save %s: %s", _SETTINGS_FILE, e)

    def get(self, cid: str, key: str, default=None):
        return self.settings.get(cid, {}).get(key, default)

    def set(self, cid: str, key: str, value):
        self.settings.setdefault(cid, {})[key] = value
        self._save_settings()

    def is_enabled(self, cid: str) -> bool:
        """Enabled by the HUD toggle, falling back to the .env flag."""
        stored = self.get(cid, "enabled")
        if stored is not None:
            return bool(stored)
        import config
        return bool(getattr(config, f"ENABLE_{cid.upper()}", False))

    # ── Who may use a bot ────────────────────────────────────────────────
    # A Slack / Discord / Telegram bot can be messaged by anyone who finds it, so it
    # only runs for people the owner allowed in the Connectors panel. Anyone
    # else is ignored: nothing is saved, nothing runs, nothing is sent back.
    # (WhatsApp needs none of this — it only ever answers your own
    # "Message yourself" chat.)
    def allowed_senders(self, cid: str) -> list[dict]:
        return [s for s in (self.get(cid, "allowed") or []) if isinstance(s, dict) and s.get("id")]

    def sender_allowed(self, cid: str, sender_id) -> bool:
        sid = str(sender_id)
        return any(s["id"] == sid for s in self.allowed_senders(cid))

    def note_blocked(self, cid: str, sender_id, label: str = ""):
        """Someone not on the list messaged the bot: show them in the panel
        so the owner can allow themselves with one click."""
        sid, label = str(sender_id), (label or str(sender_id))[:80]
        pending = self._pending.setdefault(cid, [])
        first = not any(p["id"] == sid for p in pending)
        pending[:] = [p for p in pending if p["id"] != sid][-7:] + [{"id": sid, "label": label, "at": time.time()}]
        name = self.META.get(cid, {}).get("label", cid.title())
        log.info("%s: ignored a message from %s (not on the allowed list)", name, label)
        self.report(cid, detail=f"Ignored a message from {label} — not on your allowed list")
        if first:
            try:
                from core import desktop_notify
                desktop_notify.show(f"{name}: {label} tried to use CantoWork",
                                    "CantoWork ignored it. If that was you, allow it in Connectors.",
                                    tag=f"cw-sender-{cid}")
            except Exception:
                pass

    def allow_sender(self, cid: str, sender_id, label: str = ""):
        sid = str(sender_id)
        pend = next((p for p in self._pending.get(cid, []) if p["id"] == sid), None)
        label = (label or (pend or {}).get("label") or sid)[:80]
        allowed = [s for s in self.allowed_senders(cid) if s["id"] != sid] + [{"id": sid, "label": label}]
        self.set(cid, "allowed", allowed)
        self._pending[cid] = [p for p in self._pending.get(cid, []) if p["id"] != sid]
        self._push()

    def forget_sender(self, cid: str, sender_id):
        """Remove someone from the allowed list, or dismiss a pending request."""
        sid = str(sender_id)
        self.set(cid, "allowed", [s for s in self.allowed_senders(cid) if s["id"] != sid])
        self._pending[cid] = [p for p in self._pending.get(cid, []) if p["id"] != sid]
        self._push()

    def token(self, cid: str) -> str:
        """Token from the HUD, falling back to .env. HUD value wins."""
        stored = (self.get(cid, "token") or "").strip()
        if stored:
            return stored
        import config
        return (getattr(config, f"{cid.upper()}_TOKEN", "") or "").strip()

    def set_token(self, cid: str, token: str):
        self.set(cid, "token", (token or "").strip())

    def token2(self, cid: str) -> str:
        """Second secret some bridges need (Slack's app-level token)."""
        stored = (self.get(cid, "token2") or "").strip()
        if stored:
            return stored
        import config
        return (getattr(config, f"{cid.upper()}_APP_TOKEN", "") or "").strip()

    def set_token2(self, cid: str, token: str):
        self.set(cid, "token2", (token or "").strip())

    def _has_tokens(self, cid: str) -> bool:
        meta = self.META.get(cid, {})
        if meta.get("auth") != "token":
            return True
        return bool(self.token(cid)) and (not meta.get("token2_label") or bool(self.token2(cid)))

    # ── State reporting (called by the integrations) ─────────────────────
    def report(self, cid: str, state: str | None = None, detail: str | None = None,
               error: str | None = None, account: str | None = None,
               qr: str | None = None, qr_ttl: int | None = None):
        """Update a connector's live state and push it to every HUD.

        Only the fields you pass are changed, so an integration can update its
        detail line without clobbering the QR, and vice versa.
        """
        st = self._state.get(cid)
        if st is None:
            return

        if state is not None:
            st["state"] = state
            # Leaving the QR flow invalidates any QR still on screen.
            if state != AWAITING_QR:
                st["qr"] = ""
                st["qr_expires"] = 0
            # A clean state clears the previous failure.
            if state in (CONNECTED, CONNECTING, DISCONNECTED) and error is None:
                st["error"] = ""
        if detail is not None:
            st["detail"] = detail
        if error is not None:
            st["error"] = error
        if account is not None:
            st["account"] = account
        if qr is not None:
            st["qr"] = qr
            st["qr_expires"] = time.time() + (qr_ttl or 20)

        st["updated"] = time.time()
        self._push()

    def _push(self):
        """Fire-and-forget broadcast to /ws/connectors listeners."""
        try:
            from core.web_server import broadcast_connectors
        except Exception:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        loop.create_task(broadcast_connectors({"type": "connectors", "connectors": self.snapshot()}))

    # ── Snapshot for the API ─────────────────────────────────────────────
    def _link_status(self, cid: str) -> dict:
        """An OAuth skill is connected when it has a token file on disk."""
        skill_name, token_file, label = self.LINKS[cid]

        skill = (self.orchestrator.skills or {}).get(skill_name) if self.orchestrator else None
        if skill is None:
            # Nothing to link against — say so rather than pretending it's live.
            return {
                "state": ERROR,
                "detail": "Skill not loaded",
                "error": f"The {label} skill did not load in this CantoWork session. "
                         "Check the startup logs.",
                "account": "",
                "qr": "",
                "configured": False,
            }

        try:
            from core.auth import auth_manager
            path = auth_manager.get_user_data_path(token_file)
            if os.path.exists(path) and os.path.getsize(path) > 2:
                return {
                    "state": CONNECTED, "detail": "Account linked", "error": "",
                    "account": "", "qr": "", "configured": True,
                }
        except Exception as e:
            return {
                "state": ERROR, "detail": "Could not read token file", "error": str(e),
                "account": "", "qr": "", "configured": True,
            }

        return {
            "state": DISCONNECTED, "detail": "Not linked", "error": "",
            "account": "", "qr": "", "configured": True,
        }

    def snapshot(self) -> list[dict]:
        out = []

        for cid in self.LIVE:
            st = dict(self._state[cid])
            meta = self.META[cid]

            # Drop an expired QR so the HUD never shows a dead code.
            if st.get("qr") and st.get("qr_expires", 0) < time.time():
                st["qr"] = ""

            needs_token = meta.get("auth") == "token"
            has_token = bool(self.token(cid)) if needs_token else True

            out.append({
                "id": cid,
                "name": meta["label"],
                "icon": meta["icon"],
                "kind": "live",
                "auth": meta["auth"],
                "desc": meta["desc"],
                "token_label": meta.get("token_label", ""),
                "token_help": meta.get("token_help", ""),
                "token2_label": meta.get("token2_label", ""),
                "token2_help": meta.get("token2_help", ""),
                "has_token2": bool(self.token2(cid)) if meta.get("token2_label") else False,
                "setup": meta.get("setup", ""),
                "cards": bool(self.get(cid, "cards", True)) if meta.get("setup") == "slack" else None,
                "enabled": self.is_enabled(cid),
                # `configured` = operable at all. A bridge always is; a missing
                # token is reported through has_token so the UI can prompt.
                "configured": True,
                "has_token": has_token,
                "state": st["state"],
                "detail": st["detail"],
                "error": st["error"],
                "account": st["account"],
                "qr": st["qr"],
                "qr_expires": st.get("qr_expires", 0),
                "allowed": self.allowed_senders(cid) if needs_token else [],
                "pending": list(self._pending.get(cid, [])) if needs_token else [],
            })

        for cid in self.LINKS:
            meta = self.META[cid]
            ls = self._link_status(cid)
            out.append({
                "id": cid,
                "name": meta["label"],
                "icon": meta["icon"],
                "kind": "link",
                "auth": "oauth",
                "desc": meta["desc"],
                "token_label": "",
                "token_help": "",
                "enabled": ls["state"] == CONNECTED,
                "configured": ls["configured"],
                "has_token": ls["state"] == CONNECTED,
                "state": ls["state"],
                "detail": ls["detail"],
                "error": ls["error"],
                "account": ls["account"],
                "qr": "",
                "qr_expires": 0,
            })

        return out

    # ── Commands ─────────────────────────────────────────────────────────
    def _bridge(self, cid: str):
        return getattr(self.orchestrator, cid, None)

    async def connect(self, cid: str) -> dict:
        """Turn a connector on. Returns {success, message}."""
        if cid in self.LINKS:
            return await self._connect_link(cid)

        bridge = self._bridge(cid)
        if bridge is None:
            return {"success": False, "message": f"Unknown connector '{cid}'."}

        meta = self.META[cid]
        if not self._has_tokens(cid):
            need = meta.get("token_label", "token") if not self.token(cid) else meta.get("token2_label", "token")
            msg = f"No {need} set for {meta['label']}."
            self.report(cid, state=ERROR, detail="Token required", error=msg)
            return {"success": False, "message": msg}

        try:
            await bridge.start()
        except Exception as e:
            self.report(cid, state=ERROR, detail="Failed to start", error=str(e))
            return {"success": False, "message": str(e)}

        st = self._state[cid]
        ok = st["state"] != ERROR
        # Only remember the connector as "on" once it actually came up —
        # otherwise a one-off failed attempt haunts every future boot.
        if ok:
            self.set(cid, "enabled", True)
        return {"success": ok, "message": st["error"] or st["detail"]}

    async def disconnect(self, cid: str) -> dict:
        if cid in self.LINKS:
            return await self._disconnect_link(cid)

        bridge = self._bridge(cid)
        if bridge is None:
            return {"success": False, "message": f"Unknown connector '{cid}'."}

        self.set(cid, "enabled", False)
        try:
            await bridge.stop()
        except Exception as e:
            log.warning("%s stop error: %s", cid, e)
        self.report(cid, state=DISCONNECTED, detail="Disconnected", error="")
        return {"success": True, "message": f"{self.META[cid]['label']} disconnected."}

    async def reset(self, cid: str) -> dict:
        """Forget the session and start over (WhatsApp: unlink + new QR)."""
        bridge = self._bridge(cid)
        if bridge is None:
            return {"success": False, "message": f"Unknown connector '{cid}'."}
        if not hasattr(bridge, "reset_session"):
            return await self.connect(cid)

        self.set(cid, "enabled", True)
        try:
            await bridge.reset_session()
        except Exception as e:
            self.report(cid, state=ERROR, detail="Reset failed", error=str(e))
            return {"success": False, "message": str(e)}
        return {"success": True, "message": "Session reset — a new QR code is on the way."}

    async def _connect_link(self, cid: str) -> dict:
        """Kick off an OAuth skill's own authenticate flow (opens a browser)."""
        skill_name, _, label = self.LINKS[cid]
        skill = (self.orchestrator.skills or {}).get(skill_name) if self.orchestrator else None
        if skill is None:
            return {"success": False, "message": f"{label} skill is not loaded."}
        try:
            result = await skill.execute(action="authenticate")
        except Exception as e:
            return {"success": False, "message": f"{label} auth failed: {e}"}
        finally:
            self._push()

        ok = bool(getattr(result, "success", False))
        return {
            "success": ok,
            "message": (getattr(result, "data", "") or getattr(result, "error", "")) or
                       (f"{label} connected." if ok else f"{label} auth failed."),
        }

    async def _disconnect_link(self, cid: str) -> dict:
        """Unlink by deleting the stored token."""
        _, token_file, label = self.LINKS[cid]
        try:
            from core.auth import auth_manager
            path = auth_manager.get_user_data_path(token_file)
            if os.path.exists(path):
                os.remove(path)
        except Exception as e:
            return {"success": False, "message": f"Could not remove {label} token: {e}"}
        self._push()
        return {"success": True, "message": f"{label} unlinked."}

    # ── Startup ──────────────────────────────────────────────────────────
    async def autostart(self):
        """Start every bridge the user left enabled. Never raises."""
        for cid in self.LIVE:
            if not self.is_enabled(cid):
                self.report(cid, state=DISCONNECTED, detail="Turned off")
                continue

            meta = self.META[cid]
            if not self._has_tokens(cid):
                self.report(cid, state=ERROR, detail="Token required",
                            error=f"{meta['label']} is enabled but no "
                                  f"{meta.get('token_label', 'token').lower()} is set. "
                                  "Add it in the Connectors panel.")
                continue

            bridge = self._bridge(cid)
            if bridge is None:
                continue
            try:
                await bridge.start()
            except Exception as e:
                log.error("%s autostart failed: %s", cid, e)
                self.report(cid, state=ERROR, detail="Failed to start", error=str(e))
