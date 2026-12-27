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

# 本棚から開いたときは画面が白いままになるので、Kindle の eips で進み具合を出す（字は ASCII だけ。
# 落とし終わると同期アプリが自分の画面を出す）。SSH から打ったときも画面に出るだけで害はない
say() {
  command -v eips >/dev/null 2>&1 || return 0
  eips 2 "$1" "$(printf '%-60s' "$2")" >/dev/null 2>&1
}
command -v eips >/dev/null 2>&1 && eips -c >/dev/null 2>&1
say 4 "M5 Launcher: installing..."
say 6 "Downloading the file list"

curl -fsSL -o files.txt.new "${REPO}kindle/files.txt" || { say 6 "Failed to download. Check Wi-Fi and try again."; exit 1; }
total=$(wc -l <files.txt.new | tr -d ' ')
n=0
while read -r sha size path; do
  n=$((n + 1))
  say 6 "Downloading $n / $total"
  say 7 "$path ($((size / 1024)) KB)"
  case "$path" in /* | *..*) echo "おかしなパス: $path" >&2; exit 1 ;; esac
  mkdir -p "$(dirname "$path")"
  curl -fsSL -o "$path.new" "${REPO}kindle/$path" || { say 6 "Failed: $path. Check Wi-Fi and try again."; exit 1; }
  if command -v sha256sum >/dev/null 2>&1; then
    got=$(sha256sum "$path.new" | cut -d' ' -f1)
    [ "$got" = "$sha" ] || { echo "中身が一覧と合いません: $path" >&2; say 6 "Broken download: $path. Try again."; rm -f "$path.new"; exit 1; }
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
  say 6 "Done. Open \"M5 Launcher\" on the home screen."
  say 7 ""
  exit 0
fi
say 6 "Starting the app sync..."
say 7 ""
exec sh "$ROOT/run.sh" sync
