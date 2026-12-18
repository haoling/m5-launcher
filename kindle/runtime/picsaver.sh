#!/bin/sh
# Kindle の画像セイバー: スリープ画面に、フォルダ（<ROOT>/sd/saver/）の画像を 1 枚ランダムに出す。
#
#   sh picsaver.sh toggle | start | stop | status   （PICSAVER_QUIET=1 なら「オン」「オフ」の知らせを出さない）
#   sh picsaver.sh show     いま 1 枚描く（試すとき。SSH から）
#   ログ: <ROOT>/picsaver.log
#
# 時計セイバー（clocksaver.sh）とは排他。こちらをオンにすると時計セイバーを止め、時計セイバーをオンにすると
# こちらが止まる。時計と違い、途中で起きて描き直すことはしない: スクリーンセーバーに入ったら（Kindle が自分の絵を
# 描き終わるのを少し待って）1 枚描くだけで、眠らせるのは powerd に任せる。電池の表示もしない。
# 描くのは runtime/picsaver.py（そのたびに起動して、描いたら終わる）。システムのファイルは書き換えない。再起動すれば止まる
ROOT=${M5K_PS_ROOT:-$(cd "$(dirname "$0")" && pwd)}
unset M5K_PS_ROOT
LOG=$ROOT/picsaver.log
DIR=${PICSAVER_DIR:-$ROOT/sd/saver}
MP=$ROOT/micropython
[ -f "$ROOT/runtime/mp.sh" ] && . "$ROOT/runtime/mp.sh"
RUN=/var/tmp/m5k-picsaver
PID=$RUN/pid
LAST=$ROOT/sd/config/picsaver.last   # 前に出した画像（続けて同じものを出さない）
DELAY=${DELAY:-3}   # スクリーンセーバーに入ってから描くまでの秒数（Kindle の絵の後に描く）

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

state() { lipc-get-prop com.lab126.powerd state 2>/dev/null; }

# 時計セイバーと共通の判定（runtime/saver.sh）。無い古い実行環境では同じ判定をここで
[ -f "$ROOT/runtime/saver.sh" ] && . "$ROOT/runtime/saver.sh"

# スクリーンセーバーに入ったとき、描いてよいか。ランチャー（run.sh）が動いていない、Kindle 本来の画面から
# 眠ったときは描かない（Kindle のスクリーンセーバー・本の表紙のまま）
should_draw() {
  if command -v m5k_saver_should_draw >/dev/null 2>&1; then
    m5k_saver_should_draw
  else
    [ -f /var/tmp/m5k-run.pid ] && kill -0 "$(cat /var/tmp/m5k-run.pid)" 2>/dev/null
  fi
}

# Kindle が自分のスリープ画面（表紙など）を描き終わるまで待つ
settle() {
  if command -v m5k_saver_settle >/dev/null 2>&1; then
    m5k_saver_settle "$DELAY"
  else
    sleep "$DELAY"
  fi
}

count() {
  ls "$DIR" 2>/dev/null | grep -i -c -E '^[^.].*\.(jpe?g|png|bmp)$'
}

draw() {
  command -v m5k_mp >/dev/null 2>&1 && m5k_mp "$ROOT"
  mkdir -p "$ROOT/sd/config"
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$MP" -X heapsize=32M "$ROOT/runtime/picsaver.py" "$DIR" "$LAST" >>"$LOG" 2>&1
}

toast() {
  [ -n "$PICSAVER_QUIET" ] && return
  command -v m5k_mp >/dev/null 2>&1 && m5k_mp "$ROOT"
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$MP" "$ROOT/runtime/toast.py" "$1" >/dev/null 2>&1
}

run() {
  mkdir -p "$RUN" "$DIR"
  echo $$ >"$PID"
  [ -f "$LOG" ] && [ "$(wc -c <"$LOG")" -gt 200000 ] && mv "$LOG" "$LOG.old"
  rm -f "$RUN/events"
  mkfifo "$RUN/events"
  log "=== start ($(count) pictures in $DIR)"
  lipc-wait-event -m com.lab126.powerd goingToScreenSaver >"$RUN/events" 2>>"$LOG" &
  echo $! >"$PID.wait"
  while read -r ev _; do
    [ "$ev" = goingToScreenSaver ] || continue
    if ! should_draw; then
      log "goingToScreenSaver: launcher not running, skip"
      continue
    fi
    settle
    # 待つ間に人が起こしていたら描かない（ホーム画面の上に絵が残る）
    if [ "$(state)" != screenSaver ]; then
      log "goingToScreenSaver: already $(state), skip"
      continue
    fi
    draw
    # 描いている間に起こされていたら、ランチャーに描き直してもらう（run.sh が起きたときに書く印と同じ）
    if [ "$(state)" = active ]; then
      sleep 1
      date +%s >/var/tmp/m5k-wake
      log "woke while drawing, asked the launcher to redraw"
    fi
  done <"$RUN/events"
  log "=== event stream ended"
}

running() { [ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null; }

stop() {
  for f in "$PID.wait" "$PID"; do
    [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null
  done
  rm -rf "$RUN"
  log "=== stop"
  toast "画像セイバー: オフ"
}

start() {
  running && return
  # 時計セイバーとは排他
  [ -f "$ROOT/clocksaver.sh" ] && CLOCKSAVER_QUIET=1 sh "$ROOT/clocksaver.sh" stop >/dev/null 2>&1
  self=$0
  command -v m5k_self_copy >/dev/null 2>&1 && self=$(m5k_self_copy "$0" m5k-picsaver.sh) || self=$0
  if command -v setsid >/dev/null 2>&1; then
    M5K_PS_ROOT=$ROOT setsid sh "$self" run >/dev/null 2>&1 &
  else
    M5K_PS_ROOT=$ROOT nohup sh "$self" run >/dev/null 2>&1 &
  fi
  toast "画像セイバー: オン（$(count) 枚）"
}

case "$1" in
  run) run ;;
  start) start ;;
  stop) stop ;;
  toggle) if running; then stop; else start; fi ;;
  status) if running; then echo on; else echo off; fi ;;
  show) draw ;;
  count) count ;;
  *) echo "usage: $0 toggle|start|stop|status|show|count" >&2; exit 1 ;;
esac
