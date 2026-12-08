#!/usr/bin/env bash
# M5Paper の起動（電源 ON・machine.reset()・ランチャーへ戻る）を速くする。
#
#   firmware/paper-fast-boot.sh <uiflow-micropython のパス>
#
# tools/boottime.py で測ると、ランチャーの画面が出るまで約 6 秒のうち、次の 2 つが大きかった。
#
# 1. 画面の初期化（M5.begin）が 2 回走る（それぞれ約 1.1 秒）
#    UIFlow2 は Python が動く前に C の board_init() で M5.begin() を呼び、Python から
#    M5.begin() を呼ぶと、もう一度最初から初期化し直す。M5Paper では初期化のたびに
#    画面のコントローラー（IT8951）をリセットして、起き上がるのを待つ（M5GFX の判別処理）。
#    M5Paper（BOARD_ID 7）で C 側の初期化が済んでいれば、Python の M5.begin(cfg) は
#    本体の初期化を飛ばし、cfg のうち board_init() と違う使い方をするものだけを行う:
#      clear_display    画面を消す（もともと m5_begin の後半で消している）
#      disable_rtc_irq  RTC の割り込みの設定と「鳴った」印を消す
#      output_power     Grove の 5V を出すかどうか（もともと m5_begin が設定している）
#    それ以外（ボタンのコールバックの初期化、既定のフォントなど）は、もとのまま行う。
#
# 2. ファームが動き始める前に約 1.7 秒かかる
#    - PSRAM のメモリテストをしない（CONFIG_SPIRAM_MEMTEST）
#    - ブートローダーが、起動のたびにファーム全体を検証しない
#      （CONFIG_BOOTLOADER_SKIP_VALIDATE_ALWAYS。UIFlow2 はディープスリープから戻るときだけ省いている）
#    代わりに、PSRAM が壊れていても、ファームが書き込みの途中で壊れていても、起動時には気づけない。
#
# make -C m5stack patch の後に呼ぶ。何度実行しても同じ結果になる。
set -euo pipefail

CPP="$1/m5stack/components/M5Unified/mpy_m5unified.cpp"
SDK="$1/m5stack/boards/M5STACK_Paper/sdkconfig.board"
MARK='m5-launcher: paper-fast-boot'

# 1. Python の M5.begin() で、M5Paper の本体の初期化を繰り返さない
if ! grep -qF "$MARK" "$CPP"; then
  python3 - "$CPP" "$MARK" <<'EOF'
import sys

path, mark = sys.argv[1], sys.argv[2]
s = open(path).read()


def once(old, new):
    global s
    if s.count(old) != 1:
        sys.exit("paper-fast-boot: %s に想定した行がありません: %r" % (path, old))
    s = s.replace(old, new)


once("""    // initial
    M5.begin(cfg);
    M5.Power.setExtOutput(cfg.output_power);
""", """    // initial
    #if BOARD_ID == 7 // %s
    // C の board_init() で初期化済みなら、本体（画面の IT8951 のリセットと判別）を初期化し直さない
    bool m5_already_begun = (M5.getBoard() == m5::board_t::board_M5Paper);
    if (m5_already_begun) {
        if (cfg.disable_rtc_irq && M5.Rtc.isEnabled()) {
            // board_init() は本体内部の I2C を M5Unified から外して ESP-IDF のバス（in_i2c_init）に
            // しているので、RTC に触る間だけ M5Unified に付け直す（M5GFX はそのバスを借りるだけ）。
            // 下の release・in_i2c_init で、もとの状態に戻る
            M5.In_I2C.begin(I2C_NUM_1, M5.getPin(m5::pin_name_t::in_i2c_sda), M5.getPin(m5::pin_name_t::in_i2c_scl));
            M5.Rtc.disableIRQ();
        }
    } else {
        M5.begin(cfg);
    }
    #else
    M5.begin(cfg);
    #endif
    M5.Power.setExtOutput(cfg.output_power);
""" % mark)
open(path, "w").write(s)
EOF
fi
[ "$(grep -cF "$MARK" "$CPP")" = 1 ] || { echo "paper-fast-boot: $CPP への書き込みが足りません" >&2; exit 1; }

# 2. M5Paper の ESP-IDF の設定（sdkconfig.board は SDKCONFIG_DEFAULTS の最後なので、ここが勝つ）
if ! grep -qF "$MARK" "$SDK"; then
  cat >>"$SDK" <<EOF

# $MARK: 起動を速くする（PSRAM のメモリテストと、起動のたびのファームの検証をしない）
# CONFIG_SPIRAM_MEMTEST is not set
CONFIG_BOOTLOADER_SKIP_VALIDATE_ALWAYS=y
EOF
fi
echo "paper-fast-boot: single M5.begin, no PSRAM memtest, no image validation on boot"
