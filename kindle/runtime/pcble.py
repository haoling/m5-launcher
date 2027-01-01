# PC の常駐アプリ（M5PcPen）との切り抜きのやりとりを、Bluetooth（BLE）でする。同じ Wi-Fi につなげない PC のため。
#
# - Kindle がペリフェラル（gb/gblink.py）、Mac の M5PcPen がセントラル。流れる行は Wi-Fi の役 note と同じ（windows/pcpen/README.md）
# - 電波は近くの誰にでも届くので、全部暗号にする。鍵は、Kindle に出た 16 文字を Mac に一度だけ打ってもらう
#   （ペアリングはしない。文字を知らない相手は、つないでも何も読めず、何も送れない）
# - チップはスマホ経由の通信の係（btrelay）と取り合うので、使う間だけ借りる（gb/pcbt.sh。数秒かかるので裏で）
import hashlib
import os
import struct
import sys
import time

from pclink import Link, save_conf

BLE_NAME = "M5 PC Pen"
ADV_UUID = "4d355043-5065-6e31-8000-00805f9b34fb"  # 名乗りに入れる目印（中身のサービスは NUS）
LETTERS = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # 見間違えやすい I L O U は使わない（5 ビット x 16 文字）
FRAME = 2000  # 暗号の 1 区切りの長さ
OUT = "/tmp/m5k-pcbt"
SIM_DEV = os.getenv("M5K_PCPEN_BLE")  # 試験（kindle/experiments/pcpen/ble_sim.py）の仮想のチップ


def available():
    for d in (SIM_DEV, "/dev/stpbt", "/dev/ttymxc2"):
        try:
            if d:
                os.stat(d)
                return True
        except OSError:
            pass
    return False


# ---------------------------------------------------------------- 暗号（SHA-256 だけで作る。MicroPython に AES が無いので）

def _sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        h.update(p)
    return h.digest()


def hmac(key, *parts):
    k = key + b"\0" * (64 - len(key))
    inner = _sha(bytes([b ^ 0x36 for b in k]), *parts)
    return _sha(bytes([b ^ 0x5C for b in k]), inner)


def new_code():
    return "".join([LETTERS[b & 31] for b in os.urandom(16)])


def psk_of(code):
    return _sha(b"M5 PC Pen " + code.encode())


def id_of(psk):
    """どの Kindle の文字かを PC が見分ける番号（文字は分からない）"""
    return _sha(b"M5B1 id", psk)[:4]


class Box:
    """片方向の暗号。1 区切り = 長さ 2 バイト・暗号文・印 16 バイト。番号を 1 ずつ進めるので、入れ替えや送り直しも通らない"""

    def __init__(self, ks, way):
        self.enc = hmac(ks, way + b" enc")
        mac = hmac(ks, way + b" mac")
        self.ipad = bytes([b ^ 0x36 for b in mac + b"\0" * 32])
        self.opad = bytes([b ^ 0x5C for b in mac + b"\0" * 32])
        self.seq = 0

    def _xor(self, data):
        n = len(data)
        head = self.enc + struct.pack(">I", self.seq)
        sha = hashlib.sha256
        ks = b"".join([sha(head + struct.pack(">I", i)).digest() for i in range((n + 31) // 32)])[:n]
        return (int.from_bytes(data, "big") ^ int.from_bytes(ks, "big")).to_bytes(n, "big")

    def _tag(self, head, ct):
        return _sha(self.opad, _sha(self.ipad, struct.pack(">I", self.seq), head, ct))[:16]

    def seal(self, data):
        ct = self._xor(data)
        head = struct.pack(">H", len(ct))
        out = head + ct + self._tag(head, ct)
        self.seq += 1
        return out

    def open(self, head, body):
        """長さの 2 バイトと、その後（暗号文と印）。合わなければ None"""
        ct = body[:-16]
        bad = 0
        for a, b in zip(self._tag(head, ct), body[-16:]):
            bad |= a ^ b
        if bad:
            return None
        out = self._xor(ct)
        self.seq += 1
        return out


# ---------------------------------------------------------------- つなぐ

class BleLink(Link):
    """Link と同じ使い方。state: off（チップを借りている途中）・wait（PC を待っている）・ask（相手を確かめている）・on・
    fail（この Kindle では使えなかった）。peer は、つながると PC の名前になる"""

    def __init__(self, name, conf):
        Link.__init__(self, "note", name, None, conf)
        if not conf.get("bt_code"):
            conf["bt_code"] = new_code()
            save_conf(conf)
        self.code = conf["bt_code"]
        self.slow = True
        self.hurry = False  # 絵を待っている（届いたものをすぐ読む）
        self.p = None
        self.asked = False  # チップを借りるよう頼んだ
        self.sub = False
        self.rbuf = bytearray()
        self.tx = self.rx = None
        self.nonce = b""
        self.t_sub = self.t_rx = 0
        self.t_poll = self.t_ask = time.time()

    # --- チップ

    def _take(self):
        """チップを借りて名乗り始める。まだなら False"""
        if not self.asked:
            self.asked = True
            self.t_ask = time.time()
            if not SIM_DEV:
                sh = __file__.rsplit("/", 1)[0] + "/gb/pcbt.sh"
                os.system("rm -f %s; sh %s take %s </dev/null >/tmp/m5k-pcbt.log 2>&1 &" % (OUT, sh, OUT))
        dev = SIM_DEV
        if not dev:
            try:
                with open(OUT) as f:
                    dev = f.read().strip().split(" ")[-1]
            except OSError:
                if time.time() - self.t_ask > 45:
                    dev = "fail"
                else:
                    return False
        if dev == "fail" or not self._setup(dev):
            print("pcble: no chip", dev)
            self._give()
            self.state = "fail"
            return False
        return True

    def _setup(self, dev):
        gb = __file__.rsplit("/", 1)[0] + "/gb"
        if gb not in sys.path:
            sys.path.append(gb)
        import gblink

        p = None
        try:
            p = gblink.Peripheral(dev)
            p.setup()
            try:  # 1 回に送れる長さを 251 に（相手も受ければ速くなる）
                p.cmd(0x08, 0x024, b"\xfb\x00\x48\x08")
            except gblink.HciError:
                pass
            p.name = "%s %02x%02x" % (BLE_NAME, p.addr[1], p.addr[0])
            p.on_rx = self._on_rx
            self.p = p
            self._advertise()
        except Exception as e:  # noqa: BLE001
            print("pcble: setup", e)
            self.p = None
            if p:
                try:
                    p.f.close()
                except Exception:  # noqa: BLE001
                    pass
            return False
        self.state = "wait"
        return True

    def _advertise(self):
        import gblink

        p = self.p
        try:  # 名乗ったままだと、下の設定を断られる
            p.cmd(0x08, 0x00A, b"\0")
        except gblink.HciError:
            pass
        # 100ms 間隔。名乗りに目印、問い合わせの答えに名前
        p.cmd(0x08, 0x006, struct.pack("<HHBBB6sBB", 160, 160, 0, p.own_type, 0, b"\0" * 6, 7, 0))
        adv = b"\x02\x01\x06\x11\x07" + gblink.uuid128(ADV_UUID)
        name = p.name.encode()
        for ocf, d in ((0x008, adv), (0x009, bytes((len(name) + 1, 9)) + name)):
            p.cmd(0x08, ocf, bytes((len(d),)) + d + b"\0" * (31 - len(d)))
        p.cmd(0x08, 0x00A, b"\x01")

    def _give(self):
        if self.p:
            self.p.close()
            self.p = None
        if self.asked and not SIM_DEV:
            sh = __file__.rsplit("/", 1)[0] + "/gb/pcbt.sh"
            os.system("sh %s give %s </dev/null >>/tmp/m5k-pcbt.log 2>&1 &" % (sh, OUT))
        self.asked = False

    def drop(self):
        """やめて、チップを返す"""
        self._forget()
        self._give()
        self.state = "off"

    def _forget(self):
        self.out = []
        self._clear()
        self.rbuf = bytearray()
        self.tx = self.rx = None
        self.sub = self.hurry = False
        self.t_sub = 0

    def _hangup(self):
        """相手を切って、また待つ"""
        self._forget()
        self.state = "wait"
        try:
            if self.p.conn is not None:
                self.p.cmd(0x01, 0x006, struct.pack("<H", self.p.conn) + b"\x13", 1000)
                t0 = time.ticks_ms()
                while self.p.conn is not None and time.ticks_diff(time.ticks_ms(), t0) < 1000:
                    self.p.pump(50)
            self._advertise()
        except Exception as e:  # noqa: BLE001
            # チップが答えない（眠っている間に止まったなど）。借り直す
            print("pcble: hangup", e)
            self._give_again()

    def _give_again(self):
        try:
            self.p.f.close()
        except Exception:  # noqa: BLE001
            pass
        self.p = None
        self.state = "off"
        # デバイスは借りたまま。次の poll で開き直す
        self.t_ask = time.time()

    def lost(self):
        self.was_lost = self.state == "on"
        self._hangup()

    # --- やりとり

    def _on_rx(self, data):
        self.rbuf.extend(data)
        self.t_rx = time.time()

    def poll(self):
        now = time.time()
        gap, self.t_poll = now - self.t_poll, now
        if self.was_lost:
            self.was_lost = False
            return ["down"]
        if self.state == "fail":
            return []
        if not self.p:
            self._take()
            return []
        was = self.state == "on"
        if gap > 40 and not was:  # Kindle が眠っていた。チップも止まったかもしれないので、名乗り直す
            self._hangup()
            return []
        out = []
        ok = True
        try:
            self._pump()
            ok = self._step(out)
        except Exception as e:  # noqa: BLE001
            print("pcble:", e)
            ok = False
        if ok and was and time.time() - self.t_rx > 20:  # Mac は 5 秒ごとに何か送ってくる
            print("pcble: silent")
            ok = False
        if not ok:
            self._hangup()
            if was:
                out.append("down")
        return out

    def _pump(self):
        self.p.pump(0)
        t0 = time.ticks_ms()
        while self.hurry and time.ticks_diff(time.ticks_ms(), t0) < 80:
            self.p.pump(20)

    def _step(self, out):
        """切り直すなら False"""
        p = self.p
        sub = p.conn is not None and bool(p.cccd & 1)
        if sub != self.sub:
            if not sub:
                return False
            self.sub = True
            self.t_sub = self.t_rx = time.time()
            self.nonce = os.urandom(16)
            p.notify(b"M5B1" + id_of(psk_of(self.code)) + self.nonce)
        if p.conn is not None and not self.sub and not self.t_sub:
            self.t_sub = time.time()
        if p.conn is None and not self.sub and self.t_sub:
            return False  # 何もせずに切れた。名乗り直す
        if self.state != "on" and self.t_sub and time.time() - self.t_sub > 180:
            return False  # つないだまま、文字を打ってこない
        if not self.sub:
            return True
        if not self.rx:
            if len(self.rbuf) < 16:
                return True
            ks = hmac(psk_of(self.code), b"M5B1", self.nonce, bytes(self.rbuf[:16]))
            self.rbuf = bytearray(self.rbuf[16:])
            self.tx, self.rx = Box(ks, b"K"), Box(ks, b"P")
            self.state = "ask"
            self.send("H " + self.name)
            self.send("A %s %s" % (self.conf["key"], self.role))
            if not self.flush():
                return True  # flush が切り直した
        at = 0
        b = self.rbuf
        while len(b) - at >= 2:
            n = (b[at] << 8 | b[at + 1]) + 16
            if len(b) - at < 2 + n:
                break
            d = self.rx.open(bytes(b[at:at + 2]), bytes(b[at + 2:at + 2 + n]))
            if d is None:
                print("pcble: bad frame")
                return False
            self.buf.extend(d)
            at += 2 + n
        if at:
            self.rbuf = bytearray(b[at:])
            return not self._lines(out)
        return True

    def allowed(self, f):
        """A 1 <PC の名前>"""
        self.peer = " ".join(f[2:]) or "PC"
        self.state = "on"
        if not self.conf.get("bt"):  # 次からは、手書きノートを開くだけでつながる
            self.conf["bt"] = True
            save_conf(self.conf)

    def flush(self):
        if not self.tx or not self.sub:
            self.out = []
            return True
        if not self.out:
            if time.time() - self.last_sent < 3:
                return True
            self.out.append("N")
        data = ("\n".join(self.out) + "\n").encode()
        self.out = []
        try:
            for i in range(0, len(data), FRAME):
                self.p.notify(self.tx.seal(data[i:i + FRAME]))
        except Exception as e:  # noqa: BLE001
            print("pcble: send", e)
            self.lost()
            return False
        self.last_sent = time.time()
        return True
