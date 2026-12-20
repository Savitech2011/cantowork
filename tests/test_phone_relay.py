"""Phone relay (approve and follow from WhatsApp) — tests with a fake WhatsApp.

    .venv/Scripts/python.exe tests/test_phone_relay.py

Real activity turns and waiting cards; the fake records what would be sent to
the owner's self-chat. Nothing reaches a real phone.
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from core import activity, phone_relay as pr  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-phone-test-")
pr._settings_path = lambda: os.path.join(_TMP, "phone_relay.json")
pr._chat_title = lambda cid: "Weekly report" if cid else ""
pr.CHECK_EVERY = 0.05


class FakeWA:
    def __init__(self):
        self.client, self.sent = object(), []

    async def send_to_self(self, text):
        self.sent.append(text)
        return True


WA = FakeWA()
pr._whatsapp = lambda: WA
IDLE = {"s": 0.0}
pr.idle_seconds = lambda: IDLE["s"]


def code_of(text):
    return re.search(r"\b(\d{3,4})\b", text.split("Reply", 1)[-1]).group(1)


async def emit(ev):
    pass


def run(coro):
    return asyncio.run(coro)


async def settle():
    for _ in range(5):
        await asyncio.sleep(0.01)


def test_approval_needs_code_then_allows():
    pr.set_settings(mode="always")
    WA.sent.clear()

    async def go():
        with activity.Turn("chat-1", emit) as t:
            step, fut = t.ask({"kind": "approval", "label": "Send an email to Kamal", "detail": "Subject: Invoice",
                               "reason": "Sending messages always asks"})
            await settle()
            msg = WA.sent[-1]
            assert "needs your OK" in msg and "Send an email to Kamal" in msg and "Weekly report" in msg
            code = code_of(msg)
            r = await pr.handle("yes")
            assert "need their code" in r and not fut.done()
            assert await pr.handle("meet 300 people") is None          # not an answer
            r = await pr.handle(f"YES {code}")
            assert r.startswith("✅ Allowed") and fut.result() == "allow"
            assert code not in pr._pending
            r = await pr.handle(f"yes {code}")                          # stale code: just a message now
            assert r is None
    run(go())


def test_deny_and_code_first_form():
    pr.set_settings(mode="always")

    async def go():
        with activity.Turn("chat-1", emit) as t:
            _, fut = t.ask({"kind": "approval", "label": "Delete 3 files"})
            await settle()
            code = code_of(WA.sent[-1])
            r = await pr.handle(f"{code} no")
            assert r.startswith("🚫 Denied") and fut.result() == "deny"
    run(go())


def test_question_by_number_text_and_multi():
    pr.set_settings(mode="always")

    async def go():
        with activity.Turn("chat-2", emit) as t:
            qs = [{"id": "q1", "question": "Which format?", "options": [{"label": "PDF", "description": "to print"}, {"label": "Word"}],
                   "multi_select": False, "allow_other": True},
                  {"id": "q2", "question": "Which days?", "options": [{"label": "Mon"}, {"label": "Tue"}, {"label": "Wed"}],
                   "multi_select": True, "allow_other": False}]
            _, fut = t.ask({"kind": "question", "label": "Two questions", "questions": qs})
            await settle()
            first = WA.sent[-1]
            assert "Which format?" in first and "1. PDF — to print" in first and "(1 of 2)" in first
            r = await pr.handle("2")                                      # no code: the only open card
            assert "Next question" in r and not fut.done()
            await settle()
            assert "Which days?" in WA.sent[-1]
            code = code_of(WA.sent[-1])
            r = await pr.handle(f"{code} 9")
            assert "1 to 3" in r
            r = await pr.handle(f"{code} 1, 3")
            assert r.startswith("Got it: Mon, Wed")
            ans = fut.result()["answers"]
            assert ans["q1"]["selected"] == ["Word"] and ans["q2"]["selected"] == ["Mon", "Wed"]
    run(go())


def test_free_text_and_skip_and_connect():
    pr.set_settings(mode="always")

    async def go():
        with activity.Turn("chat-3", emit) as t:
            _, fut = t.ask({"kind": "question", "label": "Name?", "questions": [
                {"id": "q", "question": "What should the file be called?", "options": [], "allow_other": True}]})
            await settle()
            r = await pr.handle("Q4 summary final")
            assert "Q4 summary final" in r and fut.result()["answers"]["q"]["text"] == "Q4 summary final"
            _, fut2 = t.ask({"kind": "connect", "label": "Connect Notion", "app": {"name": "Notion"}, "reason": "To save notes"})
            await settle()
            assert "needs Notion connected" in WA.sent[-1]
            code = code_of(WA.sent[-1])
            r = await pr.handle(f"skip {code}")
            assert "without it" in r and fut2.result() == "dismiss"
    run(go())


def test_answered_in_app_tells_phone_and_close_drops():
    pr.set_settings(mode="always")

    async def go():
        with activity.Turn("chat-4", emit) as t:
            s, fut = t.ask({"kind": "approval", "label": "Run a command"})
            await settle()
            code = code_of(WA.sent[-1])
            activity.resolve("chat-4", s["id"], "allow")                   # clicked in the app
            await settle()
            assert WA.sent[-1] == f"✓ {code} was answered on the computer."
            t.ask({"kind": "approval", "label": "Another"})
            await settle()
            assert any(p["chat_id"] == "chat-4" for p in pr._pending.values())
        assert not any(p["chat_id"] == "chat-4" for p in pr._pending.values())   # turn ended
    run(go())


def test_away_mode_waits_until_away_and_off_never_sends():
    pr.set_settings(mode="away")

    async def go():
        with activity.Turn("chat-5", emit) as t:
            IDLE["s"] = 10
            n = len(WA.sent)
            t.ask({"kind": "approval", "label": "Post to Slack"})
            await asyncio.sleep(0.15)
            assert len(WA.sent) == n                                      # at the computer: nothing yet
            IDLE["s"] = pr.AWAY_SECONDS + 1
            await asyncio.sleep(0.15)
            assert "Post to Slack" in WA.sent[-1]                         # walked away: sent
        pr.set_settings(mode="off")
        with activity.Turn("chat-6", emit) as t:
            n = len(WA.sent)
            t.ask({"kind": "approval", "label": "Nope"})
            await asyncio.sleep(0.1)
            assert len(WA.sent) == n
        IDLE["s"] = 0
    run(go())


def test_whatsapp_started_turns_always_get_cards():
    pr.set_settings(mode="off")

    async def go():
        with activity.Turn("chat-7", emit) as t:
            t.remote = "WhatsApp"
            n = len(WA.sent)
            t.ask({"kind": "approval", "label": "Email the report"})
            await settle()
            assert len(WA.sent) == n + 1
    run(go())


def test_status_and_stop():
    pr.set_settings(mode="always")
    from core import web_server
    stopped = []
    web_server.stop_chat = lambda cid: stopped.append(cid) or 1

    async def go():
        assert "Nothing running" in pr.status_text()
        with activity.Turn("chat-8", emit) as t:
            t.add({"kind": "tool", "tool": "write_file", "label": "Writing the report", "status": "running"})
            t.ask({"kind": "approval", "label": "Send it to the team"})
            await settle()
            s = await pr.handle("status")
            assert "Weekly report" in s and "Writing the report" in s and "Send it to the team" in s
            r = await pr.handle("stop")
            assert r.startswith("⏹ Stopped") and stopped == ["chat-8"]
    run(go())


def test_done_updates_only_when_away_and_long():
    pr.set_settings(mode="away", done_updates=True)

    async def go():
        n = len(WA.sent)
        IDLE["s"] = 0
        pr.turn_finished("chat-9", "All done", time.time() - 600)
        await settle()
        assert len(WA.sent) == n                                          # at the computer
        IDLE["s"] = pr.AWAY_SECONDS + 5
        pr.turn_finished("chat-9", "Short one", time.time() - 10)
        await settle()
        assert len(WA.sent) == n                                          # too quick to bother
        pr.turn_finished("chat-9", "Here's the report", time.time() - 600)
        await settle()
        assert WA.sent[-1].startswith("✅ *Done:* Weekly report") and "Here's the report" in WA.sent[-1]
        pr.turn_finished("chat-9", "", time.time() - 600, remote="WhatsApp")
        await settle()
        assert WA.sent[-1].startswith("✅ *Done:*") and len(WA.sent) == n + 1   # phone turns already replied
        IDLE["s"] = 0
    run(go())


def test_plain_messages_pass_through():
    pr._pending.clear()

    async def go():
        for text in ("Write me a poem", "yes", "Book a table for 2 at 7", "help me plan my week"):
            assert await pr.handle(text) is None, text
        pr.set_settings(mode="away")
        assert "CantoWork on your phone" in await pr.handle("help")
    run(go())


def main():
    import shutil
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
    shutil.rmtree(_TMP, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
