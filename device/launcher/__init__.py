# m5-launcher: ランチャー本体の入口
#
# 起動を速くするため、ここでは最低限のモジュールだけを読み込む。
# 画面ごとの UI（ui_core2 / ui_paper）は、使う方だけを後から読み込む。
# ネットワーク関係のモジュールは、ランチャーでは一切読み込まない。

import M5

from . import core
from .core import home, device, app_dir, set_resume, resumed, grove_flush, clean_screen  # noqa: F401  アプリから使う API
from .core import saver, set_saver, start_saver, take_saver_start  # noqa: F401  時計セイバーモード
from .core import auto_off, activity, on_auto_off  # noqa: F401  オートパワーオフ（autooff.py）


def _escape_held():
    """M5Paper のダイヤルの上（G37）か下（G39）が押されていれば True。M5.begin() の前に読む。"""
    try:
        import machine

        return any(machine.Pin(p, machine.Pin.IN).value() == 0 for p in (37, 39))
    except Exception:  # noqa: BLE001
        return False


def main():
    # 続きから起動するアプリ（時計など）があれば、画面を消さずにそのまま起動する。
    # 電子ペーパーは電源を切っても前の画面が残っているので、消すと余計に点滅する。
    # RTC の割り込みの「鳴った」印も消さない（時計がアラームで起きたかを見分けるのに使う）
    resume = core.take_resume()
    # 「画面をきれいにする」でアプリを起動し直すとき（core.clean_screen）は、ランチャーを出さずに起動する。
    # 記録は使わなくても毎回ここで消す（次の起動まで残らないように）
    relaunch = core.take_relaunch()
    escape = _escape_held() if (resume or relaunch) else False
    if resume and escape:
        # 非常口: ダイヤルの上か下を押したまま起動したら、続きから起動せずにランチャーを出す
        # （続きから起動するアプリが固まって抜けられなくなったとき用）
        print("launcher: resume", resume, "skipped (dial held)")
        resume = None
    from . import grovelog

    cfg = {}
    if resume:
        cfg["clear_display"] = False
        cfg["disable_rtc_irq"] = False
    if grovelog.enabled():
        # Grove ログの送信がオンなら、Grove の 5V を出さない（M5.begin は既定で出すため）
        cfg["output_power"] = False
    if cfg:
        M5.begin(cfg)
    else:
        M5.begin()
    dev = core.device()
    if resume and dev == "paper" and resume == core.saver() and core.saver_power_on():
        # 時計セイバーモードで時計を出しているときに電源を入れた。時計を起動せず（再起動を
        # 挟まず）にランチャーを出す。M5.begin で消さなかった画面はここで消す
        print("launcher: power on in saver mode, skip", resume)
        resume = None
        M5.Lcd.clear()
    sd_ok = core.mount_sd(dev)
    # 本体の設定（本体情報アプリで切り替える）がオンなら、print とエラーを Grove（Port A）へも
    # 流す。アプリへ移っても続く（アプリは同じ実行の中で動くため）
    if grovelog.start():
        print("launcher: grove log on")
    if dev == "paper":
        # 一定時間操作が無ければ、電源ボタンと同じように電源を切る（アプリへ移っても続く）
        from . import autooff

        autooff.start()
    if resume:
        app = core.find_app(resume, dev)
        print("launcher: resume", resume, "found" if app else "not found")
        if app is not None:
            core.launch(app, resume=True)
            return

    if relaunch and not escape:  # ダイヤルを押したままなら非常口としてランチャーを出す
        app = core.find_app(relaunch, dev)
        print("launcher: relaunch", relaunch, "found" if app else "not found")
        if app is not None:
            core.launch(app)
            return

    apps = core.list_apps(dev)
    print("launcher:", dev, "sd" if sd_ok else "no sd", [a["id"] for a in apps])

    if dev == "paper":
        from .ui_paper import run
    else:
        from .ui_core2 import run

    app = run(apps, dev, sd_ok)
    if app is not None:
        # 時計セイバーモードの電源ボタンなら、続きとして起動する（ui_paper の _shutdown）
        core.launch(app, resume=app.get("resume", False))
