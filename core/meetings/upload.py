"""Uploaded meeting recordings → transcript + notes.

    upload (any audio/video file ffmpeg reads)
      → 16 kHz mono WAV
      → ~5-minute pieces, each cut at the quietest moment near the 5-minute mark
      → speech-to-text with timestamps (Groq Whisper verbose_json; Gemini text fallback)
      → transcript lines → notes

Uploads have their own worker so a long recording never delays a meeting that
is being recorded live. The original file stays on disk until the meeting is
done, so a restart picks the job up again from the start.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import time
import wave
from pathlib import Path

import numpy as np

from utils.logger import get_logger

from . import notes
from .store import data_root, meetings

log = get_logger("meetings")

RATE = 16000
PIECE = 300.0           # seconds per speech-to-text request (≈9.6 MB WAV, under the 25 MB limit)
SEARCH = 20.0           # look this far either side of each cut for the quietest moment
MAX_BYTES = 4 * 1024 ** 3
ACCEPT = (".mp3", ".m4a", ".wav", ".ogg", ".oga", ".opus", ".flac", ".aac", ".wma", ".webm", ".mp4", ".m4v",
          ".mov", ".mkv", ".avi", ".wmv", ".3gp", ".amr")

_queue: asyncio.Queue | None = None
_worker: asyncio.Task | None = None


def upload_dir(mid: str) -> Path:
    p = data_root() / "uploads" / mid
    p.mkdir(parents=True, exist_ok=True)
    return p


def original_of(mid: str) -> Path | None:
    d = data_root() / "uploads" / mid
    if not d.is_dir():
        return None
    files = [f for f in d.iterdir() if f.is_file() and not f.name.startswith("_")]
    return files[0] if files else None


def ensure_worker():
    global _queue, _worker
    if _queue is None:
        _queue = asyncio.Queue()
    if _worker is None or _worker.done():
        _worker = asyncio.get_running_loop().create_task(_work())


def enqueue(mid: str):
    ensure_worker()
    _queue.put_nowait(mid)


def recover():
    """Uploads that were being processed when CantoWork closed: start them again."""
    for m in meetings.all():
        if m.get("mode") == "upload" and m.get("status") == "processing":
            if original_of(m["id"]):
                m["segments"] = []
                _progress(m, "queued", 0, 0)
                enqueue(m["id"])
            else:
                m["status"] = "error"
                m["warnings"] = (m.get("warnings") or []) + ["The uploaded file is gone, so it couldn't be transcribed."]
                meetings.save(m, now=True)


def _progress(m: dict, stage: str, done: int, total: int, note: str = ""):
    m["progress"] = {"stage": stage, "done": done, "total": total, "note": note}
    meetings.save(m)
    meetings.emit({"type": "progress", "id": m["id"], "progress": m["progress"]})
    meetings.emit_meeting(m)


async def _work():
    while True:
        mid = await _queue.get()
        try:
            await process(mid)
        except Exception as e:
            log.exception("[MEETINGS] upload %s failed", mid)
            m = meetings.get(mid)
            if m:
                m["status"] = "error"
                m["warnings"] = (m.get("warnings") or []) + [f"Couldn't transcribe this recording: {str(e)[:300]}"]
                m.pop("progress", None)
                meetings.save(m, now=True)
                meetings.emit_meeting(m)


async def _to_wav(src: Path, dst: Path, m: dict, duration: float):
    from utils import ffmpeg

    def prog(pct):
        _progress(m, "converting", int(pct), 100)
    ok, err = await ffmpeg.run(["-i", str(src), "-vn", "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", str(dst)],
                               duration=duration, on_progress=prog, timeout=3600)
    if not ok or not dst.exists():
        raise RuntimeError(f"couldn't read the audio in this file ({err[-200:].strip()})")


def _cut_points(wav: Path) -> list[tuple[int, int]]:
    """[(start_sample, end_sample)] pieces of ~PIECE seconds, cut where it's quietest."""
    with wave.open(str(wav), "rb") as w:
        n = w.getnframes()
    with open(wav, "rb") as fh:
        head = fh.read(4096)
    at = head.find(b"data")
    data = np.memmap(wav, dtype="<i2", mode="r", offset=(at + 8) if at >= 0 else 44, shape=(n,))
    f = int(0.05 * RATE)
    total = n / RATE
    cuts = [0]
    t = PIECE
    while t < total - 30:
        lo, hi = int((t - SEARCH) * RATE), int(min(total, t + SEARCH) * RATE)
        seg = np.asarray(data[lo:hi], dtype=np.float32)
        k = len(seg) // f
        if k:
            lv = np.sqrt((seg[: k * f].reshape(k, f) ** 2).mean(axis=1))
            # smooth over ~0.5 s so we cut in a real pause, not between two syllables
            lv = np.convolve(lv, np.ones(10) / 10, mode="same")
            cut = lo + int(np.argmin(lv)) * f
        else:
            cut = int(t * RATE)
        cuts.append(cut)
        t = cut / RATE + PIECE
    cuts.append(n)
    del data
    return [(a, b) for a, b in zip(cuts, cuts[1:]) if b - a > RATE // 2]


def _write_piece(wav: Path, a: int, b: int, out: Path):
    with wave.open(str(wav), "rb") as r:
        r.setpos(a)
        frames = r.readframes(b - a)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(frames)


async def _transcribe_piece(path: Path) -> list[dict]:
    """[{start, end, text}] relative to the piece. Groq gives timestamps; the fallback doesn't."""
    from core import voice_chat
    import config
    audio = path.read_bytes()
    client = voice_chat._groq_client()
    if client is not None:
        try:
            r = await client.audio.transcriptions.create(file=("piece.wav", audio), model=config.VOICE_STT_MODEL,
                                                         response_format="verbose_json", temperature=0)
            segs = getattr(r, "segments", None)
            if segs is None and isinstance(r, dict):
                segs = r.get("segments")
            out = []
            for s in segs or []:
                g = s if isinstance(s, dict) else s.__dict__
                if float(g.get("no_speech_prob") or 0) > 0.8:
                    continue
                out.append({"start": float(g.get("start") or 0), "end": float(g.get("end") or 0),
                            "text": str(g.get("text") or "").strip()})
            if out or segs is not None:
                return out
        except Exception as e:
            if "rate" in str(e).lower() or "429" in str(e):
                raise
            log.warning("[MEETINGS] verbose transcription failed, using plain: %s", e)
    r = await voice_chat.transcribe(audio, "audio/wav")
    text = (r.get("text") or "").strip()
    with wave.open(str(path), "rb") as w:
        dur = w.getnframes() / RATE
    return [{"start": 0.0, "end": dur, "text": text}] if text else []


def _lines(segs: list[dict], offset: float) -> list[dict]:
    """Whisper segments → transcript lines (joined while the same breath continues, max ~25 s)."""
    from .live import _collapse_repeats, _plausible
    from . import voices
    join_ok = not voices.enabled()          # with voice separation every sentence is checked on its own
    out, cur = [], None
    for s in segs:
        text = _collapse_repeats(s["text"])
        if not text or not _plausible(text, 1.0):
            continue
        if join_ok and cur and s["start"] - cur["end"] < 1.2 and s["end"] - cur["start"] < 25 and len(cur["text"]) < 400:
            cur["text"] += " " + text
            cur["end"] = s["end"]
        else:
            if cur:
                out.append(cur)
            cur = {"start": s["start"], "end": s["end"], "text": text}
    if cur:
        out.append(cur)
    return [{"t0": round(offset + l["start"], 2), "t1": round(offset + l["end"], 2), "track": "rec", "text": l["text"]}
            for l in out]


async def process(mid: str):
    from core.engine import resilience
    from utils import ffmpeg
    m = meetings.get(mid)
    src = original_of(mid)
    if not m or not src:
        return
    if not ffmpeg.available():
        raise RuntimeError("FFmpeg isn't available, so recordings can't be read.")
    work = upload_dir(mid) / "_work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    info = await asyncio.to_thread(ffmpeg.probe, str(src))
    if not info.get("has_audio"):
        raise RuntimeError("this file has no sound track")
    m["duration"] = round(info.get("duration") or 0, 1)
    m["has_video"] = bool(info.get("has_video"))
    m["segments"] = []
    _progress(m, "converting", 0, 100)
    wav = work / "audio.wav"
    await _to_wav(src, wav, m, info.get("duration") or 0)
    pieces = await asyncio.to_thread(_cut_points, wav)
    with wave.open(str(wav), "rb") as w:
        m["duration"] = round(w.getnframes() / RATE, 1)
    total = len(pieces)
    _progress(m, "transcribing", 0, total)
    for i, (a, b) in enumerate(pieces):
        if not meetings.get(mid):
            return                                   # deleted while working
        p = work / f"piece-{i:04d}.wav"
        await asyncio.to_thread(_write_piece, wav, a, b, p)
        segs = None
        for attempt in range(10):
            try:
                segs = await _transcribe_piece(p)
                break
            except Exception as e:
                wait = min(120, 10 * (2 ** attempt))
                _progress(m, "transcribing", i, total, f"Speech-to-text is busy ({resilience.short_reason(e)}). "
                                                       f"Trying again in {wait}s.")
                log.warning("[MEETINGS] upload piece %d failed (try %d): %s", i, attempt + 1, e)
                await asyncio.sleep(wait)
        if segs is None:
            m["warnings"] = (m.get("warnings") or []) + [
                f"The part from {int(a / RATE // 60)}:{int(a / RATE % 60):02d} couldn't be transcribed."]
        else:
            from . import voices
            use_voices = voices.enabled()
            for line in _lines(segs, a / RATE):
                if use_voices:
                    try:
                        off = a / RATE
                        vec = await asyncio.to_thread(lambda: voices.embed(voices.read_wav(p, line["t0"] - off, line["t1"] - off)))
                        if vec is not None:
                            line["who"] = voices.assign(m, vec)
                            line["voice"] = True
                    except Exception as e:
                        log.info("[MEETINGS] voice separation skipped: %s", e)
                meetings.add_segment(m, line)
        p.unlink(missing_ok=True)
        _progress(m, "transcribing", i + 1, total)
    shutil.rmtree(work, ignore_errors=True)
    _progress(m, "notes", total, total)
    await notes.final(m)
    m["status"] = "done"
    m.pop("progress", None)
    if not meetings.settings().get("keep_audio"):
        shutil.rmtree(data_root() / "uploads" / mid, ignore_errors=True)
        m["file_kept"] = False
    else:
        m["file_kept"] = True
    meetings.save(m, now=True)
    meetings.emit_meeting(m)
    try:
        from core import desktop_notify
        await asyncio.to_thread(desktop_notify.show, "Recording transcribed", m["title"], tag=f"meeting:{mid}")
    except Exception:
        pass


def create_from_upload(name: str, *, title: str = "", template: str = "", started: float | None = None) -> dict:
    stem = re.sub(r"[_\-]+", " ", os.path.splitext(os.path.basename(name or "Recording"))[0]).strip()[:80] or "Recording"
    m = meetings.create(title=title or stem, template=template, mode="upload")
    m["auto_title"] = not title                    # filenames are often "zoom_0.mp4" — let the notes name it
    m["status"] = "processing"
    m["tracks"] = ["rec"]
    m["source_name"] = os.path.basename(name or "")
    if started:
        m["started"] = m["created"] = float(started)
    m["progress"] = {"stage": "uploading", "done": 0, "total": 0, "note": ""}
    meetings.save(m, now=True)
    meetings.emit_meeting(m)
    return m


async def import_file(path: str, *, title: str = "", template: str = "", started: float | None = None) -> dict:
    """For the chat tool: copy a file already on disk and transcribe it."""
    src = Path(path)
    if not src.is_file():
        raise FileNotFoundError(f"{path} doesn't exist")
    if src.suffix.lower() not in ACCEPT:
        raise ValueError(f"{src.suffix or 'That file type'} isn't an audio or video recording Canto can read.")
    m = create_from_upload(src.name, title=title, template=template,
                           started=started or src.stat().st_mtime)
    await asyncio.to_thread(shutil.copy2, src, upload_dir(m["id"]) / re.sub(r"[^\w.\-]+", "_", src.name))
    enqueue(m["id"])
    return m
