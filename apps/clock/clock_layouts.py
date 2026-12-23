# 時計: 配置（レイアウト）のファイル
#
# 配置はすべて microSD の /config/clock_layouts.json に 1 つにまとめて置く（microSD を読む回数を
# 減らすため）。ファイルが無いか、配置が 1 つも無ければ、内蔵の配置をすべて書き出す（export_builtin）。
#
#   {"layouts": [
#     {"id": "w_land_r", "kind": "words", "name": "横向き・右に寄せる", "land": true, ...部品...},
#     ...
#   ]}
#
# id は設定（/config/clock.json の "layout"）に残す名前（英数字。重ならないように）、kind は表示の種類
# （"analog" / "digital" / "words"。省略すると analog）、name は設定画面に出す名前。
# 部品（例: 言葉の配置。数は画面の点。縦は 540x960、横向きは 960x540）:
#
#     "land": true,                               横向き（省略すると縦）
#     "band": {"x": 0, "y": 360, "w": 960, "h": 180, "color": "#FFFFFF", "line": "#000000"},
#                                                 白い帯（背景画像に白い板を敷くときだけ描く。省略可）
#     "words": {"x": 560, "y": 40, "w": 380, "h": 320, "align": "center", "size": 72, "color": "#000000"},
#                                                 言葉の欄。size は字のいちばん大きい高さ（欄に入るまで小さくする）
#                                                 lines は 2（既定。「午前10時」「10分すぎ」の 2 行）か 1（つなげて 1 行）
#     "date": {"style": "1line", "x": 750, "y": 400, "align": "center", "size": 24, "color": "#000000"},
#                                                 日付と曜日。style は "2lines"（数字を大きく 2 行）・"1line"（1 行）・
#                                                 "window"（アナログの文字盤の中の小窓）・"none"（出さない）
#     "weather": {"at": "below", "size": 24, "color": "#000000"},
#                                                 天気。at は "below" / "above"（日付のすぐ下 / 上）・"notes"（電池の行の上）・
#                                                 "none"（出さない）。at の代わりに "x" "y" "align" と "lines"（1 か 2）で場所を決めてもよい
#     "battery": {"x": 750, "bottom": 528, "align": "center", "size": 24, "max_size": 24, "short": false, "color": "#000000"}
#                                                 電池の行。bottom は下の端。max_size は「減ると大きく」のときの字の高さの上限、
#                                                 short なら「（充電してください）」を付けない
#
# アナログは "dial": {"x", "y", "r"（半径）, "numerals"（"all" / "quarter" / "none"）, "color", "fan"（分針の帯の色）}、
# デジタルは "hour": {"x", "y", "h"（数字の高さ）, "align", "color"} と
# "ruler": {"x", "y", "w", "h", "color", "fill"（今の範囲の帯の色）} を使う。
# 寄せ（align）は "left" / "center" / "right"。色は "#RRGGBB"（灰色 16 段で描く）か "black" "white" "gray"。
# 字の大きさ（size）は、日付の "2lines" なら数字の高さ（24・40・56・72）、ほかは 24 の倍数（24・48・72…）。
#
# 読むのは描き始める前（microSD は画面と同じ SPI バス）。壊れていたら LayoutError。
# YAML ではなく JSON なのは、MicroPython に json が入っていて確実に読めるから。

import json
import os

PATH = "/sd/config/clock_layouts.json"

# 画面の大きさ（縦向きの幅, 高さ）。M5Paper は 540x960。Kindle の時計セイバーは Oasis の比率に合わせて 720x960 にする
# （kindle/runtime/clocksaver.py が set_screen で変える）。内蔵の配置は 540x960 で書いてあり、書き出すときに合わせる
SCREEN = (540, 960)


def set_screen(w, h):
    global SCREEN
    SCREEN = (w, h)
    forget()


def screen(land):
    """(幅, 高さ)。land なら横向き。"""
    w, h = SCREEN
    return (h, w) if land else (w, h)

# 表示の種類（設定画面の「表示」）と、ファイル名の頭
STYLES = (("analog", "アナログ"), ("digital", "デジタル"), ("words", "言葉"))


class LayoutError(Exception):
    pass


# ---------------------------------------------------------------- 内蔵の配置
#
# 前の版の書き方のまま持っておき、書き出すときにファイルの形にする（id は前の版と同じ。設定はそのまま使える）。
# dial は (中心 x, 中心 y, 半径)、date は (書き方, x, y, 寄せ)、bat は電池の (x, y（1 倍の行の上端）, 寄せ)。
# band は白い帯 (x, y, w, h)。bat_max は「減ると大きく」の倍率の上限、bat_short は「（充電してください）」を付けない。
# hour は時の数字 (x, y, 高さ, 寄せ)、ruler は分の目盛り (x, y, 幅, 高さ)、words は (x, y, 幅, 高さ, 寄せ, 字の倍率)。
# 天気（wx）は "below" / "above" / "notes" か (x, y, 寄せ[, 行数])。
BUILTIN = (
    {"id": "center", "name": "標準", "dial": (270, 380, 240), "nums": "all",
     "date": ("big", 270, 650, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "date_top", "name": "日付が上", "dial": (270, 595, 245), "nums": "all",
     "date": ("big", 270, 40, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "big", "name": "大きく", "dial": (270, 460, 262), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (520, 920, "r"), "wx": (270, 770, "c")},
    {"id": "band", "name": "下に帯", "dial": (135, 830, 112), "nums": "quarter",
     "band": (0, 700, 540, 260), "date": ("mid", 270, 742, "l"), "bat": (520, 920, "r"), "bat_max": 2,
     "wx": (520, 650, "r")},
    {"id": "corner", "name": "右下に小さく", "dial": (425, 835, 105), "nums": None,
     "date": ("small", 520, 676, "r"), "bat": (20, 920, "l"), "bat_max": 2, "wx": "above"},
    {"id": "landscape", "name": "横向き", "land": True, "dial": (280, 270, 240), "nums": "all",
     "date": ("big", 730, 150, "c"), "bat": (940, 500, "r"), "wx": "below"},
    {"id": "land_left", "name": "横向き・日付が左", "land": True, "dial": (680, 270, 240), "nums": "all",
     "date": ("big", 230, 150, "c"), "bat": (20, 500, "l"), "wx": "below"},
    {"id": "land_big", "name": "横向き・大きく", "land": True, "dial": (480, 270, 258), "nums": "all",
     "date": ("window", 0, 0, "c"), "bat": (940, 500, "r"), "bat_max": 1,
     "bat_short": True, "wx": (8, 8, "l", 2)},
    {"id": "land_band", "name": "横向き・右に帯", "land": True, "dial": (800, 180, 130), "nums": "quarter",
     "band": (640, 0, 320, 540), "date": ("mid", 800, 340, "c"), "bat": (940, 500, "r"), "bat_max": 2,
     "wx": (620, 500, "r")},
    {"id": "land_corner", "name": "横向き・右下に小さく", "land": True, "dial": (840, 425, 100), "nums": None,
     "date": ("small", 940, 270, "r"), "bat": (20, 500, "l"), "wx": "above"},
    {"id": "land_r", "name": "横向き・右に寄せる", "land": True, "dial": (750, 195, 180), "nums": "all",
     "date": ("small", 750, 400, "c"), "bat": (750, 504, "c"), "bat_max": 1, "wx": "below"},
    {"id": "land_l", "name": "横向き・左に寄せる", "land": True, "dial": (210, 195, 180), "nums": "all",
     "date": ("small", 210, 400, "c"), "bat": (210, 504, "c"), "bat_max": 1, "wx": "below"},
    {"id": "land_top", "name": "横向き・上に帯", "land": True, "dial": (100, 90, 76), "nums": None,
     "band": (0, 0, 960, 180), "date": ("mid", 200, 30, "l"), "bat": (940, 140, "r"), "bat_max": 1,
     "bat_short": True, "wx": (940, 40, "r")},
    {"id": "d_center", "kind": "digital", "name": "標準", "hour": (270, 110, 280, "c"),
     "ruler": (40, 450, 460, 56), "date": ("big", 270, 640, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "d_top", "kind": "digital", "name": "日付が上", "hour": (270, 260, 280, "c"),
     "ruler": (40, 600, 460, 56), "date": ("big", 270, 40, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "d_band", "kind": "digital", "name": "下に帯", "band": (0, 600, 540, 360),
     "hour": (24, 632, 130, "l"), "ruler": (30, 800, 480, 44),
     "date": ("mid", 270, 640, "l"), "bat": (520, 920, "r"), "bat_max": 1, "wx": (520, 560, "r")},
    {"id": "d_land", "kind": "digital", "name": "横向き", "land": True, "hour": (60, 60, 280, "l"),
     "ruler": (60, 390, 840, 50), "date": ("big", 730, 90, "c"), "bat": (940, 500, "r"), "bat_max": 1,
     "wx": "below"},
    {"id": "d_land_r", "kind": "digital", "name": "横向き・右に寄せる", "land": True, "hour": (746, 40, 180, "c"),
     "ruler": (576, 280, 340, 44), "date": ("small", 746, 400, "c"), "bat": (746, 504, "c"), "bat_max": 1,
     "wx": "below"},
    {"id": "d_land_l", "kind": "digital", "name": "横向き・左に寄せる", "land": True, "hour": (214, 40, 180, "c"),
     "ruler": (44, 280, 340, 44), "date": ("small", 214, 400, "c"), "bat": (214, 504, "c"), "bat_max": 1,
     "wx": "below"},
    {"id": "d_land_top", "kind": "digital", "name": "横向き・上に帯", "land": True, "band": (0, 0, 960, 180),
     "hour": (24, 20, 140, "l"), "ruler": (300, 30, 360, 44), "date": ("small", 480, 132, "c"),
     "bat": (940, 140, "r"), "bat_max": 1, "bat_short": True, "wx": (940, 24, "r", 2)},
    {"id": "w_center", "kind": "words", "name": "標準", "words": (20, 170, 500, 320, "c", 3),
     "date": ("big", 270, 620, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "w_band", "kind": "words", "name": "下に帯", "band": (0, 640, 540, 320),
     "words": (20, 656, 500, 180, "l", 2), "date": ("small", 30, 880, "l"), "bat": (520, 920, "r"),
     "bat_max": 1, "wx": (520, 862, "r")},
    {"id": "w_top", "kind": "words", "name": "日付が上", "words": (20, 250, 500, 380, "c", 3),
     "date": ("big", 270, 40, "c"), "bat": (520, 920, "r"), "wx": "below"},
    {"id": "w_big", "kind": "words", "name": "大きく", "words": (10, 170, 520, 520, "c", 4),
     "date": ("mid", 270, 730, "c"), "bat": (520, 920, "r"), "bat_max": 2, "wx": "notes"},
    {"id": "w_corner", "kind": "words", "name": "右下に小さく", "words": (220, 750, 310, 150, "r", 2),
     "date": ("small", 520, 712, "r"), "bat": (20, 920, "l"), "bat_max": 2, "wx": "above"},
    {"id": "w_land", "kind": "words", "name": "横向き", "land": True, "words": (40, 110, 560, 280, "l", 3),
     "date": ("big", 790, 150, "c"), "bat": (940, 500, "r"), "wx": "below"},
    {"id": "w_land_left", "kind": "words", "name": "横向き・日付が左", "land": True,
     "words": (420, 110, 520, 280, "l", 3), "date": ("big", 220, 150, "c"), "bat": (20, 500, "l"),
     "wx": "below"},
    {"id": "w_land_band", "kind": "words", "name": "横向き・下に帯", "land": True, "band": (0, 360, 960, 180),
     "words": (16, 372, 560, 156, "l", 3), "date": ("small", 940, 392, "r"), "bat": (940, 500, "r"),
     "bat_max": 1, "bat_short": True, "wx": "below"},
    {"id": "w_land_r", "kind": "words", "name": "横向き・右に寄せる", "land": True,
     "words": (560, 40, 380, 320, "c", 3), "date": ("small", 750, 400, "c"), "bat": (750, 504, "c"),
     "bat_max": 1, "wx": "below"},
    {"id": "w_land_l", "kind": "words", "name": "横向き・左に寄せる", "land": True,
     "words": (20, 40, 380, 320, "c", 3), "date": ("small", 210, 400, "c"), "bat": (210, 504, "c"),
     "bat_max": 1, "wx": "below"},
    {"id": "w_land_top", "kind": "words", "name": "横向き・上に帯", "land": True, "band": (0, 0, 960, 180),
     "words": (16, 12, 560, 156, "l", 3), "date": ("small", 940, 32, "r"), "bat": (940, 140, "r"),
     "bat_max": 1, "bat_short": True, "wx": "below"},
)

_ALIGN_OUT = {"l": "left", "c": "center", "r": "right"}
_DATE_OUT = {"big": ("2lines", 72), "mid": ("2lines", 56), "small": ("1line", 24), "window": ("window", 24)}
INK = "#000000"


def style_name(kind):
    for k, name in STYLES:
        if k == kind:
            return name
    return STYLES[0][1]


def _builtin_pairs(b):
    """内蔵の配置を、ファイルに書く形（(キー, 値) の並び。値が並びなら中の dict）にする。"""
    k = b.get("kind", "analog")
    out = [("id", b["id"]), ("kind", k), ("name", b["name"])]
    if b.get("land"):
        out.append(("land", True))
    if "band" in b:
        x, y, w, h = b["band"]
        out.append(("band", [("x", x), ("y", y), ("w", w), ("h", h), ("color", "#FFFFFF"), ("line", INK)]))
    if k == "analog":
        x, y, r = b["dial"]
        out.append(("dial", [("x", x), ("y", y), ("r", r), ("numerals", b["nums"] or "none"),
                             ("color", INK), ("fan", "#AAAAAA")]))
    elif k == "digital":
        x, y, h, a = b["hour"]
        out.append(("hour", [("x", x), ("y", y), ("h", h), ("align", _ALIGN_OUT[a]), ("color", INK)]))
        x, y, w, h = b["ruler"]
        out.append(("ruler", [("x", x), ("y", y), ("w", w), ("h", h), ("color", INK), ("fill", "#AAAAAA")]))
    else:
        x, y, w, h, a, s = b["words"]
        out.append(("words", [("x", x), ("y", y), ("w", w), ("h", h), ("align", _ALIGN_OUT[a]),
                              ("size", 24 * s), ("color", INK)]))
    style, x, y, a = b["date"]
    st, size = _DATE_OUT[style]
    if st == "window":
        out.append(("date", [("style", st), ("color", INK)]))
    else:
        out.append(("date", [("style", st), ("x", x), ("y", y), ("align", _ALIGN_OUT[a]), ("size", size),
                             ("color", INK)]))
    wx = b["wx"]
    if isinstance(wx, tuple):
        out.append(("weather", [("x", wx[0]), ("y", wx[1]), ("align", _ALIGN_OUT[wx[2]]),
                                ("lines", wx[3] if len(wx) > 3 else 1), ("size", 24), ("color", INK)]))
    else:
        out.append(("weather", [("at", wx), ("size", 24), ("color", INK)]))
    x, y, a = b["bat"]
    out.append(("battery", [("x", x), ("bottom", y + 24), ("align", _ALIGN_OUT[a]), ("size", 24),
                            ("max_size", 24 * b.get("bat_max", 3)), ("short", bool(b.get("bat_short"))),
                            ("color", INK)]))
    return out


def _dumps_one(pairs):
    """配置 1 つを、人が書き直しやすい JSON にする（id・kind・name・land は 1 行目に、部品は 1 行ずつ。順番を保つ）。"""
    head = []
    rows = []
    for key, val in pairs:
        if isinstance(val, list):
            inner = ", ".join("%s: %s" % (json.dumps(k), json.dumps(v)) for k, v in val)
            rows.append("      %s: {%s}" % (json.dumps(key), inner))
        else:
            head.append("%s: %s" % (json.dumps(key), _str(val)))
    return "    {" + ", ".join(head) + ",\n" + ",\n".join(rows) + "\n    }"


def _str(v):
    # 日本語の名前を \uXXXX にしない（CPython の json.dumps は ASCII にする。MicroPython はそのまま）
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return json.dumps(v)


def _fit(b):
    """内蔵の配置（540x960 で書いたもの）を、今の画面（SCREEN）に合わせる。短い辺の向きだけ伸ばす
    （縦向きなら x と幅、横向きなら y と高さ）。円の半径・字の大きさはそのまま。"""
    k = SCREEN[0] / 540
    if k == 1:
        return b
    land = b.get("land")

    def p(v):  # 短い辺の向きの位置・長さ
        return int(v * k + 0.5)

    def at(x, y):
        return (x, p(y)) if land else (p(x), y)

    out = dict(b)
    for key in ("dial",):
        if key in b:
            x, y, r = b[key]
            out[key] = at(x, y) + (r,)
    if "band" in b:
        x, y, w, h = b["band"]
        out["band"] = at(x, y) + ((w, p(h)) if land else (p(w), h))
    if "date" in b:
        st, x, y, a = b["date"]
        out["date"] = (st,) + at(x, y) + (a,)
    if "bat" in b:
        x, y, a = b["bat"]
        out["bat"] = at(x, y) + (a,)
    if "hour" in b:
        x, y, h, a = b["hour"]
        out["hour"] = at(x, y) + (h, a)
    if "ruler" in b:
        x, y, w, h = b["ruler"]
        out["ruler"] = at(x, y) + ((w, p(h)) if land else (p(w), h))
    if "words" in b:
        x, y, w, h, a, s = b["words"]
        out["words"] = at(x, y) + ((w, p(h)) if land else (p(w), h)) + (a, s)
    if isinstance(b.get("wx"), tuple):
        wx = b["wx"]
        out["wx"] = at(wx[0], wx[1]) + tuple(wx[2:])
    return out


# Kindle（Oasis）の 720x960 では、伸ばすだけだと余白が広く残る配置の、文字盤を大きくした置き方（_fit の後に上書きする）
WIDE = {
    (720, 960): {
        "center": {"dial": (360, 400, 300), "date": ("big", 360, 740, "c"), "bat": (700, 920, "r")},
        "date_top": {"dial": (360, 590, 300), "date": ("big", 360, 40, "c"), "bat": (700, 920, "r")},
        "big": {"dial": (360, 470, 345), "wx": (360, 850, "c")},
        "landscape": {"dial": (320, 360, 300), "date": ("big", 790, 220, "c"), "bat": (940, 680, "r")},
        "land_left": {"dial": (640, 360, 300), "date": ("big", 170, 220, "c"), "bat": (20, 680, "l")},
        "land_big": {"dial": (480, 360, 340)},
    },
}


def builtin():
    """今の画面に合わせた内蔵の配置。"""
    wide = WIDE.get(SCREEN, {})
    out = []
    for b in BUILTIN:
        b = _fit(b)
        if b["id"] in wide:
            b = dict(b)
            b.update(wide[b["id"]])
        out.append(b)
    return out


def dumps_builtin():
    return '{"layouts": [\n' + ",\n".join(_dumps_one(_builtin_pairs(b)) for b in builtin()) + "\n]}\n"


def export_builtin(log=None):
    """内蔵の配置をすべて /config/clock_layouts.json に書き出す。"""
    try:
        os.mkdir("/sd/config")
    except OSError:
        pass
    try:
        with open(PATH + ".tmp", "w") as f:
            f.write(dumps_builtin())
        try:
            os.remove(PATH)
        except OSError:
            pass
        os.rename(PATH + ".tmp", PATH)
    except OSError as e:
        print("clock: export", PATH, e)
    forget()
    if log:
        log("layouts exported (%d)" % len(BUILTIN))


# ---------------------------------------------------------------- 読む

_file = None  # (配置の dict の並び, ファイルの印) か LayoutError（読み直すまで覚えておく）
_stat = None  # 読んだときのファイルの (大きさ, 更新時刻)


def _file_stat():
    try:
        st = os.stat(PATH)
    except OSError:
        return None
    return st[6], st[8]


def forget(check=False):
    """読んだファイルを忘れる（書き直したかもしれないとき）。忘れたら True。

    check なら、ファイルの大きさと更新時刻が読んだときと同じなら覚えたままにする（False）。
    時計のモジュールはランチャーの中で読んでおき（warm.py）、アプリを起動しても残るので、
    時計を起動するたびに 16 KB の JSON を読み直さずに済む。
    """
    global _file
    if check and _file is not None and _stat is not None and _file_stat() == _stat:
        return False
    _file = None
    return True


def _sig(data):
    """ファイルの印。中身が変わったかを見るだけ（前に描いた絵を描き直せるか。main.run_clock）。

    Python で 1 バイトずつ回すと 16 KB で時間がかかる（アラームで起きるたびに読む）ので、
    C で書かれた crc32 を使う。無ければ Python で回す。
    """
    try:
        import binascii

        return binascii.crc32(data) & 0xFFFFFFF
    except (ImportError, AttributeError):
        h = 5381
        for b in data:
            h = (h * 33 + b) & 0xFFFFFFF
        return h


def _shown(path):
    """画面に出すパス（microSD の /sd は付けない）。"""
    return path[3:] if path.startswith("/sd/") else path


def _read():
    """ファイルを読んで (配置の並び, 印)。無いときは ([], None)。壊れていたら LayoutError。"""
    global _file, _stat
    if _file is None:
        _stat = _file_stat()
        try:
            with open(PATH, "rb") as f:
                data = f.read()
        except OSError:
            _file = ([], None)
            return _file
        try:
            raw = json.loads(data.decode())
            if not isinstance(raw, dict) or not isinstance(raw.get("layouts"), list):
                raise ValueError('{"layouts": [...]} の形ではありません')
            _file = ([d for d in raw["layouts"] if isinstance(d, dict)], _sig(data))
        except (ValueError, UnicodeError) as e:
            _file = LayoutError("%s が読めません（%s）" % (_shown(PATH), e))
    if isinstance(_file, LayoutError):
        raise _file
    return _file


def ensure(log=None):
    """ファイルが無いか、配置が 1 つも無ければ、内蔵の配置を書き出す（壊れているときは書き直さない）。"""
    try:
        items, sig = _read()
    except LayoutError:
        return
    if not items:
        export_builtin(log)


def _kind(d):
    k = d.get("kind", "analog")
    return k if k in ("analog", "digital", "words") else None


def entries(kind=None):
    """置いてある配置の [(id, 表示の種類, 名前)]（ファイルの順）。読めなければ []。"""
    try:
        items, sig = _read()
    except LayoutError:
        return []
    out = []
    seen = set()
    for d in items:
        lid = d.get("id")
        k = _kind(d)
        if not isinstance(lid, str) or not lid or lid in seen or k is None:
            continue
        seen.add(lid)
        if kind is None or k == kind:
            name = d.get("name")
            out.append((lid, k, name if isinstance(name, str) and name else lid))
    return out


def ids(kind=None):
    return [e[0] for e in entries(kind)]


def _builtin_kind(lid):
    for b in BUILTIN:
        if b["id"] == lid:
            return b.get("kind", "analog")
    return None


def kind_of(lid):
    """配置 lid の表示の種類。ファイルが読めなければ内蔵の同じ id のもの。分からなければ None。"""
    for e in entries():
        if e[0] == lid:
            return e[1]
    return _builtin_kind(lid)


def title(lid):
    """設定画面に出す配置の名前。"""
    for e in entries():
        if e[0] == lid:
            return e[2]
    for b in BUILTIN:
        if b["id"] == lid:
            return b["name"]
    return lid


def load(lid):
    """配置を読んで、描くときの形（足りないところは既定で埋める）にする。壊れていたら LayoutError。"""
    items, sig = _read()
    where = "%s の「%s」" % (_shown(PATH), lid)
    raw = None
    for d in items:
        if d.get("id") == lid:
            raw = d
            break
    if raw is None:
        raise LayoutError("%s に「%s」の配置がありません" % (_shown(PATH), lid))
    kind = _kind(raw)
    if kind is None:
        raise LayoutError("%s: kind が analog / digital / words ではありません" % where)
    try:
        lay = normalize(raw, kind)
    except LayoutError as e:
        raise LayoutError("%s: %s" % (where, e))
    lay["id"] = lid
    name = raw.get("name")
    lay["name"] = name if isinstance(name, str) and name else lid
    lay["sig"] = sig
    return lay


# ---------------------------------------------------------------- 読む


_COLORS = {"black": 0x000000, "white": 0xFFFFFF, "gray": 0x888888, "grey": 0x888888,
           "lightgray": 0xCCCCCC, "darkgray": 0x555555}
_ALIGNS = {"left": "l", "center": "c", "right": "r", "l": "l", "c": "c", "r": "r"}
_REQ = object()


class _Part:
    """部品 1 つ（"words" など）の中身を読む。間違いは、どの部品のどのキーかを添えて LayoutError にする。"""

    def __init__(self, raw, key, required=True):
        self.key = key
        v = raw.get(key)
        if v is None:
            if required:
                raise LayoutError("「%s」がありません" % key)
            v = {}
        if not isinstance(v, dict):
            raise LayoutError("「%s」が {...} ではありません" % key)
        self.d = v

    def _bad(self, k, what):
        return LayoutError("%s の %s が%s" % (self.key, k, what))

    def num(self, k, default=_REQ, lo=-2000, hi=4000):
        v = self.d.get(k)
        if v is None:
            if default is _REQ:
                raise self._bad(k, "ありません")
            return default
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise self._bad(k, "数ではありません")
        if not lo <= v <= hi:
            raise self._bad(k, " %d〜%d の外です" % (lo, hi))
        return int(v)

    def color(self, k, default):
        v = self.d.get(k)
        if v is None:
            return default
        if isinstance(v, str):
            s = v.strip().lower()
            if s in _COLORS:
                return _COLORS[s]
            if s.startswith("#") and len(s) == 7:
                try:
                    return int(s[1:], 16)
                except ValueError:
                    pass
        raise self._bad(k, "色（\"#RRGGBB\" か black / white / gray）ではありません")

    def align(self, k="align", default="c"):
        v = self.d.get(k)
        if v is None:
            return default
        if v not in _ALIGNS:
            raise self._bad(k, " left / center / right ではありません")
        return _ALIGNS[v]

    def choice(self, k, options, default=_REQ):
        v = self.d.get(k)
        if v is None:
            if default is _REQ:
                raise self._bad(k, "ありません")
            return default
        if v not in options:
            raise self._bad(k, " %s のどれでもありません" % " / ".join(str(o) for o in options))
        return v

    def flag(self, k, default=False):
        v = self.d.get(k, default)
        if not isinstance(v, bool):
            raise self._bad(k, " true か false ではありません")
        return v


def normalize(raw, kind):
    """ファイルの中身（dict）を描くときの形にする。"""
    land = raw.get("land", False)
    if not isinstance(land, bool):
        raise LayoutError("land が true か false ではありません")
    W, H = screen(land)
    lay = {"kind": kind, "land": land, "band": None}
    if raw.get("band") is not None:
        p = _Part(raw, "band")
        lay["band"] = {"x": p.num("x"), "y": p.num("y"), "w": p.num("w", lo=1), "h": p.num("h", lo=1),
                       "color": p.color("color", 0xFFFFFF), "line": p.color("line", 0x000000)}
    if kind == "analog":
        p = _Part(raw, "dial")
        nums = p.choice("numerals", ("all", "quarter", "none"), "all")
        lay["dial"] = {"x": p.num("x"), "y": p.num("y"), "r": p.num("r", lo=20, hi=1000),
                       "numerals": None if nums == "none" else nums,
                       "color": p.color("color", 0x000000), "fan": p.color("fan", 0xAAAAAA)}
    elif kind == "digital":
        p = _Part(raw, "hour")
        lay["hour"] = {"x": p.num("x"), "y": p.num("y"), "h": p.num("h", lo=20, hi=1000), "align": p.align(),
                       "color": p.color("color", 0x000000)}
        p = _Part(raw, "ruler")
        lay["ruler"] = {"x": p.num("x"), "y": p.num("y"), "w": p.num("w", lo=60), "h": p.num("h", lo=8),
                        "color": p.color("color", 0x000000), "fill": p.color("fill", 0xAAAAAA)}
    else:
        p = _Part(raw, "words")
        lay["words"] = {"x": p.num("x"), "y": p.num("y"), "w": p.num("w", lo=40), "h": p.num("h", lo=24),
                        "align": p.align(), "size": p.num("size", 72, lo=24, hi=400),
                        "color": p.color("color", 0x000000), "lines": p.choice("lines", (1, 2), 2)}

    p = _Part(raw, "date", False)
    style = p.choice("style", ("2lines", "1line", "window", "none"), "none" if not p.d else _REQ)
    if style == "window" and kind != "analog":
        raise LayoutError("date の style \"window\" はアナログの配置でだけ使えます")
    date = {"style": style, "color": p.color("color", 0x000000)}
    if style in ("2lines", "1line"):
        date["x"] = p.num("x")
        date["y"] = p.num("y")
        date["align"] = p.align()
        date["size"] = p.num("size", 72 if style == "2lines" else 24, lo=9, hi=400)
    lay["date"] = date

    p = _Part(raw, "weather", False)
    wx = {"size": p.num("size", 24, lo=24, hi=400), "color": p.color("color", 0x000000)}
    if "x" in p.d or "y" in p.d:
        wx["at"] = "xy"
        wx["x"] = p.num("x")
        wx["y"] = p.num("y")
        wx["align"] = p.align()
        wx["lines"] = p.choice("lines", (1, 2), 1)
    else:
        at = p.choice("at", ("below", "above", "notes", "none"), "notes")
        if at in ("below", "above") and style not in ("2lines", "1line"):
            raise LayoutError("weather の at \"%s\" は、日付を出す配置（style が 2lines か 1line）でだけ使えます" % at)
        wx["at"] = at
    lay["weather"] = wx

    p = _Part(raw, "battery", False)
    size = p.num("size", 24, lo=24, hi=400)
    lay["battery"] = {"x": p.num("x", W - 20), "bottom": p.num("bottom", H - 16), "align": p.align(default="r"),
                      "size": size, "max_size": max(size, p.num("max_size", 72, lo=24, hi=400)),
                      "short": p.flag("short"), "color": p.color("color", 0x000000)}
    return lay


# ---------------------------------------------------------------- 設定の配置を決める


def resolve(cfg, log=None):
    """設定の配置（cfg["layout"]）が置いてあるか確かめる。変えたら True。

    ファイルが無いか空なら内蔵の配置を書き出し、選んでいる配置が無ければ同じ表示の最初の配置にする。
    ファイルが壊れていたら LayoutError（設定は変えない）。中身が正しいかは load で分かる。
    """
    lid = cfg.get("layout") or ""
    _read()  # 壊れていれば LayoutError
    ensure(log)
    if lid in ids():
        return False
    want = kind_of(lid) or "analog"
    cands = ids(want) or ids()
    if not cands:
        raise LayoutError("%s に配置がありません" % _shown(PATH))
    if log:
        log("layout %s not found, use %s" % (lid, cands[0]))
    cfg["layout"] = cands[0]
    return True
