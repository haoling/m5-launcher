# リーダー: 本文のフォント
#
# 選べるフォントは 2 種類ある。
#   内蔵    ファームに入っている日本語フォント（12 / 16 / 24 ドット）
#   同梱    変換した本（.m5b）に入っている VLW フォント（本で使う字だけ）
# VLW フォントは microSD から読んでメモリに置き、loadFont() に渡す。
# 本文は ui.page_gfx()（キャンバス）に描くので、フォントもそこに設定する。
# microSD と画面は同じ SPI バスなので、描いている途中にファイルから字を読ませないため。
#
# M5GFX は setFont() で別のフォントにすると読み込んだ VLW を手放すので、
# 本文を描く前・測る前には毎回 use() を呼ぶ。

import gc

from launcher import gfx

BUILTIN_SIZES = (12, 16, 24)

_active = None  # いま ui.page_gfx() に設定されているフォント（分からなければ None）


def _g():
    import ui

    return ui.page_gfx()


def invalidate(g=None):
    """ui.page_gfx() の setFont() を直接呼んだ後に呼ぶ。g に描く先を渡すと、それが
    ui.page_gfx() のときだけ忘れる（M5.Lcd に描いても、キャンバスのフォントは変わらない）。"""
    global _active
    if g is None or g is _g():
        _active = None


class Builtin:
    def __init__(self, size):
        self.size = size
        self.key = "builtin:%d" % size
        self.family = "内蔵"
        self.label = "内蔵 %d" % size

    def use(self):
        global _active
        if _active is not self:
            _g().setFont(gfx.font(self.size))
            _active = self

    def height(self):
        return gfx.font_h(gfx.font(self.size))

    def release(self):
        pass


class Vlw:
    def __init__(self, book, index, info):
        self.book = book
        self.index = index
        self.family = info.get("name") or "フォント"
        self.size = info.get("size") or 0
        self.key = "vlw:%s:%d" % (self.family, self.size)
        self.label = "%s %d" % (self.family, self.size)
        self.data = None

    def load(self):
        """フォントを microSD からメモリに読む。読めなければ例外。"""
        if self.data is None:
            gc.collect()
            self.data = self.book.font_data(self.index)

    def use(self):
        global _active
        if _active is not self:
            self.load()
            if not _g().loadFont(self.data):
                raise ValueError("フォントを読み込めませんでした")
            _active = self

    def height(self):
        self.use()
        return _g().fontHeight()

    def release(self):
        global _active
        if self.data is not None:
            # 読み込んだフォントを M5GFX に手放させてから、メモリを返す
            _g().unloadFont()
            _active = None
            self.data = None
            gc.collect()


def options(book):
    """この本で選べるフォント（同梱のものが先、それぞれ小さい順）。

    縦書きの本（.m5b）は、縦書き用に作った同梱フォントだけ（内蔵フォントでは縦書きできない）。
    """
    out = []
    for i, info in enumerate(getattr(book, "fonts", None) or []):
        out.append(Vlw(book, i, info))
    out.sort(key=lambda f: (f.family, f.size))
    if not (out and getattr(book, "writing", "") == "vertical"):
        for size in BUILTIN_SIZES:
            out.append(Builtin(size))
    return out


def pick(opts, key, default_size):
    """前に選んだもの（key）か、それに近いものを選ぶ。"""
    for f in opts:
        if f.key == key:
            return f
    family = None
    if key and key.startswith("vlw:"):
        family = key.split(":")[1]
    elif key and key.startswith("builtin:"):
        family = "内蔵"
        try:
            default_size = int(key.split(":")[1])
        except ValueError:
            pass
    same = [f for f in opts if f.family == family]
    if not same:
        # 同梱フォントがあればそれを、無ければ内蔵を使う
        same = [f for f in opts if f.family != "内蔵"] or opts
        if same[0].family != "内蔵":
            same = [f for f in same if f.family == same[0].family]
    return min(same, key=lambda f: abs(f.size - default_size))


def step(opts, cur, d):
    """同じ種類で 1 段大きい（d=1）/ 小さい（d=-1）フォント。無ければ None。"""
    same = [f for f in opts if f.family == cur.family]
    same.sort(key=lambda f: f.size)
    i = same.index(cur) + d
    return same[i] if 0 <= i < len(same) else None
