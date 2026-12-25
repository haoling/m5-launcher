#!/usr/bin/env python3
"""Kindle 版の字体を作る。リポジトリのルートで実行する。

  python3 tools/make_kindle_fonts.py [--out build/kindle-fonts]

Kindle 版は M5Paper の画面（540x960）を 1.75 倍の細かさ（945x1680）で描く。アプリが M5.Lcd の
efont（日本語の点の字、12 / 16 / 24 ドット）を選んだとき、代わりにこのなめらかな字（Noto Sans JP、
21 / 28 / 42 ドット）で描く（kindle/cmodules/kindle/lcd.cpp）。

- 書体と作り方はリーダーの共通フォントと同じ（tools/make_shared_fonts.py の static_font、
  tools/m5book-convert.py の make_vlw）
- 入れる字: ASCII と JIS X 0208・0213 の全部（第4水準の漢字まで。ただし U+FFFF まで）と、CP932 の NEC 特殊文字（①など）、
  それに EPUB によく出る字（いろいろな空白・ラテン文字の記号・矢印・囲み数字・半角カナなど。EXTRA）のうち
  Noto Sans JP にあるもの。Noto に無い空白（細い空白・幅の無い空白など。BLANKS）は何も描かない字として足す。
  字体に無い字は M5GFX が四角い枠で描いてしまうため

出力: noto-<大きさ>.vlw と縦書き用の noto-<大きさ>v.vlw（漢字などを左に 90 度回した字形。リーダーの縦書き。tools/build_site.py --kindle-fonts で Pages の kindle/fonts/ に入れ、
Kindle の同期アプリが /mnt/us/m5kindle/fonts/ に取ってくる）と OFL.txt。
明朝（Noto Serif JP。serif-）と太字（大きさの後に b）は、マンガアプリの小説だけが使うので 42 ドットだけ
（serif-42.vlw・noto-42b.vlw・serif-42b.vlw と、それぞれの縦書き用）。
"""

import argparse
import importlib.util
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SIZES = (21, 28, 42)  # efont 12 / 16 / 24 の 1.75 倍
NOVEL_SIZES = (42,)  # 明朝と太字。ほかの大きさは伸び縮みさせて出す
BOLD = 700  # 太字の太さ
EXTRA = (
    (0x00A0, 0x024F),  # ノーブレークスペース・ラテン文字（é など）
    (0x2000, 0x206F),  # いろいろな空白（全角の半分・細い空白・幅の無い空白）・ダッシュ・引用符
    (0x2100, 0x23FF),  # 文字のような記号・数字の形・矢印・数学の記号（⋯ など）・技術の記号
    (0x2460, 0x24FF),  # 囲み数字
    (0x2500, 0x27BF),  # 罫線・図形・記号
    (0x2900, 0x2BFF),  # 矢印・記号の追加
    (0x3200, 0x33FF),  # 囲み文字・単位
    (0xF900, 0xFAFF),  # 互換漢字
    (0x3000, 0x303F),  # 和文の記号
    (0xFE30, 0xFE4F),  # 縦書きの記号
    (0xFF00, 0xFFEF),  # 全角・半角（半角カナ）
    (0xFEFF, 0xFEFF),  # 幅の無いノーブレークスペース
)
# Noto Sans JP に無い空白（細い空白 U+2009、幅の無い空白 U+200B など）。何も描かない字として足す。
# 値は送り幅（字の大きさに対する割合）
BLANKS = {
    0x2000: 1 / 2, 0x2001: 1, 0x2002: 1 / 2, 0x2003: 1, 0x2004: 1 / 3, 0x2005: 1 / 4,
    0x2006: 1 / 6, 0x2007: 1 / 2, 0x2008: 1 / 4, 0x2009: 1 / 5, 0x200A: 1 / 10,
    0x200B: 0, 0x200C: 0, 0x200D: 0, 0x200E: 0, 0x200F: 0, 0x2028: 0, 0x2029: 0,
    0x202F: 1 / 5, 0x205F: 2 / 9, 0x2060: 0, 0xFEFF: 0,
}


def add_blanks(data, size, codes):
    """VLW に何も描かない字を足す（M5GFX は字コードの順に探すので並べ直す）"""
    n = struct.unpack(">i", data[:4])[0]
    rows = [data[24 + 28 * i:52 + 28 * i] for i in range(n)]
    for code in codes:
        rows.append(struct.pack(">7i", code, 0, 0, round(size * BLANKS[code]), 0, 0, 0))
    # 大きさ 0 の字は字形の並びに何も足さないので、表だけ並べ直せばよい
    rows.sort(key=lambda r: struct.unpack(">i", r[:4])[0])
    return struct.pack(">i", len(rows)) + data[4:24] + b"".join(rows) + data[24 + 28 * n:]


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
    for hi in list(range(0x81, 0xA0)) + list(range(0xE0, 0xFD)):
        for lo in range(0x40, 0xFD):
            try:
                ch = bytes((hi, lo)).decode("shift_jis_2004")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and ord(ch) <= 0xFFFF:  # M5GFX の字体は 16 ビットの字コードまで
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
    serif, _ = shared.static_font("notoserifjp/NotoSerifJP[wght].ttf", "NotoSerifJP")
    ttf_b, _ = shared.static_font("notosansjp/NotoSansJP[wght].ttf", "NotoSansJP", BOLD)
    serif_b, _ = shared.static_font("notoserifjp/NotoSerifJP[wght].ttf", "NotoSerifJP", BOLD)
    from fontTools.ttLib import TTFont

    # 入れる字はどちらの書体も同じ。明朝に無い記号はゴシックの字で補う
    have = set(TTFont(str(ttf)).getBestCmap())
    extra = {c for a, b in EXTRA for c in range(a, b + 1) if c in have}
    codes = sorted(jis_codes() & have | extra)  # 字体に無い字は入れない（アプリが has_glyph で気付ける）
    blanks = sorted(set(BLANKS) - set(codes))
    for family, bold, specs, sizes in (
        ("noto", "", [str(ttf)], SIZES),
        ("serif", "", [str(serif), str(ttf)], NOVEL_SIZES),
        ("noto", "b", [str(ttf_b)], NOVEL_SIZES),
        ("serif", "b", [str(serif_b), str(ttf_b)], NOVEL_SIZES),
    ):
        for size in sizes:
            for vertical in (False, True):
                data = add_blanks(conv.make_vlw(codes, specs, size, vertical), size, blanks)
                name = f"{family}-{size}{bold}{'v' if vertical else ''}.vlw"
                (args.out / name).write_bytes(data)
                print(f"{name}: {len(codes) + len(blanks)} 字 {len(data) // 1024} KB", flush=True)
    (args.out / "OFL.txt").write_bytes(shared.fetch(shared.LICENSE).read_bytes())


if __name__ == "__main__":
    main()
