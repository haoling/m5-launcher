# m5-launcher: 画面に文字を順に出すだけの簡単な表示
#
# エラー表示や同期アプリの進み具合など、凝った画面がいらない場面で使う。
# Core2 / Paper の両方で動く。

import M5
import time

from . import gfx


class Console:
    def __init__(self, title=None):
        lcd = M5.Lcd
        self.w = lcd.width()
        self.h = lcd.height()
        self.paper = gfx.is_epd()
        self.fg = 0x000000 if self.paper else 0xFFFFFF
        self.bg = 0xFFFFFF if self.paper else 0x000000
        # Core2 の画面（320x240）では 24 ドットの字だと数行しか入らないので、
        # ファームに足した 12 ドットの日本語フォントを使う（firmware/fonts.sh）。
        # 足していない素の UIFlow2 では EFontJA24 のままにする。
        small = None if self.paper else getattr(lcd.FONTS, "EFontJA12", None)
        self.font = small or lcd.FONTS.EFontJA24
        self.line_h = 14 if small else (28 if self.paper else 24)
        self.margin = 16 if self.paper else 4
        # タイトルも小さい字があれば 16 ドットにして、本文の行を増やす
        self.title_font = (
            None if self.paper else getattr(lcd.FONTS, "EFontJA16", None)
        ) or lcd.FONTS.EFontJA24
        title_h = 20 if self.title_font is not lcd.FONTS.EFontJA24 else 30
        gfx.epd_mode("fast")
        lcd.fillScreen(self.bg)
        self.top = self.margin
        if title:
            lcd.fillRect(0, 0, self.w, title_h, self.fg)
            lcd.setFont(self.title_font)
            lcd.setTextColor(self.bg, self.fg)
            lcd.drawString(gfx.fit(title, self.w - 8), 4, (title_h - lcd.fontHeight()) // 2)
            self.top = title_h + 4
        self.rows = max(1, (self.h - self.top) // self.line_h)
        self.lines = []  # 今画面に出ている行

    def print(self, text=""):
        lcd = M5.Lcd
        lcd.setFont(self.font)
        lcd.setTextColor(self.fg, self.bg)
        for line in gfx.wrap(str(text), self.w - self.margin * 2):
            if len(self.lines) >= self.rows:
                # 画面の下まで来たら 1 行ずつ上へ送る（タイトルは残す）
                self.lines.pop(0)
                self.lines.append(line)
                lcd.fillRect(0, self.top, self.w, self.h - self.top, self.bg)
                for i, s in enumerate(self.lines):
                    lcd.drawString(s, self.margin, self.top + i * self.line_h)
            else:
                lcd.drawString(line, self.margin, self.top + len(self.lines) * self.line_h)
                self.lines.append(line)
        print(text)

    def wait_input(self, timeout_ms=None):
        """ボタンかタッチが来るまで待つ。来たら True、時間切れなら False。"""
        start = time.ticks_ms()
        # 押しっぱなしのまま来たときに即抜けないよう、一度離されるのを待つ
        while _touching():
            M5.update()
            time.sleep_ms(20)
        while True:
            M5.update()
            if (
                M5.BtnA.wasPressed()
                or M5.BtnB.wasPressed()
                or M5.BtnC.wasPressed()
                or _touching()
            ):
                return True
            if timeout_ms is not None and time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
                return False
            time.sleep_ms(20)


def _touching():
    try:
        return M5.Touch.getCount() > 0
    except Exception:  # noqa: BLE001  タッチのない機種
        return False
