"""
"Show me": step-by-step guidance on the real screen.

Each step: find the exact target (accessibility element, else OCR text, else a
vision box refined on a zoomed crop), walk the pet (or glide the orb) next to
it, draw an arrow + box + label, say the instruction, then wait for the user to
click it. After the click, look again and plan the next step, until the goal
is reached. The user can Skip (do it their own way), go Back, or Stop.
"""

from __future__ import annotations

import asyncio
import base64
import io
import time

from utils.logger import get_logger

log = get_logger(__name__)

MAX_STEPS = 16
WAIT_SECS = 180

STEP = """You are Canto, a desktop pet guiding the user step by step on their real screen. They click; you point.
Goal: {goal}
{notes}
Steps so far:
{history}
{last}

Look at the new screenshot and the element list ([id] role "name" box=[top,left,bottom,right], 0-1000 of the image).
Reply with ONE JSON object:
{{"done": true|false,
  "say": "the next instruction, one short sentence, e.g. 'Now click Night light.' (when done: a short happy wrap-up)",
  "label": "2-4 word tag shown next to the target",
  "target": element id or null,
  "box": [top,left,bottom,right] (0-1000) when the target has no element id, else null,
  "action": "click" | "drag" | "type" | "scroll" | "look",
  "to_target": drag only: element id where it is dropped, or null,
  "to_box": drag only: [top,left,bottom,right] of the drop place when it has no id (e.g. a spot on a timeline), else null,
  "note": "optional: a 2-6 word tip written beside the target, e.g. 'Quick color cast fix'; else empty",
  "confidence": 0.0-1.0}}
Rules: point at exactly one thing that is visible right now.
Finish (done=true) as soon as the goal is reached or the user has just done the final action (e.g. clicked "Create
account", "Send", "Save", "Export"): don't invent extra steps, don't ask them to re-check fields, never repeat a step that
already happened. Prefer an element id. Use "drag" when the thing has to be
dragged somewhere (a clip onto the timeline, a file into a folder, a slider): target = what to grab, to_target/to_box =
where to drop it. If the previous step didn't happen (screen unchanged), repeat it more clearly or offer another route.
When the goal is reached, done=true."""

REFINE = """This is a close-up of part of the user's screen. Find: {what}
Reply with ONE JSON object {{"box": [top,left,bottom,right]}} in 0-1000 of THIS image, tight around the exact thing to click,
or {{"box": null}} if it isn't in this image."""


class Guide:
    def __init__(self, comp, goal: str, question: str, ctx, first: dict):
        self.comp = comp
        self.goal = goal
        self.question = question
        self.ctx = ctx
        self.first = first
        self.history: list[str] = []
        self.steps: list[dict] = []
        self.notes = ""
        self.target = None
        self._event: asyncio.Event | None = None
        self._loop = None
        self._why = ""
        self._click = None
        self._down = None
        self.drop = None                    # drag steps: where the thing goes
        self.action = "click"
        self.stopped = False
        self.task = None

    # ── events from the user ───────────────────────────────────────────
    def _signal(self, why: str, click=None):
        if self._loop and self._event:
            def go():
                self._why, self._click = why, click
                self._event.set()
            self._loop.call_soon_threadsafe(go)

    @staticmethod
    def _near(rect, x, y, m=14) -> bool:
        l, tp, r, b = rect
        return l - m <= x <= r + m and tp - m <= y <= b + m

    def on_mouse(self, ev: str, x: int, y: int):
        """Mouse down / up anywhere (the low-level hook). Clicks finish a click step; a press on
        the thing to grab followed by a release on the drop place finishes a drag step."""
        if ev == "down" and self._elsewhere(x, y):
            return                                         # a click in another window (another app, the card): not a step
        if ev == "down":
            self._down = (x, y)
            if self.action != "drag" or self.drop is None:
                self.on_click(x, y)
            return
        if ev != "up" or self.action != "drag" or self.drop is None or not self._down:
            return
        dx, dy = self._down
        self._down = None
        if abs(dx - x) + abs(dy - y) < 10:
            return                                         # a plain click on the clip: still waiting for the drag
        if self.target and self._near(self.target, dx, dy, 24) and self._near(self.drop, x, y, 40):
            self._signal("drag_done", (x, y))
        else:
            self._signal("drag_other", (x, y))

    @staticmethod
    def _root_at(x: int, y: int) -> int:
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            u.WindowFromPoint.argtypes = [wintypes.POINT]
            u.WindowFromPoint.restype = wintypes.HWND
            u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            u.GetAncestor.restype = wintypes.HWND
            h = u.WindowFromPoint(wintypes.POINT(int(x), int(y)))
            return int(u.GetAncestor(h, 2) or 0) if h else 0      # GA_ROOT
        except Exception:
            return 0

    def _elsewhere(self, x: int, y: int) -> bool:
        own = getattr(self, "target_root", 0)
        if not own:
            return False
        root = self._root_at(x, y)
        return bool(root) and root != own

    def on_click(self, x: int, y: int):
        t = self.target
        if t is None:
            self._signal("click_any", (x, y))
            return
        self._signal("click_target" if self._near(t, x, y) else "click_other", (x, y))

    def skip(self):
        self._signal("skip")

    def back(self):
        self._signal("back")

    def stop(self, quiet: bool = False):
        self.stopped = True
        self._signal("stop")
        if self.task and not self.task.done() and self._loop:
            self._loop.call_soon_threadsafe(self.task.cancel)
        if self.comp.guide is self:
            self.comp.guide = None
        self.comp.clear_ink()
        if not quiet:
            self.comp.ui("hush")

    # ── finding the target ─────────────────────────────────────────────
    async def ground(self, step: dict, ctx) -> tuple | None:
        from core.companion.ask import box_to_rect
        e = ctx.by_id(step.get("target")) if step.get("target") is not None else None
        if e:
            return e.rect
        rect = box_to_rect(ctx, step.get("box")) if step.get("box") else None
        if rect is None:
            return None
        # snap to an element that sits right on the box centre
        cx, cy = (rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2
        hits = [el for el in ctx.elements if el.rect[0] <= cx <= el.rect[2] and el.rect[1] <= cy <= el.rect[3]
                and (el.rect[2] - el.rect[0]) * (el.rect[3] - el.rect[1]) < (ctx.size[0] * ctx.size[1]) / 30]
        if hits:
            return min(hits, key=lambda el: (el.rect[2] - el.rect[0]) * (el.rect[3] - el.rect[1])).rect
        # no element: zoom in on the box and ask for a tight one
        try:
            return await self._refine(ctx, rect, step.get("label") or step.get("say") or "the target")
        except Exception as ex:
            log.info("[PET] refine skipped: %s", str(ex)[:120])
            return rect

    async def _refine(self, ctx, rect, what: str) -> tuple:
        from core.companion import llm
        ox, oy = ctx.origin
        l, t, r, b = rect[0] - ox, rect[1] - oy, rect[2] - ox, rect[3] - oy
        w, h = r - l, b - t
        side = max(360, int(max(w, h) * 3))
        cx, cy = (l + r) / 2, (t + b) / 2
        L, T = max(0, int(cx - side / 2)), max(0, int(cy - side / 2))
        R, B = min(ctx.size[0], L + side), min(ctx.size[1], T + side)
        crop = ctx.image.crop((L, T, R, B))
        if crop.width < 800:
            crop = crop.resize((crop.width * 2, crop.height * 2))
        buf = io.BytesIO()
        crop.save(buf, "JPEG", quality=85)
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        res = await llm.see(REFINE.format(what=what), "Find it.", [url], max_tokens=200, timeout=15)
        bx = res.get("box")
        if not bx:
            return rect
        bt, bl, bb, br = [float(v) for v in bx][:4]
        cw, ch = R - L, B - T
        return (int(ox + L + bl * cw / 1000), int(oy + T + bt * ch / 1000),
                int(ox + L + br * cw / 1000), int(oy + T + bb * ch / 1000))

    # ── planning ───────────────────────────────────────────────────────
    async def _web_notes(self):
        try:
            from skills.default_web_search import DefaultWebSearchSkill
            app = (self.ctx.window or {}).get("process", "").replace(".exe", "")
            res = await asyncio.wait_for(DefaultWebSearchSkill()._search(f"how to {self.goal} {app} steps", 4, "basic"), 12)
            if res.success:
                self.notes = "Current instructions found on the web (may help):\n" + str(res.data)[:2500]
        except Exception as e:
            log.info("[PET] guide web check skipped: %s", str(e)[:120])

    async def plan(self, ctx, last: str) -> dict:
        from core.companion import llm
        from core.companion.ask import describe
        url, _ = ctx.data_url(1600)
        system = STEP.format(goal=self.goal, notes=self.notes,
                             history="\n".join(f"{i + 1}. {h}" for i, h in enumerate(self.history)) or "(none yet)",
                             last=last)
        prompt = f"{describe(ctx)}\n\nOn-screen elements:\n{ctx.listing()}"
        return await llm.see(system, prompt, [url], max_tokens=600)

    # ── showing a step ─────────────────────────────────────────────────
    def _place_avatar(self, rect):
        """Stand next to the target, on the side with more room."""
        from core.companion.manager import work_area_at, _scale_at, ORB_CSS
        from core.pet import pet, SPRITE
        comp = self.comp
        l, t, r, b = rect
        cx, cy = (l + r) // 2, (t + b) // 2
        wa = work_area_at(cx, cy)
        s = _scale_at(cx, cy)
        n = int((SPRITE if comp.pet_out() else ORB_CSS) * s)
        gap = int(10 * s)
        if comp.pet_out() and pet.sprite:
            pr = pet.sprite.rect()
            n = pr.right - pr.left
        room_left, room_right = l - wa[0], wa[2] - r
        if room_right >= n + gap or room_right >= room_left:
            x, side = r + gap, "right"
        else:
            x, side = l - gap - n, "left"
        y = cy - int(n * 0.55)
        x = min(max(x, wa[0]), wa[2] - n)
        y = min(max(y, wa[1]), wa[3] - n)
        comp._card_side = side                 # the card goes on the far side, away from the target
        if not comp.pet_out():
            comp.anchor_override = None        # the card follows the orb while it flies over
        comp.move_avatar(x, y, 0.65)
        comp.anchor_override = (x, y, x + n, y + n)
        comp._follow_card()
        comp.set_mood("point", point=-1 if side == "right" else 1)

    async def show(self, n: int, step: dict, rect, drop=None):
        comp = self.comp
        say = str(step.get("say") or "").strip()
        label = str(step.get("label") or "").strip()
        note = str(step.get("note") or "").strip()[:48]
        self.target = rect
        self.drop = drop if rect else None
        self.action = "drag" if self.drop else ("click" if (step.get("action") or "click") == "drag" else step.get("action") or "click")
        self._down = None
        self.target_root = self._root_at((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2) if rect else 0
        log.info("[PET] guide step %d: %s (%s)%s", n, say[:80], self.action, " → drop" if self.drop else "")
        if rect:
            await asyncio.to_thread(self._place_avatar, rect)
            if self.drop:
                comp.draw_ink([{"kind": "drag", "rect": rect, "to": self.drop, "label": label,
                                "to_label": str(step.get("to_label") or "Drop here")[:40]}])
            else:
                comp.draw_ink([{"kind": "point", "rect": rect, "label": label, "note": note,
                                "action": self.action}])
        else:
            comp.clear_ink()
        comp.ui("guide", step=n, text=say, label=label, say=say if comp.settings.get("speak", True) else "",
                goal=self.goal, pointing=bool(rect), action=step.get("action") or "click")

    async def _wait(self) -> str:
        self._event = asyncio.Event()
        self._why = ""
        try:
            await asyncio.wait_for(self._event.wait(), WAIT_SECS)
        except asyncio.TimeoutError:
            return "timeout"
        return self._why

    # ── the loop ───────────────────────────────────────────────────────
    async def run(self):
        from core.companion import screen
        comp = self.comp
        self._loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        comp.guide = self
        web = asyncio.create_task(self._web_notes()) if self.first.get("needs_web") else None
        step = dict(self.first.get("first_step") or {})
        if not step.get("say"):
            step["say"] = self.first.get("say") or "Let's do this together."
        ctx = self.ctx
        comp.remember(self.question, f"(guiding) {self.goal}")
        try:
            n = 0
            while n < MAX_STEPS and not self.stopped:
                if step.get("done"):
                    await self.finish(step.get("say") or "All done!")
                    return
                n += 1
                rect = await self.ground(step, ctx)
                drop = None
                if rect and step.get("action") == "drag" and (step.get("to_target") is not None or step.get("to_box")):
                    drop = await self.ground({"target": step.get("to_target"), "box": step.get("to_box"),
                                              "label": "where to drop it"}, ctx)
                self.steps.append({"step": step, "rect": rect})
                await self.show(n, step, rect, drop)
                why = await self._wait()
                if self.stopped or why == "stop":
                    return
                if why == "timeout":
                    comp.ui("bubble", text=f"I'll stop here. Hold {comp.settings['hotkey_ask']} any time to pick it up again.")
                    return
                if why == "back" and len(self.steps) >= 2:
                    self.steps.pop()
                    prev = self.steps.pop()
                    self.history = self.history[:-1]
                    step, n = prev["step"], n - 2
                    await asyncio.sleep(0.2)
                    ctx = await screen.capture_async()
                    continue
                did = {"click_target": "the user clicked it",
                       "drag_done": "the user dragged it to the right place",
                       "drag_other": "the user dragged something, but not from/to the places shown",
                       "click_other": "the user clicked somewhere else",
                       "click_any": "the user clicked",
                       "skip": "the user did this step their own way",
                       "back": "the user asked to go back"}.get(why, why)
                self.history.append(f"{step.get('say')} → {did}")
                comp.clear_ink()
                comp.set_mood("think")
                comp.ui("guide_wait")
                await asyncio.sleep(0.9 if why.startswith(("click", "drag")) else 0.3)    # let the app react to the click
                if web and not web.done():
                    try:
                        await asyncio.wait_for(asyncio.shield(web), 4)
                    except Exception:
                        pass
                ctx = await screen.capture_async()
                last = (f"Last step: \"{step.get('say')}\" — {did}"
                        + (f" at screen point {self._click}" if self._click and why in ("click_other", "drag_other") else "") + ".")
                step = await self.plan(ctx, last)
            if not self.stopped:
                await self.finish("That's as far as I can guide for now. Ask me again if you get stuck.")
        finally:
            if comp.guide is self:
                comp.guide = None
            comp.clear_ink()

    async def finish(self, say: str):
        comp = self.comp
        self.target = None
        comp.clear_ink()
        comp.guide = None
        comp.ui("guide_done", text=say, say=say if comp.settings.get("speak", True) else "")
        comp.set_mood("talk")
        if comp.pet_out():
            comp.pet_js({"react": "happy"})
        comp.remember(self.question, f"(guided) {self.goal} — finished")
