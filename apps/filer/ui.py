# ファイル: 画面の大きさ・色・入力・共通の部品
#
# Core2（320x240 の液晶）と Paper（540x960 の電子ペーパー）で、大きさと色だけを変える。
# 作りはリーダー（apps/reader/ui.py）と同じ。

import time

import launcher
import M5
from launcher import gfx

PAPER = gfx.is_epd()
LONG_MS = 600  # これより長く触ると長押し


class Screen:
    def __init__(self):
        lcd = M5.Lcd
        self.w = lcd.width()
        self.h = lcd.height()
        if PAPER:
            self.fg = 0x000000
            self.bg = 0xFFFFFF
            self.sub = 0x555555
            self.light = 0xCCCCCC
            self.margin = 24
            self.header_h = 72
            self.footer_h = 100
            self.row_h = 64
            self.list_font = 24
            self.small_font = 24
        else:
            self.fg = 0x202020
            self.bg = 0xF4F1EA
            self.sub = 0x707070
            self.light = 0xD8D2C4
            self.margin = 8
            self.header_h = 28
            self.footer_h = 34
            self.row_h = 30
            self.list_font = 16
            self.small_font = 12


S = None


def screen():
    global S
    if S is None:
        lcd = M5.Lcd
        if PAPER and lcd.width() > lcd.height():  # Paper はランチャーと同じ縦長にする
            lcd.setRotation((lcd.getRotation() + 1) % 4)
        S = Screen()
    return S


# ---------------------------------------------------------------- 入力


def _touch():
    try:
        if M5.Touch.getCount() > 0:
            return M5.Touch.getX(), M5.Touch.getY()
    except Exception:  # noqa: BLE001
        pass
    return None


def wait_release():
    while _touch() is not None:
        M5.update()
        time.sleep_ms(10)
    M5.update()


def event():
    """次の操作を待って返す。

    ("tap", x, y)   触って離した（触り始めの位置）
    ("long", x, y)  長押し（離すのは待たない）
    ("A",) ("B",) ("C",)  本体のボタン（Paper ではダイヤルの上・押し込み・下）
    """
    s = screen()
    while True:
        M5.update()
        if M5.BtnA.wasPressed():
            return ("A",)
        if M5.BtnB.wasPressed():
            return ("B",)
        if M5.BtnC.wasPressed():
            return ("C",)
        p = _touch()
        if p is not None:
            x, y = p
            if not (0 <= y < s.h):
                # Core2 の画面の下（A / B / C ボタンの所）は、ボタンとして届く
                wait_release()
                continue
            start = time.ticks_ms()
            while _touch() is not None:
                M5.update()
                if time.ticks_diff(time.ticks_ms(), start) > LONG_MS:
                    return ("long", x, y)
                time.sleep_ms(10)
            M5.update()
            return ("tap", x, y)
        time.sleep_ms(15)


def hit(r, x, y):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


# ---------------------------------------------------------------- 描画


def font(size):
    f = gfx.font(size)
    M5.Lcd.setFont(f)
    return f


def begin(mode="quality"):
    gfx.epd_mode(mode)
    M5.Lcd.startWrite()


def end():
    M5.Lcd.endWrite()


def button(x, y, w, h, label, enabled=True, inverted=False):
    s = screen()
    lcd = M5.Lcd
    fg = s.fg if enabled else s.light
    bg = s.bg
    if inverted:
        fg, bg = bg, s.fg
    r = 12 if PAPER else 6
    lcd.fillRoundRect(x, y, w, h, r, bg)
    lcd.drawRoundRect(x, y, w, h, r, fg)
    if PAPER:
        lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, r - 1, fg)
    f = font(s.list_font)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(gfx.fit(label, w - 8), x + w // 2, y + (h - gfx.font_h(f)) // 2)


def message(lines, title=None):
    """画面の真ん中に文字を出す（確かめる・処理中の表示）。"""
    s = screen()
    lcd = M5.Lcd
    begin("fast")
    lcd.fillScreen(s.bg)
    f = font(s.list_font)
    lh = gfx.font_h(f) + (12 if PAPER else 6)
    rows = []
    if title:
        rows += gfx.wrap(title, s.w - s.margin * 2)
        rows.append("")
    for line in lines:
        rows += gfx.wrap(line, s.w - s.margin * 2)
    y = (s.h - lh * len(rows)) // 2
    lcd.setTextColor(s.fg, s.bg)
    for line in rows:
        lcd.drawCenterString(line, s.w // 2, y)
        y += lh
    end()


def alert(lines, title=None):
    """文字を出して、触る・押すのを待つ。"""
    message(lines + ["", "触ると戻ります"], title)
    wait_release()
    event()
    wait_release()


def menu(title, items, disabled=(), note=None):
    """ボタンから選ばせる。選んだ項目の番号を返す。B ボタン・ダイヤル押し込みは None。

    items の 1 つが (ラベル, ラベル) のような tuple なら、その行は横に並べる。
    番号は横に並べたものも 1 つずつ数える。disabled の番号のボタンは薄く出して選べなくする。
    note（行のリスト）を渡すと、タイトルの下に小さく出す。
    Paper では、ヘッダーの右に「画面をきれいにする」ボタンを出す。
    """
    s = screen()
    rects = []
    labels = []
    clean = None
    if PAPER:
        ch = s.header_h - 16
        clean = (s.w - s.margin // 2 - gfx.CLEAN_W, (s.header_h - ch) // 2, gfx.CLEAN_W, ch)

    def draw():
        lcd = M5.Lcd
        rects.clear()
        labels.clear()
        begin("quality")
        lcd.fillScreen(s.bg)
        f = font(s.list_font)
        lcd.setTextColor(s.fg, s.bg)
        tw = s.w - 16
        if clean:  # 右の「画面をきれいにする」ボタンと重ならないよう、真ん中に寄せた幅にする
            tw = (clean[0] - 8 - s.w // 2) * 2
        lcd.drawCenterString(gfx.fit(title, tw), s.w // 2, (s.header_h - gfx.font_h(f)) // 2)
        lcd.fillRect(0, s.header_h - 2, s.w, 2, s.fg)
        if clean:
            gfx.clean_button(*clean)
        gap = 16 if PAPER else 5
        y0 = s.header_h + gap
        if note:
            f = font(s.small_font)
            lh = gfx.font_h(f) + (8 if PAPER else 3)
            lcd.setTextColor(s.sub, s.bg)
            for line in note:
                for row in gfx.wrap(line, s.w - s.margin * 2):
                    lcd.drawString(row, s.margin, y0)
                    y0 += lh
            y0 += gap
        bh = 80 if PAPER else 30
        avail = s.h - y0
        while len(items) * (bh + gap) > avail and bh > 20:
            bh -= 2
        bx = s.margin * 2 if PAPER else s.margin
        bw = s.w - bx * 2
        for row, item in enumerate(items):
            y = y0 + row * (bh + gap)
            cols = item if isinstance(item, tuple) else (item,)
            cw = (bw - gap * (len(cols) - 1)) // len(cols)
            for k, label in enumerate(cols):
                x = bx + k * (cw + gap)
                n = len(labels)
                button(x, y, cw, bh, label, n not in disabled)
                rects.append((x, y, cw, bh))
                labels.append(label)
        end()

    draw()
    wait_release()
    while True:
        ev = event()
        if ev[0] == "B":
            return None
        if ev[0] in ("tap", "long"):
            if clean and hit(clean, ev[1], ev[2]):
                launcher.clean_screen(draw)
                wait_release()
                continue
            for i, r in enumerate(rects):
                if i not in disabled and hit(r, ev[1], ev[2]):
                    gfx.epd_mode("fastest")
                    button(r[0], r[1], r[2], r[3], labels[i], inverted=True)
                    wait_release()
                    return i
