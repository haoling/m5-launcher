# m5-launcher: 操作を待つ間に眠る（M5Paper）
#
# パズルなどは「M5.update() で読む → 何も無ければ time.sleep_ms(20)」を繰り返して操作を待つ。
# sleep_ms の間も ESP32 は起きたまま（240MHz）なので、考えている間も電池が減る。
# そこで sleep_ms の代わりに nap() を呼ぶと、しばらく触られていなければ light sleep で眠る。
#
# - 起きるきっかけは、タッチ（GT911 の INT = GPIO36 が L になる。M5Paper は触っていないと H）と
#   タイマー（TIMER_MS）。light sleep 中はダイヤルでは起きられない（ext0 は 1 本しか使えず、
#   ext1 は「全部 L」か「どれか H」しか選べない）ので、ダイヤルはタイマーで起きたときに読む。
#   TIMER_MS より短く押して離すと取りこぼす
# - INT かダイヤルが L の間（触っている・押している間）と、それが終わってから IDLE_MS の間は
#   眠らずに time.sleep_ms(ms) で待つ。前の nap() から間があいたとき（アプリが操作に応えて
#   描き直していた）も、操作があったものとして扱う
# - Core2 では time.sleep_ms(ms) と同じ
#
# apps/sleepprobe（light sleep 試験）で、眠った後もタッチ・ダイヤル・画面・microSD が使えること、
# 触ってからタッチが読めるまで約 20ms で起きることを確かめた。
# 眠っている間は USB シリアルの受け取りも止まるので、mpremote で止めにくいことがある
# （つながらなければ何度か試すか、画面を触りながら試す）。

import time

import machine

from . import core

IDLE_MS = 10000  # 最後に触った・押したときから、これだけたったら眠る（0.3 秒だと反応が悪く感じた）
BUSY_MS = 50  # 前の nap() からこれより長くあいたら、アプリが何かしていた（操作に応えていた）とみなす
TIMER_MS = 100  # 眠ったまま、ダイヤルを読みに起きる間隔

_PIN_INT = 36
_DIAL = (37, 38, 39)

_pins = None  # None: まだ調べていない / False: 眠らない（Core2）/ [INT, 上, 押し込み, 下]
_last = time.ticks_ms()
_prev = _last  # 前の nap() から戻った時刻
_esp32 = None


def nap(ms=20):
    """操作を待つ間に呼ぶ。time.sleep_ms(ms) の代わり（しばらく触られていなければ眠る）。"""
    global _pins, _last, _prev, _esp32
    if _pins is None:
        _pins = [machine.Pin(n, machine.Pin.IN) for n in (_PIN_INT,) + _DIAL] if core.device() == "paper" else False
    if not _pins:
        time.sleep_ms(ms)
        return
    now = time.ticks_ms()
    if time.ticks_diff(now, _prev) > ms + BUSY_MS:
        # 描き直しなどで間があいた。眠っている間に短く押されたダイヤルを M5.update() が拾った
        # 場合も、ここで「操作があった」と分かる
        _last = now
    for p in _pins:
        if p.value() == 0:
            _last = now
            break
    if time.ticks_diff(now, _last) < IDLE_MS:
        time.sleep_ms(ms)
        _prev = time.ticks_ms()
        return
    if _esp32 is None:
        import esp32  # 組み込みでも import のたびに sys.path を探すので、一度だけ

        _esp32 = esp32
    p_int = _pins[0]
    _esp32.wake_on_ext0(pin=p_int, level=_esp32.WAKEUP_ALL_LOW)
    machine.lightsleep(TIMER_MS)
    # ext0 で眠ると INT は RTC 側に切り替わったままになる。普通の入力に戻す
    p_int.init(machine.Pin.IN)
    _prev = time.ticks_ms()


def wake():
    """今触られたものとして扱う（IDLE_MS の間は眠らない）。"""
    global _last
    _last = time.ticks_ms()
_prev = _last  # 前の nap() から戻った時刻
