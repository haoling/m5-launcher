# Kindle 用の同期アプリ: Pages から実行環境とアプリを取ってきて、本棚に 1 冊ずつ並べる。
#
# - 実行環境（micropython・runtime/・run.sh）: <repo>/kindle/files.txt（「sha256 大きさ パス」の行）
# - アプリ: <repo>/apps/index.json のうち、devices に "kindle" があるものだけ（.py のまま入れる）
# - 本棚: M5 ランチャー 1 冊だけ（/mnt/us/documents/m5k_home.sh）。アプリはランチャーの中に並ぶ
#   （名前・並び順などを installed.json に書いておく）。前の版が並べたアプリごと・本ごとの本は消す
#   消えたアプリは、ファイルを消す（進み具合 sd/ は残す）
# - ほかの配信元から入ったアプリ（installed.json で "src" のあるもの）は消さない。その中で
#   "kindle": {"sync": "<ファイル>"} を持つものは、ここから同期の続きとして呼ぶ（sync_addons）
# - 配信元は /sd/config/kindle.json の {"repo": "https://<user>.github.io/<repo>/"} で変えられる。
#   環境変数 M5K_REPO があればそちらを使う（sync-run.sh がマージ前の run から同期するときの 1 回だけ）
# - 環境変数 M5K_NO_WAIT があれば、終わっても触るのを待たずに戻る（SSH から動かすとき）
#
# 静的リンクの micropython は HTTPS も名前解決もできないので、取ってくるのは Kindle の curl に任せる。
import binascii
import hashlib
import json
import os
import time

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
        if status:
            status.last = None  # 画面ごと消したので、下の欄も次は描き直す

    def print(self, text):
        print(text)
        lcd = M5.Lcd
        lcd.setFont(lcd.FONTS.EFontJA24)
        lines = gfx.wrap(str(text), lcd.width() - 40, lcd)
        if self.y + self.line_h * len(lines) > status_top() - 10:
            self.clear()
        lcd.startWrite()
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        for line in lines:
            lcd.drawString(line, 20, self.y)
            self.y += self.line_h
        lcd.endWrite()


log = None
status = None

STATUS_H = 150  # 下の「いま取っているもの」と進み具合の欄の高さ


def status_top():
    return M5.Lcd.height() - STATUS_H


def mb(n):
    return "%.1f MB" % (n / 1048576) if n >= 104858 else "%d KB" % max(0, (n + 1023) // 1024)


class Status:
    """画面の下の欄: いま何をしているか（1 行目）と、進み具合の棒（2 行目）。

    電子ペーパーなので、描き直すのは 1 秒に 1 回まで（force なら必ず）。
    """

    def __init__(self):
        self.at = 0
        self.last = None

    def show(self, text, frac=None, detail="", force=False):
        now = time.ticks_ms()
        key = (text, None if frac is None else int(frac * 100), detail)
        if key == self.last or (not force and time.ticks_diff(now, self.at) < 1000):
            return
        self.at = now
        self.last = key
        lcd = M5.Lcd
        top = status_top()
        w = lcd.width()
        lcd.startWrite()
        lcd.fillRect(0, top, w, STATUS_H, 0xFFFFFF)
        lcd.drawLine(20, top, w - 20, top, 0x000000)
        lcd.setFont(lcd.FONTS.EFontJA24)
        lcd.setTextColor(0x000000, 0xFFFFFF)
        lines = gfx.wrap(str(text), w - 40, lcd)
        lcd.drawString(lines[0] if lines else "", 20, top + 14)
        if frac is not None:
            y = top + 62
            bw = w - 40
            lcd.drawRect(20, y, bw, 26, 0x000000)
            fill = int((bw - 4) * max(0.0, min(1.0, frac)))
            if fill > 0:
                lcd.fillRect(22, y + 2, fill, 22, 0x000000)
            lcd.drawString(("%d%%  " % int(frac * 100)) + detail, 20, y + 36)
        lcd.endWrite()

    def clear(self):
        self.show("", force=True)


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


def file_size(path):
    try:
        return os.stat(path)[6]
    except OSError:
        return 0


def fetch_progress(url, dest, on_bytes):
    """fetch と同じだが、curl を裏で動かし、取れた大きさを on_bytes(バイト数) で知らせる。"""
    part = dest + ".part"
    rcfile = dest + ".rc"
    for f in (part, rcfile):
        try:
            os.remove(f)
        except OSError:
            pass
    os.system("(curl -fsSL --retry 2 --connect-timeout 15 -o %s %s; echo $? >%s) >/dev/null 2>&1 &"
              % (sh_quote(part), sh_quote(url), sh_quote(rcfile)))
    while True:
        rc = None
        try:
            with open(rcfile) as f:
                t = f.read().strip()
            if t:
                rc = int(t)
        except (OSError, ValueError):
            pass
        if rc is not None:
            break
        on_bytes(file_size(part))
        time.sleep_ms(300)
    try:
        os.remove(rcfile)
    except OSError:
        pass
    if rc != 0:
        try:
            os.remove(part)
        except OSError:
            pass
        raise OSError("取得できません（curl %d）: %s" % (rc, url))
    os.rename(part, dest)


class Task:
    """取ってくる 1 ファイル。label は画面に出す名前。"""

    def __init__(self, url, dest, sha, size, label, owner=None):
        self.url, self.dest, self.sha, self.size, self.label, self.owner = url, dest, sha, int(size or 0), label, owner


def plan(task_list, cands, what):
    """cands（Task）のうち、手元と中身が違うものを task_list に足す。確かめている間も下の欄に出す。"""
    for i, t in enumerate(cands):
        status.show("%s を確かめています（%d/%d）" % (what, i + 1, len(cands)), (i + 1) / len(cands), t.label)
        if file_sha256(t.dest) != t.sha:
            task_list.append(t)


def run_tasks(tasks):
    """tasks を順に取ってくる（sha256 が合うときだけ置き換える）。下の欄に名前と進み具合を出す。"""
    if not tasks:
        return
    total = sum(t.size for t in tasks) or 1
    done = 0
    log.print("%d 個のファイルを取ってきます（%s）" % (len(tasks), mb(total)))
    for i, t in enumerate(tasks):
        head = "取得中（%d/%d）: %s" % (i + 1, len(tasks), t.label)
        print(head + "（%s）" % mb(t.size))
        shown = [0]

        def on_bytes(n, t=t, head=head, done=done, shown=shown):
            status.show(head, (done + min(n, t.size)) / total,
                        "%s / %s（全体 %s / %s）" % (mb(n), mb(t.size), mb(done + min(n, t.size)), mb(total)))
            # SSH（端末）には、大きいものだけ 4 分の 1 ごとに出す
            if t.size >= 1048576:
                q = n * 4 // t.size
                if q > shown[0] and q < 4:
                    shown[0] = q
                    print("  … %d%%" % (q * 25))

        status.show(head, done / total, "0 / %s" % mb(t.size), force=True)
        makedirs(t.dest.rsplit("/", 1)[0])
        tmp = t.dest + ".new"
        fetch_progress(t.url, tmp, on_bytes)
        if file_sha256(tmp) != t.sha:
            os.remove(tmp)
            raise OSError("中身が一覧と合いません: " + t.url)
        os.rename(tmp, t.dest)
        done += t.size
    status.show("取り終わりました", 1.0, mb(total), force=True)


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
    cands = []
    for sha, size, path in entries:
        if ".." in path or path.startswith("/"):
            raise OSError("おかしなパス: " + path)
        cands.append(Task(repo + "kindle/" + path, ROOT + "/" + path, sha, size, "実行環境 " + path))
    tasks = []
    plan(tasks, cands, "実行環境")
    run_tasks(tasks)
    changed = len(tasks)
    if any(t.dest == ROOT + "/micropython" for t in tasks):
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


def has_pen():
    """ペン（BTN_TOOL_PEN = 320 を持つ本物の入力。Kindle Scribe の WacomDigitizer）があるか。"""
    try:
        with open("/proc/bus/input/devices") as f:
            blocks = f.read().split("\n\n")
    except OSError:
        return False
    for b in blocks:
        if "/virtual/" in b:
            continue
        for line in b.split("\n"):
            if line.startswith("B: KEY="):
                words = line[7:].split()
                width = 64 if any(len(w) > 8 for w in words) else 32
                i = 320 // width
                if i < len(words) and (int(words[-1 - i], 16) >> (320 % width)) & 1:
                    return True
    return False


def has_color():
    """カラーの画面（Colorsoft）か。fb0 が 32 ビット（白黒の Oasis・Scribe は 8 ビット）なら、カラーとみなす。"""
    try:
        with open("/sys/class/graphics/fb0/bits_per_pixel") as f:
            return int(f.read().strip()) >= 24
    except (OSError, ValueError):
        return False


def sync_apps(repo):
    tmp = ROOT + "/index.json.part"
    fetch(repo + "apps/index.json", tmp)
    with open(tmp) as f:
        index = json.load(f)
    os.remove(tmp)
    if index.get("format") != 1:
        raise OSError("知らない形の一覧です（同期アプリを新しくしてください）")
    # "kindle": {"needs": ["pen", "color"]} のアプリ（手書きノート）は、どれか 1 つを持つ Kindle にだけ入れる
    # （pen = ペンのある Scribe、color = カラーの画面の Colorsoft。文字列 1 つでもよい）
    have = set()
    if has_pen():
        have.add("pen")
    if has_color():
        have.add("color")

    def wanted(a):
        need = (a.get("kindle") or {}).get("needs")
        if not need:
            return True
        return any(n in have for n in ([need] if isinstance(need, str) else need))

    apps = [a for a in index["apps"] if "kindle" in (a.get("devices") or []) and wanted(a)]
    state = read_json(STATE, {})
    makedirs(ROOT + "/apps")
    keep = {}
    cands = []
    for a in apps:
        aid = a["id"]
        if not aid or not all(c.isalpha() or c.isdigit() or c in "_-" for c in aid):
            raise OSError("おかしな id: " + aid)
        for f in a.get("debug_files") or a["files"]:  # Kindle は CPU が違うので .py を使う
            if ".." in f["path"] or f["path"].startswith("/"):
                raise OSError("おかしなパス: " + f["path"])
            cands.append(Task(repo + "apps/" + aid + "/" + f["path"], ROOT + "/apps/" + aid + "/" + f["path"],
                              f["sha256"], f.get("size"), a.get("name", aid) + " " + f["path"], aid))
    tasks = []
    plan(tasks, cands, "アプリ")
    run_tasks(tasks)
    for a in apps:
        aid = a["id"]
        files = a.get("debug_files") or a["files"]
        base = ROOT + "/apps/" + aid
        n = sum(1 for t in tasks if t.owner == aid)
        paths = [f["path"] for f in files]
        for p in (state.get(aid) or {}).get("files", []):
            if p not in paths:
                try:
                    os.remove(base + "/" + p)
                except OSError:
                    pass
        # ランチャーが並べるのに使う（名前・並び順・Kindle での扱い・初めは隠すか）
        keep[aid] = {"version": a.get("version"), "files": paths, "name": a.get("name", aid),
                     "order": a.get("order", 100), "kindle": a.get("kindle") or {}}
        if a.get("hidden") is True:
            keep[aid]["hidden"] = True  # 初めてランチャーに並べるとき（apps.json に足すとき）に隠す
        if n or aid not in state or state[aid].get("name") is None:
            log.print(("入れました: " if aid not in state else "新しくしました: ") + a.get("name", aid))
        state[aid] = keep[aid]
        write_text(STATE, json.dumps(state))
    for aid in list(state):
        if aid in keep or state[aid].get("src"):
            continue
        remove_tree(ROOT + "/apps/" + aid)
        log.print("消しました: " + aid)
        del state[aid]
        write_text(STATE, json.dumps(state))
    sync_shelf()
    return len(keep)


def sync_addons():
    """ほかの配信元から入ったアプリ（installed.json の "src"）のうち、"kindle": {"sync": "<ファイル>"} を持つものの
    sync(ctx) を順に呼ぶ。ctx はこのファイルの関数など（log・status・Task・plan・run_tasks・fetch・read_json など）。
    sync は入れたアプリの数を返す。1 つ失敗しても、ほかは続ける。"""
    for aid, a in list(read_json(STATE, {}).items()):
        hook = (a.get("kindle") or {}).get("sync")
        if not a.get("src") or not hook or "/" in hook:
            continue
        path = ROOT + "/apps/" + aid + "/" + hook
        if not exists(path):
            continue
        log.print("")
        log.print(a.get("name") or aid)
        try:
            with open(path) as f:
                code = f.read()
            g = {"__name__": "sync_" + aid}
            exec(code, g)
            n = g["sync"](globals())
            log.print("%s で入れたアプリは %d 個です。" % (a.get("name") or aid, n))
        except Exception as e:  # noqa: BLE001
            log.print("失敗しました: " + str(e))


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
    global log, status
    log = Log()
    status = Status()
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
        sync_addons()
        log.print("")
        status.show("終わりました", force=True)
        log.print("終わりました。" + ("" if NO_WAIT else "触ると戻ります。"))
    except Exception as e:  # noqa: BLE001
        log.print("")
        status.show("失敗しました", force=True)
        log.print("失敗しました: " + str(e))
        log.print("Wi-Fi を確かめて、もう一度試してください。" + ("" if NO_WAIT else "触ると戻ります。"))
        if NO_WAIT:
            raise SystemExit(1)
    if not NO_WAIT:
        wait_tap()


main()
