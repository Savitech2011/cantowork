"""
CantoWork — Plugin library (powered by Composio)

Connectors are the channels people use to *talk* to CantoWork (WhatsApp,
Discord, Telegram). Plugins are the apps CantoWork *works inside*: it reads,
writes and creates things in Gmail, GitHub, Notion, Slack, Figma and hundreds
more, each user connecting only the apps they want.

Composio provides the catalog, the hosted sign-in (the app's own "Allow"
page opens in the browser), per-user credential storage and agent-ready
tools. Flow:

  connect(slug) → ensure an auth config for the toolkit (Composio-managed
  OAuth where available) → create a link session for this user → open the
  link in the browser → the user allows access → Composio redirects to
  /api/plugins/callback (and a poller watches the account in parallel) →
  account turns ACTIVE → the desktop window comes to the front showing
  "Connected" and the agent's tools are refreshed.

Transport: by default every call goes through the CantoWork gateway
(website/api/composio.js on Vercel). The Composio key lives only there; each
install gets a signed token and the gateway pins every request to that
install's own Composio user. A local COMPOSIO_API_KEY switches to calling
https://backend.composio.dev/api/v3.1 directly (development only).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
import uuid
import webbrowser

import httpx

import config
from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

API_BASE = os.getenv("COMPOSIO_BASE_URL", "https://backend.composio.dev/api/v3.1")
LOGO_URL = "https://logos.composio.dev/api/{slug}"
CATALOG_TTL = 24 * 3600
TOOLS_TTL = 6 * 3600               # per-app tool lists for search
CONNECT_TIMEOUT = 10 * 60          # how long a pending sign-in is watched
from utils.osutil import BACKEND_PORT as CALLBACK_PORT  # noqa: E402

# Shown first, in this order. Every slug verified against Composio's catalog.
FEATURED = [
    "gmail", "googlecalendar", "googledrive", "googledocs", "googlesheets", "github",
    "slack", "notion", "outlook", "microsoft_teams", "linear", "jira", "figma", "canva",
    "hubspot", "salesforce", "trello", "asana", "clickup", "airtable", "dropbox",
    "one_drive", "zoom", "spotify", "youtube", "shopify", "stripe", "todoist",
]

# Offline catalog — what the library shows before an API key is set, or if
# Composio can't be reached. (slug, name, category, description)
_BUILTIN = [
    ("gmail", "Gmail", "Email", "Read, search, draft and send email, manage labels and threads."),
    ("googlecalendar", "Google Calendar", "Productivity", "See your schedule, create events and find free time."),
    ("googledrive", "Google Drive", "Files", "Search, read, upload and organize files and folders."),
    ("googledocs", "Google Docs", "Documents", "Create, read and edit Google Docs."),
    ("googlesheets", "Google Sheets", "Spreadsheets", "Read and update spreadsheets, add rows, run lookups."),
    ("googlemeet", "Google Meet", "Meetings", "Create meetings and get recordings and transcripts."),
    ("googletasks", "Google Tasks", "Productivity", "Manage task lists and to-dos."),
    ("github", "GitHub", "Developer tools", "Work with repos, issues, pull requests and code search."),
    ("gitlab", "GitLab", "Developer tools", "Projects, merge requests, issues and pipelines."),
    ("slack", "Slack", "Communication", "Search conversations, post messages and manage channels."),
    ("notion", "Notion", "Documents", "Search, create and update pages and databases."),
    ("outlook", "Outlook", "Email", "Microsoft email and calendar."),
    ("microsoft_teams", "Microsoft Teams", "Communication", "Chats, channels and meetings in Teams."),
    ("linear", "Linear", "Project management", "Create and update issues, projects and cycles."),
    ("jira", "Jira", "Project management", "Track and update issues and sprints."),
    ("confluence", "Confluence", "Documents", "Search and edit team wiki pages."),
    ("figma", "Figma", "Design", "Read files, comments and design components."),
    ("canva", "Canva", "Design", "Search, create, autofill and export designs."),
    ("miro", "Miro", "Design", "Work with boards, sticky notes and shapes."),
    ("hubspot", "HubSpot", "CRM", "Contacts, companies, deals and tickets."),
    ("salesforce", "Salesforce", "CRM", "Leads, accounts, opportunities and records."),
    ("pipedrive", "Pipedrive", "CRM", "Deals, people and activities."),
    ("trello", "Trello", "Project management", "Boards, lists and cards."),
    ("asana", "Asana", "Project management", "Tasks, projects and teams."),
    ("clickup", "ClickUp", "Project management", "Tasks, lists, docs and goals."),
    ("monday", "monday.com", "Project management", "Boards, items and updates."),
    ("todoist", "Todoist", "Productivity", "Tasks, projects and due dates."),
    ("airtable", "Airtable", "Spreadsheets", "Bases, tables and records."),
    ("dropbox", "Dropbox", "Files", "Files, folders and sharing links."),
    ("one_drive", "OneDrive", "Files", "Microsoft cloud files and folders."),
    ("box", "Box", "Files", "Enterprise file storage and sharing."),
    ("zoom", "Zoom", "Meetings", "Schedule meetings and get recordings."),
    ("calendly", "Calendly", "Meetings", "Event types, bookings and availability."),
    ("spotify", "Spotify", "Entertainment", "Playback, playlists and library."),
    ("youtube", "YouTube", "Social", "Search videos, manage playlists and channel data."),
    ("reddit", "Reddit", "Social", "Search, post and comment."),
    ("twitter", "X (Twitter)", "Social", "Post, search and read timelines."),
    ("linkedin", "LinkedIn", "Social", "Share posts and read your profile."),
    ("shopify", "Shopify", "E-commerce", "Products, orders and customers."),
    ("stripe", "Stripe", "Finance", "Payments, customers, invoices and subscriptions."),
    ("quickbooks", "QuickBooks", "Finance", "Invoices, bills, customers and reports."),
    ("xero", "Xero", "Finance", "Accounting, invoices and contacts."),
    ("mailchimp", "Mailchimp", "Marketing", "Audiences, campaigns and reports."),
    ("zendesk", "Zendesk", "Support", "Tickets, users and help center."),
    ("intercom", "Intercom", "Support", "Conversations, contacts and articles."),
    ("freshdesk", "Freshdesk", "Support", "Tickets and contacts."),
    ("supabase", "Supabase", "Developer tools", "Databases, tables and storage."),
    ("vercel", "Vercel", "Developer tools", "Projects, deployments and domains."),
    ("sentry", "Sentry", "Developer tools", "Issues, events and releases."),
    ("webflow", "Webflow", "Websites", "Sites, CMS collections and items."),
    ("wordpress", "WordPress", "Websites", "Posts, pages and media."),
    ("typeform", "Typeform", "Forms", "Forms and responses."),
    ("docusign", "DocuSign", "Documents", "Envelopes, templates and signatures."),
    ("instagram", "Instagram", "Social", "Business account media and insights."),
    ("facebook", "Facebook", "Social", "Pages, posts and insights."),
]

# Verbs that make a tool an action ("can do") rather than a read ("can see").
# Leading verbs that make a tool an action ("can do") rather than a read ("can see").
_WRITE_VERBS = {
    "CREATE", "SEND", "UPDATE", "DELETE", "ADD", "REMOVE", "POST", "REPLY", "MOVE", "INSERT", "UPLOAD",
    "MODIFY", "ARCHIVE", "EXECUTE", "RUN", "PATCH", "PUT", "SET", "WRITE", "EDIT", "MERGE", "CLOSE",
    "ASSIGN", "INVITE", "SHARE", "STAR", "UNSTAR", "TRASH", "UNTRASH", "APPEND", "COPY", "RENAME",
    "SCHEDULE", "CANCEL", "PUBLISH", "FORWARD", "DRAFT", "COMMENT", "BATCH", "APPROVE", "COMMIT",
    "FORK", "LOCK", "UNLOCK", "DISMISS", "MARK", "FOLLOW", "UNFOLLOW", "PIN", "UNPIN", "REACT",
    "TRANSFER", "IMPORT", "REQUEST", "MUTE", "UNMUTE", "BLOCK", "UNBLOCK", "RESTORE", "DUPLICATE",
    "ENABLE", "DISABLE", "TRIGGER", "DISPATCH", "RERUN", "REVERT", "RESOLVE", "REOPEN", "START",
    "STOP", "UPSERT", "REPLACE", "CLEAR", "INSTALL", "UNINSTALL", "SUBMIT", "SIGN", "TRANSITION",
    "TAG", "UNTAG", "LABEL", "SNOOZE", "ACCEPT", "DECLINE", "REJECT", "LIKE", "UNLIKE", "RETWEET",
}


def _is_action(tool: dict) -> bool:
    slug = str(tool.get("slug") or "").upper()
    tk = str((tool.get("toolkit") or {}).get("slug") or "").upper()
    rest = slug[len(tk) + 1:] if tk and slug.startswith(tk + "_") else slug.split("_", 1)[-1]
    words = [w for w in rest.split("_") if w]
    return bool(words) and words[0] in _WRITE_VERBS


# Phrases that point at a specific app -> the apps that can do it (first = default suggestion).
_INTENTS = [(re.compile(rx, re.I), slugs) for rx, slugs in [
    (r"\bgmail\b", ["gmail"]),
    (r"\b(outlook|hotmail)\b", ["outlook"]),
    (r"\b(inbox|e-?mails?|mailbox|unread mail|my mail)\b", ["gmail", "outlook"]),
    (r"\b(google calendar|gcal)\b", ["googlecalendar"]),
    (r"\b(my calendar|calendar|my meetings|my schedule for)\b", ["googlecalendar", "outlook"]),
    (r"\b(google drive|my drive)\b", ["googledrive"]),
    (r"\bgoogle docs?\b", ["googledocs"]),
    (r"\bgoogle sheets?\b", ["googlesheets"]),
    (r"\bgoogle meet\b", ["googlemeet"]),
    (r"\bgoogle tasks\b", ["googletasks"]),
    (r"\bgithub\b|\bpull requests?\b|\bmy repos?\b|\bmy repositor(y|ies)\b", ["github"]),
    (r"\bgitlab\b|\bmerge requests?\b", ["gitlab"]),
    (r"\bslack\b", ["slack"]),
    (r"\bnotion\b(?! of)", ["notion"]),
    (r"\b(microsoft teams|ms teams)\b", ["microsoft_teams"]),
    (r"\blinear (issue|ticket|project|cycle)s?\b|\bin linear\b|\bon linear\b", ["linear"]),
    (r"\bjira\b", ["jira"]),
    (r"\bconfluence\b", ["confluence"]),
    (r"\bfigma\b", ["figma"]),
    (r"\bcanva\b", ["canva"]),
    (r"\bmiro\b", ["miro"]),
    (r"\bhubspot\b", ["hubspot"]),
    (r"\bsalesforce\b", ["salesforce"]),
    (r"\bpipedrive\b", ["pipedrive"]),
    (r"\btrello\b", ["trello"]),
    (r"\basana\b", ["asana"]),
    (r"\bclickup\b", ["clickup"]),
    (r"\bmonday\.com\b", ["monday"]),
    (r"\btodoist\b", ["todoist"]),
    (r"\bairtable\b", ["airtable"]),
    (r"\bdropbox\b", ["dropbox"]),
    (r"\bone ?drive\b", ["one_drive"]),
    (r"\bzoom (meeting|call|recording)s?\b|\bon zoom\b", ["zoom"]),
    (r"\bcalendly\b", ["calendly"]),
    (r"\bspotify\b", ["spotify"]),
    (r"\byoutube\b", ["youtube"]),
    (r"\breddit\b", ["reddit"]),
    (r"\b(twitter|tweets?)\b", ["twitter"]),
    (r"\blinkedin\b", ["linkedin"]),
    (r"\bshopify\b", ["shopify"]),
    (r"\bstripe\b", ["stripe"]),
    (r"\bquickbooks\b", ["quickbooks"]),
    (r"\bxero\b", ["xero"]),
    (r"\bmailchimp\b", ["mailchimp"]),
    (r"\bzendesk\b", ["zendesk"]),
    (r"\bintercom\b", ["intercom"]),
    (r"\bfreshdesk\b", ["freshdesk"]),
    (r"\bsupabase\b", ["supabase"]),
    (r"\bvercel\b", ["vercel"]),
    (r"\bsentry\b", ["sentry"]),
    (r"\bwebflow\b", ["webflow"]),
    (r"\bwordpress\b", ["wordpress"]),
    (r"\btypeform\b", ["typeform"]),
    (r"\bdocusign\b", ["docusign"]),
    (r"\binstagram\b", ["instagram"]),
    (r"\bfacebook page\b|\bon facebook\b", ["facebook"]),
]]

# Catalog names that are also everyday words: never treat them as an app mention.
# Plain English words that are also app names in the catalog. On their own
# they never count as an app mention (the user can write @App for the app).
_PLAIN_WORDS = {"reply", "answer", "share", "start", "notes", "today", "focus", "clear", "track", "simple",
                "basic", "close", "front", "agent", "agents", "brain", "chart", "charts", "cards", "board",
                "boards", "table", "tables", "plans", "planner", "timer", "timers", "point", "space", "story",
                "stories", "stream", "flows", "folk", "loops", "pulse", "relay", "scale", "smart", "spark",
                "storm", "tally", "think", "trace", "tribe", "unify", "voice", "widget", "widgets", "write",
                "writer", "quizzes", "lists", "screen", "browse", "skill", "skills", "canvas", "studio",
                "design", "craft", "draft", "drafts", "ideas", "words", "check", "checklist", "survey",
                "schedule", "budget", "invoice", "report", "reports", "stack", "level", "metric", "metrics",
                "graph", "graphs", "timeline", "tracker", "progress", "habit", "habits", "study", "lesson"}

_COMMON_WORDS = {"notion", "linear", "monday", "stripe", "discord", "notes", "tasks", "slack", "teams", "forms",
                 "sheets", "drive", "docs", "calendar", "excel", "word", "pages", "files", "photos", "music",
                 "email", "gmail", "people", "contacts", "maps", "weather", "search", "browser", "github",
                 "spotify", "zoom", "outlook", "youtube"}

# Slug words that mean money moves.
_MONEY_WORDS = {"PURCHASE", "BUY", "PAY", "PAYMENT", "PAYMENTS", "PAYOUT", "PAYOUTS", "CHARGE", "CHARGES",
                "CHECKOUT", "SUBSCRIBE", "SUBSCRIPTION", "SUBSCRIPTIONS", "TRANSFER", "TRANSFERS", "REFUND",
                "INVOICE", "INVOICES", "BILL", "BILLING", "ORDER", "ORDERS", "TOPUP", "DONATE", "BID", "TIP",
                "PAYMENTINTENT", "BOOK", "BOOKING", "RESERVE", "RESERVATION", "UPGRADE"}
# Apps where every action spends credits.
_CREDIT_APPS = {"elevenlabs", "heygen", "openai", "replicate", "stabilityai", "runway", "runwayml", "synthesia",
                "d_id", "leonardo", "leonardoai", "midjourney", "twilio", "apify", "perplexityai", "anthropic",
                "firecrawl", "browserbase", "deepgram", "assemblyai", "fal", "falai", "ideogram", "suno",
                "textract", "clearbit", "hunter", "apollo", "peopledatalabs", "serpapi", "exa", "tavily"}
_AD_APPS = {"googleads", "google_ads", "facebook", "metaads", "meta_ads", "linkedin", "twitter", "tiktok",
            "reddit", "snapchat", "pinterest", "amazon_ads", "microsoft_ads", "bing_ads"}


class PluginError(RuntimeError):
    pass


def _now() -> float:
    return time.time()


def _clip(s, n: int) -> str:
    s = str(s or "")
    return s if len(s) <= n else s[: n - 1] + "…"


async def _broadcast(event: dict):
    """Tell the Plugins page (/ws/plugins) and the app shell (/ws/chat)."""
    try:
        from core import web_server
        await web_server.broadcast_plugins(event)
        await web_server.broadcast_chat({"type": "plugins", **event})
    except Exception as e:
        log.debug(f"[PLUGINS] broadcast failed: {e}")


class PluginManager:
    # Extra query on the sign-in callback, so a second identity (Canto's own
    # inbox, core/canto_inbox.py) can tell its sign-ins apart. The gateway only
    # allows the /api/plugins/callback path, so it has to be a query.
    callback_extra = ""

    def __init__(self):
        self.orchestrator = None
        self._dir = os.path.join(get_data_dir(), "plugins")
        os.makedirs(self._dir, exist_ok=True)
        self._state_path = os.path.join(self._dir, "state.json")
        self._state = self._load_state()
        self._catalog: list[dict] | None = None
        self._catalog_at = 0.0
        self._catalog_live = False
        self._conns: dict[str, dict] = {}
        self._conns_at = 0.0
        self._pending: dict[str, dict] = {}     # slug -> {account_id, started, task}
        self._waiters: dict[str, list[asyncio.Future]] = {}   # slug -> agent turns waiting on a sign-in
        self._client: httpx.AsyncClient | None = None

    # ── setup / identity ────────────────────────────────────────────────
    def attach(self, orchestrator):
        self.orchestrator = orchestrator

    @property
    def api_key(self) -> str:
        return (os.environ.get("COMPOSIO_API_KEY") or getattr(config, "COMPOSIO_API_KEY", "") or "").strip()

    @property
    def direct(self) -> bool:
        """Development mode: talk to Composio with a local key."""
        return bool(self.api_key)

    @property
    def gateway_url(self) -> str:
        return (os.environ.get("PLUGINS_GATEWAY_URL") or getattr(config, "PLUGINS_GATEWAY_URL", "") or "").rstrip("/")

    def ready(self) -> bool:
        return self.direct or bool(self.gateway_url)

    @property
    def _profile(self) -> str:
        try:
            from core.auth import auth_manager
            return auth_manager.current_user or "local"
        except Exception:
            return "local"

    async def _gateway_token(self, renew: bool = False) -> str:
        tok = self._state.get("gateway_token")
        if tok and not renew:
            return tok
        # Signed in → the gateway hands back this account's own token (the same
        # one every time); without a sign-in it only gives a few per network a day.
        headers = {}
        try:
            from core import cloud_account
            access = await asyncio.to_thread(cloud_account.access_token)
            if access:
                headers["Authorization"] = f"Bearer {access}"
        except Exception:
            pass
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.post(self.gateway_url + "/register", headers=headers)
            if r.status_code == 429:
                raise PluginError("CantoWork's plugin service has had too many new installs from your network "
                                  "today. Sign in to your CantoWork account, then try again.")
            r.raise_for_status()
            tok = r.json()["token"]
        except PluginError:
            raise
        except Exception as e:
            raise PluginError(f"Couldn't reach the CantoWork plugin service ({e.__class__.__name__}). "
                              "Check your internet connection.")
        self._state["gateway_token"] = tok
        self._save_state()
        return tok

    def _load_state(self) -> dict:
        try:
            with open(self._state_path, encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _save_state(self):
        try:
            tmp = self._state_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, indent=2)
            os.replace(tmp, self._state_path)
        except Exception as e:
            log.warning(f"[PLUGINS] state save failed: {e}")

    @property
    def user_id(self) -> str:
        """Stable per-install, per-CantoWork-account id. Composio keeps each
        user's connections separate under this id."""
        install = self._state.get("install_id")
        if not install:
            install = uuid.uuid4().hex[:12]
            self._state["install_id"] = install
            self._save_state()
        user = "local"
        try:
            from core.auth import auth_manager
            user = auth_manager.current_user or "local"
        except Exception:
            pass
        user = re.sub(r"[^a-zA-Z0-9_-]", "-", user.lower())[:40] or "local"
        return f"cantowork-{install}-{user}"

    # ── HTTP ────────────────────────────────────────────────────────────
    async def _req(self, method: str, path: str, *, params=None, body=None, timeout: float = 30.0):
        if not self.ready():
            raise PluginError("The plugin library isn't available in this build.")
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=timeout)
        for attempt in (0, 1):
            if self.direct:
                url, headers = API_BASE + path, {"x-api-key": self.api_key}
            else:
                tok = await self._gateway_token(renew=attempt == 1)
                url = self.gateway_url + path
                headers = {"Authorization": f"Bearer {tok}", "X-CW-Profile": self._profile}
            try:
                r = await self._client.request(method, url, params=params, json=body,
                                               headers=headers, timeout=timeout)
            except httpx.HTTPError as e:
                raise PluginError(f"Couldn't reach the plugin service ({e.__class__.__name__}). "
                                  "Check your internet connection.")
            if r.status_code == 401 and not self.direct and attempt == 0:
                continue     # token lost or rotated server-side — get a fresh one
            break
        if r.status_code >= 400:
            msg = ""
            try:
                err = r.json().get("error") or {}
                msg = err.get("message") or ""
            except Exception:
                msg = r.text[:200]
            if r.status_code == 401:
                raise PluginError("The plugin service rejected this request. Try again in a moment.")
            raise PluginError(msg or f"Plugin service error {r.status_code}.")
        if not r.content:
            return {}
        try:
            return r.json()
        except ValueError:
            return {}

    async def verify_key(self, key: str) -> bool:
        try:
            async with httpx.AsyncClient(base_url=API_BASE, timeout=20) as c:
                r = await c.get("/toolkits", params={"limit": 1}, headers={"x-api-key": key.strip()})
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def set_api_key(self, key: str) -> dict:
        key = (key or "").strip()
        if not key:
            raise PluginError("Paste a Composio API key.")
        if not await self.verify_key(key):
            raise PluginError("That key didn't work — Composio rejected it.")
        _persist_env("COMPOSIO_API_KEY", key)
        self._client = None
        self._catalog = None
        self._conns_at = 0
        return {"ok": True}

    # ── catalog ─────────────────────────────────────────────────────────
    def _cache_path(self) -> str:
        return os.path.join(self._dir, "catalog.json")

    @staticmethod
    def _norm(item: dict) -> dict:
        meta = item.get("meta") or {}
        cats = []
        for c in meta.get("categories") or []:
            name = c.get("name") if isinstance(c, dict) else str(c)
            if name:
                cats.append(name)
        managed = item.get("composio_managed_auth_schemes") or []
        schemes = item.get("auth_schemes") or []
        return {
            "slug": item.get("slug", ""),
            "name": item.get("name") or item.get("slug", ""),
            "description": (meta.get("description") or "").strip(),
            "logo": meta.get("logo") or LOGO_URL.format(slug=item.get("slug", "")),
            "categories": cats[:3],
            "tools": int(meta.get("tools_count") or 0),
            "auth": "none" if item.get("no_auth") else ("managed" if managed else
                                                         ("key" if any(s in schemes for s in ("API_KEY", "BEARER_TOKEN", "BASIC")) else
                                                          ("custom" if schemes else "none"))),
            "app_url": meta.get("app_url") or "",
        }

    def _builtin(self) -> list[dict]:
        return [{"slug": s, "name": n, "description": d, "logo": LOGO_URL.format(slug=s),
                 "categories": [c], "tools": 0, "auth": "managed", "app_url": ""}
                for s, n, c, d in _BUILTIN]

    async def catalog(self, force: bool = False) -> list[dict]:
        if self._catalog and not force and _now() - self._catalog_at < CATALOG_TTL:
            return self._catalog
        if not force and self._catalog is None:
            try:
                with open(self._cache_path(), encoding="utf-8") as f:
                    cached = json.load(f)
                if _now() - cached.get("at", 0) < CATALOG_TTL and cached.get("items"):
                    self._catalog, self._catalog_at, self._catalog_live = cached["items"], cached["at"], True
                    return self._catalog
            except Exception:
                pass
        if not self.ready():
            self._catalog_live = False
            return self._builtin()
        items: list[dict] = []
        cursor = None
        try:
            for _ in range(10):
                params = {"limit": 1000, "sort_by": "usage"}
                if cursor:
                    params["cursor"] = cursor
                data = await self._req("GET", "/toolkits", params=params, timeout=60)
                for it in data.get("items") or []:
                    if it.get("type", "native") != "native" or (it.get("deprecated") or {}).get("toolkitId") == "true":
                        continue
                    n = self._norm(it)
                    if n["slug"] and n["auth"] != "custom":
                        items.append(n)
                cursor = data.get("next_cursor")
                if not cursor:
                    break
        except PluginError as e:
            log.warning(f"[PLUGINS] catalog fetch failed: {e}")
            if self._catalog:
                return self._catalog
            return self._builtin()
        rank = {s: i for i, s in enumerate(FEATURED)}
        items.sort(key=lambda t: (rank.get(t["slug"], 10_000), -t["tools"]))
        self._catalog, self._catalog_at, self._catalog_live = items, _now(), True
        try:
            with open(self._cache_path(), "w", encoding="utf-8") as f:
                json.dump({"at": self._catalog_at, "items": items}, f)
        except Exception:
            pass
        return items

    async def find(self, slug: str) -> dict | None:
        for t in await self.catalog():
            if t["slug"] == slug:
                return t
        for t in self._builtin():
            if t["slug"] == slug:
                return t
        return None

    # ── connections ─────────────────────────────────────────────────────
    async def connections(self, force: bool = False) -> dict[str, dict]:
        """slug -> {id, status, since} for this user's ACTIVE accounts."""
        if not self.ready():
            return {}
        if not force and _now() - self._conns_at < 15:
            return self._conns
        out: dict[str, dict] = {}
        cursor = None
        for _ in range(5):
            params = [("user_ids", self.user_id), ("statuses", "ACTIVE"), ("limit", 200)]
            if cursor:
                params.append(("cursor", cursor))
            data = await self._req("GET", "/connected_accounts", params=params)
            for a in data.get("items") or []:
                slug = (a.get("toolkit") or {}).get("slug")
                if slug and a.get("status") == "ACTIVE" and not a.get("is_disabled"):
                    out.setdefault(slug, {"id": a.get("id"), "status": "ACTIVE",
                                          "since": a.get("created_at", "")})
            cursor = data.get("next_cursor")
            if not cursor:
                break
        self._conns, self._conns_at = out, _now()
        return out

    def connected_cached(self) -> list[str]:
        return sorted(self._conns.keys())

    async def overview(self) -> dict:
        try:
            conns = await self.connections()
            err = ""
        except PluginError as e:
            conns, err = {}, str(e)
        cat = await self.catalog()
        return {
            "ready": self.ready(),
            "live_catalog": self._catalog_live,
            "error": err,
            "featured": FEATURED,
            "connected": conns,
            "pending": {s: {"started": p["started"]} for s, p in self._pending.items()},
            "plugins": cat,
        }

    # ── permissions preview (shown before connecting) ──────────────────
    async def permissions(self, slug: str) -> dict:
        info = await self.find(slug) or {"slug": slug, "name": slug, "description": "",
                                          "logo": LOGO_URL.format(slug=slug)}
        out = {"slug": slug, "name": info["name"], "logo": info["logo"],
               "description": info.get("description", ""), "can_read": [], "can_do": [],
               "scopes": [], "tools": info.get("tools", 0), "auth": info.get("auth", "managed")}
        if not self.ready():
            return out
        try:
            data = await self._req("GET", "/tools", params={"toolkit_slug": slug, "important": "true", "limit": 60})
            tools = data.get("items") or []
            if len(tools) < 6:
                more = await self._req("GET", "/tools", params={"toolkit_slug": slug, "limit": 60})
                seen = {t.get("slug") for t in tools}
                tools += [t for t in more.get("items") or [] if t.get("slug") not in seen]
            for t in tools:
                label = _human_tool(t)
                if not label:
                    continue
                (out["can_do"] if _is_action(t) else out["can_read"]).append(label)
            out["can_read"] = _dedupe(out["can_read"])[:7]
            out["can_do"] = _dedupe(out["can_do"])[:7]
        except PluginError as e:
            log.info(f"[PLUGINS] tool preview for {slug} unavailable: {e}")
        try:
            tk = await self._req("GET", f"/toolkits/{slug}")
            out["tools"] = int((tk.get("meta") or {}).get("tools_count") or out["tools"])
            for m in tk.get("composio_managed_auth") or []:
                out["scopes"] += list(((m.get("scopes") or {}).get("available") or []))
            out["scopes"] = _dedupe([_human_scope(s) for s in out["scopes"]])[:8]
        except PluginError:
            pass
        return out

    # ── connect flow ────────────────────────────────────────────────────
    async def _auth_config_for(self, slug: str) -> str:
        cache = self._state.setdefault("auth_configs", {})
        if cache.get(slug):
            return cache[slug]
        data = await self._req("GET", "/auth_configs", params={"toolkit_slug": slug, "limit": 50})
        items = [a for a in data.get("items") or [] if a.get("status", "ENABLED") == "ENABLED"]
        items.sort(key=lambda a: not a.get("is_composio_managed"))
        if items:
            cache[slug] = items[0]["id"]
            self._save_state()
            return cache[slug]
        tk = await self._req("GET", f"/toolkits/{slug}")
        if tk.get("composio_managed_auth_schemes"):
            body = {"toolkit": {"slug": slug}, "auth_config": {"type": "use_composio_managed_auth"}}
        else:
            schemes = [d.get("mode") for d in tk.get("auth_config_details") or []]
            scheme = next((s for s in ("API_KEY", "BEARER_TOKEN", "BASIC") if s in [x.upper() for x in schemes if x]), None)
            if not scheme:
                raise PluginError(f"{tk.get('name', slug)} needs its own developer app registered before people "
                                  "can connect it, so it isn't available yet.")
            body = {"toolkit": {"slug": slug}, "auth_config": {"type": "use_custom_auth", "authScheme": scheme}}
        made = await self._req("POST", "/auth_configs", body=body)
        cid = (made.get("auth_config") or {}).get("id")
        if not cid:
            raise PluginError("Composio didn't return an auth config.")
        cache[slug] = cid
        self._save_state()
        return cid

    async def connect(self, slug: str, open_browser: bool = True) -> dict:
        slug = (slug or "").strip().lower()
        if not slug:
            raise PluginError("Which plugin?")
        conns = await self.connections(force=True)
        if slug in conns:
            return {"status": "connected", "slug": slug}
        callback = f"http://localhost:{CALLBACK_PORT}/api/plugins/callback?slug={slug}{self.callback_extra}"
        if not self.direct:
            # the gateway picks the auth config and pins the account to this install
            link = await self._req("POST", "/connected_accounts/link",
                                   body={"toolkit_slug": slug, "callback_url": callback})
        else:
            body = {"auth_config_id": await self._auth_config_for(slug), "user_id": self.user_id,
                    "callback_url": callback}
            try:
                link = await self._req("POST", "/connected_accounts/link", body=body)
            except PluginError as e:
                # a cached auth config may have been deleted on the dashboard
                if "404" in str(e) or "not found" in str(e).lower():
                    self._state.get("auth_configs", {}).pop(slug, None)
                    body["auth_config_id"] = await self._auth_config_for(slug)
                    link = await self._req("POST", "/connected_accounts/link", body=body)
                else:
                    raise
        url, account_id = link.get("redirect_url"), link.get("connected_account_id")
        if not url:
            raise PluginError("Composio didn't return a sign-in link.")
        old = self._pending.pop(slug, None)
        if old and old.get("task"):
            old["task"].cancel()
        self._pending[slug] = {"account_id": account_id, "started": _now()}
        self._pending[slug]["task"] = asyncio.create_task(self._watch(slug, account_id))
        if open_browser:
            await asyncio.to_thread(webbrowser.open, url)
        await _broadcast({"event": "pending", "slug": slug})
        return {"status": "pending", "slug": slug, "url": url}

    async def _watch(self, slug: str, account_id: str):
        """Poll the new account until the user finishes (or abandons) sign-in."""
        deadline = _now() + CONNECT_TIMEOUT
        try:
            while _now() < deadline:
                await asyncio.sleep(3)
                if slug not in self._pending:
                    return
                try:
                    acc = await self._req("GET", f"/connected_accounts/{account_id}")
                except PluginError:
                    continue
                st = acc.get("status")
                if st == "ACTIVE":
                    await self._finish(slug, True)
                    return
                if st in ("FAILED", "EXPIRED", "REVOKED"):
                    await self._finish(slug, False, acc.get("status_reason") or "Sign-in didn't complete.")
                    return
            await self._finish(slug, False, "Sign-in timed out — try connecting again.")
        except asyncio.CancelledError:
            pass

    async def handle_callback(self, slug: str, params: dict) -> tuple[bool, str]:
        """Composio redirected the browser back to us. Verify for real."""
        pend = self._pending.get(slug)
        account_id = params.get("connected_account_id") or (pend or {}).get("account_id")
        if not account_id:
            return False, "We couldn't match this sign-in to a request from CantoWork."
        status = ""
        for _ in range(5):        # the account can take a moment to turn ACTIVE
            try:
                acc = await self._req("GET", f"/connected_accounts/{account_id}")
                status = acc.get("status", "")
            except PluginError as e:
                return False, str(e)
            if status in ("ACTIVE", "FAILED", "EXPIRED", "REVOKED"):
                break
            await asyncio.sleep(1)
        ok = status == "ACTIVE"
        await self._finish(slug, ok, "" if ok else (params.get("error") or "Access wasn't granted."))
        return ok, "" if ok else "Access wasn't granted."

    async def _finish(self, slug: str, ok: bool, reason: str = ""):
        pend = self._pending.pop(slug, None)
        self._wake(slug, ok, reason)
        if pend is None and (not ok or slug in self._conns):
            return   # callback and poller both landed — report once
        if pend and pend.get("task") and pend["task"] is not asyncio.current_task():
            pend["task"].cancel()
        info = await self.find(slug) or {"name": slug}
        if ok:
            self._conns_at = 0
            try:
                await self.connections(force=True)
            except PluginError:
                self._conns[slug] = {"id": "", "status": "ACTIVE", "since": ""}
            self._resync_agent()
            log.info(f"[PLUGINS] {slug} connected")
            await _broadcast({"event": "connected", "slug": slug, "name": info["name"]})
            focus_app()
        else:
            await _broadcast({"event": "failed", "slug": slug, "name": info["name"], "reason": reason})

    async def cancel(self, slug: str):
        pend = self._pending.pop(slug, None)
        if pend and pend.get("task"):
            pend["task"].cancel()
        self._wake(slug, False, "Sign-in was cancelled.")
        await _broadcast({"event": "cancelled", "slug": slug})

    async def disconnect(self, slug: str) -> dict:
        data = await self._req("GET", "/connected_accounts",
                               params=[("user_ids", self.user_id), ("toolkit_slugs", slug), ("limit", 100)])
        n = 0
        for a in data.get("items") or []:
            try:
                await self._req("DELETE", f"/connected_accounts/{a['id']}")
                n += 1
            except PluginError as e:
                log.warning(f"[PLUGINS] delete {a.get('id')} failed: {e}")
        self._conns.pop(slug, None)
        self._conns_at = 0
        self._resync_agent()
        info = await self.find(slug) or {"name": slug}
        await _broadcast({"event": "disconnected", "slug": slug, "name": info["name"]})
        return {"removed": n}

    def _wake(self, slug: str, ok: bool, reason: str = ""):
        for fut in self._waiters.pop(slug, []):
            if not fut.done():
                fut.set_result((ok, reason))

    async def wait_connected(self, slug: str, timeout: float = CONNECT_TIMEOUT) -> tuple[bool, str]:
        """Block until `slug` is connected (browser sign-in finished), fails,
        or `timeout` passes. Used by the agent so it can carry on with the
        task the moment the user connects the app from the chat card."""
        fut = asyncio.get_running_loop().create_future()
        self._waiters.setdefault(slug, []).append(fut)
        deadline = _now() + timeout
        try:
            while _now() < deadline:
                try:
                    return await asyncio.wait_for(asyncio.shield(fut), timeout=8)
                except asyncio.TimeoutError:
                    pass
                # belt and braces: the account may have turned ACTIVE without
                # the callback or poller reaching us (e.g. connected elsewhere)
                if slug not in self._pending:
                    try:
                        if slug in await self.connections(force=True):
                            self._resync_agent()
                            return True, ""
                    except PluginError:
                        pass
            return False, "Timed out waiting for the sign-in."
        finally:
            lst = self._waiters.get(slug) or []
            if fut in lst:
                lst.remove(fut)

    def _resync_agent(self):
        """Refresh the brain's tool list so the agent knows what's connected."""
        orch = self.orchestrator
        if orch and hasattr(orch, "_sync_brain_tools"):
            try:
                orch._sync_brain_tools()
            except Exception as e:
                log.debug(f"[PLUGINS] tool resync failed: {e}")

    # ── names and logos (sync: used to label steps in the chat) ─────────
    def app_meta(self, slug: str) -> dict:
        slug = (slug or "").strip().lower()
        for src in (self._catalog or [], self._builtin()):
            for t in src:
                if t["slug"] == slug:
                    return {"slug": slug, "name": t["name"], "logo": t["logo"]}
        name = slug.replace("_", " ").title() if slug else "App"
        return {"slug": slug, "name": name, "logo": LOGO_URL.format(slug=slug)}

    def app_for_tool(self, tool: str) -> str:
        """GOOGLECALENDAR_LIST_EVENTS -> googlecalendar (longest matching slug)."""
        t = (tool or "").lower()
        best = ""
        for slug in list(self._conns) + [x[0] for x in _BUILTIN] + [c["slug"] for c in (self._catalog or [])]:
            if (t == slug or t.startswith(slug + "_")) and len(slug) > len(best):
                best = slug
        return best or t.split("_", 1)[0]

    # ── which app does a request need? ──────────────────────────────────
    def detect_apps(self, text: str) -> list[list[str]]:
        """Groups of interchangeable apps the message is about, e.g.
        "summarize my inbox" -> [["gmail", "outlook"]]."""
        low = f" {(text or '').lower()} "
        groups: list[list[str]] = []
        # explicit @mentions from the prompt box ("check my @Gmail") come first
        tokens = {m.lower() for m in re.findall(r"(?:^|[\s(])@([A-Za-z][\w.-]*)", text or "")}
        if tokens:
            for t in (self._catalog or self._builtin()):
                keys = {t["slug"].lower(), re.sub(r"[^\w]", "", (t.get("name") or "")).lower()}
                if keys & tokens and [t["slug"]] not in groups:
                    groups.append([t["slug"]])
        mentioned = {g[0] for g in groups}
        for rx, slugs in _INTENTS:
            if rx.search(low) and slugs not in groups and not mentioned & set(slugs):
                groups.append(slugs)
        # any other catalog app named after "my / in / on / from / to / with / using / via"
        # The catalog has ~1,600 apps, many named after ordinary words
        # ("Reply", "Folk", "Pulse"), so "use the interactive UI to reply"
        # used to read as the Reply.io app and the agent asked the user to
        # connect it. A one-word app name only counts when it is written as a
        # name (capitalised: "in Reply") and isn't a plain English word.
        named = {x for g in groups for x in g}
        prep = r"\b(?:my|in|on|from|to|with|using|via|into|through)\s+"
        for t in (self._catalog or self._builtin()):
            raw = (t.get("name") or "").strip()
            nm = raw.lower()
            if len(nm) < 5 or nm in _COMMON_WORDS or nm in _PLAIN_WORDS or t["slug"] in named:
                continue
            if " " in nm or any(ch.isdigit() for ch in nm):
                hit = re.search(rf"{prep}{re.escape(nm)}\b", low)
            else:
                cap = re.escape(raw[:1].upper() + raw[1:])
                hit = re.search(rf"(?i:{prep}){cap}\b", text or "")
            if hit:
                groups.append([t["slug"]])
                named.add(t["slug"])
            if len(groups) >= 4:
                break
        return groups

    @staticmethod
    def soft_request(text: str) -> bool:
        """A question about what the agent can do, or work on a public link,
        rather than a request to act inside the user's own account."""
        low = (text or "").lower().strip()
        if re.match(r"^(can|could|would|will|do|does|are|is)\s+(you|it|cantowork|canto)\b.*\?\s*$", low, re.S) \
                or re.search(r"\b(are you able|is it possible|do you support|how (do|would|can) (i|you))\b", low):
            return True
        if re.search(r"https?://(www\.)?(github\.com|gitlab\.com|raw\.githubusercontent\.com)/", low) \
                and not re.search(r"\b(my|our)\s+(repo|repos|repositor\w*|issues?|pull|prs?|account)\b", low):
            return True
        return False

    async def hint_for(self, text: str) -> str:
        """A short note for the agent: which connected app to use for this
        request, or which one to ask the user to connect."""
        if not self.ready():
            return ""
        groups = self.detect_apps(text)
        if not groups:
            return ""
        try:
            conns = await self.connections()
        except PluginError:
            return ""
        use, missing = [], []
        for g in groups:
            hit = next((x for x in g if x in conns), None)
            if hit:
                if hit not in use:
                    use.append(hit)
            else:
                missing.append(g)
        lines = []
        if self.soft_request(text):
            # "Can you install a GitHub skill from a URL?" asks about ability,
            # and a public link needs no account: answer first, connect later.
            apps = ", ".join(self.app_meta(g[0])["name"] for g in groups)
            state = "connected" if use else "not connected"
            return (f"[CantoWork plugins: {apps} {'is' if len(groups) == 1 else 'are'} {state}. This message asks "
                    "what you can do, or is about a public link: answer it directly (read public pages and repos "
                    "with default_web_search, no account needed). Only use or connect the plugin if the user then "
                    "asks you to act inside their own account.]")
        if use:
            names = ", ".join(f"{self.app_meta(x)['name']} (app='{x}')" for x in use)
            lines.append(f"Connected and ready: {names}. Do this with use_plugin right away "
                         "(search for the tools you need, then execute or batch them). Don't say you lack access, "
                         "and don't use the browser or computer control for these apps.")
        for g in missing:
            first = g[0]
            alt = f" (or {', '.join(repr(x) for x in g[1:])} if that's what the user uses)" if len(g) > 1 else ""
            lines.append(f"Probably needed but NOT connected: {self.app_meta(first)['name']}. If the user wants you "
                         "to read or act inside that app (and your own built-in tools can't do it), call "
                         f"use_plugin with action='connect', app='{first}'{alt} and a one-sentence `reason`. The user "
                         "sees a Connect card in the chat; the call returns once they've connected (then carry on with "
                         "the task) or dismissed it (then explain what you can do without it).")
        return "[CantoWork plugins: " + " ".join(lines) + "]"

    # ── does this action spend money or credits? ────────────────────────
    def cost_risk(self, tool: str, app: str = "") -> str:
        slug = (tool or "").upper()
        app = (app or self.app_for_tool(tool)).lower()
        words = {w for w in slug.split("_") if w}
        reads = {"GET", "LIST", "SEARCH", "FETCH", "RETRIEVE", "FIND", "READ", "QUERY", "CHECK", "COUNT", "PREVIEW",
                 "ESTIMATE", "CALCULATE", "DESCRIBE", "VIEW"}
        rest = slug[len(app) + 1:] if app and slug.startswith(app.upper() + "_") else slug.split("_", 1)[-1]
        first = (rest.split("_") or [""])[0]
        if first in reads:
            return ""
        if words & _MONEY_WORDS:
            return "This action can charge money or create a payment."
        if app in _CREDIT_APPS:
            return f"{self.app_meta(app)['name']} actions use paid credits on your account."
        if app in _AD_APPS and words & {"CAMPAIGN", "AD", "ADS", "BUDGET", "BOOST", "PROMOTE"}:
            return "This can start paid advertising."
        return ""

    # ── agent-facing ────────────────────────────────────────────────────
    async def app_tools(self, app: str) -> list[dict]:
        """Every tool an app offers, cached. Composio's own `query` filter is
        a literal keyword match ("fetch unread emails from a sender" finds
        nothing in Gmail), so we pull the full list and rank it ourselves."""
        cache = self.__dict__.setdefault("_tool_cache", {})
        hit = cache.get(app)
        if hit and _now() - hit[0] < TOOLS_TTL:
            return hit[1]
        items, cursor = [], None
        for _ in range(8):                      # GitHub alone has ~900 tools
            params = {"toolkit_slug": app, "limit": 500}
            if cursor:
                params["cursor"] = cursor
            data = await self._req("GET", "/tools", params=params)
            items += data.get("items") or []
            cursor = data.get("next_cursor")
            if not cursor:
                break
        items = [t for t in items if not (t.get("is_deprecated") or t.get("deprecated") is True)]
        cache[app] = (_now(), items)
        return items

    async def search_tools(self, query: str, apps: list[str] | None = None, limit: int = 8) -> list[dict]:
        conns = await self.connections()
        targets = [a for a in (apps or conns.keys()) if a in conns]
        if not targets:
            return []

        async def one(app):
            try:
                return await self.app_tools(app)
            except PluginError:
                return []
        results = await asyncio.gather(*(one(a) for a in targets[:12]))
        per_app = limit if len(targets) == 1 else max(4, limit // 2)
        out = []
        for items in results:
            for t in _rank_tools(items, query)[:per_app]:
                out.append({
                    "tool": t.get("slug"),
                    "app": (t.get("toolkit") or {}).get("slug"),
                    "description": _clip(t.get("description") or t.get("name"), 600),
                    "parameters": _compact_schema(t.get("input_parameters") or {}),
                })
        return out

    async def upload_to_drive(self, path: str, name: str, mime: str) -> dict:
        """Copy a local file into the user's Google Drive (My Drive root).

        Composio tools take files as an S3 key: ask for a presigned upload
        URL, PUT the bytes there, then run the Drive upload tool with it."""
        if "googledrive" not in await self.connections(force=True):
            return {"status": "needs_connect"}
        with open(path, "rb") as f:
            data = f.read()
        tool = "GOOGLEDRIVE_UPLOAD_FILE" if len(data) <= 5 * 1024 * 1024 else "GOOGLEDRIVE_RESUMABLE_UPLOAD"
        req = await self._req("POST", "/files/upload/request", body={
            "toolkit_slug": "googledrive", "tool_slug": tool, "filename": name,
            "mimetype": mime, "md5": hashlib.md5(data).hexdigest()})
        put_url = req.get("new_presigned_url") or req.get("newPresignedUrl") or req.get("presigned_url")
        key = req.get("key") or req.get("s3key")
        if not key:
            raise PluginError("The plugin service didn't return an upload slot.")
        if put_url:     # already uploaded when Composio has the same md5
            async with httpx.AsyncClient(timeout=180) as c:
                r = await c.put(put_url, content=data, headers={"Content-Type": mime})
            if r.status_code >= 400:
                raise PluginError(f"Upload to Google Drive failed ({r.status_code}).")
        uploadable = {"name": name, "mimetype": mime, "s3key": key}
        args = ({"file_to_upload": uploadable} if tool == "GOOGLEDRIVE_UPLOAD_FILE"
                else {"file_to_upload": uploadable, "metadata": {"name": name}})
        res = await self.execute(tool, args)
        if not res["successful"]:
            raise PluginError(str(res.get("error") or "Google Drive didn't accept the file."))
        d = res.get("data") or {}
        d = d.get("response_data") or d.get("file") or d
        fid = d.get("id") or ""
        link = d.get("webViewLink") or (f"https://drive.google.com/file/d/{fid}/view" if fid else "https://drive.google.com/drive/my-drive")
        return {"status": "uploaded", "id": fid, "link": link}

    async def execute(self, tool: str, arguments: dict | None) -> dict:
        data = await self._req("POST", f"/tools/execute/{tool}",
                               body={"user_id": self.user_id, "arguments": arguments or {}}, timeout=120)
        return {"successful": bool(data.get("successful")), "error": data.get("error"),
                "data": data.get("data")}


# ─────────────────────────────────────────────────────────────────────────────
def _dedupe(xs: list[str]) -> list[str]:
    seen, out = set(), []
    for x in xs:
        k = x.lower()
        if x and k not in seen:
            seen.add(k)
            out.append(x)
    return out


# Words that mean the same thing in tool names, so "unread emails from X"
# finds GMAIL_FETCH_EMAILS and "my meetings today" finds *_LIST_EVENTS.
_SYNONYMS = [
    {"email", "emails", "mail", "mails", "message", "messages", "inbox", "gmail", "unread", "thread", "threads"},
    {"fetch", "get", "list", "read", "show", "see", "check", "find", "search", "retrieve", "look", "any", "query"},
    {"send", "write", "compose", "email_send"},
    {"reply", "respond", "answer"},
    {"draft", "drafts"},
    {"event", "events", "meeting", "meetings", "calendar", "schedule", "appointment"},
    {"file", "files", "document", "documents", "doc", "docs", "folder", "folders"},
    {"create", "make", "new", "add", "start"},
    {"update", "edit", "change", "modify", "rename"},
    {"delete", "remove", "trash"},
    {"issue", "issues", "ticket", "tickets", "bug", "bugs"},
    {"pull", "pr", "prs", "merge"},
    {"repo", "repos", "repository", "repositories"},
    {"contact", "contacts", "people", "person"},
    {"task", "tasks", "todo", "todos"},
    {"row", "rows", "sheet", "spreadsheet", "cell", "cells"},
    {"channel", "channels", "chat", "chats", "conversation", "conversations"},
]
_STOP = {"a", "an", "the", "my", "me", "i", "to", "of", "for", "in", "on", "with", "and", "or", "from", "by",
         "is", "are", "do", "does", "have", "has", "can", "you", "u", "please", "all", "some", "that", "this",
         "it", "today", "yesterday", "recent", "latest", "new"}


def _words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w]


def _rank_tools(items: list[dict], query: str) -> list[dict]:
    """Order an app's tools by how well they fit a plain-English request.
    Composio's important (most used) tools win ties and fill an empty query."""
    q = [w for w in _words(query) if w not in _STOP]
    groups = []
    for w in q:
        syn = {w} | next((g for g in _SYNONYMS if w in g), set())
        groups.append({x for x in syn} | {x.rstrip("s") for x in syn})
    read_ask = any(w in _SYNONYMS[1] for w in q)

    def score(t: dict) -> float:
        tags = set(t.get("tags") or [])
        s = 3.0 if "important" in tags else 0.0
        if read_ask and "readOnlyHint" in tags:
            s += 1.0
        parts = _words(str(t.get("slug") or "").replace("_", " "))
        tk = _words(str((t.get("toolkit") or {}).get("slug") or "").replace("_", " "))
        verb = parts[len(tk)] if len(parts) > len(tk) else ""
        if verb and any(verb in g for g in groups):
            s += 2                              # the tool's own verb is the ask
        slug = set(parts) | {w.rstrip("s") for w in parts}
        name = set(_words(t.get("name") or ""))
        desc = set(_words((t.get("description") or "")[:400]))
        for g in groups:
            if g & slug:
                s += 4
            elif g & name:
                s += 3
            elif g & desc:
                s += 1
        return s
    return sorted(items, key=score, reverse=True)


def _human_tool(t: dict) -> str:
    name = (t.get("name") or "").strip()
    if not name:
        slug = t.get("slug", "")
        tk = ((t.get("toolkit") or {}).get("slug") or "").upper()
        name = slug[len(tk) + 1:] if tk and slug.startswith(tk + "_") else slug
        name = name.replace("_", " ").lower()
    name = re.sub(r"\s+", " ", name)
    return name[:1].upper() + name[1:] if name else ""


def _human_scope(s: str) -> str:
    s = str(s or "")
    s = re.sub(r"^https?://(www\.)?googleapis\.com/auth/", "", s)
    s = s.replace("https://", "").replace("_", " ").replace(".", " ").replace(":", " · ")
    return s.strip()


def _compact_schema(schema: dict) -> dict:
    props = schema.get("properties") or {}
    req = set(schema.get("required") or [])
    out = {}
    for k, v in list(props.items())[:20]:
        if not isinstance(v, dict):
            continue
        out[k] = {"type": v.get("type", "any"), "required": k in req,
                  "description": _clip(v.get("description", ""), 140)}
        if v.get("enum"):
            out[k]["enum"] = v["enum"][:12]
    return out


def _persist_env(var: str, value: str):
    """Secrets go into the encrypted Wallet; anything else into .env. Both reach the live process."""
    from core import wallet
    if wallet.is_secret_env(var):
        try:
            wallet.put(var, value, kind="app")
            return
        except wallet.WalletError as e:
            log.warning("Wallet refused %s: %s", var, e)
    try:
        env_path = config._get_env_path()
        lines = []
        if os.path.exists(env_path):
            with open(env_path, encoding="utf-8") as f:
                lines = f.readlines()
        found = False
        for i, line in enumerate(lines):
            if line.startswith(f"{var}="):
                lines[i] = f"{var}={value}\n"
                found = True
        if not found:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += "\n"
            lines.append(f"{var}={value}\n")
        with open(env_path, "w", encoding="utf-8") as f:
            f.writelines(lines)
    except Exception as e:
        log.warning(f"[PLUGINS] couldn't save {var} to .env: {e}")
    os.environ[var] = value
    setattr(config, var, value)


def focus_app():
    """Bring the CantoWork desktop window to the front after the browser
    sign-in, so the user lands back on the Plugins page."""
    try:
        from utils.window_focus import focus_window
        focus_window("CantoWork")
    except Exception as e:
        log.debug(f"[PLUGINS] focus failed: {e}")


plugin_manager = PluginManager()
