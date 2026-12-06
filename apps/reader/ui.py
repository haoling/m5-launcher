# リーダー: 画面の大きさ・色・入力・共通の部品
#
# Core2（320x240 の液晶）と Paper（540x960 の電子ペーパー）で、大きさと色だけを変える。

import time

import M5
from launcher import gfx

PAPER = gfx.is_epd()
LONG_MS = 600  # これより長く触ると長押し（メニュー）


class Screen:
    def __init__(self):
        lcd = M5.Lcd
        self.w = lcd.width()
        self.h = lcd.height()
        if PAPER:
            self.fg = 0x000000
            self.bg = 0xFFFFFF
            self.sub = 0x555555
            self.light = 0xCCCCCC
            self.img_bg = 0xFFFFFF
            self.margin = 24
            self.header_h = 72
            self.footer_h = 100
            self.row_h = 64
            self.list_font = 24
        else:
            self.fg = 0x202020
            self.bg = 0xF4F1EA
            self.sub = 0x707070
            self.light = 0xD8D2C4
            self.img_bg = 0x000000
            self.margin = 8
            self.header_h = 28
            self.footer_h = 34
            self.row_h = 30
            self.list_font = 16


S = None
_page = None  # 本文のページを描くキャンバス（作れなければ M5.Lcd）
_base = None  # 回していないときの画面の向き（M5.Lcd の rotation）


def screen():
    global S, _base
    if S is None:
        lcd = M5.Lcd
        if _base is None:
            if PAPER and lcd.width() > lcd.height():  # Paper はランチャーと同じ縦長を基本にする
                lcd.setRotation((lcd.getRotation() + 1) % 4)
            _base = lcd.getRotation()
            import state

            q = state.get("turn", 0)
            if q in (1, 2, 3):
                lcd.setRotation((_base + q) % 4)
        S = Screen()
    return S


def turn():
    """画面の向き（0〜3。90 度ずつ右に回した回数）。"""
    import state

    q = state.get("turn", 0)
    return q if q in (0, 1, 2, 3) else 0


def set_turn(q):
    """画面の向きを変える（90 度ずつ）。画面の大きさが変わるので、キャンバスも作り直す。"""
    global S, _page
    import fonts
    import state

    screen()
    q %= 4
    state.put("turn", q)
    M5.Lcd.setRotation((_base + q) % 4)
    S = Screen()
    if _page is not None and _page is not M5.Lcd:
        try:
            _page.delete()
        except Exception:  # noqa: BLE001
            pass
    _page = None
    fonts.invalidate()


def page_gfx():
    """読書画面のページを描く先。

    画面に直接たくさんの小さな描画をすると遅い（特に M5Paper は 1 つずつ電子ペーパーの
    制御チップに送るので、なめらかなフォントだと 1 ページに数秒かかる）。そこで、ページは
    メモリ上のキャンバスに描いてから、push_page() でまとめて画面に送る。
    キャンバスを作れなければ（メモリ不足など）、M5.Lcd に直接描く。
    """
    global _page
    if _page is None:
        s = screen()
        c = None
        try:
            c = M5.Lcd.newCanvas(s.w, s.h, 16, True)
            if c.width() != s.w or c.height() != s.h:
                raise MemoryError("canvas")
        except Exception as e:  # noqa: BLE001
            print("reader: no canvas, draw directly:", e)
            try:
                if c is not None:
                    c.delete()
            except Exception:  # noqa: BLE001
                pass
            c = M5.Lcd
        _page = c
    return _page


def release_page():
    """page_gfx() のキャンバスを手放す（次に page_gfx() を呼ぶと作り直す）。"""
    global _page
    if _page is not None and _page is not M5.Lcd:
        try:
            _page.delete()
        except Exception:  # noqa: BLE001
            pass
    _page = None


def push_page():
    """page_gfx() に描いたページを画面に送る（begin() と end() の間で呼ぶ）。"""
    if _page is not None and _page is not M5.Lcd:
        _page.push(0, 0)


# ---------------------------------------------------------------- 入力


def _touch():
    try:
        if M5.Touch.getCount() > 0:
            return M5.Touch.getX(), M5.Touch.getY()
    except Exception:  # noqa: BLE001
        pass
    return None


def wait_release():
    while _touch() is not None:
        M5.update()
        time.sleep_ms(10)
    M5.update()


def event(idle=None):
    """次の操作を待って返す。

    ("tap", x, y)   触って離した（触り始めの位置）
    ("long", x, y)  長押し（離すのは待たない）
    ("A",) ("B",) ("C",)  本体のボタン（Paper ではダイヤルの上・押し込み・下）
    idle を渡すと、待っている間 1 秒ごとに呼ぶ（時計を進めるなど）。
    """
    s = screen()
    last = time.ticks_ms()
    while True:
        if idle is not None and time.ticks_diff(time.ticks_ms(), last) >= 1000:
            last = time.ticks_ms()
            idle()
        M5.update()
        if M5.BtnA.wasPressed():
            return ("A",)
        if M5.BtnB.wasPressed():
            return ("B",)
        if M5.BtnC.wasPressed():
            return ("C",)
        p = _touch()
        if p is not None:
            x, y = p
            if not (0 <= y < s.h):
                # Core2 の画面の下（A / B / C ボタンの所）は、ボタンとして届く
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
        time.sleep_ms(15)


# ---------------------------------------------------------------- 時計


_utc_offset = None


def utc_offset():
    """UTC からの時差（秒）。時計アプリなどと同じく /sd/config/launcher.json の
    "utc_offset"（時間）。省略時は日本の 9。最初に 1 度だけ読む。

    microSD を読むので、最初は描き始める前（startWrite の外）で呼ぶこと。
    """
    global _utc_offset
    if _utc_offset is None:
        import json

        try:
            with open("/sd/config/launcher.json") as f:
                _utc_offset = int(float(json.load(f).get("utc_offset", 9)) * 3600)
        except (OSError, ValueError, TypeError, AttributeError):
            _utc_offset = 9 * 3600
    return _utc_offset


def clock():
    """今の時刻 "12:34"。本体の時計が合わせられていなければ None。

    時刻は本体の時計（RTC。アプリ同期などが合わせる）から取り、時差は utc_offset() で足す。
    """
    try:
        t = time.gmtime(time.time() + utc_offset())
    except Exception:  # noqa: BLE001
        return None
    if time.gmtime()[0] < 2024:  # 一度も合わせられていない（RTC の初期値のまま）
        return None
    return "%d:%02d" % (t[3], t[4])


# ---------------------------------------------------------------- 描画


def font(size):
    import fonts

    f = gfx.font(size)
    M5.Lcd.setFont(f)
    fonts.invalidate(M5.Lcd)
    return f


def begin(mode="quality"):
    gfx.epd_mode(mode)
    M5.Lcd.startWrite()


def end():
    M5.Lcd.endWrite()


def button(x, y, w, h, label, enabled=True, inverted=False):
    s = screen()
    lcd = M5.Lcd
    fg = s.fg if enabled else s.light
    bg = s.bg
    if inverted:
        fg, bg = bg, s.fg
    r = 12 if PAPER else 6
    lcd.fillRoundRect(x, y, w, h, r, bg)
    lcd.drawRoundRect(x, y, w, h, r, fg)
    if PAPER:
        lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, r - 1, fg)
    f = font(s.list_font)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(gfx.fit(label, w - 8), x + w // 2, y + (h - gfx.font_h(f)) // 2)


def message(lines, title=None):
    """画面の真ん中に文字を出す（エラーや読み込み中の表示）。"""
    s = screen()
    lcd = M5.Lcd
    begin("fast")
    lcd.fillScreen(s.bg)
    f = font(s.list_font)
    lh = gfx.font_h(f) + (12 if PAPER else 6)
    rows = []
    if title:
        rows.append(title)
        rows.append("")
    for line in lines:
        rows += gfx.wrap(line, s.w - s.margin * 2)
    y = (s.h - lh * len(rows)) // 2
    lcd.setTextColor(s.fg, s.bg)
    for line in rows:
        lcd.drawCenterString(line, s.w // 2, y)
        y += lh
    end()


def notice(text):
    """画面の下に小さく知らせる（次に描き直すと消える）。"""
    s = screen()
    lcd = M5.Lcd
    gfx.epd_mode("fastest")
    f = font(s.list_font)
    tw = lcd.textWidth(text) + s.margin * 2
    th = gfx.font_h(f) + (24 if PAPER else 10)
    x = (s.w - tw) // 2
    y = s.h - th - (40 if PAPER else 12)
    lcd.fillRoundRect(x, y, tw, th, 8, s.fg)
    lcd.setTextColor(s.bg, s.fg)
    lcd.drawCenterString(text, s.w // 2, y + (th - gfx.font_h(f)) // 2)


def menu(title, items, marked=None, disabled=(), clean_back=False):
    """ボタンから選ばせる。選んだ項目の番号を返す。B ボタン・ダイヤル押し込みは None。

    items の 1 つが (ラベル, ラベル) のような tuple なら、その行は横に並べる。
    番号は横に並べたものも 1 つずつ数える。marked の番号のボタンは反転して出し、
    disabled の番号のボタンは薄く出して選べなくする。
    Paper は右上に「画面をきれいにする」ボタンを出す。触ると、clean_back なら CLEAN を返し
    （閉じてから、呼んだ側が前の画面をきれいに描き直す）、そうでなければメニューをきれいに描き直す。
    """
    s = screen()
    lcd = M5.Lcd
    gap = 16 if PAPER else 5
    bh = 80 if PAPER else 30
    avail = s.h - s.header_h - gap
    while len(items) * (bh + gap) > avail and bh > 20:
        bh -= 2
    y0 = s.header_h + gap
    bx = s.margin * 2 if PAPER else s.margin
    bw = s.w - bx * 2
    rects = []
    labels = []
    for row, item in enumerate(items):
        y = y0 + row * (bh + gap)
        cols = item if isinstance(item, tuple) else (item,)
        cw = (bw - gap * (len(cols) - 1)) // len(cols)
        for k, label in enumerate(cols):
            rects.append((bx + k * (cw + gap), y, cw, bh))
            labels.append(label)
    cr = clean_rect() if PAPER else None

    def draw():
        begin("quality")  # 電子ペーパーは、メニューを開くとき画面全体をきれいに描き直す
        lcd.fillScreen(s.bg)
        f = font(s.list_font)
        lcd.setTextColor(s.fg, s.bg)
        tw = s.w - 16
        if cr is not None:
            tw = (cr[0] - 8 - s.w // 2) * 2  # 右上のボタンにかからないよう、真ん中に寄せたまま狭める
        lcd.drawCenterString(gfx.fit(title, tw), s.w // 2, (s.header_h - gfx.font_h(f)) // 2)
        lcd.fillRect(0, s.header_h - 2, s.w, 2, s.fg)
        if cr is not None:
            draw_clean(cr)
        for n, (x, y, w, h) in enumerate(rects):
            button(x, y, w, h, labels[n], n not in disabled, n == marked)
        end()

    draw()
    wait_release()
    while True:
        ev = event()
        if ev[0] == "B":
            return None
        if ev[0] in ("tap", "long"):
            if cr is not None and _hit(cr, ev[1], ev[2]):
                if clean_back:
                    wait_release()
                    return CLEAN
                clean(draw)
                continue
            for i, (x, y, w, h) in enumerate(rects):
                if i not in disabled and x <= ev[1] < x + w and y <= ev[2] < y + h:
                    gfx.epd_mode("fastest")
                    button(x, y, w, h, labels[i], inverted=True)
                    if ev[0] == "long":
                        wait_release()
                    return i


def _hit(r, x, y):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]


def choose(title, rows, marked=None):
    """長い一覧（目次など）から 1 つ選ばせる。選んだ番号か、戻るなら None を返す。

    rows は [(深さ, 文字), …]。深さの分だけ字下げする。marked の行は塗って出し、
    はじめはその行のあるページを出す。
    Core2 のボタン: A 前のページ / B 戻る / C 次のページ。Paper のダイヤルも同じ並び。
    """
    s = screen()
    lcd = M5.Lcd
    per = max(1, (s.h - s.header_h - s.footer_h) // s.row_h)
    pages = max(1, (len(rows) + per - 1) // per)
    page = (marked // per) if marked is not None else 0
    bw = 180 if PAPER else 56
    bh = s.header_h - (16 if PAPER else 6)
    back = (s.margin // 2, (s.header_h - bh) // 2, bw, bh)
    fh_ = s.footer_h - (24 if PAPER else 6)
    fy = s.h - s.footer_h + (s.footer_h - fh_) // 2
    fbw = 180 if PAPER else 80
    prev_btn = (s.margin, fy, fbw, fh_)
    next_btn = (s.w - s.margin - fbw, fy, fbw, fh_)
    indent = 24 if PAPER else 12
    cr = clean_rect() if PAPER else None  # Paper は右上に「画面をきれいにする」ボタン

    def draw(page):
        begin("quality")
        lcd.fillScreen(s.bg)
        button(back[0], back[1], back[2], back[3], "戻る")
        f = font(s.list_font)
        lcd.setTextColor(s.fg, s.bg)
        left = back[0] + back[2] + 6
        right = cr[0] - 6 if cr is not None else s.w - s.margin // 2
        width = right - left
        lcd.drawCenterString(gfx.fit(title, width), left + width // 2, (s.header_h - gfx.font_h(f)) // 2)
        lcd.fillRect(0, s.header_h - 2, s.w, 2, s.fg)
        if cr is not None:
            draw_clean(cr)
        fh = gfx.font_h(f)
        if not rows:
            lcd.setTextColor(s.sub, s.bg)
            lcd.drawCenterString("目次がありません", s.w // 2, s.header_h + s.row_h)
        for k in range(per):
            i = page * per + k
            if i >= len(rows):
                break
            level, text = rows[i]
            y = s.header_h + k * s.row_h
            bg = s.light if i == marked else s.bg
            if bg != s.bg:
                lcd.fillRect(0, y, s.w, s.row_h, bg)
            x = s.margin + min(level, 4) * indent
            lcd.setTextColor(s.fg, bg)
            lcd.drawString(gfx.fit(text, s.w - s.margin - x), x, y + (s.row_h - fh) // 2)
            lcd.fillRect(s.margin, y + s.row_h - 1, s.w - s.margin * 2, 1, s.light)
        lcd.fillRect(0, s.h - s.footer_h, s.w, 2, s.fg)
        button(prev_btn[0], prev_btn[1], prev_btn[2], prev_btn[3], "前へ", page > 0)
        button(next_btn[0], next_btn[1], next_btn[2], next_btn[3], "次へ", page < pages - 1)
        f = font(s.list_font)
        lcd.setTextColor(s.fg, s.bg)
        lcd.drawCenterString("%d / %d" % (page + 1, pages), s.w // 2, fy + (fh_ - gfx.font_h(f)) // 2)
        end()

    while True:
        draw(page)
        wait_release()
        while True:
            ev = event()
            k = ev[0]
            move = 0
            if k == "B":
                return None
            if k == "A":
                move = -1
            elif k == "C":
                move = 1
            elif k in ("tap", "long"):
                x, y = ev[1], ev[2]
                if _hit(back, x, y):
                    return None
                if cr is not None and _hit(cr, x, y):
                    clean(lambda: draw(page))
                    continue
                if _hit(prev_btn, x, y):
                    move = -1
                elif _hit(next_btn, x, y):
                    move = 1
                elif s.header_h <= y < s.header_h + per * s.row_h:
                    i = page * per + (y - s.header_h) // s.row_h
                    if i < len(rows):
                        # 触った行を反転して、押したことが分かるようにする
                        gfx.epd_mode("fastest")
                        ry = s.header_h + (i - page * per) * s.row_h
                        lcd.fillRect(0, ry, s.w, s.row_h, s.fg)
                        f = font(s.list_font)
                        lcd.setTextColor(s.bg, s.fg)
                        lcd.drawString(
                            gfx.fit(rows[i][1], s.w - s.margin * 2), s.margin, ry + (s.row_h - gfx.font_h(f)) // 2
                        )
                        if k == "long":
                            wait_release()
                        return i
            if move and 0 <= page + move < pages:
                page += move
                break


# ---------------------------------------------------------------- 画面をきれいにする（Paper）

CLEAN = -1  # menu() で「画面をきれいにする」ボタンを押したとき（clean_back=True のとき）に返す


def clean_rect():
    """メニュー・目次の右上の「画面をきれいにする」ボタン (x, y, w, h)。読書画面の電源ボタンの所。"""
    px, py, pw, ph = power_rect()
    return px + pw - gfx.CLEAN_W, py, gfx.CLEAN_W, ph


def read_clean_rect():
    """読書画面の上の端の「画面をきれいにする」ボタン (x, y, w, h)。ランチャーと同じく電源ボタンの左。"""
    px, py, pw, ph = power_rect()
    return px - 12 - gfx.CLEAN_W, py, gfx.CLEAN_W, ph


def read_clean_hit(x, y):
    # 右は電源ボタンの反応する所まで（ランチャーと同じ）
    s = screen()
    cx = read_clean_rect()[0]
    return cx - 8 <= x < power_rect()[0] - 12 and y < s.header_h


def draw_clean(r, lcd=None):
    """「画面をきれいにする」ボタンを r (x, y, w, h) に描く。lcd に描く先（page_gfx() など）を渡せる。"""
    x, y, w, h = r
    if lcd is None or lcd is M5.Lcd:
        gfx.clean_button(x, y, w, h)
        return
    # キャンバスには gfx.clean_button で描けないので、同じ形をここで描く
    s = screen()
    lcd.fillRoundRect(x, y, w, h, 12, s.bg)
    for k in range(3):
        lcd.drawRoundRect(x + k, y + k, w - k * 2, h - k * 2, 12 - k, s.fg)
    gfx.sparkle_glyph(x + w // 2, y + h // 2, min(w, h) * 3 // 8, s.fg, lcd)


def clean(redraw):
    """画面全体を黒→白で塗り直してから redraw() で描き直す。触ったままの指で次の操作が起きないよう、離すのを待つ。"""
    import launcher

    launcher.clean_screen(redraw)
    wait_release()


# ---------------------------------------------------------------- 電源


def power_rect():
    """読書画面の右上の電源ボタン (x, y, w, h)。Paper はランチャーと同じ位置・大きさ。"""
    s = screen()
    if PAPER:
        return s.w - 12 - 64, (s.header_h - 3 - 52) // 2, 64, 52
    return s.w - 4 - 40, 2, 40, s.header_h - 6


def power_hit(x, y):
    # 小さいボタンなので、ヘッダーの右端は少し広めに反応させる
    s = screen()
    px, py, pw, ph = power_rect()
    return x >= px - 12 and y < s.header_h


_saver = None


def saver_on():
    """時計セイバーモード（電源ボタンの代わりに時計を起動する）なら True。Paper だけ。"""
    global _saver
    if _saver is None:
        _saver = False
        if PAPER:
            try:
                import launcher

                _saver = launcher.saver() is not None
            except Exception:  # noqa: BLE001  古いランチャー
                pass
    return _saver


def draw_power(inverted=False, lcd=None):
    """電源ボタン。フォントに ⏻ が無いので図形で描く（ランチャーと同じ形）。
    時計セイバーモードの間は時計の絵（ランチャーと同じ）。

    lcd に描く先（page_gfx() など）を渡せる。省略すると M5.Lcd。
    """
    s = screen()
    lcd = lcd or M5.Lcd
    x, y, w, h = power_rect()
    fg, bg = (s.bg, s.fg) if inverted else (s.fg, s.bg)
    r = 12 if PAPER else 5
    lcd.fillRoundRect(x, y, w, h, r, bg)
    lcd.drawRoundRect(x, y, w, h, r, fg)
    if PAPER:
        lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, r - 1, fg)
    cx = x + w // 2
    cy = y + h // 2 + (2 if PAPER else 1)
    rr = 14 if PAPER else 6
    t = 3 if PAPER else 2
    if saver_on():
        _clock_glyph(lcd, cx, cy - 2, rr + 2, t, fg, bg)
        return
    lcd.fillCircle(cx, cy, rr, fg)  # 輪
    lcd.fillCircle(cx, cy, rr - t, bg)
    lcd.fillRect(cx - rr * 3 // 7, cy - rr - 1, rr * 6 // 7, rr, bg)  # 輪の上を切り欠く
    lcd.fillRect(cx - t // 2, cy - rr - t, t, rr + 1, fg)  # 縦棒


def _clock_glyph(lcd, cx, cy, r, t, fg, bg):
    """時計の絵（launcher/gfx.py の clock_glyph と同じ）。"""
    lcd.fillCircle(cx, cy, r, fg)
    lcd.fillCircle(cx, cy, r - t, bg)
    for d in range(t):
        o = d - t // 2
        lcd.drawLine(cx, cy + o, cx + r * 65 // 100, cy - r * 37 // 100 + o, fg)
        lcd.drawLine(cx, cy + o, cx - r * 43 // 100, cy - r * 25 // 100 + o, fg)
    lcd.fillCircle(cx, cy, t, fg)


def power_off():
    """電源を切る。Paper はランチャーの電源ボタンと同じ処理（終了画面を出して切る。
    時計セイバーモードなら、代わりに時計を起動する）。

    読んでいた位置は、呼ぶ前に保存しておくこと。
    """
    if PAPER:
        try:
            from launcher.ui_paper import _shutdown
        except ImportError:
            _shutdown = None
        if _shutdown is not None:
            # 時計セイバーモードなら、ランチャーは再起動せずにリーダーを抜けて時計を起動する。
            # ページのキャンバス（1 MB ほど）を手放しておく（モジュールを手放しても残るため）
            release_page()
            _shutdown()  # 戻ってこない（USB 給電中は眠って、ダイヤルで起きる）
    gfx.epd_mode("fastest")
    draw_power(True)
    time.sleep_ms(300)
    try:
        import launcher

        launcher.grove_flush()  # Grove ログの送り残しを送り切る（古いランチャーには無い）
    except Exception:  # noqa: BLE001
        pass
    try:
        M5.Power.powerOff()
    except Exception as e:  # noqa: BLE001
        print("reader: powerOff", e)
    import machine

    machine.deepsleep()
