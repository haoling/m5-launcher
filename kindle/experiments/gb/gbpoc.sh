#!/bin/sh
# Oasis で gbpoc.py を動かす: Amazon の Bluetooth（bsa_server）にチップを温めてもらってから止め、
# UART（/dev/ttymxc2）を引き継いで、Bangle.js として Gadgetbridge とつながる。
# 終わったら（Ctrl-C でも）btd を戻し、チップの電源を切ってから btd を起こし直す。
#
#   sh gbpoc.sh hello 120                     120 秒アドバタイズ（つながったらスマホからの通知などを出す）
#   sh gbpoc.sh http https://example.com/ 120 120 秒以内につながったら url を取ってきてもらう
#
# 記録は /mnt/us/gbpoc.log にも残す。SSH から動かすこと（画面には何も出ない）。
# 手順は kindle-hid-passthrough（GPL）の README・ログで知った事実をもとに自前で書いた。
DEV=/dev/ttymxc2
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=${M5K_ROOT:-/mnt/us/m5kindle}
LOG=/mnt/us/gbpoc.log

# 記録をファイルにも残すため、自分を tee につないで動かし直す
if [ -z "$GBPOC_CHILD" ]; then
  GBPOC_CHILD=1 sh "$0" "$@" 2>&1 | tee "$LOG"
  exit
fi

[ -c "$DEV" ] || { echo "$DEV がありません（Oasis 3 以外？）"; exit 1; }
command -v bsa_server >/dev/null 2>&1 || ls /usr/bin/bsa_server >/dev/null 2>&1 || echo "注意: bsa_server が見つかりません"

pids() { pgrep -x "$1" 2>/dev/null || pidof "$1" 2>/dev/null; }

restore() {
  trap - EXIT INT TERM
  echo "--- 戻す"
  [ -n "$MPPID" ] && kill "$MPPID" 2>/dev/null
  for p in $(pids btd); do kill -CONT "$p" 2>/dev/null; done
  echo 1 > /proc/bluetooth/sleep/proto 2>/dev/null
  echo 0 > /proc/bluetooth/btenable 2>/dev/null
  initctl restart btd >/dev/null 2>&1 || initctl start btd >/dev/null 2>&1
  lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
  echo "btd を戻しました（純正の Bluetooth は切れた状態。使うなら設定でオンにし直す）"
}
trap restore EXIT
trap 'exit 130' INT TERM

echo "=== gbpoc $(date)"
lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null

# 1. bsa_server にチップを温めてもらう（ファームの書き込みは bsa_server がする）
for p in $(pids btd); do kill -CONT "$p" 2>/dev/null; done
if [ -z "$(pids bsa_server)" ]; then
  echo "Bluetooth をオンにして bsa_server を待つ"
  lipc-set-prop com.lab126.btfd BTenable 1:1
  i=0
  while [ -z "$(pids bsa_server)" ] && [ $i -lt 24 ]; do sleep 0.5; i=$((i + 1)); done
  [ -n "$(pids bsa_server)" ] || { echo "bsa_server が起きません"; exit 1; }
  sleep 5  # ファームの書き込みが終わるのを待つ（途中で止めるとチップが半端になる）
fi
echo "bsa_server: $(pids bsa_server)"

# 2. btd を止め（bsa_server を起こし直させない）、bsa_server を止めて UART を引き継ぐ
for p in $(pids btd); do kill -STOP "$p"; echo "btd $p を一時停止"; done
for p in $(pids bsa_server); do kill -9 "$p"; echo "bsa_server $p を止めた"; done
sleep 0.5
command -v fuser >/dev/null 2>&1 && fuser -k "$DEV" 2>/dev/null
sleep 0.3

# 3. UART を 2M baud・RTS/CTS・raw に。チップを起こしたままにする
stty -F "$DEV" 2000000 raw -echo crtscts min 0 time 0 || { echo "stty に失敗"; exit 1; }
echo 0 > /proc/bluetooth/sleep/proto 2>/dev/null
echo 0 > /proc/bluetooth/sleep/btwake 2>/dev/null
sleep 0.5
# CPU が深く眠ると 2M baud の受信を取りこぼすので、待ち時間の上限 80us を頼む（fd を開いている間だけ効く）
exec 3>/dev/cpu_dma_latency 2>/dev/null && printf '\120\000\000\000' >&3

# 4. 動かす
. "$ROOT/runtime/mp.sh"
m5k_mp "$ROOT"
"$MP" -X heapsize=32M "$HERE/gbpoc.py" "$DEV" "$@" &
MPPID=$!
wait "$MPPID"
RC=$?
MPPID=
echo "=== おわり（$RC）"
exit $RC
