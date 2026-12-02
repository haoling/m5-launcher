# ファイル: microSD のファイルを一覧で見て、削除・別のフォルダへの移動・リーダーで開く
#
# フォルダを触ると中に入る。ファイルを触るか、フォルダを長押しすると、できることを出す。
#   リーダーで開く        テキスト・画像（と EPUB・PDF・.m5b）。リーダーを閉じると（「ファイル一覧へ」）
#                         この画面に戻る
#   別のフォルダへ移動    移動先のフォルダを選んで「ここへ移動」
#   削除                  確かめてから消す。フォルダは中身ごと消す
# キーボードが無いので、名前の変更とフォルダを作ることはできない
# （よく使うフォルダは、各アプリが起動したときに作る）。
#
# 最後に見ていたフォルダは /sd/config/filer.json に残し、次はそこから始める。

import gc
import json
import os

import launcher

import browser
import ui

CONF = "/sd/config/filer.json"
READER_CONF = "/sd/config/reader.json"
READER_ID = "reader"

TEXT_EXTS = ("txt", "text", "md", "log", "csv", "json", "py", "ini")
READER_EXTS = TEXT_EXTS + ("epub", "pdf", "m5b", "jpg", "jpeg", "png", "bmp")

APP_ID = (launcher.app_dir() or "/filer").rsplit("/", 1)[-1]


def ext(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def load_json(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_json(path, data):
    try:
        try:
            os.mkdir("/sd/config")
        except OSError:
            pass
        with open(path, "w") as f:
            json.dump(data, f)
    except OSError as e:
        print("filer: save", path, e)


# ---------------------------------------------------------------- リーダーで開く


def reader_app():
    try:
        from launcher import core

        return core.find_app(READER_ID, launcher.device())
    except Exception:  # noqa: BLE001
        return None


def open_in_reader(path):
    """リーダーでファイルを開く。リーダーの「続きから開く」の印を付けて、続きから起動する
    仕組み（launcher.set_resume）でリーダーを起動する。戻り先にこのアプリを書いておくので、
    リーダーで「ファイル一覧へ」を選ぶと、この画面に戻る。"""
    if reader_app() is None:
        ui.alert(["リーダーが入っていません", "アプリ同期で入れてください"])
        return
    d = path.rsplit("/", 1)[0]
    st = load_json(READER_CONF)
    st["dir"] = d
    st["last"] = path
    st["open"] = True
    st["back"] = APP_ID
    save_json(READER_CONF, st)
    save_json(CONF, {"dir": d, "mark": path.rsplit("/", 1)[-1]})
    ui.message(["リーダーで開きます…"])
    launcher.set_resume(READER_ID)
    launcher.home(None)  # 再起動して、ランチャーの画面を出さずにリーダーが起動する（「リーダーで開きます…」は出してある）


# ---------------------------------------------------------------- 削除


def count_tree(path):
    """フォルダの中のファイルとフォルダの数 (ファイル, フォルダ)。"""
    files = dirs = 0
    try:
        it = list(os.ilistdir(path))
    except OSError:
        return 0, 0
    for ent in it:
        if ent[1] == 0x4000:
            dirs += 1
            f, d = count_tree(path + "/" + ent[0])
            files += f
            dirs += d
        else:
            files += 1
    return files, dirs


def remove_tree(path):
    for ent in list(os.ilistdir(path)):
        p = path + "/" + ent[0]
        if ent[1] == 0x4000:
            remove_tree(p)
        else:
            os.remove(p)
    os.rmdir(path)


def delete(path, folder):
    """確かめてから消す。消したら True。"""
    name = path.rsplit("/", 1)[-1]
    note = [path[len(browser.ROOT) :]]
    if folder:
        files, dirs = count_tree(path)
        if files or dirs:
            note.append("中のファイル %d 個・フォルダ %d 個もまとめて消えます" % (files, dirs))
        else:
            note.append("空のフォルダです")
    note.append("消したものは元に戻せません")
    i = ui.menu("「%s」を削除しますか？" % name, ["削除する", "やめる"], note=note)
    if i != 0:
        return False
    ui.message(["削除しています…"])
    try:
        if folder:
            remove_tree(path)
        else:
            os.remove(path)
    except OSError as e:
        ui.alert(["削除できませんでした", str(e)], name)
        return False
    return True


# ---------------------------------------------------------------- 移動


def move(path, folder):
    """移動先を選ばせて移す。移したら移動先のフォルダを、やめたら None を返す。"""
    src_dir, name = path.rsplit("/", 1)
    b = browser.Browser(pick=True, exclude=path if folder else None, src_dir=src_dir)
    dest = b.choose(src_dir)
    if dest is None:
        return None
    if dest == path or dest.startswith(path + "/"):
        ui.alert(["フォルダをその中へは移せません"], name)
        return None
    to = dest + "/" + name
    if browser.exists(to):
        ui.alert(["移動先に同じ名前のものがあります", to[len(browser.ROOT) :]], name)
        return None
    try:
        os.rename(path, to)
    except OSError as e:
        ui.alert(["移動できませんでした", str(e)], name)
        return None
    return dest


# ---------------------------------------------------------------- 操作の選択


def actions(path, folder):
    """ファイル（フォルダ）でできることを選ばせる。("open" / "moved" / "deleted" / None, フォルダ)"""
    name = path.rsplit("/", 1)[-1]
    note = [path[len(browser.ROOT) :]]
    if folder:
        items = ["開く", "別のフォルダへ移動", "削除", "やめる"]
        disabled = ()
    else:
        try:
            note.append("大きさ: " + browser.human(os.stat(path)[6]))
        except OSError:
            pass
        items = ["リーダーで開く", "別のフォルダへ移動", "削除", "やめる"]
        disabled = () if ext(name) in READER_EXTS else (0,)
    i = ui.menu(name, items, disabled=disabled, note=note)
    if i == 0:
        if folder:
            return "enter", path
        open_in_reader(path)  # 戻ってこない
        return None, None
    if i == 1:
        dest = move(path, folder)
        return ("moved", dest) if dest else (None, None)
    if i == 2:
        return ("deleted", None) if delete(path, folder) else (None, None)
    return None, None


def main():
    ui.screen()
    if not browser.is_dir(browser.ROOT):
        ui.alert(["microSD が見つかりません"], "ファイル")
        return
    conf = load_json(CONF)
    d = conf.get("dir") or browser.ROOT
    mark = conf.get("mark")
    b = browser.Browser()
    while True:
        gc.collect()
        r = b.choose(d, mark)
        d = b.dir
        if r is None:
            break
        _, path, folder = r
        mark = path.rsplit("/", 1)[-1]
        what, where = actions(path, folder)
        if what == "enter":
            d, mark = where, None
        elif what in ("deleted", "moved"):
            mark = None
    save_json(CONF, {"dir": d})


main()
launcher.home()
