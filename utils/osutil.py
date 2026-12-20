"""
CantoWork - one place for the things Windows and macOS do differently.

Everything here works on both. Call sites use these helpers instead of
os.startfile / explorer / powershell / ctypes.windll, so a feature that works
on Windows also works on a Mac.

    BACKEND_PORT            the local API port (5000 on Windows; 5055 on macOS,
                            where AirPlay Receiver already owns 5000)
    open_path(p)            open a file or folder in its default app
    reveal_path(p)          show a file selected in Explorer / Finder
    pick_folder(prompt)     native folder picker (blocking; run it in a thread)
    shell_argv(cmd)         argv that runs a shell command line here
    keep_awake(on)          stop the computer sleeping while work runs
    protect / unprotect     encrypt small secrets at rest for this user
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _port() -> int:
    raw = os.environ.get("CANTOWORK_PORT", "").strip()
    if raw.isdigit():
        return int(raw)
    return 5055 if IS_MAC else 5000


BACKEND_PORT = _port()
BACKEND_URL = f"http://127.0.0.1:{BACKEND_PORT}"

FILE_MANAGER = "Finder" if IS_MAC else ("File Explorer" if IS_WIN else "the file manager")


def store_dir(name: str, windows_default: str) -> str:
    """A big local folder (models, vectors, voices). Windows keeps its
    configured D: default; elsewhere it lives in the per-user CantoWork folder."""
    if IS_WIN:
        return windows_default
    base = (os.path.expanduser("~/Library/Application Support/CantoWork") if IS_MAC
            else os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "CantoWork"))
    return os.path.join(base, name)


# ── MSVC runtime (Windows) ───────────────────────────────────────────────
# The `winrt` package (pet screen OCR, desktop toasts) ships an old
# MSVCP140.dll (14.29). Whichever MSVCP140.dll a process loads first is the
# one every later DLL gets, and onnxruntime 1.23 (fastembed → Mem0) needs
# 14.40+: with winrt's copy loaded its DLL init fails, and while Windows
# fails it the whole process freezes (measured 2 × ~24 s on the server loop
# right after start-up). Loading the system's newer runtime first fixes both;
# old binaries like winrt run fine on a newer runtime.
MSVC_MIN_FOR_ONNX = (14, 40)


def _file_version(path: str) -> tuple[int, int, int, int] | None:
    import ctypes
    from ctypes import wintypes
    ver = ctypes.WinDLL("version")
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return None
    ptr, n = ctypes.c_void_p(), wintypes.UINT()
    if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n)) or not ptr.value:
        return None
    # VS_FIXEDFILEINFO: dwFileVersionMS / LS at offsets 8 and 12
    ms = ctypes.c_uint32.from_address(ptr.value + 8).value
    ls = ctypes.c_uint32.from_address(ptr.value + 12).value
    return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


def loaded_msvcp140_version() -> tuple[int, int, int, int] | None:
    """Version of the MSVCP140.dll this process has loaded (None if none /
    not Windows)."""
    if not IS_WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetModuleHandleW.restype = wintypes.HMODULE
        k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
        h = k32.GetModuleHandleW("msvcp140.dll")
        if not h:
            return None
        name = ctypes.create_unicode_buffer(1024)
        k32.GetModuleFileNameW(h, name, 1024)
        return _file_version(name.value)
    except Exception:
        return None


def preload_msvc_runtime() -> None:
    """Load the newest MSVCP140.dll before anything loads winrt's old one.
    Call as early as possible; cheap (one DLL), safe to call again."""
    if not IS_WIN or loaded_msvcp140_version():
        return
    try:
        import ctypes
        path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "msvcp140.dll")
        v = _file_version(path) if os.path.exists(path) else None
        if v and v[:2] >= MSVC_MIN_FOR_ONNX:
            ctypes.WinDLL(path)
    except Exception:
        pass


# ── files ────────────────────────────────────────────────────────────────
def open_path(path: str) -> None:
    """Open a file, folder or URL with whatever the OS uses for it."""
    path = str(path)
    if IS_WIN:
        os.startfile(path)  # noqa: S606 - the user's own file
    elif IS_MAC:
        subprocess.Popen(["/usr/bin/open", path], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", path], close_fds=True)


def reveal_path(path: str) -> None:
    """Show a file selected in Explorer / Finder (a folder is just opened)."""
    path = os.path.normpath(str(path))
    if os.path.isdir(path):
        open_path(path)
    elif IS_WIN:
        subprocess.Popen(["explorer", "/select,", path])
    elif IS_MAC:
        subprocess.Popen(["/usr/bin/open", "-R", path], close_fds=True)
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path)], close_fds=True)


def open_app(name_or_path: str) -> None:
    """Start an application by name ("Safari", "notepad") or full path."""
    target = str(name_or_path)
    if IS_MAC:
        if target.endswith(".app") or os.path.exists(target):
            subprocess.Popen(["/usr/bin/open", target], close_fds=True)
        else:
            subprocess.Popen(["/usr/bin/open", "-a", target], close_fds=True)
    else:
        open_path(target)


def _osa_quote(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def pick_folder(prompt: str = "Choose a folder") -> str:
    """Native folder picker in its own process (never blocks the app's UI
    thread). Returns the chosen path, or "" when cancelled."""
    try:
        if IS_WIN:
            ps = ("Add-Type -AssemblyName System.Windows.Forms; "
                  "$f = New-Object System.Windows.Forms.FolderBrowserDialog; "
                  f"$f.Description = '{prompt.replace(chr(39), '')}'; $f.UseDescriptionForTitle = $true; "
                  "$w = New-Object System.Windows.Forms.Form; $w.TopMost = $true; "
                  "if ($f.ShowDialog($w) -eq 'OK') { $f.SelectedPath }")
            out = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps],
                                 capture_output=True, text=True, creationflags=_NO_WINDOW).stdout
        elif IS_MAC:
            script = (f"POSIX path of (choose folder with prompt {_osa_quote(prompt)} "
                      "default location (path to home folder))")
            out = subprocess.run(["/usr/bin/osascript", "-e", script],
                                 capture_output=True, text=True).stdout
        else:
            zen = shutil.which("zenity")
            if not zen:
                return ""
            out = subprocess.run([zen, "--file-selection", "--directory", f"--title={prompt}"],
                                 capture_output=True, text=True).stdout
    except Exception:
        return ""
    path = (out or "").strip()
    if IS_MAC and len(path) > 1:
        path = path.rstrip("/")
    return path


async def pick_folder_async(prompt: str = "Choose a folder") -> str:
    import asyncio
    return await asyncio.to_thread(pick_folder, prompt)


# ── shell ────────────────────────────────────────────────────────────────
def default_shell_name() -> str:
    return "powershell" if IS_WIN else ("zsh" if os.path.exists("/bin/zsh") else "bash")


def shell_argv(command: str) -> list[str]:
    """argv that runs `command` in this OS's normal shell: PowerShell on
    Windows, a login zsh on macOS (so Homebrew/nvm PATHs are there)."""
    if IS_WIN:
        return ["powershell", "-NoProfile", "-Command", command]
    if os.path.exists("/bin/zsh"):
        return ["/bin/zsh", "-lc", command]
    return ["/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh", "-c", command]


def shell_hint() -> str:
    """One line for an agent's system prompt: which shell its commands run in."""
    if IS_WIN:
        return "Commands run in Windows PowerShell."
    if IS_MAC:
        return "Commands run in zsh on macOS (BSD tools: use `sed -i ''`, `open` to open files)."
    return "Commands run in bash on Linux."


# ── power ────────────────────────────────────────────────────────────────
_caffeinate: subprocess.Popen | None = None


def keep_awake(on: bool) -> None:
    """Stop system sleep while work runs (the display may still turn off)."""
    global _caffeinate
    try:
        if IS_WIN:
            import ctypes
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(
                ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))
        elif IS_MAC:
            if on and (_caffeinate is None or _caffeinate.poll() is not None):
                # -i: no idle sleep; -w: ends by itself if CantoWork dies
                _caffeinate = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            elif not on and _caffeinate is not None:
                _caffeinate.terminate()
                _caffeinate = None
    except Exception:
        pass


# ── secrets at rest ──────────────────────────────────────────────────────
_KEYCHAIN_SERVICE = "CantoWork"
_KEYCHAIN_ACCOUNT = "local-secret-key"
_fernet = None


def _dpapi(data: bytes, unprotect: bool, entropy: bytes | None) -> bytes | None:
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return _Blob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    src, _keep1 = _blob(data)
    ent, _keep2 = _blob(entropy) if entropy else (None, None)
    out = _Blob()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    ent_ref = ctypes.byref(ent) if ent is not None else None
    if unprotect:
        ok = crypt32.CryptUnprotectData(ctypes.byref(src), None, ent_ref, None, None, 0x01, ctypes.byref(out))
    else:
        ok = crypt32.CryptProtectData(ctypes.byref(src), "CantoWork", ent_ref, None, None, 0x01,
                                      ctypes.byref(out))
    if not ok:
        return None
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _local_key() -> bytes:
    """This user's secret key: in the macOS Keychain, else a 0600 file."""
    from cryptography.fernet import Fernet
    if IS_MAC:
        r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", _KEYCHAIN_SERVICE,
                            "-a", _KEYCHAIN_ACCOUNT, "-w"], capture_output=True, text=True)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().encode()
        key = Fernet.generate_key()
        r = subprocess.run(["/usr/bin/security", "add-generic-password", "-U", "-s", _KEYCHAIN_SERVICE,
                            "-a", _KEYCHAIN_ACCOUNT, "-w", key.decode()], capture_output=True, text=True)
        if r.returncode == 0:
            return key
    # Fallback (Linux, or a Keychain that refused): a private file in the user root.
    from utils.paths import default_user_root
    path = os.path.join(default_user_root(), ".secret.key")
    try:
        with open(path, "rb") as f:
            k = f.read().strip()
            if k:
                return k
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    key = Fernet.generate_key()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key)
    return key


def _get_fernet():
    global _fernet
    if _fernet is None:
        from cryptography.fernet import Fernet
        _fernet = Fernet(_local_key())
    return _fernet


def protect(data: bytes, entropy: bytes | None = None) -> bytes | None:
    """Encrypt for this user on this computer. None on failure."""
    try:
        if IS_WIN:
            return _dpapi(data, False, entropy)
        return _get_fernet().encrypt(data)
    except Exception:
        return None


def unprotect(blob: bytes, entropy: bytes | None = None) -> bytes | None:
    try:
        if IS_WIN:
            return _dpapi(blob, True, entropy)
        return _get_fernet().decrypt(blob)
    except Exception:
        return None


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()
