"""
CantoWork → CantoCode bridge skill.

Lets the CantoWork brain (main chat, the desktop pet, automations) hand real
software work to CantoCode's coding agent: it opens a CantoCode thread in a
project folder, runs the task (edit, run, check in the live browser) and
reports back what changed. The thread stays in CantoCode for the user.
"""

import asyncio
import os
import time

from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)


class CantoCodeSkill(BaseSkill):
    def __init__(self):
        self.orchestrator = None
        self.timeout = 960.0

    @property
    def name(self) -> str:
        return "cantocode"

    @property
    def description(self) -> str:
        return "Hand a coding task to CantoCode, CantoWork's coding agent"

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": (
                    "Give a SOFTWARE task to CantoCode, the coding agent: build or change an app, website, "
                    "script or project, fix bugs, write tests, explain a codebase. It works in a project "
                    "folder on this computer, runs the code and checks web apps in a live browser, then "
                    "reports the files it changed. Use it for anything that means writing or editing code. "
                    "action='run' (default) starts a task and waits for the result; action='projects' lists "
                    "known project folders."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["run", "projects"]},
                        "task": {"type": "string", "description": "The full coding task, self-contained."},
                        "project_path": {"type": "string",
                                         "description": "Folder to work in. Omit to use the most recent CantoCode project; "
                                                        "for a brand-new project give a new folder path (it will be created)."},
                        "wait": {"type": "boolean", "description": "Wait for the result (default true). false = start it and return."},
                    },
                    "required": [],
                },
            },
        }

    async def execute(self, action: str = "run", task: str = "", project_path: str = "", wait: bool = True,
                      progress_callback=None, **kwargs) -> SkillResult:
        from core.cantocode.harness import cantocode as cc
        if action == "projects":
            projs = cc.state.get("projects", [])
            if not projs:
                return SkillResult(success=True, data="No CantoCode projects yet. Give a folder path to start one.")
            return SkillResult(success=True, data="CantoCode projects:\n" + "\n".join(f"- {p['name']}: {p['path']}" for p in projs))
        if not task.strip():
            return SkillResult(success=False, data="", error="Describe the coding task.")
        directory = (project_path or "").strip()
        if not directory:
            projs = cc.state.get("projects", [])
            if not projs:
                return SkillResult(success=False, data="", error=(
                    "No CantoCode project is set up yet. Ask the user which folder to work in "
                    "(or suggest a new folder), then call again with project_path."))
            directory = projs[0]["path"]
        directory = os.path.abspath(os.path.expanduser(directory))
        os.makedirs(directory, exist_ok=True)

        if progress_callback:
            await progress_callback("Starting CantoCode…")
        if not await cc.ensure_started():
            return SkillResult(success=False, data="", error=cc.status_detail or "CantoCode isn't available.")
        try:
            thread = await cc.create_thread(directory)
            sid = thread["id"]
            await cc.prompt(sid, task)
        except Exception as e:
            return SkillResult(success=False, data="", error=f"Couldn't start CantoCode: {e}")
        if not wait:
            return SkillResult(success=True, data=(
                f"CantoCode is working on it in {os.path.basename(directory)} (thread {sid}). "
                "The user can watch it live in CantoCode."))

        before = len(cc._load_turns(sid))
        t0 = time.time()
        last_note = 0.0
        while time.time() - t0 < self.timeout - 30:
            await asyncio.sleep(2)
            turns = cc._load_turns(sid)
            if len(turns) > before and sid not in cc.busy:
                break
            if progress_callback and time.time() - last_note > 20:
                last_note = time.time()
                await progress_callback(f"CantoCode is still working ({int(time.time() - t0)}s)…")
        else:
            return SkillResult(success=True, data=(
                f"CantoCode is still working on this in {os.path.basename(directory)}. "
                "It will keep going — the user can follow it live in CantoCode."))

        try:
            detail = await cc.thread(sid)
        except Exception as e:
            return SkillResult(success=False, data="", error=f"CantoCode finished but the result couldn't be read: {e}")
        answer = ""
        for m in reversed(detail.get("messages") or []):
            if m.get("role") == "assistant":
                texts = [p.get("text", "") for p in m.get("parts", []) if p.get("type") == "text" and p.get("text")]
                if texts:
                    answer = texts[-1]
                    break
        summary = (detail.get("turns") or [{}])[-1]
        files = summary.get("files") or []
        changes = "\n".join(f"- {f['path']} (+{f['additions']} −{f['deletions']}, {f['status']})" for f in files) or "- no files changed"
        shots = summary.get("shots") or []
        return SkillResult(success=True, data=(
            f"CantoCode finished in {os.path.basename(directory)} ({directory}).\n\n"
            f"Its report:\n{answer or '(no summary)'}\n\nFiles changed:\n{changes}\n"
            + (f"\nIt checked the result in the browser and took {len(shots)} screenshot(s).\n" if shots else "")
            + "\nThe full thread, diffs and an Undo button are in CantoCode."))
