# リーダー: PDF
#
# 端末で PDF をそのまま描くことはできないので、ページごとに次のどちらかにする。
#   - ページの大半を占める画像（スキャンした本・マンガなど）があれば、その画像を出す
#     （JPEG と、白黒・グレーの非圧縮 / Flate 圧縮の画像に対応）
#   - そうでなければ、ページの文字を取り出して、画面の幅で流し直して出す
# 文字は ToUnicode（字の対応表）か、Shift_JIS / UCS-2 の CMap があれば読める。
#
# ファイル全体は読み込まず、相互参照表（xref）を使って必要なオブジェクトだけを読む。
# 相互参照表が壊れていれば、ファイルを頭から探して作り直す。

import struct

import markup
import textenc
import zipr

_WS = (0x20, 0x0A, 0x0D, 0x09, 0x0C, 0x00)
_DELIM = (0x28, 0x29, 0x3C, 0x3E, 0x5B, 0x5D, 0x7B, 0x7D, 0x2F, 0x25)  # ()<>[]{}/%
_STOP = _WS + _DELIM


class Ref:
    __slots__ = ("num",)

    def __init__(self, num):
        self.num = num

    def __eq__(self, other):
        return isinstance(other, Ref) and other.num == self.num

    def __hash__(self):
        return self.num


class Op:
    """コンテンツストリームの演算子。"""

    __slots__ = ("name",)

    def __init__(self, name):
        self.name = name


class Stream:
    __slots__ = ("d", "offset", "data")

    def __init__(self, d, offset=None, data=None):
        self.d = d
        self.offset = offset  # ファイル上の位置（中身はまだ読んでいない）
        self.data = data  # オブジェクトストリームの中など、中身がもうあるとき


class PdfError(Exception):
    pass


# ---------------------------------------------------------------- 字句・構文


class Parser:
    """bytes の上を読み進める。名前は str、文字列は bytes、参照は Ref になる。"""

    def __init__(self, buf, pos=0):
        self.buf = buf
        self.pos = pos
        self.n = len(buf)

    def skip_ws(self):
        buf = self.buf
        n = self.n
        i = self.pos
        while i < n:
            c = buf[i]
            if c in _WS:
                i += 1
            elif c == 0x25:  # % コメント
                while i < n and buf[i] not in (0x0A, 0x0D):
                    i += 1
            else:
                break
        self.pos = i

    def token(self):
        """次の字句（数・名前・記号・キーワード）。終わりなら None。"""
        self.skip_ws()
        buf = self.buf
        i = self.pos
        if i >= self.n:
            return None
        c = buf[i]
        if c == 0x2F:  # /名前
            j = i + 1
            while j < self.n and buf[j] not in _STOP:
                j += 1
            self.pos = j
            name = buf[i + 1 : j]
            if b"#" in name:
                name = _name_unescape(name)
            return ("name", name.decode() if _ascii(name) else name)
        if c == 0x28:  # (文字列)
            return ("str", self._literal())
        if c == 0x3C:
            if i + 1 < self.n and buf[i + 1] == 0x3C:
                self.pos = i + 2
                return ("<<", None)
            return ("str", self._hex())
        if c == 0x3E and i + 1 < self.n and buf[i + 1] == 0x3E:
            self.pos = i + 2
            return (">>", None)
        if c in (0x5B, 0x5D, 0x7B, 0x7D):
            self.pos = i + 1
            return (chr(c), None)
        j = i
        while j < self.n and buf[j] not in _STOP:
            j += 1
        if j == i:  # 余分な ) や > など
            self.pos = i + 1
            return ("kw", buf[i : i + 1])
        self.pos = j
        word = buf[i:j]
        c = word[0]
        if (0x30 <= c <= 0x39) or c in (0x2B, 0x2D, 0x2E):  # 数
            try:
                if b"." in word:
                    return ("num", float(word.decode()))
                return ("num", int(word))
            except ValueError:
                return ("num", 0)
        return ("kw", word)

    def _literal(self):
        buf = self.buf
        i = self.pos + 1
        depth = 1
        out = bytearray()
        n = self.n
        while i < n:
            c = buf[i]
            if c == 0x5C:  # \
                i += 1
                if i >= n:
                    break
                c = buf[i]
                if c == 0x6E:
                    out.append(10)
                elif c == 0x72:
                    out.append(13)
                elif c == 0x74:
                    out.append(9)
                elif c == 0x62:
                    out.append(8)
                elif c == 0x66:
                    out.append(12)
                elif 0x30 <= c <= 0x37:
                    v = c - 0x30
                    k = 1
                    while k < 3 and i + 1 < n and 0x30 <= buf[i + 1] <= 0x37:
                        i += 1
                        v = v * 8 + buf[i] - 0x30
                        k += 1
                    out.append(v & 0xFF)
                elif c == 0x0D:
                    if i + 1 < n and buf[i + 1] == 0x0A:
                        i += 1
                elif c == 0x0A:
                    pass
                else:
                    out.append(c)
                i += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            out.append(c)
            i += 1
        self.pos = i
        return bytes(out)

    def _hex(self):
        buf = self.buf
        e = buf.find(b">", self.pos)
        if e < 0:
            e = self.n
        h = bytearray()
        for c in buf[self.pos + 1 : e]:
            if c not in _WS:
                h.append(c)
        if len(h) % 2:
            h.append(0x30)
        self.pos = e + 1
        out = bytearray()
        for k in range(0, len(h), 2):
            try:
                out.append(int(h[k : k + 2], 16))
            except ValueError:
                out.append(0)
        return bytes(out)

    def obj(self, tok=None):
        """オブジェクトを 1 つ読む。"""
        if tok is None:
            tok = self.token()
        if tok is None:
            raise PdfError("eof")
        t, v = tok
        if t == "num":
            # 「1 0 R」なら参照
            if isinstance(v, int) and v >= 0:
                save = self.pos
                t2 = self.token()
                if t2 and t2[0] == "num" and isinstance(t2[1], int):
                    t3 = self.token()
                    if t3 and t3 == ("kw", b"R"):
                        return Ref(v)
                self.pos = save
            return v
        if t in ("name", "str"):
            return v
        if t == "[":
            arr = []
            while True:
                tok = self.token()
                if tok is None:
                    raise PdfError("eof")
                if tok[0] == "]":
                    return arr
                arr.append(self.obj(tok))
        if t == "<<":
            d = {}
            while True:
                tok = self.token()
                if tok is None:
                    raise PdfError("eof")
                if tok[0] == ">>":
                    return d
                if tok[0] != "name":
                    continue
                key = tok[1]
                tok = self.token()
                if tok is None:
                    raise PdfError("eof")
                if tok[0] == ">>":
                    d[key] = None
                    return d
                d[key] = self.obj(tok)
        if t == "kw":
            if v == b"true":
                return True
            if v == b"false":
                return False
            if v == b"null":
                return None
            return Op(v)
        return None


def _ascii(b):
    for c in b:
        if c >= 0x80:
            return False
    return True


def _name_unescape(name):
    out = bytearray()
    i = 0
    while i < len(name):
        if name[i] == 0x23 and i + 2 < len(name) + 0:
            try:
                out.append(int(name[i + 1 : i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(name[i])
        i += 1
    return bytes(out)


# ---------------------------------------------------------------- 復号


def _png_unpredict(data, columns, colors=1, bpc=8):
    """PNG 予測（Predictor 10〜15）を戻す。xref ストリームで使う。"""
    bpp = max(1, colors * bpc // 8)
    row = (columns * colors * bpc + 7) // 8
    out = bytearray()
    prev = bytearray(row)
    i = 0
    n = len(data)
    while i + 1 + row <= n:
        ft = data[i]
        cur = bytearray(data[i + 1 : i + 1 + row])
        i += 1 + row
        if ft == 1:
            for k in range(bpp, row):
                cur[k] = (cur[k] + cur[k - bpp]) & 0xFF
        elif ft == 2:
            for k in range(row):
                cur[k] = (cur[k] + prev[k]) & 0xFF
        elif ft == 3:
            for k in range(row):
                left = cur[k - bpp] if k >= bpp else 0
                cur[k] = (cur[k] + ((left + prev[k]) >> 1)) & 0xFF
        elif ft == 4:
            for k in range(row):
                a = cur[k - bpp] if k >= bpp else 0
                b = prev[k]
                c = prev[k - bpp] if k >= bpp else 0
                p = a + b - c
                pa = abs(p - a)
                pb = abs(p - b)
                pc = abs(p - c)
                if pa <= pb and pa <= pc:
                    pr = a
                elif pb <= pc:
                    pr = b
                else:
                    pr = c
                cur[k] = (cur[k] + pr) & 0xFF
        out += cur
        prev = cur
    return bytes(out)


def _filters(d):
    f = d.get("Filter")
    p = d.get("DecodeParms") or d.get("DP")
    if f is None:
        return [], []
    if not isinstance(f, list):
        f = [f]
        p = [p]
    if not isinstance(p, list):
        p = [p] * len(f)
    while len(p) < len(f):
        p.append(None)
    return f, p


# ---------------------------------------------------------------- 文書


class PdfBook:
    kind = "pdf"
    rtl = False

    def __init__(self, path):
        self.f = open(path, "rb")
        self.f.seek(0, 2)
        self.size = self.f.tell()
        self.xref = {}  # 番号 → ("o", 位置) / ("s", ストリーム番号, 添字)
        self.trailer = {}
        self.cache = {}
        self.objstm = {}
        self.fonts = {}
        try:
            self._read_xref()
            root = self.get(self.trailer.get("Root"))
            if not isinstance(root, dict):
                raise PdfError("no root")
        except Exception as e:  # noqa: BLE001  壊れた相互参照表
            print("pdf: xref broken, scanning:", e)
            self.xref = {}
            self.cache = {}
            self._scan()
            root = self.get(self.trailer.get("Root"))
        if not isinstance(root, dict):
            raise ValueError("PDF の構造が読めませんでした")
        if self.trailer.get("Encrypt") is not None:
            raise ValueError("暗号化された PDF は読めません")
        self.pages = []
        self._collect(root.get("Pages"), {}, 0)
        if not self.pages:
            raise ValueError("PDF にページがありません")
        info = self.get(self.trailer.get("Info"))
        title = info.get("Title") if isinstance(info, dict) else None
        self.title = _pdf_text(title) if isinstance(title, bytes) else None
        if self.title and self.title.strip().lower() in ("", "untitled"):
            self.title = None
        self.count = len(self.pages)
        self.images = {}

    # ------------------------------------------------ 相互参照表

    def _read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    def _read_xref(self):
        tail = self._read(max(0, self.size - 2048), 2048)
        p = tail.rfind(b"startxref")
        if p < 0:
            raise PdfError("no startxref")
        off = Parser(tail, p + 9).token()[1]
        seen = set()
        first = True
        while isinstance(off, int) and off not in seen and 0 <= off < self.size:
            seen.add(off)
            head = self._read(off, 4)
            if head == b"xref":
                trailer = self._xref_table(off)
            else:
                trailer = self._xref_stream(off)
            if first:
                self.trailer = trailer
                first = False
            else:
                for k, v in trailer.items():
                    self.trailer.setdefault(k, v)
            stm = trailer.get("XRefStm")
            if isinstance(stm, int) and stm not in seen:
                seen.add(stm)
                self._xref_stream(stm)
            off = trailer.get("Prev")

    def _xref_table(self, off):
        chunk = 65536
        buf = self._read(off, chunk)
        pos = 4
        while True:
            ps = Parser(buf, pos)
            tok = ps.token()
            if tok is None:
                raise PdfError("xref eof")
            if tok == ("kw", b"trailer"):
                break
            start = tok[1]
            count = ps.token()[1]
            ps.skip_ws()
            pos = ps.pos
            need = pos + count * 20 + 4096
            if need > len(buf):
                buf = self._read(off, need)
            for k in range(count):
                e = buf[pos + k * 20 : pos + k * 20 + 18]
                num = start + k
                if e[17:18] == b"n" and num not in self.xref:
                    self.xref[num] = ("o", int(e[0:10]))
            pos += count * 20
            # 20 バイトでない（行末が 1 文字の）表もあるので、次の行頭まで合わせる
            while pos < len(buf) and buf[pos] in _WS:
                pos += 1
        d = self._obj_from(buf, ps.pos, off)
        return d if isinstance(d, dict) else {}

    def _obj_from(self, buf, pos, base):
        """buf[pos:] からオブジェクトを読む。途中で切れていたらファイルから読み直す。"""
        size = len(buf)
        while True:
            try:
                return Parser(buf, pos).obj()
            except (PdfError, IndexError):
                if base + size >= self.size:
                    raise
                size *= 4
                buf = self._read(base, size)

    def _xref_stream(self, off):
        num, obj = self._parse_at(off)
        if not isinstance(obj, Stream):
            raise PdfError("bad xref stream")
        d = obj.d
        data = self.stream_data(obj)
        w = d.get("W") or [1, 2, 1]
        size = d.get("Size", 0)
        index = d.get("Index") or [0, size]
        rec = sum(w)
        pos = 0
        for i in range(0, len(index) - 1, 2):
            start, count = index[i], index[i + 1]
            for k in range(count):
                if pos + rec > len(data):
                    break
                vals = []
                p = pos
                for wi in w:
                    v = 0
                    for _ in range(wi):
                        v = (v << 8) | data[p]
                        p += 1
                    vals.append(v)
                pos += rec
                typ = vals[0] if w[0] else 1
                n = start + k
                if n in self.xref:
                    continue
                if typ == 1:
                    self.xref[n] = ("o", vals[1])
                elif typ == 2:
                    self.xref[n] = ("s", vals[1], vals[2])
        return d

    def _scan(self):
        """相互参照表が使えないとき、ファイルを頭から読んで「N 0 obj」を探す。"""
        chunk = 1 << 16
        off = 0
        carry = b""
        root = None
        while off < self.size:
            data = carry + self._read(off, chunk)
            base = off - len(carry)
            i = 0
            while True:
                j = data.find(b" obj", i)
                if j < 0:
                    break
                # 「12 0 obj」の 12 の位置まで戻る
                k = j - 1
                while k >= 0 and 0x30 <= data[k] <= 0x39:
                    k -= 1
                if k < 0 or data[k] != 0x20:
                    i = j + 4
                    continue
                k2 = k - 1
                while k2 >= 0 and 0x30 <= data[k2] <= 0x39:
                    k2 -= 1
                if k2 + 1 < k:
                    try:
                        num = int(data[k2 + 1 : k])
                        self.xref[num] = ("o", base + k2 + 1)
                    except ValueError:
                        pass
                i = j + 4
            t = data.rfind(b"trailer")
            if t >= 0:
                try:
                    d = Parser(data, t + 7).obj()
                    if isinstance(d, dict) and d.get("Root"):
                        root = d
                except (PdfError, IndexError):
                    pass
            carry = data[-32:]
            off += chunk
        if root:
            self.trailer = root
            return
        # trailer が無ければ /Type /Catalog を探す（xref ストリームの PDF）
        for num in list(self.xref.keys()):
            try:
                o = self.get(Ref(num))
            except Exception:  # noqa: BLE001
                continue
            if isinstance(o, Stream) and o.d.get("Type") == "XRef":
                self._xref_objstm_from(o)
            if isinstance(o, dict) and o.get("Type") == "Catalog":
                self.trailer = {"Root": Ref(num)}
        if "Root" not in self.trailer:
            for num in list(self.xref.keys()):
                if self.xref[num][0] != "s":
                    continue
                try:
                    o = self.get(Ref(num))
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(o, dict) and o.get("Type") == "Catalog":
                    self.trailer = {"Root": Ref(num)}
                    break

    def _xref_objstm_from(self, stm):
        try:
            data = self.stream_data(stm)
        except Exception:  # noqa: BLE001
            return
        d = stm.d
        w = d.get("W") or [1, 2, 1]
        index = d.get("Index") or [0, d.get("Size", 0)]
        rec = sum(w)
        pos = 0
        for i in range(0, len(index) - 1, 2):
            for k in range(index[i + 1]):
                if pos + rec > len(data):
                    return
                vals = []
                for wi in w:
                    v = 0
                    for _ in range(wi):
                        v = (v << 8) | data[pos]
                        pos += 1
                    vals.append(v)
                if vals[0] == 2 and (index[i] + k) not in self.xref:
                    self.xref[index[i] + k] = ("s", vals[1], vals[2])

    # ------------------------------------------------ オブジェクト

    def _parse_at(self, off):
        size = 4096
        while True:
            buf = self._read(off, size)
            try:
                ps = Parser(buf)
                num = ps.token()[1]
                ps.token()
                kw = ps.token()
                if kw != ("kw", b"obj"):
                    raise PdfError("not obj")
                obj = ps.obj()
                save = ps.pos
                tok = ps.token()
                if isinstance(obj, dict) and tok == ("kw", b"stream"):
                    p = ps.pos
                    if p < len(buf) and buf[p] == 0x0D:
                        p += 1
                    if p < len(buf) and buf[p] == 0x0A:
                        p += 1
                    return num, Stream(obj, off + p)
                ps.pos = save
                return num, obj
            except (PdfError, IndexError):
                if off + size >= self.size:
                    raise PdfError("broken object")
                size *= 4

    def get(self, o):
        """参照なら中身を読んで返す。参照でなければそのまま返す。"""
        if not isinstance(o, Ref):
            return o
        num = o.num
        if num in self.cache:
            return self.cache[num]
        e = self.xref.get(num)
        val = None
        if e is not None:
            if e[0] == "o":
                try:
                    val = self._parse_at(e[1])[1]
                except PdfError:
                    val = None
            else:
                val = self._from_objstm(e[1], e[2], num)
        if len(self.cache) > 400:
            self.cache = {}
        self.cache[num] = val
        return val

    def _from_objstm(self, snum, idx, num):
        ent = self.objstm.get(snum)
        if ent is None:
            stm = self.get(Ref(snum))
            if not isinstance(stm, Stream):
                return None
            data = self.stream_data(stm)
            n = stm.d.get("N", 0)
            first = stm.d.get("First", 0)
            ps = Parser(data)
            offs = []
            for _ in range(n):
                a = ps.token()
                b = ps.token()
                if not a or not b:
                    break
                offs.append((a[1], b[1]))
            ent = (data, first, offs)
            if len(self.objstm) > 8:
                self.objstm = {}
            self.objstm[snum] = ent
        data, first, offs = ent
        pos = None
        for k, (onum, o) in enumerate(offs):
            if onum == num:
                pos = first + o
                break
        if pos is None and idx < len(offs):
            pos = first + offs[idx][1]
        if pos is None:
            return None
        try:
            return Parser(data, pos).obj()
        except PdfError:
            return None

    def raw_stream(self, stm):
        if stm.data is not None:
            return stm.data
        length = self.get(stm.d.get("Length"))
        if not isinstance(length, int) or length < 0:
            # 長さが分からなければ endstream を探す
            buf = self._read(stm.offset, 1 << 20)
            e = buf.find(b"endstream")
            length = e if e >= 0 else len(buf)
        return self._read(stm.offset, length)

    def stream_data(self, stm, stop_at=None):
        """ストリームの中身を復号して返す。stop_at に挙げたフィルターの手前で止める。"""
        data = self.raw_stream(stm)
        fs, ps = _filters(stm.d)
        for f, p in zip(fs, ps):
            f = self.get(f)
            p = self.get(p)
            if stop_at and f in stop_at:
                break
            if f in ("FlateDecode", "Fl"):
                try:
                    data = zipr.inflate(data)
                except Exception:  # noqa: BLE001  zlib の頭が無いものもある
                    data = zipr.inflate(data, True)
                if isinstance(p, dict) and p.get("Predictor", 1) >= 10:
                    data = _png_unpredict(
                        data, p.get("Columns", 1), p.get("Colors", 1), p.get("BitsPerComponent", 8)
                    )
            elif f in ("ASCIIHexDecode", "AHx"):
                data = Parser(b"<" + data.strip().rstrip(b">") + b">")._hex()
            elif f in ("ASCII85Decode", "A85"):
                data = _a85(data)
            else:
                raise PdfError("対応していない圧縮です: " + str(f))
        return data

    # ------------------------------------------------ ページ

    def _collect(self, node_ref, inherit, depth):
        if depth > 32:
            return
        node = self.get(node_ref)
        if not isinstance(node, dict):
            return
        inh = dict(inherit)
        for k in ("Resources", "MediaBox", "CropBox", "Rotate"):
            if k in node:
                inh[k] = node[k]
        kids = node.get("Kids")
        if node.get("Type") == "Page" or kids is None:
            self.pages.append((node_ref, inh))
            return
        for k in self.get(kids) or []:
            self._collect(k, inh, depth + 1)

    def section(self, i):
        ref, inh = self.pages[i]
        page = self.get(ref)
        res = self.get(inh.get("Resources")) or {}
        box = self.get(inh.get("CropBox") or inh.get("MediaBox")) or [0, 0, 612, 792]
        try:
            pw = abs(float(self.get(box[2])) - float(self.get(box[0])))
            ph = abs(float(self.get(box[3])) - float(self.get(box[1])))
        except (TypeError, IndexError, ValueError):
            pw, ph = 612.0, 792.0
        contents = self.get(page.get("Contents")) if isinstance(page, dict) else None
        if not isinstance(contents, list):
            contents = [contents]
        parts = []
        for c in contents:
            c = self.get(c)
            if isinstance(c, Stream):
                try:
                    parts.append(self.stream_data(c))
                except Exception as e:  # noqa: BLE001
                    print("pdf: content", e)
        ex = _Extract(self)
        ex.run(b"\n".join(parts), res, 0)
        # ページの 4 割以上を覆う画像があれば、画像のページにする
        best = None
        for ref, area in ex.images:
            if area >= pw * ph * 0.4 and (best is None or area > best[1]):
                best = (ref, area)
        if best is not None:
            return markup.IMG_START + str(best[0]).encode() + markup.IMG_END + markup.PAGE_BREAK
        text = ex.text().strip(b"\n ")
        if not text:
            if ex.images:
                ref = max(ex.images, key=lambda e: e[1])[0]
                return markup.IMG_START + str(ref).encode() + markup.IMG_END + markup.PAGE_BREAK
            text = "（このページには表示できる文字がありません）".encode()
        return text + markup.PAGE_BREAK

    # ------------------------------------------------ 画像

    def image(self, ref):
        stm = self.get(Ref(int(ref)))
        if not isinstance(stm, Stream):
            raise ValueError("画像が見つかりません")
        d = stm.d
        fs, _ = _filters(d)
        fs = [self.get(f) for f in fs]
        if "DCTDecode" in fs or "DCT" in fs:
            data = self.stream_data(stm, ("DCTDecode", "DCT"))
            return data
        if "JPXDecode" in fs:
            raise ValueError("JPEG 2000 の画像は表示できません")
        if "CCITTFaxDecode" in fs or "CCF" in fs or "JBIG2Decode" in fs:
            raise ValueError("FAX 形式（CCITT / JBIG2）の画像は表示できません")
        return self._to_bmp(stm)

    def _to_bmp(self, stm):
        """白黒・グレーの画像を BMP にする（M5GFX で描けるように）。"""
        d = stm.d
        w = self.get(d.get("Width"))
        h = self.get(d.get("Height"))
        mask = self.get(d.get("ImageMask"))
        bpc = 1 if mask else self.get(d.get("BitsPerComponent")) or 8
        cs = self.get(d.get("ColorSpace"))
        if isinstance(cs, list) and cs and cs[0] == "ICCBased":
            icc = self.get(cs[1])
            cs = "DeviceGray" if isinstance(icc, Stream) and icc.d.get("N") == 1 else "DeviceRGB"
        if isinstance(cs, list) and cs and cs[0] == "Indexed":
            raise ValueError("色番号つき（Indexed）の画像は表示できません")
        gray = mask or cs in ("DeviceGray", "G", "CalGray") or cs is None
        rgb = cs in ("DeviceRGB", "RGB", "CalRGB")
        if not (isinstance(w, int) and isinstance(h, int)) or not (gray or rgb) or bpc not in (1, 8):
            raise ValueError("この形式の画像は表示できません")
        data = self.stream_data(stm)
        comps = 3 if rgb and not mask else 1
        if comps == 3 and bpc != 8:
            raise ValueError("この形式の画像は表示できません")
        src_row = (w * comps * bpc + 7) // 8
        bits = bpc * comps
        if comps == 3:
            bits = 24
        dst_row = (src_row + 3) & ~3
        pal = b""
        if bits == 1:
            dec = self.get(d.get("Decode"))
            inv = isinstance(dec, list) and len(dec) >= 2 and dec[0] == 1
            if mask:
                inv = not inv  # 画像マスクは 0 が塗る（黒）
            pal = (b"\xff\xff\xff\x00\x00\x00\x00\x00") if inv else (b"\x00\x00\x00\x00\xff\xff\xff\x00")
        elif bits == 8:
            pal = bytearray()
            for v in range(256):
                pal += bytes((v, v, v, 0))
            pal = bytes(pal)
        head = 14 + 40 + len(pal)
        size = head + dst_row * h
        out = bytearray(size)
        out[0:14] = b"BM" + struct.pack("<IHHI", size, 0, 0, head)
        out[14:54] = struct.pack("<IiiHHIIiiII", 40, w, h, 1, bits, 0, dst_row * h, 2835, 2835, len(pal) // 4, 0)
        out[54:head] = pal
        mv = memoryview(data)
        for y in range(h):
            s = y * src_row
            if s + src_row > len(data):
                break
            o = head + (h - 1 - y) * dst_row  # BMP は下の行から
            if comps == 3:
                row = bytearray(mv[s : s + src_row])
                _swap_rb(row)
                out[o : o + src_row] = row
            else:
                out[o : o + src_row] = mv[s : s + src_row]
        return bytes(out)

    def close(self):
        self.f.close()


@textenc.native
def _swap_rb(row):
    n = len(row) - 2
    i = 0
    while i < n:
        t = row[i]
        row[i] = row[i + 2]
        row[i + 2] = t
        i += 3


def _a85(data):
    out = bytearray()
    group = []
    for c in data:
        if c in _WS:
            continue
        if c == 0x7E:  # ~>
            break
        if c == 0x7A and not group:  # z
            out += b"\0\0\0\0"
            continue
        group.append(c - 33)
        if len(group) == 5:
            v = 0
            for g in group:
                v = v * 85 + g
            out += struct.pack(">I", v & 0xFFFFFFFF)
            group = []
    if group:
        k = len(group)
        while len(group) < 5:
            group.append(84)
        v = 0
        for g in group:
            v = v * 85 + g
        out += struct.pack(">I", v & 0xFFFFFFFF)[: k - 1]
    return bytes(out)


def _pdf_text(b):
    """PDF の文字列（題名など）を str にする。"""
    try:
        if b[:2] == b"\xfe\xff":
            return textenc.utf16be_str(b[2:])
        if b[:3] == b"\xef\xbb\xbf":
            return b[3:].decode()
        return "".join(chr(c) for c in b)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------- 文字の取り出し


def _mul(m, n):
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (
        a * a2 + b * c2,
        a * b2 + b * d2,
        c * a2 + d * c2,
        c * b2 + d * d2,
        e * a2 + f * c2 + e2,
        e * b2 + f * d2 + f2,
    )


class _Font:
    """フォントの字コード → UTF-8 の変換。"""

    def __init__(self, book, fd):
        self.width = 1  # 1 字のバイト数
        self.map = None  # 字コード(int) → UTF-8 bytes
        self.sjis = False
        self.ucs2 = False
        self.vertical = False
        if not isinstance(fd, dict):
            return
        sub = fd.get("Subtype")
        enc = book.get(fd.get("Encoding"))
        if sub == "Type0":
            self.width = 2
            if isinstance(enc, str):
                if "RKSJ" in enc:
                    self.sjis = True
                elif "UCS2" in enc or "UTF16" in enc:
                    self.ucs2 = True
                if enc.endswith("-V"):
                    self.vertical = True
        tu = book.get(fd.get("ToUnicode"))
        if isinstance(tu, Stream):
            try:
                self._cmap(book.stream_data(tu))
            except Exception as e:  # noqa: BLE001
                print("pdf: tounicode", e)

    def _cmap(self, data):
        m = {}
        ps = Parser(data)
        stack = []
        while True:
            tok = ps.token()
            if tok is None:
                break
            t, v = tok
            if t == "kw":
                if v == b"begincodespacerange":
                    a = ps.token()
                    if a and a[0] == "str" and a[1]:
                        self.width = len(a[1])
                elif v == b"beginbfchar":
                    while True:
                        a = ps.token()
                        if a is None or a == ("kw", b"endbfchar"):
                            break
                        b = ps.token()
                        if a[0] == "str" and b and b[0] == "str":
                            m[_code(a[1])] = _u16(b[1])
                elif v == b"beginbfrange":
                    while True:
                        a = ps.token()
                        if a is None or a == ("kw", b"endbfrange"):
                            break
                        b = ps.token()
                        c = ps.obj()
                        if a[0] != "str" or not b or b[0] != "str":
                            continue
                        lo = _code(a[1])
                        hi = _code(b[1])
                        if hi - lo > 20000:
                            continue
                        if isinstance(c, list):
                            for k, dst in enumerate(c):
                                if isinstance(dst, bytes):
                                    m[lo + k] = _u16(dst)
                        elif isinstance(c, bytes) and c:
                            base = bytearray(c)
                            for code in range(lo, hi + 1):
                                m[code] = _u16(bytes(base))
                                base[-1] = (base[-1] + 1) & 0xFF
                stack = []
            else:
                stack.append(v)
        self.map = m

    def decode(self, s):
        if self.map is not None:
            out = []
            w = self.width
            for i in range(0, len(s) - w + 1, w):
                code = s[i] if w == 1 else _code(s[i : i + w])
                out.append(self.map.get(code, b""))
            return b"".join(out)
        if self.sjis:
            return bytes(textenc.from_sjis(s))
        if self.ucs2:
            return bytes(textenc.from_utf16(s, True))
        if self.width == 2:
            return b""  # 字の対応表が無い CID フォントは読めない
        out = bytearray()
        for c in s:
            if 0x20 <= c < 0x7F:
                out.append(c)
            elif c >= 0xA0:
                out += chr(c).encode()
        return bytes(out)


def _code(b):
    v = 0
    for c in b:
        v = (v << 8) | c
    return v


def _u16(b):
    try:
        return bytes(textenc.from_utf16(b, True))
    except Exception:  # noqa: BLE001
        return b""


_END_CHARS = ("。", "」", "』", "！", "？", ".", "!", "?", ":", "）")


class _Extract:
    """コンテンツストリームを読んで、文字と画像の位置を集める。"""

    def __init__(self, book):
        self.book = book
        self.lines = []  # [bytes, …]
        self.cur = []
        self.images = []  # (オブジェクト番号, 描かれた面積)
        self.last_y = None
        self.last_x = None

    def text(self):
        self._newline()
        lines = self.lines
        if not lines:
            return b""
        # 折り返された行をつなげて段落にする。短い行や「。」で終わる行は段落の終わり
        texts = []
        for s in lines:
            try:
                texts.append(s.decode())
            except UnicodeError:
                texts.append("")
        longest = max(len(t) for t in texts)
        out = []
        for s, t in zip(lines, texts):
            out.append(s)
            if len(t) < longest * 0.8 or (t and t[-1] in _END_CHARS):
                out.append(b"\n")
            elif t and ord(t[-1]) < 0x80:
                out.append(b" ")
        return b"".join(out)

    def _newline(self):
        if self.cur:
            s = b"".join(self.cur).strip()
            if s:
                self.lines.append(s)
            self.cur = []

    def _move(self, x, y, vertical):
        if self.last_y is not None:
            if vertical:
                if abs(x - self.last_x) > 1:
                    self._newline()
            elif abs(y - self.last_y) > 1:
                self._newline()
        self.last_x = x
        self.last_y = y

    def run(self, data, res, depth):
        book = self.book
        res = book.get(res) or {}
        fonts = book.get(res.get("Font")) or {}
        xobjs = book.get(res.get("XObject")) or {}
        ps = Parser(data)
        args = []
        font = None
        ctm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        stack = []
        tm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        tlm = tm
        leading = 0.0
        while True:
            try:
                tok = ps.token()
            except IndexError:
                break
            if tok is None:
                break
            if tok[0] != "kw":
                try:
                    args.append(ps.obj(tok))
                except (PdfError, IndexError):
                    break
                continue
            op = tok[1]
            if op == b"BI":  # インライン画像は読み飛ばす
                e = data.find(b"EI", ps.pos)
                while e >= 0 and not (data[e - 1] in _WS and (e + 2 >= len(data) or data[e + 2] in _WS)):
                    e = data.find(b"EI", e + 2)
                if e < 0:
                    break
                ps.pos = e + 2
            elif op == b"q":
                stack.append(ctm)
            elif op == b"Q":
                if stack:
                    ctm = stack.pop()
            elif op == b"cm" and len(args) >= 6:
                try:
                    ctm = _mul(tuple(float(v) for v in args[-6:]), ctm)
                except (TypeError, ValueError):
                    pass
            elif op == b"BT":
                tm = tlm = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
            elif op == b"Tf" and len(args) >= 2:
                font = self._font(fonts.get(args[-2]) if isinstance(args[-2], str) else None)
            elif op == b"TL" and args:
                leading = _num(args[-1])
            elif op in (b"Td", b"TD") and len(args) >= 2:
                tx, ty = _num(args[-2]), _num(args[-1])
                if op == b"TD":
                    leading = -ty
                tlm = _mul((1.0, 0.0, 0.0, 1.0, tx, ty), tlm)
                tm = tlm
                self._at(tm, ctm, font)
            elif op == b"Tm" and len(args) >= 6:
                tlm = tm = tuple(_num(v) for v in args[-6:])
                self._at(tm, ctm, font)
            elif op == b"T*":
                tlm = tm = _mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
                self._at(tm, ctm, font)
            elif op in (b"Tj", b"'", b'"') and args:
                if op != b"Tj":
                    tlm = tm = _mul((1.0, 0.0, 0.0, 1.0, 0.0, -leading), tlm)
                    self._at(tm, ctm, font)
                s = args[-1]
                if isinstance(s, bytes) and font:
                    self.cur.append(font.decode(s))
            elif op == b"TJ" and args and isinstance(args[-1], list):
                if font:
                    for s in args[-1]:
                        if isinstance(s, bytes):
                            self.cur.append(font.decode(s))
                        elif isinstance(s, (int, float)) and s < -250 and not font.vertical and font.width == 1:
                            self.cur.append(b" ")
            elif op == b"Do" and args and isinstance(args[-1], str):
                ref = xobjs.get(args[-1])
                x = book.get(ref)
                if isinstance(x, Stream):
                    st = x.d.get("Subtype")
                    if st == "Image" and isinstance(ref, Ref):
                        area = abs(ctm[0] * ctm[3] - ctm[1] * ctm[2])
                        self.images.append((ref.num, area))
                    elif st == "Form" and depth < 3:
                        try:
                            m = x.d.get("Matrix")
                            saved = ctm
                            if isinstance(m, list) and len(m) == 6:
                                ctm = _mul(tuple(_num(v) for v in m), ctm)
                            self._newline()
                            sub = _Extract(book)
                            sub.run(book.stream_data(x), x.d.get("Resources") or res, depth + 1)
                            sub._newline()
                            self.lines += sub.lines
                            for r, a in sub.images:
                                self.images.append((r, a * abs(ctm[0] * ctm[3] - ctm[1] * ctm[2])))
                            ctm = saved
                        except Exception as e:  # noqa: BLE001
                            print("pdf: form", e)
            args = []

    def _at(self, tm, ctm, font):
        m = _mul(tm, ctm)
        self._move(m[4], m[5], font.vertical if font else False)

    def _font(self, ref):
        key = ref.num if isinstance(ref, Ref) else id(ref)
        f = self.book.fonts.get(key)
        if f is None:
            f = _Font(self.book, self.book.get(ref))
            self.book.fonts[key] = f
        return f


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0
