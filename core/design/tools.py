"""
Canto Design — the design agent's tools

Own tools (everything they make lands on the project canvas):
  generate_image     AI pictures (no text) — NVIDIA FLUX → Pollinations
  design_graphic     ads, posts, posters, banners, thumbnails, listings:
                     HTML layout over the pictures → PNG, with a layout audit
                     and one automatic fix pass; extra sizes on request
  design_website     a real responsive single-file site + desktop/mobile shots
  capture_website    screenshots + design system of a live site (for cloning)
  create_video       HyperFrames motion video: footage, images, voiceover,
                     captions, transitions → MP4
  edit_item          change a design / site / video / image (new version)
  resize_design      re-compose a layout for other sizes
  make_voiceover     Fish Audio S2.1 Pro Free → Gemini → Edge
  record_screen      record the screen or one window (real app footage)
  review_design      a vision model's honest critique of a result
  add_to_canvas      put any local file on the canvas
  set_brand          the project's brand kit (applied to everything)
Shared CantoWork skills: web search, browser, computer control, apps,
commands, plugins, stock media, files, image understanding.
"""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import os
import re
import shutil
import time

from core.design import prompts, providers, render
from core.engine.questions import ASK_USER_SCHEMA
from utils.logger import get_logger

log = get_logger(__name__)

REUSED_SKILLS = ["default_web_search", "control_computer", "open_app",   # control_computer replaced the browser tools
                 "run_command", "run_python", "manage_process", "use_plugin", "stock_media", "image_helper",
                 "read_file", "write_file", "list_skills", "load_skill"]
ASK_FIRST = {"control_computer": "Control this computer", "open_app": "Open an app on this computer"}

SIZE_PROPS = {
    "width": {"type": "integer", "description": "Width in pixels."},
    "height": {"type": "integer", "description": "Height in pixels."},
}
IDS = {"type": "array", "items": {"type": "string"}}


def _fn(name: str, desc: str, props: dict, required: list | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc,
                                             "parameters": {"type": "object", "properties": props,
                                                            "required": required or []}}}


SCHEMAS = [
    _fn("generate_image",
        "Generate AI images (photos, illustrations, 3D renders, textures, product shots, backgrounds) and put them "
        "on the canvas. Images must not contain text — put words on with design_graphic.",
        {"prompt": {"type": "string", "description": "A rich visual prompt: subject, composition, lens, light, "
                                                     "mood, palette, background, empty space for copy. End with "
                                                     "'no text, no lettering'."},
         "count": {"type": "integer", "description": "How many variations, 1-4 (default 1)."},
         **SIZE_PROPS,
         "title": {"type": "string", "description": "Short name for the canvas."}},
        ["prompt"]),
    _fn("design_graphic",
        "Design a finished graphic with text — ad, social post, story, poster, flyer, banner, thumbnail, product "
        "listing image, infographic, logo/wordmark, brand board — as an HTML layout rendered to PNG. Use images "
        "from the canvas (image_ids) as the photos.",
        {"brief": {"type": "string", "description": "What it is, for whom, the layout idea and the style."},
         "title": {"type": "string"},
         **SIZE_PROPS,
         "copy": {"type": "object", "description": "The words: headline, subheadline, body, cta, price, badge, "
                                                   "small_print, … (any keys)."},
         "style": {"type": "string", "description": "Visual direction: e.g. 'luxury minimal, serif display, "
                                                    "cream and black', 'bold Gen-Z, neon gradients'."},
         "image_ids": {**IDS, "description": "Canvas item ids of images to use (generated, uploaded, captured)."},
         "extra_sizes": {"type": "array", "items": {"type": "object", "properties": {
             "width": {"type": "integer"}, "height": {"type": "integer"}, "label": {"type": "string"}}},
             "description": "Also make these sizes (re-composed, not stretched)."},
         "html": {"type": "string", "description": "Optional: your own complete HTML for the layout instead of "
                                                   "having it written for you."}},
        ["brief"]),
    _fn("design_website",
        "Design and build a real, responsive website (single page, production quality) and show it on the canvas "
        "with desktop and mobile screenshots. For clones, capture_website first and pass reference_id.",
        {"brief": {"type": "string", "description": "Business, audience, sections, tone, style and copy points."},
         "title": {"type": "string"},
         "reference_id": {"type": "string", "description": "A capture_website item to match the design of."},
         "image_ids": {**IDS, "description": "Canvas images to use on the site."},
         "html": {"type": "string", "description": "Optional: your own complete HTML."}},
        ["brief"]),
    _fn("capture_website",
        "Open a live website in a browser, take desktop/mobile screenshots and extract its design system "
        "(colours, fonts, type sizes, buttons, nav, section structure and copy). Use before cloning or when "
        "researching competitors' designs.",
        {"url": {"type": "string"}, "title": {"type": "string"}}, ["url"]),
    _fn("create_video",
        "Make a professional video with the HyperFrames motion engine: kinetic typography, motion graphics, "
        "transitions, captions, voiceover and real footage (screen recordings, uploads, stock). Renders an MP4 "
        "onto the canvas.",
        {"brief": {"type": "string", "description": "Story, scenes/beats, style, pacing, on-screen text, ending."},
         "title": {"type": "string"},
         **SIZE_PROPS,
         "duration": {"type": "integer", "description": "Seconds (5-180). Stretched to fit the voiceover."},
         "footage_ids": {**IDS, "description": "Video/recording items to cut in (real footage)."},
         "image_ids": {**IDS, "description": "Image/design items to use."},
         "voiceover_text": {"type": "string", "description": "Exact narration to generate and use."},
         "voiceover_id": {"type": "string", "description": "An existing audio item to use as the voiceover."},
         "auto_voiceover": {"type": "boolean", "description": "Write and generate a narration automatically."},
         "music_id": {"type": "string", "description": "An audio item to use as a music bed (quiet under voice)."}},
        ["brief"]),
    _fn("make_promo_video",
        "Make a product promo video ad from the product photos with CantoWork's promo template: hook, benefit "
        "scenes with camera moves, offer card, end card with the call to action, captions synced to the "
        "voiceover, platform safe zones. Always renders and looks finished — use it for every product promo / "
        "product ad video. You write only the words. To change one, call it again with the new words or style.",
        {"product": {"type": "string", "description": "Product name, as shown on the end card."},
         "hook": {"type": "string", "description": "Scroll-stopping opening line, 2-6 words."},
         "beats": {"type": "array", "description": "1-4 benefit scenes in order.", "items": {"type": "object", "properties": {
             "headline": {"type": "string", "description": "2-5 punchy words."},
             "sub": {"type": "string", "description": "Optional supporting line, up to 9 words."}}, "required": ["headline"]}},
         "offer": {"type": "string", "description": "Price or offer for the offer card, e.g. '$29 · launch price'. Empty for none."},
         "cta": {"type": "string", "description": "Call to action on the end card, e.g. 'Shop now'."},
         "link": {"type": "string", "description": "Optional short shop link or handle for the end card."},
         "image_ids": {**IDS, "description": "Product photos (first = hero). Required."},
         "voiceover_id": {"type": "string", "description": "Audio item from make_voiceover. Its script becomes the captions."},
         "music_id": {"type": "string"},
         "style": {"type": "string", "enum": ["bold", "clean", "playful", "luxury", "creator"]},
         "captions": {"type": "boolean", "description": "Burned-in captions from the voiceover (default true)."},
         "title": {"type": "string"},
         **SIZE_PROPS,
         "duration": {"type": "integer", "description": "Seconds; stretched to fit the voiceover."}},
        ["product", "hook", "beats", "cta", "image_ids"]),
    _fn("generate_ai_video",
        "Generate realistic AI video footage — cinematic shots of people, characters, places and products with "
        "real camera moves (what a camera films; HyperFrames can't draw this). 2-5 s per shot, about a minute "
        "each. Each shot lands on the canvas as a video; cut them into create_video with footage_ids for titles, "
        "voiceover and music. No text in shots.",
        {"shots": {"type": "array", "description": "Shots in order (max 6).", "items": {"type": "object", "properties": {
             "prompt": {"type": "string", "description": "The MOTION: what moves and how the camera moves."},
             "image_prompt": {"type": "string", "description": "The LOOK of the first frame (subject, setting, "
                                                               "lens, light). Repeat the same character "
                                                               "description in every shot."},
             "image_id": {"type": "string", "description": "Animate this canvas image instead (best for keeping "
                                                           "a character or product consistent)."},
             "seconds": {"type": "number", "description": "2-5 (default 4)."}}, "required": ["prompt"]}},
         "title": {"type": "string"},
         **SIZE_PROPS,
         "model": {"type": "string", "enum": ["auto", "wan", "ltx", "h3"],
                   "description": "auto = Wan 2.2 first (best people and motion), LTX as backup. h3 = MiniMax "
                                  "H3: best quality, with generated sound, but only a few clips a day fit the free "
                                  "quota — use it when the user asks for top quality or for one hero shot."}},
        ["shots"]),
    _fn("edit_item",
        "Change something on the canvas: a designed graphic, a website, a video (re-render), or an AI image "
        "(re-generate). Keeps the original and adds the new version.",
        {"item_id": {"type": "string"}, "instruction": {"type": "string", "description": "Exactly what to change."},
         "image_ids": {**IDS, "description": "Extra canvas images the change needs."}},
        ["item_id", "instruction"]),
    _fn("resize_design",
        "Make other sizes of a designed graphic (re-composed for each shape) or crop an image to new sizes.",
        {"item_id": {"type": "string"},
         "sizes": {"type": "array", "items": {"type": "object", "properties": {
             "width": {"type": "integer"}, "height": {"type": "integer"}, "label": {"type": "string"}}}}},
        ["item_id", "sizes"]),
    _fn("make_voiceover",
        "Generate a natural voiceover / narration audio file and put it on the canvas.",
        {"text": {"type": "string"}, "title": {"type": "string"},
         "voice": {"type": "string", "description": "Optional Fish Audio voice id."},
         "style": {"type": "string", "description": "Delivery, e.g. 'warm and confident'."}},
        ["text"]),
    _fn("record_screen",
        "Record the screen (or one window by its exact title) as real footage while you operate an app with "
        "control_computer / open_app / browser tools. action=start, do the steps, then action=stop.",
        {"action": {"type": "string", "enum": ["start", "stop"]},
         "window_title": {"type": "string", "description": "Record only this window (exact title). Omit for the "
                                                          "whole screen."},
         "max_seconds": {"type": "integer", "description": "Safety limit (default 300)."},
         "title": {"type": "string"}},
        ["action"]),
    _fn("review_design",
        "Get an honest art-director critique of a canvas item (layout, legibility, hierarchy, brand fit, "
        "errors) from a vision model. For videos it looks at stills.",
        {"item_id": {"type": "string"}, "focus": {"type": "string", "description": "What to check."}},
        ["item_id"]),
    _fn("add_to_canvas",
        "Put a local file (image, video, audio, document) on the canvas, e.g. a stock clip you downloaded.",
        {"path": {"type": "string"}, "title": {"type": "string"}}, ["path"]),
    _fn("set_brand",
        "Save the project's brand kit; it is applied to every later design, site and video.",
        {"name": {"type": "string"}, "colors": {"type": "array", "items": {"type": "string"}},
         "fonts": {"type": "array", "items": {"type": "string"}},
         "logo_id": {"type": "string", "description": "Canvas item id of the logo image."},
         "voice": {"type": "string", "description": "Tone of voice for copy."},
         "notes": {"type": "string"}}),
    _fn("remember",
        "Save a note about this project or the user's preferences for later turns.",
        {"note": {"type": "string"}}, ["note"]),
]

LABELS = {
    "generate_image": "Generating images", "design_graphic": "Designing the layout",
    "design_website": "Building the website", "capture_website": "Capturing the website",
    "create_video": "Producing the video", "make_promo_video": "Making the promo video", "generate_ai_video": "Generating AI footage", "edit_item": "Editing", "resize_design": "Making other sizes",
    "make_voiceover": "Recording the voiceover", "review_design": "Reviewing the design",
    "add_to_canvas": "Adding to the canvas", "set_brand": "Saving the brand kit", "remember": "Noting that",
    "ask_user": "Asking you", "default_web_search": "Searching the web", "browser_use": "Using the browser",
    "browser_control": "Using the browser", "control_computer": "Controlling the computer",
    "open_app": "Opening an app", "run_command": "Running a command", "run_python": "Running Python",
    "use_plugin": "Using a connected app", "stock_media": "Finding stock media",
    "image_helper": "Looking at an image", "read_file": "Reading a file", "write_file": "Writing a file",
}


def _int(v, default: int, lo: int = 16, hi: int = 4096) -> int:
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError):
        return default


def _slug(text: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:n] or "design"


class DesignTools:
    def __init__(self, studio, p: dict, work: dict):
        self.s = studio
        self.p = p
        self.work = work
        self.handlers = {}

    # ── schemas ───────────────────────────────────────────────────────
    def schemas(self) -> list[dict]:
        out = copy.deepcopy(SCHEMAS) + [copy.deepcopy(ASK_USER_SCHEMA)]
        orch = None
        try:
            from core import web_server
            orch = getattr(web_server, "_orchestrator", None)
        except Exception:
            pass
        skills = getattr(orch, "skills", {}) or {}
        for name in REUSED_SKILLS:
            sk = skills.get(name)
            if not sk:
                continue
            try:
                t = copy.deepcopy(sk.get_tool_definition())
                t["function"]["name"] = name
                t["function"].get("parameters", {}).get("properties", {}).pop("user_confirmed", None)
                out.append(t)
                self.handlers[name] = sk
            except Exception:
                continue
        return out

    # ── calling ───────────────────────────────────────────────────────
    async def call(self, name: str, raw: str) -> str:
        try:
            args = json.loads(raw) if raw.strip() else {}
            if not isinstance(args, dict):
                args = {}
        except ValueError:
            return "ERROR: the arguments weren't valid JSON — send them again."
        args.pop("user_confirmed", None)
        step = {"label": self._label(name, args), "tool": name, "status": "running", "ts": time.time()}
        self.work["steps"].append(step)
        del self.work["steps"][:-60]
        self.s.touch_msg(self.p, self.work)
        ok = True
        try:
            res = await self._dispatch(name, args)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("[DESIGN] tool %s failed", name)
            ok, res = False, f"ERROR: {str(e)[:600]}"
        if isinstance(res, tuple):
            ok, res = res
        step["status"] = "done" if ok else "error"
        if not ok:
            step["detail"] = str(res).replace("ERROR: ", "")[:160]
        self.s.touch_msg(self.p, self.work)
        return str(res)

    def _label(self, name: str, a: dict) -> str:
        base = LABELS.get(name, name.replace("_", " ").capitalize())
        hint = a.get("title") or a.get("url") or a.get("query") or a.get("task") or a.get("command") or ""
        if name == "record_screen":
            base = "Starting a screen recording" if a.get("action") == "start" else "Stopping the recording"
        if name == "use_plugin" and a.get("app"):
            hint = str(a["app"])
        return f"{base} · {str(hint)[:60]}" if hint else base

    async def _dispatch(self, name: str, a: dict):
        own = getattr(self, "t_" + name, None)
        if own:
            params = inspect.signature(own).parameters
            return await own(**{k: v for k, v in a.items() if k in params})
        if name == "ask_user":
            return True, await self.s.ask(self.p, a)
        sk = self.handlers.get(name)
        if not sk:
            return False, f"You don't have a tool called {name}."
        if name in ASK_FIRST:
            if not await self.s.approve(self.p, ASK_FIRST[name], json.dumps(a, ensure_ascii=False)[:1500], name):
                return False, "The user declined. Don't retry it — continue without it or ask."
        if name in ("run_command", "run_python"):
            from core.engine import safety
            src = str(a.get("command") or a.get("code") or "")
            verdict = safety.check_command(src) if name == "run_command" else safety.check_python(src)
            if verdict.risky:
                if not await self.s.approve(self.p, "Run a command flagged as risky",
                                            f"{src[:1500]}\n\n{verdict.reason}", name):
                    return False, "The user declined this command. Don't retry it."
                a["user_confirmed"] = True
        if name == "use_plugin" and str(a.get("action") or "").lower() in ("execute", "batch"):
            from core.agent_teams import _consequential, _pretty_slug
            slugs = [str(a.get("tool") or "")] + [str(c.get("tool") or "") for c in a.get("calls") or []
                                                  if isinstance(c, dict)]
            risky = [s for s in slugs if s and _consequential(s)]
            if risky and not await self.s.approve(self.p, "Use " + ", ".join(_pretty_slug(s) for s in risky[:3]),
                                                  json.dumps(a.get("arguments") or a.get("calls") or {},
                                                             ensure_ascii=False)[:1500], "plugin:" + ",".join(risky)):
                return False, "The user declined this action. Don't retry it."
        res = await asyncio.wait_for(sk.execute(**a), timeout=float(getattr(sk, "timeout", 300) or 300) + 30)
        return bool(getattr(res, "success", True)), (res.to_string() if hasattr(res, "to_string") else str(res))

    # ── helpers ───────────────────────────────────────────────────────
    def _fmt_size(self, width, height, kind: str = "image") -> tuple[int, int]:
        f = self.p.get("fmt") or {}
        dw, dh = (int(f["width"]), int(f["height"])) if f.get("width") and f.get("kind") in (kind, "auto") else \
            ((1920, 1080) if kind == "video" else (1080, 1350))
        return _int(width, dw), _int(height, dh)

    def _pending(self, kind: str, title: str, width: int, height: int, **extra) -> dict:
        return self.s.place(self.p, {"kind": kind, "title": title[:70], "status": "pending", "width": width,
                                     "height": height, "run": self.work["id"], "meta": {}, **extra})

    def _ready(self, item: dict, **fields):
        item.update(fields)
        item["status"] = "ready"
        item.pop("progress", None)
        self.s.touch_item(self.p, item)

    def _fail(self, item: dict, err: str):
        item["status"] = "error"
        item["error"] = err[:300]
        self.s.touch_item(self.p, item)

    def _items(self, ids, kinds: tuple | None = None) -> list[dict]:
        out = []
        for i in ids or []:
            it = self.s.item(self.p, i)
            if it and it.get("path") and os.path.exists(it["path"]) and (not kinds or it["kind"] in kinds):
                out.append(it)
        return out

    def _copy_assets(self, items: list[dict], dest: str, prefix: str = "") -> list[dict]:
        """Copy canvas files next to an HTML file; returns asset descriptions."""
        os.makedirs(dest, exist_ok=True)
        assets = []
        for n, it in enumerate(items, 1):
            ext = os.path.splitext(it["path"])[1].lower() or ".png"
            name = f"{prefix}{_slug(it.get('title') or it['kind'], 24)}-{n}{ext}"
            shutil.copy2(it["path"], os.path.join(dest, name))
            desc = ((it.get("meta") or {}).get("prompt") or it.get("title") or "")[:200]
            layout = (it.get("meta") or {}).get("layout")
            if layout:
                desc += f"\n    COMPOSITION (from looking at it): {layout}"
            assets.append({"file": name, "kind": it["kind"], "width": it.get("width"), "height": it.get("height"),
                           "desc": desc, "duration": (it.get("meta") or {}).get("duration")})
        return assets

    async def _analyze(self, items: list[dict]):
        """Look at each photo once: where the subject is and where text can go."""
        todo = [it for it in items if it["kind"] in ("image", "reference") and not (it.get("meta") or {}).get("layout")]

        async def one(it):
            notes = await _vision(it["path"], prompts.ASSET_LAYOUT)
            if notes:
                it.setdefault("meta", {})["layout"] = re.sub(r"\s+", " ", notes)[:500]
        if todo:
            await asyncio.gather(*(one(it) for it in todo[:6]))
            self.s.save(self.p)

    def _brand_assets(self, dest: str) -> list[dict]:
        logo = (self.p.get("brand") or {}).get("logo")
        if logo and os.path.exists(logo):
            name = "brand-logo" + os.path.splitext(logo)[1]
            shutil.copy2(logo, os.path.join(dest, name))
            return [{"file": name, "kind": "logo", "desc": "the brand logo"}]
        return []

    @staticmethod
    def _assets_text(assets: list[dict], root: str = "") -> str:
        if not assets:
            return "- (none — use CSS gradients, shapes and inline SVG)"
        lines = []
        for a in assets:
            size = f" {a['width']}x{a['height']}" if a.get("width") else ""
            dur = f" {a['duration']}s" if a.get("duration") else ""
            lines.append(f"- {root}{a['file']} ({a['kind']}{size}{dur}){' — ' + a['desc'] if a.get('desc') else ''}")
        return "\n".join(lines)

    # ── generate_image ────────────────────────────────────────────────
    async def t_generate_image(self, prompt: str, count=1, width=None, height=None, title: str = ""):
        width, height = self._fmt_size(width, height)
        count = _int(count, 1, 1, 4)
        title = title or _title_short(prompt)
        prompt = _no_text(prompt)
        out_dir = self.s.files_dir(self.p["id"], "images")
        items = [self._pending("image", f"{title}" + (f" {i + 1}" if count > 1 else ""), width, height,
                               meta={"prompt": prompt}) for i in range(count)]

        async def one(it):
            try:
                path = os.path.join(out_dir, f"{it['id']}.jpg")
                r = await providers.generate_image(prompt, width, height, path)
                self._ready(it, path=path, src=self.s.url_for(self.p["id"], path),
                            meta={"prompt": prompt, "provider": r["provider"], "seed": r["seed"]})
                return f"{it['id']} · \"{it['title']}\" {width}x{height} ({r['provider']})"
            except Exception as e:
                self._fail(it, str(e))
                return f"{it['id']} failed: {str(e)[:200]}"
        lines = await asyncio.gather(*(one(it) for it in items))
        ok = any(it["status"] == "ready" for it in items)
        return ok, ("Images on the canvas:\n" if ok else "ERROR: ") + "\n".join(lines)

    # ── design_graphic ────────────────────────────────────────────────
    async def t_design_graphic(self, brief: str, title: str = "", width=None, height=None, copy=None,
                               style: str = "", image_ids=None, extra_sizes=None, html: str = ""):
        width, height = self._fmt_size(width, height)
        title = title or _title_short(brief)
        item = self._pending("design", title, width, height, meta={"brief": brief})
        try:
            res = await self._make_graphic(item, brief, width, height, copy, style, image_ids, html)
        except Exception as e:
            self._fail(item, str(e))
            return False, f"ERROR: couldn't design it — {str(e)[:300]}"
        lines = [res]
        for s in (extra_sizes or [])[:6]:
            if isinstance(s, dict) and s.get("width") and s.get("height"):
                ok, txt = await self.t_resize_design(item["id"], [s])
                lines.append(txt)
        return True, "\n".join(lines)

    async def _make_graphic(self, item: dict, brief: str, width: int, height: int, copy_, style: str,
                            image_ids, html: str, base_source: str | None = None) -> str:
        work_dir = self.s.files_dir(self.p["id"], "designs", item["id"])
        used = self._items(image_ids, ("image", "design", "reference"))
        await self._analyze(used)
        assets = self._copy_assets(used, work_dir)
        assets += self._brand_assets(work_dir)
        margin = max(24, round(min(width, height) * 0.055))
        if not html:
            copy_text = json.dumps(copy_, ensure_ascii=False) if isinstance(copy_, (dict, list)) else (copy_ or
                                                                                                          "(write it)")
            prompt = prompts.GRAPHIC_WRITER.format(
                brief=brief, width=width, height=height, kind=_kind_name(width, height), copy=copy_text,
                style=style or "choose what fits the brief and audience", brand=self.s.brand_text(self.p),
                assets=self._assets_text(assets), margin=margin)
            history = [{"role": "user", "content": prompt}]
            html = await self.s.write(prompt)
        else:
            history = [{"role": "user", "content": f"Design brief: {brief}"}]
        item.setdefault("meta", {})["assets"] = assets
        return await self._render_graphic(item, html, width, height, work_dir, history, brief)

    async def _render_graphic(self, item, html, width, height, work_dir, history, brief) -> str:
        src = os.path.join(work_dir, "index.html")
        png = os.path.join(work_dir, f"{item['id']}.png")
        html = _lock_canvas(html, width, height)
        with open(src, "w", encoding="utf-8") as f:
            f.write(html)
        issues = await render.html_to_png(src, png, width, height)
        issues += await _qa(png, brief)
        if issues:
            log.info("[DESIGN] layout issues %s: %s", item["id"], issues)
            try:
                fixed = await self.s.write(prompts.GRAPHIC_FIX.format(issues="\n".join(f"- {i}" for i in issues)),
                                           history=history + [{"role": "assistant", "content": html}])
                fixed = _lock_canvas(fixed, width, height)
                with open(src, "w", encoding="utf-8") as f:
                    f.write(fixed)
                issues = await render.html_to_png(src, png, width, height)
                issues += await _qa(png, brief)
            except Exception as e:
                log.warning("[DESIGN] fix pass failed: %s", e)
        self._ready(item, path=png, src=self.s.url_for(self.p["id"], png),
                    meta={**(item.get("meta") or {}), "brief": brief, "source": src, "issues": issues})
        report = ("Checked by eye and by layout audit: clean." if not issues else
                  "Still not right after one automatic fix: " + "; ".join(issues) + ". Fix it with edit_item"
                  + (" — the photo itself has lettering, so regenerate that image (edit_item on the image) and "
                     "re-design with the new one" if any(re.search(r"letter|garbl|fake text|text in the photo", i, re.I)
                                                          for i in issues) else "") + ".")
        return f"{item['id']} · \"{item['title']}\" {width}x{height} on the canvas. {report}"

    # ── resize / edit ─────────────────────────────────────────────────
    async def t_resize_design(self, item_id: str, sizes=None):
        src_item = self.s.item(self.p, item_id)
        if not src_item:
            return False, f"No canvas item {item_id}."
        lines = []
        for s in (sizes or [])[:8]:
            if not isinstance(s, dict):
                continue
            w, h = _int(s.get("width"), 1080), _int(s.get("height"), 1080)
            label = s.get("label") or f"{w}x{h}"
            title = f"{src_item['title']} · {label}"[:70]
            if src_item["kind"] == "image":
                it = self._pending("image", title, w, h, parent=src_item["id"])
                path = os.path.join(self.s.files_dir(self.p["id"], "images"), f"{it['id']}.jpg")
                shutil.copy2(src_item["path"], path)
                await asyncio.to_thread(providers._fit, path, w, h)
                self._ready(it, path=path, src=self.s.url_for(self.p["id"], path), meta=dict(src_item.get("meta") or {}))
                lines.append(f"{it['id']} · {title} (cropped)")
                continue
            source = (src_item.get("meta") or {}).get("source")
            if src_item["kind"] != "design" or not source or not os.path.exists(source):
                lines.append(f"{src_item['id']} can't be resized (only designed graphics and images).")
                continue
            it = self._pending("design", title, w, h, parent=src_item["id"],
                               meta={"brief": src_item["meta"].get("brief"), "assets": src_item["meta"].get("assets")})
            try:
                work_dir = self.s.files_dir(self.p["id"], "designs", it["id"])
                _copy_siblings(os.path.dirname(source), work_dir)
                old = open(source, encoding="utf-8").read()
                prompt = prompts.RESIZE_WRITER.format(ow=src_item["width"], oh=src_item["height"], width=w, height=h,
                                                      margin=max(24, round(min(w, h) * 0.055)), source=old)
                notes = self._assets_text(src_item["meta"].get("assets") or [])
                prompt += f"\n\nASSETS AND WHAT THEY LOOK LIKE:\n{notes}"
                html = await self.s.write(prompt)
                lines.append(await self._render_graphic(it, html, w, h, work_dir,
                                                        [{"role": "user", "content": prompt}],
                                                        src_item["meta"].get("brief", "")))
            except Exception as e:
                self._fail(it, str(e))
                lines.append(f"{label} failed: {str(e)[:200]}")
        return bool(lines), "\n".join(lines) or "Give at least one size."

    async def t_edit_item(self, item_id: str, instruction: str, image_ids=None):
        it = self.s.item(self.p, item_id)
        if not it:
            return False, f"No canvas item {item_id}. Use an id from the canvas list."
        meta = it.get("meta") or {}
        version = _next_version(self.p, it)
        title = re.sub(r"\s+v\d+$", "", it["title"]) + f" v{version}"
        if it["kind"] == "image" and meta.get("prompt"):
            new_prompt = await self.s.text(
                "Rewrite this image-generation prompt so it applies the change. Keep everything else. Return only "
                f"the prompt.\n\nPROMPT: {meta['prompt']}\nCHANGE: {instruction}", max_tokens=600)
            new_prompt = new_prompt.strip().strip('"') or f"{meta['prompt']}, {instruction}"
            return await self.t_generate_image(new_prompt, 1, it["width"], it["height"], title)
        if it["kind"] in ("design", "website"):
            source = meta.get("source")
            if not source or not os.path.exists(source):
                return False, "This item has no editable source."
            new = self._pending(it["kind"], title, it["width"], it["height"], parent=it["id"],
                                meta={"brief": meta.get("brief"), "assets": (meta.get("assets") or [])})
            try:
                sub = "designs" if it["kind"] == "design" else "sites"
                work_dir = self.s.files_dir(self.p["id"], sub, new["id"])
                _copy_siblings(os.path.dirname(source), work_dir)
                fresh = self._items(image_ids, ("image", "design"))
                await self._analyze(fresh)
                extra = self._copy_assets(fresh, work_dir, prefix="new-")
                new["meta"]["assets"] = (meta.get("assets") or []) + extra
                old = open(source, encoding="utf-8").read()
                known = meta.get("assets") or []
                prompt = prompts.EDIT_WRITER.format(
                    width=it["width"], height=it["height"], instruction=instruction, source=old,
                    assets=(("Assets in the design and what they look like:\n" + self._assets_text(known) + "\n")
                            if known else "")
                    + (("New assets you may use (to swap a photo, change its src to the new file):\n"
                        + self._assets_text(extra) + "\n") if extra else ""))
                html = await self.s.write(prompt, max_tokens=16000)
                if it["kind"] == "design":
                    return True, await self._render_graphic(new, html, it["width"], it["height"], work_dir,
                                                            [{"role": "user", "content": prompt}], meta.get("brief", ""))
                return True, await self._finish_site(new, html, work_dir, meta.get("brief", ""))
            except Exception as e:
                self._fail(new, str(e))
                return False, f"ERROR: edit failed — {str(e)[:300]}"
        if it["kind"] == "video" and meta.get("composition"):
            return await self._edit_video(it, instruction, title)
        return False, ("That item can't be edited directly. For voiceovers use make_voiceover; for uploads, use them "
                       "in a new design.")

    # ── websites ──────────────────────────────────────────────────────
    async def t_capture_website(self, url: str, title: str = ""):
        title = title or re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
        it = self._pending("reference", f"Reference · {title}", 1440, 900, meta={"url": url})
        try:
            out = self.s.files_dir(self.p["id"], "captures", it["id"])
            cap = await render.capture_site(url, out, _slug(title, 30))
        except Exception as e:
            self._fail(it, f"Couldn't open {url}: {e}")
            return False, f"ERROR: couldn't capture {url} — {str(e)[:300]}"
        d = cap.get("design") or {}
        shots = {"full": self.s.url_for(self.p["id"], cap["full"])}
        if cap.get("mobile"):
            shots["mobile"] = self.s.url_for(self.p["id"], cap["mobile"])
        self._ready(it, path=cap["hero"], src=self.s.url_for(self.p["id"], cap["hero"]),
                    meta={"url": cap.get("final_url") or url, "design": d, "full": cap["full"], "shots": shots,
                          "full_height": cap.get("height")})
        sec = "\n".join(f"  {i + 1}. <{s['tag']}> {s['heading'] or '(no heading)'} — {s['text'][:140]}"
                        for i, s in enumerate(d.get("sections", [])[:16]))
        return True, (f"{it['id']} · captured {cap.get('final_url') or url} (screenshots on the canvas).\n"
                      f"Title: {d.get('title')}\nColours: bg {d.get('background')}, backgrounds {d.get('colors', {}).get('backgrounds')}, "
                      f"text {d.get('colors', {}).get('text')}\nFonts: {d.get('fonts')} · radii {d.get('radii')}\n"
                      f"H1: {d.get('h1')}\nButton: {d.get('button')}\nNav: {d.get('nav')}\nSections:\n{sec}\n"
                      f"To recreate it, call design_website with reference_id=\"{it['id']}\".")

    async def t_design_website(self, brief: str, title: str = "", reference_id: str = "", image_ids=None,
                               html: str = ""):
        title = title or _title_short(brief)
        it = self._pending("website", title, 1440, 900, meta={"brief": brief})
        try:
            work_dir = self.s.files_dir(self.p["id"], "sites", it["id"])
            assets = self._copy_assets(self._items(image_ids, ("image", "design")), work_dir)
            assets += self._brand_assets(work_dir)
            ref_text = ""
            ref = self.s.item(self.p, reference_id) if reference_id else None
            if ref and ref["kind"] == "reference":
                d = (ref.get("meta") or {}).get("design") or {}
                ref_text = prompts.CLONE_REFERENCE.format(
                    url=ref["meta"].get("url"), background=d.get("background"),
                    bgs=(d.get("colors") or {}).get("backgrounds"), texts=(d.get("colors") or {}).get("text"),
                    fonts=d.get("fonts"), radii=d.get("radii"), h1=d.get("h1"), h2=d.get("h2"), body=d.get("body"),
                    button=d.get("button"), nav=d.get("nav"),
                    sections="\n".join(f"  {i + 1}. <{s['tag']}> {s['heading'] or '(no heading)'} · bg {s.get('bg')} "
                                       f"· ~{s.get('height')}px · {s.get('images')} images — {s['text'][:160]}"
                                       for i, s in enumerate(d.get("sections", [])[:16])),
                    brand_rule=("Use the user's brand and copy from the brief; replace the reference company's "
                                "name, logo and trademarks."))
            if not html:
                html = await self.s.write(prompts.WEBSITE_WRITER.format(
                    brief=brief, brand=self.s.brand_text(self.p), reference=ref_text,
                    assets=self._assets_text(assets)), max_tokens=16000)
            return True, await self._finish_site(it, html, work_dir, brief)
        except Exception as e:
            self._fail(it, str(e))
            return False, f"ERROR: couldn't build the site — {str(e)[:300]}"

    async def _finish_site(self, it: dict, html: str, work_dir: str, brief: str) -> str:
        src = os.path.join(work_dir, "index.html")
        with open(src, "w", encoding="utf-8") as f:
            f.write(html)
        shots = await render.site_shots(src, work_dir, "shot")
        desk = shots["desktop"]
        self._ready(it, path=desk["path"], src=self.s.url_for(self.p["id"], src),
                    thumb=self.s.url_for(self.p["id"], desk["path"]),
                    meta={"brief": brief, "source": src, "page_height": desk["height"],
                          "shots": {k: self.s.url_for(self.p["id"], v["path"]) for k, v in shots.items()}})
        return (f"{it['id']} · website \"{it['title']}\" built ({desk['height']}px tall page) — live on the canvas "
                "with desktop and mobile screenshots.")

    # ── video ─────────────────────────────────────────────────────────
    async def t_create_video(self, brief: str, title: str = "", width=None, height=None, duration=None,
                             footage_ids=None, image_ids=None, voiceover_text: str = "", voiceover_id: str = "",
                             auto_voiceover: bool = False, music_id: str = ""):
        from utils.hyperframes_helper import hyperframes_helper as hf
        width, height = self._fmt_size(width, height, "video")
        f = self.p.get("fmt") or {}
        duration = _int(duration or (f.get("duration") if f.get("kind") == "video" else None) or 15, 15, 4, 300)
        title = title or _title_short(brief)
        it = self._pending("video", title, width, height, meta={"brief": brief}, progress=2)
        name = f"cd-{it['id']}"
        try:
            hf.ensure_project()
            footage = self._items(footage_ids, ("video", "recording"))
            images = self._items(image_ids, ("image", "design", "reference"))
            assets = self._copy_assets(footage, hf.assets_path, prefix=f"{name}-") + \
                self._copy_assets(images, hf.assets_path, prefix=f"{name}-")
            logo = self._brand_assets(hf.assets_path)
            if logo:
                new = f"{name}-{logo[0]['file']}"
                os.replace(os.path.join(hf.assets_path, logo[0]["file"]), os.path.join(hf.assets_path, new))
                assets.append({**logo[0], "file": new})
            # voiceover
            vo = None
            voice_item = self.s.item(self.p, voiceover_id) if voiceover_id else None
            if voice_item and voice_item.get("path"):
                vo = {"path": voice_item["path"], "duration": providers.media_duration(voice_item["path"]),
                      "text": (voice_item.get("meta") or {}).get("text", "")}
            elif voiceover_text or auto_voiceover:
                self._progress(it, 6, "Writing the voiceover")
                text = voiceover_text or await self.s.text(
                    f"Write a voiceover script for a {duration}-second video. Brief: {brief}\n"
                    f"At most {int(duration * 2.3)} words. Natural, confident spoken English. Return only the words "
                    "to be spoken.", max_tokens=700)
                text = text.strip().strip('"')
                self._progress(it, 10, "Recording the voiceover")
                v = await providers.generate_voice(text, os.path.join(self.s.files_dir(self.p["id"], "audio"),
                                                                      f"{it['id']}-vo.wav"))
                vo = {**v, "text": text}
                self.s.place(self.p, {"kind": "audio", "title": f"{title} · voiceover", "path": v["path"],
                                      "src": self.s.url_for(self.p["id"], v["path"]),
                                      "meta": {"text": text, "provider": v["provider"], "duration": v["duration"]}})
            voice_txt = ""
            if vo:
                vname = f"{name}-voiceover{os.path.splitext(vo['path'])[1]}"
                shutil.copy2(vo["path"], os.path.join(hf.assets_path, vname))
                duration = max(duration, int(vo["duration"] + 1.5))
                voice_txt = (f'VOICEOVER: include exactly <audio id="voiceover" class="clip" src="assets/{vname}" '
                             f'data-start="0" data-duration="{vo["duration"]}" data-track-index="20" '
                             f'data-volume="1"></audio>\nScript ({vo["duration"]}s): "{vo.get("text", "")}"')
            music = self.s.item(self.p, music_id) if music_id else None
            if music and music.get("path"):
                mname = f"{name}-music{os.path.splitext(music['path'])[1]}"
                shutil.copy2(music["path"], os.path.join(hf.assets_path, mname))
                voice_txt += (f'\nMUSIC BED: include <audio id="music" class="clip" src="assets/{mname}" data-start="0" '
                              f'data-duration="{duration}" data-track-index="21" data-volume="{0.18 if vo else 0.6}"></audio>')
            self._progress(it, 15, "Designing the motion graphics")
            prompt = prompts.VIDEO_WRITER.format(
                brief=brief, width=width, height=height, duration=duration, name=name,
                brand=self.s.brand_text(self.p), assets=self._assets_text(assets, root="assets/"), voice=voice_txt)
            html = _sanitize_comp(await self.s.write(prompt, max_tokens=16000), name, duration, width, height)
            path = await self._render_video(it, name, html, prompt, duration, width, height, assets, vo, title)
            if not path:
                return False, f"ERROR: the video didn't render ({(hf.last_error or '')[-300:]})"
            it["meta"].update({"composition": name, "duration": duration, "brief": brief,
                               "voiceover": (vo or {}).get("text", ""), "assets": assets})
            return True, (f"{it['id']} · video \"{title}\" {width}x{height}, {duration}s rendered and on the canvas"
                          + (" with voiceover" if vo else "") + ".")
        except Exception as e:
            self._fail(it, str(e))
            return False, f"ERROR: video failed — {str(e)[:300]}"

    async def t_make_promo_video(self, product: str, hook: str, beats=None, cta: str = "Shop now", offer: str = "",
                                 link: str = "", image_ids=None, voiceover_id: str = "", music_id: str = "",
                                 style: str = "bold", captions: bool = True, title: str = "", width=None, height=None,
                                 duration=None):
        from utils.hyperframes_helper import hyperframes_helper as hf
        from core.design import promo_template
        images = self._items(image_ids, ("image", "design"))
        if not images:
            return False, ("ERROR: make_promo_video needs the product photos (image_ids). If there are none, "
                           "generate_image 2-3 consistent unlabelled product shots first.")
        width, height = self._fmt_size(width, height, "video")
        f = self.p.get("fmt") or {}
        duration = _int(duration or (f.get("duration") if f.get("kind") == "video" else None) or 15, 15, 5, 90)
        beats = [b if isinstance(b, dict) else {"headline": str(b)} for b in (beats or [])][:4]
        title = title or f"{product} promo"[:70]
        it = self._pending("video", title, width, height, meta={"brief": f"{hook} · {product}"}, progress=5)
        name = f"cd-{it['id']}"
        try:
            hf.ensure_project()
            assets = self._copy_assets(images, hf.assets_path, prefix=f"{name}-")
            voice = None
            vitem = self.s.item(self.p, voiceover_id) if voiceover_id else None
            if vitem and vitem.get("path"):
                vfile = f"{name}-voiceover{os.path.splitext(vitem['path'])[1]}"
                shutil.copy2(vitem["path"], os.path.join(hf.assets_path, vfile))
                voice = {"file": vfile, "path": vitem["path"], "duration": providers.media_duration(vitem["path"]),
                         "text": (vitem.get("meta") or {}).get("text", "")}
                duration = max(duration, int(voice["duration"] + 2.6))
            mfile = ""
            mitem = self.s.item(self.p, music_id) if music_id else None
            if mitem and mitem.get("path"):
                mfile = f"{name}-music{os.path.splitext(mitem['path'])[1]}"
                shutil.copy2(mitem["path"], os.path.join(hf.assets_path, mfile))
            total = promo_template.total_duration(duration, offer, len(beats) or 1)
            html = promo_template.build(name, width, height, duration, product=product, hook=hook, beats=beats,
                                        cta=cta, offer=offer, link=link, images=[a["file"] for a in assets],
                                        style=style, voice=voice, music=mfile, captions=captions is not False)
            self._progress(it, 20, "Rendering")
            path = await self._render_video(it, name, html, "A product promo video built from CantoWork's promo "
                                            "template.", int(round(total)), width, height, assets, voice, title)
            if not path:
                return False, f"ERROR: the promo didn't render ({(hf.last_error or '')[-300:]})"
            it["meta"].update({"composition": name, "duration": total, "assets": assets, "template": "promo",
                               "voiceover": (voice or {}).get("text", ""),
                               "copy": {"product": product, "hook": hook, "beats": beats, "offer": offer, "cta": cta,
                                        "link": link, "style": style}})
            return True, (f"{it['id']} · promo video \"{title}\" {width}x{height}, {total:.0f}s rendered on the "
                          f"canvas ({style} style{', voiceover + captions' if voice else ''}).")
        except Exception as e:
            self._fail(it, str(e))
            return False, f"ERROR: promo video failed — {str(e)[:300]}"

    async def t_generate_ai_video(self, shots=None, title: str = "", width=None, height=None, model: str = "auto"):
        from core import ai_video
        width, height = self._fmt_size(width, height, "video")
        shots = [s for s in (shots or []) if isinstance(s, dict) and str(s.get("prompt") or "").strip()][:6]
        if not shots:
            return False, "ERROR: give at least one shot with a prompt."
        title = title or _title_short(shots[0].get("image_prompt") or shots[0]["prompt"])
        items = []
        for n, s in enumerate(shots):
            img = self.s.item(self.p, s.get("image_id")) if s.get("image_id") else None
            if img and img.get("path") and os.path.exists(img["path"]):
                s["image_path"] = img["path"]
            items.append(self._pending("video", f"{title}" + (f" · shot {n + 1}" if len(shots) > 1 else ""),
                                       width, height, meta={"prompt": s["prompt"],
                                                            "image_prompt": s.get("image_prompt", "")}, progress=3))
        state = {"shot": 0}

        def prog(text):
            m = re.search(r"shot (\d+)", text, re.I)
            if m:
                state["shot"] = int(m.group(1)) - 1
            for n, it in enumerate(items):
                if n == state["shot"] or text.startswith(("Making", "Hugging Face is busy", "Kaggle")):
                    self._progress(it, min(92, (it.get("progress") or 3) + 12), text[:60])
        out_dir = self.s.files_dir(self.p["id"], "videos")
        results = await ai_video.generate_clips(shots, out_dir, width, height, model or "auto", prog)
        lines = []
        for it, r in zip(items, results):
            if not r.get("path"):
                self._fail(it, r.get("error", "failed"))
                lines.append(f"{it['id']} failed: {r.get('error', '')[:240]}")
                continue
            thumbs = render.video_frames(r["path"], self.s.files_dir(self.p["id"], "thumbs"), it["id"], count=1)
            self._ready(it, path=r["path"], src=self.s.url_for(self.p["id"], r["path"]),
                        thumb=self.s.url_for(self.p["id"], thumbs[0]) if thumbs else "",
                        meta={**it["meta"], "duration": providers.media_duration(r["path"]),
                              "backend": r["backend"]})
            lines.append(f"{it['id']} · AI shot \"{it['title']}\" {width}x{height}, {r['seconds']}s ({r['backend']}, "
                         f"{r['took']}s)")
        ok = any(r.get("path") for r in results)
        return ok, ("AI footage on the canvas (use these ids as footage_ids in create_video):\n" if ok else
                    "ERROR: ") + "\n".join(lines)

    def _progress(self, it: dict, pct: float, label: str):
        it["progress"] = round(pct)
        it["stage"] = label
        self.s.touch_item(self.p, it)

    async def _render_video(self, it, name, html, prompt, duration, width, height, assets, vo, title) -> str | None:
        from utils.hyperframes_helper import hyperframes_helper as hf
        attempts = [("writer", html)]
        out = None
        for n in range(3):
            label, comp = attempts[-1]
            hf.write_composition(name, comp)
            self._progress(it, 30 + n * 5, "Rendering" if n == 0 else "Fixing and re-rendering")

            async def prog(pct, _label, base=30 + n * 5):
                self._progress(it, base + pct * (95 - base) / 100, "Rendering")
            out = await hf.render(name, progress_callback=prog)
            if out:
                break
            err = (getattr(hf, "last_error", "") or "unknown error")[-1500:]
            log.warning("[DESIGN] render %d failed: %s", n, err[-300:])
            try:            # keep what failed, so a fallback video can be explained later
                bad = os.path.join(hf.project_path, "compositions", "_failed")
                os.makedirs(bad, exist_ok=True)
                with open(os.path.join(bad, f"{name}-{n}-{label}.html"), "w", encoding="utf-8") as fh:
                    fh.write(comp)
                with open(os.path.join(bad, f"{name}-{n}-{label}.log"), "w", encoding="utf-8") as fh:
                    fh.write(err)
            except OSError:
                pass
            if n == 0:
                try:
                    fixed = await self.s.write(prompts.VIDEO_FIX.format(error=err),
                                               history=[{"role": "user", "content": prompt},
                                                        {"role": "assistant", "content": comp}], max_tokens=16000)
                    attempts.append(("fix", _sanitize_comp(fixed, name, duration, width, height)))
                except Exception:
                    attempts.append(("fallback", _fallback_comp(name, title, duration, width, height, assets, vo)))
            else:
                attempts.append(("fallback", _fallback_comp(name, title, duration, width, height, assets, vo)))
        if not out:
            self._fail(it, "The render failed.")
            return None
        dest = os.path.join(self.s.files_dir(self.p["id"], "videos"), f"{it['id']}.mp4")
        try:
            shutil.copy2(out, dest)
            src = self.s.url_for(self.p["id"], dest)
        except OSError as e:                 # the project drive is full: keep the render where it is
            log.warning("[DESIGN] couldn't copy the video into the project (%s) — serving it from %s", e, out)
            try:
                os.remove(dest)
            except OSError:
                pass
            dest = out
            src = f"/api/design/projects/{self.p['id']}/items/{it['id']}/file"
        thumbs = render.video_frames(dest, self.s.files_dir(self.p["id"], "thumbs"), it["id"], count=1)
        self._ready(it, path=dest, src=src,
                    thumb=self.s.url_for(self.p["id"], thumbs[0]) if thumbs else "",
                    meta={**(it.get("meta") or {}), "duration": providers.media_duration(dest),
                          "engine_pass": attempts[-1][0]})
        return dest

    async def _edit_video(self, it: dict, instruction: str, title: str):
        from utils.hyperframes_helper import hyperframes_helper as hf
        meta = it["meta"]
        old_name = meta["composition"]
        new = self._pending("video", title, it["width"], it["height"], parent=it["id"], progress=5,
                            meta={"brief": meta.get("brief")})
        name = f"cd-{new['id']}"
        try:
            src = hf.read_composition(old_name)
            prompt = prompts.EDIT_WRITER.format(width=it["width"], height=it["height"], instruction=instruction,
                                                source=src, assets="")
            prompt += (f"\nThis is a HyperFrames composition: keep the contract (clip ids, data-* timing, one paused "
                       f"timeline). Rename the composition id and the timeline key from \"{old_name}\" to \"{name}\".")
            html = await self.s.write(prompt, max_tokens=16000)
            html = html.replace(old_name, name)
            # the rename also renames its asset paths (assets/<old>-photo.jpg → assets/<new>-photo.jpg):
            # give the new composition its own copies, or it renders without pictures or sound
            for f in os.listdir(hf.assets_path):
                if f.startswith(f"{old_name}-"):
                    dst = os.path.join(hf.assets_path, name + f[len(old_name):])
                    if not os.path.exists(dst):
                        shutil.copy2(os.path.join(hf.assets_path, f), dst)
            duration = int(float(re.search(r'data-duration="([\d.]+)"', html).group(1))) if \
                re.search(r'data-duration="([\d.]+)"', html) else int(meta.get("duration") or 15)
            html = _sanitize_comp(html, name, duration, it["width"], it["height"])
            path = await self._render_video(new, name, html, prompt, duration, it["width"], it["height"],
                                            meta.get("assets") or [], None, title)
            if not path:
                return False, f"ERROR: the edited video didn't render ({(hf.last_error or '')[-300:]})"
            new["meta"].update({"composition": name, "duration": duration, "assets": meta.get("assets"),
                                "voiceover": meta.get("voiceover", "")})
            return True, f"{new['id']} · \"{title}\" re-rendered with the change."
        except Exception as e:
            self._fail(new, str(e))
            return False, f"ERROR: video edit failed — {str(e)[:300]}"

    # ── voice, recording, files ───────────────────────────────────────
    async def t_make_voiceover(self, text: str, title: str = "", voice: str = "", style: str = ""):
        title = title or "Voiceover"
        it = self._pending("audio", title, 380, 116, meta={"text": text})
        try:
            v = await providers.generate_voice(text, os.path.join(self.s.files_dir(self.p["id"], "audio"),
                                                                  f"{it['id']}.wav"), voice=voice, style=style)
        except Exception as e:
            self._fail(it, str(e))
            return False, f"ERROR: {e}"
        self._ready(it, path=v["path"], src=self.s.url_for(self.p["id"], v["path"]),
                    meta={"text": text, "provider": v["provider"], "duration": v["duration"]})
        return True, f"{it['id']} · voiceover \"{title}\" ({v['duration']}s, {v['provider']})."

    async def t_record_screen(self, action: str, window_title: str = "", max_seconds=300, title: str = ""):
        pid = self.p["id"]
        if action == "start":
            if not await self.s.approve(self.p, "Record your screen" + (f" ({window_title})" if window_title else ""),
                                        "Canto Design will record " + (f"the window \"{window_title}\"" if window_title
                                                                       else "your whole screen")
                                        + " while it works, to use as real footage. Close anything private first.",
                                        "record_screen"):
                return False, "The user declined screen recording."
            it = self._pending("recording", title or "Screen recording", 1920, 1080, meta={"window": window_title})
            it["status"] = "recording"
            self.s.touch_item(self.p, it)
            rec_dir = (os.path.join("D:\\canto-design", pid, "recordings") if os.path.isdir("D:\\")
                       else self.s.files_dir(pid, "recordings"))      # recordings are big; C: is tight here
            os.makedirs(rec_dir, exist_ok=True)
            path = os.path.join(rec_dir, f"{it['id']}.mp4")
            try:
                await asyncio.to_thread(render.recorder.start, pid, path, window_title, 30,
                                        _int(max_seconds, 300, 5, 1800))
            except Exception as e:
                self._fail(it, str(e))
                return False, f"ERROR: {e}"
            self.p.setdefault("recording", {})["item"] = it["id"]
            return True, (f"Recording started ({it['id']}). Do the steps now, then call record_screen "
                          "action=stop.")
        if pid not in render.recorder.active:
            return False, "No recording is running."
        res = await asyncio.to_thread(render.recorder.stop, pid)
        it = self.s.item(self.p, (self.p.get("recording") or {}).get("item"))
        if not it or not os.path.exists(res["path"]):
            return False, "The recording file wasn't saved."
        w, h = render.video_size(res["path"])
        thumbs = render.video_frames(res["path"], self.s.files_dir(pid, "thumbs"), it["id"], count=1)
        self._ready(it, path=res["path"], src=f"/api/design/projects/{pid}/items/{it['id']}/file", width=w, height=h,
                    thumb=self.s.url_for(pid, thumbs[0]) if thumbs else "",
                    meta={**(it.get("meta") or {}), "duration": providers.media_duration(res["path"])})
        return True, f"{it['id']} · screen recording saved ({it['meta']['duration']}s, {w}x{h}). Use it as footage_ids."

    async def t_add_to_canvas(self, path: str, title: str = ""):
        path = os.path.expanduser(str(path or "").strip().strip('"'))
        if not os.path.isfile(path):
            return False, f"File not found: {path}"
        it = await asyncio.to_thread(self.s.add_file, self.p, path, title, "added")
        return True, f"{it['id']} · {it['kind']} \"{it['title']}\" on the canvas."

    async def t_review_design(self, item_id: str, focus: str = ""):
        it = self.s.item(self.p, item_id)
        if not it or not it.get("path"):
            return False, f"No reviewable item {item_id}."
        sk = self.handlers.get("image_helper")
        if not sk:
            return False, "No vision model is available for reviews."
        img = it["path"]
        if it["kind"] in ("video", "recording"):
            frames = render.video_frames(it["path"], self.s.files_dir(self.p["id"], "thumbs"), f"{it['id']}-rv", 4)
            img = _contact_sheet(frames, os.path.join(self.s.files_dir(self.p["id"], "thumbs"), f"{it['id']}-sheet.jpg"))
        elif it["kind"] == "website":
            img = _crop_top(it["path"], 2600)
        q = ("You are a demanding art director. Critique this " + it["kind"] + " design honestly: hierarchy, "
             "legibility, spacing/alignment, colour and contrast, typography, cut-off or overlapping elements, "
             "spelling, and whether it would perform for its purpose. List concrete fixes, most important first. "
             + (f"Focus on: {focus}" if focus else ""))
        res = await sk.execute(image_path=img, query=q)
        return bool(getattr(res, "success", True)), res.to_string()

    async def t_set_brand(self, name: str = "", colors=None, fonts=None, logo_id: str = "", voice: str = "",
                          notes: str = ""):
        b = self.p.setdefault("brand", {})
        if name:
            b["name"] = name[:60]
        if colors:
            b["colors"] = [str(c)[:20] for c in colors][:8]
        if fonts:
            b["fonts"] = [str(f)[:40] for f in fonts][:3]
        if logo_id:
            logo = self.s.item(self.p, logo_id)
            if logo and logo.get("path"):
                b["logo"] = logo["path"]
                b["logo_src"] = logo.get("src")
        if voice:
            b["voice"] = voice[:200]
        if notes:
            b["notes"] = notes[:600]
        self.s.save(self.p)
        self.s.emit({"type": "brand", "pid": self.p["id"], "brand": b})
        return True, "Brand kit saved: " + self.s.brand_text(self.p)

    async def t_remember(self, note: str):
        self.p.setdefault("memory", []).append(str(note)[:300])
        self.p["memory"] = self.p["memory"][-40:]
        self.s.save(self.p)
        return True, "Noted."


# ── helpers ─────────────────────────────────────────────────────────────
def _title_short(text: str) -> str:
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.split(r"[.,;:\n—–-]\s", t)[0]
    words = t.split(" ")
    return (" ".join(words[:6]) + ("…" if len(words) > 6 else ""))[:60].strip().capitalize() or "Design"


def _no_text(prompt: str) -> str:
    """AI images garble lettering, so keep them clean: words go on in the layout."""
    p = (prompt or "").strip().rstrip(".")
    if re.search(r"\btext\s*:", p, re.I):          # the agent explicitly wants rendered text
        return p
    p = re.sub(r"\b(called|named|branded|that says|reading|with the words?)\s+[\"'\u201c\u2018][^\"'\u201d\u2019]{1,40}[\"'\u201d\u2019]",
               "", p, flags=re.I)
    return (p + ". Clean unbranded surfaces, blank label, absolutely no text, no letters, no words, no logos, "
                "no typography, no watermark")


async def _vision(path: str, query: str) -> str:
    """Ask the fast vision model about an image (downscaled). '' if unavailable."""
    try:
        import base64
        import io
        from PIL import Image
        from skills.image_helper_skill import describe_image_b64
        im = Image.open(path).convert("RGB")
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        b64 = base64.b64encode(buf.getvalue()).decode()
        return (await asyncio.wait_for(describe_image_b64(b64, "image/jpeg", query), timeout=90)).strip()
    except Exception as e:
        log.info("[DESIGN] vision skipped: %s", str(e)[:160])
        return ""


async def _qa(png: str, brief: str) -> list[str]:
    """A vision model's look at the rendered graphic: real defects only."""
    seen = await _vision(png, prompts.GRAPHIC_QA.format(brief=brief[:600]))
    if not seen or re.match(r"^\W*ok\W*$", seen.strip(), re.I):
        return []
    return [ln.strip("-\u2022* ").strip() for ln in seen.splitlines() if ln.strip("-\u2022* ").strip()][:5]


def _kind_name(w: int, h: int) -> str:
    r = w / h
    if abs(r - 1) < 0.03:
        return "square"
    if r < 0.6:
        return "tall vertical, story/reel format"
    if r < 1:
        return "portrait"
    if r > 2.5:
        return "wide banner"
    return "landscape"


def _next_version(p: dict, it: dict) -> int:
    root = it.get("parent") or it["id"]
    n = 1 + sum(1 for x in p["items"] if x.get("parent") == root or x["id"] == root)
    return max(2, n)


def _copy_siblings(src_dir: str, dest_dir: str):
    for f in os.listdir(src_dir):
        p = os.path.join(src_dir, f)
        if os.path.isfile(p) and not f.endswith(".html") and not f.startswith("shot-") and not f.startswith("it"):
            shutil.copy2(p, os.path.join(dest_dir, f))


def _lock_canvas(html: str, w: int, h: int) -> str:
    """Pin the page to the canvas size whatever the writer did."""
    css = (f"<style>html,body{{margin:0!important;padding:0!important;width:{w}px!important;height:{h}px!important;"
           f"overflow:hidden!important}}</style>")
    if "</head>" in html:
        return html.replace("</head>", css + "</head>", 1)
    return css + html


def _sanitize_comp(html: str, name: str, duration: int, width: int, height: int) -> str:
    html = re.sub(r"Math\.random\(\)", "0.5", html)
    html = re.sub(r"Date\.now\(\)", "0", html)
    html = re.sub(r"\s+crossorigin(=\"[^\"]*\")?", "", html)
    if "data-composition-id" not in html:
        html = html.replace("<body>", f'<body><div id="root" data-composition-id="{name}" data-start="0" '
                                      f'data-duration="{duration}" data-width="{width}" data-height="{height}">', 1)
        html = html.replace("</body>", "</div></body>", 1)
    html = re.sub(r'data-composition-id="[^"]*"', f'data-composition-id="{name}"', html, count=1)
    html = re.sub(r'window\.__timelines\[\s*["\'][^"\']*["\']\s*\]', f'window.__timelines["{name}"]', html)
    if "gsap.min.js" not in html and "gsap" in html:
        html = html.replace("</head>", '<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js">'
                                       "</script></head>", 1)
    if "__timelines" not in html:
        html = html.replace("</body>", f'<script>window.__timelines["{name}"] = gsap.timeline({{ paused: true }});'
                                       "</script></body>", 1)
    if "window.__timelines = window.__timelines ||" not in html:
        # this CLI's lint wants the registry initialised before use
        html = html.replace("<head>", "<head><script>window.__timelines = window.__timelines || {};</script>", 1)
    return html


def _fallback_comp(name, title, duration, width, height, assets, vo) -> str:
    """A clean, always-renderable composition: title, then each footage clip /
    image as a full-bleed scene with push-in, captions-free, end card."""
    import html as h
    media = [a for a in assets if a["kind"] in ("video", "recording", "image", "design", "reference")][:8]
    n = max(1, len(media))
    intro, outro = 2.5, 2.5
    body_len = max(2.0, duration - intro - outro)
    seg = body_len / n
    clips, tweens = [], []
    for i, a in enumerate(media):
        start = intro + i * seg
        src = f"assets/{a['file']}"
        if a["kind"] in ("video", "recording"):
            clips.append(f'<div class="frame" id="w{i}"><video id="v{i}" class="clip" src="{src}" muted playsinline '
                         f'data-start="{start:.2f}" data-duration="{seg:.2f}" data-track-index="{2 + i % 2}" '
                         f'data-media-start="0"></video></div>')
        else:
            clips.append(f'<div class="frame" id="w{i}"><img id="v{i}" class="clip" src="{src}" '
                         f'data-start="{start:.2f}" data-duration="{seg:.2f}" data-track-index="{2 + i % 2}"></div>')
        tweens.append(f'tl.fromTo("#w{i}", {{scale:1.0}}, {{scale:1.08, duration:{seg:.2f}, ease:"none"}}, {start:.2f});')
    audio = ""
    if vo:
        audio = (f'<audio id="voiceover" class="clip" src="assets/{name}-voiceover{os.path.splitext(vo["path"])[1]}" '
                 f'data-start="0" data-duration="{vo["duration"]}" data-track-index="20" data-volume="1"></audio>')
    t = h.escape(title)
    end = duration - outro
    return f"""<!doctype html><html><head><meta charset="utf-8">
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#0b0b10;font-family:Inter,Segoe UI,sans-serif}}
#root{{position:relative;width:100%;height:100%;overflow:hidden}}
.frame{{position:absolute;inset:0;overflow:hidden}} .frame video,.frame img{{width:100%;height:100%;object-fit:cover}}
.card{{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;flex-direction:column;
background:radial-gradient(circle at 30% 30%,#6b5cff 0%,#1a1442 45%,#0b0b10 100%);color:#fff;text-align:center}}
.card h1{{font-size:{max(40, width // 18)}px;margin:0;letter-spacing:-0.03em;font-weight:700;padding:0 8%}}</style></head>
<body><div id="root" data-composition-id="{name}" data-start="0" data-duration="{duration}" data-width="{width}" data-height="{height}">
<div id="intro" class="clip card" data-start="0" data-duration="{intro}" data-track-index="1"><h1 id="t1">{t}</h1></div>
{''.join(clips)}
<div id="outro" class="clip card" data-start="{end:.2f}" data-duration="{outro}" data-track-index="1"><h1 id="t2">{t}</h1></div>
{audio}
</div><script>
const tl = gsap.timeline({{ paused: true }});
tl.fromTo("#t1", {{opacity:0, y:40}}, {{opacity:1, y:0, duration:0.9, ease:"power3.out"}}, 0.2);
{chr(10).join(tweens)}
tl.fromTo("#t2", {{opacity:0, scale:0.92}}, {{opacity:1, scale:1, duration:0.9, ease:"power3.out"}}, {end + 0.1:.2f});
window.__timelines["{name}"] = tl;
</script></body></html>"""


def _contact_sheet(frames: list[str], out: str) -> str:
    from PIL import Image
    ims = [Image.open(f).convert("RGB") for f in frames]
    if not ims:
        raise RuntimeError("no frames")
    w = 640
    ims = [im.resize((w, round(im.height * w / im.width))) for im in ims]
    cols = 2
    rows = (len(ims) + 1) // 2
    hmax = max(im.height for im in ims)
    sheet = Image.new("RGB", (w * cols, hmax * rows), "white")
    for i, im in enumerate(ims):
        sheet.paste(im, ((i % cols) * w, (i // cols) * hmax))
    sheet.save(out, quality=88)
    return out


def _crop_top(path: str, max_h: int) -> str:
    from PIL import Image
    im = Image.open(path)
    if im.height <= max_h:
        return path
    out = os.path.splitext(path)[0] + "-top.png"
    im.crop((0, 0, im.width, max_h)).save(out)
    return out
