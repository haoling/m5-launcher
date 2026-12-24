# スマホとのつなぎ（太いほう）: 普通の Bluetooth（BR/EDR）の RFCOMM（SPP、Android の createInsecureRfcommSocketToServiceRecord）。
#
# coc.CocLink（BLE）に足して使う。見つけて起こすのは今までどおり BLE のアドバタイズ（Android が気づいてアプリを起こす）。
# アドバタイズに Kindle の公開アドレスも入れておき、アプリはそれを見て普通の Bluetooth でつなぎに来る。
# Kindle はページスキャンだけして待ち（見つけてもらう必要はないので問い合わせスキャンはしない）、
# 来た接続を受け、SDP で RFCOMM のチャンネル番号を答え、RFCOMM のチャンネル 1 本の上で proxy.py のフレームを流す。
# ペアリングはしない（鍵を聞かれたら無いと答え、SSP は Just Works）。つないでいる間の省電力（スニフ）は Android とチップ任せ。
# RFCOMM が開いている間は、proxy のフレームはこちらを通る（BLE の L2CAP は使わない）。
import binascii
import struct

from coc import RELAY_UUID, RELAY_UUID_STR, CocLink
from gblink import HciError, log, now_ms, since, u16

SDP_UUID = binascii.unhexlify(RELAY_UUID_STR.replace("-", ""))  # SDP はビッグエンディアン
CHANNEL = 1  # RFCOMM のサーバーチャンネル
L2_MTU = 4096  # 受け取る L2CAP の大きさ（ACL で分けて届く）
RX_GIVE = 32  # スマホに一度に渡す RFCOMM のクレジット（1 つで 1 フレーム）
MANUF_ID = 0xFFFF  # アドバタイズの応答に公開アドレスを入れる「メーカー独自データ」の会社番号（試験用の番号）


def _crc_table():
    t = []
    for i in range(256):
        c = i
        for _ in range(8):
            c = (c >> 1) ^ 0xE0 if c & 1 else c >> 1
        t.append(c)
    return bytes(t)


_CRC = _crc_table()


def fcs(b):
    c = 0xFF
    for x in b:
        c = _CRC[c ^ x]
    return 0xFF - c


def _len(n):
    return bytes((n << 1 | 1,)) if n < 128 else struct.pack("<H", n << 1)


def _de(tag, body):
    """SDP のデータ要素（列は 1 バイト長で足りる大きさだけ）。"""
    return bytes((tag, len(body))) + body


def _sdp_record():
    u16_ = lambda v: b"\x19" + struct.pack(">H", v)  # noqa: E731
    attrs = (
        (0x0000, b"\x0A" + struct.pack(">I", 0x00010000)),
        (0x0001, _de(0x35, b"\x1C" + SDP_UUID + u16_(0x1101))),
        (0x0004, _de(0x35, _de(0x35, u16_(0x0100)) + _de(0x35, u16_(0x0003) + bytes((0x08, CHANNEL))))),
        (0x0005, _de(0x35, u16_(0x1002))),
        (0x0100, _de(0x25, b"M5 relay")),
    )
    return [(a, b"\x09" + struct.pack(">H", a) + v) for a, v in attrs]


def _want(attrs, idlist):
    """属性 ID の列（DES の中身: 0x09 id か 0x0A 範囲）に入るものだけ選ぶ。"""
    want = []
    i = 0
    while i < len(idlist):
        t = idlist[i]
        if t == 0x09:
            v = struct.unpack(">H", idlist[i + 1:i + 3])[0]
            want.append((v, v))
            i += 3
        elif t == 0x0A:
            want.append(struct.unpack(">HH", idlist[i + 1:i + 5]))
            i += 5
        else:
            break
    if not want:
        want = [(0, 0xFFFF)]
    out = b""
    for a, enc in attrs:
        if any(lo <= a <= hi for lo, hi in want):
            out += enc
    return _de(0x35, out)


def _des_body(b, i):
    """b[i] から始まる DES の中身と、その次の位置。"""
    t = b[i]
    if t == 0x35:
        n = b[i + 1]
        return b[i + 2:i + 2 + n], i + 2 + n
    if t == 0x36:
        n = struct.unpack(">H", b[i + 1:i + 3])[0]
        return b[i + 3:i + 3 + n], i + 3 + n
    n = struct.unpack(">I", b[i + 1:i + 5])[0]
    return b[i + 5:i + 5 + n], i + 5 + n


class DualLink(CocLink):
    def __init__(self, dev):
        CocLink.__init__(self, dev)
        self.public = None  # Kindle の公開アドレス（スマホが普通の Bluetooth でつなぐ先）
        self.bconn = None  # 普通の Bluetooth の接続ハンドル
        self.b_len = 0
        self.b_free = 0
        self.b_shared = False  # LE と同じ送り枠を使うチップ
        self.bl2 = b""
        self.bl2_need = 0
        self.lch = {}  # 自分の CID -> [相手の CID, PSM, 相手が受け取れる大きさ]
        self.next_cid = 0x0040
        self.dlci = None  # 開いている RFCOMM のチャンネル（DLCI）
        self.rf_cid = None  # RFCOMM を運ぶ L2CAP の自分の CID
        self.n1 = 127  # RFCOMM 1 フレームの中身の上限
        self.rf_credits = 0  # 送ってよいフレーム数（スマホから）
        self.rf_given = 0  # スマホに渡して、まだ使われていないクレジット
        self.rf_rx = []
        self.rf_out = b""  # まだ送っていない（まとめ中の）バイト列
        self._btx_busy = False
        self._btx_later = []

    @property
    def up(self):
        return self.dlci is not None or (self.chan is not None and self.conn is not None)

    # ------------------------------------------------ 始める

    def setup(self):
        CocLink.setup(self)
        r = self.cmd(0x04, 0x009)  # Read BD_ADDR（CocLink は self.addr を BLE のランダムアドレスに替えている）
        self.public = bytes(r[1:7])
        r = self.cmd(0x04, 0x005)  # Read Buffer Size（普通の Bluetooth の送り枠）
        self.b_len = struct.unpack("<H", r[1:3])[0]
        self.b_free = struct.unpack("<H", r[4:6])[0]
        # LE Read Buffer Size が 0 を返すチップは、LE も普通の Bluetooth も同じ枠（gblink はそのとき共用の値を使う）
        self.b_shared = self.acl_len == self.b_len and self.acl_free == self.b_free
        log("普通の Bluetooth: アドレス %s、ACL %d バイト x %d" % (
            ":".join("%02x" % x for x in reversed(self.public)), self.b_len, self.b_free))
        # イベント: 接続要求・鍵・SSP（IO Capability など）も受け取る
        self.cmd(0x03, 0x001, struct.pack("<Q", 0x3FFFFFFFFFFFFFFF))
        try:
            self.cmd(0x03, 0x056, b"\x01")  # Write Simple Pairing Mode（つなぎに来た相手が求めたら Just Works）
        except HciError as e:
            log("SSP を入れられない: %s" % e)
        name = self.name.encode()
        self.cmd(0x03, 0x013, name + b"\x00" * (248 - len(name)))  # Write Local Name
        self.cmd(0x03, 0x024, b"\x00\x01\x0C")  # Write Class of Device（ネットワーク機器）
        try:
            # 使っていない間の省電力（スニフ）を、相手（Android）が頼めるようにする。既定は 0（許さない）のチップが多い
            self.cmd(0x02, 0x00F, u16(0x0005))  # Write Default Link Policy Settings: 役割交代とスニフ
        except HciError as e:
            log("スニフを許せない: %s" % e)
        self.cmd(0x03, 0x01A, b"\x02")  # Write Scan Enable: ページスキャンだけ

    def advertise(self, on=True):
        CocLink.advertise(self, on)
        if on and self.public:
            # アドバタイズ本体に公開アドレスも入れる（フラグ 3＋UUID 18＋これ 10 で、ちょうど 31 バイト）
            adv = bytes((2, 0x01, 0x06, len(RELAY_UUID) + 1, 0x07)) + RELAY_UUID
            adv += bytes((9, 0xFF)) + u16(MANUF_ID) + self.public
            self.cmd(0x08, 0x00A, b"\x00")
            self.cmd(0x08, 0x008, bytes((len(adv),)) + adv + b"\x00" * (31 - len(adv)))
            self.cmd(0x08, 0x00A, b"\x01")

    # ------------------------------------------------ HCI

    def _reply(self, ogf, ocf, params):
        """返事のコマンドを送るだけ（イベントの処理の中から呼ぶので、完了は待たない）。"""
        op = (ogf << 10) | ocf
        self._write(bytes((0x01,)) + u16(op) + bytes((len(params),)) + params)

    def _event(self, code, p):
        if code == 0x13:  # Number Of Completed Packets（LE と普通の Bluetooth で枠が別）
            for j in range(p[0]):
                h, n = struct.unpack("<HH", p[1 + 4 * j:5 + 4 * j])
                if h == self.bconn and not self.b_shared:
                    self.b_free += n
                else:
                    self.acl_free += n
            return
        if code == 0x04:  # Connection Request
            addr, link = bytes(p[0:6]), p[9]
            if link == 0x01 and self.bconn is None:
                self._reply(0x01, 0x009, addr + b"\x01")  # Accept（こちらはスレーブのまま）
                log("普通の Bluetooth の接続要求: %s" % ":".join("%02x" % x for x in reversed(addr)))
            else:
                self._reply(0x01, 0x00A, addr + b"\x0F")  # Reject
            return
        if code == 0x03:  # Connection Complete
            if p[0] != 0:
                log("普通の Bluetooth でつなげなかった: status %02x" % p[0])
                return
            if p[9] == 0x01:
                self.bconn = struct.unpack("<H", p[1:3])[0]
                self.bl2 = b""
                self.bl2_need = 0
                self.lch = {}
                log("普通の Bluetooth でつながった: handle %d" % self.bconn)
            return
        if code == 0x05:  # Disconnection Complete
            h = struct.unpack("<H", p[1:3])[0]
            if h == self.bconn:
                log("普通の Bluetooth が切れた: 理由 %02x" % p[3])
                self.bconn = None
                self._rf_closed()
                self.lch = {}
                return
        if code == 0x17:  # Link Key Request → 鍵は無い
            self._reply(0x01, 0x00C, bytes(p[0:6]))
            return
        if code == 0x16:  # PIN Code Request → 断る
            self._reply(0x01, 0x00E, bytes(p[0:6]))
            return
        if code == 0x31:  # IO Capability Request → 入出力なし・MITM なし・ボンディングなし
            self._reply(0x01, 0x02B, bytes(p[0:6]) + b"\x03\x00\x00")
            return
        if code == 0x33:  # User Confirmation Request → はい（Just Works）
            self._reply(0x01, 0x02C, bytes(p[0:6]))
            return
        if code in (0x06, 0x08, 0x0B, 0x14, 0x18, 0x1B, 0x20, 0x23, 0x32, 0x36, 0x3D, 0x30, 0x0C, 0x12, 0x1D):
            if code == 0x14 and len(p) >= 6:  # Mode Change（スニフ）
                log("モード: %s" % {0: "アクティブ", 2: "スニフ"}.get(p[3], p[3]))
            return
        CocLink._event(self, code, p)

    def _acl(self, h, pb, data):
        if h != self.bconn or h is None:
            return CocLink._acl(self, h, pb, data)
        self.stats["acl_in"] += 1
        if pb in (0, 2):
            if len(data) < 4:
                return
            self.bl2 = bytes(data)
            self.bl2_need = struct.unpack("<H", data[0:2])[0] + 4
        else:
            self.bl2 += bytes(data)
        if self.bl2_need and len(self.bl2) >= self.bl2_need:
            pkt = self.bl2[:self.bl2_need]
            self.bl2 = b""
            self.bl2_need = 0
            self._bl2cap(struct.unpack("<H", pkt[2:4])[0], pkt[4:])

    def _bsend(self, cid, payload):
        """普通の Bluetooth の L2CAP を ACL に分けて送る（途中で割り込んだものは後で送る）。"""
        if self.bconn is None:
            return
        if self._btx_busy:
            self._btx_later.append((cid, payload))
            return
        self._btx_busy = True
        try:
            self._bsend1(cid, payload)
            while self._btx_later and self.bconn is not None:
                c, p = self._btx_later.pop(0)
                self._bsend1(c, p)
        finally:
            self._btx_busy = False
            if self.bconn is None:
                self._btx_later = []

    def _bsend1(self, cid, payload):
        pkt = u16(len(payload)) + u16(cid) + payload
        first = True
        for i in range(0, len(pkt), self.b_len):
            frag = pkt[i:i + self.b_len]
            if self._free() <= 0:
                t0 = now_ms()
                while self._free() <= 0:
                    if since(t0) > 5000 or self.bconn is None:
                        raise HciError("普通の Bluetooth の送り枠が戻りません")
                    self.pump(20)
                self.stats["acl_wait_ms"] = self.stats.get("acl_wait_ms", 0) + since(t0)
            pb = 0x2000 if first else 0x1000
            self._write(b"\x02" + u16(self.bconn | pb) + u16(len(frag)) + frag)
            if self.b_shared:
                self.acl_free -= 1
            else:
                self.b_free -= 1
            self.stats["acl_out"] += 1
            first = False

    def _free(self):
        return self.acl_free if self.b_shared else self.b_free

    # ------------------------------------------------ L2CAP（普通の Bluetooth）

    def _bl2cap(self, cid, p):
        if cid == 0x0001:
            i = 0
            while i + 4 <= len(p):
                code, ident, n = p[i], p[i + 1], struct.unpack("<H", p[i + 2:i + 4])[0]
                self._bsig(code, ident, p[i + 4:i + 4 + n])
                i += 4 + n
            return
        ch = self.lch.get(cid)
        if ch is None:
            return
        if ch[1] == 0x0001:
            self._sdp(cid, p)
        elif ch[1] == 0x0003:
            self._rfcomm(p)

    def _sig_b(self, code, ident, data):
        self._bsend(0x0001, bytes((code, ident)) + u16(len(data)) + data)

    def _bsig(self, code, ident, d):
        if code == 0x02:  # Connection Request
            psm, scid = struct.unpack("<HH", d[:4])
            if psm not in (0x0001, 0x0003):
                return self._sig_b(0x03, ident, u16(0) + u16(scid) + u16(0x0002) + u16(0))
            my = self.next_cid
            self.next_cid = 0x0040 + ((self.next_cid - 0x0040 + 1) % 0x100)
            self.lch[my] = [scid, psm, 672]
            if psm == 0x0003:
                self.rf_cid = my
            self._sig_b(0x03, ident, u16(my) + u16(scid) + u16(0) + u16(0))
            self._sig_b(0x04, 0x60 + (my & 0x1F), u16(scid) + u16(0) + b"\x01\x02" + u16(L2_MTU))
        elif code == 0x04:  # Configure Request
            dcid = struct.unpack("<H", d[:2])[0]
            ch = self.lch.get(dcid)
            if ch is None:
                return self._sig_b(0x01, ident, u16(0x0002) + d[:2] + b"\x00\x00")
            i = 4
            while i + 2 <= len(d):
                t, n = d[i] & 0x7F, d[i + 1]
                if t == 0x01 and n >= 2:
                    ch[2] = struct.unpack("<H", d[i + 2:i + 4])[0]
                i += 2 + n
            self._sig_b(0x05, ident, u16(ch[0]) + u16(0) + u16(0))
        elif code == 0x05:  # Configure Response
            pass
        elif code == 0x06:  # Disconnection Request
            dcid, scid = struct.unpack("<HH", d[:4])
            ch = self.lch.pop(dcid, None)
            self._sig_b(0x07, ident, d[:4])
            if ch and ch[1] == 0x0003:
                self._rf_closed()
        elif code == 0x07:
            pass
        elif code == 0x08:  # Echo
            self._sig_b(0x09, ident, d)
        elif code == 0x0A:  # Information Request
            t = struct.unpack("<H", d[:2])[0]
            if t == 0x0002:  # 拡張機能: 固定チャンネルだけ
                self._sig_b(0x0B, ident, u16(t) + u16(0) + struct.pack("<I", 0x00000080))
            elif t == 0x0003:  # 固定チャンネル: シグナリングだけ
                self._sig_b(0x0B, ident, u16(t) + u16(0) + struct.pack("<Q", 0x02))
            else:
                self._sig_b(0x0B, ident, u16(t) + u16(1))
        elif code in (0x01, 0x0B):
            pass
        else:
            self._sig_b(0x01, ident, u16(0))  # Command Reject

    def _lsend(self, cid, data):
        ch = self.lch.get(cid)
        if ch is not None:
            self._bsend(ch[0], data)

    # ------------------------------------------------ SDP

    def _sdp(self, cid, p):
        if len(p) < 5:
            return
        pdu, tid = p[0], struct.unpack(">H", p[1:3])[0]
        par = p[5:]
        rec = _sdp_record()
        try:
            pattern, i = _des_body(par, 0)
            # 探している UUID のどれかが、この記録に入っていれば答える（サービスの UUID・SPP・RFCOMM・L2CAP・公開の一覧）
            mine = SDP_UUID in pattern or any(
                u in pattern for u in (b"\x19\x11\x01", b"\x19\x00\x03", b"\x19\x01\x00", b"\x19\x10\x02"))
            if pdu == 0x02:  # ServiceSearchRequest
                hs = struct.pack(">I", 0x00010000) if mine else b""
                n = len(hs) // 4
                out = 0x03, struct.pack(">HH", n, n) + hs + b"\x00"
            elif pdu == 0x04:  # ServiceAttributeRequest（最初は 4 バイトのハンドル）
                i = 4 + 2
                ids, i = _des_body(par, i)
                lst = _want(rec, ids)
                out = 0x05, struct.pack(">H", len(lst)) + lst + b"\x00"
            elif pdu == 0x06:  # ServiceSearchAttributeRequest
                i += 2
                ids, i = _des_body(par, i)
                lst = _de(0x35, _want(rec, ids)) if mine else _de(0x35, b"")
                out = 0x07, struct.pack(">H", len(lst)) + lst + b"\x00"
            else:
                out = 0x01, struct.pack(">H", 0x0003)
        except (IndexError, ValueError):
            out = 0x01, struct.pack(">H", 0x0003)
        code, body = out
        self._lsend(cid, bytes((code,)) + struct.pack(">HH", tid, len(body)) + body)

    # ------------------------------------------------ RFCOMM

    def _rf_send(self, dlci, ctrl, info=b"", cr=0, credits=None):
        a = (dlci << 2) | (cr << 1) | 1
        if credits is not None:
            ctrl |= 0x10
        head = bytes((a, ctrl))
        body = _len(len(info)) + (bytes((credits,)) if credits is not None else b"") + info
        f = fcs(head) if (ctrl & 0xEF) == 0xEF else fcs(head + _len(len(info)))
        self._lsend(self.rf_cid, head + body + bytes((f,)))

    def _mux(self, typ, value, cmd):
        """DLCI 0 の制御メッセージ（type は 6 ビットの番号）。"""
        t = (typ << 2) | (2 if cmd else 0) | 1
        self._rf_send(0, 0xEF, bytes((t,)) + _len(len(value)) + value)

    def _rfcomm(self, p):
        if len(p) < 4:
            return
        a, ctrl = p[0], p[1]
        dlci = a >> 2
        typ = ctrl & 0xEF
        pf = ctrl & 0x10
        if p[2] & 1:
            n, i = p[2] >> 1, 3
        else:
            n, i = (p[2] >> 1) | (p[3] << 7), 4
        if typ == 0x2F:  # SABM
            self._rf_send(dlci, 0x73, cr=1)  # UA
            if dlci != 0:
                self.dlci = dlci
                self.rf_credits = getattr(self, "_pn_credits", self.rf_credits)
                self.rf_given = getattr(self, "_pn_given", 0)
                self.rf_rx = []
                self._mux(0x38, bytes(((dlci << 2) | 3, 0x8D)), True)  # MSC（こちらの状態）
                self._give()
                log("RFCOMM が開いた: DLCI %d、1 フレーム %d バイト、クレジット %d" % (dlci, self.n1, self.rf_credits))
                self.events.append("open")
            return
        if typ == 0x43:  # DISC
            self._rf_send(dlci, 0x73, cr=1)
            if dlci == 0 or dlci == self.dlci:
                self._rf_closed()
            return
        if typ in (0x63, 0x0F):  # UA / DM
            return
        if typ != 0xEF:
            return
        if pf and dlci != 0:
            self.rf_credits += p[i]
            i += 1
        info = p[i:i + n]
        if dlci == 0:
            return self._rf_ctrl(info)
        if dlci == self.dlci and info:
            self.rf_rx.append(bytes(info))
            self.rf_given -= 1
            if self.rf_given < RX_GIVE // 2:
                self._give()

    def _give(self):
        n = RX_GIVE * 2 - self.rf_given
        if n > 0 and self.dlci is not None:
            self.rf_given += n
            self._rf_send(self.dlci, 0xEF, credits=n)

    def _rf_ctrl(self, m):
        i = 0
        while i + 2 <= len(m):
            t = m[i]
            if m[i + 1] & 1:
                n, j = m[i + 1] >> 1, i + 2
            else:
                n, j = (m[i + 1] >> 1) | (m[i + 2] << 7), i + 3
            v = bytes(m[j:j + n])
            i = j + n
            typ, cmd = t >> 2, t & 2
            if not cmd:
                continue  # 返事（MSC の返事など）
            if typ == 0x20:  # PN
                dl, cl, prio, n1, k = v[0] & 0x3F, v[1] >> 4, v[2], struct.unpack("<H", v[4:6])[0], v[7] & 7
                ch = self.lch.get(self.rf_cid)
                limit = min(L2_MTU, ch[2] if ch else 672) - 5
                self.n1 = max(23, min(n1, limit))
                credit = cl == 0x0F
                self._pn_credits = k if credit else 255
                self._pn_given = 7 if credit else 0
                self._mux(0x20, bytes((dl, 0xE0 if credit else 0x00, prio, 0)) + u16(self.n1) + bytes((0, 7 if credit else 0)), False)
            elif typ == 0x38:  # MSC
                self._mux(0x38, v, False)
            elif typ == 0x24:  # RPN（通信速度など。RFCOMM の上では意味がないので、そのまま返す）
                if len(v) == 1:
                    v = v + b"\x07\x03\x00\x00\x00\x00\x00"[: 7]
                self._mux(0x24, v, False)
            elif typ == 0x14:  # RLS
                self._mux(0x14, v, False)
            elif typ == 0x08:  # Test
                self._mux(0x08, v, False)
            elif typ in (0x28, 0x18):  # FCon / FCoff
                self._mux(typ, b"", False)
            else:
                self._mux(0x04, bytes((t,)), False)  # NSC（知らないコマンド）

    def _rf_closed(self):
        if self.dlci is not None:
            log("RFCOMM が閉じた")
            self.dlci = None
            self.events.append("close")
        self.rf_rx = []
        self.rf_out = b""
        self.rf_credits = 0
        self.rf_given = 0

    # ------------------------------------------------ proxy から使う口

    def take(self):
        if self.dlci is not None or self.rf_rx:
            d = b"".join(self.rf_rx)
            self.rf_rx = []
            return d + CocLink.take(self)
        return CocLink.take(self)

    def send(self, data):
        """proxy のフレームは小さいもの（ACK など）が多いので、溜めて RFCOMM のフレーム（n1 バイト）にまとめる。
        クレジットは 1 フレームに 1 つ要るので、まとめないと ACK だけでクレジットを使い切ってしまう。
        いっぱいになったぶんはすぐ送り、残りは flush()（relayd が毎回呼ぶ）で送る。"""
        if self.dlci is None:
            return CocLink.send(self, data)
        self.rf_out += data
        while len(self.rf_out) >= self.n1 and self.dlci is not None:
            self._rf_frame()

    def flush(self):
        while self.rf_out and self.dlci is not None:
            self._rf_frame()
        if self.dlci is None:
            self.rf_out = b""

    def _rf_frame(self):
        if self.rf_credits <= 0:
            t0 = now_ms()
            while self.rf_credits <= 0 and self.dlci is not None:
                if since(t0) > 15000:
                    log("RFCOMM のクレジットが戻らないので切る")
                    self.close_rf()
                    return
                self.pump(20)
            self.stats["credit_wait_ms"] = self.stats.get("credit_wait_ms", 0) + since(t0)
            if self.dlci is None:
                return
        part = self.rf_out[:self.n1]
        self.rf_out = self.rf_out[self.n1:]
        self._rf_send(self.dlci, 0xEF, part)
        self.rf_credits -= 1

    def close_rf(self):
        if self.bconn is not None:
            try:
                self.cmd(0x01, 0x006, u16(self.bconn) + b"\x13", 1000)  # Disconnect
            except HciError as e:
                log("切れない: %s" % e)
        self._rf_closed()

    def close_chan(self):
        if self.dlci is not None:
            self.close_rf()
        CocLink.close_chan(self)

    def close(self):
        if self.bconn is not None:
            self.close_rf()
        try:
            self.cmd(0x03, 0x01A, b"\x00", 1000)  # スキャンをやめる
        except HciError:
            pass
        CocLink.close(self)

    def kick_idle(self, ms=8000):
        CocLink.kick_idle(self, ms)

    def tune(self, idle_ms):
        if self.dlci is None:
            CocLink.tune(self, idle_ms)
