"""
"Explain it on a whiteboard": the model writes a board spec (a layout +
content + narrated beats), and whiteboard.html draws it stroke by stroke while
the pet narrates, circling what matters. 3D explainers use the same window.

The model never places things by coordinates: it picks a layout (flow,
timeline, cycle, compare, tree, steps, 3d) and the page lays it out, so every
board looks clean.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from pathlib import Path

from utils.logger import get_logger
from utils.osutil import BACKEND_PORT
from utils.paths import get_data_dir

log = get_logger(__name__)

TITLE = "CantoWork Whiteboard"
ICONS = ("laptop server globe cloud database user users phone mail lock key gear bulb chart house building car "
         "rocket book camera heart star clock money cart doc folder search wifi bolt leaf sun water flag film "
         "mountain tent brain atom code shield plane ship music chat target").split()
LAYOUTS = ("sketch", "flow", "timeline", "cycle", "compare", "tree", "steps", "3d")
SHAPES = ("box", "roundbox", "cylinder", "tube", "sphere", "cone", "torus", "capsule", "gear", "spring", "wheel", "lathe")
MATERIALS = ("steel", "aluminum", "chrome", "iron", "brass", "copper", "gold", "rubber", "plastic", "painted", "wood",
             "ceramic", "matte", "glass", "emissive")
MARKS = ("drawing", "text", "box", "arrow")
_PATH_OK = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9eE.,\-\s]+$")
_boards: dict[str, dict] = {}
_window = None

SYSTEM = f"""You are Canto, a friendly teacher who explains things on a whiteboard while talking. A pen draws
every line and writes every word live while you speak, so the board builds up as you explain.
Make ONE JSON object describing the board. Pick the layout that fits best:
  "sketch"   a hand-drawn explanation: simple drawings (a light bulb, a phone, a heart, the sun…), words and arrows
             placed freely. Best for ideas, analogies, "draw me…", anything visual that isn't a strict diagram → marks
  "flow"     things connected by arrows (how something works, a process with branches)  → nodes + edges
  "steps"    an ordered sequence                                                       → nodes (in order)
  "cycle"    a loop that repeats                                                       → nodes (in order)
  "tree"     one idea splitting into parts                                             → nodes + edges (parent → child)
  "timeline" events in time                                                            → items
  "compare"  two or three options side by side                                         → columns
  "3d"       a physical object, machine or structure as a realistic 3D model with named parts → parts
Schema:
{{"title": "short title",
  "subtitle": "one short line",
  "layout": one of {list(LAYOUTS)},
  "marks": [  // sketch only. The board is 1000 wide × 620 tall, (0,0) top-left; keep 40px margins; don't overlap marks
    {{"id": "m1", "kind": "drawing", "box": [x, y, w, h], "paths": ["SVG path d", ...], "icon": optional icon name,
      "label": "optional ≤ 4 words written under it", "fill": optional pastel "#hex" for the first path}},
       // paths are drawn in a 0-100 × 0-100 square (scaled into box). Draw the real outline of the thing with a few
       // clean strokes (M, L, Q, C, A, Z), 1-6 paths, each under 400 characters. Or set "icon" and leave paths empty.
    {{"id": "m2", "kind": "text", "at": [x, y], "text": "≤ 8 words", "size": "title" | "body" | "note",
      "align": "start" | "middle", "underline": true|false}},
    {{"id": "m3", "kind": "box", "box": [x, y, w, h], "text": "≤ 5 words"}},
    {{"id": "m4", "kind": "arrow", "from": "m1" or [x, y], "to": "m3" or [x, y], "text": "optional ≤ 3 words", "bend": -0.4..0.4}}
  ],
  "nodes": [{{"id": "n1", "text": "≤ 3 words", "sub": "optional ≤ 6 words", "icon": icon name}}],
  "edges": [{{"from": "n1", "to": "n2", "text": "optional ≤ 3 words"}}],
  "items": [{{"id": "i1", "when": "1969", "text": "≤ 6 words", "icon": icon name}}],
  "columns": [{{"id": "c1", "title": "≤ 3 words", "points": ["≤ 6 words", "..."], "icon": icon name}}],
  "parts": [{{"id": "p1", "name": "Piston", "shape": one of {list(SHAPES)}, "material": one of {list(MATERIALS)},
             "pos": [x, y, z], "size": [w, h, d], "rot": [x°, y°, z°], "color": optional "#hex",
             "repeat": optional {{"n": 2-8, "step": [dx, dy, dz]}}, "teeth": gear only, "turns": spring only,
             "profile": lathe only [[radius, y], ...] (4-16 points, bottom to top), "nolabel": true for unnamed detail parts}}],
  "beats": [{{"say": "1-2 short spoken sentences", "show": ["ids drawn while saying this"], "focus": "id to circle, or empty"}}]
}}
Rules:
- 3-7 beats; the whole narration 25-60 seconds; plain warm speech, no markdown.
- Every mark/node/item/column/part appears in exactly one beat's "show", in drawing order (an arrow after both its ends).
- At most 14 marks, 8 nodes, 7 items, 3 columns (≤ 4 points each), 24 parts.
- Icons must come from: {", ".join(ICONS)}.
- Sketch: a title text at the top centre (size "title", align "middle", at about [500, 70]), then 2-4 drawings
  (150-230 px boxes) with labels, plus boxes and arrows that tell the idea. Lay them out left to right or in a clear
  grid with at least 60 px between marks; nothing overlaps. Use "icon" when one of the icons is the thing; otherwise
  draw the real outline. Example, a light bulb: ["M50 8 C28 8 18 26 22 42 C25 54 35 58 37 68 L63 68 C65 58 75 54 78 42
  C82 26 72 8 50 8 Z", "M38 76 L62 76", "M40 84 L60 84", "M44 92 L56 92", "M45 68 L44 50 L50 56 L56 50 L55 68"].
- 3D must look like the real thing, in true proportions, like a professional technical illustration:
  units are metres-ish, roughly -3..3, y is up, the model resting on y=0 or above. Shape notes: cylinder/tube/cone/
  capsule/spring stand along y; size = [diameter, height, depth(spring wire / torus tube thickness)]; gear lies flat
  (size [diameter, thickness, -]); wheel = tyre facing z (size [diameter, -, width]); use rot to turn parts.
  Real materials: engine block "iron", pistons "aluminum", shafts "steel", bearings "chrome", wires "copper",
  casings or cut-away covers "glass" so the inside shows. Use "repeat" for rows of identical parts (cylinders, valves).
  Build 10-24 parts, name the important ones with their real names (the labels are drawn with leader lines).
  Repeated parts: ONE part with "repeat" and one name without a number ("Piston", never "Piston 1", "Piston 2").
  Assemble parts so they touch like the real thing (a piston sits inside its cylinder, rods reach the crankshaft);
  shaped parts (bowls, shades, bottles, pistons with rings, bases) use "lathe" profiles, housings use "roundbox".
  Recipe, an engine: iron roundbox block; glass "tube" cylinder sleeves through it (repeat along x); aluminum pistons
  inside them (repeat); steel connecting rods (thin cylinders, repeat) down to a steel crankshaft lying along x
  (cylinder, rot [0,0,90]); aluminum roundbox cylinder head on top; steel camshaft along x above it; thin steel valves
  (repeat); iron flywheel disc (cylinder, rot [0,0,90]) at one end of the crankshaft.
  Example, a desk lamp (parts only): [{{"id":"base","name":"Base","shape":"lathe","material":"iron","pos":[0,0,0],
  "size":[1.6,0.2,1.6],"profile":[[0,0],[0.8,0],[0.8,0.06],[0.6,0.16],[0,0.18]]}}, {{"id":"arm","name":"Arm",
  "shape":"cylinder","material":"chrome","pos":[0,1.1,0],"size":[0.08,1.9,0.08],"rot":[0,0,12]}}, {{"id":"shade",
  "name":"Shade","shape":"lathe","material":"painted","color":"#1f5f8b","pos":[0.35,2.05,0],"rot":[0,0,-120],
  "size":[1,1,1],"profile":[[0.08,0],[0.12,0.05],[0.45,0.45],[0.47,0.5]]}}, {{"id":"bulb","name":"Bulb",
  "shape":"sphere","material":"emissive","color":"#ffd27a","pos":[0.55,1.95,0],"size":[0.22,0.22,0.22]}}]
Reply with only the JSON."""


def get(bid: str) -> dict | None:
    return _boards.get(bid)


def _mark_rect(m: dict) -> list[float]:
    """The area a mark really covers on the 1000×620 board (a drawing's label sits under it)."""
    if m["kind"] == "drawing":
        x, y, w, h = m["box"]
        extra = 34 if m.get("label") else 0
        lw = len(m.get("label") or "") * 11
        return [min(x, x + w / 2 - lw / 2), y, max(x + w, x + w / 2 + lw / 2), y + h + extra]
    if m["kind"] == "box":
        x, y, w, h = m["box"]
        return [x, y, x + w, y + h]
    if m["kind"] == "text":
        big = m["size"] == "title"
        lines = max(1, -(-len(m["text"]) // (30 if big else 34)))
        w = min(len(m["text"]), 30 if big else 34) * (15 if big else 10)
        lh = 34 if big else 22
        x, y = m["at"]
        x0 = x - w / 2 if m["align"] == "middle" else x
        return [x0, y - lh, x0 + w, y - lh + lh * lines + 6]
    return [0, 0, 0, 0]


def _move_mark(m: dict, dx: float, dy: float):
    if m["kind"] in ("drawing", "box"):
        m["box"][0] += dx
        m["box"][1] += dy
    elif m["kind"] == "text":
        m["at"][0] += dx
        m["at"][1] += dy


def _space_marks(marks: list[dict], gap: float = 18):
    """Models often stack two drawings on the same spot: nudge each mark to the nearest free place."""
    placed: list[list[float]] = []

    def hits(r):
        return any(r[0] < p[2] + gap and r[2] > p[0] - gap and r[1] < p[3] + gap and r[3] > p[1] - gap for p in placed)

    for m in marks:
        if m["kind"] == "arrow":
            continue
        r = _mark_rect(m)
        if hits(r):
            best = None
            for ring in range(1, 30):
                for dx, dy in ((ring * 24, 0), (-ring * 24, 0), (0, ring * 24), (0, -ring * 24),
                               (ring * 24, ring * 24), (-ring * 24, ring * 24), (ring * 24, -ring * 24), (-ring * 24, -ring * 24)):
                    q = [r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy]
                    if q[0] < 10 or q[1] < 10 or q[2] > 990 or q[3] > 612 or hits(q):
                        continue
                    best = (dx, dy)
                    break
                if best:
                    break
            if best:
                _move_mark(m, *best)
                r = _mark_rect(m)
        placed.append(r)


def validate(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ValueError("board spec isn't an object")
    layout = spec.get("layout") if spec.get("layout") in LAYOUTS else "flow"
    out = {"title": str(spec.get("title") or "Whiteboard")[:80], "subtitle": str(spec.get("subtitle") or "")[:120],
           "layout": layout, "marks": [], "nodes": [], "edges": [], "items": [], "columns": [], "parts": [], "beats": []}
    ids: set[str] = set()

    def nid(raw, prefix, i):
        v = re.sub(r"[^A-Za-z0-9_-]", "", str(raw or "")) or f"{prefix}{i + 1}"
        while v in ids:
            v += "x"
        ids.add(v)
        return v

    def icon(v):
        v = str(v or "").lower().strip()
        return v if v in ICONS else ""

    for i, n in enumerate((spec.get("nodes") or [])[:8]):
        if isinstance(n, dict) and n.get("text"):
            out["nodes"].append({"id": nid(n.get("id"), "n", i), "text": str(n["text"])[:40],
                                 "sub": str(n.get("sub") or "")[:60], "icon": icon(n.get("icon"))})
    node_ids = {n["id"] for n in out["nodes"]}
    for e in (spec.get("edges") or [])[:16]:
        if isinstance(e, dict) and e.get("from") in node_ids and e.get("to") in node_ids and e["from"] != e["to"]:
            out["edges"].append({"from": e["from"], "to": e["to"], "text": str(e.get("text") or "")[:30]})
    for i, it in enumerate((spec.get("items") or [])[:7]):
        if isinstance(it, dict) and it.get("text"):
            out["items"].append({"id": nid(it.get("id"), "i", i), "when": str(it.get("when") or "")[:16],
                                 "text": str(it["text"])[:60], "icon": icon(it.get("icon"))})
    for i, c in enumerate((spec.get("columns") or [])[:3]):
        if isinstance(c, dict) and c.get("title"):
            out["columns"].append({"id": nid(c.get("id"), "c", i), "title": str(c["title"])[:40],
                                   "points": [str(p)[:70] for p in (c.get("points") or [])[:4]],
                                   "icon": icon(c.get("icon"))})

    def vec(v, d, n=3):
        try:
            v = [float(x) for x in v][:n]
            return v if len(v) == n else d
        except Exception:
            return d

    def hexcol(v):
        v = str(v or "")
        return v if re.fullmatch(r"#[0-9a-fA-F]{6}", v) else ""

    def num(v, lo, hi, d):
        try:
            return max(lo, min(hi, float(v)))
        except Exception:
            return d

    # sketch marks
    mark_ids_all: set[str] = set()
    raw_marks = [m for m in (spec.get("marks") or []) if isinstance(m, dict) and m.get("kind") in MARKS][:14]
    for i, m in enumerate(raw_marks):
        kind = m["kind"]
        mk = {"id": nid(m.get("id"), "m", i), "kind": kind}
        mark_ids_all.add(mk["id"])
        if kind == "drawing":
            x, y, w, h = vec(m.get("box"), [100, 120, 220, 220], 4)
            w, h = num(w, 40, 900, 220), num(h, 40, 560, 220)
            mk["box"] = [num(x, 0, 1000 - w, 100), num(y, 0, 620 - h, 120), w, h]
            mk["paths"] = [str(d)[:900] for d in (m.get("paths") or [])[:8]
                           if isinstance(d, str) and d.strip() and _PATH_OK.match(d)]
            mk["icon"] = "" if mk["paths"] else icon(m.get("icon"))     # its own drawing wins: never both
            if not mk["paths"] and not mk["icon"]:
                continue
            mk["label"] = str(m.get("label") or "")[:40]
            mk["fill"] = hexcol(m.get("fill"))
        elif kind == "text":
            if not str(m.get("text") or "").strip():
                continue
            x, y = vec(m.get("at"), [60, 80], 2)
            mk.update(at=[num(x, 10, 990, 60), num(y, 24, 610, 80)], text=str(m["text"])[:70],
                      size=m.get("size") if m.get("size") in ("title", "body", "note") else "body",
                      align="middle" if m.get("align") == "middle" else "start", underline=bool(m.get("underline")))
        elif kind == "box":
            x, y, w, h = vec(m.get("box"), [100, 120, 200, 90], 4)
            w, h = num(w, 60, 900, 200), num(h, 40, 400, 90)
            mk.update(box=[num(x, 0, 1000 - w, 100), num(y, 0, 620 - h, 120), w, h], text=str(m.get("text") or "")[:50],
                      fill=hexcol(m.get("fill")))
        else:   # arrow: ends are mark ids (checked below) or points
            mk.update(text=str(m.get("text") or "")[:30], bend=num(m.get("bend"), -0.5, 0.5, 0.14))
            for end in ("from", "to"):
                v = m.get(end)
                if isinstance(v, list):
                    px, py = vec(v, [0, 0], 2)
                    mk[end] = [num(px, 0, 1000, 0), num(py, 0, 620, 0)]
                else:
                    mk[end] = str(v or "")
        out["marks"].append(mk)
    _space_marks(out["marks"])
    mark_ids = {m["id"] for m in out["marks"] if m["kind"] != "arrow"}
    out["marks"] = [m for m in out["marks"] if m["kind"] != "arrow"
                    or all(isinstance(m[e], list) or m[e] in mark_ids for e in ("from", "to"))]
    kept = {m["id"] for m in out["marks"]}
    ids -= {f"{x}" for x in mark_ids_all} - kept

    for i, p in enumerate((spec.get("parts") or [])[:24]):
        if isinstance(p, dict):
            mat = p.get("material") if p.get("material") in MATERIALS else ("glass" if p.get("glass") else "")
            part = {"id": nid(p.get("id"), "p", i), "name": str(p.get("name") or "")[:32],
                    "shape": p.get("shape") if p.get("shape") in SHAPES else "box",
                    "material": mat or "matte",
                    "pos": [max(-8, min(8, x)) for x in vec(p.get("pos"), [0, 0, 0])],
                    "size": [max(0.01, min(8, abs(x))) for x in vec(p.get("size"), [1, 1, 1])],
                    "rot": vec(p.get("rot"), [0, 0, 0]),
                    "color": hexcol(p.get("color")),
                    "nolabel": bool(p.get("nolabel")) or not p.get("name")}
            rp = p.get("repeat")
            if isinstance(rp, dict):
                n = int(num(rp.get("n"), 1, 12, 1))
                if n > 1:
                    part["repeat"] = {"n": n, "step": [max(-4, min(4, x)) for x in vec(rp.get("step"), [1, 0, 0])]}
            if part["shape"] == "gear":
                part["teeth"] = int(num(p.get("teeth"), 6, 60, 18))
            if part["shape"] == "spring":
                part["turns"] = int(num(p.get("turns"), 2, 20, 6))
            if part["shape"] == "lathe":
                prof = []
                for pt in (p.get("profile") or [])[:24]:
                    r, y = vec(pt, None, 2) or (None, None)
                    if r is not None:
                        prof.append([max(0.0, min(8, r)), max(-8, min(8, y))])
                if len(prof) >= 2:
                    part["profile"] = prof
                else:
                    part["shape"] = "cylinder"
            out["parts"].append(part)
    if layout == "sketch" and not out["marks"]:
        raise ValueError("a sketch needs marks")
    if layout == "3d" and not out["parts"]:
        raise ValueError("a 3D board needs parts")
    if layout == "timeline" and not out["items"]:
        raise ValueError("a timeline needs items")
    if layout == "compare" and not out["columns"]:
        raise ValueError("a comparison needs columns")
    if layout in ("flow", "steps", "cycle", "tree") and not out["nodes"]:
        raise ValueError("this board needs nodes")

    shown: set[str] = set()
    for b in (spec.get("beats") or [])[:8]:
        if not isinstance(b, dict) or not str(b.get("say") or "").strip():
            continue
        show = [s for s in (b.get("show") or []) if s in ids and s not in shown]
        shown.update(show)
        out["beats"].append({"say": str(b["say"])[:400], "show": show,
                             "focus": b.get("focus") if b.get("focus") in ids else ""})
    rest = [i for i in [*(m["id"] for m in out["marks"]), *(n["id"] for n in out["nodes"]), *(x["id"] for x in out["items"]),
                        *(c["id"] for c in out["columns"]), *(p["id"] for p in out["parts"])] if i not in shown]
    if not out["beats"]:
        out["beats"] = [{"say": out["title"], "show": rest, "focus": ""}]
    elif rest:
        out["beats"][-1]["show"] += rest
    return out


BUDGET_SECS = 28          # the whole plan, retries included: a board (3D too) is drawing within 30 s


async def make(topic: str, question: str) -> dict:
    from core.companion import llm
    last = None
    prompt = f"Explain this on a whiteboard: {topic}\n(The user asked: \"{question}\")"
    end = time.time() + BUDGET_SECS
    for _ in range(2):
        left = end - time.time()
        if left < 6:
            break
        try:
            t0 = time.time()
            raw = await asyncio.wait_for(llm.think_json(SYSTEM, prompt, max_tokens=4000, timeout=left), left)
            spec = validate(raw)
            log.info("[PET] board planned in %.1fs (%s, %d parts/marks)", time.time() - t0, spec["layout"],
                     len(spec["parts"]) + len(spec["marks"]) + len(spec["nodes"]))
            return spec
        except Exception as e:
            last = e
            prompt += f"\n\nYour last answer was rejected ({str(e)[:200]}). Follow the schema exactly."
    raise RuntimeError(f"Couldn't draw that board: {last or 'it took too long'}")


def _open_window(bid: str):
    global _window
    import webview
    from core.companion.manager import companion
    if _window is not None:
        try:
            _window.evaluate_js(f"window.loadBoard && loadBoard({json.dumps(bid)})")
            _window.restore()
            _window.show()
            from utils.window_focus import focus_window
            focus_window(TITLE)
            return
        except Exception:
            _window = None
    from core.companion import screen
    from core.companion.manager import work_area_at, _scale_at
    x, y = screen.cursor_pos()
    wa = work_area_at(x, y)
    s = _scale_at(x, y)
    W, H = 1040, 720
    ww, wh = int(W * s), int(H * s)
    px = int(wa[0] + (wa[2] - wa[0] - ww) / 2)
    py = int(wa[1] + (wa[3] - wa[1] - wh) / 2)
    win = webview.create_window(TITLE, url=f"http://127.0.0.1:{BACKEND_PORT}/hud/whiteboard.html?id={bid}",
                                js_api=companion.api, width=W, height=H, x=int(px / s), y=int(py / s),
                                min_size=(640, 460), frameless=True, easy_drag=False, background_color="#fbfbfd")

    def closed():
        global _window
        _window = None
        companion.ui_action("whiteboard_closed")
    win.events.closed += closed
    _window = win


def close_window():
    global _window
    w, _window = _window, None
    if w is not None:
        try:
            w.destroy()
        except Exception:
            pass


async def run(comp, topic: str, question: str, say: str):
    """Open the board at once (blank, the pen waiting), plan it, then it draws itself live."""
    bid = uuid.uuid4().hex[:10]
    title = topic.strip().rstrip("?.!")
    title = (title[:1].upper() + title[1:])[:70] or "Whiteboard"
    _boards[bid] = {"pending": True, "title": title, "question": question, "at": time.time()}
    while len(_boards) > 12:
        _boards.pop(next(iter(_boards)))
    threading.Thread(target=_open_window, args=(bid,), daemon=True).start()
    comp.ui("status", text="Opening the whiteboard…", end=4)
    comp.set_mood("think")
    try:
        spec = await make(topic, question)
    except Exception as e:
        _boards[bid] = {"error": str(e)[:200], "title": title}
        raise
    spec["question"] = question
    spec["at"] = time.time()
    _boards[bid] = spec
    comp.ui("status", text=f"On the whiteboard: {spec['title']}", end=3)
    comp.remember(question, f"(drew a whiteboard) {spec['title']}: " + " ".join(b["say"] for b in spec["beats"])[:600])


def save_to_chat(bid: str, png: bytes) -> dict:
    spec = _boards.get(bid)
    if spec is None:
        raise ValueError("That board is no longer open.")
    if "beats" not in spec:
        raise ValueError("The board isn't finished yet.")
    if not png.startswith(b"\x89PNG"):
        raise ValueError("The picture didn't come through.")
    from core import chat_store, outputs
    from core.pet import pet
    d = Path(get_data_dir()) / "pet" / "boards"
    d.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9 _-]", "", spec["title"]).strip()[:50] or "Whiteboard"
    path = d / f"{safe} {bid}.png"
    path.write_bytes(png)
    entry = outputs.register(str(path), media=True)
    cid = pet.chat_id(new=True, title=spec["title"][:60])
    chat_store.append(cid, "user", spec.get("question") or spec["title"])
    text = f"**{spec['title']}**\n\n" + "\n\n".join(b["say"] for b in spec["beats"])
    chat_store.append(cid, "assistant", text, meta={"files": [outputs.card(entry)]} if entry else None)
    return {"chat_id": cid, "path": str(path)}
