# Kindle で M5Paper 用のアプリ（apps/<id>/main.py）を動かす。
#
#   micropython run_app.py <アプリのディレクトリ> [<データの置き場> [<開くもの>]]
#
# - アプリのディレクトリに移って main.py を実行する（M5Paper と同じく、相対パスはアプリのディレクトリ）
# - /sd/... は <データの置き場>（既定は /mnt/us/m5kindle/sd）に読み替える（進み具合の保存など）
# - <開くもの> を渡すと、アプリにそれを開かせる（リーダー: 本のパス /sd/books/…、マンガ: 巻の id）
# - 終わったら（例外でも）入力と画面を手放し、本棚の本（kbooks）を並べ直す
import builtins
import os
import sys

APP = sys.argv[1].rstrip("/")
SD = (sys.argv[2] if len(sys.argv) > 2 else "/mnt/us/m5kindle/sd").rstrip("/")
OPEN = sys.argv[3] if len(sys.argv) > 3 else None
HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
if not HERE.startswith("/"):
    HERE = (os.getcwd() + "/" + HERE).replace("/./", "/").rstrip("/.")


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

APP_ID = APP.rsplit("/", 1)[-1]


def _json_file(path, update):
    import json

    try:
        with _open(path) as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if update(d):
        with _open(path + ".new", "w") as f:
            json.dump(d, f)
        os.rename(path + ".new", path)


if OPEN and APP_ID == "reader":
    # リーダーは、前に開いていた本（reader.json の last）を続きから開く
    def _reader(d):
        d["open"] = True
        d["last"] = OPEN
        return True

    _json_file(SD + "/config/reader.json", _reader)
if OPEN and APP_ID == "manga":
    # マンガは、本棚の巻（m5km_<id>.sh）から開かれたら、その巻の画面を開く
    _json_file(SD + "/config/manga.json", lambda d: d.update(open=OPEN) is None)
if APP_ID == "inbox":
    # 送信ページに出す名前（無ければ M5Paper になってしまう）
    _json_file(SD + "/config/inbox.json", lambda d: "name" not in d and d.update(name="Kindle") is None)

# ファイルサーバーは、Kindle の防火壁（iptables）で 80 番を開けておき、終わったら閉じる
FIREWALL = "iptables %s INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null"
if APP_ID == "fileserver":
    os.system(FIREWALL % "-I")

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
    if APP_ID == "fileserver":
        os.system(FIREWALL % "-D")
    try:
        import kbooks

        kbooks.update(HERE.rsplit("/", 1)[0] if "/" in HERE else "..", SD)
    except Exception as e:  # noqa: BLE001
        print("kbooks:", e)
sys.exit(code)
