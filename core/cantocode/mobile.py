"""
CantoCode mobile preview — the app on a phone, on screen and in the hand.

  detect     is the project (or a folder right inside it) an Expo app, a bare
             React Native app or a Flutter app?
  start      runs the app's dev server the right way: Expo through Metro, which
             serves the web build (shown in CantoCode's phone simulator) AND the
             native bundle Expo Go loads on a real phone, from one port; Flutter
             as a web server. Web support for Expo is installed first if the
             project lacks it.
  status     everything the Phone panel shows: the web URL for the simulator,
             the exp:// link and its QR code for Expo Go (local network, or a
             tunnel when the phone is on another network), and recent output.
  check      loads the app the way the simulator does and reports what broke:
             bundler / render errors from Metro's output during that load, and
             TypeScript errors (a removed export, a wrong import) that would
             crash the app on the phone.

The simulator is the app's real web build inside a device frame at the
phone's exact CSS size, so layout, fonts and breakpoints match the device;
native-only modules (camera, push…) only run in Expo Go, which the QR code
opens on the user's phone.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path

from core.cantocode.servers import ANSI_RE
from utils.logger import get_logger

log = get_logger(__name__)

EXPO_PORT = 8081
FLUTTER_PORT = 8082
EXP_URL = re.compile(r"exp://[\w.\-:@/]+")
WEB_DEPS = ("react-dom", "react-native-web", "@expo/metro-runtime")
SKIP = {"node_modules", ".git", ".expo", "dist", "build", "android", "ios", "web-build", ".venv"}
# Lines in Metro's output that mean the app is broken.
ERROR_LINE = re.compile(r"Metro error|^\s*(?:ERROR|Error:|SyntaxError|TypeError|ReferenceError|Invariant Violation)"
                        r"|Unable to resolve|Cannot find module|Module not found|Uncaught", re.I)
CRASH_TS = re.compile(r"error TS(?:1\d{3}|2304|2305|2306|2307|2339|2448|2454|2551|2552|2613|2614|2724):")
STACK_LINE = re.compile(r"^\s*(?:at |Call Stack|<unknown>|loadModuleImplementation|guardedLoadModule|metroRequire)")


def _get(url: str, timeout: int) -> int:
    """HTTP status of url (0 when nothing answers)."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            r.read(2048)
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def _error_text(raw: bytes) -> str:
    """Metro answers a failed bundle with JSON ({type, message, errors}); keep the message."""
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
        text = str(data.get("message") or data.get("errors") or text)
    except ValueError:
        pass
    return ANSI_RE.sub("", text).strip()[:1500]


def native_bundle(port: int, platform: str, timeout: int = 300) -> str:
    """Load the app the way Expo Go does on a phone: the manifest for that
    platform, then the JavaScript bundle it points to. '' when it loads;
    otherwise what went wrong. The web page can be fine while this fails
    (native-only imports, missing assets), which is exactly what made the
    phone show Expo's red error screen."""
    base = f"http://localhost:{port}"
    req = urllib.request.Request(base + "/", headers={"expo-platform": platform,
                                                      "Accept": "application/expo+json,application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            manifest = json.loads(r.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        return f"The app's {platform} manifest failed (HTTP {e.code}): {_error_text(e.read())}"
    except ValueError:
        return ""                                   # not JSON: an older manifest format we don't parse
    except Exception as e:
        return f"Couldn't read the app's {platform} manifest: {e}"
    url = (manifest.get("launchAsset") or {}).get("url") or manifest.get("bundleUrl") or ""
    if not url:
        return ""
    url = re.sub(r"^https?://[^/]+", base, url)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            r.read(512)                             # Metro only answers once the whole bundle is built
            return ""
    except urllib.error.HTTPError as e:
        return _error_text(e.read()) or f"The {platform} bundle failed (HTTP {e.code})."
    except Exception as e:
        return f"The {platform} bundle didn't load: {e}"


def metro_errors(text: str, limit: int = 6) -> list[str]:
    """The distinct errors in a piece of Metro output, each with a little context."""
    lines = text.splitlines()
    out: list[str] = []
    for i, line in enumerate(lines):
        if not ERROR_LINE.search(line):
            continue
        block = [line.strip()]
        for nxt in lines[i + 1:i + 8]:
            if not nxt.strip() or ERROR_LINE.search(nxt) or re.search(r"Bundled|Bundling", nxt):
                break
            if STACK_LINE.search(nxt) and "node_modules" in nxt:
                continue                   # framework frames say nothing about the app
            block.append(nxt.rstrip())
        msg = "\n".join(block)[:900]
        if msg not in out:
            out.append(msg)
        if len(out) >= limit:
            break
    return out


def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _detect_here(d: Path) -> dict | None:
    pkg = _read_json(d / "package.json")
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    if "expo" in deps:
        app = (_read_json(d / "app.json").get("expo") or {})
        style = str(app.get("userInterfaceStyle") or "light")
        bg = app.get("backgroundColor") or (app.get("splash") or {}).get("backgroundColor") or \
            ("#000000" if style == "dark" else "#ffffff")
        return {"kind": "expo", "dir": str(d), "name": app.get("name") or pkg.get("name") or d.name,
                "sdk": str(deps["expo"]).lstrip("^~"), "web_ready": all(x in deps for x in WEB_DEPS[:2]),
                "slug": app.get("slug") or "", "background": bg}
    if "react-native" in deps:
        return {"kind": "react-native", "dir": str(d), "name": pkg.get("name") or d.name,
                "web_ready": "react-native-web" in deps}
    pub = d / "pubspec.yaml"
    if pub.is_file():
        text = pub.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\s*flutter:", text, re.M):
            m = re.search(r"^name:\s*(\S+)", text, re.M)
            return {"kind": "flutter", "dir": str(d), "name": m.group(1) if m else d.name,
                    "web_ready": (d / "web").is_dir()}
    return None


def detect(directory: str) -> dict | None:
    """The mobile app in `directory` or one level below it (agents often
    create the app in a sub-folder of the project)."""
    if not directory or not os.path.isdir(directory):
        return None
    root = Path(directory)
    hit = _detect_here(root)
    if hit:
        return hit
    try:
        kids = sorted(p for p in root.iterdir() if p.is_dir() and p.name not in SKIP and not p.name.startswith("."))
    except OSError:
        return None
    for k in kids[:40]:
        hit = _detect_here(k)
        if hit:
            return hit
    return None


def lan_ip() -> str:
    """This computer's address on the local network (what the phone dials)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))           # no packet is sent; picks the outward interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def _free_port(start: int, taken: set[int] = frozenset()) -> int:
    """First port from `start` that nothing answers on and no managed server has
    claimed (a server still booting doesn't answer yet)."""
    for p in range(start, start + 40):
        if p in taken:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.2)
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    return start


def node_env(near: str = "") -> dict:
    """Environment for npm / npx / Metro (temp and caches off a full system
    drive — see runtime.roomy_env)."""
    from core.engine import runtime
    env = dict(os.environ)
    env.pop("CI", None)                       # Expo turns live reload off when CI is set
    env.pop("PORT", None)                     # CantoWork's own port must not leak into the app's server
    env.update(BROWSER="none", EXPO_NO_TELEMETRY="1", FORCE_COLOR="0")
    env.update(runtime.roomy_env(near))
    return env


def qr_svg(text: str) -> str:
    import segno
    import io
    buf = io.BytesIO()
    segno.make(text, error="m").save(buf, kind="svg", scale=6, border=2, dark="#111111", light="#ffffff",
                                    xmldecl=False, svgns=True)
    return buf.getvalue().decode("utf-8")


class MobilePreview:
    def __init__(self, cc):
        self.cc = cc
        self.jobs: dict[str, dict] = {}       # app dir (normcase) -> {"stage", "error"}

    # ── the app's dev server ───────────────────────────────────────────
    def server_for(self, app: dict) -> dict | None:
        want = os.path.normcase(os.path.abspath(app["dir"]))
        match = r"\bexpo\b|react-native|\bflutter\b" if app["kind"] != "react-native" else r"."
        for s in reversed(self.cc.servers.list()):
            if not s["alive"]:
                continue
            if os.path.normcase(os.path.abspath(s["cwd"])) == want and re.search(match, s["command"], re.I):
                return s
        return None

    def _taken(self) -> set[int]:
        return {s["port"] for s in self.cc.servers.list() if s["alive"] and s["port"]}

    def crashed_server(self, app: dict) -> dict | None:
        """The app's most recent dev server, when it exited without being stopped."""
        want = os.path.normcase(os.path.abspath(app["dir"]))
        for s in reversed(self.cc.servers.list()):
            if os.path.normcase(os.path.abspath(s["cwd"])) == want:
                return None if s["alive"] else s
        return None

    def _job(self, app: dict) -> dict:
        return self.jobs.setdefault(os.path.normcase(app["dir"]), {"stage": "", "error": ""})

    async def _run(self, cmd: str, cwd: str, timeout: int = 600) -> tuple[int, str]:
        from core.engine import runtime
        argv, _ = runtime.shell_argv("", cmd)
        kw = dict(cwd=cwd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                  stdin=asyncio.subprocess.DEVNULL, env=node_env(cwd))
        if os.name == "nt":
            kw["creationflags"] = runtime.creation_flags()
        proc = await asyncio.create_subprocess_exec(*argv, **kw)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            runtime.kill_tree(proc.pid)
            return 1, f"`{cmd}` took longer than {timeout}s."
        return proc.returncode or 0, out.decode("utf-8", errors="replace")[-4000:]

    async def start(self, directory: str, tunnel: bool = False, restart: bool = False, clear: bool = False) -> dict:
        app = detect(directory)
        if not app:
            raise RuntimeError("This project isn't an Expo, React Native or Flutter app yet.")
        job = self._job(app)
        running = self.server_for(app)
        if running and not restart:
            want_tunnel = "--tunnel" in running["command"]
            if want_tunnel == bool(tunnel):
                return self.status(directory)
        if job["stage"] in ("installing", "starting"):
            return self.status(directory)
        if running:
            self.cc.servers.stop(running["id"])
        job.update(stage="installing", error="", phone=[])
        await self._notify(directory)
        try:
            if app["kind"] == "expo":
                if not app["web_ready"]:
                    code, out = await self._run("npx expo install " + " ".join(WEB_DEPS), app["dir"])
                    if code:
                        raise RuntimeError("Couldn't add web support to the app (needed for the phone simulator):\n"
                                           + out[-1500:])
                if tunnel:
                    code, out = await self._run("npm ls -g @expo/ngrok --depth=0", app["dir"], 60)
                    if "@expo/ngrok" not in out:
                        code, out = await self._run("npm install -g @expo/ngrok@^4.1.0", app["dir"], 600)
                        if code:
                            raise RuntimeError("Couldn't install the tunnel helper (@expo/ngrok):\n" + out[-1500:])
                port = _free_port(EXPO_PORT, self._taken())
                cmd = (f"npx expo start --port {port}" + (" --tunnel" if tunnel else " --lan")
                       + (" --clear" if clear else ""))
                wait = 240 if tunnel else 150
            elif app["kind"] == "flutter":
                if not app["web_ready"]:
                    await self._run("flutter create --platforms web .", app["dir"], 300)
                port = _free_port(FLUTTER_PORT, self._taken())
                cmd = f"flutter run -d web-server --web-port {port} --web-hostname 0.0.0.0"
                wait = 240
            else:
                raise RuntimeError("Bare React Native apps have no web build to show in the simulator. Run it on "
                                   "a device or emulator (npx react-native run-android), or move it to Expo.")
            job["stage"] = "starting"
            await self._notify(directory)
            out = await self.cc.servers.start(cmd, app["dir"], port, wait, env=node_env(app["dir"]))
            if "exited right away" in out:
                raise RuntimeError(out)
            job["stage"] = ""
        except Exception as e:
            job.update(stage="", error=str(e)[:3000])
            log.warning("[CANTOCODE] mobile preview failed: %s", e)
        await self._notify(directory)
        return self.status(directory)

    async def _load(self, s: dict) -> tuple[int, list[str]]:
        """Request the app's page once; the HTTP status and the errors Metro
        logged while building and rendering it."""
        log_path = Path(s["log"])
        try:
            mark = log_path.stat().st_size
        except OSError:
            mark = 0
        http = await asyncio.to_thread(_get, f"http://localhost:{s['port']}", 240)
        await asyncio.sleep(1.5)                       # let Metro finish writing what it logged
        try:
            with open(log_path, "rb") as f:
                f.seek(mark)
                new = f.read().decode("utf-8", errors="replace")
        except OSError:
            new = ""
        return http, metro_errors(ANSI_RE.sub("", new))

    async def check(self, directory: str, typecheck: bool = True) -> dict:
        """Load the app like the simulator does and collect what broke.
        Returns {"alive", "http", "errors": [...], "types": [...]}."""
        app = detect(directory)
        s = app and self.server_for(app)
        if not s or not s["port"]:
            return {"alive": False, "http": 0, "errors": [], "types": []}
        tasks = [self._load(s)]
        if app["kind"] == "expo":
            tasks.append(self._phone_bundles(s["port"]))
        else:
            tasks.append(asyncio.sleep(0, result=[]))
        if typecheck and app["kind"] == "expo" and (Path(app["dir"]) / "tsconfig.json").is_file() \
                and (Path(app["dir"]) / "node_modules" / "typescript").is_dir():
            tasks.append(self._run("npx tsc --noEmit -p . --pretty false", app["dir"], 240))
        results = await asyncio.gather(*tasks, return_exceptions=True)
        http, errors = results[0] if isinstance(results[0], tuple) else (0, [])
        if errors and self.server_for(app):
            # Metro sometimes logs a passing error while files are still being
            # saved ("Requiring unknown module"); only what happens again counts.
            await asyncio.sleep(2)
            http, errors = await self._load(s)
        phone = results[1] if isinstance(results[1], list) else []
        if phone and self.server_for(app):
            phone = await self._phone_bundles(s["port"])      # a save in progress can fail once; re-check
        self._job(app)["phone"] = phone
        types: list[str] = []
        if len(results) > 2 and isinstance(results[2], tuple):
            code, out = results[2]
            # Only the kinds that crash at runtime (a missing export, module or name,
            # syntax errors) — Expo's own template isn't free of strict type errors.
            types = [l.strip() for l in out.splitlines()
                     if "node_modules" not in l and CRASH_TS.search(l)][:30]
        alive = bool(self.server_for(app))
        if not errors and http >= 500:
            errors = metro_errors(self.cc.servers.tail(s["id"], 120)) or [f"The app's page answered HTTP {http}."]
        if not alive:
            errors = errors or ["The dev server stopped. Its last output:\n" + self.cc.servers.tail(s["id"], 25)]
        await self._notify(directory)
        return {"alive": alive, "http": http, "errors": errors, "types": types, "phone": phone}

    async def _phone_bundles(self, port: int) -> list[str]:
        """What Expo Go would hit on Android and iOS (Android first; the second
        platform is only checked when the first one builds)."""
        out = []
        for platform in ("android", "ios"):
            err = await asyncio.to_thread(native_bundle, port, platform)
            if err:
                out.append(f"[{platform}] {err}")
                break
        return out

    def stop(self, directory: str) -> dict:
        app = detect(directory)
        s = app and self.server_for(app)
        if s:
            self.cc.servers.stop(s["id"])
        return self.status(directory)

    async def _notify(self, directory: str):
        try:
            await self.cc.broadcast({"type": "mobile", "directory": directory, "status": self.status(directory)})
        except Exception:
            pass

    # ── what the Phone panel shows ──────────────────────────────────────
    def status(self, directory: str) -> dict:
        app = detect(directory)
        if not app:
            return {"app": None}
        job = self._job(app)
        s = self.server_for(app)
        out = {"app": app, "stage": job["stage"], "error": job["error"], "server": None, "web_url": "",
               "expo_url": "", "qr": "", "tunnel": False, "lan_ip": lan_ip()}
        if not s:
            dead = None if job["stage"] or job["error"] else self.crashed_server(app)
            if dead:
                out["error"] = ("The app's dev server stopped unexpectedly. Its last output:\n"
                                + self.cc.servers.tail(dead["id"], 20))
            return out
        log_text = ""
        try:
            log_text = Path(s["log"]).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
        out["server"] = {"id": s["id"], "port": s["port"], "command": s["command"]}
        out["log"] = "\n".join(log_text.splitlines()[-25:])
        if s["port"]:
            out["web_url"] = f"http://localhost:{s['port']}"
        if app["kind"] == "expo":
            out["tunnel"] = "--tunnel" in s["command"]
            urls = EXP_URL.findall(log_text)
            url = next((u for u in reversed(urls) if ("exp.direct" in u) == out["tunnel"]), "")
            if not url and not out["tunnel"] and s["port"]:
                url = f"exp://{lan_ip()}:{s['port']}"
            out["expo_url"] = url.rstrip(".,)")
            # Never hand the phone a QR code for an app that won't load there:
            # Expo Go would just show its red error screen.
            out["phone_errors"] = list(job.get("phone") or [])
            if out["expo_url"] and not out["phone_errors"]:
                out["qr"] = qr_svg(out["expo_url"])
            elif out["tunnel"]:
                out["stage"] = out["stage"] or "tunnel"
        return out
