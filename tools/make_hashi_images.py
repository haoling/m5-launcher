#!/usr/bin/env python3
"""橋かけ（apps/hashi）のアイコンを作る。リポジトリのルートで実行する。"""
from PIL import Image, ImageDraw, ImageFont

S = 8  # 大きく描いて縮める（ふちをなめらかにする）
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def icon(path, size=128):
    n = size * S
    bg = (38, 110, 140)
    im = Image.new("RGB", (n, n), bg)
    d = ImageDraw.Draw(im)
    pos = {"a": (0.24, 0.24), "b": (0.76, 0.24), "c": (0.24, 0.76), "d": (0.76, 0.76)}
    pos = {k: (x * n, y * n) for k, (x, y) in pos.items()}
    line = (255, 255, 255)
    t = n * 0.035
    g = n * 0.05
    # a=b は 2 本、a-c と c-d は 1 本
    (ax, ay), (bx, by) = pos["a"], pos["b"]
    for o in (-g, g):
        d.rectangle([ax, ay + o - t / 2, bx, by + o + t / 2], fill=line)
    (cx, cy) = pos["c"]
    d.rectangle([ax - t / 2, ay, cx + t / 2, cy], fill=line)
    (dx, dy) = pos["d"]
    d.rectangle([cx, cy - t / 2, dx, dy + t / 2], fill=line)
    r = n * 0.17
    font = ImageFont.truetype(FONT, int(n * 0.2))
    for k, num in (("a", "3"), ("b", "2"), ("c", "2"), ("d", "1")):
        x, y = pos[k]
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255), outline=(20, 40, 60), width=int(n * 0.02))
        d.text((x, y), num, font=font, fill=(20, 40, 60), anchor="mm")
    im.resize((size, size), Image.LANCZOS).save(path, optimize=True)


icon("apps/hashi/icon.png")
