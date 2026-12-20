"""
CantoWork Agent — Stock Media Utility
==================================
Unified royalty-free stock media service searching ALL configured providers AT
ONCE and picking the best matches (never falls back to browser scraping):

  - Videos : Pexels + Pixabay
  - Images : Pexels + Pixabay + Unsplash
  - Audio  : Jamendo (music / soundtracks — the stock keys don't cover audio)

Importable API (used by the video pipelines):
    from utils.stock_media import stock_media
    files = await stock_media.search_and_download("firefighter smoke", "video", 3, "media")

CLI (used by bash-driven agents such as CantoWork Edit):
    python utils/stock_media.py video "firefighter entering smoke filled room" --count 3 --dest media
    python utils/stock_media.py image "neon city night" --count 2 --dest .
    python utils/stock_media.py audio "epic cinematic" --count 1 --dest media
"""

import argparse
import asyncio
import os
import sys

# Make the project root importable when run as a plain script (e.g. from a shell tool)
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import httpx
import config
from utils.logger import get_logger

log = get_logger(__name__)

PEXELS_API = "https://api.pexels.com"
PIXABAY_API = "https://pixabay.com/api"
UNSPLASH_API = "https://api.unsplash.com"
JAMENDO_API = "https://api.jamendo.com/v3.0"
UA = "CantoWork-Agent/1.0"
MIN_BYTES = {"image": 5_000, "video": 100_000, "audio": 20_000}
EXT = {"image": ".jpg", "video": ".mp4", "audio": ".mp3"}


class StockMediaService:
    """Searches every configured provider in parallel and merges the best matches."""

    # ─────────────────────────────────────────────────────── public API

    async def search_videos(self, query: str, count: int = 5) -> list:
        """Merged [{url, width, height, provider, page}] from ALL video services."""
        coros = []
        if config.PEXELS_API_KEY:
            coros.append(self._pexels_videos(query, count))
        if config.PIXABAY_API_KEY:
            coros.append(self._pixabay_videos(query, count))
        if not coros:
            raise RuntimeError("Set PEXELS_API_KEY and/or PIXABAY_API_KEY in .env (both free).")
        ok, errors = await self._gather(coros)
        if not ok:
            raise RuntimeError("All video services failed/empty: " + "; ".join(errors))
        return self._interleave(ok, cap=max(count * 2, 8))

    async def search_images(self, query: str, count: int = 5) -> list:
        """Merged [{url, width, height, provider, page}] from ALL image services."""
        coros = []
        if config.PEXELS_API_KEY:
            coros.append(self._pexels_images(query, count))
        if config.PIXABAY_API_KEY:
            coros.append(self._pixabay_images(query, count))
        if config.UNSPLASH_ACCESS_KEY:
            coros.append(self._unsplash_images(query, count))
        if not coros:
            raise RuntimeError("Set PEXELS_API_KEY / PIXABAY_API_KEY / UNSPLASH_ACCESS_KEY in .env (all free).")
        ok, errors = await self._gather(coros)
        if not ok:
            raise RuntimeError("All image services failed/empty: " + "; ".join(errors))
        return self._interleave(ok, cap=max(count * 2, 8))

    async def search_audio(self, query: str, count: int = 5) -> list:
        """Royalty-free music/soundtrack URLs via Jamendo (never via the browser)."""
        if not config.JAMENDO_CLIENT_ID:
            raise RuntimeError(
                "Audio needs JAMENDO_CLIENT_ID in .env (free at devportal.jamendo.com). "
                "The Pexels/Pixabay/Unsplash keys cover images and video only.")
        try:
            results = await self._jamendo_audio(query, count)
        except Exception as e:
            raise RuntimeError(f"Jamendo audio search failed: {e}")
        if not results:
            raise RuntimeError("Jamendo returned no audio for that query.")
        return results

    async def search_and_download(self, query: str, media_type: str = "video",
                                  count: int = 3, dest_dir: str = "media") -> list:
        """Search ALL services + download best matches. Returns absolute saved paths."""
        media_type = media_type.lower()
        if media_type not in ("video", "image", "audio"):
            raise ValueError("media_type must be 'video', 'image' or 'audio'")
        if media_type == "video":
            candidates = await self.search_videos(query, count)
        elif media_type == "image":
            candidates = await self.search_images(query, count)
        else:
            candidates = await self.search_audio(query, count)
        os.makedirs(dest_dir, exist_ok=True)
        saved = []
        for item in candidates:
            if len(saved) >= count:
                break
            try:
                path = await self._download(item, media_type, dest_dir, len(saved))
                if path:
                    saved.append(path)
            except Exception as e:
                log.warning(f"Stock download failed ({item.get('provider')}): {e}")
        return saved

    # ─────────────────────────────────────────────────────── merge helpers

    async def _gather(self, coros: list):
        """Run all provider calls in parallel; keep successes, log failures."""
        results = await asyncio.gather(*coros, return_exceptions=True)
        ok, errors = [], []
        for r in results:
            if isinstance(r, Exception):
                errors.append(str(r))
                log.warning(f"Stock provider failed: {r}")
            elif r:
                ok.append(r)
            else:
                errors.append("a service returned no results")
        return ok, errors

    @staticmethod
    def _interleave(lists: list, cap: int) -> list:
        """Round-robin merge so the best hit from EVERY service gets a chance."""
        merged, seen = [], set()
        longest = max((len(l) for l in lists), default=0)
        for i in range(longest):
            for l in lists:
                if i < len(l):
                    url = l[i]["url"]
                    if url not in seen:
                        seen.add(url)
                        merged.append(l[i])
                        if len(merged) >= cap:
                            return merged
        return merged

    # ─────────────────────────────────────────────────────── Pexels

    async def _pexels_videos(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{PEXELS_API}/videos/search",
                params={"query": query, "per_page": count},
                headers={"Authorization": config.PEXELS_API_KEY, "User-Agent": UA})
            resp.raise_for_status()
            out = []
            for v in resp.json().get("videos", []):
                files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4"]
                if not files:
                    continue
                # Prefer the largest HD-or-smaller mp4 (fast to render, good quality)
                hd = [f for f in files if (f.get("width") or 0) <= 1920]
                pick = max(hd or files, key=lambda f: f.get("height") or 0)
                if pick.get("link"):
                    out.append({"url": pick["link"], "width": pick.get("width"),
                                "height": pick.get("height"), "provider": "pexels",
                                "page": v.get("url", "")})
            return out

    async def _pexels_images(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{PEXELS_API}/v1/search",
                params={"query": query, "per_page": count},
                headers={"Authorization": config.PEXELS_API_KEY, "User-Agent": UA})
            resp.raise_for_status()
            out = []
            for p in resp.json().get("photos", []):
                src = p.get("src", {})
                url = src.get("large2x") or src.get("original")
                if url:
                    out.append({"url": url, "width": p.get("width"),
                                "height": p.get("height"), "provider": "pexels",
                                "page": p.get("url", "")})
            return out

    # ─────────────────────────────────────────────────────── Pixabay

    async def _pixabay_videos(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{PIXABAY_API}/videos/",
                params={"key": config.PIXABAY_API_KEY, "q": query, "per_page": count})
            resp.raise_for_status()
            out = []
            for h in resp.json().get("hits", []):
                variants = h.get("videos", {})
                # medium (~1280x720) keeps downloads fast; scale up/down as needed
                pick = variants.get("medium") or variants.get("large") or \
                       variants.get("small") or variants.get("tiny")
                if pick and pick.get("url"):
                    out.append({"url": pick["url"], "width": pick.get("width"),
                                "height": pick.get("height"), "provider": "pixabay",
                                "page": h.get("pageUrl", "")})
            return out

    async def _pixabay_images(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{PIXABAY_API}/",
                params={"key": config.PIXABAY_API_KEY, "q": query,
                        "image_type": "photo", "per_page": count})
            resp.raise_for_status()
            out = []
            for h in resp.json().get("hits", []):
                url = h.get("largeImageURL") or h.get("webformatURL")
                if url:
                    out.append({"url": url, "width": h.get("imageWidth"),
                                "height": h.get("imageHeight"), "provider": "pixabay",
                                "page": h.get("pageUrl", "")})
            return out

    # ─────────────────────────────────────────────────────── Unsplash

    async def _unsplash_images(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{UNSPLASH_API}/search/photos",
                params={"query": query, "per_page": count},
                headers={"Authorization": f"Client-ID {config.UNSPLASH_ACCESS_KEY}",
                         "Accept-Version": "v1", "User-Agent": UA})
            resp.raise_for_status()
            out = []
            for p in resp.json().get("results", []):
                urls = p.get("urls") or {}
                url = urls.get("regular") or urls.get("raw")
                if url:
                    out.append({"url": url, "width": p.get("width"),
                                "height": p.get("height"), "provider": "unsplash",
                                "page": p.get("links", {}).get("html", "")})
            return out

    # ─────────────────────────────────────────────────────── Jamendo (audio)

    async def _jamendo_audio(self, query: str, count: int) -> list:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.get(
                f"{JAMENDO_API}/tracks/",
                params={
                    "client_id": config.JAMENDO_CLIENT_ID,
                    "format": "json",
                    "limit": count,
                    "search": query,
                    "audioformat": "mp32",   # VBR good quality direct MP3 URL
                })
            resp.raise_for_status()
            data = resp.json()
            out = []
            for t in data.get("results", []):
                url = t.get("audio") or t.get("audiodownload")
                if url:
                    out.append({"url": url, "width": None, "height": None,
                                "provider": "jamendo",
                                "page": t.get("shorturl") or "",
                                "title": f"{t.get('name')} - {t.get('artist_name')}"})
            return out

    # ─────────────────────────────────────────────────────── download

    async def _download(self, item: dict, media_type: str, dest_dir: str, index: int) -> str:
        url = item["url"]
        name = f"stock_{media_type}_{index + 1}_{item['provider']}{EXT[media_type]}"
        target = os.path.join(dest_dir, name)
        async with httpx.AsyncClient(follow_redirects=True, timeout=60.0) as client:
            async with client.stream("GET", url, headers={"User-Agent": UA}) as resp:
                resp.raise_for_status()
                with open(target, "wb") as f:
                    async for chunk in resp.aiter_bytes(65536):
                        f.write(chunk)
        if os.path.getsize(target) < MIN_BYTES[media_type]:
            os.remove(target)
            return ""
        log.info(f"Stock {media_type} saved: {target} ({os.path.getsize(target) / 1024 / 1024:.1f} MB)")
        return os.path.abspath(target)


stock_media = StockMediaService()


def main():
    p = argparse.ArgumentParser(
        description="CantoWork stock media downloader — searches all configured services "
                    "(Pexels, Pixabay, Unsplash, Jamendo) and downloads the best matches.")
    p.add_argument("media_type", choices=["video", "image", "audio"])
    p.add_argument("query")
    p.add_argument("--count", type=int, default=3)
    p.add_argument("--dest", default="media")
    args = p.parse_args()
    try:
        files = asyncio.run(stock_media.search_and_download(
            args.query, args.media_type, args.count, os.path.abspath(args.dest)))
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    if not files:
        print("ERROR: No usable stock media found for that query.", file=sys.stderr)
        sys.exit(1)
    for f in files:
        print(f)


if __name__ == "__main__":
    main()
