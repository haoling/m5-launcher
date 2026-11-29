# リーダー: 画像の大きさを調べて、画面に合わせて描く
#
# 描くのは M5GFX（drawImage）で、JPEG / PNG / BMP に対応する。
# プログレッシブ JPEG は M5GFX が描けないので、先に見分けて知らせる。

import struct

import M5

EXTS = ("jpg", "jpeg", "png", "bmp")


def is_image_name(name):
    return name.rsplit(".", 1)[-1].lower() in EXTS if "." in name else False


def info(data):
    """(種類, 幅, 高さ) を返す。分からなければ種類は None。"""
    if data[:2] == b"\xff\xd8":
        return _jpeg(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return "png", w, h
    if data[:2] == b"BM":
        w, h = struct.unpack("<ii", data[18:26])
        return "bmp", w, abs(h)
    return None, 0, 0


def _jpeg(data):
    i = 2
    n = len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        (seg,) = struct.unpack(">H", data[i + 2 : i + 4])
        if m in (0xC0, 0xC1, 0xC2, 0xC3):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return ("jpeg-progressive" if m == 0xC2 else "jpeg"), w, h
        i += 2 + seg
    return "jpeg", 0, 0


def problem(data):
    """描けない画像なら理由を、描けるなら None を返す。"""
    if not data:
        return "画像が読めませんでした"
    kind, w, h = info(data)
    if kind is None:
        return "対応していない画像形式です"
    if kind == "jpeg-progressive":
        return "プログレッシブ JPEG は表示できません"
    return None


def draw(data, x, y, w, h):
    """画像を (x, y, w, h) の枠に収まるよう縦横比を保って拡大・縮小し、真ん中に描く。

    microSD と画面は同じ SPI バスなので、data は描き始める前に読んでおくこと。
    """
    kind, iw, ih = info(data)
    lcd = M5.Lcd
    if iw <= 0 or ih <= 0:
        lcd.drawImage(data, x, y, w, h, 0, 0, 0.0, 0.0)  # 大きさ不明なら M5GFX に合わせてもらう
        return
    s = min(w / iw, h / ih)
    dw = int(iw * s)
    dh = int(ih * s)
    lcd.drawImage(data, x + (w - dw) // 2, y + (h - dh) // 2, dw, dh, 0, 0, s, s)
