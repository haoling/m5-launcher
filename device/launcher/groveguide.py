# m5-launcher: Grove ログのつなぎ方の画面（本体情報アプリと Grove ログアプリが使う）
#
# 画面 1 枚を使って、本体のどこの口（Port A）につなぐかを図で示し、つなぐ前に 5V と GND の
# 間の電圧を測るよう注意を出す。
#   - switch_page(): 本体情報の「Grove ログ」のページ。送信をオン / オフする
#   - confirm_receive(): Grove ログアプリを起動したときに毎回出す。「受信を始める」で進む
#
# 図は画面を正面から見た向き。PORTS は本体の外形を 0〜1 にしたときの口の位置で、
# (辺, 辺に沿った位置 0〜1, 名前, つなぐ口か)。辺は "left" / "right" / "top" / "bottom"。

import time

import M5
from . import gfx

PORTS = {
    # Core2: 左の側面の下寄りに赤い Port A（左の側面には上から電源ボタン・USB・Port A）
    "core2": [("left", 0.80, "Port A", True)],
    # Paper: 下の辺の右寄りに Port A（左寄りは USB）、左の辺に Port C（上）と Port B（下）
    "paper": [
        ("bottom", 0.80, "Port A", True),
        ("left", 0.62, "C", False),
        ("left", 0.80, "B", False),
    ],
}
# 図の中の目印（向きが分かるように）。(辺, 位置, 名前)
MARKS = {
    "core2": [("left", 0.22, "電源"), ("left", 0.5, "USB")],
    # Paper: 右の辺の上下の真ん中にダイヤル、ダイヤルと下の辺の中ほどに microSD
    "paper": [("right", 0.5, "ダイヤル"), ("right", 0.75, "microSD"), ("bottom", 0.20, "USB")],
}
# 本体の外形の縦横比（幅 / 高さ）
ASPECT = {"core2": 54 / 54, "paper": 67 / 118}

lcd = M5.Lcd
PAPER = gfx.is_epd()
W = lcd.width()
H = lcd.height()
BLACK = 0x000000
WHITE = 0xFFFFFF
FG = BLACK if PAPER else WHITE
BG = WHITE if PAPER else BLACK
GRAY = 0x808080 if PAPER else 0x606060
WARN_BG = BLACK if PAPER else 0xC00000
ACCENT = BLACK if PAPER else 0xF03030  # つなぐ口（Port A は赤い口）


def _text_rows(text, width, font):
    lcd.setFont(font)
    return gfx.wrap(text, width)


def _draw_lines(text, x, y, width, font, fg, bg, gap=2):
    """折り返して描き、描き終えた下の y を返す。"""
    lcd.setFont(font)
    lcd.setTextColor(fg, bg)
    h = gfx.font_h(font) + gap
    for row in _text_rows(text, width, font):
        lcd.drawString(row, x, y)
        y += h
    return y


def _edge_point(bx, by, bw, bh, side, pos):
    if side == "left":
        return bx, by + int(bh * pos)
    if side == "right":
        return bx + bw, by + int(bh * pos)
    if side == "top":
        return bx + int(bw * pos), by
    return bx + int(bw * pos), by + bh


def _draw_device(dev, x, y, w, h, small):
    """本体の正面の図と口の位置を、(x, y, w, h) の中に描く。"""
    font = gfx.font()
    lcd.setFont(font)
    label_h = gfx.font_h(font) + 4
    # 口の名前を外側に書くので、辺ごとに名前の幅（高さ）と口の出っ張りの分の余白を取る
    pad = {"left": 0, "right": 0, "top": 0, "bottom": 0}
    items = [(sd, _name(n, t, small)) for sd, _, n, t in PORTS.get(dev, [])]
    items += [(sd, n) for sd, _, n in MARKS.get(dev, [])]
    for side, name in items:
        need = (lcd.textWidth(name) if side in ("left", "right") else label_h) + 22
        pad[side] = max(pad[side], need)
    room_w = w - pad["left"] - pad["right"]
    room_h = h - pad["top"] - pad["bottom"]
    aspect = ASPECT.get(dev, 1)
    bw = min(room_w, int(room_h * aspect))
    bh = int(bw / aspect)
    bx = x + pad["left"] + (room_w - bw) // 2
    by = y + pad["top"] + (room_h - bh) // 2
    r = max(4, bw // 12)
    lcd.fillRoundRect(bx, by, bw, bh, r, GRAY)
    lcd.drawRoundRect(bx, by, bw, bh, r, FG)
    # 画面
    m = max(4, bw // 10)
    sw = bw - 2 * m
    sh = int(sw * (3 / 4 if dev == "core2" else 16 / 9))
    sh = min(sh, bh - 2 * m)
    lcd.fillRect(bx + m, by + m, sw, sh, BG)
    lcd.drawRect(bx + m, by + m, sw, sh, FG)
    lcd.setFont(font)
    lcd.setTextColor(FG, BG)
    lcd.drawCenterString("画面", bx + bw // 2, by + m + sh // 2 - gfx.font_h(font) // 2)
    if dev == "core2":
        # 画面の下の A / B / C（触る場所）
        cy = by + m + sh + (bh - m - sh) // 2
        for i in range(3):
            lcd.fillCircle(bx + m + sw * (2 * i + 1) // 6, cy, max(2, bw // 40), FG)

    lcd.setTextColor(FG, BG)
    for side, pos, name in MARKS.get(dev, []):
        px, py = _edge_point(bx, by, bw, bh, side, pos)
        _port(px, py, side, max(6, bw // 14), FG, False)
        _label(px, py, side, name, font, GRAY)

    for side, pos, name, target in PORTS.get(dev, []):
        px, py = _edge_point(bx, by, bw, bh, side, pos)
        size = max(10, bw // 7)
        _port(px, py, side, size, ACCENT if target else FG, target)
        _label(px, py, side, _name(name, target, small), font, ACCENT if target else FG)


def _name(name, target, small):
    return name + ("（ここ）" if target and not small else "")


def _port(px, py, side, size, color, filled):
    """辺の上の口を、外へ少し出した四角で描く。"""
    t = max(4, size // 2)
    if side in ("left", "right"):
        rx = px - t if side == "left" else px
        rect = (rx, py - size // 2, t, size)
    else:
        ry = py - t if side == "top" else py
        rect = (px - size // 2, ry, size, t)
    if filled:
        lcd.fillRect(*rect, color)
    lcd.drawRect(*rect, color)


def _label(px, py, side, text, font, color):
    lcd.setFont(font)
    lcd.setTextColor(color, BG)
    fh = gfx.font_h(font)
    tw = lcd.textWidth(text)
    gap = 18  # 口の出っ張りより外に書く
    if side == "left":
        lcd.drawString(text, max(0, px - gap - tw), py - fh // 2)
    elif side == "right":
        lcd.drawString(text, min(W - tw, px + gap), py - fh // 2)
    elif side == "top":
        lcd.drawString(text, px - tw // 2, py - gap - fh)
    else:
        lcd.drawString(text, max(0, min(W - tw, px - tw // 2)), py + gap)


# ---------------------------------------------------------------- ページ


def _texts(dev, role):
    """(説明, 注意) の文。role は "send"（送る端末）/ "recv"（受ける端末）。"""
    port = "左の側面の Port A（赤い口）" if dev == "core2" else "下の辺の右寄り（USB の反対側）の Port A"
    if role == "send":
        other, other_do = "受ける端末", "「Grove ログ」アプリを起動します"
        when, other_state = "オンにしたら、", "受ける端末は Grove ログアプリを起動した状態で"
        other_short, other_state_short = "「Grove ログ」アプリを起動する", "受ける端末は Grove ログアプリを起動して"
    else:
        other, other_do = "送る端末", "本体情報の「Grove ログ」のページで送信をオンにします"
        when, other_state = "この端末の Port A の 5V は今止めています。", "送る端末は送信をオンにした状態で"
        other_short, other_state_short = "本体情報で送信をオンにする", "送る端末は送信をオンにして"
    if PAPER:
        explain = (
            "Grove ケーブルで %s と、%sの Port A をつなぎます。%sでは%s。"
            "ケーブルは 4 本ともそのままでかまいません。" % (port, other, other, other_do)
        )
        warn = (
            "注意: %sケーブルをつなぐ前に、両方の端末で Port A の"
            " 5V（赤の線）と GND（黒の線）の間をテスターで測り、0V 近くになっていることを"
            "確かめてください（%s）。"
            "5V が出ていると、片方からもう片方へ電気が流れ込むおそれがあります。" % (when, other_state)
        )
    else:
        explain = "%s を、%sの Port A とつなぐ（4 本そのままで可）。%sでは%s。" % (
            port, other, other, other_short)
        warn = (
            "注意: つなぐ前に両方の端末で Port A の 5V（赤）と"
            " GND（黒）の間を測り、0V 近くか確かめること（%s）。" % other_state_short
        )
    return explain, warn


class Page:
    def __init__(self, dev, title, role):
        self.dev = dev
        self.title = title
        self.role = role
        self.button = None  # ボタンの (x, y, w, h)

    def draw(self, label, hint):
        """label はボタンの (文字, 入りきれば足す文字, 塗りつぶすか)。"""
        dev = self.dev
        gfx.epd_mode("quality" if PAPER else "fast")
        lcd.fillScreen(BG)
        # 見出し
        tfont = gfx.font(gfx.LARGE)
        th = gfx.font_h(tfont) + 6
        lcd.fillRect(0, 0, W, th, FG)
        lcd.setFont(tfont)
        lcd.setTextColor(BG, FG)
        lcd.drawString(gfx.fit(self.title, W - 8), 4, 3)

        font = gfx.font()
        fh = gfx.font_h(font) + 2
        m = 16 if PAPER else 4
        explain, warn = _texts(dev, self.role)
        if PAPER:
            # 縦長: 図を上、説明・ボタン・注意を下に並べる
            y = th + 8
            dh = 400
            _draw_device(dev, m, y, W - 2 * m, dh, False)
            y += dh + 12
            y = _draw_lines(explain, m, y, W - 2 * m, font, FG, BG) + 12
            bh = 72
            self.button = (m, y, W - 2 * m, bh)
            y += bh + 16
            wy = y
            wh = H - fh - 16 - wy
            text_x, text_w = m + 12, W - 2 * m - 24
        else:
            # 横長: 図を左、説明とボタンを右、注意を下に並べる
            y = th + 4
            dw = 136
            dh = 118
            _draw_device(dev, 0, y, dw, dh, True)
            rx = dw + 4
            ey = _draw_lines(explain, rx, y, W - rx - m, font, FG, BG, gap=1)
            bh = 30
            by = max(ey + 2, y + dh - bh)
            self.button = (rx, by, W - rx - m, bh)
            wy = by + bh + 4
            wh = H - fh - 2 - wy
            text_x, text_w = m + 4, W - 2 * m - 8

        # 注意（目立つよう、色を返した箱にする）
        lcd.fillRoundRect(m, wy, W - 2 * m, wh, 6, WARN_BG)
        _draw_lines(warn, text_x, wy + 4, text_w, font, WHITE, WARN_BG, gap=0 if not PAPER else 2)

        self._draw_button(label)
        # 操作の案内
        lcd.setFont(font)
        lcd.setTextColor(GRAY, BG)
        lcd.drawString(gfx.fit(hint, W - 2 * m), m, H - fh)

    def _draw_button(self, label):
        text, more, filled = label
        x, y, w, h = self.button
        font = gfx.font(gfx.LARGE)
        lcd.setFont(font)
        if filled:
            lcd.fillRoundRect(x, y, w, h, 8, FG)
            lcd.setTextColor(BG, FG)
        else:
            lcd.fillRoundRect(x, y, w, h, 8, BG)
            lcd.drawRoundRect(x, y, w, h, 8, FG)
            lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 8, FG)
            lcd.setTextColor(FG, BG)
        if lcd.textWidth(text + more) <= w - 8:
            text += more
        lcd.drawCenterString(gfx.fit(text, w - 8), x + w // 2, y + (h - gfx.font_h(font)) // 2)

    def update_button(self, label):
        gfx.epd_mode("fast")
        self._draw_button(label)

    def hit(self, tx, ty):
        if self.button is None:
            return False
        x, y, w, h = self.button
        return x <= tx < x + w and y <= ty < y + h


def _send_label(on):
    if on:
        return "送信: オン", "（触るとオフ）", True
    return "送信: オフ", "（触るとオン）", False


def _wait(page):
    """ボタン操作なら -1 / 1 / 0、ページのボタンを触ったら "button" を返す。"""
    while M5.Touch.getCount() > 0:
        M5.update()
        time.sleep_ms(20)
    while True:
        M5.update()
        if M5.BtnA.wasPressed():
            return -1
        if M5.BtnC.wasPressed():
            return 1
        if M5.BtnB.wasPressed():
            return 0
        if M5.Touch.getCount() > 0:
            x = M5.Touch.getX()
            y = M5.Touch.getY()
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(20)
            if page.hit(x, y):
                return "button"
        time.sleep_ms(20)


def switch_page(dev, title, hint):
    """本体情報の「Grove ログ」のページ。ボタン操作で -1 前へ / 1 次へ / 0 戻る を返す。

    切り替えボタンを触ると、その場で設定を変える（オンにすると、すぐに 5V を止めて送り始める）。
    """
    from . import grovelog

    page = Page(dev, title, "send")
    on = grovelog.enabled()
    page.draw(_send_label(on), hint)
    while True:
        k = _wait(page)
        if k != "button":
            return k
        on = not on
        grovelog.set_enabled(on)
        if on:
            grovelog.start()
            print("grove: send on")
        page.update_button(_send_label(on))


def confirm_receive(dev, title, hint):
    """Grove ログアプリの起動時に出す。「受信を始める」を触ったら True、戻るなら False。

    呼ぶ前に、この端末の Port A の 5V を止めておくこと（測れるように）。
    """
    page = Page(dev, title, "recv")
    page.draw(("受信を始める", "", True), hint)
    while True:
        k = _wait(page)
        if k == "button":
            return True
        if k == 0:
            return False
