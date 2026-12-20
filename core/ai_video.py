"""
AI video clips — real footage-style shots (people, places, cinematic camera
moves) that HyperFrames motion graphics can't draw.

Free until launch (this PC's MX230 can't run a video model, so the GPUs are
borrowed):

    start frame   NVIDIA NIM FLUX (core/design/providers) — or the caller's image
    1. Hugging Face ZeroGPU Spaces, tried in order, skipping any that are busy
       or out of quota:
         wan   Wan 2.2 I2V A14B Lightning (fp8 + AoT) — best people/motion
         ltx   LTX-2.3 (Lightricks) and LTX-2 Turbo
         h3    MiniMax H3 (opt-in "best quality"): MiniMax's Turbo Space (6 steps),
               full 28-step H3 only as a backup (~270 s quota = a free day).
               Clips come with generated sound; falls back to wan/ltx.
       HF_TOKEN gives the account's daily quota (~5 GPU-min free) and queue
       priority; without it the anonymous quota is ~2 min.
    2. Kaggle batch job (KAGGLE_USERNAME + KAGGLE_KEY): one notebook run on a
       free T4 renders every leftover shot (Wan 2.2 TI2V-5B). Slow to start,
       30 free GPU-hours a week.
    finish        ffmpeg on this PC: motion-interpolate to 24 fps, scale/crop
                  to the exact size asked.

Swap any of this for a paid API at launch without touching the callers:
generate_clip() / generate_clips() are the whole interface.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time

import config
from utils.logger import get_logger

log = get_logger(__name__)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_SECONDS = 5.0                  # per clip; longer scenes are several shots
KAGGLE_SLUG = "cantowork-ai-video"

# Spaces that are busy or out of quota are skipped until this time.
_cooldown: dict[str, float] = {}


def _env(name: str) -> str:
    return (os.getenv(name) or str(getattr(config, name, "") or "")).strip()


def status() -> dict:
    return {"huggingface": "token" if _env("HF_TOKEN") else "anonymous",
            "kaggle": bool(_env("KAGGLE_USERNAME") and _env("KAGGLE_KEY"))}


# ── Hugging Face Spaces ──────────────────────────────────────────────────
def _even(n: float, step: int = 32) -> int:
    return max(step * 8, int(round(n / step)) * step)


def _wan(client, handle, img, prompt, seconds, w, h, seed):
    # The Space sizes the clip from the image (832x480 landscape / 480x832 portrait).
    return client.predict(handle(img), prompt, 6, "", seconds, 1, 1, seed, False, api_name="/generate_video")


def _ltx23(client, handle, img, prompt, seconds, w, h, seed):
    gw, gh = (1024, _even(1024 * h / w)) if w >= h else (_even(1024 * w / h), 1024)
    return client.predict(handle(img), prompt, seconds, False, seed, False, gh, gw, api_name="/generate_video")


def _ltx_turbo(client, handle, img, prompt, seconds, w, h, seed):
    gw, gh = (896, _even(896 * h / w)) if w >= h else (_even(896 * w / h), 896)
    return client.predict(handle(img), None, prompt, None, "Image-to-Video", False, seed, False, gh, gw,
                          "No LoRA", None, api_name="/generate_video")


def _h3_canvas(w, h) -> str:
    a = w / max(1, h)
    return "960x544 · 16:9 fast" if a > 1.2 else "544x960 · 9:16 fast" if a < 0.83 else "544x544 · 1:1 fast"


def _h3_turbo(client, handle, img, prompt, seconds, w, h, seed):
    # MiniMax's own Space: H3 with the 4-step Turbo LoRA folded in ("larry"), 6 steps. Clips carry audio.
    return client.predict(prompt, handle(img), None, _h3_canvas(w, h), seconds, 6, seed, False, "larry",
                          api_name="/output_video")


def _h3_full(client, handle, img, prompt, seconds, w, h, seed):
    # Full 28-step H3: ~270 s of ZeroGPU quota per clip (a whole free day) — only when Turbo is unavailable.
    return client.predict(prompt, handle(img), None, _h3_canvas(w, h), seconds, 28, seed, False,
                          api_name="/generate")


SPACES = {
    "wan": [("zerogpu-aoti/wan2-2-fp8da-aoti-faster", _wan)],
    "ltx": [("Lightricks/LTX-2-3", _ltx23), ("alexnasa/ltx-2-TURBO", _ltx_turbo)],
    "h3": [("MiniMaxAI/MiniMax-H3-Turbo-Lora", _h3_turbo), ("multimodalart/minimax-h3", _h3_full)],
}


def _space_order(model: str) -> list:
    if model == "ltx":
        return SPACES["ltx"] + SPACES["wan"]
    if model == "h3":                           # best quality; falls back to the everyday models
        return SPACES["h3"] + SPACES["wan"] + SPACES["ltx"]
    return SPACES["wan"] + SPACES["ltx"]


def _cooldown_for(err: str) -> float:
    e = err.lower()
    if "quota" in e:
        m = re.search(r"(\d+):(\d\d):(\d\d)", err)      # "try again in 1:23:45"
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
        return 3600.0
    if "queue is full" in e or "no gpu was available" in e:
        return 120.0
    return 300.0                                        # broken / sleeping Space


def _hf_run(img: str, prompt: str, seconds: float, w: int, h: int, seed: int, model: str) -> tuple[str, str]:
    """Blocking: try each Space; returns (video path, space id)."""
    from gradio_client import Client, handle_file
    token = _env("HF_TOKEN") or None
    errors = []
    for sid, call in _space_order(model):
        if _cooldown.get(sid, 0) > time.time():
            errors.append(f"{sid}: resting")
            continue
        try:
            for attempt in range(3):           # this connection drops now and then (WinError 10054)
                try:
                    client = Client(sid, token=token, verbose=False)
                    res = call(client, handle_file, img, prompt, seconds, w, h, seed)
                    break
                except Exception as e:
                    if attempt == 2 or not re.search(r"10054|ConnectError|ConnectionReset|timed out", repr(e)):
                        raise
                    time.sleep(3)
            path = res[0] if isinstance(res, (list, tuple)) else res
            if isinstance(path, dict):
                path = path.get("video") or path.get("path")
            if path and os.path.exists(path) and os.path.getsize(path) > 10_000:
                return path, sid
            errors.append(f"{sid}: no video came back")
        except Exception as e:
            msg = re.sub(r"<[^>]+>", "", str(e))[:240]
            _cooldown[sid] = time.time() + _cooldown_for(msg)
            if "quota" in msg.lower():
                # The quota is per account. "(270s requested vs. 100s left)": a cheaper Space may still fit,
                # so only rest them all once too little is left for any clip.
                left = re.search(r"vs\.?\s*(\d+)\s*s left", msg)
                if not left or int(left.group(1)) < 60:
                    for other, _ in _space_order(model):
                        _cooldown[other] = _cooldown[sid]
                    errors.append(f"{sid}: {msg}")
                    break
            errors.append(f"{sid}: {msg}")
            log.info("[AI VIDEO] %s skipped: %s", sid, msg)
    raise RuntimeError("; ".join(errors))


# ── Kaggle batch ─────────────────────────────────────────────────────────
KAGGLE_SCRIPT = r'''
import base64, json, os, socket, subprocess, sys, time
os.makedirs("/kaggle/working/out", exist_ok=True)
def _stop(why):
    json.dump({"_error": why}, open("/kaggle/working/out/log.json", "w"))
    sys.exit(why)
try:
    socket.gethostbyname("pypi.org")
except OSError:
    _stop("NO_INTERNET: the Kaggle account must be phone-verified (kaggle.com/settings) to use internet and GPUs")
if subprocess.run(["nvidia-smi"], capture_output=True).returncode != 0:
    _stop("NO_GPU: no GPU in this session (phone-verify the account, or the weekly 30 h quota is used up)")
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "diffusers", "transformers",
                "accelerate", "ftfy", "imageio-ffmpeg"], check=True)
import torch, numpy as np
from PIL import Image
from diffusers import WanImageToVideoPipeline, AutoencoderKLWan
from diffusers.utils import export_to_video

JOBS = json.loads(base64.b64decode("__JOBS__"))
repo = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
vae = AutoencoderKLWan.from_pretrained(repo, subfolder="vae", torch_dtype=torch.float32)
pipe = WanImageToVideoPipeline.from_pretrained(repo, vae=vae, torch_dtype=torch.float16)
pipe.enable_model_cpu_offload()
os.makedirs("/kaggle/working/out", exist_ok=True)
log = {}
for job in JOBS:
    t = time.time()
    try:
        img = Image.open(__import__("io").BytesIO(base64.b64decode(job["image"]))).convert("RGB")
        w, h = (832, 480) if img.width >= img.height else (480, 832)
        img = img.resize((w, h))
        frames = int(job["seconds"] * 24) // 4 * 4 + 1
        out = pipe(image=img, prompt=job["prompt"], height=h, width=w, num_frames=frames,
                   num_inference_steps=job.get("steps", 30), guidance_scale=5.0,
                   generator=torch.Generator("cpu").manual_seed(job["seed"])).frames[0]
        export_to_video(out, f"/kaggle/working/out/{job['id']}.mp4", fps=24)
        log[job["id"]] = {"ok": True, "seconds": round(time.time() - t, 1)}
    except Exception as e:
        log[job["id"]] = {"ok": False, "error": str(e)[:400]}
    json.dump(log, open("/kaggle/working/out/log.json", "w"))
'''


def _kaggle_env() -> dict:
    env = dict(os.environ)
    env["KAGGLE_USERNAME"] = _env("KAGGLE_USERNAME")
    env["KAGGLE_KEY"] = _env("KAGGLE_KEY")
    if env["KAGGLE_KEY"].startswith("KGAT_"):      # new-style API token
        env["KAGGLE_API_TOKEN"] = env["KAGGLE_KEY"]
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _kaggle(*args, timeout=180) -> str:
    import sys
    exe = os.path.join(os.path.dirname(sys.executable), "kaggle.exe")
    cmd = [exe] if os.path.exists(exe) else [sys.executable, "-m", "kaggle.cli"]
    r = subprocess.run(cmd + list(args), capture_output=True, text=True, timeout=timeout,
                       env=_kaggle_env(), creationflags=NO_WINDOW)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-400:])
    return r.stdout


def _small_jpeg_b64(path: str) -> str:
    from PIL import Image
    import io
    im = Image.open(path).convert("RGB")
    im.thumbnail((832, 832))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=88)
    return base64.b64encode(buf.getvalue()).decode()


def _kaggle_batch(jobs: list[dict], out_dir: str, progress=None) -> dict:
    """Blocking: render jobs [{id, image, prompt, seconds, seed}] in one Kaggle run.
    Returns {id: path or error string}."""
    user = _env("KAGGLE_USERNAME")
    payload = [{"id": j["id"], "prompt": j["prompt"], "seconds": j["seconds"], "seed": j["seed"],
                "image": _small_jpeg_b64(j["image"])} for j in jobs]
    work = tempfile.mkdtemp(prefix="kaggle-job-")
    try:
        with open(os.path.join(work, "run.py"), "w", encoding="utf-8") as f:
            f.write(KAGGLE_SCRIPT.replace("__JOBS__", base64.b64encode(json.dumps(payload).encode()).decode()))
        with open(os.path.join(work, "kernel-metadata.json"), "w") as f:
            json.dump({"id": f"{user}/{KAGGLE_SLUG}", "title": KAGGLE_SLUG, "code_file": "run.py",
                       "language": "python", "kernel_type": "script", "is_private": True,
                       "enable_gpu": True, "enable_internet": True, "machine_shape": "NvidiaTeslaT4",
                       "dataset_sources": [], "competition_sources": [], "kernel_sources": []}, f)
        _kaggle("kernels", "push", "-p", work)
        start = time.time()
        while True:
            time.sleep(20)
            st = _kaggle("kernels", "status", f"{user}/{KAGGLE_SLUG}").lower()
            if progress:
                progress(f"Kaggle GPU job {int(time.time() - start)}s · {st.strip()[-40:]}")
            if "complete" in st:
                break
            if "error" in st or "cancel" in st:
                why = st.strip()[-200:]
                try:                           # the job writes its reason to log.json
                    dl = os.path.join(work, "dl")
                    _kaggle("kernels", "output", f"{user}/{KAGGLE_SLUG}", "-p", dl, timeout=300)
                    for root, _, files in os.walk(dl):
                        if "log.json" in files:
                            why = json.load(open(os.path.join(root, "log.json"))).get("_error") or why
                except Exception:
                    pass
                raise RuntimeError(f"Kaggle job failed: {why}")
            if time.time() - start > 3 * 3600:
                raise RuntimeError("Kaggle job took over 3 hours")
        dl = os.path.join(work, "dl")
        _kaggle("kernels", "output", f"{user}/{KAGGLE_SLUG}", "-p", dl, timeout=900)
        found = {}
        for root, _, files in os.walk(dl):
            for name in files:
                found[name] = os.path.join(root, name)
        log_ = json.load(open(found["log.json"])) if "log.json" in found else {}
        out = {}
        for j in jobs:
            src = found.get(f"{j['id']}.mp4")
            if src:
                dest = os.path.join(out_dir, f"{j['id']}-raw.mp4")
                shutil.move(src, dest)
                out[j["id"]] = dest
            else:
                out[j["id"]] = "ERROR: " + str((log_.get(j["id"]) or {}).get("error") or "no video")
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ── finishing ────────────────────────────────────────────────────────────
def _finish(raw: str, out_path: str, w: int, h: int, smooth: bool = True, seconds: float = 0) -> str:
    """Interpolate to 24 fps, scale to cover w×h and centre-crop (and trim to `seconds` when given)."""
    vf = (["minterpolate=fps=24:mi_mode=mci:mc_mode=aobmc:me_mode=bidir"] if smooth else ["fps=24"]) + [
        f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}", "setsar=1"]
    # Keep the clip's own sound if it has any (H3 generates audio; Wan/LTX clips are silent).
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", raw] + (["-t", f"{seconds:.2f}"] if seconds else []) + ["-vf", ",".join(vf), "-map", "0:v:0", "-map", "0:a?",
           "-c:v", "libx264", "-crf", "18", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW)
    if r.returncode != 0 or not os.path.exists(out_path):
        if smooth:
            return _finish(raw, out_path, w, h, smooth=False, seconds=seconds)
        raise RuntimeError(f"ffmpeg: {r.stderr[-300:]}")
    return out_path


def _even2(n: int) -> int:
    return max(2, int(n) // 2 * 2)


async def _start_frame(shot: dict, w: int, h: int, out_dir: str, sid: str) -> str:
    if shot.get("image_path") and os.path.exists(shot["image_path"]):
        return shot["image_path"]
    from core.design import providers
    look = shot.get("image_prompt") or shot["prompt"]
    if "no text" not in look.lower():
        look += ". Cinematic film still, photorealistic, no text, no lettering, no watermark"
    path = os.path.join(out_dir, f"{sid}-frame.jpg")
    await providers.generate_image(look, w, h, path, seed=shot.get("seed"))
    return path


# ── public interface ─────────────────────────────────────────────────────
async def generate_clips(shots: list[dict], out_dir: str, width: int = 1280, height: int = 720,
                         model: str = "auto", progress=None) -> list[dict]:
    """Make several shots. Each shot: {prompt, image_prompt?, image_path?, seconds?, seed?}.
    Returns one dict per shot: {path, frame, backend, seconds, took} or {error}."""
    os.makedirs(out_dir, exist_ok=True)
    w, h = _even2(width), _even2(height)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    results: list[dict] = [{} for _ in shots]

    def say(text):
        log.info("[AI VIDEO] %s", text)
        if progress:
            try:
                r = progress(text)
                if asyncio.iscoroutine(r):
                    asyncio.ensure_future(r)
            except Exception:
                pass

    # 1) start frames (fast, in parallel)
    ids = [f"clip-{stamp}-{n + 1}" for n in range(len(shots))]
    # The person's own quality video provider (Settings › Set up › AI images and video) goes first;
    # model="free" or picking a free model by name skips it.
    from core import media_gen
    paid = media_gen.configured("video") if model in ("auto", "paid") else []
    for s in shots:
        s["seed"] = int(s.get("seed") or random.randint(1, 2_000_000_000))
        s["seconds"] = max(2.0, min(10.0 if paid else MAX_SECONDS, float(s.get("seconds") or 4)))
    say(f"Making {len(shots)} start frame(s)")
    frames = await asyncio.gather(*(_start_frame(s, w, h, out_dir, i) for s, i in zip(shots, ids)),
                                  return_exceptions=True)

    # 2) Hugging Face, one shot at a time (ZeroGPU runs one job per user)
    leftover = []
    for n, (s, i, fr) in enumerate(zip(shots, ids, frames)):
        if isinstance(fr, Exception):
            results[n] = {"error": f"start frame failed: {str(fr)[:200]}"}
            continue
        t = time.time()
        if paid:
            say(f"Animating shot {n + 1}/{len(shots)} with {media_gen._label(paid[0])}")
            try:
                raw = os.path.join(out_dir, f"{i}-raw.mp4")
                got = await media_gen.generate_video(s["prompt"], raw, fr, s["seconds"], w, h)
                path = await asyncio.to_thread(_finish, raw, os.path.join(out_dir, f"{i}.mp4"), w, h, False,
                                               s["seconds"])
                try:
                    os.remove(raw)
                except OSError:
                    pass
                results[n] = {"path": path, "frame": fr, "backend": got["provider"], "seconds": s["seconds"],
                              "took": round(time.time() - t, 1)}
                continue
            except Exception as e:
                say(f"Shot {n + 1}: {media_gen._label(paid[0])} failed ({str(e)[:120]}), trying the free models")
                s["seconds"] = min(MAX_SECONDS, s["seconds"])
        say(f"Animating shot {n + 1}/{len(shots)} on Hugging Face")
        try:
            raw, sid = await asyncio.to_thread(_hf_run, fr, s["prompt"], s["seconds"], w, h, s["seed"], model)
            say(f"Shot {n + 1}: finishing (24 fps, {w}x{h})")
            path = await asyncio.to_thread(_finish, raw, os.path.join(out_dir, f"{i}.mp4"), w, h)
            results[n] = {"path": path, "frame": fr, "backend": sid, "seconds": s["seconds"],
                          "took": round(time.time() - t, 1)}
        except Exception as e:
            results[n] = {"error": str(e)[:500]}
            leftover.append((n, i, fr, s))

    # 3) whatever Hugging Face couldn't do → one Kaggle run
    if leftover and status()["kaggle"]:
        say(f"Hugging Face is busy or out of quota — sending {len(leftover)} shot(s) to a Kaggle GPU "
            "(first one takes a few minutes to start)")
        t = time.time()
        try:
            got = await asyncio.to_thread(
                _kaggle_batch, [{"id": i, "image": fr, "prompt": s["prompt"], "seconds": s["seconds"],
                                 "seed": s["seed"]} for _, i, fr, s in leftover], out_dir, say)
            for n, i, fr, s in leftover:
                raw = got.get(i, "")
                if raw.startswith("ERROR"):
                    results[n] = {"error": f"{results[n].get('error', '')} | Kaggle: {raw}"[:600]}
                    continue
                path = await asyncio.to_thread(_finish, raw, os.path.join(out_dir, f"{i}.mp4"), w, h)
                results[n] = {"path": path, "frame": fr, "backend": "kaggle:wan2.2-ti2v-5b",
                              "seconds": s["seconds"], "took": round(time.time() - t, 1)}
        except Exception as e:
            for n, *_ in leftover:
                results[n] = {"error": f"{results[n].get('error', '')} | Kaggle: {str(e)[:300]}"[:600]}
    elif leftover:
        for n, *_ in leftover:
            results[n]["error"] += (" | Add HF_TOKEN (more quota, queue priority) or KAGGLE_USERNAME + "
                                    "KAGGLE_KEY (30 free GPU-hours a week) to .env.")
    return results


async def generate_clip(prompt: str, out_dir: str, width: int = 1280, height: int = 720, seconds: float = 4,
                        image_path: str = "", image_prompt: str = "", model: str = "auto", seed=None,
                        progress=None) -> dict:
    res = (await generate_clips([{"prompt": prompt, "image_prompt": image_prompt, "image_path": image_path,
                                  "seconds": seconds, "seed": seed}], out_dir, width, height, model, progress))[0]
    if res.get("error"):
        raise RuntimeError(res["error"])
    return res


def _has_audio(path: str) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                        "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
    return bool(r.stdout.strip())


def concat(paths: list[str], out_path: str) -> str:
    """Join finished clips (same size/fps) back to back."""
    lst = out_path + ".txt"
    with open(lst, "w", encoding="utf-8") as f:
        for p in paths:
            f.write("file '" + p.replace("\\", "/").replace("'", r"'\''") + "'\n")
    # Stream-copy joins need matching streams: keep audio only when every clip has it.
    audio = all(_has_audio(p) for p in paths)
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy"]
                       + ([] if audio else ["-an"]) + ["-movflags", "+faststart", out_path],
                       capture_output=True, text=True, timeout=600, creationflags=NO_WINDOW)
    os.remove(lst)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg concat: {r.stderr[-300:]}")
    return out_path
