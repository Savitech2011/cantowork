"""Canto Meetings — HTTP + WebSocket routes (mounted by core/web_server.py)."""

from __future__ import annotations

import asyncio
import os
import time

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse

from .store import TEMPLATES, fmt_time, meetings, speaker_label

router = APIRouter()


def _err(msg: str, code: int = 400):
    return JSONResponse({"error": msg}, status_code=code)


async def _body(request: Request) -> dict:
    try:
        d = await request.json()
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _live():
    from .live import live
    live._ensure()
    return live


@router.get("/api/meetings")
async def m_list():
    lv = _live()
    return {"meetings": [meetings.summary(m) for m in meetings.all()], "live": lv.info(),
            "transcriber": {"state": lv.state, "note": lv.state_note},
            "settings": meetings.settings(), "templates": {k: {"title": v[0], "desc": v[1]} for k, v in TEMPLATES.items()},
            "your_name": meetings.your_name()}


@router.get("/api/meetings/live")
async def m_live():
    return {"live": _live().info()}


@router.get("/api/meetings/devices")
async def m_devices():
    from .capture import list_devices
    return await asyncio.to_thread(list_devices)


@router.post("/api/meetings/settings")
async def m_settings(request: Request):
    return {"settings": meetings.update_settings(await _body(request))}


@router.post("/api/meetings/start")
async def m_start(request: Request):
    d = await _body(request)
    try:
        m = await _live().start(title=str(d.get("title") or ""), template=str(d.get("template") or ""),
                                briefing=d.get("briefing") if isinstance(d.get("briefing"), dict) else None)
    except Exception as e:
        return _err(str(e))
    if d.get("consent_seen"):
        meetings.update_settings({"consent_seen": True})
    return {"meeting": m}


@router.post("/api/meetings/join")
async def m_join(request: Request):
    d = await _body(request)
    try:
        if d.get("standin") and not d.get("ack"):
            return _err("Read and accept the stand-in warning first.")
        m = await _live().join(str(d.get("url") or ""), title=str(d.get("title") or ""),
                               template=str(d.get("template") or ""), standin=bool(d.get("standin")),
                               briefing=d.get("briefing") if isinstance(d.get("briefing"), dict) else None)
    except Exception as e:
        return _err(str(e))
    return {"meeting": meetings.summary(m)}


@router.get("/api/meetings/bot/stats")
async def m_bot_stats():
    bot = _live().bot
    return {"stats": await bot.stats() if bot and bot.page else None}


@router.get("/api/meetings/bot/shot")
async def m_bot_shot():
    """What Canto's browser sees right now (for 'why didn't it get in?')."""
    from fastapi.responses import Response
    bot = _live().bot
    if not bot or not bot.shot:
        return _err("No picture yet.", 404)
    return Response(bot.shot, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/api/meetings/pause")
async def m_pause(request: Request):
    d = await _body(request)
    try:
        m = await _live().pause(bool(d.get("paused", True)))
    except Exception as e:
        return _err(str(e))
    return {"meeting": meetings.summary(m)}


@router.post("/api/meetings/stop")
async def m_stop():
    try:
        m = await _live().stop()
    except Exception as e:
        return _err(str(e))
    return {"meeting": meetings.summary(m) if m else None}


@router.post("/api/meetings/upload")
async def m_upload(request: Request, name: str = "recording", title: str = "", template: str = "",
                   started: float = 0):
    """Raw file body → a new meeting that is transcribed in the background."""
    import os
    import re
    from . import upload as U
    _live()
    ext = os.path.splitext(name)[1].lower()
    if ext not in U.ACCEPT:
        return _err(f"{ext or 'That file'} isn't an audio or video recording Canto can read. "
                    "Try MP3, M4A, WAV, MP4, MOV, WEBM or MKV.")
    m = U.create_from_upload(name, title=title, template=template, started=started or None)
    path = U.upload_dir(m["id"]) / (re.sub(r"[^\w.\-]+", "_", os.path.basename(name))[-90:] or f"recording{ext}")
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > U.MAX_BYTES:
                    raise ValueError("Recordings can be up to 4 GB.")
                f.write(chunk)
        if size < 1000:
            raise ValueError("That file is empty.")
    except Exception as e:
        meetings.delete(m["id"])
        return _err(str(e) if isinstance(e, ValueError) else f"The upload didn't finish ({e}).")
    U.enqueue(m["id"])
    return {"meeting": meetings.summary(m)}


@router.post("/api/meetings/ask")
async def m_ask(request: Request):
    from .ask import ask
    d = await _body(request)
    turn = str(d.get("turn") or "")
    ids = [str(i) for i in (d.get("ids") or [])]

    async def tok(text):
        meetings.emit({"type": "ask_token", "turn": turn, "text": text})
    try:
        r = await ask(str(d.get("question") or ""), ids, on_token=tok if turn else None, history=d.get("history") or [])
    except Exception as e:
        return _err(str(e))
    return r


@router.get("/api/meetings/asks")
async def m_asks():
    return {"asks": meetings.asks()[-60:]}


@router.post("/api/meetings/asks/clear")
async def m_asks_clear():
    from .store import data_root
    (data_root() / "asks.json").unlink(missing_ok=True)
    return {"ok": True}


@router.get("/api/meetings/search")
async def m_search(q: str = "", limit: int = 12):
    from .ask import search
    return {"results": search(q, limit)}


@router.post("/api/meetings/assist")
async def m_assist(request: Request):
    """Live meeting: switch suggested answers / stand-in / take over."""
    lv = _live()
    if not lv.mid or lv.assist is None:
        return _err("No meeting is running.")
    d = await _body(request)
    if d.get("standin"):
        if lv.bot is None or lv.assist.bot is None:
            return _err("Canto can only stand in when it has joined the meeting as a participant.")
        if not d.get("ack"):
            return _err("Read and accept the stand-in warning first.")
        m = meetings.get(lv.mid)
        m.setdefault("assist", {})["acked"] = time.time()
    a = lv.assist.set(**{k: d[k] for k in ("suggest", "standin", "paused") if k in d})
    return {"assist": {k: a[k] for k in ("suggest", "standin", "paused")}}


def _find_suggestion(sid: str):
    lv = _live()
    for m in ([meetings.get(lv.mid)] if lv.mid else []) + meetings.all()[:20]:
        if not m:
            continue
        for s in (m.get("assist") or {}).get("suggestions") or []:
            if s["id"] == sid:
                return m, s
    return None, None


@router.post("/api/meetings/suggestion/{sid}/{action}")
async def m_suggestion(sid: str, action: str):
    lv = _live()
    m, s = _find_suggestion(sid)
    if not s:
        return _err("That suggestion is gone.", 404)
    if action == "say":
        if lv.assist is None or lv.assist.mid != m["id"]:
            return _err("This meeting isn't running any more.")
        try:
            await lv.assist.say(s, by_user=True)
        except Exception as e:
            return _err(str(e))
    elif action in ("dismiss", "used"):
        s["status"] = "dismissed" if action == "dismiss" else "used"
        meetings.save(m)
        meetings.emit({"type": "suggestion", "id": m["id"], "s": s})
    else:
        return _err("Unknown action.")
    return {"s": s}


@router.post("/api/meetings/{mid}/briefing")
async def m_briefing(mid: str, request: Request):
    from .assist import default_briefing
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    d = await _body(request)
    b = default_briefing()
    b.update(m.get("briefing") or {})
    for k in b:
        if k in d:
            b[k] = d[k] if isinstance(b[k], bool) is False else bool(d[k])
    m["briefing"] = b
    meetings.save(m)
    return {"briefing": b}


@router.post("/api/meetings/{mid}/remind")
async def m_remind(mid: str, request: Request):
    """Turn an action item into a CantoWork reminder."""
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    d = await _body(request)
    acts = m["notes"].get("actions") or []
    i = int(d.get("index", -1))
    if not 0 <= i < len(acts):
        return _err("That action item doesn't exist.")
    when = str(d.get("time") or "").strip() or "tomorrow at 9:00 AM"
    skill = None
    try:
        from core import web_server
        skill = getattr(getattr(web_server, "_orchestrator", None), "skills", {}).get("set_reminder")
    except Exception:
        skill = None
    if skill is None:
        from skills.reminder import ReminderSkill
        skill = ReminderSkill()
    r = await skill.execute(message=f"{acts[i]['task']} (from “{m['title']}”)", time=when)
    if not r.success:
        return _err(r.error or "Couldn't set the reminder.")
    acts[i]["reminder"] = when
    meetings.save(m)
    return {"ok": True, "detail": str(r.data)[:200]}


@router.post("/api/meetings/{mid}/followup")
async def m_followup(mid: str):
    from . import notes as N
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    try:
        return await N.followup_email(m)
    except Exception as e:
        return _err(str(e))


@router.post("/api/meetings/{mid}/followup/gmail")
async def m_followup_gmail(mid: str, request: Request):
    """Save the follow-up as a Gmail draft (never sent from here)."""
    d = await _body(request)
    try:
        from core.plugins import plugin_manager as pm
        conns = await pm.connections()
        if "gmail" not in conns:
            return _err("Gmail isn't connected. Connect it in Plugins, or copy the email instead.")
        args = {"recipient_email": str(d.get("to") or "").strip(), "subject": str(d.get("subject") or ""),
                "body": str(d.get("body") or "")}
        if not args["recipient_email"]:
            args.pop("recipient_email")
        r = await pm.execute("GMAIL_CREATE_EMAIL_DRAFT", args)
        if not r.get("successful"):
            return _err(f"Gmail didn't save the draft: {str(r.get('error'))[:200]}")
    except Exception as e:
        return _err(f"Couldn't save the draft: {e}")
    return {"ok": True}


@router.get("/api/meetings/call")
async def m_call():
    """The call you're in right now (if any) — for the 'start listening?' banner."""
    from .detect import watcher
    _live()
    return {"call": watcher.info()}


@router.post("/api/meetings/call/dismiss")
async def m_call_dismiss():
    from .detect import watcher
    watcher.dismiss()
    return {"ok": True}


@router.get("/api/meetings/zoom-recordings")
async def m_zoom_recordings():
    from . import imports as I
    return {"folder": str(I.zoom_folder()), "exists": I.zoom_folder().is_dir(),
            "pending": [p.name for p in I.pending()][:30]}


@router.post("/api/meetings/zoom-recordings/import")
async def m_zoom_import():
    """Import the recordings that are already in the folder (the user asked for the backlog)."""
    from . import imports as I
    try:
        ids = await I.scan_once()
    except Exception as e:
        return _err(str(e))
    return {"started": ids}


@router.get("/api/meetings/voices")
async def m_voices():
    from . import voices as V
    return {"voices": V.status(), "known": sorted(V._known().keys()), "enabled": V.enabled()}


@router.post("/api/meetings/voices/{action}")
async def m_voices_action(action: str):
    from . import voices as V
    if action == "install":
        return {"voices": V.start_install()}
    if action == "remove":
        return {"voices": V.remove()}
    if action == "forget":
        V.forget_all()
        return {"ok": True}
    if action in ("on", "off"):
        if action == "on" and not V.installed():
            return _err("Download voice separation first.")
        meetings.update_settings({"voice_separation": action == "on"})
        return {"voices": V.status(), "enabled": V.enabled()}
    return _err("Unknown action.")


@router.post("/api/meetings/{mid}/speaker")
async def m_speaker(mid: str, request: Request):
    """Rename a speaker everywhere in a meeting ("Speaker 2" → "Priya"), optionally remembering the voice."""
    from . import voices as V
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    d = await _body(request)
    old, new = str(d.get("old") or ""), str(d.get("new") or "").strip()
    if not old or not new:
        return _err("Give the new name.")
    n = V.rename(m, old, new, bool(d.get("remember")))
    if not n:                                   # caption names / manual labels: plain rename
        for s in m["segments"]:
            if s.get("who") == old:
                s["who"] = new
                n += 1
        meetings.save(m)
    meetings.emit_meeting(m)
    return {"renamed": n}


@router.get("/api/meetings/calendar")
async def m_calendar(force: int = 0):
    from . import calendar as C
    try:
        return await C.upcoming(force=bool(force))
    except Exception as e:
        return {"apps": [], "events": [], "error": str(e)[:200]}


@router.post("/api/meetings/calendar/auto")
async def m_calendar_auto(request: Request):
    from . import calendar as C
    d = await _body(request)
    r = C.set_auto(event_id=str(d.get("event_id") or ""), title=str(d.get("title") or ""), on=bool(d.get("on", True)))
    return {"rules": {"events": r["events"], "titles": r["titles"]}}


@router.get("/api/meetings/{mid}")
async def m_get(mid: str):
    m = meetings.get(mid)
    if not m:
        return _err("That meeting doesn't exist any more.", 404)
    return {"meeting": {k: v for k, v in m.items() if not k.startswith("_")}}


@router.patch("/api/meetings/{mid}")
async def m_patch(mid: str, request: Request):
    m = meetings.update(mid, await _body(request))
    if not m:
        return _err("That meeting doesn't exist any more.", 404)
    return {"meeting": meetings.summary(m)}


@router.post("/api/meetings/{mid}/action")
async def m_action_toggle(mid: str, request: Request):
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    d = await _body(request)
    i = int(d.get("index", -1))
    acts = m["notes"].get("actions") or []
    if 0 <= i < len(acts):
        acts[i]["done"] = bool(d.get("done"))
        meetings.save(m)
    return {"actions": acts}


@router.post("/api/meetings/{mid}/segment")
async def m_segment_edit(mid: str, request: Request):
    """Fix a transcript line (text or who said it)."""
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    d = await _body(request)
    for s in m["segments"]:
        if s["id"] == d.get("seg"):
            if "text" in d:
                s["text"] = str(d["text"]).strip()
            if "who" in d:
                s["who"] = str(d["who"]).strip()[:60]
            meetings.save(m)
            meetings.emit({"type": "segment_update", "id": mid, "seg": s})
            return {"seg": s}
    return _err("That line doesn't exist any more.", 404)


@router.post("/api/meetings/{mid}/notes")
async def m_regen(mid: str):
    from . import notes
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    if m.get("status") in ("live", "paused"):
        asyncio.get_running_loop().create_task(notes.rolling(m))
        return {"ok": True, "rolling": True}
    asyncio.get_running_loop().create_task(notes.final(m))
    return {"ok": True}


@router.post("/api/meetings/{mid}/chat/clear")
async def m_chat_clear(mid: str):
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    m["chat"] = []
    meetings.save(m)
    return {"ok": True}


@router.delete("/api/meetings/{mid}")
async def m_delete(mid: str):
    lv = _live()
    if lv.mid == mid:
        return _err("Stop the recording before deleting this meeting.")
    return {"ok": meetings.delete(mid)}


@router.get("/api/meetings/{mid}/export")
async def m_export(mid: str, fmt: str = "md"):
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    n = m.get("notes") or {}
    when = time.strftime("%A %d %B %Y, %H:%M", time.localtime(m.get("started") or 0))
    lines = [f"# {m['title']}", "", f"{when} · {fmt_time(m.get('duration') or 0)}" + (f" · {m['app']}" if m.get("app") else ""), ""]
    if fmt != "txt":
        if n.get("summary"):
            lines += ["## Summary", "", n["summary"], ""]
        if n.get("decisions"):
            lines += ["## Decisions", ""] + [f"- {x}" for x in n["decisions"]] + [""]
        if n.get("actions"):
            lines += ["## Action items", ""] + [
                f"- [{'x' if a.get('done') else ' '}] {a['task']}" + (f" — {a['owner']}" if a.get("owner") else "")
                + (f" (due {a['due']})" if a.get("due") else "") for a in n["actions"]] + [""]
        if n.get("questions"):
            lines += ["## Open questions", ""] + [f"- {x}" for x in n["questions"]] + [""]
        if m.get("user_notes"):
            lines += ["## My notes", "", m["user_notes"], ""]
        lines += ["## Transcript", ""]
    for s in m["segments"]:
        lines.append(f"[{fmt_time(s['t0'])}] {speaker_label(m, s)}: {s['text']}")
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in m["title"])[:60].strip() or "meeting"
    ext = "txt" if fmt == "txt" else "md"
    return PlainTextResponse("\n".join(lines), headers={"Content-Disposition": f'attachment; filename="{safe}.{ext}"'})


@router.post("/api/meetings/{mid}/to-notebook")
async def m_to_notebook(mid: str):
    """Send the transcript + notes to Canto Notebook as a new notebook with one text source."""
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    try:
        from core.notebook.store import notebooks
        notebooks.load()
        text = (await m_export(mid, "md")).body.decode("utf-8")
        nb = notebooks.create(title=m["title"], emoji="🎙️")
        notebooks.add_text(nb["id"], text, title=f"Meeting: {m['title']}", origin="Canto Meetings")
        return {"notebook": nb["id"]}
    except Exception as e:
        return _err(f"Couldn't create the notebook: {e}")


@router.post("/api/meetings/{mid}/to-business")
async def m_to_business(mid: str, request: Request):
    """Put a meeting's notes into a Business Builder business: the notes (summary, decisions, action items —
    not the transcript) as a Library doc, each decision as a business memory note, and the action items the
    user picked as tasks for Canto."""
    from core import business_context as bc
    m = meetings.get(mid)
    if not m:
        return _err("Not found", 404)
    try:
        body = await request.json()
    except Exception:
        body = {}
    biz = str(body.get("biz") or "")
    n = m.get("notes") or {}
    if not n.get("summary"):
        return _err("This meeting has no notes yet.")
    when = time.strftime("%A %d %B %Y", time.localtime(m.get("started") or 0))
    lines = [f"# {m['title']}", "", f"Meeting on {when} · {fmt_time(m.get('duration') or 0)}", "", "## Summary", "", n["summary"], ""]
    if n.get("decisions"):
        lines += ["## Decisions", ""] + [f"- {x}" for x in n["decisions"]] + [""]
    if n.get("actions"):
        lines += ["## Action items", ""] + [f"- [{'x' if a.get('done') else ' '}] {a['task']}" + (f" — {a['owner']}" if a.get("owner") else "")
                                           + (f" (due {a['due']})" if a.get("due") else "") for a in n["actions"]] + [""]
    if n.get("questions"):
        lines += ["## Open questions", ""] + [f"- {x}" for x in n["questions"]] + [""]
    folder = meetings.audio_dir(mid)
    safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in m["title"])[:60].strip() or "meeting"
    path = os.path.join(str(folder), f"{safe} notes.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    res = await bc.send_to_business("file", {"path": path, "title": f"Meeting notes: {m['title']}"[:120]}, biz=biz, actor="meetings")
    if not res.get("ok"):
        return JSONResponse(res, status_code=400)
    biz = res.get("business") or biz
    decisions = 0
    if body.get("decisions", True):
        for d in (n.get("decisions") or [])[:12]:
            r = await bc.send_to_business("note", {"text": f"Decided in '{m['title']}' ({when}): {d}", "type": "decision"},
                                          biz=biz, actor="meetings")
            decisions += bool(r.get("ok"))
    tasks = 0
    acts = n.get("actions") or []
    for i in body.get("tasks") or []:
        try:
            a = acts[int(i)]
        except (ValueError, TypeError, IndexError):
            continue
        r = await bc.send_to_business("task", {"title": a["task"]}, biz=biz, actor="meetings")
        tasks += bool(r.get("ok"))
    return {"ok": True, "business": biz, "message": res.get("message", ""), "decisions": decisions, "tasks": tasks}


@router.websocket("/ws/meetings")
async def ws_meetings(websocket: WebSocket):
    await websocket.accept()
    lv = _live()
    meetings.clients.add(websocket)
    try:
        await websocket.send_json({"type": "live", "live": lv.info()})
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        meetings.clients.discard(websocket)
