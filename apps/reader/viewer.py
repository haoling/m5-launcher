# リーダー: 本を読む画面と、画像を見る画面
#
# 画面の右 1/3 を触ると前のページ、左 2/3 を触ると次のページ。長押しでメニュー。
# Core2 のボタン: A 次のページ / B メニュー / C 前のページ
# Paper のダイヤル: 上 前のページ / 押し込み メニュー / 下 次のページ

import gc

import M5
from launcher import gfx

import books
import browser
import images
import layout
import state
import ui

SIZES = (12, 16, 24)
SIZE_NAMES = {12: "小", 16: "中", 24: "大"}
FULL_REFRESH = 10  # 電子ペーパーは、このページ数ごとにきれいに描き直す（残像を消す）


def _decode(b):
    try:
        return b.decode()
    except UnicodeError:
        return "".join(chr(c) if c < 0x80 else "?" for c in b)


def _clean(s):
    if "\t" in s:
        s = s.replace("\t", "  ")
    return s


def _turn(ev):
    """操作をページの向きにする。1 次 / -1 前 / 0 メニュー / None 何もしない。"""
    s = ui.screen()
    k = ev[0]
    if k == "tap":
        return -1 if ev[1] >= s.w * 2 // 3 else 1
    if k == "long" or k == "B":
        return 0
    if k == "A":
        return -1 if ui.PAPER else 1
    if k == "C":
        return 1 if ui.PAPER else -1
    return None


# ---------------------------------------------------------------- 本


class Reader:
    def __init__(self, path, book):
        self.path = path
        self.book = book
        self.s = ui.screen()
        self.size = state.get("font") or (24 if ui.PAPER else 16)
        if self.size not in SIZES:
            self.size = 16
        self.bufs = {}
        self._setup()
        sec, off = state.position(path)
        if not (0 <= sec < book.count):
            sec, off = 0, 0
        self.sec = sec
        self.off = off if 0 <= off <= len(self.buf(sec)) else 0
        self.turns = 0

    def _setup(self):
        s = self.s
        self.font = gfx.font(self.size)
        fh = gfx.font_h(self.font)
        self.line_h = fh + max(2, fh * 45 // 100)
        self.small = gfx.font(gfx.TEXT)
        self.foot_h = gfx.font_h(self.small) + (16 if ui.PAPER else 4)
        self.top = s.margin if ui.PAPER else 6
        height = s.h - self.top - self.foot_h
        self.layout = layout.Layout(s.w - s.margin * 2, max(1, height // self.line_h), self.font)
        self.chains = {}

    def buf(self, i):
        b = self.bufs.get(i)
        if b is None:
            if len(self.bufs) >= 3:
                self.bufs = {}
                gc.collect()
            try:
                b = self.book.section(i)
            except MemoryError:
                b = "（メモリが足りず、この部分を読めませんでした）".encode()
            except Exception as e:  # noqa: BLE001
                print("reader: section", i, e)
                b = ("（この部分を読めませんでした: %s）" % e).encode()
            self.bufs[i] = b
        return b

    def chain(self, i):
        c = self.chains.get(i)
        if c is None:
            c = self.chains[i] = {}
        return c

    def _first(self, sec, step):
        """sec から step の向きに、ページのある章を探す。(章, 位置) か None。"""
        while 0 <= sec < self.book.count:
            b = self.buf(sec)
            if step > 0:
                if self.layout.page(b, 0) is not None:
                    return sec, 0
            else:
                p = self.layout.last_start(b, self.chain(sec))
                if p is not None:
                    return sec, p
            sec += step
        return None

    def page(self):
        pg = self.layout.page(self.buf(self.sec), self.off)
        if pg is None:  # 章の終わりにいる（文字の大きさを変えたときなど）
            pos = self._first(self.sec, -1) or self._first(self.sec + 1, 1)
            if pos is None:
                return None
            self.sec, self.off = pos
            pg = self.layout.page(self.buf(self.sec), self.off)
        return pg

    def next(self, pg):
        b = self.buf(self.sec)
        if pg is not None and self.layout.page(b, pg.next) is not None:
            self.chain(self.sec)[pg.next] = self.off
            self.off = pg.next
            return True
        pos = self._first(self.sec + 1, 1)
        if pos is None:
            return False
        self.sec, self.off = pos
        return True

    def prev(self):
        b = self.buf(self.sec)
        p = self.layout.prev_start(b, self.off, self.chain(self.sec))
        if p is not None:
            self.off = p
            return True
        pos = self._first(self.sec - 1, -1)
        if pos is None:
            return False
        self.sec, self.off = pos
        return True

    def jump(self, frac):
        """全体の frac（-0.1 など）だけ動く。"""
        book = self.book
        if book.count > 1:
            step = max(1, int(book.count * abs(frac)))
            sec = self.sec + (step if frac > 0 else -step)
            self.sec = min(max(0, sec), book.count - 1)
            self.off = 0
            return
        b = self.buf(0)
        off = int(self.off + len(b) * frac)
        off = min(max(0, off), len(b))
        if off > 0:
            nl = b.rfind(b"\n", max(0, off - 2048), off)
            if nl >= 0:
                off = nl + 1
            while off < len(b) and b[off] & 0xC0 == 0x80:
                off += 1
        self.off = off

    def progress(self):
        book = self.book
        n = len(self.buf(self.sec)) or 1
        if book.kind == "pdf":
            return "%d / %d" % (self.sec + 1, book.count)
        pct = (self.sec + min(1.0, self.off / n)) * 100 / book.count
        return "%d%%" % int(pct)

    # ------------------------------------------------ 描画

    def draw(self, pg):
        s = self.s
        lcd = M5.Lcd
        if pg is None:
            ui.message(["表示できるページがありません"])
            return
        if pg.kind == "image":
            self._draw_image(pg)
            return
        b = self.buf(self.sec)
        self.turns += 1
        ui.begin("quality" if self.turns % FULL_REFRESH == 1 else "text")
        lcd.fillScreen(s.bg)
        lcd.setFont(self.font)
        lcd.setTextColor(s.fg, s.bg)
        y = self.top
        for a, e in pg.lines:
            if e > a:
                lcd.drawString(_clean(_decode(b[a:e])), s.margin, y)
            y += self.line_h
        # 下の端: 題名と進み具合
        lcd.setFont(self.small)
        lcd.setTextColor(s.sub, s.bg)
        fy = s.h - self.foot_h + (self.foot_h - gfx.font_h(self.small)) // 2
        prog = self.progress()
        pw = lcd.textWidth(prog)
        lcd.drawRightString(prog, s.w - s.margin, fy)
        title = self.book.title or self.path.rsplit("/", 1)[-1]
        lcd.drawString(gfx.fit(title, s.w - s.margin * 3 - pw), s.margin, fy)
        ui.end()

    def _draw_image(self, pg):
        s = self.s
        lcd = M5.Lcd
        try:
            data = self.book.image(pg.ref)
            why = images.problem(data)
        except MemoryError:
            data, why = None, "メモリが足りず、画像を読めませんでした"
        except Exception as e:  # noqa: BLE001
            data, why = None, str(e)
        if why:
            data = None
            ui.message([why], "画像")
            return
        ui.begin("quality")
        lcd.fillScreen(s.img_bg)
        try:
            images.draw(data, 0, 0, s.w, s.h)
        except Exception as e:  # noqa: BLE001
            print("reader: image", e)
        ui.end()
        data = None
        gc.collect()

    # ------------------------------------------------ 操作

    def menu(self):
        items = [
            "読書に戻る",
            "文字の大きさ: " + SIZE_NAMES[self.size],
            "先頭へ",
            "10% 戻る",
            "10% 進む",
            "ファイル一覧へ",
            "ランチャーへ",
        ]
        title = self.book.title or self.path.rsplit("/", 1)[-1]
        i = ui.menu(title, items)
        if i == 1:
            self.size = SIZES[(SIZES.index(self.size) + 1) % len(SIZES)]
            state.put("font", self.size)
            self._setup()
        elif i == 2:
            self.sec, self.off = 0, 0
        elif i == 3:
            self.jump(-0.1)
        elif i == 4:
            self.jump(0.1)
        elif i == 5:
            return "list"
        elif i == 6:
            return "home"
        return None

    def save(self):
        state.set_position(self.path, self.sec, self.off)
        state.save()

    def run(self):
        while True:
            pg = self.page()
            self.draw(pg)
            self.save()
            ui.wait_release()
            while True:
                ev = ui.event()
                t = _turn(ev)
                if t is None:
                    continue
                if t == 0:
                    r = self.menu()
                    if r:
                        self.save()
                        return r
                    break
                moved = self.next(pg) if t > 0 else self.prev()
                if moved:
                    break
                ui.notice("最後のページです" if t > 0 else "最初のページです")


def read_book(path):
    ui.message(["読み込み中…"], path.rsplit("/", 1)[-1])
    gc.collect()
    try:
        book = books.open_book(path)
    except MemoryError:
        return _fail(path, "メモリが足りず、開けませんでした")
    except Exception as e:  # noqa: BLE001
        print("reader: open", path, e)
        return _fail(path, str(e) or "開けませんでした")
    try:
        return Reader(path, book).run()
    finally:
        book.close()
        gc.collect()


def _fail(path, why):
    ui.message([why, "", "触ると一覧へ戻ります"], path.rsplit("/", 1)[-1])
    ui.wait_release()
    ui.event()
    return "list"


# ---------------------------------------------------------------- 画像


def view_images(d, name):
    """フォルダの画像を 1 枚ずつ見る。(戻り先, 最後に見ていたファイル名) を返す。"""
    s = ui.screen()
    lcd = M5.Lcd
    files = browser.image_files(d)
    i = files.index(name) if name in files else 0
    while True:
        gc.collect()
        try:
            with open(d + "/" + files[i], "rb") as f:
                data = f.read()
            why = images.problem(data)
        except MemoryError:
            data, why = None, "メモリが足りず、画像を読めませんでした"
        except OSError as e:
            data, why = None, "読めませんでした: %s" % e
        if why:
            data = None
            ui.message([why], files[i])
        else:
            ui.begin("quality")
            lcd.fillScreen(s.img_bg)
            try:
                images.draw(data, 0, 0, s.w, s.h)
            except Exception as e:  # noqa: BLE001
                print("reader: image", e)
            ui.end()
            data = None
        ui.wait_release()
        while True:
            t = _turn(ui.event())
            if t is None:
                continue
            if t == 0:
                k = ui.menu("%s（%d / %d）" % (files[i], i + 1, len(files)), ["画像に戻る", "ファイル一覧へ", "ランチャーへ"])
                if k == 1:
                    return "list", files[i]
                if k == 2:
                    return "home", files[i]
                break
            j = i + t
            if 0 <= j < len(files):
                i = j
                break
            ui.notice("最後の画像です" if t > 0 else "最初の画像です")
