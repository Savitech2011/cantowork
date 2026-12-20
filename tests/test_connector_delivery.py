"""Automation results delivered through Discord / Telegram / Slack — fake bots.

    .venv/Scripts/python.exe tests/test_connector_delivery.py

Runs the real CronManager._deliver against the real integration classes with
their network clients swapped for fakes. Nothing is sent anywhere.
"""
from __future__ import annotations

import asyncio
import os
import sys
import traceback
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

import discord  # noqa: E402
from core.cron_manager import CronManager  # noqa: E402
from integrations.discord_bot import DiscordIntegration  # noqa: E402
from integrations.telegram_bot import TelegramIntegration  # noqa: E402


class Mgr:
    def __init__(self, allowed):
        self.allowed = allowed

    def allowed_senders(self, cid):
        return [{"id": i, "label": i} for i in self.allowed.get(cid, [])]

    def report(self, *a, **k):
        pass


class FakeTgBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text):
        self.sent.append((chat_id, text))


class FakeDcUser:
    def __init__(self, forbid=False):
        self.sent, self.forbid = [], forbid

    async def send(self, text):
        if self.forbid:
            raise discord.Forbidden(types.SimpleNamespace(status=403, reason="Forbidden"), "Cannot send")
        self.sent.append(text)


class FakeDcBot:
    def __init__(self, user):
        self.user_obj, self.asked = user, []

    def get_user(self, uid):
        return None

    async def fetch_user(self, uid):
        self.asked.append(uid)
        return self.user_obj


def setup(allowed, running=True, forbid=False):
    orch = types.SimpleNamespace(connectors=Mgr(allowed))
    tg = TelegramIntegration(orch)
    tg.application = types.SimpleNamespace(bot=FakeTgBot())
    tg.is_running = running
    dc = DiscordIntegration(orch)
    dc.bot = FakeDcBot(FakeDcUser(forbid))
    dc.is_running = running
    orch.telegram, orch.discord = tg, dc
    cm = CronManager.__new__(CronManager)
    cm.orchestrator = orch

    async def quiet(payload):
        pass
    cm._broadcast = quiet
    return cm, tg, dc


def run(coro):
    return asyncio.run(coro)


def test_telegram_delivers_to_owner():
    cm, tg, _ = setup({"telegram": ["12345"]})
    out = run(cm._deliver({"name": "daily-sales", "connector": "Telegram"}, "Sales: 12 orders"))
    assert out == "sent to Telegram", out
    (chat, text), = tg.application.bot.sent
    assert chat == 12345 and "daily-sales" in text and "Sales: 12 orders" in text and "*" not in text, text


def test_discord_delivers_dm():
    cm, _, dc = setup({"discord": ["987"]})
    out = run(cm._deliver({"name": "weekly", "connector": "Discord"}, "x" * 4500))
    assert out == "sent to Discord", out
    assert dc.bot.asked == [987]
    parts = dc.bot.user_obj.sent
    assert len(parts) == 3 and all(len(p) <= 2000 for p in parts), [len(p) for p in parts]


def test_clear_failures():
    cm, _, _ = setup({})
    out = run(cm._deliver({"name": "a", "connector": "Telegram"}, "hi"))
    assert out.startswith("failed:") and "allowed list" in out, out
    cm, _, _ = setup({"discord": ["1"]}, running=False)
    out = run(cm._deliver({"name": "a", "connector": "Discord"}, "hi"))
    assert "isn't connected" in out, out
    cm, _, _ = setup({"discord": ["1"]}, forbid=True)
    out = run(cm._deliver({"name": "a", "connector": "Discord"}, "hi"))
    assert "doesn't accept DMs" in out, out


def main():
    tests = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    passed = failed = 0
    for name, fn in tests:
        try:
            fn()
            passed += 1
            print(f"  ok    {name}")
        except Exception:
            failed += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
