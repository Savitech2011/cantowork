"""Per-app join steps for the Canto bot: Google Meet, Microsoft Teams, Zoom (web client)
and a generic fallback for other browser-based meeting apps.

Each platform implements the same calls:
    prejoin(page, name)   enter the display name, turn camera + mic off
    join(page)            press Join / Ask to join
    state(page)           "joining" | "lobby" | "in_call" | "denied" | "ended" | "removed" | "error:<why>"
    after_join(page)      e.g. connect audio, turn on captions
    post_chat(page, text) one chat line saying who Canto is
    alone(page)           True when nobody else is in the call
    leave(page)

Meeting apps change their pages often, so every step tries several selectors,
matches visible text rather than CSS classes where possible, and never throws
on a missing optional element.
"""

from __future__ import annotations

import asyncio
import re
from urllib.parse import parse_qs, urlparse

from utils.logger import get_logger

log = get_logger("meetings")


async def _text(page) -> str:
    try:
        return (await page.evaluate("() => document.body ? document.body.innerText : ''") or "").lower()
    except Exception:
        return ""


async def _has(page, phrases) -> bool:
    t = await _text(page)
    return any(p in t for p in phrases)


async def _click(page, selectors, timeout=1500) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() and await loc.is_visible():
                await loc.click(timeout=timeout)
                return True
        except Exception:
            continue
    return False


async def _click_text(page, labels, timeout=1500) -> bool:
    for lab in labels:
        for role in ("button", "link"):
            try:
                loc = page.get_by_role(role, name=re.compile(rf"^\s*{re.escape(lab)}\s*$", re.I)).first
                if await loc.count() and await loc.is_visible():
                    await loc.click(timeout=timeout)
                    return True
            except Exception:
                continue
    return False


async def _fill(page, selectors, value) -> bool:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() and await loc.is_visible():
                await loc.fill(value, timeout=2000)
                return True
        except Exception:
            continue
    return False


async def _audio_tracks(page) -> int:
    try:
        return int(await page.evaluate("() => (window.__cantoBot && (window.__cantoBot.tracks + window.__cantoBot.webaudio)) || 0"))
    except Exception:
        return 0


async def _captcha_shown(page) -> bool:
    """True only when a CAPTCHA puzzle is actually on screen. Sites load an invisible reCAPTCHA in the
    background on every visit; that isn't a challenge. When a real one appears Canto stops — it never
    tries to solve or get around it."""
    try:
        return bool(await page.evaluate("""() => [...document.querySelectorAll('iframe')].some((f) => {
            const src = (f.src || '').toLowerCase(), title = (f.title || '').toLowerCase();
            const challenge = (src.includes('recaptcha') && src.includes('bframe')) || title.includes('challenge')
                || src.includes('hcaptcha.com') && src.includes('challenge');
            if (!challenge) return false;
            const r = f.getBoundingClientRect(), cs = getComputedStyle(f);
            return r.width > 100 && r.height > 100 && cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0';
        })"""))
    except Exception:
        return False


async def _wait_any(page, selectors, timeout=20.0) -> bool:
    end = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < end:
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                if await loc.count() and await loc.is_visible():
                    return True
            except Exception:
                pass
        await asyncio.sleep(0.5)
    return False


class Platform:
    name = "Web meeting"
    leave_sel: list[str] = ['button[aria-label*="Leave" i]', 'button:has-text("Leave")']

    def url(self, url: str) -> str:
        return url

    async def prejoin(self, page, name: str):
        await asyncio.sleep(3)
        await _click_text(page, ["Accept all", "Accept", "Got it", "Dismiss", "Continue on this browser",
                                 "Join from your browser", "Join from browser", "Continue without audio or video"])
        await _fill(page, ['input[placeholder*="name" i]', 'input[aria-label*="name" i]', 'input[name*="name" i]'], name)

    async def join(self, page):
        await _click_text(page, ["Ask to join", "Join now", "Join meeting", "Join", "Join as guest", "Enter room", "Continue"])

    async def state(self, page):
        if await _audio_tracks(page) > 0 or await _wait_any(page, self.leave_sel, timeout=0.6):
            return "in_call"
        if await _has(page, ["waiting for the host", "let you in", "waiting room", "lobby"]):
            return "lobby"
        if await _has(page, ["meeting has ended", "meeting ended", "you left the meeting", "call has ended"]):
            return "ended"
        return "joining"

    async def after_join(self, page):
        pass

    async def set_mic(self, page, on: bool):
        """Unmute only while Canto is speaking."""
        if on:
            await _click(page, ['button[aria-label*="Unmute" i]', '[role="button"][aria-label*="Turn on microphone" i]',
                                'button[aria-label*="Turn on microphone" i]', 'button[aria-label*="unmute" i]'])
        else:
            await _click(page, ['button[aria-label^="Mute" i]', '[role="button"][aria-label*="Turn off microphone" i]',
                                'button[aria-label*="Turn off microphone" i]'])

    async def post_chat(self, page, text: str):
        pass

    async def alone(self, page) -> bool:
        return await _has(page, ["you're the only one here", "you are the only one here", "waiting for others to join"])

    async def leave(self, page):
        await _click(page, self.leave_sel)


class GoogleMeet(Platform):
    name = "Google Meet"
    leave_sel = ['button[aria-label="Leave call"]', 'button[aria-label*="Leave call" i]']

    async def prejoin(self, page, name: str):
        await _wait_any(page, ['input[aria-label="Your name"]', 'input[placeholder="Your name"]',
                               'button:has-text("Join now")', 'button:has-text("Ask to join")'], timeout=30)
        await _click_text(page, ["Got it", "Dismiss", "Continue without microphone and camera"])
        await _fill(page, ['input[aria-label="Your name"]', 'input[placeholder="Your name"]',
                           'input[aria-label*="name" i]'], name)
        await _click(page, ['[role="button"][aria-label*="Turn off microphone" i]', 'button[aria-label*="Turn off microphone" i]'])
        await _click(page, ['[role="button"][aria-label*="Turn off camera" i]', 'button[aria-label*="Turn off camera" i]'])

    async def join(self, page):
        if not await _click_text(page, ["Ask to join", "Join now", "Join anyway"]):
            await _click(page, ['button:has-text("Ask to join")', 'button:has-text("Join now")'])

    async def state(self, page):
        t = await _text(page)
        if "you can't join this video call" in t or "you cannot join this video call" in t:
            return ("error:Google Meet turned Canto away — Meet blocks automated guests. For Meet calls, use "
                    "Listen (Canto hears the call through your computer) or upload the recording afterwards.")
        if "check your meeting code" in t or "invalid video call name" in t:
            return "error:That Google Meet link doesn't exist. Check the link."
        if "denied your request" in t or "no one responded to your request" in t:
            return "denied"
        if "you've been removed" in t or "you have been removed" in t:
            return "removed"
        if "you left the meeting" in t or "the call has ended" in t or "return to home screen" in t:
            return "ended"
        if await _wait_any(page, self.leave_sel, timeout=0.6):
            return "in_call"
        if "asking to be let in" in t or "lets you in" in t or "let you in" in t or "brings you into the call" in t:
            return "lobby"
        return "joining"

    async def after_join(self, page):
        await asyncio.sleep(2)
        await _click_text(page, ["Got it", "Dismiss", "Close"])
        # captions carry speaker names; Meet's shortcut is "c"
        if not await _click(page, ['button[aria-label*="Turn on captions" i]']):
            try:
                await page.keyboard.press("c")
            except Exception:
                pass
        await page.evaluate("""() => { window.__cantoCaptionSel = {
            row: '[role="region"][aria-label*="aption" i] > div > div, div[jsname][class]:has(> img[src*="googleusercontent"])',
            name: 'span, div[class] > div:first-child', text: 'div:last-child' }; }""")

    async def post_chat(self, page, text: str):
        if not await _click(page, ['button[aria-label*="Chat with everyone" i]', 'button[aria-label*="chat" i]']):
            return
        ok = await _wait_any(page, ['textarea[aria-label*="Send a message" i]', 'textarea[placeholder*="message" i]'], 6)
        if ok and await _fill(page, ['textarea[aria-label*="Send a message" i]', 'textarea[placeholder*="message" i]'], text):
            await page.keyboard.press("Enter")
        await asyncio.sleep(1)
        await _click(page, ['button[aria-label*="Chat with everyone" i]', 'button[aria-label="Close"]'])

    async def alone(self, page) -> bool:
        if await _has(page, ["you're the only one here", "no one else is here"]):
            return True
        try:
            n = await page.evaluate("""() => { const b = document.querySelector('[aria-label^="Show everyone"], [aria-label*="participants" i]');
                const m = b && (b.getAttribute('aria-label') + ' ' + b.textContent).match(/(\\d+)/); return m ? +m[1] : 0; }""")
            return n == 1
        except Exception:
            return False


class Teams(Platform):
    name = "Microsoft Teams"
    leave_sel = ['#hangup-button', 'button[aria-label="Leave"]', 'button[data-tid="hangup-main-btn"]',
                 'button[aria-label*="Leave" i]']

    async def prejoin(self, page, name: str):
        # The launcher page ("Join your Teams meeting") renders slowly; keep looking for its
        # browser button until the pre-join screen with the name box shows up.
        prejoin = ['input[placeholder*="name" i]', 'input[data-tid="prejoin-display-name-input"]',
                   'button:has-text("Join now")']
        for _ in range(40):
            if await _wait_any(page, prejoin, timeout=0.5):
                break
            await _click_text(page, ["Continue on this browser", "Join on the web instead", "Use the web app instead"])
            await asyncio.sleep(1)
        if "/dl/launcher/" in page.url:
            # The launcher ignores "Continue on this browser" from automated browsers.
            self.blocked = True
            return
        await _wait_any(page, prejoin, timeout=40)
        await _fill(page, ['input[data-tid="prejoin-display-name-input"]', 'input[placeholder*="name" i]'], name)
        await _click(page, ['[data-tid="toggle-video"][aria-checked="true"]', 'div[title*="Turn camera off" i]',
                            'button[aria-label*="Turn camera off" i]'])
        await _click(page, ['[data-tid="toggle-mute"][aria-checked="true"]', 'div[title*="Mute" i]',
                            'button[aria-label*="Mute mic" i]'])

    blocked = False

    async def join(self, page):
        if self.blocked:
            return
        if not await _click_text(page, ["Join now", "Join"]):
            await _click(page, ['button[data-tid="prejoin-join-button"]', 'button:has-text("Join now")'])

    async def state(self, page):
        if self.blocked:
            return ("error:Teams turned Canto away — it won't open the meeting for an automated browser. For Teams "
                    "calls, use Listen (Canto hears the call through your computer) or upload the recording afterwards.")
        t = await _text(page)
        if "you've been removed" in t or "you have been removed" in t:
            return "removed"
        if "denied" in t and "lobby" in t or "sorry, but you were denied access" in t:
            return "denied"
        if "meeting has ended" in t or "you left the meeting" in t or "thanks for joining" in t or "the call ended" in t:
            return "ended"
        if "anonymous users can't join" in t or "need to sign in" in t:
            return "error:This Teams meeting only lets signed-in people join, so a guest bot can't get in."
        if await _wait_any(page, self.leave_sel, timeout=0.6):
            return "in_call"
        if "should let you in soon" in t or "we'll let people know you're waiting" in t or "waiting in the lobby" in t:
            return "lobby"
        return "joining"

    async def after_join(self, page):
        await asyncio.sleep(2)
        await _click_text(page, ["Dismiss", "Got it", "Close"])

    async def post_chat(self, page, text: str):
        if not await _click(page, ['#chat-button', 'button[aria-label*="Chat" i]', 'button[data-tid="chat-button"]']):
            return
        sels = ['[data-tid="ckeditor"] [contenteditable="true"]', 'div[contenteditable="true"][aria-label*="message" i]',
                '[role="textbox"][contenteditable="true"]']
        if await _wait_any(page, sels, 8):
            for sel in sels:
                loc = page.locator(sel).first
                if await loc.count():
                    await loc.click()
                    await page.keyboard.type(text, delay=5)
                    await page.keyboard.press("Enter")
                    break
        await asyncio.sleep(1)
        await _click(page, ['#chat-button', 'button[aria-label*="Chat" i]'])

    async def alone(self, page) -> bool:
        return await _has(page, ["waiting for others to join", "you're the only one here", "no one else is here"])


class Zoom(Platform):
    name = "Zoom"
    leave_sel = ['button[aria-label="Leave"]', 'button.footer__leave-btn', 'button[aria-label*="Leave" i]']

    def url(self, url: str) -> str:
        """zoom.us/j/123?pwd=… → the browser client at app.zoom.us/wc/join/123?pwd=…"""
        u = urlparse(url)
        m = re.search(r"/(?:j|s|w|wc/join|wc)/(\d{9,12})", u.path)
        if not m or "zoom" not in u.netloc:
            return url
        q = parse_qs(u.query)
        pwd = q.get("pwd", [""])[0]
        host = u.netloc.lower()
        if host in ("zoom.us", "www.zoom.us") or re.match(r"us\d+web\.", host) or not host.endswith("zoom.us"):
            host = "app.zoom.us"              # company vanity hosts (acme.zoom.us) are kept
        return f"https://{host}/wc/join/{m.group(1)}" + (f"?pwd={pwd}" if pwd else "")

    async def prejoin(self, page, name: str):
        await asyncio.sleep(3)
        await _click_text(page, ["Accept Cookies", "Accept all cookies", "Accept", "I Agree", "Agree"])
        await _wait_any(page, ['#input-for-name', 'input[placeholder*="name" i]'], timeout=40)
        await _fill(page, ['#input-for-name', 'input[placeholder*="name" i]'], name)
        await _click(page, ['button[aria-label*="Stop Video" i]', 'button[aria-label*="stop my video" i]'])
        await _click(page, ['button[aria-label*="Mute" i]'])

    async def join(self, page):
        if not await _click_text(page, ["Join"]):
            await _click(page, ['button.preview-join-button', 'button:has-text("Join")'])

    async def state(self, page):
        t = await _text(page)
        if await _captcha_shown(page):
            return ("error:Zoom asked for a CAPTCHA, which Canto won't solve. Use Listen mode for this meeting, "
                    "or join it yourself.")
        if "automated bots aren't allowed" in t or "automated bots are not allowed" in t:
            return ("error:Zoom turned Canto away — Zoom doesn't allow automated bots in meetings. For Zoom calls, "
                    "use Listen (Canto hears the call through your computer) or upload the recording afterwards.")
        if "sign in to join" in t or "only authenticated users" in t or "sign in to zoom" in t:
            return "error:This Zoom meeting only lets signed-in Zoom users join, so a guest bot can't get in."
        if "meeting id is not valid" in t or "invalid meeting id" in t:
            return "error:That Zoom meeting ID isn't valid. Check the link."
        if "removed you" in t or "you have been removed" in t:
            return "removed"
        if "meeting has been ended" in t or "meeting has ended" in t or "this meeting has been ended by host" in t:
            return "ended"
        if "host will let you in soon" in t or "waiting for the host to start" in t or "waiting room" in t:
            return "lobby"
        if await _wait_any(page, self.leave_sel, timeout=0.6):
            return "in_call"
        return "joining"

    async def after_join(self, page):
        await asyncio.sleep(3)
        # Zoom only sends audio after "Join Audio by Computer"
        await _click_text(page, ["Join Audio by Computer", "Join with Computer Audio", "Join Audio"])
        await _click_text(page, ["Got it", "OK"])

    async def post_chat(self, page, text: str):
        if not await _click(page, ['button[aria-label*="open the chat" i]', 'button[aria-label*="Chat" i]']):
            return
        sels = ['div[contenteditable="true"]', 'textarea[placeholder*="message" i]']
        if await _wait_any(page, sels, 8):
            loc = page.locator(sels[0]).first if await page.locator(sels[0]).count() else page.locator(sels[1]).first
            await loc.click()
            await page.keyboard.type(text, delay=5)
            await page.keyboard.press("Enter")
        await asyncio.sleep(1)
        await _click(page, ['button[aria-label*="close the chat" i]', 'button[aria-label*="Chat" i]'])

    async def leave(self, page):
        if await _click(page, self.leave_sel):
            await asyncio.sleep(1)
            await _click_text(page, ["Leave Meeting", "Leave meeting"])


def detect(url: str) -> Platform:
    host = urlparse(url).netloc.lower()
    if "meet.google." in host:
        return GoogleMeet()
    if "teams.microsoft." in host or "teams.live." in host:
        return Teams()
    if host.endswith("zoom.us") or ".zoom.us" in host or host.endswith("zoomgov.com"):
        return Zoom()
    return Platform()


def find_link(text: str) -> str:
    """The first meeting link in a block of text (an invite, a calendar description)."""
    for m in re.finditer(r"https?://[^\s<>\"')\]]+", text or ""):
        u = m.group(0).rstrip(".,;")
        h = urlparse(u).netloc.lower()
        if any(k in h for k in ("meet.google.", "zoom.us", "zoomgov.com", "teams.microsoft.", "teams.live.",
                                "webex.com", "whereby.com", "meet.jit.si")):
            return u
    return ""
