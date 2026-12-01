# リーダー: 目次
#
# 目次の 1 項目は (深さ, 見出し, 章, 位置)。章は本の章の番号、位置はその章の本文（bytes）の
# 中のバイト位置（行の頭）で、そこへ飛ぶ。深さは 0 から（字下げして出す）。
#
# 目次の作り方（上から順に、見つかったものを使う）
#   本が toc() を持つ（EPUB の目次ファイル、青空文庫の見出しの注記）  → それ
#   章が 2 つ以上                    → 章ごとに 1 項目（見出しは章の頭の行。PDF から作った本はページ番号も）
#   章が 1 つ                        → 改ページ（\x0c）ごとに 1 項目、無ければ「第一章」「プロローグ」のような行
# 端末で直接開いた PDF は、ページの文字を取り出すのが重いので作らない（ページ番号で飛ぶ）。

MAX = 1000  # 項目の数の上限（メモリと、作る時間のため）
HEAD = 600  # 章の頭の行を探すのに読むバイト数

_ZSP = "　".encode()

# 「第〇章」のような見出しの行（章が 1 つの本で、改ページも見出しの注記も無いとき）
_NUMS = "0123456789０１２３４５６７８９一二三四五六七八九十百千〇零壱弐参"
_UNITS = "章話部節回幕編巻"
_WORDS = ("プロローグ", "エピローグ", "序章", "終章", "幕間", "間章", "あとがき", "まえがき", "はじめに", "おわりに")
_DAI = "第".encode()
_NUMS_B = tuple(c.encode() for c in _NUMS)
_UNITS_B = tuple(c.encode() for c in _UNITS)
_WORDS_B = tuple(w.encode() for w in _WORDS)


def _decode(b):
    # 途中で切った UTF-8 の、終わりの欠けた字を落とす
    k = len(b) - 1
    while k >= 0 and k > len(b) - 4 and b[k] & 0xC0 == 0x80:
        k -= 1
    if k >= 0 and b[k] >= 0xC0:
        need = 2 if b[k] < 0xE0 else 3 if b[k] < 0xF0 else 4
        if len(b) - k < need:
            b = b[:k]
    try:
        return b.decode()
    except UnicodeError:
        return "".join(chr(c) if c < 0x80 else "?" for c in b)


def _strip(b):
    """行の前後の空白（全角も）を外す。"""
    while True:
        s = b.strip(b" \t\r")
        if s.startswith(_ZSP):
            s = s[3:]
        elif s.endswith(_ZSP):
            s = s[:-3]
        if s == b:
            return s
        b = s


def plain(b):
    """本文の bytes から、見出しに使う文字だけにする（画像の印・ふりがなの読みを外す）。"""
    if b"\x01" in b:
        out = []
        i = 0
        while True:
            a = b.find(b"\x01", i)
            if a < 0:
                out.append(b[i:])
                break
            out.append(b[i:a])
            e = b.find(b"\x02", a)
            if e < 0:
                break
            i = e + 1
        b = b"".join(out)
    if b"\x04" in b:
        out = []
        i = 0
        while True:
            r = b.find(b"\x04", i)
            if r < 0:
                out.append(b[i:])
                break
            out.append(b[i:r])
            e = b.find(b"\x05", r)
            if e < 0:
                break
            i = e + 1
        b = b"".join(out)
    for c in (b"\x03", b"\x05", b"\x0c"):
        if c in b:
            b = b.replace(c, b"")
    return b


def first_line(b, i=0, limit=HEAD):
    """b の i から limit バイトの中で、最初の字のある行（見出しにする文字）。
    無ければ、画像があれば「（画像）」、なければ None。"""
    end = min(len(b), i + limit)
    seg = b[i:end]
    j = 0
    n = len(seg)
    while j < n:
        e = seg.find(b"\n", j)
        if e < 0:
            e = n
        t = _strip(plain(seg[j:e]))
        if t:
            return _decode(t)
        j = e + 1
    if b"\x01" in seg:
        return "（画像）"
    return None


def _line_start(b, i):
    return b.rfind(b"\n", 0, i) + 1


def _is_heading(t):
    """「第一章」「第12話 …」「プロローグ」のような行か（行の前後の空白は外したもの）。"""
    if t.startswith(_DAI):
        k = 3
        digits = 0
        while k < len(t):
            c = t[k : k + 1] if t[k] < 0x80 else t[k : k + 3]
            if c in _NUMS_B:
                k += len(c)
                digits += 1
                continue
            return digits > 0 and c in _UNITS_B
        return False
    for w in _WORDS_B:
        if t.startswith(w):
            return True
    return False


def _from_lines(b, md):
    """章が 1 つの本の、見出しらしい行（md なら Markdown の # の行）。"""
    out = []
    i = 0
    n = len(b)
    while i < n and len(out) < MAX:
        e = b.find(b"\n", i)
        if e < 0:
            e = n
        if e - i < 160:
            t = _strip(b[i:e])
            if md:
                if t.startswith(b"#"):
                    k = 0
                    while k < len(t) and t[k] == 0x23:
                        k += 1
                    title = _strip(t[k:])
                    if title and k <= 6 and t[k : k + 1] == b" ":
                        out.append((k - 1, _decode(plain(title)), 0, i))
            elif t and _is_heading(plain(t)):
                out.append((0, _decode(plain(t)), 0, i))
        i = e + 1
    return out


def _from_breaks(b):
    """章が 1 つの本の、改ページごとの項目。"""
    out = []
    i = 0
    n = len(b)
    while i < n and len(out) < MAX:
        k = i
        while k < n and b[k] in (0x0A, 0x0C, 0x20):
            k += 1
        title = first_line(b, k)
        if title:
            out.append((0, title, 0, _line_start(b, k) if k > i else i))
        j = b.find(b"\x0c", i)
        if j < 0:
            break
        i = j + 1
    return out


def build(book, buf):
    """本の目次を作る。buf(i) は i 番目の章の本文。作れなければ []。"""
    f = getattr(book, "toc", None)
    if f is not None:
        try:
            t = f()
        except Exception as e:  # noqa: BLE001
            print("reader: toc", e)
            t = None
        if t:
            return t[:MAX]
    if book.kind == "pdf":
        return []
    paged = getattr(book, "paged", False)
    if book.count > 1:
        head = getattr(book, "head", None)
        out = []
        for i in range(min(book.count, MAX)):
            try:
                b = head(i, HEAD) if head is not None else buf(i)[:HEAD]
            except Exception as e:  # noqa: BLE001
                print("reader: toc head", i, e)
                b = b""
            title = first_line(b) or "（空）"
            if paged:
                title = "p.%d  %s" % (i + 1, title)
            out.append((0, title, i, 0))
        return out
    b = buf(0)
    out = _from_breaks(b)
    if len(out) >= 2:
        return out
    out = _from_lines(b, getattr(book, "md", False))
    if out and out[0][3] > 0:
        # 最初の見出しより前にも本文があれば、頭を足す
        title = first_line(b)
        if title:
            out.insert(0, (0, title, 0, 0))
    return out if len(out) >= 2 else []


def current(entries, sec, off):
    """今読んでいる所を含む項目の番号（無ければ 0）。"""
    k = 0
    best = None
    for i, e in enumerate(entries):
        p = (e[2], e[3])
        if p <= (sec, off) and (best is None or p >= best):
            k = i
            best = p
    return k
