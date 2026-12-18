# アプリ同期（ファーム内蔵アプリ）
#
# GitHub Pages に置いた device/files.json を読み、ランチャー本体（/flash の launcher/ と
# 内蔵アプリ）を最新にする（/flash/installer.py を使う）。続けて apps/index.json を読み、
# この端末で動くアプリを microSD の /apps に入れる・更新する・消す。
# 最後に、リーダーの共通フォント（fonts/index.json）のうち、要るもの（/sd/books の下の .m5b が使うものと、
# リーダーが /sd/fonts/wanted.json に書いたもの）と、もう入っているものを、microSD の /fonts に取ってくる。
# ランチャーを更新したときは、終わった後の再起動から新しいランチャーになる。
#
# ほかの配信元のアプリ（.sync.json の無い /sd/apps/<id>）のうち、app.json に "sync": "<ファイル>" を
# 持つものは、同期の続きとして呼ぶ（sync_addons）。非公開のアプリ同期などが、タイルを増やさずに
# この同期の中で自分の配信元のアプリを入れるための口（Kindle の同期の "kindle": {"sync": …} と同じ考え）。
#
# 設定ファイル（microSD）:
#   /sd/config/wifi.json      {"ssid": "...", "password": "..."}
#                              複数なら {"networks": [{"ssid": ..., "password": ...}, ...]}
#   /sd/config/launcher.json  {"repo": "https://<user>.github.io/<repo>/"}  ※省略可
#                              "debug": true（デバッグモード）なら、ランチャーもアプリも .mpy ではなく
#                              .py を入れる（一覧の debug_files）
#
# wifi.json が無ければ、UIFlow2 が NVS に保存した Wi-Fi 設定を使う。
#
# ついでに、配信元の応答の Date ヘッダーで本体の時計を合わせる（RTC にも書き込まれる）。
# 合わせた時刻は NVS（m5launcher の "clock"）に残し、本体情報で表示する。

import hashlib
import json
import os
import struct
import time

import binascii
import sys

import launcher
from launcher.console import Console

DEFAULT_REPO = "https://haoling.github.io/m5-launcher/"
SD_APPS = "/sd/apps"
SD_FONTS = "/sd/fonts"
SD_BOOKS = "/sd/books"
STATE = ".sync.json"  # 同期で入れたアプリの目印（中身は各ファイルのハッシュ）

con = Console(title="アプリ同期")


# ---------------------------------------------------------------- ファイル操作


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def makedirs(path):
    cur = ""
    for part in path.strip("/").split("/"):
        cur += "/" + part
        if not exists(cur):
            os.mkdir(cur)


def rmtree(path):
    if is_dir(path):
        for name in os.listdir(path):
            rmtree(path + "/" + name)
        os.rmdir(path)
    elif exists(path):
        os.remove(path)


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
                con.print("接続しました " + wlan.ifconfig()[0])
                return True
            time.sleep_ms(200)
        wlan.disconnect()
        con.print("つながりませんでした")
    return False


def http_get(url):
    import requests

    r = requests.get(url)
    if r.status_code != 200:
        r.close()
        raise OSError("HTTP %d: %s" % (r.status_code, url))
    return r


def fetch_json(url, on_headers=None):
    r = http_get(url)
    try:
        if on_headers is not None:
            on_headers(getattr(r, "headers", None) or {})
        return r.json()
    finally:
        r.close()


def download(url, path, sha256):
    """一時ファイルに落としてハッシュを確かめてから置き換える。"""
    tmp = path + ".part"
    h = hashlib.sha256()
    r = http_get(url)
    try:
        with open(tmp, "wb") as f:
            while True:
                chunk = r.raw.read(2048)
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
    finally:
        r.close()
    got = binascii.hexlify(h.digest()).decode()
    if got != sha256:
        os.remove(tmp)
        raise ValueError("ハッシュ不一致: " + path)
    if exists(path):
        os.remove(path)
    os.rename(tmp, path)


# ---------------------------------------------------------------- 時計

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def parse_http_date(text):
    """"Sun, 29 Nov 2026 14:25:33 GMT" を UTC の秒（time.mktime と同じ基準）にする。"""
    parts = text.split()
    day = int(parts[1])
    month = _MONTHS.index(parts[2]) + 1
    year = int(parts[3])
    h, m, s = (int(x) for x in parts[4].split(":"))
    return time.mktime((year, month, day, h, m, s, 0, 0))


def set_clock(headers):
    """応答の Date ヘッダーで時計を合わせる。失敗しても同期は続ける。"""
    try:
        date = None
        for k in headers:
            if k.lower() == "date":
                date = headers[k]
        if not date:
            return
        utc = parse_http_date(date)
        diff = utc - time.time()
        was_set = time.gmtime()[0] >= 2024
        if not was_set or abs(diff) >= 2:
            import machine

            t = time.gmtime(utc)
            # (年, 月, 日, 曜日, 時, 分, 秒, マイクロ秒)。UTC で渡すと RTC にも書き込まれる
            machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
        import esp32

        nvs = esp32.NVS("m5launcher")
        nvs.set_blob("clock", str(utc).encode())
        nvs.commit()
        if not was_set:
            con.print("時刻を合わせました")
        elif abs(diff) >= 2:
            con.print("時刻を合わせました（%d 秒%s）" % (abs(diff), "遅れていた" if diff > 0 else "進んでいた"))
    except Exception as e:  # noqa: BLE001
        print("sync: clock:", e)


# ---------------------------------------------------------------- 同期


def sync_app(base, app, debug=False):
    app_id = app["id"]
    d = SD_APPS + "/" + app_id
    state = load_json(d + "/" + STATE, {}) or {}
    old = state.get("files", {})
    new = {}
    makedirs(d)
    changed = 0
    for f in (debug and app.get("debug_files")) or app["files"]:
        path = f["path"]
        new[path] = f["sha256"]
        local = d + "/" + path
        if old.get(path) == f["sha256"] and exists(local):
            continue
        if "/" in path:
            makedirs(local.rsplit("/", 1)[0])
        download(base + "apps/" + app_id + "/" + path, local, f["sha256"])
        changed += 1
    for path in old:
        if path not in new and exists(d + "/" + path):
            os.remove(d + "/" + path)
            changed += 1
    # .mpy で配られているモジュールの .py が残っていると、import でそちらが先に使われるので消す
    # （開発中に tools/push.sh で .py を入れた後など）
    for path in new:
        if path.endswith(".mpy"):
            py = path[:-4] + ".py"
            if py not in new and exists(d + "/" + py):
                os.remove(d + "/" + py)
                changed += 1
    save_json(d + "/" + STATE, {"version": app.get("version"), "files": new})
    return changed


def update_launcher(base):
    """ランチャー本体を最新にする。失敗してもアプリの同期は続ける。"""
    try:
        import installer
    except ImportError:
        # installer.py の無い古いファームでは、ここからは更新できない
        con.print("ランチャーの更新: このファームでは不可")
        con.print("（Pages の「ランチャーを更新」で一度入れ直してください）")
        return
    con.print("ランチャーを確認中…")
    try:
        n, version = installer.install(base, lambda s: print("sync:", s))
    except Exception as e:  # noqa: BLE001
        con.print("ランチャーの更新に失敗: " + str(e))
        return
    if n:
        con.print("ランチャーを更新しました (%s)" % version)
        con.print("（終わった後の再起動から新しくなります）")
    else:
        con.print("ランチャーは最新です (%s)" % version)


def m5b_bases(path):
    """.m5b が使う共通フォントの名前"""
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:8] not in (b"M5BOOK\x00\x02", b"M5BOOK\x00\x03", b"M5BOOK\x00\x08"):  # 共通フォントを使う本と、分けた本の目次
                return ()
            (n,) = struct.unpack("<I", head[8:12])
            meta = json.loads(f.read(n))
        return [e["base"] for e in meta.get("fonts") or () if e.get("base")]
    except (OSError, ValueError, KeyError) as e:
        print("sync: m5b", path, e)
        return ()


def scan_books(d, out, depth=0):
    try:
        names = os.listdir(d)
    except OSError:
        return
    for name in names:
        p = d + "/" + name
        if name.lower().endswith(".m5b"):  # 分けた本は目次（.m5b）に書いてある
            out.update(m5b_bases(p))
        elif depth < 4 and not name.startswith(".") and is_dir(p):
            scan_books(p, out, depth + 1)


def sync_fonts(base):
    """リーダーの共通フォントを /sd/fonts に取ってくる・更新する。"""
    wanted = set(load_json(SD_FONTS + "/wanted.json", []) or [])
    need = set(wanted)
    scan_books(SD_BOOKS, need)
    state = load_json(SD_FONTS + "/" + STATE, {}) or {}  # ファイル名 → sha256
    if is_dir(SD_FONTS):
        need.update(n for n in os.listdir(SD_FONTS) if n.endswith(".vlw"))
    if not need:
        return
    con.print("共通フォントを確認中…")
    index = fetch_json(base + "fonts/index.json")
    files = {f["file"]: f for f in index["fonts"]}
    makedirs(SD_FONTS)
    got = 0
    for name in sorted(need):
        f = files.get(name)
        if f is None:
            if name in wanted:
                con.print("配信元にありません: " + name)
            continue
        local = SD_FONTS + "/" + name
        if state.get(name) == f["sha256"] and exists(local):
            continue
        con.print("フォント %s (%d KB)" % (name, f["bytes"] // 1024))
        try:
            download(base + "fonts/" + name, local, f["sha256"])
        except Exception as e:  # noqa: BLE001  1 つ失敗しても残りは続ける
            con.print("失敗 " + name + ": " + str(e))
            continue
        state[name] = f["sha256"]
        save_json(SD_FONTS + "/" + STATE, state)
        got += 1
    # 取れたものと、配信元に無いもの（待っても取れない）は、もう書いておかない
    left = [n for n in wanted if n in files and not exists(SD_FONTS + "/" + n)]
    if left != list(wanted):
        if left:
            save_json(SD_FONTS + "/wanted.json", left)
        elif exists(SD_FONTS + "/wanted.json"):
            os.remove(SD_FONTS + "/wanted.json")
    con.print("共通フォント: 取得 %d" % got if got else "共通フォントは最新です")


def sync_addons(debug):
    """ほかの配信元のアプリ（.sync.json の無いもの）のうち、app.json に "sync": "<ファイル>" を持つものの
    sync(ctx) を順に呼ぶ。<ファイル> はアプリのディレクトリの .py（.mpy でもよい）。
    ctx はこの同期の道具（con・debug・device と、ファイル操作・ネットワークの関数）。Wi-Fi はつないである。
    sync は入れたアプリの数を返す（返さなくてもよい）。1 つ失敗しても、ほかは続ける。"""
    ctx = {"con": con, "debug": debug, "device": launcher.device(), "exists": exists, "is_dir": is_dir,
           "makedirs": makedirs, "rmtree": rmtree, "load_json": load_json, "save_json": save_json,
           "connect_wifi": connect_wifi}
    for name in sorted(os.listdir(SD_APPS)):
        d = SD_APPS + "/" + name
        if name.startswith(".") or exists(d + "/" + STATE):
            continue
        meta = load_json(d + "/app.json")
        hook = meta.get("sync") if isinstance(meta, dict) else None
        if not isinstance(hook, str) or "/" in hook or not (hook.endswith(".py") or hook.endswith(".mpy")):
            continue
        mod = hook.rsplit(".", 1)[0]
        if not exists(d + "/" + hook) and not exists(d + "/" + mod + ".mpy"):
            continue
        title = meta.get("name") or name
        con.print("")
        con.print(title + "…")
        old = set(sys.modules)
        sys.path.insert(0, d)
        try:
            n = __import__(mod).sync(ctx)
            if isinstance(n, int):
                con.print("%s: 全 %d" % (title, n))
        except Exception as e:  # noqa: BLE001
            con.print("失敗 " + title + ": " + str(e))
        finally:
            sys.path.remove(d)
            for k in list(sys.modules):  # 次のアプリと名前が重なっても困らないように
                if k not in old:
                    del sys.modules[k]


def main():
    sd = is_dir("/sd")
    conf = load_json("/sd/config/launcher.json", {}) or {}
    base = conf.get("repo") or DEFAULT_REPO
    if not base.endswith("/"):
        base += "/"

    debug = conf.get("debug") is True
    if debug:
        con.print("デバッグモード: .py を入れます")

    if not connect_wifi():
        con.print("Wi-Fi の設定を確認してください")
        con.print("(/sd/config/wifi.json)")
        return

    update_launcher(base)

    if not sd:
        con.print("microSD が読めないので、アプリは同期しません")
        return

    con.print("一覧を取得中…")
    index = fetch_json(base + "apps/index.json", set_clock)
    dev = launcher.device()
    apps = [a for a in index["apps"] if not a.get("devices") or dev in a["devices"]]
    makedirs(SD_APPS)

    updated = 0
    for app in apps:
        try:
            n = sync_app(base, app, debug)
        except Exception as e:  # noqa: BLE001  1 つ失敗しても残りは続ける
            con.print("失敗 " + app["name"] + ": " + str(e))
            continue
        if n:
            updated += 1
            con.print("更新 " + app["name"] + " (v%s)" % app.get("version", "?"))

    # 同期で入れたアプリのうち、配信元から消えたもの・この端末で動かないものを消す
    keep = {a["id"] for a in apps}
    removed = 0
    for name in os.listdir(SD_APPS):
        if name not in keep and exists(SD_APPS + "/" + name + "/" + STATE):
            rmtree(SD_APPS + "/" + name)
            removed += 1
            con.print("削除 " + name)

    try:
        sync_fonts(base)
    except Exception as e:  # noqa: BLE001
        con.print("共通フォントの同期に失敗: " + str(e))

    con.print("")
    con.print("完了: 更新 %d / 削除 %d / 全 %d" % (updated, removed, len(apps)))

    sync_addons(debug)


try:
    main()
except Exception as e:  # noqa: BLE001
    con.print("エラー: " + str(e))
con.print("押す/触るとランチャーへ戻ります")
con.wait_input(timeout_ms=15000)
