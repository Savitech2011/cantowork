"""Studio: turn the selected sources into study material.

audio       two-host audio overview (deep dive · brief · critique · debate) + live "join" questions
video       narrated explainer video (HyperFrames, AI pictures, captions, motion graphics)
slides      slide deck (detailed · presenter) → viewer, PPTX, PDF; revise any slide
mindmap     interactive mind map
report      briefing doc · study guide · blog post · FAQ · timeline · custom
flashcards  cards with hints + spaced repetition
quiz        multiple choice with hints and per-option explanations
infographic one-page visual (10 styles) → PNG
table       data table → CSV / Excel

Every generator writes into a Studio item and reports progress over the
notebook websocket.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess

from core.notebook import llm
from core.notebook.store import _id, _now, notebooks
from utils.logger import get_logger

log = get_logger("notebook")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

LANGS = ["English", "Sinhala", "Tamil", "Hindi", "Spanish", "French", "German", "Portuguese", "Italian", "Dutch",
         "Arabic", "Chinese", "Japanese", "Korean", "Indonesian", "Malay", "Turkish", "Russian", "Vietnamese", "Thai"]
# two-host voice pairs (Edge neural voices) — multilingual voices cover everything else
VOICES = {
    "English": ("en-US-AndrewMultilingualNeural", "en-US-AvaMultilingualNeural"),
    "Sinhala": ("si-LK-SameeraNeural", "si-LK-ThiliniNeural"),
    "Tamil": ("ta-IN-ValluvarNeural", "ta-IN-PallaviNeural"),
    "Hindi": ("hi-IN-MadhurNeural", "hi-IN-SwaraNeural"),
    "Spanish": ("es-ES-AlvaroNeural", "es-ES-ElviraNeural"),
    "French": ("fr-FR-HenriNeural", "fr-FR-DeniseNeural"),
    "German": ("de-DE-ConradNeural", "de-DE-KatjaNeural"),
    "Portuguese": ("pt-BR-AntonioNeural", "pt-BR-FranciscaNeural"),
    "Italian": ("it-IT-DiegoNeural", "it-IT-ElsaNeural"),
    "Arabic": ("ar-SA-HamedNeural", "ar-SA-ZariyahNeural"),
    "Chinese": ("zh-CN-YunxiNeural", "zh-CN-XiaoxiaoNeural"),
    "Japanese": ("ja-JP-KeitaNeural", "ja-JP-NanamiNeural"),
    "Korean": ("ko-KR-InJoonNeural", "ko-KR-SunHiNeural"),
}
HOSTS = ("Alex", "Maya")

KINDS = {
    "audio": "Audio overview", "video": "Video overview", "slides": "Slide deck", "mindmap": "Mind map",
    "report": "Report", "flashcards": "Flashcards", "quiz": "Quiz", "infographic": "Infographic", "table": "Data table",
    "exam": "Practice exam", "plan": "Study plan",
}
REPORTS = {
    "briefing": ("Briefing doc", "A briefing document: executive summary, then the main themes and most important ideas, "
                 "key facts and figures, and notable quotes with who said them."),
    "study_guide": ("Study guide", "A study guide: a short-answer quiz (10 questions) with an answer key, 5 essay "
                    "questions (no answers), and a glossary of key terms with definitions."),
    "blog": ("Blog post", "An engaging, insightful blog post that explains the most interesting ideas for a general "
             "reader, with a catchy title and subheadings."),
    "faq": ("FAQ", "A frequently-asked-questions document: 10-15 questions a learner would ask, each with a clear answer."),
    "timeline": ("Timeline", "A detailed chronological timeline of the events in the sources (date — event), followed by "
                 "a 'Cast of characters' list with a one-line bio for each person."),
    "summary": ("Summary", "A clear, well-organised summary of everything important, with headings."),
}


def _lang(opts: dict) -> str:
    l = str(opts.get("language") or "").strip()
    return l if l and l.lower() not in ("auto", "default") else ""


def _lang_rule(opts: dict) -> str:
    l = _lang(opts)
    return f"Write everything in {l}." if l else "Write in the main language of the sources."


def _focus(opts: dict) -> str:
    f = str(opts.get("focus") or "").strip()
    return f"\nThe student asked you to focus on: \"{f}\". Prioritise that." if f else ""


# ── guides ─────────────────────────────────────────────────────────────
async def source_guide(title: str, text: str) -> dict:
    head = text[:22000]
    return await llm.complete_json(
        f"Source title: {title}\n\nSOURCE TEXT:\n{head}\n\n---\n"
        "Write a source guide for a student. Return JSON: {\"summary\": \"3-5 sentence summary that names the key "
        "ideas, with the most important terms in **bold**\", \"topics\": [\"5-7 key topics, 1-4 words each\"], "
        "\"title\": \"a short descriptive title for this source (max 8 words)\"}. Use the source's language.",
        max_tokens=900, temperature=0.3,
        check=lambda d: "" if isinstance(d, dict) and d.get("summary") else "missing summary")


async def notebook_guide(nb: dict, ready: list[dict]) -> dict:
    parts = []
    for s in ready[:20]:
        parts.append(f"- {s['title']}: {s.get('summary') or notebooks.source_text(nb, s)[:1500]}")
    ctx = "\n".join(parts)
    if len(ctx) < 2500:
        ctx += "\n\nEXCERPTS:\n" + notebooks.digest(nb, 12000, only=[s["id"] for s in ready])
    return await llm.complete_json(
        f"A student's notebook contains these sources:\n{ctx}\n\n---\nReturn JSON: {{\"title\": \"a short notebook "
        "title (max 7 words)\", \"emoji\": \"one fitting emoji\", \"summary\": \"one paragraph (4-6 sentences) "
        "overview of what these sources cover together, key terms in **bold**\", \"questions\": [\"3 specific, "
        "interesting questions the student could ask about these sources\"]}. Use the sources' language.",
        max_tokens=900, temperature=0.4,
        check=lambda d: "" if isinstance(d, dict) and d.get("summary") else "missing summary")


async def suggest_reports(nid: str) -> list[dict]:
    nb = notebooks.get(nid)
    ctx = notebooks.digest(nb, 10000)
    if not ctx:
        return []
    data = await llm.complete_json(
        f"Sources:\n{ctx}\n\n---\nSuggest 4 report formats that would be especially useful for THESE sources "
        "(beyond a generic summary), e.g. 'Concept explainer', 'Lab report outline', 'Character analysis', "
        "'Exam cheat sheet'. Return JSON: {\"suggestions\": [{\"title\": \"2-4 words\", \"description\": \"one "
        "sentence\", \"prompt\": \"detailed instructions for writing it\"}]}",
        max_tokens=900, temperature=0.6,
        check=lambda d: "" if isinstance(d, dict) and d.get("suggestions") else "missing suggestions")
    return [s for s in data["suggestions"] if isinstance(s, dict) and s.get("title")][:4]


# ── entry ─────────────────────────────────────────────────────────────
def create(nid: str, kind: str, options: dict | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError("Unknown Studio type.")
    nb = notebooks.get(nid)
    if not any(s["status"] == "ready" and s["enabled"] for s in nb["sources"]):
        raise ValueError("Add or select at least one source first.")
    opts = dict(options or {})
    title = KINDS[kind]
    if kind == "report":
        rk = opts.get("kind") or "briefing"
        title = (opts.get("title") or REPORTS.get(rk, ("Report",))[0]) if rk != "custom" else (opts.get("title") or "Custom report")
    it = notebooks.new_item(nb, kind, title, opts)
    gen = globals()[f"gen_{kind}"]

    async def job():
        heavy = kind in ("audio", "video", "infographic")
        try:
            if heavy:
                notebooks.progress(nb, it, 2, "Waiting for a free slot" if notebooks.heavy().locked() else "Starting")
                async with notebooks.heavy():
                    await gen(nb, it, opts)
            else:
                await gen(nb, it, opts)
            it.update(status="ready", progress=100, label="", finished=_now())
        except asyncio.CancelledError:
            it.update(status="error", error="Stopped.")
        except Exception as e:
            log.exception("[NOTEBOOK] studio %s failed", kind)
            it.update(status="error", error=str(e)[:400] or e.__class__.__name__)
        notebooks.save(nb)
        notebooks.emit_item(nb, it)
    notebooks.run(nb, f"studio:{it['id']}", job())
    return it


def _src(nb, it, budget=60000) -> str:
    return notebooks.digest(nb, budget, only=it.get("sources") or None)


def _item_dir(nb, it) -> str:
    return notebooks.files_dir(nb["id"], "studio", it["id"])


def _set_title(it, data, key="title"):
    t = str((data or {}).get(key) or "").strip()
    if t:
        it["title"] = t[:120]


# ── audio overview ────────────────────────────────────────────────────
AUDIO_FORMATS = {
    "deep_dive": "a lively, natural deep-dive conversation where the two hosts unpack the material, connect ideas, "
                 "use examples and analogies, and react to each other",
    "brief": "a short, punchy overview that gets straight to the core ideas",
    "critique": "an expert review: the hosts give constructive, specific critique of the material — strengths, "
                "weaknesses, gaps, and how it could be improved",
    "debate": "a thoughtful debate: the hosts take opposing perspectives on the main questions and argue them with "
              "evidence from the sources, ending with where they agree",
}
AUDIO_WORDS = {"brief": {"short": 220, "default": 320, "long": 450},
               "default": {"short": 480, "default": 950, "long": 1600}}


async def _script(nb, it, opts) -> list[dict]:
    fmt = opts.get("format") if opts.get("format") in AUDIO_FORMATS else "deep_dive"
    length = opts.get("length") if opts.get("length") in ("short", "default", "long") else "default"
    words = AUDIO_WORDS["brief" if fmt == "brief" else "default"][length]
    a, b = HOSTS
    prompt = (f"SOURCES:\n{_src(nb, it, 55000)}\n\n---\nWrite the script for a podcast-style audio overview of these "
              f"sources: {AUDIO_FORMATS[fmt]}. Hosts: {a} (A) and {b} (B). About {words} words in total.{_focus(opts)}\n"
              f"Rules: sound like real people talking (short sentences, natural reactions like 'Right,' 'Wait, so…', "
              f"no stage directions, no sound effects, no markdown). Open with a hook, not 'Welcome to the podcast'. "
              f"Stay faithful to the sources; explain jargon. End with a crisp takeaway. {_lang_rule(opts)}\n"
              "Return JSON: {\"title\": \"episode title (max 8 words)\", \"lines\": [{\"s\": \"A\"|\"B\", \"t\": \"what they say\"}]}")
    data = await llm.complete_json(prompt, max_tokens=7000, temperature=0.75,
                                   check=lambda d: "" if isinstance(d, dict) and len(d.get("lines") or []) >= 4 else "too few lines")
    _set_title(it, data)
    lines = []
    for ln in data["lines"]:
        t = re.sub(r"[*_#`]|\[[^\]]*\]|\([^)]*laughs?[^)]*\)", "", str(ln.get("t") or "")).strip()
        if t:
            lines.append({"s": "B" if str(ln.get("s", "A")).upper().startswith("B") else "A", "t": t})
    return lines


async def _tts(text: str, voice: str, path: str, rate: str = "+4%"):
    import edge_tts
    for attempt in range(3):
        try:
            await edge_tts.Communicate(text, voice, rate=rate).save(path)
            if os.path.getsize(path) > 400:
                return path
        except Exception as e:
            if attempt == 2:
                raise RuntimeError(f"The voice service didn't answer ({str(e)[:120]}). Check the internet connection.")
            await asyncio.sleep(1.5 * (attempt + 1))
    raise RuntimeError("The voice service returned no audio.")


def _dur(path: str) -> float:
    from core.design.providers import media_duration
    return media_duration(path)


def _concat(files: list[str], out: str, gap: float = 0.22, tmp_dir: str = ""):
    """mp3 clips → one mp3 with short pauses between them."""
    tmp_dir = tmp_dir or os.path.dirname(out)
    sil = os.path.join(tmp_dir, "_gap.mp3")
    if gap > 0 and not os.path.exists(sil):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t",
                        f"{gap}", "-c:a", "libmp3lame", "-b:a", "96k", sil], creationflags=_NO_WINDOW, timeout=60)
    lst = os.path.join(tmp_dir, "_list.txt")
    with open(lst, "w", encoding="utf-8") as f:
        for k, p in enumerate(files):
            f.write(f"file '{os.path.abspath(p).replace(chr(92), '/')}'\n")
            if gap > 0 and k < len(files) - 1:
                f.write(f"file '{os.path.abspath(sil).replace(chr(92), '/')}'\n")
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-ar", "24000",
                        "-ac", "1", "-c:a", "libmp3lame", "-b:a", "128k", out], capture_output=True, text=True,
                       creationflags=_NO_WINDOW, timeout=900)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("Couldn't join the audio (ffmpeg): " + (r.stderr or "")[-200:])


async def gen_audio(nb, it, opts):
    notebooks.progress(nb, it, 6, "Writing the script")
    lines = await _script(nb, it, opts)
    voices = VOICES.get(_lang(opts) or "English", VOICES["English"])
    d = _item_dir(nb, it)
    clips_dir = os.path.join(d, "clips")
    os.makedirs(clips_dir, exist_ok=True)
    sem = asyncio.Semaphore(6)
    done = [0]

    async def one(k, ln):
        async with sem:
            p = os.path.join(clips_dir, f"{k:03d}.mp3")
            await _tts(ln["t"], voices[0] if ln["s"] == "A" else voices[1], p)
            done[0] += 1
            notebooks.progress(nb, it, 25 + 65 * done[0] / len(lines), "Recording the hosts")
            return p
    notebooks.progress(nb, it, 25, "Recording the hosts")
    files = await asyncio.gather(*(one(k, ln) for k, ln in enumerate(lines)))
    notebooks.progress(nb, it, 92, "Mixing")
    durs = await asyncio.to_thread(lambda: [_dur(p) for p in files])
    out = os.path.join(d, "overview.mp3")
    await asyncio.to_thread(_concat, files, out, 0.22, d)
    t = 0.0
    for ln, du in zip(lines, durs):
        ln["start"], ln["end"] = round(t, 2), round(t + du, 2)
        t += du + 0.22
    shutil.rmtree(clips_dir, ignore_errors=True)
    it["file"] = notebooks.url_for(nb["id"], out)
    it["duration"] = round(_dur(out) or t, 1)
    it["data"] = {"lines": lines, "hosts": list(HOSTS), "voices": list(voices),
                  "format": opts.get("format") or "deep_dive"}


async def join(nid: str, iid: str, question: str, at: float = 0.0) -> dict:
    """Interactive mode: the listener asks; the hosts answer in their own voices."""
    nb = notebooks.get(nid)
    it = notebooks.item(nb, iid)
    lines = (it.get("data") or {}).get("lines") or []
    heard = " ".join(f"{HOSTS[0] if l['s'] == 'A' else HOSTS[1]}: {l['t']}" for l in lines if l.get("start", 0) <= at)[-3500:]
    lang = it.get("options", {}).get("language")
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 16000)}\n\n---\nYou are the two podcast hosts {HOSTS[0]} (A) and {HOSTS[1]} (B). "
        f"So far the listener heard:\n{heard}\n\nThe listener just called in and asked: \"{question}\"\n"
        "Answer them warmly and directly in 2-4 short spoken lines, grounded in the sources (say so if the sources "
        "don't cover it), then hand back to the episode (e.g. 'Great question — okay, back to…'). "
        f"{('Speak ' + lang + '.') if lang and lang != 'auto' else 'Use the language of the question.'}\n"
        "Return JSON: {\"lines\": [{\"s\": \"A\"|\"B\", \"t\": \"…\"}]}",
        max_tokens=600, temperature=0.6,
        check=lambda d: "" if isinstance(d, dict) and d.get("lines") else "missing lines")
    voices = (it.get("data") or {}).get("voices") or VOICES["English"]
    d = notebooks.files_dir(nid, "studio", iid, "join")
    jid = _id("j")
    out_lines = []
    for ln in data["lines"][:5]:
        t = str(ln.get("t") or "").strip()
        if t:
            out_lines.append({"s": "B" if str(ln.get("s", "A")).upper().startswith("B") else "A", "t": t})
    files = await asyncio.gather(*(_tts(l["t"], voices[0] if l["s"] == "A" else voices[1], os.path.join(d, f"{jid}-{k}.mp3"))
                                   for k, l in enumerate(out_lines)))
    out = os.path.join(d, f"{jid}.mp3")
    await asyncio.to_thread(_concat, files, out, 0.18, d)
    for p in files:
        try:
            os.remove(p)
        except OSError:
            pass
    return {"url": notebooks.url_for(nid, out), "lines": out_lines}


# ── video overview ────────────────────────────────────────────────────
VIDEO_STYLES = {
    "classic":    "clean modern editorial illustration, soft natural light, muted palette",
    "whiteboard": "hand-drawn black marker sketch on a white whiteboard, simple line art, minimal",
    "watercolor": "soft watercolor painting, gentle washes of colour, paper texture",
    "anime":      "anime illustration, vibrant colours, detailed background art, cel shading",
    "cinematic":  "cinematic photograph, dramatic lighting, shallow depth of field, rich colour grade",
    "retro":      "retro 1970s print illustration, halftone texture, warm limited colour palette",
}


async def gen_video(nb, it, opts):
    from core.notebook import explainer
    from utils.hyperframes_helper import hyperframes_helper as hf
    fmt = "brief" if opts.get("format") == "brief" else "explainer"
    style = opts.get("style") if opts.get("style") in VIDEO_STYLES else "classic"
    n = 3 if fmt == "brief" else 6
    notebooks.progress(nb, it, 5, "Writing the script")
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 45000)}\n\n---\nPlan a narrated explainer video that teaches the most important ideas "
        f"in these sources to a student. {n} scenes.{_focus(opts)} {_lang_rule(opts)}\n"
        "Return JSON: {\"title\": \"video title (max 7 words)\", \"hook\": \"one-sentence spoken opening that makes "
        "the viewer curious\", \"scenes\": [{\"heading\": \"scene heading (max 6 words)\", \"points\": [\"2-3 on-screen "
        "key points, max 7 words each\"], \"narration\": \"what the narrator says in this scene: 2-4 clear sentences, "
        "about 45-65 words\", \"visual\": \"a description of an illustration for this scene with NO text, letters, "
        "numbers or labels in it\"}], \"takeaways\": [\"3 short takeaways, max 8 words each\"], \"outro\": \"one "
        "closing spoken sentence\"}",
        max_tokens=5000, temperature=0.55,
        check=lambda d: "" if isinstance(d, dict) and len(d.get("scenes") or []) >= 2 else "too few scenes")
    _set_title(it, data)
    scenes = [s for s in data["scenes"] if isinstance(s, dict) and s.get("narration")][:8]
    d = _item_dir(nb, it)
    voice = VOICES.get(_lang(opts) or "English", VOICES["English"])[1]
    # narration per part: hook, scenes…, outro — exact timing for each scene
    parts = [str(data.get("hook") or it["title"])] + [s["narration"] for s in scenes] + \
            [str(data.get("outro") or "Thanks for watching.")]
    notebooks.progress(nb, it, 14, "Recording the narration")
    clips = await asyncio.gather(*(_tts(t, voice, os.path.join(d, f"vo{k:02d}.mp3"), rate="+0%") for k, t in enumerate(parts)))
    durs = await asyncio.to_thread(lambda: [_dur(p) for p in clips])
    notebooks.progress(nb, it, 24, "Drawing the pictures")
    images = await _scene_images(nb, it, scenes, style, d)
    hf.ensure_project()
    name = f"nb-{it['id']}"
    vo = os.path.join(d, "narration.mp3")
    await asyncio.to_thread(_concat, clips, vo, 0.35, d)
    shutil.copy2(vo, os.path.join(hf.assets_path, f"{name}-vo.mp3"))
    img_files = []
    for k, p in enumerate(images):
        if p:
            f = f"{name}-s{k}{os.path.splitext(p)[1]}"
            shutil.copy2(p, os.path.join(hf.assets_path, f))
            img_files.append(f)
        else:
            img_files.append("")
    html, total = explainer.build(name, 1280, 720, title=it["title"], hook=parts[0], scenes=scenes,
                                  takeaways=[str(x) for x in (data.get("takeaways") or [])][:3],
                                  durations=durs, gap=0.35, images=img_files, voice=f"{name}-vo.mp3",
                                  style=style, narration=parts)
    hf.write_composition(name, html)
    notebooks.progress(nb, it, 40, "Rendering the video")

    async def prog(pct, _label):
        notebooks.progress(nb, it, 40 + pct * 0.55, "Rendering the video")
    out = await hf.render(name, progress_callback=prog)
    if not out:
        raise RuntimeError("The video didn't render. " + (getattr(hf, "last_error", "") or "")[-200:])
    dest = os.path.join(d, "overview.mp4")
    try:
        shutil.copy2(out, dest)
    except OSError:
        dest = out
    from core.design import render
    thumbs = await asyncio.to_thread(render.video_frames, dest, d, "thumb", 1)
    it["file"] = notebooks.url_for(nb["id"], dest) if dest.startswith(str(notebooks.files_dir(nb["id"]))) else \
        f"/api/notebooks/{nb['id']}/studio/{it['id']}/media"
    it["media_path"] = dest
    it["thumb"] = notebooks.url_for(nb["id"], thumbs[0]) if thumbs else ""
    it["duration"] = round(_dur(dest) or total, 1)
    chapters, t = [], 0.0
    for k, du in enumerate(durs):
        label = "Introduction" if k == 0 else ("Key takeaways" if k == len(durs) - 1 else scenes[k - 1].get("heading", f"Part {k}"))
        chapters.append({"t": round(t, 2), "label": label})
        t += du + 0.35
    it["data"] = {"script": {"hook": parts[0], "scenes": scenes, "takeaways": data.get("takeaways"),
                             "outro": parts[-1]}, "style": style, "format": fmt, "chapters": chapters}
    for p in clips:
        try:
            os.remove(p)
        except OSError:
            pass


async def _scene_images(nb, it, scenes, style, d) -> list[str]:
    """AI pictures for the scenes (text-free). Missing ones fall back to motion graphics."""
    try:
        from core.design import providers
        if not (providers._env("NVIDIA_NIM_API_KEY") or providers._env("POLLINATIONS_API_KEY")):
            return [""] * len(scenes)
    except Exception:
        return [""] * len(scenes)
    sem = asyncio.Semaphore(2)
    done = [0]

    async def one(k, s):
        async with sem:
            p = os.path.join(d, f"scene{k}.jpg")
            prompt = (f"{s.get('visual') or s.get('heading')}. Style: {VIDEO_STYLES[style]}. Absolutely no text, "
                      "letters, numbers, labels, captions, logos or watermarks.")
            try:
                await asyncio.wait_for(providers.generate_image(prompt, 1280, 720, p), timeout=150)
                return p if os.path.exists(p) else ""
            except Exception as e:
                log.info("[NOTEBOOK] scene image %d skipped: %s", k, str(e)[:120])
                return ""
            finally:
                done[0] += 1
                notebooks.progress(nb, it, 24 + 14 * done[0] / len(scenes), "Drawing the pictures")
    return list(await asyncio.gather(*(one(k, s) for k, s in enumerate(scenes))))


# ── slide deck ────────────────────────────────────────────────────────
SLIDE_COUNTS = {"short": 6, "default": 10, "long": 15}


async def gen_slides(nb, it, opts):
    fmt = "presenter" if opts.get("format") == "presenter" else "detailed"
    n = SLIDE_COUNTS.get(opts.get("length"), 10)
    notebooks.progress(nb, it, 10, "Planning the slides")
    style = ("DETAILED deck: each slide is self-contained and readable on its own — full sentences, 3-5 bullets, "
             "enough detail to study from." if fmt == "detailed" else
             "PRESENTER deck: sparse slides (a title + 2-4 very short bullets, or one big statement), with full "
             "speaker notes (60-120 words) for the presenter.")
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 50000)}\n\n---\nCreate a slide deck (about {n} slides) that teaches these sources. "
        f"{style}{_focus(opts)} {_lang_rule(opts)}\n"
        "Layouts: \"title\" (first slide: title + subtitle), \"section\" (a section divider: title + subtitle), "
        "\"bullets\" (title + bullets), \"two_col\" (title + left{heading,bullets} + right{heading,bullets}, for "
        "comparisons), \"stat\" (title + stat{value,label} + body), \"quote\" (quote + by), \"summary\" (last slide: "
        "title + bullets of key takeaways).\n"
        "Return JSON: {\"title\": \"deck title\", \"slides\": [{\"layout\": \"…\", \"title\": \"…\", \"subtitle\": \"…\", "
        "\"bullets\": [\"…\"], \"left\": {\"heading\": \"…\", \"bullets\": []}, \"right\": {…}, \"stat\": {\"value\": \"…\", "
        "\"label\": \"…\"}, \"body\": \"…\", \"quote\": \"…\", \"by\": \"…\", \"notes\": \"speaker notes\"}]}",
        max_tokens=8000, temperature=0.5,
        check=lambda d: "" if isinstance(d, dict) and len(d.get("slides") or []) >= 3 else "too few slides")
    _set_title(it, data)
    slides = [s for s in data["slides"] if isinstance(s, dict) and (s.get("title") or s.get("quote"))]
    it["data"] = {"title": it["title"], "slides": slides, "theme": opts.get("theme") or "paper", "format": fmt}
    notebooks.progress(nb, it, 90, "Laying out the slides")


async def revise_slide(nid: str, iid: str, index: int, feedback: str) -> dict:
    nb = notebooks.get(nid)
    it = notebooks.item(nb, iid)
    slides = (it.get("data") or {}).get("slides") or []
    if not 0 <= index < len(slides):
        raise ValueError("That slide doesn't exist.")
    old = slides[index]
    new = await llm.complete_json(
        f"SOURCES (for facts):\n{_src(nb, it, 20000)}\n\n---\nHere is slide {index + 1} of a deck as JSON:\n"
        f"{json.dumps(old, ensure_ascii=False)}\n\nRevise it based on this feedback: \"{feedback}\". Keep the same JSON "
        "shape (you may change the layout if the feedback asks). Return only the revised slide JSON object.",
        max_tokens=2000, temperature=0.45,
        check=lambda d: "" if isinstance(d, dict) and (d.get("title") or d.get("quote")) else "missing title")
    slides[index] = new
    it.setdefault("revisions", []).append({"index": index, "feedback": feedback, "ts": _now()})
    notebooks.save(nb)
    notebooks.emit_item(nb, it)
    return it


# ── mind map ──────────────────────────────────────────────────────────
async def gen_mindmap(nb, it, opts):
    notebooks.progress(nb, it, 15, "Mapping the ideas")

    def ok(d):
        return "" if isinstance(d, dict) and len(d.get("children") or []) >= 2 else "need a root with children"
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 50000)}\n\n---\nBuild a mind map of these sources: the central topic, 4-7 main "
        "branches, each with 2-5 sub-topics, and a third level where it helps. Labels are short (1-6 words)."
        f"{_focus(opts)} {_lang_rule(opts)}\nReturn JSON: {{\"title\": \"central topic\", \"children\": [{{\"title\": "
        "\"…\", \"children\": [{\"title\": \"…\", \"children\": []}]}]}",
        max_tokens=4000, temperature=0.35, check=ok)

    def clean(node, depth=0):
        kids = [clean(c, depth + 1) for c in (node.get("children") or []) if isinstance(c, dict) and c.get("title")]
        return {"title": str(node.get("title"))[:80], "children": kids[:9] if depth < 3 else []}
    root = clean(data)
    _set_title(it, data)
    it["data"] = {"root": root}


# ── reports ───────────────────────────────────────────────────────────
async def gen_report(nb, it, opts):
    rk = opts.get("kind") or "briefing"
    if rk == "custom" or rk not in REPORTS:
        what = str(opts.get("prompt") or opts.get("description") or "A useful report about the sources.")
    else:
        what = REPORTS[rk][1]
    notebooks.progress(nb, it, 12, "Writing")
    md = await llm.complete([{"role": "user", "content": (
        f"SOURCES:\n{_src(nb, it, 60000)}\n\n---\nWrite this document from the sources: {what}{_focus(opts)}\n"
        "Use clean Markdown (a # title, ## headings, lists, tables, **bold** key terms). Stay faithful to the sources. "
        f"{_lang_rule(opts)}")}], max_tokens=6000, temperature=0.4, timeout=300)
    md = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "", md.strip())
    m = re.match(r"#\s+(.+)", md)
    if m and rk == "custom":
        it["title"] = m.group(1).strip()[:120]
    it["data"] = {"markdown": md, "kind": rk}


# ── flashcards ────────────────────────────────────────────────────────
COUNTS = {"fewer": 0.5, "standard": 1.0, "more": 1.6}


async def gen_flashcards(nb, it, opts):
    n = round(20 * COUNTS.get(opts.get("count"), 1.0))
    diff = opts.get("difficulty") if opts.get("difficulty") in ("easy", "medium", "hard") else "medium"
    notebooks.progress(nb, it, 12, "Making the cards")
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 55000)}\n\n---\nMake {n} study flashcards from these sources, difficulty: {diff} "
        "(easy = definitions and facts; medium = understanding and connections; hard = application, why/how, "
        f"edge cases). Cover the whole material, no duplicates.{_focus(opts)} {_lang_rule(opts)}\n"
        "Return JSON: {\"title\": \"deck title (max 6 words)\", \"cards\": [{\"front\": \"question or term (short)\", "
        "\"back\": \"answer (1-3 sentences)\", \"hint\": \"a nudge that doesn't give it away\", \"topic\": \"1-3 words\"}]}",
        max_tokens=7000, temperature=0.45,
        check=lambda d: "" if isinstance(d, dict) and len(d.get("cards") or []) >= 3 else "too few cards")
    _set_title(it, data)
    cards = [{"front": str(c.get("front"))[:400], "back": str(c.get("back"))[:1200], "hint": str(c.get("hint") or "")[:300],
              "topic": str(c.get("topic") or "")[:40]} for c in data["cards"] if isinstance(c, dict) and c.get("front") and c.get("back")]
    it["data"] = {"cards": cards, "difficulty": diff}
    it["review"] = {}


# ── quiz ──────────────────────────────────────────────────────────────
async def gen_quiz(nb, it, opts):
    n = round(10 * COUNTS.get(opts.get("count"), 1.0))
    diff = opts.get("difficulty") if opts.get("difficulty") in ("easy", "medium", "hard") else "medium"
    notebooks.progress(nb, it, 12, "Writing the questions")

    def ok(d):
        qs = d.get("questions") if isinstance(d, dict) else None
        if not qs or len(qs) < 3:
            return "too few questions"
        for q in qs:
            if len(q.get("options") or []) < 3:
                return "every question needs 4 options"
        return ""
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 55000)}\n\n---\nWrite a {n}-question multiple-choice quiz on these sources, "
        f"difficulty: {diff}. Each question has exactly 4 options, one correct; wrong options must be plausible. "
        f"Vary which option is correct.{_focus(opts)} {_lang_rule(opts)}\n"
        "Return JSON: {\"title\": \"quiz title (max 6 words)\", \"questions\": [{\"q\": \"…\", \"options\": [\"…\",\"…\",\"…\",\"…\"], "
        "\"answer\": <index 0-3>, \"hint\": \"a helpful nudge\", \"explanations\": [\"why option 1 is right/wrong\", …4 items], "
        "\"topic\": \"1-3 words\"}]}",
        max_tokens=8000, temperature=0.45, check=ok)
    _set_title(it, data)
    qs = []
    for q in data["questions"]:
        opts_ = [re.sub(r"^\s*[A-Da-d][).:]\s+", "", str(o)) for o in (q.get("options") or [])][:4]   # drop the model's own "A)" letters
        try:
            ans = int(q.get("answer", 0))
        except (TypeError, ValueError):
            ans = next((k for k, o in enumerate(opts_) if o == q.get("answer")), 0)
        ex = [str(x) for x in (q.get("explanations") or [])][:len(opts_)]
        ex += [""] * (len(opts_) - len(ex))
        qs.append({"q": str(q.get("q") or q.get("question")), "options": opts_, "answer": max(0, min(ans, len(opts_) - 1)),
                   "hint": str(q.get("hint") or ""), "explanations": ex, "topic": str(q.get("topic") or "")})
    it["data"] = {"questions": qs, "difficulty": diff}
    it["review"] = {}


# ── infographic ───────────────────────────────────────────────────────
async def gen_infographic(nb, it, opts):
    from core.notebook import infographic
    from core.design import render
    style = opts.get("style") if opts.get("style") in infographic.STYLES else "editorial"
    orient = opts.get("orientation") if opts.get("orientation") in ("portrait", "landscape", "square") else "portrait"
    detail = opts.get("detail") if opts.get("detail") in ("concise", "standard", "detailed") else "standard"
    notebooks.progress(nb, it, 10, "Picking the key facts")
    n_sec = {"concise": 3, "standard": 4, "detailed": 6}[detail]
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 45000)}\n\n---\nPlan a one-page infographic that explains these sources at a glance."
        f"{_focus(opts)} {_lang_rule(opts)}\nReturn JSON: {{\"title\": \"max 8 words\", \"subtitle\": \"max 16 words\", "
        "\"stats\": [{\"value\": \"a short number or figure from the sources, e.g. 72% or 1850\", \"label\": \"max 6 words\"}] "
        f"(0-3 items, only real figures from the sources), \"sections\": [{{\"icon\": \"one emoji\", \"heading\": \"max 5 words\", "
        f"\"text\": \"max 26 words\"}}] ({n_sec} items), \"steps\": [\"optional process or timeline steps, max 6 words each\"] "
        "(0-5 items), \"takeaway\": \"the single key message, max 18 words\", \"source_note\": \"what the sources are, max 12 words\"}",
        max_tokens=2500, temperature=0.45,
        check=lambda d: "" if isinstance(d, dict) and d.get("title") and d.get("sections") else "missing title/sections")
    _set_title(it, data)
    w, h = {"portrait": (1080, 1620), "landscape": (1600, 1000), "square": (1240, 1240)}[orient]
    notebooks.progress(nb, it, 55, "Designing")
    d = _item_dir(nb, it)
    html = infographic.build(data, style, w, h)
    hp = os.path.join(d, "infographic.html")
    with open(hp, "w", encoding="utf-8") as f:
        f.write(html)
    png = os.path.join(d, "infographic.png")
    await render.html_to_png(hp, png, w, h, scale=1.5)
    it["file"] = notebooks.url_for(nb["id"], png)
    it["data"] = {"content": data, "style": style, "orientation": orient, "width": w, "height": h}


# ── data table ────────────────────────────────────────────────────────
async def gen_table(nb, it, opts):
    notebooks.progress(nb, it, 12, "Extracting the data")
    want = str(opts.get("focus") or "").strip()

    def ok(d):
        if not isinstance(d, dict) or not d.get("columns") or not d.get("rows"):
            return "missing columns/rows"
        return ""
    data = await llm.complete_json(
        f"SOURCES:\n{_src(nb, it, 55000)}\n\n---\nBuild a data table from these sources. "
        + (f"The student wants: \"{want}\". " if want else
           "Pick the most useful structured view (e.g. key concepts with definitions and examples, events with dates, "
           "items compared across attributes, figures and statistics). ")
        + f"3-7 columns, as many rows as the sources support (max 40). Cells are short. {_lang_rule(opts)}\n"
        "Return JSON: {\"title\": \"…\", \"description\": \"one sentence\", \"columns\": [\"…\"], \"rows\": [[\"…\"]]}",
        max_tokens=6000, temperature=0.3, check=ok)
    _set_title(it, data)
    cols = [str(c)[:60] for c in data["columns"]][:8]
    rows = [[("" if v is None else str(v))[:300] for v in (r if isinstance(r, list) else list(r.values()))][:len(cols)]
            for r in data["rows"] if isinstance(r, (list, dict))][:60]
    rows = [r + [""] * (len(cols) - len(r)) for r in rows]
    it["data"] = {"columns": cols, "rows": rows, "description": str(data.get("description") or "")}


# phase 2 generators (practice exams, study plans) — found by create() through globals()
from core.notebook.exam import gen_exam, gen_plan, mark_exam  # noqa: E402,F401
