# スマホ経由の通信（Bluetooth で自作の Android 中継アプリへ）の常駐係を動かす・止める。
#
#   sh relay.sh ensure [待つ秒]  Wi-Fi がつながっていなくて、使う設定（sd/config/btrelay.json）なら、
#                               係を起こして、スマホとつながるまで待つ。つながれば 0
#                               btrelay.json に "even_on_wifi": true があれば、Wi-Fi がつながっていても使う
#   sh relay.sh start           係を起こす（すでに動いていれば何もしない）。stop で休ませていたのも解く
#   sh relay.sh stop            止めて、Bluetooth を返す。次に start するまで（か再起動まで）ensure でも起こさない
#   sh relay.sh status          up（つながっている）/ wait（スマホ待ち）/ down（止まっている）
#
# 係（relayd.py）は 127.0.0.1:8118 で HTTP プロキシになり、見張りの curl（run.sh）が up のときだけ使う。
# 起きている間はつなぎっぱなし（使っていない間は接続の間隔を 0.4〜0.5 秒にして待つ）。スリープ中に 1 分使わなければ
# 自分で終わる（Kindle が眠ってチップが止まったときも終わる）。次に要るときにまた起こす。
# 純正の Bluetooth は止めたままにする（はおりんは使わない。12-24）。ログは <ROOT>/btrelay.log。

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd)
PORT=8118
STATE=/var/tmp/m5k-relay
LOG=$ROOT/btrelay.log
IDLE=60  # スリープ中にこれだけ使わなければ係が終わる（起きている間はつなぎっぱなし）

mkdir -p "$STATE"

_alive() {
  _p=$(cat "$STATE/pid" 2>/dev/null)
  [ -n "$_p" ] && kill -0 "$_p" 2>/dev/null
}

_state() {
  if _alive; then cat "$STATE/state" 2>/dev/null || echo wait; else echo down; fi
}

_wifi() {
  [ "$(lipc-get-prop com.lab126.wifid cmState 2>/dev/null)" = CONNECTED ]
}

# "even_on_wifi": true なら、Wi-Fi がつながっていてもスマホ経由にする（試すとき・Wi-Fi が外へ出られないとき）
_force() {
  grep -q '"even_on_wifi"[[:space:]]*:[[:space:]]*true' "$ROOT/sd/config/btrelay.json" 2>/dev/null
}

_enabled() {
  [ -f "$ROOT/sd/config/btrelay.json" ] && ! grep -q '"enabled"[[:space:]]*:[[:space:]]*false' "$ROOT/sd/config/btrelay.json"
}

start() {
  rm -f "$STATE/paused"
  _alive && return 0
  # 何本も同時に起こさない（見張りの curl が並んで呼ぶ）
  mkdir "$STATE/lock" 2>/dev/null || { sleep 1; return 0; }
  echo wait >"$STATE/state"
  [ -f "$LOG" ] && [ "$(wc -c <"$LOG")" -gt 300000 ] && mv -f "$LOG" "$LOG.old"
  (
    trap '' PIPE HUP
    . "$ROOT/runtime/mp.sh"
    m5k_mp "$ROOT"
    . "$ROOT/runtime/gb/btchip.sh"
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') start"
    if m5k_bt_take; then
      "$MP" -X heapsize=8M "$HERE/relayd.py" "$M5K_BT_DEV" "$PORT" "$STATE" "$IDLE" &
      echo $! >"$STATE/mp.pid"
      wait $!
      echo "relayd: exit $?"
      M5K_BT_KEEP=1 m5k_bt_give
    fi
    echo down >"$STATE/state"
    rm -f "$STATE/pid" "$STATE/mp.pid"
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') stop"
  ) >>"$LOG" 2>&1 </dev/null &
  echo $! >"$STATE/pid"
  rmdir "$STATE/lock" 2>/dev/null
  return 0
}

stop() {
  : >"$STATE/paused"
  _m=$(cat "$STATE/mp.pid" 2>/dev/null)
  [ -n "$_m" ] && kill "$_m" 2>/dev/null
  _i=0
  while _alive && [ $_i -lt 5 ]; do sleep 1; _i=$((_i + 1)); done
  return 0
}

ensure() {
  _wait=${1:-15}
  _enabled || return 1  # 先に安いものから（Wi-Fi のときも curl のたびに通る）
  [ -f "$STATE/paused" ] && return 1  # stop で休ませている
  _force || ! _wifi || return 1
  [ "$(_state)" = up ] && return 0
  start
  _i=0
  while [ $_i -lt "$_wait" ]; do
    case "$(_state)" in
      up) return 0 ;;
      down) [ $_i -gt 2 ] && return 1 ;;
    esac
    sleep 1
    _i=$((_i + 1))
  done
  return 1
}

case "$1" in
  ensure) ensure "$2" ;;
  start) start ;;
  stop) stop ;;
  status) _state ;;
  *) echo "usage: sh relay.sh ensure [秒] | start | stop | status" >&2; exit 2 ;;
esac
