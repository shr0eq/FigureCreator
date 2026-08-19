"""Generates the Figure Creator app icon (1024x1024 PNG).

Design: a macOS-style rounded-square with a deep blue→teal gradient, holding
a white "figure" panel that shows exactly what the app makes — L-shaped axes,
a fitted line, and scatter points in the app's accent colors. Drawn at 4x and
downsampled for clean anti-aliased edges.

Run:  python resources/make_icon.py
Produces: resources/icon_1024.png
"""

from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw

SS = 4  # supersample factor
S = 1024
N = S * SS


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def rounded_rect_mask(size, radius):
    m = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=255)
    return m


def main():
    here = os.path.dirname(os.path.abspath(__file__))

    # --- background: vertical gradient inside a rounded square (squircle-ish)
    top = (0x1E, 0x3A, 0x8A)      # deep indigo-blue
    bottom = (0x0E, 0x9E, 0xB0)   # teal
    bg = Image.new("RGB", (N, N), top)
    px = bg.load()
    for y in range(N):
        t = y / (N - 1)
        c = lerp(top, bottom, t)
        for x in range(N):
            px[x, y] = c

    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    img.paste(bg, (0, 0), rounded_rect_mask(N, int(N * 0.225)))

    draw = ImageDraw.Draw(img)

    # --- white figure panel
    pad = int(N * 0.18)
    panel = [pad, pad, N - pad, N - pad]
    draw.rounded_rectangle(panel, radius=int(N * 0.05), fill=(255, 255, 255))

    # plot area inside the panel (leave room for axes on left/bottom)
    plx0 = pad + int(N * 0.115)
    ply1 = N - pad - int(N * 0.115)
    plx1 = N - pad - int(N * 0.07)
    ply0 = pad + int(N * 0.07)

    axis_col = (0x2B, 0x2B, 0x2B)
    aw = int(N * 0.012)
    # L-shaped axes
    draw.line([plx0, ply0, plx0, ply1], fill=axis_col, width=aw)
    draw.line([plx0, ply1, plx1, ply1], fill=axis_col, width=aw)
    # small ticks
    tick = int(N * 0.022)
    for i in range(1, 4):
        x = plx0 + (plx1 - plx0) * i / 4
        draw.line([x, ply1, x, ply1 + tick], fill=axis_col, width=aw)
        y = ply1 - (ply1 - ply0) * i / 4
        draw.line([plx0 - tick, y, plx0, y], fill=axis_col, width=aw)

    # --- fit line (accent red)
    red = (0xE2, 0x3D, 0x3D)
    lw = int(N * 0.018)
    fx0, fy0 = plx0 + int(N * 0.02), ply1 - int(N * 0.03)
    fx1, fy1 = plx1 - int(N * 0.02), ply0 + int(N * 0.06)
    draw.line([fx0, fy0, fx1, fy1], fill=red, width=lw)

    # --- scatter points (accent orange/blue) sitting along a rising trend
    def data_point(t):
        x = fx0 + (fx1 - fx0) * t
        base = fy0 + (fy1 - fy0) * t
        wob = math.sin(t * 7.0) * (N * 0.018)
        return x, base + wob

    r = int(N * 0.028)
    blue = (0x1F, 0x77, 0xB4)
    orange = (0xF0, 0x8A, 0x24)
    for i, t in enumerate([0.06, 0.2, 0.34, 0.48, 0.62, 0.76, 0.9]):
        cx, cy = data_point(t)
        col = blue if i % 2 == 0 else orange
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col,
                     outline=(255, 255, 255), width=int(N * 0.006))

    out = img.resize((S, S), Image.LANCZOS)
    path = os.path.join(here, "icon_1024.png")
    out.save(path)
    print("saved", path)


if __name__ == "__main__":
    main()
