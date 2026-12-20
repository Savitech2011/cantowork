"""
CantoWork — local text-to-speech for voice mode (no network)

Keeps one worker process (scripts/tts_worker.py, in its own venv on D:) alive
with the voice model loaded, and hands it one sentence at a time. Engines:

  paradee Paradee-8M v1.2 (int8 ONNX, 8.5 MB, distilled from Kokoro-82M), close
          to Kokoro's voice at 15-18x real time — ~0.3-0.5 s for a 6-7 s
          sentence on an i7-1065G7 (measured 2026-11-01). Own venv
          (paradee-venv: misaki + spaCy). The default
  piper   VITS voices, ~8x real time on that CPU (~0.6-0.8 s for the same
          sentence); used when Paradee isn't installed
  kokoro  Kokoro-82M (int8 ONNX), about real-time on that same CPU (~1.2 s
          per sentence), so only worth it on a faster machine

If the venv or model files are missing this is simply unavailable and voice
mode uses the online voices instead. With config.VOICE_WARM_ON_START (the
default) the worker starts with the app and stays loaded, so the first voice
reply speaks at once; otherwise it starts when voice mode opens and stops
again after a while unused.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
import time

import config
from utils.logger import get_logger
from utils.paths import get_base_dir

log = get_logger(__name__)

from utils.osutil import store_dir  # noqa: E402
TTS_ROOT = os.environ.get("CANTO_TTS_ROOT") or store_dir("audio", r"D:\canto-audio")


def _venv_py(name: str) -> str:
    return os.path.join(TTS_ROOT, name, "Scripts" if os.name == "nt" else "bin",
                        "python.exe" if os.name == "nt" else "python")


VENV_PY = _venv_py("tts-venv")
PARADEE_PY = _venv_py("paradee-venv")
WORKER = os.path.join(get_base_dir(), "scripts", "tts_worker.py")
IDLE_SECS = 20 * 60

_lock = threading.Lock()          # one sentence at a time through the pipe
_proc: subprocess.Popen | None = None
_ready = False
_starting = False
_last_used = 0.0


def _engine() -> str:
    return (getattr(config, "VOICE_LOCAL_TTS", "paradee") or "off").strip().lower()


def _args_for(eng: str) -> list[str] | None:
    """→ [python, engine, *engine args], or None if that engine isn't installed."""
    py = VENV_PY
    if eng == "paradee":
        model = os.path.join(TTS_ROOT, "paradee", "paradee_int8.onnx")
        cfg = os.path.join(TTS_ROOT, "paradee", "config.json")
        files = [model, cfg]
        py, args = PARADEE_PY, ["paradee", model, cfg, config.VOICE_PARADEE_VOICE]
    elif eng == "piper":
        model = os.path.join(TTS_ROOT, "piper", f"{config.VOICE_PIPER_VOICE}.onnx")
        files = [model, model + ".json"]
        args = ["piper", model]
    elif eng == "kokoro":
        model = os.path.join(TTS_ROOT, "kokoro", "kokoro-v1.0.int8.onnx")
        voices = os.path.join(TTS_ROOT, "kokoro", "voices-v1.0.bin")
        files = [model, voices]
        args = ["kokoro", model, voices, config.VOICE_KOKORO_VOICE]
    else:
        return None
    if not all(os.path.isfile(f) for f in [py, WORKER, *files]):
        return None
    return [py, *args]


def _args() -> list[str] | None:
    eng = _engine()
    return _args_for(eng) or (_args_for("piper") if eng == "paradee" else None)


def installed() -> bool:
    return _args() is not None


def ready() -> bool:
    return _ready and _proc is not None and _proc.poll() is None


def starting() -> bool:
    return _starting


def _keep_warm() -> bool:
    return bool(getattr(config, "VOICE_WARM_ON_START", True))


def _start():
    global _proc, _ready, _starting, _last_used
    try:
        args = _args()
        if not args:
            return
        t0 = time.time()
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        p = subprocess.Popen([args[0], "-I", WORKER, *args[1:]], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             cwd=TTS_ROOT, creationflags=flags)
        hello = p.stdout.readline()
        if not hello or not json.loads(hello).get("ready"):
            p.kill()
            log.warning("[VOICE] local TTS worker failed to start")
            return
        with _lock:
            _proc, _ready, _last_used = p, True, time.time()
        log.info(f"[VOICE] local TTS ready ({args[1]}) in {time.time() - t0:.1f}s")
        threading.Thread(target=_idle_watch, args=(p,), daemon=True).start()
    except Exception as e:
        log.warning(f"[VOICE] local TTS start failed: {e}")
    finally:
        _starting = False


def warm():
    """Start the worker in the background (no-op if running or not installed)."""
    global _starting
    if ready() or _starting or not installed():
        return
    _starting = True
    threading.Thread(target=_start, daemon=True, name="local-tts-start").start()


async def wait_ready(timeout: float = 20.0) -> bool:
    """Start the worker if needed and wait for it (Paradee takes ~10 s to load)."""
    warm()
    end, retried = time.time() + timeout, False
    while not ready() and time.time() < end:
        if not _starting:
            if retried:
                return False             # failed twice (or not installed)
            retried = True
            warm()                       # the last start failed; try once more
        await asyncio.sleep(0.1)
    return ready()


def _stop(p: subprocess.Popen | None = None):
    global _proc, _ready
    p = p or _proc
    if p is None:
        return
    try:
        p.kill()
    except Exception:
        pass
    if p is _proc:
        _proc, _ready = None, False


def _idle_watch(p: subprocess.Popen):
    while p.poll() is None and p is _proc:
        time.sleep(30)
        if _keep_warm():
            continue                     # stays loaded while the app is open
        if time.time() - _last_used > IDLE_SECS and _lock.acquire(blocking=False):
            try:
                log.info("[VOICE] local TTS idle — stopping worker")
                _stop(p)
            finally:
                _lock.release()
            return


def _synth_blocking(text: str, voice: str, speed: float) -> bytes:
    global _last_used
    with _lock:
        p = _proc
        if p is None or p.poll() is not None:
            raise RuntimeError("local TTS not running")
        _last_used = time.time()
        p.stdin.write((json.dumps({"text": text, "voice": voice, "speed": speed}) + "\n").encode())
        p.stdin.flush()
        head = p.stdout.readline()
        if not head:
            _stop(p)
            raise RuntimeError("local TTS worker exited")
        info = json.loads(head)
        if not info.get("ok"):
            raise RuntimeError(info.get("error") or "local TTS failed")
        data = p.stdout.read(info["n"])
        if len(data) != info["n"]:
            _stop(p)
            raise RuntimeError("local TTS reply cut short")
        return data


async def synth(text: str, voice: str = "", speed: float = 1.05, timeout: float = 6.0) -> bytes:
    """→ WAV bytes for one sentence. Raises if the worker isn't ready."""
    if not ready():
        warm()
        raise RuntimeError("local TTS not ready")
    p = _proc
    try:
        return await asyncio.wait_for(asyncio.to_thread(_synth_blocking, text, voice, speed), timeout)
    except asyncio.TimeoutError:
        _stop(p)              # unblocks the reader thread; next call restarts it
        warm()
        raise RuntimeError("local TTS timed out")
