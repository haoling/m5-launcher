# リーダー: ZIP（EPUB の入れ物）を読む・deflate を戻す
#
# 中央ディレクトリだけを先に読み、中のファイルは必要になったときに 1 つずつ取り出す。
# ZIP64 と暗号化には対応しない。

import io
import struct

try:
    import deflate as _deflate

    def inflate(data, raw=False):
        """deflate を戻す。raw=True なら生の deflate、False なら zlib 形式。"""
        # 生の deflate は窓の大きさが分からないので、いちばん大きい 32 KB にしておく
        if raw:
            return _deflate.DeflateIO(io.BytesIO(data), _deflate.RAW, 15).read()
        return _deflate.DeflateIO(io.BytesIO(data), _deflate.AUTO).read()

    def inflate_into(stream, out):
        """生の deflate を stream（ファイルなど）から直に戻し、out（大きさを決めて取ったメモリ）を埋める。
        圧縮したものをまるごとメモリに読まず、戻すバッファも広げ直さない。埋まらなければ ValueError。"""
        d = _deflate.DeflateIO(stream, _deflate.RAW, 15)
        mv = memoryview(out)
        p = 0
        n = len(out)
        while p < n:
            k = d.readinto(mv[p:])
            if not k:
                raise ValueError("圧縮したデータが途中で切れています")
            p += k
        return out

except ImportError:  # CPython（テスト用）
    import zlib

    def inflate_into(stream, out):
        d = zlib.decompressobj(-15)
        p = 0
        while p < len(out):
            chunk = stream.read(32768)
            if not chunk:
                raise ValueError("圧縮したデータが途中で切れています")
            b = d.decompress(chunk, len(out) - p)
            out[p : p + len(b)] = b
            p += len(b)
        return out

    def inflate(data, raw=False):
        if raw:
            return zlib.decompress(data, -15)
        try:
            return zlib.decompress(data)
        except zlib.error:
            d = zlib.decompressobj()  # 途中で壊れていても、戻せたところまで返す
            return d.decompress(data)


class ZipFile:
    def __init__(self, path):
        self.f = open(path, "rb")
        f = self.f
        f.seek(0, 2)
        size = f.tell()
        tail = min(size, 65557)
        f.seek(size - tail)
        buf = f.read(tail)
        p = buf.rfind(b"PK\x05\x06")
        if p < 0:
            raise ValueError("ZIP ではありません")
        count, cd_size, cd_off = struct.unpack("<HII", buf[p + 10 : p + 20])
        f.seek(cd_off)
        cd = f.read(cd_size)
        self.entries = {}
        q = 0
        for _ in range(count):
            if cd[q : q + 4] != b"PK\x01\x02":
                break
            flags, method = struct.unpack("<HH", cd[q + 8 : q + 12])
            csize, usize, nlen, xlen, clen = struct.unpack("<IIHHH", cd[q + 20 : q + 34])
            (local,) = struct.unpack("<I", cd[q + 42 : q + 46])
            raw = cd[q + 46 : q + 46 + nlen]
            try:
                name = raw.decode()
            except UnicodeError:
                name = "".join(chr(c) for c in raw)
            self.entries[name] = (method, csize, usize, local)
            q += 46 + nlen + xlen + clen
        buf = cd = None

    def names(self):
        return list(self.entries.keys())

    def has(self, name):
        return name in self.entries

    def read(self, name):
        method, csize, usize, local = self.entries[name]
        f = self.f
        f.seek(local)
        head = f.read(30)
        nlen, xlen = struct.unpack("<HH", head[26:30])
        f.seek(local + 30 + nlen + xlen)
        data = f.read(csize)
        if method == 0:
            return data
        if method == 8:
            return inflate(data, True)
        raise ValueError("対応していない圧縮方式です: %d" % method)

    def close(self):
        self.f.close()
