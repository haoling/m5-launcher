# Grove ログ: Grove（Port A）でつないだもう 1 台の端末のログを受けて画面に流す（受ける側）
#
# 送る側は launcher/grovelog.py（本体情報アプリの「Grove ログ」のページで送信をオンにする）。
# Grove ケーブルは 4 本ともそのままつないでよい:
#   - こちらは黄の線で受けるだけで、白の線には何も出さない（電源の切れた相手へ電気を送らないため）
#   - Grove の 5V は出さない（相手も出さないので、赤の線には何も流れない）
#
# 記録: 受けたログは microSD の /sd/grovelog.txt にも、こちらの時刻をつけて書き足す
# （256KB を超えたら grovelog.old.txt に移して新しく始める）。起動するたびに区切りの行を入れる。
# 見出しの「記録」ボタンで、記録する / しないを切り替える（/sd/config/grovelog.json に残る）。
# microSD が無ければ記録しない。
#
# 起動するたびに、まずつなぎ方と注意の画面（launcher/groveguide.py）を出し、「受信を始める」を
# 触ってから受け始める。この画面を出す前に Grove の 5V を止めるので、そのまま電圧を測れる。
#
# 操作:
#   Core2: A 上へ / C 下へ（いちばん下まで行くと、また新しい行を追いかける）/ B 画面を消す
#   Paper: ダイヤル上 上へ / 下 下へ / 押し込み 画面を消す
#   画面右上の「記録」を触ると記録する / しないを切り替え、「終了」でランチャーへ戻る
#   （Core2 は B の長押しでも戻る）。戻る前に「ケーブルを抜いてから」の確認を出す
#   （ランチャーに戻ると、この端末の Port A に 5V が出るため）
#   Paper は「記録」の左のキラキラのボタンで画面をきれいにする（塗り直して描き直す。受けた行はそのまま）

import machine
import os
import time

import M5
import launcher
from launcher import gfx

try:
    from launcher import grovelog, groveguide
except ImportError:  # 古いランチャー
    from launcher.console import Console

    _c = Console(title="Grove ログ")
    _c.print("ランチャーが古いため使えません。")
    _c.print("Pages の「ランチャーを更新」で")
    _c.print("新しくしてください。")
    _c.print("")
    _c.print("押す/触るとランチャーへ戻ります")
    _c.wait_input()
    raise SystemExit

LOG_PATH = "/sd/grovelog.txt"
OLD_PATH = "/sd/grovelog.old.txt"
LOG_MAX = 256 * 1024
CONF_PATH = "/sd/config/grovelog.json"
KEEP_ROWS = 400  # 画面の行（折り返した後）を何行まで覚えておくか
PARTIAL_MS = 500  # 改行が来ないまま、この間何も来なければその行を出す

dev = launcher.device()
lcd = M5.Lcd
PAPER = gfx.is_epd()
W = lcd.width()
H = lcd.height()
FG = 0x000000 if PAPER else 0xFFFFFF
BG = 0xFFFFFF if PAPER else 0x000000
DIM = 0x808080
FONT = gfx.font()
lcd.setFont(FONT)
LINE_H = gfx.font_h(FONT) + 2
MARGIN = 8 if PAPER else 2
HEAD_FONT = gfx.font(gfx.LARGE)
# Paper は見出しに「画面をきれいにする」ボタンを置くので、押しやすい高さにする
HEAD_H = 56 if PAPER else gfx.font_h(HEAD_FONT) + 6
HEAD_TY = (HEAD_H - gfx.font_h(HEAD_FONT)) // 2  # 見出しの字の上端
QUIT_W = 80 if PAPER else 48  # 「終了」ボタンの幅
REC_W = 112 if PAPER else 64  # 「記録」ボタンの幅
CLEAN_W = gfx.CLEAN_W if PAPER else 0  # 「画面をきれいにする」ボタンの幅（Paper だけ）
CLEAN_X = W - QUIT_W - REC_W - CLEAN_W - 8  # その左端（「記録」の左）
ROWS = max(1, (H - HEAD_H - 2) // LINE_H)
# 画面を描き直す最短の間隔（電子ペーパーは書き換えが遅いので、まとめて描く）
REDRAW_MS = 1500 if PAPER else 80


def utc_offset():
    try:
        import json

        with open("/sd/config/launcher.json") as f:
            return int(json.load(f).get("utc_offset", 9) * 3600)
    except Exception:  # noqa: BLE001
        return 9 * 3600


# ---------------------------------------------------------------- 受信

pins = grovelog.PINS.get(dev)
if pins is None:
    raise RuntimeError("この端末には対応していません: " + dev)
grovelog.stop()  # ランチャーが送る側として始めていたらやめる（同じ口を使うため）
grovelog.ext_power_off()
# 起動するたびに、つなぎ方と「つなぐ前に 5V と GND の間を測る」注意を出す（5V は止めてから）
if not groveguide.confirm_receive(
    dev,
    "Grove ログ: つなぐ前に",
    "ダイヤル押し込みで戻る" if PAPER else "B 戻る / ボタンを触ると受信を始める",
):
    raise SystemExit
lcd.setFont(FONT)
yellow, white = pins
# 送る側は反転して送る（何も送っていない間の黄の線は 0V。launcher/grovelog.py を参照）
uart = machine.UART(
    grovelog.UART_ID, baudrate=grovelog.BAUD, rx=yellow, tx=white, rxbuf=4096, invert=machine.UART.INV_RX
)
# 白の線には何も出さない。UART の送信をピンから外し、ただの入力にして 0V 側に寄せる
machine.Pin(white, machine.Pin.IN, machine.Pin.PULL_DOWN)
# 黄の線も、UART が掛けた 3.3V への引き上げをやめて 0V 側に寄せる。相手の電源が切れていても
# 「何も送っていない」と読め、こちらから相手へ電気を送らない
machine.Pin(yellow, pull=machine.Pin.PULL_DOWN)


def utf8(raw):
    """UTF-8 として読む。壊れたバイトだけを ? にし、ほかの字（日本語も）はそのまま残す。"""
    try:
        return raw.decode()
    except Exception:  # noqa: BLE001
        pass
    out = []
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b < 0x80:
            out.append(chr(b))
            i += 1
            continue
        size = 2 if 0xC2 <= b <= 0xDF else 3 if 0xE0 <= b <= 0xEF else 4 if 0xF0 <= b <= 0xF4 else 0
        seq = raw[i : i + size]
        if size and len(seq) == size and all(0x80 <= c <= 0xBF for c in seq[1:]):
            try:
                out.append(seq.decode())
                i += size
                continue
            except Exception:  # noqa: BLE001
                pass
        out.append("?")
        i += 1
    return "".join(out)


def clean(raw):
    """受けたバイト列を表示できる文字列にする。壊れた字（雑音など）は ? にする。

    0xFF は送る側が区切りを取り直すために送る読み捨てのバイト（launcher/grovelog.py）なので捨てる。
    """
    s = utf8(raw.replace(b"\xff", b""))
    out = []
    esc = False
    for ch in s:
        o = ord(ch)
        if esc:  # 端末の色などの指定（ESC [ ... 英字）は捨てる
            if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
                esc = False
            continue
        if o == 27:
            esc = True
        elif ch == "\t":
            out.append("  ")
        elif o >= 32 and o != 127:
            out.append(ch)
    return "".join(out)


# ---------------------------------------------------------------- 保存

tz = utc_offset()
pending_file = []


def sd_ok():
    try:
        os.stat("/sd")
        return True
    except OSError:
        return False


def load_record():
    """記録するか（/sd/config/grovelog.json の "record"、既定は記録する）。"""
    try:
        import json

        with open(CONF_PATH) as f:
            return json.load(f).get("record", True) is not False
    except Exception:  # noqa: BLE001
        return True


def save_record(on):
    try:
        try:
            os.mkdir("/sd/config")
        except OSError:
            pass
        with open(CONF_PATH, "w") as f:
            f.write('{"record": %s}\n' % ("true" if on else "false"))
    except OSError as e:
        print("grovelog: conf:", e)


HAS_SD = sd_ok()
record = HAS_SD and load_record()


def save():
    if not pending_file:
        return
    try:
        try:
            if os.stat(LOG_PATH)[6] > LOG_MAX:
                try:
                    os.remove(OLD_PATH)
                except OSError:
                    pass
                os.rename(LOG_PATH, OLD_PATH)
        except OSError:
            pass
        with open(LOG_PATH, "a") as f:
            f.write("".join(pending_file))
    except OSError as e:
        print("grovelog: save:", e)
    pending_file.clear()


def mark(text):
    """記録に区切りの行を入れる（起動したとき・記録を始めたとき）。"""
    t = time.gmtime(time.time() + tz)
    pending_file.append("==== %s %04d-%02d-%02d %02d:%02d:%02d ====\n" % ((text,) + t[:6]))


def stamp():
    t = time.gmtime(time.time() + tz)
    return "%02d:%02d:%02d " % (t[3], t[4], t[5])


# ---------------------------------------------------------------- 画面

rows = []  # 折り返した後の行
top = 0  # 画面のいちばん上に出している行（追いかけているときは末尾に合わせる）
follow = True
count = 0  # 受けた行の数
dirty = True
last_draw = 0
last_rx = time.ticks_ms()


def add_line(text):
    global count, top, dirty, rows
    count += 1
    if record:
        pending_file.append(stamp() + text + "\n")
    lcd.setFont(FONT)
    rows.extend(gfx.wrap(text, W - MARGIN * 2) if text else [""])
    drop = len(rows) - KEEP_ROWS
    if drop > 0:
        rows = rows[drop:]
        top = max(0, top - drop)
    dirty = True


def add_raw(raw):
    """受けた 1 行を出す。中身が壊れた字だけ（相手の電源が入った・切れたときの雑音）なら捨てる。"""
    text = clean(raw)
    if text or not raw.replace(b"\xff", b"").strip(b"\r"):
        add_line(text)


def bottom_top():
    return max(0, len(rows) - ROWS)


def draw():
    global last_draw, dirty, top
    if follow:
        top = bottom_top()
    gfx.epd_mode("fast")
    # 見出し: 状態と行数、右に「終了」
    lcd.fillRect(0, 0, W, HEAD_H, FG)
    lcd.setFont(HEAD_FONT)
    lcd.setTextColor(BG, FG)
    state = "受信中" if follow else "見返し中"
    head = ("Grove ログ  " if PAPER else "") + "%s %d行" % (state, count)
    lcd.drawString(gfx.fit(head, W - QUIT_W - REC_W - (CLEAN_W + 8 if PAPER else 0) - 8), 4, HEAD_TY)
    # 「記録」ボタン（記録中は色を返して目立たせる）
    rx = W - QUIT_W - REC_W
    if record:
        lcd.fillRect(rx, 2, REC_W - 4, HEAD_H - 4, BG)
        lcd.setTextColor(FG, BG)
        lcd.drawCenterString("記録中", rx + (REC_W - 4) // 2, HEAD_TY)
    else:
        lcd.drawRect(rx, 2, REC_W - 4, HEAD_H - 4, BG)
        lcd.setTextColor(BG, FG)
        lcd.drawCenterString("記録なし" if HAS_SD else "SDなし", rx + (REC_W - 4) // 2, HEAD_TY)
    lcd.setTextColor(BG, FG)
    lcd.drawRect(W - QUIT_W, 2, QUIT_W - 2, HEAD_H - 4, BG)
    lcd.drawCenterString("終了", W - QUIT_W // 2 - 1, HEAD_TY)
    if PAPER:
        # 「画面をきれいにする」ボタン（見出しのほかのボタンに合わせて、黒地に白で描く）
        gfx.clean_button(CLEAN_X, 2, CLEAN_W, HEAD_H - 4, BG, FG)
    # 本文
    lcd.fillRect(0, HEAD_H, W, H - HEAD_H, BG)
    lcd.setFont(FONT)
    lcd.setTextColor(FG, BG)
    if not rows:
        lcd.setTextColor(DIM, BG)
        lcd.drawString("Port A の黄の線で 115200bps を待っています", MARGIN, HEAD_H + 2)
    for i, s in enumerate(rows[top : top + ROWS]):
        lcd.drawString(s, MARGIN, HEAD_H + 2 + i * LINE_H)
    last_draw = time.ticks_ms()
    dirty = False


def scroll(n):
    global top, follow, dirty
    if follow:
        top = bottom_top()
    top = max(0, min(bottom_top(), top + n))
    follow = top >= bottom_top()
    dirty = True


def clear():
    global top, follow, dirty
    rows.clear()
    top = 0
    follow = True
    dirty = True


def touched():
    """見出しのボタンを触ったら "quit" / "rec" / "clean"（Paper だけ）、それ以外は None。"""
    if M5.Touch.getCount() <= 0:
        return None
    x = M5.Touch.getX()
    y = M5.Touch.getY()
    while M5.Touch.getCount() > 0:
        M5.update()
        time.sleep_ms(10)
    if y >= HEAD_H + 8:
        return None
    if x >= W - QUIT_W - 2:
        return "quit"
    if x >= W - QUIT_W - REC_W - 4:
        return "rec"
    if PAPER and x >= CLEAN_X - 2:
        return "clean"
    return None


def toggle_record():
    global record, dirty
    if not HAS_SD:
        return
    record = not record
    save_record(record)
    if record:
        mark("記録を始めた")
    else:
        mark("記録をやめた")  # やめる前の最後の 1 行として残す
        save()
    dirty = True


# ---------------------------------------------------------------- 本体

buf = b""
if record:
    mark("受信アプリを起動")
draw()
last_save = time.ticks_ms()
page = max(1, ROWS - 1)
step = page if PAPER else max(1, ROWS // 2)

def pump():
    """UART に来た分を読んで行にする（画面は描かない）。"""
    global buf, last_rx
    n = uart.any()
    if n:
        buf += uart.read(n) or b""
        last_rx = time.ticks_ms()
        while True:
            i = buf.find(b"\n")
            if i < 0:
                break
            line = buf[:i]
            buf = buf[i + 1 :]
            add_raw(line)
        if len(buf) > 1024:  # 改行の来ない長い行は区切って出す
            add_raw(buf)
            buf = b""
    elif buf and time.ticks_diff(time.ticks_ms(), last_rx) > PARTIAL_MS:
        add_raw(buf)
        buf = b""


def save_now():
    global last_save
    now = time.ticks_ms()
    # microSD への書き込みは 1 秒ごとにまとめる（画面と同じ SPI バスなので、描いている最中には書かない）
    if pending_file and time.ticks_diff(now, last_save) >= 1000:
        save()
        last_save = now


def confirm_quit():
    """「ケーブルを抜いてから終了」の確認。終了するなら True、受信に戻るなら False。

    ランチャーに戻ると再起動し、この端末の Port A に 5V が出る（受信アプリの中だけで止めているため）。
    つないだままだと、その 5V が相手へ流れ込む。確認している間も受信と記録は続ける。
    """
    gfx.epd_mode("quality" if PAPER else "fast")
    lcd.fillScreen(BG)
    lcd.fillRect(0, 0, W, HEAD_H, FG)
    lcd.setFont(HEAD_FONT)
    lcd.setTextColor(BG, FG)
    lcd.drawString("Grove ログ: 終了する前に", 4, HEAD_TY)
    m = 16 if PAPER else 6
    warn_bg = 0x000000 if PAPER else 0xC00000
    lcd.setFont(FONT)
    msg = (
        "ケーブルを抜いてから終了してください。"
        "ランチャーに戻ると、この端末の Port A に 5V が出ます。"
        "つないだままだと、その 5V が相手の端末へ流れ込むおそれがあります。"
    )
    rows = gfx.wrap(msg, W - 4 * m)
    box_h = len(rows) * LINE_H + 2 * m
    y = HEAD_H + m
    lcd.fillRoundRect(m, y, W - 2 * m, box_h, 6, warn_bg)
    lcd.setTextColor(0xFFFFFF, warn_bg)
    for k, r in enumerate(rows):
        lcd.drawString(r, 2 * m, y + m + k * LINE_H)
    # ボタン 2 つ（下: 抜いた・終了する / 上: 受信に戻る）
    bh = 80 if PAPER else 36
    gap = 16 if PAPER else 8
    by2 = H - m - bh
    by1 = by2 - gap - bh
    lcd.setFont(HEAD_FONT)
    lcd.fillRoundRect(m, by1, W - 2 * m, bh, 8, BG)
    lcd.drawRoundRect(m, by1, W - 2 * m, bh, 8, FG)
    lcd.drawRoundRect(m + 1, by1 + 1, W - 2 * m - 2, bh - 2, 8, FG)
    lcd.setTextColor(FG, BG)
    lcd.drawCenterString("受信に戻る", W // 2, by1 + (bh - gfx.font_h(HEAD_FONT)) // 2)
    lcd.fillRoundRect(m, by2, W - 2 * m, bh, 8, FG)
    lcd.setTextColor(BG, FG)
    lcd.drawCenterString("抜いた・終了する", W // 2, by2 + (bh - gfx.font_h(HEAD_FONT)) // 2)

    while M5.Touch.getCount() > 0:
        M5.update()
        time.sleep_ms(10)
    result = None
    while result is None:
        M5.update()
        pump()
        save_now()
        if not PAPER and M5.BtnB.wasPressed():
            result = False
        elif M5.Touch.getCount() > 0:
            x = M5.Touch.getX()
            ty = M5.Touch.getY()
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(10)
            if m <= x < W - m:
                if by2 <= ty < by2 + bh:
                    result = True
                elif by1 <= ty < by1 + bh:
                    result = False
        time.sleep_ms(5)
    if not result:
        lcd.fillScreen(BG)
        draw()
    return result


while True:
    M5.update()
    pump()

    quit_req = False
    if M5.BtnA.wasPressed():
        scroll(-step)
    elif M5.BtnC.wasPressed():
        scroll(step)
    elif PAPER:
        if M5.BtnB.wasPressed():
            clear()
    elif M5.BtnB.wasHold():
        quit_req = True
    elif M5.BtnB.wasClicked():
        clear()
    t = touched()
    if t == "quit":
        quit_req = True
    if t == "rec":
        toggle_record()
    if t == "clean":
        # 受けた行はそのまま、塗り直して描き直す（その間に届いた分は UART の受け箱にたまる）
        launcher.clean_screen(draw)
    if quit_req and confirm_quit():
        break

    now = time.ticks_ms()
    if dirty and time.ticks_diff(now, last_draw) >= REDRAW_MS:
        draw()
    save_now()
    time.sleep_ms(5)

save()
uart.deinit()
