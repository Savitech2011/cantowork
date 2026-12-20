---
name: scrape-websites
description: Collect structured data from websites politely and reliably — APIs first, then HTML parsing, then a real browser for dynamic pages.
---

# Scrape websites

## Ground rules
- Check the site's terms and `robots.txt`; don't scrape behind logins the user
  doesn't own, and never bypass captchas or paywalls.
- Go slow: 1–2 requests per second, a descriptive User-Agent, cache pages you've
  already fetched.
- Collect only what the task needs; be careful with personal data.

## 1. Look for an API first
Check the site's docs for a public API, and look at the page source for `.json` or
`/api/` URLs. Many sites load their data from a JSON endpoint you can call
directly, which is far more reliable than parsing HTML.

## 2. Static HTML (`run_python`)
```python
import time, httpx
from bs4 import BeautifulSoup
headers = {"User-Agent": "Mozilla/5.0 (research script)"}
rows = []
with httpx.Client(headers=headers, timeout=30, follow_redirects=True) as c:
    for page in range(1, 6):
        html = c.get(f"https://example.com/list?page={page}").text
        soup = BeautifulSoup(html, "html.parser")
        for card in soup.select(".item"):
            rows.append({
                "title": card.select_one("h2").get_text(strip=True),
                "price": card.select_one(".price").get_text(strip=True),
                "url": card.select_one("a")["href"],
            })
        time.sleep(1.0)
import pandas as pd; pd.DataFrame(rows).to_csv("results.csv", index=False); print(len(rows))
```
Inspect one page's HTML first and test selectors on it before looping.

## 3. JavaScript-heavy pages
Use Playwright in `run_python` (headless) and wait for the content:
```python
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    pg = b.new_page(); pg.goto(url); pg.wait_for_selector(".item")
    items = pg.eval_on_selector_all(".item", "els => els.map(e => e.innerText)")
    b.close()
```
For a few pages, `browser_control` step by step is fine.

## 4. Clean and deliver
Normalise prices/dates, remove duplicates, keep the source URL per row, save to
CSV/Excel and report row counts plus anything that failed.
