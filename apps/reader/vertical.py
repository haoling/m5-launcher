# リーダー: 縦書きの字の置き方
#
# 縦書きでは、字を上から下へ、行（列）を右から左へ並べる。
#   - 横向きのままでは困る字（ー・…・かっこ・英数字など）は、90 度回して置く。
#     M5GFX には字を回して描く機能が無いので、変換した本（.m5b）に同梱するフォントには、
#     変換ページで回した字形を私用領域（U+E000 から、ROT の順）に入れてある。
#   - 回した字形が無いとき（内蔵フォントなど）は、よく使う字（ー・…・「」『』（））を
#     線で描いて代わりにし、それ以外はそのまま立てて置く。
#   - 、。は字の枠の右上に、小さい「ゃ」などは少し右上に寄せる。

import ui

# 回して置く字。web/convert.js の ROT と同じ並びにすること（私用領域の番号になる）
ROT = "".join(chr(c) for c in range(0x21, 0x7F)) + "ー―—‐－─…‥～〜「」『』（）【】［］〔〕｛｝〈〉《》＜＞＝→←"
PUA = 0xE000

_DASH = "ー―—‐－─"
_DRAWN = _DASH + "…‥「」『』（）"
_PUNCT = "、。，．"
_SMALL = "ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ"


class Vertical:
    def __init__(self, font, fh, bold):
        self.font = font
        self.fh = fh
        self.bold = bold
        rot = getattr(font, "rot", "") or ""
        self.rot = {}
        for ch in rot:
            i = ROT.find(ch)
            if i >= 0:
                self.rot[ch] = chr(PUA + i)
        self.adv = {}
        self.info = {}  # 字 → (描く字, 列の左からのずれ, 上下のずれ, 送り幅, 線で描くか)。列の幅ごと

    def _info(self, ch, colw):
        """字の置き方を求めて覚える（毎回 textWidth などを呼ばないように）。"""
        fh = self.fh
        adv = self.advance(ch)
        r = self.rot.get(ch)
        if r is not None:
            info = (r, (colw - fh) // 2, 0, adv, False)
        elif ch in _DRAWN:
            info = (ch, colw // 2, 0, adv, True)
        else:
            w = ui.page_gfx().textWidth(ch)
            dx = (colw - w) // 2
            dy = 0
            if ch in _PUNCT:
                dx += fh // 2
                dy = -(fh // 2)
            elif ch in _SMALL:
                dx += fh // 8
                dy = -(fh // 8)
            info = (ch, dx, dy, adv, False)
        self.info[ch] = info
        return info

    def draw_column(self, text, colx, colw, y, fg):
        """1 列（行）の字を上から置く。背景は透明で描く。ページの字の数だけ回るので、
        字ごとの置き方は覚えておき、ここでは描くだけにする。"""
        draw = ui.page_gfx().drawString
        info = self.info
        bold = self.bold
        for ch in text:
            it = info.get(ch)
            if it is None:
                it = self._info(ch, colw)
            g, dx, dy, adv, shape = it
            if shape:
                self._shape(ch, colx + dx, y, fg)
            else:
                draw(g, colx + dx, y + dy)
                if bold:
                    draw(g, colx + dx + 1, y + dy)
            y += adv

    def advance(self, ch):
        """字の縦の送り幅（ドット）。今のフォントが設定されていること。"""
        a = self.adv.get(ch)
        if a is not None:
            return a
        fh = self.fh
        if ch in self.rot:
            a = ui.page_gfx().textWidth(ch)  # 回すと、横幅が縦の長さになる
        elif ch in _DRAWN:
            a = fh
        elif ch == " ":
            a = fh // 2
        else:
            # 立てて置く字は、半角でも字の高さだけ送る（詰めると上下の字が重なる）
            a = fh
        self.adv[ch] = a
        return a

    def _line(self, x0, y0, x1, y1, fg):
        lcd = ui.page_gfx()
        t = max(1, self.fh // 14) + (1 if self.bold else 0)
        for k in range(t):
            if x0 == x1:
                lcd.drawLine(x0 + k, y0, x1 + k, y1, fg)
            else:
                lcd.drawLine(x0, y0 + k, x1, y1 + k, fg)

    def _poly(self, pts, fg):
        lcd = ui.page_gfx()
        t = max(1, self.fh // 14) + (1 if self.bold else 0)
        for k in range(t):
            for i in range(len(pts) - 1):
                lcd.drawLine(pts[i][0] + k, pts[i][1], pts[i + 1][0] + k, pts[i + 1][1], fg)

    def _shape(self, ch, cx, y, fg):
        """回した字形が無いときに、よく使う字を線で描く。cx は列の真ん中。"""
        fh = self.fh

        def p(fx, fy):
            return cx + int(fh * fx), y + int(fh * fy)

        if ch in _DASH:
            x, y0 = p(0, 0.1)
            self._line(x, y0, x, p(0, 0.9)[1], fg)
        elif ch in "…‥":
            n = 3 if ch == "…" else 2
            rr = max(1, fh // 14)
            for i in range(n):
                x, yy = p(0, (2 * i + 1) / (2 * n))
                ui.page_gfx().fillCircle(x, yy, rr, fg)
        elif ch in "「『":
            # ﹁: 下半分に、横棒と右の縦棒
            self._poly([p(-0.35, 0.55), p(0.3, 0.55), p(0.3, 0.95)], fg)
            if ch == "『":
                self._poly([p(-0.35, 0.68), p(0.17, 0.68), p(0.17, 0.95)], fg)
        elif ch in "」』":
            # ﹂: 上半分に、左の縦棒と横棒
            self._poly([p(-0.3, 0.05), p(-0.3, 0.45), p(0.35, 0.45)], fg)
            if ch == "』":
                self._poly([p(-0.17, 0.05), p(-0.17, 0.32), p(0.35, 0.32)], fg)
        elif ch == "（":
            # ︵: 下半分に、上に凸の弧
            self._poly([p(-0.35, 0.95), p(-0.25, 0.7), p(0, 0.62), p(0.25, 0.7), p(0.35, 0.95)], fg)
        elif ch == "）":
            # ︶: 上半分に、下に凸の弧
            self._poly([p(-0.35, 0.05), p(-0.25, 0.3), p(0, 0.38), p(0.25, 0.3), p(0.35, 0.05)], fg)
