# 受け取り箱: ブラウザから送られたファイルを受け取って microSD に入れる
#
# Cloudflare Workers の受け取り箱（workers/inbox）に、この端末あてのファイルが届いていたら
# 取り込み、箱から消して終わる（待ち受けはしない。届いたかどうかは、もう一度起動して確かめる）。
# 画面の QR コードをスマホで読み取ると、この端末へ送る送信ページ（Pages の send.html）が開く。
#
# 設定（microSD の /sd/config/inbox.json。無くてもよい）:
#   {
#     "server": "https://m5-inbox.poko.be/",  受け取り箱の URL（省略時はこの値）
#     "dest": "/books",                        取り込む先のフォルダ（省略時は /books）
#     "name": "M5Paper"                        送信ページに出す名前（省略時は機種名）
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
# 受け取った本（.m5b と、分けた本の中身 .m5b1, .m5b2, …）の SHA-256 と大きさ: {"files": {パス: [SHA-256, 大きさ]},
# "sent": 受け取り箱に最後に知らせた中身}。受け取り箱に「持っているもの」を知らせると、送る側が同じものを
# 送らずに済む。箱に同じものが届いていたら、受け取らずに消す。
HASHES = "/sd/config/inbox_hashes.json"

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


def request(method, url, **kw):
    """回数制限（429）のときは、少し待ってからやり直す"""
    import requests

    for i in range(6):
        r = requests.request(method, url, **kw)
        if r.status_code != 429 or i == 5:
            return r
        r.close()
        print("inbox: 429, wait")
        time.sleep(10 + i * 5)


def api(method, url, body=None, headers=None):
    h = {"Content-Type": "application/json"} if body is not None else {}
    if headers:
        h.update(headers)
    r = request(method, url, data=json.dumps(body) if body is not None else None, headers=h)
    if r.status_code >= 300:
        fail(r)
    try:
        return r.json()
    finally:
        r.close()


def download(url, key, path, size=None, progress=None):
    """一時ファイルに落としてから置き換える。中身の SHA-256（16 進）を返す。
    無ければ（受け取り済み・期限切れ）None。progress(受け取った, 全体) を、読み込むたびに呼ぶ。"""
    import binascii
    import hashlib

    r = request("GET", url, headers={"Authorization": "Bearer " + key})
    if r.status_code == 404:
        r.close()
        return None
    if r.status_code != 200:
        fail(r)
    tmp = path + ".part"
    h = hashlib.sha256()
    try:
        got = 0
        with open(tmp, "wb") as f:
            while True:
                chunk = r.raw.read(4096)
                if not chunk:
                    break
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                if progress:
                    progress(got, size)
    finally:
        r.close()
    if exists(path):
        os.remove(path)
    os.rename(tmp, path)
    return binascii.hexlify(h.digest()).decode()


def is_book(name):
    """.m5b と、分けた本の中身（.m5b1, .m5b2, …）・フォント（.m5bf）"""
    n = name.lower()
    i = n.rfind(".m5b")
    return i >= 0 and (i + 4 == len(n) or n[i + 4 :].isdigit() or n[i + 4 :] == "f")


def is_part(name):
    """分けた本の中身とフォント（目次より先に取り込む）"""
    n = name.lower()
    i = n.rfind(".m5b")
    return i >= 0 and i + 4 < len(n) and (n[i + 4 :].isdigit() or n[i + 4 :] == "f")


def file_size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return None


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


def set_last_line(text):
    """ログの最後の行を書き換える（進み具合の表示に使う）。"""
    if not con.lines:
        return
    lcd = M5.Lcd
    y = con.top + (len(con.lines) - 1) * con.line_h
    lcd.setFont(con.font)
    lcd.setTextColor(con.fg, con.bg)
    # 電子ペーパーは描くたびに書き換えが走るので、消すのと描くのを 1 回の書き換えにまとめる
    lcd.startWrite()
    try:
        lcd.fillRect(0, y, con.w, con.line_h, con.bg)
        lcd.drawString(text, con.margin, y)
    finally:
        lcd.endWrite()
    con.lines[-1] = text


class Progress:
    """「  45%（1.2 MB / 2.7 MB）」の行を出す。書き換えは一定の時間ごと
    （電子ペーパーは書き換えが遅いので 2 秒ごと、液晶は 0.5 秒ごと）と、終わったとき。"""

    def __init__(self):
        self.interval = 2000 if gfx.is_epd() else 500
        self.last = time.ticks_ms()
        con.print("  0%")

    def __call__(self, got, size):
        if not size:
            return
        done = got >= size
        now = time.ticks_ms()
        if not done and time.ticks_diff(now, self.last) < self.interval:
            return
        self.last = now
        pct = min(100, got * 100 // size)
        set_last_line("  %d%%（%s / %s）" % (pct, human(got), human(size)))


# ---------------------------------------------------------------- 受け取り


def receive(conf, seen, hashes):
    """届いているファイルを取り込む。(取り込んだ数, 同じものがあって受け取らなかった数) を返す。

    分けた本の中身（.m5b1, .m5b2, …）は、目次（.m5b）より先に取り込む（目次だけ新しくならないように）。
    端末にある本と、名前も中身（SHA-256）も同じものは、受け取らずに箱から消す。"""
    base = conf["server"] + "api/devices/" + conf["id"] + "/files"
    files = api("GET", base).get("files", [])
    got = same = 0
    books = hashes.setdefault("files", {})
    for f in sorted(files, key=lambda f: (0 if is_part(f.get("name") or "") else 1, f.get("t") or 0)):
        fid = f["fid"]
        if fid in seen:
            continue
        name = f.get("name") or fid
        path = dest_path(conf.get("dest") or "/books", f.get("dir"), name)
        rec = books.get(path)
        if f.get("h") and rec and rec[0] == f["h"] and file_size(path) == rec[1]:
            same += 1
            print("inbox: same", path)
        else:
            con.print("↓ %s (%s)" % (path[3:], human(f.get("size"))))
            makedirs(path.rsplit("/", 1)[0])
            gc.collect()
            sha = download(base + "/" + fid, conf["key"], path, f.get("size"), Progress())
            if sha is None:
                con.print("  （もうありません）")
            else:
                got += 1
                if is_book(name):
                    books[path] = [sha, file_size(path)]
                    save_json(HASHES, hashes)
        seen[fid] = f.get("t") or 0
        save_json(SEEN, seen)
        try:
            api("DELETE", base + "/" + fid)
        except Exception as e:  # noqa: BLE001  消せなくても、期限が来れば消える
            print("delete:", e)
    return got, same


def report(conf, hashes):
    """持っている本（.m5b と .m5b1, .m5b2, …）を受け取り箱に知らせる。消した本は一覧から外す。
    前に知らせたものと同じなら送らない。"""
    import binascii
    import hashlib

    books = hashes.setdefault("files", {})
    prefix = dest_path(conf.get("dest") or "/books", None, "x")[:-1]
    have = {}
    for path in list(books):
        if file_size(path) != books[path][1]:
            del books[path]  # 消された・書き換えられた
        elif path.startswith(prefix):
            have[path[len(prefix) :]] = books[path][0]
    body = json.dumps({"files": have})
    sig = binascii.hexlify(hashlib.sha256(body.encode()).digest()).decode()
    if hashes.get("sent") == sig:
        return
    api(
        "PUT",
        conf["server"] + "api/devices/" + conf["id"] + "/have",
        {"files": have},
        {"Authorization": "Bearer " + conf["key"]},
    )
    hashes["sent"] = sig
    save_json(HASHES, hashes)


def prune(seen):
    """古いものから捨てて 200 件までにする（端末の時計は合っていないことがあるので、箱に入った時刻で並べる）。"""
    for fid in sorted(seen, key=lambda k: seen[k])[:-200]:
        del seen[fid]


def main():
    if not exists("/sd"):
        con.print("microSD が読めません")
        return
    conf = load_conf()
    # 取り込み先のフォルダが無ければ先に作っておく（端末ではフォルダを作れないため）
    try:
        makedirs(dest_path(conf.get("dest") or "/books", None, "x").rsplit("/", 1)[0])
    except OSError as e:
        print("inbox: mkdir", e)
    gfx.epd_mode("quality")
    draw_qr(conf)
    gfx.epd_mode("fast")

    if not connect_wifi():
        con.print("Wi-Fi の設定を確認してください")
        con.print("(/sd/config/wifi.json)")
        return

    name = conf.get("name") or ("M5Paper" if launcher.device() == "paper" else "M5Core2")
    # 取り込み先も知らせて、送信ページに「まだ受け取られていないもの」をフルパスで出してもらう
    dest = conf.get("dest") or "/books"
    api("POST", conf["server"] + "api/devices", {"id": conf["id"], "key": conf["key"], "name": name, "dest": dest})
    con.print("端末名: " + name)

    seen = load_json(SEEN, {}) or {}
    prune(seen)
    hashes = load_json(HASHES, {}) or {}
    total, same = receive(conf, seen, hashes)
    try:
        report(conf, hashes)
    except Exception as e:  # noqa: BLE001  古い受け取り箱など。知らせられなくても受け取りはできる
        print("inbox: have", e)

    con.print("受け取り %d 件" % total + ("（同じものがあった %d 件は受け取りませんでした）" % same if same else ""))


try:
    main()
except Exception as e:  # noqa: BLE001
    con.print("エラー: " + str(e))
# 起動したときのボタン・タッチが残っていて、すぐ戻ってしまわないよう、少しの間の入力は捨てる
_t0 = time.ticks_ms()
while time.ticks_diff(time.ticks_ms(), _t0) < 500:
    M5.update()
    time.sleep_ms(20)
# QR コードと端末 ID を見ながらペアリングできるよう、少し長めに画面を残す
con.print("押す/触るとランチャーへ戻ります")
con.wait_input(timeout_ms=60000)
