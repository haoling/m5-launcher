# リーダー: 設定と、読んでいた位置を microSD に残す
#
# /sd/config/reader.json
#   {"dir": 最後に開いたフォルダ, "last": 最後に開いたファイル, "font": 文字の大きさ,
#    "pos": [[ファイル, 章, 位置], …（新しい順）]}

import json

PATH = "/sd/config/reader.json"
KEEP = 50

_data = None


def load():
    global _data
    if _data is None:
        try:
            with open(PATH) as f:
                _data = json.load(f)
        except (OSError, ValueError):
            _data = {}
        if not isinstance(_data, dict):
            _data = {}
    return _data


def save():
    d = load()
    try:
        try:
            import os

            os.mkdir("/sd/config")
        except OSError:
            pass
        with open(PATH, "w") as f:
            json.dump(d, f)
    except OSError as e:
        print("reader: save failed", e)


def get(key, default=None):
    return load().get(key, default)


def put(key, value):
    load()[key] = value


def position(path):
    for e in load().get("pos", []):
        if e and e[0] == path:
            return e[1], e[2]
    return 0, 0


def set_position(path, sec, off, prev=None, sig=None):
    """読んでいる位置を残す。prev は 1 つ前のページの始まり、sig はそのときの割り方
    （フォントと縦書きか）で、続きから開いたとき、最初に前へ戻るのを速くするのに使う。"""
    pos = [e for e in load().get("pos", []) if e and e[0] != path]
    pos.insert(0, [path, sec, off, prev, sig])
    load()["pos"] = pos[:KEEP]


def prev_page(path):
    """set_position で残した (1 つ前のページの始まり, 割り方)。無ければ (None, None)。"""
    for e in load().get("pos", []):
        if e and e[0] == path:
            return (e[3], e[4]) if len(e) >= 5 else (None, None)
    return None, None
