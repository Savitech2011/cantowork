# Fernway photos to generate

These are photos only, with **no text, logos or watermarks** in the image. The website and the social designs add the type themselves, so the words stay crisp and correctly spelled.

Save each image with the file name shown, then drop it in the chat.

**Shared style:** add this to the end of every prompt.

> Editorial interior photography, soft natural daylight, calm and premium, muted cream and deep forest-green palette, matte cream ceramic planters, shallow depth of field, shot on a 35mm lens, realistic, no text, no logos, no watermark.

| File | Shape | Prompt |
|---|---|---|
| `hero.jpg` | Portrait 4:5 | A bright modern open-plan office in Austin with large windows. Healthy plants are placed between light-oak desks: a tall fiddle-leaf fig, snake plants and trailing pothos on a shelf. Late-morning sun, no people, tidy and airy, warm white walls. |
| `plant-1.jpg` | Square 1:1 | A tall snake plant in a matte cream ceramic planter on a light-oak floor beside a white office wall. Soft side light, minimal, centred. |
| `plant-2.jpg` | Square 1:1 | A fiddle-leaf fig in a large matte cream planter in the bright corner of a modern office meeting room, next to a window with sheer curtains. |
| `plant-3.jpg` | Square 1:1 | Golden pothos trailing from a matte cream pot on top of a light-oak office shelf with a few neutral books. Leaves catch soft daylight. |
| `post-photo.jpg` | Tall portrait 1:2 | A close-up of a lush monstera and a snake plant in cream planters next to a laptop on a light-oak desk. The plants fill the frame vertically. |
| `story-photo.jpg` | Vertical 9:16 | A light, plant-filled office corridor seen from eye level, with greenery on both sides and soft morning sun. Leave calm, darker space at the top and bottom of the frame for text. |
| `linkedin-photo.jpg` | Square 1:1 | A small team table in a modern office with a large leafy plant behind it. Coffee cups, a notebook, warm daylight and no faces visible. |
| `ad-photo.jpg` | Square 1:1 | Hands in a green apron gently misting the leaves of a healthy office plant in a cream pot. Soft daylight and a clean, out-of-focus office background. Keep the lower third simple, because a text card sits there. |

**After you drop them in:**
1. I place them in `website/demo-biz/fernway/`.
2. I run `render_posters.py` to make `post.png`, `story.png`, `linkedin.png` and `ad.png`.
3. I run `build_demo.py` to update the live demo.
4. I recapture the website, marketing and approvals screenshots.
