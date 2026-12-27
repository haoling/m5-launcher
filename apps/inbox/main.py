# 受け取り箱: ブラウザから送られたファイルを受け取って microSD に入れる
#
# Cloudflare Workers の受け取り箱（workers/inbox）に、この端末あてのファイルが届いていたら
# 取り込み、箱から消して終わる（待ち受けはしない。届いたかどうかは、もう一度起動して確かめる）。
# 画面の QR コードをスマホで読み取ると、この端末へ送る送信ページ（Pages の send.html）が開く。
# Paper は、終わった後の画面で QR コードの右のキラキラのボタンを触ると、画面をきれいにする
# （塗り直して、QR コードとログを描き直す。受け取りはやり直さない）。
#
# 設定（microSD の /sd/config/inbox.json。無くてもよい）:
#   {
#     "server": "https://m5-inbox.poko.be/",  受け取り箱の URL（省略時はこの値）
#     "dest": "/books",                        取り込む先のフォルダ（省略時は /books）
#     "name": "M5Paper",                       送信ページに出す名前（省略時は機種名。送信ページで変えると、
#                                              次に起動したときにここへ書く）
#     "root": true                             管理者の鍵で送られた（root: 1 の）ファイルを、取り込む先ではなく
#                                              microSD の頭から置くか（省略時は true。false なら取り込む先の下に置く）
#   }
# 端末 ID（id）と受け取り鍵（key）は初回に作って同じファイルに書き足す。
# 端末 ID は Crockford の base32 の 12 文字（最後の 1 文字はチェック文字）で、QR コードの下に
# ABCD-EFGH-JKMN のように出す。PC からは、送信ページにこれを打ち込んでペアリングする。
# 別の端末の microSD にこのファイルを写すときは、id と key の行を消すこと（同じ箱を取り合ってしまう）。
#
# Wi-Fi の設定は同期アプリと同じ（/sd/config/wifi.json、無ければ UIFlow2 の設定）。
#
# 受け取り方（git の fetch に近い）:
#   1. 箱の一覧（fid・名前・SHA-256）を取る
#   2. 手元のファイルと照らし合わせ、欲しい fid だけを取り込みたい順に POST /fetch で頼む
#   3. Worker が tar（pax 形式）にして流すので、受け取りながら 1 ファイルずつ microSD に書く
#      （送る側で圧縮してあるファイルは、ここで deflate を戻す）。まるごとはメモリに置かない
#   4. 取り込めたもの（と、手元と同じだったもの）を POST /received でまとめて箱から消す
#   途中で切れても、取り込み終わったファイルは残り、残りは次に起動したときに取る。
#   fetch の無い古い受け取り箱のときは、1 ファイルずつ GET する。

import gc
import json
import os
import time

import M5
import launcher
from launcher import gfx
from launcher.console import Console, line_height

DEFAULT_SERVER = "https://m5-inbox.poko.be/"
DEFAULT_PAGES = "https://haoling.github.io/m5-launcher/"
CONF = "/sd/config/inbox.json"
SEEN = "/sd/config/inbox_seen.json"  # 受け取った fid（KV の一覧が遅れて古いものを返しても二重に取り込まない）
# 受け取った本（.m5b と、分けた本の中身 .m5b1, .m5b2, …）の SHA-256 と大きさ: {"files": {パス: [SHA-256, 大きさ]},
# "sent": 受け取り箱に最後に知らせた中身}。受け取り箱に「持っているもの」を知らせると、送る側が同じものを
# 送らずに済む。箱に同じものが届いていたら、受け取らずに消す。
HASHES = "/sd/config/inbox_hashes.json"

TITLE = "受け取り箱"
con = Console(title=TITLE)
if getattr(M5, "KINDLE", False):
    # Kindle（Oasis）は画面が細かく、24 ドットの字だと大きすぎて 1 行に少ししか入らないので、ログは 16 ドットの字にする
    # （見出しと端末 ID はそのまま）
    con.font = gfx.font(16)
    con.line_h = line_height(con.font)
    con.rows = max(1, (con.h - con.top) // con.line_h)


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


def file_dest(conf, f):
    """ファイルを置く頭のフォルダ。管理者の鍵で送られたもの（root）は microSD の頭から。"""
    if f.get("root") and conf.get("root", True):
        return ""
    return conf.get("dest") or "/books"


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
    # bytes にして渡す。str のままだと、MicroPython の requests は Content-Length を文字数で付けてしまい、
    # 日本語（ファイル名など）が入ると本文が途中で切れる
    r = request(method, url, data=json.dumps(body).encode() if body is not None else None, headers=h)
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


def clean_name(name):
    """端末の名前（制御文字を除いて 40 文字まで）。空なら None。"""
    if not isinstance(name, str):
        return None
    name = "".join(c for c in name if ord(c) >= 0x20 and c != "\x7f").strip()[:40].strip()
    return name or None


def save_name(name):
    """設定ファイルの name だけを書き換える（load_conf が足した server などは書かない）。"""
    conf = load_json(CONF, {}) or {}
    conf["name"] = name
    save_json(CONF, conf)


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
    paint_qr(url, format_id(conf["id"]), x, y, size)
    if w <= h:
        con.top = y + size + 10 + id_h + 8
        # Paper は、最後の画面で「画面をきれいにする」ボタンを QR コードの右に出す。描き直すときのために覚えておく
        QR.update(url=url, id=format_id(conf["id"]), x=x, y=y, size=size)
    con.rows = max(1, (con.h - con.top) // con.line_h)
    con.lines = []
    print("send:", url)


def paint_qr(url, id_text, x, y, size):
    """QR コードと、その下の端末 ID を描く。"""
    lcd = M5.Lcd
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
    lcd.setFont(gfx.font(gfx.LARGE))
    lcd.setTextColor(con.fg, con.bg)
    lcd.drawCenterString(id_text, x + size // 2, y + size + 10)


# ---------------------------------------------------------------- 画面をきれいにする（Paper）

QR = {}  # Paper で描いた QR コードの URL・端末 ID・位置（draw_qr が入れる）


def clean_rect():
    """「画面をきれいにする」ボタンの (x, y, w, h)。QR コードの右の空き。"""
    return con.w - gfx.CLEAN_W - 8, QR["y"], gfx.CLEAN_W, 72


def redraw_all():
    """最後の画面（見出し・QR コード・端末 ID・ログ・ボタン）を画面全体に描き直す。
    microSD は読まない（画面と同じ SPI バスなので）。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    try:
        lcd.fillScreen(con.bg)
        # 見出し（Console と同じ描き方）
        title_h = gfx.font_h(con.title_font) + 6
        lcd.fillRect(0, 0, con.w, title_h, con.fg)
        lcd.setFont(con.title_font)
        lcd.setTextColor(con.bg, con.fg)
        lcd.drawString(gfx.fit(TITLE, con.w - 8), 4, (title_h - lcd.fontHeight()) // 2)
        paint_qr(QR["url"], QR["id"], QR["x"], QR["y"], QR["size"])
        lcd.setFont(con.font)
        lcd.setTextColor(con.fg, con.bg)
        for i, line in enumerate(con.lines):
            lcd.drawString(line, con.margin, con.top + i * con.line_h)
        gfx.clean_button(*clean_rect())
    finally:
        lcd.endWrite()
    gfx.epd_mode("fast")


def wait_end(timeout_ms):
    """ボタンか画面を触るまで待つ（Console.wait_input と同じ）。ただし「画面をきれいにする」ボタンを
    触ったときは、塗り直して描き直し、続けて待つ（待つ時間はそこから数え直す）。"""
    lcd = M5.Lcd
    lcd.startWrite()
    try:
        gfx.clean_button(*clean_rect())
    finally:
        lcd.endWrite()
    cx, cy, cw, ch = clean_rect()
    start = time.ticks_ms()
    while M5.Touch.getCount() > 0:
        M5.update()
        time.sleep_ms(20)
    while True:
        M5.update()
        if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
            return
        if M5.Touch.getCount() > 0:
            x, y = M5.Touch.getX(), M5.Touch.getY()
            if not (cx <= x < cx + cw and cy <= y < cy + ch):
                return
            launcher.clean_screen(redraw_all)
            # 触ったままの指で戻ってしまわないよう、離されるまで待つ
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(20)
            start = time.ticks_ms()
        if time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
            return
        time.sleep_ms(20)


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


# ---------------------------------------------------------------- まとめて受け取る（tar）

FETCH_MAX = 50  # 1 回の fetch で頼む数


class Stream:
    """HTTP の本文（ソケット）から、決まった長さを読む・読み飛ばす。"""

    def __init__(self, raw):
        self.raw = raw
        self.buf = bytearray(4096)
        self.mv = memoryview(self.buf)

    def exact(self, n):
        out = bytearray(n)
        mv = memoryview(out)
        got = 0
        while got < n:
            k = self.raw.readinto(mv[got:])
            if not k:
                raise OSError("途中で切れました")
            got += k
        return out

    def copy(self, n, out, h, progress, size):
        """n バイトを out（ファイル）へ書き、h（SHA-256）にも足す。"""
        got = 0
        while got < n:
            k = self.raw.readinto(self.mv[: min(4096, n - got)])
            if not k:
                raise OSError("途中で切れました")
            out.write(self.mv[:k])
            h.update(self.mv[:k])
            got += k
            if progress:
                progress(got, size)

    def skip(self, n):
        while n > 0:
            k = self.raw.readinto(self.mv[: min(4096, n)])
            if not k:
                raise OSError("途中で切れました")
            n -= k


def can_inflate():
    try:
        import deflate  # noqa: F401

        return True
    except ImportError:
        return False


def inflate_copy(raw, out, h, progress, size):
    """生の deflate をソケットから直に戻して out へ書く。戻したバイト数を返す。
    DeflateIO は deflate の終わりまでしか読まないので、続きの tar はそのまま読める。"""
    import deflate

    d = deflate.DeflateIO(raw, deflate.RAW, 15)
    buf = bytearray(4096)
    mv = memoryview(buf)
    n = 0
    while True:
        k = d.readinto(buf)
        if not k:
            return n
        out.write(mv[:k])
        h.update(mv[:k])
        n += k
        if progress:
            progress(n, size)


def tar_size(hdr):
    t = bytes(hdr[124:136]).split(b"\0")[0].strip().decode()
    return int(t, 8) if t else 0


def parse_pax(data):
    """「長さ 鍵=値\n」の並びを dict に。"""
    data = bytes(data)
    attrs = {}
    p = 0
    while p < len(data):
        sp = data.find(b" ", p)
        if sp < 0:
            break
        n = int(data[p:sp].decode())
        rec = data[sp + 1 : p + n - 1]
        eq = rec.find(b"=")
        if eq > 0:
            attrs[rec[:eq].decode()] = rec[eq + 1 :].decode()
        p += n
    return attrs


def fetch_tar(conf, batch, on_file):
    """batch（一覧の項目の並び）をまとめて受け取る。1 ファイル取り込むたびに on_file(f, 結果) を呼ぶ。
    結果は "ok"（取り込んだ）か "bad"（ハッシュが合わない）。fetch の無い古い受け取り箱なら False を返す。"""
    import binascii
    import hashlib

    url = conf["server"] + "api/devices/" + conf["id"] + "/fetch"
    inflate = can_inflate()
    if not inflate:
        print("inbox: no deflate, Worker inflates")
    body = json.dumps({"fids": [f["fid"] for f in batch], "inflate": inflate}).encode()
    r = request(
        "POST",
        url,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + conf["key"]},
    )
    if r.status_code in (404, 405):
        r.close()
        return False
    if r.status_code != 200:
        fail(r)
    by_fid = {f["fid"]: f for f in batch}
    s = Stream(r.raw)
    try:
        pax = {}
        while True:
            hdr = s.exact(512)
            if not any(hdr):
                break  # tar の終わり
            if bytes(hdr[257:262]) != b"ustar":
                raise OSError("受け取ったものが壊れています")
            size = tar_size(hdr)
            kind = bytes(hdr[156:157])
            if kind == b"x":
                pax = parse_pax(s.exact(size))
                s.skip((512 - size % 512) % 512)
                continue
            attrs, pax = pax, {}
            f = by_fid.get(attrs.get("M5.fid"))
            packed = attrs.get("M5.z") == "1"
            if kind not in (b"0", b"\0") or f is None:
                if packed:
                    raise OSError("知らない圧縮ファイルがあります")
                s.skip(size + (512 - size % 512) % 512)
                continue
            path = f["path"]
            orig = f.get("size")
            # 圧縮したまま届くものは、届く大きさも出す（進み具合は戻したあとのバイト数で数える）
            if packed:
                con.print("↓ %s (%s、圧縮して %s)" % (path[3:], human(orig), human(size)))
            else:
                con.print("↓ %s (%s)" % (path[3:], human(orig)))
            makedirs(path.rsplit("/", 1)[0])
            gc.collect()
            progress = Progress()
            h = hashlib.sha256()
            tmp = path + ".part"
            try:
                with open(tmp, "wb") as out:
                    if packed:
                        inflate_copy(r.raw, out, h, progress, orig)
                    else:
                        s.copy(size, out, h, progress, orig)
            except BaseException:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
            s.skip((512 - size % 512) % 512)
            sha = binascii.hexlify(h.digest()).decode()
            if (f.get("h") and sha != f["h"]) or (orig is not None and file_size(tmp) != orig):
                os.remove(tmp)
                con.print("  中身が合わないので捨てました")
                on_file(f, "bad", None)
                continue
            if exists(path):
                os.remove(path)
            os.rename(tmp, path)
            on_file(f, "ok", sha)
    finally:
        r.close()
    return True


def ack(conf, fids):
    """受け取ったものをまとめて箱から消す（消せなくても、期限が来れば消える）。"""
    if not fids:
        return
    base = conf["server"] + "api/devices/" + conf["id"]
    for i in range(0, len(fids), FETCH_MAX):
        part = fids[i : i + FETCH_MAX]
        try:
            api("POST", base + "/received", {"fids": part}, {"Authorization": "Bearer " + conf["key"]})
        except Exception as e:  # noqa: BLE001  古い受け取り箱なら 1 つずつ消す
            print("received:", e)
            for fid in part:
                try:
                    api("DELETE", base + "/files/" + fid)
                except Exception as e2:  # noqa: BLE001
                    print("delete:", e2)


# ---------------------------------------------------------------- 受け取り


def receive(conf, seen, hashes):
    """届いているファイルを取り込む。(取り込んだ数, 同じものがあって受け取らなかった数) を返す。

    分けた本の中身（.m5b1, .m5b2, …）は、目次（.m5b）より先に取り込む（目次だけ新しくならないように）。
    端末にある本と、名前も中身（SHA-256）も同じものは、受け取らずに箱から消す。"""
    base = conf["server"] + "api/devices/" + conf["id"] + "/files"
    files = api("GET", base).get("files", [])
    books = hashes.setdefault("files", {})
    dest = conf.get("dest") or "/books"
    want = []
    done = []  # 箱から消す fid
    same = 0
    for f in sorted(files, key=lambda f: (0 if is_part(f.get("name") or "") else 1, f.get("t") or 0)):
        fid = f["fid"]
        if fid in seen:
            done.append(fid)  # 前に取り込んだのに、消せていなかったもの
            continue
        f["path"] = path = dest_path(file_dest(conf, f), f.get("dir"), f.get("name") or fid)
        rec = books.get(path)
        if f.get("h") and rec and rec[0] == f["h"] and file_size(path) == rec[1]:
            same += 1
            print("inbox: same", path)
            done.append(fid)
            continue
        want.append(f)

    got = 0

    def on_file(f, result, sha):
        nonlocal got
        if result == "ok":
            got += 1
            if is_book(f.get("name") or ""):
                books[f["path"]] = [sha, file_size(f["path"])]
                save_json(HASHES, hashes)
        seen[f["fid"]] = f.get("t") or 0
        save_json(SEEN, seen)
        done.append(f["fid"])

    if want:
        total = sum(f.get("size") or 0 for f in want)
        con.print("%d 件（%s）を受け取ります" % (len(want), human(total)))
    try:
        i = 0
        while i < len(want):
            batch = want[i : i + FETCH_MAX]
            if not fetch_tar(conf, batch, on_file):
                # fetch の無い古い受け取り箱: 1 ファイルずつ
                for f in want[i:]:
                    con.print("↓ %s (%s)" % (f["path"][3:], human(f.get("size"))))
                    makedirs(f["path"].rsplit("/", 1)[0])
                    gc.collect()
                    sha = download(base + "/" + f["fid"], conf["key"], f["path"], f.get("size"), Progress())
                    if sha is None:
                        con.print("  （もうありません）")
                        seen[f["fid"]] = f.get("t") or 0
                        save_json(SEEN, seen)
                        done.append(f["fid"])
                    else:
                        on_file(f, "ok", sha)
                break
            i += len(batch)
    finally:
        # 途中で切れても、取り込めた分は箱から消す
        ack(conf, done)
    missing = len(want) - sum(1 for f in want if f["fid"] in seen)
    if missing:
        con.print("（%d 件は箱に見当たらなかったので、次に回します）" % missing)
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
    body = {"id": conf["id"], "key": conf["key"], "name": name, "dest": dest}
    r = api("POST", conf["server"] + "api/devices", body)
    new = clean_name((r or {}).get("rename"))
    if new and new != name:
        # 送信ページで名前が変えられていた: 設定に書いて覚え、覚えたことを受け取り箱に知らせる
        save_name(new)
        name = body["name"] = new
        con.print("送信ページで変えた名前を覚えました")
        try:
            api("POST", conf["server"] + "api/devices", body)
        except Exception as e:  # noqa: BLE001  知らせられなくても、次に起動したときに知らせる
            print("inbox: rename", e)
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
if QR:
    wait_end(60000)  # Paper: QR コードの右の「画面をきれいにする」ボタンだけは戻らずに描き直す
else:
    con.wait_input(timeout_ms=60000)
