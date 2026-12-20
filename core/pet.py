"""
CantoWork pet — a 3D companion that lives on the desktop.

  character  rendered by three.js in the pet page and shown in a native
             per-pixel-alpha window (core/pet_sprite.py): real transparency,
             soft edges, clicks pass through empty pixels; always on top and
             stays until the user hides it, comes back on launch
  card       a small rounded pywebview window beside the character with the
             hover toolbar, the prompt box, replies and the menu; parked
             off-screen (still rendering the character) while nothing is open
  chat       everything said to the pet (typed or spoken) goes through the
             same CantoWork brain and skills, and is saved as a normal
             CantoWork chat so it shows up in the app
  voice      push-to-talk in the chat, or a hands-free voice chat (the orb):
             record until the user stops talking, transcribe (Groq Whisper,
             then Gemini, then Windows' offline recogniser) and speak replies
             with the app's voice pipeline
"""

from __future__ import annotations

import asyncio
import ctypes
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import wave
from pathlib import Path

import config
from utils.logger import get_logger
from utils.osutil import BACKEND_PORT
from utils.paths import get_data_dir

log = get_logger(__name__)

TITLE = "CantoWork Pet"                 # the card window (pywebview)
SPRITE_TITLE = "CantoWork Pet Character"
SPRITE = 200                            # CSS px square the character is drawn in
INSET = 26                              # CSS px of the character's empty margin the card tucks under
CHAT_IDLE_RESET = 30 * 60               # a new pet chat after 30 quiet minutes
VOICES = {"echo": "en-US-AvaMultilingualNeural", "pixel": "en-US-AndrewMultilingualNeural",
          "tempo": "en-US-EmmaMultilingualNeural"}
CHARACTERS = ("echo", "pixel", "tempo")


class PetError(RuntimeError):
    pass


# ── win32 helpers ──
if sys.platform == "win32":
    from ctypes import wintypes as _wt
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    # 64-bit handles: without these, -1 (HWND_TOPMOST) is passed as a 32-bit int and Windows rejects the call
    _u32.FindWindowW.restype = _wt.HWND
    _u32.FindWindowW.argtypes = [_wt.LPCWSTR, _wt.LPCWSTR]
    _u32.SetWindowPos.argtypes = [_wt.HWND, _wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, _wt.UINT]
    _u32.SetWindowPos.restype = _wt.BOOL
    _u32.GetWindowRect.argtypes = [_wt.HWND, ctypes.c_void_p]
    _u32.ShowWindow.argtypes = [_wt.HWND, ctypes.c_int]
    _u32.GetDpiForWindow.argtypes = [_wt.HWND]
    _u32.GetDpiForWindow.restype = _wt.UINT
    _u32.GetDpiForSystem.restype = _wt.UINT
    _u32.GetCursorPos.argtypes = [ctypes.c_void_p]
    _u32.SystemParametersInfoW.argtypes = [_wt.UINT, _wt.UINT, ctypes.c_void_p, _wt.UINT]
    _u32.GetWindowLongPtrW.argtypes = [_wt.HWND, ctypes.c_int]
    _u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _u32.SetWindowLongPtrW.argtypes = [_wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _dwm = ctypes.WinDLL("dwmapi")
    _dwm.DwmSetWindowAttribute.argtypes = [_wt.HWND, _wt.DWORD, ctypes.c_void_p, _wt.DWORD]

    class _RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

_HWND_TOPMOST = -1
_NOSIZE, _NOMOVE, _NOZORDER, _NOACTIVATE, _SHOW = 0x0001, 0x0002, 0x0004, 0x0010, 0x0040


def _hwnd():
    if sys.platform != "win32":
        return 0
    return _u32.FindWindowW(None, TITLE) or 0


def _rect(hwnd):
    r = _RECT()
    _u32.GetWindowRect(hwnd, ctypes.byref(r))
    return r


def _work_area():
    """Desktop area without the taskbar, in physical pixels."""
    r = _RECT()
    _u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)    # SPI_GETWORKAREA
    return r


def _scale(hwnd=None) -> float:
    try:
        dpi = _u32.GetDpiForWindow(hwnd) if hwnd else 0
        return (dpi or _u32.GetDpiForSystem() or 96) / 96
    except Exception:
        return 1.0


class PetApi:
    """Exposed to pet.html as window.pywebview.api (calls arrive on worker threads)."""

    def card(self, w, h):
        """Show the card (toolbar / prompt box / reply / menu) beside the character at w×h CSS px, or park it (0×0)."""
        return pet.place_card(float(w or 0), float(h or 0))

    def cursor(self):
        """Cursor position relative to the character's face (CSS px) — the pet watches the pointer."""
        sp = pet.sprite
        if not sp or not sp.hwnd:
            return None
        p = _POINT()
        _u32.GetCursorPos(ctypes.byref(p))
        r = sp.rect()
        s = _scale(sp.hwnd)
        return {"dx": (p.x - (r.left + r.right) / 2) / s, "dy": (p.y - (r.top + (r.bottom - r.top) * 0.45)) / s}

    def focus(self):
        """Give the card the keyboard (the character window never takes focus)."""
        from utils.window_focus import focus_window
        return focus_window(TITLE)

    def open_app(self, chat_id="", route=""):
        return pet.open_app(chat_id, route)

    def hide(self):
        threading.Thread(target=pet.hide, daemon=True).start()
        return True


class PetManager:
    def __init__(self):
        self.dir = Path(get_data_dir()) / "pet"
        self.audio_dir = self.dir / "audio"
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.dir / "state.json"
        self.state = self._load()
        self.window = None          # the card (pywebview) — also renders the character
        self.sprite = None          # the character (native layered window)
        self.api = PetApi()
        self._listening = False
        self._listen_lock = threading.Lock()
        self._save_lock = threading.RLock()
        self._stop_listen = threading.Event()
        self.level = 0.0
        self._card_open = False
        self._boxes = []            # recent character bounding boxes (stable hit area)
        self._walking = False

    # ── state ──────────────────────────────────────────────────────────
    def _load(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {"visible": False, "character": "", "speak": True}

    def save(self):
        with self._save_lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.state, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def public(self) -> dict:
        return {"visible": bool(self.state.get("visible")) and self.window is not None,
                "wanted": bool(self.state.get("visible")),
                "character": self.state.get("character") or "",
                "speak": bool(self.state.get("speak", True)),
                "voice": VOICES.get(self.state.get("character") or "echo", VOICES["echo"]),
                "desktop": self.desktop()}

    async def _announce(self):
        try:
            from core.web_server import broadcast_chat
            await broadcast_chat({"type": "pet_state", "state": self.public()})
        except Exception:
            pass

    def _announce_sync(self):
        try:
            from core import web_server
            loop = getattr(web_server, "_main_loop", None)
            if loop and loop.is_running():
                asyncio.run_coroutine_threadsafe(self._announce(), loop)
        except Exception:
            pass

    # ── windows ────────────────────────────────────────────────────────
    @staticmethod
    def desktop() -> bool:
        """True inside the CantoWork desktop app (a pywebview GUI loop is running)."""
        try:
            import webview
            return bool(webview.windows)
        except Exception:
            return False

    def set_character(self, character: str):
        if character not in CHARACTERS:
            raise PetError("Pick Echo, Pixel or Tempo.")
        self.state["character"] = character
        self.save()
        if self.window:
            try:
                self.window.evaluate_js(f"window.petSetCharacter && petSetCharacter({json.dumps(character)})")
            except Exception:
                pass
        self._announce_sync()

    def _sprite_origin(self, w: int, h: int):
        """Top-left for a w×h character so its bottom-right sits at the saved spot (default: above the taskbar, right)."""
        wa = _work_area()
        right = self.state.get("px_right") or wa.right - 16
        bottom = self.state.get("px_bottom") or wa.bottom
        right = min(max(int(right), wa.left + w), wa.right)
        bottom = min(max(int(bottom), wa.top + h), wa.bottom)
        return right - w, bottom - h

    def show(self, character: str | None = None) -> dict:
        if character:
            self.set_character(character)
        if not self.state.get("character"):
            return {"need_character": True, **self.public()}
        if not self.desktop():
            raise PetError("The pet lives on your desktop — open CantoWork (the desktop app) to show it.")
        if sys.platform != "win32":
            # The character window is a native Windows layered window (core/pet_sprite.py).
            raise PetError("The desktop pet is Windows-only for now. Everything else in CantoWork works on your Mac.")
        self.state["visible"] = True
        self.save()
        if self.window is not None:
            return self.public()
        from core.pet_sprite import LayeredSprite
        import webview
        size = round(SPRITE * _scale())
        self.sprite = LayeredSprite(SPRITE_TITLE, on_event=self._sprite_event)
        self.sprite.start(*self._sprite_origin(size, size), size, size)
        self.window = webview.create_window(
            TITLE, url=f"http://127.0.0.1:{BACKEND_PORT}/hud/pet.html", js_api=self.api,
            width=SPRITE, height=SPRITE, x=-6000, y=-6000, min_size=(1, 1), resizable=False, frameless=True, easy_drag=False,
            on_top=True, shadow=False, background_color="#ffffff", focus=False)
        self.window.events.closed += self._on_closed
        self.window.events.shown += self._setup_card
        self._announce_sync()
        return self.public()

    def _setup_card(self, *_):
        """The card: no taskbar button, Windows 11 rounded corners, parked until the page opens it."""
        def run():
            hwnd = 0
            for _ in range(40):
                hwnd = _hwnd()
                if hwnd:
                    break
                time.sleep(0.05)
            if not hwnd:
                return
            ex = _u32.GetWindowLongPtrW(hwnd, -20)
            _u32.ShowWindow(hwnd, 0)
            _u32.SetWindowLongPtrW(hwnd, -20, (ex | 0x80) & ~0x40000)     # WS_EX_TOOLWINDOW, not APPWINDOW
            pref = ctypes.c_int(2)                                         # DWMWCP_ROUND
            _dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
            self._park(hwnd)
            _u32.ShowWindow(hwnd, 4)                                       # SW_SHOWNOACTIVATE
            self._park(hwnd)
        threading.Thread(target=run, daemon=True).start()

    def _park(self, hwnd):
        """Off-screen but still 'visible', so the page keeps rendering the character."""
        wa = _work_area()
        _u32.SetWindowPos(hwnd, None, wa.left - 8000, wa.top - 8000, 0, 0, _NOSIZE | _NOZORDER | _NOACTIVATE)
        self._card_open = False

    def place_card(self, w: float, h: float):
        hwnd = _hwnd()
        sp = self.sprite
        if not hwnd or not sp or not sp.hwnd:
            return None
        if w <= 0 or h <= 0:
            self._park(hwnd)
            return {"parked": True}
        s = _scale(hwnd)
        W, H = int(round(w * s)), int(round(h * s))
        r, wa = sp.rect(), _work_area()
        inset = int(round(INSET * s))
        side, x = "left", r.left + inset - W
        if x < wa.left:
            side, x = "right", r.right - inset
        x = min(max(x, wa.left), wa.right - W)
        y = min(max(r.bottom - int(round(16 * s)) - H, wa.top), wa.bottom - H)
        _u32.SetWindowPos(hwnd, _wt.HWND(_HWND_TOPMOST), x, y, W, H, _NOACTIVATE | _SHOW)
        sp.raise_top()                       # the character stays in front of the card
        self._card_open = True
        cx, cy = (r.left + r.right) / 2, r.top + (r.bottom - r.top) * 0.45
        return {"side": side, "sx": (cx - x) / s, "sy": (cy - y) / s}

    def push_frame(self, data: bytes, w: int, h: int):
        """A rendered frame from the page (WebGL readPixels: RGBA, bottom-up) → the character window."""
        sp = self.sprite
        if not sp or w <= 0 or h <= 0 or len(data) != w * h * 4:
            return False
        import numpy as np
        a = np.frombuffer(data, dtype=np.uint8).reshape(h, w, 4)[::-1]
        out = np.empty_like(a)
        alpha = a[:, :, 3]
        for i, c in enumerate((2, 1, 0)):                     # BGRA, premultiplied (clamped to alpha)
            np.minimum(a[:, :, c], alpha, out=out[:, :, i])
        out[:, :, 3] = alpha
        # Windows hit-tests layered windows per pixel, so a bouncing pet would slip out from under
        # the cursor mid-click. Keep an invisible (alpha 1/255) hit area over where the character
        # has been in the last second: hover and clicks stay steady, the rest still clicks through.
        rows, cols = np.flatnonzero((alpha > 8).any(axis=1)), np.flatnonzero((alpha > 8).any(axis=0))
        if rows.size:
            self._boxes.append((rows[0], rows[-1] + 1, cols[0], cols[-1] + 1))
            self._boxes = self._boxes[-30:]
        if self._boxes and self._boxes[-1][0] < h:
            y0 = min(b[0] for b in self._boxes); y1 = max(b[1] for b in self._boxes)
            x0 = min(b[2] for b in self._boxes); x1 = max(b[3] for b in self._boxes)
            np.maximum(out[y0:y1, x0:x1, 3], 1, out=out[y0:y1, x0:x1, 3])
        sp.push(out.tobytes(), w, h)
        return True

    # ── moving around (the pet walks over to what it points at) ────────
    def walk_to(self, x: int, y: int, secs: float = 0.7):
        """Glide the character window so its top-left lands at (x, y). Blocking."""
        sp = self.sprite
        if not sp or not sp.hwnd:
            return
        hwnd = _hwnd()
        if hwnd and self._card_open:
            self._park(hwnd)
        r = sp.rect()
        x0, y0 = r.left, r.top
        if abs(x - x0) + abs(y - y0) < 3:
            return
        self._walking = True
        win = self.window
        if win is not None:
            try:
                win.evaluate_js("window.petCompanion && petCompanion({walk: true})")
            except Exception:
                pass
        steps = max(1, int(secs * 60))
        try:
            for i in range(1, steps + 1):
                t = i / steps
                e = t * t * (3 - 2 * t)                       # smoothstep: starts and lands softly
                hop = int(-abs(__import__("math").sin(t * 3.14159 * 3)) * 10 * _scale(sp.hwnd))   # little hops
                sp.move(int(x0 + (x - x0) * e), int(y0 + (y - y0) * e) + hop)
                time.sleep(secs / steps)
            sp.move(x, y)
        finally:
            self._walking = False
            if win is not None:
                try:
                    win.evaluate_js("window.petCompanion && petCompanion({walk: false})")
                except Exception:
                    pass

    def walk_home(self, secs: float = 0.7):
        sp = self.sprite
        if not sp or not sp.hwnd:
            return
        r = sp.rect()
        w, h = r.right - r.left, r.bottom - r.top
        hx, hy = self._sprite_origin(w, h)
        self.walk_to(hx, hy, secs)

    def _sprite_event(self, ev: str, x: int, y: int):
        def run():
            if ev == "dragstart":
                hwnd = _hwnd()
                if hwnd:
                    self._park(hwnd)
            if ev == "dragged" and self.sprite:
                r = self.sprite.rect()
                self.state.update(px_right=int(r.right), px_bottom=int(r.bottom))
                self.save()
            win = self.window
            if win is not None:
                try:
                    win.evaluate_js(f"window.petEvent && petEvent({json.dumps(ev)})")
                except Exception:
                    pass
        threading.Thread(target=run, daemon=True).start()

    def _on_closed(self):
        self.window = None
        sp, self.sprite = self.sprite, None
        if sp:
            sp.close()
        self._announce_sync()

    def hide(self) -> dict:
        self.stop_listening()
        self.state["visible"] = False
        self.save()
        win, self.window = self.window, None
        sp, self.sprite = self.sprite, None
        if sp:
            sp.close()
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass
        self._announce_sync()
        return self.public()

    def restore(self):
        """Called when the app starts: bring the pet back if it was showing."""
        if self.state.get("visible") and self.state.get("character"):
            try:
                self.show()
            except Exception as e:
                log.warning(f"[PET] restore failed: {e}")

    def open_app(self, chat_id: str = "", route: str = "") -> bool:
        """Bring CantoWork to the front, on the pet's chat (or a page such as "settings/pet")."""
        try:
            import webview
            main = next((w for w in webview.windows if w.title == "CantoWork"), None)
            if main is None:
                import cantowork
                cantowork._create_main_hud(cantowork.HudApi(), False)
                main = next((w for w in webview.windows if w.title == "CantoWork"), None)
                time.sleep(1.5)
            if main and route and re.fullmatch(r"[a-z]+(/[a-z-]+)?", route):
                main.evaluate_js(f"location.hash = '#/{route}'")
            elif main and chat_id and re.fullmatch(r"[A-Za-z0-9_-]{4,40}", chat_id):
                main.evaluate_js(f"location.hash = '#/chat/{chat_id}'")
            if main:
                try:
                    main.restore()
                except Exception:
                    pass
            from utils.window_focus import focus_window
            focus_window("CantoWork")
            return True
        except Exception as e:
            log.warning(f"[PET] open_app failed: {e}")
            return False

    # ── chats ──────────────────────────────────────────────────────────
    def chat_id(self, new: bool = False, title: str = "") -> str:
        from core import chat_store
        cid = self.state.get("chat_id")
        fresh = time.time() - float(self.state.get("chat_at") or 0) < CHAT_IDLE_RESET
        if new or not cid or not fresh or not chat_store.get_chat(cid):
            chat = chat_store.create_chat(title or None)
            cid = chat["id"]
        self.state.update(chat_id=cid, chat_at=time.time())
        self.save()
        return cid

    def touch_chat(self):
        self.state["chat_at"] = time.time()
        self.save()

    # ── voice in ───────────────────────────────────────────────────────
    def stop_listening(self):
        self._stop_listen.set()

    def _record(self, max_secs: float = 25.0, wait_start: float = 8.0, end_silence: float = 1.5) -> bytes:
        """Record 16 kHz mono until `end_silence` s of quiet after speech (or a stop/timeout).
        People pause mid-sentence ("go to YouTube and… search for"), so the gap is 1.5 s, and
        record_utterance() keeps listening when the words so far clearly aren't finished."""
        import numpy as np
        import sounddevice as sd
        sr, block = 16000, 1600
        frames, spoke, silent_for, noise = [], False, 0.0, None
        t0 = time.time()
        with sd.InputStream(samplerate=sr, channels=1, dtype="int16", blocksize=block) as st:
            while not self._stop_listen.is_set() and time.time() - t0 < max_secs:
                data, _ = st.read(block)
                frames.append(data.copy())
                rms = float(np.sqrt(np.mean((data.astype(np.float32) / 32768.0) ** 2)))
                if noise is None or (not spoke and len(frames) <= 4):
                    # Speech can start immediately; never calibrate the gate to
                    # the user's first words and then mistake them for noise.
                    sample = min(rms, 0.004)
                    noise = sample if noise is None else (noise + sample) / 2
                thresh = max(0.012, (noise or 0) * 3.2)
                self.level = min(1.0, rms / max(thresh * 3, 1e-4))
                if rms > thresh:
                    spoke, silent_for = True, 0.0
                elif spoke:
                    silent_for += block / sr
                    if silent_for > end_silence:
                        break
                elif time.time() - t0 > wait_start:
                    break      # nobody spoke
        self.level = 0.0
        if not spoke:
            return b""
        pcm = np.concatenate(frames).tobytes()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr); w.writeframes(pcm)
        return buf.getvalue()

    def _transcribe_gemini(self, wav: bytes) -> str:
        key = (os.environ.get("GOOGLE_GEMINI_API_KEY") or config.GOOGLE_GEMINI_API_KEY or "").strip()
        if not key:
            raise RuntimeError("no Gemini key")
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        last = None
        for model in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
            try:
                r = client.models.generate_content(model=model, contents=[
                    types.Part.from_bytes(data=wav, mime_type="audio/wav"),
                    "Transcribe this speech exactly. Reply with only the words spoken, nothing else. "
                    "If there is no speech, reply with an empty string."])
                return (r.text or "").strip().strip('"')
            except Exception as e:
                last = e
        raise last or RuntimeError("transcription failed")

    def _transcribe_windows(self, wav: bytes) -> str:
        """Offline fallback: Windows' built-in speech recogniser."""
        if sys.platform != "win32":
            raise PetError("Offline speech recognition is only built in on Windows.")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
            path = f.name
        ps = ("Add-Type -AssemblyName System.Speech; "
              "$r = New-Object System.Speech.Recognition.SpeechRecognitionEngine; "
              f"$r.SetInputToWaveFile('{path.replace(chr(39), chr(39) * 2)}'); "
              "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); "
              "$o = @(); while ($x = $r.Recognize()) { $o += $x.Text }; $r.Dispose(); $o -join ' '")
        try:
            out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                                 timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if out.returncode:
                raise PetError("Windows speech recognition is unavailable. Check your speech language settings.")
            return out.stdout.strip()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    def record_more(self) -> bytes:
        """Blocking: the user paused mid-sentence — keep listening a little for the rest."""
        if not self._listen_lock.acquire(blocking=False):
            return b""
        self._listening = True
        try:
            if self._stop_listen.is_set():
                return b""
            return self._record(max_secs=20.0, wait_start=3.5)
        except Exception:
            return b""
        finally:
            self.level = 0.0
            self._listening = False
            self._listen_lock.release()

    def record_utterance(self) -> bytes:
        """Blocking: record one utterance (WAV bytes, empty if nobody spoke)."""
        if not self._listen_lock.acquire(blocking=False):
            raise PetError("Already listening.")
        self._listening = True
        self._stop_listen.clear()
        try:
            try:
                return self._record()
            except Exception as e:
                raise PetError(f"Couldn't use the microphone: {e}")
        finally:
            self.level = 0.0
            self._listening = False
            self._listen_lock.release()

    def transcribe_fallback(self, wav: bytes) -> str:
        """When the voice-chat transcriber (Groq / Gemini) can't answer: Gemini direct, then Windows."""
        try:
            return self._transcribe_gemini(wav)
        except Exception as e:
            log.info(f"[PET] Gemini transcription unavailable ({str(e)[:120]}); using Windows speech")
            try:
                return self._transcribe_windows(wav)
            except Exception as fallback_error:
                raise PetError("Couldn't transcribe your voice. Check your speech provider or Windows speech settings.") from fallback_error

    # ── voice out ──────────────────────────────────────────────────────
    @staticmethod
    def speakable(text: str, limit: int = 420) -> str:
        t = re.sub(r"```[\s\S]*?```", " (code is in the app) ", text or "")
        t = re.sub(r"`([^`]+)`", r"\1", t)
        t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
        t = re.sub(r"https?://\S+", "a link", t)
        t = re.sub(r"[*_#>|~]+", "", t)
        t = re.sub(r"^\s*[-•\d.)]+\s+", "", t, flags=re.M)
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) > limit:
            cut = t[:limit]
            end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
            t = (cut[:end + 1] if end > 120 else cut.rsplit(" ", 1)[0] + "…") + " The rest is in the app."
        return t

    async def speak(self, text: str) -> dict:
        import edge_tts
        say = self.speakable(text)
        if not say:
            return {"url": ""}
        voice = VOICES.get(self.state.get("character") or "echo", VOICES["echo"])
        aid = uuid.uuid4().hex[:12]
        path = self.audio_dir / f"{aid}.mp3"
        await edge_tts.Communicate(say, voice, rate="+4%").save(str(path))
        # keep the folder small
        files = sorted(self.audio_dir.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        for old in files[:-20]:
            try:
                old.unlink()
            except OSError:
                pass
        return {"url": f"/api/pet/audio/{aid}"}


pet = PetManager()
