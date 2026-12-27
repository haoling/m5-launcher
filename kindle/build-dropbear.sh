#!/bin/sh
# Kindle（armhf）向けに SSH サーバー dropbear を作る（リモート接続 remote.sh が使う。jobman などに頼らないため）。
#
#   kindle/build-dropbear.sh [作業ディレクトリ]   （既定は kindle/.build）
#
# 要るもの: zig（musl の静的リンクで作るため。pip install ziglang でも入る）か、ZIGCC に「zig cc」相当のコマンド、
#           git、make
# できるもの: <作業ディレクトリ>/out/dropbearmulti（dropbear・dropbearkey・scp 入り、静的リンク）
#
# Kindle の glibc 2.20 と静的リンクの glibc は相性が悪い（root の情報を引く getpwnam が NSS の共有ライブラリを
# 要る）ので、musl で作る。
#
# 普通の dropbear との違い（下の localoptions.h とパッチ）:
# - authorized_keys の権限を調べない。/mnt/us（vfat）では権限が表せず、いつも「書き込める」に見えて弾かれるため
#   （jobman の dropbear も同じ）。置き場所は -D で渡す
# - パスワードでは入れない（鍵だけ）
# - シェルの PATH に /var/tmp/m5k-ssh/bin を足す（remote.sh がそこに scp を置く。scp -O で使える）
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
WORK=${1:-$HERE/.build}
DROPBEAR_TAG=DROPBEAR_2026.95

if [ -z "${ZIGCC:-}" ]; then
  if command -v zig >/dev/null 2>&1; then ZIGCC="zig cc"; else ZIGCC="python3 -m ziglang cc"; fi
fi
CC="$ZIGCC -target arm-linux-musleabihf -mcpu=cortex_a7"

mkdir -p "$WORK/out"
cd "$WORK"
rm -rf dropbear
git clone -q --depth 1 -b "$DROPBEAR_TAG" https://github.com/mkj/dropbear dropbear
cd dropbear

cat >localoptions.h <<'EOF'
#define DROPBEAR_SVR_PASSWORD_AUTH 0
#define DROPBEAR_X11FWD 0
#define DROPBEAR_DSS 0
#define DEFAULT_PATH "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/var/tmp/m5k-ssh/bin"
EOF

# authorized_keys の権限を調べない（上の説明）
grep -q '^static int checkpubkeyperms() {$' src/svr-authpubkey.c
sed -i 's/^static int checkpubkeyperms() {$/static int checkpubkeyperms() {\n\tif (1) return DROPBEAR_SUCCESS; \/* m5kindle: vfat *\//' src/svr-authpubkey.c

CC="$CC" LDFLAGS="-s" ./configure --host=arm-linux-musleabihf --enable-static --disable-zlib --disable-pam \
  --disable-lastlog --disable-utmp --disable-utmpx --disable-wtmp --disable-wtmpx \
  --disable-pututline --disable-pututxline --disable-harden >configure.log 2>&1 \
  || { tail -30 configure.log; exit 1; }
make -j"$(nproc)" PROGRAMS="dropbear dropbearkey scp" MULTI=1 STATIC=1 >make.log 2>&1 || { tail -30 make.log; exit 1; }
cp dropbearmulti "$WORK/out/dropbearmulti"
ls -l "$WORK/out/dropbearmulti"
