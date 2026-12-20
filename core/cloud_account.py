"""
CantoWork — online account on this computer.

People sign in on the website (Google, Microsoft, GitHub or an emailed code).
The website hands the sign-in to the app with a one-time cantowork:// link;
this module redeems it, keeps the session so the app stays signed in, and
links the online account to a local data folder (core.auth).

  • account.json   who is signed in + the refresh token, encrypted with Windows
                   DPAPI so it only opens for this Windows user on this PC
  • the app-auth Edge Function (supabase/functions/app-auth) does the server side
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from utils.logger import get_logger

log = get_logger(__name__)

# Self-hosters can point the app at their own Supabase project with these two.
SUPABASE_URL = os.environ.get("CANTOWORK_SUPABASE_URL") or "https://fcuouwgtblhgmrxngbha.supabase.co"
# public (anon) key — safe to ship, row-level security guards the data
SUPABASE_ANON_KEY = os.environ.get("CANTOWORK_SUPABASE_ANON_KEY") or ("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZjdW91d2d0"
                     "YmxoZ21yeG5nYmhhIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI1OTU1OTQsImV4cCI6MjEwODE3MTU5NH0."
                     "eRxn3RZYVM9kXpbbLcHRBH89BtdnUnR5rWjWU3s39H4")
FUNCTION_URL = f"{SUPABASE_URL}/functions/v1/app-auth"
SITE_URL = os.environ.get("CANTOWORK_SITE_URL", "https://cantowork.vercel.app")
SCHEME = "cantowork"
HANDOFF_PORT = 47615          # the running app listens here for forwarded links
_TIMEOUT = 15
_PENDING_TTL = 20 * 60


class AccountError(Exception):
    """A sign-in step failed; str(e) is safe to show to the user."""


# ── storage ──────────────────────────────────────────────────────────────────
def _data_dir() -> str:
    from core.auth import auth_manager
    return auth_manager.data_dir


def _account_file() -> str:
    return os.path.join(_data_dir(), "account.json")


def _links_file() -> str:
    return os.path.join(_data_dir(), "account_links.json")


def _protect(text: str) -> str:
    try:
        import win32crypt
        blob = win32crypt.CryptProtectData(text.encode("utf-8"), "CantoWork", None, None, None, 0)
        return "dpapi:" + base64.b64encode(blob).decode()
    except Exception:
        # not Windows / pywin32 missing — fall back to plain (still per-user folder)
        return "plain:" + base64.b64encode(text.encode("utf-8")).decode()


def _unprotect(value: str) -> str:
    kind, _, data = (value or "").partition(":")
    raw = base64.b64decode(data or "")
    if kind == "dpapi":
        import win32crypt
        return win32crypt.CryptUnprotectData(raw, None, None, None, 0)[1].decode("utf-8")
    if kind == "plain":
        return raw.decode("utf-8")
    return ""


def _read(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def load() -> dict | None:
    """The signed-in account ({id, email, name, avatar_url, provider, username})
    or None. Never includes the refresh token."""
    acc = _read(_account_file(), None)
    if not isinstance(acc, dict) or not acc.get("id"):
        return None
    return {k: v for k, v in acc.items() if k != "refresh_token"}


def _save(user: dict, refresh_token: str, username: str) -> None:
    _write(_account_file(), {
        "id": user["id"], "email": user.get("email", ""), "name": user.get("name", ""),
        "avatar_url": user.get("avatar_url", ""), "provider": user.get("provider", ""),
        "username": username, "refresh_token": _protect(refresh_token),
        "signed_in_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    })
    links = _read(_links_file(), {})
    links[user["id"]] = username
    _write(_links_file(), links)


def sign_out() -> None:
    """Forget the session on this PC (the local data folder stays)."""
    acc = _read(_account_file(), None)
    try:
        os.remove(_account_file())
    except OSError:
        pass
    token = ""
    try:
        token = _unprotect((acc or {}).get("refresh_token", ""))
    except Exception:
        pass
    if token:
        # best effort: end it on the server too
        def _revoke():
            try:
                r = requests.post(f"{SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
                                  json={"refresh_token": token}, headers={"apikey": SUPABASE_ANON_KEY}, timeout=8)
                if r.ok:
                    requests.post(f"{SUPABASE_URL}/auth/v1/logout?scope=local",
                                  headers={"apikey": SUPABASE_ANON_KEY,
                                           "Authorization": f"Bearer {r.json()['access_token']}"}, timeout=8)
            except Exception:
                pass
        threading.Thread(target=_revoke, daemon=True).start()


# ── staying signed in ───────────────────────────────────────────────────────
def refresh() -> str:
    """Renew the saved session. Returns "ok", "offline" (keep the user signed in
    and try again next launch) or "signed_out" (the session was revoked)."""
    acc = _read(_account_file(), None)
    if not acc:
        return "signed_out"
    try:
        token = _unprotect(acc.get("refresh_token", ""))
    except Exception:
        token = ""
    if not token:
        sign_out()
        return "signed_out"
    try:
        r = requests.post(f"{SUPABASE_URL}/auth/v1/token?grant_type=refresh_token",
                          json={"refresh_token": token}, headers={"apikey": SUPABASE_ANON_KEY}, timeout=_TIMEOUT)
    except requests.RequestException:
        return "offline"
    if r.status_code >= 500:
        return "offline"
    if not r.ok:
        log.info("Saved session no longer valid (%s) — sign-in needed.", r.status_code)
        try:
            os.remove(_account_file())
        except OSError:
            pass
        return "signed_out"
    data = r.json()
    acc["refresh_token"] = _protect(data.get("refresh_token") or token)
    _write(_account_file(), acc)
    _access.update(token=data.get("access_token", ""), until=time.time() + int(data.get("expires_in") or 3600) - 120)
    return "ok"


_access = {"token": "", "until": 0.0}
_access_lock = threading.Lock()


def access_token() -> str:
    """A current access token for the signed-in account ("" when signed out or
    offline), for calls to the CantoWork cloud as this user."""
    with _access_lock:
        if _access["token"] and time.time() < _access["until"]:
            return _access["token"]
        return _access["token"] if refresh() == "ok" else ""


# ── signing in through the browser ──────────────────────────────────────────
_pending: dict = {}      # state → (verifier, created)


def browser_signin_url() -> str:
    """Start an app-initiated sign-in (PKCE): the website sends the code back
    only together with this state, and redeeming it needs the verifier that
    never leaves this PC."""
    now = time.time()
    for s, (_, t) in list(_pending.items()):
        if now - t > _PENDING_TTL:
            _pending.pop(s, None)
    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    _pending[state] = (verifier, now)
    q = urllib.parse.urlencode({"app": "1", "state": state, "challenge": challenge, "utm_source": "app"})
    return f"{SITE_URL}/signin?{q}"


def parse_link(url: str) -> dict | None:
    """{code, state} from cantowork://auth?code=…&state=…, else None."""
    try:
        u = urllib.parse.urlsplit(url or "")
    except ValueError:
        return None
    if u.scheme.lower() != SCHEME:
        return None
    q = dict(urllib.parse.parse_qsl(u.query))
    code = q.get("code", "")
    if not code or len(code) > 100:
        return None
    return {"code": code, "state": q.get("state") or None}


def redeem(code: str, state: str | None) -> dict:
    """Swap a one-time code for a session. Returns {user, refresh_token,
    solicited} — `solicited` is True when this app started the sign-in."""
    body = {"code": code, "os": "Windows", "app_version": _app_version()}
    solicited = False
    if state:
        entry = _pending.pop(state, None)
        if not entry:
            raise AccountError("This sign-in link has expired. Please try again.")
        body.update(state=state, verifier=entry[0])
        solicited = True
    try:
        r = requests.post(f"{FUNCTION_URL}/redeem", json=body,
                          headers={"apikey": SUPABASE_ANON_KEY}, timeout=_TIMEOUT)
    except requests.RequestException:
        raise AccountError("Couldn't reach CantoWork's servers. Check your internet and try again.")
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not r.ok or not data.get("refresh_token"):
        err = data.get("error", "")
        if err in ("invalid_or_expired", "invalid_code"):
            raise AccountError("That sign-in link was already used or has expired. Press Open CantoWork again.")
        raise AccountError("Sign-in didn't go through. Please try again.")
    return {"user": data["user"], "refresh_token": data["refresh_token"], "solicited": solicited}


def link_options(user: dict) -> dict:
    """{username}: the local data folder this account opens — the one it used
    before on this PC, or a fresh one named after the person."""
    from core.auth import auth_manager
    linked = _read(_links_file(), {}).get(user["id"])
    if linked and os.path.isdir(auth_manager.user_dir(linked)):
        return {"username": linked}
    # someone who used CantoWork without an account keeps their chats and settings
    offline = auth_manager.settings.get("offline_user")
    if offline and os.path.isdir(auth_manager.user_dir(offline)):
        return {"username": offline}
    wanted = (user.get("name") or "").split(" ")[0] or (user.get("email") or "").split("@")[0]
    return {"username": auth_manager.free_username(wanted)}


def complete(signin: dict, username: str) -> dict:
    """Activate the local folder and remember the session."""
    from core.auth import auth_manager
    user = signin["user"]
    if not auth_manager.activate_cloud_user(username, email=user.get("email", ""), name=user.get("name", "")):
        raise AccountError("Couldn't open your CantoWork data on this PC.")
    _save(user, signin["refresh_token"], username)
    auth_manager.forget_skip()
    return load()


def resume() -> dict | None:
    """Open the saved account's folder at launch (after refresh() said ok/offline)."""
    from core.auth import auth_manager
    acc = load()
    if not acc or not acc.get("username"):
        return None
    if not auth_manager.activate_cloud_user(acc["username"], email=acc.get("email", ""), name=acc.get("name", "")):
        return None
    return acc


def _app_version() -> str:
    try:
        from version import __version__
        return __version__
    except Exception:
        return ""


# ── cantowork:// link plumbing ──────────────────────────────────────────────
def register_protocol() -> None:
    """Point cantowork:// at this copy of the app (per user, no admin needed)."""
    if sys.platform != "win32":
        return
    try:
        import winreg
        if getattr(sys, "frozen", False):
            cmd = f'"{sys.executable}" --handoff "%1"'
            icon = f"{sys.executable},0"
        else:
            exe = sys.executable.replace("python.exe", "pythonw.exe")
            if not os.path.isfile(exe):
                exe = sys.executable
            script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "cantowork.py"))
            cmd = f'"{exe}" "{script}" --handoff "%1"'
            icon = exe + ",0"
        root = r"Software\Classes" + "\\" + SCHEME
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:CantoWork")
            winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + r"\DefaultIcon") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, icon)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + r"\shell\open\command") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
    except Exception as e:
        log.warning("Couldn't register cantowork:// links: %s", e)


def link_from_argv(argv: list[str]) -> str | None:
    for a in argv[1:]:
        if a.lower().startswith(SCHEME + "://"):
            return a
    return None


def forward_to_running(url: str) -> bool:
    """Hand a cantowork:// link to an app that is already open. True if it took it."""
    try:
        r = requests.post(f"http://127.0.0.1:{HANDOFF_PORT}/handoff", json={"url": url}, timeout=3)
        return r.ok and r.json().get("ok") is True
    except Exception:
        return False


def forward_show() -> bool:
    """Ask a CantoWork that is already running (for example started hidden at sign-in) to show
    its window. True if it will — then this launch has nothing more to do."""
    try:
        r = requests.post(f"http://127.0.0.1:{HANDOFF_PORT}/show", json={}, timeout=3)
        return r.ok and r.json().get("ok") is True
    except Exception:
        return False


_on_show = None


def start_listener(on_link, on_show=None) -> None:
    """Accept links forwarded by a second launch, and "show yourself" requests (a second launch
    while running in the background). Retries the port for a while (a previous run may still be
    closing after Sign out)."""
    global _on_show
    _on_show = on_show

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            ok = False
            if self.path == "/show" and self.client_address[0] == "127.0.0.1" and _on_show:
                try:
                    ok = bool(_on_show())
                except Exception:
                    ok = False
            elif self.path == "/handoff" and self.client_address[0] == "127.0.0.1":
                try:
                    n = min(int(self.headers.get("content-length") or 0), 4096)
                    url = json.loads(self.rfile.read(n) or b"{}").get("url", "")
                    if parse_link(url):
                        threading.Thread(target=on_link, args=(url,), daemon=True).start()
                        ok = True
                except Exception:
                    pass
            body = json.dumps({"ok": ok}).encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    def run():
        for _ in range(40):
            try:
                srv = ThreadingHTTPServer(("127.0.0.1", HANDOFF_PORT), Handler)
            except OSError:
                time.sleep(0.5)
                continue
            srv.serve_forever()
            return
        log.warning("Sign-in link listener couldn't start (port %s busy).", HANDOFF_PORT)

    threading.Thread(target=run, daemon=True, name="cw-handoff").start()
