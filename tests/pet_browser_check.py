"""Check real WebGL previews, composer tracking and chat recovery in Chromium."""
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "ui" / "web_hud" / "static"
OUTPUT = ROOT / "scratch" / "pet-browser-check"
OUTPUT.mkdir(parents=True, exist_ok=True)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(STATIC)))
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        page.set_default_timeout(10000)
        errors = []
        def page_error(error):
            errors.append(str(error))
            print("PAGE ERROR:", error, flush=True)
        page.on("pageerror", page_error)
        page.route("https://fonts.**/*", lambda r: r.abort())
        def api(route):
            if "/frame" in route.request.url:
                route.fulfill(status=204)
            elif "/chat" in route.request.url:
                route.fulfill(headers={"Access-Control-Allow-Origin": "*"}, json={"chat_id": "aabbccddeeff"})
            else:
                route.fulfill(headers={"Access-Control-Allow-Origin": "*"}, json={"character": "echo", "speak": False, "desktop": True, "visible": False})
        page.route("**/api/pet/**", api)
        page.add_init_script("""
          window.pywebview = {api: {
            card: async () => ({side:'left',sx:360,sy:40}),
            cursor: async () => null, focus: async () => true
          }};
          window.WebSocket = class {
            constructor() { this.readyState=1; window.testSocket=this;
              setTimeout(() => this.onopen?.(), 0); }
            send(s) { window.testSent=JSON.parse(s); }
          };
        """)
        base = f"http://127.0.0.1:{server.server_port}"
        page.goto(base + "/pet.html")
        page.wait_for_function("!!(window.__pet && window.petSetCharacter)")
        for name in ("echo", "pixel", "tempo"):
            page.evaluate("name => petSetCharacter(name)", name)
            page.wait_for_timeout(150)
            assert page.evaluate("__pet.character") == name
        page.locator("#t-chat").evaluate("b => b.click()")
        page.locator("#input").fill("A long prompt that should make the pet lean towards the text and follow the cursor as I keep typing.")
        assert page.evaluate("__pet.typing")
        page.locator("#c-send").click()
        page.wait_for_function("window.testSent?.type === 'user'")
        assert page.evaluate("__pet.busy")
        page.evaluate("testSocket.onclose()")
        assert not page.evaluate("__pet.busy")
        assert "Connection lost" in page.locator("#bubble").inner_text()
        # The chooser uses the same actual three.js renderer as the desktop pet.
        page.route("**/chooser", lambda r: r.fulfill(content_type="text/html", body='''
          <html><head><meta charset="utf-8"><script type="importmap">{"imports":{"three":"/vendor/three/three.module.js","three/addons/":"/vendor/three/addons/"}}</script></head>
          <body><script src="/petctl.js"></script></body></html>'''))
        page.goto(base + "/chooser")
        page.evaluate("() => { CantoPet.choose(); }")
        page.wait_for_function("document.querySelectorAll('.pet-card canvas').length === 3")
        page.wait_for_timeout(350)
        page.screenshot(path=str(OUTPUT / "characters.png"))
        page.keyboard.press("Escape")
        assert page.locator(".pet-scrim").count() == 0
        assert not errors, errors
        browser.close()
        print("PASS: three WebGL characters, chooser, long-prompt tracking, send and disconnect recovery")
finally:
    server.shutdown()
    server.server_close()
