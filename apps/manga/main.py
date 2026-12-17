# マンガ: 家の Ubooquity のマンガを Wi-Fi で読む（Kindle 専用）
#
# 一覧は Ubooquity の OPDS をたどる。巻を選ぶと「巻の画面」（表紙・読んだ位置・本ごとの設定）、
# 「読む」で画面いっぱいに読む（reader.py）。ページはサーバが幅 1264 の JPEG にして渡してくれる。
#
# しおり・既読は Ubooquity と同期する（本ごとに自動同期のオン・オフ、既定はオン）。
# オフでも、巻の画面で手動で「サーバへ送る」「サーバから受け取る」ができる。
# 本ごとに「しおりを固定」もでき、固定した本は読み進めてもしおりが動かず、毎回同じページから開く。
#
# 接続先は /var/local/m5manga/server.json（ub.py）。

import os
import time

import M5
from launcher import gfx

import opds
import reader
import search
import store
import ub
import ui

ROOT_FEED = "/opds/comics"  # ub.base() からの位置
LATEST_FEED = "/opds/comics?latest=true"


LOCK = "\x01"  # status_text の先頭に付くと「しおり固定」。字体に絵文字が無いので、一覧が鍵の絵を描く


def _draw_lock(x, y, h, color):
    """鍵（南京錠）の絵。(x, y) は左上、h は高さ。幅を返す。"""
    lcd = M5.Lcd
    w = h * 3 // 4
    sw = w * 3 // 5  # つる
    lcd.drawRoundRect(x + (w - sw) // 2, y, sw, h * 2 // 3, sw // 2, color)
    lcd.drawRoundRect(x + (w - sw) // 2 + 1, y + 1, sw - 2, h * 2 // 3 - 2, sw // 2 - 1, color)
    lcd.fillRoundRect(x, y + h * 2 // 5, w, h - h * 2 // 5, 2, color)
    return w


def _draw_status(text, x, y, color, right=False):
    """読んだ具合を描く（鍵の印つき）。right なら x を右端とする。幅を返す。"""
    lcd = M5.Lcd
    lock = text.startswith(LOCK)
    t = text[1:] if lock else text
    f = ui.font(16)
    fh = gfx.font_h(f)
    lw = fh * 3 // 4 + (4 if t else 0) if lock else 0
    w = lw + (lcd.textWidth(t) if t else 0)
    if right:
        x -= w
    if lock:
        _draw_lock(x, y + 1, fh - 2, color)
    if t:
        lcd.drawString(t, x + lw, y)
    return w


def status_width(text):
    f = ui.font(16)
    if text.startswith(LOCK):
        t = text[1:]
        return gfx.font_h(f) * 3 // 4 + (4 + M5.Lcd.textWidth(t) if t else 0)
    return M5.Lcd.textWidth(text)


def status_text(b):
    """一覧の右に出す、読んだ具合。しおりを固定した本は、固定したページ。"""
    if b.get("fx"):
        fp = b.get("fp") or [0, 0]
        return LOCK + ("%d/%d" % (fp[0] + 1, b.get("n")) if b.get("n") else "")
    st = b.get("st")
    if st == "done":
        return "読了"
    if st == "reading":
        return "%d/%d" % (b.get("p", 0) + 1, b.get("n") or 0) if b.get("n") else "読みかけ"
    return "未読"


def human(mark, n):
    if mark is ub.UNREAD:
        return "未読"
    if mark == ub.FINISHED:
        return "読了"
    return "%d ページ（%d ページ中）" % (mark + 1, n) if n else "%d ページ" % (mark + 1)


def local_mark(b):
    if b.get("fx"):
        fp = b.get("fp") or [0, 0]
        return fp[0]
    st = b.get("st")
    if st == "done":
        return ub.FINISHED
    if st != "reading":
        return ub.UNREAD
    return b.get("p", 0)


def apply_mark(b, mark):
    """サーバのしおりを端末の記録にする。"""
    if b.get("fx"):
        if mark is not ub.UNREAD and mark != ub.FINISHED:
            b["fp"] = [mark, 0]
        return
    if mark is ub.UNREAD:
        b["st"], b["p"], b["h"] = "unread", 0, 0
    elif mark == ub.FINISHED:
        b["st"] = "done"
    else:
        b["st"], b["p"], b["h"] = "reading", mark, 0
    b["dirty"] = False


def send(bid):
    """端末のしおりをサーバへ送る（待つ）。"""
    b = store.book(bid)
    ub.put_mark(bid, local_mark(b))
    b["dirty"] = False
    store.save()


def flush_dirty():
    """送れていなかったしおり（自動同期の本だけ）を送る。"""
    for bid in store.dirty_ids():
        b = store.book(bid)
        if b.get("dirty") and b.get("as", True) and not b.get("fx"):
            try:
                send(bid)
            except OSError as e:
                print("manga: flush", bid, e)
                return


# ---------------------------------------------------------------- 一覧


class Item:
    """一覧の 1 行（グリッドなら 1 枚）。"""

    def __init__(self, title, kind, key, right="", cover=None, size=0, updated=""):
        self.title = title
        self.size = size  # 並べ替え用（バイト）
        self.updated = updated  # 並べ替え用（ISO 8601）
        self.kind = kind  # "nav" / "book" / "act"
        self.key = key
        self.right = right
        self.cover = cover  # 表紙の href（巻だけ）
        self.long = False  # 長押しで選ばれた（list_screen が付ける）


GRID_COLS = 3
GRID_ROWS = 3
GRID_GAP = 12
COVER_H = 188  # タイルの中の表紙の枠の高さ。下に題名 2 行
TITLE_LH = 24  # 題名の行の間隔（Kindle の字は font_h より背が高いので決め打ち）


def _draw_folder(x, y, w, h, color):
    lcd = M5.Lcd
    fw = w * 2 // 3
    fh = fw * 3 // 4
    fx = x + (w - fw) // 2
    fy = y + (h - fh) // 2
    lcd.fillRoundRect(fx, fy, fw * 2 // 5, fh // 5, 4, color)
    lcd.fillRoundRect(fx, fy + fh // 8, fw, fh - fh // 8, 6, color)


def _draw_cover(path, x, y, w, h):
    """表紙を枠 (x, y, w, h) に収めて描く。描けたら True。"""
    try:
        data = store.read_bytes(path)
    except OSError:
        return False
    iw, ih = reader.jpeg_size(data)
    if not iw or not ih:
        return False
    sc = min(w / iw, h / ih)
    dw, dh = int(iw * sc), int(ih * sc)
    dx = x + (w - dw) // 2
    dy = y + h - dh  # 下をそろえる（題名と近いほうが見やすい）
    M5.Lcd.fillRect(x, y, w, h, ui.BG)
    M5.Lcd.drawImage(data, dx, dy, dw + 1, dh + 1, 0, 0, sc, sc)
    M5.Lcd.drawRect(dx, dy, dw, dh, ui.LIGHT)
    return True


# ---------------------------------------------------------------- 並び順（フォルダごと。設定 sort = {フィードの href: 並び順}）

SORTS = [("name", "名前順"), ("size", "サイズの大きい順"), ("date", "更新日時の新しい順"), ("shuffle", "シャッフル")]
_shuffled = {}  # フォルダ → {巻: 順番}（アプリを終わるまで同じ並びにする）


def _natural(s):
    """「第2巻」が「第10巻」より前に来るように、数字の所は数として比べる。"""
    out = []
    num = ""
    txt = ""
    for ch in s.lower():
        if "0" <= ch <= "9":
            if txt:
                out.append((1, txt, 0))
                txt = ""
            num += ch
        else:
            if num:
                out.append((0, "", int(num)))
                num = ""
            txt += ch
    if num:
        out.append((0, "", int(num)))
    if txt:
        out.append((1, txt, 0))
    return out


def sort_mode(key):
    return (store.setting("sort") or {}).get(key, "name") if key else None


def set_sort_mode(key, mode):
    d = dict(store.setting("sort") or {})
    if mode == "name":
        d.pop(key, None)
    else:
        d[key] = mode
    if mode == "shuffle":
        _shuffled.pop(key, None)  # 選び直したら混ぜ直す
    store.set_setting("sort", d)


def sort_items(items, key):
    """フォルダは名前順で先に、巻はそのフォルダの並び順で。"""
    mode = sort_mode(key)
    if mode is None:
        return
    navs = [it for it in items if it.kind != "book"]
    store.msort(navs, key=lambda it: _natural(it.title))
    books = [it for it in items if it.kind == "book"]
    if mode == "size":
        store.msort(books, key=lambda it: (-it.size, _natural(it.title)))
    elif mode == "date":
        store.msort(books, key=lambda it: it.updated, reverse=True)
    elif mode == "shuffle":
        order = _shuffled.get(key)
        if order is None or any(it.key not in order for it in books):
            import random

            keys = [it.key for it in books]
            for i in range(len(keys) - 1, 0, -1):
                j = random.getrandbits(16) % (i + 1)
                keys[i], keys[j] = keys[j], keys[i]
            order = {k: i for i, k in enumerate(keys)}
            _shuffled[key] = order
        store.msort(books, key=lambda it: order[it.key])
    else:
        store.msort(books, key=lambda it: _natural(it.title))
    items[:] = navs + books


def view_menu(st, key):
    """右上の「表示」: 表紙／リストと、並び順（フォルダの中だけ）。変えたものを "grid" / "sort" で、やめたら None。"""
    opts = [("grid", True, "表紙で並べる"), ("grid", False, "リストで並べる")]
    if key:
        opts += [None] + [("sort", m, label) for m, label in SORTS]  # None は間を空ける
    cur = sort_mode(key)
    labels = []
    for o in opts:
        if o is None:
            labels.append(None)
            continue
        kind, v, label = o
        on = st["grid"] == v if kind == "grid" else cur == v
        labels.append(("● " if on else "") + label)
    i = ui.menu("表示", labels)
    if i is None:
        return None
    kind, v, _ = opts[i]
    if kind == "grid":
        st["grid"] = v
        store.set_setting("grid", v)
    else:
        set_sort_mode(key, v)
    return kind


def list_screen(title, items, idle=None, mark=None, sort_key=None):
    """一覧から選ばせる。選んだ Item か、戻るなら None。
    設定 grid なら表紙のグリッド、でなければ文字のリスト（右上のボタンで切り替え）。
    idle() が True を返したら一覧を描き直す（Item の right などを書き換えてから True を返す）。
    表紙は裏で 1 冊ずつ取り、届いたタイルから描いていく（全部を待たない）。"""
    s = ui.screen()
    lcd = M5.Lcd
    top = ui.HEADER_H
    body_h = s.h - top - ui.FOOTER_H
    fy = s.h - ui.FOOTER_H + 12
    prev_r = (ui.MARGIN, fy, 150, ui.FOOTER_H - 24)
    next_r = (s.w - ui.MARGIN - 150, fy, 150, ui.FOOTER_H - 24)
    exit_r = (s.w // 2 - 60, s.h - ui.FOOTER_H + 34, 120, ui.FOOTER_H - 44)  # 真ん中、ページ数の下
    tw = (s.w - ui.MARGIN * 2 - GRID_GAP * (GRID_COLS - 1)) // GRID_COLS
    th = body_h // GRID_ROWS
    st = {"grid": bool(store.setting("grid")), "page": 0, "first": 0}
    hdr = [None, None]
    sort_items(items, sort_key)
    reader.log("list sorted %d" % len(items))
    asked = set()  # 取りに行った表紙（この画面のあいだ）
    pending = {}  # 今のページで、表紙を待っているタイル: 番号 → パス

    def per():
        return GRID_COLS * GRID_ROWS if st["grid"] else body_h // ui.ROW_H

    def pages():
        return max(1, (len(items) + per() - 1) // per())

    def set_first(i):
        st["page"] = min(i // per(), pages() - 1)

    if mark is not None:
        for i, it in enumerate(items):
            if it.key == mark:
                set_first(i)

    def cpath(it):
        return store.cover_path(it.key) if (it.kind == "book" and it.cover) else None

    def tile_rect(k):
        """ページの中で k 番目のタイル (x, y, w, h)。"""
        c, r = k % GRID_COLS, k // GRID_COLS
        return (ui.MARGIN + c * (tw + GRID_GAP), top + r * th, tw, th)

    def draw_tile(k, it, inverted=False):
        x, y, w, h = tile_rect(k)
        cy = y + 10
        fg, bg = (ui.BG, ui.FG) if inverted else (ui.FG, ui.BG)
        lcd.fillRect(x - 4, y + 2, w + 8, h - 4, bg)
        p = cpath(it)
        drawn = False
        if p and not inverted:
            drawn = store.exists(p) and _draw_cover(p, x, cy, w, COVER_H)
        if not drawn:
            if it.kind == "nav":
                _draw_folder(x, cy, w, COVER_H, ui.SUB if not inverted else fg)
            else:
                lcd.drawRect(x + 8, cy + 8, w - 16, COVER_H - 8, ui.LIGHT if not inverted else fg)
        if it.right and it.right != "未読" and not inverted and it.kind == "book":
            f = ui.font(16)
            bw = status_width(it.right) + 14
            bh = gfx.font_h(f) + 8
            bx, by = x + w - bw, cy + COVER_H - bh
            lcd.fillRect(bx, by, bw, bh, ui.FG)
            lcd.setTextColor(ui.BG, ui.FG)
            _draw_status(it.right, bx + 7, by + 4, ui.BG)
        f = ui.font(16)
        lcd.setTextColor(fg, bg)
        ly = cy + COVER_H + 10
        for ln in gfx.wrap(it.title, w)[:2]:
            lcd.drawString(ln, x, ly)
            ly += TITLE_LH
        return drawn

    def ask_covers():
        """今のページと次のページで、まだ無い表紙を裏で取りに行く（今のページが先）。"""
        n = per()
        want = []
        for i in range(st["page"] * n, min(len(items), (st["page"] + 2) * n)):
            it = items[i]
            p = cpath(it)
            if p and p not in asked and not store.exists(p):
                asked.add(p)
                try:
                    os.remove(p + ".err")
                except OSError:
                    pass
                want.append((it.cover, p))
        if want:
            try:
                ub.get_files_bg(want)
            except OSError as e:
                print("manga: covers", e)

    def draw():
        ui.begin("quality")
        lcd.fillScreen(ui.BG)
        hdr[0], hdr[1] = ui.header(title, "戻る", "表示")
        n = per()
        shown = items[st["page"] * n : (st["page"] + 1) * n]
        pending.clear()
        if not items:
            ui.font()
            lcd.setTextColor(ui.SUB, ui.BG)
            lcd.drawCenterString("何もありません", s.w // 2, top + ui.ROW_H)
        if st["grid"]:
            for k, it in enumerate(shown):
                if not draw_tile(k, it) and cpath(it):
                    pending[k] = cpath(it)
        else:
            draw_rows(shown)
        lcd.fillRect(0, s.h - ui.FOOTER_H, s.w, 2, ui.FG)
        ui.button(prev_r[0], prev_r[1], prev_r[2], prev_r[3], "前へ", st["page"] > 0)
        ui.button(next_r[0], next_r[1], next_r[2], next_r[3], "次へ", st["page"] < pages() - 1)
        ui.font(16)
        lcd.setTextColor(ui.FG, ui.BG)
        lcd.drawCenterString("%d / %d" % (st["page"] + 1, pages()), s.w // 2, s.h - ui.FOOTER_H + 8)
        ui.button(exit_r[0], exit_r[1], exit_r[2], exit_r[3], "終了", size=16)
        lcd.fillRect(0, s.h - ui.FOOTER_H, s.w, 2, ui.FG)  # ページ数の字の地で線が欠けるので描き直す
        ui.end()
        if st["grid"]:
            ask_covers()

    def draw_rows(shown):
        f = ui.font()
        fh = gfx.font_h(f)
        for i, it in enumerate(shown):
            y = top + i * ui.ROW_H
            ty = y + (ui.ROW_H - fh) // 2
            x = ui.MARGIN
            if it.kind == "nav":
                lcd.fillRect(x, ty + fh // 6, fh // 2, fh // 6, ui.SUB)
                lcd.fillRoundRect(x, ty + fh // 4, fh, fh * 3 // 4, 2, ui.SUB)
                x += fh + 12
            elif it.kind == "act":
                lcd.fillTriangle(x + 4, ty + 4, x + 4, ty + fh - 4, x + fh - 6, ty + fh // 2, ui.FG)
                x += fh + 12
            rw = 0
            if it.right:
                rw = status_width(it.right) + 12
                lcd.setTextColor(ui.SUB, ui.BG)
                _draw_status(it.right, s.w - ui.MARGIN, y + (ui.ROW_H - gfx.font_h(gfx.font(16))) // 2, ui.SUB, right=True)
                ui.font()
            lcd.setTextColor(ui.FG, ui.BG)
            lcd.drawString(gfx.fit(it.title, s.w - ui.MARGIN - rw - x), x, ty)
            lcd.fillRect(ui.MARGIN, y + ui.ROW_H - 1, s.w - ui.MARGIN * 2, 1, ui.LIGHT)

    def tick():
        # 届いた表紙をそのタイルだけ描く
        if pending:
            base_i = st["page"] * per()
            for k in list(pending):
                p = pending[k]
                if store.exists(p):
                    ui.begin("quality")
                    draw_tile(k, items[base_i + k])
                    ui.end()
                    del pending[k]
                elif store.exists(p + ".err"):
                    del pending[k]
        if idle is not None:
            r = idle()
            if r == "reload":  # 一覧の中身が変わった（items は入れ替え済み）
                sort_items(items, sort_key)
                st["page"] = min(st["page"], pages() - 1)
            if r:
                return True
        return False

    draw()
    reader.log("list drawn")
    ui.wait_release()
    while True:
        ev = ui.event(tick, 400)
        k = ev[0]
        move = 0
        if k == "idle":
            draw()
            continue
        if k == "A":
            move = -1
        elif k == "C":
            move = 1
        elif k == "B":
            return None
        elif k in ("tap", "long"):
            x, y = ev[1], ev[2]
            if ui.hit(hdr[0], x, y):
                ui.press(hdr[0], "戻る")
                if k == "long":
                    raise ui.ExitApp()  # 長押しはアプリを終わる（フォルダを一番上まで戻らなくてよい）
                return None
            if ui.hit(hdr[1], x, y):
                ui.press(hdr[1], "表示")
                first = st["page"] * per()
                changed = view_menu(st, sort_key)
                if changed == "grid":
                    set_first(first)  # 表紙／リストを替えただけなら、見ていた所のまま
                elif changed == "sort":
                    sort_items(items, sort_key)
                    asked.clear()
                    st["page"] = 0
                draw()
                continue
            if ui.hit(exit_r, x, y):
                ui.press(exit_r, "終了", size=16)
                raise ui.ExitApp()
            if ui.hit(prev_r, x, y):
                move = -1
            elif ui.hit(next_r, x, y):
                move = 1
            elif top <= y < top + body_h:
                base_i = st["page"] * per()
                if st["grid"]:
                    for kk in range(min(per(), len(items) - base_i)):
                        if ui.hit(tile_rect(kk), x, y):
                            gfx.epd_mode("fastest")
                            draw_tile(kk, items[base_i + kk], inverted=True)
                            lcd.display()
                            items[base_i + kk].long = k == "long"
                            return items[base_i + kk]
                    continue
                if y >= top + per() * ui.ROW_H:
                    continue
                i = base_i + (y - top) // ui.ROW_H
                if i < len(items):
                    yy = top + (i - base_i) * ui.ROW_H
                    gfx.epd_mode("fastest")
                    lcd.fillRect(0, yy, s.w, ui.ROW_H, ui.FG)
                    ui.font()
                    lcd.setTextColor(ui.BG, ui.FG)
                    lcd.drawString(gfx.fit(items[i].title, s.w - ui.MARGIN * 2), ui.MARGIN, yy + (ui.ROW_H - gfx.font_h(gfx.font())) // 2)
                    lcd.display()
                    items[i].long = k == "long"
                    return items[i]
        if move and 0 <= st["page"] + move < pages():
            st["page"] += move
            draw()


FEED_SEP = "\n<!--m5manga-next-->\n"  # キャッシュの中のページの区切り
FEED_DIR = store.ROOT + "/feeds"


def _feed_cache(href):
    import hashlib

    return "%s/%s.xml" % (FEED_DIR, "".join("%02x" % b for b in hashlib.sha256(href.encode()).digest()[:10]))


def _parse_pages(pages):
    feed = opds.parse(pages[0])
    for x in pages[1:]:
        feed.entries += opds.parse(x).entries
    return feed


def _save_feed(href, pages):
    try:
        store._mkdir(FEED_DIR)
        with open(_feed_cache(href), "wb") as f:
            f.write(FEED_SEP.encode().join(x.encode() if isinstance(x, str) else x for x in pages))
    except OSError as e:
        print("manga: feed cache", e)


def _sig(feed):
    """一覧の中身が変わったかを見るための印（フィードの更新時刻などは含めない）。"""
    return [(e.kind, e.id, e.title, e.updated, e.size, e.href, e.cover) for e in feed.entries]


def load_feed(href):
    """フィードを返す。前に取ったもの（キャッシュ）があればそれをすぐ返す（2 つ目が True）。
    無ければ全部（次のページがあれば 20 ページまで）取って、キャッシュに残す。"""
    p = _feed_cache(href)
    if store.exists(p):
        try:
            reader.log("feed cache " + href)
            pages = store.read_bytes(p).split(FEED_SEP.encode())
            reader.log("feed cache read %d" % sum(len(x) for x in pages))
            feed = _parse_pages(pages)
            reader.log("feed cache parsed %d" % len(feed.entries))
            return feed, True
        except Exception as e:  # noqa: BLE001  壊れたキャッシュは取り直す
            print("manga: feed cache", e)
    ui.message(["読み込み中…"])
    reader.log("feed get " + href)
    pages = [ub.get_text(href)]
    reader.log("feed got %d chars" % len(pages[0]))
    feed = opds.parse(pages[0])
    reader.log("feed parsed %d entries next=%s" % (len(feed.entries), feed.next))
    nxt = feed.next
    while nxt and len(pages) <= 20:
        ui.message(["読み込み中… %d" % len(feed.entries)])
        pages.append(ub.get_text(nxt))
        reader.log("feed got %d chars" % len(pages[-1]))
        more = opds.parse(pages[-1])
        feed.entries += more.entries
        nxt = more.next
        reader.log("feed parsed %d entries next=%s" % (len(feed.entries), nxt))
    _save_feed(href, pages)
    reader.log("feed saved")
    return feed, False


class FeedRefresh:
    """フォルダを開いている間に、裏で最新のフィードを取る。poll() はまだなら None、
    終われば取れたページの list（だめなら False）。"""

    def __init__(self, href):
        self.out = "%s/feed-%s.xml" % (ub.TMP, _feed_cache(href).rsplit("/", 1)[1][:-4])
        self.pages = []
        self.result = None
        self._start(href)

    def _start(self, href):
        try:
            ub.get_text_bg(href, self.out)
        except OSError as e:
            print("manga: refresh", e)
            self.result = False

    def poll(self):
        if self.result is not None:
            return self.result
        text = ub.poll_text_bg(self.out)
        if text is None:
            return None
        if text is False:
            self.result = False
            return False
        reader.log("refresh got %d chars" % len(text))
        self.pages.append(text)
        nxt = opds.parse(text).next
        if nxt and len(self.pages) <= 20:
            self._start(nxt)
            return self.result
        self.result = self.pages
        return self.result


def browse(href, title=None):
    """OPDS のフォルダをたどる。巻を開いたら、閉じたあとこのフォルダに戻る。
    前に開いたフォルダはキャッシュからすぐ出し、裏で最新を取って、変わっていたら描き直す。"""
    try:
        feed, cached = load_feed(href)
    except OSError as e:
        ui.error(e)
        return
    refresh = [FeedRefresh(href) if cached else None]
    title = title or feed.title
    books = [e for e in feed.entries if e.kind == "book"]
    for e in books:
        store.remember(e, href)
    if books:
        store.save()
    reader.log("browse remembered %d books" % len(books))
    mark = None

    def make_items():
        out = []
        for e in feed.entries:
            if e.kind == "nav":
                out.append(Item(e.title, "nav", e.id))
            else:
                out.append(Item(e.title, "book", e.id, status_text(store.book(e.id)), e.cover, e.size, e.updated))
        return out

    items = []

    # 巻のしおりを裏で取る（自動同期の本だけ）。取れたら一覧を描き直す
    marks_dir = ub.TMP + "/marks"
    want = [e.id for e in books if store.book(e.id).get("as", True)][:60]
    fetching = [False]
    if want:
        try:
            ub.get_marks_bg(want, marks_dir)
            fetching[0] = True
        except OSError as e:
            print("manga: marks", e)

    def idle():
        r = refresh_idle()
        return marks_idle() or r

    def refresh_idle():
        if refresh[0] is None:
            return False
        pages = refresh[0].poll()
        if pages is None:
            return False
        refresh[0] = None
        if not pages:
            return False  # 通信できなければキャッシュのまま
        try:
            fresh = _parse_pages(pages)
        except Exception as e:  # noqa: BLE001
            print("manga: refresh", e)
            return False
        if _sig(fresh) == _sig(feed):
            return False
        _save_feed(href, pages)
        feed.entries = fresh.entries
        nb = [e for e in feed.entries if e.kind == "book"]
        for e in nb:
            store.remember(e, href)
        if nb:
            store.save()
        items[:] = make_items()
        return "reload"

    def marks_idle():
        if not fetching[0] or not store.exists(marks_dir + "/.done"):
            return False
        fetching[0] = False
        changed = False
        for bid in want:
            try:
                with open(marks_dir + "/" + bid) as f:
                    code, _, body = f.read().partition(" ")
            except OSError:
                continue
            b = store.book(bid)
            if code == "204":
                mark = ub.UNREAD
            elif code == "200":
                mark = ub.parse_mark(body)
            else:
                continue
            if b.get("dirty") or b.get("fx"):
                continue
            if local_mark(b) != mark:
                apply_mark(b, mark)
                changed = True
        if changed:
            store.save()
            for it in items:
                if it.kind == "book":
                    it.right = status_text(store.book(it.key))
        return changed

    while True:
        items = make_items()
        reader.log("browse items")
        it = list_screen(title, items, idle if (fetching[0] or refresh[0]) else None, mark, sort_key=href)
        if it is None:
            return
        mark = it.key
        e = next(x for x in feed.entries if x.id == it.key)
        if it.kind == "nav":
            browse(e.href, e.title)
        else:
            open_volume(e.id, it.long)


# ---------------------------------------------------------------- 巻の画面


_no_cover = set()  # 取れなかった表紙（何度も待たない）


def _cover(bid):
    b = store.book(bid)
    p = store.book_dir(bid) + "/cover.jpg"
    if not store.exists(p) and b.get("cover") and bid not in _no_cover:
        try:
            ub.get_file(b["cover"], p)
        except OSError:
            pass
        if not store.exists(p):
            _no_cover.add(bid)
    return p if store.exists(p) else None


def open_volume(bid, long):
    """一覧で巻を選んだとき。タップは続きから読み、長押しは巻の画面（設定・同期）。"""
    if long:
        volume(bid)
        return
    r = open_book(bid)
    while isinstance(r, tuple):  # 次の巻を続けて読む
        bid = r[1]
        r = open_book(bid)
    if r == "volume":
        volume(bid)


def volume(bid):
    """巻の画面。読む・本ごとの設定・手動の同期。"""
    partial = False  # 設定を切り替えただけなら、表紙は描き直さない（速く）
    while True:
        b = store.book(bid)
        n = b.get("n") or 0
        reading = b.get("st") == "reading" or b.get("fx")
        items = [
            ("続きから読む" if reading else "読む"),
            ("最初から読む", "似た本を探す"),
            "自動同期: " + ("オン" if b.get("as", True) else "オフ"),
            "しおり: " + ("固定" if b.get("fx") else "自動"),
            ("サーバへ送る", "サーバから受け取る"),
            ("未読にする", "読了にする"),
        ]
        flat = []
        for it in items:
            flat += list(it) if isinstance(it, tuple) else [it]
        act = volume_menu(bid, b, items, partial)
        partial = False
        if act is None:
            return
        label = flat[act]
        if label in ("読む", "続きから読む", "最初から読む"):
            r = open_book(bid, start=0 if label == "最初から読む" else None)
            while isinstance(r, tuple):  # 次の巻を続けて読む
                bid = r[1]
                r = open_book(bid)
            if r == "close":
                return
            continue
        if label == "似た本を探す":
            similar(b.get("t") or "")
            continue
        if label.startswith("自動同期"):
            b["as"] = not b.get("as", True)
            partial = True
        elif label.startswith("しおり"):
            partial = True
            b["fx"] = not b.get("fx")
            if b["fx"]:
                b["fp"] = [b.get("p", 0), b.get("h", 0)] if b.get("st") == "reading" else [0, 0]
        elif label == "サーバへ送る":
            try:
                ui.message(["サーバへ送っています…"])
                send(bid)
                ui.notice("送りました: " + human(local_mark(b), n))
                time.sleep_ms(1200)
            except OSError as e:
                ui.error(e)
        elif label == "サーバから受け取る":
            try:
                ui.message(["サーバのしおりを読んでいます…"])
                m = ub.get_mark(bid)
                apply_mark(b, m)
                store.save()
                ui.notice("受け取りました: " + human(m, n))
                time.sleep_ms(1200)
            except OSError as e:
                ui.error(e)
        elif label == "未読にする":
            b["st"], b["p"], b["h"] = "unread", 0, 0
            changed_status(bid, b)
        elif label == "読了にする":
            b["st"] = "done"
            changed_status(bid, b)
        store.save()


def changed_status(bid, b):
    """未読・読了にしたとき。自動同期ならサーバにも送る。"""
    b["dirty"] = True
    if b.get("as", True) and not b.get("fx"):
        try:
            send(bid)
        except OSError as e:
            print("manga: status", e)


def volume_menu(bid, b, items, partial=False):
    """表紙と題名の下にボタンを並べる。押したボタンの番号（横並びも 1 つずつ数える）、戻るなら None。
    partial なら表紙と上の帯はそのままで、文字とボタンだけ描き直す。"""
    s = ui.screen()
    lcd = M5.Lcd
    cover = None if partial else _cover(bid)
    top = ui.HEADER_H + 16
    cw, ch = 200, 280
    gap = 14
    bh = 70
    y0 = top + ch + 24
    rects, labels = [], []
    for row, it in enumerate(items):
        cols = it if isinstance(it, tuple) else (it,)
        w = (s.w - ui.MARGIN * 2 - gap * (len(cols) - 1)) // len(cols)
        for k, label in enumerate(cols):
            rects.append((ui.MARGIN + k * (w + gap), y0 + row * (bh + gap), w, bh))
            labels.append(label)
    tx = ui.MARGIN + cw + 20
    if partial:
        ui.begin("fast")
        lcd.fillRect(tx, top, s.w - tx, ch, ui.BG)
        lcd.fillRect(0, y0, s.w, s.h - y0, ui.BG)
        back = ui.header_rects("戻る")[0]
    else:
        ui.begin("quality")
        lcd.fillScreen(ui.BG)
        back = ui.header("巻", "戻る")[0]
    if partial:
        pass
    elif cover:
        try:
            data = store.read_bytes(cover)
            iw, ih = reader.jpeg_size(data)
            if iw and ih:
                sc = min(cw / iw, ch / ih)
                lcd.drawImage(data, ui.MARGIN, top, int(iw * sc) + 1, int(ih * sc) + 1, 0, 0, sc, sc)
        except OSError:
            pass
    else:
        lcd.drawRect(ui.MARGIN, top, cw, ch, ui.LIGHT)
    tw = s.w - tx - ui.MARGIN
    f = ui.font()
    lh = gfx.font_h(f) + 8
    y = top
    lcd.setTextColor(ui.FG, ui.BG)
    for ln in gfx.wrap(b.get("t", ""), tw)[:5]:
        lcd.drawString(ln, tx, y)
        y += lh
    y += 12
    lcd.setTextColor(ui.SUB, ui.BG)
    lines = ["%d ページ" % (b.get("n") or 0), "端末: " + human(local_mark(b), b.get("n") or 0)]
    if b.get("fx"):
        fp = b.get("fp") or [0, 0]
        lines.append("しおりを固定（%d ページ）" % (fp[0] + 1))
    if b.get("dirty") and not b.get("fx"):
        lines.append("サーバへ送っていない変更あり")
    for ln in lines:
        for w in gfx.wrap(ln, tw):
            lcd.drawString(w, tx, y)
            y += lh
    for i, r in enumerate(rects):
        ui.button(r[0], r[1], r[2], r[3], labels[i])
    ui.end()
    ui.wait_release()
    while True:
        ev = ui.event()
        if ev[0] == "B":
            return None
        if ev[0] in ("tap", "long"):
            if ui.hit(back, ev[1], ev[2]):
                ui.press(back, "戻る")
                if ev[0] == "long":
                    raise ui.ExitApp()
                return None
            for i, r in enumerate(rects):
                if ui.hit(r, ev[1], ev[2]):
                    ui.press(r, labels[i])
                    return i


# ---------------------------------------------------------------- 読む


def _start_position(bid):
    """開く位置 (ページ, 側)。自動同期ならサーバのしおりと比べ、違えば聞く。"""
    b = store.book(bid)
    if b.get("fx"):
        fp = b.get("fp") or [0, 0]
        return fp[0], fp[1]
    local = local_mark(b)
    if b.get("as", True):
        try:
            ui.message(["サーバのしおりを確かめています…"])
            srv = ub.get_mark(bid)
        except OSError as e:
            print("manga: get_mark", e)
            srv = local
        if srv != local:
            n = b.get("n") or 0
            if not b.get("at"):
                apply_mark(b, srv)  # この端末で開いたことがなければ、サーバに合わせる
            else:
                i = ui.ask(["サーバとこの端末で、読んだ位置が違います。", "", "サーバ: " + human(srv, n), "この端末: " + human(local, n)],
                           ["サーバの位置から読む", "この端末の位置から読む"])
                if i == 0:
                    apply_mark(b, srv)
                elif i is None:
                    return None
            store.save()
    if b.get("st") == "reading":
        return b.get("p", 0), b.get("h", 0)
    return 0, 0


def _next_volume(bid):
    """同じシリーズの次の巻の Entry（無ければ None）。"""
    b = store.book(bid)
    if not b.get("series"):
        return None
    try:
        feed = opds.parse(ub.get_text(b["series"]))
    except OSError:
        return None
    books = [e for e in feed.entries if e.kind == "book"]
    for i, e in enumerate(books):
        if e.id == bid and i + 1 < len(books):
            store.remember(books[i + 1], b["series"])
            return books[i + 1]
    return None


def open_book(bid, start=None):
    """巻を読む。戻り値は "close"（一覧へ）、"volume"（巻の画面へ）、("next", 次の巻の id)。"""
    b = store.book(bid)
    if start is None:
        pos = _start_position(bid)
        if pos is None:
            return "volume"
    else:
        pos = (start, 0)
    store.touch(bid)
    store.save()
    store.trim_cache(keep=bid)
    while True:
        r = reader.Reader(bid, pos[0], pos[1]).run()
        if r != "finished":
            return r
        # 最後まで読んだ
        if not b.get("fx"):
            b["st"] = "done"
            b["dirty"] = True
            store.save()
            if b.get("as", True):
                try:
                    send(bid)
                except OSError as e:
                    print("manga: finished", e)
        ui.message(["次の巻を探しています…"])
        nxt = _next_volume(bid)
        opts = []
        if nxt:
            opts.append("次の巻を読む: " + nxt.title)
        opts += ["一覧へ戻る", "このまま読む"]
        i = ui.ask(["最後まで読みました。", "", b.get("t", "")], opts)
        if nxt and i == 0:
            return ("next", nxt.id)
        if i is not None and opts[i] == "このまま読む":
            pos = (max(0, (b.get("n") or 1) - 1), 0)
            continue
        return "close"


# ---------------------------------------------------------------- はじめ


def recent_screen():
    items = [Item(v.get("t") or k, "book", k, status_text(v), v.get("cover")) for k, v in store.recent()]
    mark = None
    while True:
        it = list_screen("続きを読む", items, mark=mark)
        if it is None:
            return
        mark = it.key
        open_volume(it.key, it.long)
        items = [Item(v.get("t") or k, "book", k, status_text(v), v.get("cover")) for k, v in store.recent()]


def similar(title):
    """題名から作者・題名・追加情報を取り出して、選んだ言葉でサーバを探す。"""
    kws = search.keywords(title)
    if not kws:
        ui.notice("題名から言葉を取り出せませんでした")
        time.sleep_ms(1200)
        return
    while True:
        i = ui.menu("似た本を探す", [label for label, _ in kws], lines=[title])
        if i is None:
            return
        find(kws[i][1])


def find(words):
    try:
        href = search.url(words)
    except OSError as e:
        ui.error(e)
        return
    browse(href, "検索: " + words)


def search_screen():
    text = ""
    while True:
        w = search.keyboard("検索", text)
        if w is None:
            return
        text = w
        find(w)


def settings_screen():
    while True:
        r = store.setting("refresh") or 0
        items = ["全面の描き直し: " + ("しない" if not r else "%d ページごと" % r),
                 "見開き: " + ("右・左に分けて出す" if store.setting("split") else "1 枚で出す")]
        i = ui.menu("設定", items)
        if i is None:
            return
        if i == 0:
            store.set_setting("refresh", (r + 1) % 11)  # しない, 1〜10
        elif i == 1:
            store.set_setting("split", not store.setting("split"))


def opened_from_shelf():
    """本棚の巻から開かれたなら、その巻の id（1 回きり）。"""
    import json

    try:
        with open("/sd/config/manga.json") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    bid = d.pop("open", None)
    if bid:
        with open("/sd/config/manga.json", "w") as f:
            json.dump(d, f)
    return bid


def main():
    try:
        _main()
    except ui.ExitApp:
        pass


def _main():
    store.load()
    ui.screen()
    if ub.conf() is None:
        ui.message(["接続先が設定されていません。", "", "SSH で " + ub.CONF + " に", '{"url": "https://…/ubooquity",',
                    ' "user": "…", "password": "…"}', "を置いてください。", "", "触ると終わります"], "マンガ")
        ui.wait_release()
        ui.event()
        return
    try:
        flush_dirty()
    except OSError:
        pass
    bid = opened_from_shelf()
    if bid:
        volume(bid)
    while True:
        i = ui.menu("マンガ", ["続きを読む", "フォルダから探す", "新着", "検索", "設定"], back="終了")
        if i is None:
            return
        if i == 0:
            recent_screen()
        elif i == 1:
            browse(ub.base() + ROOT_FEED, "フォルダ")
        elif i == 2:
            browse(ub.base() + LATEST_FEED, "新着")
        elif i == 3:
            search_screen()
        elif i == 4:
            settings_screen()


main()
