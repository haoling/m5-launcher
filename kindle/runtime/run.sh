#!/bin/sh
# Kindle 本体の画面を止めて M5 ランチャー（またはアプリ 1 本）を動かし、終わったら（異常終了でも）元に戻す。
#   sh /mnt/us/m5kindle/run.sh            M5 ランチャー（本棚の「M5 ランチャー」）。終えるまで Kindle のホームは出ない
#   sh /mnt/us/m5kindle/run.sh hashi      アプリ 1 本だけ（SSH から試すとき）
#   sh /mnt/us/m5kindle/run.sh sync       同期アプリ（runtime/sync）
#   sh /mnt/us/m5kindle/run.sh reader /sd/books/本.epub   （リーダーでその本を開く）
#
# 止め方は KOReader の platform/kindle/koreader.sh の既定（フレームワークは止めない方式）と同じ:
# ステータスバー（pillow）を無効にし、ウィンドウ管理（awesome）を SIGSTOP する。ランチャーのときは、
# 使わない裏方（KOReader の TOGGLED_SERVICES と同じもの）も止めてメモリを空け、USB の管理（volumd）を
# SIGSTOP する（USB をつないだときに /mnt/us が外れないように）。戻すときは逆順に動かし直す。
# 電源ボタンでスリープから戻ったら画面を出し直せるよう、powerd の outOfScreenSaver を待って
# /var/tmp/m5k-wake に時刻を書く（M5.py が見る）。スリープの間は /var/tmp/m5k-saver を置く（M5.in_saver）。
DIR=${M5K_RUNSH_ROOT:-$(cd "$(dirname "$0")" && pwd)}
unset M5K_RUNSH_ROOT
# 同期で run.sh や micropython が置き換えられても落ちないよう、/var/tmp の写しから動かす（runtime/mp.sh）
MP=$DIR/micropython
if [ -f "$DIR/runtime/mp.sh" ]; then
  . "$DIR/runtime/mp.sh"
  if [ "$0" != /var/tmp/m5k-run.sh ] && COPY=$(m5k_self_copy "$0" m5k-run.sh); then
    M5K_RUNSH_ROOT=$DIR exec sh "$COPY" "$@"
  fi
  m5k_mp "$DIR"
fi
APP=${1:-home}
OPEN=$2
LOCK=/var/tmp/m5k-run.pid
WAKE=/var/tmp/m5k-wake
SERVICES="stored webreader kfxreader kfxview todo tmd rcm archive scanner statusbar"
STOPPED=/var/tmp/m5k-stopped
FIFO=/var/tmp/m5k-wake.fifo
SAVER=/var/tmp/m5k-saver
WPID=

if [ "$APP" != home ]; then
  APPDIR=$DIR/apps/$APP
  [ "$APP" = sync ] && APPDIR=$DIR/runtime/sync   # 同期アプリは実行環境に入っている
  [ -f "$APPDIR/main.py" ] || { echo "no app: $APP" >&2; exit 1; }
fi

# 二重に動かさない（ランチャーの中でアプリが動いているときに SSH から run.sh を呼んだときなど）
if [ -f "$LOCK" ] && kill -0 "$(cat "$LOCK")" 2>/dev/null; then
  echo "M5 ランチャー（かアプリ）がもう動いています。閉じてからにしてください" >&2
  exit 1
fi
echo $$ >"$LOCK"

DUMP=/var/tmp/m5kindle-fb.dump
# Kindle を逆さに持って起動すると、画面（fb0）が 180 度回った状態のことがある。FBInk はそれに合わせて
# 絵を回すがタッチは回らないので、見た目とタッチがずれ、傾きでの回転も常に逆になる。
# そこで起動中は回転を 0（ボタンが右）に戻し、終わったら元の値に戻す
ROT=/sys/class/graphics/fb0/rotate
OLD_ROT=

restore() {
  [ -n "$WPID" ] && kill "$WPID" 2>/dev/null
  rm -f "$FIFO" "$SAVER"
  killall -CONT volumd 2>/dev/null
  # リモート接続中のロック（M5.lock）の途中で落ちたら、消した明かりを戻す
  if [ -s /var/tmp/m5k-lock-fl ]; then
    lipc-set-prop com.lab126.powerd flIntensity "$(cat /var/tmp/m5k-lock-fl)" 2>/dev/null
    rm -f /var/tmp/m5k-lock-fl
  fi
  # 起動前の画面の中身を戻してから Kindle の画面を再開する（KOReader と同じ）。
  # Kindle のホームは変わった所しか描き直さないので、戻さないとアプリの絵が一部残る。
  [ -n "$OLD_ROT" ] && echo "$OLD_ROT" >"$ROT" 2>/dev/null
  [ -f "$DUMP" ] && cat "$DUMP" >/dev/fb0 && rm -f "$DUMP"
  killall -CONT awesome 2>/dev/null
  lipc-set-prop com.lab126.pillow disableEnablePillow enable
  lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home
  # 止めた裏方は、ホームを出してから裏で動かし直す（待たない）
  if [ -s "$STOPPED" ]; then
    jobs=$(cat "$STOPPED")
    rm -f "$STOPPED"
    (for j in $jobs; do start "$j" >/dev/null 2>&1; done) &
  fi
  # ホームが描き終わるのを少し待って、画面全体を描き直す（残像も消す）
  sleep 1
  "$MP" -c "import kindle;w,h=kindle.fb_open();kindle.fb_refresh(0,0,w,h,'gc16',True)" >/dev/null 2>&1
  rm -f "$LOCK"
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

# LTE でつながっている間は、自作のアプリから通信させない（はおりんの決定）。アプリは通信をすべて curl に
# 頼るので（静的リンクの micropython は名前解決ができない）、PATH の先頭に見張りの curl を置く
REAL_CURL=$(command -v curl)
if [ -n "$REAL_CURL" ] && mkdir -p /var/tmp/m5k-bin; then
  cat >/var/tmp/m5k-bin/curl <<EOF
#!/bin/sh
if [ "\$(lipc-get-prop com.lab126.cmd activeInterface 2>/dev/null)" = wan ]; then
  echo "LTE でつながっている間は通信しません（Wi-Fi につないでください）" >&2
  exit 7
fi
# Wi-Fi が無ければ、スマホ経由（Bluetooth の中継アプリ）を使う（runtime/btrelay、sd/config/btrelay.json がある時だけ）
if [ -f "$DIR/runtime/btrelay/relay.sh" ] && sh "$DIR/runtime/btrelay/relay.sh" ensure 15; then
  https_proxy=http://127.0.0.1:8118 http_proxy=http://127.0.0.1:8118 no_proxy=127.0.0.1,localhost
  export https_proxy http_proxy no_proxy
fi
exec $REAL_CURL "\$@"
EOF
  chmod 755 /var/tmp/m5k-bin/curl && PATH=/var/tmp/m5k-bin:$PATH && export PATH
fi

cat /dev/fb0 >"$DUMP"
r=$(cat "$ROT" 2>/dev/null)
if [ -n "$r" ] && [ "$r" != 0 ]; then
  OLD_ROT=$r
  echo 0 >"$ROT" 2>/dev/null
fi
lipc-set-prop com.lab126.pillow disableEnablePillow disable
killall -STOP awesome
# 裏方を止めるのは RAM の少ない機種（Oasis 482MB）だけ。Colorsoft（977MB）は止めなくても空きが足りる
# （裏方を動かしたままランチャーを開いて空き約 170MB、ランチャーは約 34MB）。止めると戻った直後に
# 10 個がいっせいに起き直してメモリを取り合い、純正のコミックのめくりが遅くなっていた
MEM_KB=$(sed -n 's/^MemTotal: *\([0-9]*\).*/\1/p' /proc/meminfo 2>/dev/null)
if [ "$APP" = home ]; then
  : >"$STOPPED"
  [ "${MEM_KB:-0}" -ge 700000 ] && SERVICES=
  for j in $SERVICES; do
    if status "$j" 2>/dev/null | grep -q running; then
      stop "$j" >/dev/null 2>&1 && echo "$j" >>"$STOPPED"
    fi
  done
  killall -STOP volumd 2>/dev/null
fi
rm -f "$FIFO" "$SAVER" /var/tmp/m5k-wake.log
if mkfifo "$FIFO"; then
  lipc-wait-event -m com.lab126.powerd goingToScreenSaver,outOfScreenSaver,wakeupFromSuspend >"$FIFO" 2>/dev/null &
  WPID=$!
  # スリープ（スクリーンセーバー）の間は SAVER を置く。ランチャーはその間ヘッダーを描き直さない（時計セイバーの上に出てしまう）
  (while read -r ev _; do
    # 起きてから描き直すまでを測る記録（M5.py も同じファイルに書く。/proc/uptime の秒）
    echo "$(cut -d' ' -f1 /proc/uptime) powerd $ev" >>/var/tmp/m5k-wake.log
    case "$ev" in
      goingToScreenSaver) : >"$SAVER" ;;
      outOfScreenSaver)
        date +%s >"$WAKE"; rm -f "$SAVER"  # 先に WAKE（入力を捨てる間を途切れさせない）
        # スマホ経由の通信を使う設定なら、起きたらすぐ係を起こしておく（アプリが通信するころにはつながっているように）
        [ -f "$DIR/runtime/btrelay/relay.sh" ] && sh "$DIR/runtime/btrelay/relay.sh" ensure 0 >/dev/null 2>&1 &
        ;;
    esac
  done <"$FIFO") &
fi
usleep 250000
# ランチャーを開いたときも同じ（Wi-Fi が無く、btrelay.json があるときだけ起きる）
[ -f "$DIR/runtime/btrelay/relay.sh" ] && sh "$DIR/runtime/btrelay/relay.sh" ensure 0 >/dev/null 2>&1 &

cd "$DIR" || exit 1
if [ "$APP" = home ]; then
  # 75 = 同期で実行環境が新しくなったので、ランチャーを読み直す
  while :; do
    rm -f /var/tmp/m5k-home.rc  # 前の 75 が残っていると、戻るを押してもまた起動してしまう
    command -v m5k_mp >/dev/null 2>&1 && m5k_mp "$DIR"  # 同期で新しくなっていれば写し直す
    "$MP" -X heapsize=32M "$DIR/runtime/home.py" "$DIR" "$DIR/sd" 2>&1 | tee "$DIR/last.log"
    [ "$(cat /var/tmp/m5k-home.rc 2>/dev/null)" = 75 ] || break
  done
  rm -f /var/tmp/m5k-home.rc
else
  "$MP" -X heapsize=32M "$DIR/runtime/run_app.py" "$APPDIR" "$DIR/sd" "$OPEN" 2>&1 | tee "$DIR/last.log"
fi
