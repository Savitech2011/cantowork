"""Persistent screenshot helper for the Opensky benchmark (opensky_run.js).

Opensky's headless Windows capture runs a PowerShell script per frame, and Windows
Defender blocks that script on this PC. This stays up for the whole run and answers
one line per request on stdin, with the same output Opensky's script produces:
  frame            -> primary screen, longest side <= 1440 px, JPEG q78, base64
  crop x y w h     -> region on the 0-1000 grid, PNG, base64
"""
import base64
import ctypes
import io
import sys

import mss
from PIL import Image

ctypes.windll.user32.SetProcessDPIAware()
sct = mss.mss()


def grab():
    mon = sct.monitors[1]
    raw = sct.grab(mon)
    return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


for line in sys.stdin:
    parts = line.split()
    if not parts:
        continue
    try:
        img = grab()
        W, H = img.size
        buf = io.BytesIO()
        if parts[0] == "crop":
            x, y, w, h = (float(v) for v in parts[1:5])
            left = min(W - 1, max(0, int(W * x / 1000)))
            top = min(H - 1, max(0, int(H * y / 1000)))
            cw = max(1, min(W - left, int(W * w / 1000)))
            ch = max(1, min(H - top, int(H * h / 1000)))
            img.crop((left, top, left + cw, top + ch)).save(buf, "PNG")
        else:
            k = min(1.0, 1440 / max(W, H))
            if k < 1:
                img = img.resize((max(1, round(W * k)), max(1, round(H * k))), Image.BILINEAR)
            img.save(buf, "JPEG", quality=78)
        sys.stdout.write(base64.b64encode(buf.getvalue()).decode() + "\n")
    except Exception as e:  # keep the line protocol alive
        sys.stdout.write("ERR " + str(e).replace("\n", " ") + "\n")
    sys.stdout.flush()
