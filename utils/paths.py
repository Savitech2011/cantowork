"""
CantoWork Agent — Path Resolution Utility
Handles correct path resolution for both development mode and PyInstaller frozen bundles.
"""

import json
import os
import sys

# Written by the CantoWork installer beside CantoWork.exe. Its presence means this is
# an installed desktop build: app binaries are disposable (replaced on update)
# and every writable file lives in the per-user root instead.
INSTALL_MANIFEST = "install.json"
APP_DIR_NAME = "CantoWork"

_install_info_cache: dict | None = None


def get_install_info() -> dict:
    """install.json beside the .exe, or {} when not an installed build."""
    global _install_info_cache
    if _install_info_cache is not None:
        return _install_info_cache
    info: dict = {}
    if getattr(sys, "frozen", False):
        path = os.path.join(os.path.dirname(sys.executable), INSTALL_MANIFEST)
        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                info = loaded
        except (OSError, ValueError):
            pass
        if not info and _in_mac_bundle():
            # Nothing may be written inside CantoWork.app (it would break the
            # signature, and /Applications is often read-only), so a Mac
            # build counts as installed whenever it runs from its bundle.
            info = {"data_root": default_user_root(), "bundle": True}
    _install_info_cache = info
    return info


def _in_mac_bundle() -> bool:
    return sys.platform == "darwin" and ".app/Contents/MacOS" in os.path.abspath(sys.executable)


def is_installed() -> bool:
    return bool(get_install_info())


def default_user_root() -> str:
    """Per-user, update-safe home for CantoWork data on this OS."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, APP_DIR_NAME)


def get_user_root() -> str:
    """Writable root for an installed build (keys, data/, generated files)."""
    root = get_install_info().get("data_root") or default_user_root()
    root = os.path.expandvars(os.path.expanduser(root))
    os.makedirs(root, exist_ok=True)
    return root


def get_media_dir(kind: str) -> str:
    """Hidden per-user cache for generated media (%LOCALAPPDATA%\\CantoWork\\<kind>).

    The chat shows the media itself, so files needn't sit in plain view; this
    survives app updates and is the same folder in dev and installed builds.
    """
    if sys.platform == "darwin":
        path = os.path.join(default_user_root(), "media", kind)
        os.makedirs(path, exist_ok=True)
        return path
    local_root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(local_root, APP_DIR_NAME, kind)
    os.makedirs(path, exist_ok=True)
    return path


def get_base_dir() -> str:
    """
    Returns the base directory where CantoWork project files live.

    In development: the project root directory (where cantowork.py is).
    In frozen (PyInstaller): sys._MEIPASS (bundled read-only assets).
    """
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_project_root() -> str:
    """Project root (two levels above the .exe for an in-tree dist/ build).

    For an installed build there is no project tree; the per-user root plays
    that role so working folders and generated output survive app updates."""
    if is_installed():
        return get_user_root()
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        # <project>/dist/<app>/<app>.exe -> project root
        return os.path.abspath(os.path.join(exe_dir, "..", ".."))
    return get_base_dir()


def get_data_dir() -> str:
    """
    Writable directory for users, session, memory, uploads.

    Uses a single shared folder when the .exe lives under dist/ in the project
    (so dev and .exe share data/users/). Frozen bundles elsewhere (e.g. a helper
    bundle) discover the dev project root through CANTO_PROJECT_ROOT or the
    marker file written by source-mode runs. Otherwise uses data/ beside the .exe.
    """
    if is_installed():
        data_dir = os.path.join(get_user_root(), "data")
    elif getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        data_dir = None
        env_root = os.environ.get("CANTO_PROJECT_ROOT", "")
        if env_root and os.path.isdir(os.path.join(env_root, "data")):
            data_dir = os.path.join(env_root, "data")
        else:
            # The marker (written by source-mode runs) beats exe-relative paths:
            # a bundle installed elsewhere may have a stale data/ dir at exe_dir/../..
            marker_root = _read_project_root_marker()
            if marker_root and os.path.isdir(os.path.join(marker_root, "data")):
                data_dir = os.path.join(marker_root, "data")
            else:
                project_data = os.path.join(get_project_root(), "data")
                if os.path.isdir(project_data):
                    data_dir = project_data
        if not data_dir:
            data_dir = os.path.join(exe_dir, "data")
    else:
        data_dir = os.path.join(get_base_dir(), "data")
        publish_project_root()

    os.makedirs(data_dir, exist_ok=True)
    return data_dir


def _marker_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    else:
        base = os.path.expanduser("~")
    return os.path.join(base, ".cantowork-dev", "project_root.txt")


def publish_project_root() -> None:
    """Source-mode runs record the project root so frozen bundles
    can find the shared data/ directory (accounts, sessions) on this device."""
    if getattr(sys, "frozen", False):
        return
    try:
        root = get_base_dir()
        if not os.path.isdir(os.path.join(root, "data")):
            return
        path = _marker_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(root)
    except Exception:
        pass


def _read_project_root_marker() -> str:
    try:
        path = _marker_path()
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read().strip()
    except Exception:
        pass
    return ""


def get_resource_path(relative_path: str) -> str:
    """Resolve a path to a bundled resource file (read-only)."""
    return os.path.join(get_base_dir(), relative_path)


def get_env_path() -> str:
    """Path to .env (user root when installed, beside .exe in frozen mode,
    else project root)."""
    if is_installed():
        return os.path.join(get_user_root(), ".env")
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(sys.executable)
        env_beside_exe = os.path.join(exe_dir, ".env")
        if os.path.exists(env_beside_exe):
            return env_beside_exe
    return os.path.join(get_base_dir(), ".env")


def is_frozen() -> bool:
    return getattr(sys, "frozen", False)
