#!/usr/bin/env bash
# UIFlow2 のフォントを m5-launcher 向けに入れ替える。
#
#   firmware/fonts.sh <uiflow-micropython のパス> <BOARD>
#
# - 中国語・韓国語の 24 ドットフォント（EFontCN24 / EFontKR24）を外す
# - 小さい日本語フォント EFontJA12 / EFontJA16 を M5.Lcd.FONTS に足す
#
# UIFlow2 2.5.5 の日本語フォントは 24 ドットだけで、Core2（320x240）のコンソールでは
# 数行しか入らない。M5GFX には efont の 10〜24 ドットが入っているので、そのうち
# 12 / 16 ドット（約 300KB + 470KB）を使えるようにする。
# ESP32 では定数データ（フォントの字形など）は 4MB の窓（drom0_0_seg）に収める必要があり、
# Core2 ではそのまま足すと 91KB はみ出す。使わない中国語・韓国語フォントを外して空ける。
# 何度実行しても同じ結果になる。
set -euo pipefail

SRC="$1/m5stack"
BOARD="$2"
CPP="$SRC/components/M5Unified/mpy_m5gfx.cpp"
TABLE="$SRC/cmodules/m5unified/m5unified_gfx.c"
BOARD_CMAKE="$SRC/boards/$BOARD/mpconfigboard.cmake"
LV_CONF="$SRC/cmodules/lv_binding_micropython/lv_conf.h"

# 中国語・韓国語フォントを外す
sed -i \
  -e 's/^set(FONT_ALIBABAPUHUITI_CN24 1)/set(FONT_ALIBABAPUHUITI_CN24 0)/' \
  -e 's/^set(FONT_ALIBABASANS_KR24 1)/set(FONT_ALIBABASANS_KR24 0)/' \
  "$BOARD_CMAKE"
grep -q '^set(FONT_ALIBABAPUHUITI_CN24 0)' "$BOARD_CMAKE"
grep -q '^set(FONT_ALIBABASANS_KR24 0)' "$BOARD_CMAKE"
# LVGL にも同じフォントが登録されていて（lv.AlibabaPuHuiTi_CN24 など）、
# 上の設定だけでは字形データがファームに残るので、登録も外す（make patch の後に行うこと）
sed -i \
  -e 's/ *LV_FONT_DECLARE(AlibabaPuHuiTi_CN24)//' \
  -e 's/ *LV_FONT_DECLARE(AlibabaSans_KR24)//' \
  "$LV_CONF"
grep -q '^#define LV_FONT_CUSTOM_DECLARE LV_FONT_DECLARE(AlibabaSans_JP24)$' "$LV_CONF"
echo "fonts: removed CN24 / KR24 ($BOARD)"

if grep -q gfx_font_efontJA_12_obj "$CPP"; then
  echo "fonts: EFontJA12 / EFontJA16 already added"
  exit 0
fi

cat >> "$CPP" <<'CPP'

// m5-launcher: 小さい日本語フォント（C から参照するので extern "C" で定義する）
extern "C" const font_obj_t gfx_font_efontJA_12_obj = {{ &mp_type_object }, &m5gfx::fonts::efontJA_12 };
extern "C" const font_obj_t gfx_font_efontJA_16_obj = {{ &mp_type_object }, &m5gfx::fonts::efontJA_16 };
CPP

python3 - "$TABLE" <<'PY'
import sys
path = sys.argv[1]
s = open(path).read()
head = "static const mp_rom_map_elem_t fonts_member_table[] = {"
tail = "    /* *FORMAT-ON* */\n};\nstatic MP_DEFINE_CONST_DICT(fonts_member,"
assert s.count(head) == 1 and s.count(tail) == 1, "fonts table not found"
s = s.replace(head, "// m5-launcher: 小さい日本語フォント\n"
              "extern const font_obj_t gfx_font_efontJA_12_obj;\n"
              "extern const font_obj_t gfx_font_efontJA_16_obj;\n\n" + head)
s = s.replace(tail, "    { MP_ROM_QSTR(MP_QSTR_EFontJA12), MP_ROM_PTR(&gfx_font_efontJA_12_obj) },\n"
              "    { MP_ROM_QSTR(MP_QSTR_EFontJA16), MP_ROM_PTR(&gfx_font_efontJA_16_obj) },\n" + tail)
open(path, "w").write(s)
PY
echo "fonts: added EFontJA12 / EFontJA16"
