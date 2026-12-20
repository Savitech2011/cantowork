"""
CantoWork — Provider Registry
Manages built-in and user-added AI providers (base_url + api_key + models).
Changes here propagate immediately to every model selector across CantoWork.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from utils.paths import get_data_dir

_PROVIDERS_FILE = os.path.join(get_data_dir(), "custom_providers.json")

# The free Zen gateway stopped serving requests (retired 2026-10-12).
_RETIRED_PROVIDERS = {"zen"}
_RETIRED_MODELS = {
    "deepseek-v4-flash-free",
    "mimo-v2.5-free",
    "nemotron-3-ultra-free",
    "stealth/muse-spark-1.2-free",
    "minimax/minimax-m3:free",
    "z-ai/glm-5.2:free",
    "stealth/ox-alpha",
}

# ─────────────────────────────────────────────────────────────────────────────
# Built-in (default) providers — shown in the UI but not stored in the JSON
# unless the user edits them. Their api_key slot is empty here; the real key
# comes from config.py / .env at runtime.
# ─────────────────────────────────────────────────────────────────────────────
DEFAULT_PROVIDERS: list[dict] = [
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "api_key_env": "OPENROUTER_API_KEY",
        "is_default": True,
        "models": [
            "openrouter/free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3-super-120b-a12b:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "openai/gpt-oss-120b",
            "google/gemma-4-31b-it:free",
        ],
        "enabled_models": [
            "openrouter/free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3-super-120b-a12b:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "openai/gpt-oss-120b",
            "google/gemma-4-31b-it:free",
        ],
    },
    {
        "id": "google_gemini",
        "name": "Google AI Studio",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GOOGLE_GEMINI_API_KEY",
        "is_default": True,
        "note": "Free tier. Gemma 4 31B has the largest daily allowance, so it's the one to lean on for testing.",
        # Gemma 4 31B: the free tier's big daily allowance (14,400 requests/day)
        "models": ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemma-4-31b-it"],
        "enabled_models": ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemma-4-31b-it"],
    },
    {
        # 10,000 free neurons a day. Only @cf/ models hosted on Workers AI
        # count against that; third-party catalog models (openai/…, meta/…)
        # need prepaid AI Gateway credits, and a few @cf/ ones a paid plan.
        "id": "cloudflare",
        "name": "Cloudflare Workers AI",
        "base_url": "",  # filled from CLOUDFLARE_ACCOUNT_ID
        "base_url_template": "https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1",
        "account_id_env": "CLOUDFLARE_ACCOUNT_ID",
        "note": "Free: 10,000 neurons a day, covering the Cloudflare-hosted @cf/ models. "
                "The others here (meta/, openai/, alibaba/, moonshotai/ and the DeepSeek and GLM 5.3 @cf/ models) "
                "need a paid plan or AI Gateway credits.",
        "api_key_env": "CLOUDFLARE_API_KEY",
        "is_default": True,
        "models": [
            "@cf/qwen/qwen3.8-27b",
            "@cf/google/gemma-4-26b-a4b-it",      # strong + cheapest per token
            "@cf/zai-org/glm-4.7-flash",
            "@cf/openai/gpt-oss-120b",            # heavier reasoning
            "@cf/openai/gpt-oss-20b",
            # Need a paid plan or AI Gateway credits — listed, not ticked
            "@cf/deepseek-ai/deepseek-v4.1-flash-1017",
            "@cf/zai-org/glm-5.3-flash",
            "meta/muse-spark-open",
            "meta/muse-spark-1.3",
            "meta/muse-spark-1.2",
            "meta/muse-spark-1.1",
            "moonshotai/kimi-k3",
            "openai/gpt-5.6-terra",
            "alibaba/qwen3.8-max",
            "alibaba/qwen3.7-plus",
        ],
        "enabled_models": [
            "@cf/google/gemma-4-26b-a4b-it",
            "@cf/zai-org/glm-4.7-flash",
            "@cf/qwen/qwen3.8-27b",
            "@cf/openai/gpt-oss-120b",
            "@cf/openai/gpt-oss-20b",
        ],
    },
    {
        "id": "zai",
        "name": "Z.ai",
        "base_url": "https://api.z.ai/api/paas/v4",
        "api_key_env": "ZAI_API_KEY",
        "note": "Free: GLM 4.7 Flash, GLM 4.5 Flash and GLM 4.6V Flash (vision). Free capacity is shared, "
                "so they can be busy at times; CantoWork then moves on to the next model.",
        "is_default": True,
        # Only the free flash models
        "models": ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"],
        "enabled_models": ["glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"],
    },
    {
        "id": "bluesminds",
        "name": "BluesMinds",
        "base_url": "https://api.bluesminds.com/v1",
        "api_key_env": "BLUESMINDS_API_KEY",
        "is_default": True,
        "models": [
            "gpt-5-chat",
            "moonshotai/kimi-k2.6",
            "grok-4.20-fast",
            "z-ai/glm-5.1",
            "qwen3.6-max-preview",
            "qwen3.6-plus",
        ],
        "enabled_models": [],  # disabled by default until key is set
    },
    {
        "id": "groq",
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        "is_default": True,
        "models": ["llama-3.3-70b-versatile", "llama-3.1-70b-versatile"],
        "enabled_models": ["llama-3.3-70b-versatile"],
    },
]


def _load_overrides() -> dict[str, dict]:
    """Load user overrides (key changes, enabled-model lists) for default providers."""
    if not os.path.exists(_PROVIDERS_FILE):
        return {}
    try:
        with open(_PROVIDERS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        out = {p["id"]: p for p in data.get("providers", []) if "id" in p}
    except Exception:
        return {}
    # Keys live encrypted in the Wallet; the file holds only a reference to them.
    plaintext = False
    for p in out.values():
        ref = p.pop("api_key_ref", None)
        if ref:
            try:
                from core import wallet
                p["api_key"] = wallet.get(ref) or ""
            except Exception:
                p["api_key"] = ""
        elif (p.get("api_key") or "").strip():
            plaintext = True                     # saved by an older version
    if plaintext:
        try:
            _save_all(list(out.values()))
        except Exception:
            pass
    return out


def _key_ref(provider_id: str) -> str:
    import re as _re
    return "PROVIDER_" + _re.sub(r"[^A-Za-z0-9]", "_", provider_id).upper()[:40] + "_KEY"


def _save_all(providers: list[dict]) -> None:
    """Write providers.json. Keys go into the encrypted Wallet, never the file."""
    stored = []
    for p in providers:
        p = dict(p)
        key = (p.pop("api_key", None) or "").strip()
        p.pop("api_key_ref", None)
        if key:
            from core import wallet
            ref = _key_ref(p["id"])
            if wallet.get(ref) != key:
                wallet.put(ref, key, kind="app", note=f"AI provider · {p.get('name') or p['id']}", export_env=False)
            p["api_key_ref"] = ref
        stored.append(p)
    os.makedirs(os.path.dirname(_PROVIDERS_FILE), exist_ok=True)
    tmp = _PROVIDERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"providers": stored}, f, indent=2, ensure_ascii=False)
    os.replace(tmp, _PROVIDERS_FILE)


def get_all_providers() -> list[dict]:
    """Return merged list: defaults (with any user overrides) + custom providers."""
    overrides = _load_overrides()
    result = []
    default_ids = {p["id"] for p in DEFAULT_PROVIDERS}

    for dp in DEFAULT_PROVIDERS:
        merged = dict(dp)
        if dp.get("account_id_env"):
            account_id = provider_account_id(dp)
            merged["has_account_id"] = bool(account_id)
            merged["base_url"] = dp["base_url_template"].format(account_id=account_id) if account_id else ""
        if dp["id"] in overrides:
            ov = overrides[dp["id"]]
            # Only allow updating api_key and enabled_models for default providers
            if "api_key" in ov:
                merged["api_key"] = ov["api_key"]
            if "enabled_models" in ov:
                merged["enabled_models"] = ov["enabled_models"]
            if ov.get("models"):
                # Models fetched from the provider's live /models list
                merged["models"] = list(dict.fromkeys(list(dp["models"]) + list(ov["models"])))
        result.append(merged)

    # Append fully-custom providers (the retired Zen gateway is never revived
    # from an old saved override)
    for pid, ov in overrides.items():
        if pid not in default_ids and pid not in _RETIRED_PROVIDERS:
            result.append(dict(ov))

    for p in result:
        p["models"] = [m for m in p.get("models", []) if m not in _RETIRED_MODELS]
        p["enabled_models"] = [m for m in p.get("enabled_models", []) if m not in _RETIRED_MODELS]
    return result


def get_enabled_models() -> list[str]:
    """Return flat deduplicated list of all enabled models across all providers."""
    seen: set[str] = set()
    models: list[str] = []
    for provider in get_all_providers():
        if not provider_is_usable(provider):
            continue  # a built-in with no key would only fail when picked
        for m in provider.get("enabled_models", []):
            if m and m not in seen:
                seen.add(m)
                models.append(m)
    return models


def find_provider_for_model(model: str) -> dict | None:
    """Return the provider that owns this model via enabled_models.

    Prefers custom (non-default) providers when multiple match, so a
    user-added OpenAI-compatible endpoint wins over a built-in list.
    """
    if not model:
        return None
    custom_hit: dict | None = None
    default_hit: dict | None = None
    for provider in get_all_providers():
        enabled = provider.get("enabled_models") or []
        if model not in enabled:
            continue
        if provider.get("is_default"):
            if default_hit is None:
                default_hit = provider
        else:
            if custom_hit is None:
                custom_hit = provider
    return custom_hit or default_hit


def resolve_client_config(model: str) -> tuple[str, str, str] | None:
    """Resolve (base_url, api_key, provider_id) for a model.

    API key comes from the provider override JSON when set, otherwise from
    the env var named by api_key_env (for built-in providers).
    Returns None if no provider claims the model or credentials are incomplete.
    """
    provider = find_provider_for_model(model)
    if not provider:
        return None

    base_url = (provider.get("base_url") or "").rstrip("/")
    if not base_url:
        return None

    api_key = provider_api_key(provider)
    provider_id = provider.get("id") or "custom"
    if not api_key:
        if provider.get("is_default"):
            return None
        # Local OpenAI-compatible servers (Ollama, LM Studio…) need no key,
        # but the client library refuses an empty one
        api_key = "not-needed"

    return base_url, api_key, provider_id


def provider_api_key(provider: dict) -> str:
    """The provider's key: the saved one, else its env var (built-ins)."""
    api_key = (provider.get("api_key") or "").strip()
    if not api_key:
        env_name = provider.get("api_key_env")
        if env_name:
            try:
                import config
                api_key = (os.environ.get(env_name) or getattr(config, env_name, None) or "").strip()
            except Exception:
                api_key = (os.environ.get(env_name) or "").strip()
    return api_key


def provider_account_id(provider: dict) -> str:
    """Account ID for providers whose API address includes one (Cloudflare)."""
    env_name = provider.get("account_id_env")
    if not env_name:
        return ""
    try:
        import config
        value = os.environ.get(env_name) or getattr(config, env_name, None) or ""
    except Exception:
        value = os.environ.get(env_name) or ""
    value = value.strip()
    return value if re.fullmatch(r"[0-9a-fA-F]{32}", value) else ""


def provider_is_usable(provider: dict) -> bool:
    """Built-ins need a key; custom providers may be keyless local servers."""
    if not (provider.get("base_url") or "").strip():
        return False
    return bool(provider_api_key(provider)) or not provider.get("is_default")


def public_provider(provider: dict) -> dict:
    """A copy safe to send to the UI: never the key itself, only whether one is set."""
    out = {k: v for k, v in provider.items() if k != "api_key"}
    out["has_key"] = bool(provider_api_key(provider))
    return out


def get_provider(provider_id: str) -> dict | None:
    for provider in get_all_providers():
        if provider.get("id") == provider_id:
            return provider
    return None


def save_provider(provider: dict) -> dict:
    """
    Upsert a provider by id.
    For default providers: only api_key and enabled_models are persisted.
    For custom providers: the full record is stored.
    Returns the saved record.
    """
    if not provider.get("id"):
        import time
        provider["id"] = f"custom_{int(time.time())}"

    overrides = _load_overrides()
    default_ids = {p["id"] for p in DEFAULT_PROVIDERS}

    if provider["id"] in default_ids:
        # Merge only the user-editable fields
        existing = overrides.get(provider["id"], {"id": provider["id"]})
        if "api_key" in provider:
            existing["api_key"] = provider["api_key"]
        if "enabled_models" in provider:
            existing["enabled_models"] = provider["enabled_models"]
        if provider.get("models"):
            existing["models"] = provider["models"]
        overrides[provider["id"]] = existing
    else:
        previous = overrides.get(provider["id"], {})
        if not (provider.get("api_key") or "").strip() and previous.get("api_key"):
            provider["api_key"] = previous["api_key"]
        provider["is_default"] = False
        overrides[provider["id"]] = provider

    _save_all(list(overrides.values()))
    _invalidate_config_cache()
    return provider


def delete_provider(provider_id: str) -> bool:
    """Delete a custom provider (cannot delete built-in defaults)."""
    default_ids = {p["id"] for p in DEFAULT_PROVIDERS}
    if provider_id in default_ids:
        return False  # Refuse to delete built-ins
    overrides = _load_overrides()
    if provider_id not in overrides:
        return False
    del overrides[provider_id]
    _save_all(list(overrides.values()))
    try:
        from core import wallet
        wallet.delete(_key_ref(provider_id))
    except Exception:
        pass
    _invalidate_config_cache()
    return True


def normalize_base_url(base_url: str) -> str:
    """Trim a pasted base URL: whitespace, trailing slashes, and an endpoint
    path users often copy along with it (…/chat/completions, …/models)."""
    url = (base_url or "").strip().rstrip("/")
    for tail in ("/chat/completions", "/completions", "/models"):
        if url.lower().endswith(tail):
            url = url[: -len(tail)].rstrip("/")
    return url


def _same_site(a: str, b: str) -> bool:
    """True when two hosts are the same site (example.com ↔ www.example.com),
    so following a redirect may keep the Authorization header."""
    a, b = a.lower(), b.lower()
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _model_ids(data) -> list[str]:
    """Pull model IDs out of the common /models response shapes:
    OpenAI {"data": [...]}, Ollama/Gemini {"models": [...]}, or a bare list."""
    items = data
    if isinstance(data, dict):
        items = data.get("data")
        if not isinstance(items, list):
            items = data.get("models")
    if not isinstance(items, list):
        return []
    ids: list[str] = []
    for m in items:
        if isinstance(m, dict):
            m = m.get("id") or m.get("model") or m.get("name") or ""
        mid = str(m).strip() if isinstance(m, str) else ""
        if mid and mid not in ids:
            ids.append(mid)
    return sorted(ids, key=str.lower)


def probe_provider_models(base_url: str, api_key: str = "") -> dict:
    """Find a provider's OpenAI-compatible model list.

    Tries the URL as given, then the usual API prefixes (/v1, /api/v1,
    /openai/v1), following redirects by hand so the key is only re-sent to
    the same site. Returns {"models", "base_url", "error"} where base_url is
    the address that actually answered — save that, since the chat client
    does not follow redirects.
    """
    import requests
    from urllib.parse import urljoin, urlparse

    base = normalize_base_url(base_url)
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return {"models": [], "base_url": base,
                "error": "Enter a full base URL starting with https:// (or http:// for a local server)."}

    candidates = [base]
    if not re.search(r"/v\d+[a-z]*$", parsed.path or ""):
        candidates += [base + "/v1", base + "/api/v1", base + "/openai/v1"]

    key = (api_key or "").strip()
    rejected = None
    last_error = None
    for cand in candidates:
        url = cand + "/models"
        headers = {"Accept": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        try:
            for _ in range(4):  # follow up to 3 redirects
                resp = requests.get(url, headers=headers, timeout=12, allow_redirects=False)
                if resp.status_code in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                    nxt = urljoin(url, resp.headers["Location"])
                    if not _same_site(urlparse(url).hostname or "", urlparse(nxt).hostname or ""):
                        headers.pop("Authorization", None)
                    url = nxt
                    continue
                break
        except requests.RequestException as e:
            last_error = f"Could not reach {parsed.netloc} ({type(e).__name__})."
            continue
        if resp.status_code in (401, 403):
            rejected = f"The provider rejected the API key (HTTP {resp.status_code})."
            continue
        if resp.status_code >= 400:
            last_error = last_error or f"No model list at that address (HTTP {resp.status_code})."
            continue
        try:
            models = _model_ids(resp.json())
        except ValueError:
            continue  # a web page, not the API
        if models:
            answered = url[: -len("/models")] if url.endswith("/models") else cand
            return {"models": models, "base_url": answered, "error": None}
    return {"models": [], "base_url": base,
            "error": rejected or last_error or
            "No OpenAI-compatible model list found. Check the base URL (it usually ends in /v1)."}


def probe_cloudflare_models(account_id: str, api_key: str) -> dict:
    """Workers AI has no /models route; its catalog is /ai/models/search.
    Only Cloudflare-hosted (@cf/) text models are listed — those are the
    ones the free daily neurons cover."""
    import requests
    if not re.fullmatch(r"[0-9a-fA-F]{32}", (account_id or "").strip()):
        return {"models": [], "base_url": "",
                "error": "Add your Cloudflare account ID (32 characters, from the Workers AI dashboard)."}
    account_id = account_id.strip().lower()
    base = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
    try:
        resp = requests.get(f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/models/search",
                            params={"task": "Text Generation", "per_page": 200},
                            headers={"Authorization": f"Bearer {(api_key or '').strip()}"}, timeout=15)
    except requests.RequestException as e:
        return {"models": [], "base_url": base, "error": f"Could not reach Cloudflare ({type(e).__name__})."}
    if resp.status_code in (401, 403):
        return {"models": [], "base_url": base,
                "error": "Cloudflare rejected the token for this account (it needs Workers AI permission)."}
    try:
        items = resp.json().get("result") or []
    except ValueError:
        items = []
    models = sorted({m.get("name") for m in items
                     if isinstance(m, dict) and str(m.get("name", "")).startswith("@cf/")
                     and "lora" not in str(m.get("name"))}, key=str.lower)
    if not models:
        return {"models": [], "base_url": base, "error": f"Cloudflare returned no models (HTTP {resp.status_code})."}
    return {"models": models, "base_url": base, "error": None}


def fetch_models_from_provider(base_url: str, api_key: str) -> list[str]:
    """Model IDs from an OpenAI-compatible provider; [] on any failure."""
    try:
        return probe_provider_models(base_url, api_key)["models"]
    except Exception:
        return []


def _invalidate_config_cache():
    """Tell config.py to rebuild its merged model lists on next access."""
    try:
        import config
        config._rebuild_model_lists()
    except Exception:
        pass


def has_any_key_set() -> bool:
    """True if at least one critical API key is present in the environment."""
    import config
    return bool(
        config.OPENROUTER_API_KEY
        or config.GOOGLE_GEMINI_API_KEY
        or config.GROQ_API_KEY
        or getattr(config, "ZAI_API_KEY", "")
        or (getattr(config, "CLOUDFLARE_API_KEY", "") and getattr(config, "CLOUDFLARE_ACCOUNT_ID", ""))
    )
