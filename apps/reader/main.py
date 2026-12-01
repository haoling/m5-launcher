# リーダー: テキスト・EPUB・PDF・画像を読む
#
# microSD のファイルを一覧から選んで開く。
#   テキスト（.txt など）  UTF-8 / Shift_JIS / UTF-16 を自動で見分ける。青空文庫のルビは外す
#   EPUB                   本文と挿絵。画像だけの本（マンガ）も読める
#   PDF                    スキャンした本は画像で、文字の PDF は文字を取り出して流し直す
#   画像（JPEG / PNG / BMP） 同じフォルダの画像を前後にめくれる
#
# 画面の右 1/3 を触ると前のページ、左 2/3 を触ると次のページ。長押しでメニュー。
# 読んでいた位置は /sd/config/reader.json に残り、次に開くと続きから読める。
# 本や画像を開いたまま電源を切ったりランチャーへ戻ったりすると、次にリーダーを
# 起動したとき、一覧を出さずにその本（画像）の続きから開く。
# 読書画面の右上の電源ボタンは、ランチャーの電源ボタンと同じ動き（時計セイバーモードの間は
# 時計の絵になり、電源を切る代わりに時計を起動する）。
#
# ほかのアプリ（ファイル）から開かれたとき: そのアプリが reader.json に "back"（アプリの id）を
# 書いてから、続きから起動する仕組みでリーダーを起動する。このときは「ファイル一覧へ」で
# リーダーの一覧ではなく、そのアプリに戻る。
#
# 起動したとき /sd/books が無ければ作る（端末ではフォルダを作れないため）。

import gc
import os

import launcher

import browser
import images
import state
import ui
import viewer


def start_dir():
    d = state.get("dir")
    if d and browser.is_dir(d):
        return d
    if browser.is_dir("/sd/books"):
        return "/sd/books"
    return browser.ROOT


def exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def makedirs(path):
    cur = ""
    for part in path.strip("/").split("/"):
        cur += "/" + part
        if not browser.is_dir(cur):
            try:
                os.mkdir(cur)
            except OSError as e:
                print("reader: mkdir", cur, e)
                return


def go_back(app_id):
    """リーダーを開いたアプリへ戻る（続きから起動する仕組みで、再起動してそのアプリを起動する）。"""
    try:
        launcher.set_resume(app_id)
    except Exception as e:  # noqa: BLE001
        print("reader: back", e)
    launcher.home()


def open_file(path):
    """本か画像を開く。戻り先（"list" / "home"）を返す。"""
    d, name = path.rsplit("/", 1)
    state.put("dir", d)
    state.put("last", path)
    # 開いている間に電源を切ったりランチャーへ戻ったりしたら、次はここから再開する。
    # 印（open）はページを出せてから付ける（読み込み中に落ちる本で、起動のたびに落ちないように）
    state.put("open", False)
    state.save()
    if images.is_image_name(name):
        where, _ = viewer.view_images(d, name)
    else:
        where = viewer.read_book(path)
    if where == "list":
        state.put("open", False)
    state.save()
    gc.collect()
    return where


def main():
    ui.screen()
    if not browser.is_dir(browser.ROOT):
        ui.message(["microSD が見つかりません", "", "触るとランチャーへ戻ります"], "リーダー")
        ui.wait_release()
        ui.event()
        return
    makedirs("/sd/books")
    last = state.get("last") or ""
    # ほかのアプリから開かれたなら、閉じたらそのアプリへ戻る（印は 1 回きり）
    back = state.get("back")
    if back:
        state.put("back", None)
        state.save()
    # 前回、読んでいる途中で終わっていたら、一覧を出さずにその続きから開く
    if state.get("open") and last and exists(last):
        where = open_file(last)
        if where == "home":
            launcher.home()
        if back:
            go_back(back)
    elif back:
        ui.message(["ファイルが見つかりません", last], "リーダー")
        ui.wait_release()
        ui.event()
        go_back(back)
    d = start_dir()
    last = state.get("last") or ""
    mark = last.rsplit("/", 1)[-1] if last.rsplit("/", 1)[0] == d else None
    while True:
        # 画面の向きを変えたかもしれないので、一覧は毎回その大きさで作る
        path = browser.Browser().choose(d, mark)
        if path is None:
            break
        d, mark = path.rsplit("/", 1)
        if open_file(path) == "home":
            break
        last = state.get("last") or path
        d, mark = last.rsplit("/", 1)
    launcher.home()


main()
