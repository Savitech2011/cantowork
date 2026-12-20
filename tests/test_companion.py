"""Pet screen companion: hotkey logic, board specs, dictation helpers (no Windows calls, no models)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from core.companion.hotkeys import ComboState, parse_combo, combo_label, SWITCH_WINDOW
from core.companion import board, dictate

ASK, DICT = parse_combo("Ctrl + Win"), parse_combo("Ctrl+Win+Alt")


def st():
    return ComboState({"ask": ASK, "dictate": DICT})


def names(evs):
    return [e[0] for e in evs]


def test_parse_combo():
    assert parse_combo("ctrl + windows") == frozenset({"ctrl", "win"})
    assert combo_label(DICT) == "Ctrl + Win + Alt"
    with pytest.raises(ValueError):
        parse_combo("Ctrl + K")
    with pytest.raises(ValueError):
        parse_combo("Ctrl")


def test_ask_waits_then_starts_and_ends():
    s = st()
    assert s.feed("down", "ctrl", now=0) == []
    assert s.feed("down", "win", now=0.05) == [("pending", "ask")]
    assert s.fire_pending("ask", now=0.2) == [("start", "ask")]
    ev = s.feed("up", "win", now=1.5)
    assert ev[0][0] == "end" and ev[0][1] == "ask" and abs(ev[0][2] - 1.3) < 1e-6
    # still holding ctrl: nothing new starts until everything is released
    assert s.feed("down", "win", now=1.6) == []
    s.feed("up", "win", now=1.7)
    s.feed("up", "ctrl", now=1.8)
    assert s.feed("down", "ctrl", now=2) == [] and s.feed("down", "win", now=2.1) == [("pending", "ask")]


def test_dictate_superset_wins():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("down", "win", now=0.01)
    assert s.feed("down", "alt", now=0.05) == [("start", "dictate")]
    assert s.fire_pending("ask", now=0.2) == []          # the pending ask was dropped


def test_ask_switches_to_dictate_shortly_after_starting():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("down", "win", now=0)
    s.fire_pending("ask", now=0.16)
    assert names(s.feed("down", "alt", now=0.3)) == ["cancel", "start"]
    assert s.active == "dictate"


def test_alt_late_does_not_switch():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("down", "win", now=0)
    s.fire_pending("ask", now=0.16)
    ev = s.feed("down", "alt", now=0.16 + SWITCH_WINDOW + 0.5)
    assert ev == [] and s.active == "ask"                   # too late to switch: keep listening to the question


def test_windows_shortcut_cancels():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("down", "win", now=0)
    s.fire_pending("ask", now=0.16)
    assert s.feed("other", now=0.4) == [("cancel", "ask")]   # Ctrl+Win+D etc.
    assert s.feed("up", "win", now=0.5) == []
    s.feed("up", "ctrl", now=0.6)
    s.feed("down", "ctrl", now=1)
    assert s.feed("down", "win", now=1) == [("pending", "ask")]


def test_shift_spoils_exact_match():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("down", "shift", now=0)
    assert s.feed("down", "win", now=0) == []


def test_ordinary_key_before_combo_spoils_it():
    s = st()
    s.feed("down", "ctrl", now=0)
    s.feed("other", now=0.1)                               # Ctrl+C
    assert s.feed("down", "win", now=0.2) == []


def test_board_validate_flow():
    spec = board.validate({
        "title": "How DNS works", "layout": "flow",
        "nodes": [{"id": "a", "text": "Browser", "icon": "laptop"}, {"id": "b", "text": "Resolver", "icon": "nope"},
                  {"id": "a", "text": "Dup id"}],
        "edges": [{"from": "a", "to": "b", "text": "asks"}, {"from": "a", "to": "zzz"}],
        "beats": [{"say": "Your browser asks.", "show": ["a"], "focus": "a"}, {"say": "  "}],
    })
    assert [n["id"] for n in spec["nodes"]] == ["a", "b", "ax"]
    assert spec["nodes"][1]["icon"] == ""
    assert len(spec["edges"]) == 1
    assert spec["beats"][0]["focus"] == "a"
    assert set(spec["beats"][-1]["show"]) >= {"b", "ax"}     # nothing is left off the board


def test_board_validate_needs_content():
    with pytest.raises(ValueError):
        board.validate({"layout": "timeline", "items": []})
    with pytest.raises(ValueError):
        board.validate({"layout": "3d", "parts": []})
    s = board.validate({"layout": "3d", "parts": [{"name": "Piston", "shape": "cylinder", "pos": [0, 99, 0],
                                                   "size": [1, -2, 1], "color": "red"}]})
    p = s["parts"][0]
    assert p["pos"][1] == 8 and p["size"][1] == 2 and p["color"] == "" and p["material"] == "matte"
    assert s["beats"] and s["beats"][0]["show"] == [p["id"]]


def test_board_sketch_marks_are_safe():
    s = board.validate({"layout": "sketch", "marks": [
        {"id": "t", "kind": "text", "at": [60, 70], "text": "An idea", "size": "title"},
        {"id": "b", "kind": "drawing", "box": [100, 150, 200, 200], "paths": ["M50 10 C20 10 15 50 35 65 Z"], "label": "Spark"},
        {"id": "x", "kind": "drawing", "box": [0, 0, 50, 50], "paths": ["<script>alert(1)</script>"]},
        {"id": "a", "kind": "arrow", "from": "b", "to": "x"},
        {"id": "a2", "kind": "arrow", "from": "b", "to": [700, 300]}],
        "beats": [{"say": "One", "show": ["t", "b", "x", "a"]}, {"say": "Two", "show": ["a2"]}]})
    ids = [m["id"] for m in s["marks"]]
    assert ids == ["t", "b", "a2"]                      # the unsafe drawing and the arrow to it are dropped
    assert s["beats"][0]["show"] == ["t", "b"] and s["beats"][1]["show"] == ["a2"]


def test_board_3d_parts():
    s = board.validate({"layout": "3d", "parts": [
        {"id": "c", "name": "Cylinder", "shape": "tube", "material": "glass", "pos": [0, 1, 0], "size": [1, 2, 0],
         "repeat": {"n": 4, "step": [1.1, 0, 0]}},
        {"id": "g", "shape": "lathe", "profile": [[0.2, 0], [0.4, 1]]}, {"id": "q", "shape": "lathe", "profile": []}]})
    c, g, q = s["parts"]
    assert c["repeat"] == {"n": 4, "step": [1.1, 0.0, 0.0]} and c["material"] == "glass"
    assert g["profile"] == [[0.2, 0.0], [0.4, 1.0]] and g["nolabel"] and q["shape"] == "cylinder"


def test_screen_questions_are_spotted():
    from core.companion.ask import refers_to_screen
    for q in ("Show me how to register in to this website", "How do I sign up here?", "where do I click to export",
              "Explain this error", "How can I change this to dark mode"):
        assert refers_to_screen(q), q
    for q in ("what is the capital of France", "write me an email to John", "how do I bake bread"):
        assert not refers_to_screen(q), q


def test_guide_drag_detection():
    from core.companion.guide import Guide
    got = []
    g = Guide.__new__(Guide)
    g._signal = lambda why, click=None: got.append(why)
    g.target, g.drop, g.action, g._down = (100, 100, 200, 140), (500, 400, 800, 460), "drag", None
    g.on_mouse("down", 150, 120); g.on_mouse("up", 151, 121)        # a plain click on the clip: keep waiting
    g.on_mouse("down", 150, 120); g.on_mouse("up", 600, 430)        # dragged onto the timeline
    g.on_mouse("down", 150, 120); g.on_mouse("up", 300, 300)        # dropped somewhere else
    assert got == ["drag_done", "drag_other"]
    g.action, g.drop = "click", None
    g.on_mouse("down", 150, 120)
    assert got[-1] == "click_target"


def test_snippets_and_style():
    snips = [{"id": "1", "trigger": "my address", "text": "12 Main St"}, {"id": "2", "trigger": "sign off", "text": "Cheers, S"}]
    assert dictate.exact_snippet("Insert my address.", snips) == "12 Main St"
    assert dictate.exact_snippet("paste my sign off", snips) == "Cheers, S"
    assert dictate.exact_snippet("I moved to a new address", snips) is None
    assert "chat app" in dictate.style_for("Slack.exe")
    assert "email" in dictate.style_for("chrome.exe", "Inbox (3) - Gmail")
    assert "code editor" in dictate.style_for("Code.exe")
