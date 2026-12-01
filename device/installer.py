# installer.py (m5-launcher)
#
# ファームに入っているのは boot.py・main.py とこのファイルだけ。ランチャー本体（launcher/）と
# 内蔵アプリ（アプリ同期）は、初めて起動したときに Wi-Fi で配信元（GitHub Pages）から取ってくる。
# ランチャーを書き換えてもファームを作り直さなくてよいように（ファームのビルドは遅いため）。
#
# 2 つの使われ方をする:
#   1. main() … ランチャーが無い（初回起動）か壊れているときに main.py から呼ばれる。
#      Wi-Fi につなぎ、device/files.json のファイルを /flash に入れ、続きとしてアプリ同期を起動する
#      （アプリ同期が microSD のアプリを入れる）。
#   2. install(base, log) … アプリ同期から呼ばれ、ランチャーを最新にする。
#
# 初回起動では Wi-Fi が必須。設定は次の順に探す:
#   /sd/config/wifi.json  {"ssid": "...", "password": "..."} か {"networks": [...]}
#   UIFlow2 が NVS に残した Wi-Fi 設定（uiflow の ssid0 / pswd0）
# 配信元は /sd/config/launcher.json の "repo"（省略時は DEFAULT_REPO）。
# 同じファイルの "debug": true（デバッグモード）なら、.mpy にコンパイルしたものではなく .py を入れる
# （files.json の debug_files。トレースバックにソースの行が出る・その場で書き換えて試せる）。
#
# Grove ログなどの特別な機能は、ここでは使わない（ランチャーが入ってから）。
# このファイルはランチャーを読み込まずに動くよう、ほかのファイルに頼らない。

import binascii
import hashlib
import json
import os
import time

import M5

DEFAULT_REPO = "https://haoling.github.io/m5-launcher/"
ROOT = "/flash"
STATE = ROOT + "/.launcher.json"  # 入れた版（{"version": ...}）

_SD_PINS = {
    "core2": dict(sck=18, miso=38, mosi=23, cs=4),
    "paper": dict(sck=14, miso=13, mosi=12, cs=4),
}


# ---------------------------------------------------------------- ファイル操作


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def _makedirs(path):
    cur = ""
    for part in path.strip("/").split("/"):
        cur += "/" + part
        if not _exists(cur):
            os.mkdir(cur)


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _sha256_file(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(2048)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return binascii.hexlify(h.digest()).decode()


# ---------------------------------------------------------------- ネットワーク


def _http_get(url):
    import requests

    r = requests.get(url)
    if r.status_code != 200:
        r.close()
        raise OSError("HTTP %d: %s" % (r.status_code, url))
    return r


def _download(url, path, sha256):
    """path に落とし、ハッシュを確かめる。合わなければ消して例外にする。"""
    h = hashlib.sha256()
    r = _http_get(url)
    try:
        with open(path, "wb") as f:
            while True:
                chunk = r.raw.read(2048)
                if not chunk:
                    break
                h.update(chunk)
                f.write(chunk)
    finally:
        r.close()
    if binascii.hexlify(h.digest()).decode() != sha256:
        _remove(path)
        raise ValueError("中身が一致しません: " + path)


def repo_base():
    conf = _load_json("/sd/config/launcher.json") or {}
    base = conf.get("repo") or DEFAULT_REPO
    return base if base.endswith("/") else base + "/"


def debug_mode():
    """デバッグモード（/sd/config/launcher.json の "debug": true）なら True。"""
    conf = _load_json("/sd/config/launcher.json") or {}
    return conf.get("debug") is True


def wifi_networks():
    conf = _load_json("/sd/config/wifi.json")
    if conf:
        return conf.get("networks") or [conf]
    try:
        import esp32

        nvs = esp32.NVS("uiflow")
        ssid = nvs.get_str("ssid0")
        if ssid:
            return [{"ssid": ssid, "password": nvs.get_str("pswd0")}]
    except Exception:  # noqa: BLE001
        pass
    return []


def connect_wifi(log):
    """つながれば True。設定が無ければ None、どれにもつながらなければ False。"""
    import network

    wlan = network.WLAN(network.STA_IF)
    wlan.active(True)
    if wlan.isconnected():
        return True
    nets = [n for n in wifi_networks() if n.get("ssid")]
    if not nets:
        return None
    for net in nets:
        log("Wi-Fi: " + net["ssid"] + " に接続中…")
        wlan.connect(net["ssid"], net.get("password", ""))
        start = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), start) < 20000:
            if wlan.isconnected():
                log("接続しました " + wlan.ifconfig()[0])
                return True
            time.sleep_ms(200)
        wlan.disconnect()
        log("つながりませんでした")
    return False


# ---------------------------------------------------------------- ランチャーを入れる


def installed_version():
    st = _load_json(STATE) or {}
    return st.get("version")


def install(base, log=print, debug=None):
    """配信元の device/files.json に合わせて /flash を最新にする。

    ふだんは .mpy にコンパイルしたもの（files）を、デバッグモードなら .py（debug_files）を入れる。
    debug を省くと /sd/config/launcher.json から読む。

    変わったファイルだけを「<名前>.tmp」に落としてハッシュを確かめ、全部そろってから置き換える
    （途中で失敗しても、置き換える前なら今のランチャーはそのまま残る）。
    一覧に無い古いファイル（clean に挙がったディレクトリの中）は消す。
    変えたファイルの数を返す（0 なら最新だった）。
    """
    r = _http_get(base + "device/files.json")
    try:
        listing = r.json()
    finally:
        r.close()
    if debug is None:
        debug = debug_mode()
    files = (debug and listing.get("debug_files")) or listing["files"]

    todo = [f for f in files if _sha256_file(ROOT + "/" + f["path"]) != f["sha256"]]
    for f in todo:
        path = ROOT + "/" + f["path"]
        if "/" in f["path"]:
            _makedirs(path.rsplit("/", 1)[0])
        log("取得: " + f["path"])
        _download(base + "device/" + f["path"], path + ".tmp", f["sha256"])

    for f in todo:
        path = ROOT + "/" + f["path"]
        _remove(path)
        os.rename(path + ".tmp", path)

    keep = {ROOT + "/" + f["path"] for f in files}
    removed = 0
    for d in listing.get("clean") or []:
        d = ROOT + "/" + d
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            p = d + "/" + n
            if p not in keep and not _is_dir(p):
                _remove(p)
                removed += 1

    st = _load_json(STATE) or {}
    if todo or removed or st.get("version") != listing.get("version") or st.get("debug", False) != debug:
        with open(STATE, "w") as f:
            json.dump({"version": listing.get("version"), "debug": debug}, f)
    return len(todo) + removed, listing.get("version")


# ---------------------------------------------------------------- 初回起動の画面


def _device():
    b = M5.getBoard()
    if b == M5.BOARD.M5StackCore2:
        return "core2"
    if b == M5.BOARD.M5Paper:
        return "paper"
    return "unknown"


def _mount_sd(dev):
    if "sd" in os.listdir("/"):
        return True
    pins = _SD_PINS.get(dev)
    if pins is None:
        return False
    import machine

    for slot in (2, 3):
        try:
            os.mount(machine.SDCard(slot=slot, width=1, freq=20000000, **pins), "/sd")
            return True
        except Exception as e:  # noqa: BLE001
            print("installer: sd slot", slot, e)
    return False


class _Screen:
    """文字を上から順に出すだけ（launcher.console の小さい版）。"""

    def __init__(self):
        lcd = M5.Lcd
        self.paper = _device() == "paper"
        self.fg, self.bg = (0x000000, 0xFFFFFF) if self.paper else (0xFFFFFF, 0x000000)
        fonts = lcd.FONTS
        self.font = (None if self.paper else getattr(fonts, "EFontJA16", None)) or fonts.EFontJA24
        self.margin = 16 if self.paper else 4
        if self.paper:
            try:  # 電子ペーパーは速い書き換えにする（launcher.gfx.epd_mode("fast") と同じ）
                modes = getattr(lcd, "EPDMode", None)
                lcd.setEpdMode(getattr(modes, "EPD_FAST", 3) if modes else 3)
            except Exception:  # noqa: BLE001
                pass
        self.clear()

    def clear(self):
        lcd = M5.Lcd
        lcd.fillScreen(self.bg)
        lcd.setFont(self.font)
        self.line_h = lcd.fontHeight() + 2
        self.y = self.margin
        self.title("初回の準備（m5-launcher）")

    def title(self, text):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, lcd.width(), self.line_h + 6, self.fg)
        lcd.setTextColor(self.bg, self.fg)
        lcd.drawString(text, 4, 3)
        self.y = self.line_h + 10

    def print(self, text=""):
        print(text)
        lcd = M5.Lcd
        lcd.setFont(self.font)
        width = lcd.width() - self.margin * 2
        for para in str(text).split("\n"):
            line = ""
            for ch in para + "\n":
                if ch == "\n" or (lcd.textWidth(line + ch) > width and line):
                    if self.y + self.line_h > lcd.height():
                        self.clear()
                    lcd.setTextColor(self.fg, self.bg)
                    lcd.drawString(line, self.margin, self.y)
                    self.y += self.line_h
                    line = "" if ch == "\n" else ch
                else:
                    line += ch

    def wait_input(self):
        def pressed():
            try:
                if M5.Touch.getCount() > 0:
                    return True
            except Exception:  # noqa: BLE001
                pass
            return M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed()

        while True:  # 触ったままなら離すまで待つ
            M5.update()
            try:
                if M5.Touch.getCount() == 0:
                    break
            except Exception:  # noqa: BLE001
                break
            time.sleep_ms(20)
        while True:
            M5.update()
            if pressed():
                return
            time.sleep_ms(20)


def _set_resume(app_id):
    # launcher.core.set_resume と同じ（次の起動でランチャーの画面を出さずにそのアプリを起動する）
    import esp32

    nvs = esp32.NVS("m5launcher")
    nvs.set_blob("resume", app_id.encode())
    nvs.commit()


def _try_once(scr, dev):
    sd = _mount_sd(dev)
    if not sd:
        scr.print("microSD: なし（Wi-Fi は本体の設定を使います）")
    ok = connect_wifi(scr.print)
    if ok is None:
        scr.print("")
        scr.print("初回の起動には Wi-Fi が必要です。")
        scr.print("microSD の /config/wifi.json に書いてください:")
        scr.print('{"ssid": "名前", "password": "パスワード"}')
        return False
    if not ok:
        scr.print("Wi-Fi の設定を確かめてください（/config/wifi.json）")
        return False
    base = repo_base()
    scr.print("配信元: " + base)
    if debug_mode():
        scr.print("デバッグモード（.py を入れます）")
    n, version = install(base, scr.print)
    scr.print("ランチャーを入れました（%d ファイル）" % n)
    scr.print("版: " + str(version))
    return True


def main():
    M5.begin()
    dev = _device()
    scr = _Screen()
    scr.print("ランチャーをダウンロードします。")
    while True:
        try:
            done = _try_once(scr, dev)
        except Exception as e:  # noqa: BLE001
            import sys

            sys.print_exception(e)
            scr.print("失敗: " + str(e))
            done = False
        if done:
            break
        scr.print("")
        scr.print("押す/触ると、もう一度試します")
        scr.wait_input()
        scr.clear()

    # 続けてアプリ同期を起動し、microSD のアプリも入れる
    scr.print("続けてアプリを同期します…")
    _set_resume("sync")
    time.sleep_ms(1000)
    import machine

    machine.reset()
