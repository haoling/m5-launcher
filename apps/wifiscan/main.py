# Wi-Fi スキャナー
#
# 画面は 3 つ。上のタブを触るか、下のボタンで切り替える。
#   混雑: チャンネルごとの混み具合（AP ごとの山と、チャンネルごとの台数）
#   一覧: 周りの AP を強い順に並べる。選ぶと「詳細」へ
#   詳細: 選んだ AP の信号強度の時系列グラフと、詳しい情報
#
# ボタン（Core2 は画面下の A / B / C、Paper は画面下のボタンかダイヤルの上 / 押す / 下）:
#   混雑: 終了 / 一覧 / 詳細
#   一覧: ▲ / 選択 / ▼
#   詳細: 戻る / 表示切替（Core2 のみ。Paper は前の AP） / 次の AP
# Paper はヘッダーの右端（「終了」の右）のキラキラのボタンで画面をきれいにする
# （塗り直して今の画面を描き直す。スキャンの記録と選んだ AP はそのまま）
#
# ESP32 は 2.4GHz 帯だけなので、5GHz の AP は見えない。

import M5
import time

import launcher
import scan
from launcher import gfx

CH_VIEW = 0
LIST_VIEW = 1
AP_VIEW = 2
TABS = ("混雑", "一覧", "詳細")
PAPER_REFRESH_MS = 5000

# ---------------------------------------------------------------- 端末ごとの見た目


class Theme:
    pass


def _theme():
    lcd = M5.Lcd
    t = Theme()
    t.paper = gfx.is_epd()
    if t.paper and lcd.width() > lcd.height():  # Paper は縦向きで使う
        lcd.setRotation((lcd.getRotation() + 1) % 4)
    t.w = lcd.width()
    t.h = lcd.height()
    # 字は全体の標準（Core2 は 12 ドット、Paper は 24 ドット）。
    # 目盛りなどの数字は DejaVu（英数字だけ）で、Core2 は 12、Paper は 18 ドット
    t.big = gfx.font()
    t.big_h = gfx.font_h(t.big)
    if t.paper:
        t.small = lcd.FONTS.DejaVu18
        t.small_h = 18
        t.hdr = 64
        t.ftr = 96
        t.row = t.big_h * 2 + 24  # 2 行（24 ドットなら 72）
        t.line = t.big_h + 8
        t.bg = 0xFFFFFF
        t.fg = 0x000000
        t.sub = 0x555555
        t.grid = 0xCCCCCC
        t.hdr_bg = 0xFFFFFF
        t.accent = 0x000000
        t.sel_bg = 0x000000
        t.sel_fg = 0xFFFFFF
        t.colors = (0x000000, 0x444444, 0x777777, 0x999999)
        t.good, t.mid, t.bad = 0x000000, 0x000000, 0x000000
    else:
        t.small = lcd.FONTS.DejaVu12
        t.small_h = 12
        t.hdr = 26
        t.ftr = 24
        t.row = t.big_h + 10
        t.line = t.big_h + 4
        t.bg = 0x101418
        t.fg = 0xFFFFFF
        t.sub = 0x9AA4AE
        t.grid = 0x2A323A
        t.hdr_bg = 0x1E252C
        t.accent = 0x2D9CDB
        t.sel_bg = 0x2D9CDB
        t.sel_fg = 0xFFFFFF
        t.colors = (
            0xEB5757, 0xF2994A, 0xF2C94C, 0x6FCF97,
            0x56CCF2, 0xBB6BD9, 0xFF8AD8, 0x27AE60,
            0x2F80ED, 0xE0E0E0,
        )
        t.good, t.mid, t.bad = 0x6FCF97, 0xF2C94C, 0xEB5757
    t.top = t.hdr
    t.body_h = t.h - t.hdr - t.ftr
    return t


T = None


def fit(g, text, width):
    if g.textWidth(text) <= width:
        return text
    while text and g.textWidth(text + "…") > width:
        text = text[:-1]
    return text + "…"


def hline(g, x, y, w, color):
    # UIFlow2 には drawFastHLine が無いので、高さ 1 の fillRect で引く
    g.fillRect(x, y, w, 1, color)


def ago(ms):
    s = max(0, ms // 1000)
    if s < 60:
        return "%d秒" % s
    if s < 3600:
        return "%d分" % (s // 60)
    return "%d時間%d分" % (s // 3600, s % 3600 // 60)


def level_color(rssi):
    if rssi >= -67:
        return T.good
    if rssi >= -80:
        return T.mid
    return T.bad


def ap_color(ap):
    return T.colors[ap.color % len(T.colors)]


# ---------------------------------------------------------------- 描画先
#
# Core2 は本文をキャンバスに描いてから一度に送り、ちらつきを抑える。
# キャンバスが作れないときや Paper では、画面へ直接描く。


class Body:
    def __init__(self):
        self.canvas = None
        if not T.paper:
            try:
                self.canvas = M5.Lcd.newCanvas(T.w, T.body_h, 16, True)
            except Exception as e:  # noqa: BLE001
                print("wifiscan: no canvas:", e)
                self.canvas = None
        self.g = self.canvas or M5.Lcd
        self.y = 0 if self.canvas else T.top  # 本文の上端（描画先の座標で）

    def begin(self):
        g = self.g
        if self.canvas is None:
            M5.Lcd.startWrite()
        g.fillRect(0, self.y, T.w, T.body_h, T.bg)
        return g

    def end(self):
        if self.canvas is not None:
            self.canvas.push(0, T.top)
        else:
            M5.Lcd.endWrite()


# ---------------------------------------------------------------- ヘッダーとフッター


CLEAN_W = gfx.CLEAN_W  # Paper の「画面をきれいにする」ボタンの幅


def tab_w():
    # Paper は右端に「画面をきれいにする」ボタンを置くので、その分を除いて 4 つ（タブ 3 つと終了）に分ける
    return (T.w * 3 // 5) // 3 if not T.paper else (T.w - CLEAN_W - 8) // 4


def clean_x():
    """Paper の「画面をきれいにする」ボタンの左端（ヘッダーの右端、「終了」の右）。"""
    return T.w - CLEAN_W - 4


def draw_header(view, sc):
    lcd = M5.Lcd
    lcd.fillRect(0, 0, T.w, T.hdr, T.hdr_bg)
    lcd.setFont(T.big)
    tw = tab_w()
    for i, label in enumerate(TABS):
        x = i * tw
        if i == view:
            lcd.fillRect(x + 2, 2, tw - 4, T.hdr - 4, T.sel_bg)
            lcd.setTextColor(T.sel_fg, T.sel_bg)
        else:
            lcd.setTextColor(T.fg if i != AP_VIEW or sc.selected else T.sub, T.hdr_bg)
        lcd.drawCenterString(label, x + tw // 2, (T.hdr - T.big_h) // 2)
    if T.paper:  # Paper はタブの右に「終了」
        x = 3 * tw
        lcd.drawRect(x + 6, 6, tw - 12, T.hdr - 12, T.fg)
        lcd.setTextColor(T.fg, T.hdr_bg)
        lcd.drawCenterString("終了", x + tw // 2, (T.hdr - T.big_h) // 2)
        gfx.clean_button(clean_x(), 4, CLEAN_W, T.hdr - 10, T.fg, T.hdr_bg)
        lcd.fillRect(0, T.hdr - 3, T.w, 3, T.fg)
    draw_status(sc)


def draw_status(sc):
    """ヘッダー右端: 見えている AP の数と、スキャン中の印。Core2 のみ。"""
    if T.paper:
        return
    lcd = M5.Lcd
    x0 = tab_w() * 3
    lcd.fillRect(x0, 0, T.w - x0, T.hdr, T.hdr_bg)
    lcd.setFont(T.big)
    lcd.setTextColor(T.fg, T.hdr_bg)
    lcd.drawRightString("%d AP" % len(sc.visible()), T.w - 18, (T.hdr - T.big_h) // 2)
    color = T.accent if sc.busy else T.grid
    if sc.error:
        color = T.bad
    lcd.fillCircle(T.w - 8, T.hdr // 2, 4, color)


def button_labels(view, page, sc):
    if view == CH_VIEW:
        return ("終了", "一覧", "詳細" if sc.selected else "")
    if view == LIST_VIEW:
        return ("▲", "選択", "▼")
    if T.paper:
        return ("戻る", "前のAP", "次のAP")
    return ("戻る", "情報" if page == 0 else "グラフ", "次のAP")


def draw_footer(labels):
    lcd = M5.Lcd
    y0 = T.h - T.ftr
    lcd.fillRect(0, y0, T.w, T.ftr, T.bg)
    lcd.setFont(T.big)
    if T.paper:
        lcd.fillRect(0, y0, T.w, 3, T.fg)
        bw = T.w // 3
        for i, label in enumerate(labels):
            if not label:
                continue
            x = i * bw
            lcd.drawRoundRect(x + 12, y0 + 14, bw - 24, T.ftr - 28, 12, T.fg)
            lcd.drawRoundRect(x + 13, y0 + 15, bw - 26, T.ftr - 30, 11, T.fg)
            lcd.setTextColor(T.fg, T.bg)
            lcd.drawCenterString(label, x + bw // 2, y0 + (T.ftr - T.big_h) // 2)
        return
    for x, label in zip((55, 160, 265), labels):  # Core2 の A / B / C の位置
        lcd.setTextColor(T.accent if x == 160 else T.sub, T.bg)
        lcd.drawCenterString(label, x, y0 + (T.ftr - T.big_h) // 2)


# ---------------------------------------------------------------- 混雑（チャンネル）

CH_MIN = -1  # 横軸の左端（ch1 の山の裾が入るように）
CH_MAX = 16
DB_TOP = -20
DB_BOTTOM = -100


def draw_channels(g, y0, h, sc):
    small_h = T.small_h
    left = 30 if not T.paper else 48
    right = T.w - 4
    top = y0 + 4
    count_y = y0 + h - small_h - 2  # 一番下: チャンネルごとの台数
    label_y = count_y - small_h - 4  # その上: チャンネル番号
    bottom = label_y - 3  # グラフの底（-100dBm）
    pw = right - left

    def cx(ch):
        return left + (ch - CH_MIN) * pw // (CH_MAX - CH_MIN)

    def dy(db):
        db = max(DB_BOTTOM, min(DB_TOP, db))
        return top + int((DB_TOP - db) * (bottom - top) // (DB_TOP - DB_BOTTOM))

    # 目盛り
    g.setFont(T.small)
    for db in range(-30, -100, -20):
        y = dy(db)
        hline(g, left, y, pw, T.grid)
        g.setTextColor(T.sub, T.bg)
        g.drawRightString(str(db), left - 3, y - small_h // 2)
    hline(g, left, bottom, pw, T.sub)

    stats = sc.channels()
    best = sc.recommend()
    worst = max(s[1] for s in stats[1:]) or 1
    for ch in range(1, 15):
        x = cx(ch)
        g.fillRect(x, bottom, 1, 3, T.sub)
        g.setTextColor(T.fg if ch != best else T.accent, T.bg)
        g.drawCenterString(str(ch), x, label_y)
        n, load = stats[ch]
        if n:
            r = load / worst
            color = T.good if r < 0.34 else (T.mid if r < 0.67 else T.bad)
            if T.paper:
                color = T.fg
            g.setTextColor(color, T.bg)
            g.drawCenterString(str(n), x, count_y)

    # AP ごとの山。弱いものから描いて、強いものと選択中を上に重ねる
    aps = sorted(sc.visible(), key=lambda a: a.rssi)
    sel = None
    for ap in aps:
        if ap.bssid == sc.selected:
            sel = ap
            continue
        _hill(g, ap, cx, dy, ap_color(ap), False)
    if sel is not None:
        _hill(g, sel, cx, dy, T.fg if not T.paper else T.fg, True)

    # 名前は強い順に、重ならない分だけ
    g.setFont(T.big if T.paper else T.small)
    lh = T.big_h if T.paper else small_h
    placed = []
    limit = 8 if T.paper else 5
    order = sorted(aps, key=lambda a: -a.rssi)
    if sel is not None:
        order.remove(sel)
        order.insert(0, sel)
    for ap in order:
        if len(placed) >= limit:
            break
        if not 1 <= ap.ch <= 14:
            continue
        name = fit(g, ap.name(), 120 if not T.paper else 200)
        if not T.paper:  # DejaVu には日本語が無いので、ASCII 以外は伏せる
            name = "".join(c if " " <= c <= "~" else "?" for c in name)
        tw = g.textWidth(name)
        x = max(left, min(right - tw, cx(ap.ch) - tw // 2))
        y = dy(ap.rssi) - lh - 2
        if y < top:
            y = top
        rect = (x, y, x + tw, y + lh)
        if any(not (rect[2] < p[0] or p[2] < rect[0] or rect[3] < p[1] or p[3] < rect[1]) for p in placed):
            continue
        placed.append(rect)
        color = T.fg if ap is sel else ap_color(ap)
        g.setTextColor(color, color)  # 前景と背景を同じ色にすると背景を塗らない
        g.drawString(name, x, y)

    # おすすめのチャンネル
    g.setFont(T.big)
    g.setTextColor(T.accent, T.bg)
    g.drawRightString("おすすめ %dch" % best, right, top)


def _hill(g, ap, cx, dy, color, thick):
    """チャンネル幅（±2ch）に広がる山を描く。"""
    if not 1 <= ap.ch <= 14:
        return
    peak = ap.rssi
    prev = None
    for i in range(-8, 9):  # ±2ch を 1/4ch 刻みで
        d = i / 4
        db = peak - (peak - DB_BOTTOM) * (d * d) / 4
        p = (cx(ap.ch) + int(d * (cx(1) - cx(0))), dy(db))
        if prev is not None:
            g.drawLine(prev[0], prev[1], p[0], p[1], color)
            if thick:
                g.drawLine(prev[0], prev[1] - 1, p[0], p[1] - 1, color)
                g.drawLine(prev[0] + 1, prev[1], p[0] + 1, p[1], color)
        prev = p


# ---------------------------------------------------------------- 一覧


def list_rows():
    return T.body_h // T.row


def draw_list(g, y0, h, sc, aps, cursor, scroll):
    rows = list_rows()
    if not aps:
        g.setFont(T.big)
        g.setTextColor(T.sub, T.bg)
        g.drawCenterString(
            "スキャン中…" if not sc.count else "AP が見つかりません", T.w // 2, y0 + (h - T.big_h) // 2
        )
        return
    for r in range(rows):
        i = scroll + r
        if i >= len(aps):
            break
        _row(g, aps[i], y0 + r * T.row, i == cursor, aps[i].bssid == sc.selected)
    # スクロールバー
    if len(aps) > rows:
        bh = max(8, h * rows // len(aps))
        by = y0 + (h - bh) * scroll // (len(aps) - rows)
        g.fillRect(T.w - 3, by, 3, bh, T.sub)


def _signal_icon(g, x, y, size, n, on, off):
    """4 本の棒で電波の強さを描く。(x, y) は左下。"""
    bw = size // 5
    for i in range(4):
        bh = size * (i + 1) // 4
        g.fillRect(x + i * (bw + 1), y - bh, bw, bh, on if i < n else off)


def _row(g, ap, y, cursor, selected):
    bg = T.sel_bg if cursor else T.bg
    fg = T.sel_fg if cursor else (T.fg if ap.seen else T.sub)
    sub = T.sel_fg if cursor else T.sub
    g.fillRect(0, y, T.w - 4, T.row - 2, bg)
    if selected and not cursor:
        g.fillRect(0, y, 4, T.row - 2, T.accent)
    pad = 8
    if T.paper:
        icon = T.big_h + 8  # 字に合わせる（24 ドットなら 32）
        _signal_icon(g, pad, y + T.row // 2 + icon // 2 - 4, icon, scan.bars(ap.rssi) if ap.seen else 0, fg, T.grid)
        x = pad + icon + 12
        g.setFont(T.big)
        g.setTextColor(fg, bg)
        right_w = 130
        y2 = y + 6 + T.big_h + 4  # 2 行目
        g.drawString(fit(g, ap.name(), T.w - x - right_w - 8), x, y + 6)
        g.setTextColor(sub, bg)  # 暗号化の名前に日本語があるので、日本語の字で
        info = "%s %s" % (scan.mac(ap.bssid), scan.security_name(ap.sec))
        g.drawString(fit(g, info, T.w - x - 80), x, y2)
        g.setFont(T.big)
        g.setTextColor(fg, bg)
        g.drawRightString("%ddBm" % ap.rssi if ap.seen else "圏外", T.w - 12, y + 6)
        g.setTextColor(sub, bg)
        g.drawRightString("ch%d" % ap.ch, T.w - 12, y2)
        return
    icon = 12
    color = level_color(ap.rssi) if ap.seen and not cursor else fg
    _signal_icon(g, pad, y + T.row // 2 + icon // 2 - 2, icon, scan.bars(ap.rssi) if ap.seen else 0, color, T.grid)
    x = pad + icon + 8
    ty = y + (T.row - 2 - T.big_h) // 2
    g.setFont(T.big)
    g.setTextColor(fg, bg)
    g.drawRightString(str(ap.rssi) if ap.seen else "--", T.w - 10, ty)
    g.setTextColor(sub, bg)
    g.drawRightString("ch%d" % ap.ch, T.w - 40, ty)
    g.setTextColor(fg, bg)
    g.drawString(fit(g, ap.name(), T.w - x - 84), x, ty)


# ---------------------------------------------------------------- 詳細（グラフと情報）


def draw_graph(g, x0, y0, w, h, sc, ap):
    small_h = T.small_h
    left = x0 + (30 if not T.paper else 48)
    right = x0 + w - 6
    top = y0 + 4
    bottom = y0 + h - small_h - 6
    pw = right - left

    def dy(db):
        db = max(DB_BOTTOM, min(DB_TOP, db))
        return top + int((DB_TOP - db) * (bottom - top) // (DB_TOP - DB_BOTTOM))

    g.setFont(T.small)
    for db in range(-30, -100, -10):
        y = dy(db)
        hline(g, left, y, pw, T.grid)
        if db % 20 == 10:  # -30, -50, -70, -90
            g.setTextColor(T.sub, T.bg)
            g.drawRightString(str(db), left - 3, y - small_h // 2)
    g.drawRect(left, top, pw, bottom - top + 1, T.sub)

    hist = sc.history(ap)
    n = scan.HIST
    # 右端が最新。点の間隔はスキャン 1 回分
    prev = None
    for i, (_, db) in enumerate(hist):
        x = left + pw - (len(hist) - 1 - i) * pw // (n - 1)
        if db is None:
            prev = None
            continue
        p = (x, dy(db))
        color = T.fg if T.paper else level_color(db)
        if prev is not None:
            g.drawLine(prev[0], prev[1], p[0], p[1], color)
            g.drawLine(prev[0], prev[1] + 1, p[0], p[1] + 1, color)
        else:
            g.fillRect(p[0] - 1, p[1] - 1, 3, 3, color)
        prev = p

    # 横軸: 左端が何分前か
    g.setTextColor(T.sub, T.bg)
    g.drawRightString("now", right, bottom + 3)
    if hist:
        span = hist[0][0]
        g.drawString("-%ds" % (span // 1000) if span < 120000 else "-%dmin" % (span // 60000), left, bottom + 3)


def info_lines(sc, ap):
    now = time.ticks_ms()
    same, over, ssid = sc.neighbors(ap)
    if ap.seen:
        signal = "%ddBm  品質%d%%" % (ap.rssi, scan.quality(ap.rssi))
    else:
        signal = "圏外（最後 %ddBm）" % ap.rssi
    around = "同ch%d 重なり%d" % (same, over)
    if ap.ssid:
        around += " 同名%d" % ssid
    return [
        ("BSSID", scan.mac(ap.bssid) + (" ローカル" if ap.local_mac() else "")),
        ("チャンネル", "%d (%dMHz)" % (ap.ch, scan.freq(ap.ch))),
        ("暗号化", scan.security_name(ap.sec) + (" SSID非公開" if ap.hidden else "")),
        ("信号", signal),
        ("最小/最大", "%d/%d 平均%d" % (ap.min, ap.max, ap.avg())),
        ("周り", around),
        (
            "検出",
            "%s前〜 最終%s前"
            % (ago(time.ticks_diff(now, ap.first)), ago(time.ticks_diff(now, ap.last))),
        ),
    ]


def draw_info(g, x0, y0, w, h, sc, ap, label_w=None):
    """label_w を渡すとラベルの幅をそろえる。None ならラベルのすぐ後ろに値を書く。"""
    g.setFont(T.big)
    y = y0
    for label, value in info_lines(sc, ap):
        if y + T.big_h > y0 + h:
            break
        g.setTextColor(T.sub, T.bg)
        g.drawString(label, x0, y)
        lw = label_w if label_w is not None else g.textWidth(label) + 10
        g.setTextColor(T.fg, T.bg)
        g.drawString(fit(g, value, w - lw), x0 + lw, y)
        y += T.line


def draw_title(g, y, ap):
    """SSID と今の強さ。"""
    g.setFont(T.big)
    g.setTextColor(T.accent if not T.paper else T.fg, T.bg)
    value = "%ddBm" % ap.rssi if ap.seen else "圏外"
    vw = g.textWidth(value)
    g.drawString(fit(g, ap.name(), T.w - vw - 24), 6, y)
    g.setTextColor(level_color(ap.rssi) if ap.seen else T.sub, T.bg)
    g.drawRightString(value, T.w - 6, y)


def draw_ap(g, y0, h, sc, ap, page):
    if ap is None:
        g.setFont(T.big)
        g.setTextColor(T.sub, T.bg)
        g.drawCenterString("一覧で AP を選んでください", T.w // 2, y0 + (h - T.big_h) // 2)
        return
    if T.paper:
        draw_title(g, y0 + 12, ap)
        gh = 380
        gy = y0 + 12 + T.big_h + 16
        draw_graph(g, 0, gy, T.w, gh, sc, ap)
        draw_info(g, 16, gy + gh + 16, T.w - 24, y0 + h - (gy + gh + 16), sc, ap, 100)
        return
    if page == 0:
        draw_title(g, y0 + 2, ap)
        draw_graph(g, 0, y0 + T.line + 2, T.w, h - T.line - 2, sc, ap)
    else:
        draw_title(g, y0 + 2, ap)
        draw_info(g, 6, y0 + 2 + T.line, T.w - 12, h - T.line, sc, ap)


# ---------------------------------------------------------------- 入力


class Input:
    def __init__(self):
        self.touching = False

    def poll(self):
        """"A" / "B" / "C" / ("tap", x, y) / None を返す。"""
        M5.update()
        if M5.BtnA.wasPressed():
            return "A"
        if M5.BtnB.wasPressed():
            return "B"
        if M5.BtnC.wasPressed():
            return "C"
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            return None
        if n > 0 and not self.touching:
            self.touching = True
            x, y = M5.Touch.getX(), M5.Touch.getY()
            if 0 <= y < T.h:  # Core2 の画面外（A/B/C ボタン）は除く
                return ("tap", x, y)
        elif n == 0:
            self.touching = False
        return None


# ---------------------------------------------------------------- 本体


class App:
    def __init__(self):
        self.sc = scan.Scanner()
        self.body = Body()
        self.inp = Input()
        self.view = CH_VIEW
        self.page = 0  # Core2 の詳細画面: 0=グラフ 1=情報
        self.cursor = 0
        self.scroll = 0
        self.cursor_bssid = None
        self.aps = []
        self.draws = 0
        self.full = True
        self.clean = False  # 「画面をきれいにする」を触った

    def selected_ap(self):
        return self.sc.aps.get(self.sc.selected) if self.sc.selected else None

    def refresh_list(self):
        self.aps = self.sc.sorted_aps()
        if self.cursor_bssid is not None:
            for i, ap in enumerate(self.aps):
                if ap.bssid == self.cursor_bssid:
                    self.cursor = i
                    break
        self.cursor = max(0, min(self.cursor, len(self.aps) - 1))
        if self.aps:
            self.cursor_bssid = self.aps[self.cursor].bssid
        rows = list_rows()
        if self.cursor < self.scroll:
            self.scroll = self.cursor
        elif self.cursor >= self.scroll + rows:
            self.scroll = self.cursor - rows + 1
        self.scroll = max(0, min(self.scroll, max(0, len(self.aps) - rows)))

    def move_cursor(self, d):
        if not self.aps:
            return
        self.cursor = (self.cursor + d) % len(self.aps)
        self.cursor_bssid = self.aps[self.cursor].bssid
        self.refresh_list()

    def select(self, ap):
        self.sc.selected = ap.bssid
        self.cursor_bssid = ap.bssid
        self.set_view(AP_VIEW)

    def step_ap(self, d):
        """詳細画面で前後の AP に移る（一覧の並び順で）。"""
        if not self.aps:
            return
        idx = 0
        for i, ap in enumerate(self.aps):
            if ap.bssid == self.sc.selected:
                idx = i
                break
        ap = self.aps[(idx + d) % len(self.aps)]
        self.sc.selected = ap.bssid
        self.cursor_bssid = ap.bssid
        self.refresh_list()

    def set_view(self, view):
        if view == AP_VIEW and not self.sc.selected:
            return
        self.view = view
        self.page = 0
        self.full = True

    def toggle_page(self):
        self.page ^= 1
        self.full = True  # ボタン名が変わる

    def quit(self):
        M5.Lcd.fillScreen(T.bg)
        launcher.home()

    # ------------------------------------------------------------ 操作

    def handle(self, ev):
        if isinstance(ev, tuple):
            self.tap(ev[1], ev[2])
            return
        v = self.view
        if v == CH_VIEW:
            if ev == "A":
                self.quit()
            elif ev == "B":
                self.set_view(LIST_VIEW)
            elif ev == "C":
                self.set_view(AP_VIEW)
        elif v == LIST_VIEW:
            if ev == "A":
                self.move_cursor(-1)
            elif ev == "C":
                self.move_cursor(1)
            elif ev == "B" and self.aps:
                self.select(self.aps[self.cursor])
        else:
            if ev == "A":
                self.set_view(LIST_VIEW)
            elif ev == "B":
                if T.paper:
                    self.step_ap(-1)
                else:
                    self.toggle_page()
            elif ev == "C":
                self.step_ap(1)

    def tap(self, x, y):
        if y < T.hdr:  # タブ
            if T.paper and x >= clean_x():
                self.clean = True  # 描くところ（run）で、塗り直してから画面全体を描き直す
                return
            i = x // tab_w()
            if i < 3:
                self.set_view(i)
            elif T.paper and i == 3:
                self.quit()
            return
        if T.paper and y >= T.h - T.ftr:  # Paper の下のボタン
            self.handle("ABC"[min(2, x * 3 // T.w)])
            return
        if self.view == LIST_VIEW:
            i = self.scroll + (y - T.top) // T.row
            if 0 <= i < len(self.aps):
                self.select(self.aps[i])
        elif self.view == AP_VIEW and not T.paper:
            self.toggle_page()

    # ------------------------------------------------------------ 描画

    def redraw(self):
        """画面全体を描き直す（「画面をきれいにする」の後）。"""
        self.full = True
        self.draw()

    def draw(self):
        sc = self.sc
        if T.paper:
            # 電子ペーパー: 画面が変わったときはきれいに、それ以外は速く。ときどき全体を整える
            self.draws += 1
            if self.full or self.draws % 30 == 0:
                gfx.epd_mode("text")
            else:
                gfx.epd_mode("fast")
        if self.full:
            draw_header(self.view, sc)
            draw_footer(button_labels(self.view, self.page, sc))
            self.full = False
        else:
            draw_status(sc)
        g = self.body.begin()
        y0 = self.body.y
        h = T.body_h
        if self.view == CH_VIEW:
            draw_channels(g, y0, h, sc)
        elif self.view == LIST_VIEW:
            draw_list(g, y0, h, sc, self.aps, self.cursor, self.scroll)
        else:
            draw_ap(g, y0, h, sc, self.selected_ap(), self.page)
        self.body.end()

    def run(self):
        dirty = True
        busy = None
        last = time.ticks_ms()
        while True:
            ev = self.inp.poll()
            if ev is not None:
                self.handle(ev)
                self.refresh_list()
                if self.clean:
                    self.clean = False
                    launcher.clean_screen(self.redraw)
                else:
                    self.draw()
                dirty = False
                last = time.ticks_ms()
            if self.sc.update():
                self.refresh_list()
                dirty = True
            # 電子ペーパーは書き換えが遅く目にも負担なので、スキャン結果での更新は間を空ける
            if dirty and (not T.paper or time.ticks_diff(time.ticks_ms(), last) >= PAPER_REFRESH_MS):
                self.draw()
                dirty = False
                last = time.ticks_ms()
                busy = self.sc.busy
            elif not T.paper and busy != self.sc.busy:
                busy = self.sc.busy
                draw_status(self.sc)
            time.sleep_ms(20)


T = _theme()
App().run()
