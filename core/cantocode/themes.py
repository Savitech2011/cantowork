"""
CantoCode themes — animated backgrounds behind the coding workspace.

Four built-in scenes are drawn by the UI itself (ui/web_hud/static/cc-themes.js):
code-rain, synthwave, winter-night (fireworks when a task finishes) and
canto-signal. Custom themes are folders the agent (or the user) makes in
<data>/cantocode/Themes/<id>/:

  theme.json   {"name", "description", "tone": "dark"|"light", "accent": "#hex",
                "media": "background.mp4"|"background.jpg"|null,   AI image / video
                "motion": "kenburns"|"none",                         how a still image moves
                "scene": "scene.html"|null,                          code layer (animated, transparent)
                "dim": 0..0.8, "blur": 0..40, "created": ts}
  scene.html   self-contained HTML/CSS/JS, runs in a sandboxed iframe (no access
               to the app, no network except the CDNs below); listens for
               postMessage {source: "cantocode", event: "turn_end"|"turn_error"|"turn_start"}
  background.* the AI image or video loop, if any
  preview.png  optional thumbnail for the picker

The active theme lives in CantoCode state ("theme": {"id", "dim", "blur",
"motion", "effects"}) so the agent can switch it and every open window follows.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

from utils.paths import get_data_dir

BUILTIN = [
    {"id": "code-rain", "name": "Code Rain", "tone": "dark", "accent": "#3dff8a",
     "description": "Green glyphs falling through the dark, the classic hacker terminal."},
    {"id": "synthwave", "name": "Synthwave Sunset", "tone": "dark", "accent": "#ff4fd8",
     "description": "A striped neon sun sinking behind wireframe peaks over a moving grid."},
    {"id": "winter-night", "name": "Winter Night", "tone": "dark", "accent": "#ff7ac8",
     "description": "Falling snow, glowing pines and a warm cabin. Fireworks when a task finishes."},
    {"id": "canto-signal", "name": "Canto Signal", "tone": "dark", "accent": "#7c8cff",
     "description": "Aurora in Canto colors over a living agent network. A signal ripples out when work is done."},
]
BUILTIN_IDS = {t["id"] for t in BUILTIN}

MEDIA_EXT = {".mp4", ".webm", ".mov", ".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXT = {".mp4", ".webm", ".mov"}
MAX_MEDIA = 80 * 1024 * 1024
MAX_SCENE = 600 * 1024
SERVE_EXT = MEDIA_EXT | {".html", ".css", ".js", ".json", ".svg", ".woff2", ".woff", ".ttf", ".glb"}

# Script / style hosts a custom scene may load from (Content-Security-Policy).
CDNS = "https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://unpkg.com"


def root() -> Path:
    p = Path(get_data_dir()) / "cantocode" / "Themes"
    p.mkdir(parents=True, exist_ok=True)
    return p


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40]
    return s or f"theme-{int(time.time())}"


def _dir(tid: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", tid or "") or tid in BUILTIN_IDS:
        raise ValueError("Unknown theme.")
    return root() / tid


def _read(d: Path) -> dict | None:
    f = d / "theme.json"
    if not f.is_file():
        return None
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    tid = d.name
    media = meta.get("media") if meta.get("media") and (d / str(meta["media"])).is_file() else None
    scene = meta.get("scene") if meta.get("scene") and (d / str(meta["scene"])).is_file() else None
    if not media and not scene:
        return None                      # still being made
    preview = "preview.png" if (d / "preview.png").is_file() else None
    return {"id": tid, "name": str(meta.get("name") or tid)[:60], "custom": True,
            "description": str(meta.get("description") or "")[:240],
            "tone": "light" if meta.get("tone") == "light" else "dark",
            "accent": meta.get("accent") if re.fullmatch(r"#[0-9a-fA-F]{6}", str(meta.get("accent") or "")) else "",
            "media": media, "video": bool(media and Path(media).suffix.lower() in VIDEO_EXT),
            "motion": "none" if meta.get("motion") == "none" else "kenburns",
            "scene": scene, "preview": preview,
            "dim": _clamp(meta.get("dim"), 0, 0.8, 0.35), "blur": _clamp(meta.get("blur"), 0, 40, 14),
            "created": meta.get("created") or d.stat().st_mtime}


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def list_custom() -> list[dict]:
    out = []
    for d in root().iterdir():
        if d.is_dir() and not d.name.startswith((".", "_")):
            t = _read(d)
            if t:
                out.append(t)
    return sorted(out, key=lambda t: -float(t["created"] or 0))


def get(tid: str) -> dict | None:
    for t in BUILTIN:
        if t["id"] == tid:
            return {**t, "custom": False}
    try:
        return _read(_dir(tid))
    except ValueError:
        return None


def find(name: str) -> dict | None:
    """A theme by id or (loosely) by name: 'winter', 'Synthwave Sunset'."""
    q = slug(name)
    every = [{**t, "custom": False} for t in BUILTIN] + list_custom()
    for t in every:
        if t["id"] == q or slug(t["name"]) == q:
            return t
    for t in every:
        if q and (q in t["id"] or q in slug(t["name"])):
            return t
    return None


def _resolve(path: str) -> Path:
    """A path the agent gave: absolute, or relative to the themes folder
    (where theme-design threads work)."""
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        for base in (root(), Path.cwd()):
            if (base / p).exists():
                return (base / p).resolve()
        return (root() / p).resolve()
    return p.resolve()


def save(name: str, *, description: str = "", tone: str = "dark", accent: str = "", media_path: str = "",
         scene_html: str = "", scene_path: str = "", motion: str = "kenburns", dim=None, blur=None,
         preview_path: str = "", theme_id: str = "") -> dict:
    """Create or update a custom theme from an AI image/video and/or a code scene."""
    tid = slug(theme_id or name)
    if tid in BUILTIN_IDS:
        tid += "-custom"
    d = _dir(tid)
    d.mkdir(parents=True, exist_ok=True)
    meta = {}
    if (d / "theme.json").is_file():
        try:
            meta = json.loads((d / "theme.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}

    if media_path:
        src = _resolve(media_path)
        ext = src.suffix.lower()
        if not src.is_file():
            raise ValueError(f"media_path doesn't exist: {src}")
        if ext not in MEDIA_EXT:
            raise ValueError(f"Use an image or video file ({', '.join(sorted(MEDIA_EXT))}).")
        if src.stat().st_size > MAX_MEDIA:
            raise ValueError("That file is over 80 MB. Shrink it first (edit_media: scale to 1920 wide, crf 28).")
        for old in d.glob("background.*"):
            if old.resolve() != src:
                old.unlink(missing_ok=True)
        dest = d / f"background{ext}"
        if src != dest.resolve():
            shutil.copyfile(src, dest)
        meta["media"] = dest.name

    if scene_path and not scene_html:
        sp = _resolve(scene_path)
        if not sp.is_file():
            raise ValueError(f"scene_path doesn't exist: {sp}")
        scene_html = sp.read_text(encoding="utf-8", errors="replace")
        # assets that sit next to the scene come along
        if sp.parent != d.resolve():
            for f in sp.parent.iterdir():
                if f.is_file() and f.suffix.lower() in SERVE_EXT and f.suffix.lower() != ".html" \
                        and f.stat().st_size < MAX_MEDIA and not f.name.startswith("background."):
                    shutil.copyfile(f, d / f.name)
    if scene_html:
        if len(scene_html.encode("utf-8")) > MAX_SCENE:
            raise ValueError("The scene is over 600 KB. Keep it lean: draw with code, load big art as media.")
        (d / "scene.html").write_text(scene_html, encoding="utf-8")
        meta["scene"] = "scene.html"

    if preview_path:
        pp = _resolve(preview_path)
        if pp.is_file() and pp.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            shutil.copyfile(pp, d / "preview.png")

    meta.update({"name": (name or meta.get("name") or tid)[:60],
                 "description": description or meta.get("description", ""),
                 "tone": "light" if tone == "light" else "dark",
                 "accent": accent or meta.get("accent", ""),
                 "motion": "none" if motion == "none" else "kenburns",
                 "created": meta.get("created") or time.time()})
    if dim is not None:
        meta["dim"] = _clamp(dim, 0, 0.8, 0.35)
    if blur is not None:
        meta["blur"] = _clamp(blur, 0, 40, 14)
    (d / "theme.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    t = _read(d)
    if not t:
        raise ValueError("A theme needs a background image/video (media_path) or a code scene (scene_html).")
    return t


def remove(tid: str) -> None:
    d = _dir(tid)
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)


def file_path(tid: str, name: str) -> Path:
    d = _dir(tid).resolve()
    p = (d / name).resolve()
    if d not in p.parents or p.suffix.lower() not in SERVE_EXT or not p.is_file():
        raise ValueError("Not found.")
    return p


def csp(origin: str) -> str:
    """What a custom scene may do: draw, animate, load its own files and the
    usual CDNs — no network calls, no forms, no navigation."""
    return ("default-src 'none'; "
            f"script-src 'unsafe-inline' 'unsafe-eval' {origin} {CDNS}; "
            f"style-src 'unsafe-inline' {origin} {CDNS} https://fonts.googleapis.com; "
            f"font-src {origin} {CDNS} https://fonts.gstatic.com data:; "
            f"img-src {origin} data: blob:; media-src {origin} blob:; "
            "connect-src 'none'; form-action 'none'; frame-src 'none'; base-uri 'none'")


DEFAULT_PREFS = {"id": "", "dim": None, "blur": None, "motion": True, "effects": True}


def prefs(state: dict) -> dict:
    p = dict(DEFAULT_PREFS)
    p.update({k: v for k, v in (state.get("theme") or {}).items() if k in DEFAULT_PREFS})
    if p["id"] and not get(p["id"]):
        p["id"] = ""
    return p


def catalog(state: dict) -> dict:
    return {"builtin": [{**t, "custom": False} for t in BUILTIN], "custom": list_custom(),
            "active": prefs(state), "folder": str(root())}
