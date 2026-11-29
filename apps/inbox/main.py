# 受け取り箱: ブラウザから送られたファイルを受け取って microSD に入れる
#
# Cloudflare Workers の受け取り箱（workers/inbox）に、この端末あてのファイルが届いていたら
# 取り込み、箱から消す。起動している間は待ち受け、新しく届いたものもその場で取り込む。
# 画面の QR コードをスマホで読み取ると、この端末へ送る送信ページ（Pages の send.html）が開く。
#
# 設定（microSD の /sd/config/inbox.json。無くてもよい）:
#   {
#     "server": "https://m5-inbox.poko.be/",  受け取り箱の URL（省略時はこの値）
#     "dest": "/books",                        取り込む先のフォルダ（省略時は /books）
#     "name": "M5Paper",                       送信ページに出す名前（省略時は機種名）
#     "wait_minutes": 10                       待ち受ける時間（0 なら届いていた分だけ取り込んで終わる）
#   }
# 端末 ID（id）と受け取り鍵（key）は初回に作って同じファイルに書き足す。
# 端末 ID は Crockford の base32 の 12 文字（最後の 1 文字はチェック文字）で、QR コードの下に
# ABCD-EFGH-JKMN のように出す。PC からは、送信ページにこれを打ち込んでペアリングする。
# 別の端末の microSD にこのファイルを写すときは、id と key の行を消すこと（同じ箱を取り合ってしまう）。
#
# Wi-Fi の設定は同期アプリと同じ（/sd/config/wifi.json、無ければ UIFlow2 の設定）。

import gc
import json
import os
import time

import M5
import launcher
from launcher import gfx
from launcher.console import Console

DEFAULT_SERVER = "https://m5-inbox.poko.be/"
DEFAULT_PAGES = "https://haoling.github.io/m5-launcher/"
CONF = "/sd/config/inbox.json"
SEEN = "/sd/config/inbox_seen.json"  # 受け取った fid（KV の一覧が遅れて古いものを返しても二重に取り込まない）
POLL_MS = 20000

con = Console(title="受け取り箱")


# ---------------------------------------------------------------- ファイル操作


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def makedirs(path):
    cur = ""
    for part in path.strip("/").split("/"):
        cur += "/" + part
        if not exists(cur):
            os.mkdir(cur)


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    with open(path + ".tmp", "w") as f:
        json.dump(data, f)
    if exists(path):
        os.remove(path)
    os.rename(path + ".tmp", path)


_BAD = '\\:*?"<>|'


def clean_part(s):
    s = "".join("_" if (c in _BAD or ord(c) < 32) else c for c in s).strip()
    return "" if s in (".", "..") else s


def dest_path(dest, d, name):
    """取り込む先のパス。送る側が決めたフォルダも microSD の外へは出さない。"""
    parts = [clean_part(p) for p in (dest + "/" + (d or "")).split("/")]
    parts = [p for p in parts if p]
    name = clean_part(name.split("/")[-1]) or "file"
    return "/sd/" + "/".join(parts + [name])


def human(n):
    if n is None:
        return "?"
    if n < 1024 * 1024:
        return "%d KB" % ((n + 1023) // 1024)
    return "%.1f MB" % (n / 1024 / 1024)


# ---------------------------------------------------------------- ネットワーク


def wifi_networks():
    conf = load_json("/sd/config/wifi.json")
    if conf:
        return conf.get("networks") or [conf]
    try:
        import esp32

        nvs = esp32.NVS("uiflow")
        return [{"ssid": nvs.get_str("ssid0"), "password": nvs.get_str("pswd0")}]
    except Exception:  # noqa: BLE001
        return []


def connect_wifi():
    import network

    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return True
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
                return True
            time.sleep_ms(200)
        wlan.disconnect()
        con.print("つながりませんでした")
    return False


def fail(r):
    try:
        msg = r.json().get("error") or ""
    except Exception:  # noqa: BLE001
        msg = ""
    r.close()
    raise OSError("HTTP %d %s" % (r.status_code, msg))


def api(method, url, body=None, headers=None):
    import requests

    h = {"Content-Type": "application/json"} if body is not None else {}
    if headers:
        h.update(headers)
    r = requests.request(method, url, data=json.dumps(body) if body is not None else None, headers=h)
    if r.status_code >= 300:
        fail(r)
    try:
        return r.json()
    finally:
        r.close()


def download(url, key, path):
    """一時ファイルに落としてから置き換える。無ければ（受け取り済み・期限切れ）False。"""
    import requests

    r = requests.get(url, headers={"Authorization": "Bearer " + key})
    if r.status_code == 404:
        r.close()
        return False
    if r.status_code != 200:
        fail(r)
    tmp = path + ".part"
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = r.raw.read(4096)
                if not chunk:
                    break
                f.write(chunk)
    finally:
        r.close()
    if exists(path):
        os.remove(path)
    os.rename(tmp, path)
    return True


# ---------------------------------------------------------------- 端末 ID


def random_text(n):
    chars = "abcdefghijklmnopqrstuvwxyz0123456789"
    return "".join(chars[b % 36] for b in os.urandom(n))


ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford の base32（I・L・O・U を除く）


def luhn_ok(text):
    """Luhn mod 32。チェック文字まで含めて足すと 32 の倍数になる。"""
    total = 0
    factor = 1
    for c in reversed(text):
        add = factor * ALPHABET.index(c)
        factor = 1 if factor == 2 else 2
        total += add // 32 + add % 32
    return total % 32 == 0


def valid_id(text):
    return isinstance(text, str) and len(text) == 12 and all(c in ALPHABET for c in text) and luhn_ok(text)


def new_id():
    """乱数 11 文字（55 ビット）+ チェック文字 1 文字。"""
    body = "".join(ALPHABET[b % 32] for b in os.urandom(11))
    for c in ALPHABET:
        if luhn_ok(body + c):
            return body + c


def format_id(text):
    return text[0:4] + "-" + text[4:8] + "-" + text[8:12]


def load_conf():
    conf = load_json(CONF, {}) or {}
    if not valid_id(conf.get("id")) or not conf.get("key"):
        conf["id"] = new_id()
        conf["key"] = random_text(40)
        makedirs("/sd/config")
        save_json(CONF, conf)
    server = conf.get("server") or DEFAULT_SERVER
    if not server.endswith("/"):
        server += "/"
    conf["server"] = server
    return conf


def send_url(conf):
    """QR コードに入れる送信ページの URL。"""
    pages = (load_json("/sd/config/launcher.json", {}) or {}).get("repo") or DEFAULT_PAGES
    if not pages.endswith("/"):
        pages += "/"
    url = pages + "send.html#d=" + conf["id"]
    if conf["server"] != DEFAULT_SERVER:
        url += "&s=" + conf["server"]
    return url


# ---------------------------------------------------------------- 画面


def draw_qr(conf):
    """QR コードを描き、ログを出す場所をその横（Core2）か下（Paper）に寄せる。"""
    lcd = M5.Lcd
    url = send_url(conf)
    w, h = con.w, con.h
    top = con.top
    font = gfx.font(gfx.LARGE)
    id_h = gfx.font_h(font) + 4
    if w > h:  # Core2（横長）: 右に QR と端末 ID、左にログ
        size = min(h - top - id_h - 16, w // 2 - 8)
        x, y = w - size - 6, top + 6
        con.w = x - 8
    else:  # Paper（縦長）: 上に QR と端末 ID、下にログ
        size = min(w - 160, 360)
        x, y = (w - size) // 2, top + 8
    # 液晶は背景が黒いので、白い余白（クワイエットゾーン）ごと描く
    lcd.fillRect(x - 6, y - 6, size + 12, size + 12, 0xFFFFFF)
    lcd.setTextColor(0x000000, 0xFFFFFF)
    try:
        lcd.drawQR(url, x, y, size)
    except Exception as e:  # noqa: BLE001  QR を描けないファームでも動くように
        print("qr:", e)
        lcd.setFont(gfx.font())
        lcd.drawString("QR なし", x + 4, y + 4)
    # 手で打つ人のために、端末 ID を QR コードの下に出す
    lcd.setFont(font)
    lcd.setTextColor(con.fg, con.bg)
    lcd.drawCenterString(format_id(conf["id"]), x + size // 2, y + size + 10)
    if w <= h:
        con.top = y + size + 10 + id_h + 8
    con.rows = max(1, (con.h - con.top) // con.line_h)
    con.lines = []
    print("send:", url)


def stop_requested():
    M5.update()
    if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
        return True
    try:
        return M5.Touch.getCount() > 0
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 受け取り


def receive(conf, seen):
    """届いているファイルを取り込む。取り込んだ数を返す。"""
    base = conf["server"] + "api/devices/" + conf["id"] + "/files"
    files = api("GET", base).get("files", [])
    got = 0
    for f in sorted(files, key=lambda f: f.get("t") or 0):
        fid = f["fid"]
        if fid in seen:
            continue
        path = dest_path(conf.get("dest") or "/books", f.get("dir"), f.get("name") or fid)
        con.print("↓ %s (%s)" % (path[4:], human(f.get("size"))))
        makedirs(path.rsplit("/", 1)[0])
        gc.collect()
        ok = download(base + "/" + fid, conf["key"], path)
        if not ok:
            con.print("  （もうありません）")
        seen[fid] = f.get("t") or 0
        save_json(SEEN, seen)
        try:
            api("DELETE", base + "/" + fid)
        except Exception as e:  # noqa: BLE001  消せなくても、期限が来れば消える
            print("delete:", e)
        if ok:
            got += 1
    return got


def prune(seen):
    """古いものから捨てて 200 件までにする（端末の時計は合っていないことがあるので、箱に入った時刻で並べる）。"""
    for fid in sorted(seen, key=lambda k: seen[k])[:-200]:
        del seen[fid]


def main():
    if not exists("/sd"):
        con.print("microSD が読めません")
        return
    conf = load_conf()
    gfx.epd_mode("quality")
    draw_qr(conf)
    gfx.epd_mode("fast")

    if not connect_wifi():
        con.print("Wi-Fi の設定を確認してください")
        con.print("(/sd/config/wifi.json)")
        return

    name = conf.get("name") or ("M5Paper" if launcher.device() == "paper" else "M5Core2")
    api("POST", conf["server"] + "api/devices", {"id": conf["id"], "key": conf["key"], "name": name})
    con.print("端末名: " + name)

    seen = load_json(SEEN, {}) or {}
    prune(seen)
    total = receive(conf, seen)

    minutes = conf.get("wait_minutes", 10)
    if not minutes:
        con.print("受け取り %d 件" % total)
        return
    con.print("待ち受け中（%d 分）" % minutes)
    con.print("押す/触ると終わります")
    end = time.ticks_add(time.ticks_ms(), int(minutes * 60000))
    next_poll = time.ticks_add(time.ticks_ms(), POLL_MS)
    errors = 0
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        if stop_requested():
            return True
        if time.ticks_diff(time.ticks_ms(), next_poll) >= 0:
            try:
                total += receive(conf, seen)
                errors = 0
            except Exception as e:  # noqa: BLE001  一時的な失敗は次の回にやり直す
                errors += 1
                con.print("エラー: " + str(e))
                if errors >= 5:
                    break
            next_poll = time.ticks_add(time.ticks_ms(), POLL_MS)
        time.sleep_ms(30)
    con.print("終わりました（受け取り %d 件）" % total)


try:
    stopped = main()
except Exception as e:  # noqa: BLE001
    stopped = False
    con.print("エラー: " + str(e))
if not stopped:  # 押して終わらせたときは、そのまま戻る
    con.print("押す/触るとランチャーへ戻ります")
    con.wait_input(timeout_ms=15000)
