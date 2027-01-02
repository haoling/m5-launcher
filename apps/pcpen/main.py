# PC リモコン（Kindle。同じ Wi-Fi の Windows・Mac の画面を見て、クリックしたり、画面の上に直接書き込んだりする）
#
#   ┌──────────────────────────────────────────┐
#   │[終了][書く][拡大][≡]                       │ ← 上の帯（指でもペンでも押せる）
#   │ PC: DESKTOP-ABC（1920×1080）              │ ← つながっている PC。押すと PC を選び直す
#   │ ┌──────────────────────────────────────┐ │
#   │ │ PC の画面                              │ │
#   │ └──────────────────────────────────────┘ │
#   └──────────────────────────────────────────┘
#
# - PC 側は常駐アプリ M5PcPen（windows/pcpen・mac/pcpen、Pages の pcpen.html から取れる）。つなぐ所は runtime/pclink.py
# - 操作（初め）: 指で触ると左クリック、長く押すと右クリック、なぞるとホイール。ペンはマウスと同じ（浮かせると矢印が動き、
#   着けたまま動かすとドラッグ、横のボタンを押しながらなら右クリック）
# - [書く] を押すと、PC の画面の上の透明な層に書く（色・太さ・矢印・四角・消しゴム・戻す）。線は Kindle が持ち、PC にはそのつど送る
# - [拡大]: PC の画面と Kindle の縦横比が合わないとき、短い方を枠いっぱいに合わせて大きく出す。はみ出した方は指でなぞって動かす
#   （ペンの無い Kindle で書いている間は、指は書くのに使うので、[操作] にしてから動かす）
# - 画面は 1 秒ごとに「G <幅> <高さ>」で聞き、PC は前に送ったときから変わっていれば絵を返す。書いている間と離してから 1.5 秒は映し直さない
# - ≡ の「画質」を「速さ優先」にすると、縦横を半分・JPEG の画質を下げた白黒の絵を 0.1 秒ごとに聞き、白黒だけの速い書き換えで出す。
#   残像がたまるので、動きが止まったら、同じ絵のままきれいな書き換えを 1 回する
# - Scribe は横に持つと、枠も横長になる（傾きセンサーで自動。≡ の「向き」で手で回すこともできる）
# - 切り抜きへの書き込みは、手書きノート（apps/inknote）で
# - ペンの向き合わせは手書きノートのもの（/sd/config/inknote.json）を使う
#
# 行の決まりは windows/pcpen/README.md
import json
import os
import time
from array import array

import M5
import _lcd
import kindle
import pclink
from pensync import PenSync

BLACK = 0x000000
WHITE = 0xFFFFFF
CONF = "/sd/config/pcpen.json"
INKNOTE_CONF = "/sd/config/inknote.json"
SIM = os.getenv("M5K_SIM") == "1"
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_PRESSURE = 0, 1, 24
BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2 = 320, 321, 330, 331, 332

COLORS = ("黒", "赤", "青", "蛍光")  # PC 側（Canvas.cs）の色の並びと同じ。3 は黄色の半透明のマーカー
COLOR_RGB = (0x202020, 0xE53935, 0x1E63D6, 0xFFD600)  # カラーの画面でカラーで映しているときの、Kindle 側の線の色
WIDTHS = (("細", 1.2), ("中", 2.2), ("太", 4.0))  # Scribe に出す線の半径（0.1 mm 単位）
MARKER_R = 9.0
TOOLS = ("ペン", "矢印", "四角")
ERASER_R = 14  # 消しゴムの半径（論理座標）
BAR, STATUS, MARGIN = 64, 34, 10
FRAME_KEY = 7301  # 映した PC の画面の絵（_lcd.jpg_load の呼び名）
QUIET_MS = 1500  # ペンを離してから、これだけたつまでは PC の画面を映し直さない
POLL_MS = 1000  # PC の画面が変わったかを聞く間隔
CLICK_MS = 300  # クリックしてから、画面を聞くまで
# 速さ優先のとき
FAST_SCALE = 0.5  # 頼む絵の縦横
FAST_Q = 40  # JPEG の画質
FAST_POLL = 100  # 返事が来てから、次を聞くまで
FAST_WAIT = 700  # 「変わっていない」と答えない前の版の M5PcPen は、これだけ返事が無ければ次を聞く
FAST_CLEAN = 2500  # これだけ変わらなければ、残像を消す
LONG_MS = 600  # これより長く押したら右クリック
WHEEL_STEP = 28  # なぞった長さ（論理座標）がこれだけで、ホイール 1 目盛り


# ---------------------------------------------------------------- 設定


def load_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_conf(c):
    try:
        with open(CONF + ".new", "w") as f:
            f.write(json.dumps(c))
        os.rename(os.sd_map(CONF + ".new"), os.sd_map(CONF))
    except OSError as e:
        print("pcpen: conf", e)


# ---------------------------------------------------------------- ペン（手書きノートと同じ読み方）


def _bits_has(words, bit):
    try:
        vals = [int(w, 16) for w in words.split()]
    except ValueError:
        return False
    vals.reverse()
    width = 64 if any(len(w) > 8 for w in words.split()) else 32
    i = bit // width
    return i < len(vals) and (vals[i] >> (bit % width)) & 1 == 1


def find_pen():
    """ペン（Wacom）の /dev/input/eventN。無ければ None。"""
    if os.getenv("INKNOTE_PEN"):
        return os.getenv("INKNOTE_PEN")
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return None
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if ev and "virtual" not in info.get("SSysfs", "") and _bits_has(info.get("BKEY", ""), BTN_TOOL_PEN) \
                and _bits_has(info.get("BABS", ""), ABS_X):
            return "/dev/input/" + ev[0]
    return None


class Pen(PenSync):
    def __init__(self, path, aff):
        self.fd = kindle.ev_open(path, True)  # 専有する（Kindle 本体に渡さない）
        self.xr = kindle.ev_absinfo(self.fd, ABS_X)
        self.yr = kindle.ev_absinfo(self.fd, ABS_Y)
        try:
            self.pr = kindle.ev_absinfo(self.fd, ABS_PRESSURE)
        except OSError:
            self.pr = (0, 0)
        kindle.fb_open()
        self.fbw, self.fbh = kindle.fb_native()
        self.aff = aff if aff and len(aff) == 6 else None
        self.rx = self.ry = self.p = 0
        self.touch = self.rubber = self.side = self.near = False

    def close(self):
        kindle.ev_close(self.fd)

    def fb(self):
        nx = (self.rx - self.xr[0]) / max(1, self.xr[1] - self.xr[0])
        ny = (self.ry - self.yr[0]) / max(1, self.yr[1] - self.yr[0])
        a = self.aff or (self.fbw, 0, 0, 0, self.fbh, 0)
        return int(a[0] * nx + a[1] * ny + a[2]), int(a[3] * nx + a[4] * ny + a[5])

    def pressure(self):
        lo, hi = self.pr
        if hi <= lo:
            return 1.0
        return min(1.0, max(0.0, (self.p - lo) / (hi - lo)))

    def read(self, timeout):
        """入力を 1 件読み、EV_SYN（1 回分そろった）なら True。無ければ None。"""
        ev = self.ev(timeout)
        if ev is None:
            return None
        if ev is True:
            return True
        t, c, v = ev
        if t == EV_ABS:
            if c == ABS_X:
                self.rx = v
            elif c == ABS_Y:
                self.ry = v
            elif c == ABS_PRESSURE:
                self.p = v
        elif t == EV_KEY:
            if c == BTN_TOUCH:
                self.touch = v != 0
            elif c == BTN_TOOL_RUBBER:
                self.rubber = v != 0
                self.near = v != 0 or self.near
            elif c == BTN_TOOL_PEN:
                self.near = v != 0
            elif c in (BTN_STYLUS, BTN_STYLUS2):
                self.side = v != 0
        return t == EV_SYN


# ---------------------------------------------------------------- 本体


class Stroke:
    __slots__ = ("id", "color", "width", "pts", "hidden", "eraser")

    def __init__(self, sid, color, width, eraser=False):
        self.id = sid
        self.color = color
        self.width = width
        self.pts = array("h")  # u, v, 筆圧（どれも 0〜10000）
        self.hidden = False
        self.eraser = eraser


class App:
    def __init__(self):
        M5.Lcd.setRotation(0)
        sw_, sh_, dpi = M5.screen_size()
        self.W0, self.H0 = max(540, (960 * sw_ // sh_) // 4 * 4), 960
        M5.set_logical(self.W0, self.H0)
        self.SW, self.SH, _pw, _ph = _lcd.geom()
        self.dpmm = dpi / 25.4 * (self.SW / sw_)  # スプライトの 1 mm のドット数
        self.conf = load_json(CONF)
        self.color = int(self.conf.get("color", 1)) % len(COLORS)
        self.width_i = int(self.conf.get("width", 1)) % len(WIDTHS)
        self.writing = bool(self.conf.get("writing"))  # 書く（False なら操作）
        self.zoom = bool(self.conf.get("zoom"))
        self.view = None  # 拡大しているときに見えている左上（0〜1）。None なら真ん中
        self.eraser = False
        self.shown = True
        # PC の画面を枠に映すか: 0 映さない・1 白黒・2 カラー（カラーの画面の Kindle だけ）
        self.color_screen = bool(getattr(_lcd, "is_color", lambda: False)())
        self.mirror = int(self.conf.get("mirror", 1)) % (3 if self.color_screen else 2)
        self.fast = bool(self.conf.get("fast"))  # 速さ優先（画質を落とした白黒で、速く映し直す）
        self.asked = False  # 速さ優先で、絵を頼んで返事を待っている
        self.ghost = None  # 速い書き換えを最後にした時刻（きれいに書き直したら None）
        self.frame = None  # 映している絵の (幅, 高さ)
        self.pending = None  # 書いている間に届いた絵（離してから出す）
        self.force = True  # 次は変わっていなくても送ってもらう
        self.req_t = self.last_ink = time.ticks_ms()
        self.tool = 0  # TOOLS の何番目か
        self.toast_t = None  # 知らせを出した時刻（出していなければ None）
        self.strokes = []
        self.by_id = {}
        self.next_id = 1
        self.undo = []
        self.cur = None  # 書いている線（Stroke）、ペンを枠の外で下ろしたら False（離すまで無視）
        self.hits = []
        self.hover = None  # PC に出しているペンの位置の印 (u, v, mode)
        self.hover_t = 0
        self.click = (0, -99, -99)  # 最後に左を押した (時刻, x, y)
        self.moved = False  # 押してから動かした
        self.picking = False  # PC の一覧を出している
        self.pick_btns = []
        self.buttons = []
        path = find_pen()
        self.pen = None
        if path and not SIM:
            try:
                self.pen = Pen(path, (load_json(INKNOTE_CONF).get("pen") or {}).get("aff"))
            except OSError as e:
                print("pcpen: pen open failed", e)
        self.finder = pclink.Finder()
        conf = pclink.load_conf()
        old = self.conf.pop("pc", None)  # 前の版の設定
        if old and old[0] != "@" and not conf.get("pc"):
            conf["pc"] = old
        self.link = pclink.Link("screen", pclink.my_name(self.pen is not None), self.finder, conf)
        self.tilt = self._tilt()
        self.rot = self.tilt if self.tilt else int(self.conf.get("rot", 0))
        self.layout()

    # --- 向きと枠

    @staticmethod
    def _tilt():
        f = getattr(M5, "tilt", None)
        return f() if f else 0

    def layout(self):
        """向きと PC の画面の形から、枠を決めて全部描き直す。"""
        M5.Lcd.setRotation(self.rot)
        self.W, self.H = M5.Lcd.width(), M5.Lcd.height()
        # スプライト（回転なしのドット）→ 論理座標（今の向き）の 1 次変換を、3 つの角から求める
        pts = []
        for sx, sy in ((0, 0), (self.SW - 1, 0), (0, self.SH - 1)):
            p = _lcd.touch_xy(*_lcd.fb_xy(sx, sy))
            pts.append(p)
        if None in pts:
            # 試験（M5K_SIM）では fb が無いので、回転 0 として扱う
            k = self.W0 / self.SW
            pts = [(0, 0), ((self.SW - 1) * k, 0), (0, (self.SH - 1) * k)]
        (x0, y0), (x1, y1), (x2, y2) = pts
        self.ax, self.ay = (x1 - x0) / (self.SW - 1), (y1 - y0) / (self.SW - 1)
        self.bx, self.by = (x2 - x0) / (self.SH - 1), (y2 - y0) / (self.SH - 1)
        self.ox, self.oy = x0, y0
        det = self.ax * self.by - self.bx * self.ay
        self.det = det if det else 1
        pw, ph = self.scr = self.link.screen
        top = BAR + STATUS
        aw, ah = self.W - 2 * MARGIN, self.H - top - MARGIN
        # pad = 枠（見える所）、vw・vh = PC の画面全体を、いまの大きさで出したときの幅・高さ（枠と同じか、はみ出す）
        wide = aw * ph > ah * pw  # 枠の方が横長
        if wide != self.zoom:
            self.vw, self.vh = ah * pw / ph, ah
        else:
            self.vw, self.vh = aw, aw * ph / pw
        w, h = max(1, min(aw, int(self.vw))), max(1, min(ah, int(self.vh)))
        self.pad = ((self.W - w) // 2, top + (ah - h) // 2, w, h)
        vx, vy = self.view or (0.5 - w / self.vw / 2, 0.5 - h / self.vh / 2)
        self.look_at(vx, vy)
        self.force = True  # 枠の大きさが変わったかもしれないので、絵を送り直してもらう
        self.draw_all(True)

    def s2l(self, sx, sy):
        return self.ox + self.ax * sx + self.bx * sy, self.oy + self.ay * sx + self.by * sy

    def l2s(self, lx, ly):
        dx, dy = lx - self.ox, ly - self.oy
        return int((dx * self.by - self.bx * dy) / self.det), int((self.ax * dy - self.ay * dx) / self.det)

    def look_at(self, vx, vy):
        """枠の左上に出す所（PC の画面の 0〜1）。はみ出さないようにする"""
        _px, _py, pw, ph = self.pad
        self.view = (max(0.0, min(1 - pw / self.vw, vx)), max(0.0, min(1 - ph / self.vh, vy)))

    def uv(self, lx, ly):
        px, py, _w, _h = self.pad
        return (lx - px) / self.vw + self.view[0], (ly - py) / self.vh + self.view[1]

    def uv2s(self, u, v):
        px, py, _w, _h = self.pad
        return self.l2s(px + (u / 10000 - self.view[0]) * self.vw, py + (v / 10000 - self.view[1]) * self.vh)

    def inside(self, lx, ly, slack=0):
        px, py, pw, ph = self.pad
        return px - slack <= lx < px + pw + slack and py - slack <= ly < py + ph + slack

    # --- 描く

    def r4(self, s, p):
        if s.color == 3:
            r = MARKER_R / 10 * self.dpmm
        else:
            r = WIDTHS[s.width][1] / 10 * self.dpmm * (0.45 + 0.75 * p / 10000)
        return max(2, int(r * 4))

    def ink_of(self, s, start=0):
        pts = s.pts
        a = array("h")
        for i in range(max(0, start), len(pts), 3):
            x, y = self.uv2s(pts[i], pts[i + 1])
            a.extend((x, y, self.r4(s, pts[i + 2])))
        return a

    def ink(self, a, mode, color=0):
        """線を描く。PC の画面を映しているときは、暗い所でも見えるよう白い縁を付ける。
        カラーで映しているときは線も色で（ほかは黒）"""
        self.clip(True)
        if self.mirror and self.frame and not self.picking:
            h = array("h", a)
            grow = max(4, int(self.dpmm * 0.4 * 4))
            for j in range(2, len(h), 3):
                h[j] += grow
            _lcd.ink(h, WHITE, mode)
        _lcd.ink(a, COLOR_RGB[color] if self.mirror == 2 and not self.fast else BLACK, mode)
        self.clip(False)

    def clip(self, on):
        """線を枠の中だけに描く（拡大していると、線が枠の外まで続く）。"""
        if not on:
            _lcd.ink_clip()
            return
        px, py, pw, ph = self.pad
        x0, y0 = self.l2s(px, py)
        x1, y1 = self.l2s(px + pw, py + ph)
        _lcd.ink_clip(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))

    def draw_all(self, flash=False):
        self.toast_t = None
        lcd = M5.Lcd
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            self.draw_bar()
            self.draw_status()
            px, py, pw, ph = self.pad
            lcd.drawRect(px - 2, py - 2, pw + 4, ph + 4, BLACK)
            lcd.drawRect(px - 1, py - 1, pw + 2, ph + 2, BLACK)
            if self.picking:
                self.draw_pick()
        finally:
            lcd._depth -= 1
            lcd._show(flash)
        if not self.picking:
            self.repaint_pad()

    def repaint_pad(self, mode=2):
        """枠の中を描き直す（消した・戻した・PC の画面が届いたとき）。mode が 4 なら、白黒だけの速い書き換え"""
        px, py, pw, ph = self.pad
        x0, y0 = self.l2s(px, py)
        x1, y1 = self.l2s(px + pw, py + ph)
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        _lcd.ink_fill(x0, y0, x1 - x0, y1 - y0, WHITE, mode)
        if self.mirror and self.frame and not self.picking:
            # 白黒で映すときは、白と黒だけにする（灰色が残ると、ペンの線を速い書き換えで出せない）。
            # カラーのときはそのまま（色が出るぶん、線の書き換えが遅くなる見込み）
            k = self.SW / self.W0  # 論理座標 1 = 回した向きのスプライトの何ドットか
            fw, fh = self.frame
            _lcd.set_epd_mode(mode if mode == 4 else 1)
            try:
                _lcd.jpg_draw(FRAME_KEY, self.view[0] * fw, self.view[1] * fh, pw / self.vw * fw, ph / self.vh * fh,
                              int(px * k), int(py * k), int(pw * k), int(ph * k))
                if self.mirror == 1 or self.fast:
                    try:
                        _lcd.dither(x0, y0, x1 - x0, y1 - y0)
                    except TypeError:  # 前の実行環境は、画面全体だけ
                        _lcd.dither()
            except (OSError, ValueError) as e:
                print("pcpen: frame draw", e)
            finally:
                _lcd.set_epd_mode(1)
            self.ghost = time.ticks_ms() if mode == 4 else None
        for s in self.strokes:
            if not s.hidden:
                self.ink(self.ink_of(s), mode, s.color)
        self.flush()

    def flush(self):
        if SIM:
            _lcd.clear_dirty()
        else:
            _lcd.flush()

    def draw_bar(self):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, self.W, BAR, WHITE)
        lcd.fillRect(0, BAR - 2, self.W, 2, BLACK)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextSize(1)
        items = [("終了", "quit", False), ("操作" if self.writing else "書く", "mode", False)]
        if self.writing:
            items += [(COLORS[self.color], "color", False), (WIDTHS[self.width_i][0], "width", False),
                      (TOOLS[self.tool], "tool", self.tool > 0), ("消", "eraser", self.eraser), ("戻す", "undo", False),
                      ("全消", "clear", False)]
        items += [("全体" if self.zoom else "拡大", "zoom", False), ("≡", "menu", False)]
        gap = 6
        # 幅は字の長さに合わせ、余りを同じだけ足す（縦に持つと狭いので）
        tws = [max(32, lcd.textWidth(t) + 4) for t, _k, _on in items]
        extra = max(0, min(28, (self.W - gap * (len(items) + 1) - sum(tws)) // len(items)))
        by, bh = 8, BAR - 18
        self.buttons = []
        x = gap
        for (label, key, on), tw in zip(items, tws):
            bw = tw + extra
            fg, bg = (WHITE, BLACK) if on else (BLACK, WHITE)
            lcd.fillRect(x, by, bw, bh, BLACK)
            if not on:
                lcd.fillRect(x + 2, by + 2, bw - 4, bh - 4, WHITE)
            lcd.setTextColor(fg)  # 字の背景は塗らない（Noto は字の箱が高く、枠の線を消してしまう）
            lcd.drawCenterString(label, x + bw // 2, by + (bh - 24) // 2)
            self.buttons.append((x, by, bw, bh, key))
            x += bw + gap
        lcd.setTextColor(BLACK, WHITE)

    def status_text(self):
        L = self.link
        if L.on():
            return "PC: %s（%d×%d）　押すと PC を選び直す" % (L.peer, L.screen[0], L.screen[1])
        if L.state == "ask":
            return "PC: %s の画面で、接続を許可してください" % L.peer
        if L.state == "no":
            return "PC: %s で許可されませんでした。押すと選び直す" % L.peer
        if L.state == "old":
            return "PC: %s の M5PcPen が古い版です。新しいものに入れ替えてください" % L.peer
        if L.state == "taken":
            return "ほかの Kindle に替わりました。押すとつなぎ直す"
        want = L.peer or L.conf.get("pc")
        if want:
            return "PC: %s を探しています…　押すと PC を選び直す" % want
        return "PC を探しています…"

    def draw_status(self):
        lcd = M5.Lcd
        lcd.fillRect(0, BAR, self.W, STATUS - 4, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK)
        lcd.drawString(self.status_text(), MARGIN, BAR + (STATUS - 24) // 2 + 2)
        self.status_shown = self.status_text()

    def status_now(self):
        if self.status_shown == self.status_text():
            return
        M5.Lcd.startWrite()
        self.draw_status()
        M5.Lcd.endWrite()

    def draw_pick(self):
        """枠の中に、見つかった PC の一覧を出す。"""
        lcd = M5.Lcd
        px, py, pw, ph = self.pad
        lcd.fillRect(px, py, pw, ph, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK, WHITE)
        y = py + 16
        lcd.drawString("PC を選んでください", px + 16, y)
        y += 40
        self.pick_btns = []
        names = sorted(self.finder.pcs)
        for n in names[:6]:
            ip, _port, w, h, _t = self.finder.pcs[n]
            lcd.fillRect(px + 16, y, pw - 32, 56, BLACK)
            lcd.fillRect(px + 18, y + 2, pw - 36, 52, WHITE)
            lcd.drawString("%s（%s、%d×%d）" % (n, ip, w, h), px + 32, y + 16)
            self.pick_btns.append((px + 16, y, pw - 32, 56, n))
            y += 66
        if not names:
            for t in ("同じ Wi-Fi の PC を探しています…",
                      "PC で M5PcPen.exe（Mac は M5PcPen.swift）を起動してください。",
                      "（haoling.github.io/m5-launcher/pcpen.html から取れます）"):
                lcd.drawString(t, px + 16, y)
                y += 36
        if self.strokes:
            lcd.drawString("（書いた線は残っています。PC を選ぶと続きから送ります）", px + 16, py + ph - 40)

    def show_pick(self, on):
        self.picking = on
        self.draw_all(True)

    # --- 線

    def new_stroke(self, eraser):
        s = Stroke(self.next_id, self.color, self.width_i, eraser)
        self.next_id += 1
        if not eraser:
            self.strokes.append(s)
            self.by_id[s.id] = s
            self.link.send("B %d %d %d" % (s.id, s.color, s.width))
        self.hits = []
        return s

    def add_point(self, s, u, v, p):
        """u, v, p は 0〜10000。"""
        u = min(10000, max(0, u))
        v = min(10000, max(0, v))
        pts = s.pts
        n = len(pts)
        if s.eraser:
            if n:  # 前の点から離れていれば、間も消す（指やペンを速く動かしたとき）
                pw, ph = self.vw, self.vh
                lu, lv = pts[n - 3], pts[n - 2]
                d = ((u - lu) * pw / 10000) ** 2 + ((v - lv) * ph / 10000) ** 2
                steps = int(d ** 0.5 / (ERASER_R / 2))
                for i in range(1, steps):
                    self.erase_at(lu + (u - lu) * i // steps, lv + (v - lv) * i // steps)
            self.erase_at(u, v)
            pts.extend((u, v, p))
            return
        if n:
            pw, ph = self.vw, self.vh
            du, dv = (u - pts[n - 3]) * pw, (v - pts[n - 2]) * ph
            if du * du + dv * dv < 2500 * 10000:  # 論理座標で 0.5 くらいしか動いていなければ足さない
                return
        pts.extend((u, v, p))
        self.link.send("P %d %d %d" % (u, v, p))
        self.ink(self.ink_of(s, n - 3 if n else 0), 4, s.color)

    def end_stroke(self, s):
        self.last_ink = time.ticks_ms()
        if s.eraser:
            if self.hits:
                ids = [h.id for h in self.hits]
                self.link.send("X " + " ".join(str(i) for i in ids))
                self.undo.append(("hide", self.hits))
                self.repaint_pad()
            self.hits = []
            return
        self.link.send("E")
        if self.tool:
            s = self.to_shape(s)
        self.undo.append(("add", [s]))

    def to_shape(self, s):
        """なぞった線 s を、始めと終わりの点からの矢印・四角に置き換える。"""
        pw, ph = self.vw, self.vh
        p = s.pts
        x0, y0, x1, y1 = p[0] * pw / 10000, p[1] * ph / 10000, p[-3] * pw / 10000, p[-2] * ph / 10000
        dx, dy = x1 - x0, y1 - y0
        d = (dx * dx + dy * dy) ** 0.5
        if d < 8:
            return s  # 点を打っただけ
        if self.tool == 1:
            k = min(d * 0.5, 16 + 5 * self.width_i) / d  # 矢の羽の長さ
            ux, uy = dx * k, dy * k
            b1 = (x1 - 0.87 * ux + 0.5 * uy, y1 - 0.87 * uy - 0.5 * ux)
            b2 = (x1 - 0.87 * ux - 0.5 * uy, y1 - 0.87 * uy + 0.5 * ux)
            pts = ((x0, y0), (x1, y1), b1, (x1, y1), b2)
        else:
            pts = ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))
        self.link.send("X %d" % s.id)  # なぞった線は捨てる
        self.strokes.remove(s)
        del self.by_id[s.id]
        n = self.new_stroke(False)
        for x, y in pts:
            n.pts.extend((min(10000, max(0, int(x * 10000 / pw))), min(10000, max(0, int(y * 10000 / ph))), 10000))
        self.link.send("P " + " ".join(str(v) for v in n.pts))
        self.link.send("E")
        self.repaint_pad()
        return n

    def erase_at(self, u, v):
        pw, ph = self.vw, self.vh
        rr = ERASER_R * ERASER_R
        for s in self.strokes:
            if s.hidden:
                continue
            pts = s.pts
            for k in range(0, len(pts), 3):
                # 点と、前の点からの線分までの近さ（論理座標）。点がまばらでも、間を通れば消える
                ax, ay = (pts[k] - u) * pw / 10000, (pts[k + 1] - v) * ph / 10000
                if k:
                    bx, by = (pts[k - 3] - u) * pw / 10000, (pts[k - 2] - v) * ph / 10000
                    ex, ey = bx - ax, by - ay
                    ll = ex * ex + ey * ey
                    t = 0 if ll == 0 else max(0.0, min(1.0, -(ax * ex + ay * ey) / ll))
                    ax, ay = ax + ex * t, ay + ey * t
                if ax * ax + ay * ay <= rr:
                    s.hidden = True
                    self.hits.append(s)
                    big = self.ink_of(s)
                    for j in range(2, len(big), 3):
                        big[j] += 8
                    self.clip(True)
                    _lcd.ink(big, WHITE, 4)
                    self.clip(False)
                    break

    def set_hidden(self, ss, hidden):
        for s in ss:
            s.hidden = hidden
        if ss:
            self.link.send(("X " if hidden else "R ") + " ".join(str(s.id) for s in ss))

    def do_undo(self):
        if not self.undo:
            return
        kind, ss = self.undo.pop()
        self.set_hidden(ss, kind == "add")
        self.repaint_pad()

    def clear(self):
        vis = [s for s in self.strokes if not s.hidden]
        if not vis:
            return
        self.set_hidden(vis, True)
        self.undo.append(("hide", vis))
        self.repaint_pad()

    def replay(self):
        """つないだ（つなぎ直した）ときに、線を全部送り直す。"""
        L = self.link
        L.send("Z")
        L.send("V %d" % (1 if self.shown else 0))
        for s in self.strokes:
            L.send("B %d %d %d" % (s.id, s.color, s.width))
            pts = s.pts
            for i in range(0, len(pts), 60):
                L.send("P " + " ".join(str(v) for v in pts[i:i + 60]))
            L.send("E")
            if not L.flush():
                return
        hid = [str(s.id) for s in self.strokes if s.hidden]
        if hid:
            L.send("X " + " ".join(hid))
        L.flush()

    # --- ペンの位置の印（PC に出す）

    def send_hover(self, u, v, mode):
        h = (u, v, mode) if mode else None
        if h == self.hover:
            return
        now = time.ticks_ms()
        if mode and self.hover and time.ticks_diff(now, self.hover_t) < 25:
            return  # 送りすぎない（40 回/秒まで）
        self.hover, self.hover_t = h, now
        if mode:
            self.link.send("O %d %d %d %d" % (min(10000, max(0, u)), min(10000, max(0, v)), mode, self.color))
        else:
            self.link.send("O 0 0 0")

    # --- PC のマウス

    def mouse(self, lx, ly, kind, n=0):
        """kind: 0 動かす・1 左を押す・2 左を離す・3 右クリック・4 ホイール（n 目盛り。上が正）"""
        now = time.ticks_ms()
        if kind == 1:
            # 続けて触ったら同じ所に（指やペンは少しずれるので、そのままだとダブルクリックにならない）
            lt, x, y = self.click
            if time.ticks_diff(now, lt) < 600 and abs(lx - x) + abs(ly - y) < 24:
                lx, ly = x, y
            self.click = (now, lx, ly)
            self.moved = False
        elif kind in (0, 2) and self.cur == "drag" and not self.moved:
            _t, x, y = self.click
            self.moved = abs(lx - x) + abs(ly - y) > 8
            if not self.moved:
                if kind == 0:
                    return  # 手ぶれはドラッグにしない
                lx, ly = x, y
        u, v = self.uv(lx, ly)
        self.link.send("M %d %d %d %d" % (min(10000, max(0, int(u * 10000))), min(10000, max(0, int(v * 10000))), kind, n))
        if kind:
            self.req_t = time.ticks_ms() - (FAST_POLL if self.fast else POLL_MS - CLICK_MS)  # 変わった画面を早めに聞く
            self.asked = False  # 前の返事を待たずに聞く
            self.last_ink = time.ticks_ms() - QUIET_MS

    def finger_view(self, x, y, click):
        """枠を指で触った。触っただけならクリック、長ければ右クリック、なぞれば、はみ出した向きは見る所を動かし、ほかはホイール。
        click が False（書いているとき）なら、見る所を動かすだけ。"""
        t0 = time.ticks_ms()
        _px, _py, pw, ph = self.pad
        vx, vy = self.view
        over_x, over_y = self.vw - pw > 1, self.vh - ph > 1
        how = None  # "pan"・"wheel"・"long"
        sent, lx, ly = 0, x, y
        while M5.Touch.getCount() > 0:
            lx, ly = M5.Touch.getX(), M5.Touch.getY()
            dx, dy = lx - x, ly - y
            if how is None:
                if dx * dx + dy * dy > 14 * 14:
                    side = abs(dx) > abs(dy)
                    how = "pan" if (over_x if side else over_y) else "wheel" if click and not side else "none"
                elif click and time.ticks_diff(time.ticks_ms(), t0) > LONG_MS:
                    how = "long"
                    self.mouse(x, y, 3)
                    self.link.flush()
            if how == "wheel":
                n = int(dy / WHEEL_STEP)
                if n != sent:
                    self.mouse(x, y, 4, n - sent)
                    sent = n
                    self.link.flush()
            M5.update()
            time.sleep_ms(15)
        if how is None and click:
            self.mouse(x, y, 1)
            self.mouse(self.click[1], self.click[2], 2)
            self.link.flush()
        elif how == "pan":
            self.look_at(vx - (lx - x) / self.vw, vy - (ly - y) / self.vh)
            self.repaint_pad()

    def pen_mouse(self, lx, ly):
        """操作のとき: ペンはマウスと同じに働く"""
        pen, was = self.pen, self.cur
        if pen.touch and was is None:
            if pen.side:
                self.mouse(lx, ly, 3)
                self.cur = False  # 離すまで何もしない
            else:
                self.mouse(lx, ly, 1)
                self.cur = "drag"
        elif not pen.touch and was is not None:
            if was == "drag":
                self.mouse(lx, ly, 2)
            self.cur = None
        elif was is not False and (was or pen.near and self.inside(lx, ly)):
            now = time.ticks_ms()
            if time.ticks_diff(now, self.hover_t) >= 25:
                self.hover_t = now
                self.mouse(lx, ly, 0)

    # --- ボタン

    def hit(self, x, y):
        for bx, by, bw, bh, key in self.buttons:
            if bx - 4 <= x < bx + bw + 4 and by - 6 <= y < by + bh + 6:
                return key
        if BAR <= y < BAR + STATUS:
            return "pick"
        return None

    def tap(self, x, y):
        """指かペンで (x, y)（論理座標）を押した。"""
        if self.picking:
            for bx, by, bw, bh, name in self.pick_btns:
                if bx <= x < bx + bw and by <= y < by + bh:
                    self.choose(name)
                    return
            key = self.hit(x, y)
            if key == "quit":
                raise SystemExit(0)
            if key == "pick" and self.link.on():
                self.show_pick(False)
            return
        key = self.hit(x, y)
        if key:
            self.press(key)

    def press(self, key):
        if key == "quit":
            raise SystemExit(0)
        if key == "color":
            self.color = (self.color + 1) % len(COLORS)
            self.conf["color"] = self.color
            self.eraser = False
        elif key == "width":
            self.width_i = (self.width_i + 1) % len(WIDTHS)
            self.conf["width"] = self.width_i
            self.eraser = False
        elif key == "tool":
            # 消しゴムのときに押したら、まず今の道具に戻す
            if not self.eraser:
                self.tool = (self.tool + 1) % len(TOOLS)
            self.eraser = False
        elif key == "eraser":
            self.eraser = not self.eraser
        elif key == "undo":
            self.do_undo()
            return
        elif key == "clear":
            self.clear()
            return
        elif key == "mode":
            self.writing = not self.writing
            self.conf["writing"] = self.writing
            self.eraser = False
            self.send_hover(0, 0, 0)
        elif key == "zoom":
            self.zoom = not self.zoom
            self.conf["zoom"] = self.zoom
            self.view = None
            save_conf(self.conf)
            self.layout()
            return
        elif key == "menu":
            self.more()
            return
        elif key == "pick":
            self.show_pick(True)
            return
        save_conf(self.conf)
        self.draw_bar_now()

    def draw_bar_now(self):
        M5.Lcd.startWrite()
        self.draw_bar()
        M5.Lcd.endWrite()

    # --- ≡ のメニュー

    def more(self):
        items = [("mirror", "画面を映す: " + ("しない", "白黒", "カラー")[self.mirror] + "（押すと変わる）"),
                 ("fast", "画質: " + ("速さ優先（粗い白黒）" if self.fast else "きれい") + "（押すと変わる）"),
                 ("show", "PC に出した線を隠す" if self.shown else "PC に出した線を見せる"),
                 ("both", "線と PC の画面を、PC のダウンロードに保存"), ("lines", "線だけを保存（背景は透明）"),
                 ("rot", "向きを変える"), ("cancel", "閉じる")]
        key = self.menu("", items)
        if key == "mirror":
            # 映さない → 白黒 →（カラーの画面なら）カラー → 映さない
            self.mirror = (self.mirror + 1) % (3 if self.color_screen else 2)
            self.conf["mirror"] = self.mirror
            self.frame = None
            self.force = True
            self.req_t = time.ticks_ms() - POLL_MS
            self.repaint_pad()
        elif key == "fast":
            self.fast = self.conf["fast"] = not self.fast
            self.force = True
            self.asked = False
            self.req_t = time.ticks_ms() - POLL_MS
        elif key == "show":
            self.shown = not self.shown
            self.link.send("V %d" % (1 if self.shown else 0))
        elif key in ("both", "lines"):
            if self.link.on():
                self.link.send("W %d" % (1 if key == "both" else 0))
            else:
                self.toast("PC とつながっていないので、保存できません")
        elif key == "rot":
            self.rot = {0: 1, 1: 3, 3: 0}.get(self.rot, 0)
            self.conf["rot"] = self.rot
            self.layout()
        save_conf(self.conf)

    def menu(self, title, items):
        """真ん中に箱を出して 1 つ選ばせる。箱の外なら "cancel"。"""
        lcd = M5.Lcd
        bw, bh = min(560, self.W - 80), 70
        x = (self.W - bw) // 2
        bh = min(bh, (self.H - BAR - STATUS - 40) // len(items) - 16)
        head = 50 if title else 0
        y0 = BAR + STATUS + (self.H - BAR - STATUS - (bh + 16) * len(items) - head) // 2
        lcd.startWrite()
        lcd.fillRect(x - 20, y0 - 20, bw + 40, (bh + 16) * len(items) + head + 24, BLACK)
        lcd.fillRect(x - 17, y0 - 17, bw + 34, (bh + 16) * len(items) + head + 18, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK)
        if title:
            lcd.drawString(title, x, y0)
        boxes = []
        y = y0 + head
        for key, label in items:
            lcd.fillRect(x, y, bw, bh, BLACK)
            lcd.fillRect(x + 2, y + 2, bw - 4, bh - 4, WHITE)
            lcd.drawCenterString(label, x + bw // 2, y + (bh - 24) // 2)
            boxes.append((x, y, bw, bh, key))
            y += bh + 16
        lcd.endWrite()
        tx, ty = self.wait_tap()
        choice = "cancel"
        for bx, by, w, h, key in boxes:
            if bx <= tx < bx + w and by <= ty < by + h:
                choice = key
        self.draw_all()
        return choice

    def wait_tap(self):
        """指かペンで触って離すのを待ち、触った所（論理座標）を返す。"""
        while True:
            pen = self.pen
            if pen:
                r = pen.read(20)
                while r is not None:
                    if r and pen.touch:
                        sp = _lcd.view_xy(*pen.fb())
                        while pen.touch:
                            pen.read(50)
                        if sp is not None:
                            lx, ly = self.s2l(*sp)
                            return int(lx), int(ly)
                    r = pen.read(0)
            M5.update()
            if M5.Touch.getCount() > 0:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                while M5.Touch.getCount() > 0:
                    M5.update()
                    time.sleep_ms(20)
                return x, y
            if not pen:
                time.sleep_ms(20)

    def toast(self, text):
        """画面の下の方に、短い知らせを出す（3 秒で消す）。"""
        lcd = M5.Lcd
        lcd.startWrite()
        lcd.setFont(lcd.FONTS.EFontJA24)
        tw = min(self.W - 20, lcd.textWidth(text) + 40)
        x, y = (self.W - tw) // 2, self.H - 90
        self.toast_t = time.ticks_ms()
        lcd.fillRect(x, y, tw, 50, BLACK)
        lcd.setTextColor(WHITE)
        lcd.drawCenterString(text, self.W // 2, y + 13)
        lcd.setTextColor(BLACK)
        lcd.endWrite()

    def choose(self, name):
        self.link.choose(name)
        self.picking = False
        self.draw_all(True)

    # --- 回す

    def poll_net(self):
        L = self.link
        self.finder.poll()
        for f in L.poll():
            if f == "up":
                self.force = True
                self.asked = False
                self.req_t = time.ticks_ms() - POLL_MS
                self.replay()
                if self.picking:
                    self.show_pick(False)
            elif f == "down":
                self.cur = None
            elif isinstance(f, tuple):
                self.got_frame(f[1])
            elif f[0] == "S":
                if L.screen != self.scr:
                    self.view = None
                    self.layout()
            elif f[0] == "F":  # 前に送ったときから変わっていない（速さ優先のときだけ答える）
                self.replied()
            elif f[0] == "C":
                self.clear()
            elif f[0] == "K":  # 保存できた: K <ファイル名>
                t = " ".join(f[1:])
                self.toast(t if t.startswith("（") else "PC に保存しました: " + t)
        if self.finder.changed:
            self.finder.changed = False
            if self.picking:
                self.draw_all()
        if not (L.peer or L.conf.get("pc") or L.conf.get("pcs") or self.picking):
            self.show_pick(True)
        self.status_now()

    def ask_frame(self):
        """PC の画面が変わっていたら送ってもらう（書いている間とその直後は聞かない）。"""
        if not (self.mirror and self.link.on()) or self.picking or self.cur:
            return
        now = time.ticks_ms()
        if time.ticks_diff(now, self.last_ink) < QUIET_MS:
            return
        if self.fast and self.ghost is not None and time.ticks_diff(now, self.ghost) > FAST_CLEAN:
            self.repaint_pad()
            now = time.ticks_ms()
        # 速さ優先では、前の返事が来てから次を聞く（PC が撮るのに時間がかかっても、頼みがたまらない）
        if time.ticks_diff(now, self.req_t) < (POLL_MS if not self.fast else FAST_WAIT if self.asked else FAST_POLL):
            return
        if self.pending is not None:
            self.got_frame(self.pending)
            return
        self.req_t = now
        # 拡大していても画面全体をもらい、見る所を動かすのは Kindle だけで済ませる。PC のドットより細かくは頼まない（大きすぎる絵は読むのが遅いので 3000 まで）
        k = min(self.SW / self.W0, self.link.screen[0] / self.vw, 3000 / max(self.vw, self.vh))
        if self.fast:
            k *= FAST_SCALE
        g = "G %d %d %d %d" % (int(self.vw * k), int(self.vh * k), 1 if self.force else 0, 1 if self.mirror == 2 and not self.fast else 0)
        if self.fast:
            g += " %d" % FAST_Q
            self.asked = True
        self.link.send(g)
        self.force = False

    def replied(self):
        """速さ優先で頼んだ絵の返事が来た（描き終えてから呼ぶ）。次を聞くまでの時間をここから数える"""
        if self.asked:
            self.asked = False
            self.req_t = time.ticks_ms()

    def got_frame(self, data):
        if self.cur or (self.pen and self.pen.touch):
            self.pending = data
            self.asked = False
            return
        self.pending = None
        if not self.mirror:
            return
        try:
            w, h, _ow, _oh = _lcd.jpg_load(FRAME_KEY, data, 0, 0)
        except (OSError, MemoryError) as e:
            print("pcpen: frame", e)
            return
        self.frame = (w, h)
        if not self.picking:
            self.repaint_pad(4 if self.fast else 2)
        self.replied()

    def check_tilt(self):
        t = self._tilt()
        if t != self.tilt:
            self.tilt = t
            if t != self.rot:
                self.rot = t
                self.layout()

    def pen_step(self):
        pen = self.pen
        sp = _lcd.view_xy(*pen.fb())
        if sp is None:
            return
        lx, ly = self.s2l(*sp)
        if pen.touch and self.cur is None and not (self.inside(lx, ly, 4) and not self.picking):
            self.send_hover(0, 0, 0)
            while pen.touch:
                pen.read(50)
            self.tap(int(lx), int(ly))
            return
        if not self.writing:
            if not self.picking:
                self.pen_mouse(lx, ly)
            return
        u, v = self.uv(lx, ly)
        u, v = int(u * 10000), int(v * 10000)
        if pen.touch:
            if self.cur is None:
                er = self.eraser or pen.rubber or pen.side
                self.cur = self.new_stroke(er)
                self.send_hover(u, v, 2 if er else 0)
            self.add_point(self.cur, u, v, int(pen.pressure() * 10000))
            if self.cur.eraser:
                self.send_hover(u, v, 2)
            return
        if self.cur:
            self.end_stroke(self.cur)
        self.cur = None
        if pen.near and not self.picking and self.inside(lx, ly, 20):
            self.send_hover(u, v, 2 if (self.eraser or pen.rubber or pen.side) else 1)
        else:
            self.send_hover(0, 0, 0)

    def finger(self, x, y):
        """指で触った。操作ならクリックなど、ペンの無い Kindle で書くなら線。"""
        if self.picking or not self.inside(x, y):
            while M5.Touch.getCount() > 0:
                M5.update()
                time.sleep_ms(20)
            self.tap(x, y)
            return
        if self.pen or not self.writing:
            self.finger_view(x, y, not self.writing)
            return
        s = self.new_stroke(self.eraser)
        while M5.Touch.getCount() > 0:
            u, v = self.uv(M5.Touch.getX(), M5.Touch.getY())
            self.add_point(s, int(u * 10000), int(v * 10000), 6000)
            self.flush()
            self.link.flush()
            M5.update()
        self.end_stroke(s)

    def run(self):
        if self.pen and not self.pen.aff:
            from launcher import gfx

            gfx.modal("ペンの向き合わせがまだです。先に「手書きノート」を開いて、向き合わせをしてください。"
                      "（このままでも書けますが、位置がずれることがあります）")
            time.sleep(3)
            self.draw_all(True)
        pen = self.pen
        last_net = 0
        while True:
            if pen:
                got = False
                r = pen.read(10 if self.cur is None else 20)
                while r is not None:
                    if r:
                        self.pen_step()
                        got = True
                    r = pen.read(0)
                if got:
                    self.flush()
                    self.link.flush()
                if self.cur not in (None, False):
                    continue  # 書いている間は、ほかのことをしない
            now = time.ticks_ms()
            # 絵が届いている途中は待たずに読む（読まないでいると、PC がその間、続きを送れない）
            if self.link.need or time.ticks_diff(now, last_net) > (30 if self.fast else 100):
                last_net = now
                self.poll_net()
                self.ask_frame()
                if self.toast_t is not None and time.ticks_diff(now, self.toast_t) > 3000:
                    self.draw_all()
                self.link.flush()
                if pen:
                    self.check_tilt()
            M5.update()
            if M5.Touch.getCount() > 0 and not (pen and pen.near):
                x, y = M5.Touch.getX(), M5.Touch.getY()
                self.finger(x, y)
            if not pen:
                time.sleep_ms(10)


def main():
    app = App()
    try:
        app.run()
    finally:
        try:
            app.link.send("O 0 0 0")
            app.link.flush()
        except Exception:  # noqa: BLE001
            pass
        app.link.drop()
        app.finder.close()
        if app.pen:
            app.pen.close()
        M5.Lcd.setRotation(0)


main()
