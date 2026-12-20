"""
Business Builder — outside services, always through the owner's own accounts
(CantoWork Plugins / Composio). Nothing here runs without an approval or an
owner setting that allows it; callers (approvals.py, the employee loop) check
that first.

  gmail_send / gmail_reply / gmail_thread   email from the owner's Gmail
  act(app, intent, payload)                 any other connected app: find the
        best-matching tool for the intent, let the model fill that tool's input
        schema from our payload, run it, and report honestly
"""

from __future__ import annotations

import asyncio
import json

from utils.logger import get_logger

from . import llm

log = get_logger("biz")


def _pm():
    from core.plugins import plugin_manager
    return plugin_manager


def connected(app: str) -> bool:
    try:
        return app in set(_pm().connected_cached())
    except Exception:
        return False


async def is_connected(app: str) -> bool:
    """connected(), but re-asks Composio when the cache says no (it may be stale) — use before real actions."""
    if connected(app):
        return True
    await refresh_connections()
    return connected(app)


async def refresh_connections() -> list[str]:
    try:
        conns = await _pm().connections(force=True)
        return list(conns.keys()) if isinstance(conns, dict) else []
    except Exception:
        return []


async def _run(tool: str, args: dict) -> dict:
    r = await _pm().execute(tool, args)
    if not r.get("successful"):
        raise RuntimeError(str(r.get("error") or "the app refused the request")[:300])
    return r.get("data") or {}


def _find(d, *keys):
    """Pull the first matching key out of a nested Composio response."""
    if isinstance(d, dict):
        for k in keys:
            if d.get(k):
                return d[k]
        for v in d.values():
            r = _find(v, *keys)
            if r:
                return r
    elif isinstance(d, list):
        for v in d:
            r = _find(v, *keys)
            if r:
                return r
    return None


# ── Gmail ────────────────────────────────────────────────────────────────────
async def ensure_fresh():
    """Refresh the connection cache once at start-up so sync connected() checks are right."""
    global _fresh
    if not _fresh:
        _fresh = True
        await refresh_connections()

_fresh = False


async def vercel_deploy(project: str, html: str) -> dict:
    """Deploy one static page to the owner's Vercel as a production deployment (no AI picking the action)."""
    data = await _run("VERCEL_CREATE_NEW_DEPLOYMENT", {"name": project, "target": "production",
                                                        "files": [{"file": "index.html", "data": html}],
                                                        "projectSettings": {"framework": None}})
    url = _find(data, "url", "alias")
    if isinstance(url, list):
        url = url[0] if url else ""
    return {"url": (url if not url or str(url).startswith("http") else "https://" + str(url)), "id": _find(data, "id", "uid"),
            "state": _find(data, "readyState", "status"), "data": data}


async def public_url(project: str, dep: dict) -> str:
    """The address customers can open. Vercel protects deployment-specific links (*-<hash>-<team>.vercel.app)
    behind a Vercel login by default; the project's production address is public."""
    import httpx
    aliases = _find(dep.get("data"), "alias") or []
    cands = [a for a in (aliases if isinstance(aliases, list) else [aliases]) if isinstance(a, str)]
    cands = sorted(cands, key=len) + [f"{project}.vercel.app"]
    marker = None
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as c:
        for _ in range(4):                       # the alias can take a few seconds to point at the new build
            for a in dict.fromkeys(cands):
                u = a if a.startswith("http") else f"https://{a}"
                try:
                    r = await c.get(u)
                except Exception:
                    continue
                login = "vercel.com/login" in str(r.url) or "Log in to Vercel" in r.text or "sso-api" in str(r.url)
                if r.status_code == 200 and not login and len(r.text) > 200:
                    return u
            await asyncio.sleep(4)
    return f"https://{project}.vercel.app"


async def gmail_send(to: str, subject: str, body: str) -> dict:
    data = await _run("GMAIL_SEND_EMAIL", {"recipient_email": to, "subject": subject, "body": body})
    return {"thread_id": _find(data, "threadId", "thread_id"), "message_id": _find(data, "id", "messageId")}


async def gmail_reply(thread_id: str, to: str, body: str) -> dict:
    data = await _run("GMAIL_REPLY_TO_THREAD", {"thread_id": thread_id, "recipient_email": to, "message_body": body})
    return {"message_id": _find(data, "id", "messageId")}


async def gmail_search(query: str, max_results: int = 20) -> list[dict]:
    """Recent messages matching a Gmail search, as [{id, thread_id, from, subject, body, ts}] (newest first)."""
    data = await _run("GMAIL_FETCH_EMAILS", {"query": query, "max_results": max_results, "include_payload": True})
    msgs = _find(data, "messages") or []
    out = []
    for m in msgs if isinstance(msgs, list) else []:
        out.append({
            "id": m.get("messageId") or m.get("id"), "thread_id": m.get("threadId") or m.get("thread_id"),
            "from": m.get("sender") or m.get("from") or "", "subject": m.get("subject") or "",
            "body": m.get("messageText") or m.get("snippet") or "", "ts": m.get("messageTimestamp") or "",
        })
    return out


async def gmail_thread(thread_id: str) -> list[dict]:
    """Messages in a thread as [{from, subject, body, ts, id}] (oldest first)."""
    data = await _run("GMAIL_FETCH_MESSAGE_BY_THREAD_ID", {"thread_id": thread_id})
    msgs = _find(data, "messages") or []
    out = []
    for m in msgs if isinstance(msgs, list) else []:
        out.append({
            "id": m.get("messageId") or m.get("id"),
            "from": m.get("sender") or m.get("from") or "",
            "subject": m.get("subject") or "",
            "body": m.get("messageText") or m.get("snippet")
                    or ((m.get("preview") or {}).get("body") if isinstance(m.get("preview"), dict) else "") or "",
            "ts": m.get("messageTimestamp") or m.get("internalDate") or "",
        })
    return out


# ── any other connected app ──────────────────────────────────────────────────
async def act(app: str, intent: str, payload: dict) -> dict:
    """Do `intent` in a connected `app` with the data in `payload`.
    Returns {"ok", "tool", "data" | "error"}; never pretends it worked."""
    if not connected(app):
        await refresh_connections()          # the cache may be stale (just connected, or a fresh start)
    if not connected(app):
        return {"ok": False, "error": f"{app} isn't connected. Connect it in Plugins first."}
    pm = _pm()
    try:
        tools = await pm.search_tools(intent, apps=[app], limit=6)
    except Exception as e:
        return {"ok": False, "error": f"couldn't list {app}'s actions: {str(e)[:200]}"}
    if not tools:
        return {"ok": False, "error": f"{app} has no action for: {intent}"}
    menu = [{"slug": t.get("tool") or t.get("slug") or t.get("name"), "description": (t.get("description") or "")[:300],
             "input": t.get("input_parameters") or t.get("parameters") or {}} for t in tools]
    try:
        pick = await llm.json_call(
            "Pick the ONE tool that does this job and fill in its input from the data. "
            "Use only fields in that tool's input schema. If no tool fits or required data is missing, "
            'return {"slug": null, "missing": "what is missing"}.\n\n'
            f"JOB: {intent}\nDATA: {json.dumps(payload, ensure_ascii=False)[:6000]}\n"
            f"TOOLS: {json.dumps(menu, ensure_ascii=False)[:12000]}\n\n"
            'Reply as JSON: {"slug": "...", "arguments": {...}}', max_tokens=3000)
    except Exception as e:
        return {"ok": False, "error": f"couldn't plan the {app} action: {str(e)[:200]}"}
    slug = (pick or {}).get("slug")
    if slug and slug not in {m["slug"] for m in menu}:      # the model invented a name: don't run it
        return {"ok": False, "error": f"{app} has no action called {slug}"}
    if not slug:
        return {"ok": False, "error": (pick or {}).get("missing") or f"no {app} action fits"}
    try:
        data = await _run(slug, (pick or {}).get("arguments") or {})
        return {"ok": True, "tool": slug, "data": data}
    except Exception as e:
        return {"ok": False, "tool": slug, "error": str(e)[:300]}
