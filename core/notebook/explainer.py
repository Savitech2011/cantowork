"""Canto Notebook — the explainer video template (HyperFrames, built in code).

Title card with the hook → one chapter per scene (number, heading, key points
revealed in step with the narration, an AI picture with a slow camera move or
a motion graphic when there's no picture) → key takeaways → end card.
Captions follow the narration; a progress bar runs along the bottom.
The model only writes the words, so every video renders first time.
"""

from __future__ import annotations

import html as _h
import re

SANS = "'Inter','Segoe UI Variable Display','Segoe UI',Arial,sans-serif"
HAND = "'Segoe Print','Comic Sans MS','Segoe UI',cursive"
SERIF = "Georgia,'Times New Roman',serif"

THEMES = {
    "classic":    {"bg": "#f6f4ef", "panel": "#ffffff", "fg": "#16161b", "muted": "#5d5d68", "accent": "#6b5cff",
                   "accent2": "#22b8d6", "font": SANS, "head": SANS, "cap_bg": "rgba(22,22,27,0.86)", "cap_fg": "#fff"},
    "whiteboard": {"bg": "#ffffff", "panel": "#ffffff", "fg": "#1d1d1f", "muted": "#4a4a52", "accent": "#e5484d",
                   "accent2": "#2563eb", "font": SANS, "head": HAND, "cap_bg": "rgba(29,29,31,0.88)", "cap_fg": "#fff"},
    "watercolor": {"bg": "#fbf6ee", "panel": "#fffdf8", "fg": "#2b2a33", "muted": "#6a6470", "accent": "#d9822b",
                   "accent2": "#5a9e8f", "font": SANS, "head": SERIF, "cap_bg": "rgba(43,42,51,0.84)", "cap_fg": "#fff"},
    "anime":      {"bg": "#10163a", "panel": "#19214d", "fg": "#ffffff", "muted": "#b8c0ff", "accent": "#ff5fa2",
                   "accent2": "#5ee7ff", "font": SANS, "head": SANS, "cap_bg": "rgba(255,255,255,0.94)", "cap_fg": "#10163a"},
    "cinematic":  {"bg": "#0b0b0f", "panel": "#15151b", "fg": "#f3f3f3", "muted": "#a5a5b0", "accent": "#e8b04a",
                   "accent2": "#8aa6ff", "font": SANS, "head": SERIF, "cap_bg": "rgba(0,0,0,0.78)", "cap_fg": "#fff"},
    "retro":      {"bg": "#f3e3c3", "panel": "#f9eed8", "fg": "#2a1d12", "muted": "#6b5236", "accent": "#c8461b",
                   "accent2": "#2f6f73", "font": SANS, "head": SERIF, "cap_bg": "rgba(42,29,18,0.88)", "cap_fg": "#f9eed8"},
}
MOVES = [((1.06, -2, 0), (1.18, 2, -1)), ((1.2, 2, 1), (1.08, -2, 0)), ((1.1, 0, 2), (1.22, 0, -2)),
         ((1.18, -3, -1), (1.06, 1, 1))]


def _e(s) -> str:
    return _h.escape(str(s or "").strip())


def _words(text: str) -> str:
    return " ".join(f'<span class="w"><span>{_e(w)}</span></span>' for w in str(text).split())


def _phrases(text: str, max_words: int = 7) -> list[str]:
    out = []
    for part in re.split(r"(?<=[.!?,;:—])\s+", " ".join(str(text or "").split())):
        words = part.split()
        if not words:
            continue
        chunks = -(-len(words) // max_words)
        size = -(-len(words) // chunks)
        for k in range(0, len(words), size):
            out.append(" ".join(words[k:k + size]))
    return [p for p in out if re.search(r"\w", p)]


def build(name: str, width: int, height: int, *, title: str, hook: str, scenes: list[dict], takeaways: list[str],
          durations: list[float], gap: float, images: list[str], voice: str, style: str = "classic",
          narration: list[str] | None = None, captions: bool = True) -> tuple[str, float]:
    """durations: narration clip lengths [hook, scene1..n, outro]. Returns (html, total seconds)."""
    th = THEMES.get(style, THEMES["classic"])
    dark = style in ("anime", "cinematic")
    U = min(width, height)
    n = len(scenes)
    starts, t = [], 0.0
    for d in durations:
        starts.append(t)
        t += d + gap
    total = t + 1.2
    els, tw = [], []

    # ── title card ──
    d0 = durations[0] + gap
    els.append(f'<div class="clip card" id="title" data-start="0" data-duration="{d0 + 0.4:.2f}" data-track-index="2">'
               f'<div class="orb o1"></div><div class="orb o2"></div>'
               f'<div class="tin"><div class="kicker" id="kick">Video overview</div>'
               f'<div class="ttl" id="ttl">{_words(title)}</div><div class="rule" id="trule"></div></div></div>')
    tw += [f'tl.fromTo("#kick",{{opacity:0,y:{U * 0.02:.0f}}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},0.15);',
           f'tl.fromTo("#ttl .w > span",{{yPercent:115}},{{yPercent:0,duration:0.75,ease:"power4.out",stagger:0.08}},0.3);',
           f'tl.fromTo("#trule",{{scaleX:0}},{{scaleX:1,duration:0.7,ease:"expo.out"}},0.8);',
           f'tl.fromTo(".o1",{{scale:0.6,opacity:0}},{{scale:1,opacity:0.9,duration:{d0:.2f},ease:"sine.out"}},0);',
           f'tl.fromTo(".o2",{{scale:1.2,opacity:0}},{{scale:0.9,opacity:0.7,duration:{d0:.2f},ease:"sine.out"}},0);',
           f'tl.to("#title .tin",{{opacity:0,y:-{U * 0.03:.0f},duration:0.35,ease:"power2.in"}},{d0 - 0.2:.2f});']

    # ── chapters ──
    for k, sc in enumerate(scenes):
        s0 = starts[k + 1]
        d = durations[k + 1] + gap
        X = 0.4
        img = images[k] if k < len(images) else ""
        (fs, fx, fy), (ts, tx, ty) = MOVES[k % len(MOVES)]
        points = [p for p in (sc.get("points") or []) if str(p).strip()][:3]
        els.append(f'<div class="clip scene" id="sc{k}" data-start="{s0 - 0.2:.2f}" data-duration="{d + X:.2f}" '
                   f'data-track-index="{3 + k % 2}">'
                   f'<div class="left"><div class="num" id="num{k}">{k + 1:02d}</div>'
                   f'<div class="head" id="hd{k}">{_words(sc.get("heading") or "")}</div>'
                   f'<ul class="pts">' + "".join(f'<li id="p{k}_{j}"><i></i><span>{_e(p)}</span></li>' for j, p in enumerate(points)) +
                   '</ul></div>'
                   + (f'<div class="pic" id="pic{k}"><img id="im{k}" src="assets/{_e(img)}"></div>' if img else
                      f'<div class="pic gfx" id="pic{k}"><div class="ring r1"></div><div class="ring r2"></div>'
                      f'<div class="ring r3"></div><div class="big" id="big{k}">{k + 1}</div></div>')
                   + '</div>')
        tw.append(f'tl.fromTo("#sc{k}",{{opacity:0}},{{opacity:1,duration:{X},ease:"power1.inOut"}},{s0 - 0.2:.2f});')
        tw.append(f'tl.fromTo("#num{k}",{{opacity:0,x:-{U * 0.03:.0f}}},{{opacity:1,x:0,duration:0.5,ease:"power3.out"}},{s0:.2f});')
        tw.append(f'tl.fromTo("#hd{k} .w > span",{{yPercent:115}},{{yPercent:0,duration:0.65,ease:"power4.out",stagger:0.06}},{s0 + 0.1:.2f});')
        tw.append(f'tl.fromTo("#pic{k}",{{opacity:0,scale:0.94}},{{opacity:1,scale:1,duration:0.8,ease:"power3.out"}},{s0 + 0.05:.2f});')
        if img:
            tw.append(f'tl.fromTo("#im{k}",{{scale:{fs},xPercent:{fx},yPercent:{fy}}},{{scale:{ts},xPercent:{tx},'
                      f'yPercent:{ty},duration:{d + X:.2f},ease:"none"}},{s0 - 0.2:.2f});')
        else:
            tw.append(f'tl.fromTo("#sc{k} .r1",{{scale:0.5}},{{scale:1.15,duration:{d:.2f},ease:"sine.inOut"}},{s0:.2f});')
            tw.append(f'tl.fromTo("#sc{k} .r2",{{scale:1.2,rotation:0}},{{scale:0.85,rotation:90,duration:{d:.2f},ease:"sine.inOut"}},{s0:.2f});')
            tw.append(f'tl.fromTo("#sc{k} .r3",{{rotation:0}},{{rotation:-120,duration:{d:.2f},ease:"none"}},{s0:.2f});')
            tw.append(f'tl.fromTo("#big{k}",{{scale:0.4,opacity:0}},{{scale:1,opacity:1,duration:0.7,ease:"back.out(1.8)"}},{s0 + 0.2:.2f});')
        # points appear spread over the narration
        for j in range(len(points)):
            at = s0 + 0.7 + (d - 1.4) * j / max(1, len(points))
            tw.append(f'tl.fromTo("#p{k}_{j}",{{opacity:0,x:{U * 0.025:.0f}}},{{opacity:1,x:0,duration:0.45,ease:"power3.out"}},{at:.2f});')
            tw.append(f'tl.fromTo("#p{k}_{j} i",{{scale:0}},{{scale:1,duration:0.35,ease:"back.out(2.5)"}},{at + 0.05:.2f});')

    # ── takeaways + end ──
    so = starts[-1]
    do = durations[-1] + gap + 1.2
    tk = [x for x in takeaways if x][:3]
    els.append(f'<div class="clip card" id="outro" data-start="{so - 0.2:.2f}" data-duration="{do + 0.2:.2f}" data-track-index="5">'
               f'<div class="orb o1"></div><div class="tin"><div class="kicker" id="okick">Key takeaways</div>'
               f'<ul class="tks">' + "".join(f'<li id="tk{j}"><b>{j + 1}</b><span>{_e(x)}</span></li>' for j, x in enumerate(tk)) +
               f'</ul><div class="endt" id="endt">{_e(title)}</div></div></div>')
    tw.append(f'tl.fromTo("#outro",{{opacity:0}},{{opacity:1,duration:0.4}},{so - 0.2:.2f});')
    tw.append(f'tl.fromTo("#okick",{{opacity:0,y:{U * 0.02:.0f}}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},{so:.2f});')
    for j in range(len(tk)):
        tw.append(f'tl.fromTo("#tk{j}",{{opacity:0,y:{U * 0.03:.0f}}},{{opacity:1,y:0,duration:0.55,ease:"power3.out"}},{so + 0.3 + j * 0.35:.2f});')
    tw.append(f'tl.fromTo("#endt",{{opacity:0}},{{opacity:0.75,duration:0.6}},{so + 0.6 + len(tk) * 0.35:.2f});')

    # ── progress bar ──
    els.append(f'<div class="clip prog" id="prog" data-start="0" data-duration="{total:.2f}" data-track-index="8"><i id="progi"></i></div>')
    tw.append(f'tl.fromTo("#progi",{{scaleX:0}},{{scaleX:1,duration:{total:.2f},ease:"none"}},0);')

    # ── captions ──
    if captions and narration:
        ci = 0
        for k, text in enumerate(narration):
            ph = _phrases(text)
            words = sum(len(p.split()) for p in ph) or 1
            c, dur = starts[k] + 0.05, max(0.5, durations[k] - 0.05)
            for p in ph:
                pd = max(0.4, dur * len(p.split()) / words)
                els.append(f'<div class="clip capw" id="c{ci}" data-start="{c:.2f}" data-duration="{pd:.2f}" '
                           f'data-track-index="{30 + ci % 2}"><span class="cap">{_e(p)}</span></div>')
                c += pd
                ci += 1

    audio = (f'<audio id="vo" class="clip" src="assets/{_e(voice)}" data-start="0" data-duration="{t:.2f}" '
             f'data-track-index="20" data-volume="1"></audio>') if voice else ""
    css = f"""
html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:{th['bg']}}}
#root{{position:relative;width:100%;height:100%;overflow:hidden;background:{th['bg']};color:{th['fg']};font-family:{th['font']}}}
.card,.scene{{position:absolute;inset:0;background:{th['bg']}}}
.orb{{position:absolute;border-radius:50%;filter:blur({U * 0.06:.0f}px)}}
.o1{{width:{U * 0.9:.0f}px;height:{U * 0.9:.0f}px;right:-{U * 0.25:.0f}px;top:-{U * 0.3:.0f}px;background:{th['accent']};opacity:.5}}
.o2{{width:{U * 0.7:.0f}px;height:{U * 0.7:.0f}px;left:-{U * 0.2:.0f}px;bottom:-{U * 0.35:.0f}px;background:{th['accent2']};opacity:.4}}
.tin{{position:absolute;left:8%;right:8%;top:0;bottom:0;display:flex;flex-direction:column;justify-content:center;gap:{U * 0.03:.0f}px}}
.kicker{{font-size:{U * 0.034:.0f}px;font-weight:600;color:{th['accent']};letter-spacing:-0.01em}}
.ttl{{font-family:{th['head']};font-size:{U * 0.105:.0f}px;font-weight:700;line-height:1.02;letter-spacing:-0.035em;max-width:86%;text-wrap:balance}}
.rule{{width:{U * 0.16:.0f}px;height:{max(5, U * 0.008):.0f}px;border-radius:99px;background:{th['accent']};transform-origin:left}}
.w{{display:inline-block;overflow:hidden;vertical-align:top;padding-bottom:.08em;margin-bottom:-.08em}} .w>span{{display:inline-block}}
.left{{position:absolute;left:6%;top:12%;bottom:22%;width:42%;display:flex;flex-direction:column;justify-content:center;gap:{U * 0.022:.0f}px}}
.num{{font-size:{U * 0.04:.0f}px;font-weight:700;color:{th['accent']};font-variant-numeric:tabular-nums}}
.head{{font-family:{th['head']};font-size:{U * 0.07:.0f}px;font-weight:700;line-height:1.05;letter-spacing:-0.03em;text-wrap:balance}}
.pts{{list-style:none;margin:{U * 0.01:.0f}px 0 0;padding:0;display:flex;flex-direction:column;gap:{U * 0.02:.0f}px}}
.pts li{{display:flex;align-items:flex-start;gap:{U * 0.02:.0f}px;font-size:{U * 0.036:.0f}px;line-height:1.3;color:{th['fg']};opacity:0}}
.pts li i{{flex:none;width:{U * 0.022:.0f}px;height:{U * 0.022:.0f}px;margin-top:{U * 0.012:.0f}px;border-radius:50%;background:{th['accent']};box-shadow:0 0 0 {U * 0.008:.0f}px {th['accent']}33}}
.pic{{position:absolute;right:5%;top:11%;width:42%;height:62%;border-radius:{U * 0.035:.0f}px;overflow:hidden;
  background:{th['panel']};box-shadow:0 {U * 0.03:.0f}px {U * 0.08:.0f}px rgba(0,0,0,{0.5 if dark else 0.16})}}
.pic img{{width:100%;height:100%;object-fit:cover;display:block}}
.gfx{{display:grid;place-items:center;background:radial-gradient(circle at 30% 30%,{th['accent']}22,transparent 60%),{th['panel']}}}
.ring{{position:absolute;border-radius:50%;border:{max(3, U * 0.006):.0f}px solid {th['accent']}}}
.r1{{width:62%;aspect-ratio:1;opacity:.35}} .r2{{width:44%;aspect-ratio:1;border-color:{th['accent2']};opacity:.55;border-style:dashed}}
.r3{{width:78%;aspect-ratio:1;opacity:.18;border-width:{max(2, U * 0.003):.0f}px;border-top-color:transparent}}
.big{{font-family:{th['head']};font-size:{U * 0.2:.0f}px;font-weight:800;color:{th['accent']};letter-spacing:-0.05em}}
.tks{{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:{U * 0.028:.0f}px}}
.tks li{{display:flex;align-items:center;gap:{U * 0.03:.0f}px;font-family:{th['head']};font-size:{U * 0.055:.0f}px;font-weight:650;line-height:1.15;letter-spacing:-0.02em;opacity:0}}
.tks b{{flex:none;display:grid;place-items:center;width:{U * 0.075:.0f}px;height:{U * 0.075:.0f}px;border-radius:50%;background:{th['accent']};
  color:{'#10163a' if style == 'anime' else '#fff'};font-family:{SANS};font-size:{U * 0.036:.0f}px}}
.endt{{margin-top:{U * 0.03:.0f}px;font-size:{U * 0.03:.0f}px;color:{th['muted']};opacity:0}}
.prog{{position:absolute;left:0;right:0;bottom:0;height:{max(4, U * 0.007):.0f}px;background:{th['fg']}14}}
.prog i{{display:block;height:100%;background:{th['accent']};transform-origin:left}}
.capw{{position:absolute;left:8%;right:8%;bottom:6.5%;display:flex;justify-content:center}}
.cap{{display:inline-block;max-width:100%;text-align:center;padding:{U * 0.012:.0f}px {U * 0.026:.0f}px;border-radius:{U * 0.018:.0f}px;
  background:{th['cap_bg']};color:{th['cap_fg']};font-family:{SANS};font-size:{U * 0.036:.0f}px;font-weight:600;line-height:1.25}}
"""
    html = f"""<!doctype html><html><head><meta charset="utf-8">
<script>window.__timelines = window.__timelines || {{}};</script>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>{css}</style></head>
<body><div id="root" data-composition-id="{name}" data-start="0" data-duration="{total:.2f}" data-width="{width}" data-height="{height}">
{chr(10).join(els)}
{audio}
</div><script>
const tl = gsap.timeline({{ paused: true }});
{chr(10).join(tw)}
window.__timelines["{name}"] = tl;
</script></body></html>"""
    return html, total
