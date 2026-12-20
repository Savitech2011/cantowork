"""
CantoWork Workbench — understand a video

Samples frames evenly across a video (or a chosen time range), labels each
with its timestamp and has the vision model answer a question about them.
Works with local files and direct video links.
"""

import asyncio
import os
import shutil
import tempfile

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok
from skills.workbench.shell import session_cwd

_MAX_DOWNLOAD = 500 * 1024 * 1024
_FRAME_WIDTH = 960


def _stamp(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:d}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 \
        else f"{sec // 60:d}:{sec % 60:02d}"


def _extract(path: str, count: int, start: float, end: float | None, out_dir: str):
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise RuntimeError("couldn't open the video (unsupported format or damaged file)")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration = frames / fps if frames else 0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    lo = max(0.0, start or 0.0)
    hi = min(duration, end) if end and duration else (end or duration)
    if not hi or hi <= lo:
        hi = duration
    span = max(hi - lo, 0.1)
    times = [lo + span * (i + 0.5) / count for i in range(count)]
    saved = []
    for t in times:
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        good, frame = cap.read()
        if not good:
            continue
        fh, fw = frame.shape[:2]
        if fw > _FRAME_WIDTH:
            frame = cv2.resize(frame, (_FRAME_WIDTH, int(fh * _FRAME_WIDTH / fw)))
        label = _stamp(t)
        cv2.putText(frame, label, (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 5)
        cv2.putText(frame, label, (12, 36), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
        dest = os.path.join(out_dir, f"frame_{len(saved):02d}.jpg")
        cv2.imwrite(dest, frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
        saved.append((label, dest))
    cap.release()
    return saved, duration, w, h


async def _download(url: str, folder: str) -> str:
    import httpx
    dest = os.path.join(folder, "video" + (os.path.splitext(url.split("?")[0])[1][:6] or ".mp4"))
    size = 0
    async with httpx.AsyncClient(follow_redirects=True, timeout=60) as c:
        async with c.stream("GET", url) as r:
            r.raise_for_status()
            ctype = r.headers.get("content-type", "")
            if "text/html" in ctype:
                raise RuntimeError("that link is a web page, not a video file. Download the "
                                   "video first, or give a direct link to the file.")
            with open(dest, "wb") as f:
                async for chunk in r.aiter_bytes(1 << 16):
                    size += len(chunk)
                    if size > _MAX_DOWNLOAD:
                        raise RuntimeError("video is larger than 500 MB")
                    f.write(chunk)
    return dest


class AnalyzeVideoTool(WorkbenchTool):
    tool_name = "analyze_video"
    summary = ("Watch a video and answer a question about it: what happens, what is shown "
               "on screen, find a moment, summarise a screen recording. Samples frames "
               "with timestamps across the whole video or a chosen time range. Takes a "
               "local file or a direct video link. Doesn't hear the audio.")
    params = {
        "source": {"type": "string", "description": "Video file path or direct http(s) link."},
        "question": {"type": "string", "description": "What to find out (default: describe it)."},
        "frames": {"type": "integer", "description": "How many frames to look at (4-16, default 8)."},
        "start": {"type": "number", "description": "Only look from this second on."},
        "end": {"type": "number", "description": "Only look up to this second."},
    }
    required = ["source"]

    async def run(self, confirmed, progress, source: str = "", question: str = "",
                  frames: int = 8, start: float = 0, end: float | None = None, **_):
        if not source:
            return fail("source is required.")
        work = tempfile.mkdtemp(prefix="cantowork_video_")
        try:
            if source.startswith(("http://", "https://")):
                await self.report(progress, "Downloading the video…")
                path = await _download(source, work)
            else:
                path = runtime.resolve_path(source, session_cwd())
                if not os.path.isfile(path):
                    return fail(f"File not found: {path}")
            count = max(4, min(int(frames or 8), 16))
            await self.report(progress, f"Sampling {count} frames…")
            shots, duration, w, h = await asyncio.to_thread(
                _extract, path, count, float(start or 0), float(end) if end else None, work)
            if not shots:
                return fail("Couldn't read any frames from that video.")
            await self.report(progress, "Looking at the frames…")
            from utils.vision import vision_service
            prompt = (f"These {len(shots)} images are frames from one video ({_stamp(duration)} "
                      f"long), in order, each labelled with its timestamp in the top-left "
                      f"corner ({', '.join(l for l, _ in shots)}). Treat them as a video, "
                      f"not separate pictures, and refer to moments by timestamp.\n\n"
                      f"{question or 'Describe what happens in this video.'}")
            answer = await vision_service.analyze_multiple_images([p for _, p in shots], prompt)
            return ok(f"[{os.path.basename(path)} · {_stamp(duration)} · {w}x{h} · "
                      f"{len(shots)} frames]\n{answer}")
        finally:
            shutil.rmtree(work, ignore_errors=True)
