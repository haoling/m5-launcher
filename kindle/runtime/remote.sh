#!/bin/sh
# Kindle に外から SSH で入れるようにする（Cloudflare Tunnel の cloudflared を使う時だけ動かす）。
#
#   sh remote.sh setup    cloudflared を落とし、本棚に「リモート接続」を置く（同期アプリも置くので、無くてもよい）
#   sh remote.sh toggle   オンとオフを切り替える（本棚の「リモート接続」がこれを呼ぶ）
#   sh remote.sh start | stop | status
#   ログ: <ROOT>/remote.log
#
# - トンネルのトークンは <ROOT>/sd/config/remote.token に置く（配信物には入れない）。SSH が無くても、
#   「remote.token」という名前のファイルを受け取り箱で送れば（sd/books/ に届く）、オンにしたときにそこへ移す
# - cloudflared が無ければ、オンにしたときに落とす（35 MB ほど）
# - オンの間はスクリーンセーバーに入らないようにする（眠ると Wi-Fi が切れて外から届かない）
# - REMOTE_HOURS 時間（既定 3、sd/config/remote.hours で変えられる）たつと自分でオフにする
# - 会社などの Wi-Fi が QUIC（UDP）を通さなくてもつながるように、http2（TCP 443）で張る
# - システムのファイルは書き換えない。再起動すれば止まる
ROOT=$(cd "$(dirname "$0")" && pwd)
LOG=$ROOT/remote.log
BIN=$ROOT/cloudflared
TOKEN=$ROOT/sd/config/remote.token
HOURS_FILE=$ROOT/sd/config/remote.hours
RUN=/var/tmp/m5k-remote
PID=$RUN/pid
TIMER=$RUN/timer
INBOX_TOKEN=$ROOT/sd/books/remote.token
BOOK=/mnt/us/documents/m5k_remote.sh
URL=${CLOUDFLARED_URL:-https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm}

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

# 画面の下に知らせを出す（時計セイバーのオン・オフと同じ出し方）。ログにも残す
say() {
  log "$1"
  echo "$1"
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$ROOT/micropython" "$ROOT/runtime/toast.py" "$1" "${2:-2.5}" >>"$LOG" 2>&1
}

# setsid が fork すると $! は cloudflared ではなくなるので、名前で探す（Kindle で cloudflared を使うのはこれだけ）
cf_pids() { pidof cloudflared 2>/dev/null; }

running() { [ -n "$(cf_pids)" ]; }

# 端末から切り離して裏で動かす（setsid が無ければ nohup）
bg() {
  if command -v setsid >/dev/null 2>&1; then setsid "$@"; else nohup "$@"; fi
}

no_sleep() { lipc-set-prop com.lab126.powerd preventScreenSaver "$1" 2>/dev/null; }

fetch_bin() {
  echo "cloudflared を落とします: $URL"
  curl -fL -o "$BIN.new" "$URL" || return 1
  chmod 755 "$BIN.new"
  "$BIN.new" --version || { rm -f "$BIN.new"; return 1; }
  mv "$BIN.new" "$BIN"
}

setup() {
  set -e
  fetch_bin
  mkdir -p "$(dirname "$TOKEN")" /mnt/us/documents
  cat >"$BOOK" <<EOF
#!/bin/sh
# Name: リモート接続 ON/OFF
# Author: M5 Launcher
# DontUseFBInk
exec sh $ROOT/remote.sh toggle
EOF
  echo "本棚に「リモート接続 ON/OFF」を置きました。"
  [ -s "$TOKEN" ] || echo "トークンを $TOKEN に書いてください（1 行）。"
}

start() {
  running && { say "リモート接続: もうオンです"; return; }
  if [ ! -s "$TOKEN" ] && [ -s "$INBOX_TOKEN" ]; then
    mkdir -p "$(dirname "$TOKEN")"
    tr -d ' \r\n' <"$INBOX_TOKEN" >"$TOKEN" && rm -f "$INBOX_TOKEN"
    log "token moved from sd/books"
  fi
  [ -s "$TOKEN" ] || { say "リモート接続: トークンがありません" 4; return 1; }
  if [ ! -x "$BIN" ]; then
    say "リモート接続: 準備中（数分）" 1
    lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null
    fetch_bin >>"$LOG" 2>&1 || { say "リモート接続: 準備に失敗しました" 4; return 1; }
  fi
  mkdir -p "$RUN"
  lipc-set-prop com.lab126.cmd wirelessEnable 1 2>/dev/null
  no_sleep 1
  log "=== start"
  # トークンは環境変数で渡す（ps に出さない）
  TUNNEL_TOKEN=$(cat "$TOKEN") bg "$BIN" tunnel --no-autoupdate --protocol http2 \
    --loglevel info --logfile "$LOG" run >/dev/null 2>&1 &
  echo $! >"$PID"
  hours=${REMOTE_HOURS:-$(cat "$HOURS_FILE" 2>/dev/null)}
  hours=${hours:-3}
  # タイマーは自分の pid を書く（setsid が fork しても止められるように）。時間が来たら自分が stop になる
  bg sh -c "echo \$\$ >'$TIMER'; sleep $((hours * 3600)); exec sh '$ROOT/remote.sh' stop" >/dev/null 2>&1 &
  say "リモート接続: オン（${hours} 時間）"
}

stop() {
  # 時間切れで呼ばれたときは、自分がタイマーなので自分は消さない
  [ -f "$TIMER" ] && [ "$(cat "$TIMER")" != "$$" ] && kill "$(cat "$TIMER")" 2>/dev/null
  p=$(cf_pids)
  [ -n "$p" ] && kill $p 2>/dev/null
  rm -rf "$RUN"
  no_sleep 0
  log "=== stop"
  say "リモート接続: オフ"
}

case "$1" in
  setup) setup ;;
  start) start ;;
  stop) stop ;;
  toggle) if running; then stop; else start; fi ;;
  status) if running; then echo on; else echo off; fi ;;
  *) echo "usage: $0 setup|toggle|start|stop|status" >&2; exit 1 ;;
esac
