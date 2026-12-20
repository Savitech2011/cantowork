"""
Help & troubleshooting for the desktop app: a real log file, diagnostics,
a support bundle (secrets scrubbed), developer mode and update checks.

Everything here is local. Nothing is sent anywhere: the support bundle is a
zip the user can choose to attach to an email themselves.
"""

from __future__ import annotations

import datetime as dt
import io
import json
import os
import platform
import re
import sys
import threading
import time
import zipfile

_START = time.time()
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_LOG_NAME = "cantowork.log"
_MAX_BYTES = 5 * 1024 * 1024        # rotate at 5 MB, keep 3 old files
_KEEP = 3

# Set by cantowork at launch: whether this run actually has DevTools on
# (the saved preference only takes effect on the next start).
DEV_ACTIVE = False


# ── paths ──────────────────────────────────────────────────────────────────
def data_dir() -> str:
    from utils.paths import get_data_dir
    return get_data_dir()


def logs_dir() -> str:
    d = os.path.join(data_dir(), "logs")
    os.makedirs(d, exist_ok=True)
    return d


def log_path() -> str:
    return os.path.join(logs_dir(), _LOG_NAME)


def _prefs_path() -> str:
    return os.path.join(data_dir(), "app_prefs.json")


# ── app preferences that the Python side needs before any window exists ─────
def get_prefs() -> dict:
    try:
        with open(_prefs_path(), encoding="utf-8") as f:
            v = json.load(f)
            return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def set_pref(key: str, value) -> dict:
    p = get_prefs()
    p[key] = value
    os.makedirs(os.path.dirname(_prefs_path()), exist_ok=True)
    tmp = _prefs_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2)
    os.replace(tmp, _prefs_path())
    return p


def developer_mode() -> bool:
    return bool(get_prefs().get("developer_mode")) or "--debug" in sys.argv


# ── log file: tee stdout/stderr (print + Rich) into a rotating file ─────────
class _Tee(io.TextIOBase):
    def __init__(self, stream, sink):
        self._stream = stream
        self._sink = sink

    def write(self, s):
        if self._stream is not None:
            try:
                self._stream.write(s)
            except Exception:
                pass
        self._sink.write(s)
        return len(s)

    def flush(self):
        if self._stream is not None:
            try:
                self._stream.flush()
            except Exception:
                pass

    def isatty(self):
        try:
            return bool(self._stream and self._stream.isatty())
        except Exception:
            return False

    @property
    def encoding(self):
        return getattr(self._stream, "encoding", "utf-8") or "utf-8"

    def reconfigure(self, **kw):       # utils.logger calls this on Windows
        try:
            self._stream.reconfigure(**kw)
        except Exception:
            pass


class _LogSink:
    """Line-buffered, thread-safe, ANSI-stripped, size-rotated file writer."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._buf = ""
        self._f = open(path, "a", encoding="utf-8", errors="replace")

    def write(self, s):
        if not s:
            return
        with self._lock:
            self._buf += s
            if "\n" not in self._buf:
                return
            *lines, self._buf = self._buf.split("\n")
            stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                for ln in lines:
                    ln = _ANSI.sub("", ln).rstrip()
                    if ln:
                        self._f.write(f"{stamp}  {ln}\n")
                self._f.flush()
                if self._f.tell() > _MAX_BYTES:
                    self._rotate()
            except Exception:
                pass

    def _rotate(self):
        self._f.close()
        for i in range(_KEEP, 0, -1):
            src = self.path if i == 1 else f"{self.path}.{i - 1}"
            if os.path.exists(src):
                try:
                    os.replace(src, f"{self.path}.{i}")
                except OSError:
                    pass
        self._f = open(self.path, "a", encoding="utf-8", errors="replace")


_sink: _LogSink | None = None


def start_file_log() -> str | None:
    """Call once at startup. Returns the log path (None if it couldn't open)."""
    global _sink
    if _sink is not None:
        return _sink.path
    try:
        _sink = _LogSink(log_path())
    except Exception:
        return None
    sys.stdout = _Tee(sys.stdout, _sink)
    sys.stderr = _Tee(sys.stderr, _sink)
    _sink.write(f"\n===== CantoWork {_version()} started "
                f"({platform.system()} {platform.release()}, Python {platform.python_version()}) =====\n")

    def _thread_hook(args):
        import traceback
        _sink.write("Unhandled error in thread "
                    f"{getattr(args.thread, 'name', '?')}:\n"
                    + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
    threading.excepthook = _thread_hook
    return _sink.path


def tail(lines: int = 400, level: str = "all") -> list[str]:
    """Last N lines of the current log (errors only if level='error')."""
    try:
        with open(log_path(), "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 2 * 1024 * 1024))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    out = text.splitlines()
    if level == "error":
        pat = re.compile(r"error|exception|traceback|failed|fatal|critical", re.I)
        out = [ln for ln in out if pat.search(ln)]
    return out[-max(1, min(int(lines), 5000)):]


# ── secrets: never leave the machine in a bundle or a copied report ────────
_SECRET_ENV = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASS|AUTH|COOKIE)", re.I)
_KEY_SHAPED = re.compile(r"\b(?:sk|pk|rk|gsk|xai|ghp|gho|github_pat|hf|AIza|nvapi)[-_A-Za-z0-9]{16,}")
_PREFIXED = [   # keep the label, drop the value
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"),
    re.compile(r"(?i)((?:api[_-]?key|token|secret|password)[\"']?\s*[=:]\s*[\"']?)[^\s'\",]{6,}"),
]


def scrub(text: str) -> str:
    for name, val in os.environ.items():
        if val and len(val) >= 8 and _SECRET_ENV.search(name):
            text = text.replace(val, f"<{name}>")
    text = _KEY_SHAPED.sub("<redacted>", text)
    for pat in _PREFIXED:
        text = pat.sub(lambda m: m.group(1) + "<redacted>", text)
    return text


# ── diagnostics ────────────────────────────────────────────────────────────
def _version() -> str:
    try:
        from version import __version__
        return __version__
    except Exception:
        return "unknown"


def _fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def _fmt_dur(s: float) -> str:
    s = int(s)
    h, m = divmod(s // 60, 60)
    return f"{h}h {m}m" if h else f"{m}m {s % 60}s"


def diagnostics(extra: dict | None = None) -> dict:
    from utils.paths import is_installed, is_frozen
    from utils.osutil import BACKEND_PORT
    d: dict = {
        "app_version": _version(),
        "os": f"{platform.system()} {platform.release()} ({platform.version()})",
        "machine": platform.machine(),
        "python": platform.python_version(),
        "build": "installed" if is_installed() else ("packaged" if is_frozen() else "from source"),
        "port": BACKEND_PORT,
        "uptime": _fmt_dur(time.time() - _START),
        "developer_mode": developer_mode(),
        "devtools_active": DEV_ACTIVE,
        "data_dir": data_dir(),
        "logs_dir": logs_dir(),
    }
    try:
        d["log_size"] = _fmt_bytes(os.path.getsize(log_path()))
    except OSError:
        d["log_size"] = "no log yet"
    try:
        import psutil
        vm = psutil.virtual_memory()
        d["memory"] = f"{_fmt_bytes(vm.used)} of {_fmt_bytes(vm.total)} used ({vm.percent:.0f}%)"
        du = psutil.disk_usage(data_dir())
        d["disk_free"] = f"{_fmt_bytes(du.free)} free of {_fmt_bytes(du.total)}"
        d["low_disk"] = du.free < 2 * 1024 ** 3
        d["process_memory"] = _fmt_bytes(psutil.Process().memory_info().rss)
    except Exception:
        pass
    # which providers have a key — names only, never the values
    d["keys_set"] = sorted(
        k for k, v in os.environ.items()
        if v.strip() and re.search(r"_API_KEY$|_TOKEN$", k) and not k.startswith(("PS", "VSCODE")))
    d["recent_errors"] = len(tail(2000, "error"))
    if extra:
        d.update(extra)
    return d


def diagnostics_text(extra: dict | None = None) -> str:
    d = diagnostics(extra)
    lines = [f"CantoWork diagnostics — {dt.datetime.now():%Y-%m-%d %H:%M}"]
    for k, v in d.items():
        if isinstance(v, list):
            v = ", ".join(v) or "none"
        lines.append(f"{k.replace('_', ' ')}: {v}")
    return scrub("\n".join(lines))


# ── support bundle ─────────────────────────────────────────────────────────
def export_bundle(extra: dict | None = None) -> str:
    """Zip diagnostics + recent logs (secrets scrubbed) into Downloads."""
    dest_dir = os.path.join(os.path.expanduser("~"), "Downloads")
    if not os.path.isdir(dest_dir):
        dest_dir = os.path.expanduser("~")
    path = os.path.join(dest_dir, f"CantoWork-support-{dt.datetime.now():%Y%m%d-%H%M%S}.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostics.txt", diagnostics_text(extra))
        for name in sorted(os.listdir(logs_dir())):
            full = os.path.join(logs_dir(), name)
            if not os.path.isfile(full) or not (name.endswith(".log") or re.search(r"\.log\.\d+$", name)):
                continue
            try:
                with open(full, "rb") as f:
                    f.seek(0, 2)
                    f.seek(max(0, f.tell() - 3 * 1024 * 1024))
                    z.writestr(f"logs/{name}", scrub(f.read().decode("utf-8", "replace")))
            except OSError:
                pass
        z.writestr("README.txt",
                   "CantoWork support bundle.\n\nContains app diagnostics and recent logs. "
                   "API keys, tokens and passwords were removed before saving.\n"
                   "Your chats, files and memory are NOT included.\n")
    return path


# ── updates ────────────────────────────────────────────────────────────────
def _vtuple(v: str):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def check_update(timeout: float = 8) -> dict:
    import urllib.request
    from utils.osutil import IS_MAC, IS_WIN
    plat = "win-x64" if IS_WIN else ("mac-arm64" if IS_MAC else "linux-x64")
    site = "https://cantowork.vercel.app/"
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "packaging", "release_config.json"), encoding="utf-8") as f:
            site = json.load(f).get("site_url") or site
    except Exception:
        pass
    url = site.rstrip("/") + f"/manifest-{plat}.json"
    current = _version()
    req = urllib.request.Request(url, headers={"User-Agent": f"CantoWork/{current}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 - our own site
        latest = str(json.loads(r.read().decode("utf-8")).get("version", ""))
    return {"current": current, "latest": latest,
            "update_available": bool(latest) and _vtuple(latest) > _vtuple(current),
            "download_url": site.rstrip("/") + "/download.html"}
