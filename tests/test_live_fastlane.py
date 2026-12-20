"""Groq fast lane for computer control (core/live/fastlane.py)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
from core.live import fastlane  # noqa: E402
from core.live.engine import LiveComputerAgent as LiveEngine  # noqa: E402


def _reset(monkeypatch):
    monkeypatch.setattr(config, "LIVE_GROQ_FIRST", True)
    monkeypatch.setattr(config, "GROQ_API_KEY", "test-key")
    monkeypatch.setattr(config, "LIVE_GROQ_TPM", 7000)
    monkeypatch.setattr(config, "LIVE_PLANNER_MODEL", "")
    monkeypatch.setattr(config, "LIVE_NIM_FIRST", False)
    fastlane._state.update(remaining=None, reset_at=0.0, blocked_until=0.0, spent=[], reported_at=0.0)


def msgs(chars=8000, pics=1):
    content = [{"type": "text", "text": "x" * chars}] + [{"type": "image_url", "image_url": {"url": "d"}}] * pics
    return [{"role": "system", "content": "s" * 400}, {"role": "user", "content": content}]


def test_estimate_counts_text_and_pictures():
    n = fastlane.estimate(msgs(3600, 1))
    assert 1900 <= n <= 2100                          # 1000 text + ~111 system + 800 picture + 40


def test_groq_first_while_the_minute_has_room(monkeypatch):
    _reset(monkeypatch)
    order = LiveEngine._with_fast_lane(["gemini-2.5-flash", "gemini-2.5-flash-lite"], msgs())
    assert order[0] == fastlane.model() and order[1] == "gemini-2.5-flash"


def test_gemini_once_the_allowance_is_used(monkeypatch):
    _reset(monkeypatch)
    m = msgs()
    fastlane.sent(fastlane.estimate(m))
    fastlane.sent(fastlane.estimate(m))               # two big steps ≈ 6,000 tokens in this minute
    assert LiveEngine._with_fast_lane(["gemini-2.5-flash"], m) == ["gemini-2.5-flash"]


def test_groq_report_counts_other_groq_use(monkeypatch):
    _reset(monkeypatch)
    fastlane.report({"x-ratelimit-remaining-tokens": "1200", "x-ratelimit-reset-tokens": "40s"})
    assert not fastlane.fits(2000)
    assert fastlane.fits(500)


def test_429_blocks_for_the_time_groq_names(monkeypatch):
    _reset(monkeypatch)
    fastlane.limited("Rate limit reached ... Please try again in 6.6257s. Need more tokens?")
    assert not fastlane.fits(100)
    assert 4 < fastlane._state["blocked_until"] - time.time() <= 7


def test_off_switch_and_pinned_planner(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setattr(config, "LIVE_GROQ_FIRST", False)
    assert fastlane.model() not in LiveEngine._with_fast_lane(["gemini-2.5-flash"], msgs())
    _reset(monkeypatch)
    monkeypatch.setattr(config, "LIVE_PLANNER_MODEL", "openai/gpt-6.1-terra")
    assert fastlane.model() not in LiveEngine._with_fast_lane(["openai/gpt-6.1-terra"], msgs())


def test_reset_times_parse():
    assert fastlane._secs("7.66s") == 7.66 and fastlane._secs("1m2.5s") == 62.5 and fastlane._secs("120ms") == 0.12


def test_nvidia_leads_then_groq_then_gemini(monkeypatch):
    monkeypatch.setattr(config, "LIVE_NIM_FIRST", True)
    monkeypatch.setattr(config, "LIVE_NIM_MODEL", "nim:qwen/qwen4-35b-a3b")
    monkeypatch.setenv("NVIDIA_NIM_API_KEY", "test-key")
    order = LiveEngine._with_fast_lane(["gemini-2.5-flash"], [{"role": "user", "content": "hi"}])
    assert order == ["nim:qwen/qwen4-35b-a3b", config.LIVE_GROQ_MODEL, "gemini-2.5-flash"]
