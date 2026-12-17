# マンガ: 一覧などの画面の部品（Kindle の 540x960 の論理座標）
#
# 読む画面だけは画面いっぱい（632x840 の論理座標 = 1264x1680 の 2 倍）で描く（reader.py）。

import time

import M5
from launcher import gfx

LONG_MS = 600


class ExitApp(Exception):
    """どこからでもアプリを終わる（一覧の「戻る」の長押し、読む画面のメニュー）。main が受ける。"""

FG = 0x000000
BG = 0xFFFFFF
SUB = 0x555555
LIGHT = 0xCCCCCC
MARGIN = 24
HEADER_H = 72
FOOTER_H = 100
ROW_H = 72
FONT = 24


class Screen:
    def __init__(self):
        self.w = M5.Lcd.width()
        self.h = M5.Lcd.height()


S = None


def screen():
    global S
    if S is None:
        S = Screen()
    return S


def reset():
    """画面の大きさや向きを変えたあとに呼ぶ。"""
    global S
    S = None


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


def event(idle=None, every=500):
    """次の操作を待って返す。("tap", x, y) ("long", x, y) ("A",) ("C",)。
    idle を渡すと、待っている間 every ミリ秒ごとに呼ぶ。idle が何か返したら ("idle", その値) を返す。"""
    last = time.ticks_ms()
    while True:
        if idle is not None and time.ticks_diff(time.ticks_ms(), last) >= every:
            last = time.ticks_ms()
            r = idle()
            if r:
                return ("idle", r)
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
    return r is not None and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


# ---------------------------------------------------------------- 描画


def font(size=FONT):
    f = gfx.font(size)
    M5.Lcd.setFont(f)
    return f


def begin(mode="quality"):
    gfx.epd_mode(mode)
    M5.Lcd.startWrite()


def end():
    M5.Lcd.endWrite()


def button(x, y, w, h, label, enabled=True, inverted=False, size=FONT):
    lcd = M5.Lcd
    fg = FG if enabled else LIGHT
    bg = BG
    if inverted:
        fg, bg = bg, FG
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    f = font(size)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(gfx.fit(label, w - 12), x + w // 2, y + (h - gfx.font_h(f)) // 2)


def press(r, label, size=FONT):
    """触ったボタンを反転して、押せたことが分かるようにする。"""
    gfx.epd_mode("fastest")
    button(r[0], r[1], r[2], r[3], label, inverted=True, size=size)
    M5.Lcd.display()


def header(title, left=None, right=None):
    """上の帯。left / right は (ラベル) で、ボタンの矩形を (左, 右) で返す。"""
    s = screen()
    lcd = M5.Lcd
    bw, bh = 150, HEADER_H - 16
    by = 8
    lr = (MARGIN // 2, by, bw, bh) if left else None
    rr = (s.w - MARGIN // 2 - bw, by, bw, bh) if right else None
    if lr:
        button(lr[0], lr[1], lr[2], lr[3], left)
    if rr:
        button(rr[0], rr[1], rr[2], rr[3], right)
    f = font()
    lcd.setTextColor(FG, BG)
    l = (lr[0] + lr[2] + 6) if lr else MARGIN
    r = (rr[0] - 6) if rr else s.w - MARGIN
    lcd.drawCenterString(gfx.fit(title, r - l), (l + r) // 2, (HEADER_H - gfx.font_h(f)) // 2)
    lcd.fillRect(0, HEADER_H - 2, s.w, 2, FG)
    return lr, rr


def header_rects(left=None, right=None):
    """header() と同じボタンの矩形（描かない）。"""
    s = screen()
    bw, bh = 150, HEADER_H - 16
    lr = (MARGIN // 2, 8, bw, bh) if left else None
    rr = (s.w - MARGIN // 2 - bw, 8, bw, bh) if right else None
    return lr, rr


def message(lines, title=None):
    s = screen()
    lcd = M5.Lcd
    begin("fast")
    lcd.fillScreen(BG)
    f = font()
    lh = gfx.font_h(f) + 12
    rows = []
    if title:
        rows += [title, ""]
    for line in lines:
        rows += gfx.wrap(line, s.w - MARGIN * 2)
    y = (s.h - lh * len(rows)) // 2
    lcd.setTextColor(FG, BG)
    for line in rows:
        lcd.drawCenterString(line, s.w // 2, y)
        y += lh
    end()


def notice(text):
    """画面の下に小さく知らせる（次に描き直すと消える）。"""
    s = screen()
    lcd = M5.Lcd
    gfx.epd_mode("fast")
    f = font()
    tw = min(s.w - 20, lcd.textWidth(text) + MARGIN * 2)
    th = gfx.font_h(f) + 24
    x = (s.w - tw) // 2
    y = s.h - th - 40
    lcd.fillRoundRect(x, y, tw, th, 8, FG)
    lcd.setTextColor(BG, FG)
    lcd.drawCenterString(gfx.fit(text, tw - 16), s.w // 2, y + (th - gfx.font_h(f)) // 2)
    lcd.display()


def error(e, title="マンガ"):
    message([str(e) if not isinstance(e, str) else e, "", "触ると戻ります"], title)
    wait_release()
    event()


def menu(title, items, back="戻る", lines=None, footer=None):
    """ボタンから選ばせる。選んだ番号、戻るなら None。lines はボタンの上に出す説明の行。
    footer は画面の下の中央に出す字（ページ番号など）。
    items の要素が None なら、その場所は空ける。"""
    s = screen()
    lcd = M5.Lcd
    gap = 14
    bh = 76
    y0 = HEADER_H + gap
    f = font()
    lh = gfx.font_h(f) + 8
    wrapped = []
    for ln in lines or ():
        wrapped += gfx.wrap(ln, s.w - MARGIN * 2)
    y0 += len(wrapped) * lh + (gap if wrapped else 0)
    bottom = s.h - (lh + gap * 2 if footer else 0)
    while y0 + len(items) * (bh + gap) > bottom and bh > 44:
        bh -= 2
    rects = []
    for i, label in enumerate(items):
        rects.append((MARGIN * 2, y0 + i * (bh + gap), s.w - MARGIN * 4, bh) if label is not None else None)

    begin("quality")
    lcd.fillScreen(BG)
    lr, _ = header(title, back)
    y = HEADER_H + gap
    lcd.setTextColor(FG, BG)
    font()
    for ln in wrapped:
        lcd.drawString(ln, MARGIN, y)
        y += lh
    for i, r in enumerate(rects):
        if r:
            button(r[0], r[1], r[2], r[3], items[i])
    if footer:
        font()
        lcd.setTextColor(FG, BG)
        lcd.drawString(footer, (s.w - lcd.textWidth(footer)) // 2, s.h - lh - gap)
    end()
    wait_release()
    while True:
        ev = event()
        if ev[0] == "B":
            return None
        if ev[0] in ("tap", "long"):
            if hit(lr, ev[1], ev[2]):
                press(lr, back)
                return None
            for i, r in enumerate(rects):
                if hit(r, ev[1], ev[2]):
                    press(r, items[i])
                    if ev[0] == "long":
                        wait_release()
                    return i


def ask(question, options):
    """質問と選択肢。選んだ番号を返す（戻るなら None）。"""
    return menu("確認", options, lines=question if isinstance(question, list) else [question])
