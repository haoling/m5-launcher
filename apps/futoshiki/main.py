# 不等号パズル: 各行・各列に 1〜n を 1 つずつ、不等号に合うように入れるパズル（M5Paper、縦 540x960、タッチで操作）
#
#   ┌───────────────────────────┐
#   │ [終了] ステージ 12（5×5）[⏻]│ ← ⏻: 電源ボタン（時計セイバーモードの間は時計の絵）
#   ├───────────────────────────┤
#   │  ┌──┐ ┌──┐ ┌──┐ ┌──┐      │
#   │  │ 3│<│  │ │  │>│ 1│      │ ← マスを触って選び、下の数字で入れる
#   │  └──┘ └──┘ └──┘ └──┘      │    灰色のマスは最初から決まっている（変えられない）
#   │    ∧                      │
#   │  ...                       │
#   │  （決まりに反しているときの説明・ヒント）│
#   │ [1][2][3][4][5][消す]       │
#   │ [メモ][元に戻す][ヒント][最初から]│
#   │ [◀ 前] [一覧] [※] [次 ▶]   │ ← ※: 画面をきれいにする（キラキラの絵。残像を消す）
#   │ クリアしたステージ 12 / 400   │
#   └───────────────────────────┘
#
# 進み具合は /config/futoshiki.json に残す。
# 起動したときは、前回の続き（途中の盤面）があれば遊ぶ画面を、無ければステージ一覧を出す。
# 遊び方は、ステージ一覧の 1 ページ目の左下（「前へ」の場所）のボタンで出す。

import os
import time

import M5
import launcher
from launcher import gfx
from launcher.nap import nap

import logic

W = 540
H = 960
BLACK = 0x000000
WHITE = 0xFFFFFF
GRAY = 0x888888
LIGHT = 0xDDDDDD

HEADER_H = 72
BOARD_W = 504  # 盤の幅の上限
BY = 88
GAPS = {4: 30, 5: 26, 6: 22, 7: 20}  # マスの間（不等号を描く所）の幅

MSG_Y = 600
BTN_H = 72
PAD_Y = 664
ROW2_Y = 748
ROW3_Y = 832
STATUS_Y = 916
MARGIN = (W - BOARD_W) // 2  # 18

# 上の帯: 左に「終了」、真ん中に題、右に電源ボタン（時計セイバーモードの間は時計の絵）
QUIT = (12, 10, 110, HEADER_H - 23)
POWER = (W - 12 - 110, 10, 110, HEADER_H - 23)

STATE_PATH = "/sd/config/futoshiki.json"
STAGES = "stages.txt"

_ROW2_W = (BOARD_W - 3 * 8) // 4
MEMO, UNDO, HINT, RESET = [(MARGIN + k * (_ROW2_W + 8), ROW2_Y, _ROW2_W, BTN_H) for k in range(4)]
_ROW3_W = 162
# 「前」「一覧」「次」の間に「画面をきれいにする」ボタンを置く（3 つは少し細くする）
_NAV_W = (BOARD_W - gfx.CLEAN_W - 3 * 8) // 3  # 138
PREV = (MARGIN, ROW3_Y, _NAV_W, BTN_H)
LIST = (MARGIN + _NAV_W + 8, ROW3_Y, _NAV_W, BTN_H)
NEXT = (W - MARGIN - _NAV_W, ROW3_Y, _NAV_W, BTN_H)
CLEAN = (LIST[0] + _NAV_W + 8, ROW3_Y, gfx.CLEAN_W, BTN_H)


def _font(*names):
    fonts = M5.Lcd.FONTS
    for name in names:
        f = getattr(fonts, name, None)
        if f:
            return f
    return gfx.font()


# ---------------------------------------------------------------- 入力


def _touch():
    try:
        if M5.Touch.getCount() > 0:
            return M5.Touch.getX(), M5.Touch.getY()
    except Exception:  # noqa: BLE001
        pass
    return None


def _release():
    M5.update()
    while _touch() is not None or any(getattr(M5, "Btn" + n).isPressed() for n in "ABC"):
        M5.update()
        nap(20)
    M5.update()
    for n in "ABC":
        getattr(M5, "Btn" + n).wasPressed()


def event():
    """次の操作を待つ。("tap", x, y) か ("A",) ("B",) ("C",)（ダイヤルの上・押し込み・下）。"""
    _release()
    while True:
        M5.update()
        for n in "ABC":
            if getattr(M5, "Btn" + n).wasPressed():
                return (n,)
        p = _touch()
        if p is not None:
            return ("tap", p[0], p[1])
        nap(20)


def hit(x, y, rect):
    rx, ry, rw, rh = rect
    return rx <= x < rx + rw and ry <= y < ry + rh


# ---------------------------------------------------------------- 保存


def _mkdir(path):
    try:
        os.stat(path)
    except OSError:
        try:
            os.mkdir(path)
        except OSError as e:
            print("futoshiki: mkdir", path, e)


def load_state():
    import json

    try:
        with open(STATE_PATH) as f:
            st = json.load(f)
    except Exception:  # noqa: BLE001
        st = {}
    st.setdefault("stage", 0)
    st.setdefault("cleared", "")
    st.setdefault("boards", {})
    return st


def save_state(st):
    import json

    _mkdir("/sd/config")
    try:
        with open(STATE_PATH + ".tmp", "w") as f:
            json.dump(st, f)
        try:
            os.remove(STATE_PATH)
        except OSError:
            pass
        os.rename(STATE_PATH + ".tmp", STATE_PATH)
    except Exception as e:  # noqa: BLE001
        print("futoshiki: save", e)


def is_cleared(st, idx):
    c = st["cleared"]
    return idx < len(c) and c[idx] == "1"


def set_cleared(st, idx):
    c = st["cleared"]
    if len(c) <= idx:
        c += "0" * (idx + 1 - len(c))
    st["cleared"] = c[:idx] + "1" + c[idx + 1 :]


def count_cleared(st):
    return st["cleared"].count("1")


# ---------------------------------------------------------------- ステージ


def stage_count():
    try:
        return os.stat(STAGES)[6] // logic.LINE_LEN
    except OSError:
        return 0


def read_stage(idx):
    with open(STAGES) as f:
        f.seek(idx * logic.LINE_LEN)
        line = f.read(logic.LINE_LEN - 1)
    return logic.parse(line)


def stage_size(f, idx):
    f.seek(idx * logic.LINE_LEN)
    return int(f.read(1))


def size_starts(total):
    """大きさごとの最初のステージの番号 {大きさ: 番号}。ステージは大きさの順に並んでいる。"""
    out = {}
    with open(STAGES) as f:
        for n in range(4, logic.MAX_N + 1):
            lo, hi = 0, total
            while lo < hi:  # n 以上になる最初のステージ
                mid = (lo + hi) // 2
                if stage_size(f, mid) < n:
                    lo = mid + 1
                else:
                    hi = mid
            if lo < total and stage_size(f, lo) == n:
                out[n] = lo
    return out


# ---------------------------------------------------------------- 描く部品


def button(rect, label, inverted=False, enabled=True, arrow=None, font=None):
    lcd = M5.Lcd
    x, y, w, h = rect
    fg, bg = (WHITE, BLACK) if inverted else (BLACK if enabled else LIGHT, WHITE)
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    f = font or gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(fg, bg)
    fh = gfx.font_h(f)
    ty = y + (h - fh) // 2
    if not arrow:
        lcd.drawCenterString(label, x + w // 2, ty)
        return
    size = 20
    gap = 10
    total = size + gap + lcd.textWidth(label)
    sx = x + (w - total) // 2
    if arrow == "l":
        gfx.arrow(sx + size // 2, y + h // 2, size, True, fg)
        lcd.drawString(label, sx + size + gap, ty)
    else:
        lcd.drawString(label, sx, ty)
        gfx.arrow(sx + total - size // 2, y + h // 2, size, False, fg)


def flash(rect, label, arrow=None):
    """触ったボタンをすぐ反転して、押したことが分かるようにする。"""
    gfx.epd_mode("fastest")
    M5.Lcd.startWrite()
    try:
        button(rect, label, True, True, arrow)
    finally:
        M5.Lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）


def header(text, left="終了", power=True):
    """上の帯: 左に left のボタン（QUIT の位置）、真ん中に題、右に電源ボタン（POWER。power が False なら無し）。"""
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, HEADER_H, WHITE)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    tw = W - 2 * (POWER[2] + 12 + 8)
    lcd.drawCenterString(gfx.fit(text, tw), W // 2, (HEADER_H - 3 - gfx.font_h(f)) // 2)
    if left:
        button(QUIT, left)
    if power:
        gfx.power_button(*POWER)
    lcd.fillRect(0, HEADER_H - 3, W, 3, BLACK)


def power_off(st):
    """進み具合を残して電源を切る（時計セイバーモードなら時計を起動する）。戻らない。"""
    save_state(st)
    launcher.power_off(POWER)


RULES = (
    "どの行・どの列にも、1 から n（盤の大きさ）までの数を 1 つずつ入れます。",
    "不等号は、開いている側（大きい側）のマスに大きい数が入ることを表します。",
    "",
    "マスを触って選び、下の数字を触って入れます。「消す」で消します。灰色のマスは最初から決まっていて変えられません。",
    "メモ: 入にすると、数字を触ったときに、選んだマスに小さく書いたり消したりします。",
    "ヒント: 次に決まるマスを、理由と一緒に教えます。",
    "ダイヤル: 上で前のステージ、下で次のステージ、押し込みで一覧。",
)


def rules():
    """遊び方を出す。触るかダイヤルを押すと戻る。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    try:
        lcd.fillScreen(WHITE)
        header("遊び方", "もどる", False)
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        fh = gfx.font_h(f)
        y = HEADER_H + 24
        for para in RULES:
            if not para:
                y += fh // 2
                continue
            for line in gfx.wrap(para, W - 56):
                lcd.drawString(line, 28, y)
                y += fh + 8
        lcd.setTextColor(GRAY, WHITE)
        lcd.drawCenterString("触ると戻ります", W // 2, H - 60)
    finally:
        lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）
    event()


def clean_screen():
    """画面全体を黒→白と書き換えて残像を消す（同じ startWrite の中だとまとめられるので分ける）。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    for color in (BLACK, WHITE):
        lcd.startWrite()
        lcd.fillScreen(color)
        lcd.endWrite()
        time.sleep_ms(500)


# ---------------------------------------------------------------- 遊ぶ画面


class Game:
    def __init__(self, st, idx, total):
        self.st = st
        self.idx = idx
        self.total = total
        n, self.given, self.h, self.v, self.ans = read_stage(idx)
        self.n = n
        self.cells = n * n
        self.gap = GAPS[n]
        self.cell = (BOARD_W - (n - 1) * self.gap) // n
        self.pitch = self.cell + self.gap
        bw = n * self.cell + (n - 1) * self.gap
        self.bx = (W - bw) // 2
        self.bw = bw
        if self.cell >= 100:
            self.num_font = _font("DejaVu72", "DejaVu56", "DejaVu40")
        elif self.cell >= 76:
            self.num_font = _font("DejaVu56", "DejaVu40")
        else:
            self.num_font = _font("DejaVu40")
        if self.cell >= 90:
            self.memo_font = _font("DejaVu24", "DejaVu18")
        elif self.cell >= 50:
            self.memo_font = _font("DejaVu18", "DejaVu12")
        else:
            self.memo_font = _font("DejaVu12")
        self.pad_font = _font("DejaVu40") if n <= 6 else _font("DejaVu24")
        k = n + 1
        kw = (BOARD_W - (k - 1) * 6) // k
        self.keys = [(MARGIN + j * (kw + 6), PAD_Y, kw, BTN_H) for j in range(k)]

        saved = st["boards"].get(str(idx))
        self.board = list(self.given)
        self.memo = [0] * self.cells
        if isinstance(saved, dict):
            b = saved.get("b", "")
            m = saved.get("m")
            if len(b) == self.cells:
                self.board = [int(ch) for ch in b]
            if isinstance(m, list) and len(m) == self.cells:
                self.memo = m
        self.undo = []
        self.bad = set()
        self.wrong = set()  # ヒントで知らせた、答えと違うマス
        self.sel = -1
        self.memo_mode = False
        self.msg = ""
        self.done = logic.solved(self.board, self.ans)

    # ---- 描く

    def cell_xy(self, i):
        r, c = divmod(i, self.n)
        return self.bx + c * self.pitch, BY + r * self.pitch

    def _sign(self, a, rel, horiz):
        """マス a と右隣（horiz）・下隣の間の不等号。開いている側が大きい。"""
        lcd = M5.Lcd
        x, y = self.cell_xy(a)
        s = self.gap // 4  # とがった先から開いた側までの半分
        t = s * 2  # 開いた側の幅の半分
        d = -s if rel == logic.LT else s  # とがった先の向き（小さい方）
        thick = (-1, 0, 1) if self.gap < 26 else (-2, -1, 0, 1, 2)  # 太さ 3 か 5 ドット
        if horiz:
            cx, cy = x + self.cell + self.gap // 2, y + self.cell // 2
            for o in thick:
                lcd.drawLine(cx + d + o, cy, cx - d + o, cy - t, BLACK)
                lcd.drawLine(cx + d + o, cy, cx - d + o, cy + t, BLACK)
        else:
            cx, cy = x + self.cell // 2, y + self.cell + self.gap // 2
            for o in thick:
                lcd.drawLine(cx, cy + d + o, cx - t, cy - d + o, BLACK)
                lcd.drawLine(cx, cy + d + o, cx + t, cy - d + o, BLACK)

    def draw_cell(self, i):
        lcd = M5.Lcd
        x, y = self.cell_xy(i)
        cs = self.cell
        given = bool(self.given[i])
        bg = LIGHT if given else WHITE
        lcd.fillRect(x, y, cs, cs, bg)
        frame = 5 if i == self.sel else 2
        for k in range(frame):
            lcd.drawRect(x + k, y + k, cs - 2 * k, cs - 2 * k, BLACK)
        if self.board[i]:
            lcd.setFont(self.num_font)
            lcd.setTextColor(BLACK, bg)
            lcd.drawCenterString(str(self.board[i]), x + cs // 2 + 1, y + (cs - lcd.fontHeight(self.num_font)) // 2 + 1)
        elif self.memo[i]:
            lcd.setFont(self.memo_font)
            lcd.setTextColor(BLACK, bg)
            sub = (cs - 8) // 3
            fh = lcd.fontHeight(self.memo_font)
            for x1 in range(self.n):
                if self.memo[i] >> x1 & 1:
                    mx = x + 4 + (x1 % 3) * sub + sub // 2
                    my = y + 4 + (x1 // 3) * sub + (sub - fh) // 2
                    lcd.drawCenterString(str(x1 + 1), mx, my)
        if i in self.bad or i in self.wrong:
            # 決まりに反しているマス・答えと違うマス: 右上の黒い三角
            k = cs // 4
            lcd.fillTriangle(x + cs - k, y, x + cs - 1, y, x + cs - 1, y + k - 1, BLACK)

    def draw_msg(self):
        lcd = M5.Lcd
        lcd.fillRect(0, MSG_Y, W, PAD_Y - MSG_Y - 4, WHITE)
        if not self.msg:
            return
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        y = MSG_Y + 2
        for line in gfx.wrap(self.msg, BOARD_W)[:2]:
            lcd.drawCenterString(line, W // 2, y)
            y += gfx.font_h(f) + 4

    def draw_pad(self):
        on = not self.done
        for j, rect in enumerate(self.keys):
            if j < self.n:
                button(rect, str(j + 1), enabled=on, font=self.pad_font)
            else:
                button(rect, "消す", enabled=on)

    def draw_buttons(self):
        button(MEMO, "メモ", inverted=self.memo_mode and not self.done, enabled=not self.done)
        button(UNDO, "元に戻す", enabled=bool(self.undo))
        button(HINT, "ヒント", enabled=not self.done)
        button(RESET, "最初から")
        button(PREV, "前", enabled=self.idx > 0, arrow="l")
        button(LIST, "一覧")
        button(NEXT, "次", inverted=self.done and self.idx < self.total - 1, enabled=self.idx < self.total - 1, arrow="r")
        gfx.clean_button(*CLEAN)

    def draw_status(self):
        lcd = M5.Lcd
        lcd.fillRect(0, STATUS_Y - 6, W, H - STATUS_Y + 6, WHITE)
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(GRAY, WHITE)
        lcd.drawCenterString("クリアしたステージ %d / %d" % (count_cleared(self.st), self.total), W // 2, STATUS_Y)

    def draw_header(self):
        title = "ステージ %d（%d×%d）" % (self.idx + 1, self.n, self.n)
        if is_cleared(self.st, self.idx):
            title += " ★"
        header(title)

    def draw_all(self, clean=False):
        lcd = M5.Lcd
        if clean:
            clean_screen()
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            self.draw_header()
            n = self.n
            for i in range(self.cells):
                self.draw_cell(i)
                if self.h[i] and i % n < n - 1:
                    self._sign(i, self.h[i], True)
                if self.v[i] and i < self.cells - n:
                    self._sign(i, self.v[i], False)
            self.draw_msg()
            self.draw_pad()
            self.draw_buttons()
            self.draw_status()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    # ---- 動かす

    def _save(self):
        key = str(self.idx)
        if self.done or (self.board == self.given and not any(self.memo)):
            self.st["boards"].pop(key, None)
        else:
            self.st["boards"][key] = {"b": "".join(str(x) for x in self.board), "m": self.memo}
        self.st["stage"] = self.idx
        save_state(self.st)

    def apply(self, changes, record=True, msg=None, wrong=None, sel=None, redraw_buttons=False):
        """changes: [(マス, 数, メモ)]。盤面を変えて、変わったところだけ描き直す。"""
        lcd = M5.Lcd
        undo = []
        dirty = set()
        for i, x, m in changes:
            if self.board[i] != x or self.memo[i] != m:
                undo.append((i, self.board[i], self.memo[i]))
                self.board[i] = x
                self.memo[i] = m
                dirty.add(i)
        if record and undo:
            self.undo.append(undo)
            if len(self.undo) > 200:
                self.undo.pop(0)
        old_bad = self.bad | self.wrong
        self.bad, vmsg = logic.violations(self.n, self.board, self.h, self.v)
        self.wrong = wrong or set()
        dirty |= old_bad ^ (self.bad | self.wrong)
        was_done = self.done
        self.done = logic.solved(self.board, self.ans)
        if sel is not None and sel != self.sel:
            if self.sel >= 0:
                dirty.add(self.sel)
            self.sel = sel
            if sel >= 0:
                dirty.add(sel)
        if self.done and self.sel >= 0:
            dirty.add(self.sel)
            self.sel = -1
        if self.done:
            self.msg = "クリア！ おめでとうございます"
        else:
            self.msg = msg or vmsg or ""

        gfx.epd_mode("fast")
        lcd.startWrite()
        try:
            for i in dirty:
                self.draw_cell(i)
            self.draw_msg()
            if redraw_buttons or bool(undo) or self.done != was_done:
                self.draw_buttons()
            if self.done and not was_done:
                self.draw_pad()
                set_cleared(self.st, self.idx)
                self.draw_header()
                self.draw_status()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）
        if changes:
            self._save()

    def _peers(self, i):
        n = self.n
        r, c = divmod(i, n)
        return [r * n + k for k in range(n) if k != c] + [k * n + c for k in range(n) if k != r]

    def _put(self, i, x):
        """マス i に x を入れる変更。同じ行・列のメモから x を消す。"""
        changes = [(i, x, self.memo[i])]
        bit = 1 << (x - 1)
        for j in self._peers(i):
            if not self.board[j] and self.memo[j] & bit:
                changes.append((j, 0, self.memo[j] & ~bit))
        return changes

    def tap_cell(self, i):
        if self.done:
            return
        if self.given[i]:
            self.apply([], msg="灰色のマスは最初から決まっています")
            return
        self.apply([], msg=self.msg if self.msg and self.bad else "", sel=i)

    def key(self, j):
        if self.done:
            return
        i = self.sel
        if i < 0:
            self.apply([], msg="先にマスを触って選んでください")
            return
        if j == self.n:  # 消す
            if self.board[i]:
                self.apply([(i, 0, self.memo[i])])
            elif self.memo[i]:
                self.apply([(i, 0, 0)])
            return
        x = j + 1
        if self.memo_mode:
            if self.board[i]:
                self.apply([], msg="数を入れたマスにはメモできません（消すと書けます）")
                return
            self.apply([(i, 0, self.memo[i] ^ (1 << j))])
            return
        if self.board[i] == x:
            return
        self.apply(self._put(i, x))

    def do_undo(self):
        if not self.undo:
            return
        last = self.undo.pop()
        self.apply([(i, x, m) for i, x, m in reversed(last)], record=False, redraw_buttons=True)

    def do_hint(self):
        if self.done:
            return
        wrong = set(i for i in range(self.cells) if self.board[i] and self.board[i] != self.ans[i])
        if wrong:
            self.apply([], msg="違う数が入っています（三角のマス）", wrong=wrong)
            return
        r = logic.step(self.n, self.board, self.h, self.v)
        if r:
            i, x, why, _ = r
        else:  # 解けるステージなので来ないはずだが、来たら答えから 1 マス出す
            i = self.board.index(0)
            x = self.ans[i]
            why = "ここは %d です" % x
        self.apply(self._put(i, x), msg=why, sel=i)

    def do_reset(self):
        changes = [(i, self.given[i], 0) for i in range(self.cells) if self.board[i] != self.given[i] or self.memo[i]]
        if changes:
            self.apply(changes, msg="最初からにしました（元に戻すで戻せます）", sel=-1)

    def toggle_memo(self):
        if self.done:
            return
        self.memo_mode = not self.memo_mode
        msg = "メモ: 数字を触ると、選んだマスに小さく書く・消す" if self.memo_mode else ""
        self.apply([], msg=msg, redraw_buttons=True)

    def board_index(self, x, y):
        """触った所に近いマス。盤の外なら -1。"""
        p = self.pitch
        if not (self.bx - self.gap // 2 <= x < self.bx + self.bw + self.gap // 2):
            return -1
        if not (BY - self.gap // 2 <= y < BY + self.bw + self.gap // 2):
            return -1
        c = min(self.n - 1, max(0, (x - self.bx + self.gap // 2) // p))
        r = min(self.n - 1, max(0, (y - BY + self.gap // 2) // p))
        return r * self.n + c

    def run(self):
        """操作を受け付ける。("goto", 番号) / ("list",) / ("quit",) を返す。"""
        self.bad, vmsg = logic.violations(self.n, self.board, self.h, self.v)
        self.msg = "クリア！ おめでとうございます" if self.done else (vmsg or "")
        self.draw_all(clean=True)
        while True:
            ev = event()
            if ev[0] == "B":
                return ("list",)
            if ev[0] == "A":
                if self.idx > 0:
                    return ("goto", self.idx - 1)
                continue
            if ev[0] == "C":
                if self.idx < self.total - 1:
                    return ("goto", self.idx + 1)
                continue
            x, y = ev[1], ev[2]
            i = self.board_index(x, y)
            if i >= 0:
                self.tap_cell(i)
                continue
            if hit(x, y, QUIT):
                flash(QUIT, "終了")
                self._save()
                return ("quit",)
            if hit(x, y, POWER):
                self._save()
                power_off(self.st)
            for j, rect in enumerate(self.keys):
                if hit(x, y, rect):
                    self.key(j)
                    break
            else:
                if hit(x, y, MEMO):
                    self.toggle_memo()
                elif hit(x, y, UNDO):
                    self.do_undo()
                elif hit(x, y, HINT):
                    self.do_hint()
                elif hit(x, y, RESET):
                    self.do_reset()
                elif hit(x, y, PREV) and self.idx > 0:
                    flash(PREV, "前", "l")
                    return ("goto", self.idx - 1)
                elif hit(x, y, NEXT) and self.idx < self.total - 1:
                    flash(NEXT, "次", "r")
                    return ("goto", self.idx + 1)
                elif hit(x, y, LIST):
                    flash(LIST, "一覧")
                    return ("list",)
                elif hit(x, y, CLEAN):
                    launcher.clean_screen(self.draw_all)


# ---------------------------------------------------------------- ステージ一覧

L_COLS = 6
L_ROWS = 8
L_PER = L_COLS * L_ROWS
L_TILE = 76
L_X = (W - L_TILE * L_COLS) // 2
TAB_Y = HEADER_H + 12
TAB_W = (BOARD_W - 3 * 8) // 4
L_Y = TAB_Y + BTN_H + 12
L_PREV = (MARGIN, ROW3_Y, _ROW3_W, BTN_H)
L_NEXT = (W - MARGIN - _ROW3_W, ROW3_Y, _ROW3_W, BTN_H)
# 「前へ」「次へ」の間に、ページ番号と「画面をきれいにする」ボタンを並べる
L_CLEAN = (L_NEXT[0] - 12 - gfx.CLEAN_W, ROW3_Y, gfx.CLEAN_W, BTN_H)


def _tabs(starts):
    return [(n, (MARGIN + k * (TAB_W + 8), TAB_Y, TAB_W, BTN_H)) for k, n in enumerate(sorted(starts))]


def _list_tile(st, n, current):
    lcd = M5.Lcd
    k = n % L_PER
    x = L_X + (k % L_COLS) * L_TILE
    y = L_Y + (k // L_COLS) * L_TILE
    cleared = is_cleared(st, n)
    playing = str(n) in st["boards"]
    bg = BLACK if cleared else (LIGHT if playing else WHITE)
    fg = WHITE if cleared else BLACK
    lcd.fillRoundRect(x + 4, y + 4, L_TILE - 8, L_TILE - 8, 10, bg)
    lcd.drawRoundRect(x + 4, y + 4, L_TILE - 8, L_TILE - 8, 10, BLACK)
    if n == current:
        lcd.drawRoundRect(x, y, L_TILE, L_TILE, 12, BLACK)
        lcd.drawRoundRect(x + 1, y + 1, L_TILE - 2, L_TILE - 2, 12, BLACK)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(str(n + 1), x + L_TILE // 2, y + (L_TILE - gfx.font_h(f)) // 2)


def stage_list(st, total, current):
    """ステージを選ばせる。選んだ番号か、遊ぶ画面へ戻るなら None（ダイヤルの押し込み）、終了なら "quit"。"""
    pages = (total + L_PER - 1) // L_PER
    page = current // L_PER
    starts = size_starts(total)
    tabs = _tabs(starts)
    lcd = M5.Lcd

    def draw_page():
        """今のページの一覧を全部描く。"""
        first = page * L_PER
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            header("ステージを選ぶ")
            for n, rect in tabs:
                end = min([s for s in starts.values() if s > starts[n]] + [total])
                here = starts[n] <= first < end or first <= starts[n] < first + L_PER
                button(rect, "%d×%d" % (n, n), inverted=here)
            for k in range(first, min(total, first + L_PER)):
                _list_tile(st, k, current)
            f = gfx.font()
            lcd.setFont(f)
            lcd.setTextColor(GRAY, WHITE)
            lcd.drawCenterString("黒: クリア済み　灰: 途中", W // 2, L_Y + L_TILE * L_ROWS + 8)
            if page > 0:
                button(L_PREV, "前へ", arrow="l")
            else:  # 1 ページ目は「前へ」の代わりに「遊び方」
                button(L_PREV, "遊び方")
            button(L_NEXT, "次へ", enabled=page < pages - 1, arrow="r")
            lcd.setTextColor(BLACK, WHITE)
            px = (L_PREV[0] + L_PREV[2] + L_CLEAN[0]) // 2
            lcd.drawCenterString("%d / %d" % (page + 1, pages), px, ROW3_Y + (BTN_H - gfx.font_h(f)) // 2)
            gfx.clean_button(*L_CLEAN)
            lcd.setTextColor(GRAY, WHITE)
            lcd.drawCenterString("クリアしたステージ %d / %d" % (count_cleared(st), total), W // 2, STATUS_Y)
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    while True:
        first = page * L_PER
        draw_page()
        while True:
            ev = event()
            move = 0
            if ev[0] == "B":
                return None
            if ev[0] == "A":
                move = -1
            elif ev[0] == "C":
                move = 1
            else:
                x, y = ev[1], ev[2]
                if hit(x, y, QUIT):
                    flash(QUIT, "終了")
                    return "quit"
                if hit(x, y, POWER):
                    power_off(st)
                if page == 0 and hit(x, y, L_PREV):
                    rules()
                    break  # 描き直す
                if hit(x, y, L_CLEAN):
                    launcher.clean_screen(draw_page)
                    continue
                if hit(x, y, L_PREV):
                    move = -1
                elif hit(x, y, L_NEXT):
                    move = 1
                elif hit(x, y, (L_X, L_Y, L_TILE * L_COLS, L_TILE * L_ROWS)):
                    k = first + ((y - L_Y) // L_TILE) * L_COLS + (x - L_X) // L_TILE
                    if k < total:
                        return k
                else:
                    for n, rect in tabs:
                        if hit(x, y, rect):
                            move = starts[n] // L_PER - page
                            if not move:
                                move = None  # 今のページのまま
                            break
            if move is None:
                continue
            if move and 0 <= page + move < pages:
                page += move
                break


# ---------------------------------------------------------------- 入口


def main():
    lcd = M5.Lcd
    if lcd.width() > lcd.height():  # 縦向きにする
        lcd.setRotation((lcd.getRotation() + 1) % 4)
    if launcher.device() != "paper":
        from launcher.console import Console

        con = Console(title="不等号パズル")
        con.print("このアプリは M5Paper 用です")
        con.wait_input()
        return
    total = stage_count()
    if not total:
        raise RuntimeError("stages.txt が読めません")
    st = load_state()
    idx = min(st["stage"], total - 1)
    # 前回の続き（途中の盤面）があれば遊ぶ画面から、無ければステージ一覧から始める
    screen = "game" if str(idx) in st["boards"] else "list"
    while True:
        if screen == "list":
            n = stage_list(st, total, idx)
            if n == "quit":
                break
            if n is not None:
                idx = n
            screen = "game"
            if st["stage"] != idx:
                st["stage"] = idx
                save_state(st)
        act = Game(st, idx, total).run()
        if act[0] == "quit":
            break
        if act[0] == "goto":
            idx = act[1]
        elif act[0] == "list":
            screen = "list"
        if st["stage"] != idx:
            st["stage"] = idx
            save_state(st)
    launcher.home()


main()
