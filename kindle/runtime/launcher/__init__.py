# Kindle 用の launcher モジュール（M5Paper のランチャーのうち、アプリが使う分だけ）。
#
# 描画の小物（launcher.gfx）は M5Paper と同じもの（device/launcher/gfx.py）をそのまま使う。
# ランチャーへ戻る・電源を切るは、Kindle では「アプリを終える」（M5 ランチャー home.py から動かしていればランチャーに戻る）。
import os

import M5

_app_dir = None


class Restart(Exception):
    """アプリを最初から起動し直す（clean_screen を redraw なしで呼んだとき）。"""


def device():
    return "paper"


def app_dir():
    return _app_dir


def home(msg=None):
    """ランチャーへ戻る = アプリを終える（run_app.run が受け止めてランチャーに戻る）。"""
    raise SystemExit(0)


def power_off(rect=None):
    """電源を切る = アプリを終える（Kindle の電源ボタンで眠らせる）。"""
    raise SystemExit(0)


def clean_screen(redraw=None):
    """画面全体を黒→白で塗り直して残像を消し、redraw で描き直す。"""
    lcd = M5.Lcd
    lcd.setEpdMode(1)
    for c, flash in ((0x000000, False), (0xFFFFFF, True)):
        lcd.startWrite()
        lcd.fillScreen(c)
        lcd._depth -= 1
        lcd._show(flash)
    if redraw is None:
        raise Restart()
    lcd.startWrite()
    try:
        redraw()
    finally:
        lcd.endWrite()


def set_resume(*a, **k):
    pass


def saver():
    return None
