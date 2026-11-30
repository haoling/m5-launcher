#!/usr/bin/env bash
# ファームのユーザー領域（/flash）に入れるファイルを、指定したディレクトリへ並べる。
#
#   firmware/overlay.sh <fs/user のパス>
#
# ファームに入れるのは起動に要る 3 つだけ:
#   /flash/boot.py       起動メニューを出さない boot.py
#   /flash/main.py       ランチャーを呼ぶ。無ければ installer.py を呼ぶ
#   /flash/installer.py  初回起動で、ランチャー本体と内蔵アプリを Wi-Fi で配信元から取ってくる
# ランチャー本体（launcher/）と内蔵アプリはファームに入れない（変えてもファームを作り直さないため）。
set -euo pipefail

DEST="$1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

mkdir -p "$DEST/apps"
rm -f "$DEST/apps/helloworld.py"   # UIFlow2 のサンプルは使わない
rm -rf "$DEST/launcher" "$DEST/apps/sync"   # 以前のビルドで入れたもの
cp "$ROOT/device/boot.py" "$ROOT/device/main.py" "$ROOT/device/installer.py" "$DEST/"
