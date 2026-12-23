#!/bin/sh
# Kindle の時計セイバー: スリープ画面に時計を出し、1 分ごと（時計の設定の間隔ごと）に描き直す。
#
#   sh clocksaver.sh toggle   オンとオフを切り替える（本棚の「時計セイバー」がこれを呼ぶ）
#   sh clocksaver.sh start | stop | status   （CLOCKSAVER_QUIET=1 なら「オン」「オフ」の知らせを出さない。設定画面から）
#   ログ: <ROOT>/clocksaver.log
#
# 仕組み（kindle/experiments/sleepclock-probe.sh の METHOD=self で確かめたやり方）:
# - powerd のイベントを lipc-wait-event で待ち、スクリーンセーバーに入ったら（Kindle が自分の絵を描き終わるのを
#   少し待って）時計を描く。描くのは常駐させた clocksaver.py（命令を FIFO で渡す）
# - 描いたらすぐ、次に描き直す時刻を RTC（/sys/class/rtc/rtc0・rtc1 の wakealarm）に書いて、自分で眠らせる
#   （echo mem > /sys/power/state）。powerd に任せると、起きてから 85 秒ほど眠らないので 1 分ごとに間に合わない
# - 起きたら、予定の時刻より前なら電源ボタンなどで起こされたとみなし、眠らせるのをやめて powerd に任せる。
#   予定どおりなら描き直して、また眠らせる
# - 充電中（USB）は眠らせず、時刻まで待って描き直す
# - システムのファイルは書き換えない。再起動すれば止まる
ROOT=${M5K_CS_ROOT:-$(cd "$(dirname "$0")" && pwd)}
unset M5K_CS_ROOT
LOG=$ROOT/clocksaver.log
# 同期で micropython やこのスクリプトが置き換えられても落ちないよう、/var/tmp の写しから動かす（runtime/mp.sh）
MP=$ROOT/micropython
[ -f "$ROOT/runtime/mp.sh" ] && . "$ROOT/runtime/mp.sh"
# ランチャーが動いているときだけ描く・Kindle のスリープ画面を待つ（runtime/saver.sh、画像セイバーと共通）
[ -f "$ROOT/runtime/saver.sh" ] && . "$ROOT/runtime/saver.sh"
command -v m5k_saver_should_draw >/dev/null 2>&1 || m5k_saver_should_draw() { return 0; }
command -v m5k_saver_settle >/dev/null 2>&1 || m5k_saver_settle() { sleep "${1:-3}"; }
# 天気: sd/config/phone.json の url を 1 時間ごとに取る（Wi-Fi か、スマホの Gadgetbridge 経由。runtime/gb/weather.sh）
[ -f "$ROOT/runtime/gb/weather.sh" ] && . "$ROOT/runtime/gb/weather.sh"
# 実験: sd/config/netprobe があれば、描き直すたびに Wi-Fi が何秒でつながるかを測ってログに書く（runtime/netwait.sh）
[ -f "$ROOT/runtime/netwait.sh" ] && . "$ROOT/runtime/netwait.sh"
RUN=/var/tmp/m5k-clocksaver
PID=$RUN/pid
CMD=$RUN/cmd
REPLY=$RUN/reply
DELAY=${DELAY:-3}   # スクリーンセーバーに入ってから描くまでの秒数（Kindle の絵の後に描く）
AWAKE_MAX=${AWAKE_MAX:-45}   # 自分で眠らせる間に起きていてよい合計の秒数（powerd のタイマーは 60 秒）
POWER_STATE=${POWER_STATE:-/sys/power/state}

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

state() { lipc-get-prop com.lab126.powerd state 2>/dev/null; }

charging() { [ "$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null)" = 1 ]; }

# 描く係が読んでいるプログラムの印。同期で時計アプリや描く係が新しくなったら変わる
code_sig() {
  cat "$ROOT"/apps/clock/*.py "$ROOT/runtime/clocksaver.py" "$ROOT/runtime/M5.py" 2>/dev/null | cksum
}

# 描く係（clocksaver.py）を起こしておく。常駐しているので、プログラムが新しくなっていたら起こし直す
# （起こし直さないと、設定画面では新しい描き方なのに、スリープ画面は古いままになる）
renderer_up() {
  if [ -n "$RPID" ] && kill -0 "$RPID" 2>/dev/null; then
    sig=$(code_sig)
    [ "$sig" = "$RSIG" ] && return 0
    log "code changed, restart renderer"
    echo quit >"$CMD"
    read -r _ <"$REPLY"
    wait "$RPID" 2>/dev/null  # 終わるのを待つ（このシェルが起こした子なので wait できる）
  fi
  RSIG=$(code_sig)
  command -v m5k_mp >/dev/null 2>&1 && m5k_mp "$ROOT"  # 同期で新しくなっていれば写し直す
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$MP" -X heapsize=32M "$ROOT/runtime/clocksaver.py" \
    "$ROOT/apps/clock" "$ROOT/sd" "$CMD" "$REPLY" >>"$LOG" 2>&1 &
  RPID=$!
  echo "$RPID" >"$PID.renderer"
  log "renderer started ($RPID)"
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
    ask part
    weather
    probe
  done
}

# 描いたあとに、天気を取る時なら取ってきて、取れたら天気の行を描き直す。起きている時間が数秒延びるのは
# 1 時間に 1 回（スマホが近くに無くて取れなかったときは 15 分あけて試す）
weather() {
  command -v m5k_weather_fetch >/dev/null 2>&1 || return 0
  if m5k_weather_fetch "$ROOT" >>"$LOG" 2>&1; then
    log "weather updated"
    [ "$(state)" = screenSaver ] && ask part
  fi
  return 0
}

# 実験用（sd/config/netprobe があるときだけ）。起きている時間が延びるので、AWAKE_MAX で powerd に任せる回が増える
probe() {
  [ -f "$ROOT/sd/config/netprobe" ] && command -v m5k_net_probe >/dev/null 2>&1 && M5K_ROOT=$ROOT m5k_net_probe "$LOG"
}

run() {
  mkdir -p "$RUN"
  echo $$ >"$PID"
  [ -f "$LOG" ] && [ "$(wc -c <"$LOG")" -gt 200000 ] && mv "$LOG" "$LOG.old"
  rm -f "$CMD" "$REPLY" "$RUN/events"
  mkfifo "$CMD" "$REPLY" "$RUN/events"
  RPID=
  RSIG=
  TARGET=0
  POWERD_SLEPT=0
  AWAKE=0
  WOKE=0
  log "=== start"
  [ -z "$CLOCKSAVER_QUIET" ] && ask "toast 時計セイバー: オン"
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
        if ! m5k_saver_should_draw; then
          # M5 ランチャーを使っていないとき（Kindle 本来の画面から眠った）は Kindle に任せる
          IN_SS=0
          log "goingToScreenSaver: launcher not running, leave it to Kindle"
          continue
        fi
        IN_SS=1
        m5k_saver_settle "$DELAY"
        # 待つ間に人が起こしていたら描かない（ホーム画面の上に時計が残る）
        if [ "$(state)" = screenSaver ]; then
          ask full
          weather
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
          ask part
          weather
          probe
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
    RSIG=$(code_sig)  # 止めるだけなので、新しくなっていても起こし直さない
    [ -z "$CLOCKSAVER_QUIET" ] && ask "toast 時計セイバー: オフ"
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
  # 画像セイバー（picsaver.sh）とは排他
  [ -f "$ROOT/picsaver.sh" ] && PICSAVER_QUIET=1 sh "$ROOT/picsaver.sh" stop >/dev/null 2>&1
  # 常駐する方は /var/tmp の写しで動かす（同期でこのスクリプトが置き換えられても続きを読めるように）
  self=$0
  command -v m5k_self_copy >/dev/null 2>&1 && self=$(m5k_self_copy "$0" m5k-clocksaver.sh) || self=$0
  if command -v setsid >/dev/null 2>&1; then
    M5K_CS_ROOT=$ROOT setsid sh "$self" run >/dev/null 2>&1 &
  else
    M5K_CS_ROOT=$ROOT nohup sh "$self" run >/dev/null 2>&1 &
  fi
}

case "$1" in
  run) run ;;
  start) start ;;
  stop) stop ;;
  toggle) if running; then stop; else start; fi ;;
  status) if running; then echo on; else echo off; fi ;;
  *) echo "usage: $0 toggle|start|stop|status" >&2; exit 1 ;;
esac
