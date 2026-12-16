# Kindle で MicroPython と画面・入力が動くかを確かめる（Phase 0 の最後）。
#
# 画面に文字と 16 段階の灰色の帯を出し、タッチとページ送りボタンを 30 秒間待つ。
# 触った場所・押したボタンを画面に出す。ページ送りボタンを 2 回押すか、30 秒たつと終わる。
import time

import kindle

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_MT_POSITION_X, ABS_MT_POSITION_Y = 53, 54
BTN_TOUCH = 330
KEYS = {104: "PAGE UP", 109: "PAGE DOWN"}
TOUCH = "/dev/input/event9"  # cyttsp5_mt
BUTTONS = "/dev/input/event4"  # gpio-keys（ページ送り）
WAIT_MS = 30000


def bands(w, h):
    """左から黒→白の 16 段階の帯（8 ビット）。"""
    step = w // 16
    row = bytes(min(15, x // step) * 17 for x in range(w))
    return row * h  # MicroPython の bytearray は掛け算できないので bytes で作る


def open_input(path, label):
    """専有して開く。ほかのプロセスが専有していたら（EBUSY）、専有せずに開く（その場合は届かないことがある）。"""
    try:
        return kindle.ev_open(path, True), True
    except OSError as e:
        if e.errno != 16:
            raise
        print("%s: busy (grabbed by another process), opening without grab" % label)
        return kindle.ev_open(path, False), False


def main():
    w, h = kindle.fb_open()
    kindle.fb_clear(True)
    kindle.fb_print("Hello, Kindle!  (MicroPython)", 2, 4)
    kindle.fb_print("screen %d x %d" % (w, h), 6, 3)
    bw, bh = w - 160, 120
    kindle.fb_blit(bands(bw, bh), bw, bh, 80, h // 2 - bh // 2)
    kindle.fb_refresh(0, 0, w, h, "gc16")
    kindle.fb_wait()
    kindle.fb_print("touch the screen / press a page button", -8, 2)

    touch, tg = open_input(TOUCH, "touch")
    keys, kg = open_input(BUTTONS, "buttons")
    kindle.fb_print("grab: touch=%s buttons=%s" % ("ok" if tg else "BUSY", "ok" if kg else "BUSY"), 10, 3)
    try:
        start = time.ticks_ms()
        x = y = 0
        down = False
        pressed = 0
        while time.ticks_diff(time.ticks_ms(), start) < WAIT_MS and pressed < 2:
            ev = kindle.ev_read(touch, 0) or kindle.ev_read(keys, 50)
            if ev is None:
                continue
            t, c, v = ev
            if t == EV_ABS and c == ABS_MT_POSITION_X:
                x = v
            elif t == EV_ABS and c == ABS_MT_POSITION_Y:
                y = v
            elif t == EV_KEY and c == BTN_TOUCH:
                down = v == 1
            elif t == EV_SYN and down:
                kindle.fb_print("touch: x=%d y=%d     " % (x, y), -5, 3)
                down = False
            elif t == EV_KEY and c in KEYS and v == 1:
                pressed += 1
                kindle.fb_print("key: %s (%d)     " % (KEYS[c], pressed), -5, 3)
        kindle.fb_print("bye", -5, 3)
        time.sleep_ms(800)
    finally:
        kindle.ev_close(touch)
        kindle.ev_close(keys)
        kindle.fb_clear(True)
        kindle.fb_close()


main()
