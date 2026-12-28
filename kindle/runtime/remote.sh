#!/bin/sh
# Kindle に外から SSH で入れるようにする（Cloudflare Tunnel の cloudflared を使う時だけ動かす）。
#
#   sh remote.sh setup    cloudflared を落とす（初めてオンにしたときにも落とすので、無くてもよい）
#   sh remote.sh toggle   オンとオフを切り替える（M5 ランチャーの「リモート接続」がこれを呼ぶ。REMOTE_QUIET=1 なら知らせを出さない）
#   sh remote.sh start | stop | status
#   ログ: <ROOT>/remote.log
#
# - トンネルのトークンは <ROOT>/sd/config/remote.token に置く（配信物には入れない）。SSH が無くても、
#   「remote.token」という名前のファイルを受け取り箱で送れば（sd/books/ に届く）、オンにしたときにそこへ移す
# - cloudflared が無ければ、オンにしたときに落とす（35 MB ほど）
# - オンの間はスクリーンセーバーに入らないようにする（眠ると Wi-Fi が切れて外から届かない）
# - REMOTE_HOURS 時間（既定 3、sd/config/remote.hours で変えられる）たつと自分でオフにする
# - 会社などの Wi-Fi が QUIC（UDP）を通さなくてもつながるように、http2（TCP 443）で張る
# - SSH の受け口（22 番）が開いていなければ、同梱の dropbear（<ROOT>/bin/dropbearmulti、kindle/build-dropbear.sh）を
#   127.0.0.1:22 だけで起動する（会社などの Wi-Fi には開けない）。jobman や USBNetLite は要らない。
#   オフにすると、自分で起動した dropbear だけ止める。起動の仕方を変えたいときは sd/config/remote.sshd に 1 行でコマンドを書く
# - 鍵は <ROOT>/sd/config/ssh/（authorized_keys と dropbear_*_host_key）。無ければ初めてオンにしたときに jobman・USBNetLite の
#   ものを写す（同じ鍵で入れて、指紋も変わらない）。どちらにも無ければホスト鍵は作る。authorized_keys は
#   「authorized_keys」という名前のファイルを受け取り箱で送れば（sd/books/ に届く）、オンにしたときに足す
# - パスワードでは入れない（鍵だけ）。scp は scp -O で使える（SFTP は無い）
# - システムのファイルは書き換えない。再起動すれば止まる
ROOT=$(cd "$(dirname "$0")" && pwd)
LOG=$ROOT/remote.log
BIN=$ROOT/cloudflared
TOKEN=$ROOT/sd/config/remote.token
HOURS_FILE=$ROOT/sd/config/remote.hours
SSHD_FILE=$ROOT/sd/config/remote.sshd
KEYDIR=$ROOT/sd/config/dropbear
SSH_DIR=$ROOT/sd/config/ssh
DROPBEAR=$ROOT/bin/dropbearmulti
INBOX_KEYS=$ROOT/sd/books/authorized_keys
SCP_DIR=/var/tmp/m5k-ssh/bin   # dropbear の PATH に入っている（build-dropbear.sh）
SSHD_PID=/var/tmp/m5k-remote-sshd.pid
RUN=/var/tmp/m5k-remote
PID=$RUN/pid
TIMER=$RUN/timer
INBOX_TOKEN=$ROOT/sd/books/remote.token
BOOK=/mnt/us/documents/m5k_remote.sh   # 前の版が置いた本（setup で消す）
URL=${CLOUDFLARED_URL:-https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm}

log() { echo "$(date '+%F %T') $*" >>"$LOG"; }

# 画面の下に知らせを出す（時計セイバーのオン・オフと同じ出し方）。ログにも残す
say() {
  log "$1"
  echo "$1"
  [ -n "$REMOTE_QUIET" ] && return   # M5 ランチャーから（ランチャーが自分で出す）
  MP=$ROOT/micropython
  [ -f "$ROOT/runtime/mp.sh" ] && . "$ROOT/runtime/mp.sh" && m5k_mp "$ROOT"
  M5K_LOGICAL=720x960 M5K_NOINPUT=1 "$MP" "$ROOT/runtime/toast.py" "$1" "${2:-2.5}" >>"$LOG" 2>&1
}

# setsid が fork すると $! は cloudflared ではなくなるので、名前で探す（Kindle で cloudflared を使うのはこれだけ）
cf_pids() { pidof cloudflared 2>/dev/null; }

running() { [ -n "$(cf_pids)" ]; }

# cloudflared が動き出す・止まるのを待つ（最大 $2 秒）。M5 ランチャーは戻ってすぐ pidof でオン・オフを見るので、
# 起動の直後（setsid の fork・exec の途中）や TERM の直後（--grace-period の間）に見られて、
# 「オン／オフにできませんでした」と出ていた
wait_cf() {
  i=0
  while [ "$i" -lt $(($2 * 10)) ]; do
    if [ "$1" = up ]; then running && return 0; else running || return 0; fi
    usleep 100000 2>/dev/null || sleep 1
    i=$((i + 1))
  done
  return 1
}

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
  mkdir -p "$(dirname "$TOKEN")"
  rm -f "$BOOK"   # 前の版が本棚に置いた本（今は M5 ランチャーの中から切り替える）
  echo "M5 ランチャーの「リモート接続」でオン・オフします。"
  [ -s "$TOKEN" ] || echo "トークンを $TOKEN に書いてください（1 行）。"
}

# 22 番を待ち受けているか（/proc/net/tcp・tcp6 の LISTEN = 0A、ポート 0016）
sshd_up() {
  cat /proc/net/tcp /proc/net/tcp6 2>/dev/null | awk '$2 ~ /:0016$/ && $4 == "0A" { f = 1 } END { exit !f }'
}

# dropbear を探して DB（呼び方。dropbearmulti なら「dropbearmulti dropbear」）と DB_HOME（入っている所）に入れる。
# USBNetLite・USBNetwork・jobman（KPM）など入れ方で場所が違うので、/mnt/us と /var/local を広めに探す
find_dropbear() {
  DB_HOME=
  DB=$(command -v dropbear 2>/dev/null) && return 0
  for f in $(find /mnt/us /var/local /opt -maxdepth 7 \( -name dropbear -o -name dropbearmulti \) -type f 2>/dev/null); do
    [ -x "$f" ] || chmod +x "$f" 2>/dev/null
    case "$f" in *multi) DB="$f dropbear" ;; *) DB=$f ;; esac
    DB_HOME=$(dirname "$(dirname "$f")")
    log "sshd: found $f"
    return 0
  done
  DB=$(command -v dropbearmulti 2>/dev/null) && { DB="$DB dropbear"; return 0; }
  return 1
}

# うまくいかなかったときに、リーダーで読めるように、ログの終わりを sd/books に写す
log_to_book() {
  mkdir -p "$ROOT/sd/books"
  tail -n 60 "$LOG" >"$ROOT/sd/books/remote-log.txt" 2>/dev/null
}

# 鍵を sd/config/ssh/ にそろえる。前に使っていた jobman・USBNetLite の鍵があれば写す（一度だけ。jobman を消しても入れる）
prepare_keys() {
  mkdir -p "$SSH_DIR"
  if [ ! -s "$SSH_DIR/authorized_keys" ]; then
    for f in /mnt/us/jobman/ssh/etc/dropbear/authorized_keys /mnt/us/usbnetlite/etc/dropbear/authorized_keys \
      /mnt/us/usbnet/etc/authorized_keys; do
      if [ -s "$f" ]; then
        cp "$f" "$SSH_DIR/authorized_keys" && log "sshd: authorized_keys copied from $f"
        break
      fi
    done
  fi
  if [ -s "$INBOX_KEYS" ]; then
    # 受け取り箱から: まだ無い行だけ足す（Windows の改行も直す。最後の行に改行が無くても読む）
    tr -d '\r' <"$INBOX_KEYS" | while IFS= read -r line || [ -n "$line" ]; do
      [ -n "$line" ] || continue
      grep -qxF "$line" "$SSH_DIR/authorized_keys" 2>/dev/null || echo "$line" >>"$SSH_DIR/authorized_keys"
    done
    # 取り込めたときだけ消す（取り込めなければ、わけを調べられるように残す）
    if [ -s "$SSH_DIR/authorized_keys" ]; then
      rm -f "$INBOX_KEYS"
      log "sshd: authorized_keys added from sd/books"
    else
      log "sshd: could not read sd/books/authorized_keys"
    fi
  fi
  if ! ls "$SSH_DIR"/dropbear_*_host_key >/dev/null 2>&1; then
    for d in /mnt/us/jobman/ssh/etc/dropbear /mnt/us/usbnetlite/etc/dropbear /mnt/us/usbnet/etc; do
      for k in "$d"/dropbear_*_host_key; do
        [ -f "$k" ] && cp "$k" "$SSH_DIR/" && log "sshd: host key copied from $k"
      done
      ls "$SSH_DIR"/dropbear_*_host_key >/dev/null 2>&1 && break
    done
  fi
  if ! ls "$SSH_DIR"/dropbear_*_host_key >/dev/null 2>&1; then
    # /var/tmp で作ってから写す（dropbearkey は保存にハードリンクを使う。/mnt/us は vfat＋FUSE なので避ける）
    rm -f /var/tmp/m5k-hostkey
    if $DROPBEAR dropbearkey -t ed25519 -f /var/tmp/m5k-hostkey >>"$LOG" 2>&1; then
      cp /var/tmp/m5k-hostkey "$SSH_DIR/dropbear_ed25519_host_key" && log "sshd: host key generated"
    else
      log "sshd: dropbearkey failed"
    fi
    rm -f /var/tmp/m5k-hostkey
  fi
}

# 同梱の dropbear で起動する
start_own_sshd() {
  chmod 755 "$DROPBEAR" 2>/dev/null
  prepare_keys
  if [ ! -s "$SSH_DIR/authorized_keys" ]; then
    log "sshd: no authorized_keys"
    SSHD_WHY="鍵がありません（authorized_keys を受け取り箱で送ってください）"
    return 1
  fi
  # scp -O で届く scp（dropbearmulti の scp）を PATH の場所に置く
  mkdir -p "$SCP_DIR"
  printf '#!/bin/sh\nexec %s scp "$@"\n' "$DROPBEAR" >"$SCP_DIR/scp"
  chmod 755 "$SCP_DIR/scp"
  keys=
  for k in "$SSH_DIR"/dropbear_*_host_key; do
    [ -s "$k" ] && keys="$keys -r $k"
  done
  if [ -z "$keys" ]; then
    SSHD_WHY="ホスト鍵を作れません"
    return 1
  fi
  log "sshd: own dropbear$keys"
  # -s: パスワードでは入れない、-E: ログを remote.log へ。
  # トンネルの ingress が ssh://localhost:22 だと cloudflared が ::1 へつなぐことがあるので、[::1]:22 でも待つ
  # （IPv6 が無ければそちらは失敗するだけで、127.0.0.1 では動く）
  # shellcheck disable=SC2086
  $DROPBEAR dropbear -E -s -p 127.0.0.1:22 -p '[::1]:22' -P "$SSHD_PID" -D "$SSH_DIR" $keys >>"$LOG" 2>&1 \
    || log "sshd: dropbear exited with $?"
}

start_sshd() {
  sshd_up && return 0
  if [ -s "$SSHD_FILE" ]; then
    log "sshd: $(cat "$SSHD_FILE")"
    sh -c "$(cat "$SSHD_FILE")" >>"$LOG" 2>&1
  elif [ -f "$DROPBEAR" ]; then
    start_own_sshd || return 1
  elif [ -x /mnt/us/jobman/bin/dropbearmulti ]; then
    # （同梱の dropbear がまだ届いていない古い配信物のときだけ）
    # jobman（KPM）の「Enable Wifi SSH」と同じ起動の仕方（鍵の置き場・authorized_keys は jobman の dropbear に
    # 組み込み済み: /mnt/us/jobman/ssh/etc/dropbear/）。設定は /mnt/us/jobman/ssh/etc/config.toml。
    # 違いは 127.0.0.1:22 だけで待つこと（Wi-Fi 側の防火壁は開けない）
    conf=/mnt/us/jobman/ssh/etc/config.toml
    tv() { sed -n "s/^[[:space:]]*$1[[:space:]]*=[[:space:]]*\"\{0,1\}\([^\"#]*\)\"\{0,1\}.*/\1/p" "$conf" 2>/dev/null | head -n 1 | sed 's/[[:space:]]*$//'; }
    opts="-R -H /mnt/us -p 127.0.0.1:22 -P $SSHD_PID"
    if [ "$(tv ALLOW_PASSWORD_LOGIN)" = false ]; then
      opts="$opts -s"
    elif [ "$(tv PASSWORD_OVERRIDE_ENABLED)" = true ] && [ -n "$(tv PASSWORD)" ]; then
      opts="$opts -Y $(tv PASSWORD)"
    fi
    log "sshd: jobman dropbear"
    # shellcheck disable=SC2086
    /mnt/us/jobman/bin/dropbearmulti dropbear $opts >>"$LOG" 2>&1
  else
    find_dropbear || { log "sshd: dropbear not found"; SSHD_WHY="dropbear が見つかりません"; return 1; }
    # 鍵は USBNetLite のものを使う（同じ指紋になる）。無ければ自分の置き場に作る
    keys=
    for k in "$DB_HOME"/etc/dropbear/*host_key* "$DB_HOME"/etc/*host_key* "$DB_HOME"/*host_key*; do
      [ -n "$DB_HOME" ] && [ -f "$k" ] && keys="$keys -r $k"
    done
    if [ -z "$keys" ]; then
      mkdir -p "$KEYDIR"
      keys="-r $KEYDIR/dropbear_ed25519_host_key -R"
    fi
    log "sshd: $DB -p 127.0.0.1:22 -P $SSHD_PID$keys"
    # shellcheck disable=SC2086
    $DB -p 127.0.0.1:22 -P "$SSHD_PID" $keys >>"$LOG" 2>&1
  fi
  sleep 1
  sshd_up && return 0
  SSHD_WHY="22 番が開きません"
  return 1
}

# 自分で起動した dropbear を止める。つながっている人の分（dropbear が接続ごとに作る子プロセス）も切る。
# 自分で起動したのは 22 番が空いていたときだけなので、そのとき動いている dropbear はみな自分のもの
stop_sshd() {
  [ -f "$SSHD_PID" ] || return 0
  kill "$(cat "$SSHD_PID")" 2>/dev/null
  # 接続ごとの子は KILL で止める（jobman の dropbear は TERM で終わるときに free() でつまずき、
  # 「*** Error in ... free(): invalid pointer」をログに出すため。止まること自体は変わらない）
  for n in dropbearmulti dropbear; do
    p=$(pidof $n 2>/dev/null)
    [ -n "$p" ] && kill -9 $p 2>/dev/null
  done
  rm -f "$SSHD_PID"
}

# LTE で通信しているか（LTE の間は、自作のものからは通信しない。はおりんの決定）
on_lte() { [ "$(lipc-get-prop com.lab126.cmd activeInterface 2>/dev/null)" = wan ]; }

start() {
  running && { say "リモート接続: もうオンです"; return; }
  on_lte && { say "リモート接続: LTE の間はオンにしません" 4; return 1; }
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
  sshd_msg=
  SSHD_WHY=
  start_sshd || { sshd_msg="（SSH: $SSHD_WHY）"; log_to_book; }
  # トークンは環境変数で渡す（ps に出さない）
  TUNNEL_TOKEN=$(cat "$TOKEN") bg "$BIN" tunnel --no-autoupdate --protocol http2 --grace-period 1s \
    --loglevel info --logfile "$LOG" run >/dev/null 2>&1 &
  echo $! >"$PID"
  wait_cf up 15 || log "cloudflared did not start"
  hours=${REMOTE_HOURS:-$(cat "$HOURS_FILE" 2>/dev/null)}
  hours=${hours:-3}
  # タイマーは自分の pid を書く（setsid が fork しても止められるように）。時間が来たら自分が stop になる。
  # 1 分ごとに、LTE に切り替わっていないかも見て、LTE なら止める。preventScreenSaver も立て直す
  # （Colorsoft で、オンのまま放置したらスクリーンセーバーに入った。何かが下ろしている場合に備える）
  # 前のタイマーが残っていたら止める（cloudflared だけ落ちていると、toggle は start になる。前のが残ると、オフにしても
  # 1 分ごとに preventScreenSaver を 1 に戻し続け、電源ボタンで眠れなくなる。Colorsoft 12-28）
  [ -f "$TIMER" ] && kill "$(cat "$TIMER")" 2>/dev/null
  # 自分がもう今のタイマーでない（止められた・次のに替わった）なら、何もせずに終わる
  bg sh -c "echo \$\$ >'$TIMER'; i=0; while [ \$i -lt $((hours * 60)) ]; do sleep 60; i=\$((i + 1));
    [ \"\$(cat '$TIMER' 2>/dev/null)\" = \"\$\$\" ] || exit 0;
    lipc-set-prop com.lab126.powerd preventScreenSaver 1 2>/dev/null;
    [ \"\$(lipc-get-prop com.lab126.cmd activeInterface 2>/dev/null)\" = wan ] && break; done;
    exec sh '$ROOT/remote.sh' stop" >/dev/null 2>&1 &
  if [ -n "$sshd_msg" ]; then
    say "リモート接続: オン$sshd_msg" 4
  else
    say "リモート接続: オン（${hours} 時間）"
  fi
}

stop() {
  # 時間切れで呼ばれたときは、自分がタイマーなので自分は消さない
  [ -f "$TIMER" ] && [ "$(cat "$TIMER")" != "$$" ] && kill "$(cat "$TIMER")" 2>/dev/null
  p=$(cf_pids)
  [ -n "$p" ] && kill $p 2>/dev/null
  # 5 秒たっても残っていたら KILL
  if ! wait_cf down 5; then
    p=$(cf_pids)
    [ -n "$p" ] && kill -9 $p 2>/dev/null
    wait_cf down 2
  fi
  stop_sshd
  rm -rf "$RUN"
  no_sleep 0
  log "=== stop"
  say "リモート接続: オフ"
}

case "$1" in
  setup) setup ;;
  start) start ;;
  stop) stop ;;
  # 本棚から呼ばれるときは、うまくいかなくても 0 で終わる（知らせは toast で出している。0 以外で終わると、
  # 本棚のスクリプトレットの仕組みが別に「ログを見て」と出してしまう）
  toggle) if running; then stop; else start; fi; exit 0 ;;
  status) if running; then echo on; else echo off; fi ;;
  *) echo "usage: $0 setup|toggle|start|stop|status" >&2; exit 1 ;;
esac
