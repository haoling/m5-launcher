# ブラックジャック（Core2 / Paper、タッチとボタンで操作）
#
# 配られたカードの合計を 21 に近づけて、ディーラーより大きければ勝ち。21 を超えたら負け（バスト）。
# A は 1 か 11、J・Q・K は 10 と数える。
#
# ルール:
#   - カードは 6 デッキ（312 枚）。残りが 4 分の 1 を切ったら、次に配る前に混ぜ直す。
#   - ディーラーは 17 以上で止まる（A を 11 と数えた 17 でも止まる）。
#   - ディーラーの表のカードが A か 10 のときは、伏せたカードでブラックジャックかを先に確かめる
#     （ブラックジャックなら、そこで終わり。ダブルやスプリットで足した分は取られない）。
#   - 最初の 2 枚で 21（ブラックジャック）なら、賭けの 1.5 倍をもらえる。
#   - ダブル: 最初の 2 枚のときだけ、賭けを倍にして 1 枚だけ引く。
#   - スプリット: 最初の 2 枚が同じ数（10・J・Q・K はどれも 10）なら、2 つの手に分ける（4 つまで）。
#     A を分けたときは 1 枚ずつ配って終わり。分けた後の 21 はブラックジャックにならない。
#   - インシュランス: ディーラーの表のカードが A のとき、賭けの半分で保険をかけられる。伏せたカードが 10 で
#     ブラックジャックなら、保険の 2 倍をもらえる（賭けの負けと差し引き 0）。違えば保険は取られる。
#   - サレンダー: 最初の 2 枚のときだけ（分けた後は不可）、賭けの半分を返してもらって降りる。
#   - ディーラーの番は、伏せたカードを開いてから 1 枚ずつ、ひとこと添えて引く。触るかボタンを押すと早送り。
#
# ボタン:
#   Paper  画面下のボタン（賭ける: 「−」「＋」「配る」、遊ぶ: 「ヒット」「スタンド」「ダブル」「スプリット」
#          「サレンダー」、保険を聞かれたら「かける」「かけない」）と、
#          右上の「終了」。ダイヤルの上・下で賭ける額を変え、押し込みで配る。
#          「終了」の右に「画面をきれいにする」ボタンと電源ボタン（時計セイバーモードの間は時計の絵）
#   Core2  賭ける: A −、B 配る、C ＋。遊ぶ: A ヒット、B スタンド、C ダブル。
#          スプリット・サレンダー・終了は画面のボタンを触る。保険を聞かれたら A かける、B かけない
#
# チップと賭ける額を /config/blackjack.json に残す。チップが無くなったら 1000 枚に戻す。

import os
import random
import time

import M5
import launcher
from launcher import gfx

PAPER = gfx.is_epd()
STATE_PATH = "/sd/config/blackjack.json"

DECKS = 6
START_CHIPS = 1000
BETS = (10, 20, 50, 100, 200, 500, 1000)
MAX_HANDS = 4
SHORT_MS = 600  # 自分の手を見せてから、ディーラーが動くまで
LINE_MS = 1100  # ディーラーのひとことを読む間

RANKS = ("A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K")
# 柄: 0 スペード、1 ハート、2 ダイヤ、3 クラブ
SPADE, HEART, DIAMOND, CLUB = 0, 1, 2, 3


# ---------------------------------------------------------------- 端末ごとの見た目


class Theme:
    pass


def theme():
    lcd = M5.Lcd
    t = Theme()
    if PAPER and lcd.width() > lcd.height():  # Paper は縦向きで使う
        lcd.setRotation((lcd.getRotation() + 1) % 4)
    t.w = lcd.width()
    t.h = lcd.height()
    fonts = lcd.FONTS
    t.font = gfx.font()
    t.font_h = gfx.font_h(t.font)
    if PAPER:
        t.hdr = 72
        t.ftr = 200  # 下のボタンの段（2 段）
        t.margin = 16
        t.card_h = 150
        t.label_gap = 8
        t.bg = 0xFFFFFF
        t.fg = 0x000000
        t.sub = 0x666666
        t.light = 0xBBBBBB
        t.felt = 0xFFFFFF
        t.card = 0xFFFFFF
        t.card_edge = 0x000000
        t.red = 0x000000  # 白黒なので、ハート・ダイヤも黒（形で見分ける）
        t.black = 0x000000
        t.back = 0x444444
        t.back_line = 0xBBBBBB
        t.cur = 0x000000  # 今の手の印
        t.rank_fonts = (
            (90, getattr(fonts, "DejaVu24", None)),
            (60, getattr(fonts, "DejaVu18", None)),
            (0, getattr(fonts, "DejaVu12", None)),
        )
    else:
        t.hdr = 20
        t.ftr = 16  # A / B / C の説明
        t.margin = 4
        t.card_h = 62
        t.label_gap = 2
        t.bg = 0x0E5A32  # 緑のラシャ
        t.fg = 0xF0F0F0
        t.sub = 0xA8C8B0
        t.light = 0x4E7A5E
        t.felt = 0x0E5A32
        t.card = 0xFFFFFF
        t.card_edge = 0x303030
        t.red = 0xD01818
        t.black = 0x101010
        t.back = 0x2048A0
        t.back_line = 0x7090D8
        t.cur = 0xFFD040
        t.rank_fonts = (
            (40, getattr(fonts, "DejaVu18", None)),
            (0, getattr(fonts, "DejaVu12", None)),
        )
    return t


T = None


def rank_font(w):
    for min_w, f in T.rank_fonts:
        if f is not None and w >= min_w:
            return f
    return T.font


# ---------------------------------------------------------------- 入力


def _touch():
    try:
        if M5.Touch.getCount() > 0:
            return M5.Touch.getX(), M5.Touch.getY()
    except Exception:  # noqa: BLE001
        pass
    return None


def wait_release():
    M5.update()
    while _touch() is not None:
        M5.update()
        time.sleep_ms(10)
    M5.update()


def event():
    """次の操作を待って返す。("tap", x, y) / ("A",) ("B",) ("C",)（Paper はダイヤルの上・押し込み・下）"""
    while True:
        M5.update()
        for n in "ABC":
            if getattr(M5, "Btn" + n).wasPressed():
                return (n,)
        p = _touch()
        if p is not None:
            x, y = p
            wait_release()
            if 0 <= y < T.h:  # Core2 の画面の下（A / B / C の所）はボタンとして届く
                return ("tap", x, y)
        time.sleep_ms(15)


def hit(x, y, r):
    return r is not None and r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


# ---------------------------------------------------------------- 保存


def load_state():
    import json

    try:
        with open(STATE_PATH) as f:
            st = json.load(f)
    except Exception:  # noqa: BLE001
        st = {}
    st.setdefault("chips", START_CHIPS)
    st.setdefault("bet", BETS[0])
    st.setdefault("best", st["chips"])
    st.setdefault("resets", 0)
    return st


def save_state(st):
    import json

    try:
        try:
            os.stat("/sd/config")
        except OSError:
            os.mkdir("/sd/config")
        with open(STATE_PATH, "w") as f:
            json.dump(st, f)
    except Exception as e:  # noqa: BLE001
        print("blackjack: save", e)


# ---------------------------------------------------------------- カード


def rank(c):
    return c % 13


def suit(c):
    return (c // 13) % 4


def card_value(c):
    r = rank(c)
    return 11 if r == 0 else min(r + 1, 10)


def hand_value(cards):
    """(合計, ソフトか)。A は 11 と数えて、21 を超えるなら 1 に直す。"""
    total = 0
    aces = 0
    for c in cards:
        v = card_value(c)
        total += v
        if v == 11:
            aces += 1
    while total > 21 and aces:
        total -= 10
        aces -= 1
    return total, aces > 0


def is_blackjack(cards):
    return len(cards) == 2 and hand_value(cards)[0] == 21


def new_shoe():
    shoe = list(range(52)) * DECKS
    for i in range(len(shoe) - 1, 0, -1):
        j = random.randint(0, i)
        shoe[i], shoe[j] = shoe[j], shoe[i]
    return shoe


def fmt_chips(n):
    if n > 0:
        return "+%d" % n
    if n < 0:
        return "−%d" % -n
    return "±0"


# ---------------------------------------------------------------- 描く部品


def button(rect, label, inverted=False, enabled=True):
    lcd = M5.Lcd
    x, y, w, h = rect
    fg = T.fg if enabled else T.light
    bg = T.bg
    if inverted:
        fg, bg = bg, T.fg
    r = 12 if PAPER else 6
    lcd.fillRoundRect(x, y, w, h, r, bg)
    lcd.drawRoundRect(x, y, w, h, r, fg)
    if PAPER:
        lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, r - 1, fg)
    lcd.setFont(T.font)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(gfx.fit(label, w - 8), x + w // 2, y + (h - T.font_h) // 2)


def draw_suit(s, cx, cy, size, color):
    """柄を図形で描く（日本語フォントに ♠♥♦♣ が無いことがあるため）。size は高さの目安。"""
    lcd = M5.Lcd
    h = size // 2
    if s == DIAMOND:
        w = size * 2 // 5
        lcd.fillTriangle(cx, cy - h, cx - w, cy, cx + w, cy, color)
        lcd.fillTriangle(cx, cy + h, cx - w, cy, cx + w, cy, color)
        return
    r = max(2, size * 26 // 100)
    if s == HEART:
        oy = cy - h + r
        lcd.fillCircle(cx - r + 1, oy, r, color)
        lcd.fillCircle(cx + r - 1, oy, r, color)
        lcd.fillTriangle(cx - r * 2 + 1, oy + r // 3, cx + r * 2 - 1, oy + r // 3, cx, cy + h, color)
        return
    # スペードとクラブには柄（軸）を付ける
    stem_w = max(2, size // 6)
    lcd.fillTriangle(cx, cy, cx - stem_w, cy + h, cx + stem_w, cy + h, color)
    if s == SPADE:
        oy = cy + h - r * 2
        lcd.fillCircle(cx - r + 1, oy, r, color)
        lcd.fillCircle(cx + r - 1, oy, r, color)
        lcd.fillTriangle(cx - r * 2 + 1, oy - r // 3, cx + r * 2 - 1, oy - r // 3, cx, cy - h, color)
        return
    # クラブ: 3 つの丸
    r = max(2, size * 23 // 100)
    lcd.fillCircle(cx, cy - h + r, r, color)
    lcd.fillCircle(cx - r - r // 3, cy - h // 6 + r // 2, r, color)
    lcd.fillCircle(cx + r + r // 3, cy - h // 6 + r // 2, r, color)
    lcd.fillRect(cx - r // 2, cy - h + r, r, r * 2, color)


def draw_card(x, y, w, h, c, face_up=True):
    lcd = M5.Lcd
    rr = max(3, w // 10)
    lcd.fillRoundRect(x, y, w, h, rr, T.card)
    lcd.drawRoundRect(x, y, w, h, rr, T.card_edge)
    if PAPER:
        lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, rr - 1, T.card_edge)
    if not face_up:
        b = max(3, w // 12)
        lcd.fillRoundRect(x + b, y + b, w - b * 2, h - b * 2, max(2, rr - 2), T.back)
        # 斜めの格子
        step = max(6, w // 6)
        x0, y0, x1, y1 = x + b, y + b, x + w - b - 1, y + h - b - 1
        for k in range(-(y1 - y0), x1 - x0, step):
            # 右下がりの線を、枠の中だけ描く
            sx, sy = x0 + k, y0
            if sx < x0:
                sy += x0 - sx
                sx = x0
            n = min(x1 - sx, y1 - sy)
            if n > 0:
                lcd.drawLine(sx, sy, sx + n, sy + n, T.back_line)
            ex, ey = x1 - k, y0
            if ex > x1:
                ey += ex - x1
                ex = x1
            n = min(ex - x0, y1 - ey)
            if n > 0:
                lcd.drawLine(ex, ey, ex - n, ey + n, T.back_line)
        return
    s = suit(c)
    color = T.red if s in (HEART, DIAMOND) else T.black
    # 左上: 数字と小さい柄（重ねて並べても見えるように）
    f = rank_font(w)
    lcd.setFont(f)
    lcd.setTextColor(color, T.card)
    fh = lcd.fontHeight(f)
    pad = max(2, w // 14)
    label = RANKS[rank(c)]
    lcd.drawString(label, x + pad, y + pad)
    small = max(6, fh * 3 // 4)
    corner_cx = x + pad + max(lcd.textWidth(label), small) // 2
    draw_suit(s, corner_cx, y + pad + fh + small // 2 + 2, small, color)
    # 真ん中: 大きい柄
    big = min(w, h) * 9 // 20
    draw_suit(s, x + w * 3 // 5, y + h * 3 // 5, big, color)


def card_row(x, y, w, cards, card_w, card_h, hidden=0):
    """幅 w に収まるように重ねてカードを並べる。hidden 番目より後ろは伏せる（hidden=0 なら全部表）。"""
    n = len(cards)
    if not n:
        return
    gap = max(4, card_w // 10)
    step = card_w + gap
    if n > 1 and card_w + step * (n - 1) > w:
        step = max(card_w // 5, (w - card_w) // (n - 1))
    for k, c in enumerate(cards):
        draw_card(x + k * step, y, card_w, card_h, c, face_up=not (hidden and k >= hidden))


# ---------------------------------------------------------------- 卓


class Hand:
    def __init__(self, cards, bet):
        self.cards = cards
        self.bet = bet
        self.done = False
        self.split = False  # 分けた手（21 でもブラックジャックにしない）
        self.split_aces = False
        self.surrendered = False
        self.result = None  # 終わった後の文字（勝ち・負けなど）

    def value(self):
        return hand_value(self.cards)[0]

    def busted(self):
        return self.value() > 21

    def natural(self):
        return not self.split and is_blackjack(self.cards)


class Table:
    def __init__(self, st):
        self.st = st
        if st["chips"] < BETS[0]:
            self.bankrupt()
        self.shoe = new_shoe()
        self.dealer = []
        self.hands = []
        self.cur = 0
        self.phase = "bet"  # "bet"（賭ける・結果を見る） / "ins"（保険を聞く） / "play"（遊ぶ） / "done"（ディーラーの番）
        self.insurance = 0  # 保険にかけたチップ
        self.hurry = False  # ディーラーの番を早送りしている
        self.hole = True  # ディーラーの 2 枚目を伏せている
        self.msg = "賭ける額を決めて「配る」"
        self.clamp_bet()
        self._layout()

    # ---- 配置

    def _layout(self):
        m = T.margin
        fh = T.font_h
        self.dealer_label_y = T.hdr + m
        self.dealer_y = self.dealer_label_y + fh + T.label_gap
        self.dealer_h = T.card_h
        self.dealer_w = self.dealer_h * 5 // 7
        self.msg_y = self.dealer_y + self.dealer_h + (m if PAPER else 3)
        self.msg_h = fh + (16 if PAPER else 4)
        self.zone_y = self.msg_y + self.msg_h + (m if PAPER else 2)
        self.zone_h = T.h - T.ftr - self.zone_y - (m if PAPER else 0)
        if PAPER:
            bw = (T.w - 24 * 2 - 12) // 2
            y1 = T.h - T.ftr + 16
            bh = (T.ftr - 16 * 2 - 12) // 2
            y2 = y1 + bh + 12
            self.btn_hit = (24, y1, bw, bh)
            self.btn_stand = (24 + bw + 12, y1, bw, bh)
            tw = (T.w - 24 * 2 - 12 * 2) // 3
            self.btn_double = (24, y2, tw, bh)
            self.btn_split = (24 + tw + 12, y2, tw, bh)
            self.btn_surrender = (24 + (tw + 12) * 2, y2, tw, bh)
            sw = (T.w - 24 * 2 - 12 * 2) // 4
            self.btn_minus = (24, y1, sw, bh)
            self.bet_rect = (24 + sw + 12, y1, sw * 2, bh)
            self.btn_plus = (24 + (sw + 12) * 2 + sw, y1, sw, bh)
            self.btn_deal = (24, y2, T.w - 48, bh)
            # 右上に「終了」「画面をきれいにする」「電源」（時計セイバーモードの間は時計の絵）を並べる
            self.btn_power = (T.w - 12 - gfx.CLEAN_W, 10, gfx.CLEAN_W, T.hdr - 23)
            self.btn_clean = (self.btn_power[0] - 8 - gfx.CLEAN_W, 10, gfx.CLEAN_W, T.hdr - 23)
            self.btn_quit = (self.btn_clean[0] - 8 - 100, 10, 100, T.hdr - 23)
        else:
            self.btn_quit = (T.w - 44, 1, 42, T.hdr - 2)
            self.btn_clean = None
            self.btn_power = None
            # スプリットとサレンダーは画面のボタン（メッセージの行の右）
            sw = 92
            self.btn_surrender = (T.w - sw - 4, self.msg_y, sw, self.msg_h)
            self.btn_split = (self.btn_surrender[0] - sw - 4, self.msg_y, sw, self.msg_h)

    def hand_cells(self):
        """手ごとの枠 (x, y, w, h) の一覧。1 つなら全幅、2 つ以上なら 2 列に並べる。"""
        n = max(1, len(self.hands))
        cols = 1 if n == 1 else 2
        rows = (n + cols - 1) // cols
        m = T.margin
        cw = (T.w - m * (cols + 1)) // cols
        ch = self.zone_h // rows
        return [(m + (k % cols) * (cw + m), self.zone_y + (k // cols) * ch, cw, ch) for k in range(n)]

    # ---- チップ

    def bankrupt(self):
        self.st["chips"] = START_CHIPS
        self.st["resets"] += 1
        save_state(self.st)

    def clamp_bet(self):
        chips = self.st["chips"]
        bet = self.st["bet"]
        if bet not in BETS:
            bet = BETS[0]
        while bet > chips and bet != BETS[0]:
            bet = BETS[BETS.index(bet) - 1]
        self.st["bet"] = bet

    def change_bet(self, d):
        k = BETS.index(self.st["bet"]) + d
        if 0 <= k < len(BETS) and BETS[k] <= self.st["chips"]:
            self.st["bet"] = BETS[k]
            return True
        return False

    # ---- 描く

    def can_double(self):
        if self.phase != "play":
            return False
        h = self.hands[self.cur]
        return len(h.cards) == 2 and not h.split_aces and self.st["chips"] >= h.bet

    def can_split(self):
        if self.phase != "play":
            return False
        h = self.hands[self.cur]
        return (
            len(h.cards) == 2
            and card_value(h.cards[0]) == card_value(h.cards[1])
            and len(self.hands) < MAX_HANDS
            and not h.split_aces
            and self.st["chips"] >= h.bet
        )

    def can_surrender(self):
        if self.phase != "play":
            return False
        h = self.hands[self.cur]
        return len(h.cards) == 2 and not h.split

    def draw_header(self):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, T.w, T.hdr, T.bg)
        lcd.setFont(T.font)
        lcd.setTextColor(T.fg, T.bg)
        text = "チップ %d" % self.st["chips"]
        if PAPER:
            lcd.drawString(gfx.fit(text, self.btn_quit[0] - 8 - 20), 20, (T.hdr - 3 - T.font_h) // 2)
            lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)
            button(self.btn_quit, "終了")
            gfx.clean_button(*self.btn_clean)
            gfx.power_button(*self.btn_power)
        else:
            if self.phase == "bet":
                text += "　賭け %d" % self.st["bet"]
            lcd.drawString(text, 4, (T.hdr - T.font_h) // 2)
            button(self.btn_quit, "終了")

    def draw_dealer(self):
        lcd = M5.Lcd
        y0 = self.dealer_label_y
        lcd.fillRect(0, y0, T.w, self.dealer_y + self.dealer_h - y0, T.felt)
        lcd.setFont(T.font)
        lcd.setTextColor(T.fg, T.felt)
        label = "ディーラー"
        if self.dealer:
            if self.hole:
                label += "　%d" % card_value(self.dealer[0])
            else:
                v = hand_value(self.dealer)[0]
                if is_blackjack(self.dealer):
                    label += "　ブラックジャック"
                elif v > 21:
                    label += "　%d バスト" % v
                else:
                    label += "　%d" % v
        lcd.drawString(label, T.margin, y0)
        card_row(T.margin, self.dealer_y, T.w - T.margin * 2, self.dealer, self.dealer_w, self.dealer_h, 1 if self.hole else 0)

    def draw_msg(self):
        lcd = M5.Lcd
        lcd.fillRect(0, self.msg_y, T.w, self.msg_h, T.felt)
        split = not PAPER and self.can_split()
        surrender = not PAPER and self.can_surrender()
        if self.msg:
            lcd.setFont(T.font)
            lcd.setTextColor(T.fg, T.felt)
            right = self.btn_split[0] - 4 if split else self.btn_surrender[0] - 4 if surrender else T.w
            text = gfx.fit(self.msg, right - 8)
            lcd.drawCenterString(text, right // 2, self.msg_y + (self.msg_h - T.font_h) // 2)
        if split:
            button(self.btn_split, "スプリット")
        if surrender:
            button(self.btn_surrender, "サレンダー")

    def hand_label(self, k, h):
        v, soft = hand_value(h.cards)
        if h.natural():
            t = "BJ"
        elif v > 21:
            t = "%d バスト" % v
        elif soft and v < 21 and not h.done:
            t = "%d/%d" % (v - 10, v)
        else:
            t = str(v)
        if PAPER:
            return "%s　賭け %d" % (t, h.bet)
        t += " 賭%d" % h.bet
        if h.result:
            t += " " + h.result
        return t

    def draw_hands(self):
        lcd = M5.Lcd
        lcd.fillRect(0, self.zone_y, T.w, self.zone_h, T.felt)
        if not self.hands:
            return
        cells = self.hand_cells()
        lcd.setFont(T.font)
        fh = T.font_h
        for k, h in enumerate(self.hands):
            x, y, w, ch = cells[k]
            lcd.setFont(T.font)  # カードを描くと数字のフォントに変わるので、毎回戻す
            active = self.phase == "play" and k == self.cur and len(self.hands) > 1
            label = gfx.fit(self.hand_label(k, h), w - 4)
            if active:
                # 今の手: 見出しを反転（Core2 は黄色）
                tw = lcd.textWidth(label) + 12
                lcd.fillRoundRect(x, y, tw, fh + 4, 4, T.cur)
                lcd.setTextColor(T.bg if PAPER else 0x000000, T.cur)
                lcd.drawString(label, x + 6, y + 2)
            else:
                lcd.setTextColor(T.fg, T.felt)
                lcd.drawString(label, x, y + 2)
            top = y + fh + 4 + T.label_gap
            below = (fh + T.label_gap * 2) if PAPER else 0  # Paper は結果をカードの下に書く
            card_h = min(T.card_h, ch - (top - y) - below - T.label_gap)
            card_w = card_h * 5 // 7
            card_row(x, top, w, h.cards, card_w, card_h)
            if PAPER and h.result:
                lcd.setFont(T.font)
                lcd.setTextColor(T.fg, T.felt)
                lcd.drawString(h.result, x, top + card_h + T.label_gap)

    def draw_footer(self):
        lcd = M5.Lcd
        if PAPER:
            lcd.fillRect(0, T.h - T.ftr, T.w, T.ftr, T.bg)
            lcd.fillRect(0, T.h - T.ftr, T.w, 3, T.fg)
            if self.phase == "bet":
                k = BETS.index(self.st["bet"])
                button(self.btn_minus, "−", enabled=k > 0)
                button(self.btn_plus, "＋", enabled=k + 1 < len(BETS) and BETS[k + 1] <= self.st["chips"])
                x, y, w, h = self.bet_rect
                lcd.setFont(T.font)
                lcd.setTextColor(T.fg, T.bg)
                lcd.drawCenterString("賭け %d" % self.st["bet"], x + w // 2, y + (h - T.font_h) // 2)
                button(self.btn_deal, "配る", inverted=True)
            elif self.phase == "ins":
                # 「配る」の続けざまの 2 度押しで決まらないように、上の段だけに置く
                button(self.btn_hit, "かける")
                button(self.btn_stand, "かけない")
            elif self.phase == "done":
                lcd.setFont(T.font)
                lcd.setTextColor(T.sub, T.bg)
                lcd.drawCenterString("触ると早送り", T.w // 2, T.h - (T.ftr + T.font_h) // 2)
            else:
                button(self.btn_hit, "ヒット")
                button(self.btn_stand, "スタンド")
                button(self.btn_double, "ダブル", enabled=self.can_double())
                button(self.btn_split, "スプリット", enabled=self.can_split())
                button(self.btn_surrender, "サレンダー", enabled=self.can_surrender())
            return
        y = T.h - T.ftr
        lcd.fillRect(0, y, T.w, T.ftr, T.bg)
        lcd.setFont(T.font)
        ty = y + (T.ftr - T.font_h) // 2
        if self.phase == "bet":
            labels = (("賭け −", True), ("配る", True), ("賭け ＋", True))
        elif self.phase == "ins":
            labels = (("かける", True), ("かけない", True))
        elif self.phase == "done":
            labels = (("", True), ("触ると早送り", True))
        else:
            labels = (("ヒット", True), ("スタンド", True), ("ダブル", self.can_double()))
        for (text, on), cx in zip(labels, (55, 160, 265)):
            lcd.setTextColor(T.fg if on else T.light, T.bg)
            lcd.drawCenterString(text, cx, ty)

    def draw_all(self):
        lcd = M5.Lcd
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(T.bg)
        self.draw_header()
        self.draw_dealer()
        self.draw_msg()
        self.draw_hands()
        self.draw_footer()
        lcd.endWrite()

    def redraw(self, header=False, dealer=False, msg=False, hands=False, footer=False):
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        lcd.startWrite()
        if header:
            self.draw_header()
        if dealer:
            self.draw_dealer()
        if msg:
            self.draw_msg()
        if hands:
            self.draw_hands()
        if footer:
            self.draw_footer()
        lcd.endWrite()

    def pause(self, ms):
        if not PAPER:  # Paper は書き換えに時間がかかるので待たない
            time.sleep_ms(ms)

    def wait(self, ms):
        """ディーラーの番の間。触るかボタンを押すと、この番の残りの間を飛ばす。"""
        if self.hurry:
            return
        end = time.ticks_add(time.ticks_ms(), ms)
        while time.ticks_diff(end, time.ticks_ms()) > 0:
            M5.update()
            pressed = False
            for b in (M5.BtnA, M5.BtnB, M5.BtnC):
                pressed = b.wasPressed() or pressed
            if _touch() is not None:
                wait_release()
                pressed = True
            if pressed:
                self.hurry = True
                return
            time.sleep_ms(15)

    def say(self, text, ms=LINE_MS, **parts):
        """ディーラーのひとことを出して、読む間だけ待つ。早送りの間は、待たずに消える文字は描かない。"""
        self.msg = text
        self.redraw(msg=not self.hurry, **parts)
        self.wait(ms)

    # ---- 動かす

    def draw_card_from_shoe(self):
        return self.shoe.pop()

    def deal(self):
        st = self.st
        bet = st["bet"]
        if bet > st["chips"]:
            return
        self.msg = ""
        if len(self.shoe) < 52 * DECKS // 4:
            self.shoe = new_shoe()
            self.msg = "カードを混ぜ直しました"
        st["chips"] -= bet
        save_state(st)  # 途中で終了したら、賭けた分は戻らない
        self.hands = [Hand([], bet)]
        self.dealer = []
        self.cur = 0
        self.hole = True
        self.insurance = 0
        self.hurry = False
        self.phase = "deal"
        if PAPER:
            for _ in range(2):
                self.hands[0].cards.append(self.draw_card_from_shoe())
                self.dealer.append(self.draw_card_from_shoe())
            self.draw_all()
        else:
            self.draw_all()
            for _ in range(2):
                self.pause(250)
                self.hands[0].cards.append(self.draw_card_from_shoe())
                self.redraw(hands=True)
                self.pause(250)
                self.dealer.append(self.draw_card_from_shoe())
                self.redraw(dealer=True)
        # 表が A なら、確かめる前に保険を聞く
        cost = bet // 2
        if card_value(self.dealer[0]) == 11 and st["chips"] >= cost:
            self.phase = "ins"
            self.msg = "保険をかけますか？（%d 枚）" % cost
            self.redraw(msg=True, footer=True)
            return
        self.peek()

    def insure(self, yes):
        """保険の返事を受けて、伏せたカードを確かめる。"""
        if self.phase != "ins":
            return
        self.phase = "deal"
        if yes:
            self.insurance = self.hands[0].bet // 2
            self.st["chips"] -= self.insurance
            save_state(self.st)
        self.say("伏せたカードを確かめます…", header=yes)
        if not is_blackjack(self.dealer):
            self.msg = "ブラックジャックではありません" if PAPER else "BJ ではありません"
            if yes:
                self.msg = "違いました。保険 %s" % fmt_chips(-self.insurance)
            if self.hands[0].natural():
                self.say(self.msg)
        self.hurry = False
        self.peek()

    def peek(self):
        """ディーラーの表が A か 10 なら、ブラックジャックかを先に確かめる。違えば、遊び始める。"""
        up = card_value(self.dealer[0])
        if (up in (10, 11) and is_blackjack(self.dealer)) or self.hands[0].natural():
            self.hands[0].done = True
            self.finish()
            return
        self.phase = "play"
        self.redraw(msg=True, footer=True)

    def hit_card(self):
        if self.phase != "play":
            return
        h = self.hands[self.cur]
        h.cards.append(self.draw_card_from_shoe())
        if h.value() >= 21:
            h.done = True
            self.next_hand()
        else:
            self.redraw(hands=True, footer=True, msg=not PAPER)

    def stand(self):
        if self.phase != "play":
            return
        self.hands[self.cur].done = True
        self.next_hand()

    def double(self):
        if not self.can_double():
            return
        h = self.hands[self.cur]
        self.st["chips"] -= h.bet
        h.bet *= 2
        h.cards.append(self.draw_card_from_shoe())
        h.done = True
        save_state(self.st)
        self.redraw(header=True)
        self.next_hand()

    def surrender(self):
        if not self.can_surrender():
            return
        h = self.hands[self.cur]
        h.surrendered = True
        h.done = True
        self.next_hand()

    def split(self):
        if not self.can_split():
            return
        h = self.hands[self.cur]
        self.st["chips"] -= h.bet
        save_state(self.st)
        aces = rank(h.cards[0]) == 0
        h2 = Hand([h.cards.pop()], h.bet)
        for x in (h, h2):
            x.split = True
            x.split_aces = aces
        self.hands.insert(self.cur + 1, h2)
        h.cards.append(self.draw_card_from_shoe())
        h2.cards.append(self.draw_card_from_shoe())
        if aces:
            # A を分けたら 1 枚ずつで終わり
            h.done = h2.done = True
        self.redraw(header=True)
        if h.value() >= 21:
            h.done = True
        if h.done:
            self.next_hand()
        else:
            self.redraw(msg=True, hands=True, footer=True)

    def next_hand(self):
        """今の手が終わったら次の手へ。全部終わったらディーラーの番。"""
        while self.cur < len(self.hands) and self.hands[self.cur].done:
            self.cur += 1
            if self.cur < len(self.hands):
                h = self.hands[self.cur]
                if h.value() >= 21:
                    h.done = True
        if self.cur < len(self.hands):
            self.redraw(msg=True, hands=True, footer=True)
            return
        self.cur = len(self.hands) - 1
        self.finish()

    def finish(self):
        """ディーラーが伏せたカードを開き、1 枚ずつ引いて、勝ち負けを決める。"""
        self.phase = "done"
        self.hurry = False
        self.msg = ""
        alive = [h for h in self.hands if not (h.busted() or h.natural() or h.surrendered)]
        draws = bool(alive) and not is_blackjack(self.dealer)
        # 先に自分の手の終わりの形を見せてから、伏せたカードを開く
        self.redraw(msg=True, hands=True, footer=True)
        self.wait(SHORT_MS)
        self.hole = False
        total = hand_value(self.dealer)[0]
        name = RANKS[rank(self.dealer[1])]
        if is_blackjack(self.dealer):
            self.say("伏せたカードは %s。ブラックジャックです" % name, dealer=True)
        elif draws:
            self.say("伏せたカードは %s。合計 %d です" % (name, total), dealer=True)
        else:
            self.redraw(dealer=True)
        if draws:
            while total < 17:
                self.say("%d なので、もう 1 枚引きます" % total)
                self.dealer.append(self.draw_card_from_shoe())
                total = hand_value(self.dealer)[0]
                name = RANKS[rank(self.dealer[-1])]
                if total > 21:
                    self.say("%s を引いて %d。バストです" % (name, total), dealer=True)
                else:
                    self.say("%s を引いて %d です" % (name, total), dealer=True)
            if total <= 21:
                self.say("%d で止まります" % total)
        self.settle()

    def settle(self):
        st = self.st
        d = hand_value(self.dealer)[0]
        d_bj = is_blackjack(self.dealer)
        net = 0
        ins = 0
        if self.insurance:
            ins = self.insurance * 2 if d_bj else -self.insurance
            if d_bj:
                st["chips"] += self.insurance * 3
            net += ins
        for h in self.hands:
            v = h.value()
            if h.surrendered:
                pay = h.bet // 2
                h.result = "サレンダー %s" % fmt_chips(pay - h.bet)
            elif h.natural() and not d_bj:
                pay = h.bet + h.bet * 3 // 2
                h.result = "ブラックジャック %s" % fmt_chips(h.bet * 3 // 2)
            elif h.natural() and d_bj:
                pay = h.bet
                h.result = "引き分け"
            elif v > 21:
                pay = 0
                h.result = "バスト %s" % fmt_chips(-h.bet)
            elif d_bj or (d <= 21 and d > v):
                pay = 0
                h.result = "負け %s" % fmt_chips(-h.bet)
            elif d > 21 or v > d:
                pay = h.bet * 2
                h.result = "勝ち %s" % fmt_chips(h.bet)
            else:
                pay = h.bet
                h.result = "引き分け"
            st["chips"] += pay
            net += pay - h.bet
        if not PAPER:
            # Core2 は見出しが狭いので、結果は短く
            for h in self.hands:
                h.result = h.result.replace("ブラックジャック", "BJ")
        if st["chips"] > st["best"]:
            st["best"] = st["chips"]
        if ins:
            self.msg = "合計 %s（保険 %s）" % (fmt_chips(net), fmt_chips(ins))
        elif len(self.hands) == 1:
            self.msg = self.hands[0].result
        else:
            self.msg = "合計 %s" % fmt_chips(net)
        self.phase = "bet"
        if st["chips"] < BETS[0]:
            self.bankrupt()
            self.msg = "チップが無くなりました。%d 枚に戻します" % START_CHIPS
        self.clamp_bet()
        save_state(st)
        self.redraw(header=True, msg=True, hands=True, footer=True)

    # ---- 入口

    def power_off(self):
        """チップを残して電源を切る（時計セイバーモードなら時計を起動する）。戻らない。"""
        save_state(self.st)
        launcher.power_off(self.btn_power)

    def run(self):
        self.draw_all()
        while True:
            ev = event()
            k = ev[0]
            if self.phase == "bet":
                if k in ("A", "C"):
                    if self.change_bet(-1 if k == "A" else 1):
                        save_state(self.st)
                        self.redraw(header=not PAPER, footer=True)
                elif k == "B":
                    self.deal()
                elif k == "tap":
                    x, y = ev[1], ev[2]
                    if hit(x, y, self.btn_quit):
                        return
                    if PAPER and hit(x, y, self.btn_clean):
                        launcher.clean_screen(self.draw_all)
                    elif PAPER and hit(x, y, self.btn_power):
                        self.power_off()
                    elif PAPER and hit(x, y, self.btn_minus):
                        if self.change_bet(-1):
                            save_state(self.st)
                            self.redraw(footer=True)
                    elif PAPER and hit(x, y, self.btn_plus):
                        if self.change_bet(1):
                            save_state(self.st)
                            self.redraw(footer=True)
                    elif PAPER and hit(x, y, self.btn_deal):
                        self.deal()
                continue
            # 保険の返事・遊ぶ
            if self.phase == "ins" and k != "tap":
                if not PAPER and k in ("A", "B"):
                    self.insure(k == "A")
            elif k == "tap":
                x, y = ev[1], ev[2]
                if hit(x, y, self.btn_quit):
                    return
                if PAPER and hit(x, y, self.btn_clean):
                    launcher.clean_screen(self.draw_all)
                elif PAPER and hit(x, y, self.btn_power):
                    self.power_off()
                elif self.phase == "ins":
                    if PAPER and hit(x, y, self.btn_hit):
                        self.insure(True)
                    elif PAPER and hit(x, y, self.btn_stand):
                        self.insure(False)
                elif PAPER and hit(x, y, self.btn_hit):
                    self.hit_card()
                elif PAPER and hit(x, y, self.btn_stand):
                    self.stand()
                elif PAPER and hit(x, y, self.btn_double):
                    self.double()
                elif hit(x, y, self.btn_split):
                    self.split()
                elif hit(x, y, self.btn_surrender):
                    self.surrender()
            elif PAPER:
                pass  # 遊んでいる間、ダイヤルは使わない
            elif k == "A":
                self.hit_card()
            elif k == "B":
                self.stand()
            elif k == "C":
                self.double()


def main():
    global T
    T = theme()
    st = load_state()
    Table(st).run()
    save_state(st)
    launcher.home()


main()
