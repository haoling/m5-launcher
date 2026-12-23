# 時計: 文字盤・針・日付を描く（アナログ・デジタル・言葉）
#
# どの表示でも「今回描いた時刻から、次に描き直す時刻までの間のどこか」が今だと分かるようにする。
# - アナログ: 分針を扇形にする（下）
# - デジタル: 時は数字、分は 0〜60 の目盛りの上の灰色の帯
# - 言葉: 「午後3時 5分すぎ」「午後3時 半すぎ」のように今の時で言い、50 分からは「午後4時まで あと10分」「もうすぐ 午後4時」
#
# 分針は「扇形」にしている。中心から 2 本の細い線を伸ばし、その先を灰色の帯でつなぐ。
# 帯の始まりが今回描いた時刻、終わりが次に描き直す時刻で、今はその間のどこか。
# 5 分ごとに描き直すなら 30 度の扇、USB 給電中で 1 分ごとなら 6 度の細い針になる。
# 時針は、その間の真ん中の時刻を指す。
#
# 画面は M5.Lcd に直接描き、startWrite() から endWrite() までを 1 回の書き換えにする。

import math
import time

import M5
from launcher import gfx

import clock_bgcache as bgcache
import clock_conf as C
import clock_layouts as L
import clock_weather as W

BLACK = 0x000000
WHITE = 0xFFFFFF
BAND = 0xAAAAAA  # 分針の帯
SUB = 0x555555

# 配置は microSD の /config/clock_layouts.json から読む（clock_layouts.py）。中身の形は layouts.normalize を参照。
# 天気の行のまわりの四角（WEATHER_PAD）は、部分だけ書き換えるときに背景で塗り直すので、
# 日付やほかの部品に重ならない場所に置くこと。
WEATHER_GAP = 20  # 日付との間（WEATHER_PAD より広くして、塗り直す四角が日付にかからないように）
WEATHER_PAD = 16  # 白い板（14）と縁取り（2）の分

# 急いで描くとき（render の quick）は、背景の JPEG を縦横 1/QUICK_BG_DIV でキャンバスに読み
# （M5GFX の JPEG のデコーダが間引いて展開する。2・4・8 のどれか）、QUICK_BG_DIV 倍に拡大して画面に送る。
# 拡大して送る canvas.pushRotateZoom は、このリポジトリでビルドしたファーム（firmware/canvas-zoom.sh）
# にしか無い。無いファームや JPEG でない背景では、今までどおり元の大きさで描く
# 1/4 だとキャッシュを読むのは 0.15 秒（1/2 は 0.32 秒）だが、かなり粗く見えるので 1/2 にする
QUICK_BG_DIV = 2

# 今の天気（weather.load() の結果）。main.py が描く前に入れる。None なら天気は出さない
weather_cache = None

STYLES = L.STYLES
LayoutError = L.LayoutError
style_name = L.style_name

_layouts = {}  # 読んだ配置（id -> dict）


def kind(lay):
    return lay["kind"]


def layout(layout_id):
    """配置を読む（一度読んだものは覚えておく）。壊れていたら LayoutError。

    microSD を読むので、画面の書き込み中に初めて呼ばないこと（描く前に main.py が読んでおく）。
    """
    lay = _layouts.get(layout_id)
    if lay is None:
        lay = L.load(layout_id)
        _layouts[layout_id] = lay
    return lay


def forget_layouts(check=False):
    """覚えている配置を捨てる（ファイルを書き直したかもしれないとき）。

    check なら、ファイルが変わっていない（大きさと更新時刻が同じ）ときは覚えたままにする。
    """
    if L.forget(check):
        _layouts.clear()


def bar_on_top(lay):
    """設定画面のバーを上に出すか（時計が画面の下の方にある配置）。"""
    x, y, w, h = parts(lay)[0][1]
    return y + h // 2 > (270 if lay["land"] else 480)


# ---------------------------------------------------------------- 足あと
#
# 画面に書き込んでいる間（startWrite〜endWrite）は microSD にログを書けない（同じ SPI バス）。
# そこで、今どの手順かを ESP32 の RTC メモリに書いておく。ウォッチドッグでリセットされても
# 消えないので、次の起動で読めば固まった場所が分かる（main.py）。print もする（UART なので、
# microSD と違って画面の書き込み中でも構わない）。


def note(msg):
    """描画中に起きたこと（キャンバスを作れないなど）を print する。"""
    print("clock:", msg)


# RTC メモリは、描き始める前（このモジュールを読み込んだとき）に用意しておく。画面の書き込み中に
# import などをしない（import はファイルを探しに行くことがあり、microSD は画面と同じ SPI バス）
try:
    import machine

    _rtc = machine.RTC()
except Exception:  # noqa: BLE001
    _rtc = None


def crumb(step):
    """今の手順を print し、RTC メモリにも書く（ウォッチドッグでリセットされた後に出すため）。

    画面の書き込み中に呼ぶので、import と microSD はしない。print は UART なので構わない。
    """
    print("clock: @ [%d] %s" % (time.ticks_ms(), step))
    if _rtc is not None:
        try:
            _rtc.memory(step.encode())
        except Exception:  # noqa: BLE001
            pass


def last_crumb():
    if _rtc is None:
        return ""
    try:
        return bytes(_rtc.memory()).decode()
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 画面の向き

_portrait = None


def set_rotation(land, flip=False):
    """縦向き（ランチャーと同じ）か横向きにする。flip なら横向きの上下を逆にする（設定の land_flip）。"""
    global _portrait
    lcd = M5.Lcd
    if _portrait is None:
        if lcd.width() > lcd.height():
            lcd.setRotation((lcd.getRotation() + 1) % 4)
        _portrait = lcd.getRotation()
    lcd.setRotation((_portrait + (3 if flip else 1)) % 4 if land else _portrait)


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


# ---------------------------------------------------------------- 天気の記号
#
# 天気の行の頭の "{晴>曇}" のような印（weather.icon_token）を、図形で描く（日本語フォントに
# 天気の記号は無い）。">" は「のち」で矢印、"/" は「時々」で斜線をはさんで 2 つ並べる。
# 文字の並び（runs）の中では (印, "ICON", 倍率) として、字と同じように幅と高さを持つ。

ICON_S = 32  # 記号 1 つの大きさ（倍率 1 のとき）
ICON_GAP = 12  # 2 つの記号の間（矢印・斜線を描く）
SUN_FILL = 0xAAAAAA
CLOUD_FILL = 0xDDDDDD


def _icon_parts(tok):
    inner = tok[1:-1]
    for sep in (">", "/"):
        if sep in inner:
            a, b = inner.split(sep, 1)
            return a, sep, b
    return inner, "", ""


def _icon_size(tok, scale):
    s = ICON_S * scale
    a, sep, b = _icon_parts(tok)
    return (s * 2 + ICON_GAP * scale if b else s), s


# 文字の中の印。日本語フォントに無いので図形で描く
_MARKS = {"°": "DEG", "☂": "UMB", "💧": "DROP"}  # 「°C」（小さな丸と C）・傘（降水確率）・しずく（湿度）


def _line_runs(text, scale=1):
    """行の文字を runs にする。頭の天気の印（"{晴>曇}"）は記号の run に、文字の中の
    「°」「☂」「💧」はそれぞれ「°C」と傘としずくの run にする。"""
    runs = []
    if text.startswith("{") and "}" in text:
        k = text.index("}") + 1
        runs.append((text[:k], "ICON", scale))
        text = text[k:]
    cur = ""
    for ch in text:
        if ch in _MARKS:
            if cur:
                runs.append((cur, "EFontJA24", scale))
                cur = ""
            runs.append((ch, _MARKS[ch], scale))
        else:
            cur += ch
    if cur:
        runs.append((cur, "EFontJA24", scale))
    return runs or [("", "EFontJA24", scale)]


def _deg_r(scale):
    return max(3, 4 * scale)


def _deg_at(x, y, h, scale, color):
    """「°C」: 字の高さ h の行の (x, y) に、小さな丸と C を描く。"""
    lcd = M5.Lcd
    r = _deg_r(scale)
    for k in range(max(1, scale)):  # 線を太めに
        lcd.drawCircle(x + r + 1, y + r + 3, r - k, color)
    lcd.setFont(_font("EFontJA24"))
    lcd.setTextSize(scale)
    lcd.setTextColor(color, color)
    lcd.drawString("C", x + r * 2 + 3, y)


def _umbrella_at(x, y, s, color):
    """傘（降水確率）。(x, y) を左上とする一辺 s の四角に描く。"""
    cx = x + s // 2
    top = y + s // 8
    r = s * 3 // 8
    cy = top + r
    _arc(cx, cy, 0, r, -90, 90, color)  # 上半分の円
    lw = max(2, s // 12)
    _line((cx, cy), (cx, y + s - s // 6), lw, color)
    _line((cx, y + s - s // 6), (cx - s // 6, y + s - s // 6), lw, color)


def _drop_at(x, y, s, color):
    """しずく（湿度）。(x, y) を左上とする一辺 s の四角に、下が丸く上がとがった形を描く。"""
    lcd = M5.Lcd
    cx = x + s // 2
    r = s * 5 // 16
    cy = y + s - s // 8 - r  # 丸の中心
    top = y + s // 8
    lcd.fillCircle(cx, cy, r, color)
    # てっぺんから丸に引いた 2 本の接線までを三角形で埋めて、とがらせる
    d = cy - top
    ty = cy - r * r // d
    tx = int(r * math.sqrt(1 - (r / d) ** 2))
    lcd.fillTriangle(cx - tx, ty, cx + tx, ty, cx, top, color)
    lcd.fillRect(cx - tx, ty, tx * 2 + 1, cy - ty + 1, color)


def _wx_cloud(cx, cy, s, ink=BLACK):
    lcd = M5.Lcd
    parts = ((-0.20, 0.06, 0.19), (0.02, -0.08, 0.26), (0.24, 0.08, 0.17))
    for grow, color in ((2, ink), (0, CLOUD_FILL)):
        for px, py, pr in parts:
            lcd.fillCircle(int(cx + px * s), int(cy + py * s), int(pr * s) + grow, color)
        lcd.fillRect(int(cx - s * 0.20) - grow, int(cy + s * 0.06) - grow, int(s * 0.44) + grow * 2, int(s * 0.19) + grow * 2, color)


def _wx(kind, cx, cy, s, ink=BLACK):
    """天気 1 つの記号を、(cx, cy) を中心に大きさ s で、線の色 ink で描く。"""
    lcd = M5.Lcd
    lw = max(2, s // 14)
    if kind == "晴":
        r = s * 0.22
        for i in range(8):
            _line(_pt(cx, cy, i * 45, r * 1.45), _pt(cx, cy, i * 45, r * 2.05), lw, ink)
        lcd.fillCircle(cx, cy, int(r) + 2, ink)
        lcd.fillCircle(cx, cy, int(r), SUN_FILL)
    elif kind == "曇":
        _wx_cloud(cx, cy, s, ink)
    elif kind in ("雨", "雪"):
        _wx_cloud(cx, int(cy - s * 0.14), s, ink)
        for i in (-1, 0, 1):
            x = cx + i * s * 0.22
            if kind == "雨":
                _line((int(x + s * 0.05), int(cy + s * 0.22)), (int(x - s * 0.05), int(cy + s * 0.42)), lw, ink)
            else:
                lcd.fillCircle(int(x), int(cy + (0.30 if i else 0.40) * s), max(2, s // 12), ink)


def _icon_at(tok, x, y, scale, ink=BLACK):
    s = ICON_S * scale
    a, sep, b = _icon_parts(tok)
    _wx(a, x + s // 2, y + s // 2, s, ink)
    if not b:
        return
    g = ICON_GAP * scale
    mx, my = x + s + g // 2, y + s // 2
    if sep == ">":
        M5.Lcd.fillTriangle(mx - g // 3, my - g // 2, mx - g // 3, my + g // 2, mx + g // 2, my, ink)
    else:
        _line((mx + g // 3, my - g // 2), (mx - g // 3, my + g // 2), max(2, scale * 2), ink)
    _wx(b, x + s + g + s // 2, y + s // 2, s, ink)


# ---------------------------------------------------------------- 文字


def _run_size(text, fname, scale):
    if fname == "ICON":
        return _icon_size(text, scale)
    if fname == "DEG":
        return _deg_r(scale) * 2 + 3 + 12 * scale, 24 * scale
    if fname in ("UMB", "DROP"):
        return 24 * scale, 24 * scale
    lcd = M5.Lcd
    lcd.setFont(_font(fname))
    lcd.setTextSize(scale)
    return lcd.textWidth(text), lcd.fontHeight()


def _halo_color(color):
    """縁取りの色。字が明るければ黒、暗ければ白。"""
    lum = ((color >> 16) & 0xFF) * 3 + ((color >> 8) & 0xFF) * 6 + (color & 0xFF)
    return BLACK if lum > 1280 else WHITE


def _text(runs, x, y, align, halo, color=BLACK):
    """runs（(文字, フォント名, 倍率) の並び）を 1 行に、色 color で並べる。y は行の上端。

    高さの違う字は、行の真ん中にそろえる。halo なら縁取りをつける（背景画像の上用）。
    返り値は (左, 上, 幅, 高さ)。
    """
    lcd = M5.Lcd
    sizes = [_run_size(text, fname, scale) for text, fname, scale in runs]
    w = sum(s[0] for s in sizes)
    h = max(s[1] for s in sizes)
    left = x if align == "l" else (x - w if align == "r" else x - w // 2)
    if halo is not None:
        _runs_at(runs, sizes, left, y, h, _halo_color(color), 2)
    _runs_at(runs, sizes, left, y, h, color, 0)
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
            if fname in ("ICON", "UMB", "DROP"):
                ty = y + (h - th) // 2
                if spread:
                    if (dx, dy) == offsets[0]:  # 縁取り: 記号の下に板を 1 回だけ
                        lcd.fillRoundRect(cx - 3, ty - 3, tw + 6, th + 6, 6, color)
                elif fname == "ICON":
                    _icon_at(text, cx, ty, scale, color)
                elif fname == "UMB":
                    _umbrella_at(cx, ty, th, color)
                else:
                    _drop_at(cx, ty, th, color)
                cx += tw
                continue
            if fname == "DEG":
                _deg_at(cx + dx, y + (h - th) // 2 + dy, th, scale, color)
                cx += tw
                continue
            lcd.setFont(_font(fname))
            lcd.setTextSize(scale)
            lcd.drawString(text, cx + dx, y + (h - th) // 2 + dy)
            cx += tw


def _measure(runs):
    w = h = 0
    for text, fname, scale in runs:
        tw, th = _run_size(text, fname, scale)
        w += tw
        h = max(h, th)
    M5.Lcd.setTextSize(1)
    return w, h


def _plate(x, y, w, h, pad=14):
    M5.Lcd.fillRoundRect(x - pad, y - pad, w + pad * 2, h + pad * 2, 16, WHITE)


# ---------------------------------------------------------------- 文字盤と針


def _dial(cx, cy, r, halo, ink=BLACK):
    # 外の輪
    if halo is not None:
        _arc(cx, cy, r - max(3, r // 60) - 3, r + 3, 0, 360, WHITE)
    _arc(cx, cy, r - max(3, r // 60), r, 0, 360, ink)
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
        _line(p0, p1, w, ink)


def _numerals(cx, cy, r, nums, halo, ink=BLACK):
    if not nums:
        return
    big = r >= 200
    fname = "DejaVu40" if big else "DejaVu24"
    hours = range(1, 13) if nums == "all" else (12, 3, 6, 9)
    rr = r * (0.73 if big else 0.68)
    for h in hours:
        x, y = _pt(cx, cy, h * 30, rr)
        tw, th = _measure([(str(h), fname, 1)])
        _text([(str(h), fname, 1)], int(x), int(y) - th // 2, "c", halo, ink)


def _minute_fan(cx, cy, r, a0, a1, halo, ink=BLACK, fill=BAND):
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
    _arc(cx, cy, r_in - lw, r_out + lw, a0 - 1, a1 + 1, ink)
    if a1 - a0 > 2:
        _arc(cx, cy, r_in, r_out, a0, a1, fill)
    # 中心から帯の内側の両端へ
    for p in corners:
        _line((cx, cy), p, lw, ink)


def _hour_hand(cx, cy, r, deg, halo, ink=BLACK):
    tip = _pt(cx, cy, deg, r * 0.50)
    tail = _pt(cx, cy, deg + 180, r * 0.12)
    half = r * 0.055
    left = _pt(cx, cy, deg - 90, half)
    right = _pt(cx, cy, deg + 90, half)
    if halo is not None:
        g = 4
        _quad(_pt(cx, cy, deg + 180, r * 0.12 + g), _pt(cx, cy, deg - 90, half + g),
              _pt(cx, cy, deg, r * 0.50 + g), _pt(cx, cy, deg + 90, half + g), WHITE)
    _quad(tail, left, tip, right, ink)


def _cap(cx, cy, r, ink=BLACK):
    M5.Lcd.fillCircle(cx, cy, max(6, r // 18), ink)
    M5.Lcd.fillCircle(cx, cy, max(2, r // 60), WHITE)


# ---------------------------------------------------------------- 日付


_DEJAVU = (9, 12, 18, 24, 40, 56, 72)  # 数字の字（M5.Lcd.FONTS.DejaVuNN）の大きさ


def _scale(size):
    """字の高さ size（24 の倍数）を、24 ドットの字の倍率にする。"""
    return max(1, (size + 12) // 24)


def _date_runs(d, t):
    """日付の行（runs の並び）。d は配置の "date"。"""
    month, day, wd = t[1], t[2], C.WEEKDAYS[t[6]]
    size = d.get("size", 24)
    if d["style"] == "2lines":
        num = "DejaVu%d" % max([s for s in _DEJAVU if s <= size] or [_DEJAVU[0]])
        ks = 2 if size >= 48 else 1  # 「月」「日」「曜日」の倍率
        line1 = [(str(month), num, 1), ("月", "EFontJA24", ks), (str(day), num, 1), ("日", "EFontJA24", ks)]
        return [line1, [(wd + "曜日", "EFontJA24", ks)]]
    return [[("%d/%d（%s）" % (month, day, wd), "EFontJA24", _scale(size))]]


def _date(d, t, plate, halo):
    x, y, align = d["x"], d["y"], d["align"]
    lines = _date_runs(d, t)
    gap = 10
    dims = [_measure(runs) for runs in lines]
    bw = max(d[0] for d in dims)
    bh = sum(d[1] for d in dims) + gap * (len(lines) - 1)
    if plate:
        bx = x if align == "l" else (x - bw if align == "r" else x - bw // 2)
        _plate(bx, y, bw, bh)
    for runs, (w, h) in zip(lines, dims):
        _text(runs, x, y, align, halo, d["color"])
        y += h + gap


def _date_window(cx, cy, r, t, halo, ink=BLACK):
    """「大きく」の配置: 文字盤の 6 時の側に、日付の小窓を出す。"""
    runs = [("%d/%d（%s）" % (t[1], t[2], C.WEEKDAYS[t[6]]), "EFontJA24", 1)]
    w, h = _measure(runs)
    y = int(cy + r * 0.40)
    M5.Lcd.fillRoundRect(cx - w // 2 - 12, y - 8, w + 24, h + 16, 8, WHITE)
    M5.Lcd.drawRoundRect(cx - w // 2 - 12, y - 8, w + 24, h + 16, 8, ink)
    _text(runs, cx, y, "c", None, ink)


# ---------------------------------------------------------------- 全体


def battery_note(cfg, usb, lay):
    """電池の行 [文字, 字の倍率]。出さないなら None。

    字の倍率は配置の battery の size。設定の "battery" が "grow" なら、残量が減るほど字を
    大きくする（50% 以上はそのまま、20% 以上は 2 倍、それより下は 3 倍。配置の max_size まで）。
    """
    b = lay["battery"]
    base = _scale(b["size"])
    mode = cfg.get("battery", True)
    if usb:
        return ["USB 給電中（1 分ごと）", base]
    if not mode:
        return None
    bat = gfx.battery()
    if bat is None:
        return None
    if mode == "grow":
        scale = 1 if bat >= 50 else (2 if bat >= 20 else 3)
        scale = max(base, min(scale, _scale(b["max_size"])))
        if scale > base:
            return ["電池 %d%%" % bat, scale]
    if bat <= 15 and not b["short"]:
        return ["電池 %d%%（充電してください）" % bat, base]
    return ["電池 %d%%" % bat, base]


class Frame:
    """1 枚の時計の絵の中身（start〜end は UTC の秒）。部分だけ描き直すときの比較にも使う。"""

    def __init__(self, cfg, start, end, usb, notes=None, weather=None):
        self.lay = layout(cfg.get("layout"))
        self.sig = self.lay["sig"]
        self.flip = bool(self.lay["land"] and cfg.get("land_flip"))  # 横向きの上下を逆に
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
        self.hour = t0[3]  # デジタル・言葉: 範囲の始まりの時（範囲は 1 時間の中に収まる）
        self.minute = t0[4]
        self.width = max(1, (end - start) // 60)  # 範囲の長さ（分）
        if notes is None:
            # 新しく描く絵。天気の行も、今の天気から作る
            notes = []
            if not C.clock_ok():
                notes.append(["時刻が未設定（メニューで合わせる）", _scale(self.lay["battery"]["size"])])
            wx = self.lay["weather"]
            two = wx["at"] == "xy" and wx["lines"] == 2
            lines = None
            if weather_cache and wx["at"] != "none":
                lines = W.lines(weather_cache, "%04d-%02d-%02d" % self.day, two)
            if lines and wx["at"] == "notes":
                notes += [[line, _scale(wx["size"])] for line in lines]
                lines = None
            weather = lines
            b = battery_note(cfg, usb, self.lay)
            if b:
                notes.append(b)
        # 前の版は文字だけを残していた
        self.notes = [[n, 1] if isinstance(n, str) else list(n) for n in notes]
        self.weather = list(weather) if weather else None  # 日付のそばに出す天気の行


class _Look:
    """背景と、白い板・縁取りの有無。"""

    def __init__(self, cfg, image, quick=False):
        self.lay = layout(cfg.get("layout"))
        self.quick = quick  # 時計の部品だけを急いで描く（render の quick）
        self.image = image or None
        self.plate = bool(self.image) and cfg.get("plate", True)
        self.halo = True if (self.image and not self.plate) else None
        self.words_font = cfg.get("words_font") or "builtin"
        self.words_white = cfg.get("words_color") == "white"  # 言葉を白抜きにする
        self.bg_canvas = None  # 間引いて読んだ背景（prepare_quick_bg）
        self.screen = None  # 背景と言葉の欄を描き上げた画面全体のキャンバス（prepare_quick_screen）


def _background(lay, look, x, y, w, h, g=None):
    """(x, y, w, h) の中だけ背景を描く（白・背景画像・帯）。外にははみ出さない。

    g にキャンバスを渡すと、その (0, 0) を画面の (x, y) として描く。
    """
    canvas = g is not None
    ox, oy = (x, y) if canvas else (0, 0)
    g = g or M5.Lcd
    crumb("bg: fill %s" % ("canvas" if canvas else "lcd"))
    g.fillRect(x - ox, y - oy, w, h, WHITE)
    if look.bg_canvas is not None and not canvas and (x, y, w, h) == (0, 0, M5.Lcd.width(), M5.Lcd.height()):
        # 間引いて読んだ背景を、画面いっぱいに拡大して送る（キャンバスの真ん中を画面の真ん中に）
        t = time.ticks_ms()
        look.bg_canvas.pushRotateZoom(w // 2, h // 2, 0, QUICK_BG_DIV, QUICK_BG_DIV)
        crumb("bg: zoom push %d ms" % time.ticks_diff(time.ticks_ms(), t))
    elif look.image:
        crumb("bg: image %s" % ("canvas" if canvas else "lcd"))
        try:
            # 画像の (x, y) から w x h だけを、(x, y) に描く
            t = time.ticks_ms()
            g.drawImage(look.image, x - ox, y - oy, w, h, x, y)
            crumb("bg: image done %d ms" % time.ticks_diff(time.ticks_ms(), t))
        except Exception as e:  # noqa: BLE001  壊れた画像なら白いまま
            note("image: %r" % e)
            look.image = None
            look.plate = False
            look.halo = None
    _band(lay, look, x, y, w, h, ox, oy, g)


def _band(lay, look, x, y, w, h, ox=0, oy=0, g=None):
    """配置の帯（band）を、(x, y, w, h) の中だけ描く。g にキャンバスを渡すと、その (0, 0) を画面の (ox, oy) として描く。"""
    band = lay["band"]
    if look.plate and band:
        bx, by, bw, bh = band["x"], band["y"], band["w"], band["h"]
        line = band["line"]
        clip = (x, y, w, h, ox, oy, g)
        _fill_clipped(bx, by, bw, bh, band["color"], *clip)
        if by > 0:
            _fill_clipped(bx, by, bw, 3, line, *clip)  # 下の帯なら上の縁に線
        elif by + bh < L.screen(lay["land"])[1]:
            _fill_clipped(bx, by + bh - 3, bw, 3, line, *clip)  # 上の帯なら下の縁に線
        if bx > 0:
            _fill_clipped(bx, by, 3, bh, line, *clip)  # 右の帯なら左の縁に線


def _fill_clipped(rx, ry, rw, rh, color, x, y, w, h, ox=0, oy=0, g=None):
    l = max(rx, x)
    t = max(ry, y)
    r = min(rx + rw, x + w)
    b = min(ry + rh, y + h)
    if l < r and t < b:
        (g or M5.Lcd).fillRect(l - ox, t - oy, r - l, b - t, color)


def dial_box(lay):
    """文字盤のまわりの四角（針が動いて変わるのはこの中だけ）。"""
    d = lay["dial"]
    cx, cy, r = d["x"], d["y"], d["r"]
    m = r + 14
    return cx - m, cy - m, m * 2, m * 2


def parts(lay):
    """描き直すたびに変わる部品の [(名前, 四角)]。部分だけ書き換えるときは、この四角の中だけ描く。"""
    k = kind(lay)
    if k == "digital":
        return [("hour", _hour_geom(lay)[0]), ("ruler", _ruler_box(lay))]
    if k == "words":
        d = lay["words"]
        return [("words", (d["x"], d["y"], d["w"], d["h"]))]
    return [("dial", dial_box(lay))]


def _draw_part(name, f, look):
    if name == "dial":
        _draw_dial(f, look)
    elif name == "hour":
        _draw_hour(f, look)
    elif name == "ruler":
        _draw_ruler(f, look)
    elif name == "words":
        _draw_words(f, look)
    elif name == "weather":
        _draw_weather(f, look)
    else:
        _draw_notes(f, look)


def _draw_dial(f, look):
    lay = f.lay
    d = lay["dial"]
    cx, cy, r, ink = d["x"], d["y"], d["r"], d["color"]
    if look.plate or not look.image:
        M5.Lcd.fillCircle(cx, cy, r + 10, WHITE)
    _dial(cx, cy, r, look.halo, ink)
    _minute_fan(cx, cy, r, f.a0, f.a1, look.halo, ink, d["fan"])
    _numerals(cx, cy, r, d["numerals"], look.halo, ink)
    _hour_hand(cx, cy, r, f.hour_deg, look.halo, ink)
    _cap(cx, cy, r, ink)
    if lay["date"]["style"] == "window" and not look.quick:
        _date_window(cx, cy, r, f.tm, look.halo, lay["date"]["color"])


def _part_plate(box, look):
    """白い板（背景画像の上で、帯の外にある部品の下に敷く）。"""
    if look.plate and not look.lay["band"]:
        x, y, w, h = box
        M5.Lcd.fillRoundRect(x + 2, y + 2, w - 4, h - 4, 16, WHITE)


# ---------------------------------------------------------------- デジタル（時の数字と分の目盛り）
#
# 時は 7 セグメント風の数字で描く（フォントを大きくするとギザギザになるので図形で描く）。
# 分は 0〜60 の目盛りで、今回描いた時刻から次に描き直す時刻までを灰色の帯で塗る。

_SEGMENTS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg")


def _seg_h(x0, x1, y, t, color):
    """横向きの節（両端をとがらせた帯）。"""
    lcd = M5.Lcd
    ht = t // 2
    lcd.fillRect(int(x0 + ht), int(y - ht), int(x1 - x0 - 2 * ht), int(t), color)
    _tri((x0, y), (x0 + ht, y - ht), (x0 + ht, y + ht), color)
    _tri((x1, y), (x1 - ht, y - ht), (x1 - ht, y + ht), color)


def _seg_v(x, y0, y1, t, color):
    lcd = M5.Lcd
    ht = t // 2
    lcd.fillRect(int(x - ht), int(y0 + ht), int(t), int(y1 - y0 - 2 * ht), color)
    _tri((x, y0), (x - ht, y0 + ht), (x + ht, y0 + ht), color)
    _tri((x, y1), (x - ht, y1 - ht), (x + ht, y1 - ht), color)


def _digit(x, y, w, h, t, d, color, grow=0):
    """(x, y) から幅 w・高さ h の 7 セグメントの数字 d。grow だけ太らせる（縁取り用）。"""
    g = max(2, t // 5)  # 節どうしのすき間
    tt = t + grow * 2
    xl = x + t // 2
    xr = x + w - t // 2
    yt = y + t // 2
    ym = y + h // 2
    yb = y + h - t // 2
    on = _SEGMENTS[d]
    if "a" in on:
        _seg_h(xl + g - grow, xr - g + grow, yt, tt, color)
    if "g" in on:
        _seg_h(xl + g - grow, xr - g + grow, ym, tt, color)
    if "d" in on:
        _seg_h(xl + g - grow, xr - g + grow, yb, tt, color)
    if "f" in on:
        _seg_v(xl, yt + g - grow, ym - g + grow, tt, color)
    if "b" in on:
        _seg_v(xr, yt + g - grow, ym - g + grow, tt, color)
    if "e" in on:
        _seg_v(xl, ym + g - grow, yb - g + grow, tt, color)
    if "c" in on:
        _seg_v(xr, ym + g - grow, yb - g + grow, tt, color)


def _hour_geom(lay):
    """時の数字の (四角, 左, 数字の幅, 太さ, すき間, 「時」の倍率)。数字は 2 桁分の場所を取る。"""
    d = lay["hour"]
    x, y, h, align = d["x"], d["y"], d["h"], d["align"]
    dw = h * 52 // 100
    t = max(6, h * 12 // 100)
    gap = h * 14 // 100
    ls = max(1, min(3, (h + 60) // 80))
    lab_w = 24 * ls
    bw = dw * 2 + gap + 12 + lab_w
    left = x if align == "l" else (x - bw if align == "r" else x - bw // 2)
    box = (left - 14, y - 14, bw + 28, h + 28)
    return box, left, dw, t, gap, ls


def _draw_hour(f, look):
    box, left, dw, t, gap, ls = _hour_geom(f.lay)
    _part_plate(box, look)
    d = f.lay["hour"]
    y, h, ink = d["y"], d["h"], d["color"]
    digits = (f.hour // 10, f.hour % 10) if f.hour >= 10 else (None, f.hour)
    for color, grow in (((_halo_color(ink), 3),) if look.halo else ()) + ((ink, 0),):
        for i, d in enumerate(digits):
            if d is not None:
                _digit(left + i * (dw + gap), y, dw, h, t, d, color, grow)
    lab_h = 24 * ls
    _text([("時", "EFontJA24", ls)], left + dw * 2 + gap + 12, y + h - lab_h, "l", look.halo, ink)


def _ruler_box(lay):
    d = lay["ruler"]
    x, y, w, h = d["x"], d["y"], d["w"], d["h"]
    m = 22  # 両端の「0」「60」の字と縁取りが入るように
    return x - m, y - 14, w + m * 2, h + 14 + 44


def _draw_ruler(f, look):
    lcd = M5.Lcd
    d = f.lay["ruler"]
    x, y, w, h, ink = d["x"], d["y"], d["w"], d["h"], d["color"]
    _part_plate(_ruler_box(f.lay), look)
    if look.halo:
        lcd.fillRect(x - 4, y - 4, w + 8, h + 8, WHITE)  # 目盛りは背景画像の上でも白地に描く
    # 今はこの範囲: 黒い縁の内側を灰色で塗る
    x0 = x + w * f.minute // 60
    x1 = x + w * (f.minute + f.width) // 60
    lcd.fillRect(x0 - 2, y, x1 - x0 + 4, h, ink)
    if x1 - x0 > 4:
        lcd.fillRect(x0 + 1, y + 3, x1 - x0 - 2, h - 6, d["fill"])
    # 目盛り（5 分ごと。15 分ごとは長く太く）と、下の線
    for k in range(0, 61, 5):
        tx = x + w * k // 60
        if k % 15 == 0:
            lcd.fillRect(tx - 2, y, 4, h, ink)
        else:
            th = h * 45 // 100
            lcd.fillRect(tx - 1, y + h - th, 2, th, ink)
    lcd.fillRect(x, y + h - 3, w, 3, ink)
    for k in (0, 15, 30, 45, 60):
        _text([(str(k), "DejaVu24", 1)], x + w * k // 60, y + h + 10, "c", look.halo, ink)


# ---------------------------------------------------------------- 言葉


from clock_words import phrase  # noqa: E402  言い回しは clock_words.py（フォントを作るスクリプトも使う）


# 言葉の字体。"builtin" は内蔵の 24 ドットのフォント（倍率で大きくする）、それ以外は
# fonts/ の VLW（tools/make_clock_fonts.py で作る、言い回しに出る字だけを入れたもの）。
#
# 言葉の欄は、なめらかなフォントの縁を背景になじませるためキャンバスに描いてから画面へ送る。
# キャンバスは画面の書き込みを始める前（prepare_words）に描き上げておく。キャンバスへの描画は、
# 画面と違って microSD を読む間に画面の書き込みを止めないので、画面の書き込み中に microSD の
# 背景やフォントを読ませると SPI バスを取り合って固まる。
# VLW は Python で読まず、パスを渡して M5GFX に読ませる（数百 KB の中身を Python のメモリに
# 置くと、メモリの片付けが 1 回 1 秒以上かかるようになり、何をしても遅くなる）。
# M5GFX はキャンバスごとにフォントのファイルを開いたまま持つので、キャンバスは 1 つを使い回し、
# setFont で開き直す（setFont は前のファイルを閉じる。loadFont は閉じない）。

_font_list = None
_halo_px = {}  # (id, 大きさ) -> 縁取りのフォントの太さ（fonts.json の halo。縁取りのフォントがあるもの）
_app_dir = None  # ランチャーの中で呼ばれたとき（preload）のアプリのフォルダ
_font_bufs = {}  # VLW のパス -> 中身（_font_data）
_font_paths = {}  # (id, 大きさ) -> VLW のパス（load_fonts で、あるものだけ入れる）
_canvas = None  # 言葉の欄のキャンバス（使い回す）
# 字体（fonts.json と VLW）の置き場。None ならアプリの fonts/。Kindle の時計セイバーは、Kindle の細かさで作った
# 字体の置き場にする（kindle/runtime/clocksaver.py）
FONT_DIR = None
FONT_SCALE = 1  # その字体が論理座標の 1 ドットを何ドットとして作ってあるか（Kindle 用は 1.75）


def _fonts_dir():
    if FONT_DIR:
        return FONT_DIR
    base = _base_dir()
    return base + "/fonts" if base else "fonts"


def font_list_builtin():
    return [("builtin", "内蔵（ドット）", [24, 48, 72, 96])]


def font_list():
    """[(id, 名前, [大きさ])]。先頭は内蔵。microSD を読むので、画面の書き込み中には呼ばないこと。"""
    global _font_list
    if _font_list is None:
        import json

        _font_list = font_list_builtin()
        try:
            with open(_fonts_dir() + "/fonts.json") as fp:
                for it in json.load(fp)["fonts"]:
                    _font_list.append((it["id"], it["name"], it["sizes"]))
                    for size, px in zip(it["sizes"], it.get("halo") or ()):
                        _halo_px[(it["id"], size)] = px
        except (OSError, ValueError, KeyError) as e:
            print("clock: fonts.json:", e)
    return _font_list


def font_name(fid):
    for i, name, sizes in font_list():
        if i == fid:
            return name
    return font_list()[0][1]


def _font_sizes(fid):
    # 画面の書き込み中にも呼ばれるので、まだ読んでいなければ microSD は読まずに内蔵だけで答える
    for i, name, sizes in (_font_list or font_list_builtin()):
        if i == fid:
            return sizes
    return font_list_builtin()[0][2]


def load_fonts(cfg):
    """言葉の表示で使う VLW のパスを調べておく（中身は読まない）。microSD を見るので、描き始める前に呼ぶ。"""
    import os

    # 字体の一覧も microSD から読むので、ここで読んでおく
    font_list()
    fid = cfg.get("words_font") or "builtin"
    _font_paths.clear()
    if L.kind_of(cfg.get("layout") or "") != "words" or fid == "builtin":
        return
    # M5GFX はパスに "flash" があれば内蔵フラッシュ、"sd" があれば microSD として開くので、
    # 相対パスではなく、アプリのフォルダからのパスにする
    base = (FONT_DIR or (_base_dir() or "/sd/apps/clock") + "/fonts") + "/"
    for size in _font_sizes(fid):
        path = "%s%s-%d.vlw" % (base, fid, size)
        try:
            os.stat(path)
            _font_paths[(fid, size)] = path
        except OSError as e:
            print("clock: font:", path, e)
            continue
        if (fid, size) in _halo_px:
            path = "%s%s-%d-halo.vlw" % (base, fid, size)
            try:
                os.stat(path)
                _font_paths[(fid, size, "halo")] = path
            except OSError as e:
                print("clock: font:", path, e)


def _words_font(g, fid, size, halo=False):
    """g の字を、字体 fid の大きさ size にする。使えなければ False。

    halo なら縁取りのフォント（字を太らせた形。tools/make_clock_fonts.py）にする。
    """
    if fid == "builtin":
        if halo:
            return False
        g.setFont(_font("EFontJA24"))
        g.setTextSize(size // 24)
        return True
    path = _font_paths.get((fid, size, "halo") if halo else (fid, size))
    if path is None:
        return False
    g.setTextSize(1)
    buf = _font_data(path)
    if buf is None or not g.loadFont(buf):
        g.setFont(path)  # メモリに読めなければ、今までどおりファイルから
    return True


def _font_data(path):
    """VLW のファイルの中身（一度読んだものは覚えておく）。読めなければ None。

    ファイルのまま M5GFX に渡すと、字を描くたびに microSD から字の形を読むので、縁取り（8 回）と
    合わせて 9 回描く言葉の欄では 96 ドットで 0.7 秒かかっていた。メモリに読んでおけば一度で済む。
    M5GFX はこの bytearray を指したまま使うので、フォントを使っている間は捨てないこと（ここで持つ）。
    画面の書き込み中に初めて呼ばないこと（microSD を読む）。
    """
    buf = _font_bufs.get(path)
    if buf is None:
        buf = _warm_get(path)
        if buf is not None:
            _font_bufs[path] = buf
            crumb("words: font warm %d B" % len(buf))
            return buf
        try:
            import os

            t = time.ticks_ms()
            buf = bytearray(os.stat(path)[6])
            with open(path, "rb") as fp:
                n = fp.readinto(buf)
            if n != len(buf):
                return None
            _font_bufs[path] = buf
            crumb("words: font loaded %d B %d ms" % (n, time.ticks_diff(time.ticks_ms(), t)))
        except (OSError, MemoryError) as e:
            note("font data: %r" % e)
            return None
    return buf


def _vlw_dx(buf, code):
    """VLW の中身 buf の字 code の、字の左端の送り位置からのずれ（dX）。無ければ 0。"""
    if not buf:
        return 0
    n = int.from_bytes(buf[0:4], "big")
    for i in range(n):
        o = 24 + i * 28
        if int.from_bytes(buf[o:o + 4], "big") == code:
            d = buf[o + 23]  # dX（4 バイト、大きい桁から）の最後のバイト。M5GFX も int8 で読む
            return d - 256 if d > 127 else d
    return 0


def _halo_dx(hbuf, line, px):
    """縁取りのフォントで line を描くとき、x に足す量。

    M5GFX の drawString は、行の最初の字が左にはみ出す（dX < 0）とき、はみ出す分だけ右へずらして描く。
    縁取りの字は px ドット左へ広げてあるので、元の字よりも多くずらされる。その差を戻す。
    """
    if not line or hbuf is None:
        return 0
    k = FONT_SCALE  # VLW の中の数はそのドット数なので、論理座標に戻す
    pxh = round(px * k)
    dh = _vlw_dx(hbuf, ord(line[0]))
    return round((max(0, -(dh + pxh)) - max(0, -dh)) / k)


def _warm_get(path):
    """ランチャーが待ち時間に読んでおいた path の中身（launcher/warm.py）。無ければ None。"""
    try:
        from launcher import warm

        return warm.get(path)
    except Exception:  # noqa: BLE001
        return None


def font_paths_used():
    """この起動で読んだフォントのパスと、その縁取りのフォントのパス。次の起動のために、ランチャーに
    読んでおいてもらう。"""
    out = list(_font_bufs)
    for key, path in _font_paths.items():
        if len(key) == 3 and _font_paths.get(key[:2]) in _font_bufs and path not in out:
            out.append(path)
    return out


def _words_canvas(w, h):
    """言葉の欄のキャンバス（w x h）。作れなければ None。"""
    global _canvas
    if _canvas is not None and (_canvas.width() != w or _canvas.height() != h):
        crumb("words: delete")
        _canvas.delete()
        _canvas = None
    if _canvas is None:
        try:
            crumb("words: newCanvas %dx%d" % (w, h))
            g = M5.Lcd.newCanvas(w, h, 16, True)
            if g.width() != w or g.height() != h:
                g.delete()
                raise MemoryError("canvas")
            _canvas = g
        except Exception as e:  # noqa: BLE001
            note("words canvas: %r" % e)
            return None
    return _canvas


def prepare_words(f, look):
    """言葉の欄をキャンバスに描き上げておく（画面の書き込みを始める前に呼ぶ）。

    描けたら look.words_canvas にキャンバスを入れ、_draw_words は送るだけにする。
    """
    look.words_canvas = None
    if kind(f.lay) != "words":
        return
    d = f.lay["words"]
    g = _words_canvas(d["w"], d["h"])
    if g is None:
        return
    try:
        _background(f.lay, look, d["x"], d["y"], d["w"], d["h"], g)
        _words_text(f, look, g, look.words_font, d["x"], d["y"])
        look.words_canvas = g
    except Exception as e:  # noqa: BLE001  描けなければ、内蔵の字で画面に直接描く
        note("words prepare: %r" % e)


def _draw_words(f, look):
    """言葉の欄。prepare_words で描き上げたキャンバスを送る。無ければ内蔵の字で画面に直接描く。"""
    d = f.lay["words"]
    g = getattr(look, "words_canvas", None)
    if g is not None:
        crumb("words: push")
        g.push(d["x"], d["y"])
        return
    _words_text(f, look, M5.Lcd, "builtin", 0, 0)
    M5.Lcd.setFont(_font("EFontJA24"))


def _words_text(f, look, tg, fid, ox, oy):
    """言葉を tg に描く。tg の (0, 0) を画面の (ox, oy) として描く。"""
    d = f.lay["words"]
    x, y, w, h, align = d["x"], d["y"], d["w"], d["h"], d["align"]
    lines = phrase(f.hour, f.minute, f.width)
    if d["lines"] == 1:
        lines = ["".join(lines)]  # 「午前10時10分すぎ」（配置の words の "lines": 1）
    # 設定の「白抜き」は配置の色より優先する
    fg, bg = (WHITE, BLACK) if look.words_white else (d["color"], _halo_color(d["color"]))
    if look.words_white and (look.plate or not look.image):
        tg.fillRoundRect(x - ox + 2, y - oy + 2, w - 4, h - 4, 16, BLACK)  # 白抜き: 黒い板に白い字
    elif look.plate and not f.lay["band"]:
        tg.fillRoundRect(x - ox + 2, y - oy + 2, w - 4, h - 4, 16, WHITE)
    halo = look.halo  # 背景画像に直接描くときは、字のまわりを地の色で縁取る
    crumb("words: font %s" % fid)

    # 欄に収まるいちばん大きい字にする
    limit = d["size"]
    sizes = sorted((s for s in _font_sizes(fid) if s <= limit), reverse=True) or [min(_font_sizes(fid))]
    chosen = None
    for size in sizes:
        if not _words_font(tg, fid, size):
            continue
        lh = tg.fontHeight()
        gap = size // 3
        tw = max(tg.textWidth(ln) for ln in lines)
        chosen = (size, lh, gap)
        if tw <= w - 24 and lh * len(lines) + gap * (len(lines) - 1) <= h - 16:
            break
    if chosen is None:  # VLW が使えなかった
        fid = "builtin"
        _words_font(tg, fid, 24)
        chosen = (24, tg.fontHeight(), 8)
    size, lh, gap = chosen
    crumb("words: text %d" % size)
    ty = y + (h - (lh * len(lines) + gap * (len(lines) - 1))) // 2
    at = []  # 各行の (文字, 左, 上)
    for ln in lines:
        tw = tg.textWidth(ln)
        tx = x + 12 if align == "l" else (x + w - 12 - tw if align == "r" else x + (w - tw) // 2)
        at.append((ln, tx - ox, ty - oy))
        ty += lh + gap
    if halo:
        px = _halo_px.get((fid, size))
        hpath = _font_paths.get((fid, size, "halo"))
        # 縁取りのフォントは、メモリにあるとき（ランチャーが読んでおいた・この起動で読んだ）だけ使う。
        # microSD から読むと 0.5 秒かかり、8 回ずらして描く（0.2 秒ほど）より遅い（アラームで起きたときなど）
        if px and hpath and (hpath in _font_bufs or _warm_get(hpath) is not None) and _words_font(tg, fid, size, True):
            # 縁取りのフォント（字を px ドット太らせた形）を地の色で 1 回描く。M5GFX は字の上端を
            # フォントの中でいちばん高い字に合わせるので、太らせた分だけ上に描く
            crumb("words: halo font")
            tg.setTextColor(bg, bg)
            hbuf = _font_bufs.get(_font_paths.get((fid, size, "halo")))
            for ln, tx, ty in at:
                tg.drawString(ln, tx + _halo_dx(hbuf, ln, px), ty - px)
            _words_font(tg, fid, size)
        else:
            # 縁取りのフォントが無ければ、同じ字を縦横斜めにずらして 8 回描く
            sp = max(2, size // 24)
            tg.setTextColor(bg, bg)
            for ln, tx, ty in at:
                for dx, dy in ((-sp, 0), (sp, 0), (0, -sp), (0, sp), (-sp, -sp), (sp, sp), (-sp, sp), (sp, -sp)):
                    tg.drawString(ln, tx + dx, ty + dy)
    tg.setTextColor(fg, fg)  # 文字色と背景色が同じだと背景を塗らない（なめらかな縁は下になじむ）
    for ln, tx, ty in at:
        tg.drawString(ln, tx, ty)
    tg.setTextSize(1)
    if tg is not M5.Lcd:
        tg.unloadFont()


def _draw_date(f, look):
    d = f.lay["date"]
    if d["style"] in ("2lines", "1line"):
        _date(d, f.tm, look.plate and not f.lay["band"], look.halo)


def _date_size(lay, t):
    """日付のかたまりの (幅, 高さ)。"""
    lines = _date_runs(lay["date"], t)
    dims = [_measure(runs) for runs in lines]
    return max(d[0] for d in dims), sum(d[1] for d in dims) + 10 * (len(lines) - 1)


def _weather_layout(f):
    """天気の行の [(runs, 左, 上, 幅, 高さ)] と寄せ。出さないなら ([], None)。"""
    if not f.weather:
        return [], None
    lay = f.lay
    wx = lay["weather"]
    scale = _scale(wx["size"])
    runs_list = [_line_runs(line, scale) for line in f.weather]
    dims = [_measure(runs) for runs in runs_list]
    total = sum(h for w, h in dims) + 6 * (len(dims) - 1)
    if wx["at"] == "xy":
        x, y, align = wx["x"], wx["y"], wx["align"]
    else:
        d = lay["date"]
        x, y, align = d["x"], d["y"], d["align"]
        if wx["at"] == "below":
            y += _date_size(lay, f.tm)[1] + WEATHER_GAP
        else:  # above
            y -= WEATHER_GAP + total
    rows = []
    for runs, (w, h) in zip(runs_list, dims):
        left = x if align == "l" else (x - w if align == "r" else x - w // 2)
        rows.append((runs, left, y, w, h))
        y += h + 6
    return rows, (x, align)


def _draw_weather(f, look):
    rows, at = _weather_layout(f)
    if not rows:
        return
    x, align = at
    band = f.lay["band"]
    inside = band and all(
        band["x"] <= r[1] and r[1] + r[3] <= band["x"] + band["w"]
        and band["y"] <= r[2] and r[2] + r[4] <= band["y"] + band["h"]
        for r in rows
    )
    if look.plate and not inside:
        l = min(r[1] for r in rows)
        t = rows[0][2]
        _plate(l, t, max(r[1] + r[3] for r in rows) - l, rows[-1][2] + rows[-1][4] - t)
    for runs, left, y, w, h in rows:
        _text(runs, x, y, align, look.halo, f.lay["weather"]["color"])


def weather_box(frames):
    """frames の天気の行（日付のそばのもの）がすべて入る四角。行が無ければ None。"""
    l = t = 10000
    r = b = -1
    for f in frames:
        for runs, left, y, w, h in _weather_layout(f)[0]:
            l = min(l, left)
            t = min(t, y)
            r = max(r, left + w)
            b = max(b, y + h)
    if r < 0:
        return None
    return l - WEATHER_PAD, t - WEATHER_PAD, r - l + WEATHER_PAD * 2, b - t + WEATHER_PAD * 2


def _notes_layout(f):
    """電池などの行の [(runs, 左, 上, 幅, 高さ)]。いちばん下の行の下端を battery の bottom にそろえる。"""
    b = f.lay["battery"]
    bx, balign = b["x"], b["align"]
    rows = []
    bottom = b["bottom"]
    for text, scale in reversed(f.notes):
        runs = _line_runs(text, scale)  # 天気の行なら頭が記号
        w, h = _measure(runs)
        left = bx if balign == "l" else (bx - w if balign == "r" else bx - w // 2)
        rows.insert(0, (runs, left, bottom - h, w, h))
        bottom -= h + 8
    return rows


def _draw_notes(f, look):
    b = f.lay["battery"]
    for runs, left, y, w, h in _notes_layout(f):
        if look.plate:
            _plate(left, y, w, h, 6)
        _text(runs, b["x"], y, b["align"], look.halo, b["color"])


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
    set_rotation(f.lay["land"], f.flip)
    gfx.epd_mode(mode)
    M5.Lcd.startWrite()


def _quick_source(image, land):
    """quick で間引いた背景をどこから読むか (パス, 倍率)。使えなければ (None, None)。

    縮小キャッシュ（bgcache）があればそれを等倍で、無ければ元の JPEG を 1/QUICK_BG_DIV に間引いて読む。
    microSD を見るので、画面の書き込みを始める前に呼ぶ。
    """
    if not image:
        return None, None
    try:
        cache = bgcache.lookup(image, land, QUICK_BG_DIV)
    except Exception as e:  # noqa: BLE001
        note("bgcache: %r" % e)
        cache = None
    if cache:
        return cache, 1
    if image.lower().endswith((".jpg", ".jpeg")):
        return image, 1 / QUICK_BG_DIV
    return None, None


def prepare_quick_bg(f, look):
    """背景の JPEG を縦横 1/QUICK_BG_DIV でキャンバスに読んでおく（画面の書き込みを始める前に呼ぶ）。

    読めたら look.bg_canvas に入れ、_background は拡大して送るだけにする。使えなければ None のまま
    （今までどおり元の大きさで描く）。キャンバスは描き終わったら release_quick_bg で手放す。
    """
    path, scale = _quick_source(look.image, f.lay["land"])
    if path is None:
        return
    w, h = L.screen(f.lay["land"])
    w //= QUICK_BG_DIV
    h //= QUICK_BG_DIV
    g = None
    try:
        t = time.ticks_ms()
        g = M5.Lcd.newCanvas(w, h, 16, True)
        if g.width() != w or g.height() != h or not hasattr(g, "pushRotateZoom"):
            note("quick bg: no canvas or zoom")
            g.delete()
            return
        g.fillRect(0, 0, w, h, WHITE)
        g.drawImage(path, 0, 0, w, h, 0, 0, scale, scale)
        crumb("bg: quick 1/%d %d ms%s" % (QUICK_BG_DIV, time.ticks_diff(time.ticks_ms(), t), " (cache)" if scale == 1 else ""))
        look.bg_canvas = g
    except Exception as e:  # noqa: BLE001  読めなければ元の大きさで描く
        note("quick bg: %r" % e)
        if g is not None:
            g.delete()


def prepare_quick_screen(f, look):
    """言葉の表示の quick で、背景と言葉の欄を画面全体のキャンバスに描き上げておく（画面の書き込みを
    始める前に呼ぶ）。描けたら True で、look.screen に入れる（render は送るだけ）。

    今までは、言葉の欄のキャンバスに背景を元の大きさで読み（520x520 で 0.6 秒）、それとは別に画面全体の
    背景を間引いて読んでいた（0.6 秒）。ここでは間引いて読んだ背景（1/QUICK_BG_DIV）を画面全体の
    キャンバスに拡大して写し、その上に言葉を描くので、JPEG を読むのは 1 回で済む。
    使えなければ False（今までどおり prepare_words と prepare_quick_bg で描く）。
    キャンバスは描き終わったら release_quick_bg で手放す。
    """
    if kind(f.lay) != "words":
        return False
    path, scale = _quick_source(look.image, f.lay["land"])
    if path is None:
        return False
    W, H = L.screen(f.lay["land"])
    w, h = W // QUICK_BG_DIV, H // QUICK_BG_DIV
    g = b = None
    try:
        t = time.ticks_ms()
        g = M5.Lcd.newCanvas(W, H, 16, True)
        if g.width() != W or g.height() != H:
            note("quick screen: no canvas")
            return False
        # 間引いた背景のキャンバスは画面全体のキャンバスの子にする（pushRotateZoom は親に描く）
        b = g.newCanvas(w, h, 16, True)
        if b.width() != w or b.height() != h or not hasattr(b, "pushRotateZoom"):
            note("quick screen: no canvas or zoom")
            return False
        b.fillRect(0, 0, w, h, WHITE)
        b.drawImage(path, 0, 0, w, h, 0, 0, scale, scale)
        crumb("bg: quick 1/%d %d ms%s" % (QUICK_BG_DIV, time.ticks_diff(time.ticks_ms(), t), " (cache)" if scale == 1 else ""))
        t = time.ticks_ms()
        b.pushRotateZoom(W // 2, H // 2, 0, QUICK_BG_DIV, QUICK_BG_DIV)
        b.delete()
        b = None
        crumb("bg: zoom canvas %d ms" % time.ticks_diff(time.ticks_ms(), t))
        _band(f.lay, look, 0, 0, W, H, 0, 0, g)
        _words_text(f, look, g, look.words_font, 0, 0)
        look.screen = g
        g = None
        return True
    except Exception as e:  # noqa: BLE001  描けなければ今までどおり
        note("quick screen: %r" % e)
        return False
    finally:
        if b is not None:
            b.delete()
        if g is not None:
            g.delete()


def _base_dir():
    """アプリのフォルダ（ランチャーの中で preload したときも）。分からなければ None。"""
    import launcher

    return launcher.app_dir() or _app_dir


_preloaded = False


def preload(app_dir):
    """ランチャーが、触られるのを待っている間に一度だけ呼ぶ（launcher/warm.py の prepare）。

    設定・配置のファイル・字体の一覧を読んでおく。時計のモジュールはアプリを起動してもランチャーの
    中に残るので、時計を起動したとき（アプリから時計セイバーで移るときも）は、ファイルが変わって
    いなければ読み直さずに済む（clock_conf.load・clock_layouts.forget の check）。
    """
    global _app_dir, _preloaded
    if _preloaded:
        return
    _preloaded = True
    _app_dir = app_dir
    t = time.ticks_ms()
    cfg = C.load()
    font_list()
    try:
        layout(cfg.get("layout"))
    except L.LayoutError as e:
        print("clock: preload:", e)
    print("clock: preloaded %d ms" % time.ticks_diff(time.ticks_ms(), t))


def release_quick_bg(look):
    if look.bg_canvas is not None:
        look.bg_canvas.delete()
        look.bg_canvas = None
    if look.screen is not None:
        look.screen.delete()
        look.screen = None


def render(cfg, start, end, image=None, usb=False, mode="quality", overlay=None, quick=False, frame=None):
    """start〜end（UTC の秒）の時計を、画面全体に描く。

    image は背景画像のパス（M5GFX の drawImage がファイルから直接描く。main.load_image）。
    overlay は描き終わる前に呼ぶ関数（設定画面の
    ボタンなど）。描いた Frame を返す。

    quick なら、背景と時計の部品（文字盤・数字・言葉）だけを描き、日付・天気・電池などの行は
    描かない（すぐ描き直す前提の、時計になったことを急いで見せるための絵）。背景の JPEG は、
    使えるファームなら間引いて読んで拡大する（QUICK_BG_DIV）。

    frame に同じ start〜end の Frame を渡すと、作り直さずにそれを描く。
    """
    f = frame or Frame(cfg, start, end, usb)
    look = _Look(cfg, image, quick)
    # どれも microSD を読むことがあるので、画面の書き込みを始める前に
    if not (quick and prepare_quick_screen(f, look)):
        prepare_words(f, look)
        if quick:
            prepare_quick_bg(f, look)
    _begin(f, mode)
    lcd = M5.Lcd
    try:
        W = lcd.width()
        H = lcd.height()
        if look.screen is not None:
            # 背景と言葉の欄は描き上げてあるので、送るだけ
            t = time.ticks_ms()
            look.screen.push(0, 0)
            crumb("bg: screen push %d ms" % time.ticks_diff(time.ticks_ms(), t))
        else:
            _background(f.lay, look, 0, 0, W, H)
        for name, box in parts(f.lay):
            if look.screen is None or name != "words":
                _draw_part(name, f, look)
        if not quick:
            _draw_date(f, look)
            _draw_weather(f, look)
            _draw_notes(f, look)
        if overlay is not None:
            overlay(W, H)
    finally:
        # 途中で例外になっても、必ず画面の書き込みを終える。終えないまま戻ると、例外を microSD に
        # 書いたところで（画面と同じ SPI バスなので）固まる
        crumb("endWrite")
        lcd.endWrite()
        crumb("written")
        release_quick_bg(look)
    return f


def render_part(cfg, f, image, name, box, mode):
    """f の絵のうち、部品 name（parts() の名前か "notes"・"weather"）の四角 box の中だけを描き直す
    （電子ペーパーもその範囲だけ書き換わる）。

    日付は日付が変わったときに画面全体を描き直すので、ここでは描かない。
    """
    look = _Look(cfg, image)
    crumb("part %s: begin" % name)
    if name == "words":
        prepare_words(f, look)  # 画面の書き込みを始める前に
    _begin(f, mode)
    try:
        x, y, w, h = box
        _background(f.lay, look, x, y, w, h)
        crumb("part %s: draw" % name)
        _draw_part(name, f, look)
        crumb("part %s: endWrite" % name)
    finally:
        M5.Lcd.endWrite()  # 途中で例外になっても必ず終える（render を参照）
    crumb("part %s: done" % name)


def update(cfg, prev, f, image, prime, mode, log=None, clock=True):
    """前の絵 prev から f へ、変わったところだけ書き換える。

    clock が False なら、時計の部品（文字盤など）は描かず、電池などの行と天気の行だけを見る
    （時刻はそのままで、天気だけが変わったとき）。

    prime なら、書き換える前にその範囲へ前の絵を描き直す。電子ペーパーの制御チップは
    電源を切ると今の画面を忘れるので、前の絵を覚えさせてから描かないと、古い針が残る。
    前の絵は画面と同じなので、描き直しても見た目は（ほぼ）変わらない。
    """
    targets = list(parts(f.lay)) if clock else []
    if prev.notes != f.notes:
        nb = notes_box([prev, f])
        if nb is not None:
            targets.append(("notes", nb))
    if prev.weather != f.weather:
        wb = weather_box([prev, f])
        if wb is not None:
            targets.append(("weather", wb))
    for name, box in targets:
        if prime:
            # fast / fastest で描くと、M5GFX は灰色を白黒の網点にして送るので、チップが覚える絵が
            # 画面と食い違い、古い分針の灰色の帯が薄く残る。灰色をそのまま送る text で描く
            if log:
                log("prime %s %s" % (name, box))
            render_part(cfg, prev, image, name, box, "text")
        if log:
            log("part %s %s %s" % (name, box, mode))
        render_part(cfg, f, image, name, box, mode)
