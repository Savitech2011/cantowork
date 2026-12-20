"""Run log with undo — tests (real files in a temp folder, no app needed).

    .venv/Scripts/python.exe tests/test_changes.py
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from core import changes  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-changes-test-")
changes.use_root(os.path.join(_TMP, "journal"))
W = os.path.join(_TMP, "work")
os.makedirs(W)
RUN = {"run_id": "run-1", "chat_id": "chat-1", "source": "chat"}


class R:
    def __init__(self, success=True, data="", metadata=None):
        self.success, self.data, self.metadata = success, data, metadata or {}


def p(name):
    return os.path.join(W, name)


def write(name, text):
    with open(p(name), "w", encoding="utf-8") as f:
        f.write(text)


def read(name):
    with open(p(name), encoding="utf-8") as f:
        return f.read()


def tool(name, args, action, result=None, run=RUN):
    ctx = changes.before(name, args, run)
    action()
    return changes.after(ctx, result or R())


def test_create_edit_delete_and_undo():
    e = tool("write_file", {"path": p("notes.txt"), "content": "v1"}, lambda: write("notes.txt", "v1"))
    assert [x["title"] for x in e] == ["Created notes.txt"]
    write("keep.txt", "original")
    e2 = tool("edit_file", {"path": p("keep.txt")}, lambda: write("keep.txt", "agent edit"))
    assert e2[0]["title"] == "Edited keep.txt"
    e3 = tool("manage_files", {"action": "delete", "path": p("keep.txt")}, lambda: os.remove(p("keep.txt")))
    assert e3[0]["title"] == "Deleted keep.txt"
    # undo in reverse: deleted → back (agent edit), edited → original, created → trash
    changes.undo(e3[0]["id"])
    assert read("keep.txt") == "agent edit"
    changes.undo(e2[0]["id"])
    assert read("keep.txt") == "original"
    changes.undo(e[0]["id"])
    assert not os.path.exists(p("notes.txt"))
    trashed = os.listdir(os.path.join(_TMP, "journal", "trash", e[0]["id"]))
    assert trashed == ["notes.txt"]                         # recoverable, not wiped
    try:
        changes.undo(e[0]["id"])
        raise AssertionError("second undo should fail")
    except changes.UndoError as ex:
        assert "already undone" in str(ex)


def test_conflict_needs_force():
    write("draft.md", "mine")
    e = tool("write_file", {"path": p("draft.md")}, lambda: write("draft.md", "agent"))
    write("draft.md", "my later edit")                       # the user changed it afterwards
    try:
        changes.undo(e[0]["id"])
        raise AssertionError("should be a conflict")
    except changes.UndoError as ex:
        assert ex.conflict and "changed again" in str(ex)
    assert read("draft.md") == "my later edit"               # nothing touched without force
    changes.undo(e[0]["id"], force=True)
    assert read("draft.md") == "mine"


def test_move_and_move_back():
    write("report.pdf", "pdf")
    os.makedirs(p("Archive"))
    e = tool("manage_files", {"action": "move", "path": p("report.pdf"), "destination": p("Archive")},
             lambda: shutil.move(p("report.pdf"), p("Archive")))
    assert [x["title"] for x in e] == ["Moved report.pdf"] and "Archive" in e[0]["detail"]   # no extra "folder changed"
    changes.undo(e[0]["id"])
    assert os.path.exists(p("report.pdf")) and not os.path.exists(os.path.join(p("Archive"), "report.pdf"))


def test_file_mentioned_in_result():
    def make():
        write("Proposal.docx", "doc")
    e = tool("generate_document", {"title": "Proposal"}, make, R(data=f"Saved the document to {p('Proposal.docx')}"))
    assert [x["title"] for x in e] == ["Created Proposal.docx"]


def test_failed_tool_and_unchanged_files_log_nothing():
    write("same.txt", "x")
    assert tool("write_file", {"path": p("same.txt")}, lambda: None) == []
    assert tool("write_file", {"path": p("fail.txt")}, lambda: write("fail.txt", "y"), R(success=False)) == []
    assert tool("read_file", {"path": p("same.txt")}, lambda: None) == []
    blobs = os.path.join(_TMP, "journal", "blobs")
    assert not os.path.isdir(blobs) or all(os.listdir(os.path.join(blobs, d)) for d in os.listdir(blobs))


def test_outside_actions_are_logged_without_undo():
    run = {"run_id": "run-2", "chat_id": "chat-1", "source": "chat"}
    e = tool("use_plugin", {"action": "execute", "app": "gmail", "tool": "GMAIL_SEND_EMAIL"}, lambda: None, run=run)
    assert e and e[0]["kind"] == "app" and e[0]["undo"] is None and "can't take it back" in e[0]["reason"]
    assert tool("use_plugin", {"action": "execute", "app": "gmail", "tool": "GMAIL_FETCH_EMAILS"}, lambda: None, run=run) == []
    c = tool("run_command", {"command": "pip install requests"}, lambda: None, run=run)
    assert c[0]["kind"] == "command" and "pip install" in c[0]["detail"]
    try:
        changes.undo(c[0]["id"])
        raise AssertionError("commands can't be undone")
    except changes.UndoError as ex:
        assert "can't be reversed" in str(ex)


def test_runs_listing_and_undo_run():
    run = {"run_id": "run-3", "chat_id": "chat-2", "source": "chat"}
    tool("write_file", {"path": p("a.txt")}, lambda: write("a.txt", "a"), run=run)
    tool("write_file", {"path": p("b.txt")}, lambda: write("b.txt", "b"), run=run)
    tool("use_plugin", {"action": "execute", "tool": "SLACK_SEND_MESSAGE"}, lambda: None, run=run)
    changes.set_run_title("run-3", "Write two notes and tell the team")
    rows = changes.runs(limit=10)
    r3 = next(r for r in rows if r["run_id"] == "run-3")
    assert r3["title"] == "Write two notes and tell the team" and len(r3["entries"]) == 3 and r3["undoable"] == 2
    assert [r["run_id"] for r in changes.runs(kind="outside")][:1] in (["run-3"], ["run-2"])
    res = changes.undo_run("run-3")
    assert len(res["undone"]) == 2 and not res["failed"]
    assert not os.path.exists(p("a.txt")) and not os.path.exists(p("b.txt"))
    summary = changes.summary_for_run("run-3")
    assert sum(1 for s in summary if s["undone"]) == 2 and sum(1 for s in summary if not s["can_undo"]) == 1


def test_folder_delete_and_restore():
    os.makedirs(p("Photos/2026"))
    write("Photos/2026/a.jpg", "img")
    e = tool("manage_files", {"action": "delete", "path": p("Photos"), "is_dir": True}, lambda: shutil.rmtree(p("Photos")))
    assert e[0]["title"] == "Deleted Photos"
    changes.undo(e[0]["id"])
    assert read("Photos/2026/a.jpg") == "img"


def test_through_the_real_tool_path():
    """A whole chat turn: the orchestrator runs a tool via _execute_skill; the saved reply carries the changes."""
    import asyncio
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import test_verify as tv
    from core import activity
    from core.orchestrator import CantoOrchestrator
    from skills.base_skill import SkillResult

    target = p("from-chat.txt")

    class WriteSkill:
        name, timeout = "write_file", 10

        def get_tool_definition(self):
            return {"type": "function", "function": {"name": "write_file", "parameters": {"type": "object", "properties": {
                "path": {"type": "string"}, "content": {"type": "string"}}}}}

        async def execute(self, progress_callback=None, path="", content=""):
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return SkillResult(success=True, data=f"Wrote {path}")

    brain = tv.ScriptedBrain([("tool", "write_file", {"path": target, "content": "hello"}), ("text", "Done, I wrote the file.")])

    async def go():
        async def emit(ev):
            pass
        with activity.Turn("", emit) as turn:
            o = CantoOrchestrator.__new__(CantoOrchestrator)
            o.brain, o.uploaded_files, o.pending_routine = brain, [], None
            o.skills = {"write_file": WriteSkill()}

            async def nothing(*a, **k):
                return None
            o._announce_skill_start = o._announce_skill_result = o._speak_if_voice = o._handle_pending_routine_reply = nothing
            text = await o._process_message("write hello to a file", ui=tv._UI(turn))
            return text, turn.record()
    text, rec = asyncio.run(go())
    assert os.path.exists(target) and text.startswith("Done")
    assert rec.get("run_id") and [c["title"] for c in rec["changes"]] == ["Created from-chat.txt"]
    rows = changes.runs(limit=5)
    assert rows[0]["run_id"] == rec["run_id"] and rows[0]["title"] == "write hello to a file"
    changes.undo(rec["changes"][0]["id"])
    assert not os.path.exists(target)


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
    changes.use_root(None)
    shutil.rmtree(_TMP, ignore_errors=True)
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
