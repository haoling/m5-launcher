# リーダー: 文字コードの判別と、UTF-8 への変換
#
# MicroPython には UTF-8 以外の文字コードが無いので、Shift_JIS（CP932）と
# UTF-16 は自前で UTF-8 に直す。Shift_JIS の表は sjis.bin（tools/make_sjis_table.py で作る）。

try:
    import micropython

    native = micropython.native
except (ImportError, AttributeError):  # CPython（テスト用）

    def native(f):
        return f


_SJIS = None


def _sjis_table():
    global _SJIS
    if _SJIS is None:
        with open("sjis.bin", "rb") as f:
            _SJIS = f.read()
    return _SJIS


@native
def _put(out, cp):
    """符号位置 cp を UTF-8 にして out（bytearray）に足す。"""
    if cp < 0x80:
        out.append(cp)
    elif cp < 0x800:
        out.append(0xC0 | (cp >> 6))
        out.append(0x80 | (cp & 0x3F))
    elif cp < 0x10000:
        out.append(0xE0 | (cp >> 12))
        out.append(0x80 | ((cp >> 6) & 0x3F))
        out.append(0x80 | (cp & 0x3F))
    else:
        out.append(0xF0 | (cp >> 18))
        out.append(0x80 | ((cp >> 12) & 0x3F))
        out.append(0x80 | ((cp >> 6) & 0x3F))
        out.append(0x80 | (cp & 0x3F))


@native
def _sjis_loop(data, table, out):
    n = len(data)
    i = 0
    while i < n:
        b = data[i]
        if b < 0x80:
            out.append(b)
            i += 1
        elif 0xA1 <= b <= 0xDF:  # 半角カナ
            _put(out, 0xFF61 + b - 0xA1)
            i += 1
        elif i + 1 < n and (0x81 <= b <= 0x9F or 0xE0 <= b <= 0xFC):
            t = data[i + 1]
            cp = 0
            if 0x40 <= t <= 0xFC:
                lead = b - 0x81 if b <= 0x9F else b - 0xE0 + 31
                k = (lead * 189 + t - 0x40) * 2
                cp = (table[k] << 8) | table[k + 1]
            _put(out, cp if cp else 0x3013)  # 読めない字は〓
            i += 2
        else:
            i += 1


def from_sjis(data):
    out = bytearray()
    _sjis_loop(data, _sjis_table(), out)
    return out


@native
def _utf16_loop(data, start, big, out):
    n = len(data) - 1
    i = start
    while i < n:
        if big:
            u = (data[i] << 8) | data[i + 1]
        else:
            u = data[i] | (data[i + 1] << 8)
        i += 2
        if 0xD800 <= u < 0xDC00 and i < n:
            if big:
                v = (data[i] << 8) | data[i + 1]
            else:
                v = data[i] | (data[i + 1] << 8)
            if 0xDC00 <= v < 0xE000:
                u = 0x10000 + ((u - 0xD800) << 10) + (v - 0xDC00)
                i += 2
        _put(out, u)


def from_utf16(data, big=True, start=0):
    out = bytearray()
    _utf16_loop(data, start, big, out)
    return out


@native
def utf8_ok(data, n):
    """先頭 n バイトが UTF-8 として正しいか（途中で切れた最後の字は不問）。"""
    i = 0
    if n > len(data):
        n = len(data)
    while i < n:
        b = data[i]
        if b < 0x80:
            i += 1
            continue
        if 0xC2 <= b <= 0xDF:
            k = 1
        elif 0xE0 <= b <= 0xEF:
            k = 2
        elif 0xF0 <= b <= 0xF4:
            k = 3
        else:
            return False
        if i + k >= n:
            return True
        j = 1
        while j <= k:
            if data[i + j] & 0xC0 != 0x80:
                return False
            j += 1
        i += k + 1
    return True


def to_utf8(data):
    """テキストファイルの中身を UTF-8 にする。(UTF-8 の bytes, 文字コード名) を返す。"""
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:], "UTF-8"
    if data[:2] == b"\xff\xfe":
        return from_utf16(data, False, 2), "UTF-16"
    if data[:2] == b"\xfe\xff":
        return from_utf16(data, True, 2), "UTF-16"
    if utf8_ok(data, 65536):
        return data, "UTF-8"
    return from_sjis(data), "Shift_JIS"


def utf16be_str(data):
    """UTF-16BE のバイト列を str にする（PDF の文字列など）。"""
    return bytes(from_utf16(data, True, 0)).decode()


def sjis_str(data):
    return bytes(from_sjis(data)).decode()
