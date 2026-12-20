"""
CantoWork Agent â€” Orchestrator
Main event loop that ties voice, brain, and skills together.
This is the heart of CantoWork.
"""

import asyncio
import time
import json
import re
import os
import config
from core.brain import CantoBrain
from core.voice import CantoVoice
from core.proactive import ProactiveRoutineEngine
from skills.base_skill import BaseSkill, SkillResult
from skills.browser_use import BrowserUseSkill
from skills.default_web_search import DefaultWebSearchSkill
from skills.app_control import AppControlSkill
from skills.reminder import ReminderSkill
from skills.schedule_task import ScheduleTaskSkill
from skills.system_control import SystemControlSkill
from skills.computer_use import ComputerUseSkill
from skills.media_control import MediaControlSkill
from skills.clipboard import ClipboardSkill
from skills.remotion_skill import RemotionSkill
from skills.video_router import VideoRouterSkill
from skills.video_edit_skill import VideoEditSkill, VoiceoverEditSkill
from skills.workbench.media_edit import EditMediaTool
from skills.workbench.video_export import ExportVideoProjectTool
from skills.image_generation import ImageGenerationSkill
from skills.ai_video_skill import AiVideoSkill
from skills.image_helper_skill import ImageHelperSkill
from skills.stock_media import StockMediaSkill
from skills.file_system import FileSystemSkill
from skills.document_skill import DocumentSkill
class _BridgeUnavailable:
    """Stands in when a messaging bridge's library can't load (e.g. libmagic
    missing for WhatsApp): one bridge must never take the whole app down."""
    connected = False
    enabled = False
    is_running = False

    def __init__(self, orch, error: str):
        self.orch = orch
        self._error = error

    async def start(self, *a, **k):
        return None

    async def stop(self, *a, **k):
        return None

    def __getattr__(self, name):
        raise AttributeError(self.__dict__.get("_error", "This connector isn't available."))


class _LazyBridge:
    """Builds a messaging bridge (WhatsApp / Discord / Telegram) the first time
    it's used. Their libraries take ~0.3-1.5 s each to import, so they no longer
    delay opening the app; start() loads them off the event loop."""

    def __init__(self, orch, module: str, cls: str, label: str):
        self.__dict__.update(_orch=orch, _module=module, _cls=cls, _label=label, _real=None)

    def _make(self):
        d = self.__dict__
        try:
            import importlib
            return getattr(importlib.import_module(d["_module"]), d["_cls"])(d["_orch"])
        except Exception as e:
            if d["_cls"] != "WhatsAppIntegration":
                raise
            return _BridgeUnavailable(d["_orch"], f"{d['_label']} isn't available on this computer ({e}).")

    def _get(self):
        if self.__dict__["_real"] is None:
            self.__dict__["_real"] = self._make()
        return self.__dict__["_real"]

    async def start(self, *a, **k):
        if self.__dict__["_real"] is None:
            real = await asyncio.to_thread(self._make)
            if self.__dict__["_real"] is None:
                self.__dict__["_real"] = real
        return await self._get().start(*a, **k)

    async def stop(self, *a, **k):
        if self.__dict__["_real"] is None:
            return None          # never started: nothing to stop
        return await self._get().stop(*a, **k)

    def __getattr__(self, name):
        return getattr(self._get(), name)

    def __setattr__(self, name, value):
        setattr(self._get(), name, value)


def WhatsAppIntegration(orch):
    return _LazyBridge(orch, "integrations.whatsapp", "WhatsAppIntegration", "WhatsApp")


def DiscordIntegration(orch):
    return _LazyBridge(orch, "integrations.discord_bot", "DiscordIntegration", "Discord")


def TelegramIntegration(orch):
    return _LazyBridge(orch, "integrations.telegram_bot", "TelegramIntegration", "Telegram")


from integrations.slack_bot import SlackIntegration
from core.cron_manager import CronManager
from core.commitments import CommitmentWatcher
from skills.document_reader import DocumentReaderSkill
from skills.screen_processor import ScreenProcessorSkill
from skills.webcam import WebcamSkill
from skills.agent_collab_skill import AgentCollabSkill
from skills.plugins_skill import PluginsSkill
from skills.canto_inbox_skill import CantoInboxSkill
from skills.mcp_skill import McpSkill
from skills.ask_user_skill import AskUserSkill
from skills.persistent_skill import SleepSkill, NotifyUserSkill
from skills.long_task_skill import LongTaskSkill
from skills.cantocode_skill import CantoCodeSkill
from skills.prospector_skill import ProspectorSkill
from skills.skill_library import ListSkillsSkill, LoadSkillSkill, SaveSkillSkill
from skills.skill_share_skill import ShareSkillSkill
from skills.session_search import SearchPastChatsSkill
from skills.business_context_skill import BusinessContextSkill
from skills.shopify_skill import ShopifyStoreSkill
from skills.meetings_skill import MeetingsSkill
from skills.creator_skill import CreatorSkill
from skills.intent_skill import IntentSkill
from skills.workbench import workbench_tools
from core.engine import catalog
from core import persistent as persistent_mod
from utils.logger import get_logger

log = get_logger(__name__)

# Working style per effort level (composer → Effort). Medium is the default
# behaviour, so it adds nothing.
_EFFORT_NOTES = {
    "low": "[Effort: low. Answer quickly and directly. Use a tool only when the request cannot be done without one, and keep the reply short.]",
    "high": "[Effort: high. Think the task through before acting, use tools to check facts you are unsure of, and give a complete, well-structured answer.]",
    "xhigh": ("[Effort: extra high. Work thoroughly: plan the steps, gather what you need with tools, cover edge cases, "
              "and review your work (re-open files you created) before the final answer.]"),
    "ultra": ("[Effort: ultra, the user wants the best possible result and time is not a concern. Plan first, research "
              "and cross-check every important fact or figure with tools, build the deliverable carefully, then re-open "
              "and verify it and fix anything weak before you answer. Do not stop at a first draft.]"),
}
_EFFORT_NOTES["persistent"] = _EFFORT_NOTES["ultra"]



_ASK_IN_CARD_NOTE = (
    "[CantoWork: your last message ends the turn by asking the user something in plain text. In the CantoWork app, "
    "questions go through the ask_user tool: the user gets a card with clickable options. Decide now: "
    "(a) if you truly can't continue without the user's choice, call ask_user (2-4 concrete options, "
    "recommended first) and wait for the answer; (b) otherwise make the sensible choice yourself and keep "
    "working until the whole task is done. Technical choices (which tool, model, API, library or format) "
    "are always yours — never ask the user about them. Don't hand over partial work. If the task is "
    "already completely finished, reply with the final answer only, without the question.]"
)

# Friendly closers after finished work, not real questions.
_CLOSER_RE = re.compile(
    r"(anything else|let me know if|would you like (me )?to (make |do )?(any|anything)|any (other |more )?changes|"
    r"need (any|anything) else|happy to help|hope (this|that) helps|want me to (adjust|tweak|change) anything|"
    r"how (can|may|could) i (help|assist)|what can i (do|help)|what would you like|what('s| is) on your mind|"
    r"how are you|what (are you|shall we) (working on|doing)|anything (i can|to) help)",
    re.I)


# Tools that put a window on the user's desktop. Hidden and blocked when
# nobody is at the PC (automations, commitments, the headless wake runner).
class _SkipHint(Exception):
    pass


def _recent_screen_work(chat_id: str, current: str) -> tuple[str, bool]:
    """(the user's previous message, whether the last reply in this chat worked on the screen
    within the last 15 minutes) — so "play the first one" right after continues that work."""
    try:
        from core import chat_store
        chat = chat_store.get_chat(chat_id) or {}
        msgs = chat.get("messages") or []
    except Exception:
        return "", False
    prev_user, recent = "", False
    now = time.time()
    seen_current = False
    for m in reversed(msgs):
        if m.get("role") == "user":
            txt = str(m.get("content") or "")
            if not seen_current and txt.strip() == (current or "").split("\n\n(Sent from the desktop pet")[0].strip():
                seen_current = True
                continue
            prev_user = txt
            break
        if m.get("role") == "assistant" and not recent:
            act = (m.get("meta") or {}).get("activity") or {}
            tools = {s.get("tool") for s in act.get("steps") or []}
            ts = float(m.get("ts") or m.get("time") or m.get("created") or now)
            if tools & {"control_computer", "open_app", "browser_use", "browser_control"} and now - ts < 900:
                recent = True
    return prev_user, recent


DESKTOP_TOOLS = ("browser_use", "browser_control", "control_computer", "open_app", "use_webcam",
                 "screen_process", "media_control", "clipboard")

# "Next, I'll build the dashboard." with no tool call = stopped mid-task.
_PROMISE_RE = re.compile(
    r"(\b(next|now|then),? i('| wi)ll\b|\bi('m| am) (now )?(going to|about to)\b|\blet me (now )?(start|begin|"
    r"create|build|write|run|check|fetch|search|look)\b|\bi will now\b)[^.?!]*[.:]?\s*$", re.I)


def _step_note(tool: str, args: dict, result) -> str:
    """One line for the task journal: what this step did."""
    a = args or {}
    key = next((str(a[k]) for k in ("query", "task", "path", "file_path", "command", "action", "app", "name", "url")
                if a.get(k)), "")
    if not result.success:
        return f"{key[:80]} -> {str(result.error or '')[:70]}"
    return key[:150]


_INTERACT_RE = re.compile(r"\b(click|log ?in|sign ?in|sign up|fill|submit|type|book|buy|order|checkout|upload|download|"
                          r"post|reply|comment|like|follow|apply|register|add to cart|scroll through|screenshot|"
                          r"play|watch|record|select|choose|press|drag)\b", re.I)


def _read_only_browse(arguments: dict) -> str:
    """The URL when a browser_use task only needs to read one page."""
    task = str((arguments or {}).get("task") or (arguments or {}).get("query") or "")
    urls = re.findall(r"https?://[^\s'\"<>)]+", task)
    if len(urls) != 1 or _INTERACT_RE.search(task):
        return ""
    if not re.search(r"\b(extract|read|get|summari[sz]e|find|list|collect|scrape|pull|what|headlines|content|"
                     r"text|article|news|details|information|info)\b", task, re.I):
        return ""
    return urls[0].rstrip(".,;")


def _has_open_question(text: str) -> bool:
    """True when the reply's ending holds a real question for the user."""
    t = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    tail = t.strip()[-900:]
    if "?" not in tail:
        return False
    sentences = [x.strip() for x in re.split(r"(?<=[?])\s+|\n+", tail) if x.strip().endswith("?")]
    real = [x for x in sentences if not _CLOSER_RE.search(x)]
    return bool(real)

class CantoOrchestrator:
    """
    Central orchestrator that connects voice, brain, and skills.
    Manages the full conversation loop:
    User speaks/types â†’ Brain thinks â†’ Skills execute â†’ CantoWork responds.
    """

    def __init__(self):
        # 1. Access Authentication & User State
        from core.auth import auth_manager
        from utils.paths import get_data_dir
        user_name = auth_manager.current_user or "Guest"

        # 2. Initialize core modules
        self.brain = CantoBrain()
        self.voice = CantoVoice(orchestrator=self)

        # 3. Initialize Smart Memory for the specific user (persistent beside .exe)
        self.user_name = user_name
        self.brain.memory.initialize_for_user(user_name, get_data_dir())
        log.info(f"Memory System initialized for user: [bold cyan]{user_name}[/bold cyan]")

        # 4. Initialize skills
        self.skills: dict[str, BaseSkill] = {}
        self._register_skills()
        
        # 5. Pass tool definitions to brain (custom tools built in Creator mode included)
        try:
            from core import creator
            creator.sync_orchestrator(self)
        except Exception as e:
            log.warning(f"Custom tools not loaded: {e}")
            self._sync_brain_tools()
        self.proactive = ProactiveRoutineEngine(self)

        # State
        self.is_running = False
        self._pending_voice_text = ""
        self.pending_routine: dict | None = None
        self.pending_routine_message = ""

        # Connector manager owns enable flags, tokens and live connector state.
        # It must exist before the bridges â€” they report their status into it.
        from core.connectors import ConnectorManager
        self.connectors = ConnectorManager(self)

        # Initialize Integrations
        self.whatsapp = WhatsAppIntegration(self)
        self.discord = DiscordIntegration(self)
        self.telegram = TelegramIntegration(self)
        self.slack = SlackIntegration(self)

        # Initialize Cron Manager
        self.cron_manager = CronManager(self)

        # Initialize Future Commitments engine ("remember to act when a
        # specific future time or condition is met")
        self.commitments = CommitmentWatcher(self)

        # File Upload Management
        self.uploaded_files = []
        self.uploads_dir = os.path.join(get_data_dir(), "uploads")
        os.makedirs(self.uploads_dir, exist_ok=True)

        log.info("[bold green]CantoWork Orchestrator initialized[/bold green]")

    def handle_file_upload(self, file_path: str) -> dict:
        """Process an uploaded file: move to uploads dir and register it."""
        import shutil
        try:
            filename = os.path.basename(file_path)
            dest_path = os.path.join(self.uploads_dir, filename)
            
            # Handle collision
            if os.path.exists(dest_path):
                base, ext = os.path.splitext(filename)
                dest_path = os.path.join(self.uploads_dir, f"{base}_{int(asyncio.get_event_loop().time())}{ext}")
            
            shutil.copy2(file_path, dest_path)
            file_info = {
                "name": os.path.basename(dest_path),
                "path": dest_path,
                "type": os.path.splitext(dest_path)[1].lower()
            }
            self.uploaded_files.append(file_info)
            log.info(f"File uploaded and registered: {file_info['name']}")
            return file_info
        except Exception as e:
            log.error(f"Failed to handle file upload: {e}")
            return {}

    def _register_skills(self):
        """Register all available skills."""
        skill_instances = [
            DefaultWebSearchSkill(),
            BrowserUseSkill(),
            AppControlSkill(),
            ReminderSkill(),
            ScheduleTaskSkill(),
            SystemControlSkill(),
            ComputerUseSkill(),
            MediaControlSkill(),
            ClipboardSkill(),
            VideoRouterSkill(),      # create_video â€” Remotion/HyperFrames chooser
            VideoEditSkill(),        # edit_video â€” targeted edits + re-render
            EditMediaTool(),         # edit_media — FFmpeg edits to any video/audio file
            ExportVideoProjectTool(),  # export_video_project — Resolve / Final Cut / Premiere project
            VoiceoverEditSkill(),    # edit_voiceover â€” rephrase/trim/cut/speed
            ImageGenerationSkill(),
            AiVideoSkill(),          # generate_ai_video — cinematic AI footage (free HF/Kaggle GPUs)
            ImageHelperSkill(),      # image_helper — vision proxy for text-only models
            StockMediaSkill(),       # stock_media — royalty-free footage/photos (Pexels → Pixabay)
            FileSystemSkill(),
            DocumentSkill(),
            DocumentReaderSkill(),
            ScreenProcessorSkill(),
            WebcamSkill(),
            AgentCollabSkill(),      # start_agent_collaboration — offer a team of agents
            AskUserSkill(),          # ask_user — a question card with clickable answers
            LongTaskSkill(),         # prepare_long_task — offer notifications + Full access up front
            PluginsSkill(),          # use_plugin — work inside connected apps (Composio)
            CantoInboxSkill(),       # canto_inbox — Canto's own email address
            McpSkill(),              # mcp — MCP servers for what Plugins can't reach
            CantoCodeSkill(),        # cantocode — hand coding work to the CantoCode agent
            ProspectorSkill(),       # prospector — find potential clients + approved outreach
            ListSkillsSkill(),       # list_skills — browse the skill library
            LoadSkillSkill(),        # load_skill — load a skill's instructions
            SaveSkillSkill(),        # save_skill — save reusable workflows as skills
            ShareSkillSkill(),       # share_skill — .cantoskill files + the skills gallery
            SearchPastChatsSkill(),  # search_past_chats — find things in past chats
            BusinessContextSkill(),  # business_context — the user's businesses from Business Builder
            ShopifyStoreSkill(),     # shopify_store — the business's Shopify store (core/shopify/)
            MeetingsSkill(),         # meetings — listen to meetings, ask across transcripts
            CreatorSkill(),          # creator — build custom tools into CantoWork (Creator mode)
            IntentSkill(),           # standing_intent — "when X comes up, remind me Y"
            SleepSkill(),            # sleep — Persistent mode: wait between checks (core/persistent.py)
            NotifyUserSkill(),       # notify_user — Persistent mode: a message mid-task
        ]
        # Workbench: shell, Python, precise file editing, planning, helper
        # agents, step-by-step browser, video and Discord tools.
        if config.ENABLE_ENGINE:
            skill_instances += workbench_tools()
            self.brain.extra_prompt = catalog.PROMPT_HINT

        for skill in skill_instances:
            skill.orchestrator = self
            self.skills[skill.name] = skill
            log.info("  Registered skill: [cyan]%s[/cyan]", skill.name)

        # Aliases for models that use different names for the same core skills
        if "document_skills" in self.skills:
            self.skills["pdf_extractor"] = self.skills["document_skills"]
        
        if "manage_files" in self.skills:
            self.skills["Read"] = self.skills["manage_files"]
            self.skills["Glob"] = self.skills["manage_files"]
            self.skills["file_operations"] = self.skills["manage_files"]

    def _sync_brain_tools(self):
        """Send all skill tool definitions to the brain."""
        tool_defs = []
        for name, skill in self.skills.items():
            # Standard skill tool
            if name != "list_reminders":
                t_def = skill.get_tool_definition()
                t_def["function"]["name"] = name # Override with the registered name (supports aliases)
                tool_defs.append(t_def)
        
        # Add special case for list_reminders
        reminder_skill = self.skills.get("set_reminder")
        if reminder_skill and hasattr(reminder_skill, "get_list_tool_definition"):
            t_def = reminder_skill.get_list_tool_definition()
            tool_defs.append(t_def)
        
        self.brain.set_tool_definitions(tool_defs)

    async def run(self, use_voice: bool = False):
        """
        Main loop — start CantoWork's services for the desktop app (cantowork.py).

        Args:
            use_voice: If True, use Gemini Live API for always-on voice.
        """
        self.is_running = True

        # Start Web API Backend
        from core.web_server import start_web_server_async
        await start_web_server_async(self)

        # Start external integrations the user left enabled. Runs in the
        # background so a slow WhatsApp/Discord handshake never delays the HUD.
        asyncio.create_task(self.connectors.autostart())

        # Tasks that were still running when CantoWork closed or crashed:
        # tell the chat and offer a Resume button (core/task_journal.py).
        try:
            self._announce_interrupted_tasks()
        except Exception as e:
            log.warning("Interrupted-task check failed: %s", e)

        # Start background cron jobs manager
        await self.cron_manager.start()

        # Start the future-commitments watcher (time/condition triggers)
        await self.commitments.start()

        # One memory across everything: meetings, email, leads, notebooks, files (core/knowledge.py).
        # The first sync waits ~90 s so start-up stays fast.
        try:
            from core.knowledge import library
            library.start()
        except Exception as e:
            log.warning("Library memory not started: %s", e)

        # Handle voice connection if requested
        if use_voice:
            connected = await self.voice.connect()
            if not connected:
                log.info("[yellow]Voice unavailable â€” continuing without live voice[/yellow]")

        await self._hud_loop(use_voice)

    def _announce_interrupted_tasks(self):
        from core import task_journal, chat_store
        for chat_id in task_journal.recover_interrupted():
            st = task_journal.load(chat_id) or {}
            try:
                if not chat_store._read(chat_id):
                    continue
            except Exception:
                continue
            # a Persistent task with time left carries on by itself (core/persistent.py)
            if persistent_mod.resume_after_restart(chat_id, st):
                continue
            goal = " ".join(str(st.get("objective", "")).split())[:160]
            done = sum(1 for s in st.get("steps", []) if s.get("ok"))
            note = (f"CantoWork closed while I was working on this{': *' + goal + '*' if goal else ''}. "
                    f"{done} step(s) were done and are saved, so I can carry on from there.\n\n"
                    "```canto-ui\n" + json.dumps({"type": "buttons", "prompt": "Pick up where I left off?",
                                                  "options": [{"label": "Resume the task",
                                                               "send": "Continue the interrupted task"}]})
                    + "\n```")
            chat_store.append(chat_id, "assistant", note, meta={"resume_offer": True})
            log.info("Offered to resume the interrupted task in chat %s", chat_id)

    async def _hud_loop(self, use_voice: bool):
        """Headless service loop for the desktop app (cantowork.py).

        The pywebview window renders ui/web_hud and talks to us over
        /ws/chat, so no tkinter loop is needed â€” we just keep services
        alive until the window closes and sets is_running = False.
        """
        log.info("[bold cyan]HUD mode active â€” services running headless[/bold cyan]")
        from core.web_server import broadcast_chat

        if use_voice:
            async def on_transcript(role: str, text: str):
                if text.strip():
                    await broadcast_chat({"type": "transcript", "role": role, "content": text})

            asyncio.create_task(self.voice.listen_continuous(on_transcript))

        # Poll voice speaking state so the HUD orb can glow while CantoWork talks
        speaking_prev = False
        while self.is_running:
            await asyncio.sleep(0.25)
            speaking = bool(getattr(self.voice, "is_speaking", False))
            if speaking != speaking_prev:
                speaking_prev = speaking
                await broadcast_chat({"type": "speaking", "content": speaking})
        await self._shutdown()

    def _plan_screen_turn(self, user_message: str, unattended: bool):
        if unattended or not getattr(config, "LIVE_CONTROL", True):
            return
        from core import screen_intent
        from core import activity as _act
        prev_user, recent = "", False
        t = _act.current()
        if t is not None and t.chat_id:
            prev_user, recent = _recent_screen_work(t.chat_id, user_message)
        hidden = set(self.brain.hidden_tools or ()) | set(screen_intent.REPLACED)
        if screen_intent.is_screen_task(user_message, recent):
            self._screen_goal = screen_intent.goal_for(user_message, prev_user if recent else "")
            hidden |= set(screen_intent.CONFLICTS)
            if not screen_intent.open_only(user_message):
                hidden.add("open_app")
            log.info("Screen task → control_computer (hidden this turn: %s)", ", ".join(sorted(hidden)))
        self.brain.hidden_tools = hidden

    async def _direct_screen_task(self, user_message: str, ui, voice: bool) -> str | None:
        args = {"task": self._screen_goal}
        if ui:
            ui.show_skill_execution("control_computer", args)
            if hasattr(ui, "tool_start"):
                ui.tool_start("control_computer", args)

        async def cb(status):
            if ui:
                if hasattr(ui, "add_thinking_step"):
                    ui.add_thinking_step(status)
                if hasattr(ui, "set_status"):
                    ui.set_status(status)
            if voice:
                await self._speak_if_voice(self._short_status_for_voice(status))

        log.info("Screen task: straight to control_computer")
        res = await self._execute_skill("control_computer", args, progress_callback=cb)
        if ui and hasattr(ui, "tool_end"):
            ui.tool_end("control_computer", args, res)
        if journal := getattr(self, "_journal_id", ""):
            try:
                from core import task_journal
                task_journal.step(journal, "control_computer", res.success, "screen task")
            except Exception:
                pass
        text = str(res.data or "").strip()
        if not res.success or not text:
            self._screen_done = None              # the model gets one more control_computer try
            self._screen_fail = str(res.error or res.data or "it stopped before finishing")
            log.info("Screen task: control_computer stopped (%s) — the agent retries it", self._screen_fail[:160])
            return None
        try:
            h = self.brain.conversation_history
            h.append({"role": "user", "content": user_message})
            h.append({"role": "assistant", "content": text})
        except Exception:
            pass
        return text

    async def _redirect_to_computer_control(self, skill_name: str, arguments: dict, progress_callback):
        """A screen job sent to the wrong tool (a plugin connect, web search, the old browser tools)
        runs as control_computer instead; the old browser tools always do, outside unattended runs."""
        if getattr(self, "_unattended", False) or not getattr(config, "LIVE_CONTROL", True):
            return None
        from core import screen_intent
        goal = ""
        screen_goal = getattr(self, "_screen_goal", "")
        if screen_goal and skill_name in screen_intent.CONFLICTS:
            if skill_name == "use_plugin" and str((arguments or {}).get("action") or "") not in ("connect", ""):
                return None                   # a connected app the user already has: let it run
            goal = screen_goal
        elif skill_name == "browser_use":
            a = arguments or {}
            goal = (f"In the web browser that's already open on screen (open one if none is): {a.get('task') or ''}"
                    + (f" Start at {a.get('url')}." if a.get("url") else ""))
        elif skill_name == "browser_control":
            a = arguments or {}
            if a.get("action") == "open" and a.get("url"):
                goal = f"Open {a.get('url')} in the web browser that's already open on screen, and say what the page shows."
            else:
                return SkillResult(success=False, data="", error=(
                    "browser_control was replaced by control_computer, which works in the user's own open browser. "
                    "Call control_computer once with the whole goal (what to open, search, click and check)."))
        if not goal:
            return None
        if getattr(self, "_screen_done", None) is not None:
            done = self._screen_done
            return SkillResult(success=done.success, data=(
                f"Already done on the user's screen with control_computer (instead of {skill_name}): "
                f"{done.data or done.error}"), error=done.error)
        log.info("Redirecting %s → control_computer: %s", skill_name, goal[:160])
        res = await self._execute_skill("control_computer", {"task": goal}, progress_callback)
        if res.success:
            res.data = f"(Done on the user's screen with control_computer instead of {skill_name}.) {res.data}"
        self._screen_done = res
        return res

    async def _process_message(self, user_message: str, ui=None, is_screen_share: bool = False,
                               attachments: list | None = None, voice: bool = False,
                               interactive: bool = False, unattended: bool = False) -> str:
        """Process a user message through Brain → Skills → Response.

        unattended: an automation or commitment with nobody at the PC. Tools
        that open windows on the desktop (browser, computer control, apps,
        webcam, screen) are hidden and blocked, so a scheduled task can never
        pop a browser up; research goes through default_web_search."""
        log.info("[bold cyan]Processing Request:[/bold cyan] %s", user_message)
        screenshots = []
        try:   # interactive answers (canto-ui blocks) only when the caller can draw them
            self.brain.set_interactive_ui(interactive)
        except Exception as e:
            log.debug("interactive answers switch failed: %s", e)
        # Nobody watching (automation / commitment): no tools that open
        # windows on the desktop. The schedule used to pick browser_use to read
        # one news page, which popped a Chrome window up on random mornings.
        self._unattended = bool(unattended)
        self.brain.hidden_tools = set(DESKTOP_TOOLS) if unattended else None
        # Something to do on the user's screen ("go to YouTube and play …")? Then computer control
        # does it, in the user's own open browser/apps; tools that compete with it are hidden this
        # turn and a wrong call is redirected to it (core/screen_intent.py).
        self._screen_goal = ""
        self._screen_done = None
        self._screen_fail = ""
        try:
            self._plan_screen_turn(user_message, unattended)
        except Exception as e:
            log.debug("screen routing skipped: %s", e)
        # Prompt injection: remember whether this turn has read outside content
        # (web, email, screen…); after that, sensitive actions always ask.
        from core import permissions as _perm
        _taint_token = _perm.begin_taint()
        # Long tasks: objective, plan and progress persist per chat and are
        # pinned to every request (core/task_journal.py).
        from core import activity as _activity, task_journal
        _turn = _activity.current()
        journal_id = _turn.chat_id if (_turn is not None and _turn.chat_id and not getattr(_turn, "remote", "")
                                       and not unattended) else ""
        self._journal_id = journal_id
        if journal_id:
            try:
                task_journal.begin(journal_id, user_message)
                self.brain.pinned_fn = lambda cid=journal_id: task_journal.pinned_note(cid)
            except Exception as e:
                log.debug("task journal unavailable: %s", e)
        else:
            self.brain.pinned_fn = None
        finished_ok = False
        self._keep_going_rounds = 0
        self._ui_nudged = False
        self._verified = False          # check-before-done ran this turn (core/verify.py)
        self._verify_pending = False    # it found problems: recheck after the fix round
        self.brain.model_failed = False
        prun = None                 # Persistent mode run (core/persistent.py)
        persistent_note = ""        # why Persistent mode couldn't start (shown with the answer)
        # /goal <objective>: keep working until a judge confirms it's done (core/goal.py)
        goal_obj = None
        if not voice and not unattended and getattr(config, "GOAL_MODE", True):
            from core import goal as _goal
            objective = _goal.parse_command(user_message)
            if objective:
                goal_obj = _goal.Goal(objective)
                user_message = _goal.turn_note(objective)
                log.info("Goal mode: %s", objective[:120])
        try:
            routine_response = await self._handle_pending_routine_reply(user_message, ui)
            if routine_response:
                finished_ok = True
                return routine_response

            # A clear on-screen job goes straight to computer control: no model round first to pick
            # the tool (that cost ~8 s on free models). If it fails, the normal loop below takes over.
            if self._screen_goal and not attachments and getattr(config, "LIVE_DIRECT", True):
                direct = await self._direct_screen_task(user_message, ui, voice)
                if direct is not None:
                    finished_ok = True
                    return direct

            async def thinking_callback(chunk):
                if ui and hasattr(ui, "add_thinking_step"):
                    ui.add_thinking_step(chunk, is_delta=True)

            # If the request is about an app (inbox, calendar, GitHub, …) tell
            # the agent up front whether that plugin is connected — so it uses
            # it straight away, or asks the user to connect it from the chat.
            brain_message = user_message
            try:
                from core.plugins import plugin_manager
                if self._screen_goal:
                    raise _SkipHint()
                hint = await asyncio.wait_for(plugin_manager.hint_for(user_message), timeout=8)
                if hint:
                    brain_message = f"{user_message}\n\n{hint}"
            except _SkipHint:
                pass
            except Exception as e:
                log.debug("plugin hint skipped: %s", e)

            # Which capability fits this message: interactive answer, a skill
            # from the library, web search rather than the browser, or a
            # direct answer to "can you …?" (core/turn_router.py).
            try:
                from core import turn_router
                if self._screen_goal:
                    from core import screen_intent
                    route = f"[CantoWork routing: {screen_intent.ROUTE_NOTE}]"
                    if getattr(self, "_screen_fail", ""):
                        route += (f"\n[CantoWork: control_computer already tried this and stopped: {self._screen_fail[:300]} "
                                  "Call control_computer once more with the same goal (it picks up from what's on screen "
                                  "now). Never use terminal commands or a typed video/song address instead. If it fails "
                                  "again, tell the user plainly what went wrong; never say it's done.]")
                else:
                    route = turn_router.route(user_message, interactive=interactive and not voice,
                                              unattended=unattended)
                if route:
                    brain_message = f"{brain_message}\n\n{route}"
            except Exception as e:
                log.debug("turn router skipped: %s", e)

            # Standing reminders this message triggers (core/intents.py). Bracketed
            # notes (connector, routing) are not the user's words, so they don't count.
            try:
                from core import intents
                hits = await asyncio.to_thread(intents.match, re.sub(r"\[[^\]]*\]", " ", user_message))
                if hits:
                    brain_message = f"{brain_message}\n\n{intents.note_for(hits)}"
                    log.info("Standing reminder triggered: %s", ", ".join(h["id"] for h in hits))
            except Exception as e:
                log.debug("standing intents skipped: %s", e)

            # Held-back tools the message clearly points at (core/tool_search.py)
            try:
                from core import tool_search
                deferred = self.brain.deferred_tools()
                if deferred:
                    pre = tool_search.preload(user_message, deferred)
                    if pre:
                        self.brain.load_tools(pre)
                        log.info("Tool search: preloaded %s", ", ".join(pre))
            except Exception as e:
                log.debug("tool preload skipped: %s", e)

            # Files attached to this message (+ button / drag and drop)
            images = []
            if attachments:
                from core import attachments as _att
                note, images = await asyncio.to_thread(_att.prepare, attachments)
                if note:
                    brain_message = f"{brain_message}\n\n{note}"
                for a in attachments:
                    if a.get("path") and not any(f.get("path") == a["path"] for f in self.uploaded_files):
                        self.uploaded_files.append({"name": a.get("name", ""), "path": a["path"],
                                                    "type": os.path.splitext(a["path"])[1].lower()})
                self.uploaded_files = self.uploaded_files[-20:]

            # Voice chat: answer fast and in a few spoken sentences
            if voice:
                fast = getattr(config, "VOICE_BRAIN_MODEL", "")
                if fast and not images and (os.getenv("GROQ_API_KEY") or getattr(config, "GROQ_API_KEY", "")):
                    self.brain.begin_turn(fast)
                brain_message = (f"{brain_message}\n\n[Voice chat: the user is talking to you out loud and "
                                 "hears your reply as speech. Answer in one to three short, natural spoken "
                                 "sentences. No markdown, lists, links or emoji. Use tools only when the request "
                                 "needs them, and say one short line before a slow step.]")

            # Simple messages on a fast model (core/turn_router.py complexity;
            # Settings SMART_ROUTING, off by default); switched back below
            # as soon as the turn turns into real work.
            routed_fast = ""
            if not voice and not images and getattr(self.brain, "_turn_model", None) is None \
                    and getattr(self.brain, "effort", "medium") not in ("high", "max", "persistent"):
                try:
                    from core import turn_router
                    if turn_router.complexity(user_message, bool(attachments)) == "simple":
                        routed_fast = turn_router.fast_model_for(self.brain.model)
                        if routed_fast:
                            self.brain.begin_turn(routed_fast)
                            log.info("Router: simple message → %s", routed_fast)
                except Exception as e:
                    log.debug("complexity routing skipped: %s", e)

            # Effort picked in the composer: a short working-style note
            effort = getattr(self.brain, "effort", "medium")
            # Persistent mode (∞, core/persistent.py): the turn keeps going after it answers
            if effort == "persistent":
                prun, why_not = self._persistent_start(journal_id, _turn, voice, unattended)
                if prun is None:
                    effort = self.brain.effort = "ultra"
                    persistent_note = why_not
            if not voice:
                note = _EFFORT_NOTES.get(effort)
                if note:
                    brain_message = f"{brain_message}\n\n{note}"

            result = await self.brain.think(
                brain_message, 
                thinking_callback=thinking_callback, 
                is_screen_share=is_screen_share,
                uploaded_files=self.uploaded_files,
                images=images
            )

            # Handle tool calls (possibly chained)
            max_iterations = getattr(config, "MAX_TOOL_ROUNDS", 25)  # bounded; the loop guard below catches repeats
            try:
                from core.brain import EFFORT_LEVELS
                if effort != "medium" and effort in EFFORT_LEVELS:
                    max_iterations = EFFORT_LEVELS[effort]["rounds"]
            except Exception:
                pass
            iteration = 0
            seen_calls: dict[str, int] = {}  # signature -> times requested (loop guard)
            duplicate_rounds = 0
            # Long tasks: the round limit is a checkpoint, not a wall. While the
            # model keeps making progress (the loop guard below catches it being
            # stuck), old tool output is trimmed and the work continues — up to
            # LONG_RUN_MAX_ROUNDS. Quick (low effort) and voice turns still stop.
            segment = max_iterations
            hard_cap = int(getattr(config, "LONG_RUN_MAX_ROUNDS", 400))
            if prun is not None:        # bounded by its time limit and cost cap instead
                hard_cap = max(hard_cap, 100_000)

            # The turn ends only when the work is done or the user has to
            # decide something — and in the app, that question is an
            # ask_user card, never a plain-text question that ends the turn
            # (and hands over half-finished files).
            redirects = 0
            cost_stopped = False
            # stuck patterns beyond exact repeats (core/stuck.py): first a nudge, then wrap up
            from core import stuck as _stuck
            stuck = _stuck.StuckDetector() if getattr(config, "STUCK_DETECTION", True) else None
            stuck_stop = False
            parked = None        # an approval saved for later (core/approvals.py)
            while True:
                while result["type"] == "tool_call":
                    if iteration >= max_iterations:
                        if voice or effort == "low" or max_iterations >= hard_cap:
                            break
                        max_iterations = min(hard_cap, max_iterations + segment)
                        self.brain.shrink_old_tool_output(keep=16)
                        log.info("Long task: continuing past %d tool rounds (cap %d)", iteration, max_iterations)
                    iteration += 1
                    if routed_fast and iteration >= 3 and getattr(self.brain, "_turn_model", None) == routed_fast:
                        self.brain.begin_turn(None)     # real work after all: back to the user's model
                        log.info("Router: turn needs more than a quick answer, back to %s", self.brain.model)
                    # the model sees how much of the turn is left (core/llm_request.py budget_line)
                    self.brain.turn_budget = (iteration, max_iterations,
                                              None if (voice or effort == "low") else hard_cap)

                    if ui and hasattr(ui, "add_thinking_step"):
                        skills = ", ".join([tc["name"] for tc in result["tool_calls"]])
                        ui.add_thinking_step(f"Accessing modules: {skills}")

                    round_had_new_call = False
                    tool_results = []
                    parked_ids: list[str] = []
                    planned: list[tuple[dict, dict | None]] = []   # (call, blocked-result or None)
                    for tool_call in result["tool_calls"]:
                        tool_name = tool_call["name"]
                        tool_args = tool_call["arguments"]

                        # ── LOOP GUARD: block identical repeated tool calls ──
                        try:
                            signature = f"{tool_name}:{json.dumps(tool_args, sort_keys=True, default=str)}"
                        except Exception:
                            signature = f"{tool_name}:{str(tool_args)}"
                        seen_calls[signature] = seen_calls.get(signature, 0) + 1
                        if seen_calls[signature] > 1:
                            log.warning("Duplicate tool call blocked: %s (attempt %d)", tool_name, seen_calls[signature])
                            if ui and hasattr(ui, "add_thinking_step"):
                                ui.add_thinking_step(f"Blocked repeated call to '{tool_name}' — reusing earlier result.")
                            planned.append((tool_call, {
                                "id": tool_call["id"],
                                "name": tool_name,
                                "content": (
                                    f"DUPLICATE CALL BLOCKED: you already executed '{tool_name}' with these exact "
                                    f"arguments in this request — the result is above in this conversation. "
                                    f"Do NOT call it again. Use the information you already have to complete "
                                    f"the user's actual task or give your final answer."
                                ),
                                "metadata": {}
                            }))
                            continue
                        round_had_new_call = True
                        planned.append((tool_call, None))

                    async def _run_call(tool_call: dict):
                        tool_name = tool_call["name"]
                        tool_args = tool_call["arguments"]
                        if ui:
                            ui.show_skill_execution(tool_name, tool_args)
                            if hasattr(ui, "tool_start"):
                                ui.tool_start(tool_name, tool_args)
                        await self._announce_skill_start(tool_name, tool_args)

                        async def skill_progress_callback(status):
                            if ui:
                                if hasattr(ui, "add_thinking_step"):
                                    ui.add_thinking_step(status)
                                if hasattr(ui, "set_status"):
                                    ui.set_status(status)
                            await self._speak_if_voice(self._short_status_for_voice(status))

                        skill_result = await self._execute_skill(tool_name, tool_args, progress_callback=skill_progress_callback)
                        await self._announce_skill_result(tool_name, tool_args, skill_result)
                        if ui and hasattr(ui, "tool_end"):
                            ui.tool_end(tool_name, tool_args, skill_result)
                        if ui and hasattr(ui, "add_thinking_step"):
                            ui.add_thinking_step(f"Module '{tool_name}' returned status: {'Success' if skill_result.success else 'Error'}")
                        return skill_result

                    def _finish_call(tool_call: dict, skill_result):
                        tool_name = tool_call["name"]
                        tool_args = tool_call["arguments"]
                        if skill_result.metadata.get("has_screenshot"):
                            screenshots.append({
                                "path": skill_result.metadata.get("screenshot_path", ""),
                                "image_base64": skill_result.metadata.get("image_base64", "")
                            })
                        untrusted = _perm.untrusted_source(tool_name, tool_args)
                        if untrusted:
                            _perm.mark_tainted(untrusted)
                        nonlocal_parked = (skill_result.metadata or {}).get("parked")
                        if nonlocal_parked:
                            parked_ids.append(nonlocal_parked)
                        if stuck is not None:
                            stuck.tool(tool_name, tool_args, skill_result.success, skill_result.to_string())
                        tool_results.append({
                            "id": tool_call["id"],
                            "name": tool_name,
                            "content": skill_result.to_string(),
                            "metadata": skill_result.metadata,
                            "untrusted": untrusted,
                        })
                        if journal_id:
                            try:
                                task_journal.step(journal_id, tool_name, skill_result.success,
                                                  _step_note(tool_name, tool_args, skill_result))
                            except Exception:
                                pass

                    # Read-only calls next to each other run at the same time
                    # (core/parallel_tools.py); everything else runs alone, in
                    # the order the model asked. Results keep that order.
                    from core import parallel_tools
                    can_batch = parallel_tools.enabled() and not voice
                    i = 0
                    from core import sessions as _sessions
                    while i < len(planned):
                        tool_call, blocked = planned[i]
                        if blocked is not None:
                            tool_results.append(blocked)
                            i += 1
                            continue
                        # the user wrote mid-turn (core/sessions.py steering): calls not
                        # started yet are skipped so the model reads the message first
                        if i > 0 and _sessions.steering_pending():
                            tool_results.append({"id": tool_call["id"], "name": tool_call["name"], "metadata": {},
                                                 "content": "SKIPPED: not run, to read the user's new message first. "
                                                            "Run it again only if it still makes sense."})
                            i += 1
                            continue
                        batch = [tool_call]
                        if can_batch and parallel_tools.is_safe(tool_call["name"], tool_call["arguments"]):
                            j = i + 1
                            while (j < len(planned) and planned[j][1] is None and len(batch) < parallel_tools.MAX_PARALLEL
                                   and parallel_tools.is_safe(planned[j][0]["name"], planned[j][0]["arguments"])):
                                batch.append(planned[j][0])
                                j += 1
                        if len(batch) == 1:
                            outcomes = [await _run_call(tool_call)]
                        else:
                            log.info("Running %d read-only tool calls at once: %s", len(batch),
                                     ", ".join(t["name"] for t in batch))
                            outcomes = await asyncio.gather(*(_run_call(t) for t in batch), return_exceptions=True)
                        for t, out in zip(batch, outcomes):
                            if isinstance(out, asyncio.CancelledError):
                                raise out
                            if isinstance(out, BaseException):
                                log.warning("Tool %s failed: %s", t["name"], out)
                                out = SkillResult(success=False, data="", error=f"{type(out).__name__}: {out}")
                            _finish_call(t, out)
                        i += len(batch)

                    # Persistent mode: a card waiting for the user doesn't end the turn; the
                    # answer comes back into it (core/persistent.py take_approval)
                    if parked_ids and prun is not None:
                        for tr in tool_results:
                            if (tr.get("metadata") or {}).get("parked"):
                                tr["content"] = (f"{tr['content']}\n\n[Persistent mode: this action is waiting for the "
                                                 "user's OK on its card. Don't repeat it or do it another way. Carry on "
                                                 "with authorised work that doesn't depend on it, or sleep; you'll be "
                                                 "woken with the result when they answer.]")
                        parked_ids = []
                    if prun is not None and prun.approved and tool_results:
                        tool_results[-1]["content"] = (f"{tool_results[-1]['content']}\n\n"
                                                       f"{await self._persistent_approvals(prun, ui)}")

                    # Messages the user sent meanwhile ride on the last tool result
                    if tool_results and not parked_ids:
                        steer = _sessions.take_steering()
                        if steer:
                            tool_results[-1]["content"] = (f"{tool_results[-1]['content']}\n\n"
                                                           f"{_sessions.steering_note(steer)}")
                            if ui and hasattr(ui, "add_thinking_step"):
                                ui.add_thinking_step("Reading your new message…")

                    # A card is waiting for the user: record the results, end the
                    # turn "waiting for your OK" and free the chat (core/approvals.py)
                    if parked_ids:
                        from core import approvals as _appr
                        await self.brain.process_tool_results(tool_results, ask_model=False)
                        rec = _appr.get(journal_id or (getattr(_turn, "chat_id", "") or ""), parked_ids[0]) or {}
                        parked = rec or {"label": "an action"}
                        result = {"type": "text", "content": _appr.parked_reply(parked)}
                        self.brain.conversation_history.append({"role": "assistant", "content": result["content"]})
                        break

                    # Stuck check: the note rides on the last tool result, so the
                    # model reads it before its next step
                    if stuck is not None and tool_results:
                        stuck.round_done()
                        reason = stuck.pattern()
                        if not reason and not voice and stuck.wants_llm_check():
                            is_loop, conf, analysis = await _stuck.llm_loop_check(
                                self.brain, user_message, self.brain.conversation_history)
                            stuck.llm_checked(conf)
                            if is_loop and conf >= _stuck.LLM_CONFIDENCE:
                                reason = analysis or "the recent steps repeat without progress"
                        if reason:
                            log.warning("Agent looks stuck (%d): %s", stuck.nudged + 1, reason)
                            if ui and hasattr(ui, "add_thinking_step"):
                                ui.add_thinking_step("Looks stuck, changing approach…" if not stuck.nudged
                                                     else "Still stuck, wrapping up with what's done…")
                            last = tool_results[-1]
                            if not stuck.nudged:
                                last["content"] = f"{last['content']}\n\n{_stuck.nudge_note(reason)}"
                            else:
                                stuck_stop = True
                                last["content"] = (f"{last['content']}\n\n[CantoWork: still stuck ({reason}). Stop "
                                                   "calling tools now: tell the user what you finished, what "
                                                   "blocks you, and what you'd need to go on.]")
                            stuck.nudged += 1

                    # Persistent mode: time limit, cost cap or "Put to sleep" → finish the
                    # step in hand and wrap up (a few rounds at most)
                    p_reason = ""
                    if prun is not None and tool_results:
                        prun.note_run(_turn)
                        p_reason = prun.limit_reason()
                        if p_reason and prun.wrap_rounds < 0:
                            prun.wrap_rounds = 0
                            tool_results[-1]["content"] = f"{tool_results[-1]['content']}\n\n{prun.wrap_note(p_reason)}"
                            if ui and hasattr(ui, "add_thinking_step"):
                                ui.add_thinking_step("Wrapping up the persistent task…")
                        elif p_reason:
                            prun.wrap_rounds += 1

                    # Feed all results back to Brain at once
                    if ui and hasattr(ui, "add_thinking_step"):
                        ui.add_thinking_step("Synthesizing final response...")
                    result = await self.brain.process_tool_results(tool_results)
                    if stuck_stop:
                        break
                    if p_reason and prun.wrap_rounds >= persistent_mod.WRAP_ROUNDS:
                        break

                    if ui and hasattr(ui, "add_thinking_step"):
                        ui.add_thinking_step("Finalizing transmission...")

                    # Optional spending cap per request (Settings / config
                    # TURN_COST_LIMIT_USD; 0 = off), from the usage ledger.
                    if (prun is None and result["type"] == "tool_call" and getattr(_turn, "id", "")
                            and self._over_cost_limit(_turn.id)):
                        cost_stopped = True
                        break

                    # Two rounds in a row of nothing but duplicates = model is stuck
                    if round_had_new_call:
                        duplicate_rounds = 0
                    else:
                        duplicate_rounds += 1
                        if duplicate_rounds >= 2:
                            log.warning("Model stuck repeating identical tool calls â€” forcing final answer.")
                            break

                if result["type"] == "tool_call":
                    # Loop halted (max iterations or stuck repeating) â€” salvage the
                    # work done so far instead of throwing it away.
                    log.warning("Tool loop halted after %d iterations â€” forcing final synthesis.", iteration)
                    if ui and hasattr(ui, "add_thinking_step"):
                        ui.add_thinking_step("Wrapping up with the results gathered so far...")
                    result = await self.brain.force_final_answer()

                if parked:
                    break
                if not cost_stopped and not stuck_stop:
                    from core import sessions as _sessions
                    steer = _sessions.take_steering()
                    if steer:
                        if ui and hasattr(ui, "add_thinking_step"):
                            ui.add_thinking_step("Reading your new message…")
                        result = await self.brain.continue_turn(_sessions.steering_note(steer), role="user")
                        continue
                p_idle = prun is not None and persistent_mod.is_idle_reply(result.get("content") or "")
                if redirects < 3 and not cost_stopped and not p_idle:
                    note = self._final_check(result.get("content") or "", user_message, voice, interactive,
                                             effort, journal_id, worked=iteration > 0)
                    if not note and not self._verified:
                        note = await self._verify_work(result.get("content") or "", user_message, voice,
                                                       effort, iteration, journal_id)
                    if note:
                        redirects += 1
                        if stuck is not None:
                            stuck.text(result.get("content") or "")
                        # a bracketed user-role note: free models follow it far more
                        # reliably than a trailing system message
                        result = await self.brain.continue_turn(note, role="user")
                        continue      # tool calls run; a new text reply is checked again
                # goal mode: a judge scores the work against the objective
                if (goal_obj is not None and not cost_stopped and not stuck_stop
                        and not getattr(self.brain, "model_failed", False)):
                    from core import verify as _verify
                    if ui and hasattr(ui, "add_thinking_step"):
                        ui.add_thinking_step("Checking the work against the goal…")
                    verdict = await goal_obj.judge(self.brain, _verify.steps_from(_turn, journal_id),
                                                   _verify.turn_files(_turn), result.get("content") or "")
                    log.info("Goal check %d: score=%s done=%s missing=%s", goal_obj.checks, verdict.get("score"),
                             goal_obj.done, verdict.get("missing"))
                    if ui and hasattr(ui, "add_thinking_step") and verdict.get("score") is not None:
                        ui.add_thinking_step(f"Goal check {goal_obj.checks}: about {int(verdict['score'] * 100)}% done"
                                             + ("" if goal_obj.done else " — continuing with what's missing"))
                    if goal_obj.can_retry():
                        result = await self.brain.continue_turn(goal_obj.continue_note(verdict), role="user")
                        continue
                # Persistent mode: deliver this answer, then wake again (or rest until
                # something happens) instead of ending the turn
                if prun is not None and not getattr(self.brain, "model_failed", False):
                    nxt = await self._persistent_next(prun, result, iteration, ui, stuck_stop)
                    if nxt is not None:
                        result = nxt
                        redirects = 0
                        stuck_stop = False
                        if stuck is not None:
                            stuck = _stuck.StuckDetector()
                        continue
                break

            response_text = result.get("content")
            if prun is not None:
                response_text = self._persistent_final(prun, response_text or "")
            if persistent_note and (response_text or "").strip():
                response_text += persistent_note
            if cost_stopped and (response_text or "").strip():
                response_text += self._cost_limit_note()
            if goal_obj is not None and goal_obj.checks and (response_text or "").strip():
                response_text += goal_obj.status_line()
            if self._verify_pending and (response_text or "").strip():
                response_text = await self._recheck_work(response_text)
            if not (response_text or "").strip():
                response_text = ("I couldn't get an answer out of the AI models for this step (they returned "
                                 "nothing). Your request and the work so far are saved — send **continue** "
                                 "and I'll pick it up from here, or switch the model in Settings.")
            elif getattr(self.brain, "model_failed", False):
                # every model failed for good (after waiting): say so plainly
                # and keep the task open so "continue" resumes it
                if journal_id and iteration:
                    response_text += ("\n\nThe work done so far is saved — send **continue** when the models are "
                                      "available again and I'll carry on from where this stopped.")
            else:
                # a capped task, a goal the judge hasn't passed, or one waiting on a
                # parked approval stays open
                finished_ok = not cost_stopped and not parked and (goal_obj is None or goal_obj.done)

            # Pass screenshots to UI if available
            if ui and screenshots:
                if hasattr(ui, "display_screenshots"):
                    ui.display_screenshots(screenshots)

            return response_text

        except asyncio.CancelledError:
            if journal_id:     # Stop pressed: the task is paused, not lost
                try:
                    task_journal.finish(journal_id, "paused", "Stopped by the user.")
                except Exception:
                    pass
            raise
        except Exception as e:
            log.exception("Processing error: %s", e)
            if ui and hasattr(ui, "add_thinking_step"):
                ui.add_thinking_step(f"Error: {str(e)[:80]}")
            if journal_id:
                try:
                    task_journal.finish(journal_id, "interrupted", f"Stopped by an error: {str(e)[:300]}")
                except Exception:
                    pass
            return (f"The task stopped because of an unexpected error ({str(e)[:200]}). Nothing is lost: the "
                    "request and the progress are saved — send **continue** to pick it up from here.")
        finally:
            if journal_id and finished_ok:
                try:
                    task_journal.finish(journal_id, "done")
                except Exception:
                    pass
            elif journal_id:
                try:
                    st = task_journal.load(journal_id) or {}
                    if st.get("status") == "running":
                        task_journal.finish(journal_id, "interrupted", "The answer didn't come through.")
                except Exception:
                    pass
            try:     # the run log names the run after what was asked (core/changes.py)
                from core import changes
                if _turn is not None:
                    changes.set_run_title(_turn.id, " ".join(user_message.split())[:120])
                elif unattended:
                    changes.set_run_title("auto-" + time.strftime("%Y%m%d-%H%M"), " ".join(user_message.split())[:120])
            except Exception:
                pass
            self.brain.hidden_tools = None
            self.brain.pinned_fn = None
            self._screen_goal = ""
            self._screen_done = None
            if prun is not None:
                persistent_mod.end(prun, "error" if getattr(self.brain, "model_failed", False) else "")
            self.brain.persistent_on = False
            self._unattended = False
            # Background learning (core/learning.py): after real work or a
            # correction, a helper model saves facts / improves a skill.
            # Never from a turn that read outside content or came from someone else.
            try:
                from core import learning
                from core.engine import trust as _trust
                n_calls = sum(1 for st in (getattr(_turn, "steps", None) or []) if st.get("kind") == "tool")
                if (finished_ok and not voice and not unattended
                        and learning.should_review(n_calls, user_message, _perm.tainted(), _trust.is_owner())):
                    asyncio.get_running_loop().create_task(learning.review(
                        self.brain, list(self.brain.conversation_history),
                        getattr(_turn, "chat_id", "") or "", getattr(_turn, "id", "") or ""))
            except Exception as e:
                log.debug("learning review not started: %s", e)
            _perm.end_taint(_taint_token)
            # Keep context bounded on EVERY entry path (HUD/WebSocket included —
            # unbounded history is what caused persistent 400 'Bad Request' loops).
            # Older turns are summarised, not dropped (brain.trim_history).
            try:
                self.brain.end_turn()
            except Exception:
                pass
            try:
                self.brain.trim_history(max_messages=60)
            except Exception:
                pass

    def _final_check(self, text: str, user_message: str, voice: bool, interactive: bool,
                     effort: str, journal_id: str, worked: bool = True) -> str:
        """Looks at the reply the turn is about to end with. Returns a note
        that sends the agent back for one more pass ('' = the reply can go)."""
        # 1. a question in plain text that should have been an ask_user card.
        # Only once the turn has done work: in a conversation ("Hi" → "How can
        # I help?") a plain question is the right answer, and forcing a card
        # there left the chat waiting on a pointless question.
        if worked and self._asks_in_text(text, voice):
            log.info("Final reply asks the user in plain text — redirecting to ask_user / finishing.")
            return _ASK_IN_CARD_NOTE
        if voice:
            return ""
        from core import canto_ui, turn_router
        # 2. interactive answers: asked for but missing, or a block that won't draw
        if interactive:
            bad = canto_ui.problems(text)
            if bad:
                log.info("canto-ui block problems: %s — asking for a fix.", "; ".join(bad))
                return ("[CantoWork: the interactive part of your reply can't be drawn: " + "; ".join(bad[:3]) +
                        ". Send the complete reply again with valid canto-ui JSON (double quotes, no comments, "
                        "no trailing commas, a known type, closed with ```). Don't call tools for this.]")
            if turn_router.asked_for_ui(user_message) and not canto_ui.has_blocks(text):
                log.info("User asked for an interactive answer and got plain text — asking for the block.")
                return ("[CantoWork: the user asked for an interactive answer, but your reply has no canto-ui "
                        "block. Send the complete reply again with at least one ```canto-ui block (JSON) — it is "
                        "written in your reply text, it is NOT a tool, plugin or connector, so don't call tools, "
                        "search for it or ask to connect anything.]")
            # Suited to visuals (research, plans, comparisons, numbers) but a
            # long wall of text came back: one pass to add the right parts.
            hint = turn_router.ui_hint(user_message)
            if (hint and not getattr(self, "_ui_nudged", False) and len(text) > 900
                    and not canto_ui.has_blocks(text) and effort != "low"):
                self._ui_nudged = True
                log.info("Reply suits interactive parts but has none — one pass to add them.")
                return ("[CantoWork: this answer would be much clearer with interactive parts in the app. Send the "
                        "complete reply again — same content and facts, nothing new invented — with 1-2 ```canto-ui "
                        "blocks where they help (" + hint.split("consider ", 1)[-1].split(" (```")[0] + "). "
                        "Use only figures you actually found; keep the explanation in text around them.]")
        # 3. stopped mid-task: open steps in the plan, or "next I'll …" and nothing done
        if effort != "low" and journal_id:
            from core import task_journal
            open_steps = task_journal.open_steps(journal_id)
            n = getattr(self, "_keep_going_rounds", 0)
            if open_steps and n < 2 and not _has_open_question(text):
                self._keep_going_rounds = n + 1
                return ("[CantoWork: your task list still has unfinished steps: " + "; ".join(open_steps[:6]) +
                        ". Carry on with them now (tools as needed), or mark steps that no longer apply as "
                        "cancelled with todo — then give the final answer.]")
            if _PROMISE_RE.search(text[-400:]) and n < 2:
                self._keep_going_rounds = n + 1
                return ("[CantoWork: your reply says what you will do next but stops there. Don't describe the "
                        "next step — do it now with the right tool, and keep going until the task is done.]")
        return ""


    async def _verify_work(self, text: str, user_message: str, voice: bool, effort: str,
                           iteration: int, journal_id: str = "") -> str:
        """Check the work before the turn says it's done (core/verify.py): the
        files it made open, the links in the answer load, and — for real
        tasks — a short review of the request against the answer. Returns a
        fix note for one more pass, or '' when it can go."""
        if (voice or iteration == 0 or effort == "low" or not getattr(config, "VERIFY_WORK", True)
                or getattr(self.brain, "model_failed", False) or not (text or "").strip()):
            return ""
        from core import activity, verify
        turn = activity.current()
        has_files = bool(getattr(turn, "files", None))
        do_review = bool(getattr(config, "VERIFY_REVIEW", True)) and (iteration >= 3 or has_files)
        if not (has_files or verify.links_in(text) or do_review):
            return ""
        self._verified = True
        step = turn.add({"kind": "tool", "tool": "verify_work", "label": "Checking the work",
                         "icon": "check"}) if turn is not None else None

        async def review_fn(messages):
            msg = await self.brain._completion_with_fallback(messages, use_tools=False, max_tokens=700,
                                                             temperature=0)
            return msg.content or ""
        try:
            res = await verify.check(text, user_message, turn, review_fn if do_review else None, do_review,
                                     journal_id)
        except Exception as e:
            log.warning("Work check failed: %s", e)
            if step:
                turn.update(step["id"], status="done", label="Couldn't run the work check")
            return ""
        log.info("Work check: %s", verify.summary_label(res))
        if step:
            turn.update(step["id"], status="error" if res["problems"] else "done",
                        label=verify.summary_label(res), detail="; ".join(res["problems"])[:300])
        if res["problems"]:
            self._verify_pending = True
            return verify.fix_note(res["problems"])
        return ""

    async def _recheck_work(self, text: str) -> str:
        """After the fix round: the free checks again (files, links). What still
        fails is added to the answer in plain words."""
        self._verify_pending = False
        from core import activity, verify
        turn = activity.current()
        try:
            res = await verify.check(text, "", turn, None, False)
        except Exception as e:
            log.warning("Work recheck failed: %s", e)
            return text
        if turn is not None:
            turn.add({"kind": "tool", "tool": "verify_work", "icon": "check",
                      "status": "error" if res["problems"] else "done",
                      "label": ("Rechecked: " + (f"{len(res['problems'])} still not right" if res["problems"]
                                                 else "fixed"))})
        if res["problems"]:
            return text + verify.leftover_note(res["problems"])
        return text

    def _over_cost_limit(self, run_id: str) -> bool:
        """True when this request has spent more than the per-request cap
        (config / Settings TURN_COST_LIMIT_USD; 0 or unset = no cap)."""
        try:
            limit = float(os.getenv("TURN_COST_LIMIT_USD") or getattr(config, "TURN_COST_LIMIT_USD", 0) or 0)
        except (TypeError, ValueError):
            limit = 0.0
        if limit <= 0:
            return False
        from core import usage
        s = usage.run_summary(run_id)
        if s and s["cost"] > limit:
            log.warning("Cost cap reached: $%.4f spent, limit $%.2f — wrapping up.", s["cost"], limit)
            self._cost_spent = s["cost"]
            return True
        return False

    # ── Persistent mode (core/persistent.py) ─────────────────────────────
    def _persistent_start(self, journal_id: str, turn, voice: bool, unattended: bool):
        """Start a Persistent run for this turn. Returns (run, "") or (None, a
        note saying why it runs at Ultra instead)."""
        if not persistent_mod.enabled():
            return None, ""
        if voice or unattended or not journal_id or turn is None:
            return None, ""          # app chats only: it needs a chat to post into
        model = getattr(self.brain, "_turn_model", None) or self.brain.model
        if not persistent_mod.eligible(model):
            return None, ("\n\n---\n∞ Persistent mode needs a model that can work unattended for hours, and "
                          f"**{model}** is a free test model, so this ran at Ultra instead. Pick a stronger model "
                          "in Settings to use Persistent mode.")
        opts = getattr(self.brain, "persistent_opts", None) or {}
        resume = opts.get("resume") if isinstance(opts.get("resume"), dict) else None
        cap = opts.get("cap")
        try:
            cap = float(cap) if cap not in (None, "") else None
        except (TypeError, ValueError):
            cap = None
        run = persistent_mod.start(journal_id, turn, str(opts.get("budget") or ""), cap, resume=resume)
        self.brain.persistent_on = True
        prev = self.brain.pinned_fn

        def pinned(prev=prev, run=run):
            parts = [run.pinned()]
            if prev:
                try:
                    parts.append(prev() or "")
                except Exception:
                    pass
            return "\n\n".join(p for p in parts if p)
        self.brain.pinned_fn = pinned
        return run, ""

    async def _persistent_approvals(self, run, ui) -> str:
        """Cards answered while the turn ran: run the approved calls exactly as
        saved (core/approvals.py) and tell the model."""
        from core import approvals
        notes = []
        while run.approved:
            rec, ok, allow_all = run.approved.pop(0)
            try:
                notes.append(await approvals.run_answered(rec, ok, allow_all, self, ui))
            except Exception as e:
                log.warning("persistent approval failed: %s", e)
                notes.append(f"[CantoWork: running the approved action '{rec.get('label', '')}' failed: {e}]")
        return "\n\n".join(notes)

    async def _persistent_next(self, run, result: dict, iteration: int, ui, stuck_stop: bool):
        """After an answer in Persistent mode: deliver it, rest or wait as the
        situation needs, then wake the model again. None = the run is over."""
        from core import sessions as _sessions
        text = result.get("content") or ""
        idle_reply = persistent_mod.is_idle_reply(text)
        worked = iteration > run.iter_at_wake
        answered_user = getattr(run, "last_wake_steer", False) or run.wakes == 0
        if run.limit_reason():
            return None
        shown = False
        if not idle_reply:
            shown = await run.deliver(persistent_mod.strip_idle(text))
        run.last_delivered = True
        if run.limit_reason():
            return None
        # how long to rest before the next wake-up
        if idle_reply or stuck_stop or (run.wakes and not worked and not answered_user):
            run.recheck_streak = 0
            why = await run.wait(max(0.0, run.remaining()), idle=True)      # until something happens
        elif run.wakes and not shown and not answered_user:
            run.recheck_streak += 1                                          # re-checked, nothing new: back off
            why = await run.wait(run.recheck_wait())
        else:
            run.recheck_streak = 0
            why = "time"
        if why in ("stop", "deadline") or run.limit_reason():
            return None
        notes = []
        if run.approved:
            notes.append(await self._persistent_approvals(run, ui))
        steer = _sessions.take_steering()
        if steer:
            run.renew()
            self._verified = False          # a new request: check-before-done applies to its answer
        else:
            self._verified = True           # follow-ups aren't re-reviewed each time
        # a long run: keep the context bounded at this clean boundary
        try:
            self.brain.shrink_old_tool_output(keep=16)
            self.brain.trim_history(max_messages=60)
        except Exception as e:
            log.debug("persistent trim skipped: %s", e)
        run.iter_at_wake = iteration
        run.last_wake_steer = bool(steer)
        run.idle = False
        run.wrap_rounds = -1
        note = run.wake_note(steer)
        if notes:
            note = "\n\n".join(notes + [note])
        run.status()
        run.save()
        if ui and hasattr(ui, "add_thinking_step"):
            ui.add_thinking_step("Reading your new message…" if steer else "Checking on the follow-ups…")
        return await self.brain.continue_turn(note, role="user")

    def _persistent_final(self, run, text: str) -> str:
        """The reply that ends a Persistent turn: the wrap-up, or (when the
        last answer already went out) a short closing line."""
        text = persistent_mod.strip_idle(text)
        delivered = run.delivered[-1] if run.delivered else ""
        if not text or (delivered and persistent_mod._similar(text, delivered)) or run.last_delivered and text == delivered:
            return run.closing_line()
        if run.limit_reason():
            return f"{text}\n\n---\n{run.closing_line()}"
        return text

    def _cost_limit_note(self) -> str:
        try:
            limit = float(os.getenv("TURN_COST_LIMIT_USD") or getattr(config, "TURN_COST_LIMIT_USD", 0) or 0)
        except (TypeError, ValueError):
            limit = 0.0
        return (f"\n\nI stopped here because this request reached its spending cap "
                f"(${getattr(self, '_cost_spent', 0):.2f} of ${limit:.2f}). The work so far is saved: send "
                f"**continue** to carry on, or raise the cap in Settings.")

    def _asks_in_text(self, text: str, voice: bool = False) -> bool:
        """Does this final reply stop to ask the user something that should
        have been an ask_user card? Only for app chats (cards can't show in
        voice or WhatsApp/Discord/Telegram), and polite closers don't count."""
        if voice or "ask_user" not in (self.skills or {}):
            return False
        from core import activity
        turn = activity.current()
        if turn is None or not turn.chat_id or getattr(turn, "remote", ""):
            return False
        return _has_open_question(text)

    async def _execute_skill(self, skill_name: str, arguments: dict, progress_callback=None) -> SkillResult:
        """Execute a skill by name with the given arguments."""
        # Internal brain tools (handled by Brain, logic already executed in brain.think)
        if skill_name in ("remember_fact", "remember_routine", "set_user_name"):
            return SkillResult(success=True, data="Action complete. I've updated my internal records.")

        # Load held-back tools (core/tool_search.py)
        if skill_name == "find_tools":
            from core import tool_search
            deferred = self.brain.deferred_tools()
            names = arguments.get("names") or []
            if isinstance(names, str):
                names = [n.strip() for n in names.split(",")]
            picked = [t for t in deferred if tool_search.name_of(t) in names]
            query = str(arguments.get("query") or "").strip()
            if query:
                picked += [t for t in tool_search.search(query, deferred) if t not in picked]
            if not picked:
                return SkillResult(success=False, data="", error=(
                    "No held-back tool matches. Tools still available to load: "
                    + ", ".join(tool_search.name_of(t) for t in deferred) + ". Your other tools are already loaded."))
            self.brain.load_tools([tool_search.name_of(t) for t in picked])
            lines = [f"- {tool_search.name_of(t)}: {(t['function'].get('description') or '')[:220]}" for t in picked]
            return SkillResult(success=True, data="Loaded, callable now:\n" + "\n".join(lines))

        # Semantic search over the long-term memory (Mem0 layer)
        if skill_name == "search_memory":
            query = str(arguments.get("query", "")).strip()
            deep = bool(arguments.get("deep", False))
            if not query:
                return SkillResult(success=False, data="", error="search_memory requires a 'query'.")
            # facts (Mem0) + the library: meetings, email, leads, notebooks, files (core/knowledge.py)
            kinds = arguments.get("sources") or []
            if isinstance(kinds, str):
                kinds = [kinds]
            since, until = arguments.get("since"), arguments.get("until")

            async def _library():
                try:
                    from core.knowledge import library
                    return await asyncio.to_thread(library.recall_text, query, kinds=kinds, since=since,
                                                   until=until, k=12 if deep else 8)
                except Exception as e:
                    log.warning("Library search failed: %s", e)
                    return ""

            async def _facts():
                if kinds or since or until:      # a library-only question
                    return []
                return await asyncio.to_thread(self.brain.memory.search_semantic, query, deep)

            hits, lib = await asyncio.gather(_facts(), _library())
            parts = []
            if hits:
                parts.append("Remembered facts:\n- " + "\n- ".join(hits))
            if lib:
                parts.append(lib)
                # emails, transcripts and files were written by others: later sends in this turn get the taint note
                from core import permissions as _perm
                _perm.mark_tainted("your library (emails, meetings, files)")
            if parts:
                return SkillResult(success=True, data="\n\n".join(parts))
            return SkillResult(success=True, data="Nothing in memory or the library matched that query"
                               + (" in that time range." if since or until else "."))

        # Future commitments — remember to act when a time/condition is met
        if skill_name == "commit_future_action":
            action = str(arguments.get("action") or "create").lower().strip()
            watcher = getattr(self, "commitments", None)
            if watcher is None:
                return SkillResult(success=False, data="", error="Commitment engine not available.")
            try:
                if action == "list":
                    rows = watcher.list_view()
                    if not rows:
                        return SkillResult(success=True, data="No commitments are currently tracked.")
                    lines = [f"{i + 1}. [{r['status']}] {r['action']} — {r['trigger']} (id: {r['id'][:8]})"
                             for i, r in enumerate(rows)]
                    return SkillResult(success=True, data="Tracked commitments:\n" + "\n".join(lines))
                if action == "cancel":
                    target = str(arguments.get("commitment_id") or arguments.get("id") or "").strip()
                    match = watcher.get(target)
                    if not match and target:
                        # Match by partial id or action text
                        low = target.lower()
                        match = next((c for c in watcher.list_active()
                                      if c["id"].startswith(low)
                                      or low in c.get("action", "").lower()), None)
                    if not match:
                        return SkillResult(success=False, data="", error="No matching commitment found.")
                    watcher.cancel(match["id"])
                    return SkillResult(success=True,
                                       data=f"Cancelled commitment: {watcher.describe(match)}")
                # create (default) — normalise the flat tool args into the
                # structured spec the watcher expects.
                spec = dict(arguments)
                if not spec.get("trigger"):
                    ttype = str(spec.get("trigger_type") or "time").lower()
                    if ttype == "condition":
                        checker = str(arguments.get("checker") or "semantic").lower()
                        params = {}
                        for key in ("path", "percent", "url", "text", "symbol",
                                    "currency", "price", "start", "end"):
                            if arguments.get(key) not in (None, ""):
                                params[key] = arguments[key]
                        if arguments.get("process_name"):
                            params["name"] = arguments["process_name"]
                        spec["trigger"] = {
                            "type": "condition",
                            "checker": checker,
                            "params": params,
                            "description": str(arguments.get("condition")
                                               or arguments.get("condition_text") or ""),
                        }
                    elif ttype == "cron":
                        spec["trigger"] = {
                            "type": "cron",
                            "frequency": str(arguments.get("frequency") or "daily").lower(),
                            "at": str(arguments.get("at_time") or arguments.get("at") or "09:00"),
                            "weekday": int(arguments.get("weekday") or 0),
                            "day_of_month": int(arguments.get("day_of_month") or 1),
                            "interval_minutes": int(arguments.get("interval_minutes") or 60),
                        }
                commitment = watcher.create(spec)
                return SkillResult(
                    success=True,
                    data=f"Commitment stored — I will act when the trigger is met: "
                         f"{watcher.describe(commitment)} (id: {commitment['id'][:8]})")
            except ValueError as e:
                return SkillResult(success=False, data="", error=str(e))
            except Exception as e:
                log.error(f"commit_future_action failed: {e}")
                return SkillResult(success=False, data="", error=f"Could not store the commitment: {e}")

        # Special handling for list_reminders
        if skill_name == "list_reminders":
            reminder_skill = self.skills.get("set_reminder")
            if reminder_skill and isinstance(reminder_skill, ReminderSkill):
                return await reminder_skill.list_reminders()
            return SkillResult(success=False, data="", error="Reminder skill not available.")

        if getattr(self, "_unattended", False) and skill_name in DESKTOP_TOOLS:
            log.warning("Blocked desktop tool %s in an unattended run.", skill_name)
            return SkillResult(success=False, data="", error=(
                f"'{skill_name}' isn't available in scheduled/background runs — nobody is at the PC and it would "
                "open a window on their desktop. Use default_web_search instead (action='visit' with the URL to "
                "read a page, 'search' for results, 'research' for deep multi-source work)."))

        # Reading a page is web search's job. A browser_use task that only
        # opens a URL and reads/extracts from it is served by
        # default_web_search 'visit' (no window, seconds instead of minutes);
        # the browser is kept for clicking, typing, logging in, forms.
        if skill_name == "browser_use" and "default_web_search" in self.skills:
            url = _read_only_browse(arguments)
            if url:
                log.info("browser_use only reads %s — using default_web_search visit instead.", url)
                visit = await self._execute_skill("default_web_search", {"action": "visit", "query": url},
                                                  progress_callback)
                if visit.success and len(str(visit.data or "")) > 400:
                    visit.data = ("(Read with default_web_search 'visit' instead of opening a browser — the task "
                                  "only needed the page's content.)\n\n" + str(visit.data))
                    return visit

        # Screen jobs sent to the wrong tool, and the old browser tools: computer control does them
        redirected = await self._redirect_to_computer_control(skill_name, arguments, progress_callback)
        if redirected is not None:
            return redirected

        skill = self.skills.get(skill_name)

        if skill is None:
            log.warning("Unknown skill requested: %s", skill_name)
            return SkillResult(
                success=False,
                data="",
                error=f"Skill '{skill_name}' is not available.",
            )

        try:
            log.info("[bold magenta]>> Executing skill:[/bold magenta] %s", skill_name)
            # Sanitise arguments â€” coerce numeric strings to numbers
            arguments = self._sanitise_arguments(skill, arguments)

            # Sending, posting, running commands, deleting … need the user's
            # OK unless they turned on Full access (core/permissions.py).
            from core import permissions
            blocked = await permissions.gate(skill_name, arguments)
            if blocked is not None:
                return blocked
            # {{wallet:NAME}} → the secret, only now that the call is approved (core/wallet.py)
            from core import wallet
            journal_args = arguments            # the run log keeps the {{wallet:NAME}} form
            if wallet.deep_placeholders(arguments):
                try:
                    arguments = wallet.deep_fill(arguments)
                except wallet.WalletError as e:
                    return SkillResult(success=False, data="", error=str(e))

            # Check if skill has a custom timeout (e.g. for slow external services or camera initialization)
            timeout = getattr(skill, "timeout", 30.0)
            # Run log: note what this call changes so the user can see and undo it (core/changes.py)
            from core import changes
            change_ctx = changes.before(skill_name, journal_args,
                                        {"run_id": "auto-" + time.strftime("%Y%m%d-%H%M"), "chat_id": "",
                                         "source": "automation"} if getattr(self, "_unattended", False) else None)
            # Things there is one of (desktop input, the visible browser, webcam,
            # screen): with chats running side by side, one tool at a time (core/resources.py)
            from core import resources
            res = resources.needed(skill_name)
            if res and resources.busy_with(res) and progress_callback:
                try:
                    await progress_callback(f"Waiting for the {res}: another task is using it…")
                except Exception:
                    pass
            async with resources.hold(res, getattr(getattr(self, "brain", None), "_session_key", "") or "main"):
                result = await asyncio.wait_for(
                    skill.execute(progress_callback=progress_callback, **arguments),
                    timeout=timeout
                )
            changes.after(change_ctx, result)
            return _mask_result(result)
        except asyncio.TimeoutError:
            log.error("[red]Skill execution timed out:[/red] %s", skill_name)
            timeout = getattr(skill, "timeout", 30.0)
            return SkillResult(
                success=False,
                data="",
                error=f"The module '{skill_name}' timed out after {timeout} seconds. The service might be slow or unreachable."
            )
        except Exception as e:
            log.error("[red]Skill execution error (%s):[/red] %s", skill_name, str(e))
            return SkillResult(
                success=False,
                data="",
                error=f"Skill '{skill_name}' failed: {str(e)}",
            )

    _last_voice_status_time = 0.0  # Class-level rate limiter for voice status

    async def _speak_if_voice(self, text: str):
        """Speak a short voice status without blocking the GUI or skill execution.
        Rate-limited to avoid flooding the Gemini session with context-inflating turns.
        """
        import time as _time
        if not text:
            return
        if not getattr(self.voice, "ws", None) or not getattr(self.voice, "is_listening", False):
            return
        # Rate-limit: max one status message every 8 seconds
        now = _time.monotonic()
        if now - CantoOrchestrator._last_voice_status_time < 8:
            return
        CantoOrchestrator._last_voice_status_time = now
        text = " ".join(str(text).split())
        if len(text) > 260:
            text = text[:257].rstrip() + "..."
        asyncio.create_task(self.voice.speak(text))

    async def get_reminder_brief(self) -> str:
        """Return a short read-only reminder summary for proactive startup."""
        result = await self._execute_skill("list_reminders", {})
        if not result.success:
            return "I could not check reminders right now."
        count = result.metadata.get("count", 0)
        if count:
            return f"You have {count} active reminder{'s' if count != 1 else ''}."
        return "No active reminders."

    async def _announce_skill_start(self, skill_name: str, arguments: dict):
        if skill_name == "open_app":
            app_name = arguments.get("app_name", "that application")
            await self._speak_if_voice(f"Opening {app_name} now.")
        elif skill_name == "default_web_search":
            query = arguments.get("query", "")
            await self._speak_if_voice(f"Searching quickly for {query}.")
        elif skill_name == "browser_use":
            await self._speak_if_voice("Opening the browser so I can show you directly.")
        elif skill_name == "system_control":
            await self._speak_if_voice("Checking the system now.")
        elif skill_name == "set_reminder":
            await self._speak_if_voice("Setting that reminder now.")

    async def _announce_skill_result(self, skill_name: str, arguments: dict, result: SkillResult):
        if not result.success:
            await self._speak_if_voice(f"That step hit a problem: {result.error}")
            return

        if skill_name == "default_web_search":
            headline = self._extract_first_search_headline(result.data)
            if headline:
                await self._speak_if_voice(f"I found a relevant trend signal: {headline}. I am using that to guide the next step.")
            else:
                await self._speak_if_voice("Search complete. I have enough context to continue.")
        elif skill_name == "open_app":
            await self._speak_if_voice(f"{arguments.get('app_name', 'The application')} is open.")

    def _extract_first_search_headline(self, data: str) -> str:
        for line in str(data).splitlines():
            clean = line.strip()
            if clean[:2].isdigit() and ". " in clean:
                return clean.split(". ", 1)[1][:160]
            if clean.startswith("1. "):
                return clean[3:163]
        return ""

    def _short_status_for_voice(self, status: str) -> str:
        if not status:
            return ""
        lowered = status.lower()
        if "performing" in lowered or "search" in lowered or "scraping" in lowered:
            return status
        return ""

    def _sanitise_arguments(self, skill, arguments: dict) -> dict:
        """Coerce string-typed numeric arguments to int/float based on skill schema."""
        try:
            tool_def = skill.get_tool_definition()
            props = tool_def.get("function", {}).get("parameters", {}).get("properties", {})
            sanitised = dict(arguments)
            for key, val in arguments.items():
                schema_type = props.get(key, {}).get("type", "")
                if schema_type in ("integer", "number") and isinstance(val, str):
                    try:
                        sanitised[key] = int(val) if schema_type == "integer" else float(val)
                        log.debug("Sanitised arg '%s': strâ†’%s", key, schema_type)
                    except (ValueError, TypeError):
                        pass  # Leave as-is, let the skill handle it
                elif schema_type == "boolean" and isinstance(val, str):
                    sanitised[key] = val.lower() in ("true", "1", "yes")
            return sanitised
        except Exception:
            return arguments  # Safe fallback â€” never break on sanitisation

    async def _proactive_startup_check(self, ui=None):
        """
        Analyze current context and procedural memory to suggest routines.
        """
        log.info("[bold yellow]Running proactive context analysis...[/bold yellow]")
        try:
            proposal = self.proactive.build_startup_proposal()
            if not proposal:
                return

            self.pending_routine = proposal.routine
            self.pending_routine_message = proposal.message
            log.info("Startup routine proposal: %s", proposal.message)
        except Exception as e:
            log.error(f"Proactive check failed: {e}")

    async def _handle_pending_routine_reply(self, user_message: str, ui=None) -> str | None:
        """Intercept direct replies to a startup routine proposal."""
        if not self.pending_routine:
            return None

        if self.proactive.is_decline(user_message):
            routine_name = self.pending_routine.get("name", "routine")
            self.pending_routine = None
            self.pending_routine_message = ""
            return f"Skipped {routine_name}. I will stay ready for your next directive."

        if not self.proactive.is_affirmative(user_message, self.pending_routine):
            return None

        routine = self.pending_routine
        self.pending_routine = None
        self.pending_routine_message = ""
        if ui and hasattr(ui, "add_thinking_step"):
            ui.add_thinking_step(f"Confirmed routine: {routine.get('name', 'routine')}")
        return await self.proactive.run_routine(routine, ui)

    async def _shutdown(self):
        """Graceful shutdown — cleanup all modules."""
        log.info("Shutting down CantoWork...")
        # Cleanup all skills
        for name, skill in self.skills.items():
            if skill is not None:
                try:
                    await skill.cleanup()
                except Exception:
                    pass

        # Stop integrations
        if hasattr(self, 'whatsapp'): await self.whatsapp.stop()
        if hasattr(self, 'discord'): await self.discord.stop()
        if hasattr(self, 'telegram'): await self.telegram.stop()
        if hasattr(self, 'slack'): await self.slack.stop()


        if hasattr(self, 'cron_manager'): self.cron_manager.stop()
        if hasattr(self, 'commitments'): self.commitments.stop()
        
        # Stop Web Server
        if hasattr(self, '_web_server'):
            self._web_server.should_exit = True

        # Disconnect voice
        await self.voice.disconnect()

        log.info("[bold green]CantoWork shut down complete.[/bold green]")


def _mask_result(result):
    """Wallet values never reach the model or the chat, even if a tool prints one."""
    try:
        from core import wallet
        if isinstance(getattr(result, "data", None), str):
            result.data = wallet.mask(result.data)
        if isinstance(getattr(result, "error", None), str):
            result.error = wallet.mask(result.error)
    except Exception:
        pass
    return result
