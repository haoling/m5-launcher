# Kindle で M5Paper 用のアプリ（apps/<id>/main.py）を動かす。
#
#   micropython run_app.py <アプリのディレクトリ> [<データの置き場> [<開くもの>]]
#
# - アプリのディレクトリに移って main.py を実行する（M5Paper と同じく、相対パスはアプリのディレクトリ）
# - /sd/... は <データの置き場>（既定は /mnt/us/m5kindle/sd）に読み替える（進み具合の保存など）
# - <開くもの> を渡すと、アプリにそれを開かせる（リーダー: 本のパス /sd/books/…、マンガ（ほかの配信元のアプリ）: 巻の id）
#
# ランチャー（home.py）は、これを import して setup() と run() で、同じプロセスの中でアプリを次々に動かす。
import builtins
import os
import sys

HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
if not HERE.startswith("/"):
    HERE = (os.getcwd() + "/" + HERE).replace("/./", "/").rstrip("/.")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

SD = "/mnt/us/m5kindle/sd"
_open = builtins.open


def sd(path):
    if isinstance(path, str) and (path == "/sd" or path.startswith("/sd/")):
        return SD + path[3:]
    return path


def _sd_open(path, *a, **k):
    return _open(sd(path), *a, **k)


def setup(sd_root):
    """/sd/... の読み替えを入れる（一度だけ）。"""
    global SD
    SD = sd_root.rstrip("/")
    builtins.open = _sd_open
    os.sd_map = sd  # 同じ場所の os.py（組み込みの os の代わり）が使う
    for p in (SD, SD + "/config"):
        try:
            os.mkdir(p)
        except OSError:
            pass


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


# ファイルサーバーは、Kindle の防火壁（iptables）で 80 番を開けておき、終わったら閉じる
FIREWALL = "iptables %s INPUT -p tcp --dport 80 -j ACCEPT 2>/dev/null"
# アプリを終えても残すモジュール（実行環境のもの）
KEEP = ("M5", "launcher", "launcher.gfx", "launcher.nap", "launcher.core", "launcher.console", "os")


def _forget(app):
    for name in list(sys.modules):
        if name in KEEP:
            continue
        f = getattr(sys.modules[name], "__file__", None)
        if f and f.startswith(app + "/"):
            del sys.modules[name]


CURRENT = "/var/tmp/m5k-app"  # 動いているアプリのディレクトリ（アプリセイバーの「開いたまま眠る」が見る）


def _mark_app(app):
    try:
        with _open(CURRENT, "w") as f:
            f.write(app if app else "")
    except OSError:
        pass


def run(app, open_=None):
    """app（アプリのディレクトリ）の main.py を動かし、終わったら終了コードを返す。

    M5.begin() は呼ぶ側が済ませておく。アプリが launcher.home() や sys.exit() で終わっても、
    例外で落ちても戻る（例外は表示して 1 を返す）。"""
    import launcher
    import M5

    app = app.rstrip("/")
    app_id = app.rsplit("/", 1)[-1]
    if open_ and app_id == "reader":
        # リーダーは、前に開いていた本（reader.json の last）を続きから開く
        def _reader(d):
            d["open"] = True
            d["last"] = open_
            return True

        _json_file(SD + "/config/reader.json", _reader)
    if open_ and app_id == "manga":
        # マンガは、巻の id を渡されたらその巻の画面を開く
        _json_file(SD + "/config/manga.json", lambda d: d.update(open=open_) is None)
    if app_id == "inbox":
        # 送信ページに出す名前（無ければ M5Paper になってしまう）
        _json_file(SD + "/config/inbox.json", lambda d: "name" not in d and d.update(name="Kindle") is None)
    if app_id == "fileserver":
        os.system(FIREWALL % "-I")

    _mark_app(app)
    cwd = os.getcwd()
    sys.path.insert(1, app)
    os.chdir(app)
    launcher._app_dir = app
    code = 0
    try:
        while True:
            try:
                _forget(app)
                src = _open("main.py").read()
                g = {"__name__": "__main__", "__file__": app + "/main.py"}
                exec(compile(src, app + "/main.py", "exec"), g)
                break
            except launcher.Restart:
                continue
    except SystemExit as e:
        code = e.args[0] if e.args and isinstance(e.args[0], int) else 0
        if e.args and not isinstance(e.args[0], int):
            print(e.args[0])
    except Exception as e:  # noqa: BLE001
        sys.print_exception(e)
        code = 1
    finally:
        try:
            M5.Lcd._depth = 0
            M5.Lcd._show()
        except Exception as e:  # noqa: BLE001
            print("flush:", e)
        if app_id == "fileserver":
            os.system(FIREWALL % "-D")
        _mark_app("")
        _forget(app)
        try:
            sys.path.remove(app)
        except ValueError:
            pass
        os.chdir(cwd)
        launcher._app_dir = None
    return code


def main():
    import M5

    app = sys.argv[1].rstrip("/")
    setup(sys.argv[2] if len(sys.argv) > 2 else SD)
    M5.begin()
    try:
        code = run(app, sys.argv[3] if len(sys.argv) > 3 else None)
    finally:
        M5.end()
    sys.exit(code)


if __name__ == "__main__":
    main()
