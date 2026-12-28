# ファイルサーバー: microSD の中身を Wi-Fi 経由でブラウザから読み書きする
#
# 起動すると Wi-Fi につなぎ、画面に http://<IP>/ を出す。PC やスマホのブラウザで
# 開くと、ファイルの一覧・ダウンロード・アップロード・フォルダ作成・名前変更・
# 削除と、貼り付けた文章をテキストファイルとして保存すること、テキストファイル
# （UTF-8）の編集ができる。編集はブラウザ側だけの機能で、/dl で取り出して
# /api/upload で書き戻す。zip / tar / tar.gz もブラウザ側で展開し、中のファイルを
# フォルダ構造ごと 1 つずつ /api/upload で書く（アプリや設定をまとめて入れられる）。
# ボタンを押すか画面を触ると終わってランチャーへ戻る。
#
# Wi-Fi の設定は同期アプリと同じ（/sd/config/wifi.json、無ければ UIFlow2 の設定）。
#
# 同じ LAN にいる人は誰でも読み書きできるので、信用できるネットワークでだけ使うこと。
#
# API（パスはすべて microSD の中のパスで、"/" が microSD の一番上）:
#   GET  /                         画面（index.html）
#   GET  /api/list?path=/dir       一覧（JSON）
#   GET  /dl?path=/a.jpg[&inline=1]  ファイルを取り出す
#   PUT  /api/upload?path=/dir/a.jpg[&mkdirs=1][&quiet=1]  本文をそのままファイルに書く
#        mkdirs=1 なら足りないフォルダを作る。quiet=1 なら端末の画面に出さない
#   POST /api/note?text=...        端末の画面に 1 行出す（まとめて書いたあとの報告用）
#   POST /api/mkdir?path=/dir
#   POST /api/delete?path=/dir     フォルダは中身ごと消す
#   POST /api/rename?from=/a&to=/b
#   GET  /api/info                 端末の種類（{"device": "kindle" / "paper" / "core2"}。時計の配置の画面が画面の大きさに使う）
#   GET  /web/<名前>               時計の配置を作る画面（Pages の clock-layout.html と同じもの。アプリ同期で web/ に入る）
#        /web/clock-layout.html?path=/config/clock_layouts.json で開くと、そのファイルを読んで、保存で書き戻す
#        /web/inkedit.html は手書きノート（apps/inknote）の文書を見る・書き込む・画像や PDF から作る画面

import gc
import json
import os
import socket
import time

import M5
from launcher.console import Console

SD = "/sd"
PORT = 80
BUF = bytearray(8192)

con = Console(title="ファイルサーバー")


# ---------------------------------------------------------------- Wi-Fi


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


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
    try:
        # 省電力を切ると転送がずっと速くなる
        wlan.config(pm=wlan.PM_NONE)
    except Exception:  # noqa: BLE001
        pass
    if wlan.isconnected():
        return wlan.ifconfig()[0]
    for net in wifi_networks():
        ssid = net.get("ssid")
        if not ssid:
            continue
        con.print("Wi-Fi: " + ssid + " に接続中…")
        wlan.connect(ssid, net.get("password", ""))
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 20000:
            if wlan.isconnected():
                return wlan.ifconfig()[0]
            time.sleep_ms(200)
        wlan.disconnect()
        con.print("つながりませんでした")
    return None


# ---------------------------------------------------------------- 入力


def touching():
    try:
        return M5.Touch.getCount() > 0
    except Exception:  # noqa: BLE001
        return False


def quit_requested():
    M5.update()
    return M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed() or touching()


# ---------------------------------------------------------------- パス


class HttpError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status = status
        self.msg = msg


def unquote(s):
    """URL の %xx と + を戻す（UTF-8）。"""
    b = s.replace("+", " ").encode()
    out = bytearray()
    i = 0
    n = len(b)
    while i < n:
        c = b[i]
        if c == 0x25 and i + 2 < n:  # '%'
            try:
                out.append(int(b[i + 1 : i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(c)
        i += 1
    return bytes(out).decode()


def parse_query(qs):
    q = {}
    for part in qs.split("&"):
        if not part:
            continue
        k, _, v = part.partition("=")
        q[unquote(k)] = unquote(v)
    return q


def sd_path(p, allow_root=True):
    """ブラウザから来たパスを microSD 上の実際のパスにする。外へは出さない。"""
    parts = []
    for s in (p or "/").split("/"):
        if s in ("", "."):
            continue
        if s == ".." or "\\" in s or "\0" in s:
            raise HttpError(400, "使えないパスです")
        parts.append(s)
    if not parts and not allow_root:
        raise HttpError(400, "microSD の一番上は操作できません")
    return SD + ("/" + "/".join(parts) if parts else "")


def stat(path):
    try:
        return os.stat(path)
    except OSError:
        return None


def is_dir(st):
    return st is not None and st[0] & 0x4000 != 0


def rmtree(path):
    if is_dir(stat(path)):
        for name in os.listdir(path):
            rmtree(path + "/" + name)
        os.rmdir(path)
    else:
        os.remove(path)


def makedirs(path):
    """path（microSD 上の実際のパス）までのフォルダを、無いものだけ作る。"""
    acc = SD
    for s in path[len(SD) :].split("/"):
        if not s:
            continue
        acc += "/" + s
        st = stat(acc)
        if st is None:
            os.mkdir(acc)
        elif not is_dir(st):
            raise HttpError(409, "フォルダを作る場所に同じ名前のファイルがあります: " + acc[len(SD) :])


def base_name(path):
    return path.rsplit("/", 1)[-1]


# ---------------------------------------------------------------- HTTP


STATUS = {
    200: "OK",
    400: "Bad Request",
    404: "Not Found",
    405: "Method Not Allowed",
    409: "Conflict",
    500: "Internal Server Error",
}

MIME = {
    "html": "text/html; charset=utf-8",
    "htm": "text/html; charset=utf-8",
    "txt": "text/plain; charset=utf-8",
    "py": "text/plain; charset=utf-8",
    "json": "application/json",
    "ini": "text/plain; charset=utf-8",
    "csv": "text/plain; charset=utf-8",
    "log": "text/plain; charset=utf-8",
    "md": "text/plain; charset=utf-8",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "svg": "image/svg+xml",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "mp4": "video/mp4",
    "pdf": "application/pdf",
}


def send_head(cl, status, ctype, length):
    cl.write(
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
        "Cache-Control: no-store\r\nConnection: close\r\n\r\n"
        % (status, STATUS.get(status, ""), ctype, length)
    )


def send_json(cl, obj, status=200):
    body = json.dumps(obj).encode()
    send_head(cl, status, "application/json", len(body))
    cl.write(body)


def send_file(cl, path, ctype):
    size = stat(path)[6]
    send_head(cl, 200, ctype, size)
    mv = memoryview(BUF)
    with open(path, "rb") as f:
        while True:
            n = f.readinto(BUF)
            if not n:
                break
            cl.write(mv[:n])


def read_request(cl):
    line = cl.readline()
    if not line:
        return None
    method, target, _ = line.decode().split(" ", 2)
    headers = {}
    for _ in range(64):
        h = cl.readline()
        if not h or h == b"\r\n":
            break
        k, _, v = h.decode().partition(":")
        headers[k.strip().lower()] = v.strip()
    path, _, qs = target.partition("?")
    return method, path, parse_query(qs), headers


# ---------------------------------------------------------------- 各処理


def do_list(cl, q):
    path = sd_path(q.get("path"))
    if not is_dir(stat(path)):
        raise HttpError(404, "フォルダがありません")
    items = []
    for ent in os.ilistdir(path):
        name, typ = ent[0], ent[1]
        d = typ == 0x4000
        size = ent[3] if len(ent) > 3 else 0
        if not d and size <= 0:
            st = stat(path + "/" + name)
            size = st[6] if st else 0
        items.append({"name": name, "dir": d, "size": 0 if d else size})
    items.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    free = total = 0
    try:
        st = os.statvfs(SD)
        free = st[0] * st[3]
        total = st[0] * st[2]
    except OSError:
        pass
    send_json(cl, {"items": items, "free": free, "total": total})


def do_download(cl, q):
    path = sd_path(q.get("path"), allow_root=False)
    st = stat(path)
    if st is None or is_dir(st):
        raise HttpError(404, "ファイルがありません")
    ctype = "application/octet-stream"
    if q.get("inline"):
        ext = path.rsplit(".", 1)[-1].lower() if "." in base_name(path) else ""
        ctype = MIME.get(ext, ctype)
    else:
        con.print("↓ " + base_name(path))
    send_file(cl, path, ctype)


def do_upload(cl, q, headers):
    path = sd_path(q.get("path"), allow_root=False)
    if "content-length" not in headers:
        raise HttpError(400, "Content-Length がありません")
    length = int(headers["content-length"])
    if is_dir(stat(path)):
        raise HttpError(409, "同じ名前のフォルダがあります")
    parent = path.rsplit("/", 1)[0]
    if q.get("mkdirs"):
        makedirs(parent)
    if not is_dir(stat(parent)):
        raise HttpError(404, "保存先のフォルダがありません")
    # 途中で切れても元のファイルを壊さないよう、別名に書いてから置き換える
    tmp = parent + "/.upload.tmp"
    mv = memoryview(BUF)
    left = length
    try:
        with open(tmp, "wb") as f:
            while left > 0:
                n = cl.readinto(mv[: min(left, len(BUF))])
                if not n:
                    raise OSError("途中で切れました")
                f.write(mv[:n])
                left -= n
        if stat(path) is not None:
            os.remove(path)
        os.rename(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if not q.get("quiet"):
        con.print("↑ %s (%s)" % (base_name(path), human(length)))
    send_json(cl, {"ok": True})


def do_mkdir(cl, q):
    path = sd_path(q.get("path"), allow_root=False)
    if stat(path) is not None:
        raise HttpError(409, "同じ名前のものがあります")
    os.mkdir(path)
    con.print("+ " + base_name(path) + "/")
    send_json(cl, {"ok": True})


def do_delete(cl, q):
    path = sd_path(q.get("path"), allow_root=False)
    if stat(path) is None:
        raise HttpError(404, "見つかりません")
    rmtree(path)
    con.print("× " + base_name(path))
    send_json(cl, {"ok": True})


def do_rename(cl, q):
    src = sd_path(q.get("from"), allow_root=False)
    dst = sd_path(q.get("to"), allow_root=False)
    if stat(src) is None:
        raise HttpError(404, "見つかりません")
    if stat(dst) is not None:
        raise HttpError(409, "同じ名前のものがあります")
    os.rename(src, dst)
    con.print("%s → %s" % (base_name(src), base_name(dst)))
    send_json(cl, {"ok": True})


def do_note(cl, q):
    con.print(q.get("text", "")[:200])
    send_json(cl, {"ok": True})


def device_kind():
    if getattr(M5, "KINDLE", False):
        return "kindle"
    try:
        b = M5.getBoard()
        if b == M5.BOARD.M5Paper:
            return "paper"
    except Exception:  # noqa: BLE001  分からなければ M5Core2 とみなす
        pass
    return "core2"


WEB_FILES = ("clock-layout.html", "clock-layout.js", "style.css", "clock-layouts-builtin.json",
             "inkedit.html", "inkedit.js", "inkpages.js")


def do_web(cl, path):
    name = path[5:]
    if name not in WEB_FILES or stat("web/" + name) is None:
        raise HttpError(404, "Not Found（アプリ同期でファイルサーバーを新しくしてください）")
    ext = name.rsplit(".", 1)[-1]
    send_file(cl, "web/" + name, {"js": "text/javascript; charset=utf-8", "css": "text/css; charset=utf-8"}.get(ext) or MIME[ext])


def human(n):
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return "%d %s" % (n, unit)
        n //= 1024
    return "%d GB" % n


def handle(cl):
    req = read_request(cl)
    if req is None:
        return
    method, path, q, headers = req
    try:
        if method == "GET" and path in ("/", "/index.html"):
            send_file(cl, "index.html", MIME["html"])
        elif method == "GET" and path.startswith("/web/"):
            do_web(cl, path)
        elif method == "GET" and path == "/api/info":
            send_json(cl, {"device": device_kind()})
        elif method == "GET" and path == "/api/list":
            do_list(cl, q)
        elif method == "GET" and path == "/dl":
            do_download(cl, q)
        elif method == "PUT" and path == "/api/upload":
            do_upload(cl, q, headers)
        elif method == "POST" and path == "/api/mkdir":
            do_mkdir(cl, q)
        elif method == "POST" and path == "/api/delete":
            do_delete(cl, q)
        elif method == "POST" and path == "/api/rename":
            do_rename(cl, q)
        elif method == "POST" and path == "/api/note":
            do_note(cl, q)
        elif path == "/favicon.ico":
            send_head(cl, 404, "text/plain", 0)
        else:
            raise HttpError(404, "Not Found")
    except HttpError as e:
        send_json(cl, {"error": e.msg}, e.status)
    except OSError as e:
        con.print("エラー: " + str(e))
        send_json(cl, {"error": "microSD の操作に失敗しました: " + str(e)}, 500)


# ---------------------------------------------------------------- 本体


def serve(ip):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(socket.getaddrinfo("0.0.0.0", PORT)[0][-1])
    srv.listen(4)
    srv.settimeout(0.1)

    con.print("")
    con.print("ブラウザで開いてください:")
    con.print("http://" + ip + "/")
    con.print("")
    con.print("ボタンを押す/画面を触ると終了")
    con.print("")

    # 起動時に押していたボタン・タッチで即終了しないよう、離されるまで待つ
    while touching():
        M5.update()
        time.sleep_ms(20)
    M5.update()

    try:
        while not quit_requested():
            try:
                cl, addr = srv.accept()
            except OSError:
                continue
            cl.settimeout(20)
            try:
                handle(cl)
            except Exception as e:  # noqa: BLE001  1 件の失敗でサーバーを止めない
                print("request failed:", e)
            finally:
                cl.close()
                gc.collect()
    finally:
        srv.close()


def main():
    try:
        os.stat(SD)
    except OSError:
        con.print("microSD が見つかりません")
        con.print("押す/触るとランチャーへ戻ります")
        con.wait_input()
        return
    ip = connect_wifi()
    if not ip:
        con.print("Wi-Fi につながりませんでした")
        con.print("(/sd/config/wifi.json)")
        con.print("押す/触るとランチャーへ戻ります")
        con.wait_input()
        return
    serve(ip)


main()
