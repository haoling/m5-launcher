# m5-launcher: 描画の小物
#
# 文字の切り詰め・折り返し、アイコン描画、電子ペーパーの更新モード切り替えなど。
# 文字幅は「今設定されているフォント」で測るので、呼ぶ前に setFont しておくこと。

import M5

_EPD_MODES = {"quality": 1, "text": 2, "fast": 3, "fastest": 4}

# 字の大きさ。全体の標準は TEXT、アプリ名やタイトルなどの見出しは LARGE。
# 実際のドット数は機種で変わる（_SIZES）。数字（12 / 16 / 24）を渡せばその大きさになる。
TEXT = "text"
LARGE = "large"
# Core2（320x240）は小さい字、Paper（540x960）は 24 ドット（見出しも 24 ドット。これより大きい日本語フォントは無い）
_SIZES = {False: {TEXT: 12, LARGE: 16}, True: {TEXT: 24, LARGE: 24}}
_FONTS = {12: "EFontJA12", 16: "EFontJA16", 24: "EFontJA24"}


def size(kind=TEXT):
    """字の大きさ（ドット）。kind は TEXT / LARGE か、ドット数そのもの。"""
    return _SIZES[is_epd()].get(kind, kind)


def font(kind=TEXT):
    """日本語フォント。12 / 16 ドットはファームで足したもの（firmware/fonts.sh）で、
    足していないファームでは EFontJA24 になる。"""
    fonts = M5.Lcd.FONTS
    return getattr(fonts, _FONTS.get(size(kind), "EFontJA24"), None) or fonts.EFontJA24


def font_h(f):
    """フォントの高さ（ドット）。"""
    return M5.Lcd.fontHeight(f)


def is_epd():
    try:
        return bool(M5.Lcd.isEPD())
    except Exception:  # noqa: BLE001
        return False


def epd_mode(name):
    """電子ペーパーの更新モードを切り替える。液晶では何もしない。"""
    if not is_epd():
        return
    modes = getattr(M5.Lcd, "EPDMode", None)
    value = getattr(modes, "EPD_" + name.upper(), None) if modes else None
    M5.Lcd.setEpdMode(value if value is not None else _EPD_MODES[name])


def fit(text, width, lcd=None):
    """幅に収まらなければ末尾を「…」にして切り詰める。lcd を渡すと、そのキャンバスのフォントで測る。"""
    lcd = lcd or M5.Lcd
    if lcd.textWidth(text) <= width:
        return text
    while text and lcd.textWidth(text + "…") > width:
        text = text[:-1]
    return text + "…"


def wrap(text, width, lcd=None):
    """幅に合わせて折り返した行のリストを返す（改行も尊重する）。lcd を渡すと、そのキャンバスのフォントで測る。"""
    lcd = lcd or M5.Lcd
    lines = []
    for para in text.split("\n"):
        cur = ""
        for ch in para:
            if lcd.textWidth(cur + ch) > width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur += ch
        lines.append(cur)
    return lines


def modal(text):
    """画面の真ん中に枠付きの箱を出し、文字を書く（今の画面の上に重ねる）。

    「触ると再起動する」場面で、触ってから再起動が終わるまでの間に何も変わらず、
    押せたのか分からなくなるのを防ぐために使う。電子ペーパーでは書き換えが終わるまで待つ。
    """
    lcd = M5.Lcd
    paper = is_epd()
    fg = 0x000000 if paper else 0xFFFFFF
    bg = 0xFFFFFF if paper else 0x000000
    w, h = lcd.width(), lcd.height()
    f = font(LARGE)
    lcd.setFont(f)
    lcd.setTextSize(1)
    pad = 24 if paper else 12
    border = 4 if paper else 2
    box_w = w * 4 // 5
    lines = wrap(str(text), box_w - pad * 2)
    lh = font_h(f) + (10 if paper else 4)
    box_h = lh * len(lines) + pad * 2
    x = (w - box_w) // 2
    y = (h - box_h) // 2
    epd_mode("fast")
    lcd.startWrite()
    try:
        r = 12 if paper else 6
        lcd.fillRoundRect(x, y, box_w, box_h, r, fg)
        lcd.fillRoundRect(x + border, y + border, box_w - border * 2, box_h - border * 2, r, bg)
        lcd.setTextColor(fg, bg)
        ty = y + pad
        for line in lines:
            lcd.drawCenterString(line, w // 2, ty)
            ty += lh
    finally:
        lcd.endWrite()
    if paper:
        # 書き換えが終わる前に再起動すると表示されないので待つ
        # （MicroPython からは waitDisplay() が呼べないので、時間で待つ）
        import time

        time.sleep_ms(800)


def load_icon(app):
    """アイコンの中身（bytes）を読む。読めなければ None。

    M5Paper / M5Core2 では microSD と画面が同じ SPI バスにつながっている。
    画面の startWrite() 中に microSD を読むとバスを取り合って止まるため、
    描き始める前にこの関数で読んでおき、draw_icon に data として渡すこと。
    """
    path = app["dir"] + "/" + app["icon"]
    try:
        with open(path, "rb") as f:
            return f.read()
    except Exception as e:  # noqa: BLE001
        print("icon:", path, e)
        return None


def draw_icon(app, x, y, size, fg, bg, data=False, lcd=None):
    """アプリのアイコンを描く。読めなければ頭文字の四角で代わりにする。

    data に load_icon() の結果を渡すと、ここではファイルを読まない。lcd を渡すと、そのキャンバスに描く。
    """
    lcd = lcd or M5.Lcd
    if data is False:
        data = load_icon(app)
    if data:
        try:
            # SD 上のファイルも確実に読めるよう、パスではなく中身を渡す
            lcd.drawImage(data, x, y, size, size)
            return
        except Exception as e:  # noqa: BLE001
            print("icon:", app["id"], e)
    lcd.fillRoundRect(x, y, size, size, size // 8, fg)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextSize(2)
    lcd.setTextColor(bg, fg)
    lcd.drawCenterString(app["name"][:1].upper(), x + size // 2, y + size // 2 - 24)
    lcd.setTextSize(1)


def arrow(cx, cy, size, left, color):
    """左右の三角形を描く。日本語フォントに ◀ ▶ の字形が無いため図形で描く。"""
    half = size // 2
    if left:
        M5.Lcd.fillTriangle(cx - half, cy, cx + half, cy - half, cx + half, cy + half, color)
    else:
        M5.Lcd.fillTriangle(cx + half, cy, cx - half, cy - half, cx - half, cy + half, color)


def clock_glyph(cx, cy, r, t, fg, bg, lcd=None):
    """時計の絵（輪と 2 本の針。10 時 10 分くらい）。電源ボタンの代わり（時計セイバーモード）に使う。"""
    lcd = lcd or M5.Lcd
    lcd.fillCircle(cx, cy, r, fg)  # 輪
    lcd.fillCircle(cx, cy, r - t, bg)
    # 長針（2 時の向き）と短針（10 時の向き）。太さ t の線を少しずらして重ねる
    for d in range(t):
        o = d - t // 2
        lcd.drawLine(cx, cy + o, cx + r * 65 // 100, cy - r * 37 // 100 + o, fg)
        lcd.drawLine(cx, cy + o, cx - r * 43 // 100, cy - r * 25 // 100 + o, fg)
    lcd.fillCircle(cx, cy, t, fg)  # 軸


_saver = None  # 時計セイバーモードなら True（電源ボタンを時計の絵にする）。一度だけ NVS を読む


def saver_on():
    """時計セイバーモード（電源ボタンの代わりに時計を起動する）なら True。"""
    global _saver
    if _saver is None:
        from . import core

        _saver = core.saver() is not None
    return _saver


def power_button(x, y, w, h, fg=0x000000, bg=0xFFFFFF):
    """電源ボタン（枠と電源の絵。フォントに ⏻ が無いので図形で描く）。触ったら launcher.power_off() を呼ぶ。

    時計セイバーモードの間は時計の絵にする（触ると電源を切る代わりに時計を起動する）。
    """
    lcd = M5.Lcd
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    cx = x + w // 2
    cy = y + h // 2 + 2
    r = min(14, (min(w, h) - 16) // 2)
    if saver_on():
        clock_glyph(cx, cy - 2, r + 2, 3, fg, bg)
        return
    lcd.fillCircle(cx, cy, r, fg)  # 輪
    lcd.fillCircle(cx, cy, r - 3, bg)
    lcd.fillRect(cx - r * 3 // 7, cy - r - 1, r * 6 // 7, r, bg)  # 輪の上を切り欠く
    lcd.fillRect(cx - 1, cy - r - 4, 3, r + 2, fg)  # 縦棒


def sparkle_glyph(cx, cy, r, fg, lcd=None):
    """キラキラの絵（大きい 4 本足の星と、右上に小さい星）。「画面をきれいにする」ボタンに使う。"""
    lcd = lcd or M5.Lcd

    def star(x, y, s):
        w = max(3, s // 3)  # 足の付け根の太さ
        lcd.fillTriangle(x, y - s, x - w, y, x + w, y, fg)
        lcd.fillTriangle(x, y + s, x - w, y, x + w, y, fg)
        lcd.fillTriangle(x - s, y, x, y - w, x, y + w, fg)
        lcd.fillTriangle(x + s, y, x, y - w, x, y + w, fg)

    star(cx - r // 5, cy + r // 5, r * 4 // 5)
    star(cx + r * 3 // 5, cy - r * 3 // 5, r * 2 // 5)


CLEAN_W = 64  # 「画面をきれいにする」ボタンの幅の目安（Paper）


def clean_button(x, y, w, h, fg=0x000000, bg=0xFFFFFF):
    """「画面をきれいにする」ボタン（枠とキラキラの絵）。触ったら launcher.clean_screen() を呼ぶ。"""
    lcd = M5.Lcd
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    lcd.drawRoundRect(x + 2, y + 2, w - 4, h - 4, 10, fg)
    r = min(w, h) * 3 // 8
    sparkle_glyph(x + w // 2, y + h // 2, r, fg)


def flash():
    """電子ペーパーの画面全体を黒→白の順に、いちばんきれいなモードで塗り直す（残像を消す）。

    塗った後は真っ白なので、呼んだ側が描き直すこと。液晶では何もしない。
    同じ startWrite() の中で塗ると 1 回の書き換えにまとめられてしまうので、色ごとに endWrite() する。
    前の書き換えと重なる所を書くときは、M5GFX が終わるのを待ってくれる（quality モード）。
    """
    if not is_epd():
        return
    lcd = M5.Lcd
    epd_mode("quality")
    for color in (0x000000, 0xFFFFFF):
        lcd.startWrite()
        try:
            lcd.fillScreen(color)
        finally:
            lcd.endWrite()


def battery():
    """電池残量（%）。取れなければ None。"""
    try:
        v = M5.Power.getBatteryLevel()
        return v if 0 <= v <= 100 else None
    except Exception:  # noqa: BLE001
        return None
