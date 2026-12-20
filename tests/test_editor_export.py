"""Editor export — fast unit tests (no rendering, no FFmpeg, no network).

    .venv/Scripts/python.exe tests/test_editor_export.py

Covers parsing a HyperFrames composition into a timeline, track packing,
the FCPXML / Premiere XML / SRT writers, and the graphics-layer HTML.
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import logging  # noqa: E402
logging.disable(logging.WARNING)

from utils import editor_export as ee  # noqa: E402

_TMP = tempfile.mkdtemp(prefix="cw-export-test-")
os.makedirs(os.path.join(_TMP, "assets"))
os.makedirs(os.path.join(_TMP, "compositions"))
for f in ("a.mp4", "b.mp4", "card.png", "vo.mp3", "music.mp3"):
    open(os.path.join(_TMP, "assets", f), "wb").close()

COMP = """<!DOCTYPE html><html><head><title>Test Promo</title>
<style> html, body { margin:0; background: #0A1F44; } .clip { position:absolute } </style></head>
<body><div id="root" data-composition-id="t" data-start="0" data-duration="10" data-width="1080" data-height="1920">
<video id="v1" class="clip" src="assets/a.mp4" muted data-start="0" data-duration="4" data-track-index="0" data-media-start="1.5"></video>
<div id="t1" class="clip" data-start="0" data-duration="4" data-track-index="1"><h1>Hello &amp; welcome</h1><p>to the show</p></div>
<video id="v2" class="clip" src="assets/b.mp4" muted data-start="4" data-duration="3" data-track-index="2"></video>
<img id="card" class="clip" src="assets/card.png" data-start="7" data-duration="3" data-track-index="3">
<video id="pip" class="clip" src="assets/b.mp4" muted data-start="5" data-duration="2" data-track-index="5"></video>
<audio id="vo" class="clip" src="assets/vo.mp3" data-start="0" data-duration="9" data-track-index="20" data-volume="1"></audio>
<audio id="bgm" class="clip" src="assets/music.mp3" data-start="0" data-duration="10" data-track-index="21" data-volume="0.25"></audio>
<video id="gone" class="clip" src="assets/missing.mp4" data-start="0" data-duration="1" data-track-index="9"></video>
<script>gsap.to("#t1", {opacity: 1});</script>
</div></body></html>"""


def _tl():
    tl = ee.parse_composition(COMP, "Test Promo", _TMP, os.path.join(_TMP, "compositions"))
    for c in tl.clips:
        if c.kind in ("video", "audio"):
            c.source_duration = 20.0
            c.has_audio = c.kind == "audio"
        if c.kind in ("video", "image"):
            c.width, c.height = 1080, 1920
    return tl


def test_parse_clips_and_settings():
    tl = _tl()
    assert (tl.width, tl.height, tl.fps, tl.duration) == (1080, 1920, 30, 10.0)
    assert tl.background == "0x0a1f44"
    kinds = {c.id: c.kind for c in tl.clips}
    assert kinds["v1"] == "video" and kinds["card"] == "image" and kinds["vo"] == "audio"
    assert kinds["t1"] == "graphic"
    assert kinds["gone"] == "graphic"                 # missing file falls back to graphics only
    assert any("missing.mp4" in w for w in tl.warnings)
    v1 = next(c for c in tl.clips if c.id == "v1")
    assert v1.media_start == 1.5 and v1.muted and v1.src.endswith("a.mp4")
    t1 = next(c for c in tl.clips if c.id == "t1")
    assert t1.text == "Hello & welcome to the show"   # script text is not included
    bgm = next(c for c in tl.clips if c.id == "bgm")
    assert abs(bgm.volume - 0.25) < 1e-9


def test_lane_packing_keeps_layering():
    tl = _tl()
    visual = [c for c in tl.clips if c.kind in ("video", "image") and c.src]
    nxt = ee.assign_lanes(visual, first=2)
    lane = {c.id: c.lane for c in visual}
    assert lane["v1"] == lane["v2"] == lane["card"] == 2     # back-to-back scenes share a track
    assert lane["pip"] == 3                                  # overlaps v2 from a higher track: above it
    assert nxt == 4
    audio = [c for c in tl.clips if c.kind == "audio"]
    ee.assign_lanes(audio, first=-1, step=-1, attr="alane")
    assert sorted(c.alane for c in audio) == [-2, -1]
    assert all(c.lane in (0,) for c in audio)                 # video lanes untouched


def test_fcpxml_is_valid_and_timed():
    tl = _tl()
    ee.assign_lanes([c for c in tl.clips if c.kind in ("video", "image") and c.src], first=1)
    ee.assign_lanes([c for c in tl.clips if c.kind == "audio"], first=-1, step=-1, attr="alane")
    root = ET.fromstring(ee.to_fcpxml(tl).split("\n", 2)[2])     # skip prolog + doctype
    assert root.get("version") == "1.8"
    clips = {e.get("name"): e for e in root.iter() if e.tag in ("asset-clip", "video")}
    a = clips["a.mp4"]
    assert a.get("offset") == "0s" and a.get("start") == "45/30s" and a.get("duration") == "120/30s"
    assert clips["card.png"].tag == "video" and clips["card.png"].get("offset") == "210/30s"
    music = clips["music.mp3"]
    assert int(music.get("lane")) < 0 and music.find("adjust-volume").get("amount") == "-12.0dB"
    srcs = [e.get("src") for e in root.iter("asset")]
    assert all(s.startswith("file:///") for s in srcs)
    assert len(srcs) == len(set(srcs))                          # b.mp4 used twice, one asset
    seq = root.find(".//sequence")
    assert seq.get("duration") == "300/30s"


def test_premiere_xml_tracks():
    tl = _tl()
    ee.assign_lanes([c for c in tl.clips if c.kind in ("video", "image") and c.src], first=1)
    ee.assign_lanes([c for c in tl.clips if c.kind == "audio"], first=-1, step=-1, attr="alane")
    tl.clips[0].enabled = False
    root = ET.fromstring(ee.to_xmeml(tl).split("\n", 2)[2])
    vtracks = root.findall("./sequence/media/video/track")
    atracks = root.findall("./sequence/media/audio/track")
    assert len(vtracks) == 2 and len(atracks) == 2
    items = {ci.findtext("name"): ci for ci in root.iter("clipitem")}
    a = items["a.mp4"]
    assert (a.findtext("start"), a.findtext("end"), a.findtext("in"), a.findtext("out")) == ("0", "120", "45", "165")
    assert a.findtext("enabled") == "FALSE"
    assert items["music.mp3"].find(".//parameter/value").text == "0.2500"
    paths = [p.text for p in root.iter("pathurl")]
    assert all(p.startswith("file://localhost/") for p in paths)


def test_srt_lists_text_clips():
    srt = ee.to_srt(_tl())
    assert "00:00:00,000 --> 00:00:04,000\nHello & welcome to the show" in srt


def test_graphics_html_removes_media():
    tl = _tl()
    out = ee.graphics_html(COMP, [c.id for c in tl.clips if c.kind != "graphic"])
    assert "<img" not in out and "<audio" not in out
    assert out.count("<video") == 1 and 'id="gone"' in out   # missing file stays in the graphics
    assert '<div id="v1" class="clip" data-start="0" data-duration="4" data-track-index="0"></div>' in out
    assert "background: transparent !important" in out
    assert 'gsap.to("#t1"' in out


def test_find_composition_names():
    d = os.path.join(_TMP, "compositions")
    open(os.path.join(d, "cd-abc.html"), "w").close()
    assert ee.find_composition("cd-abc", d) == "cd-abc"
    assert ee.find_composition(r"C:\x\cd-abc_20261202_120000.mp4", d) == "cd-abc"
    assert ee.find_composition("D:/renders/cd-abc.mp4", d) == "cd-abc"
    assert ee.find_composition("nope", d) is None


def test_css_colors():
    assert ee._css_color("#fff") == "0xffffff"
    assert ee._css_color("rgb(10, 31, 68)") == "0x0a1f44"
    assert ee._css_color("rgba(0,0,0,0.5)") == ""
    assert ee._css_color("linear-gradient(red, blue)") == ""
    assert ee._css_color("black") == "0x000000"


def test_file_urls_escape_spaces():
    u = ee.file_url(r"D:\AGENT FROM SCRATCH\a b.mp4")
    assert u == "file:///D:/AGENT%20FROM%20SCRATCH/a%20b.mp4"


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
