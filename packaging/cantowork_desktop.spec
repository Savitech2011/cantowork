# -*- mode: python ; coding: utf-8 -*-
"""
CantoWork desktop app — release build (what the installer downloads).

Notes:
  * entry point is the cinematic web HUD (cantowork.py), not the tkinter GUI
  * NEVER bundles .env or token files — users' keys live in %APPDATA%\\CantoWork
  * excludes torch / transformers (heavy local ML stays out of the core download)
  * bundles imageio-ffmpeg's FFmpeg binary so edit_media works without a
    system FFmpeg
  * Windows version resource + icon, so it looks like a real app in Explorer

Build via packaging/build_release.ps1 (it sets dist/work paths on a roomy drive).
"""
import os
import sys

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

spec_dir = os.path.dirname(os.path.abspath(SPEC))
project_root = os.path.dirname(spec_dir)
sys.path.insert(0, project_root)
from version import __version__, APP_NAME, PUBLISHER  # noqa: E402

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
icon_path = os.path.join(spec_dir, "assets", "cantowork.ico")
# macOS: PyInstaller turns the PNG into an .icns itself (needs Pillow, which the app ships anyway).
app_icon = os.path.join(spec_dir, "assets", "cantowork-512.png") if IS_MAC else icon_path

_SKIP = ("__pycache__", ".pyc")


def _tree(rel):
    return (os.path.join(project_root, rel), rel)


def _refuse_shipped_secrets(path):
    """.env.example ships inside the app, so it must hold names only. Stop the
    build if any key/secret/token line has a value."""
    import re
    leaks = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^\s*([A-Za-z0-9_]*(KEY|SECRET|TOKEN|PASSWORD|CLIENT_ID)[A-Za-z0-9_]*)\s*=\s*(\S+)", line)
            if m and not m.group(3).startswith("#"):
                leaks.append(m.group(1))
    if leaks:
        raise SystemExit(f"[spec] REFUSING TO BUILD: .env.example has values for {', '.join(leaks)}. "
                         "Blank them - this file ships to every user.")


_refuse_shipped_secrets(os.path.join(project_root, ".env.example"))


added_files = [
    _tree("core"),
    _tree("skills"),
    _tree("ui"),
    _tree("utils"),
    _tree("integrations"),
    _tree("skill_library"),
    (os.path.join(project_root, ".env.example"), "."),
    (os.path.join(project_root, "version.py"), "."),
]
if os.path.isfile(icon_path):                    # toast icon (core/desktop_notify.py)
    added_files.append((icon_path, os.path.join("packaging", "assets")))
for _name in ("face_landmarker.task", "hand_landmarker.task"):
    _p = os.path.join(project_root, _name)
    if os.path.isfile(_p):
        added_files.append((_p, "."))

added_files += collect_data_files("customtkinter")
added_files += collect_data_files("tkintermapview")
added_files += collect_data_files("webview")
added_files += collect_data_files("certifi")   # CA bundle for HTTPS (frozen Python on macOS has none)

hidden_imports = [
    "main", "config", "version", "webview",
    "playwright", "mediapipe", "cv2", "pyaudio", "sounddevice", "PIL", "mss",
    "pyautogui", "customtkinter", "async_tkinter_loop", "fastapi", "uvicorn",
    "socketio", "engineio", "websockets", "cryptography", "tkintermapview",
    "dotenv", "psutil", "httpx", "bs4", "tavily", "firecrawl", "openai", "rich",
    "numpy", "pandas", "openpyxl", "docx", "pypdf", "fpdf", "matplotlib",
    "google", "googleapiclient", "google_auth_oauthlib", "google.auth",
    "google.oauth2", "google.genai", "pvporcupine", "pydantic", "segno",
    "telegram", "discord", "edge_tts", "pyperclip", "slack_sdk",
    "notion_client", "spotipy", "github", "nacl", "zeroconf", "kasa",
    "pygetwindow", "groq",
    "pyaudiowpatch", "core.meetings.routes", "core.meetings.live", "skills.meetings_skill",   # Canto Meetings
    "lxml", "lxml.etree", "lxml.html", "sqlite3", "smtplib",   # Canto Prospector
]
if IS_WIN:
    hidden_imports += ["webview.platforms.edgechromium", "clr_loader", "pythonnet",
                       "pycaw", "comtypes", "uiautomation"]
elif IS_MAC:
    hidden_imports += ["webview.platforms.cocoa", "AppKit", "Foundation", "Quartz", "WebKit",
                       "ApplicationServices", "HIServices", "objc", "core.desktop_mac"]
hidden_imports += collect_submodules("dns", on_error="warn once")                    # dnspython: MX lookups for Prospector
hidden_imports += collect_submodules("mcp", filter=lambda n: n != "mcp.cli" and not n.startswith("mcp.cli."))  # MCP servers (core/engine/mcp_hub.py); mcp.cli needs typer, unused
hidden_imports += collect_submodules("youtube_transcript_api", on_error="warn once")  # Canto Notebook: YouTube sources (imported lazily)
hidden_imports += collect_submodules("pptx", on_error="warn once")                   # Canto Notebook: PowerPoint sources + slide export
hidden_imports += collect_submodules("core", on_error="warn once")
hidden_imports += collect_submodules("skills", on_error="warn once")
hidden_imports += collect_submodules("utils", on_error="warn once")
hidden_imports += collect_submodules("integrations", on_error="warn once")
hidden_imports += collect_submodules("ui", on_error="warn once")

extra_binaries = []
for _pkg in ("ddgs", "neonize", "imageio_ffmpeg") + (("winrt",) if IS_WIN else ()):    # winrt: desktop notifications; imageio_ffmpeg: FFmpeg binary
    try:
        _d, _b, _h = collect_all(_pkg)
        added_files += _d
        extra_binaries += _b
        hidden_imports += _h
    except Exception as e:  # optional dependency
        print(f"[spec] collect_all('{_pkg}') skipped: {e}")

if IS_MAC:
    # python-magic (WhatsApp, via neonize) needs libmagic + its database; macOS has
    # neither, so ship Homebrew's copy inside the app (cantowork points magic at it).
    _magic_roots = [os.environ.get("CANTOWORK_LIBMAGIC_PREFIX", ""), "/opt/homebrew/opt/libmagic",
                    "/usr/local/opt/libmagic"]
    for _r in [r for r in _magic_roots if r and os.path.isdir(r)][:1]:
        _lib = os.path.join(_r, "lib", "libmagic.1.dylib")
        _mgc = os.path.join(_r, "share", "misc", "magic.mgc")
        if os.path.isfile(_lib):
            extra_binaries.append((_lib, "."))
        if os.path.isfile(_mgc):
            added_files.append((_mgc, "."))
    if not any(os.path.basename(b[0]).startswith("libmagic") for b in extra_binaries):
        print("[spec] WARNING: libmagic not found - WhatsApp will be unavailable. `brew install libmagic`.")

# Heavy ML stacks are optional components, never part of the core download.
excludes = [
    "torch", "torchvision", "torchaudio", "triton", "transformers",
    "sentence_transformers", "tensorflow", "keras", "jax",
    "PyInstaller", "pytest", "IPython", "jupyter", "notebook",
]

a = Analysis(
    [os.path.join(project_root, "cantowork.py")],
    pathex=[project_root],
    binaries=extra_binaries,
    datas=added_files,
    hiddenimports=[h for h in hidden_imports if h not in excludes],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

# Defence in depth: never ship secrets even if someone drops them into a tree.
_SECRET_NAMES = {".env", "credentials.json", "google_workspace_token.json",
                 "slack_token.json", "notion_token.json"}
a.datas = [d for d in a.datas
           if os.path.basename(d[0]) not in _SECRET_NAMES
           and "__pycache__" not in d[0]]

pyz = PYZ(a.pure)

version_file = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo,
    )
    _nums = tuple(int(x) for x in (__version__.split(".") + ["0"] * 4)[:4])
    version_file = VSVersionInfo(
        ffi=FixedFileInfo(filevers=_nums, prodvers=_nums),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", PUBLISHER),
                StringStruct("FileDescription", f"{APP_NAME} Desktop"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", APP_NAME),
                StringStruct("OriginalFilename", f"{APP_NAME}.exe"),
                StringStruct("ProductName", APP_NAME),
                StringStruct("ProductVersion", __version__),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=app_icon if os.path.isfile(app_icon) else None,
    version=version_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=APP_NAME,
)

if IS_MAC:
    # CantoWork.app. The cantowork:// scheme is declared here (Windows registers it
    # in the registry instead); the usage strings are what macOS shows when the app
    # first asks for the microphone, camera or to control another app.
    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=app_icon if os.path.isfile(app_icon) else None,
        bundle_identifier="app.cantowork.desktop",
        version=__version__,
        info_plist={
            "CFBundleName": APP_NAME,
            "CFBundleDisplayName": APP_NAME,
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "12.0",
            "LSApplicationCategoryType": "public.app-category.productivity",
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "CFBundleURLTypes": [{
                "CFBundleURLName": "app.cantowork.desktop",
                "CFBundleURLSchemes": ["cantowork"],
            }],
            "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True, "NSAllowsLocalNetworking": True},
            "NSMicrophoneUsageDescription": "CantoWork uses the microphone for voice chat, only while you have voice mode on.",
            "NSCameraUsageDescription": "CantoWork uses the camera only when you ask it to look at something.",
            "NSAppleEventsUsageDescription": "CantoWork controls other apps only when you ask it to do something in them.",
            "NSBluetoothAlwaysUsageDescription": "CantoWork uses Bluetooth only when you ask it to connect to a device.",
            "NSLocalNetworkUsageDescription": "CantoWork talks to its own local service and to smart-home devices you set up.",
        },
    )
