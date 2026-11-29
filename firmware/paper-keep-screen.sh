#!/usr/bin/env bash
# M5Paper で、電源を入れたときに画面を消さないようにする。
#
#   firmware/paper-keep-screen.sh <uiflow-micropython のパス>
#
# UIFlow2 は Python が動き出す前に、C の board_init() で M5.begin() を呼ぶ。このとき
# clear_display が有効なので、電子ペーパーの画面全体が白→黒→白と書き換わる。
# 時計アプリは電源を切って RTC のアラームで起きるたびに描き直すので、これが毎回の
# 点滅になる。UIFlow2 自身も PaperColor（28）・PaperMono（29）ではこの消去をしていない
# ので、M5Paper（BOARD_ID 7）も同じ扱いにする。
# 画面を消すのは Python 側（ランチャーの M5.begin()）に任せる。ランチャーはふつうに起動する
# ときは消し、続きから起動するアプリ（時計）のときは消さない（device/launcher/__init__.py）。
# 何度実行しても同じ結果になる。
set -euo pipefail

FILE="$1/m5stack/board.cpp"
OLD='#if defined(BOARD_ID) && (BOARD_ID == 28 || BOARD_ID == 29)'
NEW='#if defined(BOARD_ID) \&\& (BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)'
if ! grep -qF '(BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)' "$FILE"; then
  grep -qF "$OLD" "$FILE" || { echo "paper-keep-screen: $FILE に想定した行がありません" >&2; exit 1; }
  sed -i "s/^#if defined(BOARD_ID) && (BOARD_ID == 28 || BOARD_ID == 29)\$/$NEW/" "$FILE"
fi
grep -qF '(BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)' "$FILE"
echo "paper-keep-screen: board_init() does not clear the M5Paper screen"
