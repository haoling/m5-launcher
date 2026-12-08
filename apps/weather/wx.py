# 天気: データ（スマホ経由で取ってくる・残す・読みやすくする）
#
# launcher/phone.py で Gadgetbridge とつながり、/sd/config/phone.json の url に
# detail=1 を付けて取ってきてもらう。url は時計と同じ形の JSON に、次の細かいものを
# 足して返すこと（無ければその欄を出さないだけ）:
#   days[].wind  風（今日〜明後日）
#   days[].ph    days[].pops のそれぞれが始まる時（0・6・12・18）
#   days[].rel   週間予報の信頼度（A・B・C）
#   days[].loR / hiR  最低・最高気温の幅 [下, 上]
#   normal       平年の最低・最高気温 {"lo": 5.5, "hi": 13.4}
# 湿度（Open-Meteo の予報など）は、あれば出す:
#   days[].hum   その日の平均の湿度（%。時計と同じ）
#   days[].humR  その日の湿度の幅 [最小, 最大]（%）
#
# 取ってきたものは /sd/config/weather.json に残し、次に開いたときはまずそれを出す。

import json
import os
import time

CACHE = "/sd/config/weather.json"
CONNECT_MS = 15000

# MicroPython の time.time() の起点（ESP32 は版によって 2000 年か 1970 年）
_EPOCH_OFS = 0 if time.gmtime(0)[0] == 1970 else 946684800
WEEKDAYS = ("月", "火", "水", "木", "金", "土", "日")


_offset = None


def utc_offset():
    """UTC からの時差（秒）。/sd/config/launcher.json の "utc_offset"（時間）。省略時は 9。

    microSD は画面と同じ SPI バスにあり、画面の書き込み中（startWrite〜endWrite）に読むと
    固まる。描く途中でも呼ばれるので、最初の 1 回だけ読んで覚えておく（main.py が描く前に呼ぶ）。
    """
    global _offset
    if _offset is None:
        try:
            with open("/sd/config/launcher.json") as f:
                _offset = int(float(json.load(f).get("utc_offset", 9)) * 3600)
        except (OSError, ValueError, TypeError, AttributeError):
            _offset = 9 * 3600
    return _offset


def load():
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
        os.mkdir("/sd/config")
    except OSError:
        pass
    try:
        with open(CACHE + ".tmp", "w") as f:
            json.dump(c, f)
        try:
            os.remove(CACHE)
        except OSError:
            pass
        os.rename(CACHE + ".tmp", CACHE)
    except OSError as e:
        print("weather: save:", e)


def phone_url():
    """取ってくる url（detail=1 付き）。準備ができていなければ (None, 理由)。"""
    try:
        from launcher import phone
    except ImportError:
        return None, "ランチャーが古いです（アプリ同期で更新してください）"
    if not phone.available():
        return None, "このファームには bluetooth が入っていません"
    url = phone.load_conf().get("url")
    if not url:
        return None, "/config/phone.json に url を書いてください"
    return url + ("&" if "?" in url else "?") + "detail=1", None


def fetch(check=None):
    """スマホ経由で取ってきて残す。(新しい cache か None, 失敗の理由か None)。"""
    url, why = phone_url()
    if url is None:
        return None, why
    from launcher import phone

    r = phone.sync(url=url, connect_ms=CONNECT_MS, check=check, http_ms=15000)
    data = r["data"]
    if not isinstance(data, dict) or not isinstance(data.get("weather"), dict):
        why = r["error"] or (data.get("error") if isinstance(data, dict) else None) or "天気が入っていません"
        return None, why
    c = {"fetched": time.time(), "data": data["weather"]}
    _save(c)
    return c, None


# ---------------------------------------------------------------- 日付


def today_str():
    t = time.gmtime(time.time() + utc_offset())
    return "%04d-%02d-%02d" % (t[0], t[1], t[2])


def date_label(d, today=None):
    """"2026-12-02" → ("明日", "12/2（水）")。"""
    try:
        y, m, dd = int(d[0:4]), int(d[5:7]), int(d[8:10])
        wd = WEEKDAYS[time.gmtime(time.mktime((y, m, dd, 0, 0, 0, 0, 0)))[6]]
        md = "%d/%d（%s）" % (m, dd, wd)
    except (ValueError, IndexError, OverflowError):
        return "", d
    rel = ""
    if today:
        try:
            ty, tm, td = int(today[0:4]), int(today[5:7]), int(today[8:10])
            n = (time.mktime((y, m, dd, 0, 0, 0, 0, 0)) - time.mktime((ty, tm, td, 0, 0, 0, 0, 0))) // 86400
            rel = {0: "今日", 1: "明日", 2: "明後日"}.get(n, "")
        except (ValueError, OverflowError):
            pass
    return rel, md


def report_label(at):
    """"2026-12-01T17:00:00+09:00" → "12/1 17時発表"。"""
    try:
        return "%d/%d %d時発表" % (int(at[5:7]), int(at[8:10]), int(at[11:13]))
    except (ValueError, TypeError, IndexError):
        return ""


def fetched_label(c):
    if not c:
        return ""
    try:
        t = time.gmtime(int(c["fetched"]) + utc_offset())
        return "%d/%d %d:%02d 取得" % (t[1], t[2], t[3], t[4])
    except (KeyError, ValueError, TypeError):
        return ""


def days_from(c, today):
    """今日から先の日の並び（古い日は飛ばす）。"""
    if not c:
        return []
    return [d for d in (c["data"].get("days") or []) if isinstance(d, dict) and str(d.get("d", "")) >= today]


# ---------------------------------------------------------------- 天気の分類（アイコンと短い言葉）
#
# 天気は「主な天気」「つなぎ（時々・のち）」「次の天気」に分ける。主な天気などは
# "晴" "曇" "雨" "雪" のどれか。天気の文（w）があればそれから、無ければ気象庁の
# 天気コード（c）から決める。

_WORDS = (("晴", "晴"), ("くもり", "曇"), ("曇", "曇"), ("雨", "雨"), ("雪", "雪"))
_KINDS = {"1": "晴", "2": "曇", "3": "雨", "4": "雪"}
# 2 桁目が 0（「時々」「一時」）のときの 3 桁目 → 次の天気
_SUB0 = {
    "1": {"1": "曇", "2": "雨", "3": "雨", "4": "雪", "5": "雪", "6": "雨", "7": "雨", "8": "雨"},
    "2": {"1": "晴", "2": "雨", "3": "雨", "4": "雪", "5": "雪", "6": "雨", "7": "雨", "8": "雨"},
    "3": {"1": "晴", "2": "曇", "3": "雪", "4": "雪"},
    "4": {"1": "晴", "2": "曇", "3": "雨"},
}
# 2 桁目が 1（「のち」）のときの 3 桁目 → 次の天気
_SUB1 = {
    "1": {"0": "曇", "1": "曇", "2": "雨", "3": "雨", "4": "雨", "5": "雪", "6": "雪", "7": "雪", "8": "雨", "9": "雨"},
    "2": {"0": "晴", "1": "晴", "2": "雨", "3": "雨", "4": "雨", "5": "雪", "6": "雪", "7": "雪", "8": "雨", "9": "雨"},
    "3": {"1": "晴", "3": "曇", "4": "雪", "5": "雪"},
    "4": {"1": "晴", "3": "曇", "4": "雨"},
}


def kinds(day):
    """(主な天気, つなぎ, 次の天気)。つなぎは "時々" / "のち" / ""。分からなければ ("", "", "")。"""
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
        link = "時々" if ("時々" in w or "一時" in w or "所により" in w) else "のち"
        return found[0], link, found[1]
    c = str(day.get("c") or "")
    if len(c) != 3:
        return "", "", ""
    main = _KINDS.get(c[0], "")
    if c[1] == "0" and c[2] != "0":
        sub = _SUB0.get(c[0], {}).get(c[2], "")
        return main, ("時々" if sub else ""), sub
    if c[1] == "1":
        sub = _SUB1.get(c[0], {}).get(c[2], "")
        return main, ("のち" if sub else ""), sub
    return main, "", ""


def short(day):
    main, link, sub = kinds(day)
    return main + link + sub


def num(v):
    return v if isinstance(v, (int, float)) else None


def temps(day):
    """(最高, 最低) の文字。無ければ "-"。"""
    hi, lo = num(day.get("hi")), num(day.get("lo"))
    return ("%d" % hi if hi is not None else "-"), ("%d" % lo if lo is not None else "-")


def humidity(day, wide=True):
    """湿度の文字（"湿度 60%" や、wide なら "湿度 60% (45~80)"）。無ければ ""。"""
    h = num(day.get("hum"))
    r = day.get("humR")
    if not (isinstance(r, (list, tuple)) and len(r) == 2 and num(r[0]) is not None and num(r[1]) is not None):
        r = None
    if h is None and r is None:
        return ""
    # 「〜」は日本語フォントに無いので ASCII の「~」
    if h is None:
        return "湿度 %d~%d%%" % (r[0], r[1])
    if r and wide:
        return "湿度 %d%% (%d~%d)" % (h, r[0], r[1])
    return "湿度 %d%%" % h


def pop_slots(day):
    """6 時間ごとの降水確率 [(始まりの時, 確率か None)] を 0・6・12・18 時の 4 つにそろえる。"""
    slots = {0: None, 6: None, 12: None, 18: None}
    pops = day.get("pops") or []
    hours = day.get("ph") or []
    if hours and len(hours) == len(pops):
        for h, p in zip(hours, pops):
            if h in slots:
                slots[h] = p
    elif pops:
        # 時が分からない（細かいもの無しの応答）: 後ろ（夜）から詰める
        for h, p in zip((18, 12, 6, 0), reversed(pops)):
            slots[h] = p
    return [(h, slots[h]) for h in (0, 6, 12, 18)]
