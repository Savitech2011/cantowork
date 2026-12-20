"""Stage 1 audio capture: the computer's sound + your microphone as two tracks.

    speakers (WASAPI loopback) → track "others"   — everyone else on the call
    microphone                 → track "you"      — you

Each track is cut into 8–30 s chunks at natural pauses, resampled to 16 kHz
mono and written to disk as WAV *before* anything else happens, so a crash or
a rate limit never loses audio: the transcriber works through the files in
order and a restart picks up whatever is left.

Works with any meeting app (Zoom, Teams, Meet, Webex, a phone on speaker…)
because it never touches the app — it only hears what your PC plays.
On a Mac only the mic is available (system sound needs a loopback driver).
"""

from __future__ import annotations

import ctypes
import queue
import sys
import threading
import time
import wave
from collections import deque
from pathlib import Path

import numpy as np

from utils.logger import get_logger

log = get_logger("meetings")

RATE = 16000              # what we save / send to speech-to-text
_PA_LOCK = threading.Lock()  # PortAudio init/terminate is not thread-safe
MIN_CHUNK = 8.0           # seconds before a pause may end a chunk
MAX_CHUNK = 28.0          # hard cut
PAUSE = 0.7               # this much quiet at the end of a buffer = a pause
FRAME = 0.05              # level is measured in 50 ms frames


def _resample(x: np.ndarray, src: int) -> np.ndarray:
    if src == RATE or not len(x):
        return x
    n = int(round(len(x) * RATE / src))
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def _write_wav(path: Path, mono: np.ndarray):
    pcm = (np.clip(mono, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


class Track:
    """Collects one device's audio and cuts it into chunk files."""

    def __init__(self, name: str, out_dir: Path, on_chunk, t_start: float):
        self.name = name
        self.out_dir = out_dir
        self.on_chunk = on_chunk          # (track, path, t0, t1, voiced_ratio) -> None
        self.t_start = t_start
        self.buf: list[np.ndarray] = []
        self.buf_t0: float | None = None  # seconds from meeting start
        self.samples = 0
        self.level = 0.0                  # 0..1 for the UI meter
        self.noise = 0.004                # running noise floor
        self.paused = False
        self.min_chunk = MIN_CHUNK         # live answering lowers this so questions arrive sooner
        self.seq = 0
        self.lock = threading.Lock()
        self.last_audio = 0.0
        # level history (50 ms frames, meeting seconds) so the mic can be checked against the speakers
        self.hist_t: deque = deque(maxlen=2400)
        self.hist_l: deque = deque(maxlen=2400)
        self.ref: "Track | None" = None       # mic → the speakers track (echo gate)
        self.echo_ratio: float | None = None

    def _record_levels(self, mono: np.ndarray, t_end: float):
        f = int(FRAME * RATE)
        n = len(mono) // f
        if not n:
            return
        lv = np.sqrt((mono[: n * f].reshape(n, f) ** 2).mean(axis=1))
        start = t_end - len(mono) / RATE
        for i in range(n):
            self.hist_t.append(start + i * FRAME)
            self.hist_l.append(float(lv[i]))

    def _ref_levels(self, times: np.ndarray) -> np.ndarray:
        """Loudest speakers level within ±0.2 s of each time (0 where unknown)."""
        if self.ref is None or not self.ref.hist_t:
            return np.zeros(len(times))
        rt = np.fromiter(self.ref.hist_t, float)
        rl = np.fromiter(self.ref.hist_l, float)
        lo = np.searchsorted(rt, times - 0.2)
        hi = np.searchsorted(rt, times + 0.2)
        out = np.zeros(len(times))
        for i, (a, b) in enumerate(zip(lo, hi)):
            if b > a:
                out[i] = rl[a:b].max()
        return out

    def _echo_gate(self, audio: np.ndarray, frames: np.ndarray, lv: np.ndarray, t0: float) -> np.ndarray:
        """Without headphones the mic also hears the speakers. Mute mic frames while the speakers
        are playing unless the mic is clearly louder than its usual echo (you talking over them)."""
        times = t0 + np.arange(len(lv)) * FRAME
        ref = self._ref_levels(times)
        active = ref > 0.015
        if not active.any():
            return lv
        ratios = lv[active] / np.maximum(ref[active], 1e-4)
        r = float(np.median(ratios))
        self.echo_ratio = r if self.echo_ratio is None else 0.8 * self.echo_ratio + 0.2 * r
        echo = active & (lv < np.maximum(ref * self.echo_ratio * 2.5, self.noise * 3.0))
        if echo.any():
            f = frames.shape[1]
            mask = np.repeat(~echo, f)
            audio[: len(mask)] *= mask
            lv = np.where(echo, 0.0, lv)
        return lv

    # called from the audio thread with float32 mono at RATE
    def feed(self, mono: np.ndarray, t_now: float):
        if not len(mono):
            return
        rms = float(np.sqrt(np.mean(mono * mono)))
        self.level = min(1.0, rms * 12)
        self.last_audio = time.time()
        self._record_levels(mono, t_now)
        if self.paused:
            return
        with self.lock:
            if self.buf_t0 is None:
                self.buf_t0 = max(0.0, t_now - len(mono) / RATE)
            self.buf.append(mono)
            self.samples += len(mono)
            dur = self.samples / RATE
            if dur >= MAX_CHUNK or (dur >= self.min_chunk and self._ends_in_pause()):
                self._flush_locked()

    def _ends_in_pause(self) -> bool:
        need = int(PAUSE * RATE)
        tail, got = [], 0
        for b in reversed(self.buf):
            tail.append(b)
            got += len(b)
            if got >= need:
                break
        t = np.concatenate(tail[::-1])[-need:]
        frames = t[: len(t) // int(FRAME * RATE) * int(FRAME * RATE)].reshape(-1, int(FRAME * RATE))
        if not len(frames):
            return False
        lv = np.sqrt((frames * frames).mean(axis=1))
        return bool((lv < max(self.noise * 2.2, 0.006)).all())

    def flush(self):
        with self.lock:
            self._flush_locked()

    def _flush_locked(self):
        if not self.buf:
            return
        audio = np.concatenate(self.buf)
        t0 = self.buf_t0 or 0.0
        self.buf, self.buf_t0, self.samples = [], None, 0
        f = int(FRAME * RATE)
        frames = audio[: len(audio) // f * f].reshape(-1, f)
        if not len(frames):
            return
        lv = np.sqrt((frames * frames).mean(axis=1))
        if self.ref is not None:
            lv = self._echo_gate(audio, frames, lv, t0)
        # quiet frames teach the noise floor; voiced = clearly above it
        quiet = np.percentile(lv, 20)
        self.noise = 0.85 * self.noise + 0.15 * max(0.0015, float(quiet))
        voiced = float((lv > max(self.noise * 3.0, 0.01)).mean())
        if voiced < 0.06:                      # silence / hum → nothing to transcribe
            return
        peak = float(np.abs(audio).max()) or 1.0
        if peak < 0.5:                          # gentle normalise so quiet calls transcribe well
            audio = audio * min(4.0, 0.5 / peak)
        self.seq += 1
        path = self.out_dir / f"{self.name}-{self.seq:05d}-{int(t0 * 1000):09d}.wav"
        try:
            _write_wav(path, audio)
        except Exception as e:
            log.warning("[MEETINGS] couldn't save audio chunk: %s", e)
            return
        t1 = t0 + len(audio) / RATE
        try:
            self.on_chunk(self.name, path, t0, t1, voiced)
        except Exception as e:
            log.warning("[MEETINGS] chunk handler failed: %s", e)


class Recorder:
    """Owns the two device streams for one meeting."""

    def __init__(self, out_dir: Path, on_chunk, *, mic: bool = True, speakers: bool = True,
                 mic_device: int | None = None, speaker_device: int | None = None):
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.on_chunk = on_chunk
        self.want_mic, self.want_spk = mic, speakers
        self.mic_device, self.speaker_device = mic_device, speaker_device
        self.t_start = time.time()
        self.offset = 0.0                    # seconds already recorded before a resume
        self.tracks: dict[str, Track] = {}
        self._pa = None
        self._streams = []
        self._q: queue.Queue = queue.Queue(maxsize=2000)
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self.errors: list[str] = []
        self.devices: dict[str, str] = {}

    # ── public ───────────────────────────────────────────────────────
    def start(self, offset: float = 0.0):
        self.offset = offset
        self.t_start = time.time() - offset
        try:
            import pyaudiowpatch as pyaudio      # Windows build with WASAPI loopback
            loopback_ok = True
        except ImportError:
            import pyaudio                        # plain PortAudio (Mac / fallback)
            loopback_ok = False
        with _PA_LOCK:
            self._pa = pyaudio.PyAudio()
            self._open_devices(pyaudio, loopback_ok)
        if not self._streams:
            self.close()
            raise RuntimeError("No audio device could be opened. " + " ".join(self.errors))
        if "you" in self.tracks and "others" in self.tracks:
            self.tracks["you"].ref = self.tracks["others"]
        self._worker = threading.Thread(target=self._drain, name="meeting-audio", daemon=True)
        self._worker.start()

    def _open_devices(self, pyaudio, loopback_ok: bool):
        if self.want_spk:
            if loopback_ok:
                self._open_speakers(pyaudio)
            else:
                self.errors.append("Computer sound can't be captured on this system — only your microphone is recorded.")
        if self.want_mic:
            self._open_mic(pyaudio)

    def elapsed(self) -> float:
        return time.time() - self.t_start

    def set_paused(self, on: bool):
        for t in self.tracks.values():
            if on:
                t.flush()
            t.paused = on

    def levels(self) -> dict:
        now = time.time()
        return {k: (round(t.level, 3) if now - t.last_audio < 0.6 else 0.0) for k, t in self.tracks.items()}

    def stop(self):
        self._stop.set()
        for s in self._streams:
            try:
                s.stop_stream()
            except Exception:
                pass
        if self._worker:
            self._worker.join(timeout=3)
        self._drain_once()
        for t in self.tracks.values():
            t.flush()
        self.close()

    def close(self):
        for s in self._streams:
            try:
                s.close()
            except Exception:
                pass
        self._streams = []
        if self._pa is not None:
            with _PA_LOCK:
                try:
                    self._pa.terminate()
                except Exception:
                    pass
            self._pa = None

    # ── devices ──────────────────────────────────────────────────────
    def _open(self, pyaudio, track: str, info: dict):
        rate = int(info["defaultSampleRate"])
        ch = max(1, min(2, int(info["maxInputChannels"]) or 1))
        self.tracks[track] = Track(track, self.out_dir, self.on_chunk, self.t_start)

        def cb(data, frames, _time, _status, track=track, rate=rate, ch=ch):
            try:
                self._q.put_nowait((track, data, rate, ch, time.time()))
            except queue.Full:
                pass
            return (None, pyaudio.paContinue)

        stream = self._pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                               input_device_index=info["index"], frames_per_buffer=int(rate * 0.1),
                               stream_callback=cb)
        stream.start_stream()
        self._streams.append(stream)
        self.devices[track] = info.get("name", "")

    def _open_speakers(self, pyaudio):
        try:
            if self.speaker_device is not None:
                info = self._pa.get_device_info_by_index(self.speaker_device)
            else:
                info = self._pa.get_default_wasapi_loopback()
            self._open(pyaudio, "others", info)
        except Exception as e:
            self.errors.append(f"Couldn't listen to the computer's sound ({e}).")
            log.warning("[MEETINGS] loopback open failed: %s", e)

    def _open_mic(self, pyaudio):
        try:
            info = (self._pa.get_device_info_by_index(self.mic_device) if self.mic_device is not None
                    else self._pa.get_default_input_device_info())
            self._open(pyaudio, "you", info)
        except Exception as e:
            self.errors.append(f"Couldn't open your microphone ({e}). Check Windows › Privacy › Microphone.")
            log.warning("[MEETINGS] mic open failed: %s", e)

    # ── audio thread → tracks ────────────────────────────────────────
    def _drain(self):
        while not self._stop.is_set():
            self._drain_once(block=True)

    def _drain_once(self, block: bool = False):
        while True:
            try:
                track, data, rate, ch, ts = self._q.get(timeout=0.2) if block else self._q.get_nowait()
            except queue.Empty:
                return
            block = False
            x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
            if ch > 1:
                x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
            t = self.tracks.get(track)
            if t is not None:
                t.feed(_resample(x, rate), ts - self.t_start)


# ── devices + which meeting app is open ─────────────────────────────
def list_devices() -> dict:
    out = {"mics": [], "speakers": [], "loopback": False}
    try:
        try:
            import pyaudiowpatch as pyaudio
            out["loopback"] = True
        except ImportError:
            import pyaudio
        _PA_LOCK.acquire()
        pa = pyaudio.PyAudio()
        try:
            for i in range(pa.get_device_count()):
                d = pa.get_device_info_by_index(i)
                if int(d.get("maxInputChannels", 0)) <= 0:
                    continue
                api = pa.get_host_api_info_by_index(d["hostApi"]).get("name", "")
                name = d.get("name", "")
                if d.get("isLoopbackDevice") or "[Loopback]" in name:
                    out["speakers"].append({"index": i, "name": name.replace(" [Loopback]", "")})
                elif "WASAPI" in api or sys.platform != "win32":
                    out["mics"].append({"index": i, "name": name})
        finally:
            pa.terminate()
            _PA_LOCK.release()
    except Exception as e:
        out["error"] = str(e)
    return out


_APPS = [("Zoom", ("zoom meeting", "zoom workplace", "zoom webinar")), ("Microsoft Teams", ("microsoft teams", "| teams")),
         ("Google Meet", ("meet -", "google meet", "meet.google.com")), ("Webex", ("webex",)),
         ("Slack huddle", ("huddle",)), ("Discord", ("discord",)), ("WhatsApp call", ("whatsapp",)),
         ("Skype", ("skype",)), ("GoTo Meeting", ("goto meeting",))]


def _window_titles() -> list[str]:
    """Titles of all visible top-level windows (Windows only)."""
    if sys.platform != "win32":
        return []
    titles: list[str] = []
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, b, n + 1)
                    titles.append(b.value)
            return True

        user32.EnumWindows.argtypes = [proto, ctypes.c_void_p]
        user32.EnumWindows(proto(each), None)
    except Exception:
        return []
    return titles


def detect_meeting_app() -> str:
    """Best guess at which meeting app is in use: the call detector first, then window titles ('' if none)."""
    if sys.platform != "win32":
        return ""
    try:
        from .detect import current_call
        c = current_call()
        if c:
            return c["app"]
    except Exception:
        pass
    titles: list[str] = []
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        proto = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, b, n + 1)
                    titles.append(b.value.lower())
            return True

        user32.EnumWindows.argtypes = [proto, ctypes.c_void_p]
        user32.EnumWindows(proto(each), None)
    except Exception:
        return ""
    for app, keys in _APPS:
        if any(k in t for t in titles for k in keys):
            return app
    return ""
