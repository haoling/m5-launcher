# Kindle 用の同期アプリ: Pages から実行環境とアプリを取ってきて、本棚に 1 冊ずつ並べる。
#
# - 実行環境（micropython・runtime/・run.sh）: <repo>/kindle/files.txt（「sha256 大きさ パス」の行）
# - アプリ: <repo>/apps/index.json のうち、devices に "kindle" があるものだけ（.py のまま入れる）
# - 本棚: M5 ランチャー 1 冊だけ（/mnt/us/documents/m5k_home.sh）。アプリはランチャーの中に並ぶ
#   （名前・並び順などを installed.json に書いておく）。前の版が並べたアプリごと・本ごとの本は消す
#   消えたアプリは、ファイルを消す（進み具合 sd/ は残す）
# - 配信元は /sd/config/kindle.json の {"repo": "https://<user>.github.io/<repo>/"} で変えられる。
#   環境変数 M5K_REPO があればそちらを使う（sync-run.sh がマージ前の run から同期するときの 1 回だけ）
# - 環境変数 M5K_NO_WAIT があれば、終わっても触るのを待たずに戻る（SSH から動かすとき）
#
# 静的リンクの micropython は HTTPS も名前解決もできないので、取ってくるのは Kindle の curl に任せる。
import binascii
import hashlib
import json
import os

import M5
from launcher import gfx

DEFAULT_REPO = "https://haoling.github.io/m5-launcher/"
APP = os.getcwd()  # <ROOT>/runtime/sync
ROOT = APP.rsplit("/", 2)[0]
DOCS = os.getenv("M5K_DOCS") or "/mnt/us/documents"  # 試験用に変えられる
PREFIX = "m5k_"
BOOK_PREFIX = "m5kb_"  # 前の版（kbooks.py）が本ごとに並べていた本
HOME_BOOK = PREFIX + "home.sh"
CHANGED = "/var/tmp/m5k-runtime-changed"  # 実行環境が変わった印（ランチャーが読み直す）
STATE = ROOT + "/installed.json"
NO_WAIT = bool(os.getenv("M5K_NO_WAIT"))


class Log:
    def __init__(self):
        self.y = 0
        self.clear()

    def clear(self):
        lcd = M5.Lcd
        lcd.startWrite()
        lcd.fillScreen(0xFFFFFF)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        # 行の間隔: Kindle のなめらかな字（Noto）は、fontHeight（元の efont の 24 ドット）より背が高い。
        # 前は 30 ドットで決め打ちしていて、下の行が上の行に半分かぶっていた
        self.line_h = lcd.fontHeight() + 14
        lcd.drawString("M5 アプリの同期", 20, 20)
        top = 20 + self.line_h + 4
        lcd.drawLine(20, top, lcd.width() - 20, top, 0x000000)
        lcd.endWrite()
        self.y = top + 14

    def print(self, text):
        print(text)
        lcd = M5.Lcd
        lcd.setFont(lcd.FONTS.EFontJA24)
        lines = gfx.wrap(str(text), lcd.width() - 40, lcd)
        if self.y + self.line_h * len(lines) > lcd.height() - 20:
            self.clear()
        lcd.startWrite()
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        for line in lines:
            lcd.drawString(line, 20, self.y)
            self.y += self.line_h
        lcd.endWrite()


log = None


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
        if not exists(cur):
            os.mkdir(cur)


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def file_sha256(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            while True:
                b = f.read(65536)
                if not b:
                    break
                h.update(b)
    except OSError:
        return None
    return binascii.hexlify(h.digest()).decode()


def fetch(url, dest):
    """url を dest に取ってくる（途中で失敗しても dest は壊さない）。"""
    part = dest + ".part"
    rc = os.system("curl -fsSL --retry 2 --connect-timeout 15 -o %s %s" % (sh_quote(part), sh_quote(url)))
    if rc != 0:
        rc = rc >> 8 if rc > 255 else rc  # 終了コード（wait の値で返ってくる）
        try:
            os.remove(part)
        except OSError:
            pass
        raise OSError("取得できません（curl %d）: %s" % (rc, url))
    os.rename(part, dest)


def fetch_checked(url, dest, sha):
    """sha256 が合うときだけ dest を置き換える。変わっていなければ取らない。変えたら True。"""
    if file_sha256(dest) == sha:
        return False
    makedirs(dest.rsplit("/", 1)[0])
    tmp = dest + ".new"
    fetch(url, tmp)
    if file_sha256(tmp) != sha:
        os.remove(tmp)
        raise OSError("中身が一覧と合いません: " + url)
    os.rename(tmp, dest)
    return True


def remove_tree(path):
    os.system("rm -rf " + sh_quote(path))


def read_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_text(path, text):
    with open(path + ".new", "w") as f:
        f.write(text)
    os.rename(path + ".new", path)


def repo_url():
    url = os.getenv("M5K_REPO") or read_json("/sd/config/kindle.json", {}).get("repo") or DEFAULT_REPO
    return url if url.endswith("/") else url + "/"


def sync_runtime(repo):
    """実行環境を新しくする。変わったファイルの数を返す。"""
    tmp = ROOT + "/files.txt.new"
    fetch(repo + "kindle/files.txt", tmp)
    with open(tmp) as f:
        entries = [ln.split() for ln in f.read().splitlines() if ln.strip()]
    old = set()
    try:
        with open(ROOT + "/files.txt") as f:
            old = set(ln.split()[2] for ln in f.read().splitlines() if ln.strip())
    except OSError:
        pass
    changed = 0
    for sha, _size, path in entries:
        if ".." in path or path.startswith("/"):
            raise OSError("おかしなパス: " + path)
        if fetch_checked(repo + "kindle/" + path, ROOT + "/" + path, sha):
            changed += 1
            if path == "micropython":
                os.system("chmod 755 " + sh_quote(ROOT + "/micropython"))
    if changed:
        write_text(CHANGED, "1")
    for path in old - set(e[2] for e in entries):
        try:
            os.remove(ROOT + "/" + path)
        except OSError:
            pass
    os.rename(tmp, ROOT + "/files.txt")
    return changed


def scriptlet(name, command, icon=None):
    lines = ["#!/bin/sh", "# Name: " + name.replace("\n", " "), "# Author: M5 Launcher"]
    if icon:
        lines.append("# Icon: " + icon)
    lines += ["# DontUseFBInk", command, ""]
    return "\n".join(lines)


def put_book(fname, text):
    path = DOCS + "/" + fname
    try:
        with open(path) as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    write_text(path, text)
    return True


def sync_apps(repo):
    tmp = ROOT + "/index.json.part"
    fetch(repo + "apps/index.json", tmp)
    with open(tmp) as f:
        index = json.load(f)
    os.remove(tmp)
    if index.get("format") != 1:
        raise OSError("知らない形の一覧です（同期アプリを新しくしてください）")
    apps = [a for a in index["apps"] if "kindle" in (a.get("devices") or [])]
    state = read_json(STATE, {})
    makedirs(ROOT + "/apps")
    keep = {}
    for a in apps:
        aid = a["id"]
        if not aid or not all(c.isalpha() or c.isdigit() or c in "_-" for c in aid):
            raise OSError("おかしな id: " + aid)
        files = a.get("debug_files") or a["files"]  # Kindle は CPU が違うので .py を使う
        base = ROOT + "/apps/" + aid
        n = 0
        for f in files:
            if ".." in f["path"] or f["path"].startswith("/"):
                raise OSError("おかしなパス: " + f["path"])
            if fetch_checked(repo + "apps/" + aid + "/" + f["path"], base + "/" + f["path"], f["sha256"]):
                n += 1
        paths = [f["path"] for f in files]
        for p in (state.get(aid) or {}).get("files", []):
            if p not in paths:
                try:
                    os.remove(base + "/" + p)
                except OSError:
                    pass
        # ランチャーが並べるのに使う（名前・並び順・Kindle での扱い）
        keep[aid] = {"version": a.get("version"), "files": paths, "name": a.get("name", aid),
                     "order": a.get("order", 100), "kindle": a.get("kindle") or {}}
        if n or aid not in state or state[aid].get("name") is None:
            log.print(("入れました: " if aid not in state else "新しくしました: ") + a.get("name", aid))
        state[aid] = keep[aid]
        write_text(STATE, json.dumps(state))
    for aid in list(state):
        if aid in keep:
            continue
        remove_tree(ROOT + "/apps/" + aid)
        log.print("消しました: " + aid)
        del state[aid]
        write_text(STATE, json.dumps(state))
    sync_shelf()
    return len(keep)


def sync_shelf():
    """本棚には M5 ランチャーだけを置く。前の版が置いたアプリごと・本ごとの本は消す。"""
    if put_book(HOME_BOOK, scriptlet("M5 ランチャー", "exec sh %s/run.sh" % ROOT, ROOT + "/runtime/icons/home.png")):
        log.print("本棚に「M5 ランチャー」を置きました")
    n = 0
    try:
        names = os.listdir(DOCS)
    except OSError:
        names = []
    for name in names:
        if name != HOME_BOOK and name.endswith(".sh") and (name.startswith(PREFIX) or name.startswith(BOOK_PREFIX)):
            try:
                os.remove(DOCS + "/" + name)
                n += 1
            except OSError:
                pass
    if n:
        log.print("本棚から前の本を %d 冊片づけました（アプリと本はランチャーから開きます）" % n)


def wait_tap():
    while True:
        M5.update()
        if M5.Touch.getCount() or M5.BtnA.wasPressed() or M5.BtnC.wasPressed():
            return
        M5.wait_input(100)


def main():
    global log
    log = Log()
    repo = repo_url()
    log.print("配信元: " + repo)
    try:
        import netstat

        if netstat.on_lte():
            raise OSError(netstat.LTE_MESSAGE)
        n = sync_runtime(repo)
        log.print("実行環境: " + ("%d 個のファイルを新しくしました" % n if n else "変わりなし"))
        count = sync_apps(repo)
        log.print("Kindle 向けのアプリは %d 個です。" % count)
        log.print("")
        log.print("終わりました。" + ("" if NO_WAIT else "触ると戻ります。"))
    except Exception as e:  # noqa: BLE001
        log.print("")
        log.print("失敗しました: " + str(e))
        log.print("Wi-Fi を確かめて、もう一度試してください。" + ("" if NO_WAIT else "触ると戻ります。"))
        if NO_WAIT:
            raise SystemExit(1)
    if not NO_WAIT:
        wait_tap()


main()
