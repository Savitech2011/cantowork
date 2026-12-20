"""
Canto Design — the design agent's studio (projects, canvas, agent loop)

  project   one design job: a chat with the design agent plus a canvas of
            everything it made (images, layouts, websites, videos, voiceovers,
            screen recordings, captured reference sites, the user's uploads)
  canvas    items laid out in rows — one row per agent turn, so the history of
            a project reads top to bottom; the user can drag items around
  agent     a separate agent (own prompt and toolset, see core/design/tools.py)
            that runs on the same model pool as CantoWork, waits out rate
            limits instead of failing, and stops for the user only through
            question / approval cards

State: data/design/projects/<id>.json; files: data/design/files/<id>/.
Live events go to every Canto Design page over /ws/design.
"""

from __future__ import annotations

import asyncio
import contextvars
import copy
import datetime
import json
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from core.engine import resilience
from core.engine.questions import ASK_USER_SCHEMA, answers_text, normalize_questions
from core.design import prompts
from utils.logger import get_logger

log = get_logger(__name__)

MAX_STEPS = 80
CONTEXT_MESSAGES = 24
TOOL_OUT_CLIP = 7000
ROW_GAP = 150
ITEM_GAP = 56
ROW_WRAP = 3400

TAG_WORDS = {"image": "image", "design": "design", "website": "site", "video": "video", "recording": "recording",
             "audio": "audio", "reference": "ref", "file": "file"}

KIND_BY_EXT = {
    **{e: "image" for e in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif")},
    **{e: "video" for e in (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v")},
    **{e: "audio" for e in (".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac")},
}


# The model the running project asked for. Set per run so writer calls made
# from tools (layouts, websites…) use it too without passing it around.
_run_model: contextvars.ContextVar[str] = contextvars.ContextVar("design_model", default="")


def chat_models() -> list[str]:
    """Every model CantoWork can use right now (all connected providers)."""
    import config
    try:
        config._rebuild_model_lists()
    except Exception:
        pass
    return list(config.AVAILABLE_MODELS)


def _now() -> float:
    return time.time()


def _id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(4)}"


def data_root() -> Path:
    from utils.paths import get_data_dir
    p = Path(get_data_dir()) / "design"
    (p / "projects").mkdir(parents=True, exist_ok=True)
    (p / "files").mkdir(parents=True, exist_ok=True)
    return p


def _orchestrator():
    try:
        from core import web_server
        return getattr(web_server, "_orchestrator", None)
    except Exception:
        return None


def _brain():
    orch = _orchestrator()
    b = getattr(orch, "brain", None)
    if b is not None:
        return b
    from core.cantocode.harness import cantocode
    return cantocode.brain()


def strip_html(text: str) -> str:
    """Pull the HTML document out of a model reply."""
    text = (text or "").strip()
    m = re.search(r"```(?:html)?\s*(.*?)```", text, re.S)
    if m and len(m.group(1)) > 200:
        text = m.group(1).strip()
    low = text.lower()
    start = min([i for i in (low.find("<!doctype"), low.find("<html")) if i >= 0] or [0])
    text = text[start:]
    end = text.lower().rfind("</html>")
    if end >= 0:
        text = text[: end + 7]
    return text.strip()


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def display_size(kind: str, width: int, height: int) -> tuple[int, int]:
    """How big an item is drawn on the canvas (canvas units)."""
    width, height = max(1, int(width or 1)), max(1, int(height or 1))
    if kind == "audio":
        return 380, 116
    if kind == "website":
        return 720, 470
    if kind == "file":
        return 300, 120
    target_h = 400 if kind in ("video", "recording") else 440
    w = width * target_h / height
    if w > 680:
        return 680, round(680 * height / width)
    if w < 220:
        return 220, round(220 * height / width) if height / width < 3 else 660
    return round(w), target_h


class DesignStudio:
    def __init__(self):
        self.projects: dict[str, dict] = {}
        self.clients: set = set()
        self.runs: dict[str, asyncio.Task] = {}
        self.pending: dict[str, dict] = {}
        self.rows: dict[str, dict] = {}           # project id -> current row cursor
        self._loaded = False
        self._save_handles: dict[str, asyncio.TimerHandle] = {}
        self._sem: asyncio.Semaphore | None = None

    # ── persistence ───────────────────────────────────────────────────
    def load(self):
        if self._loaded:
            return
        self._loaded = True
        for f in sorted((data_root() / "projects").glob("*.json")):
            try:
                p = json.loads(f.read_text(encoding="utf-8"))
                p["status"] = "idle"
                for m in p.get("messages", []):
                    if m.get("kind") == "work" and m.get("status") == "running":
                        m["status"] = "stopped"
                    if m.get("kind") in ("question", "approval") and m.get("status") == "waiting":
                        m["status"] = "expired"
                for it in p.get("items", []):
                    if it.get("status") in ("pending", "recording"):
                        it["status"] = "error"
                        it["error"] = "Interrupted when CantoWork closed."
                self.projects[p["id"]] = p
            except Exception as e:
                log.warning("[DESIGN] couldn't load %s: %s", f.name, e)

    def _write(self, p: dict):
        path = data_root() / "projects" / f"{p['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def save(self, p: dict, now: bool = False):
        p["updated"] = _now()
        if now:
            self._write(p)
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write(p)
            return
        h = self._save_handles.get(p["id"])
        if h:
            h.cancel()
        self._save_handles[p["id"]] = loop.call_later(0.7, self._write, p)

    def files_dir(self, pid: str, *sub: str) -> str:
        d = data_root() / "files" / pid
        for s in sub:
            d = d / s
        d.mkdir(parents=True, exist_ok=True)
        return str(d)

    def url_for(self, pid: str, path: str) -> str:
        rel = os.path.relpath(path, data_root() / "files" / pid).replace("\\", "/")
        return f"/api/design/files/{pid}/{rel}"

    def resolve_file(self, pid: str, rel: str) -> str | None:
        base = (data_root() / "files" / pid).resolve()
        target = (base / rel).resolve()
        if base not in target.parents and target != base:
            return None
        return str(target) if target.is_file() else None

    # ── events ────────────────────────────────────────────────────────
    async def _send(self, payload: dict):
        text = json.dumps(payload, ensure_ascii=False)
        for c in list(self.clients):
            try:
                await c.send_text(text)
            except Exception:
                self.clients.discard(c)

    def emit(self, payload: dict):
        try:
            asyncio.get_running_loop().create_task(self._send(payload))
        except RuntimeError:
            pass

    # ── views ─────────────────────────────────────────────────────────
    def summary(self, p: dict) -> dict:
        cover = next((i for i in reversed(p.get("items", [])) if i.get("status") == "ready"
                      and (i.get("thumb") or (i["kind"] in ("image", "design", "reference") and i.get("src")))), None)
        return {"id": p["id"], "title": p["title"], "created": p["created"], "updated": p.get("updated", p["created"]),
                "status": p.get("status", "idle"), "items": len(p.get("items", [])), "fmt": p.get("fmt"),
                "model": p.get("model") or "",
                "cover": (cover.get("thumb") or cover.get("src")) if cover else ""}

    def list_projects(self) -> list[dict]:
        self.load()
        return sorted((self.summary(p) for p in self.projects.values()), key=lambda s: -s["updated"])

    def get(self, pid: str) -> dict:
        self.load()
        p = self.projects.get(pid)
        if not p:
            raise KeyError("That project doesn't exist any more.")
        return p

    def view(self, pid: str) -> dict:
        p = self.get(pid)
        return {**self.summary(p), "messages": p.get("messages", [])[-200:], "items": p.get("items", []),
                "brand": p.get("brand") or {}, "view": p.get("view") or {}}

    # ── projects ──────────────────────────────────────────────────────
    def create(self, title: str = "", fmt: dict | None = None, model: str = "") -> dict:
        self.load()
        pid = _id("dp")
        p = {"id": pid, "title": (title or "Untitled design").strip()[:80], "created": _now(), "updated": _now(),
             "fmt": fmt or {"kind": "auto"}, "messages": [], "items": [], "brand": {}, "memory": [],
             "always_allow": [], "next_y": 0, "status": "idle",
             "model": model if model in chat_models() else ""}
        self.projects[pid] = p
        self.save(p, now=True)
        self.emit({"type": "project", "project": self.summary(p)})
        return self.summary(p)

    def update(self, pid: str, fields: dict) -> dict:
        p = self.get(pid)
        if "title" in fields and str(fields["title"]).strip():
            p["title"] = str(fields["title"]).strip()[:80]
        if isinstance(fields.get("view"), dict):
            p["view"] = {k: float(v) for k, v in fields["view"].items() if k in ("x", "y", "z")}
        if isinstance(fields.get("fmt"), dict):
            p["fmt"] = fields["fmt"]
        if "model" in fields:
            model = str(fields["model"] or "")
            if model and model not in chat_models():
                raise ValueError("That model isn't connected. Pick one from the list.")
            p["model"] = model  # "" = Auto: follow CantoWork's chosen model
        self.save(p)
        self.emit({"type": "project", "project": self.summary(p)})
        return self.summary(p)

    async def delete(self, pid: str):
        p = self.get(pid)
        self.stop(pid)
        self.projects.pop(pid, None)
        try:
            (data_root() / "projects" / f"{pid}.json").unlink(missing_ok=True)
        except Exception:
            pass
        shutil.rmtree(data_root() / "files" / pid, ignore_errors=True)
        self.emit({"type": "project_deleted", "id": p["id"]})

    # ── messages ──────────────────────────────────────────────────────
    def post(self, p: dict, msg: dict) -> dict:
        msg.setdefault("id", _id("m"))
        msg.setdefault("ts", _now())
        msg.setdefault("kind", "text")
        p["messages"].append(msg)
        del p["messages"][:-400]
        self.save(p)
        self.emit({"type": "msg", "pid": p["id"], "msg": msg})
        return msg

    def touch_msg(self, p: dict, msg: dict):
        self.save(p)
        self.emit({"type": "msg", "pid": p["id"], "msg": msg})

    # ── canvas items ──────────────────────────────────────────────────
    def new_row(self, p: dict, label: str = ""):
        y = p.get("next_y", 0)
        self.rows[p["id"]] = {"y": y, "x": 0, "line_h": 0, "label": label[:80], "top": y}

    def place(self, p: dict, item: dict) -> dict:
        """Add an item to the canvas at the end of the current row."""
        row = self.rows.get(p["id"])
        if row is None:
            self.new_row(p)
            row = self.rows[p["id"]]
        item.setdefault("id", _id("it"))
        item.setdefault("created", _now())
        item.setdefault("status", "ready")
        if row.get("run") and not item.get("run"):
            item["run"] = row["run"]
        item.setdefault("title", item["kind"].title())
        if not item.get("tag"):
            word = TAG_WORDS.get(item["kind"], "item")
            n = p.setdefault("tag_counts", {}).get(word, 0) + 1
            p["tag_counts"][word] = n
            item["tag"] = f"{word}{n}"
        if "w" not in item:
            item["w"], item["h"] = display_size(item["kind"], item.get("width"), item.get("height"))
        if row["x"] and row["x"] + item["w"] > ROW_WRAP:
            row["y"] += row["line_h"] + ROW_GAP
            row["x"], row["line_h"] = 0, 0
        item["x"], item["y"] = row["x"], row["y"]
        row["x"] += item["w"] + ITEM_GAP
        row["line_h"] = max(row["line_h"], item["h"])
        p["next_y"] = max(p.get("next_y", 0), row["y"] + row["line_h"] + ROW_GAP)
        p["items"].append(item)
        self.save(p)
        self.emit({"type": "item", "pid": p["id"], "item": item})
        return item

    def touch_item(self, p: dict, item: dict):
        if item.get("kind") and item.get("width") and item.get("status") == "ready" and not item.get("sized"):
            # resize to the real media once it exists (placeholders guess)
            w, h = display_size(item["kind"], item["width"], item["height"])
            item["w"], item["h"] = w, h
            item["sized"] = True
        self.save(p)
        self.emit({"type": "item", "pid": p["id"], "item": item})

    def item(self, p: dict, iid: str) -> dict | None:
        iid = str(iid or "").strip().lstrip("#@")
        return next((i for i in p.get("items", []) if i["id"] == iid or i.get("tag") == iid), None)

    def move_items(self, pid: str, moves: list[dict]):
        p = self.get(pid)
        for m in moves or []:
            it = self.item(p, m.get("id"))
            if it:
                it["x"], it["y"] = float(m.get("x", it["x"])), float(m.get("y", it["y"]))
                if m.get("w"):
                    ratio = it["h"] / max(1, it["w"])
                    it["w"] = max(80.0, float(m["w"]))
                    it["h"] = it["w"] * ratio
        bottom = max([i["y"] + i["h"] for i in p["items"]] or [0])
        p["next_y"] = max(p.get("next_y", 0), bottom + ROW_GAP)
        self.save(p)

    def delete_item(self, pid: str, iid: str):
        p = self.get(pid)
        it = self.item(p, iid)
        if it:
            p["items"].remove(it)
            self.save(p)
            self.emit({"type": "item_deleted", "pid": pid, "id": iid})

    def add_file(self, p: dict, src_path: str, title: str = "", folder: str = "uploads", move: bool = False) -> dict:
        """Put a local file on the canvas (an upload, a stock clip, a file the agent made)."""
        from core.design import providers, render
        name = re.sub(r"[^\w.\-]+", "_", os.path.basename(src_path))[-90:] or "file"
        dest_dir = self.files_dir(p["id"], folder)
        dest = os.path.join(dest_dir, name)
        if os.path.abspath(src_path) != os.path.abspath(dest):
            if os.path.exists(dest):
                base, ext = os.path.splitext(name)
                dest = os.path.join(dest_dir, f"{base}-{secrets.token_hex(2)}{ext}")
            (shutil.move if move else shutil.copy2)(src_path, dest)
        ext = os.path.splitext(dest)[1].lower()
        kind = KIND_BY_EXT.get(ext, "file")
        item = {"kind": kind, "title": title or os.path.splitext(name)[0][:60], "path": dest,
                "src": self.url_for(p["id"], dest), "meta": {"source": folder}}
        if kind == "image":
            try:
                from PIL import Image
                with Image.open(dest) as im:
                    item["width"], item["height"] = im.size
            except Exception:
                item["width"], item["height"] = 1000, 1000
        elif kind == "video":
            item["width"], item["height"] = render.video_size(dest)
            item["meta"]["duration"] = providers.media_duration(dest)
            thumbs = render.video_frames(dest, self.files_dir(p["id"], "thumbs"), os.path.basename(dest), count=1)
            if thumbs:
                item["thumb"] = self.url_for(p["id"], thumbs[0])
        elif kind == "audio":
            item["meta"]["duration"] = providers.media_duration(dest)
        return self.place(p, item)

    # ── a user message starts a run ───────────────────────────────────
    def send(self, pid: str, text: str, fmt: dict | None = None, refs: list | None = None,
             attachments: list | None = None) -> dict:
        p = self.get(pid)
        if pid in self.runs and not self.runs[pid].done():
            raise RuntimeError("Canto Design is still working on this project — wait for it or press Stop.")
        if fmt:
            p["fmt"] = fmt
        if not p["messages"] and (not p["title"] or p["title"] == "Untitled design"):
            p["title"] = _title_from(text)
            self.emit({"type": "project", "project": self.summary(p)})
        msg = self.post(p, {"from": "user", "text": text[:12000], "fmt": p.get("fmt"), "refs": refs or [],
                            "atts": attachments or []})
        self.runs[pid] = asyncio.get_running_loop().create_task(self._run(p, msg))
        return msg

    def stop(self, pid: str):
        for cid in [c for c, v in self.pending.items() if v["pid"] == pid]:
            v = self.pending.pop(cid)
            if not v["future"].done():
                v["future"].cancel()
        t = self.runs.get(pid)
        if t and not t.done():
            t.cancel()
        try:
            from core.design.render import recorder
            if pid in recorder.active:
                recorder.stop(pid)
        except Exception:
            pass

    def _status(self, p: dict, status: str):
        p["status"] = status
        self.emit({"type": "project", "project": self.summary(p)})

    async def _run(self, p: dict, user_msg: dict):
        from core.design.tools import DesignTools
        self._status(p, "working")
        work = self.post(p, {"from": "agent", "kind": "work", "status": "running", "steps": [], "started": _now()})
        self.new_row(p, user_msg["text"])
        self.rows[p["id"]]["run"] = work["id"]
        _run_model.set(p.get("model") or "")
        reply = ""
        try:
            tools = DesignTools(self, p, work)
            schemas = tools.schemas()
            messages = [{"role": "system", "content": self._system(p)}] + self._context(p, user_msg)
            from core.engine import runtime
            from skills.workbench.shell import set_session_cwd
            with runtime.session_scope(f"design:{p['id']}"):
                set_session_cwd(self.files_dir(p["id"]))
                for _ in range(MAX_STEPS):
                    msg = await self.model(messages, schemas, work=work, p=p)
                    calls = msg.tool_calls or []
                    entry = {"role": "assistant", "content": msg.content or ""}
                    if calls:
                        entry["tool_calls"] = [{"id": c.id, "type": "function",
                                                "function": {"name": c.function.name,
                                                             "arguments": c.function.arguments or "{}"}} for c in calls]
                    messages.append(entry)
                    if not calls:
                        reply = _strip_think(msg.content or "")
                        break
                    for c in calls:
                        out = await tools.call(c.function.name, c.function.arguments or "{}")
                        messages.append({"role": "tool", "tool_call_id": c.id, "content": _clip(out, TOOL_OUT_CLIP)})
                    if len(messages) > 60:
                        _shrink(messages)
                else:
                    messages.append({"role": "user", "content": "Stop here and summarise what is done and what's left."})
                    reply = _strip_think((await self.model(messages, None, work=work, p=p)).content or "")
            work["status"] = "done"
        except asyncio.CancelledError:
            work["status"] = "stopped"
            reply = reply or "Stopped."
        except Exception as e:
            log.exception("[DESIGN] run failed")
            work["status"] = "error"
            reply = f"Something went wrong: {str(e)[:300]}"
        finally:
            work["ended"] = _now()
            for st in work["steps"]:
                if st["status"] == "running":
                    st["status"] = "stopped" if work["status"] == "stopped" else "error"
            for it in p["items"]:
                if it.get("status") == "pending" and it.get("run") == work["id"]:
                    it["status"] = "error"
                    it["error"] = "Stopped before it finished."
                    self.touch_item(p, it)
            self.touch_msg(p, work)
            self.post(p, {"from": "agent", "text": (reply or "Done.")[:12000]})
            self._status(p, "idle")
            self.save(p, now=True)
            self.runs.pop(p["id"], None)
            self.rows.pop(p["id"], None)

    # ── model calls ───────────────────────────────────────────────────
    async def model(self, messages: list, tools: list | None, work: dict | None = None, p: dict | None = None,
                    max_tokens: int = 4096, temperature: float = 0.4, timeout: float = 240):
        """One model call over the CantoWork model pool; waits out rate limits
        and outages instead of failing."""
        brain = _brain()
        if self._sem is None:
            self._sem = asyncio.Semaphore(4)
        attempt = 0
        while True:
            names = []
            chosen = (p or {}).get("model") or _run_model.get()
            if chosen and chosen in chat_models():
                names.append(chosen)  # the project's pick first, then the usual backups
            for m in brain._candidate_models():
                if m not in names and len(names) < 5:
                    names.append(m)
            errors = []
            for name in names:
                try:
                    client, api_model = brain._get_client_and_model(name)
                    kwargs = {"model": api_model, "messages": messages, "max_tokens": max_tokens,
                              "temperature": temperature}
                    if tools:
                        kwargs["tools"] = tools
                        kwargs["tool_choice"] = "auto"
                    async with self._sem:
                        resp = await asyncio.wait_for(client.chat.completions.create(**kwargs), timeout=timeout)
                    m = resp.choices[0].message
                    if not (m.content or "").strip() and not m.tool_calls:
                        raise RuntimeError(f"{name} sent an empty reply")
                    if work is not None and work.get("waiting"):
                        work.pop("waiting", None)
                        self.touch_msg(p, work)
                    return m
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    errors.append(e)
                    log.warning("[DESIGN] model %s failed: %s", name, str(e)[:160])
            last = errors[-1] if errors else RuntimeError("no model is set up")
            if errors and all(resilience.classify(e) == "fatal" for e in errors):
                raise RuntimeError(f"no model could answer ({str(last)[:160]})")
            delay = resilience.backoff(attempt, last)
            if work is not None and p is not None:
                work["waiting"] = {"reason": resilience.short_reason(last), "until": _now() + delay}
                self.touch_msg(p, work)
            await resilience.wait_out(delay, key=f"design:{p['id'] if p else 'x'}")
            attempt += 1

    async def write(self, prompt: str, history: list | None = None, max_tokens: int = 14000) -> str:
        """A writer call (HTML layouts, compositions). Returns the HTML."""
        messages = (history or []) + [{"role": "user", "content": prompt}]
        last = ""
        for _ in range(2):
            m = await self.model(messages, None, max_tokens=max_tokens, temperature=0.55, timeout=300)
            html = strip_html(_strip_think(m.content or ""))
            if "<" in html and len(html) > 300 and ("</html>" in html.lower() or "</body>" in html.lower()):
                return html
            last = html
            messages = messages + [{"role": "assistant", "content": m.content or ""},
                                   {"role": "user", "content": "That wasn't a complete HTML file. Return ONLY the "
                                                               "complete HTML document, from <!doctype html> to </html>."}]
        if last and "<" in last:
            return last
        raise RuntimeError("the writer model didn't return HTML")

    async def text(self, prompt: str, max_tokens: int = 1200) -> str:
        m = await self.model([{"role": "user", "content": prompt}], None, max_tokens=max_tokens, temperature=0.5)
        return _strip_think(m.content or "").strip()

    # ── prompt + context ──────────────────────────────────────────────
    def brand_text(self, p: dict) -> str:
        b = p.get("brand") or {}
        if not b:
            return ""
        parts = []
        if b.get("name"):
            parts.append(f"name {b['name']}")
        if b.get("colors"):
            parts.append("colours " + ", ".join(b["colors"]))
        if b.get("fonts"):
            parts.append("fonts " + ", ".join(b["fonts"]))
        if b.get("logo"):
            parts.append("logo file " + os.path.basename(b["logo"]))
        if b.get("voice"):
            parts.append(f"tone {b['voice']}")
        if b.get("notes"):
            parts.append(b["notes"])
        return "BRAND KIT (always apply): " + "; ".join(parts) + "\n"

    def use_business_brand(self, pid: str, biz_id: str = "") -> dict:
        """Fill the project's brand kit from a Business Builder business: its name, logo and the colours
        and fonts of its own website (core/business_context.brand_kit). Only what exists is copied."""
        from core import business_context as bc
        p = self.get(pid)
        kit = bc.brand_kit(biz_id)
        if not kit:
            raise KeyError("No business to take the brand from.")
        b = p.setdefault("brand", {})
        b["name"] = kit["name"][:60]
        b["business"] = kit["business"]
        if kit.get("colors"):
            b["colors"] = kit["colors"][:8]
        if kit.get("fonts"):
            b["fonts"] = kit["fonts"][:3]
        if kit.get("logo") and os.path.exists(kit["logo"]):
            dest = os.path.join(self.files_dir(pid, "brand"), f"logo-{kit['business']}" + os.path.splitext(kit["logo"])[1].lower())
            shutil.copy2(kit["logo"], dest)
            b["logo"] = dest
            b["logo_src"] = self.url_for(pid, dest)
        notes = [x for x in (kit.get("tagline") and f"Tagline: {kit['tagline']}",
                             kit.get("audience") and f"Audience: {kit['audience']}") if x]
        if notes:
            b["notes"] = " ".join(notes)[:600]
        self.save(p)
        self.emit({"type": "brand", "pid": pid, "brand": b})
        return b

    def business_text(self, p: dict) -> str:
        """The business this project is for (when its brand came from Business Builder)."""
        bid = (p.get("brand") or {}).get("business")
        if not bid:
            return ""
        try:
            from core import business_context as bc
            body = bc.card(bid)
        except Exception:
            return ""
        return ("\nTHE BUSINESS THIS PROJECT IS FOR (from Business Builder; use real details only, never invent "
                "prices, reviews, results or claims):\n" + body[:2500] + "\n") if body else ""

    def fmt_text(self, fmt: dict | None) -> str:
        fmt = fmt or {}
        if fmt.get("kind") in ("image", "video") and fmt.get("width"):
            s = f"{fmt['kind']} {int(fmt['width'])}x{int(fmt['height'])}"
            if fmt.get("ratio"):
                s += f" ({fmt['ratio']})"
            if fmt["kind"] == "video" and fmt.get("duration"):
                s += f", about {int(fmt['duration'])} s"
            return s
        if fmt.get("kind") in ("image", "video"):
            return f"{fmt['kind']}, you choose the size"
        return "auto (choose what suits the request)"

    def _system(self, p: dict) -> str:
        memory = "\n".join(f"- {m}" for m in (p.get("memory") or [])[-30:])
        return prompts.AGENT_SYSTEM.format(
            today=datetime.date.today().strftime("%A %d %B %Y"), title=p["title"], fmt=self.fmt_text(p.get("fmt")),
            brand=(("\n" + self.brand_text(p)) if p.get("brand") else "") + self.business_text(p),
            memory=("\nNotes about this project:\n" + memory) if memory else "")

    def inventory(self, p: dict, limit: int = 40) -> str:
        rows = []
        for it in p.get("items", [])[-limit:]:
            if it.get("status") == "error":
                continue
            size = f"{it.get('width')}x{it.get('height')}" if it.get("width") else ""
            desc = (it.get("meta") or {}).get("prompt") or (it.get("meta") or {}).get("brief") or ""
            extra = f", {(it.get('meta') or {}).get('duration')}s" if (it.get("meta") or {}).get("duration") else ""
            rows.append(f"- {it['id']} @{it.get('tag', '')} · {it['kind']} · \"{it['title']}\" {size}{extra}"
                        + (f" — {desc[:90]}" if desc else ""))
        return "\n".join(rows) or "- (empty)"

    def _context(self, p: dict, user_msg: dict) -> list[dict]:
        out = []
        for m in p["messages"][:-1][-CONTEXT_MESSAGES:]:
            if m.get("kind") != "text" or not m.get("text"):
                continue
            role = "user" if m["from"] == "user" else "assistant"
            out.append({"role": role, "content": m["text"][:4000]})
        merged = []
        for m in out:
            if merged and merged[-1]["role"] == m["role"]:
                merged[-1]["content"] += "\n\n" + m["content"]
            else:
                merged.append(dict(m))
        extra = [f"[Format picked in the composer: {self.fmt_text(user_msg.get('fmt'))}]"]
        if user_msg.get("refs"):
            tagged = [self.item(p, r) for r in user_msg["refs"]]
            extra.append("[The user tagged these canvas items: " + ", ".join(
                f"@{t.get('tag')} = {t['id']} ({t['kind']} \"{t['title']}\")" for t in tagged if t) + "]")
        if user_msg.get("atts"):
            extra.append("[The user attached: " + ", ".join(
                f"{a.get('id')} ({a.get('kind')} \"{a.get('title')}\")" for a in user_msg["atts"]) + "]")
        extra.append("[Canvas items so far:\n" + self.inventory(p) + "]")
        merged.append({"role": "user", "content": user_msg["text"] + "\n\n" + "\n".join(extra)})
        if merged[0]["role"] == "assistant":
            merged.insert(0, {"role": "user", "content": "(earlier in this project)"})
        return merged

    # ── cards ─────────────────────────────────────────────────────────
    async def card(self, p: dict, card: dict):
        cid = _id("c")
        msg = self.post(p, {"from": "agent", "kind": card["kind"], "card": dict(card, id=cid), "status": "waiting"})
        fut = asyncio.get_running_loop().create_future()
        self.pending[cid] = {"future": fut, "pid": p["id"], "msg": msg}
        self._status(p, "waiting")
        self._notify_app(p, card)
        try:
            value = await fut
        finally:
            self.pending.pop(cid, None)
            self._status(p, "working")
        msg["status"] = "answered"
        msg["answer"] = value
        self.touch_msg(p, msg)
        return value

    async def approve(self, p: dict, title: str, detail: str, key: str) -> bool:
        if key in (p.get("always_allow") or []):
            return True
        value = await self.card(p, {"kind": "approval", "title": title, "detail": detail[:1500]})
        choice = (value or {}).get("choice")
        if choice == "always":
            p["always_allow"] = sorted(set(p.get("always_allow") or []) | {key})
            self.save(p)
        return choice in ("allow", "always")

    async def ask(self, p: dict, args: dict) -> str:
        questions = normalize_questions(args)
        if not questions:
            return "ask_user needs at least one question."
        value = await self.card(p, {"kind": "question", "title": str(args.get("title") or "")[:80],
                                    "questions": questions})
        return answers_text(questions, value)

    def answer(self, cid: str, value: dict):
        v = self.pending.get(cid)
        if not v:
            raise KeyError("That card was already answered.")
        if not v["future"].done():
            v["future"].set_result(value if isinstance(value, dict) else {})

    def _notify_app(self, p: dict, card: dict):
        try:
            from core.web_server import broadcast_app
            asyncio.get_running_loop().create_task(broadcast_app({
                "type": "agent_needs_you", "source": "design", "pid": p["id"], "name": "Canto Design",
                "kind": card["kind"],
                "title": card.get("title") or ((card.get("questions") or [{}])[0].get("question", ""))}))
        except Exception:
            pass


def _title_from(text: str) -> str:
    t = re.sub(r"\s+", " ", re.sub(r"[@#][\w.-]+", "", text or "")).strip(" .!?")
    words = t.split(" ")
    t = " ".join(words[:7]) + ("…" if len(words) > 7 else "")
    return (t[:1].upper() + t[1:])[:70] or "Untitled design"


def _clip(text: str, n: int) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[: n - 1000] + "\n…[trimmed]…\n" + text[-800:]


def _shrink(messages: list):
    """Trim old tool output on long runs (keeps the most recent rounds whole)."""
    for m in messages[1:-24]:
        if m.get("role") == "tool" and len(m.get("content") or "") > 600:
            m["content"] = m["content"][:500] + "\n…[older output trimmed]"


studio = DesignStudio()
