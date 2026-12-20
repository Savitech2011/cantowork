"""Runs INSIDE the built CantoWork.app on a Mac (CantoWork --run-python this_file).

Checks that the frozen app can load its main parts on macOS. Prints one line
per check and exits non-zero if any fail. Used by packaging/build_release_mac.sh.
"""
import importlib
import os
import sys
import traceback

failed = []


def check(name, fn, limit=90):
    """Run one check with a time limit, so a hang names itself instead of stalling the build."""
    import threading
    box = {}

    def run():
        try:
            box["out"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["err"] = e
            box["tb"] = traceback.format_exc(limit=4)

    print(f"...   {name}", flush=True)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(limit)
    if t.is_alive():
        failed.append(name)
        print(f"FAIL  {name}: still running after {limit}s (hang)", flush=True)
    elif "err" in box:
        failed.append(name)
        print(f"FAIL  {name}: {type(box['err']).__name__}: {box['err']}", flush=True)
        print(box["tb"], flush=True)
    else:
        out = box.get("out")
        print(f"ok    {name}" + (f"  ({out})" if out not in (None, True) else ""), flush=True)


def imp(mod):
    return lambda: importlib.import_module(mod) and None


check("platform is macOS", lambda: sys.platform == "darwin" or (_ for _ in ()).throw(RuntimeError(sys.platform)))
check("frozen bundle", lambda: getattr(sys, "frozen", False) or (_ for _ in ()).throw(RuntimeError("not frozen")))


def _paths():
    from utils import paths
    assert paths.is_installed(), "bundle not treated as installed"
    root = paths.get_user_root()
    assert root.endswith("Library/Application Support/CantoWork"), root
    return root


check("data folder", _paths)


def _port():
    from utils import osutil
    assert osutil.BACKEND_PORT == 5055, osutil.BACKEND_PORT
    return osutil.shell_argv("echo hi")[0]


check("port + shell", _port)


def _secrets():
    from utils import osutil
    blob = osutil.protect(b"smoke-secret")
    assert blob and osutil.unprotect(blob) == b"smoke-secret", "roundtrip failed"
    return "keychain-backed"


check("secret encryption", _secrets)


def _magic():
    # cantowork's bootstrap ran before this script: python-magic should find the bundled libmagic
    import magic
    return magic.from_buffer(b"%PDF-1.4 smoke", mime=True)


check("libmagic (WhatsApp)", _magic)

for mod in ("config", "core.web_server", "core.orchestrator", "core.brain", "core.desktop_control",
            "core.desktop_mac", "core.computer_agent", "core.cron_wake", "core.desktop_notify",
            "core.cantocode.agent", "core.notebook.studio", "core.design.tools", "integrations.whatsapp",
            "skills.system_control", "skills.app_control", "skills.browser_use", "webview",
            "webview.platforms.cocoa", "AppKit", "Quartz", "ApplicationServices", "cv2", "mediapipe",
            "sounddevice", "pyaudio", "playwright", "mcp.client.stdio", "youtube_transcript_api", "pptx"):
    check(f"import {mod}", imp(mod))


def _windows_listing():
    from core import desktop_mac
    desktop_mac.list_top_windows()
    return "accessibility " + ("granted" if desktop_mac.accessibility_ok() else "not granted (expected on CI)")


check("desktop_mac window list", _windows_listing)


URL = "https://cantowork.vercel.app/downloads.json"


def _https_urllib():
    # Python's default SSL settings: what the setup, the HUD and many skills use.
    import urllib.request
    with urllib.request.urlopen(URL, timeout=30) as r:
        return f"HTTP {r.status}"


def _https_requests():
    import requests
    return f"HTTP {requests.get(URL, timeout=30).status_code}"


def _https_httpx():
    import httpx  # the OpenAI / Groq / Gemini clients use httpx
    return f"HTTP {httpx.get(URL, timeout=30).status_code}"


def _https_aiohttp():
    import asyncio
    import aiohttp  # WhatsApp, Discord, browser-use

    async def go():
        async with aiohttp.ClientSession() as s:
            async with s.get(URL, timeout=aiohttp.ClientTimeout(total=30)) as r:
                return f"HTTP {r.status}"
    return asyncio.run(go())


def _https_websockets_ctx():
    import ssl
    import socket
    ctx = ssl.create_default_context()
    with socket.create_connection(("cantowork.vercel.app", 443), timeout=30) as sock:
        with ctx.wrap_socket(sock, server_hostname="cantowork.vercel.app") as tls:
            return tls.version()


check("HTTPS via urllib (default SSL)", _https_urllib)
check("HTTPS via requests", _https_requests)
check("HTTPS via httpx", _https_httpx)
check("HTTPS via aiohttp", _https_aiohttp)
check("TLS socket with default context", _https_websockets_ctx)


def _backend():
    """Start CantoWork's own web server on its Mac port and load the app page."""
    import threading
    import time
    import urllib.request

    import uvicorn

    from core import web_server
    from utils.osutil import BACKEND_PORT
    cfg = uvicorn.Config(web_server.app, host="127.0.0.1", port=BACKEND_PORT, log_level="error")
    server = uvicorn.Server(cfg)
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{BACKEND_PORT}"
    for _ in range(60):
        try:
            with urllib.request.urlopen(base + "/api/instance", timeout=2) as r:
                inst = r.read().decode()
            break
        except Exception:
            time.sleep(0.5)
    else:
        raise RuntimeError("backend never answered /api/instance")
    with urllib.request.urlopen(base + "/hud/app.html", timeout=10) as r:
        page = r.read()
    server.should_exit = True
    assert b"<html" in page.lower(), "app.html didn't come back as HTML"
    return f"port {BACKEND_PORT}, app.html {len(page) // 1024} KB, instance {inst[:40]}"


check("backend serves the app", _backend, limit=120)


def _ffmpeg():
    from utils.ffmpeg import ffmpeg_exe
    exe = ffmpeg_exe()
    assert exe and os.path.isfile(exe), "no ffmpeg"
    return os.path.basename(exe)


check("bundled ffmpeg", _ffmpeg)

print(f"\n{len(failed)} failed" + (": " + ", ".join(failed) if failed else ""))
sys.stdout.flush()
os._exit(1 if failed else 0)
