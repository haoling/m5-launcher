#!/bin/sh
# Kindle のアプリセイバー: スリープ画面にアプリ（非公開の「おうち」など）の絵を出し、決まった間隔で描き直す。
#
#   sh appsaver.sh start | stop | status | restart   （アプリが自分の設定に合わせて呼ぶ）
#   ログ: <ROOT>/appsaver.log
#
# どのアプリを・いつ描くかは、アプリが書く <ROOT>/sd/config/appsaver.conf（シェルの形）で決める:
#   APP=/mnt/us/m5kindle/apps/dash   描くアプリ。そのディレクトリの saver.py を描く係（runtime/appsaver.py）が読む
#   STAY=1        そのアプリを開いたまま眠ったときに描く（/var/tmp/m5k-app が APP のとき。runtime/run_app.py が書く）
#   SAVER=1       どこから眠っても描く（ランチャーが動いているとき。時計セイバー・画像セイバーより優先）
#   NET=1         描く前に Wi-Fi を待つ（runtime/netwait.sh。LTE なら通信しない）
# 描くときは、時計セイバー・画像セイバーは描かない（runtime/saver.sh の m5k_app_claims）。
#
# 眠らせ方は時計セイバー（clocksaver.sh）とまったく同じ（このファイルはそれを写して、描く係と判定だけ変えたもの）:
# 描いたら次の時刻を RTC の wakealarm に書いて自分で眠る。予定より早く起きたらボタンとみなして powerd に任せる。
# powerd の 60 秒タイマーとぶつからないよう、起きていた合計が AWAKE_MAX を超えたら 1 回 powerd に眠らせる。
# 描く係（saver.py の draw）は次に描き直す時刻（UTC の秒）を返す。システムのファイルは書き換えない。再起動すれば止まる
ROOT=${M5K_AS_ROOT:-$(cd "$(dirname "$0")" && pwd)}
unset M5K_AS_ROOT
LOG=$ROOT/appsaver.log
CONF=$ROOT/sd/config/appsaver.conf
# 同期で micropython やこのスクリプトが置き換えられても落ちないよう、/var/tmp の写しから動かす（runtime/mp.sh）
MP=$ROOT/micropython
[ -f "$ROOT/runtime/mp.sh" ] && . "$ROOT/runtime/mp.sh"
# ランチャーが動いているときだけ描く・Kindle のスリープ画面を待つ（runtime/saver.sh、画像セイバーと共通）
[ -f "$ROOT/runtime/saver.sh" ] && . "$ROOT/runtime/saver.sh"
command -v m5k_saver_should_draw >/dev/null 2>&1 || m5k_saver_should_draw() { return 0; }
command -v m5k_saver_settle >/dev/null 2>&1 || m5k_saver_settle() { sleep "${1:-3}"; }
# 描く前に Wi-Fi を待つ（runtime/netwait.sh）
[ -f "$ROOT/runtime/netwait.sh" ] && . "$ROOT/runtime/netwait.sh"
RUN=/var/tmp/m5k-appsaver
PID=$RUN/pid
CMD=$RUN/cmd
REPLY=$RUN/reply
DELAY=${DELAY:-3}   # スクリーンセーバーに入ってから描くまでの秒数（Kindle の絵の後に描く）
AWAKE_MAX=${AWAKE_MAX:-45}   # 自分で眠らせる間に起きていてよい合計の秒数（powerd のタイマーは 60 秒）
POWER_STATE=${POWER_STATE:-/sys/power/state}

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

state() { lipc-get-prop com.lab126.powerd state 2>/dev/null; }

charging() { [ "$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null)" = 1 ]; }

# 設定を読む（アプリが書く。無ければ何もしない）
load_conf() {
  APP= STAY=0 SAVER=0 NET=0
  # shellcheck disable=SC1090
  [ -f "$CONF" ] && . "$CONF"
}

# 描く係（appsaver.py）を起こしておく。アプリが変わったら起こし直す
renderer_up() {
  if [ -n "$RPID" ] && kill -0 "$RPID" 2>/dev/null && [ "$RAPP" = "$APP" ]; then
    return 0
  fi
  if [ -n "$RPID" ] && kill -0 "$RPID" 2>/dev/null; then
    echo quit >"$CMD"
    read -r _ <"$REPLY"
  fi
  command -v m5k_mp >/dev/null 2>&1 && m5k_mp "$ROOT"  # 同期で新しくなっていれば写し直す
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$MP" -X heapsize=32M "$ROOT/runtime/appsaver.py" \
    "$APP" "$ROOT/sd" "$CMD" "$REPLY" >>"$LOG" 2>&1 &
  RPID=$!
  RAPP=$APP
  echo "$RPID" >"$PID.renderer"
  log "renderer started ($RPID) $APP"
}

# 描く前に Wi-Fi を待つ（NET=1 のとき）。待った秒数をログに
net_up() {
  [ "$NET" = 1 ] || return 0
  command -v m5k_net_wait >/dev/null 2>&1 || return 0
  m5k_net_wait "${NET_MAX:-30}"
  _rc=$?
  [ "$_rc" = 0 ] || log "net: rc=$_rc after ${M5K_NET_WAITED}s"
  [ "$M5K_NET_WAITED" -gt 3 ] && log "net: waited ${M5K_NET_WAITED}s"
  return 0
}

# このスクリーンセーバーで描くか（runtime/saver.sh の m5k_app_claims と同じ判定）
mine() {
  load_conf
  [ -n "$APP" ] && [ -f "$APP/saver.py" ] || return 1
  if command -v m5k_app_claims >/dev/null 2>&1; then
    m5k_app_claims
    return
  fi
  m5k_saver_should_draw || return 1
  [ "$SAVER" = 1 ] && return 0
  [ "$STAY" = 1 ] && [ "$(cat /var/tmp/m5k-app 2>/dev/null)" = "$APP" ]
}

# 描く係に命令を渡し、返事（ok <次の時刻> / error ...）を REPLY_TEXT に入れる
ask() {
  renderer_up
  echo "$1" >"$CMD"
  read -r REPLY_TEXT <"$REPLY"
  case "$REPLY_TEXT" in
    ok*) ;;
    *) log "$1: $REPLY_TEXT" ;;
  esac
}

# 次に描き直す時刻（UTC の秒）。描けなかったときは次の分の頭
next_time() {
  t=$(echo "$REPLY_TEXT" | sed -n 's/^ok \([0-9][0-9]*\)$/\1/p')
  now=$(date +%s)
  if [ -z "$t" ] || [ "$t" -le "$now" ]; then
    t=$((now - now % 60 + 60))
  fi
  echo "$t"
}

set_alarm() {
  TARGET=$1
  for r in /sys/class/rtc/rtc0 /sys/class/rtc/rtc1; do
    [ -w "$r/wakealarm" ] || continue
    echo 0 >"$r/wakealarm" 2>/dev/null
    echo "$1" >"$r/wakealarm" 2>/dev/null
  done
}

# 時刻まで起きたまま待つ（2 秒ごとに見る）。途中で powerd が眠らせたら（時計が 10 秒より飛んだら）
# POWERD_SLEPT=1。スクリーンセーバーでなくなったら 1 を返す
wait_until() {
  prev=$(date +%s)
  while :; do
    now=$(date +%s)
    if [ $((now - prev)) -gt 10 ]; then
      POWERD_SLEPT=1
      AWAKE=0
      WOKE=$now
    fi
    [ "$now" -ge "$1" ] && break
    [ "$(state)" = screenSaver ] || return 1
    prev=$now
    sleep 2
  done
  [ "$(state)" = screenSaver ]
}

# スクリーンセーバーの間、描き直しと眠りを繰り返す。人が起こしたら戻る
# 自分で眠らせるのは、スクリーンセーバーに入ってから一度 powerd が眠らせた後だけ。入ってすぐは Kindle の
# アプリがまだ切り替えの途中のことがあり、そこで眠らせると起きたときにホーム画面が固まる（12-17 実機）
# powerd の「起きてから 60 秒で眠る」タイマーは、自分で眠らせている間も起きていた時間だけ進む（10 分ごとなら
# 25 回ほどで届く、12-18 実機ログ）。届いた瞬間に自分でも眠らせると、二重に眠って目覚ましを使い切り、
# 起きなくなる。そこで起きていた合計が AWAKE_MAX 秒を超えたら、次の 1 回は powerd に眠らせてタイマーを戻す
loop() {
  while :; do
    st=$(state)
    if [ "$st" != screenSaver ]; then
      log "state=$st, stop"
      return
    fi
    target=$(next_time)
    # powerd が眠らせても、この時刻に起きる
    set_alarm "$target"
    if [ "$POWERD_SLEPT" = 1 ] && [ "$AWAKE" -ge "$AWAKE_MAX" ] && ! charging; then
      log "awake ${AWAKE}s since powerd slept, let powerd sleep this time"
      POWERD_SLEPT=0
    fi
    if charging || [ "$POWERD_SLEPT" != 1 ]; then
      # 充電中は眠らせない（powerd も眠らない）。powerd がまだ一度も眠らせていなければ任せる
      wait_until "$target" || return
    else
      sync
      st=$(state)
      if [ "$st" != screenSaver ]; then
        log "state=$st before suspend, stop"
        return
      fi
      now=$(date +%s)
      AWAKE=$((AWAKE + now - WOKE + 1))
      out=$( (echo mem >"$POWER_STATE") 2>&1)
      rc=$?
      now=$(date +%s)
      WOKE=$now
      if [ "$rc" != 0 ]; then
        log "suspend failed rc=$rc $out"
        sleep 5
        continue
      fi
      if [ "$now" -lt $((target - 1)) ]; then
        log "woke before the alarm (button?), leave it to powerd"
        return
      fi
    fi
    net_up
    ask part
  done
}

run() {
  mkdir -p "$RUN"
  echo $$ >"$PID"
  [ -f "$LOG" ] && [ "$(wc -c <"$LOG")" -gt 200000 ] && mv "$LOG" "$LOG.old"
  rm -f "$CMD" "$REPLY" "$RUN/events"
  mkfifo "$CMD" "$REPLY" "$RUN/events"
  RPID=
  RAPP=
  TARGET=0
  POWERD_SLEPT=0
  AWAKE=0
  WOKE=0
  log "=== start"
  IN_SS=0
  [ "$(state)" = screenSaver ] && IN_SS=1
  lipc-wait-event -m com.lab126.powerd goingToScreenSaver,outOfScreenSaver,readyToSuspend,wakeupFromSuspend \
    >"$RUN/events" 2>>"$LOG" &
  echo $! >"$PID.wait"
  # 眠っている間に来たイベントは FIFO に溜まり、起きてから順に読む
  while read -r ev args; do
    case "$ev" in
      goingToScreenSaver)
        POWERD_SLEPT=0
        if ! mine; then
          # このアプリを描く場面でない（時計・画像セイバーか Kindle に任せる）
          IN_SS=0
          continue
        fi
        IN_SS=1
        m5k_saver_settle "$DELAY"
        # 待つ間に人が起こしていたら描かない（ホーム画面の上に時計が残る）
        if [ "$(state)" = screenSaver ]; then
          net_up
          ask full
          loop
        else
          log "goingToScreenSaver: already $(state), skip"
        fi
        ;;
      outOfScreenSaver)
        IN_SS=0
        ;;
      wakeupFromSuspend)
        # powerd が眠らせて起きた（充電をやめた後など）。RTC で予定どおり起きて、まだスクリーンセーバーなら
        # 描き直して続ける。電源ボタンで起きたときは、powerd がまだ screenSaver と答えることがあるので
        # 時刻でも確かめる（自分で眠らせたときの古いイベントもここに来る）
        now=$(date +%s)
        if [ "$IN_SS" = 1 ] && [ "${TARGET:-0}" -gt 0 ] && [ "$now" -ge $((TARGET - 1)) ] \
          && [ "$(state)" = screenSaver ]; then
          POWERD_SLEPT=1
          AWAKE=0
          WOKE=$now
          net_up
          ask part
          loop
        else
          log "wakeupFromSuspend ignored (now=$now target=${TARGET:-0})"
        fi
        ;;
      readyToSuspend)
        # powerd が眠らせる前に、次の描き直しの時刻に起きるようにしておく（眠っている間に溜まった古い
        # イベントは、もうスクリーンセーバーでなければ無視する）
        if [ "$IN_SS" = 1 ] && [ "$(state)" != active ]; then
          set_alarm "$(next_time)"
        fi
        ;;
    esac
  done <"$RUN/events"
  log "=== event stream ended"
}

running() { [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null; }

stop() {
  if running && [ -p "$CMD" ] && [ -f "$PID.renderer" ] && kill -0 "$(cat "$PID.renderer")" 2>/dev/null; then
    RPID=$(cat "$PID.renderer")
    echo quit >"$CMD"
    read -r _ <"$REPLY"
  fi
  for f in "$PID.wait" "$PID" "$PID.renderer"; do
    [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null
  done
  set_alarm 0
  rm -rf "$RUN"
  log "=== stop"
}

start() {
  running && return
  # 常駐する方は /var/tmp の写しで動かす（同期でこのスクリプトが置き換えられても続きを読めるように）
  self=$0
  command -v m5k_self_copy >/dev/null 2>&1 && self=$(m5k_self_copy "$0" m5k-appsaver.sh) || self=$0
  if command -v setsid >/dev/null 2>&1; then
    M5K_AS_ROOT=$ROOT setsid sh "$self" run >/dev/null 2>&1 &
  else
    M5K_AS_ROOT=$ROOT nohup sh "$self" run >/dev/null 2>&1 &
  fi
}

case "$1" in
  run) run ;;
  start) start ;;
  stop) stop ;;
  restart) stop; start ;;
  status) if running; then echo on; else echo off; fi ;;
  *) echo "usage: $0 start|stop|restart|status" >&2; exit 1 ;;
esac
