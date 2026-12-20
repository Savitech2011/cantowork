"""
CantoCode live browser — the agent opens the app it built, uses it, and sees
what the user would see. Every frame streams to the CantoCode "Web preview"
panel, and every check reports what a human would miss in a screenshot:
console errors, failed network requests and HTTP error pages.

Headless Chromium via Playwright, so no stray windows pop up; the user
watches inside CantoCode instead.
"""

from __future__ import annotations

import asyncio
import base64
import os
import re
import time
from typing import Callable, Optional

from utils.logger import get_logger

log = get_logger(__name__)

VIEWPORT = {"width": 1280, "height": 800}

# Screen sizes browser_device can switch to. Phones and tablets get touch, a
# mobile user agent and their pixel ratio, so responsive and mobile-web apps
# (Expo web, Flutter web, PWAs) behave as they would on the device.
DEVICES = {
    "desktop": None,
    "phone": "iPhone 14",
    "iphone": "iPhone 14",
    "iphone-se": "iPhone SE",
    "android": "Pixel 7",
    "pixel": "Pixel 7",
    "galaxy": "Galaxy S9+",
    "tablet": "iPad (gen 7)",
    "ipad": "iPad (gen 7)",
}
FRAME_INTERVAL = 0.7


class LiveBrowser:
    def __init__(self):
        self._pw = None
        self._browser = None
        self._ctx = None
        self.page = None
        self.device_name = "desktop"
        self._lock = asyncio.Lock()
        # One tab per CantoCode thread: two threads working at once must not
        # drive the same page or read each other's console errors. `page`,
        # `_console` and `_failed` point at the tab in use (the live preview
        # follows it).
        self._tabs: dict[str, dict] = {}
        self._tab: Optional[dict] = None
        self._console: list[dict] = []
        self._failed: list[dict] = []
        self._streamer: Optional[asyncio.Task] = None
        self.on_frame: Optional[Callable[[dict], None]] = None     # set by the harness
        self.on_event: Optional[Callable[[dict], None]] = None
        self.shots_dir = ""
        self.last_activity = 0.0

    # ── lifecycle ───────────────────────────────────────────────────────
    def _select(self, owner: str) -> bool:
        """Point page/_console/_failed at `owner`'s tab. False if it has none open."""
        tab = self._tabs.get(owner or "")
        if not tab or tab["page"].is_closed():
            return False
        self._tab, self.page = tab, tab["page"]
        self._console, self._failed = tab["console"], tab["failed"]
        return True

    async def _ensure(self, owner: str = ""):
        if self._select(owner):
            return
        from playwright.async_api import async_playwright
        if not self._pw:
            self._pw = await async_playwright().start()
        if not self._browser or not self._browser.is_connected():
            self._browser = await self._pw.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            self._ctx = None
        if self._ctx is None:
            profile = DEVICES.get(self.device_name)
            if profile and profile in self._pw.devices:
                opts = dict(self._pw.devices[profile])
            else:
                opts = {"viewport": VIEWPORT, "device_scale_factor": 1}
            opts.pop("default_browser_type", None)
            self._ctx = await self._browser.new_context(ignore_https_errors=True, **opts)
            self._tabs.clear()
        page = await self._ctx.new_page()
        tab = {"page": page, "console": [], "failed": [], "nav_at": 0.0}
        self._tabs[owner or ""] = tab

        def on_console(msg, tab=tab):
            if msg.type in ("error", "warning"):
                tab["console"].append({"type": msg.type, "text": msg.text[:500], "at": time.time()})
                del tab["console"][:-60]

        def on_response(resp, tab=tab):
            try:
                if resp.status >= 400 and resp.request.resource_type in ("document", "xhr", "fetch", "script", "stylesheet"):
                    tab["failed"].append({"url": resp.url, "error": f"HTTP {resp.status}", "at": time.time()})
                    del tab["failed"][:-60]
            except Exception:
                pass

        page.on("console", on_console)
        page.on("pageerror", lambda exc, tab=tab: tab["console"].append(
            {"type": "error", "text": f"Uncaught exception: {exc}", "at": time.time()}))
        page.on("requestfailed", lambda req, tab=tab: tab["failed"].append(
            {"url": req.url, "error": (req.failure or "failed"), "at": time.time()}))
        page.on("response", on_response)
        self._select(owner)
        self._emit({"event": "opened"})
        if not self._streamer or self._streamer.done():
            self._streamer = asyncio.create_task(self._stream())

    async def set_device(self, name: str, owner: str = "") -> str:
        """Switch the screen to a phone, tablet or desktop and reload the page."""
        key = (name or "desktop").lower().strip()
        if key not in DEVICES:
            return f"Unknown device '{name}'. Choose one of: {', '.join(DEVICES)}."
        url = self.page.url if self._select(owner) else ""
        self.device_name = key
        await self.close()          # a new device needs a new context: every tab reopens
        if url and url != "about:blank":
            return f"Now emulating {key} ({DEVICES[key] or '1280x800'}).\n" + await self.open(url, owner)
        return f"Now emulating {key} ({DEVICES[key] or '1280x800'}). Open a URL with browser_open."

    async def close(self, owner: Optional[str] = None):
        """Close one thread's tab, or (owner=None) the whole browser context."""
        async with self._lock:
            if owner is not None and len(self._tabs) > 1:
                tab = self._tabs.pop(owner, None)
                if tab:
                    try:
                        await tab["page"].close()
                    except Exception:
                        pass
                    if self._tab is tab:
                        nxt = next(iter(self._tabs))
                        self._select(nxt)
                return
            try:
                if self._streamer:
                    self._streamer.cancel()
                if self._ctx:
                    await self._ctx.close()
            except Exception:
                pass
            self.page = None
            self._ctx = None
            self._tab = None
            self._tabs.clear()
            self._emit({"event": "closed"})

    async def shutdown(self):
        await self.close()
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        self._browser = self._pw = None

    # ── streaming ───────────────────────────────────────────────────────
    def _emit(self, data: dict):
        if self.on_event:
            try:
                self.on_event(data)
            except Exception:
                pass

    async def _frame(self, quality: int = 55) -> Optional[bytes]:
        if not self.page or self.page.is_closed():
            return None
        try:
            return await self.page.screenshot(type="jpeg", quality=quality)
        except Exception:
            return None

    async def _stream(self):
        idle_since = None
        while self.page and not self.page.is_closed():
            await asyncio.sleep(FRAME_INTERVAL)
            if self.on_frame is None:
                continue
            frame = await self._frame()
            if frame:
                try:
                    self.on_frame({"image": base64.b64encode(frame).decode(), "url": self.page.url,
                                   "title": await self.page.title()})
                except Exception:
                    pass
            # quietly close a browser nobody has touched for 10 minutes
            if time.time() - self.last_activity > 600:
                idle_since = idle_since or time.time()
                await self.close()
                return

    # ── actions (return plain-text reports the model can reason about) ──
    def _since(self, t0: float) -> str:
        errs = [c for c in self._console if c["at"] >= t0 and c["type"] == "error"]
        warns = [c for c in self._console if c["at"] >= t0 and c["type"] == "warning"]
        fails = [f for f in self._failed if f["at"] >= t0]
        lines = []
        if errs:
            lines.append(f"Console errors ({len(errs)}):\n" + "\n".join(f"  - {e['text']}" for e in errs[:10]))
        if warns:
            lines.append(f"Console warnings: {len(warns)}")
        if fails:
            lines.append(f"Failed requests ({len(fails)}):\n" + "\n".join(f"  - {f['error']}: {f['url'][:160]}" for f in fails[:10]))
        return "\n".join(lines) or "No console errors or failed requests."

    async def _page_summary(self, chars: int = 2500) -> str:
        try:
            title = await self.page.title()
            text = await self.page.evaluate("() => document.body ? document.body.innerText : ''")
        except Exception:
            title, text = "", ""
        text = re.sub(r"\n{3,}", "\n\n", text or "").strip()
        return f"URL: {self.page.url}\nTitle: {title}\nVisible text:\n{text[:chars] or '(page is blank)'}"

    async def open(self, url: str, owner: str = "") -> str:
        url = (url or "").strip()
        if not re.match(r"^[a-z]+://", url):
            url = ("http://" if re.match(r"^(localhost|127\.|0\.0\.0\.0|\[::1\])", url) else "https://") + url
        async with self._lock:
            await self._ensure(owner)
            self.last_activity = time.time()
            t0 = time.time()
            self._tab["nav_at"] = t0       # console reports cover this page from here on
            self._emit({"event": "navigating", "url": url})
            try:
                resp = await self.page.goto(url, wait_until="domcontentloaded", timeout=30000)
                try:
                    await self.page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:
                    pass
            except Exception as e:
                msg = str(e).split("\n")[0]
                hint = " Is the dev server running? Start it in the background first." if "ERR_CONNECTION_REFUSED" in msg else ""
                return f"Could not open {url}: {msg}.{hint}"
            status = resp.status if resp else "?"
            self._emit({"event": "loaded", "url": self.page.url})
            return f"HTTP {status}\n{await self._page_summary()}\n\n{self._since(t0)}"

    async def _locate(self, target: str):
        target = (target or "").strip()
        if not target:
            raise ValueError("Say what to click: visible text or a CSS selector.")
        looks_css = bool(re.match(r"^([#.\[]|[a-z]+[#.\[:])", target)) or target in ("button", "a", "input", "form")
        if looks_css:
            loc = self.page.locator(target).first
        else:
            loc = self.page.get_by_role("button", name=target).or_(self.page.get_by_role("link", name=target)) \
                .or_(self.page.get_by_text(target, exact=False)).first
        return loc

    async def click(self, target: str, owner: str = "") -> str:
        async with self._lock:
            if not self._select(owner):
                return "No page is open. Use browser_open first."
            self.last_activity = time.time()
            t0 = time.time()
            try:
                loc = await self._locate(target)
                await loc.scroll_into_view_if_needed(timeout=5000)
                await loc.click(timeout=8000)
                await asyncio.sleep(0.8)
                try:
                    await self.page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    pass
            except Exception as e:
                return f"Couldn't click '{target}': {str(e).splitlines()[0]}"
            self._emit({"event": "action", "detail": f"Clicked {target}"})
            return f"Clicked '{target}'.\n{await self._page_summary(1500)}\n\n{self._since(t0)}"

    async def type(self, target: str, text: str, submit: bool = False, owner: str = "") -> str:
        async with self._lock:
            if not self._select(owner):
                return "No page is open. Use browser_open first."
            self.last_activity = time.time()
            t0 = time.time()
            try:
                loc = self.page.locator(target).first if re.match(r"^[#.\[a-z]", target or "") and not " " in (target or "") \
                    else self.page.get_by_label(target).or_(self.page.get_by_placeholder(target)).first
                await loc.fill(text, timeout=8000)
                if submit:
                    await loc.press("Enter")
                    await asyncio.sleep(1)
            except Exception as e:
                return f"Couldn't type into '{target}': {str(e).splitlines()[0]}"
            self._emit({"event": "action", "detail": f"Typed into {target}"})
            return f"Typed into '{target}'{' and submitted' if submit else ''}.\n{await self._page_summary(1200)}\n\n{self._since(t0)}"

    async def scroll(self, direction: str = "down", owner: str = "") -> str:
        async with self._lock:
            if not self._select(owner):
                return "No page is open. Use browser_open first."
            self.last_activity = time.time()
            dy = {"down": 0.85, "up": -0.85, "bottom": 99, "top": -99}.get(direction, 0.85)
            await self.page.evaluate(f"window.scrollBy(0, window.innerHeight * {dy})")
            await asyncio.sleep(0.4)
            return f"Scrolled {direction}."

    async def screenshot(self, full_page: bool = False, owner: str = "") -> tuple[str, Optional[str]]:
        async with self._lock:
            if not self._select(owner):
                return "No page is open. Use browser_open first.", None
            self.last_activity = time.time()
            data = await self.page.screenshot(type="png", full_page=full_page)
            path = None
            if self.shots_dir:
                os.makedirs(self.shots_dir, exist_ok=True)
                path = os.path.join(self.shots_dir, f"shot-{int(time.time() * 1000)}.png")
                with open(path, "wb") as f:
                    f.write(data)
            self._emit({"event": "screenshot", "path": path,
                        "image": base64.b64encode(await self._frame(70) or b"").decode()})
            return f"Screenshot captured ({'full page' if full_page else 'viewport'}).\n{await self._page_summary(1500)}", path

    async def console(self, owner: str = "") -> str:
        async with self._lock:
            if not self._select(owner):
                return "No page is open."
            # only this thread's tab, and only since its page was last opened
            return f"Page: {self.page.url}\n{self._since(self._tab['nav_at'])}"


browser = LiveBrowser()
