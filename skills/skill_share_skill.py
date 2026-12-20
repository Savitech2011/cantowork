"""
CantoWork — share_skill: export / import skills as one file, and the gallery.

The work happens in core/skill_share.py. Publishing puts the skill online for
everyone, so it needs the user's explicit OK first (user_confirmed).
"""

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult


class ShareSkillSkill(BaseSkill):
    timeout = 120.0

    @property
    def name(self) -> str:
        return "share_skill"

    @property
    def description(self) -> str:
        return ("Share skills (the playbooks in the skill library). Actions: export (pack one of the user's "
                "skills into a single .cantoskill file they can send to anyone), import (install a "
                ".cantoskill / .zip file or a folder with SKILL.md), browse (search the online CantoWork skills "
                "gallery), install (install a gallery skill by id), publish (put one of the user's skills in "
                "the gallery; ALWAYS ask the user first and only call with user_confirmed=true after they say "
                "yes), unpublish (take it down) and mine (what the user has published). Nothing in a skill is "
                "ever run when it's installed.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string",
                           "enum": ["export", "import", "browse", "install", "publish", "unpublish", "mine"]},
                "name": {"type": "string", "description": "export / publish: the skill's name. import / "
                                                          "install: optional new name."},
                "path": {"type": "string", "description": "import: the .cantoskill / .zip file or skill folder. "
                                                          "export: optional folder to save into."},
                "id": {"type": "string", "description": "install / unpublish: the gallery skill id (from browse)."},
                "query": {"type": "string", "description": "browse: words to search for."},
                "category": {"type": "string", "description": "browse: only this category. publish: category."},
                "title": {"type": "string", "description": "publish: optional display title."},
                "summary": {"type": "string", "description": "publish: optional one-line description."},
                "replace": {"type": "boolean", "description": "import / install: replace the user's skill with "
                                                              "the same name instead of installing a copy."},
                "user_confirmed": {"type": "boolean", "description": "publish / unpublish: true ONLY after the "
                                                                     "user approved this exact action in chat."},
            }, "required": ["action"]},
        }}

    async def execute(self, action: str = "", name: str = "", path: str = "", id: str = "", query: str = "",
                      category: str = "", title: str = "", summary: str = "", replace: bool = False,
                      user_confirmed: bool = False, progress_callback=None, **_) -> SkillResult:
        import asyncio
        from core import skill_share as ss
        if action not in ("browse",) and not trust.is_owner():
            return SkillResult(success=False, data="", error="Skills can only be changed by the owner.")
        try:
            if action == "export":
                out = await asyncio.to_thread(ss.export_skill, name, path or "")
                return SkillResult(success=True, data=(
                    f"Exported '{name}' to `{out}`. Anyone with CantoWork can install it: Skills page > Import, "
                    "or drag the file into a chat and ask to install it."), metadata={"path": out})
            if action == "import":
                r = await asyncio.to_thread(ss.import_file, path, name, bool(replace))
                return SkillResult(success=True, data=self._installed(r))
            if action == "browse":
                rows = await asyncio.to_thread(ss.gallery_list, query, category)
                if not rows:
                    return SkillResult(success=True, data="No skills in the gallery match that yet.")
                lines = [f"- {r['title']} (`{r['slug']}`, id {r['id']}) by {r['author_name']} · "
                         f"{r['downloads']} installs{' · includes scripts' if r['has_scripts'] else ''}: "
                         f"{r['description'][:160]}" for r in rows[:25]]
                return SkillResult(success=True, data=f"{len(rows)} gallery skills:\n" + "\n".join(lines))
            if action == "install":
                r = await asyncio.to_thread(ss.gallery_install, id, bool(replace))
                return SkillResult(success=True, data=self._installed(r))
            if action == "mine":
                rows = await asyncio.to_thread(ss.gallery_mine)
                if not rows:
                    return SkillResult(success=True, data="You haven't published any skills yet.")
                return SkillResult(success=True, data="\n".join(
                    f"- {r['title']} (`{r['slug']}`, id {r['id']}) v{r['version']} · {r['downloads']} installs · "
                    f"{r.get('status', 'published')}" for r in rows))
            if action in ("publish", "unpublish"):
                if not user_confirmed:
                    what = (f"publish your skill '{name}' to the public CantoWork skills gallery, where anyone "
                            "can see and install it" if action == "publish" else
                            f"remove gallery skill {id} from the gallery")
                    return SkillResult(success=False, data="", error=(
                        f"Needs confirmation: ask the user if you should {what}. Only after they say yes, call "
                        "again with user_confirmed=true."))
                if action == "publish":
                    row = await asyncio.to_thread(ss.gallery_publish, name, title, summary, category)
                    return SkillResult(success=True, data=(
                        f"Published '{row.get('title')}' to the skills gallery (version {row.get('version')}). "
                        "Anyone with CantoWork can find and install it now."))
                await asyncio.to_thread(ss.gallery_unpublish, id)
                return SkillResult(success=True, data="Removed it from the gallery.")
            return SkillResult(success=False, data="", error=f"Unknown action '{action}'.")
        except ss.ShareError as e:
            return SkillResult(success=False, data="", error=str(e))

    @staticmethod
    def _installed(r: dict) -> str:
        bits = [f"Installed skill '{r['name']}' ({r['files']} file{'s' if r['files'] != 1 else ''})."]
        if r.get("renamed_from"):
            bits.append(f"You already had a skill called '{r['renamed_from']}', so this one is '{r['name']}'.")
        if r.get("replaced"):
            bits.append("It replaced your earlier version.")
        if r.get("has_scripts"):
            bits.append("It includes script files; nothing was run. Read them before letting a task use them.")
        bits.append(f"Use it with load_skill('{r['name']}').")
        return " ".join(bits)
