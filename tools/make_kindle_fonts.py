#!/usr/bin/env python3
"""Kindle 版の字体を作る。リポジトリのルートで実行する。

  python3 tools/make_kindle_fonts.py [--out build/kindle-fonts]

Kindle 版は M5Paper の画面（540x960）を 1.75 倍の細かさ（945x1680）で描く。アプリが M5.Lcd の
efont（日本語の点の字、12 / 16 / 24 ドット）を選んだとき、代わりにこのなめらかな字（Noto Sans JP、
21 / 28 / 42 ドット）で描く（kindle/cmodules/kindle/lcd.cpp）。

- 書体と作り方はリーダーの共通フォントと同じ（tools/make_shared_fonts.py の static_font、
  tools/m5book-convert.py の make_vlw）
- 入れる字: ASCII と JIS X 0208 の全部（第2水準の漢字まで）と、CP932 の NEC 特殊文字（①など）

出力: noto-<大きさ>.vlw と縦書き用の noto-<大きさ>v.vlw（漢字などを左に 90 度回した字形。リーダーの縦書き。tools/build_site.py --kindle-fonts で Pages の kindle/fonts/ に入れ、
Kindle の同期アプリが /mnt/us/m5kindle/fonts/ に取ってくる）と OFL.txt
"""

import argparse
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZES = (21, 28, 42)  # efont 12 / 16 / 24 の 1.75 倍


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def jis_codes():
    s = set(range(0x20, 0x7F))
    for hi in list(range(0x81, 0xA0)) + list(range(0xE0, 0xEB)):
        for lo in range(0x40, 0xFD):
            if lo == 0x7F:
                continue
            try:
                ch = bytes((hi, lo)).decode("cp932")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and ord(ch) != 0xFFFD:
                s.add(ord(ch))
    s.update(map(ord, "〜～‖∥－−￢¬—―"))
    return s


def main():
    ap = argparse.ArgumentParser(description="Kindle 版の字体を作る")
    ap.add_argument("--out", type=Path, default=ROOT / "build/kindle-fonts")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    shared = load("make_shared_fonts", "make_shared_fonts.py")
    conv = shared.convert_module()
    ttf, _ = shared.static_font("notosansjp/NotoSansJP[wght].ttf", "NotoSansJP")
    codes = sorted(jis_codes())
    for size in SIZES:
        for vertical in (False, True):
            data = conv.make_vlw(codes, [str(ttf)], size, vertical)
            name = f"noto-{size}{'v' if vertical else ''}.vlw"
            (args.out / name).write_bytes(data)
            print(f"{name}: {len(codes)} 字 {len(data) // 1024} KB", flush=True)
    (args.out / "OFL.txt").write_bytes(shared.fetch(shared.LICENSE).read_bytes())


if __name__ == "__main__":
    main()
