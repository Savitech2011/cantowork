"""Business Builder's browser — what the Browser app shows.

Two paths, both headless (no windows pop up; the owner watches inside the
workspace's Browser simulator):

  snapshot(biz, page_id, url)   fast path: after Canto reads a page as text, take
                                one real screenshot in the background so the
                                Browser app shows the page as it really looks.
  BizBrowser.open/click/type/scroll
                                web control: for forms, logins-free flows and
                                interactive sites. Every action streams frames
                                plus where the cursor went, so the simulator can
                                move Canto's cursor and show the click.

Built on CantoCode's LiveBrowser (Playwright). One tab per business.
"""
from __future__ import annotations

import asyncio
import base64
import os
import time

from core.cantocode.browser import LiveBrowser
from utils.logger import get_logger

log = get_logger("biz.web")


class BizBrowser(LiveBrowser):
    """LiveBrowser that reports where each click/type lands (as 0..1 of the
    viewport) and pushes frames to the business's open pages."""

    def __init__(self):
        super().__init__()
        self.on_frame = self._frame_out
        self._owner_of_page = {}

    def _frame_out(self, f: dict):
        from .manager import manager
        bid = self._current_owner()
        if bid:
            manager.broadcast(bid, {"kind": "browser_frame", "image": f.get("image"), "url": f.get("url"), "title": f.get("title")})

    def _current_owner(self) -> str:
        for owner, tab in self._tabs.items():
            if tab is self._tab:
                return owner
        return ""

    async def _box(self, loc) -> dict | None:
        try:
            b = await loc.bounding_box(timeout=3000)
            vp = self.page.viewport_size or {"width": 1280, "height": 800}
            if b:
                return {"x": (b["x"] + b["width"] / 2) / vp["width"], "y": (b["y"] + b["height"] / 2) / vp["height"]}
        except Exception:
            pass
        return None

    async def point(self, target: str, owner: str) -> dict | None:
        """Where `target` is on screen, scrolled into view — for the cursor animation."""
        async with self._lock:
            if not self._select(owner):
                return None
            try:
                loc = await self._locate(target) if not target.startswith("@field:") else \
                    self.page.get_by_label(target[7:]).or_(self.page.get_by_placeholder(target[7:])).first
                await loc.scroll_into_view_if_needed(timeout=4000)
                return await self._box(loc)
            except Exception:
                return None

    async def frame_now(self, owner: str) -> str:
        async with self._lock:
            if not self._select(owner):
                return ""
            f = await self._frame(60)
            return base64.b64encode(f).decode() if f else ""


browser = BizBrowser()


# ── fast path: one screenshot per page read ─────────────────────────────────
_shot_q: asyncio.Queue | None = None
_shot_worker: asyncio.Task | None = None
_shot_pw = {"pw": None, "browser": None}


async def _shots():
    from playwright.async_api import async_playwright
    while True:
        biz, page_id, url = await _shot_q.get()
        try:
            if not _shot_pw["browser"] or not _shot_pw["browser"].is_connected():
                _shot_pw["pw"] = _shot_pw["pw"] or await async_playwright().start()
                _shot_pw["browser"] = await _shot_pw["pw"].chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
            ctx = await _shot_pw["browser"].new_context(viewport={"width": 1280, "height": 800}, ignore_https_errors=True,
                                                        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                                                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
            try:
                pg = await ctx.new_page()
                await pg.goto(url, wait_until="domcontentloaded", timeout=20000)
                await asyncio.sleep(1.2)                       # let fonts, hero images and cookie banners settle
                data = await pg.screenshot(type="jpeg", quality=62, full_page=False)
                tall = None
                try:
                    tall = await pg.screenshot(type="jpeg", quality=55, full_page=True, timeout=8000)
                except Exception:
                    pass
            finally:
                await ctx.close()
            _save_shot(biz, page_id, data, tall)
        except Exception as e:
            log.info("[BIZ] page snapshot failed for %s: %s", url, str(e)[:160])
        finally:
            _shot_q.task_done()


def _save_shot(biz: str, page_id: str, data: bytes, tall: bytes | None):
    from .manager import manager
    s = manager.store(biz)
    if not s:
        return
    rel = f"pages/{page_id}.jpg"
    path = s.file_path(rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(tall if tall and len(tall) < 4_000_000 else data)
    s.patch("pages", page_id, shot=manager.file_url(biz, rel), shot_at=time.time())
    manager.touch(biz)


def snapshot(biz: str, page_id: str, url: str):
    """Queue a background screenshot; never blocks Canto's work."""
    global _shot_q, _shot_worker
    try:
        if _shot_q is None:
            _shot_q = asyncio.Queue(maxsize=40)
        if _shot_worker is None or _shot_worker.done():
            _shot_worker = asyncio.create_task(_shots())
        _shot_q.put_nowait((biz, page_id, url))
    except Exception:
        pass
