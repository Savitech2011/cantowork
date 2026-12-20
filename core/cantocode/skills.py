"""
CantoCode skills — reusable know-how the agent can find, install and follow.

A skill is a folder with a SKILL.md file: a short front matter block (name,
description) and the instructions, plus any scripts, templates or reference
files the instructions point at. This is the common open format agent skills
are shared in on GitHub, so skills written for other coding agents work here
unchanged.

Where skills live (the first one found with a given name wins):

  project   <project>/.cantocode/skills/<name>/   (also .agents/skills and
            .claude/skills, so skills a repository already ships are found)
  user      <data>/cantocode/skills/<name>/       installed for every project
  built in  core/cantocode/builtin_skills/<name>/ shipped with CantoCode

The model only sees each skill's name and description in its system prompt;
it loads the full instructions with skill action='use' when a task needs them
(so fifty installed skills cost a few hundred tokens, not fifty files).

Installing takes a GitHub link (repo, folder or SKILL.md), "owner/repo",
a raw SKILL.md URL, a .zip URL or a local folder. A repository without a
SKILL.md is still installed: its README becomes the skill's instructions.
Nothing in a skill is run at install time.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

from utils.logger import get_logger
from utils.paths import get_data_dir

log = get_logger(__name__)

BUILTIN_DIR = Path(__file__).parent / "builtin_skills"
PROJECT_DIRS = (".cantocode/skills", ".agents/skills", ".claude/skills")
MAX_DOWNLOAD = 60_000_000          # bytes; skill repos are small, monorepos are not
MAX_SKILL_FILES = 400
UA = {"User-Agent": "CantoCode-skills/1.0", "Accept": "application/vnd.github+json"}

# The public skills directory (search ranked by installs), then well-known
# collections searched by name, then GitHub.
SKILLS_DIRECTORY = "https://skills.sh/api/search"
CATALOGS = ("anthropics/skills",)


def user_dir() -> Path:
    d = Path(get_data_dir()) / "cantocode" / "skills"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass
class Skill:
    name: str
    description: str
    path: str            # the skill's folder
    scope: str           # project | user | builtin

    @property
    def file(self) -> str:
        return os.path.join(self.path, "SKILL.md")


# ── SKILL.md ─────────────────────────────────────────────────────────────
def parse_skill_md(text: str) -> tuple[dict, str]:
    """→ (front matter, body). Accepts YAML front matter or none at all."""
    text = text.lstrip("﻿")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    head, body = m.group(1), m.group(2)
    meta: dict = {}
    try:
        import yaml
        loaded = yaml.safe_load(head)
        if isinstance(loaded, dict):
            meta = {str(k): v for k, v in loaded.items()}
    except Exception:
        for line in head.splitlines():
            k, sep, v = line.partition(":")
            if sep and not line.startswith((" ", "\t")):
                meta[k.strip()] = v.strip().strip("\"'")
    return meta, body


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return s[:64] or "skill"


def _read_skill(folder: Path, scope: str) -> Skill | None:
    f = folder / "SKILL.md"
    try:
        meta, body = parse_skill_md(f.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return None
    name = slug(str(meta.get("name") or folder.name))
    desc = str(meta.get("description") or "").strip()
    if not desc:      # first real sentence of the body
        para = next((p.strip() for p in re.split(r"\n\s*\n", body) if p.strip() and not p.lstrip().startswith("#")), "")
        desc = re.sub(r"\s+", " ", para)[:240]
    return Skill(name, re.sub(r"\s+", " ", desc)[:600], str(folder), scope)


# ── the library ──────────────────────────────────────────────────────────
class SkillLibrary:
    def roots(self, project: str = "") -> list[tuple[Path, str]]:
        out = []
        if project:
            out += [(Path(project) / d, "project") for d in PROJECT_DIRS]
        out += [(user_dir(), "user")]
        # skills installed in CantoWork (Skills page, GitHub imports, the gallery) work here too
        try:
            import config
            out.append((Path(config.USER_SKILLS_DIR), "cantowork"))
        except Exception:
            pass
        out.append((BUILTIN_DIR, "builtin"))
        return out

    def all(self, project: str = "") -> list[Skill]:
        seen: dict[str, Skill] = {}
        for root, scope in self.roots(project):
            if not root.is_dir():
                continue
            # CantoWork files skills under a category folder (<category>/<name>/SKILL.md)
            found = list(root.glob("*/SKILL.md")) + (list(root.glob("*/*/SKILL.md")) if scope == "cantowork" else [])
            for f in sorted(found):
                if any(part.startswith(".") for part in f.relative_to(root).parts):
                    continue
                sk = _read_skill(f.parent, scope)
                if sk and sk.name not in seen:
                    seen[sk.name] = sk
        return list(seen.values())

    def get(self, name: str, project: str = "") -> Skill | None:
        want = slug(name)
        skills = self.all(project)
        return (next((s for s in skills if s.name == want), None)
                or next((s for s in skills if want in s.name), None))

    def prompt_block(self, project: str = "", limit: int = 60) -> str:
        """The skill index the model sees in its system prompt."""
        skills = self.all(project)
        if not skills:
            return ""
        lines = [f"- {s.name}: {s.description[:220]}" for s in skills[:limit]]
        more = f"\n(+{len(skills) - limit} more — skill action='list')" if len(skills) > limit else ""
        return ("\nInstalled skills (step-by-step know-how). When a task matches one, call skill action='use' "
                "with its name BEFORE starting, and follow its instructions:\n" + "\n".join(lines) + more + "\n")

    def use(self, name: str, project: str = "") -> str:
        sk = self.get(name, project)
        if not sk:
            names = ", ".join(s.name for s in self.all(project)) or "none"
            raise RuntimeError(f"No skill called '{name}'. Installed: {names}. Use action='search' to find one "
                               "online or action='install' to add one.")
        meta, body = parse_skill_md(Path(sk.file).read_text(encoding="utf-8", errors="replace"))
        files = []
        for cur, dirs, names in os.walk(sk.path):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for n in names:
                rel = os.path.relpath(os.path.join(cur, n), sk.path).replace("\\", "/")
                if rel != "SKILL.md":
                    files.append(rel)
            if len(files) > 80:
                break
        listing = ("\nFiles in this skill (read them with read_file when the instructions point at them; run "
                   "its scripts from the skill folder):\n" + "\n".join(f"  {f}" for f in files[:80])) if files else ""
        note = ""
        try:
            from skills.skill_library import setup_note
            note = setup_note(sk.path)
        except Exception:
            pass
        return (f"Skill '{sk.name}' ({sk.scope}) — folder: {sk.path}\n"
                f"Paths in these instructions are relative to that folder. Install anything the skill needs "
                f"(packages, CLIs) yourself with run_command.\n\n{body.strip()[:40_000]}\n{listing}"
                + (f"\n\nBefore you start:\n{note}" if note else ""))

    def remove(self, name: str, project: str = "") -> str:
        sk = self.get(name, project)
        if not sk or slug(name) != sk.name:
            raise RuntimeError(f"No installed skill called '{name}'.")
        if sk.scope == "builtin":
            raise RuntimeError(f"'{sk.name}' is built into CantoCode and can't be removed.")
        shutil.rmtree(sk.path, ignore_errors=True)
        return f"Removed the skill '{sk.name}' ({sk.path})."

    def create(self, name: str, description: str, instructions: str, scope: str = "project",
               project: str = "", files: dict | None = None) -> Skill:
        """Write a new skill (the agent saving know-how for next time)."""
        if not description.strip() or not instructions.strip():
            raise RuntimeError("A skill needs a description and instructions.")
        dest = self._dest(slug(name), scope, project)
        dest.mkdir(parents=True, exist_ok=True)
        desc = re.sub(r"\s+", " ", description).strip().replace('"', "'")
        (dest / "SKILL.md").write_text(f'---\nname: {slug(name)}\ndescription: "{desc}"\n---\n\n'
                                       f"{instructions.strip()}\n", encoding="utf-8")
        for rel, content in (files or {}).items():
            target = (dest / rel).resolve()
            if not str(target).startswith(str(dest.resolve())):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(content), encoding="utf-8")
        return _read_skill(dest, scope)

    def _dest(self, name: str, scope: str, project: str) -> Path:
        if scope == "project":
            if not project:
                raise RuntimeError("There's no project folder for a project skill — use scope='user'.")
            return Path(project) / ".cantocode" / "skills" / name
        return user_dir() / name

    # ── install ────────────────────────────────────────────────────────
    async def install(self, source: str, name: str = "", scope: str = "user", project: str = "",
                      overwrite: bool = True) -> list[Skill]:
        """Install one or more skills from `source`. `name` picks one skill out
        of a collection ('*' installs every skill in it)."""
        source = (source or "").strip().strip('"')
        if not source:
            raise RuntimeError("Give a source: a GitHub link, owner/repo, a SKILL.md or .zip URL, or a folder.")
        with tempfile.TemporaryDirectory(prefix="cc-skill-") as tmp:
            root, info = await self._fetch(source, Path(tmp))
            found = [Path(p).parent for p in root.rglob("SKILL.md")
                     if not any(part in ("node_modules", ".git") for part in Path(p).parts)]
            if not found:
                found = [self._wrap_readme(root, info)]
            if len(found) > 1:
                if name and name != "*":
                    want = slug(name)
                    picked = [d for d in found if _skill_name(d) == want]
                    picked = picked or [d for d in found if want in slug(d.name)]
                    if not picked:
                        raise RuntimeError(f"No skill named '{name}' in {source}. It has: "
                                           + ", ".join(sorted(_skill_name(d) for d in found)[:80]))
                    found = picked
                elif name != "*":
                    raise RuntimeError(
                        f"{source} holds {len(found)} skills: " + ", ".join(sorted(_skill_name(d) for d in found)[:80])
                        + ". Call install again with name=<one of them> (or name='*' for all).")
            out = []
            for folder in found[:60]:
                sk = _read_skill(folder, scope)
                if sk is None:
                    continue
                dest = self._dest(sk.name, scope, project)
                if dest.exists():
                    if not overwrite:
                        raise RuntimeError(f"A skill called '{sk.name}' is already installed at {dest}.")
                    shutil.rmtree(dest, ignore_errors=True)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(folder, dest, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
                (dest / ".source").write_text(f"{source}\ninstalled {time.strftime('%Y-%m-%d %H:%M')}\n",
                                              encoding="utf-8")
                out.append(_read_skill(dest, scope))
            return [s for s in out if s]

    def _wrap_readme(self, root: Path, info: dict) -> Path:
        """A repository with no SKILL.md: its README becomes the instructions."""
        readme = next((p for p in sorted(root.rglob("*"), key=lambda p: len(p.parts))
                       if p.is_file() and p.name.lower() in ("readme.md", "readme.rst", "readme.txt", "readme")), None)
        if readme is None:
            raise RuntimeError("That source has no SKILL.md and no README, so there's nothing to install as a skill. "
                               "If it's a library, install it as a package with run_command instead.")
        folder = readme.parent
        name = slug(info.get("repo") or folder.name)
        desc = (info.get("description") or "").strip() or f"How to use {info.get('repo') or folder.name}"
        body = readme.read_text(encoding="utf-8", errors="replace")[:60_000]
        (folder / "SKILL.md").write_text(
            f'---\nname: {name}\ndescription: "{desc.replace(chr(34), chr(39))} (from its README)"\n---\n\n'
            f"This skill was made from the project's README ({info.get('url') or 'local folder'}). Follow it to "
            f"install and use the tool; the rest of the repository is in this folder.\n\n{body}\n", encoding="utf-8")
        return folder

    async def _fetch(self, source: str, tmp: Path) -> tuple[Path, dict]:
        """Download / copy `source` into tmp → (folder to look in, info)."""
        local = os.path.expanduser(source)
        if os.path.isdir(local):
            dest = tmp / "src"
            shutil.copytree(local, dest, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
            return dest, {"repo": os.path.basename(local.rstrip("\\/"))}
        if os.path.isfile(local):
            if local.lower().endswith(".zip"):
                return _unzip(Path(local).read_bytes(), tmp), {"repo": Path(local).stem}
            if os.path.basename(local).upper() == "SKILL.MD":
                return await self._fetch(os.path.dirname(local), tmp)
            raise RuntimeError("A local source must be a folder, a .zip or a SKILL.md file.")

        gh = parse_github(source)
        import httpx
        async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers=_gh_headers()) as client:
            if gh:
                owner, repo, ref, sub = gh
                info = {"repo": repo, "url": f"https://github.com/{owner}/{repo}"}
                try:
                    r = await client.get(f"https://api.github.com/repos/{owner}/{repo}")
                    if r.status_code == 200:
                        meta = r.json()
                        ref = ref or meta.get("default_branch") or "HEAD"
                        info["description"] = meta.get("description") or ""
                    elif r.status_code == 404:
                        raise RuntimeError(f"GitHub has no public repository {owner}/{repo}.")
                except httpx.HTTPError:
                    pass
                data = await _download(client, f"https://codeload.github.com/{owner}/{repo}/zip/{ref or 'HEAD'}")
                top = _unzip(data, tmp)
                kids = [p for p in top.iterdir() if p.is_dir()]
                base = kids[0] if len(kids) == 1 else top
                if sub:
                    sub = re.sub(r"/?SKILL\.md$", "", sub, flags=re.I).strip("/")
                    target = base / sub
                    if not target.exists():
                        raise RuntimeError(f"{owner}/{repo} has no folder '{sub}' on {ref or 'its default branch'}.")
                    if target.is_file():
                        target = target.parent
                    base = target
                    info["repo"] = target.name
                return base, info
            if re.match(r"^https?://", source):
                data = await _download(client, source)
                if source.lower().split("?")[0].endswith(".zip") or data[:2] == b"PK":
                    return _unzip(data, tmp), {"repo": Path(source.split("?")[0]).stem, "url": source}
                text = data.decode("utf-8", errors="replace")
                meta, _ = parse_skill_md(text)
                folder = tmp / slug(str(meta.get("name") or Path(source.split("?")[0]).parent.name or "skill"))
                folder.mkdir(parents=True)
                (folder / "SKILL.md").write_text(text, encoding="utf-8")
                return folder, {"repo": folder.name, "url": source}
        raise RuntimeError(f"Don't know how to install from '{source}'. Use a GitHub link, owner/repo, a URL to a "
                           "SKILL.md or .zip, or a local folder.")

    # ── search online ──────────────────────────────────────────────────
    async def search(self, query: str, limit: int = 10) -> list[dict]:
        """Find skills online: the skills.sh directory (ranked by installs)
        first, then well-known collections and GitHub. Each hit carries the
        `source` and `name` to pass to install()."""
        import httpx
        words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) > 1]
        if not words:
            raise RuntimeError("Give a few words describing the skill you need.")
        hits: list[dict] = []
        async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers=_gh_headers()) as client:
            try:
                r = await client.get(SKILLS_DIRECTORY, params={"q": " ".join(words)},
                                     headers={"Accept": "application/json"})
                for i, it in enumerate((r.json().get("skills") or [])[:limit] if r.status_code == 200 else []):
                    src, sid = it.get("source") or "", it.get("skillId") or it.get("name") or ""
                    if not sid or not re.fullmatch(r"[\w.-]+/[\w.-]+", src):     # only GitHub repos install
                        continue
                    hits.append({"name": it.get("name") or sid, "source": src, "install_name": sid,
                                 "url": f"https://skills.sh/{src}/{sid}", "description": "",
                                 "installs": it.get("installs"), "stars": None, "score": 40 - i})
            except (httpx.HTTPError, ValueError):
                pass
            for cat in CATALOGS:
                try:
                    r = await client.get(f"https://api.github.com/repos/{cat}/git/trees/HEAD?recursive=1")
                    if r.status_code != 200:
                        continue
                    for item in r.json().get("tree", []):
                        p = item.get("path", "")
                        if not p.endswith("/SKILL.md"):
                            continue
                        folder = p[: -len("/SKILL.md")]
                        score = sum(1 for w in words if w in folder.lower())
                        if score:
                            hits.append({"name": folder.rsplit("/", 1)[-1], "source": cat,
                                         "install_name": folder.rsplit("/", 1)[-1],
                                         "url": f"https://github.com/{cat}/tree/HEAD/{folder}",
                                         "description": f"Skill in the {cat} collection", "stars": None,
                                         "score": 10 + score})
                except httpx.HTTPError:
                    pass
            if os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"):
                try:
                    r = await client.get("https://api.github.com/search/code",
                                         params={"q": f"{' '.join(words)} filename:SKILL.md", "per_page": 15})
                    for it in (r.json().get("items") or []) if r.status_code == 200 else []:
                        repo = it["repository"]["full_name"]
                        folder = it["path"][: -len("/SKILL.md")] if "/" in it["path"] else ""
                        hits.append({"name": (folder or repo).rsplit("/", 1)[-1],
                                     "source": f"{repo}/{folder}".rstrip("/"),
                                     "url": it.get("html_url", ""), "description": it["repository"].get("description") or "",
                                     "stars": None, "score": 8})
                except (httpx.HTTPError, KeyError, ValueError):
                    pass
            for q in (f"{' '.join(words)} skill in:name,description", f"{' '.join(words)} topic:agent-skills"):
                if len(hits) >= limit:
                    break
                try:
                    r = await client.get("https://api.github.com/search/repositories",
                                         params={"q": q, "per_page": 8})
                    if r.status_code != 200:
                        continue
                    for it in r.json().get("items") or []:
                        hits.append({"name": it["name"], "source": it["full_name"], "url": it["html_url"],
                                     "description": (it.get("description") or "")[:240],
                                     "stars": it.get("stargazers_count"), "score": 1})
                except (httpx.HTTPError, ValueError):
                    pass
        seen, out = set(), []
        for h in sorted(hits, key=lambda h: (-h["score"], -(h["stars"] or 0))):
            key = f"{h['source']}/{h.get('install_name', '')}".lower()
            if key in seen:
                continue
            seen.add(key)
            out.append({k: v for k, v in h.items() if k != "score"})
        return out[:limit]


def _skill_name(folder: Path) -> str:
    sk = _read_skill(folder, "")
    return sk.name if sk else folder.name


def _gh_headers() -> dict:
    h = dict(UA)
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def parse_github(source: str) -> tuple[str, str, str, str] | None:
    """github.com links or owner/repo[/path] → (owner, repo, ref, subpath)."""
    s = source.strip()
    m = re.match(r"^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:/(tree|blob)/([^/]+)(?:/(.*))?)?/?(?:[?#].*)?$", s)
    if m:
        return m.group(1), m.group(2), m.group(4) or "", (m.group(5) or "")
    m = re.match(r"^https?://raw\.githubusercontent\.com/([\w.-]+)/([\w.-]+)/([^/]+)/(.*)$", s)
    if m:
        return m.group(1), m.group(2), m.group(3), m.group(4)
    m = re.match(r"^([\w.-]+)/([\w.-]+)(?:/(.+))?$", s)
    if m and not s.startswith((".", "/")) and ":" not in s and "\\" not in s:
        return m.group(1), m.group(2), "", (m.group(3) or "")
    return None


async def _download(client, url: str) -> bytes:
    async with client.stream("GET", url) as r:
        if r.status_code >= 400:
            raise RuntimeError(f"Download failed: HTTP {r.status_code} for {url}")
        buf = bytearray()
        async for chunk in r.aiter_bytes():
            buf += chunk
            if len(buf) > MAX_DOWNLOAD:
                raise RuntimeError(f"{url} is larger than {MAX_DOWNLOAD // 1_000_000} MB — too big for a skill. "
                                   "Point at the skill's own folder instead of the whole repository.")
        return bytes(buf)


def _unzip(data: bytes, tmp: Path) -> Path:
    dest = tmp / "unzipped"
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if len(names) > 20_000:
            raise RuntimeError("That archive has too many files to be a skill.")
        root = dest.resolve()
        for n in names:
            target = (dest / n).resolve()
            if not str(target).startswith(str(root)):       # no path escapes
                continue
            if n.endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
    return dest


library = SkillLibrary()
