"""
CantoWork Desktop Control - the macOS half.

core/desktop_control.py drives Windows through UI Automation. On a Mac the
same ideas run on Apple's own APIs:

    windows      Quartz CGWindowList  (window number = the "hwnd" agents see)
    pictures     CGWindowListCreateImage, falling back to a screen grab
    elements     the Accessibility API (AXUIElement): buttons, fields, menus...
    headless     AXPress / AXConfirm / setting AXValue - no real mouse needed
    front        NSRunningApplication.activate + AXRaise

macOS asks the person once for two permissions, in System Settings >
Privacy & Security: Accessibility (to read and press controls) and Screen
Recording (to see other apps' windows). Without them the agent still works
from whole-screen pictures and real clicks, and says what is missing.
"""

from __future__ import annotations

import os
import time

from utils.logger import get_logger

log = get_logger(__name__)

try:
    import Quartz  # pyobjc-framework-Quartz
    QUARTZ = True
except Exception:  # pragma: no cover
    Quartz = None
    QUARTZ = False

try:
    import ApplicationServices as AS  # pyobjc-framework-ApplicationServices
    AX = True
except Exception:  # pragma: no cover
    AS = None
    AX = False

try:
    from AppKit import NSRunningApplication, NSApplicationActivateIgnoringOtherApps
except Exception:  # pragma: no cover
    NSRunningApplication = None
    NSApplicationActivateIgnoringOtherApps = 2

_SKIP_OWNERS = {"Window Server", "Dock", "SystemUIServer", "Control Center", "Notification Center",
                "Spotlight", "WindowManager", "Wallpaper", "TextInputMenuAgent", "loginwindow"}

INTERACTIVE_ROLES = {
    "AXButton", "AXMenuItem", "AXMenuBarItem", "AXMenuButton", "AXPopUpButton", "AXCheckBox",
    "AXRadioButton", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXLink",
    "AXTab", "AXRow", "AXCell", "AXSlider", "AXIncrementor", "AXDisclosureTriangle",
    "AXOutlineRow", "AXSwitch", "AXSegmentedControl", "AXWebArea",
}
VALUE_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}
_ROLE_NAMES = {"AXTextField": "Edit", "AXTextArea": "Edit", "AXSearchField": "Edit", "AXComboBox": "ComboBox",
               "AXCheckBox": "CheckBox", "AXRadioButton": "RadioButton", "AXPopUpButton": "ComboBox",
               "AXMenuButton": "MenuButton", "AXMenuItem": "MenuItem", "AXLink": "Hyperlink",
               "AXRow": "ListItem", "AXOutlineRow": "TreeItem", "AXCell": "DataItem", "AXTab": "TabItem",
               "AXWebArea": "Document", "AXSwitch": "CheckBox"}


# ── permissions ──────────────────────────────────────────────────────────
def accessibility_ok(prompt: bool = False) -> bool:
    if not AX:
        return False
    try:
        if prompt:
            opts = {AS.kAXTrustedCheckOptionPrompt: True}
            return bool(AS.AXIsProcessTrustedWithOptions(opts))
        return bool(AS.AXIsProcessTrusted())
    except Exception:
        return False


def permission_hint() -> str:
    missing = []
    if not accessibility_ok():
        missing.append("Accessibility")
    if QUARTZ:
        try:
            if hasattr(Quartz, "CGPreflightScreenCaptureAccess") and not Quartz.CGPreflightScreenCaptureAccess():
                missing.append("Screen Recording")
        except Exception:
            pass
    if not missing:
        return ""
    return ("macOS hasn't given CantoWork " + " and ".join(missing) + " access yet. Turn it on in "
            "System Settings > Privacy & Security, then try again.")


def request_permissions() -> None:
    """Show macOS's own prompts once (safe to call repeatedly)."""
    accessibility_ok(prompt=True)
    try:
        if QUARTZ and hasattr(Quartz, "CGRequestScreenCaptureAccess"):
            Quartz.CGRequestScreenCaptureAccess()
    except Exception:
        pass


# ── windows ──────────────────────────────────────────────────────────────
def _window_infos(on_screen_only: bool = True) -> list:
    if not QUARTZ:
        return []
    opts = (Quartz.kCGWindowListOptionOnScreenOnly if on_screen_only else Quartz.kCGWindowListOptionAll) \
        | Quartz.kCGWindowListExcludeDesktopElements
    return list(Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or [])


def _info(wid: int):
    for w in _window_infos(on_screen_only=False):
        if int(w.get("kCGWindowNumber", 0)) == int(wid):
            return w
    return None


def _bounds(info) -> tuple[int, int, int, int]:
    b = info.get("kCGWindowBounds") or {}
    x, y, w, h = int(b.get("X", 0)), int(b.get("Y", 0)), int(b.get("Width", 0)), int(b.get("Height", 0))
    return x, y, x + w, y + h


def window_title(wid: int) -> str:
    info = _info(wid)
    if not info:
        return ""
    title = str(info.get("kCGWindowName") or "").strip()
    owner = str(info.get("kCGWindowOwnerName") or "")
    if not title:
        # Without Screen Recording access macOS hides window names; the AX title still works.
        title = _ax_title_for(info) or owner
    elif owner and owner not in title:
        title = f"{title} - {owner}"
    return title


def window_rect(wid: int) -> tuple[int, int, int, int]:
    info = _info(wid)
    return _bounds(info) if info else (0, 0, 0, 0)


def is_window(wid: int) -> bool:
    return bool(wid) and _info(wid) is not None


def is_minimized(wid: int) -> bool:
    info = _info(wid)
    return bool(info) and not info.get("kCGWindowIsOnscreen", False)


def list_top_windows() -> list[dict]:
    """Normal app windows, front-most first (CGWindowList is already ordered)."""
    out = []
    own = os.getpid()
    for w in _window_infos(on_screen_only=True):
        try:
            if int(w.get("kCGWindowLayer", 0)) != 0:
                continue
            pid = int(w.get("kCGWindowOwnerPID", 0))
            owner = str(w.get("kCGWindowOwnerName") or "")
            if pid == own or owner in _SKIP_OWNERS:
                continue
            l, t, r, b = _bounds(w)
            if r - l < 80 or b - t < 60:
                continue
            wid = int(w["kCGWindowNumber"])
            title = str(w.get("kCGWindowName") or "").strip() or _ax_title_for(w) or owner
            if owner and owner not in title:
                title = f"{title} - {owner}"
            out.append({"hwnd": wid, "title": title[:90], "pid": pid, "minimized": False})
        except Exception:
            continue
    return out


def process_name(pid: int) -> str:
    try:
        import psutil
        return psutil.Process(int(pid)).name().lower()
    except Exception:
        return ""


def bring_to_front(wid: int) -> bool:
    info = _info(wid)
    if not info:
        return False
    pid = int(info.get("kCGWindowOwnerPID", 0))
    try:
        if NSRunningApplication is not None:
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            if app is not None:
                app.unhide()
                app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps)
    except Exception as e:
        log.debug("activate failed: %s", e)
    axw = ax_window(wid)
    if axw is not None:
        _ax_set(axw, "AXMinimized", False)
        try:
            AS.AXUIElementPerformAction(axw, "AXRaise")
        except Exception:
            pass
    time.sleep(0.15)
    return True


def restore_quietly(wid: int) -> None:
    axw = ax_window(wid)
    if axw is not None and _ax(axw, "AXMinimized"):
        _ax_set(axw, "AXMinimized", False)


def capture_window(wid: int):
    """Picture of one window even when others cover it."""
    from PIL import Image, ImageGrab
    if QUARTZ:
        try:
            ref = Quartz.CGWindowListCreateImage(
                Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, int(wid),
                Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
            if ref is not None:
                w, h = Quartz.CGImageGetWidth(ref), Quartz.CGImageGetHeight(ref)
                if w > 1 and h > 1:
                    bpr = Quartz.CGImageGetBytesPerRow(ref)
                    data = Quartz.CGDataProviderCopyData(Quartz.CGImageGetDataProvider(ref))
                    img = Image.frombuffer("RGBA", (w, h), bytes(data), "raw", "BGRA", bpr, 1)
                    return img.convert("RGB")
        except Exception as e:
            log.debug("window capture failed, using a screen grab: %s", e)
    l, t, r, b = window_rect(wid)
    full = ImageGrab.grab()
    # ImageGrab on a Retina Mac returns physical pixels; window bounds are points.
    sx = full.width / max(1, _screen_points()[0])
    return full.crop((int(l * sx), int(t * sx), int(r * sx), int(b * sx))).resize((max(r - l, 1), max(b - t, 1)))


def _screen_points() -> tuple[int, int]:
    try:
        import pyautogui
        return pyautogui.size()
    except Exception:
        return 1440, 900


# ── accessibility ────────────────────────────────────────────────────────
def _ax(el, attr):
    if not AX or el is None:
        return None
    try:
        err, val = AS.AXUIElementCopyAttributeValue(el, attr, None)
        return val if err == 0 else None
    except Exception:
        return None


def _ax_set(el, attr, value) -> bool:
    try:
        return AS.AXUIElementSetAttributeValue(el, attr, value) == 0
    except Exception:
        return False


def _ax_actions(el) -> list[str]:
    try:
        err, names = AS.AXUIElementCopyActionNames(el, None)
        return list(names or []) if err == 0 else []
    except Exception:
        return []


def _ax_settable(el, attr) -> bool:
    try:
        err, ok = AS.AXUIElementIsAttributeSettable(el, attr, None)
        return err == 0 and bool(ok)
    except Exception:
        return False


def _point(v):
    try:
        ok, p = AS.AXValueGetValue(v, AS.kAXValueCGPointType, None)
        return (p.x, p.y) if ok else None
    except Exception:
        return None


def _size(v):
    try:
        ok, s = AS.AXValueGetValue(v, AS.kAXValueCGSizeType, None)
        return (s.width, s.height) if ok else None
    except Exception:
        return None


def _frame(el):
    p, s = _point(_ax(el, "AXPosition")), _size(_ax(el, "AXSize"))
    if not p or not s:
        return None
    return int(p[0]), int(p[1]), int(p[0] + s[0]), int(p[1] + s[1])


def _ax_title_for(info) -> str:
    axw = _match_ax_window(info)
    return str(_ax(axw, "AXTitle") or "") if axw is not None else ""


def _match_ax_window(info):
    if not AX or not info:
        return None
    pid = int(info.get("kCGWindowOwnerPID", 0))
    app = AS.AXUIElementCreateApplication(pid)
    wins = _ax(app, "AXWindows") or []
    want = _bounds(info)
    name = str(info.get("kCGWindowName") or "")
    best, best_d = None, 10 ** 9
    for w in wins:
        fr = _frame(w)
        if not fr:
            continue
        d = sum(abs(a - b) for a, b in zip(fr, want))
        if name and str(_ax(w, "AXTitle") or "") == name:
            d -= 50
        if d < best_d:
            best, best_d = w, d
    return best if best_d < 120 else (wins[0] if len(wins) == 1 else None)


def ax_window(wid: int):
    return _match_ax_window(_info(wid))


def _label(el) -> str:
    for attr in ("AXTitle", "AXDescription", "AXLabel", "AXHelp", "AXPlaceholderValue"):
        v = _ax(el, attr)
        if v:
            return " ".join(str(v).split())[:60]
    v = _ax(el, "AXValue")
    if isinstance(v, str) and v.strip():
        return " ".join(v.split())[:60]
    return ""


def _acts(el, role: str) -> list[str]:
    names = _ax_actions(el)
    acts = []
    if "AXPress" in names or "AXConfirm" in names:
        acts.append("invoke")
    if role in ("AXCheckBox", "AXSwitch", "AXRadioButton"):
        acts.append("toggle")
    if role in ("AXRow", "AXOutlineRow", "AXTab", "AXCell"):
        acts.append("select")
    if "AXShowMenu" in names or role in ("AXPopUpButton", "AXMenuButton", "AXDisclosureTriangle"):
        acts.append("expand")
    if role in VALUE_ROLES and _ax_settable(el, "AXValue"):
        acts.append("value")
    if "AXScrollToVisible" in names:
        acts.append("scroll_into_view")
    return acts


def snapshot(session, max_elements: int = 90) -> str:
    """Fill session.elements with this window's controls; return the ref list."""
    wid = session.hwnd
    axw = ax_window(wid)
    if axw is None:
        hint = permission_hint()
        return f"Window: {window_title(wid)[:80]} (hwnd {wid})\n(" + (hint or "no accessible elements") + ")"
    wl, wt_, wr, wb = window_rect(wid)
    lines: list[str] = []

    def walk(el, depth):
        if len(session.elements) >= max_elements or depth > 16:
            return
        for child in (_ax(el, "AXChildren") or []):
            if len(session.elements) >= max_elements:
                return
            try:
                role = str(_ax(child, "AXRole") or "")
                if role in INTERACTIVE_ROLES:
                    fr = _frame(child)
                    if fr and fr[2] - fr[0] > 1 and fr[3] - fr[1] > 1 and fr[2] > wl and fr[0] < wr \
                            and fr[3] > wt_ and fr[1] < wb:
                        name = _label(child)
                        if name or role in VALUE_ROLES or role == "AXWebArea":
                            eid = f"e{len(session.elements) + 1}"
                            acts = _acts(child, role)
                            extra = ""
                            val = _ax(child, "AXValue")
                            if "value" in acts and isinstance(val, str) and val:
                                extra = f" value='{val[:40]}'"
                            if "toggle" in acts and val is not None and not isinstance(val, str):
                                extra += " [on]" if int(val) else " [off]"
                            if _ax(child, "AXEnabled") is False:
                                extra += " (disabled)"
                            nice = _ROLE_NAMES.get(role, role[2:] if role.startswith("AX") else role)
                            session.elements[eid] = {
                                "ctrl": child, "role": nice, "ax_role": role, "name": name,
                                "x": (fr[0] + fr[2]) // 2, "y": (fr[1] + fr[3]) // 2, "actions": acts,
                            }
                            lines.append(f"@{session.snap_id}:{eid} {nice} '{name}'{extra} "
                                         f"{{{','.join(acts) or 'click'}}}")
                if role != "AXWebArea" or depth < 6:
                    walk(child, depth + 1)
            except Exception:
                continue

    walk(axw, 0)
    return f"Window: {window_title(wid)[:80]} (hwnd {wid})\n" + ("\n".join(lines) or "(no accessible elements)")


def refresh(el: dict) -> None:
    """Raise STALE_REF-style ValueError if the element moved on; else update x/y."""
    fr = _frame(el["ctrl"])
    if not fr or (fr[2] - fr[0] <= 1 and fr[3] - fr[1] <= 1):
        raise ValueError("gone")
    if _label(el["ctrl"]) != el["name"] and el.get("ax_role") not in VALUE_ROLES:
        raise ValueError("changed")
    el["x"], el["y"] = (fr[0] + fr[2]) // 2, (fr[1] + fr[3]) // 2


def headless(el: dict, action: str, text: str = "") -> bool:
    ctrl, acts = el["ctrl"], el["actions"]
    try:
        if "scroll_into_view" in acts and action in ("click", "set_value", "toggle", "select"):
            AS.AXUIElementPerformAction(ctrl, "AXScrollToVisible")
        if action in ("click", "toggle", "select"):
            if action == "select" and _ax_settable(ctrl, "AXSelected"):
                return _ax_set(ctrl, "AXSelected", True)
            for name in ("AXPress", "AXConfirm", "AXPick"):
                if name in _ax_actions(ctrl):
                    return AS.AXUIElementPerformAction(ctrl, name) == 0
            return False
        if action in ("check", "uncheck"):
            val = _ax(ctrl, "AXValue")
            want = 1 if action == "check" else 0
            if val is not None and int(val) == want:
                return True
            return headless(el, "click")
        if action in ("expand", "collapse"):
            if _ax_settable(ctrl, "AXExpanded"):
                return _ax_set(ctrl, "AXExpanded", action == "expand")
            if "AXShowMenu" in _ax_actions(ctrl) and action == "expand":
                return AS.AXUIElementPerformAction(ctrl, "AXShowMenu") == 0
            return headless(el, "click") if action == "expand" else False
        if action in ("set_value", "append_value"):
            if "value" not in acts:
                return False
            cur = _ax(ctrl, "AXValue") if action == "append_value" else ""
            ok = _ax_set(ctrl, "AXValue", (cur if isinstance(cur, str) else "") + text)
            if ok:
                _ax_set(ctrl, "AXFocused", True)
            return ok
        if action == "scroll_into_view":
            return AS.AXUIElementPerformAction(ctrl, "AXScrollToVisible") == 0
    except Exception as e:
        log.debug("AX %s failed on %s: %s", action, el.get("name"), e)
    return False


def launch(name: str) -> bool:
    """Open an app by name the Mac way (no Start menu to type into)."""
    import subprocess
    r = subprocess.run(["/usr/bin/open", "-a", name], capture_output=True, text=True)
    return r.returncode == 0
