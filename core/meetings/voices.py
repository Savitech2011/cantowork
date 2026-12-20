"""Optional: tell voices apart without captions ("Speaker 1, Speaker 2 …").

Canto hears everyone else in a call as one mixed stream, so it can't know who
spoke from the sound alone. With this switched on, each transcript line gets a
"voice fingerprint" (a speaker embedding); lines whose voices match get the same
label. Name a speaker once ("Speaker 2 is Priya") and Canto can remember that
voice for future meetings.

Nothing is installed until the user chooses it. Then a one-time ~50 MB download:
    sherpa-onnx (PyPI wheels, checked against PyPI's sha256)   ~20 MB
    CAM++ speaker model (k2-fsa GitHub release, pinned sha256)  ~29 MB
They're unpacked into data/meetings/voice-engine — not into the app — so this
works in the installed app too.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
import sys
import threading
import time
import zipfile
from pathlib import Path

import numpy as np

from utils.logger import get_logger

from .store import data_root, meetings

log = get_logger("meetings")

PKG_VERSION = "2.0.3"
MODEL_URL = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
             "wespeaker_en_voxceleb_CAM%2B%2B.onnx")
MODEL_FILE = "wespeaker_en_voxceleb_CAM++.onnx"
MODEL_SHA256 = "7acd352a0372de23ce49379b02864833b7f3f501b4ea25248fc977389f08e5fc"   # pinned
MATCH = 0.60               # cosine similarity: same voice within a meeting (same ≈ 0.85, different ≈ 0.4)
KNOWN = 0.62               # cosine similarity: a remembered voice from earlier meetings
MIN_SECONDS = 1.2          # shorter clips don't give a reliable fingerprint

_state = {"status": "missing", "done": 0, "total": 0, "step": "", "error": ""}
_install_task: asyncio.Task | None = None
_extractor = None
_lock = threading.Lock()


def engine_dir() -> Path:
    return data_root() / "voice-engine"       # created only when the user downloads it


def installed() -> bool:
    d = engine_dir()
    return (d / "ready.json").exists() and (d / MODEL_FILE).exists() and (d / "lib" / "sherpa_onnx").is_dir()


def status() -> dict:
    s = dict(_state)
    if installed():
        s["status"] = "ready"
    return s


def _emit():
    meetings.emit({"type": "voices", "voices": status()})


# ── install ───────────────────────────────────────────────────────────
def _wheel_tag() -> tuple[str, str]:
    py = f"cp{sys.version_info.major}{sys.version_info.minor}"
    if sys.platform == "win32":
        return py, "win_amd64"
    if sys.platform == "darwin":
        return py, "macosx"
    return py, "manylinux"


async def _pypi_files(client) -> list[dict]:
    py, plat = _wheel_tag()
    out = []
    for name in ("sherpa-onnx", "sherpa-onnx-core"):
        r = await client.get(f"https://pypi.org/pypi/{name}/{PKG_VERSION}/json", timeout=30)
        r.raise_for_status()
        urls = r.json()["urls"]
        pick = None
        for u in urls:
            fn = u["filename"]
            if not fn.endswith(".whl") or plat not in fn:
                continue
            if name == "sherpa-onnx" and py not in fn:
                continue
            if plat == "macosx" and "universal2" not in fn and "arm64" not in fn and "x86_64" not in fn:
                continue
            pick = u
            if plat != "macosx" or "universal2" in fn:
                break
        if not pick:
            raise RuntimeError(f"No {name} package for this computer ({py}, {plat}).")
        out.append({"name": pick["filename"], "url": pick["url"], "sha256": pick["digests"]["sha256"], "size": pick["size"]})
    return out


async def _download(client, url: str, dest: Path, sha256: str, label: str):
    h = hashlib.sha256()
    tmp = dest.with_suffix(dest.suffix + ".part")
    async with client.stream("GET", url, timeout=120, follow_redirects=True) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            async for chunk in r.aiter_bytes(256 * 1024):
                f.write(chunk)
                h.update(chunk)
                _state["done"] += len(chunk)
                _state["step"] = label
                if time.time() - _state.get("_last", 0) > 0.25:
                    _state["_last"] = time.time()
                    _emit()
    if sha256 and h.hexdigest() != sha256:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"The download of {label} was damaged (checksum didn't match). Try again.")
    tmp.replace(dest)
    return h.hexdigest()


async def _install():
    import httpx
    d = engine_dir()
    d.mkdir(parents=True, exist_ok=True)
    _state.update(status="downloading", done=0, total=0, step="Getting ready…", error="")
    _emit()
    try:
        async with httpx.AsyncClient(headers={"User-Agent": "CantoWork"}) as client:
            files = await _pypi_files(client)
            _state["total"] = sum(f["size"] for f in files) + 29_300_000
            _emit()
            dl = d / "downloads"
            dl.mkdir(exist_ok=True)
            for f in files:
                await _download(client, f["url"], dl / f["name"], f["sha256"], "Speech toolkit")
            model_hash = await _download(client, MODEL_URL, d / MODEL_FILE, MODEL_SHA256, "Voice model")
        _state.update(step="Unpacking…")
        _emit()
        lib = d / "lib"
        shutil.rmtree(lib, ignore_errors=True)
        lib.mkdir()

        def unpack():
            for f in files:
                with zipfile.ZipFile(dl / f["name"]) as z:
                    z.extractall(lib)
            shutil.rmtree(dl, ignore_errors=True)
        await asyncio.to_thread(unpack)
        _state.update(step="Checking it works…")
        _emit()
        await asyncio.to_thread(_load)
        (d / "ready.json").write_text(json.dumps({"version": PKG_VERSION, "model": MODEL_FILE, "model_sha256": model_hash,
                                                  "at": time.time()}), encoding="utf-8")
        _state.update(status="ready", step="Ready", done=_state["total"])
        meetings.update_settings({"voice_separation": True})
        log.info("[MEETINGS] voice separation installed")
    except Exception as e:
        log.warning("[MEETINGS] voice separation install failed: %s", e)
        _state.update(status="error", error=str(e)[:300])
    _emit()


def start_install() -> dict:
    global _install_task
    if installed():
        meetings.update_settings({"voice_separation": True})
        return status()
    if _install_task is None or _install_task.done():
        _state.update(status="downloading", done=0, total=0, step="Getting ready…", error="")
        _install_task = asyncio.get_running_loop().create_task(_install())
    return status()


def remove() -> dict:
    global _extractor
    _extractor = None
    meetings.update_settings({"voice_separation": False})
    shutil.rmtree(engine_dir(), ignore_errors=True)
    _state.update(status="missing", done=0, total=0, step="", error="")
    return status()


# ── fingerprints ──────────────────────────────────────────────────────
def _load():
    global _extractor
    with _lock:
        if _extractor is not None:
            return _extractor
        lib = str(engine_dir() / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import sherpa_onnx
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(engine_dir() / MODEL_FILE), num_threads=2,
                                                          debug=False, provider="cpu")
        if not cfg.validate():
            raise RuntimeError("The voice model didn't load.")
        _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
        return _extractor


def embed(samples: np.ndarray, rate: int = 16000) -> np.ndarray | None:
    """Voice fingerprint of mono float32 audio (None if too short / not ready)."""
    if len(samples) < MIN_SECONDS * rate or not installed():
        return None
    ex = _load()
    with _lock:
        st = ex.create_stream()
        st.accept_waveform(rate, samples.astype(np.float32))
        st.input_finished()
        if not ex.is_ready(st):
            return None
        v = np.array(ex.compute(st), dtype=np.float32)
    n = float(np.linalg.norm(v)) or 1.0
    return v / n


def read_wav(path: str | Path, t0: float = 0.0, t1: float | None = None) -> np.ndarray:
    import wave
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        w.setpos(int(t0 * rate))
        n = (int((t1 - t0) * rate) if t1 is not None else w.getnframes() - int(t0 * rate))
        raw = w.readframes(max(0, n))
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


# ── who is it? ────────────────────────────────────────────────────────
def _known() -> dict:
    try:
        return json.loads((data_root() / "voiceprints.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def assign(m: dict, vec: np.ndarray) -> str:
    """Label for this voice in meeting m: a remembered name, an existing Speaker N, or a new Speaker N."""
    spk = m.setdefault("voices", {})          # id -> {label, centroid, n, named}
    best_id, best = None, -1.0
    for vid, v in spk.items():
        s = float(np.dot(vec, np.array(v["centroid"], dtype=np.float32)))
        if s > best:
            best_id, best = vid, s
    if best_id is not None and best >= MATCH:
        v = spk[best_id]
        c = (np.array(v["centroid"], dtype=np.float32) * v["n"] + vec) / (v["n"] + 1)
        c /= (np.linalg.norm(c) or 1.0)
        v.update(centroid=c.round(5).tolist(), n=min(v["n"] + 1, 50))
        return v["label"]
    # a new voice in this meeting — maybe someone Canto already knows
    label = ""
    for name, kv in _known().items():
        if float(np.dot(vec, np.array(kv["centroid"], dtype=np.float32))) >= KNOWN:
            label = name
            break
    vid = f"v{len(spk) + 1}"
    if not label:
        label = f"Speaker {sum(1 for v in spk.values() if v['label'].startswith('Speaker ')) + 1}"
    spk[vid] = {"label": label, "centroid": vec.round(5).tolist(), "n": 1, "named": not label.startswith("Speaker ")}
    return label


def rename(m: dict, old: str, new: str, remember: bool) -> int:
    """Rename every line from voice `old` to `new`; optionally remember the voice for next time."""
    new = new.strip()[:60]
    if not new:
        return 0
    count = 0
    for s in m["segments"]:
        if s.get("who") == old and s.get("voice"):
            s["who"] = new
            count += 1
    for v in (m.get("voices") or {}).values():
        if v["label"] == old:
            v.update(label=new, named=True)
            if remember:
                known = _known()
                prev = known.get(new)
                c = np.array(v["centroid"], dtype=np.float32)
                if prev:
                    c = (np.array(prev["centroid"], dtype=np.float32) * prev.get("n", 1) + c * v["n"]) / (prev.get("n", 1) + v["n"])
                    c /= (np.linalg.norm(c) or 1.0)
                known[new] = {"centroid": c.round(5).tolist(), "n": (prev or {}).get("n", 0) + v["n"], "at": time.time()}
                (data_root() / "voiceprints.json").write_text(json.dumps(known), encoding="utf-8")
    meetings.save(m)
    return count


def forget_all():
    (data_root() / "voiceprints.json").unlink(missing_ok=True)


def enabled() -> bool:
    return bool(meetings.settings().get("voice_separation")) and installed()
