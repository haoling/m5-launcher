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
# A（左）/ C（右）で切り替え、B（中）で起動。
# 前回起動したアプリがあれば、それを選んだ状態で始まり、3 秒間なにも
# 押さなければ自動で起動する。どれかのボタンを押すと自動起動は止まる。

import M5
import time

from . import core, gfx

AUTOSTART_MS = 3000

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
TITLE_Y = 166
DESC_Y = 192
BAR_Y = ICON_Y + ICON + 2
FOOTER_Y = 220
BTN_X = (55, 160, 265)  # Core2 の画面下にある A / B / C ボタンの位置


def _header(index, count):
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, 26, HEADER_BG)
    lcd.setFont(lcd.FONTS.DejaVu18)
    lcd.setTextColor(FG, HEADER_BG)
    lcd.drawString("M5 Launcher", 6, 4)
    right = "%d/%d" % (index + 1, count) if count else ""
    bat = gfx.battery()
    if bat is not None:
        right += "   %d%%" % bat
    lcd.drawRightString(right, W - 6, 4)


def _footer(launch_label="起動"):
    lcd = M5.Lcd
    lcd.fillRect(0, FOOTER_Y - 2, W, H - FOOTER_Y + 2, BG)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextColor(SUB, BG)
    lcd.drawCenterString("◀", BTN_X[0], FOOTER_Y - 4)
    lcd.drawCenterString("▶", BTN_X[2], FOOTER_Y - 4)
    lcd.setTextColor(ACCENT, BG)
    lcd.drawCenterString(launch_label, BTN_X[1], FOOTER_Y - 4)


def _app(app):
    lcd = M5.Lcd
    lcd.fillRect(0, 26, W, FOOTER_Y - 28, BG)
    gfx.draw_icon(app, ICON_X, ICON_Y, ICON, ACCENT, BG)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextColor(FG, BG)
    lcd.drawCenterString(gfx.fit(app["name"], W - 16), W // 2, TITLE_Y)
    desc = app.get("description", "")
    if desc:
        lcd.setTextColor(SUB, BG)
        lcd.drawCenterString(gfx.fit(desc, W - 16), W // 2, DESC_Y)


def _bar(ratio):
    """自動起動までの残り時間を、アイコンの下の細い棒で表す。"""
    lcd = M5.Lcd
    filled = int(ICON * ratio)
    lcd.fillRect(ICON_X, BAR_Y, filled, 3, ACCENT)
    lcd.fillRect(ICON_X + filled, BAR_Y, ICON - filled, 3, BG)


def _empty(sd_ok):
    lcd = M5.Lcd
    lcd.fillScreen(BG)
    _header(0, 0)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextColor(FG, BG)
    y = 60
    lines = ["アプリがありません", ""]
    if not sd_ok:
        lines.append("microSD が読めません")
    lines += ["microSD の /apps に", "アプリを置いてください"]
    for line in lines:
        lcd.drawCenterString(line, W // 2, y)
        y += 28


def run(apps, dev, sd_ok):
    lcd = M5.Lcd
    lcd.fillScreen(BG)

    if not apps:
        _empty(sd_ok)
        while True:  # ボタンで再起動して、microSD を読み直す
            M5.update()
            if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
                core.home()
            time.sleep_ms(50)

    index = 0
    last = core.get_last()
    auto = False
    for i, a in enumerate(apps):
        if a["id"] == last:
            index = i
            auto = True
            break

    _header(index, len(apps))
    _app(apps[index])
    _footer("起動 3" if auto else "起動")
    start = time.ticks_ms()
    shown_sec = 3

    while True:
        M5.update()
        if M5.BtnB.wasPressed():
            _footer("起動中…")
            return apps[index]

        moved = 0
        if M5.BtnA.wasPressed():
            moved = -1
        elif M5.BtnC.wasPressed():
            moved = 1
        if moved:
            index = (index + moved) % len(apps)
            if auto:
                auto = False
                _footer()
            _header(index, len(apps))
            _app(apps[index])

        if auto:
            elapsed = time.ticks_diff(time.ticks_ms(), start)
            if elapsed >= AUTOSTART_MS:
                _footer("起動中…")
                return apps[index]
            _bar(1 - elapsed / AUTOSTART_MS)
            sec = (AUTOSTART_MS - elapsed + 999) // 1000
            if sec != shown_sec:
                shown_sec = sec
                _footer("起動 %d" % sec)
        time.sleep_ms(20)
