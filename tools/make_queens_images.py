#!/usr/bin/env python3
"""クイーン置きパズル（apps/queens）の画像を作り直す。リポジトリのルートで実行する。

  apps/queens/queen.jpg  盤面に置くクイーン（王冠）の絵。128x128 のグレースケールのベースライン JPEG
  apps/queens/icon.png   ランチャーのアイコン（128x128）
"""
from PIL import Image, ImageDraw

S = 4
N = 128 * S


def crown(d, ox, oy, scale, fill, outline=None, width=0):
    """王冠（5 つの山と台）を描く。ox, oy は左上、scale は 128 を 1 とした大きさ。"""
    def p(x, y):
        return (ox + x * scale * S, oy + y * scale * S)

    body = [p(14, 98), p(10, 40), p(36, 66), p(48, 26), p(64, 60), p(80, 26), p(92, 66), p(118, 40), p(114, 98)]
    d.polygon(body, fill=fill, outline=outline, width=width)
    d.rounded_rectangle([p(14, 102), p(114, 116)], radius=4 * scale * S, fill=fill)
    for x, y in ((10, 40), (48, 26), (80, 26), (118, 40), (64, 54)):
        r = 8 * scale * S
        cx, cy = p(x, y)
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill)


# queen.jpg: 白地に黒い王冠（電子ペーパーで見やすいように、くっきり）
im = Image.new("L", (N, N), 255)
d = ImageDraw.Draw(im)
crown(d, 0, 0, 1, 0)
# 台に白い窓（宝石）を 3 つ
for x in (38, 64, 90):
    d.ellipse([(x - 5) * S, (109 - 4) * S, (x + 5) * S, (109 + 4) * S], fill=255)
im.resize((128, 128), Image.LANCZOS).save("apps/queens/queen.jpg", quality=92, progressive=False, optimize=False)

# icon.png: 色の付いた 3x3 の盤と王冠
im = Image.new("RGB", (N, N), (16, 20, 24))
d = ImageDraw.Draw(im)
cols = [(155, 89, 182), (242, 153, 74), (86, 204, 242), (111, 207, 151), (235, 87, 87), (242, 201, 76)]
lay = [[0, 0, 1], [2, 0, 1], [2, 3, 3]]
cell = N // 3
for r in range(3):
    for c in range(3):
        d.rectangle([c * cell, r * cell, (c + 1) * cell - 1, (r + 1) * cell - 1], fill=cols[lay[r][c]])
for i in range(1, 3):
    d.line([(i * cell, 0), (i * cell, N)], fill=(16, 20, 24), width=2 * S)
    d.line([(0, i * cell), (N, i * cell)], fill=(16, 20, 24), width=2 * S)
crown(d, 20 * S, 22 * S, 0.7, (255, 255, 255))
im.resize((128, 128), Image.LANCZOS).save("apps/queens/icon.png", optimize=True)
