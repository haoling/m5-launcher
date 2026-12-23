# リモート接続中のロック画面（M5.lock から呼ぶ）。白い画面の真ん中に文字を 1 行出すだけ。
#   M5K_LOGICAL=540x960 M5K_NOINPUT=1 micropython runtime/lockscreen.py <文字> [さかさま 0/1]
# ランチャー（アプリ）の絵は別のプロセスのスプライトに残っているので、こちらは Kindle の画面に直接描いて終わる
import sys

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)

import _lcd  # noqa: E402
import kindle  # noqa: E402
import M5  # noqa: E402


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else ""
    flip = len(sys.argv) > 2 and sys.argv[2] == "1"
    M5.begin()
    if not M5.SIM:
        kindle.fb_clear(False)  # 左右の余白も白くする（出すのは下の flush でまとめて）
    _lcd.set_flip(flip)
    lcd = M5.Lcd
    lcd.setRotation(0)
    W, H = lcd.width(), lcd.height()
    lcd.startWrite()
    lcd.fillScreen(0xFFFFFF)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextSize(2)
    lcd.setTextColor(0x000000, 0xFFFFFF)
    lcd.drawCenterString(text, W // 2, H // 2 - lcd.fontHeight() // 2)
    lcd.setTextSize(1)
    lcd._depth = 0
    if M5.SIM:
        return
    _lcd.flush(True)
    kindle.fb_wait()


main()
