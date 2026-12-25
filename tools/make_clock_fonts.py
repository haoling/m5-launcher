#!/usr/bin/env python3
"""時計アプリの「言葉」の表示に使うフォント（VLW）を作る。リポジトリのルートで実行する。

  python3 tools/make_clock_fonts.py

- 言い回し（apps/clock/clock_words.py）に出てくる字だけを入れる（32 字ほど）。言い回しを変えたら作り直す。
- 大きさは SIZES のドット数。時計は欄に収まるいちばん大きいものを使う。
- フォントは Google Fonts のリポジトリから取ってくる（どれも SIL Open Font License 1.1）。
  取ってきたものは build/fonts-cache/ に置き、次からはそれを使う。
- 出力: apps/clock/fonts/<id>-<大きさ>.vlw、<id>-<大きさ>-halo.vlw（縁取り）、<id>-OFL.txt（ライセンス）、
  fonts.json（一覧）
- 縁取りのフォントは、字の形を halo_px(大きさ) ドットずつ太らせたもの。時計は背景の上に字を描くとき、
  これを地の色で 1 回描いてから字を描く（同じ字を縦横斜めにずらして 8 回描くより速い）。
  字の左上は halo_px だけ左上にずれ、送り幅は元の字と同じ。M5GFX は字の上端の位置を、フォントの中で
  いちばん高い字に合わせるので、時計は縁取りを halo_px だけ上に描く（clock_face._words_text）。

VLW は M5GFX の loadFont() で読める形式（web/convert.js の makeVlw と同じ書き方）。

Kindle の時計セイバー用には、画面の細かさに合わせて大きく作る:

  python3 tools/make_clock_fonts.py --scale 1.75 --out build/kindle-fonts/clock

ファイル名・fonts.json の大きさ（sizes・halo）は論理座標のまま（時計の配置と同じ数）で、中の字は scale 倍の
ドット数で作る。fonts.json に "scale" を書く（Kindle の clocksaver.py が M5.FONT_SCALE にする）。
"""

import argparse

import json
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "apps/clock/fonts"
CACHE = ROOT / "build/fonts-cache"
BASE = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
SIZES = (32, 48, 72, 96)

# (id, 表示名, フォントのパス, ライセンスのパス, 太さ（可変フォントのとき）)
FONTS = (
    ("gothic", "ゴシック", "notosansjp/NotoSansJP[wght].ttf", "notosansjp/OFL.txt", 600),
    ("mincho", "明朝", "notoserifjp/NotoSerifJP[wght].ttf", "notoserifjp/OFL.txt", 600),
    ("maru", "丸ゴシック", "zenmarugothic/ZenMaruGothic-Medium.ttf", "zenmarugothic/OFL.txt", None),
    ("klee", "手書き風", "kleeone/KleeOne-SemiBold.ttf", "kleeone/OFL.txt", None),
    ("dot", "ドット風", "dotgothic16/DotGothic16-Regular.ttf", "dotgothic16/OFL.txt", None),
)


def download(url):
    """取ってくる。混んでいる（429・5xx）・つながらないときは、間を空けて 5 回まで試す"""
    for wait in (5, 15, 30, 60, None):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return r.read()
        except OSError as e:  # HTTPError・URLError・タイムアウト
            if wait is None or isinstance(e, urllib.error.HTTPError) and e.code != 429 and e.code < 500:
                raise
            print(f"retry in {wait}s: {e}", flush=True)
            time.sleep(wait)


def fetch(rel):
    path = CACHE / rel.replace("/", "__")
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        url = BASE + rel.replace("[", "%5B").replace("]", "%5D")
        print("download:", url)
        path.write_bytes(download(url))
    return path


def charset():
    sys.path.insert(0, str(ROOT / "apps/clock"))
    import clock_words as words

    return sorted(set("".join(words.all_phrases())))


def halo_px(size):
    """縁取りの太さ（ドット）。時計の clock_face._words_text と同じ。"""
    return max(2, size // 24)


def make_vlw(font, size, chars, grow=0):
    """PIL のフォントから VLW を作る（8 ビットの濃淡つき、字コードの順）。

    grow なら、字の形を grow ドットずつ太らせる（縁取りのフォント）。送り幅は変えない。
    """
    ascent = max(1, -font.getbbox("d", anchor="ls")[1])
    descent = max(0, font.getbbox("p", anchor="ls")[3])
    glyphs = []
    for ch in chars:
        code = ord(ch)
        adv = max(0, min(255, round(font.getlength(ch))))
        mask, (ox, oy) = font.getmask2(ch, mode="L", anchor="ls")
        w, h = mask.size
        if w == 0 or h == 0:
            glyphs.append((code, 0, 0, adv, 0, 0, b""))
            continue
        if grow:
            from PIL import Image

            img = Image.new("L", (w + 2 * grow, h + 2 * grow), 0)
            img.paste(Image.frombytes("L", (w, h), bytes(mask)), (grow, grow))
            img = img.filter(ImageFilter.MaxFilter(2 * grow + 1))
            w, h = img.size
            ox -= grow
            oy -= grow
            mask = img.tobytes()
        bits = bytes(mask)
        dx = max(-128, min(127, ox))
        dy = -oy  # 基準線から字の上端まで
        glyphs.append((code, h, w, adv, dy, dx, bits))
    glyphs.sort()
    out = bytearray(struct.pack(">6i", len(glyphs), 11, size, 0, ascent, descent))
    for code, h, w, adv, dy, dx, bits in glyphs:
        out += struct.pack(">7i", code, h, w, adv, dy, dx, 0)
    for g in glyphs:
        out += g[6]
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=float, default=1.0, help="字を何倍のドット数で作るか（Kindle は 1.75）")
    ap.add_argument("--out", default=str(OUT), help="出力先（既定は apps/clock/fonts）")
    args = ap.parse_args()
    k = args.scale
    out = Path(args.out)
    chars = charset()
    print("chars (%d): %s" % (len(chars), "".join(chars)))
    out.mkdir(parents=True, exist_ok=True)
    listing = []
    for fid, name, rel, lic, weight in FONTS:
        path = fetch(rel)
        (out / ("%s-OFL.txt" % fid)).write_bytes(fetch(lic).read_bytes())
        total = 0
        for size in SIZES:
            px = round(size * k)
            font = ImageFont.truetype(str(path), px)
            if weight is not None:
                font.set_variation_by_axes([weight])
            data = make_vlw(font, px, chars)
            (out / ("%s-%d.vlw" % (fid, size))).write_bytes(data)
            halo = make_vlw(font, px, chars, round(halo_px(size) * k))
            (out / ("%s-%d-halo.vlw" % (fid, size))).write_bytes(halo)
            total += len(data) + len(halo)
        listing.append({"id": fid, "name": name, "sizes": list(SIZES), "halo": [halo_px(s) for s in SIZES]})
        print("%s (%s): %d KB" % (fid, name, total // 1024))
    info = {"fonts": listing}
    if k != 1:
        info["scale"] = k
    (out / "fonts.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
