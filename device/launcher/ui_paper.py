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

import M5
import time

from . import core, gfx
from .nap import nap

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


def _saver_on():
    return gfx.saver_on()


def _power_button(fg=BLACK, bg=WHITE):
    """ヘッダー右端の電源ボタン（時計セイバーモードの間は時計の絵。gfx.power_button）。"""
    gfx.power_button(PWR_X, PWR_Y, PWR_W, PWR_H, fg, bg)


def _hit_power(x, y):
    # 小さいボタンなので、ヘッダーの右端は少し広めに反応させる
    return _hit(x, y, PWR_X - 12, 0, W - PWR_X + 12, HEADER_H)


def _hit_clean(x, y):
    return _hit(x, y, CLEAN_X - 8, 0, CLEAN_W + 8, HEADER_H)  # 右は電源ボタンの反応する所まで


def _shutdown(direct=False, rect=None):
    """終了画面（/config/shutdown.jpg か白い画面）を出してから電源を切る。

    rect はアプリの画面から呼ぶときの電源ボタンの位置 (x, y, w, h)（押したことが分かるよう反転する）。
    省略するとランチャーのヘッダーの電源ボタン。

    時計セイバーモードで direct なら、再起動せずにセイバーのアプリ（dict）を返す
    （ランチャーの run から呼ぶとき。core.start_saver を参照）。アプリの中から呼ばれたら
    core.SaverStart を投げて launch まで抜ける（再起動しない）。そうでなければ戻らない。

    M5.Power.powerOff() は使わない。あれは最後に「起こす手段なし」の
    ディープスリープに入るため、USB 給電中だとリセットボタン以外で
    戻れなくなる（固まったように見える）。
    """
    import machine

    lcd = M5.Lcd
    print("shutdown: start")
    # 押したことがすぐ分かるよう、まずボタンだけ反転する
    gfx.epd_mode("fastest")
    if rect:
        gfx.power_button(*rect, fg=WHITE, bg=BLACK)
    else:
        _power_button(WHITE, BLACK)

    # 時計セイバーモードなら、電源を切る代わりに時計を起動する（direct でなければ戻らない）。
    # 時計が見つからなければ、普通に電源を切る
    if _saver_on():
        # アプリの中からは再起動せず、SaverStart で launch まで抜けて起動する（core.launch）
        in_app = core.in_app()
        app = core.start_saver(direct or in_app)
        if app:
            if in_app and not direct:
                raise core.SaverStart(app)
            return app
        print("shutdown: saver app not found")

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


# タイルの中身（アイコンと名前）。タイルの左上から (BODY_X, BODY_Y) の位置に、BODY_W 幅で描く
BODY_X = 14
BODY_Y = 28
BODY_W = TILE_W - 28  # 152

# 描いたタイルの中身を、アプリごとにキャンバス（PSRAM）に取っておく（_body_canvas）。
# 1 ページを描くのに約 0.8 秒かかり、その大半がアイコン（PNG）の展開と名前の文字だったため、
# 一度描いたものは送るだけにする。ページを見ている間に、ほかのページの分も作っておく（_prefetch）。
# アプリを起動するときに捨てる（_drop_cache）。
_cache = {}
CACHE_KEEP = 512 * 1024  # PSRAM の空きがこれより少なくなるなら、取っておかない


def _body_h():
    return ICON + 14 + 2 * (gfx.font_h(gfx.font(gfx.LARGE)) + 4)


def _draw_body(g, app, x0, y0, icon):
    """タイルの中身を g（画面かキャンバス）の (x0, y0) から描く。"""
    gfx.draw_icon(app, x0 + (BODY_W - ICON) // 2, y0, ICON, BLACK, WHITE, icon, lcd=g)
    f = gfx.font(gfx.LARGE)
    g.setFont(f)
    g.setTextColor(BLACK, WHITE)
    lines = gfx.wrap(app["name"], BODY_W, lcd=g)
    if len(lines) > 2:
        lines = [lines[0], gfx.fit("".join(lines[1:]), BODY_W, lcd=g)]
    ty = y0 + ICON + 14
    for line in lines:
        g.drawCenterString(line, x0 + BODY_W // 2, ty)
        ty += gfx.font_h(f) + 4


def _psram_free(size):
    """size バイトのキャンバスを作っても、PSRAM に CACHE_KEEP 以上残るなら True。"""
    try:
        import esp32

        largest = max(h[2] for h in esp32.idf_heap_info(esp32.HEAP_DATA))
    except Exception:  # noqa: BLE001  調べられなければ取っておかない
        return False
    return largest >= size + CACHE_KEEP


def _body_canvas(app, icon=False):
    """app のタイルの中身を描いたキャンバスを返す。作れなければ None（画面に直接描く）。

    microSD は画面と同じ SPI バスにあるので、画面の startWrite() の外で呼ぶこと。
    """
    c = _cache.get(app["id"])
    if c is not None:
        return c or None
    h = _body_h()
    if not _psram_free(BODY_W * h * 2):
        print("launcher: tile cache full at", len(_cache))
        _cache[app["id"]] = False  # 何度も試さない
        return None
    try:
        c = M5.Lcd.newCanvas(BODY_W, h, 16, True)
        if not c or c.width() != BODY_W:
            raise MemoryError
    except Exception as e:  # noqa: BLE001
        print("launcher: tile cache off:", e)
        _cache[app["id"]] = False  # 何度も試さない
        return None
    if icon is False:
        icon = gfx.load_icon(app)
    c.fillScreen(WHITE)
    _draw_body(c, app, 0, 0, icon)
    _cache[app["id"]] = c
    return c


def _drop_cache():
    for c in _cache.values():
        if c:
            try:
                c.delete()
            except Exception:  # noqa: BLE001
                pass
    _cache.clear()


def _warm_step():
    from . import warm

    return warm.step()


def _prefetch(apps, page):
    """まだ取っておいていないタイルを 1 つ作る。作るものが無ければ False。今のページに近い順。"""
    # 隣のページから。今のページ（もう画面に出ている）は最後
    order = sorted(range(len(apps)), key=lambda i: abs(i // PER_PAGE - page) or 99)
    for i in order:
        if apps[i]["id"] not in _cache:
            _body_canvas(apps[i])
            return True
    return False


def _tile(app, slot, icon):
    lcd = M5.Lcd
    x, y, w, h = _tile_rect(slot)
    lcd.drawRoundRect(x + 8, y + 8, w - 16, h - 16, 16, GRAY)
    c = _cache.get(app["id"])
    if c:
        c.push(x + BODY_X, y + BODY_Y)
    else:
        _draw_body(lcd, app, x + BODY_X, y + BODY_Y, icon)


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
    # アイコンは描き始める前にまとめて読んでおく（キャンバスに取ってあるものは読まない）。
    icons = [None if _cache.get(app["id"]) else gfx.load_icon(app) for app in shown]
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


def _wait_touch(idle=None):
    """触って離されたら、触り始めた位置 (x, y) を返す。ダイヤルなら ("btn", n)。

    idle を渡すと、触られていない間に少しずつ呼ぶ（False を返したら、もう呼ばない）。
    """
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
        if idle is not None:
            if not idle():
                idle = None
            continue
        # 先読み（idle）が済んだら、触られるまで light sleep で眠って待つ（launcher/nap.py）
        nap(20)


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
    core.mark("page sent")
    print("launcher: page", page + 1, "shown, waiting for touch")
    from . import warm

    # 触られるのを待つ間に、時計セイバーモードのアプリ（時計）が次に使うファイルを読んでおく（warm.py）
    warm.plan(core.saver())
    try:
        return _loop(apps, page, pages)
    finally:
        warm.stop()
        _drop_cache()  # アプリに PSRAM を返す（warm に読み終えたものは残す）


def _loop(apps, page, pages):
    while True:
        # 時計の先読み（warm）を先に済ませる。すぐアプリを開いて時計セイバーで戻ったときにも間に合うように
        x, y = _wait_touch(lambda: _warm_step() or _prefetch(apps, page))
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
