"""
What's on screen, captured only when the user asks.

  capture()  →  ScreenContext
      image      the monitor under the cursor (physical pixels, PIL RGB)
      origin     that monitor's top-left on the virtual desktop
      window     the app in front: title, process, hwnd, rect
      elements   accessibility elements of that app (+ the taskbar) with
                 exact rectangles — what makes pointing exact
      words      Windows OCR lines (offline) — for apps with a thin
                 accessibility tree (video editors, games, canvases)

Password fields are blurred in the image before anything leaves the PC, and
our own windows (pet, orb, cards) are excluded from captures at the window
level, so the model never sees them.
"""

from __future__ import annotations

import asyncio
import base64
import ctypes
import io
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ctypes import wintypes
from dataclasses import dataclass, field

from utils.logger import get_logger

log = get_logger(__name__)

# UIA control type ids worth pointing at
CT = {50000: "Button", 50002: "CheckBox", 50003: "ComboBox", 50004: "Edit", 50005: "Link", 50006: "Image",
      50007: "ListItem", 50011: "MenuItem", 50013: "RadioButton", 50015: "Slider", 50016: "Spinner",
      50019: "Tab", 50020: "Text", 50024: "TreeItem", 50029: "DataItem", 50030: "Document",
      50031: "SplitButton", 50035: "HeaderItem", 50009: "Menu", 50010: "MenuBar", 50021: "ToolBar",
      50018: "TabList", 50026: "Group", 50025: "Custom"}
POINTABLE = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50015, 50016, 50019, 50024, 50029,
             50031, 50035}
NAMED_ONLY = {50006, 50020, 50026, 50025}           # kept only when they have a name

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pet-screen")
_outer = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pet-capture")


@dataclass
class Element:
    id: int
    role: str
    name: str
    rect: tuple            # screen px: left, top, right, bottom
    source: str = "uia"    # uia | ocr
    password: bool = False
    window: str = ""

    def center(self):
        l, t, r, b = self.rect
        return (l + r) // 2, (t + b) // 2


@dataclass
class ScreenContext:
    image: object = None
    origin: tuple = (0, 0)
    size: tuple = (0, 0)
    window: dict = field(default_factory=dict)
    elements: list = field(default_factory=list)
    taken: float = 0.0

    # ── for the model ──────────────────────────────────────────────────
    def jpeg(self, max_side: int = 1600, quality: int = 72) -> tuple[bytes, float]:
        """JPEG of the capture, longest side ≤ max_side. Returns (bytes, scale) where
        image px = screen px offset / scale."""
        img = self.image
        s = min(1.0, max_side / max(img.width, img.height))
        if s < 1.0:
            img = img.resize((int(img.width * s), int(img.height * s)))
        b = io.BytesIO()
        img.save(b, "JPEG", quality=quality)
        return b.getvalue(), s

    def data_url(self, max_side: int = 1600) -> tuple[str, float]:
        raw, s = self.jpeg(max_side)
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode(), s

    def norm(self, x: int, y: int) -> tuple[int, int]:
        """Screen px → 0..1000 over the captured monitor."""
        ox, oy = self.origin
        w, h = self.size
        return int((x - ox) * 1000 / max(w, 1)), int((y - oy) * 1000 / max(h, 1))

    def denorm(self, nx: float, ny: float) -> tuple[int, int]:
        ox, oy = self.origin
        w, h = self.size
        return int(ox + nx * w / 1000), int(oy + ny * h / 1000)

    def listing(self, limit: int = 220) -> str:
        """Elements as text the model can pick from (boxes in 0..1000 of the screenshot)."""
        lines = []
        for e in self.elements[:limit]:
            l, t = self.norm(e.rect[0], e.rect[1])
            r, b = self.norm(e.rect[2], e.rect[3])
            name = e.name.replace("\n", " ")[:70]
            lines.append(f"[{e.id}] {e.role} \"{name}\" box=[{t},{l},{b},{r}]")
        return "\n".join(lines) or "(none)"

    def by_id(self, i) -> Element | None:
        try:
            i = int(i)
        except (TypeError, ValueError):
            return None
        return next((e for e in self.elements if e.id == i), None)


# ── win32 ────────────────────────────────────────────────────────────────
if sys.platform == "win32":
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.c_void_p]
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.GetCursorPos.argtypes = [ctypes.c_void_p]
    _u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    _u32.FindWindowW.restype = wintypes.HWND
    _u32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _u32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _u32.GetAncestor.restype = wintypes.HWND
    _u32.WindowFromPoint.argtypes = [wintypes.POINT]
    _u32.WindowFromPoint.restype = wintypes.HWND


def _own_windows() -> list[int]:
    if sys.platform != "win32":
        return []
    out = []
    for t in OWN_TITLES:
        h = _u32.FindWindowW(None, t)
        if h:
            out.append(h)
    return out


class hidden_from_capture:
    """While inside, our own windows (pet, orb, cards, ink) are left out of screen
    captures — only for the moment of the pet's own screenshot, so the user can
    still screenshot their pet."""

    def __enter__(self):
        self.hwnds = _own_windows()
        for h in self.hwnds:
            try:
                _u32.SetWindowDisplayAffinity(h, 0x11)      # WDA_EXCLUDEFROMCAPTURE (Windows 10 2004+)
            except Exception:
                pass
        if self.hwnds:
            time.sleep(0.03)                                # let DWM drop them from the next frame
        return self

    def __exit__(self, *a):
        for h in self.hwnds:
            try:
                _u32.SetWindowDisplayAffinity(h, 0)
            except Exception:
                pass


def cursor_pos() -> tuple[int, int]:
    if sys.platform != "win32":
        return 0, 0
    p = wintypes.POINT()
    _u32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _title(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(300)
    _u32.GetWindowTextW(hwnd, buf, 300)
    return buf.value


def _rect(hwnd) -> tuple:
    r = wintypes.RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


OWN_TITLES = ("CantoWork Pet", "CantoWork Pet Character", "CantoWork Companion", "CantoWork Orb",
              "CantoWork Ink")       # the whiteboard stays visible: follow-up questions are about it
_last_app: dict = {}


def _app_behind(hwnd) -> int:
    """The first real app window under `hwnd` in z-order: visible, not minimised,
    not one of ours, not a tool window or a cloaked (other virtual desktop) one."""
    try:
        GW_HWNDNEXT, GWL_EXSTYLE, WS_EX_TOOLWINDOW = 2, -20, 0x80
        _u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
        _u32.GetWindow.restype = wintypes.HWND
        _u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        dwm = ctypes.WinDLL("dwmapi")
        h = _u32.GetWindow(hwnd, GW_HWNDNEXT) if hwnd else _u32.GetTopWindow(None)
        for _ in range(400):
            if not h:
                break
            if _u32.IsWindowVisible(h) and not _u32.IsIconic(h):
                t = _title(h)
                ex = _u32.GetWindowLongW(h, GWL_EXSTYLE)
                cloaked = ctypes.c_int(0)
                dwm.DwmGetWindowAttribute(wintypes.HWND(h), 14, ctypes.byref(cloaked), 4)
                l, tp, r, b = _rect(h)
                if (t and t not in OWN_TITLES and not ex & WS_EX_TOOLWINDOW and not cloaked.value
                        and r - l > 200 and b - tp > 150 and t not in ("Program Manager",)):
                    return int(h)
            h = _u32.GetWindow(h, GW_HWNDNEXT)
    except Exception as e:
        log.info("[PET] window walk failed: %s", str(e)[:120])
    return 0


def foreground() -> dict:
    """The app in front — skipping our own windows (pet, card, orb): when one of
    them has focus (the user typed into the pet), the app right behind it."""
    global _last_app
    if sys.platform != "win32":
        return {}
    hwnd = _u32.GetForegroundWindow()
    title = _title(hwnd) if hwnd else ""
    if not hwnd or title in OWN_TITLES:
        behind = _app_behind(hwnd)
        if not behind:
            return dict(_last_app)
        hwnd, title = behind, _title(behind)
    pid = wintypes.DWORD()
    _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        from core.desktop_control import process_name
        proc = process_name(pid.value)
    except Exception:
        proc = ""
    _last_app = {"hwnd": int(hwnd), "title": title, "process": proc, "rect": _rect(hwnd), "pid": pid.value}
    return dict(_last_app)


def _monitor_at(x: int, y: int):
    import mss
    with mss.MSS() as s:
        mons = s.monitors[1:]
    for m in mons:
        if m["left"] <= x < m["left"] + m["width"] and m["top"] <= y < m["top"] + m["height"]:
            return m
    return mons[0] if mons else {"left": 0, "top": 0, "width": 1920, "height": 1080}


def grab(mon: dict):
    import mss
    from PIL import Image
    with mss.MSS() as s:
        g = s.grab(mon)
    return Image.frombytes("RGB", g.size, g.bgra, "raw", "BGRX")


def grab_rect(l: int, t: int, r: int, b: int):
    return grab({"left": int(l), "top": int(t), "width": max(1, int(r - l)), "height": max(1, int(b - t))})


# ── accessibility elements ───────────────────────────────────────────────
_uia_local = threading.local()


def _uia():
    """IUIAutomation for this thread (COM is initialised per thread)."""
    iua = getattr(_uia_local, "iua", None)
    if iua is None:
        import uiautomation as auto
        _uia_local.init = auto.UIAutomationInitializerInThread(debug=False)
        from uiautomation import uiautomation as _ua
        iua = _ua._AutomationClient.instance().IUIAutomation
        cr = iua.CreateCacheRequest()
        for pid in (30005, 30003, 30001, 30022, 30019, 30010):   # Name, ControlType, Rect, IsOffscreen, IsPassword, IsEnabled
            cr.AddProperty(pid)
        _uia_local.iua, _uia_local.cr = iua, cr
    return iua, _uia_local.cr


def uia_elements(hwnd: int, clip: tuple, label: str = "", limit: int = 400) -> list[dict]:
    """Named, on-screen, pointable elements of one window (one cross-process call)."""
    out: list[dict] = []
    if sys.platform != "win32" or not hwnd:
        return out
    try:
        iua, cr = _uia()
        arr = None
        for attempt in range(2):          # Chromium sometimes refuses the first walk while busy
            try:
                root = iua.ElementFromHandle(hwnd)
                arr = root.FindAllBuildCache(4, iua.ControlViewCondition, cr)   # TreeScope_Descendants
                break
            except Exception:
                if attempt:
                    raise
                time.sleep(0.08)
        n = arr.Length
        cl, ct, cr_, cb = clip
        for i in range(min(n, 4000)):
            e = arr.GetElement(i)
            try:
                typ = e.CachedControlType
                if typ not in POINTABLE and typ not in NAMED_ONLY:
                    continue
                if e.CachedIsOffscreen:
                    continue
                r = e.CachedBoundingRectangle
                l, t, rr, b = r.left, r.top, r.right, r.bottom
                if rr - l < 3 or b - t < 3 or rr <= cl or l >= cr_ or b <= ct or t >= cb:
                    continue
                name = (e.CachedName or "").strip()
                pw = bool(e.CachedIsPassword)
                if not name and typ != 50004:
                    continue
                if typ in NAMED_ONLY and (not name or (b - t) > 400 or (rr - l) > 1400):
                    continue
                out.append({"role": CT.get(typ, "Item"), "name": name, "rect": (l, t, rr, b), "password": pw,
                            "window": label})
                if len(out) >= limit:
                    break
            except Exception:
                continue
    except Exception as e:
        log.info("[PET] accessibility read failed: %s", str(e)[:160])
    return out


BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "comet", "dia")
_ADDRESS_NAMES = ("address and search bar", "search or enter address", "search with google or enter address",
                  "address field", "enter address", "address bar", "search or type a url")


def is_browser(proc: str) -> bool:
    p = (proc or "").lower().removesuffix(".exe")
    return any(p == b or p.startswith(b) for b in BROWSERS)


def browser_url(hwnd: int) -> str:
    """The web address shown in a browser window's address bar (accessibility read, local)."""
    if sys.platform != "win32" or not hwnd:
        return ""
    try:
        iua, _ = _uia()
        root = iua.ElementFromHandle(hwnd)
        cond = iua.CreatePropertyCondition(30003, 50004)          # ControlType = Edit
        arr = root.FindAll(4, cond)
        best = ""
        for i in range(min(arr.Length, 40)):
            e = arr.GetElement(i)
            name = (e.CurrentName or "").strip().lower()
            try:
                vp = e.GetCurrentPattern(10002)                     # ValuePattern
                from uiautomation import uiautomation as _ua
                val = vp.QueryInterface(_ua._AutomationClient.instance().UIAutomationCore.IUIAutomationValuePattern).CurrentValue
            except Exception:
                val = ""
            val = (val or "").strip()
            if not val:
                continue
            if any(n in name for n in _ADDRESS_NAMES):
                return val
            if not best and ("." in val and " " not in val and len(val) < 400):
                best = val
        return best
    except Exception as e:
        log.info("[PET] address bar read failed: %s", str(e)[:160])
        return ""


# ── OCR ──────────────────────────────────────────────────────────────────
async def _ocr_async(img) -> list[dict]:
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter
    scale = 1.0
    if max(img.size) > 9000:
        scale = 9000 / max(img.size)
        img = img.resize((int(img.width * scale), int(img.height * scale)))
    r, g, b = img.split()[:3]
    from PIL import Image
    alpha = Image.new("L", img.size, 255)
    raw = Image.merge("RGBA", (b, g, r, alpha)).tobytes()
    dw = DataWriter()
    dw.write_bytes(raw)
    sb = SoftwareBitmap.create_copy_from_buffer(dw.detach_buffer(), BitmapPixelFormat.BGRA8, img.width, img.height)
    eng = OcrEngine.try_create_from_user_profile_languages()
    if eng is None:
        return []
    res = await eng.recognize_async(sb)
    out = []
    for ln in res.lines:
        words = [(w.text, w.bounding_rect) for w in ln.words]
        if not words:
            continue
        # OCR joins a menu bar or a row of buttons into one line ("File Edit View"):
        # split wherever the gap between two words is much wider than a space
        groups, cur = [], [words[0]]
        for prev, w in zip(words, words[1:]):
            gap = w[1].x - (prev[1].x + prev[1].width)
            h = max(prev[1].height, w[1].height, 1)
            if gap > 1.1 * h:
                groups.append(cur)
                cur = []
            cur.append(w)
        groups.append(cur)
        for g in groups:
            rs = [r for _, r in g]
            l = min(r.x for r in rs) / scale
            t = min(r.y for r in rs) / scale
            rr = max(r.x + r.width for r in rs) / scale
            b = max(r.y + r.height for r in rs) / scale
            out.append({"text": " ".join(tx for tx, _ in g), "rect": (int(l), int(t), int(rr), int(b))})
    return out


def ocr(img) -> list[dict]:
    """OCR lines with rects in image px (Windows' built-in engine, offline)."""
    if sys.platform != "win32":
        return []
    try:
        return asyncio.run(_ocr_async(img))
    except Exception as e:
        log.info("[PET] OCR failed: %s", str(e)[:160])
        return []


def _overlap(a, b) -> float:
    l, t = max(a[0], b[0]), max(a[1], b[1])
    r, bb = min(a[2], b[2]), min(a[3], b[3])
    if r <= l or bb <= t:
        return 0.0
    inter = (r - l) * (bb - t)
    return inter / max(1, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))


def merge_elements(uia: list[dict], lines: list[dict], origin: tuple) -> list[Element]:
    """Accessibility elements first; OCR lines only where no element already covers the text."""
    out: list[Element] = []
    seen = set()
    for u in uia:
        key = (u["role"], u["name"], u["rect"])
        if key in seen:
            continue
        seen.add(key)
        out.append(Element(len(out) + 1, u["role"], u["name"], u["rect"], "uia", u["password"], u.get("window", "")))
    ox, oy = origin
    for ln in lines:
        l, t, r, b = ln["rect"]
        rect = (l + ox, t + oy, r + ox, b + oy)
        if any(_overlap(rect, e.rect) > 0.6 and e.name for e in out):
            continue
        txt = ln["text"].strip()
        if len(txt) < 2:
            continue
        out.append(Element(len(out) + 1, "Text(ocr)", txt, rect, "ocr"))
    return out


def blur_passwords(img, elements: list[Element], origin: tuple):
    from PIL import ImageFilter
    ox, oy = origin
    for e in elements:
        if not e.password:
            continue
        l, t, r, b = e.rect
        box = (max(0, l - ox), max(0, t - oy), min(img.width, r - ox), min(img.height, b - oy))
        if box[2] > box[0] and box[3] > box[1]:
            img.paste(img.crop(box).filter(ImageFilter.GaussianBlur(12)), box)
    return img


# ── the whole thing ──────────────────────────────────────────────────────
def warm():
    """Load the accessibility client, the OCR engine and the capture path ahead of the first
    question (the first real read is several seconds cold). Nothing leaves the computer."""
    for _ in range(3):
        _pool.submit(_uia)

    def dry_run():
        try:
            capture()
        except Exception as e:
            log.info("[PET] warm-up capture skipped: %s", str(e)[:120])
    _outer.submit(dry_run)


def capture(at: tuple | None = None, with_elements: bool = True, with_ocr: bool = True) -> ScreenContext:
    """Blocking. Screenshot of the monitor under the cursor (or `at`), plus elements."""
    t0 = time.time()
    x, y = at or cursor_pos()
    fg = foreground()
    # ask about the app in front; if the cursor is on another monitor, the monitor of the app wins
    if fg.get("rect") and at is None:
        l, t, r, b = fg["rect"]
        if not (l <= x < r and t <= y < b):
            x, y = (l + r) // 2, (t + b) // 2
    mon = _monitor_at(x, y)
    origin = (mon["left"], mon["top"])
    clip = (mon["left"], mon["top"], mon["left"] + mon["width"], mon["top"] + mon["height"])
    with hidden_from_capture():
        img = grab(mon)
    ctx = ScreenContext(image=img, origin=origin, size=(img.width, img.height), window=fg, taken=time.time())

    jobs = {}
    if with_elements and fg.get("hwnd"):
        jobs["app"] = _pool.submit(uia_elements, fg["hwnd"], clip, fg.get("title", ""))
        tray = _u32.FindWindowW("Shell_TrayWnd", None) if sys.platform == "win32" else 0
        if tray and tray != fg.get("hwnd"):
            jobs["tray"] = _pool.submit(uia_elements, tray, clip, "Taskbar", 120)
    if with_ocr:
        jobs["ocr"] = _pool.submit(ocr, img)
    if with_elements and fg.get("hwnd") and is_browser(fg.get("process", "")):
        jobs["url"] = _pool.submit(browser_url, fg["hwnd"])
    t_grab = time.time() - t0
    res = {}
    deadline = time.time() + 4.0                  # one shared deadline: a stuck app can't stack up the waits
    for k, f in jobs.items():
        try:
            res[k] = f.result(timeout=max(0.05, deadline - time.time()))
        except Exception:
            res[k] = [] if k != "url" else ""
            log.info("[PET] screen read: %s took too long, went on without it", k)
    if time.time() - t0 > 3:
        log.info("[PET] slow screen read: window+grab %.2fs, total %.2fs", t_grab, time.time() - t0)
    if res.get("url"):
        ctx.window = dict(ctx.window, url=res["url"])
    ctx.elements =merge_elements(res.get("app", []) + res.get("tray", []), res.get("ocr", []), origin)
    blur_passwords(img, ctx.elements, origin)
    log.info("[PET] screen context in %.2fs: %d elements (%s, %s)", time.time() - t0, len(ctx.elements),
             fg.get("process", "?"), (fg.get("title") or "")[:40])
    return ctx


async def capture_async(**kw) -> ScreenContext:
    return await asyncio.get_running_loop().run_in_executor(_outer, lambda: capture(**kw))
