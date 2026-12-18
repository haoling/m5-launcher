# スリープ画面に描くセイバー（時計セイバー clocksaver.sh・画像セイバー picsaver.sh）が共通で使う判定（. で読み込む）。
#
#   m5k_saver_should_draw   描いてよいとき 0。M5 ランチャー（かアプリ。run.sh）が動いているときだけ描く。
#                           Kindle 本来の画面（ホーム・本）から眠ったときは、Kindle のスリープ画面（本の表紙など）に任せる
#   m5k_saver_settle [秒]   Kindle が自分のスリープ画面（表紙・広告など）を描き終わるまで待つ。少なくとも [秒]（既定 3）
#                           待ったあと、画面（/dev/fb0）が 1 秒あけて 2 回続けて同じになるまで（最大 15 秒）。
#                           表紙の絵が遅れて描かれ、セイバーの絵の上に重なるのを避ける
M5K_RUN_PID=/var/tmp/m5k-run.pid

m5k_launcher_active() {
  [ -f "$M5K_RUN_PID" ] && kill -0 "$(cat "$M5K_RUN_PID" 2>/dev/null)" 2>/dev/null
}

m5k_saver_should_draw() {
  m5k_launcher_active
}

m5k_saver_settle() {
  sleep "${1:-3}"
  _prev=
  _n=0
  while [ "$_n" -lt 15 ]; do
    _h=$(md5sum <"${M5K_FB:-/dev/fb0}" 2>/dev/null | cut -c1-32)
    [ -n "$_h" ] && [ "$_h" = "$_prev" ] && return 0
    _prev=$_h
    _n=$((_n + 1))
    sleep 1
  done
  return 0
}
