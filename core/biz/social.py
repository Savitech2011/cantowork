"""Social: the rules each network has, good default posting times, and the
"post it yourself" path for networks that aren't connected (or that limit
what apps can post).

  check(network, caption, media)   problems that would make the post fail or look broken
  best_slots(network, n)           the next n good times to post (general guidance,
                                   not this account's data — said so in the UI)
  compose_url(network, caption)    where the owner can paste the post themselves
"""
from __future__ import annotations

import datetime as dt
import urllib.parse

NETWORKS = ("instagram", "facebook", "linkedin", "twitter", "tiktok", "youtube")
LIMIT = {"instagram": 2200, "facebook": 5000, "linkedin": 3000, "twitter": 280, "tiktok": 2200, "youtube": 5000}
NEEDS_MEDIA = {"instagram": "a picture or video", "tiktok": "a video", "youtube": "a video"}
VIDEO_ONLY = {"tiktok", "youtube"}
# Widely used starting points (local time); Canto should learn from the account's own results once it has some.
BEST = {
    "instagram": [(1, 11), (2, 11), (3, 11), (1, 19), (3, 19)],
    "facebook": [(2, 9), (2, 13), (3, 9), (1, 13)],
    "linkedin": [(1, 8), (2, 8), (3, 8), (1, 12), (2, 12)],
    "twitter": [(0, 9), (1, 9), (2, 9), (3, 12), (4, 9)],
    "tiktok": [(1, 19), (3, 19), (4, 20), (5, 11)],
    "youtube": [(3, 15), (4, 15), (5, 10)],
}
COMPOSE = {
    "twitter": "https://x.com/intent/post?text={text}",
    "linkedin": "https://www.linkedin.com/feed/?shareActive=true&text={text}",
    "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/",
    "tiktok": "https://www.tiktok.com/upload",
    "youtube": "https://studio.youtube.com/",
}


def check(network: str, caption: str, media: list | None) -> list[str]:
    probs = []
    cap = caption or ""
    lim = LIMIT.get(network, 2200)
    if len(cap) > lim:
        probs.append(f"the caption is {len(cap)} characters; {network_name(network)} allows {lim}")
    if not cap.strip() and not media:
        probs.append("the post is empty")
    kinds = {m.get("kind") for m in media or []}
    if network in NEEDS_MEDIA and not media:
        probs.append(f"{network_name(network)} needs {NEEDS_MEDIA[network]}")
    if network in VIDEO_ONLY and media and "video" not in kinds:
        probs.append(f"{network_name(network)} only takes videos")
    if network == "instagram" and cap.count("#") > 30:
        probs.append("Instagram allows at most 30 hashtags")
    return probs


def network_name(n: str) -> str:
    return {"twitter": "X", "linkedin": "LinkedIn", "youtube": "YouTube", "tiktok": "TikTok"}.get(n, n.title())


def best_slots(network: str, n: int = 3, after: float | None = None) -> list[dict]:
    now = dt.datetime.fromtimestamp(after) if after else dt.datetime.now()
    out = []
    for day in range(0, 14):
        d = (now + dt.timedelta(days=day)).replace(minute=0, second=0, microsecond=0)
        for wd, hour in sorted(BEST.get(network, [(1, 10)]), key=lambda x: x[1]):
            if d.weekday() == wd:
                t = d.replace(hour=hour)
                if t > now + dt.timedelta(minutes=20):
                    out.append({"at": t.timestamp(), "label": ""})
        if len(out) >= n:
            break
    for o in out:   # %-d isn't supported on Windows
        t = dt.datetime.fromtimestamp(o["at"])
        o["label"] = f"{t:%a} {t.day} {t:%b}, {t:%H:%M}"
    return out[:n]


def compose_url(network: str, caption: str) -> str:
    return COMPOSE.get(network, "").replace("{text}", urllib.parse.quote((caption or "")[:2500]))
