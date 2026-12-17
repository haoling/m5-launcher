# マンガ: 端末に残すもの（読んだ位置・本ごとの設定・ページ画像のキャッシュ・送れなかったしおり）
#
#   /sd/manga/settings.json      全体の設定
#   /sd/manga/index.json         開いたことのある巻などの目録 {id: [最後に開いた時刻, 送れていない, ダウンロード済み]}
#   /sd/manga/b/<id>/book.json   巻ごとの記録（変わった巻だけを書く。めくるたびに書いても小さい）
#   /sd/manga/b/<id>/NNNN.jpg    ページ画像（幅 1264。見開きは幅 2528 に取り直したもの）
#   /sd/manga/b/<id>/cover.jpg   表紙
#
# 巻の記録
#   t 題名、n ページ数、p 読んでいるページ（0 始まり）、h 見開きのどちら側か（0 全体 / 1 右 / 2 左）
#   st "unread" / "reading" / "done"、as 自動同期（既定 True）、fx しおり固定、fp 固定したページ [p, h]
#   at 最後に開いた時刻、dirty サーバへ送れていない、series 巻の一覧のフィード、cover 表紙の href
#   dl ダウンロード済み
# 一覧で見ただけの巻（未読・既定の設定のまま）はファイルに書かない（メモリの中だけ）。
#
# はじめは全部を 1 つの state.json に入れていたが、1 ページめくるたびに丸ごと書き直すと実機で 4.5 秒かかったので分けた。
# 古い state.json があれば、はじめに分けて state.json.old にする。
import json
import os
import time

ROOT = "/sd/manga"
OLD_STATE = ROOT + "/state.json"
SETTINGS = ROOT + "/settings.json"
INDEX = ROOT + "/index.json"
CACHE_LIMIT = 300 * 1024 * 1024  # ストリーミングで溜めるページの上限（ダウンロード済みは数えない）

DEFAULTS = {
    "refresh": 6,  # 何ページごとに全面を描き直すか。0 はしない
    "split": True,  # 見開きを右・左に分けて出す
    "grid": True,  # 一覧を表紙のグリッドで出す（False は文字のリスト）
}

_settings = None
_index = None  # id → [at, dirty, dl]
_books = {}  # 読み込んだ巻の記録
_written = {}  # 巻 → 最後に書いた JSON（変わっていなければ書かない）


def msort(lst, key=None, reverse=False):
    """lst をその場で並べ替える（安定）。MicroPython の list.sort は素朴なクイックソートで、
    もう並んでいる列（サーバの一覧は名前順で来る）だと比べる回数が n^2/2 になり、しかも key を
    比べるたびに呼ぶ。1000 冊で終わらなかった。鍵は先に 1 回ずつ作り、マージソートで並べる。"""
    n = len(lst)
    if n < 2:
        return
    keys = [key(x) for x in lst] if key else list(lst)
    idx = list(range(n))
    tmp = [0] * n
    width = 1
    while width < n:
        for lo in range(0, n, width * 2):
            mid = min(lo + width, n)
            hi = min(lo + width * 2, n)
            i, j, k = lo, mid, lo
            while i < mid and j < hi:
                a, b = keys[idx[i]], keys[idx[j]]
                if (b > a if reverse else b < a):
                    tmp[k] = idx[j]
                    j += 1
                else:
                    tmp[k] = idx[i]
                    i += 1
                k += 1
            while i < mid:
                tmp[k] = idx[i]
                i += 1
                k += 1
            while j < hi:
                tmp[k] = idx[j]
                j += 1
                k += 1
        idx, tmp = tmp, idx
        width *= 2
    lst[:] = [lst[i] for i in idx]


def _mkdir(p):
    try:
        os.mkdir(p)
    except OSError:
        pass


def read_bytes(p):
    """ファイルを丸ごと読む。MicroPython の read() は 256 バイトずつ読んで伸ばし直すので大きいと遅い
    （ページ 1 枚に 0.5 秒かかった）。大きさを先に調べて 1 回で読む。"""
    size = os.stat(p)[6]
    with open(p, "rb") as f:
        return f.read(size)


def _read_json(p, default):
    try:
        return json.loads(read_bytes(p))
    except (OSError, ValueError):
        return default


def _write_json(p, obj):
    data = obj if isinstance(obj, str) else json.dumps(obj)
    with open(p + ".new", "w") as f:
        f.write(data)  # json.dump は細かく何千回も write して遅いので、1 回で書く
    os.rename(p + ".new", p)


def _book_file(bid):
    return "%s/b/%s/book.json" % (ROOT, bid)


def load():
    """はじめに 1 回。設定と目録を読む（古い state.json があれば分ける）。"""
    global _settings, _index
    if _index is not None:
        return
    _mkdir(ROOT)
    _mkdir(ROOT + "/b")
    _settings = _read_json(SETTINGS, {})
    _index = _read_json(INDEX, {})
    if exists(OLD_STATE):
        old = _read_json(OLD_STATE, {})
        _settings.update(old.get("settings") or {})
        for bid, b in (old.get("books") or {}).items():
            _books[bid] = b
        save()
        _write_json(SETTINGS, _settings)
        os.rename(OLD_STATE, OLD_STATE + ".old")


def _trivial(b):
    return not b.get("at") and not b.get("dirty") and not b.get("dl") and b.get("st", "unread") == "unread" \
        and b.get("as", True) and not b.get("fx")


def save():
    """変わった巻の記録だけを書く（目録も変わったときだけ）。"""
    load()
    idx_changed = False
    for bid, b in _books.items():
        data = json.dumps(b)
        if data == _written.get(bid):
            continue
        if bid not in _written and _trivial(b):
            continue  # 一覧で見ただけ
        book_dir(bid)
        _write_json(_book_file(bid), data)
        _written[bid] = data
        ent = [b.get("at", 0), bool(b.get("dirty")), bool(b.get("dl"))]
        if _trivial(b):
            if bid in _index:
                del _index[bid]
                idx_changed = True
        elif _index.get(bid) != ent:
            _index[bid] = ent
            idx_changed = True
    if idx_changed:
        _write_json(INDEX, _index)


def setting(key):
    load()
    return _settings.get(key, DEFAULTS.get(key))


def set_setting(key, value):
    load()
    _settings[key] = value
    _write_json(SETTINGS, _settings)


def book(bid, create=True):
    b = _books.get(bid)
    if b is None:
        p = _book_file(bid)
        b = _read_json(p, None) if exists(p) else None
        if b is not None:
            _written[bid] = json.dumps(b)
        elif create:
            b = {"t": "", "n": 0, "p": 0, "h": 0, "st": "unread", "as": True, "fx": False}
        else:
            return None
        _books[bid] = b
    return b


def remember(entry, series=None):
    """一覧で見た巻の題名・ページ数を覚える（メモリの中。開いたり状態が変わったりしたら書かれる）。"""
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
    load()
    ids = [(v[0], k) for k, v in _index.items() if v[0]]
    msort(ids, reverse=True)
    return [(k, book(k)) for _, k in ids[:limit]]


def dirty_ids():
    """サーバへ送れていない巻。"""
    load()
    return [k for k, v in _index.items() if v[1]]


def downloaded():
    load()
    items = [(k, book(k)) for k, v in _index.items() if v[2]]
    msort(items, key=lambda kv: kv[1].get("t", ""))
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
            if e[1] == 0x8000 and _is_page(e[0]):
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


def _is_page(name):
    return name[:4].isdigit()


def _remove_pages(d):
    try:
        for e in os.ilistdir(d):
            if _is_page(e[0]):
                try:
                    os.remove(d + "/" + e[0])
                except OSError:
                    pass
    except OSError:
        pass


def trim_cache(keep=None):
    """ダウンロードしていない巻のページが上限を超えていたら、古く開いた巻から消す。"""
    load()
    dirs = []
    try:
        for e in os.ilistdir(ROOT + "/b"):
            bid = e[0]
            ent = _index.get(bid) or [0, False, False]
            if ent[2] or bid == keep:
                continue
            dirs.append((ent[0], bid, _du(ROOT + "/b/" + bid)))
    except OSError:
        return
    total = sum(d[2] for d in dirs)
    msort(dirs)
    for at, bid, size in dirs:
        if total <= CACHE_LIMIT:
            break
        _remove_pages(ROOT + "/b/" + bid)  # 記録（book.json）と表紙は残す
        total -= size
