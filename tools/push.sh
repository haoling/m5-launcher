#!/usr/bin/env bash
# 開発用: USB でつないだ端末に、ランチャーやアプリを直接書き込む（mpremote を使う）。
#
#   tools/push.sh launcher          ランチャー（/flash の boot.py・main.py・installer.py・launcher/）
#   tools/push.sh app <id>          アプリを microSD の /sd/apps/<id> へ
#   tools/push.sh run <id>          アプリを書き込んでから、ランチャーを通さずに実行
#
# 端末を指定したいときは PORT=/dev/ttyACM0 のように渡す。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MP=(mpremote)
[ -n "${PORT:-}" ] && MP+=(connect "$PORT")

case "${1:-}" in
  launcher)
    "${MP[@]}" fs mkdir :/flash/launcher 2>/dev/null || true
    "${MP[@]}" fs cp "$ROOT/device/boot.py" "$ROOT/device/main.py" "$ROOT/device/installer.py" :/flash/ \
      + fs cp "$ROOT"/device/launcher/*.py :/flash/launcher/
    ;;
  app|run)
    id="$2"
    # ランチャーと同じ手順で microSD をマウントしてから、同じ接続のままコピーする
    prep="import M5, os, launcher.core as c; M5.begin(); print('sd:', c.mount_sd())
try:
    os.mkdir('/sd/apps')
except OSError:
    pass"
    "${MP[@]}" exec "$prep" + fs cp -r "$ROOT/apps/$id" :/sd/apps/
    if [ "$1" = run ]; then
      "${MP[@]}" exec "import M5, launcher.core as c; M5.begin(); c.mount_sd(); c.launch(c._load_app('/sd/apps', '$id'))"
    fi
    ;;
  *)
    sed -n '2,8p' "$0"
    exit 1
    ;;
esac
