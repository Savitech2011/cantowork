"""
CantoWork Workbench — Discord server tools

Reads and manages the Discord servers CantoWork's own bot is in, using the
same bot token as the Discord connector. Reading and posting are direct;
anything that removes people or content (kick, ban, timeout, deleting
messages or channels) needs the user's confirmation first.
"""

import datetime

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok

_API = "https://discord.com/api/v10"

_DESTRUCTIVE = {"kick", "ban", "timeout", "delete_message", "delete_channel", "remove_role"}
_CHANNEL_TYPES = {0: "text", 2: "voice", 4: "category", 5: "announcement", 13: "stage",
                  15: "forum", 16: "media"}


class DiscordTool(WorkbenchTool):
    tool_name = "discord"
    confirmable = True
    summary = ("Work with the Discord servers CantoWork's bot is in: list servers, "
               "channels, members and roles; read recent messages; send, reply, react, "
               "pin and create threads or channels; manage roles; and moderate (kick, "
               "ban, timeout, delete). Moderation and deleting need the user's OK.")
    params = {
        "action": {"type": "string", "enum": [
            "servers", "channels", "read", "send", "reply", "react", "pin", "create_thread",
            "create_channel", "members", "roles", "add_role", "remove_role",
            "kick", "ban", "timeout", "delete_message", "delete_channel"]},
        "server_id": {"type": "string"},
        "channel_id": {"type": "string"},
        "message_id": {"type": "string"},
        "user_id": {"type": "string"},
        "role_id": {"type": "string"},
        "text": {"type": "string", "description": "Message text, emoji for react, or name for "
                                                  "create_thread/create_channel."},
        "limit": {"type": "integer", "description": "read/members: how many (default 30, max 100)."},
        "minutes": {"type": "integer", "description": "timeout: length in minutes (max 40320)."},
        "reason": {"type": "string", "description": "Shown in the server's audit log."},
    }
    required = ["action"]

    async def run(self, confirmed, progress, action: str = "", server_id: str = "",
                  channel_id: str = "", message_id: str = "", user_id: str = "",
                  role_id: str = "", text: str = "", limit: int = 30, minutes: int = 10,
                  reason: str = "", **_):
        token = runtime.discord_token()
        if not token:
            return fail("Discord isn't connected. Add the bot token in Connectors first.")
        if action in _DESTRUCTIVE and not confirmed:
            return fail(f"Needs confirmation: '{action}' can't be undone. Tell the user exactly "
                        "what will happen (who/what, which server) and only call again with "
                        "user_confirmed=true after they agree.")

        import httpx
        headers = {"Authorization": f"Bot {token}", "User-Agent": "CantoWork"}
        if reason:
            headers["X-Audit-Log-Reason"] = reason[:400]
        n = max(1, min(int(limit or 30), 100))

        async with httpx.AsyncClient(base_url=_API, headers=headers, timeout=30) as c:
            async def call(method, path, **kw):
                r = await c.request(method, path, **kw)
                if r.status_code == 429:
                    raise RuntimeError("Discord rate limit hit — try again in a few seconds.")
                if r.status_code >= 400:
                    try:
                        msg = r.json().get("message", r.text)
                    except ValueError:
                        msg = r.text
                    raise RuntimeError(f"Discord said {r.status_code}: {msg[:300]}")
                return r.json() if r.content else {}

            def need(**vals):
                missing = [k for k, v in vals.items() if not v]
                if missing:
                    raise ValueError(f"{action} needs {', '.join(missing)}.")

            try:
                if action == "servers":
                    guilds = await call("GET", "/users/@me/guilds")
                    return ok("\n".join(f"{g['id']}  {g['name']}" for g in guilds) or "The bot isn't in any server.")

                if action == "channels":
                    need(server_id=server_id)
                    chans = await call("GET", f"/guilds/{server_id}/channels")
                    chans.sort(key=lambda ch: (ch.get("parent_id") or "", ch.get("position", 0)))
                    return ok("\n".join(f"{ch['id']}  #{ch['name']} ({_CHANNEL_TYPES.get(ch['type'], ch['type'])})"
                                        for ch in chans))

                if action == "read":
                    need(channel_id=channel_id)
                    msgs = await call("GET", f"/channels/{channel_id}/messages", params={"limit": n})
                    lines = []
                    for m in reversed(msgs):
                        when = m["timestamp"][:16].replace("T", " ")
                        extra = f" [+{len(m['attachments'])} attachment(s)]" if m.get("attachments") else ""
                        lines.append(f"{m['id']} {when} {m['author'].get('global_name') or m['author']['username']}: "
                                     f"{m.get('content', '')}{extra}")
                    return ok(runtime.clip("\n".join(lines)) or "No messages.")

                if action in ("send", "reply"):
                    need(channel_id=channel_id, text=text)
                    body = {"content": text[:2000]}
                    if action == "reply":
                        need(message_id=message_id)
                        body["message_reference"] = {"message_id": message_id}
                    m = await call("POST", f"/channels/{channel_id}/messages", json=body)
                    return ok(f"Sent (message {m.get('id')}).")

                if action == "react":
                    need(channel_id=channel_id, message_id=message_id, text=text)
                    from urllib.parse import quote
                    await call("PUT", f"/channels/{channel_id}/messages/{message_id}/reactions/{quote(text)}/@me")
                    return ok("Reacted.")

                if action == "pin":
                    need(channel_id=channel_id, message_id=message_id)
                    await call("PUT", f"/channels/{channel_id}/pins/{message_id}")
                    return ok("Pinned.")

                if action == "create_thread":
                    need(channel_id=channel_id, text=text)
                    path = (f"/channels/{channel_id}/messages/{message_id}/threads" if message_id
                            else f"/channels/{channel_id}/threads")
                    body = {"name": text[:100]}
                    if not message_id:
                        body["type"] = 11
                    t = await call("POST", path, json=body)
                    return ok(f"Created thread #{t.get('name')} ({t.get('id')}).")

                if action == "create_channel":
                    need(server_id=server_id, text=text)
                    ch = await call("POST", f"/guilds/{server_id}/channels", json={"name": text[:100], "type": 0})
                    return ok(f"Created #{ch.get('name')} ({ch.get('id')}).")

                if action == "members":
                    need(server_id=server_id)
                    mem = await call("GET", f"/guilds/{server_id}/members", params={"limit": n})
                    return ok("\n".join(f"{m['user']['id']}  {m.get('nick') or m['user'].get('global_name') or m['user']['username']}"
                                        f"  roles={len(m.get('roles', []))}" for m in mem))

                if action == "roles":
                    need(server_id=server_id)
                    roles = await call("GET", f"/guilds/{server_id}/roles")
                    roles.sort(key=lambda r: -r.get("position", 0))
                    return ok("\n".join(f"{r['id']}  {r['name']}" for r in roles))

                if action in ("add_role", "remove_role"):
                    need(server_id=server_id, user_id=user_id, role_id=role_id)
                    await call("PUT" if action == "add_role" else "DELETE",
                               f"/guilds/{server_id}/members/{user_id}/roles/{role_id}")
                    return ok("Role added." if action == "add_role" else "Role removed.")

                if action == "kick":
                    need(server_id=server_id, user_id=user_id)
                    await call("DELETE", f"/guilds/{server_id}/members/{user_id}")
                    return ok("Kicked.")

                if action == "ban":
                    need(server_id=server_id, user_id=user_id)
                    await call("PUT", f"/guilds/{server_id}/bans/{user_id}", json={})
                    return ok("Banned.")

                if action == "timeout":
                    need(server_id=server_id, user_id=user_id)
                    mins = max(1, min(int(minutes or 10), 40320))
                    until = (datetime.datetime.now(datetime.timezone.utc)
                             + datetime.timedelta(minutes=mins)).isoformat()
                    await call("PATCH", f"/guilds/{server_id}/members/{user_id}",
                               json={"communication_disabled_until": until})
                    return ok(f"Timed out for {mins} minute(s).")

                if action == "delete_message":
                    need(channel_id=channel_id, message_id=message_id)
                    await call("DELETE", f"/channels/{channel_id}/messages/{message_id}")
                    return ok("Message deleted.")

                if action == "delete_channel":
                    need(channel_id=channel_id)
                    await call("DELETE", f"/channels/{channel_id}")
                    return ok("Channel deleted.")
            except ValueError as e:
                return fail(str(e))

        return fail(f"Unknown action '{action}'.")
