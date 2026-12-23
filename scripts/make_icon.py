"""Generates the 1024x1024 source app icon (frontend/app-icon.png) without extra deps.
Then run: cd frontend; npx tauri icon app-icon.png
"""
import struct
import sys
import zlib
from pathlib import Path

import numpy as np

N = 1024
y, x = np.mgrid[0:N, 0:N].astype(np.float32)
img = np.zeros((N, N, 4), np.uint8)


def rrect(x0, y0, x1, y1, r):
    cx = np.clip(x, x0 + r, x1 - r)
    cy = np.clip(y, y0 + r, y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


bg = rrect(64, 64, 960, 960, 200)
t = (y / N)[..., None]
grad = (np.array([16, 185, 129]) * (1 - t) + np.array([5, 120, 110]) * t).astype(np.uint8)
img[bg, :3] = grad[bg]
img[bg, 3] = 255
# play triangle
tri = (x > 380) & (x < 650) & (np.abs(y - 400) < (x - 380) * 0.0 + (650 - x) * 0.6)
img[tri] = [255, 255, 255, 255]
# subtitle bars
for (x0, x1, yc) in ((240, 784, 720), (330, 694, 820)):
    m = rrect(x0, yc - 34, x1, yc + 34, 34)
    img[m] = [15, 23, 42, 235]

out = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "frontend" / "app-icon.png")
raw = b"".join(b"\x00" + img[r].tobytes() for r in range(N))


def chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", N, N, 8, 6, 0, 0, 0)) + \
    chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
out.write_bytes(png)
print("wrote", out)
