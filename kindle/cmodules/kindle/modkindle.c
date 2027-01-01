// Kindle 用の MicroPython C 拡張: 画面（FBInk）と入力（evdev）の最小限。
//
// import kindle
//   kindle.fb_open() -> (幅, 高さ)            画面を開く（以降の fb_* はこれを使う）。縦に持って使うとき（下）は縦にした幅・高さ
//   kindle.fb_native() -> (幅, 高さ)          画面（fb）そのもののドット数（回さない）
//
// 横長の fb を縦に持って使うとき（Kindle Scribe。_lcd.init の rot90 で決まる）は、fb_open・fb_blit・fb_refresh の
// 座標も縦長の画面のつもりで受け、fb へは 90 度回して出す（_lcd と同じ向き: 縦の (u, v) → fb の (v, fb_h - 1 - u)）
//   kindle.fb_close()
//   kindle.fb_clear(flash=False)               全体を白にして反映する
//   kindle.fb_print(text, row, scale=0, centered=True)   内蔵の 8x8 字体で 1 行（ASCII のみ。動作確認用）
//   kindle.fb_blit(buf, w, h, x, y)            8 ビットのグレースケール（0 = 黒、255 = 白）を書く（反映はしない）
//   kindle.fb_refresh(x, y, w, h, mode="auto", flash=False)   矩形を反映する
//   kindle.fb_wait()                           直前の反映（_lcd.flush のものも）が終わるまで待つ
//   kindle.ev_open(path, grab=True) -> fd      入力デバイスを開く（grab なら Kindle 本体に渡さない）
//   kindle.ev_read(fd, timeout_ms) -> (type, code, value) か None
//   kindle.ev_absinfo(fd, code) -> (最小, 最大)   タッチの座標の範囲など
//   kindle.ev_absvalue(fd, code) -> 今の値         傾きセンサー（Scribe）の向きなど
//   kindle.ev_key(fd, code) -> 今押されているか      取りこぼしたとき（SYN_DROPPED）に聞き直す
//   kindle.ev_close(fd)
//
// mode は "auto" "gc16" "gl16" "du" "a2" "reagl" "init"（FBInk の WFM_*）。

#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <poll.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "py/obj.h"
#include "py/runtime.h"

#include "fbink.h"

static int fbfd = -1;
static FBInkConfig cfg;

// lcd.cpp（_lcd）から使う
int kindle_fbfd(void) { return fbfd; }
const FBInkConfig *kindle_fbcfg(void) { return &cfg; }
static int rot90 = 0;
void kindle_set_rot90(int on) { rot90 = on; }

static void native_size(int *w, int *h) {
    FBInkState st;
    fbink_get_state(&cfg, &st);
    *w = (int)st.screen_width;
    *h = (int)st.screen_height;
}

// 縦長のつもりの矩形 (x, y, w, h) を、fb の矩形にする
static void rot_rect(int *x, int *y, int *w, int *h) {
    if (!rot90) return;
    int fw, fh;
    native_size(&fw, &fh);
    int nx = *y, ny = fh - *x - *w, nw = *h, nh = *w;
    *x = nx;
    *y = ny;
    *w = nw;
    *h = nh;
}

static void check_open(void) {
    if (fbfd < 0) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("fb_open() first"));
    }
}

static void check_rc(int rc, const char *what) {
    if (rc < 0) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s failed (%d)"), what, rc);
    }
}

static uint8_t wfm_from_str(const char *s) {
    if (!strcmp(s, "gc16")) return WFM_GC16;
    if (!strcmp(s, "gl16")) return WFM_GL16;
    if (!strcmp(s, "du")) return WFM_DU;
    if (!strcmp(s, "a2")) return WFM_A2;
    if (!strcmp(s, "reagl")) return WFM_REAGL;
    if (!strcmp(s, "init")) return WFM_INIT;
    return WFM_AUTO;
}

static mp_obj_t k_fb_open(void) {
    if (fbfd < 0) {
        fbfd = fbink_open();
        if (fbfd < 0) {
            mp_raise_OSError(errno ? errno : EIO);
        }
        memset(&cfg, 0, sizeof(cfg));
        int rc = fbink_init(fbfd, &cfg);
        if (rc < 0) {
            fbink_close(fbfd);
            fbfd = -1;
            check_rc(rc, "fbink_init");
        }
    }
    int w, h;
    native_size(&w, &h);
    mp_obj_t t[2] = {mp_obj_new_int(rot90 ? h : w), mp_obj_new_int(rot90 ? w : h)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(k_fb_open_obj, k_fb_open);

static mp_obj_t k_fb_native(void) {
    check_open();
    int w, h;
    native_size(&w, &h);
    mp_obj_t t[2] = {mp_obj_new_int(w), mp_obj_new_int(h)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(k_fb_native_obj, k_fb_native);

static mp_obj_t k_fb_close(void) {
    if (fbfd >= 0) {
        fbink_close(fbfd);
        fbfd = -1;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(k_fb_close_obj, k_fb_close);

// 画面の細かさ（dpi）。FBInk が機種から決めた値（Oasis・Colorsoft は 300）。分からなければ 0
static mp_obj_t k_fb_dpi(void) {
    check_open();
    FBInkState st;
    fbink_get_state(&cfg, &st);
    return mp_obj_new_int(st.screen_dpi);
}
static MP_DEFINE_CONST_FUN_OBJ_0(k_fb_dpi_obj, k_fb_dpi);

static mp_obj_t k_fb_clear(size_t n_args, const mp_obj_t *args) {
    check_open();
    FBInkConfig c = cfg;
    c.is_flashing = n_args > 0 && mp_obj_is_true(args[0]);
    c.wfm_mode = WFM_GC16;
    check_rc(fbink_cls(fbfd, &c, NULL, false), "fbink_cls");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(k_fb_clear_obj, 0, 1, k_fb_clear);

static mp_obj_t k_fb_print(size_t n_args, const mp_obj_t *args) {
    check_open();
    FBInkConfig c = cfg;
    c.row = (short)mp_obj_get_int(args[1]);
    c.fontmult = n_args > 2 ? (uint8_t)mp_obj_get_int(args[2]) : 0;
    c.is_centered = n_args > 3 ? mp_obj_is_true(args[3]) : true;
    c.is_padded = c.is_centered;
    check_rc(fbink_print(fbfd, mp_obj_str_get_str(args[0]), &c), "fbink_print");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(k_fb_print_obj, 2, 4, k_fb_print);

static mp_obj_t k_fb_blit(size_t n_args, const mp_obj_t *args) {
    check_open();
    mp_buffer_info_t b;
    mp_get_buffer_raise(args[0], &b, MP_BUFFER_READ);
    int w = mp_obj_get_int(args[1]);
    int h = mp_obj_get_int(args[2]);
    if (w <= 0 || h <= 0 || (size_t)w * (size_t)h > b.len) {
        mp_raise_ValueError(MP_ERROR_TEXT("buffer too small"));
    }
    FBInkConfig c = cfg;
    c.no_refresh = true;
    c.ignore_alpha = true;
    int x = mp_obj_get_int(args[3]), y = mp_obj_get_int(args[4]);
    const uint8_t *src = (const uint8_t *)b.buf;
    uint8_t *tmp = NULL;
    if (rot90) {
        // 縦長のつもりの (x + i, y + j) → fb の (y + j, fb_h - 1 - x - i)
        tmp = m_new(uint8_t, (size_t)w * h);
        for (int i = 0; i < w; i++) {
            uint8_t *drow = tmp + (size_t)(w - 1 - i) * h;
            for (int j = 0; j < h; j++) drow[j] = src[(size_t)j * w + i];
        }
        src = tmp;
        int rw = w, rh = h;
        rot_rect(&x, &y, &rw, &rh);
        w = rw;
        h = rh;
    }
    int rc = fbink_print_raw_data(fbfd, src, w, h, (size_t)w * h, (short)x, (short)y, &c);
    if (tmp) m_del(uint8_t, tmp, (size_t)w * h);
    check_rc(rc, "fbink_print_raw_data");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(k_fb_blit_obj, 5, 5, k_fb_blit);

static mp_obj_t k_fb_refresh(size_t n_args, const mp_obj_t *args) {
    check_open();
    FBInkConfig c = cfg;
    c.wfm_mode = n_args > 4 ? wfm_from_str(mp_obj_str_get_str(args[4])) : WFM_AUTO;
    c.is_flashing = n_args > 5 && mp_obj_is_true(args[5]);
    int x = mp_obj_get_int(args[0]), y = mp_obj_get_int(args[1]);
    int w = mp_obj_get_int(args[2]), h = mp_obj_get_int(args[3]);
    rot_rect(&x, &y, &w, &h);
    check_rc(fbink_refresh(fbfd, (uint32_t)y, (uint32_t)x, (uint32_t)w, (uint32_t)h, &c), "fbink_refresh");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(k_fb_refresh_obj, 4, 6, k_fb_refresh);

static mp_obj_t k_fb_wait(void) {
    check_open();
    // _lcd.flush の書き換えも同じ FBInk で出しているので、FBInk が最後に出したもの（LAST_MARKER）を待つ
    fbink_wait_for_complete(fbfd, LAST_MARKER);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(k_fb_wait_obj, k_fb_wait);

static mp_obj_t k_ev_open(size_t n_args, const mp_obj_t *args) {
    int fd = open(mp_obj_str_get_str(args[0]), O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        mp_raise_OSError(errno);
    }
    if (n_args < 2 || mp_obj_is_true(args[1])) {
        if (ioctl(fd, EVIOCGRAB, 1) < 0) {
            int e = errno;
            close(fd);
            mp_raise_OSError(e);
        }
    }
    return mp_obj_new_int(fd);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(k_ev_open_obj, 1, 2, k_ev_open);

static mp_obj_t k_ev_read(mp_obj_t fd_in, mp_obj_t timeout_in) {
    int fd = mp_obj_get_int(fd_in);
    struct input_event ev;
    ssize_t n = read(fd, &ev, sizeof(ev));
    if (n != sizeof(ev)) {
        struct pollfd p = {.fd = fd, .events = POLLIN};
        MP_THREAD_GIL_EXIT();
        int r = poll(&p, 1, mp_obj_get_int(timeout_in));
        MP_THREAD_GIL_ENTER();
        if (r <= 0) {
            return mp_const_none;
        }
        n = read(fd, &ev, sizeof(ev));
        if (n != sizeof(ev)) {
            return mp_const_none;
        }
    }
    mp_obj_t t[3] = {mp_obj_new_int(ev.type), mp_obj_new_int(ev.code), mp_obj_new_int(ev.value)};
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(k_ev_read_obj, k_ev_read);

// ev_absinfo(fd, code) -> (最小, 最大)
static mp_obj_t k_ev_absinfo(mp_obj_t fd_in, mp_obj_t code_in) {
    struct input_absinfo a;
    if (ioctl(mp_obj_get_int(fd_in), EVIOCGABS(mp_obj_get_int(code_in)), &a) < 0) {
        mp_raise_OSError(errno);
    }
    mp_obj_t t[2] = {mp_obj_new_int(a.minimum), mp_obj_new_int(a.maximum)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_2(k_ev_absinfo_obj, k_ev_absinfo);

// ev_absvalue(fd, code) -> 今の値（傾きセンサーの向きなど、変わったときしか来ない値を最初に読む）
static mp_obj_t k_ev_absvalue(mp_obj_t fd_in, mp_obj_t code_in) {
    struct input_absinfo a;
    if (ioctl(mp_obj_get_int(fd_in), EVIOCGABS(mp_obj_get_int(code_in)), &a) < 0) {
        mp_raise_OSError(errno);
    }
    return mp_obj_new_int(a.value);
}
static MP_DEFINE_CONST_FUN_OBJ_2(k_ev_absvalue_obj, k_ev_absvalue);

// ev_key(fd, code) -> 今押されているか
static mp_obj_t k_ev_key(mp_obj_t fd_in, mp_obj_t code_in) {
    unsigned char bits[KEY_MAX / 8 + 1];
    int code = mp_obj_get_int(code_in);
    memset(bits, 0, sizeof(bits));
    if (code < 0 || code > KEY_MAX) {
        mp_raise_ValueError(NULL);
    }
    if (ioctl(mp_obj_get_int(fd_in), EVIOCGKEY(sizeof(bits)), bits) < 0) {
        mp_raise_OSError(errno);
    }
    return mp_obj_new_bool(bits[code / 8] >> (code % 8) & 1);
}
static MP_DEFINE_CONST_FUN_OBJ_2(k_ev_key_obj, k_ev_key);

static mp_obj_t k_ev_close(mp_obj_t fd_in) {
    int fd = mp_obj_get_int(fd_in);
    ioctl(fd, EVIOCGRAB, 0);
    close(fd);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(k_ev_close_obj, k_ev_close);

static const mp_rom_map_elem_t kindle_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_kindle)},
    {MP_ROM_QSTR(MP_QSTR_fb_open), MP_ROM_PTR(&k_fb_open_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_native), MP_ROM_PTR(&k_fb_native_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_close), MP_ROM_PTR(&k_fb_close_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_dpi), MP_ROM_PTR(&k_fb_dpi_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_clear), MP_ROM_PTR(&k_fb_clear_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_print), MP_ROM_PTR(&k_fb_print_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_blit), MP_ROM_PTR(&k_fb_blit_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_refresh), MP_ROM_PTR(&k_fb_refresh_obj)},
    {MP_ROM_QSTR(MP_QSTR_fb_wait), MP_ROM_PTR(&k_fb_wait_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_open), MP_ROM_PTR(&k_ev_open_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_read), MP_ROM_PTR(&k_ev_read_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_absinfo), MP_ROM_PTR(&k_ev_absinfo_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_absvalue), MP_ROM_PTR(&k_ev_absvalue_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_key), MP_ROM_PTR(&k_ev_key_obj)},
    {MP_ROM_QSTR(MP_QSTR_ev_close), MP_ROM_PTR(&k_ev_close_obj)},
};
static MP_DEFINE_CONST_DICT(kindle_globals, kindle_globals_table);

const mp_obj_module_t kindle_user_cmodule = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&kindle_globals,
};

MP_REGISTER_MODULE(MP_QSTR_kindle, kindle_user_cmodule);
