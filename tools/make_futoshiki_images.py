#!/usr/bin/env python3
"""不等号パズル（apps/futoshiki）のアイコンを作る。リポジトリのルートで実行する。"""
from PIL import Image, ImageDraw, ImageFont

S = 8  # 大きく描いて縮める（ふちをなめらかにする）


def digit_font(px):
    for name in ("DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "Arial Bold.ttf"):
        try:
            return ImageFont.truetype(name, px)
        except OSError:
            pass
    return ImageFont.load_default(size=px)


def icon(path, size=128):
    n = size * S
    bg = (52, 73, 94)
    im = Image.new("RGB", (n, n), bg)
    d = ImageDraw.Draw(im)
    cell = n * 0.32
    gap = n * 0.12
    x0 = (n - cell * 2 - gap) / 2
    font = digit_font(int(cell * 0.7))
    nums = ((1, 3), (2, None))
    for r in range(2):
        for c in range(2):
            x = x0 + c * (cell + gap)
            y = x0 + r * (cell + gap)
            d.rounded_rectangle([x, y, x + cell, y + cell], radius=n * 0.03, fill=(255, 255, 255))
            v = nums[r][c]
            if v:
                d.text((x + cell / 2, y + cell / 2), str(v), font=font, fill=bg, anchor="mm")
    w = n * 0.025
    accent = (242, 153, 74)
    # 上の段の間の「<」と、右の列の間の「∨」
    cx, cy, s = x0 + cell + gap / 2, x0 + cell / 2, gap * 0.28
    d.line([(cx + s, cy - s * 1.8), (cx - s, cy), (cx + s, cy + s * 1.8)], fill=accent, width=int(w), joint="curve")
    cx, cy = x0 + cell * 1.5 + gap, x0 + cell + gap / 2
    d.line([(cx - s * 1.8, cy - s), (cx, cy + s), (cx + s * 1.8, cy - s)], fill=accent, width=int(w), joint="curve")
    im.resize((size, size), Image.LANCZOS).save(path, optimize=True)


icon("apps/futoshiki/icon.png")
