"""
CantoWork Agent — Browser-Use Skill
Autonomous browser automation powered by the open-source browser-use agent
(https://github.com/browser-use/browser-use), wrapped in a CantoWork skill.

CantoWork hands the browser-use agent ONE natural-language task ("go to site X,
click Y, extract Z") and the agent drives the user's Chrome on its own —
navigation, clicking, typing, form filling, extraction. browser-use also
outlines the interactive elements it sees directly on the page.

The classic CantoWork UI upgrades are preserved on top of browser-use:
  - a pulsing BLUE GLOW frames the page while CantoWork is in control
  - a dedicated CantoWork CURSOR follows every mouse move and shows a ripple
    on each click (browser-use dispatches its mouse actions through CDP,
    which fires trusted DOM events — the visual cursor simply listens)

Routing: plain fact lookups go to 'default_web_search' first. This skill is
for visible, multi-step browser work (or when 'default_web_search' fails).
"""

import asyncio
import os
import sys

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger
import config

log = get_logger(__name__)

# Injected into every page the agent works on (idempotent).
CANTO_UI_SCRIPT = r"""
(() => {
  if (window.__cantoInstalled) return;
  window.__cantoInstalled = true;

  const install = () => {
    if (!document.documentElement) { setTimeout(install, 30); return; }
    if (document.getElementById('__canto_glow')) return;

    const style = document.createElement('style');
    style.id = '__canto_style';
    style.textContent = `
      #__canto_glow{position:fixed;inset:0;pointer-events:none;z-index:2147483645;
        animation:__cantoPulse 2.4s ease-in-out infinite;}
      @keyframes __cantoPulse{
        0%,100%{box-shadow:inset 0 0 70px 14px rgba(0,150,255,.55),inset 0 0 140px 34px rgba(0,80,255,.2)}
        50%{box-shadow:inset 0 0 110px 28px rgba(0,180,255,.75),inset 0 0 190px 55px rgba(0,110,255,.3)}}
      #__canto_cursor{position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;
        transition:transform .16s cubic-bezier(.2,.7,.3,1);transform:translate(-200px,-200px);
        filter:drop-shadow(0 0 6px rgba(0,160,255,.8));}
      .__canto_ripple{position:fixed;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;
        border:2px solid rgba(0,170,255,.95);background:rgba(0,150,255,.18);
        z-index:2147483646;pointer-events:none;animation:__cantoRipple .4s ease-out forwards;}
      @keyframes __cantoRipple{from{transform:scale(.35);opacity:1}to{transform:scale(1.7);opacity:0}}
    `;
    document.documentElement.appendChild(style);

    const glow = document.createElement('div');
    glow.id = '__canto_glow';
    document.documentElement.appendChild(glow);

    const cur = document.createElement('div');
    cur.id = '__canto_cursor';
    cur.innerHTML = `<svg width="24" height="24" viewBox="0 0 24 24">
      <path d="M4 2 L4 19 L8.5 15.2 L11.5 21.5 L14 20.3 L11 14 L17 14 Z"
        fill="#eaf6ff" stroke="#00a6ff" stroke-width="1.4" stroke-linejoin="round"/></svg>`;
    document.documentElement.appendChild(cur);

    const move = (x, y) => { cur.style.transform = `translate(${x - 3}px, ${y - 2}px)`; };
    const ripple = (x, y) => {
      const r = document.createElement('div');
      r.className = '__canto_ripple';
      r.style.left = x + 'px'; r.style.top = y + 'px';
      document.documentElement.appendChild(r);
      setTimeout(() => r.remove(), 450);
    };
    window.__cantoMoveCursor = move;
    window.__cantoClickFx = ripple;

    // browser-use drives the mouse through CDP, which fires trusted DOM mouse
    // events — the CantoWork cursor just follows them, no coordination needed.
    document.addEventListener('mousemove', (e) => move(e.clientX, e.clientY),
                              {capture: true, passive: true});
    document.addEventListener('mousedown', (e) => {
      move(e.clientX, e.clientY);
      ripple(e.clientX, e.clientY);
    }, true);
  };
  install();
  document.addEventListener('DOMContentLoaded', install);
})();
"""


class BrowserUseSkill(BaseSkill):
    """Autonomous browser agent (browser-use) wrapped as a CantoWork skill."""

    # Browser tasks can run for minutes. The orchestrator wraps execute() in
    # asyncio.wait_for(timeout=skill.timeout) — the 30s default would kill
    # every real browsing task.
    timeout = 900.0

    def __init__(self):
        self._browser = None
        self._llm = None
        self._fallback_llm = None
        self._progress_cb = None

    @property
    def name(self) -> str:
        return "browser_use"

    @property
    def description(self) -> str:
        return ("Autonomous interactive browser agent (browser-use). Use if 'default_web_search' fails, "
                "if the user asks to 'show work'/'open browser', or for multi-step web interactions "
                "(logging in, filling forms, clicking through sites). Pass ONE clear 'task' describing "
                "the full goal — the agent navigates, clicks and types on its own.")

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Autonomous browser agent running in the user's Chrome with a visible CantoWork cursor. "
                    "Give it ONE natural-language 'task' describing the whole goal (e.g. 'Go to X, open Y, "
                    "click Z and report what you find'). It navigates, clicks, types and extracts on its own "
                    "and returns a summary. It opens a real browser window on the user's screen, so use it "
                    "ONLY when the job needs interaction: logging in, clicking through a site, filling forms, "
                    "pages that need the user's session, or when the user asks to watch. NOT for research or "
                    "reading pages: default_web_search does that without a window (action='search' to find "
                    "pages, 'visit' with the URL to read one, 'research' for deep multi-source work)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "task": {
                            "type": "string",
                            "description": "Natural-language description of the full browser goal.",
                        },
                        "url": {
                            "type": "string",
                            "description": "Optional starting URL for the agent.",
                        },
                        "max_steps": {
                            "type": "integer",
                            "description": "Maximum agent steps before stopping (default 25).",
                        },
                        "use_profile": {
                            "type": "boolean",
                            "description": "Use the user's Chrome profile with saved logins (default true).",
                        },
                    },
                    "required": ["task"],
                },
            },
        }

    # ------------------------------------------------------------------ setup

    def _build_llms(self):
        """browser-use needs its own LLM. Gemini (vision + tool calling, free
        tier) is primary; OpenRouter is the fallback after Gemini exhausts
        its retries."""
        if self._llm is not None:
            return
        from browser_use import ChatGoogle

        if not config.GOOGLE_GEMINI_API_KEY:
            raise Exception(
                "GOOGLE_GEMINI_API_KEY is not set — the browser agent needs a Gemini key "
                "to see and drive pages.")

        os.environ.setdefault("GOOGLE_API_KEY", config.GOOGLE_GEMINI_API_KEY)
        try:
            self._llm = ChatGoogle(model="gemini-2.5-flash", api_key=config.GOOGLE_GEMINI_API_KEY)
        except TypeError:
            # Older/newer signature without explicit api_key — env var covers it.
            self._llm = ChatGoogle(model="gemini-2.5-flash")

        if config.OPENROUTER_API_KEY:
            try:
                from browser_use import ChatOpenRouter
                os.environ.setdefault("OPENROUTER_API_KEY", config.OPENROUTER_API_KEY)
                try:
                    self._fallback_llm = ChatOpenRouter(
                        model=config.OPENROUTER_MODEL or "openrouter/free",
                        api_key=config.OPENROUTER_API_KEY)
                except TypeError:
                    self._fallback_llm = ChatOpenRouter(
                        model=config.OPENROUTER_MODEL or "openrouter/free")
            except Exception as e:
                log.warning(f"browser-use fallback LLM unavailable: {e}")
                self._fallback_llm = None

    @staticmethod
    def _chrome_running() -> bool:
        """True if any chrome.exe process is alive. A running Chrome holds an
        exclusive lock on its profile, so copying it would fail (and the copy
        of a multi-GB profile blocks for minutes before failing)."""
        try:
            import psutil
            return any((p.info.get("name") or "").lower() in ("chrome.exe", "google chrome")
                       for p in psutil.process_iter(["name"]))
        except Exception:
            return False

    @staticmethod
    def _redirect_temp_off_c():
        """browser-use copies the ENTIRE Chrome profile into
        tempfile.mkdtemp() — on this machine that lands on the nearly-full
        C: and dies with WinError 112 (leaving ~1 GB of junk behind). Point
        the process temp dir at D: for both in-process tempfile calls and
        the Chrome child process. No-op if D: is unavailable."""
        import tempfile
        if os.name != "nt" and not os.environ.get("CANTO_BROWSER_TEMP"):
            return                             # D: is a Windows-only idea
        root = os.environ.get("CANTO_BROWSER_TEMP", r"D:\browser-use-temp")
        try:
            os.makedirs(root, exist_ok=True)
            tempfile.tempdir = root            # in-process mkdtemp/gettempdir
            os.environ["TMP"] = root           # Chrome scratch space
            os.environ["TEMP"] = root
        except Exception as e:
            log.debug(f"Temp redirect to D: skipped: {e}")
            return

        # Every launch leaves a ~1 GB profile copy behind in a fresh mkdtemp
        # dir — purge stale ones (>24 h) so the scratch drive never fills up.
        import shutil
        import time
        cutoff = time.time() - 24 * 3600
        try:
            for entry in os.listdir(root):
                if not entry.startswith(("browser-use-user-data-dir-",
                                         "browser-use-downloads-")):
                    continue
                path = os.path.join(root, entry)
                try:
                    if os.path.getmtime(path) < cutoff:
                        shutil.rmtree(path, ignore_errors=True)
                except Exception:
                    continue
        except Exception:
            pass

    async def _ensure_browser(self, use_profile: bool = True):
        """Launch a browser for browser-use. Tries the user's real Chrome
        profile first (saved logins) — but only when Chrome is NOT running,
        because the profile is locked (and huge) while it is open. Then
        Chrome with a fresh profile, then managed Chromium.

        The Browser() constructor does heavy sync work (profile copying), so
        it runs in a worker thread to keep the event loop — and therefore
        every API request — responsive."""
        if self._browser is not None:
            return
        from browser_use import Browser

        self._redirect_temp_off_c()

        chrome_path = None
        if sys.platform == "darwin":
            chrome_paths = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        else:
            chrome_paths = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                            os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"))
        for path in chrome_paths:
            if os.path.exists(path):
                chrome_path = path
                break

        base_kwargs = dict(
            headless=False,
            window_size={"width": 1280, "height": 800},
            highlight_elements=True,   # browser-use outlines the elements it can interact with
            keep_alive=True,           # keep tabs alive between CantoWork calls
            wait_between_actions=0.4,
        )

        candidates = []
        if chrome_path and use_profile:
            if self._chrome_running():
                log.info("Chrome is running — its profile is locked; "
                         "launching with a fresh profile instead.")
            else:
                user_data_dir = (os.path.expanduser("~/Library/Application Support/Google/Chrome")
                                 if sys.platform == "darwin" else
                                 os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\User Data"))
                candidates.append(("user Chrome profile",
                                   dict(base_kwargs, executable_path=chrome_path,
                                        user_data_dir=user_data_dir, profile_directory="Default")))
        if chrome_path:
            candidates.append(("user Chrome (fresh profile)",
                               dict(base_kwargs, executable_path=chrome_path)))
        candidates.append(("managed Chromium (fresh profile)", dict(base_kwargs)))

        last_err = None
        for label, kwargs in candidates:
            browser = None
            try:
                # Constructor is sync + heavy (profile copy) — never run it on
                # the event loop, and treat a constructor failure like any
                # launch failure so the next candidate gets a chance.
                browser = await asyncio.to_thread(Browser, **kwargs)
                await browser.start()
                self._browser = browser
                log.info(f"=== browser-use launched via {label} ===")
                await self._inject_canto_ui(new_document=True)
                return
            except Exception as e:
                last_err = e
                log.warning(f"Browser launch via {label} failed: {e}")
                if browser is not None:
                    try:
                        await browser.stop()
                    except Exception:
                        pass
        raise Exception(
            f"Could not launch any browser: {last_err}. "
            "If Chromium is missing, run: browser-use install")

    # ------------------------------------------------------- CantoWork UI (CDP)

    async def _inject_canto_ui(self, new_document: bool = True):
        """Install the blue glow + CantoWork cursor into the focused page."""
        if not self._browser:
            return
        try:
            cdp = await self._browser.get_or_create_cdp_session()
            client, sid = cdp.cdp_client, cdp.session_id
            if new_document:
                try:
                    # Survives future navigations inside this tab.
                    await client.send.Page.addScriptToEvaluateOnNewDocument(
                        params={"source": CANTO_UI_SCRIPT}, session_id=sid)
                except Exception:
                    pass
            await client.send.Runtime.evaluate(
                params={"expression": CANTO_UI_SCRIPT}, session_id=sid)
        except Exception as e:
            log.debug(f"CantoWork UI injection skipped: {e}")

    async def _on_step_start(self, agent):
        """Runs before every agent step: keep the glow/cursor alive on the
        page the agent is looking at now, and report progress to the UI."""
        try:
            await self._inject_canto_ui(new_document=False)
        except Exception:
            pass
        cb = self._progress_cb
        if not cb:
            return
        try:
            step_no = 0
            try:
                step_no = len(agent.history.model_actions())
            except Exception:
                pass
            url = ""
            try:
                url = await agent.browser_session.get_current_page_url() or ""
            except Exception:
                pass
            await cb(f"Browser step {step_no + 1}{(' — ' + url[:80]) if url else ''}")
        except Exception:
            pass

    # ---------------------------------------------------------------- execute

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        task = str(kwargs.get("task") or kwargs.get("query") or "").strip()
        url = str(kwargs.get("url") or "").strip()
        try:
            max_steps = max(3, int(kwargs.get("max_steps") or 25))
        except (TypeError, ValueError):
            max_steps = 25
        use_profile = bool(kwargs.get("use_profile", True))

        if not task:
            return SkillResult(success=False, data="",
                               error="browser_use needs a 'task' describing what to accomplish in the browser.")

        try:
            import browser_use  # noqa: F401
        except ImportError:
            return SkillResult(success=False, data="",
                               error="The 'browser-use' package is not installed. Run: pip install browser-use")

        try:
            self._progress_cb = progress_callback
            self._build_llms()
            await self._ensure_browser(use_profile)

            from browser_use import Agent
            full_task = f"Start at this URL: {url}\n{task}" if url else task

            agent_kwargs = dict(
                task=full_task,
                llm=self._llm,
                browser=self._browser,
            )
            if self._fallback_llm is not None:
                agent_kwargs["fallback_llm"] = self._fallback_llm
            agent = Agent(**agent_kwargs)

            if progress_callback:
                await progress_callback("Taking control of the browser — you can watch me work.")

            history = await agent.run(max_steps=max_steps, on_step_start=self._on_step_start)
            return self._build_result(task, history)

        except Exception as e:
            log.error(f"browser-use error: {e}")
            return SkillResult(success=False, data="", error=str(e))

    # ----------------------------------------------------------------- result

    def _build_result(self, task: str, history) -> SkillResult:
        """Convert the browser-use AgentHistory into a CantoWork SkillResult."""
        done, successful, final, urls, content = False, False, "", [], ""
        errors: list = []
        if history is not None:
            try:
                done = bool(history.is_done())
            except Exception:
                pass
            try:
                successful = bool(history.is_successful())
            except Exception:
                pass
            try:
                final = str(history.final_result() or "")
            except Exception:
                pass
            try:
                urls = list(dict.fromkeys(history.urls() or []))
            except Exception:
                pass
            try:
                content = "\n".join(c for c in (history.extracted_content() or []) if c)[:3000]
            except Exception:
                pass
            try:
                errors = [str(e) for e in (history.errors() or []) if e][:5]
            except Exception:
                pass

        if done and successful:
            status = "completed successfully"
        elif done:
            status = "completed without a clear success signal"
        else:
            status = "stopped before finishing (max steps or error)"

        parts = [f"Task: {task}", f"Status: {status}."]
        if final:
            parts.append(f"Result:\n{final[:3000]}")
        if urls:
            parts.append("Visited: " + ", ".join(urls[:10]))
        if content:
            parts.append(f"Extracted content:\n{content}")
        if errors:
            parts.append("Errors encountered:\n- " + "\n- ".join(e[:200] for e in errors))

        return SkillResult(
            success=bool(done),
            data="\n\n".join(parts),
            error=None if done else "The browser agent stopped before completing the task.",
            metadata={"successful": successful, "urls": urls[:10]},
        )

    # ---------------------------------------------------------------- cleanup

    async def cleanup(self):
        if self._browser:
            try:
                await self._browser.stop()
            except Exception:
                pass
            self._browser = None
