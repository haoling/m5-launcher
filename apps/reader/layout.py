# リーダー: 本文を画面の大きさに合わせてページに割る
#
# 本文は UTF-8 の bytes のまま、バイト位置で扱う（MicroPython の str は添字が遅いため）。
# 1 ページは「始まりの位置」から決まるので、前のページは覚えておくか、
# 少し前の段落の頭から割り直して求める。
#
# ふりがなは本文の中に \x03 親文字 \x04 ふりがな \x05 の形で入っている（変換した本だけ）。
# ふりがなは幅を取らず（親文字の上に描く）、親文字の途中では折り返さない。

RUBY_START = 0x03
RUBY_TEXT = 0x04
RUBY_END = 0x05

import ui

# 行の頭に来てはいけない字（行末にはみ出して置く）
_NO_START = set()
for _c in "、。，．・：；？！ー－…‥⋯」』）〕］｝〉》】〟’”ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ":
    _NO_START.add(_c.encode())
for _c in ",.:;!?)]}":
    _NO_START.add(_c.encode())


class Page:
    __slots__ = ("kind", "start", "next", "lines", "ref")

    def __init__(self, kind, start, nxt, lines=None, ref=None):
        self.kind = kind  # "text" / "image"
        self.start = start
        self.next = nxt
        self.lines = lines  # [(始まり, 終わり), …]
        self.ref = ref  # 画像の参照


def skip_blank(buf, i):
    """ページの頭の改行・改ページを飛ばした位置。"""
    n = len(buf)
    while i < n and buf[i] in (0x0A, 0x0C, 0x20):
        i += 1
    return i


class Layout:
    """width は 1 行の長さ、rows は 1 ページの行数。

    縦書きのときは width が列の高さ、rows が列の数（縦書き用のフォントは送り幅が縦の
    送りになっているので、横書きと同じように割れる）。measure を渡すと、字（str）の
    送り幅をそれで測る（省略すると今のフォントの textWidth）。
    """

    def __init__(self, width, rows, font, measure=None):
        self.width = width
        self.rows = rows
        self.font = font
        self.measure = measure
        self.widths = {}

    def _measure(self, ch):
        lcd = ui.page_gfx()
        try:
            s = ch.decode()
        except UnicodeError:
            s = "?"
        if s == "\t":
            s = "  "
        elif ch[0] < 0x20:
            return 0
        w = self.measure(s) if self.measure else lcd.textWidth(s)
        self.widths[ch] = w
        return w

    def span(self, buf, a, e):
        """buf[a:e] の字の送り幅の合計（ふりがなの印は幅 0）。今のフォントで測る。"""
        widths = self.widths
        w = 0
        i = a
        while i < e:
            b = buf[i]
            if b < 0x80:
                k = 1
            elif b >= 0xF0:
                k = 4
            elif b >= 0xE0:
                k = 3
            elif b >= 0xC0:
                k = 2
            else:
                k = 1
            ch = buf[i : i + k]
            cw = widths.get(ch)
            if cw is None:
                cw = self._measure(ch)
            w += cw
            i += k
        return w

    def page(self, buf, off):
        """off から始まるページ。もうページが無ければ None。"""
        n = len(buf)
        i = skip_blank(buf, off)
        if i >= n:
            return None
        if buf[i] == 0x01:
            e = buf.find(b"\x02", i)
            if e < 0:
                e = n
            return Page("image", off, e + 1, ref=buf[i + 1 : e])
        self.font.use()  # 字の幅を測るフォント（fonts.Builtin / fonts.Vlw）
        widths = self.widths
        width = self.width
        rows = self.rows
        lines = []
        ls = i
        w = 0
        brk = ls  # 英文を単語の切れ目で折り返すための、最後の空白の次の位置
        brk_w = 0
        while True:
            if i >= n:
                if i > ls:
                    lines.append((ls, i))
                return Page("text", off, n, lines)
            b = buf[i]
            if b == 0x0A:
                lines.append((ls, i))
                i += 1
                ls = brk = i
                w = 0
                if len(lines) >= rows:
                    return Page("text", off, i, lines)
                continue
            if b == 0x0C or b == 0x01:
                if i > ls:
                    lines.append((ls, i))
                return Page("text", off, i, lines)
            if b == RUBY_TEXT:
                # ふりがなは幅を取らない（親文字の上に描く）。終わりの印の後ろまで飛ばす
                e = buf.find(b"\x05", i + 1)
                i = e + 1 if e >= 0 else n
                brk = i
                brk_w = w
                continue
            if b == RUBY_START or b == RUBY_END:
                if b == RUBY_START and i > ls:
                    # 親文字が行に入りきらなければ、組の前で折り返す（1 行より長い親文字は、
                    # しかたないので途中で折り返す）
                    e = buf.find(b"\x04", i + 1, i + 300)
                    if e > i:
                        bw = self.span(buf, i + 1, e)
                        if w + bw > width and bw <= width:
                            lines.append((ls, i))
                            ls = brk = i
                            w = 0
                            if len(lines) >= rows:
                                return Page("text", off, i, lines)
                i += 1
                continue
            if b < 0x80:
                k = 1
            elif b >= 0xF0:
                k = 4
            elif b >= 0xE0:
                k = 3
            elif b >= 0xC0:
                k = 2
            else:
                k = 1
            ch = buf[i : i + k]
            cw = widths.get(ch)
            if cw is None:
                cw = self._measure(ch)
            if w + cw > width and i > ls:
                if b == 0x20:
                    # 行末の空白は捨てて、次の行は空白の後から
                    lines.append((ls, i))
                    i += 1
                    ls = brk = i
                    w = 0
                    if len(lines) >= rows:
                        return Page("text", off, i, lines)
                    continue
                if b < 0x80 and brk > ls:
                    # 英単語の途中なら、単語の前で折り返す
                    lines.append((ls, brk))
                    w -= brk_w
                    ls = brk
                    if len(lines) >= rows:
                        return Page("text", off, ls, lines)
                    continue
                if ch in _NO_START:
                    # 句読点や閉じかっこは行末にはみ出させる
                    i += k
                    lines.append((ls, i))
                    if i < n and buf[i] == 0x0A:
                        i += 1
                    ls = brk = i
                    w = 0
                    if len(lines) >= rows:
                        return Page("text", off, i, lines)
                    continue
                lines.append((ls, i))
                ls = brk = i
                w = 0
                if len(lines) >= rows:
                    return Page("text", off, i, lines)
            w += cw
            i += k
            if b == 0x20 or b >= 0x80:
                # 空白の後と、日本語の字の後ろは折り返してよい
                brk = i
                brk_w = w

    def prev_start(self, buf, off, chain):
        """off のページの 1 つ前のページの始まり。無ければ None。

        chain は {ページの始まり: 前のページの始まり} で、分かったものを足していく。
        """
        if skip_blank(buf, 0) >= off:
            return None
        if off in chain:
            return chain[off]
        # 前のページを含むくらい前の段落の頭から割り直す。window は 1 ページに入りうる
        # いちばん多いバイト数（細い字 6 ドット・1 字 3 バイトとして）。本の頭から割り直すと、
        # 本の後ろの方では何十ページも割ることになって数秒かかるので、頭からは近いときだけ
        window = max(2048, self.rows * (self.width // 6) * 3)
        if off <= window:
            anchor = 0
        else:
            lo = off - window
            nl = buf.rfind(b"\n", max(0, lo - window), lo)
            if nl >= 0:
                anchor = nl + 1
            else:
                anchor = lo
                while anchor < off and buf[anchor] & 0xC0 == 0x80:
                    anchor += 1
            m = buf.rfind(b"\x01", 0, anchor)
            if m >= 0 and buf.find(b"\x02", m) >= anchor:
                anchor = m  # 画像の印の途中から始めない
            m = buf.rfind(b"\x03", 0, anchor)
            if m >= 0 and buf.find(b"\x05", m) >= anchor:
                anchor = m  # ふりがなの組の途中から始めない
        p = anchor
        last = None
        while True:
            pg = self.page(buf, p)
            if pg is None:
                return last
            if pg.next >= off or pg.next <= p:
                return p
            chain[pg.next] = p
            last = p
            p = pg.next

    def last_start(self, buf, chain):
        """章の最後のページの始まり。ページが無ければ None。"""
        return self.prev_start(buf, len(buf) + 1, chain)
