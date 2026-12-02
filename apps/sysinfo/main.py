# 本体情報: 本体・電池・メモリ・保存領域・ソフトの情報を表示する
#
# 1 画面に収まらないとき（Core2）はページに分ける。最後のページは「Grove ログ」（launcher/groveguide.py）で、
# Grove（Port A）へのログ送信をオン / オフする。
#   Core2: A 前のページ / C 次のページ / B ランチャーへ。画面を触ると次へ
#   Paper: ダイヤル上 前 / 下 次 / 押し込み ランチャーへ。画面を触ると次へ
#   Grove ログのページでは、画面を触っても次へ進まない（切り替えボタンだけ反応する）
#   Paper は右下のキラキラのボタンで画面をきれいにする（塗り直して今のページを描き直す。
#   Grove ログのページはランチャーの画面なので付かない）

import esp32
import gc
import machine
import os
import sys
import time

import M5
import launcher
from launcher.console import Console

TITLE = "本体情報"


def kb(n):
    return "%d KB" % (n // 1024)


def size_text(n):
    """バイト数を KB / MB / GB の見やすい単位にする。"""
    if n >= 10 * 1024**3:
        return "%d GB" % (n // 1024**3)
    if n >= 1024**3:
        return "%.1f GB" % (n / 1024**3)
    if n >= 10 * 1024**2:
        return "%d MB" % (n // 1024**2)
    if n >= 1024**2:
        return "%.1f MB" % (n / 1024**2)
    return kb(n)


def free_of(path):
    """(空き, 全体) をバイトで返す。無ければ None。"""
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    return st[0] * st[3], st[0] * st[2]


# ---------------------------------------------------------------- 集める

lines = []


def section(name):
    if lines:
        lines.append("")
    lines.append("【" + name + "】")


def show(label, value):
    lines.append(label + ": " + str(value))


def safe(label, fn):
    """値を取れたときだけ出す（機種やファームの版によって無いものがある）。"""
    try:
        v = fn()
    except Exception:  # noqa: BLE001
        return
    if v is not None:
        show(label, v)


# メモリは、ほかのものを読み込む前に測る
gc.collect()
mp_free = gc.mem_free()
mp_used = gc.mem_alloc()

section("本体")
show("機種", {"core2": "M5Core2", "paper": "M5Paper"}.get(launcher.device(), launcher.device()))
safe("チップ", lambda: os.uname().machine)
safe("CPU", lambda: "%d MHz" % (machine.freq() // 1000000))


def _mac():
    import binascii

    return binascii.hexlify(machine.unique_id(), ":").decode().upper()


safe("MAC", _mac)


def _utc_offset():
    """/sd/config/launcher.json の "utc_offset"（UTC からの時差、時間）。省略時は日本の 9。"""
    import json

    try:
        with open("/sd/config/launcher.json") as f:
            return float(json.load(f).get("utc_offset", 9))
    except (OSError, ValueError, TypeError, AttributeError):
        return 9


def _local(secs):
    t = time.gmtime(secs + int(_utc_offset() * 3600))
    return "%04d-%02d-%02d %02d:%02d" % t[:5]


def _clock():
    if time.gmtime()[0] < 2024:
        return "未設定（アプリ同期で合わせます）"
    return _local(time.time())


def _clock_set():
    buf = bytearray(16)
    try:
        n = esp32.NVS("m5launcher").get_blob("clock", buf)
    except OSError:
        return "まだ"
    return _local(int(buf[:n].decode()))


safe("時刻", _clock)
safe("時刻合わせ", _clock_set)

section("電池")
safe("残量", lambda: "%d%%" % M5.Power.getBatteryLevel())


def _volt(mv):
    return "%.2f V" % (mv / 1000) if mv > 0 else None


safe("電圧", lambda: _volt(M5.Power.getBatteryVoltage()))
safe("充電", lambda: "充電中" if M5.Power.isCharging() else "していない")
safe("USB", lambda: _volt(M5.Power.getVBUSVoltage()))

section("メモリ")
show("MicroPython", "%s 空き / %s" % (kb(mp_free), kb(mp_free + mp_used)))


def _heaps():
    # 1 MB を超える領域を PSRAM、それ以外を内部 RAM とみなす
    internal = [0, 0]
    psram = [0, 0]
    for h in esp32.idf_heap_info(esp32.HEAP_DATA):
        dst = psram if h[0] > 1024 * 1024 else internal
        dst[0] += h[1]
        dst[1] += h[0]
    return internal, psram


try:
    _in, _ps = _heaps()
    show("内部RAM", "%s 空き / %s" % (kb(_in[0]), kb(_in[1])))
    if _ps[1]:
        show("PSRAM", "%s 空き / %s" % (kb(_ps[0]), kb(_ps[1])))
        lines.append("  ※MicroPython の分もここから取る")
    else:
        show("PSRAM", "なし")
except Exception:  # noqa: BLE001
    pass

section("保存領域")


def _flash_size():
    import esp

    return size_text(esp.flash_size())


safe("フラッシュ", _flash_size)
for label, path in (("/flash", "/flash"), ("microSD", "/sd")):
    r = free_of(path)
    if r:
        show(label, "%s 空き / %s" % (size_text(r[0]), size_text(r[1])))
    else:
        show(label, "なし")


def _app_ids():
    ids = set()
    for base in ("/flash/apps", "/sd/apps"):
        try:
            for name in os.listdir(base):
                if not name.startswith("."):
                    ids.add(name)
        except OSError:
            pass
    return len(ids)


safe("アプリ", lambda: "%d 個" % _app_ids())

section("ソフト")
show("MicroPython", sys.version)
safe("ファーム", lambda: esp32.firmware_info()[3])


def _wifi():
    import json

    with open("/sd/config/wifi.json") as f:
        conf = json.load(f)
    nets = conf if isinstance(conf, list) else conf.get("networks") or [conf]
    names = [n.get("ssid") for n in nets if isinstance(n, dict) and n.get("ssid")]
    return ", ".join(names) or None


safe("Wi-Fi 設定", _wifi)


def _last_error():
    with open("/sd/launcher_error.txt") as f:
        text = f.read()
    rows = [r for r in text.split("\n") if r.strip()]
    if not rows:
        return None
    # 1 行目がアプリの id、最後の行が例外の中身
    return rows[0] + " / " + rows[-1].strip()


safe("最後のエラー", _last_error)


def _grove_log():
    from launcher import grovelog

    return "送る（Port A）" if grovelog.enabled() else "送らない"


try:
    import launcher.groveguide  # noqa: F401
    HAS_GROVE = True
except ImportError:  # 古いランチャー
    HAS_GROVE = False
show("Grove ログ", _grove_log() if HAS_GROVE else "ランチャーを更新すると使えます")


# ---------------------------------------------------------------- 表示


def _touching():
    try:
        return M5.Touch.getCount() > 0
    except Exception:  # noqa: BLE001
        return False


def wait_key():
    """-1 前へ / 1 次へ / 0 戻る / "touch" 画面を触った / "clean" 「画面をきれいにする」ボタンを触った。"""
    while _touching():
        M5.update()
        time.sleep_ms(20)
    while True:
        M5.update()
        if M5.BtnA.wasPressed():
            return -1
        if M5.BtnC.wasPressed():
            return 1
        if M5.BtnB.wasPressed():
            return 0
        if _touching():
            if PAPER and _on_clean(M5.Touch.getX(), M5.Touch.getY()):
                return "clean"
            return "touch"
        time.sleep_ms(20)


def paginate(con):
    """Console の幅で折り返した行を、1 ページの行数ごとに分ける。"""
    from launcher import gfx

    M5.Lcd.setFont(con.font)
    wrapped = []
    for line in lines:
        wrapped.extend(gfx.wrap(line, con.w - con.margin * 2))
    per = max(1, con.rows - 2)  # 下の 2 行は案内に使う
    pages = []
    while wrapped:
        page = wrapped[:per]
        wrapped = wrapped[per:]
        # 見出しがページの最後に来たら、次のページへ送る
        if wrapped and page[-1].startswith("【"):
            wrapped.insert(0, page.pop())
        # ページの終わりと始まりの空行は詰める
        while page and not page[-1]:
            page.pop()
        while wrapped and not wrapped[0]:
            wrapped.pop(0)
        pages.append(page)
    return pages or [[]]


con = Console(title=TITLE)
pages = paginate(con)
total = len(pages) + (1 if HAS_GROVE else 0)
GROVE = len(pages)  # Grove ログのページの番号（最後）
PAPER = launcher.device() == "paper"
HINT = "ダイヤル上下でページ / 押し込みで戻る" if PAPER else "A 前 / C 次 / B 戻る"
# Paper だけ、右下（案内の行の右）に「画面をきれいにする」ボタンを置く。
# 本文は下の 2 行（空行と案内）を空けてあるので、その高さに収める
if PAPER:
    from launcher import gfx

    CLEAN = (con.w - gfx.CLEAN_W - 8, con.h - 56 - 4, gfx.CLEAN_W, 56)


def _on_clean(x, y):
    cx, cy, cw, ch = CLEAN
    return cx <= x < cx + cw and cy <= y < cy + ch


def draw_page(n, title):
    """本体情報の 1 ページ（Grove ログのページ以外）を画面全体に描く。"""
    con = Console(title=title)
    for line in pages[n]:
        con.print(line)
    con.print("")
    if total == 1:
        con.print("押す/触るとランチャーへ戻ります")
    else:
        con.print(HINT + ("" if PAPER else "（触ると次へ）"))
    if PAPER:
        lcd = M5.Lcd
        lcd.startWrite()
        try:
            gfx.clean_button(*CLEAN)
        finally:
            lcd.endWrite()


n = 0
while True:
    title = TITLE + (" %d/%d" % (n + 1, total) if total > 1 else "")
    if n == GROVE:
        from launcher import groveguide

        hint = HINT + (" / ボタンを触って切替" if not PAPER else "")
        k = groveguide.switch_page(launcher.device(), title + " Grove ログ", hint)
        if k == 0:
            break
        n = (n + k) % total
        continue
    draw_page(n, title)
    k = wait_key()
    while k == "clean":  # ページはそのまま、塗り直して描き直す
        launcher.clean_screen(lambda: draw_page(n, title))
        k = wait_key()
    if total == 1 or k == 0:
        break
    if k == "touch":
        if n == total - 1:
            break
        n += 1
    else:
        n = (n + k) % total
