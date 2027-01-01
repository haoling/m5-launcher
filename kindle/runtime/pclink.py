# PC の常駐アプリ（M5PcPen。windows/pcpen・mac/pcpen）とのやりとり。「PC リモコン」（apps/pcpen）と手書きノート（apps/inknote）が使う。
#
# - PC は 1 秒ごとに UDP 47330 番へ名乗りを流している。それを聞いて、TCP 47331 番でつなぐ。どれも待たずに進める
#   （Finder と Link の poll を 0.1 秒に 1 回くらい呼ぶ）
# - つなぐと H（名前）と A（この Kindle の鍵と役）を送る。PC は、初めての鍵なら使う人に聞いてから A 1 を返す。
#   それまでは何も頼めない（画面を見る・マウスを動かすことができるので、同じ Wi-Fi の誰でも、にはしない）
# - 役: screen = PC の画面に書く・操作する（PC は 1 台の Kindle だけを相手にし、後から来た方に替わる）、
#   note = 切り抜きを受け取って、書き込んだ絵を戻す（何台でもよい）
# - Bluetooth でつなぐ方は pcble.py（手書きノートだけ。行の決まりは同じ）
# - 行の決まりは windows/pcpen/README.md
import json
import os
import select
import socket
import time

CONF = "/sd/config/pclink.json"  # {"key": この Kindle の鍵, "pc": 最後に選んだ PC, "pcs": [許可された PC の名前]}
BEACON_PORT = 47330
FIREWALL = "iptables %s INPUT -p udp --dport 47330 -j ACCEPT 2>/dev/null"
SIM = os.getenv("M5K_SIM") == "1"


def load_conf():
    try:
        with open(CONF, "rb") as f:
            d = json.loads(f.read())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_conf(c):
    data = json.dumps(c)  # json.dump は 1 文字ずつ書くので、/mnt/us では遅い
    try:
        with open(CONF + ".new", "w") as f:
            f.write(data)
        os.rename(os.sd_map(CONF + ".new"), os.sd_map(CONF))
    except OSError as e:
        print("pclink: conf", e)


def my_name(has_pen):
    try:
        with open("/sd/config/inbox.json", "rb") as f:
            n = json.loads(f.read()).get("name")
        if n and n != "Kindle":
            return n
    except (OSError, ValueError, AttributeError):
        pass
    return "Kindle Scribe" if has_pen else "Kindle"


def _ip_of(addr):
    """recvfrom の相手（MicroPython の unix 版は sockaddr のバイト列、ほかはタプル）から IP の文字列。"""
    if isinstance(addr, tuple):
        return addr[0]
    try:
        return "%d.%d.%d.%d" % tuple(addr[4:8])
    except (TypeError, ValueError, IndexError):
        return None


class Finder:
    """PC の名乗りを聞く。pcs: 名前 -> (ip, port, w, h, 聞こえた時刻)"""

    def __init__(self):
        self.pcs = {}
        self.changed = False  # 一覧が変わった（見た側が False に戻す）
        self.udp = None
        if not SIM:
            os.system(FIREWALL % "-I")
        try:
            u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            u.bind(socket.getaddrinfo("0.0.0.0", BEACON_PORT)[0][-1])
            u.settimeout(0)
            self.udp = u
        except OSError as e:
            print("pclink: udp", e)

    def close(self):
        if self.udp:
            self.udp.close()
            self.udp = None
        if not SIM:
            os.system(FIREWALL % "-D")

    def poll(self):
        while self.udp:
            try:
                data, addr = self.udp.recvfrom(512)
            except OSError:
                break
            try:
                f = data.decode().split(" ", 5)
                if len(f) < 6 or f[0] != "M5PCPEN":
                    continue
                ip, name = _ip_of(addr), f[5].strip()
                pc = (ip, int(f[2]), int(f[3]), int(f[4]), time.time())
            except (UnicodeError, ValueError):
                continue
            if not ip:
                continue
            old = self.pcs.get(name)
            self.pcs[name] = pc
            if old is None or old[0] != ip:
                self.changed = True
        now = time.time()
        for k in [k for k, v in self.pcs.items() if now - v[4] > 6]:
            del self.pcs[k]
            self.changed = True


class Link:
    """PC 1 台とのつなぎ。only に名前を渡すと、その PC だけを相手にする（手書きノートは、許可された PC 全部と同時につなぐ）"""

    def __init__(self, role, name, finder, conf, only=None):
        self.role, self.name = role, name
        self.finder, self.conf, self.only = finder, conf, only
        if not conf.get("key"):
            conf["key"] = "".join(["%02x" % b for b in os.urandom(12)])
            save_conf(conf)
        self.peer = None  # つないでいる（つなごうとしている）PC の名前
        self.screen = (1920, 1080)
        self.state = "off"  # off・dial（つなぎかけ）・ask（PC で許可を待っている）・on・no（断られた）・taken（ほかの Kindle に替わった）・
        # old（PC のアプリが古い）
        self.sock = None
        self.t0 = self.last_try = self.last_sent = 0
        self.was_lost = False  # 送っている途中で切れた（次の poll で "down" を返す）
        self.out = []
        self._clear()

    def _clear(self):
        self.buf = bytearray()
        self.need = self.need_id = 0  # 「I <バイト数> [番号]」の後の JPEG を待っている

    def on(self):
        return self.state == "on"

    # --- 見つける・つなぐ

    def choose(self, name):
        """使う人が PC を選んだ。"""
        self.conf["pc"] = name
        save_conf(self.conf)
        self._dial(name)

    def _want(self):
        """自動でつなぐ相手: 最後に選んだ PC。いなければ、前に許可された PC（家と会社など）"""
        if self.only:
            return self.only if self.only in self.finder.pcs else None
        pc = self.conf.get("pc")
        if pc in self.finder.pcs:
            return pc
        for n in self.conf.get("pcs") or ():
            if n in self.finder.pcs:
                return n
        return None

    def _dial(self, name):
        self.drop()
        pc = self.finder.pcs.get(name)
        self.peer = name
        self.last_try = time.time()
        if not pc:
            return
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0)
        except OSError as e:
            print("pclink: socket", e)
            return
        try:
            s.connect(socket.getaddrinfo(pc[0], pc[1])[0][-1])
        except OSError as e:
            if not e.args or e.args[0] not in (11, 115):  # EINPROGRESS: つながるのは後で分かる
                print("pclink: connect", name, e)
                s.close()
                return
        self.sock = s
        self.screen = pc[2:4]
        self.state = "dial"
        self.t0 = time.time()

    def drop(self):
        if self.sock:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None
        self.state = "off"
        self.out = []
        self._clear()

    def poll(self):
        """届いたものの並び。"up"（使えるようになった）・"down"（切れた）、行は字の並び（list）、絵は (番号, bytes)（画面の絵は番号 0）"""
        if self.was_lost:
            self.was_lost = False
            return ["down"]
        if self.state == "off":
            want = self._want()
            if want and time.time() - self.last_try > 2:
                self._dial(want)
            return []
        if self.state in ("no", "taken", "old"):
            return []  # もう一度選ぶまで、つながない
        if self.state == "dial":
            p = select.poll()
            p.register(self.sock, select.POLLOUT)
            ev = p.poll(0)
            if ev:
                self.state = "ask"
                self.send("H " + self.name)
                self.send("A %s %s" % (self.conf["key"], self.role))
                self.flush()
            elif time.time() - self.t0 > 4:
                self.drop()
            return []
        return self._recv()

    # --- 送る・受け取る

    def send(self, line):
        self.out.append(line)

    def flush(self):
        """溜めた行をまとめて送る。切れていれば False。"""
        if not self.sock or self.state == "dial":
            self.out = []
            return self.state == "dial"
        if not self.out:
            if time.time() - self.last_sent < 3:
                return True
            self.out.append("N")
        data = ("\n".join(self.out) + "\n").encode()
        self.out = []
        t0 = time.ticks_ms()
        try:
            while data:
                try:
                    data = data[self.sock.send(data):]
                except OSError as e:  # 送る所がいっぱいなら少し待つ
                    if e.args and e.args[0] == 11 and time.ticks_diff(time.ticks_ms(), t0) < 2000:
                        time.sleep_ms(5)
                        continue
                    raise
        except OSError as e:
            print("pclink: send", e)
            self.lost()
            return False
        self.last_sent = time.time()
        return True

    def lost(self):
        """切れた。poll が "down" を返せるように、印だけ残す"""
        self.drop()
        self.was_lost = True

    def _recv(self):
        out = []
        for _ in range(64):
            try:
                d = self.sock.recv(65536)
            except OSError as e:
                if e.args and e.args[0] == 11:
                    break
                d = b""
            if not d:
                print("pclink: closed by pc")
                taken = self._lines(out)
                self.drop()
                if taken:
                    self.state = taken
                out.append("down")
                return out
            self.buf.extend(d)
        st = self._lines(out)
        if st:
            self.drop()
            self.state = st
            out.append("down")
        return out

    def allowed(self, f):
        """PC が使ってよいと言った（f は A の行）"""
        self.state = "on"
        pcs = self.conf.setdefault("pcs", [])
        if self.peer not in pcs:
            pcs.append(self.peer)
            save_conf(self.conf)

    def _lines(self, out):
        """self.buf から行と絵を切り出して out に足す。断られた・替わったなら、その状態の名前を返す"""
        at = 0
        try:
            while True:
                if self.need:
                    if len(self.buf) - at < self.need:
                        return None
                    out.append((self.need_id, bytes(self.buf[at:at + self.need])))
                    at += self.need
                    self.need = 0
                    continue
                i = self.buf.find(b"\n", at)
                if i < 0:
                    return None
                line = bytes(self.buf[at:i])
                at = i + 1
                try:
                    f = line.decode().strip().split(" ")
                except UnicodeError:
                    continue
                if f[0] == "I":
                    self.need = int(f[1])
                    self.need_id = int(f[2]) if len(f) > 2 else 0
                elif f[0] == "A" and len(f) > 1:
                    if f[1] != "1":
                        return "taken" if f[1] == "2" else "no"
                    self.allowed(f)
                    out.append("up")
                elif f[0] == "S" and len(f) >= 3 and self.state == "ask":
                    return "old"  # 許可を聞かない、前の版の M5PcPen
                elif f[0] == "S" and len(f) >= 3:
                    self.screen = (int(f[1]), int(f[2]))
                    out.append(f)
                elif f[0]:
                    out.append(f)
        finally:
            if at:
                self.buf = bytearray(self.buf[at:])
