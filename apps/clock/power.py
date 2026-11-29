# 時計: RTC（BM8563）のアラームと電源
#
# M5Paper は、電源保持ピン（GPIO2）を下げると電池からの電源が切れる。RTC のアラームが
# 鳴ると（INT が下がると）、ESP32 を通さずに電源が入る。そこで「描く → 次の更新時刻に
# アラームを仕掛ける → 電源を切る」を繰り返す。電源が切れている間も、電子ペーパーには
# 最後の画面が残る。
#
# USB をつないでいると電源は切れない（ピンを下げても動き続ける）。そのときは起きたまま
# 1 分ごとに描き直す（main.py）。
#
# RTC は UTC で持つ（アプリ同期と同じ。UIFlow2 は M5.begin() で RTC から本体の時計を
# 合わせ、machine.RTC().datetime() で合わせると RTC にも書き込む）。M5 モジュールには
# アラームを仕掛ける関数が無いので、I2C で BM8563 のレジスタを直接書く。
# M5.Power.timerSleep() は使わない。USB 給電中は戻ってこなくなる（launcher/ui_paper.py の
# _shutdown を参照）。

import time

import esp32
import machine

POWER_HOLD_PIN = 2
I2C_PORT = 1  # UIFlow2 は本体内部の I2C（SDA 21 / SCL 22）を 1 番に置く
I2C_SDA = 21
I2C_SCL = 22
RTC_ADDR = 0x51

_NVS_NS = "m5clock"
_i2c = None


def _bus():
    global _i2c
    if _i2c is None:
        _i2c = machine.I2C(I2C_PORT, scl=machine.Pin(I2C_SCL), sda=machine.Pin(I2C_SDA), freq=100000)
    return _i2c


def _bcd(n):
    return ((n // 10) << 4) | (n % 10)


def arm_alarm(utc):
    """utc（time.time() と同じ基準の秒）の「時:分」にアラームを仕掛ける。秒は 0 のとき鳴る。

    日・曜日は見ないので、24 時間以内の時刻にだけ使うこと。
    """
    t = time.gmtime(utc)
    i2c = _bus()
    i2c.writeto_mem(RTC_ADDR, 0x0E, b"\x03")  # タイマーを止める
    i2c.writeto_mem(RTC_ADDR, 0x01, b"\x00")  # 割り込みを止め、鳴った印（AF・TF）を消す
    # 分・時を比べ、日・曜日は比べない（最上位ビットが 1 だと比べない）
    i2c.writeto_mem(RTC_ADDR, 0x09, bytes((_bcd(t[4]), _bcd(t[3]), 0x80, 0x80)))
    i2c.writeto_mem(RTC_ADDR, 0x01, b"\x02")  # アラームの割り込みを有効にする
    remember(utc)
    print("clock: alarm at %02d:%02d UTC" % (t[3], t[4]))


def remember(utc):
    """次に起きる予定の時刻を残す（起きたとき、予定どおりかを woke_by_alarm で見る）。"""
    nvs = esp32.NVS(_NVS_NS)
    nvs.set_i32("alarm", int(utc))
    nvs.commit()


def save_frame(start, end, usb, notes):
    """今描いた絵（時間の範囲・USB 給電中か・電池などの行）を残す。次に起きたとき、同じ絵を
    描き直してから変わったところだけ書き換えるため。"""
    import json

    nvs = esp32.NVS(_NVS_NS)
    nvs.set_blob("frame", json.dumps([start, end, 1 if usb else 0, notes]).encode())
    nvs.commit()


def last_frame():
    """save_frame で残した (始まり, 終わり, USB 給電中か, 電池などの行)。無ければ None。"""
    import json

    buf = bytearray(512)
    try:
        n = esp32.NVS(_NVS_NS).get_blob("frame", buf)
        s, e, u, notes = json.loads(buf[:n].decode())
        return int(s), int(e), bool(u), list(notes)
    except (OSError, ValueError, TypeError):
        return None


def deep_sleep_until(utc):
    """RTC のアラームを仕掛けられなかったときの代わり。ESP32 のタイマーで眠る。

    電源を切るより電気を食うが、時計は止まらない。ダイヤルを押しても起きる。
    """
    remember(utc)
    ms = max(1000, (utc - time.time()) * 1000)
    esp32.wake_on_ext0(pin=machine.Pin(38, machine.Pin.IN), level=esp32.WAKEUP_ALL_LOW)
    machine.deepsleep(int(ms))


def disarm_alarm():
    try:
        _bus().writeto_mem(RTC_ADDR, 0x01, b"\x00")
    except Exception as e:  # noqa: BLE001
        print("clock: disarm:", e)
    try:
        nvs = esp32.NVS(_NVS_NS)
        nvs.erase_key("alarm")
        nvs.commit()
    except OSError:
        pass


def _read_alarm_flag():
    """RTC の「アラームが鳴った」印を読んで消す。鳴っていたら True、鳴っていなければ False。

    印を読めるのは、ファームの起動処理とランチャーが RTC の割り込みの設定を消さないときだけ
    （firmware/paper-boot.sh、launcher の M5.begin）。そうでなければ、仕掛けたときに有効にした
    割り込み（AIE）も消えているので、None を返す（古いファームでは分からない）。
    """
    try:
        i2c = _bus()
        v = i2c.readfrom_mem(RTC_ADDR, 0x01, 1)[0]
        # 鳴った印が立ったままだと INT が下がったままで、電源を切れない。読んだらすぐ消す
        # （仕掛け直すときは arm_alarm がもう一度有効にする）
        i2c.writeto_mem(RTC_ADDR, 0x01, b"\x00")
    except Exception as e:  # noqa: BLE001
        print("clock: rtc flag:", e)
        return None
    if not v & 0x02:
        return None  # 割り込みの設定ごと消されている（古いファーム）
    return bool(v & 0x08)


def woke_by_alarm():
    """アラームで電源が入ったなら True（ダイヤルや USB で入れたなら False）。

    RTC の「鳴った」印で決める。古いファームで印が消されているときは、仕掛けた時刻と今の時刻を
    比べて推し量る（電源ボタンで入れたのが偶然その近くだと間違える）。
    """
    fired = _read_alarm_flag()
    if fired is not None:
        print("clock: woke by", "alarm" if fired else "button / USB")
        return fired
    try:
        alarm = esp32.NVS(_NVS_NS).get_i32("alarm")
    except OSError:
        return False
    return -30 <= time.time() - alarm < 90


def power_off():
    """電源を切る。切れたら戻らない。USB 給電中で切れなければ False を返す。"""
    pin = machine.Pin(POWER_HOLD_PIN, machine.Pin.OUT)
    pin.value(0)
    time.sleep_ms(1000)
    # ここに来たら USB 給電中。後で USB を抜いても動き続けるよう、ピンを戻しておく
    pin.value(1)
    return False
