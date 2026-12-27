# m5-launcher: 画面に文字を順に出すだけの簡単な表示
#
# エラー表示や同期アプリの進み具合など、凝った画面がいらない場面で使う。
# Core2 / Paper の両方で動く。

import M5
import time

from . import gfx


def line_height(font):
    """1 行の高さ。Kindle はなめらかな字（Noto）が fontHeight（元の点の字の高さ）より 4 割ほど背が高いので、
    そのぶん空ける（2 ドットだと下の行の背景が上の行の下半分を消していた）。"""
    h = gfx.font_h(font)
    return h + (h * 5 // 8 if getattr(M5, "KINDLE", False) else 2)


class Console:
    def __init__(self, title=None):
        lcd = M5.Lcd
        self.w = lcd.width()
        self.h = lcd.height()
        self.paper = gfx.is_epd()
        self.fg = 0x000000 if self.paper else 0xFFFFFF
        self.bg = 0xFFFFFF if self.paper else 0x000000
        # 本文は標準の字、タイトルは見出しの字（Core2 は 12 / 16 ドット、Paper は 24 ドット）
        self.font = gfx.font()
        self.line_h = line_height(self.font)
        self.margin = 16 if self.paper else 4
        self.title_font = gfx.font(gfx.LARGE)
        title_h = gfx.font_h(self.title_font) + 6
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
                self._scroll()
            lcd.drawString(line, self.margin, self.top + len(self.lines) * self.line_h)
            self.lines.append(line)
        # grovelog の print は書き込み中（startWrite〜endWrite）に呼ぶと固まることがあるので、
        # 描き終わってから出す
        print(text)

    def _scroll(self):
        """画面の下まで来たら上へ送る（タイトルは残す）。

        電子ペーパーは描くたびに書き換えが走り、1 行ずつ描き直すととても遅い。
        startWrite〜endWrite で 1 回の書き換えにまとめ、さらに Paper では半画面ずつ
        送って、描き直す回数そのものを減らす。
        """
        lcd = M5.Lcd
        drop = max(1, self.rows // 2) if self.paper else 1
        self.lines = self.lines[drop:]
        lcd.startWrite()
        try:
            lcd.fillRect(0, self.top, self.w, self.h - self.top, self.bg)
            for i, s in enumerate(self.lines):
                lcd.drawString(s, self.margin, self.top + i * self.line_h)
        finally:
            lcd.endWrite()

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
