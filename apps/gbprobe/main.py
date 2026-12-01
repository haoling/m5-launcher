# Gadgetbridge 試験: BLE で Gadgetbridge（Android）とつながるか、何が届くかを調べる
#
# Bangle.js（Espruino の腕時計）のふりをして、Nordic UART Service（NUS）を出す。
# Gadgetbridge は Bangle.js へ 1 行ずつ文字を送ってくる（先頭に 0x10 が付く）。
#   setTime(1764...);E.setTimeZone(9.0);...   時刻
#   GB({"t":"weather",...})                   天気・予定・通知など
# 届いた行はすべて /sd/gbprobe.log にそのまま残し、画面には要約だけを出す。
#
# 確かめたいこと（M5Paper のように「ときどき起きて受け取る」使い方ができるか）:
#   1. アドバタイズを始めてから Gadgetbridge がつないでくるまでの秒数
#      （特に、しばらく姿を消した後にもう一度現れたとき）
#   2. つないだ直後に、時刻・天気・予定をもう一度送ってくるか
#   3. こちらから {"t":"force_calendar_sync"} を送ると予定が届くか
#   4. {"t":"http","url":...} で、スマホに URL を取ってきてもらえるか
#      （「Bangle.js Gadgetbridge」で、端末の設定の「インターネットを許可」をオンにしたときだけ）
#
# そのため「アドバタイズ → つながる → しばらく受ける → 切って BLE を止める →
# cycle_sec 秒待つ」を繰り返す。設定は /sd/config/gbprobe.json（無くてもよい）:
#   {"cycle_sec": 300, "listen_sec": 20, "calendar_sync": true, "http_url": "https://..."}
#   http_url を "" にすると http は試さない。
#   cycle_sec を 0 にすると切らずにつなぎっぱなしにする。
#
# ボタンか画面を触ると終わってランチャーへ戻る。

import M5
import json
import time
from micropython import const

import launcher
from launcher import gfx
from launcher.console import Console

try:
    import bluetooth
except ImportError:  # BLE の入っていないファーム
    bluetooth = None

LOG_PATH = "/sd/gbprobe.log"
CONF_PATH = "/sd/config/gbprobe.json"

_IRQ_CENTRAL_CONNECT = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_GATTS_WRITE = const(3)
_IRQ_MTU_EXCHANGED = const(21)

if bluetooth is not None:
    _NUS = bluetooth.UUID("6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
    _NUS_RX = bluetooth.UUID("6E400002-B5A3-F393-E0A9-E50E24DCCA9E")  # スマホ → 端末（書き込み）
    _NUS_TX = bluetooth.UUID("6E400003-B5A3-F393-E0A9-E50E24DCCA9E")  # 端末 → スマホ（通知）
    _SERVICE = (
        _NUS,
        (
            (_NUS_TX, bluetooth.FLAG_READ | bluetooth.FLAG_NOTIFY),
            (_NUS_RX, bluetooth.FLAG_WRITE | bluetooth.FLAG_WRITE_NO_RESPONSE),
        ),
    )

# MicroPython の time.time() の起点（ESP32 は版によって 2000 年か 1970 年）
_EPOCH_OFS = 0 if time.gmtime(0)[0] == 1970 else 946684800


class Quit(Exception):
    pass


# ---------------------------------------------------------------- 記録


_t_start = time.ticks_ms()


def _stamp():
    t = time.gmtime()
    return "%02d:%02d:%02dZ +%.1fs" % (t[3], t[4], t[5], time.ticks_diff(time.ticks_ms(), _t_start) / 1000)


def log(msg):
    try:
        with open(LOG_PATH, "a") as f:
            f.write("%s %s\n" % (_stamp(), msg))
    except Exception as e:  # noqa: BLE001
        print("gbprobe: log:", e)


def load_conf():
    conf = {
        "cycle_sec": 300,
        "listen_sec": 20,
        "calendar_sync": True,
        "http_url": "https://haoling.github.io/m5-launcher/device/files.json",
    }
    try:
        with open(CONF_PATH) as f:
            conf.update(json.load(f))
    except Exception:  # noqa: BLE001
        pass
    return conf


# ---------------------------------------------------------------- 入力


class Input:
    def __init__(self):
        self.touching = True  # 起動したときのタッチは数えない

    def check(self):
        """ボタンかタッチが来たら Quit を投げる。"""
        M5.update()
        if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
            raise Quit()
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            return
        if n > 0 and not self.touching:
            raise Quit()
        self.touching = n > 0


# ---------------------------------------------------------------- BLE（Bangle.js のふり）


class Bangle:
    def __init__(self):
        self.ble = bluetooth.BLE()
        self.events = []
        self.conn = None
        self.mtu = 23
        self.name = None
        self.tx = self.rx = None

    def start(self):
        ble = self.ble
        ble.active(True)
        if self.name is None:
            mac = ble.config("mac")[1]
            self.name = "Bangle.js %02x%02x" % (mac[-2], mac[-1])
        try:
            ble.config(gap_name=self.name)
        except Exception as e:  # noqa: BLE001
            log("gap_name: %r" % e)
        try:
            ble.config(mtu=247)
        except Exception as e:  # noqa: BLE001
            log("mtu: %r" % e)
        ble.irq(self._irq)
        ((self.tx, self.rx),) = ble.gatts_register_services((_SERVICE,))
        ble.gatts_set_buffer(self.rx, 512, True)
        self.conn = None
        self.mtu = 23

    def stop(self):
        try:
            if self.conn is not None:
                self.ble.gap_disconnect(self.conn)
                time.sleep_ms(200)
        except Exception:  # noqa: BLE001
            pass
        self.conn = None
        self.ble.active(False)

    def advertise(self):
        name = self.name.encode()
        adv = bytes((2, 0x01, 0x06, len(name) + 1, 0x09)) + name  # フラグと名前
        uuid = bytes(_NUS)
        resp = bytes((len(uuid) + 1, 0x07)) + uuid  # NUS の UUID はスキャン応答に
        # 間隔は短め（30ms）。スマホがたまにしか探さないときでも見つかりやすいように
        self.ble.gap_advertise(30000, adv_data=adv, resp_data=resp)

    def _irq(self, event, data):
        # 割り込みの中では最低限だけして、あとは本体のループに任せる
        if event == _IRQ_CENTRAL_CONNECT:
            self.events.append(("conn", data[0]))
        elif event == _IRQ_CENTRAL_DISCONNECT:
            self.events.append(("disc", data[0]))
        elif event == _IRQ_GATTS_WRITE:
            if data[1] == self.rx:
                self.events.append(("rx", self.ble.gatts_read(self.rx)))
        elif event == _IRQ_MTU_EXCHANGED:
            self.events.append(("mtu", data[1]))

    def send(self, obj):
        """1 行の JSON を送る（MTU に合わせて分ける）。"""
        if self.conn is None:
            return
        # 改行は \r\n にする。Gadgetbridge は Espruino の println に合わせて、
        # \n の前の 1 文字を \r だと思って捨てる（\n だけだと最後の } が消える）
        line = (_compact(obj) + "\r\n").encode()
        log("TX %s (MTU %d)" % (line, self.mtu))
        step = max(20, self.mtu - 3)
        for i in range(0, len(line), step):
            for n in range(5):
                try:
                    self.ble.gatts_notify(self.conn, self.tx, line[i : i + step])
                    break
                except OSError as e:
                    log("notify: %r (%d)" % (e, n))
                    time.sleep_ms(50)
            time.sleep_ms(30)


def _compact(obj):
    """空白の無い JSON（Espruino の JSON.stringify と同じ形）。"""
    try:
        return json.dumps(obj, separators=(",", ":"))
    except TypeError:  # separators の無い版
        return json.dumps(obj).replace(", ", ",").replace(": ", ":")


# ---------------------------------------------------------------- 届いた行を読む


def parse_gb(line):
    """GB({...}) の中身を dict にする。読めなければ None。"""
    s = line.find(b"GB(")
    e = line.rfind(b")")
    if s < 0 or e <= s:
        return None
    try:
        return json.loads(line[s + 3 : e])
    except Exception:  # noqa: BLE001
        return None


def parse_set_time(line):
    s = line.find(b"setTime(")
    if s < 0:
        return None
    e = line.find(b")", s)
    # float にしない（ESP32 の MicroPython の float は 32 ビットで、今の時刻だと 128 秒単位に丸まる）
    try:
        return int(line[s + 8 : e].split(b".")[0])
    except Exception:  # noqa: BLE001
        return None


def summarize(d):
    t = d.get("t")
    if t == "weather":
        temp = d.get("temp")
        txt = d.get("txt") or ""
        if isinstance(temp, (int, float)):
            return "天気: %s %d℃ (%s/%s)" % (txt, round(temp - 273.15), _c(d.get("hi")), _c(d.get("lo")))
        return "天気: %s" % txt
    if t == "calendar":
        return "予定: %s" % (d.get("title") or "")
    if t == "http":
        if d.get("err"):
            return "http: 失敗 %s" % d.get("err")
        return "http: 成功（%d 文字）" % len(d.get("resp") or "")
    if t == "notify":
        return "通知: %s" % (d.get("src") or d.get("title") or "")
    return "GB: %s" % t


def _c(k):
    return "%d" % round(k - 273.15) if isinstance(k, (int, float)) else "?"


# ---------------------------------------------------------------- 本体


class Probe:
    def __init__(self, con, conf):
        self.con = con
        self.conf = conf
        self.inp = Input()
        self.bangle = Bangle()
        self.buf = b""
        self.cycle = 0
        self.t_conn = None
        self.t_http = None
        self.seen = {}  # この回に届いた種類と数

    def say(self, msg):
        self.con.print(msg)
        log("## " + msg)

    def idle(self, ms):
        """ms だけ待つ（その間も入力と BLE の出来事を見る）。"""
        end = time.ticks_add(time.ticks_ms(), ms)
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            self.inp.check()
            self.pump()
            time.sleep_ms(20)

    def pump(self):
        b = self.bangle
        while b.events:
            kind, val = b.events.pop(0)
            if kind == "conn":
                b.conn = val
                self.t_conn = time.ticks_ms()
                self.on_connect()
            elif kind == "disc":
                b.conn = None
                self.say("切れた（スマホ側から）")
                if self.conf["cycle_sec"] <= 0:
                    b.advertise()
            elif kind == "mtu":
                b.mtu = val
                log("MTU %d" % val)
            elif kind == "rx":
                self.buf += val
                while b"\n" in self.buf:
                    line, self.buf = self.buf.split(b"\n", 1)
                    self.on_line(line)

    def since_conn(self):
        return time.ticks_diff(time.ticks_ms(), self.t_conn) / 1000 if self.t_conn else 0

    def on_connect(self):
        waited = time.ticks_diff(self.t_conn, self.t_adv) / 1000
        self.say("つながった: %.1f 秒後" % waited)

    def on_line(self, line):
        log("RX %r" % line)
        line = line.strip(b"\x03\x10\r ")
        if not line:
            return
        kind = None
        if b"setTime(" in line:
            kind = "time"
            t = parse_set_time(line)
            if t is not None:
                diff = time.time() + _EPOCH_OFS - t
                self._first(kind, "時刻 (本体とのずれ %+d 秒)" % diff)
        if b"process.env.CONSOLE" in line:
            # 読めない行が来たときに、Gadgetbridge が相手の様子を見に来るらしい
            kind = "CONSOLE?"
            self._first(kind, "GB が CONSOLE を聞いてきた（送った行が読めなかった印？）")
            return
        if b"process.env.VERSION" in line or b'"ver"' in line:
            kind = "ver?"
            self.bangle.send({"t": "ver", "fw": "2v25", "hw": "BANGLEJS2"})
        d = parse_gb(line)
        if d is not None:
            kind = "GB:%s" % d.get("t")
            msg = summarize(d)
            if d.get("t") == "http" and self.t_http:
                msg += " %.1f 秒" % (time.ticks_diff(time.ticks_ms(), self.t_http) / 1000)
            self._first(kind, msg)
        elif b"GB(" in line:
            kind = "GB:読めない"
            self._first(kind, "読めない GB(): %s" % line[:40])
        if kind is None:
            kind = "その他"
            self._first(kind, "その他: %s" % line[:40])

    def _first(self, kind, msg):
        n = self.seen.get(kind, 0)
        self.seen[kind] = n + 1
        if n == 0:  # 種類ごとに最初の 1 回だけ画面に出す
            self.say("[%.1fs] %s" % (self.since_conn(), msg))

    def run_cycle(self):
        conf = self.conf
        b = self.bangle
        self.cycle += 1
        self.seen = {}
        self.t_conn = None
        b.start()
        b.advertise()
        self.t_adv = time.ticks_ms()
        self.say("--- %d 回目: %s でアドバタイズ" % (self.cycle, b.name))

        # つながるまで待つ
        while b.conn is None:
            self.idle(200)
            if self.cycle > 1 and time.ticks_diff(time.ticks_ms(), self.t_adv) % 30000 < 200:
                self.say("まだ待っている（%d 秒）" % (time.ticks_diff(time.ticks_ms(), self.t_adv) // 1000))

        # Gadgetbridge は、つないだ後に MTU を決めて、時刻を送ってくる。
        # それが済んでから（最大 10 秒待って）、1 行ずつ間を空けて送る
        for _ in range(50):
            if self.seen.get("time") and b.mtu > 23:
                break
            self.idle(200)
        self.idle(1000)
        bat = gfx.battery()
        b.send({"t": "status", "bat": bat if bat is not None else 50})
        self.idle(1500)
        if conf.get("calendar_sync"):
            b.send({"t": "force_calendar_sync", "ids": []})
            self.idle(1500)
        if conf.get("http_url"):
            self.t_http = time.ticks_ms()
            b.send({"t": "http", "url": conf["http_url"], "id": "probe%d" % self.cycle})

        if conf["cycle_sec"] <= 0:
            while True:  # つなぎっぱなし（切れたらまたアドバタイズする）
                self.idle(1000)

        self.idle(conf["listen_sec"] * 1000)
        got = ", ".join("%s×%d" % (k, n) for k, n in sorted(self.seen.items()))
        self.say("届いたもの: %s" % (got or "なし"))
        b.stop()
        self.say("BLE を止めた。%d 秒後にもう一度" % conf["cycle_sec"])
        self.idle(conf["cycle_sec"] * 1000)

    def run(self):
        log("==== start %r" % self.conf)
        try:
            while True:
                self.run_cycle()
        finally:
            try:
                self.bangle.stop()
            except Exception:  # noqa: BLE001
                pass
            log("==== end")


def main():
    con = Console(title="Gadgetbridge 試験")
    conf = load_conf()
    if bluetooth is None:
        con.print("このファームには bluetooth モジュールが入っていません")
        log("no bluetooth module")
        con.wait_input()
        launcher.home()
        return
    con.print("ログ: " + LOG_PATH)
    con.print("触ると終わります")
    try:
        Probe(con, conf).run()
    except Quit:
        pass
    launcher.home()


main()
