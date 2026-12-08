# M5Paper のランチャーの 1 ページを描くのに、どこで時間がかかっているかを測る。
#
#   mpremote connect <ポート> run tools/paper_page_profile.py
#
# 動いているランチャーを止めて、ランチャーの _page() と同じものを部品ごとに時間を測りながら描く。
# 続けて、同じものを画面ではなくキャンバス（PSRAM 上の仮の画面）に描いてから、まとめて画面へ
# 送るやり方も測る。終わったら端末をリセットする。端末には何も書き込まない。

import time

import M5
from launcher import core, gfx, ui_paper as u

lcd = M5.Lcd
dev = core.device()
try:
    core.mount_sd(dev)
except Exception as e:  # noqa: BLE001  ランチャーがもうマウントしている
    print("sd:", e)
apps = core.list_apps(dev)
pages = (len(apps) + u.PER_PAGE - 1) // u.PER_PAGE
shown = apps[: u.PER_PAGE]

marks = []
t0 = time.ticks_ms()


def mark(what):
    global t0
    now = time.ticks_ms()
    marks.append((what, time.ticks_diff(now, t0)))
    t0 = now


def show(title):
    print()
    print("----", title)
    total = 0
    for what, ms in marks:
        total += ms
        print("%6d ms  %s" % (ms, what))
    print("%6d ms  合計" % total)
    del marks[:]


def wait_epd():
    # 書き換えが終わるまで、画面のコントローラーは次を受け付けない。1 点だけ描いて待つ
    lcd.drawPixel(0, 0, u.WHITE)


# ---- 1. いまのやり方（画面に直接描く）
wait_epd()
t0 = time.ticks_ms()
icons = [gfx.load_icon(app) for app in shown]
mark("アイコン %d 個を microSD から読む（%d バイト）" % (len(icons), sum(len(i or b"") for i in icons)))
gfx.epd_mode("quality")
lcd.startWrite()
lcd.fillScreen(u.WHITE)
mark("白で塗る")
u._header()
mark("ヘッダー（電池・ボタン）")
for slot, app in enumerate(shown):
    x, y, w, h = u._tile_rect(slot)
    lcd.drawRoundRect(x + 8, y + 8, w - 16, h - 16, 16, u.GRAY)
mark("タイルの枠")
for slot, app in enumerate(shown):
    x, y, w, h = u._tile_rect(slot)
    gfx.draw_icon(app, x + (w - u.ICON) // 2, y + 28, u.ICON, u.BLACK, u.WHITE, icons[slot])
mark("アイコンを描く（PNG の展開）")
for slot, app in enumerate(shown):
    u._tile(app, slot, icons[slot])  # 名前を描く（枠・アイコンも描き直すので、その分は上と重なる）
mark("タイル全体をもう一度（枠・アイコン・名前）")
lcd.fillRect(0, u.H - u.FOOTER_H, u.W, 3, u.BLACK)
u._button(u.PREV_X, "前へ", True, False)
u._button(u.NEXT_X, "次へ", False, pages > 1)
mark("下のボタン")
lcd.endWrite()
mark("endWrite（書き換えの指示）")
wait_epd()
mark("書き換えが終わるまで")
show("画面に直接描く")
time.sleep_ms(1500)

# ---- 2. キャンバスに描いてから、まとめて送る
wait_epd()
t0 = time.ticks_ms()
icons = [gfx.load_icon(app) for app in shown]
mark("アイコンを読む")
c = lcd.newCanvas(u.W, u.H, 16, True)  # 16 ビット（約 1 MB。PSRAM に置く）
mark("キャンバスを作る")


class _Lcd:
    """キャンバスに描かせる。キャンバスに無いもの（FONTS など）は画面のものを使う。"""

    def __getattr__(self, name):
        try:
            return getattr(c, name)
        except AttributeError:
            return getattr(lcd, name)


class _M5:
    """ランチャーの描画関数が見る M5 の代わり。Lcd だけキャンバスにする。"""

    Lcd = _Lcd()

    def __getattr__(self, name):
        return getattr(M5, name)


# ランチャーの描画関数は M5.Lcd に描くので、この間だけキャンバスに差し替える
u.M5 = gfx.M5 = _M5()
try:
    c.fillScreen(u.WHITE)
    u._header()
    for slot, app in enumerate(shown):
        u._tile(app, slot, icons[slot])
    c.fillRect(0, u.H - u.FOOTER_H, u.W, 3, u.BLACK)
    u._button(u.PREV_X, "前へ", True, False)
    u._button(u.NEXT_X, "次へ", False, pages > 1)
finally:
    u.M5 = gfx.M5 = M5
mark("キャンバスに描く")
gfx.epd_mode("quality")
c.push(0, 0)
mark("画面へ送る（push）")
wait_epd()
mark("書き換えが終わるまで")
c.delete()
show("キャンバスに描いてから送る")
