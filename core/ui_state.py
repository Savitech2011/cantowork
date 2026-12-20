"""Small app choices that must survive closing CantoWork (data/ui_state.json): the chat model
the user picked. (Theme, effort, the open chat and other page choices live in the app window's
own storage, which is kept on disk — see cantowork.py, private_mode=False.)"""

from __future__ import annotations

import json
import os
import threading

from utils.paths import get_data_dir

_lock = threading.Lock()


def _path() -> str:
    return os.path.join(get_data_dir(), "ui_state.json")


def load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def get(key: str, default=None):
    return load().get(key, default)


def set(key: str, value) -> None:            # noqa: A001 — mirrors dict.set naming used by callers
    with _lock:
        d = load()
        d[key] = value
        tmp = _path() + ".tmp"
        os.makedirs(os.path.dirname(tmp), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
        os.replace(tmp, _path())


def restore_model(brain) -> str:
    """Put back the chat model the user last picked (if it's still offered)."""
    import config
    want = get("model") or ""
    if not want or want in getattr(config, "RETIRED_MODELS", set()):
        return ""
    try:
        config._rebuild_model_lists()
    except Exception:
        pass
    if want not in config.AVAILABLE_MODELS:
        return ""
    brain.set_model(want)
    return want
