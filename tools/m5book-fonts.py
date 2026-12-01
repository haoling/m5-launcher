#!/usr/bin/env python3
"""分けた本（novel.m5b と novel.m5b1, novel.m5b2, …）の、すべての中身のファイルのフォントを合わせて、
1 つの .m5bf ファイル（novel.m5bf）にする。試し用。Python 3.8 以上の標準ライブラリだけで動く。

  python3 m5book-fonts.py novel.m5b            # novel.m5bf ができる
  python3 m5book-fonts.py novel.m5b -o out.m5bf

中身のファイルのフォントは、共通フォントに無い字（と、ふりがな用の字）だけで、
後ろのファイルには前のファイルに無い字だけが入っている。それをフォントごとに字コードの順に合わせる
（端末の fonts.union() と同じ。同じ字があれば前のファイルの方を使う）。
分けていない .m5b なら、入っているフォントをそのまま並べる。

.m5bf の形:
  "M5BOOK" 00 06                合言葉と版（8 バイト）
  見出しの長さ（4 バイト、リトルエンディアン）
  見出し（UTF-8 の JSON）
    {"fonts": [{"name", "size", "base"?, "ruby"?, "off", "len"}, …],   目次の "fonts" と同じ並び
     "parts": [SHA-256, …]}                                            合わせた中身のファイル
  中身（VLW。位置は見出しの後ろからのバイト数）
"""

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

MAGIC_FONTS = b"M5BOOK\x00\x06"
INDEX = (b"M5BOOK\x00\x03", b"M5BOOK\x00\x05")
PART = b"M5BOOK\x00\x04"
SINGLE = (b"M5BOOK\x00\x01", b"M5BOOK\x00\x02")


def read_head(data):
    if data[:6] != b"M5BOOK":
        raise ValueError("変換した本（.m5b）ではありません")
    (n,) = struct.unpack("<I", data[8:12])
    return data[:8], json.loads(data[12 : 12 + n].decode("utf-8")), 12 + n


def glyphs(vlw):
    """VLW を (頭 24 バイト, [(字コード, 28 バイト, 字の絵)]) にする"""
    (n,) = struct.unpack_from(">i", vlw, 0)
    p = 24 + n * 28
    out = []
    for i in range(n):
        o = 24 + i * 28
        code, h, w = struct.unpack_from(">3i", vlw, o)
        out.append((code, vlw[o : o + 28], vlw[p : p + h * w]))
        p += h * w
    return vlw[:24], out


def union(a, b):
    """2 つの VLW の字を合わせる。頭は a のもの。同じ字は a の方を使う"""
    head, ga = glyphs(a)
    _, gb = glyphs(b)
    have = {g[0] for g in ga}
    gs = sorted(ga + [g for g in gb if g[0] not in have], key=lambda g: g[0])
    out = bytearray(head)
    struct.pack_into(">i", out, 0, len(gs))
    for g in gs:
        out += g[1]
    for g in gs:
        out += g[2]
    return bytes(out)


def build(path):
    data = path.read_bytes()
    magic, meta, base = read_head(data)
    if magic in SINGLE:
        fonts = [(dict((k, v) for k, v in e.items() if k not in ("off", "len")), data[base + e["off"] : base + e["off"] + e["len"]]) for e in meta.get("fonts") or []]
        return fonts, []
    if magic not in INDEX:
        raise ValueError("分けた本の目次（.m5b）を指定してください")
    entries = meta.get("fonts") or []
    merged = [None] * len(entries)
    shas = []
    for k, info in enumerate(meta.get("parts") or []):
        pp = Path(str(path) + str(k + 1))
        if not pp.exists():
            raise ValueError(f"中身のファイルがありません: {pp}")
        pd = pp.read_bytes()
        sha = hashlib.sha256(pd).hexdigest()
        if len(info) >= 4 and info[3] != sha:
            print(f"注意: {pp.name} が目次と合いません（変換し直した途中かもしれません）", file=sys.stderr)
        pm, pmeta, pbase = read_head(pd)
        if pm != PART:
            raise ValueError(f"分けた本の中身ではありません: {pp}")
        for i, (off, ln) in enumerate(pmeta.get("fonts") or []):
            v = pd[pbase + off : pbase + off + ln]
            merged[i] = v if merged[i] is None else union(merged[i], v)
        shas.append(sha)
    return list(zip(entries, merged)), shas


def main():
    ap = argparse.ArgumentParser(description="分けた本のフォントを 1 つの .m5bf にまとめる")
    ap.add_argument("book", type=Path, help="目次の .m5b")
    ap.add_argument("-o", "--out", type=Path, help="出力（既定は 本.m5bf）")
    a = ap.parse_args()
    try:
        fonts, shas = build(a.book)
    except (OSError, ValueError) as e:
        sys.exit(f"エラー: {e}")
    parts = []
    meta = {"fonts": [], "parts": shas}
    off = 0
    for e, v in fonts:
        v = v or b""
        meta["fonts"].append(dict(e, off=off, len=len(v)))
        parts.append(v)
        off += len(v)
        n = struct.unpack_from(">i", v, 0)[0] if len(v) >= 4 else 0
        print(f"{e.get('name')} {e.get('size')}{'（ふりがな）' if e.get('ruby') else ''}: {n} 字 {len(v) // 1024} KB" + (f"（ほかは共通フォント {e['base']}）" if e.get("base") else ""))
    head = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    out = a.out or a.book.with_suffix(".m5bf")
    out.write_bytes(MAGIC_FONTS + struct.pack("<I", len(head)) + head + b"".join(parts))
    print(f"できました: {out}（{out.stat().st_size // 1024} KB）")


if __name__ == "__main__":
    main()
