"""
Hold-to-talk recording: the mic is open only while the hotkey is held.

start() opens a 16 kHz mono stream; stop() closes it and returns WAV bytes.
`level` (0..1) follows the voice for the orb / pet animation.
"""

from __future__ import annotations

import io
import threading
import time
import wave

from utils.logger import get_logger

log = get_logger(__name__)

SR = 16000


class HoldRecorder:
    def __init__(self):
        self.level = 0.0
        self._frames: list = []
        self._stream = None
        self._lock = threading.Lock()
        self._peak = 0.0
        self.started = 0.0

    @property
    def active(self) -> bool:
        return self._stream is not None

    def _cb(self, data, frames, t, status):
        import numpy as np
        self._frames.append(data.copy())
        rms = float(np.sqrt(np.mean((data.astype(np.float32) / 32768.0) ** 2)))
        self._peak = max(self._peak * 0.995, rms, 0.02)
        self.level = min(1.0, rms / (self._peak * 0.9))

    def start(self) -> bool:
        with self._lock:
            if self._stream is not None:
                return True
            import sounddevice as sd
            self._frames, self._peak, self.level = [], 0.0, 0.0
            try:
                self._stream = sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=800,
                                              callback=self._cb)
                self._stream.start()
                self.started = time.time()
                return True
            except Exception as e:
                log.warning("[PET] microphone failed: %s", e)
                self._stream = None
                raise RuntimeError(f"Couldn't use the microphone: {e}")

    def stop(self) -> bytes:
        """Close the mic; WAV bytes, or b'' when nobody spoke."""
        with self._lock:
            st, self._stream = self._stream, None
            if st is not None:
                try:
                    time.sleep(0.12)          # keep the last syllable
                    st.stop()
                    st.close()
                except Exception:
                    pass
            self.level = 0.0
            frames, self._frames = self._frames, []
        if not frames:
            return b""
        import numpy as np
        pcm = np.concatenate(frames)
        f = pcm.astype(np.float32) / 32768.0
        # spoke at all? (some blocks clearly above the floor)
        blocks = f[: len(f) // 800 * 800].reshape(-1, 800) if len(f) >= 800 else f.reshape(1, -1)
        rms = np.sqrt((blocks ** 2).mean(axis=1))
        floor = float(np.percentile(rms, 20)) if rms.size else 0.0
        if rms.size == 0 or float(rms.max()) < max(0.012, floor * 2.5) or len(pcm) < SR * 0.3:
            return b""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(pcm.tobytes())
        return buf.getvalue()

    def cancel(self):
        self.stop()


async def transcribe(wav: bytes) -> str:
    """The app's speech-to-text (Groq Whisper → Gemini), then the pet's fallbacks."""
    if not wav:
        return ""
    from core import voice_chat
    try:
        return (await voice_chat.transcribe(wav, "audio/wav")).get("text", "").strip()
    except Exception as e:
        log.info("[PET] transcription fell back: %s", str(e)[:160])
        import asyncio
        from core.pet import pet
        return (await asyncio.to_thread(pet.transcribe_fallback, wav)).strip()
