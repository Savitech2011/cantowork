"""
Finding and running FFmpeg — for dev checkouts and the packaged app alike.

Lookup order (first hit wins, cached):
  1. CANTOWORK_FFMPEG env var (a full path to ffmpeg.exe)
  2. a binary shipped beside the app (<app>/ffmpeg/ffmpeg.exe or <app>/bin/)
  3. imageio-ffmpeg's bundled binary (pip package; the release build collects it)
  4. ffmpeg on PATH, then the WinGet links folder (Gyan.FFmpeg)

Only ffmpeg itself is required: probe() reads duration, size and streams from
`ffmpeg -i`, so nothing here needs ffprobe (imageio-ffmpeg doesn't ship it).
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys

_CACHE: dict[str, str | None] = {}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _app_dirs() -> list[str]:
    dirs = []
    if getattr(sys, "_MEIPASS", None):
        dirs.append(sys._MEIPASS)
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
    dirs.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return dirs


def ffmpeg_exe() -> str | None:
    """Full path to a working ffmpeg, or None."""
    if "ffmpeg" in _CACHE:
        return _CACHE["ffmpeg"]
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    cands = [os.environ.get("CANTOWORK_FFMPEG", "")]
    for d in _app_dirs():
        cands += [os.path.join(d, "ffmpeg", exe), os.path.join(d, "bin", exe)]
    try:
        import imageio_ffmpeg
        cands.append(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        pass
    cands.append(shutil.which("ffmpeg") or "")
    if os.name == "nt":
        cands.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", exe))
    found = next((c for c in cands if c and os.path.isfile(c)), None)
    _CACHE["ffmpeg"] = found
    return found


def available() -> bool:
    return ffmpeg_exe() is not None


# ── probing ──────────────────────────────────────────────────────────────
_DUR = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_VID = re.compile(r"Stream #\S+.*?Video:.*?(\d{2,5})x(\d{2,5})")
_FPS = re.compile(r"(\d+(?:\.\d+)?)\s*fps")


def probe(path: str) -> dict:
    """{duration, width, height, fps, has_video, has_audio} read from `ffmpeg -i`."""
    exe = ffmpeg_exe()
    if not exe:
        raise RuntimeError("FFmpeg isn't available")
    r = subprocess.run([exe, "-hide_banner", "-i", path], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60, creationflags=_NO_WINDOW)
    err = r.stderr or ""
    if "Invalid data found" in err or "No such file" in err:
        raise RuntimeError(f"couldn't read {os.path.basename(path)} as a video or audio file")
    info = {"duration": 0.0, "width": 0, "height": 0, "fps": 0.0,
            "has_video": False, "has_audio": " Audio:" in err}
    m = _DUR.search(err)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in err.splitlines():
        if " Video:" in line and "attached pic" not in line:
            v = _VID.search(line)
            if v:
                info.update(has_video=True, width=int(v[1]), height=int(v[2]))
                f = _FPS.search(line)
                info["fps"] = float(f[1]) if f else 0.0
                break
    return info


# ── running ──────────────────────────────────────────────────────────────
async def run(args: list[str], duration: float = 0.0, on_progress=None,
              timeout: float = 1500.0) -> tuple[bool, str]:
    """Run ffmpeg with `args` (no leading 'ffmpeg'). Calls on_progress(pct)
    as the encode advances when the output duration is known. Returns
    (ok, last lines of the log)."""
    exe = ffmpeg_exe()
    if not exe:
        return False, "FFmpeg isn't available"
    cmd = [exe, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1"] + args
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        creationflags=_NO_WINDOW)

    async def read_progress():
        last = -10
        while True:
            line = await proc.stdout.readline()
            if not line:
                return
            k, _, v = line.decode("utf-8", "replace").strip().partition("=")
            if k == "out_time_us" and duration > 0 and on_progress and v.isdigit():
                pct = min(99, int(int(v) / 1e6 / duration * 100))
                if pct >= last + 10:
                    last = pct
                    try:
                        await on_progress(pct)
                    except Exception:
                        pass

    try:
        _, err = await asyncio.wait_for(
            asyncio.gather(read_progress(), proc.stderr.read()), timeout=timeout)
        await proc.wait()
    except asyncio.TimeoutError:
        proc.kill()
        return False, f"FFmpeg took longer than {int(timeout)}s and was stopped"
    text = err.decode("utf-8", "replace").strip()
    return proc.returncode == 0, "\n".join(text.splitlines()[-8:])
