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
# 記録は microSD の /sd/config/warm.json（{"アプリの id": ["パス", ...]}）。
# microSD は画面と同じ SPI バスなので、ここの関数は画面の書き込み中に呼ばないこと。

import json
import os

LIST = "/sd/config/warm.json"
BUDGET = 1024 * 1024
CHUNK = 32 * 1024

_items = {}  # パス -> (印, bytearray)
_queue = None  # これから読むパスの並び（plan で作る）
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


def want(app_id, paths):
    """アプリ app_id が次に起動するときに使うファイル paths を書いておく（変わったときだけ書く）。"""
    paths = [p for p in paths if p]
    d = _read_list()
    if d.get(app_id) == paths:
        return
    d[app_id] = paths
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
    """app_id が書いたファイルを、これから step() で読むことにする。"""
    global _queue
    _queue = list(_read_list().get(app_id) or []) if app_id else []


def step():
    """少しだけ読む。読むものが無くなったら False。"""
    global _job
    if _job is None:
        if not _queue:
            return False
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


def stop():
    """読んでいる途中のものをやめる（アプリを起動する前に呼ぶ。読み終えたものは残す）。"""
    global _job, _queue
    if _job is not None:
        try:
            _job[3].close()
        except OSError:
            pass
        _job = None
    _queue = None
