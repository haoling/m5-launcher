#!/bin/sh
# Kindle に置くパッケージ（m5kindle/）を作る。先に build.sh で micropython を作っておく。
#   kindle/package.sh <出力 .tar.gz> [アプリの id ...]   （既定は hashi）
#   展開すると m5kindle/ になる。Kindle の /mnt/us/ で展開し、sh /mnt/us/m5kindle/run.sh hashi で起動。
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
OUT=$1
shift
APPS=${*:-hashi}
TMP=$(mktemp -d)
P=$TMP/m5kindle
mkdir -p "$P/runtime/launcher" "$P/runtime/sync" "$P/apps"
cp "$HERE/.build/out/micropython" "$P/"
cp "$HERE/runtime/run.sh" "$P/"
cp "$HERE/runtime/M5.py" "$HERE/runtime/os.py" "$HERE/runtime/run_app.py" "$P/runtime/"
cp "$HERE/runtime/launcher/"*.py "$P/runtime/launcher/"
cp "$ROOT/device/launcher/gfx.py" "$P/runtime/launcher/"   # 描画の小物は M5Paper と同じもの
cp "$HERE/runtime/sync/main.py" "$P/runtime/sync/"
cp "$ROOT/apps/sync/icon.png" "$P/runtime/sync/"
# なめらかな字（tools/make_kindle_fonts.py で build/kindle-fonts に作っておく。無ければ入れない）
[ -d "$ROOT/build/kindle-fonts" ] && cp -r "$ROOT/build/kindle-fonts" "$P/fonts"
for a in $APPS; do
  cp -r "$ROOT/apps/$a" "$P/apps/$a"
done
tar -C "$TMP" -czf "$OUT" m5kindle
rm -rf "$TMP"
ls -l "$OUT"
