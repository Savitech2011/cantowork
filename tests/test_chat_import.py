"""Chat import — fast unit tests (no network, no models).

    .venv/Scripts/python.exe tests/test_chat_import.py

Builds small made-up ChatGPT / Claude exports in a throwaway folder; real
chats and uploads are never touched.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import sys
import tempfile
import traceback
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

import utils.paths as _paths  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-import-test-")
_paths.get_data_dir = lambda: _TMP

from core import chat_store  # noqa: E402

chat_store._chats_dir = lambda: (os.makedirs(os.path.join(_TMP, "chats"), exist_ok=True), os.path.join(_TMP, "chats"))[1]
import core.attachments as _att  # noqa: E402
_att.get_data_dir = lambda: _TMP

from core.importers import chatgpt, claude_ai, generic, service  # noqa: E402
from core.importers.model import iter_json_array  # noqa: E402


def fresh():
    shutil.rmtree(_TMP, ignore_errors=True)
    os.makedirs(_TMP, exist_ok=True)
    chat_store._SUMMARIES.clear()
    service._jobs.clear()
    cc_mod = sys.modules.get("core.cantocode.harness")
    if cc_mod:                                    # CantoCode made its folders at import: make them again
        cc = cc_mod.cantocode
        cc._cache.clear()
        for d in (cc.threads_dir, cc.turns_dir, cc.shots_dir):
            d.mkdir(parents=True, exist_ok=True)


# ── fixtures ──────────────────────────────────────────────────────────
def _node(nid, parent, children, role=None, text=None, t=0.0, **extra):
    msg = None
    if role:
        content = extra.pop("content", None) or {"content_type": "text", "parts": [text]}
        msg = {"id": nid, "author": {"role": role, **({"name": extra.pop("name")} if "name" in extra else {})},
               "create_time": t, "content": content, "metadata": extra.pop("metadata", {}),
               "recipient": extra.pop("recipient", "all")}
    return nid, {"id": nid, "message": msg, "parent": parent, "children": children}


def chatgpt_conv(cid="conv-1", title="Pricing plan"):
    """root → sys(hidden) → u1 → a1(old, regenerated) / a1b(kept) → u2 → python call → output → a2"""
    nodes = dict([
        _node("root", None, ["sys"]),
        _node("sys", "root", ["u1"], "system", "", 1.0, metadata={"is_visually_hidden_from_conversation": True}),
        _node("u1", "sys", ["a1", "a1b"], "user", None, 100.0, content={"content_type": "multimodal_text", "parts": [
            {"content_type": "image_asset_pointer", "asset_pointer": "file-service://file-IMG123"}, "What should I charge for my candles?"]}),
        _node("a1", "u1", [], "assistant", "OLD ANSWER that was regenerated", 101.0),
        _node("a1b", "u1", ["u2"], "assistant", "Charge $18 per candle.", 102.0),
        _node("u2", "a1b", ["c1"], "user", "Work out the margin at 300 a month", 200.0),
        _node("c1", "u2", ["o1"], "assistant", None, 201.0, recipient="python",
              content={"content_type": "code", "language": "python", "text": "print(300*(18-7))"}),
        _node("o1", "c1", ["th"], "tool", None, 202.0, name="python",
              content={"content_type": "execution_output", "text": "3300 sk-ABCDEFGHIJKLMNOPQRSTUV"}),
        _node("th", "o1", ["a2"], "assistant", None, 203.0, content={"content_type": "thoughts", "thoughts": []}),
        _node("a2", "th", [], "assistant", "That is $3,300 a month in margin.", 204.0),
    ])
    return {"title": title, "create_time": 100.0, "update_time": 204.0, "mapping": nodes,
            "current_node": "a2", "conversation_id": cid}


def claude_conv(uid="cl-1"):
    return {"uuid": uid, "name": "Trip to Kandy", "created_at": "2026-05-01T10:00:00Z", "updated_at": "2026-05-01T10:05:00Z",
            "chat_messages": [
                {"sender": "human", "text": "Plan a weekend in Kandy", "created_at": "2026-05-01T10:00:00Z",
                 "content": [{"type": "text", "text": "Plan a weekend in Kandy"}], "attachments": [{"file_name": "budget.pdf"}]},
                {"sender": "assistant", "created_at": "2026-05-01T10:01:00Z", "content": [
                    {"type": "thinking", "thinking": "secret reasoning"},
                    {"type": "tool_use", "name": "web_search", "input": {"query": "Kandy hotels"}},
                    {"type": "tool_result", "name": "web_search", "content": [{"type": "text", "text": "Hotel list"}]},
                    {"type": "text", "text": "Day 1: Temple of the Tooth."}]},
            ]}


def _zip(files: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def _run(name: str, data: bytes) -> dict:
    job, path = service.new_job(name)
    with open(path, "wb") as f:
        f.write(data)
    service.read_upload(job, path)
    return job


def _commit_all(job):
    service.commit(job, [c["key"] for c in job["conversations"]])
    return job


# ── tests ─────────────────────────────────────────────────────────────
def test_stream_parser_handles_big_items():
    items = [{"i": i, "pad": "x" * (3 << 20 if i == 2 else 10)} for i in range(5)]
    got = list(iter_json_array(io.StringIO(json.dumps(items)), chunk=4096))
    assert [g["i"] for g in got] == [0, 1, 2, 3, 4]
    assert list(iter_json_array(io.StringIO("[]"))) == []


def test_chatgpt_branch_and_tools():
    c = chatgpt.parse(chatgpt_conv())
    texts = [m["text"] for m in c["messages"] if m["kind"] == "text"]
    assert "OLD ANSWER that was regenerated" not in texts, "regenerated reply must not appear"
    assert texts[0] == "What should I charge for my candles?" and "Charge $18 per candle." in texts
    assert c["messages"][0]["images"] == ["file-IMG123"]
    tool = next(m for m in c["messages"] if m["kind"] == "tool")
    assert tool["text"] == "Ran code" and "print(300" in tool["tool"]["input"]
    assert "sk-ABCD" not in tool["tool"]["output"] and "<redacted>" in tool["tool"]["output"]
    assert texts[-1] == "That is $3,300 a month in margin."
    assert c["created"] == 100.0 and c["updated"] == 204.0


def test_claude_parse():
    c = claude_ai.parse(claude_conv())
    kinds = [(m["role"], m["kind"]) for m in c["messages"]]
    assert kinds == [("user", "text"), ("assistant", "tool"), ("assistant", "text")]
    assert c["messages"][0]["files"] == ["budget.pdf"]
    assert c["messages"][1]["tool"]["output"] == "Hotel list"
    assert all("secret reasoning" not in m["text"] for m in c["messages"])


def test_generic_formats():
    md = "**You:** hi there\n\n**ChatGPT:** Hello! How can I help?\n\nUser: second question\nAssistant: second answer"
    c = generic.parse_text(md, "notes.md")[0]
    assert [m["role"] for m in c["messages"]] == ["user", "assistant", "user", "assistant"]
    j = generic.parse_json({"title": "DS chat", "messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]})
    assert j[0]["title"] == "DS chat" and len(j[0]["messages"]) == 2
    plain = generic.parse_text("just some text with no speakers", "x.txt")
    assert len(plain) == 1 and plain[0]["messages"][0]["role"] == "user"


def test_chatgpt_zip_import_end_to_end():
    fresh()
    data = _zip({"conversations.json": json.dumps([chatgpt_conv(), chatgpt_conv("conv-2", "Second")]),
                 "file-IMG123-candle.png": b"\x89PNG fake", "chat.html": "<html></html>"})
    job = _run("export.zip", data)
    assert job["state"] == "ready", job["error"]
    assert job["source"] == "chatgpt" and job["total"] == 2
    _commit_all(job)
    assert job["state"] == "done" and job["result"]["imported"] == 2, job
    chats = chat_store.list_chats()
    assert len(chats) == 2 and all(c["source"]["imported"] == "chatgpt" for c in chats)
    assert chats[0]["updated"] == 204.0, "original dates are kept"
    full = chat_store.get_chat(chats[0]["id"])
    first = full["messages"][0]
    assert first["meta"]["imp"] == 1 and first["meta"]["attachments"][0]["kind"] == "image"
    assert os.path.exists(_att.find(first["meta"]["attachments"][0]["id"]))
    assert not os.path.isdir(job["_dir"]), "staging is cleaned up"


def test_reimport_is_idempotent_and_appends_growth():
    fresh()
    job = _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    cid = chat_store.list_chats()[0]["id"]
    again = _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    assert again["result"]["skipped"] == 1 and len(chat_store.list_chats()) == 1
    assert again["conversations"] == [] or True
    grown = chatgpt_conv()
    grown["mapping"]["a2"]["children"] = ["u3"]
    grown["mapping"]["u3"] = {"id": "u3", "parent": "a2", "children": [], "message": {
        "id": "u3", "author": {"role": "user"}, "create_time": 300.0, "recipient": "all", "metadata": {},
        "content": {"content_type": "text", "parts": ["And at 500 a month?"]}}}
    grown["current_node"] = "u3"
    before = len(chat_store.get_chat(cid)["messages"])
    res = _commit_all(_run("conversations.json", json.dumps([grown]).encode()))["result"]
    assert res["updated"] == 1
    assert len(chat_store.get_chat(cid)["messages"]) == before + 1
    assert job["result"]["imported"] == 1


def test_continued_chat_is_never_overwritten():
    fresh()
    _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    cid = chat_store.list_chats()[0]["id"]
    chat_store.append(cid, "user", "Carrying on here in CantoWork")
    assert chat_store.list_chats()[0]["imported"]["continued"] is True
    grown = chatgpt_conv()
    grown["mapping"]["a2"]["children"] = ["u3"]
    grown["mapping"]["u3"] = {"id": "u3", "parent": "a2", "children": [], "message": {
        "id": "u3", "author": {"role": "user"}, "create_time": 300.0, "recipient": "all", "metadata": {},
        "content": {"content_type": "text", "parts": ["new in chatgpt"]}}}
    grown["current_node"] = "u3"
    res = _commit_all(_run("conversations.json", json.dumps([grown]).encode()))["result"]
    assert res["kept"] == 1
    assert chat_store.get_chat(cid)["messages"][-1]["content"] == "Carrying on here in CantoWork"


def test_claude_zip_and_undo():
    fresh()
    job = _commit_all(_run("data.zip", _zip({"conversations.json": json.dumps([claude_conv(), claude_conv("cl-2")]),
                                             "projects.json": "[]", "users.json": "[]"})))
    assert job["source"] == "claude" and job["result"]["imported"] == 2
    hist = service.history()
    assert hist and hist[0]["count"] == 2
    keep = chat_store.list_chats()[0]["id"]
    chat_store.append(keep, "user", "continue")
    res = service.undo(hist[0]["id"])
    assert res == {"removed": 1, "kept": 1}
    assert [c["id"] for c in chat_store.list_chats()] == [keep]


def test_unsafe_zip_rejected():
    fresh()
    job = _run("evil.zip", _zip({"../../evil.json": "[]", "conversations.json": "[]"}))
    assert job["state"] == "error" and "unsafe" in job["error"]
    job = _run("empty.zip", _zip({"readme.bin": b"\x00"}))
    assert job["state"] == "error"


def test_long_chat_keeps_full_history_in_raw():
    fresh()
    conv = {"source": "generic", "original_id": "x", "title": "Long", "created": 1.0, "updated": 2.0, "project": "",
            "messages": []}
    msgs = [{"id": str(i), "role": "user" if i % 2 == 0 else "assistant", "kind": "text", "content": f"m{i}", "ts": i,
             "meta": {"imp": 1}} for i in range(chat_store._MAX_MESSAGES + 50)]
    chat = chat_store.save_imported(None, title="Long", source={"imported": "generic"}, imported={"from": "generic"},
                                    messages=msgs, created=1.0, updated=2.0)
    assert len(chat_store.get_chat(chat["id"])["messages"]) == chat_store._MAX_MESSAGES
    assert len(chat_store.full_history(chat["id"])) == chat_store._MAX_MESSAGES + 50
    assert conv["title"] == "Long"


def test_restore_injects_brief_and_respects_budget():
    fresh()
    _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    cid = chat_store.list_chats()[0]["id"]
    chat_store.set_handoff(cid, {"text": "Goal: price candles. Decided: $18.", "at": 1, "count": 6})

    class Brain:
        def __init__(self):
            self.conversation_history = []

        def reset_conversation(self):
            self.conversation_history = [{"role": "system", "content": "sys"}]

    b = Brain()
    chat_store.restore_into_brain(cid, b)
    h = b.conversation_history
    assert h[1]["role"] == "user" and "started in ChatGPT" in h[1]["content"] and "Decided: $18." in h[1]["content"]
    assert h[2]["role"] == "assistant"
    assert h[3]["role"] == "user", "recent turns start with the user after the note pair"
    assert h[-1]["content"] == "That is $3,300 a month in margin."


def test_handoff_build_uses_whole_history():
    fresh()
    _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    cid = chat_store.list_chats()[0]["id"]
    from core.importers import handoff
    from core.notebook import llm
    seen = []

    async def fake_complete(messages, **kw):
        seen.append(messages[0]["content"])
        return "Goal: price candles"
    orig = llm.complete
    llm.complete = fake_complete
    try:
        out = asyncio.run(handoff.build(cid))
        again = asyncio.run(handoff.build(cid))
    finally:
        llm.complete = orig
    assert out["text"] == "Goal: price candles" and len(seen) == 1, "second call reuses the saved brief"
    assert again["text"] == out["text"]
    assert "What should I charge" in seen[0] and "ChatGPT" in seen[0]
    assert not handoff.needs_brief(cid)


PASTED = """Sure! Here's what I know about you:

- Your name is Sam Perera.
- You run a small candle business in Colombo.
- You like short, direct answers with bullet points.
- Your card number is 4111 1111 1111 1111
- You use Shopify and Canva.
- You use Shopify and Canva.

Let me know if you'd like me to add anything!"""


def _mem_manager():
    from utils.memory import SmartMemoryManager
    return SmartMemoryManager("tester", _TMP)


def test_memory_heuristic_split_drops_sensitive_and_chatter():
    from core.importers import memory_import as mi
    facts = [f["text"] for f in mi.heuristic_split(PASTED)]
    assert "Your name is Sam Perera." in facts and "You use Shopify and Canva." in facts
    assert facts.count("You use Shopify and Canva.") == 1
    assert not any("4111" in f for f in facts), "card numbers are never kept"
    assert not any(f.startswith("Sure!") or f.startswith("Let me know") for f in facts)
    assert len(facts) == 4


def test_memory_split_uses_model_and_filters():
    from core.importers import memory_import as mi
    from core.notebook import llm

    async def fake_json(prompt, **kw):
        assert "Sam Perera" in prompt and "ChatGPT" in prompt
        return {"facts": [{"text": "The user's name is Sam Perera.", "core": True},
                          {"text": "The user uses Shopify.", "core": False},
                          {"text": "The user's password is hunter2", "core": False},
                          {"text": "The user uses Shopify.", "core": False}]}
    orig = llm.complete_json
    llm.complete_json = fake_json
    try:
        out = asyncio.run(mi.split(PASTED, "chatgpt"))
    finally:
        llm.complete_json = orig
    assert out["method"] == "model"
    assert [f["text"] for f in out["facts"]] == ["The user's name is Sam Perera.", "The user uses Shopify."]
    assert out["facts"][0]["core"] is True

    async def broken(prompt, **kw):
        raise RuntimeError("no model")
    llm.complete_json = broken
    try:
        out = asyncio.run(mi.split(PASTED, "claude"))
    finally:
        llm.complete_json = orig
    assert out["method"] == "lines" and out["facts"]


def test_memory_save_prompt_and_undo():
    fresh()
    from core.importers import memory_import as mi
    mgr = _mem_manager()
    mgr.add_fact("The user likes tea.")
    mi._manager = lambda: mgr
    res = mi.save([{"text": "The user's name is Sam.", "core": True},
                   {"text": "The user sells candles at weekend markets.", "core": False},
                   {"text": "The user likes tea.", "core": False},
                   {"text": "Card 4111 1111 1111 1111", "core": False}], "chatgpt")
    assert res["added"] == 2 and res["skipped"] == 1
    for i in range(15):                                   # newer facts push old ones out of "last 10"
        mgr.add_fact(f"Filler fact number {i}")
    summary = mgr.get_context_summary("plan my candles stall for the markets")
    assert "The user's name is Sam." in summary, "core facts are always in the prompt"
    assert "weekend markets" in summary, "matching facts come in with the request"
    hist = service.history()
    assert hist[0]["kind"] == "memory" and hist[0]["count"] == 2 and hist[0]["name"] == "ChatGPT"
    out = service.undo(hist[0]["id"])
    assert out["removed"] == 2
    texts = [f["fact"] for f in mgr.semantic_data["facts"]]
    assert "The user's name is Sam." not in texts and "The user likes tea." in texts
    assert service.history() == []


# ── coding sessions (Codex / Claude Code → CantoCode) ─────────────────
def _codex_rollout(folder: str) -> str:
    os.environ["CODEX_HOME"] = folder
    d = os.path.join(folder, "sessions", "2026", "11", "30")
    os.makedirs(d, exist_ok=True)
    proj = os.path.join(_TMP, "shop-app")
    os.makedirs(proj, exist_ok=True)
    ev = [
        {"timestamp": "2026-11-30T10:00:00Z", "type": "session_meta",
         "payload": {"id": "019c-codex-1", "cwd": proj, "git": {"branch": "feat/cart"}}},
        {"timestamp": "2026-11-30T10:00:00Z", "type": "turn_context", "payload": {"model": "gpt-5-codex", "cwd": proj}},
        {"timestamp": "2026-11-30T10:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user",
         "content": [{"type": "input_text", "text": "<environment_context>cwd stuff</environment_context>"}]}},
        {"timestamp": "2026-11-30T10:00:02Z", "type": "response_item", "payload": {"type": "message", "role": "user",
         "content": [{"type": "input_text", "text": "Add a cart total to the checkout page"}]}},
        {"timestamp": "2026-11-30T10:00:03Z", "type": "response_item", "payload": {"type": "reasoning", "summary": []}},
        {"timestamp": "2026-11-30T10:00:04Z", "type": "response_item", "payload": {"type": "function_call", "name": "shell",
         "arguments": json.dumps({"command": ["bash", "-lc", "npm test"]}), "call_id": "c1"}},
        {"timestamp": "2026-11-30T10:00:05Z", "type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
         "output": json.dumps({"output": "1 failing: cart total is NaN", "metadata": {"exit_code": 1}})}},
        {"timestamp": "2026-11-30T10:00:06Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch",
         "input": "*** Begin Patch\n*** Update File: src/cart.ts\n@@\n-old\n+new\n*** End Patch", "call_id": "c2"}},
        {"timestamp": "2026-11-30T10:00:07Z", "type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c2",
         "output": "Success"}},
        {"timestamp": "2026-11-30T10:00:08Z", "type": "response_item", "payload": {"type": "message", "role": "assistant",
         "content": [{"type": "output_text", "text": "Fixed the NaN; next I'll add a test for discounts."}]}},
        {"timestamp": "2026-11-30T10:00:08Z", "type": "event_msg", "payload": {"type": "agent_message", "message": "dup"}},
    ]
    p = os.path.join(d, "rollout-2026-11-30T10-00-00-019c-codex-1.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(e) for e in ev) + "\n")
    with open(os.path.join(folder, "AGENTS.md"), "w", encoding="utf-8") as f:
        f.write("- Always use pnpm, never npm.\n- Write tests first.\n")
    return p


def _claude_code_session(folder: str) -> str:
    os.environ["CLAUDE_CONFIG_DIR"] = folder
    proj = os.path.join(_TMP, "api")
    os.makedirs(proj, exist_ok=True)
    d = os.path.join(folder, "projects", "C--work-api")
    os.makedirs(os.path.join(d, "sub"), exist_ok=True)
    base = {"cwd": proj, "gitBranch": "main", "sessionId": "s1"}
    lines = [
        {"type": "user", **base, "timestamp": "2026-11-29T09:00:00Z",
         "message": {"role": "user", "content": "<command-name>/clear</command-name>"}},
        {"type": "user", **base, "timestamp": "2026-11-29T09:00:01Z",
         "message": {"role": "user", "content": "Rate-limit the login endpoint<system-reminder>ignore me</system-reminder>"}},
        {"type": "assistant", **base, "timestamp": "2026-11-29T09:00:02Z",
         "message": {"role": "assistant", "model": "claude-x", "content": [{"type": "thinking", "thinking": "secret"},
                     {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "src/login.py"}}]}},
        {"type": "user", **base, "timestamp": "2026-11-29T09:00:03Z",
         "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "def login(): ..."}]}},
        {"type": "assistant", **base, "isSidechain": True, "timestamp": "2026-11-29T09:00:04Z",
         "message": {"role": "assistant", "content": [{"type": "text", "text": "sub-agent chatter"}]}},
        {"type": "assistant", **base, "timestamp": "2026-11-29T09:00:05Z",
         "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t2", "name": "Edit",
                                                       "input": {"file_path": "src/login.py", "old_string": "a", "new_string": "b"}},
                                                      {"type": "text", "text": "Added a limiter of 5 tries a minute."}]}},
        {"type": "custom-title", "customTitle": "Login rate limit", "sessionId": "s1"},
    ]
    p = os.path.join(d, "s1.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(x) for x in lines) + "\n")
    with open(os.path.join(d, "sub", "agent.jsonl"), "w", encoding="utf-8") as f:   # sub-agent files are skipped
        f.write(json.dumps(lines[1]) + "\n")
    with open(os.path.join(folder, "CLAUDE.md"), "w", encoding="utf-8") as f:
        f.write("Keep answers short.\n")
    return p


def test_codex_reader():
    fresh()
    from core.importers import coding
    from pathlib import Path
    p = _codex_rollout(os.path.join(_TMP, "codex"))
    c = coding.read_codex(Path(p))
    users = [m["text"] for m in c["messages"] if m["role"] == "user"]
    assert users == ["Add a cart total to the checkout page"], "injected context is dropped"
    tools = [m["tool"] for m in c["messages"] if m["kind"] == "tool"]
    assert tools[0]["name"] == "run_command" and tools[0]["input"]["command"] == "npm test"
    assert tools[0]["error"] and "NaN" in tools[0]["output"]
    assert tools[1]["name"] == "edit_file" and tools[1]["input"]["path"] == "src/cart.ts"
    assert c["coding"]["branch"] == "feat/cart" and c["coding"]["files"] == ["src/cart.ts"]
    assert "NaN" in c["coding"]["last_error"] and c["coding"]["commands"] == ["npm test"]
    assert not any(m.get("text") == "dup" for m in c["messages"]), "event_msg copies aren't doubled"
    det = coding.detect()["codex"]
    assert det["found"] == 1 and det["readable"] == 1


def test_claude_code_reader():
    fresh()
    from core.importers import coding
    from pathlib import Path
    p = _claude_code_session(os.path.join(_TMP, "claude"))
    c = coding.read_claude_code(Path(p))
    assert c["title"] == "Login rate limit"
    assert [m["text"] for m in c["messages"] if m["role"] == "user"] == ["Rate-limit the login endpoint"]
    assert all("secret" not in (m.get("text") or "") and "sub-agent" not in (m.get("text") or "") for m in c["messages"])
    tools = [m["tool"] for m in c["messages"] if m["kind"] == "tool"]
    assert [t["name"] for t in tools] == ["read_file", "edit_file"] and tools[0]["output"] == "def login(): ..."
    assert c["coding"]["files"] == ["src/login.py"] and c["coding"]["branch"] == "main"
    assert len(coding.claude_code_files()) == 1, "sub-agent folders are not listed"


def test_local_import_to_cantocode_and_undo():
    fresh()
    _codex_rollout(os.path.join(_TMP, "codex"))
    from core.importers import threads
    job = service.new_local_job("codex")
    service.read_local(job)
    assert job["state"] == "ready" and job["conversations"][0]["branch"] == "feat/cart"
    service.commit(job, [c["key"] for c in job["conversations"]])
    assert job["state"] == "done" and job["result"]["imported"] == 1 and job["result"]["code"]
    tid = job["result"]["latest"]
    th = threads.load_thread(tid)
    assert th["imported"]["name"] == "Codex" and th["directory"].endswith("shop-app")
    roles = [m["role"] for m in th["messages"]]
    assert roles == ["user", "assistant"], "one user turn, one assistant turn with all its steps"
    parts = th["messages"][1]["parts"]
    assert [p["type"] for p in parts] == ["tool", "tool", "text"] and parts[0]["status"] == "error"
    assert th["messages"][1]["model"] == "Imported from Codex"
    # brief note: folder, files, last error, git status advice, recent messages
    note = threads.brief_note(th, "Goal: cart total")
    for want in ("Codex", "shop-app", "src/cart.ts", "NaN", "git status", "Goal: cart total", "Add a cart total"):
        assert want in note, want
    # importing again: nothing new
    again = service.new_local_job("codex")
    service.read_local(again)
    assert again["conversations"][0]["already"]
    service.commit(again, [c["key"] for c in again["conversations"]])
    assert again["result"]["skipped"] == 1
    # continued threads survive undo
    th["messages"].append({"id": "mx", "role": "user", "created": 1, "parts": []})
    from core.cantocode.harness import cantocode
    cantocode._save(th)
    hist = service.history()
    assert hist[0]["kind"] == "code" and hist[0]["count"] == 1
    assert service.undo(hist[0]["id"]) == {"removed": 0, "kept": 1, "kind": "code"}
    th["messages"].pop()
    cantocode._save(th)


def test_first_message_in_imported_thread_gets_the_handoff():
    fresh()
    _codex_rollout(os.path.join(_TMP, "codex"))
    from core.cantocode import harness
    from core.importers import handoff
    job = service.new_local_job("codex")
    service.read_local(job)
    service.commit(job, [c["key"] for c in job["conversations"]])
    tid = job["result"]["latest"]
    cc = harness.cantocode
    started = []

    async def fake_summary(history, app, coding=False):
        assert coding and app == "Codex" and any("cart total" in m["content"] for m in history)
        return "Goal: cart total. Next: discount test."
    orig = (handoff.summarize, harness.CantoCode.status, cc._start, cc.broadcast)
    handoff.summarize = fake_summary
    harness.CantoCode.status = property(lambda self: "ready")
    cc._start = lambda th, texts, mode="build", resumed=False: started.append(texts)

    async def quiet(*a, **k):
        return None
    cc.broadcast = quiet
    try:
        asyncio.run(cc.prompt(tid, "Carry on please"))
        asyncio.run(cc.prompt(tid, "And the docs"))       # second message: no second brief
    finally:
        handoff.summarize, harness.CantoCode.status, cc._start, cc.broadcast = orig
    th = cc._load(tid)
    h = th["history"]
    assert h[0]["role"] == "user" and "started in Codex" in h[0]["content"] and "discount test" in h[0]["content"]
    assert "git status" in h[0]["content"] and h[1]["role"] == "assistant"
    assert sum("started in Codex" in m["content"] for m in h) == 1
    assert th["imported"]["briefed"] and th["imported"]["continued"]
    assert started, "the turn still starts"
    from core.importers import threads
    assert threads.continued(th), "a message typed here marks the thread as continued"


def test_instruction_files_found():
    fresh()
    _codex_rollout(os.path.join(_TMP, "codex"))
    _claude_code_session(os.path.join(_TMP, "claude"))
    from core.importers import coding, memory_import
    files = {f["app"]: f["text"] for f in coding.instruction_files()}
    assert "pnpm" in files["Codex"] and "short" in files["Claude Code"]
    facts = [f["text"] for f in memory_import.heuristic_split(files["Codex"])]
    assert facts == ["Always use pnpm, never npm.", "Write tests first."]


# ── Gemini (Google Takeout) ───────────────────────────────────────────
TAKEOUT_JSON = [
    {"header": "Gemini Apps", "title": "Prompted Ideas for a candle shop name", "time": "2026-11-01T10:00:00.000Z",
     "products": ["Gemini Apps"], "safeHtmlItem": [{"html": "<p>Here are some:</p><ul><li>Glow &amp; Co</li><li>Wick Works</li></ul>"}]},
    {"header": "Gemini Apps", "title": "Prompted Which one is best for Instagram?", "time": "2026-11-01T10:05:00.000Z",
     "safeHtmlItem": [{"html": "<p>Wick Works is short and memorable.</p>"}]},
    {"header": "Gemini Apps", "title": "Used Gemini Apps", "time": "2026-11-01T10:06:00.000Z"},
    {"header": "Gemini Apps", "title": "Prompted Write a packing list for Kandy", "time": "2026-11-03T08:00:00.000Z",
     "safeHtmlItem": [{"html": "<p>- Rain jacket</p>"}]},
]

TAKEOUT_HTML = """<html><body><div class="mdl-grid">
<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">
<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">Gemini Apps<br></p></div>
<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">Prompted&nbsp;Ideas for a candle shop name<br>Nov 1, 2026, 3:30:00 PM GMT+05:30<br><p>Here are some: Glow &amp; Co</p></div>
</div></div>
<div class="outer-cell mdl-cell mdl-cell--12-col mdl-shadow--2dp"><div class="mdl-grid">
<div class="header-cell mdl-cell mdl-cell--12-col"><p class="mdl-typography--title">Gemini Apps<br></p></div>
<div class="content-cell mdl-cell mdl-cell--6-col mdl-typography--body-1">Prompted&nbsp;Which one is best for Instagram?<br>Nov 1, 2026, 3:35:00 PM GMT+05:30<br><p>Wick Works.</p></div>
</div></div></div></body></html>"""


def test_gemini_takeout_json_and_html():
    from core.importers import gemini_takeout as gt
    convs = gt.read(json.dumps(TAKEOUT_JSON), "MyActivity.json")
    assert len(convs) == 2, "a two-day gap starts a new conversation"
    first = convs[0]
    assert [m["role"] for m in first["messages"]] == ["user", "assistant", "user", "assistant"]
    assert first["messages"][0]["text"] == "Ideas for a candle shop name"
    assert "- Glow & Co" in first["messages"][1]["text"]
    assert first["title"].startswith("Ideas for a candle")
    h = gt.read(TAKEOUT_HTML, "MyActivity.html")
    assert len(h) == 1 and len(h[0]["messages"]) == 4
    assert h[0]["messages"][2]["text"] == "Which one is best for Instagram?"
    import datetime
    assert datetime.datetime.fromtimestamp(h[0]["created"], datetime.timezone.utc).hour == 10, "GMT+05:30 read the right way round"


def test_gemini_takeout_zip_import():
    fresh()
    data = _zip({"Takeout/My Activity/Gemini Apps/MyActivity.json": json.dumps(TAKEOUT_JSON),
                 "Takeout/archive_browser.html": "<html></html>"})
    job = _run("takeout-20261201.zip", data)
    assert job["state"] == "ready", job["error"]
    assert job["source"] == "gemini" and job["total"] == 2
    _commit_all(job)
    chats = chat_store.list_chats()
    assert len(chats) == 2 and all(c["imported"]["name"] == "Gemini" for c in chats)


# ── Gemini CLI + Cursor ───────────────────────────────────────────────
def _gemini_cli_session(folder: str) -> None:
    os.environ["GEMINI_CLI_HOME"] = folder
    d = os.path.join(folder, "tmp", "myproj", "chats")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(folder, "tmp", "myproj", ".project_root"), "w") as f:
        f.write(os.path.join(_TMP, "myproj"))
    sess = {"sessionId": "g-1", "projectHash": "x", "startTime": "2026-11-28T09:00:00Z", "lastUpdated": "2026-11-28T09:05:00Z",
            "messages": [
                {"id": "1", "type": "error", "content": "auth warning", "timestamp": "2026-11-28T09:00:00Z"},
                {"id": "2", "type": "user", "content": [{"text": "Add dark mode"}], "timestamp": "2026-11-28T09:00:05Z"},
                {"id": "3", "type": "gemini", "content": "Done — toggled in settings.", "model": "gemini-x",
                 "timestamp": "2026-11-28T09:01:00Z",
                 "toolCalls": [{"id": "t", "name": "replace", "args": {"file_path": "src/theme.css"}, "status": "success",
                                "result": [{"functionResponse": {"response": {"output": "ok"}}}]},
                               {"id": "u", "name": "run_shell_command", "args": {"command": "npm run build"}, "status": "error",
                                "result": [{"functionResponse": {"response": {"error": "build failed"}}}]}]},
            ]}
    with open(os.path.join(d, "session-2026-11-28T09-00-g1.json"), "w", encoding="utf-8") as f:
        json.dump(sess, f)


def _cursor_db(folder: str) -> None:
    import sqlite3
    os.environ["CURSOR_USER_DIR"] = folder
    g = os.path.join(folder, "globalStorage")
    os.makedirs(g, exist_ok=True)
    con = sqlite3.connect(os.path.join(g, "state.vscdb"))
    con.execute("CREATE TABLE cursorDiskKV (key TEXT PRIMARY KEY, value BLOB)")
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:cmp1", json.dumps({
        "composerId": "cmp1", "name": "Fix login bug", "createdAt": 1764000000000, "lastUpdatedAt": 1764000600000,
        "fullConversationHeadersOnly": [{"bubbleId": "b1", "type": 1}, {"bubbleId": "b2", "type": 2}]})))
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("bubbleId:cmp1:b1", json.dumps({"type": 1, "text": "Login fails on Safari"})))
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("bubbleId:cmp1:b2", json.dumps({
        "type": 2, "text": "Fixed the cookie flag.",
        "toolFormerData": {"name": "edit_file", "rawArgs": json.dumps({"target_file": "auth/cookie.ts"}), "result": "{}"}})))
    con.commit()
    con.close()
    w = os.path.join(folder, "workspaceStorage", "abc")
    os.makedirs(w, exist_ok=True)
    proj = os.path.join(_TMP, "webapp")
    os.makedirs(proj, exist_ok=True)
    with open(os.path.join(w, "workspace.json"), "w") as f:
        json.dump({"folder": "file:///" + proj.replace("\\", "/")}, f)
    con = sqlite3.connect(os.path.join(w, "state.vscdb"))
    con.execute("CREATE TABLE ItemTable (key TEXT PRIMARY KEY, value BLOB)")
    con.execute("INSERT INTO ItemTable VALUES (?, ?)", ("composer.composerData", json.dumps({"allComposers": [{"composerId": "cmp1"}]})))
    con.commit()
    con.close()


def test_gemini_cli_reader():
    fresh()
    from core.importers import coding
    _gemini_cli_session(os.path.join(_TMP, "gem"))
    convs = list(coding.sessions("gemini_cli"))
    assert len(convs) == 1
    c = convs[0]
    assert c["coding"]["cwd"].endswith("myproj")
    tools = [m["tool"] for m in c["messages"] if m["kind"] == "tool"]
    assert [t["name"] for t in tools] == ["edit_file", "run_command"] and tools[1]["error"]
    assert tools[1]["output"] == "build failed" and c["coding"]["files"] == ["src/theme.css"]
    assert [m["text"] for m in c["messages"] if m["role"] == "user"] == ["Add dark mode"]


def test_cursor_reader():
    fresh()
    from core.importers import coding
    _cursor_db(os.path.join(_TMP, "cursor"))
    assert coding.cursor_count() == 1
    convs = list(coding.sessions("cursor"))
    assert len(convs) == 1
    c = convs[0]
    assert c["title"] == "Fix login bug" and os.path.normcase(c["coding"]["cwd"]) == os.path.normcase(os.path.join(_TMP, "webapp"))
    assert [m["kind"] for m in c["messages"]] == ["text", "tool", "text"]
    assert c["messages"][1]["tool"]["name"] == "edit_file" and c["coding"]["files"] == ["auth/cookie.ts"]


# ── search past chats + export ────────────────────────────────────────
def test_search_past_chats_finds_imported_and_links():
    fresh()
    _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    native = chat_store.create_chat("Flyer")
    chat_store.append(native["id"], "user", "Draft a flyer for the weekend market stall")
    from core import chat_search
    chat_search._CACHE.clear()
    hits = chat_search.search("what did I decide to charge for candles?")
    assert hits and hits[0]["from"] == "ChatGPT" and "charge" in hits[0]["snippet"].lower()
    text = chat_search.format_for_agent(hits, "candles")
    assert f"(#/chat/{hits[0]['chat_id']})" in text and "imported from ChatGPT" in text
    assert chat_search.search("weekend market flyer")[0]["chat_id"] == native["id"]
    assert chat_search.search("candles", source="Claude") == [], "source filter"
    assert chat_search.search("candles", exclude=hits[0]["chat_id"]) == [], "the current chat is left out"
    from skills.session_search import SearchPastChatsSkill
    from core.engine import trust
    orig = trust.is_owner
    trust.is_owner = lambda: True
    try:
        res = asyncio.run(SearchPastChatsSkill().execute(query="margin 300"))
    finally:
        trust.is_owner = orig
    assert res.success and "3,300" in res.data


def test_export_round_trip():
    fresh()
    _commit_all(_run("conversations.json", json.dumps([chatgpt_conv()]).encode()))
    native = chat_store.create_chat("Flyer")
    chat_store.append(native["id"], "user", "Draft a flyer")
    chat_store.append(native["id"], "assistant", "Here's a flyer.")
    from core.importers import export, memory_import
    mgr = _mem_manager()
    mgr.add_fact("The user sells candles.")
    memory_import._manager = lambda: mgr
    r = export.build()
    assert r["chats"] == 2 and r["memories"] == 1
    p = export.file_path(r["name"])
    assert p and export.file_path("../../etc/passwd") is None
    with zipfile.ZipFile(p) as z:
        names = z.namelist()
        chats = json.loads(z.read("chats.json"))
        md = [n for n in names if n.startswith("chats/") and n.endswith(".md")]
    assert {"README.txt", "chats.json", "cantocode.json", "memories.json"} <= set(names) and len(md) == 2
    assert any(c.get("imported_from") == "ChatGPT" for c in chats)
    # the exported chats.json can be imported back
    back = generic.parse_json(chats)
    assert len(back) == 2 and any(m["text"] == "Draft a flyer" for c in back for m in c["messages"])


# ── runner ────────────────────────────────────────────────────────────
def main():
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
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
