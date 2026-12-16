#!/bin/sh
# Kindle 本体の画面を一時停止して hello.py を動かし、終わったら（異常終了でも）元に戻す。
# KOReader の platform/kindle/koreader.sh の既定（本体を止めない方式）と同じやり方。
#   sh /mnt/us/m5kindle/run.sh
DIR=$(cd "$(dirname "$0")" && pwd)

restore() {
  killall -CONT awesome 2>/dev/null
  lipc-set-prop com.lab126.pillow disableEnablePillow enable
  lipc-set-prop com.lab126.appmgrd start app://com.lab126.booklet.home
}
trap restore EXIT
trap 'exit 1' INT TERM HUP

lipc-set-prop com.lab126.pillow disableEnablePillow disable
killall -STOP awesome
usleep 250000

# 入力デバイスを開いているプロセス（専有できないときの手がかり）
for dev in event4 event9; do
  for p in /proc/[0-9]*; do
    ls -l "$p/fd" 2>/dev/null | grep -q "/dev/input/$dev\$" && echo "$dev: ${p#/proc/} $(cat "$p/comm" 2>/dev/null)"
  done
done

"$DIR/micropython" "$DIR/hello.py" || { echo "hello.py failed (exit $?)"; sleep 5; }
