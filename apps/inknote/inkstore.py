# 手書きノートを、線・部品ごとに保存場所（ink-web の Postgres）と同期する
#
# 相手は中継サーバ（ほかのアプリと同じ /sd/config/relay.json の url と key）で、ink-web へ取り次ぐ。relay.json が無いか、
# 中継サーバに機能（inkstore）が無ければ、同期しない。決まりは ink-web の docs/sync.md。
#   POST /ink/sync   {"since", "epoch", "who", "push", "ops"} → {"rev", "epoch", "docs", "pages", "items", "more"}
#                    1 回で、Kindle で変えたものを送り、ほかで変わったものを受け取る。同じ push は 2 度当てられない（返事に seen）。
#                    DB が控えから戻されていれば {"reset", "epoch"} だけが返り、始めから受け取り直す
#   GET・POST /ink/image  name（img-….jpg など。画像の中身）
# 依頼は JWT（HS256）で ?jwt= に入れ、鍵そのものは送らない。本文の SHA-256 も JWT に入れる。時計のずれは控えておき、断られたら /health で測り直す。
#
# Kindle の中では、これまでどおりページを NNN.svg（1 つのもの = <svg> のすぐ下の要素 1 つ）で持ち、要素 1 つをサーバの 1 行にする。
# どの要素がどの行かは、控えの要素の並びと照らし合わせて決める（diff）。両方で直しても、ページは分けずに 1 枚に合わせる:
#   別々のもの → どちらも残る。同じもの → 後から届いた方。消すのと直すの → 直した方（決めるのはサーバ）
#
# 控え: STATE = {"rev": どこまで受け取ったか, "epoch": DB の印（まだ話していなければ ""）, "off": 中継サーバの時計とのずれ,
#   "docs": {番号: {"name", "dir"（Kindle のフォルダ）, "new"（まだ送っていない）}},
#   "pages": {番号: {"doc", "name"（001 など）, "ord", "od"（ord を送る）, "rev", "head", "hd"（Kindle で変えた head の項目）,
#             "stamp"（SVG の [大きさ, 更新時刻]）, "dirty", "late"（部品の計算し直しが要る）}},
#   "gone": {消したページの番号: rev}, "push": {"id", "sent", "all"}（答えをまだ受け取っていない送信）, "images": [サーバにある画像]}
#   ITEMS/<ページの番号>.json = {"e": [[番号, 順, rev, 中身のハッシュ, 送っていない直し, 部品の中での役], …]（SVG の並びの順）,
#                               "x": {消したものの番号: rev}}
import binascii
import hashlib
import json
import os
import time

import requests
import inksvg

CONF = "/sd/config/relay.json"
STATE = "/sd/config/inkstore.json"
ITEMS = "/sd/config/inkstore"
OLD = "/sd/config/inkcloud-state.json"  # Google ドライブと同期していたときの控え（引っ越しに使う）
TTL = 120  # JWT の有効な秒数
LOT = 2000000  # 1 回に送る本文の目安
ID, ORD, REV, HASH, DIRTY, ROLE = 0, 1, 2, 3, 4, 5
BODY, ORDER = 1, 2  # DIRTY: 中身を送る・順を送る


class CloudError(Exception):
    pass


class NeedClock(Exception):
    """時計のずれを測り直す"""


def load_json(path):
    with open(path) as f:
        return json.load(f)


def load(path):
    try:
        d = load_json(path)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def b64url(b):
    return binascii.b2a_base64(b).decode().strip().replace("+", "-").replace("/", "_").rstrip("=")


def hmac_sha256(key, msg):
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (64 - len(key))
    inner = hashlib.sha256(bytes([b ^ 0x36 for b in key]) + msg).digest()
    return hashlib.sha256(bytes([b ^ 0x5C for b in key]) + inner).digest()


def new_id():
    return "".join(["abcdefghijklmnopqrstuvwxyz234567"[b & 31] for b in os.urandom(12)])


def digest(b):
    return binascii.hexlify(hashlib.sha256(b).digest()).decode()[:16]


# ---------------------------------------------------------------- 照らし合わせ


def rising(v):
    """v の中の、並びが小さい順になる、いちばん長い選び方（番号の集まり）"""
    if all(v[i] < v[i + 1] for i in range(len(v) - 1)):
        return set(range(len(v)))
    tails, prev = [], [0] * len(v)  # tails[k] = 長さ k + 1 の選び方の、最後の番号（いちばん小さいもの）
    for i, x in enumerate(v):
        lo, hi = 0, len(tails)
        while lo < hi:
            m = (lo + hi) // 2
            if v[tails[m]] < x:
                lo = m + 1
            else:
                hi = m
        prev[i] = tails[lo - 1] if lo else -1
        tails[lo:lo + 1] = [i]
    out, i = set(), tails[-1] if tails else -1
    while i >= 0:
        out.add(i)
        i = prev[i]
    return out


def is_part(e):
    """部品の動き（metadata）か。描く順に関係しないので、順は比べない"""
    return e[ROLE].endswith("/part")


def diff(old, now):
    """控えの並び old と、いまの要素 now（[(ハッシュ, 役), …]）を照らし合わせる。(新しい控えの並び, 無くなったもの)。
    同じ中身 → 同じもの。部品は、グループと役が同じなら同じもの。残りは、間に挟まれた場所が同じなら、直したものとみなす"""
    by, roles = {}, {}
    for k in range(len(old) - 1, -1, -1):
        by.setdefault(old[k][HASH], []).append(k)
    got = []
    used = set()
    for h, _r in now:
        k = by.get(h)
        got.append(k.pop() if k else None)
        used.add(got[-1])
    for k, e in enumerate(old):
        if e[ROLE] and k not in used:
            roles.setdefault(e[ROLE], k)
    for i, (_h, r) in enumerate(now):
        if got[i] is None and r in roles:
            got[i] = roles.pop(r)
            used.add(got[i])
    for i, (_h, r) in enumerate(now):
        if got[i] is None and not r:
            k = got[i - 1] + 1 if i and got[i - 1] is not None else 0 if not i else len(old)
            if k < len(old) and k not in used and not old[k][ROLE]:
                got[i] = k
                used.add(k)
    have = [i for i in range(len(now)) if got[i] is not None and not is_part(old[got[i]])]
    good = rising([(old[got[i]][ORD], old[got[i]][ID]) for i in have])
    keep = set(have[j] for j in good)
    out = []
    ids = set(e[ID] for e in old)
    for i, (h, r) in enumerate(now):
        if got[i] is None:
            i = "part%08d" % int(r[:-5]) if r.endswith("/part") and r[:-5].isdigit() else ""  # 両方で同時に作っても 1 つになる番号
            out.append([new_id() if not i or i in ids else i, None, 0, h, BODY | ORDER, r])
            continue
        e = old[got[i]]
        stay = i in keep or is_part(e)
        out.append([e[ID], e[ORD] if stay else None, e[REV], h,
                    e[DIRTY] | (BODY if e[HASH] != h else 0) | (0 if stay else ORDER), r])
    fill([e for e in out if not is_part(e)])
    at = 0
    for e in out:  # 新しい部品の動きは、すぐ前のものと同じ所
        if e[ORD] is None:
            e[ORD] = at
        at = e[ORD]
    return out, [e for k, e in enumerate(old) if k not in used]


def fill(out):
    """順の決まっていない（None の）ものに、前と後ろの間の順を付ける"""
    i = 0
    while i < len(out):
        if out[i][ORD] is not None:
            i += 1
            continue
        j = i
        while j < len(out) and out[j][ORD] is None:
            j += 1
        lo = out[i - 1][ORD] if i else None
        hi = out[j][ORD] if j < len(out) else None
        if lo is not None and hi is not None:
            step = (hi - lo) / (j - i + 1)
            if step < 1e-7:  # 間が詰まりすぎた。付け直す
                for k, e in enumerate(out):
                    e[ORD], e[DIRTY] = k + 1, e[DIRTY] | ORDER
                return
        else:
            step = 1
            lo = lo if lo is not None else hi - (j - i + 1) if hi is not None else 0
        for k in range(i, j):
            out[k][ORD] = lo + step * (k - i + 1)
        i = j


def same_head(a, b):
    for k in ("w", "h"):
        if round(a[k], 2) != round(b[k], 2):
            return False
    return all((a.get(k) or d) == (b.get(k) or d) for k, d in (("paper", "plain"), ("color", inksvg.WHITE), ("bg", ""), ("program", "")))


class Store:
    def __init__(self, note, files):
        """note: main.py の Note。files: main.py のファイルの小物（exists・sd_path …）"""
        self.note = note
        self.f = files
        self.conf = load(CONF)
        self.on = bool(self.conf.get("url") and self.conf.get("key"))
        s = load(STATE)
        for k, v in (("rev", 0), ("epoch", ""), ("off", None), ("docs", {}), ("pages", {}), ("gone", {}), ("push", None), ("images", [])):
            s.setdefault(k, v)
        self.s = s
        self.sent = {}  # いま送っているもの {"p/ページ" か "ページ/もの": ハッシュ（消すなら ""）}
        self.got = {}  # 先に取った画像 {名前: 一時ファイル}
        self.again = False  # もう一度送るものがある
        self.names = {}  # take で変わったページの名前 {(文書, 前): 後}

    # --- 控え

    def save(self):
        self.f.mkdirs(ITEMS)
        self.put(STATE, self.s)

    def put(self, path, d):
        with open(path + ".new", "w") as f:
            json.dump(d, f)
        os.rename(self.f.sd_path(path + ".new"), self.f.sd_path(path))

    def items(self, pid):
        d = load("%s/%s.json" % (ITEMS, pid))
        return d.get("e") or [], d.get("x") or {}

    def put_items(self, pid, e, x):
        self.f.mkdirs(ITEMS)
        self.put("%s/%s.json" % (ITEMS, pid), {"e": e, "x": x})
        self.s["pages"][pid]["dirty"] = bool(x) or any(i[DIRTY] for i in e)

    def svg(self, doc, name):
        return "%s/%s/%s.svg" % (self.f.NOTES, doc, name)

    def stamp(self, doc, name):
        return self.f.stamp_of(self.svg(doc, name))

    def seen(self, doc, name):
        """控えに残す SVG の様子。書いたばかりなら None（同じ時刻・同じ大きさで書き直されても分かるように、次も中身を見る）"""
        st = self.stamp(doc, name)
        return st if st and abs(time.time() - st[1]) > 4 else None

    def find(self, doc, name):
        """Kindle の文書 doc のページ name の番号。無ければ None"""
        for pid, p in self.s["pages"].items():
            if p["name"] == name and self.s["docs"][p["doc"]]["dir"] == doc:
                return pid
        return None

    def local(self, doc):
        """SVG のあるページの名前"""
        try:
            names = [n[:-4] for n in os.listdir(self.f.sd_path(self.f.NOTES + "/" + doc)) if n.endswith(".svg")]
        except OSError:
            return None
        return sorted([n for n in names if self.f.page_key(n)], key=self.f.page_key)

    def scan(self, doc, name):
        """(SVG の中身, 要素 [(ハッシュ, 役), …], 中身 [bytes, …])"""
        raw = inksvg.load(self.svg(doc, name))
        if raw is None:
            return None, [], []
        bodies = inksvg.items(raw)
        return raw, [(digest(b), inksvg.role(b)) for b in bodies], bodies

    # --- 送るもの

    def prepare(self):
        """まだ控えの無い文書の、SVG に書いていないページを書く。ページは開いていないこと"""
        now = self.note.doc
        dirs = [d["dir"] for d in self.s["docs"].values()]
        for doc in self.f.list_docs():
            if doc not in dirs and doc != now and self.f.exists(self.f.NOTES + "/" + doc):
                self.note_doc(doc)
        if self.note.doc != now:
            self.note.set_doc(now)

    def collect(self):
        """Kindle で変えたものを控えに入れ、送る命令の並びを返す。SVG だけを見るので、ページは開いていてよい"""
        s, f = self.s, self.f
        ops, self.sent, self.size = [], {}, 0
        self.again = False
        if not s["epoch"]:
            return ops  # 初めて。先に受け取り、同じページを見つけてから送る
        dirs = dict((d["dir"], i) for i, d in s["docs"].items())
        names = {}
        for pid, p in s["pages"].items():
            names.setdefault(p["doc"], {})[p["name"]] = pid
        for doc in f.list_docs():
            local = self.local(doc)
            did = dirs.get(doc)
            if local is None or not local and did is None:
                continue
            if did is None:
                did = new_id()
                s["docs"][did] = {"name": doc, "dir": doc, "new": 1}
            if s["docs"][did].get("new"):
                ops.append({"doc": did, "name": s["docs"][did]["name"]})
                self.sent["d/" + did] = ""
            known = names.get(did, {})
            for n in known:
                if n not in local and not f.exists("%s/%s/%s.ink" % (f.NOTES, doc, n)):
                    self.drop(known[n], True)
            rows = [[None, s["pages"][known[n]]["ord"] if n in known else None, 0, None, 0, ""] for n in local]
            fill(rows)
            for n, row in zip(local, rows):
                pid = known.get(n)
                if pid is None:
                    pid = new_id()
                    s["pages"][pid] = {"doc": did, "name": n, "ord": row[ORD], "rev": 0, "head": {}, "stamp": None, "dirty": True}
                elif row[DIRTY]:
                    s["pages"][pid].update({"ord": row[ORD], "od": 1})
                self.page_ops(pid, doc, ops)
        for pid, rev in s["gone"].items():
            ops.append({"page": pid, "deleted": True, "base": rev})
            self.sent["p/" + pid] = ""
        self.save()
        return ops

    def page_ops(self, pid, doc, ops):
        p = self.s["pages"][pid]
        now = self.stamp(doc, p["name"])
        raw = None
        if not self.f.same_stamp(now, p["stamp"]):
            raw, els, bodies = self.scan(doc, p["name"])
            if raw is None:
                return
            self.note_items(pid, raw, els)
            p["stamp"] = self.seen(doc, p["name"])
        if not p["dirty"] and p["rev"] and not p.get("hd") and not p.get("od"):
            return
        if self.size > LOT:
            self.again = True
            return
        if raw is None:
            raw, els, bodies = self.scan(doc, p["name"])
            if raw is None:
                return
        hd = p.get("hd") if p["rev"] else inksvg.head(raw)
        if hd or not p["rev"] or p.get("od"):
            op = {"page": pid, "base": p["rev"]}
            if not p["rev"]:
                op["doc"] = p["doc"]
            if not p["rev"] or p.get("od"):
                op["ord"] = p["ord"]
            if hd:
                op["head"] = hd
            ops.append(op)
            self.sent["p/" + pid] = hd or {}
        e, x = self.items(pid)
        for i, b in zip(e, bodies):
            if not i[DIRTY]:
                continue
            if self.size > LOT:
                self.again = True
                return
            op = {"page": pid, "item": i[ID], "base": i[REV]}
            if i[DIRTY] & ORDER or not i[REV]:
                op["ord"] = i[ORD]
            if i[DIRTY] & BODY or not i[REV]:
                op["body"] = str(b, "utf-8")
                self.size += len(b)
            self.size += 100
            ops.append(op)
            self.sent[pid + "/" + i[ID]] = i[HASH]
        for i, rev in x.items():
            ops.append({"page": pid, "item": i, "deleted": True, "base": rev})
            self.sent[pid + "/" + i] = ""

    def note_items(self, pid, raw, els):
        """いまの SVG と照らし合わせて、控えを直す"""
        p = self.s["pages"][pid]
        e, x = self.items(pid)
        e, lost = diff(e, els)
        for i in lost:
            if i[REV] or self.pending(pid + "/" + i[ID]):  # サーバが知らないものは、消すまでもない
                x[i[ID]] = i[REV]
        self.put_items(pid, e, x)
        if p["rev"]:
            h = inksvg.head(raw)
            p["hd"] = dict((k, h[k]) for k in ("paper", "bg") if h[k] != p["head"].get(k, "plain" if k == "paper" else None))

    def pending(self, key):
        """送ったが、まだ答えを受け取っていないものか"""
        return key in ((self.s["push"] or {}).get("all") or ())

    def drop(self, pid, tell):
        """ページの控えを捨てる。tell なら、サーバにも消すと伝える"""
        p = self.s["pages"].pop(pid)
        if tell and (p["rev"] or self.pending("p/" + pid)):
            self.s["gone"][pid] = p["rev"]
        try:
            os.remove(self.f.sd_path("%s/%s.json" % (ITEMS, pid)))
        except OSError:
            pass

    def images(self, ops):
        """送る前に置いておく画像 [(名前, ファイル), …]"""
        out = []
        for o in ops:
            p = self.s["pages"].get(o.get("page"))
            names = ["img-" + n for n in inksvg.hrefs(o["body"].encode())] if "body" in o else []
            if (o.get("head") or {}).get("bg"):
                names.append(o["head"]["bg"])
            for n in names if p else ():
                path = "%s/%s/%s" % (self.f.NOTES, self.s["docs"][p["doc"]]["dir"], n)
                if n not in self.s["images"] and self.f.exists(path) and (n, path) not in out:
                    out.append((n, path))
        return out

    # --- 通信

    def url(self, route, params, body=None):
        """JWT を付けた URL。body は本文の SHA-256"""
        if body:
            params["sha256"] = body
        now = int(time.time()) + (self.s["off"] or 0)
        t = b64url(b'{"alg":"HS256","typ":"JWT"}') + "." + b64url(json.dumps(
            {"path": route, "params": params, "iat": now, "exp": now + TTL, "jti": binascii.hexlify(os.urandom(9)).decode()}).encode())
        t += "." + b64url(hmac_sha256(self.conf["key"].encode(), t.encode()))
        return self.conf["url"].rstrip("/") + route + "?jwt=" + t

    def curl(self, url, out, src=None):
        q = lambda v: "'" + v.replace("'", "'\\''") + "'"
        return "curl -s --connect-timeout 20 --max-time 90 %s-o %s -w '%%{http_code}' %s" % (
            "--data-binary %s " % q("@" + self.f.sd_path(src)) if src else "", q(out), q(url))

    def sha_file(self, path):
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                b = f.read(65536)
                if not b:
                    return binascii.hexlify(h.digest()).decode()
                h.update(b)

    def bg(self, url, out, src=None):
        """裏の curl。終わるまで yield し、状態を返す。返事は out に置く"""
        os.system("(%s >%s.w; mv %s.w %s.code) </dev/null 2>/dev/null &" % (self.curl(url, out, src), out, out, out))
        while True:
            try:
                with open(out + ".code") as f:
                    code = int(f.read().strip() or 0)
                break
            except OSError:
                yield
        os.remove(out + ".code")
        if not code:
            raise CloudError("中継サーバにつながりません")
        return code

    def answer(self, code, out):
        try:
            d = load_json(out)
            os.remove(out)
        except (OSError, ValueError):
            raise CloudError("中継サーバの返事が読めません（%d）" % code)
        if code == 401:
            raise NeedClock()
        if code == 404:
            self.on = False
            raise CloudError("中継サーバに、新しい保存場所の機能がまだありません")
        if code != 200:
            raise CloudError(str(d.get("error") or "中継サーバのエラー（%d）" % code))
        return d

    def tmp(self):
        try:
            os.mkdir(requests.TMP)
        except OSError:
            pass
        return "%s/inkbg%d-" % (requests.TMP, time.ticks_ms())

    def online(self):
        import netstat

        if netstat.on_lte():
            raise CloudError("LTE では通信しません")

    def ask(self, top, route, params, src=None):
        """1 回の依頼。時計がずれていれば、測り直してもう一度"""
        for k in range(2):
            out = "%s%s" % (top, digest(os.urandom(4)))
            code = yield from self.bg(self.url(route, dict(params), self.sha_file(src) if src else None), out, src)
            try:
                return self.answer(code, out)
            except NeedClock:
                if k:
                    raise CloudError("中継サーバの鍵か時計が違います")
            code = yield from self.bg(self.conf["url"].rstrip("/") + "/health", out)
            d = self.answer(code, out)
            self.s["off"] = int(d.get("at") or 0) - int(time.time())

    def check(self):
        """送って受け取る。少しずつ next で進める。答え（StopIteration の value）は、take に渡すもの。画面に入れるものが無ければ None。
        again なら、もう一度呼ぶ（送り残しがある）"""
        self.online()
        self.drop_got()
        for n in os.listdir(requests.TMP) if self.f.exists(requests.TMP) else ():  # 前に途中でやめた分
            if n.startswith("inkbg") and time.time() - os.stat(requests.TMP + "/" + n)[8] > 300:
                os.remove(requests.TMP + "/" + n)
        top = self.tmp()
        ops = self.collect()
        for n, path in self.images(ops):
            yield from self.ask(top, "/ink/image", {"name": n}, path)
            self.s["images"].append(n)
        was = self.s["push"]
        body = self.body(ops)
        ops = None
        epoch = self.s["epoch"]
        rows = {"docs": [], "pages": [], "items": []}
        first = True
        while True:
            self.put(top + "q", body)
            d = yield from self.ask(top, "/ink/sync", {}, top + "q")
            if d.get("reset"):  # 送ったものは当たっていない
                since, epoch = 0, d["epoch"]
                rows = {"docs": [], "pages": [], "items": [], "reset": 1}
                self.sent = {}
                self.again = True
            else:
                if first and d.get("seen"):  # 前に送ったものが、もう届いていた。いま送ったものは当たっていない
                    self.sent = was["sent"] if was else {}
                    self.again = True
                for k in ("docs", "pages", "items"):
                    rows[k] += d.get(k) or []
                since, epoch = d["rev"], d["epoch"]
                if not d.get("more"):
                    break
            first = False
            body = {"since": since, "epoch": epoch, "who": self.who(), "ops": []}
        os.remove(top + "q")
        rows["rev"], rows["epoch"] = since, epoch
        if self.s["epoch"] and not rows.get("reset") and not self.foreign(rows):
            self.quiet(rows)
            return None
        need = []
        for r in rows["items"]:
            need += [("img-" + n, r["page"]) for n in inksvg.hrefs((r.get("body") or "").encode())]
        need += [(r["head"]["bg"], r["id"]) for r in rows["pages"] if (r.get("head") or {}).get("bg")]
        docs = dict((r["id"], r["doc"]) for r in rows["pages"] if "doc" in r)
        for n, pid in need:
            did = (self.s["pages"].get(pid) or {}).get("doc") or docs.get(pid)
            d = self.s["docs"].get(did)
            if n not in self.got and not (d and self.f.exists("%s/%s/%s" % (self.f.NOTES, d["dir"], n))):
                out = top + n
                code = yield from self.bg(self.url("/ink/image", {"name": n}), out)
                if code == 200:
                    self.got[n] = out
                else:
                    raise CloudError("画像を受け取れませんでした（%d）" % code)
        return rows

    def who(self):
        return self.conf.get("name") or "kindle"

    def body(self, ops):
        """頼みの本文。答えを受け取るまで、同じ push の番号で送る（サーバは 2 度当てない）"""
        push = self.s["push"]
        if ops:
            push = push or {"id": new_id(), "sent": self.sent, "all": []}
            push["all"] = list(set(push["all"]) | set(self.sent))
            self.s["push"] = push
            self.save()
        d = {"since": self.s["rev"], "epoch": self.s["epoch"], "who": self.who(), "ops": ops}
        if push:
            d["push"] = push["id"]
        return d

    def foreign(self, rows):
        """自分が送ったもののほかに、変わったものがあるか"""
        s = self.s
        for r in rows["items"]:
            h = self.sent.get(r["page"] + "/" + r["id"])
            if h is None or h != ("" if r.get("deleted") else digest(r["body"].encode())):
                return True
        for r in rows["pages"]:
            h = self.sent.get("p/" + r["id"])
            p = s["pages"].get(r["id"])
            if r.get("deleted"):
                if h != "" or p:
                    return True
            elif not h and h != {} or not p or p["ord"] != r["ord"] or p["doc"] != r["doc"] or \
                    not same_head(dict(p["head"], **h), r["head"]):
                return True
        for r in rows["docs"]:
            d = s["docs"].get(r["id"])
            if r.get("deleted") or not d or d["name"] != r["name"]:
                return True
        return False

    def quiet(self, rows):
        """返ってきたのが自分の送ったものだけのとき: 控えだけを直す（ページは開いたままでよい）"""
        s = self.s
        for r in rows["pages"]:
            if not r.get("deleted"):
                s["pages"][r["id"]].update({"rev": r["rev"], "head": r["head"]})
        per = {}
        for r in rows["items"]:
            per.setdefault(r["page"], {})[r["id"]] = r
        for pid, rs in per.items():
            if pid in s["pages"]:
                e, x = self.items(pid)
                for i in e:
                    if i[ID] in rs:
                        i[REV] = rs[i[ID]]["rev"]
                self.put_items(pid, e, x)
        self.acked({"items": []})
        s["rev"], s["epoch"] = rows["rev"], rows["epoch"]
        self.save()

    def leave(self):
        """終わるとき。変えたものを裏で送り、待たない。届かなければ、次に開いたときに送る"""
        try:
            self.online()
            ops = self.collect()
            if not ops:
                return
            top = self.tmp()
            cmd = []
            for n, path in self.images(ops):
                cmd.append("[ $(%s) = 200 ]" % self.curl(self.url("/ink/image", {"name": n}, self.sha_file(path)), top + "o", path))
            self.put(top + "q", self.body(ops))
            cmd.append(self.curl(self.url("/ink/sync", {}, self.sha_file(top + "q")), top + "o", top + "q"))
            os.system("(%s; rm -f %so %sq) </dev/null >/dev/null 2>&1 &" % (" && ".join(cmd), top, top))
        except (CloudError, OSError, ValueError, KeyError) as e:
            print("inknote: leave", repr(e))

    def drop_got(self):
        for p in self.got.values():
            try:
                os.remove(p)
            except OSError:
                pass
        self.got = {}

    # --- 受け取ったものを入れる

    def take(self, rows):
        """check の答えを Kindle に入れる。変わったページの (文書, 名前) の並びを返す。ページは開いていないこと"""
        s, f = self.s, self.f
        first = not s["epoch"]
        if first:
            self.again = True
        if rows.get("reset"):
            self.forget(rows)
        self.names = {}
        before = dict((i, (s["docs"][p["doc"]]["dir"], p["name"])) for i, p in s["pages"].items())
        for r in rows["docs"]:
            self.take_doc(r, first)
        items = {}
        for r in rows["items"]:
            items.setdefault(r["page"], []).append(r)
        loose = self.loose(rows, items) if first else {}
        touched, changed = set(), []
        for r in sorted(rows["pages"], key=lambda r: (r.get("ord") or 0, r["id"])):
            pid = r["id"]
            p = s["pages"].get(pid)
            if r.get("deleted"):
                s["gone"].pop(pid, None)
                if p:
                    doc = s["docs"][p["doc"]]["dir"]
                    if self.edited(pid, doc):  # 消された後に直したので、送り直して戻す
                        p["rev"] = 0
                        self.again = True
                        continue
                    self.note_doc(doc)
                    self.note.drop_page(p["name"])
                    self.drop(pid, False)
                    touched.add(doc)
                continue
            if pid in s["gone"] and self.sent.get("p/" + pid) != "":
                s["gone"][pid] = r["rev"]  # 受け取る間に、Kindle で消した
                items.pop(pid, None)
                self.again = True
                continue
            s["gone"].pop(pid, None)
            if r["doc"] not in s["docs"]:
                continue
            doc = s["docs"][r["doc"]]["dir"]
            if p is None:
                name = loose.get(pid)
                p = s["pages"][pid] = {"doc": r["doc"], "name": name or self.fresh(doc), "stamp": None, "dirty": False, "head": {}, "fit": bool(name)}
            items.setdefault(pid, [])
            p.update({"ord": r["ord"], "rev": r["rev"], "head": r["head"]})
            touched.add(doc)
        for pid in items:
            p = s["pages"].get(pid)
            if p and p["rev"]:
                doc = s["docs"][p["doc"]]["dir"]
                if self.take_items(pid, p, doc, items[pid]):
                    changed.append(pid)
                    touched.add(doc)
        for doc in touched:
            self.arrange(doc)
            self.note_doc(doc)  # SVG を読み込ませる
        self.acked(rows)
        for i in [i for i, d in s["docs"].items() if d.get("dead")]:
            self.bury(i)
        for i, p in s["pages"].items():
            now = s["docs"][p["doc"]]["dir"], p["name"]
            if i in before and before[i] != now:
                self.names[before[i]] = now
        s["rev"], s["epoch"] = rows["rev"], rows["epoch"]
        self.drop_got()
        self.save()
        return [(s["docs"][s["pages"][i]["doc"]]["dir"], s["pages"][i]["name"]) for i in changed if i in s["pages"]]

    def forget(self, rows):
        """DB が控えから戻された。そこに無いものは、Kindle にあるものを足し直す"""
        s = self.s
        have = dict((k, set(r["id"] for r in rows[k])) for k in ("docs", "pages"))
        own = {}
        for r in rows["items"]:
            own.setdefault(r["page"], set()).add(r["id"])
        for i, d in s["docs"].items():
            if i not in have["docs"]:
                d["new"] = 1
        for i, p in s["pages"].items():
            if i not in have["pages"]:
                p["rev"] = 0
            e, x = self.items(i)
            for v in e:
                if v[ID] not in own.get(i, ()):
                    v[REV], v[DIRTY] = 0, BODY | ORDER
            self.put_items(i, e, dict((k, v) for k, v in x.items() if k in own.get(i, ())))
        s["gone"] = dict((i, r) for i, r in s["gone"].items() if i in have["pages"])
        s["push"], s["images"] = None, []

    def note_doc(self, doc):
        self.note.set_doc(doc)
        if self.note.xdirty:
            self.note.write_svgs()

    def edited(self, pid, doc):
        """送った後に、Kindle で直しているか"""
        p = self.s["pages"][pid]
        raw, els, _b = self.scan(doc, p["name"])
        if raw is not None and not self.f.same_stamp(self.stamp(doc, p["name"]), p["stamp"]):
            self.note_items(pid, raw, els)
            p["stamp"] = self.seen(doc, p["name"])
        return p["dirty"]

    def take_doc(self, r, first):
        d = self.s["docs"].get(r["id"])
        if r.get("deleted"):
            if d:
                d["dead"] = 1
            return
        if d is None:
            doc = name = r["name"].replace("/", "_").lstrip(".") or "文書"
            k = 2
            used = [x["dir"] for x in self.s["docs"].values()]
            while doc in used or not first and self.f.exists(self.f.NOTES + "/" + doc):
                doc, k = "%s (%d)" % (name, k), k + 1
            self.f.mkdirs(self.f.NOTES + "/" + doc)
            self.s["docs"][r["id"]] = {"name": r["name"], "dir": doc}
            return
        d.pop("dead", None)
        d.pop("new", None)
        if d["name"] != r["name"]:
            d["name"] = r["name"]
            to = r["name"].replace("/", "_").lstrip(".")
            if to and not self.f.exists(self.f.NOTES + "/" + to):
                self.note.rename_doc(d["dir"], to)
                d["dir"] = to

    def bury(self, did):
        """ほかで消された文書。ページが残っていなければ、フォルダも消す"""
        s = self.s
        d = s["docs"][did]
        base = self.f.NOTES + "/" + d["dir"]
        for pid in [i for i, p in s["pages"].items() if p["doc"] == did]:
            if self.edited(pid, d["dir"]):
                d.pop("dead")  # 直しているものがあるので、送り直して残す
                d["new"] = 1
                for i, p in s["pages"].items():
                    if p["doc"] == did and p["dirty"]:
                        p["rev"] = 0
                self.again = True
                return
        self.note_doc(d["dir"])
        for pid in [i for i, p in s["pages"].items() if p["doc"] == did]:
            self.note.drop_page(s["pages"][pid]["name"])
            self.drop(pid, False)
        del s["docs"][did]
        try:
            names = os.listdir(self.f.sd_path(base))
            if not any(n.endswith((".ink", ".svg")) for n in names):
                for n in names:
                    os.remove(self.f.sd_path(base + "/" + n))
                os.rmdir(self.f.sd_path(base))
        except OSError:
            pass

    def fresh(self, doc):
        """足すページの仮の名前（最後。順は arrange で直す）"""
        names = (self.local(doc) or []) + [p["name"] for p in self.s["pages"].values() if self.s["docs"][p["doc"]]["dir"] == doc]
        return "%03d" % (max([self.f.page_key(n)[0] for n in names] or [0]) + 1)

    def loose(self, rows, items):
        """初めての同期。サーバのページと、Kindle に前からあるページの、同じものどうし {サーバのページ: Kindle の名前}"""
        old = (load(OLD).get("svg")) or {}
        out = {}
        for did, d in self.s["docs"].items():
            doc = d["dir"]
            sets = {}
            for n in self.local(doc) or ():
                sets[n] = set(h for h, _r in self.scan(doc, n)[1])
            score = []
            for k, r in enumerate([r for r in rows["pages"] if r.get("doc") == did]):
                a = set(digest(i["body"].encode()) for i in items.get(r["id"], ()) if not i.get("deleted"))
                for j, n in enumerate(sets):
                    both = len(a & sets[n])
                    if both * 2 >= max(len(a), len(sets[n]), 1):
                        score.append((-both, abs(k - j), r["id"], n))
            for _b, _d, pid, n in sorted(score):
                if pid not in out and n in sets:
                    out[pid] = n
                    del sets[n]
                    was = ((old.get(doc) or {}).get("pages") or {}).get(n) or {}
                    if self.f.same_stamp(self.stamp(doc, n), was.get("stamp")):
                        out[pid] = n + "="  # ドライブと同じだった。サーバの方に合わせる
        return out

    def take_items(self, pid, p, doc, rows):
        """ページの中身を合わせる。SVG が変わったら True"""
        fit = p.pop("fit", False)
        clean = p["name"].endswith("=")
        if clean:
            p["name"] = p["name"][:-1]
            if rows and max([r["rev"] for r in rows]) <= p["rev"] + len(rows):
                clean = False  # サーバの方は、引っ越してから直されていない。違う所は、その後に Kindle で直したもの
        raw, els, bodies = self.scan(doc, p["name"])
        if fit and not clean:  # 前からあるページ: サーバの並びを控えとみなして、違う所だけを Kindle の直しにする
            base = sorted([[r["id"], r["ord"], r["rev"], digest(r["body"].encode()), 0, inksvg.role(r["body"].encode())]
                           for r in rows], key=lambda e: (e[ORD], e[ID]))
            e, _lost = diff(base, els)
            x = {}
        elif fit or raw is None:
            e, x, els, bodies = [], {}, [], []
        else:
            e, x = self.items(pid)
            if [i[HASH] for i in e] != [h for h, _r in els]:
                self.note_items(pid, raw, els)
                e, x = self.items(pid)
        if fit and clean:
            raw = None
        mine = bool(x) or any(i[DIRTY] for i in e)
        hd, sent = p.get("hd") or {}, self.sent.get("p/" + pid) or {}
        hd = p["hd"] = dict((k, v) for k, v in hd.items() if k not in sent or sent[k] != v)  # 送った後に変えた紙
        text = dict((i[ID], b) for i, b in zip(e, bodies))
        at = dict((i[ID], i) for i in e)
        other = False
        for r in rows:
            iid = r["id"]
            key = pid + "/" + iid
            i = at.get(iid)
            sent = self.sent.get(key)
            if r.get("deleted"):
                x.pop(iid, None)
                if i:
                    if i[DIRTY] and sent != i[HASH]:
                        i[REV] = 0
                        self.again = True
                    else:
                        e.remove(i)
                        other = True
                continue
            if iid in x:
                if sent != "":  # 送った後に消した
                    x[iid] = r["rev"]
                    self.again = True
                    continue
                del x[iid]
            b = r["body"].encode()
            h = digest(b)
            if i is None:
                i = [iid, r["ord"], r["rev"], h, 0, inksvg.role(b)]
                e.append(i)
                text[iid] = b
                other = True
                continue
            i[REV] = r["rev"]
            if i[DIRTY] and sent != i[HASH] and h != i[HASH]:
                self.again = True
                continue  # 送った後に、また直した
            if h != i[HASH] or i[ORD] != r["ord"] and not is_part(i):
                other = True
            i[ORD], i[HASH], i[DIRTY] = r["ord"], h, 0
            text[iid] = b
        e.sort(key=lambda i: (i[ORD], i[ID]))
        head = dict(p["head"], **hd)
        bodies2 = [text[i[ID]] for i in e]
        new = raw
        if raw is None or bodies2 != bodies or not same_head(head, inksvg.head(raw)):
            new = inksvg.build(head, self.s["docs"][p["doc"]]["name"], bodies2)
        bodies = bodies2 = text = None
        wrote = False
        if new != raw:
            for n in ["img-" + n for n in inksvg.hrefs(new)]:
                dst = "%s/%s/%s" % (self.f.NOTES, doc, n)
                if n in self.got and not self.f.exists(dst):
                    with open(self.got[n], "rb") as a, open(dst + ".new", "wb") as b:
                        b.write(inksvg.read_all(a))
                    os.rename(self.f.sd_path(dst + ".new"), self.f.sd_path(dst))
                if n not in self.s["images"]:
                    self.s["images"].append(n)
            path = self.svg(doc, p["name"])
            inksvg.save(path, new)
            os.rename(self.f.sd_path(path + ".new"), self.f.sd_path(path))
            self.note.svg_changed(doc, p["name"])
            p["stamp"] = self.seen(doc, p["name"])
            wrote = True
            if other and not fit and (mine or any(k.startswith(pid + "/") for k in self.sent)):
                p["late"] = 1
        self.put_items(pid, e, x)
        return wrote

    def acked(self, rows):
        """送ったのに行が返ってこなかったもの（もう同じだった）も、送り終えたことにする"""
        s = self.s
        back = set(r["page"] + "/" + r["id"] for r in rows["items"])
        pages = {}
        for k, h in self.sent.items():
            a, _s, b = k.partition("/")
            if a == "p":
                if h == "":
                    s["gone"].pop(b, None)
                elif b in s["pages"]:
                    p = s["pages"][b]
                    p.pop("od", None)
                    p["hd"] = dict((n, v) for n, v in (p.get("hd") or {}).items() if n not in h or h[n] != v)
            elif a == "d":
                if b in s["docs"]:
                    s["docs"][b].pop("new", None)
            elif k not in back and a in s["pages"]:
                pages.setdefault(a, {})[b] = h
        for pid, m in pages.items():
            e, x = self.items(pid)
            for i in e:
                if i[DIRTY] and m.get(i[ID]) == i[HASH]:
                    i[DIRTY] = 0
            for i in [i for i in x if m.get(i) == ""]:
                del x[i]
            self.put_items(pid, e, x)
        s["push"] = None
        self.sent = {}

    def arrange(self, doc):
        """ページの名前の順を、サーバの順に合わせる"""
        ps = [p for p in self.s["pages"].values() if self.s["docs"][p["doc"]]["dir"] == doc]
        ps.sort(key=lambda p: p["ord"])
        key = self.f.page_key
        if all(key(ps[i]["name"]) < key(ps[i + 1]["name"]) for i in range(len(ps) - 1)):
            return
        rest = [n for n in self.local(doc) or () if n not in [p["name"] for p in ps]]  # まだ送っていないページは、後ろへ
        self.note_doc(doc)
        names = [p["name"] for p in ps] + rest
        for k, n in enumerate(names):
            self.note.move_page(n, "9%05d" % k)
        for k in range(len(names)):
            self.note.move_page("9%05d" % k, "%03d" % (k + 1))
            if k < len(ps):
                ps[k]["name"] = "%03d" % (k + 1)
                ps[k]["stamp"] = self.seen(doc, ps[k]["name"])

    def late(self, doc, name):
        """ほかの直しと合わせたので、部品の計算をし直すページか（聞いたら、印を消す）"""
        pid = self.find(doc, name)
        if pid and self.s["pages"][pid].pop("late", None):
            self.save()
            return True
        return False
