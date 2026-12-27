# Kindle 用の M5 ランチャー: アプリを並べ、触ったものを同じプロセスの中で動かして、終わったらここへ戻る。
#
#   micropython home.py <ROOT（/mnt/us/m5kindle）> <データの置き場（<ROOT>/sd）>
#   （run.sh が、Kindle のホームを止めてから起動する。終えると run.sh が Kindle のホームに戻す）
#
#   ┌──────────────────────────────────────┐
#   │ 16:05 Wi-Fi ▂▄▆  87%   [Kindle に戻る] │ ← ヘッダー（時刻・通信とアンテナ・電池。1 分ごとに描き直す）
#   ├──────────────────────────────────────┤
#   │ ┌──┐┌──┐┌──┐┌──┐┌──┐┌──┐            │
#   │ │ic││ic││ic││ic││ic││ic│            │ ← タイル（Oasis は 6 x 6。画面の物理的な大きさで変わる）。触ると起動
#   │ │名││名││名││名││名││名│            │   リモート接続は触るとオン・オフ。時計セイバーは設定画面
#   │ └──┘└──┘└──┘└──┘└──┘└──┘            │
#   │   ...                                 │
#   ├──────────────────────────────────────┤
#   │ [◀ 前へ]      1/2      [次へ ▶]       │ ← 1 ページに入りきらないときだけ。ページ送りボタンでも
#   └──────────────────────────────────────┘
#
# 画面は Oasis の比率に合わせて 720x960（1.75 倍で 1260x1680）。アプリは今までどおり 540x960 で動かす。
# 並べるアプリは同期アプリが書く installed.json（名前・並び順・Kindle での扱い）から。
# 並び順と非表示は M5Paper のランチャーと同じ sd/config/apps.json（{"apps": [{"id", "name", "hidden"}, ...]}）。
# タイルを長押しすると「隠すものを選ぶ」画面になり、触ったタイルを隠す・出す（apps.json の hidden を書き換える。
# 同期しても残る）。もう一度長押しするか「おわる」で戻る。「アプリの同期」だけは隠せない（apps.json で隠しても出す）。
# M5Paper のランチャーにある、起動を速くする・メモリを節約する仕掛け（タイルのキャッシュ、待ち時間の先読み、
# 眠る nap など）は持たない（Kindle はメモリも速さも足りる）。
import sys

HERE = __file__.rsplit("/", 1)[0] if "/" in __file__ else "."
if not HERE.startswith("/"):  # アプリを動かすときに chdir するので、絶対パスにしておく
    import os as _os

    HERE = (_os.getcwd() + "/" + HERE).replace("/./", "/").rstrip("/.")
sys.path.insert(0, HERE)

import gc  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402

import netstat  # noqa: E402
import run_app  # noqa: E402

ROOT = sys.argv[1].rstrip("/")
run_app.setup(sys.argv[2])

import kindle  # noqa: E402
import M5  # noqa: E402
from launcher import gfx  # noqa: E402

W, H = 720, 960
APP_W, APP_H = 540, 960
BLACK, WHITE, GRAY, LIGHT = 0x000000, 0xFFFFFF, 0x888888, 0xCCCCCC

HEADER_H = 80
FOOTER_H = 100
# タイルの大きさは画面の物理的な大きさ（ドット数 ÷ dpi）から決める。幅およそ 0.7 インチ（18mm）、高さはその 1.22 倍。
# Oasis・Colorsoft（幅 4.2 インチ）は 6 x 6、もっと大きい画面なら列が増え、小さい画面なら減る。
# 大きい画面ではタイルも少し大きくする（幅の比の平方根。Scribe 幅 6.2 インチなら約 0.85 インチで 7 列）
TILE_INCH = 0.7
TILE_BASE_INCH = 4.2
TILE_ASPECT = 1.22


def grid_layout(screen):
    """(列, 行, タイルの幅, アイコンの大きさ, 名前の字の大きさ)。screen は M5.screen_size() の (幅, 高さ, dpi)。"""
    fw, fh, dpi = screen
    width_in = fw / dpi
    tile_in = TILE_INCH * max(1.0, width_in / TILE_BASE_INCH) ** 0.5
    cols = max(3, min(10, int(width_in / tile_in + 0.5)))
    tile_w = W // cols
    rows = max(3, min(10, int((H - HEADER_H) / (tile_w * TILE_ASPECT) + 0.5)))
    icon = tile_w * 3 // 5  # 6 列なら 72（128 の絵が 1.75 倍の画面でほぼ等倍の 126 ドットになる）
    return cols, rows, tile_w, icon, (12 if tile_w < 100 else 16 if tile_w < 160 else 24)


COLS, ROWS, TILE_W, ICON, NAME_FONT = grid_layout(M5.screen_size())
PER_PAGE = COLS * ROWS
BTN_H = 60
# 行の間隔に足す分。Kindle のなめらかな字（Noto）は、fontHeight（元の efont の 24 ドット）より背が高い
LINE_GAP = 12

RC = "/var/tmp/m5k-home.rc"  # run.sh に返す終了コード（75 = 読み直す）
CHANGED = "/var/tmp/m5k-runtime-changed"  # 同期アプリが、実行環境を新しくしたときに置く
SAVER_PID = "/var/tmp/m5k-clocksaver/pid"
LAYOUT_FILE = "/sd/config/apps.json"  # 並び順と非表示（M5Paper と同じ形。端末ごと。同期では消えない）
LONG_MS = 800  # これだけ押し続けたら長押し
PIC_PID = "/var/tmp/m5k-picsaver/pid"


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def exists(p):
    try:
        os.stat(p)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- 並べるもの


def load_items():
    try:
        with open(ROOT + "/installed.json") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    apps = []
    for aid, a in state.items():
        if not exists("%s/apps/%s/main.py" % (ROOT, aid)):
            continue
        apps.append((a.get("order", 100), a.get("name") or aid, aid, a.get("kindle") or {}, a.get("hidden") is True))
    apps.sort()
    items = []
    for _order, name, aid, k, a_hidden in apps:
        icon = "%s/apps/%s/icon.png" % (ROOT, aid)
        if k.get("run") == "clocksaver":
            # 時計は 1 枚。開くとスリープ画面の時計（時計セイバー）の設定画面（Kindle では時計の main.py）で、
            # オン・オフもその中で切り替える。タイルには今オンかオフかを出す
            items.append({"kind": "app", "id": aid, "name": "時計セイバー", "icon": icon, "saver": True})
            # 画像セイバー（スリープ画面に画像をランダムに出す。時計セイバーと排他）は時計の隣に置く
            items.append({"kind": "picsaver", "name": "画像セイバー", "icon": None})
        else:
            items.append({"kind": "app", "id": aid, "name": name, "icon": icon, "hidden": a_hidden})
    if not any(it["kind"] == "picsaver" for it in items):
        items.append({"kind": "picsaver", "name": "画像セイバー", "icon": None})
    items.append({"kind": "sync", "name": "アプリの同期", "icon": ROOT + "/runtime/sync/icon.png"})
    items.append({"kind": "remote", "name": "リモート接続", "icon": None})
    return items


def item_key(it):
    """apps.json での id。アプリはアプリの id、ほかは種類（picsaver・remote・sync）。"""
    return it["id"] if it["kind"] == "app" else it["kind"]


def can_hide(it):
    return it["kind"] != "sync"  # 同期を隠すと、新しいアプリも入れられなくなる


# M5Paper のランチャー（device/launcher/core.py）と同じ決まり:
# - 配列の順に並べる。"hidden": true のものは出さない
# - 配列に無いもの（新しく入ったアプリなど）は、今の並び（installed.json の order）の順で後ろに足し、ファイルを書き直す。
#   app.json に "hidden": true があるアプリは、足すときに隠す
# - 配列にあって今は無いものは、設定を残したまま飛ばす
# - 要素は "sync" のような文字列だけでもよい。"name" は人が読むためのもの


def load_layout():
    try:
        with open(LAYOUT_FILE) as f:
            conf = json.load(f)
    except (OSError, ValueError):
        return None
    items = conf.get("apps") if isinstance(conf, dict) else conf
    if not isinstance(items, list):
        return None
    result, seen = [], set()
    for it in items:
        if isinstance(it, str):
            it = {"id": it}
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or it["id"] in seen:
            continue
        seen.add(it["id"])
        result.append(it)
    return result


def entry_json(it):
    # id・name・hidden の順に並べる（M5Paper と同じ書き方）
    parts = ['"id": ' + json.dumps(it["id"])]
    if "name" in it:
        parts.append('"name": ' + json.dumps(it["name"]))
    parts.append('"hidden": ' + ("true" if it.get("hidden") else "false"))
    for k in sorted(it):
        if k not in ("id", "name", "hidden"):
            parts.append(json.dumps(k) + ": " + json.dumps(it[k]))
    return "{" + ", ".join(parts) + "}"


def save_layout(layout):
    try:
        os.mkdir("/sd/config")
    except OSError:
        pass
    text = '{\n  "apps": [\n    ' + ",\n    ".join(entry_json(it) for it in layout) + "\n  ]\n}\n"
    try:
        with open(LAYOUT_FILE, "w") as f:
            f.write(text)
    except OSError as e:
        print("home: cannot write", LAYOUT_FILE, e)


def apply_layout(items):
    """items（installed.json の順）を apps.json の順に並べ替える。(並べたもの, apps.json の中身) を返す。
    隠すものも含めて返す（隠すかは apps.json の hidden）。"""
    layout = load_layout()
    changed = layout is None
    layout = layout or []
    by_id = {item_key(it): it for it in items}
    listed = set()
    for e in layout:
        listed.add(e["id"])
        it = by_id.get(e["id"])
        if it is not None and e.get("name") != it["name"]:
            e["name"] = it["name"]  # 名前だけの違いでは書き直さない
    for it in items:
        if item_key(it) not in listed:
            layout.append({"id": item_key(it), "name": it["name"], "hidden": it.get("hidden") is True})
            changed = True
    if changed:
        save_layout(layout)
    ordered = [by_id[e["id"]] for e in layout if e["id"] in by_id]
    return ordered, layout


def pid_alive(path):
    try:
        with open(path) as f:
            return exists("/proc/%d" % int(f.read()))
    except (OSError, ValueError):
        return False


def saver_on():
    return pid_alive(SAVER_PID)


def picsaver_on():
    return pid_alive(PIC_PID)


def remote_on():
    return os.system("pidof cloudflared >/dev/null 2>&1") == 0


def item_state(it):
    """オン・オフのあるもの（時計セイバー・リモート接続）は True / False、ほかは None。"""
    if it.get("saver"):
        return saver_on()
    if it["kind"] == "remote":
        return remote_on()
    if it["kind"] == "picsaver":
        return picsaver_on()
    return None


# ---------------------------------------------------------------- 描く


def now_local():
    """今の時刻（その土地の時刻。時差は時計と同じ /sd/config/launcher.json の utc_offset、省略時は日本の 9 時間）。"""
    try:
        with open("/sd/config/launcher.json") as f:
            off = int(float(json.load(f).get("utc_offset", 9)) * 3600)
    except (OSError, ValueError, TypeError, AttributeError):
        off = 9 * 3600
    return time.gmtime(time.time() + off)


def draw_net(x, y, fh, st):
    """通信の種類（Wi-Fi / LTE / 圏外）とアンテナの本数を (x, y) から描き、右端の x を返す。"""
    lcd = M5.Lcd
    kind, n, m = st
    lcd.setFont(gfx.font(gfx.LARGE))
    lcd.setTextColor(BLACK, WHITE)
    label = {"wifi": "Wi-Fi", "lte": "LTE"}.get(kind, "圏外")
    lcd.drawString(label, x, y)
    x += lcd.textWidth(label) + 10
    if kind is not None and n is None:
        return x - 10  # 本数が分からない（LTE の知らせがまだ来ていない）ときは、アンテナを描かない
    # アンテナ: 5 本（最大が 5 でなければ 5 本に直す）。立っている分を黒、残りを薄い灰色で塗る
    bars = 5
    lit = 0 if kind is None or not m else (n * bars + m - 1) // m
    bw, gap = 8, 4
    bottom = y + fh - 2
    for i in range(bars):
        h = 8 + i * 6
        lcd.fillRect(x + i * (bw + gap), bottom - h, bw, h, BLACK if i < lit else LIGHT)
    return x + bars * (bw + gap) - gap


class Home:
    def __init__(self):
        self.all, self.layout = apply_layout(load_items())
        self.edit = False  # 隠すものを選んでいる間は True（隠したものも全部並べる）
        self.page = 0
        self.refresh()
        self.icons = {}  # パス → 中身（何度も読まない）
        self.minute = None  # ヘッダーに出している時刻の「分」（変わったら描き直す）

    def refresh(self):
        """並べるタイルを決め直す（ページが減ったら最後のページへ）。"""
        if self.edit:
            self.items = self.all
        else:
            self.items = [it for it in self.all if not self.is_hidden(it)]
        self.page = min(self.page, self.pages() - 1)

    def entry(self, it):
        k = item_key(it)
        for e in self.layout:
            if e["id"] == k:
                return e
        return {}

    def is_hidden(self, it):
        return can_hide(it) and bool(self.entry(it).get("hidden"))

    def set_edit(self, on):
        if self.edit == on:
            return
        # 今のページの先頭のタイルが、切り替えた後もなるべく同じページに来るようにする
        first = self.items[self.page * PER_PAGE] if self.page * PER_PAGE < len(self.items) else None
        self.edit = on
        self.page = 0
        self.refresh()
        if first in self.items:
            self.page = self.items.index(first) // PER_PAGE
        elif not on:
            # 隠したもの（今は出さない）なら、その後ろで最初に出ているもののページへ
            for it in self.all[self.all.index(first) + 1:] if first in self.all else []:
                if it in self.items:
                    self.page = self.items.index(it) // PER_PAGE
                    break
        self.page = min(self.page, self.pages() - 1)

    def toggle_hidden(self, it):
        e = self.entry(it)
        if not can_hide(it) or not e:
            return False
        e["hidden"] = not e.get("hidden")
        save_layout(self.layout)
        return True

    def pages(self):
        return max(1, (len(self.items) + PER_PAGE - 1) // PER_PAGE)

    def grid_h(self):
        return H - HEADER_H - (FOOTER_H if self.pages() > 1 else 0)

    def tile_rect(self, slot):
        th = self.grid_h() // ROWS
        return (slot % COLS) * TILE_W, HEADER_H + (slot // COLS) * th, TILE_W, th

    def back_rect(self):
        w = 210
        return W - 16 - w, (HEADER_H - BTN_H) // 2, w, BTN_H

    def icon(self, path):
        if path not in self.icons:
            try:
                with open(path, "rb") as f:
                    self.icons[path] = f.read()
            except OSError:
                self.icons[path] = None
        return self.icons[path]

    def draw_header(self, pressed=False):
        """ヘッダー: 左から時刻・通信（Wi-Fi / LTE とアンテナ）・電池、右端に「Kindle に戻る」。
        隠すものを選んでいる間は、左に説明、右端に「おわる」。"""
        lcd = M5.Lcd
        lcd.fillRect(0, 0, W, HEADER_H - 3, WHITE)
        f = gfx.font(gfx.LARGE)
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        fh = gfx.font_h(f)
        y = (HEADER_H - 3 - fh) // 2
        t = now_local()
        self.minute = t[4]
        if self.edit:
            bx = self.back_rect()[0]
            lcd.drawString(gfx.fit("触ると隠す・出す", bx - 40), 20, y)
            self.draw_back(pressed)
            lcd.fillRect(0, HEADER_H - 3, W, 3, BLACK)
            return
        lcd.drawString("%d:%02d" % (t[3], t[4]), 20, y)
        x = 20 + lcd.textWidth("00:00") + 28
        x = draw_net(x, y, fh, netstat.status_cached())
        bat = gfx.battery()
        if bat is not None:
            lcd.setFont(f)
            lcd.setTextColor(BLACK, WHITE)
            lcd.drawString("%d%%" % bat, x + 24, y)
        self.draw_back(pressed)
        lcd.fillRect(0, HEADER_H - 3, W, 3, BLACK)

    def draw_back(self, pressed=False):
        lcd = M5.Lcd
        bx, by, bw, bh = self.back_rect()
        fg, bg = (WHITE, BLACK) if pressed else (BLACK, WHITE)
        lcd.fillRoundRect(bx, by, bw, bh, 10, bg)
        lcd.drawRoundRect(bx, by, bw, bh, 10, BLACK)
        lcd.drawRoundRect(bx + 1, by + 1, bw - 2, bh - 2, 9, BLACK)
        f = gfx.font(gfx.LARGE)
        lcd.setFont(f)
        lcd.setTextColor(fg, bg)
        lcd.drawCenterString("おわる" if self.edit else "Kindle に戻る", bx + bw // 2, by + (bh - gfx.font_h(f)) // 2)

    def redraw_header(self, pressed=False):
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        lcd.startWrite()
        try:
            self.draw_header(pressed)
        finally:
            lcd.endWrite()

    def draw_tile(self, slot, it, inverted=False):
        lcd = M5.Lcd
        x, y, w, h = self.tile_rect(slot)
        fg, bg = (WHITE, BLACK) if inverted else (BLACK, WHITE)
        lcd.fillRect(x + 4, y + 4, w - 8, h - 8, bg)
        if it is None:
            return
        f = gfx.font(NAME_FONT)
        lcd.setFont(f)
        fh = gfx.font_h(f)
        lh = fh + LINE_GAP * NAME_FONT // 24
        if self.edit:
            # 隠すものを選んでいる間は、オン・オフの代わりに「隠す」（黒い札）・「表示」（白い札）を出す。同期は札なし
            hid = self.is_hidden(it)
            state = hid if can_hide(it) else None
            badge = "隠す" if hid else "表示"
        else:
            state = item_state(it)
            badge = "オン" if state else "オフ"
        lines = gfx.wrap(it["name"], w - 12)
        if state is not None:
            lines = lines[:1] + [badge]
        elif len(lines) > 2:
            lines = [lines[0], gfx.fit("".join(lines[1:]), w - 12)]
        top = y + (h - ICON - 8 - 2 * lh) // 2  # 名前が 1 行でも 2 行でも、アイコンの高さをそろえる
        ix = x + (w - ICON) // 2
        data = self.icon(it["icon"]) if it["icon"] else None
        drawn = False
        faded = self.edit and self.is_hidden(it)
        if faded:
            # 隠すものは、アイコンを描かずに点線の枠だけにする（電子ペーパーでは灰色より見分けやすい）
            for d in range(0, ICON, 12):
                for px, py, pw, ph in ((ix + d, top, 6, 3), (ix + d, top + ICON - 3, 6, 3),
                                       (ix, top + d, 3, 6), (ix + ICON - 3, top + d, 3, 6)):
                    lcd.fillRect(px, py, pw, ph, fg)
            lcd.setTextColor(fg, bg)
            lcd.setTextSize(2)
            lcd.drawCenterString(it["name"][:1], ix + ICON // 2, top + ICON // 2 - fh)
            lcd.setTextSize(1)
            drawn = True
        if data and not inverted and not drawn:
            try:
                lcd.drawImage(data, ix, top, 0, 0, 0, 0, ICON / 128)
                drawn = True
            except Exception as e:  # noqa: BLE001
                print("icon:", it["icon"], e)
        if not drawn:
            lcd.fillRoundRect(ix, top, ICON, ICON, 12, fg)
            lcd.setTextColor(bg, fg)
            lcd.setTextSize(2)
            lcd.drawCenterString(it["name"][:1], ix + ICON // 2, top + ICON // 2 - fh)
            lcd.setTextSize(1)
        ty = top + ICON + 8
        for i, line in enumerate(lines):
            if state is not None and i == len(lines) - 1:
                # オン・オフは反転した札にする
                tw = lcd.textWidth(line) + 32
                lcd.fillRoundRect(x + (w - tw) // 2, ty - 2, tw, lh, lh // 2, fg if state else bg)
                if not state:
                    lcd.drawRoundRect(x + (w - tw) // 2, ty - 2, tw, lh, lh // 2, fg)
                lcd.setTextColor(bg if state else fg, fg if state else bg)
            else:
                lcd.setTextColor(fg, bg)
            lcd.drawCenterString(line, x + w // 2, ty + 2)
            ty += lh

    def draw_footer(self):
        if self.pages() <= 1:
            return
        lcd = M5.Lcd
        y0 = H - FOOTER_H
        lcd.fillRect(0, y0, W, FOOTER_H, WHITE)
        lcd.fillRect(0, y0, W, 2, BLACK)
        f = gfx.font(gfx.LARGE)
        lcd.setFont(f)
        lcd.setTextColor(BLACK, WHITE)
        cy = y0 + FOOTER_H // 2
        lcd.drawCenterString("%d / %d" % (self.page + 1, self.pages()), W // 2, cy - gfx.font_h(f) // 2)
        for left, x in ((True, 20), (False, W - 20 - 200)):
            lcd.drawRoundRect(x, cy - BTN_H // 2, 200, BTN_H, 10, BLACK)
            gfx.arrow(x + 40 if left else x + 160, cy, 18, left, BLACK)
            lcd.drawCenterString("前へ" if left else "次へ", x + 110 if left else x + 90, cy - gfx.font_h(f) // 2)

    def draw(self, flash=False):
        lcd = M5.Lcd
        lcd.setRotation(0)
        lcd.setTextSize(1)
        gfx.epd_mode("quality" if flash else "text")
        lcd.startWrite()
        try:
            lcd.fillScreen(WHITE)
            self.draw_header()
            base = self.page * PER_PAGE
            for slot in range(PER_PAGE):
                i = base + slot
                if i < len(self.items):
                    self.draw_tile(slot, self.items[i])
            self.draw_footer()
        finally:
            if flash:
                lcd._depth -= 1
                lcd._show(True)
            else:
                lcd.endWrite()

    def redraw_tile(self, slot, inverted=False):
        lcd = M5.Lcd
        gfx.epd_mode("fast")
        lcd.startWrite()
        try:
            self.draw_tile(slot, self.items[self.page * PER_PAGE + slot], inverted)
        finally:
            lcd.endWrite()

    # ------------------------------------------------------------ 触ったところ

    def hit(self, x, y):
        bx, by, bw, bh = self.back_rect()
        if y < HEADER_H and x >= bx - 20:
            return ("done" if self.edit else "back", None)
        if self.pages() > 1 and y >= H - FOOTER_H:
            return ("page", -1 if x < W // 2 else 1)
        if HEADER_H <= y < HEADER_H + self.grid_h():
            th = self.grid_h() // ROWS
            slot = min(ROWS - 1, (y - HEADER_H) // th) * COLS + min(COLS - 1, x // TILE_W)
            if self.page * PER_PAGE + slot < len(self.items):
                return ("tile", slot)
        return (None, None)

    def turn(self, d):
        n = self.pages()
        if n > 1:
            self.page = (self.page + d) % n
            self.draw()


# ---------------------------------------------------------------- 動かす


def reset_screen(w, h):
    """アプリの後始末（字体・回転など）をして、画面の大きさを w x h にする。"""
    lcd = M5.Lcd
    lcd._depth = 0
    M5.FONT_SCALE = 1.0
    lcd.setRotation(0)
    lcd.setTextSize(1)
    lcd.setFont(lcd.FONTS.EFontJA24)
    lcd.clearClipRect()
    M5.set_logical(w, h)
    if not M5.SIM:
        kindle.fb_clear(False)  # 左右の余白に前の絵が残らないように


def run(path, name):
    reset_screen(APP_W, APP_H)
    gc.collect()
    print("home: run", path)
    t0 = time.ticks_ms()
    code = run_app.run(path)
    print("home: %s ended (%d) in %d s" % (name, code, time.ticks_diff(time.ticks_ms(), t0) // 1000))
    if not awake():
        print("home: asleep, wait before drawing")
        wait_awake()
    reset_screen(W, H)
    gc.collect()
    return code


def notice(text, secs=1.5):
    gfx.modal(text)
    time.sleep(secs)


def toggle(it):
    """リモート接続のオン・オフを切り替える。"""
    was = item_state(it)
    if not was and netstat.on_lte():
        notice(netstat.LTE_MESSAGE, 3)
        return
    gfx.modal("リモート接続を%sにしています…" % ("オフ" if was else "オン"))
    os.system("REMOTE_QUIET=1 sh %s/remote.sh %s >/dev/null 2>&1" % (sh_quote(ROOT), "stop" if was else "start"))
    now = item_state(it)
    if now == was:
        notice("リモート接続を%sにできませんでした（remote.log を見てください）" % ("オフ" if was else "オン"), 3)
    else:
        notice("リモート接続: %s" % ("オン" if now else "オフ"))


def toggle_picsaver(it):
    """画像セイバーのオン・オフを切り替える（オンにすると時計セイバーは止まる）。"""
    was = picsaver_on()
    sh = "%s/picsaver.sh" % ROOT
    n = 0
    if not was:
        try:
            n = len([f for f in os.listdir(ROOT + "/sd/saver")
                     if not f.startswith(".") and f.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "bmp")])
        except OSError:
            pass
    os.system("PICSAVER_QUIET=1 sh %s %s >/dev/null 2>&1" % (sh_quote(sh), "stop" if was else "start"))
    for _ in range(20):  # 起きる・止まるまで少し待つ
        if picsaver_on() != was:
            break
        time.sleep(0.1)
    now = picsaver_on()
    if now == was:
        notice("画像セイバーを%sにできませんでした（picsaver.log を見てください）" % ("オフ" if was else "オン"), 3)
    elif now and not n:
        notice("画像セイバー: オン。m5kindle/sd/saver/ に画像（JPEG・PNG）がまだありません", 3)
    else:
        notice("画像セイバー: %s" % ("オン（%d 枚）" % n if now else "オフ"))


def held(ms):
    """指を ms 離さずにいたら True（離したら、その時点で False）。"""
    t0 = time.ticks_ms()
    while M5.Touch.getCount():
        if time.ticks_diff(time.ticks_ms(), t0) >= ms:
            return True
        M5.update()
        M5.wait_input(30)
    return False


def wait_release():
    while M5.Touch.getCount():
        M5.update()
        M5.wait_input(50)


def awake():
    """Kindle が起きていて画面に描いてよいか。スリープ（スクリーンセーバー・時計セイバー）の間は描かない。
    run.sh の印（M5.in_saver）に加え、取りこぼしても大丈夫なよう powerd の状態も直接見る。"""
    if M5.in_saver():
        return False
    st = netstat._get("com.lab126.powerd", "state")
    return st is None or st == "active"


def wait_awake():
    """スリープ（スクリーンセーバー・時計セイバー）の間は、起きるまで待つ。

    アプリは眠っている間に終わることがある（設定画面などの「放っておくと閉じる」は、起きている時間だけ数える
    ので、時計セイバーが 10 分ごとに少し起こす間に溜まって、朝になって閉じる）。そのままランチャーを描くと、
    時計セイバーの絵の上にランチャーが出て、時計は変わったところしか描き直さないので残ってしまう（12-24 実機）。

    画面の大きさを戻す（reset_screen）だけでも画面全体が白くなるので、その前に待つ。待つ間は M5.update() も
    呼ばない（描いたまま出していないものがあると画面に出してしまう）。起きたら呼び出し側が全体を描き直す。"""
    while not awake():
        time.sleep(1)


def finish(code):
    if code == 75:
        with open(RC, "w") as f:
            f.write("75")
    else:
        try:
            os.remove(RC)
        except OSError:
            pass
    M5.end()
    sys.exit(0)


def main():
    M5.set_logical(W, H)
    M5.begin()
    home = Home()
    home.draw(True)
    while True:
        M5.update()
        if M5.BtnA.wasPressed():
            home.turn(-1)
            continue
        if M5.BtnC.wasPressed():
            home.turn(1)
            continue
        if not M5.Touch.getCount():
            M5.wait_input(1000, 100)  # 放っておかれている間は、CPU を休ませる（スリープから戻ったのに気づくのは最大 0.1 秒遅れ）
            if now_local()[4] != home.minute and awake():
                home.redraw_header()  # 1 分ごとに時刻・通信・電池を描き直す（スリープの間は描かない）
            continue
        kind, arg = home.hit(M5.Touch.getX(), M5.Touch.getY())
        if kind == "tile" and held(LONG_MS):
            # 長押し: 隠すものを選ぶ画面に入る・出る（指を離す前に描き替えて、長押しが効いたと分かるようにする）
            home.set_edit(not home.edit)
            home.draw(True)
            wait_release()
            continue
        wait_release()
        if kind == "done":
            home.redraw_header(True)
            home.set_edit(False)
            home.draw(True)
        elif kind == "back":
            # 押したことが分かるようボタンを反転し、Kindle のホームが出るまで知らせを出しておく
            # （run.sh が裏方を戻してホームを出すまで数秒かかる）
            home.redraw_header(True)
            gfx.modal("Kindle に戻っています…")
            finish(0)
        elif kind == "page":
            home.turn(arg)
        elif kind == "tile":
            it = home.items[home.page * PER_PAGE + arg]
            if home.edit:
                if home.toggle_hidden(it):
                    home.redraw_tile(arg)
                continue
            home.redraw_tile(arg, True)  # 押したことが分かるよう反転する
            if it["kind"] == "remote":
                toggle(it)
                home.draw()
                continue
            if it["kind"] == "picsaver":
                toggle_picsaver(it)
                home.draw()
                continue
            if it["kind"] == "sync":
                try:
                    os.remove(CHANGED)
                except OSError:
                    pass
                run(ROOT + "/runtime/sync", it["name"])
                if exists(CHANGED):
                    # ランチャー自身が新しくなったかもしれないので、読み直す（run.sh がもう一度起動する）
                    os.remove(CHANGED)
                    finish(75)
                page = home.page
                home = Home()  # アプリが増えた・減った
                home.page = min(page, home.pages() - 1)
            else:
                failed = run("%s/apps/%s" % (ROOT, it["id"]), it["name"])
                wait_awake()
                if failed:
                    notice("%sが止まりました（last.log を見てください）" % it["name"], 3)
            wait_awake()
            home.draw(True)


main()
