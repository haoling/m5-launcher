# Kindle の通信の状態（M5 ランチャーのヘッダーに出す）: Wi-Fi か LTE か、アンテナの本数。
#
#   status() -> (種類, 本数, 最大)   種類は "wifi" / "lte" / None（つながっていない）
#
# Wi-Fi: lipc の com.lab126.wifid の cmState（CONNECTED ならつながっている）と signalStrength（"3/5" の形）。
# LTE:   com.lab126.wan の値（WAN_PROPS の順に試す。Kindle のファームで名前が違うため）。
# lipc-get-prop を毎回起動するので、呼ぶのは 1 分に 1 回くらいにする。
import os

SIM = os.getenv("M5K_SIM") == "1"

# LTE がつながっているかを見る値（読めて、値が CONNECT_WORDS のどれかを含めばつながっている）
WAN_STATE_PROPS = ("dataState", "state", "powerState")
CONNECT_WORDS = ("CONNECTED", "connected", "UP", "up", "ON_DATA", "DATA")
# LTE の電波の強さ（"3/5" か数字）
WAN_SIGNAL_PROPS = ("signalStrength", "signal", "bars")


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
    for p in WAN_STATE_PROPS:
        v = _get("com.lab126.wan", p)
        if v is None:
            continue
        if not any(w in v for w in CONNECT_WORDS):
            return None
        for s in WAN_SIGNAL_PROPS:
            b = _bars(_get("com.lab126.wan", s))
            if b:
                return b
        return (0, 5)
    return None


def status():
    b = wifi()
    if b:
        return ("wifi",) + b
    b = lte()
    if b:
        return ("lte",) + b
    return (None, 0, 5)
