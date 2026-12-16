#!/bin/sh
# スリープ中の時計の実験（実機で確かめるための調査用。本番の「時計セイバー」ではない）。
#
# 確かめること:
#   - powerd のどのイベントが、どの順で、何秒おきに来るか
#   - スクリーンセーバーに入ったあと、こちらの描いた時刻が Kindle の画像に上書きされないか
#   - 眠る直前（readyToSuspend）に RTC 起床を予約すると、本当に起きて描き直せるか
#   - 起きたあと Kindle がまた眠るか、時計がずれないか、電池がどれだけ減るか
#
# 使い方（SSH で）:
#   sh sleepclock-probe.sh start                常駐を始める（RTC 起床は lipc の rtcWakeup で予約）
#   METHOD=sysfs sh sleepclock-probe.sh start   予約を /sys/class/rtc/rtcN/wakealarm に直接書く
#   METHOD=none sh sleepclock-probe.sh start    予約しない（比較用）
#   METHOD=self sh sleepclock-probe.sh start    描いたらすぐ自分で眠らせる（wakealarm を書いて echo mem）
#   sh sleepclock-probe.sh stop                 止める
#   sh sleepclock-probe.sh status               動いているか
#   ログ: /mnt/us/m5kindle/sleepclock-probe.log
#
# USB をつないだままだと本体が眠らないことがあるので、start したら USB を抜き、電源ボタンでスリープさせる。
# 描画は /mnt/us/m5kindle/micropython の kindle モジュール（FBInk、8x8 字体）を使う。
# システムファイルは書き換えない。再起動すれば止まる。

ROOT=${M5K_ROOT:-/mnt/us/m5kindle}
LOG=$ROOT/sleepclock-probe.log
PID=/var/tmp/sleepclock-probe.pid
FIFO=/var/tmp/sleepclock-probe.fifo
POWER_STATE=${POWER_STATE:-/sys/power/state}   # 試験用に差し替えられる
METHOD=${METHOD:-lipc}     # lipc | sysfs | none | self
DELAY=${DELAY:-3}          # スクリーンセーバーに入ってから描くまでの秒数
MIN_SLEEP=${MIN_SLEEP:-20} # 次の分の頭まで短すぎるときは 1 分先にする（self は既定 5）
[ "$METHOD" = self ] && MIN_SLEEP=${MIN_SLEEP_SELF:-5}

log() { echo "$(date '+%F %T') up=$(cut -d' ' -f1 /proc/uptime) $*" >>"$LOG"; }

batt() { lipc-get-prop com.lab126.powerd battLevel 2>/dev/null; }

# 時刻を描く。$1 = clear なら先に画面を白くする（全体を描き直す）、part なら字の所だけ
draw() {
  t=$(date '+%H:%M')
  info="#$COUNT $(date '+%m/%d') bat $(batt)% $METHOD"
  "$ROOT/micropython" -c "
import kindle
kindle.fb_open()
if '$1' == 'clear':
    kindle.fb_clear(True)
kindle.fb_print('$t', 3, 24)
kindle.fb_print('$info', 44, 4)
kindle.fb_wait()
" >>"$LOG" 2>&1
  log "draw $1 $t rc=$? batt=$(batt)"
}

# RTC の様子（どれが起床に使えそうか、時計がずれていないか）
rtc_dump() {
  for r in /sys/class/rtc/rtc*; do
    [ -d "$r" ] || continue
    log "rtc $(basename "$r") name=$(cat "$r/name" 2>/dev/null) since_epoch=$(cat "$r/since_epoch" 2>/dev/null) wakealarm=$(cat "$r/wakealarm" 2>/dev/null) now=$(date +%s)"
  done
}

# 次の分の頭までの秒数（短すぎれば 1 分足す）
secs_to_next_min() {
  sec=$(date +%S | sed 's/^0//')
  s=$((60 - ${sec:-0}))
  [ "$s" -lt "$MIN_SLEEP" ] && s=$((s + 60))
  echo "$s"
}

# self で自分で眠らせられずに powerd が眠らせるときも、分の頭で起きるようにしておく
arm_self_fallback() {
  s=$(secs_to_next_min)
  for r in /sys/class/rtc/rtc0 /sys/class/rtc/rtc1; do
    [ -w "$r/wakealarm" ] || continue
    echo 0 >"$r/wakealarm" 2>/dev/null
    echo "+$s" >"$r/wakealarm" 2>/dev/null
  done
  log "arm self-fallback +$s"
}

arm() {
  s=$(secs_to_next_min)
  case "$METHOD" in
    lipc)
      out=$(lipc-set-prop -i com.lab126.powerd rtcWakeup "$s" 2>&1)
      log "arm lipc rtcWakeup $s rc=$? $out"
      ;;
    sysfs)
      for r in /sys/class/rtc/rtc*; do
        [ -w "$r/wakealarm" ] || continue
        echo 0 >"$r/wakealarm" 2>/dev/null
        out=$( (echo "+$s" >"$r/wakealarm") 2>&1)
        log "arm sysfs $(basename "$r") +$s rc=$? $out wakealarm=$(cat "$r/wakealarm" 2>/dev/null)"
      done
      ;;
    self) arm_self_fallback ;;
    *) log "arm none" ;;
  esac
}

# self: powerd を待たず、描いたらすぐ眠らせる。RTC で起きたら描き直してまた眠る。
# 電源ボタンなど RTC 以外で起きたら（予定の時刻より前なら）眠らせるのをやめ、あとは powerd に任せる。
self_loop() {
  while :; do
    if [ "$(lipc-get-prop com.lab126.powerd state 2>/dev/null)" = active ]; then
      log "self: state=active, stop"
      return
    fi
    if [ "$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null)" = 1 ]; then
      log "self: charging, leave it to powerd"
      return
    fi
    s=$(secs_to_next_min)
    target=$(($(date +%s) + s))
    for r in /sys/class/rtc/rtc0 /sys/class/rtc/rtc1; do
      [ -w "$r/wakealarm" ] || continue
      echo 0 >"$r/wakealarm" 2>/dev/null
      echo "$target" >"$r/wakealarm" 2>/dev/null
    done
    log "self: suspend for $s s (wakealarm=$(cat /sys/class/rtc/rtc0/wakealarm 2>/dev/null))"
    out=$( (echo mem >"$POWER_STATE") 2>&1)
    rc=$?
    now=$(date +%s)
    log "self: resumed rc=$rc $out late=$((now - target))"
    if [ "$rc" != 0 ]; then
      sleep 5   # 眠れなかった（何かが起きている）。すぐ繰り返さない
      continue
    fi
    if [ "$now" -lt $((target - 1)) ]; then
      log "self: woke before the alarm (button?), stop"
      return
    fi
    COUNT=$((COUNT + 1))
    draw part
  done
}

run() {
  echo $$ >"$PID"
  COUNT=0
  IN_SS=0
  log "=== start method=$METHOD delay=$DELAY kernel=$(uname -r) fw=$(head -1 /etc/prettyversion.txt 2>/dev/null)"
  rtc_dump
  log "powerd: $(lipc-probe -v com.lab126.powerd 2>&1 | tr '\n' ' ' | cut -c1-1500)"
  log "state=$(lipc-get-prop com.lab126.powerd state 2>&1) batt=$(batt)"
  rm -f "$FIFO"
  mkfifo "$FIFO"
  lipc-wait-event -m com.lab126.powerd \
    goingToScreenSaver,outOfScreenSaver,exitingScreenSaver,readyToSuspend,suspending,resuming,wakeupFromSuspend \
    >"$FIFO" 2>>"$LOG" &
  echo $! >"$PID.wait"
  while read -r ev args; do
    log "event $ev $args state=$(lipc-get-prop com.lab126.powerd state 2>&1)"
    case "$ev" in
      goingToScreenSaver)
        IN_SS=1
        COUNT=0
        sleep "$DELAY"
        draw clear
        [ "$METHOD" = self ] && self_loop
        ;;
      outOfScreenSaver | exitingScreenSaver)
        IN_SS=0
        ;;
      readyToSuspend)
        arm
        ;;
      wakeupFromSuspend | resuming)
        if [ "$IN_SS" = 1 ]; then
          COUNT=$((COUNT + 1))
          rtc_dump
          draw part
          [ "$METHOD" = self ] && self_loop
        fi
        ;;
    esac
  done <"$FIFO"
  log "=== event stream ended"
}

stop() {
  [ -f "$PID.wait" ] && kill "$(cat "$PID.wait")" 2>/dev/null
  [ -f "$PID" ] && kill "$(cat "$PID")" 2>/dev/null
  rm -f "$PID" "$PID.wait" "$FIFO"
}

case "$1" in
  start)
    stop
    METHOD=$METHOD DELAY=$DELAY MIN_SLEEP=$MIN_SLEEP nohup sh "$0" run >/dev/null 2>&1 &
    sleep 1
    echo "started method=$METHOD (log: $LOG)"
    ;;
  run) run ;;
  stop) stop; log "=== stop"; echo stopped ;;
  status)
    if [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null; then echo running; else echo stopped; fi
    ;;
  *) echo "usage: $0 start|stop|status" >&2; exit 1 ;;
esac
