# Kindle 用の M5 モジュール（M5Paper の UIFlow2 の M5 と同じ形の、アプリが使う分だけ）。
#
# 画面: _lcd（M5GFX のスプライト 540x960）に描き、まとめて Kindle の画面へ拡大して出す。
#   startWrite〜endWrite の外で描いたものは、次の M5.update()（入力待ちの度に呼ばれる）で出す。
#   M5Paper は描くたびに出すが、Kindle では 1 回にまとめた方が速くちらつかない。
# 入力: タッチ（M5.Touch）と、ページ送りボタン（BtnA = 前 / BtnC = 次。BtnB は無い。Colorsoft などボタンの無い機種はタッチだけ）。
# さかさまに持つと（傾きセンサー）、画面を 180 度回し、ボタンとタッチも合わせる（_check_orientation）。
#
# 環境変数 M5K_SIM=1 で、画面と入力の無い PC（qemu）でも動く（試験用。M5K_TAPS="x,y;w5;x,y" で順に触り（w<秒> はその間触らない）、
# h<x>,<y>,<秒>[,<x2>,<y2>] は長押し（x2,y2 で最後にずらす）、M5K_SHOTS=<ディレクトリ> なら触る前の画面を shotNN.pgm に書く）。
import os
import time

import _lcd
import kindle

SIM = os.getenv("M5K_SIM") == "1"
# アプリから見た画面の大きさ（縦向き）。既定は M5Paper と同じ 540x960。時計セイバーは Oasis の比率の 720x960
# （M5K_LOGICAL=720x960）。M5K_NOINPUT=1 なら入力を開かず、画面も消さない（Kindle の画面の上に描くだけ）
LOGICAL = tuple(int(v) for v in (os.getenv("M5K_LOGICAL") or "540x960").split("x"))
NOINPUT = os.getenv("M5K_NOINPUT") == "1"
KINDLE = True  # アプリが Kindle で動いているか見分ける（apps/clock/main.py）
# loadFont で読む VLW が、論理座標の 1 ドットを何ドットとして作ってあるか（Kindle の細かさで作った時計の字体は 1.75）
FONT_SCALE = 1.0

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_MT_SLOT, ABS_MT_POSITION_X, ABS_MT_POSITION_Y, ABS_MT_TRACKING_ID = 47, 53, 54, 57
BTN_TOUCH = 330
KEY_PAGEUP, KEY_PAGEDOWN = 104, 109
KEY_POWER = 116
# 入力の場所は機種で違う（Oasis: タッチ event9 cyttsp5_mt・ページ送り event4 gpio-keys、Colorsoft: タッチ event1 pt_mt・
# ページ送り無し）。/proc/bus/input/devices から探す（_find_inputs）。環境変数で決め打ちもできる
TOUCH_DEV = os.getenv("M5K_TOUCH")
KEYS_DEV = os.getenv("M5K_KEYS")
# タッチの向きの補正。sd/config/input.json の {"touch": "swap,invx,invy"}（使うものだけ、カンマ区切り）。
# 無ければ、タッチの X の幅が Y より広いとき（横向きの座標のパネル）だけ swap にする。
# 画面が横長（Scribe は回転 0 で横向き）のときは、タッチが画面と上下逆なので invy も足す
INPUT_CONF = (__file__.rsplit("/", 2)[0] if __file__.count("/") >= 2 else "..") + "/sd/config/input.json"


def _bits_has(words, bit):
    """/proc/bus/input/devices の「B: KEY=…」（上位の語から並ぶ 16 進）に bit が立っているか。"""
    try:
        vals = [int(w, 16) for w in words.split()]
    except ValueError:
        return False
    vals.reverse()  # vals[0] が 0 ビット目からの語
    # 語の幅は long（armhf は 32 ビット）。64 ビットの機種でも 16 進の桁数で見分ける
    width = 64 if any(len(w) > 8 for w in words.split()) else 32
    i = bit // width
    return i < len(vals) and (vals[i] >> (bit % width)) & 1 == 1


def _find_inputs():
    """(タッチ, ページ送りボタン) の /dev/input/eventN を探す。ボタンの無い機種は None。"""
    touch = keys = None
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return "/dev/input/event9", "/dev/input/event4"
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if not ev:
            continue
        dev = "/dev/input/" + ev[0]
        # タッチ: ABS_MT_POSITION_X（53）を持つもの
        if touch is None and _bits_has(info.get("BABS", ""), ABS_MT_POSITION_X):
            touch = dev
        # ページ送り: 本物のボタン（仮想のキーボード kindle-input-pt などは除く）で KEY_PAGEUP / KEY_PAGEDOWN を持つもの。
        # 電源ボタンだけのもの（Colorsoft の bd71828-pwrkey）は取らない（専有すると眠れなくなる）
        if keys is None and "virtual" not in info.get("SSysfs", "") and \
                (_bits_has(info.get("BKEY", ""), KEY_PAGEUP) or _bits_has(info.get("BKEY", ""), KEY_PAGEDOWN)):
            keys = dev
    return touch or "/dev/input/event9", keys


ABS_PRESSURE = 24
BTN_TOOL_PEN = 320


def _find_accel():
    """傾きセンサーの入力（Kindle Scribe の kx132）の /dev/input/eventN。無ければ None。
    向きを EV_ABS の ABS_PRESSURE（15 縦・16 さかさま・17/18 横）で知らせてくる（KOReader の KindleGyroTransform と同じ）。
    ペンやタッチも ABS_PRESSURE を持つことがあるので、それらは除く。"""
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
        absb, keyb = info.get("BABS", ""), info.get("BKEY", "")
        if ev and _bits_has(absb, ABS_PRESSURE) and not _bits_has(absb, ABS_MT_POSITION_X) and \
                not _bits_has(keyb, BTN_TOOL_PEN) and not _bits_has(keyb, BTN_TOUCH):
            return "/dev/input/" + ev[0]
    return None


def _find_power():
    """電源ボタン（KEY_POWER）を持つ本物の入力の /dev/input/eventN をすべて。
    Oasis は snvs-powerkey（event0）と max77796-key（event1）の 2 つあり、押して来るのは片方だけなので両方読む。
    Colorsoft は bd71828-pwrkey。専有しないで読む（powerd も読むため）。"""
    found = []
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return found
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if ev and "virtual" not in info.get("SSysfs", "") and _bits_has(info.get("BKEY", ""), KEY_POWER):
            found.append("/dev/input/" + ev[0])
    return found


class _Fonts:
    EFontJA12 = 12
    EFontJA16 = 16
    EFontJA24 = 24
    DejaVu9 = 1009
    DejaVu12 = 1012
    DejaVu18 = 1018
    DejaVu24 = 1024
    DejaVu40 = 1040
    DejaVu56 = 1056
    DejaVu72 = 1072


class _EPDMode:
    EPD_QUALITY = 1
    EPD_TEXT = 2
    EPD_FAST = 3
    EPD_FASTEST = 4


class _Lcd:
    FONTS = _Fonts
    EPDMode = _EPDMode

    def __init__(self):
        self._depth = 0
        self._font = 24
        self._tsize = 1
        self._color = (0x000000, None)
        self._img = (None, None)  # 最後に読んだ画像ファイル (パス, 中身)

    # 画面の出し入れ
    def _show(self, flash=False):
        if SIM:
            _lcd.clear_dirty()
            return False
        return _lcd.flush(flash)

    def startWrite(self):
        self._depth += 1

    def endWrite(self):
        if self._depth > 0:
            self._depth -= 1
        if self._depth == 0:
            self._show()

    def display(self):
        self._show()

    def isEPD(self):
        return True

    def setEpdMode(self, m):
        _lcd.set_epd_mode(int(m))

    def width(self):
        return _lcd.width()

    def height(self):
        return _lcd.height()

    def getRotation(self):
        return _lcd.get_rotation()

    def setRotation(self, r):
        _lcd.set_rotation(r)

    # 字
    def setFont(self, f):
        if isinstance(f, str):  # VLW のファイル（M5GFX と同じく、パスを渡すとそのフォントになる）
            with open(f, "rb") as fp:
                self.loadFont(fp.read())
            return
        self._font = int(f) if isinstance(f, int) else 24
        _lcd.set_font(self._font)

    def loadFont(self, data, scale=None):
        """VLW の中身を読み込んで、そのフォントにする（M5GFX の loadFont）。読めなければ False。"""
        try:
            self._font = _lcd.load_font(data, scale or FONT_SCALE)
        except ValueError:
            return False
        _lcd.set_font(self._font)
        return True

    def unloadFont(self):
        self.setFont(24)

    def setTextSize(self, s, sy=None):
        self._tsize = s
        _lcd.set_text_size(s)

    def setTextColor(self, fg, bg=None):
        self._color = (fg, bg)
        _lcd.set_text_color(fg, bg)

    def fontHeight(self, f=None):
        return _lcd.font_height(f if isinstance(f, int) else None)

    def textWidth(self, s):
        return _lcd.text_width(s)

    def drawString(self, s, x, y, *_):
        _lcd.draw_string(s, x, y, 0)

    def drawCenterString(self, s, x, y, *_):
        _lcd.draw_string(s, x, y, 1)

    def drawRightString(self, s, x, y, *_):
        _lcd.draw_string(s, x, y, 2)

    # 図形
    def fillScreen(self, c):
        _lcd.fill_screen(c)

    def fillRect(self, x, y, w, h, c):
        _lcd.rect(0, x, y, w, h, c)

    def drawRect(self, x, y, w, h, c):
        _lcd.rect(1, x, y, w, h, c)

    def fillRoundRect(self, x, y, w, h, r, c):
        _lcd.rect(2, x, y, w, h, c, r)

    def drawRoundRect(self, x, y, w, h, r, c):
        _lcd.rect(3, x, y, w, h, c, r)

    def drawLine(self, x0, y0, x1, y1, c):
        _lcd.draw_line(x0, y0, x1, y1, c)

    def fillTriangle(self, x0, y0, x1, y1, x2, y2, c):
        _lcd.fill_triangle(x0, y0, x1, y1, x2, y2, c)

    def fillCircle(self, x, y, r, c):
        _lcd.circle(True, x, y, r, c)

    def drawCircle(self, x, y, r, c):
        _lcd.circle(False, x, y, r, c)

    def fillArc(self, x, y, r0, r1, a0, a1, c):
        _lcd.fill_arc(x, y, r0, r1, a0, a1, c)

    def setClipRect(self, x, y, w, h):
        _lcd.set_clip(x, y, w, h)

    def clearClipRect(self):
        _lcd.set_clip()

    def newCanvas(self, w, h, *_):
        return _Canvas(self, w, h)

    def _image(self, img):
        if isinstance(img, str):
            # 同じ画像を何度も描く（背景を部分ごとに描く）ので、最後に読んだものを覚えておく
            if self._img[0] != img:
                with open(img, "rb") as f:
                    self._img = (img, f.read())
            img = self._img[1]
        return img

    def drawImage(self, img, x=0, y=0, max_w=0, max_h=0, off_x=0, off_y=0, sx=1.0, sy=None):
        img = self._image(img)
        if sy is None:
            sy = sx
        return _lcd.draw_image(img, x, y, max_w, max_h, off_x, off_y, float(sx), float(sy))

    def drawQR(self, text, x=0, y=0, w=0, *_):
        _lcd.draw_qr(text, x, y, w or min(self.width(), self.height()))

    def drawPng(self, img, x=0, y=0, *a):
        return self.drawImage(img, x, y, *a)

    drawJpg = drawPng
    drawBmp = drawPng


class _Canvas:
    """M5GFX のキャンバスの代わり。描いたものを覚えておき、push したときに画面のその場所へ描く
    （Kindle は画面もメモリの中のスプライトなので、別の絵を持たなくてよい）。
    時計の言葉の欄（clock_face.prepare_words）が使う分だけ。"""

    def __init__(self, lcd, w, h):
        self._lcd = lcd
        self._w = w
        self._h = h
        self._ops = []
        self._font = 24
        self._tsize = 1
        self._color = None

    def width(self):
        return self._w

    def height(self):
        return self._h

    def delete(self):
        self._ops = []

    # 字（測るときは、いったん画面の字をこのキャンバスの字にする）
    def setFont(self, f):
        if isinstance(f, str):
            with open(f, "rb") as fp:
                return self.loadFont(fp.read())
        self._font = int(f) if isinstance(f, int) else 24
        self._ops.append(("font", self._font))

    def loadFont(self, data, scale=None):
        try:
            self._font = _lcd.load_font(data, scale or FONT_SCALE)
        except ValueError:
            return False
        self._ops.append(("font", self._font))
        return True

    def unloadFont(self):
        self.setFont(24)

    def setTextSize(self, s, sy=None):
        self._tsize = s
        self._ops.append(("size", s))

    def setTextColor(self, fg, bg=None):
        self._color = (fg, bg)
        self._ops.append(("color", fg, bg))

    def _measure(self, fn, *a):
        font, size = _lcd.get_font()
        _lcd.set_font(self._font)
        _lcd.set_text_size(self._tsize)
        try:
            return fn(*a)
        finally:
            _lcd.set_font(font)
            _lcd.set_text_size(size)

    def fontHeight(self, f=None):
        return self._measure(_lcd.font_height)

    def textWidth(self, s):
        return self._measure(_lcd.text_width, s)

    def drawString(self, s, x, y, *_):
        self._ops.append(("text", s, x, y))

    def fillScreen(self, c):
        self.fillRect(0, 0, self._w, self._h, c)

    def fillRect(self, x, y, w, h, c):
        if x <= 0 and y <= 0 and x + w >= self._w and y + h >= self._h:
            # 全体を塗りつぶすなら、それまでに覚えた描画は見えなくなるので捨てる（字・大きさ・色の設定だけ残す）。
            # 捨てないと、使い回すキャンバス（時計の言葉の欄）で描くたびに覚えたものが増え、push が遅くなっていく
            self._ops = [("font", self._font), ("size", self._tsize)]
            if self._color is not None:
                self._ops.append(("color",) + self._color)
        self._ops.append(("rect", 0, x, y, w, h, c, 0))

    def fillRoundRect(self, x, y, w, h, r, c):
        self._ops.append(("rect", 2, x, y, w, h, c, r))

    def drawImage(self, img, x=0, y=0, max_w=0, max_h=0, off_x=0, off_y=0, sx=1.0, sy=None):
        self._ops.append(("image", img, x, y, max_w, max_h, off_x, off_y, sx, sy))
        return True

    def push(self, x, y, *_):
        lcd = self._lcd
        _lcd.set_clip(x, y, self._w, self._h)
        try:
            for op in self._ops:
                k = op[0]
                if k == "rect":
                    _lcd.rect(op[1], op[2] + x, op[3] + y, op[4], op[5], op[6], op[7])
                elif k == "text":
                    _lcd.draw_string(op[1], op[2] + x, op[3] + y, 0)
                elif k == "font":
                    _lcd.set_font(op[1])
                elif k == "size":
                    _lcd.set_text_size(op[1])
                elif k == "color":
                    _lcd.set_text_color(op[1], op[2])
                elif k == "image":
                    _, img, ix, iy, mw, mh, ox, oy, sx, sy = op
                    lcd.drawImage(img, ix + x, iy + y, mw, mh, ox, oy, sx, sy)
        finally:
            _lcd.set_clip()
            # 画面の字を元に戻す
            _lcd.set_font(lcd._font)
            _lcd.set_text_size(lcd._tsize)
            _lcd.set_text_color(*lcd._color)


class _Btn:
    def __init__(self):
        self._pending = False
        self._pressed = False

    def wasPressed(self):
        return self._pressed

    def isPressed(self):
        return self._pressed

    def wasReleased(self):
        return False


class _Touch:
    def __init__(self):
        self.x = self.y = 0
        self.down = False
        self.presses = 0  # 触った回数。update は溜まった入力を一度に読むので、描いている間に触って離した分は down では分からない

    def getCount(self):
        return 1 if self.down else 0

    def getX(self):
        return self.x

    def getY(self):
        return self.y

    def getDetail(self, i=0):
        return (self.x, self.y, self.down)


class _Power:
    def getBatteryLevel(self):
        for p in ("/sys/class/power_supply/max77796-battery/capacity", "/sys/class/power_supply/bd71827_bat/capacity"):
            try:
                with open(p) as f:
                    return int(f.read())
            except OSError:
                pass
        try:
            return int(os.popen("lipc-get-prop com.lab126.powerd battLevel").read())
        except Exception:  # noqa: BLE001
            return 100

    def isCharging(self):
        return False


Lcd = _Lcd()
Display = Lcd
BtnA = _Btn()
BtnB = _Btn()
BtnC = _Btn()
Touch = _Touch()
Power = _Power()

_touch_fd = _keys_fd = None
_power_fds = []
_power_paths = []  # 電源ボタンの入力（開き直すため）
_raw_x = _raw_y = 0
_raw_down = False
_touch_at = 0  # 最後にタッチの入力が届いた（か、確かめた）時刻
_touch_key = False  # BTN_TOUCH を出す機種
_scale = None  # タッチの座標 → 画面の座標
_touch_tf = ()  # タッチの向きの補正（_touch_transform）
_sim_taps = []
_shot_n = 0
_sim_idle = 0
_sim_hold = None  # 長押しの間 (離す時刻, 最後の x, 最後の y)
_sim_until = None


def _open_power(grab):
    """電源ボタンの入力を開き直す。grab なら専有する（Kindle 本体の powerd に押下が届かなくなる）。"""
    for fd in _power_fds:
        kindle.ev_close(fd)
    del _power_fds[:]
    for d in _power_paths:
        try:
            _power_fds.append(kindle.ev_open(d, grab))
        except OSError as e:
            print("M5: power button %s: %s" % (d, e))
            try:
                _power_fds.append(kindle.ev_open(d, False))
            except OSError:
                pass


def _open_input(path):
    try:
        return kindle.ev_open(path, True)
    except OSError as e:
        if e.args and e.args[0] == 16:  # EBUSY: ほかのプロセス（jobman など）が専有している
            print("M5: %s is grabbed by another process; reading without grab" % path)
            return kindle.ev_open(path, False)
        raise


_begun = False


def _fb_size():
    """Kindle の画面（fb）のドット数（幅, 高さ）。試験（M5K_SIM=1）では M5K_SCREEN で変えられる。"""
    if SIM:
        v = (os.getenv("M5K_SCREEN") or "1264x1680@300").split("@")[0]
        w, h = v.split("x")
        return int(w), int(h)
    kindle.fb_open()
    try:
        return kindle.fb_native()  # 縦に持って使うとき fb_open は縦にした大きさを返すので、回さない大きさ
    except AttributeError:
        return kindle.fb_open()


def _rot90(w, h):
    """fb が横長なら、縦に持って使う（Kindle Scribe は回転 0 で横向き）。M5K_ROT90=0 で止められる。"""
    return w > h and os.getenv("M5K_ROT90") != "0"


def set_logical(w, h):
    """アプリから見た画面の大きさ（縦向き）を変える。begin() の後なら、スプライトを作り直す（中身は白）。"""
    global LOGICAL
    LOGICAL = (w, h)
    if _begun:
        fw, fh = _fb_size()
        _lcd.init(fw, fh, w, h, _rot90(fw, fh))
        if not SIM and not NOINPUT:
            kindle.fb_clear(False)  # 大きさが変わると左右の余白に前の絵が残るので消す


def begin():
    global _touch_fd, _keys_fd, _scale, _touch_tf, _sim_taps, _begun
    _begun = True
    w, h = _fb_size()
    out_h = _lcd.init(w, h, LOGICAL[0], LOGICAL[1], _rot90(w, h))[2]
    # なめらかな字（noto-<大きさ>.vlw）は runtime/ の隣の fonts/ に置く（同期アプリが取ってくる）
    fdir = os.getenv("M5K_FONTS") or (__file__.rsplit("/", 2)[0] + "/fonts" if __file__.count("/") >= 2 else "../fonts")
    _lcd.set_font_dir(fdir)
    # 縦書き用の字（noto-<大きさ>v.vlw）があれば、M5.Lcd.FONTS.VerticalJA12 / 16 / 24 として見せる（リーダーの縦書き）。
    # ちょうどの大きさが無くても（Scribe は 24 ドットが 62 ドットになる）、配っている 42 ドットを伸び縮みさせて描ける
    for px in (12, 16, 24):
        for size in ((px * out_h * 2 + 960) // 1920, 42):
            try:
                os.stat("%s/noto-%dv.vlw" % (fdir, size))
                setattr(_Fonts, "VerticalJA%d" % px, 2000 + px)
                break
            except OSError:
                pass
    # 明朝（serif-42）と太字（noto-42b・serif-42b）があれば、SerifJA24・BoldJA24・SerifBoldJA24 として見せる。
    # 縦書き用（ファイル名の最後が v）は Vertical～（マンガアプリの小説）
    for name, f, n in (("SerifJA24", "serif-42", 6024), ("VerticalSerifJA24", "serif-42v", 8024),
                       ("BoldJA24", "noto-42b", 10024), ("VerticalBoldJA24", "noto-42bv", 12024),
                       ("SerifBoldJA24", "serif-42b", 16024), ("VerticalSerifBoldJA24", "serif-42bv", 18024)):
        try:
            os.stat("%s/%s.vlw" % (fdir, f))
            setattr(_Fonts, name, n)
        except OSError:
            pass
    # 画面のドットのまま（伸び縮みさせずに）描く字を、M5.Lcd.FONTS.Dot21 / 28 / 42 として見せる
    for px in (21, 28, 42):
        try:
            os.stat("%s/noto-%d.vlw" % (fdir, px))
            setattr(_Fonts, "Dot%d" % px, 4000 + px)
        except OSError:
            pass
    if not SIM and not NOINPUT:
        kindle.fb_clear(True)  # 余白（左右）に残っている Kindle の画面を消す
    if SIM or NOINPUT:
        for p in (os.getenv("M5K_TAPS") or "").split(";"):
            if p.startswith("w"):  # w<秒>: その間は触らない（サーバーの試験など）
                _sim_taps.append(float(p[1:]))
            elif p.startswith("h"):  # h<x>,<y>,<秒>[,<x2>,<y2>]: 秒のあいだ押したまま（長押し。x2,y2 があれば最後にそこへずらす）
                v = p[1:].split(",")
                _sim_taps.append((int(v[0]), int(v[1]), float(v[2]), int(v[3 if len(v) > 4 else 0]),
                                  int(v[4 if len(v) > 4 else 1])))
            elif p:
                x, y = p.split(",")
                _sim_taps.append((int(x), int(y)))
        return
    touch_dev, keys_dev = TOUCH_DEV, KEYS_DEV
    if not touch_dev:
        touch_dev, found_keys = _find_inputs()
        if not keys_dev:
            keys_dev = found_keys
    print("M5: touch %s, keys %s" % (touch_dev, keys_dev))
    _touch_fd = _open_input(touch_dev)
    _keys_fd = _open_input(keys_dev) if keys_dev else None
    # 電源ボタン（リモート接続中のロック用、_check_power）。ページ送りと同じ入力なら、そちらで読む
    power_devs = os.getenv("M5K_POWER").split(",") if os.getenv("M5K_POWER") else _find_power()
    print("M5: power %s" % " ".join(power_devs))
    _power_paths[:] = [d for d in power_devs if d != keys_dev]
    _open_power(False)
    try:
        xmin, xmax = kindle.ev_absinfo(_touch_fd, ABS_MT_POSITION_X)
        ymin, ymax = kindle.ev_absinfo(_touch_fd, ABS_MT_POSITION_Y)
        _scale = (xmin, xmax - xmin + 1, ymin, ymax - ymin + 1, w, h)
    except OSError:
        _scale = (0, w, 0, h, w, h)
    _touch_tf = _touch_transform(_scale)
    _open_accel()
    print("M5: screen %dx%d, touch range %r, transform %r" % (w, h, _scale[:4], _touch_tf))


def screen_size():
    """画面のドット数と細かさ（幅, 高さ, dpi）。dpi は FBInk が機種から決めた値で、分からなければ 300 とする
    （Oasis・Colorsoft は 300）。試験（M5K_SIM=1）では M5K_SCREEN="1264x1680@300" で変えられる。
    横長の fb を縦に持って使うとき（_rot90）は、縦にしたときの幅・高さ。"""
    w, h = _fb_size()
    if SIM:
        v = os.getenv("M5K_SCREEN") or ""
        dpi = int(v.split("@")[1]) if "@" in v else 300
    else:
        try:
            dpi = kindle.fb_dpi()  # 古い実行ファイルには無い
        except AttributeError:
            dpi = 0
    if _rot90(w, h):
        w, h = h, w
    return w, h, dpi or 300


def fb_save_bottom(y0):
    """画面（/dev/fb0）の、縦長の画面で y0 から下の部分を読んでおく（お知らせ・時計セイバーの言葉の欄が、描く前の絵に戻すため）。
    横長の fb を縦に持って使うとき、その部分は fb の右の縦長の帯になるので、fb 全体を読む。"""
    nw, nh = _fb_size()
    try:
        with open("/sys/class/graphics/fb0/stride") as f:
            stride = int(f.read())
    except (OSError, ValueError):
        stride = nw
    first = 0 if _rot90(nw, nh) else y0
    with open("/dev/fb0", "rb") as f:
        f.seek(first * stride)
        data = f.read((nh - first) * stride)
    return (y0, first, stride, data)


def fb_restore_bottom(saved):
    """fb_save_bottom で読んだものを書き戻して、その部分を出し直す。"""
    y0, first, stride, data = saved
    with open("/dev/fb0", "r+b") as f:
        f.seek(first * stride)
        f.write(data)
    w, h = kindle.fb_open()
    kindle.fb_refresh(0, y0, w, h - y0, "gc16")
    kindle.fb_wait()


def end():
    global _touch_fd, _keys_fd, _accel_fd
    for fd in [_touch_fd, _keys_fd, _accel_fd] + _power_fds:
        if fd is not None:
            kindle.ev_close(fd)
    _touch_fd = _keys_fd = _accel_fd = None
    del _power_fds[:]
    if not SIM:
        kindle.fb_close()


def _touch_transform(scale):
    try:
        import json
        with open(INPUT_CONF) as f:
            v = json.load(f).get("touch")
        if v is not None:
            return tuple(x.strip() for x in v.split(",") if x.strip())
    except (OSError, ValueError, AttributeError):
        pass
    xmin, xr, ymin, yr, w, h = scale
    # 画面は縦長なのにタッチの X の方が広い → パネルの座標が横向き。X と Y を入れ替える
    tf = ("swap",) if (xr > yr) != (w > h) else ()
    # Kindle Scribe: 画面（回転 0）が横長で、タッチはそれと上下だけ逆（2026-12-27 実機）。Oasis・Colorsoft は縦長なので当たらない
    if w > h:
        tf += ("invy",)
    return tf


def _set_touch():
    if _raw_down:
        xmin, xr, ymin, yr, w, h = _scale
        rx, ry, tf = _raw_x, _raw_y, _touch_tf
        if "swap" in tf:
            # 入れ替えるときは、X の範囲を画面の縦（h）に、Y の範囲を横（w）に当てる
            fx, fy = (ry - ymin) * w // yr, (rx - xmin) * h // xr
        else:
            fx, fy = (rx - xmin) * w // xr, (ry - ymin) * h // yr
        if "invx" in tf:
            fx = w - 1 - fx
        if "invy" in tf:
            fy = h - 1 - fy
        p = _lcd.touch_xy(fx, fy)
        if p is not None:
            Touch.x, Touch.y = p
            if not Touch.down:
                Touch.presses += 1
            Touch.down = True
            return
    Touch.down = False


# 向き: 傾きセンサー（bma2x2）の値を sysfs から読み、さかさまに持ったら画面を 180 度回して、
# ページ送りボタンも入れ替える（上にあるボタンが「前」）。awesome を止めているので Kindle 本体の向きは使えない。
ACCEL = "/sys/class/input/input7/value"  # "x y z"（mg）。立てると y が +1000、さかさまで -1000 くらい
# Kindle Scribe は傾きセンサーが入力（_find_accel）で、向きが変わったときだけ ABS_PRESSURE が来る。
# 15 = 縦（太い縁が左）、16 = さかさま。17・18（横）のときは向きを変えない
ACCEL_UP, ACCEL_DOWN = 15, 16
# 横に倒したときは、ランチャーの向きは変えず、どちらに倒したかだけ覚える（_side、tilt() で渡す。マンガの横向き）。
# _side は「縦向き（さかさまでない）の画面から setRotation でいくつ回せば正しく見えるか」で、1 か 3、縦なら 0。
ACCEL_SIDE = {17: 3, 18: 1}  # 12-27 はおりんの実機で、17→1 だと上下が逆だった
_accel_fd = None
_flip = False
_side = 0
_accel_t = 0


def tilt():
    """横に倒しているなら、今の画面を正しく見せる setRotation の値（1 か 3）。縦・さかさま・傾きの分からない機種は 0。
    さかさまの持ち方から倒したときは、ランチャーがもう 180 度回しているので、その分を引いてある"""
    side = _side
    if SIM and os.getenv("M5K_TILT"):  # 試験用: このファイルに 0・1・3 を書くと、その向きに倒したことにする
        try:
            with open(os.getenv("M5K_TILT")) as f:
                side = int(f.read().strip() or 0)
        except (OSError, ValueError):
            side = 0
    if not side:
        return 0
    return (side + 2) % 4 if _flip else side


def flipped():
    """さかさまの向き（画面を 180 度回している）か。"""
    return _flip


def _open_accel():
    global _accel_fd, _flip
    dev = os.getenv("M5K_ACCEL") or _find_accel()
    if not dev or dev == "none":
        return
    try:
        _accel_fd = kindle.ev_open(dev, False)
    except OSError:
        return
    try:
        v = kindle.ev_absvalue(_accel_fd, ABS_PRESSURE)
    except (OSError, AttributeError):
        v = 0
    print("M5: accel %s (now %d)" % (dev, v))
    global _side
    _side = ACCEL_SIDE.get(v, 0)
    if v in (ACCEL_UP, ACCEL_DOWN):
        _flip = v == ACCEL_DOWN
        _lcd.set_flip(_flip)


def _read_accel():
    """傾きセンサー（入力）の向き。来ていなければ今の向きのまま。横に倒したかは _side に覚える"""
    global _side
    flip = _flip
    while True:
        ev = kindle.ev_read(_accel_fd, 0)
        if ev is None:
            return flip
        if ev[0] == EV_ABS and ev[1] == ABS_PRESSURE:
            if ev[2] in ACCEL_SIDE:
                print("M5: tilt %d" % ev[2])
            _side = ACCEL_SIDE.get(ev[2], 0)
            if ev[2] in (ACCEL_UP, ACCEL_DOWN):
                flip = ev[2] == ACCEL_DOWN


# スリープ（スクリーンセーバー）から戻ったら、画面全体を出し直す。Kindle の絵（スクリーンセーバーや時計セイバー）が
# 上に残っているため。run.sh が powerd の outOfScreenSaver を待ち、来るたびにこのファイルに時刻を書く
WAKE = "/var/tmp/m5k-wake"
WAKE_DELAY = 300  # 起きてから描き直すまで（ms）。Kindle が起きたときに描くものより後にする
WAKE_LOG = "/var/tmp/m5k-wake.log"  # 起きてから描き直すまでの時間を測る（/proc/uptime の秒。run.sh も書く）
_wake_seen = None
_wake_at = None


def _check_wake(now):
    global _wake_seen, _wake_at
    if NOINPUT:
        return
    try:
        t = os.stat(WAKE)[8]
    except OSError:
        t = None
    if _wake_seen is None:
        _wake_seen = t or 0
    elif t and t != _wake_seen:
        _wake_seen = t
        _wake_at = time.ticks_add(now, WAKE_DELAY)
        _wake_log("seen")
    if _wake_at is not None and time.ticks_diff(now, _wake_at) >= 0:
        _wake_at = None
        redraw()
        _restore_light()  # ロック中に眠ったときは、起きたここで明かりを戻す
        _wake_log("drawn")


def _wake_log(what):
    try:
        with open("/proc/uptime") as f:
            up = f.read().split()[0]
        with open(WAKE_LOG, "a") as f:
            f.write("%s launcher %s\n" % (up, what))
    except OSError:
        pass


SAVER = "/var/tmp/m5k-saver"  # スリープ（スクリーンセーバー）の間だけ run.sh が置く


def in_saver():
    """Kindle がスリープ（スクリーンセーバー）の画面を出しているか。その間は画面に描かないこと。"""
    if SIM:
        return False
    try:
        os.stat(SAVER)
        return True
    except OSError:
        return False


def _asleep():
    """入力を捨てる間か。スリープ（セイバー）の画面の間と、起きて画面を出し直すまで。
    この間のボタン・タッチをアプリに渡すと、セイバーの絵の上でページがめくれたりする（バックライトは消えたまま）。"""
    return in_saver() or _wake_at is not None


def redraw():
    """画面全体（左右の余白も）を出し直す。"""
    if SIM:
        return
    kindle.fb_clear(False)
    _lcd.set_flip(not _flip)  # 向きを 2 回変えると、全体を出す印が付く
    _lcd.set_flip(_flip)
    if Lcd._depth == 0:
        _lcd.flush(True)


def _check_orientation():
    global _flip, _accel_t
    now = time.ticks_ms()
    _check_wake(now)  # 起きたかどうかは毎回見る（stat 1 回なので軽い）
    _check_power()
    if time.ticks_diff(now, _accel_t) < 500:
        return
    _accel_t = now
    if in_saver():
        # スリープ中（時計セイバーが 10 分ごとに起こすときもこちらが少し動く）は向きを変えない。変えると
        # 画面全体を描き直して時計の上にランチャーが出てしまう。起きたら向きを見直して出し直す
        return
    if _accel_fd is not None:
        flip = _read_accel()
    else:
        try:
            with open(ACCEL) as f:
                x, y = [int(v) for v in f.read().split()[:2]]
        except (OSError, ValueError, IndexError):
            return
        global _side
        flip = _flip
        if y < -600:
            flip = True
        elif y > 600:
            flip = False
        # 横に倒すと x が ±1000 くらい（どちらが 1 かは見込み）。y が大きい間は縦とみなす
        if abs(y) > 600:
            _side = 0
        elif abs(x) > 700 and abs(y) < 400:
            side = 1 if x > 0 else 3
            if side != _side:
                print("M5: tilt x=%d y=%d" % (x, y))
            _side = side
    if flip != _flip:
        _flip = flip
        _lcd.set_flip(flip)
        if Lcd._depth == 0:
            _lcd.flush(True)


# リモート接続中のロック。リモート接続がオンの間は、Wi-Fi を切らないよう powerd の preventScreenSaver を立てているので、
# 電源ボタンを押しても Kindle はスクリーンセーバーに入らない（画面も明かりも点いたまま、触れば操作できる）。
# そこで、オンの間に電源ボタンを押したら、自分で明かりを消し「リモート接続オン」とだけ出して、もう一度押すまで
# タッチとボタンを捨てる（眠りはしないので、外からの SSH はつながったまま）。
# - 長押し（電源メニュー・再起動）とぶつからないよう、短く押して離したときだけ
# - powerd が自分でスクリーンセーバーに入ったとき（リモート接続がオフ・preventScreenSaver が効かない FW）は何もしない。
#   Colorsoft（FW 5.20）は preventScreenSaver を立てても電源ボタンで眠る。そこでロックもすると、1 回押すたびに
#   「Kindle の起床・眠り」と「ロック・解除」が両方起きて食い違う（画像セイバーの上でロックされて操作できなくなった）。
#   なので、押した時に眠っていた（起こすための押下）・押した後に powerd が眠りや起床をした、ならロックしない。
#   一度でもそうなったら、この機種では powerd に任せる（_powerd_owns）
# - リモート接続がオンの間（スクリーンセーバー中を除く）は電源ボタンの入力を専有し、powerd に押下を渡さない
#   （_check_grab）。Colorsoft は preventScreenSaver を立てても電源ボタンで眠り、眠ると Wi-Fi が切れるため。
#   はおりんの決定（12-24）: リモート接続中は一切スリープしなくていい。専有中は電源メニュー（長押し）も出ない。
#   もしスクリーンセーバーに入ったら（放置など）すぐ手放し、powerd が電源ボタンで起こせるようにする
# - 明かりは lipc の flIntensity を 0 にし、元の値を LOCK_FL に置く（落ちても run.sh が終わるときに戻す）
LOCK_FL = "/var/tmp/m5k-lock-fl"
REMOTE_RUN = "/var/tmp/m5k-remote"  # remote.sh がオンの間だけ作る
LOCK_TEXT = "リモート接続オン"
POWER_SHORT = 1500  # これより長く押したら長押し（ms）
_power_down = None  # 押した時刻
_power_tap = False  # 短く押して離した（_check_power が拾う）
_power_asleep = False  # 押した時に眠っていた（スクリーンセーバー・起きて描き直す前）
_power_at = 0  # 押した時刻（time.time()、WAKE の時刻と比べる）
_powerd_owns = False  # この機種では powerd が電源ボタンで眠る（ロックしない）
_power_grab = False  # 電源ボタンを専有しているか
_grab_t = 0
_locked = False


def _power_key(v):
    global _power_down, _power_tap, _power_asleep, _power_at
    now = time.ticks_ms()
    print("M5: power key %d" % v)  # 実機で届いているかを last.log で見るため（押したときだけ）
    if v == 1:
        _power_down = now
        _power_asleep = _asleep()
        _power_at = time.time()
    elif v == 0 and _power_down is not None:
        if time.ticks_diff(now, _power_down) < POWER_SHORT:
            _power_tap = True
        _power_down = None


def _poll_power(ms):
    """電源ボタンの入力を読む（最初の 1 つだけ ms まで待つ）。"""
    for i, fd in enumerate(_power_fds):
        wait = ms if i == 0 else 0
        while True:
            ev = kindle.ev_read(fd, wait)
            if ev is None:
                break
            wait = 0
            if ev[0] == EV_KEY and ev[1] == KEY_POWER:
                _power_key(ev[2])


def _read_power():
    """電源ボタンの入力を読み、短く押して離したら True。"""
    global _power_tap
    _poll_power(0)
    tap, _power_tap = _power_tap, False
    return tap


def remote_on():
    try:
        os.stat(REMOTE_RUN)
    except OSError:
        return False
    return os.system("pidof cloudflared >/dev/null 2>&1") == 0


def _lipc(prop, value=None):
    if value is None:
        import netstat
        return netstat._get("com.lab126.powerd", prop)
    os.system("lipc-set-prop com.lab126.powerd %s %s >/dev/null 2>&1" % (prop, value))


def _woke_recently(secs):
    """run.sh が outOfScreenSaver で書く WAKE が、電源ボタンを押した前後 secs 秒以内か。"""
    try:
        return os.stat(WAKE)[8] >= int(_power_at) - secs
    except OSError:
        return False


def _remote_dir():
    try:
        os.stat(REMOTE_RUN)
        return True
    except OSError:
        return False


def _check_grab():
    """リモート接続がオンでスクリーンセーバーでない間だけ、電源ボタンを専有する（1 秒ごとに見る）。"""
    global _power_grab, _grab_t, _powerd_owns
    if not _power_paths:
        return
    now = time.ticks_ms()
    if _power_grab and in_saver():
        pass  # 眠りに入ったらすぐ手放す
    elif time.ticks_diff(now, _grab_t) < 1000:
        return
    _grab_t = now
    want = _remote_dir() and not in_saver()
    if want != _power_grab:
        _open_power(want)
        _power_grab = want
        if want:
            _powerd_owns = False  # 専有すれば powerd は眠らないので、ロックしてよい
        print("M5: power: %s" % ("grab" if want else "release"))


def _check_power():
    global _powerd_owns
    if _locked or SIM or NOINPUT:
        return
    _check_grab()
    if not _read_power():
        return
    if _powerd_owns and not _power_grab:
        if not _power_asleep and not remote_on():
            _unstick_sleep()
        return
    if _power_asleep or (not _power_grab and _woke_recently(2)):
        print("M5: power: wake press, powerd owns the button")
        _powerd_owns = True
        return
    if not remote_on():
        print("M5: power: remote is off")
        _unstick_sleep()
        return
    if _power_grab:
        print("M5: power: lock (grabbed)")
        lock()
        return
    # powerd が自分で眠り（か起床）に入るなら任せる。少し待ちながら見る（Colorsoft は 1 秒ほどかかることがある）
    for _ in range(15):
        time.sleep_ms(100)
        if in_saver() or _woke_recently(2):
            break
    st = _lipc("state")
    if in_saver() or _woke_recently(2) or (st or "active") != "active":
        print("M5: power: powerd is %s, powerd owns the button" % st)
        _powerd_owns = True
        return
    print("M5: power: lock")
    lock()


def _unstick_sleep():
    """リモート接続がオフなのに電源ボタンで眠らないとき、preventScreenSaver が 1 のまま残っていたら下ろして眠らせる。
    （前のリモート接続のタイマーが残って 1 に戻し続けていた。Colorsoft 12-28。remote.sh 側も直したが、念のため）"""
    for _ in range(20):  # powerd が自分で眠るなら任せる（Colorsoft は 1 秒ほどかかることがある）
        time.sleep_ms(100)
        if in_saver() or _woke_recently(2):
            return
    st, keep = _lipc("state"), _lipc("preventScreenSaver")
    if (st or "active") != "active" or keep != "1":
        print("M5: power: powerd did not sleep (state %s, preventScreenSaver %s)" % (st, keep))  # 原因を last.log で見る
        return
    print("M5: power: preventScreenSaver was left on; clear it and sleep")
    os.system("pkill -f 'm5k-remote/timer' >/dev/null 2>&1")
    _lipc("preventScreenSaver", 0)
    _lipc("powerButton", 1)


def _drain():
    for fd in (_touch_fd, _keys_fd):
        while fd is not None and kindle.ev_read(fd, 0) is not None:
            pass


def _draw_lock():
    """「リモート接続オン」だけの画面を Kindle の画面に直接出す。アプリの絵（スプライト）は壊さないよう、
    別の micropython（lockscreen.py）に描かせる。戻るときは redraw() でスプライトを出し直す。"""
    here = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
    mp = None
    try:
        import sys
        mp = sys.executable
    except (ImportError, AttributeError):
        pass
    for p in (mp, "/var/tmp/m5k-mp/micropython", here + "/../micropython"):
        if p:
            try:
                os.stat(p)
                mp = p
                break
            except OSError:
                pass
    os.system("M5K_LOGICAL=%dx%d M5K_NOINPUT=1 %s %s/lockscreen.py '%s' %d >/dev/null 2>&1"
              % (LOGICAL[0], LOGICAL[1], mp, here, LOCK_TEXT, 1 if _flip else 0))


def lock():
    """リモート接続中のロック。もう一度電源ボタンを押すか、リモート接続がオフになるまで戻らない。"""
    global _locked, _raw_down, _power_tap, _powerd_owns
    _locked = True
    saver = False
    fl = _lipc("flIntensity")
    try:
        if fl and fl != "0":
            with open(LOCK_FL, "w") as f:
                f.write(fl)
        _lipc("flIntensity", 0)
        _draw_lock()
        _drain()
        n = 0
        while True:
            # 電源ボタンを待つ（タッチ・ページ送りは捨てる）
            if _power_fds:
                _poll_power(500)
            else:
                time.sleep_ms(200)
                while _keys_fd is not None:
                    ev = kindle.ev_read(_keys_fd, 0)
                    if ev is None:
                        break
                    if ev[0] == EV_KEY and ev[1] == KEY_POWER:
                        _power_key(ev[2])
            _drain()
            _check_grab()
            if in_saver():
                # ロック中に powerd が眠った（電源ボタン・放置）。この機種では powerd に任せる。
                # 明かりは起きてから戻す（_check_wake）。画面も起きたときに出し直す
                print("M5: power: powerd slept while locked")
                _powerd_owns = True
                saver = True
                break
            if _power_tap:
                _power_tap = False
                break
            n += 1
            if n % 20 == 0 and not remote_on():  # 10 秒ごと。時間切れなどでオフになったら戻す
                break
    finally:
        _drain()
        _raw_down = False
        Touch.down = False
        _power_tap = False
        if not saver:
            redraw()
            _restore_light()
        _locked = False


def _restore_light():
    """ロックで消した明かりを戻す（LOCK_FL があれば）。"""
    try:
        with open(LOCK_FL) as f:
            fl = f.read().strip()
        os.remove(LOCK_FL)
    except OSError:
        return
    if fl and fl != "0":
        _lipc("flIntensity", fl)


def _key(c):
    """ページ送りボタンの番号を BtnA（前）/ BtnC（次）にする（さかさまなら入れ替える）。
    Oasis は、立てて持ったときに上にあるボタンが KEY_PAGEDOWN（Kindle では「次」）、下が KEY_PAGEUP。
    M5Paper のダイヤル（上 = 前）に合わせて、上にあるボタンを BtnA（前）にする。"""
    if c == KEY_PAGEDOWN:
        return BtnC if _flip else BtnA
    if c == KEY_PAGEUP:
        return BtnA if _flip else BtnC
    return None


def update():
    """入力を読む（溜まっている分を全部）。描いたまま出していないものがあれば、先に画面に出す。"""
    global _raw_x, _raw_y, _raw_down, _touch_at, _touch_key
    if Lcd._depth == 0:
        Lcd._show()
    for b in (BtnA, BtnB, BtnC):
        b._pressed = b._pending
        b._pending = False
    if SIM:
        global _sim_idle, _sim_hold
        if Touch.down:
            if _sim_hold is not None:  # 長押し・ずらし: 時刻まで押したまま、最後に指をずらしてから離す
                until, x2, y2 = _sim_hold
                if time.time() < until:
                    return
                if (Touch.x, Touch.y) != (x2, y2):
                    Touch.x, Touch.y = x2, y2
                    return
                _sim_hold = None
            Touch.down = False
            _sim_idle = 0
            return
        # 指を離してから何度か update されるまでは触らない（離すのを待つ処理に次のタップを食われないように）
        _sim_idle += 1
        if _sim_idle < 3:
            return
        shots = os.getenv("M5K_SHOTS")
        if shots:
            global _shot_n
            _shot_n += 1
            snapshot("%s/shot%02d.pgm" % (shots, _shot_n))
        if _sim_taps and not isinstance(_sim_taps[0], tuple):
            global _sim_until
            if _sim_until is None:
                _sim_until = time.time() + _sim_taps[0]
            if time.time() < _sim_until:
                return
            _sim_taps.pop(0)
            _sim_until = None
        if _sim_taps:
            t = _sim_taps.pop(0)
            Touch.x, Touch.y = t[0], t[1]
            if len(t) > 2:
                _sim_hold = (time.time() + t[2], t[3], t[4])
            Touch.presses += 1
            Touch.down = True
        else:
            raise SystemExit("M5K_SIM: no more taps")
        return
    _check_orientation()
    drop = _asleep()
    while _keys_fd is not None:
        ev = kindle.ev_read(_keys_fd, 0)
        if ev is None:
            break
        t, c, v = ev
        if t == EV_KEY and c == KEY_POWER:
            _power_key(v)
        elif not drop and t == EV_KEY and v == 1 and _key(c) is not None:
            _key(c)._pressed = True
    while True:
        ev = kindle.ev_read(_touch_fd, 0)
        if ev is None:
            break
        if drop:
            continue
        t, c, v = ev
        _touch_at = time.ticks_ms()
        if t == EV_SYN and c == 3:  # SYN_DROPPED: 取りこぼした。「離れた」も捨てられたかもしれない
            _raw_down = _touch_key and _ev_key(_touch_fd)
            _set_touch()
        elif t == EV_ABS and c == ABS_MT_POSITION_X:
            _raw_x = v
        elif t == EV_ABS and c == ABS_MT_POSITION_Y:
            _raw_y = v
        elif t == EV_ABS and c == ABS_MT_TRACKING_ID:
            _raw_down = v >= 0
        elif t == EV_KEY and c == BTN_TOUCH:
            _raw_down = v == 1
            _touch_key = True
        elif t == EV_SYN:
            _set_touch()
    # 触れたままと思っているのに静かなら、確かめる（BTN_TOUCH を出す機種だけ）
    if _raw_down and _touch_key and time.ticks_diff(time.ticks_ms(), _touch_at) > 200:
        _touch_at = time.ticks_ms()
        if not _ev_key(_touch_fd):
            _raw_down = False
            _set_touch()


def _ev_key(fd):
    """BTN_TOUCH が今押されているか。実行環境が古くて聞けなければ、いまの思い込みのまま"""
    try:
        return kindle.ev_key(fd, BTN_TOUCH)
    except (AttributeError, OSError):
        return _raw_down


def wait_input(ms, step=10):
    """ms まで、入力が来るのを待つ（来たらすぐ戻る）。nap から使う。
    step はタッチを待つ 1 回の長さ（ms）。ボタンはその合間に見るので、長くすると CPU は休めるがボタンの反応が遅れる
    （ランチャーで放っておかれている間は長めにする）。"""
    if SIM or _touch_fd is None:
        time.sleep_ms(ms)
        return
    # タッチを待つ間にボタンも見るため、短く区切って両方を見る
    end_t = time.ticks_add(time.ticks_ms(), ms)
    while time.ticks_diff(end_t, time.ticks_ms()) > 0:
        _check_orientation()  # 待っている間にさかさまにされても、すぐ回す
        ev = kindle.ev_read(_touch_fd, min(step, max(1, time.ticks_diff(end_t, time.ticks_ms()))))
        if ev is not None:
            if _asleep():
                continue  # スリープ中のタッチは捨てて待ち続ける
            _push_back(_touch_fd, ev)
            return
        ev = kindle.ev_read(_keys_fd, 0) if _keys_fd is not None else None
        if ev is not None:
            if _asleep():
                continue
            _push_back(_keys_fd, ev)
            return


def _push_back(fd, ev):
    # 読んでしまった 1 件を処理する（update と同じ扱い）
    global _raw_x, _raw_y, _raw_down
    t, c, v = ev
    if fd == _keys_fd:
        if t == EV_KEY and c == KEY_POWER:
            _power_key(v)
        elif t == EV_KEY and v == 1 and _key(c) is not None:
            _key(c)._pending = True
        return
    if t == EV_ABS and c == ABS_MT_POSITION_X:
        _raw_x = v
    elif t == EV_ABS and c == ABS_MT_POSITION_Y:
        _raw_y = v
    elif t == EV_ABS and c == ABS_MT_TRACKING_ID:
        _raw_down = v >= 0
    elif t == EV_KEY and c == BTN_TOUCH:
        _raw_down = v == 1
    elif t == EV_SYN:
        _set_touch()


def snapshot(path):
    """今のスプライト（Kindle の画面の細かさ）を PGM で書く（試験用）。"""
    w, h, data = _lcd.snapshot()
    with open(path, "wb") as f:
        # カラーの画面（M5K_COLOR=1 の試験も）は RGB なので PPM（P6）、ふだんは PGM（P5）
        f.write(b"P%d %d %d 255\n" % (6 if len(data) == w * h * 3 else 5, w, h))
        f.write(data)
