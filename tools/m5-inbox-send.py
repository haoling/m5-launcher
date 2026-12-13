#!/usr/bin/env python3
"""受け取り箱（workers/inbox）へ、PC からファイルを送る。send.html のコマンド版。

Python 3.8 以上の標準ライブラリだけで動く（pip で入れるものは無い）。
m5-launcher（https://github.com/haoling/m5-launcher）の一部。送信ページからもダウンロードできる。

使い方:
  # 端末を覚える（端末 ID か、QR コードの URL。覚えた端末は ~/.config/m5-inbox.json に残る）
  python3 tools/m5-inbox-send.py add ABCD-EFGH-JKMN
  python3 tools/m5-inbox-send.py add 'https://haoling.github.io/m5-launcher/send.html#d=ABCDEFGHJKMN'

  # ファイルを送る（覚えた端末が 1 台なら端末の指定はいらない）
  python3 tools/m5-inbox-send.py send book.m5b other.txt
  python3 tools/m5-inbox-send.py send novel.m5b      # 分けた本は、中身（novel.m5b1, …）も一緒に送る
  python3 tools/m5-inbox-send.py send --last-parts 2 novel.m5b   # 中身は後ろの 2 つだけ（連載の更新向け）
  python3 tools/m5-inbox-send.py send -d clock bg1.jpg bg2.jpg     # 取り込み先の下の clock フォルダへ
  python3 tools/m5-inbox-send.py send -D ABCD-EFGH-JKMN book.m5b   # 端末を指定（覚えた名前か ID）
  echo こんにちは | python3 tools/m5-inbox-send.py send -n memo.txt -   # 標準入力から

  # 箱の中身を見る・取り消す
  python3 tools/m5-inbox-send.py list
  python3 tools/m5-inbox-send.py cancel <fid>        # all ですべて取り消す

  # 覚えた端末の一覧・忘れる
  python3 tools/m5-inbox-send.py devices
  python3 tools/m5-inbox-send.py forget ABCD-EFGH-JKMN

端末は環境変数 M5_INBOX_DEVICE（端末 ID か URL）でも指定できる。

管理者モード（--root）:
  python3 tools/m5-inbox-send.py send --root -d apps/picross main.py   # microSD の /apps/picross/main.py に置く
  取り込み先ではなく microSD の頭から -d のフォルダに置く。受け取り箱の管理者の鍵（Worker の secret の
  ADMIN_TOKEN と同じもの）を環境変数 M5_INBOX_ADMIN_TOKEN に入れておくこと。端末が同じものを
  持っているかの照らし合わせはしない（本だけが対象のため）。

分けた本（m5book-convert.py --split で作ったもの）:
  目次（.m5b）を指定すると、中身（.m5b1, .m5b2, …）も一緒に送る（中身を先に、目次を最後に）。
  --last-parts N を付けると、一緒に送る中身は目次ごとに後ろの N 個だけになる（0 なら目次だけ。
  中身の数より大きければ全部）。連載の更新で変わるのはふつう後ろのほうだけなので、そのとき向け。
  フォント（.m5bf）は --last-parts によらず送る（新しい字が増えていなければ、端末と同じなので送られない）。
  どの中身かは、フォルダにあるファイルではなく目次に書かれた中身の数で決める（変換し直したあとに
  古い番号のファイルが残っていても送らない）。無いと困るのは選んだ中身だけで、ほかは無くてもよい。
  端末が同じもの（名前と中身が同じ）を持っているファイルと、同じものが箱に入っているファイルは送らない
  （端末は、受け取り箱アプリを起動するたびに、持っている本を受け取り箱に知らせている）。
  --force を付けると、同じでも送る。
"""

import argparse
import hashlib
import json
import os
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

DEFAULT_SERVER = "https://m5-inbox.poko.be/"
MAX_SIZE = 25 * 1024 * 1024
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
STORE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "m5-inbox.json")
UA = "m5-launcher-send/1"


class Fail(Exception):
    pass


# ---------------------------------------------------------------- 端末 ID


def normalize_id(text):
    t = str(text or "").upper()
    for c in " \t-_.":
        t = t.replace(c, "")
    return t.replace("O", "0").replace("I", "1").replace("L", "1").replace("U", "V")


def check_id(i):
    """正しければ None、違えば理由。web/inbox.js の checkId と同じ。"""
    if len(i) != 12:
        return "12 文字です（今は %d 文字）" % len(i)
    if any(c not in ALPHABET for c in i):
        return "使えない字が入っています"
    total = 0
    factor = 1
    for c in reversed(i):
        add = factor * ALPHABET.index(c)
        factor = 1 if factor == 2 else 2
        total += add // 32 + add % 32
    return None if total % 32 == 0 else "打ち間違いがあるようです（端末の画面と見比べてください）"


def format_id(i):
    return "-".join(i[k : k + 4] for k in range(0, len(i), 4))


def parse_pairing(text):
    """端末 ID・send.html#d=...&s=... の URL のどちらかから {id, server} を作る。"""
    text = str(text or "").strip()
    i, server = text, DEFAULT_SERVER
    if "d=" in text:
        q = urllib.parse.parse_qs(text.split("#")[-1].split("?")[-1])
        i = (q.get("d") or [""])[0]
        server = (q.get("s") or [DEFAULT_SERVER])[0]
    i = normalize_id(i)
    err = check_id(i)
    if err:
        raise Fail("端末 ID が違います: " + err)
    return {"id": i, "server": server}


# ---------------------------------------------------------------- 覚えた端末


def load_devices():
    try:
        with open(STORE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def save_devices(devs):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "w", encoding="utf-8") as f:
        json.dump(devs, f, ensure_ascii=False, indent=2)


def pick_device(spec):
    """--device・環境変数・覚えた端末から送り先を決める。"""
    spec = spec or os.environ.get("M5_INBOX_DEVICE")
    devs = load_devices()
    if spec:
        for d in devs:
            if d.get("name") == spec:
                return d
        try:
            dev = parse_pairing(spec)
        except Fail:
            raise Fail("端末が見つかりません: " + spec) from None
        for d in devs:
            if d["id"] == dev["id"]:
                return d
        return dev
    if len(devs) == 1:
        return devs[0]
    if not devs:
        raise Fail("送り先の端末がありません。先に `add <端末ID>` で覚えるか、-D で指定してください")
    names = ", ".join("%s (%s)" % (d.get("name", "?"), format_id(d["id"])) for d in devs)
    raise Fail("端末が複数あります。-D で指定してください: " + names)


# ---------------------------------------------------------------- HTTP


def base(dev):
    return dev.get("server", DEFAULT_SERVER).rstrip("/") + "/api/devices/" + dev["id"]


def call(method, url, data=None, headers=None, retry=6):
    req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": UA, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            body = r.read()
    except urllib.error.HTTPError as e:
        body = e.read()
        if e.code == 429 and retry > 0:
            # 回数制限（1 分あたり）。たくさん送るときは少し待ってやり直す
            print("  （回数制限にかかったので、少し待ちます）", file=sys.stderr)
            time.sleep(15)
            return call(method, url, data, headers, retry - 1)
        try:
            msg = json.loads(body).get("error")
        except ValueError:
            msg = None
        raise Fail(msg or "HTTP %d" % e.code) from None
    except urllib.error.URLError as e:
        raise Fail("つながりませんでした: %s" % e.reason) from None
    return json.loads(body) if body else None


def device_info(dev):
    return call("GET", base(dev))


def device_have(dev):
    """端末が持っている本（取り込み先からのパス → SHA-256）。古い受け取り箱なら空"""
    try:
        return (call("GET", base(dev) + "/have") or {}).get("files") or {}
    except Fail:
        return {}


def is_part(name):
    """分けた本の中身（.m5b1, .m5b2, …）とフォント（.m5bf）。目次より先に送る"""
    n = name.lower()
    i = n.rfind(".m5b")
    return i >= 0 and i + 4 < len(n) and (n[i + 4 :].isdigit() or n[i + 4 :] == "f")


def split_parts(path):
    """分けた本の目次（.m5b）なら (中身のファイルのパスの並び, フォントの .m5bf のパスの並び)。
    そうでなければ None"""
    if not path.lower().endswith(".m5b"):
        return None
    try:
        with open(path, "rb") as f:
            head = f.read(12)
            if head[:8] not in (b"M5BOOK\x00\x03", b"M5BOOK\x00\x08"):
                return None
            (n,) = struct.unpack("<I", head[8:12])
            meta = json.loads(f.read(n).decode("utf-8"))
    except (OSError, ValueError):
        return None
    parts = [path + str(k + 1) for k in range(len(meta.get("parts") or []))]
    return parts, [path + "f"] if meta.get("fontfile") else []


def list_files(dev):
    return (call("GET", base(dev) + "/files") or {}).get("files") or []


def drop_older(dev, sent):
    """send_bytes で入れたもの（sent）と同じフォルダ・同じ名前で、箱に残っている古いものを取り消す。

    あとから送ったものだけを残すため。Worker でも消しているが、KV の一覧の遅れで漏れたものや、
    古い Worker のときのために送る側でも消す。取り消した数を返す。
    """
    if not sent or not sent.get("fid"):
        return 0
    n = 0
    for f in list_files(dev):
        if f["fid"] == sent["fid"] or f.get("name") != sent.get("name") or (f.get("dir") or "") != (sent.get("dir") or ""):
            continue
        if bool(f.get("root")) != bool(sent.get("root")):
            continue
        if sent.get("t") and (f.get("t") or 0) > sent["t"]:
            continue  # 自分よりあとに（別の人が）送ったものは残す
        try:
            call("DELETE", base(dev) + "/files/" + f["fid"])
            n += 1
        except Fail:
            pass  # もう受け取られた・消えたとき
    return n


def compress(data):
    """生の deflate に圧縮する。9 割より小さくならなければ（JPEG・.m5b など）None。"""
    if len(data) < 1024:
        return None
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    z = c.compress(data) + c.flush()
    return z if len(z) < len(data) * 0.9 else None


def send_bytes(dev, data, name, folder="", admin=None):
    """縮むものは圧縮して送る（遅い回線でも速く届くよう。端末が受け取りながら戻す）。
    admin（管理者の鍵）を渡すと root=1 で、microSD の頭から folder に置く。"""
    q = {"name": name}
    if folder:
        q["dir"] = folder
    headers = {"Content-Type": "application/octet-stream"}
    if admin:
        q["root"] = "1"
        headers["Authorization"] = "Bearer " + admin
    z = compress(data)
    if z is not None:
        q.update({"z": "1", "h": hashlib.sha256(data).hexdigest(), "size": str(len(data))})
        data = z
    if len(data) > MAX_SIZE:
        raise Fail("25 MiB を超えるファイルは送れません（圧縮したあとの大きさ）: " + name)
    url = base(dev) + "/files?" + urllib.parse.urlencode(q)
    r = call("PUT", url, data, headers) or {}
    if z is not None:
        r["stored"] = len(z)  # 圧縮したあとの大きさ（表示用）
    return r


def size_text(size, stored=None):
    """「1.9 MiB」か、圧縮したものは「1.9 MiB → 184.0 KiB（圧縮）」"""
    return human(size) if stored is None else "%s → %s（圧縮）" % (human(size), human(stored))


# ---------------------------------------------------------------- コマンド


def human(n):
    for unit in ("B", "KiB", "MiB"):
        if n < 1024 or unit == "MiB":
            return ("%d %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= 1024


def cmd_add(a):
    dev = parse_pairing(a.device)
    if a.server:
        dev["server"] = a.server
    info = device_info(dev)
    dev["name"] = a.name or info.get("name") or "M5"
    devs = [d for d in load_devices() if d["id"] != dev["id"]]
    devs.insert(0, dev)
    save_devices(devs)
    print("覚えました: %s (%s)  取り込み先 %s" % (dev["name"], format_id(dev["id"]), info.get("dest", "/books")))


def cmd_devices(a):
    devs = load_devices()
    if not devs:
        print("覚えた端末はありません（%s）" % STORE)
    for d in devs:
        extra = "" if d.get("server", DEFAULT_SERVER) == DEFAULT_SERVER else "  " + d["server"]
        print("%s  %s%s" % (format_id(d["id"]), d.get("name", ""), extra))


def cmd_forget(a):
    dev = pick_device(a.device)
    save_devices([d for d in load_devices() if d["id"] != dev["id"]])
    print("忘れました: %s" % format_id(dev["id"]))


def cmd_send(a):
    dev = pick_device(a.device)
    info = device_info(dev)
    admin = None
    if a.root:
        admin = os.environ.get("M5_INBOX_ADMIN_TOKEN")
        if not admin:
            raise Fail("--root には環境変数 M5_INBOX_ADMIN_TOKEN（管理者の鍵）が要ります")
        dest = "/" + a.dir.strip("/") if a.dir else "/"
    else:
        dest = info.get("dest", "/books").rstrip("/") + ("/" + a.dir.strip("/") if a.dir else "")
    print("送り先: %s (%s) → %s" % (info.get("name", ""), format_id(dev["id"]), dest))
    if a.name and len(a.files) != 1:
        raise Fail("-n はファイルが 1 つのときだけ使えます")
    # 分けた本は中身も送る。中身を先に、目次を後に（端末が目次だけ新しくならないように）
    paths = []
    split = False
    for path in a.files:
        parts = split_parts(path) if path != "-" else None
        if parts:
            if a.name:
                raise Fail("分けた本には -n を使えません（中身のファイルの名前が合わなくなるため）")
            split = True
            parts, fontfiles = parts
            if a.last_parts is not None:
                parts = parts[-a.last_parts :] if a.last_parts else []
            # フォント（.m5bf）は --last-parts によらず送る（変わっていなければ、端末と同じなので送られない）
            parts += fontfiles
            missing = [p for p in parts if not os.path.exists(p)]
            if missing:
                raise Fail("分けた本の中身がありません: " + ", ".join(missing))
            paths += [(p, False) for p in parts]
        paths.append((path, True))
    paths.sort(key=lambda e: 0 if is_part(e[0]) else 1)
    have = device_have(dev) if not a.force and not a.root else {}
    pending = {}
    if not a.force:
        try:
            pending = {
                ((f.get("dir") or ""), f.get("name")): f.get("h")
                for f in list_files(dev)
                if bool(f.get("root")) == bool(a.root)
            }
        except Fail:
            pass
    folder = "/".join(p for p in a.dir.split("/") if p) if a.dir else ""
    ok = True
    sent = skipped = 0
    for path, given in paths:
        if path == "-":
            data = sys.stdin.buffer.read()
            name = a.name or "stdin.txt"
        else:
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError as e:
                print("  × %s: 読めません (%s)" % (path, e.strerror), file=sys.stderr)
                ok = False
                continue
            name = a.name or os.path.basename(path)
        h = hashlib.sha256(data).hexdigest()
        rel = (folder + "/" if folder else "") + name
        if not a.force and (have.get(rel) == h or pending.get((folder, name)) == h):
            skipped += 1
            if given or not split:
                print("  = %s  %s  （%s）" % (name, human(len(data)), "端末にあるものと同じ" if have.get(rel) == h else "同じものが箱にある"))
            continue
        try:
            r = send_bytes(dev, data, name, a.dir, admin)
            replaced = r.get("replaced") or 0
            if r.get("skipped"):
                skipped += 1
                print("  = %s  %s  （%s）" % (name, human(len(data)), "端末にあるものと同じ" if r["skipped"] == "device" else "同じものが箱にある"))
                continue
            if not is_part(name):
                try:
                    replaced = max(replaced, drop_older(dev, r))
                except Fail:
                    pass  # 一覧が取れなくても、送れたことに変わりはない
            sent += 1
            print("  ✓ %s  %s  (fid %s)%s" % (r.get("name", name), size_text(len(data), r.get("stored")), r.get("fid"),
                                            "  箱にあった同じ名前の古いものと入れ替えました" if replaced else ""))
        except Fail as e:
            print("  × %s: %s" % (name, e), file=sys.stderr)
            ok = False
    if skipped:
        print("同じものがあった %d 件は送りませんでした（--force で送れます）" % skipped)
    if ok and sent:
        print("端末で受け取り箱アプリを起動すると取り込みます（反映まで最大 1 分ほどかかることがあります）")
    return 0 if ok else 1


def non_negative_int(text):
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError("0 以上の整数を指定してください: %r" % text) from None
    if n < 0:
        raise argparse.ArgumentTypeError("0 以上の整数を指定してください: %d" % n)
    return n


def cmd_list(a):
    dev = pick_device(a.device)
    files = list_files(dev)
    if not files:
        print("箱は空です")
    for f in sorted(files, key=lambda f: f.get("t") or 0):
        path = (f.get("dir") + "/" if f.get("dir") else "") + (f.get("name") or "?")
        if f.get("root"):
            path = "/" + path + "  （管理者・microSD の頭から）"
        packed = "  （圧縮して %s）" % human(f["c"]) if f.get("z") and f.get("c") is not None else ""
        print("%s  %10s  %s%s" % (f["fid"], human(f.get("size") or 0), path, packed))


def cmd_cancel(a):
    dev = pick_device(a.device)
    fids = [f["fid"] for f in list_files(dev)] if a.fids == ["all"] else a.fids
    for fid in fids:
        call("DELETE", base(dev) + "/files/" + fid)
        print("取り消しました: " + fid)


def main(argv=None):
    p = argparse.ArgumentParser(description="受け取り箱（m5-inbox）へファイルを送る")
    sub = p.add_subparsers(dest="cmd", required=True)

    def dev_opt(sp):
        sp.add_argument("-D", "--device", help="端末（覚えた名前・端末 ID・QR コードの URL）")

    s = sub.add_parser("add", help="端末を覚える")
    s.add_argument("device", help="端末 ID か QR コードの URL")
    s.add_argument("--name", help="覚える名前（省略時は端末の名前）")
    s.add_argument("--server", help="受け取り箱の URL（省略時は %s）" % DEFAULT_SERVER)
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("devices", help="覚えた端末の一覧")
    s.set_defaults(func=cmd_devices)

    s = sub.add_parser("forget", help="端末を忘れる")
    s.add_argument("device", nargs="?")
    s.set_defaults(func=cmd_forget)

    s = sub.add_parser("send", help="ファイルを送る")
    dev_opt(s)
    s.add_argument("-d", "--dir", default="", help="取り込み先の下のフォルダ（例: clock）")
    s.add_argument("-n", "--name", help="端末に置くファイル名（ファイル 1 つのとき）")
    s.add_argument("--force", action="store_true", help="端末や箱に同じものがあっても送る")
    s.add_argument("--root", action="store_true",
                   help="管理者モード: 取り込み先ではなく microSD の頭から -d のフォルダに置く"
                        "（環境変数 M5_INBOX_ADMIN_TOKEN が要る）")
    s.add_argument("--last-parts", type=non_negative_int, metavar="N",
                   help="分けた本の中身は、目次ごとに後ろの N 個だけ送る（0 で目次だけ。"
                        "省略時は全部。どれを送るかは目次に書かれた中身の数で決める）")
    s.add_argument("files", nargs="+", help="送るファイル（- で標準入力）")
    s.set_defaults(func=cmd_send)

    s = sub.add_parser("list", help="箱の中身を見る")
    dev_opt(s)
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("cancel", help="箱から取り消す")
    dev_opt(s)
    s.add_argument("fids", nargs="+", help="fid（all ですべて）")
    s.set_defaults(func=cmd_cancel)

    a = p.parse_args(argv)
    try:
        return a.func(a) or 0
    except Fail as e:
        print("エラー: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
