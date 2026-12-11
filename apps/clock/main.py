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
#
# 配置は microSD の /config/clock_layouts.json から読む（layouts.py）。ファイルか選んでいる配置が
# 壊れていたら、エラーを出して設定画面に戻る。

import time

# 起動にかかる時間の内訳を見るため、import の区切りごとに時刻を出す（power.log と同じ形）
print("clock: [%d] main" % time.ticks_ms())


def _probe_import():
    """（調べ物用・後で消す）import 1 回にかかる時間の内訳を見る。"""
    import sys

    print("clock: probe sys.path", sys.path)
    for name in ("json", "os", "esp32", "machine", "binascii", "math"):
        t = time.ticks_ms()
        had = name in sys.modules
        __import__(name)
        print("clock: probe import %s %d ms%s" % (name, time.ticks_diff(time.ticks_ms(), t), " (loaded)" if had else ""))
    for name, src in (("probe_empty", ""), ("probe_small", "A = 1\ndef f(x):\n    return x + 1\n")):
        try:
            with open(name + ".py", "w") as fp:
                fp.write(src)
            t = time.ticks_ms()
            __import__(name)
            print("clock: probe import %s.py %d ms" % (name, time.ticks_diff(time.ticks_ms(), t)))
        except Exception as e:  # noqa: BLE001
            print("clock: probe", name, e)
        try:
            import os as _os

            _os.remove(name + ".py")
        except OSError:
            pass
    # 同じ .mpy を microSD（アプリのフォルダ）と内蔵フラッシュに写して、import の時間を比べる
    import os as _os

    try:
        _os.mkdir("/flash/probe")
    except OSError:
        pass
    sys.path.append("/flash/probe")
    for src in ("power", "layouts"):
        with open(src + ".mpy", "rb") as fp:
            data = fp.read()
        for where, path, name in (("sd", "psd_" + src + ".mpy", "psd_" + src),
                                  ("flash", "/flash/probe/pfl_" + src + ".mpy", "pfl_" + src)):
            try:
                with open(path, "wb") as fp:
                    fp.write(data)
                t = time.ticks_ms()
                __import__(name)
                print("clock: probe %s %s.mpy %d B import %d ms" % (where, src, len(data), time.ticks_diff(time.ticks_ms(), t)))
                del sys.modules[name]
            except Exception as e:  # noqa: BLE001
                print("clock: probe", where, src, e)
            try:
                _os.remove(path)
            except OSError:
                pass
    sys.path.remove("/flash/probe")
    try:
        _os.rmdir("/flash/probe")
    except OSError:
        pass
    for name in ("words", "conf"):
        t = time.ticks_ms()
        with open(name + ".mpy", "rb") as fp:
            n = len(fp.read())
        t1 = time.ticks_diff(time.ticks_ms(), t)
        t = time.ticks_ms()
        __import__(name)
        print("clock: probe %s.mpy read %d B %d ms, import %d ms" % (name, n, t1, time.ticks_diff(time.ticks_ms(), t)))


try:
    _probe_import()
except Exception as e:  # noqa: BLE001
    print("clock: probe", e)

import os  # noqa: E402

import M5  # noqa: E402
import launcher  # noqa: E402
from launcher import core  # noqa: E402
from launcher.console import Console  # noqa: E402

print("clock: [%d] import launcher" % time.ticks_ms())
import conf as C  # noqa: E402
import layouts as L  # noqa: E402
import weather  # noqa: E402

print("clock: [%d] import conf, layouts, weather" % time.ticks_ms())
import face  # noqa: E402

print("clock: [%d] import face" % time.ticks_ms())
import power  # noqa: E402

# ui（設定画面の部品）は設定画面を出すときだけ読む。時計セイバーモードやアラームで起きたときは
# 使わないので、起動を速くするため（.py のときはコンパイルもかかる）
power.log("imported")

APP_ID = (launcher.app_dir() or "/clock").rsplit("/", 1)[-1]
MENU_TIMEOUT_MS = 90000
REFRESH_WAIT_MS = 1800  # 描き換えが終わる前に電源を切ると、画面が中途半端に残る


# 背景画像は Python で読まず、パスを M5GFX の drawImage に渡してファイルから直接描かせる。
# 500 KB ほどの画像を Python のメモリに読むと、確保とメモリの片付け（1 回 1 秒ほど）が何度も走り、
# 読むのにも数秒かかっていた（その後もしばらく何をしても遅くなる）。
# M5GFX は microSD を読む間は画面の書き込みを止めるので、画面に描いている最中でも読める
# （言葉の欄のキャンバスは止めないので、画面の書き込みの前に描く。face.prepare_words）。

# 前の版が内蔵フラッシュに置いていた背景の写し（microSD から直接描いても速さはほぼ同じだったのでやめた）
OLD_CACHE = ("/flash/clock_bg.key", "/flash/clock_bg.img", "/flash/clock_bg.bmp", "/flash/clock_bg.jpg",
             "/flash/clock_bg.png")


def drop_old_cache():
    for p in OLD_CACHE:
        try:
            os.remove(p)
        except OSError:
            pass


def load_image(cfg):
    """描くときに drawImage へ渡す背景画像のパス。無いか見つからなければ None。"""
    path = cfg.get("background")
    if not path:
        return None
    try:
        os.stat(path)
    except OSError as e:
        print("clock: background:", path, e)
        return None
    return path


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


def start_weather(cfg, later=False):
    """残してある天気を face に渡し、取り直す時なら BLE のアドバタイズを始めておく。

    microSD を読むので、描き始める前に呼ぶ。取り直すときは weather.begin() の結果を返す
    （描き終わってから finish_weather() に渡す）。取り直さないなら None。
    later なら BLE はまだ始めずに "later" を返す（描き終わってから begin_weather() で始める）。
    """
    face.weather_cache = None
    if not cfg.get("weather", True):
        return None
    try:
        cache = weather.load()
        face.weather_cache = cache
        if weather.due(cache) and weather.configured():
            if later:
                return "later"
            return begin_weather()
    except Exception as e:  # noqa: BLE001  天気が取れなくても時計は描く
        log_error(e)
    return None


def begin_weather():
    power.log("weather: ble start")
    return weather.begin(power.log)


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
        power.save_frame(g.start, g.end, g.usb, g.notes, g.weather, g.sig)
        power.log("weather drawn")
        time.sleep_ms(REFRESH_WAIT_MS)
        return g, False
    except Exception as e:  # noqa: BLE001
        log_error(e)
        return f, False


def make_bg_cache(image, lay):
    """背景の縮小キャッシュ（1 回目の描画で読む小さい JPEG。bgcache.py）が無ければ作る。

    時計を描き終わってから呼ぶ（microSD を読み書きする）。背景ごとに初めの 1 回だけ時間がかかる。
    """
    if not image:
        return
    import bgcache

    try:
        if bgcache.lookup(image, lay["land"], face.QUICK_BG_DIV):
            return
        if not bgcache.can_build():
            return
        power.log("bgcache: build %s" % image)
        out = bgcache.build(image, lay["land"], face.QUICK_BG_DIV, power.feed, power.log)
        power.log("bgcache: %s" % out)
    except Exception as e:  # noqa: BLE001  作れなくても時計は動く
        log_error(e)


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


def prepare_layout(cfg):
    """描き始める前に配置のファイルを読む（microSD は画面と同じ SPI バス）。壊れていたら LayoutError。

    ファイルが無いか空なら内蔵の配置を書き出し、選んでいる配置が無ければ同じ表示の最初の配置にする
    （layouts.resolve）。
    """
    face.forget_layouts()  # 設定画面の間にファイルを書き直したかもしれない
    if L.resolve(cfg, power.log):
        C.save(cfg)
    return face.layout(cfg["layout"])


def layout_ok(cfg):
    try:
        prepare_layout(cfg)
        return True
    except L.LayoutError:
        return False


def show_layout_error(e):
    """配置が壊れていると知らせる。触るか時間切れで戻る（そのあと設定画面）。"""
    import ui

    power.log("layout error: %s" % e)
    face.set_rotation(False)
    con = Console(title="配置のエラー")
    con.print(str(e))
    con.print("")
    con.print("ファイルを直すか、設定画面の「配置」で別の配置を選んでください。")
    con.print("ファイル（/config/clock_layouts.json）を消すと、内蔵の配置を書き出し直します。")
    con.print("")
    con.print("触るとメニューに戻ります")
    power.feed()
    ui.event(MENU_TIMEOUT_MS)


def clock(cfg, usb=False, **kw):
    """run_clock。(USB 給電中か, 時計を出せたか) を返す。配置が壊れていたらエラーを出して戻る。"""
    try:
        return run_clock(cfg, usb, **kw), True
    except L.LayoutError as e:
        show_layout_error(e)
        return usb, False


def run_clock(cfg, usb=False, wake=False, clean=False):
    """時計を描いて電源を切る。USB 給電中なら起きたまま描き直し、触られたら戻る。

    wake はアラームで電源が入ったとき True（前回描いた絵が画面に残っている）。
    clean なら、まず前の画面の上にそのまま描いてから、もう一度描き直して残像を消す
    （設定画面・時計セイバーモードから始めたとき。時計になったことをすぐ見せるため）。
    配置のファイルが壊れていたら、何も描かずに LayoutError。
    """
    lay = prepare_layout(cfg)
    power.log("layout ready")
    image = load_image(cfg)
    face.load_fonts(cfg)
    power.log("loaded (image %s)" % image)
    soft = cfg.get("refresh") != "full"
    # 画面に出ている絵。点滅を減らすときは、変わるところ（文字盤のまわり・電池の行）だけを
    # 書き換える。電子ペーパーの制御チップ（IT8951）は電源を切ると今の画面を忘れるので、
    # 起きてから初めて書き換えるときは、その範囲に前の絵を描いて覚えさせてから描く
    # （face.update の prime）。この起動で一度描けば、チップは覚えている
    prev = None
    if wake and soft:
        last = power.last_frame()
        # 配置のファイルが書き換わっていたら、前の絵は描き直せないので画面全体を描く
        if last is not None and last[5] == lay["sig"]:
            prev = face.Frame(cfg, last[0], last[1], last[2], last[3], last[4])
    known = False
    known_all = False  # この起動で画面全体を描いたか
    # 時計セイバーモード・設定画面から始めたとき（人が待っている）は、天気の BLE を描き終わってから
    # 始める。描いている間に BLE が動くと、背景の展開などが遅くなる（1.0 秒が 1.5 秒になっていた）
    ble_later = clean
    cache_tried = False  # 背景の縮小キャッシュを（無ければ）作ったか。この起動で 1 回だけ
    while True:
        power.feed()
        ble = start_weather(cfg, ble_later)  # BLE はアドバタイズだけ始めて、時計は待たずに描く
        ble_later = False
        power.log("weather ready")
        start, end = window(cfg, usb)
        try:
            f = face.Frame(cfg, start, end, usb)
            power.log("frame ready")
            power.log("draw %s" % ("update" if (soft and prev is not None and f.day == prev.day) else "full"))
            if not soft or prev is None or f.day != prev.day:
                # 初めて・設定を変えた後・日付が変わったときは、画面全体をきれいに描く
                if clean:
                    # まず前の画面（ランチャーなど）の上にそのまま描いて、時計になったことをすぐ見せる。
                    # この 1 回目は急ぐので、日付・天気・電池などの行は描かず（quick。背景は描く）、
                    # 電子ペーパーも速いモード（fast）で書き換える。灰色は網点になり、前の画面の
                    # 残像も残るが、すぐ下で描き直す。
                    # そのあと全部入りの絵を quality（GC16）で描き直して、網点と前の画面の残像を消す。
                    # 黒→白に塗ってから描き直すと、描いている 3 秒ほどの間、画面が白いままになる。
                    # 描き直すなら、描いている間は 1 回目の絵が見えたままで、最後に一度ちらつくだけ
                    face.render(cfg, start, end, image, usb, "fast", quick=True, frame=f)
                    power.log("drawn (first)")
                    clean = False
                f = face.render(cfg, start, end, image, usb, "quality", frame=f)
                known_all = True
            else:
                # 毎時 0 分は、文字盤のまわりだけ点滅させて残像を消す
                clean = C.local(start)[4] == 0
                face.update(cfg, prev, f, image, not known and not clean, "quality" if clean else "text", power.log)
            prev = f
            known = True
            power.save_frame(f.start, f.end, f.usb, f.notes, f.weather, f.sig)
            power.log("drawn")
            if wake:
                power.watchdog_resets(False)
                wake = False
        except Exception as e:  # noqa: BLE001  描けなくても、眠らずに電池を使い切らないように
            log_error(e)
            prev = None
        if ble == "later":
            ble = begin_weather()  # 書き換わるのを待つ間に、スマホがつないでくる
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
        if prev is not None and not cache_tried:
            cache_tried = True
            make_bg_cache(image, lay)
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


def bar_on_top(layout_id):
    """設定画面のバーを上に出すか。配置が壊れていれば下。"""
    try:
        return face.bar_on_top(face.layout(layout_id))
    except L.LayoutError:
        return False


def preview(c, start, end, image, overlay):
    """設定 c の時計を描いて見せる。配置が壊れていれば、その知らせを描く。"""
    import ui

    try:
        face.layout(c["layout"])
    except L.LayoutError as e:
        face.set_rotation(False)
        ui.message(str(e), overlay)
        return
    face.render(c, start, end, image, False, "quality", overlay)


def pick_layout(cfg):
    """今の表示（アナログ・デジタル・言葉）の配置から選ぶ。"""
    import ui

    face.forget_layouts()  # ファイルを書き直したかもしれないので読み直す
    ids = L.ids(L.kind_of(cfg["layout"]) or "analog")
    if not ids:
        try:
            prepare_layout(cfg)
        except L.LayoutError as e:
            show_layout_error(e)  # ファイルごと壊れている
        return
    start, end = window(cfg, False)
    image = load_image(cfg)
    index = ids.index(cfg["layout"]) if cfg["layout"] in ids else 0

    def show(i, overlay):
        c = dict(cfg)
        c["layout"] = ids[i]
        face.load_fonts(c)
        preview(c, start, end, image, overlay)

    i = ui.pick(len(ids), index, show, lambda i: L.title(ids[i]),
                lambda i: bar_on_top(ids[i]), MENU_TIMEOUT_MS)
    if i is not None:
        set_layout(cfg, ids[i])


def set_layout(cfg, layout_id):
    """配置を変える。表示ごとに最後に選んだ配置を覚えておく（表示を切り替えて戻ったとき用）。"""
    cfg["layout"] = layout_id
    remembered = cfg.get("layouts")
    if not isinstance(remembered, dict):
        remembered = {}
    remembered[L.kind_of(layout_id)] = layout_id
    cfg["layouts"] = remembered
    C.save(cfg)


def next_style(cfg):
    """表示をアナログ → デジタル → 言葉 → … と切り替える。配置はその表示で前に選んだもの。

    配置のファイルが 1 つも無い表示は飛ばす。
    """
    styles = [k for k, name in L.STYLES]
    cur = L.kind_of(cfg["layout"]) or styles[0]
    remembered = cfg.get("layouts") if isinstance(cfg.get("layouts"), dict) else {}
    for step in range(1, len(styles)):
        style = styles[(styles.index(cur) + step) % len(styles)]
        ids = L.ids(style)
        if not ids:
            continue
        layout_id = remembered.get(style)
        if layout_id not in ids:
            layout_id = ids[0]
        set_layout(cfg, layout_id)
        return


def pick_font(cfg):
    """言葉の字体を、時計を描いて見せながら選ぶ。"""
    import ui

    fonts = face.font_list()
    ids = [fid for fid, name, sizes in fonts]
    cur = cfg.get("words_font") or "builtin"
    index = ids.index(cur) if cur in ids else 0
    start, end = window(cfg, False)
    image = load_image(cfg)
    on_top = bar_on_top(cfg["layout"])

    def show(i, overlay):
        c = dict(cfg)
        c["words_font"] = ids[i]
        face.load_fonts(c)
        preview(c, start, end, image, overlay)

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
    import ui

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
        preview(c, start, end, load_image(c), overlay)

    on_top = bar_on_top(cfg["layout"])
    i = ui.pick(len(paths), index, show, lambda i: C.image_name(paths[i]), lambda i: on_top,
                MENU_TIMEOUT_MS)
    if i is not None:
        cfg["background"] = paths[i]
        C.save(cfg)
        power.log("background saved")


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
    """設定画面。"start"・"home"・"timeout"（何もしないまま時間切れ）を返す。"""
    import ui

    clean = True  # 時計から開いたときは、画面全体を点滅させて残像を消してからメニューを描く
    while True:
        # 配置などを選ぶときに描いて見せる時計にも、残してある天気を出す
        power.log("settings")
        face.weather_cache = weather.load() if cfg.get("weather", True) else None
        face.set_rotation(False)
        power.log("settings: weather loaded")
        broken = None
        try:
            prepare_layout(cfg)
        except L.LayoutError as e:
            broken = e
        power.log("settings: layout ready")
        style = L.kind_of(cfg["layout"]) or "analog"
        words = style == "words"
        saver = saver_on()
        # (ラベル, すること)。言葉の表示のときだけ、字体と文字の色を選べる
        entries = [("時計を始める", "start")]
        if can_saver():
            entries.append(("時計セイバーモードを終了する" if saver else "時計セイバーモードをオンにする", "saver"))
        entries += [
            ("表示: " + L.style_name(style), "style"),
            ("配置: " + L.title(cfg["layout"]), "layout"),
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
        if broken is not None:
            status.append("配置が壊れています（時計を始めると詳しく出ます）")
        power.log("menu")
        i = ui.menu("時計", status, [e[0] for e in entries], MENU_TIMEOUT_MS, clean)
        clean = False
        if i is None:
            return "timeout"
        if i == -1:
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
        # 背景画像のフォルダが無ければ作る（端末ではフォルダを作れないため）。配置のファイルが
        # 無いか空なら、内蔵の配置を書き出す。
        # アラームで起きたときは microSD に触らないよう、ランチャーから起動したときだけ
        C.make_image_dir()
        drop_old_cache()
        L.ensure(power.log)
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
        usb, ok = clock(cfg, clean=True)  # 電池なら戻らない
        if ok and saver_on():
            leave()  # USB 給電中に触られた。時計セイバーモードなのでランチャーへ
            return
    elif core.resumed() and power.woke_by_alarm():
        # 描いている途中で固まっても、ウォッチドッグでリセットされてまたここへ来るように
        core.set_resume(APP_ID)
        power.start_watchdog()
        usb, ok = clock(cfg, wake=True)  # 電池なら戻らない
        if ok and saver_on():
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
        act = settings(cfg)
        # 配置が壊れたまま時間切れになったら、時計とエラーを行ったり来たりして電池を使い切らないよう
        # ランチャーへ戻る
        if act == "home" or (act == "timeout" and not layout_ok(cfg)):
            leave()
            return
        usb, ok = clock(cfg, usb, clean=True)
        if ok and saver_on():
            leave()
            return


def leave():
    """時計をやめてランチャーへ戻る支度（続きから起動しない・アラームを止める）。"""
    core.set_resume(None)
    power.disarm_alarm()


main()
