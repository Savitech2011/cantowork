"""
Start CantoWork in the background when you sign in to Windows (Settings → General).

Adds HKCU\\...\\Run\\CantoWork → CantoWork with --background: the core, the Ctrl+Win pet
hotkey and the pet start with no window on screen, and every chat saves to the app as usual.
Opening CantoWork later shows that same running copy (cantowork.py, /show hand-off).
While it's on, closing the window keeps CantoWork running in the background; Quit in the
app menu ends it.
"""

from __future__ import annotations

import os
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "CantoWork"


def command() -> str:
    """The command Windows runs at sign-in (no console window)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    exe = sys.executable
    w = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(w):
        exe = w
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return f'"{exe}" "{os.path.join(root, "cantowork.py")}" --background'


def is_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, NAME)
        return "--background" in str(val)
    except OSError:
        return False


TASK = "CantoWork Startup"


def _task(on: bool) -> None:
    """Backup trigger: a sign-in task (30 s delay) beside the Run key. Windows sometimes skips Run
    entries at boot; the app ignores a second start (it shows the running copy instead)."""
    import subprocess
    if on:
        exe, _, args = command().partition('" ')
        exe = exe.lstrip('"')
        ps = (f"$a=New-ScheduledTaskAction -Execute '{exe}' -Argument '{args}';"
              "$t=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; $t.Delay='PT30S';"
              "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
              "-ExecutionTimeLimit ([TimeSpan]::Zero);"
              f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force | Out-Null")
    else:
        ps = f"Unregister-ScheduledTask -TaskName '{TASK}' -Confirm:$false -ErrorAction SilentlyContinue"
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30,
                       creationflags=0x08000000)
    except Exception:
        pass


def set_enabled(on: bool) -> bool:
    """Turn the sign-in start on/off. Returns the new state."""
    if sys.platform != "win32":
        return False
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, NAME)
            except OSError:
                pass
    _task(on)
    return is_enabled()


def refresh() -> None:
    """Keep the sign-in start pointing at this copy: after the app moves or its launcher is
    renamed, an old Run entry / startup task would start nothing. Rewrites both when stale."""
    if sys.platform != "win32" or not is_enabled():
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, NAME)
    except OSError:
        return
    if str(val) != command():
        set_enabled(True)
