"""
CantoWork Setup — the small program users download from the website.

    CantoWork-Setup-win-x64.exe                       wizard (default)
    CantoWork-Setup-win-x64.exe /S [/D=<dir>]          silent install (IT / scripted)
    CantoWork-Setup-win-x64.exe --uninstall [/S]       uninstall (Apps & features uses this)

Developer / testing flags:
    --feed <url|path>      release manifest to install from (overrides release_config.json)
    --payload <zip>        install a local app zip without any server
    --no-desktop-shortcut  --no-start-menu  --launch-at-login  --launch   (silent mode)
    --keep-data            with --uninstall /S: keep %APPDATA%\\CantoWork (default for silent)
    --remove-data          with --uninstall /S: also delete accounts, memory and keys
"""

from __future__ import annotations

import functools
import json
import os
import re
import sys
import tempfile
import threading
import traceback
import webbrowser
from pathlib import Path

import engine
from engine import InstallError, InstallOptions, Installer

try:  # bundled by installer.spec; fall back when run from an odd checkout
    from version import __version__ as INSTALLER_VERSION
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        from version import __version__ as INSTALLER_VERSION
    except ImportError:
        INSTALLER_VERSION = "0.0.0"
LOG_PATH = Path(tempfile.gettempdir()) / "CantoWork-Setup.log"


def _res(rel: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / rel


def _release_config() -> dict:
    for p in (_res("release_config.json"), Path(__file__).resolve().parent.parent / "release_config.json"):
        try:
            return json.loads(p.read_text("utf-8"))
        except (OSError, ValueError):
            continue
    return {}


def _log(msg: str) -> None:
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(msg.rstrip() + "\n")
    except OSError:
        pass
    if sys.stdout:
        try:
            print(msg, flush=True)
        except Exception:
            pass


def _arg_value(flag: str) -> str | None:
    """Supports `--flag value`, `--flag=value` and NSIS-style `/D=value`."""
    for i, a in enumerate(sys.argv[1:], 1):
        if a == flag and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith(flag + "="):
            return a.split("=", 1)[1]
    return None


def _has(*flags: str) -> bool:
    return any(a.lower() in {f.lower() for f in flags} for a in sys.argv[1:])


def _download_origin_feed() -> str | None:
    """The manifest next to wherever this setup exe was downloaded from.

    Browsers stamp downloads with a Mark-of-the-Web stream that records the
    source URL (HostUrl). The website serves the installer, manifest and app
    package side by side, so that folder is the most reliable feed — it works
    for a local test server and for any download host without rebuilding."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return None
    try:
        with open(sys.executable + ":Zone.Identifier", encoding="utf-8", errors="ignore") as f:
            text = f.read()
    except OSError:
        return None
    m = re.search(r"^HostUrl=(https?://\S+)", text, re.M)
    if not m:
        return None
    base = m.group(1).split("?", 1)[0].rsplit("/", 1)[0] + "/"
    return base + f"manifest-{engine.platform_tag()}.json"


def _feed_reachable(url: str) -> bool:
    try:
        engine.fetch_manifest(url, timeout=6)
        return True
    except Exception as e:  # noqa: BLE001 - any failure means "try the next source"
        _log(f"Feed not usable: {url} ({e})")
        return False


@functools.lru_cache(maxsize=1)
def feed_url() -> str:
    """--feed, else a manifest beside the exe, else where the exe was
    downloaded from, else the website (site_url), else feed_url."""
    explicit = _arg_value("--feed")
    if explicit:
        return explicit
    beside = Path(sys.executable).with_name(f"manifest-{engine.platform_tag()}.json")
    if getattr(sys, "frozen", False) and beside.is_file():
        return str(beside)
    origin = _download_origin_feed()
    if origin and _feed_reachable(origin):
        _log(f"Using the release next to the download: {origin}")
        return origin
    cfg = _release_config()
    tpl = cfg.get("feed_url", "").replace("{platform}", engine.platform_tag())
    site = (cfg.get("site_url") or "").strip()
    if site:
        site_feed = site.rstrip("/") + f"/manifest-{engine.platform_tag()}.json"
        # Use the website's own copy unless only the release feed is reachable.
        if _feed_reachable(site_feed) or not (tpl and _feed_reachable(tpl)):
            _log(f"Using the release on the CantoWork website: {site_feed}")
            return site_feed
    return tpl


def load_manifest() -> dict:
    payload = _arg_value("--payload")
    m = engine.manifest_from_payload(payload) if payload else engine.fetch_manifest(feed_url())
    cfg = _release_config()
    m.setdefault("website", cfg.get("website", ""))
    return m


# ─────────────────────────────────────────────────────────────────────────────
# Single instance (two setups writing the same folder would corrupt it)
# ─────────────────────────────────────────────────────────────────────────────

def _acquire_single_instance() -> bool:
    if sys.platform != "win32":
        return True
    import ctypes
    k32 = ctypes.windll.kernel32
    k32.CreateMutexW(None, False, "Local\\CantoWork-Setup-Mutex")
    return k32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def _message_box(text: str, title: str = "CantoWork Setup", flags: int = 0x40) -> int:
    if sys.platform == "win32":
        import ctypes
        return ctypes.windll.user32.MessageBoxW(None, text, title, flags | 0x10000)
    _log(text)
    return 1


# ─────────────────────────────────────────────────────────────────────────────
# Silent mode
# ─────────────────────────────────────────────────────────────────────────────

def run_silent_install() -> int:
    try:
        m = load_manifest()
        opts = InstallOptions(
            install_dir=engine.normalize_install_dir(_arg_value("/D") or _arg_value("--dir") or ""),
            data_root=Path(_arg_value("--data-root") or engine.default_data_root()),
            desktop_shortcut=not _has("--no-desktop-shortcut"),
            start_menu_shortcut=not _has("--no-start-menu"),
            launch_at_login=_has("--launch-at-login"),
            feed_url=feed_url(),
        )
        last = {"phase": None, "pct": -10}

        def prog(phase, frac, detail):
            pct = int(frac * 100)
            if phase != last["phase"] or pct >= last["pct"] + 10:
                last.update(phase=phase, pct=pct)
                _log(f"[{phase}] {pct}% {detail}")

        Installer(m, opts, prog, _log).run()
        if _has("--launch"):
            engine.launch_app(opts.install_dir)
        return 0
    except InstallError as e:
        _log(f"ERROR: {e}")
        return 1
    except Exception:
        _log(traceback.format_exc())
        return 2


def run_silent_uninstall() -> int:
    try:
        info = engine.existing_install()
        d = Path(_arg_value("/D") or (info or {}).get("dir") or _self_install_dir())
        engine.uninstall(d, remove_data=_has("--remove-data"), log=_log)
        return 0
    except InstallError as e:
        _log(f"ERROR: {e}")
        return 1


def _self_install_dir() -> str:
    """When run as 'Uninstall CantoWork.exe' the install dir is our own folder."""
    return str(Path(sys.executable).resolve().parent)


# ─────────────────────────────────────────────────────────────────────────────
# Wizard ↔ JavaScript bridge (exposed as window.pywebview.api.*)
# ─────────────────────────────────────────────────────────────────────────────

class Api:
    def __init__(self, mode: str):
        self._mode = mode
        self._window = None
        self._installer: Installer | None = None
        self._manifest: dict | None = None

    def bind(self, window) -> None:
        self._window = window

    def _push(self, fn: str, *args) -> None:
        if self._window is not None:
            payload = ",".join(json.dumps(a) for a in args)
            try:
                self._window.evaluate_js(f"window.Setup && Setup.{fn}({payload})")
            except Exception:
                pass

    # -- state --------------------------------------------------------------
    def get_state(self):
        existing = engine.existing_install()
        default_dir = Path(existing["dir"]) if existing else engine.default_install_dir()
        data_root = Path((existing or {}).get("data_root") or engine.default_data_root())
        eula = ""
        try:
            eula = _res("ui/eula.txt").read_text("utf-8")
        except OSError:
            pass
        return {
            "mode": self._mode,
            "installer_version": INSTALLER_VERSION,
            "platform": engine.platform_tag(),
            "default_dir": str(default_dir),
            "data_root": str(data_root),
            "existing": existing,
            "eula": eula,
            "log_path": str(LOG_PATH),
        }

    def fetch_manifest(self):
        try:
            self._manifest = load_manifest()
            pkg = self._manifest["package"]
            return {"ok": True, "version": self._manifest.get("version"),
                    "size": pkg["size"], "installed_size": pkg.get("installed_size") or 0,
                    "notes": self._manifest.get("notes", ""),
                    "offline": bool(self._manifest.get("offline"))}
        except InstallError as e:
            _log(f"Manifest error: {e}")
            return {"ok": False, "error": str(e)}

    def check_dir(self, raw: str):
        try:
            d = engine.normalize_install_dir(raw)
        except InstallError as e:
            return {"ok": False, "error": str(e)}
        need = 0
        if self._manifest:
            need = Installer(self._manifest, InstallOptions(install_dir=d)).required_bytes()
        free = engine.free_bytes(d)
        return {"ok": True, "dir": str(d), "free": free, "need": need,
                "enough": (not need) or (not free) or free >= need}

    def browse_folder(self, current: str = ""):
        import webview
        start = current if current and os.path.isdir(current) else str(Path.home())
        picked = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=start)
        if not picked:
            return None
        return picked[0] if isinstance(picked, (list, tuple)) else picked

    # -- install ------------------------------------------------------------
    def start_install(self, o: dict):
        if self._installer is not None:
            return {"ok": False, "error": "Already installing."}
        try:
            if not self._manifest:
                self._manifest = load_manifest()
            opts = InstallOptions(
                install_dir=engine.normalize_install_dir(o.get("dir", "")),
                data_root=Path(o.get("data_root") or engine.default_data_root()),
                desktop_shortcut=bool(o.get("desktop", True)),
                start_menu_shortcut=bool(o.get("start_menu", True)),
                launch_at_login=bool(o.get("autostart", False)),
                api_keys={k: v for k, v in (o.get("keys") or {}).items() if isinstance(v, str)},
                feed_url=feed_url(),
            )
        except InstallError as e:
            return {"ok": False, "error": str(e)}

        self._installer = Installer(
            self._manifest, opts,
            progress=lambda ph, f, d: self._push("onProgress", ph, f, d),
            log=lambda s: (_log(s), self._push("onLog", s)),
        )

        def work():
            try:
                self._installer.run()
                self._push("onDone", {"dir": str(opts.install_dir), "version": self._installer.version})
            except InstallError as e:
                _log(f"ERROR: {e}")
                self._push("onError", str(e), isinstance(e, engine.Cancelled))
            except Exception as e:
                _log(traceback.format_exc())
                self._push("onError", f"Unexpected error: {e}", False)
            finally:
                self._installer = None

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def cancel_install(self):
        if self._installer:
            self._installer.cancel_event.set()
        return True

    def launch(self, install_dir: str):
        try:
            engine.launch_app(Path(install_dir))
            return {"ok": True}
        except OSError as e:
            return {"ok": False, "error": str(e)}

    # -- uninstall ------------------------------------------------------------
    def start_uninstall(self, remove_data: bool):
        info = engine.existing_install() or {}
        d = Path(info.get("dir") or _self_install_dir())

        def work():
            try:
                engine.uninstall(d, remove_data=bool(remove_data),
                                 log=lambda s: (_log(s), self._push("onLog", s)))
                self._push("onDone", {"dir": str(d)})
            except InstallError as e:
                self._push("onError", str(e), False)
            except Exception as e:
                _log(traceback.format_exc())
                self._push("onError", f"Unexpected error: {e}", False)

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    # -- window chrome ------------------------------------------------------
    def open_url(self, url: str):
        if url.startswith(("https://", "http://")):
            webbrowser.open(url)
        return True

    def open_log(self):
        if LOG_PATH.exists() and sys.platform == "win32":
            os.startfile(LOG_PATH)  # noqa: S606 — our own log file
        return True

    def minimize(self):
        self._window.minimize()

    def close(self):
        if self._installer:
            self._installer.cancel_event.set()
        self._window.destroy()


def run_wizard(mode: str) -> int:
    try:
        import webview
    except Exception:
        _log(traceback.format_exc())
        return _webview_missing()

    api = Api(mode)
    window = webview.create_window(
        title="CantoWork Setup" if mode == "install" else "Uninstall CantoWork",
        url=str(_res("ui/setup.html")),
        js_api=api, width=980, height=640, resizable=False,
        frameless=True, easy_drag=False, background_color="#fbfaf7",
    )
    api.bind(window)
    try:
        # Never pass storage_path with private_mode: pywebview rmtree()s that
        # folder on exit. Left unset it uses its own throwaway temp dir.
        webview.start(gui="edgechromium" if sys.platform == "win32" else None,
                      private_mode=True)
    except Exception:
        _log(traceback.format_exc())
        return _webview_missing()
    return 0


def _webview_missing() -> int:
    url = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
    if _message_box(
            "CantoWork Setup needs the Microsoft Edge WebView2 Runtime, which is missing "
            "on this PC.\n\nOpen the Microsoft download page now? Run CantoWork Setup "
            "again after installing it.", flags=0x04 | 0x30) == 6:  # MB_YESNO, IDYES
        webbrowser.open(url)
    return 3


def main() -> int:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    _log(f"--- CantoWork Setup {INSTALLER_VERSION} · args: {' '.join(sys.argv[1:])}")
    uninstall_mode = _has("--uninstall") or Path(sys.executable).name.lower() == engine.UNINSTALLER_NAME.lower()
    silent = _has("/S", "--silent")

    if not _acquire_single_instance():
        if not silent:
            _message_box("CantoWork Setup is already running.")
        return 4

    if silent:
        return run_silent_uninstall() if uninstall_mode else run_silent_install()
    return run_wizard("uninstall" if uninstall_mode else "install")


if __name__ == "__main__":
    sys.exit(main())
