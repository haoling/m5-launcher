# 時計: スマホ（Gadgetbridge）経由で天気を取ってくる
#
# launcher/phone.py で Gadgetbridge とつながり、/sd/config/phone.json の url を取ってきて
# もらう。url は次の形の JSON を返すこと（README の「スマホとつながる」を参照）:
#   {"weather": {"days": [{"d": "2026-12-02", "c": "111", "w": "晴れ 昼前 から くもり",
#                          "pop": 20, "lo": 8, "hi": 17, "hum": 60}, ...]}}
#   d は日付（その土地の）、c は気象庁の天気コード、w は天気の文（無くてもよい）、
#   pop は降水確率（%）、lo / hi は最低・最高気温、hum はその日の平均の湿度（%。Open-Meteo の
#   予報など）。どれも無くてもよい。
#
# 取ってきたものは /sd/config/clock_weather.json に残し、1 時間たつまでは取りに行かない。
# つながらなかったり取れなかったりしたら、次に起きたときにまた試す。
# 時計を待たせないよう、BLE は描き始める前にアドバタイズだけしておき（begin）、描き終わって
# から天気を受け取る（finish）。変わっていたら、天気の行だけを書き換える（main.py）。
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


def begin(log=print):
    """BLE を始めてアドバタイズだけしておく（待たない）。時計を描いている間にスマホが
    つないでくるように、描き始める前に呼ぶ。続きは finish()。始められなければ None。"""
    try:
        from launcher import phone

        p = phone.Phone()
        p.start()
        return p, time.ticks_ms()
    except Exception as e:  # noqa: BLE001
        log("weather: ble start: %r" % e)
        return None


def finish(handle, log=print, feed=None):
    """begin() の続き。つながるのを待ち（begin から CONNECT_MS まで）、時刻を合わせ、天気を
    取ってきて残し、BLE を止める。microSD に書くので、描き終わってから呼ぶ。

    (新しい cache か None, 時刻を合わせたずれ（本体 - スマホ、秒）か None) を返す。
    """
    from launcher import phone

    p, t0 = handle
    p.check = feed
    diff = None
    try:
        left = CONNECT_MS - time.ticks_diff(time.ticks_ms(), t0)
        if not p.wait_connect(max(0, left)):
            log("weather: phone not connected in %d s" % (CONNECT_MS // 1000))
            return None, None
        now = p.wait_time(3000)
        if now is not None:
            diff = phone.set_clock(now)
            log("weather: clock set by phone (diff %+d s)" % diff)
            _remember_clock()
        try:
            p.send_battery()
        except Exception:  # noqa: BLE001
            pass
        url = phone.load_conf().get("url")
        body = p.http(url, timeout_ms=10000)
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("weather"), dict):
            log("weather: no weather: %s" % ((data or {}).get("error") if isinstance(data, dict) else "not json"))
            return None, diff
        c = {"fetched": time.time(), "data": data["weather"]}
        _save(c)
        log("weather: fetched in %.1f s" % (time.ticks_diff(time.ticks_ms(), t0) / 1000))
        return c, diff
    except phone.PhoneError as e:
        log("weather: %s" % e)
        return None, diff
    finally:
        p.close()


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


def kinds(day):
    """(主な天気, つなぎ, 次の天気)。天気は "晴" "曇" "雨" "雪" のどれか、つなぎは ">"（のち）か
    "/"（時々）か ""。天気の文（w）があればそれから、無ければ天気コード（c）の頭の数字から決める。"""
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
            return found[0], "", ""
        # 「時々」「一時」「所により」は混じる。それ以外（「のち」「から」「夜」など）は移り変わる
        link = "/" if ("時々" in w or "一時" in w or "所により" in w) else ">"
        return found[0], link, found[1]
    code = str(day.get("c") or "")
    return _KINDS.get(code[:1], ""), "", ""


def icon_token(day):
    """天気の記号の印（"{晴>曇}" "{曇/雨}" "{晴}"）。clock_face.py が絵にして描く。分からなければ ""。"""
    main, link, sub = kinds(day)
    if not main:
        return ""
    return "{" + main + (link + sub if sub else "") + "}"


def _today(cache, today):
    days = cache["data"].get("days") or []
    for d in days:
        if isinstance(d, dict) and d.get("d") == today:
            return d
    return None


def lines(cache, today, two_lines=False):
    """今日の天気の行（文字の並び）。出すものが無ければ None。today は "2026-12-02" の形。

    行の頭の "{晴>曇}" のような印は、clock_face.py が天気の記号（絵）にして描く。"""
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
    head = icon_token(d)  # 天気は文字ではなく記号（絵）で出す
    nums = []
    hi, lo = d.get("hi"), d.get("lo")
    if isinstance(hi, (int, float)) and isinstance(lo, (int, float)):
        # 「°」は「°C」の印、「☂」は降水確率の傘の印。どれも日本語フォント（EFont）に無いので、
        # clock_face.py が図形で描く
        nums.append("%d/%d°" % (hi, lo))
    elif isinstance(hi, (int, float)):
        nums.append("最高%d°" % hi)
    elif isinstance(lo, (int, float)):
        nums.append("最低%d°" % lo)
    if isinstance(d.get("pop"), (int, float)):
        nums.append("☂%d%%" % d["pop"])
    if isinstance(d.get("hum"), (int, float)):
        nums.append("💧%d%%" % d["hum"])  # 「💧」は湿度のしずくの印（clock_face.py が図形で描く）
    tail = " ".join(nums)
    if not head and not tail:
        return None
    if two_lines:
        return [s for s in (head, tail) if s]
    return [" ".join(s for s in (head, tail) if s)]
