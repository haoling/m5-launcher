# m5-launcher: M5Paper 用の画面（540x960、縦向き）
#
#   ┌───────────────────────────┐
#   │ M5 Launcher  87% [✦] [⏻] │ ← ヘッダー。右端は電源ボタン、その左は「画面をきれいにする」
#   ├───────────────────────────┤
#   │ ┌─────┐ ┌─────┐ ┌─────┐   │
#   │ │icon │ │icon │ │icon │   │
#   │ │名前 │ │名前 │ │名前 │   │ ← 3 x 3 のタイル。触ると起動
#   │ └─────┘ └─────┘ └─────┘   │
#   │   ...                      │
#   ├───────────────────────────┤
#   │ [◀ 前へ]   1/3   [次へ ▶] │ ← ページ切り替えボタン
#   └───────────────────────────┘
#
# 電子ペーパーなのでスワイプは使わず、ボタンを触ってページを切り替える。
# 本体側面のダイヤル（上 / 下）でもページを切り替えられる。
#
# 電源ボタンを触ると、microSD の /config/shutdown.jpg があればそれを、
# 無ければ真っ白な画面を表示してから電源を切る（電子ペーパーなので
# 電源を切った後も最後の画面が残る）。
# 時計セイバーモード（時計アプリの設定）の間は、電源ボタンが時計の絵になり、
# 触ると電源を切る代わりに時計アプリを起動する（core.start_saver）。
# 一定時間操作が無いときも、オートパワーオフ（autooff.py）がこのボタンと同じ処理（_shutdown）をする。

import M5
import time

from . import core, gfx

W = 540
H = 960
BLACK = 0x000000
WHITE = 0xFFFFFF
GRAY = 0x888888
LIGHT = 0xDDDDDD

HEADER_H = 72
FOOTER_H = 110
COLS = 3
ROWS = 3
PER_PAGE = COLS * ROWS
TILE_W = W // COLS  # 180
GRID_Y = HEADER_H + 8
TILE_H = (H - HEADER_H - FOOTER_H - 16) // ROWS  # 254
ICON = 128

BTN_W = 200
BTN_H = 76
BTN_Y = H - FOOTER_H + (FOOTER_H - BTN_H) // 2
PREV_X = 20
NEXT_X = W - 20 - BTN_W

PWR_W = 64
PWR_H = 52
PWR_X = W - 12 - PWR_W
PWR_Y = (HEADER_H - 3 - PWR_H) // 2
# 「画面をきれいにする」ボタン（電源ボタンの左）。黒→白で塗り直して今のページを描き直す
CLEAN_W = PWR_W
CLEAN_X = PWR_X - 12 - CLEAN_W
SHUTDOWN_IMAGE = core.SD_MOUNT + "/config/shutdown.jpg"
POWER_HOLD_PIN = 2  # M5Paper の電源保持ピン
WAKE_PIN = 38  # ダイヤルの押し込み


def _header(text=None):
    lcd = M5.Lcd
    lcd.fillRect(0, 0, W, HEADER_H, WHITE)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    y = (HEADER_H - 3 - gfx.font_h(f)) // 2
    lcd.drawString(text or "M5 Launcher", 20, y)
    bat = gfx.battery()
    if bat is not None:
        lcd.drawRightString("%d%%" % bat, CLEAN_X - 16, y)
    gfx.clean_button(CLEAN_X, PWR_Y, CLEAN_W, PWR_H)
    _power_button()
    lcd.fillRect(0, HEADER_H - 3, W, 3, BLACK)


_saver = None  # 時計セイバーモードなら True（電源ボタンの代わりに時計を起動する）


def _saver_on():
    global _saver
    if _saver is None:
        _saver = core.saver() is not None
    return _saver


def _power_button(fg=BLACK, bg=WHITE):
    """ヘッダー右端の電源ボタン。フォントに ⏻ が無いので図形で描く。

    時計セイバーモードの間は、時計の絵にする（触ると電源を切る代わりに時計を起動する）。
    """
    lcd = M5.Lcd
    lcd.fillRoundRect(PWR_X, PWR_Y, PWR_W, PWR_H, 12, bg)
    lcd.drawRoundRect(PWR_X, PWR_Y, PWR_W, PWR_H, 12, fg)
    lcd.drawRoundRect(PWR_X + 1, PWR_Y + 1, PWR_W - 2, PWR_H - 2, 11, fg)
    cx = PWR_X + PWR_W // 2
    cy = PWR_Y + PWR_H // 2 + 2
    r = 14
    if _saver_on():
        gfx.clock_glyph(cx, cy - 2, r + 2, 3, fg, bg)
        return
    lcd.fillCircle(cx, cy, r, fg)  # 輪
    lcd.fillCircle(cx, cy, r - 3, bg)
    lcd.fillRect(cx - 6, cy - r - 1, 12, r, bg)  # 輪の上を切り欠く
    lcd.fillRect(cx - 1, cy - r - 4, 3, r + 2, fg)  # 縦棒


def _hit_power(x, y):
    # 小さいボタンなので、ヘッダーの右端は少し広めに反応させる
    return _hit(x, y, PWR_X - 12, 0, W - PWR_X + 12, HEADER_H)


def _hit_clean(x, y):
    return _hit(x, y, CLEAN_X - 8, 0, CLEAN_W + 8, HEADER_H)  # 右は電源ボタンの反応する所まで


def _shutdown(direct=False):
    """終了画面（/config/shutdown.jpg か白い画面）を出してから電源を切る。

    時計セイバーモードで direct なら、再起動せずにセイバーのアプリ（dict）を返す
    （ランチャーの run から呼ぶとき。core.start_saver を参照）。そうでなければ戻らない。

    M5.Power.powerOff() は使わない。あれは最後に「起こす手段なし」の
    ディープスリープに入るため、USB 給電中だとリセットボタン以外で
    戻れなくなる（固まったように見える）。
    """
    import machine

    lcd = M5.Lcd
    print("shutdown: start")
    # 押したことがすぐ分かるよう、まずボタンだけ反転する
    gfx.epd_mode("fastest")
    _power_button(WHITE, BLACK)

    # 時計セイバーモードなら、電源を切る代わりに時計を起動する（direct でなければ戻らない）。
    # 時計が見つからなければ、普通に電源を切る
    if _saver_on():
        app = core.start_saver(direct)
        if app:
            return app
        print("shutdown: saver app not found")

    # ここからは電源を切るだけ。オートパワーオフのタイマーは止める（autooff.py）
    try:
        from . import autooff

        autooff.stop()
    except Exception:  # noqa: BLE001
        pass

    # microSD は画面と同じ SPI バスにあり、startWrite() 中に読むと止まる。
    # 画像は描き始める前に読んでおく。
    try:
        with open(SHUTDOWN_IMAGE, "rb") as f:
            data = f.read()
    except OSError:
        data = None

    gfx.epd_mode("quality")
    # 前の画面（ランチャー）の残像が残らないよう、黒と白で一度ずつ
    # 画面全体を書き換えてから画像を描く。同じ startWrite() の中で
    # 塗ると 1 回の書き換えにまとめられてしまうので、毎回 endWrite() する
    for color in (BLACK, WHITE):
        lcd.startWrite()
        lcd.fillScreen(color)
        lcd.endWrite()
        time.sleep_ms(600)

    lcd.startWrite()
    lcd.fillScreen(WHITE)
    if data:
        try:
            # SD 上のファイルも確実に読めるよう、パスではなく中身を渡す
            lcd.drawImage(data, 0, 0)
        except Exception as e:  # noqa: BLE001  壊れた画像なら白い画面のまま
            print("shutdown:", SHUTDOWN_IMAGE, e)
    data = None
    lcd.endWrite()

    # 書き換えが終わる前に電源を切ると画面が中途半端に残るので待つ
    # （MicroPython からは waitDisplay() が呼べないので、時間で待つ）
    time.sleep_ms(2500)

    # 電源保持ピン（GPIO2）を下げると、電池駆動なら電源が切れる
    print("shutdown: power off")
    from .core import grove_flush

    grove_flush()
    machine.Pin(POWER_HOLD_PIN, machine.Pin.OUT, value=0)
    time.sleep_ms(1000)

    # ここに来たら USB 給電中で電源が切れていない。画面は残したまま眠り、
    # ダイヤルを押したら起きる（起きると再起動してランチャーに戻る）
    print("shutdown: still powered (USB), deep sleep")
    grove_flush()
    import esp32

    esp32.wake_on_ext0(pin=machine.Pin(WAKE_PIN, machine.Pin.IN), level=esp32.WAKEUP_ALL_LOW)
    machine.deepsleep()


def _tile_rect(slot):
    col = slot % COLS
    row = slot // COLS
    return col * TILE_W, GRID_Y + row * TILE_H, TILE_W, TILE_H


def _tile(app, slot, icon):
    lcd = M5.Lcd
    x, y, w, h = _tile_rect(slot)
    lcd.drawRoundRect(x + 8, y + 8, w - 16, h - 16, 16, GRAY)
    gfx.draw_icon(app, x + (w - ICON) // 2, y + 28, ICON, BLACK, WHITE, icon)
    f = gfx.font(gfx.LARGE)
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    lines = gfx.wrap(app["name"], w - 28)
    if len(lines) > 2:
        lines = [lines[0], gfx.fit("".join(lines[1:]), w - 28)]
    ty = y + 28 + ICON + 14
    for line in lines:
        lcd.drawCenterString(line, x + w // 2, ty)
        ty += gfx.font_h(f) + 4


def _button(x, label, left, enabled):
    """ページ切り替えボタン。left なら左向きの三角を文字の左に、そうでなければ右に置く。"""
    lcd = M5.Lcd
    color = BLACK if enabled else LIGHT
    lcd.fillRoundRect(x, BTN_Y, BTN_W, BTN_H, 14, WHITE)
    lcd.drawRoundRect(x, BTN_Y, BTN_W, BTN_H, 14, color)
    lcd.drawRoundRect(x + 1, BTN_Y + 1, BTN_W - 2, BTN_H - 2, 13, color)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(color, WHITE)
    fh = gfx.font_h(f)
    size = fh // 2 + 8  # 三角の大きさは字に合わせる（24 ドットなら 20）
    gap = 10
    total = size + gap + lcd.textWidth(label)
    sx = x + (BTN_W - total) // 2
    cy = BTN_Y + BTN_H // 2
    if left:
        gfx.arrow(sx + size // 2, cy, size, True, color)
        lcd.drawString(label, sx + size + gap, BTN_Y + (BTN_H - fh) // 2)
    else:
        lcd.drawString(label, sx, BTN_Y + (BTN_H - fh) // 2)
        gfx.arrow(x + (BTN_W + total) // 2 - size // 2, cy, size, False, color)


def _page(apps, page, pages):
    lcd = M5.Lcd
    shown = apps[page * PER_PAGE : (page + 1) * PER_PAGE]
    # microSD は画面と同じ SPI バスにあり、startWrite() 中に読むと止まる。
    # アイコンは描き始める前にまとめて読んでおく。
    icons = [gfx.load_icon(app) for app in shown]
    gfx.epd_mode("quality")
    lcd.startWrite()
    lcd.fillScreen(WHITE)
    _header()
    for slot, app in enumerate(shown):
        _tile(app, slot, icons[slot])
    lcd.fillRect(0, H - FOOTER_H, W, 3, BLACK)
    _button(PREV_X, "前へ", True, page > 0)
    _button(NEXT_X, "次へ", False, page < pages - 1)
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    lcd.drawCenterString("%d / %d" % (page + 1, pages), W // 2, BTN_Y + (BTN_H - gfx.font_h(f)) // 2)
    lcd.endWrite()


def _empty(sd_ok):
    lcd = M5.Lcd
    gfx.epd_mode("quality")
    lcd.startWrite()
    lcd.fillScreen(WHITE)
    _header()
    f = gfx.font()
    lcd.setFont(f)
    lcd.setTextColor(BLACK, WHITE)
    lines = ["アプリがありません", ""]
    if not sd_ok:
        lines.append("microSD が読めません")
    lines += ["microSD の /apps にアプリを置いて", "画面を触ると読み直します"]
    y = 300
    for line in lines:
        lcd.drawCenterString(line, W // 2, y)
        y += gfx.font_h(f) + 8
    lcd.endWrite()


def _hit(x, y, rx, ry, rw, rh):
    return rx <= x < rx + rw and ry <= y < ry + rh


def _wait_touch():
    """触って離されたら、触り始めた位置 (x, y) を返す。ダイヤルなら ("btn", n)。"""
    while True:
        M5.update()
        if M5.BtnA.wasPressed():
            return "btn", -1
        if M5.BtnC.wasPressed():
            return "btn", 1
        if M5.Touch.getCount() > 0:
            x = M5.Touch.getX()
            y = M5.Touch.getY()
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(10)
            return x, y
        time.sleep_ms(20)


def _highlight(slot):
    """触ったタイルを反転して、押したことが分かるようにする。"""
    lcd = M5.Lcd
    x, y, w, h = _tile_rect(slot)
    gfx.epd_mode("fastest")
    lcd.fillRoundRect(x + 8, y + 8, w - 16, h - 16, 16, BLACK)
    f = gfx.font(gfx.LARGE)
    lcd.setFont(f)
    lcd.setTextColor(WHITE, BLACK)
    lcd.drawCenterString("起動中…", x + w // 2, y + (h - gfx.font_h(f)) // 2)


def run(apps, dev, sd_ok):
    lcd = M5.Lcd
    if lcd.width() > lcd.height():  # 横向きで始まった場合は縦向きにする
        lcd.setRotation((lcd.getRotation() + 1) % 4)

    if not apps:
        _empty(sd_ok)
        x, y = _wait_touch()
        while x != "btn" and _hit_clean(x, y):
            core.clean_screen(lambda: _empty(sd_ok))
            x, y = _wait_touch()
        if x != "btn" and _hit_power(x, y):
            _shutdown()
        core.home("microSD を読み直します…")

    pages = (len(apps) + PER_PAGE - 1) // PER_PAGE
    page = 0
    last = core.get_last()
    for i, a in enumerate(apps):  # 前回のアプリがあるページから始める
        if a["id"] == last:
            page = i // PER_PAGE
            break
    _page(apps, page, pages)
    print("launcher: page", page + 1, "shown, waiting for touch")

    while True:
        x, y = _wait_touch()
        print("launcher: touch", x, y)
        if x == "btn":
            move = y
        elif _hit_power(x, y):
            app = _shutdown(direct=True)
            if app:
                # 時計セイバーモード: 再起動せずに、続きとして時計を起動する（core.start_saver）
                print("launcher: saver", app["id"])
                app["resume"] = True
                return app
            move = 0
        elif _hit_clean(x, y):
            core.clean_screen(lambda: _page(apps, page, pages))
            move = 0
        elif _hit(x, y, PREV_X, BTN_Y, BTN_W, BTN_H):
            move = -1
        elif _hit(x, y, NEXT_X, BTN_Y, BTN_W, BTN_H):
            move = 1
        else:
            move = 0
            for slot in range(PER_PAGE):
                i = page * PER_PAGE + slot
                if i < len(apps) and _hit(x, y, *_tile_rect(slot)):
                    _highlight(slot)
                    print("launcher: launch", apps[i]["id"])
                    return apps[i]
        if move and 0 <= page + move < pages:
            page += move
            _page(apps, page, pages)
