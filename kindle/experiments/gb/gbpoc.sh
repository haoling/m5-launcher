#!/bin/sh
# Kindle で gbpoc.py を動かし、Bangle.js として Gadgetbridge とつながる。
#   Oasis 3 など Broadcom（/dev/ttymxc2）: Amazon の bsa_server にチップを温めてもらってから止め、UART を引き継ぐ。
#     終わったら（Ctrl-C でも）btd を戻し、チップの電源を切ってから btd を起こし直す。
#   Colorsoft など MediaTek（/dev/stpbt）: 純正の btmanagerd・acsbtfd を upstart で止めて /dev/stpbt を開く。
#     終わったらその 2 つを起こし直す。wmt_service など Wi-Fi と共用のものには触らない。
#
#   sh gbpoc.sh hello 120                     120 秒アドバタイズ（つながったらスマホからの通知などを出す）
#   sh gbpoc.sh http https://example.com/ 120 120 秒以内につながったら url を取ってきてもらう
#
# 記録は /mnt/us/gbpoc.log にも残す。SSH から動かすこと（画面には何も出ない）。
# 手順は kindle-hid-passthrough（GPL）の README・ログで知った事実をもとに自前で書いた。
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=${M5K_ROOT:-/mnt/us/m5kindle}
LOG=/mnt/us/gbpoc.log

# 記録をファイルにも残すため、自分を tee につないで動かし直す
if [ -z "$GBPOC_CHILD" ]; then
  GBPOC_CHILD=1 sh "$0" "$@" 2>&1 | tee "$LOG"
  exit
fi

if [ -c /dev/stpbt ]; then
  CHIP=mtk DEV=/dev/stpbt
elif [ -c /dev/ttymxc2 ]; then
  CHIP=brcm DEV=/dev/ttymxc2
else
  echo "Bluetooth のデバイス（/dev/stpbt・/dev/ttymxc2）がありません"; exit 1
fi

pids() { pgrep -x "$1" 2>/dev/null || pidof "$1" 2>/dev/null; }

restore() {
  trap - EXIT INT TERM
  echo "--- 戻す"
  [ -n "$MPPID" ] && kill "$MPPID" 2>/dev/null
  if [ "$CHIP" = mtk ]; then
    sleep 0.5
    initctl start btmanagerd >/dev/null 2>&1
    initctl start acsbtfd >/dev/null 2>&1
    lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
    echo "btmanagerd・acsbtfd を起こし直しました"
    return
  fi
  for p in $(pids btd); do kill -CONT "$p" 2>/dev/null; done
  echo 1 > /proc/bluetooth/sleep/proto 2>/dev/null
  echo 0 > /proc/bluetooth/btenable 2>/dev/null
  initctl restart btd >/dev/null 2>&1 || initctl start btd >/dev/null 2>&1
  lipc-set-prop com.lab126.powerd preventScreenSaver 0 2>/dev/null
  echo "btd を戻しました（純正の Bluetooth は切れた状態。使うなら設定でオンにし直す）"
}
trap restore EXIT
trap 'exit 130' INT TERM

echo "=== gbpoc $(date) $CHIP $DEV"
lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null

if [ "$CHIP" = mtk ]; then
  # 1. 純正の Bluetooth（respawn される upstart のジョブなので kill せず stop）を止めて /dev/stpbt を空ける
  initctl stop acsbtfd >/dev/null 2>&1
  initctl stop btmanagerd >/dev/null 2>&1
  i=0
  while fuser "$DEV" >/dev/null 2>&1 && [ $i -lt 20 ]; do sleep 0.2; i=$((i + 1)); done
  if fuser "$DEV" >/dev/null 2>&1; then
    echo "$DEV をまだ使っているものがあります:"; fuser "$DEV"; exit 1
  fi
  # 2. Bluetooth の部分に電源を入れる（Wi-Fi と共用のチップ）
  if [ -x /usr/bin/wmt_cli ]; then
    T=; command -v timeout >/dev/null 2>&1 && T="timeout 10"
    $T /usr/bin/wmt_cli bluetooth on
    echo "wmt_cli bluetooth on: $?"
  fi
  sleep 0.5
else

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
fi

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
