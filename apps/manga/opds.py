# マンガ: OPDS（Atom）のフィードを読む
#
# Ubooquity の形だけを相手にした、小さな読み取り。
#   フォルダ（kind=navigation / acquisition の subsection） → Entry.kind == "nav"
#   巻（OPDS-PSE の stream リンクを持つもの）            → Entry.kind == "book"
# 巻のページ数は pse:count、表紙は http://opds-spec.org/image。
# フィードが分かれているとき（rel="next"）は Feed.next にその href が入る。

PSE = "http://vaemendis.net/opds-pse/stream"
IMAGE = "http://opds-spec.org/image"
THUMB = "http://opds-spec.org/image/thumbnail"
ACQ = "http://opds-spec.org/acquisition"

_ENT = (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&#39;", "'"))


def unescape(s):
    if "&" not in s:
        return s
    for a, b in _ENT:
        s = s.replace(a, b)
    # 数字の参照（&#12354; &#x3042;）
    out = []
    i = 0
    while True:
        j = s.find("&#", i)
        if j < 0:
            break
        k = s.find(";", j)
        if k < 0 or k - j > 10:
            break
        out.append(s[i:j])
        num = s[j + 2 : k]
        try:
            out.append(chr(int(num[1:], 16) if num[:1] in "xX" else int(num)))
        except ValueError:
            out.append(s[j : k + 1])
        i = k + 1
    out.append(s[i:])
    return "".join(out).replace("&amp;", "&")


def _attrs(tag):
    """<link a="b" c='d'/> の属性を dict で返す。"""
    d = {}
    i = tag.find(" ")
    n = len(tag)
    while 0 <= i < n:
        while i < n and tag[i] in " \t\r\n":
            i += 1
        eq = tag.find("=", i)
        if eq < 0:
            break
        name = tag[i:eq].strip()
        q = eq + 1
        while q < n and tag[q] in " \t\r\n":
            q += 1
        if q >= n or tag[q] not in "\"'":
            break
        end = tag.find(tag[q], q + 1)
        if end < 0:
            break
        d[name] = unescape(tag[q + 1 : end])
        i = end + 1
    return d


def _text(block, name):
    i = block.find("<" + name)
    if i < 0:
        return ""
    j = block.find(">", i)
    if j < 0 or block[j - 1] == "/":
        return ""
    k = block.find("</" + name + ">", j)
    if k < 0:
        return ""
    return unescape(block[j + 1 : k].strip())


def _links(block):
    out = []
    i = 0
    while True:
        i = block.find("<link", i)
        if i < 0:
            break
        j = block.find(">", i)
        if j < 0:
            break
        out.append(_attrs(block[i : j + 1].rstrip("/>")))
        i = j + 1
    return out


class Entry:
    __slots__ = ("kind", "id", "title", "href", "count", "cover", "info", "updated", "size")

    def __init__(self):
        self.kind = "nav"
        self.id = ""
        self.title = ""
        self.href = None  # フォルダならそのフィード
        self.count = 0  # 巻ならページ数
        self.cover = None
        self.info = ""  # 「CBZ (42.7 MB)」など
        self.updated = ""  # <updated>（ISO 8601 の文字列。巻はファイルの更新日時。フォルダは一覧を作った時刻で役に立たない）
        self.size = 0  # バイト（info から。分からなければ 0）


class Feed:
    def __init__(self):
        self.title = ""
        self.entries = []
        self.next = None


def _info(content):
    # 「題名<br/><br/>CBZ (42.7 MB) <br/>…」から「CBZ (42.7 MB)」を取り出す
    parts = [p.strip() for p in content.replace("<br/>", "\n").replace("<br>", "\n").split("\n")]
    parts = [p for p in parts if p]
    for p in parts:
        if "(" in p and ("MB" in p or "KB" in p or "GB" in p):
            return p
    return ""


def _size(info):
    """「CBZ (42.7 MB)」→ バイト。"""
    i = info.rfind("(")
    if i < 0:
        return 0
    parts = info[i + 1 :].rstrip(") ").split()
    if len(parts) < 2:
        return 0
    try:
        v = float(parts[0].replace(",", "."))
    except ValueError:
        return 0
    return int(v * {"KB": 1 << 10, "MB": 1 << 20, "GB": 1 << 30}.get(parts[1].upper(), 1))


def parse(xml):
    """フィードを読む。xml は bytes か str。
    MicroPython の str は日本語を含むと find や切り出しのたびに頭から数え直す（文字の番号を
    バイトの位置に直す）ので、大きなフィード（1000 冊で 550KB）を str のまま切ると 2 乗で遅い
    （qemu で 15 秒）。全体は bytes のまま切り、entry 1 つずつを str にする。"""
    if isinstance(xml, str):
        xml = xml.encode()
    feed = Feed()
    head_end = xml.find(b"<entry")
    head = (xml if head_end < 0 else xml[:head_end]).decode("utf-8", "ignore")
    feed.title = _text(head, "title")
    for ln in _links(head):
        if ln.get("rel") == "next":
            feed.next = ln.get("href")
    i = head_end
    while i >= 0:
        j = xml.find(b"</entry>", i)
        if j < 0:
            break
        block = xml[i:j].decode("utf-8", "ignore")
        i = xml.find(b"<entry", j)
        e = Entry()
        e.title = _text(block, "title")
        e.id = _text(block, "id")
        e.info = _info(_text(block, "content"))
        e.size = _size(e.info)
        e.updated = _text(block, "updated")
        for ln in _links(block):
            rel = ln.get("rel", "")
            if rel == PSE:
                e.kind = "book"
                try:
                    e.count = int(ln.get("pse:count", "0"))
                except ValueError:
                    e.count = 0
            elif rel == IMAGE or (rel == THUMB and e.cover is None):
                e.cover = ln.get("href")
            elif rel == "subsection" or (rel == "" and "atom+xml" in ln.get("type", "")):
                e.href = ln.get("href")
        if e.kind == "book" or e.href:
            feed.entries.append(e)
    return feed
