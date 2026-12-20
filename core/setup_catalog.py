"""
Settings → Set up: every key CantoWork needs besides the AI-model keys
(those live in Settings → Providers & keys).

Each entry says what it unlocks and where to get it. Secrets are saved in the encrypted
Wallet (kind "app"); plain settings such as IDs and URLs go to .env. Used by the
Set up page and by the first-run wizard's "Optional extras" step.
"""

from __future__ import annotations

import os

import httpx

# group → items. Each item: env, label, what (it unlocks), url (get a key), secret, test?
GROUPS = [
    {"id": "search", "title": "Web search and research",
     "intro": "Web search already works with no key: CantoWork uses DuckDuckGo for free. Every key below is "
              "optional. In cloud automations (PC off), free search covers news well but general web results "
              "are basic, so a free Tavily key helps most there.",
     "items": [
        {"env": "TAVILY_API_KEY", "steps": "Visit {link} → sign up or sign in → Overview → copy your API key (starts with tvly-) → paste it here.", "label": "Tavily (optional)", "what": "Sharper, AI-ready search results, here and in cloud automations.",
         "url": "https://app.tavily.com", "free": "1,000 free searches a month", "test": "tavily"},
        {"env": "EXA_API_KEY", "steps": "Visit {link} → sign up or sign in → API Keys → copy the key → paste it here.", "label": "Exa", "what": "Deep research that reads whole pages.",
         "url": "https://dashboard.exa.ai", "free": "Free credits to start", "test": "exa"},
        {"env": "FIRECRAWL_API_KEY", "steps": "Visit {link} → sign up or sign in → API Keys → copy the key (starts with fc-) → paste it here.", "label": "Firecrawl", "what": "Reads hard-to-scrape websites.",
         "url": "https://www.firecrawl.dev/app/api-keys", "free": "Free tier"},
        {"env": "SEARXNG_URL", "label": "Your own SearXNG server (optional)",
         "what": "A free, private search engine you run yourself. No key; paste its address, e.g. http://localhost:8888/search.",
         "url": "https://docs.searxng.org/admin/installation.html", "free": "Free, no key", "secret": False,
         "steps": "Install it from {link} (Docker is easiest) → start it → paste its address ending in /search here."},
    ]},
    {"id": "leads", "title": "Finding clients (Prospector)",
     "intro": "Prospector finds businesses on OpenStreetMap for free, with no key. A key below only adds a check "
              "that an email address really exists before Canto writes to it.",
     "items": [
        {"env": "ZEROBOUNCE_API_KEY", "label": "ZeroBounce (optional)", "what": "Checks email addresses before outreach.",
         "url": "https://www.zerobounce.net/members/API", "free": "100 free checks a month",
         "steps": "Visit {link} → sign up or sign in → API → API Keys → copy your key → paste it here."},
        {"env": "REOON_API_KEY", "label": "Reoon (optional)", "what": "Another email checker, if you prefer it to ZeroBounce.",
         "url": "https://emailverifier.reoon.com/api-settings/", "free": "Free daily checks",
         "steps": "Visit {link} → sign up or sign in → API → create an API key → copy it → paste it here."},
    ]},
    {"id": "voice", "title": "Voice", "items": [
        {"env": "GROQ_API_KEY", "steps": "Visit {link} → sign in → Create API Key → copy it (starts with gsk_) → paste it here.", "label": "Groq", "what": "Fast speech-to-text for voice chat and meetings.",
         "url": "https://console.groq.com/keys", "free": "Free", "test": "groq"},
        {"env": "FISH_AUDIO_API_KEY", "steps": "Visit {link} → sign in → API Keys → Create → copy the key → paste it here.", "label": "Fish Audio", "what": "Natural voiceovers in Canto Design videos.",
         "url": "https://fish.audio/app/api-keys/", "free": "Free tier"},
        {"env": "FISH_AUDIO_VOICE_ID", "steps": "Visit {link} → open the voice you like → copy the ID at the end of the page address → paste it here.", "label": "Fish Audio voice ID", "what": "Optional: the voice to use.",
         "url": "https://fish.audio", "secret": False},
    ]},
    {"id": "media", "title": "Free images, video and stock media", "items": [
        {"env": "NVIDIA_NIM_API_KEY", "steps": "Visit {link} → sign in → open any model → Get API Key → Generate → copy it (starts with nvapi-) → paste it here.", "label": "NVIDIA NIM", "what": "Image generation (FLUX) in chat and Canto Design.",
         "url": "https://build.nvidia.com", "free": "Free credits", "test": "nim"},
        {"env": "HF_TOKEN", "steps": "Visit {link} → sign in → Create new token → type Read → Create → copy it (starts with hf_) → paste it here.", "label": "Hugging Face", "what": "Free AI video clips.",
         "url": "https://huggingface.co/settings/tokens", "free": "Free", "test": "hf"},
        {"env": "POLLINATIONS_API_KEY", "steps": "Visit {link} → sign in → Keys → create a key → copy it → paste it here.", "label": "Pollinations", "what": "A backup image generator.",
         "url": "https://enter.pollinations.ai", "free": "Free"},
        {"env": "PEXELS_API_KEY", "steps": "Visit {link} → sign in → Your API Key → fill in the short form → copy the key → paste it here.", "label": "Pexels", "what": "Stock photos and videos for your videos.",
         "url": "https://www.pexels.com/api/", "free": "Free"},
        {"env": "PIXABAY_API_KEY", "steps": "Visit {link} → sign in → scroll to Parameters → copy the value next to “key” → paste it here.", "label": "Pixabay", "what": "More stock photos and videos.",
         "url": "https://pixabay.com/api/docs/", "free": "Free"},
        {"env": "UNSPLASH_ACCESS_KEY", "steps": "Visit {link} → Your apps → New Application → accept the terms → copy the Access Key → paste it here.", "label": "Unsplash", "what": "Stock photos.",
         "url": "https://unsplash.com/oauth/applications", "free": "Free"},
        {"env": "JAMENDO_CLIENT_ID", "steps": "Visit {link} → sign up → create an app → copy its Client ID → paste it here.", "label": "Jamendo", "what": "Free background music.",
         "url": "https://devportal.jamendo.com/", "free": "Free", "secret": False},
    ]},
    {"id": "apps", "title": "App connections", "items": [
        {"env": "COMPOSIO_API_KEY", "steps": "Visit {link} → sign in → Settings → API Keys → copy the key → paste it here.", "label": "Your own Composio key (optional)",
         "what": "Not needed: apps connect through CantoWork's gateway. Add your own key for your own limits.",
         "url": "https://platform.composio.dev/settings", "free": "Free tier"},
        {"env": "TELEGRAM_TOKEN", "steps": "Open {link} in Telegram → send /newbot → pick a name and username → copy the token it sends → paste it here.", "label": "Telegram bot token", "what": "Chat with CantoWork from Telegram.",
         "url": "https://t.me/BotFather", "free": "Free"},
        {"env": "DISCORD_TOKEN", "steps": "Visit {link} → New Application → Bot → Reset Token → copy it → paste it here (turn on Message Content Intent on the same page).", "label": "Discord bot token", "what": "Chat with CantoWork from Discord.",
         "url": "https://discord.com/developers/applications", "free": "Free"},
        {"env": "GITHUB_TOKEN", "steps": "Visit {link} → Generate new token (fine-grained) → no extra permissions needed → Generate → copy it → paste it here.", "label": "GitHub token", "what": "Higher limits when installing skills from GitHub.",
         "url": "https://github.com/settings/personal-access-tokens/new", "free": "Free"},
        {"env": "GOOGLE_MAPS_API_KEY", "steps": "Visit {link} → pick a project → Credentials → Create credentials → API key → copy it → paste it here (enable the Places API too).", "label": "Google Maps", "what": "Maps and places in answers.",
         "url": "https://console.cloud.google.com/apis/credentials", "free": "Free monthly credit"},
    ]},
    {"id": "selfhost", "title": "Self-hosting (advanced)", "advanced": True, "items": [
        {"env": "PLUGINS_GATEWAY_URL", "label": "App-connection gateway URL",
         "what": "Point app connections at your own deployment of website/api/composio.js.", "secret": False},
        {"env": "GITHUB_GATEWAY_URL", "label": "GitHub gateway URL", "what": "Your own website/api/github.js.",
         "secret": False},
        {"env": "VERIFY_GATEWAY_URL", "label": "Email-check gateway URL", "what": "Your own website/api/verify-email.js.",
         "secret": False},
        {"env": "CANTOWORK_SITE_URL", "label": "Website URL", "what": "Your own copy of the CantoWork website.",
         "secret": False},
        {"env": "CANTOWORK_SUPABASE_URL", "label": "Supabase project URL",
         "what": "Your own Supabase project for accounts, the skills gallery and the cloud runner. Restart after changing.",
         "secret": False},
        {"env": "CANTOWORK_SUPABASE_ANON_KEY", "label": "Supabase anon key",
         "what": "The public (anon) key of that project. Restart after changing.", "secret": False},
    ]},
]


def _quality_group() -> dict:
    """Paid image/video providers (core/media_gen.py). One key here makes every picture and clip
    in chat, Canto Design, marketing and Business Builder come from that provider."""
    from core import media_gen
    return {"id": "quality", "title": "AI images and video (quality)",
            "intro": "Optional. Without these, CantoWork makes pictures and clips with free models. Add any one "
                     "key below and every image and AI video (chat, Canto Design, marketing, Business Builder) "
                     "comes from it instead, with the free models as backup. You can also connect your own "
                     "endpoint below the list.",
            "items": [{"env": p["env"], "label": p["name"], "what": p["what"], "url": p["url"], "free": p["free"],
                       "steps": p["steps"], "test": f"media:{pid}", "media": pid, "kinds": p["kinds"]}
                      for pid, p in media_gen.PROVIDERS.items()]}


GROUPS.insert(next(n for n, g in enumerate(GROUPS) if g["id"] == "media"), _quality_group())


def _item_state(it: dict) -> dict:
    from core import wallet
    secret = it.get("secret", True)
    in_wallet = secret and wallet.has(it["env"])
    value = os.environ.get(it["env"], "")
    out = {k: v for k, v in it.items() if k != "test"}
    if it.get("url"):
        out["link_text"] = it["url"].split("://", 1)[-1].rstrip("/")
    out.update(secret=secret, testable=bool(it.get("test")), set=bool(in_wallet or value.strip()))
    if not secret:
        out["value"] = value          # IDs and URLs aren't secrets: show them
    return out


def state() -> dict:
    return {"groups": [dict(g, items=[_item_state(i) for i in g["items"]]) for g in GROUPS]}


def find(env: str) -> dict | None:
    return next((i for g in GROUPS for i in g["items"] if i["env"] == env), None)


def save(env: str, value: str) -> dict:
    """Store one value: secrets into the Wallet, plain settings into .env."""
    it = find(env)
    if it is None:
        raise ValueError("Unknown setting.")
    value = (value or "").strip()
    if it.get("secret", True):
        from core import wallet
        if not value:
            wallet.delete(env)
            os.environ.pop(env, None)
        else:
            wallet.put(env, value, kind="app", note=f"Set up · {it['label']}")
    else:
        from core.web_server import _persist_env_var
        _persist_env_var(env, value)
    return _item_state(it)


async def test(env: str, value: str = "") -> dict:
    """Check a key really works. {ok, message}."""
    it = find(env)
    if not it or not it.get("test"):
        return {"ok": False, "message": "There's no test for this one."}
    key = (value or "").strip() or os.environ.get(env, "")
    if not key:
        return {"ok": False, "message": "Paste a key first."}
    kind = it["test"]
    if kind.startswith("media:"):
        from core import media_gen
        return await media_gen.check_key(kind[6:], key)
    try:
        async with httpx.AsyncClient(timeout=15) as c:
            if kind == "groq":
                r = await c.get("https://api.groq.com/openai/v1/models", headers={"Authorization": f"Bearer {key}"})
            elif kind == "nim":
                r = await c.get("https://integrate.api.nvidia.com/v1/models", headers={"Authorization": f"Bearer {key}"})
            elif kind == "hf":
                r = await c.get("https://huggingface.co/api/whoami-v2", headers={"Authorization": f"Bearer {key}"})
            elif kind == "tavily":
                r = await c.post("https://api.tavily.com/search", json={"api_key": key, "query": "test", "max_results": 1})
            elif kind == "exa":
                r = await c.post("https://api.exa.ai/search", headers={"x-api-key": key},
                                 json={"query": "test", "numResults": 1})
            else:
                return {"ok": False, "message": "There's no test for this one."}
    except httpx.HTTPError:
        return {"ok": False, "message": "Couldn't reach the service. Check your internet connection."}
    if r.status_code in (401, 403):
        return {"ok": False, "message": "That key was rejected."}
    if r.status_code >= 400:
        return {"ok": False, "message": f"The service answered with an error ({r.status_code})."}
    return {"ok": True, "message": "Works."}
