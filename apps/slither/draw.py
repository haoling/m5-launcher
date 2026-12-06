# スリザーリンク: 画面（M5Paper の縦 540x960、16 階調の電子ペーパー）

import M5
from launcher import gfx

W = 540
H = 960
BG = 0xFFFFFF
FG = 0x000000
GRID = 0x808080

LIGHT = 0x808080  # まだ何も無い辺の細い線（クイーン置きのマスの線と同じ濃さ。薄いと電子ペーパーでは消えかける）
SOFT = 0xA0A0A0  # 合った数字（おたすけ）
HINT = 0xB0B0B0  # ヒントの辺の地

# 画面の配置
HDR = 72
BOARD_Y = 92
BOARD_MAX = 500  # 盤（外側の点を含めた幅）の最大
STATUS_Y = 618
NAV_Y = 676
NAV_H = 80
TOOL_Y = 852
TOOL_H = 88

# 一覧の配置
TAB_Y = 84
TAB_H = 84
GRID_Y = 192
COLS = 5
ROWS = 7
PER_PAGE = COLS * ROWS
STAGE_W = 96
STAGE_H = 86
PAGER_Y = 852


def init():
    lcd = M5.Lcd
    if lcd.width() > lcd.height():  # 縦向きで使う
        lcd.setRotation((lcd.getRotation() + 1) % 4)


def font():
    f = gfx.font(gfx.LARGE)
    M5.Lcd.setFont(f)
    M5.Lcd.setTextSize(1)
    return f


def text(s, x, y, color=FG, align="c"):
    lcd = M5.Lcd
    font()
    lcd.setTextColor(color, color)  # 文字色と背景色が同じだと背景を塗らない
    w = lcd.textWidth(s)
    left = x if align == "l" else (x - w if align == "r" else x - w // 2)
    lcd.drawString(s, left, y)


def button(x, y, w, h, label, on=False):
    """枠付きのボタン。on なら黒地に白い字。"""
    lcd = M5.Lcd
    lcd.fillRoundRect(x, y, w, h, 12, FG)
    if not on:
        lcd.fillRoundRect(x + 3, y + 3, w - 6, h - 6, 10, BG)
    th = gfx.font_h(font())
    if "\n" in label:
        a, b = label.split("\n", 1)
        text(a, x + w // 2, y + h // 2 - th - 2, BG if on else FG)
        text(b, x + w // 2, y + h // 2 + 2, BG if on else FG)
    else:
        text(label, x + w // 2, y + (h - th) // 2, BG if on else FG)


def arrow_button(x, y, w, h, left, label):
    """三角と文字のボタン（日本語フォントに ◀ ▶ が無いので三角は図形で描く）。"""
    lcd = M5.Lcd
    lcd.fillRoundRect(x, y, w, h, 12, FG)
    lcd.fillRoundRect(x + 3, y + 3, w - 6, h - 6, 10, BG)
    th = gfx.font_h(font())
    tw = lcd.textWidth(label)
    gap = 14
    total = 20 + gap + tw
    sx = x + (w - total) // 2
    cy = y + h // 2
    if left:
        gfx.arrow(sx + 10, cy, 20, True, FG)
        text(label, sx + 20 + gap, y + (h - th) // 2, FG, "l")
    else:
        text(label, sx, y + (h - th) // 2, FG, "l")
        gfx.arrow(sx + tw + gap + 10, cy, 20, False, FG)


POWER = (W - 124, 8, 116, HDR - 16)  # 右上の電源ボタン（時計セイバーモードの間は時計の絵）


def header(left, title, right="power"):
    """上の帯: 左右に小さなボタン、真ん中に題。right が "power" なら電源ボタン。"""
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, HDR, BG)
    if left:
        button(8, 8, 116, HDR - 16, left)
    if right == "power":
        gfx.power_button(*POWER)
    elif right:
        button(W - 124, 8, 116, HDR - 16, right)
    text(title, W // 2, (HDR - gfx.font_h(font())) // 2)
    lcd.fillRect(0, HDR - 2, W, 2, FG)


def hit(x, y, rx, ry, rw, rh):
    return rx <= x < rx + rw and ry <= y < ry + rh


# ---------------------------------------------------------------- 盤面


def num_font(cs):
    """マスの大きさに合う数字のフォント。"""
    fonts = M5.Lcd.FONTS
    names = ("DejaVu56", "DejaVu40", "DejaVu24", "DejaVu18") if cs >= 90 else (
        ("DejaVu40", "DejaVu24", "DejaVu18") if cs >= 62 else ("DejaVu24", "DejaVu18"))
    for n in names:
        f = getattr(fonts, n, None)
        if f is not None:
            return f
    return gfx.font(gfx.LARGE)


class Board:
    """盤面の位置と描き方。

    盤を、点のまわり（HB*2 四方）・辺（点と点の間の帯）・マスの内側 に分けて、
    見た目が変わった所だけを描き直す（分けた所どうしは重ならない）。
    """

    def __init__(self, game):
        self.g = game
        n = max(game.rows, game.cols)
        cs = (BOARD_MAX - 20) // n
        self.cs = cs
        self.hb = max(6, cs // 8)  # 点のまわりと辺の帯の、半分の幅
        self.t = max(5, cs // 11)  # 線の太さ
        self.x0 = (W - cs * game.cols) // 2
        self.y0 = BOARD_Y + (BOARD_MAX - cs * game.rows) // 2
        self.font = num_font(cs)
        self.shown_e = {}
        self.shown_d = {}
        self.shown_c = {}

    # ------------------------------------------------------------ 位置

    def dot_xy(self, d):
        r, c = divmod(d, self.g.cols + 1)
        return self.x0 + c * self.cs, self.y0 + r * self.cs

    def edge_rect(self, e):
        """辺の帯 (x, y, w, h)。"""
        kind, r, c = self.g.edge_pos(e)
        cs, hb = self.cs, self.hb
        x = self.x0 + c * cs
        y = self.y0 + r * cs
        if kind == "h":
            return x + hb, y - hb, cs - hb * 2, hb * 2
        return x - hb, y + hb, hb * 2, cs - hb * 2

    def edge_at(self, x, y):
        """(x, y) に近い辺。点の上やマスの真ん中なら None。"""
        g = self.g
        cs = self.cs
        fx = x - self.x0
        fy = y - self.y0
        reach = cs * 2 // 5
        if not (-reach <= fx <= g.cols * cs + reach and -reach <= fy <= g.rows * cs + reach):
            return None
        best = None
        # 横の辺
        r = (fy + cs // 2) // cs
        c = fx // cs
        if 0 <= r <= g.rows and 0 <= c < g.cols:
            dy = abs(fy - r * cs)
            along = fx - c * cs
            if dy < reach and cs // 6 <= along <= cs - cs // 6:
                best = (dy, g.h_edge(r, c))
        # 縦の辺
        c = (fx + cs // 2) // cs
        r = fy // cs
        if 0 <= c <= g.cols and 0 <= r < g.rows:
            dx = abs(fx - c * cs)
            along = fy - r * cs
            if dx < reach and cs // 6 <= along <= cs - cs // 6:
                if best is None or dx < best[0]:
                    best = (dx, g.v_edge(r, c))
        return best[1] if best else None

    def cell_at(self, x, y):
        """(x, y) を含むマス（盤の外なら None）。"""
        g = self.g
        fx = x - self.x0
        fy = y - self.y0
        if fx < 0 or fy < 0:
            return None
        r, c = fy // self.cs, fx // self.cs
        if r < g.rows and c < g.cols:
            return r * g.cols + c
        return None

    def dot_at(self, x, y):
        """(x, y) のすぐ近くの点（なぞるときに使う）。"""
        g = self.g
        cs = self.cs
        fx = x - self.x0
        fy = y - self.y0
        c = (fx + cs // 2) // cs
        r = (fy + cs // 2) // cs
        if not (0 <= r <= g.rows and 0 <= c <= g.cols):
            return None
        near = cs * 3 // 10
        if abs(fx - c * cs) <= near and abs(fy - r * cs) <= near:
            return r * (g.cols + 1) + c
        return None

    def dots_on(self, a, b):
        """点 a から点 b へ指が通ったときに、近くを通った点を順に返す。"""
        (x0, y0), (x1, y1) = a, b
        dx = x1 - x0
        dy = y1 - y0
        steps = max(1, max(abs(dx), abs(dy)) * 6 // self.cs)
        out = []
        for k in range(1, steps + 1):
            d = self.dot_at(x0 + dx * k // steps, y0 + dy * k // steps)
            if d is not None and (not out or out[-1] != d):
                out.append(d)
        return out

    # ------------------------------------------------------------ 描く

    def draw_all(self, lk):
        lcd = M5.Lcd
        g = self.g
        cs = self.cs
        lcd.fillRect(self.x0 - self.hb - 4, self.y0 - self.hb - 4, cs * g.cols + self.hb * 2 + 8,
                     cs * g.rows + self.hb * 2 + 8, BG)
        self.shown_e = {}
        self.shown_d = {}
        self.shown_c = {}
        self.update(lk)

    def update(self, lk):
        """見た目が変わった所だけ描き直す。lk = look() の結果。"""
        edges, dots, cells = lk
        for e, v in enumerate(edges):
            if self.shown_e.get(e) != v:
                self.draw_edge(e, v)
                self.shown_e[e] = v
        for i, v in enumerate(cells):
            if self.shown_c.get(i) != v:
                self.draw_cell(i, v)
                self.shown_c[i] = v
        for d, v in enumerate(dots):
            if self.shown_d.get(d) != v:
                self.draw_dot(d, v)
                self.shown_d[d] = v

    def draw_edge(self, e, v):
        state, hint = v
        lcd = M5.Lcd
        x, y, w, h = self.edge_rect(e)
        lcd.fillRect(x, y, w, h, HINT if hint else BG)
        horiz = w > h
        t = self.t
        if state == 1:
            if horiz:
                lcd.fillRect(x, y + h // 2 - t // 2, w, t, FG)
            else:
                lcd.fillRect(x + w // 2 - t // 2, y, t, h, FG)
        elif state == 2:
            self.cross(e)
        elif not hint:
            if horiz:
                lcd.fillRect(x, y + h // 2, w, 1, LIGHT)
            else:
                lcd.fillRect(x + w // 2, y, 1, h, LIGHT)

    def cross(self, e):
        """× を描く（地は塗らない）。"""
        lcd = M5.Lcd
        x, y, w, h = self.edge_rect(e)
        cx = x + w // 2
        cy = y + h // 2
        m = max(3, self.hb // 2)  # × の腕の長さ（帯の半分の幅の半分）
        for d in (0, 1):  # 2 ドットの太さ
            lcd.drawLine(cx - m + d, cy - m, cx + m + d, cy + m, FG)
            lcd.drawLine(cx + m + d, cy - m, cx - m + d, cy + m, FG)

    def line_fast(self, a, b, on):
        """なぞっている間に、点 a と点 b の間の線だけを描く・消す。"""
        lcd = M5.Lcd
        xa, ya = self.dot_xy(a)
        xb, yb = self.dot_xy(b)
        t = self.t
        x = min(xa, xb) - t // 2
        y = min(ya, yb) - t // 2
        w = abs(xb - xa) + t
        h = abs(yb - ya) + t
        if on:
            lcd.fillRect(x, y, w, h, FG)
        else:
            # 点のまわりは残して、帯だけ白くする（離したときにきれいに描き直す）
            hb = self.hb
            if w > h:
                lcd.fillRect(x + hb + t // 2, y, w - hb * 2 - t, h, BG)
            else:
                lcd.fillRect(x, y + hb + t // 2, w, h - hb * 2 - t, BG)

    def draw_dot(self, d, v):
        """点。v = (線の向き 上1 下2 左4 右8 の和, 反則)。"""
        mask, bad = v
        lcd = M5.Lcd
        x, y = self.dot_xy(d)
        hb = self.hb
        t = self.t
        lcd.fillRect(x - hb, y - hb, hb * 2, hb * 2, BG)
        if mask & 1:
            lcd.fillRect(x - t // 2, y - hb, t, hb, FG)
        if mask & 2:
            lcd.fillRect(x - t // 2, y, t, hb, FG)
        if mask & 4:
            lcd.fillRect(x - hb, y - t // 2, hb, t, FG)
        if mask & 8:
            lcd.fillRect(x, y - t // 2, hb, t, FG)
        if mask:
            lcd.fillRect(x - t // 2, y - t // 2, t, t, FG)
        lcd.fillCircle(x, y, max(3, t // 2 + 1), FG)
        if bad:
            for k in (1, 2, 3):
                lcd.drawCircle(x, y, hb - k, FG)

    def draw_cell(self, i, v):
        """マスの内側。v = (数字, 0 まだ / 1 合った（薄く）/ 2 合わない（反転）)。"""
        clue, state = v
        lcd = M5.Lcd
        r, c = divmod(i, self.g.cols)
        cs, hb = self.cs, self.hb
        x = self.x0 + c * cs + hb
        y = self.y0 + r * cs + hb
        s = cs - hb * 2
        lcd.fillRect(x, y, s, s, BG)
        if clue is None:
            return
        cx = x + s // 2
        cy = y + s // 2
        color = FG
        if state == 2:
            lcd.fillCircle(cx, cy, s // 2 - 2, FG)
            color = BG
        elif state == 1:
            color = SOFT
        lcd.setFont(self.font)
        lcd.setTextSize(1)
        lcd.setTextColor(color, color)
        lcd.drawCenterString(str(clue), cx + 1, cy - lcd.fontHeight(self.font) // 2 + 1)


def look(game, assist, hint):
    """見た目 (辺ごと, 点ごと, マスごと) のリスト。"""
    g = game
    edges = [(s, e == hint) for e, s in enumerate(g.edges)]
    dots = []
    cols = g.cols
    for d in range(g.ndots):
        mask = 0
        for e in g.dot_edges[d]:
            if g.edges[e] == 1:
                a, b = g.edge_dots[e]
                o = b if a == d else a
                if o == d - cols - 1:
                    mask |= 1
                elif o == d + cols + 1:
                    mask |= 2
                elif o == d - 1:
                    mask |= 4
                else:
                    mask |= 8
        dots.append((mask, g.bad_dot(d)))
    cells = []
    for i, k in enumerate(g.clues):
        st = g.cell_state(i)
        if st == 1 and (not assist or not k):
            st = 0  # 0 は線を引かなくても合っているので、薄くしない
        cells.append((k, st))
    return edges, dots, cells


def modal_box(lines, buttons):
    """真ん中に箱を出し、文字とボタンを並べる。ボタンの位置 [(x, y, w, h), ...] を返す。"""
    lcd = M5.Lcd
    th = gfx.font_h(font())
    lh = th + 14
    bw = 200
    bh = 76
    box_w = 460
    box_h = 40 + lh * len(lines) + 24 + bh + 32
    x = (W - box_w) // 2
    y = (H - box_h) // 2
    lcd.fillRoundRect(x - 4, y - 4, box_w + 8, box_h + 8, 18, BG)
    lcd.fillRoundRect(x, y, box_w, box_h, 16, FG)
    lcd.fillRoundRect(x + 5, y + 5, box_w - 10, box_h - 10, 12, BG)
    ty = y + 40
    for s in lines:
        text(s, W // 2, ty)
        ty += lh
    rects = []
    k = len(buttons)
    gap = 20
    total = bw * k + gap * (k - 1)
    bx = (W - total) // 2
    by = ty + 24
    for label in buttons:
        button(bx, by, bw, bh, label)
        rects.append((bx, by, bw, bh))
        bx += bw + gap
    return rects
