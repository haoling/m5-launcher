#!/usr/bin/env python3
"""リーダーの共通フォント（.m5b の JIS 第1水準の字）を作る。リポジトリのルートで実行する。

  python3 tools/make_shared_fonts.py [--out build/shared-fonts]

- 書体は Noto Serif JP（明朝）と Noto Sans JP（ゴシック）。どちらも SIL Open Font License 1.1。
  Google Fonts のリポジトリの決まったコミット（COMMIT）から取ってきて、太さ 400 の 1 枚のフォントにする
  （元は太さを変えられるフォントで、そのままだと細い字になるため）。取ってきたものと太さを決めたものは
  build/fonts-cache/ に置き、次からはそれを使う。
- 共通フォントに入れる字は、m5book-convert.py の jis1_codes()（ASCII と JIS X 0208 の 1〜47 区）。
  字の描き方も m5book-convert.py の make_vlw() を使う（変換で本に入れる字と同じ描き方にするため）。
- 大きさは SIZES、横書き用と縦書き用の両方。

出力（--out。tools/build_site.py --fonts-dir でサイトの fonts/ に入れる）:
  jis1-<mincho|gothic>-<大きさ><h|v>.vlw   共通フォント（端末がアプリ同期で /sd/fonts に取ってくる）
  NotoSerifJP.ttf / NotoSansJP.ttf          太さ 400 にしたフォント（コマンド版の変換が使う）
  NotoSerifJP.woff2 / NotoSansJP.woff2      同じものの WOFF2（変換ページが使う）
  OFL.txt                                   ライセンス
  index.json                                一覧（字・書体・共通フォントとそのハッシュ）

作り直しても、同じ版の Pillow なら同じものができる（端末は、ハッシュが変わったものだけ取り直す）。
ファイル名は中身が変わっても同じなので、字の形が大きく変わるような変更をするときは、名前の決め方を変える。
"""

import argparse
import hashlib
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "build/fonts-cache"
COMMIT = "3be84ecb1cb6f259e6766badc72d86fcb28f5232"  # google/fonts
BASE = f"https://raw.githubusercontent.com/google/fonts/{COMMIT}/ofl/"
WEIGHT = 400
SIZES = (12, 16, 20, 24, 28, 32)  # 変換ページで選べる大きさ
# (id, 表示名, 元のフォント, 出すファイルの名前（拡張子なし）)
FAMILIES = (
    ("mincho", "明朝", "notoserifjp/NotoSerifJP[wght].ttf", "NotoSerifJP"),
    ("gothic", "ゴシック", "notosansjp/NotoSansJP[wght].ttf", "NotoSansJP"),
)
LICENSE = "notosansjp/OFL.txt"


def convert_module():
    spec = importlib.util.spec_from_file_location("m5book_convert", ROOT / "tools/m5book-convert.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
    path = CACHE / f"{COMMIT[:12]}-{rel.replace('/', '__')}"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        url = BASE + rel.replace("[", "%5B").replace("]", "%5D")
        print("download:", url, flush=True)
        data = download(url)
        tmp = path.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(path)
    return path


def static_font(rel, name, weight=WEIGHT):
    """太さ weight の 1 枚のフォント（TTF と WOFF2）にする。(ttf のパス, woff2 のパス)"""
    ttf = CACHE / f"{COMMIT[:12]}-{name}-{weight}.ttf"
    woff2 = ttf.with_suffix(".woff2")
    if not (ttf.exists() and woff2.exists()):
        from fontTools.ttLib import TTFont
        from fontTools.varLib import instancer

        print(f"instance: {name} wght={weight}", flush=True)
        font = instancer.instantiateVariableFont(TTFont(fetch(rel)), {"wght": weight})
        font.save(ttf)
        font.flavor = "woff2"
        font.save(woff2)
    return ttf, woff2


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def main():
    ap = argparse.ArgumentParser(description="リーダーの共通フォントを作る")
    ap.add_argument("--out", type=Path, default=ROOT / "build/shared-fonts")
    args = ap.parse_args()
    out = args.out
    out.mkdir(parents=True, exist_ok=True)

    conv = convert_module()
    codes = sorted(conv.jis1_codes())
    families = []
    fonts = []
    for fid, label, rel, name in FAMILIES:
        ttf, woff2 = static_font(rel, name)
        ttf_data = ttf.read_bytes()
        (out / f"{name}.ttf").write_bytes(ttf_data)
        (out / f"{name}.woff2").write_bytes(woff2.read_bytes())
        families.append({
            "id": fid,
            "name": label,
            "ttf": f"{name}.ttf",
            "ttf_sha256": sha256(ttf_data),
            "woff2": f"{name}.woff2",
        })
        for size in SIZES:
            for vertical in (False, True):
                data = conv.make_vlw(codes, [str(ttf)], size, vertical)
                file = f"jis1-{fid}-{size}{'v' if vertical else 'h'}.vlw"
                (out / file).write_bytes(data)
                fonts.append({
                    "file": file,
                    "family": fid,
                    "size": size,
                    "writing": "vertical" if vertical else "horizontal",
                    "bytes": len(data),
                    "sha256": sha256(data),
                })
                print(f"{file}: {len(data) // 1024} KB", flush=True)
    (out / "OFL.txt").write_bytes(fetch(LICENSE).read_bytes())
    index = {
        "format": 1,
        "source": f"google/fonts@{COMMIT}",
        "weight": WEIGHT,
        "chars": "".join(chr(c) for c in codes),
        "families": families,
        "fonts": fonts,
    }
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    total = sum(f["bytes"] for f in fonts)
    print(f"{len(fonts)} fonts, {total / 1024 / 1024:.1f} MB, {len(codes)} chars")


if __name__ == "__main__":
    sys.exit(main())
