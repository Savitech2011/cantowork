"""
CantoWork Agent — Authentication System
All accounts and session data live under data/users/ and data/users.json.
"""

from __future__ import annotations

import os
import json
import hashlib
import base64
import secrets
from datetime import datetime, timezone
from typing import Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from utils.logger import get_logger
from utils.paths import get_data_dir, get_project_root, is_frozen

log = get_logger(__name__)


def _atomic_write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ---------------------------------------------------------------------- DPAPI
# Saved passwords are sealed with Windows DPAPI (CryptProtectData, user scope):
# only this Windows account on this machine can unseal them, which also covers
# the headless automation runner (its scheduled task runs as the same user).
_DPAPI_ENTROPY = b"CantoWork/local-account-password/v1"


def _protect(secret: str) -> str:
    """DPAPI on Windows, a Keychain-held key on macOS (utils/osutil.py)."""
    from utils.osutil import protect
    blob = protect(secret.encode("utf-8"), _DPAPI_ENTROPY)
    return base64.b64encode(blob).decode() if blob else ""


def _unprotect(token: str) -> str:
    from utils.osutil import unprotect
    try:
        blob = unprotect(base64.b64decode(token), _DPAPI_ENTROPY)
    except (ValueError, TypeError):
        return ""
    return blob.decode("utf-8") if blob else ""


def _read_json(path: str, default: Any) -> Any:
    if not os.path.isfile(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        log.warning(f"Could not read {path}: {e}")
        return default


class AuthManager:
    def __init__(self):
        self.current_user: str | None = None
        self._key: bytes | None = None
        self._cipher: Fernet | None = None

        self._migrate_exe_data_if_needed()
        self._ensure_data_layout()
        self.sync_users_from_folders()
        self.settings = self._load_settings()

    # ------------------------------------------------------------------ paths
    @property
    def data_dir(self) -> str:
        return get_data_dir()

    @property
    def users_file(self) -> str:
        return os.path.join(self.data_dir, "users.json")

    @property
    def settings_file(self) -> str:
        return os.path.join(self.data_dir, "session.json")

    def users_root(self) -> str:
        return os.path.join(self.data_dir, "users")

    def user_dir(self, username: str) -> str:
        return os.path.join(self.users_root(), username)

    def user_profile_path(self, username: str) -> str:
        return os.path.join(self.user_dir(username), "profile.json")

    # ------------------------------------------------------------------ layout
    def _ensure_data_layout(self) -> None:
        os.makedirs(self.users_root(), exist_ok=True)
        if not os.path.isfile(self.users_file):
            _atomic_write_json(self.users_file, {})

    def _migrate_exe_data_if_needed(self) -> None:
        """
        If an in-tree .exe build used its own data/ folder before, merge that into the shared project data/
        so accounts and tokens are not split across two folders.
        """
        if not is_frozen():
            return

        import sys

        exe_data = os.path.join(os.path.dirname(sys.executable), "data")
        shared_data = os.path.join(get_project_root(), "data")

        if not os.path.isdir(exe_data) or os.path.abspath(exe_data) == os.path.abspath(shared_data):
            return
        if not os.path.isdir(shared_data):
            return

        exe_users = os.path.join(exe_data, "users.json")
        shared_users = os.path.join(shared_data, "users.json")
        if os.path.isfile(exe_users):
            exe_registry = _read_json(exe_users, {})
            shared_registry = _read_json(shared_users, {})
            merged = {**exe_registry, **shared_registry}  # shared wins on conflict
            if merged != shared_registry:
                _atomic_write_json(shared_users, merged)
                log.info("Merged account registry from the .exe data/ into project data/")

        exe_session = os.path.join(exe_data, "session.json")
        shared_session = os.path.join(shared_data, "session.json")
        if os.path.isfile(exe_session) and not os.path.isfile(shared_session):
            try:
                import shutil

                shutil.copy2(exe_session, shared_session)
                log.info("Copied session.json from the .exe data/ to project data/")
            except OSError as e:
                log.warning(f"Session copy failed: {e}")

        exe_users_dir = os.path.join(exe_data, "users")
        shared_users_dir = os.path.join(shared_data, "users")
        if os.path.isdir(exe_users_dir):
            os.makedirs(shared_users_dir, exist_ok=True)
            for name in os.listdir(exe_users_dir):
                src = os.path.join(exe_users_dir, name)
                dst = os.path.join(shared_users_dir, name)
                if not os.path.isdir(src):
                    continue
                if not os.path.exists(dst):
                    try:
                        import shutil

                        shutil.copytree(src, dst)
                        log.info(f"Copied user folder into shared data: {name}")
                    except OSError as e:
                        log.warning(f"Could not copy user {name}: {e}")

    # ------------------------------------------------------------------ registry
    def _load_users_registry(self) -> dict:
        return _read_json(self.users_file, {})

    def _save_users_registry(self, users: dict) -> None:
        _atomic_write_json(self.users_file, users)

    def sync_users_from_folders(self) -> None:
        """
        Ensure every folder under data/users/<name>/ is registered in users.json
        and has a profile.json (pull account data from user folders).
        """
        users = self._load_users_registry()
        changed = False

        if not os.path.isdir(self.users_root()):
            return

        for name in os.listdir(self.users_root()):
            user_path = self.user_dir(name)
            if not os.path.isdir(user_path):
                continue

            profile = _read_json(self.user_profile_path(name), {})
            if profile.get("username") and profile["username"] != name:
                name = profile["username"]

            if profile.get("salt") and profile.get("password_hash"):
                if name not in users or users[name].get("password_hash") != profile["password_hash"]:
                    users[name] = {
                        "salt": profile["salt"],
                        "password_hash": profile["password_hash"],
                    }
                    changed = True

            if name not in users:
                # Folder exists but no credentials — keep folder, skip login until signup/login
                self._ensure_user_folder(name, save_profile_only=True)
                continue

            if not profile.get("salt"):
                users[name].setdefault("salt", users[name].get("salt"))
                self._write_user_profile(
                    name,
                    users[name]["salt"],
                    users[name]["password_hash"],
                    touch_login=False,
                )
                changed = True

        if changed:
            self._save_users_registry(users)
            log.info("Synced users.json from data/users/ folders")

    def _load_settings(self) -> dict:
        settings = _read_json(self.settings_file, {})
        if "saved_passwords" in settings or "auto_login_pass" in settings:
            self._migrate_plaintext_passwords(settings)
        return settings

    def _migrate_plaintext_passwords(self, settings: dict) -> None:
        """Seal passwords older builds kept in plain text, then wipe them."""
        plain = dict(settings.pop("saved_passwords", None) or {})
        auto_pw = settings.pop("auto_login_pass", None)
        auto_user = settings.get("auto_login_user")
        if auto_user and auto_pw:
            plain[auto_user] = auto_pw   # newest password for that account
        sealed = settings.setdefault("protected_passwords", {})
        lost = []
        for user, pw in plain.items():
            if not pw:
                continue
            token = _protect(pw)
            if token:
                sealed[user] = token
            else:
                lost.append(user)
        if lost:
            log.warning(f"Could not protect saved passwords for {', '.join(lost)}; "
                        "they will need to sign in again.")
        self.settings = settings
        self._save_settings()
        log.info(f"Moved {len(plain) - len(lost)} saved password(s) into Windows-protected storage")

    def _save_settings(self) -> None:
        _atomic_write_json(self.settings_file, self.settings)

    # ------------------------------------------------------------------ crypto
    def _derive_key(self, password: str, salt: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=100000,
        )
        return base64.urlsafe_b64encode(kdf.derive(password.encode()))

    def _password_hash(self, password: str, salt: bytes) -> str:
        return hashlib.sha256(password.encode() + salt).hexdigest()

    # ------------------------------------------------------------------ user folder
    def _ensure_user_folder(self, username: str, save_profile_only: bool = False) -> str:
        path = self.user_dir(username)
        os.makedirs(path, exist_ok=True)
        os.makedirs(os.path.join(path, "memory"), exist_ok=True)
        if save_profile_only and not os.path.isfile(self.user_profile_path(username)):
            _atomic_write_json(
                self.user_profile_path(username),
                {
                    "username": username,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        return path

    def _write_user_profile(
        self,
        username: str,
        salt_b64: str,
        password_hash: str,
        *,
        touch_login: bool = True,
    ) -> None:
        self._ensure_user_folder(username)
        profile = _read_json(self.user_profile_path(username), {})
        profile.update(
            {
                "username": username,
                "salt": salt_b64,
                "password_hash": password_hash,
            }
        )
        if "created_at" not in profile:
            profile["created_at"] = datetime.now(timezone.utc).isoformat()
        if touch_login:
            profile["last_login"] = datetime.now(timezone.utc).isoformat()
        _atomic_write_json(self.user_profile_path(username), profile)

    def _persist_account(self, username: str, password: str, salt: bytes, password_hash: str) -> None:
        salt_b64 = base64.b64encode(salt).decode()
        users = self._load_users_registry()
        users[username] = {"salt": salt_b64, "password_hash": password_hash}
        self._save_users_registry(users)
        self._write_user_profile(username, salt_b64, password_hash)

        self.settings["auto_login_user"] = username
        self.settings["last_user"] = username
        self._seal_password(username, password)
        self._save_settings()
        log.info(f"Account saved for {username} under {self.user_dir(username)}")

    # ------------------------------------------------------------------ saved credentials
    # Per-account saved passwords let the account picker and stay-signed-in
    # log in without typing. They live in session.json only as DPAPI-sealed
    # blobs ("protected_passwords"); auto-login uses auto_login_user's entry.
    def _seal_password(self, username: str, password: str) -> None:
        token = _protect(password)
        if token:
            self.settings.setdefault("protected_passwords", {})[username] = token
        else:
            log.warning(f"Could not protect the password for {username}; it was not saved.")

    def saved_password(self, username: str) -> str:
        token = (self.settings.get("protected_passwords") or {}).get(username)
        return _unprotect(token) if token else ""

    def has_saved_password(self, username: str) -> bool:
        return bool((self.settings.get("protected_passwords") or {}).get(username))

    def remember_password(self, username: str, password: str) -> None:
        self._seal_password(username, password)
        self._save_settings()

    def login_saved(self, username: str) -> bool:
        """Log in using the stored password (face gate must pass afterwards)."""
        pw = self.saved_password(username)
        return bool(pw) and self.login(username, pw, persist_session=True)

    def face_signature_file(self, username: str) -> str:
        return os.path.join(self.user_dir(username), "face_signature.json")

    def has_face_signature(self, username: str) -> bool:
        return os.path.isfile(self.face_signature_file(username))

    def account_overview(self) -> list[dict]:
        """Everything the account-picker window needs to render."""
        out = []
        for name in self.get_available_accounts():
            profile = _read_json(self.user_profile_path(name), {})
            out.append({
                "username": name,
                "has_saved": self.has_saved_password(name),
                "has_face": self.has_face_signature(name),
                "last_login": profile.get("last_login", ""),
            })
        # most recently used first
        out.sort(key=lambda a: a["last_login"] or "", reverse=True)
        return out

    # ------------------------------------------------------------------ public API
    def get_available_accounts(self) -> list[str]:
        registry = self._load_users_registry()
        names = set(registry.keys())
        if os.path.isdir(self.users_root()):
            for name in os.listdir(self.users_root()):
                if os.path.isdir(self.user_dir(name)):
                    names.add(name)
        return sorted(names)

    def try_auto_login(self) -> bool:
        self.settings = self._load_settings()
        self.sync_users_from_folders()

        # Only a stay-signed-in session (auto_login_user) logs in by itself;
        # signing out clears it, while the account's saved password stays.
        username = self.settings.get("auto_login_user")
        password = self.saved_password(username) if username else ""

        if username and password:
            log.info(f"Auto-login attempt for: {username} (data: {self.data_dir})")
            if self.login(username, password, persist_session=False):
                return True

        if username and not password:
            log.warning(f"Session missing password for {username}; login required.")

        return False

    def signup(self, username: str, password: str) -> bool:
        username = (username or "").strip()
        if not username or not password:
            return False

        users = self._load_users_registry()
        if username in users:
            return False

        salt = os.urandom(16)
        password_hash = self._password_hash(password, salt)

        self._persist_account(username, password, salt, password_hash)
        return self._activate_session(username, password, salt)

    def login(self, username: str, password: str, persist_session: bool = True) -> bool:
        username = (username or "").strip()
        if not username or not password:
            return False

        self.sync_users_from_folders()
        users = self._load_users_registry()

        if username not in users:
            log.warning(f"Unknown user: {username}")
            return False

        user_data = users[username]
        if not user_data.get("salt") or not user_data.get("password_hash"):
            log.warning(f"Account has no password set: {username}")
            return False
        salt = base64.b64decode(user_data["salt"])
        if self._password_hash(password, salt) != user_data["password_hash"]:
            log.warning(f"Failed login for: {username}")
            return False

        if not self._activate_session(username, password, salt):
            return False

        if persist_session:
            self.settings["auto_login_user"] = username
            self.settings["last_user"] = username
            self._seal_password(username, password)
            self._save_settings()
            self._write_user_profile(
                username,
                user_data["salt"],
                user_data["password_hash"],
                touch_login=True,
            )

        return True

    def _activate_session(self, username: str, password: str, salt: bytes) -> bool:
        self.current_user = username
        self._key = self._derive_key(password, salt)
        self._cipher = Fernet(self._key)
        self._ensure_user_folder(username)
        log.info(f"Logged in: {username}")
        return True

    def activate_cloud_user(self, username: str, *, email: str = "", name: str = "") -> bool:
        """Open a local data folder for a signed-in CantoWork (online) account.

        The online sign-in is what proves who you are, so no local password is
        asked for. A brand-new folder gets a random local secret; an existing
        local account keeps its own password when one is saved here."""
        username = (username or "").strip()
        if not username:
            return False
        self.sync_users_from_folders()
        users = self._load_users_registry()
        entry = users.get(username) or {}
        pw = self.saved_password(username)
        if entry.get("salt") and pw and \
                self._password_hash(pw, base64.b64decode(entry["salt"])) == entry.get("password_hash"):
            salt = base64.b64decode(entry["salt"])
        elif entry:
            # local account whose password isn't saved: the session key is only
            # a per-run secret, so a fresh one is fine
            pw, salt = secrets.token_urlsafe(24), os.urandom(16)
        else:
            pw, salt = secrets.token_urlsafe(24), os.urandom(16)
            self._persist_account(username, pw, salt, self._password_hash(pw, salt))
        self._activate_session(username, pw, salt)

        profile = _read_json(self.user_profile_path(username), {})
        profile.update({"username": username, "last_login": datetime.now(timezone.utc).isoformat()})
        if email:
            profile["email"] = email
        if name:
            profile["display_name"] = name
        _atomic_write_json(self.user_profile_path(username), profile)
        self.settings["last_user"] = username
        self._save_settings()
        return True

    # ── using CantoWork without an online account ──
    def offline_user(self) -> str:
        """The profile to open straight away when the person chose to skip sign-in, else ""."""
        if not self.settings.get("signin_skipped"):
            return ""
        return self.settings.get("offline_user") or ""

    def continue_without_account(self) -> str:
        """Open (or create) a local profile with no password and remember the choice,
        so later launches go straight into the app. Returns the profile name."""
        name = self.settings.get("offline_user") or self.settings.get("last_user") or ""
        if not name:
            import getpass
            try:
                wanted = getpass.getuser()
            except Exception:
                wanted = "me"
            name = self.free_username(wanted)
        self.activate_cloud_user(name)
        self.settings["signin_skipped"] = True
        self.settings["offline_user"] = name
        self._save_settings()
        return name

    def forget_skip(self) -> None:
        """Signing in later replaces the skipped state."""
        if self.settings.pop("signin_skipped", None) is not None:
            self._save_settings()

    def free_username(self, wanted: str) -> str:
        """A folder-safe username based on `wanted` that no account uses yet."""
        import re
        base = re.sub(r"[^A-Za-z0-9_-]", "", wanted or "")[:20] or "user"
        taken = {n.lower() for n in self.get_available_accounts()}
        name, n = base, 2
        while name.lower() in taken:
            name, n = f"{base}{n}", n + 1
        return name

    def get_user_data_path(self, filename: str) -> str:
        if not self.current_user:
            return filename
        return os.path.join(self.user_dir(self.current_user), filename)

    def logout(self, *, clear_saved_session: bool = False) -> None:
        self.current_user = None
        self._key = None
        self._cipher = None
        if clear_saved_session:
            self.settings.pop("auto_login_user", None)
            self._save_settings()


auth_manager = AuthManager()
