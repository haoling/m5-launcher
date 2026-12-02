# ファイル: フォルダの中身を並べて選ばせる画面
#
#   ┌──────────────────────────┐
#   │ [上へ]  /sd/books  [終了] │ ← ヘッダー
#   │ ▭ 小説                    │ ← フォルダ
#   │   吾輩は猫である.txt 12KB │ ← ファイル（右に大きさ）
#   │   …                       │
#   │ [前へ]    1/3     [次へ]  │
#   └──────────────────────────┘
#
# 移動先を選ぶときは、フォルダだけを並べ、下に「ここへ移動」を出す。
#
# Core2 のボタン: A 前のページ / B 上のフォルダ / C 次のページ
# Paper のダイヤル: 上 前のページ / 押し込み 上のフォルダ / 下 次のページ
# Paper では、下の段の「次へ」の左に「画面をきれいにする」ボタンを置く

import os
import time

import launcher
import M5
from launcher import gfx

import ui

ROOT = "/sd"
_HIDE = ("System Volume Information",)


def is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def entries(d, folders_only=False):
    """フォルダの中身 [(名前, フォルダか, 大きさ), …]。フォルダが先、名前の順。"""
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
        if folders_only and not folder:
            continue
        size = 0
        if not folder:
            if len(ent) > 3 and ent[3] >= 0:
                size = ent[3]
            else:
                try:
                    size = os.stat(d + "/" + name)[6]
                except OSError:
                    pass
        out.append((name, folder, size))
    out.sort(key=lambda e: (not e[1], e[0].lower()))
    return out


def parent(d):
    return d.rsplit("/", 1)[0] if d != ROOT and "/" in d[1:] else ROOT


def human(n):
    if n < 1024:
        return "%dB" % n
    if n < 1024 * 1024:
        return "%dKB" % ((n + 1023) // 1024)
    if n < 1024 * 1024 * 1024:
        return "%.1fMB" % (n / 1048576)
    return "%.1fGB" % (n / 1073741824)


class Browser:
    """pick が True なら移動先のフォルダを選ぶ画面にする。exclude（パス）は並べない
    （フォルダを自分の中へ移さないように）。"""

    def __init__(self, pick=False, exclude=None, src_dir=None):
        s = ui.screen()
        self.s = s
        self.pick = pick
        self.exclude = exclude
        self.src_dir = src_dir
        self.top = s.header_h
        self.rows = (s.h - s.header_h - s.footer_h) // s.row_h
        bw = 180 if ui.PAPER else 56
        bh = s.header_h - (16 if ui.PAPER else 6)
        by = (s.header_h - bh) // 2
        self.up_btn = (s.margin // 2, by, bw, bh)
        self.quit_btn = (s.w - s.margin // 2 - bw, by, bw, bh)
        fh = s.footer_h - (24 if ui.PAPER else 6)
        fy = s.h - s.footer_h + (s.footer_h - fh) // 2
        # Paper は「前へ」「次へ」を少し細くして、「次へ」の左隣に「画面をきれいにする」ボタンを置く
        if pick:
            fw = 100 if ui.PAPER else 64
        else:
            fw = 150 if ui.PAPER else 80
        self.prev_btn = (s.margin, fy, fw, fh)
        self.next_btn = (s.w - s.margin - fw, fy, fw, fh)
        gap = 12 if ui.PAPER else 6
        mx = s.margin + fw + gap
        if ui.PAPER:
            self.clean_btn = (self.next_btn[0] - gap - gfx.CLEAN_W, fy, gfx.CLEAN_W, fh)
            self.here_btn = (mx, fy, self.clean_btn[0] - gap - mx, fh)
        else:
            self.clean_btn = None
            self.here_btn = (mx, fy, s.w - mx * 2, fh)

    def _items(self, d):
        items = entries(d, self.pick)
        if self.exclude:
            items = [e for e in items if d + "/" + e[0] != self.exclude]
        return items

    def _can_here(self, d):
        return self.pick and d != self.src_dir

    def _draw(self, d, items, page, pages, mark):
        s = self.s
        lcd = M5.Lcd
        ui.begin("quality")
        lcd.fillScreen(s.bg)
        # ヘッダー
        x, y, w, h = self.up_btn
        ui.button(x, y, w, h, "上へ", d != ROOT)
        x, y, w, h = self.quit_btn
        ui.button(x, y, w, h, "やめる" if self.pick else "終了")
        f = ui.font(gfx.TEXT if not ui.PAPER else gfx.LARGE)
        lcd.setTextColor(s.fg, s.bg)
        title = d[len(ROOT) :] or "/"
        if self.pick:
            title = "移動先: " + title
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
            lcd.drawCenterString("フォルダがありません" if self.pick else "空のフォルダです", s.w // 2, self.top + s.row_h)
        for i, (name, folder, size) in enumerate(shown):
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
            nx = ix + isz + (12 if ui.PAPER else 6)
            kw = 0
            if not folder:
                kind = human(size)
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
        if self.pick:
            x, y, w, h = self.here_btn
            ui.button(x, y, w, h, "ここへ移動", self._can_here(d))
        else:
            f = ui.font(s.list_font)
            lcd.setTextColor(s.fg, s.bg)
            cx = s.w // 2
            if self.clean_btn:  # ページ番号は「前へ」と「画面をきれいにする」ボタンの間に出す
                cx = (self.prev_btn[0] + self.prev_btn[2] + self.clean_btn[0]) // 2
            lcd.drawCenterString("%d / %d" % (page + 1, pages), cx, y + (h - gfx.font_h(f)) // 2)
        if self.clean_btn:
            gfx.clean_button(*self.clean_btn)
        ui.end()

    def choose(self, d, mark=None):
        """一覧から選ばせる。

        ふだん: ("item", パス, フォルダか) か、終了なら None を返す。ファイルを触るか、
                何かを長押ししたときに返す（フォルダを触ると中に入る）。
        移動先を選ぶとき: 選んだフォルダのパスか、やめたら None を返す。
        どちらも、そのとき見ていたフォルダを self.dir に残す。
        """
        if not is_dir(d):
            d = ROOT
        self.dir = d
        items = self._items(d)
        page = self._page_of(items, mark)
        while True:
            pages = max(1, (len(items) + self.rows - 1) // self.rows)
            page = min(page, pages - 1)
            self._draw(d, items, page, pages, mark)
            ui.wait_release()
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
                    if ui.hit(self.quit_btn, x, y):
                        self._press_quit("やめる" if self.pick else "終了")
                        return None
                    if ui.hit(self.up_btn, x, y):
                        if d != ROOT:
                            go = parent(d)
                            break
                        continue
                    if self.clean_btn and ui.hit(self.clean_btn, x, y):
                        launcher.clean_screen(lambda: self._draw(d, items, page, pages, mark))  # noqa: B023 その場で呼ぶ
                        ui.wait_release()
                        continue
                    if ui.hit(self.prev_btn, x, y):
                        move = -1
                    elif ui.hit(self.next_btn, x, y):
                        move = 1
                    elif self.pick and ui.hit(self.here_btn, x, y):
                        if self._can_here(d):
                            return d
                        continue
                    elif self.top <= y < self.top + self.rows * self.s.row_h:
                        i = page * self.rows + (y - self.top) // self.s.row_h
                        if i < len(items):
                            name, folder, _ = items[i]
                            self._press(i - page * self.rows, name)
                            if folder and (k == "tap" or self.pick):
                                go = d + "/" + name
                                break
                            if k == "long":
                                ui.wait_release()
                            return ("item", d + "/" + name, folder)
                if move and 0 <= page + move < pages:
                    page += move
                    break
            if go is not None:
                mark = d.rsplit("/", 1)[-1] if len(go) < len(d) else None
                d = go
                self.dir = d
                items = self._items(d)
                page = self._page_of(items, mark)

    def _page_of(self, items, mark):
        for i, e in enumerate(items):
            if e[0] == mark:
                return i // self.rows
        return 0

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
