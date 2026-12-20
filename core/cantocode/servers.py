"""
Managed dev servers for CantoCode.

Running `npm run dev` / `python -m http.server` through a shell tool blocks the
agent forever on Windows (the background process keeps the tool's output pipe
open). Instead the agent calls start_server: the command runs detached with its
output in a log file, CantoCode waits until the port actually answers, and the
URL comes back ready for the live browser. Servers are stopped with the thread,
on request, or when CantoWork exits.
"""

from __future__ import annotations

import asyncio
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

URL_RE = re.compile(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]|[\w.-]+):(\d{2,5})[^\s'\"]*", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")       # terminal colours some tools print anyway
PORT_RE = re.compile(r"(?:port|listening on|serving (?:http )?on[^\d]*)\D{0,20}(\d{4,5})", re.I)


def _port_open(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            fam = socket.AF_INET6 if ":" in host else socket.AF_INET
            with socket.socket(fam, socket.SOCK_STREAM) as s:
                s.settimeout(0.4)
                if s.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            pass
    return False


class ServerManager:
    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.servers: dict[int, dict] = {}     # id -> info
        self._next = 1
        self.on_change = None

    def _changed(self):
        if self.on_change:
            try:
                self.on_change(self.list())
            except Exception:
                pass

    def list(self) -> list[dict]:
        out = []
        for sid, s in list(self.servers.items()):
            alive = s["proc"].poll() is None
            out.append({"id": sid, "command": s["command"], "cwd": s["cwd"], "port": s["port"], "url": s["url"],
                        "alive": alive, "started": s["started"], "log": s["log"]})
        return out

    def tail(self, sid: int, lines: int = 40) -> str:
        s = self.servers.get(sid)
        if not s:
            return ""
        try:
            data = Path(s["log"]).read_text(encoding="utf-8", errors="replace")
        except Exception:
            return ""
        return "\n".join(ANSI_RE.sub("", l) for l in data.splitlines()[-lines:])

    async def start(self, command: str, cwd: str, port: int | None = None, wait: int = 45,
                    env: dict | None = None) -> str:
        if not command.strip():
            return "Give the command that starts the server, e.g. `npm run dev`."
        if not cwd or not os.path.isdir(cwd):
            return f"Folder not found: {cwd!r}. Pass the project folder as cwd."
        if port and _port_open(port):
            # something is already serving there (maybe our own earlier server)
            for s in self.servers.values():
                if s["port"] == port and s["proc"].poll() is None:
                    return f"Already running: {s['url']} (server {next(k for k, v in self.servers.items() if v is s)})."
        sid = self._next
        self._next += 1
        log_path = self.log_dir / f"server-{sid}-{int(time.time())}.log"
        log_f = open(log_path, "w", encoding="utf-8", errors="replace")
        env = dict(env or os.environ, BROWSER="none", FORCE_COLOR="0")
        # CantoWork's own PORT must never leak into the user's app: Next/Vite/Express read PORT and
        # would bind CantoWork's port (on IPv6 beside our IPv4 socket) and hijack the app's pages.
        if port:
            env["PORT"] = str(port)
        else:
            env.pop("PORT", None)
        if not re.search(r"\bexpo\b", command):   # Expo switches live reload off in CI mode
            env["CI"] = "1"
        else:
            env.pop("CI", None)
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        proc = subprocess.Popen(command, cwd=cwd, shell=True, stdin=subprocess.DEVNULL, stdout=log_f,
                                stderr=subprocess.STDOUT, env=env, creationflags=flags)
        info = {"proc": proc, "command": command, "cwd": cwd, "port": port, "url": "",
                "started": time.time(), "log": str(log_path)}
        self.servers[sid] = info
        deadline = time.time() + max(5, min(wait, 180))
        found = port
        while time.time() < deadline:
            await asyncio.sleep(0.6)
            if proc.poll() is not None:
                self._changed()
                return (f"The server exited right away (code {proc.returncode}). Last output:\n"
                        f"{self.tail(sid, 30) or '(no output)'}")
            if not found:
                text = self.tail(sid, 200)
                m = URL_RE.search(text) or PORT_RE.search(text)
                if m:
                    found = int(m.group(1))
            if found and _port_open(found):
                info["port"] = found
                info["url"] = f"http://localhost:{found}"
                self._changed()
                return (f"Server {sid} is running at {info['url']} (command: {command}).\n"
                        f"Open it with browser_open. Recent output:\n{self.tail(sid, 12)}")
        self._changed()
        return (f"Server {sid} started but no port answered within {wait}s"
                f"{f' (expected {port})' if port else ''}. It may still be building. Recent output:\n"
                f"{self.tail(sid, 25) or '(no output yet)'}\nCheck again with server_logs, or pass the port.")

    def stop(self, sid: int | None = None) -> str:
        ids = [sid] if sid else list(self.servers)
        stopped = 0
        for i in ids:
            s = self.servers.pop(i, None)
            if not s:
                continue
            if s["proc"].poll() is None:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/PID", str(s["proc"].pid), "/T", "/F"], capture_output=True)
                else:
                    s["proc"].terminate()
                stopped += 1
        self._changed()
        return f"Stopped {stopped} server(s)." if stopped else "No running server matched."

    def stop_all(self):
        self.stop(None)
