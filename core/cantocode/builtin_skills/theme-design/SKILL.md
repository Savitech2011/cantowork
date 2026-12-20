---
name: theme-design
description: "Design a custom animated background theme for CantoCode itself (the backdrop behind the chat): AI image or video plus animated code layers, or code only. Use for /custom-theme requests and any ask to change CantoCode's background, theme, look or colors."
---

# Designing a CantoCode background theme

A theme is a folder in the themes folder (`custom_theme action='list'` prints its path) holding up to three things:

| file | what it is |
| --- | --- |
| `background.jpg/.png/.webp` or `background.mp4/.webm` | the AI-made art: a still (drifts slowly, Ken Burns) or a looping video |
| `scene.html` | the code layer: a transparent, animated HTML page drawn **on top of** the media (or alone, for code-only themes) |
| `preview.png` | optional 640x400 thumbnail for the picker |

You never write `theme.json` by hand: `custom_theme action='save'` writes it, copies the media in and turns the
theme on. The app paints the media full-screen (object-fit: cover), lays `scene.html` over it in a sandboxed,
transparent iframe, adds a dark "dim" veil and makes the sidebar, composer and panels frosted glass.

## 1. Pick the approach

Unless the user already said "code only" / "no AI" / "pure CSS", ask with `ask_user` (one question, single choice):

1. **AI visuals + animated layers (Recommended)** — `generate_image` makes a detailed, painterly still; `scene.html`
   brings it to life (falling snow, rain, drifting fog, stars twinkling, fireflies, light rays, a glow pulsing on
   the sun, embers, scanlines…). Best quality, quick.
2. **AI video loop** — `generate_ai_video` films 1-3 shots (2-5 s each, ~1 min per shot), joined and looped. Real
   footage, slower to make. Add a light `scene.html` only if it helps (e.g. a vignette or particles).
3. **Code only** — everything drawn with canvas/SVG/CSS in `scene.html`. Crisp, tiny, infinitely smooth; best for
   geometric, neon, retro, minimal and data-ish looks.

## 2. Make the art (AI paths)

- Image prompt: describe a **wide 16:9 scene, no text, no letters, no logos, no UI**, the palette, the light, and
  ask for the **center to be calm and darker / emptier** (the chat sits there) with interest at the edges and
  bottom corners. Example tail: "wide cinematic 16:9 composition, empty dark sky in the center, detail framed on
  the left and right edges, no text".
- Video: `generate_ai_video` with shots whose camera barely moves (a slow push-in, drifting clouds, water
  rippling) so it loops calmly; width 1280, height 720. Then make it loop seamlessly and small with `edit_media`
  (crossfade the end into the start if possible, H.264 crf 28, no audio, max ~20 MB).
- Look at the result with `describe_image` and regenerate if it has text, a busy center, or the wrong mood.

## 3. Write scene.html (the code layer)

Write it to `<themes folder>/<theme-id>/scene.html` with `write_file`. Contract:

```html
<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0;height:100%;overflow:hidden;background:transparent}canvas{position:fixed;inset:0;width:100%;height:100%}</style>
</head><body><canvas id="c"></canvas><script>
const c = document.getElementById('c'), x = c.getContext('2d');
let W, H, dpr = Math.min(devicePixelRatio || 1, 1.5);
function size(){ W = innerWidth; H = innerHeight; c.width = W*dpr; c.height = H*dpr; x.setTransform(dpr,0,0,dpr,0,0); }
addEventListener('resize', size); size();
let still = false;                       // the app turns motion off → draw one frame and stop
function frame(t){ /* draw */ if (!still) requestAnimationFrame(frame); }
requestAnimationFrame(frame);
addEventListener('message', (e) => {     // events from CantoCode
  const d = e.data || {}; if (d.source !== 'cantocode') return;
  if (d.event === 'turn_end') { /* celebrate: burst, ripple, flash */ }
  if (d.event === 'motion') { still = !d.on; if (d.on) requestAnimationFrame(frame); }
});
</script></body></html>
```

Rules:
- **Transparent background** when there is media underneath; a code-only scene paints its own full background.
- Self-contained. No `fetch`/XHR/WebSocket (blocked). Files next to scene.html load by relative path. Scripts and
  styles may come only from cdn.jsdelivr.net, cdnjs.cloudflare.com or unpkg.com (pin exact versions), fonts from
  Google Fonts. Plain canvas 2D is almost always enough; three.js is fine for real 3D.
- **Performance is part of the design**: one canvas, `requestAnimationFrame`, cap devicePixelRatio at 1.5,
  pre-render static layers to an offscreen canvas on resize, keep particle counts modest (≤ 400), no per-frame
  `filter: blur()` on the full canvas (draw glows at low resolution and scale up instead). It must stay smooth
  while the user codes for hours.
- **Legibility**: the middle 60% of the width is where the chat lives — keep it calm, darker and low-contrast;
  put bright, busy detail at the edges, top corners and the bottom. Avoid large white areas in dark themes.
- React to `turn_end` with something short and delightful (≤ 4 s) that fits the theme — fireworks, a ripple,
  a shooting star, a lightning flash. Nothing on `turn_start`.
- Respect `motion` off (draw a single still frame).
- Size ≤ 600 KB.

## 4. Save, apply, check

```
custom_theme action='save' name='Neon Rain' description='…' tone='dark' accent='#ff3d81'
             media_path='<path to the generated image or video>' scene_path='<themes folder>/neon-rain/scene.html'
             motion='kenburns' dim=0.35
```

- `name`: a short human title ("Deep Ocean Night"), not a slug. Paths may be absolute or relative to the themes folder.
- `tone`: `dark` (light text) for nearly every animated scene; `light` only for bright, pale art.
- `accent`: one saturated color from the art, used for buttons and links.
- `dim` (0-0.8): how much the backdrop is darkened behind the chat. 0.25-0.45 is typical; more for busy art.
- **Look at it before you finish.** The saved scene is served at
  `http://127.0.0.1:5000/api/cantocode/themes/<id>/file/scene.html` (code layer only; the media sits under it in the
  app). Open it with the browser tools, take a screenshot and judge it honestly against the quality bar: it should
  read as a premium animated wallpaper — layered depth (background gradient, 2-3 parallax layers, glow, one hero
  element such as a moon, sun, skyline or creature), rich color, and visible motion — not a flat gradient with a few
  dots. If it's thin, improve the scene and save again. Two rounds at most.
- Optionally render a thumbnail (screenshot the scene in the browser at 1280x800, save as preview.png beside it, and
  pass `preview_path`).
- If the save reports an error, fix it and save again. Finish with two sentences: what the theme looks like and
  that the user can switch any time with /custom-theme.
