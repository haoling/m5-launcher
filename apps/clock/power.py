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


def _unbcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


def chip_time():
    """RTC チップの時計（UTC の秒）。読めないか、止まって壊れた値なら None。"""
    b = _bus().readfrom_mem(RTC_ADDR, 0x02, 7)
    try:
        sec = _unbcd(b[0] & 0x7F)
        mi = _unbcd(b[1] & 0x7F)
        hh = _unbcd(b[2] & 0x3F)
        dd = _unbcd(b[3] & 0x3F)
        mo = _unbcd(b[5] & 0x1F)
        yy = _unbcd(b[6]) + (1900 if b[5] & 0x80 else 2000)
        return time.mktime((yy, mo, dd, hh, mi, sec, 0, 0))
    except (ValueError, OverflowError):
        return None


def set_chip_time(utc):
    """RTC チップの時計を utc（UTC の秒）に合わせる（M5Unified の setDateTime と同じ書き方）。"""
    t = time.gmtime(utc)
    wd = (t[6] + 1) % 7  # BM8563 の曜日は日曜が 0（time.gmtime は月曜が 0）
    data = bytes((_bcd(t[5]), _bcd(t[4]), _bcd(t[3]), _bcd(t[2]), wd, _bcd(t[1]), _bcd(t[0] % 100)))
    _bus().writeto_mem(RTC_ADDR, 0x02, data)


def arm_alarm(utc):
    """utc（time.time() と同じ基準の秒）の「時:分」にアラームを仕掛ける。秒は 0 のとき鳴る。

    日・曜日は見ないので、24 時間以内の時刻にだけ使うこと。アラームは RTC チップ自身の時計で
    鳴るので、チップの時計が本体の時計とずれていたら合わせ直す。書いた値は読み返して確かめ、
    違っていたら例外にする（呼んだ側は ESP32 のタイマーで眠る）。
    """
    t = time.gmtime(utc)
    i2c = _bus()
    now = time.time()
    chip = chip_time()
    if chip is None or abs(chip - now) > 2:
        log("rtc chip time %s differs from system %d, set" % (chip, now))
        set_chip_time(now)
    i2c.writeto_mem(RTC_ADDR, 0x0E, b"\x03")  # タイマーを止める
    i2c.writeto_mem(RTC_ADDR, 0x01, b"\x00")  # 割り込みを止め、鳴った印（AF・TF）を消す
    # 分・時を比べ、日・曜日は比べない（最上位ビットが 1 だと比べない）
    want = bytes((_bcd(t[4]), _bcd(t[3]), 0x80, 0x80))
    i2c.writeto_mem(RTC_ADDR, 0x09, want)
    i2c.writeto_mem(RTC_ADDR, 0x01, b"\x02")  # アラームの割り込みを有効にする
    got = i2c.readfrom_mem(RTC_ADDR, 0x09, 4)
    ctl = i2c.readfrom_mem(RTC_ADDR, 0x01, 1)[0]
    if bytes(got) != want or (ctl & 0x0B) != 0x02:
        raise OSError("rtc alarm readback %s ctl %02x" % (bytes(got), ctl))
    remember(utc)
    log("alarm at %02d:%02d UTC (chip %s)" % (t[3], t[4], chip_time()))


LOG_PATH = "/sd/clock_log.txt"
LOG_MAX = 16 * 1024


def grove_on():
    """Grove ログ（launcher/grovelog.py）で print を外へ送っているなら True。"""
    try:
        from launcher import grovelog

        return grovelog.started()
    except Exception:  # noqa: BLE001
        return False


def log(msg):
    """ログを 1 行出す。

    Grove ログがオンなら print だけ（Grove へ流れる）。オフなら /sd/clock_log.txt にも書き足す
    （電池で動いているときの様子を後から見るため。大きくなったら古い半分を捨てる）。
    """
    print("clock:", msg)
    if grove_on():
        return
    try:
        t = time.gmtime()
        line = "%04d-%02d-%02d %02d:%02d:%02d UTC %s\n" % (t[0], t[1], t[2], t[3], t[4], t[5], msg)
        import os

        try:
            size = os.stat(LOG_PATH)[6]
        except OSError:
            size = 0
        if size > LOG_MAX:
            with open(LOG_PATH) as f:
                old = f.read()
            with open(LOG_PATH, "w") as f:
                f.write(old[len(old) // 2:])
        with open(LOG_PATH, "a") as f:
            f.write(line)
    except Exception:  # noqa: BLE001
        pass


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
    log("deep sleep %d ms (fallback)" % ms)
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


_wdt = None
WDT_MS = 120000


def start_watchdog():
    """固まったら本体をリセットする（電池で固まったまま電池を使い切らないように）。

    ESP32 のウォッチドッグは一度始めると止められないので、待つところでは feed() を呼ぶこと。
    """
    global _wdt
    if _wdt is None:
        try:
            _wdt = machine.WDT(timeout=WDT_MS)
        except Exception as e:  # noqa: BLE001
            log("watchdog: %r" % e)


def feed():
    if _wdt is not None:
        _wdt.feed()


def watchdog_resets(add):
    """ウォッチドッグのリセットが続いた回数。add なら 1 足し、そうでなければ 0 に戻す。"""
    nvs = esp32.NVS(_NVS_NS)
    try:
        n = nvs.get_i32("wdt") if add else 0
    except OSError:
        n = 0
    n = n + 1 if add else 0
    nvs.set_i32("wdt", n)
    nvs.commit()
    return n


def reset_by_watchdog():
    try:
        return machine.reset_cause() == machine.WDT_RESET
    except Exception:  # noqa: BLE001
        return False


def hold_power():
    """電源保持ピン（GPIO2）を上げて、電源を保つ。

    RTC のアラームで電源が入ったときは、RTC の INT が電源を保っている。RTC の印を消すと
    INT が戻るので、その前に自分で電源を保っておく。
    """
    machine.Pin(POWER_HOLD_PIN, machine.Pin.OUT, value=1)


def _read_alarm_flag():
    """RTC の「アラームが鳴った」印を読む。鳴っていたら True、鳴っていなければ False。

    印を読めるのは、ファームの起動処理とランチャーが RTC の割り込みの設定を消さないときだけ
    （firmware/paper-boot.sh、launcher の M5.begin）。そうでなければ、仕掛けたときに有効にした
    割り込み（AIE）も消えているので、None を返す（古いファームでは分からない）。
    """
    try:
        v = _bus().readfrom_mem(RTC_ADDR, 0x01, 1)[0]
        # 印はここでは消さない。立っている間は RTC の INT が下がったままで、それが電源を
        # 保っている。消すのは描き終えて次のアラームを仕掛けるとき（arm_alarm）か、
        # ランチャーへ戻るとき（disarm_alarm）
    except Exception as e:  # noqa: BLE001
        log("rtc flag: %r" % e)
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
        log("woke by " + ("alarm" if fired else "button / USB"))
        return fired
    log("woke (rtc flag unknown, old firmware?)")
    try:
        alarm = esp32.NVS(_NVS_NS).get_i32("alarm")
    except OSError:
        return False
    return -30 <= time.time() - alarm < 90


def power_off():
    """電源を切る。切れたら戻らない。USB 給電中で切れなければ False を返す。"""
    log("power off")
    pin = machine.Pin(POWER_HOLD_PIN, machine.Pin.OUT)
    pin.value(0)
    time.sleep_ms(1000)
    # ここに来たら USB 給電中。後で USB を抜いても動き続けるよう、ピンを戻しておく
    pin.value(1)
    return False
