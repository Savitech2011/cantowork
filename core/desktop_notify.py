"""
CantoWork — Windows desktop notifications

A long task often runs while the person is doing something else (a film,
another app). Two moments are worth pulling them back for:

  • the agent is waiting on them — a question (ask_user), an approval or a
    "connect this app" card;
  • the agent stopped working — the reply is ready, or the turn failed.

Toasts are shown in-process through WinRT, under CantoWork's own name and
icon (an AppUserModelId registered in HKCU — no installer step needed).
Nothing is shown while the main CantoWork window is the one in front: the
person can already see the chat. Clicking a toast brings the window up on
that chat.

The on/off switch lives in Settings › General and is saved per user.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import sys
import threading

if sys.platform == "win32":
    from ctypes import wintypes

from utils.logger import get_logger

log = get_logger(__name__)

AUMID = "CantoWork.Desktop"
APP_TITLE = "CantoWork"           # the main window's title (cantowork._create_main_hud)
_GROUP = "cantowork"
_KEEP = 20                         # live toast objects kept so their click handlers survive

_lock = threading.Lock()
_toasts: dict[str, object] = {}    # tag -> ToastNotification
_registered = False
_loop: asyncio.AbstractEventLoop | None = None
_enabled: bool | None = None


# ── settings ────────────────────────────────────────────────────────────
def _pref_path() -> str:
    from core.auth import auth_manager
    return auth_manager.get_user_data_path("notifications.json")


def enabled() -> bool:
    global _enabled
    if _enabled is None:
        try:
            with open(_pref_path(), encoding="utf-8") as f:
                _enabled = bool(json.load(f).get("enabled", True))
        except Exception:
            _enabled = True
    return _enabled


def set_enabled(on: bool) -> None:
    global _enabled
    _enabled = bool(on)
    path = _pref_path()
    try:
        if not os.path.dirname(path):     # nobody signed in yet: keep it in memory
            raise OSError("no user folder")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"enabled": _enabled}, f)
    except Exception as e:
        log.debug("notification pref not saved: %s", e)
    if not _enabled:
        clear_all()


def windows_allows() -> bool | None:
    """Does Windows itself let CantoWork show toasts? False when they're
    blocked in Settings › System › Notifications (for CantoWork or for every
    app); None when it can't tell."""
    if sys.platform != "win32":
        return None
    try:
        from winrt.windows.ui.notifications import NotificationSetting, ToastNotificationManager
        _register()
        return ToastNotificationManager.create_toast_notifier_with_id(AUMID).setting == NotificationSetting.ENABLED
    except Exception as e:
        log.debug("couldn't read the Windows notification setting: %s", e)
        return None


def open_windows_settings() -> None:
    if sys.platform == "darwin":
        import subprocess
        subprocess.Popen(["/usr/bin/open", "x-apple.systempreferences:com.apple.preference.notifications"])
        return
    if sys.platform == "win32":
        try:
            os.startfile("ms-settings:notifications")
        except Exception as e:
            log.debug("couldn't open notification settings: %s", e)


# ── window state (Win32) ────────────────────────────────────────────────
if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def _title_of(hwnd) -> str:
    n = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _is_ours(hwnd) -> bool:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()


def _main_window():
    found = []

    def cb(hwnd, _):
        if _is_ours(hwnd) and _user32.IsWindowVisible(hwnd) and _title_of(hwnd) == APP_TITLE:
            found.append(hwnd)
            return False
        return True
    _user32.EnumWindows(_EnumProc(cb), 0)
    return found[0] if found else None


def app_in_front() -> bool:
    """True when the main CantoWork window is the active, un-minimised window."""
    if sys.platform == "darwin":
        try:
            from AppKit import NSApplication
            app = NSApplication.sharedApplication()
            win = app.keyWindow()
            return bool(app.isActive()) and win is not None and str(win.title()) == APP_TITLE
        except Exception:
            return False
    if sys.platform != "win32":
        return False
    try:
        hwnd = _user32.GetForegroundWindow()
        return bool(hwnd) and _is_ours(hwnd) and _title_of(hwnd) == APP_TITLE \
            and not _user32.IsIconic(hwnd)
    except Exception:
        return False


def _raise_window():
    hwnd = _main_window()
    if not hwnd:
        return
    try:
        if _user32.IsIconic(hwnd):
            _user32.ShowWindow(hwnd, 9)                  # SW_RESTORE
        # Windows only lets the foreground app hand focus over; a tapped Alt
        # key counts as user input, which lifts that lock for this call.
        _user32.keybd_event(0x12, 0, 0, 0)
        _user32.keybd_event(0x12, 0, 2, 0)
        _user32.SetForegroundWindow(hwnd)
    except Exception as e:
        log.debug("couldn't raise the window: %s", e)


# ── toasts ──────────────────────────────────────────────────────────────
def _icon_path() -> str:
    roots = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
    if getattr(sys, "_MEIPASS", None):
        roots.insert(0, sys._MEIPASS)
    for r in roots:
        for rel in ("packaging/assets/cantowork.ico",):
            p = os.path.join(r, rel)
            if os.path.isfile(p):
                return p
    return ""


def _register() -> None:
    """Give toasts CantoWork's name and icon instead of 'Python'."""
    global _registered
    if _registered:
        return
    _registered = True
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{AUMID}") as k:
            winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "CantoWork")
            icon = _icon_path()
            if icon:
                winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, icon)
    except Exception as e:
        log.debug("toast app id not registered: %s", e)


def _esc(s: str) -> str:
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _clip(s, n: int) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def _chat_title(chat_id: str) -> str:
    try:
        from core import chat_store
        return str((chat_store.get_chat(chat_id) or {}).get("title") or "")
    except Exception:
        return ""


def _on_click(chat_id: str):
    _raise_window()
    if chat_id and _loop is not None:
        try:
            from core import web_server
            asyncio.run_coroutine_threadsafe(
                web_server.broadcast_app({"type": "open_chat", "chat_id": chat_id}), _loop)
        except Exception as e:
            log.debug("couldn't open the chat from a toast: %s", e)


def show(title: str, body: str, *, chat_id: str = "", tag: str = "", force: bool = False) -> bool:
    """Show a toast. Skipped when notifications are off or the app is in
    front (unless `force`). Returns True if one was shown."""
    global _loop
    if sys.platform == "darwin":
        if not enabled() or (not force and app_in_front()):
            return False
        return _show_mac(title, body)
    if sys.platform != "win32" or not enabled():
        return False
    if not force and app_in_front():
        return False
    try:
        _loop = asyncio.get_running_loop()
    except RuntimeError:
        pass
    try:
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager
    except Exception as e:
        log.debug("WinRT toasts unavailable: %s", e)
        return False
    _register()
    xml = (f'<toast launch="{_esc(chat_id)}"><visual><binding template="ToastGeneric">'
           f"<text>{_esc(_clip(title, 80))}</text><text>{_esc(_clip(body, 220))}</text>"
           f'</binding></visual><audio src="ms-winsoundevent:Notification.Default"/></toast>')
    try:
        doc = XmlDocument()
        doc.load_xml(xml)
        toast = ToastNotification(doc)
        tag = (tag or chat_id or "cw")[:60]
        toast.tag, toast.group = tag, _GROUP
        toast.add_activated(lambda *_: _on_click(chat_id))
        ToastNotificationManager.create_toast_notifier_with_id(AUMID).show(toast)
        with _lock:
            _toasts.pop(tag, None)
            _toasts[tag] = toast
            while len(_toasts) > _KEEP:
                _toasts.pop(next(iter(_toasts)))
        return True
    except Exception as e:
        log.warning("Desktop notification failed: %s", e)
        return False


def _show_mac(title: str, body: str) -> bool:
    """macOS Notification Center. Inside CantoWork.app the notification
    carries the app's own name and icon; clicking it brings the app forward."""
    title, body = _clip(title, 80), _clip(body, 220)
    try:
        from Foundation import NSUserNotification, NSUserNotificationCenter
        center = NSUserNotificationCenter.defaultUserNotificationCenter()
        if center is not None:
            n = NSUserNotification.alloc().init()
            n.setTitle_(title)
            n.setInformativeText_(body)
            n.setSoundName_("NSUserNotificationDefaultSoundName")
            center.deliverNotification_(n)
            return True
    except Exception as e:
        log.debug("NSUserNotification unavailable: %s", e)
    try:
        import subprocess

        def q(x):
            return '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"'
        subprocess.Popen(["/usr/bin/osascript", "-e",
                          f"display notification {q(body)} with title {q(title)} sound name \"default\""],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception as e:
        log.warning("Desktop notification failed: %s", e)
        return False


def clear(tag: str) -> None:
    """Take a toast that no longer applies (e.g. the question was answered)
    out of the Action Center."""
    if sys.platform != "win32" or not tag:
        return
    with _lock:
        had = _toasts.pop(tag[:60], None)
    if had is None:
        return
    try:
        from winrt.windows.ui.notifications import ToastNotificationManager
        ToastNotificationManager.history.remove_grouped_tag_with_id(tag[:60], _GROUP, AUMID)
    except Exception:
        pass


def clear_all() -> None:
    with _lock:
        tags = list(_toasts)
    for t in tags:
        clear(t)


# ── the two moments ─────────────────────────────────────────────────────
def waiting_on_user(chat_id: str, step: dict) -> None:
    """A card in the chat is waiting for an answer."""
    kind = step.get("kind")
    where = _chat_title(chat_id)
    label = step.get("label") or ""
    if kind == "question":
        title, body = "CantoWork has a question for you", label
    elif kind == "connect":
        app = (step.get("app") or {}).get("name") or "an app"
        title, body = f"CantoWork needs you to connect {app}", step.get("reason") or label
    else:
        title, body = "CantoWork needs your approval", label or step.get("reason") or ""
    if where:
        body = f"{body}\n{where}" if body else where
    show(title, body or "Open CantoWork to answer.", chat_id=chat_id, tag=chat_id)


def turn_finished(chat_id: str, reply: str = "", *, error: str = "") -> None:
    """The agent stopped working on this chat (not when the user pressed Stop)."""
    where = _chat_title(chat_id)
    if error:
        title, body = "CantoWork ran into a problem", error
    else:
        title = f"CantoWork finished: {where}" if where else "CantoWork finished"
        body = reply or "Your reply is ready."
    show(title, body, chat_id=chat_id or "", tag=chat_id or "cw")
