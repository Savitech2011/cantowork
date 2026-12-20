"""Build the website's live Business Builder demo from the real front-end.

Copies Business Builder's own HTML, CSS and JS from ui/web_hud/static into
this folder. Its built-in demo mode (business.html?demo=1&skip=1) already
fakes the server and plays a scripted first shift for a made-up business,
Fernway, so the website shows the real interface working, not a mock-up.

Website-only changes, applied to the copies (the app itself is untouched):
  * the Fernway website in the Build window comes from fernway/site.html
  * the Instagram and ad pictures come from fernway/post.png and fernway/ad.png
  * waits pause while the parent page sets window.__cwPaused (off screen)
  * the theme follows ?theme=light|dark from the parent page

Run it again whenever the Business Builder UI changes:
    python website/demo-biz/build_demo.py
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "ui" / "web_hud" / "static"

FILES = ["canto-ui.css", "canto-glass.css", "canto-md.js", "crew.js", "pixel-crew.js",
         "logo.svg", "cantocode-mark.svg", "notebook-mark.svg"]


# Google Fonts would send every visitor's IP address to Google; the site serves
# the same fonts itself from /assets/fonts (see privacy.html#cookies).
_FONTS = "/assets/fonts/fonts.css?v=1"


def local_fonts(text: str) -> str:
    """Swap Google Fonts links and @imports for the site's own font file."""
    text = re.sub(r'<link rel="preconnect" href="https://fonts\.(googleapis|gstatic)\.com"( crossorigin)?>\n?', "", text)
    text = re.sub(r'<link href="https://fonts\.googleapis\.com/css2\?[^"]*" rel="stylesheet">',
                  f'<link rel="stylesheet" href="{_FONTS}">', text)
    return re.sub(r'@import url\("https://fonts\.googleapis\.com/css2\?[^"]*"\);', f'@import url("{_FONTS}");', text)


def js_template(text: str) -> str:
    """Escape text for a JS template literal."""
    return text.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def main() -> None:
    for name in FILES:
        if (SRC / name).exists():
            shutil.copy2(SRC / name, HERE / name)
    css = HERE / "canto-ui.css"
    css.write_text(local_fonts(css.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    if (HERE / "biz").exists():
        shutil.rmtree(HERE / "biz")
    shutil.copytree(SRC / "biz", HERE / "biz")
    # brand marks: the app serves them from /logos/brands; the copy uses a relative path
    if (HERE / "logos").exists():
        shutil.rmtree(HERE / "logos")
    shutil.copytree(SRC / "logos" / "brands", HERE / "logos" / "brands")
    for f in (HERE / "biz").rglob("*.js"):
        t = f.read_text(encoding="utf-8")
        if "/logos/brands/" in t:
            f.write_text(t.replace('src="/logos/brands/', 'src="logos/brands/'), encoding="utf-8", newline="\n")

    # ── demo driver: the website's site, pictures and pause-aware waits ──
    demo = HERE / "biz" / "demo.js"
    js = demo.read_text(encoding="utf-8")
    site = (HERE / "fernway" / "site.html").read_text(encoding="utf-8")
    js, n = re.subn(r"const SITE = `.*?`;", lambda m: "const SITE = `" + js_template(site) + "`;", js, count=1, flags=re.S)
    assert n == 1, "SITE constant not found in demo.js"
    for old, new in (('art("#9bd3a6", "#1f5e3b")', '"fernway/post.png"'),
                     ('art("#ffd27a", "#1f5e3b")', '"fernway/ad.png"')):
        assert old in js, old
        js = js.replace(old, new)
    old_sleep = "const sleep = (ms) => new Promise((r) => setTimeout(r, ms));"
    assert old_sleep in js
    js = js.replace(old_sleep, (
        "const sleep = (ms) => new Promise((r) => { let left = ms; const step = () => {"
        " if (window.__cwPaused) return setTimeout(step, 150);"
        " if (left <= 0) return r(); const d = Math.min(150, left); left -= d; setTimeout(step, d); }; step(); });"))
    js = local_fonts(js)
    demo.write_text(js, encoding="utf-8", newline="\n")

    # ── page: theme from the parent, no links out, website title ──
    html = (SRC / "business.html").read_text(encoding="utf-8")
    html = html.replace("<title>Business Builder — CantoWork</title>", "<title>Business Builder — live demo</title>")
    theme = ('<script>\n  /* website demo: theme comes from the page that embeds it */\n'
             '  (function () { var m = /[?&]theme=(dark|light)/.exec(location.search);'
             ' if (m) try { localStorage.setItem("cw:biz:theme", m[1] === "dark" ? "night" : "paper"); } catch (e) {} })();\n</script>\n')
    html = html.replace("<script>\n  (function () {\n    var t = \"night\"", theme + "<script>\n  (function () {\n    var t = \"night\"", 1)
    assert "website demo" in html
    (HERE / "business.html").write_text(html, encoding="utf-8", newline="\n")
    print("Built", HERE)


if __name__ == "__main__":
    main()
