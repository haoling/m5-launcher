# m5-launcher: 起動を速くするための置き場（PSRAM）
#
# アプリが「次に起動するときに使うファイル」（フォント・縮小した背景など）を want() で書いておくと、
# ランチャーはページを出して触られるのを待っている間に、そのファイルを少しずつメモリに読んでおく
# （step()。1 回に CHUNK バイトずつなので、触ったときの反応はほとんど遅れない）。
# アプリは get() で、読んであればその中身（bytearray）を受け取り、microSD を読まずに済む。
#
# アプリはランチャーと同じ MicroPython の中で動き（アプリを起動しても再起動しない）、時計セイバーモードで
# アプリから時計へ移るときも再起動しないので、ランチャーで読んだものはそのまま使える。
# 再起動（ランチャーへ戻る・電源を入れ直す）で消える。
#
# 置くのは時計セイバーモードのアプリ（core.saver()）が書いたものだけ。合わせて BUDGET バイトまで。
# 置いたものはアプリを起動しても手放さない（その分、アプリが使えるメモリが減る）。
#
# アプリは、起動してすぐ import するモジュールも書いておける（modules）。ランチャーは待ち時間にそれも
# import しておき、アプリの import は sys.modules から返るだけになる。ほかのアプリを起動しても手放さない
# （アプリから時計セイバーへ移るときにも使えるように）ので、モジュールの名前はほかのアプリとぶつからない
# ものにすること（時計は clock_ で始める）。import したときに画面や microSD を触るモジュールは書かない。
#
# さらに、import したモジュールの関数を、待ち時間に一度だけ呼んでもらえる（prepare。「モジュール名.関数名」、
# 引数はアプリのフォルダ）。時計はこれで設定や配置のファイルを読んでおく。
#
# 記録は microSD の /sd/config/warm.json（{"アプリの id": {"files": [パス, ...], "modules": [名前, ...],
# "dir": アプリのフォルダ, "prepare": "モジュール名.関数名"}}）。
# microSD は画面と同じ SPI バスなので、ここの関数は画面の書き込み中に呼ばないこと。

import json
import os
import sys

LIST = "/sd/config/warm.json"
BUDGET = 1024 * 1024
CHUNK = 32 * 1024

_items = {}  # パス -> (印, bytearray)
_queue = None  # これから読むパスの並び（plan で作る）
_mods = None  # これから import するモジュールの並び（plan で作る）
_dir = None  # そのアプリのフォルダ（import のときだけ sys.path に足す）
_prepare = None  # 待ち時間に一度呼ぶ関数（"モジュール名.関数名"）
_job = None  # 読んでいる途中 [パス, 印, bytearray, ファイル, 読んだバイト数]


def _sig(path):
    """ファイルの印（大きさ, 更新時刻）。無ければ None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st[6], st[8]


def used():
    return sum(len(b) for s, b in _items.values())


def get(path):
    """path の中身を読んであれば、その bytearray（ファイルが変わっていれば None）。

    返した bytearray は書き換えないこと（ほかでも使う）。
    """
    it = _items.get(path)
    if it is None:
        return None
    if _sig(path) != it[0]:
        del _items[path]
        return None
    return it[1]


def _read_list():
    try:
        with open(LIST) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _entry(d, app_id):
    e = d.get(app_id) if app_id else None
    if isinstance(e, list):  # 古い形（パスの並びだけ）
        return {"files": e}
    return e if isinstance(e, dict) else {}


def want(app_id, paths, modules=(), app_dir=None, prepare=None):
    """アプリ app_id が次に起動するときに使うファイル paths と、import するモジュール modules を
    書いておく（変わったときだけ書く）。app_dir はモジュールを探すフォルダ（アプリのフォルダ）。"""
    e = {"files": [p for p in paths if p]}
    if modules and app_dir:
        e["modules"] = list(modules)
        e["dir"] = app_dir
        if prepare:
            e["prepare"] = prepare
    d = _read_list()
    if d.get(app_id) == e:
        return
    d[app_id] = e
    try:
        os.mkdir("/sd/config")
    except OSError:
        pass
    try:
        with open(LIST, "w") as f:
            json.dump(d, f)
    except OSError as e:
        print("warm: save", e)


def plan(app_id):
    """app_id が書いたファイルとモジュールを、これから step() で読むことにする。"""
    global _queue, _mods, _dir, _prepare
    e = _entry(_read_list(), app_id)
    _queue = list(e.get("files") or [])
    _mods = [m for m in (e.get("modules") or []) if m not in sys.modules]
    _dir = e.get("dir")
    _prepare = e.get("prepare") if _dir else None


def step():
    """少しだけ読む。読むものが無くなったら False。"""
    global _job
    if _job is None:
        if not _queue:
            return _import_one() or _call_prepare()
        path = _queue.pop(0)
        sig = _sig(path)
        if sig is None or (path in _items and _items[path][0] == sig):
            return True
        _items.pop(path, None)
        if used() + sig[0] > BUDGET:
            print("warm: skip", path, sig[0], "B (budget)")
            return True
        try:
            buf = bytearray(sig[0])
            f = open(path, "rb")
        except (OSError, MemoryError) as e:
            print("warm:", path, e)
            return True
        _job = [path, sig, buf, f, 0]
        return True
    path, sig, buf, f, pos = _job
    try:
        n = f.readinto(memoryview(buf)[pos:pos + CHUNK])
    except OSError as e:
        print("warm:", path, e)
        n = 0
    pos += n or 0
    if not n or pos >= len(buf):
        f.close()
        _job = None
        if pos == len(buf):
            _items[path] = (sig, buf)
            print("warm: loaded", path, len(buf), "B")
        return True
    _job[4] = pos
    return True


def _import_one():
    """モジュールを 1 つ import する。もう無ければ False。"""
    if not _mods or not _dir:
        return False
    name = _mods.pop(0)
    if name in sys.modules:
        return True
    import time

    t = time.ticks_ms()
    sys.path.insert(0, _dir)
    try:
        __import__(name)
        print("warm: imported", name, time.ticks_diff(time.ticks_ms(), t), "ms")
    except Exception as e:  # noqa: BLE001  読めなければアプリが自分で import する
        print("warm: import", name, repr(e))
        sys.modules.pop(name, None)
    finally:
        try:
            sys.path.remove(_dir)
        except ValueError:
            pass
    return True


def _call_prepare():
    """prepare の関数を一度だけ呼ぶ。呼ぶものが無ければ False。"""
    global _prepare
    spec, _prepare = _prepare, None
    if not spec or "." not in spec:
        return False
    mod, name = spec.rsplit(".", 1)
    m = sys.modules.get(mod)
    fn = getattr(m, name, None) if m is not None else None
    if fn is None:
        return False
    try:
        fn(_dir)
    except Exception as e:  # noqa: BLE001  失敗しても、アプリが起動したときに自分で読む
        print("warm: prepare", spec, repr(e))
    return True


def stop():
    """読んでいる途中のものをやめる（アプリを起動する前に呼ぶ。読み終えたものは残す）。"""
    global _job, _queue, _mods, _prepare
    _mods = None
    _prepare = None
    if _job is not None:
        try:
            _job[3].close()
        except OSError:
            pass
        _job = None
    _queue = None
