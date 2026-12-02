# 時計: 設定（/sd/config/clock.json）と時刻の小物
#
#   {
#     "layout": "center",        配置（face.LAYOUTS の id。表示（アナログ・デジタル・言葉）も決まる）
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
    tmp = PATH + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    # .tmp に書いてから置き換える（書いている途中で電源が切れても、前の設定が残るように）。
    # 置き換えに失敗しても（microSD の調子で ENOENT になったことがある）アプリは落とさない。
    # 先に消すと、置き換えに失敗したとき設定が無くなるので、消すのは置き換えに失敗してから
    for i in range(3):
        try:
            os.rename(tmp, PATH)  # MicroPython の FAT は、あれば上書きする
            return
        except OSError as e:
            print("clock: save: rename", i, e)
        try:
            os.remove(PATH)  # 上書きできない環境のため
        except OSError:
            pass
        time.sleep_ms(200)
    # どうしても置き換えられなければ、直接書く
    with open(PATH, "w") as f:
        f.write(text)
    try:
        os.remove(tmp)
    except OSError:
        pass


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


def image_name(path):
    return path.rsplit("/", 1)[-1] if path else "なし"
