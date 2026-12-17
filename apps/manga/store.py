# マンガ: 端末に残すもの（読んだ位置・本ごとの設定・ページ画像のキャッシュ・送れなかったしおり）
#
#   /sd/manga/state.json        本ごとの記録と、全体の設定
#   /sd/manga/b/<id>/NNNN.jpg   ページ画像（幅 1264。見開きは幅 2528 に取り直したもの）
#   /sd/manga/b/<id>/cover.jpg  表紙
#
# 本の記録（state["books"][id]）
#   t 題名、n ページ数、p 読んでいるページ（0 始まり）、h 見開きのどちら側か（0 全体 / 1 右 / 2 左）
#   st "unread" / "reading" / "done"、as 自動同期（既定 True）、fx しおり固定、fp 固定したページ [p, h]
#   at 最後に開いた時刻、dirty サーバへ送れていない、series 巻の一覧のフィード
#   dl ダウンロード済み
import json
import os
import time

ROOT = "/sd/manga"
STATE = ROOT + "/state.json"
CACHE_LIMIT = 300 * 1024 * 1024  # ストリーミングで溜めるページの上限（ダウンロード済みは数えない）

DEFAULTS = {
    "refresh": 6,  # 何ページごとに全面を描き直すか。0 はしない
    "split": True,  # 見開きを右・左に分けて出す
    "grid": True,  # 一覧を表紙のグリッドで出す（False は文字のリスト）
}

_state = None


def _mkdir(p):
    try:
        os.mkdir(p)
    except OSError:
        pass


def load():
    global _state
    if _state is None:
        _mkdir(ROOT)
        _mkdir(ROOT + "/b")
        try:
            with open(STATE) as f:
                _state = json.load(f)
        except (OSError, ValueError):
            _state = {}
        _state.setdefault("books", {})
        _state.setdefault("settings", {})
    return _state


def save():
    # json.dump は細かく何千回も write するので、Kindle の /mnt/us では 4 秒以上かかった。文字列にしてから 1 回で書く
    data = json.dumps(load())
    with open(STATE + ".new", "w") as f:
        f.write(data)
    os.rename(STATE + ".new", STATE)


def setting(key):
    return load()["settings"].get(key, DEFAULTS.get(key))


def set_setting(key, value):
    load()["settings"][key] = value
    save()


def book(bid, create=True):
    books = load()["books"]
    b = books.get(bid)
    if b is None and create:
        b = {"t": "", "n": 0, "p": 0, "h": 0, "st": "unread", "as": True, "fx": False}
        books[bid] = b
    return b


def remember(entry, series=None):
    """一覧で見た巻の題名・ページ数を覚える。"""
    b = book(entry.id)
    b["t"] = entry.title
    if entry.count:
        b["n"] = entry.count
    if entry.cover:
        b["cover"] = entry.cover
    if series:
        b["series"] = series
    return b


def recent(limit=50):
    """最近開いた巻 [(id, 記録), …]（新しい順）。"""
    items = [(k, v) for k, v in load()["books"].items() if v.get("at")]
    items.sort(key=lambda kv: -kv[1]["at"])
    return items[:limit]


def downloaded():
    items = [(k, v) for k, v in load()["books"].items() if v.get("dl")]
    items.sort(key=lambda kv: kv[1].get("t", ""))
    return items


def touch(bid):
    book(bid)["at"] = int(time.time())


# ---------------------------------------------------------------- ファイル


def book_dir(bid):
    d = ROOT + "/b/" + bid
    _mkdir(d)
    return d


def cover_path(bid):
    """表紙の置き場所（ディレクトリは作らない。裏の取得が mkdir -p する）。"""
    return "%s/b/%s/cover.jpg" % (ROOT, bid)


def page_path(bid, n):
    return "%s/b/%s/%04d.jpg" % (ROOT, bid, n)


def exists(p):
    try:
        os.stat(p)
        return True
    except OSError:
        return False


def _du(d):
    total = 0
    try:
        for e in os.ilistdir(d):
            if e[1] == 0x8000:
                try:
                    total += os.stat(d + "/" + e[0])[6]
                except OSError:
                    pass
    except OSError:
        pass
    return total


def remove_dir(d):
    try:
        for e in os.ilistdir(d):
            try:
                os.remove(d + "/" + e[0])
            except OSError:
                pass
        os.rmdir(d)
    except OSError:
        pass


def trim_cache(keep=None):
    """ダウンロードしていない巻のページが上限を超えていたら、古く開いた巻から消す。"""
    books = load()["books"]
    dirs = []
    try:
        for e in os.ilistdir(ROOT + "/b"):
            bid = e[0]
            b = books.get(bid) or {}
            if b.get("dl") or bid == keep:
                continue
            dirs.append((b.get("at", 0), bid, _du(ROOT + "/b/" + bid)))
    except OSError:
        return
    total = sum(d[2] for d in dirs)
    dirs.sort()
    for at, bid, size in dirs:
        if total <= CACHE_LIMIT:
            break
        remove_dir(ROOT + "/b/" + bid)
        total -= size
