"""
CantoWork — download a skill from a public GitHub link.

Accepts github.com/owner/repo, github.com/owner/repo/tree/<ref>/<path>,
github.com/.../blob/<ref>/<path>/SKILL.md, "owner/repo", or a
raw.githubusercontent.com SKILL.md link. A repo without a SKILL.md but with a
README can be installed with the README as the instructions.

GitHub's API allows only 60 anonymous requests an hour per network, so a
download makes at most TWO API calls (the default branch, then the whole file
tree in one go) and fetches the files themselves from raw.githubusercontent.com,
which doesn't count against that limit. If the limit is used up anyway, the
API calls go through CantoWork's gateway (website/api/github.js), which uses
a server-side GitHub token with a much higher limit. A user's own token in
GITHUB_TOKEN is used first when set.

fetch_from_url() only downloads (into memory). Every install goes through the
safety check in core/skill_share.py (github_review / github_install) before
anything is saved, and nothing in a skill is ever run.
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse

from skills.base_skill import SkillResult

_GH_TREE = re.compile(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s#?]+)(?:/(tree|blob)/([^/\s]+)(?:/([^\s#?]*))?)?/?$")
_GH_RAW = re.compile(r"^https?://raw\.githubusercontent\.com/([^/\s]+)/([^/\s]+)/([^/\s]+)/(\S+)$")
_SHORT = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)$")
_MAX_FILES = 80
_MAX_FILE = 1_500_000
_MAX_BYTES = 4_000_000
_UA = {"User-Agent": "CantoWork-skills"}
_API = "https://api.github.com"
DEFAULT_GATEWAY = "https://cantowork.vercel.app/api/github"
# after GitHub says the anonymous limit is used up, go straight to the gateway until it resets
_direct_blocked_until = 0.0
stats = {"direct": 0, "gateway": 0, "raw": 0}      # API calls by route (tests and logs)


class FetchError(Exception):
    """str(e) is safe to show the user."""


def gateway_url() -> str:
    import config
    return (os.getenv("GITHUB_GATEWAY_URL") or getattr(config, "GITHUB_GATEWAY_URL", "") or DEFAULT_GATEWAY).rstrip("/")


def _rate_limited(r) -> bool:
    return r.status_code in (403, 429) and (r.headers.get("x-ratelimit-remaining") == "0"
                                            or "rate limit" in r.text.lower())


async def _via_gateway(client, path: str):
    from core.plugins import plugin_manager       # the same signed install token as the other gateways
    for attempt in (0, 1):
        try:
            tok = await plugin_manager._gateway_token(renew=attempt == 1)
        except Exception as e:
            raise FetchError("GitHub's download limit for this network is used up, and CantoWork's download "
                             f"service couldn't be reached ({type(e).__name__}). Try again in an hour.")
        r = await client.get(gateway_url(), params={"path": path}, headers={"Authorization": f"Bearer {tok}", **_UA})
        stats["gateway"] += 1
        if r.status_code == 401 and attempt == 0:
            continue
        if r.status_code == 404:
            raise FileNotFoundError(path)
        if r.status_code == 429:
            raise FetchError("Today's GitHub download allowance is used up. Try again tomorrow, or set your own "
                             "GITHUB_TOKEN in Settings > Developer.")
        if r.status_code != 200:
            raise FetchError("GitHub's download limit for this network is used up and CantoWork's download "
                             f"service isn't available right now ({r.status_code}). Try again in an hour.")
        return r.json()
    raise FetchError("CantoWork's download service didn't accept this install. Restart CantoWork and try again.")


async def _gh_json(client, path: str):
    """One GitHub API call: your own token → anonymous → CantoWork's gateway."""
    global _direct_blocked_until
    token = os.getenv("GITHUB_TOKEN", "").strip()
    headers = {"Accept": "application/vnd.github+json", **_UA}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if token or time.time() >= _direct_blocked_until:
        r = await client.get(_API + path, headers=headers)
        stats["direct"] += 1
        if r.status_code == 404:
            raise FileNotFoundError(path)
        if not _rate_limited(r):
            r.raise_for_status()
            return r.json()
        reset = float(r.headers.get("x-ratelimit-reset") or 0)
        _direct_blocked_until = reset if reset > time.time() else time.time() + 3600
    return await _via_gateway(client, path)


async def _raw(client, owner: str, repo: str, ref: str, path: str) -> bytes | None:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{urllib.parse.quote(ref, safe='')}/" \
          f"{urllib.parse.quote(path)}"
    r = await client.get(url, headers=_UA)
    stats["raw"] += 1
    return r.content if r.status_code == 200 else None


def normalise_url(url: str) -> str:
    url = (url or "").strip().strip("<>\"'").rstrip(").,")
    if _SHORT.match(url):
        url = f"https://github.com/{url}"
    if url.startswith(("github.com/", "www.github.com/")):
        url = "https://" + url
    m_raw = _GH_RAW.match(url)
    if m_raw and not url.lower().endswith(".md"):
        # a raw link to a folder doesn't exist on GitHub: use the folder's tree URL
        o, r_, ref, path = m_raw.groups()
        url = f"https://github.com/{o}/{r_}/tree/{ref}/{path.strip('/')}"
    return url


async def fetch_from_url(url: str, progress_callback=None) -> dict:
    """Download a skill into memory.
    → {"files": {rel: bytes}, "name": folder/repo name, "url": canonical url,
       "repo": "owner/repo", "choices": [urls] (a repo holding several skills; files empty),
       "readme_only": bool}"""
    import httpx

    url = normalise_url(url)
    if not url.startswith("http"):
        raise FetchError("Paste a public GitHub link, like github.com/owner/repo or a link to a skill folder.")
    files: dict[str, bytes] = {}
    src_name, repo_id, readme_only = "", "", False
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            m_raw = _GH_RAW.match(url)
            m = _GH_TREE.match(url)
            if m_raw or (url.lower().endswith(".md") and not m):
                r = await client.get(url, headers=_UA)
                if r.status_code == 404:
                    raise FileNotFoundError(url)
                r.raise_for_status()
                files["SKILL.md"] = r.content
                if m_raw:
                    repo_id = f"{m_raw.group(1)}/{m_raw.group(2)}"
                    if "/" in m_raw.group(4):
                        src_name = m_raw.group(4).rsplit("/", 2)[-2]
            elif m:
                owner, repo, kind, ref, path = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5) or ""
                if repo.endswith(".git"):
                    repo = repo[:-4]
                repo_id = f"{owner}/{repo}"
                if not ref:                                                      # API call 1 (only when needed)
                    ref = (await _gh_json(client, f"/repos/{owner}/{repo}"))["default_branch"]
                path = urllib.parse.unquote(path).strip("/")
                if kind == "blob" and path.lower().endswith(".md"):
                    path = path.rsplit("/", 1)[0] if "/" in path else ""
                if progress_callback:
                    await progress_callback(f"Downloading the skill from {owner}/{repo}…")
                tree = await _gh_json(client, f"/repos/{owner}/{repo}/git/trees/"   # API call 2
                                              f"{urllib.parse.quote(ref, safe='')}?recursive=1")
                blobs = {e["path"]: e.get("size") or 0 for e in tree.get("tree", []) if e.get("type") == "blob"}
                prefix = f"{path}/" if path else ""
                if prefix and not any(p.startswith(prefix) for p in blobs):
                    raise FileNotFoundError(url)
                skill_dirs = sorted({p.rsplit("/", 1)[0] if "/" in p else "" for p in blobs
                                     if p.rsplit("/", 1)[-1] == "SKILL.md" and (not path or p.startswith(prefix))
                                     and not any(part.startswith(".") for part in p.split("/")[:-1])})
                if path in skill_dirs:
                    skill_dirs = [path]
                if len(skill_dirs) > 1:
                    return {"files": {}, "name": repo, "url": url, "repo": repo_id, "readme_only": False,
                            "choices": [f"https://github.com/{owner}/{repo}/tree/{ref}/{p}" for p in skill_dirs[:60]]}
                if skill_dirs:
                    base = skill_dirs[0]
                    src_name = base.rsplit("/", 1)[-1] if base else repo
                    bprefix = f"{base}/" if base else ""
                    wanted = [(p, s) for p, s in sorted(blobs.items())
                              if p.startswith(bprefix) and not any(part.startswith(".") for part in p[len(bprefix):].split("/"))]
                    total = 0
                    for p, size in wanted:
                        if len(files) >= _MAX_FILES:
                            break
                        if size > _MAX_FILE or total + size > _MAX_BYTES:
                            continue
                        data = await _raw(client, owner, repo, ref, p)
                        if data is not None:
                            files[p[len(bprefix):]] = data
                            total += len(data)
                else:
                    readme = next((p for p in blobs if p.rsplit("/", 1)[-1].lower() in ("readme.md", "readme")
                                   and (p.rsplit("/", 1)[0] if "/" in p else "") == path), None)
                    if not readme:
                        raise FetchError("There's no SKILL.md (or README) at that link, so it doesn't look like a skill.")
                    data = await _raw(client, owner, repo, ref, readme)
                    if data is None:
                        raise FetchError("Couldn't download the README from GitHub.")
                    files["SKILL.md"] = data
                    readme_only = True
                    src_name = path.rsplit("/", 1)[-1] if path else repo
            else:
                raise FetchError("Only public GitHub links work here (github.com/… or raw.githubusercontent.com/…).")
    except FileNotFoundError:
        raise FetchError("That GitHub link wasn't found. Check it's right and that the repo is public.")
    except FetchError:
        raise
    except Exception as e:
        raise FetchError(f"Couldn't download from GitHub: {type(e).__name__}: {str(e)[:160]}")
    if "SKILL.md" not in files:
        raise FetchError("The folder has no SKILL.md, so it isn't a skill.")
    return {"files": files, "name": src_name, "url": url, "repo": repo_id, "choices": [], "readme_only": readme_only}


async def install_from_url(url: str, name: str = "", category: str = "", progress_callback=None,
                           confirmed: bool = False) -> SkillResult:
    """The agent's save_skill action='install': download, safety-check, then
    install. A skill the check flags needs the user's OK (confirmed=True);
    one the automatic scan blocks is never installed."""
    from core import skill_share as ss
    try:
        review = await ss.github_review(url, progress_callback=progress_callback)
    except ss.ShareError as e:
        return SkillResult(success=False, data="", error=str(e))
    if review.get("choices"):
        opts = "\n".join(f"- {u}" for u in review["choices"][:30])
        return SkillResult(success=True, data=f"That repo holds {len(review['choices'])} skills. Install one by "
                                              f"passing its link:\n{opts}")
    summary = ss.review_text(review)
    if review.get("blocked"):
        return SkillResult(success=False, data="", error=f"Not installed: the safety scan blocked it.\n{summary}")
    if review["verdict"] in ("caution", "unsafe", "unchecked") and not confirmed:
        return SkillResult(success=False, data="", error=(
            f"Needs confirmation: the safety check has concerns about this skill.\n{summary}\nShow the user these "
            "concerns and ask whether to install it anyway. Only after they say yes, call save_skill again with the "
            "same url and user_confirmed=true."))
    try:
        r = await ss.github_install(review["id"], name=name, category=category,
                                    override=review["verdict"] == "unsafe" and confirmed)
    except ss.ShareError as e:
        return SkillResult(success=False, data="", error=str(e))
    note = (" It includes script files; nothing was run." if r.get("has_scripts") else "")
    setup = review.get("setup") or []
    return SkillResult(success=True, data=(
        f"Installed skill '{r['name']}' ({r['files']} file(s)) from {review['url']}. Safety check: "
        f"{review['verdict']}. {review.get('summary', '')}" + note +
        (f"\nSetup it needs: {'; '.join(setup)} (ask the user before installing anything)." if setup else "") +
        f"\nIt's in the skill library for every CantoWork agent now: use load_skill('{r['name']}')."))
