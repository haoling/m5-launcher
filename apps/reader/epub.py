# リーダー: EPUB
#
# META-INF/container.xml → OPF（目録）→ spine（読む順）をたどり、
# spine の 1 項目（XHTML 1 つ）を 1 つの「章」として、開いたときに本文へ直す。
# 挿絵や、画像だけの固定レイアウト（マンガ）も画像のページとして出す。

import markup
import zipr


def _join(base, href):
    """OPF / XHTML からの相対パスを ZIP の中のパスにする（%xx と ../ を戻す）。"""
    href = href.split("#", 1)[0]
    if "%" in href:
        href = _unquote(href)
    parts = base.split("/")[:-1] if base else []
    for p in href.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p not in ("", "."):
            parts.append(p)
    return "/".join(parts)


def _unquote(s):
    b = s.encode()
    out = bytearray()
    i = 0
    while i < len(b):
        if b[i] == 0x25 and i + 2 < len(b):
            try:
                out.append(int(b[i + 1 : i + 3], 16))
                i += 3
                continue
            except ValueError:
                pass
        out.append(b[i])
        i += 1
    return bytes(out).decode()


class EpubBook:
    kind = "epub"

    def __init__(self, path):
        self.zip = zipr.ZipFile(path)
        z = self.zip
        container = z.read("META-INF/container.xml")
        opf_path = None
        for a in markup.tags(container, b"rootfile"):
            p = a.get(b"full-path")
            if p:
                opf_path = p.decode()
                break
        if not opf_path:
            raise ValueError("EPUB の目録（OPF）が見つかりません")
        opf = z.read(opf_path)
        title = markup.inner_text(opf, b"title")
        self.title = title.decode() if title else None

        items = {}
        self.nav = None  # 目次のファイル（EPUB 3 の nav）
        for a in markup.tags(opf, b"item"):
            iid = a.get(b"id")
            href = a.get(b"href")
            if iid and href:
                items[iid] = _join(opf_path, href.decode())
                if b"nav" in (a.get(b"properties") or b"").split():
                    self.nav = items[iid]
        self.ncx = None  # 目次のファイル（EPUB 2 の toc.ncx）
        for a in markup.tags(opf, b"spine"):
            t = a.get(b"toc")
            if t and t in items:
                self.ncx = items[t]
        self.sections = []
        for a in markup.tags(opf, b"itemref"):
            href = items.get(a.get(b"idref"))
            if href and z.has(href):
                self.sections.append(href)
        if not self.sections:
            raise ValueError("EPUB に本文がありません")
        rtl = b'page-progression-direction="rtl"' in opf
        self.rtl = rtl
        self.count = len(self.sections)

    def section(self, i):
        name = self.sections[i]
        data = self.zip.read(name)

        def image_ref(src):
            p = _join(name, src.decode())
            return p.encode() if self.zip.has(p) else None

        text = markup.html_to_text(data, image_ref)
        # 章の終わりで改ページする
        return text.strip(b"\n ") + markup.PAGE_BREAK

    def toc(self):
        """目次のファイル（nav か toc.ncx）から目次を作る（無ければ None）。toc.py を参照。"""
        found = None
        for path, parse in ((self.nav, _nav_links), (self.ncx, _ncx_links)):
            if path and self.zip.has(path):
                try:
                    found = parse(self.zip.read(path))
                except Exception as e:  # noqa: BLE001
                    print("reader: epub toc", path, e)
                    found = None
                if found:
                    break
        if not found:
            return None
        index = {}
        for i, name in enumerate(self.sections):
            index[name] = i
        out = []
        for level, title, href in found:
            sec = index.get(_join(path, href))
            if sec is not None and title:
                out.append([level, title, sec, 0, "#" in href])
        # 1 つの章に項目が 2 つ以上あるときは、見出しの字を本文から探して、その行へ飛ぶ
        many = {}
        for e in out:
            many[e[2]] = many.get(e[2], 0) + 1
        for sec, n in many.items():
            if n < 2:
                continue
            text = self.section(sec)
            pos = 0
            for e in out:
                if e[2] != sec or not e[4]:
                    continue
                k = text.find(e[1].encode(), pos)
                if k >= 0:
                    e[3] = text.rfind(b"\n", 0, k) + 1
                    pos = k + 1
                else:
                    e[3] = text.rfind(b"\n", 0, pos) + 1 if pos else 0
            text = None
        if len(out) < 2:
            return None
        return [(e[0], e[1], e[2], e[3]) for e in out]

    def image(self, ref):
        return self.zip.read(ref.decode())

    def close(self):
        self.zip.close()


def _label(b):
    """タグを外した見出しの字。"""
    out = []
    i = 0
    while True:
        a = b.find(b"<", i)
        if a < 0:
            out.append(b[i:])
            break
        out.append(b[i:a])
        e = b.find(b">", a)
        if e < 0:
            break
        i = e + 1
    t = markup.unescape(b"".join(out))
    t = t.replace(b"\r", b" ").replace(b"\n", b" ").replace(b"\t", b" ")
    while b"  " in t:
        t = t.replace(b"  ", b" ")
    try:
        return t.strip().decode()
    except UnicodeError:
        return None


def _nav_links(data):
    """EPUB 3 の nav の目次（epub:type="toc"）を [(深さ, 見出し, href), …] にする。"""
    i = 0
    start = -1
    while True:
        i = data.find(b"<nav", i)
        if i < 0:
            break
        e = data.find(b">", i)
        if e < 0:
            break
        if b"toc" in (markup.attrs(data[i + 1 : e]).get(b"type") or b"").split():
            start = e + 1
            break
        i = e + 1
    if start < 0:
        return None
    end = data.find(b"</nav", start)
    if end < 0:
        end = len(data)
    out = []
    depth = 0
    i = start
    while i < end:
        a = data.find(b"<", i, end)
        if a < 0:
            break
        e = data.find(b">", a, end)
        if e < 0:
            break
        tag = data[a + 1 : e]
        name = markup._tag_name(tag[1:] if tag[:1] == b"/" else tag)
        if name == b"ol":
            depth += -1 if tag[:1] == b"/" else 1
        elif name == b"a" and tag[:1] != b"/":
            href = markup.attrs(tag).get(b"href")
            c = data.find(b"</a", e, end)
            if c < 0:
                c = end
            if href:
                out.append((max(0, depth - 1), _label(data[e + 1 : c]), href.decode()))
            e = c
        i = e + 1
    return out


def _ncx_links(data):
    """EPUB 2 の toc.ncx を [(深さ, 見出し, href), …] にする。"""
    out = []
    depth = 0
    label = None
    i = 0
    n = len(data)
    while i < n:
        a = data.find(b"<", i)
        if a < 0:
            break
        e = data.find(b">", a)
        if e < 0:
            break
        tag = data[a + 1 : e]
        closing = tag[:1] == b"/"
        name = markup._tag_name(tag[1:] if closing else tag)
        if name == b"navpoint":
            if closing:
                depth -= 1
            elif not tag.endswith(b"/"):
                depth += 1
                label = None
        elif name == b"text" and not closing and label is None:
            c = data.find(b"</", e)
            if c < 0:
                c = n
            label = _label(data[e + 1 : c])
            e = c
        elif name == b"content" and not closing:
            src = markup.attrs(tag).get(b"src")
            if src and depth > 0:
                out.append((depth - 1, label, src.decode()))
        i = e + 1
    return out
