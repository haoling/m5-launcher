# マンガ: 読む画面（画面いっぱい 1264x1680）
#
# 論理座標を 632x840 にして（M5.set_logical、1 ドット = 画面の 2 ドット）、ページ画像を画面いっぱいに描く。
# 右開きなので、画面の左 1/3 を触ると次のページ、右 1/3 で前のページ、真ん中でメニュー。
# ページ送りボタンは下が次、上が前（さかさまに持つと入れ替わる。M5.py のまま）。
#
# 見開き（横長の画像）は、右半分 → 左半分の 2 回に分けて縦向きで出し（設定で切れる）、
# 画面の下に見開き全体のサムネイルを出す。サムネイルを触ると、横向きの全画面で見開きを出す。
# 見開きは幅 1264 だと半分が粗いので、裏で幅 2528 に取り直す。
#
# 位置は (ページ, 側)。側は 0 = 1 枚全体、1 = 見開きの右半分、2 = 左半分。

import struct
import time

import M5
from launcher import gfx

import store
import ub
import ui

W, H = 632, 840  # 論理座標
PW, PH = 1264, 1680  # 画面のドット
K = PW / W  # 論理座標 1 = 画面 2 ドット
THUMB_W = 420  # 見開きのサムネイルの幅（画面のドット）
SAVE_AFTER_MS = 10000  # ページを移ってからこれだけ止まったら、しおりをサーバへ送る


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
        self.inflight = {}  # 裏で取っているファイル → (ページ, 幅, やり直した回数)
        self.turns = 0
        self.moved_at = None  # しおりを送っていない移動の時刻
        self.put_done = None  # 裏で送ったしおりの結果のファイル
        self.thumb = None  # サムネイルの矩形（論理座標）
        store.book_dir(bid)

    # ------------------------------------------------------------ ページの用意

    def _path(self, n):
        return store.page_path(self.bid, n)

    def _load(self, n):
        """ページ n の中身。無ければ（裏で取っている途中でも）取ってくるまで待つ。"""
        p = self._path(n)
        if not store.exists(p):
            if not self.online:
                raise OSError("このページはまだ取ってきていません（オフライン）")
            self._loading(n)
            self.inflight.pop(p, None)
            ub.fetch_page(self.bid, n, p)
        with open(p, "rb") as f:
            data = f.read()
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

    def _loading(self, n):
        """取ってくる間、上に小さく「読み込み中」を出す。"""
        lcd = M5.Lcd
        gfx.epd_mode("fastest")
        f = ui.font(16)
        text = "読み込み中 %d / %d" % (n + 1, self.n)
        tw = lcd.textWidth(text) + 32
        th = gfx.font_h(f) + 16
        x = (W - tw) // 2
        lcd.fillRoundRect(x, 8, tw, th, 6, 0x000000)
        lcd.setTextColor(0xFFFFFF, 0x000000)
        lcd.drawCenterString(text, W // 2, 8 + (th - gfx.font_h(f)) // 2)
        lcd.display()

    def _fetch_bg(self, n, width=ub.WIDTH, path=None):
        p = path or self._path(n)
        if p in self.inflight or store.exists(p):
            return
        self.inflight[p] = (n, width, 0)
        ub.fetch_page_bg(self.bid, n, p, width)

    def prefetch(self):
        if not self.online:
            return
        for k in (self.page + 1, self.page + 2, self.page + 3, self.page - 1):
            if 0 <= k < self.n:
                try:
                    self._fetch_bg(k)
                except OSError as e:
                    print("manga: prefetch", e)
                    return

    def _want_hi(self, n):
        """見開きを幅 2528 で取り直す（まだなら）。"""
        w, h = self.dims.get(n, (0, 0))
        if self.online and w > h > 0 and w < ub.WIDTH * 2 - 8:
            try:
                self._fetch_bg(n, ub.WIDTH * 2, self._path(n) + ".hi")
            except OSError:
                pass

    def poll(self):
        """裏の取得・しおりの送信を見る。今のページが取り直せたら True。"""
        redraw = False
        for p in list(self.inflight):
            n, width, tries = self.inflight[p]
            if store.exists(p):
                del self.inflight[p]
                if p.endswith(".hi"):
                    import os

                    os.rename(p, p[:-3])
                    self.dims.pop(n, None)
                    if n == self.page:
                        redraw = True
            elif store.exists(p + ".err"):
                import os

                os.remove(p + ".err")
                if tries >= 1:
                    del self.inflight[p]
                    continue
                try:
                    ub.relogin()
                    self.inflight[p] = (n, width, tries + 1)
                    ub.fetch_page_bg(self.bid, n, p, width)
                except OSError:
                    del self.inflight[p]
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

    def draw(self, flash=False):
        lcd = M5.Lcd
        data = self._load(self.page)
        iw, ih = self.dims[self.page]
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        self.thumb = None
        if iw <= 0 or ih <= 0:
            lcd.drawImage(data, 0, 0, W, H, 0, 0, 0.0, 0.0)
        elif self.side == 0:
            sc = min(PW / iw, PH / ih)
            dw, dh = iw * sc, ih * sc
            self._img(data, (PW - dw) / 2, (PH - dh) / 2, dw, dh, 0, sc)
        else:
            hw = iw / 2
            sc = min(PW / hw, PH / ih)
            dw, dh = hw * sc, ih * sc
            off = dw if self.side == 1 else 0  # 右半分は、画像の右側から描く
            self._img(data, (PW - dw) / 2, (PH - dh) / 2, dw, dh, off, sc)
            self._draw_thumb(data, iw, ih)
        lcd._depth = 0
        lcd._show(flash)
        if self.side:
            self._want_hi(self.page)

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

    def _first_side(self, n):
        return 1 if self._split(n) else 0

    def forward(self):
        """次へ。最後を過ぎたら False。"""
        if self.side == 1 and self._split(self.page):
            self.side = 2
            return True
        if self.page + 1 >= self.n:
            return False
        self.page += 1
        self.side = self._first_side(self.page)
        return True

    def backward(self):
        if self.side == 2:
            self.side = 1
            return True
        if self.page <= 0:
            return False
        self.page -= 1
        self.side = 2 if self._split(self.page) else 0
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
        store.save()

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
        if self.is_spread(self.page):
            items.append("見開きを横向きで見る")
            acts.append("land")
        items.append("画面をきれいにする")
        acts.append("clean")
        if self.b.get("fx"):
            items.append("このページをしおりにする")
            acts.append("fix")
        items += ["巻の画面へ", "閉じる（一覧へ）"]
        acts += ["volume", "close"]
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
            if self.side and not self._split(self.page):
                self.side = 0
            elif self.side == 0 and self._split(self.page):
                self.side = 1
            self.draw(True)
            self.prefetch()
            while True:
                ev = ui.event(self.poll, 500)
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
                    self.draw(True)
                    continue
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
