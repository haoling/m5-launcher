# 付箋ボード（Kindle。Kindle Scribe のペンで書く。ペンの無い Kindle では指で書く）
#
#   ┌──────────────────────────────────────────┐
#   │[＜][終了][全体][付箋][板:入][つなぐ][消][戻す][残像][≡]│ ← 上の帯（指でもペンでも押せる）
#   ├──────────────────────────────────────────┤
#   │   ┌────┐                                 │
#   │   │付箋 │──────┐                          │ ← 大きな板（画面 3 x 3 枚分）の一部を見ている
#   │   └────┘      ▼                          │
#   │            ┌────┐                        │
#   │            │付箋 │                        │
#   └──────────────────────────────────────────┘
#
# ペンがあるとき（Scribe）:
# - ペンで付箋の上に書くと、その付箋に書き込む（付箋を動かすと字も一緒に動く）
# - ペンで付箋の無い所に書くと、板に直接書く。[板:入] / [板:切] で、板に書けるかどうかを切り替える
#   （切にしておくと、付箋の外にはみ出しても板が汚れない）
# - ペンのお尻（消しゴム）かサイドボタンを押しながら、または [消] を押してからなぞると、触れた線を消す
# - 指で付箋を引きずると付箋が動き、つないだコネクタも付いてくる。付箋の無い所を引きずると板が動く
# - 付箋の右下の印を触ると、手書きノートでその付箋を大きく開く（方眼などの紙も選べて、付箋ごとに残る）
# - 指で付箋のほかの所を軽く触ると、付箋のメニュー（つなぐ・大きさ・消す）。コネクタを触ると、コネクタのメニュー（矢印・消す）
# - 貼った画像を指で軽く触ると、全画面で出す（手書きノートで開く。そこから書き込める）。付箋・画像のメニューは指の長押しでも出る
# - ペンを近づけている間と、その前から置いていた手は無視する。[＜] で上の帯を縮めると、指の長押しかペンでしか開かない
# - [残像] で、画面を全部書き直して残像を消す
# ペンが無いとき（Oasis・Colorsoft）: [描く] / [手] を切り替える。[描く] では指で書き、[手] では上の指の操作になる。
#
# - [付箋] を押してから板を触ると、そこに付箋を貼る。[つなぐ] を押してから付箋を 2 つ順に触ると、コネクタでつなぐ
# - [全体] で板の全体を見る（そこで触った所に寄る。付箋を引きずって並べ替えもできる）
# - コネクタは、付箋どうしの位置から、横か縦に折れる線を毎回引き直す（付箋を動かすと自動で付いてくる）
# - 板は /sd/boards/001/ に、board.json（付箋とコネクタ）と ink.bin（板に直接書いた線）で持つ。付箋の中身は
#   notes/<id>.ink で、手書きノートのページと同じ形式（付箋は手書きノートのページと同じ縦横比で、付箋の幅 = ページの幅）。
#   全体を見たときと終わるときに /sd/boards/001.jpg（全体の画像）も書くので、ファイルサーバーアプリで PC から見られる
# - 手書きノートと共通のクリップボード（/sd/config/inkclip.ink・inkclip.json）: 付箋のメニューから、中身をコピー・
#   クリップボードから貼り付けができる。≡ の「クリップボードの画像を貼る」で、画像だけを板に貼れる（縦横比を画像に合わせ、
#   紙も影も無い付箋として持つ）。画像の中身は notes/img-<番号>（手書きノートと同じ）
#
# 座標: 板の上は 0.1 mm を 1 とする（機種の細かさによらない）。板の線の太さ（半径）は 0.01 mm を 1。
# 画面に出すときに、スプライトのドット（手書きノートと同じく画面の細かさのまま）に直して _lcd.ink で描く。
import json
import os
import sys
import time
from array import array

import M5
import _lcd
from pen import PEN_CONF, Pen, find_pen, fit_affine, load_json, save_json, sd_path

BLACK = 0x000000
WHITE = 0xFFFFFF
SIM = os.getenv("M5K_SIM") == "1"
DIR = "/sd/boards/001"
NOTE_DIR = DIR + "/notes"  # 付箋の中身: <id>.ink（手書きノートのページと同じ形式）
CONF = "/sd/config/board.json"

WIDTHS = (("細", 12), ("中", 22), ("太", 40))  # 線の太さの名前と半径（0.01 mm）
ERASER_R = 120  # 消しゴムの半径（0.01 mm）
NOTE_SIZES = (("小", 380), ("中", 520), ("大", 760))  # 付箋の幅（0.1 mm）。高さは手書きノートのページの縦横比で決める
CLIP = "/sd/config/inkclip.ink"  # 手書きノートと共通のクリップボード（INK1 形式）
STYLES = "/sd/config/inkstyles.json"  # 手書きノートの、線の見た目の表
CLIP_IMG = "/sd/config/inkclip-img"  # クリップボードの画像の中身
CLIP_META = "/sd/config/inkclip.json"
ARROWS = ("→", "↔", "なし")  # コネクタの矢印（0: 先だけ、1: 両端、2: なし）
LINK_R = 35  # コネクタの太さ（半径、0.01 mm）
PAPERS = {"lines": 8, "grid": 5, "dots": 5}  # 付箋の紙の模様の間（ページの mm）。手書きノートと同じ
OPEN_R = 80  # 付箋の右下の、大きく開く印の大きさ（0.1 mm）
HOLD = 600  # 縮めた帯を、指の長押しで開く時間（ミリ秒）
DOT_STEP = 100  # 板の点の間隔（0.1 mm）

# 線の記録: 持ち主（0 = 板、ほか = 付箋の id）、色（0 = 黒）、点の数、点（x, y, r）の並び（int16）。
# 付箋の線は付箋の左上からの位置で持つ


def mkdirs(p):
    cur = ""
    for part in p.strip("/").split("/"):
        cur += "/" + part
        try:
            os.mkdir(sd_path(cur))
        except OSError:
            pass


_bb = {}


def bbox(pts):
    """線の囲み (x0, y0, x1, y1)（線と同じ単位、太さ込み）。線の点は書き終えたら変えないので、覚えておく。"""
    k = id(pts)
    b = _bb.get(k)
    if b is not None and b[0] is pts:
        return b[1]
    x0 = y0 = 1 << 20
    x1 = y1 = r = -(1 << 20)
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
    r = r // 10 + 2  # 0.01 mm → 0.1 mm
    b = (x0 - r, y0 - r, x1 + r, y1 + r)
    _bb[k] = (pts, b)
    return b


def corners(pts):
    """画像の枠（4 つの角の点）の (x0, y0, x1, y1)"""
    xs, ys = [pts[i] for i in range(0, len(pts), 3)], [pts[i] for i in range(1, len(pts), 3)]
    return min(xs), min(ys), max(xs), max(ys)


def copy_file(src, dst):
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(data)


def seg_dist2(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    ex, ey = ax + t * dx - px, ay + t * dy - py
    return ex * ex + ey * ey


class Note:
    __slots__ = ("id", "x", "y", "w", "h", "paper", "pic")

    def __init__(self, id, x, y, w, h, paper="plain", pic=False):
        self.id, self.x, self.y, self.w, self.h, self.paper = id, x, y, w, h, paper
        self.pic = pic  # 板に貼った画像か（縦横比は画像のもの）

    def has(self, x, y):
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def to_json(self):
        return {"id": self.id, "x": self.x, "y": self.y, "w": self.w, "h": self.h, "paper": self.paper, "pic": self.pic}


def route(a, b):
    """付箋 a から b へのコネクタの折れ線 [(x, y), ...]（板の座標）。離れている向きの辺から出て、横か縦に 1 回折れる。"""
    acx, acy = a.x + a.w // 2, a.y + a.h // 2
    bcx, bcy = b.x + b.w // 2, b.y + b.h // 2
    gapx = max(b.x - (a.x + a.w), a.x - (b.x + b.w))  # 横のすき間（重なっていれば負）
    gapy = max(b.y - (a.y + a.h), a.y - (b.y + b.h))
    if gapx > 0 and gapx >= gapy:
        if bcx > acx:
            sx, ex = a.x + a.w, b.x
        else:
            sx, ex = a.x, b.x + b.w
        mx = (sx + ex) // 2
        if abs(acy - bcy) < 20:
            y = (max(a.y, b.y) + min(a.y + a.h, b.y + b.h)) // 2 if gapy < 0 else acy
            return [(sx, y), (ex, y)]
        return [(sx, acy), (mx, acy), (mx, bcy), (ex, bcy)]
    if gapy > 0:
        if bcy > acy:
            sy, ey = a.y + a.h, b.y
        else:
            sy, ey = a.y, b.y + b.h
        my = (sy + ey) // 2
        if abs(acx - bcx) < 20:
            x = (max(a.x, b.x) + min(a.x + a.w, b.x + b.w)) // 2 if gapx < 0 else acx
            return [(x, sy), (x, ey)]
        return [(acx, sy), (acx, my), (bcx, my), (bcx, ey)]
    return [(acx, acy), (bcx, bcy)]  # 重なっている


class Board:
    def __init__(self):
        M5.Lcd.setRotation(0)
        sw_, sh_, dpi = M5.screen_size()
        self.W, self.H = max(540, (960 * sw_ // sh_) // 4 * 4), 960
        M5.set_logical(self.W, self.H)
        self.SW, self.SH, _pw, _ph = _lcd.geom()
        self.S = self.SH / self.H  # 論理座標 1 = スプライトの何ドットか
        self.dpmm = dpi / 25.4 * (self.SW / sw_)  # スプライトの 1 mm のドット数
        self.BAR = 64
        self.top = int(self.BAR * self.S) + 2
        self.color = hasattr(_lcd, "is_color") and _lcd.is_color()
        self.note_bg = 0xFFF2A8 if self.color else WHITE
        self.conf = load_json(CONF)
        self.width_i = int(self.conf.get("width", 0)) % len(WIDTHS)
        self.thin = bool(self.conf.get("thin"))  # 上の帯を縮めているか
        self.styles, self.looks = [], {}
        self.item_keys, self.item_bad = {}, set()  # 画像の絵（番号と大きさ → _lcd.item_* の番号）と、出せなかったもの
        if hasattr(_lcd, "item_img"):
            _lcd.item_clear()  # 前に開いたアプリの絵が、同じ番号で残っている
        mkdirs(NOTE_DIR)
        self.load()
        self.clean_images()
        path = find_pen()
        self.pen_path = path
        self.pen = None
        if path and not SIM:
            try:
                self.pen = Pen(path)
            except OSError as e:
                print("board: pen open failed", e)
        self.hand = self.pen is None and bool(self.conf.get("hand", False))  # ペンが無いとき: 指で動かす（True）/ 書く（False）
        self.eraser = False
        self.mode = None  # "add"（付箋を貼る）/ "link"（つなぐ）
        self.link_from = None
        self.over = False  # 全体を見ているか
        self.undo = []
        self.buttons = []
        self.vis = []  # いま画面に出ている線: (持ち主, 線の番号, 画面の点, 画面の囲み)
        self.dirty_jpg = False

    # ---------------------------------------------------------------- 読み書き

    def load(self):
        d = load_json(DIR + "/board.json")
        # 板の大きさ: 初めて作るときに、この画面 3 x 3 枚分
        self.bw = int(d.get("w") or 3 * self.SW / self.dpmm * 10)
        self.bh = int(d.get("h") or 3 * (self.SH - self.top) / self.dpmm * 10)
        self.notes = [Note(n["id"], n["x"], n["y"], n["w"], n["h"], n.get("paper") or "plain", bool(n.get("pic"))) for n in d.get("notes", [])]
        self.links = [[l["a"], l["b"], l.get("arrow", 0)] for l in d.get("links", [])]
        self.next_id = int(d.get("next", 1))
        for n in self.notes:
            self.next_id = max(self.next_id, n.id + 1)
        self.board_ink = bool(d.get("board_ink", True))
        v = d.get("view")
        if v is None:  # 初めて: 板の真ん中から（どの向きにも広げられるように）
            vw, vh = self.SW / self.dpmm * 10, (self.SH - self.top) / self.dpmm * 10
            v = [(self.bw - vw) / 2, (self.bh - vh) / 2]
        self.vx, self.vy = int(v[0]), int(v[1])
        self.strokes = []  # (持ち主, 色, 点)
        try:
            with open(DIR + "/ink.bin", "rb") as f:
                data = f.read()
        except OSError:
            data = b""
        if data[:4] == b"BRD1":
            a = array("h", data[4:])
            i = 0
            while i + 3 <= len(a):
                owner, col, n = a[i], a[i + 1], a[i + 2]
                pts = a[i + 3:i + 3 + n * 3]
                i += 3 + n * 3
                if len(pts) != n * 3:
                    break
                self.strokes.append((owner, col, pts))
        for n in self.notes:
            self.load_note_page(n.id)

    def look(self, no):
        """手書きノートで付けた色（見た目の番号）の見せ方（手書きノートと同じ）。線は (濃さ, 蛍光ペンか)、
        画像は ("image", 中身の番号, 不透明度, 全画面で出せるか)、板に出さないもの（文字・隠したもの・部品）は ()。黒・白・知らない番号なら None"""
        if not no or not hasattr(_lcd, "ink2"):
            return None
        if no not in self.looks:
            if no > len(self.styles):  # 手書きノートで増えた分も読む（1 行に 1 つ、足すだけの表）
                try:
                    with open(STYLES, "rb") as f:
                        self.styles = f.read().split(b"\n")[:-1]
                except OSError:
                    pass
            v = None
            try:
                a = json.loads(self.styles[no - 1])
                if a[:1] == "<":
                    v = ()
                    e = a.index(">")
                    if a[:6] == "<image" and ' display="none"' not in a:
                        o = a.find(' opacity="')
                        al = float(a[o + 10:a.index('"', o + 10)]) if 0 <= o < e else 1.0
                        v = "image", a[e + 1:], max(0, min(255, round(al * 255))), 'ink:role="mosaic"' not in a[:e]
                    self.looks[no] = v
                    return v
                c = a[a.index(' stroke="#') + 10:][:6]
                lum = (int(c[:2], 16) * 77 + int(c[2:4], 16) * 151 + int(c[4:], 16) * 28) >> 8
                if 'ink:t="marker"' in a:
                    v = min(200, max(130, lum + (255 - lum) // 2)), True
                elif 40 <= lum < 250:
                    v = min(175, lum), False
            except (ValueError, IndexError):
                pass
            self.looks[no] = v
        return self.looks[no]

    def image(self, st):
        """線の記録 st が画像なら、look の値。違えば None"""
        v = self.look(st[1] >> 16)
        return v if v and v[0] == "image" else None

    def images_of(self, sts):
        """画像の中身の番号"""
        return set(v[1] for v in [self.image(st) for st in sts] if v)

    def clean_images(self):
        """どの付箋にも無くなった画像の中身を消す（始めるときだけ。動いている間は [戻す] で戻るかもしれない）"""
        used = self.images_of(self.strokes)
        if max([0] + [st[1] >> 16 for st in self.strokes]) > len(self.styles):
            return  # 見た目の表が読めず、どれを使っているか分からない
        for f in os.listdir(sd_path(NOTE_DIR)):
            if f.startswith("img-") and f[4:] not in used:
                os.remove(sd_path(NOTE_DIR + "/" + f))

    def draw_image(self, v, x0, y0, x1, y1, box, mode):
        """画像 v を (x0, y0)-(x1, y1) に、付箋の中 box からはみ出さないように描く"""
        cx, cy = max(0, box[0]), max(self.top, box[1])
        cw, ch = min(self.SW, box[2]) - cx, min(self.SH, box[3]) - cy
        if cw <= 0 or ch <= 0 or x1 - x0 < 2 or y1 - y0 < 2:
            return
        k = (v[1], x1 - x0, y1 - y0)
        key = self.item_keys.setdefault(k, len(self.item_keys) + 1)
        ok = _lcd.item_has(key)
        if not ok and key not in self.item_bad:
            try:
                with open("%s/img-%s" % (NOTE_DIR, v[1]), "rb") as f:
                    ok = _lcd.item_img(key, f.read(), x1 - x0, y1 - y0)
            except (OSError, MemoryError) as e:
                print("board: image", repr(e))
            if not ok:
                self.item_bad.add(key)
        _lcd.ink_clip(cx, cy, cw, ch)
        if ok:
            _lcd.item_draw(key, x0, y0, v[2], mode)
        else:  # 出せない画像は、枠だけ
            _lcd.ink(array("h", [x0, y0, 6, x1, y0, 6, x1, y1, 6, x0, y1, 6, x0, y0, 6]), BLACK, mode)
        _lcd.ink_clip()

    def image_at(self, sx, sy):
        """画面の (sx, sy) に、全画面で出せる画像があれば (付箋, 付箋の中の何番目か)"""
        if self.over or self.mode is not None:
            return None
        n = self.note_at(*self.to_board(sx, sy))
        if n is None:
            return None
        x0, y0 = self.to_scr(n.x, n.y)
        f = self.SW / (n.w * self.k())
        x, y = (sx - x0) * f, (sy - y0) * f + self.top  # 付箋の中（ページのドット）
        mine = [st for st in self.strokes if st[0] == n.id]
        for i in range(len(mine) - 1, -1, -1):
            v = self.image(mine[i])
            if v:
                a, b, c, d = corners(mine[i][2])
                if a <= x <= c and b <= y <= d:
                    return (n, i) if v[3] else None
        return None

    def note_path(self, nid):
        return "%s/%d.ink" % (NOTE_DIR, nid)

    def load_note_page(self, nid):
        """付箋の中身（手書きノートのページと同じ INK1 形式。点はページのスプライトのドット）を読む。"""
        try:
            with open(self.note_path(nid), "rb") as f:
                data = f.read()
        except OSError:
            return
        if data[:4] != b"INK1" or len(data) < 8:
            return
        head = array("h", data[4:8])
        fw, fh = head[0] or self.SW, head[1] or self.SH
        a = array("h", data[8:])
        sx, sy = self.SW / fw, self.SH / fh
        i = look = 0
        while i + 2 <= len(a):
            col, n = a[i], a[i + 1]
            pts = a[i + 2:i + 2 + n * 3]
            i += 2 + n * 3
            if len(pts) != n * 3:
                break
            if n == 0:  # 手書きノートの、線の見た目の記録
                look = col
                continue
            col = (col & 0x7FFF) | (max(0, look) << 16)  # 見た目の番号は、書き戻すために持っておくだけ
            look = 0
            if fw != self.SW or fh != self.SH:
                pts = array("h", [int(pts[k] * (sx if k % 3 != 1 else sy)) for k in range(len(pts))])
            self.strokes.append((nid, col, pts))

    def save(self):
        d = {"v": 1, "w": self.bw, "h": self.bh, "next": self.next_id, "board_ink": self.board_ink,
             "view": [int(self.vx), int(self.vy)],
             "notes": [n.to_json() for n in self.notes],
             "links": [{"a": a, "b": b, "arrow": ar} for a, b, ar in self.links]}
        save_json(DIR + "/board.json", d)

    @staticmethod
    def _rec(st):
        """板の線の記録（持ち主・色・点の数・点）。"""
        owner, col, pts = st
        return bytes(array("h", [owner, col & 0x7FFF, len(pts) // 3])) + bytes(pts)

    @staticmethod
    def _page_rec(st):
        """付箋の線の記録（手書きノートのページと同じ: 色・点の数・点）。"""
        _owner, col, pts = st
        rec = bytes(array("h", [col & 0x7FFF, len(pts) // 3])) + bytes(pts)
        return bytes(array("h", [col >> 16, 0])) + rec if col >> 16 else rec

    def _page_header(self):
        return b"INK1" + bytes(array("h", [self.SW, self.SH]))

    def append_stroke(self, st):
        self.strokes.append(st)
        owner = st[0]
        path = DIR + "/ink.bin" if owner == 0 else self.note_path(owner)
        new = True
        try:
            os.stat(sd_path(path))
            new = False
        except OSError:
            pass
        with open(path, "ab") as f:
            if new:
                f.write(b"BRD1" if owner == 0 else self._page_header())
            f.write(self._rec(st) if owner == 0 else self._page_rec(st))
        self.dirty_jpg = True

    def rewrite_strokes(self, owners=None):
        """線を書き直す。owners は書き直す持ち主（0 = 板、ほか = 付箋の id）の集まり。None なら全部。"""
        if owners is None:
            owners = {0} | {n.id for n in self.notes}
            try:
                for f in os.listdir(sd_path(NOTE_DIR)):
                    if f.endswith(".ink") and f[:-4].isdigit():
                        owners.add(int(f[:-4]))
            except OSError:
                pass
        for owner in owners:
            mine = [st for st in self.strokes if st[0] == owner]
            if owner == 0:
                path, head, rec = DIR + "/ink.bin", b"BRD1", self._rec
            else:
                path, head, rec = self.note_path(owner), self._page_header(), self._page_rec
            if not mine and owner != 0:
                try:
                    os.remove(sd_path(path))
                except OSError:
                    pass
                continue
            with open(path + ".new", "wb") as f:
                f.write(head)
                for st in mine:
                    f.write(rec(st))
            os.rename(sd_path(path + ".new"), sd_path(path))
        self.dirty_jpg = True

    def note(self, nid):
        for n in self.notes:
            if n.id == nid:
                return n
        return None

    # ---------------------------------------------------------------- 座標

    def k(self):
        """板の 1（0.1 mm）が、スプライトの何ドットか。"""
        return self.dpmm / 10 * self.zoom()

    def zoom(self):
        if not self.over:
            return 1.0
        z1 = self.dpmm / 10
        return min(self.SW / (self.bw * z1), (self.SH - self.top) / (self.bh * z1))

    def view_u(self):
        """見ている範囲の幅・高さ（板の座標）。"""
        k = self.k()
        return self.SW / k, (self.SH - self.top) / k

    def origin(self):
        """板の (0, 0) が、スプライトのどこか。"""
        k = self.k()
        if self.over:
            return (self.SW - self.bw * k) / 2, self.top
        return -self.vx * k, self.top - self.vy * k

    def to_scr(self, x, y):
        k = self.k()
        ox, oy = self.origin()
        return int(x * k + ox), int(y * k + oy)

    def to_board(self, sx, sy):
        k = self.k()
        ox, oy = self.origin()
        return (sx - ox) / k, (sy - oy) / k

    def clamp_view(self):
        vw, vh = self.view_u()
        self.vx = int(max(0, min(self.bw - vw, self.vx)))
        self.vy = int(max(0, min(self.bh - vh, self.vy)))

    def scr_pts(self, pts, bx, by):
        """板の線（持ち主の左上 bx, by から）を、スプライトのドットの array にする。"""
        k = self.k()
        ox, oy = self.origin()
        ox += bx * k
        oy += by * k
        rk = k * 0.4  # 0.01 mm → 0.25 ドット
        out = array("h", pts)
        for i in range(0, len(pts), 3):
            out[i] = int(pts[i] * k + ox)
            out[i + 1] = int(pts[i + 1] * k + oy)
            r = int(pts[i + 2] * rk)
            out[i + 2] = r if r > 2 else 2
        return out

    # ---------------------------------------------------------------- 描く

    def box(self, x0, y0, x1, y1, col, mode=2):
        """スプライトのドットの矩形を、紙の所（帯の下）だけ塗る。"""
        y0 = max(self.top, y0)
        if x1 > x0 and y1 > y0:
            _lcd.ink_fill(x0, y0, x1 - x0, y1 - y0, col, mode)

    def draw_note(self, n, mode=2, sel=False):
        x0, y0 = self.to_scr(n.x, n.y)
        x1, y1 = self.to_scr(n.x + n.w, n.y + n.h)
        k = self.k()
        sh = max(2, int(15 * k))  # 影 1.5 mm
        bd = max(1, int(3 * k)) if not sel else max(3, int(10 * k))
        if n.pic:
            bd = bd if sel else 1
            sh = 0
        self.box(x0 + sh, y0 + sh, x1 + sh, y1 + sh, BLACK, mode)
        self.box(x0, y0, x1, y1, BLACK, mode)
        self.box(x0 + bd, y0 + bd, x1 - bd, y1 - bd, self.note_bg, mode)
        f = (x1 - x0) / self.SW  # 付箋の中身（ページのドット）→ 画面のドット
        self.draw_paper(n.paper, x0 + bd, y0 + bd, x1 - bd, y1 - bd, f, mode)
        top = self.top
        for i, (owner, col, pts) in enumerate(self.strokes):
            if owner == n.id:
                look = self.look(col >> 16)
                if look == ():
                    continue
                if look and look[0] == "image":
                    a, b, c, d = corners(pts)
                    self.draw_image(look, int(x0 + a * f), int(y0 + (b - top) * f), int(x0 + c * f), int(y0 + (d - top) * f),
                                    (x0 + bd, y0 + bd, x1 - bd, y1 - bd), mode)
                    continue
                sp = array("h", pts)
                for j in range(0, len(pts), 3):
                    sp[j] = int(x0 + pts[j] * f)
                    sp[j + 1] = int(y0 + (pts[j + 1] - top) * f)
                    r = int(pts[j + 2] * f)
                    sp[j + 2] = r if r > 2 else 2
                if look:
                    _lcd.ink2(sp, look[0], mode, 255, 0, look[1])
                else:
                    _lcd.ink(sp, WHITE if col & 1 else BLACK, mode)
                self.vis.append((owner, i, sp))
        if not self.over and not n.pic:
            a, b, c, d = self.open_box(n)
            self.box(a, b, c, d, BLACK, mode)
            self.box(a + 2, b + 2, c - 2, d - 2, WHITE, mode)
            if b >= self.top:
                e, r4 = (c - a) // 4, max(4, int(self.dpmm * 0.3 * 2))
                _lcd.ink(array("h", [a + e, d - e, r4, c - e, b + e, r4]), BLACK, mode)
                _lcd.ink(array("h", [a + 2 * e, b + e, r4, c - e, b + e, r4, c - e, b + 2 * e, r4]), BLACK, mode)
                _lcd.ink(array("h", [a + e, b + 2 * e, r4, a + e, d - e, r4, a + 2 * e, d - e, r4]), BLACK, mode)

    def open_box(self, n):
        """付箋の右下の、大きく開く印（画面のドット）"""
        x1, y1 = self.to_scr(n.x + n.w, n.y + n.h)
        d = int(OPEN_R * self.k())
        return x1 - d, y1 - d, x1, y1

    def open_at(self, sx, sy):
        """(sx, sy) が大きく開く印の上なら、その付箋"""
        if self.over or self.mode is not None:
            return None
        n = self.note_at(*self.to_board(sx, sy))
        if n is None or n.pic:
            return None
        a, b, c, d = self.open_box(n)
        return n if a <= sx <= c and b <= sy <= d else None

    def draw_paper(self, kind, x0, y0, x1, y1, f, mode):
        """付箋の紙の模様。白と黒の点だけで描く（灰色を使うと、上に書くときに遅くなる）"""
        step = int(self.dpmm * PAPERS.get(kind, 0)) * f
        if step < 8 or not hasattr(_lcd, "ink2"):  # 細かすぎるときは出さない
            return
        top = max(self.top, y0)
        ys = [int(y0 + step * i) for i in range(1, int((y1 - y0) / step) + 1)]
        xs = [int(x0 + step * i) for i in range(1, int((x1 - x0) / step) + 1)]
        for y in ys:
            if not self.top <= y < min(y1, self.SH):
                continue
            if kind == "dots":
                for x in xs:
                    self.box(x, y, min(x + 2, x1), y + 2, BLACK, mode)
            else:
                _lcd.ink2(array("h", [x0, y, 2, x1 - 1, y, 2]), 170, mode)
        if kind == "grid" and top < y1:
            for x in xs:
                if 0 <= x < min(x1, self.SW):
                    _lcd.ink2(array("h", [x, top, 2, x, min(y1, self.SH) - 1, 2]), 170, mode)

    def link_pts(self, l):
        a, b = self.note(l[0]), self.note(l[1])
        if a is None or b is None:
            return None
        return route(a, b)

    def draw_link(self, l, mode=2):
        pts = self.link_pts(l)
        if not pts:
            return
        k = self.k()
        r4 = max(3, int(LINK_R * k * 0.4))
        sp = array("h")
        for x, y in pts:
            sx, sy = self.to_scr(x, y)
            sp.extend((sx, sy, r4))
        _lcd.ink(sp, BLACK, mode)
        heads = []
        if l[2] in (0, 1):
            heads.append((pts[-2], pts[-1]))
        if l[2] == 1:
            heads.append((pts[1], pts[0]))
        al = max(6, int(35 * k))  # 矢じり 3.5 mm
        for (px, py), (qx, qy) in heads:
            ex, ey = self.to_scr(qx, qy)
            dx, dy = qx - px, qy - py
            ln = (dx * dx + dy * dy) ** 0.5 or 1
            ux, uy = dx / ln, dy / ln
            for s in (1, -1):
                hx = ex - ux * al + s * uy * al * 0.55
                hy = ey - uy * al - s * ux * al * 0.55
                _lcd.ink(array("h", [ex, ey, r4, int(hx), int(hy), r4]), BLACK, mode)

    def draw_view(self, flash=False):
        """見ている所を全部描き直す。"""
        lcd = M5.Lcd
        mode = 1 if flash else 2
        self.vis = []
        if not self.over:
            self.clamp_view()
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            k = self.k()
            vw, vh = self.view_u()
            ox, oy = self.origin()
            vx0, vy0 = self.to_board(0, self.top)
            vx1, vy1 = vx0 + vw, vy0 + vh
            if self.over:
                # 板のふち
                x0, y0 = self.to_scr(0, 0)
                x1, y1 = self.to_scr(self.bw, self.bh)
                self.box(x0, y0, x1, y0 + 2, BLACK, mode)
                self.box(x0, y1 - 2, x1, y1, BLACK, mode)
                self.box(x0, y0, x0 + 2, y1, BLACK, mode)
                self.box(x1 - 2, y0, x1, y1, BLACK, mode)
            else:
                # 板の点（1 cm おき）
                d = max(2, int(self.dpmm * 0.4))
                gx = int(vx0 // DOT_STEP + 1) * DOT_STEP
                while gx < vx1:
                    gy = int(vy0 // DOT_STEP + 1) * DOT_STEP
                    while gy < vy1:
                        sx, sy = self.to_scr(gx, gy)
                        _lcd.ink_fill(sx - d // 2, sy - d // 2, d, d, BLACK, mode)
                        gy += DOT_STEP
                    gx += DOT_STEP
            # 板の線
            for i, (owner, col, pts) in enumerate(self.strokes):
                if owner != 0:
                    continue
                bx0, by0, bx1, by1 = bbox(pts)
                if bx1 < vx0 or bx0 > vx1 or by1 < vy0 or by0 > vy1:
                    continue
                sp = self.scr_pts(pts, 0, 0)
                _lcd.ink(sp, BLACK, mode)
                self.vis.append((0, i, sp))
            for l in self.links:
                self.draw_link(l, mode)
            for n in self.notes:
                if n.x + n.w < vx0 or n.x > vx1 or n.y + n.h < vy0 or n.y > vy1:
                    continue
                self.draw_note(n, mode, sel=(self.mode == "link" and n.id == self.link_from))
            if self.over:
                # 全体を見ているときは、さっきまで見ていた所を点線の枠で
                fx0, fy0 = self.to_scr(self.vx, self.vy)
                vw1 = self.SW / (self.dpmm / 10)
                vh1 = (self.SH - self.top) / (self.dpmm / 10)
                fx1, fy1 = self.to_scr(self.vx + vw1, self.vy + vh1)
                for x in range(fx0, fx1, 12):
                    self.box(x, fy0, x + 6, fy0 + 2, BLACK, mode)
                    self.box(x, fy1 - 2, x + 6, fy1, BLACK, mode)
                for y in range(fy0, fy1, 12):
                    self.box(fx0, y, fx0 + 2, y + 6, BLACK, mode)
                    self.box(fx1 - 2, y, fx1, y + 6, BLACK, mode)
            self.draw_bar()
        finally:
            lcd._depth -= 1
            lcd._show(flash)
        if self.over and self.dirty_jpg:
            self.save_jpg()

    def save_jpg(self):
        """全体を見ている画面を、PC で見る画像にする。"""
        if not self.over:
            return
        x0, y0 = self.to_scr(0, 0)
        x1, y1 = self.to_scr(self.bw, self.bh)
        x0, y0 = max(0, x0), max(self.top, y0)
        x1, y1 = min(self.SW, x1), min(self.SH, y1)
        try:
            _lcd.save_jpg(sd_path(DIR + ".jpg"), x0, y0, x1 - x0, y1 - y0, 85)
            self.dirty_jpg = False
        except (OSError, AttributeError) as e:
            print("board: jpg", e)

    def draw_bar(self):
        lcd = M5.Lcd
        W = self.W
        lcd.fillRect(0, 0, W, self.BAR, WHITE)
        lcd.fillRect(0, self.BAR - 2, W, 2, BLACK)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextSize(1)
        items = [("＞", "wide", False)] if self.thin else [("＜", "thin", False), ("終了", "quit", False), ("戻る" if self.over else "全体", "over", self.over),
                 ("付箋", "add", self.mode == "add"),
                 ("板:入" if self.board_ink else "板:切", "boardink", False),
                 ("つなぐ", "link", self.mode == "link")]
        if self.pen is None and not self.thin:
            items.append(("手" if self.hand else "描く", "hand", False))
        if not self.thin:
            items += [("消", "eraser", self.eraser), ("戻す", "undo", False), ("残像", "clean", False), ("≡", "menu", False)]
        gap = 6
        # ボタンの幅は字の幅に合わせ、余りを均等に足す
        ws = [max(40, lcd.textWidth(label) + 10) for label, _k, _on in items]
        extra = (W - gap - sum(ws) - gap * len(items)) // len(items)
        if extra > 0:
            ws = [60] if self.thin else [w + min(extra, 84 - w) if w < 84 else w for w in ws]
        x = gap if self.thin else gap + max(0, (W - gap - sum(ws) - gap * len(items)) // 2)
        by, bh = 8, self.BAR - 18
        self.buttons = []
        for (label, key, on), bw in zip(items, ws):
            lcd.fillRect(x, by, bw, bh, BLACK)
            if not on:
                lcd.fillRect(x + 2, by + 2, bw - 4, bh - 4, WHITE)
            lcd.setTextColor(WHITE if on else BLACK)  # 地の色を塗らない（字の箱が枠に掛かって枠が切れる）
            lcd.drawCenterString(label, x + bw // 2, by + (bh - 24) // 2)
            self.buttons.append((x, by, bw, bh, key))
            x += bw + gap
        lcd.setTextColor(BLACK, WHITE)

    def bar_now(self):
        lcd = M5.Lcd
        lcd.startWrite()
        self.draw_bar()
        lcd.endWrite()

    def flush(self):
        if SIM:
            _lcd.clear_dirty()
        else:
            _lcd.flush()

    # ---------------------------------------------------------------- 探す

    def note_at(self, x, y):
        """板の (x, y) にいちばん上にある付箋。"""
        for n in reversed(self.notes):
            if n.has(x, y):
                return n
        return None

    def link_at(self, x, y):
        tol = 40 / max(0.2, self.zoom())  # 4 mm（全体のときは、画面の上で同じくらい）
        best, bd = None, tol * tol
        for i, l in enumerate(self.links):
            pts = self.link_pts(l)
            if not pts:
                continue
            for j in range(len(pts) - 1):
                d = seg_dist2(x, y, pts[j][0], pts[j][1], pts[j + 1][0], pts[j + 1][1])
                if d < bd:
                    best, bd = i, d
        return best

    # ---------------------------------------------------------------- 線

    def radius(self, pressure, eraser):
        """半径（0.01 mm）。"""
        if eraser:
            return ERASER_R
        base = WIDTHS[self.width_i][1]
        return int(base * (0.45 + 0.75 * pressure)) if pressure is not None else base

    def begin_stroke(self, sx, sy, eraser):
        """スプライトの (sx, sy) から書き始める。書けない所なら None。"""
        if eraser:
            return {"er": True, "hits": {}, "pts": array("h")}
        bx, by = self.to_board(sx, sy)
        n = self.note_at(bx, by)
        if n is None and not self.board_ink:
            return None
        clip = None
        if n is not None:
            x0, y0 = self.to_scr(n.x, n.y)
            x1, y1 = self.to_scr(n.x + n.w, n.y + n.h)
            m = max(2, int(8 * self.k()))
            clip = (x0 + m, y0 + m, x1 - m, y1 - m)
            nr = (x0, y0, (x1 - x0) / self.SW)
        else:
            nr = None
        return {"er": False, "owner": n.id if n else 0, "clip": clip, "nr": nr, "pts": array("h"), "scr": array("h")}

    def add_point(self, st, sx, sy, pressure):
        if sy < self.top:
            sy = self.top
        if st["er"]:
            self.erase_at(sx, sy, st["hits"])
            return
        c = st["clip"]
        if c:
            sx = max(c[0], min(c[2], sx))
            sy = max(c[1], min(c[3], sy))
        k = self.k()
        r = self.radius(pressure, False)
        r4 = max(2, int(r * k * 0.4))
        scr = st["scr"]
        n = len(scr)
        if n:
            dx, dy = sx - scr[n - 3], sy - scr[n - 2]
            if dx * dx + dy * dy < 4:
                return
            _lcd.ink(array("h", [scr[n - 3], scr[n - 2], scr[n - 1], sx, sy, r4]), BLACK, 4)
        else:
            _lcd.ink(array("h", [sx, sy, r4]), BLACK, 4)
        scr.extend((sx, sy, r4))
        if st["owner"]:
            # 付箋の中身は、手書きノートのページのドットで持つ（付箋の幅 = ページの幅）
            x0, y0, f = st["nr"]
            st["pts"].extend((int((sx - x0) / f), int(self.top + (sy - y0) / f), max(2, int(r4 / f))))
        else:
            bx, by = self.to_board(sx, sy)
            st["pts"].extend((int(bx), int(by), int(r / max(0.2, self.zoom()))))

    def end_stroke(self, st):
        if st["er"]:
            self.finish_erase(st["hits"])
            return
        if len(st["pts"]) < 3:
            return
        rec = (st["owner"], 0, st["pts"])
        self.append_stroke(rec)
        self.undo.append(("ink", rec))
        self.vis.append((rec[0], len(self.strokes) - 1, st["scr"]))
        # 板の線が付箋の上を通ったら、付箋を上に描き直す
        if rec[0] == 0:
            x0, y0, x1, y1 = bbox(rec[2])
            for n in self.notes:
                if n.x < x1 and n.x + n.w > x0 and n.y < y1 and n.y + n.h > y0:
                    self.draw_view()
                    return

    def erase_at(self, sx, sy, hits):
        """画面の (sx, sy) に触れた線を、白で塗って消す（離したときに描き直す）。"""
        rr = max(4, int(ERASER_R * self.k() * 0.1))
        for owner, i, sp in self.vis:
            if i in hits:
                continue
            for k in range(0, len(sp), 3):
                d = rr + sp[k + 2] // 4
                dx, dy = sp[k] - sx, sp[k + 1] - sy
                if dx * dx + dy * dy <= d * d:
                    hits[i] = True
                    big = array("h", sp)
                    for j in range(2, len(big), 3):
                        big[j] += 8
                    _lcd.ink(big, WHITE, 4)
                    break

    def finish_erase(self, hits):
        if not hits:
            return
        idx = sorted(hits)
        removed = [(i, self.strokes[i]) for i in idx]
        for i in reversed(idx):
            del self.strokes[i]
        self.rewrite_strokes({st[0] for _i, st in removed})
        self.undo.append(("erase", removed))
        self.draw_view()

    # ---------------------------------------------------------------- 付箋とコネクタ

    def add_note(self, bx, by):
        # 既定の大きさ: 画面の幅が 13 cm より狭い機種（Oasis・Colorsoft）は小、Scribe は中
        dflt = 0 if self.SW / self.dpmm < 130 else 1
        size = NOTE_SIZES[int(self.conf.get("note_size", dflt)) % len(NOTE_SIZES)][1]
        h = self.note_h(size)
        x = int(max(0, min(self.bw - size, bx - size // 2)))
        y = int(max(0, min(self.bh - h, by - h // 2)))
        n = Note(self.next_id, x, y, size, self.note_h(size), self.conf.get("note_paper", "plain"))
        self.next_id += 1
        self.notes.append(n)
        self.undo.append(("note+", n.id))
        self.save()
        self.dirty_jpg = True

    def note_h(self, w):
        """付箋の高さ。手書きノートのページ（紙の所）と同じ縦横比にする（大きく開いたとき、そのまま 1 ページになる）。"""
        return int(w * (self.SH - self.top) / self.SW)

    def delete_note(self, n):
        i = self.notes.index(n)
        strokes = [(j, st) for j, st in enumerate(self.strokes) if st[0] == n.id]
        links = [(j, l) for j, l in enumerate(self.links) if n.id in (l[0], l[1])]
        for j, _st in reversed(strokes):
            del self.strokes[j]
        for j, _l in reversed(links):
            del self.links[j]
        del self.notes[i]
        self.undo.append(("note-", i, n, strokes, links))
        if strokes:
            self.rewrite_strokes({n.id})
        self.save()
        self.dirty_jpg = True

    def move_note(self, n, dx, dy):
        old = (n.x, n.y)
        n.x = int(max(0, min(self.bw - n.w, n.x + dx)))
        n.y = int(max(0, min(self.bh - n.h, n.y + dy)))
        # 動かした付箋は、いちばん上に
        i = self.notes.index(n)
        self.notes.append(self.notes.pop(i))
        self.undo.append(("move", n.id, old, i))
        self.save()
        self.dirty_jpg = True

    def connect(self, a, b):
        if a == b:
            return
        for l in self.links:
            if {l[0], l[1]} == {a, b}:
                return
        self.links.append([a, b, 0])
        self.undo.append(("link+",))
        self.save()
        self.dirty_jpg = True

    def do_undo(self):
        if not self.undo:
            return
        op = self.undo.pop()
        kind = op[0]
        if kind == "ink":
            for j in range(len(self.strokes) - 1, -1, -1):
                if self.strokes[j] is op[1]:
                    del self.strokes[j]
                    break
            self.rewrite_strokes({op[1][0]})
        elif kind == "erase":
            for i, st in op[1]:
                self.strokes.insert(i, st)
            self.rewrite_strokes({st[0] for _i, st in op[1]})
        elif kind == "note+":
            n = self.note(op[1])
            if n:
                self.delete_note(n)
                self.undo.pop()
        elif kind == "note-":
            _k, i, n, strokes, links = op
            self.notes.insert(i, n)
            for j, st in strokes:
                self.strokes.insert(j, st)
            for j, l in links:
                self.links.insert(j, l)
            if strokes:
                self.rewrite_strokes({n.id})
        elif kind == "move":
            n = self.note(op[1])
            if n:
                n.x, n.y = op[2]
                self.notes.remove(n)
                self.notes.insert(op[3], n)
        elif kind == "link+":
            if self.links:
                self.links.pop()
        elif kind == "paste":
            for st in op[1]:
                for j in range(len(self.strokes) - 1, -1, -1):
                    if self.strokes[j] is st:
                        del self.strokes[j]
                        break
            self.rewrite_strokes({op[1][0][0]})
        elif kind == "flip":
            l = self.links[op[1]]
            l[0], l[1] = l[1], l[0]
        elif kind == "link-":
            self.links.insert(op[1], op[2])
        elif kind == "arrow":
            self.links[op[1]][2] = op[2]
        elif kind == "size":
            n = self.note(op[1])
            if n:
                n.w, n.h = op[2]
        self.save()
        self.dirty_jpg = True
        self.draw_view()

    # ---------------------------------------------------------------- メニュー

    def choose(self, title, items):
        """真ん中に選ぶ箱を出し、触った項目の鍵を返す（外を触ったら None）。"""
        lcd = M5.Lcd
        x, w, ih = 60, self.W - 120, 84
        rows = len(items) + (1 if title else 0)
        y0 = max(self.BAR + 20, (self.H - ih * rows) // 2)
        lcd.startWrite()
        lcd.fillRect(x - 4, y0 - 4, w + 8, ih * rows + 8, BLACK)
        lcd.fillRect(x, y0, w, ih * rows, WHITE)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(BLACK, WHITE)
        yy = y0
        if title:
            lcd.drawCenterString(title, x + w // 2, yy + (ih - 24) // 2)
            yy += ih
        for i, (_k, label) in enumerate(items):
            lcd.fillRect(x + 12, yy, w - 24, 2, BLACK)
            lcd.drawString(label, x + 24, yy + (ih - 24) // 2)
            yy += ih
        lcd.endWrite()
        t = self.wait_tap()
        top = y0 + (ih if title else 0)
        if t is None or not (x <= t[0] < x + w and top <= t[1] < top + ih * len(items)):
            return None
        return items[(t[1] - top) // ih][0]

    def message(self, text):
        from launcher import gfx

        gfx.modal(text)
        self.wait_tap()

    def note_menu(self, n):
        size_i = 0
        for i, (_nm, s) in enumerate(NOTE_SIZES):
            if abs(s - n.w) < abs(NOTE_SIZES[size_i][1] - n.w):
                size_i = i
        pics = [i for i, st in enumerate([st for st in self.strokes if st[0] == n.id]) if self.image(st)] if n.pic else []
        key = self.choose("画像" if n.pic else "付箋", [("full", "全画面で出す（書き込む）") if n.pic else
                                   ("big", "大きく開く（手書きノートで書く）"),
                                   ("link", "ほかの付箋とつなぐ"),
                                   ("copy", "中身をクリップボードにコピー"),
                                   ("paste", "クリップボードから貼り付け"),
                                   ("size", "大きさ: %s（押すと変わる）" % NOTE_SIZES[size_i][0]),
                                   ("del", "この画像を消す" if n.pic else "この付箋を消す"), ("close", "閉じる")])
        if key == "link":
            self.mode, self.link_from = "link", n.id
        elif key == "size":
            ns = NOTE_SIZES[(size_i + 1) % len(NOTE_SIZES)][1]
            self.undo.append(("size", n.id, (n.w, n.h)))
            n.w, n.h = ns, n.h * ns // n.w if n.pic else self.note_h(ns)
            n.x = int(max(0, min(self.bw - n.w, n.x)))
            n.y = int(max(0, min(self.bh - n.h, n.y)))
            if not n.pic:
                self.conf["note_size"] = (size_i + 1) % len(NOTE_SIZES)
                save_json(CONF, self.conf)
            self.save()
            self.dirty_jpg = True
            self.draw_view()
            return self.note_menu(n)
        elif key == "del":
            self.delete_note(n)
        elif key == "big":
            self.open_big(n)
        elif key == "full" and pics:
            self.open_big(n, pics[0])
        elif key == "copy":
            k = self.copy_note(n)
            self.message("付箋の中身（%d 本の線）をクリップボードにコピーしました。手書きノートや、ほかの付箋に貼り付けられます。" % k
                         if k else "この付箋には、まだ何も書いてありません。")
        elif key == "paste":
            k = self.paste_note(n)
            if not k:
                self.message("クリップボードが空です。手書きノートで線を選んでコピーするか、付箋の中身をコピーしてください。")
        self.draw_view()

    def open_big(self, n, zoom=None):
        """付箋の中身を、手書きノートで 1 ページとして開く（同じプロセスの中で手書きノートを動かし、終わったら戻る）。
        手書きノートは /sd/config/inknote.json の "open" を見て、そのファイルだけを開く。zoom は、すぐに全画面で出す画像（付箋の中の何番目か）"""
        import launcher
        import run_app

        here = launcher.app_dir() or os.getcwd()
        ink_app = here.rsplit("/", 1)[0] + "/inknote"
        try:
            os.stat(ink_app + "/main.py")
        except OSError:
            self.message("手書きノートのアプリが入っていません。アプリ同期で入れてください。")
            return
        if any(st[0] == n.id for st in self.strokes):
            self.rewrite_strokes({n.id})  # いまの中身をファイルにそろえておく
        c = load_json(PEN_CONF)
        c["open"] = {"path": self.note_path(n.id), "paper": n.paper}
        if zoom is not None:
            c["open"]["zoom"] = zoom
        save_json(PEN_CONF, c)
        self.save()
        if self.pen:
            self.pen.close()  # 手書きノートがペンを専有するので、先に放す
        try:
            run_app.run(ink_app)
        finally:
            # 手書きノートの後始末（論理座標・作業ディレクトリ・動いているアプリの印）を、付箋ボードに戻す
            launcher._app_dir = here
            run_app._mark_app(here)
            if here not in sys.path:
                sys.path.insert(1, here)
            os.chdir(here)
            M5.FONT_SCALE = 1.0
            M5.Lcd.setRotation(0)
            M5.Lcd.clearClipRect()
            M5.set_logical(self.W, self.H)
            if self.pen:
                try:
                    self.pen = Pen(self.pen_path)
                except OSError as e:
                    print("board: pen reopen failed", e)
                    self.pen = None
            if hasattr(_lcd, "item_img"):
                _lcd.item_clear()  # 手書きノートが、同じ番号に別の絵を入れている
            self.item_keys, self.item_bad = {}, set()
            self.strokes = [st for st in self.strokes if st[0] != n.id]
            self.load_note_page(n.id)
            c = load_json(PEN_CONF)
            p = c.pop("openpaper", None)
            if p:  # 手書きノートで紙を変えた。次に貼る付箋も、同じ紙にする
                save_json(PEN_CONF, c)
                if p[0] == self.note_path(n.id):
                    n.paper = self.conf["note_paper"] = p[1]
                    save_json(CONF, self.conf)
                    self.save()
            self.undo = [op for op in self.undo if op[0] in ("move", "link+", "link-", "arrow", "flip", "note+", "size")]
            self.dirty_jpg = True

    # ---------------------------------------------------------------- クリップボード（手書きノートと共通）

    def copy_note(self, n):
        mine = [st for st in self.strokes if st[0] == n.id]
        if not mine:
            return 0
        with open(CLIP + ".new", "wb") as f:
            f.write(self._page_header())
            for st in mine:
                f.write(self._page_rec((0, st[1] & ~2, st[2])))  # ロックは外して写す
        os.rename(sd_path(CLIP + ".new"), sd_path(CLIP))
        mkdirs(CLIP_IMG)
        used, have = self.images_of(mine), os.listdir(sd_path(CLIP_IMG))
        for f in have:
            if f[4:] not in used:
                os.remove(sd_path(CLIP_IMG + "/" + f))
        for v in used:
            self.take_image(v, NOTE_DIR, CLIP_IMG)
        save_json(CLIP_META, {"src": "board:%s/%d" % (DIR, n.id), "n": len(mine)})
        return len(mine)

    @staticmethod
    def take_image(v, src, dst):
        """画像の中身 v を、置き場 src から dst へ写す"""
        try:
            copy_file("%s/img-%s" % (src, v), "%s/img-%s" % (dst, v))
        except OSError as e:
            print("board: image", v, repr(e))

    def clip_strokes(self):
        """クリップボードの中身 [(色, 点)]。点は、この画面のページのドット（ページの大きさが違えば伸び縮みさせる）"""
        try:
            with open(CLIP, "rb") as f:
                data = f.read()
        except OSError:
            return []
        if data[:4] != b"INK1" or len(data) < 8:
            return []
        head = array("h", data[4:8])
        fw, fh = head[0] or self.SW, head[1] or self.SH
        sx, sy = self.SW / fw, self.SH / fh
        a = array("h", data[8:])
        out = []
        i = look = 0
        while i + 2 <= len(a):
            col, k = a[i], a[i + 1]
            pts = a[i + 2:i + 2 + k * 3]
            i += 2 + k * 3
            if len(pts) != k * 3:
                break
            if k == 0:  # 手書きノートの、線の見た目の記録
                look = col
                continue
            col = (col & 0x7FFF) | (max(0, look) << 16)
            look = 0
            if fw != self.SW or fh != self.SH:
                pts = array("h", [int(pts[j] * (sx if j % 3 != 1 else sy)) for j in range(len(pts))])
            out.append((col, pts))
        return out

    def paste_note(self, n):
        """クリップボードの線と画像を、付箋の中身の同じ位置に足す。"""
        # グループの番号は、この付箋で使っていない番号に付け直す
        used = max([0] + [(st[1] & 0x7FFF) >> 4 for st in self.strokes if st[0] == n.id])
        remap = {}
        added = []
        for col, pts in self.clip_strokes():
            g = (col & 0x7FFF) >> 4
            if g:
                if g not in remap:
                    used += 1
                    remap[g] = used
                g = remap[g]
            added.append((n.id, (col & ~0xFFFF) | (col & 1) | (g << 4), pts))
        if added:
            self.strokes += added
            self.keep_images(added)
            self.rewrite_strokes({n.id})
            self.undo.append(("paste", added))
        return len(added)

    def keep_images(self, sts):
        """クリップボードから貼った画像の中身を、板の置き場に写す"""
        for v in self.images_of(sts):
            self.take_image(v, CLIP_IMG, NOTE_DIR)
        self.item_bad = set()

    def paste_images(self):
        """クリップボードの画像を、1 枚ずつ、見ている所の真ん中に貼る。画像の上に書いた線（画像の中に収まるもの）も一緒に。貼った枚数を返す"""
        sts = [(0, col, pts) for col, pts in self.clip_strokes()]
        bx, by = self.to_board(self.SW // 2, (self.SH + self.top) // 2)
        count = 0
        for i, st in enumerate(sts):
            v = self.image(st)
            if not v or not v[3]:
                continue
            x0, y0, x1, y1 = corners(st[2])
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            f = self.SW / (x1 - x0)
            self.add_note(bx + 60 * count, by + 60 * count)
            n = self.notes[-1]
            n.pic, n.paper = True, "plain"
            n.h = min(self.bh, max(20, int(n.w * (y1 - y0) / (x1 - x0))))
            n.y = int(max(0, min(self.bh - n.h, by + 60 * count - n.h // 2)))
            mine = [st]
            for o in sts[i + 1:]:
                if self.look(o[1] >> 16) == () or self.image(o):
                    continue
                a, b, c, d = corners(o[2])
                if x0 <= a and c <= x1 and y0 <= b and d <= y1:
                    mine.append(o)
            new = [(n.id, (o[1] & ~0xFFFF) | (o[1] & 1) | (1 << 4 if len(mine) > 1 else 0), array("h", [
                max(2, int(p * f)) if j % 3 == 2 else max(-32768, min(32767, int((p - (x0, y0)[j % 3]) * f) + (0, self.top)[j % 3]))
                for j, p in enumerate(o[2])])) for o in mine]
            self.strokes += new
            self.keep_images(new)
            self.rewrite_strokes({n.id})
            count += 1
        if count:
            self.save()
        return count

    def link_menu(self, i):
        l = self.links[i]
        key = self.choose("コネクタ", [("arrow", "矢印: %s（押すと変わる）" % ARROWS[l[2]]),
                                       ("flip", "向きを逆にする"),
                                       ("del", "このコネクタを消す"), ("close", "閉じる")])
        if key == "arrow":
            self.undo.append(("arrow", i, l[2]))
            l[2] = (l[2] + 1) % len(ARROWS)
            self.save()
            self.dirty_jpg = True
            self.draw_view()
            return self.link_menu(i)
        if key == "flip":
            l[0], l[1] = l[1], l[0]
            self.undo.append(("flip", i))
            self.save()
            self.dirty_jpg = True
        elif key == "del":
            self.undo.append(("link-", i, self.links.pop(i)))
            self.save()
            self.dirty_jpg = True
        self.draw_view()

    def menu(self):
        items = [("width", "線の太さ: %s（押すと変わる）" % WIDTHS[self.width_i][0])]
        if self.pen:
            items.append(("calib", "ペンの向き合わせ"))
        if hasattr(_lcd, "item_img"):
            items.append(("image", "クリップボードの画像を貼る"))
        items += [("help", "PC で見るには"), ("clear", "板を全部消す"), ("close", "閉じる")]
        key = self.choose(None, items)
        if key == "width":
            self.width_i = (self.width_i + 1) % len(WIDTHS)
            self.conf["width"] = self.width_i
            save_json(CONF, self.conf)
            self.draw_view()
            return self.menu()
        if key == "calib":
            self.calibrate()
        elif key == "image":
            self.over = False
            if self.paste_images():
                self.draw_view()
                self.message("画像を貼りました。指で軽く触ると全画面、長押しでメニュー、引きずると動きます。")
            else:
                self.message("クリップボードに画像がありません。手書きノートで画像を選び、「操作」からコピーしてください。")
        elif key == "help":
            self.message("板の全体の画像が microSD の boards/001.jpg にできます（[全体] を見たときと、終わるとき）。"
                         "ファイルサーバーアプリを起動して、PC のブラウザから取り出せます。")
        elif key == "clear":
            if self.choose("板の付箋・線・コネクタを全部消します", [("yes", "消す（戻せません）"), ("no", "やめる")]) == "yes":
                self.notes, self.links, self.strokes, self.undo = [], [], [], []
                self.rewrite_strokes()  # 付箋の中身のファイルも消える
                self.save()
        self.draw_view()

    # ---------------------------------------------------------------- 入力

    def hit(self, x, y):
        for bx, by, bw, bh, key in self.buttons:
            if bx - 3 <= x < bx + bw + 3 and by - 6 <= y < by + bh + 6:
                return key
        return None

    def press(self, key):
        if key == "quit":
            raise SystemExit(0)
        if key == "over":
            self.over = not self.over
            self.mode = None if self.mode == "add" else self.mode
            self.draw_view(flash=True)
        elif key == "add":
            self.mode = None if self.mode == "add" else "add"
            self.link_from = None
            self.bar_now()
        elif key == "link":
            self.mode = None if self.mode == "link" else "link"
            self.link_from = None
            self.draw_view()
        elif key == "boardink":
            self.board_ink = not self.board_ink
            self.save()
            self.bar_now()
        elif key == "hand":
            self.hand = not self.hand
            self.conf["hand"] = self.hand
            save_json(CONF, self.conf)
            self.bar_now()
        elif key == "eraser":
            self.eraser = not self.eraser
            self.bar_now()
        elif key == "undo":
            self.do_undo()
        elif key == "menu":
            self.menu()
        elif key == "clean":
            self.draw_view(flash=True)
        elif key in ("thin", "wide"):
            self.thin = self.conf["thin"] = key == "thin"
            save_json(CONF, self.conf)
            self.bar_now()

    def bar_touch(self, x, y):
        """指が帯に触れた。離したら、そこのボタンを押す。縮めた帯の「＞」だけは、長押しで開く（手のひらで開かないように）"""
        key, t = self.hit(x, y), time.ticks_ms()
        while M5.Touch.getCount() > 0:
            if key == "wide" and time.ticks_diff(time.ticks_ms(), t) > HOLD:
                self.press(key)
                key = None
            M5.update()
            time.sleep_ms(20)
        if key and key != "wide":
            self.press(key)

    def tap(self, sx, sy):
        """紙の所を軽く触った（スプライトのドット）。"""
        n = self.open_at(sx, sy)
        if n is not None:
            self.open_big(n)
            self.draw_view(flash=True)
            return
        im = self.image_at(sx, sy)
        if im:
            self.open_big(*im)
            self.draw_view(flash=True)
            return
        bx, by = self.to_board(sx, sy)
        if self.mode == "add":
            self.mode = None
            self.add_note(bx, by)
            self.draw_view()
            return
        n = self.note_at(bx, by)
        if self.mode == "link":
            if n is None:
                return
            if self.link_from is None or self.note(self.link_from) is None:
                self.link_from = n.id
                self.draw_view()
            else:
                self.connect(self.link_from, n.id)
                self.mode, self.link_from = None, None
                self.draw_view()
            return
        if self.over:
            # 全体を見ているときは、触った所に寄る
            vw = self.SW / (self.dpmm / 10)
            vh = (self.SH - self.top) / (self.dpmm / 10)
            self.vx, self.vy = int(bx - vw / 2), int(by - vh / 2)
            self.over = False
            self.save()
            self.draw_view(flash=True)
            return
        if n is not None:
            self.note_menu(n)
            return
        li = self.link_at(bx, by)
        if li is not None:
            self.link_menu(li)

    def drag(self, sx0, sy0, sx1, sy1):
        """紙の所を指で引きずった（スプライトのドット）。付箋なら付箋を、ほかなら板を動かす。"""
        bx0, by0 = self.to_board(sx0, sy0)
        bx1, by1 = self.to_board(sx1, sy1)
        n = self.note_at(bx0, by0)
        if n is not None:
            self.move_note(n, bx1 - bx0, by1 - by0)
        elif not self.over:
            self.vx -= bx1 - bx0
            self.vy -= by1 - by0
            self.clamp_view()
            self.save()
        else:
            return
        self.draw_view()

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

    def finger(self, x, y):
        """指が紙の所に触れた（論理座標）。離すまで追って、軽く触ったか・引きずったかを決める。"""
        sx, sy = int(x * self.S), int(y * self.S)
        write = self.pen is None and not self.hand and self.mode is None and not self.over and not self.open_at(sx, sy)
        if write and self.image_at(sx, sy):  # 画像の上で、動かさずに離したら全画面で出す。動かしたら書く
            while M5.Touch.getCount() > 0 and abs(M5.Touch.getX() - x) + abs(M5.Touch.getY() - y) <= 8:
                M5.update()
            write = M5.Touch.getCount() > 0
        if write:
            st = self.begin_stroke(sx, sy, self.eraser)
            while M5.Touch.getCount() > 0:
                if st is not None:
                    self.add_point(st, int(M5.Touch.getX() * self.S), int(M5.Touch.getY() * self.S), None)
                    self.flush()
                M5.update()
            if st is not None:
                self.end_stroke(st)
            return
        lx, ly = x, y
        moved = False
        t = time.ticks_ms()
        while M5.Touch.getCount() > 0:
            lx, ly = M5.Touch.getX(), M5.Touch.getY()
            if abs(lx - x) + abs(ly - y) > 16:
                moved = True
            if not moved and self.mode is None and not self.over and time.ticks_diff(time.ticks_ms(), t) > HOLD:
                n = self.note_at(*self.to_board(sx, sy))
                if n is not None:
                    while M5.Touch.getCount() > 0:
                        M5.update()
                        time.sleep_ms(10)
                    self.note_menu(n)
                    return
            M5.update()
            time.sleep_ms(10)
        if moved and self.mode is None:
            self.drag(sx, sy, int(lx * self.S), int(ly * self.S))
        elif not moved:
            self.tap(sx, sy)

    def pen_step(self, st):
        pen = self.pen
        if not pen.touch:
            if st is not None and st != "skip":
                self.end_stroke(st)
            return None
        p = _lcd.view_xy(*pen.fb())
        if p is None:
            return st
        x, y = p
        if st is None:
            if y < self.top or self.over or self.mode is not None or self.open_at(x, y):
                while pen.touch:
                    pen.read(50)
                if y < self.top:
                    key = self.hit(int(x / self.S), int(y / self.S))
                    if key:
                        self.press(key)
                else:
                    self.tap(x, y)
                return None
            st = self.begin_stroke(x, y, self.eraser or pen.rubber or pen.side)
            if st is None:
                return "skip"
        if st == "skip":
            return st
        self.add_point(st, x, y, pen.pressure())
        return st

    # ---------------------------------------------------------------- ペンの向き合わせ（手書きノートと同じ）

    def calibrate(self):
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
            msg_y = 300 if self.SH * 0.3 < ty < self.SH * 0.7 else self.H // 2
            lcd.drawCenterString("ペンの向き合わせ（%d / %d）" % (i + 1, len(targets)), self.W // 2, msg_y - 60)
            lcd.drawCenterString("＋ の真ん中をペン先で押さえて、離してください", self.W // 2, msg_y - 20)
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
        errs = []
        for (nx, ny), (wx, wy) in zip(got, want):
            fx = aff[0] * nx + aff[1] * ny + aff[2]
            fy = aff[3] * nx + aff[4] * ny + aff[5]
            errs.append(((fx - wx) ** 2 + (fy - wy) ** 2) ** 0.5 / self.dpmm)
        pen.save_calibration(aff, got, want)
        self.message("向き合わせができました。残りのずれは平均 %.1f mm、いちばん大きい所で %.1f mm です。"
                     % (sum(errs) / len(errs), max(errs)))

    # ---------------------------------------------------------------- 回す

    def run(self):
        if self.pen and not self.pen.calibrated:
            self.calibrate()
        self.draw_view(flash=True)
        if os.getenv("BOARD_DEMO"):
            self.demo()
        pen = self.pen
        st = None
        last_touch = raw_touch = False
        near_at = time.ticks_ms() - 1000  # ペンが近くにあった時刻
        while True:
            if pen:
                got = False
                r = pen.read(15 if st is None else 30)
                while r is not None:
                    if r:
                        st = self.pen_step(st)
                        got = True
                    r = pen.read(0)
                if got:
                    self.flush()
                if st is not None:
                    continue
            M5.update()
            down = M5.Touch.getCount() > 0 and not (pen and pen.near)
            if down and not last_touch:
                x, y = M5.Touch.getX(), M5.Touch.getY()
                if pen and (raw_touch or time.ticks_diff(time.ticks_ms(), near_at) <= 500):
                    pass  # ペンを離す前から置いていた手か、離した直後の手
                elif y < self.BAR:
                    self.bar_touch(x, y)
                    down = False
                else:
                    self.finger(x, y)
                    down = False
            if pen and pen.near:
                near_at = time.ticks_ms()
            last_touch = down
            raw_touch = M5.Touch.getCount() > 0
            if not pen:
                time.sleep_ms(10)

    def demo(self):
        """試験用（BOARD_DEMO=1）: 付箋を 3 枚貼って書き込み、つなぐ。"""
        import math

        vw, vh = self.view_u()
        cx, cy = self.vx + vw / 2, self.vy + vh / 2
        for dx, dy in ((-0.28, -0.25), (0.22, -0.05), (-0.15, 0.28)):
            self.add_note(cx + vw * dx, cy + vh * dy)
        self.draw_view()
        for n in self.notes[-3:]:
            sx, sy = self.to_scr(n.x + 60, n.y + n.h // 2)
            st = self.begin_stroke(sx, sy, False)
            w = int((n.w - 120) * self.k())
            for i in range(60):
                t = i / 59
                self.add_point(st, sx + int(w * t), sy + int(30 * math.sin(t * 14)), 0.6)
            self.end_stroke(st)
        a, b, c = [n.id for n in self.notes[-3:]]
        self.connect(a, b)
        self.connect(a, c)
        self.links[-1][2] = 1
        # 板に直接
        sx, sy = self.to_scr(cx + vw * 0.15, cy + vh * 0.3)
        st = self.begin_stroke(sx, sy, False)
        for i in range(40):
            t = i / 39 * 6.28
            self.add_point(st, sx + int(120 * math.cos(t)), sy + int(80 * math.sin(t)), 0.5)
        self.end_stroke(st)
        self.draw_view()


def main():
    b = Board()
    try:
        b.run()
    finally:
        try:
            if b.dirty_jpg:
                b.over = True
                b.draw_view()
        finally:
            if b.pen:
                b.pen.close()


main()
