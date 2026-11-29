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


def set_position(path, sec, off):
    pos = [e for e in load().get("pos", []) if e and e[0] != path]
    pos.insert(0, [path, sec, off])
    load()["pos"] = pos[:KEEP]
