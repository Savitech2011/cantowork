import asyncio
import uuid
import socket
import os
import re
import base64
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from pydantic import BaseModel
import uvicorn
from utils.logger import get_logger
from utils.osutil import BACKEND_PORT

log = get_logger(__name__)
import json
import subprocess

app = FastAPI()

# Unique per-process id. The HUD launcher uses it to prove the server it
# reached on :5000 is the backend *it* just started — not a stale CantoWork left
# listening from an earlier run. Talking to a stale one silently breaks the
# face gate, because that process has no logged-in user.
_INSTANCE_ID = uuid.uuid4().hex

# Set when uvicorn cannot bind the port (it calls sys.exit(1) from a task, so
# the failure is otherwise invisible to the launcher thread).
SERVER_BIND_FAILED = False

# Only CantoWork's own pages may use this server. Browsers send an Origin header on cross-site
# requests (and on every WebSocket, which CORS doesn't cover), so a random website open in the
# user's browser can't drive the agent through localhost. The Host check stops DNS-rebinding
# (evil.com re-pointed at 127.0.0.1). Requests with no Origin (the app itself, scripts, plain
# page loads) are fine. Set CANTO_WEB_HOST=0.0.0.0 to opt in to other devices on your network.
import re as _re
_LOCAL_ORIGIN_RE = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "[::1]", "::1", "testserver"}  # testserver: FastAPI TestClient


def _lan_mode() -> bool:
    return os.getenv("CANTO_WEB_HOST", "127.0.0.1") not in ("127.0.0.1", "localhost", "::1")


def _request_allowed(headers: dict) -> tuple[bool, str]:
    if _lan_mode():
        return True, ""
    host = headers.get("host", "")
    hostname = host.rsplit(":", 1)[0] if not host.endswith("]") else host
    if host and hostname.lower() not in _LOCAL_HOSTS:
        return False, "host"
    origin = headers.get("origin")
    if origin is not None and not _re.match(_LOCAL_ORIGIN_RE, origin):
        return False, "origin"
    return True, ""


class _LocalOnlyGuard:
    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
            ok, why = _request_allowed(hdrs)
            if not ok:
                log.warning("Blocked a %s request from %s %s", scope["type"], why,
                            hdrs.get("origin") or hdrs.get("host"))
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                    return
                await send({"type": "http.response.start", "status": 403,
                            "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body",
                            "body": b'{"error":"CantoWork only accepts requests from its own app."}'})
                return
        await self.inner(scope, receive, send)


app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=_LOCAL_ORIGIN_RE,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(_LocalOnlyGuard)   # added last = runs first

# Global reference to the orchestrator
_orchestrator = None

def set_orchestrator(orchestrator):
    global _orchestrator
    _orchestrator = orchestrator
    try:      # the model the user picked last time (core/ui_state.py)
        from core import ui_state
        if hasattr(orchestrator, "brain") and (m := ui_state.restore_model(orchestrator.brain)):
            print(f"[CantoWork WEB] Chat model restored: {m}")
    except Exception as e:
        print(f"[CantoWork WEB] model restore skipped: {e}")
    # Business Builder (Canto, the autonomous employee): skills + resume shifts
    try:
        from core.biz import manager as biz_manager
        biz_manager.attach(orchestrator)
    except Exception as e:
        print(f"[CantoWork WEB] Business Builder attach failed: {e}")
    # Agent collaboration: teams of agents that share this orchestrator's skills
    try:
        from core.agent_collab import manager as collab_manager
        collab_manager.attach(orchestrator)
    except Exception as e:
        print(f"[CantoWork WEB] Agent collaboration attach failed: {e}")
    # CantoCode: the coding agent uses CantoWork skills and the brain's models
    try:
        from core.cantocode.harness import cantocode as _cantocode
        _cantocode.attach(orchestrator)
    except Exception as e:
        print(f"[CantoWork WEB] CantoCode attach failed: {e}")
    # Plugins library: refreshes the agent's tools when apps are connected
    try:
        from core.plugins import plugin_manager
        plugin_manager.attach(orchestrator)
    except Exception as e:
        print(f"[CantoWork WEB] Plugins attach failed: {e}")

# ─────────────────────────────────────────────
# CantoWork Cast System – Session Manager
# ─────────────────────────────────────────────
class CastSessionManager:
    """Manages cast sessions between the CantoWork dashboard and remote display devices."""
    def __init__(self):
        self.sessions = {}  # session_id -> { host_ws, display_ws_list, messages, status }

    def create_session(self):
        session_id = str(uuid.uuid4())[:8]
        self.sessions[session_id] = {
            "host": None,
            "displays": [],
            "messages": [],
            "status": "waiting",
        }
        return session_id

    def get_session(self, session_id):
        return self.sessions.get(session_id)

    def remove_session(self, session_id):
        self.sessions.pop(session_id, None)

    async def broadcast_to_displays(self, session_id, data):
        session = self.sessions.get(session_id)
        if not session:
            return
        dead = []
        for ws in session["displays"]:
            try:
                await ws.send_text(json.dumps(data))
            except Exception:
                dead.append(ws)
        for ws in dead:
            session["displays"].remove(ws)

    async def send_to_host(self, session_id, data):
        session = self.sessions.get(session_id)
        if session and session["host"]:
            try:
                await session["host"].send_text(json.dumps(data))
            except Exception:
                session["host"] = None

cast_manager = CastSessionManager()

def _get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"

class LoginRequest(BaseModel):
    username: str
    password: str

@app.post("/api/auth/login")
async def login(request: LoginRequest):
    # Mock authentication, in reality check env or db
    if request.username and request.password:
        return {"success": True, "message": "Authentication successful. Data migrated to web session."}
    return {"success": False, "message": "Invalid credentials"}

def _video_dirs() -> list[str]:
    """Where finished videos live: the hidden media cache first, then the old
    project Videos/ folder so videos rendered before the move still play."""
    from utils.paths import get_base_dir, get_media_dir
    return [get_media_dir("generated_videos"),
            os.path.abspath(os.path.join(get_base_dir(), "Videos"))]


@app.get("/api/videos")
async def list_videos():
    """List rendered videos for the dashboard's Video Vault page."""
    items, seen = [], set()
    for videos_dir in _video_dirs():
        if not os.path.isdir(videos_dir):
            continue
        for name in os.listdir(videos_dir):
            if name in seen or os.path.splitext(name)[1].lower() not in (".mp4", ".webm", ".mov", ".mkv"):
                continue
            path = os.path.join(videos_dir, name)
            try:
                st = os.stat(path)
                items.append({"filename": name, "size": st.st_size, "modified": st.st_mtime})
                seen.add(name)
            except OSError:
                continue
    items.sort(key=lambda v: v["modified"], reverse=True)
    return {"videos": items}


_exporting: set[str] = set()


@app.post("/api/videos/{filename}/export")
async def export_video_for_editor(filename: str):
    """'Open in editor' on a video card: export the video as a DaVinci Resolve /
    Final Cut / Premiere project (utils/editor_export.py) and open the folder.
    Progress drives the top bar; the reply comes when the folder is ready."""
    safe_name = os.path.basename(filename)
    file_path = next((p for p in (os.path.join(d, safe_name) for d in _video_dirs())
                      if os.path.isfile(p)), None)
    if not file_path:
        return JSONResponse({"error": "Video not found"}, status_code=404)
    if safe_name in _exporting:
        return JSONResponse({"error": "This video is already being exported"}, status_code=409)
    from utils import editor_export
    from utils.hyperframes_helper import hyperframes_helper
    target = editor_export.find_composition(safe_name, hyperframes_helper.compositions_path) or file_path
    steps = [0.0]

    async def progress(text: str):
        m = re.search(r"(\d{1,3})%", text)
        pct = float(m.group(1)) * 0.9 if m else min(90.0, steps[0] + 3)
        steps[0] = max(steps[0], pct)
        await broadcast_video_progress(steps[0], text, "export")

    _exporting.add(safe_name)
    try:
        r = await editor_export.export(video=target, progress=progress)
    except Exception as e:
        log.exception("editor export failed")
        await broadcast_video_progress(100, "Export failed", "export")
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        _exporting.discard(safe_name)
    await broadcast_video_progress(100, "Ready", "export")
    try:
        from utils.osutil import reveal_path
        reveal_path(r["folder"])
    except Exception:
        pass
    return {"ok": True, "folder": r["folder"], "name": r["name"], "notes": r["notes"],
            "graphics_layer": r["graphics_layer"]}


@app.get("/api/videos/{filename}")
async def serve_video(filename: str, request: Request):
    """Serve generated videos from the media library so the HUD can play
    them inline. Supports HTTP range requests for seeking."""
    # Prevent path traversal — only bare filenames inside the library are allowed
    safe_name = os.path.basename(filename)
    file_path = next((p for p in (os.path.join(d, safe_name) for d in _video_dirs())
                      if os.path.isfile(p)), None)
    if not file_path:
        return JSONResponse({"error": "Video not found"}, status_code=404)

    file_size = os.path.getsize(file_path)
    range_header = request.headers.get("range")
    content_type = "video/mp4"

    if range_header:
        try:
            range_val = range_header.replace("bytes=", "").split("-")
            start = int(range_val[0]) if range_val[0] else 0
            end = int(range_val[1]) if len(range_val) > 1 and range_val[1] else file_size - 1
            end = min(end, file_size - 1)
            with open(file_path, "rb") as f:
                f.seek(start)
                chunk = f.read(end - start + 1)
            return Response(
                content=chunk,
                status_code=206,
                media_type=content_type,
                headers={
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(len(chunk)),
                },
            )
        except Exception:
            pass

    with open(file_path, "rb") as f:
        data = f.read()
    return Response(content=data, media_type=content_type,
                    headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)})


# ─────────────────────────────────────────────
# Connectors — bridges between CantoWork and the outside world.
# The manager (core/connectors.py) owns the state; this is just transport.
# ─────────────────────────────────────────────

def _connector_manager():
    return getattr(_orchestrator, "connectors", None) if _orchestrator else None


class PermissionPrefs(BaseModel):
    full_access: bool | None = None
    smart_approvals: bool | None = None


@app.get("/api/permissions")
async def get_permissions():
    from core import permissions
    return {"full_access": permissions.full_access(), "smart_approvals": permissions.smart_approvals()}


@app.post("/api/permissions")
async def set_permissions(body: PermissionPrefs):
    """Settings › General › Full access / Let Canto decide low-risk actions (core/permissions.py)."""
    from core import permissions
    if body.full_access is not None:
        permissions.set_full_access(body.full_access)
    if body.smart_approvals is not None:
        permissions.set_smart_approvals(body.smart_approvals)
    return {"full_access": permissions.full_access(), "smart_approvals": permissions.smart_approvals()}


@app.get("/api/connectors")
async def list_connectors():
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "error": "The CantoWork core is not running.", "connectors": []}
    return {"success": True, "connectors": mgr.snapshot()}


class ConnectorAction(BaseModel):
    token: str | None = None
    token2: str | None = None


@app.post("/api/connectors/{cid}/connect")
async def connector_connect(cid: str, body: ConnectorAction | None = None):
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    if body and body.token is not None and body.token.strip():
        mgr.set_token(cid, body.token)
    if body and body.token2 is not None and body.token2.strip():
        mgr.set_token2(cid, body.token2)
    result = await mgr.connect(cid)
    result["connectors"] = mgr.snapshot()
    return result


@app.post("/api/connectors/{cid}/disconnect")
async def connector_disconnect(cid: str):
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    result = await mgr.disconnect(cid)
    result["connectors"] = mgr.snapshot()
    return result


@app.post("/api/connectors/{cid}/reset")
async def connector_reset(cid: str):
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    result = await mgr.reset(cid)
    result["connectors"] = mgr.snapshot()
    return result


@app.post("/api/connectors/{cid}/token")
async def connector_set_token(cid: str, body: ConnectorAction):
    """Save a bot token without connecting yet."""
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    saved = 0
    if body.token is not None and body.token.strip():
        mgr.set_token(cid, body.token)
        saved += 1
    if body.token2 is not None and body.token2.strip():
        mgr.set_token2(cid, body.token2)
        saved += 1
    return {"success": True, "message": "Tokens saved." if saved > 1 else "Token saved.",
            "connectors": mgr.snapshot()}


@app.get("/api/connectors/slack/manifest")
async def slack_manifest():
    """The app manifest the user pastes into api.slack.com/apps → From a manifest."""
    from integrations.slack_bot import MANIFEST
    return {"success": True, "manifest": MANIFEST}


class SlackCardsBody(BaseModel):
    on: bool


@app.post("/api/connectors/slack/cards")
async def slack_cards(body: SlackCardsBody):
    """Allow / Deny buttons in Slack for the person who started the task, or app-only."""
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    mgr.set("slack", "cards", bool(body.on))
    return {"success": True, "message": "Cards will show in Slack with buttons." if body.on
            else "Cards will only show in the CantoWork app.", "connectors": mgr.snapshot()}


class SenderAction(BaseModel):
    op: str                 # allow | remove
    id: str
    label: str | None = None


@app.post("/api/connectors/{cid}/senders")
async def connector_senders(cid: str, body: SenderAction):
    """Allow someone to use a bot, or take them off the list."""
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "message": "The CantoWork core is not running."}
    if body.op == "allow":
        mgr.allow_sender(cid, body.id, body.label or "")
        msg = "Allowed. They can use CantoWork through this bot now."
    else:
        mgr.forget_sender(cid, body.id)
        msg = "Removed."
    return {"success": True, "message": msg, "connectors": mgr.snapshot()}


@app.get("/api/connectors/whatsapp/qr")
async def whatsapp_qr():
    """Current WhatsApp pairing QR as a data URI (empty when not pairing)."""
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "qr": ""}
    entry = next((c for c in mgr.snapshot() if c["id"] == "whatsapp"), None)
    if not entry:
        return {"success": False, "qr": ""}
    return {
        "success": True,
        "qr": entry["qr"],
        "state": entry["state"],
        "detail": entry["detail"],
        "error": entry["error"],
        "expires": entry["qr_expires"],
    }


# HUD clients watching connector state live
_connector_clients: set = set()


async def broadcast_connectors(data: dict):
    """Push a connector state update to every open Connectors panel."""
    dead = []
    payload = json.dumps(data)
    for ws in list(_connector_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _connector_clients.discard(ws)


@app.websocket("/ws/connectors")
async def websocket_connectors(websocket: WebSocket):
    await websocket.accept()
    _connector_clients.add(websocket)
    try:
        mgr = _connector_manager()
        await websocket.send_text(json.dumps({
            "type": "connectors",
            "connectors": mgr.snapshot() if mgr else [],
        }))
        while True:
            # The panel only listens; a receive keeps the socket honest.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _connector_clients.discard(websocket)


@app.get("/api/connections")
async def get_connections():
    """Legacy shape kept for the React dashboard's older Connectors page."""
    mgr = _connector_manager()
    if not mgr:
        return {"success": False, "connections": []}
    return {
        "success": True,
        "connections": [
            {"name": c["name"], "status": "Connected" if c["state"] == "connected" else "Disconnected"}
            for c in mgr.snapshot()
        ],
    }

# ─────────────────────────────────────────────
# Connected chat/HUD clients — lets the backend push events
# (voice transcripts, speaking state, open-window requests)
# ─────────────────────────────────────────────
_chat_clients: set = set()
_app_clients: set = set()      # the desktop app windows (app.html) among them


async def broadcast_app(data: dict):
    """Push an event to the desktop app windows only (live agent activity)."""
    payload = json.dumps(data)
    for ws in list(_app_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            _app_clients.discard(ws)
            _chat_clients.discard(ws)


async def _safe_send(ws, data: dict) -> bool:
    try:
        await ws.send_text(json.dumps(data))
        return True
    except Exception:
        return False


async def broadcast_chat(data: dict):
    """Push a JSON event to every connected /ws/chat client (HUD windows)."""
    dead = []
    payload = json.dumps(data)
    for ws in list(_chat_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _chat_clients.discard(ws)


# ── Permission gate: CantoWork asks the app before sensitive actions ──
_pending_confirms: dict = {}

async def request_confirmation(text: str, timeout: float = 45.0) -> bool:
    """Ask the user (via HUD) to approve a sensitive action. Blocks until
    a confirm_response arrives on /ws/chat or the timeout elapses."""
    import uuid as _uuid
    cid = str(_uuid.uuid4())[:8]
    loop = asyncio.get_event_loop()
    fut = loop.create_future()
    _pending_confirms[cid] = fut
    await broadcast_chat({"type": "confirm", "id": cid, "content": text})
    try:
        return await asyncio.wait_for(fut, timeout=timeout)
    except asyncio.TimeoutError:
        return False
    finally:
        _pending_confirms.pop(cid, None)

def resolve_confirmation(cid: str, approved: bool):
    fut = _pending_confirms.get(cid)
    if fut and not fut.done():
        fut.set_result(approved)


# ── Choice gate: CantoWork asks the app to pick between options (e.g. which
#    video engine to use). Falls back to `default` when no HUD is connected
#    or the user doesn't answer in time. ──
_pending_choices: dict = {}

def has_hud_clients() -> bool:
    """True if at least one HUD window is connected to /ws/chat."""
    return len(_chat_clients) > 0

async def request_choice(text: str, options: list, default: str,
                         timeout: float = 60.0, extra: dict | None = None) -> str:
    """Show a popup in the HUD with buttons for each option.
    `options` is a list of {"value": ..., "label": ..., "desc": ...} dicts.
    Returns the chosen value, or `default` on timeout / no HUD connected."""
    if not _chat_clients:
        return default
    import uuid as _uuid
    cid = str(_uuid.uuid4())[:8]
    loop = asyncio.get_event_loop()
    fut = loop.create_future()
    _pending_choices[cid] = fut
    await broadcast_chat({"type": "choice", "id": cid, "content": text,
                          "options": options, "timeout": timeout, **(extra or {})})
    try:
        return await asyncio.wait_for(fut, timeout=timeout)
    except asyncio.TimeoutError:
        await broadcast_chat({"type": "choice_close", "id": cid})
        return default
    finally:
        _pending_choices.pop(cid, None)

def resolve_choice(cid: str, value: str):
    fut = _pending_choices.get(cid)
    if fut and not fut.done():
        fut.set_result(value)


# ── Video pipeline events: progress bar + finished-video previews ──

async def broadcast_video_progress(percent: float, label: str = "", engine: str = ""):
    """Drive the HUD's top progress bar during video generation."""
    await broadcast_chat({
        "type": "video_progress",
        "percent": round(max(0.0, min(100.0, float(percent))), 1),
        "label": label,
        "engine": engine,
    })

async def broadcast_video_ready(filename: str, video_path: str = "", title: str = ""):
    """Push a clickable inline video preview card into the HUD chat."""
    await broadcast_chat({
        "type": "video_ready",
        "url": f"/api/videos/{filename}",
        "filename": filename,
        "path": video_path,
        "title": title or filename,
    })


class WebUIAdapter:
    """What the orchestrator talks to during a turn from /ws/chat.

    With a `turn` (the desktop app), progress goes into the server-side
    activity record (core/activity.py) and out to every app window, so the
    work keeps showing even if the page that asked switches away or reloads.
    Legacy clients (old HUD, pet) still get the plain "think" lines."""

    def __init__(self, websocket: WebSocket, turn=None, legacy: bool = True):
        self.websocket = websocket
        self.turn = turn
        self.legacy = legacy

    def _send(self, data: dict):
        asyncio.create_task(_safe_send(self.websocket, data))

    def show_thinking(self):
        if self.legacy:
            self._send({"type": "status", "content": "PROCESSING..."})
            self._send({"type": "think", "content": "» Thinking...\n"})

    def add_thinking_step(self, step_text: str, is_delta: bool = False, overwrite_last: bool = False):
        if self.turn is not None:
            from core.activity import _PLUMBING
            if is_delta and not _PLUMBING.match(str(step_text).strip()):
                self.turn.delta(str(step_text))
            else:
                self.turn.status_line(str(step_text))
        if self.legacy:
            self._send({"type": "think", "content": f" » {step_text}\n", "delta": bool(is_delta)})

    def show_skill_execution(self, tool_name, tool_args):
        pass

    def tool_start(self, tool_name, tool_args):
        if self.turn is not None:
            self.turn.tool_start(tool_name, tool_args or {})

    def tool_end(self, tool_name, tool_args, result):
        if self.turn is not None:
            self.turn.tool_end(tool_name, tool_args or {}, result)

    def display_screenshots(self, screenshots: list):
        if self.turn is not None:
            # The app shows pictures as file cards on the reply (preview,
            # save, Drive) — never as loose base64 messages after it.
            for s in screenshots:
                if s.get("path"):
                    self.turn.pin_file(s["path"])
            return
        for s in screenshots:
            if "image_base64" in s:
                ev = {"type": "image", "content": s["image_base64"]}
                if self.turn is not None:
                    ev["chat_id"] = self.turn.chat_id
                    asyncio.create_task(broadcast_app(ev))
                else:
                    self._send(ev)

    def set_status(self, text: str, color: str = ""):
        if self.legacy:
            self._send({"type": "status", "content": text})

# Which saved chat the brain's conversation context currently belongs to.
# The brain holds one context, so switching chats replays the target chat.
_brain_chat_id = None
# The brain runs one turn at a time, whichever window asked for it.
from core.turn_gate import gate as _turn_lock   # shared with automations + commitments
_chat_tasks: dict = {}      # chat_id -> every running AND queued turn task, for Stop


def track_turn(chat_id, task):
    """Register a turn task (running or still waiting for the lock) so Stop finds it."""
    if not chat_id or task is None:
        return
    _chat_tasks.setdefault(chat_id, set()).add(task)

    def _drop(t, c=chat_id):
        s = _chat_tasks.get(c)
        if s is not None:
            s.discard(t)
            if not s:
                _chat_tasks.pop(c, None)
    task.add_done_callback(_drop)


def stop_chat(chat_id) -> int:
    """Stop cancels the running turn AND everything queued behind it — otherwise
    the next queued message (e.g. a burst of connector messages) starts the
    moment the current one stops, and Stop looks like it did nothing."""
    n = 0
    for t in list(_chat_tasks.get(chat_id or "", ())):
        if not t.done():
            t.cancel()
            n += 1
    return n


def _use_chat_context(chat_id):
    """Point the brain at `chat_id` (replaying its history) if it isn't already."""
    global _brain_chat_id
    if not _orchestrator or chat_id == _brain_chat_id:
        return
    from core import chat_store
    try:
        if chat_id:
            chat_store.restore_into_brain(chat_id, _orchestrator.brain)
        else:
            _orchestrator.brain.reset_conversation()
    except Exception as e:
        print(f"[CantoWork WEB] chat context switch failed: {e}")
    _brain_chat_id = chat_id


def forget_chat_context(chat_id):
    """Make the next turn in `chat_id` replay its history again (e.g. after an
    imported chat's handoff brief was built)."""
    global _brain_chat_id
    if chat_id == _brain_chat_id:
        _brain_chat_id = None
    try:
        from core import sessions
        sessions.forget(chat_id)
    except Exception:
        pass


async def _ensure_import_brief(chat_id):
    """An imported chat gets its handoff brief before its first turn here, so
    the agent knows where the other app left off. Never blocks a turn for long."""
    try:
        from core.importers import handoff
        if not chat_id or not handoff.needs_brief(chat_id):
            return
        await asyncio.wait_for(handoff.build(chat_id), timeout=90)
        forget_chat_context(chat_id)
    except Exception as e:
        print(f"[CantoWork WEB] handoff brief skipped: {e}")


def _pet_screen_note() -> str:
    """A line for messages typed into the desktop pet: which app / web page is open behind it,
    so "this website" is never answered with "which website?"."""
    import sys as _sys
    if _sys.platform != "win32":
        return ""
    from core.companion import screen as _scr
    fg = _scr.foreground()
    if not fg.get("title"):
        return ""
    url = _scr.browser_url(fg["hwnd"]) if _scr.is_browser(fg.get("process", "")) else ""
    return ("\n\n(Sent from the desktop pet. Open on the user's screen behind the pet: "
            f"{fg.get('process') or 'an app'} — \"{fg['title'][:120]}\""
            + (f", web address {url[:300]}" if url else "")
            + ". \"This website / page / app\" means that; don't ask which one or for a URL.)")


@app.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    await websocket.accept()
    # The desktop app (app.html) renders its own empty state, so it skips
    # the connection banner the legacy HUD shows.
    if websocket.query_params.get("client") != "app":
        if not _orchestrator:
            await websocket.send_text(json.dumps({"type": "reply", "content": "Orchestrator not attached. Running in standalone mode."}))
        else:
            await websocket.send_text(json.dumps({"type": "reply", "content": "Web connection established. Awaiting your command."}))

    client_kind = websocket.query_params.get("client") or "hud"
    is_app = client_kind == "app"
    _chat_clients.add(websocket)
    if is_app:
        _app_clients.add(websocket)
    # Agent turns run as background tasks (one at a time) so this loop keeps
    # reading — popups raised mid-turn (permission gate, engine choice, the
    # agent-collaboration offer) can only be answered if it does. They are
    # NOT tied to this socket: if the window navigates away (e.g. to
    # CantoCode) the turn keeps going and any app window can pick it up.
    turns: set = set()

    from_pet = client_kind == "pet"

    async def run_turn(msg: dict):
        from core import chat_store, activity
        chat_id = msg.get("chat_id") or None
        emit = broadcast_app
        if from_pet:
            # the pet shows the turn's cards (approve / connect / questions) and
            # speaks the streamed reply itself, even with no app window open
            async def emit(ev, _ws=websocket):
                await broadcast_app(ev)
                await _safe_send(_ws, ev)
        # Each chat has its own session (core/sessions.py): chats run side by side,
        # one turn at a time per chat. Chat-less turns (legacy HUD) keep the global gate.
        from core import sessions
        sess = sessions.for_chat(chat_id) if chat_id else None
        brain_of = (lambda: sess.brain) if sess is not None else (lambda: _orchestrator.brain)
        # Mid-turn steering: a message for a chat whose task is running is read
        # by that task at its next step instead of waiting for it to end.
        steered = None
        from core import persistent as _persistent
        p_live = bool(chat_id and _persistent.active(chat_id))
        if (sess is not None and sess.running() and sessions.steering_enabled() and not msg.get("voice")
                and (p_live or (not msg.get("attachments") and not msg.get("quote") and msg.get("mode") != "creator"))):
            # a Persistent turn holds the chat for hours: everything sent there steers it
            text = str(msg.get("content") or "")
            if p_live and msg.get("quote"):
                text = f'About this part of your earlier reply:\n"""\n{str(msg.get("quote"))[:1200]}\n"""\n\n{text}'
            if p_live and msg.get("attachments"):
                from core import attachments as _att
                paths = [p for p in (_att.find(str(a.get("id", ""))) for a in msg.get("attachments") or []
                                     if isinstance(a, dict)) if p]
                if paths:
                    text += "\n\n(Files attached to this message: " + "; ".join(paths[:12]) + ")"
            steered = sessions.steer(sess, text)
            chat_store.append(chat_id, "user", msg["content"], meta={"steered": True, **({"pet": True} if from_pet else {})})
            await broadcast_app({"type": "steer_queued", "chat_id": chat_id, "id": steered["id"]})
        async with (sess.lock if sess is not None else _turn_lock):
            if steered is not None:
                if steered["consumed"]:
                    return            # the running task read it and answered in its reply
                steered["consumed"] = True     # it ended first: run this message as its own turn
                if steered in sess.inbox:
                    sess.inbox.remove(steered)
            turn = activity.Turn(chat_id, emit) if chat_id else None
            ui_adapter = WebUIAdapter(websocket, turn, legacy=not is_app)
            if turn is not None:
                turn.__enter__()
            from core.engine import resilience as _res
            _res.keep_awake(f"cw:{chat_id}", True)      # long tasks: don't let the PC sleep mid-task
            try:
                quote = str(msg.get("quote") or "").strip()[:1200]
                atts = [a for a in (msg.get("attachments") or []) if isinstance(a, dict)][:12]
                if atts:
                    from core import attachments as _att
                    for a in atts:
                        a["path"] = _att.find(str(a.get("id", ""))) or ""
                    atts = [a for a in atts if a["path"]]
                if chat_id:
                    await _ensure_import_brief(chat_id)
                    if sess is not None:
                        sess.ensure_loaded()
                    else:
                        _use_chat_context(chat_id)
                    meta = {"pet": True} if from_pet else {}
                    if msg.get("voice"):
                        meta["voice"] = True
                    if atts:
                        meta["attachments"] = [{k: a.get(k) for k in ("id", "name", "kind", "mime", "size", "url")} for a in atts]
                    if quote:
                        meta["quote"] = quote
                    if steered is None:      # a steered message was saved when it arrived
                        chat_store.append(chat_id, "user", msg["content"], meta=meta or None)
                    if from_pet:
                        await broadcast_chat({"type": "chats_changed", "chat_id": chat_id})
                if _orchestrator:
                    from core.brain import EFFORT_LEVELS, DEFAULT_EFFORT
                    eff = str(msg.get("effort") or "")
                    brain_of().effort = eff if eff in EFFORT_LEVELS else DEFAULT_EFFORT
                    # Persistent mode options picked in the composer (time limit, cost cap)
                    popts = msg.get("persistent")
                    brain_of().persistent_opts = popts if isinstance(popts, dict) else {}
                    try:
                        brain_of().set_creator_mode(msg.get("mode") == "creator")
                    except Exception as e:
                        log.debug("creator mode switch failed: %s", e)
                    is_screen_share = msg.get("is_screen_share", False)
                    content = msg["content"]
                    if quote:   # "Reply" on a highlighted part of an answer
                        content = f'About this part of your earlier reply:\n"""\n{quote}\n"""\n\n{content}'
                    if from_pet:   # the pet sits on the desktop: say what's open behind it
                        try:
                            content += await asyncio.to_thread(_pet_screen_note)
                        except Exception as e:
                            log.debug("pet screen note failed: %s", e)
                    response = await (sess.process if sess is not None else _orchestrator._process_message)(
                        content, ui=ui_adapter, is_screen_share=is_screen_share,
                        attachments=atts, voice=bool(msg.get("voice")),
                        # interactive answers: only the app's own chat (not voice, the pet or the old HUD)
                        interactive=bool(is_app and not from_pet and not msg.get("voice") and msg.get("ui", True)))
                    if response:
                        record = turn.record() if turn is not None else None
                        meta = {"pet": True} if from_pet else {}
                        if record and record["steps"]:
                            meta["activity"] = record
                        if turn is not None:
                            files = turn.deliverables(response)
                            if files:
                                meta["files"] = files
                        if msg.get("voice"):
                            meta["voice"] = True
                        if chat_id:
                            chat_store.append(chat_id, "assistant", response, meta=meta or None)
                        reply = {"type": "reply", "content": response, "chat_id": chat_id,
                                 **({"turn_id": turn.id} if turn is not None else {}),
                                 **({"activity": record} if record else {}),
                                 **({"files": meta["files"]} if meta.get("files") else {})}
                        if chat_id:
                            await broadcast_app(reply)
                        if not is_app:
                            await _safe_send(websocket, reply)
                        if from_pet:
                            from core.pet import pet as _pet
                            _pet.touch_chat()
                            await broadcast_chat({"type": "chats_changed", "chat_id": chat_id})
                        else:
                            from core import desktop_notify
                            from core.canto_ui import to_text as _ui_text
                            desktop_notify.turn_finished(chat_id or "", _ui_text(response))
                            try:      # finished while the user was away: tell their phone (core/phone_relay.py)
                                from core import phone_relay
                                phone_relay.turn_finished(chat_id or "", _ui_text(response),
                                                          getattr(turn, "started", None))
                            except Exception:
                                pass
                            # the app and the pet card speak their own voice replies (short, and quiet after a
                            # stop); the backend reading the whole reply read out the task's step log too
                            if not ((is_app or from_pet) and msg.get("voice")):
                                await _orchestrator.voice.speak(_ui_text(response))
                    elif from_pet:
                        await _safe_send(websocket, {"type": "error", "content": "The request finished without a reply. You can try again.", "chat_id": chat_id})
                elif chat_id:
                    note = "The CantoWork core isn't attached, so I can't answer yet."
                    chat_store.append(chat_id, "assistant", note)
                    await broadcast_app({"type": "reply", "content": note, "chat_id": chat_id})
            except asyncio.CancelledError:
                # Stop pressed: keep what was done so far in the chat
                note = "Stopped."
                record = turn.record() if turn is not None else None
                if turn is not None:
                    turn.close()        # late card/step updates must not reopen the turn on screen
                if chat_id:
                    chat_store.append(chat_id, "assistant", note,
                                      meta={"activity": record, "stopped": True} if record and record["steps"] else {"stopped": True})
                    await broadcast_app({"type": "reply", "content": note, "chat_id": chat_id,
                                         **({"turn_id": turn.id} if turn is not None else {}),
                                         **({"activity": record} if record else {})})
                    from core import desktop_notify     # a pending "question" toast no longer applies
                    desktop_notify.clear(chat_id)
            except Exception as e:
                print(f"[CantoWork WEB] chat turn failed: {e}")
                # The chat used to just stop here (half a draft on screen, no
                # reply). Say what happened and keep the task resumable.
                if chat_id:
                    try:
                        from core import task_journal
                        task_journal.finish(chat_id, "interrupted", f"Stopped by an error: {str(e)[:300]}")
                    except Exception:
                        pass
                    note = (f"Something went wrong and the task stopped ({str(e)[:200] or 'unexpected error'}). "
                            "Your request and the progress so far are saved — send **continue** to pick it up.")
                    record = turn.record() if turn is not None else None
                    try:
                        chat_store.append(chat_id, "assistant", note,
                                          meta={"activity": record, "error": True} if record and record["steps"]
                                          else {"error": True})
                        await broadcast_app({"type": "reply", "content": note, "chat_id": chat_id,
                                             **({"activity": record} if record else {})})
                    except Exception:
                        pass
                if not from_pet:
                    from core import desktop_notify
                    desktop_notify.turn_finished(chat_id or "", error=str(e) or "The task stopped unexpectedly.")
                    try:
                        from core import phone_relay
                        phone_relay.turn_finished(chat_id or "", "", getattr(turn, "started", None),
                                                  error=str(e) or "The task stopped unexpectedly.")
                    except Exception:
                        pass
                if from_pet:
                    await _safe_send(websocket, {"type": "error", "content": "Couldn't complete that request. Check CantoWork and try again.", "chat_id": chat_id})
            finally:
                _res.keep_awake(f"cw:{chat_id}", False)
                if turn is not None:
                    turn.__exit__(None, None, None)
                    await broadcast_app({"type": "turn", "op": "end", "chat_id": chat_id, "id": turn.id})

    async def start_collab(msg: dict):
        from core import chat_store
        from core.agent_collab import manager as collab_manager
        chat_id = msg.get("chat_id") or None
        goal = str(msg.get("content") or "").strip()
        if not goal:
            return
        if chat_id:
            from core import sessions
            sess = sessions.for_chat(chat_id)
            if sess is not None:
                sess.ensure_loaded()
            else:
                _use_chat_context(chat_id)
            chat_store.append(chat_id, "user", goal, meta={"collab": True})
            if _orchestrator:
                (sess.brain if sess is not None else _orchestrator.brain).conversation_history.append(
                    {"role": "user", "content": goal})
        try:
            size = int(msg.get("size") or 0) or None
        except (TypeError, ValueError):
            size = None
        try:
            collab_manager.start(goal, chat_id, size)
        except Exception as e:
            note = f"I couldn't start the agent team: {e}"
            if chat_id:
                chat_store.append(chat_id, "assistant", note)
            await websocket.send_text(json.dumps({"type": "reply", "content": note, "chat_id": chat_id}))

    def spawn(coro):
        t = asyncio.create_task(coro)
        turns.add(t)
        t.add_done_callback(turns.discard)

    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            mtype = msg.get("type")
            if mtype == "confirm_response":
                resolve_confirmation(msg.get("id", ""), bool(msg.get("approved")))
                continue
            if mtype == "choice_response":
                resolve_choice(msg.get("id", ""), str(msg.get("value", "")))
                continue
            if mtype == "activate_chat":
                # never swap the brain's context under a running turn; the
                # next turn switches to its own chat anyway
                if not _turn_lock.locked():
                    _use_chat_context(msg.get("chat_id") or None)
                continue
            if mtype == "sync":
                # a window (re)connected: hand it every turn still in progress
                from core import activity
                await _safe_send(websocket, {"type": "turns", "turns": activity.live_turns()})
                continue
            if mtype == "step_response":
                # the user answered a card in the chat (connect an app / approve)
                from core import activity
                cid, sid = str(msg.get("chat_id") or ""), str(msg.get("step_id") or "")
                if not activity.resolve(cid, sid, msg.get("value")):
                    from core import approvals       # a parked card, answered after its turn ended
                    approvals.answer(cid, sid, msg.get("value"))
                continue
            if mtype == "user":
                task = asyncio.create_task(run_turn(msg))
                turns.add(task)
                task.add_done_callback(turns.discard)
                cid = msg.get("chat_id")
                track_turn(cid, task)
                continue
            if mtype == "persistent_stop":
                # "Put to sleep": the Persistent turn wraps up gracefully (core/persistent.py)
                from core import persistent as _persistent
                if not _persistent.request_stop(msg.get("chat_id") or ""):
                    stop_chat(msg.get("chat_id") or "")
                continue
            if mtype == "stop":
                # Stop the chat's running turn and anything queued behind it
                # (also ends a wait for models or for an answer)
                stop_chat(msg.get("chat_id") or "")
                continue
            if mtype == "notify_pref":
                from core import desktop_notify
                desktop_notify.set_enabled(bool(msg.get("enabled", True)))
                continue
            if mtype == "notify_windows_settings":
                from core import desktop_notify
                desktop_notify.open_windows_settings()
                continue
            if mtype == "notify_test":
                from core import desktop_notify
                desktop_notify.show("Notifications are on",
                                    "CantoWork will tell you here when it has a question or finishes a task.",
                                    tag="cw-test", force=True)
                continue
            if mtype == "retry_now":
                from core.engine import resilience
                resilience.retry_now(f"cw:{msg.get('chat_id') or ''}")
                continue
            if mtype == "collab_start":
                spawn(start_collab(msg))
                continue
            if mtype == "collab_user":
                from core.agent_collab import manager as collab_manager
                spawn(collab_manager.user_message(str(msg.get("session_id", "")), str(msg.get("content", ""))))
                continue
            if mtype == "collab_stop":
                from core.agent_collab import manager as collab_manager
                spawn(collab_manager.stop(str(msg.get("session_id", ""))))
                continue
    except WebSocketDisconnect:
        pass
    finally:
        _chat_clients.discard(websocket)
        _app_clients.discard(websocket)


# ─────────────────────────────────────────────
# Chat attachments (+ button / drag and drop) — see core/attachments.py
# ─────────────────────────────────────────────
@app.post("/api/uploads")
async def upload_file(request: Request, name: str = "file"):
    """Raw file body; ?name= is the original file name."""
    from core import attachments as _att
    uid, path = _att.new_upload_path(name)
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > _att.MAX_UPLOAD:
                    raise ValueError("too big")
                f.write(chunk)
    except ValueError:
        try:
            os.remove(path)
        except OSError:
            pass
        return JSONResponse({"error": "Files can be up to 200 MB."}, status_code=413)
    return _att.describe(uid, path, _att.safe_name(name))


@app.get("/api/uploads/{uid}")
async def get_upload(uid: str):
    from fastapi.responses import FileResponse
    from core import attachments as _att
    path = _att.find(uid)
    if not path:
        raise HTTPException(status_code=404)
    name = os.path.basename(path).split("_", 1)[-1]
    return FileResponse(path, filename=name, content_disposition_type="inline")


# ─────────────────────────────────────────────
# Files the agent made (chat file cards + side panel, core/outputs.py)
# ─────────────────────────────────────────────
def _output_or_404(fid: str) -> dict:
    from core import outputs
    e = outputs.get(fid)
    if not e:
        raise HTTPException(status_code=404, detail="That file was moved or deleted.")
    return e


@app.get("/api/outputs/{fid}")
async def output_file(fid: str, download: int = 0):
    from fastapi.responses import FileResponse
    e = _output_or_404(fid)
    return FileResponse(e["path"], filename=e["name"], media_type=e.get("mime") or None,
                        content_disposition_type="attachment" if download else "inline")


@app.get("/api/outputs/{fid}/info")
async def output_info(fid: str):
    from core import outputs
    e = _output_or_404(fid)
    return {**outputs.card(e), "folder": os.path.dirname(e["path"])}


@app.get("/api/outputs/{fid}/preview")
async def output_preview(fid: str):
    from core import outputs
    e = _output_or_404(fid)
    return await asyncio.to_thread(outputs.preview, e)


@app.post("/api/outputs/{fid}/open")
async def output_open(fid: str, reveal: int = 0):
    """Open in the default app, or show it selected in File Explorer."""
    e = _output_or_404(fid)
    try:
        from utils import osutil
        (osutil.reveal_path if reveal else osutil.open_path)(e["path"])
    except Exception as ex:
        return JSONResponse({"error": f"Couldn't open it: {ex}"}, status_code=500)
    return {"ok": True}


@app.post("/api/outputs/{fid}/business")
async def output_to_business(fid: str):
    """Copy a file the agent made into the active business's Library (Business Builder)."""
    from core import business_context as bc
    e = _output_or_404(fid)
    res = await bc.send_to_business("file", {"path": e["path"], "title": os.path.splitext(e["name"])[0]})
    if not res.get("ok"):
        return JSONResponse({"error": res.get("message") or "Couldn't save it."}, status_code=400)
    return res


@app.post("/api/outputs/{fid}/drive")
async def output_to_drive(fid: str, connect: int = 0):
    """Save a copy to Google Drive. Not connected → {status:'needs_connect'};
    with ?connect=1 it starts the browser sign-in instead."""
    from core.plugins import plugin_manager, PluginError
    e = _output_or_404(fid)
    try:
        if connect:
            return await plugin_manager.connect("googledrive")
        return await plugin_manager.upload_to_drive(e["path"], e["name"], e.get("mime") or "application/octet-stream")
    except PluginError as ex:
        msg = str(ex)
        if "isn't allowed through the CantoWork gateway" in msg:
            msg = "Saving to Google Drive needs the latest CantoWork plugin service. It will work after the next update."
        return JSONResponse({"error": msg}, status_code=502)
    except OSError as ex:
        return JSONResponse({"error": f"Couldn't read the file: {ex}"}, status_code=500)


# ─────────────────────────────────────────────
# Voice chat — speech-to-text and text-to-speech for the app's voice mode
# ─────────────────────────────────────────────
@app.post("/api/voice/transcribe")
async def voice_transcribe(request: Request):
    """Body: one recorded utterance (webm/ogg/wav). Returns {text, ms, engine}."""
    from core import voice_chat
    audio = await request.body()
    mime = request.headers.get("content-type", "audio/webm").split(";")[0]
    try:
        return await voice_chat.transcribe(audio, mime)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=502)


@app.post("/api/voice/warm")
async def voice_warm():
    """Voice mode just opened: load the local voice now, so the first reply is quick."""
    from core import local_tts
    local_tts.warm()
    return {"local": local_tts.installed(), "ready": local_tts.ready(), "starting": local_tts.starting()}


@app.get("/api/voice/status")
async def voice_status():
    """Is the local voice loaded? The page shows "Waking up voice chat" until it is."""
    from core import local_tts
    return {"local": local_tts.installed(), "ready": local_tts.ready(), "starting": local_tts.starting()}


@app.on_event("startup")
async def _voice_warmup():
    """Load the local voice with the app (it takes ~15-20 s), so the first voice reply speaks at once."""
    import config as _c
    if getattr(_c, "VOICE_WARM_ON_START", True):
        from core import local_tts

        async def later():
            await asyncio.sleep(6)       # let the app finish opening first; the voice then loads in ~15 s
            local_tts.warm()
        asyncio.create_task(later())


@app.get("/api/voice/tts")
async def voice_tts(text: str, voice: str = ""):
    """Speech for one sentence: WAV from the local voice, or MP3 streamed from edge-tts."""
    from fastapi.responses import StreamingResponse
    from core import voice_chat
    text = (text or "").strip()[:1200]
    if not text:
        raise HTTPException(status_code=400)
    try:
        media, body = await voice_chat.open_tts(text, voice)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=503)
    return StreamingResponse(body, media_type=media, headers={"Cache-Control": "no-store"})


# ─────────────────────────────────────────────
# Plugins library (Composio) — see core/plugins.py
# ─────────────────────────────────────────────
_plugin_clients: set = set()


async def broadcast_plugins(data: dict):
    payload = json.dumps({"type": "plugins", **data})
    for ws in list(_plugin_clients):
        try:
            await ws.send_text(payload)
        except Exception:
            _plugin_clients.discard(ws)


def _plugin_error(e: Exception):
    return JSONResponse({"error": str(e)}, status_code=400)


@app.on_event("startup")
async def _plugins_warmup():
    """Learn which apps are connected so the agent's tool list names them."""
    async def warm():
        from core.plugins import plugin_manager
        if not plugin_manager.ready():
            return
        try:
            await plugin_manager.connections(force=True)
            plugin_manager._resync_agent()
        except Exception as e:
            print(f"[CantoWork WEB] plugin warm-up skipped: {e}")
    asyncio.create_task(warm())


@app.get("/api/plugins")
async def plugins_overview():
    from core.plugins import plugin_manager
    return await plugin_manager.overview()


@app.post("/api/plugins/refresh")
async def plugins_refresh():
    from core.plugins import plugin_manager, PluginError
    try:
        await plugin_manager.catalog(force=True)
        await plugin_manager.connections(force=True)
    except PluginError as e:
        return _plugin_error(e)
    return await plugin_manager.overview()


@app.post("/api/plugins/setup")
async def plugins_setup(request: Request):
    from core.plugins import plugin_manager, PluginError
    body = await request.json()
    try:
        await plugin_manager.set_api_key(str(body.get("api_key", "")))
    except PluginError as e:
        return _plugin_error(e)
    return await plugin_manager.overview()


@app.get("/api/plugins/{slug}/permissions")
async def plugins_permissions(slug: str):
    from core.plugins import plugin_manager, PluginError
    try:
        return await plugin_manager.permissions(slug)
    except PluginError as e:
        return _plugin_error(e)


@app.post("/api/plugins/{slug}/connect")
async def plugins_connect(slug: str):
    from core.plugins import plugin_manager, PluginError
    try:
        return await plugin_manager.connect(slug)
    except PluginError as e:
        return _plugin_error(e)


@app.post("/api/plugins/{slug}/cancel")
async def plugins_cancel(slug: str):
    from core.plugins import plugin_manager
    await plugin_manager.cancel(slug)
    return {"ok": True}


@app.post("/api/plugins/{slug}/disconnect")
async def plugins_disconnect(slug: str):
    from core.plugins import plugin_manager, PluginError
    try:
        return await plugin_manager.disconnect(slug)
    except PluginError as e:
        return _plugin_error(e)


@app.get("/api/plugins/callback", response_class=HTMLResponse)
async def plugins_callback(request: Request):
    """Composio sends the browser here after the user allows (or denies) access."""
    from core.plugins import plugin_manager
    params = dict(request.query_params)
    slug = (params.get("slug") or "").lower()
    if params.get("box") == "canto":         # Canto's own inbox (core/canto_inbox.py)
        from core.canto_inbox import inbox
        ok, reason = await inbox.handle_callback(params)
        st = inbox.settings()
        if ok and st.get("error"):           # e.g. the user's own Gmail was picked
            ok, reason = False, st["error"]
        info = {"name": "Canto's inbox", "logo": ""}
        return HTMLResponse(_callback_page(ok, info, reason))
    ok, reason = await plugin_manager.handle_callback(slug, params)
    info = await plugin_manager.find(slug) or {"name": slug or "the app", "logo": ""}
    return HTMLResponse(_callback_page(ok, info, reason))


# ── Canto's own inbox (Settings › Canto's inbox) ─────────────────────────
class InboxSettingsBody(BaseModel):
    name: str | None = None
    business: str | None = None


# ─────────────────────────────────────────────
# Library memory: meetings, email, leads, notebooks, files (core/knowledge.py)
# ─────────────────────────────────────────────
class LibrarySettingsBody(BaseModel):
    paused: bool | None = None
    feeds: dict | None = None
    folders: list[str] | None = None
    email_days: int | None = None


class LibraryKeyBody(BaseModel):
    key: str


@app.get("/api/library")
async def library_view():
    from core.knowledge import library
    return await asyncio.to_thread(library.view)


@app.patch("/api/library/settings")
async def library_settings(body: LibrarySettingsBody):
    from core.knowledge import library
    try:
        s = await asyncio.to_thread(library.update_settings, body.model_dump(exclude_none=True))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    if (body.feeds and any(body.feeds.values())) or body.folders or body.paused is False:
        asyncio.create_task(library.sync(force_email=bool(body.feeds and any(
            body.feeds.get(k) for k in ("email_me", "email_canto")))))
    return {"settings": s}


@app.post("/api/library/sync")
async def library_sync():
    from core.knowledge import library
    asyncio.create_task(library.sync(force_email=True))
    return {"started": True}


@app.get("/api/library/items")
async def library_items(kind: str = "", q: str = "", offset: int = 0):
    from core.knowledge import library
    return {"items": await asyncio.to_thread(library.items, kind, q, offset),
            "excluded": await asyncio.to_thread(library.excluded)}


@app.get("/api/library/search")
async def library_search(q: str = ""):
    from core.knowledge import library
    hits = await asyncio.to_thread(library.search, q, k=12)
    return {"results": [dict(h, text=h["text"][:600]) for h in hits]}


@app.post("/api/library/forget")
async def library_forget(body: LibraryKeyBody):
    from core.knowledge import library
    return {"forgotten": await asyncio.to_thread(library.forget, body.key)}


@app.post("/api/library/unforget")
async def library_unforget(body: LibraryKeyBody):
    from core.knowledge import library
    await asyncio.to_thread(library.unforget, body.key)
    return {"ok": True}


@app.post("/api/library/forget-all")
async def library_forget_all():
    from core.knowledge import library
    await asyncio.to_thread(library.forget_all)
    return {"ok": True}


@app.post("/api/library/pick-folder")
async def library_pick_folder():
    from utils.osutil import pick_folder_async
    path = await pick_folder_async("Choose a folder for CantoWork's memory")
    return {"path": path or ""}


def _inbox_error(e: Exception) -> JSONResponse:
    return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/canto-inbox")
async def canto_inbox_status():
    from core.canto_inbox import inbox
    return await inbox.status(check=True)


@app.post("/api/canto-inbox/connect")
async def canto_inbox_connect():
    from core.canto_inbox import inbox
    from core.plugins import PluginError
    try:
        return await inbox.connect()
    except PluginError as e:
        return _inbox_error(e)


@app.post("/api/canto-inbox/disconnect")
async def canto_inbox_disconnect():
    from core.canto_inbox import inbox
    from core.plugins import PluginError
    try:
        return await inbox.disconnect()
    except PluginError as e:
        return _inbox_error(e)


@app.post("/api/canto-inbox/settings")
async def canto_inbox_settings(body: InboxSettingsBody):
    from core.canto_inbox import inbox
    inbox.update(name=body.name, business=body.business)
    await inbox.push()
    return await inbox.status()


@app.get("/api/canto-inbox/messages")
async def canto_inbox_messages(q: str = "", limit: int = 20):
    from core.canto_inbox import inbox
    from core.plugins import PluginError
    try:
        return {"messages": await inbox.messages(q, limit)}
    except PluginError as e:
        return _inbox_error(e)


@app.get("/api/canto-inbox/messages/{message_id}")
async def canto_inbox_message(message_id: str):
    from core.canto_inbox import inbox
    from core.plugins import PluginError
    try:
        return await inbox.message(message_id)
    except PluginError as e:
        return _inbox_error(e)


def _callback_page(ok: bool, info: dict, reason: str) -> str:
    import html as _html
    name = _html.escape(info.get("name") or "the app")
    logo = _html.escape(info.get("logo") or "")
    title = f"{name} is connected" if ok else f"{name} wasn't connected"
    sub = ("You're all set. CantoWork can now work in " + name + ". You can close this tab — "
           "CantoWork is back in front.") if ok else _html.escape(reason or "Access wasn't granted.") + \
        " You can close this tab and try again from Plugins."
    mark = ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="#fff" stroke-width="2.6" '
            'stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>') if ok else \
           ('<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="#fff" stroke-width="2.6" '
            'stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title} · CantoWork</title>
<link href="https://fonts.googleapis.com/css2?family=Geist:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{{--paper:#fbfaf7;--card:#fff;--ink:#16161b;--muted:#6d6d78;--line:rgba(22,22,27,.08);--ok:#10b981;--bad:#e5484d}}
@media (prefers-color-scheme:dark){{:root{{--paper:#0f1014;--card:#18191f;--ink:#f1f1f4;--muted:#8e8f9b;--line:rgba(255,255,255,.08)}}}}
*{{box-sizing:border-box;margin:0}}body{{min-height:100vh;display:grid;place-items:center;background:var(--paper);color:var(--ink);
font-family:Geist,"Segoe UI",system-ui,sans-serif;padding:24px}}
.card{{width:min(440px,100%);background:var(--card);border-radius:22px;padding:36px 32px 30px;text-align:center;
box-shadow:0 0 0 1px var(--line),0 30px 80px -30px rgba(22,22,27,.35)}}
.pair{{display:flex;align-items:center;justify-content:center;gap:14px;margin-bottom:22px}}
.tile{{width:58px;height:58px;border-radius:16px;display:grid;place-items:center;background:var(--card);box-shadow:0 0 0 1px var(--line),0 6px 18px -10px rgba(0,0,0,.3)}}
.tile img{{width:34px;height:34px;object-fit:contain}}
.link{{width:30px;height:30px;border-radius:50%;display:grid;place-items:center;background:{'var(--ok)' if ok else 'var(--bad)'}}}
h1{{font-size:21px;font-weight:600;letter-spacing:-.02em;margin-bottom:8px}}p{{color:var(--muted);font-size:14.5px;line-height:1.55}}
small{{display:block;margin-top:22px;font-size:12px;color:var(--muted)}}
</style></head><body><div class="card">
<div class="pair"><div class="tile"><img src="/hud/logo.svg" alt="CantoWork"></div><div class="link">{mark}</div>
<div class="tile">{f'<img src="{logo}" alt="{name}">' if logo else ''}</div></div>
<h1>{title}</h1><p>{sub}</p><small>CantoWork · Plugins</small></div>
<script>{'setTimeout(function(){try{window.close()}catch(e){}},2500)' if ok else ''}</script>
</body></html>"""


@app.websocket("/ws/plugins")
async def websocket_plugins(websocket: WebSocket):
    await websocket.accept()
    _plugin_clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _plugin_clients.discard(websocket)


# ─────────────────────────────────────────────
# Desktop pet (core/pet.py, ui/web_hud/static/pet.html)
# ─────────────────────────────────────────────
_main_loop = None


@app.on_event("startup")
async def _remember_loop():
    global _main_loop
    _main_loop = asyncio.get_running_loop()


def _pet_err(e: Exception):
    return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/pet/state")
async def pet_state():
    from core.pet import pet
    return pet.public()


@app.post("/api/pet/show")
async def pet_show(request: Request):
    from core.pet import pet, PetError
    body = await request.json() if (await request.body()) else {}
    try:
        res = pet.show(body.get("character") or None)
    except PetError as e:
        return _pet_err(e)
    await pet._announce()
    return res


@app.post("/api/pet/hide")
async def pet_hide():
    from core.pet import pet
    res = await asyncio.to_thread(pet.hide)
    await pet._announce()
    return res


@app.post("/api/pet/settings")
async def pet_settings(request: Request):
    from core.pet import pet, PetError
    body = await request.json()
    try:
        if body.get("character"):
            pet.set_character(str(body["character"]))
        if "speak" in body:
            pet.state["speak"] = bool(body["speak"])
            pet.save()
    except PetError as e:
        return _pet_err(e)
    await pet._announce()
    return pet.public()


@app.post("/api/pet/chat")
async def pet_chat(request: Request):
    from core.pet import pet
    body = await request.json() if (await request.body()) else {}
    return {"chat_id": pet.chat_id(bool(body.get("new")), str(body.get("title") or "")[:60])}


@app.post("/api/pet/listen")
async def pet_listen():
    """Record one utterance on the pet's mic and transcribe it (the app's fast
    Groq Whisper first, then Gemini, then Windows' offline recogniser)."""
    from core.pet import pet, PetError
    from core import voice_chat
    try:
        wav = await asyncio.to_thread(pet.record_utterance)
        if not wav:
            return {"text": "", "heard": False}
        async def _tx(w: bytes) -> str:
            try:
                return (await voice_chat.transcribe(w, "audio/wav")).get("text", "")
            except Exception as e:
                print(f"[CantoWork WEB] pet transcription fell back: {str(e)[:160]}")
                return await asyncio.to_thread(pet.transcribe_fallback, w)
        text = (await _tx(wav)).strip()
        # A pause mid-sentence ("Go to YouTube and search…") isn't the end: keep listening for the rest.
        from core.voice_turns import unfinished
        for _ in range(2):
            if not text or not unfinished(text):
                break
            more = await asyncio.to_thread(pet.record_more)
            if not more:
                break
            rest = (await _tx(more)).strip()
            if not rest:
                break
            text = f"{text.rstrip(' .…')} {rest}"
        return {"text": text, "heard": bool(text)}
    except PetError as e:
        return _pet_err(e)


@app.post("/api/pet/listen/stop")
async def pet_listen_stop():
    from core.pet import pet
    pet.stop_listening()
    return {"ok": True}


@app.get("/api/pet/level")
async def pet_level():
    from core.pet import pet
    return {"level": round(pet.level, 3)}


@app.post("/api/pet/frame")
async def pet_frame(request: Request, w: int = 0, h: int = 0):
    """One rendered frame of the character (raw RGBA) for the see-through desktop window."""
    from core.pet import pet
    if not (0 < w <= 1024 and 0 < h <= 1024):
        raise HTTPException(400, "bad size")
    data = await request.body()
    return Response(status_code=204 if pet.push_frame(data, w, h) else 409)


@app.post("/api/pet/speak")
async def pet_speak(request: Request):
    from core.pet import pet
    body = await request.json()
    try:
        return await pet.speak(str(body.get("text") or ""))
    except Exception as e:
        return _pet_err(Exception(f"Couldn't speak the reply: {e}"))


@app.get("/api/pet/audio/{aid}")
async def pet_audio(aid: str):
    from core.pet import pet
    from fastapi.responses import FileResponse
    if not re.fullmatch(r"[0-9a-f]{12}", aid or ""):
        raise HTTPException(status_code=404)
    path = pet.audio_dir / f"{aid}.mp3"
    if not path.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(str(path), media_type="audio/mpeg")


# ── the pet's screen companion (core/companion/): hold-to-ask, dictation, guides, whiteboard ──
@app.get("/api/companion/state")
async def companion_state():
    from core.companion.manager import companion
    return companion.public()


@app.post("/api/companion/settings")
async def companion_settings(request: Request):
    from core.companion.manager import companion
    try:
        return companion.update(await request.json())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.post("/api/companion/try")
async def companion_try(request: Request):
    """Run ask / dictation with typed words instead of speech."""
    from core.companion.manager import companion
    body = await request.json()
    try:
        companion.run_typed(str(body.get("mode") or "ask"), str(body.get("text") or ""))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return {"ok": True}


@app.post("/api/companion/ask")
async def companion_ask(request: Request):
    """The pet's chat box / voice chat: questions about the screen go to the screen helper
    (it looks, points and draws) instead of the plain assistant, which can't see the screen."""
    from core.companion import ask as _ask
    from core.companion.manager import companion
    body = await request.json()
    text = str(body.get("text") or "").strip()
    if not text:
        return {"taken": False}
    st = companion.settings
    if not (companion.started and st.get("enabled") and st.get("ask")):
        return {"taken": False, "reason": "off"}
    if body.get("only_if_screen") and not _ask.refers_to_screen(text):
        return {"taken": False}
    if companion.busy:
        return {"taken": False, "reason": "busy"}
    try:
        companion.run_typed("ask", text)
    except ValueError:
        return {"taken": False}
    return {"taken": True}


@app.get("/api/companion/avatar")
async def companion_avatar():
    from core.companion.manager import companion
    return companion.avatar_state()


@app.post("/api/companion/frame")
async def companion_frame(request: Request, layer: str = "", w: int = 0, h: int = 0, gen: int = 0):
    from core.companion.manager import companion
    if layer not in ("orb", "ink") or not (0 < w <= 6000 and 0 < h <= 4000):
        raise HTTPException(400, "bad frame")
    data = await request.body()
    ok = await asyncio.to_thread(companion.push_frame, layer, data, w, h, gen)
    return Response(status_code=204 if ok else 409)


@app.post("/api/companion/snippets")
async def companion_snippet_save(request: Request):
    from core.companion.dictate import library
    body = await request.json()
    try:
        return library.set_snippet(body.get("trigger", ""), body.get("text", ""), body.get("id", ""))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.delete("/api/companion/snippets/{sid}")
async def companion_snippet_delete(sid: str):
    from core.companion.dictate import library
    library.delete_snippet(sid)
    return {"ok": True}


@app.delete("/api/companion/history")
async def companion_history_clear():
    from core.companion.dictate import library
    library.clear_history()
    return {"ok": True}


@app.delete("/api/companion/history/{hid}")
async def companion_history_delete(hid: str):
    from core.companion.dictate import library
    library.delete_history(hid)
    return {"ok": True}


@app.post("/api/companion/board")
async def companion_board_add(request: Request):
    """Put a ready board spec up (tests, and boards made elsewhere); returns its id."""
    import time as _t
    import uuid as _uuid
    from core.companion import board
    try:
        spec = board.validate(await request.json())
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    bid = _uuid.uuid4().hex[:10]
    spec["question"], spec["at"] = spec["title"], _t.time()
    board._boards[bid] = spec
    return {"id": bid}


@app.get("/api/companion/board/{bid}")
async def companion_board(bid: str):
    from core.companion import board
    spec = board.get(bid)
    if spec is None:
        raise HTTPException(404)
    return spec


@app.post("/api/companion/board/{bid}/save")
async def companion_board_save(bid: str, request: Request):
    from core.companion import board
    data = await request.body()
    try:
        return await asyncio.to_thread(board.save_to_chat, bid, data)
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=400)


# ─────────────────────────────────────────────
# CantoCode — CantoWork's coding agent (core/cantocode/)
# ─────────────────────────────────────────────
from core.cantocode.harness import cantocode as _cc


@app.on_event("shutdown")
async def _cantocode_shutdown():
    try:
        await _cc.stop()
        from core.cantocode.browser import browser as _ccb
        await _ccb.shutdown()
    except Exception:
        pass


def _cc_err(e: Exception):
    return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/cantocode/state")
async def cc_state():
    return _cc.public_state()


@app.get("/api/cantocode/diagnostics")
async def cc_diag():
    """What the coding agent can use right now: its tools and models."""
    try:
        from core.cantocode.tools import Toolbox
        return {"tools": list(Toolbox(_cc, _cc._orchestrator).tools), "models": _cc.models(),
                "model": _cc.current_model()}
    except Exception as e:
        return _cc_err(e)


@app.get("/api/cantocode/threads")
async def cc_threads():
    try:
        return {"threads": await _cc.threads(), "projects": _cc.state.get("projects", [])}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads")
async def cc_new_thread(request: Request):
    body = await request.json()
    try:
        return await _cc.create_thread(str(body.get("directory") or ""))
    except Exception as e:
        return _cc_err(e)


@app.get("/api/cantocode/threads/{sid}")
async def cc_thread(sid: str):
    try:
        return await _cc.thread(sid)
    except Exception as e:
        return _cc_err(e)


@app.get("/api/cantocode/threads/{sid}/context")
async def cc_thread_context(sid: str):
    """How much a model switched in mid-thread has to re-read (for the warning)."""
    try:
        return await asyncio.to_thread(_cc.context_size, sid)
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/prompt")
async def cc_prompt(sid: str, request: Request):
    body = await request.json()
    text = str(body.get("text") or "").strip()
    if not text:
        return _cc_err(Exception("Write a message first."))
    try:
        await _cc.prompt(sid, text, str(body.get("model") or ""), body.get("files") or [],
                         command=str(body.get("command") or ""), args=str(body.get("args") or ""),
                         effort=str(body.get("effort") or ""), voice=bool(body.get("voice")),
                         persistent=body.get("persistent") if isinstance(body.get("persistent"), dict) else None)
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.on_event("startup")
async def _cantocode_resume():
    """Pick up CantoCode turns that were still running when the app closed."""
    async def later():
        await asyncio.sleep(8)          # let the orchestrator attach first
        try:
            await _cc.resume_interrupted()
        except Exception as e:
            print(f"[CantoWork WEB] CantoCode resume skipped: {e}")
    asyncio.create_task(later())


@app.get("/api/cantocode/commands")
async def cc_commands(directory: str = ""):
    from core.cantocode.commands import catalog_for
    return {"commands": catalog_for(directory)}


@app.get("/api/cantocode/files")
async def cc_files(directory: str = "", q: str = ""):
    try:
        return {"files": await asyncio.to_thread(_cc.list_files, directory, q)}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/questions/{qid}")
async def cc_answer(qid: str, request: Request):
    body = await request.json()
    try:
        await _cc.answer_question(qid, body if isinstance(body, dict) else {})
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/retry")
async def cc_retry(sid: str):
    return {"woke": _cc.retry_now(sid)}


@app.post("/api/cantocode/threads/{sid}/btw")
async def cc_btw(sid: str, request: Request):
    body = await request.json()
    try:
        return {"id": await _cc.btw(sid, str(body.get("question") or ""))}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/btw/{bid}/cancel")
async def cc_btw_cancel(bid: str):
    _cc.cancel_btw(bid)
    return {"ok": True}


@app.post("/api/cantocode/threads/{sid}/fork")
async def cc_fork(sid: str):
    try:
        return await _cc.fork(sid)
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/compact")
async def cc_compact(sid: str):
    try:
        return await _cc.compact(sid)
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/undo")
async def cc_undo(sid: str, request: Request):
    body = await request.json()
    try:
        return await _cc.undo(sid, str(body.get("messageID") or ""))
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/sleep")
async def cc_persistent_sleep(sid: str):
    """'Put to sleep' for a Persistent CantoCode turn: wrap up and stop (core/persistent.py)."""
    from core import persistent as _persistent
    if _persistent.request_stop(f"cc:{sid}"):
        return {"ok": True}
    try:
        await _cc.abort(sid)
        return {"ok": True, "aborted": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/threads/{sid}/abort")
async def cc_abort(sid: str):
    try:
        await _cc.abort(sid)
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.patch("/api/cantocode/threads/{sid}")
async def cc_rename(sid: str, request: Request):
    body = await request.json()
    try:
        await _cc.rename(sid, str(body.get("title") or "Thread"))
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.delete("/api/cantocode/threads/{sid}")
async def cc_delete(sid: str):
    try:
        await _cc.delete(sid)
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/permissions/{rid}")
async def cc_permission(rid: str, request: Request):
    body = await request.json()
    try:
        await _cc.reply_permission(rid, str(body.get("reply") or "reject"), str(body.get("threadID") or ""))
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


# ── CantoCode phone preview: simulator + Expo Go QR (core/cantocode/mobile.py) ──
@app.get("/api/cantocode/mobile")
async def cc_mobile(directory: str = ""):
    try:
        return await asyncio.to_thread(_cc.mobile.status, directory)
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/mobile/start")
async def cc_mobile_start(request: Request):
    body = await request.json()
    try:
        return await _cc.mobile.start(str(body.get("directory") or ""), bool(body.get("tunnel")),
                                      bool(body.get("restart")))
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/mobile/stop")
async def cc_mobile_stop(request: Request):
    body = await request.json()
    return _cc.mobile.stop(str(body.get("directory") or ""))


# ── MCP servers (shared by CantoWork and CantoCode; core/engine/mcp_hub.py) ──
@app.get("/api/mcp/servers")
async def mcp_servers(directory: str = ""):
    from core.engine.mcp_hub import hub, keys
    return {"servers": hub.overview(directory), "keys": keys.names()}


@app.post("/api/mcp/servers")
async def mcp_add(request: Request):
    """Add from the UI: {name, config} (a pasted mcpServers entry or snippet) or {registry_id}."""
    from core.engine import mcp_hub
    body = await request.json()
    try:
        cfg, name = body.get("config"), str(body.get("name") or "").strip()
        if isinstance(cfg, str):
            cfg = json.loads(cfg)
        if body.get("registry_id"):
            name2, cfg = await mcp_hub.hub.from_registry(str(body["registry_id"]))
            name = name or name2
        elif isinstance(cfg, dict) and "mcpServers" in cfg:
            pairs = list(cfg["mcpServers"].items())
            if not pairs:
                raise RuntimeError("That snippet has no servers in it.")
            for n, c in pairs[1:]:
                mcp_hub.hub.save_server(n, c, body.get("scope") or "user", body.get("directory") or "")
            name, cfg = name or pairs[0][0], pairs[0][1]
        if not name or not isinstance(cfg, dict):
            raise RuntimeError("Give a name and a config, a pasted mcpServers snippet, or a registry server.")
        mcp_hub.hub.save_server(name, cfg, body.get("scope") or "user", body.get("directory") or "")
        return {"ok": True, "name": mcp_hub.slug(name),
                "missing_keys": mcp_hub.missing_keys(mcp_hub.normalize_config(name, cfg))}
    except Exception as e:
        return _cc_err(e)


@app.delete("/api/mcp/servers/{name}")
async def mcp_remove(name: str, directory: str = ""):
    from core.engine.mcp_hub import hub
    try:
        hub.remove_server(name, directory)
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/mcp/servers/{name}/enabled")
async def mcp_enable(name: str, request: Request):
    from core.engine.mcp_hub import hub
    body = await request.json()
    try:
        hub.set_enabled(name, bool(body.get("on")), body.get("directory") or "")
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/mcp/servers/{name}/test")
async def mcp_test(name: str, request: Request):
    """Start (or restart) a server and report its tools — the UI's Test button."""
    from core.engine.mcp_hub import hub, missing_keys
    body = await request.json()
    try:
        srv = hub.server(name, body.get("directory") or "")
        if not hub.trusted(srv):
            hub.trust(srv)            # the user pressed Test on it themselves
        need = missing_keys(srv.config)
        if need:
            return {"ok": False, "missing_keys": need, "error": "Add the key first: " + ", ".join(need)}
        await srv.stop()
        await srv.start()
        return {"ok": True, "tools": [t["name"] for t in srv.tools]}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/mcp/keys")
async def mcp_set_key(request: Request):
    from core.engine.mcp_hub import keys, placeholders, hub
    body = await request.json()
    name, value = str(body.get("name") or "").strip(), str(body.get("value") or "").strip()
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,80}", name) or not value:
        return _cc_err(RuntimeError("Give the key's name (LIKE_THIS) and its value."))
    keys.set(name, value)
    for s in list(hub.servers.values()):
        if name in placeholders(s.config):
            await s.stop()
    return {"ok": True}


@app.delete("/api/mcp/keys/{name}")
async def mcp_delete_key(name: str):
    from core.engine.mcp_hub import keys
    keys.delete(name)
    return {"ok": True}


@app.get("/api/mcp/search")
async def mcp_search(q: str = ""):
    from core.engine.mcp_hub import hub
    try:
        hits = await hub.search_registry(q) if q.strip() else []
        return {"results": [{k: v for k, v in h.items() if not k.startswith("_")} for h in hits]}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/settings")
async def cc_settings(request: Request):
    body = await request.json()
    model_changed = bool(body.get("model")) and body.get("model") != _cc.current_model()
    _cc.set_settings(approve=body.get("approve"), model=body.get("model"))
    await _cc.broadcast_state()
    return _cc.public_state() | {"model_changed": model_changed}


@app.get("/api/cantocode/themes")
async def cc_themes():
    return _cc.theme_catalog()


@app.post("/api/cantocode/themes/active")
async def cc_theme_active(request: Request):
    body = await request.json()
    try:
        return await _cc.set_theme(**{k: v for k, v in body.items() if k in ("id", "dim", "blur", "motion", "effects")})
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/themes/workspace")
async def cc_theme_workspace():
    """The folder theme-design threads work in (a project of its own)."""
    from core.cantocode import themes
    return {"directory": str(themes.root())}


@app.delete("/api/cantocode/themes/{tid}")
async def cc_theme_delete(tid: str):
    from core.cantocode import themes
    try:
        themes.remove(tid)
        if (_cc.state.get("theme") or {}).get("id") == tid:
            await _cc.set_theme(id="")
        else:
            await _cc.themes_changed()
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.get("/api/cantocode/themes/{tid}/file/{name}")
async def cc_theme_file(tid: str, name: str, request: Request):
    from fastapi.responses import FileResponse
    from core.cantocode import themes
    try:
        path = themes.file_path(tid, name)
    except Exception:
        raise HTTPException(status_code=404)
    headers = {"Cache-Control": "no-cache"}
    if path.suffix.lower() == ".html":
        origin = str(request.base_url).rstrip("/")
        headers["Content-Security-Policy"] = themes.csp(origin)
    return FileResponse(str(path), headers=headers)


@app.post("/api/cantocode/projects")
async def cc_add_project(request: Request):
    body = await request.json()
    try:
        return _cc.add_project(str(body.get("path") or ""))
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/projects/pick")
async def cc_pick_project():
    """Native folder picker (separate process, so it never blocks the app)."""
    from utils.osutil import pick_folder_async
    try:
        path = await pick_folder_async("Choose a project folder for CantoCode")
        if not path:
            return {"cancelled": True}
        return _cc.add_project(path)
    except Exception as e:
        return _cc_err(e)


@app.get("/api/cantocode/shot")
async def cc_shot(path: str):
    full = os.path.abspath(path)
    if not full.startswith(os.path.abspath(str(_cc.shots_dir))) or not os.path.isfile(full):
        raise HTTPException(status_code=404)
    from fastapi.responses import FileResponse
    return FileResponse(full, media_type="image/png")


@app.post("/api/cantocode/reveal")
async def cc_reveal(request: Request):
    """Open a file the agent touched (or its folder) — only inside known projects."""
    body = await request.json()
    path = os.path.abspath(str(body.get("path") or ""))
    roots = [os.path.abspath(p["path"]) for p in _cc.state.get("projects", [])]
    if not any(os.path.normcase(path).startswith(os.path.normcase(r)) for r in roots) or not os.path.exists(path):
        return _cc_err(Exception("That file isn't inside a CantoCode project."))
    try:
        from utils import osutil
        if body.get("folder"):
            osutil.reveal_path(path)
        else:
            osutil.open_path(path)
        return {"ok": True}
    except Exception as e:
        return _cc_err(e)


@app.post("/api/cantocode/servers/{server_id}/stop")
async def cc_stop_server(server_id: int):
    return {"message": _cc.servers.stop(server_id)}


@app.post("/api/cantocode/browser/close")
async def cc_browser_close():
    from core.cantocode.browser import browser as _ccb
    await _ccb.close()
    return {"ok": True}


@app.websocket("/ws/cantocode")
async def ws_cantocode(websocket: WebSocket):
    await websocket.accept()
    _cc.clients.add(websocket)
    await websocket.send_text(json.dumps({"type": "state", "state": _cc.public_state()}))
    try:
        while True:
            await websocket.receive_text()   # the UI talks over REST; this keeps the socket alive
    except WebSocketDisconnect:
        pass
    finally:
        _cc.clients.discard(websocket)


# ─────────────────────────────────────────────
# Agent collaboration — team room state for the app
# ─────────────────────────────────────────────
@app.get("/api/collab/{session_id}")
async def collab_get(session_id: str):
    from core.agent_collab import manager as collab_manager
    data = await asyncio.to_thread(collab_manager.get, session_id)
    if not data:
        raise HTTPException(status_code=404, detail="No such team session")
    return data


@app.post("/api/collab/{session_id}/stop")
async def collab_stop(session_id: str):
    from core.agent_collab import manager as collab_manager
    return {"stopped": await collab_manager.stop(session_id)}



# ─────────────────────────────────────────────
# Cast REST endpoints
# ─────────────────────────────────────────────
@app.get("/api/cast/scan")
async def cast_scan(timeout: float = 5.0):
    """Scan the local network for real cast-capable devices (TVs / phones / tablets).

    Uses mDNS (Chromecast/AirPlay/Roku/Fire TV) + SSDP/UPnP (DLNA smart TVs).
    Returns only genuine devices found on the network — never mocked entries.
    """
    try:
        from core.cast_discovery import discover_devices
        devices = await discover_devices(timeout=max(1.0, min(timeout, 10.0)))
        return {"success": True, "devices": devices, "count": len(devices)}
    except Exception as e:
        return {"success": False, "devices": [], "error": str(e)}

@app.post("/api/cast/create")
async def cast_create():
    session_id = cast_manager.create_session()
    local_ip = _get_local_ip()
    # The device opens the full CantoWork app (served over the LAN), not just a
    # chat mirror. The ?cast= flag tells the dashboard to skip the landing/login.
    display_url = f"http://{local_ip}:{BACKEND_PORT}/?cast={session_id}"
    # Legacy lightweight mirror page, still available if needed.
    mirror_url = f"http://{local_ip}:{BACKEND_PORT}/cast/display/{session_id}"
    return {
        "success": True,
        "session_id": session_id,
        "display_url": display_url,
        "mirror_url": mirror_url,
        "local_ip": local_ip,
    }

@app.get("/api/cast/sessions")
async def cast_sessions():
    sessions = []
    for sid, s in cast_manager.sessions.items():
        sessions.append({
            "session_id": sid,
            "status": s["status"],
            "display_count": len(s["displays"]),
            "message_count": len(s["messages"]),
        })
    return {"success": True, "sessions": sessions}

@app.delete("/api/cast/session/{session_id}")
async def cast_delete(session_id: str):
    session = cast_manager.get_session(session_id)
    if session:
        for ws in session["displays"]:
            try:
                await ws.send_text(json.dumps({"type": "session_ended"}))
                await ws.close()
            except Exception:
                pass
        cast_manager.remove_session(session_id)
    return {"success": True}

# ─────────────────────────────────────────────
# Cast WebSocket – Host (Dashboard) side
# ─────────────────────────────────────────────
@app.websocket("/ws/cast/host/{session_id}")
async def ws_cast_host(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = cast_manager.get_session(session_id)
    if not session:
        await websocket.send_text(json.dumps({"type": "error", "content": "Session not found"}))
        await websocket.close()
        return
    session["host"] = websocket
    session["status"] = "active"
    await websocket.send_text(json.dumps({"type": "session_ready", "session_id": session_id}))
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            # Host sends messages/state to all display clients
            session["messages"].append(msg)
            await cast_manager.broadcast_to_displays(session_id, msg)
    except WebSocketDisconnect:
        session["host"] = None
        session["status"] = "host_disconnected"
        await cast_manager.broadcast_to_displays(session_id, {"type": "host_disconnected"})

# ─────────────────────────────────────────────
# Cast WebSocket – Display (TV/device) side
# ─────────────────────────────────────────────
@app.websocket("/ws/cast/display/{session_id}")
async def ws_cast_display(websocket: WebSocket, session_id: str):
    await websocket.accept()
    session = cast_manager.get_session(session_id)
    if not session:
        await websocket.send_text(json.dumps({"type": "error", "content": "Session not found"}))
        await websocket.close()
        return
    session["displays"].append(websocket)
    await cast_manager.send_to_host(session_id, {"type": "display_connected", "count": len(session["displays"])})
    # Send existing message history to newly connected display
    for msg in session["messages"]:
        try:
            await websocket.send_text(json.dumps(msg))
        except Exception:
            break
    await websocket.send_text(json.dumps({"type": "sync_complete", "session_id": session_id}))
    try:
        while True:
            data = await websocket.receive_text()
            msg = json.loads(data)
            # Display can send input back to host
            if msg.get("type") == "remote_input":
                await cast_manager.send_to_host(session_id, msg)
    except WebSocketDisconnect:
        if session_id in cast_manager.sessions:
            session["displays"].remove(websocket) if websocket in session["displays"] else None
            await cast_manager.send_to_host(session_id, {"type": "display_disconnected", "count": len(session["displays"])})

# ─────────────────────────────────────────────
# Cast TV Display Page (served as HTML)
# ─────────────────────────────────────────────
@app.get("/cast/display/{session_id}", response_class=HTMLResponse)
async def cast_display_page(session_id: str):
    tv_html_path = os.path.join(os.path.dirname(__file__), "..", "ui", "web_hud", "cast_display.html")
    if os.path.exists(tv_html_path):
        with open(tv_html_path, "r", encoding="utf-8") as f:
            html = f.read()
        html = html.replace("{{SESSION_ID}}", session_id)
        html = html.replace("{{WS_HOST}}", _get_local_ip())
        return HTMLResponse(content=html)
    return HTMLResponse(content=f"<h1>Cast display file not found</h1><p>Expected at: {tv_html_path}</p>", status_code=404)


# ─────────────────────────────────────────────
# Model selection (HUD chat)
# ─────────────────────────────────────────────
import config as _cfg

@app.get("/api/models")
async def get_models():
    try:
        _cfg._rebuild_model_lists()
    except Exception:
        pass
    active = None
    if _orchestrator and hasattr(_orchestrator, "brain"):
        active = getattr(_orchestrator.brain, "model", None)
    
    # Include model metadata for all available models
    chat_metadata = _cfg.get_model_metadata(_cfg.AVAILABLE_MODELS)
    code_metadata = _cfg.get_model_metadata(_cfg.CODE_MODELS)
    try:      # Persistent mode (core/persistent.py) is offered on models able to work unattended
        from core import persistent as _p
        for md in (chat_metadata, code_metadata):
            if isinstance(md, dict):
                for mid, info in md.items():
                    if isinstance(info, dict):
                        info["persistent"] = _p.eligible(mid)
    except Exception:
        pass
    
    return {
        "chat": _cfg.AVAILABLE_MODELS,
        "code": _cfg.CODE_MODELS,
        "chatMetadata": chat_metadata,
        "codeMetadata": code_metadata,
        "active": active,
    }


class ModelSelectRequest(BaseModel):
    model: str

@app.post("/api/models/select")
async def select_model(req: ModelSelectRequest):
    if _orchestrator and hasattr(_orchestrator, "brain"):
        _orchestrator.brain.set_model(req.model)
        try:
            from core import ui_state
            ui_state.set("model", req.model)          # kept across restarts
        except Exception:
            pass
        return {"success": True, "active": req.model}
    return {"success": False, "error": "Orchestrator not attached"}


# ─────────────────────────────────────────────
# Provider management (Connect Provider panel)
# ─────────────────────────────────────────────
from utils.providers import (
    DEFAULT_PROVIDERS, get_all_providers, get_provider, save_provider, delete_provider,
    probe_provider_models, probe_cloudflare_models, normalize_base_url,
    provider_api_key, provider_account_id, public_provider,
    get_enabled_models,
)

class ProviderSaveRequest(BaseModel):
    id: str | None = None
    name: str
    base_url: str
    api_key: str | None = None
    is_default: bool = False
    models: list[str] = []
    enabled_models: list[str] = []
    account_id: str | None = None  # providers whose URL needs one (Cloudflare)

class ProviderFetchRequest(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    # An already-saved provider: its stored key (and, for built-ins, its
    # fixed base URL) fill in whatever the form left blank
    provider_id: str | None = None
    account_id: str | None = None

def _clean_models(items) -> list[str]:
    out: list[str] = []
    for m in items or []:
        m = str(m).strip()
        if m and len(m) <= 200 and m not in out:
            out.append(m)
    return out[:2000]

# ── Settings → Set up: the non-AI keys the app needs (core/setup_catalog.py) ──
@app.get("/api/setup")
async def setup_state():
    from core import setup_catalog
    return setup_catalog.state()


@app.post("/api/setup")
async def setup_save(request: Request):
    from core import setup_catalog, wallet
    body = await request.json()
    try:
        item = setup_catalog.save(str(body.get("env") or ""), str(body.get("value") or ""))
    except (ValueError, wallet.WalletError) as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, "item": item}


@app.post("/api/setup/test")
async def setup_test(request: Request):
    from core import setup_catalog
    body = await request.json()
    return await setup_catalog.test(str(body.get("env") or ""), str(body.get("value") or ""))


# ── Settings → Set up → AI images and video: which provider, models, custom endpoints ──
@app.get("/api/media")
async def media_state():
    from core import media_gen
    return media_gen.state()


@app.post("/api/media")
async def media_update(request: Request):
    """{choice: {kind, value}} | {model: {provider, kind, model}} |
    {custom: {name, style, base_url, model, key, id?}} | {delete_custom: id}"""
    from core import media_gen, wallet
    body = await request.json()
    try:
        if "choice" in body:
            media_gen.set_choice(str(body["choice"].get("kind")), str(body["choice"].get("value")))
        elif "model" in body:
            m = body["model"]
            media_gen.set_model(str(m.get("provider")), str(m.get("kind")), str(m.get("model") or ""))
        elif "custom" in body:
            c = body["custom"]
            media_gen.save_custom(str(c.get("name") or ""), str(c.get("style") or ""), str(c.get("base_url") or ""),
                                  str(c.get("model") or ""), str(c.get("key") or ""), str(c.get("id") or ""))
        elif "delete_custom" in body:
            media_gen.delete_custom(str(body["delete_custom"]))
        else:
            return JSONResponse({"ok": False, "error": "Nothing to change."}, status_code=400)
    except (ValueError, wallet.WalletError) as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, **media_gen.state()}


# ── Wallet: encrypted secrets (core/wallet.py). Values never leave the backend. ──
@app.get("/api/wallet")
async def wallet_list(kind: str = ""):
    from core import wallet
    return {"items": wallet.list_items(kind or None)}


@app.post("/api/wallet")
async def wallet_save(request: Request):
    from core import wallet
    body = await request.json()
    name = str(body.get("name") or "").strip()
    value = body.get("value")
    try:
        if value in (None, "") and wallet.has(name):       # edit the note/tags only
            current = wallet.get(name)
            item = wallet.put(name, current, kind=body.get("kind") or "personal",
                              note=str(body.get("note") or ""), tags=body.get("tags") or [])
        else:
            item = wallet.put(name, str(value or ""), kind=body.get("kind") or "personal",
                              note=str(body.get("note") or ""), tags=body.get("tags") or [])
    except wallet.WalletError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    if item.get("kind") == "app":
        _notify_models_updated()
    return {"ok": True, "item": item}


@app.delete("/api/wallet/{name}")
async def wallet_delete(name: str):
    from core import wallet
    ok = wallet.delete(name)
    _notify_models_updated()
    return {"ok": ok}


@app.post("/api/wallet/{name}/copy")
async def wallet_copy(name: str):
    """Put a secret on the clipboard (the page itself never receives the value)."""
    from core import wallet
    value = wallet.get(name, touch=True)
    if value is None:
        return JSONResponse({"ok": False, "error": "Not found."}, status_code=404)
    try:
        import pyperclip
        pyperclip.copy(value)
    except Exception:
        try:
            import subprocess
            subprocess.run(["clip"], input=value.encode("utf-16-le"), check=True, creationflags=0x08000000)
        except Exception as e:
            return JSONResponse({"ok": False, "error": f"Couldn't use the clipboard: {e}"}, status_code=500)
    return {"ok": True}


@app.get("/api/providers")
async def list_providers():
    """Return all providers (built-in + custom) with their current enabled
    models. Keys never leave the backend — only whether one is set."""
    return {"providers": [public_provider(p) for p in get_all_providers()]}

@app.post("/api/providers/check_key")
async def provider_check_key(request: Request):
    """First-run set-up: does this key really work? (OpenRouter lists models without a
    key, so a model list alone proves nothing.) → {ok, error}"""
    import httpx
    b = await request.json()
    pid, key = str(b.get("provider_id") or ""), str(b.get("api_key") or "").strip()
    if not key:
        return {"ok": False, "error": "Paste your key first."}
    urls = {"openrouter": "https://openrouter.ai/api/v1/key",
            "google_gemini": "https://generativelanguage.googleapis.com/v1beta/openai/models",
            "groq": "https://api.groq.com/openai/v1/models"}
    url = urls.get(pid)
    if not url:
        return {"ok": False, "error": "Add this provider in Settings → Providers & keys."}
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get(url, headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError:
        return {"ok": False, "error": "Couldn't reach the provider. Check your internet connection."}
    if r.status_code in (400, 401, 403):
        return {"ok": False, "error": "That key was rejected. Copy it again and make sure nothing is missing."}
    if r.status_code >= 400:
        return {"ok": False, "error": f"The provider answered with an error ({r.status_code}). Try again in a minute."}
    return {"ok": True}


@app.post("/api/providers/fetch_models")
async def provider_fetch_models(req: ProviderFetchRequest):
    """Probe a provider's /models endpoint and return available model IDs,
    plus the base URL that actually answered and a readable error."""
    import asyncio
    saved = get_provider(req.provider_id) if req.provider_id else None
    base_url = (saved["base_url"] if saved and saved.get("is_default") else req.base_url) \
        or (saved or {}).get("base_url") or ""
    api_key = (req.api_key or "").strip() or (provider_api_key(saved) if saved else "")
    if saved and saved.get("account_id_env"):  # Cloudflare: catalog search, not /models
        account_id = (req.account_id or "").strip() or provider_account_id(saved)
        return await asyncio.get_event_loop().run_in_executor(
            None, lambda: probe_cloudflare_models(account_id, api_key))
    if not base_url.strip():
        return {"models": [], "base_url": "", "error": "Enter the provider's base URL first."}
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(None, lambda: probe_provider_models(base_url, api_key))
    except Exception as e:
        log.warning("Provider model fetch failed: %s", e)
        result = {"models": [], "base_url": base_url, "error": "Could not load models from that provider."}
    if saved and saved.get("is_default"):
        result["base_url"] = saved["base_url"]  # built-in URLs stay fixed
    return result

@app.post("/api/providers")
async def upsert_provider(req: ProviderSaveRequest):
    """Create or update a provider. Triggers immediate model list rebuild."""
    data = req.model_dump(exclude_none=True)
    default_ids = {p["id"] for p in DEFAULT_PROVIDERS}
    # Only real built-ins take the built-in path; a client can't flag a custom one
    data["is_default"] = data.get("id") in default_ids
    if data.get("api_key") is not None:
        data["api_key"] = data["api_key"].strip().replace("\r", "").replace("\n", "")
        if not data["api_key"]:
            del data["api_key"]
    data["name"] = (data.get("name") or "").strip()[:80] or "Custom provider"
    data["models"] = _clean_models(data.get("models"))
    data["enabled_models"] = _clean_models(data.get("enabled_models"))
    if not data["is_default"]:
        data["base_url"] = normalize_base_url(data.get("base_url", ""))
        if not data["base_url"].lower().startswith(("http://", "https://")):
            return JSONResponse({"success": False,
                                 "error": "Enter a full base URL starting with https://"}, status_code=400)
    # Persist the api_key to .env if it's a new key for a default provider
    if data.get("api_key") and data["is_default"]:
        _persist_key_to_env(data["id"], data["api_key"])
    account_id = (data.pop("account_id", None) or "").strip()
    if account_id:
        builtin = next((p for p in DEFAULT_PROVIDERS if p["id"] == data.get("id")), None)
        if not (builtin and builtin.get("account_id_env")):
            return JSONResponse({"success": False, "error": "This provider has no account ID."}, status_code=400)
        if not re.fullmatch(r"[0-9a-fA-F]{32}", account_id):
            return JSONResponse({"success": False,
                                 "error": "The account ID is the 32-character code from your Cloudflare dashboard."},
                                status_code=400)
        _persist_env_var(builtin["account_id_env"], account_id.lower())
    # Every enabled model must also be in the provider's model list
    data["models"] = _clean_models(data["models"] + data["enabled_models"])
    saved = save_provider(data)
    # Reload models in the live brain
    _notify_models_updated()
    return {"success": True, "provider": public_provider(get_provider(saved["id"]) or saved),
            "models": get_enabled_models()}

@app.delete("/api/providers/{provider_id}")
async def remove_provider(provider_id: str):
    ok = delete_provider(provider_id)
    if ok:
        _notify_models_updated()
    return {"success": ok, "error": None if ok else "Cannot delete built-in provider"}

def _notify_models_updated():
    """Push updated model lists to the live brain and sidecar without restart."""
    try:
        import config as _cfg
        _cfg._rebuild_model_lists()
        if _orchestrator and hasattr(_orchestrator, "brain"):
            # Keep the brain on whichever model it was using (just widens choice)
            pass
    except Exception:
        pass

def _persist_key_to_env(provider_id: str, api_key: str):
    """Write a new API key to the .env file so it survives restarts."""
    builtin = next((p for p in DEFAULT_PROVIDERS if p["id"] == provider_id), None)
    if builtin and builtin.get("api_key_env"):
        _persist_env_var(builtin["api_key_env"], api_key)


def _persist_env_var(env_var: str, value: str):
    """Secrets go into the encrypted Wallet; other settings into one VAR=value
    line of .env. Either way the live process sees the new value at once."""
    api_key = value.strip().replace("\r", "").replace("\n", "")  # one .env line only
    from core import wallet
    if wallet.is_secret_env(env_var):
        try:
            wallet.put(env_var, api_key, kind="app")
            return
        except wallet.WalletError as e:
            log.warning("Wallet refused %s: %s", env_var, e)
    try:
        import config as _cfg
        env_path = _cfg._get_env_path()
        lines = []
        found = False
        if os.path.exists(env_path):
            with open(env_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        new_lines = []
        for line in lines:
            if line.startswith(f"{env_var}="):
                new_lines.append(f"{env_var}={api_key}\n")
                found = True
            else:
                new_lines.append(line)
        if not found:
            new_lines.append(f"{env_var}={api_key}\n")
        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(new_lines)
        # Update live environment so brain picks it up immediately
        os.environ[env_var] = api_key
        setattr(_cfg, env_var, api_key)
    except Exception as e:
        log.warning("Could not save %s to .env: %s", env_var, e)


# ─────────────────────────────────────────────
# Voice status / mute for the HUD
# ─────────────────────────────────────────────
@app.get("/api/voice/status")
async def voice_status():
    v = getattr(_orchestrator, "voice", None) if _orchestrator else None
    return {
        "enabled": bool(v and getattr(v, "voice_enabled", False)),
        "listening": bool(v and getattr(v, "is_listening", False)),
        "speaking": bool(v and getattr(v, "is_speaking", False)),
        "muted": bool(v and getattr(v, "is_muted", False)),
    }

class MuteRequest(BaseModel):
    muted: bool

@app.post("/api/voice/mute")
async def voice_mute(req: MuteRequest):
    v = getattr(_orchestrator, "voice", None) if _orchestrator else None
    if v is None:
        return {"success": False, "error": "Voice module unavailable"}
    v.is_muted = req.muted
    return {"success": True, "muted": v.is_muted}


# ─────────────────────────────────────────────
# Reminders for the HUD
# ─────────────────────────────────────────────
def _reminder_skill():
    if _orchestrator:
        return _orchestrator.skills.get("set_reminder")
    return None

# ─────────────────────────────────────────────
# Chat history (desktop app sidebar)
# ─────────────────────────────────────────────
@app.get("/api/chats")
async def chats_list():
    from core import chat_store
    return {"chats": chat_store.list_chats()}


@app.post("/api/chats")
async def chats_create(request: Request):
    from core import chat_store
    try:
        body = await request.json()
    except Exception:
        body = {}
    return chat_store.create_chat(body.get("title"))


@app.get("/api/chats/{chat_id}")
async def chats_get(chat_id: str):
    from core import chat_store
    chat = chat_store.get_chat(chat_id)
    if chat is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    return chat


@app.patch("/api/chats/{chat_id}")
async def chats_update(chat_id: str, request: Request):
    from core import chat_store
    body = await request.json()
    space = body.get("space")
    if space is not None:
        from core import business_context as bc
        space = str(space)
        if space != "personal" and space not in {b["id"] for b in bc.list_businesses()}:
            return JSONResponse({"error": "No business with that id."}, status_code=400)
    res = chat_store.update(chat_id, title=body.get("title"), pinned=body.get("pinned"), space=space)
    if res is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    return res


@app.post("/api/chats/{chat_id}/messages")
async def chats_append(chat_id: str, request: Request):
    """Used by the app for media cards and voice transcripts."""
    from core import chat_store
    body = await request.json()
    role = body.get("role") if body.get("role") in ("user", "assistant") else "assistant"
    msg = chat_store.append(chat_id, role, str(body.get("content", "")),
                            kind=str(body.get("kind", "text"))[:20], meta=body.get("meta"))
    if msg is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    return msg


@app.delete("/api/chats/{chat_id}")
async def chats_delete(chat_id: str):
    from core import chat_store
    ok = chat_store.delete_chat(chat_id)
    if ok and chat_id == _brain_chat_id:
        _use_chat_context(None)
    if ok:
        from core import sessions
        sessions.forget(chat_id)
    return {"success": ok}


@app.get("/api/app/info")
async def app_info():
    """Who's signed in + version, for the desktop app chrome."""
    user = None
    try:
        from core.auth import auth_manager
        user = auth_manager.current_user
    except Exception:
        pass
    try:
        from version import __version__ as ver
    except Exception:
        ver = ""
    account = None
    try:
        from core import cloud_account
        acc = cloud_account.load()
        if acc and acc.get("username") == user:
            account = {k: acc.get(k, "") for k in ("email", "name", "avatar_url", "provider")}
    except Exception:
        pass
    return {"user": user, "version": ver, "core": bool(_orchestrator), "account": account}


# ── Help, troubleshooting & developer mode (app menu + Settings) ───────────

def _support_extra() -> dict:
    model = getattr(getattr(_orchestrator, "brain", None), "model", None) if _orchestrator else None
    return {"core_running": bool(_orchestrator), "active_model": model or "none"}


@app.get("/api/support/diagnostics")
async def support_diagnostics():
    from core import support
    d = await asyncio.to_thread(support.diagnostics, _support_extra())
    return {"diagnostics": d, "text": support.diagnostics_text(_support_extra())}


@app.get("/api/support/logs")
async def support_logs(lines: int = 400, level: str = "all"):
    from core import support
    rows = await asyncio.to_thread(support.tail, lines, level)
    return {"lines": [support.scrub(r) for r in rows], "path": support.log_path()}


@app.post("/api/support/open")
async def support_open(request: Request):
    """Open a CantoWork folder in Explorer/Finder. Only these fixed folders."""
    from core import support
    from utils.osutil import open_path, reveal_path
    from utils.paths import get_env_path
    what = str((await request.json()).get("what", ""))
    if what == "logs":
        p = support.log_path()
        reveal_path(p) if os.path.exists(p) else open_path(support.logs_dir())
    elif what == "data":
        open_path(support.data_dir())
    elif what == "config":
        reveal_path(get_env_path())
    else:
        raise HTTPException(400, "unknown folder")
    return {"ok": True}


@app.post("/api/support/bundle")
async def support_bundle():
    from core import support
    from utils.osutil import reveal_path
    path = await asyncio.to_thread(support.export_bundle, _support_extra())
    try:
        reveal_path(path)
    except Exception:
        pass
    return {"ok": True, "path": path}


@app.get("/api/support/devmode")
async def support_devmode_get():
    from core import support
    return {"enabled": support.developer_mode(), "active": support.DEV_ACTIVE}


@app.post("/api/support/devmode")
async def support_devmode_set(request: Request):
    from core import support
    on = bool((await request.json()).get("enabled"))
    support.set_pref("developer_mode", on)
    return {"enabled": on, "active": support.DEV_ACTIVE}


@app.get("/api/support/update")
async def support_update():
    from core import support
    try:
        return await asyncio.to_thread(support.check_update)
    except Exception as e:
        return JSONResponse({"error": f"Couldn't reach the update server ({type(e).__name__})."}, status_code=502)


# ── Custom tools (built by the agent in Creator mode) ──────────────────────

# ── Skills page: your skills, one-file sharing and the gallery (core/skill_share.py) ──
def _skill_err(e: Exception, code: int = 400):
    from core.skill_share import ShareError
    if not isinstance(e, ShareError):
        log.exception("skills API failed")
        return JSONResponse({"error": f"Something went wrong: {e}"}, status_code=500)
    return JSONResponse({"error": str(e)}, status_code=code)


@app.get("/api/skills")
async def skills_list():
    from core import skill_share, cloud_account
    acct = cloud_account.load() or {}
    return {"skills": await asyncio.to_thread(skill_share.list_skills),
            "account": {"signed_in": bool(acct), "name": (acct.get("name") or "").split(" ")[0]}}


@app.get("/api/skills/gallery")
async def skills_gallery(q: str = "", category: str = "", sort: str = "popular"):
    from core import skill_share
    try:
        return {"skills": await asyncio.to_thread(skill_share.gallery_list, q, category, sort)}
    except Exception as e:
        return _skill_err(e, 502)


@app.get("/api/skills/gallery/mine")
async def skills_gallery_mine():
    from core import skill_share
    try:
        return {"skills": await asyncio.to_thread(skill_share.gallery_mine)}
    except Exception as e:
        return _skill_err(e)


@app.post("/api/skills/gallery/{sid}/install")
async def skills_gallery_install(sid: str, request: Request):
    from core import skill_share
    body = await request.json() if (await request.body()) else {}
    try:
        return {"ok": True, **await asyncio.to_thread(skill_share.gallery_install, sid, bool(body.get("replace")))}
    except Exception as e:
        return _skill_err(e)


@app.post("/api/skills/gallery/{sid}/report")
async def skills_gallery_report(sid: str, request: Request):
    from core import skill_share
    body = await request.json() if (await request.body()) else {}
    try:
        await asyncio.to_thread(skill_share.gallery_report, sid, str(body.get("reason", "")))
        return {"ok": True}
    except Exception as e:
        return _skill_err(e)


@app.delete("/api/skills/gallery/{sid}")
async def skills_gallery_unpublish(sid: str):
    from core import skill_share
    try:
        await asyncio.to_thread(skill_share.gallery_unpublish, sid)
        return {"ok": True}
    except Exception as e:
        return _skill_err(e)


@app.get("/api/skills/settings")
async def skills_settings_get():
    from core import skill_share
    return skill_share.get_settings()


@app.post("/api/skills/settings")
async def skills_settings_set(request: Request):
    """Skills page › Safety checks: the AI review and the automatic scan, each on or off."""
    from core import skill_share
    body = await request.json()
    return skill_share.set_settings(ai_review=body.get("ai_review"), auto_scan=body.get("auto_scan"))


@app.post("/api/skills/github/check")
async def skills_github_check(request: Request):
    """Import from GitHub, step 1: download the skill and run the safety check (nothing is saved)."""
    from core import skill_share
    body = await request.json()
    try:
        return await skill_share.github_review(str(body.get("url") or ""))
    except Exception as e:
        return _skill_err(e)


@app.post("/api/skills/github/install")
async def skills_github_install(request: Request):
    """Import from GitHub, step 2: install what step 1 checked (the user pressed Install)."""
    from core import skill_share
    body = await request.json()
    try:
        return {"ok": True, **await skill_share.github_install(str(body.get("id") or ""),
                                                               override=bool(body.get("override")))}
    except Exception as e:
        return _skill_err(e)


@app.post("/api/skills/import")
async def skills_import(request: Request):
    """A .cantoskill / .zip / SKILL.md the user picked on the Skills page (sent as base64)."""
    from core import skill_share
    body = await request.json()
    try:
        data = base64.b64decode(body.get("data") or "")
    except Exception:
        return JSONResponse({"error": "That file couldn't be read."}, status_code=400)
    if len(data) > skill_share.MAX_TOTAL_BYTES:
        return JSONResponse({"error": "That file is too big to be a skill (over 4 MB)."}, status_code=400)
    fname = os.path.basename(str(body.get("filename") or "skill"))
    try:
        if fname.lower().endswith(".md"):
            import io, zipfile
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("SKILL.md", data)
            data = buf.getvalue()
        r = await asyncio.to_thread(skill_share.install, data, "", bool(body.get("replace")), fname)
        return {"ok": True, **r}
    except Exception as e:
        return _skill_err(e)


@app.get("/api/skills/{name}")
async def skills_read(name: str):
    from core import skill_share
    try:
        return await asyncio.to_thread(skill_share.read_skill, name)
    except Exception as e:
        return _skill_err(e, 404)


@app.delete("/api/skills/{name}")
async def skills_delete(name: str):
    from core import skill_share
    try:
        await asyncio.to_thread(skill_share.delete_skill, name)
        return {"ok": True}
    except Exception as e:
        return _skill_err(e)


@app.post("/api/skills/{name}/export")
async def skills_export(name: str):
    from core import skill_share
    try:
        path = await asyncio.to_thread(skill_share.export_skill, name)
    except Exception as e:
        return _skill_err(e)
    try:
        from utils.osutil import reveal_path
        reveal_path(path)
    except Exception:
        pass
    return {"ok": True, "path": path, "file": os.path.basename(path)}


@app.post("/api/skills/{name}/publish")
async def skills_publish(name: str, request: Request):
    """Publish from the Skills page: the user pressed Publish in a confirm dialog."""
    from core import skill_share
    body = await request.json() if (await request.body()) else {}
    try:
        row = await asyncio.to_thread(skill_share.gallery_publish, name, str(body.get("title", "")),
                                      str(body.get("description", "")), str(body.get("category", "")))
        return {"ok": True, "skill": row}
    except Exception as e:
        return _skill_err(e)


# ── Phone: approvals, questions and progress on WhatsApp (core/phone_relay.py) ──
@app.get("/api/phone-relay")
async def phone_relay_get():
    from core import phone_relay
    return {**phone_relay.get_settings(), "whatsapp": phone_relay.available()}


@app.post("/api/phone-relay")
async def phone_relay_set(request: Request):
    from core import phone_relay
    body = await request.json()
    s = phone_relay.set_settings(mode=body.get("mode"), done_updates=body.get("done_updates"))
    return {**s, "whatsapp": phone_relay.available()}


@app.post("/api/phone-relay/test")
async def phone_relay_test():
    from core import phone_relay
    if not phone_relay.available():
        return JSONResponse({"ok": False, "error": "WhatsApp isn't connected. Connect it under Connectors first."},
                            status_code=400)
    ok = await phone_relay.send("👋 *CantoWork test*\nThis is where approvals, questions and finished tasks will "
                                "reach you when you're away.\n\n" + phone_relay.HELP)
    return {"ok": ok} if ok else JSONResponse({"ok": False, "error": "The message couldn't be sent."}, status_code=502)


# ── Run log with undo (core/changes.py): what each agent run changed ──
@app.get("/api/changes")
async def changes_list(limit: int = 60, kind: str = "", q: str = "", before: float = 0):
    from core import changes, chat_store
    rows = await asyncio.to_thread(changes.runs, max(1, min(limit, 200)), kind, q, before or None)
    titles = {}
    for r in rows:              # name chat runs after their chat
        cid = r.get("chat_id")
        if cid and cid not in titles:
            try:
                titles[cid] = (chat_store.get_chat(cid) or {}).get("title", "")
            except Exception:
                titles[cid] = ""
        r["chat_title"] = titles.get(cid, "") if cid else ""
    return {"runs": rows}


@app.get("/api/intents")
async def intents_list():
    """Standing reminders ("when X comes up, remind me Y", core/intents.py) for Settings › Memory."""
    from core import intents
    return {"intents": await asyncio.to_thread(intents.all_items)}


@app.delete("/api/intents/{intent_id}")
async def intents_cancel(intent_id: str):
    from core import intents
    return {"ok": bool(await asyncio.to_thread(intents.cancel, intent_id))}


@app.get("/api/learned")
async def learned_list():
    """What the background learning loop saved (core/learning.py), with the chat it came from."""
    from core import chat_store, learning
    rows = await asyncio.to_thread(learning.items)
    titles = {}
    for r in rows:
        cid = r.get("chat_id")
        if cid and cid not in titles:
            try:
                titles[cid] = (chat_store.get_chat(cid) or {}).get("title", "")
            except Exception:
                titles[cid] = ""
        r["chat_title"] = titles.get(cid, "") if cid else ""
    return {"items": [{k: r.get(k) for k in ("id", "kind", "title", "detail", "chat_id", "chat_title", "ts")}
                      for r in rows]}


@app.post("/api/learned/{item_id}/forget")
async def learned_forget(item_id: str):
    from core import learning
    return {"message": await asyncio.to_thread(learning.forget, item_id)}


@app.post("/api/learned/forget-chat/{chat_id}")
async def learned_forget_chat(chat_id: str):
    """'Forget what this chat taught': every fact and skill change it led to."""
    from core import learning
    return {"removed": await asyncio.to_thread(learning.forget_chat, chat_id)}


@app.get("/api/usage")
async def usage_totals(days: int = 7):
    """Tokens and cost per day from the usage ledger (core/usage.py)."""
    from core import usage
    rows = await asyncio.to_thread(usage.totals, max(1, min(days, 365)))
    total = {"prompt": 0, "completion": 0, "cached": 0, "cost": 0.0, "cost_known": True, "free": True, "calls": 0,
             "models": []}
    for r in rows:
        for k in ("prompt", "completion", "cached", "calls"):
            total[k] += r[k]
        total["cost"] += r["cost"]
        total["cost_known"] = total["cost_known"] and r["cost_known"]
        total["free"] = total["free"] and r["free"]
    return {"days": rows, "total": total, "line": usage.format_cost(total) if rows else ""}


@app.post("/api/changes/trash/open")
async def changes_trash_open():
    """Run history › Open the CantoWork trash (where undo puts things it removes)."""
    from core import changes
    folder = os.path.join(changes.root(), "trash")
    os.makedirs(folder, exist_ok=True)
    try:
        from utils.osutil import reveal_path
        reveal_path(folder)
    except Exception as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=500)
    return {"ok": True, "folder": folder}


@app.get("/api/changes/run/{run_id}")
async def changes_run(run_id: str):
    from core import changes
    return {"entries": await asyncio.to_thread(changes.for_run, run_id)}


@app.post("/api/changes/{entry_id}/undo")
async def changes_undo(entry_id: str, request: Request):
    """Undo one change. A conflict (the file changed since) comes back as 409 until the user confirms (force)."""
    from core import changes
    body = await request.json() if (await request.body()) else {}
    try:
        r = await asyncio.to_thread(changes.undo, entry_id, bool(body.get("force")))
    except changes.UndoError as e:
        return JSONResponse({"ok": False, "error": str(e), "conflict": e.conflict}, status_code=409 if e.conflict else 400)
    await broadcast_app({"type": "changes_undone", "ids": [entry_id]})
    return {"ok": True, **r}


@app.post("/api/changes/run/{run_id}/undo")
async def changes_undo_run(run_id: str, request: Request):
    from core import changes
    body = await request.json() if (await request.body()) else {}
    r = await asyncio.to_thread(changes.undo_run, run_id, bool(body.get("force")))
    await broadcast_app({"type": "changes_undone", "ids": [x["id"] for x in r["undone"]]})
    return {"ok": True, **r}


@app.get("/api/custom-tools")
async def custom_tools_list():
    from core import creator
    return {"tools": creator.list_tools()}


@app.post("/api/custom-tools/{tid}/enabled")
async def custom_tools_enable(tid: str, request: Request):
    """The user flips a tool on/off in Custom tools (that switch is their approval)."""
    from core import creator
    body = await request.json()
    try:
        m = creator.manifest(tid)
        if not m:
            raise HTTPException(404, "no such tool")
        if body.get("on") and not m.get("actions"):
            await creator.describe(tid)
        creator.set_enabled(tid, bool(body.get("on")))
        creator.sync_orchestrator(_orchestrator)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await broadcast_app({"type": "custom_tools_changed"})
    return {"ok": True, "tool": creator.manifest(tid)}


@app.delete("/api/custom-tools/{tid}")
async def custom_tools_delete(tid: str):
    from core import creator
    try:
        creator.delete_tool(tid)
        creator.sync_orchestrator(_orchestrator)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await broadcast_app({"type": "custom_tools_changed"})
    return {"ok": True}


@app.post("/api/custom-tools/{tid}/rollback")
async def custom_tools_rollback(tid: str, request: Request):
    """About › Versions › Restore. The restored code needs the user's OK again (it switches off)."""
    from core import creator
    body = await request.json()
    try:
        m = creator.rollback(tid, int(body.get("version") or 0) or None)
        await creator.describe(tid)
        creator.sync_orchestrator(_orchestrator)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await broadcast_app({"type": "custom_tools_changed"})
    return {"ok": True, "tool": m}


@app.get("/api/custom-tools/templates")
async def custom_tools_templates():
    from core import creator_templates
    return {"templates": creator_templates.catalog()}


@app.post("/api/custom-tools/templates/{tpl}/install")
async def custom_tools_template_install(tpl: str):
    """Add a ready-made tool (CRM, invoices, sales). It arrives tested but OFF: the user switches it on."""
    from core import creator, creator_templates
    try:
        m = await creator_templates.install(tpl)
        creator.sync_orchestrator(_orchestrator)
    except ValueError as e:
        raise HTTPException(400, str(e))
    await broadcast_app({"type": "custom_tools_changed"})
    return {"ok": True, "tool": m}


@app.post("/api/custom-tools/{tid}/call")
async def custom_tools_call(tid: str, request: Request):
    """A tool's panel runs one of its actions — only while the tool is on and approved."""
    from core import creator
    try:
        m = creator.manifest(tid)
    except ValueError:
        m = None
    if not m or not m.get("enabled") or m.get("approved_hash") != creator.code_hash(tid):
        return {"ok": False, "error": "This tool is off or changed since you approved it. Turn it on in Custom tools."}
    body = await request.json()
    return await creator.call(tid, str(body.get("action") or ""), body.get("args") or {})


@app.get("/custom-tools/{tid}/panel", response_class=HTMLResponse)
async def custom_tools_panel(tid: str):
    from core import creator
    try:
        html = creator.panel_page(tid)
    except ValueError:
        html = None
    if not html:
        return HTMLResponse("<p style='font-family:sans-serif;color:#888'>This tool has no panel.</p>", 404)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/api/reminders")
async def list_reminders():
    skill = _reminder_skill()
    if not skill:
        return {"success": False, "reminders": []}
    return {"success": True, "reminders": getattr(skill, "_reminders", [])}

class ReminderCreateRequest(BaseModel):
    message: str
    time: str

@app.post("/api/reminders")
async def create_reminder(req: ReminderCreateRequest):
    skill = _reminder_skill()
    if not skill:
        return {"success": False, "error": "Reminder skill unavailable"}
    try:
        result = await skill.execute(message=req.message, time=req.time)
        return {"success": result.success, "message": getattr(result, "data", "") or getattr(result, "error", "")}
    except Exception as e:
        return {"success": False, "error": str(e)}

@app.delete("/api/reminders/{index}")
async def delete_reminder(index: int):
    skill = _reminder_skill()
    if not skill:
        return {"success": False, "error": "Reminder skill unavailable"}
    try:
        reminders = getattr(skill, "_reminders", [])
        if 0 <= index < len(reminders):
            reminders.pop(index)
            skill._save_reminders()
            return {"success": True}
        return {"success": False, "error": "Index out of range"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ─────────────────────────────────────────────
# Automated tasks (cron) for the HUD
# ─────────────────────────────────────────────
def _cron():
    return getattr(_orchestrator, "cron_manager", None) if _orchestrator else None


class AutomationRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    frequency: str | None = None
    at: str | None = None
    weekday: int | None = None
    day_of_month: int | None = None
    interval_minutes: int | None = None
    folder: str | None = None
    model: str | None = None
    connector: str | None = None
    notify_target: str | None = None
    paused: bool | None = None
    trigger: dict | None = None          # frequency "event": what starts it (core/triggers.py)


class AutomationAutoRequest(BaseModel):
    request: str


@app.get("/api/automations")
async def list_automations():
    cron = _cron()
    if not cron:
        return {"success": False, "tasks": [], "error": "Scheduler unavailable"}
    return {"success": True, "tasks": cron.list_public()}


@app.get("/api/automations/options")
async def automation_options():
    """Folders, models and connectors the create dialog offers."""
    from core.cron_manager import CONNECTORS, FREQUENCIES, CronManager
    active = getattr(_orchestrator.brain, "model", None) if _orchestrator else None
    metadata = _cfg.get_model_metadata(_cfg.AVAILABLE_MODELS)
    return {
        "success": True,
        "folders": CronManager.available_folders(),
        "models": _cfg.AVAILABLE_MODELS,
        "metadata": metadata,
        "default_model": active,
        "connectors": list(CONNECTORS),
        "frequencies": list(FREQUENCIES),
        "stripe_events": __import__("core.triggers", fromlist=["STRIPE_EVENTS"]).STRIPE_EVENTS,
        "shopify_events": __import__("core.triggers", fromlist=["SHOPIFY_EVENTS"]).SHOPIFY_EVENTS,
        "shopify_stores": [{"business": b, "shop": lk.get("shop")} for b, lk in
                           __import__("core.shopify.sync", fromlist=["linked"]).linked()],
    }


@app.post("/api/automations")
async def create_automation(req: AutomationRequest):
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    try:
        job = cron.create_job(source="manual", **req.model_dump(exclude_none=True))
        await cron.check_gmail()          # a Gmail task waits, paused, until Gmail is connected
        return {"success": True, "task": cron.public_view(job)}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/automations/auto")
async def create_automation_auto(req: AutomationAutoRequest):
    """AUTOMATIC mode — CantoWork classifies the request and builds the task."""
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    try:
        result = await cron.create_from_prompt(req.request)
        if result.get("success"):
            await cron.check_gmail()
            result["task"] = cron.public_view(cron.get_job(result.pop("job")["id"]))
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.patch("/api/automations/{job_id}")
async def update_automation(job_id: str, req: AutomationRequest):
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    try:
        job = cron.update_job(job_id, **req.model_dump(exclude_none=True))
        if not job:
            return {"success": False, "error": "Task not found"}
        await cron.check_gmail()
        return {"success": True, "task": cron.public_view(cron.get_job(job_id))}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/automations/{job_id}/toggle")
async def toggle_automation(job_id: str):
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    current = cron.get_job(job_id)
    if current and current.get("blocked") == "gmail":
        await cron.check_gmail()
        if cron.get_job(job_id).get("blocked") == "gmail":
            return {"success": False, "error": "Connect Gmail first — this automation emails its results.",
                    "needs": "gmail"}
        return {"success": True, "task": cron.public_view(cron.get_job(job_id))}
    job = cron.toggle_pause(job_id)
    if not job:
        return {"success": False, "error": "Task not found"}
    return {"success": True, "task": cron.public_view(job)}


@app.post("/api/automations/{job_id}/run")
async def run_automation(job_id: str):
    """Fire a task now. Returns immediately — progress arrives on /ws/chat."""
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    if not cron.get_job(job_id):
        return {"success": False, "error": "Task not found"}
    asyncio.create_task(cron.run_job(job_id, manual=True))
    return {"success": True, "started": True}


@app.post("/api/automations/{job_id}/trigger/retry")
async def retry_automation_trigger(job_id: str):
    """Set an event automation's trigger up again (after an error)."""
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    job = await cron.retry_trigger(job_id)
    if not job:
        return {"success": False, "error": "Task not found"}
    return {"success": True, "task": cron.public_view(job)}


@app.get("/api/automations/gmail")
async def automation_gmail():
    """Is Gmail connected, and which automations are waiting for it."""
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    waiting = await cron.check_gmail()
    return {"success": True, "connected": await cron.gmail_connected(),
            "waiting": [j["id"] for j in waiting]}


class AutomationCloudRequest(BaseModel):
    on: bool
    tz: str = ""


# ── the cloud runner with the person's own keys (core/cloud_automations.py) ──
@app.get("/api/cloud-runner")
async def cloud_runner_state():
    from core import cloud_automations as ca
    return await ca.runner_status()


@app.post("/api/cloud-runner")
async def cloud_runner_save(request: Request):
    from core import cloud_automations as ca
    b = await request.json()
    try:
        await ca.runner_save(str(b.get("ai_provider") or ""), str(b.get("ai_key") or ""), bool(b.get("use_saved_ai")),
                             str(b.get("search_key") or ""), bool(b.get("use_saved_search")), str(b.get("ai_model") or ""))
    except ca.CloudError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    return {"ok": True, **(await ca.runner_status())}


@app.delete("/api/cloud-runner")
async def cloud_runner_remove():
    """Forget the keys in the cloud and bring every cloud task back to this PC."""
    from core import cloud_automations as ca
    try:
        await ca.runner_remove()
    except ca.CloudError as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    moved = 0
    cron = _cron()
    if cron:
        for job in list(cron.jobs):
            if job.get("cloud"):
                r = await cron.set_cloud(job["id"], False, "")
                moved += 1 if r.get("success") else 0
    return {"ok": True, "moved": moved}


@app.post("/api/automations/{job_id}/cloud")
async def automation_cloud(job_id: str, req: AutomationCloudRequest):
    """Run this task in the CantoWork cloud (works with the PC off) or back here."""
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    result = await cron.set_cloud(job_id, req.on, req.tz)
    if result.get("success"):
        result["task"] = cron.public_view(result.pop("job"))
    return result


@app.delete("/api/automations/{job_id}")
async def delete_automation(job_id: str):
    cron = _cron()
    if not cron:
        return {"success": False, "error": "Scheduler unavailable"}
    return {"success": cron.delete_job(job_id)}


# ─────────────────────────────────────────────
# System telemetry for the app
# ─────────────────────────────────────────────
import time
import psutil

_net_prev = {"t": time.time(), "sent": 0, "recv": 0}

@app.get("/api/system/stats")
async def system_stats():
    global _net_prev
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(os.path.abspath(os.sep))

    net = psutil.net_io_counters()
    now = time.time()
    dt = max(now - _net_prev["t"], 0.001)
    up_kbps = (net.bytes_sent - _net_prev["sent"]) / dt / 1024 if _net_prev["sent"] else 0.0
    down_kbps = (net.bytes_recv - _net_prev["recv"]) / dt / 1024 if _net_prev["recv"] else 0.0
    _net_prev = {"t": now, "sent": net.bytes_sent, "recv": net.bytes_recv}

    battery = None
    on_ac = True
    try:
        b = psutil.sensors_battery()
        if b:
            battery = round(b.percent)
            on_ac = b.power_plugged
    except Exception:
        pass

    return {
        "cpu": psutil.cpu_percent(interval=None),
        "mem_percent": mem.percent,
        "mem_used_gb": mem.used / 1024**3,
        "mem_total_gb": mem.total / 1024**3,
        "disk_percent": disk.percent,
        "net_up_kbps": max(up_kbps, 0.0),
        "net_down_kbps": max(down_kbps, 0.0),
        "uptime_sec": int(time.time() - psutil.boot_time()),
        "battery_percent": battery,
        "on_ac": on_ac,
    }


# ─────────────────────────────────────────────
# Serve the app pages over the LAN (this is what makes CantoWork castable
# to a TV/phone/tablet). Registered LAST so all API/WebSocket routes above
# take priority.
# ─────────────────────────────────────────────
from fastapi.staticfiles import StaticFiles

# The app pages (ui/web_hud/static), served under /hud/.
_HUD_STATIC = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "ui", "web_hud", "static")
)
class _HudStatic(StaticFiles):
    """HUD pages revalidate on every load, so an update never leaves the app on a
    stale page (CSS/JS are cache-busted by the ?v= the pages put on them)."""
    def file_response(self, full_path, *args, **kwargs):
        resp = super().file_response(full_path, *args, **kwargs)
        if str(full_path).endswith(".html"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

if os.path.isdir(_HUD_STATIC):
    app.mount("/hud", _HudStatic(directory=_HUD_STATIC, html=True), name="hud")

# Serve the local MediaPipe hand model to camera.html (avoids re-downloading
# 7.8MB from Google every launch; file already lives at project root).
from fastapi.responses import FileResponse

@app.api_route("/models/hand_landmarker.task", methods=["GET", "HEAD"])
async def hand_model():
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "hand_landmarker.task"))
    if os.path.exists(path):
        return FileResponse(path, media_type="application/octet-stream")
    return JSONResponse({"error": "model not found"}, status_code=404)


@app.api_route("/models/face_landmarker.task", methods=["GET", "HEAD"])
async def face_model():
    path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "face_landmarker.task"))
    if os.path.exists(path):
        return FileResponse(path, media_type="application/octet-stream")
    return JSONResponse({"error": "model not found"}, status_code=404)


@app.get("/api/suggestions")
async def get_suggestions():
    """Live predictions from the behavior-pattern engine (greeting hints,
    proactive HUD nudges)."""
    try:
        preds = _orchestrator.brain.memory.get_predictions() if _orchestrator else []
        return {"suggestions": preds}
    except Exception:
        return {"suggestions": []}


# ─────────────────────────────────────────────
# Greeting TTS — cinematic login voice line.
# Uses Gemini TTS with the project voice (config.GEMINI_VOICE) and
# returns a WAV. TTS model names rotate/deprecate, so we discover the
# live "-tts" models from the API and try them in order. The HUD
# NEVER falls back to browser speechSynthesis — robotic voices are
# unacceptable; a silent greeting is better than a robotic one.
# ─────────────────────────────────────────────
_tts_cache: dict = {}
_tts_model_order: list = []   # models known to work, tried first
_tts_models_discovered: list | None = None


def _discover_tts_models(key: str) -> list:
    """Ask the Gemini API which TTS models are currently available."""
    global _tts_models_discovered
    if _tts_models_discovered is not None:
        return _tts_models_discovered
    import requests as _rq
    found = []
    try:
        resp = _rq.get(
            "https://generativelanguage.googleapis.com/v1beta/models"
            f"?pageSize=200&key={key}",
            timeout=10,
        )
        if resp.ok:
            for m in resp.json().get("models", []):
                name = str(m.get("name", "")).split("/")[-1]
                if "tts" in name.lower():
                    found.append(name)
    except Exception:
        pass
    # Static safety net in case the discovery call itself fails
    for fallback in ("gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts"):
        if fallback not in found:
            found.append(fallback)
    _tts_models_discovered = found
    log.info("Available Gemini TTS models: %s", found)
    return found


def _pcm_to_wav(pcm: bytes, rate: int = 24000) -> bytes:
    import struct
    hdr = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF", 36 + len(pcm), b"WAVE", b"fmt ", 16,
        1, 1, rate, rate * 2, 2, 16, b"data", len(pcm),
    )
    return hdr + pcm


@app.get("/api/greet/tts")
async def greet_tts(text: str = ""):
    text = (text or "").strip()[:300]
    if not text:
        return JSONResponse({"error": "no text"}, status_code=400)
    if text in _tts_cache:
        return Response(content=_tts_cache[text], media_type="audio/wav")
    try:
        import base64
        import config as cfg
        import requests as _rq
        key = cfg.GOOGLE_GEMINI_API_KEY
        if not key:
            return JSONResponse({"error": "no google api key"}, status_code=503)

        loop = asyncio.get_event_loop()
        models = list(_tts_model_order) + [
            m for m in await loop.run_in_executor(None, lambda: _discover_tts_models(key))
            if m not in _tts_model_order
        ]
        voice = getattr(cfg, "GEMINI_VOICE", "Charon")
        last_err = "no tts model available"
        for model in models:
            url = ("https://generativelanguage.googleapis.com/v1beta/models/"
                   f"{model}:generateContent?key={key}")
            body = {
                "contents": [{"parts": [{"text": text}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                        "voiceName": voice}}},
                },
            }
            try:
                resp = await loop.run_in_executor(
                    None, lambda m=model, u=url, b=body: _rq.post(u, json=b, timeout=15))
                resp.raise_for_status()
                part = resp.json()["candidates"][0]["content"]["parts"][0]
                pcm = base64.b64decode(part["inlineData"]["data"])
                wav = _pcm_to_wav(pcm)
                # Remember working models so the next greeting is instant
                if model in _tts_model_order:
                    _tts_model_order.remove(model)
                _tts_model_order.insert(0, model)
                _tts_cache[text] = wav
                if len(_tts_cache) > 24:
                    _tts_cache.pop(next(iter(_tts_cache)))
                return Response(content=wav, media_type="audio/wav")
            except Exception as model_err:
                last_err = f"{model}: {model_err}"
                log.warning("Greeting TTS failed on %s — trying next model", model)
        return JSONResponse({"error": last_err}, status_code=503)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=503)


# ─────────────────────────────────────────────
# Face verification (identity scan biometric gate)
# The signature is a vector of normalized inter-landmark distances
# computed client-side by idscan.html; it lives per-user next to
# their profile so CHANGE FACE simply overwrites it.
# ─────────────────────────────────────────────
_FACE_SIG_FILE = "face_signature.json"
_FACE_MATCH_THRESHOLD = 0.045   # relative mean-abs-error; lower = stricter


class FaceSignature(BaseModel):
    signature: list[float]


def _face_sig_path():
    from core.auth import auth_manager
    if not auth_manager.current_user:
        return None
    return os.path.join(auth_manager.user_dir(auth_manager.current_user), _FACE_SIG_FILE)


@app.get("/api/instance")
async def instance_info():
    """Identity of the process actually serving this port — used by the HUD
    launcher to detect a stale backend before it hands the login off to it."""
    from core.auth import auth_manager
    return {
        "instance": _INSTANCE_ID,
        "pid": os.getpid(),
        "user": auth_manager.current_user,
    }


@app.get("/api/face/status")
async def face_status():
    from core.auth import auth_manager
    path = _face_sig_path()
    return {
        "user": auth_manager.current_user,
        "enrolled": bool(path and os.path.isfile(path)),
    }


@app.post("/api/face/enroll")
async def face_enroll(req: FaceSignature):
    from datetime import datetime, timezone
    from core.auth import auth_manager
    path = _face_sig_path()
    if not path:
        return JSONResponse({"success": False, "error": "no active user"}, status_code=401)
    if len(req.signature) < 100:
        return JSONResponse({"success": False, "error": "signature too short"}, status_code=400)
    data = {
        "version": 1,
        "user": auth_manager.current_user,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "threshold": _FACE_MATCH_THRESHOLD,
        "signature": req.signature,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)
    return {"success": True, "user": auth_manager.current_user, "dims": len(req.signature)}


@app.post("/api/face/verify")
async def face_verify(req: FaceSignature):
    path = _face_sig_path()
    if not path or not os.path.isfile(path):
        return {"match": False, "enrolled": False, "score": None}
    with open(path, "r", encoding="utf-8") as f:
        stored = json.load(f)
    ref = stored.get("signature") or []
    cand = req.signature
    if len(ref) != len(cand) or not ref:
        return {"match": False, "enrolled": True, "score": None,
                "error": "signature length mismatch"}
    mean_ref = sum(abs(v) for v in ref) / len(ref)
    if mean_ref <= 0:
        return {"match": False, "enrolled": True, "score": None}
    score = sum(abs(a - b) for a, b in zip(cand, ref)) / len(ref) / mean_ref
    threshold = stored.get("threshold", _FACE_MATCH_THRESHOLD)
    return {"match": score <= threshold, "enrolled": True,
            "score": round(score, 5), "threshold": threshold}

# ─────────────────────────────────────────────
# BUSINESS BUILDER — Canto, the autonomous business employee (core/biz/)
# ─────────────────────────────────────────────
from core.biz.routes import router as biz_router
app.include_router(biz_router)


# Connected Business — which business every product works for (core/business_context.py)
@app.get("/api/business-context")
async def business_context_state():
    from core import business_context as bc
    return await asyncio.to_thread(bc.state)


@app.post("/api/business-context/active")
async def business_context_set(request: Request):
    from core import business_context as bc
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        st = await asyncio.to_thread(bc.set_active, str((body or {}).get("id") or "auto"))
    except ValueError as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    return st


@app.get("/api/business-context/project")
async def business_context_project(directory: str = ""):
    """Which business a CantoCode project folder is for."""
    from core import business_context as bc
    if not directory:
        return JSONResponse({"error": "No project folder."}, status_code=400)
    return await asyncio.to_thread(bc.project_state, directory)


@app.post("/api/business-context/project")
async def business_context_link(request: Request):
    """Link a folder to a business: {directory, id} — id "" = follow the active business, "none" = no business."""
    from core import business_context as bc
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        return await asyncio.to_thread(bc.link_project, str(body.get("directory") or ""), str(body.get("id") or ""))
    except (ValueError, KeyError) as e:
        return JSONResponse({"error": str(e).strip("'")}, status_code=400)


@app.get("/api/business-context/brand")
async def business_context_brand(id: str = ""):
    from core import business_context as bc
    kit = await asyncio.to_thread(bc.brand_kit, id)
    if not kit:
        return JSONResponse({"error": "No business."}, status_code=404)
    kit.pop("logo", None)       # a local path; pages get the logo through the business's own file route
    return kit

# ─────────────────────────────────────────────
# CANTO MEETINGS — listen to meetings, transcripts, notes, Q&A (core/meetings/)
# ─────────────────────────────────────────────
from core.meetings.routes import router as meetings_router
app.include_router(meetings_router)

# ─────────────────────────────────────────────
# CHAT IMPORT — bring chats over from ChatGPT, Claude, … (core/importers/)
# ─────────────────────────────────────────────
from core.importers.routes import router as import_router
app.include_router(import_router)


# ─────────────────────────────────────────────
# Agents — custom AI teammates in workspaces (core/agent_teams.py)
# ─────────────────────────────────────────────
def _ag_err(e: Exception, code: int = 400):
    return JSONResponse({"error": str(e).strip("'\"")}, status_code=code)


@app.on_event("startup")
async def _agents_start():
    async def later():
        await asyncio.sleep(6)          # let the orchestrator (tools) attach first
        try:
            from core.agent_teams import teams
            teams.start()
        except Exception as e:
            print(f"[CantoWork WEB] agents resume skipped: {e}")
    asyncio.create_task(later())


@app.get("/api/agents/meta")
async def agents_meta():
    from core import agent_teams as at
    try:
        models = _cc.models()
    except Exception:
        models = []
    return {"templates": at.TEMPLATES, "groups": [{k: g[k] for k in ("id", "name", "icon", "desc")} for g in at.TOOL_GROUPS],
            "default_groups": at.DEFAULT_GROUPS, "vibes": list(at.VIBES), "colors": at.COLORS,
            "skills": await asyncio.to_thread(at.library_skills), "models": models}


@app.get("/api/agents/workspaces")
async def agents_workspaces():
    from core.agent_teams import teams
    return {"workspaces": teams.workspaces()}


@app.post("/api/agents/workspaces")
async def agents_new_workspace(request: Request):
    from core.agent_teams import teams
    b = await request.json()
    try:
        return teams.create_workspace(str(b.get("name") or ""), str(b.get("description") or ""),
                                      int(b.get("color") or 5), str(b.get("folder") or ""))
    except Exception as e:
        return _ag_err(e)


@app.patch("/api/agents/workspaces/{wid}")
async def agents_edit_workspace(wid: str, request: Request):
    from core.agent_teams import teams
    try:
        return teams.update_workspace(wid, await request.json())
    except Exception as e:
        return _ag_err(e)


@app.delete("/api/agents/workspaces/{wid}")
async def agents_delete_workspace(wid: str):
    from core.agent_teams import teams
    try:
        await teams.delete_workspace(wid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/workspaces/{wid}/agents")
async def agents_new_agent(wid: str, request: Request):
    from core.agent_teams import teams
    try:
        return teams.create_agent(wid, await request.json())
    except Exception as e:
        return _ag_err(e)


@app.patch("/api/agents/workspaces/{wid}/agents/{aid}")
async def agents_edit_agent(wid: str, aid: str, request: Request):
    from core.agent_teams import teams
    try:
        return teams.update_agent(wid, aid, await request.json())
    except Exception as e:
        return _ag_err(e)


@app.delete("/api/agents/workspaces/{wid}/agents/{aid}")
async def agents_delete_agent(wid: str, aid: str):
    from core.agent_teams import teams
    try:
        teams.delete_agent(wid, aid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/workspaces/{wid}/agents/{aid}/stop")
async def agents_stop(wid: str, aid: str):
    from core.agent_teams import teams
    try:
        teams.stop_agent(wid, aid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/agents/{aid}/retry")
async def agents_retry(aid: str):
    from core.agent_teams import teams
    teams.retry_now(aid)
    return {"ok": True}


@app.get("/api/agents/workspaces/{wid}/threads/{tid}")
async def agents_thread(wid: str, tid: str):
    from core.agent_teams import teams
    try:
        return teams.thread_view(wid, tid)
    except Exception as e:
        return _ag_err(e, 404)


@app.post("/api/agents/workspaces/{wid}/threads/{tid}")
async def agents_send(wid: str, tid: str, request: Request):
    from core.agent_teams import teams
    b = await request.json()
    try:
        return teams.user_message(wid, tid, str(b.get("text") or ""))
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/workspaces/{wid}/threads/{tid}/read")
async def agents_read(wid: str, tid: str):
    from core.agent_teams import teams
    try:
        teams.mark_read(wid, tid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e, 404)


@app.post("/api/agents/workspaces/{wid}/agents/{aid}/routines")
async def agents_add_routine(wid: str, aid: str, request: Request):
    from core.agent_teams import teams
    b = await request.json()
    try:
        return teams.add_routine(wid, aid, str(b.get("title") or ""), str(b.get("text") or ""),
                                 float(b.get("first_at") or 0), int(b.get("every") or 0))
    except Exception as e:
        return _ag_err(e)


@app.delete("/api/agents/workspaces/{wid}/jobs/{jid}")
async def agents_cancel_job(wid: str, jid: str):
    from core.agent_teams import teams
    try:
        teams.cancel_job(wid, jid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/cards/{cid}")
async def agents_card(cid: str, request: Request):
    from core.agent_teams import teams
    try:
        teams.answer(cid, await request.json())
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/pick-folder")
async def agents_pick_folder():
    from utils.osutil import pick_folder_async
    try:
        path = await pick_folder_async("Choose the shared folder for this agent workspace")
        return {"cancelled": True} if not path else {"path": path}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/agents/workspaces/{wid}/open-folder")
async def agents_open_folder(wid: str):
    from core.agent_teams import teams
    try:
        from utils.osutil import open_path
        open_path(teams.get(wid).folder())
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.websocket("/ws/agents")
async def ws_agents(websocket: WebSocket):
    from core.agent_teams import teams
    await websocket.accept()
    teams.clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        teams.clients.discard(websocket)


# ─────────────────────────────────────────────
# Canto Design — the design agent's studio (core/design/)
# ─────────────────────────────────────────────
@app.get("/api/design/meta")
async def design_meta():
    from core.design import providers
    from core.design.studio import chat_models
    import config as _cfg
    models = chat_models()
    meta = _cfg.get_model_metadata(models)
    owner = {}
    for prov in get_all_providers():
        for m in prov.get("enabled_models") or []:
            owner.setdefault(m, prov.get("name") or "")
    active = getattr(_orchestrator.brain, "model", "") if _orchestrator and hasattr(_orchestrator, "brain") else ""
    return {"providers": providers.status(), "default_model": active,
            "models": [{"id": m, "label": (meta.get(m) or {}).get("label") or m,
                        "provider": owner.get(m) or (meta.get(m) or {}).get("provider") or ""} for m in models]}


@app.get("/api/design/projects")
async def design_projects():
    from core.design.studio import studio
    return {"projects": studio.list_projects()}


@app.post("/api/design/projects")
async def design_new_project(request: Request):
    from core.design.studio import studio
    b = await request.json()
    return studio.create(str(b.get("title") or ""), b.get("fmt") if isinstance(b.get("fmt"), dict) else None,
                         str(b.get("model") or ""))


@app.get("/api/design/projects/{pid}")
async def design_project(pid: str):
    from core.design.studio import studio
    try:
        return studio.view(pid)
    except Exception as e:
        return _ag_err(e, 404)


@app.patch("/api/design/projects/{pid}")
async def design_edit_project(pid: str, request: Request):
    from core.design.studio import studio
    try:
        return studio.update(pid, await request.json())
    except Exception as e:
        return _ag_err(e)


@app.delete("/api/design/projects/{pid}")
async def design_delete_project(pid: str):
    from core.design.studio import studio
    try:
        await studio.delete(pid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/design/projects/{pid}/messages")
async def design_send(pid: str, request: Request):
    from core.design.studio import studio
    b = await request.json()
    text = str(b.get("text") or "").strip()
    if not text:
        return _ag_err(ValueError("Write what you'd like to design."))
    try:
        return studio.send(pid, text, b.get("fmt") if isinstance(b.get("fmt"), dict) else None,
                           [str(r) for r in b.get("refs") or []][:20],
                           [a for a in b.get("atts") or [] if isinstance(a, dict)][:20])
    except Exception as e:
        return _ag_err(e)


@app.post("/api/design/projects/{pid}/stop")
async def design_stop(pid: str):
    from core.design.studio import studio
    studio.stop(pid)
    return {"ok": True}


@app.post("/api/design/projects/{pid}/upload")
async def design_upload(pid: str, request: Request, name: str = "file"):
    """Raw file body; ?name= is the original file name. The file goes on the canvas."""
    from core.design.studio import studio
    from core import attachments as _att
    try:
        p = studio.get(pid)
    except Exception as e:
        return _ag_err(e, 404)
    folder = studio.files_dir(pid, "uploads")
    safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(name or "file"))[-90:] or "file"
    path = os.path.join(folder, safe)
    if os.path.exists(path):
        base, ext = os.path.splitext(safe)
        path = os.path.join(folder, f"{base}-{uuid.uuid4().hex[:4]}{ext}")
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > _att.MAX_UPLOAD:
                    raise ValueError("too big")
                f.write(chunk)
    except ValueError:
        try:
            os.remove(path)
        except OSError:
            pass
        return JSONResponse({"error": "Files can be up to 200 MB."}, status_code=413)
    if not studio.rows.get(pid):
        studio.new_row(p, "Uploads")
    item = await asyncio.to_thread(studio.add_file, p, path, os.path.splitext(name)[0][:60], "uploads")
    return item


@app.post("/api/design/projects/{pid}/brand/business")
async def design_business_brand(pid: str, request: Request):
    """Fill the brand kit from a Business Builder business ({biz}: id, "" = the active one)."""
    from core.design.studio import studio
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        return {"brand": await asyncio.to_thread(studio.use_business_brand, pid, str(body.get("biz") or ""))}
    except KeyError as e:
        return JSONResponse({"error": str(e).strip("'")}, status_code=404)
    except Exception as e:
        return _ag_err(e)


@app.post("/api/design/projects/{pid}/items/{iid}/business")
async def design_item_to_business(pid: str, iid: str, request: Request):
    """Save a finished canvas item into a business's Library."""
    from core.design.studio import studio
    from core import business_context as bc
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        p = studio.get(pid)
    except Exception as e:
        return _ag_err(e, 404)
    it = studio.item(p, iid)
    if not it or it.get("status", "ready") != "ready" or not it.get("path") or not os.path.exists(it["path"]):
        return JSONResponse({"error": "That item isn't finished yet."}, status_code=400)
    res = await bc.send_to_business("file", {"path": it["path"], "title": it.get("title") or ""},
                                    biz=str(body.get("biz") or ""), actor="design")
    return res if res.get("ok") else JSONResponse(res, status_code=400)


@app.post("/api/design/projects/{pid}/items/move")
async def design_move_items(pid: str, request: Request):
    from core.design.studio import studio
    try:
        studio.move_items(pid, (await request.json()).get("moves") or [])
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.delete("/api/design/projects/{pid}/items/{iid}")
async def design_delete_item(pid: str, iid: str):
    from core.design.studio import studio
    try:
        studio.delete_item(pid, iid)
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.post("/api/design/cards/{cid}")
async def design_card(cid: str, request: Request):
    from core.design.studio import studio
    try:
        studio.answer(cid, await request.json())
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.get("/api/design/files/{pid}/{rel:path}")
async def design_file(pid: str, rel: str, download: int = 0):
    from fastapi.responses import FileResponse
    from core.design.studio import studio
    path = studio.resolve_file(pid, rel)
    if not path:
        raise HTTPException(status_code=404)
    if download:
        return FileResponse(path, filename=os.path.basename(path))
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@app.get("/api/design/projects/{pid}/items/{iid}/file")
async def design_item_file(pid: str, iid: str, download: int = 0):
    """An item's file wherever the studio stored it (big renders can live on another drive)."""
    from fastapi.responses import FileResponse
    from core.design.studio import studio
    try:
        it = studio.item(studio.get(pid), iid)
    except Exception:
        it = None
    if not it or not it.get("path") or not os.path.isfile(it["path"]):
        raise HTTPException(status_code=404)
    return FileResponse(it["path"], filename=os.path.basename(it["path"]) if download else None)


@app.post("/api/design/projects/{pid}/reveal")
async def design_reveal(pid: str, request: Request):
    """Show a project file (or the project folder) in Explorer."""
    from core.design.studio import studio
    b = await request.json()
    rel = str(b.get("rel") or "")
    path = studio.resolve_file(pid, rel) if rel else None
    try:
        from utils import osutil
        if path:
            osutil.reveal_path(path)
        else:
            osutil.open_path(studio.files_dir(pid))
        return {"ok": True}
    except Exception as e:
        return _ag_err(e)


@app.websocket("/ws/design")
async def ws_design(websocket: WebSocket):
    from core.design.studio import studio
    await websocket.accept()
    studio.clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        studio.clients.discard(websocket)


# ══════════════════════════════════════════════════════════════════════
# Canto Notebook — source-grounded study notebooks (core/notebook/)
# ══════════════════════════════════════════════════════════════════════
def _nb():
    from core.notebook.store import notebooks
    return notebooks


async def _nb_json(request: Request) -> dict:
    try:
        d = await request.json()
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


@app.get("/api/notebooks/meta")
async def nb_meta():
    from core.notebook import studio as G, sources as S
    from core.notebook.infographic import STYLES as IS
    from core.notebook.exports import DECK_THEMES
    return {"languages": G.LANGS, "accept": S.ACCEPT, "kinds": G.KINDS,
            "reports": {k: {"title": v[0], "description": v[1]} for k, v in G.REPORTS.items()},
            "video_styles": list(G.VIDEO_STYLES), "infographic_styles": {k: v[0] for k, v in IS.items()},
            "deck_themes": list(DECK_THEMES), "max_sources": 50}


@app.get("/api/notebooks")
async def nb_list():
    return {"notebooks": _nb().list()}


@app.post("/api/notebooks")
async def nb_create(request: Request):
    d = await _nb_json(request)
    nb = _nb().create(str(d.get("title") or ""), str(d.get("emoji") or ""))
    return _nb().view(nb["id"])


@app.get("/api/notebooks/{nid}")
async def nb_get(nid: str):
    try:
        return _nb().view(nid)
    except KeyError as e:
        return _ag_err(e, 404)


@app.patch("/api/notebooks/{nid}")
async def nb_patch(nid: str, request: Request):
    try:
        return _nb().update(nid, await _nb_json(request))
    except KeyError as e:
        return _ag_err(e, 404)


@app.delete("/api/notebooks/{nid}")
async def nb_delete(nid: str):
    try:
        _nb().delete(nid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


@app.get("/api/notebooks/{nid}/export")
async def nb_export(nid: str):
    from core.notebook import exports as X
    try:
        nb = _nb().get(nid)
    except KeyError as e:
        return _ag_err(e, 404)
    md = X.notebook_md(nb, lambda s: _nb().source_text(nb, s))
    return Response(md.encode("utf-8"), media_type="text/markdown",
                    headers={"Content-Disposition": f'attachment; filename="{X.safe_name(nb["title"])}.md"'})


# ── sources ──
@app.post("/api/notebooks/{nid}/sources/upload")
async def nb_upload(nid: str, request: Request, name: str = "file"):
    from core import attachments as _att
    try:
        _nb().get(nid)
    except KeyError as e:
        return _ag_err(e, 404)
    folder = _nb().files_dir(nid, "uploads")
    safe = re.sub(r"[^\w.\-]+", "_", os.path.basename(name or "file"))[-90:] or "file"
    path = os.path.join(folder, safe)
    if os.path.exists(path):
        base, ext = os.path.splitext(safe)
        path = os.path.join(folder, f"{base}-{uuid.uuid4().hex[:4]}{ext}")
    size = 0
    try:
        with open(path, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > _att.MAX_UPLOAD:
                    raise ValueError("too big")
                f.write(chunk)
    except ValueError:
        try:
            os.remove(path)
        except OSError:
            pass
        return JSONResponse({"error": "Files can be up to 200 MB."}, status_code=413)
    try:
        return _nb().add_file(nid, path, name)
    except ValueError as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/sources/url")
async def nb_add_url(nid: str, request: Request):
    d = await _nb_json(request)
    urls = [u.strip() for u in re.split(r"[\s,]+", str(d.get("url") or d.get("urls") or "")) if u.strip()]
    if not urls:
        return _ag_err(ValueError("Paste a link first."))
    out = []
    try:
        for u in urls[:20]:
            out.append(_nb().add_url(nid, u))
    except ValueError as e:
        if not out:
            return _ag_err(e)
    except KeyError as e:
        return _ag_err(e, 404)
    return {"sources": out}


@app.post("/api/notebooks/{nid}/sources/text")
async def nb_add_text(nid: str, request: Request):
    d = await _nb_json(request)
    try:
        return _nb().add_text(nid, str(d.get("text") or ""), str(d.get("title") or ""))
    except (ValueError, KeyError) as e:
        return _ag_err(e)


# Add your business: Business Builder data as notebook sources (core/notebook/business.py)
@app.get("/api/notebook-business/{biz_id}/packs")
async def nb_business_packs(biz_id: str):
    from core.notebook import business as B
    try:
        return {"packs": await asyncio.to_thread(B.available, biz_id)}
    except KeyError as e:
        return _ag_err(e, 404)


@app.post("/api/notebooks/{nid}/sources/business")
async def nb_add_business(nid: str, request: Request):
    d = await _nb_json(request)
    packs = d.get("packs") if isinstance(d.get("packs"), list) else []
    try:
        added = _nb().add_business(nid, str(d.get("biz") or ""), [str(p) for p in packs])
        return {"sources": added}
    except KeyError as e:
        return _ag_err(e, 404)
    except ValueError as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/sources/{sid}/sync")
async def nb_sync_source(nid: str, sid: str):
    try:
        return _nb().sync_source(nid, sid)
    except KeyError as e:
        return _ag_err(e, 404)
    except ValueError as e:
        return _ag_err(e)


@app.get("/api/notebooks/{nid}/sources/{sid}")
async def nb_source(nid: str, sid: str):
    try:
        nb = _nb().get(nid)
        s = _nb().source(nb, sid)
    except KeyError as e:
        return _ag_err(e, 404)
    return {**_nb().source_view(s), "text": _nb().source_text(nb, s)}


@app.patch("/api/notebooks/{nid}/sources/{sid}")
async def nb_source_patch(nid: str, sid: str, request: Request):
    try:
        return _nb().update_source(nid, sid, await _nb_json(request))
    except KeyError as e:
        return _ag_err(e, 404)


@app.post("/api/notebooks/{nid}/sources/select")
async def nb_source_select(nid: str, request: Request):
    d = await _nb_json(request)
    try:
        _nb().set_all_enabled(nid, bool(d.get("enabled", True)))
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


@app.delete("/api/notebooks/{nid}/sources/{sid}")
async def nb_source_delete(nid: str, sid: str):
    try:
        _nb().delete_source(nid, sid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


# ── discover (Fast / Deep Research) ──
@app.post("/api/notebooks/{nid}/research")
async def nb_research(nid: str, request: Request):
    from core.notebook import research
    d = await _nb_json(request)
    try:
        return research.start(nid, str(d.get("query") or ""), str(d.get("mode") or "fast"))
    except (ValueError, KeyError) as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/research/import")
async def nb_research_import(nid: str, request: Request):
    from core.notebook import research
    d = await _nb_json(request)
    try:
        return {"sources": research.import_results(nid, [str(u) for u in d.get("urls") or []],
                                                   bool(d.get("report", True)))}
    except (ValueError, KeyError) as e:
        return _ag_err(e)


@app.delete("/api/notebooks/{nid}/research")
async def nb_research_dismiss(nid: str):
    from core.notebook import research
    try:
        research.dismiss(nid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


# ── chat ──
@app.post("/api/notebooks/{nid}/chat")
async def nb_chat(nid: str, request: Request):
    from core.notebook import chat
    d = await _nb_json(request)
    text = str(d.get("text") or "").strip()
    if not text:
        return _ag_err(ValueError("Type a question first."))
    try:
        return await chat.ask(nid, text)
    except (ValueError, KeyError) as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/chat/stop")
async def nb_chat_stop(nid: str):
    from core.notebook import chat
    chat.stop(nid)
    return {"ok": True}


@app.delete("/api/notebooks/{nid}/chat")
async def nb_chat_clear(nid: str):
    try:
        _nb().clear_chat(nid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


# ── notes ──
@app.post("/api/notebooks/{nid}/notes")
async def nb_note_add(nid: str, request: Request):
    d = await _nb_json(request)
    try:
        meta = {k: d[k] for k in ("citations", "from_message") if k in d}
        return _nb().add_note(nid, str(d.get("title") or ""), str(d.get("body") or ""),
                              "saved" if d.get("kind") == "saved" else "note", meta)
    except KeyError as e:
        return _ag_err(e, 404)


@app.patch("/api/notebooks/{nid}/notes/{noteid}")
async def nb_note_patch(nid: str, noteid: str, request: Request):
    try:
        return _nb().update_note(nid, noteid, await _nb_json(request))
    except KeyError as e:
        return _ag_err(e, 404)


@app.delete("/api/notebooks/{nid}/notes/{noteid}")
async def nb_note_delete(nid: str, noteid: str):
    try:
        _nb().delete_note(nid, noteid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


@app.post("/api/notebooks/{nid}/notes/{noteid}/to-source")
async def nb_note_source(nid: str, noteid: str):
    try:
        return _nb().note_to_source(nid, noteid)
    except (ValueError, KeyError) as e:
        return _ag_err(e)


# ── studio ──
@app.post("/api/notebooks/{nid}/studio")
async def nb_studio_new(nid: str, request: Request):
    from core.notebook import studio as G
    d = await _nb_json(request)
    try:
        return G.create(nid, str(d.get("type") or ""), d.get("options") or {})
    except (ValueError, KeyError) as e:
        return _ag_err(e)


@app.get("/api/notebooks/{nid}/studio/report-ideas")
async def nb_report_ideas(nid: str):
    from core.notebook import studio as G
    try:
        return {"suggestions": await G.suggest_reports(nid)}
    except Exception as e:
        return {"suggestions": [], "error": str(e)[:200]}


@app.patch("/api/notebooks/{nid}/studio/{iid}")
async def nb_studio_patch(nid: str, iid: str, request: Request):
    try:
        return _nb().update_item(nid, iid, await _nb_json(request))
    except KeyError as e:
        return _ag_err(e, 404)


@app.delete("/api/notebooks/{nid}/studio/{iid}")
async def nb_studio_delete(nid: str, iid: str):
    try:
        _nb().delete_item(nid, iid)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


@app.post("/api/notebooks/{nid}/studio/{iid}/join")
async def nb_audio_join(nid: str, iid: str, request: Request):
    from core.notebook import studio as G
    d = await _nb_json(request)
    q = str(d.get("question") or "").strip()
    if not q:
        return _ag_err(ValueError("Ask the hosts something first."))
    try:
        return await G.join(nid, iid, q, float(d.get("at") or 0))
    except Exception as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/studio/{iid}/revise")
async def nb_slide_revise(nid: str, iid: str, request: Request):
    from core.notebook import studio as G
    d = await _nb_json(request)
    try:
        return await G.revise_slide(nid, iid, int(d.get("index", 0)), str(d.get("feedback") or "").strip() or "Improve it")
    except Exception as e:
        return _ag_err(e)


@app.get("/api/notebooks/{nid}/studio/{iid}/deck")
async def nb_deck(nid: str, iid: str, theme: str = "", viewer: int = 1):
    from core.notebook import exports as X
    try:
        it = _nb().item(_nb().get(nid), iid)
    except KeyError:
        raise HTTPException(status_code=404)
    data = it.get("data") or {}
    return HTMLResponse(X.deck_html(data, theme or data.get("theme") or "paper", viewer=bool(viewer)),
                        headers={"Cache-Control": "no-cache"})


@app.get("/api/notebooks/{nid}/studio/{iid}/media")
async def nb_media(nid: str, iid: str):
    from fastapi.responses import FileResponse
    try:
        it = _nb().item(_nb().get(nid), iid)
    except KeyError:
        raise HTTPException(status_code=404)
    p = it.get("media_path")
    if not p or not os.path.isfile(p):
        raise HTTPException(status_code=404)
    return FileResponse(p)


@app.get("/api/notebooks/{nid}/studio/{iid}/export")
async def nb_studio_export(nid: str, iid: str, fmt: str = "md", theme: str = ""):
    from fastapi.responses import FileResponse
    from core.notebook import exports as X
    try:
        nb = _nb().get(nid)
        it = _nb().item(nb, iid)
    except KeyError:
        raise HTTPException(status_code=404)
    data = it.get("data") or {}
    name = X.safe_name(it["title"])
    out_dir = _nb().files_dir(nid, "studio", iid)
    dl = lambda p, n: FileResponse(p, filename=n)                 # noqa: E731
    try:
        if it["type"] == "slides":
            th = theme or data.get("theme") or "paper"
            if fmt == "pptx":
                return dl(await asyncio.to_thread(X.deck_pptx, data, th, os.path.join(out_dir, "deck.pptx")), f"{name}.pptx")
            return dl(await X.deck_pdf(data, th, os.path.join(out_dir, "deck.pdf")), f"{name}.pdf")
        if it["type"] == "report":
            md = data.get("markdown", "")
            if fmt == "docx":
                return dl(await asyncio.to_thread(X.md_docx, it["title"], md, os.path.join(out_dir, "report.docx")), f"{name}.docx")
            if fmt == "pdf":
                from skills.pdf_render import render_pdf
                p = os.path.join(out_dir, "report.pdf")
                await render_pdf(X.report_html(it["title"], md), p)
                return dl(p, f"{name}.pdf")
            return Response(md.encode("utf-8"), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="{name}.md"'})
        if it["type"] == "table":
            if fmt == "xlsx":
                return dl(await asyncio.to_thread(X.to_xlsx, it["title"], data["columns"], data["rows"],
                                                  os.path.join(out_dir, "table.xlsx")), f"{name}.xlsx")
            return Response(X.to_csv(data["columns"], data["rows"]), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        if it["type"] == "flashcards":
            rows = [[c["front"], c["back"]] for c in data.get("cards", [])]
            return Response(X.to_csv(["Front", "Back"], rows), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{name} (Anki).csv"'})
        if it["type"] == "quiz":
            rows = [[q["q"], *q["options"], q["options"][q["answer"]], q.get("hint", "")] for q in data.get("questions", [])]
            return Response(X.to_csv(["Question", "A", "B", "C", "D", "Answer", "Hint"], rows), media_type="text/csv",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        if it["type"] == "mindmap":
            def walk(n, d=0):
                return ["  " * d + "- " + n["title"]] + [x for c in n.get("children", []) for x in walk(c, d + 1)]
            md = "\n".join(walk(data.get("root") or {"title": it["title"], "children": []}))
            return Response(md.encode("utf-8"), media_type="text/markdown",
                            headers={"Content-Disposition": f'attachment; filename="{name}.md"'})
        if it["type"] in ("audio", "video", "infographic"):
            p = it.get("media_path") or (_nb().resolve_file(nid, it["file"].split(f"/api/notebooks/{nid}/files/", 1)[-1])
                                         if it.get("file") else None)
            if p:
                return dl(p, f"{name}{os.path.splitext(p)[1]}")
    except Exception as e:
        log.exception("[NOTEBOOK] export failed")
        return _ag_err(e, 500)
    raise HTTPException(status_code=404)


@app.get("/api/notebooks/{nid}/files/{rel:path}")
async def nb_file(nid: str, rel: str, download: int = 0):
    from fastapi.responses import FileResponse
    path = _nb().resolve_file(nid, rel)
    if not path:
        raise HTTPException(status_code=404)
    if download:
        return FileResponse(path, filename=os.path.basename(path))
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


# ── phase 2: exams, progress, sharing ──
@app.post("/api/notebooks/{nid}/studio/{iid}/mark")
async def nb_exam_mark(nid: str, iid: str, request: Request):
    from core.notebook import exam
    d = await _nb_json(request)
    try:
        return await exam.mark_exam(nid, iid, d.get("answers") or [], int(d.get("seconds") or 0))
    except Exception as e:
        return _ag_err(e)


@app.post("/api/notebooks/{nid}/progress")
async def nb_progress(nid: str, request: Request):
    d = await _nb_json(request)
    try:
        nb = _nb().get(nid)
        _nb().record_progress(nb, [r for r in (d.get("results") or []) if isinstance(r, dict)][:200],
                              source=str(d.get("source") or "")[:20])
        return {"progress": nb.get("progress"), "weak": _nb().weak_topics(nb)}
    except KeyError as e:
        return _ag_err(e, 404)


@app.delete("/api/notebooks/{nid}/progress")
async def nb_progress_reset(nid: str):
    try:
        nb = _nb().get(nid)
        nb["progress"] = {"topics": {}}
        _nb().save(nb)
        return {"ok": True}
    except KeyError as e:
        return _ag_err(e, 404)


@app.get("/api/notebooks/{nid}/package")
async def nb_package(nid: str):
    from fastapi.responses import FileResponse
    from core.notebook import exports as X
    try:
        nb = _nb().get(nid)
        path = await asyncio.to_thread(_nb().package, nid)
    except KeyError as e:
        return _ag_err(e, 404)
    return FileResponse(path, filename=f"{X.safe_name(nb['title'])}.cantonb", media_type="application/zip")


@app.get("/api/notebooks/{nid}/studypack")
async def nb_studypack(nid: str):
    from core.notebook import exports as X, studypack
    try:
        nb = _nb().get(nid)
    except KeyError as e:
        return _ag_err(e, 404)
    return Response(studypack.build(nb).encode("utf-8"), media_type="text/html",
                    headers={"Content-Disposition": f'attachment; filename="{X.safe_name(nb["title"])} - study pack.html"'})


@app.post("/api/notebooks/import")
async def nb_import(request: Request):
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), f"nbimport-{uuid.uuid4().hex[:8]}.zip")
    if os.path.isdir("D:\\"):
        os.makedirs("D:\\tmp-pip", exist_ok=True)
        tmp = os.path.join("D:\\tmp-pip", os.path.basename(tmp))
    size = 0
    try:
        with open(tmp, "wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > 1024 * 1024 * 1024:
                    raise ValueError("That file is too big to import.")
                f.write(chunk)
        nb = await asyncio.to_thread(_nb().import_package, tmp)
        return _nb().summary(nb)
    except Exception as e:
        msg = str(e) if isinstance(e, ValueError) else "That file couldn't be imported — is it a .cantonb notebook file?"
        return _ag_err(ValueError(msg))
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


@app.websocket("/ws/notebook")
async def ws_notebook(websocket: WebSocket):
    await websocket.accept()
    _nb().load()
    _nb().clients.add(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        _nb().clients.discard(websocket)


# "/" opens the app, so a browser pointed at the backend never sees a blank page.
@app.get("/", include_in_schema=False)
async def _root(request: Request):
    from fastapi.responses import RedirectResponse
    q = request.url.query
    return RedirectResponse("/hud/app.html" + (f"?{q}" if q else ""))


# Bind to loopback by default: the HUD only ever connects to 127.0.0.1, and a
# loopback bind never triggers the Windows Firewall "allow access?" prompt that
# stalled/broke the very first launch. Set CANTO_WEB_HOST=0.0.0.0 (e.g. in
# .env) only if you need casting from another device on your network.
_WEB_HOST = os.getenv("CANTO_WEB_HOST", "127.0.0.1")


def run_web_server():
    """Runs uvicorn in the current thread."""
    uvicorn.run(app, host=_WEB_HOST, port=BACKEND_PORT, log_level="error")

async def start_web_server_async(orchestrator):
    """Starts the FastAPI server in an asyncio task."""
    set_orchestrator(orchestrator)
    uvicorn_config = uvicorn.Config(app, host=_WEB_HOST, port=BACKEND_PORT, log_level="error")
    server = uvicorn.Server(uvicorn_config)
    
    # Store server on orchestrator for graceful shutdown
    orchestrator._web_server = server
    
    # We wrap the serve() in a task that catches CancelledError to avoid console noise
    async def serve_with_suppression():
        global SERVER_BIND_FAILED
        try:
            await server.serve()
        except asyncio.CancelledError:
            pass # Suppress standard uvicorn cancellation noise
        except SystemExit:
            # uvicorn sys.exit(1)s when the port is taken. Flag it so the
            # launcher fails fast with a real message instead of hanging and
            # then quietly using whatever else is listening on 5000.
            SERVER_BIND_FAILED = True
            print(f"[CantoWork WEB] Could not bind {_WEB_HOST}:{BACKEND_PORT} — "
                  "the port is already in use by another process.")
            
    asyncio.create_task(serve_with_suppression())


    local_ip = _get_local_ip()
    print(f"[CantoWork WEB] Backend API running on port {BACKEND_PORT}")
    print(f"[CantoWork CAST] Cast available at http://{local_ip}:{BACKEND_PORT}/cast/display/{{session_id}}")

