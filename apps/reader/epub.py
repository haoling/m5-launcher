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
        for a in markup.tags(opf, b"item"):
            iid = a.get(b"id")
            href = a.get(b"href")
            if iid and href:
                items[iid] = _join(opf_path, href.decode())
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

    def image(self, ref):
        return self.zip.read(ref.decode())

    def close(self):
        self.zip.close()
