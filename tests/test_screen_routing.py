"""
Screen-task routing (core/screen_intent.py + the orchestrator's redirect).

From the 2026-12-15 pet test: "Go to YouTube and search for the latest cricket matches" asked the user
to connect a YouTube plugin, then ran a web search; another try opened a separate automated browser
(browser_control). These tests pin the fix: on-screen jobs go to control_computer, the competing
tools are hidden that turn, and a wrong call is run as control_computer anyway.

Run: .venv\\Scripts\\python.exe -m pytest -q tests/test_screen_routing.py
"""

import asyncio
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import screen_intent as si          # noqa: E402
from core.voice_turns import unfinished       # noqa: E402

PET_NOTE = ("\n\n(Sent from the desktop pet. Open on the user's screen behind the pet: chrome.exe — \"New tab - "
            "Google Chrome\". \"This website / page / app\" means that; don't ask which one or for a URL.)")


class ScreenIntentTests(unittest.TestCase):
    SCREEN = [
        "Go to YouTube and search for the latest cricket matches.",
        "So google chrome is opned on my computer pls browse youtube and search for ltest cricket matches and "
        "play teh ifrst video",
        'Hey could you open spotify on my computer screen and search for "dai dai" song. Then play that song for me.',
        "Please open Google Chrome.",
        "scroll down a bit",
        "skip the ad",
        "click the second result",
        "Open youtube.com",
        "open the report pdf on my desktop",
        "find cheap flights to Colombo on google flights in chrome",
        "Go to YouTube and search for the latest cricket matches." + PET_NOTE,
    ]
    NOT_SCREEN = [
        "Can you open Spotify?",
        "What are the latest cricket matches?",
        "Search the web for the current population of Sri Lanka",
        "Summarize my inbox",
        "Email Sam the report",
        "Write me a poem about rain",
        "Open a discussion about pricing",
        "Turn this into a bullet list",
        "Research the top 5 competitors to CantoWork",
        "Find cheap flights to Colombo",
        "what is 17 times 23",
    ]
    FOLLOWUPS = ["play the first video", "now search for cricket highlights", "the first one", "go back"]

    def test_screen_tasks(self):
        for t in self.SCREEN:
            self.assertTrue(si.is_screen_task(t), t)

    def test_not_screen_tasks(self):
        for t in self.NOT_SCREEN:
            self.assertFalse(si.is_screen_task(t), t)

    def test_followups_need_recent_screen_work(self):
        for t in self.FOLLOWUPS:
            self.assertTrue(si.is_screen_task(t, recent_screen=True), t)
        self.assertFalse(si.is_screen_task("the first one", recent_screen=False))

    def test_open_only(self):
        self.assertTrue(si.open_only("Please open Google Chrome."))
        self.assertTrue(si.open_only("launch notepad"))
        self.assertFalse(si.open_only("open spotify and play jazz"))
        self.assertFalse(si.open_only("open youtube and search cats"))

    def test_goal_keeps_screen_note_and_previous_request(self):
        g = si.goal_for("play the first video" + PET_NOTE, "Go to YouTube and search for cricket")
        self.assertIn("play the first video", g)
        self.assertIn("chrome.exe", g)
        self.assertIn("Go to YouTube and search for cricket", g)

    def test_conflicting_tools(self):
        for n in ("use_plugin", "default_web_search", "browser_use", "browser_control", "screen_process"):
            self.assertIn(n, si.CONFLICTS)
        self.assertNotIn("control_computer", si.CONFLICTS)


class VoiceTurnTests(unittest.TestCase):
    def test_unfinished(self):
        for t in ("Go to YouTube and search", "Go to YouTube and search.", "open my", "hi, could you open spotify and",
                  "Go to YouTube and…"):
            self.assertTrue(unfinished(t), t)
        for t in ("Please open Google Chrome.", "Play the first video", "Stop", "What is the weather?",
                  "Search for cricket matches."):
            self.assertFalse(unfinished(t), t)


class _Res:
    def __init__(self, ok=True, data="", error=""):
        self.success, self.data, self.error, self.metadata = ok, data, error, {}


class RedirectTests(unittest.TestCase):
    """The orchestrator's redirect, run on a bare object with only what it needs."""

    def _orch(self, screen_goal=""):
        from core.orchestrator import CantoOrchestrator
        o = CantoOrchestrator.__new__(CantoOrchestrator)
        o._unattended = False
        o._screen_goal = screen_goal
        o._screen_done = None
        o.calls = []

        async def fake_exec(name, args, cb=None):
            o.calls.append((name, args))
            return _Res(True, "Playing the first cricket video.")
        o._execute_skill = fake_exec
        return o

    def run_redirect(self, o, name, args):
        return asyncio.run(o._redirect_to_computer_control(name, args, None))

    def test_plugin_connect_on_screen_task_runs_computer_control(self):
        o = self._orch("Go to YouTube and play cricket")
        r = self.run_redirect(o, "use_plugin", {"action": "connect", "app": "youtube"})
        self.assertEqual(o.calls, [("control_computer", {"task": "Go to YouTube and play cricket"})])
        self.assertTrue(r.success)
        # a second wrong call doesn't run it again
        r2 = self.run_redirect(o, "default_web_search", {"action": "search", "query": "cricket"})
        self.assertEqual(len(o.calls), 1)
        self.assertIn("Already done", r2.data)

    def test_connected_plugin_action_is_left_alone(self):
        o = self._orch("Go to YouTube and play cricket")
        self.assertIsNone(self.run_redirect(o, "use_plugin", {"action": "execute", "tool": "YOUTUBE_LIST"}))

    def test_web_search_untouched_outside_screen_tasks(self):
        o = self._orch("")
        self.assertIsNone(self.run_redirect(o, "default_web_search", {"action": "search", "query": "x"}))

    def test_old_browser_tools_always_go_to_computer_control(self):
        o = self._orch("")
        r = self.run_redirect(o, "browser_use", {"task": "open youtube and play cricket", "url": "youtube.com"})
        self.assertEqual(o.calls[0][0], "control_computer")
        self.assertIn("already open", o.calls[0][1]["task"])
        self.assertTrue(r.success)
        o2 = self._orch("")
        r2 = self.run_redirect(o2, "browser_control", {"action": "snapshot"})
        self.assertFalse(r2.success)
        self.assertIn("control_computer", r2.error)
        self.assertEqual(o2.calls, [])

    def test_unattended_runs_are_not_redirected(self):
        o = self._orch("Go to YouTube")
        o._unattended = True
        self.assertIsNone(self.run_redirect(o, "browser_use", {"task": "x"}))


class PlanTurnTests(unittest.TestCase):
    def test_screen_turn_hides_competing_tools(self):
        from core.orchestrator import CantoOrchestrator
        o = CantoOrchestrator.__new__(CantoOrchestrator)
        o.brain = mock.Mock(hidden_tools=None)
        o._screen_goal = ""
        with mock.patch("core.activity.current", return_value=None):
            o._plan_screen_turn("Go to YouTube and search for the latest cricket matches" + PET_NOTE, False)
        self.assertIn("YouTube", o._screen_goal)
        for n in ("use_plugin", "default_web_search", "browser_use", "browser_control", "open_app"):
            self.assertIn(n, o.brain.hidden_tools)

    def test_plain_turn_only_hides_old_browser_tools(self):
        from core.orchestrator import CantoOrchestrator
        o = CantoOrchestrator.__new__(CantoOrchestrator)
        o.brain = mock.Mock(hidden_tools=None)
        o._screen_goal = ""
        with mock.patch("core.activity.current", return_value=None):
            o._plan_screen_turn("What are the latest cricket matches?", False)
        self.assertEqual(o._screen_goal, "")
        self.assertEqual(o.brain.hidden_tools, {"browser_use", "browser_control"})

    def test_followup_after_computer_work(self):
        from core import orchestrator
        chat = {"messages": [
            {"role": "user", "content": "Go to YouTube and search for cricket", "ts": time.time() - 60},
            {"role": "assistant", "content": "Done", "ts": time.time() - 30,
             "meta": {"activity": {"steps": [{"tool": "control_computer"}]}}},
            {"role": "user", "content": "play the first one", "ts": time.time()},
        ]}
        with mock.patch("core.chat_store.get_chat", return_value=chat):
            prev, recent = orchestrator._recent_screen_work("c1", "play the first one")
        self.assertTrue(recent)
        self.assertEqual(prev, "Go to YouTube and search for cricket")


class ComputerUseTimeoutTest(unittest.TestCase):
    def test_long_timeout(self):
        from skills.computer_use import ComputerUseSkill
        self.assertGreaterEqual(ComputerUseSkill.timeout, 600)


if __name__ == "__main__":
    unittest.main()


from core import screen_intent  # noqa: E402


def test_pet_screen_note_does_not_hide_the_task():
    """The pet appends a long '(Asked from the desktop pet. On the user's screen right now: …)' note;
    it once pushed the message past the length limit, so the screen job went to the chat model."""
    note = ("\n(Asked from the desktop pet. On the user's screen right now: python.exe — \"CantoWork\". Visible text: "
            + "Summarize what's new in my inbox · Import chats · " * 30 + ")")
    msg = ("Open Google Chrome, go to youtube.com, search for the latest cricket matches, and play the first video."
           + note)
    assert screen_intent.is_screen_task(msg, False)
    assert "Asked from the desktop pet" not in screen_intent.goal_for(msg, "")


def test_terminal_commands_conflict_on_screen_turns():
    assert "run_command" in screen_intent.CONFLICTS and "system_control" in screen_intent.CONFLICTS


def test_engine_refuses_guessed_video_addresses():
    from core.live import engine
    assert engine._ITEM_URL.search("start chrome https://www.youtube.com/watch?v=abc")
    assert engine._ITEM_URL.search("https://youtu.be/abc")
    assert not engine._ITEM_URL.search("youtube.com/results?search_query=cricket+highlights")


def test_text_fallback_drops_pictures():
    from core.live import engine
    msgs = [{"role": "user", "content": [{"type": "text", "text": "elements"},
                                          {"type": "image_url", "image_url": {"url": "data:x"}}]}]
    out = engine._without_pictures(msgs)
    assert isinstance(out[0]["content"], str) and "element list" in out[0]["content"]
