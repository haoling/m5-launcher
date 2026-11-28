# Wi-Fi スキャナー: スキャンと記録
#
# 裏のスレッドで network.WLAN.scan() を繰り返し、結果を BSSID ごとに記録する。
# 画面側は update() を呼んで、新しい結果があれば取り込む。
#
# 信号強度の履歴は、AP ごとに HIST 回分を bytearray のリングに持つ。
# 値は -RSSI（1〜127）で、0 は「そのスキャンでは見えなかった」。

import time

HIST = 120  # 履歴の長さ（スキャン回数）
KEEP_MS = 5 * 60 * 1000  # これだけ見えなかった AP は忘れる（選択中は除く）
MAX_APS = 80
INTERVAL_MS = 300  # スキャンとスキャンの間の休み

# ESP-IDF の wifi_auth_mode_t
SECURITY = (
    "なし",
    "WEP",
    "WPA",
    "WPA2",
    "WPA/WPA2",
    "WPA2-EAP",
    "WPA3",
    "WPA2/WPA3",
    "WAPI",
    "OWE",
    "WPA3-EAP192",
    "WPA3-SAE-EXT",
    "WPA3-SAE-EXT混在",
    "DPP",
    "WPA3-EAP",
    "WPA2/WPA3-EAP",
)


def security_name(n):
    return SECURITY[n] if 0 <= n < len(SECURITY) else "不明(%d)" % n


def freq(ch):
    if ch == 14:
        return 2484
    if 1 <= ch <= 13:
        return 2407 + 5 * ch
    return 0


def quality(rssi):
    """RSSI を 0〜100% のおおよその品質にする。"""
    return max(0, min(100, 2 * (rssi + 100)))


def bars(rssi):
    """電波の強さを 0〜4 本で表す。"""
    if rssi >= -55:
        return 4
    if rssi >= -67:
        return 3
    if rssi >= -75:
        return 2
    if rssi >= -85:
        return 1
    return 0


def mac(b):
    return ":".join("%02X" % x for x in b)


def _decode(raw):
    try:
        return raw.decode("utf-8")
    except Exception:  # noqa: BLE001  UTF-8 でない SSID
        return "".join(chr(c) if 0x20 <= c < 0x7F else "?" for c in raw)


class AP:
    def __init__(self, bssid, now):
        self.bssid = bssid
        self.ssid = ""
        self.hidden = False
        self.ch = 0
        self.rssi = -100
        self.sec = 0
        self.first = now
        self.last = now
        self.seen = False  # 直近のスキャンで見えたか
        self.hist = bytearray(HIST)
        self.n = 0
        self.total = 0
        self.min = 0
        self.max = -127
        self.color = 0  # 画面側が使う色の番号
        for x in bssid:
            self.color = (self.color * 31 + x) & 0xFFFF

    def name(self):
        return self.ssid if self.ssid else "(非公開)"

    def avg(self):
        return self.total // self.n if self.n else self.rssi

    def local_mac(self):
        """ローカル管理（ランダム化など）の MAC か。"""
        return bool(self.bssid[0] & 0x02)


class Scanner:
    def __init__(self):
        import network

        self.wlan = network.WLAN(network.STA_IF)
        self.wlan.active(True)
        self.aps = {}  # bssid(bytes) -> AP
        self.count = 0  # 取り込んだスキャンの回数
        self.times = [0] * HIST  # 各スキャンの時刻（ticks_ms）
        self.selected = None  # 選択中の BSSID（消さずに残す）
        self.busy = False
        self.error = None
        self._result = None
        self._lock = None
        self._threaded = False
        try:
            import _thread

            self._lock = _thread.allocate_lock()
            _thread.start_new_thread(self._loop, ())
            self._threaded = True
        except Exception as e:  # noqa: BLE001  スレッドが使えなければ同期で回す
            print("wifiscan: no thread:", e)
        self._next = time.ticks_ms()

    # ------------------------------------------------------------ スキャン

    def _scan_once(self):
        self.busy = True
        try:
            res = self.wlan.scan()
            self.error = None
        except OSError as e:
            # 接続処理の途中だとスキャンできないので、切ってからやり直す
            self.error = str(e)
            try:
                self.wlan.disconnect()
                res = self.wlan.scan()
                self.error = None
            except OSError as e2:
                self.error = str(e2)
                res = None
        finally:
            self.busy = False
        return res

    def _loop(self):
        while True:
            res = self._scan_once()
            if res is not None:
                with self._lock:
                    self._result = (res, time.ticks_ms())
            time.sleep_ms(INTERVAL_MS if res is not None else 2000)

    def update(self):
        """新しいスキャン結果があれば取り込んで True を返す。"""
        if self._threaded:
            with self._lock:
                got = self._result
                self._result = None
        else:
            if time.ticks_diff(time.ticks_ms(), self._next) < 0:
                return False
            res = self._scan_once()
            self._next = time.ticks_add(time.ticks_ms(), INTERVAL_MS)
            got = (res, time.ticks_ms()) if res is not None else None
        if got is None:
            return False
        self._merge(*got)
        return True

    def _merge(self, res, now):
        slot = self.count % HIST
        self.times[slot] = now
        found = {}
        for r in res:
            ssid, bssid, ch, rssi, sec, hidden = r[:6]
            bssid = bytes(bssid)
            prev = found.get(bssid)
            if prev is None or rssi > prev[3]:
                found[bssid] = (ssid, bssid, ch, rssi, sec, hidden)
        for bssid, (ssid, _, ch, rssi, sec, hidden) in found.items():
            ap = self.aps.get(bssid)
            if ap is None:
                ap = AP(bssid, now)
                self.aps[bssid] = ap
            name = _decode(ssid) if ssid else ""
            if name or not ap.ssid:
                ap.ssid = name
            ap.hidden = bool(hidden) or not ssid
            ap.ch = ch
            ap.rssi = rssi
            ap.sec = sec
            ap.last = now
            ap.n += 1
            ap.total += rssi
            ap.min = min(ap.min, rssi) if ap.n > 1 else rssi
            ap.max = max(ap.max, rssi)
        drop = []
        for bssid, ap in self.aps.items():
            ap.seen = bssid in found
            ap.hist[slot] = max(1, min(127, -ap.rssi)) if ap.seen else 0
            if (
                not ap.seen
                and bssid != self.selected
                and time.ticks_diff(now, ap.last) > KEEP_MS
            ):
                drop.append(bssid)
        for bssid in drop:
            del self.aps[bssid]
        if len(self.aps) > MAX_APS:  # 多すぎるときは、見えていない・弱いものから忘れる
            rest = sorted(self.aps.values(), key=lambda a: (a.seen, a.rssi))
            for ap in rest[: len(self.aps) - MAX_APS]:
                if ap.bssid != self.selected:
                    del self.aps[ap.bssid]
        self.count += 1

    # ------------------------------------------------------------ 集計

    def sorted_aps(self):
        """見えているものを強い順に、その後ろに見えなくなったものを並べる。"""
        return sorted(self.aps.values(), key=lambda a: (not a.seen, -a.rssi, a.ssid))

    def visible(self):
        return [a for a in self.aps.values() if a.seen]

    def channels(self):
        """チャンネル 1〜14 ごとの (AP の数, 混雑度) のリスト。添字 0 は使わない。

        混雑度は、そのチャンネルに重なる AP（中心から ±4ch）の強さを、
        離れるほど軽くして足したもの。
        """
        stats = [[0, 0] for _ in range(15)]
        for ap in self.visible():
            if not 1 <= ap.ch <= 14:
                continue
            stats[ap.ch][0] += 1
            power = ap.rssi + 100
            if power <= 0:
                continue
            for c in range(max(1, ap.ch - 4), min(14, ap.ch + 4) + 1):
                stats[c][1] += power * (5 - abs(c - ap.ch)) // 5
        return stats

    def recommend(self):
        """重ならない 1 / 6 / 11 のうち、いちばん空いているチャンネル。"""
        stats = self.channels()
        return min((1, 6, 11), key=lambda c: stats[c][1])

    def neighbors(self, ap):
        """(同じチャンネルの AP の数, 重なる AP の数, 同じ SSID の AP の数)。自分は数えない。"""
        same = over = ssid = 0
        for o in self.visible():
            if o is ap:
                continue
            if o.ch == ap.ch:
                same += 1
            if abs(o.ch - ap.ch) <= 4:
                over += 1
            if ap.ssid and o.ssid == ap.ssid:
                ssid += 1
        return same, over, ssid

    def history(self, ap):
        """古い順に (経過 ms, RSSI か None) を返す。経過は最新のスキャンからの ms。"""
        n = min(self.count, HIST)
        if not n:
            return []
        latest = self.times[(self.count - 1) % HIST]
        out = []
        for i in range(self.count - n, self.count):
            slot = i % HIST
            v = ap.hist[slot]
            out.append((time.ticks_diff(latest, self.times[slot]), -v if v else None))
        return out
