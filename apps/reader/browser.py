# リーダー: microSD のファイルを選ぶ画面
#
#   ┌──────────────────────────┐
#   │ [上へ]  /sd/books  [終了] │ ← ヘッダー
#   │ ▭ 小説                    │ ← フォルダ
#   │   吾輩は猫である.txt  TXT │ ← ファイル（右に種類）
#   │   …                       │
#   │ [前へ]    1/3     [次へ]  │
#   └──────────────────────────┘
#
# Core2 のボタン: A 前のページ / B 上のフォルダ / C 次のページ
# Paper のダイヤル: 上 前のページ / 押し込み 上のフォルダ / 下 次のページ

import os
import time

import M5
from launcher import gfx

import books
import images
import ui

ROOT = "/sd"
_HIDE = ("System Volume Information", "LOST.DIR", "config", "apps")


def is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def entries(d):
    """フォルダの中身 [(名前, フォルダか), …]。読めるファイルとフォルダだけ。"""
    out = []
    try:
        it = os.ilistdir(d)
    except OSError:
        return out
    for ent in it:
        name = ent[0]
        if name.startswith(".") or (d == ROOT and name in _HIDE):
            continue
        folder = ent[1] == 0x4000
        if folder or books.is_book_name(name) or images.is_image_name(name):
            out.append((name, folder))
    out.sort(key=lambda e: (not e[1], e[0].lower()))
    return out


def image_files(d):
    """フォルダの中の画像ファイル（一覧と同じ順）。"""
    return [n for n, folder in entries(d) if not folder and images.is_image_name(n)]


def parent(d):
    return d.rsplit("/", 1)[0] if d != ROOT and "/" in d[1:] else ROOT


def _kind(name):
    e = books.ext(name)
    return "JPG" if e == "jpeg" else e.upper()[:4]


class Browser:
    def __init__(self):
        s = ui.screen()
        self.s = s
        self.top = s.header_h
        self.rows = (s.h - s.header_h - s.footer_h) // s.row_h
        bw = 180 if ui.PAPER else 80
        bh = s.header_h - (16 if ui.PAPER else 6)
        by = (s.header_h - bh) // 2
        self.up_btn = (s.margin // 2, by, bw if ui.PAPER else 56, bh)
        self.quit_btn = (s.w - s.margin // 2 - (bw if ui.PAPER else 56), by, bw if ui.PAPER else 56, bh)
        fh = s.footer_h - (24 if ui.PAPER else 6)
        fy = s.h - s.footer_h + (s.footer_h - fh) // 2
        self.clean_btn = None
        if ui.PAPER:
            # Paper は「前へ」「次へ」を少し細くして、ページ番号の右に「画面をきれいにする」ボタンを置く
            fbw = bw - 30
            self.prev_btn = (s.margin, fy, fbw, fh)
            self.next_btn = (s.w - s.margin - fbw, fy, fbw, fh)
            self.clean_btn = (self.next_btn[0] - 12 - gfx.CLEAN_W, fy, gfx.CLEAN_W, fh)
        else:
            self.prev_btn = (s.margin, fy, bw, fh)
            self.next_btn = (s.w - s.margin - bw, fy, bw, fh)

    def _draw(self, d, items, page, pages, mark):
        s = self.s
        lcd = M5.Lcd
        ui.begin("quality")
        lcd.fillScreen(s.bg)
        # ヘッダー
        x, y, w, h = self.up_btn
        ui.button(x, y, w, h, "上へ", d != ROOT)
        x, y, w, h = self.quit_btn
        ui.button(x, y, w, h, "終了")
        f = ui.font(gfx.TEXT if not ui.PAPER else gfx.LARGE)
        lcd.setTextColor(s.fg, s.bg)
        title = d[len(ROOT) :] or "/"
        left = self.up_btn[0] + self.up_btn[2] + 6
        width = self.quit_btn[0] - 6 - left
        lcd.drawCenterString(gfx.fit(title, width), left + width // 2, (s.header_h - gfx.font_h(f)) // 2)
        lcd.fillRect(0, s.header_h - 2, s.w, 2, s.fg)
        # 一覧
        f = ui.font(s.list_font)
        fh = gfx.font_h(f)
        kf = gfx.font(gfx.TEXT)
        shown = items[page * self.rows : (page + 1) * self.rows]
        if not items:
            lcd.setTextColor(s.sub, s.bg)
            lcd.drawCenterString("読めるファイルがありません", s.w // 2, self.top + s.row_h)
        for i, (name, folder) in enumerate(shown):
            y = self.top + i * s.row_h
            bg = s.light if name == mark else s.bg
            if bg != s.bg:
                lcd.fillRect(0, y, s.w, s.row_h, bg)
            ty = y + (s.row_h - fh) // 2
            ix = s.margin
            isz = fh
            if folder:
                # フォルダの形を描く（フォントに字形が無いため）
                lcd.fillRect(ix, ty + isz // 6, isz // 2, isz // 6, s.sub)
                lcd.fillRoundRect(ix, ty + isz // 4, isz, isz * 3 // 4, 2, s.sub)
            lcd.setFont(f)
            lcd.setTextColor(s.fg, bg)
            nx = ix + isz + (12 if ui.PAPER else 6)
            kind = "" if folder else _kind(name)
            kw = 0
            if kind:
                lcd.setFont(kf)
                kw = lcd.textWidth(kind) + 8
                lcd.setTextColor(s.sub, bg)
                lcd.drawRightString(kind, s.w - s.margin, y + (s.row_h - gfx.font_h(kf)) // 2)
                lcd.setFont(f)
                lcd.setTextColor(s.fg, bg)
            lcd.drawString(gfx.fit(name, s.w - s.margin - kw - nx), nx, ty)
            lcd.fillRect(s.margin, y + s.row_h - 1, s.w - s.margin * 2, 1, s.light)
        # フッター
        lcd.fillRect(0, s.h - s.footer_h, s.w, 2, s.fg)
        x, y, w, h = self.prev_btn
        ui.button(x, y, w, h, "前へ", page > 0)
        x, y, w, h = self.next_btn
        ui.button(x, y, w, h, "次へ", page < pages - 1)
        f = ui.font(s.list_font)
        lcd.setTextColor(s.fg, s.bg)
        cx = s.w // 2
        if self.clean_btn is not None:
            cx = (self.prev_btn[0] + self.prev_btn[2] + self.clean_btn[0]) // 2  # 「前へ」とボタンの間
            ui.draw_clean(self.clean_btn)
        lcd.drawCenterString("%d / %d" % (page + 1, pages), cx, y + (h - gfx.font_h(f)) // 2)
        ui.end()

    def choose(self, d, mark=None):
        """ファイルを選ばせる。選んだファイルのパスか、終了なら None を返す。"""
        if not is_dir(d):
            d = ROOT
        page = 0
        items = entries(d)
        for i, (name, _) in enumerate(items):
            if name == mark:
                page = i // self.rows
        while True:
            pages = max(1, (len(items) + self.rows - 1) // self.rows)
            page = min(page, pages - 1)
            self._draw(d, items, page, pages, mark)
            go = None  # 開くフォルダ
            while True:
                ev = ui.event()
                k = ev[0]
                move = 0
                if k == "A":
                    move = -1
                elif k == "C":
                    move = 1
                elif k == "B":
                    if d != ROOT:
                        go = parent(d)
                        break
                    continue
                elif k in ("tap", "long"):
                    x, y = ev[1], ev[2]
                    if _hit(self.quit_btn, x, y):
                        self._press_quit("終了")
                        return None
                    if _hit(self.up_btn, x, y):
                        if d != ROOT:
                            go = parent(d)
                            break
                        continue
                    if self.clean_btn is not None and _hit(self.clean_btn, x, y):
                        ui.clean(lambda: self._draw(d, items, page, pages, mark))
                        continue
                    if _hit(self.prev_btn, x, y):
                        move = -1
                    elif _hit(self.next_btn, x, y):
                        move = 1
                    elif self.top <= y < self.top + self.rows * self.s.row_h:
                        i = page * self.rows + (y - self.top) // self.s.row_h
                        if i < len(items):
                            name, folder = items[i]
                            self._press(i - page * self.rows, name)
                            if folder:
                                go = d + "/" + name
                                break
                            return d + "/" + name
                if move and 0 <= page + move < pages:
                    page += move
                    break
            if go is not None:
                mark = d.rsplit("/", 1)[-1] if len(go) < len(d) else None
                d = go
                items = entries(d)
                page = 0
                for i, (name, _) in enumerate(items):
                    if name == mark:
                        page = i // self.rows

    def _press_quit(self, label):
        """終了ボタンを反転して、押せたことが分かるようにする。

        この後すぐ再起動するので、書き換えが画面に出るまで少し待つ。
        """
        gfx.epd_mode("fastest")
        x, y, w, h = self.quit_btn
        ui.button(x, y, w, h, label, inverted=True)
        time.sleep_ms(400 if ui.PAPER else 150)

    def _press(self, slot, name):
        """触った行を反転して、押したことが分かるようにする。"""
        s = self.s
        lcd = M5.Lcd
        gfx.epd_mode("fastest")
        y = self.top + slot * s.row_h
        lcd.fillRect(0, y, s.w, s.row_h, s.fg)
        f = ui.font(s.list_font)
        lcd.setTextColor(s.bg, s.fg)
        lcd.drawString(gfx.fit(name, s.w - s.margin * 2), s.margin, y + (s.row_h - gfx.font_h(f)) // 2)


def _hit(r, x, y):
    return r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]
