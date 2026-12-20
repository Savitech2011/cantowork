"""Canto Notebook — infographic layouts (built in code, 10 styles).

The model writes the content (title, stats, sections, steps, takeaway);
this file lays it out, and a tiny script shrinks the type until everything
fits the page, so nothing is ever cut off.
"""

from __future__ import annotations

import html as _h

SANS = "'Inter','Segoe UI Variable Display','Segoe UI',Arial,sans-serif"
SERIF = "Georgia,'Times New Roman',serif"
HAND = "'Segoe Print','Comic Sans MS',cursive"
MONO_SAFE = SANS

# name: (label, vars)
STYLES = {
    "editorial": ("Editorial", dict(bg="#f7f5f0", card="#ffffff", fg="#16161b", muted="#5f5f6b", accent="#6b5cff",
                                    accent2="#0ea5c4", head=SERIF, body=SANS, radius=18, line="rgba(22,22,27,.09)")),
    "bold":      ("Bold poster", dict(bg="#111114", card="#1c1c22", fg="#ffffff", muted="#b7b7c2", accent="#d7ff3a",
                                      accent2="#ff5c8a", head=SANS, body=SANS, radius=6, line="rgba(255,255,255,.1)")),
    "pastel":    ("Pastel", dict(bg="#fdf2f8", card="#ffffff", fg="#3b2b46", muted="#7a6a86", accent="#f472b6",
                                 accent2="#818cf8", head=SANS, body=SANS, radius=28, line="rgba(59,43,70,.08)")),
    "dark":      ("Dark tech", dict(bg="#0b1020", card="#121a33", fg="#e8ecff", muted="#93a0c8", accent="#38bdf8",
                                    accent2="#a78bfa", head=SANS, body=SANS, radius=14, line="rgba(148,163,255,.16)")),
    "sketch":    ("Hand-drawn", dict(bg="#fffdf6", card="#fffdf6", fg="#222222", muted="#555555", accent="#e5484d",
                                     accent2="#2563eb", head=HAND, body=SANS, radius=10, line="#222222")),
    "blueprint": ("Blueprint", dict(bg="#0f3a6b", card="rgba(255,255,255,.06)", fg="#eaf4ff", muted="#a9c8ec",
                                    accent="#ffffff", accent2="#7dd3fc", head=SANS, body=SANS, radius=4,
                                    line="rgba(234,244,255,.35)")),
    "retro":     ("Retro", dict(bg="#f3e3c3", card="#f9eed8", fg="#2a1d12", muted="#6b5236", accent="#c8461b",
                                accent2="#2f6f73", head=SERIF, body=SANS, radius=12, line="rgba(42,29,18,.18)")),
    "minimal":   ("Minimal", dict(bg="#ffffff", card="#ffffff", fg="#111111", muted="#6b6b6b", accent="#111111",
                                  accent2="#9a9a9a", head=SANS, body=SANS, radius=0, line="rgba(0,0,0,.12)")),
    "magazine":  ("Magazine", dict(bg="#fff8ef", card="#ffffff", fg="#1b1b1b", muted="#5a5a5a", accent="#ff4d2e",
                                   accent2="#1b1b1b", head=SERIF, body=SANS, radius=2, line="rgba(27,27,27,.14)")),
    "playful":   ("Playful", dict(bg="#fff4c7", card="#ffffff", fg="#2a0f2e", muted="#6d4b70", accent="#7c3aed",
                                  accent2="#f97316", head=SANS, body=SANS, radius=24, line="rgba(42,15,46,.12)")),
}


def _e(s) -> str:
    return _h.escape(str(s or "").strip())


def build(data: dict, style: str, width: int, height: int) -> str:
    label, v = STYLES.get(style, STYLES["editorial"])
    portrait = height > width * 1.15
    landscape = width > height * 1.15
    sections = [s for s in (data.get("sections") or []) if isinstance(s, dict) and s.get("heading")][:6]
    stats = [s for s in (data.get("stats") or []) if isinstance(s, dict) and s.get("value")][:3]
    steps = [str(s) for s in (data.get("steps") or []) if str(s).strip()][:5]
    ns = len(sections)
    if landscape:
        cols = 2 if ns in (2, 4) else 3 if ns >= 3 else 1
    else:
        cols = 1 if ns in (1, 3) else 2
    W = width
    base = round(W / (60 if landscape else 44))

    stat_html = "".join(f'<div class="stat"><b>{_e(s["value"])}</b><span>{_e(s.get("label"))}</span></div>' for s in stats)
    sec_html = "".join(
        f'<div class="sec"><div class="ico">{_e(s.get("icon") or "•")}</div><div><h3>{_e(s["heading"])}</h3>'
        f'<p>{_e(s.get("text"))}</p></div></div>' for s in sections)
    step_html = "".join(f'<div class="step"><i>{k + 1}</i><span>{_e(s)}</span></div>' for k, s in enumerate(steps))
    deco = {
        "sketch": "border:3px solid var(--line);box-shadow:5px 6px 0 var(--fg);",
        "blueprint": "border:1.5px dashed var(--line);",
        "bold": "border-left:8px solid var(--accent);",
        "magazine": "border-top:6px solid var(--accent);",
        "minimal": "border-top:1px solid var(--line);padding-left:0;padding-right:0;",
        "playful": "box-shadow:0 8px 0 var(--accent2);",
    }.get(style, "box-shadow:0 1px 0 var(--line),0 18px 40px -26px rgba(0,0,0,.35);border:1px solid var(--line);")
    bgx = {
        "blueprint": "background-image:linear-gradient(rgba(255,255,255,.07) 1px,transparent 1px),"
                     "linear-gradient(90deg,rgba(255,255,255,.07) 1px,transparent 1px);background-size:40px 40px;",
        "dark": "background-image:radial-gradient(circle at 85% 0%,rgba(56,189,248,.18),transparent 45%),"
                "radial-gradient(circle at 0% 100%,rgba(167,139,250,.16),transparent 40%);",
        "pastel": "background-image:radial-gradient(circle at 90% 5%,#fbcfe8,transparent 35%),radial-gradient(circle at 5% 95%,#c7d2fe,transparent 35%);",
        "playful": "background-image:radial-gradient(circle at 92% 6%,#fde68a,transparent 30%);",
        "editorial": "background-image:radial-gradient(circle at 100% 0%,rgba(107,92,255,.10),transparent 40%);",
    }.get(style, "")
    title_case = "text-transform:uppercase;letter-spacing:-0.01em;" if style in ("bold",) else ""
    css = f"""
:root{{--bg:{v['bg']};--card:{v['card']};--fg:{v['fg']};--muted:{v['muted']};--accent:{v['accent']};--accent2:{v['accent2']};--line:{v['line']}}}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:{width}px;height:{height}px;overflow:hidden}}
body{{background:var(--bg);{bgx}color:var(--fg);font-family:{v['body']};-webkit-font-smoothing:antialiased}}
#page{{position:absolute;inset:0;padding:{base * 2.6:.0f}px {base * 2.4:.0f}px {base * 2:.0f}px;display:flex;flex-direction:column;gap:{base * 1.5:.0f}px;font-size:{base}px}}
#page>*{{flex-shrink:0}}
header .eyebrow{{display:inline-block;font-size:.78em;font-weight:600;color:var(--accent);margin-bottom:.6em}}
header h1{{font-family:{v['head']};font-size:2.9em;line-height:1.02;letter-spacing:-0.035em;font-weight:{400 if v['head'] == SERIF else 800};{title_case}text-wrap:balance}}
header p{{margin-top:.55em;font-size:1.15em;line-height:1.35;color:var(--muted);max-width:92%;text-wrap:pretty}}
.stats{{display:grid;grid-template-columns:repeat({max(1, len(stats))},1fr);gap:{base:.0f}px}}
.stat{{background:var(--card);border-radius:{v['radius']}px;padding:.9em 1em;{deco}display:flex;flex-direction:column;gap:.2em}}
.stat b{{font-family:{v['head']};font-size:2.3em;line-height:1;color:var(--accent);letter-spacing:-0.03em;font-weight:{400 if v['head'] == SERIF else 800}}}
.stat span{{font-size:.86em;color:var(--muted);line-height:1.25}}
.secs{{flex:1 0 auto;display:grid;grid-template-columns:repeat({cols},1fr);grid-auto-rows:1fr;gap:{base:.0f}px;align-content:stretch}}
.sec{{background:var(--card);border-radius:{v['radius']}px;padding:1.05em 1.1em;{deco}display:flex;gap:.8em;align-items:center}}
.sec .ico{{flex:none;width:2.1em;height:2.1em;display:grid;place-items:center;font-size:1.25em;border-radius:{min(v['radius'], 14)}px;background:color-mix(in srgb,var(--accent) 14%,transparent)}}
.sec h3{{font-family:{v['head']};font-size:1.12em;line-height:1.2;margin-bottom:.3em;font-weight:{400 if v['head'] == SERIF else 700}}}
.sec p{{font-size:.92em;line-height:1.42;color:var(--muted)}}
.steps{{display:flex;gap:{base * 0.5:.0f}px;align-items:stretch}}
.step{{flex:1;display:flex;flex-direction:column;align-items:center;text-align:center;gap:.45em;font-size:.86em;line-height:1.25;position:relative}}
.step i{{font-style:normal;display:grid;place-items:center;width:2.2em;height:2.2em;border-radius:50%;background:var(--accent);color:var(--bg);font-weight:700}}
.step:not(:last-child)::after{{content:"";position:absolute;top:1.1em;left:calc(50% + 1.4em);right:calc(-50% + 1.4em);height:2px;background:var(--accent2);opacity:.6}}
.take{{border-radius:{v['radius']}px;padding:1em 1.2em;background:var(--accent);color:var(--bg);font-family:{v['head']};font-size:1.25em;line-height:1.3;font-weight:{400 if v['head'] == SERIF else 700}}}
{'.take{color:#111114}' if style == 'bold' else ''}{'.take{color:#0f3a6b}' if style == 'blueprint' else ''}
footer{{display:flex;justify-content:space-between;font-size:.72em;color:var(--muted)}}
"""
    body = (f'<header><span class="eyebrow">{_e(label)} · Infographic</span><h1>{_e(data.get("title"))}</h1>'
            + (f'<p>{_e(data.get("subtitle"))}</p>' if data.get("subtitle") else "") + '</header>'
            + (f'<div class="stats">{stat_html}</div>' if stats else "")
            + f'<div class="secs">{sec_html}</div>'
            + (f'<div class="steps">{step_html}</div>' if steps else "")
            + (f'<div class="take">{_e(data.get("takeaway"))}</div>' if data.get("takeaway") else "")
            + f'<footer><span>{_e(data.get("source_note"))}</span><span>Made with Canto Notebook</span></footer>')
    fit = f"""<script>
(function(){{var p=document.getElementById('page'),g=document.querySelector('.secs'),s={base},H={height};
function natural(){{g.style.flexGrow='0';var h=p.scrollHeight;g.style.flexGrow='';return h;}}
for(var i=0;i<12;i++){{s*=1.04;p.style.fontSize=s+'px';if(natural()>H*0.94){{s/=1.04;p.style.fontSize=s+'px';break;}}}}
for(var j=0;j<40&&p.scrollHeight>H+1;j++){{s*=0.96;p.style.fontSize=s+'px';}}}})();
</script>"""
    return (f'<!doctype html><html><head><meta charset="utf-8"><style>{css}</style></head>'
            f'<body><div id="page">{body}</div>{fit}</body></html>')
