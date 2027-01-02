# 手書きノート（Kindle。Kindle Scribe のペンで書く。ペンの無い Kindle では指で書く）
#
#   ┌───────────────────────────────────────┐
#   │[終了][◀] 3 / 12 [▶][細][消][戻す][≡]  │ ← 上の帯（指でもペンでも押せる）
#   ├───────────────────────────────────────┤
#   │                                       │
#   │  （罫線・方眼・点・無地の紙に、ペンで書く） │ ← ペン先で書く。筆圧で太さが変わる
#   │                                       │    ペンのお尻（消しゴム）かサイドボタンを押しながらで、触れた線を消す
#   │                                       │    ペンがあるときは、紙の上の指（手のひら）は無視する
#   └───────────────────────────────────────┘
#
# - [細] は線の太さ（細 → 中 → 太）。[消] はペン先を消しゴムにする（もう一度押すと戻る）。[戻す] は書いた・消したを 1 つ戻す
# - [▶] で最後のページから進むと、新しいページを足す（いまのページが白紙なら足さない）
# - [紙↑] で紙を画面の半分だけ上へずらす（もう一度で戻る。指で紙を上・下へ大きくなぞってもよい）。下の方の行も、
#   手を画面に置いたまま書ける。ずらしても、線の座標は変わらない（Sheet）
# - [≡] のメニュー: 文書を選ぶ、紙の種類、ページを消す、ペンの向き合わせ、PC で見るには
# - 文書は /sd/notes/ の下のフォルダ（ふつうのノートは /sd/notes/note）。ページは <文書>/NNN.ink（線の点の並び）に、
#   書くたびに足していく。ページを離れるとき・終わるときに <文書>/NNN.jpg（画像）も書くので、ファイルサーバーアプリで
#   PC から見られる。同じときに <文書>/NNN.svg（1 ページ = 1 枚の SVG。inksvg.py）も書き、これを PC とやりとりする正本にする
#   （PC との同期は inkstore.py）。SVG の方が新しければ、文書を開くときに読み込んで .ink を作り直す
# - 部品（チェックを入れると時刻が入る、残りの数を出す、など）: PC のブラウザ版で置き、指で触ると動く（parts.py）。
#   部品のあるページは、部品を触ることと、手書き欄（ink:id="area" の四角の中）に書くことだけができる（Note.form）
# - 画像・PDF への書き込み: <文書>/NNN.bg.jpg があるページは、それを紙の代わりに下に敷く（紙の書き込める所に、縦横比を
#   保って収め、真ん中に置く）。速い書き換え（A2）で書けるよう、敷いた画像は白黒の点（ディザ）にして出す。
#   PC からは、受け取り箱の送信ページで「手書きノートで書き込む」にして送るか（<取り込み先>/inknote/<文書>.inkdoc が届き、
#   起動したときに /sd/notes/<文書>/ へ展開する。web/inkpages.js）か、PC のブラウザ版（ink-web）で作る
# - PC の切り抜き: PC で画面の一部をクリップボードにコピーすると、ここに開ける。書いて［コピー］を押すと、PC のクリップボードに
#   戻る（pcclip.py。≡ の「PC とつなぐ」で一度つないだ PC と。この文書だけは同期しない）
# - ペンの座標と画面の向きは機種で違うので、初めてペンで使うときに「向き合わせ」で 2 か所を触ってもらい、
#   /sd/config/inknote.json に残す
#
# 線は画面の細かさのまま（論理座標に縮めずに）_lcd.ink でスプライトに描き、白と黒だけなので A2（速い書き換え）で出す。
import binascii
import json
import os
import time
from array import array

import M5
import _lcd
import inkstore
import kindle
import bands
import inksvg
import pcclip
import pclink
import parts
import blockrun
from pensync import PenSync

BLACK = 0x000000
WHITE = 0xFFFFFF
NOTES = "/sd/notes"
DEFAULT_DOC = "note"
HOME = 3, 2  # 文書の一覧の列と行
NEW_DOC = "/new"  # 文書の一覧の「＋ 新しいノート」
TEMPLATES = (("日記", "diary"),)  # 新しい文書のひな形（templates/<名前>.svg）。並びの鍵は "/<名前>"
INBOX_CONF = "/sd/config/inbox.json"
CONF = "/sd/config/inknote.json"
# クリップボード（アプリを閉じても残る。付箋ボードなど、ほかのアプリとも共有する）。形式は .ink と同じ
# （"INK1"、int16 のスプライトの幅・高さ、線の並び）。inkclip.json に {"src": 切り取った・写したページ, "n": 線の数}
CLIP = "/sd/config/inkclip.ink"
CLIP_META = "/sd/config/inkclip.json"
STYLES = "/sd/config/inkstyles.json"  # 線の色・塗り、PC で入れた文字・画像の表（inksvg.STYLES）
CLIP_IMG = "/sd/config/inkclip-img"  # クリップボードの画像の中身
INFO = "pages.json"  # 文書のフォルダに置く、ページの SVG を最後に読み書きしたときの様子
INK2 = hasattr(_lcd, "ink2")  # 色を濃さで見せ、文字と画像を出せる（古い実行ファイルには無い）
# ペンの色。名前と値はブラウザ版（haoling/ink-web の web/app.js の COLORS）と同じ
COLORS = (("黒", "#000000"), ("赤", "#e5243f"), ("橙", "#ff8a00"), ("黄", "#ffd400"), ("緑", "#1fa84a"), ("青", "#1b74e4"),
          ("桃", "#ff3e8a"), ("白", "#ffffff"))
SIM = os.getenv("M5K_SIM") == "1"
BG_KEY = 77  # 敷く画像を展開しておく番号（_lcd.jpg_load の key）

EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
ABS_X, ABS_Y, ABS_PRESSURE = 0, 1, 24
BTN_TOOL_PEN, BTN_TOOL_RUBBER, BTN_TOUCH, BTN_STYLUS, BTN_STYLUS2 = 320, 321, 330, 331, 332

WIDTHS = (("細", 1.2), ("中", 2.2), ("太", 4.0))  # 線の太さの名前と、半径（mm の 1/10 くらい。300dpi で 1 = 約 3 ドット）
ERASER_R = 12.0  # 消しゴムの半径（同じ単位）
PAPERS = (("lines", "罫線"), ("grid", "方眼"), ("dots", "点"), ("plain", "無地"))
# 道具（上の帯の「道具」ボタンで選ぶ）。帯に出す短い名前と、パレットの名前
TOOLS = [t for t in (("select", "選択", "選択"), ("pen", "ペン", "ペン"), ("marker", "蛍光", "蛍光ペン"), ("edge", "縁取", "縁取り"), ("arrow", "矢印", "矢印"),
                     ("line", "直線", "直線"), ("rect", "四角", "四角"), ("circle", "円", "円"), ("ellipse", "楕円", "楕円"),
                     ("poly", "多角", "多角形"), ("stamp", "印", "スタンプ")) if INK2 or t[0] not in ("marker", "edge", "arrow")]
LINES = ("pen", "marker", "edge")  # なぞった通りの線を書く道具
MARKER_K = 8  # 蛍光ペンの太さ（同じ太さのペンの何倍か）
EDGE_K = 3  # 縁取りの中の太さ（同じ太さのペンの何倍か）
EDGE_MM = 0.35  # 縁取りのふちの幅
EDGE_JOIN = 5000  # 続けて書いた縁取りを 1 つながりとみなす間（ミリ秒）
ZOOM = "/sd/config/inkzoom.ink"  # 画像を全画面で出している間の、書き込みの置き場
HOLD = 600  # 縮めた帯を、指の長押しで開く時間（ミリ秒）
STAMP_MM = 7.0  # スタンプの大きさ（半分の幅、mm）


def _circle_pts(cx, cy, rx, ry, n):
    import math

    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def _stamps():
    """スタンプの形。1 つのスタンプは折れ線の並びで、座標は -1〜1（y は下向き）。"""
    import math

    star = []
    for i in range(11):
        a = -math.pi / 2 + i * math.pi / 5
        r = 1.0 if i % 2 == 0 else 0.42
        star.append((r * math.cos(a), r * math.sin(a)))
    heart = []
    for i in range(41):
        t = 2 * math.pi * i / 40
        heart.append((16 * math.sin(t) ** 3 / 17,
                      -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 17 - 0.1))
    return (("star", [star]),
            ("check", [[(-0.85, 0.0), (-0.3, 0.6), (0.85, -0.75)]]),
            ("heart", [heart]),
            ("circle", [_circle_pts(0, 0, 0.9, 0.9, 40)]),
            ("cross", [[(-0.75, -0.75), (0.75, 0.75)], [(0.75, -0.75), (-0.75, 0.75)]]),
            ("arrow", [[(-0.9, 0.0), (0.9, 0.0)], [(0.35, -0.5), (0.9, 0.0), (0.35, 0.5)]]),
            ("tri", [[(0.0, -0.9), (0.85, 0.65), (-0.85, 0.65), (0.0, -0.9)]]),
            ("excl", [[(0.0, -0.95), (0.0, 0.4)], [(0.0, 0.82)]]))


STAMPS = _stamps()


# ---------------------------------------------------------------- 設定


def load_conf():
    try:
        return inksvg.read_json(CONF)
    except (OSError, ValueError):
        return {}


def save_conf(c):
    try:
        inksvg.write_json(CONF + ".new", c)
        os.rename(os.sd_map(CONF + ".new"), os.sd_map(CONF))
    except (OSError, AttributeError):
        inksvg.write_json(CONF, c)


def load_styles():
    """inksvg.STYLES を読む（番号は .ink に残っているので、順番を変えない）。1 行に 1 つの JSON の文字列。足すときは後ろに書くだけ"""
    try:
        with open(STYLES, "rb") as f:
            data = inksvg.read_all(f)
        old = data[:1] == b"["  # 前の版は、全体が 1 つの並び
        lines = data.split(b"\n")
        inksvg.STYLES[:] = json.loads(data) if old else [json.loads(x) for x in lines[:-1]]
        _kept[0] = -1 if old or lines[-1] else len(inksvg.STYLES)  # 書きかけで止まった行があれば、次に全部書き直す
        return True
    except (OSError, ValueError):
        return False


_kept = [0]


def keep_styles():
    """見た目の表が増えていたら残す（.ink より先に呼ぶ）"""
    n = _kept[0]
    if len(inksvg.STYLES) == n:
        return
    p = STYLES if n > 0 else STYLES + ".new"
    with open(p, "ab" if n > 0 else "wb") as f:
        for s in inksvg.STYLES[max(0, n):]:
            f.write(json.dumps(s).encode() + b"\n")
    if n <= 0:
        os.rename(sd_path(p), sd_path(STYLES))
    _kept[0] = len(inksvg.STYLES)


# 画像の中身は、文書のフォルダの img-<番号>（番号は、中身のハッシュ.拡張子）に残す。ほかの文書から貼るときは CLIP_IMG から写す
_blob_dir = [None]


def blob_path(name):
    for d in (_blob_dir[0], CLIP_IMG):
        p = "%s/img-%s" % (d, name)
        if d and exists(p):
            return p
    return None


def put_blob(name, chunks):
    p = "%s/img-%s" % (_blob_dir[0], name)
    if exists(p):
        return
    try:
        with open(p + ".new", "wb") as f:
            for c in chunks:
                f.write(binascii.a2b_base64(c))
        os.rename(sd_path(p + ".new"), sd_path(p))
    except (OSError, ValueError) as e:
        print("inknote: image", name, repr(e))


def get_blob(name):
    p = blob_path(name)
    if not p:
        return None
    with open(p, "rb") as f:
        return inksvg.read_all(f)


inksvg.put_blob, inksvg.get_blob = put_blob, get_blob
if INK2:
    inksvg.measure = _lcd.text_size


def sd_path(p):
    return os.sd_map(p) if hasattr(os, "sd_map") else p


def exists(p):
    try:
        os.stat(sd_path(p))
        return True
    except OSError:
        return False


def remove(p):
    try:
        os.remove(sd_path(p))
    except OSError:
        pass


def copy_file(src, dst):
    with open(src, "rb") as f:
        data = inksvg.read_all(f)
    with open(dst, "wb") as f:
        f.write(data)


def list_docs():
    """文書（/sd/notes の下のフォルダ）の名前。ふつうのノートを先に、あとは名前の順"""
    out = []
    try:
        for n in os.listdir(sd_path(NOTES)):
            if not n.startswith(".") and os.stat(sd_path(NOTES + "/" + n))[0] & 0x4000:
                out.append(n)
    except OSError:
        pass
    out.sort()
    if DEFAULT_DOC in out:
        out.remove(DEFAULT_DOC)
    return [DEFAULT_DOC] + out


def synced_docs():
    """同期する文書。PC の切り抜き（pcclip.py）は、どこへも送らない"""
    return [d for d in list_docs() if not exists("%s/%s/%s" % (NOTES, d, pcclip.LOCAL))]


def page_key(name):
    """ページの名前（001、002-1、002-0-1）を並べるための数の並び。ページの名前でなければ None"""
    k = name.split("-")
    return tuple([int(v) for v in k]) if all(v.isdigit() for v in k) else None


def after(name, names):
    """name のすぐ後ろに足すページの名前"""
    a = page_key(name)
    later = sorted([page_key(n) for n in names if page_key(n) > a])
    for z in range(9):
        new = name + "-0" * z + "-1"
        if not later or page_key(new) < later[0]:
            return new
    return "%s-%d" % (name, 1 + max([page_key(n)[len(a)] for n in names if page_key(n)[:len(a)] == a and len(page_key(n)) > len(a)]))


def stamp_of(p):
    """[大きさ, 更新時刻]。無ければ None"""
    try:
        st = os.stat(sd_path(p))
        return [st[6], st[8]]
    except OSError:
        return None


def same_stamp(a, b):
    """FAT は時刻が 2 秒刻みなので、そのずれは同じとみなす"""
    return bool(a and b) and a[0] == b[0] and abs(a[1] - b[1]) <= 2


def same_strokes(a, b, mask):
    """線の並びが同じか。SVG に書いて読み直すと変わる分（1 ドットの丸め、最後の点の太さ、点 1 つは 2 つになる）は同じとみなす"""
    if len(a) != len(b):
        return False
    for (c, p), (d, q) in zip(a, b):
        p = p + p if len(p) == 3 else p
        if c & mask != d & mask or len(p) != len(q) or any(abs(p[k] - q[k]) > 1 for k in range(len(p)) if k % 3 < 2):
            return False
    return True


def png_size(data):
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


class Files:
    """inkstore.py に渡す、ファイルの小物"""


def inbox_dir():
    """受け取り箱の取り込み先"""
    try:
        with open(INBOX_CONF) as f:
            dest = json.load(f).get("dest") or "/books"
    except (OSError, ValueError):
        dest = "/books"
    return "/sd/" + dest.strip("/")


def import_inkdocs():
    """受け取り箱で届いた <取り込み先>/inknote/*.inkdoc（tar）を /sd/notes/<文書>/ へ展開する。展開した文書の名前の並び"""
    src = inbox_dir() + "/inknote"
    try:
        names = [n for n in os.listdir(sd_path(src)) if n.endswith(".inkdoc")]
    except OSError:
        return []
    done = []
    for n in sorted(names):
        path = src + "/" + n
        title = n[:-7].replace("/", "_").strip() or "文書"
        doc, k = title, 2
        while exists(NOTES + "/" + doc):
            doc = "%s (%d)" % (title, k)
            k += 1
        tmp = NOTES + "/.import"
        try:
            untar(path, tmp)
            os.rename(sd_path(tmp), sd_path(NOTES + "/" + doc))
            os.remove(sd_path(path))
            done.append(doc)
        except (OSError, ValueError) as e:
            print("inknote: import", n, e)
    return done


def untar(path, dst):
    """tar（ustar）の中のふつうのファイルを dst/ に書く。名前はフォルダを外した最後の部分だけ使う"""
    mkdirs(dst)
    for n in os.listdir(sd_path(dst)):
        os.remove(sd_path(dst + "/" + n))
    buf = bytearray(16384)
    with open(path, "rb") as f:
        while True:
            h = f.read(512)
            if len(h) < 512 or h[0] == 0:
                break
            name = h[0:100].split(b"\0")[0].decode().split("/")[-1]
            size = int(h[124:136].split(b"\0")[0].strip() or b"0", 8)
            kind = h[156:157]
            left = size
            out = None
            if kind in (b"0", b"\0") and name and not name.startswith("."):
                out = open(dst + "/" + name, "wb")
            try:
                while left > 0:
                    m = f.readinto(memoryview(buf)[:min(left, len(buf))])
                    if not m:
                        raise ValueError("tar が途中で切れています")
                    if out:
                        out.write(memoryview(buf)[:m])
                    left -= m
            finally:
                if out:
                    out.close()
            pad = (512 - size % 512) % 512
            if pad:
                f.read(pad)


def mkdirs(p):
    cur = ""
    for part in p.strip("/").split("/"):
        cur += "/" + part
        try:
            os.mkdir(sd_path(cur))
        except OSError:
            pass


# ---------------------------------------------------------------- ペン


def _bits_has(words, bit):
    try:
        vals = [int(w, 16) for w in words.split()]
    except ValueError:
        return False
    vals.reverse()
    width = 64 if any(len(w) > 8 for w in words.split()) else 32
    i = bit // width
    return i < len(vals) and (vals[i] >> (bit % width)) & 1 == 1


def find_pen():
    """ペン（Wacom）の /dev/input/eventN。無ければ None。仮想の写し（Scribe の stylus-custom）は取らない。"""
    if os.getenv("INKNOTE_PEN"):
        return os.getenv("INKNOTE_PEN")
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return None
    for b in blocks:
        info = {}
        for line in b.split("\n"):
            if len(line) > 3 and line[1] == ":":
                k, _, v = line[3:].partition("=")
                info[line[0] + k] = v.strip().strip('"')
        ev = [h for h in info.get("HHandlers", "").split() if h.startswith("event")]
        if ev and "virtual" not in info.get("SSysfs", "") and _bits_has(info.get("BKEY", ""), BTN_TOOL_PEN) \
                and _bits_has(info.get("BABS", ""), ABS_X):
            return "/dev/input/" + ev[0]
    return None


def solve3(m, v):
    """3 元の連立 1 次方程式 m x = v（ガウスの消去法）。"""
    m = [list(m[i]) + [v[i]] for i in range(3)]
    for c in range(3):
        piv = max(range(c, 3), key=lambda r: abs(m[r][c]))
        m[c], m[piv] = m[piv], m[c]
        if abs(m[c][c]) < 1e-12:
            raise ValueError("singular")
        for r in range(3):
            if r != c:
                k = m[r][c] / m[c][c]
                for j in range(c, 4):
                    m[r][j] -= k * m[c][j]
    return [m[i][3] / m[i][i] for i in range(3)]


def fit_affine(src, dst):
    """src の (nx, ny) を dst の (fx, fy) に移す 1 次変換を、最小二乗で決める。[a, b, c, d, e, f]。"""
    sxx = sxy = syy = sx = sy = 0.0
    for nx, ny in src:
        sxx += nx * nx
        sxy += nx * ny
        syy += ny * ny
        sx += nx
        sy += ny
    n = len(src)
    m = ((sxx, sxy, sx), (sxy, syy, sy), (sx, sy, n))
    out = []
    for k in range(2):
        v = [0.0, 0.0, 0.0]
        for (nx, ny), d in zip(src, dst):
            v[0] += nx * d[k]
            v[1] += ny * d[k]
            v[2] += d[k]
        out += solve3(m, v)
    return out


class Pen(PenSync):
    """ペンの入力を読み、画面（fb）のドットにする。"""

    def __init__(self, path, conf):
        self.fd = kindle.ev_open(path, True)  # 専有する（Kindle 本体に渡さない）
        self.xr = kindle.ev_absinfo(self.fd, ABS_X)
        self.yr = kindle.ev_absinfo(self.fd, ABS_Y)
        try:
            self.pr = kindle.ev_absinfo(self.fd, ABS_PRESSURE)
        except OSError:
            self.pr = (0, 0)
        kindle.fb_open()
        self.fbw, self.fbh = kindle.fb_native()
        p = conf.get("pen") or {}
        # aff: ペンの座標（0〜1 にならしたもの）から fb のドットへの 1 次変換 [a, b, c, d, e, f]
        # （fx = a*nx + b*ny + c、fy = d*nx + e*ny + f）。5 点の向き合わせで決める。入れ替え・反転・ずれ・傾きもこれ 1 つで直る
        self.aff = p.get("aff")
        self.calibrated = self.aff is not None and len(self.aff) == 6
        self.rx = self.ry = self.p = 0
        self.touch = False
        self.rubber = False
        self.side = False
        self.near = False
        self.near_tip = self.near_rubber = False
        self.last = 0
        print("inknote: pen %s x%r y%r p%r aff=%r" % (path, self.xr, self.yr, self.pr, self.aff))

    def close(self):
        kindle.ev_close(self.fd)

    def norm(self):
        nx = (self.rx - self.xr[0]) / max(1, self.xr[1] - self.xr[0])
        ny = (self.ry - self.yr[0]) / max(1, self.yr[1] - self.yr[0])
        return nx, ny

    def fb(self):
        nx, ny = self.norm()
        a = self.aff or (self.fbw, 0, 0, 0, self.fbh, 0)
        return int(a[0] * nx + a[1] * ny + a[2]), int(a[3] * nx + a[4] * ny + a[5])

    def pressure(self):
        lo, hi = self.pr
        if hi <= lo:
            return 1.0
        return min(1.0, max(0.0, (self.p - lo) / (hi - lo)))

    def keys(self, touch, rubber, tip, side):
        PenSync.keys(self, touch, rubber, tip, side)
        self.near_tip, self.near_rubber = tip, rubber

    def read(self, timeout):
        """入力を 1 件読み、EV_SYN（1 回分そろった）なら True。無ければ None。"""
        ev = self.ev(timeout)
        if ev is None:
            # 離れた知らせを取りこぼしても、2 秒何も来なければ離れたことにする（近いままだと指が効かない）
            if self.near and time.ticks_diff(time.ticks_ms(), self.last) > 2000:
                self.near = self.near_tip = self.near_rubber = False
            return None
        self.last = time.ticks_ms()
        if ev is True:  # 取りこぼしを直した
            return True
        t, c, v = ev
        if t == EV_ABS:
            if c == ABS_X:
                self.rx = v
            elif c == ABS_Y:
                self.ry = v
            elif c == ABS_PRESSURE:
                self.p = v
        elif t == EV_KEY:
            if c == BTN_TOUCH:
                self.touch = v != 0
            elif c == BTN_TOOL_RUBBER:
                # ペンのお尻を近づけた・離した。ペン先とお尻の「近い」は別々に持つ（お尻を離したのに近いままだと、指が効かなくなった）
                self.rubber = v != 0
                self.near_rubber = v != 0
                self.near = self.near_tip or self.near_rubber
            elif c == BTN_TOOL_PEN:
                self.near_tip = v != 0
                self.near = self.near_tip or self.near_rubber
            elif c in (BTN_STYLUS, BTN_STYLUS2):
                self.side = v != 0
        return t == EV_SYN


# ---------------------------------------------------------------- ページ


class Page:
    """1 ページの線。線は (色, array('h') の x, y, r4 の並び)。座標はスプライトのドット（geom の SW, SH）。

    色の 16 ビットより上は、PC で付けた見た目の番号（inksvg.STYLES）。ファイルでは、線の前に点の数が 0 の記録（番号, 0）を置く。"""

    def __init__(self, path, sw, sh):
        self.path = path
        self.sw, self.sh = sw, sh
        self.strokes = []
        self.dirty_jpg = False
        self.dirty_x = False  # SVG を書き出し直す
        self.load()

    def load(self):
        try:
            with open(self.path, "rb") as f:
                data = inksvg.read_all(f)
        except OSError:
            return
        if data[:4] != b"INK1" or len(data) < 8:
            return
        head = array("h", data[4:8])
        fw, fh = head[0], head[1]
        a = array("h", data[8:])
        i = look = 0
        sx = self.sw / fw if fw else 1.0
        sy = self.sh / fh if fh else 1.0
        while i + 2 <= len(a):
            col, n = a[i], a[i + 1]
            pts = a[i + 2:i + 2 + n * 3]
            i += 2 + n * 3
            if len(pts) != n * 3:
                break
            if n == 0:
                look = max(0, col)
                continue
            if fw != self.sw or fh != self.sh:
                pts = array("h", [int(pts[k] * (sx if k % 3 == 0 else sy)) for k in range(len(pts))])
            self.strokes.append(((col & 0x7FFF) | (look << 16), pts))
            look = 0
        self.strokes = inksvg.drop_orphans(self.strokes)

    def _header(self):
        return b"INK1" + bytes(array("h", [self.sw, self.sh]))

    @staticmethod
    def _rec(st):
        col, pts = st
        rec = bytes(array("h", [col & 0x7FFF, len(pts) // 3])) + bytes(pts)
        return bytes(array("h", [col >> 16, 0])) + rec if col >> 16 else rec

    def append(self, st):
        keep_styles()
        self.strokes.append(st)
        new = True
        try:
            os.stat(sd_path(self.path))
            new = False
        except OSError:
            pass
        with open(self.path, "ab") as f:
            if new:
                f.write(self._header())
            f.write(self._rec(st))
        self.dirty_jpg = True
        self.dirty_x = True

    def rewrite(self):
        keep_styles()
        if not self.strokes:
            for p in (self.path, self.jpg()):
                try:
                    os.remove(sd_path(p))
                except OSError:
                    pass
            self.dirty_jpg = False
            self.dirty_x = True
            return
        with open(self.path + ".new", "wb") as f:
            f.write(b"".join([self._header()] + [self._rec(st) for st in self.strokes]))  # まとめて 1 回で（inksvg.read_json と同じわけ）
        os.rename(sd_path(self.path + ".new"), sd_path(self.path))
        self.dirty_jpg = True
        self.dirty_x = True

    def jpg(self):
        return self.path[:-4] + ".jpg"

    def bg(self):
        """下に敷く画像（NNN.bg.jpg）。無ければ None"""
        p = self.path[:-4] + ".bg.jpg"
        return p if exists(p) else None


_bb = {}

# 線の「色」の欄（int16）: 下の 1 ビットが色（0 黒・1 白）、2 がロック、16 から上がグループの番号（0 = グループ無し）。
# 読み込んだあとは、その上（C_LOOK）に PC で付けた見た目の番号も持つ
C_WHITE, C_LOCK, C_GROUP, C_LOOK = 1, 2, 0x7FF0, ~0xFFFF


def ink_color(col):
    return WHITE if col & C_WHITE else BLACK


def grp(col):
    return (col & C_GROUP) >> 4


def is_locked(col):
    return bool(col & C_LOCK)


def point_in_poly(x, y, poly):
    """(x, y) が折れ線 poly（閉じているとみなす）の中か（偶奇の規則）。"""
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def scale_shade(lum, marker=False):
    """色の濃さを、白い紙の上で見える範囲におさめる（黄色などが消えないように）"""
    return min(200, max(130, lum)) if marker else 0 if lum < 40 else min(175, lum)


def stroke_hit(pts, x, y, rr):
    """(x, y) から半径 rr の丸が、線（折れ線。点と点の間の線分も）に触れるか。直線・図形は点が少ないので、点だけでなく線分で見る。"""
    n = len(pts) // 3
    if n == 1:
        d = rr + pts[2] // 4
        return (pts[0] - x) ** 2 + (pts[1] - y) ** 2 <= d * d
    for k in range(n - 1):
        ax, ay, ar = pts[k * 3], pts[k * 3 + 1], pts[k * 3 + 2]
        bx, by = pts[k * 3 + 3], pts[k * 3 + 4]
        d = rr + ar // 4
        if x < min(ax, bx) - d or x > max(ax, bx) + d or y < min(ay, by) - d or y > max(ay, by) + d:
            continue
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = ((x - ax) * dx + (y - ay) * dy) / l2 if l2 else 0
        t = 0 if t < 0 else 1 if t > 1 else t
        ex, ey = ax + t * dx - x, ay + t * dy - y
        if ex * ex + ey * ey <= d * d:
            return True
    return False


def extent(pts):
    """線の点の囲み (x0, y0, x1, y1)。太さは含めない"""
    xs, ys = [[pts[i] for i in range(k, len(pts), 3)] for k in (0, 1)]
    return min(xs), min(ys), max(xs), max(ys)


def bbox(pts):
    """線の囲み (x0, y0, x1, y1)。線の点は書き終えたら変えないので、覚えておく。"""
    k = id(pts)
    b = _bb.get(k)
    if b is not None and b[0] is pts:
        return b[1]
    x0 = y0 = 1 << 20
    x1 = y1 = r = -1
    for i in range(0, len(pts), 3):
        x, y = pts[i], pts[i + 1]
        if x < x0:
            x0 = x
        if x > x1:
            x1 = x
        if y < y0:
            y0 = y
        if y > y1:
            y1 = y
        if pts[i + 2] > r:
            r = pts[i + 2]
    r = r // 4 + 2
    b = (x0 - r, y0 - r, x1 + r, y1 + r)
    _bb[k] = (pts, b)
    return b


class Sheet:
    """紙への描き方。紙を上へずらしている間（dy < 0）は、紙のドットを画面のドットに直して _lcd に渡す。返す範囲は紙のドット。
    ずらしていないときは、そのまま渡す。上の帯や箱など、紙と一緒に動かないものは _lcd・M5.Lcd で描く"""

    dy = 0  # 紙の上端から何ドット上へずらしているか（負）
    top = w = h = 0  # 紙の上端と、画面の大きさ（ドット）
    box = None  # ずらしている間の ink_clip の範囲（紙のドット）

    def _clip(self):
        x, y, w, h = self.box or (0, 0, self.w, self.h)
        a, b = max(self.top, y + self.dy), min(self.h, y + h) + self.dy
        _lcd.ink_clip(x, a, w, max(0, b - a))

    def _back(self, r):
        _lcd.ink_clip()
        return r and (r[0], r[1] - self.dy, r[2], r[3])

    def _pts(self, pts):
        dy, out = self.dy, array("h", pts)
        for i in range(1, len(out), 3):
            out[i] += dy
        self._clip()
        return out

    def ink(self, pts, *a):
        return self._back(_lcd.ink(self._pts(pts), *a)) if self.dy else _lcd.ink(pts, *a)

    def ink2(self, pts, *a):
        return self._back(_lcd.ink2(self._pts(pts), *a)) if self.dy else _lcd.ink2(pts, *a)

    def item_draw(self, key, x, y, *a):
        if not self.dy:
            return _lcd.item_draw(key, x, y, *a)
        self._clip()
        return self._back(_lcd.item_draw(key, x, y + self.dy, *a))

    def ink_fill(self, x, y, w, h, *a):
        if self.dy:
            b = min(self.h, y + h) + self.dy
            y = max(self.top, y + self.dy)
            h = b - y
            if h <= 0:
                return
        _lcd.ink_fill(x, y, w, h, *a)

    def ink_clip(self, *a):
        if self.dy:
            self.box = a or None
        else:
            _lcd.ink_clip(*a)

    def snap_restore(self, x, y, w, h, *a):
        if self.dy:
            b = min(self.h, y + h) + self.dy
            y = max(self.top, y + self.dy)
            h = b - y
            if h <= 0:
                return True
        return _lcd.snap_restore(x, y, w, h, *a)

    def jpg_draw(self, key, sx, sy, sw, sh, x, y, w, h):
        _lcd.jpg_draw(key, sx, sy, sw, sh, x, y + self.dy, w, h)


sheet = Sheet()


# ---------------------------------------------------------------- ノート


BLOCK_MS = 5000  # プログラムを 1 回動かしてよい時間


def boxes(sts, only=None):
    """ものを、まとまり（グループ。無いものは 1 つずつ）ごとに囲む四角 {鍵: [x0, y0, x1, y1, [線の番号]]}。only は、見るグループの番号"""
    out = {}
    for i, (col, pts) in enumerate(sts):
        g = grp(col)
        if inksvg.is_part(col) or only is not None and g not in only:
            continue
        a, b, c, d = extent(pts)
        k = g or -i - 1
        o = out.get(k)
        if o is None:
            out[k] = [a, b, c, d, [i]]
        else:
            o[0], o[1], o[2], o[3] = min(o[0], a), min(o[1], b), max(o[2], c), max(o[3], d)
            o[4].append(i)
    return out


def is_image(col):
    return inksvg.is_item(col) and inksvg.look_of(col)[0] == "image"


def meets(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] < b[3] and b[1] < a[3]


class Book:
    """段のある文書を、bands.py の「ページの並び」に見せる。同じなかまは、いまのページと紙も大きさも同じページ。ページは、触られたときに読む。
    commit で、変わったページを書く"""

    def __init__(self, note):
        self.n = note
        self.m, self.top, self.pp = note.dscale(), note.top, note.ruled()
        self.like = self.look(note.pages[note.cur])
        self.e = [{"name": p} for p in note.pages]  # name、sts（元の線の並び）、bands（無ければ、まだ読んでいない）

    def look(self, name):
        i = self.n.info.get(name) or {}
        return i.get("paper"), int(i.get("w") or 0), int(i.get("h") or 0)

    def kind(self, i):
        e = self.e[i]
        return "bands" in e or self.look(e["name"]) == self.like

    def __len__(self):
        return len(self.e)

    def __getitem__(self, i):
        e = self.e[i]
        if "bands" not in e:
            if not self.kind(i):
                return None
            n = self.n
            e["sts"] = n.page.strokes if i == n.cur else Page(n.file(e["name"], "ink"), n.SW, n.SH).strokes
            self.read(e)
        return e["bands"]

    def __setitem__(self, i, bs):
        self.e[i]["bands"] = bs

    def insert(self, i, bs):
        """ページ i - 1 のすぐ後ろに足す。紙・プログラムと、段の外の部品・ロックしたものを写す"""
        names = [e["name"] for e in self.e]
        src = self.e[i - 1]
        name = "%03d" % (page_key(names[-1])[0] + 1) if i == len(names) else after(names[i - 1], names)
        self.e.insert(i, {"name": name, "src": src.get("src", src["name"]), "bands": bs, "own": {}, "sts": self.outside(src)})

    def outside(self, e):
        """段の外の、部品とロックしたもの"""
        gs = part_groups(e["sts"])
        return [st for i, st in enumerate(e["sts"]) if i not in e["own"] and (is_locked(st[0]) or grp(st[0]) in gs)]

    def read(self, e):
        sts = e["sts"]
        hs = self.n.heads(sts)
        rows = [h["r"] for h in hs]
        gs = part_groups(sts)
        bs = [{"r": h["r"], "r0": h["r"], "c": 0, "min": h["min"], "add": h["add"], "into": h["into"], "g": h["g"], "box": h["box"], "st": [], "from": e}
              for h in hs]
        own, at = {}, {}
        for g, (x0, y0, x1, y1, idx) in boxes(sts).items():
            k = [h["g"] for h in hs].index(g) if any(h["g"] == g for h in hs) else \
                self.pp.owner(rows, (y0 - self.top) / self.m, (y1 - self.top) / self.m)
            if k < 0:  # いちばん上の段より上のものは、どの段のものでもない
                continue
            at[g] = k
            for i in idx:
                own[i] = bs[k]
            if g == bs[k]["g"]:
                continue
            # 数えるのは、手で書いたものと写真と、見出しの外の部品。ロックした飾りは数えない
            if not meets((x0, y0, x1, y1), bs[k]["box"]) if g in gs else any(not is_locked(sts[i][0]) or is_image(sts[i][0]) for i in idx):
                bs[k]["c"] = max(bs[k]["c"], self.pp.reach(rows[k], (y1 - self.top) / self.m))
        for i, (col, _p) in enumerate(sts):
            if inksvg.is_part(col) and grp(col) in at:
                own[i] = bs[at[grp(col)]]
        for i in sorted(own):
            own[i]["st"].append(i)
        e["own"], e["bands"], e["was"] = own, bs, list(bs)

    def copy_of(self, b):
        """段 b の写し（部品とロックしたものだけ）"""
        src = b["from"]["sts"]
        gs = part_groups(src)
        sts = [src[i] for i in b["st"] if is_locked(src[i][0]) or grp(src[i][0]) in gs]
        d = dict(b, c=0, st=list(range(len(sts))))
        d["from"] = {"sts": sts}
        return d

    def move(self, sts, b):
        """段 b のもの sts を、いまの行へずらしたもの"""
        h = self.pp.row * self.m
        dy = int(b["r"] * h + 0.5) - int(b["r0"] * h + 0.5)
        if not dy:
            return list(sts)
        out = []
        for col, pts in sts:
            if not inksvg.is_part(col):
                pts = array("h", pts)
                for i in range(1, len(pts), 3):
                    pts[i] = max(-32768, min(32767, pts[i] + dy))
            out.append((col, pts))
        return out

    def strokes(self, e):
        """ページ e の、新しい線の並び"""
        if "final" in e:
            return e["final"]
        here = set(id(b) for b in e["bands"])
        out = []
        for i, st in enumerate(e["sts"]):
            b = e["own"].get(i)
            if b is None or id(b) in here:
                out += [st] if b is None else self.move([st], b)
        used = set(grp(c) for c, _p in out)
        for b in e["bands"]:
            if b["from"] is not e:
                remap = {}
                src = b["from"]["sts"]
                for col, pts in self.move([src[i] for i in b["st"]], b):
                    g = grp(col)
                    if g and g in used:
                        if g not in remap:
                            remap[g] = self.n.new_group(list(used) + list(remap.values()))
                        col = col & ~C_GROUP | remap[g] << 4
                    out.append((col, pts))
                used |= set(grp(c) for c, _p in out)
        return out

    def moved(self, e):
        return "was" not in e or "final" in e or len(e["was"]) != len(e["bands"]) or \
            any(a is not b or a["r"] != a["r0"] for a, b in zip(e["was"], e["bands"]))

    def empty(self, e, sts):
        """段が無くなって、手で書いたものも残っていないページか"""
        if "was" not in e or not e["was"] or e["bands"]:
            return False
        gs = part_groups(sts)
        return all(is_locked(c) or inksvg.is_part(c) or grp(c) in gs for c, _p in sts)

    def commit(self, cur):
        """変わったページを書き、e[cur] のページを開く。いまのページだけが変わったのなら、その場で描き直す（「戻す」で戻る）。変わったら True"""
        n = self.n
        keep_styles()
        todo = []
        for e in self.e:
            if "bands" in e and self.moved(e):
                new = self.strokes(e)
                todo.append((e, new if "final" in e else n.recounted(new, n.code_of(e.get("src", e["name"])))))
        if not todo:
            return False
        n.touched = True
        if len(todo) == 1 and todo[0][0]["name"] == n.pages[n.cur] and self.e[cur] is todo[0][0]:
            old = n.page.strokes
            if n.set_strokes(todo[0][1]):
                n.undo.append(("all", old))
                n.tapped = time.ticks_ms()
            return True
        n.leave_page()  # いまのページの、ここまでの分を書く
        n.page = None
        to = self.e[cur]["name"]
        gone = [e["name"] for e, new in todo if e["name"] != to and self.empty(e, new)]
        try:
            # 足す方を先に書く。途中で止まっても、消えるより 2 か所に残る方がよい
            for e, new in sorted(todo, key=lambda v: len(v[1]) < len(v[0]["sts"])):
                if e["name"] in gone:
                    continue
                if "was" not in e:
                    n.make_page(e["src"], e["name"], new)
                    continue
                pg = Page(n.file(e["name"], "ink"), 0, 0)
                pg.sw, pg.sh, pg.strokes = n.SW, n.SH, new
                pg.rewrite()
                remove(pg.jpg())
                n.xdirty.add(e["name"])
            n.save_info()
        except (OSError, MemoryError, ValueError) as err:
            print("inknote: bands", repr(err))
            n.notices.append("保存できませんでした。空きが足りないのかもしれません。")
            gone = []
        n.write_svgs()
        for g in gone:
            n.drop_page(g)
        n.pages = n.list_pages()
        n.open_page(n.pages.index(to) if to in n.pages else 0)
        n.show_notices()
        return True


def part_groups(sts):
    """部品のグループの番号"""
    return set(grp(c) for c, _p in sts if inksvg.is_part(c))


class Blocks(blockrun.Form):
    """ページのプログラムを動かす（部品 v 3）。中身は ink-web と同じ blockrun.py で、聞く箱と時間切れだけをここで足す"""

    def __init__(self, code, ps, note, before=None):
        self.ends = time.ticks_add(time.ticks_ms(), BLOCK_MS)
        blockrun.Form.__init__(self, code, ps, BlockUi(note, self), before)

    def _turn(self):  # 繰り返しのたびに呼ばれる
        blockrun.Form._turn(self)
        if time.ticks_diff(self.ends, time.ticks_ms()) < 0:
            raise blockrun.Trouble("時間がかかりすぎるので、止めました")

    def tap(self, i):
        """i 番目を押す。(前のページの部品, 新しいページの部品か None)。やめたら None"""
        return self._run(self.press(i))

    def add(self, k):
        """k 番目の段を足した。部品の並び。やめたら None"""
        return self._run(self.added(k))

    def _run(self, co):
        try:
            co.send(None)  # 聞く関数はどれも答えが出るまで戻らないので、1 回で終わりまで動く
        except StopIteration as e:
            return e.value
        raise blockrun.Trouble("動かせませんでした")


class BlockUi:
    """blockrun の ui。答えを待っていた時間は、時間切れに数えない"""

    def __init__(self, note, run):
        self.note = note
        self.run = run

    def now(self):
        return self.note.now()

    def _ask(self, f, *a):
        left = time.ticks_diff(self.run.ends, time.ticks_ms())
        v = f(*a)
        self.run.ends = time.ticks_add(time.ticks_ms(), left)
        return v

    async def confirm(self, text):
        return self._ask(self.note.confirm, text)

    async def number(self, text, now):
        return self._ask(self.note.ask, text, now)

    async def pick(self, text, names):
        return self._ask(self.note.pick, text, names)

    async def date(self, text, now):
        return self._ask(self.note.pick_date, text, now)


class Note:
    def __init__(self):
        M5.Lcd.setRotation(0)
        sw_, sh_, _dpi = M5.screen_size()
        # 画面の縦横比に合わせた論理座標（Scribe・Oasis は 720x960）。左右に余白を作らない
        self.W, self.H = max(540, (960 * sw_ // sh_) // 4 * 4), 960
        M5.set_logical(self.W, self.H)
        self.SW, self.SH, _pw, _ph = _lcd.geom()
        self.S = self.SH / self.H  # 論理座標 1 = スプライトの何ドットか
        self.dpmm = _dpi / 25.4 * (self.SW / sw_)  # スプライトの 1 mm のドット数
        self.BAR = 64  # 上の帯の高さ（論理座標）
        self.top = int(self.BAR * self.S) + 2  # 紙の上端（スプライトのドット）
        sheet.dy, sheet.box, sheet.top, sheet.w, sheet.h = 0, None, self.top, self.SW, self.SH
        self.up_at = None  # 紙を上へずらしているページ
        self.conf = load_conf()
        if not load_styles():  # 表が無ければ、どの文書も SVG から読み直す
            for d in list_docs():
                remove("%s/%s/%s" % (NOTES, d, INFO))
        self.width_i = int(self.conf.get("width", 0)) % len(WIDTHS)
        self.paper = self.conf.get("paper", "lines")
        self.eraser = False
        self.opened = None  # いちばん後に開いた文書
        self.tool = self.conf.get("tool", "pen")
        self.marker_i = int(self.conf.get("marker", 3)) % len(COLORS)  # 蛍光ペンの色は、ペンの色と別に覚える
        self.mcol = inksvg.marker_col(COLORS[self.marker_i][1]) if INK2 else 0
        self.set_edge(int(self.conf.get("edge", 7)) % len(COLORS))
        self.edge_run = None  # 続けて書いている縁取り (ページ, グループの番号, 最後に書いた時刻)
        self.thin = bool(self.conf.get("thin"))  # 上の帯を縮めているか
        self.zoom = None  # 画像を全画面で出しているとき（zoom_open）
        if self.tool not in [t[0] for t in TOOLS]:
            self.tool = "pen"
        self.stamp_i = int(self.conf.get("stamp", 0)) % len(STAMPS)
        self.shape = None  # 図形を描いている途中: {"tool", "x0", "y0", "x1", "y1", "box"（下書きの範囲）}
        self.poly = []  # 多角形の頂点（確定する前）
        self.poly_box = None
        self.sel = None  # 選んでいる線: {"idx": [番号], "box": (x0, y0, x1, y1), "drawn": 枠の下書きの範囲}
        self.drag = None
        # ほかのアプリ（付箋ボード）から 1 ページだけ開くとき: inknote.json の "open": {"path": ".ink のパス"}。
        # 読んだら取り除く。ページ送り・このページを消す・PC 用の画像・文書選びは出さず、[終了] で戻る
        self.single = self.start = None  # start は、開いてすぐ全画面で出す画像の番号（付箋ボードで画像を触ったとき）
        op = self.conf.pop("open", None)
        if op is not None:
            save_conf(self.conf)
            if isinstance(op, dict) and op.get("path"):
                self.single, self.start = op["path"], op.get("zoom")
                if op.get("paper") in [k for k, _n in PAPERS]:  # 紙は、呼んだ側が付箋ごとに覚えている
                    self.paper = op["paper"]
        self.item_keys = {}  # 文字・画像の絵（見た目の番号と大きさ → _lcd.item_* の番号）
        if INK2:
            _lcd.item_clear()  # アプリはランチャーと同じプロセスで動くので、前に開いたときの絵が同じ番号で残っている
        self.item_bad = set()  # 出せなかった画像
        self.set_color(self.conf.get("color", 0))
        self.has_bg = False  # いまのページに画像を敷いているか（控えの slot 1 に、敷いた画像と紙の模様がある）
        self.page = None
        self.local = False  # 同期しない文書（PC の切り抜き）を開いている
        self.back = None  # 切り抜きを開く前の文書
        self.copied = None  # 最後に［コピー］した (ページの名前, 線の数)
        self.copy_t = None  # 「コピー済」を出した時刻
        self.touched = False  # アプリを開いてから、何か書いた・押した
        self.notices = []  # SVG と同期のことで、画面に出す知らせ
        self.want = False  # もう一度、裏で同期する
        self.tapped = None  # 部品を動かした時刻。少し置いて送る
        if self.single:
            self.imported = []
            self.doc = None
            self.dir = self.single.rsplit("/", 1)[0]
            if self.dir:
                mkdirs(self.dir)
            _blob_dir[0] = self.dir
            self.pages, self.cur = [""], 0
        else:
            self.imported = import_inkdocs()
            docs = list_docs()
            doc = self.imported[0] if self.imported else self.conf.get("doc", DEFAULT_DOC)
            self.doc = doc if doc in docs else DEFAULT_DOC
            self.set_doc(self.doc)
        self.cloud = None
        self.checking = None  # 裏での同期（inkstore.py の check）。終わったが、まだ取り込めないときは checked に答えがある
        self.checked = None
        self.unsure = False  # 同期できなかったことを、上の帯に出す
        if not self.single:
            f = Files()
            f.NOTES, f.exists, f.sd_path, f.mkdirs, f.list_docs = NOTES, exists, sd_path, mkdirs, synced_docs
            f.stamp_of, f.same_stamp, f.page_key, f.after = stamp_of, same_stamp, page_key, after
            c = inkstore.Store(self, f)
            if c.on:
                self.cloud = c
        self.synced = time.time()  # 最後に同期を始めた時刻
        self.pc = None
        self.undo = []
        path = find_pen()
        self.pen = None
        if path and not SIM:
            try:
                self.pen = Pen(path, self.conf)
            except OSError as e:
                print("inknote: pen open failed", e)
        if not self.single:
            self.pc = pcclip.PcClips(pclink.my_name(self.pen is not None))
        self.buttons = []
        self._form = self._marks = self._prog = self._ruled = None

    # --- ページの出し入れ

    def set_doc(self, doc):
        """文書を変える（ページは開かない）。ページの位置は文書ごとに覚えておく"""
        self.leave_page()
        self.page = None
        self.doc = doc
        self.dir = NOTES + "/" + doc
        mkdirs(self.dir)
        self.local = exists(self.dir + "/" + pcclip.LOCAL)
        _blob_dir[0] = self.dir
        self.xdirty = set()  # SVG にまだ書いていないページの名前
        self.xfresh = set()  # SVG の元の中身（知らない要素も）を捨てて、作り直すページの名前
        self.info = self.load_info()
        remove("%s/%s.xopp" % (self.dir, doc))  # 前の版の保存形式。同じ中身が .ink にある
        if not self.local:
            self.import_svgs()
        self.pages = self.list_pages() or ["001"]
        at = self.conf.get("at") or {}
        i = at.get(doc, self.conf.get("page", 0) if doc == DEFAULT_DOC else 0)
        self.cur = min(int(i), len(self.pages) - 1)
        if not self.local:
            self.conf["doc"] = doc

    def list_pages(self, d=None):
        """ページの名前（001、002-1 など）の並び。順番は名前で決まる"""
        names = set()
        try:
            for n in os.listdir(sd_path(d or self.dir)):
                k, _d, ext = n.partition(".")
                if ext in ("ink", "bg.jpg", "svg") and page_key(k):
                    names.add(k)
        except OSError:
            pass
        return sorted(names, key=lambda k: (page_key(k), k))

    def file(self, name, ext):
        return "%s/%s.%s" % (self.dir, name, ext)

    def page_path(self, i):
        return self.single if self.single else self.file(self.pages[i], "ink")

    def open_page(self, i):
        self.paste_n = 0
        self.sel = None
        self.drag = None
        _lcd.snap_free()
        self.poly = []
        self.poly_box = None
        self.leave_page(False)
        if time.time() - self.synced > 10:  # ページをめくったとき、ほかの直しも見る
            self.want = True
        self.cur = i
        self.page = Page(self.page_path(i), self.SW, self.SH)
        if self.up_at == self.page_path(i):  # 同じページを読み直したときは、ずらしたまま
            sheet.dy = -((self.SH - self.top) // 32 * 16)
        else:
            sheet.dy, self.up_at = 0, None
        if self.page.strokes and not self.single and not self.local and not exists(self.page.jpg()):
            self.page.dirty_jpg = True  # SVG から読み込んだページ（画像がまだ無い）
        self.undo = []
        if not self.single:
            at = self.conf.get("at") or {}
            at[self.doc] = i
            self.conf["at"] = at
            if self.opened != self.doc:  # 前に使った道具が残っていると、書けないように見えるので、段のある文書はペンから始める
                self.opened = self.doc
                if self.marks():
                    self.eraser = False
                    if self.tool not in LINES:
                        self.tool = self.conf["tool"] = "pen"
            save_conf(self.conf)
        i, self.start = self.start, None
        if i is not None and 0 <= i < len(self.page.strokes) and self.is_photo(self.page.strokes[i][0]):
            self.zoom_open(i)
            if self.zoom:
                self.zoom["exit"] = True  # ［戻る］で、呼んだアプリに戻る
                return
        self.draw_all(flash=True)
        self.recount()

    def leave_page(self, back=True):
        """back は、このあとも同じ画面を見せるか"""
        p = self.page
        if self.local:  # 切り抜きは .ink と .bg.jpg だけ。画像も SVG も作らない
            return
        if p is not None and p.dirty_jpg and p.strokes and not self.single:
            dy = sheet.dy
            if dy:  # 画像にするのは、ずらしていない紙
                self.flush()
                sheet.dy = 0
                self.draw_all(None)
            try:
                _lcd.save_jpg(sd_path(p.jpg()), 0, self.top, self.SW, self.SH - self.top, 85)
            except (OSError, AttributeError) as e:
                print("inknote: jpg", e)
            p.dirty_jpg = False
            if dy and back:
                sheet.dy = dy
                self.draw_all(None)
                _lcd.clear_dirty()  # 画面に出ているものと同じ
        if p is not None and p.dirty_x and not self.single:
            p.dirty_x = False
            self.xdirty.add(self.pages[self.cur])
        if not self.single and self.page is not None and self.xdirty:
            self.write_svgs()

    # --- ほかの端末との同期（inkstore.py）

    def rename_doc(self, old, new):
        os.rename(sd_path(NOTES + "/" + old), sd_path(NOTES + "/" + new))
        for k in ("at", "cover"):
            m = self.conf.get(k) or {}
            if old in m:
                m[new] = m.pop(old)
        self.xdirty = set()
        save_conf(self.conf)

    def move_page(self, old, new):
        """ページの名前を変える"""
        for ext in ("ink", "jpg", "bg.jpg", "svg", "memo"):
            if exists(self.file(old, ext)):
                os.rename(sd_path(self.file(old, ext)), sd_path(self.file(new, ext)))
        if old in self.info:
            self.info[new] = self.info.pop(old)
        if (self.conf.get("cover") or {}).get(self.doc) == old:
            self.set_cover(self.doc, new)
        self.save_info()

    def svg_changed(self, doc, name):
        """SVG が書き直された。大きさと時刻が同じでも、次に文書を開くとき読み込む"""
        was = self.doc, self.dir, self.info
        if doc != self.doc:
            self.dir = NOTES + "/" + doc
            self.info = self.load_info()
        if name in self.info:
            self.info[name]["stamp"] = None
            self.save_info()
        self.doc, self.dir, self.info = was

    def drop_page(self, name):
        for ext in ("ink", "jpg", "bg.jpg", "svg", "memo"):
            remove(self.file(name, ext))
        self.info.pop(name, None)
        self.save_info()
        if (self.conf.get("cover") or {}).get(self.doc) == name:
            self.set_cover(self.doc, None)

    def say(self, text):
        """待っている間に出す（触らなくても次へ進む）"""
        from launcher import gfx

        gfx.modal(text)

    def cloud_sync(self):
        """「いま同期する」。終わるまで待ち、開いていた文書に戻す（ページは開かない）"""
        if not self.cloud:
            return
        self.leave_page()
        self.page = None
        self.say("同期しています…")
        self.sync_start()
        while self.checking is not None:
            self.check_step()
            if self.checked:
                self.check_take(False)
            if self.want and self.checking is None:
                self.sync_start()
            time.sleep_ms(30)
        if self.unsure:
            self.say("同期できませんでした。Kindle にある分を開きます。")
            time.sleep(1.5)

    def sync_start(self):
        """裏の同期を始める。ページは開いていてよい"""
        self.want = False
        self.synced = time.time()
        if not self.cloud:
            return
        self.check_stop()
        if self.page is None:
            self.cloud.prepare()
        self.checking = self.cloud.check()

    def send_page(self):
        """開いたまま、いまのページを SVG に書いて送る"""
        self.tapped = None
        if self.page.dirty_x and not self.single and not self.local:
            self.page.dirty_x = False
            self.xdirty.add(self.pages[self.cur])
            self.write_svgs()

    def check_stop(self):
        self.checking = self.checked = None
        self.cloud.drop_got()

    def check_step(self):
        """裏の同期を進める。終わって、取り込むものがあれば checked に入れる"""
        if self.checking is None or self.checked:
            return
        try:
            next(self.checking)
            return
        except StopIteration as e:
            self.checked = e.value
            self.want = self.want or self.cloud.again
        except (inkstore.CloudError, OSError, ValueError, KeyError, MemoryError) as e:
            print("inknote: sync", repr(e))
            self.unsure = True
            self.want = False
        if not self.checked:
            self.check_stop()
            if not self.cloud.on:  # 中継サーバに同期の機能が無い
                self.cloud = None
                self.want = False
            if self.page is not None:
                self.draw_bar()

    def check_take(self, show=True):
        """ほかで変わったものを取り込む。show なら、開いているページが変わったとき開き直す"""
        rows = self.checked
        page, undo, doc, name = self.page, self.undo, self.doc, self.pages[self.cur]
        self.leave_page()
        self.page = None
        files = [self.file(name, e) for e in ("ink", "svg", "bg.jpg")]
        was = [stamp_of(f) for f in files]
        try:
            self.cloud.take(rows)
            self.want = self.want or self.cloud.again
        except (OSError, ValueError, KeyError, MemoryError) as e:
            print("inknote: take", repr(e))
            self.unsure = True
            self.want = False
        rows = self.checked = None
        self.check_stop()
        now, at = self.cloud.names.get((doc, name), (doc, name))
        if now not in list_docs():
            now = DEFAULT_DOC
        self.set_doc(now)
        if at in self.pages:
            self.cur = self.pages.index(at)
        if not show:
            return
        if (now, at) == (doc, name) and was == [stamp_of(f) for f in files]:
            self.page, self.undo = page, undo  # 変わったのは、ほかのページだけ
            self.conf.setdefault("at", {})[doc] = self.cur
            save_conf(self.conf)
            self.draw_bar()
            return
        self.open_page(self.cur)
        self.show_notices()

    def recount(self):
        """ほかの端末の直しと合わさったページなら、部品の「変わるたびに」をもう一度動かす"""
        if not self.cloud or self.single or not self.cloud.late(self.doc, self.pages[self.cur]):
            return
        if not any(p[2]["v"] == 3 for p in self.parts_all()):
            self.parts_refresh()
            return
        try:
            if self.set_strokes(self.recounted(self.page.strokes, self.program())):
                self.want = True
        except blockrun.Trouble as e:
            print("inknote: recount", e)

    def cloud_push(self):
        """終わるとき。変えたものを裏で送る（待たない）"""
        if self.cloud:
            self.check_stop()
            self.cloud.leave()

    def today(self):
        """Kindle の時間帯での日付 "2027-01-02"。分からなければ空"""
        tmp = "/tmp/inknote-date"
        os.system("date +%%Y-%%m-%%d >%s 2>/dev/null" % tmp)
        try:
            with open(tmp) as f:
                return f.read().strip()
        except OSError:
            return ""

    def new_doc(self):
        """日付の名前の、新しい文書を作って移る"""
        day = self.today() or "ノート"
        name, k = day, 2
        while name in list_docs():
            name = "%s (%d)" % (day, k)
            k += 1
        self.set_doc(name)

    # --- ページの SVG（PC とやりとりする正本。inksvg.py）
    #
    # 最後に読み書きしたときの様子を <文書>/pages.json に、ページの名前ごとに残す:
    #   stamp = SVG の [大きさ, 更新時刻]。違っていれば PC で直されている
    #   at = 読み書きした時刻。これより新しい .ink は、まだ SVG に書いていない（途中で止まった・PC の編集ページで直した）
    #   ink = 線があったか、paper = 紙の種類、w・h = 大きさ（ポイント）、bg = 敷いた画像の番号（中身は NNN.bg.jpg にも置く）、
    #   href = SVG が指す画像、img = 文字のほかの、置いた画像

    def geom(self):
        return inksvg.Geom(self.SW, self.SH, self.top, self.dpmm * 25.4)

    def load_info(self):
        try:
            d = inksvg.read_json(self.dir + "/" + INFO)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def save_info(self):
        p = self.dir + "/" + INFO
        inksvg.write_json(p + ".new", self.info)
        os.rename(sd_path(p + ".new"), sd_path(p))

    def stamp(self, name):
        return stamp_of(self.file(name, "svg"))

    def stale(self, name):
        """SVG に書いていない直しがあるか"""
        i = self.info.get(name) or {}
        ink = stamp_of(self.file(name, "ink"))
        return bool(ink) != bool(i.get("ink")) or bool(ink and ink[1] > i.get("at", 0)) or \
            exists(self.file(name, "bg.jpg")) != bool(i.get("bg"))

    def set_info(self, name, raw, strokes):
        i = inksvg.page_info(raw)
        i.update(stamp=self.stamp(name), at=int(time.time()), ink=bool(strokes), img=list(inksvg.items_used(strokes)))
        self.info[name] = i

    def memo(self, name, sts):
        """線の XML と点の対応の控え（NNN.memo）。sts は .ink にある線"""
        return inksvg.Memo(sd_path(self.file(name, "memo")), sts)

    def write_svgs(self):
        """変わったページ（xdirty）を SVG に書く"""
        g = self.geom()
        self.want = True
        try:
            for n in sorted(self.xdirty):
                path = self.file(n, "svg")
                i = self.info.get(n) or {}
                raw = None if n in self.xfresh else inksvg.load(path)
                sts = Page(self.file(n, "ink"), self.SW, self.SH).strokes
                bg = self.file(n, "bg.jpg")
                bg = self.keep_bg(bg, i.get("bg")) if exists(bg) else None
                if not sts and not bg and self.stamp(n) is None:
                    continue  # 足しただけの白紙
                kind = i.get("paper") or self.paper
                if raw is None:
                    raw = inksvg.new_page(g, self.doc, kind, bg)
                else:
                    now = inksvg.page_info(raw)
                    if now["bg"] != bg or not bg and now["paper"] != kind:
                        raw = inksvg.set_paper(raw, kind, bg)
                memo = self.memo(n, sts)
                inksvg.save(path, inksvg.update_page(raw, sts, g, memo))
                raw = None
                os.rename(sd_path(path + ".new"), sd_path(path))
                memo.save()
                self.set_info(n, inksvg.load(path), sts)
        except (OSError, MemoryError, ValueError) as e:
            print("inknote: svg write", repr(e))
            return
        self.xdirty = set()
        self.xfresh = set()
        self.save_info()

    def keep_bg(self, path, name):
        """敷いた画像（NNN.bg.jpg）の番号。中身を img-<番号> にも置く（SVG が指す）"""
        if name and exists("%s/img-%s" % (self.dir, name)):
            return name
        with open(path, "rb") as f:
            data = inksvg.read_all(f)
        name = inksvg.blob_name(data, "png" if data[:4] == b"\x89PNG" else "jpg")
        with open("%s/img-%s" % (self.dir, name), "wb") as f:
            f.write(data)
        return name

    def import_svgs(self):
        """PC で直した SVG を読み込んで、ページ（.ink）を作り直す"""
        names = self.list_pages()
        n_new = 0
        for name in names:
            st = self.stamp(name)
            if st is None:
                self.xdirty.add(name)
                continue
            i = self.info.get(name)
            if i and same_stamp(st, i.get("stamp")):
                if self.stale(name):
                    self.xdirty.add(name)
                continue
            raw = inksvg.load(self.file(name, "svg"))
            if raw is None:
                self.notices.append("「%s」のページ %s の SVG を読めませんでした。" % (self.doc, name))
                continue
            old = Page(self.file(name, "ink"), self.SW, self.SH).strokes
            memo = self.memo(name, old)
            sts = inksvg.strokes(raw, self.geom(), memo)
            memo.save()
            if self.stale(name) and old and not same_strokes(old, sts, -1 if i else 0xFFFF):  # 控えが無いときは、見た目の番号は比べない
                # Kindle の側にも、SVG に入っていない直しがある。Kindle の方を、すぐ後ろのページにする
                new = after(name, names)
                for ext in ("ink", "bg.jpg"):
                    if exists(self.file(name, ext)):
                        os.rename(sd_path(self.file(name, ext)), sd_path(self.file(new, ext)))
                self.xdirty.add(new)
                self.split_notice(name, new)
            pg = Page(self.file(name, "ink"), 0, 0)
            pg.sw, pg.sh, pg.strokes = self.SW, self.SH, sts
            pg.rewrite()
            remove(pg.jpg())  # 画像は開いたときに描き直す
            self.set_info(name, raw, sts)
            raw = None
            self.place_bg(name)
            n_new += 1
        gone = [n for n in self.info if n not in names]
        for n in gone:
            del self.info[n]
        if n_new or gone:
            self.save_info()
            if not self.xdirty:
                self.clean_images()
            print("inknote: imported", self.doc, n_new, "pages")

    def place_bg(self, name):
        """SVG の敷いた画像を NNN.bg.jpg にも置く（PC の編集ページも使う）"""
        bg, dst = self.info[name]["bg"], self.file(name, "bg.jpg")
        src = bg and "%s/img-%s" % (self.dir, bg)
        if not bg:
            remove(dst)
        elif exists(src):
            copy_file(src, dst)

    def split_notice(self, name, new):
        self.notices.append("「%s」のページ %s は Kindle とほかの所の両方で直されていたので、Kindle の方をすぐ後ろのページ %s にしました。"
                            % (self.doc, name, new))

    def clean_images(self):
        """どのページにも無くなった画像を消す"""
        used = set()
        for i in self.info.values():
            used |= set(i.get("href") or ()) | set(i.get("img") or ())
            used.add(i.get("bg"))
        for n in os.listdir(sd_path(self.dir)):
            if n.startswith("img-") and n[4:] not in used:
                remove(self.dir + "/" + n)

    # --- 描く

    def page_paper(self):
        """いまのページの紙の種類"""
        return "plain" if self.zoom else self.paper if self.single else (self.info.get(self.pages[self.cur]) or {}).get("paper") or self.paper

    def paper_lines(self, x0, y0, x1, y1):
        """紙の模様を (x0, y0)-(x1, y1) の範囲だけ描く（スプライトのドット）。白黒だけ（A2 で出せる）。"""
        paper = self.page_paper()
        if not self.single and self.ruled():
            return self.ruled_lines(self.ruled(), x0, y0, x1, y1)
        step = int(self.dpmm * (5 if paper in ("grid", "dots") else 8))
        if paper == "plain" or step < 4:
            return
        top = self.top + step
        y_first = top + max(0, (y0 - top + step - 1) // step) * step
        if paper == "dots":
            x_first = step + max(0, (x0 - step + step - 1) // step) * step
            y = y_first
            while y <= y1:
                x = x_first
                while x <= x1:
                    sheet.ink(array("h", [x, y, 7]), BLACK, 3)
                    x += step
                y += step
            return
        # 罫線・方眼: 細い点線（2 ドット塗って 2 ドットあける。1 ドット塗って 3 ドットあけると薄くて見えにくい）。
        # 点を _lcd.ink_fill で 1 本ずつ塗ると遅いので、
        # 横線は短い塗りの繰り返し、縦線（方眼）も同じ
        y = y_first
        while y <= y1:
            x = x0 - x0 % 4
            while x <= x1:
                sheet.ink_fill(x, y, 2, 1, BLACK, 3)
                x += 4
            y += step
        if paper == "grid":
            x = step + max(0, (x0 - step + step - 1) // step) * step
            while x <= x1:
                y = max(self.top, y0)
                y -= y % 4
                while y <= y1:
                    if y >= self.top:
                        sheet.ink_fill(x, y, 1, 2, BLACK, 3)
                    y += 4
                x += step

    def draw_st(self, st, mode, quick=False):
        """線・文字・画像を 1 つ描く。描いた範囲 (x, y, w, h) を返す。quick なら、覚えていない大きさの画像は枠だけにする"""
        col, pts = st
        look = inksvg.look_of(col)
        if look is None or not INK2:
            if look and (look[0] != "stroke" or look[1]["hide"]):
                return (0, 0, 0, 0)
            return sheet.ink(pts, ink_color(col), mode)
        kind, a, body = look
        if a["hide"] or kind == "text" and not body.strip():
            return (0, 0, 0, 0)
        if kind == "stroke":
            lum, al, marker = a["lum"], a["al"], a["marker"]
            if marker:
                lum, al = lum + (255 - lum) * (255 - al) // 255, 255
            if a["fill"]:
                sheet.ink2(pts, 255 if a["flum"] >= 250 else scale_shade(a["flum"], marker), mode, al, -a["fill"], marker)
            return sheet.ink2(pts, 255 if col & C_WHITE else scale_shade(lum, marker), mode, al, 0, marker)
        x0, y0, x1, y1 = inksvg.item_box(pts)
        if kind == "text":
            px = inksvg.text_px(body, pts)
            k = (col >> 16, y1 - y0, 0)
        else:
            k = (col >> 16, x1 - x0, y1 - y0)
        key = self.item_keys.setdefault(k, len(self.item_keys) + 1)
        al = a["al"]
        ok = _lcd.item_has(key)
        if kind == "text":
            if not ok:
                lum, halo = a["lum"], a["halo"]
                ok = _lcd.item_text(key, body, px, a["bold"], a["serif"], 255 if lum >= 250 else scale_shade(lum),
                                    halo if halo < 0 else 255 if halo >= 128 else 0)
        else:
            if not ok and not quick and key not in self.item_bad:
                try:
                    data = get_blob(body)
                    ok = bool(data) and _lcd.item_img(key, data, x1 - x0, y1 - y0)
                except (OSError, MemoryError) as e:
                    print("inknote: image", repr(e))
                if not ok:
                    self.item_bad.add(key)
        if ok:
            return sheet.item_draw(key, x0, y0, al, mode)
        r4 = max(4, int(self.dpmm * 0.6))
        return sheet.ink(array("h", [x0, y0, r4, x1, y0, r4, x1, y1, r4, x0, y1, r4, x0, y0, r4]), BLACK, mode)

    def repaint(self, x0, y0, x1, y1, mode=3):
        """紙の (x0, y0)-(x1, y1) を描き直す（線を消した・戻したとき）。"""
        x0, y0 = max(0, x0), max(self.top, y0)
        x1, y1 = min(self.SW - 1, x1), min(self.SH - 1, y1)
        if x0 > x1 or y0 > y1:
            return
        if INK2:
            sheet.ink_clip(x0, y0, x1 - x0 + 1, y1 - y0 + 1)  # 外にはみ出して描くと、上にあるものを隠してしまう
        if not (self.has_bg and sheet.snap_restore(x0, y0, x1 - x0 + 1, y1 - y0 + 1, mode, 1)):
            sheet.ink_fill(x0, y0, x1 - x0 + 1, y1 - y0 + 1, WHITE, mode)
            self.paper_lines(x0, y0, x1, y1)
        for col, pts in self.page.strokes:
            bx0, by0, bx1, by1 = bbox(pts)
            if bx1 >= x0 and bx0 <= x1 and by1 >= y0 and by0 <= y1:
                self.draw_st((col, pts), mode)
        if INK2:
            sheet.ink_clip()
        if x1 >= self.edge():
            self.draw_side()
        # 線は紙の外（上の帯）へもはみ出して描くので、帯を描き直す
        if y0 < self.top + 40:
            self.draw_bar()

    def draw_bar(self):
        lcd = M5.Lcd
        W = self.W
        lcd.fillRect(0, 0, W, self.BAR, WHITE)
        lcd.fillRect(0, self.BAR - 2, W, 2, BLACK)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextSize(1)
        lcd.setTextColor(BLACK, WHITE)
        bw, gap, by, bh = 54, 5, 8, self.BAR - 18
        self.buttons = []

        def btn(x, label, key, on=False, bw=bw):
            fg = WHITE if on else BLACK
            lcd.fillRect(x, by, bw, bh, BLACK)
            if not on:
                lcd.fillRect(x + 2, by + 2, bw - 4, bh - 4, WHITE)
            lcd.setTextColor(fg)  # 地の色を塗らない（字の箱が枠に掛かって枠が切れる）
            lcd.drawCenterString(label, x + bw // 2, by + (bh - 24) // 2)
            self.buttons.append((x, by, bw, bh, key))

        x = gap
        if self.thin:  # 縮めているとき。切り抜きが届いていたら、白黒を逆にして知らせる
            btn(x, "＞", "wide", bool(self.pc and self.pc.offer))
            if INK2 and not (self.zoom and not self.zoom["write"]):
                btn(x + bw + gap, "紙↓" if sheet.dy else "紙↑", "shift", bool(sheet.dy))
            lcd.setTextColor(BLACK, WHITE)
            return
        btn(x, "＜", "thin")
        x += bw + gap
        btn(x, "戻る" if self.zoom else "終了", "quit")
        if self.zoom and not self.zoom["write"]:
            if not self.zoom["ro"]:
                btn(x + bw + gap, "書き込む", "zwrite", bw=120)
            btn(W - gap - bw, "残像", "clean")
            lcd.setTextColor(BLACK, WHITE)
            return
        if not self.single:
            x += bw + gap
            btn(x, "◀", "prev")
            x += bw + gap
            new = bool(self.pc and self.pc.offer)
            n = len(self.pages)
            last = self.cur == n - 1
            label = "同期中" if self.checking else "未同期" if self.unsure else "%d / %d" % (self.cur + 1, n)
            self.unsure = False  # 次に帯を描き直すまで
            lcd.setTextColor(BLACK, WHITE)
            lw = bw + 50
            if self.local:
                done = self.copy_t is not None
                btn(x, "コピー済" if done else "コピー", "copy", done, lw)
            elif new:
                btn(x, "切り抜き", "clip", True, lw)
            else:
                lcd.drawCenterString(label, x + lw // 2, by + (bh - 24) // 2)
            x += lw + gap
            if self.local and last:
                if new:
                    btn(x, "次", "clip", True)
            else:
                btn(x, "＋" if last else "▶", "next")
        right = [("操作" if self.sel else "≡", "menu", False), ("戻す", "undo", False),
                 ("削除", "delsel", False) if self.sel and not self.sel_locked() else ("消", "eraser", self.eraser),
                 (self.tool_label(), "tools", False), ("残像", "clean", False)]
        if INK2:
            right.append(("紙↓" if sheet.dy else "紙↑", "shift", bool(sheet.dy)))
        form = None if self.sel else self.form()
        if form and not form[0]:  # 書ける所が無い
            right = right[:2] + right[4:5]
        x = W - gap
        for label, key, on in right:
            x -= bw
            if x < (2 * (bw + gap) if self.single else 4 * (bw + gap) + lw):
                break
            btn(x, label, key, on)
            x -= gap
        lcd.setTextColor(BLACK, WHITE)

    def draw_all(self, flash=False):
        lcd = M5.Lcd
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            self.has_bg = self.draw_bg()
            if not self.has_bg:
                self.paper_lines(0, self.top - sheet.dy, self.SW - 1, self.SH - 1)
            for st in self.page.strokes:
                if not sheet.dy or bbox(st[1])[3] + sheet.dy >= self.top:
                    self.draw_st(st, 1)
            if sheet.dy:  # 紙の下端。その下は、手を置く所
                _lcd.ink_fill(0, self.SH + sheet.dy, self.SW, 3, BLACK, 1)
            self.draw_bar()
            self.draw_side()
        finally:
            lcd._depth -= 1
            if flash is not None:
                lcd._show(flash)

    def shift(self, up):
        """紙を画面の半分だけ上へずらす（up）か、戻す。下の方の行を、画面の真ん中で書けるように"""
        sheet.dy = -((self.SH - self.top) // 32 * 16) if up else 0  # 16 の倍数: 濃さの模様（場所で決まる）が変わらないように
        self.up_at = self.page_path(self.cur) if up else None
        self.draw_all(flash=True)

    def bg_rect(self, ow, oh):
        """敷く画像（元の大きさ ow x oh）を置く所 (x, y, w, h)。紙の書き込める所に縦横比を保って収め、真ん中に置く。
        PC のブラウザ版（ink-web）と同じ計算"""
        aw, ah = self.SW, self.SH - self.top
        i = {} if self.single else self.info.get(self.pages[self.cur]) or {}
        if i.get("w") and i.get("h"):  # 紙と縦横比の違うページは、線と同じ左上に寄せた枠の中
            m = self.geom().scale(i["w"], i["h"])
            aw, ah = min(aw, i["w"] * m), min(ah, i["h"] * m)
        s = min(aw / ow, ah / oh)
        c = i.get("clip")
        if c:  # 小さい切り抜きは、大きくしすぎない
            s = min(s, pcclip.ZOOM * c["w"] / ow)
        w, h = max(1, int(ow * s + 0.5)), max(1, int(oh * s + 0.5))
        return int(aw - w) // 2, self.top + int(ah - h) // 2, w, h

    def draw_bg(self):
        """ページに画像（NNN.bg.jpg）があれば下に敷き、白黒の点にして、控え（slot 1）に写す。敷いたら True"""
        path = self.page.bg()
        if not path or not hasattr(_lcd, "snap_save"):
            if hasattr(_lcd, "snap_free"):
                _lcd.snap_free(1)
            return False
        try:
            with open(path, "rb") as f:
                data = inksvg.read_all(f)
            if data[:2] != b"\xff\xd8":  # PNG
                w, h = png_size(data)
                x, y, w, h = self.bg_rect(w, h)
                if not INK2 or not _lcd.item_img(-1, data, w, h):
                    raise ValueError("image")
                sheet.item_draw(-1, x, y, 255, 1)
                _lcd.snap_save(1)
                return True
            _w, _h, ow, oh = _lcd.jpg_load(BG_KEY, data, self.SW, self.SH - self.top)
            del data
            x, y, w, h = self.bg_rect(ow, oh)
            sheet.jpg_draw(BG_KEY, 0, 0, ow, oh, x, y, w, h)
            _lcd.jpg_clear()
            _lcd.dither()
            _lcd.snap_save(1)
            return True
        except (OSError, ValueError, MemoryError) as e:
            print("inknote: bg", path, e)
            return False

    # --- 線

    def radius4(self, pressure, eraser):
        """半径（0.25 ドット単位）。"""
        if eraser:
            r = ERASER_R / 10 * self.dpmm
        else:
            base = WIDTHS[self.width_i][1] / 10 * self.dpmm
            c = self.clip_now()
            if c:  # 大きくして見せている切り抜きでは、PC に戻したときに細くなりすぎないように
                base *= max(1, self.bg_rect(c["w"], c["h"])[2] / c["w"])
            if self.marking():
                return max(2, int(base * MARKER_K * 4))
            if self.edging():
                return max(2, int(base * EDGE_K * 4))
            r = base * (0.45 + 0.75 * pressure) if pressure is not None else base
        return max(2, int(r * 4))

    def erase_at(self, x, y, r4, hits):
        """(x, y) に触れた線を、白で塗って消す（離したときに消した所を描き直す）。"""
        rr = r4 // 4
        form = self.form()
        for i, (col, pts) in enumerate(self.page.strokes):
            if i in hits or is_locked(col) or inksvg.is_item(col) or form and grp(col) or self.kept(i):  # 文字と画像は、選択してから消す
                continue
            bx0, by0, bx1, by1 = bbox(pts)
            if x < bx0 - rr or x > bx1 + rr or y < by0 - rr or y > by1 + rr:
                continue
            if form:  # 手書き欄に収まる線だけ
                m = 1.5 * self.dpmm
                x0, y0, x1, y1 = extent(pts)
                if not any(a - m <= x0 and b - m <= y0 and x1 <= c + m and y1 <= d + m for a, b, c, d in form[0]):
                    continue
            if stroke_hit(pts, x, y, rr):
                hits[i] = True
                big = array("h", pts)
                for j in range(2, len(big), 3):
                    big[j] += 8
                sheet.ink(big, WHITE, 4)

    def finish_erase(self, hits):
        if not hits:
            return
        idx = sorted(self.with_halo(hits))
        removed = [(i, self.page.strokes[i]) for i in idx]
        for i in reversed(idx):
            del self.page.strokes[i]
        self.page.rewrite()
        self.undo.append(("del", removed))
        self.repaint_strokes([s for _i, s in removed])
        self.parts_refresh()

    def repaint_strokes(self, strokes):
        x0 = y0 = 1 << 20
        x1 = y1 = -1
        for col, pts in strokes:
            if inksvg.is_part(col):
                continue
            a, b, c, d = bbox(pts)
            x0, y0, x1, y1 = min(x0, a), min(y0, b), max(x1, c), max(y1, d)
        if x1 >= 0:
            self.repaint(x0 - 4, y0 - 4, x1 + 4, y1 + 4, 2)
            self.flush()

    def do_undo(self):
        if self.poly:
            self.poly_cancel()
            return
        self.sel_clear()
        if not self.undo:
            return
        kind, data = self.undo.pop()
        if kind == "all":
            self.page.strokes, old = data, self.page.strokes
            self.page.rewrite()
            self.repaint_changed(old)
            return
        if kind == "cols":
            for i, col in data:
                self.page.strokes[i] = (col, self.page.strokes[i][1])
            self.page.rewrite()
            self.repaint_strokes([self.page.strokes[i] for i, _c in data])
            return
        if kind == "edit":
            old = []
            for i, pts in data:
                old.append(self.page.strokes[i])
                self.page.strokes[i] = (self.page.strokes[i][0], pts)
            self.page.rewrite()
            self.repaint_strokes(old + [self.page.strokes[i] for i, _p in data])
            return
        if kind == "add":
            n = len(data) if isinstance(data, list) else 1
            sts = self.page.strokes[-n:]
            del self.page.strokes[-n:]
            self.page.rewrite()
            self.repaint_strokes(sts)
        else:
            for i, st in data:
                self.page.strokes.insert(i, st)
            self.page.rewrite()
            self.repaint_strokes([s for _i, s in data])
        self.parts_refresh()

    # --- 図形とスタンプ
    #
    # 描いている間は、始めたときのスプライトの控え（_lcd.snap_save）から前の下書きの範囲を戻し、新しい下書きを描いて
    # A2 で出す（間引いて 70 ms おき）。離したら確定して、線と同じくページに足す（図形は太さが一定の折れ線）。

    def set_color(self, i):
        self.color_i = i if INK2 and 0 <= i < len(COLORS) else 0
        self.col = inksvg.pen_col(COLORS[self.color_i][1])

    def set_marker(self, i):
        self.marker_i = i
        self.mcol = inksvg.marker_col(COLORS[i][1])

    def set_edge(self, i):
        """縁取りの中の色。ふちは黒（中が黒なら白）"""
        self.edge_i = i
        self.ecol = inksvg.pen_col(COLORS[i][1])
        self.hcol = inksvg.halo_col(inksvg.WHITE if COLORS[i][1] == inksvg.BLACK else inksvg.BLACK) if INK2 else 0

    def marking(self):
        return self.tool == "marker" and not self.form()

    def edging(self):
        return self.tool == "edge" and not self.form()

    def line_col(self):
        return self.mcol if self.marking() else self.ecol if self.edging() else self.col

    def tool_label(self):
        if self.form():
            return "ペン"
        for k, short, _name in TOOLS:
            if k == self.tool:
                return short
        return "ペン"

    def shape_r4(self):
        return self.radius4(None, False)

    def shape_lines(self, tool, x0, y0, x1, y1):
        """図形の折れ線の並び（スプライトのドット）。"""
        import math

        if tool == "line":
            dx, dy = x1 - x0, y1 - y0
            # 水平・垂直・45 度の近く（5 度以内）なら、ぴったりにそろえる
            if dx or dy:
                ang = math.atan2(dy, dx)
                snap = round(ang / (math.pi / 4)) * (math.pi / 4)
                if abs(ang - snap) < math.radians(5):
                    ln = math.sqrt((dx) ** 2 + (dy) ** 2)
                    x1, y1 = x0 + ln * math.cos(snap), y0 + ln * math.sin(snap)
            return [[(x0, y0), (x1, y1)]]
        if tool == "arrow":  # 根元が細く、先へ太くなる、塗った矢印（1 周の輪郭）
            dx, dy = x1 - x0, y1 - y0
            d = math.sqrt(dx * dx + dy * dy) or 1
            w = self.shape_r4() / 4 * 3  # 先の方の、軸の幅の半分
            hw = min(w * 2.8, d * 0.45)
            hl = min(hw * 2, d * 0.7)
            w = min(w, hw * 0.5)
            ux, uy = dx / d, dy / d
            return [[(x0 + ux * a - uy * b, y0 + uy * a + ux * b) for a, b in (
                (0, -w * 0.3), (d - hl * 0.9, -w), (d - hl, -hw), (d, 0), (d - hl, hw), (d - hl * 0.9, w), (0, w * 0.3), (0, -w * 0.3))]]
        if tool == "rect":
            return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
        if tool == "circle":
            r = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2)
            n = max(24, min(240, int(2 * math.pi * r / 8)))
            return [_circle_pts(x0, y0, r, r, n)]
        if tool == "ellipse":
            rx, ry = abs(x1 - x0) / 2, abs(y1 - y0) / 2
            n = max(24, min(240, int(math.pi * (rx + ry) / 8)))
            return [_circle_pts((x0 + x1) / 2, (y0 + y1) / 2, rx, ry, n)]
        if tool == "stamp":
            sz = STAMP_MM * self.dpmm
            return [[(x1 + px * sz, y1 + py * sz) for px, py in line] for line in STAMPS[self.stamp_i][1]]
        return []

    def shape_col(self, tool):
        return inksvg.solid_col(COLORS[self.color_i][1], "line") if tool == "arrow" else self.col

    def lines_to_arrays(self, lines, tool=None):
        r4 = self.shape_r4()
        if tool == "arrow":  # 輪郭の線は、角を丸めるだけ
            r4 = max(2, int(r4 * 0.4))
        out = []
        top, bot = self.top, self.SH - 1
        for line in lines:
            a = array("h")
            for x, y in line:
                a.extend((int(x), int(min(bot, max(top, y))), r4))
            out.append(a)
        return out

    def draw_preview(self, arrays, col=0):
        """前の下書きを戻し、新しい下書きを描く。描いた範囲を返す。"""
        box = None
        for a in arrays:
            b = self.draw_st(a if isinstance(a, tuple) else (col, a), 4, True)
            if b[2] and b[3]:
                box = b if box is None else (min(box[0], b[0]), min(box[1], b[1]),
                                             max(box[0] + box[2], b[0] + b[2]) - min(box[0], b[0]),
                                             max(box[1] + box[3], b[1] + b[3]) - min(box[1], b[1]))
        return box

    def undo_preview(self, box):
        if box:
            sheet.snap_restore(box[0], box[1], box[2], box[3], 4)

    def shape_begin(self, x, y):
        if self.tool == "select":
            self.sel_begin(x, y)
            self.shape = {"tool": "select"}
            return
        if self.tool == "poly":
            self.poly_tap(x, y)
            self.shape = {"tool": "poly"}
            return
        _lcd.snap_save()
        self.shape = {"tool": self.tool, "x0": x, "y0": y, "x1": x, "y1": y, "box": None, "t": 0}
        if self.tool == "stamp":
            self.shape_preview(force=True)

    def shape_move(self, x, y):
        sh = self.shape
        if sh is not None and sh["tool"] == "select":
            self.sel_move(x, y)
            return
        if sh is None or sh["tool"] == "poly":
            return
        sh["x1"], sh["y1"] = x, y
        self.shape_preview()

    def shape_preview(self, force=False):
        sh = self.shape
        now = time.ticks_ms()
        if not force and time.ticks_diff(now, sh["t"]) < 70:
            return
        sh["t"] = now
        self.undo_preview(sh["box"])
        sh["box"] = self.draw_preview(self.lines_to_arrays(
            self.shape_lines(sh["tool"], sh["x0"], sh["y0"], sh["x1"], sh["y1"]), sh["tool"]), self.shape_col(sh["tool"]))

    def shape_end(self):
        sh, self.shape = self.shape, None
        if sh is not None and sh["tool"] == "select":
            self.sel_end()
            return
        if sh is None or sh["tool"] == "poly":
            return
        self.undo_preview(sh["box"])
        _lcd.snap_free()
        dx, dy = sh["x1"] - sh["x0"], sh["y1"] - sh["y0"]
        if sh["tool"] != "stamp" and dx * dx + dy * dy < (self.dpmm * 1.5) ** 2:
            self.flush()  # ほとんど動かしていない（触っただけ）なら描かない
            return
        self.commit_arrays(self.lines_to_arrays(self.shape_lines(sh["tool"], sh["x0"], sh["y0"], sh["x1"], sh["y1"]), sh["tool"]),
                           self.shape_col(sh["tool"]))

    def commit_arrays(self, arrays, col=None):
        sts = []
        for a in arrays:
            st = (self.col if col is None else col, a)
            self.draw_st(st, 3)
            self.page.append(st)
            sts.append(st)
        if sts:
            self.undo.append(("add", sts))
        self.flush()

    # 多角形: 触るたびに頂点を足す。最初の頂点の近く（4 mm）を触ると閉じて確定。ほかの道具・ボタンを押すと、開いたまま確定

    def poly_tap(self, x, y):
        if self.poly:
            fx, fy = self.poly[0]
            if len(self.poly) >= 3 and (x - fx) ** 2 + (y - fy) ** 2 < (4 * self.dpmm) ** 2:
                self.poly.append((fx, fy))
                self.poly_commit()
                return
        else:
            _lcd.snap_save()
        self.poly.append((x, y))
        self.undo_preview(self.poly_box)
        lines = [self.poly] if len(self.poly) > 1 else [[self.poly[0]]]
        arrays = self.lines_to_arrays(lines)
        self.poly_box = self.draw_preview(arrays, self.col)
        # 最初の頂点に小さな丸（閉じる所の目印）
        fx, fy = self.poly[0]
        mark = self.lines_to_arrays([_circle_pts(fx, fy, 4 * self.dpmm, 4 * self.dpmm, 24)])
        b = self.draw_preview(mark) if len(self.poly) >= 2 else None
        if b and self.poly_box:
            x0, y0 = min(b[0], self.poly_box[0]), min(b[1], self.poly_box[1])
            x1 = max(b[0] + b[2], self.poly_box[0] + self.poly_box[2])
            y1 = max(b[1] + b[3], self.poly_box[1] + self.poly_box[3])
            self.poly_box = (x0, y0, x1 - x0, y1 - y0)
        self.flush()

    def poly_commit(self):
        if not self.poly:
            return
        pts, self.poly = self.poly, []
        self.undo_preview(self.poly_box)
        self.poly_box = None
        _lcd.snap_free()
        if len(pts) >= 2:
            self.commit_arrays(self.lines_to_arrays([pts]))
        else:
            self.flush()

    def poly_cancel(self):
        self.poly = []
        self.undo_preview(self.poly_box)
        self.poly_box = None
        _lcd.snap_free()
        self.flush()

    # --- 選択（線や図形を選んで、動かす・拡大縮小・回転・削除）
    #
    # 選択の道具で、線を触るとその線を、何も無い所から囲むようになぞると、囲んだ線（点の 6 割以上が中）を選ぶ。
    # 選ぶと点線の枠と、右下に拡大縮小の四角、上に回転の丸を出す。枠の中をなぞると移動、四角で拡大縮小、丸で回転。
    # 枠の外を触ると選ぶのをやめる。上の帯の「消」が「削除」になる。
    # 動かしている間は、選んだ線を除いて描き直した画面を控え（snap slot 0）にして、下書きを A2 で出す。

    def sel_handles(self, box):
        x0, y0, x1, y1 = box
        hr = 4 * self.dpmm
        return {"scale": (x1, y1), "rotate": ((x0 + x1) / 2, max(self.top + hr, y0 - 9 * self.dpmm))}, hr

    def sel_bbox(self, idx):
        x0 = y0 = 1 << 20
        x1 = y1 = -1
        for i in idx:
            if inksvg.is_part(self.page.strokes[i][0]):
                continue
            a, b, c, d = bbox(self.page.strokes[i][1])
            x0, y0, x1, y1 = min(x0, a), min(y0, b), max(x1, c), max(y1, d)
        m = int(2 * self.dpmm)
        return (x0 - m, y0 - m, x1 + m, y1 + m)

    def sel_draw_frame(self, box):
        """点線の枠と取っ手を描く（A2）。描いた範囲を返す。"""
        x0, y0, x1, y1 = [int(v) for v in box]
        th = max(2, int(self.dpmm * 0.3))
        dash = int(2 * self.dpmm)
        x = x0
        while x < x1:
            sheet.ink_fill(x, y0, min(dash, x1 - x), th, BLACK, 4)
            sheet.ink_fill(x, y1 - th, min(dash, x1 - x), th, BLACK, 4)
            x += dash * 2
        y = y0
        while y < y1:
            sheet.ink_fill(x0, y, th, min(dash, y1 - y), BLACK, 4)
            sheet.ink_fill(x1 - th, y, th, min(dash, y1 - y), BLACK, 4)
            y += dash * 2
        hs, hr = self.sel_handles(box)
        if self.sel_locked():
            # ロック中は取っ手を出さず、左上に錠の印
            lx, ly = x0 + int(3 * self.dpmm), y0 - int(1 * self.dpmm)
            sheet.ink_fill(int(lx - hr * 0.6), int(ly - hr * 0.2), int(hr * 1.2), int(hr), BLACK, 4)
            loop = self.lines_to_arrays([_circle_pts(lx, ly - hr * 0.2, hr * 0.4, hr * 0.5, 20)[10:]])
            for a in loop:
                sheet.ink(a, BLACK, 4)
            pad = int(hr + th * 2)
            return (x0 - pad, int(ly - hr) - pad, x1 - x0 + 2 * pad, y1 - int(ly - hr) + 2 * pad)
        sx, sy = hs["scale"]
        sheet.ink_fill(int(sx - hr), int(sy - hr), int(2 * hr), int(2 * hr), BLACK, 4)
        sheet.ink_fill(int(sx - hr + th * 2), int(sy - hr + th * 2), int(2 * hr - th * 4), int(2 * hr - th * 4), WHITE, 4)
        rx, ry = hs["rotate"]
        ring = self.lines_to_arrays([_circle_pts(rx, ry, hr * 0.8, hr * 0.8, 24)])
        for a in ring:
            sheet.ink(a, BLACK, 4)
        sheet.ink(array("h", [int(rx), int(ry), int(hr * 0.8 * 4), int(rx), int(y0), 4]), BLACK, 4)
        sheet.ink(array("h", [int(rx), int(ry), int(hr * 0.5 * 4)]), BLACK, 4)
        pad = int(hr + th * 2)
        top = min(y0, int(ry - hr)) - pad
        return (x0 - pad, top, x1 - x0 + 2 * pad + int(hr), y1 + int(hr) + 2 * pad - top)

    def sel_show(self, idx):
        """idx の線を選んだ状態にする（枠を出す）。"""
        if not idx:
            self.sel = None
            return
        _lcd.snap_save()
        box = self.sel_bbox(idx)
        self.sel = {"idx": idx, "box": box, "drawn": None}
        self.sel["drawn"] = self.sel_draw_frame(box)
        self.bar_now()
        self.flush()

    def sel_clear(self):
        if not self.sel:
            return
        d = self.sel["drawn"]
        self.sel = self._form = self._marks = None
        if d:
            sheet.snap_restore(d[0], d[1], d[2], d[3], 2)
        _lcd.snap_free()
        self.bar_now()
        self.flush()

    def sel_pick(self, x, y):
        """(x, y) にある線の番号（上に描いたものから）。無ければ None。"""
        rr = int(2.5 * self.dpmm)
        for i in range(len(self.page.strokes) - 1, -1, -1):
            col, pts = self.page.strokes[i]
            if inksvg.is_item(col) or inksvg.hidden(col) or self.kept(i):
                continue
            bx0, by0, bx1, by1 = bbox(pts)
            if bx0 - rr <= x <= bx1 + rr and by0 - rr <= y <= by1 + rr and stroke_hit(pts, x, y, rr):
                return i
        return None

    def item_pick(self, x, y):
        """(x, y) が枠の中にある、文字か画像の番号（上にあるものから）。無ければ None"""
        for i in range(len(self.page.strokes) - 1, -1, -1):
            col, pts = self.page.strokes[i]
            if inksvg.is_item(col) and not inksvg.hidden(col) and not self.kept(i):
                x0, y0, x1, y1 = inksvg.item_box(pts)
                if x0 <= x <= x1 and y0 <= y <= y1:
                    return i
        return None

    def sel_begin(self, x, y, mode=None):
        sel = self.sel
        self.drag = None
        if sel:
            hs, hr = self.sel_handles(sel["box"])
            for k, (hx, hy) in hs.items() if mode is None else ():
                if (x - hx) ** 2 + (y - hy) ** 2 <= (hr * 1.6) ** 2:
                    mode = k
            x0, y0, x1, y1 = sel["box"]
            if mode is None and x0 <= x <= x1 and y0 <= y <= y1:
                mode = "move"
            if mode and self.sel_locked():
                self.drag = {"mode": "picked"}  # ロック中は選ぶだけ（動かせない）
                return
            if mode:
                # 選んだ線を消した画面を控えにする
                sheet.snap_restore(*sel["drawn"], 4)
                old = [self.page.strokes[i] for i in sel["idx"]]
                keep = self.page.strokes
                self.page.strokes = [st for j, st in enumerate(keep) if j not in sel["idx"]]
                bx = self.sel_bbox_of(old)
                self.repaint(bx[0], bx[1], bx[2], bx[3], 4)
                self.page.strokes = keep
                _lcd.snap_save()
                self.drag = {"mode": mode, "x0": x, "y0": y, "x": x, "y": y, "t": 0, "box": None, "old": old}
                return
            self.sel_clear()
        i = self.sel_pick(x, y)
        if i is not None:
            self.sel_show(self.with_groups([i]))
            self.drag = {"mode": "picked"}
            return
        # 何も無い所: 囲んで選ぶ
        _lcd.snap_save()
        self.drag = {"mode": "lasso", "pts": [(x, y)], "box": None, "t": 0}

    def sel_bbox_of(self, sts):
        x0 = y0 = 1 << 20
        x1 = y1 = -1
        for col, pts in sts:
            if inksvg.is_part(col):
                continue
            a, b, c, d = bbox(pts)
            x0, y0, x1, y1 = min(x0, a), min(y0, b), max(x1, c), max(y1, d)
        return x0 - 4, y0 - 4, x1 + 4, y1 + 4

    def sel_xform(self, d):
        """ドラッグ d での変換。(cx, cy, 拡大率, 回転（ラジアン）, dx, dy)。"""
        import math

        x0, y0, x1, y1 = self.sel["box"]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if d["mode"] == "move":
            return cx, cy, 1.0, 0.0, d["x"] - d["x0"], d["y"] - d["y0"]
        if d["mode"] == "scale":
            a = math.sqrt((d["x0"] - cx) ** 2 + (d["y0"] - cy) ** 2)
            b = math.sqrt((d["x"] - cx) ** 2 + (d["y"] - cy) ** 2)
            return cx, cy, max(0.1, min(10.0, b / a if a else 1.0)), 0.0, 0, 0
        ang = math.atan2(d["y"] - cy, d["x"] - cx) - math.atan2(d["y0"] - cy, d["x0"] - cx)
        step = math.pi / 2
        snap = round(ang / step) * step
        if abs(ang - snap) < math.radians(3):  # 0・90・180 度の近くはぴったりに
            ang = snap
        return cx, cy, 1.0, ang, 0, 0

    def xform_pts(self, pts, xf):
        import math

        cx, cy, sc, ang, dx, dy = xf
        ca, sa = math.cos(ang), math.sin(ang)
        out = array("h", pts)
        top, bot = self.top, self.SH - 1
        for k in range(0, len(pts), 3):
            px, py = (pts[k] - cx) * sc, (pts[k + 1] - cy) * sc
            out[k] = int(cx + px * ca - py * sa + dx)
            out[k + 1] = int(min(bot, max(top, cy + px * sa + py * ca + dy)))
            if sc != 1.0:
                out[k + 2] = max(2, min(32000, int(pts[k + 2] * sc)))
        return out

    def xform_st(self, st, xf):
        """線・文字・画像 1 つを動かす。文字と画像は回せないので、真ん中の位置だけを回す"""
        col, pts = st
        if inksvg.is_part(col):
            return st
        if not inksvg.is_item(col):
            return col, self.xform_pts(pts, xf)
        import math

        cx, cy, sc, ang, dx, dy = xf
        x0, y0, x1, y1 = inksvg.item_box(pts)
        mx, my = ((x0 + x1) / 2 - cx) * sc, ((y0 + y1) / 2 - cy) * sc
        ca, sa = math.cos(ang), math.sin(ang)
        w, h = max(4, round((x1 - x0) * sc)), max(4, round((y1 - y0) * sc))
        if ang == 0 and sc == 1.0:
            nx, ny = x0 + int(dx), y0 + int(dy)
        else:
            nx, ny = round(cx + mx * ca - my * sa + dx - w / 2), round(cy + mx * sa + my * ca + dy - h / 2)
        nx = max(-w + 8, min(self.SW - 8, nx))  # 全部は紙の外に出さない
        ny = max(self.top - h + 8, min(self.SH - 8, ny))
        r4 = max(4, min(32000, int(pts[2] * sc)))
        return col, array("h", [nx, ny, r4, nx + w, ny, r4, nx + w, ny + h, r4, nx, ny + h, r4])

    def sel_move(self, x, y):
        d = self.drag
        if not d or d["mode"] == "picked":
            return
        if d["mode"] == "part":
            if (x - d["x"]) ** 2 + (y - d["y"]) ** 2 > (2.5 * self.dpmm) ** 2:
                self.sel_show([i for i, st in enumerate(self.page.strokes) if grp(st[0]) == d["g"]])
                self.sel_begin(d["x"], d["y"], "move")
            return
        now = time.ticks_ms()
        if d["mode"] == "lasso":
            d["pts"].append((x, y))
            if time.ticks_diff(now, d["t"]) < 70:
                return
            d["t"] = now
            self.undo_preview(d["box"])
            d["box"] = self.draw_preview(self.lines_to_arrays([d["pts"]]))
            self.flush()
            return
        d["x"], d["y"] = x, y
        if time.ticks_diff(now, d["t"]) < 100:
            return
        d["t"] = now
        xf = self.sel_xform(d)
        self.undo_preview(d["box"])
        if INK2:
            sheet.ink_clip(0, self.top, self.SW, self.SH - self.top)
        d["box"] = self.draw_preview([self.xform_st(st, xf) for st in d["old"]])
        if INK2:
            sheet.ink_clip()
        self.flush()

    def sel_end(self):
        d, self.drag = self.drag, None
        if not d or d["mode"] == "picked":
            return
        if d["mode"] == "lasso":
            self.undo_preview(d["box"])
            _lcd.snap_free()
            poly = d["pts"]
            idx = []
            if len(poly) >= 3:
                for i, (_c, pts) in enumerate(self.page.strokes):
                    n = 0 if inksvg.hidden(_c) or self.kept(i) else len(pts) // 3
                    inside = sum(1 for k in range(n) if point_in_poly(pts[k * 3], pts[k * 3 + 1], poly))
                    if n and inside * 10 >= n * 6:
                        idx.append(i)
            self.flush()
            xs, ys = [p[0] for p in poly], [p[1] for p in poly]
            if not idx and max(max(xs) - min(xs), max(ys) - min(ys)) < 2.5 * self.dpmm:  # 触っただけ
                i = self.item_pick(*poly[0])
                idx = [] if i is None else [i]
            self.sel_show(self.with_groups(idx))
            return
        xf = self.sel_xform(d)
        self.undo_preview(d["box"])
        _lcd.snap_free()
        changed = []
        for i, st in zip(self.sel["idx"], d["old"]):
            changed.append((i, st[1]))
            self.page.strokes[i] = self.xform_st(st, xf)
        self.repaint(*(self.sel_bbox_of([self.page.strokes[i] for i in self.sel["idx"]]) + (3,)))  # 重なりの順に描き直す
        if xf[2:] != (1.0, 0.0, 0, 0):
            self.page.rewrite()
            self.undo.append(("edit", changed))
        self.flush()
        if self.marks() and any(is_image(self.page.strokes[i][0]) for i in self.sel["idx"]) and self.band_grow():
            return
        self.sel_show(self.sel["idx"])

    def sel_delete(self):
        sel = self.sel
        if not sel or self.sel_locked():
            return
        self.sel_clear()
        self.sel_delete_now(sel["idx"])

    def sel_delete_now(self, idx):
        self.sel = None
        idx = sorted(idx)
        removed = [(i, self.page.strokes[i]) for i in idx]
        for i in reversed(idx):
            del self.page.strokes[i]
        self.page.rewrite()
        self.undo.append(("del", removed))
        self.repaint_strokes([st for _i, st in removed])
        self.parts_refresh()

    # --- 選んだ線の操作（グループ・ロック・複製・別のページへ）

    def sel_locked(self):
        return bool(self.sel) and any(is_locked(self.page.strokes[i][0]) for i in self.sel["idx"])

    def with_groups(self, idx):
        """idx に、同じグループの線を足す（グループは丸ごと選ぶ）。"""
        gs = {grp(self.page.strokes[i][0]) for i in idx} - {0}
        out = set(idx)
        if gs:
            for j, (col, _p) in enumerate(self.page.strokes):
                if grp(col) in gs:
                    out.add(j)
        return sorted(out)

    def set_cols(self, fn):
        """選んだ線の色の欄を fn(col) に変える（戻せる）。"""
        old = []
        for i in self.sel["idx"]:
            col, pts = self.page.strokes[i]
            if inksvg.is_part(col):
                continue
            old.append((i, col))
            self.page.strokes[i] = (fn(col), pts)
        self.page.rewrite()
        self.undo.append(("cols", old))

    def sel_menu(self):
        sel = self.sel
        idx = sel["idx"]
        cols = [self.page.strokes[i][0] for i in idx]
        gs = {grp(c) for c in cols}
        grouped = len(gs) == 1 and 0 not in gs
        locked = self.sel_locked()
        items = []
        part = any(inksvg.is_part(c) for c in cols)
        if part and grouped:
            items.append(("plain", "部品をやめて、ふつうの線と文字にする"))
        elif not part and (len(idx) > 1 or grouped):  # 部品は、ほかのものと 1 つのグループにはできない
            items.append(("ungroup", "グループを解く") if grouped else ("group", "グループにする"))
        items.append(("unlock", "ロックを解く") if locked else ("lock", "ロックする（選ぶだけにする）"))
        if INK2 and not locked:
            items.append(("color", "色を変える"))
        photo = [i for i in idx if self.is_photo(cols[idx.index(i)])]
        if len(photo) == 1 and not self.zoom:
            items.insert(0, ("zoom", "画像を全画面で出す（書き込む）"))
        items.append(("copy", "コピー"))
        if not locked:
            items.append(("cut", "切り取り"))
        items.append(("close", "閉じる"))
        key = self.pick_menu(items)
        _lcd.snap_free()
        self.sel = None
        self.draw_all()
        if key in (None, "close"):
            self.sel_show(idx)
            return
        if key == "zoom":
            self.zoom_open(photo[0])
            return
        if key == "group":
            gid = self.new_group()
            self.sel = {"idx": idx}
            self.set_cols(lambda c: (c & ~C_GROUP) | (gid << 4))
        elif key == "ungroup":
            self.sel = {"idx": idx}
            self.set_cols(lambda c: c & ~C_GROUP)
        elif key == "plain":
            old = self.page.strokes
            self.page.strokes = [st if i not in idx else (st[0] & ~C_GROUP, st[1]) for i, st in enumerate(old)
                                 if i not in idx or not inksvg.hidden(st[0])]  # 動きと、隠れているものは消える
            self.page.rewrite()
            self.undo.append(("all", old))
            self.parts_refresh()
            idx = [i for i, st in enumerate(self.page.strokes) if any(st[1] is old[k][1] for k in idx)]
        elif key == "lock":
            self.sel = {"idx": idx}
            self.set_cols(lambda c: c | C_LOCK)
        elif key == "unlock":
            self.sel = {"idx": idx}
            self.set_cols(lambda c: c & ~C_LOCK)
        elif key == "color":
            c = self.pick_menu([(v, k) for k, v in COLORS])
            self.draw_all()
            if c:
                self.set_cols(lambda k: inksvg.recolor(k, c))
                self.repaint_strokes([self.page.strokes[i] for i in idx])
        elif key == "copy":
            self.clip_put(idx)
            self.sel_show(idx)
            return
        elif key == "cut":
            self.clip_put(idx)
            self.sel = {"idx": idx, "drawn": None}
            self.sel_delete_now(idx)
            return
        self.sel = None
        self.sel_show(idx)

    def pick_menu(self, items):
        """真ん中に項目の箱を出し、選んだ項目の鍵を返す（箱の外なら None）。"""
        lcd = M5.Lcd
        x, w, ih = 60, self.W - 120, 84
        y0 = self.BAR + 20
        lcd.startWrite()
        lcd.fillRect(x - 4, y0 - 4, w + 8, ih * len(items) + 8, BLACK)
        lcd.fillRect(x, y0, w, ih * len(items), WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK, WHITE)
        for i, (_k, label) in enumerate(items):
            yy = y0 + i * ih
            if i:
                lcd.fillRect(x + 12, yy, w - 24, 2, BLACK)
            lcd.drawString(label, x + 24, yy + (ih - 24) // 2)
        lcd.endWrite()
        t = self.wait_tap()
        if t is None:
            return None
        tx, ty = t
        if not (x <= tx < x + w and y0 <= ty < y0 + ih * len(items)):
            return None
        return items[(ty - y0) // ih][0]

    # --- 部品（触ると動くもの。parts.py）

    def parts_all(self, sts=None):
        """線の並び sts（無ければこのページ）の、動かせる部品 [(グループの番号, 動きのある番号, parts.load の結果), ...]"""
        sts = self.page.strokes if sts is None else sts
        out = {}
        for i, (col, _p) in enumerate(sts):
            if inksvg.is_part(col):
                p = parts.load(inksvg.part_json(col))
                if p:
                    out[grp(col)] = (grp(col), i, p)
        live = set(grp(c) for c, _p in sts if not inksvg.is_part(c)) if out else ()
        return [out[g] for g in sorted(out) if g in live]

    def form(self):
        """部品のあるページなら (手書き欄の四角の並び, 触れる部品の [(グループの番号, 四角), ...])、無ければ None。
        部品のあるページは、部品を触ることと、手書き欄に書くことだけができる（直すのは PC で）。段のあるページは別（marks）"""
        if self.marks():
            return None
        sts = self.page.strokes
        f = self._form
        if f and f[0] is sts and f[1] == len(sts):
            return f[2]
        r = None
        if any(inksvg.is_part(c) for c, _p in sts):
            ps = dict((p[0], p[2]) for p in self.parts_all())
            areas, own = [], {}
            for col, pts in sts:
                g = grp(col)
                if g not in ps or inksvg.is_part(col) or inksvg.hidden(col):
                    continue
                if inksvg.el_id(col) == "area":
                    areas.append(extent(pts))
                    ps[g] = {}  # 手書き欄のある部品は、触っても動かない
                own.setdefault(g, []).append((col, pts))
            live = self.live_blocks(ps)
            r = areas, [(g, self.sel_bbox_of(own[g])) for g in sorted(own) if ps[g].get("tap") or g in live]
        self._form = [sts, len(sts), r]
        return r

    def program(self):
        """このページのプログラム（Python）。無ければ空。読めなければ blockrun.Trouble"""
        if self._prog is None or self._prog[0] is not self.page:
            self._prog = self.page, self.load_code(self.pages[self.cur])
        if self._prog[1] is None:
            raise blockrun.Trouble("プログラムを読めません")
        return self._prog[1]

    def live_blocks(self, ps):
        """ps（{グループの番号: 部品}）のうち、プログラムに「押されたとき」のある部品の番号。
        プログラムがおかしければ、触ったときに訳を出せるように、名前のある部品を全部返す"""
        gs = [g for g in sorted(ps) if ps[g].get("v") == 3]
        if not gs:
            return ()
        try:
            run = Blocks(self.program(), [ps[g] for g in gs], self)
            return [g for i, g in enumerate(gs) if run.handlers(i)]
        except blockrun.Trouble as e:
            print("inknote: program", e)
            return [g for g in gs if ps[g].get("name")]

    def area_at(self, x, y):
        for a in self.form()[0]:
            if a[0] <= x <= a[2] and a[1] <= y <= a[3]:
                return a
        return None

    def part_at(self, x, y, pad=2.5):
        """(x, y) にある、触れる部品のグループの番号。無ければ 0。pad は、外側も当たりにする幅（mm。指は太いので）"""
        form = self.form()
        for m in (0, pad * self.dpmm) if form else ():
            for g, b in reversed(form[1]):
                if b[0] - m <= x <= b[2] + m and b[1] - m <= y <= b[3] + m:
                    return g
        return 0

    def form_step(self, stroke, x, y, er, pressure):
        """部品のあるページで、ペンか指が (x, y) にある。手書き欄の中なら書き（消し）、ほかで軽く触って離せば部品が動く。
        stroke は書いている線か、["idle", 始まりの x, y, 時刻, 動いたか]"""
        idle = stroke is None or stroke[0] == "idle"
        if stroke is None:
            stroke = ["idle", x, y, time.ticks_ms(), not self.part_at(x, y, 0) and self.area_at(x, y) is not None]
        elif idle and (x - stroke[1]) ** 2 + (y - stroke[2]) ** 2 > (3 * self.dpmm) ** 2:
            stroke[4] = True
        a = self.area_at(x, y)
        if idle:
            if not stroke[4] or a is None:
                return stroke
            stroke = [1 if er else 0, array("h"), er, {}, a]
        if not stroke[2]:
            x0, y0, x1, y1 = stroke[4]
            if not (x0 <= x <= x1 and y0 <= y <= y1):  # 欄の外へ出た: 縁までの線にして終わる
                pts = stroke[1]
                px, py = pts[-3], pts[-2]
                t = 1.0
                for v, w, lo, hi in ((px, x, x0, x1), (py, y, y0, y1)):
                    if w < lo:
                        t = min(t, (lo - v) / (w - v))
                    elif w > hi:
                        t = min(t, (hi - v) / (w - v))
                self.add_point(stroke, int(px + (x - px) * t), int(py + (y - py) * t), pressure)
                self.end_stroke(stroke)
                return ["idle", x, y, 0, True]
        self.add_point(stroke, x, y, pressure)
        return stroke

    def now(self):
        """(年, 月, 日, 時, 分)。Kindle の時間帯"""
        tmp = "/tmp/inknote-date"
        os.system("date '+%%Y %%m %%d %%H %%M' >%s 2>/dev/null" % tmp)
        try:
            with open(tmp) as f:
                v = [int(x) for x in f.read().split()]
        except (OSError, ValueError):
            v = []
        return v if len(v) == 5 else time.localtime()[:5]

    def refreshed(self, old, now):
        """部品の値から、見せる・隠すと文字を計算し直した線の並び"""
        ps = self.parts_all(old)
        new = list(old)
        view = {p[0]: v for p, v in zip(ps, parts.views([p[2] for p in ps], now)) if v}
        for g, _i, p in ps:
            if p["v"] == 3:
                view[g] = {"mark": p.get("value", 0) not in (0, "")}, {"v": blockrun.text_of(p), "label": blockrun.label_of(p)}, blockrun.color_of(p), p.get("align")
        for i, (col, pts) in enumerate(old if view else ()):
            v = view.get(grp(col))
            k = v and inksvg.el_id(col)
            if not k:
                continue
            if k in v[0]:
                col = inksvg.with_shown(col, v[0][k])
            if k in v[1]:
                col, pts = inksvg.with_text((col, pts), v[1][k], *v[3:])
                if len(v) > 2 and v[2] and inksvg.color_of(col) != v[2]:
                    col = inksvg.recolor(col, v[2])
            if (col, pts) != old[i]:
                new[i] = (col, pts)
        return new

    def with_values(self, sts, ps, vs):
        """部品 ps（parts_all）の値を vs（{番目: {鍵: 値}}）にする（sts を書き換える）"""
        for k, v in vs.items():
            if v.get("tint") and "color" not in ps[k][2]:  # 初めて色を付ける: 元の色を覚える
                for name in ("v", "label"):
                    for col, _p in sts:
                        if "color" not in v and grp(col) == ps[k][0] and inksvg.el_id(col) == name:
                            v["color"] = inksvg.color_of(col)
            col, pts = sts[ps[k][1]]
            sts[ps[k][1]] = (inksvg.with_json(col, parts.with_values(inksvg.part_json(col), v)), pts)

    def set_strokes(self, new):
        """線の並びを new にし、変わった所を描き直す。変わったら True"""
        old = self.page.strokes
        if new == old:
            return False
        self.page.strokes = new
        self.page.rewrite()
        self.repaint_changed(old)
        return True

    def parts_refresh(self):
        self.set_strokes(self.refreshed(self.page.strokes, self.now))

    def repaint_changed(self, old):
        """old から変わったものの所を描き直す"""
        keep = set(id(st) for st in old) & set(id(st) for st in self.page.strokes)
        todo = [st for sts in (old, self.page.strokes) for st in sts if id(st) not in keep and not inksvg.hidden(st[0])]
        for some in [todo] if len(todo) > 8 else [[st] for st in todo]:  # たくさんなら、まとめて 1 回で
            x0, y0, x1, y1 = self.sel_bbox_of(some)
            self.repaint(x0, y0, x1, y1, 2)
        self.flush()

    def part_tap(self, g):
        """部品 g を触った"""
        self.poly_commit()
        self.sel_clear()
        ps = self.parts_all()
        k = [p[0] for p in ps].index(g)
        self.asked = False
        at = []

        def now():
            at[:] = at or [self.now()]  # 触っている間は同じ時刻にする
            return at[0]

        old = self.page.strokes
        new = after = None
        try:
            if ps[k][2]["v"] == 3:
                new, after = self.blocks_tap(ps, k, now)
                r = None
            else:
                r = parts.tap([p[2] for p in ps], k, self, now)
            if r:
                new = list(old)
                self.with_values(new, ps, r[0])
                new = self.refreshed(new, now)
                if r[1]:
                    after = self.next_strokes(new, now)
        except (parts.Bad, blockrun.Trouble) as e:
            print("inknote: part", e)
            self.message("この部品は動かせませんでした。\n%s" % e)
            self.asked = True
            new = None
        if self.asked:
            self.draw_all()  # 聞いた箱を消す
        if new is None:
            return
        if self.set_strokes(new):
            self.undo.append(("all", old))
            self.tapped = time.ticks_ms()
        if after is not None:
            self.add_next(after)

    def blocks_tap(self, ps, k, now):
        """v 3 の部品 ps[k] を押した後の (このページの線の並び, 次のページの線の並び)。無いものは None"""
        ps3 = [p for p in ps if p[2]["v"] == 3]
        was = self.banded(self.page.strokes, ps3)
        out = [None, None]
        code = self.program()
        r = Blocks(code, was, self, self.before(Book(self), self.cur, code) if self.marks() else None).tap(ps3.index(ps[k]))
        for i, vs in enumerate(r or ()):
            if vs:
                out[i] = list(self.page.strokes)
                self.with_values(out[i], ps3, parts.changes(was, vs))
                out[i] = self.refreshed(out[i], now)
        if out[1]:
            if self.single:
                raise blockrun.Trouble("1 ページだけ開いているので、次のページを作れません")
            out[1] = self.to_copy(out[1])
        return out

    def to_copy(self, sts):
        """次のページに写すもの（部品とロックしたもの）"""
        gs = set(grp(c) for c, _p in sts if inksvg.is_part(c))
        return [st for st in sts if is_locked(st[0]) or grp(st[0]) in gs]

    def next_strokes(self, sts, now):
        """次のページの線の並び。写すのは部品とロックしたものだけで、部品は next を動かした後の値にする"""
        if self.single:
            raise parts.Bad("1 ページだけ開いている")
        ps = self.parts_all(sts)
        new = list(sts)
        self.with_values(new, ps, parts.next_values([p[2] for p in ps], now))
        return self.refreshed(self.to_copy(new), now)

    def add_next(self, sts):
        """すぐ後ろに、大きさ・紙・敷いた画像・プログラムが同じで、線が sts のページを足して開く"""
        name = self.pages[self.cur]
        new = "%03d" % (page_key(name)[0] + 1) if self.cur == len(self.pages) - 1 else after(name, self.pages)
        self.leave_page()  # いまのページの SVG を書く。それを元にする
        self.want = True
        try:
            self.make_page(name, new, sts)
            self.save_info()
        except (OSError, MemoryError, ValueError) as e:
            print("inknote: next page", repr(e))
            self.drop_page(new)
            self.message("次のページを作れませんでした。")
            self.draw_all()
            return
        self.pages.insert(self.cur + 1, new)
        self.open_page(self.cur + 1)

    def make_page(self, name, new, sts):
        """ページ name と大きさ・紙・敷いた画像・プログラムが同じで、線が sts のページ new を書く（開かない）"""
        g = self.geom()
        raw = inksvg.load(self.file(name, "svg"))
        pg = Page(self.file(new, "ink"), self.SW, self.SH)
        pg.strokes = sts
        pg.rewrite()
        if exists(self.file(name, "bg.jpg")):
            copy_file(self.file(name, "bg.jpg"), self.file(new, "bg.jpg"))
        self.info[new] = dict((k, v) for k, v in (self.info.get(name) or {}).items() if k in ("paper", "w", "h"))
        self.info[new].setdefault("paper", self.paper)
        if raw is None:
            self.xdirty.add(new)
            return
        path = self.file(new, "svg")
        inksvg.save(path, inksvg.update_page(inksvg.only_known(raw, g), sts, g))
        os.rename(sd_path(path + ".new"), sd_path(path))
        self.set_info(new, inksvg.load(path), sts)

    def box(self, text, rows, now=None, y0=None):
        """y0（論理座標）に置く（無ければ真ん中に）。文と、ボタンの並び rows（[[(名前, 鍵), ...], ...]）の箱を出し、押したボタンの鍵を返す（箱の外は、待ち続ける）"""
        from launcher import gfx

        lcd = M5.Lcd
        self.asked = True
        lcd.setFont(lcd.FONTS.EFontJA24)
        w, bh = min(560, self.W - 80), 84
        lines = gfx.wrap(text, w - 48)[:8]
        h = 32 + 36 * len(lines) + (60 if now is not None else 0) + 16 + bh * len(rows) + 16
        x, y0 = (self.W - w) // 2, (self.H - h) // 2 if y0 is None else min(y0, self.H - h - 8)
        lcd.startWrite()
        lcd.fillRect(x - 4, y0 - 4, w + 8, h + 8, BLACK)
        lcd.fillRect(x, y0, w, h, WHITE)
        lcd.setTextColor(BLACK, WHITE)
        y = y0 + 32
        for t in lines:
            lcd.drawString(t, x + 24, y)
            y += 36
        if now is not None:
            lcd.drawCenterString(now or "0", self.W // 2, y + 12)
            lcd.fillRect(x + 24, y + 48, w - 48, 2, BLACK)
            y += 60
        y += 16
        cells = []
        for row in rows:
            cw = (w - 32) // len(row)
            for i, (name, key) in enumerate(row):
                cx = x + 16 + cw * i
                lcd.fillRect(cx + 4, y + 4, cw - 8, bh - 8, BLACK)
                lcd.fillRect(cx + 6, y + 6, cw - 12, bh - 12, WHITE)
                lcd.drawCenterString(name, cx + cw // 2, y + (bh - 24) // 2)
                cells.append((cx, y, cw, bh, key))
            y += bh
        lcd.endWrite()
        while True:
            tx, ty = self.wait_tap()
            for cx, cy, cw, ch, key in cells:
                if cx <= tx < cx + cw and cy <= ty < cy + ch:
                    return key

    def confirm(self, text):
        return self.box(text, [[("いいえ", False), ("はい", True)]])

    def pick(self, text, names):
        """names から 1 つ選んでもらう。やめたら None"""
        return self.box(text, [[(n, n)] for n in names] + [[("やめる", None)]])

    def ask(self, text, now):
        """数を入れてもらう。やめたら None。始めに押した数字は、今の値を置き換える"""
        s, fresh = parts.show(now), True
        rows = [[(c, c) for c in r] for r in ("789", "456", "123", "0.")] + [[("やめる", "no"), ("1 字消す", "del"), ("決める", "ok")]]
        rows[3].append(("−", "-"))
        while True:
            k = self.box(text, rows, s)
            if k == "no":
                return None
            if k == "ok":
                return s
            if k == "del":
                s = "" if fresh else s[:-1]
            elif k == "-":
                s = s[1:] if s[:1] == "-" else "-" + s
            else:
                s = "" if fresh else s
                if len(s) < 12 and not (k == "." and "." in s):
                    s += k
            fresh = False

    # --- クリップボード

    def clip_put(self, idx):
        """選んだ線をクリップボードに書く（前の中身は消える）。ロックは外し、グループはそのまま。"""
        sts = [(self.page.strokes[i][0] & ~C_LOCK, self.page.strokes[i][1]) for i in idx]
        with open(CLIP + ".new", "wb") as f:
            f.write(b"INK1" + bytes(array("h", [self.SW, self.SH])))
            for st in sts:
                f.write(Page._rec(st))
        os.rename(sd_path(CLIP + ".new"), sd_path(CLIP))
        mkdirs(CLIP_IMG)
        used = inksvg.items_used(sts)
        for n in os.listdir(sd_path(CLIP_IMG)):
            if n[4:] not in used:
                remove(CLIP_IMG + "/" + n)
        for n in used:
            src = blob_path(n)
            if src and not src.startswith(CLIP_IMG):
                copy_file(src, "%s/img-%s" % (CLIP_IMG, n))
        with open(CLIP_META, "w") as f:
            json.dump({"src": self.page.path, "n": len(sts)}, f)
        self.paste_n = 0

    def new_group(self, more=()):
        """使っていないグループの番号。ほかの端末で同時に作っても重ならないように、でたらめに選ぶ"""
        used = set([0] + [grp(c) for c, _p in self.page.strokes] + list(more))
        free = [g for g in range(1, 2048) if g not in used]
        return free[int.from_bytes(os.urandom(2), "big") % len(free)] if free else 2047

    def clip_has(self):
        try:
            return os.stat(sd_path(CLIP))[6] > 8
        except OSError:
            return False

    def clip_paste(self):
        """クリップボードの線をこのページに足して、足した線を選ぶ。写したのと同じページなら、貼るたびに 5 mm ずつずらす。
        グループの番号は、このページで使っていない番号に付け直す。"""
        clip = Page(CLIP, self.SW, self.SH)
        if not clip.strokes:
            return
        try:
            with open(CLIP_META) as f:
                src = json.load(f).get("src")
        except (OSError, ValueError):
            src = None
        self.paste_n = getattr(self, "paste_n", 0) + (1 if src == self.page.path else 0)
        off = int(5 * self.dpmm) * self.paste_n
        for n in inksvg.items_used(clip.strokes):
            src = blob_path(n)
            if src and src.startswith(CLIP_IMG):
                copy_file(src, "%s/img-%s" % (self.dir, n))
        remap = {}
        sts = []
        for col, pts in clip.strokes:
            g = grp(col)
            if g:
                if g not in remap:
                    remap[g] = self.new_group(remap.values())
                g = remap[g]
            new = self.xform_st((col, pts), (0, 0, 1.0, 0.0, off, off))[1] if off else pts
            st = ((col & (C_WHITE | C_LOOK)) | (g << 4), new)
            self.page.append(st)
            sts.append(st)
            self.draw_st(st, 3)
        self.undo.append(("add", sts))
        self.flush()
        self.parts_refresh()
        n = len(self.page.strokes)
        self.tool = "select"
        self.conf["tool"] = "select"
        save_conf(self.conf)
        self.sel_show(list(range(n - len(sts), n)))

    # --- 道具のパレット

    def palette(self):
        lcd = M5.Lcd
        x0, w = 24, self.W - 48
        y0 = self.BAR + 12
        per = (len(TOOLS) + 1) // 2  # 道具は 2 段
        cw, ch = (w - 24) // per, 72
        form = self.form()  # 部品のあるページでは、太さと色だけ
        rows_y = [y0 + 44 + (ch + 56) * i + (0 if form or not i else ch + 6) for i in ((0, 0, 0, 1) if form else (0, 1, 2, 3))[:4 if INK2 else 3]]
        h = rows_y[-1] + ch + 20 - y0
        sw = (w - 24) // len(STAMPS)
        while True:
            lcd.startWrite()
            lcd.fillRect(x0 - 4, y0 - 4, w + 8, h + 8, BLACK)
            lcd.fillRect(x0, y0, w, h, WHITE)
            lcd.setFont(lcd.FONTS.EFontJA24)
            lcd.setTextColor(BLACK, WHITE)
            lcd.drawString("太さ", x0 + 16, rows_y[1] - 34)
            if not form:
                lcd.drawString("道具", x0 + 16, y0 + 10)
                lcd.drawString("スタンプ", x0 + 16, rows_y[2] - 34)
            if INK2:
                lcd.drawString("色（Kindle では濃さで見せます）", x0 + 16, rows_y[3] - 34)
            cells = []

            def cell(cx, cy, cwid, label, key, on):
                lcd.fillRect(cx, cy, cwid - 6, ch, BLACK)
                if not on:
                    lcd.fillRect(cx + 2, cy + 2, cwid - 10, ch - 4, WHITE)
                if label:
                    lcd.setTextColor(WHITE if on else BLACK)
                    lcd.drawCenterString(label, cx + (cwid - 6) // 2, cy + (ch - 24) // 2)
                cells.append((cx, cy, cwid - 6, ch, key))

            for i, (k, _short, name) in enumerate(() if form else TOOLS):
                cell(x0 + 12 + i % per * cw, rows_y[0] + i // per * (ch + 6), cw, name, ("tool", k), k == self.tool)
            ww = (w - 24) // 3
            for i, (name, _r) in enumerate(WIDTHS):
                cell(x0 + 12 + i * ww, rows_y[1], ww, name, ("width", i), i == self.width_i)
            for i in range(0 if form else len(STAMPS)):
                cell(x0 + 12 + i * sw, rows_y[2], sw, "", ("stamp", i), i == self.stamp_i and self.tool == "stamp")
            if INK2:
                cc = (w - 24) // len(COLORS)
                for i, (name, _c) in enumerate(COLORS):
                    cell(x0 + 12 + i * cc, rows_y[3], cc, name, ("color", i), i == (self.marker_i if self.marking() else self.edge_i if self.edging() else self.color_i))
            lcd.setTextColor(BLACK, WHITE)
            lcd._depth -= 1
            # スタンプの絵は、画面のドットで描く（白黒反転のセルには白で）
            for cx, cy, cwid, chh, key in cells:
                if key[0] != "stamp":
                    continue
                on = key[1] == self.stamp_i and self.tool == "stamp"
                sc = min(cwid, chh) * self.S * 0.32
                mx, my = (cx + cwid / 2) * self.S, (cy + chh / 2) * self.S
                for line in STAMPS[key[1]][1]:
                    a = array("h")
                    for px, py in line:
                        a.extend((int(mx + px * sc), int(my + py * sc), int(self.dpmm * 0.25 * 4) + 2))
                    _lcd.ink(a, WHITE if on else BLACK, 2)
            lcd._show()
            t = self.wait_tap()
            if t is None:
                continue
            tx, ty = t
            hitk = None
            for cx, cy, cwid, chh, key in cells:
                if cx <= tx < cx + cwid and cy <= ty < cy + chh:
                    hitk = key
            if not (x0 <= tx < x0 + w and y0 <= ty < y0 + h):
                break
            if hitk is None:
                continue
            kind, v = hitk
            if kind == "tool":
                self.tool = v
                self.eraser = False
            elif kind == "width":
                self.width_i = v
            elif kind == "color":
                if self.marking():
                    self.set_marker(v)
                elif self.edging():
                    self.set_edge(v)
                else:
                    self.set_color(v)
            else:
                self.stamp_i = v
                self.tool = "stamp"
                self.eraser = False
            self.conf.update(tool=self.tool, width=self.width_i, stamp=self.stamp_i, color=self.color_i, marker=self.marker_i, edge=self.edge_i)
            save_conf(self.conf)
            if kind not in ("width", "color"):
                break
        self.draw_all()

    # --- ボタン

    def hit(self, x, y):
        for bx, by, bw, bh, key in self.buttons:
            if bx - 4 <= x < bx + bw + 4 and by - 6 <= y < by + bh + 6:
                return key
        return None

    def bar_touch(self, x, y):
        """指が帯に触れた。離したら、そこのボタンを押す。縮めた帯のボタンだけは、長押しで動く（手のひらで動かないように）"""
        key, t = self.hit(x, y), time.ticks_ms()
        hold = self.thin
        while M5.Touch.getCount() > 0:
            if key and hold and time.ticks_diff(time.ticks_ms(), t) > HOLD:
                self.press(key)
                key = None
            M5.update()
            time.sleep_ms(20)
        if key and not hold:
            self.press(key)

    def press(self, key):
        self.touched = True
        if key != "undo":
            self.poly_commit()
        if key not in ("delsel", "undo", "menu"):
            self.sel_clear()
        if key == "quit":
            if self.zoom and not self.zoom.get("exit"):
                self.zoom_close()
                return
            raise SystemExit(0)
        if key in ("thin", "wide"):
            self.thin = self.conf["thin"] = key == "thin"
            save_conf(self.conf)
            self.bar_now()
            return
        if key == "clean":
            self.draw_all(flash=True)
            return
        if key == "shift":
            self.shift(not sheet.dy)
            return
        if key == "zwrite":
            self.zoom["write"] = True
            self.eraser = False
            if self.tool not in LINES:
                self.tool = "pen"
            self.bar_now()
            return
        if self.single and key in ("prev", "next"):
            return
        if key == "prev":
            if self.cur > 0:
                self.open_page(self.cur - 1)
        elif key == "next":
            if self.cur < len(self.pages) - 1:
                self.open_page(self.cur + 1)
            elif self.marks():
                self.band_add(True)
            elif not self.single and self.ruled():
                self.add_next([])
            elif self.page.strokes and not self.local:
                self.pages.append("%03d" % (page_key(self.pages[-1])[0] + 1))
                self.info[self.pages[-1]] = {"paper": self.page_paper()}
                self.open_page(len(self.pages) - 1)
        elif key == "copy":
            self.clip_copy()
        elif key == "clip":
            self.clip_take()
        elif key == "tools":
            self.palette()
        elif key == "eraser":
            self.eraser = not self.eraser
            self.bar_now()
        elif key == "delsel":
            self.sel_delete()
        elif key == "undo":
            self.do_undo()
        elif key == "menu":
            if self.sel:
                self.sel_menu()
            else:
                self.menu()

    def flush(self):
        if SIM:
            _lcd.clear_dirty()
        else:
            _lcd.flush()

    def bar_now(self):
        lcd = M5.Lcd
        lcd.startWrite()
        self.draw_bar()
        lcd.endWrite()

    # --- メニュー

    def menu(self):
        lcd = M5.Lcd
        paper_name = dict(PAPERS).get(self.page_paper(), "罫線")
        form = self.form()
        items = ([("back", "「%s」に戻る" % {DEFAULT_DOC: "ノート"}.get(self.back, self.back))] if self.local and self.back else []) + \
            ([("paste", "貼り付け")] if self.clip_has() and not form else []) + \
            ([] if self.single else [("doc", "文書: %s（押すと選ぶ）" % self.doc)]) + \
            ([("sync", "いま同期する")] if self.cloud else []) + \
            ([("band", "「%s」を足す" % (self.marks()["heads"][-1]["p"].get("name") or "段"))] if self.marks() else []) + \
            [("paper", "このページの紙: %s（押すと変わる）" % paper_name),
                 ("delete", "このページを消す"),
                 ("calib", "ペンの向き合わせ" if self.pen else "ペンの向き合わせ（ペン無し）"),
                 ("pc", "PC とつなぐ（切り抜きに書き込む）"),
                 ("help", "PC で見るには"),
                 ("close", "閉じる")]
        if self.single:
            items = [it for it in items if it[0] not in ("delete", "help", "pc")]
        if self.zoom:
            items = [it for it in items if it[0] not in ("sync", "paper", "back")]
        if form or self.local or not self.single and self.ruled():
            items = [it for it in items if it[0] != "paper"]
        x, w, ih = 60, self.W - 120, 84
        y0 = self.BAR + 20
        lcd.startWrite()
        lcd.fillRect(x - 4, y0 - 4, w + 8, ih * len(items) + 8, BLACK)
        lcd.fillRect(x, y0, w, ih * len(items), WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK, WHITE)
        for i, (_k, label) in enumerate(items):
            yy = y0 + i * ih
            if i:
                lcd.fillRect(x + 12, yy, w - 24, 2, BLACK)
            lcd.drawString(label, x + 24, yy + (ih - 24) // 2)
        lcd.endWrite()
        while True:
            t = self.wait_tap()
            if t is None:
                continue
            tx, ty = t
            if not (x <= tx < x + w and y0 <= ty < y0 + ih * len(items)):
                break
            key = items[(ty - y0) // ih][0]
            if key == "back":
                self.set_doc(self.back if self.back in list_docs() else DEFAULT_DOC)
                self.open_page(self.cur)
                return
            if key == "pc":
                self.draw_all()
                self.pc_pair()
                return
            if key == "doc":
                self.home(True)
                return
            if key == "paper":
                keys = [k for k, _n in PAPERS]
                now = self.page_paper()
                self.paper = keys[(keys.index(now) + 1) % len(keys)] if now in keys else "lines"  # 次に足すページにも使う
                if self.single:
                    self.conf["openpaper"] = [self.single, self.paper]  # 呼んだ側が読む
                else:
                    self.conf["paper"] = self.paper
                save_conf(self.conf)
                self.page.dirty_jpg = bool(self.page.strokes)
                if not self.single:
                    name = self.pages[self.cur]
                    self.info.setdefault(name, {})["paper"] = self.paper
                    if self.stamp(name) or self.page.strokes:
                        self.xdirty.add(name)
                        self.write_svgs()
                self.draw_all()
                return self.menu()
            if key == "sync":
                self.cloud_sync()
                self.open_page(self.cur)
                self.show_notices()
                return
            if key == "band":
                self.draw_all()
                self.band_add()
                return
            if key == "delete":
                if form or self.marks():
                    self.draw_all()
                    if not self.confirm("このページを消しますか？"):
                        break
                self.delete_page()
                return
            if key == "paste":
                self.draw_all()
                self.clip_paste()
                return
            if key == "calib" and self.pen:
                self.calibrate()
                break
            if key == "help":
                self.message("同期を入れていれば、PC のブラウザ版（ink-web）で、同じページを見たり書き込んだりできます。"
                             "ファイルサーバーアプリでは、notes/%s/ に 001.jpg（画像）と 001.svg があります。" % self.doc
                             if not self.local else "PC の切り抜きは、この Kindle の中だけにあります（新しい方から %d 枚）。"
                             "［コピー］を押すと、書き込んだものが PC のクリップボードに入ります。" % pcclip.KEEP)
                break
            break
        self.draw_all()

    # --- 段（bands.py）のあるページ
    #
    # 部品のあるページでも、どこにでも全部の道具で書ける（form() は None）。部品と見出しは、選べず消えず、押して離すと動く

    def ruled(self):
        """いまのページの紙が、数で決める紙なら bands.Paper"""
        k = self.page_paper()
        if self._ruled is None or self._ruled[0] != k:
            self._ruled = k, inksvg.ruled(k)
        return self._ruled[1]

    def dscale(self):
        """いまのページの、1 ポイントのドット数"""
        i = self.info.get(self.pages[self.cur]) or {}
        return self.geom().scale(i.get("w") or 0, i.get("h") or 0)

    def edge(self):
        """書ける所の右端（ドット）。数で決める紙は、画面より細いことがある"""
        w = not self.single and self.ruled() and (self.info.get(self.pages[self.cur]) or {}).get("w")
        return min(self.SW - 1, int(w * self.dscale())) if w else self.SW - 1

    def ruled_lines(self, p, x0, y0, x1, y1):
        """数で決める紙の模様を (x0, y0)-(x1, y1) の範囲だけ描く。白黒だけ"""
        m = self.dscale()
        thin, thick, xs = p.lines()
        a, b, t = int(p.left * m), int(p.right * m), int(bands.MM * m)

        def fill(x, y, w, h):
            l, u, r, d = max(x, x0), max(y, y0), min(x + w, x1 + 1), min(y + h, y1 + 1)
            if l < r and u < d:
                sheet.ink_fill(l, u, r - l, d - u, BLACK, 3)

        for y in thin:
            y = self.top + int(y * m)
            if y0 <= y <= y1:
                for x in range(max(a, x0 - x0 % 4), min(b, x1) + 1, 4):
                    if x >= x0:
                        sheet.ink_fill(x, y, 2, 1, BLACK, 3)
        h, w = max(2, int(1.1 * m + 0.5)), max(1, int(0.5 * m + 0.5))
        for i, y in enumerate(thick):
            y = self.top + int(y * m)
            fill(a, y - h // 2, b - a, h)
            for x in xs:
                fill(int(x * m) - w // 2, y if i == 0 else y - t, w, t)

    def heads(self, sts, ps=None):
        """線の並び sts の段（上から順）[{"g", "p"（部品）, "box"（見出しの四角）, "r", "min", "add", "into"}, ...]"""
        pp = not self.single and not self.local and self.ruled()
        out = []
        for g, _i, p in (self.parts_all(sts) if ps is None else ps) if pp else ():
            if p.get("kind") != "band":
                continue
            own = [st for st in sts if grp(st[0]) == g and not inksvg.is_part(st[0])]
            own = [st for st in own if inksvg.el_id(st[0]) == "head"] or own
            m = self.dscale()
            b = extent(own[0][1])
            out.append({"g": g, "p": p, "box": b, "r": pp.row_of((b[1] - self.top) / m), "min": max(1, int((b[3] - b[1]) / m / pp.row + 0.9)),
                        "add": 6, "into": "top" if p.get("into") != "bottom" else "bottom"})
            for k in ("min", "add"):
                if isinstance(p.get(k), (int, float)) and p[k] >= 1:
                    out[-1][k] = min(pp.n, int(p[k]))
        out.sort(key=lambda h: h["r"])
        return out

    def banded(self, sts, ps):
        """部品 ps（parts_all）を、blockrun に渡す形にする（段の番号 band を付ける）"""
        hs = self.heads(sts, ps)
        if not hs:
            return [p[2] for p in ps]
        gs = [h["g"] for h in hs]
        rows = [h["r"] for h in hs]
        bx = boxes(sts, set(p[0] for p in ps))
        m, pp = self.dscale(), self.ruled()
        out = []
        for g, _i, p in ps:
            k = gs.index(g) if g in gs else pp.owner(rows, (bx[g][1] - self.top) / m, (bx[g][3] - self.top) / m)
            out.append(dict(p, band=k if k >= 0 else None))
        return out

    def marks(self):
        """段のあるページなら {"heads": 段の並び, "taps": 押すとすぐ動く部品の [(グループの番号, 四角), ...],
        "under": 段ごとの、見出しのメニューに出す部品の [(グループの番号, 名前), ...], "title": 段ごとの呼び名, "kept": 選べず消えないものの番号}"""
        if self.page is None:
            return None
        sts = self.page.strokes
        f = self._marks
        if f and f[0] is sts and f[1] == len(sts):
            return f[2]
        r = None
        ps = self.parts_all() if any(inksvg.is_part(c) for c, _p in sts) else ()
        hs = self.heads(sts, ps) if ps else ()
        if hs:
            bx = boxes(sts)
            run = self.banded(sts, ps)
            live = self.live_blocks(dict((p[0], p[2]) for p in ps))
            gs = set(p[0] for p in ps)
            taps, under, title = [], [[] for _h in hs], [[] for _h in hs]
            for (g, _i, p), q in zip(ps, run):
                k = q["band"]
                top = k is not None and p["kind"] != "band" and meets(bx[g], hs[k]["box"])
                if top and p["kind"] == "text":
                    title[k].append((bx[g][1], bx[g][0], blockrun.text_of(p)))
                if g not in live:
                    continue
                if top:
                    under[k].append((g, blockrun.label_of(p)))
                else:
                    taps.append((g, bx[g][:4]))
            kept = set(i for i, (c, _p) in enumerate(sts) if grp(c) in gs)
            for g, (x0, y0, x1, y1, idx) in bx.items():  # 見出しの中の、ロックしたもの
                x, y = (x0 + x1) / 2, (y0 + y1) / 2
                if g not in gs and any(h["box"][0] <= x <= h["box"][2] and h["box"][1] <= y <= h["box"][3] for h in hs):
                    kept |= set(i for i in idx if is_locked(sts[i][0]))
            r = {"heads": hs, "taps": taps, "under": under, "kept": kept,
                 "title": [" ".join([v[2] for v in sorted(t) if v[2]]) or h["p"].get("name") or "段" for t, h in zip(title, hs)]}
        self._marks = [sts, len(sts), r]
        return r

    def kept(self, i):
        """段のあるページの i 番目が、部品か見出しか（選べず、消えない）"""
        r = self.marks()
        return r is not None and i in r["kept"]

    def draw_side(self):
        """数で決める紙の右の空いた所: 紙の縁と、［＋ 段］"""
        self.side = None
        e = self.edge()
        if e >= self.SW - 1:
            return
        lcd = M5.Lcd
        x = int(e / self.S) + 1
        lcd.fillRect(x, self.BAR, 2, self.H - self.BAR, BLACK)
        w = min(190, self.W - x - 24)
        r = self.marks()
        if w < 110 or not r:
            return
        bx, by, bh = x + 2 + (self.W - x - 2 - w) // 2, self.BAR + 24, 72
        lcd.fillRect(bx, by, w, bh, BLACK)
        lcd.fillRect(bx + 2, by + 2, w - 4, bh - 4, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK)
        s = "＋ " + (r["heads"][-1]["p"].get("name") or "段")
        while lcd.textWidth(s) > w - 12 and len(s) > 3:
            s = s[:-1]
        lcd.drawCenterString(s, bx + w // 2, by + (bh - 24) // 2)
        lcd.setTextColor(BLACK, WHITE)
        self.side = bx, by, w, bh

    def band_at(self, x, y):
        """(x, y)（ドット）を押して離したら動くもの: ("add",)、("band", 番目)、("part", グループの番号)、("none",)（紙の外）。無ければ None"""
        if y < self.top or self.single or self.local or not self.ruled():
            return None
        if self.sel:
            a, b, c, d = self.sel["box"]
            p = 12 * self.dpmm
            if a - p <= x <= c + p and b - p <= y <= d + p:
                return None
        if x > self.edge():
            s = self.side
            lx, ly = x / self.S, (y + sheet.dy) / self.S  # ［＋］は、紙をずらしても動かない
            return ("add",) if s and s[0] - 4 <= lx < s[0] + s[2] + 4 and s[1] - 4 <= ly < s[1] + s[3] + 4 else ("none",)
        r = self.marks()
        for m in (0, 2.5 * self.dpmm) if r else ():  # 指は太いので、外側も当たりにする
            for g, b in reversed(r["taps"]):
                if b[0] - m <= x <= b[2] + m and b[1] - m <= y <= b[3] + m:
                    return "part", g
            for k, h in enumerate(r["heads"]) if not m else ():
                b = h["box"]
                if b[0] <= x <= b[2] and b[1] <= y <= b[3]:
                    return "band", k
        return None

    def band_tap(self, at):
        self.poly_commit()
        self.sel_clear()
        if at[0] == "add":
            self.band_add()
        elif at[0] == "band":
            self.band_menu(at[1])
        elif at[0] == "part":
            self.part_tap(at[1])
        elif at[0] == "image":
            self.zoom_open(at[1])

    # --- 画像を全画面で見て、書き込む
    #
    # 画像と、その上に書いてある線だけを大きくした 1 ページ（ZOOM）を、付箋ボードから 1 ページだけ開いたときと同じ形で出す。
    # 戻るときに、書いた線を元の大きさにして画像のすぐ上に置き、画像と 1 つのグループにする

    def image_at(self, x, y):
        """(x, y) にある画像の番号（上にあるものから）。無ければ None"""
        if self.zoom or self.sel or self.poly:
            return None
        for i in range(len(self.page.strokes) - 1, -1, -1):
            col, pts = self.page.strokes[i]
            if not inksvg.is_item(col) or inksvg.hidden(col):
                continue
            x0, y0, x1, y1 = inksvg.item_box(pts)
            if x0 <= x <= x1 and y0 <= y <= y1:
                return i if self.is_photo(col) else None
        return None

    def is_photo(self, col):
        look = inksvg.look_of(col)
        return look is not None and look[0] == "image" and inksvg.role_of(col) != "mosaic"

    def zoom_open(self, i):
        sts = self.page.strokes
        col, pts = sts[i]
        x0, y0, x1, y1 = inksvg.item_box(pts)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return
        k = min(self.SW / (x1 - x0), (self.SH - self.top) / (y1 - y0))
        ox, oy = (self.SW - (x1 - x0) * k) / 2, self.top + (self.SH - self.top - (y1 - y0) * k) / 2
        move = lambda p: array("h", [inksvg._i16((v - (x0, y0, 0)[j % 3]) * k + (ox, oy, 0)[j % 3]) for j, v in enumerate(p)])
        page, was = Page(ZOOM, self.SW, self.SH), {}
        page.strokes = [((col & ~C_GROUP) | C_LOCK, move(pts))]
        # 画像と 1 つのまとまりになっている線は、ここでは 1 本ずつ選べるようにする（戻るとき、zoom_back がまとめ直す）。
        # 縁取りだけは、ふちと中を 1 組にしておく
        mine = grp(col)
        ends = lambda p: (len(p), p[0], p[1], p[-3], p[-2])
        halos, gs = {}, [grp(c) for c, _p in sts]
        for c, p in sts[i + 1:] if mine else ():
            if grp(c) == mine and inksvg.role_of(c) == "halo" and ends(p) not in halos:
                halos[ends(p)] = self.new_group(gs)
                gs.append(halos[ends(p)])
        for st in sts[i + 1:]:
            if inksvg.is_part(st[0]) or inksvg.hidden(st[0]):
                continue
            a, b, c, d = inksvg.item_box(st[1]) if inksvg.is_item(st[0]) else bbox(st[1])
            if x0 <= (a + c) / 2 <= x1 and y0 <= (b + d) / 2 <= y1 and c - a <= (x1 - x0) * 1.1 and d - b <= (y1 - y0) * 1.1:
                c = st[0]
                if mine and grp(c) == mine:
                    c = c & ~C_GROUP | (0 if inksvg.is_item(c) else halos.get(ends(st[1]), 0)) << 4
                new = (c, move(st[1]))
                was[id(new)] = st
                page.strokes.append(new)
        self.zoom = {"write": False, "ro": bool(self.form()), "img": sts[i], "was": was, "sts": list(page.strokes),
                     "page": self.page, "undo": self.undo, "single": self.single, "local": self.local, "back": (x0, y0, k, ox, oy)}
        self.single, self.local, self.page, self.undo = ZOOM, False, page, []
        self.zoom["up"], sheet.dy = sheet.dy, 0
        self.draw_all(flash=True)

    def zoom_close(self, show=True):
        z, page = self.zoom, self.page
        self.poly_commit()
        self.sel_clear()
        self.zoom = None
        self.single, self.local, self.page, self.undo = z["single"], z["local"], z["page"], z["undo"]
        sheet.dy = z["up"]
        remove(ZOOM)
        if [id(st) for st in page.strokes] != [id(st) for st in z["sts"]]:
            self.zoom_back(z, page.strokes)
        if show:
            self.draw_all(flash=True)

    def zoom_back(self, z, now):
        """大きくして書いたもの now を、元のページに入れる"""
        x0, y0, k, ox, oy = z["back"]
        move = lambda p: array("h", [max(2, round(v / k)) if j % 3 == 2 else inksvg._i16((v - (ox, oy)[j % 3]) / k + (x0, y0)[j % 3]) for j, v in enumerate(p)])
        old, img = self.page.strokes, z["img"]
        gone = set(id(st) for st in z["was"].values())
        put = [z["was"].get(id(st)) or (st[0], move(st[1])) for st in now if st[0] >> 16 != img[0] >> 16]
        g = grp(img[0])
        if not is_locked(img[0]) and put and not any(inksvg.is_part(c) and grp(c) == g for c, _p in old):
            g = g or self.new_group([grp(c) for c, _p in put])
            put = [((c & ~C_GROUP) | (g << 4), p) for c, p in put]
            new = ((img[0] & ~C_GROUP) | (g << 4), img[1])
        else:
            new = img
            if g:
                put = [(c & ~C_GROUP, p) for c, p in put]
        out = []
        for st in old:
            if st is img:
                out.append(new)
                out.extend(put)
            elif id(st) not in gone:
                out.append(st)
        self.page.strokes = out
        self.page.rewrite()
        self.undo.append(("all", old))
        self.touched = True

    def band_menu(self, k):
        """見出しを触ったときのメニュー"""
        while True:
            r = self.marks()
            b = Book(self)
            i, n = self.cur, self.ruled().n
            pg = b[i]
            last, h, title = k == len(pg) - 1, r["heads"][k], r["title"][k]
            todo = [(name, g) for g, name in r["under"][k]]
            top = h["into"] == "top"
            rows = [todo[j:j + 2] for j in range(0, len(todo), 2)] + \
                ([] if last else [([("行を減らす", "less")] if bands.can_less(pg, k, n) else []) + [("行を増やす", "more")]]) + \
                [([("前のページへ", "pull")] if k == 0 and bands.can_pull(b, i, n) else []) +
                 ([("ここから次のページへ" if top and not last else "次のページへ", "push")] if k or not top and not last else []),
                 [("この段を消す", "drop"), ("閉じる", None)]]
            rows = [v for v in rows if v]
            y = (h["box"][1] + sheet.dy) / self.S
            high = 72 + 84 * len(rows) + 36
            r = self.box(title + ("" if last else "　%d 行" % bands.span(pg, k, n)), rows,
                         y0=self.H - high - 20 if y < self.H // 2 - 60 else self.BAR + 12)
            if r == "less":
                bands.less(b, i, k)
                b.commit(i)
            elif r == "more":
                self.band_more(k)
            else:
                break
            if self.cur != i or k >= len((self.marks() or {"heads": ()})["heads"]):
                self.draw_all()
                return
        self.draw_all()
        if r == "push":
            self.band_push(k, True)
        elif r == "pull":
            bands.pull(b, i, n)
            b.commit(i - 1)
        elif r == "drop":
            self.band_drop(b, k, title)
        elif r is not None:
            self.part_tap(r)

    def band_more(self, k):
        """段 k を 1 行増やす。下の段が入らなければ、次のページへ移すかを聞いて、移したらもう一度"""
        while True:
            b = Book(self)
            b[self.cur]
            j = bands.more(b, self.cur, k, self.ruled().n)
            if j < 0:
                b.commit(self.cur)
                return
            if not self.band_full(j):
                return

    def band_full(self, j):
        """段 j が入らないと知らせる。次のページへ移したら True"""
        r = self.marks()
        self.draw_all()
        ok = self.box("下の段が入りません。", [[("「%s」%s次のページへ移す" % (r["title"][j], "から" if r["heads"][j]["into"] == "top" else "を"), True)],
                                     [("やめる", False)]])
        self.draw_all()
        return ok and self.band_push(j, False)

    def band_push(self, k, follow):
        """段 k を次のページへ移す。follow なら、移した先を開く。移したら True"""
        i, n = self.cur, self.ruled().n
        b = Book(self)
        b[i]
        if not bands.push(b, i, k, n):
            ok = self.box("次のページに入りきりません。", [[("間に新しいページを足す", True)], [("やめる", False)]])
            self.draw_all()
            if not ok:
                return False
            bands.push(b, i, k, n, True)
        b.commit(i + 1 if follow else i)
        return True

    def band_drop(self, b, k, title):
        i, n = self.cur, self.ruled().n
        pg = b[i]
        loose = [j for j in pg[k]["st"] if j not in self.marks()["kept"]]
        if len(pg) == 1 and not any(b[j] for j in range(len(b)) if j != i):  # 文書の最後の 1 つの段
            if loose and self.confirm("%s は、ただ 1 つの段なので残します。書いたものだけ消しますか？" % title):
                self.draw_all()
                self.sel_delete_now(loose)
            elif not loose:
                self.message("ただ 1 つの段なので、消せません。")
                self.draw_all()
            else:
                self.draw_all()
            return
        ok = not loose or self.confirm("%s を消しますか？書いたものも消えます。" % title)
        if loose:
            self.draw_all()
        if not ok:
            return
        bands.drop(b, i, k, n)
        b.commit(i if b[i] or not b.empty(b.e[i], b.strokes(b.e[i])) else i - 1 if i else 1)  # 空になったページは無くなるので、隣を開く

    def band_grow(self):
        """動かした写真が次の段に掛かっていたら、後ろの段を下げる。描き直したら True"""
        done = False
        while True:
            b = Book(self)
            b[self.cur]
            j = bands.grow(b, self.cur, self.ruled().n)
            if j < 0:
                if b.moved(b.e[self.cur]):
                    self.sel_clear()
                    done = b.commit(self.cur)
                return done
            self.sel_clear()
            done = True
            if not self.band_full(j):
                return True

    def band_add(self, fresh=False):
        """文書の最後の段を写して、その後ろに足し、そのページを開く。fresh なら新しいページに"""
        b = Book(self)
        i = len(b) - 1
        while i >= 0 and not b[i]:
            i -= 1
        if i < 0:
            return
        new = b.copy_of(b[i][-1])
        i = bands.add(b, i, new, self.ruled().n, fresh)
        self.asked = False
        if not self.band_start(b, i, len(b[i]) - 1):
            self.draw_all()
            return
        if self.asked:  # 聞いた箱を消す
            self.draw_all()
        b.commit(i)

    def band_start(self, b, i, k):
        """足した段（b[i] の k 番目）の「段が足されたとき」を動かす。やめたら False"""
        e = b.e[i]
        sts = list(b.strokes(e))
        code = self.code_of(e.get("src", e["name"]))
        ps = [p for p in self.parts_all(sts) if p[2]["v"] == 3]
        was = self.banded(sts, ps)
        try:
            if code is None:
                raise blockrun.Trouble("プログラムを読めません")
            out = Blocks(code, was, self, self.before(b, i, code)).add(k)
            if out is None:
                return False
            self.with_values(sts, ps, parts.changes(was, out))
        except blockrun.Trouble as err:
            print("inknote: added", err)
            self.message("段を足せませんでした。\n%s" % err)
            return False
        e["final"] = self.refreshed(sts, self.now)
        return True

    def before(self, b, i, code):
        """前のページの部品（「前の段」で使う）"""
        if i < 1 or "前の段" not in code or not b[i - 1]:
            return None
        sts = b.e[i - 1]["sts"]
        return self.banded(sts, [p for p in self.parts_all(sts) if p[2]["v"] == 3])

    def code_of(self, name):
        """ページ name のプログラム。無ければ空、読めなければ None"""
        if name == self.pages[self.cur] and self.page is not None:
            try:
                return self.program()
            except blockrun.Trouble:
                return None
        return self.load_code(name)

    def load_code(self, name):
        raw = None if self.single else inksvg.load(self.file(name, "svg"))
        s = raw and inksvg.program(raw)
        if not s:
            return ""
        try:
            d = json.loads(s)
            return d["code"] if d["v"] == 3 and isinstance(d["code"], str) else None
        except (ValueError, KeyError, TypeError):
            return None

    def recounted(self, sts, code):
        """「変わるたびに」を動かした後の、線の並び"""
        ps = [p for p in self.parts_all(sts) if p[2]["v"] == 3] if code else ()
        if not ps:
            return sts
        was = self.banded(sts, ps)
        try:
            vs = parts.changes(was, Blocks(code, was, self).calc())
        except blockrun.Trouble as e:
            print("inknote: recount", e)
            return sts
        new = list(sts)
        self.with_values(new, ps, vs)
        return self.refreshed(new, self.now)

    def pick_date(self, text, d):
        """日付（"yyyy/MM/dd"）を選んでもらう。やめたら None"""
        n = first = blockrun._read(d)
        while True:
            y, m, dd = blockrun._date(n)
            r = self.box("%s\n%d年 %d月%d日（%s）" % (text, y, m, dd, blockrun.WEEK[(n + 3) % 7]),
                         [[("1 週間前", -7), ("前の日", -1), ("次の日", 1), ("1 週間後", 7)], [("今日", "now")], [("やめる", None), ("決める", "ok")]])
            if r is None:
                return None
            if r == "ok":
                return "%04d/%02d/%02d" % (y, m, dd)
            n = (blockrun._read(self.today().replace("-", "/")) or first) if r == "now" else n + r

    def new_from(self, name, path):
        """ひな形 path から、新しい文書を作って開く"""
        base, k = name, 2
        while name in list_docs():
            name = "%s (%d)" % (base, k)
            k += 1
        self.set_doc(name)
        copy_file(path, self.file("001", "svg"))
        self.set_doc(name)
        self.open_page(0)
        if self.marks():
            b = Book(self)
            b[0]
            if self.band_start(b, 0, 0):
                b.commit(0)
                self.undo = []
        self.want = True
        self.draw_all()

    # --- PC の切り抜き（pcclip.py）

    def clip_now(self):
        """いまのページの切り抜き {"pc", "id", "w", "h"}。切り抜きのページでなければ None"""
        return (self.info.get(self.pages[self.cur]) or {}).get("clip") if self.local else None

    def pc_step(self):
        """PC から届いたものを受ける。ペンも指も離れているときに呼ぶ"""
        self.pc.hold = self.checking is not None
        for e in self.pc.poll():
            if e[0] == "offer":
                # 開いた直後と、切り抜きを［コピー］し終えた（まだ書いていない）ときは、すぐ開く。ほかは帯に出して、押すのを待つ
                done = self.local and self.page and (not self.page.strokes or self.copied == (self.pages[self.cur], len(self.page.strokes)))
                if (done or not self.touched) and not (self.sel or self.poly):
                    self.clip_take()
                else:
                    self.bar_now()
            elif e[0] == "open":
                self.clip_open(e[1], e[2])
            elif e[0] == "gone":
                self.message("その切り抜きは、もう PC に残っていませんでした。")
                self.draw_all()
            elif e[0] == "copied":
                if e[1]:
                    self.copied = (self.pages[self.cur], len(self.page.strokes))
                    self.copy_t = time.ticks_ms()
                    self.bar_now()
                else:
                    self.message("PC のクリップボードに入れられませんでした。元の切り抜きが PC に残っていないのかもしれません"
                                 "（M5PcPen を起動し直すと消えます。PC が覚えておくのは 10 枚までです）。")
                    self.draw_all()
        if self.copy_t is not None and time.ticks_diff(time.ticks_ms(), self.copy_t) > 4000:
            self.copy_t = None
            self.bar_now()

    def clip_take(self):
        color = 1 if getattr(_lcd, "is_color", lambda: False)() else 0
        self.pc.take(self.SW, self.SH - self.top, color)
        self.bar_now()

    def clip_open(self, c, jpg):
        """届いた切り抜きを、新しいページにして開く"""
        d = NOTES + "/" + pcclip.DOC
        mkdirs(d)
        if not exists(d + "/" + pcclip.LOCAL):  # 中身より先に置く（同期されないように）
            with open(d + "/" + pcclip.LOCAL, "w") as f:
                f.write("1")
        if not self.local:
            self.back = self.doc
        self.set_doc(pcclip.DOC)
        names = self.list_pages()
        for n in names[:max(0, len(names) + 1 - pcclip.KEEP)]:
            self.drop_page(n)
        names = self.list_pages()
        name = "%03d" % (page_key(names[-1])[0] + 1 if names else 1)
        try:
            with open(self.file(name, "bg.jpg"), "wb") as f:
                f.write(jpg)
        except OSError as e:
            print("inknote: clip", e)
            self.open_page(self.cur)
            self.message("切り抜きを保存できませんでした。空きが足りないのかもしれません。")
            self.draw_all()
            return
        self.info[name] = {"clip": {"pc": c[0], "id": c[1], "w": c[2], "h": c[3]}}
        self.save_info()
        self.pages = names + [name]
        self.copy_t = None
        self.eraser = False
        self.open_page(len(self.pages) - 1)

    def clip_copy(self):
        c = self.clip_now()
        if not c:
            return
        if not self.pc.copy(c, self.page.strokes, self.bg_rect(c["w"], c["h"])):
            self.message("PC「%s」とつながっていません。同じ Wi-Fi にあるか（Bluetooth なら近くにあるか）、"
                         "M5PcPen が動いているか、確かめてください。" % c["pc"])
            self.draw_all()

    def pc_pair(self):
        """≡ の「PC とつなぐ」"""
        lcd = M5.Lcd
        x, w, ih = 60, self.W - 120, 84
        y0 = self.BAR + 20
        n = [0]

        def show(title, rows, can):
            n[0] = can
            h = ih * (len(rows) + 2)
            lcd.startWrite()
            lcd.fillRect(x - 4, y0 - 4, w + 8, ih * 8 + 8, WHITE)
            lcd.fillRect(x - 4, y0 - 4, w + 8, h + 8, BLACK)
            lcd.fillRect(x, y0, w, h, WHITE)
            lcd.setFont(lcd.FONTS.EFontJA24)
            lcd.setTextColor(BLACK, WHITE)
            for i, t in enumerate([title] + rows + ["やめる"]):
                if i == 1 or can and i or i == len(rows) + 1:
                    lcd.fillRect(x + 12, y0 + i * ih, w - 24, 2, BLACK)
                lcd.drawString(t, x + 24, y0 + i * ih + (ih - 24) // 2)
            self.pair_rows = len(rows)
            lcd.endWrite()

        def tap():
            t = self.tap_now(100)
            if t is None:
                return None
            i = (t[1] - y0) // ih - 1
            inside = x <= t[0] < x + w
            if inside and 0 <= i < n[0]:
                return i
            return -1 if not inside or i < -1 or i >= self.pair_rows else None

        pc = self.pc.pair(tap, show)
        self.draw_all()
        if pc:
            self.message("「%s」とつながりました。PC で画面の一部をクリップボードにコピーすると、ここに開けます"
                         "（Windows は Win+Shift+S、Mac は Cmd+Ctrl+Shift+4）。" % pc)
            self.draw_all()
            self.touched = False

    def tap_now(self, ms):
        """ms だけ待って、触って離した所（論理座標）。触っていなければ None"""
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < ms:
            M5.update()
            if M5.Touch.getCount() > 0:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                while M5.Touch.getCount() > 0:
                    M5.update()
                    time.sleep_ms(20)
                return x, y
            if self.pen:
                r = self.pen.read(10)
                while r is not None:
                    if r and self.pen.touch:
                        p = _lcd.view_xy(*self.pen.fb())
                        while self.pen.touch:
                            self.pen.read(50)
                        if p:
                            return int(p[0] / self.S), int(p[1] / self.S)
                    r = self.pen.read(0)
            else:
                time.sleep_ms(10)
        return None

    # --- 文書の一覧（起動したときと、≡ の「文書」）
    #
    # 絵は、ページの画像（NNN.jpg）を縮めて使う。まだ無い・古いものは、一覧を出したあとで 1 枚ずつ作る。
    # どのページを絵にするかは inknote.json の "cover"（{文書: ページの名前}。無ければ最後のページ）

    def doc_pages(self, doc):
        return self.list_pages(NOTES + "/" + doc)

    def cover(self, doc, pages):
        """絵にするページの名前。ページが無ければ None"""
        c = (self.conf.get("cover") or {}).get(doc)
        return c if c in pages else pages[-1] if pages else None

    def set_cover(self, doc, name):
        """name が None なら、最後のページ"""
        m = self.conf.setdefault("cover", {})
        if name:
            m[doc] = name
        else:
            m.pop(doc, None)
        save_conf(self.conf)

    def thumb(self, doc, name):
        """絵のファイル（無ければ None）と、作り直すか"""
        base = "%s/%s/%s" % (NOTES, doc, name)
        ink, jpg = stamp_of(base + ".ink"), stamp_of(base + ".jpg")
        if ink:
            return base + ".jpg" if jpg else None, not jpg or jpg[1] < ink[1]
        return base + ".bg.jpg" if exists(base + ".bg.jpg") else None, False

    def thumb_make(self, doc, name):
        """ページの画像を作る。スプライトに描くので、あとで一覧を描き直すこと"""
        was, cur = self.doc, self.cur
        self.set_doc(doc)
        if name in self.pages:
            self.cur = self.pages.index(name)
            p = self.page = Page(self.page_path(self.cur), self.SW, self.SH)
            self._form = self._marks = self._prog = self._ruled = None
            sheet.dy = 0
            self.draw_all(None)
            try:
                _lcd.save_jpg(sd_path(p.jpg()), 0, self.top, self.SW, self.SH - self.top, 85)
            except (OSError, AttributeError) as e:
                print("inknote: thumb", e)
            self.page = None
        self.set_doc(was)
        self.cur = min(cur, len(self.pages) - 1)

    def home_draw(self, docs, top, back, flash=False):
        """一覧を描く。(押せる所 [(x, y, w, h, 鍵), ...], 作る絵 [(文書, ページ), ...])"""
        lcd, W, H = M5.Lcd, self.W, self.H
        cols, rows = HOME
        gap, foot = 16, 64
        hh = self.BAR + 8
        cw = (W - gap * (cols + 1)) // cols
        ch = (H - hh - foot - gap * rows) // rows
        per = cols * rows
        hits, todo = [], []

        def btn(x, y, w, h, label, key):
            lcd.fillRect(x, y, w, h, BLACK)
            lcd.fillRect(x + 2, y + 2, w - 4, h - 4, WHITE)
            lcd.drawCenterString(label, x + w // 2, y + (h - 24) // 2)
            hits.append((x, y, w, h, key))

        def fit(t, w):
            if lcd.textWidth(t) <= w:
                return t
            while t and lcd.textWidth(t + "…") > w:
                t = t[:-1]
            return t + "…"

        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            lcd.setFont(lcd.FONTS.EFontJA24)
            lcd.setTextColor(BLACK)  # 地は塗らない（枠の線を消さないように）
            bh = self.BAR - 18
            btn(8, 8, 84, bh, "戻る" if back else "終了", "quit")
            x = W - 8
            for key, label in [(NEW_DOC, "＋ ノート")] + [("/" + t[0], "＋ " + t[0]) for t in TEMPLATES if t[0] not in docs]:
                x -= 132
                btn(x, 8, 124, bh, label, key)
            lcd.drawString("文書を選ぶ", 112, 8 + (bh - 24) // 2)
            lcd.fillRect(0, self.BAR - 2, W, 2, BLACK)
            for i, d in enumerate(docs[top:top + per]):
                x, y = gap + (i % cols) * (cw + gap), hh + gap // 2 + (i // cols) * (ch + gap)
                pages = self.doc_pages(d)
                name = self.cover(d, pages)
                edge = 5 if d == self.doc else 2  # いちばん後に開いていた文書は、太い枠
                th = ch - 78
                lcd.fillRect(x, y, cw, th, BLACK)
                lcd.fillRect(x + edge, y + edge, cw - edge * 2, th - edge * 2, WHITE)
                path, old = self.thumb(d, name) if name else (None, False)
                if old:
                    todo.append((d, name))
                if path:
                    self.thumb_draw(d, name, path, x + edge, y + edge, cw - edge * 2, th - edge * 2)
                elif old:
                    lcd.drawCenterString("…", x + cw // 2, y + th // 2 - 12)
                lcd.drawString(fit("ノート" if d == DEFAULT_DOC else d, cw - 64), x + 2, y + th + 10)
                lcd.drawString("%d ページ" % max(1, len(pages)), x + 2, y + th + 46)
                hits.append((x, y, cw, th, d))
                hits.append((x, y + th, cw - 60, 78, d))
                btn(x + cw - 56, y + th + 12, 56, 56, "≡", ("cover", d))
            if len(docs) > per:
                y = H - foot + 4
                if top:
                    btn(gap, y, 120, 52, "◀ 前", ("top", top - per))
                if top + per < len(docs):
                    btn(W - gap - 120, y, 120, 52, "次 ▶", ("top", top + per))
                lcd.drawCenterString("%d / %d" % (top // per + 1, (len(docs) + per - 1) // per), W // 2, y + 14)
        finally:
            _lcd.jpg_clear()
            lcd._depth -= 1
            lcd._show(flash)
        return hits, todo

    def thumb_draw(self, doc, name, path, x, y, w, h):
        """絵を (x, y, w, h)（論理座標）に収めて描く。紙より右と下の余白は切る"""
        S = self.S
        x, y, w, h = int(x * S), int(y * S), int(w * S), int(h * S)
        try:
            with open(path, "rb") as f:
                data = inksvg.read_all(f)
            if data[:2] != b"\xff\xd8":
                if INK2:
                    iw, ih = png_size(data)
                    k = min(w / iw, h / ih)
                    iw, ih = max(1, int(iw * k)), max(1, int(ih * k))
                    if _lcd.item_img(-1, data, iw, ih):
                        _lcd.item_draw(-1, x + (w - iw) // 2, y + (h - ih) // 2, 255, 1)
                return
            _w, _h, ow, oh = _lcd.jpg_load(BG_KEY, data, w, h)
            sw, sh = ow, oh
            if not path.endswith(".bg.jpg"):
                i = self.covers.get(doc)
                if i is None:
                    try:
                        i = self.covers[doc] = inksvg.read_json("%s/%s/%s" % (NOTES, doc, INFO))
                    except (OSError, ValueError):
                        i = self.covers[doc] = {}
                i = i.get(name) or {}
                if i.get("w") and i.get("h"):
                    m = self.geom().scale(i["w"], i["h"])
                    sw, sh = min(ow, int(i["w"] * m)), min(oh, int(i["h"] * m))
            k = min(w / sw, h / sh)
            dw, dh = max(1, int(sw * k)), max(1, int(sh * k))
            _lcd.jpg_draw(BG_KEY, 0, 0, sw, sh, x + (w - dw) // 2, y + (h - dh) // 2, dw, dh)
        except (OSError, ValueError, MemoryError, KeyError) as e:
            print("inknote: thumb", path, repr(e))

    def cover_menu(self, doc):
        pages = self.doc_pages(doc)
        now = (self.conf.get("cover") or {}).get(doc)
        at = pages.index(now) + 1 if now in pages else 0
        k = self.box("「%s」のサムネイルにするページ（いまは%s）" % ("ノート" if doc == DEFAULT_DOC else doc, " %d ページ" % at if at else "最後のページ"),
                     [[("いつも最後のページ", "last")]] + ([[("ページを指定する", "page")]] if pages else []) + [[("やめる", None)]])
        if k == "last":
            self.set_cover(doc, None)
        elif k == "page":
            v = self.ask("何ページ目をサムネイルにしますか（1〜%d）" % len(pages), at or len(pages))
            try:
                v = int(float(v))
            except (TypeError, ValueError):
                return
            self.set_cover(doc, pages[max(1, min(len(pages), v)) - 1])

    def home(self, back=False):
        """文書の一覧を出し、選んだ文書を開く。「終了」なら False。back なら「戻る」で、いまの文書に戻る"""
        self.leave_page(False)
        self.page = None
        self.sel = self.drag = None
        sheet.dy, self.up_at = 0, None
        self.covers = {}  # 文書の pages.json
        docs = list_docs()
        per = HOME[0] * HOME[1]
        top = docs.index(self.doc) // per * per if self.doc in docs else 0
        draw = True
        flash = True
        bad = set()  # 作れなかった絵
        at = [time.ticks_ms()]

        def tick():
            """触られるのを待つ間の仕事。一覧を描き直すなら True"""
            if time.ticks_diff(time.ticks_ms(), at[0]) < 100:
                return False
            at[0] = time.ticks_ms()
            if self.pc:
                self.pc.hold = self.checking is not None
                for e in self.pc.poll():
                    if e[0] == "offer":  # PC の切り抜き。届いたら開く
                        self.pc.take(self.SW, self.SH - self.top, 1 if getattr(_lcd, "is_color", lambda: False)() else 0)
                    elif e[0] == "open":
                        self.clip_open(e[1], e[2])
                        return True
            if self.checking is not None:
                self.check_step()
                if self.checked:
                    self.check_take(False)
                    return True
            elif self.want:
                self.sync_start()
            return False

        while True:
            if draw:
                docs = list_docs()
                top = min(top, (len(docs) - 1) // per * per)
                self.covers = {}
                hits, todo = self.home_draw(docs, top, back, flash)
                todo = [v for v in todo if v not in bad]
                draw = flash = False
            t = self.tap_now(20 if todo else 100)
            if t is None:
                if tick():
                    if self.page is not None:  # 切り抜きが開いた
                        return True
                    draw = True
                elif todo:
                    v = todo.pop(0)
                    bad.add(v)
                    self.thumb_make(*v)
                    draw = not todo or len(bad) % 3 == 0
                    if not draw:
                        continue
                continue
            for x, y, w, h, key in hits:
                if x <= t[0] < x + w and y <= t[1] < y + h:
                    break
            else:
                continue
            if isinstance(key, tuple):
                if key[0] == "top":
                    top = key[1]
                else:
                    self.cover_menu(key[1])
                draw = True
                continue
            if key == "quit":
                if not back:
                    return False
                self.open_page(self.cur)
            elif key == NEW_DOC:
                self.new_doc()
                self.open_page(self.cur)
            elif key[0] == "/":
                import launcher

                for name, file in TEMPLATES:
                    if key == "/" + name:
                        self.new_from(name, "%s/templates/%s.svg" % (launcher.app_dir(), file))
            else:
                if key != self.doc:
                    self.set_doc(key)
                self.open_page(self.cur)
            self.show_notices()
            return True

    def message(self, text):
        from launcher import gfx

        gfx.modal(text)
        if SIM and os.getenv("INKNOTE_DEMO"):
            return
        self.wait_tap()

    def show_notices(self):
        if self.notices:
            text = "".join(self.notices)
            self.notices = []
            self.message(text)
            self.draw_all()

    def delete_page(self):
        p = self.page
        if self.local and len(self.pages) == 1:
            self.drop_page(self.pages[0])
            self.page = None
            self.set_doc(self.back if self.back in list_docs() else DEFAULT_DOC)
            self.open_page(self.cur)
            return
        self.want = True
        last = len(self.pages) == 1 and self.marks()
        p.strokes = [st for i, st in enumerate(p.strokes) if i in last["kept"] or is_locked(st[0])] if last else []  # 段は残す
        p.rewrite()
        if len(self.pages) > 1:
            self.drop_page(self.pages.pop(self.cur))
            self.page = None
            self.open_page(min(self.cur, len(self.pages) - 1))
        else:
            if not self.single and not last:
                self.xfresh.add(self.pages[self.cur])
            self.undo = []
            self.draw_all(flash=True)

    def wait_up(self):
        while M5.Touch.getCount() > 0:
            M5.update()
            time.sleep_ms(20)

    def wait_tap(self):
        """指（かペン）で触って離すのを待ち、触った所（論理座標）を返す。"""
        while True:
            M5.update()
            if M5.Touch.getCount() > 0:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                while M5.Touch.getCount() > 0:
                    M5.update()
                    time.sleep_ms(20)
                return x, y
            if self.pen:
                while True:
                    r = self.pen.read(20)
                    if r is None:
                        break
                    if r and self.pen.touch:
                        p = _lcd.view_xy(*self.pen.fb())
                        while self.pen.touch:
                            self.pen.read(50)
                        if p is not None:
                            return int(p[0] / self.S), int(p[1] / self.S)
            else:
                time.sleep_ms(20)

    # --- ペンの向き合わせ

    def calibrate(self):
        """的を 5 か所（四隅と真ん中）に出してペンで触ってもらい、ペンの座標から画面への 1 次変換を決める。
        的ごとに、触れている間の点を平均する（触れた瞬間はぶれるので、最初の数点は捨てる）。"""
        pen = self.pen
        targets = [(0.12, 0.16), (0.88, 0.16), (0.5, 0.55), (0.12, 0.92), (0.88, 0.92)]
        targets = [(int(self.SW * x), int(self.SH * y)) for x, y in targets]
        got = []
        lcd = M5.Lcd
        for i, (tx, ty) in enumerate(targets):
            lcd.startWrite()
            lcd.fillScreen(WHITE)
            lcd.setFont(lcd.FONTS.EFontJA24)
            lcd.setTextColor(BLACK, WHITE)
            msg_y = 300 if ty > self.SH * 0.3 and ty < self.SH * 0.7 else self.H // 2
            lcd.drawCenterString("ペンの向き合わせ（%d / %d）" % (i + 1, len(targets)), self.W // 2, msg_y - 60)
            lcd.drawCenterString("＋ の真ん中をペン先で押さえて、離してください", self.W // 2, msg_y - 20)
            lcd.drawCenterString("（ペンは、ふだん書くときの持ち方で）", self.W // 2, msg_y + 20)
            lcd._depth -= 1
            lcd._show(True)
            r = int(self.dpmm * 6)
            th = max(2, int(self.dpmm * 0.3))
            _lcd.ink_fill(tx - r, ty - th // 2, 2 * r, th, BLACK, 1)
            _lcd.ink_fill(tx - th // 2, ty - r, th, 2 * r, BLACK, 1)
            _lcd.flush()
            samples = []
            while True:
                rd = pen.read(50)
                if rd is None:
                    if not samples:
                        M5.update()
                    continue
                if rd and pen.touch:
                    samples.append(pen.norm())
                elif rd and not pen.touch and len(samples) > 3:
                    break
                elif rd and not pen.touch:
                    samples = []
            use = samples[3:] if len(samples) > 8 else samples
            got.append((sum(p[0] for p in use) / len(use), sum(p[1] for p in use) / len(use)))
            time.sleep_ms(200)
        want = [_lcd.fb_xy(tx, ty) for tx, ty in targets]
        aff = fit_affine(got, want)
        # 残りのずれ（mm）を出す
        errs = []
        for (nx, ny), (wx, wy) in zip(got, want):
            fx = aff[0] * nx + aff[1] * ny + aff[2]
            fy = aff[3] * nx + aff[4] * ny + aff[5]
            errs.append(((fx - wx) ** 2 + (fy - wy) ** 2) ** 0.5 / self.dpmm)
        pen.aff, pen.calibrated = aff, True
        self.conf["pen"] = {"aff": aff, "raw": [list(p) for p in got], "want": [list(w) for w in want]}
        save_conf(self.conf)
        print("inknote: calibrated aff=%r err_mm=%r" % (aff, errs))
        self.message("向き合わせができました。残りのずれは平均 %.1f mm、いちばん大きい所で %.1f mm です。"
                     "ずれが大きいときは、メニューからやり直せます。" % (sum(errs) / len(errs), max(errs)))

    # --- 回す

    def run(self):
        if self.pen and not self.pen.calibrated:
            self.calibrate()
        self.sync_start()  # 画面は先に出し、同期は裏で
        if self.single or self.imported or os.getenv("INKNOTE_DEMO"):
            self.open_page(self.cur)
        elif not self.home():
            return
        if self.imported:
            self.message("届いた文書を取り込みました: " + "、".join(self.imported))
            self.draw_all()
        self.show_notices()
        if os.getenv("INKNOTE_DEMO") == "shapes":
            self.demo_shapes()
        elif os.getenv("INKNOTE_DEMO") == "select":
            self.demo_shapes()
            self.demo_select()
        elif os.getenv("INKNOTE_DEMO"):
            self.demo()
        pen = self.pen
        stroke = None  # 書いている線: [色, array, 消しゴムか, 消した線]
        last_touch = raw_touch = False
        near_at = time.ticks_ms() - 1000  # ペンが近くにあった時刻
        step_at = pc_at = saver_at = time.ticks_ms()
        while True:
            if pen:
                got = False
                r = pen.read(15 if stroke is None else 30)
                t = time.ticks_ms()
                while r is not None:
                    if r:
                        stroke = self.pen_step(stroke)
                        got = True
                        if time.ticks_diff(time.ticks_ms(), t) > 200:  # 描くのが追いつかなくても、画面には出す
                            break
                    r = pen.read(0)
                if got:
                    self.flush()
                if stroke is not None:
                    if time.ticks_diff(time.ticks_ms(), saver_at) < 500:
                        continue
                    saver_at = time.ticks_ms()
                    if not M5.in_saver():
                        continue
                    # 書いている途中でスリープした。線を終えて、下の M5.update で復帰を待つ
                    pen.keys(False, False, False, False)
                    stroke = self.pen_step(stroke)
            M5.update()
            if self.checking is not None and time.ticks_diff(time.ticks_ms(), step_at) > 100:
                step_at = time.ticks_ms()
                self.check_step()
                if self.checked and not self.zoom and not (pen and pen.near) and not M5.Touch.getCount() and \
                        not (self.sel or self.poly or self.shape or self.drag):
                    self.check_take()
            if self.pc and not self.zoom and not (pen and pen.near) and not M5.Touch.getCount() and not (self.shape or self.drag) and \
                    (time.ticks_diff(time.ticks_ms(), pc_at) > 100 or self.pc.busy()):
                pc_at = time.ticks_ms()
                self.pc_step()
            if self.tapped is not None and not self.zoom and self.cloud and self.checking is None and not (pen and pen.near) and \
                    time.ticks_diff(time.ticks_ms(), self.tapped) > 2500:
                self.send_page()
            if self.want and not self.zoom and self.checking is None and not (pen and pen.near):
                self.sync_start()
            # ペンを近づけている間は、紙に触れた手のひらを押したことにしない
            down = M5.Touch.getCount() > 0 and not (pen and pen.near)
            if down and not last_touch:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                if pen and (raw_touch or time.ticks_diff(time.ticks_ms(), near_at) <= 500):
                    pass  # ペンを離す前から置いていた手か、離した直後の手
                elif y < self.BAR:
                    if self.hit(x, y):
                        self.bar_touch(x, y)
                        down = False
                elif not pen:
                    stroke = self.finger_draw(x, y)
                else:
                    self.finger_tap(x, y)
                    down = M5.Touch.getCount() > 0
            if pen and pen.near:
                near_at = time.ticks_ms()
            last_touch = down
            raw_touch = M5.Touch.getCount() > 0
            if not pen:
                time.sleep_ms(10)

    def finger_tap(self, x, y):
        """ペンのある Kindle: 紙を指で短く触ったときだけ、そこの部品を動かす。手のひらは、長い・動く・ペンが近づく、で見分ける"""
        t = time.ticks_ms()
        far = False
        dx = dy = 0
        while M5.Touch.getCount() > 0:
            dx, dy = (M5.Touch.getX() - x) * self.S, (M5.Touch.getY() - y) * self.S
            self.pen.read(10)
            far = far or dx * dx + dy * dy > (3 * self.dpmm) ** 2
            if self.pen.near or M5.Touch.getCount() > 1 or time.ticks_diff(time.ticks_ms(), t) > 700:
                return
            M5.update()
        if far:  # 紙を上か下へなぞった: 紙をずらす・戻す
            up = dy < 0
            if INK2 and abs(dy) > 25 * self.dpmm and abs(dy) > 3 * abs(dx) and up != bool(sheet.dy) and not (self.zoom and not self.zoom["write"]):
                self.poly_commit()
                self.sel_clear()
                self.shift(up)
            return
        x, y = int(x * self.S), int(y * self.S) - sheet.dy
        if y >= self.SH:
            return
        at = self.band_at(x, y)
        if at:
            self.band_tap(at)
            return
        g = self.part_at(x, y)
        if g:
            self.part_tap(g)
            return
        i = self.image_at(x, y)
        if i is not None:
            self.sel_clear()
            self.zoom_open(i)

    def pen_step(self, stroke):
        pen = self.pen
        if not pen.touch:
            if stroke is not None:
                self.end_stroke(stroke)
            return None
        p = _lcd.view_xy(*pen.fb())
        if p is None:
            return stroke
        x, y = p
        if stroke is None:
            if y < self.top:
                key = self.hit(int(x / self.S), int(y / self.S))
                if key:
                    while pen.touch:
                        pen.read(50)
                    self.press(key)
                return None
        return self.step(stroke, x, max(y, self.top) - sheet.dy, self.eraser or pen.rubber or pen.side, pen.pressure())

    def step(self, stroke, x, y, er, pressure):
        """ペンか指が、紙の (x, y)（ドット）にある。段のあるページの、押すと動く所から始まったときは、動くまで線にしない（動かさずに離せば band_tap）。
        そのときの stroke は ["wait", 何か, 始めた時刻, 点の並び]"""
        if stroke is None:
            at = ("none",) if self.zoom and not self.zoom["write"] or y >= self.SH else self.band_at(x, y)
            if not at and pressure is None and not er and self.tool in LINES:  # ペンの無い Kindle
                i = self.image_at(x, y)
                at = None if i is None else ("image", i)
            if at:
                return ["wait", at, time.ticks_ms(), [(x, y, er, pressure)]]
        elif stroke[0] == "wait":
            pts = stroke[3]
            if pts is None:
                return stroke
            pts.append((x, y, er, pressure))
            if (x - pts[0][0]) ** 2 + (y - pts[0][1]) ** 2 > ((1.5 if pressure is not None else 3) * self.dpmm) ** 2:
                if stroke[1][0] in ("add", "none"):  # 紙の外
                    stroke[3] = None
                    return stroke
                stroke = None
                for v in pts:
                    stroke = self.write(stroke, *v)
            elif len(pts) > 200:
                del pts[1:-1]
            return stroke
        y = min(y, self.SH - 1)  # 紙をずらしているときは、紙の下端より下がある
        return self.write(stroke, x, y, er, pressure)

    def write(self, stroke, x, y, er, pressure):
        if self.form():
            if stroke is None:
                self.sel_clear()
            return self.form_step(stroke, x, y, er, pressure)
        if stroke is None:
            if er:
                self.sel_clear()
            if not er and self.tool not in LINES:
                stroke = ["shape"]
                self.shape_begin(x, y)
                return stroke
            stroke = [1 if er else 0, array("h"), er, {}]
        if stroke[0] == "shape":
            self.shape_move(x, y)
            return stroke
        self.add_point(stroke, x, y, pressure)
        return stroke

    def add_point(self, stroke, x, y, pressure):
        pts = stroke[1]
        x = min(x, self.edge())
        r4 = self.radius4(pressure, stroke[2])
        if stroke[2]:
            self.erase_at(x, y, r4, stroke[3])
            pts.extend((x, y, r4))
            return
        n = len(pts)
        col = self.line_col()
        if self.edging():
            self.edge_point(pts, x, y, pts[2] if n else r4)
            return
        if n and col == self.mcol:
            r4 = pts[2]  # 蛍光ペンは、書き始めの太さのまま（SVG でも 1 本の線は 1 つの太さ）
        if n:
            dx, dy = x - pts[n - 3], y - pts[n - 2]
            if dx * dx + dy * dy < 4:  # 1 ドット程度しか動いていなければ足さない（点が増えすぎないように）
                return
            self.draw_st((col, array("h", [pts[n - 3], pts[n - 2], pts[n - 1], x, y, r4])), 4)
        else:
            self.draw_st((col, array("h", [x, y, r4])), 4)
        pts.extend((x, y, r4))

    # 縁取り: ふち（太い線）と中（細い線）の 2 本を 1 つのグループにする。続けて書いた分は、ふちを全部、中より下に置く
    # （交わった所にふちの線が残らず、袋文字になる）

    def edge_w(self):
        return int(EDGE_MM * self.dpmm * 4) + 2

    def edge_point(self, pts, x, y, r4):
        n, w = len(pts), r4 + self.edge_w()
        if n and (x - pts[n - 3]) ** 2 + (y - pts[n - 2]) ** 2 < 4:
            return
        pts.extend((x, y, r4))
        self.draw_st((self.hcol, array("h", [pts[max(0, n - 3)], pts[max(0, n - 3) + 1], w, x, y, w])), 4)
        k, far = n, (w / 2) ** 2  # いま引いたふちに隠れた、手前の中を引き直す
        while k > 0 and (pts[k] - x) ** 2 + (pts[k + 1] - y) ** 2 < far:
            k -= 3
        self.draw_st((self.ecol, pts[k:]), 4)

    def edge_end(self, pts):
        w = self.edge_w()
        halo = array("h", pts)
        for k in range(2, len(halo), 3):
            halo[k] += w
        old, run, now = self.page.strokes, self.edge_run, time.ticks_ms()
        g = run[1] if run and run[0] is self.page and time.ticks_diff(now, run[2]) < EDGE_JOIN and old and grp(old[-1][0]) == run[1] else 0
        at = min([i for i, st in enumerate(old) if grp(st[0]) == g]) if g else len(old)
        g = g or self.new_group()
        self.edge_run = self.page, g, now
        mark = g << 4
        self.page.strokes = old[:at] + [(self.hcol | mark, halo)] + old[at:] + [(self.ecol | mark, pts)]
        self.page.rewrite()
        self.undo.append(("all", old))
        x0, y0, x1, y1 = bbox(halo)
        self.repaint(x0 - 2, y0 - 2, x1 + 2, y1 + 2, 3)

    def with_halo(self, hits):
        """消す線の番号に、その線のふち（ふちなら、その線）を足す"""
        sts, own = self.page.strokes, {}
        key = lambda st: (grp(st[0]), len(st[1]), st[1][0], st[1][1], st[1][-3], st[1][-2])
        halos = [i for i, st in enumerate(sts) if inksvg.role_of(st[0]) == "halo"]
        if not halos:
            return hits
        hit = set(key(sts[i]) for i in hits)
        ks = set(key(sts[i]) for i in halos) & hit
        return [i for i, st in enumerate(sts) if i in hits or not inksvg.is_item(st[0]) and not is_locked(st[0]) and key(st) in ks]

    def end_stroke(self, stroke):
        if stroke[0] == "wait":
            if stroke[3] and time.ticks_diff(time.ticks_ms(), stroke[2]) < 1000:
                self.band_tap(stroke[1])
            return
        if stroke[0] == "idle":
            _i, x, y, t, moved = stroke
            g = 0 if moved or time.ticks_diff(time.ticks_ms(), t) > 1000 else self.part_at(x, y)
            if g:
                self.part_tap(g)
            return
        if stroke[0] == "shape":
            self.shape_end()
            return
        if stroke[2]:
            self.finish_erase(stroke[3])
            return
        self.touched = True
        if len(stroke[1]) >= 3 and self.edging():
            self.edge_end(stroke[1])
        elif len(stroke[1]) >= 3:
            st = (self.line_col(), stroke[1])
            form, marks = self.form(), self.marks()
            self.page.append(st)
            if form:
                self._form[1] += 1  # 部品は変わっていない
            if marks:
                self._marks[1] += 1
            self.undo.append(("add", st))

    def finger_draw(self, x, y):
        """ペンの無い Kindle: 指で書く（論理座標を画面のドットにする）。"""
        stroke = None
        while M5.Touch.getCount() > 0:
            x, y = int(M5.Touch.getX() * self.S), int(M5.Touch.getY() * self.S)
            stroke = self.step(stroke, x, max(self.top, y) - sheet.dy, self.eraser, None)
            self.flush()
            M5.update()
        if stroke:
            self.end_stroke(stroke)
        return None

    def demo(self):
        """試験用: 線をいくつか書いてみる（INKNOTE_DEMO=1）。"""
        import math

        for k in range(5):
            stroke = [0, array("h"), False, {}]
            for i in range(120):
                t = i / 119
                x = int(self.SW * (0.1 + 0.8 * t))
                y = int(self.top + self.SH * (0.08 + 0.12 * k) + 40 * math.sin(t * 12 + k))
                self.add_point(stroke, x, y, 0.5 + 0.5 * math.sin(t * 3.14))
            self.end_stroke(stroke)
        er = [1, array("h"), True, {}]
        for i in range(30):
            self.add_point(er, int(self.SW * 0.5), int(self.top + self.SH * (0.30 + 0.004 * i)), 1.0)
        self.end_stroke(er)
        self.do_undo()
        self.do_undo()
        self.flush()


def _demo_shapes(self):
    """試験用: 図形とスタンプを一通り描く（INKNOTE_DEMO=shapes）。"""
    W, H, t = self.SW, self.SH, self.top
    for tool, a, b in (("line", (0.08, 0.06), (0.45, 0.07)), ("rect", (0.55, 0.04), (0.92, 0.16)),
                       ("circle", (0.25, 0.32), (0.38, 0.32)), ("ellipse", (0.55, 0.24), (0.92, 0.40))):
        self.tool = tool
        self.shape_begin(int(W * a[0]), int(t + H * a[1]))
        for i in range(1, 11):
            f = i / 10
            self.shape_move(int(W * (a[0] + (b[0] - a[0]) * f)), int(t + H * (a[1] + (b[1] - a[1]) * f)))
            time.sleep_ms(80)
        self.shape_end()
    self.tool = "poly"
    for px, py in ((0.1, 0.5), (0.4, 0.45), (0.45, 0.65), (0.15, 0.7), (0.105, 0.502)):
        self.shape_begin(int(W * px), int(t + H * py))
        self.shape_end()
    self.tool = "stamp"
    for i in range(len(STAMPS)):
        self.stamp_i = i
        x, y = int(W * (0.1 + 0.11 * i)), int(t + H * 0.8)
        self.shape_begin(x, y)
        self.shape_end()
    self.tool = "pen"
    self.flush()


Note.demo_shapes = _demo_shapes


def _demo_select(self):
    """試験用: 選択して動かす・回す・大きくする・囲んで選んで消す（INKNOTE_DEMO=select）。"""
    W, H, t = self.SW, self.SH, self.top

    def drag(a, b, steps=6):
        self.shape_begin(int(a[0]), int(a[1]))
        for i in range(1, steps + 1):
            f = i / steps
            self.shape_move(int(a[0] + (b[0] - a[0]) * f), int(a[1] + (b[1] - a[1]) * f))
            time.sleep_ms(110)
        self.shape_end()

    shots = os.getenv("M5K_SHOTS")
    n = [0]

    def shot():
        if shots:
            n[0] += 1
            M5.snapshot("%s/demo%02d.pgm" % (shots, n[0]))

    self.tool = "select"
    # 直線の真ん中を触って選び、下へ動かす
    p = (W * 0.27, t + H * 0.065)
    drag(p, p, 1)
    shot()
    drag(p, (W * 0.27, t + H * 0.45))
    # 四角を選んで回す
    q = (W * 0.55, t + H * 0.10)
    drag(q, q, 1)
    shot()
    x0, y0, x1, y1 = self.sel["box"]
    hs, _hr = self.sel_handles(self.sel["box"])
    drag(hs["rotate"], (x1 + 100, (y0 + y1) / 2))
    # 楕円を選んで大きくする
    e = (W * 0.55, t + H * 0.32)
    drag((W * 0.10, t + H * 0.95), (W * 0.10, t + H * 0.95), 1)  # 何も無い所を触って選ぶのをやめる
    drag(e, e, 1)
    shot()
    hs, _hr = self.sel_handles(self.sel["box"])
    drag(hs["scale"], (hs["scale"][0] + 60, hs["scale"][1] + 60))
    # スタンプの列を囲んで選び、削除
    drag((W * 0.95, t + H * 0.98), (W * 0.95, t + H * 0.98), 1)
    lasso = [(W * 0.05, t + H * 0.76), (W * 0.95, t + H * 0.76), (W * 0.95, t + H * 0.86), (W * 0.05, t + H * 0.86),
             (W * 0.05, t + H * 0.765)]
    self.shape_begin(int(lasso[0][0]), int(lasso[0][1]))
    for x, y in lasso[1:]:
        self.shape_move(int(x), int(y))
        time.sleep_ms(80)
    self.shape_end()
    shot()
    print("demo: lasso selected", self.sel and len(self.sel["idx"]))
    if os.getenv("INKNOTE_DEMO_OPS"):
        idx = self.sel["idx"]
        gid = self.new_group()
        self.set_cols(lambda c: (c & ~C_GROUP) | (gid << 4))
        self.sel_clear()
        # グループの 1 つ（星）を触ると、全部選ばれる
        star = (W * 0.1, t + H * 0.8 - 7 * self.dpmm)
        drag(star, star, 1)
        print("demo: group pick", len(self.sel["idx"]), "of", len(idx))
        self.set_cols(lambda c: c | C_LOCK)
        sel = self.sel["idx"]
        self.sel_clear()
        self.sel_show(sel)
        shot()
        # ロック中は動かない
        drag(star, (star[0], star[1] - 300))
        print("demo: locked moved?", self.page.strokes[sel[0]][1][1] != int(star[1]))
        self.erase_at(int(star[0]), int(star[1]), 40, {}) 
        self.sel_clear()
        self.sel_show(sel)
        self.clip_put(sel)  # コピー
        self.sel_clear()
        self.clip_paste()  # 同じページに貼る（5 mm ずれる）
        shot()
        pasted = self.sel["idx"]
        self.clip_put(pasted)  # 切り取り
        self.sel_delete_now(pasted)
        self.press("next")  # 新しいページ
        self.clip_paste()
        shot()
        self.press("prev")
        shot()
        print("demo: pages", self.pages, "strokes", len(self.page.strokes))
        return
    self.sel_delete()
    self.flush()
    shot()


Note.demo_select = _demo_select


def main():
    note = Note()
    try:
        note.run()
    finally:
        try:
            if note.zoom:
                note.zoom_close(False)
            note.leave_page(False)
            if note.pc:  # 先に Bluetooth を返す（スマホ経由で送るかもしれない）
                note.pc.close()
                note.pc = None
            note.cloud_push()
        finally:
            if note.pen:
                note.pen.close()
            if note.pc:
                note.pc.close()


main()
