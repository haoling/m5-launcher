# 天気: スマホ（Android の Gadgetbridge）経由で、今日〜明後日の細かい天気と週間予報を見る
#
# 起動するとまず残してある天気（/sd/config/weather.json）を出し、続けてスマホ経由で
# /sd/config/phone.json の url（detail=1 付き）を取ってきて描き直す。url が返す JSON の形は
# wx.py と README の「天気」を参照。
#
# 操作:
#   Paper: 上のタブ（日ごと / 週間 / 更新 / 終了）を触る。ダイヤルの上下でも画面を切り替え、
#          押し込むと更新。タブの右のキラキラのボタンで画面をきれいにする（塗り直して描き直す。
#          取ってきている間は出さない）
#   Core2: A 前の画面（最初の画面なら終了）/ B 更新 / C 次の画面
#          画面は 今日 → 明日 → 明後日 → 週間

import M5
import time

import launcher
from launcher import gfx

import draw
import wx

T = draw.init()


class Quit(Exception):
    pass


class Input:
    def __init__(self):
        self.touching = True  # 起動したときのタッチは数えない

    def poll(self):
        """"A" / "B" / "C" / ("tap", x, y) / None。"""
        M5.update()
        if M5.BtnA.wasPressed():
            return "A"
        if M5.BtnB.wasPressed():
            return "B"
        if M5.BtnC.wasPressed():
            return "C"
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            return None
        if n > 0 and not self.touching:
            self.touching = True
            x, y = M5.Touch.getX(), M5.Touch.getY()
            if 0 <= y < T.h:  # Core2 の画面外（A/B/C ボタン）は除く
                return ("tap", x, y)
        elif n == 0:
            self.touching = False
        return None


PAPER_TABS = ("日ごと", "週間", "更新", "終了")


class App:
    def __init__(self):
        self.inp = Input()
        # microSD を読むものは、描き始める前に済ませておく（画面と同じ SPI バスなので、
        # 描いている途中に読むと固まる）
        wx.utc_offset()
        self.cache = wx.load()
        self.view = 0  # Paper: 0 日ごと / 1 週間。Core2: 画面の番号（最後が週間）
        self.busy = False
        self.error = None

    # ------------------------------------------------------------ データ

    def today(self):
        return wx.today_str()

    def days(self):
        return wx.days_from(self.cache, self.today())

    def short_days(self):
        """日ごとの画面に出す日（今日〜明後日。天気の文がある日）。"""
        ds = [d for d in self.days()[:3] if d.get("w")]
        return ds or self.days()[:1]

    def pages(self):
        """Core2 の画面の並び: [日, 日, ..., "week"]。"""
        return self.short_days() + ["week"]

    def refresh(self):
        self.busy = True
        self.error = None
        self.draw()

        def check():
            # 取ってきている間も、終了の操作だけは受け付ける
            ev = self.inp.poll()
            if ev is None:
                return
            if T.paper and isinstance(ev, tuple) and ev[2] < T.hdr and draw.tab_at(ev[1], len(PAPER_TABS)) == 3:
                raise Quit()
            if not T.paper and ev == "A" and self.view == 0:
                raise Quit()

        try:
            c, why = wx.fetch(check)
        except Quit:
            raise
        except Exception as e:  # noqa: BLE001
            c, why = None, repr(e)
        self.busy = False
        if c is not None:
            self.cache = c
        else:
            self.error = why
        if not T.paper:
            self.view = min(self.view, len(self.pages()) - 1)
        self.draw()

    # ------------------------------------------------------------ 描く

    def status(self):
        if self.busy:
            return "スマホから取得中…"
        parts = []
        if self.error:
            parts.append("取得できませんでした: " + self.error)
        if self.cache:
            at = wx.report_label(self.cache["data"].get("at", ""))
            parts.append(at + "（" + wx.fetched_label(self.cache) + "）" if at else wx.fetched_label(self.cache))
        return " / ".join(parts)

    def draw(self):
        lcd = M5.Lcd
        if T.paper:
            gfx.epd_mode("quality" if not self.busy else "text")
        lcd.startWrite()
        try:
            lcd.fillScreen(T.bg)
            if T.paper:
                self.draw_paper()
            else:
                self.draw_core2()
        finally:
            lcd.endWrite()

    def no_data(self, y0, h):
        lines = ["天気がまだありません。"]
        if self.busy:
            lines.append("スマホから取得しています…")
        elif self.error:
            lines.append(self.error)
        draw.message(lines, y0, h)

    def draw_paper(self):
        # 取ってきている間は「画面をきれいにする」を受け付けないので、ボタンも出さない
        draw.tabs(PAPER_TABS, self.view, not self.busy)
        y0 = T.hdr
        h = T.h - T.hdr - T.ftr
        days = self.days()
        if not days:
            self.no_data(y0, h)
        elif self.view == 0:
            ds = self.short_days()
            ch = h // 3
            for i, d in enumerate(ds[:3]):
                draw.day_card(d, self.today(), 0, y0 + i * ch, T.w, ch)
        else:
            draw.week(days, self.today(), self.cache["data"].get("normal"), 0, y0 + 4, T.w, h - 4)
        draw.footer(None, self.status())

    def draw_core2(self):
        pages = self.pages()
        self.view = min(self.view, len(pages) - 1)
        page = pages[self.view] if self.days() else None
        right = "取得中" if self.busy else ("失敗" if self.error else wx.fetched_label(self.cache)[-8:-3].strip())
        if page is None:
            title = "天気"
        elif page == "week":
            title = "週間予報"
        else:
            rel, md = wx.date_label(page.get("d", ""), self.today())
            title = (rel + " " if rel else "") + md
        draw.header(title, right, self.busy)
        y0 = T.hdr
        h = T.h - T.hdr - T.ftr
        if page is None:
            self.no_data(y0, h)
        elif page == "week":
            draw.week(self.days(), self.today(), self.cache["data"].get("normal"), 0, y0, T.w, h)
        else:
            draw.day_card(page, self.today(), 0, y0, T.w, h)
        draw.footer(("終了" if self.view == 0 else "◀", "更新", "▶" if self.view < len(pages) - 1 else ""), "")

    # ------------------------------------------------------------ 操作

    def handle(self, ev):
        if T.paper:
            if isinstance(ev, tuple):
                if ev[2] >= T.hdr:
                    return
                i = draw.tab_at(ev[1], len(PAPER_TABS))
                if i == "clean":
                    launcher.clean_screen(self.draw)  # 今の画面を描き直す（天気と選んだ画面はそのまま）
                    return
                if i is None:
                    return
            else:
                i = {"A": 1 - self.view, "C": 1 - self.view, "B": 2}[ev]  # ダイヤル: 上下で切り替え・押して更新
            if i == 3:
                raise Quit()
            if i == 2:
                self.refresh()
            elif i != self.view:
                self.view = i
                self.draw()
            return
        n = len(self.pages())
        if ev == "A":
            if self.view == 0:
                raise Quit()
            self.view -= 1
            self.draw()
        elif ev == "C":
            if self.view < n - 1:
                self.view += 1
                self.draw()
        elif ev == "B":
            self.refresh()
        elif isinstance(ev, tuple):  # 画面の左半分・右半分を触っても前・次へ（触って終わりにはしない）
            if ev[1] >= T.w // 2:
                self.handle("C")
            elif self.view > 0:
                self.handle("A")

    def run(self):
        self.refresh()  # 残してある天気を「取得中」で出してから、取ってきて描き直す
        while True:
            ev = self.inp.poll()
            if ev is not None:
                self.handle(ev)
            time.sleep_ms(20)


def main():
    try:
        App().run()
    except Quit:
        pass
    M5.Lcd.fillScreen(T.bg)
    launcher.home()


main()
