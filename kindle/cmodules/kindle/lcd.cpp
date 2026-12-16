// Kindle 用の MicroPython C 拡張 _lcd: M5GFX（LovyanGFX）のスプライトに描き、Kindle の画面へ拡大して出す。
//
// M5Paper の画面（縦 540x960、16 階調）と同じ大きさのスプライトに、M5.Lcd と同じ描き方で描く。
// flush() で、描いた範囲だけを Kindle の画面に合わせて拡大し（Oasis は 1.75 倍）、FBInk で反映する。
// Python 側の M5.py が、これを M5.Lcd の形にして見せる。
//
// 色は 0xRRGGBB（M5.Lcd と同じ）。スプライトは 8 ビットのグレースケールで持ち、出すときに 16 階調にする。

#include <stdint.h>
#include <string.h>

#include <lgfx/v1/LGFXBase.hpp>
#include <lgfx/v1/LGFX_Sprite.hpp>

extern "C" {
#include "py/obj.h"
#include "py/runtime.h"
#include "fbink.h"
int kindle_fbfd(void);
const FBInkConfig *kindle_fbcfg(void);
}

namespace {

constexpr int PW = 540;  // スプライト（M5Paper を縦にした大きさ）
constexpr int PH = 960;

lgfx::LGFX_Sprite *sp = nullptr;

// 画面の更新モード（M5GFX の epd_mode と同じ番号: 1 quality / 2 text / 3 fast / 4 fastest）
int epd_mode = 1;
int pending_mode = 0;  // 前回の flush から後に使われたうち、いちばんきれいなモード（0 = まだ無い）

// まだ画面に出していない範囲（スプライトの座標）
int dx0 = PW, dy0 = PH, dx1 = 0, dy1 = 0;

// Kindle の画面
int out_w = 0, out_h = 0, out_x = 0;  // 拡大後の大きさと、左の余白
int fb_w = 0, fb_h = 0;
uint8_t *outbuf = nullptr;

// 字体の番号: 12 / 16 / 24 は efont 日本語、1000 + 大きさは DejaVu（M5.Lcd.FONTS.DejaVu24 など）
const lgfx::IFont *font_for(int id) {
    switch (id) {
        case 1009: return &fonts::DejaVu9;
        case 1012: return &fonts::DejaVu12;
        case 1018: return &fonts::DejaVu18;
        case 1024: return &fonts::DejaVu24;
        case 1040: return &fonts::DejaVu40;
        case 1056: return &fonts::DejaVu56;
        case 1072: return &fonts::DejaVu72;
        case 12: return &fonts::efontJA_12;
        case 16: return &fonts::efontJA_16;
        default: return &fonts::efontJA_24;
    }
}
int cur_font = 24;

void need() {
    if (!sp) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("_lcd.init() first"));
    }
}

// 論理座標（回転あり）の矩形を、スプライトの座標にして「まだ出していない範囲」に足す
void mark(int x, int y, int w, int h) {
    if (w <= 0 || h <= 0) return;
    int r = sp->getRotation() & 3;
    int X, Y, W, H;
    switch (r) {
        case 0: X = x; Y = y; W = w; H = h; break;
        case 1: X = PW - (y + h); Y = x; W = h; H = w; break;
        case 2: X = PW - (x + w); Y = PH - (y + h); W = w; H = h; break;
        default: X = y; Y = PH - (x + w); W = h; H = w; break;
    }
    int x0 = X < 0 ? 0 : X, y0 = Y < 0 ? 0 : Y;
    int x1 = X + W > PW ? PW : X + W, y1 = Y + H > PH ? PH : Y + H;
    if (x0 >= x1 || y0 >= y1) return;
    if (x0 < dx0) dx0 = x0;
    if (y0 < dy0) dy0 = y0;
    if (x1 > dx1) dx1 = x1;
    if (y1 > dy1) dy1 = y1;
    if (!pending_mode || epd_mode < pending_mode) pending_mode = epd_mode;
}

void mark_all() { mark(-4096, -4096, 8192, 8192); }

uint32_t color(mp_obj_t o) { return (uint32_t)mp_obj_get_int_truncated(o); }
int I(mp_obj_t o) { return mp_obj_get_int(o); }

uint8_t wfm_for(int mode) {
    switch (mode) {
        case 2: return WFM_GL16;
        case 3: return WFM_DU;
        case 4: return WFM_A2;
        default: return WFM_GC16;
    }
}

}  // namespace

extern "C" {

// init(fb_w, fb_h): スプライトを作り、Kindle の画面の大きさから拡大率を決める
static mp_obj_t l_init(mp_obj_t w_in, mp_obj_t h_in) {
    fb_w = I(w_in);
    fb_h = I(h_in);
    if (!sp) {
        sp = new lgfx::LGFX_Sprite();
        sp->setColorDepth(lgfx::grayscale_8bit);
        if (!sp->createSprite(PW, PH)) {
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("createSprite"));
        }
        sp->fillScreen(0xFFFFFFu);
        sp->setFont(font_for(24));
        sp->setTextColor(0x000000u);
    }
    // 縦横比を保って画面に収める（Oasis 1264x1680 なら高さで決まり 945x1680、左右に 159 の余白）
    if ((long)fb_w * PH >= (long)fb_h * PW) {
        out_h = fb_h;
        out_w = (int)((long)PW * fb_h / PH);
    } else {
        out_w = fb_w;
        out_h = (int)((long)PH * fb_w / PW);
    }
    out_x = (fb_w - out_w) / 2;
    delete[] outbuf;
    outbuf = new uint8_t[(size_t)out_w * out_h];
    mark_all();
    mp_obj_t t[3] = {mp_obj_new_int(out_x), mp_obj_new_int(out_w), mp_obj_new_int(out_h)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(l_init_obj, l_init);

// flush(flash=False): まだ出していない範囲を拡大して画面に出す。出したら True
static mp_obj_t l_flush(size_t n_args, const mp_obj_t *args) {
    need();
    bool flash = n_args > 0 && mp_obj_is_true(args[0]);
    if (dx0 >= dx1 || dy0 >= dy1) {
        return mp_const_false;
    }
    int fd = kindle_fbfd();
    if (fd < 0) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("kindle.fb_open() first"));
    }
    // 出す側の範囲（1 画素ぶん広げて、拡大の端数で取りこぼさないようにする）
    int ox0 = (int)((long)dx0 * out_w / PW), oy0 = (int)((long)dy0 * out_h / PH);
    int ox1 = (int)(((long)dx1 * out_w + PW - 1) / PW), oy1 = (int)(((long)dy1 * out_h + PH - 1) / PH);
    if (ox1 > out_w) ox1 = out_w;
    if (oy1 > out_h) oy1 = out_h;
    int ow = ox1 - ox0, oh = oy1 - oy0;
    const uint8_t *src = (const uint8_t *)sp->getBuffer();
    // fast / fastest（DU / A2）は白黒しか出せないので、M5Paper（M5GFX の IT8951）と同じく
    // 4x4 のディザで白黒にする。灰色の背景がまるごと白や黒に化けないように。
    int mode = flash ? 1 : pending_mode;
    bool bw = mode == 3 || mode == 4;
    static const int8_t bayer[16] = {-120, 8, -88, 40, 72, -56, 104, -24, -72, 56, -104, 24, 120, -8, 88, -40};
    for (int oy = 0; oy < oh; oy++) {
        int sy = (int)((long)(oy0 + oy) * PH / out_h);
        const uint8_t *row = src + (size_t)sy * PW;
        uint8_t *dst = outbuf + (size_t)oy * ow;
        const int8_t *bt = &bayer[((oy0 + oy) & 3) << 2];
        for (int ox = 0; ox < ow; ox++) {
            uint8_t v = row[(long)(ox0 + ox) * PW / out_w];
            if (bw) {
                dst[ox] = (v + bt[(out_x + ox0 + ox) & 3] / 2 < 128) ? 0x00 : 0xFF;
            } else {
                dst[ox] = (uint8_t)((v & 0xF0) | (v >> 4));  // 16 階調にそろえる（M5Paper と同じ見え方）
            }
        }
    }
    FBInkConfig c = *kindle_fbcfg();
    c.no_refresh = true;
    c.ignore_alpha = true;
    int rc = fbink_print_raw_data(fd, outbuf, ow, oh, (size_t)ow * oh, (short)(out_x + ox0), (short)oy0, &c);
    if (rc < 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("fbink_print_raw_data failed (%d)"), rc);
    }
    c.no_refresh = false;
    c.wfm_mode = wfm_for(mode);
    c.is_flashing = flash;
    rc = fbink_refresh(fd, (uint32_t)oy0, (uint32_t)(out_x + ox0), (uint32_t)ow, (uint32_t)oh, &c);
    if (rc < 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("fbink_refresh failed (%d)"), rc);
    }
    dx0 = PW; dy0 = PH; dx1 = 0; dy1 = 0;
    pending_mode = 0;
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_flush_obj, 0, 1, l_flush);

// touch_xy(fx, fy) -> (x, y) か None: Kindle の画面の座標を、今の回転での論理座標にする
static mp_obj_t l_touch_xy(mp_obj_t fx_in, mp_obj_t fy_in) {
    need();
    int fx = I(fx_in) - out_x, fy = I(fy_in);
    if (fx < 0 || fx >= out_w || fy < 0 || fy >= out_h) return mp_const_none;
    int X = (int)((long)fx * PW / out_w), Y = (int)((long)fy * PH / out_h);
    int x, y;
    switch (sp->getRotation() & 3) {
        case 0: x = X; y = Y; break;
        case 1: x = Y; y = PW - 1 - X; break;
        case 2: x = PW - 1 - X; y = PH - 1 - Y; break;
        default: x = PH - 1 - Y; y = X; break;
    }
    mp_obj_t t[2] = {mp_obj_new_int(x), mp_obj_new_int(y)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(l_touch_xy_obj, l_touch_xy);

static mp_obj_t l_set_epd_mode(mp_obj_t m) {
    epd_mode = I(m);
    if (epd_mode < 1 || epd_mode > 4) epd_mode = 1;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_epd_mode_obj, l_set_epd_mode);

static mp_obj_t l_width(void) { need(); return mp_obj_new_int(sp->width()); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_width_obj, l_width);
static mp_obj_t l_height(void) { need(); return mp_obj_new_int(sp->height()); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_height_obj, l_height);
static mp_obj_t l_get_rotation(void) { need(); return mp_obj_new_int(sp->getRotation()); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_get_rotation_obj, l_get_rotation);
static mp_obj_t l_set_rotation(mp_obj_t r) { need(); sp->setRotation((uint8_t)(I(r) & 3)); return mp_const_none; }
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_rotation_obj, l_set_rotation);

static mp_obj_t l_set_font(mp_obj_t id) {
    need();
    cur_font = I(id);
    sp->setFont(font_for(cur_font));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_font_obj, l_set_font);

static mp_obj_t l_set_text_size(mp_obj_t s) { need(); sp->setTextSize((float)mp_obj_get_float(s)); return mp_const_none; }
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_text_size_obj, l_set_text_size);

static mp_obj_t l_set_text_color(size_t n_args, const mp_obj_t *args) {
    need();
    if (n_args > 1 && args[1] != mp_const_none) {
        sp->setTextColor(color(args[0]), color(args[1]));
    } else {
        sp->setTextColor(color(args[0]));
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_set_text_color_obj, 1, 2, l_set_text_color);

static mp_obj_t l_font_height(size_t n_args, const mp_obj_t *args) {
    need();
    if (n_args > 0 && args[0] != mp_const_none) {
        return mp_obj_new_int(sp->fontHeight(font_for(I(args[0]))));
    }
    return mp_obj_new_int(sp->fontHeight());
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_font_height_obj, 0, 1, l_font_height);

static mp_obj_t l_text_width(mp_obj_t s) { need(); return mp_obj_new_int(sp->textWidth(mp_obj_str_get_str(s))); }
static MP_DEFINE_CONST_FUN_OBJ_1(l_text_width_obj, l_text_width);

// draw_string(s, x, y, align): align 0 左 / 1 中央 / 2 右
static mp_obj_t l_draw_string(size_t n_args, const mp_obj_t *args) {
    need();
    const char *s = mp_obj_str_get_str(args[0]);
    int x = I(args[1]), y = I(args[2]), align = I(args[3]);
    int w = sp->textWidth(s);
    int left = align == 1 ? x - w / 2 : (align == 2 ? x - w : x);
    sp->drawString(s, left, y);
    mark(left - 2, y - 2, w + 4, sp->fontHeight() + 4);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_string_obj, 4, 4, l_draw_string);

static mp_obj_t l_fill_screen(mp_obj_t c) { need(); sp->fillScreen(color(c)); mark_all(); return mp_const_none; }
static MP_DEFINE_CONST_FUN_OBJ_1(l_fill_screen_obj, l_fill_screen);

// rect(kind, x, y, w, h, color[, r]): kind 0 fillRect / 1 drawRect / 2 fillRoundRect / 3 drawRoundRect
static mp_obj_t l_rect(size_t n_args, const mp_obj_t *args) {
    need();
    int k = I(args[0]), x = I(args[1]), y = I(args[2]), w = I(args[3]), h = I(args[4]);
    uint32_t c = color(args[5]);
    int r = n_args > 6 ? I(args[6]) : 0;
    switch (k) {
        case 0: sp->fillRect(x, y, w, h, c); break;
        case 1: sp->drawRect(x, y, w, h, c); break;
        case 2: sp->fillRoundRect(x, y, w, h, r, c); break;
        default: sp->drawRoundRect(x, y, w, h, r, c); break;
    }
    mark(x, y, w, h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_rect_obj, 6, 7, l_rect);

static mp_obj_t l_draw_line(size_t n_args, const mp_obj_t *args) {
    need();
    int x0 = I(args[0]), y0 = I(args[1]), x1 = I(args[2]), y1 = I(args[3]);
    sp->drawLine(x0, y0, x1, y1, color(args[4]));
    int lx = x0 < x1 ? x0 : x1, ly = y0 < y1 ? y0 : y1;
    mark(lx, ly, (x0 > x1 ? x0 - x1 : x1 - x0) + 1, (y0 > y1 ? y0 - y1 : y1 - y0) + 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_line_obj, 5, 5, l_draw_line);

static mp_obj_t l_fill_triangle(size_t n_args, const mp_obj_t *args) {
    need();
    int x[3] = {I(args[0]), I(args[2]), I(args[4])}, y[3] = {I(args[1]), I(args[3]), I(args[5])};
    sp->fillTriangle(x[0], y[0], x[1], y[1], x[2], y[2], color(args[6]));
    int lx = x[0], hx = x[0], ly = y[0], hy = y[0];
    for (int i = 1; i < 3; i++) {
        if (x[i] < lx) lx = x[i];
        if (x[i] > hx) hx = x[i];
        if (y[i] < ly) ly = y[i];
        if (y[i] > hy) hy = y[i];
    }
    mark(lx, ly, hx - lx + 1, hy - ly + 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_fill_triangle_obj, 7, 7, l_fill_triangle);

// circle(fill, x, y, r, color)
static mp_obj_t l_circle(size_t n_args, const mp_obj_t *args) {
    need();
    int x = I(args[1]), y = I(args[2]), r = I(args[3]);
    if (mp_obj_is_true(args[0])) {
        sp->fillCircle(x, y, r, color(args[4]));
    } else {
        sp->drawCircle(x, y, r, color(args[4]));
    }
    mark(x - r, y - r, 2 * r + 1, 2 * r + 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_circle_obj, 5, 5, l_circle);

// draw_image(data, x, y, max_w, max_h, off_x, off_y, sx, sy) -> bool: JPEG / PNG / BMP の中身を描く
static mp_obj_t l_draw_image(size_t n_args, const mp_obj_t *args) {
    need();
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[0], &b, MP_BUFFER_READ);
    const uint8_t *d = (const uint8_t *)b.buf;
    int x = I(args[1]), y = I(args[2]), mw = I(args[3]), mh = I(args[4]), offx = I(args[5]), offy = I(args[6]);
    float sx = (float)mp_obj_get_float(args[7]), sy = (float)mp_obj_get_float(args[8]);
    bool ok = false;
    if (b.len >= 2 && d[0] == 0xFF && d[1] == 0xD8) {
        ok = sp->drawJpg(d, b.len, x, y, mw, mh, offx, offy, sx, sy);
    } else if (b.len >= 4 && d[0] == 0x89 && d[1] == 'P') {
        ok = sp->drawPng(d, b.len, x, y, mw, mh, offx, offy, sx, sy);
    } else if (b.len >= 2 && d[0] == 'B' && d[1] == 'M') {
        ok = sp->drawBmp(d, b.len, x, y, mw, mh, offx, offy, sx, sy);
    }
    // 大きさが分からないので、指定があればその範囲、無ければ右下まで全部を出し直す
    mark(x, y, mw > 0 ? mw : 4096, mh > 0 ? mh : 4096);
    return mp_obj_new_bool(ok);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_image_obj, 9, 9, l_draw_image);

// snapshot() -> bytes: スプライトの中身（540x960、8 ビット）。試験で画面を PNG にするのに使う
static mp_obj_t l_snapshot(void) {
    need();
    return mp_obj_new_bytes((const byte *)sp->getBuffer(), (size_t)PW * PH);
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_snapshot_obj, l_snapshot);

// clear_dirty(): まだ出していない範囲を空にする（画面の無い試験用）
static mp_obj_t l_clear_dirty(void) {
    dx0 = PW; dy0 = PH; dx1 = 0; dy1 = 0;
    pending_mode = 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_clear_dirty_obj, l_clear_dirty);

static const mp_rom_map_elem_t lcd_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__lcd)},
    {MP_ROM_QSTR(MP_QSTR_init), MP_ROM_PTR(&l_init_obj)},
    {MP_ROM_QSTR(MP_QSTR_flush), MP_ROM_PTR(&l_flush_obj)},
    {MP_ROM_QSTR(MP_QSTR_touch_xy), MP_ROM_PTR(&l_touch_xy_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_epd_mode), MP_ROM_PTR(&l_set_epd_mode_obj)},
    {MP_ROM_QSTR(MP_QSTR_width), MP_ROM_PTR(&l_width_obj)},
    {MP_ROM_QSTR(MP_QSTR_height), MP_ROM_PTR(&l_height_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_rotation), MP_ROM_PTR(&l_get_rotation_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_rotation), MP_ROM_PTR(&l_set_rotation_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_font), MP_ROM_PTR(&l_set_font_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_text_size), MP_ROM_PTR(&l_set_text_size_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_text_color), MP_ROM_PTR(&l_set_text_color_obj)},
    {MP_ROM_QSTR(MP_QSTR_font_height), MP_ROM_PTR(&l_font_height_obj)},
    {MP_ROM_QSTR(MP_QSTR_text_width), MP_ROM_PTR(&l_text_width_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_string), MP_ROM_PTR(&l_draw_string_obj)},
    {MP_ROM_QSTR(MP_QSTR_fill_screen), MP_ROM_PTR(&l_fill_screen_obj)},
    {MP_ROM_QSTR(MP_QSTR_rect), MP_ROM_PTR(&l_rect_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_line), MP_ROM_PTR(&l_draw_line_obj)},
    {MP_ROM_QSTR(MP_QSTR_fill_triangle), MP_ROM_PTR(&l_fill_triangle_obj)},
    {MP_ROM_QSTR(MP_QSTR_circle), MP_ROM_PTR(&l_circle_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_image), MP_ROM_PTR(&l_draw_image_obj)},
    {MP_ROM_QSTR(MP_QSTR_snapshot), MP_ROM_PTR(&l_snapshot_obj)},
    {MP_ROM_QSTR(MP_QSTR_clear_dirty), MP_ROM_PTR(&l_clear_dirty_obj)},
};
static MP_DEFINE_CONST_DICT(lcd_globals, lcd_globals_table);

extern const mp_obj_module_t lcd_user_cmodule;
const mp_obj_module_t lcd_user_cmodule = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&lcd_globals,
};

MP_REGISTER_MODULE(MP_QSTR__lcd, lcd_user_cmodule);

}  // extern "C"
