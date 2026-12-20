"""Business Builder — HTTP and WebSocket routes (mounted by core/web_server.py)."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import mimetypes
import os

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from . import store as st
from .manager import manager, DEFAULT_POLICY, OWNER_ONLY

router = APIRouter()


def _err(msg: str, code: int = 400):
    return JSONResponse({"error": msg}, status_code=code)


def _emp(biz_id: str):
    manager.ensure_running()
    return manager.employee(biz_id)


class CreateReq(BaseModel):
    mode: str
    text: str = ""
    constraints: dict = {}


class PolicyReq(BaseModel):
    policy: dict = {}
    settings: dict = {}


class Body(BaseModel):
    model_config = {"extra": "allow"}


@router.get("/api/biz")
async def biz_list():
    manager.ensure_running()
    return {"businesses": manager.overview(), "modes": ["idea", "website", "surprise"]}


@router.get("/api/biz/models")
async def biz_models():
    from . import llm
    try:
        import config
        config._rebuild_model_lists()
    except Exception:
        pass
    return {"models": llm.model_list()}


@router.post("/api/biz")
async def biz_create(req: CreateReq):
    manager.ensure_running()
    try:
        return {"state": manager.create(req.mode, req.text, req.constraints)}
    except ValueError as e:
        return _err(str(e))


@router.get("/api/biz/{biz_id}")
async def biz_get(biz_id: str):
    manager.ensure_running()
    state = manager.state(biz_id)
    return {"state": state} if state else _err("Business not found", 404)


@router.delete("/api/biz/{biz_id}")
async def biz_delete(biz_id: str):
    return {"ok": manager.delete(biz_id)}


@router.patch("/api/biz/{biz_id}/settings")
async def biz_settings(biz_id: str, req: PolicyReq):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    b = s.business()
    policy = {**(b.get("policy") or {}), **{k: v for k, v in req.policy.items()
                                             if k in DEFAULT_POLICY and k not in OWNER_ONLY
                                             and v in ("ask_first", "on_his_own")}}
    settings = {**(b.get("settings") or {}), **req.settings}
    s.patch_business(policy=policy, settings=settings)
    manager.push_state(biz_id)
    return {"ok": True}


@router.get("/api/biz/{biz_id}/events")
async def biz_events(biz_id: str, after: int = 0):
    s = manager.store(biz_id)
    return {"events": s.events(after=after)} if s else _err("Business not found", 404)


@router.get("/api/biz/{biz_id}/file/{rel:path}")
async def biz_file(biz_id: str, rel: str):
    s = manager.store(biz_id)
    p = s.file_path(rel) if s else None
    if not p:
        return _err("Not found", 404)
    import os
    if not os.path.isfile(p):
        return _err("Not found", 404)
    return FileResponse(p, media_type=mimetypes.guess_type(p)[0] or "application/octet-stream")


# ── plan / shift ─────────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/plan/approve")
async def plan_approve(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump()
    await emp.approve_plan(d.get("plan") or {}, d.get("mode") or "ask_first")
    return {"ok": True}


@router.post("/api/biz/{biz_id}/plan/retry")
async def plan_retry(biz_id: str):
    if not _emp(biz_id):
        return _err("Business not found", 404)
    manager.start_onboarding(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/shift/{action}")
async def shift(biz_id: str, action: str):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    if action == "start":
        await emp.start()
    elif action == "pause":
        emp.pause()
    elif action == "stop":
        emp.stop()
    else:
        return _err("unknown action")
    return {"ok": True}


# ── suggestions / tasks ──────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/suggestions/shuffle")
async def sugg_shuffle(biz_id: str):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    rows = emp.s.q("SELECT id, rank FROM suggestions WHERE state IN ('queued','shown') ORDER BY rank DESC")
    if len(rows) > 1:
        top = rows[0]
        emp.s.update("suggestions", top["id"], rank=min(r["rank"] for r in rows) - 0.05, state="queued")
        emp.s.update("suggestions", rows[1]["id"], state="shown")
    else:
        emp.s.update("suggestions", rows[0]["id"], state="dismissed", reason="shuffle") if rows else None
        asyncio.create_task(emp.plan_next())
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/suggestions/{sid}/{verdict}")
async def sugg_decide(biz_id: str, sid: str, verdict: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    if verdict == "explore":
        await emp.explore(sid)
    elif verdict == "dismiss":
        emp.dismiss(sid, (body.model_dump() or {}).get("reason") or "")
    else:
        return _err("unknown verdict")
    return {"ok": True}


@router.post("/api/biz/{biz_id}/tasks")
async def add_task(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    title = str((body.model_dump() or {}).get("title") or "").strip()
    if not title:
        return _err("Say what Canto should do.")
    emp.add_owner_task(title)
    if emp.shift().get("status") not in ("working", "waiting", "resting"):
        await emp.start()
    return {"ok": True}


@router.post("/api/biz/{biz_id}/research")
async def research_ask(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    q = str((body.model_dump() or {}).get("question") or "").strip()
    if len(q) < 4:
        return _err("Say what Canto should research.")
    emp.add_owner_task(f"Research: {q[:180]} — read real sources and save a cited report", app="research", remember=False)
    if emp.shift().get("status") not in ("working", "waiting", "resting"):
        await emp.start()
    return {"ok": True}


@router.delete("/api/biz/{biz_id}/research/{rid}")
async def research_delete(biz_id: str, rid: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    r = s.get("research", rid)
    if not r:
        return _err("Report not found", 404)
    if r.get("status") == "running":
        return _err("Canto is still writing this one.")
    s.drop("research", rid)
    for a in s.q("SELECT id, meta FROM assets WHERE kind='report'"):
        meta = a.get("meta") or {}
        if isinstance(meta, dict) and meta.get("research") == rid:
            s.delete_row("assets", a["id"])
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/workers/{wid}/stop")
async def worker_stop(biz_id: str, wid: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    s.update("workers", wid, status="stopped", progress="", result="Stopped by you")
    manager.touch(biz_id)
    return {"ok": True}


# ── approvals ────────────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/approvals/{aid}/{verdict}")
async def approval_decide(biz_id: str, aid: str, verdict: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    if verdict not in ("approve", "decline", "save"):
        return _err("unknown verdict")
    r = await emp.approvals.decide(aid, verdict, (body.model_dump() or {}).get("edits") or {})
    return r if r.get("ok") else _err(r.get("error") or "Couldn't do that.")


@router.post("/api/biz/{biz_id}/logo")
async def biz_logo(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    how = str((body.model_dump() or {}).get("how") or "generate")
    url = await emp.ensure_logo("fetch" if how == "fetch" else "generate")
    return {"ok": bool(url), "logo": url} if url else _err("Couldn't get a logo — check Settings › Providers for an image model, or your website address.")


@router.post("/api/biz/{biz_id}/mail/compose")
async def mail_compose(biz_id: str, body: Body):
    """The owner writes an email themselves: it goes out from their Gmail (or at send_at)."""
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    to, subject, text = str(d.get("to") or "").strip().lower(), str(d.get("subject") or "").strip(), str(d.get("body") or "").strip()
    if "@" not in to or "." not in to.split("@")[-1]:
        return _err("Give a valid email address.")
    if not subject or not text:
        return _err("Add a subject and a message.")
    lead = emp.s.get("leads", d.get("lead")) if d.get("lead") else next((l for l in emp.s.all("leads", 3000) if (l.get("email") or "").lower() == to), None)
    a = await emp.approvals.request("email", f"Email to {(lead or {}).get('name') or to}",
                                    {"to": to, "to_name": (lead or {}).get("name") or "", "subject": subject, "body": text,
                                     "lead": (lead or {}).get("id")}, {"why": "You wrote this one."})
    if a.get("status") == "pending":
        r = await emp.approvals.decide(a["id"], "approve", {"send_at": d.get("send_at")} if d.get("send_at") else None)
        return r if r.get("ok") else _err(r.get("error") or "Couldn't send it.")
    return {"ok": True}


@router.post("/api/biz/{biz_id}/mail/{mid}/reply")
async def mail_reply(biz_id: str, mid: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    m = emp.s.get("mail", mid)
    text = str((body.model_dump() or {}).get("body") or "").strip()
    if not m or not text:
        return _err("Write your reply first.")
    to = m.get("from") or m.get("to")
    a = await emp.approvals.request("reply", f"Reply to {m.get('from_name') or to}",
                                    {"to": to, "to_name": m.get("from_name") or "", "subject": "Re: " + (m.get("subject") or "").removeprefix("Re: "),
                                     "body": text, "thread_id": m.get("thread_id"), "lead": m.get("lead")}, {"why": "You wrote this reply."})
    if a.get("status") == "pending":
        r = await emp.approvals.decide(a["id"], "approve")
        return r if r.get("ok") else _err(r.get("error") or "Couldn't send it.")
    return {"ok": True}


@router.post("/api/biz/{biz_id}/mail/unschedule/{aid}")
async def mail_unschedule(biz_id: str, aid: str):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    r = emp.approvals.unschedule(aid)
    return r if r.get("ok") else _err(r.get("error"))


@router.post("/api/biz/{biz_id}/followups/{sid}/{action}")
async def followup_action(biz_id: str, sid: str, action: str):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    item = emp.s.one("SELECT * FROM schedule_items WHERE id=?", (sid,))
    if not item:
        return _err("Not found", 404)
    if action == "skip":
        emp.s.update("schedule_items", sid, status="skipped", note="you skipped it")
    elif action == "draft":
        from . import mail as M
        note = await M.draft_followup(emp, item)
        manager.touch(biz_id)
        return {"ok": True, "note": note}
    else:
        return _err("Unknown action")
    manager.touch(biz_id)
    return {"ok": True}


# ── documents & library ─────────────────────────────────────────────────────
DOC_KINDS = ("doc", "report", "sheet", "deck")


def _asset(s, aid):
    return s.one("SELECT * FROM assets WHERE id=?", (aid,))


def _save_doc(s, a: dict, by: str, md=None, rows=None, title=None):
    from .docs import save_version
    save_version(s, a, by, md=md, rows=rows, title=title)


@router.get("/api/biz/{biz_id}/assets/{aid}/export")
async def asset_export(biz_id: str, aid: str, fmt: str = "pdf"):
    s = manager.store(biz_id)
    a = _asset(s, aid) if s else None
    if not a:
        return _err("Not found", 404)
    from fastapi.responses import Response
    from . import docs
    try:
        data, name, mime = await docs.export(a, fmt)
    except ValueError as e:
        return _err(str(e))
    except Exception as e:
        return _err(f"Couldn't export: {str(e)[:200]}")
    from urllib.parse import quote
    return Response(data, media_type=mime, headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})


@router.patch("/api/biz/{biz_id}/assets/{aid}")
async def asset_edit(biz_id: str, aid: str, body: Body):
    s = manager.store(biz_id)
    a = _asset(s, aid) if s else None
    if not a or a.get("kind") not in DOC_KINDS:
        return _err("Not found", 404)
    d = body.model_dump() or {}
    rows = d.get("rows")
    if rows is not None and not (isinstance(rows, list) and all(isinstance(r, list) for r in rows)):
        return _err("rows must be a list of rows")
    _save_doc(s, a, "owner", md=d.get("md") if isinstance(d.get("md"), str) else None,
              rows=[[str(c) for c in r] for r in rows] if rows is not None else None, title=d.get("title"))
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/assets/{aid}/restore")
async def asset_restore(biz_id: str, aid: str, body: Body):
    s = manager.store(biz_id)
    a = _asset(s, aid) if s else None
    if not a:
        return _err("Not found", 404)
    hist = (a.get("meta") or {}).get("history") or []
    i = int((body.model_dump() or {}).get("index", -1))
    if not hist or not (-len(hist) <= i < len(hist)):
        return _err("That version doesn't exist.")
    old = hist[i]
    _save_doc(s, a, "owner", md=old.get("md"), rows=old.get("rows"), title=old.get("title"))
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/assets/{aid}/revise")
async def asset_revise(biz_id: str, aid: str, body: Body):
    emp = _emp(biz_id)
    a = _asset(emp.s, aid) if emp else None
    if not a or a.get("kind") not in DOC_KINDS:
        return _err("Not found", 404)
    instruction = str((body.model_dump() or {}).get("instruction") or "").strip()
    if len(instruction) < 3:
        return _err("Say what should change.")
    asyncio.create_task(emp.revise_doc(aid, instruction[:1500]))
    return {"ok": True}


@router.delete("/api/biz/{biz_id}/assets/{aid}")
async def asset_delete(biz_id: str, aid: str):
    s = manager.store(biz_id)
    a = _asset(s, aid) if s else None
    if not a:
        return _err("Not found", 404)
    if a.get("kind") in ("site", "product"):
        return _err("Website versions and products are managed in Build.")
    if a.get("path"):
        p = s.file_path(a["path"])
        if p and os.path.isfile(p) and not a["path"].startswith(("site/", "brand/")):
            try:
                os.remove(p)
            except OSError:
                pass
    s.delete_row("assets", aid)
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/docs/new")
async def doc_new(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    kind = d.get("kind") if d.get("kind") in ("doc", "sheet", "deck") else "doc"
    brief = str(d.get("brief") or "").strip()
    if len(brief) < 5:
        return _err("Say what the document should be.")
    label = {"doc": "document", "sheet": "spreadsheet", "deck": "slide deck"}[kind]
    emp.add_owner_task(f"Write a {label} (write_document, kind {kind}): {brief[:400]}", app="docs", remember=False)
    if emp.shift().get("status") not in ("working", "waiting", "resting"):
        await emp.start()
    return {"ok": True}


@router.post("/api/biz/{biz_id}/media/make")
async def media_make(biz_id: str, body: Body):
    """The owner makes a picture, graphic or video in Image / Videos (runs now, in the background)."""
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    what = d.get("what")
    if what not in ("picture", "graphic", "video", "ai_video", "edit"):
        return _err("Unknown kind")
    if what == "edit":
        a = emp.s.one("SELECT * FROM assets WHERE id=?", (d.get("asset"),))
        item = ((a or {}).get("meta") or {}).get("design_item")
        if not item:
            return _err("This one wasn't made in Canto Design, so it can't be changed — make a new one instead.")
        d = {**d, "design_item": item, "title": (a or {}).get("title")}
    elif len(str(d.get("brief") or d.get("prompt") or "").strip()) < 4:
        return _err("Describe what to make.")
    from . import design
    asyncio.create_task(design.owner_make(emp, what, {k: v for k, v in d.items() if k != "what"}))
    return {"ok": True}


# ── social ───────────────────────────────────────────────────────────────────
def _media_from(biz_id, a):
    if not a or not a.get("path"):
        return []
    return [{"kind": "video" if a["kind"] == "video" else "image", "path": a["path"], "url": manager.file_url(biz_id, a["path"]), "asset": a["id"]}]


@router.get("/api/biz/{biz_id}/social/best")
async def social_best(biz_id: str, network: str):
    from . import social as SO
    return {"slots": SO.best_slots(network, 4)}


@router.post("/api/biz/{biz_id}/posts")
async def post_new(biz_id: str, body: Body):
    """The owner writes a post (for one or more networks); each waits under Social like Canto's."""
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    from . import social as SO
    d = body.model_dump() or {}
    nets = [n for n in (d.get("networks") or []) if n in SO.NETWORKS]
    caption = str(d.get("caption") or "").strip()
    if not nets:
        return _err("Pick at least one network.")
    media = _media_from(biz_id, emp.s.one("SELECT * FROM assets WHERE id=?", (d.get("asset"),)) if d.get("asset") else None)
    bad = {n: SO.check(n, caption, media) for n in nets}
    bad = {n: p for n, p in bad.items() if p}
    if bad:
        return _err("; ".join(SO.network_name(n) + ": " + ", ".join(p) for n, p in bad.items()))
    ids = []
    for n in nets:
        pid = st.new_id("po_")
        emp.s.insert("posts", {"id": pid, "network": n, "caption": caption, "media": media, "status": "waiting"})
        a = await emp.approvals.request("post", SO.network_name(n) + " post: " + caption[:50],
                                        {"network": n, "caption": caption, "media": media, "post": pid}, {"why": "You wrote this one."})
        emp.s.update("posts", pid, approval=a["id"])
        ids.append(pid)
    manager.touch(biz_id)
    return {"ok": True, "posts": ids}


@router.patch("/api/biz/{biz_id}/posts/{pid}")
async def post_edit(biz_id: str, pid: str, body: Body):
    emp = _emp(biz_id)
    p = emp.s.one("SELECT * FROM posts WHERE id=?", (pid,)) if emp else None
    if not p:
        return _err("Not found", 404)
    if p.get("status") == "posted":
        return _err("It's already posted.")
    d = body.model_dump() or {}
    fields = {}
    if isinstance(d.get("caption"), str):
        fields["caption"] = d["caption"]
    if "asset" in d:
        fields["media"] = _media_from(biz_id, emp.s.one("SELECT * FROM assets WHERE id=?", (d.get("asset"),)) if d.get("asset") else None)
    if fields:
        emp.s.update("posts", pid, **fields)
        if p.get("approval"):
            ap = emp.s.one("SELECT * FROM approvals WHERE id=?", (p["approval"],))
            if ap and ap["status"] in ("pending", "saved", "scheduled"):
                emp.s.update("approvals", ap["id"], payload={**(ap.get("payload") or {}), **fields})
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/posts/{pid}/manual")
async def post_manual(biz_id: str, pid: str, body: Body):
    """The owner posted it themselves (network not connected, or it refused the app)."""
    emp = _emp(biz_id)
    p = emp.s.one("SELECT * FROM posts WHERE id=?", (pid,)) if emp else None
    if not p:
        return _err("Not found", 404)
    url = str((body.model_dump() or {}).get("url") or "").strip()
    emp.s.update("posts", pid, status="posted", how="manual", posted_at=st.now(), url=url if url.startswith("http") else None, error=None)
    if p.get("approval"):
        emp.s.update("approvals", p["approval"], status="approved", decided=st.now())
    from . import social as SO
    manager.emit(biz_id, "social", "post", "done", "You posted it on " + SO.network_name(p["network"]), {"post": pid}, actor="owner")
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/posts/{pid}/unschedule")
async def post_unschedule(biz_id: str, pid: str):
    emp = _emp(biz_id)
    p = emp.s.one("SELECT * FROM posts WHERE id=?", (pid,)) if emp else None
    if not p or not p.get("approval"):
        return _err("Not found", 404)
    r = emp.approvals.unschedule(p["approval"])
    if r.get("ok"):
        emp.s.update("posts", pid, status="waiting")
    manager.touch(biz_id)
    return r if r.get("ok") else _err(r.get("error"))


@router.delete("/api/biz/{biz_id}/posts/{pid}")
async def post_delete(biz_id: str, pid: str):
    s = manager.store(biz_id)
    p = s.one("SELECT * FROM posts WHERE id=?", (pid,)) if s else None
    if not p:
        return _err("Not found", 404)
    if p.get("approval"):
        a = s.one("SELECT status FROM approvals WHERE id=?", (p["approval"],))
        if a and a["status"] in ("pending", "saved", "scheduled"):
            s.update("approvals", p["approval"], status="declined", decided=st.now())
    s.delete_row("posts", pid)
    manager.touch(biz_id)
    return {"ok": True}


# ── messages ─────────────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/inbox/sync")
async def inbox_sync(biz_id: str):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    from . import inbox
    await inbox.sync_social(emp, force=True)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/conversations/{cid}/{action}")
async def conversation_action(biz_id: str, cid: str, action: str, body: Body):
    emp = _emp(biz_id)
    c = emp.s.get("conversations", cid) if emp else None
    if not c:
        return _err("Not found", 404)
    if action == "read":
        emp.s.patch("conversations", cid, unread=False)
    elif action in ("archive", "unarchive"):
        emp.s.patch("conversations", cid, archived=action == "archive", unread=False)
    elif action == "reply":
        text = str((body.model_dump() or {}).get("text") or "").strip()
        if not text:
            return _err("Write your reply first.")
        net = c.get("network") or "email"
        if net == "email":
            payload = {"to": c.get("email") or c.get("who"), "to_name": c.get("who"), "subject": "Re:", "body": text,
                       "thread_id": c.get("thread_id") or c.get("key"), "conversation": cid, "lead": c.get("lead")}
        else:
            payload = {"network": net, "to": c.get("who"), "body": text, "conversation": cid, "thread": c.get("key"),
                       "reply_to": ((c.get("messages") or [{}])[-1]).get("id")}
        if c.get("approval"):        # the owner's own reply replaces Canto's draft
            emp.s.update("approvals", c["approval"], status="declined", decided=st.now())
            emp.s.patch("conversations", cid, draft="", approval="")
        a = await emp.approvals.request("reply", f"Reply to {c.get('who')}", payload, {"why": "You wrote this reply."})
        if a.get("status") == "pending":
            r = await emp.approvals.decide(a["id"], "approve")
            if not r.get("ok"):
                return _err(r.get("error") or "Couldn't send it.")
    else:
        return _err("Unknown action")
    manager.touch(biz_id)
    return {"ok": True}


# ── schedule ─────────────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/schedule")
async def schedule_add(biz_id: str, body: Body):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    title = str(d.get("title") or "").strip()
    try:
        at = float(d.get("at") or 0)
    except (TypeError, ValueError):
        at = 0
    if not title or at <= 0:
        return _err("Add a title and a time.")
    kind = d.get("kind") if d.get("kind") in ("task", "reminder") else "reminder"
    sid = st.new_id("sc_")
    s.insert("schedule_items", {"id": sid, "kind": kind, "title": title[:160], "at": at, "status": "", "detail": str(d.get("detail") or "")[:600], "by": "owner"})
    manager.touch(biz_id)
    return {"ok": True, "id": sid}


@router.patch("/api/biz/{biz_id}/schedule/{sid}")
async def schedule_edit(biz_id: str, sid: str, body: Body):
    s = manager.store(biz_id)
    it = s.one("SELECT * FROM schedule_items WHERE id=?", (sid,)) if s else None
    if not it:
        return _err("Not found", 404)
    d = body.model_dump() or {}
    fields = {}
    if str(d.get("title") or "").strip():
        fields["title"] = str(d["title"]).strip()[:160]
    if d.get("at"):
        fields["at"] = float(d["at"])
        fields["status"] = ""                       # moved: it can fire again
    if "detail" in d:
        fields["detail"] = str(d.get("detail") or "")[:600]
    if d.get("kind") in ("task", "reminder") and it.get("kind") in ("task", "reminder"):
        fields["kind"] = d["kind"]
    if fields:
        s.update("schedule_items", sid, **fields)
    manager.touch(biz_id)
    return {"ok": True}


@router.delete("/api/biz/{biz_id}/schedule/{sid}")
async def schedule_delete(biz_id: str, sid: str):
    s = manager.store(biz_id)
    if not s or not s.one("SELECT id FROM schedule_items WHERE id=?", (sid,)):
        return _err("Not found", 404)
    s.delete_row("schedule_items", sid)
    manager.touch(biz_id)
    return {"ok": True}


@router.get("/api/biz/{biz_id}/schedule.ics")
async def schedule_ics(biz_id: str):
    """Everything coming up as a calendar file (Google Calendar, Outlook, Apple Calendar)."""
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    import datetime as _dt
    from fastapi.responses import Response
    b = s.business()
    now = st.now() - 86400

    def stamp(ts):
        return _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    def esc(t):
        return str(t or "").replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")
    ev = []
    for it in s.q("SELECT * FROM schedule_items WHERE at >= ? AND COALESCE(status,'') NOT IN ('skipped')", (now,)):
        ev.append((it["id"], it["at"], it["title"], it.get("detail") or ""))
    for p in s.q("SELECT * FROM posts WHERE status='scheduled' AND post_at >= ?", (now,)):
        ev.append((p["id"], p["post_at"], f"{p['network'].title()} post", (p.get("caption") or "")[:300]))
    for m in s.all("mail", 300):
        if m.get("folder") == "scheduled" and (m.get("send_at") or 0) >= now:
            ev.append((m["id"], m["send_at"], f"Email to {m.get('to_name') or m.get('to')}", m.get("subject") or ""))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CantoWork//Business Builder//EN", f"X-WR-CALNAME:{esc(b.get('name') or 'Business')}"]
    for uid, at, title, detail in ev:
        lines += ["BEGIN:VEVENT", f"UID:{uid}@cantowork", f"DTSTAMP:{stamp(st.now())}", f"DTSTART:{stamp(at)}", f"DTEND:{stamp(at + 1800)}",
                  f"SUMMARY:{esc(title)}", f"DESCRIPTION:{esc(detail)}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    name = "".join(ch for ch in (b.get("name") or "schedule") if ch.isalnum() or ch in " -_").strip() or "schedule"
    return Response("\r\n".join(lines) + "\r\n", media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="{name} schedule.ics"'})


# ── connections ──────────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/connections/refresh")
async def connections_refresh(biz_id: str):
    """Re-read the owner's connected apps from Composio (the cache is only refreshed on demand)."""
    from . import services
    await services.refresh_connections()
    if manager.store(biz_id):
        manager.push_state(biz_id)
    return {"connections": manager.connections()}


# ── call & visit ─────────────────────────────────────────────────────────────
@router.get("/api/biz/{biz_id}/calls")
async def calls_sheet(biz_id: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    from . import calls
    return calls.sheet(s)


@router.post("/api/biz/{biz_id}/calls/script")
async def calls_script(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    from . import calls
    try:
        return await calls.script(emp, str((body.model_dump() or {}).get("kind") or "business"))
    except Exception as e:
        return _err(f"Couldn't write the script: {str(e)[:150]}")


@router.post("/api/biz/{biz_id}/leads/{lid}/outcome")
async def lead_outcome(biz_id: str, lid: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    from . import calls
    d = body.model_dump() or {}
    try:
        calls.outcome(emp, lid, d.get("how") or "call", d.get("result") or "", str(d.get("note") or "")[:400],
                      float(d["when"]) if d.get("when") else None)
    except ValueError as e:
        return _err(str(e))
    return {"ok": True}


@router.post("/api/biz/{biz_id}/site/edit")
async def site_edit(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    instruction = str(d.get("instruction") or "").strip()
    if len(instruction) < 3:
        return _err("Say what should change.")
    if emp.site_busy():
        return _err("Canto is already changing the website — wait for that version first.")
    sec = d.get("section") if isinstance(d.get("section"), dict) else None
    asyncio.create_task(emp.owner_site_edit(instruction[:1000], sec, str(d.get("note") or "")[:80]))
    return {"ok": True}


@router.post("/api/biz/{biz_id}/site/restore")
async def site_restore(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    try:
        v = emp.restore_site_version(str((body.model_dump() or {}).get("version") or ""))
    except Exception as e:
        return _err(str(e))
    manager.touch(biz_id)
    return {"ok": True, "version": v}


@router.post("/api/biz/{biz_id}/site/check")
async def site_check(biz_id: str, body: Body):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    vid = (body.model_dump() or {}).get("version")
    v = s.one("SELECT * FROM site_versions WHERE id=?", (vid,)) if vid else s.one("SELECT * FROM site_versions ORDER BY n DESC LIMIT 1")
    if not v:
        return _err("There's no website yet.")
    from .site import check_site
    with open(s.file_path(v["path"]), encoding="utf-8") as f:
        issues = await check_site(f.read())
    return {"ok": True, "version": v["id"], "n": v["n"], "issues": issues}


@router.post("/api/biz/{biz_id}/site/publish")
async def site_publish(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    v = (body.model_dump() or {}).get("version")
    a = await emp.approvals.request("site_publish", "Publish your website to your Vercel",
                                    {"version": v, "note": "Publish this version of the website to your own Vercel account."})
    if a.get("status") == "pending":
        r = await emp.approvals.decide(a["id"], "approve")     # the owner pressed Publish: that is the approval
        return r if r.get("ok") else _err(r.get("error") or "Couldn't publish.")
    return {"ok": True}


# ── leads / campaigns ────────────────────────────────────────────────────────
@router.post("/api/biz/{biz_id}/leads/import")
async def leads_import(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    from . import leads as L
    s = emp.s
    rows = L.parse_csv(str((body.model_dump() or {}).get("csv") or ""))
    if not rows:
        return _err("No leads found. The file needs a header row with a name or company column.")
    have = {(l.get("email") or "").lower() for l in s.all("leads", 3000) if l.get("email")}
    have_names = {((l.get("company") or "") + "|" + (l.get("name") or "")).lower() for l in s.all("leads", 3000)}
    added, ids = 0, []
    for r in rows:
        key = ((r["company"] or "") + "|" + (r["name"] or "")).lower()
        if (r["email"] and r["email"] in have) or key in have_names:
            continue
        lead = s.put("leads", {**r, "email_conf": "provided" if r["email"] else "unknown", "source": "Your list",
                               "source_url": "", "fit": 0, "fit_why": "Not scored yet", "stage": "new",
                               "timeline": [{"ts": st.now(), "kind": "import", "text": "Imported from your list"}]})
        have.add(r["email"])
        have_names.add(key)
        ids.append(lead["id"])
        added += 1
    manager.emit(biz_id, "leads", "import", "done", f"You imported {added} leads", {}, actor="owner")
    manager.touch(biz_id)
    if ids:
        asyncio.create_task(emp.check_leads(ids, score=True))
    return {"ok": True, "added": added, "skipped": len(rows) - added}


@router.get("/api/biz/{biz_id}/leads/export.csv")
async def leads_export(biz_id: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    from fastapi.responses import Response
    from . import leads as L
    name = "".join(ch for ch in (s.business().get("name") or "leads") if ch.isalnum() or ch in " -_").strip() or "leads"
    return Response(L.to_csv(s.all("leads", 5000)), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name} leads.csv"'})


@router.post("/api/biz/{biz_id}/leads/find")
async def leads_find(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    who, where = str(d.get("who") or "").strip(), str(d.get("where") or "").strip()
    n = max(5, min(50, int(d.get("count") or 15)))
    if len(who) < 3:
        return _err("Say who Canto should look for.")
    emp.add_owner_task(f"Find {n} leads: {who}{' in ' + where if where else ''} — real people or businesses with a source page "
                       "for each, then check_leads on them", app="leads", remember=False)
    if emp.shift().get("status") not in ("working", "waiting", "resting"):
        await emp.start()
    return {"ok": True}


@router.post("/api/biz/{biz_id}/leads/bulk")
async def leads_bulk(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    ids = [i for i in (d.get("ids") or []) if isinstance(i, str)][:500]
    action = d.get("action")
    s = emp.s
    if action == "stage" and d.get("stage"):
        for i in ids:
            l = s.get("leads", i)
            if l:
                from .leads import timeline
                s.patch("leads", i, stage=d["stage"], timeline=timeline(l, f"You moved it to {d['stage']}", "stage"))
    elif action == "delete":
        for i in ids:
            s.drop("leads", i)
    elif action == "check":
        asyncio.create_task(emp.check_leads(ids, score=bool(d.get("score"))))
    elif action == "draft":
        names = [(s.get("leads", i) or {}).get("name") for i in ids]
        emp.add_owner_task("Draft a first email to each of these leads (ids " + ", ".join(ids[:20]) + "): " +
                           ", ".join(n for n in names[:20] if n) + ". Personal, short, plain text; only to addresses they published.",
                           app="mail", remember=False)
        if emp.shift().get("status") not in ("working", "waiting", "resting"):
            await emp.start()
    else:
        return _err("Unknown action")
    manager.touch(biz_id)
    return {"ok": True, "n": len(ids)}


@router.post("/api/biz/{biz_id}/leads/{lid}/check")
async def lead_check(biz_id: str, lid: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    from . import leads as L
    emp = _emp(biz_id)

    async def search(q):
        return await emp.skill("default_web_search", action="search", query=q, num_results=8)
    try:
        cur = s.get("leads", lid) or {}
        if cur.get("site_searched") and not cur.get("website"):
            cur.pop("site_searched", None)          # the owner asked again: allow one more search
            s.put("leads", cur)
        lead = await L.enrich(s, lid, search=search, area=L.main_area(s))
    except Exception as e:
        return _err(str(e)[:200])
    manager.touch(biz_id)
    return {"ok": True, "lead": lead}


@router.post("/api/biz/{biz_id}/leads/{lid}")
async def lead_update(biz_id: str, lid: str, body: Body):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    lead = s.get("leads", lid)
    if not lead:
        return _err("Lead not found", 404)
    from .leads import timeline
    d = {k: v for k, v in (body.model_dump() or {}).items() if k in ("stage", "notes", "email", "name", "company", "role", "website", "location")}
    if "email" in d and d["email"] != lead.get("email"):
        d["email"] = str(d["email"]).strip().lower()
        d["email_conf"] = "provided" if d["email"] else "unknown"
        d["timeline"] = timeline(lead, f"You set the email to {d['email']}" if d["email"] else "You removed the email", "edit")
    if "stage" in d and d["stage"] != lead.get("stage"):
        d["timeline"] = timeline({**lead, **d}, f"You moved it to {d['stage']}", "stage")
    s.patch("leads", lid, **d)
    manager.touch(biz_id)
    return {"ok": True}


@router.delete("/api/biz/{biz_id}/leads/{lid}")
async def lead_delete(biz_id: str, lid: str):
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    s.drop("leads", lid)
    manager.touch(biz_id)
    return {"ok": True}


def _campaign_fields(emp, d: dict, c: dict | None = None) -> dict:
    from . import ads as AD
    c = dict(c or {})
    for k in ("platform", "name", "objective"):
        if isinstance(d.get(k), str) and d[k].strip():
            c[k] = d[k].strip()[:120]
    if isinstance(d.get("currency"), str) and d["currency"].strip():
        c["currency"] = d["currency"].strip().upper()[:3]
    for k in ("daily_budget", "total_cap"):
        if d.get(k) not in (None, ""):
            try:
                c[k] = round(float(d[k]), 2)
            except (TypeError, ValueError):
                pass
    if isinstance(d.get("audience"), dict):
        c["audience"] = {k: str(v)[:200] for k, v in d["audience"].items() if k in ("location", "age", "interests")}
    cr = dict(c.get("creative") or {})
    for k in ("headline", "text", "url", "cta"):
        if isinstance(d.get(k), str):
            cr[k] = d[k].strip()
    if "asset" in d:
        for k in ("path", "image", "kind", "asset"):
            cr.pop(k, None)
        cr.update(AD.creative_from_asset(emp, d.get("asset")))
    c["creative"] = cr
    return c


@router.post("/api/biz/{biz_id}/campaigns")
async def campaign_new(biz_id: str, body: Body):
    emp = _emp(biz_id)
    if not emp:
        return _err("Business not found", 404)
    d = body.model_dump() or {}
    site = ((emp.s.business().get("profile") or {}).get("site_url") or "")
    c = _campaign_fields(emp, d, {"platform": "metaads", "name": "New campaign", "objective": "Leads", "currency": "USD",
                                  "daily_budget": 10, "total_cap": 70, "audience": {}, "creative": {"url": site, "cta": "LEARN_MORE"}})
    cid = st.new_id("ca_")
    emp.s.insert("campaigns", {"id": cid, **c, "status": "draft"})
    manager.touch(biz_id)
    return {"ok": True, "id": cid}


@router.patch("/api/biz/{biz_id}/campaigns/{cid}")
async def campaign_edit(biz_id: str, cid: str, body: Body):
    emp = _emp(biz_id)
    c = emp.s.one("SELECT * FROM campaigns WHERE id=?", (cid,)) if emp else None
    if not c:
        return _err("Not found", 404)
    if c["status"] in ("running", "ended"):
        return _err("A running campaign can't be edited here — pause it first, or change it in your ad manager.")
    new = _campaign_fields(emp, body.model_dump() or {}, c)
    keys = ("platform", "name", "objective", "currency", "daily_budget", "total_cap", "audience", "creative")
    emp.s.update("campaigns", cid, **{k: new[k] for k in keys if k in new})
    if c["status"] == "waiting":     # what the owner was asked to approve changed: ask again with the new total
        await emp.ad_approval(cid)
    manager.touch(biz_id)
    return {"ok": True}


@router.post("/api/biz/{biz_id}/campaigns/{cid}/{action}")
async def campaign_action(biz_id: str, cid: str, action: str):
    emp = _emp(biz_id)
    s = emp.s if emp else None
    c = s.one("SELECT * FROM campaigns WHERE id=?", (cid,)) if s else None
    if not c:
        return _err("Campaign not found", 404)
    from . import ads as AD, services
    if action == "submit":                  # draft → ask the owner to approve the total
        probs = AD.check(c)
        if probs:
            return _err("Fix first: " + "; ".join(probs))
        a = await emp.ad_approval(cid)
        manager.touch(biz_id)
        return {"ok": True, "approval": a["id"]}
    if action == "export":
        rel = f"exports/Ad pack - {''.join(ch for ch in c['name'] if ch.isalnum() or ch in ' -_')[:60]}.md"
        p = s.file_path(rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(AD.pack_md(c))
        s.insert("assets", {"id": st.new_id("a_"), "kind": "doc", "title": f"Ad pack — {c['name']}", "path": rel, "meta": {"campaign": cid}})
        manager.touch(biz_id)
        return {"ok": True, "url": manager.file_url(biz_id, rel)}
    if action in ("pause", "end"):
        if c["status"] != "running":
            s.update("campaigns", cid, status="ended" if action == "end" else "paused")
            manager.touch(biz_id)
            return {"ok": True}
        r = await services.act(c["platform"], "pause this ad campaign", {"campaign_id": c.get("remote_id"), "campaign_name": c["name"]})
        if not r.get("ok"):
            return _err(f"Your ad account didn't pause it ({str(r.get('error'))[:150]}). Pause it in the ad manager to be safe.")
        s.update("campaigns", cid, status="ended" if action == "end" else "paused")
        manager.emit(biz_id, "ads", action, "done", f"{'Ended' if action == 'end' else 'Paused'} “{c['name']}”", {"campaign": cid}, actor="owner")
        manager.touch(biz_id)
        return {"ok": True}
    if action == "resume":
        if c["status"] != "paused":
            return _err("Only a paused campaign can be resumed.")
        a = await emp.ad_approval(cid, "ad_resume")
        manager.touch(biz_id)
        return {"ok": True, "approval": a["id"]}
    if action == "sync":
        await AD.sync(emp, force=True)
        return {"ok": True}
    if action == "delete":
        if c["status"] == "running":
            return _err("Pause or end it first.")
        if c.get("approval"):
            a = s.one("SELECT status FROM approvals WHERE id=?", (c["approval"],))
            if a and a["status"] in ("pending", "saved"):
                s.update("approvals", c["approval"], status="declined", decided=st.now())
        s.delete_row("campaigns", cid)
        manager.touch(biz_id)
        return {"ok": True}
    return _err("unknown action")


# ── live socket ──────────────────────────────────────────────────────────────
@router.websocket("/ws/biz/{biz_id}")
async def biz_ws(websocket: WebSocket, biz_id: str):
    """One socket per Business Builder page: state + events out, chat in."""
    await websocket.accept()
    manager.ensure_running()
    state = manager.state(biz_id)
    if not state:
        await websocket.send_text(json.dumps({"kind": "error", "error": "Business not found"}))
        await websocket.close()
        return

    closed = {"v": False}

    async def _safe_send(data: str):
        if closed["v"]:
            return
        try:
            await websocket.send_text(data)
        except Exception:                 # the page went away mid-send: stop pushing to it
            closed["v"] = True
            manager.unsubscribe(biz_id, send)

    def send(data: str):
        if not closed["v"]:
            asyncio.create_task(_safe_send(data))

    try:
        await websocket.send_text(json.dumps({"kind": "state", "state": state}, default=str))
    except Exception:
        return
    manager.subscribe(biz_id, send)
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "refresh":
                await websocket.send_text(json.dumps({"kind": "state", "state": manager.state(biz_id)}, default=str))
            elif msg.get("type") == "chat" and str(msg.get("content") or "").strip():
                emp = manager.employee(biz_id)
                if emp:
                    asyncio.create_task(emp.chat(str(msg["content"]).strip()[:4000]))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        closed["v"] = True
        manager.unsubscribe(biz_id, send)


# ── revenue log (core/biz/metrics.py) ─────────────────────────────────────────
@router.get("/api/biz/{biz_id}/metrics")
async def metrics_list(biz_id: str):
    from . import metrics as MX
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    return {"entries": MX.entries(s), "summary": MX.summary(s), "currencies": list(MX.CURRENCIES)}


@router.post("/api/biz/{biz_id}/metrics")
async def metrics_add(biz_id: str, body: Body):
    from . import metrics as MX
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    try:
        row = MX.add(s, body.model_dump() or {})
    except ValueError as e:
        return _err(str(e))
    manager.emit(biz_id, "system", "metrics", "done", f"Revenue logged for {row['date']}", {"entry": row["id"]}, actor="owner")
    return {"entry": row, "summary": MX.summary(s)}


@router.post("/api/biz/{biz_id}/metrics/import")
async def metrics_import(biz_id: str, body: Body):
    from . import metrics as MX
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    text = str((body.model_dump() or {}).get("csv") or "")
    if len(text) > 2_000_000:
        return _err("That CSV is too big (2 MB max).")
    try:
        res = MX.import_csv(s, text)
    except ValueError as e:
        return _err(str(e))
    return {**res, "summary": MX.summary(s)}


@router.delete("/api/biz/{biz_id}/metrics/{eid}")
async def metrics_delete(biz_id: str, eid: str):
    from . import metrics as MX
    s = manager.store(biz_id)
    if not s:
        return _err("Business not found", 404)
    MX.delete(s, eid)
    return {"ok": True, "summary": MX.summary(s)}


# ── Shopify store (core/shopify/, plan: reports/Shopify Store plan.md) ───────
STALE_SYNC = 6 * 3600          # opening the Store tab refreshes a copy older than this


@router.get("/api/biz/{biz_id}/shopify")
async def shopify_status(biz_id: str):
    from core.shopify import sync as SH
    if not manager.store(biz_id):
        return _err("Business not found", 404)
    out = await SH.status(biz_id)
    last = out.get("last_sync") or 0
    if out.get("connected") and (st.now() - float(last) > STALE_SYNC) and biz_id not in SH._running:
        asyncio.create_task(_shopify_sync_quiet(biz_id))
        out["syncing"] = True
    return out


async def _shopify_sync_quiet(biz_id: str):
    from core.shopify import sync as SH, client
    try:
        await SH.sync(biz_id)
    except client.ShopifyError as e:
        manager.emit(biz_id, "system", "shopify_sync", "error", f"Shopify sync failed: {e}", actor="system")


@router.post("/api/biz/{biz_id}/shopify/connect")
async def shopify_connect(biz_id: str, body: Body):
    from core.shopify import sync as SH, client
    if not manager.store(biz_id):
        return _err("Business not found", 404)
    try:
        res = await SH.connect(biz_id, str((body.model_dump() or {}).get("shop") or ""))
    except client.ShopifyError as e:
        return _err(str(e))
    manager.emit(biz_id, "system", "shopify_connect", "done", f"Shopify store linked: {res['shop']}",
                 {"shop": res["shop"]}, actor="owner")
    return res


@router.post("/api/biz/{biz_id}/shopify/sync")
async def shopify_sync(biz_id: str):
    from core.shopify import sync as SH, client
    if not manager.store(biz_id):
        return _err("Business not found", 404)
    try:
        summary = await SH.sync(biz_id)
    except client.ShopifyError as e:
        return JSONResponse({"error": str(e), "reconnect": e.reconnect}, status_code=400)
    return {"summary": summary, **(await SH.status(biz_id))}


@router.post("/api/biz/{biz_id}/shopify/disconnect")
async def shopify_disconnect(biz_id: str):
    from core.shopify import sync as SH
    if not manager.store(biz_id):
        return _err("Business not found", 404)
    await SH.unlink(biz_id)
    manager.emit(biz_id, "system", "shopify_disconnect", "done", "Shopify store unlinked", actor="owner")
    return {"ok": True}


@router.get("/api/biz/{biz_id}/shopify/automations")
async def shopify_automations(biz_id: str):
    """The ready-made store automations, and which ones the owner already has."""
    from core.shopify.presets import PRESETS
    cron = getattr(manager.orchestrator, "cron_manager", None)
    have = {}
    for j in (cron.jobs if cron else []):
        if j.get("source") == "shopify" and j.get("preset"):
            have[j["preset"]] = j["id"]
    return {"presets": [{"key": k, "name": p["name"], "description": p["description"], "task_id": have.get(k)}
                        for k, p in PRESETS.items()]}


@router.post("/api/biz/{biz_id}/shopify/automations")
async def shopify_automation_add(biz_id: str, body: Body):
    from core.shopify import presets, sync as SH
    if not manager.store(biz_id):
        return _err("Business not found", 404)
    if not SH.link(biz_id).get("shop"):
        return _err("Connect your Shopify store first.", 400)
    cron = getattr(manager.orchestrator, "cron_manager", None)
    if not cron:
        return _err("The scheduler isn't running.", 503)
    key = str((body.model_dump() or {}).get("preset") or "")
    try:
        fields = presets.job_fields(key, biz_id)
    except ValueError as e:
        return _err(str(e), 400)
    if any(j.get("source") == "shopify" and j.get("preset") == key for j in cron.jobs):
        return _err("You already have this automation. Find it on the Automations page.", 409)
    try:
        job = cron.create_job(preset=key, **fields)
    except Exception as e:
        return _err(str(e), 400)
    manager.emit(biz_id, "system", "shopify_automation", "done", f"Added automation: {job.get('name')}", actor="owner")
    return {"ok": True, "task": cron.public_view(job)}
