"""
Render the CantoWork app icon (packaging/assets/cantowork.ico + PNGs).

The mark: a 5x5 dot matrix forming a "C", with a single signal dot inside —
the assistant mid-sentence ("canto" = song). Same geometry as website/assets/logo.svg.

    python packaging/assets/make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
C_DOTS = [(1, 0), (2, 0), (3, 0), (0, 1), (0, 2), (0, 3), (1, 4), (2, 4), (3, 4)]
SIGNAL = (2, 2)
IRIS, CYAN = (107, 92, 255), (34, 211, 238)
INK = (23, 23, 28)


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def render(size: int) -> Image.Image:
    s = 8  # supersample for smooth circles
    S = size * s
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=int(S * 0.235), fill=INK + (255,))
    pad, cell = S * 0.2, S * 0.6 / 5
    r = cell * 0.36
    for gx in range(5):
        for gy in range(5):
            cx, cy = pad + cell * (gx + 0.5), pad + cell * (gy + 0.5)
            if (gx, gy) in C_DOTS:
                col = lerp(IRIS, CYAN, (gx + gy) / 8) + (255,)
            elif (gx, gy) == SIGNAL:
                col = CYAN + (255,)
            else:
                col = lerp(INK, (255, 255, 255), 0.10) + (255,)  # pre-blended: ImageDraw replaces, not composites
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    return img.resize((size, size), Image.LANCZOS)


def main():
    sizes = [16, 24, 32, 48, 64, 128, 256]
    big = render(256)
    big.save(HERE / "cantowork.ico", sizes=[(n, n) for n in sizes])
    render(512).save(HERE / "cantowork-512.png")
    print("wrote", HERE / "cantowork.ico")


if __name__ == "__main__":
    main()
