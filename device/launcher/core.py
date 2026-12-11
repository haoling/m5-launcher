# m5-launcher: 端末の判別・microSD・アプリ一覧・起動
#
# アプリの置き場所:
#   /flash/apps/<id>/   内蔵アプリ（同期アプリなど。ランチャーと一緒に配信元から入る）
#   /sd/apps/<id>/      microSD 上のアプリ（同期アプリが配信元から入れる）
# 同じ id のアプリが両方にある場合は microSD 側を優先する。
#
# 各アプリのディレクトリには app.json と、起動ファイル（既定は main.py）を置く。

import M5
import gc
import json
import os
import sys

FLASH_APPS = "/flash/apps"
SD_APPS = "/sd/apps"
SD_MOUNT = "/sd"

_NVS_NS = "m5launcher"
_current_app = None


# ---------------------------------------------------------------- 端末


def device():
    """端末の種類を "core2" / "paper" で返す。それ以外は "unknown"。"""
    b = M5.getBoard()
    if b == M5.BOARD.M5StackCore2:
        return "core2"
    if b == M5.BOARD.M5Paper:
        return "paper"
    return "unknown"


# ---------------------------------------------------------------- microSD

# microSD は画面と同じ SPI バスにつながっているため、画面の初期化
# （M5.begin）の後にマウントする。SPI ホストの割り当てが版によって
# 違っても動くよう、候補を順に試す。
_SD_PINS = {
    "core2": dict(sck=18, miso=38, mosi=23, cs=4),
    "paper": dict(sck=14, miso=13, mosi=12, cs=4),
}


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def _is_dir(path):
    try:
        return os.stat(path)[0] & 0x4000 != 0
    except OSError:
        return False


def mark(what):
    """起動の節目の時刻を出す（ミリ秒はファームが動き始めてから。tools/boottime.py で見る）。"""
    import time

    print("boot: [%d] %s" % (time.ticks_ms(), what))


def mount_sd(dev=None):
    if _is_dir(SD_APPS) or "sd" in os.listdir("/"):
        print("sd: already mounted")
        return True
    pins = _SD_PINS.get(dev or device())
    if pins is None:
        return False
    import machine

    for slot in (2, 3):
        try:
            sd = machine.SDCard(slot=slot, width=1, freq=20000000, **pins)
            os.mount(sd, SD_MOUNT)
            print("sd: mounted on slot", slot)
            return True
        except Exception as e:  # noqa: BLE001  カードなし・初期化失敗
            print("sd: slot", slot, "failed:", e)
    return False


# ---------------------------------------------------------------- アプリ一覧


def _load_app(base, name):
    d = base + "/" + name
    try:
        with open(d + "/app.json") as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    meta["id"] = meta.get("id") or name
    meta["dir"] = d
    meta.setdefault("name", name)
    meta.setdefault("entry", "main.py")
    meta.setdefault("icon", "icon.png")
    return meta


def list_apps(dev):
    """この端末で動くアプリの一覧を返す（表示順に並べ替え済み）。"""
    apps = {}
    for base in (FLASH_APPS, SD_APPS):  # 後から読んだ microSD 側が上書きする
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for name in names:
            if name.startswith("."):
                continue
            meta = _load_app(base, name)
            if meta is None:
                continue
            devs = meta.get("devices")
            if devs and dev not in devs:
                continue
            apps[meta["id"]] = meta
    result = list(apps.values())
    result.sort(key=lambda a: (a.get("order", 100), a["name"]))
    return _apply_layout(result)


# ---------------------------------------------------------------- 並び順と非表示
#
# /sd/config/apps.json でアプリの並び順と非表示を決める:
#   {"apps": [{"id": "sync", "name": "アプリ同期", "hidden": false}, ...]}
# - 配列の順に表示する。"hidden": true のアプリは出さない。
# - 配列に無いアプリは、app.json の order の順で後ろに足して表示し、ファイルを書き直す。
#   app.json に "hidden": true があるアプリは、足すときに非表示にする（試験用のアプリなど）。
# - 配列にあって今は入っていないアプリは、設定を残したまま飛ばす。
# - "name" は人が読むためのもので、読むときは使わない（書き直すときに今の名前にする）。
# - 要素は "sync" のような文字列だけでもよい（書き直すと上の形になる）。

LAYOUT_FILE = SD_MOUNT + "/config/apps.json"


def _load_layout():
    """[{"id": ..., ...}, ...] を返す。ファイルが無いか壊れていれば None。"""
    try:
        with open(LAYOUT_FILE) as f:
            conf = json.load(f)
    except (OSError, ValueError):
        return None
    items = conf.get("apps") if isinstance(conf, dict) else conf
    if not isinstance(items, list):
        return None
    result = []
    seen = set()
    for it in items:
        if isinstance(it, str):
            it = {"id": it}
        if not isinstance(it, dict) or not isinstance(it.get("id"), str):
            continue
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        result.append(it)
    return result


def _entry_json(it):
    # MicroPython の dict は順番を保たないので、id・name・hidden の順に自分で並べる
    parts = ['"id": ' + json.dumps(it["id"])]
    if "name" in it:
        parts.append('"name": ' + json.dumps(it["name"]))
    parts.append('"hidden": ' + ("true" if it.get("hidden") else "false"))
    for k in sorted(it):
        if k not in ("id", "name", "hidden"):
            parts.append(json.dumps(k) + ": " + json.dumps(it[k]))
    return "{" + ", ".join(parts) + "}"


def _save_layout(items):
    if not _is_dir(SD_MOUNT):
        return
    try:
        os.mkdir(SD_MOUNT + "/config")
    except OSError:
        pass
    text = '{\n  "apps": [\n    ' + ",\n    ".join(_entry_json(it) for it in items) + "\n  ]\n}\n"
    try:
        with open(LAYOUT_FILE, "w") as f:
            f.write(text)
        print("launcher: wrote", LAYOUT_FILE)
    except OSError as e:
        print("launcher: cannot write", LAYOUT_FILE, e)


def _apply_layout(apps):
    """apps（order 順）を apps.json の順に並べ替え、非表示のものを除く。"""
    if not _is_dir(SD_MOUNT):
        return apps  # microSD が無ければ設定も無いので、そのまま
    items = _load_layout()
    changed = items is None
    if items is None:
        items = []
    by_id = {a["id"]: a for a in apps}
    listed = set()
    for it in items:
        listed.add(it["id"])
        a = by_id.get(it["id"])
        if a is not None and it.get("name") != a["name"]:
            it["name"] = a["name"]
            # 名前だけの違いでは書き直さない（毎回書かないように）
    for a in apps:
        if a["id"] not in listed:
            items.append({"id": a["id"], "name": a["name"], "hidden": a.get("hidden") is True})
            changed = True
    if changed:
        _save_layout(items)
    result = []
    for it in items:
        a = by_id.get(it["id"])
        if a is not None and not it.get("hidden"):
            result.append(a)
    return result


# ---------------------------------------------------------------- 最後に起動したアプリ


def get_last():
    import esp32

    buf = bytearray(64)
    try:
        n = esp32.NVS(_NVS_NS).get_blob("last", buf)
    except OSError:
        return None
    return buf[:n].decode()


def set_last(app_id):
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    if app_id:
        nvs.set_blob("last", app_id.encode())
    else:
        try:
            nvs.erase_key("last")
        except OSError:
            pass
    nvs.commit()


# ---------------------------------------------------------------- 次の起動で続けるアプリ
#
# 時計のように「電源を切って、RTC のアラームで電源が入ったら続きをする」アプリのため。
# set_resume(id) しておくと、次に電源が入ったときランチャーの画面を出さずにそのアプリを
# 起動する（画面も消さない）。起動するときに消すので、毎回 set_resume し直すこと
# （アプリが落ち続けても、次の起動では普通のランチャーに戻れるように）。


def set_resume(app_id):
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    if app_id:
        nvs.set_blob("resume", app_id.encode())
    else:
        try:
            nvs.erase_key("resume")
        except OSError:
            return
    nvs.commit()


def take_resume():
    """続けるアプリの id を返し、記録は消す。無ければ None。"""
    import esp32

    buf = bytearray(64)
    try:
        n = esp32.NVS(_NVS_NS).get_blob("resume", buf)
    except OSError:
        return None
    set_resume(None)
    return buf[:n].decode() or None


def find_app(app_id, dev):
    """id のアプリを探す（microSD を優先）。見つからないか、この端末で動かなければ None。"""
    for base in (SD_APPS, FLASH_APPS):
        meta = _load_app(base, app_id)
        if meta is not None:
            devs = meta.get("devices")
            return None if devs and dev not in devs else meta
    return None


# ---------------------------------------------------------------- 電源ボタンの代わりに起動するアプリ（セイバー）
#
# 時計の「時計セイバーモード」のため。set_saver(id) しておくと、ランチャーとリーダーの電源ボタンが
# そのアプリのアイコン（時計）に変わり、触ると電源を切る代わりにそのアプリを起動する。
# 起動は set_resume の仕組みで行い、アプリは take_saver_start() で「電源ボタンの代わりに起動された」
# と分かる。


def saver():
    """セイバーのアプリの id。無ければ None。NVS だけを読む（microSD は読まない）ので、描画中でも呼べる。"""
    import esp32

    buf = bytearray(64)
    try:
        n = esp32.NVS(_NVS_NS).get_blob("saver", buf)
    except OSError:
        return None
    return buf[:n].decode() or None


def set_saver(app_id):
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    if app_id:
        nvs.set_blob("saver", app_id.encode())
    else:
        try:
            nvs.erase_key("saver")
        except OSError:
            return
    nvs.commit()


def start_saver(direct=False):
    """電源を切る代わりにセイバーのアプリを起動する（再起動して、続きとして起動する）。

    セイバーが無いか、アプリが見つからなければ False を返す（呼んだ側は普通に電源を切る）。
    見つかれば戻らない。
    direct なら再起動せず、アプリ（find_app の dict）を返す。呼んだ側は UI を抜けてから
    launch(app, resume=True) で起動する。再起動（ファームの起動・M5.begin・microSD）を
    挟まない分だけ速い。アプリの中からは、SaverStart で launch まで抜けてから起動する
    （launch がアプリの読み込んだモジュールを手放してから起動するので、メモリは足りる）。
    """
    app_id = saver()
    if not app_id:
        return False
    app = find_app(app_id, device())
    if app is None:
        set_saver(None)  # アプリが消されていたら、セイバーをやめる
        return False
    import esp32
    import machine

    nvs = esp32.NVS(_NVS_NS)
    nvs.set_i32("saver_go", 1)
    nvs.commit()
    if direct:
        return app
    set_resume(app_id)
    grove_flush()
    mark("reset")
    machine.reset()


class SaverStart(BaseException):
    """アプリの中で時計セイバーモードの電源ボタンが押された（args[0] はセイバーのアプリの dict）。

    再起動せずにアプリを抜けて、launch() が続けてセイバーのアプリを起動する。アプリが
    except Exception で受けてしまわないよう、SystemExit と同じく BaseException から作る。
    """


def in_app():
    """アプリを実行している最中なら True（launch の中）。"""
    return _current_app is not None


def take_saver_start():
    """電源ボタンの代わりに起動されたなら True（印は消す）。"""
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    try:
        go = nvs.get_i32("saver_go")
    except OSError:
        return False
    nvs.erase_key("saver_go")
    nvs.commit()
    return go == 1


def saver_power_on():
    """セイバーのアプリ（時計）が出ている間に、電源ボタン（か USB）で電源を入れたなら True。

    そのときはアプリを起動せずにランチャーを出す。以前はアプリ（時計）を起動してから、アプリが
    「アラームではない」と見てランチャーへ戻していたが、それだと再起動を挟んで起動を 2 回する
    ことになり、ランチャーが出るまで 6 秒ほど余計にかかっていた。
    M5Paper の RTC（BM8563）の「アラームが鳴った」印で見分ける。鳴っていなければアラームを止める
    （アプリの leave() と同じ）。M5.begin() の後、続きから起動する前に呼ぶ。
    分からないとき（古いファームで印が消されている・ウォッチドッグのリセットなど）は False を返し、
    これまでどおりアプリに任せる。
    """
    import esp32
    import machine

    try:
        if machine.reset_cause() != machine.PWRON_RESET:
            return False  # 時計ボタン（machine.reset）やウォッチドッグでの再起動
        try:
            if esp32.NVS(_NVS_NS).get_i32("saver_go") == 1:
                return False
        except OSError:
            pass
        i2c = machine.I2C(1, scl=machine.Pin(22), sda=machine.Pin(21), freq=100000)
        ctl = i2c.readfrom_mem(0x51, 0x01, 1)[0]
        if not ctl & 0x02 or ctl & 0x08:
            return False  # 割り込みの設定ごと消されている（古いファーム）か、アラームが鳴った
        i2c.writeto_mem(0x51, 0x01, b"\x00")  # アラームを止める
        return True
    except Exception as e:  # noqa: BLE001
        print("launcher: saver power on:", e)
        return False


_resumed = False


def resumed():
    """set_resume で続きとして起動されたなら True（ランチャーから選んだときは False）。"""
    return _resumed


# ---------------------------------------------------------------- 起動と終了


def app_dir():
    """実行中のアプリのディレクトリ（アプリから使う）。"""
    return _current_app["dir"] if _current_app else None


_AUTO = object()


def home(msg=_AUTO):
    """ランチャーに戻る。状態を残さないよう再起動する。

    再起動には数秒かかり、その間は画面が変わらないので、触ったのが伝わったか分からない。
    そこで再起動の前に msg を画面の真ん中に出す。既定は「ランチャーへ戻ります…」
    （set_resume で続きのアプリが決まっていれば「再起動します…」）。
    自分で「〜します」と出してから呼ぶときは msg=None で出さない。
    """
    import machine

    if msg is _AUTO:
        msg = "再起動します…" if _resume_pending() else "ランチャーへ戻ります…"
    if msg:
        try:
            from . import gfx

            gfx.modal(msg)
        except Exception as e:  # noqa: BLE001  表示に失敗しても再起動はする
            print("launcher: home modal", e)
    grove_flush()
    mark("reset")
    machine.reset()


def clean_screen(redraw=None):
    """画面全体をきれいにする（「画面をきれいにする」ボタン用。gfx.clean_button で描く）。

    電子ペーパーの画面全体を黒→白で塗り直して残像を消してから、
    - redraw（引数なしの関数）を渡したら、それを呼んで今の画面を描き直す。アプリの状態はそのまま。
    - 渡さなければ、今のアプリを起動し直す（M5.begin で画面の制御チップも初期化し直す）。
      アプリが残していない状態は失われるので、途中の状態が大事なアプリは redraw を渡すこと。
      保存しておきたいものがあれば、呼ぶ前に保存しておく。
    """
    from . import gfx

    gfx.flash()
    if redraw is not None:
        redraw()
        return
    import machine

    if _current_app:
        _set_nvs("relaunch", _current_app["id"])
    grove_flush()
    mark("reset")
    machine.reset()


def power_off(rect=None):
    """電源を切る（アプリの電源ボタン用。gfx.power_button で描く）。戻らない。

    M5Paper はランチャーの電源ボタンと同じ（終了画面を出して切る。時計セイバーモードなら、
    代わりに時計を起動する）。rect は押された電源ボタンの位置 (x, y, w, h)（反転して見せる）。
    保存しておきたいものがあれば、呼ぶ前に保存しておく。
    """
    if device() == "paper":
        from .ui_paper import _shutdown

        _shutdown(rect=rect)
    grove_flush()
    M5.Power.powerOff()


def _set_nvs(key, value):
    import esp32

    nvs = esp32.NVS(_NVS_NS)
    if value:
        nvs.set_blob(key, value.encode())
    else:
        try:
            nvs.erase_key(key)
        except OSError:
            return
    nvs.commit()


def take_relaunch():
    """clean_screen で起動し直すアプリの id を返し、記録は消す。無ければ None。"""
    import esp32

    buf = bytearray(64)
    try:
        n = esp32.NVS(_NVS_NS).get_blob("relaunch", buf)
    except OSError:
        return None
    _set_nvs("relaunch", None)
    return buf[:n].decode() or None


def _resume_pending():
    try:
        import esp32

        buf = bytearray(64)
        return esp32.NVS(_NVS_NS).get_blob("resume", buf) > 0
    except Exception:  # noqa: BLE001
        return False


def grove_flush():
    """Grove ログの送り箱に残っている分を送り切る（電源を切る・再起動する直前に呼ぶ）。"""
    try:
        from . import grovelog

        grovelog.flush()
    except Exception:  # noqa: BLE001
        pass


def launch(app, resume=False):
    """アプリを実行する。終わったらランチャーへ戻る。

    resume なら set_resume の続きとして起動する（画面は消さない）。
    """
    global _current_app, _resumed
    _current_app = app
    _resumed = resume
    if not resume:
        set_last(app["id"])

    # アプリや _show_error が使うサブモジュールは chdir の前に読み込んでおく
    # （launcher が相対パスで読み込まれていると、chdir 後は見つからないため）
    from . import console  # noqa: F401

    d = app["dir"]
    entry = app["entry"]
    before = set(sys.modules)
    sys.path.insert(0, d)
    os.chdir(d)
    if not resume:
        M5.Lcd.clear()
    import time

    t = time.ticks_ms()
    gc.collect()
    print("launcher: gc %d ms, free %d" % (time.ticks_diff(time.ticks_ms(), t), gc.mem_free()))

    saver_app = None
    mark("launch " + app["id"])
    try:
        if entry.endswith(".py") and _exists(entry):
            with open(entry) as f:
                src = f.read()
            g = {"__name__": "__main__", "__file__": d + "/" + entry}
            exec(src, g)
        else:
            # .mpy は exec できないので、モジュールとして読み込む。配信元は main.py を main.mpy に
            # コンパイルして配るので（デバッグモードでなければ）、entry が .py でも .mpy を探す
            __import__(entry.rsplit(".", 1)[0])
    except SaverStart as e:
        saver_app = e.args[0]
    except KeyboardInterrupt:
        # REPL（mpremote など）から止めたときは、そのまま REPL に落とす
        raise
    except SystemExit:
        pass
    except Exception as e:  # noqa: BLE001
        _show_error(app, e)
    if saver_app is not None:
        # アプリの中で時計セイバーモードの電源ボタンが押された。再起動せずに時計を起動する。
        # アプリが読み込んだモジュールを手放す（名前もぶつかる。どのアプリも入口は main）
        for name in list(sys.modules):
            if name not in before:
                del sys.modules[name]
        try:
            sys.path.remove(d)
        except ValueError:
            pass
        _current_app = None
        gc.collect()
        print("launcher: saver from", app["id"], "without reset")
        launch(saver_app, resume=True)
        return
    home()


def _show_error(app, e):
    import io

    buf = io.StringIO()
    sys.print_exception(e, buf)
    text = buf.getvalue()
    print(text)
    try:
        with open(SD_MOUNT + "/launcher_error.txt", "w") as f:
            f.write(app["id"] + "\n" + text)
    except OSError:
        pass

    from .console import Console

    c = Console(title="エラー: " + app["name"])
    for line in text.split("\n")[-12:]:
        c.print(line)
    c.print("")
    c.print("押す/触るとランチャーへ戻ります")
    c.wait_input()
