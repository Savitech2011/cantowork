"""Talk to the website's Shopify gateway (website/api/shopify.js).

Same identity as the plugin and event gateways: the install token from
core/plugins.py plus the CantoWork profile. The gateway holds the store's
Admin API token; this side only names operations (core/shopify/queries.py).
"""
from __future__ import annotations

import asyncio
import re
import webbrowser

import httpx

from utils.logger import get_logger

log = get_logger(__name__)

SHOP_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}\.myshopify\.com$")


class ShopifyError(Exception):
    def __init__(self, message: str, reconnect: bool = False):
        super().__init__(message)
        self.reconnect = reconnect


def clean_shop(value: str) -> str:
    """'My-Store', 'https://my-store.myshopify.com/admin' → 'my-store.myshopify.com' ('' if not a store address)."""
    s = str(value or "").strip().lower()
    s = re.sub(r"^https?://", "", s).split("/", 1)[0]
    if s and "." not in s:
        s += ".myshopify.com"
    return s if SHOP_RE.match(s) else ""


def _base() -> str:
    from core.plugins import plugin_manager
    import config
    gw = plugin_manager.gateway_url or config.PLUGINS_GATEWAY_URL
    return gw.rsplit("/api/", 1)[0] + "/api/shopify"


async def _call(method: str, path: str, *, body: dict | None = None, timeout: float = 30) -> dict:
    from core.plugins import plugin_manager, PluginError
    try:
        for attempt in range(4):
            tok = await plugin_manager._gateway_token(renew=attempt == 1)
            headers = {"Authorization": f"Bearer {tok}", "X-CW-Profile": plugin_manager._profile}
            async with httpx.AsyncClient(timeout=timeout) as c:
                r = await c.request(method, f"{_base()}/{path}", headers=headers, json=body)
            data = r.json() if r.content else {}
            if r.status_code == 401 and not (data or {}).get("reconnect") and attempt == 0:
                continue                      # our install token, not the store's: renew it once
            if r.status_code == 429 and (data or {}).get("retry") and attempt < 3:
                await asyncio.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise ShopifyError(str((data or {}).get("error") or f"The Shopify service said {r.status_code}."),
                                   reconnect=bool((data or {}).get("reconnect")))
            return data or {}
        raise ShopifyError("Shopify is busy. Try again in a minute.")
    except PluginError as e:
        raise ShopifyError(str(e))
    except httpx.HTTPError as e:
        raise ShopifyError(f"Couldn't reach CantoWork's Shopify service ({e.__class__.__name__}).")


async def start(shop: str, open_browser: bool = True) -> dict:
    """Get Shopify's approval page for the store (and open it). → {url, shop}"""
    s = clean_shop(shop)
    if not s:
        raise ShopifyError("That isn't a Shopify store address. It looks like your-store.myshopify.com "
                           "(Shopify admin › Settings › Domains shows it).")
    res = await _call("POST", "start", body={"shop": s})
    url = str(res.get("url") or "")
    if not url.startswith(f"https://{s}/admin/oauth/authorize"):
        raise ShopifyError("The Shopify service sent back an unexpected link, so CantoWork didn't open it.")
    if open_browser:
        await asyncio.to_thread(webbrowser.open, url)
    return {"url": url, "shop": s}


async def stores() -> list[dict]:
    """Stores this install has connected: [{shop, scopes, installed_at}]."""
    res = await _call("GET", "status")
    return [r for r in (res.get("stores") or []) if isinstance(r, dict) and r.get("shop")]


async def connected(shop: str) -> bool:
    s = clean_shop(shop)
    return bool(s) and any(r["shop"] == s for r in await stores())


async def op(shop: str, name: str, variables: dict | None = None) -> dict:
    """Run one named operation. Returns the GraphQL `data`; raises on errors."""
    from . import queries
    if name not in queries.ALL:
        raise ShopifyError(f"Unknown Shopify operation {name}.")
    res = await _call("POST", "graphql", body={"shop": clean_shop(shop), "op": name, "variables": variables or {}},
                      timeout=45)
    errs = res.get("errors") or []
    if errs and not res.get("data"):
        raise ShopifyError("Shopify: " + "; ".join(str(e.get("message") or "") for e in errs)[:400])
    if errs:
        log.warning("Shopify %s partial errors: %s", name, errs)
    return res.get("data") or {}


async def disconnect(shop: str) -> dict:
    return await _call("POST", "disconnect", body={"shop": clean_shop(shop)})


async def events(shop: str) -> dict:
    """Make sure the store sends its events (orders, refunds, stock, product
    changes) to this install's event hook. → {hook_id, topics, refused}"""
    return await _call("POST", "events", body={"shop": clean_shop(shop)})
