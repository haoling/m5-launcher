# m5-launcher: オートパワーオフ（M5Paper だけ）
#
# 一定時間（既定 10 分）操作が無ければ、ランチャー右上の電源ボタンを触ったときと同じことをする
# （ui_paper._shutdown。終了画面を出して電源を切る。時計セイバーモードなら時計を起動する）。
# ランチャーの画面でも、アプリの中でも効く。
#
# 操作の見張り方:
#   ハードウェアタイマーで 50 ms ごとに、画面のタッチ（M5.Touch.getCount）とダイヤル
#   （M5.BtnA/B/C と G37〜39 のピン）を見る。M5.update() は呼ばない（アプリの wasPressed を
#   横取りしないため）。タッチは「アプリが最後に M5.update() したときの状態」を読むだけなので、
#   アプリには何も影響しない。タイマーの呼び出しは割り込みではなく、Python の文の合間に
#   回ってくる（ESP32 の machine.Timer）ので、M5 の関数を呼んでも安全。
#
# 設定（microSD の /config/launcher.json）:
#   "auto_off_minutes": 10    操作が無くなってから電源を切るまでの分。0 で使わない
#
# アプリから:
#   app.json に "auto_off": false        そのアプリでは使わない（同期・ファイルサーバーなど）
#   launcher.auto_off(False / True)      実行中だけ止める・戻す（戻すと、そこから数え直す）
#   launcher.activity()                  操作があったことにする（触らない入力を待つときなど）
#   launcher.on_auto_off(func)           電源を切る直前に func() を呼ぶ（状態の保存など）

import time

TICK_MS = 50
TIMER_ID = 3  # アプリでは machine.Timer(3) を使わないこと
DEFAULT_MINUTES = 10
_DIAL_PINS = (37, 38, 39)

_timer = None
_timeout = 0  # ms。0 なら使わない
_last = 0
_enabled = True
_firing = False
_hooks = []
_pins = None


def _minutes():
    import json

    try:
        with open("/sd/config/launcher.json") as f:
            v = json.load(f).get("auto_off_minutes", DEFAULT_MINUTES)
    except (OSError, ValueError, AttributeError):
        return DEFAULT_MINUTES
    try:
        return max(0, float(v))
    except (TypeError, ValueError):
        return DEFAULT_MINUTES


def start():
    """ランチャーの起動時に 1 度だけ呼ぶ（M5.begin と microSD の後）。M5Paper でだけ動かす。"""
    global _timer, _timeout, _pins
    if _timer is not None:
        return
    m = _minutes()
    if not m:
        print("autooff: off")
        return
    _timeout = int(m * 60000)
    try:
        import machine

        _pins = [machine.Pin(p, machine.Pin.IN) for p in _DIAL_PINS]
    except Exception as e:  # noqa: BLE001
        print("autooff: pins", e)
        _pins = []
    activity()
    try:
        import machine

        _timer = machine.Timer(TIMER_ID)
        _timer.init(period=TICK_MS, mode=machine.Timer.PERIODIC, callback=_tick)
    except Exception as e:  # noqa: BLE001
        _timer = None
        print("autooff: timer", e)
        return
    print("autooff:", _timeout // 1000, "s")


def stop():
    global _timer
    if _timer is not None:
        try:
            _timer.deinit()
        except Exception:  # noqa: BLE001
            pass
        _timer = None


def activity():
    """操作があったことにする（ここから数え直す）。"""
    global _last
    _last = time.ticks_ms()


def set_enabled(on):
    """実行中のアプリで使う・使わない。使うに戻すときは、そこから数え直す。"""
    global _enabled
    on = bool(on)
    if on and not _enabled:
        activity()
    _enabled = on


def enabled():
    return _enabled and _timer is not None


def on_auto_off(func):
    """電源を切る直前に呼ぶ関数（引数なし）を足す。None なら全部消す。"""
    if func is None:
        _hooks.clear()
    elif func not in _hooks:
        _hooks.append(func)


def _busy():
    import M5

    try:
        if M5.Touch.getCount() > 0:
            return True
    except Exception:  # noqa: BLE001
        pass
    for b in ("BtnA", "BtnB", "BtnC"):
        try:
            btn = getattr(M5, b)
            if btn.isPressed() or btn.wasPressed():
                return True
        except Exception:  # noqa: BLE001
            pass
    for p in _pins or ():
        if p.value() == 0:  # ダイヤルは押すと 0（アプリが M5.update() を呼ばなくても分かる）
            return True
    return False


def _tick(_t):
    if _firing:
        return
    try:
        if _busy() or not _enabled:
            activity()
            return
        if time.ticks_diff(time.ticks_ms(), _last) < _timeout:
            return
        _fire()
    except Exception as e:  # noqa: BLE001  タイマーの中で落ちても、アプリは止めない
        print("autooff:", e)


def _fire():
    global _firing
    _firing = True
    stop()
    print("autooff: no input for %d s, power off" % (_timeout // 1000))
    for f in _hooks:
        try:
            f()
        except Exception as e:  # noqa: BLE001
            print("autooff: hook", e)
    import gc

    gc.collect()
    try:
        from .ui_paper import _shutdown
    except Exception as e:  # noqa: BLE001  メモリが足りないなど
        print("autooff: import", e)
        _shutdown = None
    if _shutdown is not None:
        _shutdown()  # 戻らない（USB 給電中は眠って、ダイヤルで起きる）
    # ここに来るのは ui_paper を読み込めなかったときだけ。画面はそのままで電源を切る
    import machine
    import esp32
    from .core import grove_flush

    grove_flush()
    machine.Pin(2, machine.Pin.OUT, value=0)  # 電源保持ピン（電池なら切れる）
    time.sleep_ms(1000)
    esp32.wake_on_ext0(pin=machine.Pin(38, machine.Pin.IN), level=esp32.WAKEUP_ALL_LOW)
    machine.deepsleep()
