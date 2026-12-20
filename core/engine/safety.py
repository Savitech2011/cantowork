"""
CantoWork Engine — risky command screening

Every shell command and Python snippet the agent wants to run is checked here
first. A match doesn't block the action forever: the agent has to show the
user exactly what it is about to run, and only re-run it with
user_confirmed=true after the user says yes in chat.

Rules are (key, regex, plain-English reason). The key identifies the rule in
logs; the reason is what the user sees.
"""

import re
from dataclasses import dataclass

_I = re.IGNORECASE

_SHELL_RULES: list[tuple[str, str, str]] = [
    # ── deleting things ──────────────────────────────────────────────────
    ("rm-recursive", r"\brm\s+(-[a-z]*r[a-z]*f?|-[a-z]*f[a-z]*r|--recursive)\b",
     "recursively deletes files"),
    ("rm-root", r"\brm\s+.*\s(/|~|\$HOME|/\*)(\s|$)", "deletes from the root or home folder"),
    ("del-recursive", r"\b(del|erase)\b.*\s/s\b", "recursively deletes files (del /s)"),
    ("rd-recursive", r"\b(rd|rmdir)\b.*\s/s\b", "deletes a folder tree (rmdir /s)"),
    ("ps-remove-recurse", r"\b(remove-item|ri|rm|del)\b.*-recurse", "recursively deletes files (Remove-Item -Recurse)"),
    ("find-delete", r"\bfind\b.*\s-delete\b", "deletes every file a search matches"),
    ("git-clean", r"\bgit\s+clean\b.*-[a-z]*[fdx]", "permanently deletes untracked files (git clean)"),
    ("cipher-wipe", r"\bcipher\b.*\s/w", "wipes free disk space"),
    ("shadow-copies", r"\b(vssadmin|wmic\s+shadowcopy)\b.*\bdelete\b", "deletes Windows restore points"),

    # ── disks and the OS ─────────────────────────────────────────────────
    ("format-disk", r"\b(format(-volume)?\s+[a-z]:|format-volume|mkfs(\.\w+)?)\b", "formats a disk"),
    ("diskpart", r"\bdiskpart\b", "changes disk partitions"),
    ("clear-disk", r"\b(clear-disk|initialize-disk|remove-partition)\b", "erases or repartitions a disk"),
    ("dd-device", r"\bdd\b.*\bof=/dev/", "writes raw data to a device"),
    ("boot-config", r"\b(bcdedit|bootrec)\b", "changes how Windows boots"),
    ("power-off", r"\b(shutdown|restart-computer|stop-computer|reboot|poweroff|halt)\b", "shuts down or restarts the computer"),
    ("registry-write", r"\breg(\.exe)?\s+(delete|add|import)\b|\b(remove-item|set-itemproperty|new-itemproperty|remove-itemproperty)\b.*\bhk(lm|cu|cr|u)\b",
     "changes the Windows registry"),
    ("system-files", r"[a-z]:\\windows\\(system32|syswow64)\b.*\b(del|remove-item|rm|move|ren)\b|\b(del|remove-item|rm|move|ren)\b.*[a-z]:\\windows\\(system32|syswow64)",
     "touches Windows system files"),
    ("ownership", r"\b(takeown|icacls|cacls)\b|\bchmod\s+-r\s+777\b|\bchown\s+-r\b", "changes file ownership or permissions"),
    ("defender", r"\bset-mppreference\b|\badd-mppreference\b.*exclusion|\bnetsh\s+advfirewall\b.*\b(off|delete)\b",
     "weakens antivirus or firewall protection"),
    ("services", r"\b(sc(\.exe)?\s+(delete|config|stop)|stop-service|set-service|remove-service)\b", "stops or changes a Windows service"),
    ("accounts", r"\bnet\s+(user|localgroup)\b.*\s(/add|/delete|/active)|\b(new|remove|set)-localuser\b|\badd-localgroupmember\b",
     "changes user accounts"),
    ("kill-system", r"\b(taskkill|stop-process)\b.*\b(explorer|winlogon|csrss|lsass|svchost|wininit|services)\b",
     "kills a core Windows process"),
    ("kill-all", r"\bkill\s+-9\s+-1\b|\bkillall\b|\bpkill\s+-9\b", "kills many processes at once"),
    ("fork-bomb", r":\(\)\s*\{\s*:\|:&\s*\}\s*;\s*:", "fork bomb"),

    # ── running code from the internet ───────────────────────────────────
    ("pipe-to-shell", r"\b(curl|wget|iwr|invoke-webrequest|irm|invoke-restmethod)\b.*\|\s*(sh|bash|zsh|iex|invoke-expression|python3?|pwsh|powershell)\b",
     "downloads and runs a script straight from the internet"),
    ("encoded-command", r"-(e|enc|encodedcommand)\s+[a-z0-9+/=]{20,}", "runs a hidden (encoded) PowerShell command"),
    ("execution-policy", r"\bset-executionpolicy\b\s+(unrestricted|bypass)", "turns off PowerShell script protection"),

    # ── source control and publishing ────────────────────────────────────
    ("git-force-push", r"\bgit\s+push\b.*(\s--force\b|\s-f\b|--force-with-lease)", "force-pushes and can overwrite others' work"),
    ("git-hard-reset", r"\bgit\s+reset\s+--hard\b", "throws away uncommitted changes (git reset --hard)"),
    ("git-checkout-discard", r"\bgit\s+(checkout|restore)\s+(--\s+)?\.(\s|$)", "throws away uncommitted changes"),
    ("publish-package", r"\b(npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\bcargo\s+publish\b", "publishes a package publicly"),

    # ── databases ────────────────────────────────────────────────────────
    ("sql-drop", r"\b(drop\s+(table|database|schema)|truncate\s+table)\b", "drops or empties database tables"),
    ("sql-delete-all", r"\bdelete\s+from\s+\w+\s*(;|$)", "deletes every row in a table"),
]

_PYTHON_RULES: list[tuple[str, str, str]] = [
    ("py-rmtree", r"\bshutil\.rmtree\s*\(", "deletes a folder tree"),
    ("py-remove", r"\bos\.(remove|unlink|rmdir|removedirs)\s*\(|\.unlink\s*\(|\.rmdir\s*\(", "deletes files"),
    ("py-registry", r"\bwinreg\.(SetValue|SetValueEx|DeleteKey|DeleteValue|CreateKey)", "changes the Windows registry"),
    ("py-ctypes-admin", r"\bShellExecute\w*\s*\(.*runas", "asks for administrator rights"),
]


@dataclass
class Verdict:
    risky: bool
    rule: str = ""
    reason: str = ""


def _scan(text: str, rules) -> Verdict:
    for key, pattern, reason in rules:
        if re.search(pattern, text, _I):
            return Verdict(True, key, reason)
    return Verdict(False)


def check_command(command: str) -> Verdict:
    return _scan(command or "", _SHELL_RULES)


def check_python(code: str) -> Verdict:
    """Python is checked against its own rules and the shell rules, since
    snippets often shell out (subprocess, os.system)."""
    v = _scan(code or "", _PYTHON_RULES)
    return v if v.risky else _scan(code or "", _SHELL_RULES)
