#!/usr/bin/env bash
# UIFlow2 の M5.Lcd.FONTS に、小さい日本語フォント EFontJA12 を足す。
#
#   firmware/fonts.sh <uiflow-micropython のパス>
#
# UIFlow2 2.5.5 の日本語フォントは 24 ドットだけで、Core2（320x240）のコンソールでは
# 数行しか入らない。M5GFX には efont の 10〜24 ドットが入っているので、そのうち
# 12 ドットを使えるようにする（約 300KB）。16 ドット（約 470KB）も足すと、Core2 では
# ファームの読み出し専用領域（drom0_0_seg）からはみ出してリンクできない。
# 何度実行しても同じ結果になる。
set -euo pipefail

SRC="$1/m5stack"
CPP="$SRC/components/M5Unified/mpy_m5gfx.cpp"
TABLE="$SRC/cmodules/m5unified/m5unified_gfx.c"

if grep -q gfx_font_efontJA_12_obj "$CPP"; then
  echo "fonts: already added"
  exit 0
fi

cat >> "$CPP" <<'CPP'

// m5-launcher: 小さい日本語フォント（C から参照するので extern "C" で定義する）
extern "C" const font_obj_t gfx_font_efontJA_12_obj = {{ &mp_type_object }, &m5gfx::fonts::efontJA_12 };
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
              "\n" + head)
s = s.replace(tail, "    { MP_ROM_QSTR(MP_QSTR_EFontJA12), MP_ROM_PTR(&gfx_font_efontJA_12_obj) },\n" + tail)
open(path, "w").write(s)
PY
echo "fonts: added EFontJA12"
