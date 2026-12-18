# Kindle の画像セイバー: スリープ画面に、フォルダの画像を 1 枚ランダムに描く（1 回描いたら終わる）。
#
#   M5K_LOGICAL=720x960 M5K_NOINPUT=1 micropython picsaver.py <画像のフォルダ> [前に出した画像を覚えるファイル]
#
# picsaver.sh（powerd の goingToScreenSaver を待つ係）が、スクリーンセーバーに入るたびに呼ぶ。
# - 画像は JPEG・PNG・BMP（フォルダの直下だけ）。前回と同じものは続けて出さない
# - 縦横比を保って画面いっぱいに収め、余りは白。JPEG は libjpeg で画面の細かさ（1260x1680）そのままに描く。
#   PNG・BMP は 720x960 の座標で描く（少し粗い。写真は JPEG がおすすめ）
# - 描き終わり、画面の書き換えが終わってから終わる（その後 Kindle が眠る）
# 試験（M5K_SIM=1）では M5K_SHOTS に画面を PGM で書く。
import sys

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)

import os  # noqa: E402
import random  # noqa: E402
import time  # noqa: E402

import _lcd  # noqa: E402
import kindle  # noqa: E402
import M5  # noqa: E402

EXTS = (".jpg", ".jpeg", ".png", ".bmp")


def log(msg):
    print("picsaver: [%d] %s" % (time.time(), msg))


def pictures(d):
    out = []
    try:
        names = os.listdir(d)
    except OSError as e:
        log("%s: %s" % (d, e))
        return out
    for n in names:
        if n.startswith("."):  # mac の ._ ファイルなど
            continue
        if n.lower().endswith(EXTS):
            out.append(n)
    out.sort()
    return out


def choose(names, last_file):
    last = None
    if last_file:
        try:
            with open(last_file) as f:
                last = f.read().strip()
        except OSError:
            pass
    pool = [n for n in names if n != last] or names
    try:
        random.seed(time.time_ns())
    except AttributeError:
        random.seed(int(time.time() * 1000))
    name = pool[random.getrandbits(30) % len(pool)]
    if last_file:
        try:
            with open(last_file, "w") as f:
                f.write(name)
        except OSError:
            pass
    return name


def png_size(d):
    if len(d) >= 24 and d[12:16] == b"IHDR":
        return int.from_bytes(d[16:20], "big"), int.from_bytes(d[20:24], "big")
    return None


def bmp_size(d):
    if len(d) >= 26:
        return _s32(d[18:22]), abs(_s32(d[22:26]))  # 高さが負なら上から下に並んでいる
    return None


def _s32(b):
    v = int.from_bytes(b, "little")
    return v - (1 << 32) if v & 0x80000000 else v


def fit(iw, ih, W, H):
    """縦横比を保って W x H に収める (x, y, w, h)。"""
    if iw * H >= ih * W:
        w, h = W, max(1, ih * W // iw)
    else:
        w, h = max(1, iw * H // ih), H
    return (W - w) // 2, (H - h) // 2, w, h


def sprite_size():
    """スプライト（画面に出す絵、回転なし）のドット数。M5.py の _lcd.init と同じ決め方。"""
    fw, fh = (1264, 1680) if M5.SIM else kindle.fb_open()
    PW, PH = M5.LOGICAL
    if fw * PH >= fh * PW:
        return PW * fh // PH, fh
    return fw, PH * fw // PW


def clear_margins():
    """スプライトの外（左右の数ドット）を白くする（Kindle の絵が残らないように）。"""
    if M5.SIM:
        return
    w, h = kindle.fb_open()
    sw, _ = sprite_size()
    side = (w - sw) // 2
    if side <= 0:
        return
    white = bytes([255]) * (side * h)
    kindle.fb_blit(white, side, h, 0, 0)
    kindle.fb_blit(white, side, h, w - side, 0)
    kindle.fb_refresh(0, 0, side, h, "gc16")
    kindle.fb_refresh(w - side, 0, side, h, "gc16")


def draw(path):
    lcd = M5.Lcd
    lcd.setRotation(0)
    with open(path, "rb") as f:
        data = f.read()
    lcd.startWrite()
    lcd.fillScreen(0xFFFFFF)
    if data[:2] == b"\xff\xd8":
        SW, SH = sprite_size()
        _lcd.jpg_clear()
        # 画面より十分大きいものは、画面の大きさを下回らない範囲で 1/8 刻みに縮めながら展開する（速く、メモリも少ない）
        _, _, ow, oh = _lcd.jpg_load(1, data, SW, SH)
        x, y, w, h = fit(ow, oh, SW, SH)
        data = None
        _lcd.jpg_draw(1, 0, 0, ow, oh, x, y, w, h)
        _lcd.jpg_clear()
    else:
        size = png_size(data) if data[:4] == b"\x89PNG" else bmp_size(data) if data[:2] == b"BM" else None
        if not size or not size[0] or not size[1]:
            lcd.endWrite()
            raise ValueError("unknown image")
        W, H = lcd.width(), lcd.height()
        x, y, w, h = fit(size[0], size[1], W, H)
        if not lcd.drawImage(data, x, y, w, h, 0, 0, w / size[0], h / size[1]):
            log("drawImage failed")
    lcd._depth = 0
    lcd._show(True)  # 写真なので、ちらつかせてきれいに出す（GC16）


def settle():
    if not M5.SIM:
        kindle.fb_wait()
        return
    out = os.getenv("M5K_SHOTS")
    if out:
        w, h, data = _lcd.snapshot()
        with open("%s/picsaver.pgm" % out, "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (w, h))
            f.write(data)


def main():
    d = sys.argv[1].rstrip("/")
    last_file = sys.argv[2] if len(sys.argv) > 2 else None
    names = pictures(d)
    if not names:
        log("no pictures in %s" % d)
        return 2
    M5.begin()
    # 読めない画像があっても、ほかのものを試す（3 枚まで）
    for _ in range(3):
        name = choose(names, last_file)
        t0 = time.ticks_ms()
        try:
            draw(d + "/" + name)
        except Exception as e:  # noqa: BLE001
            sys.print_exception(e)
            log("%s: %s" % (name, e))
            if len(names) > 1:
                names = [n for n in names if n != name]
                continue
            return 1
        clear_margins()
        settle()
        log("drew %s in %d ms" % (name, time.ticks_diff(time.ticks_ms(), t0)))
        return 0
    return 1


sys.exit(main())
