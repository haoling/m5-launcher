# Kindle の画面の下に短い知らせを出して、元の絵に戻す（本棚のスクリプトレットから。remote.sh など）
#   M5K_LOGICAL=720x960 M5K_NOINPUT=1 micropython runtime/toast.py <文字> [秒]
# 出し方は時計セイバーの toast（clocksaver.py）と同じ。本棚の上に出すので、Kindle は描き直してくれない
import sys

HERE = __file__.rsplit("/", 1)[0]
sys.path.insert(0, HERE)

import time  # noqa: E402

import kindle  # noqa: E402
import M5  # noqa: E402


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else ""
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 2.5
    M5.begin()
    lcd = M5.Lcd
    lcd.setRotation(0)
    W, H = lcd.width(), lcd.height()
    saved = None
    if not M5.SIM:
        try:
            w, h = kindle.fb_open()
            saved = M5.fb_save_bottom(max(0, int(h * (H - 90) / H) - 4))
        except OSError as e:
            print("toast: %s" % e)
    lcd.startWrite()
    lcd.fillRect(0, H - 90, W, 90, 0x000000)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.setTextColor(0xFFFFFF, 0x000000)
    lcd.drawCenterString(text, W // 2, H - 60)
    lcd.endWrite()
    if M5.SIM:
        return
    kindle.fb_wait()
    if saved:
        time.sleep(secs)
        M5.fb_restore_bottom(saved)


main()
