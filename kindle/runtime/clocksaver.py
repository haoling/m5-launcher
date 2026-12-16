# Kindle の時計セイバー: スリープ画面に M5Paper の時計（apps/clock の clock_face）を描く係。
#
#   micropython clocksaver.py <時計アプリのディレクトリ> <データの置き場> <命令の FIFO> <返事の FIFO>
#
# clocksaver.sh（powerd のイベントを待ち、自分で眠らせる係）から、命令を 1 行ずつ受け取って描く。
# 描くたびに字体や画像を読み直さないよう、ずっと動いたままにする。
#   full  画面全体を描く（スクリーンセーバーに入ったとき）
#   part  前の絵から変わったところだけ描き直す（日付が変わった・設定が変わったときは全体）
#   toast <文字>  画面の下に短い知らせを出す（オン・オフにしたとき）
#   quit  終わる
# 返事は「ok <次に描き直す時刻（UTC の秒）>」か「error <わけ>」。描き終わり、画面の書き換えが終わってから返す
# （書き換えの途中で眠らせると、絵が中途半端に残る）。
#
# 画面は Oasis の比率に合わせて 720x960（縦向き）として描く（M5K_LOGICAL、clock_layouts.set_screen）。
# 字体は Kindle の細かさで作ったもの（<ROOT>/fonts/clock/、tools/make_clock_fonts.py --scale 1.75）があれば使う。
# 設定は <データの置き場>/config/clock.json、配置は clock_layouts.json（M5Paper と同じ形。無ければ内蔵の配置を
# この画面に合わせて書き出す）。背景画像は /sd/clock/ に、720x960（横向きなら 960x720）で置く。
import sys

# 同じ場所の os.py（/sd/... を読み替える）を組み込みの os より先に読ませるので、os より前に path を足す。
# このファイルは絶対パスで起動すること（clocksaver.sh）
HERE = __file__.rsplit("/", 1)[0]
ROOT = HERE.rsplit("/", 1)[0]
APP = sys.argv[1].rstrip("/")
sys.path.insert(0, HERE)
sys.path.insert(1, APP)

import builtins  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402

SD = sys.argv[2].rstrip("/")
CMD = sys.argv[3]
REPLY = sys.argv[4]


def sd(path):
    if isinstance(path, str) and (path == "/sd" or path.startswith("/sd/")):
        return SD + path[3:]
    return path


_open = builtins.open


def _sd_open(path, *a, **k):
    return _open(sd(path), *a, **k)


builtins.open = _sd_open
os.sd_map = sd
os.chdir(APP)

import kindle  # noqa: E402
import launcher  # noqa: E402
import M5  # noqa: E402

launcher._app_dir = APP

import clock_conf as C  # noqa: E402
import clock_layouts as L  # noqa: E402
import clock_face as face  # noqa: E402

L.set_screen(M5.LOGICAL[0], M5.LOGICAL[1])

# Kindle の細かさで作った時計の字体
FONTS = ROOT + "/fonts/clock"
try:
    with _open(FONTS + "/fonts.json") as f:
        scale = float(json.load(f).get("scale", 1))
    face.FONT_DIR = FONTS
    face.FONT_SCALE = scale
    M5.FONT_SCALE = scale
except (OSError, ValueError) as e:
    print("clocksaver: no Kindle fonts, use the app's:", e)

for d in (SD, SD + "/config", SD + "/clock"):
    try:
        os.mkdir(d)
    except OSError:
        pass


def log(msg):
    print("clocksaver: [%d] %s" % (time.time(), msg))


def window(cfg):
    """今回描く時間の範囲 (始まり, 終わり)（UTC の秒。apps/clock/main.py の window と同じ）。"""
    off = C.utc_offset()
    now = time.time() + off
    start = now - now % 60
    iv = cfg["interval"] * 60
    end = start - start % iv + iv
    return start - off, end - off


def load_image(cfg):
    path = cfg.get("background")
    if not path:
        return None
    try:
        os.stat(path)
    except OSError as e:
        log("background %s: %s" % (path, e))
        return None
    return path


_shot = 0


def settle():
    """画面の書き換えが終わるまで待つ。試験（M5K_SIM=1）では、M5K_SHOTS に画面を PGM で書く。"""
    global _shot
    if not M5.SIM:
        kindle.fb_wait()
        return
    out = os.getenv("M5K_SHOTS")
    if out:
        import _lcd

        w, h, data = _lcd.snapshot()
        with _open("%s/saver%02d.pgm" % (out, _shot), "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (w, h))
            f.write(data)
        _shot += 1


def clear_margins():
    """論理座標の画面（720x960 なら 1260x1680）の外の、左右の数ドットを白くする（Kindle の絵が残らないように）。"""
    if M5.SIM:
        return
    w, h = kindle.fb_open()
    out_w = M5.LOGICAL[0] * h // M5.LOGICAL[1]
    side = (w - out_w) // 2
    if side <= 0:
        return
    white = bytes([255]) * (side * h)
    kindle.fb_blit(white, side, h, 0, 0)
    kindle.fb_blit(white, side, h, w - side, 0)
    kindle.fb_refresh(0, 0, side, h, "gc16")
    kindle.fb_refresh(w - side, 0, side, h, "gc16")


def _fb_geom():
    w, h = kindle.fb_open()
    try:
        with _open("/sys/class/graphics/fb0/stride") as f:
            stride = int(f.read())
    except (OSError, ValueError):
        stride = w
    return w, h, stride


def _save_rows(frac):
    """画面（/dev/fb0）の、高さの frac から下の行をそのまま読んでおく。"""
    w, h, stride = _fb_geom()
    y0 = max(0, int(h * frac) - 4)
    with _open("/dev/fb0", "rb") as f:
        f.seek(y0 * stride)
        data = f.read((h - y0) * stride)
    return y0, data


def _restore_rows(saved):
    y0, data = saved
    w, h, stride = _fb_geom()
    with _open("/dev/fb0", "r+b") as f:
        f.seek(y0 * stride)
        f.write(data)
    kindle.fb_refresh(0, y0, w, h - y0, "gc16")
    kindle.fb_wait()


class Saver:
    def __init__(self):
        self.prev = None  # 前に描いた Frame
        self.key = None  # 前に描いたときの設定（変わったら全体を描く）

    def draw(self, full):
        cfg = C.load()
        if L.resolve(cfg, log):
            C.save(cfg)
        face.layout(cfg["layout"])  # 壊れていれば LayoutError
        image = load_image(cfg)
        face.load_fonts(cfg)
        start, end = window(cfg)
        f = face.Frame(cfg, start, end, False)
        key = (repr(sorted(cfg.items())), f.sig)  # dict の並びは毎回同じとは限らないので並べて比べる
        prev = self.prev
        if full or prev is None or key != self.key or f.day != prev.day:
            face.render(cfg, start, end, image, False, "quality", frame=f)
            clear_margins()
            how = "full"
        else:
            # 毎時 0 分は、変わるところをきれいなモードで書き換えて残像を消す
            clean = C.local(start)[4] == 0
            face.update(cfg, prev, f, image, False, "quality" if clean else "text")
            how = "part"
        settle()
        self.prev = f
        self.key = key
        log("drew %s %d-%d" % (how, start, end))
        return end

    def toast(self, text):
        """画面の下に text を 2.5 秒出して、元の絵に戻す（本棚の上に出すので、Kindle は描き直してくれない）。"""
        lcd = M5.Lcd
        lcd.setRotation(0)
        W, H = lcd.width(), lcd.height()
        saved = None
        if not M5.SIM:
            try:
                saved = _save_rows((H - 90) / H)
            except OSError as e:
                log("toast: %s" % e)
        lcd.startWrite()
        lcd.fillRect(0, H - 90, W, 90, 0x000000)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0xFFFFFF, 0x000000)
        lcd.drawCenterString(text, W // 2, H - 60)
        lcd.endWrite()
        settle()
        if saved:
            time.sleep(2.5)
            _restore_rows(saved)
        self.prev = None  # 時計の絵の一部を上書きしたので、次は全体を描く


def reply(text):
    with _open(REPLY, "w") as f:
        f.write(text + "\n")


def main():
    M5.begin()
    saver = Saver()
    log("ready (screen %dx%d, font scale %s)" % (M5.LOGICAL[0], M5.LOGICAL[1], M5.FONT_SCALE))
    while True:
        with _open(CMD) as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        for line in lines:
            cmd, _, arg = line.partition(" ")
            if cmd == "quit":
                reply("ok 0")
                return
            try:
                if cmd == "toast":
                    saver.toast(arg)
                    reply("ok 0")
                else:
                    reply("ok %d" % saver.draw(cmd == "full"))
            except Exception as e:  # noqa: BLE001  描けなくても止まらない（次の命令を待つ）
                sys.print_exception(e)
                saver.prev = None
                reply("error %s" % str(e).replace("\n", " "))


main()
