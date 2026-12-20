"""
Ask Canto: one look at the screen decides how to answer.

  answer       a short spoken answer + bubble; anything it refers to on screen
               gets circled
  guide        step-by-step: the pet walks to the button and points at it
  whiteboard   an animated, narrated explanation in a whiteboard window
  agent        real work in the user's apps (email, docs …) through the normal
               CantoWork agent, with its approval cards
"""

from __future__ import annotations

import json
import time

from utils.logger import get_logger

log = get_logger(__name__)

ROUTER = """You are Canto, a friendly desktop pet that lives on the user's screen. The user held a key and asked something out loud.
You see their screen (image 1; image 2, if present, is the part they circled with the mouse).
You also get the app in front and a list of on-screen elements: [id] role "name" box=[top,left,bottom,right] in 0-1000 of image 1.

Decide how to answer and reply with ONE JSON object:
{
  "mode": "answer" | "guide" | "whiteboard" | "agent",
  "say": "what you say out loud: 1-3 short, warm, plain sentences. No markdown, no lists, no emoji.",
  "text": "optional: a fuller written answer (markdown allowed) when the answer has detail worth reading; else empty",
  "highlight": [element ids (numbers) on screen that your answer is about, at most 4; [] if none],
  "highlight_boxes": [[top,left,bottom,right], ...] (0-1000) for things you mean that have no element id; usually [],
  "goal": "guide only: the end result the user wants, in their words",
  "first_step": guide only: {"say": "short instruction, e.g. 'Click Color in the bottom page bar.'", "label": "2-4 word tag",
                             "target": element id or null, "box": [top,left,bottom,right] or null,
                             "action": "click" | "drag" | "type" | "scroll",
                             "to_target": drag only: element id of the drop place or null, "to_box": drag only: box or null,
                             "note": "optional 2-6 word tip written beside the target, else empty"},
  "needs_web": guide only: true when the steps depend on an app version or feature you are not sure about,
  "topic": "whiteboard only: what to explain",
  "task": "agent only: the job, written as a clear instruction for an assistant with app access"
}

The screen IS the context. "this website", "this page", "this site", "this app", "here", "this", "it" always mean
what is on their screen right now (the app/page in front; its web address is given when it's a browser).
Never ask which website or app they mean, and never ask for a URL: look at the screenshot.

When to use each mode:
- "guide": they want to DO something on this computer or on the page in front ("how do I…", "where is…", "show me how",
  "help me register / sign up / sign in / log in / change / find / import…"). Pointing is your job: guide even when it is
  a website (sign-up, log-in, settings, checkout…). Give the first step now; you get a new screenshot after each click.
  Point at real things you can see. If the thing is not visible yet (needs a menu, a scroll or another page), the first
  step is how to get there.
- "whiteboard": they ask to explain/teach/visualise a concept, or say "whiteboard", "draw", "diagram", "in 3D".
- "agent": they want work DONE for them that you can't do by pointing: send/draft an email, schedule, research and write,
  create a document, post… (anything with "for me", "send", "make me a…"). "Show me how" / "how do I" is never agent.
- "answer": everything else, including questions about what's on screen ("what's this error?", "summarise this page").
  Read the screen carefully and answer from what you see. Circle what you mention.
Never claim you clicked or changed anything yourself; in guide mode the user clicks."""


import re

_SCREEN_RE = re.compile(
    r"\b(this|that|the current|my current|current|the open|my open)\s+(web\s?site|site|web\s?page|page|app|application|program|"
    r"screen|window|tab|document|doc|form|tool|software|game|menu|dialog|popup|pop-up|error|button|setting|settings|timeline|editor)\b"
    r"|\b(on|in|of)\s+(my|the)\s+screen\b|\bon\s+screen\b|\bwhat\s*(?:'s| is)\s+(this|that)\b|\bwhere\s+(do|can|should)\s+i\s+click\b"
    r"|\bwhere\s+is\s+the\b.*\b(button|menu|option|setting|tab|icon)\b|\bshow\s+me\s+(how|where)\b|\bwalk\s+me\s+through\b"
    r"|\bhow\s+(do|can|should|would)\s+i\b.*\b(here|this|these|it)\b"
    r"|\bhow\s+(do|can)\s+i\s+(sign\s*(in|up)|log\s*in|register|create\s+an?\s+account)\b|\bclick\s+here\b"
    r"|\bguide\s+me\b|\bpoint\s+(me\s+)?(to|at)\b|\b(read|summari[sz]e|explain|translate)\s+(this|that|what i)\b",
    re.I)


def refers_to_screen(text: str) -> bool:
    """A chat message that is about what's on the user's screen (so it needs a look, not a URL)."""
    return bool(_SCREEN_RE.search(text or ""))


def _crop_circle(ctx, circle: list) -> tuple[str | None, list | None]:
    if len(circle) < 4:
        return None, None
    import base64
    import io
    xs, ys = [p[0] for p in circle], [p[1] for p in circle]
    ox, oy = ctx.origin
    l, t = max(min(xs) - ox - 20, 0), max(min(ys) - oy - 20, 0)
    r, b = min(max(xs) - ox + 20, ctx.size[0]), min(max(ys) - oy + 20, ctx.size[1])
    if r - l < 8 or b - t < 8:
        return None, None
    crop = ctx.image.crop((int(l), int(t), int(r), int(b)))
    crop.thumbnail((1200, 1200))
    buf = io.BytesIO()
    crop.save(buf, "JPEG", quality=80)
    box = [int(t * 1000 / ctx.size[1]), int(l * 1000 / ctx.size[0]), int(b * 1000 / ctx.size[1]), int(r * 1000 / ctx.size[0])]
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(), box


def describe(ctx) -> str:
    w = ctx.window or {}
    out = f"App in front: {w.get('process') or '?'} — window title: \"{(w.get('title') or '')[:120]}\""
    if w.get("url"):
        out += f"\nWeb address in its address bar: {w['url'][:300]}"
    return out


def screen_text(ctx, limit: int = 1800) -> str:
    """The readable text on screen (top to bottom), for an assistant that can't see the image."""
    rows = sorted(ctx.elements, key=lambda e: (e.rect[1] // 12, e.rect[0]))
    out, n = [], 0
    for e in rows:
        name = (e.name or "").strip()
        if not name or e.password:
            continue
        out.append(name)
        n += len(name) + 3
        if n > limit:
            break
    return " · ".join(out)


def box_to_rect(ctx, box) -> tuple | None:
    """[top,left,bottom,right] in 0..1000 of the capture → screen rect."""
    try:
        t, l, b, r = [float(v) for v in box][:4]
    except Exception:
        return None
    if not (0 <= l < r <= 1000 and 0 <= t < b <= 1000):
        return None
    x0, y0 = ctx.denorm(l, t)
    x1, y1 = ctx.denorm(r, b)
    return (x0, y0, x1, y1)


def highlight_items(ctx, res: dict) -> list[dict]:
    items = []
    for i in (res.get("highlight") or [])[:4]:
        e = ctx.by_id(i)
        if e:
            items.append({"kind": "circle", "rect": e.rect, "label": ""})
    for bx in (res.get("highlight_boxes") or [])[:3]:
        r = box_to_rect(ctx, bx)
        if r:
            items.append({"kind": "circle", "rect": r, "label": ""})
    return items


async def handle(comp, question: str, ctx, circle: list):
    from core.companion import llm
    url, _ = ctx.data_url(1600)
    images = [url]
    extra = ""
    crop, cbox = _crop_circle(ctx, circle)
    if crop:
        images.append(crop)
        extra = f"\nThe user circled this area (box {cbox}); image 2 is a close-up of it. \"this\"/\"that\" means what's inside."
    history = ""
    if comp.convo:
        history = "\nEarlier in this conversation (a follow-up may refer to it):\n" + "\n".join(
            f"- User: {q}\n  You: {a[:300]}" for q, a in comp.convo[-3:])
    modes = ["answer"]
    st = comp.settings
    if st.get("guide"):
        modes.append("guide")
    if st.get("whiteboard"):
        modes.append("whiteboard")
    if st.get("agents"):
        modes.append("agent")
    prompt = (f"{describe(ctx)}{extra}{history}\n\nOn-screen elements:\n{ctx.listing()}\n\n"
              f"Allowed modes right now: {', '.join(modes)}.\n\nThe user asked: \"{question}\"")
    t0 = time.time()
    res = await llm.see(ROUTER, prompt, images, max_tokens=1600)
    mode = res.get("mode") if res.get("mode") in modes else "answer"
    log.info("[PET] ask → %s in %.1fs", mode, time.time() - t0)
    say = str(res.get("say") or "").strip()
    if comp.settings.get("speak", True) and (say or mode in ("guide", "whiteboard")):
        await comp.voice_ready()          # first ask right after launch: wait for the voice to wake

    if mode == "guide":
        from core.companion.guide import Guide
        g = Guide(comp, str(res.get("goal") or question), question, ctx, res)
        await g.run()
        return

    if mode == "whiteboard":
        from core.companion import board
        await board.run(comp, str(res.get("topic") or question), question, say)
        return

    if mode == "agent":
        task = str(res.get("task") or question)
        w = ctx.window or {}
        where = f"{w.get('process') or 'an app'} — \"{(w.get('title') or '')[:100]}\""
        note = (f"(Asked from the desktop pet. On the user's screen right now: {where}"
                + (f", web address {w['url'][:300]}" if w.get("url") else "")
                + f". Visible text: {screen_text(ctx)}\n"
                "\"This website / this page / this app / this\" means that screen. Do not ask the user which site or for "
                "a URL — use the address above (open it in the browser if you need to work on it).)")
        comp.set_mood("think")
        comp.agent_running = True
        comp.ui("agent", text=f"{task}\n\n{note}", say=say or "On it.", you=question)
        comp.remember(question, f"(started a task) {task}")
        try:                                   # keep listening while it works: steer it by voice, approve by voice
            from core.live.session import session
            session.start("pet task")
        except Exception as e:
            log.debug("[PET] live session didn't start: %s", e)
        return

    text = str(res.get("text") or "").strip()
    items = highlight_items(ctx, res)
    if items:
        comp.draw_ink(items, origin_from_avatar=False)
    comp.ui("bubble", you=question, text=text or say, say=say if comp.settings.get("speak", True) else "")
    comp.set_mood("talk" if say and comp.settings.get("speak", True) else "idle")
    comp.remember(question, text or say)
