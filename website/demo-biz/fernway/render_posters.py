"""Render the Fernway designs in posters.html to PNG files next to it.

post.png (1080x1080), story.png (1080x1920), linkedin.png (1200x627), ad.png (1080x1080).
The photos they use (post-photo.jpg, story-photo.jpg, linkedin-photo.jpg,
ad-photo.jpg) sit in this folder; a missing photo falls back to a green gradient.
    python website/demo-biz/fernway/render_posters.py
"""
import asyncio
from pathlib import Path

from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent


async def main() -> None:
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 2600, "height": 2200})
        await pg.goto(HERE.joinpath("posters.html").as_uri(), wait_until="networkidle")
        await pg.evaluate("document.fonts.ready")
        await pg.wait_for_timeout(400)
        for name in ("post", "story", "linkedin", "ad"):
            await pg.locator(f"#{name}").screenshot(path=str(HERE / f"{name}.png"))
            print("rendered", name)
        await b.close()


if __name__ == "__main__":
    asyncio.run(main())
