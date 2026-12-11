#!/usr/bin/env bash
# MicroPython のキャンバス（M5.Lcd.newCanvas）に、拡大して画面へ送る pushRotateZoom と、
# 中身の画素を取り出す getBuffer（下の 3.）を足す。
#
#   firmware/canvas-zoom.sh <uiflow-micropython のパス>
#
# UIFlow2 のキャンバスには等倍で送る push(x, y) しか無い。M5GFX（LGFX_Sprite）には
# pushRotateZoom があるので、それを呼ぶだけのものを足す:
#
#   canvas.pushRotateZoom(x, y, angle, zoom_x, zoom_y)
#     キャンバスの真ん中（幅・高さの半分）を、親（M5.Lcd）の (x, y) に合わせて、
#     angle 度回し、zoom_x・zoom_y 倍に拡大して描く。
#
# 時計アプリが、背景の JPEG を縦横半分（デコーダの 1/2 の間引き）でキャンバスに読み、
# 2 倍にして画面に送るのに使う（apps/clock/clock_face.py。このメソッドが無いファームでは使わない）。
#
# make -C m5stack patch の後に呼ぶ（M5GFX・M5Unified のサブモジュールではなく、
# UIFlow2 自身のファイルを書き換えるので、patch / unpatch には触られない）。
# 何度実行しても同じ結果になる。
set -euo pipefail

CPP="$1/m5stack/components/M5Unified/mpy_m5gfx.cpp"
C="$1/m5stack/cmodules/m5unified/m5unified_gfx.c"
MARK='// m5-launcher: pushRotateZoom'

# 1. C++ の本体（gfx_push の直後に足す）
if ! grep -qF "$MARK" "$CPP"; then
  [ "$(grep -c '^mp_obj_t gfx_push(mp_obj_t self, mp_obj_t x, mp_obj_t y) {$' "$CPP")" = 1 ] \
    || { echo "canvas-zoom: $CPP に想定した行がありません（gfx_push）" >&2; exit 1; }
  python3 - "$CPP" "$MARK" <<'EOF'
import sys
path, mark = sys.argv[1], sys.argv[2]
s = open(path).read()
anchor = "mp_obj_t gfx_push(mp_obj_t self, mp_obj_t x, mp_obj_t y) {"
i = s.index(anchor)
end = s.index("\n}\n", i) + 3
add = '''
%s
mp_obj_t gfx_pushRotateZoom(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum {ARG_x, ARG_y, ARG_angle, ARG_zoomX, ARG_zoomY};
    const mp_arg_t allowed_args[] = {
        { MP_QSTR_x,     MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = mp_const_none } },
        { MP_QSTR_y,     MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = mp_const_none } },
        { MP_QSTR_angle, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = mp_const_none } },
        { MP_QSTR_zoomX, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = mp_const_none } },
        { MP_QSTR_zoomY, MP_ARG_OBJ | MP_ARG_REQUIRED, {.u_obj = mp_const_none } },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed_args)];
    mp_arg_parse_all(n_args - 1, pos_args + 1, kw_args, MP_ARRAY_SIZE(allowed_args), allowed_args, args);

    auto gfx = getGfx(&pos_args[0]);
    if (gfx) {
        ((M5Canvas *)gfx)->pushRotateZoom(
            mp_obj_get_float(args[ARG_x].u_obj), mp_obj_get_float(args[ARG_y].u_obj),
            mp_obj_get_float(args[ARG_angle].u_obj),
            mp_obj_get_float(args[ARG_zoomX].u_obj), mp_obj_get_float(args[ARG_zoomY].u_obj));
    }
    return mp_const_none;
}
''' % mark
s = s[:end] + add + s[end:]
open(path, "w").write(s)
EOF
fi
grep -qF "$MARK" "$CPP"

# 2. MicroPython のキャンバスの型に登録する
if ! grep -qF "$MARK" "$C"; then
  [ "$(grep -c '^MAKE_METHOD_2(gfx, push);$' "$C")" = 1 ] \
    || { echo "canvas-zoom: $C に想定した行がありません（MAKE_METHOD_2 push）" >&2; exit 1; }
  [ "$(grep -c '^    MAKE_TABLE(gfx, push),$' "$C")" = 1 ] \
    || { echo "canvas-zoom: $C に想定した行がありません（MAKE_TABLE push）" >&2; exit 1; }
  sed -i "s|^MAKE_METHOD_2(gfx, push);\$|MAKE_METHOD_2(gfx, push);\nMAKE_METHOD_KW(gfx, pushRotateZoom, 1); $MARK|" "$C"
  sed -i "s|^    MAKE_TABLE(gfx, push),\$|    MAKE_TABLE(gfx, push),\n    MAKE_TABLE(gfx, pushRotateZoom), $MARK|" "$C"
fi
[ "$(grep -cF "$MARK" "$C")" = 2 ]

# 3. キャンバスの中身（画素の並び）を bytearray で返す getBuffer を足す
#
#   canvas.getBuffer()
#     スプライトのメモリの写しを返す（16 ビットなら 1 画素 2 バイト、上位バイトから）。
#     作れていなければ None。
#
# 時計アプリが、背景を間引いて読んだ画素を取り出し、小さい JPEG のキャッシュにするのに使う
# （apps/clock/clock_bgcache.py。このメソッドが無いファームではキャッシュを作らない）。
MARK2='// m5-launcher: getBuffer'
if ! grep -qF "$MARK2" "$CPP"; then
  python3 - "$CPP" "$MARK2" <<'EOF2'
import sys
path, mark = sys.argv[1], sys.argv[2]
s = open(path).read()
anchor = "mp_obj_t gfx_push(mp_obj_t self, mp_obj_t x, mp_obj_t y) {"
i = s.index(anchor)
end = s.index("\n}\n", i) + 3
add = '''
%s
mp_obj_t gfx_getBuffer(mp_obj_t self) {
    auto gfx = getGfx(&self);
    if (gfx) {
        auto canvas = (M5Canvas *)gfx;
        void *buf = canvas->getBuffer();
        if (buf) {
            return mp_obj_new_bytearray(canvas->bufferLength(), buf);
        }
    }
    return mp_const_none;
}
''' % mark
s = s[:end] + add + s[end:]
open(path, "w").write(s)
EOF2
fi
grep -qF "$MARK2" "$CPP"
if ! grep -qF "$MARK2" "$C"; then
  sed -i "s|^MAKE_METHOD_2(gfx, push);\$|MAKE_METHOD_2(gfx, push);\nMAKE_METHOD_0(gfx, getBuffer); $MARK2|" "$C"
  sed -i "s|^    MAKE_TABLE(gfx, push),\$|    MAKE_TABLE(gfx, push),\n    MAKE_TABLE(gfx, getBuffer), $MARK2|" "$C"
fi
[ "$(grep -cF "$MARK2" "$C")" = 2 ]

# 4. QSTR（引数の名前）は MicroPython のビルドがソースから拾うので、足すものは無い
echo "canvas-zoom: added Canvas.pushRotateZoom, Canvas.getBuffer"
