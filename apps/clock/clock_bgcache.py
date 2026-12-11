# 時計: 背景画像の縮小キャッシュ（1 回目の描画を速くする）
#
# 時計を始めたときの 1 回目（face.render の quick）は、背景を縦横 1/QUICK_BG_DIV に間引いて読み、
# 拡大して描く。元の 540x960 の JPEG を 1/2 に間引いて読んでも 0.7 秒かかるが、はじめから 270x480 の
# JPEG なら 0.18 秒、135x240 なら 0.06 秒で読める（M5Paper で計った）。そこで、背景を一度だけ間引いて読み、
# 小さい JPEG（グレースケール）にして microSD に残しておく。
#
# 画素を取り出すのに、ファームのキャンバスの getBuffer()（firmware/canvas-zoom.sh）を使う。
# 無いファームでは作らない（今までどおり元の画像を間引いて読む）。
# JPEG にするのは Python（下の encode）。遅くてよい（背景ごとに一度だけ。数秒〜十数秒）。
#
# キャッシュは /sd/config/clock_cache/ に、元のファイルの名前・大きさ・更新時刻と向き・倍率を
# 名前に入れて置く。元の画像を差し替えると名前が変わるので、古いものは作るときに消す。
#
# microSD は画面と同じ SPI バスなので、ここの関数は画面の書き込み中に呼ばないこと。

import os

import M5

try:
    import micropython

    native = micropython.native
except (ImportError, AttributeError):  # パソコンで試すとき

    def native(f):
        return f


DIR = "/sd/config/clock_cache"
_SAFE = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
QUALITY = 85


def _stem(image):
    name = image.rsplit("/", 1)[-1]
    if "." in name:
        name = name.rsplit(".", 1)[0]  # 拡張子は付けない（キャッシュの名前の「.」は .jpg の 1 つだけにする）
    # MicroPython の str には isalnum が無いので、使える字を並べて見る
    return "".join(c if c in _SAFE else "_" for c in name)


def path(image, land, div):
    """image のキャッシュのパス。元の画像が無ければ None。"""
    try:
        st = os.stat(image)
    except OSError:
        return None
    return "%s/%s_%d_%d_%s%d.jpg" % (DIR, _stem(image), st[6], st[8], "l" if land else "p", div)


def lookup(image, land, div):
    """作ってあるキャッシュのパス。無ければ None。"""
    if not image:
        return None
    p = path(image, land, div)
    if p is None:
        return None
    try:
        os.stat(p)
        return p
    except OSError:
        return None


def can_build():
    try:
        g = M5.Lcd.newCanvas(1, 1, 16, True)
    except Exception:  # noqa: BLE001
        return False
    ok = hasattr(g, "getBuffer")
    g.delete()
    return ok


def _big_endian():
    """キャンバスの 16 ビットの画素が上位バイトから並んでいるか（M5GFX はふつうそう）。"""
    g = M5.Lcd.newCanvas(1, 1, 16, True)
    try:
        g.fillRect(0, 0, 1, 1, 0x0000FF)  # 青 → RGB565 で 0x001F
        b = g.getBuffer()
        return not (b[0] == 0x1F and b[1] == 0x00)
    finally:
        g.delete()


def build(image, land, div, feed=None, log=print):
    """image を縦横 1/div に間引いて読み、キャッシュの JPEG を作る。作ったパスを返す（作れなければ None）。

    feed は時間がかかる間に時々呼ぶ関数（ウォッチドッグ用）。
    """
    import time

    out = path(image, land, div)
    if out is None or not can_build():
        return None
    w, h = (960, 540) if land else (540, 960)
    w //= div
    h //= div
    t = time.ticks_ms()
    g = M5.Lcd.newCanvas(w, h, 16, True)
    try:
        if g.width() != w or g.height() != h:
            return None
        g.fillRect(0, 0, w, h, 0xFFFFFF)
        g.drawImage(image, 0, 0, w, h, 0, 0, 1 / div, 1 / div)
        buf = g.getBuffer()
    finally:
        g.delete()
    if buf is None or len(buf) < w * h * 2:
        return None
    gray = bytearray(w * h)
    _to_gray(buf, gray, w * h, 1 if _big_endian() else 0)
    buf = None
    log("bgcache: decoded %d ms" % time.ticks_diff(time.ticks_ms(), t))
    t = time.ticks_ms()
    data = encode(gray, w, h, QUALITY, feed)
    log("bgcache: encoded %d B %d ms" % (len(data), time.ticks_diff(time.ticks_ms(), t)))
    try:
        os.mkdir(DIR)
    except OSError:
        pass
    # 同じ画像の古いキャッシュ（差し替える前のもの）は消す
    # 前の版は「元の名前（拡張子付き）-大きさ-…」だった
    stem = _stem(image)
    try:
        for name in os.listdir(DIR):
            if (name.startswith(stem + "_") or name.startswith(stem + ".")) and DIR + "/" + name != out:
                try:
                    os.remove(DIR + "/" + name)
                except OSError:
                    pass
    except OSError:
        pass
    tmp = out + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    try:
        os.remove(out)
    except OSError:
        pass
    os.rename(tmp, out)
    return out


@native
def _to_gray(src, dst, n, big):
    hi_at = 0 if big else 1
    lo_at = 1 - hi_at
    j = 0
    for i in range(n):
        hi = src[j + hi_at]
        lo = src[j + lo_at]
        j += 2
        r = hi >> 3
        g = ((hi & 7) << 3) | (lo >> 5)
        b = lo & 31
        # 0〜255 にして 0.299R + 0.587G + 0.114B（整数で）
        dst[i] = (r * 630 + g * 608 + b * 240) >> 8


# ---------------------------------------------------------------- JPEG（グレースケール、ベースライン）

_ZIGZAG = bytes((
    0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5,
    12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
    35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51,
    58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63,
))

# JPEG の規格の付録 K の輝度の量子化表（自然な並び）
_LUMA_Q = (
    16, 11, 10, 16, 24, 40, 51, 61,
    12, 12, 14, 19, 26, 58, 60, 55,
    14, 13, 16, 24, 40, 57, 69, 56,
    14, 17, 22, 29, 51, 87, 80, 62,
    18, 22, 37, 56, 68, 109, 103, 77,
    24, 35, 55, 64, 81, 104, 113, 92,
    49, 64, 78, 87, 103, 121, 120, 101,
    72, 92, 95, 98, 112, 100, 103, 99,
)

# 付録 K の輝度のハフマン表（DC と AC）
_DC_BITS = (0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0)
_DC_VALS = bytes(range(12))
_AC_BITS = (0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D)
_AC_VALS = bytes((
    0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07,
    0x22, 0x71, 0x14, 0x32, 0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0,
    0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28,
    0x29, 0x2A, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39, 0x3A, 0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49,
    0x4A, 0x53, 0x54, 0x55, 0x56, 0x57, 0x58, 0x59, 0x5A, 0x63, 0x64, 0x65, 0x66, 0x67, 0x68, 0x69,
    0x6A, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89,
    0x8A, 0x92, 0x93, 0x94, 0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0xA2, 0xA3, 0xA4, 0xA5, 0xA6, 0xA7,
    0xA8, 0xA9, 0xAA, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6, 0xB7, 0xB8, 0xB9, 0xBA, 0xC2, 0xC3, 0xC4, 0xC5,
    0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xD2, 0xD3, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8, 0xD9, 0xDA, 0xE1, 0xE2,
    0xE3, 0xE4, 0xE5, 0xE6, 0xE7, 0xE8, 0xE9, 0xEA, 0xF1, 0xF2, 0xF3, 0xF4, 0xF5, 0xF6, 0xF7, 0xF8,
    0xF9, 0xFA,
))


def _huff_table(bits, vals):
    """値 -> (符号, 長さ) の表（256 個。無い値は長さ 0）。"""
    code_of = [0] * 256
    len_of = bytearray(256)
    code = 0
    k = 0
    for n in range(16):
        for _ in range(bits[n]):
            v = vals[k]
            code_of[v] = code
            len_of[v] = n + 1
            code += 1
            k += 1
        code <<= 1
    return code_of, len_of


def _quant(quality):
    q = max(1, min(100, quality))
    scale = 5000 // q if q < 50 else 200 - q * 2
    return bytes(max(1, min(255, (v * scale + 50) // 100)) for v in _LUMA_Q)


def encode(gray, w, h, quality=QUALITY, feed=None):
    """8 ビットのグレースケールの画素（w x h、左上から行ごと）を、ベースラインの JPEG の bytes にする。"""
    qt = _quant(quality)
    dc_code, dc_len = _huff_table(_DC_BITS, _DC_VALS)
    ac_code, ac_len = _huff_table(_AC_BITS, _AC_VALS)

    out = bytearray()
    out += b"\xff\xd8"  # SOI
    out += b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"  # APP0
    out += b"\xff\xdb\x00\x43\x00" + bytes(qt[_ZIGZAG[i]] for i in range(64))  # DQT
    out += b"\xff\xc0\x00\x0b\x08" + bytes((h >> 8, h & 255, w >> 8, w & 255)) + b"\x01\x01\x11\x00"  # SOF0
    for cls, bits, vals in ((0x00, _DC_BITS, _DC_VALS), (0x10, _AC_BITS, _AC_VALS)):  # DHT
        n = 3 + 16 + len(vals)
        out += b"\xff\xc4" + bytes((n >> 8, n & 255, cls)) + bytes(bits) + vals
    out += b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00"  # SOS

    # 量子化の割り算は、DCT の出力（8 倍になっている）と合わせて逆数の掛け算にする
    recip = [(1 << 16) // (q * 8) for q in qt]
    blk = [0] * 64
    zz = [0] * 64
    bw = BitWriter(out)
    pred = 0
    rows = 0
    for by in range(0, h, 8):
        for bx in range(0, w, 8):
            _load_block(gray, w, h, bx, by, blk)
            _fdct(blk)
            _zigzag_quant(blk, zz, recip)
            diff = zz[0] - pred
            pred = zz[0]
            _put_block(bw, diff, zz, dc_code, dc_len, ac_code, ac_len)
        rows += 1
        if feed is not None and rows % 8 == 0:
            feed()
    bw.flush()
    out += b"\xff\xd9"  # EOI
    return out


@native
def _load_block(gray, w, h, bx, by, blk):
    """(bx, by) からの 8x8 を blk に入れる（-128 して）。はみ出したところは端の画素を繰り返す。"""
    k = 0
    for y in range(8):
        yy = by + y
        if yy >= h:
            yy = h - 1
        row = yy * w
        for x in range(8):
            xx = bx + x
            if xx >= w:
                xx = w - 1
            blk[k] = gray[row + xx] - 128
            k += 1


# libjpeg の jfdctint.c（精度の良い整数の DCT）。出力は本来の 8 倍

@native
def _fdct(d):
    # 行
    for r in range(0, 64, 8):
        t0 = d[r] + d[r + 7]
        t7 = d[r] - d[r + 7]
        t1 = d[r + 1] + d[r + 6]
        t6 = d[r + 1] - d[r + 6]
        t2 = d[r + 2] + d[r + 5]
        t5 = d[r + 2] - d[r + 5]
        t3 = d[r + 3] + d[r + 4]
        t4 = d[r + 3] - d[r + 4]
        t10 = t0 + t3
        t13 = t0 - t3
        t11 = t1 + t2
        t12 = t1 - t2
        d[r] = (t10 + t11) << 2
        d[r + 4] = (t10 - t11) << 2
        z1 = (t12 + t13) * 4433
        d[r + 2] = (z1 + t13 * 6270 + 1024) >> 11
        d[r + 6] = (z1 - t12 * 15137 + 1024) >> 11
        z1 = t4 + t7
        z2 = t5 + t6
        z3 = t4 + t6
        z4 = t5 + t7
        z5 = (z3 + z4) * 9633
        t4 = t4 * 2446
        t5 = t5 * 16819
        t6 = t6 * 25172
        t7 = t7 * 12299
        z1 = z1 * -7373
        z2 = z2 * -20995
        z3 = z3 * -16069 + z5
        z4 = z4 * -3196 + z5
        d[r + 7] = (t4 + z1 + z3 + 1024) >> 11
        d[r + 5] = (t5 + z2 + z4 + 1024) >> 11
        d[r + 3] = (t6 + z2 + z3 + 1024) >> 11
        d[r + 1] = (t7 + z1 + z4 + 1024) >> 11
    # 列
    for c in range(8):
        t0 = d[c] + d[c + 56]
        t7 = d[c] - d[c + 56]
        t1 = d[c + 8] + d[c + 48]
        t6 = d[c + 8] - d[c + 48]
        t2 = d[c + 16] + d[c + 40]
        t5 = d[c + 16] - d[c + 40]
        t3 = d[c + 24] + d[c + 32]
        t4 = d[c + 24] - d[c + 32]
        t10 = t0 + t3
        t13 = t0 - t3
        t11 = t1 + t2
        t12 = t1 - t2
        d[c] = (t10 + t11 + 2) >> 2
        d[c + 32] = (t10 - t11 + 2) >> 2
        z1 = (t12 + t13) * 4433
        d[c + 16] = (z1 + t13 * 6270 + 16384) >> 15
        d[c + 48] = (z1 - t12 * 15137 + 16384) >> 15
        z1 = t4 + t7
        z2 = t5 + t6
        z3 = t4 + t6
        z4 = t5 + t7
        z5 = (z3 + z4) * 9633
        t4 = t4 * 2446
        t5 = t5 * 16819
        t6 = t6 * 25172
        t7 = t7 * 12299
        z1 = z1 * -7373
        z2 = z2 * -20995
        z3 = z3 * -16069 + z5
        z4 = z4 * -3196 + z5
        d[c + 56] = (t4 + z1 + z3 + 16384) >> 15
        d[c + 40] = (t5 + z2 + z4 + 16384) >> 15
        d[c + 24] = (t6 + z2 + z3 + 16384) >> 15
        d[c + 8] = (t7 + z1 + z4 + 16384) >> 15


@native
def _zigzag_quant(blk, zz, recip):
    for i in range(64):
        k = _ZIGZAG[i]
        v = blk[k]
        r = recip[k]
        if v < 0:
            zz[i] = -((-v * r + 32768) >> 16)
        else:
            zz[i] = (v * r + 32768) >> 16


def _nbits(v):
    if v < 0:
        v = -v
    n = 0
    while v:
        n += 1
        v >>= 1
    return n


def _put_block(bw, diff, zz, dc_code, dc_len, ac_code, ac_len):
    n = _nbits(diff)
    bw.put(dc_code[n], dc_len[n])
    if n:
        bw.put(diff if diff > 0 else diff + (1 << n) - 1, n)
    run = 0
    for i in range(1, 64):
        v = zz[i]
        if v == 0:
            run += 1
            continue
        while run > 15:
            bw.put(ac_code[0xF0], ac_len[0xF0])
            run -= 16
        n = _nbits(v)
        s = (run << 4) | n
        bw.put(ac_code[s], ac_len[s])
        bw.put(v if v > 0 else v + (1 << n) - 1, n)
        run = 0
    if run:
        bw.put(ac_code[0], ac_len[0])  # EOB


class BitWriter:
    def __init__(self, out):
        self.out = out
        self.acc = 0
        self.n = 0

    def put(self, code, length):
        self.acc = (self.acc << length) | (code & ((1 << length) - 1))
        self.n += length
        while self.n >= 8:
            self.n -= 8
            b = (self.acc >> self.n) & 0xFF
            self.out.append(b)
            if b == 0xFF:
                self.out.append(0)
        self.acc &= (1 << self.n) - 1

    def flush(self):
        if self.n:
            self.put((1 << (8 - self.n)) - 1, 8 - self.n)  # 残りは 1 で埋める
