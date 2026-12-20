"""
CantoWork Wallet: encrypted storage for every secret on this PC.

Two kinds of secret live here:
  * "app": keys CantoWork itself needs (AI providers, Settings → Set up). They are
    loaded into the process environment at start-up, so the rest of the code keeps
    reading os.environ / config as before.
  * "personal": the person's own secrets for their projects (API keys for apps they
    build, tokens, passwords). The agent can use one by name with {{wallet:NAME}},
    and only after the person approves. It never sees the value.

Values are encrypted with Windows DPAPI, or a Keychain-held key on macOS
(utils.osutil.protect). The file is wallet.json in the per-user data root, shared by
every profile on this Windows account, like .env was.

Secrets that older versions kept in plaintext .env are moved here on first start
(migrate_env), and their .env lines are replaced with a comment.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
# .env variables that are secrets (moved into the Wallet). Others stay in .env.
SECRET_ENV_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASS|PAT|CREDENTIALS?)$|_KEY_|API_KEY", re.I)
PLACEHOLDER_RE = re.compile(r"\{\{\s*wallet:([A-Za-z_][A-Za-z0-9_]{0,63})\s*\}\}")
_ENTROPY = b"cantowork-wallet-v1"
_lock = threading.RLock()


class WalletError(Exception):
    pass


def _path() -> Path:
    override = os.environ.get("CANTOWORK_WALLET_PATH")
    if override:
        return Path(override)
    from utils.paths import default_user_root
    return Path(default_user_root()) / "wallet.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _read() -> dict:
    p = _path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "items": {}}


def _write(data: dict) -> None:
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _seal(value: str) -> str:
    from utils import osutil
    blob = osutil.protect(value.encode("utf-8"), _ENTROPY if osutil.IS_WIN else None)
    if blob is None:
        raise WalletError("Couldn't encrypt the secret on this PC.")
    return base64.b64encode(blob).decode("ascii")


def _open(sealed: str) -> str | None:
    from utils import osutil
    try:
        raw = osutil.unprotect(base64.b64decode(sealed), _ENTROPY if osutil.IS_WIN else None)
    except Exception:
        return None
    return raw.decode("utf-8") if raw is not None else None


def _hint(value: str) -> str:
    return "••••" + value[-4:] if len(value) >= 12 else "••••"


# ── public API ───────────────────────────────────────────────────────────
def list_items(kind: str | None = None) -> list[dict]:
    """Every secret without its value: name, kind, note, tags, hint, dates."""
    with _lock:
        items = _read()["items"]
    out = []
    for name, it in sorted(items.items()):
        if kind and it.get("kind") != kind:
            continue
        out.append({"name": name, "kind": it.get("kind", "personal"), "note": it.get("note", ""),
                    "tags": it.get("tags", []), "hint": it.get("hint", "••••"),
                    "created": it.get("created"), "updated": it.get("updated"),
                    "last_used": it.get("last_used")})
    return out


def names(kind: str | None = None) -> list[str]:
    return [i["name"] for i in list_items(kind)]


def has(name: str) -> bool:
    with _lock:
        return name in _read()["items"]


def get(name: str, *, touch: bool = False) -> str | None:
    with _lock:
        data = _read()
        it = data["items"].get(name)
        if not it:
            return None
        value = _open(it.get("value", ""))
        if value is not None and touch:
            it["last_used"] = _now()
            _write(data)
        return value


def put(name: str, value: str, *, kind: str = "personal", note: str = "", tags=None,
        export_env: bool | None = None) -> dict:
    """Add or replace a secret. App secrets are also put into os.environ."""
    name = (name or "").strip()
    if not NAME_RE.match(name):
        raise WalletError("Use letters, numbers and underscores for the name, starting with a letter (e.g. STRIPE_KEY).")
    value = (value or "").replace("\r", "").strip("\n")
    if not value.strip():
        raise WalletError("The secret is empty.")
    if len(value) > 20000:
        raise WalletError("That secret is too long (20,000 characters max).")
    kind = "app" if kind == "app" else "personal"
    with _lock:
        data = _read()
        old = data["items"].get(name, {})
        data["items"][name] = {
            "value": _seal(value), "kind": kind, "hint": _hint(value),
            "note": (note if note is not None else old.get("note", ""))[:300],
            "tags": [str(t)[:30] for t in (tags if tags is not None else old.get("tags", []))][:10],
            "created": old.get("created") or _now(), "updated": _now(),
            "last_used": old.get("last_used"),
        }
        _write(data)
    if export_env if export_env is not None else kind == "app":
        _export(name, value)
    return list_items_by_name(name)


def list_items_by_name(name: str) -> dict:
    return next((i for i in list_items() if i["name"] == name), {})


def delete(name: str) -> bool:
    with _lock:
        data = _read()
        it = data["items"].pop(name, None)
        if it is None:
            return False
        _write(data)
    if it.get("kind") == "app":
        os.environ.pop(name, None)
        try:
            import config as _cfg
            if hasattr(_cfg, name):
                setattr(_cfg, name, "")
        except Exception:
            pass
    return True


def _export(name: str, value: str) -> None:
    os.environ[name] = value
    try:
        import sys
        cfg = sys.modules.get("config")
        if cfg is not None and hasattr(cfg, name):
            setattr(cfg, name, value)
    except Exception:
        pass


def load_into_env() -> int:
    """Put every app secret into os.environ. Called by config.py at import."""
    n = 0
    with _lock:
        items = _read()["items"]
    for name, it in items.items():
        if it.get("kind") != "app":
            continue
        value = _open(it.get("value", ""))
        if value is not None:
            os.environ[name] = value
            n += 1
    return n


def is_secret_env(name: str) -> bool:
    return bool(SECRET_ENV_RE.search(name or ""))


def migrate_env(env_path: str) -> list[str]:
    """Move secret lines out of a plaintext .env into the Wallet. Each moved line
    becomes a comment. A value is only removed from .env after it reads back."""
    try:
        lines = Path(env_path).read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return []
    moved, out = [], []
    for line in lines:
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$", line)
        if not m or not is_secret_env(m.group(1)):
            out.append(line)
            continue
        name, value = m.group(1), m.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if not value:
            out.append(line)
            continue
        try:
            if not has(name):
                put(name, value, kind="app", note="Moved from .env", export_env=False)
            if get(name) is None:
                out.append(line)
                continue
        except WalletError:
            out.append(line)
            continue
        out.append(f"# {name} is kept encrypted in the CantoWork Wallet (Settings → Wallet)\n")
        moved.append(name)
    if moved:
        tmp = Path(env_path).with_suffix(".tmp")
        tmp.write_text("".join(out), encoding="utf-8")
        os.replace(tmp, env_path)
    return moved


# ── the agent's use of personal secrets ──────────────────────────────────
def placeholders(text: str) -> list[str]:
    return list(dict.fromkeys(PLACEHOLDER_RE.findall(text or "")))


def fill(text: str) -> str:
    """Swap {{wallet:NAME}} for the value. Raises WalletError for a missing name."""
    def sub(m):
        v = get(m.group(1), touch=True)
        if v is None:
            raise WalletError(f"There's no secret called {m.group(1)} in the Wallet.")
        return v
    return PLACEHOLDER_RE.sub(sub, text or "")


def mask(text: str) -> str:
    """Hide any Wallet value that shows up in tool output, logs or chats."""
    if not text:
        return text
    with _lock:
        items = _read()["items"]
    for name, it in items.items():
        v = _open(it.get("value", ""))
        if v and len(v) >= 6 and v in text:
            text = text.replace(v, f"[wallet:{name}]")
    return text


def deep_placeholders(obj) -> list[str]:
    """Every {{wallet:NAME}} in a tool call's arguments (nested dicts/lists)."""
    found: list[str] = []

    def walk(o):
        if isinstance(o, str):
            found.extend(placeholders(o))
        elif isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, (list, tuple)):
            for v in o:
                walk(v)
    walk(obj)
    return list(dict.fromkeys(found))


def deep_fill(obj):
    if isinstance(obj, str):
        return fill(obj) if "{{" in obj else obj
    if isinstance(obj, dict):
        return {k: deep_fill(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [deep_fill(v) for v in obj]
    return obj


def approval_hit(names_: list[str], tool: str) -> dict:
    """The approval card for a tool call that uses Wallet secrets."""
    missing = [n for n in names_ if not has(n)]
    label = "Use " + ("a secret" if len(names_) == 1 else f"{len(names_)} secrets") + " from your Wallet"
    reason = ("CantoWork fills in the value when the tool runs. The AI never sees it, and it's hidden in "
              "chats and logs.")
    if missing:
        reason += f" Not in your Wallet: {', '.join(missing)}."
    return {"label": label, "reason": reason, "detail": f"{', '.join(names_)} → {tool}", "hard": True}


def agent_note() -> str:
    """One line for the system prompt: which secrets the agent may ask to use."""
    n = names("personal")
    if not n:
        return ""
    return ("Wallet secrets you can use by name (the value is filled in after the user approves; you never see "
            "it): " + ", ".join(f"{{{{wallet:{x}}}}}" for x in n[:40]) + ". Never ask the user to paste these.")
