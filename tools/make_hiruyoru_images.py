#!/usr/bin/env python3
"""ひるよる（apps/hiruyoru）の駒の絵（piece_a.jpg・piece_b.jpg）とアイコンを作る。リポジトリのルートで実行する。

駒の絵は 64x64 のグレースケールのベースライン JPEG（M5Paper はプログレッシブ JPEG を描けない）。
"""
import math
from PIL import Image, ImageDraw

S = 8  # 大きく描いて縮める（ふちをなめらかにする）


def sun(d, cx, cy, r, color):
    d.ellipse([cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55], fill=color)
    for k in range(8):
        a = math.radians(k * 45)
        x0, y0 = cx + r * 0.7 * math.cos(a), cy + r * 0.7 * math.sin(a)
        x1, y1 = cx + r * math.cos(a), cy + r * math.sin(a)
        d.line([(x0, y0), (x1, y1)], fill=color, width=int(r * 0.16))


def moon(d, cx, cy, r, color, bg):
    d.ellipse([cx - r * 0.85, cy - r * 0.85, cx + r * 0.85, cy + r * 0.85], fill=color)
    o = r * 0.45
    d.ellipse([cx - r * 0.75 + o, cy - r * 0.85 - o * 0.4, cx + r * 0.75 + o, cy + r * 0.65 - o * 0.4], fill=bg)


def piece(kind, path, size=64):
    n = size * S
    im = Image.new("L", (n, n), 255)
    d = ImageDraw.Draw(im)
    c = n / 2
    r = n * 0.46
    if kind == "a":
        sun(d, c, c, r, 110)  # 太陽は灰色
    else:
        moon(d, c, c, r, 0, 255)  # 月は黒
    im = im.resize((size, size), Image.LANCZOS)
    im.save(path, "JPEG", quality=92, progressive=False, optimize=True)


def icon(path, size=128):
    n = size * S
    im = Image.new("RGB", (n, n), (52, 73, 94))
    d = ImageDraw.Draw(im)
    cell = n * 0.36
    x0 = (n - cell * 2) / 2
    for r in range(2):
        for c in range(2):
            x, y = x0 + c * cell, x0 + r * cell
            d.rounded_rectangle([x + n * 0.01, y + n * 0.01, x + cell - n * 0.01, y + cell - n * 0.01], radius=n * 0.03, fill=(255, 255, 255))
            cx, cy = x + cell / 2, y + cell / 2
            if (r + c) % 2 == 0:
                sun(d, cx, cy, cell * 0.4, (242, 153, 74))
            else:
                moon(d, cx, cy, cell * 0.4, (52, 73, 94), (255, 255, 255))
    im.resize((size, size), Image.LANCZOS).save(path, optimize=True)


piece("a", "apps/hiruyoru/piece_a.jpg")
piece("b", "apps/hiruyoru/piece_b.jpg")
icon("apps/hiruyoru/icon.png")
