# Kindle 用: 文字を順に出すだけの簡単な表示（エラーを出すのに使う）。
import M5

from . import gfx


class Console:
    def __init__(self, title=""):
        self.y = 20
        lcd = M5.Lcd
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        if title:
            lcd.drawString(title, 20, self.y)
            self.y += 40
        lcd.endWrite()

    def print(self, text=""):
        lcd = M5.Lcd
        lcd.startWrite()
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        for line in gfx.wrap(str(text), 500):
            lcd.drawString(line, 20, self.y)
            self.y += 30
        lcd.endWrite()

    def wait_input(self):
        while True:
            M5.update()
            if M5.Touch.getCount() or M5.BtnA.wasPressed() or M5.BtnC.wasPressed():
                return
            M5.wait_input(50)
