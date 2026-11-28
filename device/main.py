# main.py (m5-launcher)
#
# 起動の入口。重いモジュールは読み込まず、ランチャー本体へ渡すだけ。
# REPL を使いたいときは、起動直後に Ctrl-C を送れば止まる
# （mpremote は接続時に自動で送る）。

import sys

# UIFlow2 の sys.path の先頭は ''（カレントディレクトリ）。このままだと
# launcher パッケージの __path__ が相対パス "launcher" になり、アプリ起動時に
# os.chdir() した後で launcher.console などのサブモジュールが見つからなくなる。
# 先に絶対パスへ置き換えておく。
sys.path[:] = ["/flash" if p in ("", ".") else p for p in sys.path]

import launcher  # noqa: E402

launcher.main()
