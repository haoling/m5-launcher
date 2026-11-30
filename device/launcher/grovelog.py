# m5-launcher: Grove（Port A）へログを流す（送る側）
#
# Grove ケーブルでつないだもう 1 台の端末で「Grove ログ」アプリ（apps/grovelog）を
# 起動しておくと、こちらのログがそちらの画面に流れる。
#
# 使い方:
#   - 送るかどうかは本体ごとの設定（オン / オフ）で決まる。本体情報アプリの「Grove ログ」の
#     ページで切り替える（本体の NVS に残るので、microSD を替えても変わらない）。
#   - オンなら、ランチャーが起動時に start() する。print() の出力も、アプリが落ちたときの
#     エラーもそのまま流れる。
#   - アプリからも使える:
#         from launcher import grovelog
#         grovelog.start()           # まだなら始める（何度呼んでもよい）
#         grovelog.log("x =", x)     # print と同じ書き方。画面（USB）と Grove の両方に出る
#   - オフのときは、start() は何もせず False を返し、log() は print() と同じ（Grove には
#     何も出ない。Port A にも 5V にも触らない）。アプリからオンにはできない。
#
# 線（Grove ケーブルは 4 本ともまっすぐつなぐ）:
#   黄（SDA）: こちらの送信 → 受ける側の受信
#   白（SCL）: 使わない（受ける側は何も出さない）
#   赤（5V）:  両方とも 5V を出さない（start() で止める）。片方の 5V がもう片方へ流れ込まないように
#   黒（GND）: そのまま
# Port A は I2C の口なので、ログを流している間は Port A に I2C の部品をつなげない。
#
# 電源を切る直前のログも落ちないよう、1 回書くたびに送り終わるまで待つ
# （115200bps で 100 文字およそ 9ms）。

import io
import machine
import os

BAUD = 115200
UART_ID = 1
# Port A の (黄 = SDA, 白 = SCL) の GPIO（M5Stack の資料どおり）。受ける側（apps/grovelog）も同じ表を使う
PINS = {"core2": (32, 33), "paper": (25, 32)}

_NVS_NS = "m5launcher"
_NVS_KEY = "grove_log"

_uart = None
_dupterm = False


def enabled():
    """本体の設定で、Grove へのログ送信がオンなら True。"""
    import esp32

    try:
        return esp32.NVS(_NVS_NS).get_i32(_NVS_KEY) == 1
    except OSError:
        return False


def set_enabled(on):
    """本体の設定を切り替える（本体情報アプリが使う）。オフにしたら、今の送信もやめる。"""
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    nvs.set_i32(_NVS_KEY, 1 if on else 0)
    nvs.commit()
    if not on:
        stop()


def device():
    import M5

    b = M5.getBoard()
    if b == M5.BOARD.M5StackCore2:
        return "core2"
    if b == M5.BOARD.M5Paper:
        return "paper"
    return "unknown"


def ext_power_off():
    """Grove（と M-Bus）の 5V を出さないようにする。止められなければ False。"""
    import M5

    try:
        M5.Power.setExtOutput(False)
        return True
    except Exception as e:  # noqa: BLE001
        print("grovelog: ext power:", e)
        return False


class _Out(io.IOBase):
    """os.dupterm に渡す出力だけの口。Grove からの入力は REPL に渡さない。"""

    def __init__(self, uart):
        self._u = uart

    def write(self, buf):
        self._u.write(buf)
        _wait(self._u)
        return len(buf)

    def readinto(self, buf):
        return None

    def ioctl(self, req, arg):
        if req == 3:  # MP_STREAM_POLL: いつでも書ける、読むものは無い
            return arg & 0x0004
        return 0


def _wait(u):
    try:
        u.flush()  # 送り終わるまで待つ
    except Exception:  # noqa: BLE001  flush の無い版
        pass


def start(dupterm=True, baud=BAUD):
    """Grove へのログを始める。dupterm=True なら print() の出力もすべて流す。

    本体の設定がオフか、使えない端末なら何もせず False を返す
    （そのときも log() は print() として動く）。
    """
    global _uart, _dupterm
    if not enabled():
        return False
    if _uart is None:
        pins = PINS.get(device())
        if pins is None:
            return False
        ext_power_off()
        yellow, white = pins
        # rx は必ず指定する（省略すると既定のピンになり、機種によってはフラッシュの線とぶつかる）
        _uart = machine.UART(UART_ID, baudrate=baud, tx=yellow, rx=white)
    if dupterm and not _dupterm:
        try:
            prev = os.dupterm(_Out(_uart))
            if prev is not None:
                # 先に誰かが使っていたら返して、log() だけで送る
                os.dupterm(prev)
            else:
                _dupterm = True
        except Exception as e:  # noqa: BLE001  dupterm の無いファーム
            print("grovelog: dupterm:", e)
    return True


def started():
    return _uart is not None


def log(*args):
    """print() と同じ書き方で 1 行出す。start() していれば Grove にも出る。"""
    text = " ".join(str(a) for a in args)
    print(text)  # dupterm 中ならこれで Grove にも出る
    if _uart is not None and not _dupterm:
        _uart.write(text + "\r\n")
        _wait(_uart)


def stop():
    """Grove へのログをやめる（5V は止めたまま）。"""
    global _uart, _dupterm
    if _dupterm:
        try:
            os.dupterm(None)
        except Exception:  # noqa: BLE001
            pass
        _dupterm = False
    if _uart is not None:
        try:
            _uart.deinit()
        except Exception:  # noqa: BLE001
            pass
        _uart = None
