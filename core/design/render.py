"""
Canto Design — rendering and capture

  html_to_png      a designed HTML layout → PNG at an exact size, plus a
                   layout audit (text that overflows or leaves the canvas)
  site_shots       a designed website → desktop + mobile screenshots
  capture_site     a real website → screenshots + its design system
                   (colours, fonts, sizes, sections, copy, images)
  ScreenRecorder   records the screen or one window (ffmpeg gdigrab) so
                   videos can use real footage of real apps
  video_frames     stills from a video (for review and thumbnails)

Headless Chromium comes from Playwright (already used for PDFs).
"""

from __future__ import annotations

import asyncio
import os
import re
import subprocess
import time

from utils.logger import get_logger

log = get_logger(__name__)

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_pw = None
_browser = None
_lock = asyncio.Lock()


async def _get_browser():
    global _pw, _browser
    async with _lock:
        if _browser is not None and _browser.is_connected():
            return _browser
        from playwright.async_api import async_playwright
        if _pw is None:
            _pw = await async_playwright().start()
        try:
            _browser = await _pw.chromium.launch()
        except Exception as e:
            raise RuntimeError(f"Chromium isn't available ({e}). Run: python -m playwright install chromium")
        return _browser


async def _settle(page, timeout: int = 20000):
    try:
        await page.wait_for_load_state("networkidle", timeout=timeout)
    except Exception:
        pass
    try:
        await page.evaluate("document.fonts && document.fonts.ready.then(() => true)")
    except Exception:
        pass
    # images: wait until decoded (or failed)
    try:
        await page.evaluate("""Promise.all([...document.images].map(i => i.complete ? 0 :
            new Promise(r => { i.onload = i.onerror = r; setTimeout(r, 8000); })))""")
    except Exception:
        pass


# Text that spills out of its box or off the canvas — the most common
# reasons a generated layout looks broken.
_AUDIT_JS = r"""
([W, H]) => {
  const out = [];
  const seen = new Set();
  const txt = (el) => (el.innerText || "").trim().replace(/\s+/g, " ").slice(0, 60);
  for (const el of document.querySelectorAll("body *")) {
    const cs = getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || +cs.opacity === 0) continue;
    const t = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!t) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 2 || box.height < 2) continue;
    const rg = document.createRange(); rg.selectNodeContents(el);
    const r = rg.getBoundingClientRect();
    const label = txt(el);
    if (!label || seen.has(label)) continue;
    if (r.right > W + 2 || r.bottom > H + 2 || r.left < -2 || r.top < -2) {
      seen.add(label); out.push(`"${label}" runs off the canvas`);
    } else if (r.right > box.right + 4 && cs.overflowX === "visible" && cs.whiteSpace.includes("nowrap")) {
      seen.add(label); out.push(`"${label}" is wider than its box`);
    } else if (el.scrollWidth > el.clientWidth + 3 && cs.overflowX !== "visible" ) {
      seen.add(label); out.push(`"${label}" is clipped horizontally`);
    } else if (el.scrollHeight > el.clientHeight + 3 && cs.overflowY !== "visible") {
      seen.add(label); out.push(`"${label}" is clipped vertically`);
    }
    if (out.length >= 8) break;
  }
  const broken = [...document.images].filter(i => i.complete && !i.naturalWidth).map(i => i.getAttribute("src")).slice(0, 4);
  for (const b of broken) out.push(`image failed to load: ${b}`);
  return out;
}
"""


async def html_to_png(html_path: str, out_png: str, width: int, height: int, scale: float = 1.0) -> list[str]:
    """Render a local HTML file at width×height. Returns layout problems found."""
    browser = await _get_browser()
    ctx = await browser.new_context(viewport={"width": int(width), "height": int(height)}, device_scale_factor=scale)
    try:
        page = await ctx.new_page()
        await page.goto("file:///" + os.path.abspath(html_path).replace("\\", "/"), wait_until="load", timeout=45000)
        await _settle(page)
        await page.wait_for_timeout(250)
        issues = await page.evaluate(_AUDIT_JS, [int(width), int(height)])
        os.makedirs(os.path.dirname(out_png), exist_ok=True)
        await page.screenshot(path=out_png, clip={"x": 0, "y": 0, "width": int(width), "height": int(height)})
        return issues or []
    finally:
        await ctx.close()


async def site_shots(html_path: str, out_dir: str, name: str) -> dict:
    """Desktop (1440) full page + mobile (390) full page screenshots."""
    browser = await _get_browser()
    out = {}
    for label, vw, vh, mobile in (("desktop", 1440, 900, False), ("mobile", 390, 844, True)):
        ctx = await browser.new_context(viewport={"width": vw, "height": vh}, is_mobile=mobile,
                                        device_scale_factor=2 if mobile else 1)
        try:
            page = await ctx.new_page()
            await page.goto("file:///" + os.path.abspath(html_path).replace("\\", "/"), wait_until="load", timeout=45000)
            await _settle(page)
            await _scroll_through(page)
            h = await page.evaluate("Math.min(document.documentElement.scrollHeight, 9000)")
            path = os.path.join(out_dir, f"{name}-{label}.png")
            await page.screenshot(path=path, full_page=True, clip={"x": 0, "y": 0, "width": vw, "height": h})
            out[label] = {"path": path, "width": vw, "height": int(h)}
        finally:
            await ctx.close()
    return out


async def _scroll_through(page):
    """Trigger lazy images and scroll-reveal animations, then go back up."""
    try:
        await page.evaluate("""async () => {
            const H = Math.min(document.documentElement.scrollHeight, 12000);
            for (let y = 0; y < H; y += 700) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 90)); }
            window.scrollTo(0, 0);
            document.querySelectorAll('*').forEach(el => {
              const s = getComputedStyle(el);
              if (+s.opacity === 0 && el.children.length < 40 && (el.className + '').match(/reveal|fade|animate|aos|appear/i)) {
                el.style.opacity = 1; el.style.transform = 'none';
              }
            });
        }""")
        await page.wait_for_timeout(500)
    except Exception:
        pass


_TOKENS_JS = r"""
() => {
  const hex = (c) => {
    const m = (c || "").match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(",").map(s => parseFloat(s));
    if (p.length === 4 && p[3] < 0.5) return null;
    return "#" + p.slice(0, 3).map(v => Math.round(v).toString(16).padStart(2, "0")).join("");
  };
  const count = (map, k, w = 1) => { if (k) map.set(k, (map.get(k) || 0) + w); };
  const bg = new Map(), fg = new Map(), fonts = new Map(), radii = new Map();
  const els = [...document.querySelectorAll("body *")].slice(0, 4000);
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    const s = getComputedStyle(el);
    const area = Math.min(r.width * r.height, 400000) / 1000;
    count(bg, hex(s.backgroundColor), area);
    if ([...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) {
      count(fg, hex(s.color), 1);
      count(fonts, s.fontFamily.split(",")[0].replace(/["']/g, "").trim(), 1);
    }
    if (parseFloat(s.borderRadius) > 0) count(radii, s.borderRadius, 1);
  }
  const top = (m, n) => [...m.entries()].sort((a, b) => b[1] - a[1]).slice(0, n).map(e => e[0]);
  const style = (sel) => { const e = document.querySelector(sel); if (!e) return null;
    const s = getComputedStyle(e); return { text: e.innerText.trim().split(String.fromCharCode(10))[0].slice(0, 120), font: s.fontFamily.split(",")[0].replace(/["']/g, ""),
      size: s.fontSize, weight: s.fontWeight, color: hex(s.color), letterSpacing: s.letterSpacing, lineHeight: s.lineHeight }; };
  const btn = [...document.querySelectorAll("a, button")].find(b => { const s = getComputedStyle(b);
    const r = b.getBoundingClientRect();
    return hex(s.backgroundColor) && b.innerText.trim() && r.width > 50 && r.height > 20 && r.top >= 0 && r.left >= 0
      && s.position !== "absolute" && +s.opacity > 0.5; });
  const btnS = btn ? getComputedStyle(btn) : null;
  const sections = [...document.querySelectorAll("header, nav, section, footer, main > div")].slice(0, 24).map(s => {
    const h = s.querySelector("h1, h2, h3");
    const r = s.getBoundingClientRect();
    return { tag: s.tagName.toLowerCase(), heading: h ? h.innerText.trim().slice(0, 90) : "",
             text: s.innerText.trim().replace(/\s+/g, " ").slice(0, 220), height: Math.round(r.height),
             bg: hex(getComputedStyle(s).backgroundColor), images: s.querySelectorAll("img, picture, svg").length };
  }).filter(s => s.height > 40);
  return {
    title: document.title, description: (document.querySelector('meta[name="description"]') || {}).content || "",
    background: hex(getComputedStyle(document.body).backgroundColor), colors: { backgrounds: top(bg, 6), text: top(fg, 5) },
    fonts: top(fonts, 4), radii: top(radii, 4), h1: style("h1"), h2: style("h2"), body: style("p"),
    button: btn ? { text: btn.innerText.trim().slice(0, 40), bg: hex(btnS.backgroundColor), color: hex(btnS.color),
                    radius: btnS.borderRadius, padding: btnS.padding, font: btnS.fontWeight + " " + btnS.fontSize } : null,
    nav: [...document.querySelectorAll("nav a, header a")].map(a => a.innerText.trim()).filter(Boolean).slice(0, 10),
    sections, height: document.documentElement.scrollHeight,
    images: [...document.images].filter(i => i.naturalWidth > 200).slice(0, 12).map(i => ({ src: i.currentSrc || i.src, alt: i.alt, w: i.naturalWidth, h: i.naturalHeight })),
  };
}
"""


async def capture_site(url: str, out_dir: str, name: str, mobile: bool = True) -> dict:
    """Open a live website and capture what it looks like and how it's built."""
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url.strip()
    browser = await _get_browser()
    os.makedirs(out_dir, exist_ok=True)
    ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1,
                                    user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                                "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"))
    result = {"url": url}
    try:
        page = await ctx.new_page()
        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
        await _settle(page, 9000)
        # close the most common cookie / consent banners (decline when offered)
        for sel in ("button:has-text('Reject')", "button:has-text('Decline')", "button:has-text('Only necessary')",
                    "[aria-label='Close']", "button:has-text('Accept')"):
            try:
                b = page.locator(sel).first
                if await b.is_visible(timeout=400):
                    await b.click(timeout=1500)
                    break
            except Exception:
                continue
        await _scroll_through(page)
        hero = os.path.join(out_dir, f"{name}-hero.png")
        await page.screenshot(path=hero)
        h = await page.evaluate("Math.min(document.documentElement.scrollHeight, 8000)")
        full = os.path.join(out_dir, f"{name}-full.png")
        await page.screenshot(path=full, full_page=True, clip={"x": 0, "y": 0, "width": 1440, "height": h})
        result.update({"hero": hero, "full": full, "width": 1440, "height": int(h), "final_url": page.url})
        result["design"] = await page.evaluate(_TOKENS_JS)
    finally:
        await ctx.close()
    if mobile:
        ctx = await browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=2)
        try:
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            await _settle(page, 10000)
            mob = os.path.join(out_dir, f"{name}-mobile.png")
            await page.screenshot(path=mob)
            result["mobile"] = mob
        except Exception as e:
            log.debug("mobile capture failed: %s", e)
        finally:
            await ctx.close()
    return result


# ── screen recording ──────────────────────────────────────────────────────
class ScreenRecorder:
    """One recording at a time per id. gdigrab captures the whole desktop or
    one window by its title; stopping sends 'q' so the MP4 is finalised."""

    def __init__(self):
        self.active: dict[str, dict] = {}

    def start(self, rid: str, out_path: str, window_title: str = "", fps: int = 30, max_seconds: int = 600) -> dict:
        if rid in self.active:
            raise RuntimeError("A recording is already running — stop it first.")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        src = ["-i", f"title={window_title}"] if window_title else ["-i", "desktop"]
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "gdigrab", "-framerate", str(int(fps)),
               "-draw_mouse", "1", *src, "-t", str(int(max_seconds)),
               "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-preset", "ultrafast",
               "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=_NO_WINDOW)
        time.sleep(0.8)
        if proc.poll() is not None:
            err = (proc.stderr.read() or b"").decode("utf-8", "replace")[-300:]
            raise RuntimeError(f"Recording couldn't start: {err or 'ffmpeg exited'}"
                               + (" (is that window open and its title exact?)" if window_title else ""))
        self.active[rid] = {"proc": proc, "path": out_path, "started": time.time(), "window": window_title}
        return {"id": rid, "path": out_path}

    def stop(self, rid: str) -> dict:
        rec = self.active.pop(rid, None)
        if not rec:
            raise RuntimeError("That recording isn't running.")
        proc = rec["proc"]
        try:
            if proc.poll() is None:
                proc.stdin.write(b"q")
                proc.stdin.flush()
                proc.wait(timeout=20)
        except Exception:
            proc.kill()
        return {"path": rec["path"], "seconds": round(time.time() - rec["started"], 1), "window": rec["window"]}

    def stop_all(self):
        for rid in list(self.active):
            try:
                self.stop(rid)
            except Exception:
                pass


recorder = ScreenRecorder()


def video_frames(path: str, out_dir: str, name: str, count: int = 3) -> list[str]:
    from core.design.providers import media_duration
    dur = media_duration(path) or 1.0
    os.makedirs(out_dir, exist_ok=True)
    shots = []
    for i in range(count):
        t = dur * (i + 0.5) / count
        p = os.path.join(out_dir, f"{name}-f{i}.jpg")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1",
                        "-vf", "scale='min(960,iw)':-2", p], creationflags=_NO_WINDOW, timeout=60)
        if os.path.exists(p):
            shots.append(p)
    return shots


def video_size(path: str) -> tuple[int, int]:
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0:s=x", path], capture_output=True, text=True,
                             timeout=30, creationflags=_NO_WINDOW).stdout.strip()
        w, h = out.split("x")[:2]
        return int(w), int(h)
    except Exception:
        return 1920, 1080
