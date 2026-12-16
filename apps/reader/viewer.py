# リーダー: 本を読む画面と、画像を見る画面
#
# 画面の右 1/3 を触ると前のページ、左 2/3 を触ると次のページ。長押しでメニュー。
# メニューの「目次」で目次（toc.py）を出し、選んだ所へ飛ぶ。
# Core2 のボタン: A 次のページ / B メニュー / C 前のページ
# Paper のダイヤル: 上 前のページ / 押し込み メニュー / 下 次のページ

import gc
import time

import launcher
import M5
from launcher import gfx

import books
import browser
import fonts
import images
import layout
import state
import toc
import ui

FULL_REFRESH = 10  # 電子ペーパーは、このページ数ごとにきれいに描き直す（残像を消す）


def _decode(b):
    try:
        return b.decode()
    except UnicodeError:
        return "".join(chr(c) if c < 0x80 else "?" for c in b)


def _clock_icon(g, x, y, h, color):
    """時計の絵（丸と針）を (x, y) から高さ h で描き、右端の x を返す。"""
    r = h * 4 // 10
    cx = x + r
    cy = y + h // 2
    g.drawCircle(cx, cy, r, color)
    if h >= 20:
        g.drawCircle(cx, cy, r - 1, color)
    g.drawLine(cx, cy, cx, cy - r * 6 // 10, color)  # 長針（12 時）
    g.drawLine(cx, cy, cx + r * 5 // 10, cy, color)  # 短針（3 時）
    return x + r * 2 + 1


def _book_icon(g, right, y, h, color):
    """開いた本の絵を、右端が right になるよう (y から高さ h で) 描く。"""
    bh = max(6, h * 7 // 10)
    pw = bh * 3 // 4  # 片側のページの幅
    by = y + (h - bh) // 2
    x = right - pw * 2 - 1
    g.drawRect(x, by, pw + 1, bh, color)  # 左のページ
    g.drawRect(x + pw, by, pw + 1, bh, color)  # 右のページ（真ん中の線は共有）
    for k in range(1, 3):  # 文字の行
        ly = by + bh * k // 3
        if pw >= 6:
            g.drawLine(x + 2, ly, x + pw - 2, ly, color)
            g.drawLine(x + pw + 2, ly, x + pw * 2 - 2, ly, color)
    return x


def _battery_icon(g, x, y, h, level, color, bg):
    """電池の絵（残りの量だけ塗る）を (x, y) から高さ h で描き、右端の x を返す。"""
    bh = max(6, h * 6 // 10)
    bw = bh * 2
    by = y + (h - bh) // 2
    g.drawRect(x, by, bw, bh, color)
    nub = max(2, bh // 3)
    g.fillRect(x + bw, by + (bh - nub) // 2, max(2, bh // 5), nub, color)
    inner = bw - 4
    fill = inner * max(0, min(100, level)) // 100
    g.fillRect(x + 2, by + 2, inner, bh - 4, bg)
    if fill > 0:
        g.fillRect(x + 2, by + 2, fill, bh - 4, color)
    return x + bw + max(2, bh // 5)


def _fit(g, text, width):
    """幅に収まらなければ末尾を「…」にする（g の今のフォントで測る）。"""
    if g.textWidth(text) <= width:
        return text
    while text and g.textWidth(text + "…") > width:
        text = text[:-1]
    return text + "…"


def _clean(s):
    if "\t" in s:
        s = s.replace("\t", "  ")
    return s


def _ruby_line(seg):
    """行の bytes を、描く本文（bytes）と、ふりがなの組 [(親文字の始まり, 終わり, ふりがな), …]
    （位置は本文の bytes の中）に分ける。ふりがなが無ければ (seg, None)。

    親文字の途中で行が分かれたときは、ふりがなのある方の行で、行の頭からを親文字とみなす。
    """
    if b"\x04" not in seg and b"\x03" not in seg:
        return seg, None
    out = []
    marks = []
    pos = 0  # 本文の bytes の中の位置
    base = 0  # 親文字の始まり
    i = 0
    n = len(seg)
    while i < n:
        a = seg.find(b"\x03", i)
        r = seg.find(b"\x04", i)
        if r >= 0 and (a < 0 or r < a):
            out.append(seg[i:r])
            pos += r - i
            e = seg.find(b"\x05", r + 1)
            if e < 0:
                e = n
            if seg[r + 1 : e]:
                marks.append((base, pos, seg[r + 1 : e]))
            i = e + 1
            base = pos
            continue
        if a < 0:
            out.append(seg[i:])
            break
        out.append(seg[i:a])
        pos += a - i
        base = pos
        i = a + 1
    body = b"".join(out)
    if b"\x05" in body:  # 組の終わりの印だけが行の頭に来たとき
        body = body.replace(b"\x05", b"")
    return body, marks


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
        self.bufs = {}
        self.opts = fonts.options(book)
        key = state.get("font_key")
        if key is None and state.get("font"):
            key = "builtin:%d" % state.get("font")  # 前の版の設定
        self.font = None
        self.rfont = None  # ふりがなのフォント（ふりがなを描けなければ None）
        self.ruby = bool(getattr(book, "ruby", False))  # 本文にふりがながあるか
        # 縦書きかは本で決まる（変換するときに選ぶ）。縦書き用のフォントを同梱した .m5b だけ。
        # Kindle 版は、縦書き用の内蔵フォント（fonts.BuiltinVertical）を選ぶと縦書きになる（_setup）
        self.book_vertical = getattr(book, "writing", "") == "vertical" and any(
            isinstance(f, fonts.Vlw) for f in self.opts
        )
        self.vertical = self.book_vertical
        self.bold = bool(state.get("bold"))
        self.full = True  # 次のページは画面全体をきれいに描き直す（電子ペーパー）
        self.clean = False  # 次のページは画面全体を黒→白で塗り直してから描く（「画面をきれいにする」ボタン）
        self._next = None
        self._pre = None
        self._pre_prev = None
        self._header_done = False  # キャンバスに上の端を描いてあるか
        self._bat = None
        self._bat_t = None
        self.tdraw = (0, 0, 0)
        # 時差の設定（microSD の launcher.json）はここで読んでおく。ページを描いている間
        # （startWrite 中）に microSD を読むと、画面と同じ SPI バスを取り合って止まるため
        ui.utc_offset()
        self.clock = None
        first = fonts.pick(self.opts, key, 24 if ui.PAPER else 16)
        ok = self._try_font(first)
        if not ok and getattr(first, "oom", False) and state.get("font_reset") != path:
            # メモリが足りないのは、前に開いた本などでメモリが細切れになっているためのことが多い。
            # この本の続きから開く印を付けて再起動し、何も使っていない状態で開き直す（1 冊 1 回まで）
            restart_for(path)
        if ok and state.get("font_reset") == path:
            state.put("font_reset", None)
        if not ok:
            # 同梱フォントを読み込めなければ、内蔵フォントの横書きにする
            if getattr(first, "error", None):
                # 共通フォントが無いときは、わけを出す
                ui.message(first.error + ["", "内蔵フォントで開きます"])
                time.sleep(3)
            self.book_vertical = False
            self.opts = [fonts.Builtin(size) for size in fonts.BUILTIN_SIZES]
            self._try_font(fonts.pick(self.opts, "builtin:16", 16))
        sec, off = state.position(path)
        if not (0 <= sec < book.count):
            sec, off = 0, 0
        self.sec = sec
        self.off = off if 0 <= off <= len(self.buf(sec)) else 0
        # 前回、1 つ前のページの始まりも残してあれば使う（割り方が同じときだけ）
        prev, sig = state.prev_page(path)
        if isinstance(prev, int) and sig == self.sig() and 0 <= prev < self.off:
            self.chain(self.sec)[self.off] = prev
        self.turns = 0
        self._toc = None  # 目次（初めて開いたときに作る）

    def _setup(self):
        s = self.s
        if isinstance(self.font, fonts.BuiltinVertical):
            self.vertical = True
        elif isinstance(self.font, fonts.Builtin):
            self.vertical = False
        else:
            self.vertical = self.book_vertical
        fh = self.font.height()
        gap = max(2, fh * 45 // 100)
        self._setup_ruby()
        # ふりがなは行と行の間（横書きは字の上、縦書きは字の右）に描く。rpad は、
        # 行の頭から本文の字までの間（ふりがなの高さ + 1）
        self.rpad = 0
        if self.rfont is not None:
            self.rpad = self.rh + 1
            gap = max(gap, self.rpad + max(1, fh // 10))
        self.line_h = fh + gap
        self.small = gfx.font(gfx.TEXT)
        self.foot_h = gfx.font_h(self.small) + (16 if ui.PAPER else 4)
        # 上にヘッダー（題名・電池・電源ボタン）を置く
        self.top = s.header_h + (s.margin // 2 if ui.PAPER else 4)
        height = s.h - self.top - self.foot_h
        self.fh = fh
        if self.vertical:
            # 縦書き: 列の高さが 1 行の長さ、列の数が行数。縦書き用のフォントは送り幅が
            # 縦の送りになっているので、横書きと同じように割れる
            cols = max(1, (s.w - s.margin * 2) // self.line_h)
            self.layout = layout.Layout(height, cols, self.font)
        else:
            self.layout = layout.Layout(s.w - s.margin * 2, max(1, height // self.line_h), self.font)
        self.chains = {}

    def _setup_ruby(self):
        """本文のフォントに合わせて、ふりがなのフォントを選ぶ（読み込めなければ描かない）。"""
        rf = fonts.ruby_font(self.book, self.font, self.vertical) if self.ruby else None
        if self.rfont is not None and (rf is None or rf.key != self.rfont.key):
            self.rfont.release()
            self.rfont = None
        if rf is None or self.rfont is not None:
            return
        try:
            self.rh = rf.height()
            self.rfont = rf
        except (MemoryError, ValueError, OSError) as e:
            print("reader: ruby font", rf.label, e)
            rf.release()

    def release(self):
        """読み込んだフォントを手放す。"""
        if self.rfont is not None:
            self.rfont.release()
            self.rfont = None
        if self.font is not None:
            self.font.release()

    def _try_font(self, f):
        """f を本文のフォントにする。読み込めなければ False（フォントは前のまま）。"""
        old = self.font
        if old is not None and old is not f:
            old.release()
        self.font = f
        try:
            self._setup()
            return True
        except (MemoryError, ValueError, OSError) as e:
            print("reader: font", f.label, e)
            f.release()
            self.font = old
            if old is not None:
                self._setup()
            return False

    def set_font(self, f):
        if f is None or f is self.font:
            return
        if self._try_font(f):
            state.put("font_key", f.key)
        else:
            ui.message(
                getattr(f, "error", None)
                or ["フォント「%s」を読み込めませんでした" % f.label, "（メモリが足りないかもしれません）"]
            )
            ui.wait_release()
            ui.event()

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
        c = self._next
        if c is not None and c[0] is self.layout and c[1] == self.sec and c[2] == self.off:
            return c[3]  # 次のページがあるか確かめたときに割ったもの
        pg = self.layout.page(self.buf(self.sec), self.off)
        if pg is None:  # 章の終わりにいる（文字の大きさを変えたときなど）
            pos = self._first(self.sec, -1) or self._first(self.sec + 1, 1)
            if pos is None:
                return None
            self.sec, self.off = pos
            pg = self.layout.page(self.buf(self.sec), self.off)
        return pg

    def sig(self):
        """ページの割り方（これが同じなら、ページの区切りも同じ）。"""
        return "%s|%d" % (self.font.key, 1 if self.vertical else 0)

    def prefetch(self, pg):
        """次のページと前のページを先に割っておく（電子ペーパーが書き換わっている間に
        やれば、次に触ったときに割る時間がかからない）。"""
        if pg is None or pg.kind != "text":
            return
        b = self.buf(self.sec)
        nxt = self.layout.page(b, pg.next)
        self._pre = (self.layout, self.sec, pg.next, nxt)
        p = self.chain(self.sec).get(self.off)  # 前のページの始まりが分かっているときだけ
        if p is not None:
            self._pre_prev = (self.layout, self.sec, p, self.layout.page(b, p))

    def next(self, pg):
        b = self.buf(self.sec)
        pre = self._pre
        if pg is not None and pre is not None and pre[0] is self.layout and pre[1] == self.sec and pre[2] == pg.next:
            nxt = pre[3]  # 先に割ってあったもの
        else:
            nxt = self.layout.page(b, pg.next) if pg is not None else None
        self._pre = None
        if nxt is not None:
            self.chain(self.sec)[pg.next] = self.off
            self.off = pg.next
            self._next = (self.layout, self.sec, self.off, nxt)  # 同じページを 2 度割らない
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
            pp = self._pre_prev
            if pp is not None and pp[0] is self.layout and pp[1] == self.sec and pp[2] == p:
                self._next = pp  # 先に割ってあった前のページを使う
            self._pre_prev = None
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
        if book.kind == "pdf" or getattr(book, "paged", False):
            return "%d / %d" % (self.sec + 1, book.count)
        pct = (self.sec + min(1.0, self.off / n)) * 100 / book.count
        return "%d%%" % int(pct)

    # ------------------------------------------------ 描画

    def draw(self, pg):
        s = self.s
        if pg is None:
            ui.message(["表示できるページがありません"])
            return
        if pg.kind == "image":
            self._draw_image(pg)
            return
        b = self.buf(self.sec)
        self.turns += 1
        full = self.full or self.turns % FULL_REFRESH == 0
        self.full = False
        if full and ui.PAPER:
            # 残像を消すときは、まず画面全体を白にして quality（点滅させる書き換え）で消す。
            # 本文まで quality で描くと、なめらかなフォントの縁の灰色が薄く出て、字が
            # かすれて見える（text で描いたページより細く見える）ので、本文は text で描く
            ui.begin("quality")
            M5.Lcd.fillScreen(s.bg)
            ui.end()
        # ページはキャンバスに描いてから、まとめて画面に送る（ui.page_gfx() を参照）
        g = ui.page_gfx()
        self.clock = ui.clock()  # 描き始める前に（microSD を読むことがあるので）
        mode = "text" if ui.PAPER else "quality"
        direct = g is M5.Lcd  # キャンバスを作れなかったときは、画面に直接描く
        t0 = time.ticks_ms()
        if direct:
            ui.begin(mode)
        # キャンバスに描く間は画面に触らない（startWrite しない）。M5Paper の startWrite は、
        # 前のページの書き換えが終わるのを待つことがあるので、送るときだけにする
        if direct or not self._header_done:
            g.fillScreen(s.bg)
            self._header(g)
            self._header_done = not direct
        else:
            # 上の端（題名・電源ボタン）はどのページも同じなので、キャンバスに残っているものを使う
            g.fillRect(0, s.header_h, s.w, s.h - s.header_h, s.bg)
        self._footer(g)
        t1 = time.ticks_ms()
        # 本文は最後に描く（本文のフォントを設定したままにして、次のページを割るときに読み込み直さない）
        self.font.use()
        if self.vertical:
            self._draw_vertical(b, pg)
        else:
            y = self.top
            rubies = []
            for a, e in pg.lines:
                if e > a:
                    seg, marks = _ruby_line(b[a:e]) if self.ruby else (b[a:e], None)
                    text = _clean(_decode(seg))
                    g.setTextColor(s.fg, s.bg)
                    g.drawString(text, s.margin, y + self.rpad)
                    if self.bold:
                        # 1 ドットずらして重ねる（背景は透明にして、先に描いた字を消さない）
                        g.setTextColor(s.fg, s.fg)
                        g.drawString(text, s.margin + 1, y + self.rpad)
                    if marks:
                        self._ruby_marks(seg, marks, s.margin, y, rubies)
                y += self.line_h
            self._draw_rubies(rubies, s.margin, s.w - s.margin)
        t2 = time.ticks_ms()
        if not direct:
            ui.begin(mode)
            ui.push_page()
        ui.end()
        self.tdraw = (time.ticks_diff(t1, t0), time.ticks_diff(t2, t1), time.ticks_diff(time.ticks_ms(), t2))

    def _draw_vertical(self, b, pg):
        """縦書き: 列を右から左へ、字を上から下へ置く。"""
        s = self.s
        g = ui.page_gfx()
        colw = self.line_h
        # キャンバスを右に 90 度回すと、横に描いた 1 行が画面では上から下への 1 列になり、
        # 次の行（y が増える方）は画面では左になる。縦書き用のフォントは漢字などを左に
        # 90 度回してあるので、画面では立って見える
        g.setRotation(1)
        # ふりがなは列の右（回したキャンバスでは上）に描くので、その分だけ字を左に寄せる
        y0 = s.margin + self.rpad + (colw - self.fh - self.rpad) // 2
        rubies = []
        for k, (a, e) in enumerate(pg.lines):
            if e > a:
                seg, marks = _ruby_line(b[a:e]) if self.ruby else (b[a:e], None)
                text = _clean(_decode(seg))
                y = y0 + k * colw
                # 背景は透明で描く（、。を枠の右上に寄せた字形は前の字に重なるので、
                # 背景を塗ると前の字を消してしまう）
                g.setTextColor(s.fg, s.fg)
                g.drawString(text, self.top, y)
                if self.bold:
                    g.drawString(text, self.top, y + 1)
                if marks:
                    self._ruby_marks(seg, marks, self.top, y - self.rpad, rubies)
        self._draw_rubies(rubies, self.top, self.top + self.layout.width)
        g.setRotation(0)

    def _ruby_marks(self, seg, marks, x0, y, out):
        """行のふりがなの組を、描く位置（親文字の左端・幅、ふりがなの上端）にして out に足す。
        本文のフォントで測るので、本文のフォントを設定したまま呼ぶ。"""
        if self.rfont is None:
            return
        span = self.layout.span
        x = x0
        last = 0
        for a, e, r in marks:
            x += span(seg, last, a)
            w = span(seg, a, e)
            out.append((x, w, y, r))
            x += w
            last = e

    def _draw_rubies(self, rubies, left, right):
        """ふりがなを、親文字の真ん中にそろえて描く（本文を描いた後にまとめて。フォントを
        読み込み直すのはふりがなのあるページだけ、1 ページに 2 回）。"""
        if not rubies or self.rfont is None:
            return
        s = self.s
        g = ui.page_gfx()
        self.rfont.use()
        g.setTextColor(s.fg, s.fg)
        for x, w, y, r in rubies:
            t = _decode(r)
            rw = g.textWidth(t)
            x += (w - rw) // 2
            if x + rw > right:
                x = right - rw
            if x < left:
                x = left
            g.drawString(t, x, y)
            if self.bold:
                # 本文と同じ向きに 1 ドットずらして重ねる
                if self.vertical:
                    g.drawString(t, x, y + 1)
                else:
                    g.drawString(t, x + 1, y)
        # 次のページを割るときのために、本文のフォントに戻しておく
        self.font.use()

    def _header(self, g):
        """上の端: 題名と電源ボタン（ランチャーと同じ位置）。"""
        s = self.s
        g.fillRect(0, 0, s.w, s.header_h, s.bg)
        g.setFont(self.small)
        fonts.invalidate(g)
        g.setTextColor(s.sub, s.bg)
        y = (s.header_h - (3 if ui.PAPER else 0) - gfx.font_h(self.small)) // 2
        right = ui.power_rect()[0] - (16 if ui.PAPER else 6)
        if ui.PAPER:
            # 電源ボタンの左に「画面をきれいにする」ボタン（ランチャーと同じ並び）
            r = ui.read_clean_rect()
            right = r[0] - 16
            ui.draw_clean(r, g)
        title = self.book.title or self.path.rsplit("/", 1)[-1]
        g.drawString(_fit(g, title, right - s.margin), s.margin, y)
        ui.draw_power(lcd=g)
        g.fillRect(0, s.header_h - (3 if ui.PAPER else 1), s.w, 3 if ui.PAPER else 1, s.light)

    def _footer(self, g):
        """下の端: 左に時計と電池（それぞれ左に絵）、右に進み具合。"""
        s = self.s
        top = s.h - self.foot_h
        g.fillRect(0, top, s.w, self.foot_h, s.bg)
        g.setFont(self.small)
        fonts.invalidate(g)
        fh = gfx.font_h(self.small)
        y = top + (self.foot_h - fh) // 2
        gap = 6 if ui.PAPER else 4
        x = s.margin
        if self.clock:  # self.clock は描き始める前に求めておく（microSD を読むことがあるので）
            x = _clock_icon(g, x, y, fh, s.sub) + gap
            g.setTextColor(s.fg, s.bg)
            g.drawString(self.clock, x, y)
            x += g.textWidth(self.clock) + gap * 3
        bat = self.battery()
        if bat is not None:
            x = _battery_icon(g, x, y, fh, bat, s.sub, s.bg) + gap
            g.setTextColor(s.fg, s.bg)
            g.drawString("%d%%" % bat, x, y)
        prog = self.progress()
        g.setTextColor(s.sub, s.bg)
        g.drawRightString(prog, s.w - s.margin, y)
        _book_icon(g, s.w - s.margin - g.textWidth(prog) - gap, y, fh, s.sub)

    def battery(self):
        """電池残量（%）。読むのに時間がかかるので、1 分に 1 度だけ読む。"""
        now = time.ticks_ms()
        if self._bat_t is None or time.ticks_diff(now, self._bat_t) > 60000:
            self._bat = gfx.battery()
            self._bat_t = now
        return self._bat

    def _tick(self):
        """待っている間に時計を進める（液晶の Core2 だけ）。分が変わったら下の端だけ描き直す。"""
        now = ui.clock()
        if now == self.clock:
            return
        self.clock = now
        g = ui.page_gfx()
        self._footer(g)  # キャンバスにはページが残っているので、下の端だけ描き直して送る
        ui.begin("text")
        ui.push_page()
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
            ("文字を小さく", "文字を大きく"),
            "フォント: " + self.font.label,
            ("向き: %d°" % (ui.turn() * 90), "太字をやめる" if self.bold else "太字にする"),
            ("目次", "先頭へ"),
            ("10% 戻る", "10% 進む"),
            "ファイル一覧へ",
            ("ランチャーへ", "電源を切る"),
        ]
        smaller = fonts.step(self.opts, self.font, -1)
        bigger = fonts.step(self.opts, self.font, 1)
        disabled = [i for i, f in ((1, smaller), (2, bigger)) if f is None]
        if not toc.supported(self.book):
            disabled.append(6)  # 目次は EPUB と .m5b だけ
        title = self.book.title or self.path.rsplit("/", 1)[-1]
        i = ui.menu(title, items, disabled=disabled, clean_back=True)
        self.full = True  # メニューを閉じたら、画面全体をきれいに描き直す（電子ペーパー）
        if i == ui.CLEAN:
            # メニューの「画面をきれいにする」ボタン: 読書に戻り、黒→白で塗り直してからページを描く
            self.clean = True
        elif i == 1:
            self.set_font(smaller)
        elif i == 2:
            self.set_font(bigger)
        elif i == 3:
            self.set_font(self.choose_font())
        elif i == 4:
            # 画面を 90 度回す（キャンバスも作り直すので、上の端から描き直す）
            ui.set_turn(ui.turn() + 1)
            self.s = ui.screen()
            self._header_done = False
            self._setup()
        elif i == 5:
            self.bold = not self.bold
            state.put("bold", self.bold)
            self._setup()
        elif i == 6:
            self.contents()
        elif i == 7:
            self.sec, self.off = 0, 0
        elif i == 8:
            self.jump(-0.1)
        elif i == 9:
            self.jump(0.1)
        elif i == 10:
            return "list"
        elif i == 11:
            return "home"
        elif i == 12:
            self.save()
            ui.power_off()
        return None

    def contents(self):
        """目次を出し、選んだ所へ飛ぶ（EPUB と .m5b だけ）。"""
        if self._toc is None:
            ui.message(["目次を作っています…"], self.book.title or self.path.rsplit("/", 1)[-1])
            gc.collect()
            try:
                self._toc = toc.build(self.book, self.buf)
            except MemoryError:
                self._toc = []
            gc.collect()
        entries = self._toc
        if not entries:
            ui.message(["この本には目次がありません", "", "触ると読書に戻ります"])
            ui.wait_release()
            ui.event()
            return
        mark = toc.current(entries, self.sec, self.off)
        i = ui.choose("目次", [(e[0], e[1]) for e in entries], mark)
        if i is None:
            return
        _, _, sec, off = entries[i]
        if 0 <= sec < self.book.count:
            self.sec = sec
            self.off = off if 0 <= off <= len(self.buf(sec)) else 0
            self._next = None
            self._pre = None
            self._pre_prev = None

    def choose_font(self):
        """フォントを一覧から選ばせる（2 つずつ横に並べる）。"""
        opts = self.opts
        labels = [f.label for f in opts]
        rows = [tuple(labels[k : k + 2]) for k in range(0, len(labels), 2)]
        i = ui.menu("フォント", rows, marked=opts.index(self.font))
        return opts[i] if i is not None else None

    def save(self):
        state.set_position(self.path, self.sec, self.off, self.chain(self.sec).get(self.off), self.sig())
        state.put("open", True)  # 次にリーダーを起動したら、この本の続きから開く
        state.save()

    def run(self):
        self.t0 = None
        while True:
            t1 = time.ticks_ms()
            pg = self.page()
            t2 = time.ticks_ms()
            if self.clean:
                # 黒→白で塗り直した後は真っ白なので、白で消す書き換えはしない
                self.clean = False
                self.full = False
                launcher.clean_screen(lambda: self.draw(pg))
            else:
                self.draw(pg)
            t3 = time.ticks_ms()
            # ここからは電子ペーパーが書き換わっている間（触っても次の操作はまだできない）に、
            # 次のページを先に割り、読んでいる位置を残す
            self.prefetch(pg)
            t4 = time.ticks_ms()
            self.save()
            if self.t0 is not None:
                # 遅いときに、どこに時間がかかっているか分かるように出す（ターミナルで見られる）
                # 触ってから画面を送り終わるまでが turn。prefetch と save はその後
                print(
                    "reader: turn %dms (move %d, layout %d, draw %d = frame %d + text %d + push %d) after: prefetch %d, save %d"
                    " [%s%s%s]"
                    % (
                        time.ticks_diff(t3, self.t0),
                        time.ticks_diff(t1, self.t0),
                        time.ticks_diff(t2, t1),
                        time.ticks_diff(t3, t2),
                        self.tdraw[0],
                        self.tdraw[1],
                        self.tdraw[2],
                        time.ticks_diff(t4, t3),
                        time.ticks_diff(time.ticks_ms(), t4),
                        self.font.label,
                        " 縦書き" if self.vertical else "",
                        " 太字" if self.bold else "",
                    )
                )
            self.t0 = None
            ui.wait_release()
            while True:
                tick = self._tick if not ui.PAPER and pg is not None and pg.kind == "text" else None
                ev = ui.event(tick)
                if ev[0] == "tap" and pg is not None and pg.kind == "text" and ui.power_hit(ev[1], ev[2]):
                    self.save()
                    ui.power_off()
                    continue
                if ev[0] == "tap" and pg is not None and pg.kind == "text" and ui.PAPER:
                    if ui.read_clean_hit(ev[1], ev[2]):
                        self.clean = True  # 同じページを、画面全体を塗り直してから描き直す
                        break
                t = _turn(ev)
                if t is None:
                    continue
                if t == 0:
                    r = self.menu()
                    if r:
                        self.save()
                        return r
                    break
                t0 = time.ticks_ms()
                moved = self.next(pg) if t > 0 else self.prev()
                if moved:
                    self.t0 = t0
                    break
                ui.notice("最後のページです" if t > 0 else "最初のページです")


def restart_for(path):
    """path の本を、再起動してから続きとして開き直す（メモリを空けるため）。戻らない。"""
    import launcher

    print("reader: restart to reopen", path)
    state.put("font_reset", path)
    state.put("last", path)
    state.put("dir", path.rsplit("/", 1)[0])
    state.put("open", True)
    state.save()
    ui.message(["メモリが足りないので、", "再起動して開き直します"], path.rsplit("/", 1)[-1])
    launcher.set_resume("reader")
    launcher.home(None)  # 「再起動して開き直します」を出してあるので重ねない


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
    reader = None
    try:
        reader = Reader(path, book)
        return reader.run()
    finally:
        if reader is not None:
            reader.release()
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
    clean = False  # 次は画面全体を黒→白で塗り直してから描く（メニューの「画面をきれいにする」ボタン）

    def show():
        """files[i] の画像を画面全体に描く（microSD は描き始める前に読む）。"""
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

    while True:
        if clean:
            clean = False
            launcher.clean_screen(show)
        else:
            show()
        # 再開できるよう、見ている画像を残す
        state.put("last", d + "/" + files[i])
        state.put("open", True)
        state.save()
        ui.wait_release()
        while True:
            t = _turn(ui.event())
            if t is None:
                continue
            if t == 0:
                k = ui.menu(
                    "%s（%d / %d）" % (files[i], i + 1, len(files)),
                    ["画像に戻る", "ファイル一覧へ", ("ランチャーへ", "電源を切る")],
                    clean_back=True,
                )
                if k == ui.CLEAN:
                    clean = True  # 画像に戻り、塗り直してから描き直す
                elif k == 1:
                    return "list", files[i]
                if k == 2:
                    return "home", files[i]
                if k == 3:
                    state.put("last", d + "/" + files[i])
                    state.save()
                    ui.power_off()
                break
            j = i + t
            if 0 <= j < len(files):
                i = j
                break
            ui.notice("最後の画像です" if t > 0 else "最初の画像です")
