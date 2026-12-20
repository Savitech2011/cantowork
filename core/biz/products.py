"""Products Canto can't build itself: real software (desktop apps, mobile apps,
web apps, extensions, scripts) goes to CantoCode.

  start(emp, kind, name, brief)   opens a CantoCode thread in the business's
                                  products folder and hands it the full brief.
                                  The thread is a normal CantoCode session the
                                  owner can open, watch and continue.
  watch(emp, pid)                 waits for CantoCode to finish, records what it
                                  built (report, files, how to run it), tells the
                                  owner, and hands the launch work back to Canto
                                  (website, posts, emails) as a queued task.
"""
from __future__ import annotations

import asyncio
import os
import re
import time

from . import store as st
from utils.logger import get_logger

log = get_logger("biz.products")
KINDS = {"desktop": "desktop application (Windows first; cross-platform if practical, e.g. Electron or Tauri)",
         "mobile": "mobile app (Expo / React Native so it runs on iPhone and Android and can be tested with Expo Go)",
         "web": "web application",
         "extension": "browser extension (Chrome / Edge, Manifest V3)",
         "tool": "script or small tool"}
MAX_WAIT = 3 * 3600
_watchers: dict[str, asyncio.Task] = {}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "product").lower()).strip("-")[:40] or "product"


def brief_for(emp, kind: str, name: str, brief: str) -> str:
    b = emp.s.business()
    plan = b.get("plan") or {}
    return (
        f"You are building a real product for a small business, as their engineer.\n\n"
        f"BUSINESS: {b.get('name')} — {b.get('tagline')}\n"
        f"WHO IT'S FOR: {plan.get('audience') or ''}\nOFFER: {plan.get('offer') or ''}\n\n"
        f"BUILD: {name} — a {KINDS.get(kind, kind)}.\n{brief}\n\n"
        "Do the whole job, not a demo:\n"
        "1. Pick a sensible, well-supported stack and set up the project in this folder.\n"
        "2. Build every feature in the brief with a clean, polished UI that matches the business.\n"
        "3. Run it. Fix every error and warning you can. For anything with a UI, open it in the live browser "
        "(or the phone preview for mobile) and check it really works, screen by screen.\n"
        "4. Add a README.md: what it is, how to run it, how to build/package it for users, and known limits.\n"
        "5. Never put API keys or passwords in the code; use a .env.example for anything secret.\n\n"
        "End with a short report in this shape:\n"
        "WHAT I BUILT: …\nHOW TO RUN IT: …\nHOW TO SHIP IT: …\nKNOWN LIMITS: …"
    )


async def start(emp, kind: str, name: str, brief: str) -> dict:
    from core.cantocode.harness import cantocode as cc
    kind = kind if kind in KINDS else "web"
    name = (name or "New product").strip()[:80]
    folder = emp.s.file_path(os.path.join("products", _slug(name)))
    if not folder:
        raise RuntimeError("bad product name")
    os.makedirs(folder, exist_ok=True)
    if not await cc.ensure_started():
        raise RuntimeError(cc.status_detail or "CantoCode isn't available on this computer.")
    th = await cc.create_thread(folder)
    await cc.prompt(th["id"], brief_for(emp, kind, name, brief))
    p = emp.s.put("products", {"kind": kind, "name": name, "brief": brief[:2000], "dir": folder, "thread": th["id"],
                               "status": "building", "started": time.time(), "turns_before": 0})
    emp.emit("build", "product", "start", f"CantoCode is building {name}", {"product": p["id"], "thread": th["id"]})
    spawn(emp, p["id"])
    return p


def spawn(emp, pid: str):
    t = _watchers.get(pid)
    if t and not t.done():
        return
    _watchers[pid] = asyncio.create_task(watch(emp, pid))


async def watch(emp, pid: str):
    from core.cantocode.harness import cantocode as cc
    p = emp.s.get("products", pid)
    if not p:
        return
    tid = p["thread"]
    t0 = p.get("started") or time.time()
    try:
        await cc.ensure_started()
        before = int(p.get("turns_before") or 0)
        idle, retries = 0, int(p.get("retries") or 0)
        # done = CantoCode recorded a finished turn (written only when a turn completes) and isn't busy
        while time.time() - t0 < MAX_WAIT:
            await asyncio.sleep(5)
            if tid in cc.busy:
                idle = 0
                continue
            if len(cc._load_turns(tid)) <= before:
                # not working and nothing finished: the turn was cut off (CantoWork restarted). Ask it to carry on.
                idle += 1
                if idle >= 4:
                    if retries >= 2:
                        raise RuntimeError("CantoCode stopped twice before finishing")
                    retries += 1
                    p.update({"retries": retries})
                    emp.s.put("products", p)
                    await cc.prompt(tid, "CantoWork restarted and cut your last turn short. Continue building from where you "
                                         "stopped, finish every step of the brief, and end with the report in the shape asked for.")
                    idle = 0
                continue
            try:
                detail = await cc.thread(tid)
            except Exception:
                continue
            if detail.get("busy"):
                continue
            answer = ""
            for m in reversed(detail.get("messages") or []):
                if m.get("role") == "assistant":
                    texts = [x.get("text", "") for x in m.get("parts", []) if x.get("type") == "text" and x.get("text")]
                    if texts:
                        answer = texts[-1]
                        break
            if not answer:
                continue
            turns = detail.get("turns") or []
            files = []
            for tr in turns:
                for f in tr.get("files") or []:
                    if f.get("path") and f["path"] not in files:
                        files.append(f["path"])
            ok = bool(files) or os.listdir(p["dir"])
            p.update({"status": "done" if ok else "failed", "finished": time.time(), "report": answer[:6000], "files": files[:200]})
            emp.s.put("products", p)
            if ok:
                _hand_back(emp, p)
            else:
                emp.say(f"CantoCode stopped on **{p['name']}** without building anything. Open the CantoCode thread to see why and continue it.")
            return
        p.update({"status": "slow"})
        emp.s.put("products", p)
        emp.say(f"CantoCode is still working on **{p['name']}** after a long time. You can follow it in CantoCode.")
    except asyncio.CancelledError:
        raise
    except Exception as e:
        log.exception("[BIZ] product watch failed")
        p.update({"status": "failed", "error": str(e)[:300]})
        emp.s.put("products", p)
    finally:
        emp.M.touch(emp.bid)


def _hand_back(emp, p: dict):
    emp.emit("build", "product", "done", f"CantoCode finished {p['name']}", {"product": p["id"], "thread": p["thread"]})
    emp.s.insert("assets", {"id": st.new_id("a_"), "kind": "product", "title": p["name"], "path": "",
                            "meta": {"product": p["id"], "thread": p["thread"], "dir": p["dir"], "kind": p["kind"]}})
    emp.s.insert("memory_notes", {"id": st.new_id("n_"), "kind": "learning", "source": "cantocode",
                                  "text": f"Product built by CantoCode: {p['name']} ({p['kind']}) in {p['dir']}. Report: {p.get('report', '')[:600]}"})
    # the rest is business work: Canto takes it from here
    emp.s.insert("tasks", {"id": st.new_id("t_"), "title": f"Launch {p['name']}: feature it on the website, then prepare the launch post and emails"[:200],
                           "why": "CantoCode finished building it.", "app": "build", "status": "queued", "origin": "plan", "score": 15})
    emp.say(f"CantoCode finished building **{p['name']}**.\n\n{p.get('report', '')[:1500]}\n\n"
            "I've added the launch to my tasks: putting it on the website, then the launch post and emails.")
    emp.notify(f"CantoCode finished building {p['name']}.")
    emp.wake()


def resume_all(emp):
    for p in emp.s.all("products", 50):
        if p.get("status") == "building":
            spawn(emp, p["id"])
