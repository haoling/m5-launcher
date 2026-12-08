# M5Paper のランチャーのページ切り替えを、電子ペーパーの描画モードごとに試す。
#
#   mpremote connect <ポート> run tools/paper_page_modes.py
#
# 動いているランチャーを止めて、ランチャーと同じ _page() で 1 ページ目と 2 ページ目を交互に描く。
# モード（quality → text → fast → fastest）ごとに 2 回ずつ切り替え、1 回ごとに数秒止めるので、
# 端末の画面を見比べる。かかった時間（描き始めてから、画面のコントローラーへ送り終わるまでと、
# 書き換えが終わって次を受け付けるまで）も出す。終わったら端末をリセットする。
#
# 端末には何も書き込まない（ランチャーの gfx.epd_mode をこの実行の中だけ差し替える）。

import time

from launcher import core, gfx, ui_paper

LOOK_MS = 3000  # 1 回描いたら、見比べるためにこれだけ止める

dev = core.device()
try:
    core.mount_sd(dev)
except Exception as e:  # noqa: BLE001  ランチャーがもうマウントしている
    print("sd:", e)
apps = core.list_apps(dev)
pages = (len(apps) + ui_paper.PER_PAGE - 1) // ui_paper.PER_PAGE
if pages < 2:
    print("アプリが 1 ページ分しかないので、同じページを描き直します")

real = gfx.epd_mode
lcd = ui_paper.M5.Lcd
results = []
for mode in ("quality", "text", "fast", "fastest"):
    gfx.epd_mode = lambda name, m=mode: real(m)  # _page の中の quality を、このモードにする
    for i in range(2):
        page = i % pages
        print("mode", mode, "page", page + 1)
        t0 = time.ticks_ms()
        ui_paper._page(apps, page, pages)
        sent = time.ticks_diff(time.ticks_ms(), t0)
        # 書き換えが終わるまで、画面のコントローラーは次を受け付けない。1 点だけ描いて待つ
        lcd.drawPixel(0, 0, ui_paper.WHITE)
        done = time.ticks_diff(time.ticks_ms(), t0)
        results.append((mode, page + 1, sent, done))
        time.sleep_ms(LOOK_MS)
gfx.epd_mode = real

print()
print("mode      page  送り終わり  書き換え終わり（目安）")
for mode, page, sent, done in results:
    print("%-8s  %4d  %7d ms  %11d ms" % (mode, page, sent, done))
