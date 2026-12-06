# クイーン置き: 画面（M5Paper の縦 540x960、16 階調の電子ペーパー）
#
# 盤面はマスごとに描く。マスの縁の 3 ドットはエリアの境目（太線）のためにとっておき、
# ✕やクイーンを置き換えるときは内側（INSET より内）だけを描き直す。

import M5
from launcher import gfx

W = 540
H = 960
BG = 0xFFFFFF
FG = 0x000000
GRID = 0x808080

# エリアの塗り: (地の色, 縞の色, 縞の向き "h" / "v" / None)。隣り合うエリアは違う塗りにする
FILLS = (
    (0xFFFFFF, None, None),
    (0xC8C8C8, None, None),
    (0xFFFFFF, 0x909090, "h"),
    (0x989898, None, None),
    (0xC8C8C8, 0x707070, "v"),
    (0xE4E4E4, 0xA0A0A0, "h"),
    (0x686868, None, None),
)
DARK = 0x707070  # 地の色がこれより暗いときは、✕や点を白で描く

BORDER = 3  # エリアの境目の太さ（マスの片側ぶん。隣と合わせて 6 ドット）
INSET = 4  # 描き直すときの内側

# 画面の配置
HDR = 72
BOARD_Y = 96
BOARD_MAX = 500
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


class Board:
    """盤面の位置と描き方。"""

    def __init__(self, game, colors, queen):
        self.g = game
        n = game.n
        self.cs = BOARD_MAX // n
        self.size = self.cs * n
        self.x0 = (W - self.size) // 2
        self.y0 = BOARD_Y + (BOARD_MAX - self.size) // 2
        self.colors = colors
        self.queen = queen  # (中身, 幅, 高さ, パス) か None
        self.shown = {}  # マス → 今描いてある見た目（変わったマスだけ描き直すため）

    def cell_at(self, x, y):
        if not (self.x0 <= x < self.x0 + self.size and self.y0 <= y < self.y0 + self.size):
            return None
        n = self.g.n
        c = (x - self.x0) // self.cs
        r = (y - self.y0) // self.cs
        return r * n + c if 0 <= r < n and 0 <= c < n else None

    def rect(self, i):
        r, c = divmod(i, self.g.n)
        return self.x0 + c * self.cs, self.y0 + r * self.cs, self.cs

    def fill(self, i):
        return FILLS[self.colors[self.g.reg[i]] % len(FILLS)]

    def _paint(self, x, y, w, h, f):
        """塗りで (x, y, w, h) を塗る。縞は画面の座標にそろえる（描き直しても縞がずれない）。"""
        lcd = M5.Lcd
        base, stripe, way = f
        lcd.fillRect(x, y, w, h, base)
        if stripe is None:
            return
        step = 10
        if way == "h":
            s = y + (-y) % step
            while s < y + h:
                lcd.fillRect(x, s, w, min(3, y + h - s), stripe)
                s += step
        else:
            s = x + (-x) % step
            while s < x + w:
                lcd.fillRect(s, y, min(3, x + w - s), h, stripe)
                s += step

    def draw_all(self, looks):
        """盤面をまるごと描く。looks はマスごとの見た目（look() の結果）。"""
        lcd = M5.Lcd
        g = self.g
        n = g.n
        cs = self.cs
        # 外枠（盤の外側にも 3 ドット）
        lcd.fillRect(self.x0 - BORDER, self.y0 - BORDER, self.size + BORDER * 2, self.size + BORDER * 2, FG)
        for i in range(n * n):
            x, y, _ = self.rect(i)
            r, c = divmod(i, n)
            self._paint(x, y, cs, cs, self.fill(i))
            # 同じエリアの隣とは細い線、違うエリアとは太線（マスの内側に BORDER ドット）
            same_l = c > 0 and g.reg[i - 1] == g.reg[i]
            same_t = r > 0 and g.reg[i - n] == g.reg[i]
            same_r = c < n - 1 and g.reg[i + 1] == g.reg[i]
            same_b = r < n - 1 and g.reg[i + n] == g.reg[i]
            if same_l:
                lcd.fillRect(x, y, 1, cs, GRID)
            else:
                lcd.fillRect(x, y, BORDER, cs, FG)
            if same_t:
                lcd.fillRect(x, y, cs, 1, GRID)
            else:
                lcd.fillRect(x, y, cs, BORDER, FG)
            if not same_r:
                lcd.fillRect(x + cs - BORDER, y, BORDER, cs, FG)
            if not same_b:
                lcd.fillRect(x, y + cs - BORDER, cs, BORDER, FG)
            self.draw_mark(i, looks[i])
        self.shown = dict(enumerate(looks))

    def update(self, looks):
        """見た目が変わったマスだけ描き直す。描き直したマスの数を返す。"""
        k = 0
        for i, lk in enumerate(looks):
            if self.shown.get(i) != lk:
                x, y, cs = self.rect(i)
                self._paint(x + INSET, y + INSET, cs - INSET * 2, cs - INSET * 2, self.fill(i))
                self.draw_mark(i, lk)
                self.shown[i] = lk
                k += 1
        return k

    def cross(self, i, ink=None):
        """✕ の線だけを描く（地は塗らない）。"""
        lcd = M5.Lcd
        x, y, cs = self.rect(i)
        if ink is None:
            ink = BG if self.fill(i)[0] < DARK else FG
        m = cs * 3 // 10
        t = max(2, cs // 14)
        for d in range(-(t // 2), t - t // 2):
            lcd.drawLine(x + m + d, y + m, x + cs - m + d, y + cs - m, ink)
            lcd.drawLine(x + cs - m + d, y + m, x + m + d, y + cs - m, ink)

    def drag_mark(self, i):
        """なぞっている間の印: マスの内側に黒と白の二重の枠を描く。

        なぞっている間は階調の少ない速いモードで描くので、濃い灰色の地は黒く寄り、
        黒い✕は見えにくい。黒と白の枠を重ねておけば、地が白でも黒でもどちらかが見える。
        枠は描き直す範囲（INSET より内側）に収め、指を離したときに✕で描き直す。
        """
        lcd = M5.Lcd
        x, y, cs = self.rect(i)
        t = max(3, cs // 16)
        for k, color in ((0, FG), (1, BG)):
            o = INSET + k * t
            w = cs - o * 2
            lcd.fillRect(x + o, y + o, w, t, color)
            lcd.fillRect(x + o, y + o + w - t, w, t, color)
            lcd.fillRect(x + o, y + o, t, w, color)
            lcd.fillRect(x + o + w - t, y + o, t, w, color)

    def cells_on(self, a, b):
        """点 a から点 b へ指が通ったマスを、通った順に返す（盤の外は飛ばす）。

        なぞる指が速いと、触った位置の間が数マス飛ぶことがあるので、間を細かく区切って拾う。
        """
        (x0, y0), (x1, y1) = a, b
        dx = x1 - x0
        dy = y1 - y0
        dist = max(abs(dx), abs(dy))
        steps = max(1, dist * 4 // self.cs)  # マスの 1/4 ごと
        out = []
        for k in range(1, steps + 1):
            c = self.cell_at(x0 + dx * k // steps, y0 + dy * k // steps)
            if c is not None and (not out or out[-1] != c):
                out.append(c)
        return out

    def draw_mark(self, i, lk):
        """マスの中身。lk = (状態, 反則, 点, ヒント)。"""
        state, bad, dot, hint = lk
        lcd = M5.Lcd
        x, y, cs = self.rect(i)
        ink = BG if self.fill(i)[0] < DARK else FG
        cx = x + cs // 2
        cy = y + cs // 2
        if state == 1:  # ✕
            self.cross(i, ink)
        elif state == 2:  # クイーン
            self.draw_queen(x, y, cs)
            if bad:
                # 反則: 太い枠と斜線で目立たせる
                t = 5
                p = INSET
                lcd.fillRect(x + p, y + p, cs - p * 2, t, FG)
                lcd.fillRect(x + p, y + cs - p - t, cs - p * 2, t, FG)
                lcd.fillRect(x + p, y + p, t, cs - p * 2, FG)
                lcd.fillRect(x + cs - p - t, y + p, t, cs - p * 2, FG)
                for d in range(-1, 2):
                    lcd.drawLine(x + p + d, y + cs - p, x + cs - p + d, y + p, FG)
        elif dot:  # おたすけの点
            lcd.fillCircle(cx, cy, max(3, cs // 12), ink)
        if hint:
            # ヒント: 内側に二重の枠
            for o, t in ((INSET + 1, 3), (INSET + 8, 2)):
                lcd.fillRect(x + o, y + o, cs - o * 2, t, FG)
                lcd.fillRect(x + o, y + cs - o - t, cs - o * 2, t, FG)
                lcd.fillRect(x + o, y + o, t, cs - o * 2, FG)
                lcd.fillRect(x + cs - o - t, y + o, t, cs - o * 2, FG)

    def draw_queen(self, x, y, cs):
        lcd = M5.Lcd
        pad = INSET + max(2, cs // 16)
        box = cs - pad * 2
        q = self.queen
        if q:
            data, iw, ih, _ = q
            s = min(box / iw, box / ih)
            dw = int(iw * s)
            dh = int(ih * s)
            try:
                lcd.drawImage(data, x + (cs - dw) // 2, y + (cs - dh) // 2, dw, dh, 0, 0, s, s)
                return
            except Exception as e:  # noqa: BLE001
                print("queens: drawImage", e)
                self.queen = None
        # 絵が無いときの代わり: 白い丸に黒い丸
        cx = x + cs // 2
        cy = y + cs // 2
        r = box // 2
        lcd.fillCircle(cx, cy, r, FG)
        lcd.fillCircle(cx, cy, r - 3, BG)
        lcd.fillCircle(cx, cy, r * 2 // 3, FG)


def look(game, assist, hint):
    """マスごとの見た目 (状態, 反則, 点, ヒント) のリスト。"""
    bad = game.conflicts()
    dots = game.blocked() if assist else ()
    out = []
    for i, s in enumerate(game.cells):
        out.append((s, i in bad, s == 0 and i in dots, i == hint))
    return out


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
