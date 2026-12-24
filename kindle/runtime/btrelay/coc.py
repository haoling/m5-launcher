# スマホとのつなぎ: BLE の L2CAP（LE Credit Based Connection、Android の createInsecureL2capChannel）。
#
# gblink.Peripheral（HCI を直接話すペリフェラル）に、L2CAP のチャンネル 1 本ぶんを足したもの。
# Kindle はアドバタイズして待ち、スマホ（中継アプリ）がつないで PSM 0x0085 のチャンネルを開く。
# ペアリングはしない。チャンネルの上はただのバイト列で、proxy.py のフレームが流れる。
import struct

from gblink import H_TX, HciError, Peripheral, log, now_ms, since, u16, uuid128

PSM = 0x0085
# アドバタイズに入れる目印（スマホのアプリはこれで Kindle を見つける）
RELAY_UUID_STR = "a0f2e7c1-5b6d-4c38-9e0a-6b3d2f1c8e01"
RELAY_UUID = uuid128(RELAY_UUID_STR)

MY_CID = 0x0040
RX_MTU = 4096  # 受け取る SDU の上限
RX_MPS = 1004  # 受け取る K フレームの上限（ACL で分けて届く）
RX_CREDITS = 64  # 一度に許すフレーム数（64 x 1KB）。少ないとクレジットの返事待ちで詰まる
IDLE_SLOW_MS = 20000  # これだけ使わなければ、接続の間隔を長くする


class CocLink(Peripheral):
    def __init__(self, dev):
        Peripheral.__init__(self, dev)
        self.chan = None  # スマホ側の CID（開いていれば）
        self.tx_mtu = 23
        self.tx_mps = 23
        self.tx_credits = 0
        self.rx_used = 0  # 受け取って、まだ返していないクレジット
        self.sdu_left = 0
        self.rx = []  # 受け取ったバイト列（呼ぶ側が take() で持っていく）
        self.events = []  # "open" / "close"
        self.new_conn = False
        self.adv_interval = 160  # 100ms
        self._tx_busy = False
        self._tx_later = []

    @property
    def up(self):
        return self.chan is not None and self.conn is not None

    # ------------------------------------------------ アドバタイズ

    def setup(self):
        Peripheral.setup(self)
        if self.own_type == 0:
            # 公開アドレスのままだと、Gadgetbridge（同じアドレスを Bangle.js として登録している）が先につないでしまう。
            # 中継では、公開アドレスから決まった「固定のランダムアドレス」を使う（スマホの登録が毎回同じ相手になる）
            a = bytearray(self.addr)
            a[5] = (a[5] ^ 0x3A) | 0xC0
            a[4] ^= 0x5A
            self.addr = bytes(a)
            self.cmd(0x08, 0x005, self.addr)  # LE Set Random Address
            self.own_type = 1
            log("中継用のアドレス: %s" % ":".join("%02x" % x for x in reversed(self.addr)))
        self.name = "M5 Kindle %02x%02x" % (self.addr[1], self.addr[0])
        # LE のイベント: 既定の 5 つに、データ長の変更（6）と PHY の変更（11）を足す
        self.cmd(0x08, 0x001, struct.pack("<Q", 0x1F | 0x40 | 0x800))
        try:
            # これからの接続で、はじめから長いパケット（251 バイト）を使うように
            self.cmd(0x08, 0x024, u16(251) + u16(2120))  # LE Write Suggested Default Data Length
        except HciError as e:
            log("データ長の既定を変えられない: %s" % e)
        try:
            self.cmd(0x08, 0x031, b"\x00\x03\x03")  # LE Set Default PHY（1M か 2M。スマホから頼まれたら 2M にできるよう）
        except HciError as e:
            log("既定の PHY を決められない: %s" % e)

    def _attrs(self):
        # GAP（名前）だけ。Gadgetbridge が使う NUS は出さない
        return Peripheral._attrs(self)[:3]

    def advertise(self, on=True):
        if not on:
            self.cmd(0x08, 0x00A, b"\x00")
            return
        iv = self.adv_interval
        self.cmd(0x08, 0x006, struct.pack("<HHBBB6sBB", iv, iv, 0, self.own_type, 0, b"\x00" * 6, 7, 0))
        adv = bytes((2, 0x01, 0x06, len(RELAY_UUID) + 1, 0x07)) + RELAY_UUID
        self.cmd(0x08, 0x008, bytes((len(adv),)) + adv + b"\x00" * (31 - len(adv)))
        name = self.name.encode()[:29]
        resp = bytes((len(name) + 1, 0x09)) + name
        self.cmd(0x08, 0x009, bytes((len(resp),)) + resp + b"\x00" * (31 - len(resp)))
        self.cmd(0x08, 0x00A, b"\x01")
        log("アドバタイズ中: %s" % self.name)

    def on_disconnect(self):
        if self.chan is not None:
            self.events.append("close")
        self.chan = None
        self.rx = []
        self.sdu_left = 0
        self.need_adv = True

    def _event(self, code, p):
        Peripheral._event(self, code, p)
        if code == 0x3E and p[0] in (0x01, 0x0A) and p[1] == 0:
            self.new_conn = True
            self.conn_t = now_ms()
        elif code == 0x3E and p[0] == 0x0C:  # PHY Update Complete
            names = {1: "1M", 2: "2M", 3: "Coded"}
            log("PHY: status %02x 送り %s 受け %s" % (p[1], names.get(p[4], p[4]), names.get(p[5], p[5])))

    def kick_idle(self, ms=8000):
        """つないできたのに L2CAP を開かない相手（中継アプリ以外）は切って、アドバタイズに戻る。"""
        if self.conn is not None and self.chan is None and since(getattr(self, "conn_t", now_ms())) > ms:
            log("L2CAP を開かない相手なので切る")
            self.conn_t = now_ms()
            try:
                self.cmd(0x01, 0x006, u16(self.conn) + b"\x13", 1000)  # Disconnect
            except HciError as e:
                log("切れない: %s" % e)

    def tune(self, idle_ms):
        """使っている間は接続の間隔を 7.5ms に、IDLE_SLOW_MS 使わなければ 0.4〜0.5 秒にしてとスマホに頼む。

        短い間隔は速い（Android は 1 回の間隔に流す数が少ないので、速さは間隔にほぼ比例する）が、
        つないでいるだけで両方の電池を使う。長い間隔なら、つなぎっぱなしでもほとんど食わない。
        スマホが最初の接続パラメータを決め終わる（2.5 秒）までは頼まない。"""
        if self.conn is None or self.chan is None or since(self.conn_t) < 2500:
            return
        want = "slow" if idle_ms > IDLE_SLOW_MS else "fast"
        if want == self.iv_mode:
            return
        self.iv_mode = want
        # L2CAP の Connection Parameter Update Request: 最小・最大（×1.25ms）、遅延 0、切れ判定（×10ms）
        # 速いほうは最小・最大とも 6（7.5ms。幅をくれると Android は長いほうを選ぶ）
        if want == "fast":
            self._sig(0x12, 0x7D, u16(6) + u16(6) + u16(0) + u16(200))
            log("使い始めたので、接続の間隔を 7.5ms にしてと頼んだ")
        else:
            self._sig(0x12, 0x7D, u16(320) + u16(400) + u16(0) + u16(600))
            log("しばらく使っていないので、接続の間隔を 0.4〜0.5 秒にしてと頼んだ")

    def after_connect(self):
        """つながった直後に、速くするお願いをする（効かない機種ではエラーになるので無視）。"""
        self.new_conn = False
        self.iv_mode = None
        h = u16(self.conn)
        try:
            self.cmd(0x08, 0x022, h + u16(251) + u16(2120), 1000)  # LE Set Data Length
            r = self.cmd(0x08, 0x02F, b"", 1000)  # LE Read Maximum Data Length
            if len(r) >= 9:
                log("データ長を頼んだ（チップの上限 送り %d 受け %d）" % (
                    struct.unpack("<H", r[1:3])[0], struct.unpack("<H", r[5:7])[0]))
        except HciError as e:
            log("データ長の拡張なし: %s" % e)
        try:
            self.cmd(0x08, 0x032, h + b"\x00\x03\x03\x00\x00", 1000)  # LE Set PHY（1M か 2M）
        except HciError as e:
            log("2M PHY なし: %s" % e)

    # ------------------------------------------------ L2CAP

    def _l2cap(self, cid, p):
        if cid == MY_CID:
            return self._kframe(p)
        if cid == 0x0005 and p:
            code, ident = p[0], p[1]
            d = p[4:]
            if code == 0x13:  # Connection Parameter Update Response
                log("間隔のお願い: %s" % ("受けてもらえた" if d[:2] == b"\x00\x00" else "断られた"))
                return
            if code == 0x14:  # LE Credit Based Connection Request
                psm, scid, mtu, mps, cr = struct.unpack("<HHHHH", d[:10])
                if psm != PSM:
                    return self._sig(0x15, ident, u16(0) * 4 + u16(0x0002))
                if self.chan is not None:
                    return self._sig(0x15, ident, u16(0) * 4 + u16(0x0004))  # 空きが無い
                self.chan, self.tx_mtu, self.tx_mps, self.tx_credits = scid, mtu, mps, cr
                self.rx_used = 0
                self.sdu_left = 0
                self._sig(0x15, ident, u16(MY_CID) + u16(RX_MTU) + u16(RX_MPS) + u16(RX_CREDITS) + u16(0))
                log("L2CAP を開いた: 相手 MTU %d MPS %d クレジット %d" % (mtu, mps, cr))
                self.events.append("open")
                return
            if code == 0x16:  # Flow Control Credit
                c, n = struct.unpack("<HH", d[:4])
                if c == self.chan:
                    self.tx_credits += n
                return
            if code == 0x06:  # Disconnection Request
                dcid, scid = struct.unpack("<HH", d[:4])
                self._sig(0x07, ident, u16(dcid) + u16(scid))
                if dcid == MY_CID and self.chan is not None:
                    log("L2CAP を閉じた（スマホから）")
                    self.chan = None
                    self.events.append("close")
                return
            if code == 0x07:  # Disconnection Response
                return
            if code in (0x12, 0x17):
                return self._sig(0x01, ident, u16(0))
            if code == 0x01:  # Command Reject
                return
            return
        Peripheral._l2cap(self, cid, p)

    def send_l2cap(self, cid, payload):
        """ACL に分けて送る途中で pump した先から送りたくなったもの（クレジットの返事など）は、
        割り込ませると分けた切れ端が混ざるので、今のものを送り終えてから送る。"""
        if self._tx_busy:
            self._tx_later.append((cid, payload))
            return
        self._tx_busy = True
        try:
            Peripheral.send_l2cap(self, cid, payload)
            while self._tx_later:
                c, p = self._tx_later.pop(0)
                if self.conn is not None:
                    Peripheral.send_l2cap(self, c, p)
        finally:
            self._tx_busy = False
            if self.conn is None:
                self._tx_later = []

    def _sig(self, code, ident, data):
        self.send_l2cap(0x0005, bytes((code, ident)) + u16(len(data)) + data)

    def _kframe(self, p):
        if self.chan is None:
            return
        if self.sdu_left == 0:
            if len(p) < 2:
                return
            self.sdu_left = struct.unpack("<H", p[:2])[0]
            p = p[2:]
        self.sdu_left = max(0, self.sdu_left - len(p))
        if p:
            self.rx.append(bytes(p))
        self.rx_used += 1
        if self.rx_used >= RX_CREDITS // 4:
            n = self.rx_used
            self.rx_used = 0
            self._sig(0x16, 0x7F, u16(MY_CID) + u16(n))

    def take(self):
        """受け取ったバイト列をまとめて返す。"""
        if not self.rx:
            return b""
        d = b"".join(self.rx)
        self.rx = []
        return d

    def send(self, data):
        """チャンネルにバイト列を書く（クレジットが戻るのを待つ）。

        チャンネルが閉じていれば捨てる（閉じたことは events の "close" で proxy に伝わる）。"""
        if self.chan is None:
            return
        mv = memoryview(data)
        sdu_max = max(23, self.tx_mtu)
        while len(mv):
            sdu = mv[:sdu_max]
            mv = mv[sdu_max:]
            first = True
            off = 0
            while first or off < len(sdu):
                # K フレーム（L2CAP の頭 4 バイト込み）が ACL 1 個に収まる大きさにする。
                # MPS 251 のまま送ると 255 バイトになり、ACL 2 個（251＋4）に割れて
                # コントローラーの送り枠を倍使っていた。
                room = min(self.tx_mps, self.acl_len - 4) - (2 if first else 0)
                part = bytes(sdu[off:off + room])
                t0 = now_ms()
                waited = self.tx_credits <= 0
                while self.tx_credits <= 0 and self.chan is not None:
                    if since(t0) > 15000:
                        log("クレジットが戻らないので L2CAP を閉じる")
                        self.close_chan()
                        self.events.append("close")
                        return
                    self.pump(20)
                if waited:
                    self.stats["credit_wait_ms"] = self.stats.get("credit_wait_ms", 0) + since(t0)
                if self.chan is None:
                    return
                head = u16(len(sdu)) if first else b""
                self.send_l2cap(self.chan, head + part)
                self.tx_credits -= 1
                off += len(part)
                first = False

    def flush(self):
        pass  # BLE はその場で送っている

    def close_chan(self):
        if self.chan is not None and self.conn is not None:
            try:
                self._sig(0x06, 0x7E, u16(self.chan) + u16(MY_CID))
            except HciError:
                pass
        self.chan = None


__all__ = ["CocLink", "PSM", "RELAY_UUID_STR", "H_TX"]
