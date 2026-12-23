# 時計セイバーの天気: /sd/config/phone.json の url（M5 の時計と同じ JSON）を取って、
# /sd/config/clock_weather.json（apps/clock/clock_weather.py の load() が読む形）に残す。weather.sh から呼ぶ。
#
#   micropython weather.py due  <sd>            取りに行く時なら 0 で終わる（url がある・1 時間たった・失敗から 15 分たった）
#   micropython weather.py save <sd> <ファイル>  curl で取ったものを読んで残す（天気が入っていれば 0）
#   micropython weather.py ble  <sd> <デバイス>  スマホ（Gadgetbridge）に取ってきてもらって残す（取れれば 0）
import json
import sys
import time

_here = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
sys.path.insert(0, _here)

EVERY = 3600 - 120  # 1 時間ごと（apps/clock/clock_weather.py と同じ）
RETRY = 15 * 60  # 取れなかったら、15 分は試さない（スマホが近くに無いとき、起きるたびに 10 秒待たないように）
CONNECT_MS = 10000  # スマホがつないでくるのを待つ時間


def _read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write(path, obj):
    with open(path + ".tmp", "w") as f:
        json.dump(obj, f)
    import os

    try:
        os.remove(path)
    except OSError:
        pass
    os.rename(path + ".tmp", path)


def url(sd):
    c = _read(sd + "/config/phone.json")
    return c.get("url") if isinstance(c, dict) else None


def due(sd):
    if not url(sd):
        return False
    clock = _read(sd + "/config/clock.json")
    if isinstance(clock, dict) and clock.get("weather") is False:  # 時計の設定で天気を消している
        return False
    now = time.time()
    cache = _read(sd + "/config/clock_weather.json")
    try:
        if isinstance(cache, dict) and now - int(cache.get("fetched", 0)) < EVERY:
            return False
    except (TypeError, ValueError):
        pass
    tried = _read(sd + "/config/clock_weather.try")
    try:
        if isinstance(tried, (int, float)) and 0 <= now - tried < RETRY:
            return False
    except TypeError:
        pass
    return True


def tried(sd):
    try:
        _write(sd + "/config/clock_weather.try", time.time())
    except OSError:
        pass


def save(sd, body):
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("weather"), dict):
        print("weather: no weather in the answer")
        return False
    _write(sd + "/config/clock_weather.json", {"fetched": time.time(), "data": data["weather"]})
    return True


def ble(sd, dev):
    from gblink import Gadgetbridge, HciError, Peripheral, log, now_ms, since

    t0 = now_ms()
    p = Peripheral(dev)
    try:
        p.setup()
        gb = Gadgetbridge(p)
        p.advertise(True)
        if not gb.wait_ready(CONNECT_MS):
            log("weather: phone not connected in %d s" % (CONNECT_MS // 1000))
            return False
        if gb.time is not None:
            log("weather: clock diff %+d s (Kindle - phone)" % (time.time() - gb.time))
        body = gb.http(url(sd), timeout_ms=10000)
        ok = save(sd, body)
        log("weather: %s in %.1f s" % ("fetched" if ok else "failed", since(t0) / 1000))
        return ok
    except (HciError, OSError) as e:
        log("weather: %s" % (e,))
        return False
    finally:
        p.close()


def main(argv):
    cmd, sd = argv[1], argv[2].rstrip("/")
    if cmd == "due":
        return 0 if due(sd) else 1
    tried(sd)
    if cmd == "save":
        with open(argv[3], "rb") as f:
            body = f.read().decode()
        return 0 if save(sd, body) else 1
    if cmd == "ble":
        return 0 if ble(sd, argv[3]) else 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
