# PC に書く（Kindle。Kindle Scribe のペンで、同じ Wi-Fi の Windows PC の画面に直接書き込む）
#
#   ┌──────────────────────────────────────────────────┐
#   │[終了][黒][細][消][戻す][全消][隠す][映す][保存][向き]│ ← 上の帯（指でもペンでも押せる）
#   │ PC: DESKTOP-ABC（1920×1080）                      │ ← つながっている PC。押すと PC を選び直す
#   │ ┌──────────────────────────────────────────────┐ │
#   │ │                                              │ │ ← PC の画面と同じ形の枠。ここに書いたものが、
#   │ │                                              │ │    PC の画面の同じ位置に出る
#   │ └──────────────────────────────────────────────┘ │
#   └──────────────────────────────────────────────────┘
#
# - PC 側は windows/pcpen の M5PcPen.exe（Pages の pcpen/ から取れる）。画面の上に透明な層を出して、そこに描く。
#   層はマウスを素通りさせるので、PC の操作はそのままできる
# - PC は 1 秒ごとに UDP 47330 番へ名乗りを流している。それを聞いて一覧にし、選んだ PC に TCP 47331 番でつなぐ。
#   前につないだ PC が見つかれば、自動でつなぐ
# - ペンを浮かせている間は、PC の画面にペンの位置の印が出る（どこに書くか分かるように）
# - 線は Scribe が持ち、PC にはそのつど送る（つなぎ直したら全部送り直す）。消す・戻すも Scribe で決めて PC に送る
# - [映す] を押すと 映さない → 白黒 →（Colorsoft なら）カラー と変わる。映すと PC の画面が枠に出て、その上に書ける。書いている間と離してから 1.5 秒は映し直さない。
#   それ以外は 1 秒ごとに「G <幅> <高さ>」で聞き、PC は前に送ったときから画面が変わっていれば絵（「I <バイト数>」＋JPEG）を返す
# - Scribe は横に持つと、枠も横長になる（傾きセンサーで自動。[向き] で手で回すこともできる）
# - ブラウザのタブにも書ける（Pages の pcpen.html で作るブックマークレット）。Wi-Fi があればネットの中継（コード）で、
#   無ければ Bluetooth（Chrome の Web Bluetooth。Kindle が BLE のペリフェラル「M5 PC Pen xxxx」になる）でつなぐ
# - 切り抜きに書く: PC で画面の一部をクリップボードにコピーすると、PC が「Q」で知らせ、
#   枠がその絵に替わる。書いて［コピー］を押すと、元の大きさの絵に線を載せたものが PC のクリップボードに入る。［画面］で PC の画面に戻る
# - ［ペン］を押すと ペン → 矢印 → 四角 と変わる。矢印と四角は、ペンでなぞって離すと、始めと終わりの点から形にする
# - ペンの向き合わせは手書きノートのもの（/sd/config/inknote.json）を使う。ペンの無い Kindle（Colorsoft など）は指で書く
#
# 送る行（UTF-8、1 行 1 命令。座標は枠の左上 0・右下 10000）:
#   H <名前>  Z（全部消す。続けて送り直す）  B <番号> <色> <太さ>  P <x> <y> <筆圧 0〜10000> ...  E
#   X <番号>...（隠す）  R <番号>...（また見せる）  O <x> <y> <0 消す|1 ペン|2 消しゴム> <色>  V <0|1>  N（生きている）
#   G <幅> <高さ> <1 なら変わっていなくても> <1 ならカラー>（画面の絵が欲しい）  W <0 線だけ|1 線と画面>（PC のダウンロードに保存）
#   切り抜き: D <番号> <線の太さの倍率×1000>（これから送る線の相手。0 なら PC の画面）  T <番号> <幅> <高さ> <1 ならカラー>（切り抜きの絵が欲しい）
#   U <番号>（線を載せて PC のクリップボードへ）
# 受け取る行: S <幅> <高さ> <PC の名前>（画面の大きさ）  C（PC のメニューで「線を全部消す」）  I <バイト数>（続けて画面の JPEG）  K <ファイル名>（保存した）
#   Q <番号> <幅> <高さ>（新しい切り抜き）  I <バイト数> <番号>（続けて切り抜きの JPEG）  L <番号> <1 できた|0 だめ>（U の返事）
import json
import os
import socket
import sys
import time
from array import array

import M5
import _lcd
import kindle

# ランチャーの runtime（M5.py の置き場）。Bluetooth の部品（gb/gblink.py）と、チップを借りる sh（gb/btchip.sh）がある
RUNTIME = M5.__file__.rsplit("/", 1)[0] if "/" in getattr(M5, "__file__", "") else "/mnt/us/m5kindle/runtime"
if RUNTIME + "/gb" not in sys.path:
    sys.path.append(RUNTIME + "/gb")

BLACK = 0x000000
WHITE = 0xFFFFFF
CONF = "/sd/config/pcpen.json"
INKNOTE_CONF = "/sd/config/inknote.json"
SIM = os.getenv("M5K_SIM") == "1"
BEACON_PORT = 47330
FIREWALL = "iptables %s INPUT -p udp --dport 47330 -j ACCEPT 2>/dev/null"
# ブラウザ（ブックマークレット）とは、ネットの中継（workers/pcpen の Worker）でつなぐ。Kindle の MicroPython には TLS も
# 名前解決も無いので、名前は curl に引かせ、平文の ws://（80 番）で話す。試験では M5K_PCPEN_RELAY=<ip>:<port> で直接
RELAY_HOST = "m5-pcpen.ayapanda.workers.dev"
RELAY = "@relay"  # 「つなぐ PC」の名前の代わりに、中継につなぐ印
# Wi-Fi の無い所では Bluetooth（BLE）で、Chrome のブックマークレット（Web Bluetooth）とつなぐ。Kindle は Nordic UART
# Service のペリフェラルになり（runtime/gb/gblink.py）、行はそのまま流す（Kindle → ブラウザは通知、逆は書き込み）。
# チップは runtime/gb/btchip.sh で純正から借りる（スマホ経由の通信 runtime/btrelay が使っていれば、その間は止める）。
# 試験では M5K_PCPEN_BLE=<仮想コントローラーの pty> で直接
BLE = "@ble"
BLE_NAME = "M5 PC Pen"
BLE_POLL_MS = 15000  # Bluetooth は遅いので、画面を聞くのは 15 秒に 1 回（はおりん了承 12-28）

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_PRESSURE = 0, 1, 24
BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2 = 320, 321, 330, 331, 332

COLORS = ("黒", "赤", "青", "蛍光")  # PC 側（Canvas.cs）の色の並びと同じ。3 は黄色の半透明のマーカー
COLOR_RGB = (0x202020, 0xE53935, 0x1E63D6, 0xFFD600)  # カラーの画面でカラーで映しているときの、Kindle 側の線の色
WIDTHS = (("細", 1.2), ("中", 2.2), ("太", 4.0))  # Scribe に出す線の半径（0.1 mm 単位）
MARKER_R = 9.0
TOOLS = ("ペン", "矢印", "四角")
CLIP_ZOOM = 3  # 切り抜きの 1 ドットを、Kindle の何ドットまで広げるか（小さい切り抜きを広げすぎると、戻したとき字が潰れる）
PC_THIN = 2.5  # PC 側の「細」の太さ（倍率 1 のときのドット数。Canvas.cs の Widths[0]）
ERASER_R = 14  # 消しゴムの半径（論理座標）
BAR, STATUS, MARGIN = 64, 34, 10
FRAME_KEY = 7301  # 映した PC の画面の絵（_lcd.jpg_load の呼び名）
QUIET_MS = 1500  # ペンを離してから、これだけたつまでは PC の画面を映し直さない
POLL_MS = 1000  # PC の画面が変わったかを聞く間隔


# ---------------------------------------------------------------- 設定


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_conf(c):
    try:
        with open(CONF + ".new", "w") as f:
            json.dump(c, f)
        os.rename(os.sd_map(CONF + ".new"), os.sd_map(CONF))
    except OSError as e:
        print("pcpen: conf", e)


def my_name(has_pen):
    n = load_json("/sd/config/inbox.json").get("name")
    if n and n != "Kindle":
        return n
    return "Kindle Scribe" if has_pen else "Kindle"


# ---------------------------------------------------------------- ペン（手書きノートと同じ読み方）


def _bits_has(words, bit):
    try:
        vals = [int(w, 16) for w in words.split()]
    except ValueError:
        return False
    vals.reverse()
    width = 64 if any(len(w) > 8 for w in words.split()) else 32
    i = bit // width
    return i < len(vals) and (vals[i] >> (bit % width)) & 1 == 1


def find_pen():
    """ペン（Wacom）の /dev/input/eventN。無ければ None。"""
    if os.getenv("INKNOTE_PEN"):
        return os.getenv("INKNOTE_PEN")
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return None
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if ev and "virtual" not in info.get("SSysfs", "") and _bits_has(info.get("BKEY", ""), BTN_TOOL_PEN) \
                and _bits_has(info.get("BABS", ""), ABS_X):
            return "/dev/input/" + ev[0]
    return None


class Pen:
    def __init__(self, path, aff):
        self.fd = kindle.ev_open(path, True)  # 専有する（Kindle 本体に渡さない）
        self.xr = kindle.ev_absinfo(self.fd, ABS_X)
        self.yr = kindle.ev_absinfo(self.fd, ABS_Y)
        try:
            self.pr = kindle.ev_absinfo(self.fd, ABS_PRESSURE)
        except OSError:
            self.pr = (0, 0)
        kindle.fb_open()
        self.fbw, self.fbh = kindle.fb_native()
        self.aff = aff if aff and len(aff) == 6 else None
        self.rx = self.ry = self.p = 0
        self.touch = self.rubber = self.side = self.near = False

    def close(self):
        kindle.ev_close(self.fd)

    def fb(self):
        nx = (self.rx - self.xr[0]) / max(1, self.xr[1] - self.xr[0])
        ny = (self.ry - self.yr[0]) / max(1, self.yr[1] - self.yr[0])
        a = self.aff or (self.fbw, 0, 0, 0, self.fbh, 0)
        return int(a[0] * nx + a[1] * ny + a[2]), int(a[3] * nx + a[4] * ny + a[5])

    def pressure(self):
        lo, hi = self.pr
        if hi <= lo:
            return 1.0
        return min(1.0, max(0.0, (self.p - lo) / (hi - lo)))

    def read(self, timeout):
        """入力を 1 件読み、EV_SYN（1 回分そろった）なら True。無ければ None。"""
        ev = kindle.ev_read(self.fd, timeout)
        if ev is None:
            return None
        t, c, v = ev
        if t == EV_ABS:
            if c == ABS_X:
                self.rx = v
            elif c == ABS_Y:
                self.ry = v
            elif c == ABS_PRESSURE:
                self.p = v
        elif t == EV_KEY:
            if c == BTN_TOUCH:
                self.touch = v != 0
            elif c == BTN_TOOL_RUBBER:
                self.rubber = v != 0
                self.near = v != 0 or self.near
            elif c == BTN_TOOL_PEN:
                self.near = v != 0
            elif c in (BTN_STYLUS, BTN_STYLUS2):
                self.side = v != 0
        return t == EV_SYN


# ---------------------------------------------------------------- PC とのやりとり


def _ip_of(addr):
    """recvfrom の相手（MicroPython の unix 版は sockaddr のバイト列、ほかはタプル）から IP の文字列。"""
    if isinstance(addr, tuple):
        return addr[0]
    try:
        return "%d.%d.%d.%d" % tuple(addr[4:8])
    except (TypeError, ValueError, IndexError):
        return None


class Link:
    """PC を見つけてつなぎ、行を送る・受け取る。切れたら、同じ PC の名乗りが聞こえたときにつなぎ直す。"""

    def __init__(self):
        self.pcs = {}  # 名前 -> (ip, port, w, h, 聞こえた時刻)
        self.udp = None
        self.sock = None
        self.peer = None  # つないでいる（つなぎたい）PC の名前
        self.screen = (1920, 1080)
        self.buf = b""
        self.need = 0
        self.need_id = 0
        self.out = []
        self.last_try = 0
        self.last_sent = 0
        self.ws = False  # 中継（WebSocket）でつないでいる
        self.wsbuf = b""
        self.relay_ip = None
        self.pcs_n = 0
        self.ble = None  # gblink.Peripheral（Bluetooth でつないでいるとき）
        self.ble_dev = None  # 借りた Bluetooth のデバイス（返すまで持つ）
        self.ble_sub = False  # ブラウザがつながって通知を購読している
        if not SIM:
            os.system(FIREWALL % "-I")
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(socket.getaddrinfo("0.0.0.0", BEACON_PORT)[0][-1])
            u.settimeout(0)
            self.udp = u
        except OSError as e:
            print("pcpen: udp", e)

    def close(self):
        self.drop()
        self.ble_give()
        if self.udp:
            self.udp.close()
        if not SIM:
            os.system(FIREWALL % "-D")

    def listen(self):
        """届いている名乗りを読む。一覧が変わったら True。"""
        changed = False
        while self.udp:
            try:
                data, addr = self.udp.recvfrom(512)
            except OSError:
                break
            try:
                f = data.decode().split(" ", 5)
            except (UnicodeError, ValueError):
                continue
            if len(f) < 6 or f[0] != "M5PCPEN":
                continue
            ip = _ip_of(addr)
            if not ip:
                continue
            name = f[5].strip()
            old = self.pcs.get(name)
            self.pcs[name] = (ip, int(f[2]), int(f[3]), int(f[4]), time.time())
            if old is None or old[0] != ip:
                changed = True
        now = time.time()
        for k in [k for k, v in self.pcs.items() if now - v[4] > 6]:
            del self.pcs[k]
            changed = True
        return changed

    def connected(self):
        return self.sock is not None or self.ble is not None

    def connect(self, name, hello):
        pc = self.pcs.get(name)
        self.peer = name
        self.last_try = time.time()
        if not pc:
            return False
        self.drop()
        ip, port, w, h, _t = pc
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(3)
            s.connect(socket.getaddrinfo(ip, port)[0][-1])
            s.settimeout(0)
        except OSError as e:
            print("pcpen: connect", name, ip, e)
            return False
        self.sock = s
        self.screen = (w, h)
        self.buf = b""
        self.need = 0
        self.send("H " + hello)
        print("pcpen: connected", name, ip, w, h)
        return True

    # --- 中継（ブラウザ）

    def _relay_addr(self):
        v = os.getenv("M5K_PCPEN_RELAY")
        if v:
            h, _, p = v.partition(":")
            return h, int(p or 80)
        if not self.relay_ip:
            tmp = "/tmp/pcpen-relay-ip"
            os.system("curl -s -m 6 -o /dev/null -w '%%{remote_ip}' http://%s/ > %s 2>/dev/null" % (RELAY_HOST, tmp))
            try:
                with open(tmp) as f:
                    ip = f.read().strip()
            except OSError:
                ip = ""
            if not ip or ":" in ip:  # IPv6 は使えない
                print("pcpen: relay ip?", ip)
                return None
            self.relay_ip = ip
        return self.relay_ip, 80

    def connect_relay(self, room, hello):
        """中継の部屋 room に Kindle としてつなぐ（WebSocket）。"""
        self.peer = RELAY
        self.last_try = time.time()
        self.drop()
        addr = self._relay_addr()
        if not addr:
            return False
        ip, port = addr
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(5)
            s.connect(socket.getaddrinfo(ip, port)[0][-1])
            s.send(("GET /ws?room=%s&role=kindle HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    "Sec-WebSocket-Key: bTVwY3Blbi1raW5kbGUxMg==\r\nSec-WebSocket-Version: 13\r\n\r\n"
                    % (room, RELAY_HOST)).encode())
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 4096:
                d = s.recv(1024)
                if not d:
                    break
                head += d
            if b" 101 " not in head.split(b"\r\n", 1)[0]:
                raise OSError("handshake: %r" % head[:80])
            s.settimeout(0)
        except OSError as e:
            print("pcpen: relay", ip, e)
            self.relay_ip = None  # 次は引き直す
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
            return False
        self.sock = s
        self.ws = True
        self.wsbuf = head.split(b"\r\n\r\n", 1)[1]
        self.buf = b""
        self.need = 0
        self.pcs_n = 0
        self.screen = (1920, 1080)  # ブラウザがつながると、タブの大きさが来る
        self.send("H " + hello)
        print("pcpen: relay connected", ip, room)
        return True

    # --- Bluetooth（ブラウザの Web Bluetooth）

    @staticmethod
    def ble_available():
        if os.getenv("M5K_PCPEN_BLE"):
            return True
        for d in ("/dev/stpbt", "/dev/ttymxc2"):
            try:
                os.stat(d)
                return True
            except OSError:
                pass
        return False

    def ble_take(self):
        """Bluetooth のチップを純正（とスマホ経由の通信の係）から借りる。借りたデバイスのパス。"""
        if self.ble_dev:
            return self.ble_dev
        dev = os.getenv("M5K_PCPEN_BLE")
        if not dev:
            rt = RUNTIME
            out = "/tmp/pcpen-bt"
            try:
                os.remove(out)
            except OSError:
                pass
            # スマホ経由の通信の係が動いていれば止める（止めていた印 paused が無かったなら、返すときに印を消す）
            os.system("[ -f /var/tmp/m5k-relay/paused ] && echo 1 > /tmp/pcpen-relay-paused || rm -f /tmp/pcpen-relay-paused;"
                      " [ -f %s/btrelay/relay.sh ] && sh %s/btrelay/relay.sh stop >/dev/null 2>&1;"
                      " . %s/gb/btchip.sh && m5k_bt_take >/dev/null 2>&1 && echo \"$M5K_BT_CHIP $M5K_BT_DEV\" > %s"
                      % (rt, rt, rt, out))
            try:
                with open(out) as f:
                    chip, dev = f.read().split()
            except (OSError, ValueError):
                print("pcpen: bt take failed")
                self.ble_untake()
                return None
            self.ble_chip = chip
        self.ble_dev = dev
        return dev

    def ble_untake(self):
        if os.getenv("M5K_PCPEN_BLE"):
            return
        rt = RUNTIME
        # はおりんは純正の Bluetooth を使わないので、MediaTek の純正は止めたまま（btrelay と同じ。12-24）
        os.system("M5K_BT_CHIP=%s M5K_BT_KEEP=1; . %s/gb/btchip.sh && m5k_bt_give >/dev/null 2>&1;"
                  " [ -f /tmp/pcpen-relay-paused ] || rm -f /var/tmp/m5k-relay/paused"
                  % (getattr(self, "ble_chip", "") or "mtk", rt))

    def ble_give(self):
        if self.ble_dev:
            self.ble_dev = None
            self.ble_untake()

    def connect_ble(self, hello):
        """Bluetooth のペリフェラルになって、ブラウザを待つ（つながったら J 1 を受け取ったことにする）。"""
        self.peer = BLE
        self.last_try = time.time()
        self.drop()
        dev = self.ble_take()
        if not dev:
            return False
        try:
            import gblink
            p = gblink.Peripheral(dev)
            p.setup()
            try:  # 1 回に送れる長さを 251 に（つなぐ相手が受ければ速くなる）
                p.cmd(0x08, 0x024, b"\xfb\x00\x48\x08")
            except gblink.HciError:
                pass
            p.name = "%s %02x%02x" % (BLE_NAME, p.addr[1], p.addr[0])
            p.on_rx = self._ble_rx
            p.advertise(True)
        except Exception as e:  # noqa: BLE001
            print("pcpen: ble", e)
            try:
                p.f.close()
            except Exception:  # noqa: BLE001
                pass
            self.ble_give()  # 次は借り直す（チップが止まっていたかもしれない）
            return False
        self.ble = p
        self.ble_sub = False
        self.buf = bytearray()  # 画面の絵が少しずつ届くので、足していく
        self.need = 0
        self.pcs_n = 0
        self.screen = (1920, 1080)  # ブラウザがつながると、タブの大きさが来る
        self.hello = hello
        print("pcpen: ble advertising", p.name)
        return True

    def _ble_rx(self, data):
        self.buf += data

    def _ble_pump(self):
        """チップから届いたものを処理し、ブラウザがつながった・切れたら J 1 / J 0 を返す。切れたら None。"""
        p = self.ble
        try:
            p.pump(0)
            sub = p.conn is not None and p.cccd & 1
            if bool(sub) != self.ble_sub:
                self.ble_sub = bool(sub)
                if sub:
                    self.send("H " + self.hello)
                    return ["J 1"]
                if p.conn is None:
                    p.advertise(True)  # 切れた。次のブラウザを待つ
                return ["J 0"]
        except Exception as e:  # noqa: BLE001
            print("pcpen: ble", e)
            self.drop()
            self.ble_give()
            return None
        return []

    def ble_name(self):
        return self.ble.name if self.ble else BLE_NAME

    @staticmethod
    def ws_frame(data, op=1):
        """WebSocket の 1 フレーム（クライアントからは覆いが要る。覆いの鍵を 0 にして、中身はそのまま）。"""
        n = len(data)
        if n < 126:
            h = bytes((0x80 | op, 0x80 | n))
        elif n < 65536:
            h = bytes((0x80 | op, 0x80 | 126, n >> 8, n & 255))
        else:
            h = bytes((0x80 | op, 0x80 | 127, 0, 0, 0, 0, (n >> 24) & 255, (n >> 16) & 255, (n >> 8) & 255, n & 255))
        return h + b"\0\0\0\0" + data

    def ws_items(self):
        """届いたフレームをほどく。テキストは行の流れ（self.buf）に足し、バイナリは画面の絵として返す。"""
        out = []
        b = self.wsbuf
        while len(b) >= 2:
            op, n = b[0] & 15, b[1] & 127
            i = 2
            if n == 126:
                if len(b) < 4:
                    break
                n, i = (b[2] << 8) | b[3], 4
            elif n == 127:
                if len(b) < 10:
                    break
                n, i = int.from_bytes(b[2:10], "big"), 10
            if b[1] & 0x80:
                i += 4  # サーバーからは覆いは無いはず
            if len(b) < i + n:
                break
            payload, b = b[i:i + n], b[i + n:]
            if op == 1:
                self.buf += payload + (b"" if payload.endswith(b"\n") else b"\n")
            elif op == 2:
                out.append(bytes(payload))
            elif op == 9:  # ping → pong
                self._raw(self.ws_frame(payload, 10))
            elif op == 8:
                self.wsbuf = b""
                self.drop()
                return out
        self.wsbuf = b
        return out

    def _raw(self, data):
        t0 = time.ticks_ms()
        while data:
            try:
                n = self.sock.send(data)
                data = data[n:]
            except OSError as e:
                if e.args and e.args[0] == 11 and time.ticks_diff(time.ticks_ms(), t0) < 2000:
                    time.sleep_ms(5)
                    continue
                raise

    def drop(self):
        self.ws = False
        if self.ble:
            try:
                self.ble.close()  # 切って、アドバタイズをやめる（チップは借りたまま）
            except Exception:  # noqa: BLE001
                pass
            self.ble = None
            self.ble_sub = False
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self.out = []

    def send(self, line):
        self.out.append(line)

    def flush(self):
        """溜めた行をまとめて送る。切れていれば False。"""
        if self.ble:
            return self._ble_flush()
        if not self.sock:
            self.out = []
            return True
        if not self.out:
            if time.time() - self.last_sent < 3:
                return True
            self.out.append("N")
        data = ("\n".join(self.out) + "\n").encode()
        self.out = []
        if self.ws:
            data = self.ws_frame(data)
        try:
            self._raw(data)  # EAGAIN なら少し待つ
        except OSError as e:
            print("pcpen: send", e)
            self.drop()
            return False
        self.last_sent = time.time()
        return True

    def _ble_flush(self):
        if not self.ble_sub:
            self.out = []  # ブラウザがつながったら全部送り直す
            return True
        if not self.out:
            if time.time() - self.last_sent < 3:
                return True
            self.out.append("N")
        data = ("\n".join(self.out) + "\n").encode()
        self.out = []
        try:
            self.ble.notify(data)
        except Exception as e:  # noqa: BLE001
            print("pcpen: ble send", e)
            self.ble_sub = False
            return False
        self.last_sent = time.time()
        return True

    def recv(self):
        """PC から来たものの並び（行は str、画面の絵は bytes、切り抜きの絵は (番号, bytes)）。切れたら None。"""
        items = []
        if self.ble:
            items = self._ble_pump()
            if items is None:
                return None
            return items + self._lines()
        if not self.sock:
            return []
        while True:
            try:
                d = self.sock.recv(65536)
            except OSError:
                break
            if not d:
                print("pcpen: closed by pc")
                self.drop()
                return None
            if self.ws:
                self.wsbuf += d
            else:
                self.buf += d
        items = self.ws_items() if self.ws else []
        if self.ws and not self.sock:
            return None
        return items + self._lines()

    def _lines(self):
        """self.buf から行と画面の絵を切り出す。"""
        items = []
        while True:
            if self.need:  # 「I <バイト数>」の後の JPEG を待っている
                if len(self.buf) < self.need:
                    break
                data = bytes(self.buf[:self.need])
                items.append((self.need_id, data) if self.need_id else data)
                self.buf = self.buf[self.need:]
                self.need = 0
                continue
            i = self.buf.find(b"\n")
            if i < 0:
                break
            line = bytes(self.buf[:i])
            self.buf = self.buf[i + 1:]
            try:
                line = line.decode().strip()
            except UnicodeError:
                continue
            if line.startswith("I "):
                f = line.split()
                self.need = int(f[1])
                self.need_id = int(f[2]) if len(f) > 2 else 0  # 番号があれば切り抜きの絵
                continue
            items.append(line)
        return items


# ---------------------------------------------------------------- 本体


class Stroke:
    __slots__ = ("id", "color", "width", "pts", "hidden", "eraser")

    def __init__(self, sid, color, width, eraser=False):
        self.id = sid
        self.color = color
        self.width = width
        self.pts = array("h")  # u, v, 筆圧（どれも 0〜10000）
        self.hidden = False
        self.eraser = eraser


class App:
    def __init__(self):
        M5.Lcd.setRotation(0)
        sw_, sh_, dpi = M5.screen_size()
        self.W0, self.H0 = max(540, (960 * sw_ // sh_) // 4 * 4), 960
        M5.set_logical(self.W0, self.H0)
        self.SW, self.SH, _pw, _ph = _lcd.geom()
        self.dpmm = dpi / 25.4 * (self.SW / sw_)  # スプライトの 1 mm のドット数
        self.conf = load_json(CONF)
        self.color = int(self.conf.get("color", 0)) % len(COLORS)
        self.width_i = int(self.conf.get("width", 0)) % len(WIDTHS)
        self.eraser = False
        self.shown = True
        # PC の画面を枠に映すか: 0 映さない・1 白黒・2 カラー（カラーの画面の Kindle だけ）
        self.color_screen = bool(getattr(_lcd, "is_color", lambda: False)())
        self.mirror = int(self.conf.get("mirror", 1)) % (3 if self.color_screen else 2)
        self.frame = None  # 映している絵の (幅, 高さ)
        self.pending = None  # 書いている間に届いた絵（離してから出す）
        self.force = True  # 次は変わっていなくても送ってもらう
        self.req_t = self.last_ink = time.ticks_ms()
        self.tool = 0  # TOOLS の何番目か
        self.clip = None  # 切り抜きに書いているとき (番号, 幅, 高さ)
        self.clip_new = None  # 書きかけがある間に届いた、次の切り抜き
        self.clip_saved = True  # 切り抜きの線は［コピー］した（または何も書いていない）
        self.toast_t = None  # 知らせを出した時刻（出していなければ None）
        self.screen_work = None  # 切り抜きに書いている間、PC の画面の方の線などをしまっておく
        self.strokes = []
        self.by_id = {}
        self.next_id = 1
        self.undo = []
        self.cur = None  # 書いている線（Stroke）、ペンを枠の外で下ろしたら False（離すまで無視）
        self.hits = []
        self.hover = None  # PC に出しているペンの位置の印 (u, v, mode)
        self.hover_t = 0
        self.picking = False  # PC の一覧を出している
        self.pick_btns = []
        self.buttons = []
        path = find_pen()
        self.pen = None
        if path and not SIM:
            try:
                self.pen = Pen(path, (load_json(INKNOTE_CONF).get("pen") or {}).get("aff"))
            except OSError as e:
                print("pcpen: pen open failed", e)
        self.link = Link()
        self.name = my_name(self.pen is not None)
        # ブラウザ（ブックマークレット）とつなぐ中継の部屋のコード。Kindle ごとに 1 つ決めて覚える（Pages の「PC に書く」で入れる）
        self.room = self.conf.get("room")
        if not self.room:
            abc = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 見間違えやすい字（0 O 1 I）は使わない
            self.room = "".join(abc[b % len(abc)] for b in os.urandom(8))
            self.conf["room"] = self.room
            save_conf(self.conf)
        self.tilt = self._tilt()
        self.rot = self.tilt if self.tilt else int(self.conf.get("rot", 0))
        self.layout()

    # --- 向きと枠

    @staticmethod
    def _tilt():
        f = getattr(M5, "tilt", None)
        return f() if f else 0

    def layout(self):
        """向きと PC の画面の形から、枠を決めて全部描き直す。"""
        M5.Lcd.setRotation(self.rot)
        self.W, self.H = M5.Lcd.width(), M5.Lcd.height()
        # スプライト（回転なしのドット）→ 論理座標（今の向き）の 1 次変換を、3 つの角から求める
        pts = []
        for sx, sy in ((0, 0), (self.SW - 1, 0), (0, self.SH - 1)):
            p = _lcd.touch_xy(*_lcd.fb_xy(sx, sy))
            pts.append(p)
        if None in pts:
            # 試験（M5K_SIM）では fb が無いので、回転 0 として扱う
            k = self.W0 / self.SW
            pts = [(0, 0), ((self.SW - 1) * k, 0), (0, (self.SH - 1) * k)]
        (x0, y0), (x1, y1), (x2, y2) = pts
        self.ax, self.ay = (x1 - x0) / (self.SW - 1), (y1 - y0) / (self.SW - 1)
        self.bx, self.by = (x2 - x0) / (self.SH - 1), (y2 - y0) / (self.SH - 1)
        self.ox, self.oy = x0, y0
        det = self.ax * self.by - self.bx * self.ay
        self.det = det if det else 1
        pw, ph = self.clip[1:] if self.clip else self.link.screen
        top = BAR + STATUS
        aw, ah = self.W - 2 * MARGIN, self.H - top - MARGIN
        if self.clip:
            k = CLIP_ZOOM * self.W0 / self.SW
            aw, ah = min(aw, max(60, int(pw * k))), min(ah, max(60, int(ph * k)))
        if aw * ph > ah * pw:
            w, h = ah * pw // ph, ah
        else:
            w, h = aw, aw * ph // pw
        w, h = max(1, w), max(1, h)
        self.pad = ((self.W - w) // 2, top + (self.H - top - MARGIN - h) // 2, w, h)
        self.force = True  # 枠の大きさが変わったかもしれないので、絵を送り直してもらう
        self.send_target()
        self.draw_all(True)

    def s2l(self, sx, sy):
        return self.ox + self.ax * sx + self.bx * sy, self.oy + self.ay * sx + self.by * sy

    def l2s(self, lx, ly):
        dx, dy = lx - self.ox, ly - self.oy
        return int((dx * self.by - self.bx * dy) / self.det), int((self.ax * dy - self.ay * dx) / self.det)

    def uv(self, lx, ly):
        px, py, pw, ph = self.pad
        return (lx - px) / pw, (ly - py) / ph

    def uv2s(self, u, v):
        px, py, pw, ph = self.pad
        return self.l2s(px + u / 10000 * pw, py + v / 10000 * ph)

    # --- 描く

    def r4(self, s, p):
        if s.color == 3:
            r = MARKER_R / 10 * self.dpmm
        else:
            r = WIDTHS[s.width][1] / 10 * self.dpmm * (0.45 + 0.75 * p / 10000)
        return max(2, int(r * 4))

    def ink_of(self, s, start=0):
        pts = s.pts
        a = array("h")
        for i in range(max(0, start), len(pts), 3):
            x, y = self.uv2s(pts[i], pts[i + 1])
            a.extend((x, y, self.r4(s, pts[i + 2])))
        return a

    def look(self):
        """枠に出す絵: 0 無し・1 白黒・2 カラー。切り抜きは必ず出す（カラーの画面ならカラーで）。"""
        if self.clip:
            return 2 if self.color_screen else 1
        return self.mirror

    def ink(self, a, mode, color=0):
        """線を描く。PC の画面を映しているときは、暗い所でも見えるよう白い縁を付ける。
        カラーで映しているときは線も色で（ほかは黒）"""
        if self.look() and self.frame and not self.picking:
            h = array("h", a)
            grow = max(4, int(self.dpmm * 0.4 * 4))
            for j in range(2, len(h), 3):
                h[j] += grow
            _lcd.ink(h, WHITE, mode)
        _lcd.ink(a, COLOR_RGB[color] if self.look() == 2 else BLACK, mode)

    def draw_all(self, flash=False):
        self.toast_t = None
        lcd = M5.Lcd
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            self.draw_bar()
            self.draw_status()
            px, py, pw, ph = self.pad
            lcd.drawRect(px - 2, py - 2, pw + 4, ph + 4, BLACK)
            lcd.drawRect(px - 1, py - 1, pw + 2, ph + 2, BLACK)
            if self.picking:
                self.draw_pick()
        finally:
            lcd._depth -= 1
            lcd._show(flash)
        if not self.picking:
            self.repaint_pad()

    def repaint_pad(self):
        """枠の中を描き直す（消した・戻した・PC の画面が届いたとき）。"""
        px, py, pw, ph = self.pad
        x0, y0 = self.l2s(px, py)
        x1, y1 = self.l2s(px + pw, py + ph)
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        _lcd.ink_fill(x0, y0, x1 - x0, y1 - y0, WHITE, 2)
        if self.look() and self.frame and not self.picking:
            # 白黒で映すときは、白と黒だけにする（灰色が残ると、ペンの線を速い書き換えで出せない）。
            # カラーのときはそのまま（色が出るぶん、線の書き換えが遅くなる見込み）
            k = self.SW / self.W0  # 論理座標 1 = 回した向きのスプライトの何ドットか
            fw, fh = self.frame
            try:
                _lcd.jpg_draw(FRAME_KEY, 0, 0, fw, fh, int(px * k), int(py * k), int(pw * k), int(ph * k))
                if self.look() == 1:
                    _lcd.dither()
            except (OSError, ValueError) as e:
                print("pcpen: frame draw", e)
        for s in self.strokes:
            if not s.hidden:
                self.ink(self.ink_of(s), 2, s.color)
        self.flush()

    def flush(self):
        if SIM:
            _lcd.clear_dirty()
        else:
            _lcd.flush()

    def draw_bar(self):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, self.W, BAR, WHITE)
        lcd.fillRect(0, BAR - 2, self.W, 2, BLACK)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextSize(1)
        items = [("終了", "quit", False), (COLORS[self.color], "color", False),
                 (WIDTHS[self.width_i][0], "width", False), (TOOLS[self.tool], "tool", self.tool > 0),
                 ("消", "eraser", self.eraser), ("戻す", "undo", False), ("全消", "clear", False)]
        if self.clip:
            items += [("コピー", "copy", True), ("画面", "screen", False)]
        else:
            items += [("出す" if not self.shown else "隠す", "show", not self.shown),
                      (("映す", "白黒", "カラー")[self.mirror], "mirror", self.mirror > 0)]
        items += [("保存", "save", False), ("向き", "rot", False)]
        gap = 6
        # 幅は字の長さに合わせ、余りを同じだけ足す（縦に持つと狭いので）
        tws = [max(32, lcd.textWidth(t) + 4) for t, _k, _on in items]
        extra = max(0, min(40, (self.W - gap * (len(items) + 1) - sum(tws)) // len(items)))
        by, bh = 8, BAR - 18
        self.buttons = []
        x = gap
        for (label, key, on), tw in zip(items, tws):
            bw = tw + extra
            fg, bg = (WHITE, BLACK) if on else (BLACK, WHITE)
            lcd.fillRect(x, by, bw, bh, BLACK)
            if not on:
                lcd.fillRect(x + 2, by + 2, bw - 4, bh - 4, WHITE)
            lcd.setTextColor(fg)  # 字の背景は塗らない（Noto は字の箱が高く、枠の線を消してしまう）
            lcd.drawCenterString(label, x + bw // 2, by + (bh - 24) // 2)
            self.buttons.append((x, by, bw, bh, key))
            x += bw + gap
        lcd.setTextColor(BLACK, WHITE)

    def status_text(self):
        L = self.link
        if self.clip_new:
            return "新しい切り抜きあり。押すと開く（書きかけは消えます）"
        if self.clip and L.connected():
            return "切り抜き（%d×%d）　書いたら［コピー］" % self.clip[1:]
        if L.peer == BLE:
            if not L.ble:
                return "Bluetooth: 準備できませんでした。もう一度試しています…　押すと選び直す"
            if not L.ble_sub:
                return "Bluetooth: ブラウザを待っています（%s）　押すと選び直す" % L.ble_name()
            return "Bluetooth: ブラウザとつながっています（%s）　押すと選び直す" % L.ble_name()
        if L.peer == RELAY:
            if not L.connected():
                return "ブラウザ（コード %s）: 中継につないでいます…　押すと選び直す" % self.room
            return "ブラウザ（コード %s）: タブ %d 個　押すと選び直す" % (self.room, L.pcs_n)
        if L.connected():
            return "PC: %s（%d×%d）　押すと PC を選び直す" % (L.peer, L.screen[0], L.screen[1])
        if L.peer:
            return "PC: %s を探しています…　押すと PC を選び直す" % L.peer
        return "PC を探しています…"

    def draw_status(self):
        lcd = M5.Lcd
        lcd.fillRect(0, BAR, self.W, STATUS - 4, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK)
        lcd.drawString(self.status_text(), MARGIN, BAR + (STATUS - 24) // 2 + 2)
        self.status_shown = self.status_text()

    def status_now(self):
        if self.status_shown == self.status_text():
            return
        M5.Lcd.startWrite()
        self.draw_status()
        M5.Lcd.endWrite()

    def draw_pick(self):
        """枠の中に、見つかった PC の一覧を出す。"""
        lcd = M5.Lcd
        px, py, pw, ph = self.pad
        lcd.fillRect(px, py, pw, ph, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK, WHITE)
        y = py + 16
        lcd.drawString("書き込む PC を選んでください", px + 16, y)
        y += 40
        self.pick_btns = []
        names = sorted(self.link.pcs)
        for n in names[:6]:
            ip, _port, w, h, _t = self.link.pcs[n]
            lcd.fillRect(px + 16, y, pw - 32, 56, BLACK)
            lcd.fillRect(px + 18, y + 2, pw - 36, 52, WHITE)
            lcd.drawString("%s（%s、%d×%d）" % (n, ip, w, h), px + 32, y + 16)
            self.pick_btns.append((px + 16, y, pw - 32, 56, n))
            y += 66
        if not names:
            for t in ("同じ Wi-Fi の PC を探しています…",
                      "PC で M5PcPen.exe（Mac は M5PcPen.swift）を起動してください。",
                      "（このリポジトリの Pages の「PC に書く」から取れます）"):
                lcd.drawString(t, px + 16, y)
                y += 36
        # ブラウザのタブ（ブックマークレット）。ネットの中継でつなぐ
        y += 10
        lcd.fillRect(px + 16, y, pw - 32, 56, BLACK)
        lcd.fillRect(px + 18, y + 2, pw - 36, 52, WHITE)
        lcd.drawString("ブラウザのタブに書く（コード %s）" % self.room, px + 32, y + 16)
        self.pick_btns.append((px + 16, y, pw - 32, 56, RELAY))
        if self.link.ble_available():
            # Wi-Fi の無い所: Bluetooth で Chrome のタブ（ブックマークレットの［BT］）とつなぐ
            y += 66
            lcd.fillRect(px + 16, y, pw - 32, 56, BLACK)
            lcd.fillRect(px + 18, y + 2, pw - 36, 52, WHITE)
            lcd.drawString("Bluetooth でブラウザのタブに書く（Chrome）", px + 32, y + 16)
            self.pick_btns.append((px + 16, y, pw - 32, 56, BLE))
        if self.strokes:
            lcd.drawString("（書いた線は残っています。PC を選ぶと続きから送ります）", px + 16, py + ph - 40)

    def show_pick(self, on):
        self.picking = on
        self.draw_all(True)

    # --- 線

    def new_stroke(self, eraser):
        s = Stroke(self.next_id, self.color, self.width_i, eraser)
        self.next_id += 1
        self.clip_saved = False
        if not eraser:
            self.strokes.append(s)
            self.by_id[s.id] = s
            self.link.send("B %d %d %d" % (s.id, s.color, s.width))
        self.hits = []
        return s

    def add_point(self, s, u, v, p):
        """u, v, p は 0〜10000。"""
        u = min(10000, max(0, u))
        v = min(10000, max(0, v))
        pts = s.pts
        n = len(pts)
        if s.eraser:
            if n:  # 前の点から離れていれば、間も消す（指やペンを速く動かしたとき）
                px, py, pw, ph = self.pad
                lu, lv = pts[n - 3], pts[n - 2]
                d = ((u - lu) * pw / 10000) ** 2 + ((v - lv) * ph / 10000) ** 2
                steps = int(d ** 0.5 / (ERASER_R / 2))
                for i in range(1, steps):
                    self.erase_at(lu + (u - lu) * i // steps, lv + (v - lv) * i // steps)
            self.erase_at(u, v)
            pts.extend((u, v, p))
            return
        if n:
            px, py, pw, ph = self.pad
            du, dv = (u - pts[n - 3]) * pw, (v - pts[n - 2]) * ph
            if du * du + dv * dv < 2500 * 10000:  # 論理座標で 0.5 くらいしか動いていなければ足さない
                return
        pts.extend((u, v, p))
        self.link.send("P %d %d %d" % (u, v, p))
        self.ink(self.ink_of(s, n - 3 if n else 0), 4, s.color)

    def end_stroke(self, s):
        self.last_ink = time.ticks_ms()
        if s.eraser:
            if self.hits:
                ids = [h.id for h in self.hits]
                self.link.send("X " + " ".join(str(i) for i in ids))
                self.undo.append(("hide", self.hits))
                self.repaint_pad()
            self.hits = []
            return
        self.link.send("E")
        if self.tool:
            s = self.to_shape(s)
        self.undo.append(("add", [s]))

    def to_shape(self, s):
        """なぞった線 s を、始めと終わりの点からの矢印・四角に置き換える。"""
        px, py, pw, ph = self.pad
        p = s.pts
        x0, y0, x1, y1 = p[0] * pw / 10000, p[1] * ph / 10000, p[-3] * pw / 10000, p[-2] * ph / 10000
        dx, dy = x1 - x0, y1 - y0
        d = (dx * dx + dy * dy) ** 0.5
        if d < 8:
            return s  # 点を打っただけ
        if self.tool == 1:
            k = min(d * 0.5, 16 + 5 * self.width_i) / d  # 矢の羽の長さ
            ux, uy = dx * k, dy * k
            b1 = (x1 - 0.87 * ux + 0.5 * uy, y1 - 0.87 * uy - 0.5 * ux)
            b2 = (x1 - 0.87 * ux - 0.5 * uy, y1 - 0.87 * uy + 0.5 * ux)
            pts = ((x0, y0), (x1, y1), b1, (x1, y1), b2)
        else:
            pts = ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
        self.link.send("X %d" % s.id)  # なぞった線は捨てる
        self.strokes.remove(s)
        del self.by_id[s.id]
        n = self.new_stroke(False)
        for x, y in pts:
            n.pts.extend((min(10000, max(0, int(x * 10000 / pw))), min(10000, max(0, int(y * 10000 / ph))), 10000))
        self.link.send("P " + " ".join(str(v) for v in n.pts))
        self.link.send("E")
        self.repaint_pad()
        return n

    def erase_at(self, u, v):
        px, py, pw, ph = self.pad
        rr = ERASER_R * ERASER_R
        for s in self.strokes:
            if s.hidden:
                continue
            pts = s.pts
            for k in range(0, len(pts), 3):
                # 点と、前の点からの線分までの近さ（論理座標）。点がまばらでも、間を通れば消える
                ax, ay = (pts[k] - u) * pw / 10000, (pts[k + 1] - v) * ph / 10000
                if k:
                    bx, by = (pts[k - 3] - u) * pw / 10000, (pts[k - 2] - v) * ph / 10000
                    ex, ey = bx - ax, by - ay
                    ll = ex * ex + ey * ey
                    t = 0 if ll == 0 else max(0.0, min(1.0, -(ax * ex + ay * ey) / ll))
                    ax, ay = ax + ex * t, ay + ey * t
                if ax * ax + ay * ay <= rr:
                    s.hidden = True
                    self.hits.append(s)
                    big = self.ink_of(s)
                    for j in range(2, len(big), 3):
                        big[j] += 8
                    _lcd.ink(big, WHITE, 4)
                    break

    def set_hidden(self, ss, hidden):
        self.clip_saved = False
        for s in ss:
            s.hidden = hidden
        if ss:
            self.link.send(("X " if hidden else "R ") + " ".join(str(s.id) for s in ss))

    def do_undo(self):
        if not self.undo:
            return
        kind, ss = self.undo.pop()
        self.set_hidden(ss, kind == "add")
        self.repaint_pad()

    def clear(self):
        vis = [s for s in self.strokes if not s.hidden]
        if not vis:
            return
        self.set_hidden(vis, True)
        self.undo.append(("hide", vis))
        self.repaint_pad()

    def replay(self):
        """つないだ（つなぎ直した）ときに、線を全部送り直す。"""
        L = self.link
        self.send_target()
        L.send("Z")
        L.send("V %d" % (1 if self.shown else 0))
        for s in self.strokes:
            L.send("B %d %d %d" % (s.id, s.color, s.width))
            pts = s.pts
            for i in range(0, len(pts), 60):
                L.send("P " + " ".join(str(v) for v in pts[i:i + 60]))
            L.send("E")
            if not L.flush():
                return
        hid = [str(s.id) for s in self.strokes if s.hidden]
        if hid:
            L.send("X " + " ".join(hid))
        L.flush()

    # --- 切り抜き（PC のクリップボードの絵）

    def send_target(self):
        """これから送る線の相手を PC に知らせる。太さの倍率は、Kindle で見た太さの割合のまま PC の絵に載るように決める。"""
        if not self.clip:
            self.link.send("D 0 1000")
            return
        dots = self.pad[2] * self.SW / self.W0  # 枠の幅（Kindle のドット数）
        thin = 2 * WIDTHS[0][1] / 10 * self.dpmm * self.clip[1] / dots  # 「細」が切り抜きの何ドットにあたるか
        self.link.send("D %d %d" % (self.clip[0], max(1, int(thin / PC_THIN * 1000))))

    def unsaved(self):
        return self.clip and not self.clip_saved and any(not s.hidden for s in self.strokes)

    def got_clip(self, c):
        if self.clip and c[0] == self.clip[0]:
            return
        if self.unsaved() or self.cur:
            self.clip_new = c  # 書きかけを勝手に消さない。上の帯を押したら開く
            self.status_now()
        else:
            self.open_clip(c)

    def open_clip(self, c):
        """切り抜き c に書き始める。None なら PC の画面に戻る。"""
        self.send_hover(0, 0, 0)
        if not self.clip and c:
            self.screen_work = (self.strokes, self.by_id, self.undo, self.color, self.width_i)
            # 切り抜きの色と太さは別に覚える（初めは赤の中）
            self.color = int(self.conf.get("clip_color", 1)) % len(COLORS)
            self.width_i = int(self.conf.get("clip_width", 1)) % len(WIDTHS)
        self.clip, self.clip_new, self.clip_saved = c, None, True
        self.picking = False
        self.frame = self.pending = None
        if c:
            self.strokes, self.by_id, self.undo = [], {}, []
        else:
            self.strokes, self.by_id, self.undo, self.color, self.width_i = self.screen_work
            self.screen_work = None
            self.tool = 0
        self.eraser = False
        self.req_t = time.ticks_ms() - BLE_POLL_MS
        self.layout()
        self.replay()

    def copy_clip(self):
        if not self.link.connected():
            self.toast("PC とつながっていないので、コピーできません")
            return
        self.link.send("U %d" % self.clip[0])

    # --- ペンの位置の印（PC に出す）

    def send_hover(self, u, v, mode):
        if self.clip:
            return  # 切り抜きは PC の画面に出ていない
        h = (u, v, mode) if mode else None
        if h == self.hover:
            return
        now = time.ticks_ms()
        if mode and self.hover and time.ticks_diff(now, self.hover_t) < 25:
            return  # 送りすぎない（40 回/秒まで）
        self.hover, self.hover_t = h, now
        if mode:
            self.link.send("O %d %d %d %d" % (min(10000, max(0, u)), min(10000, max(0, v)), mode, self.color))
        else:
            self.link.send("O 0 0 0")

    # --- ボタン

    def hit(self, x, y):
        for bx, by, bw, bh, key in self.buttons:
            if bx - 4 <= x < bx + bw + 4 and by - 6 <= y < by + bh + 6:
                return key
        if BAR <= y < BAR + STATUS:
            return "pick"
        return None

    def tap(self, x, y):
        """指かペンで (x, y)（論理座標）を押した。"""
        if self.picking:
            for bx, by, bw, bh, name in self.pick_btns:
                if bx <= x < bx + bw and by <= y < by + bh:
                    self.choose(name)
                    return
            key = self.hit(x, y)
            if key == "quit":
                raise SystemExit(0)
            if key == "pick" and self.clip_new:
                self.press(key)
            elif key == "pick" and self.link.peer:
                self.show_pick(False)
            return
        key = self.hit(x, y)
        if key:
            self.press(key)

    def press(self, key):
        if key == "quit":
            raise SystemExit(0)
        if key == "color":
            self.color = (self.color + 1) % len(COLORS)
            self.conf["clip_color" if self.clip else "color"] = self.color
            self.eraser = False
        elif key == "width":
            self.width_i = (self.width_i + 1) % len(WIDTHS)
            self.conf["clip_width" if self.clip else "width"] = self.width_i
            self.eraser = False
        elif key == "tool":
            # 消しゴムのときに押したら、まず今の道具に戻す
            if not self.eraser:
                self.tool = (self.tool + 1) % len(TOOLS)
            self.eraser = False
        elif key == "copy":
            self.copy_clip()
            return
        elif key == "screen":
            if self.unsaved() and not self.ask("コピーしていない書き込みがあります。", "消して画面に戻る"):
                return
            self.open_clip(None)
            return
        elif key == "eraser":
            self.eraser = not self.eraser
        elif key == "undo":
            self.do_undo()
            return
        elif key == "clear":
            self.clear()
            return
        elif key == "show":
            self.shown = not self.shown
            self.link.send("V %d" % (1 if self.shown else 0))
        elif key == "mirror":
            # 映さない → 白黒 →（カラーの画面なら）カラー → 映さない
            self.mirror = (self.mirror + 1) % (3 if self.color_screen else 2)
            self.conf["mirror"] = self.mirror
            self.frame = None
            save_conf(self.conf)
            self.force = True
            self.req_t = time.ticks_ms() - BLE_POLL_MS
            self.draw_bar_now()
            self.repaint_pad()
            return
        elif key == "save":
            self.save_menu()
            return
        elif key == "rot":
            self.rot = {0: 1, 1: 3, 3: 0}.get(self.rot, 0)
            self.conf["rot"] = self.rot
            save_conf(self.conf)
            self.layout()
            return
        elif key == "pick":
            if self.clip_new:
                self.open_clip(self.clip_new)
            elif not (self.clip and self.link.connected()):
                self.show_pick(True)
            return
        save_conf(self.conf)
        self.draw_bar_now()

    def draw_bar_now(self):
        M5.Lcd.startWrite()
        self.draw_bar()
        M5.Lcd.endWrite()

    # --- 保存（PC のダウンロードフォルダに PNG で）

    def save_menu(self):
        if not self.link.connected():
            self.toast("PC とつながっていないので、保存できません")
            return
        choice = self.menu("PC のダウンロードフォルダに保存", (
            ("lines", "線だけ（背景は透明）"), ("both", "線と切り抜き" if self.clip else "線と PC の画面"), ("cancel", "やめる")))
        if choice != "cancel":
            self.link.send("W %d" % (1 if choice == "both" else 0))
            self.link.flush()

    def ask(self, text, yes):
        return self.menu(text, (("yes", yes), ("cancel", "やめる"))) == "yes"

    def menu(self, title, items):
        """真ん中に箱を出して 1 つ選ばせる。箱の外なら "cancel"。"""
        lcd = M5.Lcd
        bw, bh = min(560, self.W - 80), 70
        x = (self.W - bw) // 2
        y0 = BAR + STATUS + (self.H - BAR - STATUS - (bh + 16) * len(items) - 50) // 2
        lcd.startWrite()
        lcd.fillRect(x - 20, y0 - 20, bw + 40, (bh + 16) * len(items) + 70, BLACK)
        lcd.fillRect(x - 17, y0 - 17, bw + 34, (bh + 16) * len(items) + 64, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK)
        lcd.drawString(title, x, y0)
        boxes = []
        y = y0 + 50
        for key, label in items:
            lcd.fillRect(x, y, bw, bh, BLACK)
            lcd.fillRect(x + 2, y + 2, bw - 4, bh - 4, WHITE)
            lcd.drawCenterString(label, x + bw // 2, y + (bh - 24) // 2)
            boxes.append((x, y, bw, bh, key))
            y += bh + 16
        lcd.endWrite()
        tx, ty = self.wait_tap()
        choice = "cancel"
        for bx, by, w, h, key in boxes:
            if bx <= tx < bx + w and by <= ty < by + h:
                choice = key
        self.draw_all()
        return choice

    def wait_tap(self):
        """指かペンで触って離すのを待ち、触った所（論理座標）を返す。"""
        while True:
            pen = self.pen
            if pen:
                r = pen.read(20)
                while r is not None:
                    if r and pen.touch:
                        sp = _lcd.view_xy(*pen.fb())
                        while pen.touch:
                            pen.read(50)
                        if sp is not None:
                            lx, ly = self.s2l(*sp)
                            return int(lx), int(ly)
                    r = pen.read(0)
            M5.update()
            if M5.Touch.getCount() > 0:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                while M5.Touch.getCount() > 0:
                    M5.update()
                    time.sleep_ms(20)
                return x, y
            if not pen:
                time.sleep_ms(20)

    def toast(self, text):
        """画面の下の方に、短い知らせを出す（3 秒で消す）。"""
        lcd = M5.Lcd
        lcd.startWrite()
        lcd.setFont(lcd.FONTS.EFontJA24)
        tw = min(self.W - 20, lcd.textWidth(text) + 40)
        x, y = (self.W - tw) // 2, self.H - 90
        self.toast_t = time.ticks_ms()
        lcd.fillRect(x, y, tw, 50, BLACK)
        lcd.setTextColor(WHITE)
        lcd.drawCenterString(text, self.W // 2, y + 13)
        lcd.setTextColor(BLACK)
        lcd.endWrite()

    def choose(self, name):
        if self.clip and name != self.link.peer:
            self.open_clip(None)  # 切り抜きは、もとの PC にしか無い
        self.conf["pc"] = name
        save_conf(self.conf)
        self.picking = False
        self.try_connect(name)

    def try_connect(self, name):
        L = self.link
        old = L.screen
        self.force = True
        if name == BLE:
            if not L.ble_dev:
                self.toast("Bluetooth を準備しています…")
            ok = L.connect_ble(self.name)
        elif name == RELAY:
            ok = L.connect_relay(self.room, self.name)
        else:
            ok = L.connect(name, self.name)
        if ok:
            if L.screen != old and not self.clip:
                self.layout()
            else:
                self.draw_all(True)
            self.replay()
        else:
            self.status_now()

    # --- 回す

    def poll_net(self):
        L = self.link
        if L.listen():
            if self.picking:
                self.draw_all()
        if not L.connected():
            want = L.peer or self.conf.get("pc")
            if want in (RELAY, BLE) and time.time() - L.last_try > (20 if want == BLE else 5):
                self.try_connect(want)
                if self.picking and L.connected():
                    self.show_pick(False)
            elif want and want in L.pcs and time.time() - L.last_try > 2:
                self.try_connect(want)
                if self.picking and L.connected():
                    self.show_pick(False)
            elif not want and not self.picking:
                self.show_pick(True)
            self.status_now()
            return
        lines = L.recv()
        if lines is None:  # 切れた。名乗りが聞こえたらつなぎ直す
            self.status_now()
            return
        for line in lines:
            if isinstance(line, tuple):  # 切り抜きの絵。切り替えた後に届いた古いものは捨てる
                if self.clip and self.clip[0] == line[0]:
                    self.got_frame(line[1])
                continue
            if isinstance(line, bytes):
                if not self.clip:
                    self.got_frame(line)
                continue
            f = line.split(" ", 3)
            if f[0] == "S" and len(f) >= 3:
                scr = (int(f[1]), int(f[2]))
                if scr != L.screen:
                    L.screen = scr
                    if not self.clip:
                        self.layout()
            elif f[0] == "Q" and len(f) >= 4:  # PC で切り抜きがコピーされた
                self.got_clip((int(f[1]), max(1, int(f[2])), max(1, int(f[3]))))
            elif f[0] == "L" and len(f) >= 3:
                if f[2] == "1":
                    if self.clip and self.clip[0] == int(f[1]):
                        self.clip_saved = True
                    self.toast("PC のクリップボードに入れました")
                else:
                    self.toast("コピーできませんでした（元の切り抜きが PC にありません）")
            elif f[0] == "C":
                self.clear()
            elif f[0] == "J" and len(f) > 1:  # 中継・Bluetooth: 今つながっているブラウザの数。増えたら線を全部送り直す
                n = int(f[1])
                if n > L.pcs_n:
                    self.replay()
                    self.force = True  # 新しいブラウザには画面の絵をすぐ頼む
                    self.req_t = time.ticks_ms() - BLE_POLL_MS
                L.pcs_n = n
                self.status_now()
            elif f[0] == "K":  # 保存できた: K <ファイル名>
                self.toast("PC に保存しました: " + " ".join(f[1:]))

    def ask_frame(self):
        """PC の画面が変わっていたら送ってもらう（書いている間とその直後は聞かない）。"""
        if not (self.look() and self.link.connected()) or self.picking or self.cur:
            return
        now = time.ticks_ms()
        if self.clip:  # 切り抜きは変わらないので、枠の大きさが決まるたびに 1 回だけもらう
            if self.pending is not None:
                self.got_frame(self.pending)
            elif self.force:
                self.force = False
                k = self.SW / self.W0
                self.link.send("T %d %d %d %d" % (self.clip[0], int(self.pad[2] * k), int(self.pad[3] * k), 1 if self.look() == 2 else 0))
            return
        poll = BLE_POLL_MS if self.link.ble else POLL_MS
        if time.ticks_diff(now, self.last_ink) < QUIET_MS or time.ticks_diff(now, self.req_t) < poll:
            return
        if self.pending is not None:
            self.got_frame(self.pending)
            return
        self.req_t = now
        _px, _py, pw, ph = self.pad
        k = self.SW / self.W0
        if self.link.ble:
            k *= 0.5  # Bluetooth は遅いので、半分の大きさでもらって引き伸ばす
        self.link.send("G %d %d %d %d" % (int(pw * k), int(ph * k), 1 if self.force else 0, 1 if self.mirror == 2 else 0))
        self.force = False

    def got_frame(self, data):
        if self.cur or (self.pen and self.pen.touch):
            self.pending = data
            return
        self.pending = None
        if not self.look():
            return
        try:
            w, h, _ow, _oh = _lcd.jpg_load(FRAME_KEY, data, 0, 0)
        except (OSError, MemoryError) as e:
            print("pcpen: frame", e)
            return
        self.frame = (w, h)
        if not self.picking:
            self.repaint_pad()

    def check_tilt(self):
        t = self._tilt()
        if t != self.tilt:
            self.tilt = t
            if t != self.rot:
                self.rot = t
                self.layout()

    def pen_step(self):
        pen = self.pen
        sp = _lcd.view_xy(*pen.fb())
        if sp is None:
            return
        lx, ly = self.s2l(*sp)
        u, v = self.uv(lx, ly)
        u, v = int(u * 10000), int(v * 10000)
        if pen.touch:
            if self.cur is None:
                inside = -200 <= u <= 10200 and -200 <= v <= 10200
                if ly < BAR + STATUS or self.picking or not inside:
                    self.cur = False
                    self.send_hover(0, 0, 0)
                    while pen.touch:
                        pen.read(50)
                    self.cur = None
                    self.tap(int(lx), int(ly))
                    return
                er = self.eraser or pen.rubber or pen.side
                self.cur = self.new_stroke(er)
                self.send_hover(u, v, 2 if er else 0)
            self.add_point(self.cur, u, v, int(pen.pressure() * 10000))
            if self.cur.eraser:
                self.send_hover(u, v, 2)
            return
        if self.cur:
            self.end_stroke(self.cur)
        self.cur = None
        if pen.near and not self.picking and -500 <= u <= 10500 and -500 <= v <= 10500:
            self.send_hover(u, v, 2 if (self.eraser or pen.rubber or pen.side) else 1)
        else:
            self.send_hover(0, 0, 0)

    def finger(self, x, y):
        """ペンの無い Kindle: 指で書く。"""
        u, v = self.uv(x, y)
        if not (0 <= u <= 1 and 0 <= v <= 1) or self.picking:
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(20)
            self.tap(x, y)
            return
        s = self.new_stroke(self.eraser)
        while M5.Touch.getCount() > 0:
            u, v = self.uv(M5.Touch.getX(), M5.Touch.getY())
            self.add_point(s, int(u * 10000), int(v * 10000), 6000)
            self.flush()
            self.link.flush()
            M5.update()
        self.end_stroke(s)

    def run(self):
        if self.pen and not self.pen.aff:
            from launcher import gfx

            gfx.modal("ペンの向き合わせがまだです。先に「手書きノート」を開いて、向き合わせをしてください。"
                      "（このままでも書けますが、位置がずれることがあります）")
            time.sleep(3)
            self.draw_all(True)
        pen = self.pen
        last_net = 0
        while True:
            if pen:
                got = False
                r = pen.read(10 if self.cur is None else 20)
                while r is not None:
                    if r:
                        self.pen_step()
                        got = True
                    r = pen.read(0)
                if got:
                    self.flush()
                    self.link.flush()
                if self.cur:
                    continue  # 書いている間は、ほかのことをしない
            now = time.ticks_ms()
            if time.ticks_diff(now, last_net) > 100:
                last_net = now
                self.poll_net()
                self.ask_frame()
                if self.toast_t is not None and time.ticks_diff(now, self.toast_t) > 3000:
                    self.draw_all()
                self.link.flush()
                if pen:
                    self.check_tilt()
            M5.update()
            if M5.Touch.getCount() > 0 and not (pen and pen.near):
                x, y = M5.Touch.getX(), M5.Touch.getY()
                if pen:
                    while M5.Touch.getCount() > 0:
                        M5.update()
                        time.sleep_ms(20)
                    self.tap(x, y)
                else:
                    self.finger(x, y)
            if not pen:
                time.sleep_ms(10)


def main():
    app = App()
    try:
        app.run()
    finally:
        try:
            app.link.send("O 0 0 0")
            app.link.flush()
        except Exception:  # noqa: BLE001
            pass
        app.link.close()
        if app.pen:
            app.pen.close()
        M5.Lcd.setRotation(0)


main()
