# マインスイーパ（Core2 / Paper、タッチで操作）
#
# 地雷の無いマスを全部開ければクリア。開けたマスの数字は、まわり 8 マスにある地雷の数。
#
#   触る        マスを開ける（旗モードのときは旗を立てる・外す）
#   長押し      旗を立てる・外す（旗モードのときは開ける）
#   数字を触る  まわりの旗の数が数字と同じなら、残りのまわりのマスをまとめて開ける
#
# 最初に開けるマスとそのまわりには地雷を置かない（最初の 1 手で負けない）。
#
# ボタン:
#   Paper  画面下の「触ると: 開ける / 旗」「新しく」「メニュー」と、右上の「終了」「画面をきれいにする」
#          「電源」（時計セイバーモードの間は時計の絵）。メニューでは右上に「画面をきれいにする」「電源」。
#          ダイヤルの上・下で開ける / 旗を切り替え、押し込みでメニュー。
#   Core2  画面下の A: 開ける / 旗、B: 新しく、C: メニュー
# 遊び方はメニューの「遊び方」で出す。
#
# 難しさごとの一番速い記録を /config/mines.json に残す。

import os
import random
import time

import M5
import launcher
from launcher import gfx

PAPER = gfx.is_epd()
LONG_MS = 450  # これより長く触ると長押し
STATE_PATH = "/sd/config/mines.json"

# 難しさ: (名前, 列, 行, 地雷)。画面の大きさに合わせて端末ごとに変える
LEVELS_PAPER = (("初級", 8, 10, 10), ("中級", 10, 13, 22), ("上級", 12, 16, 40))
LEVELS_CORE2 = (("初級", 9, 7, 10), ("中級", 12, 8, 17), ("上級", 16, 10, 30))

# マスの中身（board）: 0〜8 がまわりの地雷の数、MINE が地雷
MINE = 9
# マスの状態（state）
CLOSED = 0
OPEN = 1
FLAG = 2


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
        t.levels = LEVELS_PAPER
        t.hdr = 72
        t.ftr = 112  # 下のボタンの段
        t.margin = 12
        t.bg = 0xFFFFFF
        t.fg = 0x000000
        t.sub = 0x666666
        t.light = 0xCCCCCC
        t.closed = 0xBBBBBB
        t.closed_hi = 0xEEEEEE
        t.closed_lo = 0x777777
        t.opened = 0xFFFFFF
        t.grid = 0x999999
        t.boom = 0x000000
        t.flag = 0x000000
        t.nums = (0, 0x000000, 0x000000, 0x000000, 0x000000, 0x000000, 0x000000, 0x000000, 0x000000)
        t.num_font = getattr(fonts, "DejaVu40", None) or t.font
        t.num_font_small = getattr(fonts, "DejaVu24", None) or t.font
    else:
        t.levels = LEVELS_CORE2
        t.hdr = 22
        t.ftr = 16  # A / B / C の説明
        t.margin = 2
        t.bg = 0x202428
        t.fg = 0xF0F0F0
        t.sub = 0xA0A0A0
        t.light = 0x606060
        t.closed = 0x8C9299
        t.closed_hi = 0xC8CDD2
        t.closed_lo = 0x50555A
        t.opened = 0xD8DCE0
        t.grid = 0xA8ADB2
        t.boom = 0xE02020
        t.flag = 0xE02020
        t.nums = (0, 0x1A4FE0, 0x1C8A2C, 0xD02020, 0x1A1A8C, 0x8C1A1A, 0x168A8A, 0x101010, 0x707070)
        t.num_font = getattr(fonts, "DejaVu18", None) or t.font
        t.num_font_small = getattr(fonts, "DejaVu12", None) or t.font
    return t


T = None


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


def event(tick_ms=None):
    """次の操作を待って返す。

    ("tap", x, y) / ("long", x, y) / ("A",) ("B",) ("C",)（Paper はダイヤルの上・押し込み・下）
    tick_ms を渡すと、その間に何も無ければ ("tick",) を返す。
    """
    start_wait = time.ticks_ms()
    while True:
        M5.update()
        for n in "ABC":
            if getattr(M5, "Btn" + n).wasPressed():
                return (n,)
        p = _touch()
        if p is not None:
            x, y = p
            if not (0 <= y < T.h):
                # Core2 の画面の下（A / B / C の所）はボタンとして届く
                wait_release()
                continue
            start = time.ticks_ms()
            while _touch() is not None:
                M5.update()
                if time.ticks_diff(time.ticks_ms(), start) > LONG_MS:
                    return ("long", x, y)
                time.sleep_ms(10)
            M5.update()
            return ("tap", x, y)
        if tick_ms is not None and time.ticks_diff(time.ticks_ms(), start_wait) >= tick_ms:
            return ("tick",)
        time.sleep_ms(15)


def hit(x, y, r):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


# ---------------------------------------------------------------- 保存


def load_state():
    import json

    try:
        with open(STATE_PATH) as f:
            st = json.load(f)
    except Exception:  # noqa: BLE001
        st = {}
    st.setdefault("level", 0)
    st.setdefault("best", {})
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
        print("mines: save", e)


def best_key(level):
    # 端末で盤の大きさが違うので、記録も分ける
    return ("paper" if PAPER else "core2") + str(level)


def fmt_time(sec):
    if sec >= 60:
        return "%d分%02d秒" % (sec // 60, sec % 60)
    return "%d秒" % sec


# ---------------------------------------------------------------- 描く部品


def power_rect():
    """電源ボタンの位置（Paper のヘッダーの右端）。"""
    return (T.w - 12 - gfx.CLEAN_W, 10, gfx.CLEAN_W, T.hdr - 23)


def clean_rect():
    """「画面をきれいにする」ボタンの位置（Paper のヘッダー、電源ボタンの左隣）。"""
    return (power_rect()[0] - 8 - gfx.CLEAN_W, 10, gfx.CLEAN_W, T.hdr - 23)


def quit_rect():
    """「終了」ボタンの位置（Paper のヘッダー、「画面をきれいにする」の左隣）。"""
    return (clean_rect()[0] - 8 - 100, 10, 100, T.hdr - 23)


def power_off(st):
    """記録を残して電源を切る（時計セイバーモードなら時計を起動する）。戻らない。"""
    save_state(st)
    launcher.power_off(power_rect())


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


def draw_flag(cx, cy, s, color, pole):
    """旗（三角の布と柱と台）。s はマスの大きさ。"""
    lcd = M5.Lcd
    top = cy - s * 3 // 10
    bottom = cy + s * 2 // 10
    px = cx + s // 10
    lcd.fillTriangle(px, top, px, top + s * 2 // 7, cx - s * 3 // 10, top + s // 7, color)
    t = max(2, s // 16)
    lcd.fillRect(px, top, t, bottom - top, pole)
    lcd.fillRect(cx - s // 5, bottom, s * 2 // 5 + t, max(2, s // 12), pole)


def draw_mine(cx, cy, s, color, bg):
    lcd = M5.Lcd
    r = s * 2 // 9
    k = r + r // 2  # とげの長さ
    t = max(1, s // 24)
    lcd.fillRect(cx - k, cy - t, k * 2 + 1, t * 2 + 1, color)
    lcd.fillRect(cx - t, cy - k, t * 2 + 1, k * 2 + 1, color)
    d = k * 3 // 4
    for o in range(-t, t + 1):
        lcd.drawLine(cx - d + o, cy - d, cx + d + o, cy + d, color)
        lcd.drawLine(cx + d + o, cy - d, cx - d + o, cy + d, color)
    lcd.fillCircle(cx, cy, r, color)
    lcd.fillCircle(cx - r // 3, cy - r // 3, max(1, r // 4), bg)


def draw_cross(cx, cy, s, color):
    lcd = M5.Lcd
    k = s * 3 // 10
    for o in (-1, 0, 1):
        lcd.drawLine(cx - k + o, cy - k, cx + k + o, cy + k, color)
        lcd.drawLine(cx + k + o, cy - k, cx - k + o, cy + k, color)


# ---------------------------------------------------------------- ゲーム


class Game:
    def __init__(self, st, level):
        self.st = st
        self.level = level
        self.name, self.cols, self.rows, self.mines = T.levels[level]
        self.n = self.cols * self.rows
        self.board = [0] * self.n
        self.state = [CLOSED] * self.n
        self.placed = False  # 地雷は最初に開けたときに置く
        self.flags = 0
        self.opened = 0
        self.over = None  # None / "win" / "lose"
        self.boom = -1
        self.flag_mode = False
        self.started = None
        self.elapsed = 0
        self.record = False
        self._layout()

    # ---- 配置

    def _layout(self):
        area_w = T.w - T.margin * 2
        area_h = T.h - T.hdr - T.ftr - T.margin * 2
        self.cell = min(area_w // self.cols, area_h // self.rows)
        self.bw = self.cell * self.cols
        self.bh = self.cell * self.rows
        self.bx = (T.w - self.bw) // 2
        self.by = T.hdr + T.margin + (area_h - self.bh) // 2
        self.num_font = T.num_font if self.cell >= (50 if PAPER else 22) else T.num_font_small
        if PAPER:
            bw = (T.w - 24 * 2 - 12 * 2) // 3
            y = T.h - T.ftr + 16
            self.btn_mode = (24, y, bw, T.ftr - 32)
            self.btn_new = (24 + bw + 12, y, bw, T.ftr - 32)
            self.btn_menu = (24 + (bw + 12) * 2, y, bw, T.ftr - 32)
            # 右上に「終了」「画面をきれいにする」「電源」を並べる
            self.btn_quit = quit_rect()
            self.btn_clean = clean_rect()
            self.btn_power = power_rect()

    def neighbors(self, i):
        r, c = divmod(i, self.cols)
        out = []
        for dr in (-1, 0, 1):
            rr = r + dr
            if rr < 0 or rr >= self.rows:
                continue
            for dc in (-1, 0, 1):
                cc = c + dc
                if (dr or dc) and 0 <= cc < self.cols:
                    out.append(rr * self.cols + cc)
        return out

    def place(self, first):
        safe = set(self.neighbors(first))
        safe.add(first)
        cand = [i for i in range(self.n) if i not in safe]
        if len(cand) < self.mines:  # 盤が小さすぎるときは最初のマスだけ避ける
            cand = [i for i in range(self.n) if i != first]
        for k in range(self.mines):
            j = random.randint(k, len(cand) - 1)
            cand[k], cand[j] = cand[j], cand[k]
            self.board[cand[k]] = MINE
        for i in range(self.n):
            if self.board[i] != MINE:
                self.board[i] = sum(1 for j in self.neighbors(i) if self.board[j] == MINE)
        self.placed = True
        self.started = time.ticks_ms()

    # ---- 描く

    def cell_xy(self, i):
        r, c = divmod(i, self.cols)
        return self.bx + c * self.cell, self.by + r * self.cell

    def draw_cell(self, i):
        lcd = M5.Lcd
        x, y = self.cell_xy(i)
        s = self.cell
        cx, cy = x + s // 2, y + s // 2
        st = self.state[i]
        v = self.board[i]
        reveal_mine = self.over == "lose" and v == MINE and st != FLAG
        if st == OPEN or reveal_mine:
            bg = T.boom if i == self.boom else T.opened
            lcd.fillRect(x, y, s, s, bg)
            lcd.drawRect(x, y, s + 1, s + 1, T.grid)
            if v == MINE:
                fg = T.opened if (i == self.boom and PAPER) else 0x000000
                draw_mine(cx, cy, s, fg, bg)
            elif v:
                lcd.setFont(self.num_font)
                lcd.setTextColor(T.nums[v], bg)
                lcd.drawCenterString(str(v), cx + 1, cy - lcd.fontHeight(self.num_font) // 2)
            return
        # 閉じたマス: 盛り上がった四角
        b = max(2, s // 14)
        lcd.fillRect(x, y, s, s, T.closed_lo)
        lcd.fillRect(x, y, s - b, s - b, T.closed_hi)
        lcd.fillRect(x + b, y + b, s - b * 2, s - b * 2, T.closed)
        if PAPER:
            lcd.drawRect(x, y, s + 1, s + 1, T.grid)
        if st == FLAG:
            draw_flag(cx, cy, s, T.flag, 0x000000)
            if self.over == "lose" and v != MINE:  # 間違った旗
                draw_cross(cx, cy, s, 0x000000 if PAPER else 0xFFFFFF)

    def header_text(self):
        if self.over == "win":
            t = "クリア！ " + fmt_time(self.elapsed)
            if self.record:
                t += "（新記録）"
            return t
        if self.over == "lose":
            return "地雷を開けました…"
        t = "%s　残り %d" % (self.name, self.mines - self.flags)
        if not PAPER and self.started is not None:
            t += "　%s" % fmt_time(self.now())
        return t

    def now(self):
        if self.started is None:
            return 0
        return time.ticks_diff(time.ticks_ms(), self.started) // 1000

    def draw_header(self):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, T.w, T.hdr, T.bg)
        lcd.setFont(T.font)
        lcd.setTextColor(T.fg, T.bg)
        if PAPER:
            text = gfx.fit(self.header_text(), self.btn_quit[0] - 8 - 20)
            lcd.drawString(text, 20, (T.hdr - 3 - T.font_h) // 2)
            lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)
            button(self.btn_quit, "終了")
            gfx.clean_button(*self.btn_clean)
            gfx.power_button(*self.btn_power)
        else:
            lcd.drawString(self.header_text(), 4, (T.hdr - T.font_h) // 2)
            mode = "旗" if self.flag_mode else "開"
            mw = lcd.textWidth(mode) + 8
            bg = T.flag if self.flag_mode else T.light
            lcd.fillRoundRect(T.w - mw - 4, 2, mw, T.hdr - 4, 4, bg)
            lcd.setTextColor(0xFFFFFF, bg)
            lcd.drawCenterString(mode, T.w - mw // 2 - 4, (T.hdr - T.font_h) // 2)

    def draw_footer(self):
        lcd = M5.Lcd
        if PAPER:
            button(self.btn_mode, "触ると: 旗" if self.flag_mode else "触ると: 開ける", inverted=self.flag_mode)
            button(self.btn_new, "新しく")
            button(self.btn_menu, "メニュー")
            return
        y = T.h - T.ftr
        lcd.fillRect(0, y, T.w, T.ftr, T.bg)
        lcd.setFont(T.font)
        lcd.setTextColor(T.sub, T.bg)
        ty = y + (T.ftr - T.font_h) // 2
        lcd.drawCenterString("開ける" if self.flag_mode else "旗", 55, ty)
        lcd.drawCenterString("新しく", 160, ty)
        lcd.drawCenterString("メニュー", 265, ty)

    def draw_all(self):
        lcd = M5.Lcd
        gfx.epd_mode("quality")
        lcd.startWrite()
        lcd.fillScreen(T.bg)
        self.draw_header()
        if PAPER:
            for k in range(1, 3):
                lcd.drawRect(self.bx - k, self.by - k, self.bw + 1 + 2 * k, self.bh + 1 + 2 * k, T.fg)
        for i in range(self.n):
            self.draw_cell(i)
        self.draw_footer()
        lcd.endWrite()

    def redraw(self, cells, header=True, footer=False):
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        lcd.startWrite()
        for i in cells:
            self.draw_cell(i)
        if header:
            self.draw_header()
        if footer:
            self.draw_footer()
        lcd.endWrite()

    # ---- 動かす

    def open(self, i):
        """マスを開ける。開けたマスの一覧を返す（0 のマスはまわりも続けて開ける）。"""
        if not self.placed:
            self.place(i)
        if self.state[i] != CLOSED:
            return []
        if self.board[i] == MINE:
            self.state[i] = OPEN
            self.boom = i
            self.lose()
            return None
        changed = []
        stack = [i]
        while stack:
            j = stack.pop()
            if self.state[j] != CLOSED:
                continue
            self.state[j] = OPEN
            self.opened += 1
            changed.append(j)
            if self.board[j] == 0:
                for k in self.neighbors(j):
                    if self.state[k] == CLOSED:
                        stack.append(k)
        return changed

    def lose(self):
        self.over = "lose"
        self.elapsed = self.now()

    def win(self):
        self.over = "win"
        self.elapsed = self.now()
        # 残りの地雷に旗を立てて見せる
        for i in range(self.n):
            if self.board[i] == MINE and self.state[i] != FLAG:
                self.state[i] = FLAG
                self.flags += 1
        key = best_key(self.level)
        best = self.st["best"].get(key)
        if best is None or self.elapsed < best:
            self.st["best"][key] = self.elapsed
            self.record = True
            save_state(self.st)

    def finish_redraw(self, changed):
        if self.over == "lose":
            # 地雷と間違った旗を全部見せる
            cells = [i for i in range(self.n) if self.board[i] == MINE or self.state[i] == FLAG]
            self.redraw(set(cells) | set(changed))
            return
        if self.opened == self.n - self.mines:
            self.win()
            cells = [i for i in range(self.n) if self.board[i] == MINE]
            self.redraw(set(cells) | set(changed))
            return
        self.redraw(changed)

    def act_open(self, i):
        st = self.state[i]
        if st == FLAG:
            return
        if st == OPEN:
            self.chord(i)
            return
        changed = self.open(i)
        self.finish_redraw(changed or [])

    def chord(self, i):
        """開けた数字のまわりの旗が数字と同じなら、残りのまわりを開ける。"""
        v = self.board[i]
        if not v:
            return
        nb = self.neighbors(i)
        if sum(1 for j in nb if self.state[j] == FLAG) != v:
            return
        changed = []
        for j in nb:
            if self.state[j] == CLOSED:
                r = self.open(j)
                if r is None:
                    changed.append(j)
                    break
                changed += r
        if changed:
            self.finish_redraw(changed)

    def act_flag(self, i):
        st = self.state[i]
        if st == OPEN:
            self.chord(i)
            return
        if st == FLAG:
            self.state[i] = CLOSED
            self.flags -= 1
        else:
            self.state[i] = FLAG
            self.flags += 1
        self.redraw([i])

    def toggle_mode(self):
        self.flag_mode = not self.flag_mode
        self.redraw([], header=not PAPER, footer=True)

    def tap(self, x, y, long):
        if not hit(x, y, (self.bx, self.by, self.bw, self.bh)):
            return False
        i = ((y - self.by) // self.cell) * self.cols + (x - self.bx) // self.cell
        if self.over:
            return "new"  # 終わった後に盤を触ると、次のゲーム
        if long != self.flag_mode:
            self.act_flag(i)
        else:
            self.act_open(i)
        return True

    def run(self):
        """遊ぶ。("new",) / ("menu",) / ("quit",) を返す。"""
        self.draw_all()
        last_sec = -1
        while True:
            tick = None if PAPER or self.over or self.started is None else 200
            ev = event(tick)
            k = ev[0]
            if k == "tick":
                s = self.now()
                if s != last_sec:
                    last_sec = s
                    M5.Lcd.startWrite()
                    self.draw_header()
                    M5.Lcd.endWrite()
                continue
            if PAPER:
                if k in ("A", "C"):
                    self.toggle_mode()
                elif k == "B":
                    return ("menu",)
                else:
                    x, y = ev[1], ev[2]
                    r = self.tap(x, y, k == "long")
                    if r == "new":
                        return ("new",)
                    if r:
                        pass  # 盤を触った
                    elif hit(x, y, self.btn_mode):
                        self.toggle_mode()
                    elif hit(x, y, self.btn_new):
                        return ("new",)
                    elif hit(x, y, self.btn_menu):
                        return ("menu",)
                    elif hit(x, y, self.btn_quit):
                        return ("quit",)
                    elif hit(x, y, self.btn_clean):
                        launcher.clean_screen(self.draw_all)
                    elif hit(x, y, self.btn_power):
                        power_off(self.st)
                wait_release()
                continue
            if k == "A":
                self.toggle_mode()
            elif k == "B":
                return ("new",)
            elif k == "C":
                return ("menu",)
            else:
                if self.tap(ev[1], ev[2], k == "long") == "new":
                    return ("new",)
            wait_release()


# ---------------------------------------------------------------- メニュー


def menu(st, current):
    """難しさを選ぶ。("level", n) / ("back",) / ("quit",) を返す。"""
    items = []
    for k, (name, cols, rows, mines) in enumerate(T.levels):
        best = st["best"].get(best_key(k))
        sub = "%dx%d 地雷 %d" % (cols, rows, mines)
        if best is not None:
            sub += "　記録 " + fmt_time(best)
        items.append((name, sub))
    pad = 24 if PAPER else 8
    bh = 96 if PAPER else 36
    gap = 20 if PAPER else 6
    top = (T.hdr + 24) if PAPER else T.hdr + 4
    rects = [(pad, top + k * (bh + gap), T.w - pad * 2, bh) for k in range(len(items))]
    small_y = top + len(items) * (bh + gap) + gap
    sw = (T.w - pad * 4) // 3
    back = (pad, small_y, sw, bh)
    help_ = (pad * 2 + sw, small_y, sw, bh)
    quit_ = (T.w - pad - sw, small_y, sw, bh)
    clean = clean_rect() if PAPER else None
    power = power_rect() if PAPER else None

    def draw():
        draw_menu(items, rects, back, help_, quit_, clean, power, current)

    draw()
    wait_release()
    while True:
        ev = event()
        if ev[0] == "B" or (not PAPER and ev[0] in ("A", "C")):
            return ("back",)
        if ev[0] in ("tap", "long"):
            x, y = ev[1], ev[2]
            for k, r in enumerate(rects):
                if hit(x, y, r):
                    return ("level", k)
            if hit(x, y, back):
                return ("back",)
            if hit(x, y, quit_):
                return ("quit",)
            if hit(x, y, help_):
                wait_release()
                rules()
                draw()
                wait_release()
            if clean and hit(x, y, clean):
                launcher.clean_screen(draw)
                wait_release()
            if power and hit(x, y, power):
                power_off(st)


RULES = (
    "地雷の無いマスを全部開ければクリアです。",
    "開けたマスの数字は、まわり 8 マスにある地雷の数です。",
    "最初に開けるマスとそのまわりには、地雷を置きません。",
    "",
    "触る: マスを開ける（旗モードのときは旗を立てる・外す）",
    "長押し: 旗を立てる・外す（旗モードのときは開ける）",
    "数字を触る: まわりの旗の数が数字と同じなら、残りのまわりのマスをまとめて開ける",
    "",
)
RULES_PAPER = ("ダイヤルの上・下: 開ける / 旗の切り替え", "ダイヤルの押し込み: メニュー")
RULES_CORE2 = ("A: 開ける / 旗の切り替え　B: 新しく　C: メニュー",)


def rules():
    """遊び方を出す。触るかボタンを押すと戻る。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    lcd.fillScreen(T.bg)
    lcd.setFont(T.font)
    lcd.setTextColor(T.fg, T.bg)
    if PAPER:
        lcd.drawString("遊び方", 20, (T.hdr - 3 - T.font_h) // 2)
        lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)
        x, y, gap = 28, T.hdr + 24, 8
    else:
        lcd.drawString("遊び方", 4, (T.hdr - T.font_h) // 2)
        x, y, gap = 6, T.hdr + 4, 2
    for para in RULES + (RULES_PAPER if PAPER else RULES_CORE2):
        if not para:
            y += T.font_h // 2
            continue
        for line in gfx.wrap(para, T.w - x * 2):
            lcd.drawString(line, x, y)
            y += T.font_h + gap
    lcd.setTextColor(T.sub, T.bg)
    lcd.drawCenterString("触ると戻ります", T.w // 2, T.h - (60 if PAPER else T.ftr + T.font_h))
    lcd.endWrite()
    event()


def draw_menu(items, rects, back, help_, quit_, clean, power, current):
    """難しさを選ぶ画面を全部描く。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    lcd.fillScreen(T.bg)
    lcd.setFont(T.font)
    lcd.setTextColor(T.fg, T.bg)
    if PAPER:
        lcd.drawString("難しさを選ぶ", 20, (T.hdr - 3 - T.font_h) // 2)
        lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)
        gfx.clean_button(*clean)
        gfx.power_button(*power)
    else:
        lcd.drawString("難しさを選ぶ", 4, (T.hdr - T.font_h) // 2)
    for k, (name, sub) in enumerate(items):
        x, y, w, h = rects[k]
        inv = k == current
        fg, bg = (T.bg, T.fg) if inv else (T.fg, T.bg)
        r = 12 if PAPER else 6
        lcd.fillRoundRect(x, y, w, h, r, bg)
        lcd.drawRoundRect(x, y, w, h, r, T.fg)
        if PAPER:
            lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, r - 1, T.fg)
        lcd.setTextColor(fg, bg)
        if PAPER:
            lcd.drawString(name, x + 20, y + 12)
            lcd.drawString(sub, x + 20, y + h - 12 - T.font_h)
        else:
            lcd.drawString(name, x + 8, y + (h - T.font_h) // 2)
            lcd.drawRightString(sub, x + w - 8, y + (h - T.font_h) // 2)
    button(back, "もどる")
    button(help_, "遊び方")
    button(quit_, "終了")
    lcd.endWrite()


# ---------------------------------------------------------------- 入口


def main():
    global T
    T = theme()
    st = load_state()
    level = st["level"] if 0 <= st["level"] < len(T.levels) else 0
    game = Game(st, level)
    while True:
        act = game.run()
        wait_release()
        if act[0] == "quit":
            break
        if act[0] == "menu":
            r = menu(st, level)
            wait_release()
            if r[0] == "quit":
                break
            if r[0] == "back":
                continue
            level = r[1]
            if st["level"] != level:
                st["level"] = level
                save_state(st)
        game = Game(st, level)
    launcher.home()


main()
