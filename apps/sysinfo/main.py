# 本体情報: 電池・メモリ・microSD・ファームの情報を表示する

import esp32
import gc
import os
import sys

import M5
from launcher.console import Console

con = Console(title="本体情報")


def show(label, value):
    con.print(label + ": " + str(value))


try:
    show("電池", "%d%%" % M5.Power.getBatteryLevel())
except Exception:  # noqa: BLE001
    pass
gc.collect()
show("空きメモリ", "%d KB" % (gc.mem_free() // 1024))
try:
    st = os.statvfs("/sd")
    total = st[0] * st[2] // (1024 * 1024)
    free = st[0] * st[3] // (1024 * 1024)
    show("microSD", "%d / %d MB 空き" % (free, total))
except OSError:
    show("microSD", "なし")
show("MicroPython", sys.version)
try:
    show("ファーム", esp32.firmware_info()[3])
except Exception:  # noqa: BLE001
    pass
con.print("")
con.print("押す/触るとランチャーへ戻ります")
con.wait_input()
