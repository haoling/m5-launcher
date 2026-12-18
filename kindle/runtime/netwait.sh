# スリープから目覚ましで起きたあとの Wi-Fi を待つ・測る（. で読み込む）。
#
#   m5k_net_wait [最大秒]   Wi-Fi（com.lab126.wifid cmState）が CONNECTED になるまで待つ（既定 30 秒）。
#                           つながれば 0、LTE なら 2（LTE の間は自作アプリから通信しない決まり）、時間切れは 1。
#                           待った秒数を M5K_NET_WAITED に入れる
#   m5k_net_probe <ログ>     測る: 起きた直後の状態、つながるまでの秒数、中継サーバの /health に 1 回届くまでの
#                           秒数を 1 行ログに書く。時計セイバーが sd/config/netprobe があるときだけ呼ぶ（実験用）
#
# ホームダッシュボードのスリープ中の更新（10 分ごとに起きて中継サーバから取る）が、起きてから何秒で通信できるかを
# 先に実機で確かめるためのもの。m5k_net_wait はダッシュボードのセイバーでもそのまま使う。

m5k_net_prop() { lipc-get-prop "$1" "$2" 2>/dev/null; }

m5k_net_wait() {
  _max=${1:-30}
  _t0=$(date +%s)
  M5K_NET_WAITED=0
  while :; do
    if [ "$(m5k_net_prop com.lab126.cmd activeInterface)" = wan ]; then
      M5K_NET_WAITED=$(($(date +%s) - _t0))
      return 2
    fi
    [ "$(m5k_net_prop com.lab126.wifid cmState)" = CONNECTED ] && break
    M5K_NET_WAITED=$(($(date +%s) - _t0))
    [ "$M5K_NET_WAITED" -ge "$_max" ] && return 1
    sleep 1
  done
  M5K_NET_WAITED=$(($(date +%s) - _t0))
  return 0
}

# 中継サーバの URL（sd/config/relay.json の "url"）
m5k_relay_url() {
  sed -n 's/.*"url"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "${1:-/mnt/us/m5kindle/sd/config/relay.json}" 2>/dev/null | head -1
}

m5k_net_probe() {
  _log=$1
  _root=${M5K_ROOT:-/mnt/us/m5kindle}
  _s0="wifi=$(m5k_net_prop com.lab126.wifid cmState) if=$(m5k_net_prop com.lab126.cmd activeInterface) wan=$(m5k_net_prop com.lab126.wan cmState)"
  m5k_net_wait "${NETPROBE_MAX:-40}"
  _rc=$?
  _waited=$M5K_NET_WAITED
  _h="-"
  if [ "$_rc" = 0 ]; then
    _url=$(m5k_relay_url "$_root/sd/config/relay.json")
    if [ -n "$_url" ]; then
      _a=$(date +%s)
      _code=$(curl -s -o /dev/null -m 20 -w '%{http_code} %{time_total}' "$_url/health" 2>/dev/null)
      _h="$((($(date +%s) - _a)))s($_code)"
    fi
  fi
  echo "$(date '+%F %T') netprobe: at-wake[$_s0] rc=$_rc connected-after=${_waited}s health=$_h sig=$(m5k_net_prop com.lab126.wifid signalStrength) batt=$(m5k_net_prop com.lab126.powerd battLevel)" >>"$_log"
}
