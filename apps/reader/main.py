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

import gc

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


def main():
    ui.screen()
    if not browser.is_dir(browser.ROOT):
        ui.message(["microSD が見つかりません", "", "触るとランチャーへ戻ります"], "リーダー")
        ui.wait_release()
        ui.event()
        return
    br = browser.Browser()
    d = start_dir()
    last = state.get("last") or ""
    mark = last.rsplit("/", 1)[-1] if last.rsplit("/", 1)[0] == d else None
    while True:
        path = br.choose(d, mark)
        if path is None:
            break
        d, mark = path.rsplit("/", 1)
        state.put("dir", d)
        state.put("last", path)
        state.save()
        if images.is_image_name(mark):
            where, mark = viewer.view_images(d, mark)
            state.put("last", d + "/" + mark)
            state.save()
        else:
            where = viewer.read_book(path)
        gc.collect()
        if where == "home":
            break
    launcher.home()


main()
