"""
Ears for the live session: the microphone, cleaned of what the computer itself
is playing, plus finger-snap / clap events.

Layer 1 of not reacting to background talk: anything that comes OUT of the
speakers (Canto's own voice, a video, a TV stream in the browser, people on a
Zoom/Teams call) also reaches the microphone. We listen to the speakers too
(WASAPI loopback) and mute mic frames that are just that echo — unless the mic
is clearly louder than its usual echo, which means the user is talking over it.
The model never hears the meeting or the video as if someone in the room said it.

  Ears(on_audio, on_event).start() / .stop()
    on_audio(pcm16_bytes_16k)       every 40 ms, cleaned mic audio
    on_event("snap" | "clap", info) a sharp, short broadband sound
  .levels → {"mic", "speakers", "echo"} for the UI
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from collections import deque

import numpy as np

from utils.logger import get_logger

log = get_logger(__name__)

RATE = 16000
FRAME = 0.02                  # 20 ms analysis frames
CHUNK_FRAMES = 2              # send 40 ms at a time


def _to_mono16k(data: bytes, rate: int, ch: int) -> np.ndarray:
    x = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if rate != RATE and len(x):
        n = int(round(len(x) * RATE / rate))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


class SnapDetector:
    """Finger snaps and claps: a sudden jump far above the recent level, very short,
    with most of its energy in high frequencies (snap) or broadband (clap)."""

    def __init__(self):
        self.bg = deque(maxlen=25)          # last 0.5 s of frame levels
        self.cool_until = 0.0
        self.pending: tuple | None = None   # (t, peak, hf_ratio) waiting to see that it decays fast

    def feed(self, frame: np.ndarray, now: float) -> str | None:
        lv = float(np.sqrt(np.mean(frame * frame)) + 1e-6)
        base = (sorted(self.bg)[len(self.bg) // 2] if self.bg else lv) + 1e-4
        out = None
        if self.pending:
            t0, peak, hf = self.pending
            if now - t0 > 0.1:
                self.pending = None
                if lv < peak * 0.25:                                   # decayed within ~100 ms: a transient
                    out = "snap" if hf > 0.55 else "clap"
                    self.cool_until = now + 0.6
        elif now > self.cool_until and lv > base * 9 and lv > 0.04:
            spec = np.abs(np.fft.rfft(frame * np.hanning(len(frame))))
            freqs = np.fft.rfftfreq(len(frame), 1 / RATE)
            tot = float(spec.sum()) + 1e-9
            hf = float(spec[freqs > 2000].sum()) / tot
            if hf > 0.35:
                self.pending = (now, lv, hf)
        self.bg.append(lv)
        return out


class Ears:
    def __init__(self, on_audio, on_event=None, speakers: bool = True):
        self.on_audio = on_audio
        self.on_event = on_event
        self.use_speakers = speakers
        self.levels = {"mic": 0.0, "speakers": 0.0, "echo": False}
        self._q: "queue.Queue" = queue.Queue(maxsize=400)
        self._pa = None
        self._streams: list = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.spk_hist: deque = deque(maxlen=200)    # (time, level) of the speakers, 20 ms frames
        self.echo_ratio: float | None = None
        self.noise = 0.004
        self.snaps = SnapDetector()
        self.muted = False
        self.errors: list[str] = []

    # ── devices ──────────────────────────────────────────────────────
    def start(self) -> bool:
        try:
            import pyaudiowpatch as pyaudio
            loopback = True
        except Exception:
            import pyaudio  # type: ignore
            loopback = False
        self._pa = pyaudio.PyAudio()
        ok = self._open(pyaudio, "mic", self._pa.get_default_input_device_info())
        if not ok:
            self.stop()
            return False
        if self.use_speakers and loopback and sys.platform == "win32":
            try:
                self._open(pyaudio, "spk", self._pa.get_default_wasapi_loopback())
            except Exception as e:
                log.info("[LIVE] no computer-sound capture (%s) — echo gate off", e)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-ears")
        self._thread.start()
        return True

    def _open(self, pyaudio, track: str, info: dict) -> bool:
        try:
            rate = int(info["defaultSampleRate"])
            ch = max(1, min(2, int(info["maxInputChannels"]) or 1))

            def cb(data, frames, _t, _s, track=track, rate=rate, ch=ch):
                try:
                    self._q.put_nowait((track, data, rate, ch, time.monotonic()))
                except queue.Full:
                    pass
                return (None, pyaudio.paContinue)

            st = self._pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                               input_device_index=info["index"], frames_per_buffer=int(rate * FRAME * 2),
                               stream_callback=cb)
            st.start_stream()
            self._streams.append(st)
            return True
        except Exception as e:
            self.errors.append(f"{track}: {e}")
            log.warning("[LIVE] couldn't open %s: %s", track, e)
            return False

    def stop(self):
        self._stop.set()
        for st in self._streams:
            try:
                st.stop_stream()
                st.close()
            except Exception:
                pass
        self._streams = []
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                pass
            self._pa = None

    # ── processing ───────────────────────────────────────────────────
    def _spk_level_near(self, t: float) -> float:
        best = 0.0
        for tt, lv in reversed(self.spk_hist):
            if tt < t - 0.25:
                break
            if tt <= t + 0.05 and lv > best:
                best = lv
        return best

    def _run(self):
        f = int(RATE * FRAME)
        out = bytearray()
        mic_buf = np.zeros(0, np.float32)
        while not self._stop.is_set():
            try:
                track, data, rate, ch, t = self._q.get(timeout=0.2)
            except queue.Empty:
                continue
            x = _to_mono16k(data, rate, ch)
            if track == "spk":
                n = len(x) // f
                for i in range(n):
                    fr = x[i * f:(i + 1) * f]
                    self.spk_hist.append((t - (n - i) * FRAME, float(np.sqrt(np.mean(fr * fr)))))
                self.levels["speakers"] = min(1.0, (self.spk_hist[-1][1] if self.spk_hist else 0) * 12)
                continue
            mic_buf = np.concatenate([mic_buf, x])
            n = len(mic_buf) // f
            for i in range(n):
                fr = mic_buf[i * f:(i + 1) * f].copy()
                ft = t - (n - i) * FRAME
                lv = float(np.sqrt(np.mean(fr * fr)))
                if lv < self.noise * 2:
                    self.noise = 0.995 * self.noise + 0.005 * lv
                ev = self.snaps.feed(fr, ft)
                ref = self._spk_level_near(ft)
                echo = False
                if ref > 0.012:
                    r = lv / max(ref, 1e-4)
                    self.echo_ratio = r if self.echo_ratio is None else 0.97 * self.echo_ratio + 0.03 * min(r, 3.0)
                    # quieter than ~2.5× the usual echo: it's the speakers, not the user
                    if lv < max(ref * (self.echo_ratio or 0.3) * 2.5, self.noise * 3):
                        echo = True
                        fr[:] = 0
                        if ev:
                            ev = None                      # a snap in the video, not in the room
                self.levels["mic"] = min(1.0, lv * 12)
                self.levels["echo"] = echo
                if ev and self.on_event:
                    try:
                        self.on_event(ev, {"t": ft})
                    except Exception:
                        pass
                if self.muted:
                    fr[:] = 0
                out += (np.clip(fr, -1, 1) * 32767).astype("<i2").tobytes()
                if len(out) >= f * 2 * CHUNK_FRAMES:
                    try:
                        self.on_audio(bytes(out))
                    except Exception:
                        pass
                    out = bytearray()
            mic_buf = mic_buf[n * f:]
