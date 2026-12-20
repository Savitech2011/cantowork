"""
CantoWork Engine — MCP servers (the open Model Context Protocol)

Plugins (Composio) stay the way CantoWork works inside apps such as Gmail,
GitHub or Slack. MCP fills the gaps Plugins can't reach: tools that run on the
user's own computer (databases, Docker, browsers, the project's services),
live library docs, and private or company servers. Both agents — CantoWork
and CantoCode — use this one hub, so a server added in one is there in the
other.

  config    <data>/mcp/servers.json for every project, plus a project's own
            .cantocode/mcp.json or .mcp.json — the common "mcpServers" format
            tool READMEs publish, so their snippets paste in unchanged:
              {"mcpServers": {"docs": {"command": "npx", "args": ["-y", "pkg"],
                                       "env": {"API_KEY": "${DOCS_API_KEY}"}},
                              "remote": {"url": "https://…/mcp",
                                         "headers": {"Authorization": "Bearer ${TOKEN}"}}}}
  keys      ${NAME} placeholders are filled from the key store (encrypted with
            Windows DPAPI, never shown to the model) or the environment. A
            missing key makes the agent show a secure key card to the user.
  servers   local servers run as child processes (stdio); remote ones are
            reached over streamable HTTP (SSE as a fallback). A server starts
            on first use, is shared by every chat, restarts after a crash and
            stops when the app closes. Its tool list is cached on disk so the
            agents know a server's tools without starting it.
  trust     servers from a project's own config run programs the repository
            chose, so they only start after the user approves that exact
            config once.
  registry  the official MCP registry is searched to find and add servers.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

REGISTRY = "https://registry.modelcontextprotocol.io/v0/servers"
START_TIMEOUT = 150          # first start of an npx/uvx server downloads it
CALL_TIMEOUT = 180
DIRECT_TOOL_LIMIT = 40       # CantoCode lists tools directly up to this many
PROJECT_FILES = (".cantocode/mcp.json", ".mcp.json")
PLACEHOLDER = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
FAKE_VALUE = re.compile(r"^(<[^>]+>|your[_-].*|YOUR[_-].*|xxx+|\.\.\.|changeme|sk-\.\.\.)$")


def root() -> Path:
    d = Path(get_data_dir()) / "mcp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", (name or "").lower()).strip("-")
    return s[:40] or "server"


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


# ── keys: encrypted at rest, never handed to the model ───────────────────
def _protect(data: bytes, unprotect: bool = False) -> bytes:
    """DPAPI on Windows, a Keychain-held key on macOS. Keys saved by older
    non-Windows builds were plain base64; those still read."""
    from utils import osutil
    if unprotect:
        out = osutil.unprotect(data)
        if out is None and not osutil.IS_WIN:
            try:
                return base64.b64decode(data, validate=True)
            except Exception:
                pass
    else:
        out = osutil.protect(data)
    if out is None:
        raise OSError("couldn't encrypt/decrypt the key")
    return out


class Keys:
    def __init__(self):
        self.path = root() / "keys.json"

    def _all(self) -> dict:
        return _read_json(self.path, {})

    def get(self, name: str) -> str | None:
        raw = self._all().get(name)
        if raw:
            try:
                return _protect(base64.b64decode(raw), unprotect=True).decode("utf-8")
            except Exception:
                return None
        return os.environ.get(name) or None

    def set(self, name: str, value: str):
        data = self._all()
        data[name] = base64.b64encode(_protect(value.encode("utf-8"))).decode()
        _write_json(self.path, data)

    def delete(self, name: str):
        data = self._all()
        if data.pop(name, None) is not None:
            _write_json(self.path, data)

    def names(self) -> list[str]:
        return sorted(self._all())


keys = Keys()


def placeholders(cfg: dict) -> list[str]:
    text = json.dumps({k: cfg.get(k) for k in ("command", "args", "env", "url", "headers")})
    return sorted(set(PLACEHOLDER.findall(text)))


def missing_keys(cfg: dict) -> list[str]:
    optional = set(cfg.get("optional_keys") or [])
    return [n for n in placeholders(cfg) if not keys.get(n) and n not in optional]


def _drop_empty(values: dict, original: dict) -> dict:
    """Optional keys the user didn't give are left out entirely."""
    return {k: v for k, v in values.items() if v.strip() or not PLACEHOLDER.search(str(original.get(k, "")))}


def _fill(value: Any) -> Any:
    if isinstance(value, str):
        return PLACEHOLDER.sub(lambda m: keys.get(m.group(1)) or "", value)
    if isinstance(value, list):
        return [_fill(v) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v) for k, v in value.items()}
    return value


def normalize_config(name: str, cfg: dict) -> dict:
    """Clean a pasted server config: placeholder-looking values ("<YOUR_KEY>",
    "your-api-key") become ${KEY} so the user is asked for the real value."""
    cfg = {k: v for k, v in dict(cfg or {}).items() if k in (
        "command", "args", "env", "cwd", "url", "headers", "type", "transport", "disabled", "description",
        "timeout", "optional_keys")}
    if not cfg.get("command") and not cfg.get("url"):
        raise RuntimeError("A server needs a `command` (local) or a `url` (remote).")
    for part in ("env", "headers"):
        vals = dict(cfg.get(part) or {})
        for k, v in vals.items():
            v = str(v)
            if FAKE_VALUE.match(v.strip()):
                vals[k] = "${" + re.sub(r"[^A-Z0-9_]", "_", f"{slug(name)}_{k}".upper()) + "}"
            elif part == "headers" and re.match(r"^(Bearer|Token)\s+(<[^>]+>|your.*|YOUR.*)$", v, re.I):
                vals[k] = v.split()[0] + " ${" + re.sub(r"[^A-Z0-9_]", "_", f"{slug(name)}_TOKEN".upper()) + "}"
            else:
                vals[k] = v
        if vals:
            cfg[part] = vals
    if cfg.get("args") is not None:
        cfg["args"] = [str(a) for a in cfg["args"]]
    return cfg


def fingerprint(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:24]


def tool_id(server: str, tool: str) -> str:
    """The name a server tool gets when it is listed to a model directly."""
    return ("mcp__" + re.sub(r"[^A-Za-z0-9_-]", "_", server) + "__" + re.sub(r"[^A-Za-z0-9_-]", "_", tool))[:64]


# ── one server connection ────────────────────────────────────────────────
@dataclass
class Server:
    key: str                     # scope:name (+ project for project servers)
    name: str
    scope: str                   # user | project
    config: dict
    project: str = ""
    status: str = "stopped"      # stopped | starting | ready | error
    error: str = ""
    session: Any = None
    tools: list[dict] = field(default_factory=list)
    info: dict = field(default_factory=dict)
    _task: asyncio.Task | None = None
    _stop: asyncio.Event | None = None
    _ready: asyncio.Event | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    started_at: float = 0.0
    calls: int = 0

    @property
    def transport(self) -> str:
        return "http" if self.config.get("url") else "stdio"

    def log_path(self) -> Path:
        d = root() / "logs"
        d.mkdir(exist_ok=True)
        return d / f"{slug(self.name)}.log"

    async def start(self):
        async with self._lock:
            if self.status == "ready" and self._task and not self._task.done():
                return
            need = missing_keys(self.config)
            if need:
                self.status, self.error = "error", "missing keys: " + ", ".join(need)
                raise MissingKeys(self.name, need)
            self.status, self.error = "starting", ""
            self._stop, self._ready = asyncio.Event(), asyncio.Event()
            self._task = asyncio.create_task(self._run(), name=f"mcp:{self.key}")
            try:
                await asyncio.wait_for(self._ready.wait(),
                                       timeout=float(self.config.get("timeout") or START_TIMEOUT))
            except asyncio.TimeoutError:
                self._stop.set()
                self.status, self.error = "error", f"didn't start within {START_TIMEOUT}s"
            if self.status != "ready":
                raise RuntimeError(f"MCP server '{self.name}' couldn't start: {self.error or 'unknown error'}. "
                                   f"Its log: {self.log_path()}")

    async def _run(self):
        """Owns the connection for its whole life (the SDK's streams must be
        opened and closed in the same task)."""
        from mcp import ClientSession
        try:
            async with contextlib.AsyncExitStack() as stack:
                if self.transport == "stdio":
                    from mcp.client.stdio import StdioServerParameters, stdio_client
                    cfg = _fill(self.config)
                    cmd = cfg["command"]
                    resolved = shutil.which(cmd) or next((shutil.which(cmd + e) for e in (".cmd", ".exe", ".bat")
                                                          if shutil.which(cmd + e)), None)
                    if not resolved and not os.path.isfile(cmd):
                        raise RuntimeError(f"'{cmd}' isn't installed (not on PATH). Install it first "
                                           "(e.g. Node.js for npx, uv for uvx).")
                    errlog = stack.enter_context(open(self.log_path(), "a", encoding="utf-8", errors="replace"))
                    errlog.write(f"\n--- {time.strftime('%Y-%m-%d %H:%M:%S')} starting {cmd} {cfg.get('args')}\n")
                    errlog.flush()
                    env = _drop_empty({k: str(v) for k, v in (cfg.get("env") or {}).items()},
                                      self.config.get("env") or {})
                    cwd = cfg.get("cwd") or self.project or None
                    params = StdioServerParameters(command=resolved or cmd, args=cfg.get("args") or [],
                                                   env=_child_env(env), cwd=cwd if cwd and os.path.isdir(cwd) else None,
                                                   encoding_error_handler="replace")
                    read, write = await stack.enter_async_context(stdio_client(params, errlog=errlog))
                else:
                    cfg = _fill(self.config)
                    headers = _drop_empty({k: str(v) for k, v in (cfg.get("headers") or {}).items()},
                                          self.config.get("headers") or {})
                    kind = str(cfg.get("type") or cfg.get("transport") or "").lower()
                    if kind == "sse" or cfg["url"].rstrip("/").endswith("/sse"):
                        from mcp.client.sse import sse_client
                        read, write = await stack.enter_async_context(sse_client(cfg["url"], headers=headers))
                    else:
                        from mcp.client.streamable_http import streamablehttp_client
                        read, write, _ = await stack.enter_async_context(
                            streamablehttp_client(cfg["url"], headers=headers, timeout=30))
                session = await stack.enter_async_context(ClientSession(read, write))
                init = await session.initialize()
                self.info = {"server": getattr(init.serverInfo, "name", ""),
                             "version": getattr(init.serverInfo, "version", ""),
                             "instructions": (getattr(init, "instructions", None) or "")[:2000],
                             "resources": bool(getattr(init.capabilities, "resources", None)),
                             "prompts": bool(getattr(init.capabilities, "prompts", None))}
                self.session = session
                self.tools = await self._list_tools()
                hub.cache_tools(self)
                self.status, self.started_at = "ready", time.time()
                self._ready.set()
                await self._stop.wait()
        except BaseException as e:            # noqa: BLE001 — report every failure to the caller
            msg = _root_error(e)
            if not isinstance(e, asyncio.CancelledError):
                log.warning("[MCP] %s stopped: %s", self.name, msg)
            self.status = "error" if not (self._stop and self._stop.is_set()) else "stopped"
            self.error = msg if self.status == "error" else ""
        finally:
            self.session = None
            if self.status == "ready":
                self.status = "stopped"
            if self._ready:
                self._ready.set()

    async def _list_tools(self) -> list[dict]:
        out, cursor = [], None
        while True:
            res = await self.session.list_tools(cursor) if cursor else await self.session.list_tools()
            for t in res.tools:
                ann = getattr(t, "annotations", None)
                out.append({"name": t.name, "description": (t.description or "")[:1200],
                            "input_schema": t.inputSchema or {"type": "object", "properties": {}},
                            "read_only": bool(getattr(ann, "readOnlyHint", False)) if ann else False,
                            "destructive": bool(getattr(ann, "destructiveHint", False)) if ann else False,
                            "title": (getattr(ann, "title", None) if ann else None) or getattr(t, "title", None) or ""})
            cursor = getattr(res, "nextCursor", None)
            if not cursor or len(out) > 500:
                return out

    async def stop(self):
        if self._stop:
            self._stop.set()
        if self._task and not self._task.done():
            try:
                await asyncio.wait_for(asyncio.shield(self._task), timeout=8)
            except BaseException:
                self._task.cancel()
        self.status = "stopped"
        self.session = None

    async def ensure(self):
        if self.status != "ready" or not self.session or (self._task and self._task.done()):
            await self.start()

    async def call(self, tool: str, arguments: dict) -> Any:
        await self.ensure()
        from datetime import timedelta
        self.calls += 1
        try:
            return await asyncio.wait_for(self.session.call_tool(tool, arguments or {},
                                                                 read_timeout_seconds=timedelta(seconds=CALL_TIMEOUT)),
                                          timeout=CALL_TIMEOUT + 10)
        except (asyncio.TimeoutError, TimeoutError):
            raise RuntimeError(f"{self.name} › {tool} didn't answer within {CALL_TIMEOUT}s.")
        except Exception as e:
            if self._task and self._task.done():      # the server died: one restart, then retry
                await self.start()
                return await self.session.call_tool(tool, arguments or {})
            raise RuntimeError(f"{self.name} › {tool} failed: {_root_error(e)}")


class MissingKeys(RuntimeError):
    def __init__(self, server: str, names: list[str]):
        self.server, self.names = server, names
        super().__init__(f"MCP server '{server}' needs {', '.join(names)}. Ask the user for "
                         f"{'it' if len(names) == 1 else 'them'} with mcp action='set_key' (a secure card — "
                         "never ask for keys in chat).")


def _child_env(extra: dict) -> dict:
    """The SDK's minimal safe environment + the server's own variables: the
    user's other API keys are never passed to third-party servers."""
    from mcp.client.stdio import get_default_environment
    env = get_default_environment()
    for k in ("LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA", "SystemDrive", "COMSPEC", "PATHEXT", "TMP",
              "TEMP", "NODE_PATH", "npm_config_cache", "UV_CACHE_DIR"):
        if os.environ.get(k) and k not in env:
            env[k] = os.environ[k]
    env.update(extra)
    return env


def _root_error(e: BaseException) -> str:
    while isinstance(e, BaseExceptionGroup) and e.exceptions:
        e = e.exceptions[0]
    text = str(e) or type(e).__name__
    return f"{type(e).__name__}: {text}"[:400] if text != type(e).__name__ else text


# ── the hub ──────────────────────────────────────────────────────────────
class Hub:
    def __init__(self):
        self.user_path = root() / "servers.json"
        self.state_path = root() / "state.json"
        self.servers: dict[str, Server] = {}
        self.on_change: list[Callable[[], Any]] = []

    # config ------------------------------------------------------------
    def _state(self) -> dict:
        st = _read_json(self.state_path, {})
        st.setdefault("trusted", [])
        st.setdefault("tools", {})
        return st

    def _save_state(self, st: dict):
        _write_json(self.state_path, st)

    def user_config(self) -> dict:
        return dict((_read_json(self.user_path, {}) or {}).get("mcpServers") or {})

    def project_config(self, project: str) -> tuple[dict, str]:
        for rel in PROJECT_FILES:
            p = Path(project or "") / rel
            if project and p.is_file():
                data = _read_json(p, {})
                return dict((data or {}).get("mcpServers") or {}), str(p)
        return {}, ""

    def configs(self, project: str = "") -> list[tuple[str, str, dict]]:
        """(name, scope, config) for every server; a project server shadows a
        user server with the same name."""
        out = {}
        for name, cfg in self.user_config().items():
            out[slug(name)] = (slug(name), "user", cfg)
        for name, cfg in self.project_config(project)[0].items():
            out[slug(name)] = (slug(name), "project", cfg)
        return list(out.values())

    def _key(self, name: str, scope: str, project: str) -> str:
        return f"project:{os.path.normcase(project)}:{name}" if scope == "project" else f"user:{name}"

    def server(self, name: str, project: str = "") -> Server:
        want = slug(name)
        for n, scope, cfg in self.configs(project):
            if n != want:
                continue
            if cfg.get("disabled"):
                raise RuntimeError(f"The MCP server '{n}' is turned off. Turn it on with mcp action='enable'.")
            cfg = normalize_config(n, cfg)
            key = self._key(n, scope, project)
            srv = self.servers.get(key)
            if srv is None or fingerprint(srv.config) != fingerprint(cfg):
                if srv is not None:
                    asyncio.ensure_future(srv.stop())
                srv = Server(key, n, scope, cfg, project if scope == "project" else "")
                self.servers[key] = srv
            return srv
        names = ", ".join(n for n, _, _ in self.configs(project)) or "none"
        raise RuntimeError(f"There's no MCP server called '{name}'. Configured: {names}. Find one with "
                           "mcp action='search' and add it with action='add'.")

    def trusted(self, srv: Server) -> bool:
        return srv.scope == "user" or fingerprint(srv.config) in self._state()["trusted"]

    def trust(self, srv: Server):
        st = self._state()
        st["trusted"] = (st["trusted"] + [fingerprint(srv.config)])[-300:]
        self._save_state(st)

    def save_server(self, name: str, cfg: dict, scope: str = "user", project: str = "") -> str:
        name, cfg = slug(name), normalize_config(name, cfg)
        if scope == "project":
            if not project:
                raise RuntimeError("There's no project folder for a project server — use scope='user'.")
            path = Path(project) / PROJECT_FILES[0]
            path.parent.mkdir(parents=True, exist_ok=True)
        else:
            path = self.user_path
        data = _read_json(path, {}) or {}
        data.setdefault("mcpServers", {})[name] = cfg
        _write_json(path, data)
        if scope == "project":       # the agent added it: it is trusted
            st = self._state()
            st["trusted"] = (st["trusted"] + [fingerprint(cfg)])[-300:]
            self._save_state(st)
        self._changed()
        return str(path)

    def remove_server(self, name: str, project: str = "") -> str:
        name = slug(name)
        removed = ""
        paths = [(self.user_path, "user")]
        _, ppath = self.project_config(project)
        if ppath:
            paths.insert(0, (Path(ppath), "project"))
        for path, scope in paths:
            data = _read_json(path, {}) or {}
            if name in (data.get("mcpServers") or {}):
                data["mcpServers"].pop(name)
                _write_json(path, data)
                srv = self.servers.pop(self._key(name, scope, project), None)
                if srv:
                    asyncio.ensure_future(srv.stop())
                removed = str(path)
                break
        if not removed:
            raise RuntimeError(f"There's no MCP server called '{name}'.")
        self._changed()
        return removed

    def set_enabled(self, name: str, on: bool, project: str = ""):
        for path in ([Path(self.project_config(project)[1])] if self.project_config(project)[1] else []) + [self.user_path]:
            data = _read_json(path, {}) or {}
            cfg = (data.get("mcpServers") or {}).get(slug(name))
            if cfg is not None:
                if on:
                    cfg.pop("disabled", None)
                else:
                    cfg["disabled"] = True
                    for k, s in list(self.servers.items()):
                        if s.name == slug(name):
                            asyncio.ensure_future(s.stop())
                _write_json(path, data)
                self._changed()
                return
        raise RuntimeError(f"There's no MCP server called '{name}'.")

    def _changed(self):
        for fn in list(self.on_change):
            try:
                fn()
            except Exception:
                pass

    # tool cache ----------------------------------------------------------
    def cache_tools(self, srv: Server):
        st = self._state()
        st["tools"][fingerprint(srv.config)] = {"name": srv.name, "at": time.time(), "tools": srv.tools,
                                               "info": srv.info}
        self._save_state(st)
        self._changed()

    def known_tools(self, name: str, cfg: dict) -> list[dict]:
        try:
            fp = fingerprint(normalize_config(name, cfg))
        except RuntimeError:
            return []
        return (self._state()["tools"].get(fp) or {}).get("tools") or []

    def overview(self, project: str = "") -> list[dict]:
        out = []
        for name, scope, cfg in self.configs(project):
            try:
                norm = normalize_config(name, cfg)
            except RuntimeError as e:
                out.append({"name": name, "scope": scope, "status": "error", "error": str(e), "tools": []})
                continue
            srv = self.servers.get(self._key(name, scope, project))
            live = srv and fingerprint(srv.config) == fingerprint(norm)
            tools = srv.tools if live and srv.tools else self.known_tools(name, cfg)
            needs = missing_keys(norm)
            status = ("off" if cfg.get("disabled") else srv.status if live else "stopped")
            if scope == "project" and fingerprint(norm) not in self._state()["trusted"]:
                status = "needs approval" if status == "stopped" else status
            out.append({"name": name, "scope": scope, "status": status,
                        "error": srv.error if live else "", "transport": "http" if norm.get("url") else "stdio",
                        "target": norm.get("url") or " ".join([norm.get("command", "")] + norm.get("args", [])),
                        "description": cfg.get("description") or "", "missing_keys": needs,
                        "tools": [{"name": t["name"], "description": t["description"][:200],
                                   "read_only": t.get("read_only", False)} for t in tools]})
        return out

    async def shutdown(self):
        await asyncio.gather(*(s.stop() for s in self.servers.values()), return_exceptions=True)

    # registry ------------------------------------------------------------
    async def search_registry(self, query: str, limit: int = 8) -> list[dict]:
        import httpx
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 1]
        # The registry matches names only, so search the whole phrase and each word.
        terms = list(dict.fromkeys([query.strip()] + [w for w in words if len(w) > 2]))[:5]

        async def one(client, term):
            try:
                r = await client.get(REGISTRY, params={"search": term, "limit": 40})
                return r.json().get("servers") or [] if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                return []
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            items = [it for batch in await asyncio.gather(*(one(client, t) for t in terms)) for it in batch]
        out, seen = [], set()
        for it in items:
            s = it.get("server") or it
            meta = (it.get("_meta") or {}).get("io.modelcontextprotocol.registry/official") or {}
            if meta.get("status") not in (None, "active") or meta.get("isLatest") is False:
                continue
            name = s.get("name", "")
            if name in seen:
                continue
            seen.add(name)
            pkgs = [p for p in s.get("packages") or [] if p.get("registryType") in ("npm", "pypi")]
            remotes = [r for r in s.get("remotes") or [] if r.get("type") in ("streamable-http", "sse")]
            if not pkgs and not remotes:
                continue
            text = f"{name} {s.get('title', '')} {s.get('description', '')}".lower()
            score = sum(2 if w in name.lower() else 1 for w in words if w in text)
            official = name.split("/")[0].startswith("io.github.") and name.split("/")[0][10:].lower() in (
                (s.get("repository") or {}).get("url", "").lower())
            out.append({"id": name, "title": s.get("title") or name.split("/")[-1],
                        "description": (s.get("description") or "")[:240], "version": s.get("version", ""),
                        "repository": (s.get("repository") or {}).get("url", ""),
                        "kinds": [f"{p['registryType']} {p['identifier']}" for p in pkgs] + [f"remote {r['url']}" for r in remotes],
                        "keys": sorted({v["name"] for p in pkgs for v in p.get("environmentVariables") or []
                                        if v.get("isSecret") or v.get("isRequired")}
                                       | {h["name"] for r in remotes for h in r.get("headers") or []}),
                        "_score": score + (1 if official else 0), "_raw": s})
        out.sort(key=lambda x: -x["_score"])
        return out[:limit]

    async def from_registry(self, server_id: str) -> tuple[str, dict]:
        """A registry entry → (name, config) ready to save."""
        import httpx
        async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
            r = await client.get(REGISTRY, params={"search": server_id.split("/")[-1], "limit": 60})
            r.raise_for_status()
            items = r.json().get("servers") or []
        s = next(((it.get("server") or it) for it in items if (it.get("server") or it).get("name") == server_id), None)
        if not s:
            raise RuntimeError(f"'{server_id}' isn't in the MCP registry. Use the exact id from mcp action='search'.")
        name = slug(s.get("title") or server_id.split("/")[-1].split(".")[-1])
        prefix = re.sub(r"[^A-Z0-9_]", "_", name.upper())
        for p in s.get("packages") or []:
            kind, ident, ver = p.get("registryType"), p.get("identifier"), p.get("version")
            env, optional = {}, []
            for v in p.get("environmentVariables") or []:
                if v.get("isSecret") or v.get("isRequired"):
                    env[v["name"]] = "${" + v["name"] + "}"
                    if not v.get("isRequired"):
                        optional.append(v["name"])
                elif v.get("default") is not None:
                    env[v["name"]] = str(v["default"])
            args = [str(a.get("value") or a.get("default") or "") for a in p.get("packageArguments") or []
                    if a.get("type") == "positional" and (a.get("value") or a.get("default"))]
            if kind == "npm" and (p.get("transport") or {}).get("type", "stdio") == "stdio":
                cfg = {"command": "npx", "args": ["-y", f"{ident}@{ver}" if ver else ident] + args}
            elif kind == "pypi" and (p.get("transport") or {}).get("type", "stdio") == "stdio":
                cfg = {"command": "uvx", "args": [f"{ident}=={ver}" if ver else ident] + args}
            else:
                continue
            if env:
                cfg["env"] = env
            if optional:
                cfg["optional_keys"] = optional
            cfg["description"] = (s.get("description") or "")[:200]
            return name, cfg
        for rem in s.get("remotes") or []:
            if rem.get("type") not in ("streamable-http", "sse"):
                continue
            cfg = {"url": rem["url"], "description": (s.get("description") or "")[:200]}
            if rem["type"] == "sse":
                cfg["type"] = "sse"
            headers = {}
            for h in rem.get("headers") or []:
                val = h.get("value") or "${" + f"{prefix}_{re.sub(r'[^A-Z0-9_]', '_', h['name'].upper())}" + "}"
                headers[h["name"]] = re.sub(r"\{([A-Za-z0-9_]+)\}", lambda m: "${" + m.group(1).upper() + "}", val) \
                    if "${" not in val else val
            if headers:
                cfg["headers"] = headers
            return name, cfg
        raise RuntimeError(f"'{server_id}' has no npm, PyPI or remote version CantoWork can run.")


hub = Hub()


# ── formatting results for a model ───────────────────────────────────────
def format_result(server: str, tool: str, res) -> tuple[bool, str, dict]:
    parts, meta = [], {}
    files = root() / "files"
    for c in getattr(res, "content", None) or []:
        kind = getattr(c, "type", "")
        if kind == "text":
            parts.append(c.text)
        elif kind in ("image", "audio"):
            files.mkdir(exist_ok=True)
            ext = (getattr(c, "mimeType", "") or "image/png").split("/")[-1].split(";")[0][:5]
            path = files / f"{slug(server)}-{int(time.time() * 1000)}.{ext}"
            path.write_bytes(base64.b64decode(c.data))
            parts.append(f"[{kind} saved to {path}]")
            meta.setdefault("files", []).append(str(path))
        elif kind == "resource":
            r = c.resource
            parts.append(f"[resource {getattr(r, 'uri', '')}]\n{getattr(r, 'text', None) or '(binary)'}")
        elif kind == "resource_link":
            parts.append(f"[link {getattr(c, 'name', '')}: {getattr(c, 'uri', '')}]")
    structured = getattr(res, "structuredContent", None)
    if structured and not parts:
        parts.append(json.dumps(structured, indent=2, default=str))
    text = "\n".join(parts).strip() or "(the tool returned nothing)"
    ok = not getattr(res, "isError", False)
    return ok, (text if ok else f"{server} › {tool} reported an error:\n{text}"), meta


# ── actions shared by both agents ────────────────────────────────────────
@dataclass
class Context:
    """What the calling agent provides. Every callback is async."""
    project: str = ""
    ask_key: Callable[[str, str, str, str], Awaitable[str | None]] | None = None   # (server, key, why, link) → value
    approve: Callable[[str, str, bool], Awaitable[bool]] | None = None             # (title, detail, risky) → ok
    plugin_for: Callable[[str], Awaitable[str | None]] | None = None               # name → Plugins app name


MCP_TOOL_DESCRIPTION = (
    "MCP servers (the open Model Context Protocol) — extra tools for what Plugins can't reach: things on this "
    "computer (databases, Docker, browsers, local services), live library docs, private or company servers. "
    "For apps like Gmail, GitHub, Slack, Notion or Linear use the Plugins tool (use_plugin) FIRST; add an MCP "
    "server for an app only when Plugins doesn't have it or the user asks. "
    "Actions: 'list' configured servers and their tools; 'tools' (server, optional query) for tool details and "
    "parameters; 'call' (server, tool, arguments); 'resources' / 'read' (server, uri); 'prompts' / "
    "'get_prompt' (server, prompt, arguments); 'search' the official MCP registry (query); 'add' a server — "
    "either registry_id from search, or name + config ({command, args, env} or {url, headers}, the same "
    "'mcpServers' entry tool READMEs give; put secrets as ${KEY_NAME}); 'set_key' (server, key, reason, link) "
    "asks the user for an API key on a secure card — NEVER ask for keys in chat; 'remove', 'enable', "
    "'disable', 'restart' (server); 'logs' (server).")

MCP_TOOL_PARAMS = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": ["list", "tools", "call", "resources", "read", "prompts", "get_prompt",
                                              "search", "add", "set_key", "remove", "enable", "disable",
                                              "restart", "logs"]},
        "server": {"type": "string"},
        "tool": {"type": "string"},
        "arguments": {"type": "object"},
        "query": {"type": "string"},
        "uri": {"type": "string"},
        "prompt": {"type": "string"},
        "registry_id": {"type": "string", "description": "add: the id from search, e.g. 'io.github.upstash/context7'."},
        "name": {"type": "string", "description": "add: short name for the server."},
        "config": {"type": "object", "description": "add: {command, args, env} or {url, headers}."},
        "scope": {"type": "string", "enum": ["user", "project"],
                  "description": "add: 'user' = every project and both agents (default), 'project' = this project only."},
        "key": {"type": "string", "description": "set_key: the key's name, e.g. CONTEXT7_API_KEY."},
        "reason": {"type": "string", "description": "set_key: one sentence on what the key unlocks."},
        "link": {"type": "string", "description": "set_key: where the user gets the key."},
    },
    "required": ["action"],
}


async def _ready_server(name: str, ctx: Context) -> Server:
    srv = hub.server(name, ctx.project)
    if not hub.trusted(srv):
        detail = json.dumps(srv.config, indent=2)
        ok = ctx.approve and await ctx.approve(f"start the project's MCP server '{srv.name}'", detail, True)
        if not ok:
            raise RuntimeError(f"The user hasn't approved the project's MCP server '{srv.name}', so it wasn't "
                               "started.")
        hub.trust(srv)
    need = missing_keys(srv.config)
    if need and ctx.ask_key:
        for k in need:
            await _collect_key(srv.name, k, "", "", ctx)
        need = missing_keys(srv.config)
    if need:
        raise MissingKeys(srv.name, need)
    await srv.ensure()
    return srv


async def _collect_key(server: str, key: str, reason: str, link: str, ctx: Context) -> bool:
    if not ctx.ask_key:
        return False
    value = await ctx.ask_key(server, key, reason, link)
    if value and value.strip():
        keys.set(key, value.strip())
        return True
    return False


def _tool_lines(tools: list[dict], query: str = "", schemas: bool = False) -> str:
    words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) > 1]
    rows = [t for t in tools if not words or any(w in (t["name"] + " " + t["description"]).lower() for w in words)]
    rows = rows or tools
    out = []
    for t in rows[:60]:
        tag = " (read-only)" if t.get("read_only") else " (destructive)" if t.get("destructive") else ""
        line = f"- {t['name']}{tag}: {t['description'][:300]}"
        if schemas:
            line += "\n  parameters: " + json.dumps(t.get("input_schema") or {}, separators=(",", ":"))[:1500]
        out.append(line)
    return "\n".join(out)


async def run_action(args: dict, ctx: Context) -> tuple[bool, str, dict]:
    action = str(args.get("action") or "list").lower()
    name = str(args.get("server") or args.get("name") or "").strip()

    if action == "list":
        rows = hub.overview(ctx.project)
        if not rows:
            return True, ("No MCP servers yet. Find one with action='search' (or add one from a README's "
                          "'mcpServers' snippet with action='add'). Remember: apps go through Plugins first."), {}
        lines = []
        for r in rows:
            extra = f" — needs key {', '.join(r['missing_keys'])}" if r.get("missing_keys") else ""
            extra += f" — {r['error']}" if r.get("error") else ""
            tools = ", ".join(t["name"] for t in r["tools"][:25]) or "(tools appear after its first start)"
            lines.append(f"- {r['name']} [{r['scope']}, {r['transport']}, {r['status']}]{extra}\n  {r['target'][:160]}"
                         f"\n  tools: {tools}")
        return True, "MCP servers:\n" + "\n".join(lines), {"servers": len(rows)}

    if action == "search":
        q = str(args.get("query") or name).strip()
        if not q:
            return False, "search needs a query.", {}
        plugin = ctx.plugin_for and await ctx.plugin_for(q)
        hits = await hub.search_registry(q)
        head = (f"Note: Plugins already has {plugin} — use use_plugin for it unless the user asked for MCP.\n\n"
                if plugin else "")
        if not hits:
            return True, head + f"Nothing in the MCP registry for '{q}'. Try other words, or add a server from its " \
                                "README with action='add' name + config.", {}
        lines = [f"- {h['title']}  id: {h['id']}  v{h['version']}\n  {h['description']}\n  runs as: "
                 f"{'; '.join(h['kinds'][:2])}" + (f"\n  needs: {', '.join(h['keys'])}" if h["keys"] else "")
                 + (f"\n  {h['repository']}" if h["repository"] else "") for h in hits]
        return True, (head + "MCP servers in the official registry (prefer ones published by the tool's own "
                      "maker — check the repository):\n" + "\n".join(lines)
                      + "\nAdd one with action='add' registry_id=<id>."), {"results": len(hits)}

    if action == "add":
        scope = "project" if args.get("scope") == "project" else "user"
        if args.get("registry_id"):
            name2, cfg = await hub.from_registry(str(args["registry_id"]))
            name = name or name2
        else:
            cfg = args.get("config")
            if isinstance(cfg, str):
                try:
                    cfg = json.loads(cfg)
                except ValueError:
                    return False, "config must be an object like {command, args, env} or {url, headers}.", {}
            if isinstance(cfg, dict) and "mcpServers" in cfg:         # a whole README snippet
                (name2, cfg), = list(cfg["mcpServers"].items())[:1] or [("", {})]
                name = name or name2
            if not name or not isinstance(cfg, dict):
                return False, "add needs registry_id, or name + config.", {}
        plugin = ctx.plugin_for and await ctx.plugin_for(name)
        if plugin and not args.get("registry_id") and not args.get("config"):
            return False, f"Plugins already has {plugin}: use use_plugin (connect it there) instead.", {}
        cfg = normalize_config(name, cfg)
        if cfg.get("command") and ctx.approve:
            target = " ".join([cfg["command"]] + cfg.get("args", []))
            if not await ctx.approve(f"add the MCP server '{slug(name)}'", f"It will run: {target}", False):
                return False, "The user declined adding this server.", {}
        path = hub.save_server(name, cfg, scope, ctx.project)
        srv_name = slug(name)
        for k in [n for n in placeholders(cfg) if not keys.get(n)]:
            optional = k in (cfg.get("optional_keys") or [])
            await _collect_key(srv_name, k, f"{srv_name} {'works better with' if optional else 'needs'} {k}"
                               + (" (optional — Skip to go without)" if optional else "") + ".",
                               str(args.get("link") or ""), ctx)
        need = missing_keys(cfg)
        if need:
            return True, (f"Added '{srv_name}' to {path}, but it still needs {', '.join(need)}. Ask the user with "
                          "action='set_key' (they may need to create the key first), then use it."), \
                {"server": srv_name}
        try:
            srv = await _ready_server(srv_name, ctx)
        except Exception as e:
            return False, (f"Added '{srv_name}' to {path}, but it didn't start: {e}\nFix the config (action='add' "
                           "again with the same name replaces it) or remove it."), {"server": srv_name}
        return True, (f"Added and started '{srv_name}' ({scope}) — saved in {path}. Its tools:\n"
                      + _tool_lines(srv.tools) + "\nCall them with action='call'."
                      + (f"\nServer notes: {srv.info['instructions']}" if srv.info.get("instructions") else "")), \
            {"server": srv_name, "tools": len(srv.tools)}

    if action == "set_key":
        key = str(args.get("key") or "").strip()
        if not key:
            srv = hub.server(name, ctx.project)
            need = missing_keys(srv.config) or placeholders(srv.config)
            if not need:
                return False, f"'{srv.name}' doesn't use any keys.", {}
            key = need[0]
        if not ctx.ask_key:
            return False, ("This conversation can't show a secure key card. Tell the user to add the key in "
                           "CantoWork → Plugins → MCP servers."), {}
        if await _collect_key(name or "MCP", key, str(args.get("reason") or ""), str(args.get("link") or ""), ctx):
            for s in list(hub.servers.values()):
                if key in placeholders(s.config):
                    await s.stop()            # picks the key up on the next start
            return True, f"The user saved {key} securely. Carry on — the server can use it now.", {"key": key}
        return True, f"The user didn't give {key}. Continue without that server, and say what it would unlock.", {}

    if not name:
        return False, f"{action} needs `server`. Call action='list' to see them.", {}

    if action == "remove":
        return True, f"Removed '{slug(name)}' (from {hub.remove_server(name, ctx.project)}).", {}
    if action in ("enable", "disable"):
        hub.set_enabled(name, action == "enable", ctx.project)
        return True, f"'{slug(name)}' is now {'on' if action == 'enable' else 'off'}.", {}
    if action == "logs":
        srv = hub.server(name, ctx.project)
        try:
            text = srv.log_path().read_text(encoding="utf-8", errors="replace")[-6000:]
        except OSError:
            text = ""
        return True, text or "(no log yet — remote servers don't write one)", {}
    if action == "restart":
        srv = hub.server(name, ctx.project)
        await srv.stop()
        srv = await _ready_server(name, ctx)
        return True, f"Restarted '{srv.name}': {len(srv.tools)} tools.", {}

    srv = await _ready_server(name, ctx)
    if action == "tools":
        return True, f"Tools of '{srv.name}':\n" + _tool_lines(srv.tools, str(args.get("query") or ""), schemas=True), {}
    if action == "call":
        tool = str(args.get("tool") or "").strip()
        known = {t["name"]: t for t in srv.tools}
        if tool not in known:
            return False, f"'{srv.name}' has no tool '{tool}'. Its tools:\n" + _tool_lines(srv.tools), {}
        t = known[tool]
        if not t.get("read_only") and ctx.approve:
            detail = json.dumps(args.get("arguments") or {}, indent=2, default=str)[:3000]
            if not await ctx.approve(f"use {srv.name} › {tool}", detail, bool(t.get("destructive"))):
                return False, "The user declined this action. Don't retry it.", {}
        res = await srv.call(tool, args.get("arguments") or {})
        ok, text, meta = format_result(srv.name, tool, res)
        return ok, text, dict(meta, server=srv.name, tool=tool)
    if action == "resources":
        if not srv.info.get("resources"):
            return True, f"'{srv.name}' has no resources.", {}
        res = await srv.session.list_resources()
        rows = [f"- {r.uri}  {r.name or ''}: {(r.description or '')[:160]}" for r in res.resources[:80]]
        return True, "\n".join(rows) or "(no resources)", {}
    if action == "read":
        res = await srv.session.read_resource(str(args.get("uri") or ""))
        out = [getattr(c, "text", None) or f"(binary {getattr(c, 'mimeType', '')})" for c in res.contents]
        return True, "\n\n".join(out)[:60_000], {}
    if action == "prompts":
        if not srv.info.get("prompts"):
            return True, f"'{srv.name}' has no prompts.", {}
        res = await srv.session.list_prompts()
        return True, "\n".join(f"- {p.name}: {(p.description or '')[:200]} (arguments: "
                               f"{', '.join(a.name for a in p.arguments or []) or 'none'})" for p in res.prompts), {}
    if action == "get_prompt":
        res = await srv.session.get_prompt(str(args.get("prompt") or ""),
                                           {k: str(v) for k, v in (args.get("arguments") or {}).items()})
        msgs = [f"[{m.role}] {getattr(m.content, 'text', '')}" for m in res.messages]
        return True, "\n\n".join(msgs)[:40_000], {}
    return False, f"Unknown action '{action}'.", {}


async def call_direct(server: str, tool: str, arguments: dict, ctx: Context) -> tuple[bool, str, dict]:
    """A tool listed to the model by tool_id()."""
    return await run_action({"action": "call", "server": server, "tool": tool, "arguments": arguments}, ctx)


def direct_tools(project: str = "") -> list[tuple[str, str, dict]]:
    """(tool_id, server, tool) for servers whose tools are known, if they fit
    in DIRECT_TOOL_LIMIT — beyond that the model uses mcp action='tools'."""
    out = []
    for name, scope, cfg in hub.configs(project):
        if cfg.get("disabled"):
            continue
        if scope == "project":
            try:
                if fingerprint(normalize_config(name, cfg)) not in hub._state()["trusted"]:
                    continue
            except RuntimeError:
                continue
        for t in hub.known_tools(name, cfg):
            out.append((tool_id(name, t["name"]), name, t))
    return out if len(out) <= DIRECT_TOOL_LIMIT else []


def prompt_summary(project: str = "") -> str:
    rows = hub.overview(project)
    if not rows:
        return ""
    lines = []
    for r in rows:
        if r["status"] == "off":
            continue
        tools = ", ".join(t["name"] for t in r["tools"][:12])
        lines.append(f"- {r['name']}" + (f": {r['description'][:120]}" if r.get("description") else "")
                     + (f" (tools: {tools}{'…' if len(r['tools']) > 12 else ''})" if tools else ""))
    return ("\nMCP servers you can use (mcp tool, or their mcp__ tools directly). Plugins first for apps:\n"
            + "\n".join(lines) + "\n") if lines else ""
