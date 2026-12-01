# リーダー: ファイルを開いて「本」にする
#
# 本は「章」（section）の並びで、章ごとに本文（UTF-8 の bytes）を返す。
#   テキスト  章は 1 つ（ファイル全体）
#   EPUB      spine の 1 項目が 1 章
#   PDF       1 ページが 1 章
#   .m5b      変換ページで作った本（章は変換したときのまま。分けた本は .m5b1, .m5b2 … を続けて読む）
# 本文の中の \x01 参照 \x02 は画像のページ、\x0c は改ページ。
# 本は次のものを持つ: kind, title, count, rtl, section(i), image(ref), close()

import markup
import textenc

TEXT_EXTS = ("txt", "text", "md", "log", "csv", "json", "py", "ini")
BOOK_EXTS = TEXT_EXTS + ("epub", "pdf", "m5b")


def ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def is_book_name(name):
    return ext(name) in BOOK_EXTS


def open_book(path):
    e = ext(path)
    if e == "epub":
        import epub

        return epub.EpubBook(path)
    if e == "m5b":
        import m5book

        return m5book.open_book(path)
    if e == "pdf":
        import pdf

        return pdf.PdfBook(path)
    return TextBook(path)


def _strip_between(data, start, end, limit):
    """start〜end（limit バイト以内、改行を含まない）を取り除く。"""
    if start not in data:
        return data
    out = []
    i = 0
    while True:
        j = data.find(start, i)
        if j < 0:
            out.append(data[i:])
            break
        k = data.find(end, j + len(start), j + limit)
        if k < 0 or b"\n" in data[j:k]:
            out.append(data[i : j + len(start)])
            i = j + len(start)
            continue
        out.append(data[i:j])
        i = k + len(end)
    return b"".join(out)


# 青空文庫の改ページの注記（ただ消さずに改ページにする）
_AOZORA_BREAKS = ("［＃改ページ］", "［＃改丁］", "［＃改見開き］", "［＃改段］")


def _strip_notes_block(data):
    """冒頭の「【テキスト中に現れる記号について】」の説明（----- の行で囲まれた所）を外す。"""
    head = data[:8192]
    if "記号について".encode() not in head:
        return data
    a = head.find(b"\n-----")
    if a < 0:
        return data
    b = data.find(b"\n-----", a + 6, a + 8192)
    if b < 0:
        return data
    e = data.find(b"\n", b + 6)
    return data[: a + 1] + (data[e + 1 :] if e >= 0 else b"")


def _strip_bar_ruby(data):
    """小説投稿サイトの書き方の、半角 | で始まるルビ（|漢字《かんじ》）の | を外す。
    すぐ後ろ（改行・| をはさまず 150 バイト以内）に《 が無い | は、本文の字として残す。"""
    if b"|" not in data:
        return data
    rs = "《".encode()
    out = []
    i = 0
    while True:
        j = data.find(b"|", i)
        if j < 0:
            out.append(data[i:])
            break
        k = data.find(rs, j + 1, j + 151)
        if k > j + 1 and b"\n" not in data[j + 1 : k] and b"|" not in data[j + 1 : k]:
            out.append(data[i:j])
            i = j + 1
        else:
            out.append(data[i : j + 1])
            i = j + 1
    return b"".join(out)


def aozora(data):
    """青空文庫の書式を、読むのに邪魔にならない形にする。

    ルビ《》・ルビの始まり｜・注記［＃…］は外し、改ページの注記は改ページ（\\x0c）にする。
    半角 | で始まるルビ（|漢字《かんじ》）の | も外す。
    冒頭の記号の説明も外す。
    """
    data = _strip_notes_block(data)
    for note in _AOZORA_BREAKS:
        note = note.encode()
        if note in data:
            data = data.replace(note, markup.PAGE_BREAK)
    data = _strip_bar_ruby(data)
    data = _strip_between(data, "《".encode(), "》".encode(), 120)
    data = _strip_between(data, "［＃".encode(), "］".encode(), 300)
    if "｜".encode() in data:
        data = data.replace("｜".encode(), b"")
    return data


class TextBook:
    kind = "text"
    rtl = False
    count = 1

    def __init__(self, path):
        self.title = path.rsplit("/", 1)[-1]
        with open(path, "rb") as f:
            raw = f.read()
        data, self.encoding = textenc.to_utf8(raw)
        raw = None
        data = bytes(data)
        if b"\r" in data:
            data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        for c in (markup.IMG_START, markup.IMG_END):
            if c in data:
                data = data.replace(c, b"")
        if ext(path) in ("txt", "text"):
            data = aozora(data)
        self.data = data

    def section(self, i):
        return self.data

    def image(self, ref):
        raise ValueError("画像はありません")

    def close(self):
        self.data = None
