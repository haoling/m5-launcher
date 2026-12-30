# Xournal++ の .xopp（XML）の読み書き。手書きノートの文書 1 つ = .xopp 1 つ。
#
# 端末の中では、速く読めて 1 本ずつ追記できる .ink（INK1）をそのまま使い、.xopp は PC とやりとりするための正本として
# ページを離れるときに書き出す。PC（Xournal++）で直した .xopp は、文書を開くときに読み込んで .ink を作り直す。
#
# 書き直しても、PC で足したものを消さない:
#   知らない要素や属性・レイヤーなどは、元の XML の文字列をそのまま残す。変えていないページは 1 文字も触らず、変えたページも、
#   線・文字・画像を照らし合わせて、変えたものだけを書き直す（update_page）。
#   決まりは haoling/ink-web（PC のブラウザ版）の docs/format.md と合わせる。
#
# - gzip しないただの XML で書く（Xournal++ は圧縮していない .xopp も読める）。読むときは gzip（Xournal++ の保存）も読む
# - 座標はポイント（1/72 インチ）。Kindle で作るページは紙の書き込める所（上の帯の下）で、ドット x 72 / dpi。
#   大きさの違うページ（PC で作った A4 など）は、縦横比を保って紙に収める
# - 筆圧: stroke の width に「基本の太さ 点 1 の太さ … 点 n-1 の太さ」（Xournal++ と同じ並び）
# - 白（消しペン）は color="#ffffffff"。ロック・グループは独自の属性 m5col（.ink の色の欄そのまま）。
#   Xournal++ で保存し直すと m5col は消える
# - 見た目は STYLES に文字列で覚え、線の色の欄の 16 ビットより上に、その番号を持たせる（0 = Kindle の黒か白のペンの線）:
#     ' tool="pen" color="#e5243fff" …'      線（_KEEP の属性）
#     '<text font="…" size="…" …>本文'        文字。'<image …>#番号'・'<teximage …>#番号' 画像（中身は put_blob で別に残す）
#   文字と画像は、枠の 4 つの角を点に持つ「線」として .ink に入れる（選ぶ・動かす・グループ・戻すが線と同じに働く。
#   色の欄の白のビットを立てて、見た目を知らない相手には見えない線にする）
# - 白かどうかは m5col の 1 ビット目ではなく color で決める
import binascii
import hashlib
from array import array

PAPER_STYLE = {"lines": "lined", "grid": "graph", "dots": "dotted", "plain": "plain"}
HEAD = '<?xml version="1.0" standalone="no"?>\n<xournal creator="m5-launcher inknote" fileversion="4">\n<title>%s</title>\n'


# 見た目（<stroke> の属性の文字列）の表。番号は 1 から。main.py が /sd/config/inkstyles.json に残す（足すだけで、消さない）
STYLES = []
_KEEP = ("tool", "color", "capStyle", "style", "fill", "m5role", "m5halo")
_WHITES = ("#ffffffff", "#ffffff", "white")
_BLACKS = ("#000000ff", "#000000", "black", "")
_NAMES = {"black": "#000000", "blue": "#3333cc", "red": "#ff0000", "green": "#008000", "gray": "#808080", "lightblue": "#00c0ff",
          "lightgreen": "#00ff00", "magenta": "#ff00ff", "orange": "#ff8000", "yellow": "#ffff00", "white": "#ffffff"}
TEXT_LINE = 1.36  # 文字の行の高さ（大きさに対して。ブラウザ版・lcd.cpp と同じ）
ITEM = 1  # 文字・画像の色の欄に立てるビット（白）


# main.py が差し替えるもの
def measure(text, px, bold, serif):
    """文字の大きさ (幅, 高さ)（ドット）"""
    lines = text.split("\n")
    return int(max([len(t) for t in lines]) * px * 0.8) + 1, int(len(lines) * px * TEXT_LINE + 0.999)


def put_blob(name, chunks):
    """画像の中身を残す。chunks は base64 の bytes（長さは 4 の倍数）を順に返す"""


def has_blob(name):
    return False


def get_blob(name):
    """残した中身。無ければ None"""
    return None


class Geom:
    """紙の寸法（スプライトのドット）。sw x sh のうち top より下が紙"""

    def __init__(self, sw, sh, top, dpi):
        self.sw, self.sh, self.top, self.dpi = sw, sh, top, dpi

    def scale(self, pw=0, ph=0):
        """pw x ph ポイントのページを紙に収めるときの、1 ポイントのドット数"""
        m = self.dpi / 72.0
        if pw > 0 and ph > 0:
            s = min(self.sw / (pw * m), (self.sh - self.top) / (ph * m))
            if abs(s - 1) > 0.001:  # 書き出したときの丸めの差は、同じ大きさとみなす
                m *= s
        return m


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _f(v):
    s = "%.2f" % v
    return s.rstrip("0").rstrip(".") or "0"


def _i16(v):
    return max(-32768, min(32767, round(v)))


def _tag_end(s, i):
    """i から始まるタグの '>' の位置（引用符の中の '>' は飛ばす）。無ければ -1。s は文字列か bytes"""
    gt, dq, sq = (b">", b'"', b"'") if isinstance(s, bytes) else (">", '"', "'")
    while True:
        e = s.find(gt, i)
        if e < 0:
            return -1
        q = min([x for x in (s.find(dq, i, e), s.find(sq, i, e)) if x >= 0] or [-1])
        if q < 0:
            return e
        i = s.find(s[q:q + 1], q + 1) + 1
        if i == 0:
            return -1


def _attrs(tag):
    """'a="1" b="2"' を辞書に"""
    out = {}
    i = 0
    while True:
        e = tag.find("=", i)
        if e < 0:
            return out
        name = tag[i:e].strip()
        q = e + 1
        while q < len(tag) and tag[q] in " \t\r\n":
            q += 1
        if q >= len(tag) or tag[q] not in "\"'":
            return out
        end = tag.find(tag[q], q + 1)
        if end < 0:
            return out
        out[name] = _unesc(tag[q + 1:end])
        i = end + 1


def read_all(f):
    """f.read() と同じ。MicroPython の read() は少しずつ伸ばしては写すので、数 MB のファイルだと何十秒もかかる"""
    out = []
    while True:
        b = f.read(262144)
        if not b:
            return b"".join(out)
        out.append(b)


# ページの XML は bytes で持つ（文字列だと、MicroPython では途中の位置を求めるたびに頭から数えるので、画像の入ったページで
# とても遅くなる）。update_page が返すものは、bytes と memoryview の並び（大きい画像の写しを作らない）


def load(path):
    """(最初の <page> より前, [ページの XML, ...], 最後の </page> より後)。読めなければ None"""
    try:
        with open(path, "rb") as f:
            gz = f.read(2) == b"\x1f\x8b"  # Xournal++ が保存したものは gzip
            f.seek(0)
            if gz:
                import deflate

                f = deflate.DeflateIO(f, deflate.GZIP)
            s = read_all(f)
    except (OSError, ValueError, EOFError, ImportError):
        return None
    if s.find(b"<xournal") < 0 or s.find(b"</xournal>") < 0:
        return None  # 途中までしか書けていないものは使わない
    pages = []
    i = first = s.find(b"<page")
    if i < 0:
        return None
    while i >= 0:
        e = s.find(b"</page>", i)
        if e < 0:
            return None
        e += 7
        if s[e:e + 1] == b"\n":
            e += 1
        pages.append(s[i:e])
        last = e
        i = s.find(b"<page", e)
    return s[:first], pages, s[last:]


def save(path, doc):
    """path + ".new" に書く（置き換えは呼んだ側で）"""
    head, pages, tail = doc
    with open(path + ".new", "wb") as f:
        f.write(head)
        for p in pages:
            for x in p if isinstance(p, list) else (p,):
                f.write(x)
        f.write(tail)


def _bg_span(raw):
    a = raw.find(b"<background")
    b = _tag_end(raw, a) if a >= 0 else -1
    return (a, b + 1) if b >= 0 else None


def bg_names(pages):
    """ページごとの、敷いた画像のファイル名（フォルダは外す）。無ければ None。同じ画像の 2 回目からの domain="clone" もたどる"""
    out = []
    for raw in pages:
        sp = _bg_span(raw)
        a = _attrs(str(raw[sp[0] + 11:sp[1] - 1], "utf-8").rstrip("/")) if sp else {}
        name = None
        if a.get("type") == "pixmap":
            name = a.get("filename", "")
            if a.get("domain") == "clone":
                k = int(name) if name.isdigit() else -1
                name = out[k] if 0 <= k < len(out) else None
            elif a.get("domain") != "attach":
                name = name.replace("\\", "/").split("/")[-1]
        out.append(name)
    return out


def set_bg(raw, tag):
    sp = _bg_span(raw)
    return raw[:sp[0]] + tag.encode() + raw[sp[1]:] if sp else raw


def is_solid(raw):
    sp = _bg_span(raw)
    return bool(sp) and raw.find(b'type="solid"', sp[0], sp[1]) >= 0


def pixmap_tag(name):
    return '<background type="pixmap" domain="absolute" filename="%s"/>' % _esc(name)


def solid_tag(paper):
    return '<background type="solid" color="#ffffffff" style="%s"/>' % PAPER_STYLE.get(paper, "lined")


def new_page(geom, bg_tag):
    m = geom.scale()
    return ('<page width="%s" height="%s">\n%s\n<layer/>\n</page>\n' % (
        _f(geom.sw / m), _f((geom.sh - geom.top) / m), bg_tag)).encode()


def _add_style(s):
    if s not in STYLES:
        if len(STYLES) >= 32767:
            return 0
        STYLES.append(s)
    return STYLES.index(s) + 1


def _style_id(a):
    """<stroke> の属性から、見た目の番号。Kindle のペンで書いた線と同じなら 0"""
    if (a.get("color", "").lower() in _WHITES + _BLACKS and a.get("tool", "pen") == "pen"
            and a.get("capStyle", "round") == "round" and not any(k in a for k in _KEEP[3:])):
        return 0
    return _add_style("".join([' %s="%s"' % (k, _esc(a[k])) for k in _KEEP if k in a]))


def pen_col(color):
    """この色（#rrggbb）のペンの線の、色の欄"""
    return (1 if color in _WHITES else 0) | (_style_id({"tool": "pen", "color": color + "ff", "capStyle": "round"}) << 16)


def recolor(col, color, fills=False):
    """線・文字の色を変えた、色の欄。画像・白ふち（fills でなければ塗りも）は変えない"""
    look = look_of(col)
    if look is None:
        return (col & 0x7FFE) | pen_col(color)
    kind, a = look[0], dict(look[1])
    if kind == "image" or a.get("m5role") == "halo" or (a.get("m5role") == "fill" and not fills):
        return col
    old = a.get("color", "")
    a["color"] = color + (old[7:9] if len(old) == 9 else "ff")
    if kind == "text":
        return (col & 0xFFFF) | (_add_style(_item_style("text", a, look[2])) << 16)
    return (col & 0x7FFE) | (1 if color in _WHITES else 0) | (_style_id(a) << 16)


def shade(color):
    """色の見せ方 (濃さ 0〜255, 不透明度 0〜255)"""
    c = color.strip().lower()
    c = _NAMES.get(c, c)
    try:
        r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        al = int(c[7:9], 16) if len(c) == 9 else 255
    except ValueError:
        return 0, 255
    return (r * 77 + g * 151 + b * 28) >> 8, al


_looks = {}


def look_of(col):
    """見た目 (種類, 属性, 文字か画像の番号)。種類は "stroke"・"text"・"image"。ふつうの線なら None"""
    sid = col >> 16
    if not 0 < sid <= len(STYLES):
        return None
    s = STYLES[sid - 1]
    v = _looks.get(s)
    if v is None:
        if s[0] == "<":
            e = _tag_end(s, 0)
            tag = s[1:s.find(" ") if 0 < s.find(" ") < e else e]
            v = ("text" if tag == "text" else "image", _attrs(s[len(tag) + 1:e]), _unesc(s[e + 1:]))
        else:
            v = ("stroke", _attrs(s), None)
        _looks[s] = v
    return v


def is_item(col):
    """文字か画像か"""
    sid = col >> 16
    return 0 < sid <= len(STYLES) and STYLES[sid - 1][0] == "<"


def font_kind(font):
    """(太字か, 明朝か)"""
    f = font.lower()
    return any(k in f for k in ("bold", "black", "heavy")), ("serif" in f or "mincho" in f) and "sans" not in f


def _item_style(tag, a, body):
    return "<" + tag + "".join([' %s="%s"' % (k, _esc(a[k])) for k in sorted(a)]) + ">" + _esc(body)


def _num(a, k, d=0.0):
    try:
        return float(a.get(k, d))
    except ValueError:
        return d


def _b64(raw, a, b):
    """raw[a:b] の base64 を、空白を抜いて、長さが 4 の倍数ずつに分けて返す"""
    v = memoryview(raw)
    rest = b""
    while a < b:
        s = rest + b"".join(bytes(v[a:min(b, a + 32768)]).split())
        a += 32768
        n = len(s) // 4 * 4
        rest = s[n:]
        if n:
            yield s[:n]
    if rest:
        yield rest + b"=" * (-len(rest) % 4)


def _blob_name(raw, a, b):
    h = hashlib.sha256()
    for s in _b64(raw, a, b):
        h.update(s)
    return binascii.hexlify(h.digest()).decode()[:16]


def _item(tag, a, raw, i, j, m, top, save):
    """<text>・<image>・<teximage>（中身は raw[i:j]）を「線」に"""
    col = (int(_num(a, "m5col")) & 0x7FFE) | ITEM
    pad = 4
    if tag == "text":
        text = _unesc(str(raw[i:j], "utf-8"))
        size = _num(a, "size", 12.0)
        x, y = _num(a, "x") * m, _num(a, "y") * m + top
        w, h = measure(text, size * m, *font_kind(a.get("font", "")))
        x1, y1 = x + w, y + h
        if a.get("m5halo") == "1":
            pad = int(size * m * 0.13 * 4) + 12
        drop = ("x", "y", "m5col", "ts", "fn")
        body = text
    else:
        x, y = _num(a, "left") * m, _num(a, "top") * m + top
        x1, y1 = _num(a, "right") * m, _num(a, "bottom") * m + top
        drop = ("left", "top", "right", "bottom", "m5col")
        body = _blob_name(raw, i, j)
        if save:
            put_blob(body, _b64(raw, i, j))
    st = _add_style(_item_style(tag, {k: a[k] for k in a if k not in drop}, body))
    if not st:
        return None
    pad = min(32000, pad)
    x, y, x1, y1 = _i16(x), _i16(y), _i16(x1), _i16(y1)
    return col | (st << 16), array("h", [x, y, pad, x1, y, pad, x1, y1, pad, x, y1, pad])


def item_box(pts):
    xs, ys = (pts[0], pts[3], pts[6], pts[9]), (pts[1], pts[4], pts[7], pts[10])
    return min(xs), min(ys), max(xs), max(ys)


def text_px(text, pts):
    """文字の枠の高さから、字の大きさ（ドット）"""
    b = item_box(pts)
    return (b[3] - b[1]) / ((text.count("\n") + 1) * TEXT_LINE)


def _item_xml(st, m, top, bodies):
    col, pts = st
    s = STYLES[(col >> 16) - 1]
    e = _tag_end(s, 0)
    kind, a, body = look_of(col)
    x0, y0, x1, y1 = item_box(pts)
    mc = ' m5col="%d"' % (col & 0x7FFE) if col & 0x7FFE else ""
    if kind == "text":
        size = _num(a, "size", 12.0)
        h0 = measure(body, size * m, *font_kind(a.get("font", "")))[1]
        if abs(y1 - y0 - h0) > 1:  # 拡大・縮小した
            a = dict(a)
            a["size"] = _f(size * (y1 - y0) / h0)
        return [("%s x=\"%s\" y=\"%s\"%s>%s</text>\n" % (
            _item_style("text", a, "")[:-1], _f(x0 / m), _f((y0 - top) / m), mc, _esc(body))).encode()]
    data = bodies.get(body)  # 元の XML にあれば、そこから写す
    if data is None:
        blob = get_blob(body)
        if blob is None:
            return []
        data = [binascii.b2a_base64(blob[i:i + 24576]).strip() for i in range(0, len(blob), 24576)]
    tag = s[1:s.find(" ") if 0 < s.find(" ") < e else e]
    return [('%s left="%s" top="%s" right="%s" bottom="%s"%s>' % (
        s[:e], _f(x0 / m), _f((y0 - top) / m), _f(x1 / m), _f((y1 - top) / m), mc)).encode()] + data + [("</%s>\n" % tag).encode()]


def _xml(st, m, top, bodies):
    return _item_xml(st, m, top, bodies) if is_item(st[0]) else [_stroke_xml(st, m, top).encode()]


def _stroke_xml(st, m, top):
    col, pts = st
    n = len(pts) // 3
    ws = [pts[i * 3 + 2] / 2 / m for i in range(n)]  # r4 は半径 x 4 → 太さ（直径）は r4 / 2
    base = max(ws)
    w = _f(base)
    if n > 1 and min(ws) != base:  # 太さが変わらない線（図形）は 1 つだけ
        w += " " + " ".join([_f(v) for v in ws[:-1]])
    xy = ["%s %s" % (_f(pts[i * 3] / m), _f((pts[i * 3 + 1] - top) / m)) for i in range(n)]
    if n == 1:  # 点 1 つは Xournal++ が描かないので、同じ点を 2 つにする
        xy = xy * 2
    sid = col >> 16
    col &= 0xFFFF
    if 0 < sid <= len(STYLES):
        look = STYLES[sid - 1]
    else:
        look = ' tool="pen" color="%s" capStyle="round"' % ("#ffffffff" if col & 1 else "#000000ff")
    return '<stroke%s width="%s"%s>%s</stroke>\n' % (look, w, ' m5col="%d"' % col if col & ~1 else "", " ".join(xy))


def _scan(raw, geom, save=False):
    """ページの線・文字・画像。(1 ポイントのドット数, [(線, 始まり, 終わり), ...])。save なら画像の中身を put_blob に渡す"""
    pe = _tag_end(raw, 0)
    a = _attrs(str(raw[5:pe], "utf-8"))
    try:
        m = geom.scale(float(a.get("width", 0)), float(a.get("height", 0)))
    except ValueError:
        m = geom.scale()
    out = []
    j = pe
    tags = (b"stroke", b"text", b"image", b"teximage")
    at = [raw.find(b"<" + t, j) for t in tags]
    while True:
        for k in range(4):
            while at[k] >= 0 and (at[k] < j or raw[at[k] + len(tags[k]) + 1] not in b" \t\r\n>"):
                at[k] = raw.find(b"<" + tags[k], max(j, at[k] + 1))
        t = min([v for v in at if v >= 0] or [-1])
        if t < 0:
            return m, out
        tag = tags[at.index(t)]
        te = _tag_end(raw, t)
        if te < 0:
            return m, out
        if raw[te - 1] == 47:  # />
            j = te + 1
            continue
        ce = raw.find(b"</" + tag + b">", te)
        if ce < 0:
            return m, out
        j = ce + len(tag) + 3
        if raw[j:j + 1] == b"\n":
            j += 1
        a = _attrs(str(raw[t + len(tag) + 1:te], "utf-8"))
        if tag != b"stroke":
            st = _item(tag.decode(), a, raw, te + 1, ce, m, geom.top, save)
            if st:
                out.append((st, t, j))
            continue
        try:
            nums = [float(v) for v in raw[te + 1:ce].split()]
            ws = [float(v) for v in a.get("width", "1").split()]
            col = int(a.get("m5col", 0)) & 0x7FFE
        except ValueError:
            continue
        n = len(nums) // 2
        if n == 0 or not ws:
            continue
        color = a.get("color", "").lower()
        if color in _WHITES or color[:7] == "#ffffff":  # 最後の 2 桁は透明度。半分透けた白も白
            col |= 1
        col |= _style_id(a) << 16
        per = ws[1:] or ws
        pts = array("h", bytes(n * 6))
        for q in range(n):
            pts[q * 3] = _i16(nums[q * 2] * m)
            pts[q * 3 + 1] = _i16(nums[q * 2 + 1] * m + geom.top)
            pts[q * 3 + 2] = max(1, _i16(per[min(q, len(per) - 1)] * m * 2))
        out.append(((col, pts), t, j))


def strokes(raw, geom):
    """ページの線（文字・画像も）。画像の中身は put_blob に渡す"""
    return [s[0] for s in _scan(raw, geom, True)[1]]


def merge(raw, sts, geom):
    """見た目を持たない古い .ink の線 sts に、.xopp の見た目・マーカー・文字・画像を足す（重なりの順は .xopp のまま）"""
    left = {}
    for st in sts:
        k = (st[0] & 0xFFFF, bytes(st[1]))
        left.setdefault(k, []).append(st)
    out = []
    for st, _a, _b in _scan(raw, geom, True)[1]:
        k = (st[0] & 0xFFFF, bytes(st[1]))
        look = look_of(st[0])
        if left.get(k):
            left[k].pop()
            out.append(st)
        elif is_item(st[0]) or (look and look[1].get("tool") == "highlighter"):
            out.append(st)
    rest = [id(st) for v in left.values() for st in v]
    return out + [st for st in sts if id(st) in rest]


def items_used(sts):
    """画像の番号"""
    return set(look_of(c)[2] for c, _p in sts if is_item(c) and look_of(c)[0] == "image")


def update_page(raw, sts, geom):
    """ページの線・文字・画像を sts に合わせる。同じものは元の XML のまま残し、無くなったものを抜き、新しいものを足す。
    返すものは、順につなげて書く bytes と memoryview の並び"""
    m, old = _scan(raw, geom)
    mv = memoryview(raw)
    bodies = {}
    for (col, _pts), a, b in old:
        if is_item(col) and look_of(col)[0] == "image":
            bodies[look_of(col)[2]] = [mv[_tag_end(raw, a) + 1:raw.rfind(b"</", a, b)]]
    # 順に照らし合わせる。変わらないものを目印に、そのあいだの、無くなったものの場所へ新しいものを入れる
    # （動かしただけなら同じ場所で書き直すことになり、重なりの順が変わらない）。余りは前の目印のすぐ後ろ、
    # 最後の目印より後ろのものは最後のレイヤーの終わりに足す
    where = {}
    for i in range(len(old) - 1, -1, -1):
        where.setdefault((old[i][0][0], bytes(old[i][0][1])), []).append(i)  # 後ろから入れるので、末尾がいちばん前
    out = []
    at = p = 0  # raw のどこまで写したか、old のどこまで見たか
    new = []

    def upto(e):
        nonlocal at
        if e > at:
            out.append(mv[at:e])
        at = max(at, e)

    def put():
        while new:
            out.extend(_xml(new.pop(0), m, geom.top, bodies))

    def gap(q):
        """old[p:q]（無くなったもの）を new（新しいもの）に置き換える"""
        nonlocal at
        for _st, a, b in old[p:q]:
            upto(a)
            if new:
                out.extend(_xml(new.pop(0), m, geom.top, bodies))
            at = b
        if new and q < len(old):
            if p == q:
                upto(old[p - 1][2] if p else old[q][1])
            put()

    for col, pts in sts:
        if not len(pts):
            continue
        k = where.get((col, bytes(pts)))
        while k and k[-1] < p:
            k.pop()
        if not k:
            new.append((col, pts))
            continue
        q = k.pop()
        gap(q)
        p = q + 1
    gap(len(old))
    if new:
        e = raw.rfind(b"</layer>")
        z = raw.rfind(b"<layer")
        if e >= 0 and z < e:
            upto(e)
            put()
        elif z >= 0:  # 最後のレイヤーが空（<layer/> か <layer name="…"/>）
            upto(z)
            at = _tag_end(raw, z) + 1
            out.append(raw[z:at - 1].rstrip(b"/").rstrip() + b">\n")
            put()
            out.append(b"</layer>")
        else:
            upto(raw.rfind(b"</page>"))
            out.append(b"<layer>\n")
            put()
            out.append(b"</layer>\n")
    upto(len(raw))
    return out
