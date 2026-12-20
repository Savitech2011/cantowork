"""
CantoWork Agent — Image Helper Skill
Gives text-only brain models (text-only providers) a way to
"see": the model uploads/describes the image it cannot read and asks a small,
fast VISION model to answer a question about it. The vision answer is returned
as plain text so text-only models never break on unsupported image input.

Powered by the free Gemini API tier (fast flash models).
"""

import asyncio
import base64
import json
import mimetypes
import os

import requests

import config
from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

# Fast free vision models, tried in order (names rotate, so we walk the chain).
# Google's "-latest" aliases track the current models (the 2.0 family was
# retired and returns 404); pinned names follow as backups.
_VISION_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-3.5-flash-lite",
    "gemini-flash-latest",
    "gemini-3.5-flash",
    "gemini-2.5-flash-lite",
]


async def describe_image_b64(image_b64: str, mime: str, query: str, timeout: int = 45) -> str:
    """
    Ask a small fast vision model about a base64 image. Returns the answer
    text. Raises RuntimeError when no vision backend is available.
    Shared by the Image_helper skill and the coding engine's auto-sanitizer.
    """
    key = (config.GOOGLE_GEMINI_API_KEY or os.environ.get("GOOGLE_GEMINI_API_KEY", "")).strip()
    if not key:
        raise RuntimeError("No GOOGLE_GEMINI_API_KEY configured — image_helper cannot see.")

    body = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": mime or "image/jpeg", "data": image_b64}},
                {"text": (query or "Describe this image in detail.").strip()[:1000]},
            ],
        }],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
    }

    loop = asyncio.get_event_loop()
    errors = []
    for model in _VISION_MODELS:
        # The key goes in a header: in the URL it leaked into error messages
        # (and from there into the chat's activity trail).
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            resp = await loop.run_in_executor(
                None, lambda u=url, b=body: requests.post(u, json=b, timeout=timeout,
                                                          headers={"x-goog-api-key": key}))
            if resp.status_code >= 400:
                errors.append(f"{model}: HTTP {resp.status_code}")
                continue
            parts = resp.json()["candidates"][0]["content"]["parts"]
            text = "".join(p.get("text", "") for p in parts).strip()
            if text:
                return text
            errors.append(f"{model}: empty response")
        except Exception as exc:
            errors.append(f"{model}: {type(exc).__name__}")
            log.warning("image_helper vision call failed on %s — trying next", model)
    last_err = "; ".join(errors) or "no vision model available"
    raise RuntimeError(f"image_helper failed: {last_err}")


class ImageHelperSkill(BaseSkill):
    """Vision proxy: lets text-only models ask a fast vision model about images."""

    timeout = 180.0        # one vision model can take ~25s; leave room to fall back

    @property
    def name(self) -> str:
        return "image_helper"

    @property
    def description(self) -> str:
        return ("Asks a fast vision model to answer a question about an image file. "
                "Use this whenever your current brain model cannot process image input.")

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Read an image through a small fast vision model. Use this skill whenever you "
                    "need to understand an image (screenshot, photo, design mockup, chart) but your "
                    "current model does not support image input (text-only models). Pass the image file path and a specific question about "
                    "it; the vision model's text answer is returned. You may call this multiple times "
                    "with different questions or different images."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "image_path": {
                            "type": "string",
                            "description": "Absolute path to the image file to analyze (png/jpg/jpeg/webp/gif).",
                        },
                        "query": {
                            "type": "string",
                            "description": "The exact question to answer about the image, e.g. 'What error is shown?', "
                                           "'Describe the layout and colors', 'Transcribe all text visible'.",
                        },
                    },
                    "required": ["image_path", "query"],
                },
            },
        }

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        image_path = (kwargs.get("image_path") or "").strip()
        query = (kwargs.get("query") or "").strip()

        if not image_path:
            return SkillResult(success=False, data="", error="image_path is required.")
        if not os.path.isfile(image_path):
            return SkillResult(success=False, data="", error=f"Image not found: {image_path}")
        if os.path.getsize(image_path) > 15 * 1024 * 1024:
            return SkillResult(success=False, data="", error="Image too large (max 15 MB).")

        mime = mimetypes.guess_type(image_path)[0] or "image/jpeg"
        if not mime.startswith("image/"):
            mime = "image/jpeg"

        try:
            with open(image_path, "rb") as f:
                image_b64 = base64.b64encode(f.read()).decode("utf-8")
        except OSError as exc:
            return SkillResult(success=False, data="", error=f"Could not read image: {exc}")

        try:
            answer = await describe_image_b64(image_b64, mime, query)
        except Exception as exc:
            return SkillResult(success=False, data="", error=str(exc))

        return SkillResult(
            success=True,
            data=f"VISION ANALYSIS of {os.path.basename(image_path)}:\nQuestion: {query or 'Describe the image'}\nAnswer: {answer}",
            metadata={"image_path": image_path, "mime": mime},
        )
