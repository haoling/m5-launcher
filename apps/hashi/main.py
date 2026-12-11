# 橋かけ: 数字の島どうしを橋でつなぐパズル（M5Paper、縦 540x960、タッチで操作）
#
#   ┌───────────────────────────┐
#   │ [終了] ステージ 12（7×7）[⏻]│ ← ⏻: 電源ボタン（時計セイバーモードの間は時計の絵）
#   ├───────────────────────────┤
#   │   (3)═════(4)───(1)        │ ← 島と島の間を触ると 0 → 1 → 2 → 0 本と変わる
#   │    │       ║               │    島を触って選び、相手の島を触っても同じ
#   │   (2)     (3)     (2)      │
#   │  ...                       │
#   │  （決まりに反しているときの説明・ヒント）│
#   │ [元に戻す] [ヒント] [最初から]│
#   │ [◀ 前] [一覧] [※] [次 ▶]   │ ← ※: 画面をきれいにする（キラキラの絵。残像を消す）
#   └───────────────────────────┘
#
# 進み具合は /config/hashi.json に残す。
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
AREA = (18, 84, 504, 624)  # 盤を置く範囲

MSG_Y = 714
BTN_H = 80
ROW1_Y = 776
ROW2_Y = 868
BTN_W = 162
BTN_X = (18, (W - BTN_W) // 2, W - 18 - BTN_W)

# 上の帯: 左に「終了」、真ん中に題、右に電源ボタン（時計セイバーモードの間は時計の絵）
QUIT = (12, 10, 110, HEADER_H - 23)
POWER = (W - 12 - 110, 10, 110, HEADER_H - 23)

STATE_PATH = "/sd/config/hashi.json"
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
            print("hashi: mkdir", path, e)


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
        print("hashi: save", e)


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


def read_line(idx, n=logic.LINE_LEN - 1):
    with open(STAGES) as f:
        f.seek(idx * logic.LINE_LEN)
        return f.read(n)


def read_stage(idx):
    return logic.parse(read_line(idx))


def stage_size(idx):
    s = read_line(idx, 4)
    return int(s[0:2]), int(s[2:4])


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
    "数字の書いてある島どうしを、縦か横にまっすぐな橋でつなぎます。",
    "島から出る橋の本数は、島の数字と同じにします。",
    "同じ 2 つの島の間にかけられる橋は 2 本までです。",
    "橋はほかの橋や島をまたげません（交差しません）。",
    "最後に、すべての島が橋でひとつながりになるようにします。",
    "",
    "島と島の間を触ると、橋が 0 → 1 → 2 → 0 本と変わります。島を触って選び、相手の島を触っても同じです。",
    "ヒント: 次にかける橋を、理由と一緒に教えます。",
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


def num_font(cell):
    fonts = M5.Lcd.FONTS
    name = "DejaVu40" if cell >= 70 else "DejaVu24"
    return getattr(fonts, name, None) or gfx.font()


# ---------------------------------------------------------------- 遊ぶ画面

ROW1 = [(BTN_X[k], ROW1_Y, BTN_W, BTN_H) for k in range(3)]
UNDO, HINT, RESET = ROW1
# 「前」「一覧」「次」の間に「画面をきれいにする」ボタンを置く（3 つは少し細くする）
_NAV_W = (W - 18 * 2 - gfx.CLEAN_W - 3 * 8) // 3  # 138
PREV = (18, ROW2_Y, _NAV_W, BTN_H)
LIST = (18 + _NAV_W + 8, ROW2_Y, _NAV_W, BTN_H)
NEXT = (W - 18 - _NAV_W, ROW2_Y, _NAV_W, BTN_H)
CLEAN = (LIST[0] + _NAV_W + 8, ROW2_Y, gfx.CLEAN_W, BTN_H)


class Game:
    def __init__(self, st, idx, total):
        self.st = st
        self.idx = idx
        self.total = total
        self.p = p = read_stage(idx)
        ax, ay, aw, ah = AREA
        self.cell = cell = min(aw // p.w, ah // p.h)
        self.bx = (W - cell * p.w) // 2
        self.by = ay + (ah - cell * p.h) // 2
        self.r = int(cell * 0.38)  # 島の半径
        self.gap = max(5, cell // 9)  # 2 本の橋の間（中心からのずれ）
        self.font = num_font(cell)
        n = len(p.edges)
        saved = st["boards"].get(str(idx))
        if saved and len(saved) == n:
            self.br = [int(ch) for ch in saved]
        else:
            self.br = [0] * n
        self.undo = []
        self.sel = None  # 選んでいる島
        self.marked = set()  # ヒントで枠をつけた島
        self.msg = ""
        self.look = self._looks()
        self.done = logic.solved(p, self.br)

    # ---- 位置

    def center(self, k):
        r, c = divmod(self.p.isl[k], self.p.w)
        return self.bx + c * self.cell + self.cell // 2, self.by + r * self.cell + self.cell // 2

    def _looks(self):
        """島ごとの見た目: 0 = ふつう、1 = 数字どおり、2 = 多すぎる。"""
        d = logic.degrees(self.p, self.br)
        out = []
        for k in range(len(self.p.isl)):
            out.append(2 if d[k] > self.p.num[k] else (1 if d[k] == self.p.num[k] else 0))
        return out

    # ---- 描く

    def _hline(self, x0, x1, y):
        if x1 < x0:
            x0, x1 = x1, x0
        M5.Lcd.fillRect(x0, y - 1, x1 - x0 + 1, 3, BLACK)

    def _vline(self, x, y0, y1):
        if y1 < y0:
            y0, y1 = y1, y0
        M5.Lcd.fillRect(x - 1, y0, 3, y1 - y0 + 1, BLACK)

    def _bridge_lines(self, e, t0, t1):
        """辺 e の橋を、島 a の中心から t0〜t1 ドット（島 b 側から数えると負）の範囲で描く。"""
        n = self.br[e]
        if not n:
            return
        a, b, horiz, _ = self.p.edges[e]
        ax, ay = self.center(a)
        bx, by = self.center(b)
        offs = (0,) if n == 1 else (-self.gap, self.gap)
        for o in offs:
            if horiz:
                x0 = ax + t0 if t0 >= 0 else bx + t0
                x1 = ax + t1 if t1 >= 0 else bx + t1
                self._hline(x0, x1, ay + o)
            else:
                y0 = ay + t0 if t0 >= 0 else by + t0
                y1 = ay + t1 if t1 >= 0 else by + t1
                self._vline(ax + o, y0, y1)

    def draw_bridge(self, e):
        r = self.r
        self._bridge_lines(e, r, -r)

    def _dot(self, j):
        r, c = divmod(j, self.p.w)
        x = self.bx + c * self.cell + self.cell // 2
        y = self.by + r * self.cell + self.cell // 2
        M5.Lcd.fillRect(x - 1, y - 1, 3, 3, GRAY)

    def clear_edge(self, e):
        """辺 e の島と島の間を白く消して、点を描き直す。"""
        lcd = M5.Lcd
        a, b, horiz, cells = self.p.edges[e]
        ax, ay = self.center(a)
        bx, by = self.center(b)
        r = self.r
        h = self.cell // 2 - 1
        if horiz:
            lcd.fillRect(ax + r + 1, ay - h, bx - ax - 2 * r - 1, 2 * h + 1, WHITE)
        else:
            lcd.fillRect(ax - h, ay + r + 1, 2 * h + 1, by - ay - 2 * r - 1, WHITE)
        for j in cells:
            self._dot(j)

    def draw_island(self, k):
        lcd = M5.Lcd
        cx, cy = self.center(k)
        r = self.r
        lcd.fillCircle(cx, cy, r + 8, WHITE)
        # 消した輪の中の、橋の付け根を描き直す
        for e in self.p.inc[k]:
            if self.br[e]:
                if self.p.ends[e][0] == k:
                    self._bridge_lines(e, r - 2, r + 9)
                else:
                    self._bridge_lines(e, -r - 9, -r + 2)
        look = self.look[k]
        if k == self.sel:
            fg, bg = WHITE, BLACK
        elif look == 1:
            fg, bg = BLACK, LIGHT
        else:
            fg, bg = BLACK, WHITE
        lcd.fillCircle(cx, cy, r, bg)
        lcd.drawCircle(cx, cy, r, BLACK)
        lcd.drawCircle(cx, cy, r - 1, BLACK)
        if look == 2:
            # 多すぎる島: 太い輪
            for t in range(2, 6):
                lcd.drawCircle(cx, cy, r - t, BLACK if k != self.sel else WHITE)
        if k in self.marked:
            # ヒントの島: 外側に二重の輪
            for t in (3, 4, 6, 7):
                lcd.drawCircle(cx, cy, r + t, BLACK)
        lcd.setFont(self.font)
        lcd.setTextColor(fg, bg)
        lcd.drawCenterString(str(self.p.num[k]), cx + 1, cy - lcd.fontHeight(self.font) // 2)

    def draw_msg(self):
        lcd = M5.Lcd
        lcd.fillRect(0, MSG_Y - 4, W, ROW1_Y - MSG_Y, WHITE)
        if not self.msg:
            return
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        y = MSG_Y
        for line in gfx.wrap(self.msg, W - 36)[:2]:
            lcd.drawCenterString(line, W // 2, y)
            y += gfx.font_h(f) + 4

    def draw_buttons(self):
        button(UNDO, "元に戻す", enabled=bool(self.undo))
        button(HINT, "ヒント", enabled=not self.done)
        button(RESET, "最初から")
        button(PREV, "前", enabled=self.idx > 0, arrow="l")
        button(LIST, "一覧")
        button(NEXT, "次", inverted=self.done and self.idx < self.total - 1, enabled=self.idx < self.total - 1, arrow="r")
        gfx.clean_button(*CLEAN)

    def draw_header(self):
        title = "ステージ %d（%d×%d）" % (self.idx + 1, self.p.w, self.p.h)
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
            p = self.p
            for j in range(p.w * p.h):
                if not p.grid[j]:
                    self._dot(j)
            for e in range(len(p.edges)):
                self.draw_bridge(e)
            for k in range(len(p.isl)):
                self.draw_island(k)
            self.draw_msg()
            self.draw_buttons()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    # ---- 動かす

    def _save(self):
        key = str(self.idx)
        if self.done or not any(self.br):
            self.st["boards"].pop(key, None)
        else:
            self.st["boards"][key] = "".join(str(x) for x in self.br)
        self.st["stage"] = self.idx
        save_state(self.st)

    def apply(self, changes, record=True, msg=None, marked=None, sel=None):
        """changes: [(辺, 新しい本数)]。橋を変えて、変わったところだけ描き直す。"""
        lcd = M5.Lcd
        undo = []
        edges = []
        for e, v in changes:
            if self.br[e] != v:
                undo.append((e, self.br[e]))
                self.br[e] = v
                edges.append(e)
        if record and undo:
            self.undo.append(undo)
            if len(self.undo) > 200:
                self.undo.pop(0)
        islands = set()
        for e in edges:
            a, b = self.p.ends[e]
            islands.add(a)
            islands.add(b)
        old = self.look
        self.look = self._looks()
        for k in range(len(old)):
            if old[k] != self.look[k]:
                islands.add(k)
        new_marked = marked or set()
        islands |= self.marked ^ new_marked
        self.marked = new_marked
        if self.sel != sel:
            for k in (self.sel, sel):
                if k is not None:
                    islands.add(k)
            self.sel = sel
        was_done = self.done
        state, smsg = logic.status(self.p, self.br)
        self.done = state == "ok"
        if self.done:
            self.msg = "クリア！ おめでとうございます"
            islands |= self.marked
            self.marked = set()
        else:
            self.msg = msg or smsg or ""

        gfx.epd_mode("fast")
        lcd.startWrite()
        try:
            for e in edges:
                self.clear_edge(e)
                self.draw_bridge(e)
            for k in islands:
                self.draw_island(k)
            self.draw_msg()
            self.draw_buttons()
            if self.done and not was_done:
                set_cleared(self.st, self.idx)
                self.draw_header()
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）
        if edges or (self.done and not was_done):
            self._save()

    def cycle(self, e):
        cur = self.br[e]
        if cur == 0 and self.p.blocked(self.br, e):
            self.apply([], msg="ほかの橋と交差するので、かけられません")
            return
        self.apply([(e, (cur + 1) % 3)])

    def _edge_between(self, a, b):
        for e in self.p.inc[a]:
            if self.p.other(e, a) == b:
                return e
        return None

    def tap_board(self, x, y):
        if self.done:
            return
        p = self.p
        c = (x - self.bx) // self.cell
        r = (y - self.by) // self.cell
        if not (0 <= c < p.w and 0 <= r < p.h):
            return
        j = r * p.w + c
        k = p.at.get(j)
        if k is not None:
            if self.sel is None:
                self.apply([], sel=k)
            elif self.sel == k:
                self.apply([], sel=None)
            else:
                e = self._edge_between(self.sel, k)
                if e is None:
                    self.apply([], sel=k)
                elif self.br[e] == 0 and p.blocked(self.br, e):
                    self.apply([], msg="ほかの橋と交差するので、かけられません", sel=None)
                else:
                    self.apply([(e, (self.br[e] + 1) % 3)], sel=None)
            return
        # 島と島の間を触った
        cands = [e for e in range(len(p.edges)) if j in p.edges[e][3]]
        if not cands:
            if self.sel is not None:
                self.apply([], sel=None)
            return
        if len(cands) > 1:
            with_bridge = [e for e in cands if self.br[e]]
            if with_bridge:
                cands = with_bridge
            elif self.sel is not None:
                mine = [e for e in cands if self.sel in p.ends[e]]
                if mine:
                    cands = mine
        if len(cands) > 1:
            self.apply([], msg="縦と横の両方にかけられるマスです。島を触ってから相手の島を触ってください")
            return
        e = cands[0]
        if self.br[e] == 0 and p.blocked(self.br, e):
            self.apply([], msg="ほかの橋と交差するので、かけられません", sel=None)
            return
        self.apply([(e, (self.br[e] + 1) % 3)], sel=None)

    def do_undo(self):
        if not self.undo:
            return
        last = self.undo.pop()
        self.apply([(e, v) for e, v in reversed(last)], record=False)

    def do_hint(self):
        if self.done:
            return
        p = self.p
        wrong = set()
        for e in range(len(p.edges)):
            if self.br[e] > p.ans[e]:
                wrong.update(p.ends[e])
        if wrong:
            self.apply([], msg="違う橋があります（枠の島の間）", marked=wrong)
            return
        r = logic.step(p, self.br)
        if not r:  # 解けるステージなので来ないはずだが、来たら答えから 1 本出す
            for e in range(len(p.edges)):
                if self.br[e] < p.ans[e]:
                    self.apply([(e, self.br[e] + 1)], msg="ここに橋がかかります", marked=set(p.ends[e]))
                    return
            return
        e, v, k, why, _ = r
        self.apply([(e, v)], msg=why, marked={k})

    def do_reset(self):
        changes = [(e, 0) for e in range(len(self.br)) if self.br[e]]
        if changes:
            self.apply(changes, msg="最初からにしました（元に戻すで戻せます）")

    def run(self):
        """操作を受け付ける。("goto", 番号) / ("list",) / ("quit",) を返す。"""
        state, smsg = logic.status(self.p, self.br)
        self.msg = "クリア！ おめでとうございます" if self.done else (smsg or "")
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
            if hit(x, y, AREA):
                self.tap_board(x, y)
            elif hit(x, y, POWER):
                self._save()
                power_off(self.st)
            elif hit(x, y, QUIT):
                flash(QUIT, "終了")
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
L_PREV = (18, ROW2_Y, BTN_W, BTN_H)
L_NEXT = (W - 18 - BTN_W, ROW2_Y, BTN_W, BTN_H)
# 「前へ」「次へ」の間に、ページ番号と「画面をきれいにする」ボタンを並べる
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

    def draw_page(first, last, size):
        """今のページの一覧を全部描く（microSD は読まない。size は先に読んでおく）。"""
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            header("ステージを選ぶ")
            for n in range(first, last + 1):
                _list_tile(st, n, current)
            f = gfx.font()
            lcd.setFont(f)
            lcd.setTextColor(GRAY, WHITE)
            ty = L_Y + L_TILE * L_ROWS + 14
            lcd.drawCenterString("このページの盤: %s" % size, W // 2, ty)
            lcd.drawCenterString("黒: クリア済み　灰: 途中", W // 2, ty + gfx.font_h(f) + 8)
            lcd.drawCenterString("クリアしたステージ %d / %d" % (count_cleared(st), total), W // 2, ty + 2 * (gfx.font_h(f) + 8))
            if page > 0:
                button(L_PREV, "前へ", arrow="l")
            else:  # 1 ページ目は「前へ」の代わりに「遊び方」
                button(L_PREV, "遊び方")
            button(L_NEXT, "次へ", enabled=page < pages - 1, arrow="r")
            lcd.setTextColor(BLACK, WHITE)
            px = (L_PREV[0] + L_PREV[2] + L_CLEAN[0]) // 2
            lcd.drawCenterString("%d / %d" % (page + 1, pages), px, ROW2_Y + (BTN_H - gfx.font_h(f)) // 2)
            gfx.clean_button(*L_CLEAN)
        finally:
            lcd.endWrite()  # 途中で例外になっても画面を手放す（エラーを出せるように）

    while True:
        first = page * L_PER
        last = min(total, first + L_PER) - 1
        s0 = stage_size(first)
        s1 = stage_size(last)
        size = "%d×%d" % s0 if s0 == s1 else "%d×%d〜%d×%d" % (s0 + s1)
        draw_page(first, last, size)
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
                    launcher.clean_screen(lambda: draw_page(first, last, size))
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

        con = Console(title="橋かけ")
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
