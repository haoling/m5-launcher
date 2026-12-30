# 手書きノートの .xopp を Google ドライブと同期する（Steam のクラウドセーブのように、始めるときに取り込み、終わるときに送る）
#
# 相手は、Google ドライブの前に立つ中継（はおりんの n8n のワークフロー「手書きノート ↔ Google ドライブ」）。設定は
# /sd/config/inkcloud.json（{"url", "key"}）。無ければ同期しない。{"key", "op", …} を JSON で POST し、JSON が返る:
#   list → {"files": {場所: {"v": 版, "id": 番号}}}（「手書きノート」フォルダの直下と 1 段下の .xopp・.jpg）
#   get {"path"} → {"v", "data": base64}
#   put {"path", "base", "data"} → {"v"}。ドライブの版が base（新しいファイルは ""、"*" は何でも）と違えば、書かずに {"conflict": 版}
#   だめなとき → {"error": わけ}（鍵が違えば "key"）
#
# 控え /sd/config/inkcloud-state.json の "docs" に、文書ごとに最後にそろったときの様子を残す:
#   path = ドライブの「手書きノート」フォルダの中の場所、id = ドライブのファイルの番号（名前を変えても同じ）
#   v = ドライブの版、stamp = Kindle の .xopp の [大きさ, 更新時刻]、bg = {敷いた画像: ドライブの版}
# 両方で直していたら、Kindle の方を「<文書> (別の版)」という別の文書に分け、ドライブの方をもとの文書に取り込む。
# どちらかで消しても、もう片方は消さない。
import binascii
import json
import os

import requests
import xopp

CONF = "/sd/config/inkcloud.json"
STATE = "/sd/config/inkcloud-state.json"


class CloudError(Exception):
    pass


def load(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class Cloud:
    def __init__(self, note, files):
        """note: main.py の Note。files: main.py のファイルの小物（exists・sd_path・copy_file …）"""
        self.note = note
        self.f = files
        self.conf = load(CONF)
        self.docs = load(STATE).get("docs") or {}
        self.renamed = {}  # sync の中で、PC に合わせて名前を変えた文書 {前: 後}
        self.on = bool(self.conf.get("url") and self.conf.get("key"))

    # --- 通信

    def call(self, op, **q):
        q["op"] = op
        q["key"] = self.conf["key"]
        try:
            r = requests.post(self.conf["url"], json=q, timeout=90)
            try:
                if r.status_code != 200:
                    raise CloudError("Google ドライブの中継のエラー（%d）" % r.status_code)
                d = r.json()
            finally:
                r.close()
        except OSError:
            raise CloudError("Google ドライブにつながりません")
        except ValueError:  # JSON でないもの（ログインの画面など）が返ってきた
            raise CloudError("Google ドライブの中継の設定を確かめてください")
        if d.get("error") == "key":
            raise CloudError("Google ドライブの中継の鍵が違います")
        if d.get("error"):
            raise CloudError("Google ドライブ: " + str(d["error"]))
        return d

    def save(self):
        with open(STATE + ".new", "w") as f:
            json.dump({"docs": self.docs}, f)
        os.rename(self.f.sd_path(STATE + ".new"), self.f.sd_path(STATE))

    # --- 1 つの文書

    def local(self, doc):
        return "%s/%s/%s.xopp" % (self.f.NOTES, doc, doc)

    def stamp(self, doc):
        try:
            st = os.stat(self.f.sd_path(self.local(doc)))
            return [st[6], st[8]]
        except OSError:
            return None

    def changed(self, doc):
        now, last = self.stamp(doc), (self.docs.get(doc) or {}).get("stamp")
        return now is not None and (not last or now[0] != last[0] or abs(now[1] - last[1]) > 2)

    def fetch(self, path, dst):
        d = self.call("get", path=path)
        with open(dst + ".new", "wb") as f:
            f.write(binascii.a2b_base64(d["data"]))
        os.rename(self.f.sd_path(dst + ".new"), self.f.sd_path(dst))
        return d["v"]

    def send(self, path, src, base):
        with open(src, "rb") as f:
            data = binascii.b2a_base64(f.read()).decode().strip()
        return self.call("put", path=path, base=base, data=data)

    def backgrounds(self, doc):
        """この文書の .xopp が敷いている画像のうち、Kindle で扱えるもの（NNN.bg.jpg）"""
        x = xopp.load(self.f.sd_path(self.local(doc)))
        names = set(xopp.bg_names(x[1])) if x else ()
        return sorted(n for n in names if n and n.endswith(".bg.jpg") and n[:-7].isdigit())

    def pull(self, doc, path, remote):
        dir_ = self.f.NOTES + "/" + doc
        self.f.mkdirs(dir_)
        st = {"path": path, "id": remote[path]["id"], "bg": dict((self.docs.get(doc) or {}).get("bg") or {})}
        st["v"] = self.fetch(path, self.local(doc))
        st["stamp"] = self.stamp(doc)
        head = path.rsplit("/", 1)[0] + "/" if "/" in path else ""
        for n in self.backgrounds(doc):
            r = remote.get(head + n)
            if r and (r["v"] != st["bg"].get(n) or not self.f.exists(dir_ + "/" + n)):
                st["bg"][n] = self.fetch(head + n, dir_ + "/" + n)
        self.note.forget_stamp(doc)  # 次に開くとき（下の open_doc）に必ず読み込む
        self.docs[doc] = st
        self.save()
        self.note.set_doc(doc)
        for n in self.backgrounds(doc):  # ページの番号を付け直すと、画像の中身も入れ替わる
            if self.stamp(doc) != st["stamp"]:
                st["bg"].pop(n, None)

    def push(self, doc):
        """送れたら True。ドライブの方も変わっていたら、書かずに False（次の sync で分ける）"""
        st = self.docs.get(doc) or {"path": "%s/%s.xopp" % (doc, doc), "v": "", "bg": {}}
        head = st["path"].rsplit("/", 1)[0] + "/" if "/" in st["path"] else ""
        now = self.stamp(doc)
        for n in self.backgrounds(doc):
            src = "%s/%s/%s" % (self.f.NOTES, doc, n)
            if n not in st["bg"] and self.f.exists(src):
                st["bg"][n] = self.send(head + n, src, "*")["v"]
        d = self.send(st["path"], self.local(doc), st["v"])
        if "conflict" in d:
            return False
        st["v"] = d["v"]
        st["stamp"] = now
        self.docs[doc] = st
        self.save()
        return True

    # --- 全部

    def free_name(self, name):
        docs = self.f.list_docs()
        new, k = name, 2
        while new in docs:
            new = "%s (%d)" % (name, k)
            k += 1
        return new

    def sync(self, say):
        """始めるとき。知らせの並びを返す。つながらなければ CloudError"""
        say("Google ドライブと同期しています…")
        remote = self.call("list")["files"]
        ids = dict((r["id"], p) for p, r in remote.items() if p.endswith(".xopp"))
        notes = []
        self.renamed = {}
        here = [d for d in self.f.list_docs() if self.f.exists(self.f.NOTES + "/" + d)]
        for doc in here:  # .xopp に書いていない直しを書く（まだ .xopp の無い文書もここでできる）
            self.note.set_doc(doc)
            if self.note.xdirty:
                self.note.write_xopp()
        for doc in list(self.docs):
            if doc not in here:  # Kindle から消えた文書は、もう一度取り込む
                del self.docs[doc]
        for doc in here:
            st = self.docs.get(doc)
            path = st["path"] if st else "%s/%s.xopp" % (doc, doc)
            if st and path not in remote and st.get("id") in ids:  # PC で名前や場所を変えた
                path = st["path"] = ids[st["id"]]
                name = path.split("/")[-1][:-5]
                if name != doc and name not in self.f.list_docs():
                    self.note.rename_doc(doc, name)
                    self.docs[name] = self.docs.pop(doc)
                    self.renamed[doc] = name
                    doc = name
                self.docs[doc]["bg"] = {}
            r = remote.get(path)
            if r is None:
                if st:  # ドライブで消された。Kindle では残し、次に Kindle で直したら新しく送る
                    st["v"] = ""
                    st["bg"] = {}
                    st.pop("id", None)
                continue
            if st:
                st["id"] = r["id"]  # 次に PC で名前を変えたとき、同じファイルと分かるように
            if st and r["v"] == st["v"]:
                continue
            if self.changed(doc):
                other = self.free_name(doc + " (別の版)")
                self.note.rename_doc(doc, other)
                self.docs.pop(doc, None)
                notes.append("「%s」は Kindle とほかの所の両方で直されていたので、Kindle の方を「%s」に分けました。" % (doc, other))
            say("取り込んでいます: " + doc)
            self.pull(doc, path, remote)
        known = set(st["path"] for st in self.docs.values())
        for path in sorted(remote):
            if path.endswith(".xopp") and path not in known:
                doc = self.free_name(path.split("/")[-1][:-5])
                say("取り込んでいます: " + doc)
                self.pull(doc, path, remote)
        self.save()
        self.push_all(say)
        return notes

    def push_all(self, say):
        """終わるとき。変わった文書を送る。ドライブの方も直されていて送らなかった文書の並びを返す"""
        left = []
        for doc in self.f.list_docs():
            if self.changed(doc):
                say("Google ドライブに送っています: " + doc)
                if not self.push(doc):
                    left.append(doc)
        return left
