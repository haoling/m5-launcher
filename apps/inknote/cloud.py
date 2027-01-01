# 手書きノートのページ（SVG）を Google ドライブと同期する（Steam のクラウドセーブのように、始めるときに取り込み、終わるときに送る）
#
# 相手は中継サーバ（ほかのアプリと同じ /sd/config/relay.json の url と key）。Google ドライブの認証は中継の側が持つ。
# relay.json が無いか、中継サーバに同期の機能（inksync）が無ければ、同期しない。
# 依頼は JWT（HS256）で ?jwt= に入れ、鍵そのものは送らない。本文を送るときは、その SHA-256 も JWT に入れる。
# 期限を確かめられるので、最初に /health の時刻（at）で Kindle の時計とのずれを測って足す。
#   GET  /ink/list               → {"files": {場所: {"v": 版, "id": 番号}}}（「手書きノート」フォルダの中の <文書>/ の .svg・.jpg・.png）
#   GET  /ink/file path          → {"v", "data": base64}
#   POST /ink/file path・base    → {"v"}。ドライブの版が base（新しいファイルは ""）と違えば、書かずに {"conflict": 今の版}
#   POST /ink/trash path・base   → {"trashed": true}。版が違えば何もせずに {"conflict": 今の版}（もう無ければ ""）
#
# 始めるときの確認（check）は裏の curl で行い、その間もノートは使える。要るファイルまで取り終えてから、まとめて取り込む。
#
# ドライブには、文書 = フォルダ、ページ = 001.svg、大きい画像 = img-<中身のハッシュ>.jpg（.png）で置く。
# 控え /sd/config/inkcloud-state.json の "svg" に、文書ごとに path（ドライブのフォルダ）と、ページごとに最後にそろった
# ときの様子（v・id・Kindle の SVG の [大きさ, 更新時刻]）を残す。比べるのはページごと:
#   片方だけで直した → もう片方へ写す。両方で直した → Kindle の方を、すぐ後ろのページ（002 なら 002-1）にして、どちらも残す
#   片方で消した → もう片方が直していなければ、そちらも消す（ドライブはゴミ箱へ）。直していれば残す
#   文書のページが全部まとめて消えた → Kindle では消さない（フォルダを動かしただけかもしれない）
#   フォルダの名前が変わった → Kindle の文書の名前も変える。画像は、使われなくなっても消さない
import binascii
import hashlib
import json
import os
import time

import requests
import inksvg

CONF = "/sd/config/relay.json"
STATE = "/sd/config/inkcloud-state.json"
TTL = 120  # JWT の有効な秒数


class CloudError(Exception):
    pass


def load(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def load_json(path):
    with open(path) as f:
        return json.load(f)


def b64url(b):
    return binascii.b2a_base64(b).decode().strip().replace("+", "-").replace("/", "_").rstrip("=")


def hmac_sha256(key, msg):
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (64 - len(key))
    inner = hashlib.sha256(bytes([b ^ 0x36 for b in key]) + msg).digest()
    return hashlib.sha256(bytes([b ^ 0x5C for b in key]) + inner).digest()


class Cloud:
    def __init__(self, note, files):
        """note: main.py の Note。files: main.py のファイルの小物（exists・sd_path・copy_file …）"""
        self.note = note
        self.f = files
        self.conf = load(CONF)
        self.docs = load(STATE).get("svg") or {}
        self.remote = {}  # ドライブにあるファイル
        self.renamed = {}  # sync の中で、PC に合わせて名前を変えた文書 {前: 後}
        self.on = bool(self.conf.get("url") and self.conf.get("key"))
        self.offset = None  # 中継サーバの時計 - Kindle の時計（秒）
        self.got = {}  # check で先に取ったファイル {場所: 返事（JSON）を置いた一時ファイル}

    # --- 通信

    def http(self, method, url, body=None):
        try:
            r = requests.request(method, url, data=body, timeout=90)
            try:
                return r.status_code, r.json()
            finally:
                r.close()
        except OSError:
            raise CloudError("中継サーバにつながりません")
        except ValueError:
            raise CloudError("中継サーバの返事が読めません")

    def ready(self):
        """中継サーバで同期が使えるか。時計のずれも測る。つながらなければ CloudError"""
        if self.offset is None:
            self.meet(*self.http("GET", self.url("/health")))
        return self.on

    def meet(self, code, d):
        if code != 200 or not d.get("at"):
            raise CloudError("中継サーバのエラー（%d）" % code)
        self.offset = int(d["at"]) - int(time.time())
        self.on = "inksync" in (d.get("features") or [])

    def url(self, route):
        return self.conf["url"].rstrip("/") + route

    def signed(self, route, params):
        """JWT を付けた URL"""
        now = int(time.time()) + self.offset
        with open("/dev/urandom", "rb") as f:
            jti = binascii.hexlify(f.read(9)).decode()
        t = b64url(b'{"alg":"HS256","typ":"JWT"}') + "." + b64url(json.dumps(
            {"path": route, "params": params, "iat": now, "exp": now + TTL, "jti": jti}).encode())
        t += "." + b64url(hmac_sha256(self.conf["key"].encode(), t.encode()))
        return self.url(route) + "?jwt=" + t

    def call(self, method, route, body=None, **params):
        self.ready()
        if body is not None:
            params["sha256"] = binascii.hexlify(hashlib.sha256(body).digest()).decode()
        return self.answer(*self.http(method, self.signed(route, params), body))

    def answer(self, code, d):
        if code == 401:
            raise CloudError("中継サーバの鍵か時計が違います")
        if code != 200:
            raise CloudError(str(d.get("error") or "中継サーバのエラー（%d）" % code))
        return d

    # --- 裏での確認

    def bg(self, url, base):
        """裏の curl で GET する。終わるまで yield し、(状態, 返事を置いたファイル) を返す"""
        out = "'%s'" % base.replace("'", "'\\''")
        os.system("(curl -s --connect-timeout 20 --max-time 90 -o %s -w '%%{http_code}' '%s' >%s.w; mv %s.w %s.code) </dev/null 2>/dev/null &" % (
            out, url.replace("'", "%27"), out, out, out))
        while True:
            try:
                with open(base + ".code") as f:
                    code = int(f.read().strip() or 0)
                break
            except OSError:
                yield
        os.remove(base + ".code")
        if not code:
            raise CloudError("中継サーバにつながりません")
        return code, base

    def read(self, path):
        try:
            return load_json(path)
        except (OSError, ValueError):
            raise CloudError("中継サーバの返事が読めません")

    def check(self):
        """ドライブの様子を裏で調べ、要るファイルを取っておく。少しずつ next で進める。
        答え（StopIteration の value）は、sync に渡す一覧。取り込むものが無ければ None"""
        import netstat

        self.drop_got()
        if netstat.on_lte():
            raise CloudError("LTE では通信しません")
        top = requests.TMP
        try:
            os.mkdir(top)
        except OSError:
            pass
        for n in os.listdir(top):  # 前に途中でやめた分
            if n.startswith("inkbg"):
                os.remove(top + "/" + n)
        top += "/inkbg%d-" % time.ticks_ms()
        if self.offset is None:
            code, path = yield from self.bg(self.url("/health"), top + "h")
            self.meet(code, self.read(path))
            os.remove(path)
        if not self.on:
            return None
        code, path = yield from self.bg(self.signed("/ink/list", {}), top + "l")
        files = self.answer(code, self.read(path))["files"]
        os.remove(path)
        self.remote = files
        new, want = self.news(files)
        k = 0
        while want:
            p, doc = want.pop(0)
            code, path = yield from self.bg(self.signed("/ink/file", {"path": p}), top + str(k))
            k += 1
            d = self.answer(code, self.read(path))
            self.got[p] = path
            if p.endswith(".svg"):  # 中で使う画像も
                for n in inksvg.hrefs(binascii.a2b_base64(d["data"])):
                    q = p.partition("/")[0] + "/img-" + n
                    if q in files and not self.f.exists(self.path(doc, "img-" + n)) and (q, doc) not in want and q not in self.got:
                        want.append((q, doc))
        return files if new else None

    def news(self, files):
        """(ドライブで変わったものがあるか, 取りに行くページの並び [(場所, Kindle の文書)])"""
        here = self.here()
        docs = {}
        for doc in here:
            st = self.docs.get(doc) or {"path": doc, "pages": {}}
            docs[st["path"]] = (doc, st["pages"])
        new = any(doc not in here for doc in self.docs)
        same = set((p.get("id"), p["v"]) for doc in here if doc in self.docs for p in self.docs[doc]["pages"].values())
        want = []
        for path, r in files.items():
            d, _s, n = path.partition("/")
            if not n.endswith(".svg") or not self.f.page_key(n[:-4]):
                continue
            doc, pages = docs.get(d, (d, {}))
            if (pages.get(n[:-4]) or {}).get("v") != r["v"]:
                new = True
                if (r["id"], r["v"]) not in same:  # 同じものなら、フォルダの名前が変わっただけ
                    want.append((path, doc))
        for d, (doc, pages) in docs.items():
            if any(p["v"] and d + "/" + n + ".svg" not in files for n, p in pages.items()):
                new = True
        return new, want

    def drop_got(self):
        for p in self.got.values():
            try:
                os.remove(p)
            except OSError:
                pass
        self.got = {}

    def save(self):
        with open(STATE + ".new", "w") as f:
            json.dump({"svg": self.docs}, f)
        os.rename(self.f.sd_path(STATE + ".new"), self.f.sd_path(STATE))

    # --- ファイル

    def path(self, doc, name):
        return "%s/%s/%s" % (self.f.NOTES, doc, name)

    def stamp(self, doc, name):
        return self.f.stamp_of(self.path(doc, name + ".svg"))

    def fetch(self, path):
        d = self.read(self.got[path]) if path in self.got else self.call("GET", "/ink/file", path=path)
        return d["v"], binascii.a2b_base64(d["data"])

    def store(self, dst, data):
        with open(dst + ".new", "wb") as f:
            f.write(data)
        os.rename(self.f.sd_path(dst + ".new"), self.f.sd_path(dst))

    def send(self, path, src, base):
        with open(src, "rb") as f:
            data = inksvg.read_all(f)
        d = self.call("POST", "/ink/file", body=data, path=path, base=base)
        if d.get("conflict") == "":  # ドライブで消えている。新しいファイルとして書く
            d = self.call("POST", "/ink/file", body=data, path=path, base="")
        return d

    # --- 1 つのページ。st["pages"][名前] = {"v": 版, "id": 番号, "stamp": そのときの SVG の [大きさ, 更新時刻]}

    def pull(self, doc, st, name, r, data=None):
        """ドライブの方を Kindle に置く（読み込むのは、次に note.set_doc したとき）"""
        head = st["path"] + "/"
        v, data = (r["v"], data) if data is not None else self.fetch(head + name + ".svg")
        for n in inksvg.hrefs(data):
            dst = self.path(doc, "img-" + n)
            if not self.f.exists(dst) and head + "img-" + n in self.remote:
                self.store(dst, self.fetch(head + "img-" + n)[1])
        self.store(self.path(doc, name + ".svg"), data)
        st["pages"][name] = {"v": v, "id": r["id"], "stamp": self.stamp(doc, name)}
        self.save()

    def push(self, doc, st, name):
        """送れたら True。ドライブの方も変わっていたら、書かずに False（次の sync で分ける）"""
        head = st["path"] + "/"
        now = self.stamp(doc, name)
        src = self.path(doc, name + ".svg")
        for n in inksvg.hrefs(inksvg.load(src) or b""):
            img = head + "img-" + n
            if img not in self.remote and self.f.exists(self.path(doc, "img-" + n)):
                self.send(img, self.path(doc, "img-" + n), "")  # 同じ名前がもうあれば conflict = 同じ中身
                self.remote[img] = {}
        p = st["pages"].get(name) or {}
        d = self.send(head + name + ".svg", src, p.get("v") or "")
        if "conflict" in d:
            return False
        st["pages"][name] = {"v": d["v"], "id": d.get("id") or p.get("id"), "stamp": now}
        self.save()
        return True

    def trash(self, doc, st, name):
        """Kindle で消したページを、ドライブでもゴミ箱へ。直されていたら False"""
        d = self.call("POST", "/ink/trash", path=st["path"] + "/" + name + ".svg", base=st["pages"][name]["v"], body=b"{}")
        if d.get("conflict"):
            return False
        del st["pages"][name]
        self.save()
        return True

    def changed(self, doc, st, name):
        p = st["pages"].get(name)
        return not p or not self.f.same_stamp(self.stamp(doc, name), p.get("stamp"))

    # --- 全部

    def locals(self, doc):
        """SVG のあるページの名前"""
        out = []
        for n in os.listdir(self.f.sd_path(self.f.NOTES + "/" + doc)):
            if n.endswith(".svg") and self.f.page_key(n[:-4]):
                out.append(n[:-4])
        return sorted(out, key=self.f.page_key)

    def here(self):
        return [d for d in self.f.list_docs() if self.f.exists(self.f.NOTES + "/" + d)]

    def state(self, doc):
        return self.docs.setdefault(doc, {"path": doc, "pages": {}})

    def sync(self, say, files=None):
        """取り込んで、送る。files（check の答え）があれば、取り込むだけ。つながらなければ CloudError"""
        if not self.ready():
            return
        say("Google ドライブと同期しています…")
        self.remote = files or self.call("GET", "/ink/list")["files"]
        folders = {}  # フォルダ → {ページの名前: {"v", "id"}}
        ids = {}  # 番号 → フォルダ
        for p, r in self.remote.items():
            d, _s, n = p.partition("/")
            if n.endswith(".svg") and self.f.page_key(n[:-4]):
                folders.setdefault(d, {})[n[:-4]] = r
                ids[r["id"]] = d
        self.renamed = {}
        here = self.here()
        for doc in list(self.docs):
            if doc not in here:  # Kindle から消えた文書は、もう一度取り込む
                del self.docs[doc]
        for doc in here:
            self.note.set_doc(doc)
            if self.note.xdirty:  # SVG に書いていない直しを書く
                self.note.write_svgs()
            st = self.state(doc)
            pages = st["pages"]
            if pages and st["path"] not in folders:  # PC でフォルダの名前を変えたか
                to = [ids[p["id"]] for p in pages.values() if p.get("id") in ids]
                if to:
                    st["path"] = to[0]
                    if to[0] not in self.f.list_docs():
                        self.note.rename_doc(doc, to[0])
                        self.docs[to[0]] = self.docs.pop(doc)
                        self.renamed[doc] = doc = to[0]
            rem = folders.get(st["path"], {})
            if pages and not any(n in rem for n in pages):
                # 全部まとめて消えた。フォルダを動かしたか消した。Kindle では残し、次に Kindle で直したページから送る
                for p in pages.values():
                    p["v"] = ""
            if self.sync_doc(doc, st, rem, say):
                self.note.set_doc(doc)
        known = [st["path"] for st in self.docs.values()]
        for d in sorted(folders):
            if d not in known:
                doc, k = d, 2
                while doc in self.f.list_docs() and doc in self.docs:
                    doc, k = "%s (%d)" % (d, k), k + 1
                self.f.mkdirs(self.f.NOTES + "/" + doc)
                st = self.docs[doc] = {"path": d, "pages": {}}
                self.sync_doc(doc, st, folders[d], say)
                self.note.set_doc(doc)
        self.save()
        if not files:
            self.push_all(say)

    def sync_doc(self, doc, st, rem, say):
        """1 つの文書の、ドライブの変化を Kindle に入れる。Kindle の SVG が変わったら True"""
        pages = st["pages"]
        local = self.locals(doc)
        names = sorted(set(local) | set(pages) | set(rem), key=self.f.page_key)
        got = False
        for i, n in enumerate(names):
            p, r, has = pages.get(n), rem.get(n), n in local
            known = bool(p and p["v"])
            if r is None:
                if known and has and self.changed(doc, st, n):
                    p["v"] = ""  # 向こうでは消されたが、Kindle で直している。このあと送り直す
                elif known and has:
                    self.note.set_doc(doc)
                    self.note.drop_page(n)
                    del pages[n]
                elif p and not has:
                    del pages[n]
                continue
            if known and r["v"] == p["v"]:
                p["id"] = r["id"]  # 次に PC で名前を変えたとき、同じものと分かるように
                if has or self.trash(doc, st, n):
                    continue
            say("取り込んでいます: %s（%d / %d）" % (doc, i + 1, len(names)))
            data = None
            if has and (not known or self.changed(doc, st, n)):  # 両方で変わった
                v, data = self.fetch(st["path"] + "/" + n + ".svg")
                r = {"v": v, "id": r["id"]}
                if inksvg.load(self.path(doc, n + ".svg")) == data:
                    pages[n] = {"v": v, "id": r["id"], "stamp": self.stamp(doc, n)}
                    continue
                new = self.f.after(n, names)
                names.append(new)
                self.note.set_doc(doc)
                self.note.move_page(n, new)
                self.note.split_notice(n, new)
                pages.pop(n, None)
            self.pull(doc, st, n, r, data)
            got = True
        return got

    def push_all(self, say):
        """終わるとき。変わったページを送る。ドライブの方も直されていて送らなかった文書の並びを返す"""
        left = []
        for doc in self.here():
            st = self.state(doc)
            local = self.locals(doc)
            todo = [n for n in local if self.changed(doc, st, n)]
            gone = [n for n in list(st["pages"]) if n not in local]
            if not (todo or gone) or not self.ready():
                continue
            ok = True
            for i, n in enumerate(todo):
                say("Google ドライブに送っています: %s（%d / %d）" % (doc, i + 1, len(todo)))
                ok = self.push(doc, st, n) and ok
            for n in gone:
                if not st["pages"][n]["v"]:
                    del st["pages"][n]
                else:
                    ok = self.trash(doc, st, n) and ok
            if not ok:
                left.append(doc)
        self.save()
        return left
