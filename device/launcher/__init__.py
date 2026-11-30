# m5-launcher: ランチャー本体の入口
#
# 起動を速くするため、ここでは最低限のモジュールだけを読み込む。
# 画面ごとの UI（ui_core2 / ui_paper）は、使う方だけを後から読み込む。
# ネットワーク関係のモジュールは、ランチャーでは一切読み込まない。

import M5

from . import core
from .core import home, device, app_dir, set_resume, resumed  # noqa: F401  アプリから使う API


def _grove_log_wanted():
    # grovelog を読み込む前に、設定に書いてあるかだけを安く調べる
    try:
        with open("/sd/config/launcher.json") as f:
            if "grove_log" not in f.read():
                return False
    except OSError:
        return False
    from .grovelog import enabled_in_config

    return enabled_in_config()


def main():
    # 続きから起動するアプリ（時計など）があれば、画面を消さずにそのまま起動する。
    # 電子ペーパーは電源を切っても前の画面が残っているので、消すと余計に点滅する。
    # RTC の割り込みの「鳴った」印も消さない（時計がアラームで起きたかを見分けるのに使う）
    resume = core.take_resume()
    if resume:
        M5.begin({"clear_display": False, "disable_rtc_irq": False})
    else:
        M5.begin()
    dev = core.device()
    sd_ok = core.mount_sd(dev)
    if sd_ok and _grove_log_wanted():
        # launcher.json に "grove_log": true があれば、print とエラーを Grove（Port A）へも流す。
        # アプリへ移っても続く（アプリは同じ実行の中で動くため）
        from . import grovelog

        grovelog.start()
        print("launcher: grove log on")
    if resume:
        app = core.find_app(resume, dev)
        print("launcher: resume", resume, "found" if app else "not found")
        if app is not None:
            core.launch(app, resume=True)
            return

    apps = core.list_apps(dev)
    print("launcher:", dev, "sd" if sd_ok else "no sd", [a["id"] for a in apps])

    if dev == "paper":
        from .ui_paper import run
    else:
        from .ui_core2 import run

    app = run(apps, dev, sd_ok)
    if app is not None:
        core.launch(app)
