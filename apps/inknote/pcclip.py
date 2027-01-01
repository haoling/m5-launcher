# PC の切り抜き（クリップボードにコピーした画像）を受け取って開き、書き込んだものを PC のクリップボードへ戻す。
#
# - PC の常駐アプリ M5PcPen（windows/pcpen・mac/pcpen）が相手。つなぐ所は kindle/runtime/pclink.py（役は note）
# - 一度「PC とつなぐ」で許可された PC があるときだけ、その PC 全部と（Windows と Mac の両方がついていれば両方と）つなぐ
# - 同じ Wi-Fi につなげない PC（Mac）とは Bluetooth で（kindle/runtime/pcble.py）。一度つないだら、次からは、Wi-Fi に PC が
#   見つからないときに自分から待つ。スマホ経由の通信（btrelay）はその間だけ休む
# - 切り抜きは、同期しない文書（DOC）に 1 枚 1 ページで足す。中身は NNN.bg.jpg と NNN.ink、どの PC の何番かは pages.json の "clip"
# - ［コピー］で線を全部送り、PC が元の大きさの絵に載せてクリップボードに入れる（PC は線を覚えておかない）
import time

import inksvg
import pclink

try:
    import pcble
except ImportError:  # 実行環境がまだ古い
    pcble = None

DOC = "PC の切り抜き"
LOCAL = ".local"  # このファイルがある文書は同期しない
KEEP = 30  # これより古い切り抜きのページは消す
BLE_WAIT = 6  # 開いてからこれだけ Wi-Fi の PC を待って、いなければ Bluetooth で待つ
ZOOM = 3  # 小さい切り抜きは、ここまで大きくして見せる（元の 1 ドット = Kindle の 3 ドット）


class PcClips:
    def __init__(self, name):
        self.name = name
        self.conf = pclink.load_conf()
        self.finder = None
        self.links = {}
        self.offer = None  # まだ開いていない、いちばん新しい切り抜き (PC の名前, 番号, 幅, 高さ)
        self.asked = None  # 絵を頼んだ切り抜き（offer と同じ形）
        self.seen = None  # 最後に頼んだ切り抜き (PC の名前, 番号)。Wi-Fi と Bluetooth の両方から知らせが来ても 1 回だけ開く
        self.ble = None
        self.hold = False  # 同期している間は、Bluetooth のチップを借りない（スマホ経由で通信しているかもしれない）
        self.t0 = time.time()
        self.events = []  # ("offer",)・("open", 切り抜き, JPEG)・("gone",)・("copied", 入ったか)
        if self.conf.get("pcs"):
            self.finder = pclink.Finder()

    def close(self):
        for k in self.links.values():
            k.drop()
        if self.ble:
            self.ble.drop()
            self.ble = None
        if self.finder:
            self.finder.close()

    def link(self, pc):
        if pc not in self.links:
            self.links[pc] = pclink.Link("note", self.name, self.finder, self.conf, pc)
        return self.links[pc]

    def on(self, pc):
        return self.way(pc) is not None

    def way(self, pc):
        """その PC へ送れる Link。Wi-Fi が使えれば Wi-Fi、なければ Bluetooth、どちらも無ければ None"""
        k = self.links.get(pc)
        if k and k.on():
            return k
        return self.ble if self.ble and self.ble.on() and self.ble.peer == pc else None

    def busy(self):
        """Bluetooth で絵が届いている途中。poll を続けて呼ぶ"""
        return self.ble is not None and self.ble.hurry

    def ble_start(self):
        if not self.ble:
            self.ble = pcble.BleLink(self.name, self.conf)

    def poll(self):
        """0.1 秒に 1 回くらい呼ぶ。起きたことの並びを返す"""
        if self.finder:
            self.finder.poll()
            for pc in self.conf.get("pcs") or ():
                if pc in self.finder.pcs:
                    self.link(pc)
        if not self.ble and self.conf.get("bt") and pcble and not self.hold and time.time() - self.t0 > BLE_WAIT and \
                not any([k.on() for k in self.links.values()]) and pcble.available():
            self.ble_start()
        for pc, k in list(self.links.items()) + ([(None, self.ble)] if self.ble else []):
            self.step(pc or k.peer, k)
        out, self.events = self.events, []
        return out

    def step(self, pc, k):
        for f in k.poll():
            if k is self.ble:
                pc = k.peer  # つながった時に分かる
            if f == "down":
                if k.state == "no" and pc in (self.conf.get("pcs") or ()):  # PC で許可が取り消されていて、断られた
                    self.conf["pcs"].remove(pc)
                    pclink.save_conf(self.conf)
                if self.asked and self.asked[0] == pc:  # 絵の途中で切れた。またつながったら頼み直す
                    self.offer, self.asked, self.seen = self.asked, None, None
            elif f == "up":
                if self.offer and self.offer[0] == pc:
                    self.events.append(("offer",))
            elif isinstance(f, tuple):
                if self.asked and self.asked[:2] == (pc, f[0]):
                    self.events.append(("open", self.asked, f[1]))
                    self.asked = None
            elif f[0] == "Q" and len(f) > 3:
                if self.seen != (pc, int(f[1])):
                    self.offer = (pc, int(f[1]), int(f[2]), int(f[3]))
                    self.events.append(("offer",))
            elif f[0] == "L" and len(f) > 2:
                if self.asked and self.asked[:2] == (pc, int(f[1])):
                    self.asked = None
                    self.events.append(("gone",))
                else:
                    self.events.append(("copied", f[2] == "1"))
        k.flush()
        if k is self.ble:
            k.hurry = self.asked is not None and self.way(self.asked[0]) is k

    def take(self, sw, sh, color):
        """offer の絵を、sw x sh に収まる大きさで頼む"""
        c, self.offer = self.offer, None
        way = self.way(c[0]) if c else None
        if not way:
            return
        k = min(ZOOM, sw / c[2], sh / c[3])
        self.asked = c
        self.seen = c[:2]
        way.send("T %d %d %d %d" % (c[1], max(1, int(c[2] * k)), max(1, int(c[3] * k)), color))
        way.flush()

    def copy(self, clip, strokes, rect):
        """線を全部送って、クリップボードに入れてもらう。rect はページの中で絵を敷いた所。送れなければ False"""
        k = self.way(clip["pc"])
        if not k:
            return False
        thin = 64 if k is self.ble else 0  # Bluetooth は遅いので、元の絵の 1 ドットも動いていない点は省く
        bx, by, bw, _bh = rect
        z = clip["w"] / bw * 8  # 切り抜きのドットの 8 倍で送る
        for col, pts in strokes:
            for rgb, al, flags in inksvg.paints(col):
                k.send("J %d %s %d %d" % (clip["id"], rgb, al, flags))
                r = 0 if flags & 4 else z / 4  # 4: 塗りだけ（線は別に送る）
                row = []
                lx = ly = None
                for j in range(0, len(pts), 3):
                    x, y = int((pts[j] - bx) * z), int((pts[j + 1] - by) * z)
                    if thin and j and j + 3 < len(pts) and (x - lx) ** 2 + (y - ly) ** 2 < thin:
                        continue
                    lx, ly = x, y
                    row.append("%d %d %d" % (x, y, pts[j + 2] * r))
                    if len(row) >= 30:
                        k.send("P " + " ".join(row))
                        row = []
                if row:
                    k.send("P " + " ".join(row))
                if len(k.out) > 200 and not k.flush():
                    return False
        k.send("U %d" % clip["id"])
        return k.flush()

    def pair(self, tap, show):
        """「PC とつなぐ」。show(題, 行の並び, 押せる行の数) で出し、tap() は押した行の番号（外なら -1、まだなら None）。つながったら PC の名前"""
        if not self.finder:
            self.finder = pclink.Finder()
        ble = pcble is not None and pcble.available()
        was = None
        pc = None
        t0 = time.time()
        while True:
            ev = self.poll()
            self.events.extend(ev)
            now = sorted(self.finder.pcs)[:6]
            if pc:
                st = self.links[pc].state
                if st == "on":
                    return pc
                if st == "old":
                    self.links.pop(pc).drop()
                    pc = was = None
                    show("M5PcPen が古い版です", ["PC で新しいものに入れ替えてください", "haoling.github.io/m5-launcher/pcpen.html"], 0)
                    time.sleep(4)
                    continue
                if st == "no" or time.time() - t0 > 120:
                    self.links.pop(pc).drop()
                    pc = None
                    was = None
                    show("許可されませんでした", ["PC の画面で「許可」を選んでください"], 0)
                    time.sleep(3)
                    continue
            rows = [n + ("（つながっています）" if self.on(n) else "") for n in now]
            if ble:
                rows.append("Bluetooth でつなぐ（同じ Wi-Fi にない Mac と）")
            page = (rows, pc)
            if page != was:
                was = page
                if pc:
                    show(pc, ["PC の画面に出た窓で、許可してください"], 0)
                elif now:
                    show("つなぐ PC を選んでください", rows, len(rows))
                else:
                    show("PC を探しています…", rows + ["同じ Wi-Fi の PC で M5PcPen を動かしてください", "haoling.github.io/m5-launcher/pcpen.html"], len(rows))
            i = tap()
            if i is None:
                continue
            if i < 0:
                if pc and not self.links[pc].on():
                    self.links.pop(pc).drop()
                return None
            if pc or i >= len(rows):
                continue
            if i == len(now):
                return self.pair_ble(tap, show)
            pc = now[i]
            t0 = time.time()
            if not self.on(pc):
                if pc in self.links:
                    self.links.pop(pc).drop()
                self.link(pc)

    def pair_ble(self, tap, show):
        """Bluetooth でつなぐ。Mac に打つ文字を出して待つ"""
        had = self.conf.get("bt")
        self.ble_start()
        was = None
        while True:
            ev = self.poll()
            self.events.extend(ev)
            k = self.ble
            if k.on():
                return k.peer
            if k.state != was:
                was = k.state
                if was == "off":
                    show("Bluetooth の用意をしています…", ["10 秒ほどかかります"], 0)
                elif was == "fail":
                    show("この Kindle では Bluetooth を使えませんでした", ["Kindle を再起動すると直ることがあります"], 0)
                else:
                    c = k.code
                    show("Mac を待っています", ["1. Mac の画面の上の、ペンの印を押して",
                                         "　「Bluetooth でもつなぐ」を押す", "2. 出た窓に、この文字を打つ",
                                         "　　" + " - ".join([c[j:j + 4] for j in range(0, 16, 4)]),
                                         "（一度打てば、次からは自動でつながります）"], 0)
            i = tap()
            if i is not None and i < 0:
                if not had or k.state == "fail":  # 前につないだことがあれば、そのまま待つ
                    k.drop()
                    self.ble = None
                return None
