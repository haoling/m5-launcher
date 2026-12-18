# Kindle のアプリセイバー: スリープ画面にアプリの絵を描く係（appsaver.sh から命令を受ける）。
#
#   micropython appsaver.py <アプリのディレクトリ> <データの置き場> <命令の FIFO> <返事の FIFO>
#
# アプリのディレクトリの saver.py を読み込み、命令ごとに呼ぶ:
#   full  saver.draw(True)   スクリーンセーバーに入ったとき（全体を描く）
#   part  saver.draw(False)  決まった時刻に起きたとき（変わったところだけでよい）
#   quit  終わる
# draw は次に描き直す時刻（UTC の秒）を返す。返事は「ok <その時刻>」か「error <わけ>」。描いて画面の書き換えが
# 終わってから返す（書き換えの途中で眠らせると、絵が中途半端に残る）。
# 画面は 720x960（M5K_LOGICAL）。/sd/... は <データの置き場> に読み替える（アプリと同じ）。
# 時計セイバー（clocksaver.py）と同じ作り。こちらは描く中身をアプリに任せる。
import sys

HERE = __file__.rsplit("/", 1)[0]
APP = sys.argv[1].rstrip("/")
sys.path.insert(0, HERE)
sys.path.insert(1, APP)

import builtins  # noqa: E402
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


def log(msg):
    print("appsaver: [%d] %s" % (time.time(), msg))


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
        with _open("%s/appsaver%02d.pgm" % (out, _shot), "wb") as f:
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


def reply(text):
    with _open(REPLY, "w") as f:
        f.write(text + "\n")


def main():
    M5.begin()
    import saver  # アプリの saver.py

    log("ready %s (screen %dx%d)" % (APP, M5.LOGICAL[0], M5.LOGICAL[1]))
    while True:
        with _open(CMD) as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
        for line in lines:
            cmd = line.split(" ", 1)[0]
            if cmd == "quit":
                reply("ok 0")
                return
            try:
                full = cmd == "full"
                nxt = saver.draw(full)
                if full:
                    clear_margins()
                settle()
                reply("ok %d" % int(nxt or 0))
            except Exception as e:  # noqa: BLE001  描けなくても止まらない（次の命令を待つ）
                sys.print_exception(e)
                reply("error %s" % str(e).replace("\n", " "))


main()
