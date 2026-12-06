# 時計: 設定（/sd/config/clock.json）と時刻の小物
#
#   {
#     "layout": "center",        配置（/sd/config/clock_layouts.json の id。表示（アナログ・デジタル・言葉）も決まる。layouts.py）
#     "layouts": {...},          表示ごとに最後に選んだ配置（表示を切り替えたとき用）
#     "background": "",          背景画像のパス（"" なら無し）。ふつうは /sd/clock/ の画像
#     "plate": true,             時計と日付の下に白い板を敷く（背景画像の上でも読みやすく）
#     "interval": 5,             電池のときの更新の間隔（分）
#     "battery": true,           電池の残量を出す（true）・減るほど大きく出す（"grow"）・出さない（false）
#     "words_font": "builtin",   言葉の字体（"builtin" 内蔵、それ以外は fonts/fonts.json の id）
#     "words_color": "black",    言葉の文字の色（"black" 黒 / "white" 白抜き）
#     "refresh": "soft",         書き換え。"soft" 点滅を減らす（毎時 0 分だけ全体を点滅）/ "full" 毎回点滅
#     "weather": true            今日の天気をスマホ（Gadgetbridge）経由で取ってきて出す（weather.py）
#   }
#
# 時差はアプリ同期・本体情報と同じく /sd/config/launcher.json の "utc_offset"（時間）を使う。

import json
import os
import time

PATH = "/sd/config/clock.json"
IMAGE_DIR = "/sd/clock"


def make_image_dir():
    """背景画像のフォルダ（/sd/clock）が無ければ作る。"""
    try:
        os.stat(IMAGE_DIR)
    except OSError:
        try:
            os.mkdir(IMAGE_DIR)
        except OSError as e:
            print("clock: mkdir", IMAGE_DIR, e)
INTERVALS = (5, 10, 15, 30, 1)  # 1 分はデバッグ用（電池の減りが速い）
DEFAULTS = {"layout": "center", "background": "", "plate": True, "interval": 5, "battery": True, "refresh": "soft"}
WEEKDAYS = ("月", "火", "水", "木", "金", "土", "日")  # time.gmtime の曜日（0 が月曜）


def load():
    conf = dict(DEFAULTS)
    try:
        with open(PATH) as f:
            data = json.load(f)
        if isinstance(data, dict):
            conf.update(data)
    except (OSError, ValueError):
        pass
    if conf.get("interval") not in INTERVALS:
        conf["interval"] = 5
    return conf


def save(conf):
    try:
        os.mkdir("/sd/config")
    except OSError:
        pass
    # MicroPython の dict は順番を保たないので、決まった順に書く
    keys = [k for k in DEFAULTS] + sorted(k for k in conf if k not in DEFAULTS)
    text = "{\n" + ",\n".join("  %s: %s" % (json.dumps(k), json.dumps(conf[k])) for k in keys) + "\n}\n"
    with open(PATH + ".tmp", "w") as f:
        f.write(text)
    try:
        os.remove(PATH)
    except OSError:
        pass
    os.rename(PATH + ".tmp", PATH)


def utc_offset():
    """UTC からの時差（秒）。/sd/config/launcher.json の "utc_offset"（時間）。省略時は日本の 9。"""
    try:
        with open("/sd/config/launcher.json") as f:
            return int(float(json.load(f).get("utc_offset", 9)) * 3600)
    except (OSError, ValueError, TypeError, AttributeError):
        return 9 * 3600


def clock_ok():
    """本体の時計が合わせてあれば True（RTC が初期状態なら 2000 年あたりになる）。"""
    return time.gmtime()[0] >= 2024


def local(utc, offset=None):
    """UTC の秒を、その土地の (年, 月, 日, 時, 分, 秒, 曜日, 年の何日目) にする。"""
    return time.gmtime(utc + (utc_offset() if offset is None else offset))


def images():
    """背景に使える画像（/sd/clock/ の JPEG・PNG・BMP）のパスの一覧。"""
    try:
        names = os.listdir(IMAGE_DIR)
    except OSError:
        return []
    result = []
    for name in sorted(names):
        low = name.lower()
        if name.startswith(".") or not any(low.endswith(e) for e in (".jpg", ".jpeg", ".png", ".bmp")):
            continue
        result.append(IMAGE_DIR + "/" + name)
    return result


def read_file(path, log=None):
    """ファイルの中身を bytearray で読む。読めなければ OSError。

    f.read() は大きさを知らないまま少しずつ読み、そのたびに入れ物を伸ばし直すので、
    数百 KB だととても遅い（メモリも細切れになる）。大きさを調べて、一度に読む。
    （gc.collect() はしない。メモリが多いと 1 回 1 秒ほどかかる。背景画像はここで読まない（main.py））
    log を渡すと、手順ごとにかかった時間を出す。
    """
    import time

    t0 = time.ticks_ms()
    size = os.stat(path)[6]
    t1 = time.ticks_ms()
    buf = bytearray(size)
    t2 = time.ticks_ms()
    with open(path, "rb") as f:
        n = f.readinto(buf)
    if n is not None and n < size:
        buf = buf[:n]
    if log:
        t3 = time.ticks_ms()
        log("read %s: %d bytes (stat %d ms, alloc %d ms, read %d ms)"
            % (path, len(buf), time.ticks_diff(t1, t0), time.ticks_diff(t2, t1), time.ticks_diff(t3, t2)))
    return buf


def image_fast(path):
    """背景が無いか、速く描ける形式（BMP）なら True。

    JPEG・PNG は描くたびに展開するので遅い（部分だけ書き換えるときも、前の絵と今の絵の 2 回、
    画像を展開し直す）。BMP（8 ビットのグレー）は展開しないので速い。
    """
    return not path or path.lower().endswith(".bmp")


def image_name(path):
    return path.rsplit("/", 1)[-1] if path else "なし"
