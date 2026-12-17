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


def wifi(get=None):
    get = get or _get
    if get("com.lab126.wifid", "cmState") != "CONNECTED":
        return None
    return _bars(get("com.lab126.wifid", "signalStrength")) or (0, 5)


def lte(get=None):
    """LTE でつながっていれば (None, 5)（本数は出さない）。"""
    get = get or _get
    if get("com.lab126.wan", "cmState") != "CONNECTED":
        return None
    return (None, 5)


def on_lte(get=None):
    """今 LTE で通信しているか。LTE の間は、自作アプリから通信しない（requests・同期・リモート接続が見る）。"""
    return (get or _get)("com.lab126.cmd", "activeInterface") == "wan"


LTE_MESSAGE = "LTE でつながっている間は通信しません（Wi-Fi につないでください）"


def status(get=None):
    if on_lte(get):
        return ("lte",) + (lte(get) or (None, 5))
    b = wifi(get)
    if b:
        return ("wifi",) + b
    b = lte(get)
    if b:
        return ("lte",) + b
    return (None, 0, 5)


# ヘッダー用: lipc-get-prop は Wi-Fi が切れた直後などに何秒も返らないことがあり、スリープから戻ったときの
# 描き直しを 10 秒も止めていた。そこで裏で読ませてファイルに置き、ヘッダーは前に読めた値を出す
CACHE = "/var/tmp/m5k-net.txt"
_PROPS = (
    ("com.lab126.cmd", "activeInterface"),
    ("com.lab126.wifid", "cmState"),
    ("com.lab126.wifid", "signalStrength"),
    ("com.lab126.wan", "cmState"),
)


def refresh():
    """裏で lipc を読ませる（待たない）。終わると CACHE が新しくなる。"""
    if SIM:
        return
    cmd = "; ".join('echo "%s %s=$(lipc-get-prop %s %s 2>/dev/null)"' % (sv, pr, sv, pr) for sv, pr in _PROPS)
    os.system("(%s) >%s.tmp 2>/dev/null && mv %s.tmp %s &" % (cmd, CACHE, CACHE, CACHE))


def _read_cache():
    try:
        with open(CACHE) as f:
            text = f.read()
    except OSError:
        return None
    vals = {}
    for line in text.split("\n"):
        if "=" in line:
            k, v = line.split("=", 1)
            vals[k] = v.strip() or None
    return vals


def status_cached():
    """前に裏で読めた通信の状態（status と同じ形）。読み直しも頼む。まだ一度も読めていなければ、その場で読む。"""
    if SIM:
        return status()
    vals = _read_cache()
    refresh()
    if vals is None:
        return status()
    return status(lambda sv, pr: vals.get("%s %s" % (sv, pr)))
