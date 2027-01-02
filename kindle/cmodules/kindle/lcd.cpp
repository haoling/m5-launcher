// Kindle 用の MicroPython C 拡張 _lcd: M5GFX（LovyanGFX）のスプライトに、Kindle の画面の細かさで描く。
//
// アプリから見た画面は M5Paper と同じ縦 540x960（論理座標。init で変えられる。時計セイバーは Oasis の比率の 720x960）。スプライトは Kindle の画面に合わせた大きさ
// （Oasis は 1.75 倍の 945x1680）で持ち、描くときに座標を拡大する。線や図形は Kindle の細かさで描き、
// 字は efont（点の字）の代わりに、拡大した大きさのなめらかな字（Noto Sans JP の VLW、
// tools/make_kindle_fonts.py）で描く。flush() で、描いた範囲を FBInk で画面に出す。
// Python 側の M5.py が、これを M5.Lcd の形にして見せる。
//
// 色は 0xRRGGBB（M5.Lcd と同じ）。スプライトは 8 ビットのグレースケールで持ち、出すときに 16 階調にする。
// カラーの画面（Colorsoft など、FBInk の has_color_panel）では、スプライトを RGB（24 ビット）で持ち、そのまま出す。
// 環境変数 M5K_COLOR=0 / 1 で切り替えられる（1 は画面の無い試験で色を見るとき）。

#include <errno.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <setjmp.h>

#include <algorithm>
#include <string>
#include <utility>
#include <vector>

#include <lgfx/v1/LGFXBase.hpp>
#include <lgfx/v1/LGFX_Sprite.hpp>
#include <lgfx/utility/lgfx_pngle.h>

extern "C" {
#include "py/obj.h"
#include "py/runtime.h"
#include "fbink.h"
#include "jpeglib.h"
int kindle_fbfd(void);
const FBInkConfig *kindle_fbcfg(void);
void kindle_set_rot90(int on);
}

namespace {

int PW = 540;  // 論理座標の画面（既定は M5Paper を縦にした大きさ。init で変えられる）
int PH = 960;

lgfx::LGFX_Sprite *sp = nullptr;
float S = 1.0f;  // 拡大率（スプライト / 論理座標）
int T = 1;       // 論理座標の 1 ドットの太さ（スプライトのドット）

// 画面の更新モード（M5GFX の epd_mode と同じ番号: 1 quality / 2 text / 3 fast / 4 fastest）
int epd_mode = 1;
int pending_mode = 0;  // 前回の flush から後に使われたうち、いちばんきれいなモード（0 = まだ無い）

// スプライト（= Kindle の画面の、余白を除いた所）の大きさと、まだ画面に出していない範囲
int SW = 0, SH = 0;
int dx0 = 0, dy0 = 0, dx1 = 0, dy1 = 0;

int out_x = 0;  // 左の余白
bool flip = false;  // Kindle をさかさまに持っている（画面に出すときに 180 度回す）
int fb_w = 0, fb_h = 0;
// 画面（fb）が横長の機種（Kindle Scribe は回転 0 で横向き）では、縦長の画面があるつもりで描き、出すときに 90 度回す。
// 縦長のつもりの画面（vw x vh）の (u, v) は、fb の (x = v, y = fb_h - 1 - u)（縦に持つと、画面の上が持った手の上になる）
bool rot90 = false;
int vw = 0, vh = 0;
uint8_t *outbuf = nullptr;
uint8_t *rotbuf = nullptr;  // 90 度回した後の並び（rot90 のときだけ）
int CB = 1;  // スプライトの 1 ドットのバイト数（1 = グレー、3 = RGB。カラーの画面だけ 3）

// カラーの画面か（FBInk の has_color_panel。M5K_COLOR で上書き）
bool want_color() {
    const char *e = getenv("M5K_COLOR");
    if (e && *e) return *e == '1';
    if (kindle_fbfd() < 0) return false;
    FBInkState st;
    fbink_get_state(kindle_fbcfg(), &st);
    return st.has_color_panel;
}

// --- 字体
// 番号: 12 / 16 / 24 は efont 日本語、1000 + 大きさは DejaVu（M5.Lcd.FONTS.DejaVu24 など）、
// 2000 + 大きさは縦書き用（M5.Lcd.FONTS.VerticalJA24 など。漢字などを左に 90 度回した字形。リーダーが使う）。
// 4000 + 大きさは、なめらかな字を伸び縮みさせずに画面のドットのまま描く（M5.Lcd.FONTS.Dot42 など。大きさは画面のドット数）。
// 6000 を足すと明朝（6024 = M5.Lcd.FONTS.SerifJA24、8024 = VerticalSerifJA24。serif-<大きさ>.vlw。無ければふつうの字）。
// 10000 を足すと太字（10024 = BoldJA24、12024 = VerticalBoldJA24、16024 = SerifBoldJA24、18024 = VerticalSerifBoldJA24。
// noto-<大きさ>b.vlw・serif-<大きさ>b.vlw。無ければ太字でない字）。
// 論理座標での大きさ（幅・高さ）は元の字体で測り、スプライトには拡大した大きさの字で描く。
struct Face {
    const lgfx::IFont *logical;  // 元の字体（論理座標での高さに使う）
    const lgfx::IFont *hires;    // スプライトに描く字体
    float k;                     // hires をさらに何倍にするか
};

char font_dir[256] = "";
struct Vlw {
    int size;
    bool vertical;
    bool serif;
    bool bold;
    lgfx::VLWfont font;
    lgfx::PointerWrapper data;
    uint8_t *buf = nullptr;
    bool tried = false;
};
Vlw vlw[12] = {{21, false, false, false, {}, {}}, {28, false, false, false, {}, {}}, {42, false, false, false, {}, {}},
               {21, true, false, false, {}, {}}, {28, true, false, false, {}, {}}, {42, true, false, false, {}, {}},
               {42, false, true, false, {}, {}}, {42, true, true, false, {}, {}},
               {42, false, false, true, {}, {}}, {42, true, false, true, {}, {}},
               {42, false, true, true, {}, {}}, {42, true, true, true, {}, {}}};

// なめらかな字（noto-<大きさ>.vlw、明朝は serif-<大きさ>.vlw、太字は大きさの後に b）を、初めて使うときに読み込む。無ければ nullptr
const lgfx::IFont *load_vlw(int size, bool vertical = false, bool serif = false, bool bold = false) {
    for (auto &v : vlw) {
        if (v.size != size || v.vertical != vertical || v.serif != serif || v.bold != bold) continue;
        if (!v.tried) {
            v.tried = true;
            char path[300];
            snprintf(path, sizeof(path), "%s/%s-%d%s%s.vlw", font_dir, serif ? "serif" : "noto", size, bold ? "b" : "", vertical ? "v" : "");
            FILE *f = font_dir[0] ? fopen(path, "rb") : nullptr;
            if (f) {
                fseek(f, 0, SEEK_END);
                long n = ftell(f);
                fseek(f, 0, SEEK_SET);
                uint8_t *b = (uint8_t *)malloc(n > 0 ? n : 1);
                if (b && fread(b, 1, n, f) == (size_t)n) {
                    v.data.set(b, (uint32_t)n);
                    if (v.font.loadFont(&v.data)) {
                        v.buf = b;
                    } else {
                        free(b);
                    }
                } else {
                    free(b);
                }
                fclose(f);
            }
        }
        return v.buf ? &v.font : nullptr;
    }
    return nullptr;
}

const lgfx::IFont *dejavu(int size) {
    switch (size) {
        case 9: return &fonts::DejaVu9;
        case 12: return &fonts::DejaVu12;
        case 18: return &fonts::DejaVu18;
        case 24: return &fonts::DejaVu24;
        case 40: return &fonts::DejaVu40;
        case 56: return &fonts::DejaVu56;
        default: return &fonts::DejaVu72;
    }
}

// 読み込んだ VLW（load_font）。番号は 3000 + 何番目か。scale は、その VLW が論理座標の 1 ドットを何ドットとして
// 作ってあるか（M5Paper 用なら 1、Kindle の細かさで作ったものなら 1.75 など）。中身は C のメモリに写して持つ
struct Loaded {
    const void *src = nullptr;  // 元の bytes / bytearray（同じものなら読み直さない）
    size_t len = 0;
    uint8_t *buf = nullptr;
    lgfx::PointerWrapper data;
    lgfx::VLWfont font;
    float scale = 1.0f;
    uint32_t used = 0;
};
constexpr int NLOADED = 8;
Loaded loaded[NLOADED];
uint32_t use_tick = 0;

Face face_for(int id) {
    if (id >= 3000 && id < 3000 + NLOADED && loaded[id - 3000].buf) {
        Loaded &L = loaded[id - 3000];
        return {nullptr, &L.font, S / L.scale};
    }
    bool bold = id >= 10000;
    if (bold) id -= 10000;
    bool serif = id >= 6000;
    if (serif) id -= 6000;
    if (id >= 4000) {
        // 拡大しない字: 論理座標の倍率に関わらず、作ったときの大きさのまま描く（高さは論理座標に戻して返す）
        const lgfx::IFont *d = load_vlw(id - 4000);
        if (d) return {nullptr, d, 1.0f};
        id = 24;  // 字体が無ければ、ふつうの字
    }
    bool vertical = id >= 2000;
    if (vertical) id -= 2000;
    if (id >= 1000) {
        // DejaVu: 拡大した大きさにいちばん近いものを、さらに少し伸び縮みさせて使う
        static const int sizes[] = {9, 12, 18, 24, 40, 56, 72};
        int n = id - 1000;
        float want = n * S;
        int best = 72;
        for (int s : sizes) {
            if (s >= want - 0.5f) { best = s; break; }
        }
        return {dejavu(n), dejavu(best), want / best};
    }
    const lgfx::IFont *e = id == 12 ? (const lgfx::IFont *)&fonts::efontJA_12
                         : id == 16 ? (const lgfx::IFont *)&fonts::efontJA_16
                                    : (const lgfx::IFont *)&fonts::efontJA_24;
    int px = id == 12 ? 12 : (id == 16 ? 16 : 24);
    int want = (int)lroundf(px * S);
    if (bold) {
        const lgfx::IFont *b = load_vlw(42, vertical, serif, true);
        if (b) return {e, b, (float)want / 42};
    }
    if (serif) {
        // 明朝と太字は 42 ドットだけなので、いつも伸び縮みさせて使う
        const lgfx::IFont *m = load_vlw(42, vertical, true);
        if (m) return {e, m, (float)want / 42};
    }
    const lgfx::IFont *v = load_vlw(want, vertical);
    if (v) return {e, v, 1.0f};
    // 倍率がちょうど合う字が無い（読む画面の 632x840 は 2 倍で、12/16/24 ドットが 24/32/48 になる）ときは、
    // いちばん近い大きさのなめらかな字を伸び縮みさせて使う。点の字を拡大すると明朝のように見えるため
    static const int vsizes[] = {21, 28, 42};
    int best = 0;
    for (int s : vsizes) {
        if (!best || abs(s - want) < abs(best - want)) {
            if (load_vlw(s, vertical)) best = s;
        }
    }
    if (best) return {e, load_vlw(best, vertical), (float)want / best};
    return {e, e, S};  // なめらかな字が無いときは、点の字をそのまま拡大する
}

int cur_font = 24;
float text_size = 1.0f;
Face cur{nullptr, nullptr, 1.0f};

void apply_font() {
    cur = face_for(cur_font);
    sp->setFont(cur.hires);
    sp->setTextSize(text_size * cur.k);
}

// 論理座標での字の高さ（logical が無い＝読み込んだ VLW なら、描く字の高さを論理座標に戻す）
int logical_font_height(const Face &f) {
    lgfx::FontMetrics m;
    if (f.logical) {
        f.logical->getDefaultMetric(&m);
        return (int)lroundf(m.height * text_size);
    }
    f.hires->getDefaultMetric(&m);
    return (int)lroundf(m.height * f.k * text_size / S);
}

void need() {
    if (!sp) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("_lcd.init() first"));
    }
}

// 論理座標 → スプライトの座標（回転後の座標のまま）
inline int sc(int v) { return (int)floorf(v * S + 0.5f); }
inline float scc(int v) { return (v + 0.5f) * S - 0.5f; }  // 論理座標の 1 ドットの中心

// スプライトの座標（回転あり）の矩形を、回転なしの座標にして「まだ出していない範囲」に足す
void mark_hr(int x, int y, int w, int h) {
    if (w <= 0 || h <= 0) return;
    int r = sp->getRotation() & 3;
    int X, Y, W, H;
    switch (r) {
        case 0: X = x; Y = y; W = w; H = h; break;
        case 1: X = SW - (y + h); Y = x; W = h; H = w; break;
        case 2: X = SW - (x + w); Y = SH - (y + h); W = w; H = h; break;
        default: X = y; Y = SH - (x + w); W = h; H = w; break;
    }
    int x0 = X < 0 ? 0 : X, y0 = Y < 0 ? 0 : Y;
    int x1 = X + W > SW ? SW : X + W, y1 = Y + H > SH ? SH : Y + H;
    if (x0 >= x1 || y0 >= y1) return;
    if (x0 < dx0) dx0 = x0;
    if (y0 < dy0) dy0 = y0;
    if (x1 > dx1) dx1 = x1;
    if (y1 > dy1) dy1 = y1;
    if (!pending_mode || epd_mode < pending_mode) pending_mode = epd_mode;
}

// 論理座標の矩形（少し広げて、端数と字のはみ出しを取りこぼさない）
void mark(int x, int y, int w, int h) {
    if (w <= 0 || h <= 0) return;
    mark_hr(sc(x) - 1, sc(y) - 1, sc(x + w) - sc(x) + 2, sc(y + h) - sc(y) + 2);
}

void mark_all() { mark_hr(-1 << 20, -1 << 20, 1 << 21, 1 << 21); }
void clear_dirty() { dx0 = SW; dy0 = SH; dx1 = 0; dy1 = 0; pending_mode = 0; }

uint32_t color(mp_obj_t o) { return (uint32_t)mp_obj_get_int_truncated(o); }
// 座標などの数（M5GFX と同じく、小数も受け付けて切り捨てる）
int I(mp_obj_t o) { return mp_obj_is_float(o) ? (int)mp_obj_get_float(o) : mp_obj_get_int(o); }

uint8_t wfm_for(int mode) {
    switch (mode) {
        case 2: return WFM_GL16;
        case 3: return WFM_DU;
        case 4: return WFM_A2;
        default: return WFM_GC16;
    }
}

// 論理座標の矩形をスプライトで塗る（隣り合う矩形のあいだに隙間ができないよう、両端を別々に丸める）
void fill_l(int x, int y, int w, int h, uint32_t c) {
    if (w <= 0 || h <= 0) return;
    sp->fillRect(sc(x), sc(y), sc(x + w) - sc(x), sc(y + h) - sc(y), c);
}

}  // namespace

extern "C" {

// init(fb_w, fb_h[, pw, ph[, rot90]]) -> (out_x, out_w, out_h): Kindle の画面の大きさから拡大率を決め、スプライトを作る。
// pw, ph はアプリから見た画面の大きさ（論理座標、縦向き）。既定は 540x960。
// rot90 が真なら、横長の fb を縦に持って使う（縦長の fb_h x fb_w の画面として描き、出すときに回す）
static mp_obj_t l_init(size_t n_args, const mp_obj_t *args) {
    fb_w = I(args[0]);
    fb_h = I(args[1]);
    if (n_args > 4) rot90 = mp_obj_is_true(args[4]);
    kindle_set_rot90(rot90);  // kindle.fb_open・fb_blit・fb_refresh も縦長のつもりにする
    vw = rot90 ? fb_h : fb_w;
    vh = rot90 ? fb_w : fb_h;
    if (n_args > 3) {
        int pw = I(args[2]), ph = I(args[3]);
        if (pw > 0 && ph > 0 && (pw != PW || ph != PH)) {
            PW = pw;
            PH = ph;
            SW = SH = 0;  // スプライトを作り直す
        }
    }
    // 縦横比を保って画面に収める（Oasis 1264x1680 なら高さで決まり 945x1680、左右に 159 の余白）
    int ow, oh;
    if ((long)vw * PH >= (long)vh * PW) {
        oh = vh;
        ow = (int)((long)PW * vh / PH);
    } else {
        ow = vw;
        oh = (int)((long)PH * vw / PW);
    }
    int cb = want_color() ? 3 : 1;
    if (!sp || ow != SW || oh != SH || cb != CB) {
        delete sp;
        CB = cb;
        sp = new lgfx::LGFX_Sprite();
        sp->setColorDepth(CB == 3 ? lgfx::rgb888_3Byte : lgfx::grayscale_8bit);
        if (!sp->createSprite(ow, oh)) {
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("createSprite"));
        }
        SW = ow;
        SH = oh;
        S = (float)oh / PH;
        T = (int)lroundf(S);
        if (T < 1) T = 1;
        sp->fillScreen(0xFFFFFFu);
        sp->setTextColor(0x000000u);
        sp->setTextWrap(false);
        apply_font();
    }
    out_x = (vw - SW) / 2;
    delete[] outbuf;
    outbuf = new uint8_t[(size_t)SW * SH * CB];
    delete[] rotbuf;
    rotbuf = rot90 ? new uint8_t[(size_t)SW * SH * CB] : nullptr;
    clear_dirty();
    mark_all();
    mp_obj_t t[3] = {mp_obj_new_int(out_x), mp_obj_new_int(SW), mp_obj_new_int(SH)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_init_obj, 2, 5, l_init);

// set_font_dir(path): なめらかな字（noto-<大きさ>.vlw）の置き場
static mp_obj_t l_set_font_dir(mp_obj_t p) {
    const char *s = mp_obj_str_get_str(p);
    strncpy(font_dir, s, sizeof(font_dir) - 1);
    font_dir[sizeof(font_dir) - 1] = 0;
    for (auto &v : vlw) {
        if (!v.buf) v.tried = false;
    }
    if (sp) apply_font();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_font_dir_obj, l_set_font_dir);

// flush(flash=False): まだ出していない範囲を画面に出す。出したら True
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
    int ow = dx1 - dx0, oh = dy1 - dy0;
    const uint8_t *src = (const uint8_t *)sp->getBuffer();
    // fast / fastest は DU / A2（白黒だけの速い書き換え）で出す。ただし、出す範囲に灰色が
    // 1 画素でもあれば、灰色が白に化けないよう GL16（灰色も出せる、ちらつかない）にする。
    int mode = flash ? 1 : pending_mode;
    bool gray = false;
    bool tint = false;  // 色のある画素がある（カラーの画面だけ）
    if (CB == 3) {
        // RGB のまま出す（スプライトの並びも r, g, b）。白黒の速いモードのために、灰色・色があるかを見る
        for (int y = 0; y < oh; y++) {
            const uint8_t *row = src + ((size_t)(dy0 + y) * SW + dx0) * 3;
            uint8_t *dst = outbuf + (size_t)(flip ? oh - 1 - y : y) * ow * 3;
            for (int x = 0; x < ow; x++) {
                uint8_t r = row[x * 3], g = row[x * 3 + 1], b = row[x * 3 + 2];
                int d1 = r - g, d2 = g - b;
                if (d1 > 12 || d1 < -12 || d2 > 12 || d2 < -12) tint = true;
                gray |= r != 0x00 && r != 0xFF;
                uint8_t *o = dst + (size_t)(flip ? ow - 1 - x : x) * 3;
                o[0] = r;
                o[1] = g;
                o[2] = b;
            }
        }
        gray |= tint;
    }
    for (int y = 0; CB == 1 && y < oh; y++) {
        const uint8_t *row = src + (size_t)(dy0 + y) * SW + dx0;
        // さかさまのときは、上下も左右も逆に並べる
        uint8_t *dst = outbuf + (size_t)(flip ? oh - 1 - y : y) * ow;
        for (int x = 0; x < ow; x++) {
            uint8_t v = row[x];
            v = (uint8_t)((v & 0xF0) | (v >> 4));  // 16 階調にそろえる
            gray |= v != 0x00 && v != 0xFF;
            dst[flip ? ow - 1 - x : x] = v;
        }
    }
    // 画面の上の位置（さかさまなら、画面全体で 180 度回した所）
    int px = flip ? vw - (out_x + dx1) : out_x + dx0;
    int py = flip ? vh - dy1 : dy0;
    const uint8_t *out = outbuf;
    int bw = ow, bh = oh;
    if (rot90) {
        // 縦長のつもりの (px + i, py + j) → fb の (py + j, fb_h - 1 - px - i)。幅 oh・高さ ow の長方形になる
        for (int i = 0; i < ow; i++) {
            uint8_t *drow = rotbuf + (size_t)(ow - 1 - i) * oh * CB;
            for (int j = 0; j < oh; j++) {
                const uint8_t *sp8 = outbuf + ((size_t)j * ow + i) * CB;
                uint8_t *d = drow + (size_t)j * CB;
                for (int k = 0; k < CB; k++) d[k] = sp8[k];
            }
        }
        out = rotbuf;
        bw = oh;
        bh = ow;
        int nx = py, ny = fb_h - px - ow;
        px = nx;
        py = ny;
    }
    if ((mode == 3 || mode == 4) && gray) {
        mode = 2;
    }
    FBInkConfig c = *kindle_fbcfg();
    c.no_refresh = true;
    c.ignore_alpha = true;
    int rc = fbink_print_raw_data(fd, out, bw, bh, (size_t)bw * bh * CB, (short)px, (short)py, &c);
    if (rc < 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("fbink_print_raw_data failed (%d)"), rc);
    }
    c.no_refresh = false;
    c.wfm_mode = wfm_for(mode);
    c.is_flashing = flash;
    if (tint && (mode == 1 || mode == 2)) {
        // 色のある所は GCC16（カラー用）。FBInk の注に従い、FULL（点滅あり）と組にする
        c.wfm_mode = WFM_GCC16;
        c.is_flashing = true;
    }
    rc = fbink_refresh(fd, (uint32_t)py, (uint32_t)px, (uint32_t)bw, (uint32_t)bh, &c);
    if (rc < 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("fbink_refresh failed (%d)"), rc);
    }
    clear_dirty();
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_flush_obj, 0, 1, l_flush);

// touch_xy(fx, fy) -> (x, y) か None: Kindle の画面の座標を、今の回転での論理座標にする
static mp_obj_t l_touch_xy(mp_obj_t fx_in, mp_obj_t fy_in) {
    need();
    int fx = I(fx_in), fy = I(fy_in);
    if (rot90) {
        // fb の (x, y) → 縦長のつもりの (u = fb_h - 1 - y, v = x)
        int u = fb_h - 1 - fy;
        fy = fx;
        fx = u;
    }
    if (flip) {
        fx = vw - 1 - fx;
        fy = vh - 1 - fy;
    }
    fx -= out_x;
    if (fx < 0 || fx >= SW || fy < 0 || fy >= SH) return mp_const_none;
    int X = (int)((long)fx * PW / SW), Y = (int)((long)fy * PH / SH);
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

// set_flip(bool): Kindle をさかさまに持っているか。変わったら画面全体を出し直す（次の flush で）
static mp_obj_t l_set_flip(mp_obj_t f) {
    need();
    bool v = mp_obj_is_true(f);
    if (v != flip) {
        flip = v;
        mark_all();
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_flip_obj, l_set_flip);

static mp_obj_t l_set_epd_mode(mp_obj_t m) {
    epd_mode = I(m);
    if (epd_mode < 1 || epd_mode > 4) epd_mode = 1;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_epd_mode_obj, l_set_epd_mode);

static mp_obj_t l_width(void) { need(); return mp_obj_new_int(sp->getRotation() & 1 ? PH : PW); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_width_obj, l_width);
static mp_obj_t l_height(void) { need(); return mp_obj_new_int(sp->getRotation() & 1 ? PW : PH); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_height_obj, l_height);
static mp_obj_t l_get_rotation(void) { need(); return mp_obj_new_int(sp->getRotation()); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_get_rotation_obj, l_get_rotation);
static mp_obj_t l_set_rotation(mp_obj_t r) { need(); sp->setRotation((uint8_t)(I(r) & 3)); return mp_const_none; }
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_rotation_obj, l_set_rotation);

static mp_obj_t l_set_font(mp_obj_t id) {
    need();
    cur_font = I(id);
    apply_font();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_set_font_obj, l_set_font);

static mp_obj_t l_set_text_size(mp_obj_t s) {
    need();
    text_size = (float)mp_obj_get_float(s);
    sp->setTextSize(text_size * cur.k);
    return mp_const_none;
}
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

// font_height([id]): 論理座標での字の高さ（元の字体で測る）
static mp_obj_t l_font_height(size_t n_args, const mp_obj_t *args) {
    need();
    if (n_args > 0 && args[0] != mp_const_none) {
        return mp_obj_new_int(logical_font_height(face_for(I(args[0]))));
    }
    return mp_obj_new_int(logical_font_height(cur));
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_font_height_obj, 0, 1, l_font_height);

// text_width(s): 論理座標での幅（拡大した字で測って戻す）
static mp_obj_t l_text_width(mp_obj_t s) {
    need();
    return mp_obj_new_int((int)lroundf(sp->textWidth(mp_obj_str_get_str(s)) / S));
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_text_width_obj, l_text_width);

// has_glyph(code): 今の字体に、その字（文字コード）があるか。無い字は四角い枠で描かれる
static mp_obj_t l_has_glyph(mp_obj_t code) {
    need();
    int c = I(code);
    if (c < 0 || c > 0xFFFF || !cur.hires) return mp_const_false;
    lgfx::FontMetrics m;
    cur.hires->getDefaultMetric(&m);
    return mp_obj_new_bool(cur.hires->updateFontMetric(&m, (uint16_t)c));
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_has_glyph_obj, l_has_glyph);

// draw_string(s, x, y, align): align 0 左 / 1 中央 / 2 右
static mp_obj_t l_draw_string(size_t n_args, const mp_obj_t *args) {
    need();
    const char *s = mp_obj_str_get_str(args[0]);
    int x = I(args[1]), y = I(args[2]), align = I(args[3]);
    int w = sp->textWidth(s);
    int X = sc(x);
    int left = align == 1 ? X - w / 2 : (align == 2 ? X - w : X);
    // 元の字体の高さの枠の中で、上下の真ん中にそろえる
    int lh = logical_font_height(cur);
    int hh = sp->fontHeight();
    int top = sc(y) + (sc(y + lh) - sc(y) - hh) / 2;
    sp->drawString(s, left, top);
    int lx0 = (int)floorf(left / S), lx1 = (int)ceilf((left + w) / S);
    mark(lx0 - 2, y - 2, lx1 - lx0 + 4, lh + 4);
    mark_hr(left - 2, top - 2, w + 4, hh + 4);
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
    if (w < 0) { x += w; w = -w; }
    if (h < 0) { y += h; h = -h; }
    int X = sc(x), Y = sc(y), W = sc(x + w) - X, H = sc(y + h) - Y;
    switch (k) {
        case 0: sp->fillRect(X, Y, W, H, c); break;
        case 1:
            // 枠は論理座標の 1 ドットの太さ（スプライトでは T ドット）で描く
            fill_l(x, y, w, 1, c);
            fill_l(x, y + h - 1, w, 1, c);
            fill_l(x, y, 1, h, c);
            fill_l(x + w - 1, y, 1, h, c);
            break;
        case 2: sp->fillRoundRect(X, Y, W, H, sc(r), c); break;
        default:
            for (int i = 0; i < T && 2 * i < W && 2 * i < H; i++) {
                int R = sc(r) - i;
                sp->drawRoundRect(X + i, Y + i, W - 2 * i, H - 2 * i, R < 0 ? 0 : R, c);
            }
            break;
    }
    mark(x, y, w, h);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_rect_obj, 6, 7, l_rect);

static mp_obj_t l_draw_line(size_t n_args, const mp_obj_t *args) {
    need();
    int x0 = I(args[0]), y0 = I(args[1]), x1 = I(args[2]), y1 = I(args[3]);
    uint32_t c = color(args[4]);
    int lx = x0 < x1 ? x0 : x1, ly = y0 < y1 ? y0 : y1;
    int lw = (x0 > x1 ? x0 - x1 : x1 - x0) + 1, lh = (y0 > y1 ? y0 - y1 : y1 - y0) + 1;
    if (x0 == x1 || y0 == y1) {
        fill_l(lx, ly, lw, lh, c);  // 縦・横の線は、論理座標の 1 ドットの太さの矩形
    } else {
        sp->drawWideLine((int)lroundf(scc(x0)), (int)lroundf(scc(y0)), (int)lroundf(scc(x1)), (int)lroundf(scc(y1)), S / 2, c);
    }
    mark(lx, ly, lw, lh);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_line_obj, 5, 5, l_draw_line);

static mp_obj_t l_fill_triangle(size_t n_args, const mp_obj_t *args) {
    need();
    int x[3] = {I(args[0]), I(args[2]), I(args[4])}, y[3] = {I(args[1]), I(args[3]), I(args[5])};
    int X[3], Y[3];
    for (int i = 0; i < 3; i++) {
        X[i] = (int)lroundf(scc(x[i]));
        Y[i] = (int)lroundf(scc(y[i]));
    }
    sp->fillTriangle(X[0], Y[0], X[1], Y[1], X[2], Y[2], color(args[6]));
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
    uint32_t c = color(args[4]);
    int X = (int)lroundf(scc(x)), Y = (int)lroundf(scc(y)), R = (int)lroundf((r + 0.5f) * S - 0.5f);
    if (mp_obj_is_true(args[0])) {
        sp->fillCircle(X, Y, R, c);
    } else {
        int r0 = R - T + 1;
        sp->fillArc(X, Y, r0 < 0 ? 0 : r0, R, 0.0f, 360.0f, c);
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
    float sx = (float)mp_obj_get_float(args[7]) * S, sy = (float)mp_obj_get_float(args[8]) * S;
    int X = sc(x), Y = sc(y), MW = mw > 0 ? sc(x + mw) - X : 0, MH = mh > 0 ? sc(y + mh) - Y : 0;
    int OX = sc(offx), OY = sc(offy);
    bool ok = false;
    if (b.len >= 2 && d[0] == 0xFF && d[1] == 0xD8) {
        ok = sp->drawJpg(d, b.len, X, Y, MW, MH, OX, OY, sx, sy);
    } else if (b.len >= 4 && d[0] == 0x89 && d[1] == 'P') {
        ok = sp->drawPng(d, b.len, X, Y, MW, MH, OX, OY, sx, sy);
    } else if (b.len >= 2 && d[0] == 'B' && d[1] == 'M') {
        ok = sp->drawBmp(d, b.len, X, Y, MW, MH, OX, OY, sx, sy);
    }
    // 大きさが分からないので、指定があればその範囲、無ければ右下まで全部を出し直す
    mark(x, y, mw > 0 ? mw : 4096, mh > 0 ? mh : 4096);
    return mp_obj_new_bool(ok);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_image_obj, 9, 9, l_draw_image);

// draw_qr(text, x, y, w): QR コード（M5.Lcd.drawQR）
static mp_obj_t l_draw_qr(size_t n_args, const mp_obj_t *args) {
    need();
    const char *t = mp_obj_str_get_str(args[0]);
    int x = I(args[1]), y = I(args[2]), w = I(args[3]);
    sp->qrcode(t, sc(x), sc(y), sc(x + w) - sc(x), 1);
    mark(x, y, w, w);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_draw_qr_obj, 4, 4, l_draw_qr);

// ---------------------------------------------------------------- マンガ用の JPEG（libjpeg-turbo）
// jpg_load(key, data, min_w, min_h) -> (w, h, 元の幅, 元の高さ)
//   JPEG をグレーのまま展開して C のメモリに持つ（key で呼び出す。合わせて 40MB まで、古いものから捨てる）。
//   min_w / min_h を下回らない範囲で、展開しながら 1/8 刻みで縮める（小さく出すものは速い）。0 なら元の大きさ
// jpg_has(key) -> (w, h, 元の幅, 元の高さ) か None
// jpg_draw(key, sx, sy, sw, sh, dx, dy, dw, dh)
//   元の画像の (sx, sy, sw, sh) を、スプライトのドットの (dx, dy, dw, dh) に、なめらかに伸び縮みして描く。
//   画面を回しているとき（set_rotation）は、回した向きでのドット。
//   JPG_ROT があれば回していても描ける（無い古い実行ファイルでは ValueError になる）
// jpg_clear()
// M5GFX の drawJpg（TJpgDec）より何倍も速い（NEON、縮小しながらの展開、色を作らない）。

namespace {

struct JSlot {
    int key = -1;
    int w = 0, h = 0, ow = 0, oh = 0;
    int c = 1;  // 1 ドットのバイト数（1 = グレー、3 = RGB）
    uint8_t *px = nullptr;
    uint32_t used = 0;
};
constexpr int NJ = 8;
constexpr size_t JMAX = (size_t)40 << 20;
JSlot jslots[NJ];
uint32_t jtick = 0;
size_t jbytes = 0;

struct JErr {
    jpeg_error_mgr pub;
    jmp_buf jb;
};
void jerr_exit(j_common_ptr c) { longjmp(((JErr *)c->err)->jb, 1); }
void jerr_out(j_common_ptr) {}

JSlot *jfind(int key) {
    for (auto &j : jslots) {
        if (j.px && j.key == key) {
            j.used = ++jtick;
            return &j;
        }
    }
    return nullptr;
}

void jfree(JSlot &j) {
    if (j.px) {
        free(j.px);
        jbytes -= (size_t)j.w * j.h * j.c;
    }
    j.px = nullptr;
    j.key = -1;
}

mp_obj_t jinfo(const JSlot *j) {
    mp_obj_t t[4] = {mp_obj_new_int(j->w), mp_obj_new_int(j->h), mp_obj_new_int(j->ow), mp_obj_new_int(j->oh)};
    return mp_obj_new_tuple(4, t);
}

}  // namespace

static mp_obj_t l_jpg_load(size_t n_args, const mp_obj_t *args) {
    int key = I(args[0]);
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[1], &b, MP_BUFFER_READ);
    int min_w = I(args[2]), min_h = I(args[3]);
    JSlot *old = jfind(key);
    if (old) jfree(*old);

    jpeg_decompress_struct cinfo;
    JErr jerr;
    cinfo.err = jpeg_std_error(&jerr.pub);
    jerr.pub.error_exit = jerr_exit;
    jerr.pub.output_message = jerr_out;
    uint8_t *volatile px = nullptr;
    if (setjmp(jerr.jb)) {
        jpeg_destroy_decompress(&cinfo);
        free(px);
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("jpg_load: bad JPEG"));
    }
    jpeg_create_decompress(&cinfo);
    jpeg_mem_src(&cinfo, (const unsigned char *)b.buf, (unsigned long)b.len);
    jpeg_read_header(&cinfo, TRUE);
    int ow = (int)cinfo.image_width, oh = (int)cinfo.image_height;
    int m = 8;
    if (min_w > 0 || min_h > 0) {
        for (m = 1; m < 8; m++) {
            if ((ow * m + 7) / 8 >= min_w && (oh * m + 7) / 8 >= min_h) break;
        }
    }
    cinfo.scale_num = m;
    cinfo.scale_denom = 8;
    // カラーの画面では、色のある JPEG は RGB のまま展開する
    int cc = (CB == 3 && cinfo.num_components >= 3) ? 3 : 1;
    cinfo.out_color_space = cc == 3 ? JCS_RGB : JCS_GRAYSCALE;
    cinfo.dct_method = JDCT_ISLOW;
    cinfo.do_fancy_upsampling = FALSE;
    jpeg_calc_output_dimensions(&cinfo);
    int w = (int)cinfo.output_width, h = (int)cinfo.output_height;
    size_t need = (size_t)w * h * cc;
    // 入りきらなければ古いものから捨てる
    while (jbytes + need > JMAX) {
        JSlot *lru = nullptr;
        for (auto &j : jslots) {
            if (j.px && (!lru || j.used < lru->used)) lru = &j;
        }
        if (!lru) break;
        jfree(*lru);
    }
    JSlot *slot = nullptr;
    for (auto &j : jslots) {
        if (!j.px) { slot = &j; break; }
    }
    if (!slot) {
        for (auto &j : jslots) {
            if (!slot || j.used < slot->used) slot = &j;
        }
        jfree(*slot);
    }
    px = (uint8_t *)malloc(need ? need : 1);
    if (!px) {
        jpeg_destroy_decompress(&cinfo);
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("jpg_load"));
    }
    jpeg_start_decompress(&cinfo);
    while (cinfo.output_scanline < cinfo.output_height) {
        JSAMPROW rows[16];
        int n = 0;
        for (; n < 16 && (int)cinfo.output_scanline + n < h; n++) rows[n] = px + (size_t)(cinfo.output_scanline + n) * w * cc;
        jpeg_read_scanlines(&cinfo, rows, n);
    }
    jpeg_finish_decompress(&cinfo);
    jpeg_destroy_decompress(&cinfo);
    if (cc == 3) {
        // 白黒をカラーで保存しただけのページ（色のある画素が 0.5% 未満）はグレーにする。
        // 色のまま出すと、めくるたびにカラー用の点滅する書き換えになってしまう
        size_t npx = (size_t)w * h, tinted = 0;
        for (size_t i = 0; i < npx; i++) {
            const uint8_t *q = px + i * 3;
            int d1 = q[0] - q[1], d2 = q[1] - q[2];
            if (d1 > 24 || d1 < -24 || d2 > 24 || d2 < -24) tinted++;
        }
        if (tinted * 200 < npx) {
            for (size_t i = 0; i < npx; i++) {
                const uint8_t *q = px + i * 3;
                px[i] = (uint8_t)((q[0] * 77 + q[1] * 150 + q[2] * 29) >> 8);
            }
            uint8_t *g = (uint8_t *)realloc(px, npx ? npx : 1);
            if (g) px = g;
            cc = 1;
            need = npx;
        }
    }
    slot->key = key;
    slot->w = w;
    slot->h = h;
    slot->ow = ow;
    slot->oh = oh;
    slot->c = cc;
    slot->px = px;
    slot->used = ++jtick;
    jbytes += need;
    return jinfo(slot);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_jpg_load_obj, 4, 4, l_jpg_load);

static mp_obj_t l_jpg_has(mp_obj_t k) {
    JSlot *j = jfind(I(k));
    return j ? jinfo(j) : mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(l_jpg_has_obj, l_jpg_has);

static mp_obj_t l_jpg_clear(void) {
    for (auto &j : jslots) jfree(j);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_jpg_clear_obj, l_jpg_clear);

namespace {

// d0 から n ドット分の、展開したものの中の位置 a[i] と、次のドットを混ぜる割合 t[i]（0〜256）
void jpg_steps(int n, int d0, float b, float k, int len, int *a, int *t) {
    for (int i = 0; i < n; i++) {
        float u = b + (d0 + i + 0.5f) * k - 0.5f;
        if (u < 0) u = 0;
        if (u > len - 1) u = (float)(len - 1);
        int q = (int)u;
        if (q >= len - 1) q = len - 2 < 0 ? 0 : len - 2;
        a[i] = q;
        t[i] = len < 2 ? 0 : (int)((u - q) * 256.0f);
    }
}

// 画面を回しているときの jpg_draw。(dx, dy, dw, dh) は回した向きでのドット。
// 横向きではスプライトを縦に飛び飛びに書くことになるので、キャッシュに乗るよう 16 列ずつ進める
void jpg_draw_rot(const JSlot *j, float sx, float sy, float sw, float sh, int dx, int dy, int dw, int dh) {
    int r = sp->getRotation() & 3;
    int RW = r & 1 ? SH : SW, RH = r & 1 ? SW : SH;
    int x0 = dx < 0 ? 0 : dx, x1 = dx + dw > RW ? RW : dx + dw;
    int y0 = dy < 0 ? 0 : dy, y1 = dy + dh > RH ? RH : dy + dh;
    if (x0 >= x1 || y0 >= y1) return;
    int n = x1 - x0, m = y1 - y0;
    int *xi = (int *)malloc(sizeof(int) * 2 * (n + m));
    if (!xi) mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("jpg_draw"));
    int *xf = xi + n, *yi = xf + n, *yf = yi + m;
    float fx = (float)j->w / j->ow, fy = (float)j->h / j->oh;
    jpg_steps(n, x0 - dx, sx * fx, sw * fx / dw, j->w, xi, xf);
    jpg_steps(m, y0 - dy, sy * fy, sh * fy / dh, j->h, yi, yf);
    // 回した向きの (x, y) は、スプライトの base + x * ux + y * uy ドット目
    ptrdiff_t base, ux, uy;
    switch (r) {
        case 1: base = SW - 1; ux = SW; uy = -1; break;
        case 2: base = (ptrdiff_t)SW * SH - 1; ux = -1; uy = -(ptrdiff_t)SW; break;
        default: base = (ptrdiff_t)SW * (SH - 1); ux = -(ptrdiff_t)SW; uy = 1; break;
    }
    uint8_t *dst = (uint8_t *)sp->getBuffer();
    int jc = j->c, nx = j->w > 1 ? jc : 0;
    size_t stride = (size_t)j->w * jc, ny = j->h > 1 ? stride : 0;
    for (int xb = 0; xb < n; xb += 16) {
        int xe = xb + 16 < n ? xb + 16 : n;
        for (int y = 0; y < m; y++) {
            const uint8_t *r0 = j->px + yi[y] * stride, *r1 = r0 + ny;
            int wy = yf[y];
            uint8_t *o = dst + (base + (ptrdiff_t)(x0 + xb) * ux + (ptrdiff_t)(y0 + y) * uy) * CB;
            for (int i = xb; i < xe; i++, o += ux * CB) {
                int a = xi[i] * jc, t = xf[i];
                for (int k = 0; k < CB; k++) {
                    int c = a + (jc == 3 ? k : 0);
                    int top = r0[c] * (256 - t) + r0[c + nx] * t;
                    int bot = r1[c] * (256 - t) + r1[c + nx] * t;
                    o[k] = (uint8_t)((top * (256 - wy) + bot * wy) >> 16);
                }
            }
        }
    }
    free(xi);
    mark_hr(x0, y0, n, m);
}

}  // namespace

static mp_obj_t l_jpg_draw(size_t n_args, const mp_obj_t *args) {
    need();
    JSlot *j = jfind(I(args[0]));
    if (!j) mp_raise_msg(&mp_type_KeyError, MP_ERROR_TEXT("jpg_draw"));
    float sx = (float)mp_obj_get_float(args[1]), sy = (float)mp_obj_get_float(args[2]);
    float sw = (float)mp_obj_get_float(args[3]), sh = (float)mp_obj_get_float(args[4]);
    int dx = I(args[5]), dy = I(args[6]), dw = I(args[7]), dh = I(args[8]);
    if (dw <= 0 || dh <= 0 || sw <= 0 || sh <= 0) return mp_const_none;
    if (sp->getRotation() & 3) {
        jpg_draw_rot(j, sx, sy, sw, sh, dx, dy, dw, dh);
        return mp_const_none;
    }
    // 元の画像の座標 → 展開したものの座標
    float fx = (float)j->w / j->ow, fy = (float)j->h / j->oh;
    float kx = sw * fx / dw, ky = sh * fy / dh;  // 描く 1 ドットあたり、展開したもののドット
    float bx = sx * fx, by = sy * fy;
    int x0 = dx < 0 ? 0 : dx, x1 = dx + dw > SW ? SW : dx + dw;
    int y0 = dy < 0 ? 0 : dy, y1 = dy + dh > SH ? SH : dy + dh;
    if (x0 >= x1 || y0 >= y1) return mp_const_none;
    int n = x1 - x0;
    int *xi = (int *)malloc(sizeof(int) * n * 2);
    if (!xi) mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("jpg_draw"));
    int *xf = xi + n;
    int W = j->w, H = j->h;
    for (int i = 0; i < n; i++) {
        float u = bx + (x0 + i - dx + 0.5f) * kx - 0.5f;
        if (u < 0) u = 0;
        if (u > W - 1) u = (float)(W - 1);
        int a = (int)u;
        if (a >= W - 1) a = W - 2 < 0 ? 0 : W - 2;
        xi[i] = a;
        xf[i] = (int)((u - a) * 256.0f);
        if (xf[i] > 256) xf[i] = 256;
    }
    uint8_t *dst = (uint8_t *)sp->getBuffer();
    if (CB == 3) {
        // RGB のスプライト: 展開したもの（グレーか RGB）を 1 色ずつ伸び縮みして書く
        int jc = j->c;
        for (int y = y0; y < y1; y++) {
            float v = by + (y - dy + 0.5f) * ky - 0.5f;
            if (v < 0) v = 0;
            if (v > H - 1) v = (float)(H - 1);
            int b0 = (int)v;
            if (b0 >= H - 1) b0 = H - 2 < 0 ? 0 : H - 2;
            int wy = (int)((v - b0) * 256.0f);
            const uint8_t *r0 = j->px + (size_t)b0 * W * jc;
            const uint8_t *r1 = H > 1 ? r0 + (size_t)W * jc : r0;
            uint8_t *o = dst + ((size_t)y * SW + x0) * 3;
            for (int i = 0; i < n; i++) {
                int a = W == 1 ? 0 : xi[i], t = W == 1 ? 0 : xf[i];
                int a1 = W == 1 ? 0 : a + 1;
                for (int k = 0; k < 3; k++) {
                    int ch = jc == 3 ? k : 0;
                    int top = r0[a * jc + ch] * (256 - t) + r0[a1 * jc + ch] * t;
                    int bot = r1[a * jc + ch] * (256 - t) + r1[a1 * jc + ch] * t;
                    o[i * 3 + k] = (uint8_t)((top * (256 - wy) + bot * wy) >> 16);
                }
            }
        }
        free(xi);
        mark_hr(x0, y0, x1 - x0, y1 - y0);
        return mp_const_none;
    }
    for (int y = y0; y < y1; y++) {
        float v = by + (y - dy + 0.5f) * ky - 0.5f;
        if (v < 0) v = 0;
        if (v > H - 1) v = (float)(H - 1);
        int b0 = (int)v;
        if (b0 >= H - 1) b0 = H - 2 < 0 ? 0 : H - 2;
        int wy = (int)((v - b0) * 256.0f);
        const uint8_t *r0 = j->px + (size_t)b0 * W;
        const uint8_t *r1 = H > 1 ? r0 + W : r0;
        uint8_t *o = dst + (size_t)y * SW + x0;
        if (W == 1) {
            for (int i = 0; i < n; i++) o[i] = (uint8_t)((r0[0] * (256 - wy) + r1[0] * wy) >> 8);
            continue;
        }
        for (int i = 0; i < n; i++) {
            int a = xi[i], t = xf[i];
            int top = r0[a] * (256 - t) + r0[a + 1] * t;
            int bot = r1[a] * (256 - t) + r1[a + 1] * t;
            o[i] = (uint8_t)((top * (256 - wy) + bot * wy) >> 16);
        }
    }
    free(xi);
    mark_hr(x0, y0, x1 - x0, y1 - y0);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_jpg_draw_obj, 9, 9, l_jpg_draw);

namespace {
const uint8_t BAYER[8][8] = {
    {0, 32, 8, 40, 2, 34, 10, 42},  {48, 16, 56, 24, 50, 18, 58, 26}, {12, 44, 4, 36, 14, 46, 6, 38},
    {60, 28, 52, 20, 62, 30, 54, 22}, {3, 35, 11, 43, 1, 33, 9, 41},  {51, 19, 59, 27, 49, 17, 57, 25},
    {15, 47, 7, 39, 13, 45, 5, 37}, {63, 31, 55, 23, 61, 29, 53, 21},
};
}  // namespace

// dither([x, y, w, h]): スプライト全体（か、回転なしのドットの矩形の中だけ）を白と黒だけにする（組織的ディザ 8x8）。灰色の絵を、灰色を出せない速い書き換え（DU / A2）で
// 出すため（flush は灰色が 1 画素でもあると GL16 に落とす）。ほぼ白・ほぼ黒は、点が散らないようにそのまま白・黒にする
static mp_obj_t l_dither(size_t n_args, const mp_obj_t *args) {
    need();
    int x0 = 0, y0 = 0, x1 = SW, y1 = SH;
    if (n_args >= 4) {
        int x = I(args[0]), y = I(args[1]), w = I(args[2]), h = I(args[3]);
        x0 = x < 0 ? 0 : x;
        y0 = y < 0 ? 0 : y;
        x1 = x + w > SW ? SW : x + w;
        y1 = y + h > SH ? SH : y + h;
        if (x0 >= x1 || y0 >= y1) return mp_const_none;
    }
    uint8_t *px = (uint8_t *)sp->getBuffer();
    for (int y = y0; y < y1; y++) {
        uint8_t th[8];
        for (int i = 0; i < 8; i++) th[i] = (uint8_t)(34 + BAYER[y & 7][i] * 3);  // 34〜223
        uint8_t *row = px + (size_t)y * SW * CB;
        if (CB == 1) {
            for (int x = x0; x < x1; x++) row[x] = row[x] > th[x & 7] ? 0xFF : 0x00;
        } else {
            for (int x = x0; x < x1; x++) {
                uint8_t *q = row + x * 3;
                int v = (q[0] * 77 + q[1] * 150 + q[2] * 29) >> 8;
                q[0] = q[1] = q[2] = v > th[x & 7] ? 0xFF : 0x00;
            }
        }
    }
    if (n_args < 4) {
        mark_all();
        return mp_const_none;
    }
    // (x0, y0) からの矩形は回転なしのドットなので、じかに「まだ出していない範囲」に足す
    if (x0 < dx0) dx0 = x0;
    if (y0 < dy0) dy0 = y0;
    if (x1 > dx1) dx1 = x1;
    if (y1 > dy1) dy1 = y1;
    if (!pending_mode || epd_mode < pending_mode) pending_mode = epd_mode;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_dither_obj, 0, 4, l_dither);

// --- 手書き（ノートアプリ）: スプライトのドット（回転なし）にじかに描く。字や図形と違い拡大しないので、画面の細かさのまま線が引ける
//
// ink(pts, color, mode=4)
//   pts は int16 の並び（array('h')）で、点ごとに x, y, r4（太さの半径の 4 倍。0.25 ドット刻み）。点を順に丸い端の線でつなぐ
//   （1 点だけなら丸を打つ）。座標はスプライトの回転なしのドット（view_xy で画面の座標から得る）。
//   color は 0xRRGGBB。ぼかさない（白か黒だけなら、次の flush を DU / A2 の速い書き換えにできる）。
//   mode は次の flush の更新モード（3 = DU、4 = A2。ほかに描いたものがあれば、きれいな方になる）。描いた範囲 (x, y, w, h) を返す
// view_xy(fx, fy) -> (sx, sy) か None    Kindle の画面（fb）のドットを、スプライトの回転なしのドットにする（ペンの座標）
// fb_xy(sx, sy) -> (fx, fy)               その逆（ペンの向き合わせの的を、fb のどこに出したか）
// geom() -> (SW, SH, PW, PH)              スプライトの大きさと、論理座標の画面の大きさ
// ink_fill(x, y, w, h, color, mode=3)     スプライトの回転なしのドットの矩形を塗る
// snap_save(slot=0)・snap_restore(x, y, w, h, mode=4, slot=0)・snap_free(slot=0)   スプライトの控え（2 つまで）
// ink_clip(x, y, w, h)・ink_clip()         ink・ink2・ink_fill・item_draw を、この矩形の中だけに描く（引数なしで解く）
// ink2(pts, lum, mode=4, alpha=255, fill=0, marker=False)   濃さ lum（0 黒〜255 白）の線を、白と黒の点の混ぜ具合で描く。
//   alpha は不透明度、fill は囲んだ中の塗りの不透明度（0 = 塗らない、負なら塗るだけで線は描かない）。marker なら、下の黒を残して重ねる。返すものは ink と同じ
// text_size(str, px, bold, serif) -> (w, h)   高さ px の字で組んだ大きさ（行は px x 1.36）
// item_text(key, str, px, bold, serif, lum, halo) -> (w, h)   字の絵を作って覚える。halo は白ふちの濃さ（-1 = 付けない）
// item_img(key, data, w, h)                PNG・JPEG を w x h の絵にして覚える。読めなければ False
// item_has(key)・item_draw(key, x, y, alpha=255, mode=3)・item_clear()   覚えた絵を、白と黒の点にして置く（合わせて 32MB まで）
// save_jpg(path, x, y, w, h, quality=90)  スプライトの回転なしのドットの矩形を JPEG に書く（ノートのページを PC で見る）

extern "C++" {  // テンプレートを使うため
namespace {

inline void ink_px(uint8_t *buf, int x, int y, uint32_t c) {
    if (CB == 1) {
        buf[(size_t)y * SW + x] = (uint8_t)(((c >> 16 & 0xFF) * 77 + (c >> 8 & 0xFF) * 151 + (c & 0xFF) * 28) >> 8);
    } else {
        uint8_t *p = buf + ((size_t)y * SW + x) * 3;
        p[0] = (uint8_t)(c >> 16);
        p[1] = (uint8_t)(c >> 8);
        p[2] = (uint8_t)c;
    }
}

// 描いてよい範囲（ink_clip）。cx1 が負なら全体
int cx0 = 0, cy0 = 0, cx1 = -1, cy1 = -1;
void clip_box(int &x0, int &y0, int &x1, int &y1) {  // x1・y1 は「次のドット」
    int a = 0, b = 0, c = SW, d = SH;
    if (cx1 >= 0) {
        if (cx0 > a) a = cx0;
        if (cy0 > b) b = cy0;
        if (cx1 < c) c = cx1;
        if (cy1 < d) d = cy1;
    }
    if (x0 < a) x0 = a;
    if (y0 < b) y0 = b;
    if (x1 > c) x1 = c;
    if (y1 > d) y1 = d;
}

// 濃さ lum・不透明度 alpha の 1 ドット。場所で決まる模様なので、何度重ねて描いても同じになる
inline void shade_px(uint8_t *buf, int x, int y, int lum, int alpha, bool marker) {
    if (alpha < 255 && alpha <= BAYER[(x + 3) & 7][(y + 5) & 7] * 4 + 1) return;
    bool white = lum > 34 + BAYER[y & 7][x & 7] * 3;  // dither() と同じ
    if (white && marker) return;
    size_t o = ((size_t)y * SW + x) * CB;
    memset(buf + o, white ? 0xFF : 0x00, CB);
}

void mark_ink(int x0, int y0, int x1, int y1, int mode) {
    if (x0 >= x1 || y0 >= y1) return;
    if (x0 < dx0) dx0 = x0;
    if (y0 < dy0) dy0 = y0;
    if (x1 > dx1) dx1 = x1;
    if (y1 > dy1) dy1 = y1;
    if (!pending_mode || mode < pending_mode) pending_mode = mode;
}

mp_obj_t box_tuple(const int bb[4]) {
    mp_obj_t t[4] = {mp_obj_new_int(bb[0]), mp_obj_new_int(bb[1]), mp_obj_new_int(bb[2] > bb[0] ? bb[2] - bb[0] : 0),
                     mp_obj_new_int(bb[3] > bb[1] ? bb[3] - bb[1] : 0)};
    return mp_obj_new_tuple(4, t);
}

struct SolidPen {
    uint8_t *buf;
    uint32_t c;
    inline void operator()(int x, int y) const { ink_px(buf, x, y, c); }
};
struct ShadePen {
    uint8_t *buf;
    int lum, alpha;
    bool marker;
    inline void operator()(int x, int y) const { shade_px(buf, x, y, lum, alpha, marker); }
};

// (x0, y0) 半径 r0 から (x1, y1) 半径 r1 までの、太さの変わる線（両端は丸）。描いた範囲を bb に足す
template <class Pen>
void ink_seg(const Pen &pen, float x0, float y0, float r0, float x1, float y1, float r1, int bb[4]) {
    float rm = r0 > r1 ? r0 : r1;
    int bx0 = (int)floorf((x0 < x1 ? x0 : x1) - rm), by0 = (int)floorf((y0 < y1 ? y0 : y1) - rm);
    int bx1 = (int)ceilf((x0 > x1 ? x0 : x1) + rm), by1 = (int)ceilf((y0 > y1 ? y0 : y1) + rm);
    bx1++;
    by1++;
    clip_box(bx0, by0, bx1, by1);
    if (bx0 >= bx1 || by0 >= by1) return;
    float dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy;
    for (int y = by0; y < by1; y++) {
        float py = y + 0.5f - y0;
        for (int x = bx0; x < bx1; x++) {
            float px = x + 0.5f - x0;
            float t = l2 > 0 ? (px * dx + py * dy) / l2 : 0;
            if (t < 0) t = 0;
            if (t > 1) t = 1;
            float ex = px - t * dx, ey = py - t * dy, r = r0 + (r1 - r0) * t;
            if (ex * ex + ey * ey <= r * r) pen(x, y);
        }
    }
    if (bx0 < bb[0]) bb[0] = bx0;
    if (by0 < bb[1]) bb[1] = by0;
    if (bx1 > bb[2]) bb[2] = bx1;
    if (by1 > bb[3]) bb[3] = by1;
}

template <class Pen>
void ink_line(const Pen &pen, const int16_t *p, size_t n, int bb[4]) {
    for (size_t i = 0; i < n; i++) {
        size_t j = i ? i - 1 : 0;
        if (i == 0 && n > 1) continue;
        ink_seg(pen, p[j * 3], p[j * 3 + 1], p[j * 3 + 2] / 4.0f, p[i * 3], p[i * 3 + 1], p[i * 3 + 2] / 4.0f, bb);
    }
}

// 折れ線を閉じた形の中を塗る（巻き数が 0 でない所。Xournal++・ブラウザと同じ）
template <class Pen>
void ink_poly(const Pen &pen, const int16_t *p, size_t n, int bb[4]) {
    int x0 = 1 << 20, y0 = 1 << 20, x1 = -(1 << 20), y1 = -(1 << 20);
    for (size_t i = 0; i < n; i++) {
        int x = p[i * 3], y = p[i * 3 + 1];
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
    }
    clip_box(x0, y0, x1, y1);
    if (n < 3 || x0 >= x1 || y0 >= y1) return;
    std::vector<std::pair<float, int>> xs;
    for (int y = y0; y < y1; y++) {
        float yc = y + 0.5f;
        xs.clear();
        for (size_t i = 0; i < n; i++) {
            size_t j = i + 1 < n ? i + 1 : 0;
            float ay = p[i * 3 + 1], by = p[j * 3 + 1];
            if ((ay <= yc) == (by <= yc)) continue;
            float ax = p[i * 3], bx = p[j * 3];
            xs.push_back({ax + (yc - ay) * (bx - ax) / (by - ay), ay < by ? 1 : -1});
        }
        std::sort(xs.begin(), xs.end());
        int wind = 0;
        for (size_t k = 0; k + 1 < xs.size(); k++) {
            wind += xs[k].second;
            if (!wind) continue;
            int a = (int)ceilf(xs[k].first - 0.5f), b = (int)ceilf(xs[k + 1].first - 0.5f);
            if (a < x0) a = x0;
            if (b > x1) b = x1;
            for (int x = a; x < b; x++) pen(x, y);
        }
    }
    if (x0 < bb[0]) bb[0] = x0;
    if (y0 < bb[1]) bb[1] = y0;
    if (x1 > bb[2]) bb[2] = x1;
    if (y1 > bb[3]) bb[3] = y1;
}

// 字と画像の絵（濃さと不透明度を 1 ドット 1 バイトずつ）
struct Item {
    long key = 0;
    int w = 0, h = 0, pad = 0;
    std::vector<uint8_t> v, a;
    uint32_t used = 0;
};
std::vector<Item *> items;
size_t item_bytes = 0;
uint32_t item_tick = 0;

Item *item_find(long key) {
    for (Item *i : items) {
        if (i->key == key) {
            i->used = ++item_tick;
            return i;
        }
    }
    return nullptr;
}
void item_drop(size_t k) {
    item_bytes -= items[k]->v.size() * 2;
    delete items[k];
    items.erase(items.begin() + k);
}
Item *item_new(long key, int w, int h, int pad) {
    for (size_t k = 0; k < items.size(); k++) {
        if (items[k]->key == key) {
            item_drop(k);
            break;
        }
    }
    size_t need = (size_t)w * h * 2;
    while (!items.empty() && item_bytes + need > ((size_t)32 << 20)) {
        size_t lru = 0;
        for (size_t k = 1; k < items.size(); k++) {
            if (items[k]->used < items[lru]->used) lru = k;
        }
        item_drop(lru);
    }
    Item *i = new Item();
    i->key = key;
    i->w = w;
    i->h = h;
    i->pad = pad;
    i->v.assign((size_t)w * h, 0);
    i->a.assign((size_t)w * h, 0);
    i->used = ++item_tick;
    item_bytes += need;
    items.push_back(i);
    return i;
}
constexpr int ITEM_MAX = 6000;  // 1 辺のドット数の上限

// 画像を元の大きさのまま、濃さと不透明度に展開する（M5GFX の drawPng は、灰色のスプライトでは透けた所が正しく出ない）
struct Pic {
    int w = 0, h = 0;
    std::vector<uint8_t> v, a;
    const uint8_t *src = nullptr;
    size_t len = 0, pos = 0;
    bool start(int iw, int ih) {
        if (iw < 1 || ih < 1 || (int64_t)iw * ih > 24000000) return false;
        w = iw;
        h = ih;
        v.assign((size_t)w * h, 255);
        a.assign((size_t)w * h, 0);
        return true;
    }
};

uint32_t pic_read(void *u, uint8_t *buf, uint32_t n) {
    Pic *p = (Pic *)u;
    if (n > p->len - p->pos) n = (uint32_t)(p->len - p->pos);
    if (buf) memcpy(buf, p->src + p->pos, n);
    p->pos += n;
    return n;
}
void pic_row(void *u, uint32_t x, uint32_t y, uint_fast8_t div_x, size_t n, const uint8_t *q) {
    Pic *p = (Pic *)u;
    if ((int)y >= p->h) return;
    for (; n; n--, x += div_x, q += 4) {
        if ((int)x >= p->w) return;
        size_t o = (size_t)y * p->w + x;
        p->a[o] = q[0];
        p->v[o] = (uint8_t)((q[1] * 77 + q[2] * 151 + q[3] * 28) >> 8);
    }
}
bool pic_png(Pic &p, const uint8_t *d, size_t n) {
    pngle_t *g = lgfx_pngle_new();
    if (!g) return false;
    p.src = d;
    p.len = n;
    bool ok = lgfx_pngle_prepare(g, pic_read, &p) >= 0 && p.start((int)lgfx_pngle_get_width(g), (int)lgfx_pngle_get_height(g)) &&
              lgfx_pngle_decomp(g, pic_row) >= 0;
    lgfx_pngle_destroy(g);
    return ok;
}
bool pic_jpg(Pic &p, const uint8_t *d, size_t n) {
    jpeg_decompress_struct c;
    JErr e;
    c.err = jpeg_std_error(&e.pub);
    e.pub.error_exit = jerr_exit;
    e.pub.output_message = jerr_out;
    if (setjmp(e.jb)) {
        jpeg_destroy_decompress(&c);
        return false;
    }
    jpeg_create_decompress(&c);
    jpeg_mem_src(&c, (const unsigned char *)d, (unsigned long)n);
    jpeg_read_header(&c, TRUE);
    c.out_color_space = JCS_GRAYSCALE;
    jpeg_start_decompress(&c);
    if (!p.start((int)c.output_width, (int)c.output_height)) {
        jpeg_destroy_decompress(&c);
        return false;
    }
    while (c.output_scanline < c.output_height) {
        JSAMPROW row = p.v.data() + (size_t)c.output_scanline * p.w;
        jpeg_read_scanlines(&c, &row, 1);
    }
    memset(p.a.data(), 255, p.a.size());
    jpeg_finish_decompress(&c);
    jpeg_destroy_decompress(&c);
    return true;
}

// 字の組み方はブラウザ版（haoling/ink-web の web/render.js）と同じ: 1 行目の基線が 1.07、行の高さが 1.36（字の大きさに対して）
constexpr float TEXT_BASE = 1.07f, TEXT_LINE = 1.36f;

void text_font(lgfx::LGFX_Sprite &t, float px, bool bold, bool serif) {
    const lgfx::IFont *f = load_vlw(42, false, serif, bold);
    if (!f) f = load_vlw(42, false, false, bold);
    if (!f) f = load_vlw(42);
    t.setFont(f ? f : (const lgfx::IFont *)&fonts::efontJA_24);
    t.setTextSize(px / (f ? 42 : 24));
    t.setTextWrap(false);
}

// 行ごとに f(行の文字列, 何行目) を呼ぶ。行の数を返す
template <class F>
int each_line(const char *s, F f) {
    int n = 0;
    while (true) {
        const char *e = strchr(s, '\n');
        std::string line = e ? std::string(s, e - s) : std::string(s);
        f(line.c_str(), n++);
        if (!e) return n;
        s = e + 1;
    }
}

void text_measure(const char *s, float px, bool bold, bool serif, int *w, int *h) {
    lgfx::LGFX_Sprite t;
    text_font(t, px, bold, serif);
    float mw = px * 0.3f;
    int n = each_line(s, [&](const char *line, int) {
        float lw = t.textWidth(line);
        if (lw > mw) mw = lw;
    });
    *w = (int)ceilf(mw);
    *h = (int)ceilf(n * px * TEXT_LINE);
}

}  // namespace
}  // extern "C++"

static mp_obj_t l_ink(size_t n_args, const mp_obj_t *args) {
    need();
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[0], &b, MP_BUFFER_READ);
    uint32_t c = color(args[1]);
    int mode = n_args > 2 ? I(args[2]) : 4;
    const int16_t *p = (const int16_t *)b.buf;
    size_t n = b.len / (sizeof(int16_t) * 3);
    uint8_t *buf = (uint8_t *)sp->getBuffer();
    int bb[4] = {SW, SH, 0, 0};
    ink_line(SolidPen{buf, c}, p, n, bb);
    mark_ink(bb[0], bb[1], bb[2], bb[3], mode);
    return box_tuple(bb);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_ink_obj, 2, 3, l_ink);

static mp_obj_t l_ink2(size_t n_args, const mp_obj_t *args) {
    need();
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[0], &b, MP_BUFFER_READ);
    int lum = I(args[1]);
    int mode = n_args > 2 ? I(args[2]) : 4, alpha = n_args > 3 ? I(args[3]) : 255, fill = n_args > 4 ? I(args[4]) : 0;
    bool marker = n_args > 5 && mp_obj_is_true(args[5]);
    const int16_t *p = (const int16_t *)b.buf;
    size_t n = b.len / (sizeof(int16_t) * 3);
    uint8_t *buf = (uint8_t *)sp->getBuffer();
    int bb[4] = {SW, SH, 0, 0};
    bool line = fill >= 0;
    if (!line) fill = -fill;
    if (fill > 0) ink_poly(ShadePen{buf, lum, fill >= 255 ? alpha : alpha * fill / 255, marker}, p, n, bb);
    if (line) ink_line(ShadePen{buf, lum, alpha, marker}, p, n, bb);
    mark_ink(bb[0], bb[1], bb[2], bb[3], mode);
    return box_tuple(bb);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_ink2_obj, 2, 6, l_ink2);

static mp_obj_t l_ink_clip(size_t n_args, const mp_obj_t *args) {
    if (n_args < 4) {
        cx1 = cy1 = -1;
        return mp_const_none;
    }
    cx0 = I(args[0]);
    cy0 = I(args[1]);
    int w = I(args[2]), h = I(args[3]);
    cx1 = cx0 + w < 0 || w <= 0 ? 0 : cx0 + w;
    cy1 = cy0 + h < 0 || h <= 0 ? 0 : cy0 + h;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_ink_clip_obj, 0, 4, l_ink_clip);

static mp_obj_t l_text_size(size_t n_args, const mp_obj_t *args) {
    int w, h;
    text_measure(mp_obj_str_get_str(args[0]), (float)mp_obj_get_float(args[1]), mp_obj_is_true(args[2]), mp_obj_is_true(args[3]), &w, &h);
    mp_obj_t t[2] = {mp_obj_new_int(w), mp_obj_new_int(h)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_text_size_obj, 4, 4, l_text_size);

static mp_obj_t l_item_text(size_t n_args, const mp_obj_t *args) {
    long key = mp_obj_get_int_truncated(args[0]);
    const char *s = mp_obj_str_get_str(args[1]);
    float px = (float)mp_obj_get_float(args[2]);
    bool bold = mp_obj_is_true(args[3]), serif = mp_obj_is_true(args[4]);
    int lum = I(args[5]), halo = I(args[6]);
    int w, h;
    text_measure(s, px, bold, serif, &w, &h);
    mp_obj_t t[2] = {mp_obj_new_int(w), mp_obj_new_int(h)};
    float hr = halo >= 0 ? px * 0.13f : 0;  // 白ふちの太さ（ブラウザ版は、太さ 0.26 の線で縁取る）
    int pad = (int)ceilf(hr) + 2;
    int W = w + pad * 2, H = h + pad * 2;
    if (W > ITEM_MAX || H > ITEM_MAX) return mp_const_none;
    lgfx::LGFX_Sprite c;
    c.setColorDepth(lgfx::grayscale_8bit);
    if (!c.createSprite(W, H)) mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("item_text"));
    c.fillScreen(0x000000u);
    text_font(c, px, bold, serif);
    c.setTextColor(0xFFFFFFu);
    c.setTextDatum(lgfx::baseline_left);
    each_line(s, [&](const char *line, int i) { c.drawString(line, pad, pad + (int)lroundf(px * (TEXT_BASE + TEXT_LINE * i))); });
    const uint8_t *g = (const uint8_t *)c.getBuffer();
    Item *it = item_new(key, W, H, pad);
    if (halo >= 0) {
        // ふちは、字のドットを半径 hr の丸で太らせたもの。横の広がりを行ごとに決めて重ねる
        int R = (int)ceilf(hr);
        std::vector<int> d(W);  // その行で、字のドットまでの左右の近さ
        for (int y = 0; y < H; y++) {
            const uint8_t *row = g + (size_t)y * W;
            int near = 1 << 20;
            for (int x = 0; x < W; x++) {
                near = row[x] >= 128 ? 0 : near + 1;
                d[x] = near;
            }
            near = 1 << 20;
            for (int x = W - 1; x >= 0; x--) {
                near = row[x] >= 128 ? 0 : near + 1;
                if (near < d[x]) d[x] = near;
            }
            for (int dy = -R; dy <= R; dy++) {
                int yy = y + dy;
                if (yy < 0 || yy >= H || dy * dy > hr * hr) continue;
                int reach = (int)sqrtf(hr * hr - dy * dy);
                uint8_t *a = it->a.data() + (size_t)yy * W, *v = it->v.data() + (size_t)yy * W;
                for (int x = 0; x < W; x++) {
                    if (d[x] <= reach) {
                        a[x] = 255;
                        v[x] = (uint8_t)halo;
                    }
                }
            }
        }
    }
    for (size_t i = 0; i < (size_t)W * H; i++) {
        if (g[i] >= 128) {
            it->a[i] = 255;
            it->v[i] = (uint8_t)lum;
        }
    }
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_item_text_obj, 7, 7, l_item_text);

static mp_obj_t l_item_img(size_t n_args, const mp_obj_t *args) {
    long key = mp_obj_get_int_truncated(args[0]);
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[1], &b, MP_BUFFER_READ);
    const uint8_t *d = (const uint8_t *)b.buf;
    int w = I(args[2]), h = I(args[3]);
    if (w < 1 || h < 1 || w > ITEM_MAX || h > ITEM_MAX || b.len < 24) return mp_const_false;
    Pic pic;
    bool ok = false;
    if (d[0] == 0x89 && d[1] == 'P') ok = pic_png(pic, d, b.len);
    else if (d[0] == 0xFF && d[1] == 0xD8) ok = pic_jpg(pic, d, b.len);
    if (!ok) return mp_const_false;
    Item *it = item_new(key, w, h, 0);
    for (int y = 0; y < h; y++) {
        int y0 = (int)((int64_t)y * pic.h / h), y1 = (int)((int64_t)(y + 1) * pic.h / h);
        if (y1 <= y0) y1 = y0 + 1;
        for (int x = 0; x < w; x++) {
            int x0 = (int)((int64_t)x * pic.w / w), x1 = (int)((int64_t)(x + 1) * pic.w / w);
            if (x1 <= x0) x1 = x0 + 1;
            // 縮めるときは、入る範囲の平均（不透明度で重みを付ける）
            uint32_t sv = 0, sa = 0;
            for (int j = y0; j < y1; j++) {
                for (int i = x0; i < x1; i++) {
                    size_t o = (size_t)j * pic.w + i;
                    sa += pic.a[o];
                    sv += pic.v[o] * pic.a[o] / 255u;
                }
            }
            size_t o = (size_t)y * w + x;
            it->a[o] = (uint8_t)(sa / ((uint32_t)(x1 - x0) * (y1 - y0)));
            uint32_t v = sa ? sv * 255u / sa : 255;
            it->v[o] = (uint8_t)(v > 255 ? 255 : v);
        }
    }
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_item_img_obj, 4, 4, l_item_img);

static mp_obj_t l_item_has(mp_obj_t k) { return mp_obj_new_bool(item_find(mp_obj_get_int_truncated(k)) != nullptr); }
static MP_DEFINE_CONST_FUN_OBJ_1(l_item_has_obj, l_item_has);

static mp_obj_t l_item_draw(size_t n_args, const mp_obj_t *args) {
    need();
    Item *it = item_find(mp_obj_get_int_truncated(args[0]));
    if (!it) return mp_const_none;
    int x = I(args[1]) - it->pad, y = I(args[2]) - it->pad;
    int alpha = n_args > 3 ? I(args[3]) : 255, mode = n_args > 4 ? I(args[4]) : 3;
    int bb[4] = {x, y, x + it->w, y + it->h};
    clip_box(bb[0], bb[1], bb[2], bb[3]);
    uint8_t *buf = (uint8_t *)sp->getBuffer();
    for (int j = bb[1]; j < bb[3]; j++) {
        size_t o = (size_t)(j - y) * it->w;
        for (int i = bb[0]; i < bb[2]; i++) {
            int a = it->a[o + i - x];
            if (a) shade_px(buf, i, j, it->v[o + i - x], alpha >= 255 ? a : a * alpha / 255, false);
        }
    }
    mark_ink(bb[0], bb[1], bb[2], bb[3], mode);
    return box_tuple(bb);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_item_draw_obj, 3, 5, l_item_draw);

static mp_obj_t l_item_clear(void) {
    while (!items.empty()) item_drop(items.size() - 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_item_clear_obj, l_item_clear);

// ink_fill(x, y, w, h, color, mode=3): スプライトの回転なしのドットの矩形を塗る（ノートのページの描き直し）
static mp_obj_t l_ink_fill(size_t n_args, const mp_obj_t *args) {
    need();
    int x = I(args[0]), y = I(args[1]), w = I(args[2]), h = I(args[3]);
    uint32_t c = color(args[4]);
    int mode = n_args > 5 ? I(args[5]) : 3;
    int ex = x + w, ey = y + h;
    clip_box(x, y, ex, ey);
    w = ex - x;
    h = ey - y;
    if (w <= 0 || h <= 0) return mp_const_none;
    uint8_t *buf = (uint8_t *)sp->getBuffer();
    for (int j = y; j < y + h; j++) {
        for (int i = x; i < x + w; i++) ink_px(buf, i, j, c);
    }
    if (x < dx0) dx0 = x;
    if (y < dy0) dy0 = y;
    if (x + w > dx1) dx1 = x + w;
    if (y + h > dy1) dy1 = y + h;
    if (!pending_mode || mode < pending_mode) pending_mode = mode;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_ink_fill_obj, 5, 6, l_ink_fill);

// snap_save(slot=0): スプライト全体の控えを取る（図形の下書きを消して元に戻す、下地の画像から描き直す）
// snap_restore(x, y, w, h, mode=4, slot=0): 控えの矩形（スプライトの回転なしのドット）をスプライトに書き戻す。控えが無ければ False
// snap_free(slot=0): 控えを捨てる
// 控えは 2 つ（slot 0・1）まで持てる。手書きノートは 0 を図形の下書きに使う
namespace {
constexpr int NSNAP = 2;
uint8_t *snapbuf[NSNAP] = {nullptr, nullptr};
size_t snaplen[NSNAP] = {0, 0};
int snap_slot(size_t n_args, const mp_obj_t *args, size_t i) {
    int k = n_args > i ? I(args[i]) : 0;
    if (k < 0 || k >= NSNAP) mp_raise_ValueError(MP_ERROR_TEXT("slot"));
    return k;
}
}

static mp_obj_t l_snap_save(size_t n_args, const mp_obj_t *args) {
    need();
    int k = snap_slot(n_args, args, 0);
    size_t n = (size_t)SW * SH * CB;
    if (snaplen[k] != n) {
        free(snapbuf[k]);
        snapbuf[k] = (uint8_t *)malloc(n);
        snaplen[k] = snapbuf[k] ? n : 0;
        if (!snapbuf[k]) mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("snap"));
    }
    memcpy(snapbuf[k], sp->getBuffer(), n);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_snap_save_obj, 0, 1, l_snap_save);

static mp_obj_t l_snap_restore(size_t n_args, const mp_obj_t *args) {
    need();
    int k = snap_slot(n_args, args, 5);
    if (!snapbuf[k] || snaplen[k] != (size_t)SW * SH * CB) return mp_const_false;
    int x = I(args[0]), y = I(args[1]), w = I(args[2]), h = I(args[3]);
    int mode = n_args > 4 ? I(args[4]) : 4;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > SW) w = SW - x;
    if (y + h > SH) h = SH - y;
    if (w <= 0 || h <= 0) return mp_const_true;
    uint8_t *buf = (uint8_t *)sp->getBuffer();
    for (int j = y; j < y + h; j++) {
        size_t o = ((size_t)j * SW + x) * CB;
        memcpy(buf + o, snapbuf[k] + o, (size_t)w * CB);
    }
    if (x < dx0) dx0 = x;
    if (y < dy0) dy0 = y;
    if (x + w > dx1) dx1 = x + w;
    if (y + h > dy1) dy1 = y + h;
    if (!pending_mode || mode < pending_mode) pending_mode = mode;
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_snap_restore_obj, 4, 6, l_snap_restore);

static mp_obj_t l_snap_free(size_t n_args, const mp_obj_t *args) {
    int k = snap_slot(n_args, args, 0);
    free(snapbuf[k]);
    snapbuf[k] = nullptr;
    snaplen[k] = 0;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_snap_free_obj, 0, 1, l_snap_free);

static mp_obj_t l_view_xy(mp_obj_t fx_in, mp_obj_t fy_in) {
    need();
    int fx = I(fx_in), fy = I(fy_in);
    if (rot90) {
        int u = fb_h - 1 - fy;
        fy = fx;
        fx = u;
    }
    if (flip) {
        fx = vw - 1 - fx;
        fy = vh - 1 - fy;
    }
    fx -= out_x;
    if (fx < 0 || fx >= SW || fy < 0 || fy >= SH) return mp_const_none;
    mp_obj_t t[2] = {mp_obj_new_int(fx), mp_obj_new_int(fy)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(l_view_xy_obj, l_view_xy);

static mp_obj_t l_fb_xy(mp_obj_t sx_in, mp_obj_t sy_in) {
    need();
    int u = I(sx_in) + out_x, v = I(sy_in);
    if (flip) {
        u = vw - 1 - u;
        v = vh - 1 - v;
    }
    int fx = u, fy = v;
    if (rot90) {
        fx = v;
        fy = fb_h - 1 - u;
    }
    mp_obj_t t[2] = {mp_obj_new_int(fx), mp_obj_new_int(fy)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(l_fb_xy_obj, l_fb_xy);

static mp_obj_t l_geom(void) {
    need();
    mp_obj_t t[4] = {mp_obj_new_int(SW), mp_obj_new_int(SH), mp_obj_new_int(PW), mp_obj_new_int(PH)};
    return mp_obj_new_tuple(4, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_geom_obj, l_geom);

static mp_obj_t l_save_jpg(size_t n_args, const mp_obj_t *args) {
    need();
    const char *path = mp_obj_str_get_str(args[0]);
    int x = I(args[1]), y = I(args[2]), w = I(args[3]), h = I(args[4]);
    int q = n_args > 5 ? I(args[5]) : 90;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > SW) w = SW - x;
    if (y + h > SH) h = SH - y;
    if (w <= 0 || h <= 0) mp_raise_ValueError(MP_ERROR_TEXT("empty rect"));
    FILE *volatile fp = fopen(path, "wb");
    if (!fp) mp_raise_OSError(errno);
    jpeg_compress_struct cinfo;
    JErr jerr;
    cinfo.err = jpeg_std_error(&jerr.pub);
    jerr.pub.error_exit = jerr_exit;
    jerr.pub.output_message = jerr_out;
    if (setjmp(jerr.jb)) {
        jpeg_destroy_compress(&cinfo);
        fclose(fp);
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("jpeg write failed"));
    }
    jpeg_create_compress(&cinfo);
    jpeg_stdio_dest(&cinfo, fp);
    cinfo.image_width = w;
    cinfo.image_height = h;
    cinfo.input_components = CB;
    cinfo.in_color_space = CB == 3 ? JCS_RGB : JCS_GRAYSCALE;
    jpeg_set_defaults(&cinfo);
    jpeg_set_quality(&cinfo, q, TRUE);
    jpeg_start_compress(&cinfo, TRUE);
    const uint8_t *src = (const uint8_t *)sp->getBuffer();
    while (cinfo.next_scanline < cinfo.image_height) {
        JSAMPROW row = (JSAMPROW)(src + ((size_t)(y + cinfo.next_scanline) * SW + x) * CB);
        jpeg_write_scanlines(&cinfo, &row, 1);
    }
    jpeg_finish_compress(&cinfo);
    jpeg_destroy_compress(&cinfo);
    int rc = fclose(fp);
    if (rc != 0) mp_raise_OSError(errno);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_save_jpg_obj, 5, 6, l_save_jpg);

// snapshot() -> (w, h, bytes): スプライトの中身（回転なし、8 ビット。カラーの画面では RGB の 24 ビット）。試験で画面を画像にするのに使う
static mp_obj_t l_snapshot(void) {
    need();
    mp_obj_t t[3] = {mp_obj_new_int(SW), mp_obj_new_int(SH),
                     mp_obj_new_bytes((const byte *)sp->getBuffer(), (size_t)SW * SH * CB)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_snapshot_obj, l_snapshot);

// is_color() -> bool: カラーで描いているか（init のあと。Colorsoft など）。アプリがカラーの画像を頼むかを決めるのに使う
static mp_obj_t l_is_color(void) { return mp_obj_new_bool(CB == 3); }
static MP_DEFINE_CONST_FUN_OBJ_0(l_is_color_obj, l_is_color);

// clear_dirty(): まだ出していない範囲を空にする（画面の無い試験用）
static mp_obj_t l_clear_dirty(void) {
    clear_dirty();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_clear_dirty_obj, l_clear_dirty);

// load_font(data, scale) -> 番号: VLW の中身を読み込み、set_font に渡す番号を返す。scale は、その VLW が論理座標の
// 1 ドットを何ドットとして作ってあるか。同じ中身（同じオブジェクト・長さ）なら読み直さない。いっぱいなら古いものを捨てる
static mp_obj_t l_load_font(mp_obj_t data, mp_obj_t scale_in) {
    need();
    mp_buffer_info_t b;
    mp_get_buffer_raise(data, &b, MP_BUFFER_READ);
    float scale = (float)mp_obj_get_float(scale_in);
    if (scale <= 0) scale = 1.0f;
    int pick = -1;
    for (int i = 0; i < NLOADED; i++) {
        if (loaded[i].buf && loaded[i].src == b.buf && loaded[i].len == b.len && loaded[i].scale == scale) {
            loaded[i].used = ++use_tick;
            return mp_obj_new_int(3000 + i);
        }
    }
    for (int i = 0; i < NLOADED; i++) {
        if (!loaded[i].buf) { pick = i; break; }
        if (pick < 0 || loaded[i].used < loaded[pick].used) pick = i;
    }
    Loaded &L = loaded[pick];
    if (cur_font == 3000 + pick) {
        cur_font = 24;
        apply_font();
    }
    if (L.buf) {
        L.font.unloadFont();
        free(L.buf);
        L.buf = nullptr;
    }
    uint8_t *m = (uint8_t *)malloc(b.len ? b.len : 1);
    if (!m) mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("load_font"));
    memcpy(m, b.buf, b.len);
    L.data.set(m, (uint32_t)b.len);
    if (!L.font.loadFont(&L.data)) {
        free(m);
        mp_raise_ValueError(MP_ERROR_TEXT("not a VLW font"));
    }
    L.buf = m;
    L.src = b.buf;
    L.len = b.len;
    L.scale = scale;
    L.used = ++use_tick;
    return mp_obj_new_int(3000 + pick);
}
static MP_DEFINE_CONST_FUN_OBJ_2(l_load_font_obj, l_load_font);

// set_clip(x, y, w, h) / set_clip(): 論理座標の矩形の外には描かない（引数なしで解く）
static mp_obj_t l_set_clip(size_t n_args, const mp_obj_t *args) {
    need();
    if (n_args < 4) {
        sp->clearClipRect();
    } else {
        int x = I(args[0]), y = I(args[1]), w = I(args[2]), h = I(args[3]);
        sp->setClipRect(sc(x), sc(y), sc(x + w) - sc(x), sc(y + h) - sc(y));
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_set_clip_obj, 0, 4, l_set_clip);

// fill_arc(x, y, r0, r1, a0, a1, color): 扇形の帯（M5.Lcd.fillArc と同じ。角度は度、右が 0 で時計回り）
static mp_obj_t l_fill_arc(size_t n_args, const mp_obj_t *args) {
    need();
    int x = I(args[0]), y = I(args[1]), r0 = I(args[2]), r1 = I(args[3]);
    float a0 = (float)mp_obj_get_float(args[4]), a1 = (float)mp_obj_get_float(args[5]);
    uint32_t c = color(args[6]);
    int X = (int)lroundf(scc(x)), Y = (int)lroundf(scc(y));
    int R0 = r0 <= 0 ? 0 : (int)lroundf((r0 + 0.5f) * S - 0.5f), R1 = (int)lroundf((r1 + 0.5f) * S - 0.5f);
    sp->fillArc(X, Y, R0, R1, a0, a1, c);
    int r = r0 > r1 ? r0 : r1;
    mark(x - r, y - r, 2 * r + 1, 2 * r + 1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(l_fill_arc_obj, 7, 7, l_fill_arc);

// get_text_size() -> 今の字の倍率（キャンバスが測るときに戻すため）
static mp_obj_t l_get_font(void) {
    mp_obj_t t[2] = {mp_obj_new_int(cur_font), mp_obj_new_float(text_size)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(l_get_font_obj, l_get_font);

static const mp_rom_map_elem_t lcd_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_load_font), MP_ROM_PTR(&l_load_font_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_clip), MP_ROM_PTR(&l_set_clip_obj)},
    {MP_ROM_QSTR(MP_QSTR_fill_arc), MP_ROM_PTR(&l_fill_arc_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_font), MP_ROM_PTR(&l_get_font_obj)},
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR__lcd)},
    {MP_ROM_QSTR(MP_QSTR_init), MP_ROM_PTR(&l_init_obj)},
    {MP_ROM_QSTR(MP_QSTR_flush), MP_ROM_PTR(&l_flush_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_font_dir), MP_ROM_PTR(&l_set_font_dir_obj)},
    {MP_ROM_QSTR(MP_QSTR_JPG_ROT), MP_ROM_INT(1)},
    {MP_ROM_QSTR(MP_QSTR_touch_xy), MP_ROM_PTR(&l_touch_xy_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_epd_mode), MP_ROM_PTR(&l_set_epd_mode_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_flip), MP_ROM_PTR(&l_set_flip_obj)},
    {MP_ROM_QSTR(MP_QSTR_width), MP_ROM_PTR(&l_width_obj)},
    {MP_ROM_QSTR(MP_QSTR_height), MP_ROM_PTR(&l_height_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_rotation), MP_ROM_PTR(&l_get_rotation_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_rotation), MP_ROM_PTR(&l_set_rotation_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_font), MP_ROM_PTR(&l_set_font_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_text_size), MP_ROM_PTR(&l_set_text_size_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_text_color), MP_ROM_PTR(&l_set_text_color_obj)},
    {MP_ROM_QSTR(MP_QSTR_font_height), MP_ROM_PTR(&l_font_height_obj)},
    {MP_ROM_QSTR(MP_QSTR_text_width), MP_ROM_PTR(&l_text_width_obj)},
    {MP_ROM_QSTR(MP_QSTR_has_glyph), MP_ROM_PTR(&l_has_glyph_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_string), MP_ROM_PTR(&l_draw_string_obj)},
    {MP_ROM_QSTR(MP_QSTR_fill_screen), MP_ROM_PTR(&l_fill_screen_obj)},
    {MP_ROM_QSTR(MP_QSTR_rect), MP_ROM_PTR(&l_rect_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_line), MP_ROM_PTR(&l_draw_line_obj)},
    {MP_ROM_QSTR(MP_QSTR_fill_triangle), MP_ROM_PTR(&l_fill_triangle_obj)},
    {MP_ROM_QSTR(MP_QSTR_circle), MP_ROM_PTR(&l_circle_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_image), MP_ROM_PTR(&l_draw_image_obj)},
    {MP_ROM_QSTR(MP_QSTR_draw_qr), MP_ROM_PTR(&l_draw_qr_obj)},
    {MP_ROM_QSTR(MP_QSTR_snapshot), MP_ROM_PTR(&l_snapshot_obj)},
    {MP_ROM_QSTR(MP_QSTR_ink), MP_ROM_PTR(&l_ink_obj)},
    {MP_ROM_QSTR(MP_QSTR_ink_fill), MP_ROM_PTR(&l_ink_fill_obj)},
    {MP_ROM_QSTR(MP_QSTR_ink2), MP_ROM_PTR(&l_ink2_obj)},
    {MP_ROM_QSTR(MP_QSTR_ink_clip), MP_ROM_PTR(&l_ink_clip_obj)},
    {MP_ROM_QSTR(MP_QSTR_text_size), MP_ROM_PTR(&l_text_size_obj)},
    {MP_ROM_QSTR(MP_QSTR_item_text), MP_ROM_PTR(&l_item_text_obj)},
    {MP_ROM_QSTR(MP_QSTR_item_img), MP_ROM_PTR(&l_item_img_obj)},
    {MP_ROM_QSTR(MP_QSTR_item_has), MP_ROM_PTR(&l_item_has_obj)},
    {MP_ROM_QSTR(MP_QSTR_item_draw), MP_ROM_PTR(&l_item_draw_obj)},
    {MP_ROM_QSTR(MP_QSTR_item_clear), MP_ROM_PTR(&l_item_clear_obj)},
    {MP_ROM_QSTR(MP_QSTR_snap_save), MP_ROM_PTR(&l_snap_save_obj)},
    {MP_ROM_QSTR(MP_QSTR_snap_restore), MP_ROM_PTR(&l_snap_restore_obj)},
    {MP_ROM_QSTR(MP_QSTR_snap_free), MP_ROM_PTR(&l_snap_free_obj)},
    {MP_ROM_QSTR(MP_QSTR_view_xy), MP_ROM_PTR(&l_view_xy_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_xy), MP_ROM_PTR(&l_fb_xy_obj)},
    {MP_ROM_QSTR(MP_QSTR_geom), MP_ROM_PTR(&l_geom_obj)},
    {MP_ROM_QSTR(MP_QSTR_save_jpg), MP_ROM_PTR(&l_save_jpg_obj)},
    {MP_ROM_QSTR(MP_QSTR_is_color), MP_ROM_PTR(&l_is_color_obj)},
    {MP_ROM_QSTR(MP_QSTR_jpg_load), MP_ROM_PTR(&l_jpg_load_obj)},
    {MP_ROM_QSTR(MP_QSTR_jpg_has), MP_ROM_PTR(&l_jpg_has_obj)},
    {MP_ROM_QSTR(MP_QSTR_jpg_draw), MP_ROM_PTR(&l_jpg_draw_obj)},
    {MP_ROM_QSTR(MP_QSTR_jpg_clear), MP_ROM_PTR(&l_jpg_clear_obj)},
    {MP_ROM_QSTR(MP_QSTR_dither), MP_ROM_PTR(&l_dither_obj)},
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
