# 手書きノートのページ 1 枚 = SVG 1 枚の読み書き。PC のブラウザ版（haoling/ink-web）と同じ形式で、決まりは
# そちらの docs/svg-format.md。片方を変えたら、もう片方も合わせる。
#
# 端末の中では、速く読めて 1 本ずつ追記できる .ink（INK1）をそのまま使い、SVG は PC とやりとりするための正本として
# ページを離れるときに書き出す。PC で直した SVG は、文書を開くときに読み込んで .ink を作り直す。
#
# 見た目はふつうの SVG で書き、SVG に無い意味だけを名前空間 urn:ink-web:1 の属性（ink:）に書く。1 つのもの = <svg> の
# すぐ下の要素 1 つ:
#   <path ink:t="stroke" … stroke-width="2.6" d="Mx yLx y x y …"/>   太さが一定の線・図形（fill があれば塗りも）
#   <g ink:t="stroke" …><path stroke-width="…" d="…"/>…</g>          筆圧のある線（太さが同じ区間ごとの path）
#   <path ink:t="marker" opacity="…" …/>  <text ink:t="text" …><tspan x y>行</tspan>…</text>  <image ink:t="image" … href="…"/>
#
# - 読むのは上の形だけ。そのほか（transform や曲線など）は「知らない要素」として、元の文字列のまま残す（Kindle では見えない）
# - 変えていないものは 1 バイトも触らない（update_page が、線・文字・画像を照らし合わせて、変えたものだけを書き直す）
# - 座標はポイント（1/72 インチ）。Kindle で作るページは紙の書き込める所（上の帯の下）で、大きさの違うページは、
#   縦横比を保って紙に収める
# - 32 KB より大きい画像は、文書のフォルダの別のファイル img-<中身の SHA-256 の始め 16 桁>.<拡張子> を xlink:href で指す
# - 見た目は STYLES に文字列で覚え、線の色の欄の 16 ビットより上に、その番号を持たせる（0 = Kindle の黒か白のペンの線）:
#     ' ink:t="stroke" fill="none" stroke="#e5243f" …'    線（場所・太さ・グループ・ロックのほかの属性）
#     '<text ink:t="text" font-family="…" …>本文'          文字。'<image …>番号.png' 画像（中身は put_blob で別に残す）
#     '<metadata ink:role="part">{"v":2,…}'                触ると動く部品の動き（parts.py。決まりは docs/form-parts.md）
#   文字と画像は、枠の 4 つの角を点に持つ「線」として .ink に入れる（選ぶ・動かす・グループ・戻すが線と同じに働く。
#   色の欄の白のビットを立てて、見た目を知らない相手には見えない線にする）。部品の動きも、同じグループの、場所の無い「線」にする
# - display="none" の付いたものは、描かず、触っても当たらない（部品が ink:id で見せたり隠したりする）
import binascii
import hashlib
import json
import os
from array import array

import bands

PAPER_STYLE = {"lines": "lined", "grid": "graph", "dots": "dotted", "plain": "plain", "diary": "diary"}
DIARY = "ruled:5.7,6.5,24,5,86,1"  # 版 14 までの日記のページの紙（"diary"）


def ruled(kind):
    """数で決める紙なら bands.Paper、ほかは None"""
    return bands.paper(DIARY if kind == "diary" else kind)

XLINK = ' xmlns:xlink="http://www.w3.org/1999/xlink"'
NS = 'xmlns="http://www.w3.org/2000/svg"' + XLINK + ' xmlns:ink="urn:ink-web:1"'
BLACK, WHITE = "#000000", "#ffffff"
_NAMES = {"black": BLACK, "white": WHITE}
_BASE = (("ink:t", "stroke"), ("fill", "none"), ("stroke", BLACK), ("stroke-linecap", "round"), ("stroke-linejoin", "round"))
STEP = 0.05  # 筆圧の太さの刻み（ポイント）
TEXT_LINE = 1.36  # 文字の行の高さ（大きさに対して。ブラウザ版・lcd.cpp と同じ）
TEXT_BASE = 1.07  # 文字の上端から 1 行目の足まで
TEXT_HALO = 0.26  # 文字の白ふちの線の太さ
INLINE = 32768  # これより大きい画像は別のファイルにする
ITEM = 1  # 文字・画像の色の欄に立てるビット（白）
PROGRAM = b'ink:role="program"'  # ページのプログラム（部品の動き。blockrun.py）
STYLES = []  # 見た目の表（足すだけ。main.py が残す）


def measure(text, px, bold, serif):
    """文字の大きさ (幅, 高さ)（ドット）"""
    lines = text.split("\n")
    return int(max([len(t) for t in lines]) * px * 0.8) + 1, int(len(lines) * px * TEXT_LINE + 0.999)


def put_blob(name, chunks):
    """画像の中身を残す。chunks は base64 の bytes（長さは 4 の倍数）を順に返す"""


def has_blob(name):
    return False


def get_blob(name):
    """残した中身（bytes）。無ければ None"""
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
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&#39;", "'").replace("&amp;", "&")


def _f(v):
    s = "%.2f" % v
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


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


def _pairs(tag):
    """タグの中の属性 [(名前, 値), ...]（書いてある順）"""
    out = []
    i = 0
    while True:
        e = tag.find("=", i)
        if e < 0:
            return out
        k = tag[i:e].strip()
        q = e + 1
        while q < len(tag) and tag[q] in " \t\r\n":
            q += 1
        z = tag.find(tag[q], q + 1) if q < len(tag) and tag[q] in "\"'" else -1
        if z < 0:
            return out
        out.append((k, _unesc(tag[q + 1:z])))
        i = z + 1


def _tags(pairs):
    return "".join([' %s="%s"' % (k, _esc(v)) for k, v in pairs])


def _put(pairs, k, v):
    """属性 k を v にした並び（無ければ後ろに足す）"""
    out = [(a, v if a == k else b) for a, b in pairs]
    return out if any(a == k for a, _b in pairs) else out + [(k, v)]


def _num(a, k, d=0.0):
    try:
        return float(a.get(k, d))
    except ValueError:
        return d


def read_all(f):
    """f.read() と同じ。MicroPython の read() は少しずつ伸ばしては写すので、数 MB のファイルだと何十秒もかかる"""
    out = []
    while True:
        b = f.read(262144)
        if not b:
            return b"".join(out)
        out.append(b)


def read_json(path):
    """json.load は 1 バイトずつ、json.dump は 1 文字ずつファイルに触る。Kindle の /mnt/us は 1 回ごとに 0.4 ミリ秒ほどかかるので、まとめて 1 回で読み書きする"""
    with open(path, "rb") as f:
        return json.loads(read_all(f))


def write_json(path, d):
    d = json.dumps(d).encode()
    with open(path, "wb") as f:
        f.write(d)


# ページの SVG は bytes で持つ（文字列だと、MicroPython では途中の位置を求めるたびに頭から数えるので、とても遅くなる）。
# update_page が返すものは、bytes と memoryview の並び（大きい画像の写しを作らない）


def load(path):
    """SVG の中身。読めない・途中で切れているなら None"""
    try:
        with open(path, "rb") as f:
            raw = read_all(f)
    except OSError:
        return None
    if raw.find(b"<svg") < 0 or raw.rfind(b"</svg>") < 0:
        return None
    return raw


def save(path, parts):
    """path + ".new" に書く（置き換えは呼んだ側で）"""
    with open(path + ".new", "wb") as f:
        for x in parts if isinstance(parts, list) else (parts,):
            f.write(x)


def _root(raw):
    """<svg …> の (始まり, 終わりの次, 幅, 高さ)"""
    a = raw.find(b"<svg")
    e = _tag_end(raw, a)
    d = dict(_pairs(str(raw[a + 4:e], "utf-8")))
    try:
        vb = [float(v) for v in d.get("viewBox", "").replace(",", " ").split()]
    except ValueError:
        vb = []
    w, h = vb[2:4] if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 else (0, 0)
    return a, e + 1, w, h


def _elements(raw, j):
    """j から後ろの、同じ深さの要素 (名前, 始まり, 開くタグの '>', 中身の終わり, 終わり)。中身の無い要素は、中身の終わりが -1。
    終わりは、すぐ後ろの改行も入れる"""
    while True:
        a = raw.find(b"<", j)
        if a < 0 or raw[a + 1:a + 2] == b"/":
            return
        if raw[a + 1:a + 2] in (b"!", b"?"):
            q = b"-->" if raw[a + 1:a + 4] == b"!--" else b"]]>" if raw[a + 1:a + 9] == b"![CDATA[" else b">"
            j = raw.find(q, a)
            if j < 0:
                return
            j += len(q)
            continue
        te = _tag_end(raw, a)
        if te < 0:
            return
        k = a + 1
        while raw[k] not in b" \t\r\n/>":
            k += 1
        name = raw[a + 1:k]
        if raw[te - 1] == 47:  # />
            z, j = -1, te + 1
        else:
            k, depth = te + 1, 1
            while depth:
                z = raw.find(b"</" + name, k)
                if z < 0:
                    return
                o = raw.find(b"<" + name, k, z)
                if o < 0:
                    depth -= 1
                    k = z + 2
                    continue
                k = _tag_end(raw, o) + 1
                if raw[o + 1 + len(name)] in b" \t\r\n/>" and raw[k - 2] != 47:
                    depth += 1
            j = raw.find(b">", z) + 1
        if raw[j:j + 1] == b"\n":
            j += 1
        yield str(name, "utf-8"), a, te, z, j


# ---------------------------------------------------------------- 紙


def _paper_el(raw):
    for name, a, te, z, e in _elements(raw, _root(raw)[1]):
        if name == "g" and raw.find(b'ink:role="paper"', a, te) >= 0:
            return a, te, z, e
    return None


def page_info(raw):
    """{"w", "h"（ポイント）, "paper"（紙の種類）, "bg"（敷いた画像の番号か None）, "href"（別のファイルの画像の番号の並び）}。
    中に入っている、敷いた画像は put_blob に渡す"""
    _a, _e, w, h = _root(raw)
    out = {"w": w, "h": h, "paper": "plain", "bg": None, "href": hrefs(raw)}
    p = _paper_el(raw)
    if p:
        kind = dict(_pairs(str(raw[p[0] + 2:p[1]], "utf-8"))).get("ink:paper", "plain")
        for k in PAPER_STYLE:
            if PAPER_STYLE[k] == kind:
                out["paper"] = k
        if bands.paper(kind):
            out["paper"] = kind
        i = raw.find(b"<image", p[1], p[3])
        if i >= 0:
            im = _href(raw, i, _tag_end(raw, i), True)
            out["bg"] = im and im[0]
    return out


def _paper(w, h, kind, bg, color=WHITE):
    """紙の <g>。模様はブラウザ版と同じ（罫線は 8 mm、方眼と点は 5 mm おき）"""
    out = ['<g ink:role="paper" ink:paper="%s"><rect width="%s" height="%s" fill="%s"/>' % (
        "plain" if bg else kind if bands.paper(kind) else PAPER_STYLE.get(kind, "lined"), _f(w), _f(h), _esc(color))]
    if bg:
        return [("%s<image width=\"%s\" height=\"%s\" preserveAspectRatio=\"xMidYMid meet\" xlink:href=\"" % (
            out[0], _f(w), _f(h))).encode()] + _href_data(bg) + [b'"/></g>\n']
    r = ruled(kind)
    if r:
        thin, thick, xs = r.lines()
        ends = _f(r.left), _f(r.right)
        for color, w, d in (("#8a9099", "0.35", ["M%s %sH%s" % (ends[0], _f(y), ends[1]) for y in thin]),
                            ("#222222", "1.1", ["M%s %sH%s" % (ends[0], _f(y), ends[1]) for y in thick]),
                            ("#222222", "0.5", ["M%s %sV%s" % (_f(x), _f(y), _f(y + (bands.MM if i == 0 else -bands.MM))) for i, y in enumerate(thick) for x in xs])):
            if d:
                out.append('<path fill="none" stroke="%s" stroke-width="%s" d="%s"/>' % (color, w, "".join(d)))
    elif kind != "plain":
        step = (5 if kind in ("grid", "dots") else 8) * 72 / 25.4
        ys = [_f(step * i) for i in range(1, int(h / step - 0.001) + 1)]
        xs = [_f(step * i) for i in range(1, int(w / step - 0.001) + 1)]
        if kind == "dots":
            d = "".join(["M%s %sh0" % (x, y) for y in ys for x in xs])
        else:
            d = "".join(["M0 %sH%s" % (y, _f(w)) for y in ys])
            if kind == "grid":
                d += "".join(["M%s 0V%s" % (x, _f(h)) for x in xs])
        out.append('<path fill="none" stroke="#9db4cc" stroke-width="%s" d="%s"/>' % (
            '0.9" stroke-linecap="square' if kind == "dots" else "0.4", d))
    return [("".join(out) + "</g>\n").encode()]


def new_page(geom, title, kind, bg=None):
    m = geom.scale()
    r = ruled(kind)
    w, h = (r.right + 9 * bands.MM, r.top + r.row * r.n + 8.3 * bands.MM) if r else (geom.sw / m, (geom.sh - geom.top) / m)
    return b"".join([('<?xml version="1.0" encoding="UTF-8"?>\n<svg %s width="%spt" height="%spt" viewBox="0 0 %s %s">\n<title>%s</title>\n' % (
        NS, _f(w), _f(h), _f(w), _f(h), _esc(title))).encode()] + _paper(w, h, kind, bg) + [b"</svg>\n"])


def _own_text(raw, te, z):
    """'>' が te、中身の終わりが z の要素の、直下の文字だけ（ほかのソフトが足した要素は飛ばす。書き直すと消える）"""
    body = b""
    k = te + 1
    for _n, b0, _te, _z, b1 in _elements(raw, k):
        body += raw[k:b0]
        k = b1
    return _unesc(str(body + raw[k:z], "utf-8"))


def program(raw):
    """ページのプログラム（部品の動き）の JSON の文字列。無ければ None"""
    if raw.find(PROGRAM) >= 0:
        for name, a, te, z, _e in _elements(raw, _root(raw)[1]):
            if name == "metadata" and z >= 0 and raw.find(PROGRAM, a, te) >= 0:
                return _own_text(raw, te, z)
    return None


def only_known(raw, geom):
    """知らない要素を除いたページ（次のページへ写すとき。題名・紙・丸文字の字体・プログラムと、読める線・文字・画像・部品だけにする）"""
    known = set(a for _st, a, _e in _scan(raw, geom)[1])
    out = []
    at = 0
    for name, a, te, _z, e in _elements(raw, _root(raw)[1]):
        role = b'ink:role="paper"' if name == "g" else PROGRAM if name == "metadata" else b'ink:role="font"'
        if not (a in known or name == "title" or name in ("g", "style", "metadata") and raw.find(role, a, te) >= 0):
            out.append(raw[at:a])
            at = e
    return b"".join(out + [raw[at:]])


# 保存場所（inkstore.py）とのやりとり: ページ = 頭（大きさ・紙・プログラム）と、もの 1 つごとの文字列の並び


def items(raw):
    """ページのもの（線・文字・画像・部品。知らない要素も）の文字列 [bytes, …]。下から順"""
    out = []
    for name, a, te, _z, e in _elements(raw, _root(raw)[1]):
        if name == "title" or name == "g" and raw.find(b'ink:role="paper"', a, te) >= 0 or \
                name == "style" and raw.find(b'ink:role="font"', a, te) >= 0 or \
                name == "metadata" and raw.find(b'ink:role="part"', a, te) < 0:
            continue
        out.append(raw[a:e].rstrip())
    return out


def role(b):
    """部品の中の要素なら "<グループ>/<役>"。ほかは "" """
    te = _tag_end(b, 0)
    d = dict(_pairs(str(b[b.find(b" "):te], "utf-8"))) if b.find(b"ink:id=", 0, te) >= 0 or b[:5] == b"<meta" else {}
    return "%s/%s" % (d.get("ink:group", ""), d.get("ink:id", "part")) if d else ""


def head(raw):
    """ページの頭"""
    _a, _e, w, h = _root(raw)
    out = {"w": w, "h": h, "paper": "plain", "color": WHITE, "bg": None, "program": None}
    p = _paper_el(raw)
    if p:
        out["paper"] = dict(_pairs(str(raw[p[0] + 2:p[1]], "utf-8"))).get("ink:paper", "plain")
        i = raw.find(b"<rect", p[1], p[3])
        if i >= 0:
            out["color"] = dict(_pairs(str(raw[i + 5:_tag_end(raw, i)], "utf-8").rstrip("/"))).get("fill", WHITE)
        i = raw.find(b"<image", p[1], p[3])
        if i >= 0:
            im = _href(raw, i, _tag_end(raw, i), True)
            out["bg"] = im and "img-" + im[0]
    out["program"] = program(raw) or None
    return out


def build(hd, title, bodies):
    """頭と、ものの並びから、ページの SVG を作る"""
    w, h = hd["w"], hd["h"]
    kind = hd.get("paper") or "plain"
    for k in PAPER_STYLE:
        if PAPER_STYLE[k] == kind:
            kind = k
    prog, bg = hd.get("program"), hd.get("bg")
    ns = "".join([' %s="%s"' % (k, _esc(v)) for k, v in hd.get("ns") or ()])  # ほかのソフトの要素の名前空間
    return b"".join([('<?xml version="1.0" encoding="UTF-8"?>\n<svg %s%s width="%spt" height="%spt" viewBox="0 0 %s %s">\n<title>%s</title>\n' % (
        NS, ns, _f(w), _f(h), _f(w), _f(h), _esc(title))).encode(),
        ('<metadata ink:role="program">%s</metadata>\n' % _esc(prog).replace("&quot;", '"')).encode() if prog else b""] +
        _paper(w, h, kind, bg and bg[4:], hd.get("color") or WHITE) + [x for b in bodies for x in (b, b"\n")] + [b"</svg>\n"])


def set_paper(raw, kind, bg=None):
    _a, e, w, h = _root(raw)
    p = _paper_el(raw)
    a, b = (p[0], p[3]) if p else (e, e)
    return with_xlink(b"".join([raw[:a]] + _paper(w, h, kind, bg) + [raw[b:]]))


def with_xlink(raw):
    """画像の属性 xlink:href を使えるように、<svg> に名前空間を足す"""
    a = raw.find(b"<svg")
    return raw if raw.find(b"xmlns:xlink=", a, _tag_end(raw, a)) >= 0 else raw[:a + 4] + XLINK.encode() + raw[a + 4:]


# ---------------------------------------------------------------- 画像の中身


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


def blob_ok(name):
    """img- の後ろ（<16 進 16 桁>.<拡張子>）の形か"""
    h, _d, ext = name.partition(".")
    return len(h) == 16 and all(c in "0123456789abcdef" for c in h) and 0 < len(ext) < 6 and ext.isalpha()


def blob_name(data, ext):
    return binascii.hexlify(hashlib.sha256(data).digest()).decode()[:16] + "." + ext


def hrefs(raw):
    """別のファイルで持つ画像の番号"""
    out = []
    i = raw.find(b'href="img-')
    while i >= 0:
        n = str(raw[i + 10:raw.find(b'"', i + 10)], "utf-8")
        if blob_ok(n) and n not in out:
            out.append(n)
        i = raw.find(b'href="img-', i + 10)
    return out


def _href(raw, a, te, save):
    """<image> の (番号, 属性の始まり, 値の始まり, 値の終わり)。中身や名前は xlink:href か href に書いてある。読めない指し方なら None。save なら、中に入っている画像を put_blob に渡す"""
    at = max(raw.find(b' href="', a, te), raw.find(b' xlink:href="', a, te))
    if at < 0:
        return None
    i = raw.find(b'"', at) + 1
    z = raw.find(b'"', i)
    if raw[i:i + 4] == b"img-":
        n = str(raw[i + 4:min(z, i + 64)], "utf-8")
        return (n, at, i, z) if blob_ok(n) else None
    b = raw.find(b";base64,", i, i + 40)
    if raw[i:i + 11] != b"data:image/" or b < 0:
        return None
    ext = str(raw[i + 11:b], "utf-8")
    ext = "jpg" if ext == "jpeg" else ext
    h = hashlib.sha256()
    try:
        for s in _b64(raw, b + 8, z):
            h.update(binascii.a2b_base64(s))
    except ValueError:
        return None
    n = binascii.hexlify(h.digest()).decode()[:16] + "." + ext
    if not blob_ok(n):
        return None
    if save:
        put_blob(n, _b64(raw, b + 8, z))
    return n, at, i, z


def _href_data(name):
    """href に書くもの"""
    data = get_blob(name)
    if data is None or len(data) > INLINE:
        return [b"img-" + name.encode()]
    ext = name.split(".")[1]
    return [("data:image/%s;base64," % ("jpeg" if ext == "jpg" else ext)).encode(), binascii.b2a_base64(data).strip()]


# ---------------------------------------------------------------- 見た目の表


_ids = {}


def _add_style(s):
    i = _ids.get(s, len(STYLES))
    if i >= len(STYLES) or STYLES[i] != s:
        if s not in STYLES:
            if len(STYLES) >= 32767:
                return 0
            STYLES.append(s)
        i = _ids[s] = STYLES.index(s)
    return i + 1


def _hex(color):
    c = color.strip().lower()
    c = _NAMES.get(c, c)
    if len(c) == 4 and c[0] == "#":
        c = "#" + "".join([v + v for v in c[1:]])
    return c


def _stroke_style(pairs):
    """線の属性（場所・太さ・グループ・ロックを除いたもの）から、色の欄（白のビットと見た目の番号）"""
    d = dict(pairs)
    white = 1 if _hex(d.get("stroke", "")) == WHITE or d.get("display") == "none" else 0
    d["stroke"] = BLACK if _hex(d.get("stroke", "")) in (BLACK, WHITE) else ""
    if d == dict(_BASE):
        return white
    return white | (_add_style(_tags(pairs)) << 16)


def pen_col(color):
    """この色（#rrggbb）のペンの線の、色の欄"""
    return _stroke_style(_put(_BASE, "stroke", color))


def marker_col(color):
    """蛍光ペンの線の、色の欄（ブラウザ版のマーカーと同じ）"""
    a = _put(_put(_BASE, "ink:t", "marker"), "stroke", color)
    return _stroke_style(_put(_put(a, "opacity", "0.498"), "style", "mix-blend-mode:multiply"))


def halo_col(color):
    """線のふち（同じ形の太い線を、線の下に置く）の、色の欄。ブラウザ版の白ふちと同じ印"""
    return _stroke_style(_put(_put(_BASE, "stroke", color), "ink:role", "halo"))


def role_of(col):
    """ink:role（halo・mosaic など）。無ければ None"""
    s = STYLES[(col >> 16) - 1] if 0 < col >> 16 <= len(STYLES) else ""
    return dict(_style(col)[1]).get("ink:role") if "ink:role=" in s else None


def solid_col(color, role):
    """塗りと線が 1 つの色の形（矢印）の、色の欄"""
    a = _put(_put(_BASE, "fill", color), "stroke", color)
    return _stroke_style(_put(_put(a, "ink:role", role), "ink:solid", "1"))


def paints(col):
    """線を、下から順に重ねる塗り方 (rrggbb, 濃さ 0〜255, 印) の並びに。印は 1 塗り・2 下が透ける・4 塗りだけ（線は描かない）。
    文字・画像・隠れているものは空"""
    kind, a, _body = _style(col)
    a = dict(a)
    if kind != "stroke" or a.get("display") == "none":
        return []
    al = _al(a, "opacity")
    mark = 2 if a.get("ink:t") == "marker" else 0
    line = _hex(a.get("stroke", BLACK))[1:]
    fill = _hex(a.get("fill", "none"))[1:] if a.get("fill", "none") != "none" else ""
    fal = al * _al(a, "fill-opacity") // 255 if fill else 0
    if fill == line and fal == al:
        return [(line, al, mark | 1)]
    return ([(fill, fal, mark | 5)] if fal else []) + [(line, al, mark)]


def _style(col):
    """見た目の (種類, 属性の並び, 文字の本文か画像の番号)。種類は stroke・text・image・metadata（部品の動き）"""
    sid = col >> 16
    if not 0 < sid <= len(STYLES):
        return "stroke", _put(_BASE, "stroke", WHITE if col & 1 else BLACK), None
    s = STYLES[sid - 1]
    if s[0] != "<":
        return "stroke", _pairs(s), None
    e = _tag_end(s, 0)
    return {"t": "text", "m": "metadata"}.get(s[1], "image"), _pairs(s[s.find(" "):e]), _unesc(s[e + 1:])


def _item_style(kind, pairs, body):
    return "<" + kind + _tags(pairs) + ">" + _esc(body)


def recolor(col, color):
    """線・文字の色を変えた、色の欄。画像・図形の白ふち・図形の中の塗りは変えない"""
    kind, a, body = _style(col)
    d = dict(a)
    if kind in ("image", "metadata") or d.get("ink:role") == "halo":
        return col
    if kind == "text":
        a = _put(a, "fill", color)
        if d.get("stroke", "none") != "none":  # 文字の白ふち。白い字なら黒いふち
            a = _put(a, "stroke", BLACK if color == WHITE else WHITE)
        return (col & 0xFFFF) | (_add_style(_item_style("text", a, body)) << 16)
    a = _put(a, "stroke", color)
    if d.get("ink:solid") == "1":
        a = _put(a, "fill", color)
    return (col & 0x7FFE) | _stroke_style(a)


def color_of(col):
    """いまの文字（線）の色"""
    kind, a, _b = _style(col)
    return dict(a).get("fill" if kind == "text" else "stroke")


def _lum(color):
    c = _hex(color)
    try:
        return (int(c[1:3], 16) * 77 + int(c[3:5], 16) * 151 + int(c[5:7], 16) * 28) >> 8
    except ValueError:
        return 0


def _al(a, k):
    return max(0, min(255, round(_num(a, k, 1.0) * 255)))


_looks = {}


def look_of(col):
    """見せ方 (種類, 属性, 文字の本文か画像の番号)。ふつうの線なら None。属性は、
    線: lum（濃さ 0〜255）・al（不透明度 0〜255）・fill（塗りの不透明度）・flum（塗りの濃さ）・marker
    文字: lum・al・bold・serif・halo（ふちの濃さ。無ければ -1）、画像: al。
    hide は、隠れているか"""
    sid = col >> 16
    if not 0 < sid <= len(STYLES):
        return None
    s = STYLES[sid - 1]
    v = _looks.get(s)
    if v is None:
        kind, a, body = _style(col)
        a = dict(a)
        v = {"al": _al(a, "opacity"), "hide": kind == "metadata" or a.get("display") == "none"}
        if kind == "stroke":
            v["lum"], v["marker"] = _lum(a.get("stroke", "")), a.get("ink:t") == "marker"
            v["fill"] = 0 if a.get("fill", "none") == "none" else _al(a, "fill-opacity")
            v["flum"] = _lum(a.get("fill", ""))
        elif kind == "text":
            f = a.get("font-family", "").lower()
            w = a.get("font-weight", "400")
            v["lum"] = _lum(a.get("fill", ""))
            v["halo"] = -1 if a.get("stroke", "none") == "none" else _lum(a["stroke"])
            v["bold"] = w == "bold" or w.isdigit() and int(w) >= 600
            v["serif"] = "mincho" in f or "serif" in f.replace("sans-serif", "")
        v = _looks[s] = (kind, v, body)
    return v


def is_item(col):
    """文字か画像か（部品の動きも）"""
    sid = col >> 16
    return 0 < sid <= len(STYLES) and STYLES[sid - 1][0] == "<"


def is_part(col):
    """部品の動きか"""
    sid = col >> 16
    return 0 < sid <= len(STYLES) and STYLES[sid - 1][:2] == "<m"


def hidden(col):
    """描かず、触っても当たらないものか"""
    look = look_of(col)
    return look is not None and look[1]["hide"]


def drop_orphans(sts):
    """線も文字も無いグループの、部品の動きを除いた並び"""
    if not any(is_part(c) for c, _p in sts):
        return sts
    live = set(c & 0x7FF0 for c, _p in sts if not is_part(c))
    return [st for st in sts if not is_part(st[0]) or st[0] & 0x7FF0 in live]


# ---------------------------------------------------------------- 部品（parts.py）が見た目を変える


def el_id(col):
    """ink:id。無ければ None"""
    s = STYLES[(col >> 16) - 1] if 0 < col >> 16 <= len(STYLES) else ""
    return dict(_style(col)[1]).get("ink:id") if "ink:id=" in s else None


def part_json(col):
    return _style(col)[2]


def with_json(col, body):
    _k, a, _b = _style(col)
    return (col & 0xFFFF) | (_add_style(_item_style("metadata", a, body)) << 16)


def with_shown(col, on):
    """見せる・隠すを変えた、色の欄"""
    if hidden(col) != on:
        return col
    kind, a, body = _style(col)
    a = [(k, v) for k, v in a if k != "display"] + ([] if on else [("display", "none")])
    if kind == "stroke":
        return (col & 0x7FFE) | _stroke_style(a)
    return (col & 0xFFFF) | (_add_style(_item_style(kind, a, body)) << 16)


def with_text(st, text, align=None):
    """文字の中身を変えたもの（左上の位置と、字の大きさはそのまま。align が center・right なら、真ん中か右端をそのままに）。文字でなければ、そのまま"""
    col, pts = st
    kind, a, body = _style(col)
    if kind != "text" or body == text:
        return st
    look = look_of(col)[1]
    px = text_px(body, pts)
    x0, y0, _x1, y1 = item_box(pts)
    w, h = measure(text, px, look["bold"], look["serif"])
    if "\n" not in body:
        h = y1 - y0
    if align in ("center", "right"):
        x0 += int((_x1 - x0 - w) / (2 if align == "center" else 1))
    return (col & 0xFFFF) | (_add_style(_item_style("text", a, text)) << 16), _frame(x0, y0, x0 + w, y0 + h, pts[2])


def items_used(sts):
    """画像の番号"""
    return set(look_of(c)[2] for c, _p in sts if is_item(c) and look_of(c)[0] == "image")


def item_box(pts):
    xs, ys = (pts[0], pts[3], pts[6], pts[9]), (pts[1], pts[4], pts[7], pts[10])
    return min(xs), min(ys), max(xs), max(ys)


def text_px(text, pts):
    """文字の枠の高さから、字の大きさ（ドット）"""
    b = item_box(pts)
    return (b[3] - b[1]) / ((text.count("\n") + 1) * TEXT_LINE)


# ---------------------------------------------------------------- 書く


def _marks(col):
    g = (col & 0x7FF0) >> 4
    return (' ink:group="%d"' % g if g else "") + (' ink:locked="1"' if col & 2 else "")


def _xml(st, m, top, bodies):
    """1 つのものの SVG（bytes の並び）"""
    col, pts = st
    kind, a, body = _style(col)
    if kind == "stroke":
        return [_stroke_xml(col, pts, a, m, top).encode()]
    if kind == "metadata":
        return [("<metadata%s%s>%s</metadata>\n" % (_marks(col & ~2), _tags(a), _esc(body).replace("&quot;", '"'))).encode()]
    x0, y0, x1, y1 = item_box(pts)
    if kind == "text":
        look = look_of(col)[1]
        d = dict(a)
        size = _num(d, "font-size", 12.0)
        h0 = measure(body, size * m, look["bold"], look["serif"])[1]
        if abs(y1 - y0 - h0) > 1:  # 拡大・縮小した
            size = size * (y1 - y0) / h0
            a = _put(a, "font-size", _f(size))
            if "stroke-width" in d:
                a = _put(a, "stroke-width", _f(size * TEXT_HALO))
        x, y = _f(x0 / m), (y0 - top) / m
        return [("<text%s%s>%s</text>\n" % (_marks(col), _tags(a), "".join(
            ['<tspan x="%s" y="%s">%s</tspan>' % (x, _f(y + size * (TEXT_BASE + TEXT_LINE * i)), _esc(t))
             for i, t in enumerate(body.split("\n"))]))).encode()]
    return [('<image%s%s x="%s" y="%s" width="%s" height="%s" xlink:href="' % (
        _marks(col), _tags(a), _f(x0 / m), _f((y0 - top) / m), _f((x1 - x0) / m), _f((y1 - y0) / m))).encode()] + \
        (bodies.get(body) or _href_data(body)) + [b'"/>\n']


def _stroke_xml(col, pts, a, m, top):
    n = len(pts) // 3
    xy = ["%s %s" % (_f(pts[i * 3] / m), _f((pts[i * 3 + 1] - top) / m)) for i in range(n)]
    ws = [max(1, round(pts[i * 3 + 2] / 2 / m / STEP)) for i in range(max(1, n - 1))]  # r4 は半径 x 4 → 太さは r4 / 2
    if n == 1:
        xy = xy * 2  # 点。丸い端の、長さ 0 の線
    d = dict(a)
    if d.get("ink:t") == "marker":
        ws = [max(ws)]
    head = _marks(col) + _tags(a)
    if min(ws) == max(ws):
        return '<path%s stroke-width="%s" d="M%sL%s"/>\n' % (head, _f(ws[0] * STEP), xy[0], " ".join(xy[1:]))
    out = []
    if d.get("fill", "none") != "none":
        fill = [(k, v) for k, v in a if k in ("fill", "fill-opacity")]
        head = _marks(col) + _tags([(k, "none" if k == "fill" else v) for k, v in a if k != "fill-opacity"])
        out.append('<path%s stroke="none" d="M%sL%s"/>' % (_tags(fill), xy[0], " ".join(xy[1:])))
    i = 0
    while i < len(ws):
        j = i + 1
        while j < len(ws) and ws[j] == ws[i]:
            j += 1
        out.append('<path stroke-width="%s" d="M%sL%s"/>' % (_f(ws[i] * STEP), xy[i], " ".join(xy[i + 1:j + 1])))
        i = j
    return "<g%s>%s</g>\n" % (head, "".join(out))


# ---------------------------------------------------------------- 読む


def _path(d):
    """M x y L x y x y … の数の並び。ほかの形なら ValueError"""
    if d[:1] != "M" or d.count("M") != 1 or d.count("L") > 1:
        raise ValueError("path")
    v = [float(x) for x in d[1:].replace("L", " ").replace(",", " ").split()]
    if len(v) < 4 or len(v) & 1:
        raise ValueError("path")
    return v


def _read_fast(inner, m, top):
    """いつもの形（_stroke_xml が書く、塗りの無い <g>）の点。違う形なら None。1 点ごとに <path> があるので、属性を分けずに読む"""
    out = []
    end = w0 = None
    r = 0
    for s in inner.split('<path stroke-width="'):
        if end is None and not s:
            end = ""
            continue
        w, _q, xy = s.partition('" d="M')
        a, _q, b = xy.partition("L")
        if b[-3:] != '"/>':
            return None
        b = b[:-3]
        if not end:
            v = a.split(" ")
            if len(v) != 2:
                return None
            out = [round(float(v[0]) * m), round(float(v[1]) * m + top), 0]
        elif a != end:
            return None
        if w != w0:
            r, w0 = max(1, _i16(float(w) * m * 2)), w
        out[-1] = r
        v = b.split(" ")
        if len(v) & 1:
            return None
        for i in range(0, len(v), 2):
            out.append(round(float(v[i]) * m))
            out.append(round(float(v[i + 1]) * m + top))
            out.append(r)
        end = v[-2] + " " + v[-1]
    return array("h", out) if out and -32768 <= min(out) and max(out) <= 32767 else None


def _read_stroke(pairs, inner, m, top):
    """線の (色の欄, 点)。inner は <g> の中身"""
    if inner is not None:
        try:
            out = _read_fast(inner, m, top)
        except ValueError:
            out = None
        if out:
            return _stroke_style([(k, v) for k, v in pairs if k not in ("ink:group", "ink:locked", "d", "stroke-width")]), out
    d = dict(pairs)
    keep = [(k, v) for k, v in pairs if k not in ("ink:group", "ink:locked", "d", "stroke-width")]
    segs = []
    if inner is None:
        segs.append((float(d["stroke-width"]), _path(d["d"])))
    else:
        for s in inner.split("<path ")[1:]:
            a = _pairs(s)
            p = dict(a)
            if p.get("stroke") == "none" and not segs and len(p) <= 4 and "d" in p:  # 塗り
                for k, v in a:
                    if k in ("fill", "fill-opacity"):
                        keep = _put(keep, k, v)
            elif len(a) == 2:
                segs.append((float(p["stroke-width"]), _path(p["d"])))
            else:
                raise ValueError("stroke")
        if inner.count("<") != inner.count("<path "):
            raise ValueError("stroke")
    out = []
    px = py = None
    for w, v in segs:
        r = max(1, _i16(w * m * 2))
        if px is None:
            out += [_i16(v[0] * m), _i16(v[1] * m + top), r]
        elif abs(v[0] - px) > 0.02 or abs(v[1] - py) > 0.02:  # ほかのアプリで 1 本ずつ動かされた
            raise ValueError("stroke")
        else:
            out[-1] = r
        for i in range(2, len(v), 2):
            out += [_i16(v[i] * m), _i16(v[i + 1] * m + top), r]
        px, py = v[-2], v[-1]
    if not out:
        raise ValueError("stroke")
    return _stroke_style(keep), array("h", out)


def _read_text(pairs, inner, m, top):
    lines = []
    at = None
    i = 0
    while True:
        j = inner.find("<", i)
        if inner[i:j if j >= 0 else len(inner)].strip():
            raise ValueError("text")
        if j < 0:
            break
        e = _tag_end(inner, j)
        if inner[j:j + 7] != "<tspan " or inner[e - 1] == "/":
            raise ValueError("text")
        a = _pairs(inner[j + 6:e])
        z = inner.find("<", e)
        if inner[z:z + 8] != "</tspan>" or any(k not in ("x", "y") for k, _v in a):
            raise ValueError("text")
        a = dict(a)
        if at is None:
            at = float(a["x"]), float(a["y"])
        lines.append(_unesc(inner[e + 1:z]))
        i = z + 8
    if at is None:
        raise ValueError("text")
    size = float(dict(pairs)["font-size"])
    keep = [(k, v) for k, v in pairs if k not in ("ink:group", "ink:locked", "x", "y")]
    body = "\n".join(lines)
    col = _add_style(_item_style("text", keep, body)) << 16
    look = look_of(col)[1]
    x, y = at[0] * m, (at[1] - TEXT_BASE * size) * m + top
    w, h = measure(body, size * m, look["bold"], look["serif"])
    return col, _frame(x, y, x + w, y + h, int(size * m * TEXT_HALO * 2) + 12 if look["halo"] >= 0 else 4)


def _frame(x0, y0, x1, y1, pad):
    x0, y0, x1, y1, pad = _i16(x0), _i16(y0), _i16(x1), _i16(y1), min(32000, pad)
    return array("h", [x0, y0, pad, x1, y0, pad, x1, y1, pad, x0, y1, pad])


class Memo:
    """線の XML と点の対応の控え。数の文字を読むのが遅い（大きいページで 10 秒かかる）ので、一度読んだ線は読み直さない。
    ファイルには [XML のハッシュ 8 バイト, 線のハッシュ 8 バイト] を並べる。線そのものは .ink にあるものを使い、無ければ XML を読む"""

    def __init__(self, path, sts):
        self.path = path
        self.geo = None
        self.by = {}  # XML のハッシュ -> 線
        self.was = None
        try:
            with open(path, "rb") as f:
                raw = read_all(f)
        except OSError:
            return
        n = raw.find(b"\n")
        if n < 0 or (len(raw) - n - 1) % 16:
            return
        self.geo, self.was = raw[:n], raw
        have = {}
        for s in sts:
            have[_line_key(s)] = s
        for i in range(n + 1, len(raw), 16):
            s = have.get(raw[i + 8:i + 16])
            if s:
                self.by[raw[i:i + 8]] = s

    def start(self, m, top):
        """紙の大きさか端末が変わったら、控えは使えない"""
        geo = ("1 %r %r" % (m, top)).encode()
        if geo != self.geo:
            self.geo, self.by = geo, {}
        self.used = {}

    def get(self, xml):
        k = hashlib.sha256(xml).digest()[:8]
        s = self.by.get(k)
        if s:
            self.used[k] = s
        return s

    def put(self, xml, st):
        k = hashlib.sha256(xml).digest()[:8]
        self.by[k] = self.used[k] = st

    def save(self):
        raw = self.geo + b"\n" + b"".join([k + _line_key(s) for k, s in self.used.items()])
        if raw == self.was:
            return
        with open(self.path + ".new", "wb") as f:
            f.write(raw)
        os.rename(self.path + ".new", self.path)


def _line_key(st):
    col, pts = st
    sid = col >> 16
    return hashlib.sha256(b"%d " % (col & 0xFFFF) + (STYLES[sid - 1].encode() if 0 < sid <= len(STYLES) else b"") + bytes(pts)).digest()[:8]


def _scan(raw, geom, save=False, memo=None):
    """ページの線・文字・画像。(1 ポイントのドット数, [(線, 始まり, 終わり), ...], {画像の番号: href})。
    save なら画像の中身を put_blob に渡す"""
    _a, j, w, h = _root(raw)
    m, top = geom.scale(w, h), geom.top
    if memo:
        memo.start(m, top)
    out = []
    bodies = {}
    for name, a, te, z, e in _elements(raw, j):
        if name == "metadata":
            if raw.find(b'ink:role="part"', a, te) < 0 or z < 0:
                continue
        elif name not in ("path", "g", "text", "image") or raw.find(b'ink:t="', a, te) < 0:
            continue
        line = memo and name in ("path", "g")
        st = line and memo.get(raw[a:e])
        if st:
            out.append((st, a, e))
            continue
        try:
            if name == "image":
                im = _href(raw, a, te, save)
                if im is None:
                    continue
                pairs = _pairs(str(raw[a + 6:im[1]], "utf-8")) + _pairs(str(raw[im[3] + 1:te], "utf-8").rstrip("/"))
            else:
                pairs = _pairs(str(raw[a + 1 + len(name):te], "utf-8").rstrip("/"))
            d = dict(pairs)
            t, css = d.get("ink:t"), d.get("style", "")
            if "transform" in d or "clip-path" in d or "mask" in d or css not in ("", "mix-blend-mode:multiply", "image-rendering:pixelated"):
                continue
            if name in ("path", "g") and t in ("stroke", "marker"):
                col, pts = _read_stroke(pairs, None if name == "path" else str(raw[te + 1:z], "utf-8"), m, top)
            elif name == "text" and t == "text" and z >= 0:
                col, pts = _read_text(pairs, str(raw[te + 1:z], "utf-8"), m, top)
                col |= ITEM
            elif name == "image" and t == "image":
                x, y, iw, ih = [float(d.get(k, 0)) for k in ("x", "y", "width", "height")]
                if iw <= 0 or ih <= 0 or d.get("preserveAspectRatio") != "none":
                    continue
                keep = [(k, v) for k, v in pairs if k not in ("ink:group", "ink:locked", "x", "y", "width", "height")]
                col = (_add_style(_item_style("image", keep, im[0])) << 16) | ITEM
                pts = _frame(x * m, y * m + top, (x + iw) * m, (y + ih) * m + top, 4)
                bodies[im[0]] = [memoryview(raw)[im[2]:im[3]]]
            elif name == "metadata" and 0 < int(d.get("ink:group", 0)) < 2048:
                keep = [(k, v) for k, v in pairs if k not in ("ink:group", "ink:locked")]
                col = (_add_style(_item_style("metadata", keep, _own_text(raw, te, z))) << 16) | ITEM
                pts = _frame(0, 0, 0, 0, 4)
            else:
                continue
            g = int(d.get("ink:group", 0))
        except (ValueError, KeyError, IndexError):
            continue
        if is_item(col) != (name in ("text", "image", "metadata")):
            continue  # 見た目の表がいっぱい
        col |= (g << 4 if 0 < g < 2048 else 0) | (2 if d.get("ink:locked") == "1" else 0)
        if line:
            memo.put(raw[a:e], (col, pts))
        out.append(((col, pts), a, e))
    return m, out, bodies


def strokes(raw, geom, memo=None):
    """ページの線（文字・画像も）。中に入っている画像は put_blob に渡す"""
    return [s[0] for s in _scan(raw, geom, True, memo)[1]]


def update_page(raw, sts, geom, memo=None):
    """ページの線・文字・画像を sts に合わせる。同じものは元の XML のまま残し、無くなったものを抜き、新しいものを足す。
    返すものは、順につなげて書く bytes と memoryview の並び"""
    if items_used(sts):
        raw = with_xlink(raw)
    m, old, bodies = _scan(raw, geom, False, memo)
    mv = memoryview(raw)
    # 順に照らし合わせる。変わらないものを目印に、そのあいだの、無くなったものの場所へ新しいものを入れる
    # （動かしただけなら同じ場所で書き直すことになり、重なりの順が変わらない）。余りは前の目印のすぐ後ろ、
    # 最後の目印より後ろのものは終わり（</svg> のすぐ前）に足す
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

    def add():
        st = new.pop(0)
        x = _xml(st, m, geom.top, bodies)
        if memo and not is_item(st[0]):
            memo.put(x[0], st)
        out.extend(x)

    def put():
        while new:
            add()

    def gap(q):
        """old[p:q]（無くなったもの）を new（新しいもの）に置き換える"""
        nonlocal at
        for _st, a, b in old[p:q]:
            upto(a)
            if new:
                add()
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
        upto(raw.rfind(b"</svg>"))
        put()
    upto(len(raw))
    return out
