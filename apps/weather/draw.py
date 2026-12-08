# 天気: 画面（Paper は縦 540x960 の白黒、Core2 は 320x240 のカラー）
#
# 画面は 2 種類:
#   日ごと: 今日・明日・明後日の天気の文・最高／最低気温・湿度・風・6 時間ごとの降水確率
#           （Paper は 3 日を縦に並べ、Core2 は 1 日ずつ）
#   週間:   7 日分の天気・最高／最低気温（と幅）・降水確率・湿度（Paper だけ）・信頼度、平年の気温

import math

import M5
from launcher import gfx

import wx


class Theme:
    pass


T = None


def init():
    global T
    lcd = M5.Lcd
    t = Theme()
    t.paper = gfx.is_epd()
    if t.paper and lcd.width() > lcd.height():  # Paper は縦向きで使う
        lcd.setRotation((lcd.getRotation() + 1) % 4)
    t.w = lcd.width()
    t.h = lcd.height()
    t.txt = gfx.font()
    t.txt_h = gfx.font_h(t.txt)
    t.big = gfx.font(gfx.LARGE)
    t.big_h = gfx.font_h(t.big)
    F = lcd.FONTS
    if t.paper:
        t.num, t.num_h = F.DejaVu40, 40
        t.hdr, t.ftr = 64, 44
        t.bg, t.fg, t.sub, t.grid = 0xFFFFFF, 0x000000, 0x555555, 0xBBBBBB
        t.hi, t.lo = 0x000000, 0x000000
        t.sel_bg, t.sel_fg = 0x000000, 0xFFFFFF
        t.sun, t.cloud, t.rain, t.snow, t.ink = 0xBBBBBB, 0xDDDDDD, 0x555555, 0xFFFFFF, 0x000000
        t.bar = 0x999999
    else:
        t.num, t.num_h = F.DejaVu24, 24
        t.hdr, t.ftr = 26, 24
        t.bg, t.fg, t.sub, t.grid = 0x101418, 0xFFFFFF, 0x9AA4AE, 0x2A323A
        t.hi, t.lo = 0xEB5757, 0x56CCF2
        t.sel_bg, t.sel_fg = 0x2D9CDB, 0xFFFFFF
        t.sun, t.cloud, t.rain, t.snow, t.ink = 0xF2C94C, 0xB8C2CC, 0x2D9CDB, 0xFFFFFF, 0x101418
        t.bar = 0x2D9CDB
    T = t
    return t


# ---------------------------------------------------------------- 小物


def _text(s, x, y, font=None, color=None, align="l", scale=1):
    lcd = M5.Lcd
    lcd.setFont(font or T.txt)
    lcd.setTextSize(scale)
    c = T.fg if color is None else color
    lcd.setTextColor(c, c)  # 文字色と背景色が同じだと背景を塗らない
    w = lcd.textWidth(s)
    left = x if align == "l" else (x - w if align == "r" else x - w // 2)
    lcd.drawString(s, left, y)
    lcd.setTextSize(1)
    return left + w


def _width(s, font=None, scale=1):
    lcd = M5.Lcd
    lcd.setFont(font or T.txt)
    lcd.setTextSize(scale)
    w = lcd.textWidth(s)
    lcd.setTextSize(1)
    return w


def _fit(s, width, font=None):
    M5.Lcd.setFont(font or T.txt)
    return gfx.fit(s, width)


def _degc(x, y, color=None):
    """「°C」を描く（日本語フォントに「℃」が無いので、丸を描いて ASCII の C を並べる）。
    (x, y) は本文の字の左上。描き終わった右端を返す。"""
    c = T.fg if color is None else color
    r = max(2, T.txt_h // 9)
    M5.Lcd.drawCircle(x + r + 1, y + r + 2, r, c)
    if T.paper:
        M5.Lcd.drawCircle(x + r + 1, y + r + 2, r - 1, c)
    return _text("C", x + r * 2 + 3, y, color=c)


def _thick(x0, y0, x1, y1, w, color):
    """太さ w の線（三角形 2 つで）。"""
    dx, dy = x1 - x0, y1 - y0
    n = math.sqrt(dx * dx + dy * dy) or 1
    ox, oy = -dy / n * w / 2, dx / n * w / 2
    p = [(int(x0 + ox), int(y0 + oy)), (int(x0 - ox), int(y0 - oy)), (int(x1 - ox), int(y1 - oy)), (int(x1 + ox), int(y1 + oy))]
    lcd = M5.Lcd
    lcd.fillTriangle(p[0][0], p[0][1], p[1][0], p[1][1], p[2][0], p[2][1], color)
    lcd.fillTriangle(p[0][0], p[0][1], p[2][0], p[2][1], p[3][0], p[3][1], color)


# ---------------------------------------------------------------- アイコン（s は一辺の長さ）


def _sun(cx, cy, s):
    lcd = M5.Lcd
    r = int(s * 0.24)
    lw = max(2, s // 18)
    for i in range(8):
        a = math.pi * i / 4
        _thick(cx + math.cos(a) * r * 1.35, cy + math.sin(a) * r * 1.35,
               cx + math.cos(a) * r * 1.85, cy + math.sin(a) * r * 1.85, lw + 2, T.ink)
        _thick(cx + math.cos(a) * r * 1.35, cy + math.sin(a) * r * 1.35,
               cx + math.cos(a) * r * 1.85, cy + math.sin(a) * r * 1.85, lw, T.sun)
    lcd.fillCircle(cx, cy, r + 2, T.ink)
    lcd.fillCircle(cx, cy, r, T.sun)


def _cloud(cx, cy, s):
    lcd = M5.Lcd
    parts = (
        (-0.20, 0.06, 0.19),
        (0.02, -0.08, 0.26),
        (0.24, 0.08, 0.17),
    )
    base = (int(cx - s * 0.20), int(cy + s * 0.06), int(s * 0.44), int(s * 0.19))
    for grow, color in ((2, T.ink), (0, T.cloud)):
        for px, py, pr in parts:
            lcd.fillCircle(int(cx + px * s), int(cy + py * s), int(pr * s) + grow, color)
        lcd.fillRect(base[0] - grow, base[1] - grow, base[2] + grow * 2, base[3] + grow * 2, color)


def _rain(cx, cy, s):
    _cloud(cx, int(cy - s * 0.12), s)
    lw = max(2, s // 16)
    for i in (-1, 0, 1):
        x = cx + i * s * 0.2
        _thick(x + s * 0.04, cy + s * 0.22, x - s * 0.04, cy + s * 0.40, lw, T.rain)


def _snow(cx, cy, s):
    _cloud(cx, int(cy - s * 0.12), s)
    r = max(2, s // 16)
    lcd = M5.Lcd
    for i, dy in ((-1, 0.26), (0, 0.36), (1, 0.26)):
        x, y = int(cx + i * s * 0.2), int(cy + dy * s)
        lcd.fillCircle(x, y, r + 1, T.ink)
        lcd.fillCircle(x, y, r, T.snow)


def icon(kind, cx, cy, s):
    if kind == "晴":
        _sun(cx, cy, s)
    elif kind == "曇":
        _cloud(cx, cy, s)
    elif kind == "雨":
        _rain(cx, cy, s)
    elif kind == "雪":
        _snow(cx, cy, s)
    else:
        _text("?", cx, cy - T.txt_h // 2, align="c", color=T.sub)


def day_icon(day, x, y, s):
    """(x, y) を左上とする一辺 s の四角に、主な天気を大きく、次の天気を右下に小さく描く。"""
    main, link, sub = wx.kinds(day)
    if sub:
        icon(main, x + s * 2 // 5, y + s * 2 // 5, s * 3 // 4)
        icon(sub, x + s * 3 // 4, y + s * 3 // 4, s // 2)
        mark = "/" if link == "時々" else "→"
        _text(mark, x + s * 3 // 8, y + s * 3 // 4, color=T.sub, align="c")
    else:
        icon(main, x + s // 2, y + s // 2, s)


# ---------------------------------------------------------------- ヘッダーとフッター


CLEAN_W = gfx.CLEAN_W  # Paper の「画面をきれいにする」ボタンの幅


def tabs_w():
    """Paper のタブを並べる幅（右端に「画面をきれいにする」ボタンを置く分を除く）。"""
    return T.w - CLEAN_W - 8


def clean_x():
    """Paper の「画面をきれいにする」ボタンの左端（タブの右）。"""
    return T.w - CLEAN_W - 4


def tabs(labels, sel, clean=True):
    """Paper の上のタブ。右端に「画面をきれいにする」ボタン（clean が偽なら、その場所は空けておく）。"""
    lcd = M5.Lcd
    lcd.fillRect(0, 0, T.w, T.hdr, T.bg)
    n = len(labels)
    tw = tabs_w() // n
    for i, label in enumerate(labels):
        x = i * tw
        if i == sel:
            lcd.fillRect(x + 2, 2, tw - 4, T.hdr - 6, T.sel_bg)
            _text(label, x + tw // 2, (T.hdr - T.txt_h) // 2, color=T.sel_fg, align="c")
        else:
            lcd.drawRect(x + 6, 6, tw - 12, T.hdr - 14, T.fg)
            _text(label, x + tw // 2, (T.hdr - T.txt_h) // 2, align="c")
    if clean:
        gfx.clean_button(clean_x(), 4, CLEAN_W, T.hdr - 10, T.fg, T.bg)
    lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)


def tab_at(x, n):
    """Paper のタブの番号。「画面をきれいにする」ボタンなら "clean"、どれでもなければ None。"""
    if x >= clean_x():
        return "clean"
    i = x * n // tabs_w()
    return i if i < n else None


def header(title, right, busy):
    """Core2 の上の帯。"""
    lcd = M5.Lcd
    lcd.fillRect(0, 0, T.w, T.hdr, 0x1E252C)
    _text(_fit(title, T.w - 90, T.big), 6, (T.hdr - T.big_h) // 2, T.big)
    _text(right, T.w - 18, (T.hdr - T.txt_h) // 2, color=T.sub, align="r")
    lcd.fillCircle(T.w - 8, T.hdr // 2, 4, T.sel_bg if busy else T.grid)


def footer(labels, status):
    lcd = M5.Lcd
    y0 = T.h - T.ftr
    lcd.fillRect(0, y0, T.w, T.ftr, T.bg)
    if T.paper:
        lcd.fillRect(0, y0, T.w, 2, T.fg)
        _text(_fit(status, T.w - 32), 16, y0 + (T.ftr - T.txt_h) // 2 + 1, color=T.sub)
        return
    for x, label in zip((55, 160, 265), labels):  # Core2 の A / B / C の位置
        _text(label, x, y0 + (T.ftr - T.txt_h) // 2, color=T.sel_bg if x == 160 else T.sub, align="c")


def message(lines, y0, h):
    """本文の真ん中に何行か出す（天気が無いとき）。"""
    lcd = M5.Lcd
    lcd.setFont(T.txt)
    rows = []
    for line in lines:
        rows += gfx.wrap(line, T.w - 40)
    y = y0 + (h - len(rows) * (T.txt_h + 8)) // 2
    for line in rows:
        _text(line, T.w // 2, y, align="c", color=T.sub)
        y += T.txt_h + 8


# ---------------------------------------------------------------- 日ごと


def _pops(day, x, y, w, h):
    """6 時間ごとの降水確率を 4 つの枠に。"""
    lcd = M5.Lcd
    cw = w // 4
    for i, (hour, p) in enumerate(wx.pop_slots(day)):
        cx = x + i * cw
        lcd.drawRect(cx + 2, y, cw - 4, h, T.grid)
        if p is not None and p > 0:
            bh = (h - 2) * p // 100
            lcd.fillRect(cx + 3, y + h - 1 - bh, cw - 6, bh, T.bar if not T.paper else 0xDDDDDD)
        label = "%d-%d時" % (hour, hour + 6)
        val = ("%d%%" % p) if p is not None else "--"
        if T.paper:
            _text(label, cx + cw // 2, y + 6, color=T.sub, align="c")
            _text(val, cx + cw // 2, y + h - T.txt_h - 6, align="c")
        else:
            _text(label, cx + cw // 2, y + 2, color=T.sub, align="c")
            _text(val, cx + cw // 2, y + h - T.txt_h - 2, align="c")


def day_card(day, today, x, y, w, h, show_head=True):
    """1 日分。Paper は 3 日を縦に、Core2 は 1 日で本文いっぱいに描く。"""
    lcd = M5.Lcd
    rel, md = wx.date_label(day.get("d", ""), today)
    hi, lo = wx.temps(day)
    w_text = day.get("w") or wx.short(day)
    wind = day.get("wind")
    if T.paper:
        right = x + 16
        if rel:
            right = _text(rel, x + 16, y + 10, scale=2) + 12
        _text(md, right, y + 10 + 24 - T.txt_h // 2)
        # 見出し 10〜58 / アイコンと文 64〜196 / 降水確率 h-80〜h-8
        s = 124
        top = y + 66
        day_icon(day, x + 16, top, s)
        cx = x + 16 + s + 20
        cw = x + w - 16 - cx
        lcd.setFont(T.txt)
        ty = top
        for line in gfx.wrap(w_text, cw)[:2]:
            _text(line, cx, ty)
            ty += T.txt_h + 6
        ty = top + 58
        if hi != "-" or lo != "-":
            nx = cx
            for label, v in (("最高", hi), ("最低", lo)):
                if v == "-":
                    continue
                nx = _text(label, nx, ty + 40 - T.txt_h, color=T.sub) + 6
                nx = _text(v, nx, ty, T.num) + 4
                nx = _degc(nx, ty + 40 - T.txt_h) + 24
        # 湿度の幅は、風が無くて場所が空いているときだけ
        extra = "  ".join(v for v in (wx.humidity(day, wide=not wind), ("風 " + wind) if wind else "") if v)
        if extra:
            _text(_fit(extra, cw), cx, top + 106, color=T.sub)
        _pops(day, x + 12, y + h - 80, w - 24, 72)
        lcd.fillRect(x, y + h - 2, w, 2, T.grid)
        return
    # Core2
    s = 76
    day_icon(day, x + 6, y + 4, s)
    cx = x + s + 14
    cw = x + w - 8 - cx
    lcd.setFont(T.big)
    ty = y + 4
    for line in gfx.wrap(w_text, cw)[:2]:
        _text(line, cx, ty, T.big)
        ty += T.big_h + 4
    ty = y + 46
    nx = cx
    for v, color in ((hi, T.hi), (lo, T.lo)):
        if v != "-":
            nx = _text(v, nx, ty, T.num, color) + 2
            nx = _degc(nx, ty + T.num_h - T.txt_h, color) + 12
    extra = "  ".join(v for v in (wx.humidity(day, wide=False), ("風 " + wind) if wind else "") if v)
    if extra:
        _text(_fit(extra, w - 16), x + 8, y + 92, color=T.sub)
    _pops(day, x + 4, y + 112, w - 8, 72)


# ---------------------------------------------------------------- 週間


def week(days, today, normal, x, y, w, h):
    lcd = M5.Lcd
    n = max(1, min(7, len(days)))
    foot = (T.txt_h + 16) if normal else 0
    rh = (h - foot) // n
    for i, day in enumerate(days[:7]):
        ry = y + i * rh
        rel, md = wx.date_label(day.get("d", ""), today)
        hi, lo = wx.temps(day)
        pop = wx.num(day.get("pop"))
        if T.paper:
            # 日付 16〜140 / アイコン 150〜 / 天気と気温 256〜410 / 降水確率と信頼度 〜524
            _text(rel or md, x + 16, ry + rh // 2 - T.txt_h - 2, scale=1)
            if rel:
                _text(md, x + 16, ry + rh // 2 + 2, color=T.sub)
            s = min(86, rh - 12)
            day_icon(day, x + 150, ry + (rh - s) // 2, s)
            tx = x + 256
            _text(_fit(wx.short(day) or "", 150), tx, ry + 8)
            ny = ry + 8 + T.txt_h + 2
            if hi != "-" or lo != "-":
                nx = _text(hi, tx, ny, T.num) + 2
                nx = _text("/", nx + 4, ny, T.num, T.sub) + 6
                nx = _text(lo, nx, ny, T.num) + 2
                _degc(nx, ny + 40 - T.txt_h)
            hr, lr = day.get("hiR"), day.get("loR")
            if hr or lr:
                # 「〜」は日本語フォントに無いので ASCII の「~」
                rng = "%s/%s" % ("%d~%d" % tuple(hr) if hr else "-", "%d~%d" % tuple(lr) if lr else "-")
                _text(rng, tx, ny + 44, color=T.sub)  # 最高と最低の幅
            if pop is not None:
                _text("%d%%" % pop, x + w - 16, ry + 14, T.num, align="r")
            ry2 = ry + 62
            hum = wx.num(day.get("hum"))
            if hum is not None:
                _text("湿度 %d%%" % hum, x + w - 16, ry2, color=T.sub, align="r")
                ry2 += T.txt_h + 4
            if day.get("rel"):
                _text("信頼度 " + day["rel"], x + w - 16, ry2, color=T.sub, align="r")
            lcd.fillRect(x + 8, ry + rh - 1, w - 16, 1, T.grid)
        else:
            cy = ry + (rh - T.txt_h) // 2
            _text(rel or md.replace("（", "").replace("）", ""), x + 4, cy)
            day_icon(day, x + 60, ry + 1, rh - 2)
            _text(_fit(wx.short(day), 66), x + 60 + rh + 2, cy)
            if hi != "-" or lo != "-":
                _text(hi, x + 196, ry + (rh - 18) // 2, lcd.FONTS.DejaVu18, T.hi, "r")
                _text("/", x + 200, cy, color=T.sub)
                _text(lo, x + 210, ry + (rh - 18) // 2, lcd.FONTS.DejaVu18, T.lo)
            if pop is not None:
                _text("%d%%" % pop, x + w - 6, ry + (rh - 18) // 2, lcd.FONTS.DejaVu18, align="r")
            lcd.fillRect(x + 4, ry + rh - 1, w - 8, 1, T.grid)
    if normal:
        lo, hi = wx.num(normal.get("lo")), wx.num(normal.get("hi"))
        if lo is not None and hi is not None:
            _text("平年 最高 %.1f度 / 最低 %.1f度" % (hi, lo), x + w // 2, y + h - foot + 8, color=T.sub, align="c")
