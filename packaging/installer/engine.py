"""
CantoWork Setup — install / uninstall engine (no UI).

The wizard (cantowork_setup.py) and silent mode both drive this module, so every
step here must be safe to re-run: a second install over an existing one is an
upgrade, and a failed install leaves the previous version untouched.

Layout produced on Windows (per-user, no admin rights needed):

    <install_dir>\\                    default %LOCALAPPDATA%\\Programs\\CantoWork
        CantoWork.exe, _internal\\       the app (replaced wholesale on upgrade)
        install.json                 tells the app it is installed + where data lives
        Uninstall CantoWork.exe         copy of this setup program
    <data_root>\\                      default %APPDATA%\\CantoWork (never touched on upgrade)
        .env, data\\, logs\\

Layout on macOS (per-user, no password prompt):

    /Applications/CantoWork.app      (~/Applications when /Applications isn't writable)
    ~/Library/Application Support/CantoWork/     .env, data/, logs/

Nothing is written inside the .app (that would break its code signature): the
app treats itself as installed whenever it runs from a bundle. There is no
uninstaller on macOS; dragging the app to the Trash is the uninstall.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

APP_NAME = "CantoWork"
APP_EXE = "CantoWork.exe" if sys.platform == "win32" else "CantoWork"
IS_MAC = sys.platform == "darwin"
APP_BUNDLE = f"{APP_NAME}.app"          # macOS: the app is this bundle inside install_dir
UNINSTALLER_NAME = f"Uninstall {APP_NAME}.exe"
INSTALL_MANIFEST = "install.json"
UNINSTALL_REG_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_NAME}"
# cantowork:// links from the website's "Open CantoWork" button
PROTOCOL_REG_KEY = r"Software\Classes\cantowork"
USER_AGENT = "CantoWork-Setup/1.0"
_HEADROOM = 300 * 1024 * 1024  # spare bytes required beyond download + unpacked size
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def _make_ssl_context():
    """Trusted root certificates for HTTPS. A frozen Python on macOS has no CA
    list of its own (python.org's "Install Certificates" step never runs on the
    user's Mac), so ship certifi's bundle and use it everywhere."""
    import ssl
    if sys.platform != "darwin":
        return ssl.create_default_context()      # Windows: the system certificate store
    try:
        import certifi
        cafile = certifi.where()
        if os.path.isfile(cafile):
            os.environ.setdefault("SSL_CERT_FILE", cafile)   # anything else using ssl defaults
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass
    return ssl.create_default_context()


SSL_CONTEXT = _make_ssl_context()

ProgressFn = Callable[[str, float, str], None]  # (phase, fraction 0..1, detail)
LogFn = Callable[[str], None]


class InstallError(Exception):
    """A failure the user should see verbatim."""


class Cancelled(InstallError):
    pass


# ─────────────────────────────────────────────────────────────────────────────
# Platform + locations
# ─────────────────────────────────────────────────────────────────────────────

def platform_tag() -> str:
    if sys.platform == "win32":
        return "win-x64"
    if sys.platform == "darwin":
        import platform
        return "mac-arm64" if platform.machine() == "arm64" else "mac-x64"
    return "linux-x64"


def default_install_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Programs" / APP_NAME
    if sys.platform == "darwin":
        # The folder that holds CantoWork.app. Admin accounts can write to
        # /Applications without a password; standard accounts get their own.
        system_apps = Path("/Applications")
        return system_apps if os.access(system_apps, os.W_OK) else Path.home() / "Applications"
    return Path.home() / ".local" / "share" / "cantowork-app"


def default_data_root() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_NAME


def normalize_install_dir(raw: str) -> Path:
    """Expand the user's choice; never install into a bare drive root or a
    non-empty foreign folder (we append \\CantoWork instead)."""
    raw = os.path.expandvars(os.path.expanduser((raw or "").strip().strip('"')))
    if not raw:
        return default_install_dir()
    p = Path(raw)
    if IS_MAC:
        # On macOS the choice is the folder that holds CantoWork.app, not a folder of our own.
        if not p.is_absolute():
            raise InstallError("Please choose a full folder path, e.g. /Applications.")
        return p.parent if p.name == APP_BUNDLE else p
    if not p.is_absolute():
        raise InstallError("Please choose a full folder path, e.g. D:\\Apps\\CantoWork.")
    if p == Path(p.anchor):
        return p / APP_NAME
    if p.is_dir() and any(p.iterdir()) and not (p / INSTALL_MANIFEST).exists() \
            and p.name.lower() != APP_NAME.lower():
        return p / APP_NAME
    return p


def free_bytes(path: Path) -> int:
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return shutil.disk_usage(probe).free
    except OSError:
        return 0


def existing_install() -> dict | None:
    """The currently installed CantoWork (from the Apps & features entry)."""
    if IS_MAC:
        import plistlib
        for parent in (Path("/Applications"), Path.home() / "Applications"):
            plist = parent / APP_BUNDLE / "Contents" / "Info.plist"
            if plist.is_file():
                try:
                    ver = plistlib.loads(plist.read_bytes()).get("CFBundleShortVersionString", "")
                except Exception:
                    ver = ""
                return {"dir": str(parent), "version": ver, "data_root": str(default_data_root())}
        return None
    if sys.platform != "win32":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_KEY) as k:
            loc = winreg.QueryValueEx(k, "InstallLocation")[0]
            ver = winreg.QueryValueEx(k, "DisplayVersion")[0]
    except OSError:
        return None
    info = {"dir": loc, "version": ver}
    try:
        info.update(json.loads((Path(loc) / INSTALL_MANIFEST).read_text("utf-8")))
    except (OSError, ValueError):
        pass
    return info


# ─────────────────────────────────────────────────────────────────────────────
# Release feed
# ─────────────────────────────────────────────────────────────────────────────

def _is_url(s: str) -> bool:
    return urllib.parse.urlparse(s).scheme in ("http", "https", "file")


def fetch_manifest(feed: str, timeout: float = 20) -> dict:
    """Load the release manifest from a URL or local path and resolve the
    package location against it (so manifests can use relative file names)."""
    try:
        if _is_url(feed):
            req = urllib.request.Request(feed, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as r:
                base = r.geturl()
                raw = r.read()
        else:
            path = Path(feed).resolve()
            base = path.as_uri()
            raw = path.read_bytes()
    except OSError as e:
        raise InstallError(f"Couldn't reach the CantoWork download server.\n{e}") from e
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError as e:
        raise InstallError(f"The release information from the server is invalid.\n{e}") from e

    pkg = data.get("package") or {}
    for key in ("url", "sha256", "size"):
        if not pkg.get(key):
            raise InstallError(f"Release manifest is missing package.{key}.")
    if data.get("platform") and data["platform"] != platform_tag():
        raise InstallError(f"This release is for {data['platform']}, not {platform_tag()}.")
    pkg["url"] = urllib.parse.urljoin(base, pkg["url"])
    for piece in pkg.get("parts") or []:
        piece["url"] = urllib.parse.urljoin(base, piece["url"])
    if pkg.get("parts") and sum(int(x["size"]) for x in pkg["parts"]) != int(pkg["size"]):
        raise InstallError("Release manifest is inconsistent (piece sizes don't add up).")
    data["package"] = pkg
    return data


def manifest_from_payload(payload: str) -> dict:
    """Offline install from a local app zip (no manifest, no hash to check
    against — we hash it for the record only)."""
    p = Path(payload).resolve()
    if not p.is_file():
        raise InstallError(f"Payload not found: {p}")
    version = "0.0.0"
    with zipfile.ZipFile(p) as zf:
        try:
            meta = json.loads(zf.read(f"{APP_NAME}/release.json").decode("utf-8"))
            version = meta.get("version", version)
        except (KeyError, ValueError):
            pass
        unpacked = sum(i.file_size for i in zf.infolist())
    return {"version": version, "platform": platform_tag(), "offline": True,
            "package": {"url": p.as_uri(), "sha256": "", "size": p.stat().st_size,
                        "installed_size": unpacked}}


# ─────────────────────────────────────────────────────────────────────────────
# Options + the installer
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class InstallOptions:
    install_dir: Path = field(default_factory=default_install_dir)
    data_root: Path = field(default_factory=default_data_root)
    desktop_shortcut: bool = True
    start_menu_shortcut: bool = True
    launch_at_login: bool = False
    api_keys: dict[str, str] = field(default_factory=dict)
    feed_url: str = ""


class Installer:
    def __init__(self, manifest: dict, opts: InstallOptions,
                 progress: ProgressFn | None = None, log: LogFn | None = None):
        self.m = manifest
        self.o = opts
        self._progress = progress or (lambda *a: None)
        self._log = log or (lambda s: None)
        self.cancel_event = threading.Event()

    # -- helpers ------------------------------------------------------------
    def log(self, msg: str) -> None:
        self._log(msg)

    def progress(self, phase: str, frac: float, detail: str = "") -> None:
        self._progress(phase, max(0.0, min(1.0, frac)), detail)

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise Cancelled("Installation cancelled.")

    @property
    def version(self) -> str:
        return str(self.m.get("version", "0.0.0"))

    def required_bytes(self) -> int:
        pkg = self.m["package"]
        return int(pkg["size"]) + int(pkg.get("installed_size") or pkg["size"] * 3) + _HEADROOM

    def _work_dir(self) -> Path:
        """Where the download (and, on macOS, the unpacked app) waits before it is moved in."""
        if IS_MAC:
            return Path.home() / "Library" / "Caches" / "CantoWork-Setup"
        return self.o.install_dir / ".downloads"

    # -- main flow ------------------------------------------------------------
    def run(self) -> Path:
        if IS_MAC:
            return self._run_mac()
        d = self.o.install_dir
        self.log(f"Installing {APP_NAME} {self.version} to {d}")
        self.log(f"User data folder: {self.o.data_root}")

        need, have = self.required_bytes(), free_bytes(d)
        if have and have < need:
            raise InstallError(
                f"Not enough disk space on {Path(d).anchor or d}: "
                f"{_fmt(need)} needed, {_fmt(have)} free. Choose another drive.")

        d.mkdir(parents=True, exist_ok=True)
        _probe_writable(d)
        stop_running_app(d, self.log)

        zip_path = self._download()
        self._check_cancel()
        staging = self._extract(zip_path)
        self._check_cancel()

        self.progress("install", 0.9, "Moving files into place")
        self._swap_in(staging)
        try:
            zip_path.unlink()
            shutil.rmtree(d / ".downloads", ignore_errors=True)
        except OSError:
            pass

        self.progress("configure", 0.93, "Saving your settings")
        self._write_user_config()
        self._install_uninstaller()
        shortcuts = self._create_shortcuts()
        self._write_install_manifest(shortcuts)
        self._register_uninstall()
        self._register_protocol()

        self.progress("done", 1.0, f"{APP_NAME} {self.version} is installed")
        self.log("Install complete.")
        return d / APP_EXE

    def _run_mac(self) -> Path:
        """macOS: put CantoWork.app into the chosen Applications folder."""
        parent = self.o.install_dir
        app = parent / APP_BUNDLE
        work = self._work_dir()
        self.log(f"Installing {APP_NAME} {self.version} to {app}")
        self.log(f"User data folder: {self.o.data_root}")

        need, have = self.required_bytes(), free_bytes(parent)
        if have and have < need:
            raise InstallError(f"Not enough disk space: {_fmt(need)} needed, {_fmt(have)} free.")
        parent.mkdir(parents=True, exist_ok=True)
        _probe_writable(parent)

        zip_path = self._download()
        self._check_cancel()

        staging = work / f"staging-{self.version}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        # ditto keeps the symlinks and executable bits inside the .app; Python's
        # zipfile drops both and the app would not start.
        proc = subprocess.Popen(["/usr/bin/ditto", "-x", "-k", str(zip_path), str(staging)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        frac = 0.0
        while proc.poll() is None:
            if self.cancel_event.is_set():
                proc.kill()
                shutil.rmtree(staging, ignore_errors=True)
                raise Cancelled("Installation cancelled.")
            frac += (0.85 - frac) * 0.04          # no file count from ditto: ease towards 85%
            self.progress("install", frac, "Unpacking the app")
            time.sleep(0.4)
        if proc.returncode:
            err = (proc.stderr.read() if proc.stderr else "").strip()
            raise InstallError(f"Couldn't unpack the app.\n{err}")
        new_app = staging / APP_BUNDLE
        if not (new_app / "Contents" / "MacOS" / APP_EXE).is_file():
            raise InstallError(f"Package is missing {APP_BUNDLE}.")
        self.log("Unpacked the app")

        stop_running_app(parent, self.log)
        self.progress("install", 0.9, "Moving the app into place")
        previous = None
        try:
            if app.exists():
                previous = work / f"previous-{int(time.time())}.app"
                shutil.move(str(app), str(previous))
            shutil.move(str(new_app), str(app))
        except OSError as e:
            if previous is not None and previous.exists() and not app.exists():
                shutil.move(str(previous), str(app))      # put the old version back
            raise InstallError(f"Couldn't put {APP_BUNDLE} in {parent}. Is {APP_NAME} still open?\n{e}") from e
        if previous is not None:
            shutil.rmtree(previous, ignore_errors=True)
        shutil.rmtree(staging, ignore_errors=True)
        try:
            zip_path.unlink()
        except OSError:
            pass

        # Best effort: clear any quarantine flag and tell macOS about the app now,
        # so cantowork:// sign-in links work before its first launch.
        subprocess.run(["/usr/bin/xattr", "-dr", "com.apple.quarantine", str(app)], capture_output=True)
        lsregister = ("/System/Library/Frameworks/CoreServices.framework/Frameworks/"
                      "LaunchServices.framework/Support/lsregister")
        if os.path.exists(lsregister):
            subprocess.run([lsregister, "-f", str(app)], capture_output=True)

        self.progress("configure", 0.93, "Saving your settings")
        self._write_user_config()

        self.progress("done", 1.0, f"{APP_NAME} {self.version} is installed")
        self.log("Install complete.")
        return app

    # -- download -----------------------------------------------------------
    def _download(self) -> Path:
        pkg = self.m["package"]
        url, total, want = pkg["url"], int(pkg["size"]), (pkg.get("sha256") or "").lower()
        dl_dir = self._work_dir()
        dl_dir.mkdir(parents=True, exist_ok=True)
        name = Path(urllib.parse.urlparse(url).path).name or f"cantowork-{self.version}.zip"
        part = dl_dir / (name + ".part")
        final = dl_dir / name

        local = url.startswith("file:")
        # A bad byte range (proxy, antivirus, flaky Wi-Fi) only shows up in the hash,
        # so a mismatch gets one clean re-download before we give up.
        for attempt in (1, 2):
            if local:
                src = Path(urllib.request.url2pathname(urllib.parse.urlparse(url).path))
                self.log(f"Using local package {src}")
                self._copy_with_progress(src, part, total)
            elif pkg.get("parts"):
                self._http_download_parts(pkg["parts"], part, total)
            else:
                self._http_download(url, part, total)

            self.progress("verify", 0.0, "Verifying download integrity")
            got = _sha256(part, lambda f: self.progress("verify", f, "Verifying download integrity"),
                          self.cancel_event)
            if not want or got == want:
                break
            size = part.stat().st_size
            part.unlink(missing_ok=True)
            self.log(f"Checksum mismatch on attempt {attempt}: got {got} ({size:,} bytes), "
                     f"expected {want} ({total:,} bytes)")
            if attempt == 2 or local:
                raise InstallError("The download was corrupted (checksum mismatch). "
                                   "Please check your connection and run setup again.")
            self.progress("download", 0.0, "Download was damaged — downloading again")
        self.log(f"SHA-256 {got} {'verified' if want else '(offline package)'}")
        os.replace(part, final)
        return final

    def _http_download_parts(self, parts: list, part: Path, total: int) -> None:
        """The package is split into pieces (static hosts cap single-file size).
        Pieces are fetched in order into one file; a restart resumes inside the
        piece where the last attempt stopped."""
        offset = 0
        for i, piece in enumerate(parts, 1):
            size = int(piece["size"])
            have = part.stat().st_size if part.exists() else 0
            if have < offset + size:
                self.log(f"Downloading piece {i} of {len(parts)}")
                self._http_download(piece["url"], part, total, offset=offset, size=size)
            offset += size

    def _http_download(self, url: str, part: Path, total: int, offset: int = 0, size: int = 0) -> None:
        """Download `url` into `part` starting at byte `offset` of the file.
        `size` is this download's length (defaults to the whole package)."""
        size = size or (total - offset if total else 0)
        attempts = 0
        while True:
            on_disk = part.stat().st_size if part.exists() else 0
            have = max(0, on_disk - offset)
            if size and have > size:  # leftover junk from an older attempt
                self._truncate(part, offset)
                have = 0
            if size and have == size:
                return
            headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
            if have:
                headers["Range"] = f"bytes={have}-"
                self.log(f"Resuming download at {_fmt(offset + have)}")
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=60, context=SSL_CONTEXT) as r:
                    if have and r.status != 206:  # server ignored Range — restart this piece
                        have = 0
                    size = size or int(r.headers.get("Content-Length") or 0) + have
                    total = total or offset + size
                    self._truncate(part, offset + have)
                    self._pump(r, part, offset + have, total, append=True)
                got = (part.stat().st_size if part.exists() else 0) - offset
                if not size or got == size:
                    return
                # The connection closed early without an error: resume from here.
                raise ConnectionError(f"connection closed at {_fmt(offset + got)} of {_fmt(total)}")
            except Cancelled:
                raise
            except urllib.error.HTTPError as e:
                # The server answered and said no: retrying won't change that.
                if e.code in (401, 403, 404, 410, 451):
                    detail = ""
                    try:
                        detail = e.read(200).decode("utf-8", "replace").strip()
                    except Exception:
                        pass
                    self.log(f"Download refused: HTTP {e.code} {detail}".rstrip())
                    raise InstallError(
                        "The CantoWork download server isn't available right now "
                        f"(HTTP {e.code}). This is on our side, not your connection. "
                        "Please try again later, or download the latest setup from the website.") from e
                attempts += 1
                if attempts > 5:
                    raise InstallError(f"Download failed after several retries.\n{e}") from e
                wait = min(2 ** attempts, 20)
                self.log(f"Server busy (HTTP {e.code}); retrying in {wait}s")
                self.progress("download", (offset + have) / total if total else 0, f"Server busy — retrying in {wait}s")
                if self.cancel_event.wait(wait):
                    raise Cancelled("Installation cancelled.")
            except (OSError, http.client.HTTPException) as e:
                now_have = max(0, (part.stat().st_size if part.exists() else 0) - offset)
                # Only stalls count against the limit; a drop after real progress just resumes.
                attempts = 1 if now_have > have else attempts + 1
                have = now_have
                if attempts > 5:
                    raise InstallError(f"Download failed after several retries.\n{e}") from e
                wait = min(2 ** attempts, 20)
                self.log(f"Network hiccup ({e}); retrying in {wait}s")
                self.progress("download", (offset + have) / total if total else 0, f"Connection lost — retrying in {wait}s")
                if self.cancel_event.wait(wait):
                    raise Cancelled("Installation cancelled.")

    @staticmethod
    def _truncate(path: Path, length: int) -> None:
        with open(path, "ab") as f:
            f.truncate(length)

    def _copy_with_progress(self, src: Path, dst: Path, total: int) -> None:
        with open(src, "rb") as r:
            self._pump(r, dst, 0, total or src.stat().st_size, append=False)

    def _pump(self, stream, dst: Path, have: int, total: int, append: bool) -> None:
        t0, done, last = time.monotonic(), have, 0.0
        with open(dst, "ab" if append else "wb") as f:
            while True:
                self._check_cancel()
                chunk = stream.read(512 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if now - last > 0.15:
                    last = now
                    rate = (done - have) / max(now - t0, 1e-3)
                    eta = (total - done) / rate if rate > 0 and total else 0
                    self.progress("download", done / total if total else 0,
                                  f"{_fmt(done)} of {_fmt(total)} · {_fmt(rate)}/s"
                                  + (f" · {_eta(eta)} left" if eta else ""))

    # -- unpack + swap ------------------------------------------------------
    def _extract(self, zip_path: Path) -> Path:
        staging = self.o.install_dir / f".staging-{self.version}"
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True)
        root = staging.resolve()
        with zipfile.ZipFile(zip_path) as zf:
            infos = zf.infolist()
            total = sum(i.file_size for i in infos) or 1
            done = 0
            for i, info in enumerate(infos):
                self._check_cancel()
                target = (staging / info.filename).resolve()
                if os.path.commonpath([root, target]) != str(root):  # zip-slip guard
                    raise InstallError(f"Unsafe path in package: {info.filename}")
                zf.extract(info, staging)
                done += info.file_size
                if i % 40 == 0:
                    self.progress("install", 0.85 * done / total, f"Unpacking {i + 1:,} of {len(infos):,} files")
        exe = next(staging.rglob(APP_EXE), None)
        if exe is None:
            raise InstallError(f"Package is missing {APP_EXE}.")
        self.log(f"Unpacked {len(infos):,} files")
        return exe.parent

    def _swap_in(self, app_root: Path) -> None:
        """Replace the previous app files with the freshly unpacked ones.
        Only app entries are touched; install.json/uninstaller are rewritten
        after, and nothing under the user's data root lives here."""
        d = self.o.install_dir
        keep = {".downloads", INSTALL_MANIFEST, UNINSTALLER_NAME}
        for old in list(d.iterdir()):
            if old.name in keep or old.name.startswith(".staging-") or old == app_root:
                continue
            _remove(old)
        for item in list(app_root.iterdir()):
            target = d / item.name
            if target.exists():
                _remove(target)
            os.replace(item, target)
        for staging in d.glob(".staging-*"):
            shutil.rmtree(staging, ignore_errors=True)

    # -- configuration --------------------------------------------------------
    def _write_user_config(self) -> None:
        root = self.o.data_root
        (root / "data").mkdir(parents=True, exist_ok=True)
        (root / "logs").mkdir(parents=True, exist_ok=True)
        # This wizard is the first-run setup now — stop the app from opening
        # its legacy tkinter key wizard (keys can be added in the HUD later).
        (root / "data" / ".setup_complete").write_text("installer", encoding="utf-8")
        keys = {k: v.strip() for k, v in self.o.api_keys.items() if v and v.strip()}
        env = root / ".env"
        if keys:
            merge_env_file(env, keys)
            self.log(f"Saved {len(keys)} API key(s) to {env}")
        elif not env.exists():
            env.write_text("# CantoWork API keys — add yours here or in the app's Providers page.\n",
                           encoding="utf-8")

    def _install_uninstaller(self) -> None:
        if not getattr(sys, "frozen", False):
            return  # running from source: nothing to copy
        src = Path(sys.executable).resolve()
        dst = (self.o.install_dir / UNINSTALLER_NAME).resolve()
        if src != dst:
            shutil.copy2(src, dst)

    def _create_shortcuts(self) -> list[str]:
        if sys.platform != "win32":
            return []
        exe = self.o.install_dir / APP_EXE
        wanted = {
            "Desktop": self.o.desktop_shortcut,
            "Programs": self.o.start_menu_shortcut,
            "Startup": self.o.launch_at_login,
        }
        created = []
        for folder, on in wanted.items():
            lnk = Path(_shell_folder(folder)) / f"{APP_NAME}.lnk"
            if on:
                _make_shortcut(lnk, exe, "CantoWork — your AI assistant")
                created.append(str(lnk))
            elif lnk.exists():  # option turned off on upgrade
                lnk.unlink(missing_ok=True)
        self.log(f"Shortcuts: {', '.join(created) or 'none'}")
        return created

    def _write_install_manifest(self, shortcuts: list[str]) -> None:
        info = {
            "app": APP_NAME,
            "version": self.version,
            "platform": platform_tag(),
            "installed_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "install_dir": str(self.o.install_dir),
            "data_root": str(self.o.data_root),
            "feed_url": self.o.feed_url,
            "shortcuts": shortcuts,
        }
        (self.o.install_dir / INSTALL_MANIFEST).write_text(json.dumps(info, indent=2), encoding="utf-8")

    def _register_uninstall(self) -> None:
        if sys.platform != "win32":
            return
        import winreg
        d = self.o.install_dir
        uninst = d / UNINSTALLER_NAME
        size_kb = sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) // 1024
        values = {
            "DisplayName": APP_NAME,
            "DisplayVersion": self.version,
            "Publisher": self.m.get("publisher", APP_NAME),
            "DisplayIcon": f"{d / APP_EXE},0",
            "InstallLocation": str(d),
            "UninstallString": f'"{uninst}" --uninstall',
            "QuietUninstallString": f'"{uninst}" --uninstall /S',
            "URLInfoAbout": self.m.get("website", ""),
            "InstallDate": _dt.date.today().strftime("%Y%m%d"),
        }
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_KEY) as k:
            for name, val in values.items():
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, val)
            winreg.SetValueEx(k, "EstimatedSize", 0, winreg.REG_DWORD, min(size_kb, 0xFFFFFFFF))
            winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
            winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


    def _register_protocol(self) -> None:
        """Let the website hand a sign-in over with a cantowork:// link (the app
        re-registers this on every launch too, in case the folder moves)."""
        if sys.platform != "win32":
            return
        import winreg
        exe = self.o.install_dir / APP_EXE
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PROTOCOL_REG_KEY) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f"URL:{APP_NAME}")
            winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PROTOCOL_REG_KEY + r"\DefaultIcon") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f"{exe},0")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PROTOCOL_REG_KEY + r"\shell\open\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, f'"{exe}" --handoff "%1"')


# ─────────────────────────────────────────────────────────────────────────────
# Uninstall
# ─────────────────────────────────────────────────────────────────────────────

def uninstall(install_dir: Path, remove_data: bool, log: LogFn = print) -> None:
    install_dir = Path(install_dir)
    if IS_MAC:
        app = install_dir / APP_BUNDLE
        if not app.exists():
            raise InstallError(f"No {APP_NAME} installation found in {install_dir}.")
        stop_running_app(install_dir, log)
        shutil.rmtree(app, ignore_errors=True)
        if remove_data:
            root = default_data_root()
            if root.is_dir():
                shutil.rmtree(root, ignore_errors=True)
                log(f"Removed user data {root}")
        log("Uninstall complete.")
        return
    info: dict = {}
    try:
        info = json.loads((install_dir / INSTALL_MANIFEST).read_text("utf-8"))
    except (OSError, ValueError):
        pass
    if not (install_dir / APP_EXE).exists() and not info:
        raise InstallError(f"No {APP_NAME} installation found in {install_dir}.")

    stop_running_app(install_dir, log)

    if sys.platform == "win32":
        lnks = set(info.get("shortcuts") or [])
        for folder in ("Desktop", "Programs", "Startup"):
            lnks.add(str(Path(_shell_folder(folder)) / f"{APP_NAME}.lnk"))
        for lnk in lnks:
            try:
                Path(lnk).unlink(missing_ok=True)
            except OSError as e:
                log(f"Could not remove shortcut {lnk}: {e}")
        import winreg
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_REG_KEY)
        except OSError:
            pass
        for sub in (r"\shell\open\command", r"\shell\open", r"\shell", r"\DefaultIcon", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, PROTOCOL_REG_KEY + sub)
            except OSError:
                pass

    if remove_data:
        root = Path(info.get("data_root") or default_data_root())
        if root.name.lower() == APP_NAME.lower() and root.is_dir():
            shutil.rmtree(root, ignore_errors=True)
            log(f"Removed user data {root}")

    # Delete everything we can now; the uninstaller exe itself (and its folder)
    # is locked until we exit, so hand the rest to a detached cleanup shell.
    for item in install_dir.iterdir():
        if item.name != UNINSTALLER_NAME:
            _remove(item, ignore_errors=True)
    _schedule_dir_removal(install_dir)
    log("Uninstall complete.")


def _schedule_dir_removal(path: Path) -> None:
    if sys.platform != "win32":
        shutil.rmtree(path, ignore_errors=True)
        return
    # A raw command line (not a list): Python's list quoting would wrap this in
    # another pair of quotes and cmd /c would mangle the nested ones. Retry once
    # in case our exe is still unlocking when the first rmdir runs.
    rm = f'rmdir /s /q "{path}"'
    cmd = f'cmd.exe /d /c ping -n 4 127.0.0.1 >nul & {rm} & ping -n 4 127.0.0.1 >nul & {rm}'
    subprocess.Popen(cmd, creationflags=_NO_WINDOW, cwd=tempfile.gettempdir(), close_fds=True)


# ─────────────────────────────────────────────────────────────────────────────
# Running-app detection + launch
# ─────────────────────────────────────────────────────────────────────────────

def running_app_pids(install_dir: Path) -> list[int]:
    if IS_MAC:
        # Exact process name: "CantoWork Setup" (this program) is not matched.
        out = subprocess.run(["/usr/bin/pgrep", "-x", APP_EXE], capture_output=True, text=True).stdout
        return [int(x) for x in out.split() if x.isdigit()]
    if sys.platform != "win32":
        return []
    script = (f"Get-Process -Name '{Path(APP_EXE).stem}' -ErrorAction SilentlyContinue | "
              "Where-Object { $_.Path -and $_.Path.StartsWith($env:CANTOWORK_DIR, "
              "[StringComparison]::OrdinalIgnoreCase) } | ForEach-Object { $_.Id }")
    out = _powershell(script, {"CANTOWORK_DIR": str(install_dir)})
    return [int(x) for x in out.split() if x.isdigit()]


def stop_running_app(install_dir: Path, log: LogFn) -> None:
    pids = running_app_pids(install_dir)
    if not pids:
        return
    log(f"Closing running {APP_NAME} (PID {', '.join(map(str, pids))})")
    if IS_MAC:
        import signal
        for sig, wait in ((signal.SIGTERM, 6), (signal.SIGKILL, 4)):
            for pid in running_app_pids(install_dir):
                try:
                    os.kill(pid, sig)
                except OSError:
                    pass
            deadline = time.time() + wait
            while time.time() < deadline and running_app_pids(install_dir):
                time.sleep(0.5)
        return
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       capture_output=True, creationflags=_NO_WINDOW)
    deadline = time.time() + 10
    while time.time() < deadline and running_app_pids(install_dir):
        time.sleep(0.5)


def launch_app(install_dir: Path) -> None:
    if IS_MAC:
        subprocess.Popen(["/usr/bin/open", str(Path(install_dir) / APP_BUNDLE)], close_fds=True)
        return
    exe = Path(install_dir) / APP_EXE
    env = dict(os.environ)
    # Our own PyInstaller onefile env must not leak into the app's bootloader.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    for k in ("_MEIPASS2", "_PYI_APPLICATION_HOME_DIR", "_PYI_ARCHIVE_FILE", "_PYI_PARENT_PROCESS_LEVEL"):
        env.pop(k, None)
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0  # DETACHED | NEW_GROUP
    subprocess.Popen([str(exe)], cwd=str(install_dir), env=env, creationflags=flags, close_fds=True)


# ─────────────────────────────────────────────────────────────────────────────
# Small utilities
# ─────────────────────────────────────────────────────────────────────────────

def merge_env_file(env: Path, keys: dict[str, str]) -> None:
    """Set KEY=value lines in a .env file, preserving everything else."""
    env.parent.mkdir(parents=True, exist_ok=True)
    lines = env.read_text("utf-8").splitlines() if env.exists() else []
    index = {ln.split("=", 1)[0].strip(): i for i, ln in enumerate(lines)
             if "=" in ln and not ln.lstrip().startswith("#")}
    for k, v in keys.items():
        v = v.replace("\n", "").replace("\r", "")
        if k in index:
            lines[index[k]] = f"{k}={v}"
        else:
            lines.append(f"{k}={v}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _powershell(script: str, env_extra: dict | None = None) -> str:
    env = dict(os.environ, **(env_extra or {}))
    r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-Command", script],
                       capture_output=True, text=True, env=env, creationflags=_NO_WINDOW)
    return r.stdout.strip()


_SHELL_FOLDER_CACHE: dict[str, str] = {}


def _shell_folder(name: str) -> str:
    """Real Desktop/Start-menu/Startup paths (handles OneDrive-redirected desktops)."""
    if name not in _SHELL_FOLDER_CACHE:
        out = _powershell(f"[Environment]::GetFolderPath('{name}')")
        if not out:
            raise InstallError(f"Could not locate the {name} folder.")
        _SHELL_FOLDER_CACHE[name] = out
    return _SHELL_FOLDER_CACHE[name]


def _make_shortcut(lnk: Path, target: Path, description: str) -> None:
    lnk.parent.mkdir(parents=True, exist_ok=True)
    script = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:J_LNK);"
              "$s.TargetPath=$env:J_TARGET;$s.WorkingDirectory=$env:J_DIR;"
              "$s.IconLocation=\"$env:J_TARGET,0\";$s.Description=$env:J_DESC;$s.Save()")
    _powershell(script, {"J_LNK": str(lnk), "J_TARGET": str(target),
                         "J_DIR": str(target.parent), "J_DESC": description})
    if not lnk.exists():
        raise InstallError(f"Could not create shortcut {lnk}")


def _probe_writable(d: Path) -> None:
    probe = d / ".write-test"
    try:
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise InstallError(f"Setup can't write to {d}. Choose a folder you own.\n{e}") from e


def _remove(p: Path, ignore_errors: bool = False) -> None:
    try:
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=ignore_errors)
        else:
            p.unlink(missing_ok=True)
    except OSError as e:
        if not ignore_errors:
            raise InstallError(f"Couldn't replace {p} — is {APP_NAME} still open?\n{e}") from e


def _sha256(path: Path, progress=None, cancel: threading.Event | None = None) -> str:
    h, size, done = hashlib.sha256(), path.stat().st_size or 1, 0
    with open(path, "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            if cancel and cancel.is_set():
                raise Cancelled("Installation cancelled.")
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done / size)
    return h.hexdigest()


def _fmt(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _eta(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 60}m {sec % 60:02d}s" if sec >= 60 else f"{sec}s"
