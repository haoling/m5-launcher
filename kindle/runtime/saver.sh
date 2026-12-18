# スリープ画面に描くセイバー（時計セイバー clocksaver.sh・画像セイバー picsaver.sh）が共通で使う判定（. で読み込む）。
#
#   m5k_saver_should_draw   描いてよいとき 0。M5 ランチャー（かアプリ。run.sh）が動いているときだけ描く。
#                           アプリセイバーが描くとき（m5k_app_claims）は描かない。
#                           Kindle 本来の画面（ホーム・本）から眠ったときは、Kindle のスリープ画面（本の表紙など）に任せる
#   m5k_saver_settle [秒]   Kindle が自分のスリープ画面（表紙・広告など）を描き終わるまで待つ。少なくとも [秒]（既定 3）
#                           待ったあと、画面（/dev/fb0）が 1 秒あけて 2 回続けて同じになるまで（最大 15 秒）。
#                           表紙の絵が遅れて描かれ、セイバーの絵の上に重なるのを避ける
M5K_RUN_PID=/var/tmp/m5k-run.pid

m5k_launcher_active() {
  [ -f "$M5K_RUN_PID" ] && kill -0 "$(cat "$M5K_RUN_PID" 2>/dev/null)" 2>/dev/null
}

m5k_saver_should_draw() {
  m5k_launcher_active && ! m5k_app_claims
}

# アプリセイバー（appsaver.sh）がこのスクリーンセーバーを描くとき 0（そのときは時計・画像セイバーは描かない）。
# 設定は <ROOT>/sd/config/appsaver.conf（APP・STAY・SAVER。アプリが書く）。SAVER=1 ならいつでも、STAY=1 なら
# そのアプリを開いたまま眠ったとき（/var/tmp/m5k-app。runtime/run_app.py が書く）
M5K_APPSAVER_PID=/var/tmp/m5k-appsaver/pid
m5k_app_claims() {
  [ -f "$M5K_APPSAVER_PID" ] && kill -0 "$(cat "$M5K_APPSAVER_PID" 2>/dev/null)" 2>/dev/null || return 1
  m5k_launcher_active || return 1
  (
    APP= STAY=0 SAVER=0
    _conf=${ROOT:-/mnt/us/m5kindle}/sd/config/appsaver.conf
    # shellcheck disable=SC1090
    [ -f "$_conf" ] && . "$_conf"
    [ -n "$APP" ] && [ -f "$APP/saver.py" ] || exit 1
    [ "$SAVER" = 1 ] && exit 0
    [ "$STAY" = 1 ] && [ "$(cat /var/tmp/m5k-app 2>/dev/null)" = "$APP" ]
  )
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
