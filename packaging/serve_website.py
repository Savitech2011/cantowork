"""
Serve the built CantoWork website (with its installer + app package) locally.

    python packaging/serve_website.py [--dir D:/cantowork-build/site] [--port 8080] [--no-browser]

This is the same folder build_release.ps1 produces for a real host, so the
full flow can be tried end to end: website -> Download for Windows ->
CantoWork-Setup-win-x64.exe -> setup downloads the app from this server.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import os
import sys
import threading
import webbrowser
from pathlib import Path

DEFAULT_DIRS = [Path("D:/cantowork-build/site"), Path(__file__).resolve().parent.parent / "build-release" / "site"]


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".exe": "application/vnd.microsoft.portable-executable",
                      ".zip": "application/zip", ".json": "application/json",
                      ".svg": "image/svg+xml", ".webp": "image/webp", ".js": "text/javascript"}

    def end_headers(self):
        raw = self.path.split("?", 1)[0]
        path = raw.lower()
        if path.endswith((".exe", ".zip")):
            # always a file download, never rendered in the tab
            self.send_header("Content-Disposition", f'attachment; filename="{os.path.basename(raw)}"')
        if path.endswith(".json"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if any(self.path.lower().endswith(x) for x in (".exe", ".zip", "manifest-win-x64.json")):
            sys.stderr.write(f"[site] {self.address_string()} {fmt % args}\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()

    site = a.dir or next((d for d in DEFAULT_DIRS if (d / "index.html").is_file()), None)
    if not site or not (site / "index.html").is_file():
        sys.exit("No built website found. Run:  powershell -ExecutionPolicy Bypass -File packaging\\build_release.ps1")
    exe = site / "CantoWork-Setup-win-x64.exe"
    if not exe.is_file():
        print("[warn] The installer isn't in the site folder - the Download button won't work. Rebuild with build_release.ps1.")

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory=str(site)))
    url = f"http://127.0.0.1:{a.port}/"
    print(f"CantoWork website: {url}\nServing {site}\nPress Ctrl+C to stop.")
    if not a.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
