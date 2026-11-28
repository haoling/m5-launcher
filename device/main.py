# main.py (m5-launcher)
#
# 起動の入口。重いモジュールは読み込まず、ランチャー本体へ渡すだけ。
# REPL を使いたいときは、起動直後に Ctrl-C を送れば止まる
# （mpremote は接続時に自動で送る）。

import launcher

launcher.main()
