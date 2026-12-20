"""
CantoWork Computer-Use Agent — several agents can work on the desktop at once.

Each caller (the main chat, every agent in the Agents tab, every teammate in a
team room) gets its own DesktopSession from core/desktop_control.py:

  - it claims its own window(s); others are told the window is taken
  - it sees a ref list of that window's elements ("@k3f9q2xa:e12 Button 'Save'")
    plus a picture of just that window, even when other windows cover it
  - clicks, toggles, selections and text entry go through UI Automation first
    (headless: no real mouse, no focus change), so agents don't collide
  - real keystrokes / pixel clicks take the single physical-input lock, bring
    the agent's own window forward, act and let go
  - refs from an old look are refused (STALE_REF) instead of mis-clicking
  - every agent has its own coloured ghost cursor on the desktop overlay

The model returns a BATCH of up to 5 actions per planning call. Sensitive
actions (deleting, sending, purchasing, passwords/payment…) still go through
the permission gate: CantoWork asks the user and waits for approval.
"""

import asyncio
import json
import os
import sys

import pyautogui
from google import genai
from google.genai import types

import config
from core import desktop_control as dc
from core.desktop_control import DesktopError, hub
from utils.logger import get_logger
from utils.desktop_overlay import desktop_overlay

log = get_logger(__name__)

IS_MAC = sys.platform == "darwin"
OS_NAME = "macOS" if IS_MAC else "Windows"
MOD = "command" if IS_MAC else "ctrl"     # the shortcut modifier key

pyautogui.FAILSAFE = True   # slam mouse to a corner to abort
pyautogui.PAUSE = 0.0       # we pace actions ourselves

VISION_MODELS = ["gemini-flash-latest", "gemini-3.5-flash", "gemini-flash-lite-latest", "gemini-2.5-flash"]

# Words that mark a step as sensitive → require explicit user approval.
SENSITIVE_HINTS = (
    "delete", "remove", "uninstall", "format", "purchase", "buy", "pay", "order",
    "send", "post", "publish", "transfer", "confirm order", "place order",
    "password", "sign in", "log in", "checkout", "wipe", "erase", "shutdown",
    "restart", "factory reset", "empty trash", "empty recycle",
)

# Actions that never need the physical mouse/keyboard when they target a ref.
HEADLESS_ACTIONS = {"click", "toggle", "check", "uncheck", "select", "expand", "collapse", "set_value"}

SYSTEM_PROMPT = """You are {label}, an agent operating a {os_name} computer. Other agents may be working
on the same desktop at the same time in their own windows — never touch a window someone else claimed.

Each turn you get: the user's goal, the list of open windows (with who claimed each), and — once you
picked a window — an ELEMENT LIST of that window from the {os_name} accessibility tree plus a picture of ONLY that
window ({img_w}x{img_h} px). Before you pick a window you get a picture of the whole screen.

Element refs look like "@k3f9q2xa:e12". Use the exact ref from the LATEST list; refs from older lists are
rejected as STALE_REF. Braces show what an element supports, e.g. {{invoke,value}}.

Return ONLY a JSON object (no prose, no markdown):
{{
  "reasoning": "one short sentence on what you see and the plan",
  "actions": [
    {{
      "action": "use_window | launch | click | double_click | right_click | set_value | type | toggle | check | uncheck | select | expand | collapse | key | scroll | drag | wait | done | fail",
      "hwnd": <int, for use_window>,
      "ref": "<element ref, for element actions>",
      "x": <int, picture pixel, only when no ref fits>, "y": <int>, "x2": <int, drag end>, "y2": <int>,
      "text": "<app name for launch; text for set_value/type>",
      "keys": "<'enter','esc','tab' OR combo like {combo_examples}>",
      "amount": <int scroll clicks (+ up / - down), or wait seconds>,
      "sensitive": <true if destructive/irreversible/financial/auth-related>,
      "speak": "<optional short status for the user>"
    }}
  ]
}}

Rules:
- First pick your window: use_window with an unclaimed hwnd, or launch the app (it is claimed for you).
  Launch a NEW window if the one you need is claimed by another agent.
- PREFER ref actions. click/toggle/select/expand/set_value on a ref run in the background without
  moving the mouse — fast and they don't disturb other agents.
- set_value REPLACES a field's text (best for search boxes and forms). type adds text at the caret.
  After set_value in a search/address box, send key "enter" if the app needs it.
- key, drag, pixel clicks and type without a ref use the real keyboard/mouse; keep them few.
- Up to 5 actions per turn. End the batch after anything whose result you must SEE.
- Mark "sensitive": true when the action deletes, sends, publishes, purchases, signs in or is hard to undo.
- "done" when the goal is achieved (summary in "speak"); "fail" if stuck (why in "speak").
"""


def _keys(combo: str) -> list[str]:
    alias = {"return": "enter", "escape": "esc", "windows": "win", "control": "ctrl", "del": "delete"}
    if IS_MAC:
        alias.update({"cmd": "command", "win": "command", "windows": "command", "super": "command",
                      "meta": "command", "opt": "option", "alt": "option"})
    return [alias.get(k.strip().lower(), k.strip().lower()) for k in str(combo or "").split("+") if k.strip()]


class ComputerAgent:
    """Stateless front door; all per-agent state lives in DesktopSession."""

    def __init__(self):
        self._client = None
        self._model = None
        self.screen_w, self.screen_h = pyautogui.size()

    def _ensure_client(self):
        if self._client is None:
            if not config.GOOGLE_GEMINI_API_KEY:
                raise RuntimeError("GOOGLE_GEMINI_API_KEY is required for computer control.")
            self._client = genai.Client(api_key=config.GOOGLE_GEMINI_API_KEY)

    # ------------------------------------------------------------ perception

    def _look_sync(self, s: dc.DesktopSession) -> dict:
        """Windows list + (window picture and refs | whole-screen picture)."""
        wins = hub.windows()
        lines = []
        for w in wins[:25]:
            who = ("YOURS" if w["hwnd"] == s.hwnd else
                   f"claimed by {w['claimed_by']}" if w["claimed_by"] else "free")
            lines.append(f"hwnd {w['hwnd']}: '{w['title']}'{' (minimized)' if w['minimized'] else ''} — {who}")
        out = {"windows": "\n".join(lines) or "(no app windows open)", "tree": "", "origin": (0, 0)}
        if s.hwnd and dc.is_window(s.hwnd):
            try:
                out["tree"] = s.snapshot_sync()
            except DesktopError as e:
                out["tree"] = f"({e})"
            img = dc.capture_window(s.hwnd)
            l, t, _, _ = dc.window_rect(s.hwnd)
            out["origin"] = (l, t)
        else:
            s.hwnd = 0
            img = pyautogui.screenshot()
            if IS_MAC and img.width != self.screen_w:
                # Retina: the grab is in pixels, the mouse works in points.
                img = img.resize((self.screen_w, self.screen_h))
        out["jpeg"], out["scale"] = dc.jpeg(img)
        out["img_w"], out["img_h"] = int(img.width / out["scale"]), int(img.height / out["scale"])
        return out

    async def _plan(self, s: dc.DesktopSession, goal: str, history: list) -> tuple[dict, dict]:
        self._ensure_client()
        look = await s.call(self._look_sync, s)
        prompt = SYSTEM_PROMPT.format(
            label=s.label, img_w=look["img_w"], img_h=look["img_h"], os_name=OS_NAME,
            combo_examples="'cmd+s','cmd+q' (macOS: cmd, not ctrl, for shortcuts)" if IS_MAC else "'ctrl+s','alt+f4'")
        recent = "\n".join(history[-10:]) if history else "(none yet)"
        tree = look["tree"] or "(no window picked yet — use_window or launch)"
        contents = [
            types.Part.from_bytes(data=look["jpeg"], mime_type="image/jpeg"),
            (f"USER GOAL: {goal}\n\nOPEN WINDOWS:\n{look['windows']}\n\nYOUR WINDOW'S ELEMENTS:\n{tree}\n\n"
             f"Actions already taken:\n{recent}\n\nReturn the next action batch as JSON."),
        ]
        last_err = None
        for model in ([self._model] if self._model else []) + [m for m in VISION_MODELS if m != self._model]:
            try:
                resp = await self._client.aio.models.generate_content(
                    model=model, contents=contents,
                    config=types.GenerateContentConfig(system_instruction=prompt, temperature=0.1,
                                                       response_mime_type="application/json"),
                )
                self._model = model
                plan = json.loads((resp.text or "").strip())
                if isinstance(plan, list):
                    plan = {"actions": plan}
                if "actions" not in plan and plan.get("action"):
                    plan["actions"] = [plan]
                return plan, look
            except Exception as e:
                last_err = e
                continue
        raise RuntimeError(f"Vision planning failed: {last_err}")

    # ---------------------------------------------------------------- acting

    def _to_screen(self, look: dict, x, y) -> tuple[int, int]:
        ox, oy = look["origin"]
        sc = look["scale"]
        return int(ox + int(x) * sc), int(oy + int(y) * sc)

    async def _physical(self, s: dc.DesktopSession, fn):
        """Run `fn` with the real mouse/keyboard: take the lock, bring this
        agent's window forward, act, release."""
        await hub.input.acquire(s.key)
        try:
            def go():
                if s.hwnd:
                    dc.bring_to_front(s.hwnd)
                return fn()
            return await s.call(go)
        finally:
            hub.input.release()

    def _ghost(self, s: dc.DesktopSession, x: int, y: int, click: bool = True):
        desktop_overlay.cursor(s.key, x, y, s.color, s.label)
        if click:
            desktop_overlay.ripple(x, y, s.color)

    async def _launch(self, s: dc.DesktopSession, name: str) -> str:
        """Start an app and claim ITS new window. Launches take turns so two
        agents starting apps at the same moment never swap windows."""
        await hub.launching.acquire(s.key, timeout=60)
        try:
            return await self._launch_locked(s, name)
        finally:
            hub.launching.release()

    async def _launch_locked(self, s: dc.DesktopSession, name: str) -> str:
        before = {w["hwnd"] for w in dc.list_top_windows()}
        registry = getattr(config, "APP_REGISTRY", {}) or {}
        exe = registry.get(name.lower())
        if not exe:
            for k, v in registry.items():
                if name.lower() in k:
                    exe = v
                    break
        started = False
        if IS_MAC:
            from core import desktop_mac
            started = await asyncio.to_thread(desktop_mac.launch, exe or name)
            exe = "" if not started else exe
        elif exe:
            try:
                if exe.startswith(("ms-", "http")):
                    await asyncio.create_subprocess_exec("cmd", "/c", "start", "", exe)
                else:
                    await asyncio.get_running_loop().run_in_executor(None, lambda: os.startfile(exe))
                started = True
            except Exception as e:
                log.info(f"launch via registry failed for {name}: {e}")
        if not started and IS_MAC:
            def spotlight():
                pyautogui.hotkey("command", "space")
                pyautogui.sleep(0.6)
                pyautogui.write(name, interval=0.01)
                pyautogui.sleep(0.8)
                pyautogui.press("enter")
            await hub.input.acquire(s.key)
            try:
                await s.call(spotlight)
            finally:
                hub.input.release()
        elif not started:
            def start_menu():
                pyautogui.press("win")
                pyautogui.sleep(0.7)
                pyautogui.write(name, interval=0.01)
                pyautogui.sleep(0.8)
                pyautogui.press("enter")
            await hub.input.acquire(s.key)
            try:
                await s.call(start_menu)
            finally:
                hub.input.release()

        words = {w for w in (name.lower(), os.path.splitext(os.path.basename(exe or ""))[0].lower()) if w}
        if "calc" in words:
            words.add("calculator")

        def matches(w):
            title = w["title"].lower()
            proc = dc.process_name(w["pid"])
            return any(x in title or x in proc for x in words)

        fallback = None
        for i in range(40):  # up to ~10 s for the new window
            await asyncio.sleep(0.25)
            fresh = [w for w in dc.list_top_windows() if w["hwnd"] not in before and w["hwnd"] not in hub.claims]
            hit = next((w for w in fresh if matches(w)), None)
            if hit is None and fresh and i >= 12:
                fallback = fallback or fresh[0]   # after 3 s accept an unmatched new window
                hit = fallback
            if hit:
                s.use_window(hit["hwnd"])
                return f"launched '{hit['title']}' (hwnd {hit['hwnd']}) and claimed it"
        return f"started {name} but saw no new window — if it reused an existing one, pick it with use_window"

    async def _act(self, s: dc.DesktopSession, step: dict, look: dict) -> tuple[float, str]:
        """Execute one action. Returns (settle seconds, how it ran)."""
        a = str(step.get("action") or "").lower()
        ref = step.get("ref")
        text = str(step.get("text") or "")

        if a == "use_window":
            await s.call(s.use_window, int(step.get("hwnd") or 0))
            return 0.1, "claimed window"
        if a == "launch":
            return 0.5, await self._launch(s, text)
        if a == "wait":
            await asyncio.sleep(min(float(step.get("amount") or 1), 8))
            return 0.0, "waited"

        if not s.hwnd and a not in ("key",):
            raise DesktopError("NO_WINDOW", "pick a window first (use_window or launch)")

        # ── ref actions: headless first ─────────────────────────────────────
        if ref:
            el = await s.call(s.resolve, ref)
            self._ghost(s, el["x"], el["y"], click=a not in ("set_value", "type"))
            if a in HEADLESS_ACTIONS:
                ok = await s.call(dc.headless, el, a, text)
                if ok:
                    return 0.25, "headless"
            elif a == "type" and "value" in el["actions"]:
                if await s.call(dc.headless, el, "append_value", text):
                    return 0.25, "headless"
            # fall back to real input on the element's centre
            x, y = el["x"], el["y"]

            def real():
                if a == "double_click":
                    pyautogui.doubleClick(x, y)
                elif a == "right_click":
                    pyautogui.rightClick(x, y)
                else:
                    pyautogui.click(x, y)
                    if a in ("set_value", "type"):
                        if a == "set_value":
                            pyautogui.hotkey(MOD, "a")
                        self._type_sync(text)
            await self._physical(s, real)
            return 0.3, "real input"

        # ── pixel / keyboard actions: physical ──────────────────────────────
        if a in ("click", "double_click", "right_click"):
            x, y = self._to_screen(look, step.get("x", 0), step.get("y", 0))
            self._ghost(s, x, y)
            fn = {"click": pyautogui.click, "double_click": pyautogui.doubleClick,
                  "right_click": pyautogui.rightClick}[a]
            await self._physical(s, lambda: fn(x, y))
            return 0.3, "real input"
        if a in ("type", "set_value"):
            await self._physical(s, lambda: self._type_sync(text))
            return 0.35, "real input"
        if a == "key":
            keys = _keys(step.get("keys") or text)
            if keys:
                await self._physical(s, lambda: pyautogui.hotkey(*keys) if len(keys) > 1 else pyautogui.press(keys[0]))
            return (0.6 if "enter" in keys or "win" in keys else 0.15), "real input"
        if a == "scroll":
            amt = int(step.get("amount") or -3)
            if step.get("x") is not None:
                x, y = self._to_screen(look, step.get("x", 0), step.get("y", 0))
            else:
                l, t, r, b = dc.window_rect(s.hwnd)
                x, y = (l + r) // 2, (t + b) // 2
            self._ghost(s, x, y, click=False)
            await self._physical(s, lambda: pyautogui.scroll(amt * (4 if IS_MAC else 120), x=x, y=y))
            return 0.25, "real input"
        if a == "drag":
            x, y = self._to_screen(look, step.get("x", 0), step.get("y", 0))
            x2, y2 = self._to_screen(look, step.get("x2", step.get("x", 0)), step.get("y2", step.get("y", 0)))
            self._ghost(s, x2, y2, click=False)

            def drag():
                pyautogui.moveTo(x, y, 0.15)
                pyautogui.dragTo(x2, y2, 0.4, button="left")
            await self._physical(s, drag)
            return 0.3, "real input"
        raise DesktopError("UNKNOWN_ACTION", f"'{a}' isn't a supported action")

    @staticmethod
    def _type_sync(text: str):
        if not text:
            return
        if text.isascii():
            pyautogui.write(text, interval=0.006)
            return
        # Non-ASCII (Sinhala, emoji, accents): paste through the clipboard.
        if IS_MAC:
            try:
                import pyperclip
                old = pyperclip.paste()
                pyperclip.copy(text)
                pyautogui.hotkey("command", "v")
                pyautogui.sleep(0.15)
                pyperclip.copy(old or "")
            except Exception:
                pyautogui.write(text, interval=0.006)
            return
        try:
            import uiautomation as uia
            old = uia.GetClipboardText()
            uia.SetClipboardText(text)
            pyautogui.hotkey("ctrl", "v")
            pyautogui.sleep(0.15)
            uia.SetClipboardText(old or "")
        except Exception:
            pyautogui.write(text, interval=0.006)

    def _is_sensitive(self, step: dict) -> bool:
        if step.get("sensitive"):
            return True
        blob = f"{step.get('reasoning', '')} {step.get('text', '')} {step.get('speak', '')}".lower()
        return any(h in blob for h in SENSITIVE_HINTS)

    # ------------------------------------------------------------------- run

    async def run(self, goal: str, max_steps: int = 25, on_event=None) -> str:
        """Drive the desktop toward `goal` for the current agent. Returns a summary."""
        key, label, color = dc.current_actor()
        s = hub.session(key, label, color)
        if s.busy:
            return f"{s.label} is already controlling the computer on another task."
        s.busy = True

        async def emit(kind, text):
            if on_event:
                try:
                    await on_event(kind, text)
                except Exception:
                    pass

        try:
            from core.web_server import request_confirmation
        except Exception:
            request_confirmation = None

        history: list[str] = []
        if IS_MAC:
            from core import desktop_mac
            hint = desktop_mac.permission_hint()
            if hint:
                desktop_mac.request_permissions()
                history.append(hint)
                await emit("status", hint)
        await emit("status", f"Taking control of the computer to: {goal}")
        desktop_overlay.show(s.key)

        try:
            actions_done = 0
            empty = 0
            while actions_done < max_steps:
                try:
                    plan, look = await self._plan(s, goal, history)
                except Exception as e:
                    await emit("error", f"Vision failed: {e}")
                    return f"I couldn't analyse the screen: {e}"

                reasoning = plan.get("reasoning", "")
                batch = plan.get("actions") or []
                if not batch:
                    empty += 1
                    history.append("planner returned no actions")
                    if empty >= 3:
                        return "I got stuck working out the next step on screen."
                    continue

                acted = False
                for step in batch:
                    if actions_done >= max_steps:
                        break
                    action = str(step.get("action") or "")
                    await emit("step", f"[{actions_done + 1}] {action.upper()} — {step.get('speak') or reasoning}")

                    if action in ("done", "fail"):
                        if acted:
                            history.append(f"{action} claimed after unverified steps — re-checking the screen")
                            break
                        msg = step.get("speak") or ("Task complete." if action == "done"
                                                     else "I wasn't able to complete that.")
                        await emit(action, msg)
                        return msg

                    if self._is_sensitive(step):
                        desc = step.get("speak") or reasoning or f"{action} action"
                        if not request_confirmation:
                            await emit("error", "Sensitive action needs approval but the app is unavailable.")
                            return "That step is sensitive and I couldn't reach you for approval."
                        await emit("await_confirm", f"Awaiting approval: {desc}")
                        approved = await request_confirmation(
                            f"{s.label} wants to perform a sensitive action:\n\n{desc}\n\nAllow it?")
                        if not approved:
                            await emit("denied", "Action denied by user.")
                            history.append(f"{action} — DENIED by user, find another way")
                            break

                    if step.get("speak"):
                        await emit("say", step["speak"])
                    try:
                        settle, how = await self._act(s, step, look)
                    except DesktopError as e:
                        history.append(f"{action} {step.get('ref') or ''} → {e}")
                        await emit("step", f"↻ {e}")
                        break  # replan with a fresh look
                    except Exception as e:
                        await emit("error", f"Action failed: {e}")
                        history.append(f"{action} FAILED ({e})")
                        break

                    detail = step.get("ref") or step.get("text") or step.get("keys") or step.get("hwnd") or ""
                    history.append(f"{action} {detail} ({how}) — {step.get('speak') or reasoning}")
                    actions_done += 1
                    acted = True
                    await asyncio.sleep(settle)

                await asyncio.sleep(0.3)

            await emit("error", "Reached step limit.")
            return "I reached my action limit before finishing — the task may be partly done."
        finally:
            desktop_overlay.hide(s.key)
            s.busy = False
            hub.end(s.key)


# module-level singleton. Every caller (control_computer, agents, teams, Canto Design, the pet)
# goes through `computer_agent`, so swapping it here upgrades all of them to the live engine
# (core/live/engine.py: streamed plans, settle-based waits, user-wins controls). The classic
# turn-based loop stays available as a fallback (config.LIVE_CONTROL = False).
classic_computer_agent = ComputerAgent()


def _make_agent():
    if getattr(config, "LIVE_CONTROL", True):
        try:
            from core.live.engine import LiveComputerAgent
            return LiveComputerAgent()
        except Exception as e:  # pragma: no cover - keep computer use working whatever happens
            log.warning(f"Live computer control unavailable, using the classic loop: {e}")
    return classic_computer_agent


class _AgentProxy:
    """Picks the engine on first use, so importing core.live.engine first never
    leaves callers on the classic loop (the two modules import each other)."""

    _real = None

    def _get(self):
        if _AgentProxy._real is None:
            _AgentProxy._real = _make_agent()
        return _AgentProxy._real

    def __getattr__(self, name):
        return getattr(self._get(), name)


computer_agent = _AgentProxy()
