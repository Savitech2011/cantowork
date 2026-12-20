"""
CantoWork Agent — Stock Media Skill
Search & download royalty-free stock footage (videos) and images
through the unified provider chain (Pexels -> Pixabay).
"""

import os
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger
from utils.paths import get_data_dir
from utils.stock_media import stock_media

log = get_logger(__name__)


class StockMediaSkill(BaseSkill):
    """Royalty-free stock footage & photos via official Pexels/Pixabay APIs."""

    @property
    def name(self) -> str:
        return "stock_media"

    @property
    def description(self) -> str:
        return ("Search and download royalty-free stock FOOTAGE (videos), photos and music/"
                "soundtracks. Searches ALL configured services at once (Pexels, Pixabay, "
                "Unsplash for images; Pexels + Pixabay for video; Jamendo for music) and "
                "picks the best matches. NEVER opens a browser. Use whenever a task needs "
                "B-roll, background clips, stock images or background music.")

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["video", "image", "audio"],
                            "description": "'video' for stock footage/B-roll, 'image' for photos, 'audio' for background music/soundtracks.",
                        },
                        "query": {
                            "type": "string",
                            "description": "Search keywords, e.g. 'firefighter entering smoke filled room'.",
                        },
                        "count": {
                            "type": "integer",
                            "description": "Number of files to download (default 3).",
                            "default": 3,
                        },
                        "dest_dir": {
                            "type": "string",
                            "description": "Optional folder to save into (defaults to the CantoWork stock folder).",
                        },
                    },
                    "required": ["action", "query"],
                },
            },
        }

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        action = (kwargs.get("action") or "video").lower()
        query = kwargs.get("query", "")
        try:
            count = int(kwargs.get("count") or 3)
        except (TypeError, ValueError):
            count = 3
        dest_dir = kwargs.get("dest_dir") or os.path.join(get_data_dir(), "stock_media")

        if not query:
            return SkillResult(success=False, data="", error="query is required.")
        if action not in ("video", "image", "audio"):
            return SkillResult(success=False, data="", error="action must be 'video', 'image' or 'audio'.")

        try:
            if progress_callback:
                await progress_callback(f"Searching stock {action}s: {query}")
            files = await stock_media.search_and_download(query, action, count, dest_dir)
            if not files:
                return SkillResult(success=False, data="",
                                   error="No usable stock media found for that query.")
            listing = "\n".join(f"- {f}" for f in files)
            return SkillResult(
                success=True,
                data=(f"Downloaded {len(files)} royalty-free {action}(s) for '{query}' "
                      f"(best matches across all configured stock services):\n{listing}\n"
                      f"License: Pexels/Pixabay/Unsplash/Jamendo — free to use; Jamendo tracks "
                      f"are Creative Commons, credit the artist in the description when published."),
                metadata={"files": files})
        except Exception as e:
            log.error(f"stock_media error: {e}")
            return SkillResult(success=False, data="", error=str(e))
