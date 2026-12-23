# 時計: Kindle の時計セイバー用（スリープ画面の時計。kindle/clocksaver.sh・kindle/runtime/clocksaver.py）
#
# - setup(): 画面を Oasis の比率（720x960）として描く支度と、Kindle の細かさで作った言葉の字体の置き場
#   （<ROOT>/fonts/clock/、tools/make_clock_fonts.py --scale 1.75）。描く係（clocksaver.py）と設定画面が使う
# - main(): 設定画面（本棚の「時計セイバーの設定」。main.py が Kindle のときにここへ来る）。
#   M5Paper の設定画面と同じ部品（clock_ui）で、時計を描いて見せながら選ぶ。時計セイバーのオン・オフもここでできる。
#   設定は M5Paper と同じ /sd/config/clock.json（Kindle の m5kindle/sd/）に書き、描く係は次に描くときに読み直す
import json
import os
import time

import M5

import clock_conf as C
import clock_layouts as L
import clock_face as face

SCREEN = (720, 960)
MENU_TIMEOUT_MS = 300000
PID = "/var/tmp/m5k-clocksaver/pid"


def root():
    """Kindle の m5kindle/（runtime/ の一つ上）。"""
    return M5.__file__.rsplit("/", 2)[0]


def setup():
    """画面の大きさと字体の置き場を Kindle に合わせる（M5.begin() の後でもよい）。"""
    M5.set_logical(*SCREEN)
    L.set_screen(*SCREEN)
    fonts = root() + "/fonts/clock"
    try:
        with open(fonts + "/fonts.json") as f:
            scale = float(json.load(f).get("scale", 1))
    except (OSError, ValueError) as e:
        print("clock: no Kindle fonts, use the app's:", e)
        return
    face.FONT_DIR = fonts
    face.FONT_SCALE = scale
    M5.FONT_SCALE = scale


def window(cfg):
    """描く時間の範囲 (始まり, 終わり)（UTC の秒。main.window と同じ）。"""
    off = C.utc_offset()
    now = time.time() + off
    start = now - now % 60
    iv = cfg["interval"] * 60
    end = start - start % iv + iv
    return start - off, end - off


def load_image(cfg):
    path = cfg.get("background")
    if not path:
        return None
    try:
        os.stat(path)
    except OSError:
        return None
    return path


# ---------------------------------------------------------------- 時計セイバーのオン・オフ


def saver_running():
    try:
        with open(PID) as f:
            pid = int(f.read())
        os.stat("/proc/%d" % pid)
        return True
    except (OSError, ValueError):
        return False


def set_saver(on):
    # 設定画面の上に「オン」「オフ」の知らせを出さない（CLOCKSAVER_QUIET）
    os.system("CLOCKSAVER_QUIET=1 sh %s/clocksaver.sh %s" % (root(), "start" if on else "stop"))
    for _ in range(20):  # 起きる・止まるまで少し待つ（pid のファイルを見る）
        if saver_running() == on:
            return
        time.sleep(0.1)


# ---------------------------------------------------------------- 選ぶ画面（main.py の同じ名前の関数と同じ）


def is_land(layout_id):
    try:
        return bool(face.layout(layout_id)["land"])
    except L.LayoutError:
        return False


def bar_on_top(layout_id):
    try:
        return face.bar_on_top(face.layout(layout_id))
    except L.LayoutError:
        return False


def preview(c, start, end, image, overlay):
    import clock_ui as ui

    try:
        face.layout(c["layout"])
    except L.LayoutError as e:
        face.set_rotation(False)
        ui.message(str(e), overlay)
        return
    face.render(c, start, end, image, False, "quality", overlay)


def set_layout(cfg, layout_id):
    cfg["layout"] = layout_id
    remembered = cfg.get("layouts")
    if not isinstance(remembered, dict):
        remembered = {}
    remembered[L.kind_of(layout_id)] = layout_id
    cfg["layouts"] = remembered
    C.save(cfg)


def next_style(cfg):
    styles = [k for k, name in L.STYLES]
    cur = L.kind_of(cfg["layout"]) or styles[0]
    remembered = cfg.get("layouts") if isinstance(cfg.get("layouts"), dict) else {}
    for step in range(1, len(styles)):
        style = styles[(styles.index(cur) + step) % len(styles)]
        ids = L.ids(style)
        if not ids:
            continue
        layout_id = remembered.get(style)
        if layout_id not in ids:
            layout_id = ids[0]
        set_layout(cfg, layout_id)
        return


def pick(cfg, key, values, label, on_top=None):
    """cfg[key] を values から、時計を描いて見せながら選ぶ。選んだら保存して True。"""
    import clock_ui as ui

    start, end = window(cfg)
    cur = cfg.get(key)
    index = values.index(cur) if cur in values else 0

    def show(i, overlay):
        c = dict(cfg)
        c[key] = values[i]
        face.load_fonts(c)
        preview(c, start, end, load_image(c), overlay)

    top = on_top or (lambda i: bar_on_top(cfg["layout"]))
    i = ui.pick(len(values), index, show, label, top, MENU_TIMEOUT_MS)
    face.load_fonts(cfg)
    if i is None:
        return False
    if key == "layout":
        set_layout(cfg, values[i])
    else:
        cfg[key] = values[i]
        C.save(cfg)
    return True


def pick_layout(cfg):
    face.forget_layouts()
    ids = L.ids(L.kind_of(cfg["layout"]) or "analog")
    if ids:
        pick(cfg, "layout", ids, lambda i: L.title(ids[i]), lambda i: bar_on_top(ids[i]))


def pick_font(cfg):
    fonts = face.font_list()
    ids = [fid for fid, name, sizes in fonts]
    pick(cfg, "words_font", ids, lambda i: fonts[i][1])


def pick_background(cfg):
    paths = [""] + C.images()
    if len(paths) == 1:
        from launcher.console import Console

        face.set_rotation(False)
        con = Console(title="背景")
        con.print("m5kindle/sd/clock/ に画像がありません。")
        con.print("")
        con.print("JPEG（ベースライン）・PNG・BMP を置いてください。")
        con.print("縦の配置なら 720x960、横向きなら 960x720 の大きさにします（左上に合わせて描きます）。")
        con.print("ファイルサーバーや受け取り箱で送るときは、送り先のフォルダを clock にします。")
        con.print("")
        con.print("触ると戻ります")
        con.wait_input(MENU_TIMEOUT_MS)
        return
    pick(cfg, "background", paths, lambda i: C.image_name(paths[i]))


BATTERY_MODES = ((True, "出す"), ("grow", "減ると大きく"), (False, "出さない"))


def battery_label(cfg):
    for value, label in BATTERY_MODES:
        if value == cfg.get("battery", True):
            return label
    return BATTERY_MODES[0][1]


def cycle(cfg, key, values):
    cur = cfg.get(key, values[0])
    k = values.index(cur) if cur in values else -1
    cfg[key] = values[(k + 1) % len(values)]
    C.save(cfg)


# ---------------------------------------------------------------- 設定画面


def main():
    import clock_ui as ui

    setup()
    C.make_image_dir()
    L.ensure(print)
    cfg = C.load()
    clean = True
    while True:
        face.set_rotation(False)
        try:
            if L.resolve(cfg, print):
                C.save(cfg)
            face.layout(cfg["layout"])
            broken = None
        except L.LayoutError as e:
            broken = e
        style = L.kind_of(cfg["layout"]) or "analog"
        running = saver_running()
        entries = [("時計セイバー: " + ("オン（タッチでオフ）" if running else "オフ（タッチでオン）"), "saver"),
                   ("表示: " + L.style_name(style), "style"),
                   ("配置: " + L.title(cfg["layout"]), "layout")]
        if is_land(cfg["layout"]):
            # 横向きなら、配置のボタンの右に上下反転のボタンを並べる（同じ行）
            entries[-1] = (entries[-1], ("上下反転: " + ("する" if cfg.get("land_flip") else "しない"), "flip"))
        if style == "words":
            entries += [("字体: " + face.font_name(cfg.get("words_font") or "builtin"), "font"),
                        ("文字の色: " + ("白抜き" if cfg.get("words_color") == "white" else "黒"), "color")]
        entries += [
            ("背景: " + C.image_name(cfg.get("background")), "background"),
            ("背景の上の白い板: " + ("敷く" if cfg.get("plate", True) else "敷かない"), "plate"),
            ("更新の間隔: %d 分" % cfg["interval"], "interval"),
            ("電池の残量: " + battery_label(cfg), "battery"),
            ("書き換え: " + ("毎回きれいに（点滅する）" if cfg.get("refresh") == "full" else "点滅を減らす"), "refresh"),
            ("終わる", "quit"),
        ]
        t = C.local(time.time())
        status = ["今: %d/%d（%s）%d:%02d" % (t[1], t[2], C.WEEKDAYS[t[6]], t[3], t[4]),
                  "スリープ画面に時計を出します（再起動するとオフ）"]
        if broken is not None:
            status.append("配置が壊れています: %s" % broken)
        items = [tuple(e[0] for e in row) if isinstance(row[0], tuple) else row[0] for row in entries]
        acts = []
        for row in entries:
            acts += [e[1] for e in row] if isinstance(row[0], tuple) else [row[1]]
        i = ui.menu("時計セイバーの設定", status, items, MENU_TIMEOUT_MS, clean)
        clean = False
        if i is None or i == -1:
            return
        act = acts[i]
        if act == "quit":
            return
        if act == "saver":
            set_saver(not running)
        elif act == "style":
            next_style(cfg)
        elif act == "layout":
            pick_layout(cfg)
        elif act == "flip":
            cfg["land_flip"] = not cfg.get("land_flip")
            C.save(cfg)
        elif act == "font":
            pick_font(cfg)
        elif act == "color":
            cycle(cfg, "words_color", ["black", "white"])
        elif act == "background":
            pick_background(cfg)
        elif act == "plate":
            cfg["plate"] = not cfg.get("plate", True)
            C.save(cfg)
        elif act == "interval":
            cycle(cfg, "interval", sorted(C.INTERVALS))
        elif act == "battery":
            cycle(cfg, "battery", [v for v, label in BATTERY_MODES])
        elif act == "refresh":
            cycle(cfg, "refresh", ["soft", "full"])
