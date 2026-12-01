# m5-launcher: スマホ（Android の Gadgetbridge）と BLE でつながる
#
# Bangle.js（Espruino の腕時計）のふりをして Nordic UART Service（NUS）を出し、
# Gadgetbridge とつながる。外でも Wi-Fi（テザリング）を使わずに、
#   - 時刻を合わせる（Gadgetbridge はつなぐたびに setTime(...) を送ってくる）
#   - URL を取ってきてもらう（{"t":"http"}。「Bangle.js Gadgetbridge」で、端末の設定の
#     「インターネットを許可」をオンにしたときだけ）
# ができる。スマホ側は Gadgetbridge の設定で「Reconnect by BLE scan」をオンにしておくと、
# しばらく消えていた端末にもすぐ（数秒〜十数秒で）つなぎ直してくれる。
#
# やり取りは 1 行ずつ:
#   スマホ → 端末: 先頭に 0x10 が付いた JavaScript の行（setTime(...); や GB({...})）
#   端末 → スマホ: JSON の行。改行は \r\n にする（Gadgetbridge は \n の前の 1 文字を
#                   \r として捨てるので、\n だけだと最後の } が消える）
#
# 使い方（いちばん簡単なもの）:
#   from launcher import phone
#   r = phone.sync()          # つなぐ → 時刻を合わせる → /config/phone.json の url を取る → 切る
#   r["data"]                 # url の応答（JSON なら dict）。取れなければ None
#
# 細かく使うときは Phone を直接使う（gbprobe アプリを参照）。

import json
import time

try:
    import bluetooth
except ImportError:  # BLE の入っていないファーム
    bluetooth = None

CONF_PATH = "/sd/config/phone.json"

_IRQ_CENTRAL_CONNECT = 1
_IRQ_CENTRAL_DISCONNECT = 2
_IRQ_GATTS_WRITE = 3
_IRQ_MTU_EXCHANGED = 21

_NUS = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
_NUS_RX = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"  # スマホ → 端末（書き込み）
_NUS_TX = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"  # 端末 → スマホ（通知）

_MAX_LINE = 32 * 1024  # これより長い行は捨てる（壊れたデータでメモリを使い切らないように）

# MicroPython の time.time() の起点（ESP32 は版によって 2000 年か 1970 年）
_EPOCH_OFS = 0 if time.gmtime(0)[0] == 1970 else 946684800


class PhoneError(Exception):
    pass


def available():
    return bluetooth is not None


def load_conf():
    try:
        with open(CONF_PATH) as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def now_unix():
    return time.time() + _EPOCH_OFS


def set_clock(unix):
    """本体の時計（と RTC）を UTC の unix 秒で合わせる。ずれ（本体 - スマホ、秒）を返す。"""
    diff = now_unix() - unix
    if abs(diff) >= 2:
        import machine

        t = time.gmtime(unix - _EPOCH_OFS)
        # (年, 月, 日, 曜日, 時, 分, 秒, マイクロ秒)。UTC で渡すと RTC にも書き込まれる
        machine.RTC().datetime((t[0], t[1], t[2], t[6], t[3], t[4], t[5], 0))
    return diff


def _compact(obj):
    """空白の無い JSON（Espruino の JSON.stringify と同じ形）。"""
    try:
        return json.dumps(obj, separators=(",", ":"))
    except TypeError:  # separators の無い版
        return json.dumps(obj).replace(", ", ",").replace(": ", ":")


def _battery():
    try:
        import M5

        v = M5.Power.getBatteryLevel()
        return v if 0 <= v <= 100 else None
    except Exception:  # noqa: BLE001
        return None


class Phone:
    """Gadgetbridge とのつながり。

    log: 記録用の関数（文字列を 1 つ受け取る）。None なら記録しない。
    check: 待っている間に呼ぶ関数（入力を見て、やめたいときは例外を投げる、など）。
    debug: True なら、届いた書き込みを 1 つずつそのまま log に出す。
    """

    def __init__(self, log=None, check=None, debug=False):
        if bluetooth is None:
            raise PhoneError("このファームには bluetooth モジュールが入っていません")
        self.ble = bluetooth.BLE()
        self.log = log or (lambda s: None)
        self.check = check
        self.debug = debug
        self.name = None
        self.conn = None
        self.mtu = 23
        self.tx = self.rx = None
        self.active = False
        self._events = []
        self._buf = b""
        self._seq = 0
        self._http = {}  # id -> 応答（dict）
        self.time = None  # 届いた時刻（UTC の unix 秒）と、そのときの ticks_ms
        self.time_ticks = 0
        self.tz = None  # 時差（時間）
        self.messages = {}  # GB({...}) の種類（t）ごとの最後の 1 件
        self.on_message = None  # GB({...}) が届いたら呼ぶ関数（dict を 1 つ受け取る）
        self.bad_lines = 0

    # ------------------------------------------------------------ BLE

    def start(self):
        """BLE を始めてアドバタイズする。"""
        ble = self.ble
        ble.active(True)
        self.active = True
        if self.name is None:
            mac = ble.config("mac")[1]
            # Gadgetbridge は名前が "Bangle.js" で始まる端末を Bangle.js として扱う
            self.name = "Bangle.js %02x%02x" % (mac[-2], mac[-1])
        for k, v in (("gap_name", self.name), ("mtu", 247)):
            try:
                ble.config(**{k: v})
            except Exception as e:  # noqa: BLE001
                self.log("phone: config %s: %r" % (k, e))
        ble.irq(self._irq)
        nus = bluetooth.UUID(_NUS)
        service = (
            nus,
            (
                (bluetooth.UUID(_NUS_TX), bluetooth.FLAG_READ | bluetooth.FLAG_NOTIFY),
                (bluetooth.UUID(_NUS_RX), bluetooth.FLAG_WRITE | bluetooth.FLAG_WRITE_NO_RESPONSE),
            ),
        )
        ((self.tx, self.rx),) = ble.gatts_register_services((service,))
        # 書き込みは「追記」にする。読む前に次の書き込みが来ても消えないように
        ble.gatts_set_buffer(self.rx, 512, True)
        self.conn = None
        self.mtu = 23
        self._buf = b""
        name = self.name.encode()
        adv = bytes((2, 0x01, 0x06, len(name) + 1, 0x09)) + name  # フラグと名前
        uuid = bytes(nus)
        resp = bytes((len(uuid) + 1, 0x07)) + uuid  # NUS の UUID はスキャン応答に
        # 間隔は短め（30ms）。スマホがたまにしか探さないときでも見つかりやすいように
        ble.gap_advertise(30000, adv_data=adv, resp_data=resp)

    def close(self):
        """切って BLE を止める。"""
        if not self.active:
            return
        try:
            if self.conn is not None:
                self.ble.gap_disconnect(self.conn)
                time.sleep_ms(200)
        except Exception:  # noqa: BLE001
            pass
        self.conn = None
        try:
            self.ble.active(False)
        except Exception:  # noqa: BLE001
            pass
        self.active = False

    def _irq(self, event, data):
        # 割り込み（スケジューラ）の中では最低限だけして、あとは poll() に任せる
        if event == _IRQ_GATTS_WRITE:
            if data[1] == self.rx:
                self._events.append((3, self.ble.gatts_read(self.rx)))
        elif event == _IRQ_CENTRAL_CONNECT:
            self._events.append((1, data[0]))
        elif event == _IRQ_CENTRAL_DISCONNECT:
            self._events.append((2, data[0]))
        elif event == _IRQ_MTU_EXCHANGED:
            self._events.append((21, data[1]))

    # ------------------------------------------------------------ 受け取り

    def poll(self):
        """届いたものを処理する。待つ関数の中からも呼ばれる。"""
        ev = self._events
        while ev:
            kind, val = ev.pop(0)
            if kind == 3:
                if self.debug:
                    self.log("phone: rx %d %r" % (len(val), val))
                self._buf += val
                while True:
                    i = self._buf.find(b"\n")
                    if i < 0:
                        break
                    line = self._buf[:i]
                    self._buf = self._buf[i + 1 :]
                    self._line(line)
                if len(self._buf) > _MAX_LINE:
                    self.log("phone: too long line, dropped")
                    self._buf = b""
            elif kind == 1:
                self.conn = val
                self.log("phone: connected")
            elif kind == 2:
                self.conn = None
                self._buf = b""
                self.log("phone: disconnected")
            elif kind == 21:
                self.mtu = val

    def _line(self, line):
        # 行の頭の 0x03（Ctrl-C）と 0x10（エコーなし）と、前後の空白を落とす
        line = line.strip(b"\x03\x10\r\n ")
        if not line:
            return
        if line.startswith(b"setTime("):
            self._set_time(line)
        elif line.startswith(b"GB(") and line.endswith(b")"):
            try:
                d = json.loads(line[3:-1])
            except Exception:  # noqa: BLE001
                d = None
            if not isinstance(d, dict):
                self._bad(line)
                return
            self._message(d)
        else:
            # Espruino 向けの JavaScript（Bluetooth.println(...) など）。答えられないので記録だけ
            self.log("phone: ignored %r" % line[:80])

    def _bad(self, line):
        self.bad_lines += 1
        self.log("phone: bad line %r" % line[:120])

    def _set_time(self, line):
        # setTime(1796129264);E.setTimeZone(9.0);...
        # 秒は float にしない（ESP32 の MicroPython の float は 32 ビットで、128 秒単位に丸まる）
        e = line.find(b")")
        try:
            t = int(line[8:e].split(b".")[0])
        except ValueError:
            t = 0
        if not 1700000000 <= t < 4000000000:  # 壊れた行
            self._bad(line)
            return
        self.time = t
        self.time_ticks = time.ticks_ms()
        s = line.find(b"E.setTimeZone(")
        if s >= 0:
            e = line.find(b")", s)
            try:
                self.tz = float(line[s + 14 : e])
            except ValueError:
                pass

    def _message(self, d):
        t = d.get("t")
        if t == "http" and d.get("id") in self._http:
            self._http[d["id"]] = d
        self.messages[t] = d
        if self.on_message:
            self.on_message(d)

    # ------------------------------------------------------------ 待つ

    def _sleep(self, ms):
        if self.check:
            self.check()
        self.poll()
        time.sleep_ms(ms)

    def wait(self, cond, timeout_ms):
        """cond() が真になるまで待つ。なれば True、時間切れなら False。"""
        end = time.ticks_add(time.ticks_ms(), timeout_ms)
        while True:
            self.poll()
            if cond():
                return True
            if time.ticks_diff(end, time.ticks_ms()) <= 0:
                return False
            self._sleep(20)

    def wait_connect(self, timeout_ms):
        return self.wait(lambda: self.conn is not None, timeout_ms)

    def wait_time(self, timeout_ms=5000):
        """つないだ後、Gadgetbridge が時刻を送ってくるのを待つ。今の UTC の unix 秒か None。"""
        if not self.wait(lambda: self.time is not None, timeout_ms):
            return None
        return self.time + time.ticks_diff(time.ticks_ms(), self.time_ticks) // 1000

    # ------------------------------------------------------------ 送る

    def send(self, obj):
        """1 行の JSON を送る（MTU に合わせて分ける）。"""
        if self.conn is None:
            raise PhoneError("つながっていません")
        line = (_compact(obj) + "\r\n").encode()
        step = max(20, self.mtu - 3)
        for i in range(0, len(line), step):
            for n in range(5):
                try:
                    self.ble.gatts_notify(self.conn, self.tx, line[i : i + step])
                    break
                except OSError:
                    if n == 4:
                        raise
                    time.sleep_ms(50)
            time.sleep_ms(20)

    def send_battery(self):
        """電池の残りを Gadgetbridge に知らせる（Gadgetbridge の画面に出る）。"""
        bat = _battery()
        if bat is not None:
            self.send({"t": "status", "bat": bat})

    def http(self, url, timeout_ms=15000, retries=1, **extra):
        """スマホに URL を取ってきてもらい、応答の本文（文字列）を返す。

        extra は依頼にそのまま足す（method・body・headers など。Gadgetbridge の版による）。
        失敗したら PhoneError。
        """
        last = "応答がありません"
        for _ in range(retries + 1):
            self._seq += 1
            rid = "m5-%d" % self._seq
            self._http[rid] = None
            req = {"t": "http", "url": url, "id": rid}
            req.update(extra)
            self.send(req)
            got = self.wait(lambda: self._http.get(rid) is not None, timeout_ms)
            d = self._http.pop(rid, None)
            if not got:
                last = "応答がありません（%d 秒）" % (timeout_ms // 1000)
                self.log("phone: http timeout %s" % url)
                continue
            if d.get("err"):
                raise PhoneError("http: %s" % d["err"])
            return d.get("resp") or ""
        raise PhoneError("http: " + last)


def sync(url=None, connect_ms=30000, log=None, check=None, set_time=True, http_ms=15000):
    """つなぐ → 時刻を合わせる → url を取る → 切る、をまとめてする。

    url を省くと /config/phone.json の url を使う（それも無ければ取らない）。
    返す dict:
      connected  つながったか
      time       スマホの時刻（UTC の unix 秒）か None
      diff       時刻を合わせる前のずれ（本体 - スマホ、秒）か None
      data       url の応答（JSON なら読んだもの、そうでなければ文字列）か None
      error      うまくいかなかったときの理由（文字列）か None
    """
    if url is None:
        url = load_conf().get("url")
    r = {"connected": False, "time": None, "diff": None, "data": None, "error": None}
    p = None
    try:
        p = Phone(log=log, check=check)
        p.start()
        if not p.wait_connect(connect_ms):
            r["error"] = "スマホとつながりませんでした"
            return r
        r["connected"] = True
        r["time"] = p.wait_time(5000)
        if r["time"] is not None and set_time:
            r["diff"] = set_clock(r["time"])
        try:
            p.send_battery()
        except Exception:  # noqa: BLE001
            pass
        if url:
            body = p.http(url, timeout_ms=http_ms)
            try:
                r["data"] = json.loads(body)
            except ValueError:
                r["data"] = body
    except PhoneError as e:
        r["error"] = str(e)
    finally:
        if p is not None:
            p.close()
    return r
