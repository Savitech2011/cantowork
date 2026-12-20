"""
Notes and circles the live agent draws on the user's screen (not into an app),
drawn by the pet's ink layer. Each has an id so the user can change it by voice:
"write that in red" → note(id, color=red); "make it way bigger" → size=huge;
"get rid of that" → clear_notes(id). Check-lists work by rewriting a note
("✓ " in front of the done lines).
"""

from __future__ import annotations

import itertools
import re
import threading

_lock = threading.Lock()
_items: dict[str, dict] = {}
_ids = itertools.count(1)

COLORS = {"red": "#e5322d", "blue": "#2f6bff", "green": "#1f9d55", "yellow": "#f2b705", "orange": "#ff6a1f",
          "purple": "#7c5cff", "pink": "#ff4fa3", "black": "#1b1b1f", "white": "#ffffff", "gray": "#6b7280",
          "grey": "#6b7280", "teal": "#0ea5a4"}
SIZES = {"tiny": 16, "small": 20, "normal": 28, "medium": 28, "large": 40, "big": 44, "bigger": 52,
         "huge": 72, "way bigger": 72, "giant": 96}


def _color(c: str) -> str:
    c = (c or "").strip().lower()
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return c
    return COLORS.get(c, "")


def _size(v, current: int = 28) -> int:
    v = str(v or "").strip().lower()
    if not v:
        return current
    if v.isdigit():
        return max(12, min(int(v), 160))
    if v in ("bigger", "larger"):
        return min(160, int(current * 1.6))
    if v in ("smaller",):
        return max(12, int(current / 1.5))
    return SIZES.get(v, current)


def _comp():
    try:
        from core.companion.manager import companion
        return companion if companion.ink else None
    except Exception:
        return None


def _default_rect(text: str, size: int) -> tuple:
    try:
        from core.companion.manager import work_area_at
        from core.companion.screen import cursor_pos
        x, y = cursor_pos()
        l, t, r, b = work_area_at(x, y)
    except Exception:
        l, t, r, b = 0, 0, 1920, 1080
    w = _text_w(text, size)
    stack = sum(1 for it in _items.values() if it.get("auto")) * int(size * 1.6)
    left = l + (r - l - w) // 2
    top = t + int((b - t) * 0.18) + stack
    return (left, top, left + w, top + _text_h(text, size))


def _text_w(text: str, size: int) -> int:
    return int(max((len(x) for x in (text or " ").split("\n")), default=1) * size * 0.58) + 8


def _text_h(text: str, size: int) -> int:
    return int(len((text or " ").split("\n")) * size * 1.25) + 6


def redraw():
    comp = _comp()
    if comp is None:
        return False
    with _lock:
        items = [dict(it) for it in _items.values()]
    if not items:
        comp.clear_ink()
        return True
    comp.draw_ink(items, origin_from_avatar=False)
    return True


def add(text: str, rect: tuple | None = None, color: str = "", size: str = "", nid: str = "") -> str:
    """New note, or change note `nid` (text, colour, size, place). `rect` = what it's about:
    the note goes just under it; without one a new note goes near the top middle of the screen."""
    with _lock:
        it = _items.get(nid) if nid else None
        if it is None:
            nid = nid or f"n{next(_ids)}"
            it = {"kind": "text", "label": text or "", "color": _color(color) or "#ff6a1f",
                  "size": _size(size, 28), "auto": rect is None}
            if rect is None:
                l, t, _, _ = _default_rect(it["label"], it["size"])
            else:
                l, t = int(rect[0]), int(rect[3]) + 8
            _items[nid] = it
        else:
            if text:
                it["label"] = text
            if color:
                it["color"] = _color(color) or it["color"]
            it["size"] = _size(size, it["size"])
            l, t = (int(rect[0]), int(rect[3]) + 8) if rect is not None else it["rect"][:2]
        it["rect"] = (l, t, l + _text_w(it["label"], it["size"]), t + _text_h(it["label"], it["size"]))
    ok = redraw()
    return f"note {nid} is on screen" if ok else f"note {nid} saved, but the screen layer isn't running"


def circle(rect: tuple, label: str = "") -> str:
    with _lock:
        nid = f"c{next(_ids)}"
        _items[nid] = {"kind": "circle", "rect": tuple(int(v) for v in rect), "label": label[:60]}
    redraw()
    return f"circled ({nid})"


def clear(which: str = "all") -> None:
    with _lock:
        if not which or which == "all":
            _items.clear()
        else:
            for k in [k for k in _items if k == which]:
                _items.pop(k, None)
    redraw()


def listing() -> str:
    with _lock:
        return "; ".join(f"{k}: {it['kind']} '{str(it.get('label', ''))[:40]}'" for k, it in _items.items()) or "(none)"
