"""
Faster, exact routes the live engine can take instead of clicking through UI:

  open_target(text)          a web address, a file/folder path or an app name
  screenshot(region)         PNG to data/live and on the clipboard (paste to attach)
  record_screen(secs, title) MP4 of the screen or one window (ffmpeg)
  copy_file(path)            put a file on the clipboard (paste into a mail / chat)
  camera_frame()             one webcam picture (only when a task asks for it)
  find_in_video(path, what)  the time in a video file where something happens
"""

from __future__ import annotations

import asyncio
import base64
import io
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
OUT = Path(get_data_dir()) / "live"


def _out(name: str) -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    return str(OUT / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}")


# ── open ──────────────────────────────────────────────────────────────────
_URL = re.compile(r"^(https?://|mailto:|www\.)", re.I)


def classify_target(text: str) -> str:
    t = (text or "").strip().strip('"')
    if _URL.match(t) or re.match(r"^[\w-]+(\.[\w-]+)+(/\S*)?$", t):
        return "url"
    if os.path.exists(os.path.expandvars(os.path.expanduser(t))):
        return "path"
    return "app"


def open_url_or_path(text: str) -> str:
    t = (text or "").strip().strip('"')
    kind = classify_target(t)
    if kind == "url":
        if not re.match(r"^(https?://|mailto:)", t, re.I):
            t = "https://" + t
        if sys.platform == "win32":
            os.startfile(t)                                   # the user's default browser
        else:
            subprocess.Popen(["open", t])
        return f"opened {t}"
    p = os.path.expandvars(os.path.expanduser(t))
    if sys.platform == "win32":
        os.startfile(p)
    else:
        subprocess.Popen(["open", p])
    return f"opened {p}"


# ── clipboard ─────────────────────────────────────────────────────────────
def _clip_image(img) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import win32clipboard
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        data = buf.getvalue()[14:]                            # CF_DIB = BMP without the file header
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception as e:
        log.debug("[LIVE] image to clipboard failed: %s", e)
        return False


def copy_file(path: str) -> bool:
    """CF_HDROP: pasting into Explorer, Outlook, Gmail in Chrome … attaches the file."""
    if sys.platform != "win32" or not os.path.exists(path):
        return False
    try:
        import struct

        import win32clipboard
        files = (os.path.abspath(path) + "\0\0").encode("utf-16-le")
        header = struct.pack("IiiII", 20, 0, 0, 0, 1)         # DROPFILES, fWide=1
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32clipboard.CF_HDROP, header + files)
        finally:
            win32clipboard.CloseClipboard()
        return True
    except Exception as e:
        log.debug("[LIVE] file to clipboard failed: %s", e)
        return False


# ── screenshots and recordings ────────────────────────────────────────────
def screenshot(rect: tuple | None = None) -> dict:
    from PIL import ImageGrab
    img = ImageGrab.grab(bbox=rect, all_screens=True) if rect else ImageGrab.grab(all_screens=True)
    path = _out("screenshot.png")
    img.save(path)
    on_clip = _clip_image(img)
    return {"path": path, "clipboard": on_clip, "size": img.size}


async def record_screen(seconds: float, rect: tuple | None = None) -> dict:
    seconds = max(1.0, min(float(seconds or 3), 120.0))
    path = _out("recording.mp4")
    src = ["-i", "desktop"]
    pre = []
    if rect:
        l, t, r, b = (int(v) for v in rect)
        w, h = (r - l) // 2 * 2, (b - t) // 2 * 2
        pre = ["-offset_x", str(l), "-offset_y", str(t), "-video_size", f"{w}x{h}"]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "gdigrab", "-framerate", "30",
           "-draw_mouse", "1", *pre, *src, "-t", f"{seconds:.2f}", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "22", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", path]
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.DEVNULL,
                                                stderr=asyncio.subprocess.PIPE, creationflags=_NO_WINDOW)
    _, err = await asyncio.wait_for(proc.communicate(), timeout=seconds + 30)
    if proc.returncode != 0 or not os.path.exists(path):
        raise RuntimeError("Screen recording failed: " + (err or b"").decode("utf-8", "replace")[-200:])
    on_clip = copy_file(path)
    return {"path": path, "clipboard": on_clip, "seconds": seconds}


# ── webcam ────────────────────────────────────────────────────────────────
def camera_frame(index: int = 0, burst: int = 1, gap: float = 0.12) -> list:
    """Pictures from the webcam (PIL images). Opened only for this call."""
    import cv2
    from PIL import Image
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW if sys.platform == "win32" else 0)
    try:
        if not cap.isOpened():
            raise RuntimeError("I couldn't open the camera. Is another app using it?")
        for _ in range(4):                                    # let exposure settle
            cap.read()
        out = []
        for i in range(max(1, min(int(burst), 6))):
            ok, frame = cap.read()
            if ok:
                out.append(Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
            if i + 1 < burst:
                time.sleep(gap)
        if not out:
            raise RuntimeError("The camera gave no picture.")
        return out
    finally:
        cap.release()


def data_url(img, max_side: int = 1280, quality: int = 75) -> str:
    im = img.convert("RGB")
    if max(im.size) > max_side:
        s = max_side / max(im.size)
        im = im.resize((int(im.width * s), int(im.height * s)))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ── finding a moment in a video file ──────────────────────────────────────
_FIND = """You get a contact sheet of frames from a video; each tile is labelled with its time in seconds.
Find the moment that best matches what the user describes. Reply with ONE JSON object:
{"seconds": <number, the tile's time>, "confidence": 0-1, "note": "what you see there, a few words"}"""


async def find_in_video(path: str, what: str, max_tiles: int = 36) -> dict:
    from PIL import Image, ImageDraw

    from core.companion import llm
    p = os.path.expandvars(os.path.expanduser(path))
    if not os.path.exists(p):
        raise RuntimeError(f"No video at {p}")
    probe = await asyncio.create_subprocess_exec(
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", p,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW)
    out, _ = await probe.communicate()
    dur = float((out or b"0").decode().strip() or 0)
    if dur <= 0:
        raise RuntimeError("I couldn't read that video's length.")

    async def sheet(t0: float, t1: float, n: int):
        times = [t0 + (t1 - t0) * (i + 0.5) / n for i in range(n)]
        tiles = []
        for t in times:
            proc = await asyncio.create_subprocess_exec(
                "ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", p, "-frames:v", "1", "-vf", "scale=320:-2",
                "-f", "image2pipe", "-vcodec", "png", "-", stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, creationflags=_NO_WINDOW)
            data, _ = await proc.communicate()
            if data:
                tiles.append((t, Image.open(io.BytesIO(data)).convert("RGB")))
        if not tiles:
            raise RuntimeError("I couldn't read frames from that video.")
        cols = 6
        tw, th = tiles[0][1].size
        rows = (len(tiles) + cols - 1) // cols
        img = Image.new("RGB", (cols * tw, rows * (th + 18)), "white")
        d = ImageDraw.Draw(img)
        for i, (t, im) in enumerate(tiles):
            x, y = (i % cols) * tw, (i // cols) * (th + 18)
            img.paste(im, (x, y + 18))
            d.text((x + 4, y + 2), f"{t:.1f}s", fill="black")
        return img

    coarse = await sheet(0, dur, max_tiles)
    r1 = await llm.see(_FIND, f"Find: {what}", [data_url(coarse, 1800, 70)], max_tokens=200, timeout=30)
    t = float(r1.get("seconds") or 0)
    step = dur / max_tiles
    fine = await sheet(max(0.0, t - step), min(dur, t + step), 12)
    try:
        r2 = await llm.see(_FIND, f"Find: {what}", [data_url(fine, 1800, 70)], max_tokens=200, timeout=30)
        t = float(r2.get("seconds") or t)
        note = r2.get("note") or r1.get("note") or ""
    except Exception:
        note = r1.get("note") or ""
    return {"seconds": round(t, 1), "timestamp": time.strftime("%H:%M:%S", time.gmtime(t)), "note": str(note)[:120],
            "duration": round(dur, 1)}
