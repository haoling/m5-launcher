#!/usr/bin/env bash
# 起動のどこで時間がかかっているかを見るため、C 側の起動の節目で時刻を UART に出す。
#
#   firmware/boot-trace.sh <uiflow-micropython のパス>
#
# 出すのは次の行（ミリ秒は esp_timer の値。アプリ（ファーム）が動き始めてからの時間で、
# MicroPython の time.ticks_ms() と同じ基準）:
#
#   boot: [12] start (reset 3)      boardctrl_startup の最初。reset は esp_reset_reason()
#                                   （1: 電源 ON、3: machine.reset()、4: 例外、8: ディープスリープ…）
#   boot: [345] board_init done     M5.begin（画面の初期化を含む）が終わった
#   boot: [350] power_init done     NVS を開いて、電源まわりを設定し終わった
#   boot: [360] _boot.py            frozen の _boot.py（ファイルシステムのマウントなど）を始める
#
# これより前（ROM・ブートローダー・イメージの検証・PSRAM のメモリテスト）は端末の中からは測れない
# ので、tools/boottime.py でパソコン側の時刻を付けて見る。
#
# make -C m5stack patch の後に呼ぶ（UIFlow2 自身の m5stack/main.c を書き換える）。
# 何度実行しても同じ結果になる。
set -euo pipefail

FILE="$1/m5stack/main.c"
MARK='// m5-launcher: boot-trace'

if ! grep -qF "$MARK" "$FILE"; then
  python3 - "$FILE" "$MARK" <<'EOF'
import sys

path, mark = sys.argv[1], sys.argv[2]
s = open(path).read()


def once(old, new):
    global s
    if s.count(old) != 1:
        sys.exit("boot-trace: %s に想定した行がありません: %r" % (path, old))
    s = s.replace(old, new)


T = "(long)(esp_timer_get_time() / 1000)"
once('#include "esp_system.h"\n',
     '#include "esp_system.h"\n#include "esp_timer.h" %s\n' % mark)
once("void boardctrl_startup(void) {\n",
     "void boardctrl_startup(void) {\n"
     '    printf("boot: [%%ld] start (reset %%d)\\n", %s, (int)esp_reset_reason()); %s\n' % (T, mark))
once("    board_init();\n",
     "    board_init();\n"
     '    printf("boot: [%%ld] board_init done\\n", %s); %s\n' % (T, mark))
once("    power_init();\n",
     "    power_init();\n"
     '    printf("boot: [%%ld] power_init done\\n", %s); %s\n' % (T, mark))
once('    pyexec_frozen_module("_boot.py", false);\n',
     '    printf("boot: [%%ld] _boot.py\\n", %s); %s\n'
     '    pyexec_frozen_module("_boot.py", false);\n' % (T, mark))
open(path, "w").write(s)
EOF
fi
[ "$(grep -cF "$MARK" "$FILE")" = 5 ] || { echo "boot-trace: $FILE への書き込みが足りません" >&2; exit 1; }
echo "boot-trace: main.c prints boot timestamps"
