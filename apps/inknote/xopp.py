# Xournal++ の .xopp（XML）の読み書き。手書きノートの文書 1 つ = .xopp 1 つ。
#
# 端末の中では、速く読めて 1 本ずつ追記できる .ink（INK1）をそのまま使い、.xopp は PC とやりとりするための正本として
# ページを離れるときに書き出す。PC（Xournal++）で直した .xopp は、文書を開くときに読み込んで .ink を作り直す。
#
# 書き直しても、PC で足したものを消さない:
#   Kindle が扱えるのは白黒の線だけなので、文字・画像・数式・蛍光ペン・レイヤー・線の色などは、元の XML の文字列を
#   そのまま残す。変えていないページは 1 文字も触らず、変えたページも、線を照らし合わせて「消した線を抜く・
#   新しい線を最後のレイヤーに足す」だけにする（update_page）。
#
# - gzip しないただの XML で書く（Xournal++ は圧縮していない .xopp も読める）。読むときは gzip（Xournal++ の保存）も読む
# - 座標はポイント（1/72 インチ）。Kindle で作るページは紙の書き込める所（上の帯の下）で、ドット x 72 / dpi。
#   大きさの違うページ（PC で作った A4 など）は、縦横比を保って紙に収める
# - 筆圧: stroke の width に「基本の太さ 点 1 の太さ … 点 n-1 の太さ」（Xournal++ と同じ並び）
# - 白（消しペン）は color="#ffffffff"。ロック・グループは独自の属性 m5col（.ink の色の欄そのまま）。
#   Xournal++ で保存し直すと m5col は消える
# - PC で付けた線の色・塗り・マーカーなど（_KEEP の属性）は「見た目」として STYLES に覚え、線の色の欄の 16 ビットより上に
#   その番号を持たせる（0 = Kindle のペンの線）。動かす・グループにするなどで線を書き直しても、元の見た目で書く
# - 敷く画像（NNN.bg.jpg）は background type="pixmap" で、.xopp と同じフォルダのファイルを参照する
from array import array

PAPER_STYLE = {"lines": "lined", "grid": "graph", "dots": "dotted", "plain": "plain"}
HEAD = '<?xml version="1.0" standalone="no"?>\n<xournal creator="m5-launcher inknote" fileversion="4">\n<title>%s</title>\n'


# 見た目（<stroke> の属性の文字列）の表。番号は 1 から。main.py が /sd/config/inkstyles.json に残す（足すだけで、消さない）
STYLES = []
_KEEP = ("tool", "color", "capStyle", "style", "fill", "m5role", "m5halo")
_WHITES = ("#ffffffff", "#ffffff", "white")
_BLACKS = ("#000000ff", "#000000", "black", "")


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
    """i から始まるタグの '>' の位置（引用符の中の '>' は飛ばす）。無ければ -1"""
    while True:
        e = s.find(">", i)
        if e < 0:
            return -1
        q = min([x for x in (s.find('"', i, e), s.find("'", i, e)) if x >= 0] or [-1])
        if q < 0:
            return e
        i = s.find(s[q], q + 1) + 1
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


def load(path):
    """(最初の <page> より前, [ページの XML, ...], 最後の </page> より後)。読めなければ None"""
    try:
        with open(path, "rb") as f:
            gz = f.read(2) == b"\x1f\x8b"  # Xournal++ が保存したものは gzip
            f.seek(0)
            if gz:
                import deflate

                s = deflate.DeflateIO(f, deflate.GZIP).read()
            else:
                s = f.read()
        s = str(s, "utf-8")
    except (OSError, ValueError, EOFError, ImportError):
        return None
    if "<xournal" not in s or "</xournal>" not in s:
        return None  # 途中までしか書けていないものは使わない
    pages = []
    i = first = s.find("<page")
    if i < 0:
        return None
    while i >= 0:
        e = s.find("</page>", i)
        if e < 0:
            return None
        e += 7
        if s[e:e + 1] == "\n":
            e += 1
        pages.append(s[i:e])
        last = e
        i = s.find("<page", e)
    return s[:first], pages, s[last:]


def save(path, doc):
    """path + ".new" に書く（置き換えは呼んだ側で）"""
    head, pages, tail = doc
    with open(path + ".new", "wb") as f:
        f.write(head.encode())
        for p in pages:
            f.write(p.encode())
        f.write(tail.encode())


def _bg_span(raw):
    a = raw.find("<background")
    b = _tag_end(raw, a) if a >= 0 else -1
    return (a, b + 1) if b >= 0 else None


def bg_names(pages):
    """ページごとの、敷いた画像のファイル名（フォルダは外す）。無ければ None。同じ画像の 2 回目からの domain="clone" もたどる"""
    out = []
    for raw in pages:
        sp = _bg_span(raw)
        a = _attrs(raw[sp[0] + 11:sp[1] - 1].rstrip("/")) if sp else {}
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
    return raw[:sp[0]] + tag + raw[sp[1]:] if sp else raw


def is_solid(raw):
    sp = _bg_span(raw)
    return bool(sp) and 'type="solid"' in raw[sp[0]:sp[1]]


def pixmap_tag(name):
    return '<background type="pixmap" domain="absolute" filename="%s"/>' % _esc(name)


def solid_tag(paper):
    return '<background type="solid" color="#ffffffff" style="%s"/>' % PAPER_STYLE.get(paper, "lined")


def new_page(geom, bg_tag):
    m = geom.scale()
    return '<page width="%s" height="%s">\n%s\n<layer/>\n</page>\n' % (
        _f(geom.sw / m), _f((geom.sh - geom.top) / m), bg_tag)


def _style_id(a):
    """<stroke> の属性から、見た目の番号。Kindle のペンで書いた線と同じなら 0"""
    if (a.get("color", "").lower() in _WHITES + _BLACKS and a.get("tool", "pen") == "pen"
            and a.get("capStyle", "round") == "round" and not any(k in a for k in _KEEP[3:])):
        return 0
    s = "".join([' %s="%s"' % (k, _esc(a[k])) for k in _KEEP if k in a])
    if s not in STYLES:
        if len(STYLES) >= 32767:
            return 0
        STYLES.append(s)
    return STYLES.index(s) + 1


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


def _scan(raw, geom):
    """ページの線。(1 ポイントのドット数, [(線, 始まり, 終わり), ...])。蛍光ペンは白黒だと字を隠すので、線として扱わない"""
    pe = _tag_end(raw, 0)
    a = _attrs(raw[5:pe])
    try:
        m = geom.scale(float(a.get("width", 0)), float(a.get("height", 0)))
    except ValueError:
        m = geom.scale()
    out = []
    j = pe
    while True:
        t = raw.find("<stroke", j)
        if t < 0:
            return m, out
        te = _tag_end(raw, t)
        ce = raw.find("</stroke>", te)
        if te < 0 or ce < 0:
            return m, out
        j = ce + 9
        if raw[j:j + 1] == "\n":
            j += 1
        a = _attrs(raw[t + 7:te])
        if a.get("tool") == "highlighter":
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
    return [s[0] for s in _scan(raw, geom)[1]]


def update_page(raw, sts, geom):
    """ページの線を sts に合わせる。同じ線は元の XML（色など）のまま残し、無くなった線を抜き、新しい線を最後のレイヤーに足す"""
    m, old = _scan(raw, geom)  # 照らし合わせには見た目の番号を使わない（番号の無い古い .ink の線も、元の色のまま残す）
    if len(sts) >= len(old) and all(len(o[0][1]) == len(s[1]) for o, s in zip(old, sts)):
        # 動かした・グループにしただけなら（足した線は後ろにある）、同じ場所で書き直す。文字や画像との重なりの順が変わらない
        out = []
        at = 0
        for ((col, pts), a, b), st in zip(old, sts):
            if (col & 0xFFFF, bytes(pts)) != (st[0] & 0xFFFF, bytes(st[1])):
                out.append(raw[at:a])
                out.append(_stroke_xml(st, m, geom.top))
                at = b
        out.append(raw[at:])
        raw = "".join(out)
        sts = sts[len(old):]
        old = []
    count = {}
    for col, pts in sts:
        k = (col & 0xFFFF, bytes(pts))
        count[k] = count.get(k, 0) + 1
    out = []
    at = 0
    kept = {}
    for (col, pts), a, b in old:
        k = (col & 0xFFFF, bytes(pts))
        if count.get(k, 0) > kept.get(k, 0):
            kept[k] = kept.get(k, 0) + 1
            continue
        out.append(raw[at:a])
        at = b
    out.append(raw[at:])
    raw = "".join(out)
    new = []
    for col, pts in sts:
        if not len(pts):
            continue
        k = (col & 0xFFFF, bytes(pts))
        if kept.get(k, 0) > 0:
            kept[k] -= 1
        else:
            new.append(_stroke_xml((col, pts), m, geom.top))
    if not new:
        return raw
    e = raw.rfind("</layer>")
    z = raw.rfind("<layer")
    if e < 0 or z > e:  # 最後のレイヤーが空（<layer/> か <layer name="…"/>）
        if z < 0:
            z = ze = raw.rfind("</page>")
            tag = "<layer>"
        else:
            ze = _tag_end(raw, z) + 1
            tag = raw[z:ze - 1].rstrip("/").rstrip() + ">"
        return raw[:z] + tag + "\n" + "".join(new) + "</layer>" + ("\n" if ze == z else "") + raw[ze:]
    return raw[:e] + "".join(new) + raw[e:]
