#!/bin/sh
# Kindle（kindlehf: armhf、FW 5.16.3 以降）向けに MicroPython（unix 版）を作る。
#
#   kindle/build.sh [作業ディレクトリ]   （既定は kindle/.build）
#
# 要るもの: arm-linux-gnueabihf-gcc（Ubuntu なら gcc-arm-linux-gnueabihf）、git、make、cmake、python3
# できるもの: <作業ディレクトリ>/out/micropython（静的リンク。Kindle の glibc 2.20 に依存しない）
#
# FBInk と MicroPython は、下の版を GitHub から取ってくる。
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${1:-$HERE/.build}
CROSS=${CROSS:-arm-linux-gnueabihf}
MP_TAG=v1.27.0                                    # tools/mpy-cross-version.txt に合わせる
FBINK_REV=bab62e9                                 # NiLuJe/FBInk master（2026-11-26）
FONT8X8_REV=fa74831b9076805271cdedc0ee12137aa548e524
STB_REV=dfa32facac4a16184dd66f8e482bf15a678f2bf3
M5GFX_REV=504242a                                 # m5stack/M5GFX master（2026-11-29）
JPEGTURBO_TAG=3.2.1                               # libjpeg-turbo（マンガのページの展開。NEON で速い）

mkdir -p "$WORK" "$WORK/out"
cd "$WORK"

# --- FBInk（字体 8x8・図形・画像の最小構成。OT 字体と i2c は使わない）
if [ ! -d fbink ]; then
  git clone -q https://github.com/NiLuJe/FBInk fbink
  git -C fbink checkout -q "$FBINK_REV"
  # font8x8 と stb だけ要る（i2c-tools・libevdev は Kobo 用）
  git clone -q https://github.com/NiLuJe/font8x8 fbink/font8x8
  git -C fbink/font8x8 checkout -q "$FONT8X8_REV"
  git clone -q https://github.com/NiLuJe/stb fbink/stb
  git -C fbink/stb checkout -q "$STB_REV"
fi
touch fbink/libi2c.built
make -C fbink -j"$(nproc)" staticlib KINDLE=1 MINIMAL=1 FONTS=1 DRAW=1 BITMAP=1 IMAGE=1 CROSS_TC="$CROSS" >/dev/null

# --- M5GFX（M5.Lcd と同じ描き方・字体のため。ソースを MicroPython に組み込む）
if [ ! -d m5gfx ]; then
  git clone -q https://github.com/m5stack/M5GFX m5gfx
  git -C m5gfx checkout -q "$M5GFX_REV"
fi

# --- libjpeg-turbo（静的ライブラリ。i.MX7 の NEON を使う）
if [ ! -f jpegturbo/out/lib/libjpeg.a ]; then
  [ -d jpegturbo/src ] || git clone -q --depth 1 -b "$JPEGTURBO_TAG" https://github.com/libjpeg-turbo/libjpeg-turbo jpegturbo/src
  cmake -S jpegturbo/src -B jpegturbo/build -G "Unix Makefiles" \
    -DCMAKE_SYSTEM_NAME=Linux -DCMAKE_SYSTEM_PROCESSOR=arm \
    -DCMAKE_C_COMPILER="$CROSS-gcc" -DCMAKE_C_FLAGS="-O2 -march=armv7-a -mfpu=neon -mfloat-abi=hard" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$WORK/jpegturbo/out" -DCMAKE_INSTALL_LIBDIR=lib \
    -DENABLE_SHARED=0 -DENABLE_STATIC=1 -DWITH_TURBOJPEG=0 -DWITH_SIMD=1 -DWITH_TOOLS=0 -DWITH_TESTS=0 >jpegturbo.log 2>&1 \
    || { tail -30 jpegturbo.log; exit 1; }
  make -C jpegturbo/build -j"$(nproc)" install >>jpegturbo.log 2>&1 || { tail -30 jpegturbo.log; exit 1; }
fi

# --- MicroPython（unix 版）
if [ ! -d micropython ]; then
  git clone -q --depth 1 -b "$MP_TAG" https://github.com/micropython/micropython micropython
  git -C micropython submodule update --init --depth 1 lib/micropython-lib lib/berkeley-db-1.xx
fi
make -C micropython/mpy-cross -j"$(nproc)" >/dev/null
make -C micropython/ports/unix -j"$(nproc)" \
  CROSS_COMPILE="$CROSS-" \
  MICROPY_PY_FFI=0 MICROPY_PY_BTREE=0 MICROPY_PY_SSL=0 MICROPY_SSL_AXTLS=0 MICROPY_PY_THREAD=0 \
  CWARN="-Wall -Wno-unused-parameter" USER_C_MODULES="$HERE/cmodules" FBINK_DIR="$WORK/fbink" M5GFX_DIR="$WORK/m5gfx" JPEG_DIR="$WORK/jpegturbo/out" \
  LDFLAGS_EXTRA="-static" >build.log 2>&1 || { tail -30 build.log; exit 1; }
cp micropython/ports/unix/build-standard/micropython out/micropython
"$CROSS-strip" out/micropython
ls -l out/micropython
