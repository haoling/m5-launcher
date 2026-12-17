#!/usr/bin/env python3
"""マンガアプリ（apps/manga）の試験用の、偽の Ubooquity v3。

本物で確かめた形だけを真似る（2026-12-17 の probe）:
  - OPDS（/ubooquity/opds/...）は Basic 認証
  - フォームログイン: GET / に serversalt と servertime、POST / に login・servertime・hash
    （hash = HMAC-SHA256(key=HMAC-SHA256(key=パスワード, salt), servertime)）でクッキー
  - ページ画像 /ubooquity/pagereader/<id>?page=N&width=W はクッキーが要る（無ければダミーの PNG）
  - しおり /ubooquity/user-api/bookmark?docId=N: GET（未読は 204）・PUT（本文がページ、-1 で読了）・DELETE

  python3 kindle/experiments/fake-ubooquity.py 8765   （ユーザー test / パスワード pass）
巻 101 は 6 ページで、3 ページ目（page=2）が見開き。巻 102 は 4 ページ。
"""
import base64
import hashlib
import hmac
import io
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from PIL import Image, ImageDraw, ImageFont

USER, PASS = "test", "pass"
SALT = "d0809793df2c3be1a77a229781cfe1cdb1a2a"
SESSION = "sess123"
BOOKS = {"101": ("テスト漫画 第01巻", 6, {2}), "102": ("テスト漫画 第02巻", 4, set())}
# 表紙のグリッドを試す、巻の多いシリーズ（201〜214）。表紙は FAKE_COVER_DELAY 秒ずつ遅れて返す
for _i in range(1, max(15, int(os.environ.get("FAKE_SERIES_N", "14")) + 1)):
    BOOKS[str(200 + _i)] = ("ナ [長井作者] 長いシリーズの題名 第%02d巻 (テスト)" % _i, 3, set())
COVER_DELAY = float(os.environ.get("FAKE_COVER_DELAY", "0"))
SERIES_N = int(os.environ.get("FAKE_SERIES_N", "14"))  # 長いシリーズの巻数（一覧のキャッシュと裏の更新の試験で変える）
FEED_DELAY = float(os.environ.get("FAKE_FEED_DELAY", "0"))  # フィードを遅れて返す
PAGE_DELAY = float(os.environ.get("FAKE_PAGE_DELAY", "0"))  # 遅い回線（テザリング）のまね
marks = {}
log = []

FEED_HEAD = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:pse="http://vaemendis.net/opds-pse/ns">
    <id>x</id>
    <title>%s</title>
    <link type="application/atom+xml; profile=opds-catalog; kind=navigation" rel="self" href="/ubooquity/opds/comics/"/>
"""


def nav(title, eid, href):
    return """    <entry>
        <title>%s</title>
        <id>%s</id>
        <content type="html"/>
        <link type="application/atom+xml; profile=opds-catalog; kind=navigation" rel="subsection"
              href="%s"/>
    </entry>
""" % (title, eid, href)


def book(bid):
    title, n, _ = BOOKS[bid]
    return """    <entry>
        <title>%s</title>
        <id>%s</id>
        <updated>2026-04-%02dT10:00:00Z</updated>
        <content type="html">%s&lt;br/&gt;&lt;br/&gt;CBZ (%d.3 MB) &lt;br/&gt;</content>
        <link type="image/jpeg" rel="http://opds-spec.org/image" href="/ubooquity/opds/comics/cover/%s/cov.jpg"/>
        <link type="image/jpeg" rel="http://vaemendis.net/opds-pse/stream" href="/ubooquity/opds/comicreader/%s?page={pageNumber}&amp;width={maxWidth}" pse:count="%d"/>
    </entry>
""" % (title, bid, (int(bid) * 7) % 28 + 1, title, (int(bid) * 13) % 90 + 10, bid, bid, n)


def font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def page_jpeg(bid, n, width):
    spread = n in BOOKS[bid][2]
    ow, oh = (2200, 1560) if spread else (1100, 1560)
    im = Image.new("L", (ow, oh), 255)
    d = ImageDraw.Draw(im)
    d.rectangle((8, 8, ow - 8, oh - 8), outline=0, width=12)
    if spread:
        d.line((ow // 2, 0, ow // 2, oh), fill=0, width=6)
        d.text((ow * 3 // 4, oh // 2), "R%d" % (n + 1), fill=0, font=font(300), anchor="mm")
        d.text((ow // 4, oh // 2), "L%d" % (n + 1), fill=80, font=font(300), anchor="mm")
    else:
        d.text((ow // 2, oh // 2), "P%d" % (n + 1), fill=0, font=font(360), anchor="mm")
        for k in range(8):
            d.rectangle((60 + k * 120, oh - 200, 60 + k * 120 + 100, oh - 100), fill=k * 32)
    w = min(width, ow) if width else ow
    im = im.resize((w, oh * w // ow))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return b.getvalue()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="text/html;charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _basic(self):
        a = self.headers.get("Authorization", "")
        if a.startswith("Basic ") and base64.b64decode(a[6:]).decode() == USER + ":" + PASS:
            return True
        self._send(401, b"no", extra={"WWW-Authenticate": 'Basic realm="Enter Ubooquity login and password"'})
        return False

    def _cookie(self):
        return ("session=" + SESSION) in (self.headers.get("Cookie") or "")

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        p = u.path
        log.append(("GET", self.path))
        if p in ("/ubooquity", "/ubooquity/"):
            t = str(int(time.time() * 1000))
            html = '<form id="loginform"><input type="hidden" id="serversalt" value="%s"/><input type="hidden" id="servertime" name="servertime" value="%s"/></form>' % (SALT, t)
            return self._send(200, html.encode())
        if p.startswith("/ubooquity/opds"):
            if not self._basic():
                return
            if p == "/ubooquity/opds/search" and not q.get("q"):
                x = '<?xml version="1.0" encoding="UTF-8"?><OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/"><Url type="application/atom+xml;profile=opds-catalog;kind=acquisition" template="/ubooquity/opds/search?q={searchTerms}"/></OpenSearchDescription>'
                return self._send(200, x.encode(), "application/opensearchdescription+xml")
            if p == "/ubooquity/opds/search":
                w = q["q"][0]
                x = FEED_HEAD % ("Search " + w) + "".join(book(b) for b in BOOKS if w in BOOKS[b][0]) + "</feed>"
            elif p.rstrip("/") == "/ubooquity/opds/comics" and q.get("latest"):
                x = FEED_HEAD % "Latest" + book("102") + book("101") + "</feed>"
            elif p.rstrip("/") == "/ubooquity/opds/comics":
                x = FEED_HEAD % "Comics folders" + nav("一般コミック", "1", "/ubooquity/opds/comics/1") + "</feed>"
            elif p == "/ubooquity/opds/comics/1":
                x = FEED_HEAD % "一般コミック" + nav("テスト漫画 全2巻", "100", "/ubooquity/opds/comics/100/?displayFiles=true") + nav("長いシリーズ 全14巻", "200", "/ubooquity/opds/comics/200/?displayFiles=true") + "</feed>"
            elif p == "/ubooquity/opds/comics/100/":
                x = FEED_HEAD % "テスト漫画 全2巻" + book("101") + book("102") + "</feed>"
            elif p == "/ubooquity/opds/comics/200/":
                time.sleep(FEED_DELAY)
                x = FEED_HEAD % "長いシリーズ 全14巻" + "".join(book(str(200 + i)) for i in range(1, SERIES_N + 1)) + "</feed>"
            elif p.startswith("/ubooquity/opds/comics/cover/"):
                bid = p.split("/")[5]
                time.sleep(COVER_DELAY)
                im = Image.new("L", (300, 420), 200)
                ImageDraw.Draw(im).text((150, 210), bid, fill=0, font=font(120), anchor="mm")
                b = io.BytesIO()
                im.save(b, "JPEG")
                return self._send(200, b.getvalue(), "image/jpeg")
            else:
                return self._send(404, b"nf")
            return self._send(200, x.encode(), "text/xml;charset=utf-8")
        if p.startswith("/ubooquity/pagereader/"):
            if not self._cookie():
                return self._send(200, b"\x89PNG\r\n\x1a\nfake", "image/png")
            bid = p.rsplit("/", 1)[1]
            time.sleep(PAGE_DELAY)
            n = int(q.get("page", ["0"])[0])
            w = int(q.get("width", ["0"])[0])
            time.sleep(0.05)
            return self._send(200, page_jpeg(bid, n, w), "image/jpeg")
        if p == "/ubooquity/user-api/bookmark":
            if not self._cookie():
                return self._send(401, b"no", extra={"WWW-Authenticate": "Ubooquity token"})
            m = marks.get(q["docId"][0])
            if m is None:
                return self._send(204, b"", "text/plain;charset=utf-8")
            return self._send(200, json.dumps({"mark": str(m)}).encode(), "application/json")
        if p == "/_marks":
            return self._send(200, json.dumps(marks).encode(), "application/json")
        if p == "/_log":
            return self._send(200, json.dumps(log).encode(), "application/json")
        return self._send(404, b"nf")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        log.append(("POST", self.path))
        f = parse_qs(body)
        if self.path.rstrip("/") == "/ubooquity":
            h1 = hmac.new(PASS.encode(), SALT.encode(), hashlib.sha256).hexdigest()
            want = hmac.new(h1.encode(), f.get("servertime", [""])[0].encode(), hashlib.sha256).hexdigest()
            if f.get("login", [""])[0] == USER and f.get("hash", [""])[0] == want:
                return self._send(200, b"<html>home</html>", extra={"Set-Cookie": "session=%s; Path=/ubooquity" % SESSION})
            return self._send(200, b'<form id="loginform"></form>')
        return self._send(404, b"nf")

    def do_PUT(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        u = urlparse(self.path)
        log.append(("PUT", self.path, body))
        if u.path != "/ubooquity/user-api/bookmark" or not self._cookie():
            return self._send(401, b"no")
        marks[parse_qs(u.query)["docId"][0]] = int(body)
        return self._send(200, b"", "text/plain")

    def do_DELETE(self):
        u = urlparse(self.path)
        log.append(("DELETE", self.path))
        if not self._cookie():
            return self._send(401, b"no")
        marks.pop(parse_qs(u.query)["docId"][0], None)
        return self._send(200, b"", "text/plain")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    if len(sys.argv) > 2:
        marks.update(json.loads(sys.argv[2]))
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
