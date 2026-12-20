"""Slack connector — tests with a fake Slack.

    .venv/Scripts/python.exe tests/test_slack_bot.py

A fake web client records every Slack call; connector_chat.run is replaced
so no model runs. Cards use real activity turns, so the Allow / Deny path is
the real one. Nothing reaches Slack.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import traceback
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from core import activity, connector_chat  # noqa: E402
from core.connectors import ConnectorManager  # noqa: E402
from integrations import slack_bot  # noqa: E402
from integrations.slack_bot import SlackIntegration, chunks, to_mrkdwn  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-slack-test-")
OWNER, STRANGER, BOT = "U0OWNER", "U0STRANGER", "U0BOT"


class FakeWeb:
    def __init__(self):
        self.calls = []

    def _rec(self, name, **kw):
        self.calls.append((name, kw))
        return {"ok": True, "ts": f"{len(self.calls)}.000", "channel": {"id": "D0DM", "name": "general"},
                "user": {"id": kw.get("user"), "profile": {"display_name": "Sam"}}}

    def __getattr__(self, name):
        async def call(**kw):
            return self._rec(name, **kw)
        return call

    def named(self, name):
        return [kw for n, kw in self.calls if n == name]


def make():
    orch = types.SimpleNamespace()
    mgr = ConnectorManager.__new__(ConnectorManager)
    mgr.orchestrator = orch
    mgr.settings_path = os.path.join(_TMP, "connectors.json")
    mgr.settings = {}
    mgr._state = {cid: {"state": "disconnected", "detail": "", "error": "", "account": "", "qr": "",
                        "qr_expires": 0, "updated": 0} for cid in ConnectorManager.LIVE}
    mgr._pending = {}
    mgr._push = lambda: None
    orch.connectors = mgr
    s = SlackIntegration(orch)
    s.web, s.bot_user_id, s.is_running = FakeWeb(), BOT, True
    s._react = _noop_react
    mgr.allow_sender("slack", OWNER, "Sam")
    return s, mgr


async def _noop_react(*a, **k):
    pass


def run(coro):
    return asyncio.run(coro)


async def drain(s):
    for _ in range(50):
        await asyncio.sleep(0)
    if s._tasks:
        await asyncio.gather(*list(s._tasks), return_exceptions=True)
    for _ in range(20):
        await asyncio.sleep(0)


def dm(user, text, ts="111.1", eid=None, **extra):
    ev = {"type": "message", "channel_type": "im", "channel": "D0DM", "user": user, "text": text, "ts": ts}
    ev.update(extra)
    return {"event_id": eid or f"E{ts}{user}", "event": ev}


# ── formatting ───────────────────────────────────────────────────────────
def test_mrkdwn():
    out = to_mrkdwn("## Plan\n**Bold** and [site](https://x.io) <tag>\n- one\n`a**b**`")
    assert out.startswith("*Plan*"), out
    assert "*Bold*" in out and "<https://x.io|site>" in out and "&lt;tag&gt;" in out
    assert "• one" in out and "`a**b**`" in out, out


def test_chunks():
    text = ("para " * 200 + "\n\n") * 10
    parts = chunks(text, 1000)
    assert all(len(p) <= 1000 for p in parts) and len(parts) > 5
    assert chunks("short") == ["short"]


# ── who gets through ─────────────────────────────────────────────────────
def test_filters_and_allowlist():
    s, mgr = make()
    seen = []

    async def fake_run(source, peer, text, **kw):
        seen.append((source, peer, text, kw.get("peer_label")))
        return connector_chat.ConnectorReply("Hi **Sam**")
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(STRANGER, "do my taxes"))                       # not allowed
            await s._on_event(dm(OWNER, "x", bot_id="B1"))                       # bot message
            await s._on_event(dm(OWNER, "x", subtype="message_changed"))         # edit
            await s._on_event({"event_id": "E9", "event": {"type": "message", "channel_type": "channel",
                               "channel": "C1", "user": OWNER, "text": "chatter", "ts": "9.9"}})
            await s._on_event(dm(OWNER, "hello there", ts="1.0", eid="EDUP"))
            await s._on_event(dm(OWNER, "hello there", ts="1.0", eid="EDUP"))   # Slack retry
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    assert seen == [("slack", "D0DM", "hello there", "Sam")], seen
    assert [p["id"] for p in mgr._pending.get("slack", [])] == [STRANGER]
    posts = s.web.named("chat_postMessage")
    assert len(posts) == 1 and posts[0]["text"] == "Hi *Sam*" and posts[0]["thread_ts"] is None, posts


def test_mention_replies_in_thread():
    s, _ = make()
    got = {}

    async def fake_run(source, peer, text, **kw):
        got.update(peer=peer, text=text, label=kw.get("peer_label"))
        return connector_chat.ConnectorReply("done")
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event({"event_id": "EM", "event": {"type": "app_mention", "channel": "C1", "user": OWNER,
                               "text": f"<@{BOT}> summarise <https://a.io|this>", "ts": "50.5"}})
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    assert got["text"] == "summarise this (https://a.io)", got
    assert got["peer"] == "C1:50.5" and got["label"] == "#general", got
    assert s.web.named("chat_postMessage")[0]["thread_ts"] == "50.5"


def test_files_attached():
    s, _ = make()
    path = os.path.join(_TMP, "report.pdf")
    with open(path, "wb") as f:
        f.write(b"%PDF-1.4 test")

    async def fake_run(source, peer, text, **kw):
        return connector_chat.ConnectorReply("Here", [{"path": path, "name": "report.pdf", "kind": "file"}])
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(OWNER, "make a report", ts="2.0"))
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    up = s.web.named("files_upload_v2")
    assert len(up) == 1 and up[0]["filename"] == "report.pdf" and up[0]["channel"] == "D0DM", up


# ── cards with buttons ───────────────────────────────────────────────────
def _card_turn(s, kind="approval", **step):
    """Run a fake turn that raises one card and waits for its answer."""
    result = {}

    async def fake_run(source, peer, text, *, on_card=None, on_card_done=None, notify=None, **kw):
        turn = connector_chat.ConnectorTurn("chat-slack-1", emit, "slack", notify, on_card, on_card_done)
        turn.__enter__()
        try:
            st, fut = turn.ask({"kind": kind, "label": "Send the invoice email", **step})
            result["step"] = st
            result["value"] = await asyncio.wait_for(fut, 5)
        finally:
            turn.__exit__(None, None, None)
        return connector_chat.ConnectorReply("ok")
    return fake_run, result


async def emit(ev):
    pass


def card_value(s):
    blocks = [kw for kw in s.web.named("chat_postMessage") if kw.get("blocks")]
    assert blocks, s.web.calls
    actions = next(b for b in blocks[-1]["blocks"] if b["type"] == "actions")["elements"]
    return {b["action_id"]: b["value"] for b in actions}


def test_approval_card_only_asker_can_answer():
    s, mgr = make()
    fake_run, res = _card_turn(s, detail="To: client@example.com")
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(OWNER, "send it", ts="3.0"))
            for _ in range(30):
                await asyncio.sleep(0.01)
                if any(kw.get("blocks") for kw in s.web.named("chat_postMessage")):
                    break
            vals = card_value(s)
            assert set(vals) == {"cw_allow", "cw_deny"}, vals
            # someone else in the channel presses Allow → refused, card still waiting
            await s._on_interactive({"type": "block_actions", "user": {"id": STRANGER}, "channel": {"id": "D0DM"},
                                     "actions": [{"action_id": "cw_allow", "value": vals["cw_allow"]}]})
            assert "value" not in res
            eph = s.web.named("chat_postEphemeral")
            assert eph and eph[-1]["user"] == STRANGER and "Only the person" in eph[-1]["text"], eph
            # the asker presses Allow
            await s._on_interactive({"type": "block_actions", "user": {"id": OWNER}, "channel": {"id": "D0DM"},
                                     "actions": [{"action_id": "cw_allow", "value": vals["cw_allow"]}]})
            await drain(s)
            # a second press after it closed
            msg = await s.answer(tuple(vals["cw_allow"].split("|")[:2]), "allow", OWNER)
            assert "closed" in msg, msg
        run(go())
    finally:
        connector_chat.run = orig
    assert res["value"] == "allow", res
    upd = s.web.named("chat_update")
    assert upd and "Allowed" in upd[0]["text"], upd
    assert not s._cards


def test_removed_from_allowlist_cannot_answer():
    s, mgr = make()
    fake_run, res = _card_turn(s)
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(OWNER, "send it", ts="4.0"))
            for _ in range(30):
                await asyncio.sleep(0.01)
                if s._cards:
                    break
            key = next(iter(s._cards))
            mgr.forget_sender("slack", OWNER)
            assert "Only the person" in await s.answer(key, "allow", OWNER)
            assert activity.resolve(key[0], key[1], "deny")      # answered in the app instead
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    assert res["value"] == "deny"
    assert "Denied" in s.web.named("chat_update")[0]["text"]


def test_question_card_buttons():
    s, _ = make()
    q = {"id": "q1", "question": "Which plan?", "options": [{"label": "Basic"}, {"label": "Pro"}]}
    fake_run, res = _card_turn(s, kind="question", questions=[q])
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(OWNER, "sign me up", ts="5.0"))
            for _ in range(30):
                await asyncio.sleep(0.01)
                if s._cards and next(iter(s._cards.values())).get("ts"):
                    break
            vals = card_value(s)
            assert {"cw_opt_0", "cw_opt_1", "cw_skip"} <= set(vals), vals
            await s._on_interactive({"type": "block_actions", "user": {"id": OWNER}, "channel": {"id": "D0DM"},
                                     "actions": [{"action_id": "cw_opt_1", "value": vals["cw_opt_1"]}]})
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    assert res["value"] == {"answers": {"q1": {"selected": ["Pro"], "text": ""}}}, res


def test_cards_off_falls_back_to_heads_up():
    s, mgr = make()
    mgr.set("slack", "cards", False)
    fake_run, res = _card_turn(s)
    connector_chat.run, orig = fake_run, connector_chat.run
    try:
        async def go():
            await s._on_event(dm(OWNER, "send it", ts="6.0"))
            for _ in range(30):
                await asyncio.sleep(0.01)
                if s.web.named("chat_postMessage"):
                    break
            assert not s._cards
            texts = [kw["text"] for kw in s.web.named("chat_postMessage")]
            assert any("CantoWork app" in t for t in texts), texts
            assert not any(kw.get("blocks") for kw in s.web.named("chat_postMessage"))
            activity.resolve("chat-slack-1", res["step"]["id"], "deny")
            await drain(s)
        run(go())
    finally:
        connector_chat.run = orig
    assert res["value"] == "deny"


# ── manager: two tokens, snapshot ────────────────────────────────────────
def test_manager_tokens_and_snapshot():
    s, mgr = make()
    snap = next(c for c in mgr.snapshot() if c["id"] == "slack")
    assert snap["token2_label"] and snap["setup"] == "slack" and snap["cards"] is True
    assert not mgr._has_tokens("slack")
    mgr.set_token("slack", "xoxb-1")
    assert not mgr._has_tokens("slack")
    mgr.set_token2("slack", "xapp-1")
    assert mgr._has_tokens("slack")
    snap = next(c for c in mgr.snapshot() if c["id"] == "slack")
    assert snap["has_token"] and snap["has_token2"]
    assert [o["label"] for o in snap["allowed"]] == ["Sam"]


def test_start_rejects_wrong_tokens():
    s, mgr = make()
    s.is_running = False
    mgr.set_token("slack", "xapp-swapped")
    mgr.set_token2("slack", "xoxb-swapped")
    run(s.start())
    st = mgr._state["slack"]
    assert st["state"] == "error" and "xoxb-" in st["error"], st


def test_send_message_dms_owner():
    s, _ = make()
    run(s.send_message("*Daily report*\n\nAll good"))
    assert s.web.named("conversations_open")[0]["users"] == OWNER
    assert s.web.named("chat_postMessage")[0]["channel"] == "D0DM"


def test_manifest_has_socket_mode_and_scopes():
    m = slack_bot.MANIFEST
    for need in ("socket_mode_enabled: true", "chat:write", "im:history", "app_mentions:read",
                 "message.im", "app_mention", "files:write", "is_enabled: true"):
        assert need in m, need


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
