# cslither: カラースリザーリンク（Kindle Colorsoft 用、縦向き）
#
# 点と点をつないで 1 つの輪を作る。数字はそのマスのまわりに引く線の本数。同じ色のマスは全部、輪の同じ側（内か外か）。
# 2 色の問題は必ず反対側、3 色の問題はどれか 2 色が同じ側で残りの 1 色だけが反対側。
# 点・線・×の大きさと、線の出し方は、白黒版のスリザーリンク（apps/slither）に合わせている。
#
# 画面は論理座標 632x840（1 ドット = 画面の 2 ドットで、1264x1680 に余白なし）:
#   上の段     一覧 / 題 / 色を消す / 画面をきれいにする
#   真ん中     盤（まわりに、盤の外の色の丸を並べる所がある）
#   その下     説明・ヒントの文
#   下の 2 段   線・色の丸・戻す・最初から / 色を変える・盤の外・ヒント・確認
#
# 電子ペーパーの書き換え（実行環境 _lcd の flush のきまり）:
#   - 1 回の endWrite() で、描いた所をまとめて囲む 1 つの四角が書き換わる
#   - その四角に色があると、カラー用の点滅する書き換え（GCC16）になる。白黒だけなら速い書き換え（DU）が使える
#   - その四角に灰色が 1 ドットでもあると、速い書き換え（DU / A2）は使えず、遅い GL16 になる
#   なので、白黒版（apps/slither）と同じように、盤を 点のまわり・辺の帯・マスの内側 の重ならない 3 つに分けて、変わった所だけを
#   描く。色はマスの内側だけ、灰色は何も付けていない辺の帯だけに出す。線・バツを付ける書き換えは白黒だけで済む。

import gc
import time

import kindle
import M5
import launcher
from launcher import gfx
from launcher.nap import nap

import sdata
from sdata import ANTI, COLORS, CROSS, EMPTY, LINE

W, H = 632, 840
M5.set_logical(W, H)
M5.Lcd.setRotation(0)

SAVE_IDLE_MS = 5000  # 変えてからこれだけ触らなければ、途中の盤面を残す
LONG_MS = 400  # 辺をこれだけ押し続けると、いきなりバツになる

BG, FG = 0xFFFFFF, 0x000000
GUIDE = 0x808080  # まだ何も付けていない辺の細い線（白黒版のスリザーリンクと同じ濃さ）
INSIDE = 0xC8C8C8  # クリアしたときの輪の内側
PICTURE = {  # 絵の出る問題の、輪の内側の色
    "ねこ": 0x202020, "ハート": 0xE00010, "さかな": 0x0028D0, "おうち": 0xE00010, "あひる": 0xFFD000,
    "きのこ": 0xE00010, "くじら": 0x0028D0, "かさ": 0x0028D0, "うさぎ": 0xFFD000, "ツリー": 0x30C040,
}

# 字は、画面のドットのまま描くもの（42・28 ドット）。前の版の実行環境に無いときは、伸び縮みさせる字で代える
BIG = getattr(M5.Lcd.FONTS, "Dot42", M5.Lcd.FONTS.EFontJA24)
SMALL = getattr(M5.Lcd.FONTS, "Dot28", M5.Lcd.FONTS.EFontJA16)

HDR = 56
M = 8  # 画面の端の余白
ROW_H = 48  # 下の道具の 1 段
ROW2_Y = H - ROW_H - 6
ROW1_Y = ROW2_Y - ROW_H - 6
MSG_H = 84  # 説明・ヒントの文。大きい字で 3 行か、小さい字で 5 行
MSG_Y = ROW1_Y - MSG_H - 4
AREA_Y = HDR + 2  # 盤を置く所
AREA_H = MSG_Y - 2 - AREA_Y

BACK = (0, 0, 116, HDR)  # 左上のボタンを触れる範囲
CLEAN = (W - 72, 6, 64, HDR - 12)
EXTRA = (CLEAN[0] - 8 - 116, 6, 116, HDR - 12)  # 色を消す / 次へ / もう一度

HOWTO = "触ると線→×→消す、長押しで×、なぞると続けて線。線の数が合った数字を長押しすると、残りが×。"


class Quit(Exception):
    pass


# ---------------------------------------------------------------- 描画の小物


class drawing:
    """with の間に描いたものを、まとめて 1 回の書き換えで出す。"""

    def __init__(self, mode="quality"):
        self.mode = mode

    def __enter__(self):
        gfx.epd_mode(self.mode)
        M5.Lcd.startWrite()

    def __exit__(self, *_):
        M5.Lcd.endWrite()


def wait_epd():
    """出した書き換えが終わるまで待つ。"""
    if not M5.SIM:
        kindle.fb_wait()


def wipe():
    """画面全体を黒→白で点滅させて、残像を消す（このあと呼んだ側が描く）。

    Kindle では書き換えの終わりを待たずに次へ進むので、gfx.flash() のように続けて出すと、黒が出きる前に
    次の絵に替わって残像が残る。1 つずつ終わるのを待つ。
    """
    lcd = M5.Lcd
    wait_epd()  # 最後に塗ったマスなど
    for color in (FG, BG):
        lcd.startWrite()
        lcd.fillScreen(color)
        lcd._depth -= 1
        lcd._show(True)
        wait_epd()


def _font_h(font):
    M5.Lcd.setTextSize(1)
    M5.Lcd.setFont(font)
    return M5.Lcd.fontHeight()


FONT_H = {BIG: _font_h(BIG), SMALL: _font_h(SMALL)}  # 字の高さ（論理座標）


def text(s, x, y, color=FG, align="l", font=BIG):
    lcd = M5.Lcd
    lcd.setFont(font)
    lcd.setTextSize(1)
    lcd.setTextColor(color)
    if align == "c":
        lcd.drawCenterString(s, x, y)
    elif align == "r":
        lcd.drawRightString(s, x, y)
    else:
        lcd.drawString(s, x, y)


def text_mid(s, x, y, w, h, color=FG, font=BIG):
    """箱の真ん中に書く。"""
    text(s, x + w // 2, y + (h - FONT_H[font]) // 2, color, "c", font)


def frame(x, y, w, h, t, color=FG):
    """太さ t の枠（箱の内側に描く）。"""
    lcd = M5.Lcd
    lcd.fillRect(x, y, w, t, color)
    lcd.fillRect(x, y + h - t, w, t, color)
    lcd.fillRect(x, y, t, h, color)
    lcd.fillRect(x + w - t, y, t, h, color)


def box(x, y, w, h, on=False, r=10):
    """枠付きの箱。on なら黒地。"""
    lcd = M5.Lcd
    lcd.fillRoundRect(x, y, w, h, r, FG)
    if not on:
        lcd.fillRoundRect(x + 3, y + 3, w - 6, h - 6, r - 2, BG)


def button(x, y, w, h, label, on=False, font=BIG):
    box(x, y, w, h, on)
    text_mid(label, x, y, w, h, BG if on else FG, font)


def cross(x, y, s, color, t):
    """バツ（s 四方の箱の中、太さ t）。drawLine の斜めの線はふちがぼけて灰色になり、遅い書き換えになるので、三角形で塗る。"""
    lcd = M5.Lcd
    for a, b in ((x, x + s), (x + s, x)):
        lcd.fillTriangle(a, y, a + t, y, b, y + s, color)
        lcd.fillTriangle(a + t, y, b + t, y + s, b, y + s, color)


def fold(t, font):
    """文の幅に合わせて折り返した行。句読点は行の頭に来ないよう、前の行の端にはみ出させる。"""
    lcd = M5.Lcd
    lcd.setFont(font)
    lcd.setTextSize(1)
    lines, cur, wd = [], "", 0
    size = {}
    for ch in t:
        cw = size.get(ch)
        if cw is None:
            cw = size[ch] = lcd.textWidth(ch)
        if cur and wd + cw > W - M * 2 - 12 and ch not in "。、」":
            lines.append(cur)
            cur, wd = "", 0
        cur += ch
        wd += cw
    return lines + [cur]


def hit(x, y, r):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def header(left, title, extra=None, on=False):
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, HDR, BG)
    button(M, 6, 100, HDR - 12, left)
    text(title, 122, (HDR - FONT_H[BIG]) // 2)
    if extra:
        button(*EXTRA, label=extra, on=on)
    box(*CLEAN)
    gfx.sparkle_glyph(CLEAN[0] + CLEAN[2] // 2, CLEAN[1] + CLEAN[3] // 2, 16, FG)
    lcd.fillRect(0, HDR - 3, W, 3, FG)


# ---------------------------------------------------------------- 盤


class Board:
    """盤の位置と描き方。点 (r, c) は x0 + c*cs, y0 + r*cs。"""

    def __init__(self, gm):
        self.gm = gm
        n = self.n = gm.n
        self.bare = False  # 一時的に色を消しているか
        self.cs = cs = min(92, W // (n + 1), AREA_H * 10 // (n * 10 + 9))
        self.size = cs * n
        self.x0 = (W - self.size) // 2
        self.y0 = AREA_Y + (AREA_H - self.size) // 2
        # 大きさの決め方は白黒版（apps/slither/draw.py）と同じ
        self.half = max(6, cs // 8)  # 点のまわりと辺の帯の、半分の幅
        self.t = max(4, cs // 11)  # 線の太さ
        self.dot = max(3, self.t // 2 + 1)  # 点の半径
        self.disc = min(cs * 34 // 100, cs // 2 - self.half - 6)  # 書き込みの丸の半径
        self.arm = max(3, self.half // 2)  # バツの、真ん中から端まで
        # ヒント・まちがいの印を重ねたマスと辺。次の操作で、ここだけを描き直して消す
        self.over_cells, self.over_edges = set(), set()
        w = self.n + 1
        self.vertex_edges = [[] for _ in range(w * w)]  # 点ごとの (辺, 右か左へ 1 / 上か下へ 0, 向き)
        for i, (_, _, u, v) in enumerate(gm.edges):
            flat = 1 if v == u + 1 else 0
            self.vertex_edges[u].append((i, flat, 1))
            self.vertex_edges[v].append((i, flat, -1))

    # ---- 位置

    def ends(self, i):
        """辺 i の両端の位置 (x, y, x, y)。"""
        w = self.n + 1
        _, _, u, v = self.gm.edges[i]
        return (self.x0 + u % w * self.cs, self.y0 + u // w * self.cs,
                self.x0 + v % w * self.cs, self.y0 + v // w * self.cs)

    def near_edge(self, x, y):
        """触った位置に近い辺。点の上やマスの真ん中なら None。"""
        n, cs = self.n, self.cs
        fx, fy = x - self.x0, y - self.y0
        reach, pad = cs * 45 // 100, cs // 8
        best, bd = None, reach
        r, c = (fy + cs // 2) // cs, fx // cs  # 横の辺
        if 0 <= r <= n and 0 <= c < n and pad <= fx - c * cs <= cs - pad and abs(fy - r * cs) < bd:
            best, bd = (r * (n + 1) + c, 1), abs(fy - r * cs)
        r, c = fy // cs, (fx + cs // 2) // cs  # 縦の辺
        if 0 <= r < n and 0 <= c <= n and pad <= fy - r * cs <= cs - pad and abs(fx - c * cs) < bd:
            best = (r * (n + 1) + c, n + 1)
        return None if best is None else self.gm.sv.edge_at(best[0], best[0] + best[1])

    def near_vertex(self, x, y):
        n, cs = self.n, self.cs
        return (min(n, max(0, (y - self.y0 + cs // 2) // cs)), min(n, max(0, (x - self.x0 + cs // 2) // cs)))

    def cell_at(self, x, y):
        if not (self.x0 <= x < self.x0 + self.size and self.y0 <= y < self.y0 + self.size):
            return None
        return (y - self.y0) // self.cs * self.n + (x - self.x0) // self.cs

    def number_at(self, x, y):
        """触った位置が、数字のあるマスの真ん中のあたりなら、そのマス。"""
        c = self.cell_at(x, y)
        if c is None or self.gm.clues[c] < 0:
            return None
        cx, cy = self.mid(c)
        return c if max(abs(x - cx), abs(y - cy)) <= self.cs * 28 // 100 else None

    def outside(self, x, y):
        """盤の外の、色の丸を並べる所か。"""
        return self.cell_at(x, y) is None and AREA_Y <= y < MSG_Y

    def mid(self, i):
        r, c = divmod(i, self.n)
        return self.x0 + c * self.cs + self.cs // 2, self.y0 + r * self.cs + self.cs // 2

    # ---- 描く

    def draw_cell(self, i, won=False):
        gm, lcd = self.gm, M5.Lcd
        g = self.half
        r, c = divmod(i, self.n)
        x, y, s = self.x0 + c * self.cs + g, self.y0 + r * self.cs + g, self.cs - g * 2
        cx, cy = self.mid(i)
        off = self.bare and not won
        raw = 0 if off else gm.base[i]
        k = gm.eff(raw)
        ink = FG
        lcd.fillRect(x, y, s, s, BG)
        if won and gm.stage.name:  # 絵の出る問題は、輪の内側をその絵の色で塗る（すき間も埋めて、つなげる）
            return
        # 実行環境は、描いた所より 1 ドットずつ広く書き換える。隣の辺を描いたときに色を巻き込んで点滅しないよう、内側に寄せる
        x, y, s = x + 1, y + 1, s - 2
        if k:
            lcd.fillRoundRect(x, y, s, s, 4, COLORS[k][1])
            ink = COLORS[k][2]
            if raw != k and not won:  # 色を変えたマスの、もとの色の目印
                q = max(5, self.cs // 11)
                lcd.fillCircle(x + s - q - 3, y + q + 3, q + 1, FG)
                lcd.fillCircle(x + s - q - 3, y + q + 3, q, COLORS[raw][1])
        elif won:
            if gm.inside[i]:
                lcd.fillRoundRect(x, y, s, s, 4, INSIDE)
        elif not off and gm.c[i]:
            k = gm.eff(gm.c[i])
            lcd.fillCircle(cx, cy, self.disc, COLORS[k][1])
            ink = COLORS[k][2]
        if gm.clues[i] >= 0:
            self.number(gm.clues[i], cx, cy, ink)

    def number(self, v, cx, cy, ink):
        """マスの真ん中の数字（マスの大きさに合わせた、なめらかな太めの字）。"""
        lcd = M5.Lcd
        f = M5.Lcd.FONTS
        lcd.setFont(f.DejaVu40 if self.cs >= 70 else f.DejaVu24)
        lcd.setTextSize(1)
        lcd.setTextColor(ink)
        y = cy - lcd.fontHeight() // 2
        for dx in (0, 1):  # カラーの画面では細い字が薄く見えるので、ずらして 2 度書いて太くする
            lcd.drawCenterString(str(v), cx + dx, y)

    def band(self, i):
        """辺 i の帯 (x, y, w, h)。"""
        a, b, c, d = self.ends(i)
        g = self.half
        return (a + g, b - g, c - a - g * 2, g * 2) if b == d else (a - g, b + g, g * 2, d - b - g * 2)

    def draw_edge(self, i, mark=False):
        """辺 i の帯。mark ならヒント・まちがいの枠を付ける。"""
        lcd, t, m = M5.Lcd, self.t, self.arm
        x, y, w, h = self.band(i)
        v = self.gm.e[i]
        lcd.fillRect(x, y, w, h, BG)
        if v == EMPTY:  # 両端を 1 ドット空けて、隣の線を描くときに灰色を巻き込まないようにする
            if w > h:
                lcd.fillRect(x + 1, y + h // 2, w - 2, 1, GUIDE)
            else:
                lcd.fillRect(x + w // 2, y + 1, 1, h - 2, GUIDE)
        elif v == LINE:
            if w > h:
                lcd.fillRect(x, y + h // 2 - t // 2, w, t, FG)
            else:
                lcd.fillRect(x + w // 2 - t // 2, y, t, h, FG)
        else:
            cross(x + w // 2 - m - 1, y + h // 2 - m, m * 2, FG, 2)
        if mark:
            frame(x, y, w, h, 3)

    def draw_dot(self, d):
        """点と、そこから出る線の付け根。"""
        lcd, g, t = M5.Lcd, self.half, self.t
        r, c = divmod(d, self.n + 1)
        x, y = self.x0 + c * self.cs, self.y0 + r * self.cs
        lcd.fillRect(x - g, y - g, g * 2, g * 2, BG)
        for i, flat, way in self.vertex_edges[d]:
            if self.gm.e[i] == LINE:
                if flat:
                    lcd.fillRect(x if way > 0 else x - g, y - t // 2, g, t, FG)
                else:
                    lcd.fillRect(x - t // 2, y if way > 0 else y - g, t, g, FG)
        lcd.fillCircle(x, y, self.dot, FG)

    def line_fast(self, i):
        """なぞっている間に、辺 i の線だけを描く・消す（呼ぶ側の drawing の中で）。灰色にかからない、いちばん小さい範囲で済ませる。"""
        a, b, c, d = self.ends(i)
        t, g = self.t, self.half
        if self.gm.e[i] == LINE:
            M5.Lcd.fillRect(a - t // 2, b - t // 2, c - a + t, d - b + t, FG)
        elif b == d:
            M5.Lcd.fillRect(a + g, b - t // 2, c - a - g * 2, t, BG)
        else:
            M5.Lcd.fillRect(a - t // 2, b + g, t, d - b - g * 2, BG)

    def update_edges(self, ids):
        """辺 ids を今の状態に描き直す。まっすぐ続く辺はまとめて 1 回で、ほかは別々に出す（間の色や灰色を巻き込まないように）。"""
        ids = list(ids)
        k = 0
        while k < len(ids):
            run = [ids[k]]
            _, _, u, v = self.gm.edges[ids[k]]
            step, lo, hi = v - u, u, v
            k += 1
            while k < len(ids):
                _, _, u, v = self.gm.edges[ids[k]]
                if v - u != step or not (u == hi or v == lo):
                    break
                lo, hi = min(lo, u), max(hi, v)
                run.append(ids[k])
                k += 1
            with drawing("text" if any(self.gm.e[i] == EMPTY for i in run) else "fast"):
                for i in run:
                    self.draw_edge(i)
                for d in range(lo, hi + 1, step):
                    self.draw_dot(d)

    def draw_outside(self, ring=False):
        """盤のまわりの、盤の外の色の丸。点滅する範囲が広がらないよう、4 辺を別々に出す。"""
        gm, cs, n = self.gm, self.cs, self.n
        k = 0 if self.bare else gm.eff(gm.o)
        rad = min(cs * 16 // 100, 12)
        off = self.half + rad + 3  # 盤のふちの辺の帯にかからない所
        for side in range(4):
            with drawing():
                for j in range(n):
                    t = j * cs + cs // 2
                    x, y = ((self.x0 + t, self.y0 - off), (self.x0 + t, self.y0 + self.size + off),
                            (self.x0 - off, self.y0 + t), (self.x0 + self.size + off, self.y0 + t))[side]
                    M5.Lcd.fillRect(x - rad - 1, y - rad - 1, rad * 2 + 3, rad * 2 + 3, BG)
                    if k:
                        if ring:
                            M5.Lcd.fillCircle(x, y, rad + 1, FG)
                        M5.Lcd.fillCircle(x, y, rad - (2 if ring else 0), COLORS[k][1])

    def draw(self, won=False):
        """盤全体（呼ぶ側の drawing の中で）。"""
        gm, lcd = self.gm, M5.Lcd
        n, cs = self.n, self.cs
        lcd.fillRect(0, AREA_Y, W, AREA_H, BG)
        if won and gm.stage.name:
            color = PICTURE.get(gm.stage.name, INSIDE)
            for i in range(n * n):
                if gm.inside[i]:
                    r, c = divmod(i, n)
                    lcd.fillRect(self.x0 + c * cs, self.y0 + r * cs, cs, cs, color)
        else:
            for i in range(n * n):
                self.draw_cell(i, won)
        if won:
            t = self.t + 2
            for i, v in enumerate(gm.e):
                if v == LINE:
                    a, b, c, d = self.ends(i)
                    lcd.fillRect(a - t // 2, b - t // 2, c - a + t, d - b + t, FG)
            return
        for i in range(len(gm.edges)):
            self.draw_edge(i)
        for d in range((n + 1) * (n + 1)):
            self.draw_dot(d)
        self.draw_outside()
        self.over_cells, self.over_edges = set(), set()

    def clear_over(self):
        """ヒント・まちがいの印を、重ねた所だけ描き直して消す。"""
        cells, edges = self.over_cells, self.over_edges
        self.over_cells, self.over_edges = set(), set()
        self.update_edges(sorted(edges))
        for c in cells:
            with drawing("quality" if self.gm.base[c] or self.gm.c[c] else "text"):
                self.draw_cell(c)

    def draw_over(self, marks=(), cells=(), path=(), bad_cells=()):
        """ヒント・まちがいの印を重ねる。"""
        lcd, cs = M5.Lcd, self.cs
        self.over_cells.update(cells)
        self.over_cells.update(bad_cells)
        self.over_cells.update(a for a in path if a < self.n * self.n)
        self.over_edges.update(marks)
        pts = self.path_points(path)
        for i in marks:
            self.draw_edge(i, True)
        for i in cells:
            x, y = self.mid(i)
            s = cs // 2 - self.half - 3
            self.ring(x - s, y - s, s * 2)
        for i in bad_cells:
            x, y = self.mid(i)
            for q in range(4):
                lcd.drawCircle(x, y, self.disc + q, FG)
        self.draw_path(path, pts)

    def ring(self, x, y, s):
        """ヒントが見ているマスの、点線の枠。"""
        q = max(4, s // 9)
        for k in range(0, s, q * 2):
            ln = min(q, s - k)
            for r in ((x + k, y, ln, 3), (x + k, y + s - 3, ln, 3), (x, y + k, 3, ln), (x + s - 3, y + k, 3, ln)):
                M5.Lcd.fillRect(*r, FG)

    def path_points(self, path):
        """番号の道の点線の位置。重なるマスと辺を over_* に足しておく。"""
        out, pts, g, w = self.n * self.n, [], self.half, self.n + 1
        for a, b in zip(path, path[1:]):
            if a >= out or b >= out:
                continue
            (x0, y0), (x1, y1) = self.mid(a), self.mid(b)
            k = max(1, max(abs(x1 - x0), abs(y1 - y0)) // 11)
            for j in range(k + 1):
                x, y = x0 + (x1 - x0) * j // k, y0 + (y1 - y0) * j // k
                pts.append((x, y))
                fx, fy = x - self.x0, y - self.y0
                for px, py in ((fx - 5, fy - 5), (fx + 5, fy - 5), (fx - 5, fy + 5), (fx + 5, fy + 5)):
                    self.over_cells.add(py // self.cs * self.n + px // self.cs)
                r, c = (fy + self.cs // 2) // self.cs, (fx + self.cs // 2) // self.cs  # 近い点
                up, side = abs(fy - r * self.cs) < g + 5, abs(fx - c * self.cs) < g + 5
                if up and side:
                    self.over_edges.update(e for e, _, _ in self.vertex_edges[r * w + c])
                elif up:
                    self.over_edges.add(self.gm.sv.edge_at(r * w + fx // self.cs, r * w + fx // self.cs + 1))
                elif side:
                    self.over_edges.add(self.gm.sv.edge_at(fy // self.cs * w + c, (fy // self.cs + 1) * w + c))
        return pts

    def draw_path(self, path, pts):
        """番号の道: マスの真ん中どうしを点線でつなぎ、左上に番号を付ける。"""
        lcd = M5.Lcd
        for x, y in pts:
            lcd.fillCircle(x, y, 4, BG)
            lcd.fillCircle(x, y, 3, FG)
        rad = 10
        for j, a in enumerate(path):
            if a < self.n * self.n:
                x, y = self.mid(a)
                s = self.cs // 2 - self.half - rad - 2
                lcd.fillCircle(x - s, y - s, rad + 2, BG)
                lcd.fillCircle(x - s, y - s, rad, FG)
                text(str(j + 1), x - s, y - s - FONT_H[SMALL] // 2, BG, "c", SMALL)


# ---------------------------------------------------------------- 入力


class Input:
    """タッチとページ送りボタンを、("down" / "move" / "up", x, y) と ("A",) / ("C",) にする。"""

    def __init__(self):
        self.ignore()

    def ignore(self):
        """今触っている指は、離すまで数えない（画面が替わったとき）。"""
        self.touching = True
        self.armed = False
        self.last = (0, 0)

    def poll(self):
        M5.update()
        if M5.BtnA.wasPressed():
            return ("A",)
        if M5.BtnC.wasPressed():
            return ("C",)
        if M5.Touch.getCount() > 0:
            p = (M5.Touch.getX(), M5.Touch.getY())
            if not self.touching:
                self.touching = self.armed = True
                self.last = p
                return ("down",) + p
            if self.armed and p != self.last:
                self.last = p
                return ("move",) + p
        elif self.touching:
            self.touching = False
            if self.armed:
                self.armed = False
                return ("up",) + self.last
        return None

    def tap(self):
        """離したときの位置 (x, y) か、ボタン ("A",) / ("C",) を待つ。"""
        while True:
            ev = self.poll()
            if ev is None:
                nap(20)
            elif ev[0] == "up":
                return ev[1:]
            elif len(ev) == 1:
                return ev


# ---------------------------------------------------------------- アプリ

LIST_COLS = 5
LIST_ROWS = 10
TAB_Y, TAB_H = HDR + 8, 56
TILES_Y = TAB_Y + TAB_H + 12
TILE_GAP = 6
TILE_W = (W - M * 2 - TILE_GAP * (LIST_COLS - 1)) // LIST_COLS
TILE_H = (H - M - TILES_Y - TILE_GAP * (LIST_ROWS - 1)) // LIST_ROWS


class App:
    def __init__(self):
        self.inp = Input()
        self.stages = sdata.load_stages(launcher.app_dir() + "/stages.txt")
        self.store = sdata.Store()
        self.store.last = min(max(0, self.store.last), len(self.stages) - 1)
        # 大きさごとのまとまり [(N, 最初の番号, 数)]（stages.txt は大きさ順。1 つは 1 ページに収まる 50 問まで）
        self.groups = []
        for i, st in enumerate(self.stages):
            if self.groups and self.groups[-1][0] == st.n:
                g = self.groups[-1]
                self.groups[-1] = (g[0], g[1], g[2] + 1)
            else:
                self.groups.append((st.n, i, 1))

    def run(self):
        i = self.store.last
        screen = "play" if str(i) in self.store.play else "list"
        while True:
            gc.collect()
            self.inp.ignore()
            if screen == "list":
                screen, i = self.choose()
            elif screen == "view":
                screen, i = self.view(i, False)
            elif screen == "cleared":
                screen, i = self.view(i, True)
            else:
                screen, i = self.play(i)

    def group_of(self, i):
        for k, (_, first, cnt) in enumerate(self.groups):
            if first <= i < first + cnt:
                return k
        return 0

    def title(self, i):
        n, first, _ = self.groups[self.group_of(i)]
        return "%d×%d　No.%d" % (n, n, i - first + 1)

    # ------------------------------------------------------------ 一覧

    def tab_rect(self, t):
        w = (W - M * 2 + 8) // len(self.groups)
        return M + t * w, TAB_Y, w - 8, TAB_H

    def tile_rect(self, k):
        r, c = divmod(k, LIST_COLS)
        return M + c * (TILE_W + TILE_GAP), TILES_Y + r * (TILE_H + TILE_GAP), TILE_W, TILE_H

    def draw_tile(self, k, i):
        lcd, st = M5.Lcd, self.stages[i]
        x, y, w, h = self.tile_rect(k)
        box(x, y, w, h)
        if i in self.store.clear:  # クリアした問題は、輪の内側の形を小さく出す
            n = st.n
            s = (h - 14) // n
            px, py = x + 9, y + (h - s * n) // 2
            color = PICTURE.get(st.name, FG)
            for j, v in enumerate(st.inside()):
                if v:
                    lcd.fillRect(px + j % n * s, py + j // n * s, s, s, color)
            tx = px + s * n + 2
            tw = x + w - 5 - tx
            playing = str(i) in self.store.play
            text_mid(str(k + 1), tx, y + 4, tw, h // 2 - 2, FG, SMALL)
            text_mid("途中" if playing else "済", tx, y + h // 2 - 2, tw, h // 2 - 2, FG, SMALL)
            return
        text_mid(str(k + 1), x + 4, y, 46, h)
        if str(i) in self.store.play:
            text_mid("途中", x + 50, y, w - 56, h, FG, SMALL)
            return
        for j in range(st.k):  # 使う色の数だけ、色の四角
            lcd.fillRoundRect(x + 54 + j * 20, y + h // 2 - 8, 16, 16, 3, COLORS[j + 1][1])

    def draw_list(self, tab):
        _, first, cnt = self.groups[tab]
        with drawing():
            M5.Lcd.fillScreen(BG)
            header("終了", "カラースリザーリンク　%d / %d" % (len(self.store.clear), len(self.stages)))
            for t, (gn, gf, gc_) in enumerate(self.groups):
                x, y, w, h = self.tab_rect(t)
                box(x, y, w, h, t == tab)
                ink = BG if t == tab else FG
                done = sum(1 for i in range(gf, gf + gc_) if i in self.store.clear)
                text("%d×%d" % (gn, gn), x + w // 2, y + 5, ink, "c")
                text("%d / %d" % (done, gc_), x + w // 2, y + 34, ink, "c", SMALL)
            for k in range(cnt):
                self.draw_tile(k, first + k)

    def choose(self):
        st = self.store
        tab = self.group_of(st.last)
        self.draw_list(tab)
        while True:
            t = self.inp.tap()
            new = tab
            if len(t) == 1:  # ページ送りボタン
                new += -1 if t[0] == "A" else 1
            else:
                x, y = t
                if hit(x, y, BACK):
                    st.save()
                    raise Quit()
                if hit(x, y, CLEAN):
                    launcher.clean_screen(lambda: self.draw_list(tab))
                    continue
                for k in range(len(self.groups)):
                    if hit(x, y, self.tab_rect(k)):
                        new = k
                _, first, cnt = self.groups[tab]
                for k in range(cnt):
                    if hit(x, y, self.tile_rect(k)):
                        i = st.last = first + k
                        return ("view" if i in st.clear and str(i) not in st.play else "play"), i
            if new != tab and 0 <= new < len(self.groups):
                tab = new
                self.draw_list(tab)

    # ------------------------------------------------------------ できあがり（クリアしたとき・一覧から見るとき）

    def view(self, i, now):
        stage = self.stages[i]
        gm = sdata.Game(stage)
        gm.e = [v if v == LINE else EMPTY for v in gm.sol]
        board = Board(gm)
        last = i == len(self.stages) - 1
        extra = (None if last else "次へ") if now else "もう一度"

        def draw():
            wipe()
            with drawing():
                M5.Lcd.fillScreen(BG)
                header("一覧", "クリア！" if now else self.title(i), extra)
                board.draw(True)
                t = ("「%s」でした。" % stage.name) if stage.name else "輪の内側のマスを灰色にしました。"
                text(t, W // 2, MSG_Y + 10, FG, "c")

        draw()
        while True:
            t = self.inp.tap()
            if len(t) == 1:
                continue
            if hit(t[0], t[1], BACK):
                return "list", i
            if hit(t[0], t[1], CLEAN):
                draw()
            elif extra and hit(t[0], t[1], EXTRA):
                return "play", i + 1 if now else i

    # ------------------------------------------------------------ 遊ぶ

    def tools(self, gm):
        """下の 2 段の道具 [(名前, 箱)]。名前は 0（線）/ 色の番号 / "undo" など / (もと, 変えた後)。"""
        r1 = [0] + gm.pens() + ["undo", "reset"]
        r2 = (list(sdata.MERGES) if len(gm.ks) == 3 else []) + ["out", "hint", "check"]
        out = []
        for names, y in ((r1, ROW1_Y), (r2, ROW2_Y)):
            w = (W - M * 2 + 6) // len(names)
            out += [(name, (M + k * w, y, w - 6, ROW_H)) for k, name in enumerate(names)]
        return out

    def draw_tool(self, gm, name, r):
        x, y, w, h = r
        lcd = M5.Lcd
        cy = y + h // 2
        if isinstance(name, tuple):  # 色を変える
            on = gm.m == name
            box(x, y, w, h, on)
            for k, dx in ((name[0], -26), (name[1], 26)):
                lcd.fillCircle(x + w // 2 + dx, cy, 13, BG)
                lcd.fillCircle(x + w // 2 + dx, cy, 11, COLORS[k][1])
            text_mid("→", x, y, w, h, BG if on else FG, SMALL)
        elif name == "out":
            k = gm.eff(gm.o)
            box(x, y, w, h)
            if k:
                lcd.fillCircle(x + w - 20, cy, 11, COLORS[k][1])
                text_mid("盤の外", x, y, w - 28, h, FG, SMALL)
            else:
                text_mid("盤の外 ？", x, y, w, h, FG, SMALL)
        elif isinstance(name, str):
            label, font = {"undo": ("戻す", BIG), "reset": ("最初から", SMALL), "hint": ("ヒント", BIG),
                           "check": ("確認", BIG)}[name]
            button(x, y, w, h, label, False, font)
        elif name == 0:
            box(x, y, w, h, self.pen == 0)
            text_mid("線", x, y, w, h, BG if self.pen == 0 else FG)
        else:
            on = self.pen == name
            box(x, y, w, h, on)
            lcd.fillCircle(x + 24, cy, 15, BG)
            lcd.fillCircle(x + 24, cy, 13, COLORS[name][1])
            text_mid(COLORS[name][0], x + 36, y, w - 40, h, BG if on else FG, SMALL if name == ANTI else BIG)

    def play(self, i):
        st, lcd = self.store, M5.Lcd
        gm = sdata.Game(self.stages[i], st.play.get(str(i)))
        board = Board(gm)
        st.last = i
        self.pen = 0  # 0 は線、それ以外は書き込む色
        ringed = [False]  # 盤の外の丸に、まちがいの枠を付けているか
        marked = [False]  # ヒント・まちがいの印が盤に出ているか
        shown = [None]  # 出している文
        dirty = [False, 0]  # 残していない変更があるか・その時刻
        rules = ("同じ色のマスは、全部が輪の同じ側です。", "赤と青は必ず反対側です。", "3色のうち2色が同じ側で、残りの1色だけが反対側です。")
        guide = HOWTO if gm.stage.k == 1 else rules[gm.stage.k - 1] + HOWTO

        def say(t):
            if t == shown[0]:
                return
            shown[0] = t
            with drawing("text"):
                lcd.fillRect(0, MSG_Y, W, ROW1_Y - MSG_Y, BG)
                # 大きい字で入り切らない長いヒントだけ、小さい字にする
                lines = fold(t, BIG)
                font, lh = (BIG, MSG_H // 3 - 1) if len(lines) <= 3 else (SMALL, MSG_H // 5)
                for k, ln in enumerate(lines if font == BIG else fold(t, SMALL)[:5]):
                    for dx in ((0,) if font == BIG else (0, 1)):  # 小さい字は、薄く見えないよう 2 度書いて太くする
                        text(ln, M + 2 + dx, MSG_Y + k * lh, FG, "l", font)

        def draw_tools(only=None):
            for name, r in self.tools(gm):
                if only is None or name in only:
                    with drawing():
                        self.draw_tool(gm, name, r)

        def draw_tools_all():
            with drawing():
                lcd.fillRect(0, ROW1_Y, W, H - ROW1_Y, BG)
                for name, r in self.tools(gm):
                    self.draw_tool(gm, name, r)

        def draw_head():
            header("一覧", self.title(i), "色を戻す" if board.bare else "色を消す", board.bare)

        def draw_board():
            with drawing():
                board.draw()
            marked[0] = False

        def draw_marks(**kw):
            """前の印を消して、ヒント・まちがいの印を重ねる。"""
            board.clear_over()
            with drawing():
                board.draw_over(**kw)
            marked[0] = True

        def draw_all():
            with drawing():
                lcd.fillScreen(BG)
                draw_head()
                board.draw()
                for name, r in self.tools(gm):
                    self.draw_tool(gm, name, r)
            marked[0] = False
            t, shown[0] = shown[0] or guide, None
            say(t)

        def set_bare(on):
            if board.bare != on:
                board.bare = on
                with drawing("text"):
                    draw_head()
                return True
            return False

        def changed():
            dirty[:] = [True, time.ticks_ms()]

        def clear_marks():
            """ヒントの印を消してから次の操作をする。"""
            if marked[0]:
                marked[0] = False
                board.clear_over()
                if ringed[0]:
                    ringed[0] = False
                    board.draw_outside()
                say(guide)

        def keep():
            st.set_play(i, gm.encode())
            st.save()
            dirty[0] = False

        def set_edge(e, to=None):
            was = gm.e[e]
            gm.tap_edge(e, to)
            if gm.e[e] != was:
                board.update_edges((e,))
                changed()

        def redraw_cells(cells):
            for c in cells:
                with drawing():
                    board.draw_cell(c)

        def set_pen(p):
            old, self.pen = self.pen, p
            if p and set_bare(False):
                draw_board()
            draw_tools((old, p))
            say("白いマスを触ると丸が付きます（もう一度で消えます）。なぞると続けて付けられます。盤の外を触ると、盤の外の色になります。"
                if p else guide)

        def do_hint():
            bad, cells, out, merge = gm.wrong()
            if set_bare(False):
                draw_board()
            if merge:
                clear_marks()
                return say(gm.merge_error())
            if bad:
                draw_marks(marks=bad)
                return say("先に、まちがいが%dか所あります（枠で囲んだ所）。" % len(bad))
            t = time.ticks_ms()
            h = gm.hint()
            print("cslither: hint in %d ms" % time.ticks_diff(time.ticks_ms(), t))
            if not h:
                return say("今の盤から言えるヒントが見つかりませんでした。")
            draw_marks(marks=[h["e"]] if "e" in h else (), cells=h["cells"], path=h.get("path") or ())
            say(h["t"])

        def do_check():
            bad, cells, out, merge = gm.wrong()
            if set_bare(False):
                draw_board()
            draw_marks(marks=bad, bad_cells=cells)
            if out:
                board.draw_outside(True)
                ringed[0] = True
            cnt = len(bad) + len(cells) + (1 if out else 0)
            t = gm.merge_error() if merge else ""
            if cnt:
                t += "まちがいが%dか所あります（枠で囲んだ所）。" % cnt
            say(t or "ここまで全部合っています。")

        def do_tool(name):
            if name == "hint":
                return do_hint()
            if name == "check":
                return do_check()
            if name == 0 or isinstance(name, int):
                clear_marks()
                if name != self.pen:
                    set_pen(name)
                return
            if name == "out":
                clear_marks()
                if set_bare(False):
                    draw_board()
                gm.next_outside()
                board.draw_outside()
                draw_tools(("out",))
                return changed()
            if name == "undo":
                before = (gm.e, gm.c, gm.o, gm.m)
                if not gm.undo():
                    return
                changed()
                clear_marks()
                if gm.m != before[3]:
                    if self.pen not in [0] + gm.pens():
                        self.pen = gm.eff(self.pen)
                    draw_board()
                    say(guide)
                    return draw_tools_all()
                board.update_edges([e for e, v in enumerate(before[0]) if gm.e[e] != v])
                redraw_cells([c for c, v in enumerate(before[1]) if gm.c[c] != v])
                if gm.o != before[2]:
                    board.draw_outside()
                    draw_tools(("out",))
                return say(guide)
            if name == "reset":
                gm.reset()
            else:  # 色を変える
                gm.set_merge(name)
                set_bare(False)
            if self.pen not in [0] + gm.pens():
                self.pen = gm.eff(self.pen)
            changed()
            draw_board()
            draw_tools_all()
            if name == "reset":
                say("最初の盤に戻しました。「戻す」で取り消せます。")
            elif gm.m:
                say("%sを%sに変えました。角の小さな丸が、もとの色の目印です。もう一度押すと戻ります。"
                    % (COLORS[name[0]][0], COLORS[name[1]][0]))
            else:
                say("%sをもとに戻しました。" % COLORS[name[0]][0])

        draw_all()
        mode = None  # 触っている間の動き: "edge" / "draw"（なぞって線） / "pen"（色の丸） / "btn"
        start = last = (0, 0)
        down_at = 0
        edge = vertex = None
        to = None  # なぞって続けて付ける状態
        drawn = []  # なぞって変えた辺（離したらきれいに描き直す）
        cells = []  # 色を付けているマス（離したら色を塗る）

        def pen_cell(c):
            """なぞっている間は、点滅しない白黒の輪だけを出す。"""
            if c is None or gm.base[c] or c in cells or gm.eff(gm.c[c]) == to:
                return
            gm.c[c] = to
            cells.append(c)
            x, y = board.mid(c)
            with drawing("fast"):  # 色を塗る所に黒を出すと跡が残るので、丸の外側に出す
                for q in range(1, 4):
                    lcd.drawCircle(x, y, board.disc + q, FG)

        while True:
            ev = self.inp.poll()
            if ev is None:
                now = time.ticks_ms()
                if mode == "edge" and time.ticks_diff(now, down_at) > LONG_MS:
                    mode = "done"  # 長押し
                    num = board.number_at(*start)
                    if num is not None:  # 数字の上: 線の数が合っていれば、残りの辺を全部バツに
                        ids = gm.cross_rest(num)
                        if ids:
                            board.update_edges(ids)
                            changed()
                    elif edge is not None:  # 辺の近く: いきなりバツ（バツなら消す）
                        set_edge(edge, EMPTY if gm.e[edge] == CROSS else CROSS)
                elif mode is None and dirty[0] and time.ticks_diff(now, dirty[1]) > SAVE_IDLE_MS:
                    keep()
                nap(10)
                continue
            kind = ev[0]

            if kind == "down":
                start = last = ev[1:]
                down_at = time.ticks_ms()
                x, y = start
                if not AREA_Y <= y < MSG_Y:
                    mode = "btn"
                    continue
                clear_marks()
                if self.pen:
                    mode, cells, to = "pen", [], None
                    c = board.cell_at(x, y)
                    if c is None:
                        mode = "out"
                    elif not gm.base[c]:
                        gm.begin()
                        to = 0 if gm.eff(gm.c[c]) == self.pen else self.pen
                        pen_cell(c)
                    else:
                        gm.begin()
                        to = self.pen
                else:
                    mode = "edge"
                    edge = board.near_edge(x, y)
                    vertex, to, drawn = board.near_vertex(x, y), None, []

            elif kind == "move":
                x, y = ev[1:]
                if mode == "pen":
                    dx, dy = x - last[0], y - last[1]
                    k = max(1, max(abs(dx), abs(dy)) * 4 // board.cs)
                    for j in range(1, k + 1):  # 速くなぞっても飛ばさない
                        pen_cell(board.cell_at(last[0] + dx * j // k, last[1] + dy * j // k))
                elif mode == "edge" and max(abs(x - start[0]), abs(y - start[1])) > board.cs * 45 // 100:
                    mode = "draw"
                last = (x, y)
                new = []
                while mode == "draw":  # 指が次の点に近づくたびに、その間に線を引く
                    r, c = vertex
                    dx, dy = x - board.x0 - c * board.cs, y - board.y0 - r * board.cs
                    if max(abs(dx), abs(dy)) < board.cs * 65 // 100:
                        break
                    nr, nc = (r, c + (1 if dx > 0 else -1)) if abs(dx) > abs(dy) else (r + (1 if dy > 0 else -1), c)
                    if not (0 <= nr <= gm.n and 0 <= nc <= gm.n):
                        break
                    w = gm.n + 1
                    e = gm.sv.edge_at(r * w + c, nr * w + nc)
                    if to is None:
                        gm.begin()
                        to = EMPTY if gm.e[e] == LINE else LINE
                    # 線を引くときは全部を線に、消すときは線だけを消す（バツは残す。白黒版と同じ）
                    if gm.e[e] != to and (to == LINE or gm.e[e] == LINE):
                        gm.e[e] = to
                        drawn.append(e)
                        new.append(e)
                    vertex = (nr, nc)
                if new:  # まとめて 1 回で、いちばん速い白黒の書き換えで出す。離したときにきれいに描き直す
                    with drawing("fastest"):
                        for e in new:
                            board.line_fast(e)
                    changed()

            elif kind == "up":
                was_mode, mode = mode, None
                if was_mode == "edge" and edge is not None:
                    set_edge(edge)
                elif was_mode == "draw":
                    board.update_edges(drawn)
                    if not drawn and to is not None:
                        gm.hist.pop()  # 何も変わらなかった
                elif was_mode == "pen":
                    if cells:
                        redraw_cells(cells)
                        changed()
                    elif gm.hist:
                        gm.hist.pop()  # 何も変わらなかった
                elif was_mode == "out" and board.outside(*last):
                    gm.begin()
                    gm.o = 0 if gm.eff(gm.o) == self.pen else self.pen
                    board.draw_outside()
                    draw_tools(("out",))
                    changed()
                elif was_mode == "btn":
                    x, y = start
                    if hit(x, y, BACK):
                        keep()
                        return "list", i
                    if hit(x, y, CLEAN):
                        launcher.clean_screen(draw_all)
                    elif hit(x, y, EXTRA):
                        set_bare(not board.bare)
                        if board.bare and self.pen:
                            old, self.pen = self.pen, 0
                            draw_tools((old, 0))
                        draw_board()
                        say(guide)
                    for name, r in self.tools(gm):
                        if hit(x, y, r):
                            do_tool(name)
                            break
                if gm.solved():
                    st.clear.add(i)
                    st.set_play(i, None)
                    st.save()
                    return "cleared", i

            elif kind == "A":  # ページ送りボタン: 1 手戻す / 道具を替える
                do_tool("undo")
            elif kind == "C":
                ps = [0] + gm.pens()
                do_tool(ps[(ps.index(self.pen) + 1) % len(ps)])


def main():
    try:
        App().run()
    except Quit:
        pass
    finally:
        M5.set_logical(540, 960)
    launcher.home()


main()
