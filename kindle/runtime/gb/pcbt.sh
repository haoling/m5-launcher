# 手書きノートが PC と Bluetooth でやりとりする間だけ、チップを借りる・返す（runtime/pcble.py が裏で呼ぶ）。
#
#   sh pcbt.sh take <結果のファイル>   スマホ経由の通信の係（btrelay）を休ませ、純正からチップを借りる。
#                                     結果に「<種類> <デバイス>」か「fail」を書く（数秒かかる）
#   sh pcbt.sh give <結果のファイル>   借りかけなら終わるのを待って、返す。係は、休ませたのがここなら、また動けるようにする
HERE=$(cd "$(dirname "$0")" && pwd)
RELAY=$HERE/../btrelay/relay.sh
PAUSED=/var/tmp/m5k-relay/paused
OUT=$2
. "$HERE/btchip.sh"

case "$1" in
  take)
    rm -f "$OUT" "$OUT.paused"
    [ -f "$PAUSED" ] && : >"$OUT.paused"
    [ -f "$RELAY" ] && sh "$RELAY" stop
    if m5k_bt_take; then
      echo "$M5K_BT_CHIP $M5K_BT_DEV" >"$OUT.new"
    else
      echo fail >"$OUT.new"
    fi
    mv -f "$OUT.new" "$OUT"
    ;;
  give)
    _n=0
    while [ ! -f "$OUT" ] && [ $_n -lt 40 ]; do sleep 1; _n=$((_n + 1)); done
    read -r M5K_BT_CHIP M5K_BT_DEV <"$OUT"
    # はおりんは純正の Bluetooth を使わないので、MediaTek の純正は止めたまま（btrelay と同じ）
    M5K_BT_KEEP=1
    m5k_bt_give  # 種類が fail なら何もしない
    [ -f "$OUT.paused" ] || rm -f "$PAUSED"
    rm -f "$OUT" "$OUT.paused"
    ;;
esac
