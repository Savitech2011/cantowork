# -*- mode: python ; coding: utf-8 -*-
"""The small web installer users download.

Windows: CantoWork-Setup-win-x64.exe, onefile, runs as the invoking user (no UAC
prompt), pywebview/WebView2 UI. Build via packaging/build_release.ps1.

macOS: "CantoWork Setup.app" (pywebview/WebKit UI), which
packaging/build_release_mac.sh wraps in CantoWork-Setup-mac-arm64.dmg.
"""
import os
import sys

from PyInstaller.utils.hooks import collect_data_files

installer_dir = os.path.dirname(os.path.abspath(SPEC))
packaging_dir = os.path.dirname(installer_dir)
project_root = os.path.dirname(packaging_dir)
sys.path.insert(0, project_root)
from version import __version__, APP_NAME, PUBLISHER  # noqa: E402

IS_MAC = sys.platform == "darwin"
icon_path = os.path.join(packaging_dir, "assets", "cantowork-512.png" if IS_MAC else "cantowork.ico")
platform_tag = {"win32": "win-x64", "darwin": "mac-arm64"}.get(sys.platform, "linux-x64")

datas = [
    (os.path.join(installer_dir, "ui"), "ui"),
    (os.path.join(packaging_dir, "release_config.json"), "."),
]
datas += collect_data_files("webview")
datas += collect_data_files("certifi")      # CA bundle: frozen Python on macOS has none (engine.SSL_CONTEXT)

a = Analysis(
    [os.path.join(installer_dir, "cantowork_setup.py")],
    pathex=[installer_dir, project_root],
    binaries=[],
    datas=datas,
    hiddenimports=["version", "certifi", "ssl"] + (["webview.platforms.cocoa"] if IS_MAC else
                                 ["webview.platforms.edgechromium", "clr_loader", "pythonnet"]),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "numpy", "PIL", "matplotlib", "pandas", "cv2", "torch",
              "pytest", "IPython", "setuptools", "pip", "webview.platforms.qt",
              "webview.platforms.gtk", "webview.platforms.cef", "PyQt5", "PyQt6", "PySide6"],
    noarchive=False,
)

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
                StringStruct("FileDescription", f"{APP_NAME} Setup"),
                StringStruct("FileVersion", __version__),
                StringStruct("InternalName", "CantoWork-Setup"),
                StringStruct("OriginalFilename", f"CantoWork-Setup-{platform_tag}.exe"),
                StringStruct("ProductName", APP_NAME),
                StringStruct("ProductVersion", __version__),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ],
    )

pyz = PYZ(a.pure)
if IS_MAC:
    # A one-file build inside an .app is slow to start and trips Gatekeeper, so
    # the Mac setup is a normal app bundle.
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="CantoWork Setup",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
    )
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="CantoWork-Setup")
    app = BUNDLE(
        coll,
        name="CantoWork Setup.app",
        icon=icon_path if os.path.isfile(icon_path) else None,
        bundle_identifier="app.cantowork.setup",
        version=__version__,
        info_plist={
            "CFBundleName": "CantoWork Setup",
            "CFBundleDisplayName": "CantoWork Setup",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
            "NSAppTransportSecurity": {"NSAllowsArbitraryLoads": True, "NSAllowsLocalNetworking": True},
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=f"CantoWork-Setup-{platform_tag}",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        icon=icon_path if os.path.isfile(icon_path) else None,
        version=version_file,
        uac_admin=False,
    )
