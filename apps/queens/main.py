# クイーン置き: 各行・各列・各色エリアにクイーンを 1 つずつ置くパズル（M5Paper 用）
#
# ルール:
#   - それぞれの行・列・色エリアに、クイーンをちょうど 1 つずつ置く
#   - クイーン同士は、斜めも含めて隣り合えない
#
# 操作（画面を触る）:
#   マスを 1 回触ると✕、もう 1 回でクイーン、もう 1 回で空に戻る。
#   なぞると、なぞった空きマスにまとめて✕を付ける。
#   ダイヤルを押し込むと 1 手戻す。
#
# ステージは levels.bin（tools/make_queens_levels.py で作る。答えが 1 つで、推理だけで解けるもの）。
# クイーンの絵は /sd/config/queens.jpg（か .png）があればそれを、無ければ queen.jpg を使う。
# 記録と途中の盤面は /sd/config/queens.json に残す。

import time

import M5
import launcher
from launcher import gfx

import data
import draw
from game import Game, region_colors

SAVE_IDLE_MS = 3000  # 最後に触ってからこれだけ経ったら途中の盤面を残す
CELL_MODE = "text"  # マスを描き直すときの電子ペーパーの更新モード（16 階調・点滅しない）
# なぞって✕を付けている間の更新モード。マスに黒と白の二重の枠だけを描き、指を離したときに、
# なぞったマスを CELL_MODE で✕に描き直す。
# 白黒だけの "fastest" は速いが、実機では灰色のマスに描いたものが出なかったので、4 階調の "fast" にする。
# /sd/config/queens.json の "drag_mode" で変えられる（試すため）
DRAG_MODE = "fast"

RULES = (
    "それぞれの行・列・色エリアに、クイーンをちょうど 1 つずつ置きます。",
    "クイーン同士は、斜めも含めて隣り合うことはできません。",
    "",
    "マスを 1 回触ると×（置けない印）、もう 1 回でクイーン、もう 1 回で空に戻ります。",
    "なぞると、なぞった空きマスにまとめて×を付けます。",
    "ダイヤルを押し込むと 1 手戻します。",
    "",
    "おたすけ: 入にすると、置いたクイーンのせいでもう置けないマスに点を出します。",
    "ヒント: 間違ったクイーンや×、次に置けるマスを枠で示します。",
    "",
    "クイーンの絵は microSD の /config/queens.jpg に置くと入れ替わります（正方形くらいの、ベースライン JPEG）。",
)


class Quit(Exception):
    pass


class Input:
    """タッチとダイヤルを、("down" / "move" / "up", x, y) と "A" / "B" / "C" にする。"""

    def __init__(self):
        self.touching = True  # 起動したとき（前の画面）のタッチは数えない
        self.last = (0, 0)

    def poll(self):
        M5.update()
        if M5.BtnA.wasPressed():
            return ("A",)
        if M5.BtnB.wasPressed():
            return ("B",)
        if M5.BtnC.wasPressed():
            return ("C",)
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            return None
        if n > 0:
            x, y = M5.Touch.getX(), M5.Touch.getY()
            if not self.touching:
                self.touching = True
                self.last = (x, y)
                return ("down", x, y)
            if (x, y) != self.last:
                self.last = (x, y)
                return ("move", x, y)
        elif self.touching:
            self.touching = False
            return ("up",) + self.last
        return None

    def wait_release(self):
        while True:
            ev = self.poll()
            if ev is None and not self.touching:
                return
            time.sleep_ms(10)


def fmt_time(sec):
    sec = int(sec)
    if sec >= 3600:
        return "%d:%02d:%02d" % (sec // 3600, sec // 60 % 60, sec % 60)
    return "%d:%02d" % (sec // 60, sec % 60)


def diff_label(d):
    return "やさしい" if d < 85 else ("ふつう" if d < 170 else "むずかしい")


class App:
    def __init__(self):
        draw.init()
        self.inp = Input()
        # microSD を読むものは、描き始める前に済ませておく（画面と同じ SPI バス）
        self.levels = data.Levels(launcher.app_dir() + "/levels.bin")
        self.store = data.Store()
        self.queen = data.load_queen(launcher.app_dir())
        self.store.last = min(max(0, self.store.last), len(self.levels) - 1)

    # ------------------------------------------------------------ 全体

    def run(self):
        i = self.store.last
        screen = "game" if str(i) in self.store.play else "list"
        while True:
            if screen == "list":
                i = self.choose()
            screen, i = self.play(i)

    def leave(self):
        self.store.save()
        raise Quit()

    # ------------------------------------------------------------ ルール

    def rules(self):
        lcd = M5.Lcd
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(draw.BG)
            draw.header("戻る", "遊び方", None)
            draw.font()
            th = gfx.font_h(draw.font())
            y = draw.HDR + 28
            for para in RULES:
                if not para:
                    y += th // 2
                    continue
                for line in gfx.wrap(para, draw.W - 56):
                    draw.text(line, 28, y, draw.FG, "l")
                    y += th + 10
            draw.text("触ると戻ります", draw.W // 2, draw.H - 60, 0x606060)
        finally:
            lcd.endWrite()
        self.inp.wait_release()
        while True:
            ev = self.inp.poll()
            if ev and ev[0] in ("up", "A", "B", "C"):
                return
            time.sleep_ms(20)

    # ------------------------------------------------------------ 一覧

    def choose(self):
        """ステージを選ぶ。選んだ番号を返す。"""
        lv = self.levels
        tab = lv.group_of(self.store.last)
        page = (self.store.last - lv.groups[tab][1]) // draw.PER_PAGE
        self.draw_list(tab, page)
        down = None
        while True:
            ev = self.inp.poll()
            if ev is None:
                time.sleep_ms(20)
                continue
            if ev[0] == "down":
                down = ev[1:]
                continue
            if ev[0] in ("A", "C"):  # ダイヤルの上下でページを送る
                pages = self.pages(tab)
                np = page + (-1 if ev[0] == "A" else 1)
                if 0 <= np < pages:
                    page = np
                    self.draw_list(tab, page)
                continue
            if ev[0] != "up" or down is None:
                continue
            x, y = down
            down = None
            if draw.hit(x, y, 8, 8, 116, draw.HDR - 16):
                self.leave()
            if draw.hit(x, y, draw.W - 124, 8, 116, draw.HDR - 16):
                self.rules()
                self.draw_list(tab, page)
                continue
            if draw.TAB_Y <= y < draw.TAB_Y + draw.TAB_H:
                t = x * len(lv.groups) // draw.W
                if t != tab:
                    tab, page = t, 0
                    self.draw_list(tab, page)
                continue
            if draw.hit(x, y, self.list_clean_x(), draw.PAGER_Y, gfx.CLEAN_W, draw.TOOL_H):
                launcher.clean_screen(lambda: self.draw_list(tab, page))
                continue
            pages = self.pages(tab)
            if draw.hit(x, y, 16, draw.PAGER_Y, 170, draw.TOOL_H) and page > 0:
                page -= 1
                self.draw_list(tab, page)
                continue
            if draw.hit(x, y, draw.W - 186, draw.PAGER_Y, 170, draw.TOOL_H) and page < pages - 1:
                page += 1
                self.draw_list(tab, page)
                continue
            i = self.stage_at(tab, page, x, y)
            if i is not None:
                return i

    def list_clean_x(self):
        """一覧の「画面をきれいにする」ボタンの左端（「次」ボタンの左隣）。"""
        return draw.W - 186 - 12 - gfx.CLEAN_W

    def pages(self, tab):
        cnt = self.levels.groups[tab][2]
        return (cnt + draw.PER_PAGE - 1) // draw.PER_PAGE

    def stage_rect(self, k):
        r, c = divmod(k, draw.COLS)
        gap_x = (draw.W - draw.STAGE_W * draw.COLS) // (draw.COLS + 1)
        x = gap_x + c * (draw.STAGE_W + gap_x)
        y = draw.GRID_Y + r * (draw.STAGE_H + 6)
        return x, y, draw.STAGE_W, draw.STAGE_H

    def stage_at(self, tab, page, x, y):
        n, first, cnt = self.levels.groups[tab]
        for k in range(draw.PER_PAGE):
            j = page * draw.PER_PAGE + k
            if j >= cnt:
                break
            if draw.hit(x, y, *self.stage_rect(k)):
                return first + j
        return None

    def draw_list(self, tab, page):
        lcd = M5.Lcd
        lv = self.levels
        st = self.store
        done = len(st.best)
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(draw.BG)
            draw.header("終了", "クイーン置き %d/%d" % (done, len(lv)), "遊び方")
            # 大きさのタブ
            tw = draw.W // len(lv.groups)
            for t, (n, first, cnt) in enumerate(lv.groups):
                c = sum(1 for j in range(first, first + cnt) if st.cleared(j))
                draw.button(t * tw + 4, draw.TAB_Y, tw - 8, draw.TAB_H - 4, "%d×%d\n%d/%d" % (n, n, c, cnt), t == tab)
            # ステージのボタン
            n, first, cnt = lv.groups[tab]
            for k in range(draw.PER_PAGE):
                j = page * draw.PER_PAGE + k
                if j >= cnt:
                    break
                i = first + j
                x, y, w, h = self.stage_rect(k)
                cleared = st.cleared(i)
                lcd.fillRoundRect(x, y, w, h, 10, draw.FG)
                if not cleared:
                    lcd.fillRoundRect(x + 3, y + 3, w - 6, h - 6, 8, draw.BG)
                    if str(i) in st.play:  # 途中: 内側にもう 1 本の枠
                        lcd.drawRoundRect(x + 8, y + 8, w - 16, h - 16, 6, draw.FG)
                        lcd.drawRoundRect(x + 9, y + 9, w - 18, h - 18, 5, draw.FG)
                fg = draw.BG if cleared else draw.FG
                th = gfx.font_h(draw.font())
                if cleared:
                    draw.text(str(j + 1), x + w // 2, y + h // 2 - th, fg)
                    draw.text(fmt_time(st.best[str(i)]), x + w // 2, y + h // 2 + 2, fg)
                else:
                    draw.text(str(j + 1), x + w // 2, y + (h - th) // 2, fg)
            # ページ送り
            pages = self.pages(tab)
            if page > 0:
                draw.arrow_button(16, draw.PAGER_Y, 170, draw.TOOL_H, True, "前")
            if page < pages - 1:
                draw.arrow_button(draw.W - 186, draw.PAGER_Y, 170, draw.TOOL_H, False, "次")
            # 「前」「次」の間に、ページ番号と「画面をきれいにする」ボタンを並べる
            th = gfx.font_h(draw.font())
            cx = self.list_clean_x()
            draw.text("%d/%d" % (page + 1, pages), (186 + cx) // 2, draw.PAGER_Y + (draw.TOOL_H - th) // 2)
            gfx.clean_button(cx, draw.PAGER_Y, gfx.CLEAN_W, draw.TOOL_H)
        finally:
            lcd.endWrite()

    # ------------------------------------------------------------ 遊ぶ

    def play(self, i):
        """ステージ i を遊ぶ。("list", i) か ("game", 次の番号) を返す。"""
        st = self.store
        lv = self.levels
        n, diff, sol, reg = lv.get(i)
        saved = st.play.get(str(i)) or {}
        cells = Game.decode(saved.get("c"), n)
        g = Game(n, reg, sol, cells)
        base_sec = int(saved.get("t", 0)) if cells else 0
        st.last = i
        board = draw.Board(g, region_colors(n, reg, len(draw.FILLS)), self.queen)
        gi = lv.group_of(i)
        num = i - lv.groups[gi][1] + 1
        title = "%d×%d No.%d %s" % (n, n, num, diff_label(diff))
        ctx = {"hint": None, "msg": "", "start": time.ticks_ms(), "base": base_sec}

        def elapsed():
            return ctx["base"] + time.ticks_diff(time.ticks_ms(), ctx["start"]) // 1000

        def looks():
            return draw.look(g, st.assist, ctx["hint"])

        def draw_status():
            lcd = M5.Lcd
            th = gfx.font_h(draw.font())
            lcd.fillRect(0, draw.STATUS_Y - 6, draw.W, th + 12, draw.BG)
            qn = len(g.queens())
            s = "クイーン %d / %d" % (qn, n)
            best = st.best.get(str(i))
            if best is not None:
                s += "　ベスト " + fmt_time(best)
            draw.text(s, draw.W // 2, draw.STATUS_Y)
            my = draw.NAV_Y + draw.NAV_H + 26
            lcd.fillRect(0, my - 6, draw.W, th + 12, draw.BG)
            if ctx["msg"]:
                draw.text(ctx["msg"], draw.W // 2, my)

        def draw_tools():
            bw = (draw.W - 16 * 2 - 12 * 3) // 4
            labels = ("元に戻す", "最初から", "おたすけ\n" + ("入" if st.assist else "切"), "ヒント")
            for k, label in enumerate(labels):
                draw.button(16 + k * (bw + 12), draw.TOOL_Y, bw, draw.TOOL_H, label, k == 2 and st.assist)

        def tool_at(x, y):
            bw = (draw.W - 16 * 2 - 12 * 3) // 4
            for k in range(4):
                if draw.hit(x, y, 16 + k * (bw + 12), draw.TOOL_Y, bw, draw.TOOL_H):
                    return k
            return None

        # 「前の面」と「次の面」の間に「画面をきれいにする」ボタンを置く
        nav_w = (draw.W - 16 * 2 - 16 * 2 - gfx.CLEAN_W) // 2
        clean_x = 16 + nav_w + 16
        next_x = clean_x + gfx.CLEAN_W + 16

        def draw_all():
            lcd = M5.Lcd
            gfx.epd_mode("quality")
            lcd.startWrite()
            try:
                lcd.fillScreen(draw.BG)
                draw.header("一覧", title, "遊び方")
                board.draw_all(looks())
                draw_status()
                if i > 0:
                    draw.arrow_button(16, draw.NAV_Y, nav_w, draw.NAV_H, True, "前の面")
                if i < len(lv) - 1:
                    draw.arrow_button(next_x, draw.NAV_Y, nav_w, draw.NAV_H, False, "次の面")
                gfx.clean_button(clean_x, draw.NAV_Y, gfx.CLEAN_W, draw.NAV_H)
                draw_tools()
            finally:
                lcd.endWrite()

        def refresh(tools=False):
            lcd = M5.Lcd
            gfx.epd_mode(CELL_MODE)
            lcd.startWrite()
            try:
                board.update(looks())
                draw_status()
                if tools:
                    draw_tools()
            finally:
                lcd.endWrite()

        def keep():
            """途中の盤面を残す（何も置いていなければ消す）。"""
            any_mark = any(g.cells)
            st.set_play(i, g.encode() if any_mark else None, elapsed())
            st.save()

        def cleared():
            sec = elapsed()
            new_best = st.record(i, sec)
            st.set_play(i, None, 0)
            st.save()
            refresh()
            lines = ["クリア！", "タイム " + fmt_time(sec)]
            lines.append("ベスト更新！" if new_best else "ベスト " + fmt_time(st.best[str(i)]))
            has_next = i < len(lv) - 1
            buttons = ["一覧へ", "次の面"] if has_next else ["一覧へ"]
            gfx.epd_mode("quality")
            M5.Lcd.startWrite()
            try:
                rects = draw.modal_box(lines, buttons)
            finally:
                M5.Lcd.endWrite()
            self.inp.wait_release()
            down = None
            while True:
                ev = self.inp.poll()
                if ev is None:
                    time.sleep_ms(20)
                    continue
                if ev[0] == "down":
                    down = ev[1:]
                elif ev[0] == "up" and down:
                    for k, r in enumerate(rects):
                        if draw.hit(down[0], down[1], *r):
                            return ("game", i + 1) if k == 1 else ("list", i)
                    down = None
                elif ev[0] == "B" and has_next:
                    return "game", i + 1

        draw_all()
        dirty = False
        last_touch = time.ticks_ms()
        cell0 = None  # 触り始めたマス
        btn = None  # 触り始めた盤の外の位置
        drag = None  # なぞって✕を付けている間の、元に戻す用の記録
        visited = None
        last_pt = None  # なぞっている指の、前に見た位置

        while True:
            ev = self.inp.poll()
            if ev is None:
                if dirty and not self.inp.touching and time.ticks_diff(time.ticks_ms(), last_touch) > SAVE_IDLE_MS:
                    keep()
                    dirty = False
                time.sleep_ms(15)
                continue
            last_touch = time.ticks_ms()
            kind = ev[0]
            changed = False

            if kind == "down":
                x, y = ev[1], ev[2]
                cell0 = board.cell_at(x, y)
                btn = None if cell0 is not None else (x, y)
                drag = None
                visited = {cell0}
                last_pt = (x, y)
                continue

            if kind == "move":
                if cell0 is None:
                    continue
                # 前の位置から今の位置までに通ったマスを全部拾う（書き換えを待つ間に指が進んでも飛ばさない）
                pt = (ev[1], ev[2])
                new = [c for c in board.cells_on(last_pt, pt) if c not in visited]
                last_pt = pt
                if not new:
                    continue
                marked = []
                if drag is None:
                    drag = []
                    if g.mark(cell0, drag):
                        marked.append(cell0)
                for c in new:
                    visited.add(c)
                    if g.mark(c, drag):
                        marked.append(c)
                if marked:
                    # 盤面の判定や状態の行と✕は離したときにまとめて描き、ここでは二重の枠だけを速く描く
                    gfx.epd_mode(st.drag_mode or DRAG_MODE)
                    M5.Lcd.startWrite()
                    try:
                        for c in marked:
                            board.drag_mark(c)
                    finally:
                        M5.Lcd.endWrite()
                continue

            if kind == "up":
                if cell0 is not None:
                    if drag is not None:
                        g.commit(drag)
                        changed = bool(drag)
                    else:
                        changed = g.tap(cell0)
                    cell0 = None
                    drag = None
                    ctx["msg"] = ""
                    ctx["hint"] = None
                elif btn is not None:
                    x, y = btn
                    btn = None
                    if draw.hit(x, y, 8, 8, 116, draw.HDR - 16):
                        keep()
                        return "list", i
                    if draw.hit(x, y, draw.W - 124, 8, 116, draw.HDR - 16):
                        keep()
                        ctx["base"] = elapsed()  # 遊び方を読んでいた間は数えない
                        self.rules()
                        ctx["start"] = time.ticks_ms()
                        draw_all()
                        continue
                    if draw.hit(x, y, clean_x, draw.NAV_Y, gfx.CLEAN_W, draw.NAV_H):
                        launcher.clean_screen(draw_all)
                        continue
                    if i > 0 and draw.hit(x, y, 16, draw.NAV_Y, nav_w, draw.NAV_H):
                        keep()
                        return "game", i - 1
                    if i < len(lv) - 1 and draw.hit(x, y, next_x, draw.NAV_Y, nav_w, draw.NAV_H):
                        keep()
                        return "game", i + 1
                    k = tool_at(x, y)
                    if k == 0:
                        changed = g.undo()
                        ctx["msg"] = "" if changed else "これ以上戻せません"
                        ctx["hint"] = None
                    elif k == 1:
                        changed = g.reset()
                        ctx["msg"] = "最初からにしました（元に戻すで戻せます）" if changed else ""
                        ctx["hint"] = None
                    elif k == 2:
                        st.assist = not st.assist
                        dirty = True
                        refresh(tools=True)
                        continue
                    elif k == 3:
                        h = g.hint()
                        if h:
                            ctx["hint"] = h[0]
                            ctx["msg"] = {
                                "wrong": "枠のクイーンは間違っています",
                                "cross": "枠のマスには×ではなくクイーンが入ります",
                                "here": "枠のマスにクイーンが入ります",
                            }[h[1]]
                        refresh()
                        continue
                    else:
                        continue
                else:
                    continue

            elif kind == "B":  # ダイヤルを押し込む: 1 手戻す
                changed = g.undo()
                ctx["hint"] = None
                ctx["msg"] = ""
            else:
                continue

            if changed:
                dirty = True
            refresh()
            if changed and g.solved():
                return cleared()


def main():
    try:
        App().run()
    except Quit:
        pass
    launcher.home()


main()
