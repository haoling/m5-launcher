# マンガ: Ubooquity（v3）とのやりとり
#
# 通信は Kindle の curl に頼む（静的リンクの micropython は HTTPS と名前解決ができないため）。
#   一覧（OPDS）と表紙   … HTTP Basic 認証（curl の設定ファイルに user を書いて -K で渡す）
#   ページ画像としおり   … Web と同じフォームログインのクッキー（cookie jar）
#
# ログイン: GET / の serversalt と servertime を読み、
#   hash = HMAC-SHA256(key=HMAC-SHA256(key=パスワード, salt), servertime)
# を login・servertime・hash と一緒に POST / する。返ってきたクッキーを以後使う。
#
# 接続先は /var/local/m5manga/server.json（{"url": "https://…/ubooquity", "user": …, "password": …}）。
# USB でつないだときに見える /mnt/us ではなく、root だけが読める所に置く。試験用に M5K_MANGA_SERVER で変えられる。
import hashlib
import json
import os

CONF_DIR = os.getenv("M5K_MANGA_CONF") or "/var/local/m5manga"
CONF = os.getenv("M5K_MANGA_SERVER") or (CONF_DIR + "/server.json")
TMP = os.getenv("M5K_TMP") or "/tmp/m5manga"
WIDTH = 1264  # ページ画像の幅（Oasis の画面の幅）

_conf = None


class AuthError(OSError):
    pass


def _mkdir(p):
    try:
        os.mkdir(p)
    except OSError:
        pass


def _real(p):
    """/sd/... をシェルに渡せる本当のパスにする（run_app.py の読み替え）。"""
    m = getattr(os, "sd_map", None)
    return m(p) if m else p


def _q(s):
    return "'" + str(_real(s)).replace("'", "'\\''") + "'"


def conf():
    """接続先を読む。無ければ None。"""
    global _conf
    if _conf is None:
        try:
            with open(CONF) as f:
                d = json.load(f)
            d["url"] = d["url"].rstrip("/")
            _conf = d
        except (OSError, ValueError, KeyError):
            return None
    return _conf


def base():
    return conf()["url"]


def host():
    """https://host（URL の / 以下を除いたもの）。フィードの href は /ubooquity/… の形なので、これに付ける。"""
    u = base()
    i = u.find("/", u.find("//") + 2)
    return u if i < 0 else u[:i]


def abs_url(href):
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return host() + href


def _files():
    _mkdir(TMP)
    return TMP + "/curl.conf", TMP + "/cookies.txt"


def _write_curlconf():
    """Basic 認証の user を curl の設定ファイルに書く（コマンド行にパスワードを出さない）。"""
    cf, _ = _files()
    c = conf()
    v = (c.get("user", "") + ":" + c.get("password", "")).replace("\\", "\\\\").replace('"', '\\"')
    with open(cf, "w") as f:
        f.write('user = "%s"\n' % v)
    os.system("chmod 600 " + _q(cf))
    return cf


def curl_args(auth="basic", extra=""):
    """curl の共通の引数（文字列）。auth は "basic" か "cookie"。"""
    cf, jar = _files()
    a = "curl -sS -L --connect-timeout 15 --max-time 120"
    if auth == "basic":
        try:
            os.stat(cf)
        except OSError:
            _write_curlconf()
        a += " -K " + _q(cf)
    else:
        a += " -b %s -c %s" % (_q(jar), _q(jar))
    return a + (" " + extra if extra else "")


_n = 0


def _run(args, url, out, data=None, method=None):
    """curl を 1 回走らせる。(HTTP の番号, content-type) を返す。通信できなければ OSError。"""
    global _n
    _n += 1
    w = "%s/w%d" % (TMP, _n)
    cmd = args
    if method:
        cmd += " -X " + method
    if data is not None:
        cmd += " " + data
    cmd += " -o %s -w '%%{http_code} %%{content_type}' %s > %s" % (_q(out), _q(url), _q(w))
    rc = os.system(cmd)
    try:
        with open(w) as f:
            r = f.read().split(" ", 1)
        os.remove(w)
    except OSError:
        r = ["0", ""]
    code = int(r[0]) if r[0].isdigit() else 0
    if rc != 0 and not code:
        raise OSError(_offline_reason())
    return code, (r[1] if len(r) > 1 else "").strip().lower()


def _offline_reason():
    """通信できなかったわけ。LTE の間は自作アプリから通信しない（run.sh の見張りの curl が断る）ので、それを伝える。"""
    try:
        import netstat

        if netstat.on_lte():
            return netstat.LTE_MESSAGE
    except Exception:  # noqa: BLE001  netstat が無い実行環境（古い版）でも動くように
        pass
    return "サーバにつながりません"


def _read(path, keep=False):
    try:
        size = os.stat(path)[6]
        with open(path, "rb") as f:
            d = f.read(size)  # read() だけだと 256 バイトずつ伸ばすので大きいと遅い
    except OSError:
        d = b""
    if not keep:
        try:
            os.remove(path)
        except OSError:
            pass
    return d


# ---------------------------------------------------------------- ログイン


def _hmac(key, msg):
    if isinstance(key, str):
        key = key.encode()
    if isinstance(msg, str):
        msg = msg.encode()
    if len(key) > 64:
        key = hashlib.sha256(key).digest()
    key = key + b"\x00" * (64 - len(key))
    ik = bytes(b ^ 0x36 for b in key)
    ok = bytes(b ^ 0x5C for b in key)
    inner = hashlib.sha256(ik + msg).digest()
    return _hex(hashlib.sha256(ok + inner).digest())


def _hex(b):
    return "".join("%02x" % x for x in b)


def _attr(html, ident):
    i = html.find('id="%s"' % ident)
    if i < 0:
        return None
    j = html.find('value="', i)
    if j < 0:
        return None
    j += 7
    return html[j : html.find('"', j)]


def login():
    """フォームでログインしてクッキーを取る。失敗したら AuthError。"""
    _, jar = _files()
    try:
        os.remove(jar)
    except OSError:
        pass
    out = TMP + "/login.html"
    _run(curl_args("cookie"), base() + "/", out)
    html = _read(out).decode("utf-8", "ignore")
    salt = _attr(html, "serversalt")
    stime = _attr(html, "servertime")
    if salt is None or stime is None:
        raise AuthError("ログイン画面を読めません")
    c = conf()
    h = _hmac(_hmac(c.get("password", ""), salt), stime)
    body = TMP + "/login.body"
    with open(body, "w") as f:
        f.write("login=%s&servertime=%s&hash=%s" % (_urlenc(c.get("user", "")), stime, h))
    _run(curl_args("cookie"), base() + "/", out, data="--data-binary @" + _q(body))
    _read(body)
    html = _read(out).decode("utf-8", "ignore")
    if "loginform" in html:
        raise AuthError("ログインできません（ユーザー名かパスワード）")


def _urlenc(s):
    out = []
    for b in s.encode():
        c = chr(b)
        if c.isalpha() and b < 128 or c.isdigit() or c in "-_.~":
            out.append(c)
        else:
            out.append("%%%02X" % b)
    return "".join(out)


_logged_in = False


def _ensure_login():
    global _logged_in
    if not _logged_in:
        login()
        _logged_in = True


def _cookie_call(url, out, data=None, method=None, ok=None):
    """クッキーで呼ぶ。ログインが切れていたら（401 や、画像の代わりの PNG・HTML）ログインし直して 1 度だけやり直す。"""
    global _logged_in
    for attempt in (0, 1):
        _ensure_login()
        code, ct = _run(curl_args("cookie"), url, out, data=data, method=method)
        if ok is None or ok(code, ct):
            return code, ct
        _logged_in = False
        if attempt:
            raise AuthError("サーバに入れません（%d %s）" % (code, ct))
    return code, ct


# ---------------------------------------------------------------- 一覧（OPDS）


def get_text(href):
    """OPDS のフィードなど（Basic 認証）を文字で返す。"""
    _mkdir(TMP)
    out = TMP + "/feed.xml"
    code, _ = _run(curl_args("basic"), abs_url(href), out)
    data = _read(out)
    if code == 401:
        raise AuthError("ユーザー名かパスワードが違います")
    if code != 200:
        raise OSError("サーバの返事が %d です" % code)
    return data.decode("utf-8", "ignore")


def get_text_bg(href, out):
    """get_text の裏版（すぐ戻る）。終わると out + ".st" に HTTP の番号が書かれ、本文は out にある。"""
    _mkdir(TMP)
    for x in (out, out + ".st"):
        try:
            os.remove(x)
        except OSError:
            pass
    st = _q(out + ".st")
    os.system("(c=$(%s -o %s -w '%%{http_code}' %s 2>/dev/null); echo \"${c:-0}\" > %s.t; mv %s.t %s) >/dev/null 2>&1 &" % (
        curl_args("basic"), _q(out), _q(abs_url(href)), st, st, st))


def poll_text_bg(out):
    """get_text_bg の結果。まだなら None、取れたら本文、だめなら False。"""
    try:
        with open(out + ".st") as f:
            code = f.read().strip()
    except OSError:
        return None
    if code != "200":
        return False
    try:
        return _read(out).decode("utf-8", "ignore")
    except OSError:
        return False


def get_file(href, path):
    """表紙など（Basic 認証）をファイルに落とす。できたら True。"""
    tmp = path + ".tmp"
    code, ct = _run(curl_args("basic"), abs_url(href), tmp)
    if code == 200 and ct.startswith("image/"):
        os.rename(tmp, path)
        return True
    _read(tmp)
    return False


_job = 0


def get_files_bg(pairs):
    """表紙など（Basic 認証）を裏で 1 つずつ順に落とす（すぐ戻る）。pairs は [(href, path), …]。
    1 つ落ちるごとに path ができる。だめだったものは path + ".err" ができる。"""
    global _job
    if not pairs:
        return
    _job += 1
    script = "%s/files%d.sh" % (TMP, _job)
    args = curl_args("basic")
    lines = ["#!/bin/sh"]
    for href, path in pairs:
        d = path[: path.rfind("/")]
        t, ct = _q(path + ".tmp"), _q(path + ".ct")
        lines.append("[ -f %s ] || { mkdir -p %s; %s -o %s -w '%%{content_type}' %s > %s 2>/dev/null; case \"$(cat %s 2>/dev/null)\" in image/*) mv %s %s;; *) rm -f %s; echo x > %s;; esac; rm -f %s; }" % (
            _q(path), _q(d), args, t, _q(abs_url(href)), ct, ct, t, _q(path), t, _q(path + ".err"), ct))
    lines.append("rm -f %s" % _q(script))
    with open(script, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.system("sh %s >/dev/null 2>&1 &" % _q(script))


# ---------------------------------------------------------------- ページ


def page_url(book, n, width=WIDTH):
    return "%s/pagereader/%s?page=%d&width=%d" % (base(), book, n, width)


def _is_jpeg(code, ct):
    return code == 200 and ct.startswith("image/jpeg")


def fetch_page(book, n, path, width=WIDTH):
    """ページ画像を落とす（終わるまで待つ）。"""
    tmp = path + ".tmp"
    try:
        _cookie_call(page_url(book, n, width), tmp, ok=_is_jpeg)
    except OSError:
        _read(tmp)
        raise
    os.rename(tmp, path)


def fetch_page_bg(book, n, path, width=WIDTH):
    """ページ画像を裏で落とす（すぐ戻る）。できたら path、失敗したら path + ".err" ができる。"""
    _ensure_login()
    tmp = path + ".tmp"
    ct = path + ".ct"
    try:
        os.remove(path + ".err")
    except OSError:
        pass
    sh = "(%s -o %s -w '%%{content_type}' %s > %s 2>/dev/null; case \"$(cat %s 2>/dev/null)\" in image/jpeg*) mv %s %s;; *) rm -f %s; echo x > %s;; esac; rm -f %s) >/dev/null 2>&1 &" % (
        curl_args("cookie"), _q(tmp), _q(page_url(book, n, width)), _q(ct), _q(ct), _q(tmp), _q(path), _q(tmp), _q(path + ".err"), _q(ct))
    os.system(sh)


def fetch_pages_bg(book, jobs, wfile):
    """いくつものページを裏で 1 本の curl で順に落とす（接続を使い回すので、1 枚ずつより速い）。
    jobs は [(ページ, 幅, 一時ファイル), …]。1 枚終わるごとに wfile に「HTTP の番号 content-type」が 1 行増え、
    全部終わると「end」の行が付く。一時ファイルの名前を変えるのは呼んだ側。"""
    _ensure_login()
    try:
        os.remove(wfile)
    except OSError:
        pass
    outs = " ".join("-o %s %s" % (_q(t), _q(page_url(book, n, w))) for n, w, t in jobs)
    # -w を %{stderr} に出す（標準出力だとバッファされて、全部終わるまで書かれない。標準エラーはすぐ書かれる）。
    # curl のエラーの行（curl: (28) …）も混ざるので、読む側は数字 3 桁で始まる行だけを見る
    sh = "(%s -w '%%{stderr}%%{http_code} %%{content_type}\\n' %s 2> %s; echo end >> %s) >/dev/null 2>&1 &" % (
        curl_args("cookie"), outs, _q(wfile), _q(wfile))
    os.system(sh)


def relogin():
    """裏の取得がログイン切れで失敗したときに呼ぶ。"""
    global _logged_in
    _logged_in = False
    _ensure_login()


# ---------------------------------------------------------------- しおり
# GET: 未読なら 204。読みかけならページ（0 始まり）、読了なら -1。返事の形は数字だけか、{"mark": …} の JSON
# PUT: 本文にページ（0 始まり）。-1 で読了。DELETE で未読に戻す（Ubooquity の scripts/tools.js と同じ）

UNREAD = None
FINISHED = -1


def _bm_url(book):
    return "%s/user-api/bookmark?docId=%s" % (base(), book)


def _bm_ok(code, ct):
    return code in (200, 201, 204)


def parse_mark(body):
    """しおりの返事から、ページ（0 始まり）・FINISHED・UNREAD を取り出す。"""
    s = body.strip()
    if not s:
        return UNREAD
    if s.startswith("{"):
        try:
            d = json.loads(s)
        except ValueError:
            return UNREAD
        st = str(d.get("status") or d.get("readingStatus") or "").upper()
        if st == "FINISHED":
            return FINISHED
        if st == "UNREAD":
            return UNREAD
        m = d.get("mark", d.get("page"))
        if m is None:
            return UNREAD
        s = str(m)
    try:
        v = int(float(s.strip('"')))
    except ValueError:
        return UNREAD
    return FINISHED if v < 0 else v


def get_mark(book):
    out = TMP + "/bm.txt"
    code, _ = _cookie_call(_bm_url(book), out, ok=_bm_ok)
    body = _read(out).decode("utf-8", "ignore")
    if code == 204:
        return UNREAD
    return parse_mark(body)


def put_mark(book, mark):
    """mark: ページ（0 始まり）、FINISHED、UNREAD（DELETE）。"""
    out = TMP + "/bmput.txt"
    if mark is UNREAD:
        _cookie_call(_bm_url(book), out, method="DELETE", ok=_bm_ok)
    else:
        body = TMP + "/bm.body"
        with open(body, "w") as f:
            f.write(str(mark))
        _cookie_call(_bm_url(book), out, data="-H 'Content-Type: text/plain' --data-binary @" + _q(body), method="PUT", ok=_bm_ok)
        _read(body)
    _read(out)


def put_mark_bg(book, mark, done):
    """しおりを裏で送る。終わったら done に HTTP の番号が書かれる。"""
    _ensure_login()
    body = done + ".body"
    with open(body, "w") as f:
        f.write(str(mark))
    sh = "(%s -X PUT -H 'Content-Type: text/plain' --data-binary @%s -o /dev/null -w '%%{http_code}' %s > %s.tmp 2>/dev/null; mv %s.tmp %s; rm -f %s) >/dev/null 2>&1 &" % (
        curl_args("cookie"), _q(body), _q(_bm_url(book)), _q(done), _q(done), _q(done), _q(body))
    os.system(sh)


def get_marks_bg(books, out_dir):
    """いくつもの巻のしおりを裏で順に取る。out_dir/<id> に「HTTP の番号 本文」、終わったら out_dir/.done。"""
    _ensure_login()
    _mkdir(out_dir)
    try:
        os.remove(out_dir + "/.done")
    except OSError:
        pass
    lines = ["#!/bin/sh"]
    for b in books:
        f = "%s/%s" % (out_dir, b)
        lines.append("%s -o %s.b -w '%%{http_code} ' %s > %s.t 2>/dev/null; cat %s.b >> %s.t 2>/dev/null; rm -f %s.b; mv %s.t %s" % (
            curl_args("cookie"), _q(f), _q(_bm_url(b)), _q(f), _q(f), _q(f), _q(f), _q(f), _q(f)))
    lines.append("touch %s" % _q(out_dir + "/.done"))
    script = out_dir + "/.run.sh"
    with open(script, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.system("sh %s >/dev/null 2>&1 &" % _q(script))
