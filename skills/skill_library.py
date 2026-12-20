"""
CantoWork Agent — Skill library

Procedural knowledge the agent loads on demand: each skill is a folder with a
SKILL.md (YAML front matter + instructions) and optional references/,
scripts/, templates/ and assets/ next to it.

Only names and one-line descriptions sit in context (list_skills); the full
instructions are pulled in when a task needs them (load_skill). The agent can
write its own skills into the user skill folder (save_skill), so a workflow
it worked out once is remembered next time.

Search order (first match wins): user skills → skill_library/core →
skill_library/optional.
"""

import os
import re
import shutil

import config
from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_MAX_VIEW = 60_000


def _cantocode_dir() -> str:
    """Skills installed from CantoCode (<data>/cantocode/skills) count for every agent too."""
    try:
        from utils.paths import get_data_dir
        return os.path.join(get_data_dir(), "cantocode", "skills")
    except Exception:
        return ""


def _roots() -> list[tuple[str, str]]:
    roots = [("user", config.USER_SKILLS_DIR)]
    cc = _cantocode_dir()
    if cc and os.path.normcase(os.path.abspath(cc)) != os.path.normcase(os.path.abspath(config.USER_SKILLS_DIR)):
        roots.append(("user", cc))
    return roots + [
        ("core", os.path.join(config.SKILL_LIBRARY_DIR, "core")),
        ("optional", os.path.join(config.SKILL_LIBRARY_DIR, "optional")),
    ]


def setup_note(skill_dir: str) -> str:
    """What the install check found this skill needs (packages, accounts, keys),
    so whichever agent loads it knows before it starts. '' when nothing."""
    import json as _json
    try:
        with open(os.path.join(skill_dir, ".source.json"), encoding="utf-8") as f:
            src = _json.load(f)
    except Exception:
        return ""
    rv = src.get("review") or {}
    lines = []
    if rv.get("setup"):
        lines.append("Setup this skill needs (found by CantoWork's install check): " + "; ".join(rv["setup"][:8])
                     + ". Check whether it's already done; ask the user before installing packages or "
                       "entering accounts or keys.")
    if rv.get("concerns") and rv.get("verdict") != "safe":
        lines.append("The install check flagged: " + "; ".join(rv["concerns"][:5])
                     + ". Don't run its scripts without showing the user what they do.")
    if str(src.get("source", "")).startswith("http"):
        lines.append(f"Installed from {src['source']}.")
    return "\n".join(lines)


def skill_context(text: str, max_chars: int = 5000) -> str:
    """For agents without tools (Notebook, Meetings): the instructions of the
    library skill that clearly matches this request, ready to add to a prompt.
    '' when no skill fits."""
    try:
        from core.turn_router import match_skills
        hits = match_skills(text, limit=1)
    except Exception:
        return ""
    if not hits:
        return ""
    s = hits[0]
    try:
        with open(os.path.join(s["dir"], "SKILL.md"), encoding="utf-8", errors="replace") as f:
            body = re.sub(r"^---.*?\n---\s*", "", f.read(max_chars * 2), flags=re.S).strip()
    except OSError:
        return ""
    note = setup_note(s["dir"])
    return (f"--- SKILL: {s['name']} ---\nThe user's skill library has a playbook for this kind of request. "
            f"Follow it where it fits what you're doing here:\n{body[:max_chars]}" + (f"\n{note}" if note else ""))


def _front_matter(path: str) -> dict:
    meta = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read(8000)
    except OSError:
        return meta
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else ""
    key = None
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val in (">", ">-", "|", "|-"):
                val = ""
            meta[key] = val.strip("\"'")
        elif key and line.startswith((" ", "\t")) and key == "description":
            meta[key] = (meta.get(key, "") + " " + line.strip()).strip()
    return meta


def scan() -> dict[str, dict]:
    """name → {name, description, category, tier, dir}"""
    found: dict[str, dict] = {}
    for tier, root in _roots():
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "_"))]
            if "SKILL.md" not in filenames:
                continue
            meta = _front_matter(os.path.join(dirpath, "SKILL.md"))
            name = meta.get("name") or os.path.basename(dirpath)
            if name in found:
                continue
            rel = os.path.relpath(dirpath, root).replace("\\", "/")
            category = rel.split("/")[0] if "/" in rel else "general"
            found[name] = {
                "name": name,
                "description": meta.get("description", ""),
                "category": category,
                "tier": tier,
                "dir": dirpath,
            }
            dirnames[:] = []   # a skill folder's subfolders are its resources
    return found


def categories() -> list[str]:
    return sorted({s["category"] for s in scan().values()})


class ListSkillsSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "list_skills"

    @property
    def description(self) -> str:
        return ("List skills in CantoWork's skill library — step-by-step playbooks for "
                "specialised tasks (GitHub workflows, PDFs, diagrams, research, MLOps, "
                "finance models, …). Check it before starting an unfamiliar task, then "
                "load the matching one with load_skill.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "category": {"type": "string",
                             "description": "Only list this category (optional)."},
                "query": {"type": "string",
                          "description": "Only list skills whose name or description "
                                         "contains this text (optional)."},
            }},
        }}

    async def execute(self, category: str = "", query: str = "",
                      progress_callback=None, **_) -> SkillResult:
        skills = sorted(scan().values(), key=lambda s: (s["category"], s["name"]))
        if category:
            skills = [s for s in skills if s["category"].lower() == category.lower()]
        if query:
            q = query.lower()
            skills = [s for s in skills
                      if q in s["name"].lower() or q in s["description"].lower()]
        if not skills:
            return SkillResult(success=True, data="No matching skills. Categories: "
                                                  + ", ".join(categories()))
        lines, cur = [], None
        for s in skills:
            if s["category"] != cur:
                cur = s["category"]
                lines.append(f"\n[{cur}]")
            tag = " (yours)" if s["tier"] == "user" else ""
            lines.append(f"- {s['name']}{tag}: {s['description'][:160]}")
        return SkillResult(success=True, data=f"{len(skills)} skills:" + "\n".join(lines))


class LoadSkillSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "load_skill"

    @property
    def description(self) -> str:
        return ("Load a skill's full instructions (SKILL.md) from the skill library, or "
                "one of its supporting files (references/…, scripts/…, templates/…). "
                "Follow the loaded instructions to do the task.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "name": {"type": "string", "description": "Skill name from list_skills."},
                "file_path": {"type": "string",
                              "description": "Supporting file inside the skill, e.g. "
                                             "'references/api.md'. Omit for SKILL.md."},
            }, "required": ["name"]},
        }}

    async def execute(self, name: str = "", file_path: str = "",
                      progress_callback=None, **_) -> SkillResult:
        skill = scan().get(name)
        if not skill:
            return SkillResult(success=False, data="",
                               error=f"No skill named '{name}'. Use list_skills.")
        base = os.path.realpath(skill["dir"])
        target = os.path.realpath(os.path.join(base, file_path or "SKILL.md"))
        if not target.startswith(base + os.sep) and target != base:
            return SkillResult(success=False, data="", error="Path is outside the skill.")
        if not os.path.isfile(target):
            return SkillResult(success=False, data="", error=f"No file '{file_path}' in {name}.")

        with open(target, encoding="utf-8", errors="replace") as f:
            text = f.read(_MAX_VIEW + 1)
        if len(text) > _MAX_VIEW:
            text = text[:_MAX_VIEW] + "\n…[truncated]"

        if not file_path:
            extras = []
            for dirpath, _, files in os.walk(base):
                for fn in files:
                    rel = os.path.relpath(os.path.join(dirpath, fn), base).replace("\\", "/")
                    if rel != "SKILL.md":
                        extras.append(rel)
            extras = [e for e in extras if not e.startswith(".")]
            if extras:
                text += ("\n\n--- Supporting files (load with file_path) ---\n"
                         + "\n".join(sorted(extras)[:80]))
            note = setup_note(base)
            if note:
                text += "\n\n--- Before you start ---\n" + note
            text += f"\n\n(Skill folder: {base})"
        return SkillResult(success=True, data=text)


class SaveSkillSkill(BaseSkill):
    timeout = 120.0      # install downloads a whole skill folder

    @property
    def name(self) -> str:
        return "save_skill"

    @property
    def description(self) -> str:
        return ("Create or update your OWN skills so a workflow you figured out is reusable "
                "next time. Use after finishing a non-trivial task the user is likely to "
                "repeat, or when the user asks you to remember how to do something.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string",
                           "enum": ["create", "update", "write_file", "delete", "install"],
                           "description": "install = download a skill (a folder with SKILL.md) from a public "
                                          "GitHub / raw URL into the user's skills."},
                "url": {"type": "string",
                        "description": "install: github.com/owner/repo[/tree/ref/path] or a raw SKILL.md URL."},
                "name": {"type": "string",
                         "description": "Lowercase skill name, e.g. 'weekly-sales-report' (install: optional "
                                        "new name)."},
                "description": {"type": "string",
                                "description": "One line: what it does and when to use it "
                                               "(create/update)."},
                "category": {"type": "string", "description": "Folder to file it under."},
                "content": {"type": "string",
                            "description": "SKILL.md body (create/update) or file "
                                           "contents (write_file)."},
                "file_path": {"type": "string",
                              "description": "Supporting file path for write_file, e.g. "
                                             "'scripts/run.py'."},
                "user_confirmed": {"type": "boolean",
                                   "description": "install: true ONLY after the user approved installing a skill "
                                                  "the safety check had concerns about."},
            }, "required": ["action", "name"]},
        }}

    async def execute(self, action: str = "", name: str = "", description: str = "",
                      category: str = "", content: str = "", file_path: str = "",
                      progress_callback=None, **_) -> SkillResult:
        if not trust.is_owner():
            return SkillResult(success=False, data="",
                               error="Skills can only be changed by the owner.")
        if action == "install":
            from skills.skill_install import install_from_url
            # models put the link in whichever field they like: take the first URL anywhere
            fields = {"url": _.get("url"), "content": content, "name": name, "file_path": file_path,
                      "description": description, "category": category, **{k: v for k, v in _.items()}}
            src = next((m.group(0) for v in fields.values() if isinstance(v, str)
                        for m in [re.search(r"https?://\S+", v)] if m), "")
            keep = name if _NAME_RE.match(name or "") else ""
            return await install_from_url(src, keep, category if not str(category).startswith("http") else "",
                                          progress_callback, confirmed=bool(_.get("user_confirmed")))
        if not _NAME_RE.match(name or ""):
            return SkillResult(success=False, data="",
                               error="Skill name must be lowercase letters, digits, '-', '_' or '.'.")

        existing = scan().get(name)
        if existing and existing["tier"] != "user" and action != "create":
            return SkillResult(success=False, data="",
                               error=f"'{name}' is a built-in skill; create your own copy "
                                     "under a new name instead.")

        cat = re.sub(r"[^a-z0-9_-]", "-", (category or "general").lower())
        folder = existing["dir"] if existing and existing["tier"] == "user" \
            else os.path.join(config.USER_SKILLS_DIR, cat, name)

        if action in ("create", "update"):
            if action == "create" and existing and existing["tier"] == "user":
                return SkillResult(success=False, data="",
                                   error=f"You already have '{name}'. Use action=update.")
            if not content.strip():
                return SkillResult(success=False, data="", error="content is required.")
            body = content
            if not body.lstrip().startswith("---"):
                desc = (description or "").replace("\n", " ").strip()
                body = f"---\nname: {name}\ndescription: {desc}\n---\n\n{content.strip()}\n"
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "SKILL.md"), "w", encoding="utf-8") as f:
                f.write(body)
            return SkillResult(success=True, data=f"Saved skill '{name}' at {folder}.")

        if action == "write_file":
            if not existing or existing["tier"] != "user":
                return SkillResult(success=False, data="",
                                   error="Create the skill first, then add files to it.")
            base = os.path.realpath(folder)
            target = os.path.realpath(os.path.join(base, file_path or ""))
            if not file_path or not target.startswith(base + os.sep):
                return SkillResult(success=False, data="", error="Invalid file_path.")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                f.write(content)
            return SkillResult(success=True, data=f"Wrote {file_path} in '{name}'.")

        if action == "delete":
            if not existing or existing["tier"] != "user":
                return SkillResult(success=False, data="", error=f"No skill of yours named '{name}'.")
            shutil.rmtree(folder, ignore_errors=True)
            return SkillResult(success=True, data=f"Deleted skill '{name}'.")

        return SkillResult(success=False, data="", error=f"Unknown action '{action}'.")
