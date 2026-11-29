# リーダー: XML / XHTML の簡単な読み取り（EPUB 用）
#
# きちんとした XML パーサーは重いので、タグを順に拾うだけの読み方をする。
# 本文は UTF-8 の bytes のまま扱う（MicroPython では str の添字が遅いため）。

IMG_START = b"\x01"  # 本文中の画像の印: \x01 画像の参照 \x02
IMG_END = b"\x02"
PAGE_BREAK = b"\x0c"

_ENT = {
    b"amp": b"&",
    b"lt": b"<",
    b"gt": b">",
    b"quot": b'"',
    b"apos": b"'",
    b"nbsp": b" ",
    b"ensp": b" ",
    b"emsp": "　".encode(),
    b"thinsp": b" ",
    b"hellip": "…".encode(),
    b"mdash": "—".encode(),
    b"ndash": "–".encode(),
    b"laquo": "«".encode(),
    b"raquo": "»".encode(),
    b"copy": "©".encode(),
    b"middot": "・".encode(),
    b"rsquo": "’".encode(),
    b"lsquo": "‘".encode(),
    b"rdquo": "”".encode(),
    b"ldquo": "“".encode(),
}

# 前後で改行する要素
_BLOCK = (
    b"p", b"div", b"br", b"h1", b"h2", b"h3", b"h4", b"h5", b"h6", b"li", b"tr",
    b"blockquote", b"section", b"article", b"dt", b"dd", b"hr", b"pre", b"figure",
    b"figcaption", b"table", b"ul", b"ol", b"aside", b"header", b"footer", b"nav",
)
# 中身ごと読み飛ばす要素（ルビの読みも出さない）
_SKIP = (b"head", b"script", b"style", b"rt", b"rp", b"title")


def unescape(s):
    """&amp; などの文字参照を戻す。"""
    if b"&" not in s:
        return s
    out = []
    i = 0
    n = len(s)
    while i < n:
        j = s.find(b"&", i)
        if j < 0:
            out.append(s[i:])
            break
        out.append(s[i:j])
        k = s.find(b";", j, j + 12)
        if k < 0:
            out.append(b"&")
            i = j + 1
            continue
        name = s[j + 1 : k]
        rep = None
        if name[:1] == b"#":
            try:
                if name[1:2] in (b"x", b"X"):
                    cp = int(name[2:], 16)
                else:
                    cp = int(name[1:])
                rep = chr(cp).encode()
            except (ValueError, OverflowError):
                rep = None
        else:
            rep = _ENT.get(name)
        if rep is None:
            out.append(s[j : k + 1])
        else:
            out.append(rep)
        i = k + 1
    return b"".join(out)


# MicroPython では「int in bytes」が使えない版があるので、文字の集まりは tuple で持つ
_WS = (0x20, 0x09, 0x0D, 0x0A)
_NAME_END = _WS + (0x2F, 0x3E)  # 空白 / >
_KEY_END = _WS + (0x3D, 0x2F)  # 空白 = /
_VAL_END = _WS + (0x3E,)
_SKIP_SP = _WS + (0x2F,)
_QUOTES = (0x22, 0x27)


def _tag_name(tag):
    """'<ns:Name attr…' の中身から、名前空間を外した小文字の名前を返す。"""
    n = len(tag)
    e = 0
    while e < n and tag[e] not in _NAME_END:
        e += 1
    name = tag[:e].lower()
    c = name.find(b":")
    return name[c + 1 :] if c >= 0 else name


def attrs(tag):
    """タグの中身から属性を dict（名前空間を外した小文字の名前 → bytes）にする。"""
    out = {}
    n = len(tag)
    i = 0
    while i < n and tag[i] not in _WS:  # タグ名を飛ばす
        i += 1
    while i < n:
        while i < n and tag[i] in _SKIP_SP:
            i += 1
        s = i
        while i < n and tag[i] not in _KEY_END:
            i += 1
        key = tag[s:i].lower()
        while i < n and tag[i] in _WS:
            i += 1
        if i < n and tag[i] == 0x3D:  # '='
            i += 1
            while i < n and tag[i] in _WS:
                i += 1
            if i < n and tag[i] in _QUOTES:
                q = tag[i]
                e = tag.find(bytes([q]), i + 1)
                if e < 0:
                    e = n
                val = tag[i + 1 : e]
                i = e + 1
            else:
                s = i
                while i < n and tag[i] not in _VAL_END:
                    i += 1
                val = tag[s:i]
            c = key.find(b":")
            if c >= 0:
                key = key[c + 1 :]
            if key:
                out[key] = unescape(val)
        elif not key:
            i += 1
    return out


def tags(data, name):
    """data の中の <name …>（名前空間は問わない）の属性を順に返す。"""
    name = name.lower()
    result = []
    i = 0
    while True:
        i = data.find(b"<", i)
        if i < 0:
            break
        e = data.find(b">", i)
        if e < 0:
            break
        t = data[i + 1 : e]
        if _tag_name(t) == name:
            result.append(attrs(t))
        i = e + 1
    return result


def inner_text(data, name):
    """最初の <name>…</name> の中身（タグを外したもの）。無ければ None。"""
    i = 0
    while True:
        i = data.find(b"<", i)
        if i < 0:
            return None
        e = data.find(b">", i)
        if e < 0:
            return None
        if _tag_name(data[i + 1 : e]) == name:
            j = data.find(b"</", e)
            if j < 0:
                return None
            return unescape(data[e + 1 : j]).strip()
        i = e + 1


def _norm_space(s):
    """XHTML の空白（改行やタブを含む）を 1 つの空白にまとめる。"""
    s = s.replace(b"\r", b" ").replace(b"\n", b" ").replace(b"\t", b" ")
    while b"  " in s:
        s = s.replace(b"  ", b" ")
    return s


def html_to_text(data, image_ref=None):
    """XHTML を本文の bytes にする。

    段落などの区切りは改行に、<img> は画像の印（\\x01 参照 \\x02）にする。
    image_ref(src) は画像の src から参照を作る関数（None なら画像は無視する）。
    """
    out = []
    last_nl = True  # 直前が改行か（空行を重ねないため）
    nl_run = 0
    skip = None
    pre = 0
    i = 0
    n = len(data)
    # <body> より前は読まない
    b = data.find(b"<body")
    if b >= 0:
        i = b
    while i < n:
        j = data.find(b"<", i)
        if j < 0:
            j = n
        if j > i and skip is None:
            text = data[i:j]
            if not pre:
                text = _norm_space(text)
                if last_nl:
                    text = text.lstrip(b" ")
            if text:
                text = unescape(text)
                for c in (b"\x01", b"\x02", b"\x0c"):
                    if c in text:
                        text = text.replace(c, b"")
                out.append(text)
                last_nl = text.endswith(b"\n")
                nl_run = 0
        if j >= n:
            break
        if data[j + 1 : j + 4] == b"!--":
            e = data.find(b"-->", j)
            i = n if e < 0 else e + 3
            continue
        e = data.find(b">", j)
        if e < 0:
            break
        tag = data[j + 1 : e]
        i = e + 1
        closing = tag[:1] == b"/"
        name = _tag_name(tag[1:] if closing else tag)
        if skip is not None:
            if closing and name == skip:
                skip = None
            continue
        if name in _SKIP:
            if not closing and not tag.endswith(b"/"):
                skip = name
            continue
        if name == b"pre":
            pre += -1 if closing else 1
            if pre < 0:
                pre = 0
        if name in _BLOCK or name == b"pre":
            # 段落の区切り。空行は 1 行までにする
            if name == b"br" or not last_nl:
                if nl_run < 2:
                    out.append(b"\n")
                    nl_run += 1
                last_nl = True
        elif name in (b"img", b"image") and not closing and image_ref:
            a = attrs(tag)
            src = a.get(b"src") or a.get(b"href")
            if src:
                ref = image_ref(src)
                if ref:
                    out.append(IMG_START + ref + IMG_END)
                    last_nl = True
                    nl_run = 0
    return b"".join(out)
