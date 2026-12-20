"""
One-call accessibility snapshots.

The old snapshot walked the window's element tree child by child — hundreds of
cross-process calls, 0.3–1.6 s per look. Here one UI Automation FindAll call
with a cache request brings every interactive element and its name, type,
position and supported actions back at once.

  snapshot(hwnd, max_elements) → list of dicts in the same shape the desktop
  sessions already use: {"ctrl", "role", "name", "x", "y", "actions", "extra"}

Returns None when the fast path isn't available (old Windows, no UIA), so the
caller falls back to the tree walk.
"""

from __future__ import annotations

import sys
import threading

from utils.logger import get_logger

log = get_logger(__name__)

# UIA property ids
P_NAME, P_TYPE, P_RECT, P_OFFSCREEN, P_ENABLED, P_PASSWORD = 30005, 30003, 30001, 30022, 30010, 30019
P_INVOKE, P_TOGGLE, P_SELITEM, P_EXPAND, P_VALUE, P_SCROLLITEM = 30031, 30041, 30036, 30028, 30043, 30035
P_VALUE_VALUE, P_TOGGLE_STATE = 30045, 30086
PROPS = (P_NAME, P_TYPE, P_RECT, P_OFFSCREEN, P_ENABLED, P_PASSWORD, P_INVOKE, P_TOGGLE, P_SELITEM,
         P_EXPAND, P_VALUE, P_SCROLLITEM, P_VALUE_VALUE, P_TOGGLE_STATE)

TYPES = {50000: "Button", 50011: "MenuItem", 50007: "ListItem", 50019: "TabItem", 50004: "Edit",
         50002: "CheckBox", 50013: "RadioButton", 50003: "ComboBox", 50005: "Hyperlink", 50024: "TreeItem",
         50031: "SplitButton", 50009: "Menu", 50030: "Document", 50015: "Slider", 50029: "DataItem",
         50016: "Spinner"}
ALWAYS_KEEP = {"Edit", "Document", "ComboBox"}      # kept even without a name

_local = threading.local()


def _client():
    """Per-thread IUIAutomation + the prepared condition and cache request."""
    st = getattr(_local, "st", None)
    if st is not None:
        return st
    if sys.platform != "win32":
        return None
    try:
        import inspect

        import uiautomation as uia
        m = inspect.getmodule(uia.Control)
        ia = m._AutomationClient.instance().IUIAutomation
        cond = None
        for t in TYPES:
            c = ia.CreatePropertyCondition(P_TYPE, t)
            cond = c if cond is None else ia.CreateOrCondition(cond, c)
        cache = ia.CreateCacheRequest()
        for p in PROPS:
            cache.AddProperty(p)
        st = {"ia": ia, "cond": cond, "cache": cache, "uia": uia}
    except Exception as e:
        log.info("[LIVE] fast UIA unavailable: %s", e)
        st = None
    _local.st = st
    return st


def _cached(el, pid, default=None):
    try:
        v = el.GetCachedPropertyValue(pid)
        return default if v is None else v
    except Exception:
        return default


def snapshot(hwnd: int, clip: tuple, max_elements: int = 120) -> list[dict] | None:
    st = _client()
    if st is None:
        return None
    ia, uia = st["ia"], st["uia"]
    try:
        root = ia.ElementFromHandle(hwnd)
        arr = root.FindAllBuildCache(4, st["cond"], st["cache"])          # 4 = TreeScope_Descendants
    except Exception as e:
        log.debug("[LIVE] FindAllBuildCache failed: %s", e)
        return None
    wl, wt, wr, wb = clip
    out: list[dict] = []
    try:
        n = arr.Length
    except Exception:
        return None
    for i in range(n):
        if len(out) >= max_elements:
            break
        try:
            el = arr.GetElement(i)
            if _cached(el, P_OFFSCREEN, False):
                continue
            role = TYPES.get(int(_cached(el, P_TYPE, 0) or 0))
            if not role:
                continue
            r = _cached(el, P_RECT)
            if not r or len(r) < 4:
                continue
            l, t, w, h = (int(v) for v in r[:4])
            if w <= 1 or h <= 1 or l + w <= wl or l >= wr or t + h <= wt or t >= wb:
                continue
            name = str(_cached(el, P_NAME, "") or "").strip().replace("\n", " ")[:60]
            if not name and role not in ALWAYS_KEEP:
                continue
            acts = [a for a, p in (("invoke", P_INVOKE), ("toggle", P_TOGGLE), ("select", P_SELITEM),
                                   ("expand", P_EXPAND), ("value", P_VALUE), ("scroll_into_view", P_SCROLLITEM))
                    if _cached(el, p, False)]
            extra = ""
            if "value" in acts:
                v = str(_cached(el, P_VALUE_VALUE, "") or "")
                if v and not _cached(el, P_PASSWORD, False):
                    extra = f" value='{v[:40]}'"
            if "toggle" in acts:
                extra += " [on]" if _cached(el, P_TOGGLE_STATE, 0) == 1 else " [off]"
            if not _cached(el, P_ENABLED, True):
                extra += " (disabled)"
            password = bool(_cached(el, P_PASSWORD, False))
            if password:
                extra += " (password field — the user types this, never you)"
            out.append({"el": el, "role": role, "name": name, "x": l + w // 2, "y": t + h // 2,
                        "rect": (l, t, l + w, t + h), "actions": acts, "extra": extra, "password": password})
        except Exception:
            continue
    # the sessions' headless actions use uiautomation Controls: wrap lazily
    for d in out:
        d["ctrl"] = _LazyCtrl(uia, d.pop("el"))
    return out


class _LazyCtrl:
    """Turns the raw element into a uiautomation Control only when an action
    needs it (most elements are never touched)."""

    __slots__ = ("_uia", "_el", "_ctrl")

    def __init__(self, uia, el):
        self._uia, self._el, self._ctrl = uia, el, None

    def _get(self):
        if self._ctrl is None:
            self._ctrl = self._uia.Control.CreateControlFromElement(self._el)
        return self._ctrl

    def __getattr__(self, item):
        return getattr(self._get(), item)
