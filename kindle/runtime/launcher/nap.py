# Kindle 用: 操作を待つ間に呼ぶ。M5Paper のように眠りはしない（Kindle の電源管理に任せる）。
import M5


def nap(ms=20):
    M5.wait_input(ms)


def wake():
    pass
