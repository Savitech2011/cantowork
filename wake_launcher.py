"""
CantoWork wake listener
Always listens on the default microphone and opens CantoWork when you

  - say "Canto work", or
  - clap twice.

Wake-word engines (first one available wins):
  1. Porcupine custom keyword — a "Canto work" .ppn trained free at
     console.picovoice.ai, saved as wake/canto-work_windows.ppn (plus
     PICOVOICE_ACCESS_KEY in .env). Lowest CPU, best accuracy.
  2. Vosk, fully offline, with a grammar restricted to the wake phrase.
     Needs `pip install vosk` and the small English model
     (vosk-model-small-en-us-0.15) in one of MODEL_DIRS below.
If neither is available, double-clap still works.
"""

from __future__ import annotations

import glob
import json
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import msvcrt
from datetime import datetime

import numpy as np
import psutil
import sounddevice as sd

VERSION = "4.0"

# Only sharp, deliberate claps count (door slams, coughs and music beats
# shouldn't launch anything). Lower if real claps stop being detected.
CLAP_THRESHOLD = 0.38
MAX_TIME_BETWEEN_CLAPS = 1.2
MIN_GAP_BETWEEN_CLAPS = 0.12
CLAPS_TO_LAUNCH = 2              # exactly two — longer bursts are treated as noise

WAKE_PHRASES = ("canto work", "cantowork", "canto works", "kanto work")
PORCUPINE_SENSITIVITY = 0.55
SAMPLE_RATE = 16000
BLOCKSIZE = 512

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
HUD_SCRIPT = os.path.join(PROJECT_DIR, "cantowork.py")
PYTHONW_EXE = os.path.join(PROJECT_DIR, ".venv", "Scripts", "pythonw.exe")
PYTHON_EXE = os.path.join(PROJECT_DIR, ".venv", "Scripts", "python.exe")
INSTALLED_EXE = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "CantoWork", "CantoWork.exe")
WAKE_DIR = os.path.join(PROJECT_DIR, "wake")
MODEL_DIRS = [
    os.environ.get("CANTOWORK_WAKE_MODEL", ""),
    os.path.join(WAKE_DIR, "vosk-model-small-en-us-0.15"),
    os.path.join(os.environ.get("APPDATA", ""), "CantoWork", "models", "vosk-model-small-en-us-0.15"),
    r"D:\cantowork-models\vosk-model-small-en-us-0.15",
]
LOG_DIR = os.path.join(PROJECT_DIR, "logs")
LOG_FILE = os.path.join(LOG_DIR, "wake_listener.log")
LOCK_FILE = os.path.join(LOG_DIR, "wake_listener.lock")

_singleton_lock_fp = None
_lock = threading.Lock()
_voice_triggered = False
_clap_count = 0
_last_clap_time = 0.0


def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        for path in (os.path.join(PROJECT_DIR, ".env"),
                     os.path.join(os.environ.get("APPDATA", ""), "CantoWork", ".env")):
            if os.path.isfile(path):
                load_dotenv(path)
                break
        try:  # secrets are kept encrypted in the Wallet
            sys.path.insert(0, PROJECT_DIR)
            from core import wallet
            wallet.load_into_env()
        except Exception:
            pass
        return
    except ImportError:
        pass


def acquire_singleton() -> bool:
    """Only one listener at a time (file lock — never kills other processes)."""
    global _singleton_lock_fp
    os.makedirs(LOG_DIR, exist_ok=True)
    _singleton_lock_fp = open(LOCK_FILE, "a+b")
    try:
        _singleton_lock_fp.seek(0)
        msvcrt.locking(_singleton_lock_fp.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        log("Wake listener already running — not starting a second copy.")
        log(f"If this is wrong, delete: {LOCK_FILE}")
        return False
    return True


def pick_input_device() -> int | None:
    """Prefer the system default microphone; fall back to the first input."""
    try:
        default_in, _ = sd.default.device
        if default_in is not None and int(default_in) >= 0:
            if sd.query_devices(default_in).get("max_input_channels", 0) > 0:
                return int(default_in)
    except Exception as e:
        log(f"Default mic lookup failed: {e}")
    for i, dev in enumerate(sd.query_devices()):
        if dev.get("max_input_channels", 0) > 0:
            return i
    return None


# ── launching CantoWork ─────────────────────────────────────────────────────

def is_cantowork_running() -> bool:
    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            if (proc.info.get("name") or "").lower() == "cantowork.exe":
                return True
            if any("cantowork.py" in str(p).lower() for p in (proc.info.get("cmdline") or [])):
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


def launch_cantowork(reason: str) -> None:
    if is_cantowork_running():
        log(f"{reason} — CantoWork is already open.")
        return
    log(f"Trigger: {reason}")
    flags = subprocess.DETACHED_PROCESS
    if os.path.isfile(INSTALLED_EXE):            # the installed app (production)
        log(f"Launching {INSTALLED_EXE}")
        subprocess.Popen([INSTALLED_EXE], cwd=os.path.dirname(INSTALLED_EXE), creationflags=flags, close_fds=True)
        return
    py = PYTHONW_EXE if os.path.isfile(PYTHONW_EXE) else PYTHON_EXE
    if os.path.isfile(py) and os.path.isfile(HUD_SCRIPT):   # running from source
        log(f"Launching {py} {HUD_SCRIPT}")
        subprocess.Popen([py, HUD_SCRIPT], cwd=PROJECT_DIR, creationflags=flags, close_fds=True)
        return
    log("ERROR: CantoWork isn't installed and no source checkout was found.")


# ── wake word engines ───────────────────────────────────────────────────────

class PorcupineWake:
    name = "Porcupine (custom 'Canto work' keyword)"

    def __init__(self, ppn: str):
        import pvporcupine
        key = (os.getenv("PICOVOICE_ACCESS_KEY") or os.getenv("PORCUPINE_ACCESS_KEY") or "").strip()
        if not key:
            raise RuntimeError("PICOVOICE_ACCESS_KEY is not set")
        self.p = pvporcupine.create(access_key=key, keyword_paths=[ppn], sensitivities=[PORCUPINE_SENSITIVITY])
        self.frame = self.p.frame_length
        self._buf = np.zeros(0, dtype=np.int16)

    def feed(self, pcm: np.ndarray) -> bool:
        self._buf = np.concatenate([self._buf, pcm])
        hit = False
        while len(self._buf) >= self.frame:
            frame, self._buf = self._buf[:self.frame], self._buf[self.frame:]
            if self.p.process(frame) >= 0:
                hit = True
        return hit

    def close(self):
        self.p.delete()


class VoskWake:
    name = "Vosk (offline, grammar-restricted)"

    def __init__(self, model_dir: str):
        from vosk import KaldiRecognizer, Model, SetLogLevel
        SetLogLevel(-1)
        grammar = json.dumps(list(WAKE_PHRASES) + ["[unk]"])
        self.rec = KaldiRecognizer(Model(model_dir), SAMPLE_RATE, grammar)

    def _heard(self, text: str) -> bool:
        text = (text or "").lower()
        return any(p in text for p in WAKE_PHRASES)

    def feed(self, pcm: np.ndarray) -> bool:
        if self.rec.AcceptWaveform(pcm.tobytes()):
            if self._heard(json.loads(self.rec.Result()).get("text", "")):
                return True
        elif self._heard(json.loads(self.rec.PartialResult()).get("partial", "")):
            self.rec.Reset()                     # don't fire twice for one utterance
            return True
        return False

    def close(self):
        pass


def create_wake_engine():
    load_env()
    for ppn in sorted(glob.glob(os.path.join(WAKE_DIR, "canto*work*.ppn"))):
        try:
            return PorcupineWake(ppn)
        except Exception as e:
            log(f"Custom Porcupine keyword unavailable ({e}).")
    for d in MODEL_DIRS:
        if d and os.path.isfile(os.path.join(d, "am", "final.mdl")):
            try:
                return VoskWake(d)
            except Exception as e:
                log(f"Vosk unavailable ({e}).")
                break
    return None


# ── main loop ───────────────────────────────────────────────────────────────

def run_listener() -> None:
    global _voice_triggered, _clap_count, _last_clap_time

    device = pick_input_device()
    if device is None:
        log("ERROR: No microphone found. Enable one in Windows Settings → Privacy → Microphone.")
        return
    log(f"Microphone: [{device}] {sd.query_devices(device)['name']}")

    engine = create_wake_engine()
    if engine:
        log(f"Wake word ready — say 'Canto work'. Engine: {engine.name}")
    else:
        log("Wake word not set up (see the top of wake_launcher.py). Double-clap still works.")

    # Speech recognition runs on its own thread so the audio callback stays fast.
    audio_q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=200)

    def wake_worker():
        global _voice_triggered
        while True:
            pcm = audio_q.get()
            try:
                if engine.feed(pcm):
                    with _lock:
                        _voice_triggered = True
            except Exception as e:
                log(f"Wake engine error: {e}")

    if engine:
        threading.Thread(target=wake_worker, daemon=True).start()

    def audio_callback(indata, frames, time_info, status):
        global _clap_count, _last_clap_time
        pcm = indata[:, 0].copy()
        if engine:
            try:
                audio_q.put_nowait(pcm)
            except queue.Full:
                pass
        peak = float(np.max(np.abs(pcm))) / 32768.0
        if peak > CLAP_THRESHOLD:
            now = time.time()
            with _lock:
                if _clap_count == 0 or (now - _last_clap_time) > MAX_TIME_BETWEEN_CLAPS:
                    _clap_count, _last_clap_time = 1, now
                elif (now - _last_clap_time) > MIN_GAP_BETWEEN_CLAPS:
                    _clap_count += 1
                    _last_clap_time = now
                log(f"Clap ({_clap_count})")

    try:
        with sd.InputStream(device=device, samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                            blocksize=BLOCKSIZE, callback=audio_callback):
            log("Listening… say 'Canto work' or clap twice to open CantoWork.")
            while True:
                time.sleep(0.08)
                with _lock:
                    voice, _voice_triggered = _voice_triggered, False
                    claps, last_t = _clap_count, _last_clap_time
                if voice:
                    launch_cantowork("wake word 'Canto work'")
                if claps and (time.time() - last_t) > MAX_TIME_BETWEEN_CLAPS:
                    with _lock:
                        _clap_count = 0
                    if claps == CLAPS_TO_LAUNCH:
                        launch_cantowork("double clap")
                    elif claps > CLAPS_TO_LAUNCH:
                        log(f"{claps} claps — ignored (clap exactly twice to open CantoWork).")
    finally:
        if engine:
            engine.close()


def main() -> None:
    load_env()
    if not acquire_singleton():
        return
    log(f"=== CantoWork wake listener {VERSION} ===")
    log(f"Log file: {LOG_FILE}")
    try:
        run_listener()
    except KeyboardInterrupt:
        log("Stopped by user.")
    except Exception:
        log("FATAL: " + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
