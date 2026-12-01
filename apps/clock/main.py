# 時計（M5Paper）: アナログ時計を描いて電源を切り、RTC のアラームで起きて描き直す
#
# 起動のされ方で動きを変える:
#   - アラームで電源が入った         → すぐ描き直して、また電源を切る
#   - ランチャーから起動した          → 設定画面（何もしなければ 90 秒で時計を始める）
#   - 電源ボタンで電源を入れた        → 設定画面（同じく 90 秒で時計に戻る）
#                                       時計セイバーモードならランチャーへ
#   - ランチャー・リーダーの時計ボタン → すぐ時計を始める（時計セイバーモード）
#
# 時計セイバーモード: 設定画面でオンにすると、ランチャーとリーダーの電源ボタンが時計の絵に
# なり、触ると電源を切る代わりに時計を始める（シャットダウン画像の代わり）。時計を出している
# ときに電源を入れる（USB 給電中なら触る）と、設定画面ではなくランチャーへ戻る。
# 記録はランチャーの NVS（launcher.set_saver）にある。
# 電源を切る前に launcher.set_resume() しておくので、次に電源が入るとランチャーの画面を
# 出さずにこのアプリが起動する（launcher/core.py）。
#
# USB をつないでいると電源が切れないので、起きたまま 1 分ごとに描き直す。このときは
# 画面を触るかダイヤルを押すと設定画面になる。USB を抜くと、次の描き直しで電源が切れる。

import time

import M5
import launcher
from launcher import core
from launcher.console import Console

import conf as C
import face
import power
import ui
import weather

APP_ID = (launcher.app_dir() or "/clock").rsplit("/", 1)[-1]
MENU_TIMEOUT_MS = 90000
REFRESH_WAIT_MS = 1800  # 描き換えが終わる前に電源を切ると、画面が中途半端に残る


def load_image(cfg):
    """背景画像の中身。microSD は画面と同じ SPI バスなので、描き始める前に読む。"""
    path = cfg.get("background")
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError as e:
        print("clock: background:", path, e)
        return None


def window(cfg, usb):
    """今回描く時間の範囲 (始まり, 終わり)（UTC の秒）。

    始まりは今の分の頭、終わりは次の更新時刻（その土地の時刻で間隔の倍数の分）。
    """
    off = C.utc_offset()
    now = time.time() + off
    start = now - now % 60
    iv = 60 if usb else cfg["interval"] * 60
    end = start - start % iv + iv
    return start - off, end - off


def log_error(e):
    import io
    import sys

    buf = io.StringIO()
    sys.print_exception(e, buf)
    print(buf.getvalue())  # 詳しい中身（microSD には書かない。power.log を参照）
    power.log("error: " + " / ".join(x.strip() for x in buf.getvalue().strip().split("\n")[-2:]))


def start_weather(cfg):
    """残してある天気を face に渡し、取り直す時なら BLE のアドバタイズを始めておく。

    microSD を読むので、描き始める前に呼ぶ。取り直すときは weather.begin() の結果を返す
    （描き終わってから finish_weather() に渡す）。取り直さないなら None。
    """
    face.weather_cache = None
    if not cfg.get("weather", True):
        return None
    try:
        cache = weather.load()
        face.weather_cache = cache
        if weather.due(cache) and weather.configured():
            power.log("weather: ble start")
            return weather.begin(power.log)
    except Exception as e:  # noqa: BLE001  天気が取れなくても時計は描く
        log_error(e)
    return None


def finish_weather(cfg, handle, f, image, known_all):
    """描き終わった後で天気を受け取り、変わっていたら天気の行だけ書き換える。

    (今画面に出ている Frame, 描き直しが要るほど時刻がずれたか) を返す。
    """
    try:
        cache, diff = weather.finish(handle, power.log, power.feed)
    except Exception as e:  # noqa: BLE001
        log_error(e)
        return f, False
    if cache is not None:
        face.weather_cache = cache
    if diff is not None and abs(diff) >= 30:
        return f, True  # 時刻が大きくずれていた。（取れた天気も入れて）描き直す
    if cache is None:
        return f, False
    g = face.Frame(cfg, f.start, f.end, f.usb)
    if g.weather == f.weather and g.notes == f.notes:
        return f, False
    try:
        # この起動で画面全体を描いていなければ、天気の行のあたりは制御チップが覚えていないので、
        # 前の絵を描いて覚えさせてから描く（face.update の prime）
        face.update(cfg, f, g, image, not known_all, "text", power.log, clock=False)
        power.save_frame(g.start, g.end, g.usb, g.notes, g.weather)
        power.log("weather drawn")
        time.sleep_ms(REFRESH_WAIT_MS)
        return g, False
    except Exception as e:  # noqa: BLE001
        log_error(e)
        return f, False


def wait_until(utc):
    """utc まで待つ。途中で画面を触るかダイヤルを押したら True。"""
    M5.update()
    while time.time() < utc:
        M5.update()
        if M5.BtnA.wasPressed() or M5.BtnB.wasPressed() or M5.BtnC.wasPressed():
            return True
        try:
            if M5.Touch.getCount() > 0:
                return True
        except Exception:  # noqa: BLE001
            pass
        power.feed()
        time.sleep_ms(50)
    return False


def run_clock(cfg, usb=False, wake=False, clean=False):
    """時計を描いて電源を切る。USB 給電中なら起きたまま描き直し、触られたら戻る。

    wake はアラームで電源が入ったとき True（前回描いた絵が画面に残っている）。
    clean なら、最初に描く前に画面全体を点滅させて残像を消す（設定画面から戻ったとき）。
    """
    image = load_image(cfg)
    face.load_fonts(cfg)
    power.log("loaded (image %d bytes)" % (len(image) if image else 0))
    soft = cfg.get("refresh") != "full"
    # 画面に出ている絵。点滅を減らすときは、変わるところ（文字盤のまわり・電池の行）だけを
    # 書き換える。電子ペーパーの制御チップ（IT8951）は電源を切ると今の画面を忘れるので、
    # 起きてから初めて書き換えるときは、その範囲に前の絵を描いて覚えさせてから描く
    # （face.update の prime）。この起動で一度描けば、チップは覚えている
    prev = None
    if wake and soft:
        last = power.last_frame()
        if last is not None:
            prev = face.Frame(cfg, last[0], last[1], last[2], last[3], last[4])
    known = False
    known_all = False  # この起動で画面全体を描いたか
    while True:
        power.feed()
        ble = start_weather(cfg)  # BLE はアドバタイズだけ始めて、時計は待たずに描く
        start, end = window(cfg, usb)
        try:
            f = face.Frame(cfg, start, end, usb)
            power.log("draw %s" % ("update" if (soft and prev is not None and f.day == prev.day) else "full"))
            if not soft or prev is None or f.day != prev.day:
                # 初めて・設定を変えた後・日付が変わったときは、画面全体をきれいに描く
                if clean:
                    face.set_rotation(f.lay.get("land", False))
                    ui.full_refresh()
                    clean = False
                f = face.render(cfg, start, end, image, usb, "quality")
                known_all = True
            else:
                # 毎時 0 分は、文字盤のまわりだけ点滅させて残像を消す
                clean = C.local(start)[4] == 0
                face.update(cfg, prev, f, image, not known and not clean, "quality" if clean else "text", power.log)
            prev = f
            known = True
            power.save_frame(f.start, f.end, f.usb, f.notes, f.weather)
            power.log("drawn")
            if wake:
                power.watchdog_resets(False)
                wake = False
        except Exception as e:  # noqa: BLE001  描けなくても、眠らずに電池を使い切らないように
            log_error(e)
            prev = None
        time.sleep_ms(REFRESH_WAIT_MS)
        if ble is not None:
            power.feed()
            if prev is None:  # 時計を描けなかった。天気は次の回に
                ble[0].close()
            else:
                prev, redraw = finish_weather(cfg, ble, prev, image, known_all)
                if redraw:
                    power.log("clock was off, redraw")
                    continue
        if time.time() >= end - 3:
            continue  # 描いている間に次の更新時刻が来た

        core.set_resume(APP_ID)
        try:
            power.arm_alarm(end)
        except Exception as e:  # noqa: BLE001
            log_error(e)
            if not usb:
                power.deep_sleep_until(end)  # 戻らない
        else:
            power.power_off()  # 電池なら戻らない
        if not usb:
            power.log("still powered (USB), stay awake")
            usb = True
        if wait_until(end):
            return usb


# ---------------------------------------------------------------- 設定画面


def status_lines():
    import timesync

    if C.clock_ok():
        t = C.local(time.time())
        now = "今: %d/%d（%s）%d:%02d" % (t[1], t[2], C.WEEKDAYS[t[6]], t[3], t[4])
    else:
        now = "時刻が合っていません"
    s = timesync.last_set()
    if s is None:
        done = "時刻合わせ: まだ"
    else:
        t = C.local(s)
        done = "時刻合わせ: %d/%d %d:%02d" % (t[1], t[2], t[3], t[4])
    return [now, done]


def weather_status(cfg):
    """設定画面に出す天気の様子。"""
    if not cfg.get("weather", True):
        return None
    if not weather.configured():
        return "天気: /config/phone.json の url が未設定"
    c = weather.load()
    if c is None:
        return "天気: まだ取れていません"
    t = C.local(int(c.get("fetched", 0)))
    return "天気: %d/%d %d:%02d に取得" % (t[1], t[2], t[3], t[4])


def pick_layout(cfg):
    """今の表示（アナログ・デジタル・言葉）の配置から選ぶ。"""
    lays = face.layouts_of(face.kind(face.layout(cfg["layout"])))
    start, end = window(cfg, False)
    image = load_image(cfg)
    ids = [lay["id"] for lay in lays]
    index = ids.index(cfg["layout"]) if cfg["layout"] in ids else 0

    def show(i, overlay):
        c = dict(cfg)
        c["layout"] = ids[i]
        face.load_fonts(c)
        face.render(c, start, end, image, False, "quality", overlay)

    i = ui.pick(len(lays), index, show, lambda i: lays[i]["name"],
                lambda i: face.bar_on_top(lays[i]), MENU_TIMEOUT_MS)
    if i is not None:
        set_layout(cfg, ids[i])


def set_layout(cfg, layout_id):
    """配置を変える。表示ごとに最後に選んだ配置を覚えておく（表示を切り替えて戻ったとき用）。"""
    cfg["layout"] = layout_id
    remembered = cfg.get("layouts")
    if not isinstance(remembered, dict):
        remembered = {}
    remembered[face.kind(face.layout(layout_id))] = layout_id
    cfg["layouts"] = remembered
    C.save(cfg)


def next_style(cfg):
    """表示をアナログ → デジタル → 言葉 → … と切り替える。配置はその表示で前に選んだもの。"""
    styles = [k for k, name in face.STYLES]
    cur = face.kind(face.layout(cfg["layout"]))
    style = styles[(styles.index(cur) + 1) % len(styles)]
    remembered = cfg.get("layouts") if isinstance(cfg.get("layouts"), dict) else {}
    layout_id = remembered.get(style)
    if layout_id is None or face.kind(face.layout(layout_id)) != style:
        layout_id = face.layouts_of(style)[0]["id"]
    set_layout(cfg, layout_id)


def pick_font(cfg):
    """言葉の字体を、時計を描いて見せながら選ぶ。"""
    fonts = face.font_list()
    ids = [fid for fid, name, sizes in fonts]
    cur = cfg.get("words_font") or "builtin"
    index = ids.index(cur) if cur in ids else 0
    start, end = window(cfg, False)
    image = load_image(cfg)
    on_top = face.bar_on_top(face.layout(cfg["layout"]))

    def show(i, overlay):
        c = dict(cfg)
        c["words_font"] = ids[i]
        face.load_fonts(c)
        face.render(c, start, end, image, False, "quality", overlay)

    i = ui.pick(len(ids), index, show, lambda i: fonts[i][1], lambda i: on_top, MENU_TIMEOUT_MS)
    if i is not None:
        cfg["words_font"] = ids[i]
        C.save(cfg)
    face.load_fonts(cfg)


BATTERY_MODES = ((True, "出す"), ("grow", "減ると大きく"), (False, "出さない"))


def battery_label(cfg):
    mode = cfg.get("battery", True)
    for value, label in BATTERY_MODES:
        if value == mode:
            return label
    return BATTERY_MODES[0][1]


def next_battery(cfg):
    values = [v for v, label in BATTERY_MODES]
    mode = cfg.get("battery", True)
    k = values.index(mode) if mode in values else 0
    cfg["battery"] = values[(k + 1) % len(values)]
    C.save(cfg)


def pick_background(cfg):
    paths = [""] + C.images()
    if len(paths) == 1:
        face.set_rotation(False)
        con = Console(title="背景")
        con.print("microSD の /clock に画像がありません。")
        con.print("")
        con.print("JPEG（ベースライン）・PNG・BMP を /clock に置いてください。")
        con.print("縦の配置なら 540x960、横向きなら 960x540 の大きさにします（左上に合わせて描きます）。")
        con.print("受け取り箱で送るときは、送り先のフォルダを clock にします。")
        con.print("")
        con.print("触るとメニューに戻ります")
        power.feed()
        con.wait_input(MENU_TIMEOUT_MS)
        return
    start, end = window(cfg, False)
    cur = cfg.get("background") or ""
    index = paths.index(cur) if cur in paths else 0

    face.load_fonts(cfg)

    def show(i, overlay):
        c = dict(cfg)
        c["background"] = paths[i]
        face.render(c, start, end, load_image(c), False, "quality", overlay)

    on_top = face.bar_on_top(face.layout(cfg["layout"]))
    i = ui.pick(len(paths), index, show, lambda i: C.image_name(paths[i]), lambda i: on_top,
                MENU_TIMEOUT_MS)
    if i is not None:
        cfg["background"] = paths[i]
        C.save(cfg)


def sync_time():
    import timesync

    face.set_rotation(False)
    con = Console(title="時刻を合わせる")
    power.feed()
    timesync.sync(con)
    con.print("")
    con.print("触るとメニューに戻ります")
    power.feed()
    con.wait_input(30000)


def saver_on():
    """時計セイバーモードなら True。"""
    try:
        return launcher.saver() == APP_ID
    except Exception:  # noqa: BLE001  古いランチャー
        return False


def set_saver(on):
    launcher.set_saver(APP_ID if on else None)


def can_saver():
    return hasattr(launcher, "set_saver")


def settings(cfg):
    """設定画面。"start" か "home" を返す。"""
    clean = True  # 時計から開いたときは、画面全体を点滅させて残像を消してからメニューを描く
    while True:
        # 配置などを選ぶときに描いて見せる時計にも、残してある天気を出す
        face.weather_cache = weather.load() if cfg.get("weather", True) else None
        face.set_rotation(False)
        lay = face.layout(cfg["layout"])
        words = face.kind(lay) == "words"
        saver = saver_on()
        # (ラベル, すること)。言葉の表示のときだけ、字体と文字の色を選べる
        entries = [("時計を始める", "start")]
        if can_saver():
            entries.append(("時計セイバーモードを終了する" if saver else "時計セイバーモードをオンにする", "saver"))
        entries += [
            ("表示: " + face.style_name(face.kind(lay)), "style"),
            ("配置: " + lay["name"], "layout"),
        ]
        if words:
            entries += [
                ("字体: " + face.font_name(cfg.get("words_font") or "builtin"), "font"),
                ("文字の色: " + ("白抜き" if cfg.get("words_color") == "white" else "黒"), "color"),
            ]
        entries += [
            ("背景: " + C.image_name(cfg.get("background")), "background"),
            ("背景の上の白い板: " + ("敷く" if cfg.get("plate", True) else "敷かない"), "plate"),
            ("更新の間隔: %d 分%s" % (cfg["interval"], "（デバッグ用）" if cfg["interval"] == 1 else ""), "interval"),
            ("電池の残量: " + battery_label(cfg), "battery"),
            ("天気（スマホ経由）: " + ("出す" if cfg.get("weather", True) else "出さない"), "weather"),
            ("書き換え: " + ("毎回きれいに（点滅する）" if cfg.get("refresh") == "full" else "点滅を減らす"), "refresh"),
            ("時刻を合わせる（Wi-Fi）", "sync"),
            ("ランチャーへ", "home"),
        ]
        status = status_lines()
        ws = weather_status(cfg)
        if ws:
            status.append(ws)
        if saver:
            status.append("時計セイバーモード中（電源ボタンで時計）")
        i = ui.menu("時計", status, [e[0] for e in entries], MENU_TIMEOUT_MS, clean)
        clean = False
        if i is None or i == -1:
            return "start"
        act = entries[i][1]
        if act == "start":
            return "start"
        if act == "saver":
            set_saver(not saver)
        elif act == "style":
            next_style(cfg)
        elif act == "layout":
            pick_layout(cfg)
        elif act == "font":
            pick_font(cfg)
        elif act == "color":
            cfg["words_color"] = "black" if cfg.get("words_color") == "white" else "white"
            C.save(cfg)
        elif act == "background":
            pick_background(cfg)
        elif act == "plate":
            cfg["plate"] = not cfg.get("plate", True)
            C.save(cfg)
        elif act == "interval":
            k = C.INTERVALS.index(cfg["interval"])
            cfg["interval"] = C.INTERVALS[(k + 1) % len(C.INTERVALS)]
            C.save(cfg)
        elif act == "battery":
            next_battery(cfg)
        elif act == "weather":
            cfg["weather"] = not cfg.get("weather", True)
            C.save(cfg)
        elif act == "refresh":
            cfg["refresh"] = "soft" if cfg.get("refresh") == "full" else "full"
            C.save(cfg)
        elif act == "sync":
            sync_time()
        elif act == "home":
            return "home"


# ---------------------------------------------------------------- 入口


def main():
    if launcher.device() != "paper":
        con = Console(title="時計")
        con.print("このアプリは M5Paper 用です")
        con.print("")
        con.print("押す/触るとランチャーへ戻ります")
        con.wait_input()
        return

    power.hold_power()
    # ランチャー・リーダーの時計ボタン（時計セイバーモード）で起動されたか。印は毎回消す
    saver_start = launcher.take_saver_start() if can_saver() else False
    if not core.resumed():
        # 背景画像のフォルダが無ければ作る（端末ではフォルダを作れないため）。
        # アラームで起きたときは microSD に触らないよう、ランチャーから起動したときだけ
        C.make_image_dir()
    cfg = C.load()
    usb = False
    power.log("start (%s)" % ("saver" if saver_start and core.resumed() else "resumed" if core.resumed() else "from launcher"))
    # 時計セイバーモードの電源ボタンで来たときは見ない。ランチャーは再起動せずに時計を起動するので、
    # 再起動の理由はランチャーが起動したときのもの
    if core.resumed() and not saver_start and power.reset_by_watchdog():
        # 前の回は描いている途中で固まった。今回は描かずに、次の更新時刻に起きるようにする
        # （固まったまま電池を使い切らないように）
        n = power.watchdog_resets(True)
        power.log("reset by watchdog at [%s] (%d), skip drawing" % (face.last_crumb(), n))
        if n >= 3:
            # 何度も固まるなら、時計をあきらめてランチャーへ戻る（抜けられなくならないように）
            power.log("too many watchdog resets, back to launcher")
            power.watchdog_resets(False)
            leave()
            return
        start, end = window(cfg, False)
        core.set_resume(APP_ID)
        try:
            power.arm_alarm(end)
        except Exception as e:  # noqa: BLE001
            log_error(e)
            power.deep_sleep_until(end)
        power.power_off()  # 電池なら戻らない（USB ならそのまま時計を描く）
    if core.resumed() and saver_start:
        # ランチャー・リーダーの時計ボタンで来た。設定画面を出さずに時計を始める
        # （画面にはランチャーなどが残っているので、全体を点滅させて消してから描く）
        usb = run_clock(cfg, clean=True)  # 電池なら戻らない
        if saver_on():
            leave()  # USB 給電中に触られた。時計セイバーモードなのでランチャーへ
            return
    elif core.resumed() and power.woke_by_alarm():
        # 描いている途中で固まっても、ウォッチドッグでリセットされてまたここへ来るように
        core.set_resume(APP_ID)
        power.start_watchdog()
        usb = run_clock(cfg, wake=True)  # 電池なら戻らない
        if saver_on():
            leave()
            return
    elif core.resumed() and saver_on():
        # 時計を出しているときに電源を入れた。時計セイバーモードなので、設定画面ではなくランチャーへ
        # （ふつうはランチャーが時計を起動する前に見分けてランチャーを出す（launcher.core.saver_power_on）。
        # ここへ来るのは、古いランチャーや、ランチャーで見分けられなかったとき）
        power.log("power on in saver mode, back to launcher")
        leave()
        return
    while True:
        if settings(cfg) == "home":
            leave()
            return
        usb = run_clock(cfg, usb, clean=True)
        if saver_on():
            leave()
            return


def leave():
    """時計をやめてランチャーへ戻る支度（続きから起動しない・アラームを止める）。"""
    core.set_resume(None)
    power.disarm_alarm()


main()
