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

import M5
from launcher import gfx

import conf as C
import weather as W

BLACK = 0x000000
WHITE = 0xFFFFFF
BAND = 0xAAAAAA  # 分針の帯
SUB = 0x555555

# 配置。dial は (中心 x, 中心 y, 半径)、date は (書き方, x, y, 寄せ)、bat は電池の (x, y, 寄せ)。
# 寄せは "l" 左 / "c" 真ん中 / "r" 右。band は白い帯 (x, y, w, h)（背景画像の上に敷く）。
# bat_max は、電池の残量を「減ると大きく」にしたときの字の倍率の上限（時計や日付に重ならないように）。
# bat_short なら、電池が少なくなっても「（充電してください）」を付けない（入りきらない配置）。
LAYOUTS = (
    {"id": "center", "name": "標準", "dial": (270, 380, 240), "nums": "all",
     "date": ("big", 270, 650, "c"), "bat": (520, 920, "r")},
    {"id": "date_top", "name": "日付が上", "dial": (270, 595, 245), "nums": "all",
     "date": ("big", 270, 40, "c"), "bat": (520, 920, "r")},
    {"id": "big", "name": "大きく", "dial": (270, 460, 262), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (520, 920, "r")},
    {"id": "band", "name": "下に帯", "dial": (135, 830, 112), "nums": "quarter",
     "band": (0, 700, 540, 260), "date": ("mid", 270, 742, "l"), "bat": (520, 920, "r"), "bat_max": 2},
    {"id": "corner", "name": "右下に小さく", "dial": (425, 835, 105), "nums": None,
     "date": ("small", 520, 676, "r"), "bat": (20, 920, "l"), "bat_max": 2},
    {"id": "landscape", "name": "横向き", "land": True, "dial": (280, 270, 240), "nums": "all",
     "date": ("big", 730, 150, "c"), "bat": (940, 500, "r")},
    {"id": "land_left", "name": "横向き・日付が左", "land": True, "dial": (680, 270, 240), "nums": "all",
     "date": ("big", 230, 150, "c"), "bat": (20, 500, "l")},
    {"id": "land_big", "name": "横向き・大きく", "land": True, "dial": (480, 270, 258), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (940, 500, "r"), "bat_max": 1,
     "bat_short": True},
    {"id": "land_band", "name": "横向き・右に帯", "land": True, "dial": (800, 180, 130), "nums": "quarter",
     "band": (640, 0, 320, 540), "date": ("mid", 800, 340, "c"), "bat": (940, 500, "r"), "bat_max": 2},
    {"id": "land_corner", "name": "横向き・右下に小さく", "land": True, "dial": (840, 425, 100), "nums": None,
     "date": ("small", 940, 270, "r"), "bat": (20, 500, "l")},
    {"id": "land_r", "name": "横向き・右に寄せる", "land": True, "dial": (750, 195, 180), "nums": "all",
     "date": ("small", 750, 400, "c"), "bat": (750, 504, "c"), "bat_max": 1},
    {"id": "land_l", "name": "横向き・左に寄せる", "land": True, "dial": (210, 195, 180), "nums": "all",
     "date": ("small", 210, 400, "c"), "bat": (210, 504, "c"), "bat_max": 1},
    {"id": "land_top", "name": "横向き・上に帯", "land": True, "dial": (100, 90, 76), "nums": None,
     "band": (0, 0, 960, 180), "date": ("mid", 200, 30, "l"), "bat": (940, 140, "r"), "bat_max": 1,
     "bat_short": True},
    # デジタル: hour は時の数字 (x, y, 高さ, 寄せ)、ruler は分の目盛り (x, y, 幅, 高さ)
    {"id": "d_center", "kind": "digital", "name": "標準", "hour": (270, 110, 280, "c"),
     "ruler": (40, 450, 460, 56), "date": ("big", 270, 640, "c"), "bat": (520, 920, "r")},
    {"id": "d_top", "kind": "digital", "name": "日付が上", "hour": (270, 260, 280, "c"),
     "ruler": (40, 600, 460, 56), "date": ("big", 270, 40, "c"), "bat": (520, 920, "r")},
    {"id": "d_band", "kind": "digital", "name": "下に帯", "band": (0, 600, 540, 360),
     "hour": (24, 632, 130, "l"), "ruler": (30, 800, 480, 44),
     "date": ("mid", 270, 640, "l"), "bat": (520, 920, "r"), "bat_max": 1},
    {"id": "d_land", "kind": "digital", "name": "横向き", "land": True, "hour": (60, 60, 280, "l"),
     "ruler": (60, 390, 840, 50), "date": ("big", 730, 90, "c"), "bat": (940, 500, "r"), "bat_max": 1},
    {"id": "d_land_r", "kind": "digital", "name": "横向き・右に寄せる", "land": True, "hour": (746, 40, 180, "c"),
     "ruler": (576, 280, 340, 44), "date": ("small", 746, 400, "c"), "bat": (746, 504, "c"), "bat_max": 1},
    {"id": "d_land_l", "kind": "digital", "name": "横向き・左に寄せる", "land": True, "hour": (214, 40, 180, "c"),
     "ruler": (44, 280, 340, 44), "date": ("small", 214, 400, "c"), "bat": (214, 504, "c"), "bat_max": 1},
    {"id": "d_land_top", "kind": "digital", "name": "横向き・上に帯", "land": True, "band": (0, 0, 960, 180),
     "hour": (24, 20, 140, "l"), "ruler": (300, 30, 360, 44), "date": ("small", 480, 132, "c"),
     "bat": (940, 140, "r"), "bat_max": 1, "bat_short": True},
    # 言葉: words は言葉を書く欄 (x, y, 幅, 高さ, 寄せ, 字の倍率)
    {"id": "w_center", "kind": "words", "name": "標準", "words": (20, 170, 500, 320, "c", 3),
     "date": ("big", 270, 620, "c"), "bat": (520, 920, "r")},
    {"id": "w_band", "kind": "words", "name": "下に帯", "band": (0, 640, 540, 320),
     "words": (20, 656, 500, 180, "l", 2), "date": ("small", 30, 880, "l"), "bat": (520, 920, "r"),
     "bat_max": 1},
    {"id": "w_top", "kind": "words", "name": "日付が上", "words": (20, 250, 500, 380, "c", 3),
     "date": ("big", 270, 40, "c"), "bat": (520, 920, "r")},
    {"id": "w_big", "kind": "words", "name": "大きく", "words": (10, 170, 520, 520, "c", 4),
     "date": ("mid", 270, 730, "c"), "bat": (520, 920, "r"), "bat_max": 2},
    {"id": "w_corner", "kind": "words", "name": "右下に小さく", "words": (220, 750, 310, 150, "r", 2),
     "date": ("small", 520, 712, "r"), "bat": (20, 920, "l"), "bat_max": 2},
    {"id": "w_land", "kind": "words", "name": "横向き", "land": True, "words": (40, 110, 560, 280, "l", 3),
     "date": ("big", 790, 150, "c"), "bat": (940, 500, "r")},
    {"id": "w_land_left", "kind": "words", "name": "横向き・日付が左", "land": True,
     "words": (420, 110, 520, 280, "l", 3), "date": ("big", 220, 150, "c"), "bat": (20, 500, "l")},
    {"id": "w_land_band", "kind": "words", "name": "横向き・下に帯", "land": True, "band": (0, 360, 960, 180),
     "words": (16, 372, 560, 156, "l", 3), "date": ("small", 940, 392, "r"), "bat": (940, 500, "r"),
     "bat_max": 1, "bat_short": True},
    {"id": "w_land_r", "kind": "words", "name": "横向き・右に寄せる", "land": True,
     "words": (560, 40, 380, 320, "c", 3), "date": ("small", 750, 400, "c"), "bat": (750, 504, "c"),
     "bat_max": 1},
    {"id": "w_land_l", "kind": "words", "name": "横向き・左に寄せる", "land": True,
     "words": (20, 40, 380, 320, "c", 3), "date": ("small", 210, 400, "c"), "bat": (210, 504, "c"),
     "bat_max": 1},
    {"id": "w_land_top", "kind": "words", "name": "横向き・上に帯", "land": True, "band": (0, 0, 960, 180),
     "words": (16, 12, 560, 156, "l", 3), "date": ("small", 940, 32, "r"), "bat": (940, 140, "r"),
     "bat_max": 1, "bat_short": True},
)

# 今日の天気の行（weather.py）を描く場所。日付のそばに置く。
#   "below" / "above": 日付のすぐ下 / 上に、日付と同じ寄せで
#   (x, y, 寄せ[, 行数]): その場所に（行数を 2 にすると、天気と数字を 2 行に分ける）
#   "notes": 日付のそばに入りきらない配置。電池の行の上にもう 1 行として出す
# 帯のある配置で帯に空きが無いときは、帯のすぐ外（背景画像の上）に出す（白い板を敷く）。
# 部分だけ書き換えるとき、天気の行のまわりの四角（WEATHER_PAD）を背景で塗り直すので、
# その四角が日付やほかの部品に重ならない場所にすること。
WEATHER_POS = {
    "center": "below", "date_top": "below", "big": (270, 770, "c"), "band": (520, 650, "r"),
    "corner": "above", "landscape": "below", "land_left": "below", "land_big": (8, 8, "l", 2),
    "land_band": (620, 500, "r"), "land_corner": "above", "land_r": "below", "land_l": "below",
    "land_top": (940, 40, "r"),
    "d_center": "below", "d_top": "below", "d_band": (520, 560, "r"), "d_land": "below",
    "d_land_r": "below", "d_land_l": "below", "d_land_top": (940, 24, "r", 2),
    "w_center": "below", "w_band": (520, 862, "r"), "w_top": "below", "w_big": "notes",
    "w_corner": "above", "w_land": "below", "w_land_left": "below", "w_land_band": "below",
    "w_land_r": "below", "w_land_l": "below", "w_land_top": "below",
}
WEATHER_GAP = 20  # 日付との間（WEATHER_PAD より広くして、塗り直す四角が日付にかからないように）
WEATHER_PAD = 16  # 白い板（14）と縁取り（2）の分

# 今の天気（weather.load() の結果）。main.py が描く前に入れる。None なら天気は出さない
weather_cache = None

# 表示の種類（設定画面の「表示」）。配置はこの種類ごとに選ぶ
STYLES = (("analog", "アナログ"), ("digital", "デジタル"), ("words", "言葉"))


def kind(lay):
    return lay.get("kind", "analog")


def style_name(style):
    for k, name in STYLES:
        if k == style:
            return name
    return STYLES[0][1]


def layouts_of(style):
    return [lay for lay in LAYOUTS if kind(lay) == style]


def layout(layout_id):
    for lay in LAYOUTS:
        if lay["id"] == layout_id:
            return lay
    return LAYOUTS[0]


def bar_on_top(lay):
    """設定画面のバーを上に出すか（時計が画面の下の方にある配置）。"""
    x, y, w, h = parts(lay)[0][1]
    return y + h // 2 > (270 if lay.get("land") else 480)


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
    print("clock: @", step)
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
_MARKS = {"°": "DEG", "☂": "UMB"}  # 「°C」（小さな丸と C）・傘（降水確率）


def _line_runs(text, scale=1):
    """行の文字を runs にする。頭の天気の印（"{晴>曇}"）は記号の run に、文字の中の
    「°」「☂」はそれぞれ「°C」と傘の run にする。"""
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


def _wx_cloud(cx, cy, s):
    lcd = M5.Lcd
    parts = ((-0.20, 0.06, 0.19), (0.02, -0.08, 0.26), (0.24, 0.08, 0.17))
    for grow, color in ((2, BLACK), (0, CLOUD_FILL)):
        for px, py, pr in parts:
            lcd.fillCircle(int(cx + px * s), int(cy + py * s), int(pr * s) + grow, color)
        lcd.fillRect(int(cx - s * 0.20) - grow, int(cy + s * 0.06) - grow, int(s * 0.44) + grow * 2, int(s * 0.19) + grow * 2, color)


def _wx(kind, cx, cy, s):
    """天気 1 つの記号を、(cx, cy) を中心に大きさ s で描く。"""
    lcd = M5.Lcd
    lw = max(2, s // 14)
    if kind == "晴":
        r = s * 0.22
        for i in range(8):
            _line(_pt(cx, cy, i * 45, r * 1.45), _pt(cx, cy, i * 45, r * 2.05), lw, BLACK)
        lcd.fillCircle(cx, cy, int(r) + 2, BLACK)
        lcd.fillCircle(cx, cy, int(r), SUN_FILL)
    elif kind == "曇":
        _wx_cloud(cx, cy, s)
    elif kind in ("雨", "雪"):
        _wx_cloud(cx, int(cy - s * 0.14), s)
        for i in (-1, 0, 1):
            x = cx + i * s * 0.22
            if kind == "雨":
                _line((int(x + s * 0.05), int(cy + s * 0.22)), (int(x - s * 0.05), int(cy + s * 0.42)), lw, BLACK)
            else:
                lcd.fillCircle(int(x), int(cy + (0.30 if i else 0.40) * s), max(2, s // 12), BLACK)


def _icon_at(tok, x, y, scale):
    s = ICON_S * scale
    a, sep, b = _icon_parts(tok)
    _wx(a, x + s // 2, y + s // 2, s)
    if not b:
        return
    g = ICON_GAP * scale
    mx, my = x + s + g // 2, y + s // 2
    if sep == ">":
        M5.Lcd.fillTriangle(mx - g // 3, my - g // 2, mx - g // 3, my + g // 2, mx + g // 2, my, BLACK)
    else:
        _line((mx + g // 3, my - g // 2), (mx - g // 3, my + g // 2), max(2, scale * 2), BLACK)
    _wx(b, x + s + g + s // 2, y + s // 2, s)


# ---------------------------------------------------------------- 文字


def _run_size(text, fname, scale):
    if fname == "ICON":
        return _icon_size(text, scale)
    if fname == "DEG":
        return _deg_r(scale) * 2 + 3 + 12 * scale, 24 * scale
    if fname == "UMB":
        return 24 * scale, 24 * scale
    lcd = M5.Lcd
    lcd.setFont(_font(fname))
    lcd.setTextSize(scale)
    return lcd.textWidth(text), lcd.fontHeight()


def _text(runs, x, y, align, halo):
    """runs（(文字, フォント名, 倍率) の並び）を 1 行に並べる。y は行の上端。

    高さの違う字は、行の真ん中にそろえる。halo なら白い縁取りをつける（背景画像の上用）。
    返り値は (左, 上, 幅, 高さ)。
    """
    lcd = M5.Lcd
    sizes = [_run_size(text, fname, scale) for text, fname, scale in runs]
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
            if fname in ("ICON", "UMB"):
                ty = y + (h - th) // 2
                if spread:
                    if (dx, dy) == offsets[0]:  # 縁取り: 記号の下に白い板を 1 回だけ
                        lcd.fillRoundRect(cx - 3, ty - 3, tw + 6, th + 6, 6, WHITE)
                elif fname == "ICON":
                    _icon_at(text, cx, ty, scale)
                else:
                    _umbrella_at(cx, ty, th, color)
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


def battery_note(cfg, usb, lay):
    """電池の行 [文字, 字の倍率]。出さないなら None。

    設定の "battery" が "grow" なら、残量が減るほど字を大きくする（50% 以上は 1 倍、
    20% 以上は 2 倍、それより下は 3 倍。配置の bat_max まで）。
    """
    mode = cfg.get("battery", True)
    if usb:
        return ["USB 給電中（1 分ごと）", 1]
    if not mode:
        return None
    bat = gfx.battery()
    if bat is None:
        return None
    if mode == "grow":
        scale = 1 if bat >= 50 else (2 if bat >= 20 else 3)
        scale = min(scale, lay.get("bat_max", 3))
        if scale > 1:
            return ["電池 %d%%" % bat, scale]
    if bat <= 15 and not lay.get("bat_short"):
        return ["電池 %d%%（充電してください）" % bat, 1]
    return ["電池 %d%%" % bat, 1]


class Frame:
    """1 枚の時計の絵の中身（start〜end は UTC の秒）。部分だけ描き直すときの比較にも使う。"""

    def __init__(self, cfg, start, end, usb, notes=None, weather=None):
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
        self.hour = t0[3]  # デジタル・言葉: 範囲の始まりの時（範囲は 1 時間の中に収まる）
        self.minute = t0[4]
        self.width = max(1, (end - start) // 60)  # 範囲の長さ（分）
        if notes is None:
            # 新しく描く絵。天気の行も、今の天気から作る
            notes = []
            if not C.clock_ok():
                notes.append(["時刻が未設定（メニューで合わせる）", 1])
            pos = WEATHER_POS.get(self.lay["id"], "notes")
            two = isinstance(pos, tuple) and len(pos) > 3 and pos[3] == 2
            lines = W.lines(weather_cache, "%04d-%02d-%02d" % self.day, two) if weather_cache else None
            if lines and pos == "notes":
                notes += [[line, 1] for line in lines]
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

    def __init__(self, cfg, image):
        self.lay = layout(cfg.get("layout"))
        self.image = image or None
        self.plate = bool(self.image) and cfg.get("plate", True)
        self.halo = True if (self.image and not self.plate) else None
        self.words_font = cfg.get("words_font") or "builtin"
        self.words_white = cfg.get("words_color") == "white"  # 言葉を白抜きにする


def _background(lay, look, x, y, w, h, g=None):
    """(x, y, w, h) の中だけ背景を描く（白・背景画像・帯）。外にははみ出さない。

    g にキャンバスを渡すと、その (0, 0) を画面の (x, y) として描く。
    """
    ox, oy = (x, y) if g is not None else (0, 0)
    g = g or M5.Lcd
    crumb("bg: fill %s" % ("canvas" if ox or oy else "lcd"))
    g.fillRect(x - ox, y - oy, w, h, WHITE)
    if look.image:
        crumb("bg: image %s" % ("canvas" if ox or oy else "lcd"))
        try:
            # 画像の (x, y) から w x h だけを、(x, y) に描く
            g.drawImage(look.image, x - ox, y - oy, w, h, x, y)
        except Exception as e:  # noqa: BLE001  壊れた画像なら白いまま
            note("image: %r" % e)
            look.image = None
            look.plate = False
            look.halo = None
    if look.plate and "band" in lay:
        bx, by, bw, bh = lay["band"]
        clip = (x, y, w, h, ox, oy, g)
        _fill_clipped(bx, by, bw, bh, WHITE, *clip)
        if by > 0:
            _fill_clipped(bx, by, bw, 3, BLACK, *clip)  # 下の帯なら上の縁に線
        elif by + bh < (540 if lay.get("land") else 960):
            _fill_clipped(bx, by + bh - 3, bw, 3, BLACK, *clip)  # 上の帯なら下の縁に線
        if bx > 0:
            _fill_clipped(bx, by, 3, bh, BLACK, *clip)  # 右の帯なら左の縁に線


def _fill_clipped(rx, ry, rw, rh, color, x, y, w, h, ox=0, oy=0, g=None):
    l = max(rx, x)
    t = max(ry, y)
    r = min(rx + rw, x + w)
    b = min(ry + rh, y + h)
    if l < r and t < b:
        (g or M5.Lcd).fillRect(l - ox, t - oy, r - l, b - t, color)


def dial_box(lay):
    """文字盤のまわりの四角（針が動いて変わるのはこの中だけ）。"""
    cx, cy, r = lay["dial"]
    m = r + 14
    return cx - m, cy - m, m * 2, m * 2


def parts(lay):
    """描き直すたびに変わる部品の [(名前, 四角)]。部分だけ書き換えるときは、この四角の中だけ描く。"""
    k = kind(lay)
    if k == "digital":
        return [("hour", _hour_geom(lay)[0]), ("ruler", _ruler_box(lay))]
    if k == "words":
        x, y, w, h = lay["words"][:4]
        return [("words", (x, y, w, h))]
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


def _part_plate(box, look):
    """白い板（背景画像の上で、帯の外にある部品の下に敷く）。"""
    if look.plate and "band" not in look.lay:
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
    x, y, h, align = lay["hour"]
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
    x, y, h, align = f.lay["hour"]
    digits = (f.hour // 10, f.hour % 10) if f.hour >= 10 else (None, f.hour)
    for color, grow in (((WHITE, 3),) if look.halo else ()) + ((BLACK, 0),):
        for i, d in enumerate(digits):
            if d is not None:
                _digit(left + i * (dw + gap), y, dw, h, t, d, color, grow)
    lab_h = 24 * ls
    _text([("時", "EFontJA24", ls)], left + dw * 2 + gap + 12, y + h - lab_h, "l", look.halo)


def _ruler_box(lay):
    x, y, w, h = lay["ruler"]
    m = 22  # 両端の「0」「60」の字と縁取りが入るように
    return x - m, y - 14, w + m * 2, h + 14 + 44


def _draw_ruler(f, look):
    lcd = M5.Lcd
    x, y, w, h = f.lay["ruler"]
    _part_plate(_ruler_box(f.lay), look)
    if look.halo:
        lcd.fillRect(x - 4, y - 4, w + 8, h + 8, WHITE)  # 目盛りは背景画像の上でも白地に描く
    # 今はこの範囲: 黒い縁の内側を灰色で塗る
    x0 = x + w * f.minute // 60
    x1 = x + w * (f.minute + f.width) // 60
    lcd.fillRect(x0 - 2, y, x1 - x0 + 4, h, BLACK)
    if x1 - x0 > 4:
        lcd.fillRect(x0 + 1, y + 3, x1 - x0 - 2, h - 6, BAND)
    # 目盛り（5 分ごと。15 分ごとは長く太く）と、下の線
    for k in range(0, 61, 5):
        tx = x + w * k // 60
        if k % 15 == 0:
            lcd.fillRect(tx - 2, y, 4, h, BLACK)
        else:
            th = h * 45 // 100
            lcd.fillRect(tx - 1, y + h - th, 2, th, BLACK)
    lcd.fillRect(x, y + h - 3, w, 3, BLACK)
    for k in (0, 15, 30, 45, 60):
        _text([(str(k), "DejaVu24", 1)], x + w * k // 60, y + h + 10, "c", look.halo)


# ---------------------------------------------------------------- 言葉


from words import phrase  # noqa: E402  言い回しは words.py（フォントを作るスクリプトも使う）


# 言葉の字体。"builtin" は内蔵の 24 ドットのフォント（倍率で大きくする）、それ以外は
# fonts/ の VLW（tools/make_clock_fonts.py で作る、言い回しに出る字だけを入れたもの）。
# VLW と字体の一覧は microSD から読むので、描き始める前に load_fonts() で読んでおくこと
# （画面の書き込み中に microSD を読むと、同じ SPI バスなので固まる）。

_font_list = None
_font_data = {}  # (id, 大きさ) -> VLW の中身


def font_list_builtin():
    return [("builtin", "内蔵（ドット）", [24, 48, 72, 96])]


def font_list():
    """[(id, 名前, [大きさ])]。先頭は内蔵。microSD を読むので、画面の書き込み中には呼ばないこと。"""
    global _font_list
    if _font_list is None:
        import json

        _font_list = font_list_builtin()
        try:
            with open("fonts/fonts.json") as fp:
                for it in json.load(fp)["fonts"]:
                    _font_list.append((it["id"], it["name"], it["sizes"]))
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
    """言葉の表示で使う VLW を読んでおく（使わないものは手放す）。"""
    import gc

    # 字体の一覧も microSD から読むので、ここで読んでおく。画面の書き込み中（_draw_words）に
    # 初めて読むと、microSD と画面が同じ SPI バスなので固まる（アラームで起きた直後に固まっていた）
    font_list()
    lay = layout(cfg.get("layout"))
    fid = cfg.get("words_font") or "builtin"
    want = set()
    if kind(lay) == "words" and fid != "builtin":
        want = {(fid, size) for size in _font_sizes(fid)}
    for key in list(_font_data):
        if key not in want:
            del _font_data[key]
    gc.collect()
    for key in want:
        if key not in _font_data:
            try:
                with open("fonts/%s-%d.vlw" % key, "rb") as fp:
                    _font_data[key] = fp.read()
            except OSError as e:
                print("clock: font:", key, e)


def _words_font(g, fid, size):
    """g の字を、字体 fid の大きさ size にする。使えなければ False。"""
    if fid == "builtin":
        g.setFont(_font("EFontJA24"))
        g.setTextSize(size // 24)
        return True
    data = _font_data.get((fid, size))
    if data is None:
        return False
    g.setTextSize(1)
    return bool(g.loadFont(data))


def _draw_words(f, look):
    """言葉の欄。なめらかなフォントの縁を背景になじませるため、キャンバスに描いてから送る。"""
    x, y, w, h, align, scale = f.lay["words"]
    lines = phrase(f.hour, f.minute, f.width)
    g = None
    try:
        crumb("words: newCanvas %dx%d" % (w, h))
        g = M5.Lcd.newCanvas(w, h, 16, True)
        if g.width() != w or g.height() != h:
            raise MemoryError("canvas")
    except Exception as e:  # noqa: BLE001  キャンバスを作れなければ、内蔵の字で画面に直接描く
        note("words canvas: %r" % e)
        g = None
    try:
        fid = look.words_font if g is not None else "builtin"
        tg = g or M5.Lcd
        ox, oy = (x, y) if g is not None else (0, 0)
        if g is not None:
            _background(f.lay, look, x, y, w, h, g)

        fg, bg = (WHITE, BLACK) if look.words_white else (BLACK, WHITE)
        if look.words_white and (look.plate or not look.image):
            tg.fillRoundRect(x - ox + 2, y - oy + 2, w - 4, h - 4, 16, BLACK)  # 白抜き: 黒い板に白い字
        elif look.plate and "band" not in f.lay:
            tg.fillRoundRect(x - ox + 2, y - oy + 2, w - 4, h - 4, 16, WHITE)
        halo = look.halo  # 背景画像に直接描くときは、字のまわりを地の色で縁取る
        crumb("words: font")

        # 欄に収まるいちばん大きい字にする
        limit = 24 * scale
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
        if chosen is None:  # VLW が読めなかった
            fid = "builtin"
            _words_font(tg, fid, 24)
            chosen = (24, tg.fontHeight(), 8)
        size, lh, gap = chosen
        crumb("words: text %d" % size)
        ty = y + (h - (lh * len(lines) + gap * (len(lines) - 1))) // 2
        for ln in lines:
            tw = tg.textWidth(ln)
            tx = x + 12 if align == "l" else (x + w - 12 - tw if align == "r" else x + (w - tw) // 2)
            if halo:
                sp = max(2, size // 24)
                tg.setTextColor(bg, bg)
                for dx, dy in ((-sp, 0), (sp, 0), (0, -sp), (0, sp), (-sp, -sp), (sp, sp), (-sp, sp), (sp, -sp)):
                    tg.drawString(ln, tx - ox + dx, ty - oy + dy)
            tg.setTextColor(fg, fg)  # 文字色と背景色が同じだと背景を塗らない（なめらかな縁は下になじむ）
            tg.drawString(ln, tx - ox, ty - oy)
            ty += lh + gap
        tg.setTextSize(1)
        if g is not None:
            g.unloadFont()
            crumb("words: push")
            g.push(x, y)
        else:
            M5.Lcd.setFont(_font("EFontJA24"))
    finally:
        if g is not None:
            crumb("words: delete")
            g.delete()  # 途中で例外になっても、キャンバスの領域を返す


def _draw_date(f, look):
    style, dx, dy, align = f.lay["date"]
    if style != "window":
        _date(style, dx, dy, align, f.tm, look.plate and "band" not in f.lay, look.halo)


def _date_size(lay, t):
    """日付のかたまりの (幅, 高さ)。"""
    lines = _date_runs(lay["date"][0], t)
    dims = [_measure(runs) for runs in lines]
    return max(d[0] for d in dims), sum(d[1] for d in dims) + 10 * (len(lines) - 1)


def _weather_layout(f):
    """天気の行の [(runs, 左, 上, 幅, 高さ)] と寄せ。出さないなら ([], None)。"""
    if not f.weather:
        return [], None
    lay = f.lay
    pos = WEATHER_POS.get(lay["id"])
    runs_list = [_line_runs(line) for line in f.weather]
    dims = [_measure(runs) for runs in runs_list]
    total = sum(h for w, h in dims) + 6 * (len(dims) - 1)
    if isinstance(pos, tuple):
        x, y, align = pos[:3]
    else:
        style, x, y, align = lay["date"]
        if pos == "below":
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
    band = f.lay.get("band")
    inside = band and all(
        band[0] <= r[1] and r[1] + r[3] <= band[0] + band[2] and band[1] <= r[2] and r[2] + r[4] <= band[1] + band[3]
        for r in rows
    )
    if look.plate and not inside:
        l = min(r[1] for r in rows)
        t = rows[0][2]
        _plate(l, t, max(r[1] + r[3] for r in rows) - l, rows[-1][2] + rows[-1][4] - t)
    for runs, left, y, w, h in rows:
        _text(runs, x, y, align, look.halo)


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
    """電池などの行の [(runs, 左, 上, 幅, 高さ)]。いちばん下の行の下端を bat の行の下端にそろえる。"""
    bx, by, balign = f.lay["bat"]
    rows = []
    bottom = by + 24
    for text, scale in reversed(f.notes):
        runs = _line_runs(text, scale)  # 天気の行なら頭が記号
        w, h = _measure(runs)
        left = bx if balign == "l" else (bx - w if balign == "r" else bx - w // 2)
        rows.insert(0, (runs, left, bottom - h, w, h))
        bottom -= h + 8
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
    try:
        W = lcd.width()
        H = lcd.height()
        _background(f.lay, look, 0, 0, W, H)
        for name, box in parts(f.lay):
            _draw_part(name, f, look)
        _draw_date(f, look)
        _draw_weather(f, look)
        _draw_notes(f, look)
        if overlay is not None:
            overlay(W, H)
    finally:
        # 途中で例外になっても、必ず画面の書き込みを終える。終えないまま戻ると、例外を microSD に
        # 書いたところで（画面と同じ SPI バスなので）固まる
        lcd.endWrite()
    return f


def render_part(cfg, f, image, name, box, mode):
    """f の絵のうち、部品 name（parts() の名前か "notes"・"weather"）の四角 box の中だけを描き直す
    （電子ペーパーもその範囲だけ書き換わる）。

    日付は日付が変わったときに画面全体を描き直すので、ここでは描かない。
    """
    look = _Look(cfg, image)
    crumb("part %s: begin" % name)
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
