# リーダー: 変換ページ（Pages の convert.html）で作った本（.m5b）
#
# 端末で解析しなくて済むよう、ブラウザで本文・画像・フォントに分けておいた形式。
#
#   "M5BOOK" 00 01                 合言葉と版（8 バイト）。共通フォントを使う本は 00 02
#   見出しの長さ（4 バイト、リトルエンディアン）
#   見出し（UTF-8 の JSON）
#     {"title": 題名, "rtl": 右開きか, "source": 元の種類（"txt" / "epub" / "pdf"）,
#      "sections": [[位置, 長さ], …],          章ごとの本文（UTF-8。\x01 画像番号 \x02 は画像、\x0c は改ページ）
#      "images": [[位置, 長さ, 幅, 高さ], …],   画像（JPEG）
#      "writing": "horizontal" / "vertical"（縦書きか。変換するときに決める）,
#      "fonts": [{"name": 名前, "size": 大きさ, "off": 位置, "len": 長さ}, …]}
#                                              本で使う字だけを入れた VLW フォント。縦書きの本は、
#                                              縦書き用（漢字などを左に 90 度回した字形）。
#                                              "ruby": true のものは、ふりがな用（本文の半分の
#                                              大きさで、ふりがなに使う字だけ。本文には使わない）
#                                              "base": ファイル名 のものは、共通フォント（Noto の JIS 第1水準の
#                                              字を入れた VLW。配信元の fonts/ にあり、アプリ同期が
#                                              microSD の /fonts に取ってくる）に無い字だけ。
#                                              読むときに共通フォントと合わせる（fonts.py）
#      "ruby": true / false（本文にふりがながあるか）
#   本文の中の \x03 親文字 \x04 ふりがな \x05 はふりがな（ルビ）
#   中身（位置は見出しの後ろからのバイト数）

import json
import struct

MAGIC = b"M5BOOK\x00\x01"
MAGIC2 = b"M5BOOK\x00\x02"  # 共通フォントを使う本


class M5Book:
    kind = "m5b"

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        head = self.f.read(12)
        if head[:8] not in (MAGIC, MAGIC2):
            raise ValueError("変換した本（.m5b）ではないか、版が違います")
        (n,) = struct.unpack("<I", head[8:12])
        meta = json.loads(self.f.read(n).decode())
        self.base = 12 + n
        self.title = meta.get("title") or None
        self.rtl = bool(meta.get("rtl"))
        self.source = meta.get("source") or ""
        self.sections = meta.get("sections") or []
        self.images = meta.get("images") or []
        self.fonts = meta.get("fonts") or []
        self.writing = meta.get("writing") or "horizontal"
        self.ruby = bool(meta.get("ruby"))
        self.count = len(self.sections)
        if not self.count:
            raise ValueError("本文がありません")
        # PDF から作った本は、1 章が元の 1 ページ
        self.paged = self.source == "pdf"

    def _read(self, off, length):
        self.f.seek(self.base + off)
        return self.f.read(length)

    def section(self, i):
        off, length = self.sections[i][0], self.sections[i][1]
        return self._read(off, length)

    def image(self, ref):
        e = self.images[int(ref)]
        return self._read(e[0], e[1])

    def font_data(self, i):
        e = self.fonts[i]
        return self._read(e["off"], e["len"])

    def close(self):
        self.f.close()
