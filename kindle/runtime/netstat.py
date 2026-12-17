# Kindle の通信の状態（M5 ランチャーのヘッダーに出す）: Wi-Fi か LTE か、アンテナの本数。
#
#   status() -> (種類, 本数, 最大)   種類は "wifi" / "lte" / None（つながっていない）
#
# 実機（Oasis、FW 5.18.2.1.1）で確かめた値:
# - com.lab126.cmd activeInterface: 今使っている方（"wifi" など）
# - com.lab126.wifid cmState（CONNECTED でつながっている）、signalStrength（"5/5" の形）
# - com.lab126.wan cmState（Wi-Fi のときは READY）、dataState・powerState（数字）。電波の強さの値は無い
#   → LTE はアンテナを出さず「LTE」とだけ出す（LTE の間は自作アプリから通信しないので、本数は要らない。はおりんの決定）
# lipc-get-prop を毎回起動するので、呼ぶのは 1 分に 1 回くらいにする。
import os

SIM = os.getenv("M5K_SIM") == "1"

def _get(svc, prop):
    """lipc-get-prop の答え（前後の空白を取る）。読めなければ None。
    Kindle の MicroPython（unix 版）には os.popen が無いので、答えをファイルに書かせて読む。"""
    if SIM:
        return os.getenv("M5K_NET_" + prop)
    tmp = "/tmp/m5k-lipc.txt"
    os.system("lipc-get-prop %s %s >%s 2>/dev/null" % (svc, prop, tmp))
    try:
        with open(tmp) as f:
            v = f.read().strip()
        os.remove(tmp)
    except OSError:
        return None
    return v or None


def _bars(v, default_max=5):
    """"3/5" や "3" を (3, 5) にする。読めなければ None。"""
    if v is None:
        return None
    try:
        if "/" in v:
            n, m = v.split("/", 1)
            return max(0, int(n)), max(1, int(m))
        return max(0, int(v)), default_max
    except ValueError:
        return None


def wifi():
    if _get("com.lab126.wifid", "cmState") != "CONNECTED":
        return None
    return _bars(_get("com.lab126.wifid", "signalStrength")) or (0, 5)


def lte():
    """LTE でつながっていれば (None, 5)（本数は出さない）。"""
    if _get("com.lab126.wan", "cmState") != "CONNECTED":
        return None
    return (None, 5)


def on_lte():
    """今 LTE で通信しているか。LTE の間は、自作アプリから通信しない（requests・同期・リモート接続が見る）。"""
    return _get("com.lab126.cmd", "activeInterface") == "wan"


LTE_MESSAGE = "LTE でつながっている間は通信しません（Wi-Fi につないでください）"


def status():
    if on_lte():
        return ("lte",) + (lte() or (None, 5))
    b = wifi()
    if b:
        return ("wifi",) + b
    b = lte()
    if b:
        return ("lte",) + b
    return (None, 0, 5)
