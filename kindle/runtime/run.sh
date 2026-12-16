#!/bin/sh
# Kindle 本体の画面を一時停止して M5Paper 用のアプリを動かし、終わったら（異常終了でも）元に戻す。
#   sh /mnt/us/m5kindle/run.sh hashi
#   sh /mnt/us/m5kindle/run.sh sync    （同期アプリ: runtime/sync）
#   sh /mnt/us/m5kindle/run.sh reader /sd/books/本.epub   （リーダーでその本を開く）
# KOReader の platform/kindle/koreader.sh の既定（本体を止めない方式）と同じやり方。
DIR=$(cd "$(dirname "$0")" && pwd)
APP=${1:?usage: run.sh <app id>}
APPDIR=$DIR/apps/$APP
[ "$APP" = sync ] && APPDIR=$DIR/runtime/sync   # 同期アプリは実行環境に入っている
[ -f "$APPDIR/main.py" ] || { echo "no app: $APP" >&2; exit 1; }

DUMP=/var/tmp/m5kindle-fb.dump

restore() {
  # 起動前の画面の中身を戻してから Kindle の画面を再開する（KOReader と同じ）。
  # Kindle のホームは変わった所しか描き直さないので、戻さないとアプリの絵が一部残る。
  [ -f "$DUMP" ] && cat "$DUMP" >/dev/fb0 && rm -f "$DUMP"
  killall -CONT awesome 2>/dev/null
  lipc-set-prop com.lab126.pillow disableEnablePillow enable
  lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home
  # ホームが描き終わるのを少し待って、画面全体を描き直す（残像も消す）
  sleep 1
  "$DIR/micropython" -c "import kindle;w,h=kindle.fb_open();kindle.fb_refresh(0,0,w,h,'gc16',True)" >/dev/null 2>&1
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

cat /dev/fb0 >"$DUMP"
lipc-set-prop com.lab126.pillow disableEnablePillow disable
killall -STOP awesome
usleep 250000

cd "$DIR" || exit 1
"$DIR/micropython" -X heapsize=32M "$DIR/runtime/run_app.py" "$APPDIR" "$DIR/sd" "$2" 2>&1 | tee "$DIR/last.log"
