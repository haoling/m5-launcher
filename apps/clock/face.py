# 時計: 文字盤・針・日付を描く
#
# 分針は「扇形」にしている。中心から 2 本の細い線を伸ばし、その先を灰色の帯でつなぐ。
# 帯の始まりが今回描いた時刻、終わりが次に描き直す時刻で、今はその間のどこか。
# 5 分ごとに描き直すなら 30 度の扇、USB 給電中で 1 分ごとなら 6 度の細い針になる。
# 時針は、その間の真ん中の時刻を指す。
#
# 画面は M5.Lcd に直接描き、startWrite() から endWrite() までを 1 回の書き換えにする。

import math

import M5
from launcher import gfx

import conf as C

BLACK = 0x000000
WHITE = 0xFFFFFF
BAND = 0xAAAAAA  # 分針の帯
SUB = 0x555555

# 配置。dial は (中心 x, 中心 y, 半径)、date は (書き方, x, y, 寄せ)、bat は電池の (x, y, 寄せ)。
# 寄せは "l" 左 / "c" 真ん中 / "r" 右。band は白い帯 (x, y, w, h)（背景画像の上に敷く）。
LAYOUTS = (
    {"id": "center", "name": "標準", "dial": (270, 380, 240), "nums": "all",
     "date": ("big", 270, 650, "c"), "bat": (520, 920, "r")},
    {"id": "date_top", "name": "日付が上", "dial": (270, 595, 245), "nums": "all",
     "date": ("big", 270, 40, "c"), "bat": (520, 920, "r")},
    {"id": "big", "name": "大きく", "dial": (270, 460, 262), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (520, 920, "r")},
    {"id": "band", "name": "下に帯", "dial": (135, 830, 112), "nums": "quarter",
     "band": (0, 700, 540, 260), "date": ("mid", 270, 742, "l"), "bat": (520, 920, "r")},
    {"id": "corner", "name": "右下に小さく", "dial": (425, 835, 105), "nums": None,
     "date": ("small", 520, 676, "r"), "bat": (20, 920, "l")},
    {"id": "landscape", "name": "横向き", "land": True, "dial": (280, 270, 240), "nums": "all",
     "date": ("big", 730, 150, "c"), "bat": (940, 500, "r")},
    {"id": "land_left", "name": "横向き・日付が左", "land": True, "dial": (680, 270, 240), "nums": "all",
     "date": ("big", 230, 150, "c"), "bat": (20, 500, "l")},
    {"id": "land_big", "name": "横向き・大きく", "land": True, "dial": (480, 270, 258), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (940, 500, "r")},
    {"id": "land_band", "name": "横向き・右に帯", "land": True, "dial": (800, 180, 130), "nums": "quarter",
     "band": (640, 0, 320, 540), "date": ("mid", 800, 340, "c"), "bat": (940, 500, "r")},
    {"id": "land_corner", "name": "横向き・右下に小さく", "land": True, "dial": (840, 425, 100), "nums": None,
     "date": ("small", 940, 270, "r"), "bat": (20, 500, "l")},
)


def layout(layout_id):
    for lay in LAYOUTS:
        if lay["id"] == layout_id:
            return lay
    return LAYOUTS[0]


def layout_index(layout_id):
    for i, lay in enumerate(LAYOUTS):
        if lay["id"] == layout_id:
            return i
    return 0


def bar_on_top(lay):
    """設定画面のバーを上に出すか（時計が画面の下の方にある配置）。"""
    return lay["dial"][1] > (270 if lay.get("land") else 480)


# ---------------------------------------------------------------- 画面の向き

_portrait = None


def set_rotation(land):
    """縦向き（ランチャーと同じ）か横向きにする。"""
    global _portrait
    lcd = M5.Lcd
    if _portrait is None:
        if lcd.width() > lcd.height():
            lcd.setRotation((lcd.getRotation() + 1) % 4)
        _portrait = lcd.getRotation()
    lcd.setRotation((_portrait + 1) % 4 if land else _portrait)


# ---------------------------------------------------------------- 図形


def _font(name):
    fonts = M5.Lcd.FONTS
    return getattr(fonts, name, None) or fonts.EFontJA24


def _pt(cx, cy, deg, r):
    """時計の角度（12 時が 0、時計回り）と半径の点。"""
    a = math.radians(deg)
    return cx + r * math.sin(a), cy - r * math.cos(a)


def _tri(p, q, s, color):
    M5.Lcd.fillTriangle(int(p[0]), int(p[1]), int(q[0]), int(q[1]), int(s[0]), int(s[1]), color)


def _quad(p, q, s, t, color):
    _tri(p, q, s, color)
    _tri(p, s, t, color)


def _line(p0, p1, w, color):
    """太さ w の線（端は四角）。"""
    dx = p1[0] - p0[0]
    dy = p1[1] - p0[1]
    n = math.sqrt(dx * dx + dy * dy) or 1
    ox = -dy / n * w / 2
    oy = dx / n * w / 2
    _quad((p0[0] + ox, p0[1] + oy), (p1[0] + ox, p1[1] + oy), (p1[0] - ox, p1[1] - oy), (p0[0] - ox, p0[1] - oy), color)


def _arc(cx, cy, r0, r1, a0, a1, color):
    """時計の角度 a0 から a1（時計回り）までの扇形の帯。"""
    M5.Lcd.fillArc(cx, cy, int(r0), int(r1), int(a0 - 90), int(a1 - 90), color)


# ---------------------------------------------------------------- 文字


def _text(runs, x, y, align, halo):
    """runs（(文字, フォント名, 倍率) の並び）を 1 行に並べる。y は行の上端。

    高さの違う字は、行の真ん中にそろえる。halo なら白い縁取りをつける（背景画像の上用）。
    返り値は (左, 上, 幅, 高さ)。
    """
    lcd = M5.Lcd
    sizes = []
    for text, fname, scale in runs:
        lcd.setFont(_font(fname))
        lcd.setTextSize(scale)
        sizes.append((lcd.textWidth(text), lcd.fontHeight()))
    w = sum(s[0] for s in sizes)
    h = max(s[1] for s in sizes)
    left = x if align == "l" else (x - w if align == "r" else x - w // 2)
    if halo is not None:
        _runs_at(runs, sizes, left, y, h, WHITE, 2)
    _runs_at(runs, sizes, left, y, h, BLACK, 0)
    lcd.setTextSize(1)
    return left, y, w, h


def _runs_at(runs, sizes, left, y, h, color, spread):
    lcd = M5.Lcd
    lcd.setTextColor(color, color)  # 文字色と背景色が同じだと背景を塗らない
    offsets = ((0, 0),) if not spread else (
        (-spread, 0), (spread, 0), (0, -spread), (0, spread),
        (-spread, -spread), (spread, spread), (-spread, spread), (spread, -spread),
    )
    for dx, dy in offsets:
        cx = left
        for (text, fname, scale), (tw, th) in zip(runs, sizes):
            lcd.setFont(_font(fname))
            lcd.setTextSize(scale)
            lcd.drawString(text, cx + dx, y + (h - th) // 2 + dy)
            cx += tw


def _measure(runs):
    lcd = M5.Lcd
    w = h = 0
    for text, fname, scale in runs:
        lcd.setFont(_font(fname))
        lcd.setTextSize(scale)
        w += lcd.textWidth(text)
        h = max(h, lcd.fontHeight())
    lcd.setTextSize(1)
    return w, h


def _plate(x, y, w, h, pad=14):
    M5.Lcd.fillRoundRect(x - pad, y - pad, w + pad * 2, h + pad * 2, 16, WHITE)


# ---------------------------------------------------------------- 文字盤と針


def _dial(cx, cy, r, halo):
    # 外の輪
    if halo is not None:
        _arc(cx, cy, r - max(3, r // 60) - 3, r + 3, 0, 360, WHITE)
    _arc(cx, cy, r - max(3, r // 60), r, 0, 360, BLACK)
    # 目盛り
    for i in range(60):
        deg = i * 6
        if i % 15 == 0:
            r0, w = 0.86, max(4, r // 32)
        elif i % 5 == 0:
            r0, w = 0.88, max(3, r // 48)
        else:
            if r < 140:
                continue  # 小さい時計は 1 分の目盛りを省く
            r0, w = 0.93, 2
        p0 = _pt(cx, cy, deg, r * r0)
        p1 = _pt(cx, cy, deg, r * 0.965)
        if halo is not None:
            _line(_pt(cx, cy, deg, r * r0 - 3), _pt(cx, cy, deg, r * 0.965 + 3), w + 6, WHITE)
        _line(p0, p1, w, BLACK)


def _numerals(cx, cy, r, nums, halo):
    if not nums:
        return
    big = r >= 200
    fname = "DejaVu40" if big else "DejaVu24"
    hours = range(1, 13) if nums == "all" else (12, 3, 6, 9)
    rr = r * (0.73 if big else 0.68)
    for h in hours:
        x, y = _pt(cx, cy, h * 30, rr)
        tw, th = _measure([(str(h), fname, 1)])
        _text([(str(h), fname, 1)], int(x), int(y) - th // 2, "c", halo)


def _minute_fan(cx, cy, r, a0, a1, halo):
    """分針（扇形）。a0 から a1 までが「今はこの間」。"""
    r_in = r * 0.60
    r_out = r * 0.85
    lw = max(3, r // 60)
    corners = (_pt(cx, cy, a0, r_in), _pt(cx, cy, a1, r_in))
    if halo is not None:
        _arc(cx, cy, r_in - lw - 3, r_out + lw + 3, a0 - 2, a1 + 2, WHITE)
        for p in corners:
            _line((cx, cy), p, lw + 6, WHITE)
    # 帯: 黒い縁の内側を灰色で塗る
    _arc(cx, cy, r_in - lw, r_out + lw, a0 - 1, a1 + 1, BLACK)
    if a1 - a0 > 2:
        _arc(cx, cy, r_in, r_out, a0, a1, BAND)
    # 中心から帯の内側の両端へ
    for p in corners:
        _line((cx, cy), p, lw, BLACK)


def _hour_hand(cx, cy, r, deg, halo):
    tip = _pt(cx, cy, deg, r * 0.50)
    tail = _pt(cx, cy, deg + 180, r * 0.12)
    half = r * 0.055
    left = _pt(cx, cy, deg - 90, half)
    right = _pt(cx, cy, deg + 90, half)
    if halo is not None:
        g = 4
        _quad(_pt(cx, cy, deg + 180, r * 0.12 + g), _pt(cx, cy, deg - 90, half + g),
              _pt(cx, cy, deg, r * 0.50 + g), _pt(cx, cy, deg + 90, half + g), WHITE)
    _quad(tail, left, tip, right, BLACK)


def _cap(cx, cy, r):
    M5.Lcd.fillCircle(cx, cy, max(6, r // 18), BLACK)
    M5.Lcd.fillCircle(cx, cy, max(2, r // 60), WHITE)


# ---------------------------------------------------------------- 日付


def _date_runs(style, t):
    month, day, wd = t[1], t[2], C.WEEKDAYS[t[6]]
    if style == "big":
        line1 = [(str(month), "DejaVu72", 1), ("月", "EFontJA24", 2), (str(day), "DejaVu72", 1), ("日", "EFontJA24", 2)]
        return [line1, [(wd + "曜日", "EFontJA24", 2)]]
    if style == "mid":
        line1 = [(str(month), "DejaVu56", 1), ("月", "EFontJA24", 2), (str(day), "DejaVu56", 1), ("日", "EFontJA24", 2)]
        return [line1, [(wd + "曜日", "EFontJA24", 2)]]
    return [[("%d/%d（%s）" % (month, day, wd), "EFontJA24", 1)]]


def _date(style, x, y, align, t, plate, halo):
    lines = _date_runs(style, t)
    gap = 10
    dims = [_measure(runs) for runs in lines]
    bw = max(d[0] for d in dims)
    bh = sum(d[1] for d in dims) + gap * (len(lines) - 1)
    if plate:
        bx = x if align == "l" else (x - bw if align == "r" else x - bw // 2)
        _plate(bx, y, bw, bh)
    for runs, (w, h) in zip(lines, dims):
        _text(runs, x, y, align, halo)
        y += h + gap


def _date_window(cx, cy, r, t, halo):
    """「大きく」の配置: 文字盤の 6 時の側に、日付の小窓を出す。"""
    runs = [("%d/%d（%s）" % (t[1], t[2], C.WEEKDAYS[t[6]]), "EFontJA24", 1)]
    w, h = _measure(runs)
    y = int(cy + r * 0.40)
    M5.Lcd.fillRoundRect(cx - w // 2 - 12, y - 8, w + 24, h + 16, 8, WHITE)
    M5.Lcd.drawRoundRect(cx - w // 2 - 12, y - 8, w + 24, h + 16, 8, BLACK)
    _text(runs, cx, y, "c", None)


# ---------------------------------------------------------------- 全体


def battery_text(usb):
    if usb:
        return "USB 給電中（1 分ごと）"
    bat = gfx.battery()
    if bat is None:
        return None
    if bat <= 15:
        return "電池 %d%%（充電してください）" % bat
    return "電池 %d%%" % bat


class Frame:
    """1 枚の時計の絵の中身（start〜end は UTC の秒）。部分だけ描き直すときの比較にも使う。"""

    def __init__(self, cfg, start, end, usb, notes=None):
        self.lay = layout(cfg.get("layout"))
        self.start = start
        self.end = end
        self.usb = usb
        offset = C.utc_offset()
        t0 = C.local(start, offset)
        self.tm = C.local(start + (end - start) // 2, offset)
        self.a0 = (t0[4] + t0[5] / 60) * 6
        self.a1 = self.a0 + (end - start) / 10  # 1 分で 6 度
        tm = self.tm
        self.hour_deg = ((tm[3] % 12) + tm[4] / 60 + tm[5] / 3600) * 30
        self.day = (tm[0], tm[1], tm[2])
        if notes is None:
            notes = []
            if not C.clock_ok():
                notes.append("時刻が未設定（メニューで合わせる）")
            if cfg.get("battery", True) or usb:
                b = battery_text(usb)
                if b:
                    notes.append(b)
        self.notes = notes


class _Look:
    """背景と、白い板・縁取りの有無。"""

    def __init__(self, cfg, image):
        self.image = image or None
        self.plate = bool(self.image) and cfg.get("plate", True)
        self.halo = True if (self.image and not self.plate) else None


def _background(lay, look, x, y, w, h):
    """(x, y, w, h) の中だけ背景を描く（白・背景画像・帯）。外にははみ出さない。"""
    lcd = M5.Lcd
    lcd.fillRect(x, y, w, h, WHITE)
    if look.image:
        try:
            # 画像の (x, y) から w x h だけを、画面の (x, y) に描く
            lcd.drawImage(look.image, x, y, w, h, x, y)
        except Exception as e:  # noqa: BLE001  壊れた画像なら白いまま
            print("clock: image:", e)
            look.image = None
            look.plate = False
            look.halo = None
    if look.plate and "band" in lay:
        bx, by, bw, bh = lay["band"]
        _fill_clipped(bx, by, bw, bh, WHITE, x, y, w, h)
        if by > 0:
            _fill_clipped(bx, by, bw, 3, BLACK, x, y, w, h)  # 下の帯なら上の縁に線
        if bx > 0:
            _fill_clipped(bx, by, 3, bh, BLACK, x, y, w, h)  # 右の帯なら左の縁に線


def _fill_clipped(rx, ry, rw, rh, color, x, y, w, h):
    l = max(rx, x)
    t = max(ry, y)
    r = min(rx + rw, x + w)
    b = min(ry + rh, y + h)
    if l < r and t < b:
        M5.Lcd.fillRect(l, t, r - l, b - t, color)


def dial_box(lay):
    """文字盤のまわりの四角（針が動いて変わるのはこの中だけ）。"""
    cx, cy, r = lay["dial"]
    m = r + 14
    return cx - m, cy - m, m * 2, m * 2


def _draw_dial(f, look):
    lay = f.lay
    cx, cy, r = lay["dial"]
    if look.plate or not look.image:
        M5.Lcd.fillCircle(cx, cy, r + 10, WHITE)
    _dial(cx, cy, r, look.halo)
    _minute_fan(cx, cy, r, f.a0, f.a1, look.halo)
    _numerals(cx, cy, r, lay["nums"], look.halo)
    _hour_hand(cx, cy, r, f.hour_deg, look.halo)
    _cap(cx, cy, r)
    if lay["date"][0] == "window":
        _date_window(cx, cy, r, f.tm, look.halo)


def _draw_date(f, look):
    style, dx, dy, align = f.lay["date"]
    if style != "window":
        _date(style, dx, dy, align, f.tm, look.plate and "band" not in f.lay, look.halo)


def _notes_layout(f):
    """電池などの行の [(runs, 左, 上, 幅, 高さ)]。"""
    bx, by, balign = f.lay["bat"]
    rows = []
    y = by - (len(f.notes) - 1) * 32
    for n in f.notes:
        runs = [(n, "EFontJA24", 1)]
        w, h = _measure(runs)
        left = bx if balign == "l" else (bx - w if balign == "r" else bx - w // 2)
        rows.append((runs, left, y, w, h))
        y += 32
    return rows


def _draw_notes(f, look):
    bx, by, balign = f.lay["bat"]
    for runs, left, y, w, h in _notes_layout(f):
        if look.plate:
            _plate(left, y, w, h, 6)
        _text(runs, bx, y, balign, look.halo)


def notes_box(frames):
    """frames の電池などの行がすべて入る四角。行が無ければ None。"""
    l = t = 10000
    r = b = -1
    for f in frames:
        for runs, left, y, w, h in _notes_layout(f):
            l = min(l, left)
            t = min(t, y)
            r = max(r, left + w)
            b = max(b, y + h)
    if r < 0:
        return None
    pad = 10  # 白い板（6）と縁取り（2）の分
    return l - pad, t - pad, r - l + pad * 2, b - t + pad * 2


def _begin(f, mode):
    set_rotation(f.lay.get("land", False))
    gfx.epd_mode(mode)
    M5.Lcd.startWrite()


def render(cfg, start, end, image=None, usb=False, mode="quality", overlay=None):
    """start〜end（UTC の秒）の時計を、画面全体に描く。

    image は背景画像の中身（bytes）。microSD は画面と同じ SPI バスにあり、startWrite() 中に
    読むと止まるので、呼ぶ前に読んでおくこと。overlay は描き終わる前に呼ぶ関数（設定画面の
    ボタンなど）。描いた Frame を返す。
    """
    f = Frame(cfg, start, end, usb)
    look = _Look(cfg, image)
    _begin(f, mode)
    lcd = M5.Lcd
    W = lcd.width()
    H = lcd.height()
    _background(f.lay, look, 0, 0, W, H)
    _draw_dial(f, look)
    _draw_date(f, look)
    _draw_notes(f, look)
    if overlay is not None:
        overlay(W, H)
    lcd.endWrite()
    return f


def render_part(cfg, f, image, box, mode):
    """f の絵のうち、box の中だけを描き直す（電子ペーパーもその範囲だけ書き換わる）。

    box に入る部品（文字盤・電池などの行）だけを描く。日付は日付が変わったときに
    画面全体を描き直すので、ここでは描かない。
    """
    look = _Look(cfg, image)
    _begin(f, mode)
    x, y, w, h = box
    _background(f.lay, look, x, y, w, h)
    if box == dial_box(f.lay):
        _draw_dial(f, look)
    else:
        _draw_notes(f, look)
    M5.Lcd.endWrite()


def update(cfg, prev, f, image, prime, mode):
    """前の絵 prev から f へ、変わったところだけ書き換える。

    prime なら、書き換える前にその範囲へ前の絵を描き直す。電子ペーパーの制御チップは
    電源を切ると今の画面を忘れるので、前の絵を覚えさせてから描かないと、古い針が残る。
    前の絵は画面と同じなので、描き直しても見た目は（ほぼ）変わらない。
    """
    boxes = [dial_box(f.lay)]
    if prev.notes != f.notes:
        nb = notes_box([prev, f])
        if nb is not None:
            boxes.append(nb)
    for box in boxes:
        if prime:
            # fast / fastest で描くと、M5GFX は灰色を白黒の網点にして送るので、チップが覚える絵が
            # 画面と食い違い、古い分針の灰色の帯が薄く残る。灰色をそのまま送る text で描く
            render_part(cfg, prev, image, box, "text")
        render_part(cfg, f, image, box, mode)
