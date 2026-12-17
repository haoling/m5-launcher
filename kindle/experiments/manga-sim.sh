#!/bin/sh
# マンガアプリを PC（qemu-arm）で、偽の Ubooquity（fake-ubooquity.py）を相手に動かして画面を撮る。
#   kindle/experiments/manga-sim.sh "<タップ>" ['{"101": 2}']
#   タップは M5K_TAPS の形（"x,y;w1;x,y"。一覧は 540x960、読む画面は 632x840 の論理座標）。
#   2 つ目はサーバのしおりのはじめの値。KEEP=1 なら前回の端末の記録（sd/）を残す。
#   画面は $SIM/shots/shotNN.pgm（既定 SIM=/tmp/manga-sim）。
# 先に kindle/build.sh で micropython を作り、qemu-user と python3-pil を入れておく。
set -eu
R=$(cd "$(dirname "$0")/../.." && pwd)
S=${SIM:-/tmp/manga-sim}
PORT=${PORT:-8765}
rm -rf "$S/m5kindle" "$S/shots" "$S/tmp"
mkdir -p "$S/shots" "$S/tmp" "$S/docs"
[ "${KEEP:-0}" = 1 ] || rm -rf "$S/sd"
mkdir -p "$S/sd"
sh "$R/kindle/package.sh" "$S/p.tgz" manga >/dev/null
tar -C "$S" -xzf "$S/p.tgz"
python3 "$R/kindle/experiments/fake-ubooquity.py" "$PORT" "${2:-{\}}" &
SRV=$!
trap 'kill $SRV 2>/dev/null' EXIT
sleep 0.7
printf '{"url":"http://127.0.0.1:%s/ubooquity","user":"test","password":"pass"}\n' "$PORT" >"$S/server.json"
cd "$S/m5kindle"
export no_proxy=127.0.0.1 NO_PROXY=127.0.0.1
M5K_SIM=1 M5K_TAPS="$1" M5K_SHOTS="$S/shots" M5K_MANGA_SERVER="$S/server.json" M5K_TMP="$S/tmp" M5K_DOCS="$S/docs" \
  timeout 300 qemu-arm ./micropython -X heapsize=32M runtime/run_app.py "$S/m5kindle/apps/manga" "$S/sd" ${OPEN:-} 2>&1 | tail -20
echo "server marks: $(curl -s "http://127.0.0.1:$PORT/_marks")"
