"""HTTP routes for chat import (mounted by core/web_server.py)."""

from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import service

router = APIRouter()


def _err(msg: str, code: int = 400):
    return JSONResponse({"error": msg}, status_code=code)


@router.post("/api/import/upload")
async def import_upload(request: Request, name: str = "export.zip"):
    """Raw file body (?name= is the original file name). Reading starts right
    away in the background; poll GET /api/import/jobs/{id}."""
    job, path = service.new_job(name)
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > service.MAX_UPLOAD:
                    raise ValueError
                f.write(chunk)
    except ValueError:
        service.drop(job["id"])
        return _err("That file is bigger than 5 GB. Split the export or pick a smaller one.", 413)
    except Exception:
        service.drop(job["id"])
        return _err("The upload didn't finish. Try again.", 400)
    if not size:
        service.drop(job["id"])
        return _err("That file is empty.")
    asyncio.get_running_loop().run_in_executor(None, service.read_upload, job, path)
    return service.public(job)


@router.get("/api/import/jobs/{jid}")
async def import_job(jid: str, full: int = 1):
    job = service.get(jid)
    if not job:
        return _err("That import has expired. Upload the file again.", 404)
    out = service.public(job)
    if not full:
        out.pop("conversations", None)
    return out


@router.post("/api/import/jobs/{jid}/commit")
async def import_commit(jid: str, request: Request):
    job = service.get(jid)
    if not job:
        return _err("That import has expired. Upload the file again.", 404)
    if job["state"] != "ready":
        return _err("That import isn't ready yet.", 409)
    body = await request.json()
    keys = [str(k) for k in body.get("keys") or [] if str(k) in job["_offsets"]]
    if not keys:
        return _err("Pick at least one chat to import.")
    asyncio.get_running_loop().run_in_executor(None, service.commit, job, keys)
    return {"ok": True, "total": len(keys)}


@router.delete("/api/import/jobs/{jid}")
async def import_cancel(jid: str):
    job = service.get(jid)
    if job and job["state"] not in ("importing",):
        service.drop(jid)
    return {"ok": True}


@router.get("/api/import/history")
async def import_history():
    return {"imports": await asyncio.to_thread(service.history)}


@router.delete("/api/import/history/{iid}")
async def import_undo(iid: str):
    res = await asyncio.to_thread(service.undo, iid)
    try:
        from core import web_server
        await web_server.broadcast_chat({"type": "chats_changed"})
    except Exception:
        pass
    return res


@router.get("/api/import/local")
async def import_local():
    """Coding agents' sessions found on this computer (counted, not read)."""
    from . import coding
    return await asyncio.to_thread(coding.detect)


@router.post("/api/import/local/{source}")
async def import_local_start(source: str):
    from . import coding
    if source not in coding.CODING_SOURCES:
        return _err("Unknown source.", 404)
    job = service.new_local_job(source)
    asyncio.get_running_loop().run_in_executor(None, service.read_local, job)
    return service.public(job)


@router.get("/api/import/memory/instructions")
async def memory_instructions():
    """AGENTS.md / CLAUDE.md the user wrote for their coding agents, to offer as memories."""
    from . import coding
    files = await asyncio.to_thread(coding.instruction_files)
    return {"files": [{"app": f["app"], "path": f["path"], "text": f["text"][:60_000]} for f in files]}


@router.post("/api/export")
async def export_build():
    """Zip every chat, CantoCode thread and memory; download with GET /api/export/{name}."""
    from . import export
    try:
        return await asyncio.to_thread(export.build)
    except Exception as e:
        return _err(f"The export didn't finish ({str(e)[:120]}).", 500)


@router.get("/api/export/{name}")
async def export_download(name: str):
    from fastapi.responses import FileResponse
    from . import export
    p = export.file_path(name)
    if not p:
        return _err("That export is gone. Make a new one.", 404)
    return FileResponse(p, media_type="application/zip", filename=os.path.basename(p))


@router.get("/api/import/memory/prompt")
async def memory_prompt():
    from . import memory_import
    return {"prompt": memory_import.PROMPT}


@router.post("/api/import/memory/split")
async def memory_split(request: Request):
    """Pasted answer from the other app → suggested facts to review."""
    from . import memory_import
    body = await request.json()
    text = str(body.get("text") or "")
    if len(text.strip()) < 10:
        return _err("Paste the answer from the other app first.")
    return await memory_import.split(text, str(body.get("app") or "other"))


@router.post("/api/import/memory/save")
async def memory_save(request: Request):
    from . import memory_import
    body = await request.json()
    try:
        return await asyncio.to_thread(memory_import.save, body.get("facts") or [], str(body.get("app") or "other"))
    except RuntimeError as e:
        return _err(str(e), 409)


@router.post("/api/chats/{chat_id}/handoff")
async def chat_handoff(chat_id: str, request: Request):
    """Build (or return) the brief that lets the agent continue an imported chat."""
    from . import handoff
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        res = await handoff.build(chat_id, force=bool(body.get("force")))
    except Exception as e:
        return _err(f"Couldn't prepare this chat: {str(e)[:160]}", 502)
    if res is None:
        return _err("This chat wasn't imported.", 404)
    try:
        from core import web_server
        web_server.forget_chat_context(chat_id)
    except Exception:
        pass
    return res
