# PC の切り抜き（クリップボードにコピーした画像）を受け取って開き、書き込んだものを PC のクリップボードへ戻す。
#
# - PC の常駐アプリ M5PcPen（windows/pcpen・mac/pcpen）が相手。つなぐ所は kindle/runtime/pclink.py（役は note）
# - 一度「PC とつなぐ」で許可された PC があるときだけ、その PC 全部と（Windows と Mac の両方がついていれば両方と）つなぐ
# - 切り抜きは、同期しない文書（DOC）に 1 枚 1 ページで足す。中身は NNN.bg.jpg と NNN.ink、どの PC の何番かは pages.json の "clip"
# - ［コピー］で線を全部送り、PC が元の大きさの絵に載せてクリップボードに入れる（PC は線を覚えておかない）
import time

import inksvg
import pclink

DOC = "PC の切り抜き"
LOCAL = ".local"  # このファイルがある文書は同期しない
KEEP = 30  # これより古い切り抜きのページは消す
ZOOM = 3  # 小さい切り抜きは、ここまで大きくして見せる（元の 1 ドット = Kindle の 3 ドット）


class PcClips:
    def __init__(self, name):
        self.name = name
        self.conf = pclink.load_conf()
        self.finder = None
        self.links = {}
        self.offer = None  # まだ開いていない、いちばん新しい切り抜き (PC の名前, 番号, 幅, 高さ)
        self.asked = None  # 絵を頼んだ切り抜き（offer と同じ形）
        self.events = []  # ("offer",)・("open", 切り抜き, JPEG)・("gone",)・("copied", 入ったか)
        if self.conf.get("pcs"):
            self.finder = pclink.Finder()

    def close(self):
        for k in self.links.values():
            k.drop()
        if self.finder:
            self.finder.close()

    def link(self, pc):
        if pc not in self.links:
            self.links[pc] = pclink.Link("note", self.name, self.finder, self.conf, pc)
        return self.links[pc]

    def on(self, pc):
        return pc in self.links and self.links[pc].on()

    def poll(self):
        """0.1 秒に 1 回くらい呼ぶ。起きたことの並びを返す"""
        if not self.finder:
            return ()
        self.finder.poll()
        for pc in self.conf.get("pcs") or ():
            if pc in self.finder.pcs:
                self.link(pc)
        for pc, k in self.links.items():
            for f in k.poll():
                if f == "down":
                    if k.state == "no" and pc in (self.conf.get("pcs") or ()):  # PC で許可が取り消されていて、断られた
                        self.conf["pcs"].remove(pc)
                        pclink.save_conf(self.conf)
                    if self.asked and self.asked[0] == pc:
                        self.asked = None
                elif isinstance(f, tuple):
                    if self.asked and self.asked[:2] == (pc, f[0]):
                        self.events.append(("open", self.asked, f[1]))
                        self.asked = None
                elif f[0] == "Q" and len(f) > 3:
                    self.offer = (pc, int(f[1]), int(f[2]), int(f[3]))
                    self.events.append(("offer",))
                elif f[0] == "L" and len(f) > 2:
                    if self.asked and self.asked[:2] == (pc, int(f[1])):
                        self.asked = None
                        self.events.append(("gone",))
                    else:
                        self.events.append(("copied", f[2] == "1"))
            k.flush()
        out, self.events = self.events, []
        return out

    def take(self, sw, sh, color):
        """offer の絵を、sw x sh に収まる大きさで頼む"""
        c, self.offer = self.offer, None
        if not c or not self.on(c[0]):
            return
        k = min(ZOOM, sw / c[2], sh / c[3])
        self.asked = c
        self.links[c[0]].send("T %d %d %d %d" % (c[1], max(1, int(c[2] * k)), max(1, int(c[3] * k)), color))
        self.links[c[0]].flush()

    def copy(self, clip, strokes, rect):
        """線を全部送って、クリップボードに入れてもらう。rect はページの中で絵を敷いた所。送れなければ False"""
        k = self.links.get(clip["pc"])
        if not k or not k.on():
            return False
        bx, by, bw, _bh = rect
        z = clip["w"] / bw * 8  # 切り抜きのドットの 8 倍で送る
        for col, pts in strokes:
            for rgb, al, flags in inksvg.paints(col):
                k.send("J %d %s %d %d" % (clip["id"], rgb, al, flags))
                r = 0 if flags & 4 else z / 4  # 4: 塗りだけ（線は別に送る）
                for i in range(0, len(pts), 90):
                    p = pts[i:i + 90]
                    k.send("P " + " ".join(["%d %d %d" % ((p[j] - bx) * z, (p[j + 1] - by) * z, p[j + 2] * r) for j in range(0, len(p), 3)]))
                if len(k.out) > 200 and not k.flush():
                    return False
        k.send("U %d" % clip["id"])
        return k.flush()

    def pair(self, tap, show):
        """「PC とつなぐ」。show(題, 行の並び, 押せる行の数) で出し、tap() は押した行の番号（外なら -1、まだなら None）。つながったら PC の名前"""
        if not self.finder:
            self.finder = pclink.Finder()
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
            page = (now, pc)
            if page != was:
                was = page
                if pc:
                    show(pc, ["PC の画面に出た窓で、許可してください"], 0)
                elif now:
                    show("つなぐ PC を選んでください", [n + ("（つながっています）" if self.on(n) else "") for n in now], len(now))
                else:
                    show("PC を探しています…", ["同じ Wi-Fi の PC で M5PcPen を動かしてください", "haoling.github.io/m5-launcher/pcpen.html"], 0)
            i = tap()
            if i is None:
                continue
            if i < 0:
                if pc and not self.links[pc].on():
                    self.links.pop(pc).drop()
                return None
            if not pc and i < len(now):
                pc = now[i]
                t0 = time.time()
                if not self.on(pc):
                    if pc in self.links:
                        self.links.pop(pc).drop()
                    self.link(pc)
