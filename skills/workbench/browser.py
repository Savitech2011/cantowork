"""
CantoWork Workbench — step-by-step browser control

One visible browser window per session, driven one action at a time:

  open → snapshot (numbered list of what can be clicked or typed into)
       → click / type / select by number → snapshot again → …

Numbers come from the latest snapshot and are stamped onto the page, so a
click always lands on exactly the element the model saw. Uses the installed
Microsoft Edge or Google Chrome, so nothing extra has to be downloaded.
"""

import asyncio
import os
import tempfile

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok
from utils.logger import get_logger

log = get_logger(__name__)

_NAV_TIMEOUT = 45_000
_ACTION_TIMEOUT = 15_000
_TEXT_LIMIT = 6_000
_MAX_ELEMENTS = 250

# Stamps data-cw-ref on every visible interactive element and describes it.
_SNAPSHOT_JS = r"""
(maxItems) => {
  document.querySelectorAll('[data-cw-ref]').forEach(e => e.removeAttribute('data-cw-ref'));
  const sel = 'a[href], button, input, textarea, select, summary, [role=button], [role=link],'
    + '[role=checkbox], [role=radio], [role=tab], [role=menuitem], [role=option], [role=switch],'
    + '[role=combobox], [role=textbox], [role=searchbox], [contenteditable=""], [contenteditable=true],'
    + '[onclick], [tabindex]:not([tabindex="-1"])';
  const seen = new Set();
  const out = [];
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity) > 0.05;
  };
  const clean = (t) => (t || '').replace(/\s+/g, ' ').trim().slice(0, 90);
  const label = (el) => {
    if (el.getAttribute('aria-label')) return el.getAttribute('aria-label');
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return l.innerText;
    }
    return el.innerText || el.getAttribute('title') || el.getAttribute('placeholder')
      || el.getAttribute('alt') || el.getAttribute('name') || el.value || '';
  };
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (out.length >= maxItems) break;
    if (seen.has(el) || !visible(el) || el.disabled) continue;
    seen.add(el);
    n += 1;
    el.setAttribute('data-cw-ref', String(n));
    const tag = el.tagName.toLowerCase();
    let kind = el.getAttribute('role') || tag;
    if (tag === 'input') kind = 'input:' + (el.type || 'text');
    let extra = '';
    if (tag === 'a' && el.href) extra = ' → ' + el.href.slice(0, 80);
    if (['input', 'textarea'].includes(tag) && el.value && el.type !== 'password') extra = ` = "${clean(el.value)}"`;
    if (tag === 'select') extra = ' = "' + clean(el.options[el.selectedIndex]?.text) + '"';
    if (el.type === 'checkbox' || el.type === 'radio') extra = el.checked ? ' [checked]' : ' [ ]';
    const r = el.getBoundingClientRect();
    const off = (r.bottom < 0 || r.top > innerHeight) ? ' (off-screen)' : '';
    out.push(`[${n}] ${kind} "${clean(label(el))}"${extra}${off}`);
  }
  const text = (document.body?.innerText || '').replace(/\n{3,}/g, '\n\n');
  return {title: document.title, url: location.href, elements: out,
          text, scrollY: Math.round(scrollY), height: document.documentElement.scrollHeight,
          viewport: innerHeight};
}
"""


class _Session:
    def __init__(self):
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None
        self.console: list[str] = []
        self.lock = asyncio.Lock()

    @property
    def alive(self) -> bool:
        return self.page is not None and not self.page.is_closed()

    async def ensure(self):
        if self.alive:
            return self.page
        await self.close()
        from playwright.async_api import async_playwright
        self.pw = await async_playwright().start()
        last = None
        for channel in ("msedge", "chrome", None):
            try:
                kwargs = {"headless": False, "args": ["--start-maximized"]}
                if channel:
                    kwargs["channel"] = channel
                self.browser = await self.pw.chromium.launch(**kwargs)
                break
            except Exception as e:
                last = e
        if not self.browser:
            await self.close()
            raise RuntimeError(f"couldn't start a browser (install Edge or Chrome): {last}")
        self.context = await self.browser.new_context(no_viewport=True, accept_downloads=True)
        self.context.on("page", self._adopt)
        self._adopt(await self.context.new_page())
        return self.page

    def _adopt(self, page):
        """New tabs (target=_blank, popups) become the active page."""
        self.page = page
        page.set_default_timeout(_ACTION_TIMEOUT)
        page.on("console", lambda m: self._log(f"[{m.type}] {m.text}"))
        page.on("pageerror", lambda e: self._log(f"[page error] {e}"))

    def _log(self, line: str):
        self.console.append(line[:500])
        del self.console[:-200]

    async def close(self):
        for obj in (self.context, self.browser):
            try:
                if obj:
                    await obj.close()
            except Exception:
                pass
        try:
            if self.pw:
                await self.pw.stop()
        except Exception:
            pass
        self.pw = self.browser = self.context = self.page = None


_sessions: dict[str, _Session] = {}


def _session() -> _Session:
    return _sessions.setdefault(runtime.session_key(), _Session())


def current_url() -> str:
    """The page this session's browser is on ("" when none) — the permission
    gate uses it to spot a send on WhatsApp Web, Messenger and the like."""
    s = _sessions.get(runtime.session_key())
    try:
        return str(s.page.url) if s and s.page else ""
    except Exception:
        return ""


async def _snapshot(page, full_text: bool = False) -> str:
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=8000)
    except Exception:
        pass
    data = await page.evaluate(_SNAPSHOT_JS, _MAX_ELEMENTS)
    text = data["text"].strip()
    limit = _TEXT_LIMIT * 4 if full_text else _TEXT_LIMIT
    if len(text) > limit:
        text = text[:limit] + "\n…[page text cut — use action=text for more]"
    pos = (f"scrolled {data['scrollY']}px of {data['height']}px "
           f"(window {data['viewport']}px)")
    els = "\n".join(data["elements"]) or "(no interactive elements found)"
    return (f"Page: {data['title']}\nURL: {data['url']}\n{pos}\n\n"
            f"Interactive elements (use the number as ref):\n{els}\n\n"
            f"Visible text:\n{text}")


def _ref(page, ref):
    return page.locator(f'[data-cw-ref="{int(ref)}"]').first


class BrowserControlTool(WorkbenchTool):
    tool_name = "browser_control"
    summary = ("Drive a visible web browser step by step. Start with action=open (url), "
               "then action=snapshot lists the page's clickable/typeable elements as "
               "numbered refs. click/type/select/hover use a ref from the latest snapshot. "
               "Also: press (keys like Enter, Control+A), scroll, back, forward, text (full "
               "page text), look (screenshot described by vision, for visual questions), "
               "images, console (JS log), tabs, wait, close. Take a new snapshot after "
               "anything that changes the page.")
    params = {
        "action": {"type": "string", "enum": [
            "open", "snapshot", "click", "type", "select", "hover", "press", "scroll",
            "back", "forward", "text", "look", "images", "console", "tabs", "wait", "close"]},
        "url": {"type": "string", "description": "open: address to load."},
        "ref": {"type": "integer", "description": "click/type/select/hover: element number "
                                                  "from the latest snapshot."},
        "text": {"type": "string", "description": "type: text to enter; select: option to "
                                                  "choose; press: key(s); look: question about "
                                                  "the page."},
        "submit": {"type": "boolean", "description": "type: press Enter afterwards."},
        "append": {"type": "boolean", "description": "type: keep existing text instead of "
                                                     "replacing it."},
        "direction": {"type": "string", "enum": ["down", "up", "top", "bottom"],
                      "description": "scroll direction (default down, one screen)."},
        "tab": {"type": "integer", "description": "tabs: switch to this tab number."},
        "seconds": {"type": "number", "description": "wait: seconds (max 20)."},
    }
    required = ["action"]

    async def run(self, confirmed, progress, action: str = "snapshot", url: str = "",
                  ref: int | None = None, text: str = "", submit: bool = False,
                  append: bool = False, direction: str = "down", tab: int | None = None,
                  seconds: float = 2, **_):
        s = _session()
        async with s.lock:
            if action == "close":
                await s.close()
                return ok("Browser closed.")
            if action != "open" and not s.alive:
                return fail("No browser is open. Start with action=open and a url.")

            page = await s.ensure()

            if action == "open":
                if not url:
                    return fail("url is required.")
                if "://" not in url and not url.startswith(("about:", "file:")):
                    url = "https://" + url
                await self.report(progress, f"Opening {url[:80]}")
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=_NAV_TIMEOUT)
                except Exception as e:
                    if "Timeout" not in str(e):
                        return fail(f"Couldn't open {url}: {e}")
                return ok(await _snapshot(page))

            if action == "snapshot":
                return ok(await _snapshot(page))

            if action in ("click", "type", "select", "hover"):
                if ref is None:
                    return fail(f"{action} needs a ref from the latest snapshot.")
                el = _ref(page, ref)
                if not await el.count():
                    return fail(f"Element {ref} isn't on the page any more. Take a new snapshot.")
                await el.scroll_into_view_if_needed()
                if action == "click":
                    await el.click()
                elif action == "hover":
                    await el.hover()
                elif action == "select":
                    try:
                        await el.select_option(label=text)
                    except Exception:
                        await el.select_option(value=text)
                else:
                    if append:
                        await el.click()
                        await page.keyboard.press("End")
                        await page.keyboard.type(text, delay=15)
                    else:
                        try:
                            await el.fill(text)
                        except Exception:
                            await el.click()
                            await page.keyboard.press("Control+A")
                            await page.keyboard.type(text, delay=15)
                    if submit:
                        await page.keyboard.press("Enter")
                await asyncio.sleep(0.8)
                return ok(f"{action} on [{ref}] done.\n\n" + await _snapshot(s.page))

            if action == "press":
                if not text:
                    return fail("press needs text, e.g. 'Enter' or 'Control+L'.")
                for key in text.split():
                    await page.keyboard.press(key)
                await asyncio.sleep(0.6)
                return ok(f"Pressed {text}.\n\n" + await _snapshot(s.page))

            if action == "scroll":
                js = {"down": "window.scrollBy(0, innerHeight * 0.85)",
                      "up": "window.scrollBy(0, -innerHeight * 0.85)",
                      "top": "window.scrollTo(0, 0)",
                      "bottom": "window.scrollTo(0, document.documentElement.scrollHeight)"}
                await page.evaluate(js.get(direction, js["down"]))
                await asyncio.sleep(0.5)
                return ok(await _snapshot(page))

            if action in ("back", "forward"):
                await (page.go_back() if action == "back" else page.go_forward())
                return ok(await _snapshot(page))

            if action == "text":
                body = await page.evaluate("document.body ? document.body.innerText : ''")
                return ok(f"{await page.title()}\n{page.url}\n\n{runtime.clip(body.strip(), 40_000)}")

            if action == "look":
                fd, shot = tempfile.mkstemp(prefix="cantowork_page_", suffix=".png")
                os.close(fd)
                try:
                    await page.screenshot(path=shot)
                    from utils.vision import vision_service
                    answer = await vision_service.analyze_image(
                        shot, text or "Describe this web page: layout, main content, "
                                      "anything that looks like an error, popup or captcha.")
                finally:
                    try:
                        os.remove(shot)
                    except OSError:
                        pass
                return ok(f"{page.url}\n{answer}")

            if action == "images":
                imgs = await page.evaluate(
                    "[...document.images].filter(i => i.naturalWidth > 40)"
                    ".slice(0, 60).map(i => `${i.alt || '(no alt)'} → ${i.currentSrc || i.src}`)")
                return ok("\n".join(imgs) or "No images on this page.")

            if action == "console":
                return ok("\n".join(s.console[-80:]) or "The console is empty.")

            if action == "tabs":
                pages = [p for p in s.context.pages if not p.is_closed()]
                if tab:
                    if not 1 <= tab <= len(pages):
                        return fail(f"tab must be 1-{len(pages)}.")
                    s.page = pages[tab - 1]
                    await s.page.bring_to_front()
                    return ok(await _snapshot(s.page))
                lines = [f"{i}. {'* ' if p is s.page else ''}{await p.title()} — {p.url}"
                         for i, p in enumerate(pages, 1)]
                return ok("Open tabs (* = active):\n" + "\n".join(lines))

            if action == "wait":
                await asyncio.sleep(max(0.2, min(float(seconds or 2), 20)))
                return ok(await _snapshot(page))

            return fail(f"Unknown action '{action}'.")

    async def cleanup(self):
        for s in list(_sessions.values()):
            await s.close()
