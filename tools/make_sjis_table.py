#!/usr/bin/env python3
"""リーダーアプリが Shift_JIS（CP932）のテキストを読むための変換表を作る。

  python3 tools/make_sjis_table.py   → apps/reader/sjis.bin

2 バイト文字の 1 バイト目 0x81-0x9F / 0xE0-0xFC（60 通り）× 2 バイト目 0x40-0xFC（189 通り）の
順に、Unicode の符号位置を 2 バイト（ビッグエンディアン）で並べる。対応する字が無ければ 0。
"""
from pathlib import Path

LEADS = list(range(0x81, 0xA0)) + list(range(0xE0, 0xFD))
out = bytearray()
for lead in LEADS:
    for trail in range(0x40, 0xFD):
        try:
            ch = bytes([lead, trail]).decode("cp932")
            cp = ord(ch) if len(ch) == 1 and ord(ch) < 0x10000 else 0
        except UnicodeDecodeError:
            cp = 0
        out += cp.to_bytes(2, "big")
path = Path(__file__).resolve().parent.parent / "apps/reader/sjis.bin"
path.write_bytes(out)
print(path, len(out))
