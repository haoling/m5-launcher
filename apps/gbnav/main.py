# 道案内: スマホ（Gadgetbridge）から届く道案内を、矢印と距離で大きく出す
#
# つなぐ部分は launcher/phone.py（Bangle.js のふりをする）。Gadgetbridge は、
# Google マップ（と OsmAnd）が道案内中に出す通知を読み取って
#   GB({"t":"nav","instr":"道玄坂を右折","distance":"120 m","action":"right","eta":"11:55"})
# を送ってくる。道案内が終わると instr の無い {"t":"nav"} が来る。
#   - distance: 通知のタイトルそのままの文字（"120 m" など。単位付き）
#   - action: 次の動き。Google マップでは通知の絵を Gadgetbridge が見分けて決めるので、
#     見分けられなかったときは無い。値は ACTIONS を参照
#   - eta: 着く時刻。Gadgetbridge は通知の「… · 11:55 ETA」の ETA を探すので、
#     日本語の Google マップでは来ないかもしれない
# Gadgetbridge 側は、設定の「ナビゲーション」で「Send navigation to watch」と使うアプリ
# （Google Maps / OsmAnd）がオンになっていること（どちらも最初からオン）。
#
# 次の動き（action か instr）が変わったときと、残りが NEAR_M メートルを切ったときに、
# 震わせて（Core2）、音を鳴らす。Core2 は ON_MS 何も変わらなければ画面を暗くし、
# 変わるか画面を触ると明るくする。
# B を長押し（Paper はダイヤルを長押し）でランチャーへ戻る。
# 届いた nav の行は /sd/gbnav.log に残す。

import M5
import time

import launcher
from launcher import gfx, phone

LOG_PATH = "/sd/gbnav.log"
TITLE = "道案内"

NEAR_M = 50  # これより近づいたら知らせる（メートル）
ON_MS = 15000  # Core2 で、この間なにも変わらなければ暗くする
BRIGHT = 160
DIM = 12

ACTIONS = {
    "continue": "直進",
    "left": "左折",
    "right": "右折",
    "left_slight": "左斜め",
    "right_slight": "右斜め",
    "left_sharp": "左に鋭く",
    "right_sharp": "右に鋭く",
    "keep_left": "左側を進む",
    "keep_right": "右側を進む",
    "uturn_left": "Uターン",
    "uturn_right": "Uターン",
    "offroute": "ルートから外れた",
    "roundabout_left": "ロータリーで左",
    "roundabout_right": "ロータリーで右",
    "roundabout_straight": "ロータリーで直進",
    "roundabout_uturn": "ロータリーで戻る",
    "finish": "目的地",
}

_t_start = time.ticks_ms()


def log(msg):
    t = time.gmtime()
    stamp = "%02d:%02d:%02dZ +%.1fs" % (t[3], t[4], t[5], time.ticks_diff(time.ticks_ms(), _t_start) / 1000)
    try:
        with open(LOG_PATH, "a") as f:
            f.write("%s %s\n" % (stamp, msg))
    except Exception as e:  # noqa: BLE001
        print("gbnav: log:", e)


class NavPhone(phone.Phone):
    """nav の行だけ、読む前の元の文字をログに残す。"""

    def _line(self, line):
        s = line.strip(b"\x03\x10\r\n ")
        if s.startswith(b"GB(") and b'"t":"nav"' in s:
            try:
                log("nav " + s[3:-1].decode())
            except UnicodeError:
                log("nav %r" % s)
        super()._line(line)


def meters(dist):
    """"120 m" / "1.2 km" / "300 ft" / "0.2 mi" などをメートルにする。読めなければ None。"""
    if not isinstance(dist, str):
        return dist if isinstance(dist, (int, float)) else None
    s = dist.replace(",", ".").strip()
    i = 0
    while i < len(s) and (s[i].isdigit() or s[i] == "."):
        i += 1
    try:
        v = float(s[:i])
    except ValueError:
        return None
    unit = s[i:].strip().lower()
    for u, k in (("km", 1000), ("キロ", 1000), ("mi", 1609), ("マイル", 1609), ("ft", 0.3048), ("yd", 0.9144), ("m", 1), ("メートル", 1)):
        if unit.startswith(u):
            return v * k
    return None


# ---------------------------------------------------------------- 矢印


def _thick(x0, y0, x1, y1, r, c):
    """太さ 2r の線（端は丸める）。"""
    lcd = M5.Lcd
    dx, dy = x1 - x0, y1 - y0
    n = (dx * dx + dy * dy) ** 0.5 or 1
    ox, oy = -dy / n * r, dx / n * r
    a = (int(x0 + ox), int(y0 + oy))
    b = (int(x0 - ox), int(y0 - oy))
    cc = (int(x1 - ox), int(y1 - oy))
    d = (int(x1 + ox), int(y1 + oy))
    lcd.fillTriangle(a[0], a[1], b[0], b[1], cc[0], cc[1], c)
    lcd.fillTriangle(a[0], a[1], cc[0], cc[1], d[0], d[1], c)
    lcd.fillCircle(int(x0), int(y0), r, c)
    lcd.fillCircle(int(x1), int(y1), r, c)


def _head(x, y, deg, size, c):
    """(x, y) を先にした矢じり。deg は向き（0 が上、時計回り）。"""
    import math

    a = math.radians(deg)
    ux, uy = math.sin(a), -math.cos(a)  # 向き
    px, py = -uy, ux  # 横
    bx, by = x - ux * size, y - uy * size
    M5.Lcd.fillTriangle(
        int(x + ux * size * 0.15), int(y + uy * size * 0.15),
        int(bx + px * size * 0.75), int(by + py * size * 0.75),
        int(bx - px * size * 0.75), int(by - py * size * 0.75),
        c,
    )


def _ray(x, y, deg, length, r, head, c):
    """(x, y) から deg の向きへ length 伸ばした線と、その先の矢じり。"""
    import math

    a = math.radians(deg)
    ex, ey = x + math.sin(a) * length, y - math.cos(a) * length
    # 線は矢じりの手前で止める（先がとがって見えるように）
    k = max(0, length - head * 0.6)
    _thick(x, y, x + math.sin(a) * k, y - math.cos(a) * k, r, c)
    _head(ex, ey, deg, head, c)


def draw_arrow(action, x, y, s, fg, bg):
    """s 四方の箱（左上が x, y）に action の絵を描く。"""
    lcd = M5.Lcd
    lcd.fillRect(x, y, s, s, bg)
    cx, cy = x + s // 2, y + s // 2
    r = max(3, s // 14)  # 線の太さの半分
    hd = s // 4  # 矢じりの大きさ
    bottom = y + s - r - 2
    if action is None:
        return
    if action == "continue":
        _ray(cx, bottom, 0, s - 2 * r - 4, r, hd, fg)
    elif action in ("left", "right", "left_slight", "right_slight"):
        sign = -1 if action.startswith("left") else 1
        deg = 45 if action.endswith("_slight") else 90
        my = cy + s // 8
        bx = cx - sign * (s // 6 if deg == 90 else s // 10)
        _thick(bx, bottom, bx, my, r, fg)
        _ray(bx, my, sign * deg, s * (0.42 if deg == 90 else 0.4), r, hd, fg)
    elif action in ("left_sharp", "right_sharp"):
        sign = -1 if action == "left_sharp" else 1
        my = y + s // 5
        bx = cx - sign * s // 5
        _thick(bx, bottom, bx, my, r, fg)
        _ray(bx, my, sign * 135, s * 0.55, r, hd, fg)
    elif action in ("keep_left", "keep_right"):
        sign = -1 if action == "keep_left" else 1
        my = cy + s // 10
        bx = cx - sign * s // 10
        # 道なりの方は細く、進む方を太く
        _thick(bx, my, bx, y + r + 2, max(1, r // 3), fg)
        _thick(bx, bottom, bx, my, r, fg)
        _ray(bx, my, sign * 35, s * 0.42, r, hd, fg)
    elif action in ("uturn_left", "uturn_right"):
        sign = -1 if action == "uturn_left" else 1
        d = s // 5  # 曲がりの半径
        top = y + s // 3
        x0 = cx - sign * d  # 上る方
        x1 = cx + sign * d  # 戻る方
        _thick(x0, bottom, x0, top, r, fg)
        lcd.fillArc(cx, top, d - r, d + r, 180, 360, fg)
        _ray(x1, top, 180, s * 0.45, r, hd, fg)
    elif action.startswith("roundabout"):
        ring = s // 5
        rcy = cy + s // 12
        lcd.fillCircle(cx, rcy, ring + r, fg)
        lcd.fillCircle(cx, rcy, max(1, ring - r), bg)
        _thick(cx, bottom, cx, rcy + ring, r, fg)
        deg = {"roundabout_left": -90, "roundabout_right": 90, "roundabout_straight": 0, "roundabout_uturn": 180}.get(action, 0)
        import math

        a = math.radians(deg)
        sx, sy = cx + math.sin(a) * ring, rcy - math.cos(a) * ring
        if deg == 180:  # 戻るときは入ってきた道の横から出す
            sx, sy = cx - ring * 0.7, rcy + ring * 0.7
            _ray(sx, sy, 200, s * 0.3, r, hd, fg)
        else:
            _ray(sx, sy, deg, s * (0.26 if deg else 0.3), r, hd, fg)
    elif action == "finish":
        # 旗
        px = cx - s // 5
        _thick(px, bottom, px, y + s // 8, r, fg)
        fy, fh, fw = y + s // 8, s // 3, s // 2
        n = 4
        cw, ch = fw // n, fh // 3
        lcd.drawRect(px, fy, cw * n, ch * 3, fg)
        for i in range(n):
            for j in range(3):
                if (i + j) % 2 == 0:
                    lcd.fillRect(px + i * cw, fy + j * ch, cw, ch, fg)
    else:  # offroute や、知らないもの
        lcd.setFont(lcd.FONTS.DejaVu72)
        lcd.setTextColor(fg, bg)
        lcd.drawCenterString("?", cx, cy - lcd.fontHeight() // 2)


# ---------------------------------------------------------------- 画面


class Screen:
    def __init__(self):
        lcd = M5.Lcd
        self.w = lcd.width()
        self.h = lcd.height()
        self.paper = gfx.is_epd()
        self.fg = 0x000000 if self.paper else 0xFFFFFF
        self.bg = 0xFFFFFF if self.paper else 0x000000
        self.dim_fg = 0x606060 if self.paper else 0xA0A0A0
        self.small = gfx.font()
        self.text = gfx.font(gfx.LARGE)
        self.bar_h = gfx.font_h(self.small) + 6
        m = 16 if self.paper else 6
        self.m = m
        if self.h > self.w:  # 縦長（Paper）: 矢印を上に大きく、その下に距離と文
            self.icon = min(self.w - 2 * m, (self.h - self.bar_h) * 2 // 5)
            self.icon_xy = ((self.w - self.icon) // 2, self.bar_h + m)
            self.dist_box = (m, self.icon_xy[1] + self.icon + m, self.w - 2 * m, 90)
            ty = self.dist_box[1] + self.dist_box[3] + m
        else:  # 横長（Core2）: 左に矢印、右に距離、下に文
            self.icon = min(140, self.h - self.bar_h - 70)
            self.icon_xy = (m, self.bar_h + 4)
            dx = self.icon_xy[0] + self.icon + m
            self.dist_box = (dx, self.icon_xy[1], self.w - dx - m, self.icon)
            ty = self.icon_xy[1] + self.icon + 4
        self.text_box = (m, ty, self.w - 2 * m, self.h - ty - 2)
        gfx.epd_mode("fast")
        lcd.fillScreen(self.bg)
        self.shown = {}

    def _bar(self, left, right):
        lcd = M5.Lcd
        lcd.fillRect(0, 0, self.w, self.bar_h, self.fg)
        lcd.setFont(self.small)
        lcd.setTextColor(self.bg, self.fg)
        y = (self.bar_h - lcd.fontHeight()) // 2
        rw = lcd.textWidth(right)
        lcd.drawString(gfx.fit(left, self.w - rw - 16), 4, y)
        lcd.drawString(right, self.w - rw - 4, y)

    def _distance(self, dist):
        lcd = M5.Lcd
        x, y, w, h = self.dist_box
        lcd.fillRect(x, y, w, h, self.bg)
        if not dist:
            return
        text = str(dist)
        # 数字と単位だけなら大きな字、日本語が混じれば日本語の字
        if all(ord(ch) < 128 for ch in text):
            for f in (lcd.FONTS.DejaVu72, lcd.FONTS.DejaVu56, lcd.FONTS.DejaVu40, lcd.FONTS.DejaVu24):
                lcd.setFont(f)
                if lcd.textWidth(text) <= w:
                    break
        else:
            lcd.setFont(gfx.font(24))
            text = gfx.fit(text, w)
        lcd.setTextColor(self.fg, self.bg)
        lcd.drawCenterString(text, x + w // 2, y + (h - lcd.fontHeight()) // 2)

    def _text(self, lines):
        """lines: (文字, 薄くするか) のリスト。入るだけ折り返して出す。"""
        lcd = M5.Lcd
        x, y, w, h = self.text_box
        lcd.fillRect(x, y, w, h, self.bg)
        lcd.setFont(self.text)
        lh = lcd.fontHeight() + 4
        for s, faint in lines:
            for row in gfx.wrap(s, w):
                if y + lh > self.text_box[1] + h:
                    return
                lcd.setTextColor(self.dim_fg if faint else self.fg, self.bg)
                lcd.drawString(row, x, y)
                y += lh

    def show(self, st):
        """st: 表示する中身（dict）。変わったところだけ描き直す。"""
        lcd = M5.Lcd
        lcd.startWrite()
        try:
            bar = (st["state"], st["right"])
            if self.shown.get("bar") != bar:
                self._bar(*bar)
            if self.shown.get("action") != st["action"] or "action" not in self.shown:
                draw_arrow(st["action"], self.icon_xy[0], self.icon_xy[1], self.icon, self.fg, self.bg)
            if self.shown.get("dist") != st["dist"]:
                self._distance(st["dist"])
            if self.shown.get("lines") != st["lines"]:
                self._text(st["lines"])
        finally:
            lcd.endWrite()
        self.shown = {"bar": bar, "action": st["action"], "dist": st["dist"], "lines": st["lines"]}


# ---------------------------------------------------------------- 知らせる


def alert(strong):
    """震わせて（Core2）音を鳴らす。strong なら 2 回。"""
    for i in range(2 if strong else 1):
        try:
            M5.Power.setVibration(200)
        except Exception:  # noqa: BLE001
            pass
        try:
            M5.Speaker.tone(2000 if i == 0 else 2600, 120)
        except Exception:  # noqa: BLE001
            pass
        time.sleep_ms(180)
        try:
            M5.Power.setVibration(0)
        except Exception:  # noqa: BLE001
            pass
        time.sleep_ms(120)


def brightness(v):
    try:
        M5.Lcd.setBrightness(v)
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- 本体


class Quit(Exception):
    pass


class App:
    def __init__(self):
        self.scr = Screen()
        self.p = NavPhone(log=log, check=self.check)
        self.p.on_message = self.on_message
        self.state = "待っている"
        self.nav = None  # 最後の nav（道案内中のときだけ）
        self.ended = False  # 道案内が終わった
        self.nav_ticks = None
        self.near_done = False  # 今の動きで「近い」を知らせたか
        self.pending = 0  # 知らせる強さ（0 なし / 1 / 2）
        self.lit_until = time.ticks_add(time.ticks_ms(), ON_MS)
        self.lit = True
        self.touching = True

    # 入力 ---------------------------------------------------------

    def check(self):
        M5.update()
        if M5.BtnB.wasHold():
            raise Quit()
        if M5.BtnA.wasPressed() or M5.BtnB.wasClicked() or M5.BtnC.wasPressed():
            self.wake()
        try:
            n = M5.Touch.getCount()
        except Exception:  # noqa: BLE001
            n = 0
        if n > 0 and not self.touching:
            self.wake()
        self.touching = n > 0

    def wake(self):
        self.lit_until = time.ticks_add(time.ticks_ms(), ON_MS)
        if not self.scr.paper and not self.lit:
            brightness(BRIGHT)
            self.lit = True

    # 受け取り -----------------------------------------------------

    def on_message(self, d):
        if d.get("t") != "nav":
            return
        if not d.get("instr"):
            if self.nav is not None:
                log("nav ended")
            self.nav = None
            self.ended = True
            self.wake()
            return
        old = self.nav
        self.nav = d
        self.ended = False
        self.nav_ticks = time.ticks_ms()
        if old is None or old.get("action") != d.get("action") or old.get("instr") != d.get("instr"):
            self.near_done = False
            self.pending = max(self.pending, 1)
            self.wake()
        m = meters(d.get("distance"))
        if m is not None and m <= NEAR_M and not self.near_done:
            self.near_done = True
            self.pending = 2
            self.wake()

    def view(self):
        p = self.p
        bat = phone._battery()
        right = ("%d%%" % bat) if bat is not None else ""
        n = self.nav
        if n is None:
            if p.conn is None:
                lines = [("スマホを待っています（%s）" % (p.name or ""), False)]
            elif self.ended:
                lines = [("道案内は終わりました", False)]
            else:
                lines = [("スマホの Google マップで道案内を始めてください", False)]
            lines.append(("B 長押しで終わる" if not self.scr.paper else "ダイヤル長押しで終わる", True))
            return {"state": self.state, "right": right, "action": None, "dist": None, "lines": lines}
        a = n.get("action")
        if n.get("eta"):
            right = "着 %s  %s" % (n["eta"], right)
        lines = [(n.get("instr") or "", False)]
        if a:
            lines.append((ACTIONS.get(a, a), True))
        return {"state": self.state, "right": right, "action": a or "?", "dist": n.get("distance"), "lines": lines}

    def update(self):
        self.scr.show(self.view())
        if self.pending:
            alert(self.pending == 2)
            self.pending = 0
        if not self.scr.paper and self.lit and time.ticks_diff(self.lit_until, time.ticks_ms()) <= 0:
            brightness(DIM)
            self.lit = False

    def wait(self, cond):
        while True:
            self.update()
            if self.p.wait(cond, 300):
                return

    def run(self):
        p = self.p
        log("==== start")
        brightness(BRIGHT)
        try:
            while True:
                p.start()
                self.state = "スマホを待っている"
                self.wait(lambda: p.conn is not None)
                self.state = "つながっている"
                log("connected")
                try:
                    p.send_battery()
                except phone.PhoneError:
                    pass
                self.wait(lambda: p.conn is None)
                self.state = "切れた"
                log("disconnected")
                p.close()
        finally:
            p.close()
            brightness(BRIGHT)
            log("==== end")


def main():
    if not phone.available():
        from launcher.console import Console

        con = Console(title=TITLE)
        con.print("このファームには bluetooth モジュールが入っていません")
        con.wait_input()
        launcher.home()
        return
    try:
        App().run()
    except Quit:
        pass
    launcher.home()


main()
