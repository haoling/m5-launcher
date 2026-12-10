#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "pillow>=12.3.0",
# ]
# ///
"""リーダー用に本を変換する（.txt / .epub / .pdf → .m5b）。変換ページ（web/convert.html）のコマンド版。

m5-launcher（https://github.com/haoling/m5-launcher）の一部。変換ページからもダウンロードできる。
形式は apps/reader/m5book.py の先頭を参照。中身はブラウザ版（web/convert.js）と同じにしてある。

  本文   UTF-8。\\x01 画像番号 \\x02 は画像のページ、\\x0c は改ページ、
         \\x03 親文字 \\x04 ふりがな \\x05 はふりがな（ルビ）
  画像   端末の画面に収まる大きさのベースライン JPEG
  フォント VLW 形式（本で使う字だけ。8 ビットの濃淡つき）。JIS 第1水準の字は共通フォント（下を参照）にあるので入れない

いるもの:
  Python 3.8 以上と Pillow（pip install pillow）
  PDF を変換するときは PyMuPDF も（pip install pymupdf）

使い方:
  python3 m5book-convert.py book.epub                     # book.m5b ができる（M5Paper 向け）
  python3 m5book-convert.py -d core2 a.txt b.pdf -o out/  # M5Core2 向けに、out/ へ
  python3 m5book-convert.py --vertical novel.txt          # 縦書き
  python3 m5book-convert.py --sizes 16,24 book.epub       # フォントの大きさ
  python3 m5book-convert.py --family mincho book.epub     # 明朝だけ入れる（ゴシックだけなら gothic）
  python3 m5book-convert.py --font 游明朝=/path/to/yumin.ttf --font Gothic=gothic.ttc#1 book.txt
  python3 m5book-convert.py --no-fonts book.txt           # フォントを入れない（端末の内蔵フォントだけ）
  python3 m5book-convert.py --ruby off book.txt           # ふりがなを出さない
  python3 m5book-convert.py --no-shared book.txt          # 共通フォントを使わず、本で使う字を全部入れる
  python3 m5book-convert.py --split novel.epub            # 連載中の小説: 250 KB ほどずつのファイルに分ける
  python3 m5book-convert.py -y --split novel.epub         # 前に作ったファイルを確かめずに上書き・削除する

上書き:
  前に作った .m5b・.m5b1, … ・.m5bf があって中身が変わるとき（と、もう要らなくなったファイルを消すとき）は、
  ファイルの一覧を出して、上書き・削除してよいか聞く。y 以外ならその本は書かない。-y を付けると聞かない。
  入力が端末でない（パイプ・cron など）ときは聞けないので、-y が無ければその本は書かない。
  中身が同じファイルは書き込まない（日付も変わらない）。

分ける（--split）:
  章を頭から順に詰めていき、目安の大きさ（既定 250 KB）を超えたら次のファイルにする（章の途中では切らない）。
  novel.m5b（目次）と novel.m5b1, novel.m5b2, … （中身）ができる。リーダーのファイル一覧には .m5b だけが出て、
  読むと .m5b1 → .m5b2 … と続けて読める。フォント（本全体で使う字のうち、共通フォントに無い字）は
  novel.m5bf に 1 つにまとめ、中身のファイルには入れない。novel.m5bf は、新しい字が増えたときだけ変わる。
  ファイルは圧縮しない（送るときに圧縮する）。
  前の章が変わらなければ、何度変換しても前のファイルは同じものになるので、話が増えたときに送り直すのは
  目次と最後のファイル（と新しくできたファイル、新しい字が増えたら .m5bf）だけで済む（m5-inbox-send.py send novel.m5b が、端末に
  同じものがあるファイルは送らない）。テキストファイルは、改ページ（［＃改ページ］など）で章に区切る。
  1 つのファイルに収まるときは、ふつうの .m5b になる。

フォント:
  明朝・ゴシックは Noto Serif JP・Noto Sans JP（SIL Open Font License 1.1）。配信元（--site。既定は
  m5-launcher の GitHub Pages）から取ってきて、~/.cache/m5book-convert/ に置いておく。
  --family mincho（明朝）/ --family gothic（ゴシック）で、どちらかに絞れる。
  --font 名前=ファイル で、手持ちのフォントも入れられる（何度でも。名前は端末のメニューに出る）。
  ファイルは TTF / OTF / TTC。TTC の中の何番目かは「ファイル#番号」。「名前=ファイル1,ファイル2」の
  ように並べると、前のファイルに無い字を後ろのファイルから取る。--font だけなら Noto は入れない
  （一緒に入れるなら --family も付ける）。

共通フォント:
  明朝・ゴシックの、JIS 第1水準の字（ASCII・かな・記号と第1水準の漢字）は、本には入れない。
  端末は、配信元に置いてある共通フォント（jis1-mincho-24h.vlw など）をアプリ同期で microSD の /fonts に
  取ってきて、本の字と合わせて使う。本には、それ以外の字だけを入れる。
  共通フォントは大きさ 12・16・20・24・28・32 にある。ほかの大きさと --font のフォントは、今までどおり
  本で使う字を全部入れる。--no-shared なら、明朝・ゴシックも全部入れる（共通フォントは要らない）。

ふりがな:
  青空文庫の《》（｜親文字《ふりがな》・漢字《ふりがな》）、小説投稿サイトの |親文字《ふりがな》、
  EPUB の <ruby> は、端末で字の上（縦書きは右）に小さく出す。--ruby で決める。
    font     ふりがな用に、本文の半分の大きさのフォントも入れる（ふりがなに使う字だけ。既定）
    builtin  フォントは入れず、端末の内蔵 12 ドットで描く（横書きだけ。縦書きでは出ない）
    off      ふりがなを出さない

できた .m5b を端末へ送るには、送信ページのコマンド版（m5-inbox-send.py send book.m5b）が使える。
"""

import argparse
import hashlib
import html.parser
import io
import json
import os
import re
import struct
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("Pillow が必要です: pip install pillow")

MAGIC = b"M5BOOK\x00\x01"
MAGIC2 = b"M5BOOK\x00\x02"  # 共通フォントを使う本（古いリーダーでは開けないようにする）
DEVICES = {"paper": (540, 960), "core2": (320, 240)}
DEFAULT_SIZES = {"paper": [20, 24, 28], "core2": [12, 16, 20]}

# --family に書く名前 → 端末のメニューに出る名前
FAMILIES = {"mincho": "明朝", "gothic": "ゴシック"}
DEFAULT_SITE = "https://haoling.github.io/m5-launcher/"
CACHE = Path.home() / ".cache" / "m5book-convert"


def log(msg):
    print(msg, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- テキスト


def decode_text(b):
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace")
    if b[:2] == b"\xff\xfe":
        return b[2:].decode("utf-16-le", "replace")
    if b[:2] == b"\xfe\xff":
        return b[2:].decode("utf-16-be", "replace")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("cp932", "replace")


def clean(s):
    """端末で印として使う制御文字を本文から消す"""
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)


# 本文の中のふりがなの印: \x03 親文字 \x04 ふりがな \x05
RUBY_RE = re.compile(r"\x03([^\x03-\x05]*)\x04([^\x03-\x05]*)\x05")
RUBY_BAR_RE = re.compile(r"[｜|]([^｜|《》\n]{1,50})《([^《》\n]{1,60})》")
RUBY_KANJI_RE = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff々〆〇ヶ]+)《([^《》\n]{1,60})》")


def ruby(base, reading):
    return f"\x03{base}\x04{reading}\x05" if base and reading else base


def drop_ruby(s):
    """ふりがなを外して、親文字だけにする"""
    return RUBY_RE.sub(r"\1", s)


def ruby_chars(sections):
    """ふりがなに使っている字"""
    out = set()
    for sec in sections:
        for m in RUBY_RE.finditer(sec):
            out.update(ord(c) for c in m.group(2) if 0x20 <= ord(c) <= 0xFFFF)
    return sorted(out)


def ruby_sizes(sizes, nchars):
    """ふりがな用のフォントの大きさ（本文の半分。小さすぎると読めないので 8 から）"""
    return sorted({max(8, round(s / 2)) for s in sizes}) if nchars else []


def aozora(s):
    """青空文庫の書式を、読むのに邪魔にならない形にする

    ルビ（｜親文字《ふりがな》、漢字《ふりがな》）はふりがなの印にし、注記［＃…］は外し、
    改ページの注記は \\x0c にする。小説投稿サイトの書き方の、半角 | で始まるルビ
    （|親文字《ふりがな》）と、傍点の《《…》》（字だけ残す）も読む。
    """
    if "記号について" in s[:8192]:
        a = s.find("\n-----")
        b = s.find("\n-----", a + 6) if 0 <= a < 8192 else -1
        if 0 <= b < a + 8192:
            e = s.find("\n", b + 6)
            s = s[: a + 1] + (s[e + 1 :] if e >= 0 else "")
    s = re.sub(r"［＃(改ページ|改丁|改見開き|改段)］", "\x0c", s)
    s = re.sub(r"《《([^《》\n]{1,60})》》", r"\1", s)
    s = RUBY_BAR_RE.sub(lambda m: ruby(m.group(1), m.group(2)), s)
    s = RUBY_KANJI_RE.sub(lambda m: ruby(m.group(1), m.group(2)), s)
    s = re.sub(r"《[^》\n]{0,60}》", "", s)
    s = re.sub(r"［＃[^］\n]{0,150}］", "", s)
    return s.replace("｜", "")


def tidy(s):
    """行頭・行末の空白をそろえ、空行は 1 行までにする"""
    s = re.sub(r"[ \t]+\n", "\n", s)
    s = re.sub(r"\n[ \t]+", "\n", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def from_text(path):
    s = decode_text(path.read_bytes())
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    # 改ページ（\x0c）だけは残して、ほかの制御文字を消す（ふりがなの印を付ける前に）
    s = clean(s.replace("\x0c", "\ue000")).replace("\ue000", "\x0c")
    if path.suffix.lower() in (".txt", ".text"):
        s = aozora(s)
    return {"title": path.stem, "source": "txt", "sections": [s], "images": []}


# ---------------------------------------------------------------- 画像


def image_to_jpeg(img, w, h, quality=85):
    """透明な所は白にして、w × h のベースライン JPEG にする"""
    if img.mode in ("RGBA", "LA", "P", "PA"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    elif img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    if img.size != (w, h):
        img = img.resize((w, h), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, progressive=False, optimize=True)
    return {"data": buf.getvalue(), "w": w, "h": h}


def jpeg_info(data):
    """ベースライン JPEG（グレーか YCbCr）なら (幅, 高さ)。それ以外は None（ブラウザ版の jpegInfo() と同じ）"""
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        m = data[i + 1]
        if m == 0xFF:
            i += 1
            continue
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if m == 0xD9 or m == 0xDA:
            return None  # 大きさの前に絵が始まった
        (n,) = struct.unpack(">H", data[i + 2 : i + 4])
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            if m not in (0xC0, 0xC1) or i + 10 > len(data):
                return None  # プログレッシブなど（端末では描けない）
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return (w, h) if data[i + 9] in (1, 3) and w and h else None
        i += 2 + n
    return None


def to_jpeg(data, max_w, max_h):
    """画面に収まる大きさの JPEG にする。大きくはしない。

    もとからベースライン JPEG で画面に収まるものは、作り直さずにそのまま入れる
    （どの道具・版で変換しても同じものになり、分けた本の更新で送り直さずに済む）"""
    wh = jpeg_info(data)
    if wh and wh[0] <= max_w and wh[1] <= max_h:
        return {"data": data, "w": wh[0], "h": wh[1]}
    img = Image.open(io.BytesIO(data))
    img.load()
    w0, h0 = img.size
    s = min(1, max_w / w0, max_h / h0)
    return image_to_jpeg(img, max(1, round(w0 * s)), max(1, round(h0 * s)))


def blank_jpeg():
    return image_to_jpeg(Image.new("RGB", (8, 8), (255, 255, 255)), 8, 8)


# ---------------------------------------------------------------- EPUB

BLOCK = set(
    "p div br h1 h2 h3 h4 h5 h6 li tr blockquote section article dt dd hr pre figure "
    "figcaption table ul ol aside header footer nav".split()
)
SKIP = {"head", "script", "style", "rt", "rp", "rtc", "title"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


def join_path(base, href):
    href = urllib.parse.unquote(href.split("#")[0])
    parts = base.split("/")[:-1]
    for p in href.split("/"):
        if p == "..":
            if parts:
                parts.pop()
        elif p and p != ".":
            parts.append(p)
    return "/".join(parts)


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


class TextWalker(html.parser.HTMLParser):
    """XHTML から本文を取り出す（ブラウザ版の walk() と同じ規則）"""

    def __init__(self, on_image):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.stack = []
        self.on_image = on_image
        # 読んでいる <ruby> の中身: {"out": 組にしたもの, "base": 親文字, "rt": ふりがな（<rt> の中だけ）}
        self.ruby = None

    @staticmethod
    def norm(t):
        return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]", " ", t))

    def skipping(self):
        return any(n in SKIP for n in self.stack)

    def newline(self, force=False):
        last = self.out[-1] if self.out else "\n"
        if force or not re.search(r"\n\s*\Z", last):
            self.out.append("\n")

    def handle_starttag(self, tag, attrs):
        name = tag.split(":")[-1].lower()
        if name == "ruby" and self.ruby is None and not self.skipping():
            self.ruby = {"out": [], "base": [], "rt": None}
            self.stack.append(name)
            return
        if name == "rt" and self.ruby is not None and not self.skipping():
            self.ruby["rt"] = []
            self.stack.append(name)
            return
        if self.skipping():
            if name not in VOID:
                self.stack.append(name)
            return
        if name in ("img", "image"):
            a = dict(attrs)
            src = a.get("src") or a.get("href") or a.get("xlink:href")
            if src:
                ref = self.on_image(src)
                if ref is not None:
                    self.newline()
                    self.out.append("\x01%d\x02\n" % ref)
            if name == "image":
                self.stack.append(name)
            return
        if name == "br":
            self.newline(True)
            return
        if name in VOID:
            if name in BLOCK:
                self.newline()
            return
        if name in BLOCK:
            self.newline()
        self.stack.append(name)

    def handle_endtag(self, tag):
        name = tag.split(":")[-1].lower()
        if name not in self.stack:
            return
        r = self.ruby
        if r is not None and name == "rt" and r["rt"] is not None:
            r["out"].append(ruby(self.norm("".join(r["base"])).strip(), self.norm("".join(r["rt"])).strip()))
            r["base"] = []
            r["rt"] = None
        elif r is not None and name == "ruby":
            self.out.append("".join(r["out"]) + self.norm("".join(r["base"])))
            self.ruby = None
        while self.stack:
            n = self.stack.pop()
            if n in BLOCK and not self.skipping() and n not in SKIP:
                self.newline()
            if n == name:
                break

    def handle_data(self, data):
        # 端末で印に使う制御文字は消しておく（改行・タブは残す）
        data = re.sub(r"[\x00-\x08\x0b-\x1f]", "", data)
        r = self.ruby
        if r is not None and r["rt"] is not None:
            r["rt"].append(data)
            return
        if self.skipping():
            return
        if r is not None:
            r["base"].append(data)
            return
        if "pre" not in self.stack:
            data = re.sub(r"\s+", " ", data)
        self.out.append(data)


def from_epub(path, opt):
    z = zipfile.ZipFile(path)
    names = set(z.namelist())

    def read(p):
        return z.read(p).decode("utf-8", "replace")

    container = ET.fromstring(z.read("META-INF/container.xml"))
    rootfile = next((e for e in container.iter() if local(e.tag) == "rootfile"), None)
    opf_path = rootfile.get("full-path") if rootfile is not None else None
    if not opf_path:
        raise ValueError("EPUB の目録（OPF）が見つかりません")
    opf = ET.fromstring(z.read(opf_path))
    title = next((e.text.strip() for e in opf.iter() if local(e.tag) == "title" and e.text and e.text.strip()), None)
    items = {}
    spine = None
    refs = []
    for e in opf.iter():
        t = local(e.tag)
        if t == "item":
            items[e.get("id")] = join_path(opf_path, e.get("href") or "")
        elif t == "spine" and spine is None:
            spine = e
        elif t == "itemref":
            refs.append(e.get("idref"))
    rtl = spine is not None and spine.get("page-progression-direction") == "rtl"
    refs = [items[r] for r in refs if r in items and items[r] in names]

    images = []
    image_index = {}
    sections = []
    for n, p in enumerate(refs):
        log(f"本文 {n + 1} / {len(refs)}")
        pending = []

        def on_image(src, base=p, pending=pending):
            ip = join_path(base, src)
            if ip not in names:
                return None
            if ip not in image_index:
                image_index[ip] = len(images)
                images.append(None)
                pending.append(ip)
            return image_index[ip]

        w = TextWalker(on_image)
        w.feed(read(p))
        w.close()
        for ip in pending:
            raw = z.read(ip)
            try:
                im = to_jpeg(raw, opt["max_w"], opt["max_h"])
            except Exception as e:  # SVG など Pillow で読めない画像
                log(f"画像を変換できませんでした: {ip}（{e}）")
                im = blank_jpeg()
            im["src"] = len(raw)  # 分けるときは元の大きさで数える（道具によらず同じ所で分かれる）
            images[image_index[ip]] = im
        # 印（画像の \x01 \x02、ふりがなの \x03〜\x05）は残し、それ以外の制御文字を消す
        text = tidy(re.sub(r"[\x00\x06-\x08\x0b\x0c\x0e-\x1f]", "", "".join(w.out)))
        sections.append(text + "\x0c")
    if not sections:
        raise ValueError("EPUB に本文がありません")
    return {"title": title or path.stem, "rtl": rtl, "source": "epub", "sections": sections, "images": images}


# ---------------------------------------------------------------- PDF

END_CHARS = re.compile(r"[。」』！？.!?:）]$")


def join_lines(lines):
    """PDF の行を段落にまとめる。短い行や「。」で終わる行で段落を切る"""
    if not lines:
        return ""
    longest = max(len(l) for l in lines)
    out = ""
    for l in lines:
        out += l
        if len(l) < longest * 0.8 or END_CHARS.search(l):
            out += "\n"
        elif re.search(r"[\x21-\x7e]$", l):
            out += " "
    return out


def from_pdf(path, opt):
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # 古い PyMuPDF
        except ImportError:
            fitz = None
    if fitz is None:
        raise ValueError("PDF の変換には PyMuPDF が必要です: pip install pymupdf")
    doc = fitz.open(str(path))
    if doc.needs_pass:
        raise ValueError("暗号化された PDF は変換できません")
    title = ((doc.metadata or {}).get("title") or "").strip() or None
    if title and title.lower() == "untitled":
        title = None
    sections = []
    images = []
    for i, page in enumerate(doc):
        log(f"ページ {i + 1} / {doc.page_count}")
        d = page.get_text("dict")
        lines = []
        for block in d.get("blocks", []):
            for line in block.get("lines", []):
                t = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                if t:
                    lines.append(t)
        chars = sum(len(l) for l in lines)
        if opt["pdf_images"] or chars < 30:
            # 文字がほとんど無いページ（スキャン・マンガ・図）は、ページを画像にする
            r = page.rect
            scale = min(opt["max_w"] / r.width, opt["max_h"] / r.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            images.append(image_to_jpeg(img, pix.width, pix.height))
            sections.append("\x01%d\x02\x0c" % (len(images) - 1))
        else:
            sections.append(tidy(clean(join_lines(lines))) + "\x0c")
    return {"title": title or path.stem, "source": "pdf", "sections": sections, "images": images}


# ---------------------------------------------------------------- フォント（VLW）


def chars_of(sections):
    """本で使っている字（基本多言語面のみ。VLW は 16 ビットの字コード）"""
    s = set(range(0x20, 0x7F))
    for sec in sections:
        for ch in sec:
            c = ord(ch)
            if 0x20 <= c <= 0xFFFF and not (0x7F <= c < 0xA0):
                s.add(c)
    return sorted(s)


def jis1_codes():
    """共通フォントに入れる字: ASCII と、JIS X 0208 の 1〜47 区（記号・英数字・かな・ギリシャ・キリル・
    罫線・第1水準の漢字）。Shift_JIS（CP932）の 0x8140〜0x9872 を 1 字ずつ読んで決める。
    〜 などは読み方で字が変わるので、両方入れる。共通フォントを作るとき（tools/make_shared_fonts.py）に使い、
    変換するときは、配信元の fonts/index.json に書いてある字を使う。"""
    s = set(range(0x20, 0x7F))
    for hi in range(0x81, 0x99):
        for lo in range(0x40, 0xFD):
            if lo == 0x7F or (hi << 8 | lo) > 0x9872:
                continue
            try:
                ch = bytes((hi, lo)).decode("cp932")
            except UnicodeDecodeError:
                continue
            if len(ch) == 1 and ord(ch) != 0xFFFD:
                s.add(ord(ch))
    s.update(map(ord, "〜～‖∥－−￢¬—―"))
    return s


class Site:
    """配信元（GitHub Pages か、tools/build_site.py で作ったフォルダ）の、共通フォントと Noto"""

    def __init__(self, base):
        self.base = base if base.endswith("/") else base + "/"
        self.index = json.loads(self.get("fonts/index.json"))
        self.codes = {ord(c) for c in self.index["chars"]}
        self.fonts = {(f["family"], f["size"], f["writing"]): f["file"] for f in self.index["fonts"]}

    def get(self, rel):
        if self.base.startswith(("http://", "https://")):
            with urllib.request.urlopen(self.base + rel, timeout=60) as r:
                return r.read()
        return Path(self.base, rel).read_bytes()

    def ttf(self, fid):
        """Noto のフォントファイルを取ってきて、そのパスを返す（中身のハッシュで覚えておく）"""
        fam = next(f for f in self.index["families"] if f["id"] == fid)
        path = CACHE / f"{fam['ttf_sha256'][:12]}-{fam['ttf']}"
        if not path.exists():
            log(f"{fam['ttf']} を取ってきています…")
            data = self.get("fonts/" + fam["ttf"])
            if hashlib.sha256(data).hexdigest() != fam["ttf_sha256"]:
                raise ValueError(f"{fam['ttf']} の中身が違います")
            CACHE.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(path)
        return str(path)

    def shared(self, fid, size, vertical):
        """共通フォントのファイル名（無ければ None）"""
        return self.fonts.get((fid, size, "vertical" if vertical else "horizontal"))


# 縦書きで横に寝かせて置く字（英数字・長音・ダッシュ・リーダー・かっこなど）
SIDEWAYS = set("ー―—‐－─…‥⋯～〜「」『』（）【】［］〔〕｛｝〈〉《》＜＞＝→←⇒")
# 縦書きで、1 桁だけの半角数字を全角にする（全角の字は立てて置くので、横に寝ない）。
# 2 桁以上の数字はそのまま（横に寝かせて置く）。画像の印（\x01 番号 \x02）の番号は変えない。
_LONE_DIGIT = re.compile(r"(?<![0-9０-９\x01])[0-9](?![0-9０-９\x02])")


def upright_digits(s):
    return _LONE_DIGIT.sub(lambda m: chr(ord(m.group()) + 0xFEE0), s)


# 縦書きで字の枠の右上に寄せる字と、少し右上に寄せる字（小さい仮名）
PUNCT = set("、。，．")
SMALL = set("ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ")
THRESH = [0] * 9 + [255] * 247  # 濃さ 8 以下は字の外とみなす（範囲を決めるときだけ）


def load_font(spec, size):
    p, _, idx = spec.partition("#")
    return ImageFont.truetype(p, size, index=int(idx) if idx else 0)


class FaceChain:
    """フォントファイルを並べたもの。前のファイルに無い字は後ろから取る"""

    def __init__(self, specs, size):
        self.fonts = [load_font(s, size) for s in specs]
        self.size = size
        self.notdef = [self._sig(f, "\uffff") for f in self.fonts]  # 無い字の形

    def _sig(self, font, ch):
        m = font.getmask(ch)
        return (m.size, bytes(m), round(font.getlength(ch)))

    def pick(self, ch):
        if len(self.fonts) == 1:
            return self.fonts[0]
        for f, nd in zip(self.fonts, self.notdef):
            if self._sig(f, ch) != nd:
                return f
        return self.fonts[0]


def draw_glyph(font, ch, x, y, S):
    """S × S に字を描いて、色の付いた範囲を切り出す（(x, y) はベースラインの左端）"""
    im = Image.new("L", (S, S), 0)
    ImageDraw.Draw(im).text((x, y), ch, font=font, fill=255, anchor="ls")
    box = im.point(THRESH).getbbox()
    if not box:
        return None
    x0, y0, x1, y1 = box
    x1 = min(x1, x0 + 255)
    return x0, y0, im.crop((x0, y0, x1, y1))


def make_vlw(codes, specs, size, vertical=False):
    """字を描いて VLW フォントを作る（ブラウザ版の makeVlw() と同じ規則）。

    縦書き: 端末がキャンバスを右に 90 度回して描くので、漢字・かななどは左に 90 度回して入れ、
    送り幅は字の大きさにする。英数字や SIDEWAYS の字は回さない（画面では横に寝て見える）。
    """
    ck = (tuple(specs), size)
    chain = _chains.get(ck)
    if chain is None:
        chain = _chains[ck] = FaceChain(specs, size)
    S = size * 3
    ox = size
    base = size * 2
    f0 = chain.fonts[0]
    ascent = max(1, round(-f0.getbbox("d", anchor="ls")[1]))
    descent = max(0, round(f0.getbbox("p", anchor="ls")[3]))
    bl = round(size * 0.88)
    if vertical:
        ascent, descent = size, 0

    glyphs = []
    for code in codes:
        gk = (ck, vertical, code)
        g = _glyphs.get(gk)
        if g is None:
            g = _glyphs[gk] = _glyph(chain, code, size, vertical, S, ox, base, bl, ascent)
        glyphs.append(g)
    glyphs.sort(key=lambda g: g["code"])  # M5GFX は字コードの順に並んでいる前提で探す

    out = bytearray(struct.pack(">6i", len(glyphs), 11, size, 0, ascent, descent))
    for g in glyphs:
        out += struct.pack(">7i", g["code"], g["h"], g["w"], g["adv"], g["dy"], g["dx"], 0)
    for g in glyphs:
        out += g["bits"]
    return bytes(out)


# 分けて作ると同じ字を何度も描くので、作ったフォントと字形を覚えておく
_chains = {}
_glyphs = {}


def _glyph(chain, code, size, vertical, S, ox, base, bl, ascent):
    """1 字の字形（make_vlw() から。縦書きは左に 90 度回す）"""
    ch = chr(code)
    font = chain.pick(ch)
    width = font.getlength(ch)
    blank = code in (0x20, 0x3000)
    upright = vertical and code >= 0x80 and ch not in SIDEWAYS
    adv = round(width)
    if vertical and code == 0x20:
        adv = round(size / 2)
    elif upright:
        adv = size
    g = {"code": code, "w": 0, "h": 0, "adv": min(255, max(0, adv)), "dx": 0, "dy": 0, "bits": b""}
    if not blank:
        if upright:
            sx = (size - width) / 2
            sy = 0
            if ch in PUNCT:
                sx += size / 2
                sy -= size / 2
            elif ch in SMALL:
                sx += size / 8
                sy -= size / 8
            r = draw_glyph(font, ch, ox + sx, ox + bl + sy, S)
            if r:
                x0, y0, im = r
                rot = im.transpose(Image.ROTATE_90)  # 左に 90 度
                xb, yb = x0 - ox, y0 - ox
                g.update(w=rot.width, h=rot.height, bits=rot.tobytes())
                g["dx"] = max(-128, min(127, yb))
                g["dy"] = ascent - (size - 1 - (xb + im.width - 1))
        else:
            by = ox + bl if vertical else base
            r = draw_glyph(font, ch, ox, by, S)
            if r:
                x0, y0, im = r
                g.update(w=im.width, h=im.height, bits=im.tobytes())
                g["dx"] = max(-128, min(127, x0 - ox))
                g["dy"] = ascent - (y0 - ox) if vertical else by - y0
    return g


# ---------------------------------------------------------------- まとめる

MAGIC_INDEX = b"M5BOOK\x00\x08"  # 分けた本の目次（.m5b。フォントは .m5bf にまとめたもの。圧縮しない）
MAGIC_FONTS = b"M5BOOK\x00\x06"  # 分けた本のフォント（.m5bf）
MAGIC_PART = b"M5BOOK\x00\x04"  # 分けた本の中身（.m5b1, .m5b2, …）
SPLIT_KB = 250  # 分けるときの 1 ファイルの目安
IMAGE_RE = re.compile(r"\x01(\d+)\x02")


def blob(magic, meta, parts):
    head = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return magic + struct.pack("<I", len(head)) + head + b"".join(parts)


class Packer:
    """中身を並べて、見出しに書く位置（見出しの後ろからのバイト数）を返す"""

    def __init__(self):
        self.parts = []
        self.off = 0

    def add(self, data):
        at = self.off
        self.parts.append(data)
        self.off += len(data)
        return at


def font_entry(f):
    """見出しに書くフォントの説明（中身の位置は除く）"""
    e = {"name": f["name"], "size": f["size"]}
    if f.get("base"):
        e["base"] = f["base"]  # 共通フォント（この本のフォントは、それに無い字だけ）
    if f.get("ruby"):
        e["ruby"] = True  # ふりがな用（本文のフォントには選ばない）
    return e


def pack(book, fonts):
    p = Packer()
    meta = {
        "title": book["title"],
        "rtl": bool(book.get("rtl")),
        "source": book["source"],
        "writing": book.get("writing") or "horizontal",
        "ruby": any("\x03" in s for s in book["sections"]),
        "sections": [],
        "images": [],
        "fonts": [],
    }
    for s in book["sections"]:
        b = s.encode("utf-8")
        meta["sections"].append([p.add(b), len(b)])
    for im in book["images"]:
        meta["images"].append([p.add(im["data"]), len(im["data"]), im["w"], im["h"]])
    for f in fonts:
        e = font_entry(f)
        e["off"] = p.add(f["data"])
        e["len"] = len(f["data"])
        meta["fonts"].append(e)
    magic = MAGIC2 if any(f.get("base") for f in fonts) else MAGIC
    return blob(magic, meta, p.parts)


def split_ranges(book, target):
    """章を、target バイトほどずつの組に分ける: [(始め, 終わり), …]。

    頭から順に章を足していき、target を超えたらそこで閉じる（章の途中では切らない）。
    前の章が変わらなければ、後ろに章が増えても前の区切りは変わらない。
    画像は元の大きさで数える（道具によらず同じ所で分かれる）。ブラウザ版の splitRanges() と同じ。
    """
    out = []
    start = acc = 0
    seen = set()
    for i, s in enumerate(book["sections"]):
        acc += len(s.encode("utf-8"))
        for m in IMAGE_RE.finditer(s):
            g = int(m.group(1))
            if g not in seen and 0 <= g < len(book["images"]):
                seen.add(g)
                im = book["images"][g]
                acc += im.get("src") or len(im["data"])
        if acc >= target:
            out.append((start, i + 1))
            start, acc, seen = i + 1, 0, set()
    if start < len(book["sections"]):
        out.append((start, len(book["sections"])))
    return out


def pack_part(sections, images, fonts):
    """分けた本の中身の 1 つ。画像の番号は、このファイルの中で数え直す"""
    p = Packer()
    local = {}
    imgs = []

    def renum(m):
        g = int(m.group(1))
        if g not in local:
            local[g] = len(imgs)
            imgs.append(images[g])
        return "\x01%d\x02" % local[g]

    meta = {"sections": [], "images": [], "fonts": []}
    for s in sections:
        b = IMAGE_RE.sub(renum, s).encode("utf-8")
        meta["sections"].append([p.add(b), len(b)])
    for im in imgs:
        meta["images"].append([p.add(im["data"]), len(im["data"]), im["w"], im["h"]])
    for f in fonts:
        meta["fonts"].append([p.add(f["data"]), len(f["data"])])
    return blob(MAGIC_PART, meta, p.parts), len(imgs)


def pack_fonts(fonts):
    """分けた本のフォント（.m5bf）。
    {"fonts": [{"name", "size", "base"?, "ruby"?, "off", "len"}, …]}（並びは目次の "fonts" と同じ）"""
    p = Packer()
    meta = {"fonts": []}
    for f in fonts:
        e = font_entry(f)
        e["off"] = p.add(f["data"])
        e["len"] = len(f["data"])
        meta["fonts"].append(e)
    return blob(MAGIC_FONTS, meta, p.parts)


def make_fonts(sections, opt, all_ruby=False):
    """sections で使う字のフォントを作る。all_ruby なら、ふりがなが無くても、ふりがな用のフォントを
    （字の無いものでも）入れる（分けた本の目次には、いつも同じ並びでフォントを書くため）。
    戻り値の codes は、sections で使う字すべて。"""
    mode = opt.get("ruby") or "font"
    codes = chars_of([drop_ruby(s) for s in sections])
    rcodes = ruby_chars(sections) if mode == "font" else []
    fonts = []
    site = opt.get("site")
    quiet = opt.get("quiet")
    for name, specs, fid in opt["fonts"]:
        for size in opt["sizes"]:
            f = {"name": name, "size": size}
            base = site.shared(fid, size, opt["vertical"]) if (site and fid and opt.get("shared")) else None
            own = codes
            if base:
                f["base"] = base  # 共通フォントにある字は入れない
                own = [c for c in codes if c not in site.codes]
            if not quiet:
                log(f"フォント {name} {size}（{len(own)} 字" + (f"。ほかは共通フォント {base}）" if base else "）"))
            f["data"] = make_vlw(own, specs, size, opt["vertical"])
            fonts.append(f)
        # ふりがな用のフォント（本文の半分の大きさ。ふりがなに使う字だけ）
        rsizes = ruby_sizes(opt["sizes"], 1) if (all_ruby and mode == "font") else ruby_sizes(opt["sizes"], len(rcodes))
        for size in rsizes:
            if not quiet:
                log(f"ふりがな用のフォント {name} {size}（{len(rcodes)} 字）")
            fonts.append({"name": name, "size": size, "ruby": True, "data": make_vlw(rcodes, specs, size, opt["vertical"])})
    return fonts, codes


def convert(path, opt):
    """本を変換する。戻り値: ([(ファイル名の後ろ（"" / "1" / "2" …）, 中身)], 情報)。

    opt["split"]（バイト数）があれば、章をその大きさほどずつに分けて、目次（.m5b）と
    中身（.m5b1, .m5b2, …）にする。1 つに収まるときは、ふつうの .m5b にする。
    """
    ext = path.suffix.lower()
    if ext == ".epub":
        book = from_epub(path, opt)
    elif ext == ".pdf":
        book = from_pdf(path, opt)
    else:
        book = from_text(path)
    book["writing"] = "vertical" if opt["vertical"] else "horizontal"
    if opt["vertical"]:
        book["sections"] = [upright_digits(s) for s in book["sections"]]
    if (opt.get("ruby") or "font") == "off":
        book["sections"] = [drop_ruby(s) for s in book["sections"]]
    if opt.get("split") and book["source"] == "txt":
        # テキストは 1 章なので、改ページ（青空文庫の［＃改ページ］など）で章に分けてから分ける
        book["sections"] = [s for s in re.split(r"(?<=\x0c)", "".join(book["sections"])) if s]
    ranges = split_ranges(book, opt["split"]) if opt.get("split") else []
    info = {
        "sections": len(book["sections"]),
        "images": len(book["images"]),
        "rubies": sum(len(RUBY_RE.findall(s)) for s in book["sections"]),
        "parts": 0,
    }
    if len(ranges) < 2:
        fonts, codes = make_fonts(book["sections"], opt)
        info.update(
            chars=len(codes),
            fonts=len(fonts),
            font_bytes=sum(len(f["data"]) for f in fonts),
            shared=sorted({f["base"] for f in fonts if f.get("base")}),
        )
        return [("", pack(book, fonts))], info

    # 分ける
    files = []
    parts = []
    entries = None
    font_bytes = 0
    chars = set()
    # フォントは本全体の字で作り、.m5bf に 1 つにまとめる（中身のファイルには入れない）。
    # 新しい字が増えなければ同じものになるので、送り直さずに済む
    fonts, codes = make_fonts(book["sections"], opt, all_ruby=True)
    chars.update(codes)
    entries = [font_entry(f) for f in fonts]
    font_bytes = sum(len(f["data"]) for f in fonts)
    fdata = pack_fonts(fonts)
    for k, (a, b) in enumerate(ranges):
        secs = book["sections"][a:b]
        data, nimg = pack_part(secs, book["images"], [])
        files.append((str(k + 1), data))
        parts.append([b - a, nimg, len(data), hashlib.sha256(data).hexdigest()])
        log(f"{k + 1} / {len(ranges)}: 章 {a + 1}〜{b}（{human(len(data))}）")
    meta = {
        "title": book["title"],
        "rtl": bool(book.get("rtl")),
        "source": book["source"],
        "writing": book["writing"],
        "ruby": any("\x03" in s for s in book["sections"]),
        "fonts": entries,
        "fontfile": [len(fdata), hashlib.sha256(fdata).hexdigest()],
        "parts": parts,
    }
    log(f"フォント: {human(len(fdata))}（.m5bf）")
    files.insert(0, ("", blob(MAGIC_INDEX, meta, [])))
    files.append(("f", fdata))
    info.update(
        chars=len(chars),
        fonts=len(entries),
        font_bytes=font_bytes,
        shared=sorted({e["base"] for e in entries if e.get("base")}),
        parts=len(ranges),
    )
    return files, info


def human(n):
    return f"{n / 1024:.0f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB"


def parse_font(arg):
    name, sep, files = arg.partition("=")
    if not sep or not name or not files:
        raise argparse.ArgumentTypeError("名前=ファイル の形で指定してください")
    specs = [s for s in files.split(",") if s]
    for s in specs:
        if not os.path.exists(s.partition("#")[0]):
            raise argparse.ArgumentTypeError(f"フォントファイルがありません: {s}")
    return name, specs


def parse_family(arg):
    names = []
    for a in arg.split(","):
        a = a.strip()
        if not a:
            continue
        name = FAMILIES.get(a.lower())
        if not name:
            raise argparse.ArgumentTypeError(f"知らない種類です: {a}（mincho か gothic）")
        names.append(name)
    return names


def plan_output(dest, files, info):
    """書き込むファイルを決める。戻り値: (書くもの [(パス, 中身)], そのうち上書きするもの [パス], 消すもの [パス])。

    中身が同じファイルは書かない（日付も変わらない）。前に作ったときの、もう要らない中身（.m5b<番号>）と、
    分けなかったときの .m5bf は消す。"""
    writes = []
    overwrites = []
    for suffix, data in files:
        p = Path(str(dest) + suffix)
        if p.exists():
            if p.is_file() and p.read_bytes() == data:
                continue
            overwrites.append(p)
        writes.append((p, data))
    removes = []
    k = info["parts"] + 1
    while Path(f"{dest}{k}").exists():
        removes.append(Path(f"{dest}{k}"))
        k += 1
    if not info["parts"] and Path(f"{dest}f").exists():
        removes.append(Path(f"{dest}f"))
    return writes, overwrites, removes


def confirm(overwrites, removes):
    """上書き・削除してよいか聞く。端末から動かしていないとき（入力がパイプなど）は、聞けないので None"""
    for p in overwrites:
        log(f"  上書き: {p}")
    for p in removes:
        log(f"  削除:   {p}")
    if not sys.stdin.isatty():
        log("前に作ったファイルを上書き・削除することになります。確かめずに進めるなら -y を付けてください")
        return None
    what = "・".join(w for w, l in (("上書き", overwrites), ("削除", removes)) if l)
    try:
        ans = input(f"{what}してよいですか？ [y/N] ")
    except EOFError:
        ans = ""
    return ans.strip().lower() in ("y", "yes")


def main():
    ap = argparse.ArgumentParser(
        description="テキスト・EPUB・PDF を、リーダーアプリ用の .m5b に変換する",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("使い方:", 1)[1],
    )
    ap.add_argument("files", nargs="+", type=Path, help=".txt / .epub / .pdf（ほかの拡張子はテキストとして読む）")
    ap.add_argument("-d", "--device", choices=DEVICES, default="paper", help="端末（画像の大きさと、大きさの既定が決まる。既定 paper）")
    ap.add_argument("-o", "--out", type=Path, help="出力先のフォルダ（既定は元のファイルと同じ所）")
    ap.add_argument("--vertical", action="store_true", help="縦書きにする")
    ap.add_argument("--sizes", help="フォントの大きさ（カンマ区切り。既定 paper 20,24,28 / core2 12,16,20）")
    ap.add_argument("--font", action="append", type=parse_font, metavar="名前=ファイル", help="手持ちのフォントも入れる（何度でも）")
    ap.add_argument(
        "--family", action="append", type=parse_family, metavar="mincho|gothic",
        help="入れる Noto フォント（mincho＝明朝・gothic＝ゴシック。カンマ区切りでも。既定は両方）",
    )
    ap.add_argument("--no-fonts", action="store_true", help="フォントを同梱しない（端末の内蔵フォントだけで読む）")
    ap.add_argument(
        "--ruby", choices=("font", "builtin", "off"), default="font",
        help="ふりがな（font＝本文の半分の大きさのフォントも入れる・builtin＝端末の内蔵 12 ドットで描く・off＝出さない。既定 font）",
    )
    ap.add_argument(
        "--no-shared", action="store_true",
        help="共通フォント（JIS 第1水準の字）を使わず、本で使う字を全部本に入れる",
    )
    ap.add_argument("--site", default=DEFAULT_SITE, help=f"Noto と共通フォントの配信元（URL かフォルダ。既定 {DEFAULT_SITE}）")
    ap.add_argument("--pdf-images", action="store_true", help="PDF はすべてのページを画像にする（図や表が多いとき）")
    ap.add_argument(
        "--split", nargs="?", type=int, const=SPLIT_KB, metavar="KB",
        help=f"章をこの大きさほどずつのファイルに分ける（連載中の小説向け。KB を省くと {SPLIT_KB}）",
    )
    ap.add_argument("-y", "--yes", action="store_true", help="前に作ったファイルを、確かめずに上書き・削除する")
    args = ap.parse_args()

    try:
        sizes = [int(s) for s in args.sizes.split(",")] if args.sizes else DEFAULT_SIZES[args.device]
    except ValueError:
        ap.error("--sizes は数をカンマで区切ってください（例: 16,24）")
    if any(not 8 <= s <= 64 for s in sizes):
        ap.error("フォントの大きさは 8〜64 にしてください")
    if args.split is not None and args.split < 16:
        ap.error("--split は 16 KB 以上にしてください")

    families = None
    if args.family:
        families = []
        for names in args.family:
            families += [n for n in names if n not in families]
    site = None
    fonts = []
    if args.no_fonts:
        if args.font or families:
            ap.error("--no-fonts と --font・--family は一緒に使えません")
    else:
        if families or not args.font:
            try:
                site = Site(args.site)
                for fid, name in FAMILIES.items():
                    if name in (families or FAMILIES.values()):
                        fonts.append((name, [site.ttf(fid)], fid))
            except (OSError, ValueError, KeyError, StopIteration) as e:
                ap.error(
                    f"Noto フォントを {args.site} から取ってこられませんでした（{e}）。"
                    "--font 名前=ファイル で手持ちのフォントを指定するか、--no-fonts を付けてください"
                )
        # 同じ名前を --font でも指定したら、そちらを使う
        mine = {name for name, _ in args.font or []}
        fonts = [f for f in fonts if f[0] not in mine] + [(n, specs, None) for n, specs in args.font or []]
    for name, specs, _ in fonts:
        try:
            for s in specs:
                load_font(s, 16)
        except OSError as e:
            ap.error(f"フォントを読めません: {', '.join(specs)}（{e}）")
        log(f"フォント {name}: {', '.join(specs)}")

    w, h = DEVICES[args.device]
    opt = {"max_w": w, "max_h": h, "sizes": sizes, "fonts": fonts, "vertical": args.vertical, "pdf_images": args.pdf_images, "ruby": args.ruby, "shared": not args.no_shared, "site": site, "split": (args.split or 0) * 1024}
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
    failed = 0
    skipped = 0
    shared = set()
    for path in args.files:
        log(f"--- {path}")
        try:
            files, info = convert(path, opt)
            dest = (args.out or path.parent) / (path.stem + ".m5b")
            if dest.resolve() == path.resolve():
                raise ValueError("元のファイルと同じ名前になるので、-o で別のフォルダを指定してください")
            writes, overwrites, removes = plan_output(dest, files, info)
            if (overwrites or removes) and not args.yes:
                ok = confirm(overwrites, removes)
                if not ok:
                    if ok is None:
                        failed += 1  # 聞けなかった（スクリプトから動かしたときに気づけるよう、失敗にする）
                    skipped += 1
                    log("書きませんでした（ファイルはそのままです）")
                    continue
            for p, data in writes:
                p.write_bytes(data)
            for p in removes:
                p.unlink()
            same = len(files) - len(writes)
            if same:
                log(f"中身が同じなので書き込まなかったファイル: {same} 個")
            shared |= set(info["shared"])
            total = sum(len(d) for _, d in files)
            log(
                f"できました: {dest}"
                + (f" と {dest.name}1〜{info['parts']}・{dest.name}f（{info['parts']} 個に分けました。合わせて " if info["parts"] else "（")
                + f"{human(total)}。章 {info['sections']}・画像 {info['images']}・"
                f"字 {info['chars']} 種・" + (f"ふりがな {info['rubies']} 個・" if info["rubies"] else "") + f"フォント {info['fonts']} 個 {human(info['font_bytes'])}）"
            )
        except Exception as e:
            failed += 1
            log(f"エラー: {e}")
    if skipped:
        log(f"上書きしなかった本: {skipped} 冊")
    if shared:
        log(f"共通フォント {'・'.join(sorted(shared))} を使います。端末ではアプリ同期で取ってきます")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
