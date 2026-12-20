"""Auto-import Zoom local recordings (free on every Zoom plan).

When "Transcribe my Zoom recordings" is on, Canto checks Zoom's recording
folder (Documents\\Zoom by default) every minute. Each meeting Zoom saves is a
folder like "2026-11-30 15.04.12 Weekly sync" holding an audio file
(audio*.m4a) and/or a video (video*.mp4). Once Zoom has finished converting
(the file stops growing), the recording goes through the normal upload
pipeline, named and dated from the folder.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from datetime import datetime
from pathlib import Path

from utils.logger import get_logger

from .store import meetings

log = get_logger("meetings")

EVERY = 60.0
_task: asyncio.Task | None = None
_sizes: dict[str, int] = {}
_FOLDER = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2})\.(\d{2})\.(\d{2})\s*(.*)$")


def zoom_folder() -> Path:
    custom = (meetings.settings().get("zoom_folder") or "").strip()
    if custom:
        return Path(custom)
    home = Path(os.path.expanduser("~"))
    for p in (home / "Documents" / "Zoom", home / "OneDrive" / "Documents" / "Zoom"):
        if p.is_dir():
            return p
    return home / "Documents" / "Zoom"


def _pick(folder: Path) -> Path | None:
    files = [f for f in folder.iterdir() if f.is_file()]
    audio = sorted((f for f in files if f.suffix.lower() in (".m4a", ".mp3")), key=lambda f: f.stat().st_size, reverse=True)
    video = sorted((f for f in files if f.suffix.lower() == ".mp4"), key=lambda f: f.stat().st_size, reverse=True)
    return (audio or video or [None])[0]


def _when_title(name: str) -> tuple[float | None, str]:
    m = _FOLDER.match(name)
    if not m:
        return None, name
    try:
        ts = datetime.strptime(f"{m[1]} {m[2]}:{m[3]}:{m[4]}", "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        ts = None
    title = m[5].strip()
    if not title or re.search(r"'s (zoom|personal) meeting( room)?$", title, re.I):
        title = ""                  # personal-room name says nothing — let the notes name it
    return ts, title


def pending() -> list[Path]:
    """Recording folders not imported yet (newest first)."""
    root = zoom_folder()
    if not root.is_dir():
        return []
    done = set(meetings.settings().get("imported") or [])
    out = [d for d in root.iterdir() if d.is_dir() and _FOLDER.match(d.name) and str(d) not in done]
    return sorted(out, key=lambda d: d.name, reverse=True)


async def scan_once(only_new_since: float | None = None) -> list[str]:
    """Import every finished recording that isn't imported yet. → meeting ids started."""
    from .upload import import_file
    started = []
    s = meetings.settings()
    done = list(s.get("imported") or [])
    for d in pending():
        f = _pick(d)
        if f is None:
            continue
        if only_new_since and d.stat().st_mtime < only_new_since:
            done.append(str(d))                     # older than the switch-on: never import backlog silently
            continue
        size = f.stat().st_size
        key = str(f)
        if _sizes.get(key) != size or time.time() - f.stat().st_mtime < 20:
            _sizes[key] = size                      # Zoom is still converting; check again next round
            continue
        ts, title = _when_title(d.name)
        try:
            m = await import_file(str(f), title=title, started=ts)
            m["source"] = "zoom-recording"
            meetings.save(m)
            started.append(m["id"])
            log.info("[MEETINGS] imported Zoom recording %s", d.name)
        except Exception as e:
            log.warning("[MEETINGS] couldn't import %s: %s", d.name, e)
        done.append(str(d))
    if done != list(s.get("imported") or []):
        meetings.update_settings({"imported": done[-500:]})
    return started


def ensure():
    global _task
    if _task is None or _task.done():
        _task = asyncio.get_running_loop().create_task(_loop())


async def _loop():
    while True:
        await asyncio.sleep(EVERY)
        s = meetings.settings()
        if not s.get("import_zoom"):
            continue
        try:
            await scan_once(only_new_since=float(s.get("import_zoom_since") or 0) or None)
        except Exception as e:
            log.info("[MEETINGS] Zoom recording scan failed: %s", e)
