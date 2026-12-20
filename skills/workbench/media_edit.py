"""
CantoWork Workbench — edit any video or audio file with FFmpeg

One fast tool for everyday edits, no editor window: trim, cut out a part,
join clips, change speed, crop or resize, put text or captions on screen,
replace / mix / remove / extract audio, convert formats, grab a frame. The
result is saved next to the input (never over it) and handed to the chat as
a file card. Videos CantoWork made itself are better changed at the source
with edit_video, which edits the composition and re-renders it.
"""

import os
import re
import shutil
import tempfile

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok
from skills.workbench.shell import session_cwd
from utils import ffmpeg

ACTIONS = ["info", "trim", "cut", "join", "speed", "crop", "resize", "text", "captions",
           "replace_audio", "mix_audio", "remove_audio", "extract_audio", "convert", "frame"]
VIDEO_EXTS = {"mp4", "mov", "mkv", "webm", "m4v", "avi", "gif"}
AUDIO_EXTS = {"mp3", "wav", "m4a", "aac", "ogg", "flac", "opus"}
_X264 = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p"]
_AAC = ["-c:a", "aac", "-b:a", "160k"]
_POS = {"top": "y=h*0.07", "center": "y=(h-text_h)/2", "bottom": "y=h*0.86-text_h"}


def _secs(v) -> float | None:
    """12.5 · '12.5' · '1:05' · '00:01:05.2' → seconds."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    parts = str(v).strip().split(":")
    try:
        total = 0.0
        for p in parts:
            total = total * 60 + float(p)
        return total
    except ValueError:
        raise ValueError(f"'{v}' isn't a time (use seconds or mm:ss)")


def _stamp(sec: float) -> str:
    sec = max(0.0, sec)
    return f"{int(sec // 60)}:{sec % 60:04.1f}"


def _fpath(path: str) -> str:
    """A path inside a filter argument: forward slashes, colon escaped."""
    return path.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def _font() -> str:
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("segoeuib.ttf", "arialbd.ttf", "segoeui.ttf", "arial.ttf"):
        p = os.path.join(windir, "Fonts", name)
        if os.path.isfile(p):
            return p
    return ""


def _parse_srt(text: str) -> list[dict]:
    cues = []
    for block in re.split(r"\n\s*\n", text.replace("\r", "").strip()):
        lines = [l for l in block.split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = re.match(r"\s*([\d:.,]+)\s*-->\s*([\d:.,]+)", l)
            if m:
                cues.append({"start": _secs(m[1].replace(",", ".")), "end": _secs(m[2].replace(",", ".")),
                             "text": "\n".join(lines[i + 1:])})
                break
    return cues


class EditMediaTool(WorkbenchTool):
    tool_name = "edit_media"
    summary = ("Edit any video or audio file quickly with FFmpeg, no editor needed. Actions: "
               "info (length, size, streams), trim (keep start-end), cut (remove start-end), "
               "join (inputs in order), speed, crop (x/y/width/height or aspect like '9:16'), "
               "resize, text (a title or label, optionally only between start and end), "
               "captions (timed lines or an .srt file), replace_audio, mix_audio (add music under "
               "the original sound), remove_audio, extract_audio, convert (to mp4, webm, mov, mkv, "
               "gif, mp3, wav, m4a) and frame (save a still at start). Saves a new file next to the "
               "input and shows it in the chat. Chain edits by passing the previous output as input. "
               "For a video CantoWork made, prefer edit_video, which re-renders it from source.")
    params = {
        "action": {"type": "string", "enum": ACTIONS},
        "input": {"type": "string", "description": "The video or audio file to edit."},
        "inputs": {"type": "array", "items": {"type": "string"},
                   "description": "join: the clips in order."},
        "output": {"type": "string", "description": "Optional output path. Default: beside the input, "
                                                    "named after the edit; never overwrites."},
        "start": {"type": "string", "description": "Seconds or mm:ss. trim/cut start, text start, frame time."},
        "end": {"type": "string", "description": "Seconds or mm:ss. trim/cut end, text end."},
        "speed": {"type": "number", "description": "speed: 2 = twice as fast, 0.5 = half speed."},
        "width": {"type": "integer", "description": "crop/resize width in pixels (resize: -1 keeps aspect)."},
        "height": {"type": "integer", "description": "crop/resize height in pixels (resize: -1 keeps aspect)."},
        "x": {"type": "integer", "description": "crop: left edge (default centred)."},
        "y": {"type": "integer", "description": "crop: top edge (default centred)."},
        "aspect": {"type": "string", "description": "crop: centred crop to a ratio such as '9:16', '1:1', '16:9'."},
        "text": {"type": "string", "description": "text: what to show on screen."},
        "position": {"type": "string", "enum": ["top", "center", "bottom"],
                     "description": "text/captions placement (text default center, captions bottom)."},
        "font_size": {"type": "integer", "description": "text/captions size in pixels (default scales with the video)."},
        "color": {"type": "string", "description": "text colour, a name or #hex (default white)."},
        "captions": {"type": "array", "description": "captions: timed lines.",
                     "items": {"type": "object", "properties": {
                         "start": {"type": "string"}, "end": {"type": "string"}, "text": {"type": "string"}}}},
        "subtitles": {"type": "string", "description": "captions: an .srt file to burn in instead of 'captions'."},
        "audio": {"type": "string", "description": "replace_audio/mix_audio: the audio (or video) file to use."},
        "volume": {"type": "number", "description": "mix_audio: level of the added audio, 0-2 (default 0.3)."},
        "format": {"type": "string", "description": "convert/extract_audio: target format, e.g. mp4, gif, mp3."},
        "fast": {"type": "boolean", "description": "trim: copy without re-encoding (instant, but the start "
                                                  "snaps to the nearest earlier keyframe)."},
    }
    required = ["action"]

    # ── helpers ──────────────────────────────────────────────────────────
    def _resolve(self, p: str) -> str:
        path = runtime.resolve_path(p, session_cwd())
        if not os.path.isfile(path):
            raise FileNotFoundError(f"File not found: {path}")
        return path

    @staticmethod
    def _out_path(src: str, output: str, action: str, ext: str) -> str:
        if output:
            out = runtime.resolve_path(output, session_cwd())
            if not os.path.splitext(out)[1]:
                out += "." + ext
        else:
            stem = os.path.splitext(os.path.basename(src))[0]
            out = os.path.join(os.path.dirname(src), f"{stem}-{action.replace('_', '-')}.{ext}")
        base, e = os.path.splitext(out)
        n = 2
        while os.path.exists(out) or os.path.normcase(out) == os.path.normcase(src):
            out = f"{base}-{n}{e}"
            n += 1
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        return out

    def _drawtext(self, text: str, work: str, h: int, position: str, size: int | None,
                  color: str, start: float | None = None, end: float | None = None) -> str:
        tf = os.path.join(work, f"t{len(os.listdir(work))}.txt")
        with open(tf, "w", encoding="utf-8") as f:
            f.write(text)
        size = size or max(18, int(h * (0.075 if position != "bottom" else 0.055)))
        parts = [f"textfile='{_fpath(tf)}'", f"fontsize={size}", f"fontcolor={color or 'white'}",
                 "x=(w-text_w)/2", _POS.get(position, _POS["center"]),
                 "box=1", "boxcolor=black@0.45", f"boxborderw={max(6, size // 3)}", "line_spacing=6"]
        font = _font()
        if font:
            parts.insert(1, f"fontfile='{_fpath(font)}'")
        if start is not None or end is not None:
            parts.append(f"enable='between(t,{start or 0:.3f},{end if end is not None else 1e9:.3f})'")
        return "drawtext=" + ":".join(parts)

    # ── run ──────────────────────────────────────────────────────────────
    async def run(self, confirmed, progress, action: str = "", input: str = "", inputs=None,
                  output: str = "", start=None, end=None, speed: float = 0, width: int = 0,
                  height: int = 0, x=None, y=None, aspect: str = "", text: str = "",
                  position: str = "", font_size: int = 0, color: str = "", captions=None,
                  subtitles: str = "", audio: str = "", volume: float = 0.3, format: str = "",
                  fast: bool = False, **_):
        action = (action or "").strip().lower()
        if action not in ACTIONS:
            return fail(f"Unknown action '{action}'. Use one of: {', '.join(ACTIONS)}.")
        if not ffmpeg.available():
            return fail("FFmpeg isn't installed. Install it with `winget install Gyan.FFmpeg` "
                        "(or `pip install imageio-ffmpeg`) and try again.")
        if action == "join":
            srcs = [self._resolve(p) for p in (inputs or ([input] if input else []))]
            if len(srcs) < 2:
                return fail("join needs at least two files in 'inputs'.")
        else:
            if not input:
                return fail("input is required.")
            srcs = [self._resolve(input)]
        src = srcs[0]
        info = ffmpeg.probe(src)
        if action == "info":
            return ok(f"{self._describe(src, info)}\nFFmpeg: {ffmpeg.ffmpeg_exe()}")

        s, e = _secs(start), _secs(end)
        dur = info["duration"]
        in_ext = os.path.splitext(src)[1].lstrip(".").lower() or "mp4"
        if in_ext in ("gif",) and action not in ("convert",):
            in_ext = "mp4"
        is_audio = not info["has_video"]
        w, h = info["width"], info["height"]
        work = tempfile.mkdtemp(prefix="cantowork_edit_")
        try:
            ext = in_ext
            vf, af, args, out_dur = [], [], None, dur
            pre = []      # input options before -i

            if action == "trim":
                if s is None and e is None:
                    return fail("trim needs start and/or end.")
                s = s or 0.0
                e = e if e is not None else dur
                if e <= s:
                    return fail("end must be after start.")
                out_dur = e - s
                pre = ["-ss", f"{s:.3f}"]
                tail = ["-t", f"{out_dur:.3f}"]
                if fast:
                    args = pre + ["-i", src] + tail + ["-c", "copy", "-avoid_negative_ts", "make_zero"]
                else:
                    args = pre + ["-i", src] + tail + (_X264 if not is_audio else []) + self._acodec(ext, info)

            elif action == "cut":
                if s is None or e is None or e <= s:
                    return fail("cut needs a start and an end (the part to remove).")
                out_dur = max(0.0, dur - (e - s))
                parts, labels = [], ""
                for i, (a, b) in enumerate([(0, s), (e, None)]):
                    rng = f"start={a:.3f}" + (f":end={b:.3f}" if b is not None else "")
                    if info["has_video"]:
                        parts.append(f"[0:v]trim={rng},setpts=PTS-STARTPTS[v{i}]")
                        labels += f"[v{i}]"
                    if info["has_audio"]:
                        parts.append(f"[0:a]atrim={rng},asetpts=PTS-STARTPTS[a{i}]")
                        labels += f"[a{i}]"
                v, a = int(info["has_video"]), int(info["has_audio"])
                outs = ("[v]" if v else "") + ("[a]" if a else "")
                parts.append(f"{labels}concat=n=2:v={v}:a={a}{outs}")
                args = ["-i", src, "-filter_complex", ";".join(parts)]
                args += (["-map", "[v]"] + _X264 if v else []) + (["-map", "[a]"] + self._acodec(ext, info) if a else [])

            elif action == "join":
                return await self._join(srcs, output, work, progress)

            elif action == "speed":
                f = float(speed or 0)
                if f <= 0 or f > 100:
                    return fail("speed needs a factor such as 2 (faster) or 0.5 (slower).")
                out_dur = dur / f
                if info["has_video"]:
                    vf.append(f"setpts=PTS/{f}")
                if info["has_audio"]:
                    af.append(self._atempo(f))

            elif action in ("crop", "resize"):
                if is_audio:
                    return fail(f"{action} needs a video.")
                if action == "crop":
                    cw, ch = int(width or 0), int(height or 0)
                    if aspect:
                        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*[:/x]\s*(\d+(?:\.\d+)?)", aspect)
                        if not m:
                            return fail("aspect looks like '9:16'.")
                        r = float(m[1]) / float(m[2])
                        cw, ch = (int(h * r), h) if w / h > r else (w, int(w / r))
                    if not cw or not ch:
                        return fail("crop needs width and height, or an aspect like '9:16'.")
                    cw, ch = min(cw, w) // 2 * 2, min(ch, h) // 2 * 2
                    cx = (w - cw) // 2 if x is None else int(x)
                    cy = (h - ch) // 2 if y is None else int(y)
                    vf.append(f"crop={cw}:{ch}:{cx}:{cy}")
                else:
                    rw = int(width) if width else -2
                    rh = int(height) if height else -2
                    if rw == -2 and rh == -2:
                        return fail("resize needs width and/or height.")
                    vf.append(f"scale={-2 if rw < 0 else rw}:{-2 if rh < 0 else rh}")

            elif action == "text":
                if is_audio or not text:
                    return fail("text needs a video and the text to show.")
                vf.append(self._drawtext(text, work, h, position or "center", font_size, color, s, e))

            elif action == "captions":
                if is_audio:
                    return fail("captions need a video.")
                cues = []
                if subtitles:
                    with open(self._resolve(subtitles), encoding="utf-8", errors="replace") as fh:
                        cues = _parse_srt(fh.read())
                for c in captions or []:
                    cues.append({"start": _secs(c.get("start")) or 0.0, "end": _secs(c.get("end")),
                                 "text": str(c.get("text") or "")})
                cues = [c for c in cues if c["text"].strip()]
                if not cues:
                    return fail("captions needs 'captions' (start, end, text) or a 'subtitles' .srt file.")
                for c in cues:
                    vf.append(self._drawtext(c["text"], work, h, position or "bottom", font_size, color,
                                             c["start"], c["end"] if c["end"] is not None else dur))

            elif action in ("replace_audio", "mix_audio"):
                if is_audio:
                    return fail(f"{action} needs a video as input.")
                if not audio:
                    return fail(f"{action} needs 'audio'.")
                aud = self._resolve(audio)
                if action == "mix_audio" and info["has_audio"]:
                    vol = max(0.0, min(float(volume if volume is not None else 0.3), 2.0))
                    args = ["-i", src, "-i", aud, "-filter_complex",
                            f"[1:a]volume={vol}[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]",
                            "-map", "0:v", "-map", "[a]", "-c:v", "copy"] + self._acodec(ext, info)
                else:
                    args = ["-i", src, "-i", aud, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                            "-shortest"] + self._acodec(ext, info)

            elif action == "remove_audio":
                args = ["-i", src, "-an", "-c:v", "copy"]

            elif action == "extract_audio":
                if not info["has_audio"]:
                    return fail("That file has no audio track.")
                ext = (format or "mp3").lower().lstrip(".")
                if ext not in AUDIO_EXTS:
                    return fail(f"extract_audio formats: {', '.join(sorted(AUDIO_EXTS))}.")
                args = ["-i", src, "-vn"] + self._acodec(ext, info)

            elif action == "convert":
                ext = (format or "").lower().lstrip(".")
                if ext not in VIDEO_EXTS | AUDIO_EXTS:
                    return fail(f"convert needs a format: {', '.join(sorted(VIDEO_EXTS | AUDIO_EXTS))}.")
                if ext == "gif":
                    if is_audio:
                        return fail("A GIF needs a video.")
                    args = ["-i", src, "-filter_complex",
                            "[0:v]fps=12,scale='min(640,iw)':-2:flags=lanczos,split[a][b];[a]palettegen[p];[b][p]paletteuse",
                            "-an"]
                elif ext in AUDIO_EXTS:
                    args = ["-i", src, "-vn"] + self._acodec(ext, info)
                else:
                    args = ["-i", src] + self._vcodec(ext) + (self._acodec(ext, info) if info["has_audio"] else [])

            elif action == "frame":
                if is_audio:
                    return fail("frame needs a video.")
                ext = (format or "png").lower().lstrip(".")
                t = s if s is not None else min(1.0, dur / 2)
                args = ["-ss", f"{t:.3f}", "-i", src, "-frames:v", "1"]
                out_dur = 0

            if args is None:      # simple -vf / -af edits
                args = ["-i", src]
                if vf:
                    args += ["-vf", ",".join(vf)] + self._vcodec(ext)
                elif info["has_video"]:
                    args += ["-c:v", "copy"]
                if info["has_audio"]:
                    args += (["-af", ",".join(af)] if af else []) + (self._acodec(ext, info) if af or vf else ["-c:a", "copy"])

            out = self._out_path(src, output, action, ext)
            await self.report(progress, f"Editing {os.path.basename(src)} ({action.replace('_', ' ')})…")

            async def pct(p):
                await self.report(progress, f"Editing… {p}%")

            good, log = await ffmpeg.run(args + [out], out_dur, pct)
            if not good or not os.path.isfile(out) or os.path.getsize(out) == 0:
                if os.path.isfile(out):
                    os.remove(out)
                return fail(f"FFmpeg couldn't {action.replace('_', ' ')} this file: {log or 'unknown error'}")
            return self._done(out, action)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    # ── pieces ───────────────────────────────────────────────────────────
    @staticmethod
    def _vcodec(ext: str) -> list[str]:
        if ext == "webm":
            return ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "33", "-deadline", "realtime", "-cpu-used", "8"]
        return list(_X264)

    @staticmethod
    def _acodec(ext: str, info: dict) -> list[str]:
        if not info.get("has_audio"):
            return []
        return {"mp3": ["-c:a", "libmp3lame", "-q:a", "2"], "wav": ["-c:a", "pcm_s16le"],
                "flac": ["-c:a", "flac"], "ogg": ["-c:a", "libvorbis", "-q:a", "5"],
                "opus": ["-c:a", "libopus", "-b:a", "128k"], "webm": ["-c:a", "libopus", "-b:a", "128k"],
                }.get(ext, list(_AAC))

    @staticmethod
    def _atempo(f: float) -> str:
        steps = []
        while f > 2.0:
            steps.append(2.0)
            f /= 2.0
        while f < 0.5:
            steps.append(0.5)
            f /= 0.5
        steps.append(f)
        return ",".join(f"atempo={x:.4f}" for x in steps)

    async def _join(self, srcs: list[str], output: str, work: str, progress):
        infos = [ffmpeg.probe(p) for p in srcs]
        first = infos[0]
        if not first["has_video"]:            # audio only: plain audio concat
            ext = os.path.splitext(srcs[0])[1].lstrip(".").lower() or "mp3"
            labels = "".join(f"[{i}:a]" for i in range(len(srcs)))
            args = [a for p in srcs for a in ("-i", p)]
            args += ["-filter_complex", f"{labels}concat=n={len(srcs)}:v=0:a=1[a]", "-map", "[a]"]
            args += self._acodec(ext, {"has_audio": True})
        else:
            ext = "mp4"
            W, H = first["width"] // 2 * 2, first["height"] // 2 * 2
            fps = round(first["fps"]) or 30
            args, parts, labels = [], [], ""
            n = 0
            for i, (p, inf) in enumerate(zip(srcs, infos)):
                args += ["-i", p]
                vi = n
                n += 1
                parts.append(f"[{vi}:v]scale={W}:{H}:force_original_aspect_ratio=decrease,"
                             f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},format=yuv420p[v{i}]")
                if inf["has_audio"]:
                    parts.append(f"[{vi}:a]aresample=48000,aformat=channel_layouts=stereo[a{i}]")
                else:               # silent clip: give it a silent track of the same length
                    args += ["-f", "lavfi", "-t", f"{inf['duration']:.3f}", "-i",
                             "anullsrc=channel_layout=stereo:sample_rate=48000"]
                    parts.append(f"[{n}:a]anull[a{i}]")
                    n += 1
                labels += f"[v{i}][a{i}]"
            parts.append(f"{labels}concat=n={len(srcs)}:v=1:a=1[v][a]")
            args += ["-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]"] + _X264 + _AAC
        total = sum(i["duration"] for i in infos)
        out = self._out_path(srcs[0], output, "join", ext)
        await self.report(progress, f"Joining {len(srcs)} clips…")

        async def pct(p):
            await self.report(progress, f"Joining… {p}%")

        good, log = await ffmpeg.run(args + [out], total, pct)
        if not good or not os.path.isfile(out):
            return fail(f"FFmpeg couldn't join these files: {log or 'unknown error'}")
        return self._done(out, "join")

    def _done(self, out: str, action: str):
        try:
            inf = ffmpeg.probe(out)
        except Exception:
            inf = {}
        return ok(f"{action.replace('_', ' ').capitalize()} done: `{out}`\n{self._describe(out, inf)}",
                  path=out, deliver=[out])

    @staticmethod
    def _describe(path: str, info: dict) -> str:
        bits = [os.path.basename(path)]
        if info.get("duration"):
            bits.append(_stamp(info["duration"]))
        if info.get("has_video"):
            still = os.path.splitext(path)[1].lower() in (".png", ".jpg", ".jpeg", ".webp")
            bits.append(f"{info['width']}x{info['height']}" + (f" @ {info['fps']:g} fps" if info.get("fps") and not still else ""))
        bits.append("audio" if info.get("has_audio") else "no audio")
        try:
            bits.append(f"{os.path.getsize(path) / 1_048_576:.1f} MB")
        except OSError:
            pass
        return "[" + " · ".join(bits) + "]"
