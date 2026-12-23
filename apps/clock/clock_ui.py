# 時計: 設定画面の部品（M5Paper は縦 540x960。Kindle は 720x960 なので、幅は画面から取る）

import time

import M5
import launcher
from launcher import gfx

import clock_power as power

BLACK = 0x000000
WHITE = 0xFFFFFF
LIGHT = 0xCCCCCC
SUB = 0x555555

HEADER_H = 72
MARGIN = 32
BTN_H = 64
GAP = 10

# 「画面をきれいにする」ボタン（M5Paper の残像・薄れを直す）。古いランチャーには無いので、
# そのときは出さない
CAN_CLEAN = hasattr(launcher, "clean_screen") and hasattr(gfx, "clean_button")
CLEAN_W = getattr(gfx, "CLEAN_W", 64)


def _clean_rect():
    """設定画面では、見出しの右端に置く（見出しの文字は真ん中なので重ならない）。"""
    return (M5.Lcd.width() - 16 - CLEAN_W, 8, CLEAN_W, HEADER_H - 3 - 16)


def _touch():
    try:
        if M5.Touch.getCount() > 0:
            return M5.Touch.getX(), M5.Touch.getY()
    except Exception:  # noqa: BLE001
        pass
    return None


_BUTTONS = ("A", "B", "C")


def _button_down():
    for name in _BUTTONS:
        try:
            if getattr(M5, "Btn" + name).isPressed():
                return True
        except Exception:  # noqa: BLE001
            pass
    return False


def release():
    """押されたままのボタン・触ったままの指が離れるまで待ち、それまでの押下を捨てる。

    M5Paper はダイヤルの長押しで電源が入るので、画面が出たときにまだ押されていることがある。
    これを「押した」と受け取ると、出したばかりの画面がすぐ閉じてしまう。
    """
    M5.update()
    while _button_down() or _touch() is not None:
        M5.update()
        power.feed()
        time.sleep_ms(20)
    M5.update()
    for name in _BUTTONS:  # 離すまでに溜まった wasPressed を読み捨てる
        getattr(M5, "Btn" + name).wasPressed()


def event(timeout_ms=None):
    """次の操作を待つ。("tap", x, y) か ("A",) ("B",) ("C",)。時間切れなら None。

    Paper の A / B / C はダイヤルの上・押し込み・下。
    """
    start = time.ticks_ms()
    release()
    while True:
        M5.update()
        for name in ("A", "B", "C"):
            if getattr(M5, "Btn" + name).wasPressed():
                return (name,)
        p = _touch()
        if p is not None:
            while _touch() is not None:
                M5.update()
                time.sleep_ms(10)
            return ("tap", p[0], p[1])
        if timeout_ms is not None and time.ticks_diff(time.ticks_ms(), start) > timeout_ms:
            return None
        power.feed()
        time.sleep_ms(20)


def hit(x, y, rect):
    rx, ry, rw, rh = rect
    return rx <= x < rx + rw and ry <= y < ry + rh


def button(rect, label, inverted=False, arrow=None):
    """角の丸いボタン。arrow が "l" / "r" なら文字の代わりに三角を描く。"""
    lcd = M5.Lcd
    x, y, w, h = rect
    fg, bg = (WHITE, BLACK) if inverted else (BLACK, WHITE)
    lcd.fillRoundRect(x, y, w, h, 12, bg)
    lcd.drawRoundRect(x, y, w, h, 12, fg)
    lcd.drawRoundRect(x + 1, y + 1, w - 2, h - 2, 11, fg)
    if arrow:
        gfx.arrow(x + w // 2, y + h // 2, 28, arrow == "l", fg)
        return
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(fg, bg)
    lcd.drawCenterString(gfx.fit(label, w - 16), x + w // 2, y + (h - gfx.font_h(f)) // 2)


def flash(rect, label, arrow=None):
    """触ったボタンをすぐ反転して、押したことが分かるようにする。"""
    gfx.epd_mode("fastest")
    button(rect, label, True, arrow)


def menu_rects(n, top):
    """ボタンを縦に並べる。多いときは画面に収まるよう低くする。"""
    gap = GAP
    W, H = M5.Lcd.width(), M5.Lcd.height()
    bh = min(BTN_H, (H - 12 - top) // max(1, n) - gap)
    rects = []
    y = top
    for _ in range(n):
        rects.append((MARGIN, y, W - MARGIN * 2, bh))
        y += bh + gap
    return rects


def _split(rect, labels, f):
    """1 行を、先頭のボタンと右に並べる小さいボタンに分ける。小さいボタンは文字の幅に合わせる。"""
    x, y, w, h = rect
    lcd = M5.Lcd
    lcd.setFont(f)
    sides = [lcd.textWidth(label) + 48 for label in labels[1:]]
    main_w = w - sum(sides) - GAP * len(sides)
    out = [(x, y, main_w, h)]
    x += main_w + GAP
    for sw in sides:
        out.append((x, y, sw, h))
        x += sw + GAP
    return out


def full_refresh():
    """画面全体を黒→白と点滅させて書き換え、残像を消す（ランチャーの電源を切るときと同じ）。

    同じ startWrite() の中で塗ると 1 回の書き換えにまとめられてしまうので、毎回 endWrite() する。
    """
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    for color in (BLACK, WHITE):
        lcd.startWrite()
        lcd.fillScreen(color)
        lcd.endWrite()
        if color == BLACK:
            time.sleep_ms(600)
    # 白の後は待たない。次に画面へ書くときに M5GFX が書き換えの終わりを待つので、その間に
    # 次の絵の支度（時計のキャンバスなど）を進められる


def menu(title, status, items, timeout_ms, clean=False):
    """ボタンを縦に並べて選ばせる。選んだ番号、ダイヤル押し込みは -1、時間切れは None。

    items の 1 つを文字のタプルにすると、その行を横に分けて、右に小さいボタンを並べる
    （先頭が広いボタン）。番号は、分けたボタンも 1 つずつ、上から・左から数える。

    clean なら、描く前に画面全体を点滅させて残像を消す（時計から開いたとき）。
    見出しの右端の「画面をきれいにする」ボタンを触ると、塗り直してからこの画面を描き直す。
    """
    lcd = M5.Lcd
    if clean:
        full_refresh()
    f = gfx.font()
    y = HEADER_H + 14
    for line in status:
        y += gfx.font_h(f) + 8
    rows = menu_rects(len(items), y + 10)
    rects = []
    labels = []
    for rect, item in zip(rows, items):
        if isinstance(item, tuple):
            rects += _split(rect, item, f)
            labels += list(item)
        else:
            rects.append(rect)
            labels.append(item)

    def draw():
        gfx.epd_mode("quality")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            lcd.setFont(f)
            lcd.setTextColor(BLACK, WHITE)
            W = lcd.width()
            lcd.drawCenterString(title, W // 2, (HEADER_H - 3 - gfx.font_h(f)) // 2)
            if CAN_CLEAN:
                gfx.clean_button(*_clean_rect())
            lcd.fillRect(0, HEADER_H - 3, W, 3, BLACK)
            y = HEADER_H + 14
            lcd.setTextColor(SUB, WHITE)
            for line in status:
                lcd.drawString(gfx.fit(line, W - MARGIN * 2), MARGIN, y)
                y += gfx.font_h(f) + 8
            for rect, label in zip(rects, labels):
                button(rect, label)
        finally:
            lcd.endWrite()

    draw()
    while True:
        ev = event(timeout_ms)
        if ev is None:
            return None
        if ev[0] == "B":
            return -1
        if ev[0] != "tap":
            continue
        if CAN_CLEAN and hit(ev[1], ev[2], _clean_rect()):
            launcher.clean_screen(draw)
            continue
        for i, rect in enumerate(rects):
            if hit(ev[1], ev[2], rect):
                flash(rect, labels[i])
                return i


# ---------------------------------------------------------------- プレビューつきの選択
#
# 時計の上に、名前と [◀] [決定] [▶] のバーを重ねる。画面の向き（縦・横）に合わせ、
# 時計が画面の下の方にある配置では上に出す（時計や日付を隠さないように）。

BAR_H = 150


def _bar_y(H, top):
    return 0 if top else H - BAR_H


def bar_rects(W, H, top):
    """バーのボタン (◀, 決定, ▶, 画面をきれいにする)。

    「画面をきれいにする」は「決定」と ▶ の間に置く（バーの中なので時計や日付は隠さない）。
    古いランチャーで出さないときは None で、「決定」を広げる。
    """
    y = _bar_y(H, top) + 58
    h = 76
    side = 120
    ok_x = 20 + side + 16
    ok_w = W - 2 * ok_x
    clean = None
    if CAN_CLEAN:
        ok_w -= CLEAN_W + 16
        clean = (ok_x + ok_w + 16, y, CLEAN_W, h)
    return (
        (20, y, side, h),
        (ok_x, y, ok_w, h),
        (W - 20 - side, y, side, h),
        clean,
    )


def draw_bar(W, H, top, name):
    lcd = M5.Lcd
    y = _bar_y(H, top)
    lcd.fillRect(0, y, W, BAR_H, WHITE)
    lcd.fillRect(0, y + (BAR_H - 3 if top else 0), W, 3, BLACK)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    lcd.drawCenterString(gfx.fit(name, W - 40), W // 2, y + 16)
    prev, ok, nxt, clean = bar_rects(W, H, top)
    button(prev, "", arrow="l")
    button(ok, "決定")
    button(nxt, "", arrow="r")
    if clean is not None:
        gfx.clean_button(*clean)


def message(text, overlay=None):
    """縦向きの白い画面に text を書く（配置が壊れていて時計を描けないときの、選ぶ画面の見本など）。
    overlay は描き終わる前に呼ぶ関数（pick のバー）。"""
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    try:
        W, H = lcd.width(), lcd.height()
        lcd.fillScreen(WHITE)
        f = gfx.font()
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        y = BAR_H + 40
        for line in gfx.wrap(text, W - MARGIN * 2):
            lcd.drawString(line, MARGIN, y)
            y += gfx.font_h(f) + 8
        if overlay is not None:
            overlay(W, H)
    finally:
        lcd.endWrite()


def pick(count, index, show, label, top, timeout_ms):
    """show(i, overlay) で i 番目を描かせ、前後に切り替えて選ばせる。

    label(i) は名前、top(i) はバーを上に出すなら True。選んだ番号を返す。
    ダイヤル押し込み・時間切れは None（変えない）。ダイヤルの上下でも前後に切り替えられる。
    バーの「画面をきれいにする」を触ると、塗り直してから同じものを描き直す（show を呼び直す）。
    """
    while True:
        holder = {}
        bar_top = top(index)

        def overlay(W, H, i=index):
            holder["size"] = (W, H)
            draw_bar(W, H, bar_top, "%s（%d/%d）" % (label(i), i + 1, count))

        show(index, overlay)
        W, H = holder.get("size", (540, 960))
        prev, ok, nxt, clean = bar_rects(W, H, bar_top)
        while True:
            ev = event(timeout_ms)
            if ev is None or ev[0] == "B":
                return None
            move = 0
            if ev[0] == "A":
                move = -1
            elif ev[0] == "C":
                move = 1
            elif clean is not None and hit(ev[1], ev[2], clean):
                launcher.clean_screen(lambda: show(index, overlay))
                continue
            elif hit(ev[1], ev[2], prev):
                flash(prev, "", "l")
                move = -1
            elif hit(ev[1], ev[2], nxt):
                flash(nxt, "", "r")
                move = 1
            elif hit(ev[1], ev[2], ok):
                flash(ok, "決定")
                return index
            if move:
                index = (index + move) % count
                break
