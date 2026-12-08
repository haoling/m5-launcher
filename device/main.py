# main.py (m5-launcher)
#
# 起動の入口。重いモジュールは読み込まず、ランチャー本体へ渡すだけ。
# REPL を使いたいときは、起動直後に Ctrl-C を送れば止まる
# （mpremote は接続時に自動で送る）。
#
# ファームにはランチャー本体が入っていない。初めて起動したとき（launcher/ が無いとき）や、
# 読み込めないほど壊れているときは、installer.py が Wi-Fi で配信元から取ってくる。

import sys
import time

# 起動の時刻（ミリ秒はファームが動き始めてから。firmware/boot-trace.sh・tools/boottime.py を参照）
print("boot: [%d] main.py" % time.ticks_ms())

# UIFlow2 の sys.path の先頭は ''（カレントディレクトリ）。このままだと
# launcher パッケージの __path__ が相対パス "launcher" になり、アプリ起動時に
# os.chdir() した後で launcher.console などのサブモジュールが見つからなくなる。
# 先に絶対パスへ置き換えておく。
sys.path[:] = ["/flash" if p in ("", ".") else p for p in sys.path]

try:
    import launcher
except KeyboardInterrupt:
    raise
except Exception as e:  # noqa: BLE001  無い（初回起動）・更新の途中で壊れた
    print("main: launcher not available:", e)
    launcher = None

if launcher is None:
    import installer

    installer.main()
else:
    launcher.main()
