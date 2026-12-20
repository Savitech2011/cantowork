"""Notebooks on disk + live events + background jobs.

data/notebooks/<id>.json          the notebook (sources meta, notes, chat, studio items)
data/notebooks/files/<id>/        uploads, source texts, studio files (audio, video, pptx…)
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import secrets
import shutil
import time
from pathlib import Path

from utils.logger import get_logger

log = get_logger("notebook")

MAX_SOURCES = 50
EMOJIS = ["📘", "📗", "📙", "📕", "🧠", "🔬", "🧪", "🌍", "📐", "🧬", "💡", "🎓", "📊", "🏛️", "🎨", "⚙️", "🩺", "📜", "🌱", "🚀"]
COLORS = ["#6b5cff", "#0ea5c4", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#8b5cf6", "#14b8a6", "#f97316", "#3b82f6"]


def _now() -> float:
    return time.time()


def _id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(4)}"


def data_root() -> Path:
    from utils.paths import get_data_dir
    p = Path(get_data_dir()) / "notebooks"
    (p / "files").mkdir(parents=True, exist_ok=True)
    return p


class Notebooks:
    def __init__(self):
        self.cache: dict[str, dict] = {}
        self.clients: set = set()
        self.indexes: dict[str, tuple] = {}          # nb id -> (signature, Index)
        self.tasks: dict[str, asyncio.Task] = {}     # job id -> task
        self.turns: dict[str, dict] = {}             # nb id -> live chat turn
        self._save_timers: dict[str, asyncio.TimerHandle] = {}
        self._heavy: asyncio.Semaphore | None = None
        self._loaded = False

    # ── disk ──────────────────────────────────────────────────────────
    def load(self):
        self.start_reminders()
        if self._loaded:
            return
        self._loaded = True
        for f in data_root().glob("*.json"):
            try:
                nb = json.loads(f.read_text(encoding="utf-8"))
                # anything that was running when CantoWork closed didn't finish
                for s in nb.get("sources", []):
                    if s.get("status") == "processing":
                        s.update(status="error", error="CantoWork closed before this source finished. Remove it and add it again.")
                for it in nb.get("studio", []):
                    if it.get("status") in ("queued", "running"):
                        it.update(status="error", error="CantoWork closed before this finished. Try again.")
                self.cache[nb["id"]] = nb
            except Exception as e:
                log.warning("[NOTEBOOK] couldn't load %s: %s", f.name, e)

    def _write(self, nb: dict):
        path = data_root() / f"{nb['id']}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(nb, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)

    def save(self, nb: dict, now: bool = False):
        nb["updated"] = _now()
        if now:
            self._write(nb)
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._write(nb)
            return
        h = self._save_timers.pop(nb["id"], None)
        if h:
            h.cancel()
        self._save_timers[nb["id"]] = loop.call_later(0.6, self._write, nb)

    def files_dir(self, nid: str, *sub: str) -> str:
        p = data_root() / "files" / nid
        for s in sub:
            p = p / s
        p.mkdir(parents=True, exist_ok=True)
        return str(p)

    def url_for(self, nid: str, path: str) -> str:
        rel = os.path.relpath(path, data_root() / "files" / nid).replace("\\", "/")
        return f"/api/notebooks/{nid}/files/{rel}"

    def resolve_file(self, nid: str, rel: str) -> str | None:
        base = (data_root() / "files" / nid).resolve()
        target = (base / rel).resolve()
        if base not in target.parents:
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

    def emit_source(self, nb: dict, s: dict):
        self.emit({"type": "source", "nb": nb["id"], "source": self.source_view(s)})

    def emit_item(self, nb: dict, it: dict):
        self.emit({"type": "studio", "nb": nb["id"], "item": it})

    # ── notebooks ─────────────────────────────────────────────────────
    def get(self, nid: str) -> dict:
        self.load()
        nb = self.cache.get(nid)
        if not nb:
            raise KeyError("That notebook doesn't exist any more.")
        return nb

    def summary(self, nb: dict) -> dict:
        return {"id": nb["id"], "title": nb["title"], "emoji": nb.get("emoji", "📘"), "color": nb.get("color"),
                "created": nb["created"], "updated": nb["updated"], "sources": len(nb.get("sources", [])),
                "studio": len([i for i in nb.get("studio", []) if i.get("status") == "ready"]),
                "pinned": bool(nb.get("pinned"))}

    def list(self) -> list[dict]:
        self.load()
        return sorted((self.summary(nb) for nb in self.cache.values()), key=lambda x: -x["updated"])

    def source_view(self, s: dict) -> dict:
        return {k: v for k, v in s.items() if k != "text"}

    def view(self, nid: str) -> dict:
        nb = self.get(nid)
        out = {k: v for k, v in nb.items() if k != "sources"}
        out["sources"] = [self.source_view(s) for s in nb.get("sources", [])]
        out["turn"] = self.turns.get(nid)
        out["max_sources"] = MAX_SOURCES
        out["weak"] = self.weak_topics(nb)
        return out

    def create(self, title: str = "", emoji: str = "") -> dict:
        self.load()
        nb = {"id": _id("nb"), "title": (title or "Untitled notebook")[:120], "emoji": emoji or random.choice(EMOJIS),
              "color": random.choice(COLORS), "created": _now(), "updated": _now(), "auto_title": not title,
              "sources": [], "notes": [], "messages": [], "studio": [], "guide": None,
              "chat_cfg": {"style": "default", "custom": "", "length": "default"}}
        self.cache[nb["id"]] = nb
        self.save(nb, now=True)
        return nb

    def update(self, nid: str, fields: dict) -> dict:
        nb = self.get(nid)
        if "title" in fields and str(fields["title"]).strip():
            nb["title"] = str(fields["title"]).strip()[:120]
            nb["auto_title"] = False
        if "emoji" in fields and fields["emoji"]:
            nb["emoji"] = str(fields["emoji"])[:8]
        if "pinned" in fields:
            nb["pinned"] = bool(fields["pinned"])
        if isinstance(fields.get("chat_cfg"), dict):
            c = fields["chat_cfg"]
            nb["chat_cfg"] = {"style": c.get("style") if c.get("style") in ("default", "guide", "analyst", "custom") else "default",
                              "custom": str(c.get("custom") or "")[:2000],
                              "length": c.get("length") if c.get("length") in ("default", "shorter", "longer") else "default"}
        self.save(nb)
        self.emit({"type": "notebook", "nb": nid, "summary": self.summary(nb), "chat_cfg": nb.get("chat_cfg")})
        return self.summary(nb)

    def delete(self, nid: str):
        nb = self.get(nid)
        for jid, t in list(self.tasks.items()):
            if jid.startswith(nid + ":"):
                t.cancel()
        self.cache.pop(nid, None)
        self.indexes.pop(nid, None)
        try:
            (data_root() / f"{nid}.json").unlink(missing_ok=True)
        except OSError:
            pass
        shutil.rmtree(data_root() / "files" / nb["id"], ignore_errors=True)
        from core.knowledge import forget_source
        forget_source(f"notebook:{nid}:")
        forget_source(f"note:{nid}:")

    def clear_chat(self, nid: str):
        nb = self.get(nid)
        nb["messages"] = []
        self.save(nb)

    # ── jobs ──────────────────────────────────────────────────────────
    def run(self, nb: dict, key: str, coro):
        jid = f"{nb['id']}:{key}"

        async def wrap():
            try:
                await coro
            except asyncio.CancelledError:
                pass
            except Exception as e:
                log.exception("[NOTEBOOK] job %s failed: %s", jid, e)
            finally:
                self.tasks.pop(jid, None)
        self.tasks[jid] = asyncio.get_running_loop().create_task(wrap())
        return jid

    def heavy(self) -> asyncio.Semaphore:
        if self._heavy is None:
            self._heavy = asyncio.Semaphore(2)
        return self._heavy

    # ── sources ───────────────────────────────────────────────────────
    def _new_source(self, nb: dict, title: str, kind: str, origin: str = "", **extra) -> dict:
        if len(nb["sources"]) >= MAX_SOURCES:
            raise ValueError(f"A notebook can hold up to {MAX_SOURCES} sources. Remove one to add more.")
        s = {"id": _id("s"), "title": (title or "Untitled source")[:160], "kind": kind, "origin": origin,
             "added": _now(), "status": "processing", "enabled": True, "chars": 0, "summary": "", "topics": [],
             **extra}
        nb["sources"].append(s)
        self.save(nb)
        self.emit_source(nb, s)
        return s

    def source(self, nb: dict, sid: str) -> dict:
        s = next((x for x in nb["sources"] if x["id"] == sid), None)
        if not s:
            raise KeyError("That source doesn't exist any more.")
        return s

    def source_text(self, nb: dict, s: dict) -> str:
        p = os.path.join(self.files_dir(nb["id"], "sources"), f"{s['id']}.txt")
        try:
            with open(p, encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def add_file(self, nid: str, path: str, name: str) -> dict:
        from core.notebook import sources as S
        nb = self.get(nid)
        s = self._new_source(nb, os.path.splitext(name)[0], S.kind_of(name), origin=name,
                             file=self.url_for(nid, path))
        self.run(nb, f"src:{s['id']}", self._ingest(nb, s, lambda: S.read_file(path)))
        return self.source_view(s)

    def add_url(self, nid: str, url: str) -> dict:
        from core.notebook import sources as S
        nb = self.get(nid)
        url = url.strip()
        kind = "youtube" if S.youtube_id(url) else "web"
        s = self._new_source(nb, url, kind, origin=url, url=url)

        async def read():
            d = await S.read_url(url)
            if d.get("title"):
                s["title"] = d["title"][:160]
            s["kind"] = d.get("kind", kind)
            if d.get("video_id"):
                s["video_id"] = d["video_id"]
            return d["text"]
        self.run(nb, f"src:{s['id']}", self._ingest(nb, s, read))
        return self.source_view(s)

    def add_text(self, nid: str, text: str, title: str = "", kind: str = "text", origin: str = "") -> dict:
        nb = self.get(nid)
        text = str(text or "").strip()
        if len(text) < 2:
            raise ValueError("Paste some text first.")
        first = re.sub(r"^#+\s*", "", text.splitlines()[0]).strip()
        s = self._new_source(nb, title or first[:70] or "Pasted text", kind, origin=origin or "Pasted text")

        async def read():
            return text
        self.run(nb, f"src:{s['id']}", self._ingest(nb, s, read))
        return self.source_view(s)

    # ── Add your business (core/notebook/business.py) ────────────────
    def add_business(self, nid: str, biz_id: str, packs: list[str]) -> list[dict]:
        """One source per pack (research: one per report), each rebuildable with sync_source."""
        from core.notebook import business as B
        nb = self.get(nid)
        packs = [p for p in packs if p in B.PACKS] or list(B.DEFAULT_PACKS)
        built = []
        for key in packs:
            for ref, title, text in B.build(biz_id, key):
                built.append((key, ref, title, text))
        if len(nb["sources"]) + len(built) > MAX_SOURCES:
            raise ValueError(f"That would go over {MAX_SOURCES} sources. Remove some sources or pick fewer packs.")
        added = []
        for key, ref, title, text in built:
            s = self._new_source(nb, title, "business", origin=B.origin(biz_id, key, ref),
                                 biz=biz_id, pack=key, synced=_now())

            async def read(text=text):
                return text
            self.run(nb, f"src:{s['id']}", self._ingest(nb, s, read))
            added.append(self.source_view(s))
        return added

    def sync_source(self, nid: str, sid: str) -> dict:
        """Rebuild a business source from Business Builder's latest records."""
        from core.notebook import business as B
        nb = self.get(nid)
        s = self.source(nb, sid)
        o = B.parse_origin(s.get("origin", ""))
        if not o:
            raise ValueError("Only sources added from your business can be synced.")
        bid, key, ref = o
        if f"{nb['id']}:src:{s['id']}" in self.tasks:
            raise ValueError("This source is already being updated.")
        built = B.build(bid, key, ref)
        text = built[0][2]
        if not ref:
            s["title"] = built[0][1][:160]
        s.update(status="processing", synced=_now())
        self.save(nb)
        self.emit_source(nb, s)

        async def read():
            return text
        self.run(nb, f"src:{s['id']}", self._ingest(nb, s, read))
        return self.source_view(s)

    async def _ingest(self, nb: dict, s: dict, reader):
        from core.notebook import sources as S, studio as G
        try:
            text = S.clean_text(await reader())
            if len(text) < 20:
                raise RuntimeError("We couldn't find any readable text in this source.")
            with open(os.path.join(self.files_dir(nb["id"], "sources"), f"{s['id']}.txt"), "w", encoding="utf-8") as f:
                f.write(text)
            s["chars"] = len(text)
            s["words"] = len(text.split())
            s["status"] = "ready"
            s.pop("error", None)
            self.indexes.pop(nb["id"], None)
            self.save(nb)
            self.emit_source(nb, s)
        except Exception as e:
            msg = str(e).strip() or e.__class__.__name__
            log.warning("[NOTEBOOK] source %s failed: %s", s["title"], msg)
            s.update(status="error", error=msg[:400])
            self.save(nb)
            self.emit_source(nb, s)
            return
        # source guide (summary + key topics), then the notebook overview
        try:
            g = await G.source_guide(s["title"], text)
            s["summary"], s["topics"] = g.get("summary", ""), g.get("topics", [])[:8]
            if g.get("title") and s["kind"] in ("text", "audio", "image") and s["title"] in ("Pasted text",):
                s["title"] = g["title"][:120]
            self.save(nb)
            self.emit_source(nb, s)
        except Exception as e:
            log.info("[NOTEBOOK] source guide skipped: %s", e)
        self.refresh_guide(nb)

    def refresh_guide(self, nb: dict):
        """Re-write the notebook overview a moment after sources settle."""
        from core.notebook import studio as G
        if any(x["status"] == "processing" for x in nb["sources"]):
            return

        async def go():
            await asyncio.sleep(0.8)
            ready = [x for x in nb["sources"] if x["status"] == "ready"]
            if not ready:
                nb["guide"] = None
                self.save(nb)
                self.emit({"type": "guide", "nb": nb["id"], "guide": None})
                return
            self.emit({"type": "guide", "nb": nb["id"], "guide": {**(nb.get("guide") or {}), "loading": True}})
            try:
                g = await G.notebook_guide(nb, ready)
            except Exception as e:
                log.info("[NOTEBOOK] guide failed: %s", e)
                g = {"summary": "", "questions": []}
            nb["guide"] = {"summary": g.get("summary", ""), "questions": g.get("questions", [])[:3],
                           "updated": _now()}
            if nb.get("auto_title") and g.get("title"):
                nb["title"] = g["title"][:90]
                if g.get("emoji"):
                    nb["emoji"] = g["emoji"][:4]
                nb["auto_title"] = False
                self.emit({"type": "notebook", "nb": nb["id"], "summary": self.summary(nb)})
            self.save(nb)
            self.emit({"type": "guide", "nb": nb["id"], "guide": nb["guide"]})
        self.run(nb, "guide", go())

    def update_source(self, nid: str, sid: str, fields: dict) -> dict:
        nb = self.get(nid)
        s = self.source(nb, sid)
        if "title" in fields and str(fields["title"]).strip():
            s["title"] = str(fields["title"]).strip()[:160]
        if "enabled" in fields:
            s["enabled"] = bool(fields["enabled"])
        self.save(nb)
        return self.source_view(s)

    def set_all_enabled(self, nid: str, on: bool):
        nb = self.get(nid)
        for s in nb["sources"]:
            s["enabled"] = bool(on)
        self.save(nb)

    def delete_source(self, nid: str, sid: str):
        nb = self.get(nid)
        nb["sources"] = [s for s in nb["sources"] if s["id"] != sid]
        t = self.tasks.get(f"{nid}:src:{sid}")
        if t:
            t.cancel()
        try:
            os.remove(os.path.join(self.files_dir(nid, "sources"), f"{sid}.txt"))
        except OSError:
            pass
        self.indexes.pop(nid, None)
        self.save(nb)
        self.refresh_guide(nb)
        from core.knowledge import forget_source
        forget_source(f"notebook:{nid}:{sid}")

    # ── passages ──────────────────────────────────────────────────────
    def passages(self, nb: dict, only: list[str] | None = None) -> list[dict]:
        from core.notebook import sources as S
        ready = [s for s in nb["sources"] if s["status"] == "ready"]
        sig = tuple((s["id"], s.get("chars")) for s in ready)
        cached = self.indexes.get(nb["id"])
        if not cached or cached[0] != sig:
            ps = []
            for s in ready:
                for i, t in enumerate(S.chunk(self.source_text(nb, s))):
                    ps.append({"sid": s["id"], "i": i, "text": t})
            self.indexes[nb["id"]] = (sig, ps, S.Index(ps))
        _, ps, _ = self.indexes[nb["id"]]
        if only is None:
            return ps
        keep = set(only)
        return [p for p in ps if p["sid"] in keep]

    def index(self, nb: dict):
        self.passages(nb)
        return self.indexes[nb["id"]][2]

    def digest(self, nb: dict, budget: int = 60000, only: list[str] | None = None) -> str:
        """All selected sources, shortened evenly to fit the budget — for Studio generators."""
        srcs = [s for s in nb["sources"] if s["status"] == "ready" and (s["enabled"] if only is None else s["id"] in only)]
        if not srcs:
            return ""
        per = max(2500, budget // len(srcs))
        parts = []
        for s in srcs:
            t = self.source_text(nb, s)
            if len(t) > per:
                head = t[: int(per * 0.7)]
                # sample the rest so the end of a long source isn't lost
                rest = t[int(per * 0.7):]
                step = max(1, len(rest) // max(1, int(per * 0.3) // 600))
                samples = [rest[k:k + 600] for k in range(0, len(rest), step)][: int(per * 0.3) // 600]
                t = head + "\n…\n" + "\n…\n".join(samples)
            parts.append(f"=== SOURCE: {s['title']} ===\n{t}")
        return "\n\n".join(parts)

    # ── notes ─────────────────────────────────────────────────────────
    def add_note(self, nid: str, title: str = "", body: str = "", kind: str = "note", meta: dict | None = None) -> dict:
        nb = self.get(nid)
        n = {"id": _id("n"), "title": (title or "New note")[:140], "body": str(body or "")[:200000], "kind": kind,
             "created": _now(), "updated": _now(), **(meta or {})}
        nb["notes"].insert(0, n)
        self.save(nb)
        self.emit({"type": "notes", "nb": nid, "notes": nb["notes"]})
        return n

    def update_note(self, nid: str, noteid: str, fields: dict) -> dict:
        nb = self.get(nid)
        n = next((x for x in nb["notes"] if x["id"] == noteid), None)
        if not n:
            raise KeyError("That note doesn't exist any more.")
        if "title" in fields:
            n["title"] = str(fields["title"] or "Untitled note")[:140]
        if "body" in fields:
            n["body"] = str(fields["body"] or "")[:200000]
        n["updated"] = _now()
        self.save(nb)
        return n

    def delete_note(self, nid: str, noteid: str):
        nb = self.get(nid)
        nb["notes"] = [n for n in nb["notes"] if n["id"] != noteid]
        self.save(nb)
        from core.knowledge import forget_source
        forget_source(f"note:{nid}:{noteid}")

    def note_to_source(self, nid: str, noteid: str) -> dict:
        nb = self.get(nid)
        n = next((x for x in nb["notes"] if x["id"] == noteid), None)
        if not n:
            raise KeyError("That note doesn't exist any more.")
        return self.add_text(nid, n["body"], title=n["title"], kind="note", origin="Your note")

    # ── studio items ──────────────────────────────────────────────────
    def item(self, nb: dict, iid: str) -> dict:
        it = next((x for x in nb["studio"] if x["id"] == iid), None)
        if not it:
            raise KeyError("That item doesn't exist any more.")
        return it

    def new_item(self, nb: dict, kind: str, title: str, options: dict) -> dict:
        it = {"id": _id("i"), "type": kind, "title": title, "status": "queued", "progress": 0, "label": "Queued",
              "created": _now(), "options": options, "sources": [s["id"] for s in nb["sources"]
                                                                  if s["status"] == "ready" and s["enabled"]]}
        nb["studio"].insert(0, it)
        self.save(nb)
        self.emit_item(nb, it)
        return it

    def progress(self, nb: dict, it: dict, pct: float, label: str):
        it["progress"] = max(it.get("progress", 0), min(99, round(pct)))
        it["label"] = label
        it["status"] = "running"
        self.emit_item(nb, it)

    def update_item(self, nid: str, iid: str, fields: dict) -> dict:
        nb = self.get(nid)
        it = self.item(nb, iid)
        if "title" in fields and str(fields["title"]).strip():
            it["title"] = str(fields["title"]).strip()[:140]
        if isinstance(fields.get("review"), dict):        # flashcard spaced-repetition state / quiz results
            keep = (it.get("review") or {}).get("attempts")
            it["review"] = fields["review"]
            if keep and "attempts" not in it["review"]:
                it["review"]["attempts"] = keep
        if it.get("type") == "plan" and isinstance(it.get("data"), dict):
            d = it["data"]
            if isinstance(fields.get("session"), dict):    # tick a study session done / not done
                s = next((x for x in d.get("sessions", []) if x["id"] == fields["session"].get("id")), None)
                if s:
                    s["done"] = bool(fields["session"].get("done"))
            if "remind_at" in fields:
                v = str(fields.get("remind_at") or "")
                d["remind_at"] = v if re.match(r"^\d{1,2}:\d{2}$", v) else ""
        self.save(nb)
        return it

    # ── progress / weak topics ────────────────────────────────────────
    def record_progress(self, nb: dict, results: list[dict], source: str = ""):
        """results: [{topic, ok}] from quizzes, flashcards and exams."""
        topics = nb.setdefault("progress", {}).setdefault("topics", {})
        for r in results or []:
            t = str((r or {}).get("topic") or "").strip()[:60]
            if not t:
                continue
            row = topics.setdefault(t, {"right": 0, "wrong": 0, "last": 0, "from": []})
            row["right" if r.get("ok") else "wrong"] += 1
            row["last"] = _now()
            if source and source not in row["from"]:
                row["from"].append(source)
        self.save(nb)
        self.emit({"type": "progress", "nb": nb["id"], "progress": nb["progress"]})

    def weak_topics(self, nb: dict) -> list[str]:
        rows = (nb.get("progress") or {}).get("topics") or {}
        scored = []
        for t, r in rows.items():
            n = r["right"] + r["wrong"]
            if n and r["wrong"]:
                scored.append((r["right"] / n, -r["wrong"], t))
        return [t for acc, _, t in sorted(scored) if acc < 0.75]

    # ── study-plan reminders (desktop notifications while CantoWork runs) ──
    def start_reminders(self):
        if getattr(self, "_rem_task", None):
            return
        try:
            self._rem_task = asyncio.get_running_loop().create_task(self._reminder_loop())
        except RuntimeError:
            self._rem_task = None

    async def _reminder_loop(self):
        import datetime as dt
        while True:
            try:
                now = dt.datetime.now()
                today, hm = now.date().isoformat(), now.strftime("%H:%M")
                for nb in list(self.cache.values()):
                    for it in nb.get("studio", []):
                        d = it.get("data") if it.get("type") == "plan" and it.get("status") == "ready" else None
                        if not d or not d.get("remind_at"):
                            continue
                        at = d["remind_at"].zfill(5)
                        for s in d.get("sessions", []):
                            if s["date"] == today and not s.get("done") and not s.get("notified") and hm >= at:
                                s["notified"] = True
                                self.save(nb)
                                try:
                                    from core import desktop_notify
                                    desktop_notify.show(f"Study time · {nb['title']}",
                                                        f"Today: {s['topic']}. " + "; ".join(s.get("tasks", [])[:3]),
                                                        tag=f"nbplan-{s['id']}", force=True)
                                except Exception as e:
                                    log.info("[NOTEBOOK] reminder not shown: %s", e)
                                self.emit({"type": "reminder", "nb": nb["id"], "item": it["id"], "session": s})
            except Exception as e:
                log.warning("[NOTEBOOK] reminder loop: %s", e)
            await asyncio.sleep(60)

    # ── sharing: one-file notebook packages ───────────────────────────
    def package(self, nid: str) -> str:
        """Zip the notebook (data + source texts + Studio files) for a classmate. Uploads stay out (size)."""
        import zipfile
        nb = self.get(nid)
        out = os.path.join(self.files_dir(nid), "_share.cantonb")
        base = data_root() / "files" / nid
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            clean = json.loads(json.dumps(nb))
            clean.pop("research", None)
            clean["shared_from"] = {"title": nb["title"], "at": _now()}
            z.writestr("notebook.json", json.dumps(clean, ensure_ascii=False))
            for root, _, files in os.walk(base):
                rel_root = os.path.relpath(root, base)
                if rel_root.split(os.sep)[0] in ("uploads",) or rel_root.startswith("_"):
                    continue
                for f in files:
                    if f.startswith("_share") or f.endswith(".tmp"):
                        continue
                    p = os.path.join(root, f)
                    if os.path.getsize(p) > 150 * 1024 * 1024:
                        continue
                    z.write(p, "files/" + os.path.relpath(p, base).replace("\\", "/"))
        return out

    def import_package(self, path: str) -> dict:
        import zipfile
        self.load()
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "notebook.json" not in names:
                raise ValueError("That isn't a Canto Notebook file.")
            old = json.loads(z.read("notebook.json").decode("utf-8"))
            if not isinstance(old, dict) or "id" not in old:
                raise ValueError("That notebook file is damaged.")
            new_id = _id("nb")
            nb = json.loads(json.dumps(old).replace(f"/api/notebooks/{old['id']}/", f"/api/notebooks/{new_id}/"))
            nb.update(id=new_id, created=_now(), updated=_now(), auto_title=False, pinned=False)
            nb["title"] = (old.get("title") or "Shared notebook")[:110]
            for s in nb.get("sources", []):
                if s.get("status") != "ready":
                    s.update(status="error", error=s.get("error") or "This source didn't come with the shared file.")
                s.pop("file", None)                      # the original upload isn't included
            for it in nb.get("studio", []):
                it.pop("media_path", None)
                if it.get("status") != "ready":
                    it.update(status="error", error="This item wasn't finished when the notebook was shared.")
            base = (data_root() / "files" / new_id).resolve()
            for n in names:
                if not n.startswith("files/") or n.endswith("/"):
                    continue
                target = (base / n[len("files/"):]).resolve()
                if base not in target.parents:          # zip-slip guard
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
            for it in nb.get("studio", []):              # videos rendered outside the notebook folder
                if it.get("type") == "video" and it.get("file", "").endswith("/media"):
                    p = base / "studio" / it["id"] / "overview.mp4"
                    if p.exists():
                        it["file"] = self.url_for(new_id, str(p))
        self.cache[new_id] = nb
        self.save(nb, now=True)
        return nb

    def delete_item(self, nid: str, iid: str):
        nb = self.get(nid)
        t = self.tasks.get(f"{nid}:studio:{iid}")
        if t:
            t.cancel()
        nb["studio"] = [x for x in nb["studio"] if x["id"] != iid]
        d = os.path.join(data_root(), "files", nid, "studio", iid)
        shutil.rmtree(d, ignore_errors=True)
        self.save(nb)


notebooks = Notebooks()
