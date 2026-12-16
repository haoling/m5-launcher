# Kindle で M5Paper 用のアプリ（apps/<id>/main.py）を動かす。
#
#   micropython run_app.py <アプリのディレクトリ> [<データの置き場>]
#
# - アプリのディレクトリに移って main.py を実行する（M5Paper と同じく、相対パスはアプリのディレクトリ）
# - /sd/... は <データの置き場>（既定は /mnt/us/m5kindle/sd）に読み替える（進み具合の保存など）
# - 終わったら（例外でも）入力と画面を手放す
import builtins
import os
import sys

APP = sys.argv[1].rstrip("/")
SD = (sys.argv[2] if len(sys.argv) > 2 else "/mnt/us/m5kindle/sd").rstrip("/")
HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."


def sd(path):
    if isinstance(path, str) and (path == "/sd" or path.startswith("/sd/")):
        return SD + path[3:]
    return path


_open = builtins.open


def _sd_open(path, *a, **k):
    return _open(sd(path), *a, **k)


builtins.open = _sd_open
os.sd_map = sd  # 同じ場所の os.py（組み込みの os の代わり）が使う

sys.path.insert(0, HERE)
sys.path.insert(1, APP)
os.chdir(APP)

import launcher  # noqa: E402
import M5  # noqa: E402

launcher._app_dir = APP

try:
    os.mkdir(SD)
except OSError:
    pass
try:
    os.mkdir(SD + "/config")
except OSError:
    pass

M5.begin()
code = 0
try:
    while True:
        try:
            src = _open("main.py").read()
            g = {"__name__": "__main__", "__file__": APP + "/main.py"}
            for name in list(sys.modules):
                if name not in ("M5", "launcher", "launcher.gfx", "launcher.nap", "launcher.core", "launcher.console", "os"):
                    if sys.modules[name].__file__.startswith(APP) if hasattr(sys.modules[name], "__file__") else False:
                        del sys.modules[name]
            exec(compile(src, APP + "/main.py", "exec"), g)
            break
        except launcher.Restart:
            continue
except SystemExit as e:
    code = e.args[0] if e.args and isinstance(e.args[0], int) else 0
    if e.args and not isinstance(e.args[0], int):
        print(e.args[0])
finally:
    try:
        M5.Lcd._depth = 0
        M5.Lcd._show()
    except Exception as e:  # noqa: BLE001
        print("flush:", e)
    M5.end()
sys.exit(code)
