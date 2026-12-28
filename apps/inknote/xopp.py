# Xournal++ の .xopp（XML）の書き出しと読み込み。手書きノートの文書 1 つ = .xopp 1 つ。
#
# 端末の中では、速く読めて 1 本ずつ追記できる .ink（INK1）をそのまま使い、.xopp は PC とやりとりするための正本として
# ページを離れるときに書き出す。PC（Xournal++）で直した .xopp は、文書を開くときに読み込んで .ink を作り直す。
#
# - gzip しないただの XML で書く（Xournal++ は圧縮していない .xopp も読める）。読むときは gzip（Xournal++ の保存）も読む
# - 座標はポイント（1/72 インチ）。ページは紙の書き込める所（上の帯の下）で、Kindle のドット x 72 / dpi
# - 筆圧: stroke の width に「基本の太さ 点 1 の太さ … 点 n-1 の太さ」（Xournal++ と同じ並び）
# - 白（消しペン）は color="#ffffffff"。ロック・グループは独自の属性 m5col（.ink の色の欄そのまま）。
#   Xournal++ で保存し直すと m5col は消える
# - 敷く画像（NNN.bg.jpg）は background type="pixmap" で、.xopp と同じフォルダのファイルを参照する（ページ全体に伸ばされる）
from array import array

PAPER_STYLE = {"lines": "lined", "grid": "graph", "dots": "dotted", "plain": "plain"}


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _unesc(s):
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _f(v):
    # 小数 2 桁（Xournal++ も 2 桁ほど）。"%.2f" より短く書く
    s = "%.2f" % v
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def write(path, title, pages, sw, sh, top, dpi, paper):
    """pages: [(線の並び, 敷く画像のファイル名か None)]。線は (色の欄, array('h') の x, y, r4)。スプライトのドット"""
    k = 72.0 / dpi
    pw, ph = sw * k, (sh - top) * k
    style = PAPER_STYLE.get(paper, "lined")
    with open(path + ".new", "w") as f:
        f.write('<?xml version="1.0" standalone="no"?>\n<xournal creator="m5-launcher inknote" fileversion="4">\n')
        f.write("<title>%s</title>\n" % _esc(title))
        for strokes, bg in pages:
            f.write('<page width="%s" height="%s">\n' % (_f(pw), _f(ph)))
            if bg:
                f.write('<background type="pixmap" domain="absolute" filename="%s"/>\n' % _esc(bg))
            else:
                f.write('<background type="solid" color="#ffffffff" style="%s"/>\n' % style)
            f.write("<layer>\n")
            for col, pts in strokes:
                n = len(pts) // 3
                if n == 0:
                    continue
                ws = [pts[i * 3 + 2] * 0.5 * k for i in range(n)]  # r4 は半径 x 4 → 太さ（直径）は r4 / 2
                base = max(ws)
                f.write('<stroke tool="pen" color="%s" width="%s' % ("#ffffffff" if col & 1 else "#000000ff", _f(base)))
                if n > 1 and min(ws) != base:  # 太さが変わらない線（図形）は 1 つだけ
                    f.write(" " + " ".join(_f(w) for w in ws[:-1]))
                f.write('" capStyle="round"')
                if col & ~1:
                    f.write(' m5col="%d"' % col)
                f.write(">")
                if n == 1:  # 点 1 つは Xournal++ が描かないので、同じ点を 2 つにする
                    f.write("%s %s %s %s" % (_f(pts[0] * k), _f((pts[1] - top) * k), _f(pts[0] * k), _f((pts[1] - top) * k)))
                else:
                    f.write(" ".join("%s %s" % (_f(pts[i * 3] * k), _f((pts[i * 3 + 1] - top) * k)) for i in range(n)))
                f.write("</stroke>\n")
            f.write("</layer>\n</page>\n")
        f.write("</xournal>\n")


def _attrs(tag):
    """'<stroke a="1" b="2">' の属性を辞書に"""
    out = {}
    i = 0
    n = len(tag)
    while True:
        e = tag.find("=", i)
        if e < 0:
            break
        name = tag[i:e].strip().split()[-1] if tag[i:e].strip() else ""
        q = e + 1
        while q < n and tag[q] in " \t\r\n":
            q += 1
        if q >= n or tag[q] not in "\"'":
            break
        end = tag.find(tag[q], q + 1)
        if end < 0:
            break
        out[name] = _unesc(tag[q + 1:end])
        i = end + 1
    return out


def read(path, sw, sh, top, dpi):
    """.xopp を読み、ページごとの線の並びを返す（スプライトのドット）。読めなければ None。
    ページの大きさが違う（PC で作った A4 など）ときは、縦横比を保って紙の書き込める所に収める"""
    try:
        with open(path, "rb") as f:
            if f.read(2) == b"\x1f\x8b":  # Xournal++ が保存したものは gzip
                f.seek(0)
                import deflate
                s = deflate.DeflateIO(f, deflate.GZIP).read()
            else:
                f.seek(0)
                s = f.read()
        s = s.decode()
    except (OSError, UnicodeError, ValueError, ImportError):
        return None
    if "<xournal" not in s:
        return None
    k = dpi / 72.0
    aw, ah = sw, sh - top
    pages = []
    i = 0
    while True:
        p = s.find("<page", i)
        if p < 0:
            break
        pe = s.find(">", p)
        pend = s.find("</page>", pe)
        if pe < 0 or pend < 0:
            break
        pa = _attrs(s[p + 5:pe])
        try:
            pw, ph = float(pa.get("width", 0)) * k, float(pa.get("height", 0)) * k
        except ValueError:
            pw = ph = 0
        sc = min(aw / pw, ah / ph) if pw > 0 and ph > 0 else 1.0
        m = k * sc
        strokes = []
        j = pe
        while True:
            t = s.find("<stroke", j, pend)
            if t < 0:
                break
            te = s.find(">", t)
            ce = s.find("</stroke>", te)
            if te < 0 or ce < 0:
                break
            j = ce + 9
            a = _attrs(s[t + 7:te])
            try:
                nums = [float(v) for v in s[te + 1:ce].split()]
                ws = [float(v) for v in a.get("width", "1").split()]
            except ValueError:
                continue
            n = len(nums) // 2
            if n == 0:
                continue
            col = 0
            if "m5col" in a:
                try:
                    col = int(a["m5col"])
                except ValueError:
                    col = 0
            else:
                c = a.get("color", "#000000ff").lower()
                if c in ("#ffffffff", "#ffffff", "white"):
                    col = 1
            per = ws[1:] if len(ws) > 1 else []
            pts = array("h", bytes(n * 6))
            for q in range(n):
                w = per[q] if q < len(per) else (per[-1] if per else ws[0])
                pts[q * 3] = int(nums[q * 2] * m)
                pts[q * 3 + 1] = int(nums[q * 2 + 1] * m) + top
                pts[q * 3 + 2] = max(1, min(32767, int(w * m * 2 + 0.5)))  # 太さ（直径）→ 半径 x 4
            strokes.append((col, pts))
        pages.append(strokes)
        i = pend + 7
    return pages
