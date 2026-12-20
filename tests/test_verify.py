"""Check-before-done — unit tests + scripted end-to-end turns (no network, no real model).

    .venv/Scripts/python.exe tests/test_verify.py

The end-to-end tests run the real orchestrator turn loop with a scripted
"model": it makes a file with a tool, says it's done, gets sent back by the
check, fixes (or doesn't), and the test reads what the user would get.
"""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import traceback
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from core import outputs, verify  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-verify-test-")
outputs._index_path = lambda: os.path.join(_TMP, "outputs.json")      # never touch the real index


def _pdf(path: str, pages: int = 1):
    from pypdf import PdfWriter
    w = PdfWriter()
    for _ in range(pages):
        w.add_blank_page(width=200, height=200)
    with open(path, "wb") as f:
        w.write(f)
    return path


def _write(name: str, data: bytes | str) -> str:
    p = os.path.join(_TMP, name)
    with open(p, "wb" if isinstance(data, bytes) else "w", **({} if isinstance(data, bytes) else {"encoding": "utf-8"})) as f:
        f.write(data)
    return p


# ── file checks ──────────────────────────────────────────────────────────
def test_good_files_pass():
    assert verify.check_file(_pdf(os.path.join(_TMP, "ok.pdf"))) == ""
    assert verify.check_file(_write("ok.csv", "a,b\n1,2\n")) == ""
    assert verify.check_file(_write("ok.json", '{"a": 1}')) == ""
    assert verify.check_file(_write("ok.md", "# Title\n")) == ""
    from PIL import Image
    Image.new("RGB", (4, 4)).save(os.path.join(_TMP, "ok.png"))
    assert verify.check_file(os.path.join(_TMP, "ok.png")) == ""
    p = os.path.join(_TMP, "ok.docx")
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", "<w:document/>")
        z.writestr("[Content_Types].xml", "<Types/>")
    assert verify.check_file(p) == ""


def test_broken_files_fail():
    assert "empty" in verify.check_file(_write("empty.pdf", b""))
    assert "isn't a real PDF" in verify.check_file(_write("fake.pdf", b"hello world, not a pdf"))
    good = open(_pdf(os.path.join(_TMP, "cut-src.pdf")), "rb").read()
    assert "cut off" in verify.check_file(_write("cut.pdf", good[: len(good) // 2]))
    assert "damaged" in verify.check_file(_write("bad.xlsx", b"PK\x03\x04garbage"))
    assert "won't open" in verify.check_file(_write("bad.json", "{oops"))
    assert "no rows" in verify.check_file(_write("blank.csv", "\n\n"))
    assert "won't open" in verify.check_file(_write("bad.png", b"\x89PNG not really"))
    assert "doesn't exist" in verify.check_file(os.path.join(_TMP, "missing.pdf"))


# ── links ────────────────────────────────────────────────────────────────
def test_links_in_skips_local_and_dupes():
    text = ("See https://example.com/a and https://cantowork.vercel.app/download, again "
            "https://cantowork.vercel.app/download. Local http://localhost:5055/x, (https://news.site/story).")
    assert verify.links_in(text) == ["https://cantowork.vercel.app/download", "https://news.site/story"]


def test_link_status_rules():
    import httpx

    def handler(request):
        code = {"/gone": 404, "/blocked": 403, "/ok": 200, "/err": 503}[request.url.path]
        return httpx.Response(code)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return [await verify._check_link(c, f"https://s.example.org{p}") for p in ("/gone", "/blocked", "/ok", "/err")]
    gone, blocked, ok, err = asyncio.run(run())
    assert "doesn't exist" in gone and blocked == "" and ok == "" and err == ""


# ── review parsing ───────────────────────────────────────────────────────
def test_parse_review():
    assert verify.parse_review('{"missing": [], "unsupported": []}') == []
    out = verify.parse_review('<think>hmm</think>Sure: {"missing": ["the Sinhala version"], '
                              '"unsupported": ["says it emailed Kamal"]}')
    assert out == ["Not done yet: the Sinhala version", "Claimed but not done: says it emailed Kamal"]
    assert verify.parse_review("no json here") == []
    assert verify.parse_review('{"missing": "not a list"') == []


def test_labels():
    r = {"problems": [], "checked_files": 2, "checked_links": 1}
    assert verify.summary_label(r) == "Checked 2 files and 1 link: all good"
    r = {"problems": ["x"], "checked_files": 0, "checked_links": 0}
    assert verify.summary_label(r) == "Checked the answer against your request: found 1 problem"


# ── scripted end-to-end turns ────────────────────────────────────────────
class _Result:
    def __init__(self, data, success=True):
        self.success, self.data, self.error, self.metadata = success, data, None, {}

    def to_string(self):
        return self.data


class ScriptedBrain:
    """Plays back a list of replies: ('tool', name, args) or ('text', content).
    review: what the review call returns."""

    def __init__(self, script, review='{"missing": [], "unsupported": []}'):
        self.script = list(script)
        self.review = review
        self.notes: list[str] = []
        self.reviews = 0
        self.effort = "medium"
        self.model_failed = False
        self.hidden_tools = None
        self.pinned_fn = None
        self.conversation_history = []

    def _next(self):
        kind, *rest = self.script.pop(0)
        if kind == "tool":
            return {"type": "tool_call", "tool_calls": [{"id": f"c{len(self.script)}", "name": rest[0],
                                                         "arguments": rest[1]}]}
        return {"type": "text", "content": rest[0]}

    def set_interactive_ui(self, on): pass
    def begin_turn(self, m): pass
    def end_turn(self): pass
    def trim_history(self, **k): pass
    def shrink_old_tool_output(self, **k): pass

    async def think(self, *a, **k):
        return self._next()

    async def process_tool_results(self, results):
        return self._next()

    async def continue_turn(self, note="", role="system"):
        self.notes.append(note)
        return self._next()

    async def force_final_answer(self):
        return {"type": "text", "content": "forced"}

    async def _completion_with_fallback(self, messages, **k):
        import types
        self.reviews += 1
        return types.SimpleNamespace(content=self.review)


def _orchestrator(brain, tools):
    from core.orchestrator import CantoOrchestrator as Orchestrator
    o = Orchestrator.__new__(Orchestrator)
    o.brain = brain
    o.skills = {}
    o.uploaded_files = []
    o.pending_routine = None

    async def execute(name, args, progress_callback=None):
        return tools[name](args)

    async def nothing(*a, **k):
        return None
    o._execute_skill = execute
    o._announce_skill_start = nothing
    o._announce_skill_result = nothing
    o._speak_if_voice = nothing
    o._handle_pending_routine_reply = nothing
    return o


class _UI:
    def __init__(self, turn):
        self.turn = turn

    def show_skill_execution(self, *a): pass
    def add_thinking_step(self, *a, **k): pass
    def set_status(self, *a): pass

    def tool_start(self, name, args):
        self.turn.tool_start(name, args)

    def tool_end(self, name, args, result):
        self.turn.tool_end(name, args, result)


def _run_turn(brain, tools, message="Make me a one-page PDF report about our sales"):
    from core import activity

    async def emit(ev):
        pass

    async def go():
        with activity.Turn("", emit) as turn:          # no chat id: no task journal on disk
            o = _orchestrator(brain, tools)
            text = await o._process_message(message, ui=_UI(turn))
            return text, turn
    return asyncio.run(go())


def _make_pdf_tool(broken_first=True):
    calls = {"n": 0}

    def tool(args):
        calls["n"] += 1
        p = os.path.join(_TMP, f"report-{id(calls)}.pdf")
        if broken_first and calls["n"] == 1:
            with open(p, "wb") as f:
                f.write(b"%PDF-1.7 half written")
        else:
            _pdf(p)
        return _Result(f"Saved the report to {p}")
    return tool


def test_e2e_broken_file_is_fixed():
    brain = ScriptedBrain([
        ("tool", "generate_document", {"title": "Sales"}),
        ("text", "Done! Your sales report PDF is ready."),
        ("tool", "generate_document", {"title": "Sales", "retry": True}),      # fix round
        ("text", "Fixed: the report PDF is ready and opens properly."),
    ])
    text, turn = _run_turn(brain, {"generate_document": _make_pdf_tool(broken_first=True)})
    assert len(brain.notes) == 1 and "check before finishing" in brain.notes[0] and "cut off" in brain.notes[0]
    assert text.startswith("Fixed") and "Couldn't confirm" not in text
    labels = [s.get("label", "") for s in turn.steps if s.get("tool") == "verify_work"]
    assert labels[0].startswith("Checked 1 file") and "found 1 problem" in labels[0]
    assert labels[-1] == "Rechecked: fixed"
    assert brain.reviews == 1                                    # files made → one review


def test_e2e_unfixed_problem_is_told_plainly():
    brain = ScriptedBrain([
        ("tool", "generate_document", {"title": "Sales"}),
        ("text", "Done! Your sales report PDF is ready."),
        ("text", "All done, the report is ready."),                           # ignores the note
    ])
    text, _ = _run_turn(brain, {"generate_document": _make_pdf_tool(broken_first=True)})
    assert "Couldn't confirm everything" in text and "cut off" in text
    assert len(brain.notes) == 1                                 # only one fix round, no loop


def test_e2e_review_catches_missing_part():
    brain = ScriptedBrain([
        ("tool", "generate_document", {"title": "Sales"}),
        ("text", "Your English report is ready."),
        ("tool", "generate_document", {"title": "Sales (Sinhala)"}),
        ("text", "Both the English and Sinhala reports are ready."),
    ], review='{"missing": ["the Sinhala version of the report"], "unsupported": []}')
    text, _ = _run_turn(brain, {"generate_document": _make_pdf_tool(broken_first=False)},
                        message="Make the sales report in English and Sinhala")
    assert "Not done yet: the Sinhala version" in brain.notes[0]
    assert text.startswith("Both") and "Couldn't confirm" not in text   # review issues aren't re-reviewed


def test_e2e_good_work_goes_straight_through():
    brain = ScriptedBrain([
        ("tool", "generate_document", {"title": "Sales"}),
        ("text", "Your report is ready."),
    ])
    text, turn = _run_turn(brain, {"generate_document": _make_pdf_tool(broken_first=False)})
    assert text == "Your report is ready." and brain.notes == []
    assert [s["label"] for s in turn.steps if s.get("tool") == "verify_work"] == ["Checked 1 file: all good"]


def test_e2e_chat_without_tools_is_not_checked():
    brain = ScriptedBrain([("text", "Hi! How can I help?")])
    text, turn = _run_turn(brain, {}, message="hello")
    assert text == "Hi! How can I help?" and brain.reviews == 0
    assert not [s for s in turn.steps if s.get("tool") == "verify_work"]


def test_e2e_short_lookup_skips_review():
    brain = ScriptedBrain([("tool", "lookup", {"q": "weather"}), ("text", "It's 28°C and sunny.")])
    text, _ = _run_turn(brain, {"lookup": lambda a: _Result("28C sunny")}, message="weather?")
    assert brain.reviews == 0 and text == "It's 28°C and sunny."


# ── runner ────────────────────────────────────────────────────────────
def main():
    import shutil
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
