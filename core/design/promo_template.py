"""Canto Design — the product promo video template.

A HyperFrames composition built in code (not written by a model), so every
promo renders and looks finished: hook → benefit scenes over the product
photos with camera moves → offer card → end card with the call to action,
plus captions timed to the voiceover. The model only writes the words.

Layout keeps platform safe zones: on vertical video nothing important sits
in the top 12% or the bottom 20% (TikTok / Reels / Shorts buttons).
"""

from __future__ import annotations

import html as _h
import re

SANS = "'Inter','Segoe UI Variable Display','Segoe UI',Arial,sans-serif"
SERIF = "Georgia,'Times New Roman',serif"

STYLES = {
    "bold":    {"bg": "#0b0b0f", "fg": "#ffffff", "accent": "#d7ff3a", "on_accent": "#0b0b0f", "font": SANS, "weight": 800,
                "scrim": "8,8,12", "cap_bg": "rgba(11,11,15,0.82)", "cap_fg": "#ffffff", "lower": False, "track": "-0.04em"},
    "clean":   {"bg": "linear-gradient(180deg,#f7f7f5,#e6e4de)", "fg": "#16161b", "accent": "#16161b", "on_accent": "#ffffff",
                "font": SANS, "weight": 650, "scrim": "246,245,241", "cap_bg": "rgba(255,255,255,0.92)", "cap_fg": "#16161b",
                "lower": False, "track": "-0.035em"},
    "playful": {"bg": "linear-gradient(160deg,#ffd84d,#ff7ab6)", "fg": "#2a0f2e", "accent": "#2a0f2e", "on_accent": "#ffd84d",
                "font": SANS, "weight": 800, "scrim": "255,206,92", "cap_bg": "#ffffff", "cap_fg": "#2a0f2e", "lower": False,
                "track": "-0.03em"},
    "luxury":  {"bg": "linear-gradient(180deg,#141116,#2a2119)", "fg": "#f3e7cf", "accent": "#c9a45c", "on_accent": "#141116",
                "font": SERIF, "weight": 400, "scrim": "14,11,14", "cap_bg": "rgba(20,17,22,0.78)", "cap_fg": "#f3e7cf",
                "lower": False, "track": "-0.01em"},
    "creator": {"bg": "#141414", "fg": "#ffffff", "accent": "#ff3b5c", "on_accent": "#ffffff", "font": SANS, "weight": 800,
                "scrim": "0,0,0", "cap_bg": "#ffffff", "cap_fg": "#111111", "lower": True, "track": "-0.02em"},
}
# camera moves per scene: (from, to) as (scale, x%, y%)
MOVES = [((1.04, 0, 0), (1.16, 0, -2)), ((1.22, -4, 0), (1.22, 4, 0)), ((1.30, 0, 3), (1.12, 0, 0)),
         ((1.14, 0, -3), (1.26, 0, 2)), ((1.22, 4, 0), (1.22, -4, 0))]


def _esc(s) -> str:
    return _h.escape(str(s or "").strip())


def _words(text: str, cls: str = "w") -> str:
    """Each word in a mask, so it can rise into view."""
    return " ".join(f'<span class="{cls}"><span>{_esc(w)}</span></span>' for w in str(text).split())


def _phrases(text: str, max_words: int = 4) -> list[str]:
    """Voiceover script → short caption lines (break at punctuation, then every few words)."""
    out = []
    for part in re.split(r"(?<=[.!?,;:—])\s+", " ".join(str(text or "").split())):
        words = part.split()
        chunks = -(-len(words) // max_words) if words else 0
        size = -(-len(words) // chunks) if chunks else 0      # even lines: 6 words → 3 + 3, not 4 + 2
        for k in range(0, len(words), size or 1):
            out.append(" ".join(words[k:k + size]))
    return [p for p in out if re.search(r"\w", p)]


def build(name: str, width: int, height: int, duration: float, *, product: str, hook: str, beats: list[dict],
          cta: str, offer: str = "", link: str = "", images: list[str], style: str = "bold",
          voice: dict | None = None, music: str = "", captions: bool = True) -> str:
    """images: asset file names (assets/…). voice: {"file", "duration", "text"}. Returns the composition HTML."""
    st = STYLES.get(style, STYLES["bold"])
    vertical, wide = height > width * 1.2, width > height * 1.2
    U = min(width, height)
    imgs = images or []
    beats = [b for b in (beats or []) if str((b or {}).get("headline") or "").strip()][:4] or [{"headline": product}]
    D = float(duration)

    # ── timing ──
    hook_d = min(2.6, max(1.6, D * 0.16))
    end_d = 2.6
    offer_d = 2.2 if offer else 0.0
    body = max(1.8 * len(beats), D - hook_d - end_d - offer_d)
    beat_d = body / len(beats)
    D = hook_d + body + offer_d + end_d
    scenes = [("hook", 0.0, hook_d, {"headline": hook or product})]
    t = hook_d
    for b in beats:
        scenes.append(("beat", t, beat_d, b))
        t += beat_d
    offer_t = t
    end_t = offer_t + offer_d
    X = 0.35   # crossfade

    # ── layout (fractions of the frame) ──
    if wide:
        text_box = "left:6%;top:0;bottom:0;width:46%;justify-content:center;text-align:left;align-items:flex-start"
        scrim = f"linear-gradient(90deg,rgba({st['scrim']},0.86) 0%,rgba({st['scrim']},0.55) 42%,rgba({st['scrim']},0) 70%)"
        cap_top = 0.80
    elif vertical:
        text_box = "left:7%;right:7%;top:13%;height:30%;justify-content:flex-start;text-align:left;align-items:flex-start"
        # only behind the headline zone, so the product below keeps its own colours
        scrim = (f"linear-gradient(180deg,rgba({st['scrim']},0.9) 0%,rgba({st['scrim']},0.55) 30%,rgba({st['scrim']},0) 42%),"
                 f"linear-gradient(0deg,rgba({st['scrim']},0.4) 0%,rgba({st['scrim']},0) 26%)")
        cap_top = 0.66
    else:
        text_box = "left:7%;right:7%;top:8%;height:32%;justify-content:flex-start;text-align:left;align-items:flex-start"
        scrim = (f"linear-gradient(180deg,rgba({st['scrim']},0.88) 0%,rgba({st['scrim']},0.55) 36%,rgba({st['scrim']},0) 58%),"
                 f"linear-gradient(0deg,rgba({st['scrim']},0.45) 0%,rgba({st['scrim']},0) 30%)")
        cap_top = 0.74
    if wide:
        frame_box = "left:26%;top:0;right:0;bottom:0;-webkit-mask-image:linear-gradient(90deg,transparent 0,#000 22%)"
    elif vertical:
        frame_box = "left:0;right:0;top:29%;bottom:0;-webkit-mask-image:linear-gradient(180deg,transparent 0,#000 12%)"
    else:
        frame_box = "left:0;right:0;top:20%;bottom:0;-webkit-mask-image:linear-gradient(180deg,transparent 0,#000 18%)"
    hl = round(U * (0.112 if not wide else 0.105))
    hook_hl = round(hl * 1.12)
    sub = round(U * 0.044)
    cap = round(U * (0.056 if st["lower"] else 0.048))

    els, tw = [], []

    # ── photo scenes (hook + beats) ──
    for i, (kind, s0, d, data) in enumerate(scenes):
        img = imgs[i % len(imgs)] if imgs else ""
        (fs, fx, fy), (ts, tx, ty) = MOVES[i % len(MOVES)]
        start = max(0.0, s0 - (X if i else 0))
        dur = d + (X if i else 0) + X
        if img:
            els.append(f'<div class="frame" id="f{i}"><img id="im{i}" class="clip" src="assets/{_esc(img)}" '
                       f'data-start="{start:.2f}" data-duration="{dur:.2f}" data-track-index="{2 + i % 2}"></div>')
            tw.append(f'tl.fromTo("#f{i}",{{scale:{fs},xPercent:{fx},yPercent:{fy}}},'
                      f'{{scale:{ts},xPercent:{tx},yPercent:{ty},duration:{dur:.2f},ease:"none"}},{start:.2f});')
            if i:
                tw.append(f'tl.fromTo("#f{i}",{{opacity:0}},{{opacity:1,duration:{X},ease:"power1.inOut"}},{start:.2f});')
        size = hook_hl if kind == "hook" else hl
        words = data.get("headline", "")
        if st["lower"]:
            words = str(words).lower()
        sub_txt = "" if kind == "hook" else str(data.get("sub") or "")
        els.append(f'<div class="clip layer" id="tx{i}" data-start="{s0:.2f}" data-duration="{d:.2f}" data-track-index="{10 + i % 2}">'
                   f'<div class="scrim"></div><div class="tbox"><div class="bar" id="bar{i}"></div>'
                   f'<div class="hl" style="font-size:{size}px">{_words(words)}</div>'
                   + (f'<div class="sub" id="sub{i}">{_esc(sub_txt)}</div>' if sub_txt else "") + '</div></div>')
        tw.append(f'tl.fromTo("#tx{i} .scrim",{{opacity:0}},{{opacity:1,duration:0.4}},{s0:.2f});')
        tw.append(f'tl.fromTo("#bar{i}",{{scaleX:0}},{{scaleX:1,duration:0.5,ease:"expo.out"}},{s0 + 0.05:.2f});')
        tw.append(f'tl.fromTo("#tx{i} .w > span",{{yPercent:115}},{{yPercent:0,duration:0.62,ease:"power4.out",stagger:0.07}},{s0 + 0.1:.2f});')
        if sub_txt:
            tw.append(f'tl.fromTo("#sub{i}",{{opacity:0,y:{round(U * 0.02)}}},{{opacity:1,y:0,duration:0.5,ease:"power3.out"}},{s0 + 0.45:.2f});')
        tw.append(f'tl.to("#tx{i} .tbox",{{opacity:0,y:-{round(U * 0.02)},duration:0.28,ease:"power2.in"}},{s0 + d - 0.3:.2f});')

    # ── offer card ──
    if offer:
        img = imgs[0] if imgs else ""
        els.append(f'<div class="clip card" id="offer" data-start="{offer_t - X:.2f}" data-duration="{offer_d + X:.2f}" data-track-index="5">'
                   f'<div class="cardin" id="offerin">'
                   + (f'<img class="prod" id="oprod" src="assets/{_esc(img)}">' if img else "")
                   + f'<div class="ename" id="oname">{_words(product)}</div>'
                   + f'<div class="pill" id="opill">{_esc(offer)}</div></div></div>')
        tw.append(f'tl.fromTo("#oname .w > span",{{yPercent:115}},{{yPercent:0,duration:0.55,ease:"power4.out",stagger:0.06}},{offer_t - 0.1:.2f});')
        tw.append(f'tl.fromTo("#offerin",{{opacity:0}},{{opacity:1,duration:{X}}},{offer_t - X:.2f});')
        tw.append(f'tl.fromTo("#opill",{{scale:0.6,opacity:0}},{{scale:1,opacity:1,duration:0.55,ease:"back.out(2)"}},{offer_t + 0.05:.2f});')
        if img:
            tw.append(f'tl.fromTo("#oprod",{{scale:0.9}},{{scale:1.02,duration:{offer_d + X:.2f},ease:"none"}},{offer_t - X:.2f});')

    # ── end card ──
    img = imgs[0] if imgs else ""
    els.append(f'<div class="clip card end" id="end" data-start="{end_t - X:.2f}" data-duration="{end_d + X:.2f}" data-track-index="6">'
               f'<div class="cardin" id="endin"><div class="ename" id="ename">{_words(product, "w")}</div>'
               + (f'<img class="prod" id="eprod" src="assets/{_esc(img)}">' if img else "")
               + f'<div class="cta" id="ecta">{_esc(cta or "Shop now")}</div>'
               + (f'<div class="link" id="elink">{_esc(link)}</div>' if link else "") + '</div></div>')
    tw.append(f'tl.fromTo("#endin",{{opacity:0}},{{opacity:1,duration:{X}}},{end_t - X:.2f});')
    tw.append(f'tl.fromTo("#ename .w > span",{{yPercent:115}},{{yPercent:0,duration:0.6,ease:"power4.out",stagger:0.07}},{end_t:.2f});')
    if img:
        tw.append(f'tl.fromTo("#eprod",{{scale:0.86,opacity:0}},{{scale:1,opacity:1,duration:0.8,ease:"power3.out"}},{end_t + 0.1:.2f});')
    tw.append(f'tl.fromTo("#ecta",{{scale:0.7,opacity:0}},{{scale:1,opacity:1,duration:0.5,ease:"back.out(2.2)"}},{end_t + 0.45:.2f});')
    tw.append(f'tl.to("#ecta",{{scale:1.06,duration:0.35,ease:"sine.inOut",yoyo:true,repeat:1}},{end_t + 1.2:.2f});')
    if link:
        tw.append(f'tl.fromTo("#elink",{{opacity:0}},{{opacity:0.8,duration:0.4}},{end_t + 0.7:.2f});')

    # ── captions, spread over the voiceover by word count (never over the cards) ──
    if captions and voice and voice.get("text"):
        ph = _phrases(voice["text"])
        total = sum(len(p.split()) for p in ph) or 1
        vd = float(voice.get("duration") or D) - 0.3
        c = 0.15
        stop = offer_t if offer else end_t
        for k, p in enumerate(ph):
            d = max(0.45, vd * len(p.split()) / total)
            if c >= stop - 0.2:
                break
            d = min(d, stop - c)
            txt = p.lower() if st["lower"] else p
            els.append(f'<div class="clip capw" id="c{k}" data-start="{c:.2f}" data-duration="{d:.2f}" data-track-index="{30 + k % 2}">'
                       f'<span class="cap" id="cs{k}">{_esc(txt)}</span></div>')
            tw.append(f'tl.fromTo("#cs{k}",{{scale:0.86,opacity:0}},{{scale:1,opacity:1,duration:0.18,ease:"back.out(2)"}},{c:.2f});')
            c += d

    audio = ""
    if voice and voice.get("file"):
        audio += (f'<audio id="voiceover" class="clip" src="assets/{_esc(voice["file"])}" data-start="0" '
                  f'data-duration="{float(voice.get("duration") or D):.2f}" data-track-index="20" data-volume="1"></audio>')
    if music:
        audio += (f'<audio id="music" class="clip" src="assets/{_esc(music)}" data-start="0" data-duration="{D:.2f}" '
                  f'data-track-index="21" data-volume="{0.16 if voice else 0.6}"></audio>')

    prod_box = ("left:50%;width:42%;height:66%;top:17%" if wide else "left:13%;width:74%;top:25%;height:39%")
    css = f"""
html,body{{margin:0;width:{width}px;height:{height}px;overflow:hidden;background:#000}}
#root{{position:relative;width:100%;height:100%;overflow:hidden;background:{st['bg']};font-family:{st['font']};color:{st['fg']}}}
.frame{{position:absolute;{frame_box};overflow:hidden}} .frame img{{width:100%;height:100%;object-fit:cover;display:block}}
.layer{{position:absolute;inset:0}} .scrim{{position:absolute;inset:0;background:{scrim}}}
.tbox{{position:absolute;{text_box};display:flex;flex-direction:column;gap:{round(U * 0.022)}px}}
.bar{{width:{round(U * 0.09)}px;height:{max(6, round(U * 0.011))}px;border-radius:99px;background:{st['accent']};transform-origin:left center}}
.hl{{font-weight:{st['weight']};line-height:1.0;letter-spacing:{st['track']};text-wrap:balance;text-shadow:0 2px 24px rgba({st['scrim']},0.5)}}
.w{{display:inline-block;overflow:hidden;vertical-align:top;padding-bottom:0.08em;margin-bottom:-0.08em}} .w>span{{display:inline-block}}
.sub{{font-size:{sub}px;font-weight:500;line-height:1.25;opacity:0.9;max-width:92%;text-shadow:0 1px 14px rgba({st['scrim']},0.85)}}
.card{{position:absolute;inset:0;background:{st['bg']}}}
.cardin{{position:absolute;inset:0}}
.prod{{position:absolute;{prod_box};object-fit:cover;border-radius:{round(U * 0.04)}px;box-shadow:0 {round(U * 0.03)}px {round(U * 0.08)}px rgba(0,0,0,0.35)}}
#offer .prod{{opacity:0.92}}
.pill{{position:absolute;left:7%;right:7%;{'top:40%' if wide else 'top:66%'};{'left:6%;right:auto;width:40%' if wide else ''};
  text-align:center;padding:{round(U * 0.03)}px {round(U * 0.04)}px;border-radius:{round(U * 0.03)}px;background:{st['accent']};color:{st['on_accent']};
  font-size:{round(U * 0.088)}px;font-weight:{max(st['weight'], 700) if st['font'] == SANS else 400};letter-spacing:{st['track']};line-height:1.05}}
.ename{{position:absolute;{'left:6%;top:30%;width:40%' if wide else 'left:7%;right:7%;top:12.5%'};text-align:{'left' if wide else 'center'};
  font-size:{round(U * 0.115)}px;font-weight:{st['weight']};letter-spacing:{st['track']};line-height:1.02}}
.cta{{position:absolute;{'left:6%;top:56%' if wide else 'left:50%;top:67%'};white-space:nowrap;
  padding:{round(U * 0.034)}px {round(U * 0.09)}px;border-radius:999px;background:{st['accent']};color:{st['on_accent']};
  font-family:{SANS};font-size:{round(U * 0.064)}px;font-weight:700;box-shadow:0 {round(U * 0.02)}px {round(U * 0.05)}px rgba(0,0,0,0.3)}}
.link{{position:absolute;{'left:6%;top:70%' if wide else 'left:7%;right:7%;top:75.5%;text-align:center'};font-family:{SANS};font-size:{round(U * 0.04)}px;font-weight:500}}
.capw{{position:absolute;left:6%;right:6%;top:{cap_top * 100:.1f}%;display:flex;justify-content:center}}
.cap{{display:inline-block;max-width:100%;text-align:center;padding:{round(U * 0.014)}px {round(U * 0.03)}px;border-radius:{round(U * 0.022)}px;
  background:{st['cap_bg']};color:{st['cap_fg']};font-family:{SANS};font-size:{cap}px;font-weight:700;line-height:1.15;letter-spacing:-0.01em}}
"""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<script>window.__timelines = window.__timelines || {{}};</script>
<script src="https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/gsap.min.js"></script>
<style>{css}</style></head>
<body><div id="root" data-composition-id="{name}" data-start="0" data-duration="{D:.2f}" data-width="{width}" data-height="{height}">
{chr(10).join(els)}
{audio}
</div><script>
const tl = gsap.timeline({{ paused: true }});
gsap.set("#ecta", {{ xPercent: {'0' if wide else '-50'} }});   // centred without a CSS transform GSAP would overwrite
{chr(10).join(tw)}
window.__timelines["{name}"] = tl;
</script></body></html>"""


def total_duration(duration: float, offer: str, beats: int) -> float:
    """What build() will make of `duration` (it never squeezes a scene below ~1.8 s)."""
    hook_d = min(2.6, max(1.6, duration * 0.16))
    body = max(1.8 * max(1, beats), duration - hook_d - 2.6 - (2.2 if offer else 0))
    return hook_d + body + (2.2 if offer else 0) + 2.6
