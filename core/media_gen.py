"""
Quality AI images and video from the person's own paid providers.

Every tool that makes pictures or footage (generate_image in chat, Canto Design, marketing,
Business Builder, generate_ai_video) asks this module first. When the person has added a key
for one of the providers below (Settings → Set up → AI images and video), that provider makes
the picture or clip; when none is set up, or they all fail, the callers fall back to the free
ones they always had (NVIDIA FLUX → Pollinations for images, Hugging Face → Kaggle for video).

Built-in providers   fal · Higgsfield · MiniMax · Kling · Runway · Luma · Replicate · OpenAI
Custom endpoints     any server that speaks the OpenAI Images API, the OpenAI Videos API, or
                     fal's queue API, at a base URL the person enters (their key goes in the Wallet)

Preferences (which provider for images / video, model overrides, custom endpoints) live in
media_providers.json next to the Wallet. Keys are never stored there.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import os
import re
import time
import uuid
from pathlib import Path

import httpx

from utils.logger import get_logger

log = get_logger(__name__)

IMAGE_TIMEOUT = 300
VIDEO_TIMEOUT = 25 * 60

# ── catalog ───────────────────────────────────────────────────────────────
# env: the Wallet / environment name of the key.  models: defaults the person can override.
PROVIDERS: dict[str, dict] = {
    "fal": {
        "name": "fal", "env": "FAL_KEY", "kinds": ["image", "video"],
        "what": "Hundreds of top models in one key: FLUX, Kling, Veo, Seedream, Hailuo…",
        "url": "https://fal.ai/dashboard/keys", "free": "Pay as you go · free credits to try",
        "steps": "Visit {link} → sign up or sign in → Add key → copy it → paste it here.",
        "models": {"image": "fal-ai/flux-pro/v1.1-ultra", "video": "fal-ai/kling-video/v2.6/pro/text-to-video",
                   "i2v": "fal-ai/kling-video/v2.6/pro/image-to-video"},
    },
    "higgsfield": {
        "name": "Higgsfield", "env": "HIGGSFIELD_API_KEY", "kinds": ["image", "video"],
        "what": "Cinematic video (Kling 4.5, Hailuo, Seedance) and Soul photos.",
        "url": "https://console.higgsfield.ai", "free": "Pay as you go",
        "steps": "Visit {link} → sign in → API keys → Create → copy the key ID and the secret → "
                 "paste them here as KEY_ID:SECRET.",
        "models": {"image": "higgsfield-ai/soul/v2/standard", "video": "kling-video/v4.5-preview/text-to-video",
                   "i2v": "kling-video/v4.5-preview/image-to-video"},
    },
    "minimax": {
        "name": "MiniMax (Hailuo)", "env": "MINIMAX_API_KEY", "kinds": ["image", "video"],
        "what": "Hailuo 2.3 video, great with people and motion, plus image-01 pictures.",
        "url": "https://platform.minimax.io/user-center/basic-information/interface-key", "free": "Pay as you go",
        "steps": "Visit {link} → sign up or sign in → Account Management → API Keys → Create new secret key → "
                 "copy it → paste it here.",
        "models": {"image": "image-01", "video": "MiniMax-Hailuo-2.3", "i2v": "MiniMax-Hailuo-2.3"},
    },
    "kling": {
        "name": "Kling", "env": "KLING_API_KEY", "kinds": ["image", "video"],
        "what": "Kling 2.6 video and Kling Image 4.0, straight from Kling.",
        "url": "https://kling.ai/dev/api-key", "free": "Resource packs",
        "steps": "Visit {link} → sign in → + Create a new API Key → name it → copy the key (shown once) → paste it here.",
        "models": {"image": "kling-4.0", "video": "kling-2.6", "i2v": "kling-2.6"},
    },
    "runway": {
        "name": "Runway", "env": "RUNWAY_API_KEY", "kinds": ["image", "video"],
        "what": "Gen-4 images, Gen-4 Turbo and Gen-4.5 video.",
        "url": "https://dev.runwayml.com", "free": "Pay as you go",
        "steps": "Visit {link} → sign in → API Keys → Create new key → copy it → paste it here (add credits under Billing).",
        "models": {"image": "gen4_image", "video": "gen4.5", "i2v": "gen4_turbo"},
    },
    "luma": {
        "name": "Luma", "env": "LUMA_API_KEY", "kinds": ["image", "video"],
        "what": "Ray 2 video and Photon images.",
        "url": "https://lumalabs.ai/api/keys", "free": "Pay as you go",
        "steps": "Visit {link} → sign in → Create key → copy it → paste it here (add credits under Billing).",
        "models": {"image": "photon-1", "video": "ray-2", "i2v": ""},
    },
    "replicate": {
        "name": "Replicate", "env": "REPLICATE_API_TOKEN", "kinds": ["image", "video"],
        "what": "Thousands of open models, run in the cloud.",
        "url": "https://replicate.com/account/api-tokens", "free": "Pay as you go",
        "steps": "Visit {link} → sign in → Create token → copy it (starts with r8_) → paste it here.",
        "models": {"image": "black-forest-labs/flux-1.1-pro", "video": "minimax/video-01", "i2v": "minimax/video-01"},
    },
    "openai": {
        "name": "OpenAI images", "env": "OPENAI_IMAGES_API_KEY", "kinds": ["image"],
        "what": "GPT image models: strong at following detailed prompts.",
        "url": "https://platform.openai.com/api-keys", "free": "Pay as you go",
        "steps": "Visit {link} → sign in → Create new secret key → copy it (starts with sk-) → paste it here.",
        "models": {"image": "gpt-image-2.6-flare"},
    },
}
ORDER = list(PROVIDERS)

CUSTOM_STYLES = {
    "openai-images": {"label": "OpenAI-compatible images (POST /images/generations)", "kind": "image"},
    "openai-videos": {"label": "OpenAI-compatible videos (POST /videos)", "kind": "video"},
    "fal-queue-image": {"label": "fal-style queue, images", "kind": "image"},
    "fal-queue-video": {"label": "fal-style queue, video", "kind": "video"},
}


class MediaGenError(RuntimeError):
    pass


# ── preferences (no secrets) ──────────────────────────────────────────────
def _prefs_path() -> Path:
    override = os.environ.get("CANTOWORK_MEDIA_PREFS_PATH")
    if override:
        return Path(override)
    from utils.paths import default_user_root
    return Path(default_user_root()) / "media_providers.json"


def load_prefs() -> dict:
    try:
        d = json.loads(_prefs_path().read_text(encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("image", "auto")
    d.setdefault("video", "auto")
    d.setdefault("models", {})
    d.setdefault("custom", [])
    return d


def save_prefs(d: dict) -> None:
    p = _prefs_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def _custom_env(cid: str) -> str:
    return "MEDIA_CUSTOM_" + re.sub(r"[^A-Z0-9]", "_", cid.upper()) + "_KEY"


def _key(env: str) -> str:
    return (os.environ.get(env) or "").strip()


def model_for(pid: str, kind: str) -> str:
    over = (load_prefs()["models"].get(pid) or {}).get(kind)
    return (over or PROVIDERS.get(pid, {}).get("models", {}).get(kind) or "").strip()


def configured(kind: str) -> list[str]:
    """Providers (built-in ids and custom:<id>) with a key, in the order they'll be tried."""
    prefs = load_prefs()
    ids = [p for p in ORDER if kind in PROVIDERS[p]["kinds"] and _key(PROVIDERS[p]["env"])]
    ids += [f"custom:{c['id']}" for c in prefs["custom"]
            if CUSTOM_STYLES.get(c.get("style"), {}).get("kind") == kind and c.get("base_url")]
    want = prefs.get(kind) or "auto"
    if want == "free":
        return []
    if want != "auto" and want in ids:
        ids.remove(want)
        ids.insert(0, want)
    return ids


def state() -> dict:
    prefs = load_prefs()
    return {
        "providers": [{"id": pid, **{k: v for k, v in p.items() if k != "models"},
                       "set": bool(_key(p["env"])),
                       "models": {k: model_for(pid, k) for k in p["models"]},
                       "default_models": p["models"]} for pid, p in PROVIDERS.items()],
        "custom": [dict(c, set=bool(_key(_custom_env(c["id"])))) for c in prefs["custom"]],
        "styles": CUSTOM_STYLES,
        "image": prefs["image"], "video": prefs["video"],
        "active": {"image": (configured("image") or ["free"])[0], "video": (configured("video") or ["free"])[0]},
    }


def set_choice(kind: str, value: str) -> None:
    if kind not in ("image", "video"):
        raise ValueError("kind must be image or video")
    prefs = load_prefs()
    valid = {"auto", "free"} | {p for p in ORDER if kind in PROVIDERS[p]["kinds"]} | \
            {f"custom:{c['id']}" for c in prefs["custom"]}
    if value not in valid:
        raise ValueError("Unknown provider.")
    prefs[kind] = value
    save_prefs(prefs)


def set_model(pid: str, kind: str, model: str) -> None:
    if pid not in PROVIDERS or kind not in PROVIDERS[pid]["models"]:
        raise ValueError("Unknown provider or kind.")
    model = model.strip()
    if model and not re.fullmatch(r"[A-Za-z0-9._:/\-]{1,120}", model):
        raise ValueError("Model names can use letters, numbers and . _ : / - only.")
    prefs = load_prefs()
    prefs["models"].setdefault(pid, {})[kind] = model
    save_prefs(prefs)


def save_custom(name: str, style: str, base_url: str, model: str, key: str = "", cid: str = "") -> dict:
    if style not in CUSTOM_STYLES:
        raise ValueError("Pick how the endpoint works.")
    base_url = base_url.strip().rstrip("/")
    if not re.match(r"^https?://[^\s]+$", base_url):
        raise ValueError("The base URL must start with http:// or https://")
    name = (name or "").strip()[:60] or base_url.split("//", 1)[-1].split("/", 1)[0]
    prefs = load_prefs()
    cid = cid or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:30] or uuid.uuid4().hex[:8]
    entry = {"id": cid, "name": name, "style": style, "base_url": base_url, "model": model.strip()[:120]}
    prefs["custom"] = [c for c in prefs["custom"] if c["id"] != cid] + [entry]
    save_prefs(prefs)
    if key.strip():
        from core import wallet
        wallet.put(_custom_env(cid), key.strip(), kind="app", note=f"Custom media endpoint · {name}")
    return entry


def delete_custom(cid: str) -> None:
    prefs = load_prefs()
    prefs["custom"] = [c for c in prefs["custom"] if c["id"] != cid]
    for kind in ("image", "video"):
        if prefs.get(kind) == f"custom:{cid}":
            prefs[kind] = "auto"
    save_prefs(prefs)
    try:
        from core import wallet
        wallet.delete(_custom_env(cid))
    except Exception:
        pass
    os.environ.pop(_custom_env(cid), None)


# ── helpers ───────────────────────────────────────────────────────────────
def _ratio_value(r: str) -> float:
    a, b = re.split(r"[:x]", r)
    return float(a) / float(b)


def nearest_ratio(w: int, h: int, options: list[str]) -> str:
    target = math.log(max(1e-3, w / max(1, h)))
    return min(options, key=lambda r: abs(math.log(_ratio_value(r)) - target))


def _jpeg_data_uri(path: str, max_side: int = 1536, quality: int = 90, raw: bool = False) -> str:
    """The start frame as a JPEG data URI (or bare base64 with raw=True), kept reasonably small."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return b64 if raw else "data:image/jpeg;base64," + b64


def _pick_duration(seconds: float, allowed: list[int]) -> int:
    return min(allowed, key=lambda a: (abs(a - seconds), a))


async def _download(url: str, out_path: str, headers: dict | None = None) -> str:
    if url.startswith("data:"):
        data = base64.b64decode(url.split(",", 1)[1])
    else:
        async with httpx.AsyncClient(timeout=300, follow_redirects=True) as c:
            r = await c.get(url, headers=headers or {})
            if r.status_code >= 400:
                raise MediaGenError(f"couldn't download the result ({r.status_code})")
            data = r.content
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)
    return out_path


def _match_extension(path: str) -> None:
    """Providers send JPEG, PNG or WebP; re-save so the bytes match the file name."""
    from PIL import Image
    want = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}.get(os.path.splitext(path)[1].lower())
    with Image.open(path) as im:
        if not want or im.format == want:
            return
        im = im.convert("RGB") if want == "JPEG" else im.copy()
    im.save(path, want, **({"quality": 93} if want == "JPEG" else {}))


def _err(provider: str, r: httpx.Response) -> MediaGenError:
    if r.status_code in (401, 403):
        return MediaGenError(f"{provider} rejected the key ({r.status_code})")
    if r.status_code == 402:
        return MediaGenError(f"{provider}: out of credits (402)")
    if r.status_code == 429:
        return MediaGenError(f"{provider}: rate limit or queue full (429)")
    try:
        detail = json.dumps(r.json())[:240]
    except Exception:
        detail = r.text[:240]
    return MediaGenError(f"{provider} {r.status_code}: {detail}")


async def _poll(fetch, done, timeout: float, start: float = 3, cap: float = 10):
    """Call fetch() until done(result) returns a value; done raises on failure."""
    t0, wait = time.time(), start
    while True:
        res = await fetch()
        out = done(res)
        if out is not None:
            return out
        if time.time() - t0 > timeout:
            raise MediaGenError("timed out waiting for the result")
        await asyncio.sleep(wait)
        wait = min(cap, wait * 1.5)


# ── fal (and fal-style custom queues) ─────────────────────────────────────
async def _fal_run(key: str, model: str, body: dict, timeout: float, base: str = "https://queue.fal.run",
                   label: str = "fal") -> dict:
    h = {"Authorization": f"Key {key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{base}/{model.strip('/')}", headers=h, json=body)
        if r.status_code >= 400:
            raise _err(label, r)
        sub = r.json()
        status_url, response_url = sub.get("status_url"), sub.get("response_url")
        if not status_url or not response_url:
            raise MediaGenError(f"{label}: unexpected reply {str(sub)[:200]}")

        async def fetch():
            s = await c.get(status_url, headers=h)
            if s.status_code >= 400 and s.status_code != 202:
                raise _err(label, s)
            return s.json()

        def done(s):
            if s.get("status") == "COMPLETED":
                if s.get("error"):
                    raise MediaGenError(f"{label}: {str(s['error'])[:240]}")
                return True
            return None

        await _poll(fetch, done, timeout)
        res = await c.get(response_url, headers=h)
        if res.status_code >= 400:
            raise _err(label, res)
        return res.json()


async def _fal_image(prompt, w, h, out, seed, key, model, base="https://queue.fal.run", label="fal"):
    body = {"prompt": prompt, "aspect_ratio": nearest_ratio(w, h, ["21:9", "16:9", "4:3", "3:2", "1:1", "2:3", "3:4",
                                                                   "9:16", "9:21"]), "num_images": 1}
    if "flux-pro" in model:
        body["output_format"] = "png"
    if seed:
        body["seed"] = seed
    d = await _fal_run(key, model, body, IMAGE_TIMEOUT, base, label)
    url = ((d.get("images") or [{}])[0] or {}).get("url") or (d.get("image") or {}).get("url")
    if not url:
        raise MediaGenError(f"{label} sent no image")
    return await _download(url, out)


async def _fal_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v,
                     base="https://queue.fal.run", label="fal"):
    dur = str(_pick_duration(seconds, [5, 10]))
    if image and model_i2v:
        body = {"prompt": prompt, "duration": dur, "generate_audio": False}
        uri = _jpeg_data_uri(image)
        body["start_image_url" if "kling-video" in model_i2v else "image_url"] = uri
        d = await _fal_run(key, model_i2v, body, VIDEO_TIMEOUT, base, label)
    else:
        body = {"prompt": prompt, "duration": dur, "generate_audio": False,
                "aspect_ratio": nearest_ratio(w, h, ["16:9", "9:16", "1:1"])}
        d = await _fal_run(key, model_t2v, body, VIDEO_TIMEOUT, base, label)
    url = (d.get("video") or {}).get("url")
    if not url:
        raise MediaGenError(f"{label} sent no video")
    return await _download(url, out)


# ── Higgsfield ────────────────────────────────────────────────────────────
HF_BASE = "https://api.higgsfield.ai"


def _hf_headers(key: str) -> dict:
    if ":" not in key:
        raise MediaGenError("Higgsfield needs the key as KEY_ID:SECRET")
    return {"Authorization": f"Key {key}", "Content-Type": "application/json"}


async def _hf_run(key: str, model: str, body: dict, timeout: float) -> dict:
    h = _hf_headers(key)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{HF_BASE}/{model.strip('/')}", headers=h, json=body)
        if r.status_code >= 400:
            raise _err("Higgsfield", r)
        sub = r.json()
        status_url = sub.get("status_url") or f"{HF_BASE}/requests/{sub.get('request_id')}/status"

        async def fetch():
            s = await c.get(status_url, headers=h)
            if s.status_code >= 400:
                raise _err("Higgsfield", s)
            return s.json()

        def done(s):
            st = s.get("status")
            if st == "completed":
                return s
            if st in ("failed", "nsfw", "canceled"):
                raise MediaGenError(f"Higgsfield: {st} {str(s.get('error') or '')[:200]}")
            return None

        return await _poll(fetch, done, timeout, start=2, cap=10)


async def _hf_upload(key: str, path: str) -> str:
    from PIL import Image
    buf = io.BytesIO()
    im = Image.open(path).convert("RGB")
    im.thumbnail((2048, 2048))
    im.save(buf, "JPEG", quality=92)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{HF_BASE}/files/generate-upload-url", headers=_hf_headers(key),
                         json={"content_type": "image/jpeg"})
        if r.status_code >= 400:
            raise _err("Higgsfield", r)
        u = r.json()
        put = await c.put(u["upload_url"], content=buf.getvalue(),
                          headers=u.get("upload_headers") or {"Content-Type": "image/jpeg"})
        if put.status_code >= 400:
            raise MediaGenError(f"Higgsfield upload failed ({put.status_code})")
        return u["public_url"]


async def _higgsfield_image(prompt, w, h, out, seed, key, model):
    body = {"prompt": prompt, "aspect_ratio": nearest_ratio(w, h, ["9:16", "16:9", "4:3", "3:4", "1:1", "2:3", "3:2"])}
    if "soul" in model:
        body["resolution"] = "1080p"
        if seed:
            body["seed"] = max(1, min(1_000_000, int(seed) % 1_000_000 or 1))
    d = await _hf_run(key, model, body, IMAGE_TIMEOUT)
    url = ((d.get("images") or [{}])[0] or {}).get("url")
    if not url:
        raise MediaGenError("Higgsfield sent no image")
    return await _download(url, out)


async def _higgsfield_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    if image and model_i2v:
        body = {"image_url": await _hf_upload(key, image), "prompt": prompt}
        model = model_i2v
    else:
        body = {"prompt": prompt, "aspect_ratio": nearest_ratio(w, h, ["21:9", "16:9", "4:3", "1:1", "3:4", "9:16"])}
        model = model_t2v
    if "hailuo" in model:
        body["duration"] = _pick_duration(seconds, [6, 10])
    else:
        body["duration"] = max(3, int(round(seconds)))
        body["resolution"] = "1080p"
    d = await _hf_run(key, model, body, VIDEO_TIMEOUT)
    url = (d.get("video") or {}).get("url")
    if not url:
        raise MediaGenError("Higgsfield sent no video")
    return await _download(url, out)


# ── MiniMax ───────────────────────────────────────────────────────────────
MM_BASE = "https://api.minimax.io"


def _mm_check(d: dict):
    br = d.get("base_resp") or {}
    if br.get("status_code") not in (0, None):
        code = br.get("status_code")
        msg = br.get("status_msg") or ""
        if code in (1004, 2049):
            raise MediaGenError("MiniMax rejected the key")
        if code == 1008:
            raise MediaGenError("MiniMax: out of credits")
        raise MediaGenError(f"MiniMax {code}: {msg[:200]}")


async def _minimax_image(prompt, w, h, out, seed, key, model):
    body = {"model": model or "image-01", "prompt": prompt[:1500], "response_format": "base64", "n": 1,
            "aspect_ratio": nearest_ratio(w, h, ["1:1", "16:9", "4:3", "3:2", "2:3", "3:4", "9:16", "21:9"])}
    if seed:
        body["seed"] = int(seed)
    async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT) as c:
        r = await c.post(f"{MM_BASE}/v1/image_generation", headers={"Authorization": f"Bearer {key}"}, json=body)
    if r.status_code >= 400:
        raise _err("MiniMax", r)
    d = r.json()
    _mm_check(d)
    b64 = ((d.get("data") or {}).get("image_base64") or [None])[0]
    if not b64:
        raise MediaGenError("MiniMax sent no image")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as f:
        f.write(base64.b64decode(b64))
    return out


async def _minimax_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    h_ = {"Authorization": f"Bearer {key}"}
    body = {"model": (model_i2v if image else model_t2v) or "MiniMax-Hailuo-2.3", "prompt": prompt[:2000],
            "duration": _pick_duration(seconds, [6, 10]), "resolution": "768P"}
    if image:
        body["first_frame_image"] = _jpeg_data_uri(image)
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{MM_BASE}/v1/video_generation", headers=h_, json=body)
        if r.status_code >= 400:
            raise _err("MiniMax", r)
        d = r.json()
        _mm_check(d)
        task = d.get("task_id")
        if not task:
            raise MediaGenError("MiniMax sent no task id")

        async def fetch():
            s = await c.get(f"{MM_BASE}/v1/query/video_generation", headers=h_, params={"task_id": task})
            if s.status_code >= 400:
                raise _err("MiniMax", s)
            return s.json()

        def done(s):
            _mm_check(s)
            if s.get("status") == "Success":
                return s.get("file_id")
            if s.get("status") == "Fail":
                raise MediaGenError("MiniMax: the video failed")
            return None

        file_id = await _poll(fetch, done, VIDEO_TIMEOUT, start=8, cap=15)
        f = await c.get(f"{MM_BASE}/v1/files/retrieve", headers=h_, params={"file_id": file_id})
        if f.status_code >= 400:
            raise _err("MiniMax", f)
        url = (f.json().get("file") or {}).get("download_url")
    if not url:
        raise MediaGenError("MiniMax sent no download link")
    return await _download(url, out)


# ── Kling ─────────────────────────────────────────────────────────────────
KL_BASE = "https://api-singapore.klingai.com"


async def _kling_run(key: str, path: str, body: dict, kind: str, timeout: float) -> str:
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{KL_BASE}/{path}", headers=h, json=body)
        if r.status_code >= 400:
            raise _err("Kling", r)
        d = r.json()
        if d.get("code") not in (0, None):
            raise MediaGenError(f"Kling {d.get('code')}: {str(d.get('message'))[:200]}")
        tid = (d.get("data") or {}).get("id")
        if not tid:
            raise MediaGenError("Kling sent no task id")

        async def fetch():
            s = await c.get(f"{KL_BASE}/tasks", headers=h, params={"task_ids": tid})
            if s.status_code >= 400:
                raise _err("Kling", s)
            return s.json()

        def done(s):
            item = (s.get("data") or [{}])[0] or {}
            if item.get("status") == "succeeded":
                for o in item.get("outputs") or []:
                    if o.get("type") == kind and o.get("url"):
                        return o["url"]
                raise MediaGenError("Kling finished without a result")
            if item.get("status") == "failed":
                raise MediaGenError(f"Kling: {str(item.get('message') or 'failed')[:200]}")
            return None

        return await _poll(fetch, done, timeout, start=5, cap=15)


async def _kling_image(prompt, w, h, out, seed, key, model):
    body = {"contents": [{"type": "prompt", "text": prompt[:2500]}],
            "settings": {"n": 1, "resolution": "2k",
                         "aspect_ratio": nearest_ratio(w, h, ["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3", "21:9"])}}
    url = await _kling_run(key, f"image-generation/{model or 'kling-4.0'}", body, "image", IMAGE_TIMEOUT)
    return await _download(url, out)


async def _kling_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    settings = {"resolution": "1080p", "duration": _pick_duration(seconds, [5, 10]), "audio": "off"}
    if image:
        body = {"contents": [{"type": "prompt", "text": prompt[:2500]},
                             {"type": "first_frame", "url": _jpeg_data_uri(image, raw=True)}], "settings": settings}
        path = f"image-to-video/{model_i2v or 'kling-2.6'}"
    else:
        settings["aspect_ratio"] = nearest_ratio(w, h, ["16:9", "9:16", "1:1"])
        body = {"prompt": prompt[:2500], "settings": settings}
        path = f"text-to-video/{model_t2v or 'kling-2.6'}"
    url = await _kling_run(key, path, body, "video", VIDEO_TIMEOUT)
    return await _download(url, out)


# ── Runway ────────────────────────────────────────────────────────────────
RW_BASE = "https://api.dev.runwayml.com"


async def _runway_run(key: str, path: str, body: dict, timeout: float) -> str:
    h = {"Authorization": f"Bearer {key}", "X-Runway-Version": "2024-11-06", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{RW_BASE}/v1/{path}", headers=h, json=body)
        if r.status_code >= 400:
            raise _err("Runway", r)
        tid = r.json().get("id")

        async def fetch():
            s = await c.get(f"{RW_BASE}/v1/tasks/{tid}", headers=h)
            if s.status_code >= 400:
                raise _err("Runway", s)
            return s.json()

        def done(s):
            if s.get("status") == "SUCCEEDED":
                return (s.get("output") or [None])[0]
            if s.get("status") in ("FAILED", "CANCELLED"):
                raise MediaGenError(f"Runway: {str(s.get('failure') or s.get('status'))[:200]}")
            return None

        url = await _poll(fetch, done, timeout, start=5, cap=10)
    if not url:
        raise MediaGenError("Runway sent no result")
    return url


async def _runway_image(prompt, w, h, out, seed, key, model):
    ratios = ["1024:1024", "1080:1080", "1168:880", "1360:768", "1440:1080", "1080:1440", "1808:768", "1920:1080",
              "1080:1920", "2112:912", "1280:720", "720:1280", "720:720", "960:720", "720:960", "1680:720"]
    body = {"model": model or "gen4_image", "promptText": prompt[:1000], "ratio": nearest_ratio(w, h, ratios)}
    if seed:
        body["seed"] = int(seed) % 4294967295
    return await _download(await _runway_run(key, "text_to_image", body, IMAGE_TIMEOUT), out)


async def _runway_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    if not image:
        body = {"model": model_t2v or "gen4.5", "promptText": prompt[:1000],
                "ratio": nearest_ratio(w, h, ["1280:720", "720:1280"]), "duration": max(2, min(10, round(seconds)))}
        return await _download(await _runway_run(key, "text_to_video", body, VIDEO_TIMEOUT), out)
    body = {"model": model_i2v or "gen4_turbo", "promptText": prompt[:1000],
            "promptImage": _jpeg_data_uri(image, max_side=1280, quality=85),
            "ratio": nearest_ratio(w, h, ["1280:720", "720:1280", "1104:832", "832:1104", "960:960", "1584:672"]),
            "duration": _pick_duration(seconds, [5, 10])}
    return await _download(await _runway_run(key, "image_to_video", body, VIDEO_TIMEOUT), out)


# ── Luma ──────────────────────────────────────────────────────────────────
LU_BASE = "https://api.lumalabs.ai/dream-machine/v1"
LU_RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4", "21:9", "9:21"]


async def _luma_run(key: str, path: str, body: dict, asset: str, timeout: float) -> str:
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{LU_BASE}/{path}", headers=h, json=body)
        if r.status_code >= 400:
            raise _err("Luma", r)
        gid = r.json().get("id")

        async def fetch():
            s = await c.get(f"{LU_BASE}/generations/{gid}", headers=h)
            if s.status_code >= 400:
                raise _err("Luma", s)
            return s.json()

        def done(s):
            if s.get("state") == "completed":
                return (s.get("assets") or {}).get(asset)
            if s.get("state") == "failed":
                raise MediaGenError(f"Luma: {str(s.get('failure_reason') or 'failed')[:200]}")
            return None

        url = await _poll(fetch, done, timeout, start=4, cap=10)
    if not url:
        raise MediaGenError("Luma sent no result")
    return url


async def _luma_image(prompt, w, h, out, seed, key, model):
    body = {"model": model or "photon-1", "prompt": prompt, "aspect_ratio": nearest_ratio(w, h, LU_RATIOS)}
    return await _download(await _luma_run(key, "generations/image", body, "image", IMAGE_TIMEOUT), out)


async def _luma_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    # Luma only takes start frames by public URL, so it animates from the prompt alone
    body = {"model": model_t2v or "ray-2", "prompt": prompt, "aspect_ratio": nearest_ratio(w, h, LU_RATIOS),
            "resolution": "720p", "duration": "9s" if seconds > 7 else "5s"}
    return await _download(await _luma_run(key, "generations", body, "video", VIDEO_TIMEOUT), out)


# ── Replicate ─────────────────────────────────────────────────────────────
async def _replicate_run(key: str, model: str, inp: dict, timeout: float) -> str:
    h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Prefer": "wait=60"}
    async with httpx.AsyncClient(timeout=90) as c:
        r = await c.post(f"https://api.replicate.com/v1/models/{model.strip('/')}/predictions", headers=h,
                         json={"input": inp})
        if r.status_code >= 400:
            raise _err("Replicate", r)
        d = r.json()
        get_url = (d.get("urls") or {}).get("get")

        def done(s):
            if s.get("status") == "succeeded":
                o = s.get("output")
                return (o[0] if isinstance(o, list) and o else o) or ""
            if s.get("status") in ("failed", "canceled"):
                raise MediaGenError(f"Replicate: {str(s.get('error') or s.get('status'))[:200]}")
            return None

        first = done(d)
        if first is not None:
            return first

        async def fetch():
            s = await c.get(get_url, headers={"Authorization": f"Bearer {key}"})
            if s.status_code >= 400:
                raise _err("Replicate", s)
            return s.json()

        return await _poll(fetch, done, timeout, start=3, cap=10)


async def _replicate_image(prompt, w, h, out, seed, key, model):
    inp = {"prompt": prompt, "aspect_ratio": nearest_ratio(w, h, ["1:1", "16:9", "3:2", "2:3", "4:5", "5:4", "9:16",
                                                                  "3:4", "4:3"]), "output_format": "png"}
    if seed:
        inp["seed"] = int(seed)
    url = await _replicate_run(key, model, inp, IMAGE_TIMEOUT)
    if not url:
        raise MediaGenError("Replicate sent no image")
    return await _download(url, out, {"Authorization": f"Bearer {key}"})


async def _replicate_video(prompt, image, seconds, w, h, out, key, model_t2v, model_i2v):
    inp = {"prompt": prompt}
    if image and model_i2v:
        inp["first_frame_image"] = _jpeg_data_uri(image, max_side=768, quality=80)
    url = await _replicate_run(key, (model_i2v if image else model_t2v) or "minimax/video-01", inp, VIDEO_TIMEOUT)
    if not url:
        raise MediaGenError("Replicate sent no video")
    return await _download(url, out, {"Authorization": f"Bearer {key}"})


# ── OpenAI-style images and videos (OpenAI itself, and custom endpoints) ──
async def _openai_images(prompt, w, h, out, key, model, base="https://api.openai.com/v1", label="OpenAI"):
    size = {"1:1": "1024x1024", "3:2": "1536x1024", "2:3": "1024x1536"}[nearest_ratio(w, h, ["1:1", "3:2", "2:3"])]
    body = {"prompt": prompt, "size": size, "n": 1}
    if model:
        body["model"] = model
    async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT) as c:
        r = await c.post(f"{base}/images/generations", headers={"Authorization": f"Bearer {key}"}, json=body)
    if r.status_code >= 400:
        raise _err(label, r)
    item = ((r.json().get("data") or [{}])[0]) or {}
    if item.get("b64_json"):
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "wb") as f:
            f.write(base64.b64decode(item["b64_json"]))
        return out
    if item.get("url"):
        return await _download(item["url"], out)
    raise MediaGenError(f"{label} sent no image")


async def _openai_videos(prompt, image, seconds, w, h, out, key, model, base, label):
    h_ = {"Authorization": f"Bearer {key}"}
    portrait = h > w
    body = {"prompt": prompt, "seconds": str(_pick_duration(seconds, [4, 8, 12])),
            "size": "720x1280" if portrait else "1280x720"}
    if model:
        body["model"] = model
    if image:
        body["input_reference"] = {"image_url": _jpeg_data_uri(image, max_side=1280)}
    async with httpx.AsyncClient(timeout=60) as c:
        r = await c.post(f"{base}/videos", headers=h_, json=body)
        if r.status_code >= 400:
            raise _err(label, r)
        vid = r.json().get("id")

        async def fetch():
            s = await c.get(f"{base}/videos/{vid}", headers=h_)
            if s.status_code >= 400:
                raise _err(label, s)
            return s.json()

        def done(s):
            if s.get("status") == "completed":
                return True
            if s.get("status") == "failed":
                raise MediaGenError(f"{label}: {str(s.get('error') or 'failed')[:200]}")
            return None

        await _poll(fetch, done, VIDEO_TIMEOUT, start=5, cap=15)
    return await _download(f"{base}/videos/{vid}/content", out, h_)


# ── dispatch ──────────────────────────────────────────────────────────────
_IMAGE_FNS = {"fal": _fal_image, "higgsfield": _higgsfield_image, "minimax": _minimax_image, "kling": _kling_image,
              "runway": _runway_image, "luma": _luma_image, "replicate": _replicate_image}
_VIDEO_FNS = {"fal": _fal_video, "higgsfield": _higgsfield_video, "minimax": _minimax_video, "kling": _kling_video,
              "runway": _runway_video, "luma": _luma_video, "replicate": _replicate_video}


def _custom(cid: str) -> dict:
    c = next((c for c in load_prefs()["custom"] if c["id"] == cid), None)
    if not c:
        raise MediaGenError("that custom endpoint was removed")
    return c


async def _image_with(pid: str, prompt, w, h, out, seed):
    if pid.startswith("custom:"):
        c = _custom(pid[7:])
        key = _key(_custom_env(c["id"]))
        if c["style"] == "openai-images":
            return await _openai_images(prompt, w, h, out, key, c.get("model"), c["base_url"], c["name"])
        return await _fal_image(prompt, w, h, out, seed, key, c.get("model") or "", c["base_url"], c["name"])
    key = _key(PROVIDERS[pid]["env"])
    if pid == "openai":
        return await _openai_images(prompt, w, h, out, key, model_for(pid, "image"))
    return await _IMAGE_FNS[pid](prompt, w, h, out, seed, key, model_for(pid, "image"))


async def _video_with(pid: str, prompt, image, seconds, w, h, out):
    if pid.startswith("custom:"):
        c = _custom(pid[7:])
        key = _key(_custom_env(c["id"]))
        if c["style"] == "openai-videos":
            return await _openai_videos(prompt, image, seconds, w, h, out, key, c.get("model"), c["base_url"], c["name"])
        m = c.get("model") or ""
        return await _fal_video(prompt, image, seconds, w, h, out, key, m, m, c["base_url"], c["name"])
    return await _VIDEO_FNS[pid](prompt, image, seconds, w, h, out, _key(PROVIDERS[pid]["env"]),
                                 model_for(pid, "video"), model_for(pid, "i2v"))


def _label(pid: str) -> str:
    if pid.startswith("custom:"):
        try:
            return _custom(pid[7:])["name"]
        except MediaGenError:
            return pid
    return PROVIDERS[pid]["name"]


async def generate_image(prompt: str, width: int, height: int, out_path: str, seed: int | None = None) -> dict:
    """Make one image with the person's own providers. → {path, provider}. Raises MediaGenError
    when none is set up or every one failed (callers then use the free providers)."""
    ids = configured("image")
    if not ids:
        raise MediaGenError("no paid image provider set up")
    errors = []
    for pid in ids:
        try:
            await _image_with(pid, prompt, int(width), int(height), out_path, seed)
            if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                await asyncio.to_thread(_match_extension, out_path)
                log.info("[MEDIA] image by %s → %s", pid, out_path)
                return {"path": out_path, "provider": _label(pid)}
        except Exception as e:
            log.warning("[MEDIA] %s image failed: %s", pid, e)
            errors.append(f"{_label(pid)}: {str(e)[:160]}")
    raise MediaGenError("; ".join(errors))


async def generate_video(prompt: str, out_path: str, image_path: str = "", seconds: float = 5,
                         width: int = 1280, height: int = 720) -> dict:
    """Make one clip (from a start frame when given). → {path, provider}. Raises MediaGenError."""
    ids = configured("video")
    if not ids:
        raise MediaGenError("no paid video provider set up")
    errors = []
    for pid in ids:
        try:
            await _video_with(pid, prompt, image_path if image_path and os.path.exists(image_path) else "",
                              float(seconds), int(width), int(height), out_path)
            if os.path.exists(out_path) and os.path.getsize(out_path) > 0:
                log.info("[MEDIA] video by %s → %s", pid, out_path)
                return {"path": out_path, "provider": _label(pid)}
        except Exception as e:
            log.warning("[MEDIA] %s video failed: %s", pid, e)
            errors.append(f"{_label(pid)}: {str(e)[:160]}")
    raise MediaGenError("; ".join(errors))


# ── key check (Set up → Test) ─────────────────────────────────────────────
_PROBES = {
    "fal": ("GET", "https://queue.fal.run/fal-ai/flux/requests/00000000-0000-0000-0000-000000000000/status",
            lambda k: {"Authorization": f"Key {k}"}),
    "higgsfield": ("GET", f"{HF_BASE}/requests/00000000-0000-0000-0000-000000000000/status",
                   lambda k: {"Authorization": f"Key {k}"}),
    "minimax": ("GET", f"{MM_BASE}/v1/query/video_generation?task_id=0", lambda k: {"Authorization": f"Bearer {k}"}),
    "kling": ("GET", f"{KL_BASE}/tasks?task_ids=0", lambda k: {"Authorization": f"Bearer {k}"}),
    "runway": ("GET", f"{RW_BASE}/v1/tasks/00000000-0000-0000-0000-000000000000",
               lambda k: {"Authorization": f"Bearer {k}", "X-Runway-Version": "2024-11-06"}),
    "luma": ("GET", f"{LU_BASE}/generations?limit=1", lambda k: {"Authorization": f"Bearer {k}"}),
    "replicate": ("GET", "https://api.replicate.com/v1/account", lambda k: {"Authorization": f"Bearer {k}"}),
    "openai": ("GET", "https://api.openai.com/v1/models", lambda k: {"Authorization": f"Bearer {k}"}),
}


async def check_key(pid: str, key: str) -> dict:
    """Ask the provider whether it knows this key, without making anything. {ok, message}."""
    if pid not in _PROBES:
        return {"ok": False, "message": "There's no test for this one."}
    if pid == "higgsfield" and ":" not in key:
        return {"ok": False, "message": "Paste it as KEY_ID:SECRET (both parts, with a colon between)."}
    method, url, hdrs = _PROBES[pid]
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.request(method, url, headers=hdrs(key))
    except httpx.HTTPError:
        return {"ok": False, "message": "Couldn't reach the service. Check your internet connection."}
    if r.status_code in (401, 403):
        return {"ok": False, "message": "That key was rejected."}
    if pid == "minimax":
        try:
            code = (r.json().get("base_resp") or {}).get("status_code")
            if code in (1004, 2049):
                return {"ok": False, "message": "That key was rejected."}
        except Exception:
            pass
    if r.status_code >= 500:
        return {"ok": False, "message": f"The service answered with an error ({r.status_code}). Try again later."}
    return {"ok": True, "message": "Key accepted."}
