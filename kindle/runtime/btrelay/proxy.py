# Kindle 側の中継の中身: 127.0.0.1 の HTTP プロキシ（CONNECT 対応）と、スマホとの間の多重化。
# MicroPython の unix 版（ランチャーと同じもの）でも CPython でも動く。つなぐ部分（BLE など）は知らない。
#
# Kindle の curl は https_proxy=http://127.0.0.1:<port> でここにつなぐ。HTTPS は CONNECT で来るので、
# 中身（TLS）はそのままスマホへ流し、スマホが相手先と TCP でつないでバイトを右から左へ流す。
# 平文の http（http://host/path の形で来る）は、1 回目の要求の頭を書き直して（Connection: close）流す。
#
# スマホとの間の約束（フレーム）は android/relay/PROTOCOL.md。どちらの向きも
#   種類 1 バイト・番号 1 バイト・長さ 2 バイト（ビッグエンディアン）・中身
# を、切れ目の無いバイト列として流す。
import struct

try:
    import socket
except ImportError:
    import usocket as socket

try:
    import select
except ImportError:
    import uselect as select

VERSION = 1

HELLO, OPEN, OPENED, FAIL, DATA, EOF, CLOSE, ACK, PING, PONG = 1, 2, 3, 4, 5, 6, 7, 8, 9, 10
NAMES = {1: "HELLO", 2: "OPEN", 3: "OPENED", 4: "FAIL", 5: "DATA", 6: "EOF", 7: "CLOSE", 8: "ACK", 9: "PING", 10: "PONG"}

WINDOW = 128 * 1024  # 1 本あたり、相手の返事（ACK）を待たずに送ってよいバイト数（どちらの向きも同じ。Mux.kt と合わせる）
CHUNK = 2048  # DATA 1 つの中身の上限
ACK_EVERY = 16 * 1024
HEAD_MAX = 16 * 1024

POLLIN = select.POLLIN
POLLOUT = select.POLLOUT
POLLERR = getattr(select, "POLLERR", 8) | getattr(select, "POLLHUP", 16)


def frame(t, sid, payload=b""):
    return struct.pack(">BBH", t, sid, len(payload)) + payload


def _eagain(e):
    return e.args and e.args[0] in (11, 35)  # EAGAIN / EWOULDBLOCK


class Stream:
    def __init__(self, sid, sock):
        self.sid = sid
        self.sock = sock
        self.state = "head"  # head → opening → open
        self.head = b""
        self.plain = None  # 平文 http のとき、相手に送る（書き直した）頭
        self.out = b""  # curl へ書くもの
        self.tx_win = WINDOW  # スマホへまだ送ってよいバイト数
        self.unacked = 0  # curl へ書いたが、まだスマホに ACK していないバイト数
        self.local_eof = False  # curl が書き終えた（EOF を送った）
        self.remote_eof = False  # 相手先が書き終えた
        self.mask = POLLIN


class Proxy:
    """link は send(bytes)（届けるまで待つ）と up（つながっていれば True）を持つもの。

    受け取ったバイトは feed() に渡す。poll() に curl 側のソケットを足すので、呼ぶ側は
    同じ poll オブジェクトに自分のデバイスも登録して、自分のもの以外は handle() に渡す。"""

    def __init__(self, link, port, log=print, host="127.0.0.1"):
        self.link = link
        self.log = log
        self.poller = select.poll()
        self.ls = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.ls.bind(socket.getaddrinfo(host, port)[0][-1])
        self.ls.listen(8)
        self.ls.setblocking(False)
        self.poller.register(self.ls, POLLIN)
        self.streams = {}  # sid -> Stream
        self.by_sock = {}  # id(sock) / fileno -> Stream
        self.rx = b""
        self.next_sid = 1
        self.hello = None  # スマホからの HELLO の中身
        self.bytes_up = 0
        self.bytes_down = 0
        self.opened = 0

    # ------------------------------------------------ つなぐ部分から

    def link_up(self, name=""):
        self.rx = b""
        self.hello = None
        self.link.send(frame(HELLO, 0, ('{"v":%d,"name":"%s"}' % (VERSION, name)).encode()))

    def link_down(self):
        self.rx = b""
        for s in list(self.streams.values()):
            self._reply_error(s, "503 Service Unavailable", "phone link lost")
            self._drop(s)

    def feed(self, data):
        self.rx += data
        while len(self.rx) >= 4:
            t, sid, n = struct.unpack(">BBH", self.rx[:4])
            if len(self.rx) < 4 + n:
                break
            p = self.rx[4:4 + n]
            self.rx = self.rx[4 + n:]
            self._frame(t, sid, p)

    # ------------------------------------------------ poll

    def _key(self, obj):
        if isinstance(obj, int):
            return obj
        try:
            return obj.fileno()
        except AttributeError:
            return id(obj)

    def handle(self, obj, ev):
        """poll() が返した 1 件を処理する。自分のものでなければ False。"""
        if obj is self.ls or self._key(obj) == self._key(self.ls):
            self._accept()
            return True
        s = self.by_sock.get(self._key(obj))
        if s is None:
            return False
        if ev & POLLOUT:
            self._flush(s)
        if s.sid in self.streams and ev & (POLLIN | POLLERR) and not s.local_eof:
            self._read(s)
        return True

    def idle(self):
        return not self.streams

    # ------------------------------------------------ curl 側

    def _accept(self):
        try:
            c, _ = self.ls.accept()
        except OSError:
            return
        c.setblocking(False)
        sid = self._new_sid()
        if sid is None:
            c.close()
            return
        s = Stream(sid, c)
        self.streams[sid] = s
        self.by_sock[self._key(c)] = s
        self.poller.register(c, POLLIN)

    def _new_sid(self):
        for _ in range(255):
            sid = self.next_sid
            self.next_sid = sid % 255 + 1
            if sid not in self.streams:
                return sid
        return None

    def _set_mask(self, s):
        m = 0
        if s.out:
            m |= POLLOUT
        # 読むのは: 頭を読んでいる間、または開いていて窓が空いていて、まだ書き終えていない間
        if s.state == "head" or (s.state == "open" and s.tx_win > 0 and not s.local_eof) or (
                s.state == "opening" and not s.local_eof):
            m |= POLLIN
        if m == s.mask:
            return
        # 何も待たないときは外す（書き終えたソケットは POLLHUP を出し続けるので）
        if not m:
            self.poller.unregister(s.sock)
        elif not s.mask:
            self.poller.register(s.sock, m)
        else:
            self.poller.modify(s.sock, m)
        s.mask = m

    def _read(self, s):
        want = 4096 if s.state != "open" else min(CHUNK, s.tx_win)
        if want <= 0:
            self._set_mask(s)
            return
        try:
            d = s.sock.recv(want)
        except OSError as e:
            if _eagain(e):
                return
            d = None
        if d is None:  # 壊れた
            if s.state != "head":
                self.link.send(frame(CLOSE, s.sid))
            self._drop(s)
            return
        if not d:
            if s.state == "open":
                s.local_eof = True
                self.link.send(frame(EOF, s.sid))
                self._set_mask(s)
                self._maybe_done(s)
            elif s.state == "head":
                self._drop(s)
            else:  # 開いている途中で curl が書き終えた（開いたら EOF を送る）
                s.local_eof = True
                self._set_mask(s)
            return
        if s.state == "opening":  # 開くのを待つ間に届いたもの（ふつうは無い）は、開いたら送る
            s.plain = (s.plain or b"") + d
            return
        if s.state == "head":
            s.head += d
            self._parse_head(s)
            return
        if s.state == "open":
            s.tx_win -= len(d)
            self.bytes_up += len(d)
            self.link.send(frame(DATA, s.sid, d))
            self._set_mask(s)

    def _parse_head(self, s):
        i = s.head.find(b"\r\n\r\n")
        if i < 0:
            if len(s.head) > HEAD_MAX:
                self._reply_error(s, "431 Request Header Fields Too Large", "")
                self._drop(s)
            return
        head, rest = s.head[:i], s.head[i + 4:]
        lines = head.split(b"\r\n")
        parts = lines[0].split(b" ")
        if len(parts) != 3:
            self._reply_error(s, "400 Bad Request", "")
            return self._drop(s)
        method, target, ver = parts
        if method == b"CONNECT":
            hostport = target
            s.plain = rest or None  # TLS の始まりが先に届いていれば、開いたあとに送る
        else:
            if not target.startswith(b"http://"):
                self._reply_error(s, "400 Bad Request", "only absolute http:// or CONNECT")
                return self._drop(s)
            u = target[7:]
            j = u.find(b"/")
            hostport, path = (u, b"/") if j < 0 else (u[:j], u[j:])
            if b":" not in hostport.split(b"]")[-1]:
                hostport += b":80"
            keep = []
            for ln in lines[1:]:
                k = ln.split(b":", 1)[0].strip().lower()
                if k in (b"connection", b"proxy-connection", b"keep-alive", b"proxy-authorization"):
                    continue
                keep.append(ln)
            keep.append(b"Connection: close")
            s.plain = b"\r\n".join([method + b" " + path + b" " + ver] + keep) + b"\r\n\r\n" + rest
        s.head = b""
        if not self.link.up:
            self._reply_error(s, "503 Service Unavailable", "phone not connected")
            return self._drop(s)
        s.state = "opening"
        s.connect = method == b"CONNECT"
        self.opened += 1
        self.log("relay: #%d %s %s" % (s.sid, "CONNECT" if s.connect else method.decode(), hostport.decode()))
        self.link.send(frame(OPEN, s.sid, hostport))
        self._set_mask(s)

    def _reply_error(self, s, status, msg):
        if s.state not in ("head", "opening"):
            return
        body = (msg + "\n").encode() if msg else b""
        s.out += ("HTTP/1.1 %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % (status, len(body))).encode() + body
        try:
            s.sock.setblocking(True)
            s.sock.send(s.out)
        except OSError:
            pass
        s.out = b""

    def _flush(self, s):
        if s.out:
            try:
                n = s.sock.send(s.out)
            except OSError as e:
                if _eagain(e):
                    return
                if s.state != "head":
                    self.link.send(frame(CLOSE, s.sid))
                return self._drop(s)
            if n:
                s.out = s.out[n:]
                if s.state == "open":
                    s.unacked += n
            if s.unacked >= ACK_EVERY or (s.unacked and not s.out):
                self.link.send(frame(ACK, s.sid, struct.pack(">I", s.unacked)))
                s.unacked = 0
        self._set_mask(s)
        self._maybe_done(s)

    def _maybe_done(self, s):
        if s.sid not in self.streams:
            return
        if s.remote_eof and not s.out:
            # 相手先が書き終えて、curl に全部渡した → 閉じる（curl の書き残しはもう要らない）
            self.link.send(frame(CLOSE, s.sid))
            self._drop(s)

    def _drop(self, s):
        self.streams.pop(s.sid, None)
        self.by_sock.pop(self._key(s.sock), None)
        if s.mask:
            try:
                self.poller.unregister(s.sock)
            except (OSError, KeyError, ValueError):
                pass
        s.mask = 0
        try:
            s.sock.close()
        except OSError:
            pass

    # ------------------------------------------------ スマホから

    def _frame(self, t, sid, p):
        if t == HELLO:
            self.hello = p
            self.log("relay: phone says %s" % p.decode())
            return
        if t == PING:
            self.link.send(frame(PONG, sid, p))
            return
        if t == PONG:
            return
        s = self.streams.get(sid)
        if s is None:
            if t not in (CLOSE, EOF, ACK):
                self.link.send(frame(CLOSE, sid))
            return
        if t == OPENED and s.state == "opening":
            s.state = "open"
            if s.connect:
                s.out += b"HTTP/1.1 200 Connection established\r\n\r\n"
            if s.plain:
                s.tx_win -= len(s.plain)
                self.bytes_up += len(s.plain)
                for i in range(0, len(s.plain), CHUNK):
                    self.link.send(frame(DATA, s.sid, s.plain[i:i + CHUNK]))
            s.plain = None
            if s.local_eof:  # 開くのを待つ間に curl が書き終えていた
                self.link.send(frame(EOF, s.sid))
            self._flush(s)
        elif t == FAIL:
            msg = p.decode() if p else "connect failed"
            self.log("relay: #%d failed: %s" % (sid, msg))
            self._reply_error(s, "502 Bad Gateway", msg)
            self._drop(s)
        elif t == DATA:
            self.bytes_down += len(p)
            s.out += p
            self._flush(s)
        elif t == ACK and len(p) == 4:
            s.tx_win += struct.unpack(">I", p)[0]
            self._set_mask(s)
        elif t == EOF:
            s.remote_eof = True
            self._maybe_done(s)
        elif t == CLOSE:
            self._drop(s)
