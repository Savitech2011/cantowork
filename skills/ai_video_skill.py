"""
AI Video Skill — `generate_ai_video`: realistic, cinematic AI-generated shots
(people, places, products in motion, camera moves). HyperFrames (create_video)
draws motion graphics; this makes the footage. The two combine: generate the
shots here, then hand the clip paths to create_video / edit_media.

Engine: core/ai_video.py (free Hugging Face Spaces → Kaggle GPU fallback).
"""

import os

from skills.base_skill import BaseSkill, SkillResult
from skills.hyperframes_skill import emit_progress, emit_video_ready
from utils.logger import get_logger

log = get_logger(__name__)


class AiVideoSkill(BaseSkill):
    name = "generate_ai_video"
    description = (
        "Generate realistic AI video footage: cinematic shots with real-looking people, characters, places, "
        "products and camera moves (the kind of thing a camera films, which HyperFrames motion graphics can't "
        "draw). Each shot is 2-5 seconds (up to 10 when the user has a quality video provider set up); for a longer scene pass several shots and they are joined in order. "
        "A photoreal start frame is generated first (or pass image_path to animate an existing image — best for "
        "keeping the same character across shots). Takes about 1 minute per shot. Use the finished clips as "
        "footage in create_video or edit_media. No text in shots — add titles with create_video."
    )
    timeout = 4 * 3600.0          # a Kaggle fallback run can take a while

    def get_tool_definition(self):
        shot = {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description":
                           "The MOTION: what moves and how the camera moves, e.g. 'she turns and smiles at the "
                           "camera, hair blowing, slow push-in, cinematic'."},
                "image_prompt": {"type": "string", "description":
                                 "The LOOK of the first frame: subject, setting, wardrobe, lens, light, palette. "
                                 "Repeat the same character description in every shot for consistency."},
                "image_path": {"type": "string", "description": "Animate this existing image instead."},
                "seconds": {"type": "number", "description": "2-5 (default 4); up to 10 with a quality video provider."},
            },
            "required": ["prompt"],
        }
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "shots": {"type": "array", "items": shot,
                                  "description": "One or more shots, in order (max 8)."},
                        "name": {"type": "string", "description": "Short kebab-case name for the video."},
                        "width": {"type": "number", "description": "Default 1280 (use 720 for vertical)."},
                        "height": {"type": "number", "description": "Default 720 (use 1280 for vertical)."},
                        "model": {"type": "string", "enum": ["auto", "free", "wan", "ltx", "h3"], "description":
                                  "auto (default) = the user's own quality video provider when they've added one "
                                  "in Settings › Set up (fal, Higgsfield, MiniMax, Kling, Runway…), else the free "
                                  "models. free = skip the paid provider. Free models: Wan 2.2 first (best for people and motion), LTX as backup. "
                                  "h3 = MiniMax H3, the best quality, with generated sound — but only a few clips "
                                  "a day fit the free quota, so use it only when the user asks for top quality "
                                  "or for one hero shot. Falls back to Wan when H3 is unavailable."},
                        "join": {"type": "boolean", "description": "Join all shots into one video (default true)."},
                    },
                    "required": ["shots"],
                },
            },
        }

    async def execute(self, shots=None, name: str = "ai-video", width=1280, height=720, model: str = "auto",
                      join: bool = True, progress_callback=None, **kwargs) -> SkillResult:
        from core import ai_video
        from utils.paths import get_media_dir
        shots = [s if isinstance(s, dict) else {"prompt": str(s)} for s in (shots or [])][:8]
        if not shots and kwargs.get("prompt"):
            shots = [{"prompt": kwargs["prompt"], "image_prompt": kwargs.get("image_prompt", "")}]
        shots = [s for s in shots if str(s.get("prompt") or "").strip()]
        if not shots:
            return SkillResult(False, "", error="Give at least one shot with a prompt.")
        out_dir = get_media_dir("ai_video")
        done = {"n": 0}

        async def prog(text):
            done["n"] += 1
            await emit_progress(min(95, 3 + done["n"] * 90 / (len(shots) * 3 + 2)), text[:80], "ai video")
            if progress_callback:
                try:
                    r = progress_callback(text)
                    if hasattr(r, "__await__"):
                        await r
                except Exception:
                    pass

        results = await ai_video.generate_clips(shots, out_dir, int(width or 1280), int(height or 720),
                                                model or "auto", prog)
        ok = [r for r in results if r.get("path")]
        lines = []
        for n, r in enumerate(results, 1):
            if r.get("path"):
                lines.append(f"Shot {n}: {r['path']} ({r['seconds']}s, {r['backend']}, {r['took']}s)")
            else:
                lines.append(f"Shot {n} FAILED: {r.get('error', '')[:300]}")
        if not ok:
            await emit_progress(100, "AI video failed", "ai video")
            return SkillResult(False, "\n".join(lines), error="No shot could be generated.")

        final = ok[0]["path"]
        if join and len(ok) > 1:
            slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in str(name))[:50] or "ai-video"
            final = ai_video.concat([r["path"] for r in ok], os.path.join(out_dir, f"{slug}-joined.mp4"))
            lines.append(f"Joined video: {final}")
        try:
            from utils.hyperframes_helper import hyperframes_helper
            saved = hyperframes_helper.save_to_library(final, str(name or "ai-video"))
            if saved.get("filename"):
                await emit_video_ready(saved["filename"], saved.get("library_path") or final, str(name))
        except Exception as e:
            log.debug("AI video preview skipped: %s", e)
        await emit_progress(100, "✅ AI video ready", "ai video")
        return SkillResult(True, "AI video generated.\n" + "\n".join(lines) +
                           "\nUse these paths as footage in create_video / edit_media if the video needs titles, "
                           "voiceover or music.", metadata={"video_path": final, "clips": [r["path"] for r in ok]})
