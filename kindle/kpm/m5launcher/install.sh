#!/bin/sh
# KPM が展開したあとに呼ぶ。M5 ランチャーの実行環境を /mnt/us/m5kindle/ に入れて、本棚に「M5 ランチャー」を置く。
REPO=https://haoling.github.io/m5-launcher/
TMP=/var/tmp/m5k-kpm-install.sh
curl -fsSL -o "$TMP" "${REPO}kindle/install.sh" || { echo "install.sh を取れませんでした" >&2; exit 1; }
M5K_NO_SYNC=1 sh "$TMP"
rc=$?
rm -f "$TMP"
exit $rc
