# Kindle の Bluetooth チップを HCI で直接動かす、BLE ペリフェラルの部品（最小の ATT サーバー付き）。
# MicroPython の unix 版（ランチャーと同じもの）でも CPython でも動く。ペアリングはしない（頼まれたら
# 「対応していない」と返す）。Colorsoft 実機で確認。
#
# スマホ経由の通信（自作の中継アプリ）は、これに L2CAP のチャンネルを足した runtime/btrelay/coc.py が使う。
# （はじめは Gadgetbridge とつなぐのに使っていたが、12-24 にはおりんが Gadgetbridge をやめたので、その部分は外した）
#
# デバイスの用意（純正の Bluetooth を止めて借りる・返す）は btchip.sh がする。
import struct
import sys
import time

try:
    import select
except ImportError:
    import uselect as select

# ---------------------------------------------------------------- 小物

if hasattr(time, "ticks_ms"):
    def now_ms():
        return time.ticks_ms()

    def since(t0):
        return time.ticks_diff(time.ticks_ms(), t0)
else:
    def now_ms():
        return int(time.monotonic() * 1000)

    def since(t0):
        return now_ms() - t0


def log(s):
    print("[%7.3f] %s" % (now_ms() / 1000 % 10000, s))



def hexs(b):
    return " ".join("%02x" % x for x in b)


def uuid128(s):
    """'6e400001-b5a3-...' → ATT で使う 16 バイト（リトルエンディアン）。"""
    h = s.replace("-", "")
    return bytes(int(h[i:i + 2], 16) for i in range(30, -2, -2))


def u16(v):
    return struct.pack("<H", v)


NUS = uuid128("6e400001-b5a3-f393-e0a9-e50e24dcca9e")
NUS_RX = uuid128("6e400002-b5a3-f393-e0a9-e50e24dcca9e")  # スマホ → Kindle（write）
NUS_TX = uuid128("6e400003-b5a3-f393-e0a9-e50e24dcca9e")  # Kindle → スマホ（notify）

UUID_PRIMARY = u16(0x2800)
UUID_CHAR = u16(0x2803)
UUID_CCCD = u16(0x2902)
UUID_DEVNAME = u16(0x2A00)

# ATT のハンドル
H_GAP, H_NAME_DECL, H_NAME = 1, 2, 3
H_NUS, H_RX_DECL, H_RX, H_TX_DECL, H_TX, H_TX_CCCD = 4, 5, 6, 7, 8, 9


class HciError(Exception):
    pass


# ---------------------------------------------------------------- HCI と最小の ATT サーバー

class Peripheral:
    def __init__(self, dev):
        self.f = open(dev, "r+b", buffering=0)
        self.poller = select.poll()
        self.poller.register(self.f, select.POLLIN)
        self.pending = {}  # opcode -> 戻り値（届くまで None）
        self.acl_len = 27
        self.acl_free = 1
        self.addr = None
        self.name = "Bangle.js"
        self.conn = None
        self.mtu = 23
        self.cccd = 0
        self.l2 = b""  # 組み立て中の L2CAP
        self.l2_need = 0
        self.on_rx = None  # NUS に書かれたバイト列を受け取る関数
        self.stats = {"acl_in": 0, "acl_out": 0, "evt": 0}

    # --- 下回り

    def _write(self, b):
        mv = memoryview(b)
        while len(mv):
            n = self.f.write(mv)
            if n is None:
                time.sleep(0.001)
                continue
            mv = mv[n:]

    def _readn(self, n):
        """ちょうど n バイト読む（tty は min 0 time 0 で足りない分は 0 が返るので待って読み足す）。"""
        out = b""
        t0 = now_ms()
        while len(out) < n:
            d = self.f.read(n - len(out))
            if d:
                out += d
                continue
            if since(t0) > 1000:
                raise HciError("パケットの途中で止まりました")
            self.poller.poll(20)
        return out

    def pump(self, timeout_ms=0):
        """届いたパケットを読んで処理する。

        /dev/stpbt（MediaTek）はふつうのファイルのように読めるだけ読もうとすると止まるので、
        種類・ヘッダー・中身の長さを見て、ちょうどの長さずつ読む。"""
        while self.poller.poll(timeout_ms):
            timeout_ms = 0
            t = self._readn(1)[0]
            if t == 0x04:
                h = self._readn(2)
                self._event(h[0], self._readn(h[1]))
            elif t == 0x02:
                h = self._readn(4)
                hf, ln = struct.unpack("<HH", h)
                self._acl(hf & 0x0FFF, (hf >> 12) & 3, self._readn(ln))
            else:
                # 知らない種類（つなぎ始めのごみなど）は 1 バイト捨てる
                log("hci: skip byte %02x" % t)

    def cmd(self, ogf, ocf, params=b"", timeout_ms=3000):
        op = (ogf << 10) | ocf
        self.pending[op] = None
        self._write(bytes((0x01,)) + u16(op) + bytes((len(params),)) + params)
        t0 = now_ms()
        while self.pending.get(op) is None:
            if since(t0) > timeout_ms:
                self.pending.pop(op, None)
                raise HciError("cmd %04x: 応答がありません" % op)
            self.pump(50)
        r = self.pending.pop(op)
        if r and r[0] != 0:
            raise HciError("cmd %04x: status %02x" % (op, r[0]))
        return r

    def _event(self, code, p):
        self.stats["evt"] += 1
        if code == 0x0E:  # Command Complete
            op = struct.unpack("<H", p[1:3])[0]
            if op in self.pending:
                self.pending[op] = bytes(p[3:]) or b"\x00"
        elif code == 0x0F:  # Command Status
            op = struct.unpack("<H", p[2:4])[0]
            if op in self.pending:
                self.pending[op] = bytes((p[0],))
        elif code == 0x13:  # Number Of Completed Packets
            k = p[0]
            for j in range(k):
                self.acl_free += struct.unpack("<H", p[3 + 4 * j:5 + 4 * j])[0]
        elif code == 0x05:  # Disconnection Complete
            h = struct.unpack("<H", p[1:3])[0]
            log("切れた: handle %d 理由 %02x" % (h, p[3]))
            if h == self.conn:
                self.conn = None
                self.mtu = 23
                self.cccd = 0
                self.l2 = b""
                self.on_disconnect()
        elif code == 0x3E:  # LE Meta
            sub = p[0]
            if sub in (0x01, 0x0A):  # (Enhanced) Connection Complete
                if p[1] != 0:
                    log("つなぎ失敗 status %02x" % p[1])
                    return
                h = struct.unpack("<H", p[2:4])[0]
                peer = ":".join("%02x" % x for x in reversed(p[6:12]))
                iv = struct.unpack("<H", p[(24 if sub == 0x0A else 12):][:2])[0]
                log("つながった: handle %d 相手 %s 間隔 %.2fms" % (h, peer, iv * 1.25))
                self.conn = h
                self.mtu = 23
            elif sub == 0x03:
                iv = struct.unpack("<H", p[4:6])[0]
                log("接続パラメータ更新: 間隔 %.2fms" % (iv * 1.25))
            elif sub == 0x07:
                log("データ長: tx %d rx %d" % struct.unpack("<HH", p[3:5] + p[7:9]))
        elif code == 0x1A:  # Data Buffer Overflow
            log("hci: data buffer overflow")
        elif code == 0xFF:
            pass  # ベンダー独自
        else:
            log("hci: event %02x %s" % (code, hexs(p[:16])))

    def on_disconnect(self):
        pass

    # --- ACL と L2CAP

    def _acl(self, h, pb, data):
        self.stats["acl_in"] += 1
        if h != self.conn:
            return
        if pb in (0, 2):  # 始まり
            if len(data) < 4:
                return
            ln = struct.unpack("<H", data[0:2])[0]
            self.l2 = bytes(data)
            self.l2_need = ln + 4
        else:
            self.l2 += bytes(data)
        if len(self.l2) >= self.l2_need and self.l2_need:
            pkt = self.l2[:self.l2_need]
            self.l2 = b""
            self.l2_need = 0
            cid = struct.unpack("<H", pkt[2:4])[0]
            self._l2cap(cid, pkt[4:])

    def send_l2cap(self, cid, payload):
        pkt = u16(len(payload)) + u16(cid) + payload
        first = True
        for i in range(0, len(pkt), self.acl_len):
            frag = pkt[i:i + self.acl_len]
            if self.acl_free <= 0:
                t0 = now_ms()
                while self.acl_free <= 0:
                    if since(t0) > 3000:
                        raise HciError("ACL の空きが戻りません")
                    self.pump(20)
                self.stats["acl_wait_ms"] = self.stats.get("acl_wait_ms", 0) + since(t0)
            pb = 0x0000 if first else 0x1000
            self._write(b"\x02" + u16(self.conn | pb) + u16(len(frag)) + frag)
            self.acl_free -= 1
            self.stats["acl_out"] += 1
            first = False

    def _l2cap(self, cid, p):
        if cid == 0x0004:
            self._att(p)
        elif cid == 0x0006:  # SMP: ペアリングはしない
            if p and p[0] == 0x01:
                log("ペアリングを頼まれた → 対応していないと返す")
                self.send_l2cap(0x0006, b"\x05\x05")
        elif cid == 0x0005:  # LE シグナリング
            code = p[0]
            if code in (0x12, 0x14, 0x17):  # 要求には Command Reject
                self.send_l2cap(0x0005, bytes((0x01, p[1])) + u16(2) + u16(0))
        else:
            log("l2cap: cid %04x %s" % (cid, hexs(p[:16])))

    # --- ATT

    def _attrs(self):
        name = self.name.encode()
        return (
            (H_GAP, UUID_PRIMARY, u16(0x1800)),
            (H_NAME_DECL, UUID_CHAR, bytes((0x02,)) + u16(H_NAME) + UUID_DEVNAME),
            (H_NAME, UUID_DEVNAME, name),
            (H_NUS, UUID_PRIMARY, NUS),
            (H_RX_DECL, UUID_CHAR, bytes((0x0C,)) + u16(H_RX) + NUS_RX),
            (H_RX, NUS_RX, b""),
            (H_TX_DECL, UUID_CHAR, bytes((0x12,)) + u16(H_TX) + NUS_TX),
            (H_TX, NUS_TX, b""),
            (H_TX_CCCD, UUID_CCCD, u16(self.cccd)),
        )

    @staticmethod
    def _group_end(attrs, i):
        for j in range(i + 1, len(attrs)):
            if attrs[j][1] == UUID_PRIMARY:
                return attrs[j][0] - 1
        return 0xFFFF

    def _att_err(self, op, h, code):
        self.send_l2cap(4, bytes((0x01, op)) + u16(h) + bytes((code,)))

    def _att(self, p):
        op = p[0]
        A = self._attrs()
        if op == 0x02:  # Exchange MTU
            cm = struct.unpack("<H", p[1:3])[0]
            self.send_l2cap(4, b"\x03" + u16(247))
            self.mtu = max(23, min(cm, 247))
            log("MTU %d（スマホは %d を要求）" % (self.mtu, cm))
        elif op == 0x10:  # Read By Group Type
            s, e = struct.unpack("<HH", p[1:5])
            if p[5:] != UUID_PRIMARY:
                return self._att_err(op, s, 0x10)
            out = b""
            ln = 0
            for i, (h, t, v) in enumerate(A):
                if t != UUID_PRIMARY or h < s or h > e:
                    continue
                item = u16(h) + u16(self._group_end(A, i)) + v
                if ln and len(item) != ln:
                    break
                if 2 + len(out) + len(item) > self.mtu:
                    break
                ln = len(item)
                out += item
            if not out:
                return self._att_err(op, s, 0x0A)
            self.send_l2cap(4, bytes((0x11, ln)) + out)
        elif op == 0x08:  # Read By Type
            s, e = struct.unpack("<HH", p[1:5])
            ut = p[5:]
            out = b""
            ln = 0
            for h, t, v in A:
                if t != ut or h < s or h > e:
                    continue
                item = u16(h) + v[:self.mtu - 4]
                if ln and len(item) != ln:
                    break
                if 2 + len(out) + len(item) > self.mtu:
                    break
                ln = len(item)
                out += item
            if not out:
                return self._att_err(op, s, 0x0A)
            self.send_l2cap(4, bytes((0x09, ln)) + out)
        elif op == 0x04:  # Find Information
            s, e = struct.unpack("<HH", p[1:5])
            out = b""
            fmt = 0
            for h, t, v in A:
                if h < s or h > e:
                    continue
                f = 1 if len(t) == 2 else 2
                if fmt and f != fmt:
                    break
                item = u16(h) + t
                if 2 + len(out) + len(item) > self.mtu:
                    break
                fmt = f
                out += item
            if not out:
                return self._att_err(op, s, 0x0A)
            self.send_l2cap(4, bytes((0x05, fmt)) + out)
        elif op == 0x06:  # Find By Type Value
            s, e = struct.unpack("<HH", p[1:5])
            ut = p[5:7]
            val = p[7:]
            out = b""
            for i, (h, t, v) in enumerate(A):
                if h < s or h > e or t != ut or v != val:
                    continue
                out += u16(h) + u16(self._group_end(A, i) if t == UUID_PRIMARY else h)
            if not out:
                return self._att_err(op, s, 0x0A)
            self.send_l2cap(4, b"\x07" + out[:self.mtu - 1])
        elif op in (0x0A, 0x0C):  # Read / Read Blob
            h = struct.unpack("<H", p[1:3])[0]
            off = struct.unpack("<H", p[3:5])[0] if op == 0x0C else 0
            for ah, t, v in A:
                if ah == h:
                    if ah == H_RX:
                        return self._att_err(op, h, 0x02)
                    return self.send_l2cap(4, bytes((op + 1,)) + v[off:off + self.mtu - 1])
            self._att_err(op, h, 0x01)
        elif op in (0x12, 0x52):  # Write Request / Write Command
            h = struct.unpack("<H", p[1:3])[0]
            v = p[3:]
            if h == H_RX:
                if self.on_rx:
                    self.on_rx(bytes(v))
            elif h == H_TX_CCCD:
                self.cccd = v[0] if v else 0
                log("通知の購読: %d" % self.cccd)
            elif op == 0x12:
                return self._att_err(op, h, 0x03)
            if op == 0x12:
                self.send_l2cap(4, b"\x13")
        elif op == 0x1E:  # Handle Value Confirmation
            pass
        elif op & 0x40:  # コマンドには返事をしない
            pass
        else:
            self._att_err(op, struct.unpack("<H", p[1:3])[0] if len(p) >= 3 else 0, 0x06)

    def close(self):
        """アドバタイズをやめ、つながっていれば切って、デバイスを閉じる。"""
        try:
            if self.conn is not None:
                self.cmd(0x01, 0x006, u16(self.conn) + b"\x13", 1000)  # Disconnect
                t0 = now_ms()
                while self.conn is not None and since(t0) < 1000:
                    self.pump(50)
            self.cmd(0x08, 0x00A, b"\x00", 1000)
        except Exception as e:  # noqa: BLE001
            log("close: %r" % (e,))
        try:
            self.f.close()
        except Exception:  # noqa: BLE001
            pass

    def notify(self, data):
        step = max(20, self.mtu - 3)
        for i in range(0, len(data), step):
            if self.conn is None:
                raise HciError("つながっていません")
            self.send_l2cap(4, b"\x1b" + u16(H_TX) + data[i:i + step])

    # --- 始める

    def reset(self, tries=5):
        """HCI Reset。Broadcom はスリープ中だと答えないので、btwake を出し直して数回試す。"""
        for n in range(tries):
            try:
                self.cmd(0x03, 0x003, timeout_ms=1000)
                return
            except HciError:
                log("Reset に応答なし（%d/%d）。btwake を出し直す" % (n + 1, tries))
                try:
                    for v in ("1", "0"):
                        with open("/proc/bluetooth/sleep/btwake", "w") as f:
                            f.write(v)
                        time.sleep(0.05)
                except OSError:
                    pass
                time.sleep(0.2)
                while self.poller.poll(0):  # 残りを捨てる
                    self.f.read(1)
        raise HciError("チップが HCI Reset に答えません")

    def setup(self):
        self.reset()
        r = self.cmd(0x04, 0x001)  # Read Local Version
        log("チップ: HCI %d rev %04x LMP %d メーカー %04x サブ版 %04x" % (
            r[1], struct.unpack("<H", r[2:4])[0], r[4],
            struct.unpack("<H", r[5:7])[0], struct.unpack("<H", r[7:9])[0]))
        r = self.cmd(0x04, 0x009)  # Read BD_ADDR
        self.addr = bytes(r[1:7])
        self.own_type = 0
        if self.addr == b"\x00" * 6:
            # 公開アドレスがまだ入っていない（純正のスタックが入れる機種）→ 固定のランダムアドレスにする
            import os
            try:
                rnd = os.urandom(6)
            except Exception:  # noqa: BLE001
                rnd = bytes((now_ms() >> (i * 3)) & 0xFF for i in range(6))
            self.addr = rnd[:5] + bytes((rnd[5] | 0xC0,))
            self.cmd(0x08, 0x005, self.addr)  # LE Set Random Address
            self.own_type = 1
            log("公開アドレスが空なので、ランダムアドレスを使う")
        log("アドレス: %s" % ":".join("%02x" % x for x in reversed(self.addr)))
        r = self.cmd(0x08, 0x003)  # LE Read Local Supported Features
        log("LE の機能: %s" % hexs(r[1:9]))
        # LE Meta（bit 61）は既定で入っていないので足す
        self.cmd(0x03, 0x001, struct.pack("<Q", 0x20001FFFFFFFFFFF))
        self.cmd(0x08, 0x001, struct.pack("<Q", 0x1F))  # LE Event Mask
        r = self.cmd(0x08, 0x002)  # LE Read Buffer Size
        ln, cnt = struct.unpack("<HB", r[1:4])
        if ln == 0:
            r = self.cmd(0x04, 0x005)  # Read Buffer Size（共用）
            ln = struct.unpack("<H", r[1:3])[0]
            cnt = struct.unpack("<H", r[4:6])[0]
        self.acl_len = ln
        self.acl_free = cnt
        log("ACL: %d バイト x %d" % (ln, cnt))
        self.name = "Bangle.js %02x%02x" % (self.addr[1], self.addr[0])

    def advertise(self, on=True):
        if not on:
            self.cmd(0x08, 0x00A, b"\x00")
            return
        # 30ms 間隔、ADV_IND、公開アドレス、3 チャンネル
        self.cmd(0x08, 0x006, struct.pack("<HHBBB6sBB", 48, 48, 0, self.own_type, 0, b"\x00" * 6, 7, 0))
        name = self.name.encode()
        adv = bytes((2, 0x01, 0x06, len(name) + 1, 0x09)) + name
        self.cmd(0x08, 0x008, bytes((len(adv),)) + adv + b"\x00" * (31 - len(adv)))
        resp = bytes((len(NUS) + 1, 0x07)) + NUS
        self.cmd(0x08, 0x009, bytes((len(resp),)) + resp + b"\x00" * (31 - len(resp)))
        self.cmd(0x08, 0x00A, b"\x01")
        log("アドバタイズ中: %s" % self.name)
