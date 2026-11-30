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
#   黄（SDA）: こちらの送信 → 受ける側の受信。115200bps・8N1 を反転して送る（何も送っていない
#              間は 0V）。反転しないと黄の線が 3.3V のままになり、M5Paper では基板の中を通って
#              Port A の 5V の線に 3V ほど回り込む（実機で測った）
#   白（SCL）: 使わない（どちらも 0V 側に寄せるだけで、何も出さない）
#   赤（5V）:  両方とも 5V を出さない。片方の 5V がもう片方へ流れ込まないように
#   黒（GND）: そのまま
# Port A は I2C の口なので、ログを流している間は Port A に I2C の部品をつなげない。
#
# 5V を止める: UIFlow2 のファームは起動の最初に、NVS の "uiflow" / "power_mode" に従って
# Grove の 5V を出す（既定は出す）。送信をオンにしたら、この設定を「出さない」（bus_in）にして
# おき、ランチャーの M5.begin() にも output_power=False を渡す。これで起動した直後から 5V が
# 出ない。オフにしたら元の設定に戻す（元の値は "m5launcher" / "grove_pm" に取っておく）。
#
# 送り方: print() の中では UART の送り箱（4KB）に入れるだけで、送り終わるのを待たない。
# 前は 1 回書くたびに送り終わるまで待っていたが、M5Paper で、送信をオンにしていると画面の
# 書き込み中（startWrite〜endWrite）の print で固まった（オフなら固まらない。実機で確かめた）。
# そのため、print の中でする仕事はできるだけ少なくしている。
# 電源を切る・再起動する直前には flush() を呼んで、送り箱に残った分を送り切る
# （ランチャーと、電源を切るアプリが呼ぶ）。

import io
import machine
import os
from time import ticks_diff, ticks_ms

BAUD = 115200
UART_ID = 1
# Port A の (黄 = SDA, 白 = SCL) の GPIO（M5Stack の資料どおり）。受ける側（apps/grovelog）も同じ表を使う
PINS = {"core2": (32, 33), "paper": (25, 32)}

_NVS_NS = "m5launcher"
_NVS_KEY = "grove_log"
_NVS_PREV = "grove_pm"  # 送信をオンにする前の UIFlow2 の power_mode（無かったら ""）

_uart = None
_dupterm = False
_last = 0  # 最後に送り箱へ入れた時刻（ticks_ms）

# しばらく送っていなかった後は、先に読み捨てのバイト（0xFF）を 2 つ送る。実機では、間が空いた
# 後に送り始めた直後の数文字が化けやすかった（受ける側が雑音で文字の区切りを見失うとみられる）。
# 0xFF は始まりの 1 ビットの後が全部「休み」と同じなので、受ける側はここで区切りを取り直せる。
# 受ける側（apps/grovelog）は 0xFF を捨てる
IDLE_MS = 20
PREAMBLE = b"\xff\xff"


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
    if on:
        _hold_bus_off()
    else:
        stop()
        _restore_bus()


def _hold_bus_off():
    """UIFlow2 の電源の設定を「Grove に 5V を出さない」にする（起動の最初から出さないため）。"""
    import esp32

    mine = esp32.NVS(_NVS_NS)
    try:
        mine.get_str(_NVS_PREV)
        return  # もう止めてある
    except OSError:
        pass
    except Exception as e:  # noqa: BLE001  get_str の無いファーム
        print("grovelog: power_mode:", e)
        return
    ui = esp32.NVS("uiflow")
    try:
        prev = ui.get_str("power_mode")
    except OSError:
        prev = ""
    try:
        mine.set_str(_NVS_PREV, prev)
        mine.commit()
        # USB 側の設定はそのままにして、Grove（bus）側だけ「出さない」にする
        ui.set_str("power_mode", "usb_out_bus_in" if prev.startswith("usb_out") else "usb_in_bus_in")
        ui.commit()
    except Exception as e:  # noqa: BLE001  set_str の無いファーム
        print("grovelog: power_mode:", e)


def _restore_bus():
    """_hold_bus_off() の前の電源の設定に戻す。"""
    import esp32

    mine = esp32.NVS(_NVS_NS)
    try:
        prev = mine.get_str(_NVS_PREV)
    except Exception:  # noqa: BLE001  止めていない（か get_str の無いファーム）
        return
    ui = esp32.NVS("uiflow")
    try:
        if prev:
            ui.set_str("power_mode", prev)
        else:
            ui.erase_key("power_mode")
        ui.commit()
        mine.erase_key(_NVS_PREV)
        mine.commit()
    except Exception as e:  # noqa: BLE001
        print("grovelog: power_mode:", e)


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
        global _last
        # print の中で呼ばれる。送り箱に入れるだけで、待たない（import もしない）
        now = ticks_ms()
        if ticks_diff(now, _last) > IDLE_MS:
            self._u.write(PREAMBLE)
        self._u.write(buf)
        _last = now
        return len(buf)

    def readinto(self, buf):
        return None

    def ioctl(self, req, arg):
        if req == 3:  # MP_STREAM_POLL: いつでも書ける、読むものは無い
            return arg & 0x0004
        return 0


def _send(u, data):
    """送り箱に入れる（待たない）。間が空いていたら先に読み捨てのバイトを入れる。"""
    global _last
    now = ticks_ms()
    if ticks_diff(now, _last) > IDLE_MS:
        u.write(PREAMBLE)
    u.write(data)
    _last = now


def flush():
    """送り箱に残っている分を送り切るまで待つ。電源を切る・再起動する直前に呼ぶ。

    始めていなければ何もしない。画面の書き込み中には呼ばないこと。
    """
    if _uart is None:
        return
    try:
        _uart.flush()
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
        _hold_bus_off()  # 前の版でオンにしたままの本体のため（済んでいれば何もしない）
        yellow, white = pins
        # rx は必ず指定する（省略すると既定のピンになり、機種によってはフラッシュの線とぶつかる）。
        # 送信は反転して、何も送っていない間の黄の線を 0V にする
        # txbuf: print の中で待たないよう、送り箱を大きめに取る
        _uart = machine.UART(
            UART_ID, baudrate=baud, tx=yellow, rx=white, invert=machine.UART.INV_TX, txbuf=4096
        )
        # 受信（白）は使わない。UART が掛けた 3.3V への引き上げをやめ、0V 側に寄せる
        machine.Pin(white, pull=machine.Pin.PULL_DOWN)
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
        _send(_uart, text + "\r\n")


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
