# リーダー: 本文のフォント
#
# 選べるフォントは 2 種類ある。
#   内蔵    ファームに入っている日本語フォント（12 / 16 / 24 ドット）
#   同梱    変換した本（.m5b）に入っている VLW フォント（本で使う字だけ）
# ふりがなは、変換するときに入れたふりがな用のフォント（本文の半分の大きさ）で描く。
# 無ければ内蔵の 12 ドット（横書きだけ。内蔵フォントは縦書きにできない）。
# VLW フォントは microSD から読んでメモリに置き、loadFont() に渡す。
# 共通フォントを使う本（"base" のあるフォント）は、microSD の /fonts にある共通フォント
# （Noto の JIS 第1水準の字）と、本に入っている残りの字を、読むときに 1 つの VLW に合わせる。
# 共通フォントはアプリ同期が配信元から取ってくる。無ければ /fonts/wanted.json に名前を書いておくと、
# 次のアプリ同期で取ってくる。合わせるのには M5Paper で 10 秒ほどかかるので、合わせたものは
# /fonts/cache/m….vlw に残しておき、次からはそれを読む（本のフォントか共通フォントが変われば合わせ直す）。
# 本文は ui.page_gfx()（キャンバス）に描くので、フォントもそこに設定する。
# microSD と画面は同じ SPI バスなので、描いている途中にファイルから字を読ませないため。
#
# M5GFX は setFont() で別のフォントにすると読み込んだ VLW を手放すので、
# 本文を描く前・測る前には毎回 use() を呼ぶ。

import gc
import os
import struct
import time

from launcher import gfx

BUILTIN_SIZES = (12, 16, 24)

_active = None  # いま ui.page_gfx() に設定されているフォント（分からなければ None）


def _g():
    import ui

    return ui.page_gfx()


def invalidate(g=None):
    """ui.page_gfx() の setFont() を直接呼んだ後に呼ぶ。g に描く先を渡すと、それが
    ui.page_gfx() のときだけ忘れる（M5.Lcd に描いても、キャンバスのフォントは変わらない）。"""
    global _active
    if g is None or g is _g():
        _active = None


class Builtin:
    def __init__(self, size):
        self.size = size
        self.key = "builtin:%d" % size
        self.family = "内蔵"
        self.label = "内蔵 %d" % size

    def use(self):
        global _active
        if _active is not self:
            _g().setFont(gfx.font(self.size))
            _active = self

    def height(self):
        return gfx.font_h(gfx.font(self.size))

    def release(self):
        pass


class BuiltinVertical(Builtin):
    """縦書き用の内蔵フォント（Kindle 版だけにある。M5.Lcd.FONTS.VerticalJA12 / 16 / 24）。
    漢字などを左に 90 度回した字形で、同梱の縦書き用フォントと同じように使う。"""

    def __init__(self, size):
        super().__init__(size)
        self.key = "builtinv:%d" % size
        self.family = "縦書き"
        self.label = "縦書き %d" % size

    def use(self):
        global _active
        if _active is not self:
            _g().setFont(getattr(gfx_fonts(), "VerticalJA%d" % self.size))
            _active = self


def gfx_fonts():
    import M5

    return M5.Lcd.FONTS


def vertical_builtin_sizes():
    """縦書き用の内蔵フォントがある大きさ（Kindle 版だけ。ほかは空）"""
    f = gfx_fonts()
    return [size for size in BUILTIN_SIZES if getattr(f, "VerticalJA%d" % size, None) is not None]


class Vlw:
    def __init__(self, book, index, info):
        self.book = book
        self.index = index
        self.family = info.get("name") or "フォント"
        self.size = info.get("size") or 0
        self.key = "vlw:%s:%d" % (self.family, self.size)
        self.label = "%s %d" % (self.family, self.size)
        self.base = info.get("base")
        self.data = None
        self.error = None  # 読めなかったわけ（画面に出す）
        self.oom = False  # メモリが足りずに読めなかったか

    def load(self):
        """フォントを microSD からメモリに読む。読めなければ例外。
        メモリが足りなければ oom を True にする（リーダーは再起動して開き直す）。"""
        if self.data is None:
            try:
                self._load()
            except MemoryError:
                self.data = None
                self.oom = True
                self.error = ["メモリが足りず、フォントを読み込めませんでした"]
                gc.collect()
                raise

    def _load(self):
        if self.data is None:
            gc.collect()
            self.error = None
            self.oom = False
            t0 = time.ticks_ms()
            _log("font load %s base=%s free=%d" % (self.label, self.base, _free()))
            try:
                own = self.book.font_data(self.index)
            except OSError as e:
                self.error = [str(e)]  # 分けた本の .m5bf が届いていないときなど
                raise
            _log("font own %d bytes %dms" % (len(own), time.ticks_diff(time.ticks_ms(), t0)))
            if self.base:
                path = find_base(self.base)
                if path is None:
                    want(self.base)
                    self.error = ["共通フォントがありません", self.base, "アプリ同期で取ってきてください"]
                    raise OSError("no shared font " + self.base)
                gc.collect()
                key = _merged_key(self.base, path, own)
                cpath = _merged_path(self.book, self)
                self.data = _load_merged(cpath, key)
                if self.data is not None:
                    _log("font merged (cache) %d bytes %dms" % (len(self.data), time.ticks_diff(time.ticks_ms(), t0)))
                    return
                # 合わせた結果のメモリ（2 MB ほど）は、ほかの細かいメモリを使う前に取る
                # （メモリが細切れになっていると、空きが足りていても取れない）。大きさは上限で見積もる
                gc.collect()
                _log("font merge %s free=%d" % (path, _free()))
                out = bytearray(os.stat(path)[6] + len(own))
                _log("font alloc %d bytes" % len(out))
                own = memoryview(own)
                self.data, used = merge(path, own, out)
                own = None
                _log("font merged %d bytes %dms free=%d" % (used, time.ticks_diff(time.ticks_ms(), t0), _free()))
                _save_merged(cpath, key, memoryview(self.data)[:used])
                _log("font cache saved %dms" % time.ticks_diff(time.ticks_ms(), t0))
            else:
                self.data = own

    def use(self):
        global _active
        if _active is not self:
            fresh = self.data is None
            self.load()
            if fresh:
                _log("font loadFont %s %d bytes" % (self.label, len(self.data)))
            if not _g().loadFont(self.data):
                raise ValueError("フォントを読み込めませんでした")
            if fresh:
                _log("font loadFont ok")
            _active = self

    def height(self):
        self.use()
        return _g().fontHeight()

    def release(self):
        global _active
        if self.data is not None:
            # 読み込んだフォントを M5GFX に手放させてから、メモリを返す
            _g().unloadFont()
            _active = None
            self.data = None
            gc.collect()


def _free():
    f = getattr(gc, "mem_free", None)
    return f() if f else -1


def _log(msg):
    """フォントを読み込む様子をログに出す（共通フォントの読み込みで固まる件を調べるため）。
    Grove ログの print は画面に書き込み中（startWrite〜endWrite）だと固まることがあるが、
    フォントを読み込むのは描き始める前（Reader._setup()）なので、ここでは出してよい。"""
    print("reader: [%d] %s" % (time.ticks_ms(), msg))


FONTS_DIR = "/sd/fonts"
MERGED_DIR = FONTS_DIR + "/cache"


def _hex(b):
    import binascii

    return binascii.hexlify(b).decode()


def _merged_key(base, path, own):
    """合わせたフォントの目印: 共通フォントの名前と大きさ・本のフォントの SHA-256"""
    import hashlib

    try:
        size = os.stat(path)[6]
    except OSError:
        size = -1
    return ("%s|%d|%s" % (base, size, _hex(hashlib.sha256(own).digest()))).encode()


def _merged_path(book, font):
    """合わせたフォントを残しておく所（本とフォントごとに 1 つ。新しくなったら上書きする）"""
    import hashlib

    name = "%s|%s|%d|%s" % (getattr(book, "path", ""), font.family, font.size, getattr(book, "writing", ""))
    return MERGED_DIR + "/m" + _hex(hashlib.sha256(name.encode()).digest())[:20] + ".vlw"


def _load_merged(cpath, key):
    """残しておいた合わせたフォントを 1 回の f.read() で読む。目印が違えば None。

    長さを決めずに f.read() すると、MicroPython は少しずつ読みながらバッファを広げるので、
    1.8 MB で 30 秒以上かかり、広げる途中でメモリが足りなくなることもあった。
    ファイルの大きさから長さを決めて、1 回で読む。"""
    try:
        size = os.stat(cpath)[6]
        with open(cpath, "rb") as f:
            head = f.read(8)
            if len(head) != 8 or head[:4] != b"M5MF":
                return None
            (n,) = struct.unpack("<I", head[4:8])
            if f.read(n) != key:
                return None
            rest = size - 8 - n
            gc.collect()
            data = f.read(rest)
            return data if len(data) == rest else None
    except (OSError, ValueError):
        return None
    except MemoryError:
        gc.collect()
        return None


def _save_merged(cpath, key, data):
    """合わせたフォントを残しておく（書けなくても、合わせたものは使える）"""
    try:
        for d in (FONTS_DIR, MERGED_DIR):
            try:
                os.mkdir(d)
            except OSError:
                pass
        tmp = cpath + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"M5MF" + struct.pack("<I", len(key)))
            f.write(key)
            f.write(data)
        try:
            os.remove(cpath)
        except OSError:
            pass
        os.rename(tmp, cpath)
    except OSError as e:
        print("reader: font cache", e)
WANTED = FONTS_DIR + "/wanted.json"


def find_base(name):
    """共通フォントのパス。無ければ None。"""
    p = FONTS_DIR + "/" + name
    try:
        os.stat(p)
        return p
    except OSError:
        return None


def want(name):
    """アプリ同期で取ってきてほしい共通フォントとして書いておく。"""
    import json

    try:
        with open(WANTED) as f:
            names = json.load(f)
    except (OSError, ValueError):
        names = []
    if name in names:
        return
    names.append(name)
    try:
        try:
            os.mkdir(FONTS_DIR)
        except OSError:
            pass
        with open(WANTED, "w") as f:
            json.dump(names, f)
    except OSError as e:
        print("reader: want font", e)


CHUNK = 262144  # 共通フォントの字の絵を 1 回に読む大きさ


def merge(path, own, out=None):
    """共通フォント（path）と本のフォント（own）を、字コードの順に並べた 1 つの VLW にする。
    (VLW, 使った長さ) を返す。out（先に取っておいたメモリ）を渡せば、その頭から書く
    （後ろが余っていても、VLW は頭の字の数で読むので構わない）。

    VLW: 頭 24 バイト（字の数・版・大きさ・0・ascent・descent）、字ごとの 28 バイト（字コード・高さ・幅・
    送り幅・dy・dx・0）を字コードの順に、その後に字の絵（幅 × 高さ バイト）を同じ順に。
    同じ字が両方にあれば共通フォントの方を使う。
    字の絵は、出来上がりの場所へ 256 KB ずつ readinto() で直に読む。M5Paper では 160 KB/秒ほどで、
    1.6 MB を読むのに 10 秒かかる（f.read() で 256 KB ずつ読んで写すと、読むたびに 256 KB を取るので
    GC が走り、20 秒かかった）。合わせたものは Vlw.load() が microSD に残し、次からはそれを読む。

    共通フォントの字はすべて使い、ファイルの中でも字コードの順に並んでいるので、本の字が入る所で
    区切り、そのあいだはまとめて写す（字ごとの処理は、字の大きさを足していく 1 回だけ）。
    M5Paper で 1 字ずつ写すと、合わせるのに 15 分以上かかったため。
    """
    t0 = time.ticks_ms()
    own = memoryview(own)
    ns = _u32(own, 0)
    # 本のフォントの字の、字コード・絵の位置・絵の大きさ
    scode = []
    sofs = []
    ssize = []
    p = 24 + ns * 28
    for j in range(ns):
        o = 24 + j * 28
        scode.append(_u32(own, o))
        sz = _u32(own, o + 4) * _u32(own, o + 8)
        sofs.append(p)
        ssize.append(sz)
        p += sz
    with open(path, "rb") as f:
        head = f.read(24)
        nb = _u32(head, 0) if len(head) == 24 else -1
        if nb < 0 or nb > 65536:
            raise ValueError("共通フォントが壊れています")
        _log("merge head nb=%d ns=%d" % (nb, ns))
        bm = memoryview(f.read(nb * 28))
        if len(bm) != nb * 28:
            raise ValueError("共通フォントが壊れています")
        _log("merge index read")
        # 区切り: (共通フォントの始め, 終わり, 絵のバイト数) と、本の字 (-1, 番号, 0) を並べる
        segs = []
        start = 0
        acc = 0
        total = 0
        used = 0  # 入れる本の字の数
        j = 0
        jc = scode[0] if ns else 0x7FFFFFFF
        for i in range(nb):
            o = i * 28
            c = (bm[o + 2] << 8) | bm[o + 3]
            while jc < c:
                segs.append((start, i, acc))
                total += acc
                start = i
                acc = 0
                segs.append((-1, j, 0))
                total += ssize[j]
                used += 1
                j += 1
                jc = scode[j] if j < ns else 0x7FFFFFFF
            if jc == c:  # 同じ字は共通フォントの方を使う
                j += 1
                jc = scode[j] if j < ns else 0x7FFFFFFF
            acc += ((bm[o + 6] << 8) | bm[o + 7]) * ((bm[o + 10] << 8) | bm[o + 11])
        segs.append((start, nb, acc))
        total += acc
        while j < ns:
            segs.append((-1, j, 0))
            total += ssize[j]
            used += 1
            j += 1
        n = nb + used
        _log("merge plan n=%d segs=%d bytes=%d free=%d" % (n, len(segs), 24 + n * 28 + total, _free()))
        need = 24 + n * 28 + total
        if out is None:
            out = bytearray(need)
        elif len(out) < need:
            raise ValueError("合わせたフォントを入れるところが足りません")
        _log("merge alloc ok")
        mv = memoryview(out)
        mv[0:24] = head
        struct.pack_into(">i", out, 0, n)
        f.seek(24 + nb * 28)
        ho = 24  # 字ごとの 28 バイトを書く所
        po = 24 + n * 28  # 字の絵を書く所
        for a, b, ln in segs:
            if a >= 0:
                if b > a:
                    mv[ho : ho + (b - a) * 28] = bm[a * 28 : b * 28]
                    ho += (b - a) * 28
                while ln:
                    t = time.ticks_ms()
                    k = f.readinto(mv[po : po + min(CHUNK, ln)])
                    if not k:
                        raise ValueError("共通フォントが壊れています")
                    po += k
                    ln -= k
                    if k >= 65536:
                        _log("merge read %d bytes %dms" % (k, time.ticks_diff(time.ticks_ms(), t)))
            else:
                mv[ho : ho + 28] = own[24 + b * 28 : 24 + b * 28 + 28]
                ho += 28
                sz = ssize[b]
                mv[po : po + sz] = own[sofs[b] : sofs[b] + sz]
                po += sz
    _log("merge done %dms" % time.ticks_diff(time.ticks_ms(), t0))
    return out, need


def _u32(m, o):
    """ビッグエンディアンの 4 バイト（VLW の数は小さいので、負の数は来ない）"""
    return (m[o] << 24) | (m[o + 1] << 16) | (m[o + 2] << 8) | m[o + 3]


def union(a, b):
    """2 つの VLW（どちらもメモリの bytes）の字を合わせた VLW。頭（大きさ・ascent など）は a のもの。
    同じ字が両方にあれば a の方を使う。分けた本の、中身のファイルごとのフォントを合わせるのに使う。"""
    a = memoryview(a)
    b = memoryview(b)
    na = struct.unpack_from(">i", a, 0)[0]
    nb = struct.unpack_from(">i", b, 0)[0]
    if nb == 0:
        return bytes(a)

    def offsets(m, n):
        out = []
        p = 24 + n * 28
        for j in range(n):
            h, w = struct.unpack_from(">2i", m, 24 + j * 28 + 4)
            out.append(p)
            p += h * w
        return out

    oa = offsets(a, na)
    ob = offsets(b, nb)
    END = 0x7FFFFFFF
    order = []  # a の i 番目は i、b の j 番目は ~j
    total = 0
    i = j = 0
    while i < na or j < nb:
        ca = struct.unpack_from(">i", a, 24 + i * 28)[0] if i < na else END
        cb = struct.unpack_from(">i", b, 24 + j * 28)[0] if j < nb else END
        if ca <= cb:
            h, w = struct.unpack_from(">2i", a, 24 + i * 28 + 4)
            order.append(i)
            i += 1
            if ca == cb:
                j += 1
        else:
            h, w = struct.unpack_from(">2i", b, 24 + j * 28 + 4)
            order.append(~j)
            j += 1
        total += h * w
    n = len(order)
    out = bytearray(24 + n * 28 + total)
    mv = memoryview(out)
    mv[0:24] = a[0:24]
    struct.pack_into(">i", out, 0, n)
    p = 24 + n * 28
    for k in range(n):
        e = order[k]
        src, offs = (a, oa) if e >= 0 else (b, ob)
        if e < 0:
            e = ~e
        o = 24 + k * 28
        mv[o : o + 28] = src[24 + e * 28 : 24 + e * 28 + 28]
        h, w = struct.unpack_from(">2i", src, 24 + e * 28 + 4)
        mv[p : p + h * w] = src[offs[e] : offs[e] + h * w]
        p += h * w
    return out


def options(book):
    """この本で選べるフォント（同梱のものが先、それぞれ小さい順）。

    縦書きの本（.m5b）は、縦書き用に作った同梱フォントだけ（内蔵フォントでは縦書きできない）。
    """
    out = []
    for i, info in enumerate(getattr(book, "fonts", None) or []):
        if not info.get("ruby"):  # ふりがな用のフォントは本文には使わない
            out.append(Vlw(book, i, info))
    out.sort(key=lambda f: (f.family, f.size))
    if not (out and getattr(book, "writing", "") == "vertical"):
        for size in BUILTIN_SIZES:
            out.append(Builtin(size))
        # 縦書き用の内蔵フォントがあれば（Kindle 版）、それを選ぶと縦書きになる
        for size in vertical_builtin_sizes():
            out.append(BuiltinVertical(size))
    return out


RUBY_BUILTIN = 12  # ふりがな用のフォントが無いときの内蔵フォント


def ruby_font(book, body, vertical):
    """ふりがなを描くフォント。描けなければ None。

    本に入っているふりがな用のフォントのうち、本文と同じ種類（本文が内蔵フォントなら
    どれでも）で、本文の半分の大きさにいちばん近いもの。入っている字形の向き（縦書き用か）が
    今の書き方と合わないものは使わない。無ければ内蔵の 12 ドット（縦書きは None）。
    """
    same_dir = vertical == (getattr(book, "writing", "") == "vertical")
    best = None
    if same_dir:
        want = body.size / 2
        for i, info in enumerate(getattr(book, "fonts", None) or []):
            if not info.get("ruby"):
                continue
            f = Vlw(book, i, info)
            if body.family != "内蔵" and f.family != body.family:
                continue
            if best is None or abs(f.size - want) < abs(best.size - want):
                best = f
    if best is None and not vertical:
        best = Builtin(RUBY_BUILTIN)
    return best


def pick(opts, key, default_size):
    """前に選んだもの（key）か、それに近いものを選ぶ。"""
    for f in opts:
        if f.key == key:
            return f
    family = None
    if key and key.startswith("vlw:"):
        family = key.split(":")[1]
    elif key and key.startswith("builtinv:"):
        family = "縦書き"
        try:
            default_size = int(key.split(":")[1])
        except ValueError:
            pass
    elif key and key.startswith("builtin:"):
        family = "内蔵"
        try:
            default_size = int(key.split(":")[1])
        except ValueError:
            pass
    same = [f for f in opts if f.family == family]
    if not same:
        # 同梱フォントがあればそれを、無ければ内蔵を使う
        same = [f for f in opts if not isinstance(f, Builtin)] or [f for f in opts if f.family == "内蔵"] or opts
        if same[0].family != "内蔵":
            same = [f for f in same if f.family == same[0].family]
    return min(same, key=lambda f: abs(f.size - default_size))


def step(opts, cur, d):
    """同じ種類で 1 段大きい（d=1）/ 小さい（d=-1）フォント。無ければ None。"""
    same = [f for f in opts if f.family == cur.family]
    same.sort(key=lambda f: f.size)
    i = same.index(cur) + d
    return same[i] if 0 <= i < len(same) else None
