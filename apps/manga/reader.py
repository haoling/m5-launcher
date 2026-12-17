# マンガ: 読む画面（画面いっぱい 1264x1680）
#
# 論理座標を 632x840 にして（M5.set_logical、1 ドット = 画面の 2 ドット）、ページ画像を画面いっぱいに描く。
# 右開きなので、画面の左 1/3 を触ると次のページ、右 1/3 で前のページ、真ん中でメニュー。
# ページ送りボタンは下が次、上が前（さかさまに持つと入れ替わる。M5.py のまま）。
#
# 見開き（横長の画像）は、右半分 → 左半分の 2 回に分けて縦向きで出し（設定で切れる）、
# 画面の下に見開き全体のサムネイルを出す。サムネイルを触ると、横向きの全画面で見開きを出す。
# 見開きは幅 1264 だと半分が粗いので、裏で幅 2528 に取り直す（先読みの後）。
# 裏の取得は 1 本の curl に数枚まとめて順に（接続を使い回す）。かかった時間は /tmp/m5manga/timing.log。
# ページは /tmp（メモリ）に置く。/mnt/us は読むだけで 1 枚 0.3〜3.5 秒かかった。見開きの高解像度は NNNN.hi.jpg に別に置き、
# サムネイルは軽い元の幅のほうから描く。まだ届いていないページへめくったときは待たずに「読み込み中」の白い紙を出し、届いたら描く。
# 展開は libjpeg-turbo（_lcd.jpg_*。C のメモリに持つ）。手が空いたら次のページを先に展開しておき、めくったらすぐ出す。
#
# 位置は (ページ, 側)。側は 0 = 1 枚全体、1 = 見開きの右半分、2 = 左半分。

import struct
import time

import M5
from launcher import gfx

import store
import ub
import ui

try:
    import _lcd

    FAST = hasattr(_lcd, "jpg_load")  # libjpeg-turbo の展開（kindle/cmodules/kindle/lcd.cpp の jpg_*）
except ImportError:
    _lcd = None
    FAST = False

W, H = 632, 840  # 論理座標
PW, PH = 1264, 1680  # 画面のドット
K = PW / W  # 論理座標 1 = 画面 2 ドット
THUMB_W = 420  # 見開きのサムネイルの幅（画面のドット）
SAVE_AFTER_MS = 10000  # ページを移ってからこれだけ止まったら、しおりをサーバへ送る


PAGES = ub.TMP + "/pages"  # ページ画像の置き場（/tmp はメモリなので速い）
PAGES_MAX = 16 * 1024 * 1024  # /tmp に置くページの合計の上限


def _mkdirs(p):
    import os

    path = ""
    for part in p.strip("/").split("/"):
        path += "/" + part
        try:
            os.mkdir(path)
        except OSError:
            pass


def _trim_pages(d, near=0):
    """/tmp のページが増えすぎたら、今のページから遠いものから消す。ほかの巻のページは先に消す。"""
    import os

    files = []
    total = 0
    try:
        for bd in os.listdir(PAGES):
            full = PAGES + "/" + bd
            for name in os.listdir(full):
                try:
                    size = os.stat(full + "/" + name)[6]
                except OSError:
                    continue
                total += size
                if full != d:
                    dist = 1 << 30
                elif name[:4].isdigit():
                    dist = abs(int(name[:4]) - near)
                else:
                    dist = 0
                files.append((dist, full + "/" + name, size))
    except OSError:
        return
    if total <= PAGES_MAX:
        return
    files.sort(reverse=True)
    for dist, path, size in files:
        if total <= PAGES_MAX or dist <= 3:
            break
        try:
            os.remove(path)
            total -= size
        except OSError:
            pass


_logf = None


def log(msg):
    """どこで時間がかかっているかを /tmp/m5manga/timing.log に残す（実機で cat して見る）。"""
    global _logf
    try:
        if _logf is None:
            _logf = open(ub.TMP + "/timing.log", "a")
        _logf.write("%d %s\n" % (time.ticks_ms(), msg))
        _logf.flush()
    except OSError:
        pass


def jpeg_size(data):
    """JPEG の (幅, 高さ)。分からなければ (0, 0)。"""
    if data[:2] != b"\xff\xd8":
        return 0, 0
    i, n = 2, len(data)
    while i + 9 < n:
        if data[i] != 0xFF:
            i += 1
            continue
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        (seg,) = struct.unpack(">H", data[i + 2 : i + 4])
        if m in (0xC0, 0xC1, 0xC2, 0xC3):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return w, h
        i += 2 + seg
    return 0, 0


def enter():
    """読む画面の大きさにする。"""
    M5.set_logical(W, H)
    M5.Lcd.setRotation(0)
    ui.reset()


def leave():
    """一覧の大きさ（540x960）に戻す。"""
    M5.set_logical(540, 960)
    M5.Lcd.setRotation(0)
    ui.reset()


class Reader:
    def __init__(self, bid, page, side, online=True):
        self.bid = bid
        self.b = store.book(bid)
        self.n = max(1, self.b.get("n") or 1)
        self.page = min(max(0, page), self.n - 1)
        self.side = side
        self.online = online
        self.dims = {}  # ページ → (幅, 高さ)
        self.queue = []  # 裏で取る予定 [(ページ, 幅, ファイル, やり直した回数)]（先頭から）
        self.batch = None  # 裏で走っている curl: {"w": 結果のファイル, "jobs": [...], "seen": 読んだ行数}
        self._bn = 0
        self.hi_asked = set()
        self.unsaved = None  # 端末の記録をまだ書いていない（めくった時刻）
        self.turns = 0
        self.moved_at = None  # しおりを送っていない移動の時刻
        self.put_done = None  # 裏で送ったしおりの結果のファイル
        self.thumb = None  # サムネイルの矩形（論理座標）
        self.waiting = False  # 今のページが届くのを待っている（白い紙を出している）
        self.came_back = False  # 前へめくって来た（見開きなら左半分から出す）
        self.urgent = None  # 今のページだけを急いで取っている curl のファイル
        self.dir = PAGES + "/" + bid
        self.drawn_at = time.ticks_ms()
        if FAST:
            _lcd.jpg_clear()  # 鍵（ページ番号）が巻ごとなので、前の巻のものは捨てる
        _mkdirs(self.dir)
        _trim_pages(self.dir)

    # ------------------------------------------------------------ ページの用意

    def _path(self, n):
        return "%s/%04d.jpg" % (self.dir, n)

    def _hipath(self, n):
        return "%s/%04d.hi.jpg" % (self.dir, n)

    def have(self, n):
        return store.exists(self._path(n))

    def _load(self, n):
        """ページ n の中身。無ければ取ってくるまで待つ（裏で取っている途中なら、それを待つ）。"""
        p = self._path(n)
        if not store.exists(p):
            if not self.online:
                raise OSError("このページはまだ取ってきていません（オフライン）")
            self._loading(n)
            t0 = time.ticks_ms()
            while (self._in_batch(p) or self.urgent == p) and time.ticks_diff(time.ticks_ms(), t0) < 90000:
                # 二重に落とすと両方遅くなるので、裏の curl が持ってくるのを待つ
                time.sleep_ms(100)
                self._poll_batch()
                self._poll_urgent()
            if not store.exists(p):
                self.queue = [q for q in self.queue if q[2] != p]
                ub.fetch_page(self.bid, n, p)
            log("wait p%d %dms" % (n + 1, time.ticks_diff(time.ticks_ms(), t0)))
        data = store.read_bytes(p)
        self.dims[n] = jpeg_size(data)
        return data

    def _size(self, n):
        """ページ n の大きさ（取ってきていなければ取ってくる）。"""
        if n not in self.dims:
            p = self._path(n)
            if store.exists(p):
                with open(p, "rb") as f:
                    head = f.read(4096)
                d = jpeg_size(head)
                if d == (0, 0):
                    self._load(n)
                else:
                    self.dims[n] = d
            else:
                self._load(n)
        return self.dims.get(n, (0, 0))

    def is_spread(self, n):
        w, h = self._size(n)
        return w > h > 0

    def _split(self, n):
        return store.setting("split") and self.is_spread(n)

    def _split_known(self, n):
        """届いているページなら見開きか、届いていなければ False（待たない）。"""
        return self.have(n) and self._split(n)

    def _loading(self, n):
        """取ってくる間、上に「読み込み中」を出す。"""
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        f = ui.font(24)
        text = "読み込み中  %d / %d" % (n + 1, self.n)
        tw = lcd.textWidth(text) + 48
        th = gfx.font_h(f) + 24
        x = (W - tw) // 2
        lcd.fillRoundRect(x, 12, tw, th, 8, 0x000000)
        lcd.setTextColor(0xFFFFFF, 0x000000)
        lcd.drawCenterString(text, W // 2, 12 + (th - gfx.font_h(f)) // 2)
        lcd.display()

    def _placeholder(self):
        """まだ届いていないページの代わりの白い紙。"""
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        f = ui.font(24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        lcd.drawCenterString("読み込み中", W // 2, H // 2 - gfx.font_h(f) - 8)
        lcd.drawCenterString("%d / %d" % (self.page + 1, self.n), W // 2, H // 2 + 8)
        lcd._depth = 0
        lcd._show(False)
        self.thumb = None

    def _want_now(self, n):
        """ページ n を急いで取る（裏の curl に入っていなければ、別にもう 1 本走らせる）。"""
        p = self._path(n)
        if store.exists(p) or self._in_batch(p) or self.urgent is not None or not self.online:
            return  # 急ぎの curl は 1 本だけ（連打で何本も走らせない）。終わったら poll が今のページで呼び直す
        self.queue = [q for q in self.queue if q[2] != p]
        try:
            ub.fetch_page_bg(self.bid, n, p)
            self.urgent = p
        except OSError as e:
            print("manga: urgent", e)

    def _poll_urgent(self):
        import os

        p = self.urgent
        if p is None:
            return
        if store.exists(p):
            self.urgent = None
        elif store.exists(p + ".err"):
            os.remove(p + ".err")
            self.urgent = None

    # 裏の取得は 1 本の curl に数枚ずつまとめる（同時に何本も走らせると、TLS のやり取りで CPU も回線も取り合う）

    BATCH = 3

    def _in_batch(self, p):
        return self.batch is not None and any(j[2] == p for j in self.batch["jobs"][self.batch["seen"]:])

    def _fetch_bg(self, n, width=ub.WIDTH, path=None, front=False):
        p = path or self._path(n)
        if store.exists(p) or self._in_batch(p) or any(q[2] == p for q in self.queue):
            return
        if front:
            self.queue.insert(0, (n, width, p, 0))
        else:
            self.queue.append((n, width, p, 0))

    def _pump(self):
        if self.batch is not None or not self.queue or not self.online:
            return
        jobs = []
        while self.queue and len(jobs) < self.BATCH:
            j = self.queue.pop(0)
            if not store.exists(j[2]):
                jobs.append(j)
        if not jobs:
            return
        self._bn += 1
        w = "%s/batch%d" % (ub.TMP, self._bn % 4)
        try:
            ub.fetch_pages_bg(self.bid, [(j[0], j[1], j[2] + ".btmp") for j in jobs], w)
        except OSError as e:
            print("manga: batch", e)
            return
        self.batch = {"w": w, "jobs": jobs, "seen": 0, "t": time.ticks_ms()}

    def _poll_batch(self):
        """裏の curl の進み具合を見る。今のページが高い解像度に替わったら True。"""
        import os

        bt = self.batch
        if bt is None:
            return False
        try:
            with open(bt["w"]) as f:
                lines = f.read().split("\n")
        except OSError:
            return False
        redraw = False
        relog = False
        done = "end" in lines
        lines = [ln for ln in lines if ln[:3].isdigit()]
        while bt["seen"] < len(bt["jobs"]) and (bt["seen"] < len(lines) or done):
            n, width, p, tries = bt["jobs"][bt["seen"]]
            r = lines[bt["seen"]].split(" ", 1) if bt["seen"] < len(lines) else ["0", ""]
            bt["seen"] += 1
            ok = r[0] == "200" and len(r) > 1 and r[1].lower().startswith("image/jpeg")
            if ok:
                try:
                    os.rename(p + ".btmp", p)  # 急ぎの取得（.tmp）と名前が重ならないように .btmp
                except OSError:
                    pass  # 急ぎの取得のほうが先に置いた
                log("got p%d w%d" % (n + 1, width))
                if p.endswith(".hi.jpg") and n == self.page and self.side:
                    redraw = True
            else:
                try:
                    os.remove(p + ".btmp")
                except OSError:
                    pass
                if tries < 1 and r[0] != "0":
                    relog = True  # ログイン切れ（ダミーの PNG が返る）かもしれない
                    self.queue.insert(0, (n, width, p, tries + 1))
        if done:
            self.batch = None
            log("batch %dms" % time.ticks_diff(time.ticks_ms(), bt["t"]))
            if relog:
                try:
                    ub.relogin()
                except OSError:
                    pass
            self._pump()
        return redraw

    def prefetch(self):
        """今のページの先（と 1 つ前）を、近い順に裏で取る。見開きの高い解像度は後回し。"""
        if not self.online:
            return
        hi = [q for q in self.queue if q[2].endswith(".hi.jpg")]
        self.queue = []
        for k in (self.page + 1, self.page + 2, self.page + 3, self.page + 4, self.page + 5, self.page - 1):
            if 0 <= k < self.n:
                self._fetch_bg(k)
        self.queue += [q for q in hi if abs(q[0] - self.page) <= 2]
        self._pump()
        _trim_pages(self.dir, self.page)

    def _want_hi(self, n):
        """見開きを幅 2528 で取り直す（まだなら。先読みの後）。"""
        w, h = self.dims.get(n, (0, 0))
        if self.online and w > h > 0 and w < ub.WIDTH * 2 - 8 and n not in self.hi_asked:
            self.hi_asked.add(n)  # 元の幅が 2528 より小さいと、取り直しても幅は増えない。1 回だけ
            self._fetch_bg(n, ub.WIDTH * 2, self._hipath(n))
            self._pump()

    def poll(self):
        """裏の取得・しおりの送信を見る。今のページが取り直せたら True。"""
        redraw = self._poll_batch()
        self._poll_urgent()
        if self.waiting:
            if self.have(self.page):
                redraw = True
            else:
                self._want_now(self.page)
        if not redraw:
            self._predecode()
        if self.unsaved is not None and time.ticks_diff(time.ticks_ms(), self.unsaved) > 3000:
            self.save_now()
        if self.put_done and store.exists(self.put_done):
            with open(self.put_done) as f:
                code = f.read().strip()
            import os

            os.remove(self.put_done)
            self.put_done = None
            if code not in ("200", "201", "204"):
                self.b["dirty"] = True
                store.save()
        if self.moved_at is not None and time.ticks_diff(time.ticks_ms(), self.moved_at) > SAVE_AFTER_MS:
            self.push_bg()
        return redraw

    # ------------------------------------------------------------ 描く

    def _img(self, data, x, y, w, h, off_x, sc):
        """画面のドットで指定して描く（論理座標に直す）。"""
        M5.Lcd.drawImage(data, int(x / K), int(y / K), int(w / K) + 1, int(h / K) + 1, int(off_x / K), 0, sc / K, sc / K)

    # 展開したものの鍵: ページ * 4 + (0 元の幅 / 1 見開きの高解像度 / 2 サムネイル)

    def _jpg(self, n, v):
        """ページ n を展開したもの (幅, 高さ, 元の幅, 元の高さ)。展開してなければ、ファイルを読んで展開する。"""
        key = n * 4 + v
        r = _lcd.jpg_has(key)
        if r:
            return r
        data = store.read_bytes(self._hipath(n) if v == 1 else self._path(n))
        r = _lcd.jpg_load(key, data, THUMB_W if v == 2 else 0, 0)
        if v != 1:
            self.dims.setdefault(n, (r[2], r[3]))
        return r

    def _predecode(self):
        """手が空いているうちに、次に出しそうなページを展開しておく（1 回に 1 つ）。"""
        if not FAST or self.waiting or time.ticks_diff(time.ticks_ms(), self.drawn_at) < 300:
            return
        order = (self.page - 1, self.page + 1) if self.came_back else (self.page + 1, self.page - 1)
        for n in order:
            if not (0 <= n < self.n) or not self.have(n):
                continue
            want = [0]
            if self._split(n):
                want = [2, 1] if store.exists(self._hipath(n)) else [2, 0]
            for v in want:
                if not _lcd.jpg_has(n * 4 + v):
                    t0 = time.ticks_ms()
                    try:
                        self._jpg(n, v)
                    except (OSError, MemoryError) as e:
                        print("manga: predecode", e)
                        return
                    log("pre p%d v%d %dms" % (n + 1, v, time.ticks_diff(time.ticks_ms(), t0)))
                    return

    def draw(self, flash=False):
        """今のページを描く。まだ届いていなければ白い紙を出して戻る（届いたら poll が知らせる）。"""
        lcd = M5.Lcd
        if not self.have(self.page) and self.online:
            self._placeholder()  # めくるたびにページ番号を出し直す（軽い）
            self.waiting = True
            self._want_now(self.page)
            return
        if self.waiting:
            self.waiting = False
            # 届いてみたら見開きだった: 右（前へめくって来たなら左）から。見開きでなかったら 1 枚
            if self.side == 0 and self._split(self.page):
                self.side = 2 if self.came_back else 1
            elif self.side and not self._split(self.page):
                self.side = 0
        if FAST and self.have(self.page):
            self._draw_fast(flash)
            return
        t0 = time.ticks_ms()
        low = self._load(self.page)
        iw, ih = self.dims[self.page]
        data, dw0 = low, iw
        if self.side and store.exists(self._hipath(self.page)):
            data = store.read_bytes(self._hipath(self.page))
            dw0 = jpeg_size(data)[0] or iw
        t1 = time.ticks_ms()
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        self.thumb = None
        if iw <= 0 or ih <= 0:
            lcd.drawImage(low, 0, 0, W, H, 0, 0, 0.0, 0.0)
        elif self.side == 0:
            sc = min(PW / iw, PH / ih)
            dw, dh = iw * sc, ih * sc
            self._img(low, (PW - dw) / 2, (PH - dh) / 2, dw, dh, 0, sc)
        else:
            k = dw0 / iw  # 高解像度なら 2
            hw = iw / 2
            sc = min(PW / hw, PH / ih)
            dw, dh = hw * sc, ih * sc
            off = dw if self.side == 1 else 0  # 右半分は、画像の右側から描く
            self._img(data, (PW - dw) / 2, (PH - dh) / 2, dw, dh, off, sc / k)
        if self.side:
            self._draw_thumb(low, iw, ih)  # サムネイルは軽い元の幅のほうから
        lcd._depth = 0
        t2 = time.ticks_ms()
        lcd._show(flash)
        log("draw p%d side%d load %dms decode %dms show %dms" % (self.page + 1, self.side, time.ticks_diff(t1, t0), time.ticks_diff(t2, t1), time.ticks_diff(time.ticks_ms(), t2)))
        if self.side:
            self._want_hi(self.page)

    def _draw_fast(self, flash):
        lcd = M5.Lcd
        t0 = time.ticks_ms()
        n = self.page
        hi = self.side and store.exists(self._hipath(n))
        main = self._jpg(n, 1 if hi else 0)
        thumb = self._jpg(n, 2) if self.side else None
        t1 = time.ticks_ms()
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        self.thumb = None
        ow, oh = main[2], main[3]
        if self.side == 0:
            sc = min(PW / ow, PH / oh)
            dw, dh = int(ow * sc), int(oh * sc)
            _lcd.jpg_draw(n * 4, 0, 0, ow, oh, (PW - dw) // 2, (PH - dh) // 2, dw, dh)
        else:
            hw = ow / 2
            sc = min(PW / hw, PH / oh)
            dw, dh = int(hw * sc), int(oh * sc)
            sx = hw if self.side == 1 else 0  # 右半分は画像の右側
            _lcd.jpg_draw(n * 4 + (1 if hi else 0), sx, 0, hw, oh, (PW - dw) // 2, (PH - dh) // 2, dw, dh)
            self._draw_thumb(None, thumb[2], thumb[3])
        lcd._depth = 0
        t2 = time.ticks_ms()
        lcd._show(flash)
        self.drawn_at = time.ticks_ms()
        log("draw p%d side%d decode %dms paint %dms show %dms" % (n + 1, self.side, time.ticks_diff(t1, t0), time.ticks_diff(t2, t1), time.ticks_diff(self.drawn_at, t2)))
        if self.side:
            self._want_hi(n)

    def _draw_thumb(self, data, iw, ih):
        lcd = M5.Lcd
        ts = THUMB_W / iw
        tw, th = THUMB_W, ih * ts
        tx = (PW - tw) / 2
        ty = PH - th - 24
        b = 6  # 枠
        x0, y0 = int((tx - b) / K), int((ty - b) / K)
        w0, h0 = int((tw + b * 2) / K) + 1, int((th + b * 2) / K) + 1
        lcd.fillRect(x0, y0, w0, h0, 0xFFFFFF)
        lcd.drawRect(x0, y0, w0, h0, 0x000000)
        if data is None:  # libjpeg-turbo で展開したもの
            _lcd.jpg_draw(self.page * 4 + 2, 0, 0, iw, ih, int(tx), int(ty), int(tw), int(th))
        else:
            self._img(data, tx, ty, tw, th, 0, ts)
        # 今出している側に枠
        hx = tx + (tw / 2 if self.side == 1 else 0)
        lcd.drawRect(int(hx / K), int(ty / K), int(tw / 2 / K), int(th / K), 0x000000)
        lcd.drawRect(int(hx / K) + 1, int(ty / K) + 1, int(tw / 2 / K) - 2, int(th / K) - 2, 0x000000)
        self.thumb = (x0, y0, w0, h0)

    def landscape(self):
        """見開き全体を横向きで出す。何か触るかボタンで戻る。"""
        lcd = M5.Lcd
        data = self._load(self.page)
        iw, ih = self.dims[self.page]
        lcd.setRotation(1)
        ui.reset()
        lw, lh = lcd.width() * K, lcd.height() * K
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        sc = min(lw / iw, lh / ih)
        dw, dh = iw * sc, ih * sc
        self._img(data, (lw - dw) / 2, (lh - dh) / 2, dw, dh, 0, sc)
        lcd._depth = 0
        lcd._show(True)
        ui.wait_release()
        ui.event()
        ui.wait_release()
        lcd.setRotation(0)
        ui.reset()

    # ------------------------------------------------------------ 動かす

    # 届いていないページは見開きか分からないので 1 枚として進め、届いたときに draw が側を直す

    def _first_side(self, n):
        return 1 if self._split_known(n) else 0

    def forward(self):
        """次へ。最後を過ぎたら False。"""
        self.came_back = False
        if self.side == 1 and self._split_known(self.page):
            self.side = 2
            return True
        if self.page + 1 >= self.n:
            return False
        self.page += 1
        self.side = self._first_side(self.page)
        return True

    def backward(self):
        self.came_back = True
        if self.side == 2:
            self.side = 1
            return True
        if self.page <= 0:
            return False
        self.page -= 1
        self.side = 2 if self._split_known(self.page) else 0
        return True

    def goto(self, n):
        self.page = min(max(0, n), self.n - 1)
        self.side = self._first_side(self.page)

    def moved(self):
        self.turns += 1
        b = self.b
        if not b.get("fx"):
            b["p"], b["h"] = self.page, self.side
            if b.get("st") != "done":
                b["st"] = "reading"
            self.moved_at = time.ticks_ms() if b.get("as", True) else None
            if not b.get("as", True):
                b["dirty"] = True
        store.touch(self.bid)
        self.unsaved = time.ticks_ms()
        self.save_now()  # 巻ごとの小さいファイルだけなので、めくるたびに書く

    def save_now(self):
        if self.unsaved is not None:
            self.unsaved = None
            t0 = time.ticks_ms()
            store.save()
            log("save %dms" % time.ticks_diff(time.ticks_ms(), t0))

    def push_bg(self):
        """しおり（今のページ）を裏でサーバへ送る。"""
        self.moved_at = None
        if not self.online:
            self.b["dirty"] = True
            store.save()
            return
        import os

        done = ub.TMP + "/put_" + self.bid
        try:
            os.remove(done)
        except OSError:
            pass
        try:
            ub.put_mark_bg(self.bid, self.b["p"], done)
            self.put_done = done
        except OSError:
            self.b["dirty"] = True
            store.save()

    def _flash_now(self):
        every = store.setting("refresh") or 0
        return every > 0 and self.turns % every == 0

    # ------------------------------------------------------------ メニュー

    def _menu(self):
        items = ["続きを読む", "ページを選ぶ"]
        acts = ["back", "jump"]
        if self.have(self.page) and self.is_spread(self.page):
            items.append("見開きを横向きで見る")
            acts.append("land")
        items.append("画面をきれいにする")
        acts.append("clean")
        if self.b.get("fx"):
            items.append("このページをしおりにする")
            acts.append("fix")
        items += ["巻の画面へ", "閉じる（一覧へ）", "マンガを終わる"]
        acts += ["volume", "close", "exit"]
        title = "%s  %d / %d" % (self.b.get("t", ""), self.page + 1, self.n)
        i = ui.menu(title, items)
        return acts[i] if i is not None else "back"

    def _jump(self):
        """ページを選ぶ。右開きなので、帯の右端が最初のページ。"""
        lcd = M5.Lcd
        cur = self.page
        bar = (40, 360, W - 80, 60)
        btns = [("-10", (40, 470, 120, 70)), ("-1", (180, 470, 120, 70)), ("+1", (332, 470, 120, 70)), ("+10", (472, 470, 120, 70))]
        ok = (40, 600, W - 80, 80)
        cancel = (40, 700, W - 80, 80)

        def draw():
            ui.begin("fast")
            lcd.fillScreen(0xFFFFFF)
            ui.header("ページを選ぶ")
            f = ui.font(24)
            lcd.setTextColor(0x000000, 0xFFFFFF)
            lcd.drawCenterString("%d / %d" % (cur + 1, self.n), W // 2, 250)
            x, y, w, h = bar
            lcd.drawRect(x, y, w, h, 0x000000)
            frac = cur / max(1, self.n - 1)
            fill = int(w * frac)
            lcd.fillRect(x + w - fill, y, fill, h, 0x999999)  # 右から読み進める
            px = x + w - fill
            lcd.fillRect(max(x, px - 3), y - 10, 6, h + 20, 0x000000)
            for label, r in btns:
                ui.button(r[0], r[1], r[2], r[3], label, size=16)
            ui.button(ok[0], ok[1], ok[2], ok[3], "このページへ")
            ui.button(cancel[0], cancel[1], cancel[2], cancel[3], "やめる")
            ui.end()

        draw()
        ui.wait_release()
        while True:
            ev = ui.event()
            if ev[0] == "B":
                return None
            if ev[0] not in ("tap", "long"):
                continue
            x, y = ev[1], ev[2]
            if ui.hit(ok, x, y):
                return cur
            if ui.hit(cancel, x, y):
                return None
            if bar[1] - 30 <= y < bar[1] + bar[3] + 30 and bar[0] <= x < bar[0] + bar[2]:
                frac = (bar[0] + bar[2] - x) / bar[2]
                cur = min(self.n - 1, max(0, int(frac * (self.n - 1) + 0.5)))
            for label, r in btns:
                if ui.hit(r, x, y):
                    cur = min(self.n - 1, max(0, cur + int(label)))
            draw()

    # ------------------------------------------------------------ 本体

    def run(self):
        """読む。戻り値は "close"（一覧へ）、"volume"（巻の画面へ）、"finished"（最後まで読んだ）。"""
        enter()
        try:
            if self.have(self.page) or not self.online:
                if self.side and not self._split(self.page):
                    self.side = 0
                elif self.side == 0 and self._split(self.page):
                    self.side = 1
            self.draw(True)
            self.prefetch()
            while True:
                ev = ui.event(self.poll, 250)
                k = ev[0]
                step = 0
                if k == "idle":
                    self.draw()
                    continue
                if k == "C":
                    step = 1
                elif k == "A":
                    step = -1
                elif k == "tap":
                    x, y = ev[1], ev[2]
                    if self.thumb and ui.hit(self.thumb, x, y):
                        self.landscape()
                        self.draw(True)
                        continue
                    if x < W // 3:
                        step = 1
                    elif x >= W * 2 // 3:
                        step = -1
                    else:
                        k = "long"
                if k == "long":
                    act = self._menu()
                    if act == "jump":
                        n = self._jump()
                        if n is not None and n != self.page:
                            self.goto(n)
                            self.moved()
                            self.prefetch()
                    elif act == "land":
                        self.landscape()
                    elif act == "fix":
                        self.b["fp"] = [self.page, self.side]
                        store.save()
                    elif act in ("volume", "close"):
                        return act
                    elif act == "exit":
                        raise ui.ExitApp()
                    self.draw(True)
                    continue
                log("turn %d" % step)
                if step > 0:
                    if not self.forward():
                        return "finished"
                elif step < 0:
                    if not self.backward():
                        continue
                else:
                    continue
                self.moved()
                self.draw(self._flash_now())
                self.prefetch()
        finally:
            self.save_now()
            if self.moved_at is not None:
                self.push_now()
            leave()

    def push_now(self):
        """閉じるときは、しおりを送り終えるまで待つ（送れなければ、あとで送る印を付ける）。"""
        self.moved_at = None
        try:
            if not self.online:
                raise OSError("offline")
            ub.put_mark(self.bid, self.b["p"])
            self.b["dirty"] = False
        except OSError as e:
            print("manga: put_mark", e)
            self.b["dirty"] = True
        store.save()
