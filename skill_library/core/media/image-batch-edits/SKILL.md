---
name: image-batch-edits
description: Resize, convert, compress, crop, rename, watermark or strip metadata from many images at once with Pillow.
---

# Batch image edits

Always write results to a new folder (e.g. `<folder>/edited`) and leave originals alone.

## Template (`run_python`)
```python
from pathlib import Path
from PIL import Image, ImageOps
src = Path(r"C:\path\to\photos"); out = src / "edited"; out.mkdir(exist_ok=True)
exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic"}
done = 0
for p in sorted(src.iterdir()):
    if p.suffix.lower() not in exts: continue
    im = ImageOps.exif_transpose(Image.open(p))      # respect camera rotation
    im.thumbnail((1920, 1920))                         # fit inside, keep aspect
    im = im.convert("RGB")
    im.save(out / (p.stem + ".jpg"), "JPEG", quality=85, optimize=True, progressive=True)
    done += 1
print(done, "images ->", out)
```
HEIC needs `pillow-heif` (`from pillow_heif import register_heif_opener; register_heif_opener()`).

## Variations
- **Exact size, cropped to fill:** `ImageOps.fit(im, (1080, 1080))`
- **Convert to WebP:** `im.save(path.with_suffix(".webp"), "WEBP", quality=80)`
- **Target file size:** lower `quality` in steps until `os.path.getsize` fits.
- **Watermark:** draw text with `ImageDraw` on an RGBA layer at ~40% opacity in a
  corner, then `Image.alpha_composite`.
- **Strip location/metadata:** re-save without `exif=` (shown above) — the copy has none.
- **Rename by date taken:** read `im.getexif().get(36867)` (DateTimeOriginal) and
  name files `YYYY-MM-DD_HHMMSS.jpg`, adding a counter on collisions.
- **Grayscale / auto-contrast:** `ImageOps.grayscale(im)`, `ImageOps.autocontrast(im)`.

Report how many files were processed, any that failed and why, and the output folder.
