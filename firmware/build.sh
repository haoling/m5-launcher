#!/usr/bin/env bash
# UIFlow2（uiflow-micropython）にランチャーを組み込んだファームを作る。
#
#   firmware/build.sh <BOARD> <出力ファイル>
#   例: firmware/build.sh M5STACK_Core2 build/firmware/core2.bin
#
# 環境変数:
#   WORK  uiflow-micropython を置く場所（既定: build/uiflow-micropython）
#
# ESP-IDF の用意から行うので、初回はかなり時間がかかる（GitHub Actions 向け）。
set -euo pipefail

BOARD="$1"
OUT="$2"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REF="$(cat "$ROOT/firmware/uiflow-version.txt")"
WORK="${WORK:-$ROOT/build/uiflow-micropython}"
mkdir -p "$(dirname "$OUT")"
OUT="$(cd "$(dirname "$OUT")" && pwd)/$(basename "$OUT")"

# 1. UIFlow2 のソースを取得
#    （キャッシュから esp-idf/ だけが先に戻っていることがあるので clone ではなく fetch で取る）
if [ ! -d "$WORK/.git" ]; then
  mkdir -p "$WORK"
  git -C "$WORK" init -q
  git -C "$WORK" remote add origin https://github.com/m5stack/uiflow-micropython.git
  git -C "$WORK" fetch -q --depth 1 origin "refs/tags/$REF:refs/tags/$REF"
  git -C "$WORK" checkout -q "$REF"
fi

# 2. ユーザー領域（/flash）にランチャーと内蔵アプリを入れる
"$ROOT/firmware/overlay.sh" "$WORK/m5stack/fs/user"

# 3. ESP-IDF を用意してビルド
cd "$WORK"
# shellcheck disable=SC1091
source tools/ci.sh
ci_esp32_idf555_setup
# shellcheck disable=SC1091
source esp-idf/export.sh
pip install future
make -C m5stack submodules
make -C m5stack patch
"$ROOT/firmware/fonts.sh" "$WORK" "$BOARD"
"$ROOT/firmware/paper-boot.sh" "$WORK"
"$ROOT/firmware/canvas-zoom.sh" "$WORK"
"$ROOT/firmware/boot-trace.sh" "$WORK"
"$ROOT/firmware/paper-fast-boot.sh" "$WORK"
make -C m5stack littlefs
make -C m5stack BOARD="$BOARD" pack_all

# pack_all の出力（uiflow-<git>.bin、0x0 から書き込む 1 ファイル）
cp "$(ls -t m5stack/build-"$BOARD"/uiflow-*.bin | grep -v sx- | head -1)" "$OUT"
echo "built: $OUT"
