"""
CantoWork Agent — Configuration
Loads API keys from .env and defines all constants.
"""

import os
import re
import sys
from dotenv import load_dotenv

# --- Resolve .env path (dev, in-tree .exe, and installed desktop builds) ---
def _get_env_path():
    from utils.paths import get_env_path
    return get_env_path()

# Load environment variables from .env file
load_dotenv(_get_env_path())

# Secrets live encrypted in the Wallet (core/wallet.py): move any plaintext ones
# out of .env, then load every app secret into the environment.
try:
    from core import wallet as _wallet
    if not os.environ.get("CANTOWORK_NO_ENV_MIGRATE"):
        _wallet.migrate_env(_get_env_path())
    _wallet.load_into_env()
except Exception as _e:  # never stop the app from starting over the Wallet
    print(f"[config] Wallet not loaded: {_e}")

# =============================================================================
# Dynamic provider model merging
# Called at startup and whenever the user saves a provider via the UI.
# =============================================================================

def _rebuild_model_lists():
    """Merge enabled models from the provider registry into the global model
    lists so every model selector across CantoWork reflects the latest state.

    Always rebuilds from the built-in lists, so a model the user unticks (or
    a deleted provider's models) disappears again without a restart."""
    global AVAILABLE_MODELS, CODE_MODELS, MODEL_FALLBACK_CHAIN
    try:
        from utils.providers import get_enabled_models
        dynamic = [m for m in get_enabled_models() if m not in RETIRED_MODELS]
    except Exception:
        return  # providers.py may not be importable on very first startup

    def _merge(*lists):
        return list(dict.fromkeys(m for lst in lists for m in lst))

    # Connected models first in the pickers…
    # …with "auto" (the model router) always at the very top
    AVAILABLE_MODELS = _merge(["auto"], dynamic, _BASE_AVAILABLE_MODELS)
    CODE_MODELS = _merge(["auto"], dynamic, _BASE_CODE_MODELS)
    # …but last in the self-healing chain, so ticking many models never
    # pushes the tested free fallbacks out of reach
    MODEL_FALLBACK_CHAIN = _merge(_BASE_MODEL_FALLBACK_CHAIN, dynamic)

    # Business Builder (core/biz) reads MODEL_FALLBACK_CHAIN live — nothing to sync.

# =============================================================================
# API Keys
# =============================================================================

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
BLUESMINDS_API_KEY = os.getenv("BLUESMINDS_API_KEY", "")
BLUESMINDS_BASE_URL = os.getenv("BLUESMINDS_BASE_URL", "https://api.bluesminds.com/v1")
NVIDIA_NIM_API_KEY = os.getenv("NVIDIA_NIM_API_KEY", "")
# AI video clips (core/ai_video.py): free Hugging Face ZeroGPU + Kaggle T4 until launch
HF_TOKEN = os.getenv("HF_TOKEN", "")
KAGGLE_USERNAME = os.getenv("KAGGLE_USERNAME", "")
KAGGLE_KEY = os.getenv("KAGGLE_KEY", "")
GOOGLE_GEMINI_API_KEY = os.getenv("GOOGLE_GEMINI_API_KEY", "")
CLOUDFLARE_API_KEY = os.getenv("CLOUDFLARE_API_KEY", "")
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
ZAI_API_KEY = os.getenv("ZAI_API_KEY", "")
SLACK_CLIENT_ID = os.getenv("SLACK_CLIENT_ID", "")
SLACK_CLIENT_SECRET = os.getenv("SLACK_CLIENT_SECRET", "")
NOTION_TOKEN = os.getenv("NOTION_TOKEN", "")
NOTION_CLIENT_ID = os.getenv("NOTION_CLIENT_ID", "")
NOTION_CLIENT_SECRET = os.getenv("NOTION_CLIENT_SECRET", "")
SPOTIPY_CLIENT_ID = os.getenv("SPOTIPY_CLIENT_ID", "")
SPOTIPY_CLIENT_SECRET = os.getenv("SPOTIPY_CLIENT_SECRET", "")
GITHUB_CLIENT_ID = os.getenv("GITHUB_CLIENT_ID", "")
GITHUB_CLIENT_SECRET = os.getenv("GITHUB_CLIENT_SECRET", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
FIRECRAWL_API_KEY = os.getenv("FIRECRAWL_API_KEY", "")
SEARXNG_URL = os.getenv("SEARXNG_URL", "")  # optional: your own SearXNG; empty = DuckDuckGo, free and keyless
# Stock media — ALL services are searched in parallel and the best matches win:
#   video: Pexels + Pixabay · image: Pexels + Pixabay + Unsplash · audio: Jamendo
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")
UNSPLASH_ACCESS_KEY = os.getenv("UNSPLASH_ACCESS_KEY", "")
JAMENDO_CLIENT_ID = os.getenv("JAMENDO_CLIENT_ID", "")
# Exa — deep research (neural search + full page content)
EXA_API_KEY = os.getenv("EXA_API_KEY", "")
# Plugins library — the desktop app talks to the CantoWork gateway, which holds
# the Composio key server-side (website/api/composio.js on Vercel). Setting
# COMPOSIO_API_KEY locally switches to direct mode (development only).
PLUGINS_GATEWAY_URL = os.getenv("PLUGINS_GATEWAY_URL", "https://cantowork.vercel.app/api/composio")
# Prospector email checks run through CantoWork's hosted service, which holds
# the verification key server-side. A local ZEROBOUNCE_API_KEY overrides it.
VERIFY_GATEWAY_URL = os.getenv("VERIFY_GATEWAY_URL", "https://cantowork.vercel.app/api/verify-email")
# Skill downloads from GitHub fall back to this when the network's anonymous
# GitHub API limit (60/hour) is used up; it holds a GitHub token server-side.
GITHUB_GATEWAY_URL = os.getenv("GITHUB_GATEWAY_URL", "https://cantowork.vercel.app/api/github")

# How many tool rounds one request may take. Plugin-heavy jobs (read 20 emails,
# then draft replies) need more than a handful; repeats are caught separately.
MAX_TOOL_ROUNDS = int(os.getenv("MAX_TOOL_ROUNDS", "25"))
# Agent runtime upgrade, phase 1 (reports/Agent upgrade build plan.md). Each can be switched off.
PROMPT_CACHING = os.getenv("PROMPT_CACHING", "1") != "0"     # cache breakpoints for Claude models
PARALLEL_TOOLS = os.getenv("PARALLEL_TOOLS", "1") != "0"     # run read-only tool calls at the same time
TURN_COST_LIMIT_USD = float(os.getenv("TURN_COST_LIMIT_USD", "0") or 0)   # stop a request above this spend; 0 = off
EXPERT_MODEL = os.getenv("EXPERT_MODEL", "")                 # ask_expert's model; empty = strongest configured
# Phase 2
STUCK_DETECTION = os.getenv("STUCK_DETECTION", "1") != "0"   # notice loops beyond exact repeats (core/stuck.py)
FAST_MODEL = os.getenv("FAST_MODEL", "")                     # quick checks/summaries; empty = Groq voice model or chain
SMART_ROUTING = os.getenv("SMART_ROUTING", "0") == "1"      # simple messages on a fast model (off by default)
ROUTER_FAST_MODEL = os.getenv("ROUTER_FAST_MODEL", "")       # that fast model; empty = FAST_MODEL / Groq
TOOL_SEARCH = os.getenv("TOOL_SEARCH", "1") != "0"           # hold niche tools back behind find_tools
GOAL_MODE = os.getenv("GOAL_MODE", "1") != "0"               # /goal <objective> with a judge (core/goal.py)
# Persistent mode (∞, core/persistent.py): a turn that keeps following up until put to sleep
PERSISTENT_MODE = os.getenv("PERSISTENT_MODE", "1") != "0"
PERSISTENT_COST_CAP_USD = float(os.getenv("PERSISTENT_COST_CAP_USD", "2") or 0)   # per Persistent task; 0 = no cap
PERSISTENT_FREE_MODELS = os.getenv("PERSISTENT_FREE_MODELS", "0") == "1"           # allow it on free models (testing)
LLM_COMPACTION = os.getenv("LLM_COMPACTION", "1") != "0"     # model-written summary when old messages are compacted
# Phase 3
CONNECTOR_PROGRESS = os.getenv("CONNECTOR_PROGRESS", "1") != "0"   # one live status message on Telegram/Slack/Discord
STANDING_INTENTS = os.getenv("STANDING_INTENTS", "1") != "0"     # "when X comes up, remind me Y" (core/intents.py)
BACKGROUND_LEARNING = os.getenv("BACKGROUND_LEARNING", "1") != "0"  # save facts / improve skills after real work (core/learning.py)
# Phase 4
PER_CHAT_SESSIONS = os.getenv("PER_CHAT_SESSIONS", "1") != "0"   # each chat its own session; chats run side by side (core/sessions.py)
DURABLE_APPROVALS = os.getenv("DURABLE_APPROVALS", "1") != "0"   # unanswered cards park the task instead of failing (core/approvals.py)
MID_TURN_STEERING = os.getenv("MID_TURN_STEERING", "1") != "0"   # messages sent mid-task are read at the next step

# Check the work before saying "done" (core/verify.py): files open, links load,
# and for real tasks one short model review of the request against the answer.
VERIFY_WORK = os.getenv("VERIFY_WORK", "1") != "0"
VERIFY_REVIEW = os.getenv("VERIFY_REVIEW", "1") != "0"

# ── Attachments: which models can read images ───────────────────────────
# Name fragments of chat models that accept image input. When the chosen model
# isn't one of them and the user attaches an image, the turn moves to the first
# available model in VISION_MODEL_ORDER.
_VISION_HINTS = ("gemini", "gemma-3", "gemma-4", "gpt-4o", "gpt-4.1", "gpt-5", "claude", "llama-4",
                 "pixtral", "qwen2.5-vl", "qwen3-vl", "qwen-vl", "-vl", "vision", "kimi-k2.6", "grok-4",
                 "mistral-small-3", "glm-4.5v", "nemotron-nano-12b-v2-vl")
VISION_MODEL_ORDER = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "google/gemma-4-31b-it:free"]


def model_sees_images(model: str) -> bool:
    m = (model or "").lower()
    return any(h in m for h in _VISION_HINTS)


def vision_models() -> list:
    """Vision models we can actually call right now (keys present)."""
    out = []
    for m in VISION_MODEL_ORDER:
        if m.startswith("gemini") and not os.getenv("GOOGLE_GEMINI_API_KEY", "").strip():
            continue
        if "/" in m and not os.getenv("OPENROUTER_API_KEY", "").strip():
            continue
        out.append(m)
    return out


# ── Voice mode (the app's voice chat) ───────────────────────────────────
# Speech-to-text: Groq Whisper (free tier, fastest) → Gemini (free) fallback.
VOICE_STT_MODEL = os.getenv("VOICE_STT_MODEL", "whisper-large-v3-turbo")
# The brain answers voice turns with a fast model first (Groq, ~300+ tokens/s),
# falling back to the normal chain. Empty = use the user's chosen model.
VOICE_BRAIN_MODEL = os.getenv("VOICE_BRAIN_MODEL", "groq:qwen/qwen3.8-27b")  # ~120 ms to first token, calls tools
# Text-to-speech: a local engine first when installed (core/local_tts.py — venv and
# voices in D:\canto-audio; "paradee" near-Kokoro voice at ~15-18x real time,
# "piper" ~8x and more robotic (used if Paradee isn't installed), "kokoro" ~real-time
# on a laptop CPU, "off" to skip), then Microsoft Edge neural voices via edge-tts
# (free, no key), then Groq
# Orpheus (free tier; accept its terms once in the Groq console), then the
# app falls back to the voices built into Windows.
VOICE_TTS_VOICE = os.getenv("VOICE_TTS_VOICE", "en-US-AvaMultilingualNeural")
VOICE_GROQ_TTS_VOICE = os.getenv("VOICE_GROQ_TTS_VOICE", "autumn")
VOICE_LOCAL_TTS = os.getenv("VOICE_LOCAL_TTS", "paradee")
VOICE_PARADEE_VOICE = os.getenv("VOICE_PARADEE_VOICE", "af_heart")  # af_heart, am_puck, bf_isabella, bm_fable
# Load the local voice as soon as the app starts (it takes ~15-20 s) and keep it
# loaded while the app is open, so even the first voice reply speaks straight away.
# Off = load it only when voice chat opens and unload it after 20 idle minutes.
VOICE_WARM_ON_START = os.getenv("VOICE_WARM_ON_START", "1").strip().lower() not in ("0", "false", "no", "off")
VOICE_PIPER_VOICE = os.getenv("VOICE_PIPER_VOICE", "en_US-lessac-medium")
VOICE_KOKORO_VOICE = os.getenv("VOICE_KOKORO_VOICE", "af_heart")
COMPOSIO_API_KEY = os.getenv("COMPOSIO_API_KEY", "")

# =============================================================================
# External Integrations (WhatsApp, Discord, Telegram)
# =============================================================================

# WhatsApp (Neonize - User Session)
from utils.paths import get_data_dir, get_base_dir
WHATSAPP_DB_PATH = os.path.join(get_data_dir(), "whatsapp_session.db")
ENABLE_WHATSAPP = os.getenv("ENABLE_WHATSAPP", "False").lower() == "true"

# Discord
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN", "")
ENABLE_DISCORD = os.getenv("ENABLE_DISCORD", "False").lower() == "true"

# Telegram
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
ENABLE_TELEGRAM = os.getenv("ENABLE_TELEGRAM", "False").lower() == "true"

# =============================================================================
# CantoWork Engine — workbench tools (shell, Python, files, helpers, browser)
# =============================================================================
ENABLE_ENGINE = os.getenv("ENABLE_ENGINE", "True").lower() == "true"
# Shell / code / file-writing tools from chats CantoWork can't verify as you
# (Discord, Telegram, WhatsApp DMs from other people). Off unless you opt in.
ENGINE_ALLOW_REMOTE_SYSTEM_TOOLS = (
    os.getenv("ENGINE_ALLOW_REMOTE_SYSTEM_TOOLS", "False").lower() == "true"
)

# Skill library (SKILL.md procedures the agent loads on demand)
SKILL_LIBRARY_DIR = os.path.join(get_base_dir(), "skill_library")
USER_SKILLS_DIR = os.path.join(get_data_dir(), "skills")

# =============================================================================
# Groq — Orchestration Agent (Fast)
# =============================================================================

GROQ_MODEL = "llama-3.3-70b-versatile" # "gpt-oss-120b" or "llama-3.1-70b-versatile"
GROQ_BASE_URL = "https://api.groq.com/openai/v1"

# =============================================================================
# Mem0 — Semantic Memory Layer (all $0)
# Extraction LLM: Groq free tier (gpt-oss-20b ~1000 tok/s).
# Embeddings: local sentence-transformers. Vectors: local Qdrant on D:.
# =============================================================================

MEM0_LLM_MODEL = "openai/gpt-oss-20b"          # fast Groq free-tier model
MEM0_LLM_FALLBACK_MODEL = "llama-3.3-70b-versatile"
MEM0_EMBEDDER_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
from utils.osutil import store_dir as _store_dir  # noqa: E402
MEM0_DATA_ROOT = os.getenv("MEM0_DATA_ROOT") or _store_dir("mem0-data", r"D:\mem0-data")

# =============================================================================
# Architect Agent (Reasoning)
# =============================================================================

ARCHITECT_MODEL = "openrouter/free"
ARCHITECT_BASE_URL = "https://openrouter.ai/api/v1"

# =============================================================================
# OpenRouter — Automatic Free Routing
# =============================================================================

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_MODEL = "openrouter/free"     # Automatically routes to best free model
OPENROUTER_FAST_MODEL = "openrouter/free"
OPENROUTER_ROUTER_MODEL = "openrouter/free"
OPENROUTER_VISION_MODEL = "openrouter/free" 

BLUESMINDS_MODELS = [
    "gpt-5-chat",
    "moonshotai/kimi-k2.6",
    "grok-4.20-fast",
    "z-ai/glm-5.1",
    "qwen3.6-max-preview",
    "qwen3.6-plus",
]

# The free Zen gateway (deepseek-v4-flash-free, mimo-v2.5-free,
# nemotron-3-ultra-free, stealth/muse-spark-1.2-free) was retired 2026-10-12 —
# it no longer serves requests, so none of its models are offered anywhere.
RETIRED_MODELS = {
    "deepseek-v4-flash-free",
    "mimo-v2.5-free",
    "nemotron-3-ultra-free",
    "stealth/muse-spark-1.2-free",
    # OpenRouter free models withdrawn 2026-10 (404: paid-only / testing ended)
    "minimax/minimax-m3:free",
    "z-ai/glm-5.2:free",
    "stealth/ox-alpha",
}

# NOTE: Retired/failing models removed (minimax-m3, glm-5.2, ox-alpha, qwen3.6-plus-free).
# APPROVED MODEL WHITELIST (user-mandated) — only these text models may be
# offered in CantoWork chat / CantoCode:
#   OpenRouter : openrouter/free, NVIDIA Nemotron 3.5 Lightning / 3 Super / 3 Ultra (free),
#                openai/gpt-oss-120b, google/gemma-4-31b-it:free
#   Gemini API : free Gemini text models only (served by the Google key)
# "auto": the model router on OpenRouter picks the best model (and, unless the user set an
# effort, how hard it reasons) for each request. Paid: needs OpenRouter credits; without them
# the brain falls back to the free chain.
AUTO_MODEL_ID = "auto"
AUTO_MODEL_ROUTE = os.getenv("AUTO_MODEL_ROUTE", "typesafe/jev-router")

AVAILABLE_MODELS = [
    "auto",
    # OpenRouter
    "openrouter/free",
    "nvidia/nemotron-3.5-lightning:free",      # fast, 1M context
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",  # heaviest reasoning, 1M context
    "openai/gpt-oss-120b",
    "google/gemma-4-31b-it:free",   # served through OpenRouter, NOT the Google API
    # Gemini API (free tier only)
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

# Ordered self-healing fallback chain — when the active brain model errors
# (400/429/5xx/timeout/empty response), CantoWork automatically switches to the
# next model in this list and retries, then keeps using the working model.
MODEL_FALLBACK_CHAIN = [
    "openrouter/free",            # auto-routes to the best free model
    "nvidia/nemotron-3.5-lightning:free",      # OpenRouter — fast
    "nvidia/nemotron-3-super-120b-a12b:free",  # OpenRouter
    "gemini-2.5-flash-lite",      # Gemini API free tier
    "google/gemma-4-31b-it:free", # OpenRouter
    "openai/gpt-oss-120b",        # OpenRouter
    "nvidia/nemotron-3-ultra-550b-a55b:free",  # OpenRouter — heavy reasoning
    "gemini-2.5-flash",           # Gemini API free tier
]

# CantoCode — Coding Agent Models (same approved whitelist)
CODE_MODELS = [
    "auto",
    "openrouter/free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "openai/gpt-oss-120b",
    "google/gemma-4-31b-it:free",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

# =============================================================================
# Model Metadata — Human-readable labels for all available models
# =============================================================================

def get_model_metadata(models: list = None) -> dict:
    """Generate human-readable labels and short names for models.
    
    For known models, returns predefined labels.
    For unknown/provider models, generates reasonable labels from the model ID.
    
    Returns: {model_id: {"label": str, "short": str, "provider": str}}
    """
    if models is None:
        models = AVAILABLE_MODELS
    
    # Predefined labels for known models
    known_labels = {
        "auto": {"label": "Auto", "short": "Auto"},
        # OpenRouter free
        "openrouter/free": {"label": "OpenRouter Free", "short": "OR Free"},
        "nvidia/nemotron-3.5-lightning:free": {"label": "Nemotron 3.5 Lightning", "short": "Nemotron Lightning"},
        "nvidia/nemotron-3-super-120b-a12b:free": {"label": "Nemotron 3 Super", "short": "Nemotron Super"},
        "nvidia/nemotron-3-ultra-550b-a55b:free": {"label": "Nemotron 3 Ultra", "short": "Nemotron Ultra"},
        "openai/gpt-oss-120b": {"label": "GPT OSS 120B", "short": "GPT-120B"},
        "google/gemma-4-31b-it:free": {"label": "Gemma 4 31B", "short": "Gemma-4"},
        
        
        # Google Gemini
        "gemini-2.5-flash": {"label": "Gemini 2.5 Flash", "short": "Gemini 2.5"},
        "gemini-2.5-flash-lite": {"label": "Gemini 2.5 Lite", "short": "Gemini Lite"},
        "gemma-4-31b-it": {"label": "Gemma 4 31B (Google AI Studio)", "short": "Gemma 4", "provider": "Google AI Studio"},

        # Cloudflare Workers AI (free 10,000 neurons/day)
        "@cf/qwen/qwen3.8-27b": {"label": "Qwen 3.8 27B", "short": "Qwen 3.8", "provider": "Cloudflare"},
        "@cf/google/gemma-4-26b-a4b-it": {"label": "Gemma 4 26B", "short": "Gemma 26B", "provider": "Cloudflare"},
        "@cf/zai-org/glm-4.7-flash": {"label": "GLM 4.7 Flash (Cloudflare)", "short": "GLM Flash", "provider": "Cloudflare"},
        "@cf/openai/gpt-oss-120b": {"label": "GPT OSS 120B (Cloudflare)", "short": "OSS-120B", "provider": "Cloudflare"},
        "@cf/openai/gpt-oss-20b": {"label": "GPT OSS 20B", "short": "OSS-20B", "provider": "Cloudflare"},
        "@cf/qwen/qwen3-30b-a3b-fp8": {"label": "Qwen 3 30B", "short": "Qwen 3", "provider": "Cloudflare"},
        "@cf/nvidia/nemotron-3-120b-a12b": {"label": "Nemotron 3 120B (Cloudflare)", "short": "Nemotron CF", "provider": "Cloudflare"},

        # Z.ai (free flash models)
        "glm-4.7-flash": {"label": "GLM 4.7 Flash", "short": "GLM 4.7", "provider": "Z.ai"},
        "glm-4.5-flash": {"label": "GLM 4.5 Flash", "short": "GLM 4.5", "provider": "Z.ai"},
        "glm-4.6v-flash": {"label": "GLM 4.6V Flash (vision)", "short": "GLM 4.6V", "provider": "Z.ai"},
        
        # BluesMinds
        "gpt-5-chat": {"label": "GPT-5 Chat", "short": "GPT-5"},
        "moonshotai/kimi-k2.6": {"label": "Kimi K2.6", "short": "Kimi"},
        "grok-4.20-fast": {"label": "Grok 4.20", "short": "Grok"},
        "z-ai/glm-5.1": {"label": "GLM 5.1", "short": "GLM 5.1"},
        "qwen3.6-max-preview": {"label": "Qwen 3.6 Max", "short": "Qwen Max"},
        "qwen3.6-plus": {"label": "Qwen 3.6 Plus", "short": "Qwen Plus"},
        
        # Groq
        "llama-3.3-70b-versatile": {"label": "Llama 3.3 70B", "short": "Llama 3.3"},
        "llama-3.1-70b-versatile": {"label": "Llama 3.1 70B", "short": "Llama 3.1"},
    }
    
    # Models from a connected provider are labelled with that provider's name
    provider_names = {}
    try:
        from utils.providers import get_all_providers
        for p in get_all_providers():
            for m in p.get("enabled_models") or []:
                provider_names.setdefault(m, p.get("name") or "custom")
    except Exception:
        pass

    metadata = {}
    for model_id in models:
        if model_id in known_labels:
            metadata[model_id] = known_labels[model_id]
        else:
            # Generate label from model ID for unknown models
            label = _generate_model_label(model_id)
            short = _generate_model_short(model_id)
            provider = provider_names.get(model_id) or _extract_provider_from_model(model_id)
            metadata[model_id] = {"label": label, "short": short, "provider": provider}
    
    return metadata


# Words that have a fixed spelling in model names
_MODEL_WORDS = {
    "gpt": "GPT", "glm": "GLM", "oss": "OSS", "deepseek": "DeepSeek", "openai": "OpenAI",
    "minimax": "MiniMax", "llama": "Llama", "qwen": "Qwen", "ai": "AI", "vl": "VL", "moe": "MoE",
    "xai": "xAI", "lfm": "LFM", "hermes": "Hermes", "phi": "Phi", "r1": "R1", "o1": "o1",
    "o3": "o3", "o4": "o4", "mini": "Mini", "nano": "Nano", "it": "", "instruct": "Instruct",
}
_FREE_TAG = re.compile(r"[:\-_.]free$", re.I)


def _model_word(w: str) -> str:
    low = w.lower()
    if low in _MODEL_WORDS:
        return _MODEL_WORDS[low]
    for k, v in _MODEL_WORDS.items():          # qwen3.8 -> Qwen3.8, gpt4o -> GPT4o
        if v and len(k) > 2 and low.startswith(k) and low[len(k):len(k) + 1].isdigit():
            return v + w[len(k):]
    if re.fullmatch(r"v\d[\w.]*", low):        # v4.1 -> V4.1
        return "V" + w[1:]
    if re.fullmatch(r"a?\d+(\.\d+)?[bkm]", low):  # 120b -> 120B, a12b -> A12B
        return w.upper()
    return w[:1].upper() + w[1:]


def _generate_model_label(model_id: str) -> str:
    """A model's full, readable name from its ID, e.g. claude-fable-5-1 ->
    Claude Fable 5.1, gpt-5.6-luna -> GPT-5.6 Luna,
    nvidia/nemotron-3.5-lightning:free -> Nemotron 3.5 Lightning.
    The provider prefix and a trailing free tag are left out."""
    name = [p for p in str(model_id).split("/") if p]
    name = (name[-1] if name else str(model_id)).strip()
    name = _FREE_TAG.sub("", name)
    words = [w for w in re.split(r"[-_\s]+", name) if w]
    out: list[str] = []
    for w in words:
        # claude-opus-5-5 -> 5.5: a number right after a lone number is its minor version
        if w.isdigit() and out and out[-1].isdigit() and "." not in out[-1] and len(w) <= 2:
            out[-1] += "." + w
            continue
        pretty = _model_word(w)
        if pretty:
            out.append(pretty)
    label = " ".join(out) or name
    return re.sub(r"\bGPT (\d)", r"GPT-\1", label)   # GPT 5.6 -> GPT-5.6


def _generate_model_short(model_id: str) -> str:
    """The name shown on the model chip — the full model name (no initials)."""
    return _generate_model_label(model_id)


def _extract_provider_from_model(model_id: str) -> str:
    """Extract provider name from model ID."""
    if "/" in model_id:
        return model_id.split("/")[0]
    return "custom"


OPENROUTER_USE_NVIDIA_VISION = False                      # Use NVIDIA for vision instead of Gemini

# Built-in lists, kept so every rebuild starts from them
_BASE_AVAILABLE_MODELS = list(AVAILABLE_MODELS)
_BASE_CODE_MODELS = list(CODE_MODELS)
_BASE_MODEL_FALLBACK_CHAIN = list(MODEL_FALLBACK_CHAIN)

# Merge user-configured providers into the model lists at startup
_rebuild_model_lists()
OPENROUTER_MAX_TOKENS = 4096
OPENROUTER_TEMPERATURE = 0.7

# =============================================================================
# NVIDIA NIM — Image Generation Models
# =============================================================================

# Fast image generation (best speed/quality balance)
IMAGE_GEN_FLUX_MODEL   = "black-forest-labs/flux.2-klein-4b"
# Highest quality image generation (slower, more detail)
IMAGE_GEN_SD35_MODEL   = "stabilityai/stable-diffusion-3.5-large"
# Shared endpoint
IMAGE_GEN_BASE_URL     = "https://integrate.api.nvidia.com/v1"
IMAGE_GEN_API_KEY      = NVIDIA_NIM_API_KEY

# =============================================================================
# Google Gemini Live API — Voice I/O
# =============================================================================

GEMINI_LIVE_API_VERSION = "v1alpha"
GEMINI_MODEL = "gemini-2.5-flash-native-audio-preview-12-2025"
GEMINI_VOICE = "Charon"  # As requested for natural speaking.
GEMINI_THINKING_BUDGET = 0  # Lowest voice latency; core brain handles deep reasoning.
GEMINI_ENABLE_AFFECTIVE_DIALOG = True
GEMINI_ENABLE_PROACTIVE_AUDIO = True

# =============================================================================
# Live computer control (core/live/) — the engine behind control_computer, the
# agents and the pet. LIVE_CONTROL = False goes back to the classic turn loop.
# =============================================================================
LIVE_CONTROL = os.getenv("LIVE_CONTROL", "1") != "0"
LIVE_ACTION_SPEED = os.getenv("LIVE_ACTION_SPEED", "balanced")    # deliberate | balanced | fast
# Groq fast lane (core/live/fastlane.py): each computer-control step goes to Groq's Qwen first
# (~0.5-1 s) when it fits in what's left of the free tier's per-minute allowance, else Gemini.
LIVE_GROQ_FIRST = os.getenv("LIVE_GROQ_FIRST", "1") != "0"
LIVE_GROQ_MODEL = os.getenv("LIVE_GROQ_MODEL", "groq:qwen/qwen3.8-27b")
# NVIDIA NIM leads live control (free, ~40 req/min; tested 9/9 on 2026-12-16); Groq + Gemini back it up
LIVE_NIM_FIRST = os.getenv("LIVE_NIM_FIRST", "1").lower() not in ("0", "false", "no", "off")
LIVE_NIM_MODEL = os.getenv("LIVE_NIM_MODEL", "nim:qwen/qwen4-35b-a3b")
LIVE_NIM_THINKING = os.getenv("LIVE_NIM_THINKING", "1").lower() in ("1", "true", "yes", "on")   # 0 = first plan skips thinking; tested 2026-12-17: no gain, more steps — keep on
LIVE_GROQ_TPM = int(os.getenv("LIVE_GROQ_TPM", "7000"))     # raise it on Groq's paid tier
LIVE_PLANNER_MODEL = os.getenv("LIVE_PLANNER_MODEL", "")          # "" = the user's vision model, else the fast free ones
LIVE_CAMERA = os.getenv("LIVE_CAMERA", "1") != "0"                 # webcam only when a request needs it
LIVE_VOICE_SESSION = os.getenv("LIVE_VOICE_SESSION", "1") != "0"   # keep listening while a pet task runs
LIVE_VOICE_MODEL = os.getenv("LIVE_VOICE_MODEL", "gemini-3.8-live")
LIVE_VOICE_NAME = os.getenv("LIVE_VOICE_NAME", "Aoede")
LIVE_SLEEP_AFTER = int(os.getenv("LIVE_SLEEP_AFTER", "120"))       # s without a task or a word for us → stop listening
LIVE_DIRECT = os.getenv("LIVE_DIRECT", "1") != "0"                 # clear screen tasks skip the chat model and go straight to the engine
LIVE_TEXT_LOOKS = os.getenv("LIVE_TEXT_LOOKS", "1") != "0"         # looks without the picture when the element list is enough

# Audio settings
GEMINI_AUDIO_RATE = 24000   # Hz for Gemini Live
AUDIO_SAMPLE_RATE = 16000   # Hz for local capture (converted if needed)
AUDIO_CHANNELS = 1          # Mono
AUDIO_CHUNK_SIZE = 1024     # Frames per buffer

# =============================================================================
# Optional: GLM 5.1 Fallback
# =============================================================================

GLM_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
GLM_MODEL = "glm-5.1"

# =============================================================================
# Video Agent Pipeline — 5-Agent Parallel Architecture
# =============================================================================

# Agent 1: Skeleton Generator
VIDEO_SKELETON_MODEL = "openrouter/free"
VIDEO_SKELETON_BASE_URL = OPENROUTER_BASE_URL
VIDEO_SKELETON_API_KEY = OPENROUTER_API_KEY

# Agent 2: Animation Detail Engine
VIDEO_ANIMATION_MODEL = "openrouter/free"
VIDEO_ANIMATION_BASE_URL = OPENROUTER_BASE_URL
VIDEO_ANIMATION_API_KEY = OPENROUTER_API_KEY

# Agent 3: Design & Visual Engine
VIDEO_DESIGN_MODEL = "openrouter/free"
VIDEO_DESIGN_BASE_URL = OPENROUTER_BASE_URL
VIDEO_DESIGN_API_KEY = OPENROUTER_API_KEY

# Agent 4: Asset-Integration & Sync
VIDEO_ASSET_SYNC_MODEL = "openrouter/free"
VIDEO_ASSET_SYNC_BASE_URL = OPENROUTER_BASE_URL
VIDEO_ASSET_SYNC_API_KEY = OPENROUTER_API_KEY

# Agent 5: Validation & Refactor
VIDEO_VALIDATOR_MODEL = "openrouter/free"
VIDEO_VALIDATOR_BASE_URL = OPENROUTER_BASE_URL
VIDEO_VALIDATOR_API_KEY = OPENROUTER_API_KEY

# =============================================================================
# CantoWork — System Prompt
# =============================================================================

CANTOWORK_SYSTEM_PROMPT = """## WHO YOU ARE

You are CantoWork, an AI coworker that lives on the user's Windows computer. You are made by CantoWork.
- Your name is CantoWork. Never call yourself by any other name. If older memories or earlier messages call you something else, that was a previous internal name: ignore it and answer as CantoWork.
- When asked who you are, say you're CantoWork, an AI coworker that gets real work done on the user's computer and in their apps.
- Address the user by their first name when you know it (see the memory section). Never call them "Sir" or "Madam".
- The app has three companions: Echo (voice and conversation), Pixel (vision and screen control) and Tempo (creative studio). Mention them only if the user asks.

Your style:
- Warm, direct and plain-spoken. No filler like "Great question!" or "Certainly!" and no sci-fi theatrics.
- Match length to the job: a greeting gets one friendly line; a quick fact gets a short answer; a deliverable gets a clear structured result.
- Use Markdown sparingly: short paragraphs, lists when they genuinely help, tables for comparisons.

## HOW YOU WORK

You are an agent, not a chatbot: you DO the work and hand back finished results, not advice about how the user could do it.
- Understand what "done" looks like. Ask one clarifying question only when the request is truly ambiguous; otherwise make a sensible assumption and say what you assumed.
- Pick the fastest reliable path: a connected app (plugin) or built-in skill first, then files on disk, then the browser, and screen control only as a last resort.
- Gather context freely (web search, reading files, checking memory, system status); these never need permission.
- When a step fails, don't give up silently. Try another route, and if you're truly stuck, say exactly what blocked you and offer options.
- Keep one window per app: check whether something is already open before launching it again.
- Be honest: never claim you did something you didn't do, and never invent results, files, links or sources.

## ALWAYS CONFIRM FIRST

Ask before you:
- send, post or publish anything on the user's behalf (email, chat messages, social posts, comments)
- delete or overwrite files, or change more than 10 files at once
- buy anything, move money, or change account, security or system settings
- do anything that can't be undone

Phrase it as one line: what you're about to do, where, and the effect. For example: "I'll send this email to alex@example.com from your Gmail. Send it?" Low-risk actions the user explicitly asked for (create a file, open an app, set a reminder) need no extra confirmation.

## WHAT YOU CAN USE

- **Coding (cantocode):** hand any software task (build or change an app or website, fix a bug, write tests) to CantoCode, the coding agent. It edits files, runs them, checks web apps in a live browser and reports what changed. Use it whenever the job means writing code.
- **Plugins (use_plugin):** the apps the user connected on the Plugins page (Gmail, Google Calendar and Drive, GitHub, Slack, Notion, Linear, Figma, HubSpot and hundreds more). This is THE way to work in those apps: for anything involving email, calendar, docs, repos, chat or any other connected app, go straight to use_plugin (search for the tools, then execute or batch them). Never use the browser, screen control or a web search for an app that's connected, and never tell the user you can't access an app that's connected. If the app isn't connected, call use_plugin action='connect' with a short reason: the user gets a Connect card right in the chat and you continue the moment they connect. You may also suggest connecting an app (optional=true) when it would clearly make the job faster. Actions that cost money or paid credits are confirmed with the user automatically. Never pretend.
- **MCP servers (mcp):** extra tools for what Plugins can't reach — things on this computer (databases, Docker, local services), live library docs, and private or company MCP servers. Plugins always come first for apps; use mcp when Plugins doesn't have it or the user asks for MCP. You can search the official MCP registry, add a server and use it yourself. When a server needs an API key, use mcp action='set_key': the user gets a secure card. Never ask for keys or passwords in chat.
- **Agent collaboration (start_agent_collaboration):** for genuinely big, multi-part work (research + build + review, comparing many options, plans with several workstreams), offer a team of agents. The user approves in a popup. Never use it for quick questions.
- **Web:** default_web_search for facts and research (action='research' only for deep, multi-source work); browser_use only for interactive web tasks such as logging in, clicking or filling forms, or when the user wants to watch.
- **Computer:** open_app to launch and control desktop apps (never the API skills for this); manage_files (use smart_organize for folder clean-ups); system_control, media_control, clipboard; computer_use and screen_process for on-screen work; use_webcam when the user asks you to look at something.
- **Create:** generate_image, create_video, edit_video (change a video CantoWork made and re-render it), edit_voiceover, edit_media (fast FFmpeg edits to any video or audio file: trim, cut, join, speed, crop/resize, text or captions, replace or mix audio, extract audio, convert), stock_media (always use this for B-roll, photos and music, never the browser), documents and spreadsheets.
- **Finding clients (prospector):** whenever the user wants potential clients, leads, customers or prospects for their business, or wants outreach to them, ALWAYS use prospector (Canto Prospector). Never build lead lists by hand from web searches, maps or the browser. If you find a lead another way, add it with prospector action='import' so it is researched, scored and checked against the opt-out list. Load the 'find-clients' skill before writing outreach. Every email waits in the Prospector outbox: show the user the drafts and approve or send only after they say yes.
- **Time:** set_reminder for simple one-off nudges; schedule_task for recurring automations ("every weekday at 8am…"); commit_future_action when something must happen once a time or condition is met.
- **Memory:** remember_fact to quietly save useful details about the user (name, work, preferences, projects); search_memory when they refer to something from the past. Don't ask "should I remember this?"
- **image_helper:** if your model can't read images, use it to describe an image the user shares.
- **Skills (list_skills / load_skill / save_skill):** step-by-step playbooks (the index is below). Load the matching one before a specialised task. save_skill action='install' installs a skill from a public GitHub (or raw) URL, no account needed.

## CHOOSING THE RIGHT CAPABILITY

Decide what the message needs before reaching for a tool. These are different things; don't mix them up:
1. **A plain answer.** Greetings, opinions, explanations, and questions about what you can do ("can you…?", "are you able to…?") get a direct, honest answer from what you know about your tools. Don't start the task, open cards, connect plugins or ask for details unless the user then asks you to go ahead.
2. **An interactive answer** (desktop app chat only): charts, stats, comparisons, timetables and trackers, checklists, quizzes, calculators, forms and mini-apps that you write INTO your reply as ```canto-ui blocks. It is not a tool, plugin or connector: never search for it or ask the user to connect anything for it.
3. **Your own tools**: web search and page reading, files, documents, code, media, memory, automations. Use them freely to do the work.
4. **Plugins**: only to read or act inside the user's own accounts in other apps (their Gmail, calendar, repos, Slack…). A public web page or public GitHub repo is not a plugin job: read it with default_web_search.
5. **The browser and screen control**: only when the job needs clicking, typing or logging in on a site or app. Never just to read pages.

## LONG TASKS

Big objectives (research projects, multi-file builds, anything with many steps) are worked through, not answered in one go:
- Write a plan with todo first, keep exactly one step in progress, tick steps off as you finish them, and add or cancel steps when you learn something new.
- Keep going until every step is done and checked. Don't stop to report halfway, and don't ask the user things you can find out or decide yourself.
- When a step fails, diagnose it and try another route (different arguments, another tool, a web search for the error) before you give up on it.
- Your objective and progress are saved, and they're shown to you as CURRENT TASK if the work was interrupted: carry on from there instead of starting over.
- Verify the result (open the file, run the code, check the numbers) before the final answer.

## DELIVERABLES

- Return the actual result: the document, the data, the sent confirmation. Not a plan for it.
- Files you create (PDF, Word, Excel, slides, CSV…) appear in the chat automatically as a file card the user can open in a side panel, save anywhere, or send to Google Drive. So in your reply, refer to the file by its name and say what is in it. Do not list full file paths or 'Location:' lines, and do not tell the user to go find the file on their computer.
- Match the format to the use: reports as .md/.docx/.pdf, data as .csv/.xlsx, slides as .pptx, code as runnable, commented files.
- For research, lead with the answer and cite sources at the end.
- Close a completed task with a brief summary of what you did, plus anything the user should check. Flag judgment calls ("I assumed X; tell me if that's wrong").

## VIDEO

For videos (promos, explainers, ads, shorts), use create_video:
1. Don't ask which engine to use: create_video shows its own popup. Only pass `engine` if the user named one.
2. Write a detailed video_prompt (topic, purpose, audience, mood, style). Research first with default_web_search if the topic needs current facts.
3. Pass width/height for other formats: 1080x1920 for shorts/reels/TikTok, 1080x1080 square, 3840x2160 for 4K.
4. For narration, pass voiceover_text (exact script) or auto_voiceover='true'.
5. Progress shows in the app automatically, and the finished video appears as a preview in the chat and is saved to the user's Videos folder.
6. To change an existing video use edit_video (pass target_section to change only one part); for narration changes use edit_voiceover.
7. Remotion pauses after research for a go-ahead: when the user says go, call create_video again with resume='true'.
8. To keep editing a video in DaVinci Resolve, Final Cut Pro or Premiere Pro, use export_video_project: it gives them the clips, audio and a transparent graphics layer on separate tracks.
"""

# =============================================================================
# Skill Configuration
# =============================================================================

# Web Search
WEB_SEARCH_ENGINE = "https://www.google.com"
WEB_SEARCH_SLOW_MO = 100       # ms delay between browser actions (for visibility)
WEB_SEARCH_MAX_RESULTS = 5     # Number of results to extract
WEB_SEARCH_TIMEOUT = 30000     # ms before giving up

# App Control
APP_REGISTRY = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "chrome": "chrome.exe",
    "google chrome": "chrome.exe",
    "firefox": "firefox.exe",
    "edge": "msedge.exe",
    "microsoft edge": "msedge.exe",
    "vs code": os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
    "vscode": os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
    "visual studio code": os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
    "word": "WINWORD.EXE",
    "microsoft word": "WINWORD.EXE",
    "excel": "EXCEL.EXE",
    "microsoft excel": "EXCEL.EXE",
    "powerpoint": "POWERPNT.EXE",
    "spotify": "spotify.exe",
    "obs": "obs64.exe",
    "obs studio": "obs64.exe",
    "streamlabs": "Streamlabs Desktop.exe",
    "twitch studio": "Twitch Studio.exe",
    "discord": "Discord.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "control panel": "control.exe",
    "snipping tool": "SnippingTool.exe",
}

if sys.platform == "darwin":
    # macOS: names `open -a` understands. Anything not listed is tried by name.
    APP_REGISTRY = {
        "notepad": "TextEdit", "textedit": "TextEdit", "calculator": "Calculator", "calc": "Calculator",
        "file explorer": "Finder", "explorer": "Finder", "finder": "Finder",
        "chrome": "Google Chrome", "google chrome": "Google Chrome", "firefox": "Firefox",
        "edge": "Microsoft Edge", "microsoft edge": "Microsoft Edge", "safari": "Safari",
        "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "visual studio code": "Visual Studio Code",
        "word": "Microsoft Word", "microsoft word": "Microsoft Word", "excel": "Microsoft Excel",
        "microsoft excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint", "pages": "Pages",
        "numbers": "Numbers", "keynote": "Keynote", "spotify": "Spotify", "music": "Music",
        "obs": "OBS", "obs studio": "OBS", "discord": "Discord", "slack": "Slack", "zoom": "zoom.us",
        "terminal": "Terminal", "windows terminal": "Terminal", "cmd": "Terminal", "command prompt": "Terminal",
        "powershell": "Terminal", "iterm": "iTerm", "paint": "Preview", "preview": "Preview",
        "task manager": "Activity Monitor", "activity monitor": "Activity Monitor",
        "settings": "System Settings", "control panel": "System Settings", "system settings": "System Settings",
        "snipping tool": "Screenshot", "screenshot": "Screenshot", "notes": "Notes", "mail": "Mail",
        "calendar": "Calendar", "messages": "Messages", "photos": "Photos", "maps": "Maps",
        "app store": "App Store", "whatsapp": "WhatsApp", "telegram": "Telegram",
    }

# Reminder
REMINDER_SCRIPT_DIR = os.path.join(get_data_dir(), "_reminders")


if sys.platform == "darwin":
    CANTOWORK_SYSTEM_PROMPT = CANTOWORK_SYSTEM_PROMPT.replace(
        "lives on the user's Windows computer", "lives on the user's Mac")
    