# 時計: スマホ（Gadgetbridge）経由で天気を取ってくる
#
# launcher/phone.py で Gadgetbridge とつながり、/sd/config/phone.json の url を取ってきて
# もらう。url は次の形の JSON を返すこと（README の「スマホとつながる」を参照）:
#   {"weather": {"days": [{"d": "2026-12-02", "c": "111", "w": "晴れ 昼前 から くもり",
#                          "pop": 20, "lo": 8, "hi": 17}, ...]}}
#   d は日付（その土地の）、c は気象庁の天気コード、w は天気の文（無くてもよい）、
#   pop は降水確率（%）、lo / hi は最低・最高気温。どれも無くてもよい。
#
# 取ってきたものは /sd/config/clock_weather.json に残し、1 時間たつまでは取りに行かない。
# つながらなかったり取れなかったりしたら、次に起きたときにまた試す。
# ついでに、つながったときに Gadgetbridge が送ってくる時刻で本体の時計も合わせる。
#
# microSD は画面と同じ SPI バスなので、ここの関数は描き始める前に呼ぶこと。

import json
import os
import time

CACHE = "/sd/config/clock_weather.json"
EVERY = 3600 - 120  # 1 時間ごと（起きる時刻が少しずれても、毎時 1 回は取りに行くように）
STALE = 24 * 3600  # これより古い天気は出さない
CONNECT_MS = 10000  # スマホとつながるのを待つ時間


def load():
    """残してある {"fetched": UTC の秒, "data": {...}}。無ければ None。"""
    try:
        with open(CACHE) as f:
            c = json.load(f)
        if isinstance(c, dict) and isinstance(c.get("data"), dict):
            return c
    except (OSError, ValueError):
        pass
    return None


def _save(c):
    try:
        with open(CACHE + ".tmp", "w") as f:
            json.dump(c, f)
        try:
            os.remove(CACHE)
        except OSError:
            pass
        os.rename(CACHE + ".tmp", CACHE)
    except OSError as e:
        print("clock: weather save:", e)


def due(cache):
    if cache is None:
        return True
    try:
        return time.time() - int(cache.get("fetched", 0)) >= EVERY
    except (TypeError, ValueError):
        return True


def configured():
    """スマホから取ってくる準備ができていれば True（BLE があって url が書いてある）。"""
    try:
        from launcher import phone
    except ImportError:  # 古いランチャー
        return False
    return phone.available() and bool(phone.load_conf().get("url"))


def fetch(log=print, feed=None):
    """スマホ経由で取ってきて残す。取れたら新しい cache、取れなければ None。"""
    from launcher import phone

    t0 = time.ticks_ms()
    r = phone.sync(connect_ms=CONNECT_MS, check=feed, log=None, http_ms=10000)
    secs = time.ticks_diff(time.ticks_ms(), t0) / 1000
    if r["diff"] is not None:
        log("weather: clock set by phone (diff %+d s)" % r["diff"])
        _remember_clock()
    data = r["data"]
    if not isinstance(data, dict) or not isinstance(data.get("weather"), dict):
        log("weather: failed in %.1f s: %s" % (secs, r["error"] or (data or {}).get("error") or "no weather"))
        return None
    c = {"fetched": time.time(), "data": data["weather"]}
    _save(c)
    log("weather: fetched in %.1f s" % secs)
    return c


def _remember_clock():
    """時刻を合わせたことを、アプリ同期・時計の Wi-Fi の時刻合わせと同じ場所に残す（設定画面に出る）。"""
    try:
        import esp32

        nvs = esp32.NVS("m5launcher")
        nvs.set_blob("clock", str(time.time()).encode())
        nvs.commit()
    except Exception as e:  # noqa: BLE001
        print("clock: remember clock:", e)


# ---------------------------------------------------------------- 表示する文字

_WORDS = (("晴", "晴"), ("くもり", "曇"), ("曇", "曇"), ("雨", "雨"), ("雪", "雪"))  # 雷・霧などは添え物なので数えない
_KINDS = {"1": "晴", "2": "曇", "3": "雨", "4": "雪"}


def _short(day):
    """天気を短く（「晴のち曇」「曇時々雨」「雨」など）。"""
    w = day.get("w") or ""
    found = []
    i = 0
    while i < len(w):
        for word, short in _WORDS:
            if w.startswith(word, i):
                if not found or found[-1] != short:
                    found.append(short)
                i += len(word) - 1
                break
        i += 1
    if found:
        if len(found) == 1:
            return found[0]
        # 「時々」「一時」「所により」は混じる。それ以外（「のち」「から」「夜」など）は移り変わる
        if "時々" in w or "一時" in w or "所により" in w:
            link = "時々"
        else:
            link = "のち"
        return found[0] + link + found[1]
    code = str(day.get("c") or "")
    return _KINDS.get(code[:1], "")


def _today(cache, today):
    days = cache["data"].get("days") or []
    for d in days:
        if isinstance(d, dict) and d.get("d") == today:
            return d
    return None


def lines(cache, today, two_lines=False):
    """今日の天気の行（文字の並び）。出すものが無ければ None。today は "2026-12-02" の形。"""
    if cache is None:
        return None
    try:
        if time.time() - int(cache.get("fetched", 0)) > STALE:
            return None
        d = _today(cache, today)
    except (TypeError, ValueError, AttributeError):
        return None
    if d is None:
        return None
    head = _short(d)
    nums = []
    hi, lo = d.get("hi"), d.get("lo")
    if isinstance(hi, (int, float)) and isinstance(lo, (int, float)):
        # 「℃」は日本語フォント（EFont）に無いので「度」にする
        nums.append("%d/%d度" % (hi, lo))
    elif isinstance(hi, (int, float)):
        nums.append("最高%d度" % hi)
    elif isinstance(lo, (int, float)):
        nums.append("最低%d度" % lo)
    if isinstance(d.get("pop"), (int, float)):
        nums.append("降水%d%%" % d["pop"])
    tail = " ".join(nums)
    if not head and not tail:
        return None
    if two_lines:
        return [s for s in (head, tail) if s]
    return [" ".join(s for s in (head, tail) if s)]
