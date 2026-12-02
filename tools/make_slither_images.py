#!/usr/bin/env python3
"""スリザーリンク（apps/slither）のアイコンを作り直す。リポジトリのルートで実行する。

  apps/slither/icon.png   ランチャーのアイコン（128x128）
"""
from PIL import Image, ImageDraw, ImageFont

S = 4
N = 128 * S
BG = (16, 20, 24)
DOT = (150, 160, 170)
LINE = (242, 201, 76)
NUM = (235, 240, 245)

# 3x3 マスの盤と、その答えの輪（点の座標で、ひと回り）
loop = [(0, 0), (2, 0), (2, 2), (3, 2), (3, 3), (1, 3), (1, 1), (0, 1), (0, 0)]
clues = {(0, 0): 3, (0, 2): 1, (1, 1): 2, (2, 2): 3}  # (行, 列): 数字

im = Image.new("RGB", (N, N), BG)
d = ImageDraw.Draw(im)
m = 20 * S
cs = (N - m * 2) // 3


def p(x, y):
    return (m + x * cs, m + y * cs)


# 輪が通る点（角だけでなく、まっすぐ通る点も）
on_loop = set()
for (x1, y1), (x2, y2) in zip(loop, loop[1:]):
    for t in range(max(abs(x2 - x1), abs(y2 - y1)) + 1):
        on_loop.add((x1 + (x2 > x1) * t - (x2 < x1) * t, y1 + (y2 > y1) * t - (y2 < y1) * t))

d.line([p(x, y) for x, y in loop], fill=LINE, width=9 * S, joint="curve")
for x, y in loop:
    cx, cy = p(x, y)
    r = 9 * S // 2
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=LINE)
for y in range(4):
    for x in range(4):
        cx, cy = p(x, y)
        r = 3 * S
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=LINE if (x, y) in on_loop else DOT)
font = ImageFont.truetype("DejaVuSans-Bold.ttf", 22 * S)
for (r, c), k in clues.items():
    cx, cy = p(c + 0.5, r + 0.5)
    d.text((cx, cy), str(k), fill=NUM, font=font, anchor="mm")
im.resize((128, 128), Image.LANCZOS).save("apps/slither/icon.png", optimize=True)
