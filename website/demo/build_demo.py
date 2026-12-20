"""Build the website's live app demo from the real CantoWork front-end.

Copies the app's own HTML, CSS and JS from ui/web_hud/static into this
folder and injects demo-driver.js at the top of <head>. The driver stands in
for the CantoWork core (fake /api responses + a fake /ws/chat socket) and plays
a scripted task, so the website shows the real interface, not a mock-up.

Run it again whenever the app UI changes:
    python website/demo/build_demo.py
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1] / "ui" / "web_hud" / "static"

FILES = [
    "app.css", "canto-blocks.css", "collab.css", "files.css", "prompt-kit.css",
    "canto-glass.css", "app-menu.css",
    "crew.js", "prompt-kit.js", "canto-blocks.js", "app.js", "app-menu.js",
    "files.js", "collab.js", "chat-extras.js",
    "logo.svg", "notebook-mark.svg", "cantocode-mark.svg",
]
# scripts the demo doesn't need (microphone, desktop pet)
DROP_SCRIPTS = ("voice-core.js", "petctl.js")


# Google Fonts would send every visitor's IP address to Google; the site serves
# the same fonts itself from /assets/fonts (see privacy.html#cookies).
_FONTS = "/assets/fonts/fonts.css?v=1"


def local_fonts(text: str) -> str:
    """Swap Google Fonts links and @imports for the site's own font file."""
    text = re.sub(r'<link rel="preconnect" href="https://fonts\.(googleapis|gstatic)\.com"( crossorigin)?>\n?', "", text)
    text = re.sub(r'<link href="https://fonts\.googleapis\.com/css2\?[^"]*" rel="stylesheet">',
                  f'<link rel="stylesheet" href="{_FONTS}">', text)
    return re.sub(r'@import url\("https://fonts\.googleapis\.com/css2\?[^"]*"\);', f'@import url("{_FONTS}");', text)


def main() -> None:
    for name in FILES:
        shutil.copy2(SRC / name, HERE / name)

    html = (SRC / "app.html").read_text(encoding="utf-8")
    # no three.js import map: the demo never loads the 3D companions
    html = re.sub(r'<script type="importmap">.*?</script>\n?', "", html, flags=re.S)
    for s in DROP_SCRIPTS:
        html = re.sub(rf'<script src="{re.escape(s)}[^"]*"></script>\n?', "", html)
    html = html.replace("<title>CantoWork</title>", "<title>CantoWork — live demo</title>")
    html = html.replace("<head>", '<head>\n<meta name="robots" content="noindex">\n'
                        '<script src="demo-driver.js?v=2"></script>', 1)
    html = local_fonts(html)
    (HERE / "index.html").write_text(html, encoding="utf-8")
    print(f"demo built from {SRC} -> {HERE}")


if __name__ == "__main__":
    main()
