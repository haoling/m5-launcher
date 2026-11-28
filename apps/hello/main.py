# サンプルアプリ: 画面に挨拶を出して、ボタン／タッチでランチャーへ戻る
#
# アプリの作法:
#   - このファイル（main.py）が上から実行される
#   - 終わればランチャーへ戻る（launcher.home() を呼んでもよい）
#   - カレントディレクトリはアプリのディレクトリになっている

import M5
import launcher
from launcher.console import Console

con = Console(title="Hello")
con.print("こんにちは、" + launcher.device() + "！")
con.print("")
con.print("このアプリは " + launcher.app_dir() + " から")
con.print("起動されました。")
con.print("")
con.print("押す/触るとランチャーへ戻ります")
con.wait_input()
