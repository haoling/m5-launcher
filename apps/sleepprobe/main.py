# light sleep 試験（M5Paper）
#
# パズルで考えている間（触っていない間）に ESP32 を light sleep にして、
# タッチやダイヤルでちゃんと起きられるかを調べる。
#
# 1. INT ピンを見る（6 秒）
#    タッチの INT（GPIO36）とダイヤル（GPIO37 上 / 38 押し込み / 39 下）の電圧を細かく読み、
#    触っていないときの向き（H / L）と、触ったときに INT がどう変わるか（ずっと下がるのか、
#    短いパルスか）を出す。眠るときは、触っていないときと逆の向きで起きるようにする。
# 2. 眠って起きる
#    触られなくなってから IDLE_MS たったら、machine.lightsleep(タイマー) で眠る。
#    起きるきっかけは「INT が変わった（ext0）」か「タイマー」。タイマーで起きたときは
#    ダイヤルを読む（light sleep 中はダイヤルでは起きないため、短い押しは取りこぼすかもしれない）。
#    - 触ると、その場所に小さな四角を描き、上の行を描き直す（眠っていた割合・起きた回数・
#      起きてからタッチが読めるまでの時間・電池の電圧）
#    - 上の文字の所を触る: タイマーの長さを変える
#    - ダイヤルの上 / 押し込み / 下: 数えるだけ（押した回数と比べて、取りこぼしを調べる）
#    - 押し込みを 2 秒押し続ける: 終わる（結果を /sd/sleepprobe.log に足して、ランチャーへ）
#
# 調べたいこと
#    - 眠って起きた後も、タッチ・ダイヤル・画面・microSD がふつうに使えるか
#    - タッチで起きるまでの遅れ（指を置いてから反応するまで）が気にならないか
#    - タイマーの長さごとに、ダイヤルの押しを取りこぼさないか
#    - 電池で動かしているときに、眠った途端に電源が切れたりしないか

import time

import esp32
import M5
import machine

import launcher
from launcher import gfx

PIN_INT = 36  # タッチ（GT911）の INT
PIN_UP, PIN_PUSH, PIN_DOWN = 37, 38, 39  # ダイヤル（押すと L）
IDLE_MS = 300  # 最後の操作からこれだけたったら眠る
TIMERS = (100, 200, 500, 1000, 3000)  # タイマーの長さ（ms）の選びどころ
PROBE_MS = 6000
LOG_PATH = "/sd/sleepprobe.log"

lcd = M5.Lcd
W, H = lcd.width(), lcd.height()
FONT = gfx.font()
LINE_H = gfx.font_h(FONT) + 6
TOP = 8 + LINE_H * 7  # この下が触って試す所


def pin(n):
    # ext0 で眠ると INT は RTC 側に切り替わったままになる。Pin を作り直すと普通の入力に戻る
    return machine.Pin(n, machine.Pin.IN)


def draw_lines(lines, clear_all=False):
    lcd.startWrite()
    try:
        if clear_all:
            lcd.fillScreen(0xFFFFFF)
            lcd.fillRect(0, TOP - 4, W, 2, 0x000000)
        lcd.fillRect(0, 0, W, TOP - 6, 0xFFFFFF)
        lcd.setFont(FONT)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        for i, s in enumerate(lines):
            lcd.drawString(gfx.fit(s, W - 24), 12, 8 + i * LINE_H)
    finally:
        lcd.endWrite()


def touching():
    try:
        return M5.Touch.getCount() > 0
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 1. INT ピンを見る


def probe():
    """6 秒の間ピンを読み続ける。INT の触っていないときの値と、変わり方の記録を返す。"""
    gfx.epd_mode("fast")
    draw_lines(["1/2 INT ピンを見ます（6 秒）", "この間に、画面を何度か触ったり", "なぞったりしてください"], True)
    p_int = pin(PIN_INT)
    dial = [pin(n) for n in (PIN_UP, PIN_PUSH, PIN_DOWN)]
    level = p_int.value()
    first = level
    since = time.ticks_us()
    lows = []  # L だった長さ（µs）
    highs = []  # H だった長さ（µs）。INT が触っていないとき L なら、こちらがパルス
    dial_low = [0, 0, 0]
    touch_seen = 0
    start = time.ticks_ms()
    last_upd = start
    while time.ticks_diff(time.ticks_ms(), start) < PROBE_MS:
        v = p_int.value()
        if v != level:
            now = time.ticks_us()
            (lows if level == 0 else highs).append(time.ticks_diff(now, since))
            level, since = v, now
        for k, d in enumerate(dial):
            if d.value() == 0:
                dial_low[k] += 1
        now_ms = time.ticks_ms()
        if time.ticks_diff(now_ms, last_upd) >= 20:  # パズルと同じくらいの間隔でタッチを読む
            M5.update()
            if touching():
                touch_seen += 1
            last_upd = now_ms
    (lows if level == 0 else highs).append(time.ticks_diff(time.ticks_us(), since))
    # 触っていないときの向き: 長くいた方（初めの値は、ランチャーで触った直後なので当てにならない）
    idle = 1 if sum(highs) >= sum(lows) else 0
    res = {"first": first, "idle": idle, "lows": lows, "highs": highs, "dial_low": dial_low, "touch": touch_seen}
    print("sleepprobe: probe", res["first"], len(lows), len(highs), dial_low, touch_seen)
    return res


def describe(res):
    def span(xs):
        if not xs:
            return "なし"
        return "%d 回 %s〜%s" % (len(xs), us(min(xs)), us(max(xs)))

    def us(v):
        return "%dms" % (v // 1000) if v >= 10000 else "%dµs" % v

    return [
        "INT 触っていない向き: %s（初めの値 %s） / タッチを読めた回数 %d"
        % ("H" if res["idle"] else "L", "H" if res["first"] else "L", res["touch"]),
        "L の区間: " + span(res["lows"]),
        "H の区間: " + span(res["highs"]),
        "ダイヤルが L だった回数 上 %d 押 %d 下 %d" % tuple(res["dial_low"]),
    ]


# ---------------------------------------------------------------- 2. 眠って起きる


def battery_mv():
    try:
        return M5.Power.getBatteryVoltage()
    except Exception:  # noqa: BLE001
        return 0


def sleep_test(probe_lines):
    ti = 1  # TIMERS の何番目か
    st = {"sleep_ms": 0, "ext0": 0, "timer": 0, "other": 0, "up": 0, "push": 0, "down": 0, "touch": 0, "spurious": 0, "blocked": 0, "lat": []}
    start = time.ticks_ms()
    mv0 = battery_mv()

    def status(note=""):
        el = time.ticks_diff(time.ticks_ms(), start)
        pct = 100 * st["sleep_ms"] // el if el else 0
        lat = st["lat"]
        lat_s = "%d〜%dms" % (min(lat), max(lat)) if lat else "-"
        return [
            "2/2 眠って起きる  タイマー %dms（ここを触ると変わる）" % TIMERS[ti],
            "経過 %ds  眠っていた割合 %d%%" % (el // 1000, pct),
            "起きた: INT %d  タイマー %d  ほか %d  空振り %d" % (st["ext0"], st["timer"], st["other"], st["spurious"]),
            "INT 今 %s  INT が L で眠るのをやめた %d 回" % ("H" if pin(PIN_INT).value() else "L", st["blocked"]),
            "ダイヤル 上 %d  押し込み %d  下 %d  タッチ %d  反応 %s"
            % (st["up"], st["push"], st["down"], st["touch"], lat_s),
            "電池 %dmV（始め %dmV）  押し込み長押し（2 秒）で終わる" % (battery_mv(), mv0),
            note,
        ]

    gfx.epd_mode("fastest")
    draw_lines(status("触らずに置いておくと眠ります"), True)
    last_input = time.ticks_ms()
    woke_by_int = None  # INT で起きた時刻（タッチが読めるまでの時間を測る）
    held = False
    push_since = None  # 押し込みを押し始めた時刻（長押しで終わる）
    while True:
        # ---- 起きている間: パズルと同じように読む
        M5.update()
        now = time.ticks_ms()
        # ダイヤルは数えるだけ（取りこぼしを調べるため、押した回数と比べる）
        hit = None
        if M5.BtnA.wasPressed():
            hit = "up"
        elif M5.BtnB.wasPressed():
            hit = "push"
        elif M5.BtnC.wasPressed():
            hit = "down"
        if hit:
            st[hit] += 1
            draw_lines(status())
            last_input = time.ticks_ms()
            continue
        if pin(PIN_PUSH).value() == 0:
            if push_since is None:
                push_since = now
            elif time.ticks_diff(now, push_since) > 2000:
                break
            last_input = now
            time.sleep_ms(15)
            continue
        push_since = None
        if touching():
            if woke_by_int is not None:
                st["lat"].append(time.ticks_diff(now, woke_by_int))
                woke_by_int = None
            if not held:
                held = True
                st["touch"] += 1
                x, y = M5.Touch.getX(), M5.Touch.getY()
                lcd.startWrite()
                if y > TOP:
                    lcd.fillRect(x - 6, y - 6, 12, 12, 0x000000)
                else:
                    ti = (ti + 1) % len(TIMERS)
                lcd.endWrite()
                draw_lines(status())
            last_input = now
            time.sleep_ms(15)
            continue
        held = False
        if woke_by_int is not None and time.ticks_diff(now, woke_by_int) > 200:
            st["spurious"] += 1  # INT で起きたのにタッチが読めなかった
            woke_by_int = None
        if time.ticks_diff(now, last_input) < IDLE_MS or woke_by_int is not None:
            time.sleep_ms(15)
            continue
        p_int = pin(PIN_INT)
        # M5Paper の GT911 の INT は、触っていないと H、触ると L（M5GFX もそう読んでいる）。
        # L のまま眠るとすぐ起きてしまうので、H に戻るまで待つ
        if p_int.value() == 0:
            st["blocked"] += 1
            time.sleep_ms(15)
            continue

        # ---- 眠る
        esp32.wake_on_ext0(pin=p_int, level=esp32.WAKEUP_ALL_LOW)
        t0 = time.ticks_ms()
        machine.lightsleep(TIMERS[ti])
        t1 = time.ticks_ms()
        st["sleep_ms"] += time.ticks_diff(t1, t0)
        why = machine.wake_reason()
        pin(PIN_INT)
        if why == machine.EXT0_WAKE:
            st["ext0"] += 1
            woke_by_int = t1
        elif why == machine.TIMER_WAKE:
            st["timer"] += 1
            # ダイヤルは M5.update() でも拾えるが、押した瞬間を見逃していないか、ここでも見る
            if pin(PIN_PUSH).value() == 0 or pin(PIN_UP).value() == 0 or pin(PIN_DOWN).value() == 0:
                last_input = t1
        else:
            st["other"] += 1
            print("sleepprobe: wake reason", why)

    # ---- 終わり
    el = time.ticks_diff(time.ticks_ms(), start)
    lines = status()[1:6]
    summary = probe_lines + ["タイマー %dms" % TIMERS[ti]] + lines
    ok = "記録しました " + LOG_PATH
    try:
        with open(LOG_PATH, "a") as f:
            f.write("---- %d\n" % time.time())
            for s in summary:
                f.write(s + "\n")
    except OSError as e:
        ok = "microSD に書けませんでした: %s" % e
    print("sleepprobe: done", el, st)
    gfx.epd_mode("quality")
    draw_lines(["終わりました"] + lines + [ok], True)
    time.sleep_ms(3000)


def main():
    if launcher.device() != "paper":
        draw_lines(["M5Paper 用の試験です"], True)
        time.sleep_ms(2000)
        return
    res = probe()
    lines = describe(res)
    draw_lines(lines + ["触るか押すと 2/2 に進みます"])
    # 離されるのを待ってから、次の操作を待つ
    while True:
        M5.update()
        if not touching():
            break
        time.sleep_ms(20)
    while True:
        M5.update()
        if touching() or M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
            break
        time.sleep_ms(20)
    while touching():
        M5.update()
        time.sleep_ms(20)
    sleep_test(lines)


main()
