# 時計セイバーの天気を取ってくる（sh で読み込む。clocksaver.sh が描いたあとに呼ぶ）。
#
#   m5k_weather_fetch <ROOT>   取りに行く時（weather.py due）なら取ってきて sd/config/clock_weather.json に残す。
#                              取れたら 0（描き直す）、取らなかった・取れなかったら 1
#
# Wi-Fi がつながっていれば curl で、つながっていなければスマホの中継アプリ（runtime/btrelay、
# sd/config/btrelay.json があるときだけ）経由で取る。btrelay.json の "even_on_wifi": true なら、いつもスマホ経由。
# 前もって $MP（micropython のパス）を決めておくこと（runtime/mp.sh の m5k_mp）。

m5k_weather_fetch() {
  _r=$1
  _gb=$_r/runtime/gb
  _sd=$_r/sd
  [ -f "$_sd/config/phone.json" ] || return 1
  "$MP" "$_gb/weather.py" due "$_sd" || return 1
  _bt_only=
  grep -q '"even_on_wifi"[[:space:]]*:[[:space:]]*true' "$_sd/config/btrelay.json" 2>/dev/null && _bt_only=1
  if [ -z "$_bt_only" ] && [ "$(lipc-get-prop com.lab126.wifid cmState 2>/dev/null)" = CONNECTED ] &&
    [ "$(lipc-get-prop com.lab126.cmd activeInterface 2>/dev/null)" != wan ]; then
    _u=$(sed -n 's/.*"url"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$_sd/config/phone.json" | head -1)
    _tmp=/var/tmp/m5k-weather.json
    if [ -n "$_u" ] && curl -fsS --connect-timeout 10 --max-time 20 -o "$_tmp" "$_u" &&
      "$MP" "$_gb/weather.py" save "$_sd" "$_tmp"; then
      rm -f "$_tmp"
      echo "weather: fetched by Wi-Fi"
      return 0
    fi
    rm -f "$_tmp"
  fi
  # 自作の中継アプリ（runtime/btrelay）を使う設定なら、そちらで取る（Bluetooth のチップを取り合わないように）
  if [ -f "$_sd/config/btrelay.json" ] && [ -f "$_r/runtime/btrelay/relay.sh" ]; then
    _u=$(sed -n 's/.*"url"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$_sd/config/phone.json" | head -1)
    _tmp=/var/tmp/m5k-weather.json
    if [ -n "$_u" ] && sh "$_r/runtime/btrelay/relay.sh" ensure 20 &&
      curl -fsS -x http://127.0.0.1:8118 --connect-timeout 15 --max-time 40 -o "$_tmp" "$_u" &&
      "$MP" "$_gb/weather.py" save "$_sd" "$_tmp"; then
      rm -f "$_tmp"
      echo "weather: fetched by the phone relay"
      return 0
    fi
    rm -f "$_tmp"
    "$MP" "$_gb/weather.py" tried "$_sd" >/dev/null 2>&1
    return 1
  fi
  return 1
}
