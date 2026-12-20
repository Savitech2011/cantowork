"""
CantoWork — export a video project to a desktop editor

Turns a video CantoWork made (a HyperFrames composition) into a project the
user can keep editing in DaVinci Resolve, Final Cut Pro or Premiere Pro:

  <export folder>/
    <name>.fcpxml          Final Cut Pro + DaVinci Resolve (FCPXML 1.8)
    <name> (Premiere).xml  Premiere Pro + DaVinci Resolve (FCP7 XML / xmeml 4)
    On-screen text.srt     every text clip with its timing, for retyping titles
    README.txt             how to open it, and what each track holds
    media/                 every clip, image, voiceover and music file used,
                           the transparent graphics layer and the finished video

Tracks, bottom to top: Background (the composition's solid colour), the
footage and images at their exact times and trims, Graphics (text, shapes
and motion CantoWork drew, rendered once with transparency so it sits on top
of the footage), and Finished video (the full render, switched off, for
comparison). Audio clips keep their timing and level.

Any other video file can be exported too: it becomes a one-clip timeline.

The parsing and XML writing here are plain functions so they can be tested
without rendering; export() does the rendering and copying.
"""
from __future__ import annotations

import os
import re
import shutil
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from xml.sax.saxutils import escape, quoteattr

from utils.logger import get_logger

log = get_logger(__name__)

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v", ".avi"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
_STAMP_RE = re.compile(r"^(.*)_\d{8}_\d{6}$")      # library copies: <name>_YYYYMMDD_HHMMSS.mp4


# ── model ────────────────────────────────────────────────────────────────
@dataclass
class Clip:
    id: str
    kind: str                 # video · image · audio · graphic
    start: float
    duration: float
    track: int = 0
    src: str = ""             # resolved absolute path (media clips)
    media_start: float = 0.0  # in-point inside the source
    volume: float = 1.0
    muted: bool = False
    text: str = ""            # graphic clips: the words shown
    name: str = ""
    enabled: bool = True
    lane: int = 0             # video lane, filled in by assign_lanes
    alane: int = 0            # audio lane (negative), filled in by assign_lanes
    source_duration: float = 0.0
    has_audio: bool = False
    width: int = 0
    height: int = 0


@dataclass
class Timeline:
    name: str
    width: int
    height: int
    fps: int
    duration: float
    clips: list[Clip] = field(default_factory=list)
    background: str = ""      # ffmpeg colour, e.g. 0x0a1f44
    warnings: list[str] = field(default_factory=list)


# ── parsing ──────────────────────────────────────────────────────────────
_VOID = {"img", "br", "hr", "source", "meta", "link", "input", "wbr", "area", "base", "col", "embed",
         "param", "track"}


def _num(v, default=0.0) -> float:
    try:
        return float(str(v).strip().rstrip("s"))
    except (TypeError, ValueError):
        return default


class _CompParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root: dict | None = None
        self.clips: list[dict] = []
        self.stack: list[tuple[str, dict | None]] = []   # (tag, clip dict collecting text)
        self.styles: list[str] = []
        self._in_style = False
        self._in_script = False

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        if tag == "style":
            self._in_style = True
        elif tag == "script":
            self._in_script = True
        if "data-composition-id" in a and self.root is None:
            self.root = a
        elif "data-start" in a:
            c = {"tag": tag, "attrs": a, "text": []}
            self.clips.append(c)
            if tag not in _VOID:
                self.stack.append((tag, c))
                return
        elif tag == "source" and self.clips and self.clips[-1]["tag"] in ("video", "audio") \
                and not self.clips[-1]["attrs"].get("src"):
            self.clips[-1]["attrs"]["src"] = a.get("src", "")
        if tag not in _VOID:
            self.stack.append((tag, None))

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        elif tag == "script":
            self._in_script = False
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self._in_style:
            self.styles.append(data)
            return
        if self._in_script:
            return
        if data.strip():
            for _, c in self.stack:
                if c is not None:
                    c["text"].append(data.strip())


def _kind(tag: str, src: str) -> str:
    ext = os.path.splitext(src.split("?")[0])[1].lower()
    if tag == "video" or (src and ext in VIDEO_EXTS):
        return "video"
    if tag == "audio" or (src and ext in AUDIO_EXTS):
        return "audio"
    if tag == "img" or (src and ext in IMAGE_EXTS):
        return "image"
    return "graphic"


_NAMED = {"black": "0x000000", "white": "0xffffff"}


def _css_color(value: str) -> str:
    """A solid CSS colour as an ffmpeg colour, or '' (gradients, images, transparent)."""
    v = value.strip().lower().replace("!important", "").strip()
    if not v or any(k in v for k in ("gradient", "url(", "transparent", "var(", "inherit", "initial")):
        return ""
    v = v.split()[0] if not v.startswith("rgb") else v
    m = re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v)
    if m:
        h = m[1]
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return "0x" + h
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)", v)
    if m:
        if m[4] is not None and float(m[4]) < 1:
            return ""
        return "0x" + "".join(f"{min(255, int(x)):02x}" for x in m.groups()[:3])
    if v in _NAMED:
        return _NAMED[v]
    if re.fullmatch(r"[a-z]{3,20}", v):
        return v                      # ffmpeg knows the CSS colour names
    return ""


def _background(styles: str, root_attrs: dict) -> str:
    inline = root_attrs.get("style", "")
    m = re.search(r"background(?:-color)?\s*:\s*([^;]+)", inline)
    if m and _css_color(m[1]):
        return _css_color(m[1])
    found = ""
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", styles):
        sels = [s.strip() for s in sel.split(",")]
        if not any(s in ("html", "body", "#root", ":root") or "data-composition-id" in s for s in sels):
            continue
        for m in re.finditer(r"background(?:-color)?\s*:\s*([^;]+)", body):
            col = _css_color(m[1])
            if col:
                found = col               # later rules win, like CSS
    return found


def resolve_src(src: str, project_dir: str, comp_dir: str) -> str:
    if not src or re.match(r"^[a-z]+://", src, re.I) or src.startswith("data:"):
        return ""
    src = urllib.parse.unquote(src.split("?")[0].split("#")[0])
    for base in (project_dir, comp_dir):
        p = os.path.normpath(os.path.join(base, src.lstrip("/")))
        if os.path.isfile(p):
            return p
    return ""


def parse_composition(html: str, name: str, project_dir: str, comp_dir: str) -> Timeline:
    p = _CompParser()
    p.feed(html)
    root = p.root or {}
    width = int(_num(root.get("data-width"), 1920)) or 1920
    height = int(_num(root.get("data-height"), 1080)) or 1080
    fps = int(round(_num(root.get("data-fps"), 30))) or 30
    tl = Timeline(name=name, width=width, height=height, fps=fps,
                  duration=_num(root.get("data-duration"), 0.0),
                  background=_background("".join(p.styles), root))
    for c in p.clips:
        a = c["attrs"]
        src_attr = a.get("src", "")
        kind = _kind(c["tag"], src_attr)
        clip = Clip(id=a.get("id", "") or f"clip{len(tl.clips) + 1}", kind=kind,
                    start=_num(a.get("data-start")), duration=_num(a.get("data-duration")),
                    track=int(_num(a.get("data-track-index"), 0)),
                    media_start=_num(a.get("data-media-start")),
                    volume=_num(a.get("data-volume"), 1.0) if a.get("data-volume", "") != "" else 1.0,
                    muted="muted" in a,
                    text=" ".join(c["text"])[:400])
        if kind != "graphic":
            clip.src = resolve_src(src_attr, project_dir, comp_dir)
            if not clip.src:
                tl.warnings.append(f"Couldn't find the file for '{clip.id}' ({src_attr or 'no source'}), "
                                   "so it is only in the graphics layer and finished video.")
                clip.kind = "graphic"
            clip.name = os.path.basename(clip.src) if clip.src else clip.id
        else:
            clip.name = clip.text[:60] or clip.id
        tl.clips.append(clip)
    if tl.duration <= 0:
        tl.duration = max((c.start + c.duration for c in tl.clips), default=0.0)
    return tl


# ── layout ───────────────────────────────────────────────────────────────
def _overlaps(a: Clip, b: Clip) -> bool:
    return a.start < b.start + b.duration - 1e-6 and b.start < a.start + a.duration - 1e-6


def assign_lanes(clips: list[Clip], first: int = 1, step: int = 1, attr: str = "lane") -> int:
    """Pack clips into as few lanes as possible while keeping layering: a clip
    on a higher data-track-index always sits above one it overlaps on a lower
    track. Lanes count up from `first` by `step` (-1 for audio). Returns the
    next free lane."""
    placed: list[tuple[Clip, int]] = []
    for c in sorted(clips, key=lambda c: (c.track, c.start)):
        level = 0
        for o, lv in placed:
            if o.track < c.track and _overlaps(c, o):
                level = max(level, lv + 1)
        while any(lv == level and _overlaps(c, o) for o, lv in placed):
            level += 1
        setattr(c, attr, first + level * step)
        placed.append((c, level))
    used = max((lv for _, lv in placed), default=-1) + 1
    return first + used * step


# ── time ─────────────────────────────────────────────────────────────────
def frames(sec: float, fps: int) -> int:
    return max(0, int(round(sec * fps)))


def _t(sec_or_frames, fps: int, is_frames=False) -> str:
    n = sec_or_frames if is_frames else frames(sec_or_frames, fps)
    return "0s" if n == 0 else f"{n}/{fps}s"


def file_url(path: str, localhost: bool = False) -> str:
    p = os.path.abspath(path).replace("\\", "/")
    if not p.startswith("/"):
        p = "/" + p
    return ("file://localhost" if localhost else "file://") + urllib.parse.quote(p, safe="/:")


def _db(volume: float) -> str:
    import math
    if volume <= 0.0001:
        return "-96dB"
    return f"{20 * math.log10(volume):.1f}dB"


# ── FCPXML 1.8 (Final Cut Pro, DaVinci Resolve) ──────────────────────────
def to_fcpxml(tl: Timeline) -> str:
    fps = tl.fps
    total = frames(tl.duration, fps)
    res: list[str] = [f'<format id="r0" frameDuration="1/{fps}s" width="{tl.width}" height="{tl.height}"/>']
    assets: dict[tuple, str] = {}
    img_formats: dict[tuple, str] = {}
    nid = [1]

    def rid():
        r = f"r{nid[0]}"
        nid[0] += 1
        return r

    def asset_for(c: Clip) -> str:
        visual = c.kind in ("video", "image")
        with_audio = c.has_audio and (c.kind == "audio" or (c.kind == "video" and not c.muted))
        key = (c.src, visual, with_audio)
        if key in assets:
            return assets[key]
        r = rid()
        fmt = ""
        if c.kind == "image":
            fk = (c.width or tl.width, c.height or tl.height)
            if fk not in img_formats:
                f_id = rid()
                img_formats[fk] = f_id
                res.append(f'<format id="{f_id}" name="FFVideoFormatRateUndefined" '
                           f'width="{fk[0]}" height="{fk[1]}"/>')
            fmt = f' format="{img_formats[fk]}"'
        elif visual:
            fmt = ' format="r0"'
        dur = "0s" if c.kind == "image" else _t(c.source_duration or c.media_start + c.duration, fps)
        audio = ' audioSources="1" audioChannels="2" audioRate="48000"' if with_audio else ""
        res.append(
            f'<asset id="{r}" name={quoteattr(os.path.basename(c.src))} start="0s" duration="{dur}" '
            f'hasVideo="{1 if visual else 0}" hasAudio="{1 if with_audio else 0}"{fmt}{audio} '
            f'src={quoteattr(file_url(c.src))}/>')
        assets[key] = r
        return r

    items: list[str] = []
    for c in sorted(tl.clips, key=lambda c: (c.lane if c.kind != "audio" else 1000 - c.alane, c.start)):
        if c.kind == "graphic" or not c.src:
            continue
        lane = c.alane if c.kind == "audio" else c.lane
        r = asset_for(c)
        off = _t(c.start, fps)
        dur = _t(c.duration, fps)
        en = "" if c.enabled else ' enabled="0"'
        name = quoteattr(c.name or c.id)
        if c.kind == "image":
            items.append(f'<video ref="{r}" lane="{lane}" offset="{off}" name={name} start="0s" '
                         f'duration="{dur}"{en}/>')
        else:
            vol = f'<adjust-volume amount="{_db(c.volume)}"/>' if c.kind == "audio" and abs(c.volume - 1) > 0.01 else ""
            role = ' audioRole="dialogue"' if c.kind == "audio" else ""
            items.append(f'<asset-clip ref="{r}" lane="{lane}" offset="{off}" name={name} '
                         f'start="{_t(c.media_start, fps)}" duration="{dur}"{role}{en}>{vol}</asset-clip>'
                         if vol else
                         f'<asset-clip ref="{r}" lane="{lane}" offset="{off}" name={name} '
                         f'start="{_t(c.media_start, fps)}" duration="{dur}"{role}{en}/>')
    body = "\n            ".join(items)
    resources = "\n    ".join(res)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.8">
  <resources>
    {resources}
  </resources>
  <library>
    <event name="CantoWork">
      <project name={quoteattr(tl.name)}>
        <sequence format="r0" duration="{_t(total, fps, True)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">
          <spine>
            <gap name="Timeline" offset="0s" start="0s" duration="{_t(total, fps, True)}">
            {body}
            </gap>
          </spine>
        </sequence>
      </project>
    </event>
  </library>
</fcpxml>
"""


# ── FCP7 XML / xmeml 4 (Premiere Pro, DaVinci Resolve) ───────────────────
def to_xmeml(tl: Timeline) -> str:
    fps = tl.fps
    rate = f"<rate><timebase>{fps}</timebase><ntsc>FALSE</ntsc></rate>"
    files: dict[str, str] = {}
    n = [0]

    def file_el(c: Clip) -> str:
        if c.src in files:
            return f'<file id="{files[c.src]}"/>'
        fid = f"file-{len(files) + 1}"
        files[c.src] = fid
        dur = frames(c.duration if c.kind == "image" else (c.source_duration or c.media_start + c.duration), fps)
        media = ""
        if c.kind in ("video", "image"):
            media += (f"<video><samplecharacteristics>{rate}<width>{c.width or tl.width}</width>"
                      f"<height>{c.height or tl.height}</height></samplecharacteristics></video>")
        if c.has_audio:
            media += ("<audio><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate>"
                      "</samplecharacteristics><channelcount>2</channelcount></audio>")
        return (f'<file id="{fid}"><name>{escape(os.path.basename(c.src))}</name>'
                f"<pathurl>{escape(file_url(c.src, localhost=True))}</pathurl>{rate}<duration>{dur}</duration>"
                f"<media>{media}</media></file>")

    def clipitem(c: Clip, audio: bool) -> str:
        n[0] += 1
        start, end = frames(c.start, fps), frames(c.start + c.duration, fps)
        src_in = 0 if c.kind == "image" else frames(c.media_start, fps)
        src_out = src_in + (end - start)
        dur = (end - start) if c.kind == "image" else frames(c.source_duration or c.media_start + c.duration, fps)
        extra = ""
        if audio:
            extra += "<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>"
            if abs(c.volume - 1) > 0.01:
                extra += ("<filter><effect><name>Audio Levels</name><effectid>audiolevels</effectid>"
                          "<effectcategory>audiolevels</effectcategory><effecttype>audiolevels</effecttype>"
                          "<mediatype>audio</mediatype><parameter><parameterid>level</parameterid>"
                          "<name>Level</name><valuemin>0</valuemin><valuemax>3.98109</valuemax>"
                          f"<value>{max(0.0, c.volume):.4f}</value></parameter></effect></filter>")
        return (f'<clipitem id="clipitem-{n[0]}"><name>{escape(c.name or c.id)}</name>'
                f"<enabled>{'TRUE' if c.enabled else 'FALSE'}</enabled><duration>{dur}</duration>{rate}"
                f"<start>{start}</start><end>{end}</end><in>{src_in}</in><out>{src_out}</out>"
                f"{file_el(c)}{extra}</clipitem>")

    vis = [c for c in tl.clips if c.kind in ("video", "image") and c.src]
    aud = [c for c in tl.clips if c.src and c.has_audio and (c.kind == "audio" or (c.kind == "video" and not c.muted))]
    v_tracks = []
    for lane in sorted({c.lane for c in vis}):
        items = "".join(clipitem(c, False) for c in sorted(vis, key=lambda c: c.start) if c.lane == lane)
        v_tracks.append(f"<track>{items}</track>")
    a_tracks = []
    for lane in sorted({c.alane for c in aud}, reverse=True):
        items = "".join(clipitem(c, True) for c in sorted(aud, key=lambda c: c.start) if c.alane == lane)
        a_tracks.append(f"<track>{items}</track>")
    total = frames(tl.duration, fps)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE xmeml>
<xmeml version="4">
  <sequence id="sequence-1">
    <name>{escape(tl.name)}</name>
    <duration>{total}</duration>
    {rate}
    <timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>
    <media>
      <video>
        <format><samplecharacteristics>{rate}<width>{tl.width}</width><height>{tl.height}</height><pixelaspectratio>square</pixelaspectratio><anamorphic>FALSE</anamorphic></samplecharacteristics></format>
        {''.join(v_tracks)}
      </video>
      <audio>
        <numOutputChannels>2</numOutputChannels>
        <format><samplecharacteristics><depth>16</depth><samplerate>48000</samplerate></samplecharacteristics></format>
        {''.join(a_tracks)}
      </audio>
    </media>
  </sequence>
</xmeml>
"""


# ── captions ─────────────────────────────────────────────────────────────
def _srt_time(sec: float) -> str:
    ms = int(round(max(0.0, sec) * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def to_srt(tl: Timeline) -> str:
    cues = [c for c in tl.clips if c.kind == "graphic" and c.text.strip()]
    out = []
    for i, c in enumerate(sorted(cues, key=lambda c: (c.start, c.track)), 1):
        out.append(f"{i}\n{_srt_time(c.start)} --> {_srt_time(c.start + c.duration)}\n{c.text.strip()}\n")
    return "\n".join(out)


def readme(tl: Timeline, has_graphics: bool, has_reference: bool, notes: list[str]) -> str:
    tracks = []
    if tl.background:
        tracks.append("- Background: the video's solid background colour.")
    tracks.append("- Footage and images: every clip at its exact time and trim, on as few tracks as possible.")
    if has_graphics:
        tracks.append("- Graphics: the text, shapes and motion CantoWork drew, as one transparent video "
                      "on top of the footage. Delete it to start the titles fresh.")
    if has_reference:
        tracks.append("- Finished video: the full CantoWork render, switched off. Turn it on to compare.")
    tracks.append("- Audio: voiceover, music and sound at their times and levels.")
    lines = [
        f"{tl.name} — exported from CantoWork",
        "",
        "Open it:",
        f"- DaVinci Resolve: File > Import > Timeline… and pick {tl.name}.fcpxml (or the Premiere .xml).",
        f"- Final Cut Pro: File > Import > XML… and pick {tl.name}.fcpxml.",
        f"- Premiere Pro: File > Import… and pick {tl.name} (Premiere).xml.",
        "",
        "The timeline files point at the media folder next to them on this computer. If you move the",
        "folder or open it on another computer, use your editor's Relink / Link Media and point it at",
        "the media folder.",
        "",
        "Tracks, bottom to top:",
        *tracks,
        "",
        "On-screen text.srt lists every piece of text with its timing, so you can retype titles or",
        "import it as captions.",
    ]
    if notes:
        lines += ["", "Notes:"] + [f"- {n}" for n in notes]
    return "\n".join(lines) + "\n"


# ── locating a project ───────────────────────────────────────────────────
def find_composition(video: str, comp_dir: str) -> str | None:
    """A composition name for `video` (a name, a composition path, or a
    rendered / library copy of one), or None."""
    v = (video or "").strip().strip('"')
    if not v:
        return None
    stem = os.path.splitext(os.path.basename(v))[0]
    for cand in (v, stem, (_STAMP_RE.match(stem) or [None, None])[1]):
        if cand and os.path.isfile(os.path.join(comp_dir, f"{cand}.html")):
            return cand
    return None


def newest_composition(comp_dir: str) -> str | None:
    try:
        names = [f for f in os.listdir(comp_dir) if f.endswith(".html") and "__" not in f]
    except OSError:
        return None
    if not names:
        return None
    names.sort(key=lambda f: os.path.getmtime(os.path.join(comp_dir, f)), reverse=True)
    return names[0][:-5]


# ── graphics layer ───────────────────────────────────────────────────────
_GFX_STYLE = """
<style id="cantowork-graphics-layer">
html, body, #root, [data-composition-id] { background: transparent !important; background-color: transparent !important; }
%s
</style>
"""


def graphics_html(html: str, hide_ids: list[str]) -> str:
    """The composition with its footage, images and sound taken out and the
    background made transparent, for a render that holds only the graphics."""
    # HyperFrames draws video frames itself, so CSS can't hide footage: swap
    # each exported media element for an empty placeholder with the same id
    # and timing (animations that target it still find it).
    for i in hide_ids:
        if not i:
            continue
        idq = re.escape(i)
        pat = re.compile(r"<(video|audio)\b[^>]*\bid=[\"']" + idq + r"[\"'][^>]*>.*?</\1\s*>"
                         r"|<img\b[^>]*\bid=[\"']" + idq + r"[\"'][^>]*/?>", re.I | re.S)

        def _placeholder(m):
            tag = m.group(0)
            keep = " ".join(re.findall(r"\b(?:id|class|style|data-start|data-duration|data-track-index)"
                                       r"=(?:\"[^\"]*\"|'[^']*')", tag.split(">", 1)[0]))
            return f"<div {keep}></div>"
        html = pat.sub(_placeholder, html, count=1)
    rules = ""
    if hide_ids:
        sel = ", ".join(f"#{re.sub(r'[^A-Za-z0-9_-]', '', i)}" for i in hide_ids if i)
        rules = f"{sel} {{ visibility: hidden !important; }}"
    style = _GFX_STYLE % rules
    html = re.sub(r"<audio\b", "<audio muted", html, flags=re.I)
    html = re.sub(r'data-volume="[^"]*"', 'data-volume="0"', html)
    if re.search(r"</head>", html, re.I):
        return re.sub(r"</head>", lambda _: style + "</head>", html, count=1, flags=re.I)
    return style + html


# ── export ───────────────────────────────────────────────────────────────
def _videos_root() -> str:
    home = os.path.expanduser("~")
    for sub in ("Videos", "Movies"):
        p = os.path.join(home, sub)
        if os.path.isdir(p):
            return p
    return home


def _free(path: str) -> int:
    try:
        return shutil.disk_usage(path).free
    except OSError:
        return 0


def pick_export_root(need_bytes: int) -> str:
    """<Videos>/CantoWork/Editor exports, unless that drive is too full for
    this export; then the first other local drive with room."""
    default = os.path.join(_videos_root(), "CantoWork", "Editor exports")
    want = need_bytes + 2 * 1024 ** 3
    probe_at = default
    while not os.path.exists(probe_at) and os.path.dirname(probe_at) != probe_at:
        probe_at = os.path.dirname(probe_at)
    if _free(probe_at) >= want or os.name != "nt":
        return default
    import string
    home_drive = os.path.splitdrive(default)[0].upper()
    for letter in string.ascii_uppercase[2:]:
        d = f"{letter}:\\"
        if d.upper().startswith(home_drive) or not os.path.isdir(d):
            continue
        if _free(d) >= want:
            return os.path.join(d, "CantoWork", "Editor exports")
    return default


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name).strip(" .") or "video"


def _unique_dir(root: str, name: str) -> str:
    safe = _safe(name)
    path = os.path.join(root, safe)
    n = 2
    while os.path.exists(path):
        path = os.path.join(root, f"{safe} ({n})")
        n += 1
    os.makedirs(os.path.join(path, "media"), exist_ok=True)
    return path


def _copy_media(src: str, media_dir: str, used: dict) -> str:
    key = os.path.normcase(os.path.abspath(src))
    if key in used:
        return used[key]
    base = os.path.basename(src)
    stem, ext = os.path.splitext(base)
    dest = os.path.join(media_dir, base)
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(media_dir, f"{stem} ({n}){ext}")
        n += 1
    shutil.copy2(src, dest)
    used[key] = dest
    return dest


def _fill_from_probe(c: Clip):
    from utils import ffmpeg
    try:
        info = ffmpeg.probe(c.src)
    except Exception as e:                      # unreadable: keep the timing we have
        log.warning("probe failed for %s: %s", c.src, e)
        info = {}
    c.source_duration = float(info.get("duration") or 0.0)
    c.has_audio = bool(info.get("has_audio")) and c.kind != "image"
    c.width = int(info.get("width") or 0)
    c.height = int(info.get("height") or 0)
    if c.duration <= 0:
        c.duration = max(0.0, c.source_duration - c.media_start)


async def _make_background(color: str, w: int, h: int, out: str) -> bool:
    from utils import ffmpeg
    good, _ = await ffmpeg.run(["-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}", "-frames:v", "1", out])
    return good and os.path.isfile(out)


def _existing_render(name: str, project_dir: str, comp_path: str) -> str:
    """A render of this composition that is newer than its last edit."""
    for d in (r"D:\hyperframes-cache\renders", os.path.join(project_dir, "renders")):
        p = os.path.join(d, f"{name}.mp4")
        if os.path.isfile(p) and os.path.getmtime(p) >= os.path.getmtime(comp_path):
            return p
    return ""


async def export(video: str = "", graphics_layer: bool = True, output_root: str = "",
                 progress=None) -> dict:
    """Export a CantoWork video (composition name, rendered copy, or any video
    file) to an editor project folder. Returns {folder, files, notes, ...}."""
    from utils import ffmpeg
    from utils.hyperframes_helper import hyperframes_helper as hf

    async def say(text):
        if progress:
            try:
                await progress(text)
            except Exception:
                pass

    if not ffmpeg.available():
        raise RuntimeError("FFmpeg isn't available, so the media can't be read. Install it with "
                           "`winget install Gyan.FFmpeg` and try again.")
    comp_dir = hf.compositions_path
    name = find_composition(video, comp_dir) if video else newest_composition(comp_dir)
    notes: list[str] = []
    html = ""

    if name:
        html = hf.read_composition(name)
        tl = parse_composition(html, name, hf.project_path, comp_dir)
        title = (hf.load_meta(name).get("research") or {}).get("title") or ""
        m = re.search(r"<title>([^<]{1,80})</title>", html, re.I)
        tl.name = re.sub(r"\s+", " ", title or (m[1].strip() if m else "") or name).strip()
    else:
        path = os.path.abspath(os.path.expanduser(video.strip().strip('"'))) if video else ""
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(
                f"No CantoWork video or file called '{video}'. Pass the video's name (as used by "
                "edit_video) or the path of a video file.")
        c = Clip(id="clip1", kind="video", start=0.0, duration=0.0, src=path,
                 name=os.path.basename(path))
        _fill_from_probe(c)
        if not c.width:
            raise RuntimeError(f"{os.path.basename(path)} doesn't have a video track.")
        try:
            fps = int(round(ffmpeg.probe(path).get("fps") or 30)) or 30
        except Exception:
            fps = 30
        tl = Timeline(name=os.path.splitext(os.path.basename(path))[0], width=c.width,
                      height=c.height, fps=fps, duration=c.duration, clips=[c])
        graphics_layer = False

    media = [c for c in tl.clips if c.kind != "graphic" and c.src]
    for c in media:
        if not c.source_duration and not c.width:
            _fill_from_probe(c)
    gfx_clips = [c for c in tl.clips if c.kind == "graphic"]
    need = sum(os.path.getsize(c.src) for c in media if os.path.isfile(c.src))
    if name and graphics_layer and gfx_clips:
        need += int(tl.width * tl.height * tl.fps * tl.duration * 0.6)   # rough alpha-video size
    folder = _unique_dir(output_root or pick_export_root(need), tl.name)
    media_dir = os.path.join(folder, "media")
    used: dict = {}

    await say(f"Copying {len(media)} media file{'s' if len(media) != 1 else ''}…")
    for c in media:
        c.src = _copy_media(c.src, media_dir, used)

    visual = [c for c in media if c.kind in ("video", "image")]
    audio = [c for c in media if c.has_audio and (c.kind == "audio" or (c.kind == "video" and not c.muted))]
    first = 1
    if tl.background and name:
        bg = os.path.join(media_dir, "Background.png")
        if await _make_background(tl.background, tl.width, tl.height, bg):
            tl.clips.insert(0, Clip(id="background", kind="image", start=0.0, duration=tl.duration,
                                    src=bg, name="Background", lane=1, width=tl.width, height=tl.height))
            first = 2
    next_lane = assign_lanes(visual, first=first)
    assign_lanes(audio, first=-1, step=-1, attr="alane")

    has_graphics = has_reference = False
    if name:
        comp_path = hf.composition_path(name)
        render = _existing_render(name, hf.project_path, comp_path)
        if graphics_layer and gfx_clips:
            await say("Rendering the graphics layer with transparency (about as long as a normal render)…")
            gname = f"{name}__gfx"
            hide = [c.id for c in media]
            hf.write_composition(gname, graphics_html(html, hide))

            async def gp(pct, label):
                await say(f"Rendering the graphics layer… {int(pct)}%")
            try:
                out = await hf.render(gname, output_name=f"{gname}.mov", fmt="mov", progress_callback=gp)
            finally:
                try:
                    os.remove(hf.composition_path(gname))
                except OSError:
                    pass
            if out:
                dest = os.path.join(media_dir, "Graphics layer.mov")
                shutil.move(out, dest)
                g = Clip(id="graphics", kind="video", start=0.0, duration=tl.duration, src=dest,
                         name="Graphics", muted=True, lane=next_lane)
                _fill_from_probe(g)
                g.duration = tl.duration
                tl.clips.append(g)
                has_graphics = True
                next_lane += 1
            else:
                notes.append("The graphics layer couldn't be rendered, so text and motion graphics are "
                             "only in the finished video.")
                log.warning("graphics layer render failed: %s", hf.last_error)
        if not render:
            await say("Rendering the finished video for reference…")

            async def rp(pct, label):
                await say(f"Rendering the finished video… {int(pct)}%")
            render = await hf.render(name, progress_callback=rp) or ""
        if render:
            dest = os.path.join(media_dir, "Finished video.mp4")
            shutil.copy2(render, dest)
            r = Clip(id="finished", kind="video", start=0.0, duration=tl.duration, src=dest,
                     name="Finished video (reference)", muted=True, enabled=False, lane=next_lane)
            _fill_from_probe(r)
            r.duration = tl.duration
            tl.clips.append(r)
            has_reference = True
        if not gfx_clips:
            notes.append("This video has no separate text or graphics clips, so there is no graphics layer.")
    else:
        notes.append("This file isn't a CantoWork project, so it comes in as one clip.")

    notes += tl.warnings
    await say("Writing the timeline files…")
    files = {
        "fcpxml": os.path.join(folder, f"{_safe(tl.name)}.fcpxml"),
        "premiere": os.path.join(folder, f"{_safe(tl.name)} (Premiere).xml"),
        "readme": os.path.join(folder, "README.txt"),
    }
    with open(files["fcpxml"], "w", encoding="utf-8") as f:
        f.write(to_fcpxml(tl))
    with open(files["premiere"], "w", encoding="utf-8") as f:
        f.write(to_xmeml(tl))
    srt = to_srt(tl)
    if srt:
        files["text"] = os.path.join(folder, "On-screen text.srt")
        with open(files["text"], "w", encoding="utf-8") as f:
            f.write(srt)
    with open(files["readme"], "w", encoding="utf-8") as f:
        f.write(readme(tl, has_graphics, has_reference, notes))
    return {
        "folder": folder, "files": files, "notes": notes, "name": tl.name,
        "duration": tl.duration, "width": tl.width, "height": tl.height, "fps": tl.fps,
        "video_tracks": len({c.lane for c in tl.clips if c.lane > 0 and c.src}),
        "audio_tracks": len({c.alane for c in tl.clips if c.alane < 0 and c.src}),
        "clips": sum(1 for c in tl.clips if c.src),
        "graphics_layer": has_graphics, "reference": has_reference,
    }
