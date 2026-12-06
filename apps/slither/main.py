# スリザーリンク: 点と点を線で結んで 1 本の輪を作るパズル（M5Paper 用）
#
# ルール:
#   - 点と点の間に線を引き、枝分かれも交差もしない 1 本の輪を作る
#   - マスの数字は、そのマスの 4 辺のうち線を引く辺の数（数字の無いマスはいくつでもよい）
#
# 操作（画面を触る）:
#   辺を 1 回触ると線、もう 1 回で×（線を引かない印）、もう 1 回で空に戻る。
#   点から点へなぞると線を引く（線の上からなぞり始めると消す）。
#   0 のマスを長押しすると、そのマスの 4 辺を全部×にする。
#   おたすけが入のときは、線の数が数字と合ったマスを長押しすると、残りの辺を×にする。
#   ダイヤルを押し込むと 1 手戻す。
#
# ステージは levels.bin（tools/make_slither_levels.py で作る。答えが 1 つで、推理だけで解けるもの）。
# 記録と途中の盤面は /sd/config/slither.json に残す。

import time

import M5
import launcher
from launcher import gfx

import data
import draw
from game import EMPTY, LINE, Game

LONG_MS = 450  # これより長く動かさずに触ると長押し
SAVE_IDLE_MS = 3000  # 最後に触ってからこれだけ経ったら途中の盤面を残す
CELL_MODE = "text"  # マスを描き直すときの電子ペーパーの更新モード（16 階調・点滅しない）
# なぞって線を引いている間の更新モード。いちばん速い白黒のモードで線だけを描き、
# 指を離したときに、なぞった所を CELL_MODE できれいに描き直す
DRAG_MODE = "fastest"

RULES = (
    "点と点の間に線を引いて、枝分かれも交差もしない 1 本の輪を作ります。",
    "マスの数字は、そのマスの 4 辺のうち線を引く辺の数です。数字の無いマスはいくつでも構いません。",
    "",
    "辺を 1 回触ると線、もう 1 回で×（線を引かない印）、もう 1 回で空に戻ります。",
    "点から点へなぞると線を引きます。線の上からなぞり始めると、なぞった線を消します。",
    "0 のマスを長押しすると、そのマスの 4 辺を全部×にします。",
    "ダイヤルを押し込むと 1 手戻します。",
    "",
    "数字に合わなくなったマスは数字を白黒反転し、枝分かれや行き止まりになった点は丸で囲みます。",
    "おたすけ: 入にすると、線の数が合ったマスの数字を薄くします。そのマスを長押しすると、残りの辺を×にします。",
    "ヒント: 間違った線や×、次に線が入る辺を灰色で示します。",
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

    def power_off(self):
        """記録を残して電源を切る（時計セイバーモードなら時計を起動する）。戻らない。"""
        self.store.save()
        launcher.power_off(draw.POWER)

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
            if draw.hit(x, y, *draw.POWER):
                self.power_off()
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
            if draw.hit(x, y, 16, draw.PAGER_Y, 170, draw.TOOL_H):
                if page > 0:
                    page -= 1
                else:  # 1 ページ目は「前」の代わりに「遊び方」
                    self.rules()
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
            draw.header("終了", "スリザーリンク %d/%d" % (done, len(lv)))
            # 大きさのタブ
            tw = draw.W // len(lv.groups)
            for t, (n, first, cnt) in enumerate(lv.groups):
                c = sum(1 for j in range(first, first + cnt) if st.cleared(j))
                draw.button(t * tw + 4, draw.TAB_Y, tw - 8, draw.TAB_H - 4, "%d×%d\n%d/%d" % (n[0], n[1], c, cnt), t == tab)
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
            else:
                draw.button(16, draw.PAGER_Y, 170, draw.TOOL_H, "遊び方")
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
        rows, cols, diff, clues, sol = lv.get(i)
        g = Game(rows, cols, clues, sol)
        saved = st.play.get(str(i)) or {}
        edges = Game.decode(saved.get("c"), g.ne)
        if edges:
            g.edges = edges
        base_sec = int(saved.get("t", 0)) if edges else 0
        st.last = i
        board = draw.Board(g)
        gi = lv.group_of(i)
        num = i - lv.groups[gi][1] + 1
        title = "%d×%d No.%d %s" % (rows, cols, num, diff_label(diff))
        ctx = {"hint": None, "msg": "", "start": time.ticks_ms(), "base": base_sec}

        def elapsed():
            return ctx["base"] + time.ticks_diff(time.ticks_ms(), ctx["start"]) // 1000

        def looks():
            return draw.look(g, st.assist, ctx["hint"])

        def draw_status():
            lcd = M5.Lcd
            th = gfx.font_h(draw.font())
            lcd.fillRect(0, draw.STATUS_Y - 6, draw.W, th + 12, draw.BG)
            s = "線 %d 本" % g.lines()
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

        # 「前の面」「一覧」「画面をきれいにする」「次の面」を並べる
        nav_w = (draw.W - 16 * 2 - 12 * 3 - gfx.CLEAN_W) // 3
        list_x = 16 + nav_w + 12
        clean_x = list_x + nav_w + 12
        next_x = clean_x + gfx.CLEAN_W + 12

        def draw_all():
            lcd = M5.Lcd
            gfx.epd_mode("quality")
            lcd.startWrite()
            try:
                lcd.fillScreen(draw.BG)
                draw.header("終了", title)
                board.draw_all(looks())
                draw_status()
                if i > 0:
                    draw.arrow_button(16, draw.NAV_Y, nav_w, draw.NAV_H, True, "前の面")
                if i < len(lv) - 1:
                    draw.arrow_button(next_x, draw.NAV_Y, nav_w, draw.NAV_H, False, "次の面")
                draw.button(list_x, draw.NAV_Y, nav_w, draw.NAV_H, "一覧")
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
            """途中の盤面を残す（何も描いていなければ消す）。"""
            any_mark = any(g.edges)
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

        def status_msg():
            """線を描いた後の一言（数字は全部合っているのに輪が 1 本でない、など）。"""
            if g.lines() and g.clues_ok() and not g.is_loop():
                return "数字は合っています。線を 1 本の輪にしてください"
            return ""

        draw_all()
        dirty = False
        last_touch = time.ticks_ms()
        down = None  # 触り始めた位置
        down_ms = 0  # 触り始めた時刻
        on_board = False  # 盤の上で触り始めたか
        drag = None  # なぞって線を引いている間の、元に戻す用の記録
        mode = None  # なぞるときに 線を引く（LINE）か 消す（EMPTY）か
        cur = None  # なぞっている指が最後に通った点
        last_pt = None  # なぞっている指の、前に見た位置
        slop = board.cs // 4  # これより動いたら、触ったのではなくなぞった

        while True:
            ev = self.inp.poll()
            # 長押し: 0 のマスを動かさずに触り続けたら、4 辺を全部×にする
            # （おたすけが入なら、線の数が数字と合ったマスの残りの辺を×にする）
            if (down is not None and drag is None and self.inp.touching
                    and abs(self.inp.last[0] - down[0]) <= slop and abs(self.inp.last[1] - down[1]) <= slop
                    and time.ticks_diff(time.ticks_ms(), down_ms) > LONG_MS):
                ci = board.cell_at(*down)
                k = g.clues[ci] if ci is not None else None
                rest = st.assist and k and g.cell_count(ci)[0] == k
                if k == 0 or rest:
                    down = None  # 指を離したときに、触った扱いにしない
                    if g.cross_rest(ci) if rest else g.cross_cell(ci):
                        dirty = True
                        ctx["hint"] = None
                        ctx["msg"] = status_msg()
                        refresh()
                    last_touch = time.ticks_ms()
                    continue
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
                down = (x, y)
                down_ms = time.ticks_ms()
                on_board = board.edge_at(x, y) is not None or board.dot_at(x, y) is not None
                drag = None
                mode = None
                cur = board.dot_at(x, y)
                last_pt = (x, y)
                continue

            if kind == "move":
                if not on_board or down is None:
                    continue
                pt = (ev[1], ev[2])
                if drag is None and abs(pt[0] - down[0]) <= slop and abs(pt[1] - down[1]) <= slop:
                    continue
                if drag is None:
                    drag = []
                    if cur is None:
                        # 辺の途中から始めたときは、近いほうの点から
                        e = board.edge_at(*down)
                        if e is not None:
                            a, b = g.edge_dots[e]
                            xa, ya = board.dot_xy(a)
                            xb, yb = board.dot_xy(b)
                            da = abs(pt[0] - xa) + abs(pt[1] - ya)
                            db = abs(pt[0] - xb) + abs(pt[1] - yb)
                            cur = b if da < db else a
                # 前の位置から今の位置までに通った点を全部拾う（書き換えを待つ間に指が進んでも飛ばさない）
                passed = board.dots_on(last_pt, pt)
                last_pt = pt
                done = []
                for d in passed:
                    if cur is None:
                        cur = d
                        continue
                    if d == cur:
                        continue
                    for a, b in self.path(g, cur, d):
                        e = g.edge_between(a, b)
                        if mode is None:
                            mode = EMPTY if g.edges[e] == LINE else LINE
                        if mode == EMPTY and g.edges[e] != LINE:
                            continue
                        if g.put(e, mode, drag):
                            done.append((a, b))
                    cur = d
                if done:
                    gfx.epd_mode(DRAG_MODE)
                    M5.Lcd.startWrite()
                    try:
                        for a, b in done:
                            board.line_fast(a, b, mode == LINE)
                    finally:
                        M5.Lcd.endWrite()
                continue

            if kind == "up":
                if down is None:
                    continue
                x, y = down
                down = None
                if on_board:
                    if drag is not None:
                        g.commit(drag)
                        changed = bool(drag)
                    else:
                        e = board.edge_at(x, y)
                        if e is None:
                            continue
                        changed = g.tap(e)
                    drag = None
                    ctx["hint"] = None
                    ctx["msg"] = status_msg()
                else:
                    if draw.hit(x, y, 8, 8, 116, draw.HDR - 16):
                        keep()
                        self.leave()
                    if draw.hit(x, y, list_x, draw.NAV_Y, nav_w, draw.NAV_H):
                        keep()
                        return "list", i
                    if draw.hit(x, y, *draw.POWER):
                        keep()
                        self.power_off()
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
                                "line": "灰色の辺の線は間違っています",
                                "cross": "灰色の辺には×ではなく線が入ります",
                                "here": "灰色の辺に線が入ります",
                            }[h[1]]
                        refresh()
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

    @staticmethod
    def path(g, a, b):
        """点 a から点 b へ、縦か横にまっすぐ進む点の組 [(点, 次の点), ...]。斜めなら []。"""
        w = g.cols + 1
        ra, ca = divmod(a, w)
        rb, cb = divmod(b, w)
        if ra == rb:
            step = 1 if cb > ca else -1
        elif ca == cb:
            step = w if rb > ra else -w
        else:
            return []
        out = []
        d = a
        while d != b:
            out.append((d, d + step))
            d += step
        return out


def main():
    try:
        App().run()
    except Quit:
        pass
    launcher.home()


main()
