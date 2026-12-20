"""Pictures and videos through Canto Design.

Each business gets its own Canto Design project ("<name> · Business Builder")
with the business's name, logo and voice as the brand. Canto (or the owner)
runs the real Canto Design tools there — designed graphics with text, AI
pictures, motion-graphics videos with voiceover, AI footage clips, edits — and
finished files are copied into the business's Library as image / video assets.
The owner can open the project in Canto Design to keep working on anything.

  make(emp, what, args)   what = picture | graphic | video | ai_video | edit
                          returns the new asset ids (or raises)
"""
from __future__ import annotations

import asyncio
import os
import shutil
import time

from . import store as st
from utils.logger import get_logger

log = get_logger("biz.design")
_locks: dict[str, asyncio.Lock] = {}


def project_for(emp) -> dict:
    from core.design.studio import studio
    s = emp.s
    b = s.business()
    prof = b.get("profile") or {}
    pid = prof.get("design_project")
    p = None
    if pid:
        try:
            p = studio.get(pid)
        except Exception:
            p = None
    if not p:
        summ = studio.create(title=f"{b.get('name') or 'My business'} · Business Builder")
        p = studio.get(summ["id"])
        prof = s.business().get("profile") or {}
        s.patch_business(profile={**prof, "design_project": p["id"]})
    # keep the brand in step with the business
    logo_rel = ""
    for ext in ("png", "jpg", "svg", "webp", "ico"):
        if os.path.exists(s.file_path(f"brand/logo.{ext}") or ""):
            logo_rel = f"brand/logo.{ext}"
            break
    plan = b.get("plan") or {}
    p["brand"] = {**(p.get("brand") or {}), "name": b.get("name") or "",
                  "voice": f"{b.get('tagline') or ''}. Audience: {plan.get('audience') or ''}"[:300],
                  **({"logo": s.file_path(logo_rel)} if logo_rel and not logo_rel.endswith((".svg", ".ico")) else {})}
    studio.save(p)
    return p


def _copy_out(emp, item: dict, prompt: str, by: str) -> str | None:
    """A finished Canto Design item → a Library asset in this business."""
    src = item.get("path")
    if not src or not os.path.exists(src):
        return None
    kind = "video" if item.get("kind") in ("video", "recording") else "image" if item.get("kind") in ("image", "design") else None
    if not kind:
        return None
    aid = st.new_id("a_")
    ext = os.path.splitext(src)[1] or (".mp4" if kind == "video" else ".png")
    rel = f"{'videos' if kind == 'video' else 'images'}/{aid}{ext}"
    dest = emp.s.file_path(rel)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    shutil.copy2(src, dest)
    meta = {"size": f"{item.get('width')}×{item.get('height')}", "prompt": prompt[:600], "by": by,
            "design_item": item.get("id"), "designed": item.get("kind") == "design"}
    if kind == "video":
        thumb = (item.get("meta") or {}).get("poster") or (item.get("meta") or {}).get("thumb")
        if thumb and os.path.exists(thumb):
            trel = f"videos/{aid}.jpg"
            shutil.copy2(thumb, emp.s.file_path(trel))
            meta["thumb"] = emp.M.file_url(emp.bid, trel)
    emp.s.insert("assets", {"id": aid, "kind": kind, "title": (item.get("title") or "Picture")[:80], "path": rel, "meta": meta})
    return aid


async def make(emp, what: str, args: dict, by: str = "canto") -> list[str]:
    from core.design.studio import studio
    from core.design.tools import DesignTools
    lock = _locks.setdefault(emp.bid, asyncio.Lock())
    async with lock:                         # one Canto Design job per business at a time
        emp.bind_model()
        try:                                 # Canto Design follows this business's model pick (or the healthy free ones)
            from core.design.studio import _run_model, chat_models
            from . import llm
            avail = set(chat_models())
            pick = next((m for m in llm.candidates() if m in avail), "")
            if pick:
                _run_model.set(pick)
        except Exception as e:
            log.info("[BIZ] couldn't set the design model: %s", e)
        p = project_for(emp)
        studio.new_row(p, (args.get("title") or args.get("brief") or args.get("prompt") or what)[:60])
        work = {"id": st.new_id("run_")}
        dt = DesignTools(studio, p, work)
        before = {i["id"] for i in p.get("items", [])}
        photo_ids = [x for x in (args.get("design_items") or []) if x]
        if what == "graphic" and not photo_ids and not args.get("no_photo"):
            # a designed graphic needs a real picture to design around, or the layout points at a photo that doesn't exist
            ok, _ = await dt._dispatch("generate_image", {"prompt": f"Photo for: {args.get('brief')}. Realistic, natural light, "
                                                                    "room for a headline, no text, no letters, no logos",
                                                          "count": 1, "width": args.get("width") or 1080, "height": args.get("height") or 1080,
                                                          "title": "Photo for " + (args.get("title") or "graphic")[:40]})
            p = studio.get(p["id"])
            photo_ids = [i["id"] for i in p.get("items", []) if i["id"] not in before and i.get("kind") == "image" and i.get("status") == "ready"]
            before |= set(photo_ids)          # the helper photo isn't a separate result
            args = {**args, "design_items": photo_ids}
        tool, call = {
            "picture": ("generate_image", {"prompt": args.get("prompt") or args.get("brief"), "count": max(1, min(int(args.get("count") or 1), 4)),
                                           "width": args.get("width"), "height": args.get("height"), "title": args.get("title") or ""}),
            "graphic": ("design_graphic", {"brief": args.get("brief"), "title": args.get("title") or "", "width": args.get("width"),
                                           "height": args.get("height"), "copy": args.get("copy"), "style": args.get("style") or "",
                                           "image_ids": [x for x in (args.get("design_items") or []) if x]}),
            "video": ("create_video", {"brief": args.get("brief"), "title": args.get("title") or "", "width": args.get("width"),
                                       "height": args.get("height"), "duration": args.get("duration") or 15,
                                       "voiceover_text": args.get("voiceover") or "", "auto_voiceover": bool(args.get("auto_voiceover")),
                                       "image_ids": [x for x in (args.get("design_items") or []) if x]}),
            "ai_video": ("generate_ai_video", {"shots": args.get("shots") or [{"prompt": args.get("brief")}], "title": args.get("title") or "",
                                               "width": args.get("width"), "height": args.get("height")}),
            "edit": ("edit_item", {"item_id": args.get("design_item"), "instruction": args.get("instruction")}),
        }[what]
        prog_task = asyncio.create_task(_mirror_progress(emp, p, before, args.get("asset_placeholder")))
        try:
            ok, text = await dt._dispatch(tool, {k: v for k, v in call.items() if v not in (None, "", [])})
        finally:
            prog_task.cancel()
        p = studio.get(p["id"])
        new = [i for i in p.get("items", []) if i["id"] not in before and i.get("status") == "ready"]
        if what == "edit":                    # an edit can update the item in place (a new version)
            it = studio.item(p, args.get("design_item"))
            if it and it not in new and it.get("status") == "ready":
                new.append(it)
        ids = [a for a in (_copy_out(emp, i, args.get("prompt") or args.get("brief") or args.get("instruction") or "", by) for i in new) if a]
        if not ids:
            raise RuntimeError(str(text)[:300] if text else "Canto Design didn't produce anything")
        emp.M.touch(emp.bid)
        return ids


async def _mirror_progress(emp, p: dict, before: set, placeholder: str | None):
    """Copy Canto Design's render progress onto the placeholder asset the apps show."""
    if not placeholder:
        return
    from core.design.studio import studio
    try:
        while True:
            await asyncio.sleep(2)
            cur = studio.get(p["id"])
            pend = [i for i in cur.get("items", []) if i["id"] not in before and i.get("status") == "pending"]
            if pend:
                pct = pend[0].get("progress")
                row = emp.s.one("SELECT meta FROM assets WHERE id=?", (placeholder,))
                if row:
                    m = row.get("meta") or {}
                    if pct and m.get("progress") != pct:
                        emp.s.update("assets", placeholder, meta={**m, "progress": pct})
                        emp.M.touch(emp.bid)
    except asyncio.CancelledError:
        pass


async def owner_make(emp, what: str, args: dict):
    """The owner pressed Make in Image / Videos: run it now, with a placeholder card while it works."""
    kind = "video" if what in ("video", "ai_video") else "image"
    ph = st.new_id("a_")
    title = (args.get("title") or args.get("brief") or args.get("prompt") or args.get("instruction") or "New")[:60]
    emp.s.insert("assets", {"id": ph, "kind": kind, "title": title, "path": "", "meta": {"loading": True, "started": time.time()}})
    emp.emit("videos" if kind == "video" else "image", "make", "start", f"Making {('a video' if kind == 'video' else 'a picture')}: {title}", {"asset": ph})
    try:
        ids = await make(emp, what, {**args, "asset_placeholder": ph}, by="owner")
        emp.s.delete_row("assets", ph)
        emp.emit("videos" if kind == "video" else "image", "make", "done", f"Made {title}", {"asset": ids[0]})
    except Exception as e:
        log.warning("[BIZ] owner design job failed: %s", e)
        emp.s.update("assets", ph, meta={"error": str(e)[:300], "failed": True})
        emp.emit("videos" if kind == "video" else "image", "make", "error", f"Couldn't make it: {str(e)[:120]}", {"asset": ph})
    emp.M.touch(emp.bid)
