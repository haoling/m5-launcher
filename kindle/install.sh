#!/bin/sh
# Kindle に M5 アプリの実行環境を入れる（初回だけ。2 回目からは本棚の「M5 ランチャー」の「アプリの同期」）。
#   curl -fsSL -o /tmp/install.sh https://haoling.github.io/m5-launcher/kindle/install.sh && sh /tmp/install.sh
#   （curl … | sh とパイプで渡すと、Kindle では止まる）
# 実行環境を /mnt/us/m5kindle/ に入れてから同期アプリを起動し、本棚に「M5 ランチャー」を置く。
# 配信元を変えるときは M5K_REPO=https://<user>.github.io/<repo>/ を付ける。
# M5K_NO_SYNC=1 なら同期アプリは起動せず、本棚に「M5 ランチャー」を置いて終える（KPM のパッケージから使う）。
set -eu
REPO=${M5K_REPO:-https://haoling.github.io/m5-launcher/}
ROOT=${M5K_ROOT:-/mnt/us/m5kindle}
mkdir -p "$ROOT"
cd "$ROOT"

curl -fsSL -o files.txt.new "${REPO}kindle/files.txt"
while read -r sha size path; do
  case "$path" in /* | *..*) echo "おかしなパス: $path" >&2; exit 1 ;; esac
  mkdir -p "$(dirname "$path")"
  curl -fsSL -o "$path.new" "${REPO}kindle/$path"
  if command -v sha256sum >/dev/null 2>&1; then
    got=$(sha256sum "$path.new" | cut -d' ' -f1)
    [ "$got" = "$sha" ] || { echo "中身が一覧と合いません: $path" >&2; rm -f "$path.new"; exit 1; }
  fi
  mv "$path.new" "$path"
  echo "$path ($size)"
done <files.txt.new
mv files.txt.new files.txt
chmod 755 micropython
mkdir -p sd/config
[ -n "${M5K_REPO:-}" ] && printf '{"repo": "%s"}\n' "$M5K_REPO" >sd/config/kindle.json
if [ "${M5K_NO_SYNC:-}" = 1 ]; then
  # KPM のパッケージ（kindle/kpm/）から: 画面は使わず、本棚に「M5 ランチャー」を置くだけ。アプリは中の「アプリの同期」で入れる。
  # 中身は同期アプリ（runtime/sync/main.py の scriptlet()）が書くものと同じにする
  mkdir -p /mnt/us/documents
  printf '#!/bin/sh\n# Name: M5 ランチャー\n# Author: M5 Launcher\n# Icon: %s\n# DontUseFBInk\nexec sh %s/run.sh\n' \
    "$ROOT/runtime/icons/home.png" "$ROOT" >/mnt/us/documents/m5k_home.sh
  echo "本棚に「M5 ランチャー」を置きました"
  exit 0
fi
exec sh "$ROOT/run.sh" sync
