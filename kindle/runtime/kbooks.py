# Kindle 用: microSD の代わりの置き場（sd/books/）にある本を、Kindle の本棚に 1 冊ずつ並べる。
#
# 本ごとにスクリプトレット /mnt/us/documents/m5kb_<目印>.sh を置き、開くとリーダーでその本を開く
# （sh run.sh reader <本のパス>）。無くなった本のスクリプトレットは消す。
# アプリを終えるたびに run_app.py が呼ぶ（受け取り箱で受け取った本も、終わったときに並ぶ）。
import binascii
import hashlib
import os

EXTS = ("epub", "txt", "text", "md", "m5b")
PREFIX = "m5kb_"


def _docs():
    return os.getenv("M5K_DOCS") or "/mnt/us/documents"


def _walk(real, rel, out, depth=0):
    if depth > 4:
        return
    try:
        it = list(os.ilistdir(real))
    except OSError:
        return
    for e in it:
        name, kind = e[0], e[1]
        if name.startswith("."):
            continue
        if kind == 0x4000:
            _walk(real + "/" + name, rel + "/" + name, out, depth + 1)
        elif "." in name and name.rsplit(".", 1)[1].lower() in EXTS:
            out.append((rel + "/" + name, name.rsplit(".", 1)[0]))


def update(root, sd):
    """root: m5kindle の場所、sd: データの置き場（/sd に当たる所）"""
    docs = _docs()
    try:
        os.stat(docs)
    except OSError:
        return
    books = []
    _walk(sd + "/books", "/sd/books", books)
    want = {}
    icon = root + "/apps/reader/icon.png"
    for path, title in books:
        key = binascii.hexlify(hashlib.sha256(path.encode()).digest()).decode()[:16]
        q = "'" + path.replace("'", "'\\''") + "'"
        text = "\n".join([
            "#!/bin/sh",
            "# Name: " + title.replace("\n", " "),
            "# Author: M5 リーダー",
            "# Icon: " + icon,
            "# DontUseFBInk",
            "exec sh %s/run.sh reader %s" % (root, q),
            "",
        ])
        want[PREFIX + key + ".sh"] = text
    for name in os.listdir(docs):
        if name.startswith(PREFIX) and name.endswith(".sh") and name not in want:
            try:
                os.remove(docs + "/" + name)
            except OSError:
                pass
    for name, text in want.items():
        p = docs + "/" + name
        try:
            with open(p) as f:
                if f.read() == text:
                    continue
        except OSError:
            pass
        with open(p + ".new", "w") as f:
            f.write(text)
        os.rename(p + ".new", p)
