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
#
# 分けた本（連載中の小説など。変換するときに「分ける」を選んだもの）
#   本.m5b（目次）と、本.m5b1・本.m5b2 …（中身）に分かれている。ファイル一覧には .m5b だけが出る。
#   話が増えても前のファイルは同じままなので、端末へ送り直すのは目次と後ろのファイルだけで済む。
#   目次: "M5BOOK" 00 05（中身の本文が圧縮してあるもの。00 03 は圧縮していない前の版）、見出しの長さ、
#         見出し（JSON）。中身は無い
#     {"title", "rtl", "source", "writing", "ruby"（上と同じ）,
#      "fonts": [{"name", "size", "base"?, "ruby"?}, …]  フォントの並び（中身のファイルにも同じ並びで入っている）
#      "parts": [[章の数, 画像の数, ファイルの大きさ, SHA-256], …]}  中身のファイル（1 つ目が 本.m5b1）
#   中身: "M5BOOK" 00 04、見出しの長さ、見出し（JSON）、中身
#     {"z": 1（章の本文を 1 章ずつ生の deflate（窓 32 KB）で圧縮してある。無ければ圧縮していない）,
#      "sections": [[位置, 長さ], …], "images": [[位置, 長さ, 幅, 高さ], …],
#      "fonts": [[位置, 長さ], …]}   このファイルの章で使う字のうち、前のファイルに無い字だけのフォント
#                                     （目次の "fonts" の並び。読むときは、すべてのファイルの字を合わせて使う）
#     本文の中の画像番号は、このファイルの中での番号
#   目次 00 07 の本は、フォントを 本.m5bf に 1 つにまとめてある（中身のファイルにはフォントが無い）。
#     目次の "fontfile": [大きさ, SHA-256]。本.m5bf: "M5BOOK" 00 06、見出しの長さ、
#     見出し {"z": 1（フォントごとに生の deflate で圧縮）, "fonts": [{"name", "size", …, "off", "len", "raw"}, …]}、中身
#     "raw" は戻した後の大きさ（戻したものが合っているかを確かめる）。戻したものは FONT_CACHE に残し、
#     フォントとしてはいつも（初めても）そこから 1 回で読む（.m5bf の SHA-256 が変われば戻し直す）
#   読むときは、目次の章の通し番号で中身のファイルを渡り歩く。前の版（目次 00 03・00 05）の本は、
#   フォントが中身のファイルに分かれているので、すべての中身のファイルの字を合わせたものを microSD に
#   残しておき（FONT_CACHE）、次からはそれを読む。中身のファイルが増えたり変わったりしたら、その字だけを足す。
#   まだ届いていない・大きさの合わない中身のファイルの章は、そのことを書いたページにする。

import json
import os
import struct

MAGIC = b"M5BOOK\x00\x01"
MAGIC2 = b"M5BOOK\x00\x02"  # 共通フォントを使う本
MAGIC_INDEX = b"M5BOOK\x00\x03"  # 分けた本の目次（中身の本文を圧縮していない、前の版）
MAGIC_INDEX_Z = b"M5BOOK\x00\x05"  # 分けた本の目次（中身の本文を圧縮してある）
MAGIC_INDEX_F = b"M5BOOK\x00\x07"  # 分けた本の目次（フォントを .m5bf にまとめてある）
MAGIC_FONTS = b"M5BOOK\x00\x06"  # 分けた本のフォント（.m5bf）
MAGIC_PART = b"M5BOOK\x00\x04"  # 分けた本の中身

FONT_CACHE = "/sd/fonts/cache"
MISSING = "（ここから先は、まだ受け取っていません。受け取り箱で受け取ってください）\x0c"


def _head(f):
    """合言葉と見出しを読む: (合言葉, 見出し, 中身の始まり)"""
    head = f.read(12)
    if len(head) < 12 or head[:6] != b"M5BOOK":
        raise ValueError("変換した本（.m5b）ではないか、版が違います")
    (n,) = struct.unpack("<I", head[8:12])
    return head[:8], json.loads(f.read(n).decode()), 12 + n


def open_book(path):
    f = open(path, "rb")
    try:
        magic, meta, base = _head(f)
        if magic in (MAGIC_INDEX, MAGIC_INDEX_Z, MAGIC_INDEX_F):
            f.close()
            return SplitBook(path, meta)
        if magic == MAGIC_PART:
            raise ValueError("分けた本の中身です（同じ名前の .m5b を開いてください）")
        if magic not in (MAGIC, MAGIC2):
            raise ValueError("変換した本（.m5b）ではないか、版が違います")
        return M5Book(path, f, meta, base)
    except Exception:
        f.close()
        raise


class M5Book:
    kind = "m5b"

    def __init__(self, path, f, meta, base):
        self.path = path
        self.f = f
        self.base = base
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


class Part:
    """分けた本の中身の 1 つ"""

    def __init__(self, path):
        self.f = open(path, "rb")
        try:
            magic, meta, self.base = _head(self.f)
            if magic != MAGIC_PART:
                raise ValueError("分けた本の中身ではありません")
        except Exception:
            self.f.close()
            raise
        self.sections = meta.get("sections") or []
        self.images = meta.get("images") or []
        self.fonts = meta.get("fonts") or []
        self.z = bool(meta.get("z"))  # 章の本文が圧縮してあるか

    def _read(self, off, length):
        self.f.seek(self.base + off)
        return self.f.read(length)

    def section(self, i):
        e = self.sections[i]
        data = self._read(e[0], e[1])
        if self.z:
            import zipr

            data = zipr.inflate(data, True)
        return data

    def image(self, i):
        e = self.images[i]
        return self._read(e[0], e[1])

    def font(self, i):
        e = self.fonts[i]
        return self._read(e[0], e[1])

    def close(self):
        self.f.close()


def _hex(b):
    import binascii

    return binascii.hexlify(b).decode()


class SplitBook:
    """分けた本（目次の .m5b と、中身の .m5b1, .m5b2, …）。M5Book と同じように使える。"""

    kind = "m5b"

    def __init__(self, path, meta):
        self.path = path
        self.title = meta.get("title") or None
        self.rtl = bool(meta.get("rtl"))
        self.source = meta.get("source") or ""
        self.fonts = meta.get("fonts") or []
        self.writing = meta.get("writing") or "horizontal"
        self.ruby = bool(meta.get("ruby"))
        self.parts = meta.get("parts") or []
        self.fontfile = meta.get("fontfile")  # [大きさ, SHA-256]。あればフォントは .m5bf から読む
        self.paged = self.source == "pdf"
        # 章・画像の通し番号の、中身のファイルごとの始まり
        self.starts = []
        self.img_starts = []
        n = m = 0
        for p in self.parts:
            self.starts.append(n)
            self.img_starts.append(m)
            n += p[0]
            m += p[1]
        self.count = n
        if not self.count:
            raise ValueError("本文がありません")
        self._cur = None  # (番号, Part)
        self._ok = {}  # 中身のファイルが届いているか（番号 → bool）

    def part_path(self, k):
        return self.path + str(k + 1)

    def has_part(self, k):
        """中身のファイルが届いていて、大きさが目次と合っているか"""
        ok = self._ok.get(k)
        if ok is None:
            try:
                ok = os.stat(self.part_path(k))[6] == self.parts[k][2]
            except OSError:
                ok = False
            self._ok[k] = ok
        return ok

    def _part(self, k):
        if self._cur is not None and self._cur[0] == k:
            return self._cur[1]
        if not self.has_part(k):
            return None
        p = Part(self.part_path(k))
        if self._cur is not None:
            self._cur[1].close()
        self._cur = (k, p)
        return p

    @staticmethod
    def _find(starts, i):
        lo, hi = 0, len(starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if starts[mid] <= i:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def section(self, i):
        k = self._find(self.starts, i)
        p = self._part(k)
        if p is None:
            return MISSING.encode()
        data = p.section(i - self.starts[k])
        base = self.img_starts[k]
        if base and b"\x01" in data:
            # 画像の番号を、ファイルの中の番号から通し番号にする
            out = []
            j = 0
            while True:
                a = data.find(b"\x01", j)
                b = data.find(b"\x02", a + 1) if a >= 0 else -1
                if b < 0:
                    out.append(data[j:])
                    break
                try:
                    ref = str(int(data[a + 1 : b]) + base).encode()
                except ValueError:
                    ref = data[a + 1 : b]
                out.append(data[j : a + 1])
                out.append(ref)
                j = b
            data = b"".join(out)
        return data

    def image(self, ref):
        g = int(ref)
        k = 0
        while k + 1 < len(self.parts) and not (self.img_starts[k] <= g < self.img_starts[k] + self.parts[k][1]):
            k += 1
        p = self._part(k)
        if p is None:
            raise OSError("この画像のファイルが、まだ届いていません")
        return p.image(g - self.img_starts[k])

    def _cache_path(self, i):
        import hashlib

        e = self.fonts[i]
        key = "%s|%s|%s|%s|%s" % (self.path, e.get("name"), e.get("size"), "r" if e.get("ruby") else "", self.writing)
        return FONT_CACHE + "/" + _hex(hashlib.sha256(key.encode()).digest())[:20] + ".bin"

    def font_data(self, i):
        if self.fontfile:
            return self._fontfile_data(i)
        return self._union_data(i)

    def _fontfile_data(self, i):
        """i 番目のフォントを .m5bf から読む（圧縮してあれば戻す）。"""
        path = self.path + "f"
        try:
            size = os.stat(path)[6]
        except OSError:
            raise OSError("この本のフォント（.m5bf）が、まだ届いていません")
        if size != self.fontfile[0]:
            raise OSError("この本のフォント（.m5bf）が、目次と合いません（受け取り箱で受け取ってください）")
        with open(path, "rb") as f:
            magic, meta, base = _head(f)
            if magic != MAGIC_FONTS:
                raise ValueError("この本のフォント（.m5bf）が壊れています")
            e = meta["fonts"][i]
            f.seek(base + e["off"])
            if meta.get("z"):
                # 戻したものは microSD に残し、フォントとしてはいつも（初めても）そこから読む。
                # 戻すときは 32 KB ずつ書くだけなので、大きなメモリを取るのは、残したものを
                # 長さを決めて 1 回で読むときだけ（分けていない本と同じ）
                import fonts

                key = ("%s|%d" % (self.fontfile[1], i)).encode()
                cpath = self._raw_cache_path(i)
                data = fonts._load_merged(cpath, key)
                if data is not None:
                    return data
                self._inflate_cache(f, cpath, key, e.get("raw"))
                f.close()
                import gc

                gc.collect()
                data = fonts._load_merged(cpath, key)
                if data is None:
                    raise OSError("この本のフォントを microSD に書けませんでした")
                return data
            return f.read(e["len"])

    @staticmethod
    def _inflate_cache(f, cpath, key, raw):
        """.m5bf の f の今の位置から、生の deflate を戻して cpath に書く（fonts._load_merged() の形）。"""
        import struct as _st

        import fonts
        import zipr

        for d in (fonts.FONTS_DIR, FONT_CACHE):
            try:
                os.mkdir(d)
            except OSError:
                pass
        tmp = cpath + ".tmp"
        with open(tmp, "wb") as out:
            out.write(b"M5MF" + _st.pack("<I", len(key)))
            out.write(key)
            n = zipr.inflate_to(f, out)
        if raw and n != raw:
            os.remove(tmp)
            raise ValueError("この本のフォント（.m5bf）が壊れています")
        try:
            os.remove(cpath)
        except OSError:
            pass
        os.rename(tmp, cpath)

    def _raw_cache_path(self, i):
        """.m5bf から戻したフォントを残しておく所（本とフォントごとに 1 つ。.m5bf が変われば上書きする）"""
        import hashlib

        e = self.fonts[i]
        key = "%s|%s|%s|%s|%s" % (self.path, e.get("name"), e.get("size"), "r" if e.get("ruby") else "", self.writing)
        return FONT_CACHE + "/r" + _hex(hashlib.sha256(key.encode()).digest())[:20] + ".vlw"

    def _union_data(self, i):
        """i 番目のフォント（すべての中身のファイルの字を合わせた VLW）。前の版の分けた本用。

        合わせたものは FONT_CACHE に、どの中身のファイル（SHA-256）を合わせたかと一緒に残しておく。
        新しく届いたファイルがあれば、その字だけを足して書き直す（古い版の字は残るが、余るだけで害は無い）。
        """
        import gc

        import fonts

        have = [k for k in range(len(self.parts)) if self.has_part(k)]
        if not have:
            raise OSError("本の中身のファイルが、まだ届いていません")
        shas = [self.parts[k][3] for k in have]
        path = self._cache_path(i)
        done = set()
        data = None
        try:
            with open(path, "rb") as f:
                head = f.read(8)
                if head[:4] == b"M5BC":
                    (n,) = struct.unpack("<I", head[4:8])
                    done = set(json.loads(f.read(n).decode()).get("parts") or [])
                    data = f.read()
        except (OSError, ValueError):
            done = set()
            data = None
        if data is None:
            done = set()
        new = [k for k in have if self.parts[k][3] not in done]
        if not new:
            return data
        for k in new:
            gc.collect()
            p = self._part(k)
            own = p.font(i)
            data = own if data is None else fonts.union(data, own)
            own = None
        # 残しておく（書けなくても、合わせたものは使える）
        try:
            try:
                os.mkdir("/sd/fonts")
            except OSError:
                pass
            try:
                os.mkdir(FONT_CACHE)
            except OSError:
                pass
            head = json.dumps({"parts": shas}).encode()
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(b"M5BC" + struct.pack("<I", len(head)))
                f.write(head)
                f.write(data)
            try:
                os.remove(path)
            except OSError:
                pass
            os.rename(tmp, path)
        except OSError as e:
            print("m5book: font cache", e)
        return data

    def close(self):
        if self._cur is not None:
            self._cur[1].close()
            self._cur = None
