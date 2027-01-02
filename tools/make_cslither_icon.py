# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow"]
# ///
"""カラースリザーリンク（apps/cslither）のアイコンを描く。リポジトリのルートで実行する。

  uv run tools/make_cslither_icon.py
"""
from PIL import Image, ImageDraw

S = 4  # 4 倍で描いて縮める
COLORS = {"r": (224, 0, 16), "b": (0, 40, 208), "y": (255, 208, 0)}
CELLS = ["b.r", "yr.", "b.y"]  # 輪の内側は r と y
INSIDE = {(0, 2), (1, 0), (1, 1), (1, 2), (2, 2)}


def main():
    im = Image.new("RGB", (128 * S, 128 * S), (255, 255, 255))
    d = ImageDraw.Draw(im)
    x0, cs, gap = 13 * S, 34 * S, 6 * S
    for r, row in enumerate(CELLS):
        for c, v in enumerate(row):
            x, y = x0 + c * cs, x0 + r * cs
            if v != ".":
                d.rounded_rectangle([x + gap, y + gap, x + cs - gap, y + cs - gap], 3 * S, fill=COLORS[v])
    t = 3 * S
    for r in range(3):
        for c in range(3):
            if (r, c) not in INSIDE:
                continue
            x, y = x0 + c * cs, x0 + r * cs
            for dr, dc, seg in ((-1, 0, (x, y, x + cs, y)), (1, 0, (x, y + cs, x + cs, y + cs)),
                                (0, -1, (x, y, x, y + cs)), (0, 1, (x + cs, y, x + cs, y + cs))):
                if (r + dr, c + dc) not in INSIDE:
                    d.rectangle([seg[0] - t, seg[1] - t, seg[2] + t, seg[3] + t], fill=(0, 0, 0))
    for r in range(4):
        for c in range(4):
            x, y, q = x0 + c * cs, x0 + r * cs, 5 * S
            d.ellipse([x - q, y - q, x + q, y + q], fill=(0, 0, 0))
    im.resize((128, 128), Image.LANCZOS).save("apps/cslither/icon.png", optimize=True)


if __name__ == "__main__":
    main()
