# Kindle の通信の状態（M5 ランチャーのヘッダーに出す）: Wi-Fi か LTE か、アンテナの本数。
#
#   status() -> (種類, 本数, 最大)   種類は "wifi" / "lte" / None（つながっていない）
#
# 実機（Oasis、FW 5.18.2.1.1）で確かめた値:
# - com.lab126.cmd activeInterface: 今使っている方（"wifi" など）
# - com.lab126.wifid cmState（CONNECTED でつながっている）、signalStrength（"5/5" の形）
# - com.lab126.wan cmState（Wi-Fi のときは READY）、dataState・powerState（数字）。電波の強さの値は無い
#   → LTE のアンテナの本数は、run.sh が wan の知らせを待って WAN_SIGNAL に書いたものを読む（無ければ本数は出さない）
# lipc-get-prop を毎回起動するので、呼ぶのは 1 分に 1 回くらいにする。
import os

SIM = os.getenv("M5K_SIM") == "1"

WAN_SIGNAL = "/var/tmp/m5k-wan-signal"  # LTE のアンテナ（"3/5" の形）。run.sh が書く


def _get(svc, prop):
    """lipc-get-prop の答え（前後の空白を取る）。読めなければ None。"""
    if SIM:
        return os.getenv("M5K_NET_" + prop)
    try:
        f = os.popen("lipc-get-prop %s %s 2>/dev/null" % (svc, prop))
        try:
            v = f.read().strip()
        finally:
            f.close()
    except Exception:  # noqa: BLE001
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
    """LTE でつながっていれば (本数, 最大)。本数が分からなければ (None, 5)。"""
    if _get("com.lab126.wan", "cmState") != "CONNECTED":
        return None
    try:
        with open(WAN_SIGNAL) as f:
            return _bars(f.read().strip()) or (None, 5)
    except OSError:
        return (None, 5)


def status():
    if _get("com.lab126.cmd", "activeInterface") == "wan":
        b = lte()
        if b:
            return ("lte",) + b
    b = wifi()
    if b:
        return ("wifi",) + b
    b = lte()
    if b:
        return ("lte",) + b
    return (None, 0, 5)
