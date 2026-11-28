#!/usr/bin/env bash
# ファームのユーザー領域（/flash）に入れるファイルを、指定したディレクトリへ並べる。
#
#   firmware/overlay.sh <fs/user のパス>
#
# /flash/boot.py           起動メニューを出さない boot.py
# /flash/main.py           ランチャーを呼ぶだけの main.py
# /flash/launcher/         ランチャー本体
# /flash/apps/<id>/        内蔵アプリ（app.json に "builtin": true のもの）
set -euo pipefail

DEST="$1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

mkdir -p "$DEST/apps"
rm -f "$DEST/apps/helloworld.py"   # UIFlow2 のサンプルは使わない
cp "$ROOT/device/boot.py" "$ROOT/device/main.py" "$DEST/"
rm -rf "$DEST/launcher"
cp -r "$ROOT/device/launcher" "$DEST/launcher"
find "$DEST/launcher" -name '__pycache__' -prune -exec rm -rf {} +

for app in "$ROOT"/apps/*/; do
  id="$(basename "$app")"
  if python3 -c 'import json,sys; sys.exit(0 if json.load(open(sys.argv[1])).get("builtin") else 1)' "$app/app.json"; then
    rm -rf "$DEST/apps/$id"
    cp -r "$app" "$DEST/apps/$id"
    echo "builtin app: $id"
  fi
done
