# ひるよる: 6x6 のマスを 2 種類の駒で埋めるパズル（M5Paper、縦 540x960、タッチで操作）
#
#   ┌───────────────────────────┐
#   │ [終了]  ステージ 12   [⏻] │ ← ⏻: 電源ボタン（時計セイバーモードの間は時計の絵）
#   ├───────────────────────────┤
#   │  ┌──┬──┬──┬──┬──┬──┐     │
#   │  │☀ │  │  =  │🌙│  │     │ ← マスを触ると 空き → A → B → 空き と変わる
#   │  ├──┼──┼──┼──┼──┼──┤     │    灰色のマスは最初から決まっている（変えられない）
#   │  ...                       │
#   │  └──┴──┴──┴──┴──┴──┘     │
#   │  （決まりに反しているときの説明・ヒント）│
#   │ [元に戻す] [ヒント] [最初から]│
#   │ [◀ 前] [一覧] [✨] [次 ▶] │ ← ✨ は「画面をきれいにする」（残像を消して描き直す）
#   │ クリア 12 / 400            │
#   └───────────────────────────┘
#
# 駒の絵は差し替えられる。microSD の /config/hiruyoru_s.jpg・hiruyoru_m.jpg（PNG でもよい）があればそれを、
# 無ければアプリに入っている piece_a.jpg・piece_b.jpg を使う。大きさは自由（マスに合わせて縮める）。
# 進み具合は /config/hiruyoru.json に残す。
# 起動したときは、前回の続き（途中の盤面）があれば遊ぶ画面を、無ければステージ一覧を出す。
# 遊び方は、ステージ一覧の 1 ページ目の左下（「前へ」の場所）のボタンで出す。

import os
import struct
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
CELL = 84
BX = (W - CELL * logic.N) // 2  # 18
BY = 96
PIECE = 64  # 駒の絵の大きさ

MSG_Y = BY + CELL * logic.N + 14  # 614
BTN_H = 80
ROW1_Y = 700
ROW2_Y = 796
BTN_W = 162
BTN_X = (BX, (W - BTN_W) // 2, W - BX - BTN_W)
STATUS_Y = 900

# 上の帯: 左に「終了」、真ん中に題、右に電源ボタン（時計セイバーモードの間は時計の絵）
QUIT = (12, 10, 110, HEADER_H - 23)
POWER = (W - 12 - 110, 10, 110, HEADER_H - 23)

USER_DIR = "/sd/config"
STATE_PATH = "/sd/config/hiruyoru.json"
STAGES = "stages.txt"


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
            print("hiruyoru: mkdir", path, e)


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
        print("hiruyoru: save", e)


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


# ---------------------------------------------------------------- 駒の絵


def _img_size(data):
    """JPEG / PNG / BMP の (幅, 高さ)。分からなければ (0, 0)。"""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    if data[:2] == b"BM":
        w, h = struct.unpack("<ii", data[18:26])
        return w, abs(h)
    i = 2
    n = len(data)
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


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def load_pieces():
    """駒 A・B の絵（bytes と大きさ）。microSD の /config/hiruyoru_s.*・hiruyoru_m.* があればそちらを使う。

    microSD は画面と同じ SPI バスにあり、startWrite() 中に読むと止まるので、最初に読んでおく。
    """
    out = {}
    for p, name, user in ((1, "a", "hiruyoru_s"), (2, "b", "hiruyoru_m")):
        data = None
        base = USER_DIR + "/" + user
        for path in (base + ".jpg", base + ".jpeg", base + ".png", "piece_" + name + ".jpg"):
            data = _read(path)
            if data:
                print("hiruyoru: piece", name, path)
                break
        out[p] = (data, _img_size(data) if data else (0, 0))
    return out


def draw_piece(pieces, p, cx, cy, bg):
    lcd = M5.Lcd
    data, (w, h) = pieces[p]
    if data:
        try:
            if w and h:
                s = min(PIECE / w, PIECE / h)
                dw = int(w * s)
                dh = int(h * s)
                lcd.drawImage(data, cx - dw // 2, cy - dh // 2, dw, dh, 0, 0, s, s)
            else:
                lcd.drawImage(data, cx - PIECE // 2, cy - PIECE // 2, PIECE, PIECE, 0, 0, 0.0, 0.0)
            return
        except Exception as e:  # noqa: BLE001  描けなければ図形で代わりにする
            print("hiruyoru: draw piece", p, e)
    r = PIECE // 2 - 4
    if p == 1:
        lcd.fillCircle(cx, cy, r, BLACK)
    else:
        lcd.fillCircle(cx, cy, r, BLACK)
        lcd.fillCircle(cx, cy, r - 8, bg)


# ---------------------------------------------------------------- 描く部品


def button(rect, label, inverted=False, enabled=True, arrow=None):
    lcd = M5.Lcd
    x, y, w, h = rect
    fg, bg = (WHITE, BLACK) if inverted else (BLACK if enabled else LIGHT, WHITE)
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    f = gfx.font()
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
    "6×6 のマスを、2 種類の駒で全部埋めます。",
    "縦にも横にも、同じ駒を 3 つ以上続けて並べてはいけません。",
    "どの行・どの列にも、2 種類の駒を 3 つずつ入れます。",
    "「=」でつながったマスは同じ駒、「×」でつながったマスは反対の駒にします。",
    "",
    "マスを触ると 空き → 駒 A → 駒 B → 空き と変わります。灰色のマスは最初から決まっていて変えられません。",
    "決まりに反しているマスは、太い枠と右上の三角で示します。",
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

ROW1 = [(BTN_X[k], ROW1_Y, BTN_W, BTN_H) for k in range(3)]
UNDO, HINT, RESET = ROW1
# 下の段は「前」「一覧」「次」を細くして、「一覧」と「次」の間に「画面をきれいにする」ボタンを置く
NAV_W = (W - 2 * BX - gfx.CLEAN_W - 12 * 3) // 3  # 134
PREV = (BX, ROW2_Y, NAV_W, BTN_H)
LIST = (BX + NAV_W + 12, ROW2_Y, NAV_W, BTN_H)
NEXT = (W - BX - NAV_W, ROW2_Y, NAV_W, BTN_H)
CLEAN = (NEXT[0] - 12 - gfx.CLEAN_W, ROW2_Y, gfx.CLEAN_W, BTN_H)


def cell_rect(i):
    r, c = divmod(i, logic.N)
    return BX + c * CELL, BY + r * CELL, CELL, CELL


class Game:
    def __init__(self, st, idx, total, pieces):
        self.st = st
        self.idx = idx
        self.total = total
        self.pieces = pieces
        self.given, self.h, self.v, self.ans = read_stage(idx)
        saved = st["boards"].get(str(idx))
        if saved and len(saved) == logic.CELLS:
            self.board = [int(ch) for ch in saved]
        else:
            self.board = list(self.given)
        self.undo = []
        self.bad = set()
        self.marked = set()  # ヒントで枠をつけたマス
        self.msg = ""
        self.done = logic.solved(self.board, self.ans)

    # ---- 描く

    def _symbol(self, a, b, rel):
        lcd = M5.Lcd
        ax, ay, _, _ = cell_rect(a)
        if b == a + 1:
            cx, cy = ax + CELL, ay + CELL // 2
        else:
            cx, cy = ax + CELL // 2, ay + CELL
        lcd.fillCircle(cx, cy, 15, WHITE)
        lcd.drawCircle(cx, cy, 15, GRAY)
        if rel == logic.SAME:
            lcd.fillRect(cx - 8, cy - 6, 17, 4, BLACK)
            lcd.fillRect(cx - 8, cy + 3, 17, 4, BLACK)
        else:
            for d in (-1, 0, 1):
                lcd.drawLine(cx - 7 + d, cy - 7, cx + 7 + d, cy + 7, BLACK)
                lcd.drawLine(cx + 7 + d, cy - 7, cx - 7 + d, cy + 7, BLACK)

    def _symbols_around(self, i):
        n = logic.N
        r, c = divmod(i, n)
        if c > 0 and self.h[i - 1]:
            self._symbol(i - 1, i, self.h[i - 1])
        if c < n - 1 and self.h[i]:
            self._symbol(i, i + 1, self.h[i])
        if r > 0 and self.v[i - n]:
            self._symbol(i - n, i, self.v[i - n])
        if r < n - 1 and self.v[i]:
            self._symbol(i, i + n, self.v[i])

    def draw_cell(self, i):
        lcd = M5.Lcd
        x, y, _, _ = cell_rect(i)
        bg = LIGHT if self.given[i] else WHITE
        lcd.fillRect(x + 1, y + 1, CELL - 1, CELL - 1, bg)
        if self.board[i]:
            draw_piece(self.pieces, self.board[i], x + CELL // 2, y + CELL // 2, bg)
        if i in self.bad:
            # 決まりに反しているマス: 太い枠と、右上の黒い三角
            for k in range(4):
                lcd.drawRect(x + 3 + k, y + 3 + k, CELL - 5 - 2 * k, CELL - 5 - 2 * k, BLACK)
            lcd.fillTriangle(x + CELL - 26, y + 3, x + CELL - 3, y + 3, x + CELL - 3, y + 26, BLACK)
        elif i in self.marked:
            # ヒントのマス: 二重の枠
            lcd.drawRect(x + 4, y + 4, CELL - 7, CELL - 7, BLACK)
            lcd.drawRect(x + 5, y + 5, CELL - 9, CELL - 9, BLACK)
            lcd.drawRect(x + 9, y + 9, CELL - 17, CELL - 17, BLACK)
        self._symbols_around(i)

    def draw_msg(self):
        lcd = M5.Lcd
        lcd.fillRect(0, MSG_Y, W, ROW1_Y - MSG_Y - 4, WHITE)
        if not self.msg:
            return
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        y = MSG_Y + 6
        for line in gfx.wrap(self.msg, W - 2 * BX)[:2]:
            lcd.drawCenterString(line, W // 2, y)
            y += gfx.font_h(f) + 6

    def draw_buttons(self):
        button(UNDO, "元に戻す", enabled=bool(self.undo))
        button(HINT, "ヒント", enabled=not self.done)
        button(RESET, "最初から")
        button(PREV, "前", enabled=self.idx > 0, arrow="l")
        button(LIST, "一覧")
        button(NEXT, "次", inverted=self.done and self.idx < self.total - 1, enabled=self.idx < self.total - 1, arrow="r")
        gfx.clean_button(*CLEAN)

    def draw_status(self):
        lcd = M5.Lcd
        lcd.fillRect(0, STATUS_Y - 10, W, H - STATUS_Y + 10, WHITE)
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(GRAY, WHITE)
        lcd.drawCenterString("クリアしたステージ %d / %d" % (count_cleared(self.st), self.total), W // 2, STATUS_Y)

    def draw_header(self):
        title = "ステージ %d" % (self.idx + 1)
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
            n = logic.N
            for k in range(n + 1):
                # UIFlow2 には drawFastVLine / drawFastHLine が無いので、幅 1 の fillRect で引く
                lcd.fillRect(BX + k * CELL, BY, 1, CELL * n, GRAY)
                lcd.fillRect(BX, BY + k * CELL, CELL * n, 1, GRAY)
            for k in range(1, 3):  # 外枠は太く
                lcd.drawRect(BX - k, BY - k, CELL * n + 1 + 2 * k, CELL * n + 1 + 2 * k, BLACK)
            for i in range(logic.CELLS):
                self.draw_cell(i)
            self.draw_msg()
            self.draw_buttons()
            self.draw_status()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    # ---- 動かす

    def _save(self):
        key = str(self.idx)
        if self.done:
            self.st["boards"].pop(key, None)
        elif self.board == self.given:
            self.st["boards"].pop(key, None)
        else:
            self.st["boards"][key] = "".join(str(x) for x in self.board)
        self.st["stage"] = self.idx
        save_state(self.st)

    def apply(self, changes, record=True, msg=None, marked=None):
        """changes: [(マス, 新しい駒)]。盤面を変えて、変わったところだけ描き直す。"""
        lcd = M5.Lcd
        undo = []
        dirty = set()
        for i, p in changes:
            if self.board[i] != p:
                undo.append((i, self.board[i]))
                self.board[i] = p
                dirty.add(i)
        if record and undo:
            self.undo.append(undo)
            if len(self.undo) > 200:
                self.undo.pop(0)
        old_bad = self.bad
        self.bad, vmsg = logic.violations(self.board, self.h, self.v)
        dirty |= old_bad ^ self.bad
        new_marked = marked or set()
        dirty |= self.marked ^ new_marked
        self.marked = new_marked
        was_done = self.done
        self.done = logic.solved(self.board, self.ans)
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
            self.draw_buttons()
            if self.done and not was_done:
                set_cleared(self.st, self.idx)
                self.draw_header()
                self.draw_status()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）
        self._save()

    def tap_cell(self, i):
        if self.given[i] or self.done:
            return
        self.apply([(i, (self.board[i] + 1) % 3)])

    def do_undo(self):
        if not self.undo:
            return
        last = self.undo.pop()
        self.apply([(i, p) for i, p in reversed(last)], record=False)

    def do_hint(self):
        if self.done:
            return
        wrong = set(i for i in range(logic.CELLS) if self.board[i] and self.board[i] != self.ans[i])
        if wrong:
            self.apply([], msg="違うマスがあります（枠のマス）", marked=wrong)
            return
        r = logic.step(self.board, self.h, self.v)
        if not r:  # 解けるステージなので来ないはずだが、来たら答えから 1 マス出す
            i = self.board.index(0)
            self.apply([(i, self.ans[i])], msg="ここはこの駒です", marked={i})
            return
        cells, why, _ = r
        i = min(cells)
        self.apply([(i, cells[i])], msg=why, marked={i})

    def do_reset(self):
        changes = [(i, self.given[i]) for i in range(logic.CELLS) if self.board[i] != self.given[i]]
        if changes:
            self.apply(changes, msg="最初からにしました（元に戻すで戻せます）")

    def run(self):
        """操作を受け付ける。("goto", 番号) / ("list",) / ("quit",) を返す。"""
        self.bad, vmsg = logic.violations(self.board, self.h, self.v)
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
            if hit(x, y, (BX, BY, CELL * logic.N, CELL * logic.N)):
                c = (x - BX) // CELL
                r = (y - BY) // CELL
                self.tap_cell(r * logic.N + c)
            elif hit(x, y, POWER):
                self._save()
                power_off(self.st)
            elif hit(x, y, QUIT):
                flash(QUIT, "終了")
                self._save()
                return ("quit",)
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
L_TILE = 80
L_X = (W - L_TILE * L_COLS) // 2
L_Y = HEADER_H + 24
L_PREV = (BX, ROW2_Y, BTN_W, BTN_H)
L_NEXT = (W - BX - BTN_W, ROW2_Y, BTN_W, BTN_H)
# 「前へ」「次へ」の間に、ページ番号と「画面をきれいにする」ボタン（「次へ」の左隣）を並べる
L_CLEAN = (L_NEXT[0] - 12 - gfx.CLEAN_W, ROW2_Y, gfx.CLEAN_W, BTN_H)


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
    lcd = M5.Lcd

    def draw_list():
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            header("ステージを選ぶ")
            for n in range(page * L_PER, min(total, (page + 1) * L_PER)):
                _list_tile(st, n, current)
            f = gfx.font()
            lcd.setFont(f)
            lcd.setTextColor(GRAY, WHITE)
            lcd.drawCenterString("黒: クリア済み　灰: 途中", W // 2, L_Y + L_TILE * L_ROWS + 14)
            if page > 0:
                button(L_PREV, "前へ", arrow="l")
            else:  # 1 ページ目は「前へ」の代わりに「遊び方」
                button(L_PREV, "遊び方")
            button(L_NEXT, "次へ", enabled=page < pages - 1, arrow="r")
            lcd.setTextColor(BLACK, WHITE)
            px = (L_PREV[0] + L_PREV[2] + L_CLEAN[0]) // 2
            lcd.drawCenterString("%d/%d" % (page + 1, pages), px, ROW2_Y + (BTN_H - gfx.font_h(f)) // 2)
            gfx.clean_button(*L_CLEAN)
            lcd.setTextColor(GRAY, WHITE)
            lcd.drawCenterString("クリアしたステージ %d / %d" % (count_cleared(st), total), W // 2, STATUS_Y)
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    while True:
        draw_list()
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
                    launcher.clean_screen(draw_list)
                    continue
                if hit(x, y, L_PREV):
                    move = -1
                elif hit(x, y, L_NEXT):
                    move = 1
                elif hit(x, y, (L_X, L_Y, L_TILE * L_COLS, L_TILE * L_ROWS)):
                    n = page * L_PER + ((y - L_Y) // L_TILE) * L_COLS + (x - L_X) // L_TILE
                    if n < total:
                        return n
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

        con = Console(title="ひるよる")
        con.print("このアプリは M5Paper 用です")
        con.wait_input()
        return
    total = stage_count()
    if not total:
        raise RuntimeError("stages.txt が読めません")
    st = load_state()
    pieces = load_pieces()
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
        act = Game(st, idx, total, pieces).run()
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
