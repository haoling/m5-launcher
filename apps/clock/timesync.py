# 時計: Wi-Fi で時刻を合わせる
#
# アプリ同期と同じ方法: 配信元（/sd/config/launcher.json の "repo"）の apps/index.json を
# 取りに行き、応答の Date ヘッダーで本体の時計を合わせる（RTC にも書き込まれる）。
# 合わせた時刻は NVS（m5launcher の "clock"）に残す（本体情報でも表示される）。
# Wi-Fi の設定もアプリ同期と同じ（/sd/config/wifi.json、無ければ UIFlow2 の設定）。

import json
import time

import esp32

DEFAULT_REPO = "https://haoling.github.io/m5-launcher/"
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def wifi_networks():
    conf = _load_json("/sd/config/wifi.json")
    if conf:
        return conf.get("networks") or [conf]
    try:
        nvs = esp32.NVS("uiflow")
        return [{"ssid": nvs.get_str("ssid0"), "password": nvs.get_str("pswd0")}]
    except Exception:  # noqa: BLE001
        return []


def connect_wifi(con):
    import network

    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return wlan
    for net in wifi_networks():
        ssid = net.get("ssid")
        if not ssid:
            continue
        con.print("Wi-Fi: " + ssid + " に接続中…")
        wlan.connect(ssid, net.get("password", ""))
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 20000:
            if wlan.isconnected():
                con.print("接続しました")
                return wlan
            time.sleep_ms(200)
        wlan.disconnect()
        con.print("つながりませんでした")
    wlan.active(False)
    return None


def parse_http_date(text):
    """"Sun, 29 Nov 2026 14:25:33 GMT" を UTC の秒（time.mktime と同じ基準）にする。"""
    parts = text.split()
    day = int(parts[1])
    month = _MONTHS.index(parts[2]) + 1
    year = int(parts[3])
    h, m, s = (int(x) for x in parts[4].split(":"))
    return time.mktime((year, month, day, h, m, s, 0, 0))


def last_set():
    """最後に時刻を合わせた時刻（UTC の秒）。まだなら None。"""
    buf = bytearray(16)
    try:
        n = esp32.NVS("m5launcher").get_blob("clock", buf)
        return int(buf[:n].decode())
    except (OSError, ValueError):
        return None


def sync(con):
    """時刻を合わせる。合わせられたら True。経過は con（Console）に出す。"""
    import machine
    import requests

    conf = _load_json("/sd/config/launcher.json") or {}
    base = conf.get("repo") or DEFAULT_REPO
    if not base.endswith("/"):
        base += "/"
    wlan = connect_wifi(con)
    if wlan is None:
        con.print("Wi-Fi の設定を確認してください")
        con.print("(/sd/config/wifi.json)")
        return False
    try:
        con.print("配信元に問い合わせ中…")
        r = requests.get(base + "apps/index.json")
        try:
            headers = getattr(r, "headers", None) or {}
            date = None
            for k in headers:
                if k.lower() == "date":
                    date = headers[k]
        finally:
            r.close()
        if not date:
            con.print("時刻が分かりませんでした（Date ヘッダーが無い）")
            return False
        utc = parse_http_date(date)
        diff = utc - time.time()
        was_set = time.gmtime()[0] >= 2024
        if not was_set or abs(diff) >= 2:
            t = time.gmtime(utc)
            # (年, 月, 日, 曜日, 時, 分, 秒, マイクロ秒)。UTC で渡すと RTC にも書き込まれる
            machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
        nvs = esp32.NVS("m5launcher")
        nvs.set_blob("clock", str(utc).encode())
        nvs.commit()
        if not was_set:
            con.print("時刻を合わせました")
        elif abs(diff) >= 2:
            con.print("時刻を合わせました（%d 秒%s）" % (abs(diff), "遅れていた" if diff > 0 else "進んでいた"))
        else:
            con.print("時刻は合っていました")
        return True
    except Exception as e:  # noqa: BLE001
        con.print("失敗しました: " + str(e))
        return False
    finally:
        wlan.active(False)
