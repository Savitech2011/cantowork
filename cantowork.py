"""
CantoWork — desktop app launcher.

Runs the full CantoWork backend (orchestrator + FastAPI on :5000) in a
background thread and renders the app pages (ui/web_hud/static) in a
frameless pywebview desktop window on the main thread.

Usage:
    python cantowork.py                # desktop app, maximized window
    python cantowork.py --windowed     # 1440x900 window
    python cantowork.py --fullscreen   # kiosk-style fullscreen
    python cantowork.py --voice        # legacy always-on Gemini Live voice (off by default;
                                        # the app's voice mode opens the mic only when you click it)
    python cantowork.py --nointro      # skip the launch cinematic
    python cantowork.py --handoff cantowork://auth?code=...   # sign-in link from the website

Sign-in is a CantoWork online account (core.cloud_account): the website signs
you in and hands the session over with a cantowork:// link, and the app stays
signed in after that. Accounts made before online sign-in can still be opened
from the sign-in window ("Use a local account").
"""

import asyncio
import os
import socket
import sys
import threading
import time

# WebView2 pauses animation and timers in windows it thinks nobody can see, and blocks
# sound until the page is clicked. The pet's companion page lives in a parked window,
# draws the orb and screen ink for see-through windows and speaks answers, so it needs
# to run at full speed and play audio on its own.
_wv2_flags = ("--disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows"
              " --autoplay-policy=no-user-gesture-required")   # the pet speaks without being clicked first
if _wv2_flags not in os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", ""):
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = (os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "") + " " + _wv2_flags).strip()

# Load the system's MSVC runtime before the pet's `winrt` package loads its old
# copy, or onnxruntime (Mem0) fails to load and freezes the app for ~a minute
# (see utils/osutil.preload_msvc_runtime).
if sys.platform == "win32":
    try:
        from utils.osutil import preload_msvc_runtime
        preload_msvc_runtime()
    except Exception:
        pass


def _background_crash_log():
    """A Windows sign-in start has no console: write anything that kills it before the normal
    log opens to <data>/logs/startup_error.log, so a missing Ctrl+Win hotkey can be traced."""
    if "--background" not in sys.argv:
        return
    import traceback

    def _hook(et, ev, tb):
        try:
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "logs")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "startup_error.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " background start crashed\n")
                f.write("".join(traceback.format_exception(et, ev, tb)) + "\n")
        except Exception:
            pass
    sys.excepthook = _hook


_background_crash_log()


def _wait_for_network(max_s: float = 90.0) -> None:
    """At Windows sign-in the network often isn't up yet; the saved-session check and the core
    need it, so a too-early start used to give up for good. Wait (up to ~90 s) before starting."""
    end = time.time() + max_s
    while time.time() < end:
        for host in (("cantowork.vercel.app", 443), ("1.1.1.1", 53)):
            try:
                socket.create_connection(host, timeout=3).close()
                return
            except OSError:
                pass
        time.sleep(3)


def _mac_frozen_bootstrap():
    """CantoWork.app carries its own libmagic (WhatsApp attachments) and its
    database; point python-magic at them before anything imports it."""
    base = getattr(sys, "_MEIPASS", "")
    # Python's built-in web servers (our sign-in page server, the cantowork:// link
    # listener, pywebview's file server) call socket.getfqdn() when they start. On a
    # Mac that resolves this computer's name over Bonjour/mDNS, and macOS then asks
    # "Allow CantoWork to find devices on local networks?" before the user did
    # anything. Every server here is loopback-only, so answer "localhost" for those.
    import socket as _socket
    _getfqdn = _socket.getfqdn

    def _quiet_getfqdn(name=""):
        if str(name).strip().lower() in ("", "0.0.0.0", "127.0.0.1", "::1", "::", "localhost"):
            return "localhost"
        return _getfqdn(name)
    _socket.getfqdn = _quiet_getfqdn
    # A frozen Python on macOS has no trusted-certificate list of its own: give
    # every library that uses Python's default SSL settings certifi's bundle.
    try:
        import certifi
        if os.path.isfile(certifi.where()):
            os.environ.setdefault("SSL_CERT_FILE", certifi.where())
            os.environ.setdefault("REQUESTS_CA_BUNDLE", certifi.where())
    except Exception:
        pass
    lib = next((p for p in (os.path.join(base, n) for n in ("libmagic.1.dylib", "libmagic.dylib"))
                if os.path.isfile(p)), "")
    if lib:
        import ctypes.util
        _find = ctypes.util.find_library
        ctypes.util.find_library = lambda name: lib if name == "magic" else _find(name)
    mgc = os.path.join(base, "magic.mgc")
    if os.path.isfile(mgc):
        os.environ.setdefault("MAGIC", mgc)
    # Finder starts apps with a bare PATH; add Homebrew's so node/npx/git/ffmpeg are found.
    path = os.environ.get("PATH", "")
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        if os.path.isdir(extra) and extra not in path.split(":"):
            path = f"{path}:{extra}" if path else extra
    os.environ["PATH"] = path
    try:                       # a Finder-launched app starts in "/", which is read-only
        if os.getcwd() == "/":
            os.chdir(os.path.expanduser("~"))
    except OSError:
        pass


if sys.platform == "darwin" and getattr(sys, "frozen", False):
    _mac_frozen_bootstrap()


def _fix_start_folder():
    """Windows starts sign-in apps (Run key, scheduled task) in C:\\Windows\\System32. Folders the
    app makes relative to where it started (remotion-project, …) then hit "Access is denied" and
    the core never comes up — so the Ctrl+Win hotkey was dead after every reboot (2026-12-17).
    A source run works from the project folder, as when it's opened by hand."""
    if "--run-python" in sys.argv[1:2]:
        return                                   # its script path may be relative to where it was started
    try:
        if not getattr(sys, "frozen", False):
            os.chdir(os.path.dirname(os.path.abspath(__file__)))
        elif sys.platform == "win32":
            windir = os.path.normcase(os.environ.get("WINDIR", r"C:\Windows"))
            if os.path.normcase(os.getcwd()).startswith(windir):
                os.chdir(os.path.expanduser("~"))
    except OSError:
        pass


_fix_start_folder()

# Script mode: the packaged app has no separate python.exe, so the workbench's
# run_python tool re-launches CantoWork as `CantoWork.exe --run-python file`.
if len(sys.argv) >= 3 and sys.argv[1] == "--run-python":
    import runpy
    for _fd, _name in ((1, "stdout"), (2, "stderr")):
        if getattr(sys, _name) is None:
            try:
                setattr(sys, _name, open(_fd, "w", encoding="utf-8", errors="replace", closefd=False))
            except OSError:
                pass
    _script = sys.argv[2]
    sys.argv = [_script] + sys.argv[3:]
    sys.path.insert(0, os.path.dirname(os.path.abspath(_script)))
    runpy.run_path(_script, run_name="__main__")
    sys.exit(0)

# Automation mode: Windows Task Scheduler starts `CantoWork --run-automations`
# when an automation is due while the app is closed (core/cron_wake.py).
if "--run-automations" in sys.argv:
    from core.cron_runner import main as _run_automations
    _code = _run_automations()
    sys.stdout.flush()
    os._exit(_code)     # agent start-up leaves helper threads; don't wait on them

from utils.osutil import BACKEND_PORT as _BACKEND_PORT  # 5000; 5055 on macOS (AirPlay owns 5000)
_orch = None
_loop = None
_use_voice = True
_backend_thread_ref = None
_backend_lock = threading.Lock()

_PICKER_TITLE = "CantoWork — ACCESS"
_INTRO_TITLE = "CantoWork — IGNITION"

_STATIC_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "ui", "web_hud", "static")


_static_base = None


def _static_url(page: str) -> str:
    """Serve the HUD's static folder on a private localhost port so the sign-in
    window can load ES modules (the 3D crew); file:// blocks them."""
    global _static_base
    if _static_base is None:
        import functools
        import http.server

        class _Static(http.server.SimpleHTTPRequestHandler):
            extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                              ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
                              ".svg": "image/svg+xml", ".json": "application/json"}

            def log_message(self, *a):
                pass

        try:
            srv = http.server.ThreadingHTTPServer(
                ("127.0.0.1", 0), functools.partial(_Static, directory=_STATIC_DIR))
            threading.Thread(target=srv.serve_forever, daemon=True, name="signin-static").start()
            _static_base = f"http://127.0.0.1:{srv.server_address[1]}"
        except OSError as e:
            print(f"[HUD] static server failed ({e}) — using file://")
            _static_base = ""
    return f"{_static_base}/{page}" if _static_base else os.path.join(_STATIC_DIR, page)


def _create_picker(api):
    """Sign-in window (login.html) — the login story starts here."""
    import webview
    webview.create_window(
        title=_PICKER_TITLE,
        url=_static_url("login.html"),
        width=980, height=680, min_size=(420, 600), background_color="#fbfaf7",
        js_api=api,
    )


def _find_window(title):
    import webview
    for w in list(webview.windows):
        if w.title == title:
            return w
    return None


def _port_is_free(port: int) -> bool:
    """True if nothing is listening on 127.0.0.1:port right now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _probe_instance(port: int, timeout: float = 1.5):
    """Ask whatever is on `port` who it is. Returns /api/instance's JSON, or
    None if nothing answers or it isn't a CantoWork backend."""
    import json as _json
    import urllib.request
    try:
        url = f"http://127.0.0.1:{port}/api/instance"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            data = _json.loads(r.read().decode("utf-8"))
        return data if isinstance(data, dict) and "instance" in data else None
    except Exception:
        return None


def _our_instance_id():
    """Our own backend's id. None until the backend thread has imported
    core.web_server (same module object, same process → same id)."""
    try:
        import core.web_server as ws
        return ws._INSTANCE_ID
    except Exception:
        return None


def _bind_failed() -> bool:
    try:
        import core.web_server as ws
        return bool(ws.SERVER_BIND_FAILED)
    except Exception:
        return False


def _reclaim_port(port: int) -> bool:
    """Terminate a leftover CantoWork backend still holding `port`.

    Deliberately conservative: only kills a process whose command line is
    recognisably this app (core.web_server / cantowork.py), so an
    unrelated dev server on 5000 is never touched.
    """
    try:
        import psutil
    except ImportError:
        return False

    def _is_ours(proc) -> bool:
        try:
            # an installed copy (any version) is CantoWork.exe
            if proc.name().lower() in ("cantowork.exe", "cantowork"):
                return True
            cmd = " ".join(proc.cmdline()).lower()
        except Exception:
            return False
        return "core.web_server" in cmd or "cantowork.py" in cmd

    victims = []
    try:
        for c in psutil.net_connections(kind="tcp"):
            if (c.pid and c.laddr and c.laddr.port == port
                    and c.status == psutil.CONN_LISTEN and c.pid != os.getpid()):
                victims.append(c.pid)
    except Exception:
        return False

    killed = False
    for pid in set(victims):
        try:
            p = psutil.Process(pid)
            if not _is_ours(p):
                print(f"[HUD] Port {port} is held by PID {pid} "
                      f"({p.name()}) — not a CantoWork process, leaving it alone.")
                continue
            print(f"[HUD] Stale CantoWork backend on port {port} (PID {pid}) — terminating.")
            p.terminate()
            try:
                p.wait(timeout=5)
            except psutil.TimeoutExpired:
                p.kill()
            killed = True
        except Exception as e:
            print(f"[HUD] Could not stop PID {pid}: {e}")

    if not killed:
        return False
    # Wait for the OS to actually release the listener.
    deadline = time.time() + 8
    while time.time() < deadline:
        if _port_is_free(port):
            return True
        time.sleep(0.25)
    return False


_ANOTHER_COPY = ("Another copy of CantoWork is still running. Close it "
                 + ("(check the Dock), then try again." if sys.platform == "darwin"
                    else "(check the system tray), then try again."))


def _wait_for_our_backend(port: int, timeout: float = 90.0):
    """Block until *our* backend answers on `port`.

    Returns (ok, error). Reaching a server that isn't ours is a failure, not a
    success — it would be running as a different user.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _bind_failed():
            return False, _ANOTHER_COPY
        info = _probe_instance(port, timeout=1.0)
        if info:
            ours = _our_instance_id()
            if ours and info.get("instance") == ours:
                return True, ""
            if ours:
                print(f"[HUD] Another CantoWork (PID {info.get('pid')}) owns port {port}.")
                return False, _ANOTHER_COPY
        time.sleep(0.4)
    return False, "CantoWork took too long to start. Please try again."


async def _backend_main(use_voice: bool):
    from core.orchestrator import CantoOrchestrator

    global _orch
    _orch = CantoOrchestrator()
    await _orch.run(use_voice=use_voice)


def _backend_thread(use_voice: bool):
    global _loop
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())
    _loop = asyncio.new_event_loop()
    asyncio.set_event_loop(_loop)
    try:
        _loop.run_until_complete(_backend_main(use_voice))
    except Exception as e:
        print(f"[HUD] Backend stopped: {e}")


def _warn_on_screen(title: str, text: str) -> None:
    """A warning box on screen (a blank window gives no hint; the terminal log is not seen)."""
    if sys.platform != "win32":
        return
    def _show():
        try:
            import ctypes
            # MB_OK | MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x0 | 0x30 | 0x10000 | 0x40000)
        except Exception:
            pass
    threading.Thread(target=_show, daemon=True, name="cw-warn").start()


def _start_backend_and_wait():
    """Start the CantoWork core once (idempotent) and block until *our* backend
    is up on :5000. Returns (ok, error). Called from the login window's js_api
    threads, i.e. after auth."""
    global _backend_thread_ref
    with _backend_lock:
        if _backend_thread_ref is None:
            # Port 5000 must be ours. Anything already listening is a stale
            # CantoWork from an earlier run or an older installed copy (or a
            # foreign server): our uvicorn would fail to bind and the app would
            # talk to that other process, signed in as someone else.
            if not _port_is_free(_BACKEND_PORT):
                other = _probe_instance(_BACKEND_PORT)
                if other is not None:
                    print(f"[HUD] Port {_BACKEND_PORT} already serving CantoWork "
                          f"(PID {other.get('pid')}, user={other.get('user')}) "
                          "— reclaiming it.")
                if not _reclaim_port(_BACKEND_PORT):
                    print(f"[HUD] Port {_BACKEND_PORT} is held by another program.")
                    _warn_on_screen("CantoWork is already running",
                                    "Another copy of CantoWork (or another program) is already running and "
                                    f"holding port {_BACKEND_PORT}, so this one can't start - the window would "
                                    "stay blank.\n\nClose the running CantoWork first (Quit from its menu, or end "
                                    "it in Task Manager), then open CantoWork again.")
                    return False, (_ANOTHER_COPY if other is not None else
                                   f"Another program is using port {_BACKEND_PORT}, "
                                   "which CantoWork needs. Close it and try again.")
                print(f"[HUD] Port {_BACKEND_PORT} reclaimed.")
            _backend_thread_ref = threading.Thread(
                target=_backend_thread, args=(_use_voice,), daemon=True)
            _backend_thread_ref.start()
            print(f"[HUD] Igniting CantoWork core on port {_BACKEND_PORT}...")
    return _wait_for_our_backend(_BACKEND_PORT)


_SUB_PAGES = {
    "code":       ("CantoCode",              "cantocode.html",  1440, 900),
    "design":     ("Canto Design",           "design.html",     1560, 940),
    "notebook":   ("Canto Notebook",         "notebook.html",   1560, 940),
    "meetings":   ("Canto Meetings",         "meetings.html",   1500, 920),
    "business":   ("CantoWork — Business Builder", "business.html", 1560, 920),
    "connectors": ("CantoWork — CONNECTORS", "connectors.html",  900, 680),
    "plugins":    ("CantoWork — PLUGINS",    "plugins.html",    1180, 820),
    "providers":  ("CantoWork — PROVIDER MANAGER", "providers.html", 900, 680),
    "reminders":  ("CantoWork — REMINDERS",  "reminders.html",   900, 720),
    "automations": ("CantoWork — AUTOMATED TASKS", "automations.html", 1180, 820),
}

# Tool pages that follow the app's light theme; the rest are graphite studios.
_LIGHT_PAGES = {"connectors", "plugins", "providers", "reminders", "automations"}


_ALLOW_CLOSE = False      # set by Quit / Restart / Sign out: the window really closes


def _keep_in_background() -> bool:
    """Closing the window keeps CantoWork running (hotkey, pet, automations) when it was started
    in the background or "Start with Windows" is on; Quit in the app menu ends it."""
    if "--background" in sys.argv:
        return True
    try:
        from utils import autostart
        return autostart.is_enabled()
    except Exception:
        return False


def _create_main_hud(api, windowed: bool, hidden: bool = False):
    """The main desktop app (app.html): a normal, resizable window that opens
    maximized. --fullscreen keeps the old kiosk-style presentation.
    hidden: started at Windows sign-in (--background) — the core and the Ctrl+Win hotkey run,
    the window appears when CantoWork is opened."""
    import webview
    window_args = dict(
        title="CantoWork",
        url=f"http://127.0.0.1:{_BACKEND_PORT}/hud/app.html",
        background_color="#fbfaf7",
        js_api=api,
        min_size=(960, 640),
        hidden=hidden,
    )
    if "--fullscreen" in sys.argv:
        win = webview.create_window(fullscreen=True, **window_args)
    elif windowed:
        win = webview.create_window(width=1440, height=900, **window_args)
    else:
        win = webview.create_window(width=1440, height=900, maximized=True, **window_args)
    # no separate Windows title strip: the app's own top bar holds the window buttons (utils/titlebar.py)
    if sys.platform == "win32" and "--fullscreen" not in sys.argv and os.getenv("CANTOWORK_NATIVE_TITLEBAR") != "1":
        def _titleless():
            try:
                from utils import titlebar
                hwnd = 0
                try:
                    hwnd = int(win.native.Handle.ToInt64())
                except Exception:
                    import ctypes
                    hwnd = ctypes.windll.user32.FindWindowW(None, "CantoWork")
                if titlebar.install(hwnd):
                    print("[HUD] App window: own title bar")
            except Exception as e:
                print(f"[HUD] title bar change skipped: {e}")
        try:
            win.events.shown += _titleless
        except Exception:
            pass

    def _on_closing():
        # running in the background: the X hides the window; the hotkey and the pet keep working
        if not _ALLOW_CLOSE and _keep_in_background():
            try:
                win.hide()
            except Exception:
                return True
            print("[HUD] Window hidden — CantoWork keeps running in the background (Quit from the menu to exit)")
            return False
        return True
    try:
        win.events.closing += _on_closing
    except Exception:
        pass
    # bring the desktop pet back if it was showing when the app last closed
    import threading
    def _restore_pet():
        try:
            from core.pet import pet
            pet.restore()
        except Exception as e:
            print(f"[HUD] pet restore skipped: {e}")
        try:   # hold Ctrl+Win to ask / Ctrl+Win+Alt to dictate — works whether the pet is out or not
            from core.companion.manager import companion
            companion.start()
        except Exception as e:
            print(f"[HUD] pet companion skipped: {e}")
    threading.Timer(2.5, _restore_pet).start()


class HudApi:
    """Exposed to HUD pages as window.pywebview.api"""

    def __init__(self, windowed: bool = False):
        self._windowed = windowed

    # ── Settings → Export your data ──────────────────────────────
    def save_export(self, name):
        """Native Save As for the export zip (only files in the export folder)."""
        import shutil
        import webview
        from core.importers import export
        src = export.file_path(str(name))
        if not src:
            return {"ok": False, "error": "That export is gone. Make a new one."}
        win = webview.active_window() or (webview.windows[0] if webview.windows else None)
        if win is None:
            return {"ok": False, "error": "No window"}
        picked = win.create_file_dialog(
            webview.SAVE_DIALOG, directory=os.path.expanduser("~/Documents"),
            save_filename=os.path.basename(src), file_types=("Zip file (*.zip)", "All files (*.*)"))
        if not picked:
            return {"ok": False, "cancelled": True}
        dest = picked if isinstance(picked, str) else picked[0]
        if not dest.lower().endswith(".zip"):
            dest += ".zip"
        try:
            shutil.copyfile(src, dest)
        except OSError as ex:
            return {"ok": False, "error": str(ex)}
        return {"ok": True, "path": dest}

    # ── files the agent made (chat file cards) ──────────────────
    def save_output(self, fid):
        """Native Save As for a generated file; returns the new path."""
        import shutil
        import webview
        from core import outputs
        e = outputs.get(str(fid))
        if not e:
            return {"ok": False, "error": "That file was moved or deleted."}
        win = webview.active_window() or (webview.windows[0] if webview.windows else None)
        if win is None:
            return {"ok": False, "error": "No window"}
        ext = e["ext"]
        picked = win.create_file_dialog(
            webview.SAVE_DIALOG, directory=os.path.expanduser("~/Documents"),
            save_filename=e["name"], file_types=(f"{ext.upper()} file (*.{ext})", "All files (*.*)"))
        if not picked:
            return {"ok": False, "cancelled": True}
        dest = picked if isinstance(picked, str) else picked[0]
        if not os.path.splitext(dest)[1]:
            dest += "." + ext
        try:
            if os.path.normcase(os.path.abspath(dest)) != os.path.normcase(e["path"]):
                shutil.copyfile(e["path"], dest)
        except OSError as ex:
            return {"ok": False, "error": str(ex)}
        return {"ok": True, "path": dest}

    # ── sign-in window (login.html) ─────────────────────────────
    _signin = None          # a redeemed sign-in waiting for the person to confirm
    _pending_link = None    # a cantowork:// link that arrived before the window
    _app_open = False
    _show_when_ready = False   # opened while the background start was still loading

    def launch_state(self):
        """What login.html shows first: the saved account (stay signed in) or
        the sign-in screen. Also picks up a link that arrived early."""
        from core import cloud_account
        state = {"mode": "signin", "site": cloud_account.SITE_URL,
                 "has_local": bool(self.list_accounts())}
        acc = cloud_account.load()
        if acc and cloud_account.refresh() in ("ok", "offline"):
            state.update(mode="resume", account=cloud_account.load())
        if self._pending_link:
            url, self._pending_link = self._pending_link, None
            threading.Timer(0.3, self.on_link, args=(url,)).start()
        return state

    def resume_session(self):
        from core import cloud_account
        if not cloud_account.resume():
            return {"ok": False, "error": "Please sign in again."}
        return self._open_app()

    def begin_browser_signin(self):
        """Open the website's sign-in page; it comes back with a cantowork:// link."""
        import webbrowser
        from core import cloud_account
        webbrowser.open(cloud_account.browser_signin_url())
        return {"ok": True}

    def on_link(self, url):
        """A cantowork:// link from the browser (startup arg or a second launch)."""
        from core import cloud_account
        link = cloud_account.parse_link(url)
        if not link:
            return
        if self._app_open:
            print("[HUD] Sign-in link ignored — already signed in. Sign out to switch accounts.")
            return
        win = _find_window(_PICKER_TITLE)
        if win is None:
            self._pending_link = url      # launch_state() picks it up
            return
        self._push(win, {"stage": "redeeming"})
        try:
            signin = cloud_account.redeem(link["code"], link["state"])
        except cloud_account.AccountError as e:
            self._push(win, {"stage": "error", "error": str(e)})
            return
        self._signin = signin
        self._push(win, {"stage": "confirm", "user": signin["user"], "solicited": signin["solicited"],
                         **cloud_account.link_options(signin["user"])})
        try:
            win.restore()
            win.show()
        except Exception:
            pass

    @staticmethod
    def _push(win, payload):
        import json as _json
        try:
            win.evaluate_js(f"window.cwHandoff && window.cwHandoff({_json.dumps(payload)})")
        except Exception as e:
            print(f"[HUD] couldn't update the sign-in window: {e}")

    def confirm_signin(self, _unused=None):
        """The person chose "Continue as …"."""
        from core import cloud_account
        if not self._signin:
            return {"ok": False, "error": "That sign-in expired. Please sign in again."}
        username = cloud_account.link_options(self._signin["user"])["username"]
        try:
            cloud_account.complete(self._signin, username)
        except cloud_account.AccountError as e:
            return {"ok": False, "error": str(e)}
        self._signin = None
        return self._open_app()

    def cancel_signin(self):
        self._signin = None
        return True

    # accounts made before online sign-in ("Use a local account")
    def list_accounts(self):
        from core.auth import auth_manager
        return auth_manager.account_overview()

    def pick_account(self, username):
        from core.auth import auth_manager
        if not auth_manager.login_saved(username):
            return {"ok": False, "error": "Enter your password to continue."}
        return self._open_app()

    def login_password(self, username, password):
        from core.auth import auth_manager
        if not auth_manager.login(username, password):
            return {"ok": False, "error": "That password isn't right."}
        return self._open_app()

    def _open_app(self):
        """Signed in → start the core → the main app window."""
        ok, err = _start_backend_and_wait()
        if not ok:
            print(f"[HUD] Core ignition failed: {err}")
            return {"ok": False, "error": err or "CantoWork couldn't start. Check the logs."}
        self._app_open = True
        _create_main_hud(self, self._windowed)
        win = _find_window(_PICKER_TITLE)
        if win:
            win.destroy()
        return {"ok": True}

    # ── signed-in account (app.html) ────────────────────────────
    def account_info(self):
        from core import cloud_account
        return cloud_account.load()

    def sign_out(self):
        """Forget the online session on this PC and go back to sign-in."""
        return self._sign_out_and_relaunch()

    def switch_account(self):
        """Sign out, then go straight to the browser sign-in."""
        return self._sign_out_and_relaunch("--signin")

    def _sign_out_and_relaunch(self, *extra):
        # The core runs one user per process, so a new user means a fresh app.
        import subprocess
        import webview
        from core import cloud_account
        from core.auth import auth_manager
        cloud_account.sign_out()
        auth_manager.logout(clear_saved_session=True)
        args = [sys.executable] if getattr(sys, "frozen", False) else \
            [sys.executable, os.path.abspath(__file__)]
        args += ["--nointro", *extra] + (["--windowed"] if self._windowed else [])
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(args, close_fds=True, creationflags=flags)
        global _ALLOW_CLOSE
        _ALLOW_CLOSE = True
        for w in list(webview.windows):
            w.destroy()
        return True

    def restart_app(self):
        """App menu → Restart CantoWork (and turning Developer mode on/off).
        Same relaunch as switching account, but stays signed in."""
        import subprocess
        import webview
        args = [sys.executable] if getattr(sys, "frozen", False) else \
            [sys.executable, os.path.abspath(__file__)]
        args += ["--nointro"] + (["--windowed"] if self._windowed else [])
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        print("[HUD] Restart requested from the app menu")
        subprocess.Popen(args, close_fds=True, creationflags=flags)
        global _ALLOW_CLOSE
        _ALLOW_CLOSE = True
        for w in list(webview.windows):
            w.destroy()
        return True

    def toggle_fullscreen(self):
        import webview
        win = webview.active_window() or (webview.windows[0] if webview.windows else None)
        if win is not None:
            win.toggle_fullscreen()
        return True

    # ── staying signed in: straight from the intro into the app ──
    _auto = None   # {"ev": Event, "ok": bool, "error": str, "restart": bool} while a saved session opens

    def start_auto_resume(self) -> bool:
        """A saved account? Open its data and start the core now, while the
        intro plays, so the app opens right after it — no sign-in window.
        The session is checked online at the same time; if it was revoked the
        app restarts to the sign-in screen."""
        from core import cloud_account
        acc = cloud_account.load()
        if not acc or not acc.get("username"):
            return self._start_offline_resume()
        auto = self._auto = {"ev": threading.Event(), "ok": False, "error": "", "restart": False}

        def run():
            session = {"state": "offline"}

            def check():
                session["state"] = cloud_account.refresh()
            checker = threading.Thread(target=check, daemon=True, name="cw-session-check")
            checker.start()
            try:
                if not cloud_account.resume():
                    auto["error"] = "Please sign in again."
                    return
                t0 = time.time()
                ok, err = _start_backend_and_wait()
                print(f"[HUD] Saved session — core ready in {time.time() - t0:.1f}s" if ok else f"[HUD] Core ignition failed: {err}")
                checker.join(timeout=3)          # usually long done; offline counts as signed in
                if ok and session["state"] == "signed_out":
                    auto.update(error="Your session ended. Please sign in again.", restart=True)
                    return
                auto["ok"], auto["error"] = ok, err or ""
            except Exception as e:
                print(f"[HUD] Saved-session start failed: {e}")
                auto["error"] = str(e)
            finally:
                auto["ev"].set()

        threading.Thread(target=run, daemon=True, name="cw-auto-resume").start()
        return True

    def _start_offline_resume(self) -> bool:
        """The person skipped sign-in before: open their local profile and start
        the core while the intro plays, exactly like a saved online session."""
        from core.auth import auth_manager
        name = auth_manager.offline_user()
        if not name:
            return False
        auto = self._auto = {"ev": threading.Event(), "ok": False, "error": "", "restart": False}

        def run():
            try:
                auth_manager.activate_cloud_user(name)
                ok, err = _start_backend_and_wait()
                auto["ok"], auto["error"] = ok, err or ""
            except Exception as e:
                print(f"[HUD] Offline start failed: {e}")
                auto["error"] = str(e)
            finally:
                auto["ev"].set()

        threading.Thread(target=run, daemon=True, name="cw-offline-resume").start()
        return True

    def continue_without_account(self):
        """login.html "Skip for now": use CantoWork with a local profile, no account."""
        from core.auth import auth_manager
        try:
            auth_manager.continue_without_account()
        except Exception as e:
            return {"ok": False, "error": f"Couldn't open your CantoWork data on this PC: {e}"}
        return self._open_app()

    def auto_status(self):
        """intro.html keeps the splash up while this says "pending"."""
        a = self._auto
        if a is None:
            return "none"
        if not a["ev"].is_set():
            return "pending"
        return "ready" if a["ok"] else "failed"

    def intro_done(self):
        """Called by intro.html when the launch cinematic ends (or is
        skipped): signed in → the app itself; otherwise the sign-in window."""
        import webview
        a = self._auto
        if a is not None:
            a["ev"].wait(120)
            if a["ok"] and not self._app_open:
                self._app_open = True
                _create_main_hud(self, self._windowed)
            elif a["restart"]:
                return self._sign_out_and_relaunch()
            if self._app_open:
                for w in list(webview.windows):
                    if w.title == _INTRO_TITLE:
                        w.destroy()
                return True
        _create_picker(self)
        for w in list(webview.windows):
            if w.title == _INTRO_TITLE:
                w.destroy()
        return True

    def quit(self):
        import webview
        global _ALLOW_CLOSE
        _ALLOW_CLOSE = True
        for w in list(webview.windows):
            w.destroy()

    def show_main(self):
        """A second launch (or the Start-with-Windows copy being opened): bring the window up."""
        import webview
        win = _find_window("CantoWork")
        if win is None:
            self._show_when_ready = True          # still starting: show it once it exists
            return True
        try:
            win.show()
            import ctypes
            hwnd = ctypes.windll.user32.FindWindowW(None, "CantoWork")
            if hwnd:
                u32 = ctypes.windll.user32
                if sys.platform == "win32" and os.getenv("CANTOWORK_NATIVE_TITLEBAR") != "1":
                    from utils import titlebar
                    titlebar.install(hwnd)                        # no-op if already done
                if not getattr(self, "_shown_once", False) and not self._windowed:
                    u32.ShowWindow(hwnd, 3)                       # first time: maximised, like a normal start
                elif u32.IsIconic(hwnd):
                    u32.ShowWindow(hwnd, 9)                       # SW_RESTORE
                self._shown_once = True
                u32.SetForegroundWindow(hwnd)
        except Exception as e:
            print(f"[HUD] show window: {e}")
        return True

    # ── Settings → General → Start with Windows (utils/autostart.py) ──
    def autostart_get(self):
        from utils import autostart
        return autostart.is_enabled()

    def autostart_set(self, on):
        from utils import autostart
        return autostart.set_enabled(bool(on))

    def minimize(self):
        import webview
        if webview.windows:
            webview.windows[0].minimize()

    # ── the app's own title bar (utils/titlebar.py) ──
    def win_info(self):
        from utils import titlebar
        return {"own": titlebar.active(), "max": titlebar.is_max()}

    def win_drag(self):
        from utils import titlebar
        return titlebar.drag()

    def win_resize(self, edge):
        from utils import titlebar
        return titlebar.resize(edge)

    def win_min(self):
        from utils import titlebar
        return titlebar.minimize()

    def win_max(self):
        from utils import titlebar
        return titlebar.toggle_max()

    def win_close(self):
        from utils import titlebar
        return titlebar.close()

    def close_self(self, uid=None):
        """Close the sub-window that called this (best effort: last opened)."""
        import webview
        if len(webview.windows) > 1:
            webview.windows[-1].destroy()

    def open_page(self, page, query=""):
        """Open a named HUD sub-window (code / camera / connectors / ...)."""
        import webview
        entry = _SUB_PAGES.get(page)
        if not entry:
            return False
        title, file, w, h = entry
        url = f"http://127.0.0.1:{_BACKEND_PORT}/hud/{file}"
        if query:
            url += "?" + str(query).lstrip("?")
        webview.create_window(
            title=title, url=url, width=w, height=h,
            background_color="#fbfaf7" if page in _LIGHT_PAGES else "#0e0f13",
            js_api=self,
        )
        return True


_mac_url_handler = None     # kept alive for the life of the app


def _install_mac_url_handler(on_url):
    """macOS hands cantowork:// links to a running app as an Apple Event
    (kAEGetURL), not as a new process with the link in argv. Register for it
    before the Cocoa loop starts so a link that launched the app is caught too."""
    global _mac_url_handler
    try:
        from Foundation import NSAppleEventManager, NSObject

        def fourcc(code: bytes) -> int:
            return int.from_bytes(code, "big")

        class _CantoURLHandler(NSObject):
            def handleURL_withReply_(self, event, reply):
                try:
                    url = str(event.paramDescriptorForKeyword_(fourcc(b"----")).stringValue())
                except Exception:
                    return
                threading.Thread(target=on_url, args=(url,), daemon=True, name="cw-url").start()

        _mac_url_handler = _CantoURLHandler.alloc().init()
        NSAppleEventManager.sharedAppleEventManager()             .setEventHandler_andSelector_forEventClass_andEventID_(
                _mac_url_handler, "handleURL:withReply:", fourcc(b"GURL"), fourcc(b"GURL"))
    except Exception as e:
        print(f"[HUD] cantowork:// links won't reach the app on this Mac: {e}")


def _refresh_autostart():
    try:
        from utils import autostart
        autostart.refresh()
    except Exception as e:
        print(f"[HUD] autostart refresh skipped: {e}")


def _prepare_environment():
    """Data folder, working folder and a first .env. (This used to come from importing the old
    main.py, which was deleted in the 2026-12-19 cleanup; the 1.7.0 Mac launch test caught it.)"""
    from utils.paths import get_base_dir, get_data_dir, get_env_path, get_user_root, is_installed
    os.makedirs(get_data_dir(), exist_ok=True)
    if getattr(sys, "frozen", False) and "--run-python" not in sys.argv[1:2]:
        try:
            # Installed: the app folder is replaced on every update, so relative writes go to the
            # user's data root. A portable build works from the folder the executable is in.
            os.chdir(get_user_root() if is_installed() else os.path.dirname(sys.executable))
        except OSError:
            pass
    env_path, example = get_env_path(), os.path.join(get_base_dir(), ".env.example")
    if not os.path.exists(env_path) and os.path.exists(example):
        try:
            import shutil
            os.makedirs(os.path.dirname(env_path) or ".", exist_ok=True)
            shutil.copy(example, env_path)      # .env.example holds no values (the build refuses otherwise)
        except OSError as e:
            print(f"[HUD] couldn't create .env: {e}")


def main():
    use_voice = "--voice" in sys.argv
    windowed = "--windowed" in sys.argv

    # Everything printed from here on also lands in <data>/logs/cantowork.log,
    # which Settings → Developer and Help → Report a problem read.
    try:
        from core import support
        support.start_file_log()
    except Exception as e:
        print(f"[HUD] log file unavailable: {e}")

    # 0. Opened by a cantowork:// sign-in link while CantoWork is already
    #    running? Hand the link over and quit.
    from core import cloud_account
    link = cloud_account.link_from_argv(sys.argv)
    if link and cloud_account.forward_to_running(link):
        return
    background = "--background" in sys.argv
    # Sign-in start still pointing at an old launcher path? Repoint it (off the start-up path).
    threading.Thread(target=_refresh_autostart, daemon=True).start()
    # CantoWork is already running (e.g. started hidden at Windows sign-in)? Show that copy —
    # starting a second one would take its port and close it, hotkey and all.
    if sys.platform == "win32":
        try:      # this launch was started by the user, so it may hand the foreground on
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:
            pass
    if not link and cloud_account.forward_show():
        print("[HUD] CantoWork is already running — showed its window.")
        if sys.platform == "win32":
            import ctypes
            u32 = ctypes.windll.user32
            for _ in range(20):                    # bring it to the front from here (Windows lets us)
                hwnd = u32.FindWindowW(None, "CantoWork")
                if hwnd and u32.IsWindowVisible(hwnd):
                    if u32.IsIconic(hwnd):
                        u32.ShowWindow(hwnd, 9)
                    u32.SetForegroundWindow(hwnd)
                    break
                time.sleep(0.15)
        return

    # 1. Environment bootstrap (frozen-path etc.), no auth yet — the account
    #    picker window owns the whole login story now.
    _prepare_environment()

    global _use_voice
    _use_voice = use_voice

    # 1.5. No separate setup window any more: the installer asks for API keys,
    #      and the app's Home screen sends anyone without a key straight to
    #      Settings → Providers & keys (same design as the rest of the app).

    # 2. Launch cinematic → sign-in window, all on the main thread.
    #    Everything downstream — saved session or browser sign-in →
    #    backend ignition → main app — is driven by HudApi callbacks
    #    from those windows. --nointro (or a sign-in link) jumps
    #    straight to the sign-in window.
    import webview

    api = HudApi(windowed=windowed)
    cloud_account.register_protocol()
    cloud_account.start_listener(api.on_link, api.show_main)
    if sys.platform == "darwin":
        _install_mac_url_handler(api.on_link)
    if link:
        api._pending_link = link
    if "--signin" in sys.argv:
        threading.Timer(1.5, api.begin_browser_signin).start()
    # Signed in before? Start the core now; the intro hands straight over to the
    # app (no "Welcome back" window). A restart (--nointro) shows the intro too,
    # as the splash while the core starts.
    if background:
        _wait_for_network()
    auto = not link and "--signin" not in sys.argv and api.start_auto_resume()
    if background:
        # Windows sign-in start: no window. The core + Ctrl+Win hotkey + pet start as soon as the
        # saved session opens; the app window is made hidden and appears when CantoWork is opened.
        if not auto:
            print("[HUD] Background start skipped — not signed in yet (open CantoWork and sign in once).")
            return
        holder = webview.create_window("CantoWork (starting)", html="<html></html>", hidden=True)

        def _bg_open():
            a = api._auto
            a["ev"].wait(180)
            for _try in range(3):          # core didn't come up (network blip at sign-in)? try again
                if a["ok"] or "sign in" in str(a.get("error", "")).lower():
                    break
                print(f"[HUD] Background start failed: {a.get('error')} — retrying in 20 s")
                time.sleep(20)
                _wait_for_network(30)
                if not api.start_auto_resume():
                    break
                a = api._auto
                a["ev"].wait(180)
            if not a["ok"]:
                print(f"[HUD] Background start failed: {a.get('error')}")
                return
            api._app_open = True
            _create_main_hud(api, windowed, hidden=not api._show_when_ready)
            print("[HUD] Running in the background — Ctrl+Win is ready")
            try:
                holder.destroy()
            except Exception:
                pass
        threading.Thread(target=_bg_open, daemon=True, name="cw-bg-start").start()
    elif not auto and (link or "--nointro" in sys.argv):
        _create_picker(api)
    else:
        intro_args = dict(
            title=_INTRO_TITLE,
            url=os.path.join(_STATIC_DIR, "intro.html"),
            background_color="#010507", js_api=api,
        )
        if windowed:
            webview.create_window(width=1600, height=900, **intro_args)
        else:
            webview.create_window(fullscreen=True, **intro_args)
    # Developer mode (Settings → Developer): DevTools via F12 / right-click → Inspect.
    from core import support
    dev = support.developer_mode()
    support.DEV_ACTIVE = dev
    if dev:
        webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False   # available, not popped open
        print("[HUD] Developer mode on — DevTools available (F12)")
    # private_mode=False + a fixed storage folder: the pages' own storage (theme, effort, the
    # chat you were in, every other choice) is kept on disk. pywebview's default private mode
    # wiped it on every close, so the app always reopened on Home in light mode.
    try:
        from utils.paths import get_data_dir
        _store = os.path.join(get_data_dir(), "app_window")
        os.makedirs(_store, exist_ok=True)
    except Exception:
        _store = None
    webview.start(debug=dev, private_mode=False, storage_path=_store)  # blocks until every window closes


    # 3. Graceful backend shutdown (if it was ever started)
    print("[HUD] Windows closed — shutting down CantoWork core...")
    if _orch is not None:
        _orch.is_running = False  # _hud_loop notices and runs _shutdown()
    if _backend_thread_ref is not None:
        _backend_thread_ref.join(timeout=8)


if __name__ == "__main__":
    main()
