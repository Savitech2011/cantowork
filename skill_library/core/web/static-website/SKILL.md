---
name: static-website
description: Build a fast, responsive static website or landing page with plain HTML/CSS/JS, preview it locally and get it ready to publish.
---

# Static website

## 1. Brief
Purpose, audience, sections, brand colours/fonts, and the one action visitors should
take. Collect real copy and images from the user where possible; mark placeholders
clearly.

## 2. Structure
```
site/
  index.html
  css/style.css
  js/main.js        (only if needed)
  assets/           (images, icons, favicon)
```

## 3. Build guidelines
- Semantic HTML: `header`, `nav`, `main`, `section`, `footer`; one `h1`.
- `<meta name="viewport" content="width=device-width, initial-scale=1">`, a real
  `<title>` and meta description, Open Graph tags for sharing.
- CSS: custom properties for colours/spacing, mobile-first with `min-width`
  breakpoints, `clamp()` for fluid type, CSS grid/flex for layout.
- Images: sized correctly, `loading="lazy"`, `alt` text, WebP where possible (see
  `image-batch-edits`).
- Accessibility: colour contrast ≥ 4.5:1, visible focus styles, labelled form
  fields, keyboard-reachable menu.
- Keep JavaScript minimal; no framework unless the user wants one.

## 4. Preview and check
- Serve: `run_command` with `python -m http.server 8000` in the site folder,
  `background=true`.
- Open `http://localhost:8000` with `browser_control`, take snapshots, and use
  action `look` to check layout. Check a narrow window too.
- Fix broken links: snapshot lists every link; open the internal ones.

## 5. Publish (the user decides where)
Options: GitHub Pages, Netlify or Cloudflare Pages (drag-and-drop the folder or
connect a repo), or any web host via FTP. Publishing makes the site public —
confirm before deploying.
