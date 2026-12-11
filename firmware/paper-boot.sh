#!/usr/bin/env bash
# M5Paper の起動処理（UIFlow2 の C の board_init()）を時計アプリ向けに変える。
#
#   firmware/paper-boot.sh <uiflow-micropython のパス>
#
# UIFlow2 は Python が動き出す前に board_init() で M5.begin() を呼ぶ。M5Paper（BOARD_ID 7）では:
#
# 1. 画面を消さない（clear_display = false）
#    消すと電子ペーパーの画面全体が白→黒→白と書き換わり、時計が RTC のアラームで起きるたびに
#    点滅する。UIFlow2 自身も PaperColor（28）・PaperMono（29）では消していない。
#    画面を消すかどうかは Python 側（ランチャーの M5.begin()）に任せる。M5Paper のランチャーは
#    「画面をきれいにする」で起動し直すときだけ消す（ふつうの起動では、1 ページ目を全面の書き換えで
#    描くので消さない。続きから起動するアプリ（時計）のときも消さない。device/launcher/__init__.py）。
#
# 2. RTC の割り込みの設定と「鳴った」印を消さない（disable_rtc_irq = false）
#    消されると、時計アプリが「アラームで電源が入ったのか、ダイヤルや USB で入ったのか」を
#    見分けられない。印を見て消すのは時計アプリ（apps/clock/clock_power.py）、ふつうに起動するときは
#    ランチャーの M5.begin() が消す。
#
# 何度実行しても同じ結果になる。
set -euo pipefail

FILE="$1/m5stack/board.cpp"

# 1. 画面を消さない
OLD='#if defined(BOARD_ID) && (BOARD_ID == 28 || BOARD_ID == 29)'
NEW='#if defined(BOARD_ID) \&\& (BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)'
if ! grep -qF '(BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)' "$FILE"; then
  grep -qF "$OLD" "$FILE" || { echo "paper-boot: $FILE に想定した行がありません（clear_display）" >&2; exit 1; }
  sed -i "s/^#if defined(BOARD_ID) && (BOARD_ID == 28 || BOARD_ID == 29)\$/$NEW/" "$FILE"
fi
grep -qF '(BOARD_ID == 7 || BOARD_ID == 28 || BOARD_ID == 29)' "$FILE"

# 2. RTC の割り込みを消さない（M5.begin(cfg) の直前に入れる）
MARK='cfg.disable_rtc_irq = false; // m5-launcher'
if ! grep -qF "$MARK" "$FILE"; then
  [ "$(grep -c '^        M5.begin(cfg);$' "$FILE")" = 1 ] || { echo "paper-boot: $FILE に想定した行がありません（M5.begin）" >&2; exit 1; }
  sed -i "s|^        M5.begin(cfg);\$|#if defined(BOARD_ID) \&\& (BOARD_ID == 7)\n        $MARK\n#endif\n        M5.begin(cfg);|" "$FILE"
fi
grep -qF "$MARK" "$FILE"
echo "paper-boot: board_init() keeps the M5Paper screen and RTC IRQ flags"
