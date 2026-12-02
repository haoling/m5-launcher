# m5-launcher: M5Core2 用の画面（320x240）
#
#   ┌──────────────────────────────┐
#   │ M5 Launcher        2/5   87% │ ← ヘッダー
#   │          ┌────────┐          │
#   │          │  icon  │          │ ← アイコン（128x128）
#   │          └────────┘          │
#   │           アプリ名            │
#   │          説明（灰色）          │
#   │   ◀            起動        ▶  │ ← 画面下の A / B / C ボタンの説明
#   └──────────────────────────────┘
#
# A（左）/ C（右）で切り替え、B（中）か大きなアイコンを触ると起動。
# 前回起動したアプリがあれば、それを選んだ状態で始まる（自動では起動しない）。

import M5
import time

from . import core, gfx

W = 320
H = 240
BG = 0x101418
FG = 0xFFFFFF
SUB = 0x9AA4AE
ACCENT = 0x2D9CDB
HEADER_BG = 0x1E252C

ICON = 128
ICON_X = (W - ICON) // 2
ICON_Y = 32
TITLE_Y = 168
DESC_Y = 192
FOOTER_Y = 220
BTN_X = (55, 160, 265)  # Core2 の画面下にある A / B / C ボタンの位置


def _header(index, count):
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, 26, HEADER_BG)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(FG, HEADER_BG)
    y = (26 - gfx.font_h(f)) // 2
    lcd.drawString("M5 Launcher", 6, y)
    right = "%d/%d" % (index + 1, count) if count else ""
    bat = gfx.battery()
    if bat is not None:
        right += "   %d%%" % bat
    lcd.drawRightString(right, W - 6, y)


def _footer(launch_label="起動"):
    lcd = M5.Lcd
    lcd.fillRect(0, FOOTER_Y - 2, W, H - FOOTER_Y + 2, BG)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(SUB, BG)
    gfx.arrow(BTN_X[0], FOOTER_Y + 8, 12, True, SUB)
    gfx.arrow(BTN_X[2], FOOTER_Y + 8, 12, False, SUB)
    lcd.setTextColor(ACCENT, BG)
    lcd.drawCenterString(launch_label, BTN_X[1], FOOTER_Y + 8 - gfx.font_h(f) // 2)


def _app(app):
    lcd = M5.Lcd
    lcd.fillRect(0, 26, W, FOOTER_Y - 28, BG)
    gfx.draw_icon(app, ICON_X, ICON_Y, ICON, ACCENT, BG)
    lcd.setFont(gfx.font(gfx.LARGE))
    lcd.setTextColor(FG, BG)
    lcd.drawCenterString(gfx.fit(app["name"], W - 16), W // 2, TITLE_Y)
    desc = app.get("description", "")
    if desc:
        lcd.setFont(gfx.font())
        lcd.setTextColor(SUB, BG)
        lcd.drawCenterString(gfx.fit(desc, W - 16), W // 2, DESC_Y)


def _touched_icon():
    """アイコンが触られて離されたら True。触り始めの位置で判定する。"""
    if M5.Touch.getCount() <= 0:
        return False
    x = M5.Touch.getX()
    y = M5.Touch.getY()
    if not (ICON_X <= x < ICON_X + ICON and ICON_Y <= y < ICON_Y + ICON):
        return False  # 画面下の A / B / C などはボタンとして扱う
    while M5.Touch.getCount() > 0:  # 離すまで待つ（アプリに触ったまま入らないように）
        M5.update()
        time.sleep_ms(10)
    return True


def _empty(sd_ok):
    lcd = M5.Lcd
    lcd.fillScreen(BG)
    _header(0, 0)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(FG, BG)
    y = 60
    lines = ["アプリがありません", ""]
    if not sd_ok:
        lines.append("microSD が読めません")
    lines += ["microSD の /apps に", "アプリを置いてください"]
    for line in lines:
        lcd.drawCenterString(line, W // 2, y)
        y += gfx.font_h(f) + 6


def run(apps, dev, sd_ok):
    lcd = M5.Lcd
    lcd.fillScreen(BG)

    if not apps:
        _empty(sd_ok)
        while True:  # ボタンで再起動して、microSD を読み直す
            M5.update()
            if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
                core.home("microSD を読み直します…")
            time.sleep_ms(50)

    index = 0
    last = core.get_last()
    for i, a in enumerate(apps):  # 前回のアプリを選んだ状態で始める
        if a["id"] == last:
            index = i
            break

    _header(index, len(apps))
    _app(apps[index])
    _footer()

    while True:
        M5.update()
        if M5.BtnB.wasPressed() or _touched_icon():
            _footer("起動中…")
            return apps[index]

        moved = 0
        if M5.BtnA.wasPressed():
            moved = -1
        elif M5.BtnC.wasPressed():
            moved = 1
        if moved:
            index = (index + moved) % len(apps)
            _header(index, len(apps))
            _app(apps[index])
        time.sleep_ms(20)
